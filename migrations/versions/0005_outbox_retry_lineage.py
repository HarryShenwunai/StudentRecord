"""Add immutable manual-retry lineage to outbox events."""

from alembic import op
import sqlalchemy as sa


revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("outbox_events"):
        return
    names = {column["name"] for column in inspector.get_columns("outbox_events")}
    if "retry_of_event_id" not in names:
        op.add_column("outbox_events", sa.Column("retry_of_event_id", sa.Text(), nullable=True))
    if "lineage_id" not in names:
        op.add_column("outbox_events", sa.Column("lineage_id", sa.Text(), nullable=True))
    op.create_index(
        "idx_outbox_retry_lineage", "outbox_events", ["lineage_id", "created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("idx_outbox_retry_lineage", table_name="outbox_events")
    op.drop_column("outbox_events", "lineage_id")
    op.drop_column("outbox_events", "retry_of_event_id")

