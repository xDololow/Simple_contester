from __future__ import annotations

from alembic import command
from sqlalchemy import create_engine, inspect

from app import migrate


def test_alembic_upgrade_creates_current_schema(tmp_path, monkeypatch) -> None:
    db_url = f"sqlite:///{tmp_path / 'migration_smoke.db'}"
    monkeypatch.setattr(migrate.settings, "database_url", db_url)

    command.upgrade(migrate.alembic_config(), "head")

    engine = create_engine(db_url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        user_columns = {column["name"]: column for column in inspector.get_columns("users")}
        contest_columns = {column["name"]: column for column in inspector.get_columns("contests")}
        registration_columns = {column["name"]: column for column in inspector.get_columns("contest_registrations")}
        task_columns = {column["name"]: column for column in inspector.get_columns("tasks")}
        task_version_columns = {column["name"]: column for column in inspector.get_columns("task_versions")}
        task_test_columns = {column["name"]: column for column in inspector.get_columns("task_tests")}
        participant_columns = {column["name"]: column for column in inspector.get_columns("participant_contests")}
        submission_columns = {column["name"]: column for column in inspector.get_columns("submissions")}
        clarification_columns = {column["name"]: column for column in inspector.get_columns("clarifications")}
    finally:
        engine.dispose()

    assert {
        "alembic_version",
        "users",
        "teams",
        "team_members",
        "contests",
        "contest_teams",
        "participant_contests",
        "contest_registrations",
        "contest_tasks",
        "tasks",
        "task_tests",
        "submissions",
        "test_results",
        "judgers",
        "judger_events",
        "clarifications",
        "contest_moderators",
    }.issubset(tables)
    assert "last_seen_at" in user_columns
    assert user_columns["last_seen_at"]["nullable"] is True
    assert "is_public" in contest_columns
    assert "registration_enabled" in contest_columns
    assert "registration_requires_approval" in contest_columns
    assert "scoreboard_freeze_at" in contest_columns
    assert "scoreboard_unfrozen" in contest_columns
    assert "scoring_mode" in contest_columns
    assert {
        "contest_id",
        "user_id",
        "team_id",
        "status",
        "requested_at",
        "decided_at",
        "decided_by_user_id",
    }.issubset(registration_columns)
    assert "points" in task_test_columns
    assert "group_name" in task_test_columns
    assert task_test_columns["group_min"]["nullable"] is True
    assert task_test_columns["group_max_points"]["nullable"] is True
    assert task_columns["validator_source"]["nullable"] is True
    assert task_columns["interactor_source"]["nullable"] is True
    assert task_version_columns["validator_source"]["nullable"] is True
    assert task_version_columns["interactor_source"]["nullable"] is True
    assert participant_columns["started_at"]["nullable"] is True
    assert participant_columns["deadline_at"]["nullable"] is True
    assert "claimed_at" in submission_columns
    assert "claim_expires_at" in submission_columns
    assert "claim_token" in submission_columns
    assert "attempt_number" in submission_columns
    assert "question" in clarification_columns
    assert "answer" in clarification_columns
    assert "answered_at" in clarification_columns
