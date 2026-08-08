"""Use exact NUMERIC storage for assessment scores and mapping weights.

0002 shipped these columns as DOUBLE PRECISION.  They are assessment facts,
so this additive revision changes the physical type without rewriting the
published 0002 migration.  PostgreSQL performs an explicit cast; SQLite uses
Alembic's batch table rebuild, which keeps the test database migration-safe.
"""

from alembic import op
import sqlalchemy as sa


revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_NUMERIC = sa.Numeric(12, 6)
_COLUMNS = {
    "item_versions": ("maximum_score",),
    "item_knowledge_mappings": ("weight",),
    "item_responses": ("score", "maximum_score"),
    "rubric_scores": ("score", "maximum_score"),
}


def _alter_table(table: str, columns: tuple[str, ...], *, downgrade: bool = False) -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(table):
        return
    target = sa.Float() if downgrade else _NUMERIC
    dialect = bind.dialect.name
    if dialect == "postgresql":
        for column in columns:
            kwargs = {
                "existing_type": _NUMERIC if downgrade else sa.Float(),
                "type_": target,
            }
            if not downgrade:
                kwargs["postgresql_using"] = f"{column}::numeric(12,6)"
            op.alter_column(table, column, **kwargs)
        return

    # SQLite has no ALTER COLUMN TYPE.  Batch mode rebuilds each table while
    # preserving the existing constraints and foreign keys.
    with op.batch_alter_table(table, recreate="always") as batch:
        for column in columns:
            batch.alter_column(
                column,
                existing_type=_NUMERIC if downgrade else sa.Float(),
                type_=target,
            )


def upgrade() -> None:
    for table, columns in _COLUMNS.items():
        _alter_table(table, columns)


def downgrade() -> None:
    for table, columns in reversed(tuple(_COLUMNS.items())):
        _alter_table(table, columns, downgrade=True)
