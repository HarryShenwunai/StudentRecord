"""Add explicit outbox lifecycle fields and worker heartbeats.

This revision is additive.  Existing ``attempt_count``/lease columns remain
available to rolling deployments; workers mirror their values into the new
explicit lifecycle columns until every node has migrated.
"""

from alembic import op
import sqlalchemy as sa


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    # Inspector returns dictionaries; use column names for compatibility with
    # both SQLAlchemy 1.4 and 2.x.
    names = {column["name"] for column in inspector.get_columns("outbox_events")} if inspector.has_table("outbox_events") else set()
    additions = [
        ("status", sa.Text(), sa.text("'QUEUED'")),
        ("available_at", sa.DateTime(timezone=True), sa.func.now()),
        ("attempts", sa.Integer(), sa.text("0")),
        ("dead_lettered_at", sa.DateTime(timezone=True), None),
    ]
    for name, column_type, default in additions:
        if name in names:
            continue
        column = sa.Column(name, column_type, nullable=False if name in {"status", "attempts"} else True)
        if default is not None:
            column.server_default = default
        op.add_column("outbox_events", column)
    if inspector.has_table("model_runs"):
        model_names = {column["name"] for column in inspector.get_columns("model_runs")}
        for name in ("policy_hash", "code_hash", "dependency_hash"):
            if name not in model_names:
                op.add_column("model_runs", sa.Column(name, sa.Text(), nullable=True))
    if inspector.has_table("outbox_events"):
        op.create_index(
            "idx_outbox_ready", "outbox_events",
            ["status", "available_at", "created_at"],
            unique=False,
        )
    if not inspector.has_table("worker_heartbeats"):
        op.create_table(
            "worker_heartbeats",
            sa.Column("id", sa.Text(), primary_key=True),
            sa.Column("worker_type", sa.Text(), nullable=False),
            sa.Column("instance_id", sa.Text(), nullable=False),
            sa.Column("version", sa.Text(), nullable=False, server_default=""),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("worker_type", "instance_id"),
        )


def downgrade() -> None:
    op.drop_table("worker_heartbeats")
    op.drop_index("idx_outbox_ready", table_name="outbox_events")
    for name in ("dead_lettered_at", "attempts", "available_at", "status"):
        op.drop_column("outbox_events", name)
    for name in ("dependency_hash", "code_hash", "policy_hash"):
        op.drop_column("model_runs", name)
