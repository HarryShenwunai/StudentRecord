"""Seed the legacy curriculum referenced by classic assessment entrypoints.

The classic Web/CLI import paths intentionally use the stable ``legacy-v1``
curriculum identifier.  Prior revisions created the curriculum table but did
not seed that row, so a fresh Alembic install could never create an
assessment.  This revision is idempotent and leaves the row in place on
downgrade when any data references it.
"""

from alembic import op
import sqlalchemy as sa


revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("curriculum_versions"):
        return
    op.execute(
        sa.text(
            "INSERT INTO curriculum_versions "
            "(id, name, version, status, created_at) "
            "SELECT :id, :name, :version, :status, :created_at "
            "WHERE NOT EXISTS "
            "(SELECT 1 FROM curriculum_versions WHERE id = :id)"
        ).bindparams(
            id="legacy-v1",
            name="Legacy Curriculum",
            version="legacy-v1",
            status="ACTIVE",
            created_at="2026-01-01T00:00:00+00:00",
        )
    )


def downgrade() -> None:
    # Keep the compatibility seed if any row references it.  It is harmless
    # to retain an unreferenced seed during downgrade and avoids deleting a
    # user's imported curriculum by accident.
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("curriculum_versions"):
        return
    referenced = False
    for table, column in (
        ("knowledge_point_links", "curriculum_version_id"),
        ("assessments", "curriculum_version_id"),
    ):
        if inspector.has_table(table):
            referenced = bool(
                bind.execute(
                    sa.text(
                        f"SELECT 1 FROM {table} WHERE {column} = :id LIMIT 1"
                    ),
                    {"id": "legacy-v1"},
                ).first()
            )
            if referenced:
                break
    if not referenced:
        bind.execute(
            sa.text("DELETE FROM curriculum_versions WHERE id = :id"),
            {"id": "legacy-v1"},
        )
