"""Add compatibility envelopes and indexes for the unified ORM repositories.

This revision is additive; the published 0001/0002 migration semantics remain
unchanged.  The envelope is a migration bridge only—normalized assessment,
response, mastery and outbox tables remain the source of truth.
"""

from alembic import op


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """CREATE TABLE IF NOT EXISTS assessment_payloads (
            id TEXT PRIMARY KEY,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            payload TEXT NOT NULL,
            UNIQUE(entity_type, entity_id)
        )"""
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_assessment_payload_entity "
        "ON assessment_payloads(entity_type, entity_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_students_created_by "
        "ON students(created_by, id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_homeworks_student_date "
        "ON homeworks(stu_id, date, id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_defects_student_module "
        "ON defects(stu_id, module_name, id)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_defects_student_module")
    op.execute("DROP INDEX IF EXISTS idx_homeworks_student_date")
    op.execute("DROP INDEX IF EXISTS idx_students_created_by")
    op.execute("DROP INDEX IF EXISTS idx_assessment_payload_entity")
    op.execute("DROP TABLE IF EXISTS assessment_payloads")
