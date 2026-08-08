"""Read-only schema readiness checks used before serving/processing traffic."""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import inspect


REQUIRED_TABLES = frozenset(
    {
        "students",
        "homeworks",
        "defects",
        "knowledge_points",
        "users",
        "user_permissions",
        "parent_students",
        "app_settings",
        "wrong_notebook_entries",
        "curriculum_versions",
        "items",
        "item_versions",
        "item_knowledge_mappings",
        "assessments",
        "assessment_items",
        "attempts",
        "item_responses",
        "rubric_scores",
        "audit_events",
        "assessment_payloads",
        "model_runs",
        "mastery_evidence",
        "mastery_snapshots",
        "outbox_events",
        "worker_heartbeats",
        "error_observations",
        "error_diagnoses",
        "diagnosis_revisions",
        "ai_outputs",
        "ability_dimensions",
        "ability_dimension_versions",
        "knowledge_ability_mappings",
        "ability_snapshots",
        "interventions",
        "followups",
        "mastery_overrides",
        "user_capability_preferences",
        "private_media_objects",
        "feature_group_configs",
        "manual_media_reviews",
    }
)

REQUIRED_COLUMNS = {
    "outbox_events": frozenset({
        "status", "available_at", "attempts", "lease_token", "lease_until",
        "dead_lettered_at", "retry_of_event_id", "lineage_id",
    }),
    "worker_heartbeats": frozenset({
        "worker_type", "instance_id", "version", "started_at", "last_seen",
    }),
    "error_observations": frozenset({"student_id", "observation_date", "observation_type"}),
    "error_diagnoses": frozenset({"observation_id", "student_id", "diagnosis_type", "status"}),
    "diagnosis_revisions": frozenset({"diagnosis_id", "revision_no", "lineage_id", "status"}),
    "ai_outputs": frozenset({"observation_id", "raw_text", "status"}),
    "ability_dimensions": frozenset({"code", "name"}),
    "ability_dimension_versions": frozenset({"dimension_id", "version_no", "status", "approved_by"}),
    "knowledge_ability_mappings": frozenset({"dimension_version_id", "knowledge_point_id", "weight", "status", "approved_by"}),
    "ability_snapshots": frozenset({"student_id", "dimension_version_id", "score", "coverage", "status", "idempotency_key"}),
    "interventions": frozenset({"student_id", "plan", "status", "created_by"}),
    "followups": frozenset({"intervention_id", "status"}),
    "mastery_overrides": frozenset({"student_id", "knowledge_point_id", "override_value", "reason", "proposer_id", "status", "effective_from", "expires_at"}),
    "user_capability_preferences": frozenset({"user_id", "capability", "choice", "value"}),
    "private_media_objects": frozenset({"owner_id", "scope", "backend", "path", "object_key", "mime_type", "size_bytes", "sha256", "status"}),
    "feature_group_configs": frozenset({"group_key", "enabled", "force_off", "readiness"}),
    "manual_media_reviews": frozenset({"media_id", "owner_id", "student_id", "kind", "status", "reviewer_id", "reviewed_at", "ai_markdown", "ai_status"}),
}


def missing_tables(bind, required: Iterable[str] = REQUIRED_TABLES) -> tuple[str, ...]:
    """Return missing tables without issuing DDL."""
    available = set(inspect(bind).get_table_names())
    return tuple(sorted(set(required) - available))


def check_schema_readiness(bind, required: Iterable[str] = REQUIRED_TABLES) -> bool:
    return not missing_tables(bind, required) and not missing_columns(bind)


def missing_columns(bind, required: dict[str, Iterable[str]] = REQUIRED_COLUMNS) -> tuple[str, ...]:
    """Return additive migration columns absent from an otherwise present schema."""
    inspector = inspect(bind)
    missing: list[str] = []
    for table, columns in required.items():
        if not inspector.has_table(table):
            continue
        present = {column["name"] for column in inspector.get_columns(table)}
        missing.extend(f"{table}.{column}" for column in set(columns) - present)
    return tuple(sorted(missing))
