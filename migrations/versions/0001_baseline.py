"""Baseline legacy application schema.

Existing databases created by ``PostgresBackend.ensure_schema`` must be marked
with ``alembic stamp 0001`` before applying later revisions; do not run this
revision against an already-managed production database.
"""

from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema_path = Path(__file__).resolve().parents[2] / "db" / "schema.sql"
    # schema.sql consists of standalone DDL statements, each IF NOT EXISTS
    # friendly and intentionally remains the legacy backend's source of truth.
    for statement in schema_path.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    # Baseline preserves existing data and is deliberately non-destructive.
    pass
