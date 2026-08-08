"""Add diagnosis review, ability profile, intervention and override facts.

The revision is additive and idempotent so rolling deployments can upgrade
without changing the meaning of revisions 0001--0005.  Runtime code performs
readiness checks only; DDL belongs to this migration.
"""

from alembic import op
import sqlalchemy as sa


revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def _table(bind, name: str, *columns, **constraints) -> None:
    inspector = sa.inspect(bind)
    if inspector.has_table(name):
        return
    op.create_table(name, *columns, *constraints.get("constraints", ()))


def upgrade() -> None:
    bind = op.get_bind()
    text = sa.Text()
    _table(bind, "error_observations",
           sa.Column("id", text, primary_key=True),
           sa.Column("student_id", text, sa.ForeignKey("students.id"), nullable=False),
           sa.Column("item_response_id", text, sa.ForeignKey("item_responses.id"), nullable=True),
           sa.Column("knowledge_point_id", text, sa.ForeignKey("knowledge_points.id"), nullable=True),
           sa.Column("observed_at", text), sa.Column("observation_date", text),
           sa.Column("observation_type", text, nullable=False, server_default="ERROR"),
           sa.Column("details_json", text), sa.Column("source_type", text, nullable=False, server_default="ASSESSMENT"),
           sa.Column("source_id", text), sa.Column("created_by", text), sa.Column("created_at", text))
    _table(bind, "ai_outputs",
           sa.Column("id", text, primary_key=True),
           sa.Column("observation_id", text, sa.ForeignKey("error_observations.id"), nullable=False),
           sa.Column("raw_text", text, nullable=False), sa.Column("raw_json", text),
           sa.Column("model_name", text), sa.Column("model_version", text),
           sa.Column("confidence", sa.Float), sa.Column("status", text, nullable=False, server_default="PENDING_REVIEW"),
           sa.Column("created_at", text), sa.Column("created_by", text),
           constraints=(sa.CheckConstraint("status = 'PENDING_REVIEW'", name="ck_ai_output_pending_review"),
                        sa.CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="ck_ai_output_confidence"),))
    _table(bind, "error_diagnoses",
           sa.Column("id", text, primary_key=True), sa.Column("observation_id", text, sa.ForeignKey("error_observations.id"), nullable=False),
           sa.Column("student_id", text, sa.ForeignKey("students.id"), nullable=False), sa.Column("diagnosis_type", text, nullable=False),
           sa.Column("concept", text), sa.Column("status", text, nullable=False, server_default="PENDING_REVIEW"),
           sa.Column("primary_key", sa.Boolean, nullable=False, server_default=sa.text("TRUE")),
           sa.Column("current_revision_id", text), sa.Column("ai_output_id", text, sa.ForeignKey("ai_outputs.id")),
           sa.Column("created_at", text), sa.Column("updated_at", text),
           constraints=(sa.CheckConstraint("status IN ('PENDING_REVIEW','CONFIRMED','REJECTED','ARCHIVED')", name="ck_error_diagnosis_status"),))
    _table(bind, "diagnosis_revisions",
           sa.Column("id", text, primary_key=True), sa.Column("diagnosis_id", text, sa.ForeignKey("error_diagnoses.id"), nullable=False),
           sa.Column("revision_no", sa.Integer, nullable=False), sa.Column("lineage_id", text, nullable=False),
           sa.Column("diagnosis_type", text, nullable=False), sa.Column("concept", text),
           sa.Column("status", text, nullable=False), sa.Column("rationale", text),
           sa.Column("actor_id", text, nullable=False), sa.Column("created_at", text),
           constraints=(sa.UniqueConstraint("diagnosis_id", "revision_no", name="uq_diagnosis_revision_no"),
                        sa.CheckConstraint("status IN ('PENDING_REVIEW','CONFIRMED','REJECTED','ARCHIVED')", name="ck_diagnosis_revision_status"),))
    _table(bind, "ability_dimensions",
           sa.Column("id", text, primary_key=True), sa.Column("code", text, nullable=False),
           sa.Column("name", text, nullable=False), sa.Column("description", text), sa.Column("created_at", text),
           constraints=(sa.UniqueConstraint("code", name="uq_ability_dimension_code"),))
    _table(bind, "ability_dimension_versions",
           sa.Column("id", text, primary_key=True), sa.Column("dimension_id", text, sa.ForeignKey("ability_dimensions.id"), nullable=False),
           sa.Column("version_no", sa.Integer, nullable=False), sa.Column("status", text, nullable=False, server_default="DRAFT"),
           sa.Column("approved_by", text), sa.Column("approved_at", text), sa.Column("effective_from", text), sa.Column("created_at", text),
           constraints=(sa.UniqueConstraint("dimension_id", "version_no", name="uq_ability_dimension_version"),
                        sa.CheckConstraint("status IN ('DRAFT','APPROVED','ACTIVE','RETIRED')", name="ck_ability_dimension_version_status"),))
    _table(bind, "knowledge_ability_mappings",
           sa.Column("id", text, primary_key=True), sa.Column("dimension_version_id", text, sa.ForeignKey("ability_dimension_versions.id"), nullable=False),
           sa.Column("knowledge_point_id", text, sa.ForeignKey("knowledge_points.id"), nullable=False), sa.Column("weight", sa.Float, nullable=False),
           sa.Column("mapping_version", sa.Integer, nullable=False, server_default="1"),
           sa.Column("status", text, nullable=False, server_default="PENDING_APPROVAL"),
           sa.Column("approved_by", text), sa.Column("approved_at", text), sa.Column("created_at", text),
           constraints=(sa.UniqueConstraint("dimension_version_id", "knowledge_point_id", name="uq_knowledge_ability_mapping"),
                        sa.CheckConstraint("weight > 0 AND weight <= 1", name="ck_knowledge_ability_mapping_weight"),
                        sa.CheckConstraint("status IN ('PENDING_APPROVAL','APPROVED','RETIRED')", name="ck_knowledge_ability_mapping_status"),))
    _table(bind, "ability_snapshots",
           sa.Column("id", text, primary_key=True), sa.Column("student_id", text, sa.ForeignKey("students.id"), nullable=False),
           sa.Column("dimension_version_id", text, sa.ForeignKey("ability_dimension_versions.id"), nullable=False), sa.Column("calculated_at", text),
           sa.Column("score", sa.Float), sa.Column("interval_lower", sa.Float), sa.Column("interval_upper", sa.Float),
           sa.Column("coverage", sa.Float, nullable=False, server_default="0"),
           sa.Column("evidence_count", sa.Integer, nullable=False, server_default="0"),
           sa.Column("assessment_count", sa.Integer, nullable=False, server_default="0"),
           sa.Column("distinct_date_count", sa.Integer, nullable=False, server_default="0"),
           sa.Column("trend", sa.Float), sa.Column("volatility_mad", sa.Float),
           sa.Column("status", text, nullable=False, server_default="INSUFFICIENT_EVIDENCE"),
           sa.Column("model_run_id", text, sa.ForeignKey("model_runs.id")), sa.Column("idempotency_key", text, nullable=False), sa.Column("created_at", text),
           constraints=(sa.UniqueConstraint("student_id", "dimension_version_id", "calculated_at", name="uq_ability_snapshot_history"),
                        sa.UniqueConstraint("idempotency_key", name="uq_ability_snapshot_idempotency"),
                        sa.CheckConstraint("status IN ('READY','INSUFFICIENT_EVIDENCE')", name="ck_ability_snapshot_status"),
                        sa.CheckConstraint("coverage >= 0 AND coverage <= 1", name="ck_ability_snapshot_coverage"),
                        sa.CheckConstraint("score IS NULL OR (score >= 0 AND score <= 1)", name="ck_ability_snapshot_score"),
                        sa.CheckConstraint("interval_lower IS NULL OR (interval_lower >= 0 AND interval_lower <= 1)", name="ck_ability_snapshot_interval_lower"),
                        sa.CheckConstraint("interval_upper IS NULL OR (interval_upper >= 0 AND interval_upper <= 1)", name="ck_ability_snapshot_interval_upper"),
                        sa.CheckConstraint("interval_lower IS NULL OR interval_upper IS NULL OR interval_lower <= interval_upper", name="ck_ability_snapshot_interval_order")))
    _table(bind, "interventions",
           sa.Column("id", text, primary_key=True), sa.Column("student_id", text, sa.ForeignKey("students.id"), nullable=False),
           sa.Column("diagnosis_id", text, sa.ForeignKey("error_diagnoses.id")), sa.Column("ability_snapshot_id", text, sa.ForeignKey("ability_snapshots.id")), sa.Column("plan", text, nullable=False),
           sa.Column("owner_id", text), sa.Column("due_date", text), sa.Column("status", text, nullable=False, server_default="PLANNED"),
           sa.Column("teacher_note", text), sa.Column("created_by", text, nullable=False), sa.Column("created_at", text), sa.Column("updated_at", text),
           constraints=(sa.CheckConstraint("status IN ('PLANNED','ACTIVE','PAUSED','COMPLETED','CANCELLED')", name="ck_intervention_status"),))
    _table(bind, "followups",
           sa.Column("id", text, primary_key=True), sa.Column("intervention_id", text, sa.ForeignKey("interventions.id"), nullable=False),
           sa.Column("scheduled_at", text), sa.Column("retest_response_id", text, sa.ForeignKey("item_responses.id")), sa.Column("status", text, nullable=False, server_default="PLANNED"),
           sa.Column("qualitative_note", text), sa.Column("teacher_id", text), sa.Column("created_at", text),
           constraints=(sa.CheckConstraint("status IN ('PLANNED','DUE','COMPLETED','MISSED')", name="ck_followup_status"),))
    _table(bind, "mastery_overrides",
           sa.Column("id", text, primary_key=True), sa.Column("student_id", text, sa.ForeignKey("students.id"), nullable=False), sa.Column("knowledge_point_id", text, sa.ForeignKey("knowledge_points.id"), nullable=False),
           sa.Column("calculated_value", sa.Float), sa.Column("override_value", sa.Float, nullable=False), sa.Column("effective_value", sa.Float),
           sa.Column("reason", text, nullable=False), sa.Column("proposer_id", text, nullable=False), sa.Column("approver_id", text),
           sa.Column("status", text, nullable=False, server_default="PENDING_APPROVAL"), sa.Column("effective_from", text, nullable=False), sa.Column("expires_at", text, nullable=False),
           sa.Column("revoked_at", text), sa.Column("created_at", text), sa.Column("updated_at", text),
           constraints=(sa.CheckConstraint("override_value >= 0 AND override_value <= 1", name="ck_mastery_override_value"),
                        sa.CheckConstraint("calculated_value IS NULL OR (calculated_value >= 0 AND calculated_value <= 1)", name="ck_mastery_override_calculated"),
                        sa.CheckConstraint("effective_value IS NULL OR (effective_value >= 0 AND effective_value <= 1)", name="ck_mastery_override_effective"),
                        sa.CheckConstraint("status IN ('PENDING_APPROVAL','APPROVED','REVOKED','CALCULATED')", name="ck_mastery_override_status"),
                        sa.CheckConstraint("expires_at > effective_from", name="ck_mastery_override_window"),))
    indexes = (
        ("uq_error_diagnosis_active_primary", "error_diagnoses", ["observation_id"]),
        ("idx_error_observation_student_date", "error_observations", ["student_id", "observation_date"]),
        ("idx_error_diagnosis_student_status", "error_diagnoses", ["student_id", "status"]),
        ("idx_ability_snapshot_student_dimension", "ability_snapshots", ["student_id", "dimension_version_id", "calculated_at"]),
    )
    existing_indexes = {index["name"] for table in ("error_observations", "error_diagnoses", "ability_snapshots") for index in sa.inspect(bind).get_indexes(table)}
    for index_name, table, columns in indexes:
        if index_name not in existing_indexes:
            kwargs = {}
            if index_name == "uq_error_diagnosis_active_primary":
                kwargs = {
                    "unique": True,
                    "sqlite_where": sa.text("primary_key = 1 AND status NOT IN ('REJECTED','ARCHIVED')"),
                    "postgresql_where": sa.text("primary_key = TRUE AND status NOT IN ('REJECTED','ARCHIVED')"),
                }
            op.create_index(index_name, table, columns, **kwargs)


def downgrade() -> None:
    for index, table in (
        ("idx_ability_snapshot_student_dimension", "ability_snapshots"),
        ("idx_error_diagnosis_student_status", "error_diagnoses"),
        ("idx_error_observation_student_date", "error_observations"),
        ("uq_error_diagnosis_active_primary", "error_diagnoses"),
    ):
        op.drop_index(index, table_name=table)
    for table in ("mastery_overrides", "followups", "interventions", "ability_snapshots", "knowledge_ability_mappings", "ability_dimension_versions", "ability_dimensions", "diagnosis_revisions", "error_diagnoses", "ai_outputs", "error_observations"):
        op.drop_table(table)
