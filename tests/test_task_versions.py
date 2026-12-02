from conftest import APIClient


def test_restore_task_version_reverts_live_task_and_creates_newer_version(
    client: APIClient,
    admin_headers: dict[str, str],
    demo_task: dict,
) -> None:
    original_title = demo_task["title"]
    updated = client.patch(
        f"/api/tasks/{demo_task['id']}",
        headers=admin_headers,
        json={
            "title": "Changed title",
            "statement": "Changed statement",
            "input_format": "Changed input",
            "output_format": "Changed output",
            "samples": [{"input": "1\n", "output": "1\n"}],
            "time_limit_ms": 3000,
            "memory_limit_mb": 64,
            "points": 40,
            "partial_scoring": True,
            "checker_source": "print('OK')\n",
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["title"] == "Changed title"
    assert updated.json()["current_version_number"] == 2

    added = client.post(
        f"/api/tasks/{demo_task['id']}/tests",
        headers=admin_headers,
        json={
            "input_data": "9 9\n",
            "output_data": "18\n",
            "is_sample": False,
            "points": 5,
            "group_name": "extra",
        },
    )
    assert added.status_code == 200, added.text

    versions = client.get(f"/api/tasks/{demo_task['id']}/versions", headers=admin_headers)
    assert versions.status_code == 200, versions.text
    version_one = next(item for item in versions.json() if item["version_number"] == 1)

    restored = client.post(
        f"/api/tasks/{demo_task['id']}/versions/{version_one['id']}/restore",
        headers=admin_headers,
    )
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert body["title"] == original_title
    assert body["statement"] == demo_task["statement"]
    assert body["input_format"] == demo_task["input_format"]
    assert body["output_format"] == demo_task["output_format"]
    assert body["samples"] == demo_task["samples"]
    assert body["time_limit_ms"] == demo_task["time_limit_ms"]
    assert body["memory_limit_mb"] == demo_task["memory_limit_mb"]
    assert body["points"] == demo_task["points"]
    assert body["partial_scoring"] == demo_task["partial_scoring"]
    assert body["has_checker"] is False
    assert body["current_version_number"] > 2

    tests = client.get(f"/api/tasks/{demo_task['id']}/tests", headers=admin_headers)
    assert tests.status_code == 200, tests.text
    assert [
        (item["input_data"], item["output_data"], item["is_sample"], item["points"], item["group_name"])
        for item in tests.json()
    ] == [
        ("2 3\n", "5\n", True, None, None),
        ("40 2\n", "42\n", False, None, None),
    ]

    versions_after = client.get(f"/api/tasks/{demo_task['id']}/versions", headers=admin_headers)
    assert versions_after.status_code == 200, versions_after.text
    stored = versions_after.json()
    assert stored[0]["version_number"] == body["current_version_number"]
    assert stored[0]["title"] == original_title
    assert stored[-1]["id"] == version_one["id"]
    assert stored[-1]["version_number"] == 1
    assert stored[-1]["title"] == original_title


def test_participant_cannot_restore_task_version(
    client: APIClient,
    admin_headers: dict[str, str],
    participant_headers: dict[str, str],
    demo_task: dict,
) -> None:
    versions = client.get(f"/api/tasks/{demo_task['id']}/versions", headers=admin_headers)
    assert versions.status_code == 200, versions.text

    response = client.post(
        f"/api/tasks/{demo_task['id']}/versions/{versions.json()[0]['id']}/restore",
        headers=participant_headers,
    )

    assert response.status_code == 403


def test_restore_missing_or_foreign_version_is_not_found(
    client: APIClient,
    admin_headers: dict[str, str],
    demo_task: dict,
) -> None:
    missing_task = client.post("/api/tasks/999999/versions/1/restore", headers=admin_headers)
    assert missing_task.status_code == 404

    missing_version = client.post(
        f"/api/tasks/{demo_task['id']}/versions/999999/restore",
        headers=admin_headers,
    )
    assert missing_version.status_code == 404

    other = client.post(
        "/api/tasks",
        headers=admin_headers,
        json={"title": "Other task", "statement": "Other statement"},
    )
    assert other.status_code == 200, other.text
    other_versions = client.get(f"/api/tasks/{other.json()['id']}/versions", headers=admin_headers)
    assert other_versions.status_code == 200, other_versions.text

    foreign = client.post(
        f"/api/tasks/{demo_task['id']}/versions/{other_versions.json()[0]['id']}/restore",
        headers=admin_headers,
    )
    assert foreign.status_code == 404

    live = client.get(f"/api/tasks/{demo_task['id']}", headers=admin_headers)
    assert live.status_code == 200, live.text
    assert live.json()["title"] == demo_task["title"]
