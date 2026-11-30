import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "judger"))
import worker

CHECKER = """import json, sys
case = json.load(sys.stdin)
print("OK" if case["output"].strip() == "alternative" else "WA")
"""


def test_checker_snapshot_and_judging(client, admin_headers, participant_headers, demo_contest, demo_task):
    task_url = f"/api/tasks/{demo_task['id']}"
    submit_url = f"/api/contests/{demo_contest['id']}/tasks/{demo_task['id']}/submissions"

    def submit():
        response = client.post(submit_url, headers=participant_headers,
                               json={"language": "python", "source_code": "print('alternative')"})
        assert response.status_code == 200, response.text

    submit()
    assert client.patch(task_url, headers=participant_headers, json={"checker_source": CHECKER}).status_code == 403
    changed = client.patch(task_url, headers=admin_headers, json={"checker_source": CHECKER})
    assert changed.json()["has_checker"]
    assert "checker_source" not in client.get(task_url, headers=participant_headers).json()
    submit()
    assert client.patch(task_url, headers=admin_headers, json={"checker_source": None}).status_code == 200

    for source, expected in [(None, "Wrong Answer"), (CHECKER, "Accepted")]:
        claimed = worker.acquire_submission()
        assert claimed["checker_source"] == source
        worker.judge(claimed)
        record = client.get(f"/api/submissions/{claimed['id']}", headers=admin_headers)
        assert record.json()["verdict"] == expected


def test_checker_package_and_validation(client, admin_headers):
    task = {"title": "Custom", "statement": "Example", "checker_source": CHECKER}
    response = client.post("/api/tasks", headers=admin_headers, json=task)
    assert response.status_code == 200, response.text
    task_url = f"/api/tasks/{response.json()['id']}"
    for invalid in ["", "if :", "#" * 32769]:
        assert client.patch(task_url, headers=admin_headers, json={"checker_source": invalid}).status_code == 422
    exported = client.get(task_url + "/package", headers=admin_headers)
    imported = client.post("/api/tasks/import-package", headers=admin_headers,
                           files={"file": ("test.zip", exported.content, "application/zip")})
    assert imported.status_code == 200, imported.text
    restored = client.get(f"/api/tasks/{imported.json()['task_ids'][0]}", headers=admin_headers)
    assert restored.json()["has_checker"]


def test_checker_failures_and_wa():
    case = {"id": 1, "input_data": "one", "output_data": "two"}
    assert not worker.answer_matches(CHECKER, case, "invalid")
    for source in ["print('maybe')", "raise ValueError('bad checker')"]:
        with pytest.raises(RuntimeError, match="Checker"):
            worker.answer_matches(source, case, "anything")
