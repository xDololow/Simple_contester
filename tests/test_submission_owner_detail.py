from collections.abc import Callable

from sqlalchemy import select

from app.database import SessionLocal
from app.models import SubmissionVerdict, TaskTest, TestResult
from conftest import APIClient


def _add_results(submission_id: int, task_id: int) -> tuple[int, int]:
    with SessionLocal() as db:
        tests = list(db.scalars(select(TaskTest).where(TaskTest.task_id == task_id).order_by(TaskTest.id)))
        sample = next(test for test in tests if test.is_sample)
        hidden = next(test for test in tests if not test.is_sample)
        db.add(
            TestResult(
                submission_id=submission_id,
                task_test_id=sample.id,
                verdict=SubmissionVerdict.accepted,
                time_ms=12,
                output="sample output",
                error="",
            )
        )
        db.add(
            TestResult(
                submission_id=submission_id,
                task_test_id=hidden.id,
                verdict=SubmissionVerdict.wrong_answer,
                time_ms=34,
                output="hidden output",
                error="hidden error",
            )
        )
        db.commit()
        return sample.id, hidden.id


def test_owner_can_read_own_source_and_sanitized_results(
    client: APIClient,
    participant_headers: dict[str, str],
    demo_contest: dict,
    demo_task: dict,
) -> None:
    created = client.post(
        f"/api/contests/{demo_contest['id']}/tasks/{demo_task['id']}/submissions",
        headers=participant_headers,
        json={"language": "python", "source_code": "print(sum(map(int, input().split())))"},
    )
    assert created.status_code == 200, created.text
    submission_id = created.json()["id"]
    sample_id, hidden_id = _add_results(submission_id, demo_task["id"])

    listed = client.get(f"/api/submissions/{submission_id}", headers=participant_headers)
    assert listed.status_code == 200
    assert "source_code" not in listed.json()
    assert "results" not in listed.json()

    detail = client.get(f"/api/submissions/{submission_id}/detail", headers=participant_headers)
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["source_code"] == "print(sum(map(int, input().split())))"
    results = {row["task_test_id"]: row for row in payload["results"]}
    assert results[sample_id]["is_sample"] is True
    assert results[sample_id]["verdict"] == SubmissionVerdict.accepted.value
    assert results[sample_id]["time_ms"] == 12
    assert results[sample_id]["output"] == "sample output"
    assert results[hidden_id]["is_sample"] is False
    assert results[hidden_id]["verdict"] == SubmissionVerdict.wrong_answer.value
    assert results[hidden_id]["time_ms"] == 34
    assert results[hidden_id]["output"] == ""
    assert results[hidden_id]["error"] == ""
    assert "hidden output" not in detail.text
    assert "hidden error" not in detail.text


def test_stranger_and_anonymous_cannot_read_owner_detail(
    client: APIClient,
    create_user: Callable[..., dict],
    auth_headers: Callable[[str, str], dict[str, str]],
    participant_headers: dict[str, str],
    demo_contest: dict,
    demo_task: dict,
) -> None:
    created = client.post(
        f"/api/contests/{demo_contest['id']}/tasks/{demo_task['id']}/submissions",
        headers=participant_headers,
        json={"language": "python", "source_code": "print(42)"},
    )
    assert created.status_code == 200, created.text
    submission_id = created.json()["id"]

    anonymous = client.get(f"/api/submissions/{submission_id}/detail")
    assert anonymous.status_code == 401

    stranger = create_user(username="stranger", password="stranger-pass")
    stranger_headers = auth_headers(stranger["username"], "stranger-pass")
    forbidden = client.get(f"/api/submissions/{submission_id}/detail", headers=stranger_headers)
    assert forbidden.status_code == 403
    assert "print(42)" not in forbidden.text


def test_admin_can_read_owner_detail(
    client: APIClient,
    admin_headers: dict[str, str],
    participant_headers: dict[str, str],
    demo_contest: dict,
    demo_task: dict,
) -> None:
    created = client.post(
        f"/api/contests/{demo_contest['id']}/tasks/{demo_task['id']}/submissions",
        headers=participant_headers,
        json={"language": "python", "source_code": "print(1)"},
    )
    assert created.status_code == 200, created.text
    detail = client.get(f"/api/submissions/{created.json()['id']}/detail", headers=admin_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["source_code"] == "print(1)"


def test_unknown_submission_detail_returns_404(
    client: APIClient,
    participant_headers: dict[str, str],
) -> None:
    response = client.get("/api/submissions/999999/detail", headers=participant_headers)
    assert response.status_code == 404
