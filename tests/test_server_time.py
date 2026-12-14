from datetime import datetime, timedelta, timezone

from conftest import APIClient


def test_time_endpoint_returns_server_utc(client: APIClient) -> None:
    before = datetime.now(timezone.utc).timestamp() * 1000
    response = client.get("/api/time")
    after = datetime.now(timezone.utc).timestamp() * 1000
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body["server_time_ms"], int)
    assert before - 2000 <= body["server_time_ms"] <= after + 2000
    parsed = datetime.fromisoformat(body["server_time"].replace("Z", "+00:00"))
    assert parsed.tzinfo is not None
    assert abs(parsed.timestamp() * 1000 - body["server_time_ms"]) < 1000
    assert response.headers["cache-control"] == "no-store"


def test_time_endpoint_ignores_client_supplied_time(client: APIClient) -> None:
    fake = int((datetime.now(timezone.utc) + timedelta(days=3)).timestamp() * 1000)
    response = client.get(f"/api/time?now={fake}&client_time_ms={fake}", headers={"X-Client-Time": str(fake)})
    assert response.status_code == 200
    assert abs(response.json()["server_time_ms"] - datetime.now(timezone.utc).timestamp() * 1000) < 5000


def _contest(client, admin_headers, starts_delta, ends_delta, **extra):
    now = datetime.now(timezone.utc)
    body = {
        "title": "Time contest",
        "description": "",
        "status": "running",
        "is_public": True,
        "time_mode": "fixed",
        "starts_at": (now + starts_delta).isoformat(),
        "ends_at": (now + ends_delta).isoformat(),
        "individual_duration_minutes": None,
    }
    body.update(extra)
    response = client.post("/api/contests", headers=admin_headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _task(client, admin_headers, contest_id):
    response = client.post(
        "/api/tasks",
        headers=admin_headers,
        json={
            "contest_id": contest_id,
            "title": "A + B",
            "statement": "Sum.",
            "input_format": "Two integers.",
            "output_format": "Sum.",
            "samples": [],
            "time_limit_ms": 1000,
            "memory_limit_mb": 128,
            "points": 100,
            "tests": [{"input_data": "2 3\n", "output_data": "5\n", "is_sample": True}],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_submission_before_start_is_rejected_by_server_time(client: APIClient, admin_headers, participant_headers) -> None:
    contest = _contest(client, admin_headers, timedelta(hours=2), timedelta(hours=5))
    task = _task(client, admin_headers, contest["id"])
    response = client.post(
        f"/api/contests/{contest['id']}/tasks/{task['id']}/submissions",
        headers=participant_headers,
        json={"language": "python", "source_code": "print(1)", "created_at": datetime.now(timezone.utc).isoformat()},
    )
    assert response.status_code in {400, 403}, response.text
    tasks = client.get(f"/api/contests/{contest['id']}/tasks", headers=participant_headers)
    assert tasks.status_code == 403


def test_submission_after_end_is_rejected_by_server_time(client: APIClient, admin_headers, participant_headers) -> None:
    contest = _contest(client, admin_headers, timedelta(hours=-5), timedelta(hours=-1))
    task = _task(client, admin_headers, contest["id"])
    response = client.post(
        f"/api/contests/{contest['id']}/tasks/{task['id']}/submissions",
        headers=participant_headers,
        json={"language": "python", "source_code": "print(1)"},
    )
    assert response.status_code == 400, response.text
    assert "outside" in response.json()["detail"].lower()


def test_submission_inside_window_uses_server_created_at(client: APIClient, admin_headers, participant_headers) -> None:
    contest = _contest(client, admin_headers, timedelta(hours=-1), timedelta(hours=1))
    task = _task(client, admin_headers, contest["id"])
    forged = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    response = client.post(
        f"/api/contests/{contest['id']}/tasks/{task['id']}/submissions",
        headers=participant_headers,
        json={"language": "python", "source_code": "print(1)", "created_at": forged},
    )
    assert response.status_code == 200, response.text
    created = datetime.fromisoformat(response.json()["created_at"].replace("Z", "+00:00"))
    assert abs((created - datetime.now(timezone.utc)).total_seconds()) < 120


def test_individual_deadline_enforced_by_server_time(client: APIClient, admin_headers, participant_headers) -> None:
    contest = _contest(
        client,
        admin_headers,
        timedelta(hours=-1),
        timedelta(hours=5),
        time_mode="individual",
        individual_duration_minutes=30,
    )
    task = _task(client, admin_headers, contest["id"])
    started = client.post(f"/api/contests/{contest['id']}/start", headers=participant_headers)
    assert started.status_code == 200, started.text

    from app.database import SessionLocal
    from app.models import ParticipantContest

    with SessionLocal() as db:
        row = db.query(ParticipantContest).filter(ParticipantContest.contest_id == contest["id"]).one()
        row.started_at = datetime.utcnow() - timedelta(hours=2)
        row.deadline_at = datetime.utcnow() - timedelta(minutes=5)
        db.commit()

    response = client.post(
        f"/api/contests/{contest['id']}/tasks/{task['id']}/submissions",
        headers=participant_headers,
        json={"language": "python", "source_code": "print(1)"},
    )
    assert response.status_code == 400, response.text
    assert "deadline" in response.json()["detail"].lower()
