import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "judger"))
import worker  # noqa: E402


VALIDATOR_WA = """import json, sys
json.load(sys.stdin)
print("WA")
"""
INTERACTOR_OK = """import json, sys
json.load(sys.stdin)
print("OK")
"""
CORRECT = "print(sum(map(int, input().split())))\n"
WRONG = "print('nope')\n"


def zip_files(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist() if not info.is_dir()}


def make_zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def test_validator_runs_before_interactor_and_failures_raise():
    case = {"id": 7, "input_data": "a", "output_data": "b"}
    assert worker.grade_output(
        {"interactor_source": INTERACTOR_OK, "checker_source": VALIDATOR_WA},
        case,
        "nope",
    ) == "accepted"
    assert worker.grade_output(
        {"validator_source": VALIDATOR_WA, "interactor_source": INTERACTOR_OK},
        case,
        "out",
    ) == "wrong_answer"
    with pytest.raises(RuntimeError, match="Validator"):
        worker.grade_output({"validator_source": "raise ValueError('bad')", "interactor_source": INTERACTOR_OK}, case, "out")


def test_validator_wa_and_interactor_ok(client, admin_headers, participant_headers, demo_contest):
    def make_task(**extra):
        response = client.post(
            "/api/tasks",
            headers=admin_headers,
            json={
                "contest_id": demo_contest["id"],
                "title": "Tools",
                "statement": "Sum two integers.",
                "tests": [{"input_data": "2 3\n", "output_data": "5\n", "is_sample": False}],
                **extra,
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert "validator_source" not in body
        assert "interactor_source" not in body
        assert "checker_source" not in body
        return body

    def judge(task_id: int, source: str) -> dict:
        submitted = client.post(
            f"/api/contests/{demo_contest['id']}/tasks/{task_id}/submissions",
            headers=participant_headers,
            json={"language": "python", "source_code": source},
        )
        assert submitted.status_code == 200, submitted.text
        claimed = worker.acquire_submission()
        assert claimed is not None
        assert claimed["task_id"] == task_id
        worker.judge(claimed)
        record = client.get(f"/api/submissions/{claimed['id']}", headers=admin_headers)
        assert record.status_code == 200, record.text
        return claimed, record.json()

    validator_task = make_task(validator_source=VALIDATOR_WA)
    assert validator_task["has_validator"] is True
    assert validator_task["has_interactor"] is False
    claimed, judged = judge(validator_task["id"], CORRECT)
    assert claimed["validator_source"] == VALIDATOR_WA
    assert claimed["interactor_source"] is None
    assert judged["verdict"] == "Wrong Answer"
    assert judged["score"] == 0

    interactor_task = make_task(interactor_source=INTERACTOR_OK)
    assert interactor_task["has_validator"] is False
    assert interactor_task["has_interactor"] is True
    claimed, judged = judge(interactor_task["id"], WRONG)
    assert claimed["validator_source"] is None
    assert claimed["interactor_source"] == INTERACTOR_OK
    assert judged["verdict"] == "Accepted"
    assert judged["score"] == 100


def test_problem_tool_package_roundtrip_preserves_group_bounds(client, admin_headers):
    created = client.post(
        "/api/tasks",
        headers=admin_headers,
        json={
            "title": "Packaged tools",
            "statement": "Example",
            "validator_source": VALIDATOR_WA,
            "interactor_source": INTERACTOR_OK,
            "tests": [{
                "input_data": "1\n",
                "output_data": "1\n",
                "is_sample": False,
                "group_name": "main",
                "group_min": 1,
                "group_max_points": 12.5,
            }],
        },
    )
    assert created.status_code == 200, created.text
    exported = client.get(f"/api/tasks/{created.json()['id']}/package", headers=admin_headers)
    assert exported.status_code == 200, exported.text
    files = zip_files(exported.content)
    assert files["validator.py"].decode("utf-8") == VALIDATOR_WA
    assert files["interactor.py"].decode("utf-8") == INTERACTOR_OK
    metadata = json.loads(files["metadata.json"])
    assert metadata["format_version"] == 3
    assert metadata["task"]["checker"]["enabled"] is False
    assert metadata["task"]["validator"] == {
        "enabled": True,
        "language": "python",
        "source": "validator.py",
        "type": "json-stdio-v1",
    }
    assert metadata["task"]["interactor"] == {
        "enabled": True,
        "language": "python",
        "source": "interactor.py",
        "type": "json-stdio-v1",
    }
    assert metadata["tests"][0]["group_min"] == 1
    assert metadata["tests"][0]["group_max_points"] == 12.5

    imported = client.post(
        "/api/tasks/import-package",
        headers=admin_headers,
        files={"file": ("tools.zip", exported.content, "application/zip")},
    )
    assert imported.status_code == 200, imported.text
    restored = client.get(f"/api/tasks/{imported.json()['task_ids'][0]}", headers=admin_headers)
    assert restored.json()["has_validator"] is True
    assert restored.json()["has_interactor"] is True
    assert "validator_source" not in restored.json()
    tests = client.get(f"/api/tasks/{imported.json()['task_ids'][0]}/tests", headers=admin_headers)
    assert tests.json()[0]["group_name"] == "main"
    assert tests.json()[0]["group_min"] == 1
    assert tests.json()[0]["group_max_points"] == 12.5


def test_package_without_group_bounds_still_imports(client, admin_headers):
    archive = make_zip(
        {
            "metadata.json": json.dumps(
                {
                    "format": "simple-contester-package",
                    "format_version": 2,
                    "type": "task",
                    "task": {
                        "title": "Legacy bounds",
                        "input_format": "",
                        "output_format": "",
                        "samples": [],
                        "time_limit_ms": 1000,
                        "memory_limit_mb": 64,
                        "points": 10,
                        "partial_scoring": False,
                        "validator": {"enabled": False},
                        "interactor": {"enabled": False},
                    },
                    "tests": [{"name": "001", "is_sample": False, "points": None, "group_name": "legacy"}],
                }
            ),
            "statement.md": "Legacy",
            "tests/001.in": "in\n",
            "tests/001.out": "out\n",
        }
    )
    response = client.post(
        "/api/tasks/import-package",
        headers=admin_headers,
        files={"file": ("legacy-bounds.zip", archive, "application/zip")},
    )
    assert response.status_code == 200, response.text
    task = response.json()
    tests = client.get(f"/api/tasks/{task['task_ids'][0]}/tests", headers=admin_headers)
    assert tests.json()[0]["group_name"] == "legacy"
    assert tests.json()[0]["group_min"] is None
    assert tests.json()[0]["group_max_points"] is None
    restored = client.get(f"/api/tasks/{task['task_ids'][0]}", headers=admin_headers)
    assert restored.json()["has_validator"] is False
    assert restored.json()["has_interactor"] is False


def test_unsupported_problem_tool_package_is_rejected(client, admin_headers):
    archive = make_zip(
        {
            "metadata.json": json.dumps(
                {
                    "format": "simple-contester-package",
                    "format_version": 3,
                    "type": "task",
                    "task": {
                        "title": "Bad tool",
                        "input_format": "",
                        "output_format": "",
                        "samples": [],
                        "time_limit_ms": 1000,
                        "memory_limit_mb": 64,
                        "points": 10,
                        "partial_scoring": False,
                        "validator": {"enabled": True, "language": "cpp", "source": "validator.cpp", "type": "testlib"},
                    },
                    "tests": [{"name": "001", "is_sample": False}],
                }
            ),
            "statement.md": "Bad",
            "tests/001.in": "1\n",
            "tests/001.out": "1\n",
        }
    )
    response = client.post(
        "/api/tasks/import-package",
        headers=admin_headers,
        files={"file": ("bad-tool.zip", archive, "application/zip")},
    )
    assert response.status_code == 400
    assert "Unsupported validator format" in response.text
