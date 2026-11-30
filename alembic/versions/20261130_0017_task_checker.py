"""Store the checker with each task and each immutable version."""
import sqlalchemy as sa
from alembic import op

revision = "20261130_0017"
down_revision = "20261012_0016"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("tasks", "task_versions"):
        columns = sa.inspect(op.get_bind()).get_columns(table)
        if not any(column["name"] == "checker_source" for column in columns):
            op.add_column(table, sa.Column("checker_source", sa.Text(), nullable=True))


def downgrade():
    for table in ("task_versions", "tasks"):
        op.drop_column(table, "checker_source")
