import atexit
import json
import os
import re
import signal
import socket
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, text

from runners import (
    Limits,
    RUNNERS,
    VERDICT_ACCEPTED,
    VERDICT_COMPILATION_ERROR,
    VERDICT_INTERNAL_ERROR,
    VERDICT_MEMORY_LIMIT,
    VERDICT_RUNTIME_ERROR,
    VERDICT_TIME_LIMIT,
    VERDICT_WRONG_ANSWER,
    copy_run_workspace,
    create_runner,
    env_for_workdir,
    isolated_env,
    run_program,
)


JUDGER_ID_MAX_LENGTH = 120


def sanitize_instance(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip("-._")[:64]


def running_in_container() -> bool:
    if Path("/.dockerenv").exists() or Path("/run/.containerenv").exists():
        return True
    return "127.0.0.11" in read_resolv_conf()


def unique_ids_enabled() -> bool:
    flag = os.getenv("JUDGER_ID_UNIQUE", "").strip().lower()
    if flag in {"0", "false", "no", "off"}:
        return False
    if flag in {"1", "true", "yes", "on"}:
        return True
    return running_in_container()


def read_resolv_conf() -> str:
    try:
        return Path("/etc/resolv.conf").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def join_judger_id(base: str, suffix: str) -> str:
    cleaned = sanitize_instance(suffix)
    marker = f"-{cleaned}"
    if not cleaned or base == cleaned or (base.endswith(marker) and "-" in base[: -len(marker)]):
        return base[:JUDGER_ID_MAX_LENGTH]
    room = JUDGER_ID_MAX_LENGTH - len(cleaned) - 1
    if room < 1:
        return cleaned[:JUDGER_ID_MAX_LENGTH]
    return f"{base[:room]}-{cleaned}"


def resolve_judger_id(base: str | None = None, instance: str | None = None) -> str:
    raw_base = (base if base is not None else os.getenv("JUDGER_ID", "local-judger")).strip() or "local-judger"
    if not unique_ids_enabled():
        return raw_base[:JUDGER_ID_MAX_LENGTH]
    if instance is None:
        instance = os.getenv("JUDGER_INSTANCE", "")
    suffix = sanitize_instance(instance) or sanitize_instance(socket.gethostname())
    if not suffix:
        return raw_base[:JUDGER_ID_MAX_LENGTH]
    return join_judger_id(raw_base, suffix)


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./simple_contester.db")
JUDGER_ID = resolve_judger_id()
JUDGER_VERSION = os.getenv("JUDGER_VERSION", os.getenv("APP_VERSION", "unknown"))
JUDGER_SANDBOX_MODE = os.getenv("JUDGER_SANDBOX_MODE", "subprocess")
JUDGER_WORK_ROOT = os.getenv("JUDGER_WORK_ROOT")
POLL_INTERVAL_SECONDS = float(os.getenv("POLL_INTERVAL_SECONDS", "1"))
HEARTBEAT_INTERVAL_SECONDS = float(os.getenv("JUDGER_HEARTBEAT_INTERVAL_SECONDS", "5"))
SUBMISSION_LEASE_SECONDS = int(os.getenv("SUBMISSION_LEASE_SECONDS", "60"))
SUBMISSION_MAX_ATTEMPTS = int(os.getenv("SUBMISSION_MAX_ATTEMPTS", "3"))
STOP_ON_FIRST_FAILED_TEST = os.getenv("STOP_ON_FIRST_FAILED_TEST", "0") != "0"

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
state_lock = threading.Lock()
state_status = "starting"
state_current_submission_id: int | None = None
state_last_error: str | None = None
stop_event = threading.Event()


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def supported_languages() -> list[str]:
    return sorted(RUNNERS)


def judger_capabilities() -> dict[str, object]:
    return {
        "sandbox_mode": JUDGER_SANDBOX_MODE,
        "stop_on_first_failed_test": STOP_ON_FIRST_FAILED_TEST,
        "output_limit_bytes": int(os.getenv("OUTPUT_LIMIT_BYTES", str(1024 * 1024))),
        "process_limit": int(os.getenv("PROCESS_LIMIT", "256")),
        "file_size_limit_bytes": int(os.getenv("FILE_SIZE_LIMIT_BYTES", str(16 * 1024 * 1024))),
        "docker_image": os.getenv("JUDGER_DOCKER_IMAGE", "simple-contester-judger:local")
        if JUDGER_SANDBOX_MODE == "docker"
        else None,
    }


def submission_work_root() -> str | None:
    if not JUDGER_WORK_ROOT:
        return None
    root = Path(JUDGER_WORK_ROOT)
    root.mkdir(parents=True, exist_ok=True)
    return str(root)


def register_or_update_judger(
    status: str,
    current_submission_id: int | None = None,
    last_error: str | None = None,
) -> None:
    now = utc_now()
    metadata = {
        "judger_id": JUDGER_ID,
        "hostname": socket.gethostname(),
        "version": JUDGER_VERSION,
        "supported_languages": json.dumps(supported_languages()),
        "sandbox_mode": JUDGER_SANDBOX_MODE,
        "capabilities": json.dumps(judger_capabilities(), sort_keys=True),
        "status": status,
        "current_submission_id": current_submission_id,
        "last_error": last_error,
        "now": now,
    }
    with engine.begin() as conn:
        existing = conn.execute(
            text("SELECT status FROM judgers WHERE judger_id = :judger_id"),
            {"judger_id": JUDGER_ID},
        ).mappings().first()
        if existing is None:
            conn.execute(
                text(
                    """
                    INSERT INTO judgers (
                        judger_id, hostname, version, supported_languages, sandbox_mode, capabilities,
                        status, current_submission_id, registered_at, last_seen_at,
                        last_state_change_at, enabled, last_error
                    )
                    VALUES (
                        :judger_id, :hostname, :version, :supported_languages, :sandbox_mode, :capabilities,
                        :status, :current_submission_id, :now, :now, :now, 1, :last_error
                    )
                    """
                ),
                metadata,
            )
            return
        last_state_change_at = now if existing["status"] != status else None
        conn.execute(
            text(
                """
                UPDATE judgers
                SET hostname = :hostname,
                    version = :version,
                    supported_languages = :supported_languages,
                    sandbox_mode = :sandbox_mode,
                    capabilities = :capabilities,
                    status = :status,
                    current_submission_id = :current_submission_id,
                    last_seen_at = :now,
                    last_state_change_at = COALESCE(:last_state_change_at, last_state_change_at),
                    enabled = 1,
                    last_error = :last_error
                WHERE judger_id = :judger_id
                """
            ),
            {**metadata, "last_state_change_at": last_state_change_at},
        )


def write_judger_event(
    event_type: str,
    submission_id: int | None = None,
    message: str | None = None,
    payload: dict[str, object] | None = None,
) -> bool:
    try:
        payload_text = json.dumps(payload, sort_keys=True, default=str) if payload is not None else None
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO judger_events (judger_id, event_type, submission_id, message, payload, created_at)
                    VALUES (:judger_id, :event_type, :submission_id, :message, :payload, :created_at)
                    """
                ),
                {
                    "judger_id": JUDGER_ID,
                    "event_type": event_type,
                    "submission_id": submission_id,
                    "message": message,
                    "payload": payload_text,
                    "created_at": utc_now(),
                },
            )
        return True
    except Exception:
        return False


def set_judger_state(
    status: str,
    current_submission_id: int | None = None,
    last_error: str | None = None,
    write_now: bool = True,
) -> None:
    global state_status, state_current_submission_id, state_last_error
    with state_lock:
        state_status = status
        state_current_submission_id = current_submission_id
        state_last_error = last_error
    if write_now:
        register_or_update_judger(status, current_submission_id, last_error)


def heartbeat_loop() -> None:
    while not stop_event.wait(HEARTBEAT_INTERVAL_SECONDS):
        with state_lock:
            status = state_status
            current_submission_id = state_current_submission_id
            last_error = state_last_error
        register_or_update_judger(status, current_submission_id, last_error)


def request_stop(signum: int, frame: object) -> None:
    stop_event.set()


def mark_stopping() -> None:
    try:
        set_judger_state("stopping", None, state_last_error, write_now=True)
        write_judger_event("stopping", message=state_last_error)
    except Exception:
        pass


def normalize_output(value: str) -> str:
    return "\n".join(line.rstrip() for line in value.strip().splitlines()).strip()


def run_stdio_tool(source: str, case: dict, output: str, label: str, filename: str) -> bool:
    packet = {"input": case["input_data"], "expected": case["output_data"], "output": output}
    limits = Limits(time_limit_ms=5000, memory_limit_mb=256)
    with tempfile.TemporaryDirectory(prefix=f"{filename.split('.')[0]}-", dir=submission_work_root()) as tmp:
        directory = Path(tmp)
        (directory / filename).write_text(source, encoding="utf-8")
        result = run_program(
            ["python3", "-I", filename], json.dumps(packet, ensure_ascii=False),
            cwd=directory, limits=limits, env=isolated_env(directory),
            address_space_limit_bytes=limits.memory_bytes,
        )
    if result.verdict != VERDICT_ACCEPTED:
        raise RuntimeError(f"{label} failed on test {case['id']}: {result.verdict}")
    decision = result.stdout.strip()
    if decision not in {"OK", "WA"}:
        raise RuntimeError(f"{label} returned an invalid verdict on test {case['id']}")
    return decision == "OK"


def answer_matches(source: str | None, case: dict, output: str) -> bool:
    if source is None:
        return normalize_output(output) == normalize_output(case["output_data"])
    return run_stdio_tool(source, case, output, "Checker", "checker.py")


def grade_output(submission: dict, case: dict, output: str) -> str:
    validator_source = submission.get("validator_source")
    if validator_source is not None and not run_stdio_tool(validator_source, case, output, "Validator", "validator.py"):
        return VERDICT_WRONG_ANSWER
    interactor_source = submission.get("interactor_source")
    if interactor_source is not None:
        if not run_stdio_tool(interactor_source, case, output, "Interactor", "interactor.py"):
            return VERDICT_WRONG_ANSWER
        return VERDICT_ACCEPTED
    if not answer_matches(submission.get("checker_source"), case, output):
        return VERDICT_WRONG_ANSWER
    return VERDICT_ACCEPTED


def acquire_submission() -> dict | None:
    claim_token = uuid.uuid4().hex
    claimed_at = utc_now()
    claim_expires_at = claimed_at + timedelta(seconds=SUBMISSION_LEASE_SECONDS)
    with engine.begin() as conn:
        # The row lock plus SKIP LOCKED lets several judgers poll concurrently
        # without blocking each other or claiming the same queued submission.
        lock_clause = "" if conn.dialect.name == "sqlite" else "FOR UPDATE SKIP LOCKED"
        row = conn.execute(
            text(
                f"""
                SELECT submissions.id, submissions.language, submissions.source_code, submissions.task_id,
                       submissions.task_version_id, submissions.attempt_number,
                       COALESCE(task_versions.time_limit_ms, tasks.time_limit_ms) AS time_limit_ms,
                       COALESCE(task_versions.memory_limit_mb, tasks.memory_limit_mb) AS memory_limit_mb,
                       COALESCE(task_versions.points, tasks.points) AS points,
                       COALESCE(task_versions.partial_scoring, tasks.partial_scoring) AS partial_scoring,
                       CASE WHEN task_versions.id IS NULL THEN tasks.checker_source
                            ELSE task_versions.checker_source END AS checker_source,
                       CASE WHEN task_versions.id IS NULL THEN tasks.validator_source
                            ELSE task_versions.validator_source END AS validator_source,
                       CASE WHEN task_versions.id IS NULL THEN tasks.interactor_source
                            ELSE task_versions.interactor_source END AS interactor_source,
                       task_versions.tests_snapshot AS tests_snapshot
                FROM submissions
                JOIN tasks ON tasks.id = submissions.task_id
                LEFT JOIN task_versions ON task_versions.id = submissions.task_version_id
                WHERE submissions.verdict = 'queued'
                ORDER BY submissions.created_at
                LIMIT 1
                {lock_clause}
                """
            )
        ).mappings().first()
        if row is None:
            return None
        result = conn.execute(
            text(
                """
                UPDATE submissions
                SET verdict = 'running',
                    started_at = COALESCE(started_at, :claimed_at),
                    judger_id = :judger_id,
                    claimed_at = :claimed_at,
                    claim_expires_at = :claim_expires_at,
                    claim_token = :claim_token,
                    attempt_number = attempt_number + 1
                WHERE id = :id AND verdict = 'queued'
                """
            ),
            {
                "id": row["id"],
                "claimed_at": claimed_at,
                "claim_expires_at": claim_expires_at,
                "claim_token": claim_token,
                "judger_id": JUDGER_ID,
            },
        )
        if result.rowcount != 1:
            return None
        claimed = dict(row)
        claimed["claim_token"] = claim_token
        claimed["claimed_at"] = claimed_at
        claimed["claim_expires_at"] = claim_expires_at
        return claimed


def extend_submission_lease(submission_id: int, claim_token: str) -> bool:
    with engine.begin() as conn:
        result = conn.execute(
            text(
                """
                UPDATE submissions
                SET claim_expires_at = :claim_expires_at
                WHERE id = :id AND claim_token = :claim_token AND verdict = 'running'
                """
            ),
            {
                "id": submission_id,
                "claim_token": claim_token,
                "claim_expires_at": utc_now() + timedelta(seconds=SUBMISSION_LEASE_SECONDS),
            },
        )
        return result.rowcount == 1


def reclaim_expired_submissions() -> int:
    now = utc_now()
    with engine.begin() as conn:
        rows = list(
            conn.execute(
                text(
                    """
                    SELECT id, attempt_number
                    FROM submissions
                    WHERE verdict = 'running'
                      AND claim_expires_at IS NOT NULL
                      AND claim_expires_at < :now
                    """
                ),
                {"now": now},
            ).mappings()
        )
        reclaimed = 0
        for row in rows:
            if int(row["attempt_number"] or 0) >= SUBMISSION_MAX_ATTEMPTS:
                result = conn.execute(
                    text(
                        """
                        UPDATE submissions
                        SET verdict = 'internal_error',
                            score = 0,
                            compile_output = :compile_output,
                            finished_at = :finished_at,
                            claim_token = NULL,
                            claim_expires_at = NULL,
                            judger_id = NULL
                        WHERE id = :id
                          AND verdict = 'running'
                          AND claim_expires_at IS NOT NULL
                          AND claim_expires_at < :now
                        """
                    ),
                    {
                        "id": row["id"],
                        "now": now,
                        "finished_at": now,
                        "compile_output": f"Submission lease expired after {SUBMISSION_MAX_ATTEMPTS} attempts",
                    },
                )
            else:
                conn.execute(text("DELETE FROM test_results WHERE submission_id = :id"), {"id": row["id"]})
                result = conn.execute(
                    text(
                        """
                        UPDATE submissions
                        SET verdict = 'queued',
                            started_at = NULL,
                            finished_at = NULL,
                            judger_id = NULL,
                            claimed_at = NULL,
                            claim_expires_at = NULL,
                            claim_token = NULL
                        WHERE id = :id
                          AND verdict = 'running'
                          AND claim_expires_at IS NOT NULL
                          AND claim_expires_at < :now
                        """
                    ),
                    {"id": row["id"], "now": now},
                )
            reclaimed += result.rowcount
        return reclaimed


def fetch_tests(task_id: int, tests_snapshot: str | None = None) -> list[dict]:
    if tests_snapshot:
        try:
            data = json.loads(tests_snapshot)
        except json.JSONDecodeError:
            data = []
        if isinstance(data, list):
            tests: list[dict] = []
            for index, item in enumerate(data, start=1):
                if not isinstance(item, dict):
                    continue
                tests.append(
                    {
                        "id": item.get("id") or -index,
                        "input_data": str(item.get("input_data") or ""),
                        "output_data": str(item.get("output_data") or ""),
                        "is_sample": bool(item.get("is_sample", False)),
                        "points": item.get("points"),
                        "group_name": item.get("group_name"),
                        "group_min": item.get("group_min"),
                        "group_max_points": item.get("group_max_points"),
                    }
                )
            return tests
    with engine.begin() as conn:
        return list(
            conn.execute(
                text(
                    """
                    SELECT id, input_data, output_data, is_sample, points, group_name, group_min, group_max_points
                    FROM task_tests
                    WHERE task_id = :task_id
                    ORDER BY id
                    """
                ),
                {"task_id": task_id},
            ).mappings()
        )


def verdict_to_db(verdict: str) -> str:
    verdicts = {
        VERDICT_ACCEPTED: "accepted",
        VERDICT_WRONG_ANSWER: "wrong_answer",
        VERDICT_TIME_LIMIT: "time_limit",
        VERDICT_MEMORY_LIMIT: "memory_limit",
        VERDICT_RUNTIME_ERROR: "runtime_error",
        VERDICT_COMPILATION_ERROR: "compilation_error",
        VERDICT_INTERNAL_ERROR: "internal_error",
    }
    return verdicts.get(verdict, verdict)


def _group_name(result: dict) -> str | None:
    raw = result.get("group_name")
    if raw is None:
        return None
    name = str(raw).strip()
    return name or None


def _group_passed(members: list[dict]) -> bool:
    specified = [member.get("group_min") for member in members if member.get("group_min") is not None]
    required = len(members) if not specified else int(min(float(value) for value in specified))
    accepted = sum(1 for member in members if member.get("accepted"))
    return accepted >= required


def _cap_group_points(raw: float, members: list[dict]) -> float:
    caps = [float(member["group_max_points"]) for member in members if member.get("group_max_points") is not None]
    if not caps:
        return raw
    return min(raw, min(caps))


def _score_without_groups(
    points: float,
    accepted_count: int,
    test_count: int,
    partial_scoring: bool,
    test_results: list[dict] | None,
) -> float:
    task_points = float(points)
    if test_results and any(result.get("points") is not None for result in test_results):
        score = sum(float(result.get("points") or 0) for result in test_results if result.get("accepted"))
        return round(min(score, task_points), 2)
    if test_count <= 0:
        return 0.0
    if not partial_scoring:
        return round(task_points, 2) if accepted_count == test_count else 0.0
    if test_results:
        scoring_results = [result for result in test_results if not result.get("is_sample")]
        if not scoring_results:
            return 0.0
        accepted_scoring_count = sum(1 for result in scoring_results if result.get("accepted"))
        return round((accepted_scoring_count / len(scoring_results)) * task_points, 2)
    return round((accepted_count / test_count) * task_points, 2)


def _score_with_groups(task_points: float, partial_scoring: bool, test_results: list[dict]) -> float:
    named: dict[str, list[dict]] = {}
    ungrouped: list[dict] = []
    for result in test_results:
        name = _group_name(result)
        if name is None:
            ungrouped.append(result)
        else:
            named.setdefault(name, []).append(result)

    has_explicit = any(result.get("points") is not None for result in test_results)
    if not has_explicit and not partial_scoring:
        # Group bounds do not relax all-or-nothing: full points only if every test passes.
        if test_results and all(result.get("accepted") for result in test_results):
            return round(task_points, 2)
        return 0.0

    score = 0.0
    if has_explicit:
        score += sum(float(result.get("points") or 0) for result in ungrouped if result.get("accepted"))
        for members in named.values():
            if not _group_passed(members):
                continue
            raw = sum(float(member.get("points") or 0) for member in members)
            score += _cap_group_points(raw, members)
        return round(min(score, task_points), 2)

    # No explicit points: a passing group takes one equal share with each ungrouped
    # non-sample test. A failing group contributes 0. The group maximum caps that share.
    ungrouped_scoring = [result for result in ungrouped if not result.get("is_sample")]
    units = len(named) + len(ungrouped_scoring)
    if units <= 0:
        return 0.0
    share = task_points / units
    score += share * sum(1 for result in ungrouped_scoring if result.get("accepted"))
    for members in named.values():
        if not _group_passed(members):
            continue
        score += _cap_group_points(share, members)
    return round(min(score, task_points), 2)


def calculate_score(
    points: float,
    accepted_count: int,
    test_count: int,
    partial_scoring: bool = False,
    test_results: list[dict] | None = None,
) -> float:
    if not test_results or not any(_group_name(result) for result in test_results):
        return _score_without_groups(points, accepted_count, test_count, partial_scoring, test_results)
    return _score_with_groups(float(points), bool(partial_scoring), test_results)


def finish_submission(submission_id: int, verdict: str, score: float, compile_output: str = "", claim_token: str | None = None) -> bool:
    token_filter = "" if claim_token is None else "AND claim_token = :claim_token"
    with engine.begin() as conn:
        result = conn.execute(
            text(
                f"""
                UPDATE submissions
                SET verdict = :verdict,
                    score = :score,
                    compile_output = :compile_output,
                    finished_at = :finished_at,
                    claim_token = NULL,
                    claim_expires_at = NULL
                WHERE id = :id
                {token_filter}
                """
            ),
            {
                "id": submission_id,
                "claim_token": claim_token,
                "verdict": verdict_to_db(verdict),
                "score": score,
                "compile_output": compile_output[:8000],
                "finished_at": utc_now(),
            },
        )
        return result.rowcount == 1


def insert_result(submission_id: int, test_id: int, verdict: str, time_ms: int, output: str, error: str, claim_token: str | None = None) -> bool:
    with engine.begin() as conn:
        if claim_token is not None:
            current = conn.execute(
                text(
                    """
                    SELECT 1
                    FROM submissions
                    WHERE id = :submission_id AND claim_token = :claim_token AND verdict = 'running'
                    """
                ),
                {"submission_id": submission_id, "claim_token": claim_token},
            ).first()
            if current is None:
                return False
        test_exists = conn.execute(text("SELECT 1 FROM task_tests WHERE id = :test_id"), {"test_id": test_id}).first()
        if test_exists is None:
            return True
        conn.execute(
            text(
                """
                INSERT INTO test_results (submission_id, task_test_id, verdict, time_ms, output, error)
                VALUES (:submission_id, :task_test_id, :verdict, :time_ms, :output, :error)
                """
            ),
            {
                "submission_id": submission_id,
                "task_test_id": test_id,
                "verdict": verdict_to_db(verdict),
                "time_ms": time_ms,
                "output": output[:8000],
                "error": error[:8000],
            },
        )
        return True


def judge(submission: dict) -> None:
    claim_token = submission["claim_token"]
    event_payload = {"claim_token": claim_token, "attempt_number": submission.get("attempt_number")}
    tests = fetch_tests(submission["task_id"], submission.get("tests_snapshot") if submission.get("task_version_id") else None)
    if not tests:
        set_judger_state("reporting", submission["id"])
        finish_submission(submission["id"], VERDICT_INTERNAL_ERROR, 0, "Task has no tests", claim_token)
        write_judger_event("failed_submission", submission["id"], "Task has no tests", event_payload)
        return

    with tempfile.TemporaryDirectory(prefix="simple-contester-", dir=submission_work_root()) as tmp:
        workdir = Path(tmp)
        limits = Limits(
            time_limit_ms=submission["time_limit_ms"],
            memory_limit_mb=submission["memory_limit_mb"],
        )
        if not extend_submission_lease(submission["id"], claim_token):
            return
        set_judger_state("compiling", submission["id"])
        write_judger_event("compile_started", submission["id"], payload=event_payload)
        runner = create_runner(submission["language"], workdir, submission["source_code"], limits)
        if runner is None:
            set_judger_state("reporting", submission["id"])
            finish_submission(
                submission["id"],
                VERDICT_COMPILATION_ERROR,
                0,
                f"Unsupported language: {submission['language']}",
                claim_token,
            )
            write_judger_event(
                "failed_submission",
                submission["id"],
                f"Unsupported language: {submission['language']}",
                event_payload,
            )
            return
        compiled = runner.compile()
        if not extend_submission_lease(submission["id"], claim_token):
            return
        if compiled.command is None:
            set_judger_state("reporting", submission["id"])
            finish_submission(
                submission["id"],
                compiled.verdict or VERDICT_COMPILATION_ERROR,
                0,
                compiled.output,
                claim_token,
            )
            write_judger_event(
                "failed_submission",
                submission["id"],
                compiled.output[:500] or "Compilation failed",
                {**event_payload, "verdict": compiled.verdict or VERDICT_COMPILATION_ERROR},
            )
            return

        final_verdict = VERDICT_ACCEPTED
        accepted_count = 0
        test_results_for_score: list[dict] = [
            {
                "id": case["id"],
                "accepted": False,
                "is_sample": bool(case.get("is_sample")),
                "points": case.get("points"),
                "group_name": case.get("group_name"),
                "group_min": case.get("group_min"),
                "group_max_points": case.get("group_max_points"),
            }
            for case in tests
        ]
        set_judger_state("running", submission["id"])
        write_judger_event("run_started", submission["id"], payload={**event_payload, "tests": len(tests)})
        for case in tests:
            if not extend_submission_lease(submission["id"], claim_token):
                return
            with copy_run_workspace(workdir) as run_tmp:
                run_workdir = Path(run_tmp)
                run_result = run_program(
                    compiled.command,
                    case["input_data"],
                    cwd=run_workdir,
                    limits=limits,
                    env=env_for_workdir(runner.run_env(), run_workdir),
                    address_space_limit_bytes=runner.address_space_limit_bytes(),
                )
            if run_result.verdict != VERDICT_ACCEPTED:
                verdict = run_result.verdict
            else:
                verdict = grade_output(submission, case, run_result.stdout)
            if verdict == VERDICT_ACCEPTED:
                accepted_count += 1
            for score_case in test_results_for_score:
                if score_case["id"] == case["id"]:
                    score_case["accepted"] = verdict == VERDICT_ACCEPTED
                    break
            insert_result(
                submission["id"],
                case["id"],
                verdict,
                run_result.time_ms,
                run_result.stdout,
                run_result.stderr,
                claim_token,
            )
            if final_verdict == VERDICT_ACCEPTED and verdict != VERDICT_ACCEPTED:
                final_verdict = verdict
            if STOP_ON_FIRST_FAILED_TEST and verdict != VERDICT_ACCEPTED:
                break
        score = calculate_score(
            submission["points"],
            accepted_count,
            len(tests),
            bool(submission["partial_scoring"]),
            test_results_for_score,
        )
        set_judger_state("reporting", submission["id"])
        finish_submission(
            submission["id"],
            final_verdict,
            score,
            claim_token=claim_token,
        )
        write_judger_event(
            "finished_submission",
            submission["id"],
            payload={**event_payload, "verdict": final_verdict, "score": score},
        )


def main() -> None:
    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    atexit.register(mark_stopping)
    set_judger_state("starting", None)
    write_judger_event("started", message="Judger registered", payload={"version": JUDGER_VERSION})
    heartbeat = threading.Thread(target=heartbeat_loop, daemon=True)
    heartbeat.start()
    try:
        while not stop_event.is_set():
            set_judger_state("polling", None, write_now=False)
            reclaim_expired_submissions()
            set_judger_state("claiming", None, write_now=False)
            submission = acquire_submission()
            if submission is None:
                set_judger_state("idle", None, write_now=False)
                stop_event.wait(POLL_INTERVAL_SECONDS)
                continue
            write_judger_event(
                "claimed_submission",
                submission["id"],
                payload={
                    "claim_token": submission.get("claim_token"),
                    "claim_expires_at": submission.get("claim_expires_at"),
                    "attempt_number": submission.get("attempt_number"),
                },
            )
            try:
                judge(submission)
                set_judger_state("idle", None)
            except Exception as exc:
                message = str(exc)
                set_judger_state("reporting", submission["id"], message)
                finish_submission(submission["id"], VERDICT_INTERNAL_ERROR, 0, message, submission.get("claim_token"))
                write_judger_event(
                    "internal_error",
                    submission["id"],
                    message,
                    {"claim_token": submission.get("claim_token"), "attempt_number": submission.get("attempt_number")},
                )
                set_judger_state("idle", None, message)
    finally:
        stop_event.set()
        mark_stopping()


if __name__ == "__main__":
    main()
