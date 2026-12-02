"""Store test group bounds and optional validator/interactor sources."""
import sqlalchemy as sa
from alembic import op

revision = "20261202_0018"
down_revision = "20261130_0017"
branch_labels = None
depends_on = None


def _ensure_column(table: str, column: sa.Column) -> None:
    columns = sa.inspect(op.get_bind()).get_columns(table)
    if not any(existing["name"] == column.name for existing in columns):
        op.add_column(table, column)


def upgrade():
    _ensure_column("task_tests", sa.Column("group_min", sa.Integer(), nullable=True))
    _ensure_column("task_tests", sa.Column("group_max_points", sa.Float(), nullable=True))
    for table in ("tasks", "task_versions"):
        _ensure_column(table, sa.Column("validator_source", sa.Text(), nullable=True))
        _ensure_column(table, sa.Column("interactor_source", sa.Text(), nullable=True))


def downgrade():
    for table in ("task_versions", "tasks"):
        op.drop_column(table, "interactor_source")
        op.drop_column(table, "validator_source")
    op.drop_column("task_tests", "group_max_points")
    op.drop_column("task_tests", "group_min")
