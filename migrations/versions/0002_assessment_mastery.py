"""Assessment, mastery, audit, and transactional outbox tables."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    statements = [
        """CREATE TABLE IF NOT EXISTS curriculum_versions (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, version TEXT NOT NULL,
            status TEXT NOT NULL, created_at TEXT)""",
        """CREATE TABLE IF NOT EXISTS knowledge_point_links (
            id TEXT PRIMARY KEY, curriculum_version_id TEXT NOT NULL REFERENCES curriculum_versions(id),
            knowledge_point_id TEXT NOT NULL, parent_id TEXT, code TEXT,
            UNIQUE(curriculum_version_id, knowledge_point_id))""",
        """CREATE TABLE IF NOT EXISTS items (
            id TEXT PRIMARY KEY, code TEXT, title TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT)""",
        """CREATE TABLE IF NOT EXISTS item_versions (
            id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id), version_no INTEGER NOT NULL,
            prompt TEXT NOT NULL, maximum_score DOUBLE PRECISION NOT NULL,
            is_immutable BOOLEAN NOT NULL DEFAULT FALSE, created_at TEXT, UNIQUE(item_id, version_no))""",
        """CREATE TABLE IF NOT EXISTS item_knowledge_mappings (
            id TEXT PRIMARY KEY, item_version_id TEXT NOT NULL REFERENCES item_versions(id),
            knowledge_point_id TEXT NOT NULL, weight DOUBLE PRECISION NOT NULL CHECK(weight > 0),
            mapping_version INTEGER NOT NULL DEFAULT 1)""",
        """CREATE TABLE IF NOT EXISTS assessments (
            id TEXT PRIMARY KEY, title TEXT NOT NULL,
            curriculum_version_id TEXT NOT NULL REFERENCES curriculum_versions(id),
            status TEXT NOT NULL, created_by TEXT, created_at TEXT,
            data_source TEXT NOT NULL DEFAULT 'LIVE')""",
        """CREATE TABLE IF NOT EXISTS assessment_items (
            id TEXT PRIMARY KEY, assessment_id TEXT NOT NULL REFERENCES assessments(id),
            item_version_id TEXT NOT NULL REFERENCES item_versions(id), position INTEGER NOT NULL,
            UNIQUE(assessment_id, position))""",
        """CREATE TABLE IF NOT EXISTS attempts (
            id TEXT PRIMARY KEY, assessment_id TEXT NOT NULL REFERENCES assessments(id),
            student_id TEXT NOT NULL, submitted_at TEXT,
            support_context TEXT NOT NULL DEFAULT 'UNKNOWN', created_by TEXT, created_at TEXT)""",
        """CREATE TABLE IF NOT EXISTS item_responses (
            id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES attempts(id),
            assessment_item_id TEXT NOT NULL REFERENCES assessment_items(id),
            item_version_id TEXT NOT NULL REFERENCES item_versions(id),
            score DOUBLE PRECISION NOT NULL, maximum_score DOUBLE PRECISION NOT NULL,
            verification_status TEXT, evidence_granularity TEXT NOT NULL DEFAULT 'ITEM',
            data_source TEXT NOT NULL DEFAULT 'LIVE', row_version INTEGER NOT NULL DEFAULT 1,
            scored_by TEXT, scored_at TEXT, note TEXT,
            UNIQUE(attempt_id, assessment_item_id),
            CHECK(score >= 0 AND score <= maximum_score))""",
        """CREATE TABLE IF NOT EXISTS rubric_scores (
            id TEXT PRIMARY KEY, item_response_id TEXT NOT NULL REFERENCES item_responses(id),
            criterion_code TEXT NOT NULL, score DOUBLE PRECISION NOT NULL,
            maximum_score DOUBLE PRECISION NOT NULL, note TEXT)""",
        """CREATE TABLE IF NOT EXISTS legacy_migration_map (
            id TEXT PRIMARY KEY, legacy_source_type TEXT NOT NULL, legacy_source_id TEXT NOT NULL,
            migration_version TEXT NOT NULL, target_type TEXT NOT NULL, target_id TEXT NOT NULL,
            mapping_status TEXT NOT NULL, mapping_note TEXT, migrated_at TEXT,
            UNIQUE(legacy_source_type, legacy_source_id, migration_version))""",
        """CREATE TABLE IF NOT EXISTS model_definitions (
            id TEXT PRIMARY KEY, model_name TEXT NOT NULL, model_version TEXT NOT NULL,
            parameter_config TEXT, code_version TEXT, status TEXT NOT NULL, created_at TEXT)""",
        """CREATE TABLE IF NOT EXISTS model_runs (
            id TEXT PRIMARY KEY, model_definition_id TEXT NOT NULL REFERENCES model_definitions(id),
            student_id TEXT, knowledge_point_id TEXT, scope TEXT NOT NULL, as_of TEXT,
            input_data_hash TEXT, status TEXT NOT NULL, started_at TEXT, completed_at TEXT,
            error_message TEXT, idempotency_key TEXT NOT NULL UNIQUE,
            record_count INTEGER NOT NULL DEFAULT 0)""",
        """CREATE TABLE IF NOT EXISTS mastery_evidence (
            id TEXT PRIMARY KEY, student_id TEXT NOT NULL, knowledge_point_id TEXT NOT NULL,
            item_response_id TEXT NOT NULL REFERENCES item_responses(id), mapping_version_id TEXT,
            normalized_score DOUBLE PRECISION NOT NULL, mapping_weight DOUBLE PRECISION NOT NULL,
            context_weight DOUBLE PRECISION NOT NULL, attempt_weight DOUBLE PRECISION NOT NULL,
            validity_weight DOUBLE PRECISION NOT NULL, base_weight DOUBLE PRECISION NOT NULL,
            evidence_date TEXT, source_type TEXT NOT NULL, source_id TEXT NOT NULL,
            policy_version TEXT NOT NULL, model_run_id TEXT REFERENCES model_runs(id), created_at TEXT)""",
        """CREATE TABLE IF NOT EXISTS mastery_snapshots (
            id TEXT PRIMARY KEY, model_run_id TEXT NOT NULL REFERENCES model_runs(id),
            student_id TEXT NOT NULL, knowledge_point_id TEXT NOT NULL,
            posterior_alpha DOUBLE PRECISION NOT NULL, posterior_beta DOUBLE PRECISION NOT NULL,
            mastery_mean DOUBLE PRECISION NOT NULL, credible_interval_lower DOUBLE PRECISION NOT NULL,
            credible_interval_upper DOUBLE PRECISION NOT NULL, credible_interval_width DOUBLE PRECISION NOT NULL,
            effective_evidence_weight DOUBLE PRECISION NOT NULL, raw_response_count INTEGER NOT NULL,
            distinct_item_count INTEGER NOT NULL, distinct_assessment_count INTEGER NOT NULL,
            distinct_date_count INTEGER NOT NULL, independent_count INTEGER NOT NULL,
            delayed_independent_count INTEGER NOT NULL, status TEXT NOT NULL,
            policy_version TEXT NOT NULL, model_version TEXT NOT NULL, calculated_at TEXT,
            UNIQUE(model_run_id, student_id, knowledge_point_id))""",
        """CREATE TABLE IF NOT EXISTS outbox_events (
            id TEXT PRIMARY KEY, event_type TEXT NOT NULL, aggregate_type TEXT NOT NULL,
            aggregate_id TEXT NOT NULL, payload TEXT NOT NULL, idempotency_key TEXT NOT NULL UNIQUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), processed_at TIMESTAMPTZ,
            attempt_count INTEGER NOT NULL DEFAULT 0, last_error TEXT, lease_token TEXT,
            lease_until TIMESTAMPTZ)""",
        """CREATE TABLE IF NOT EXISTS audit_events (
            id TEXT PRIMARY KEY, actor_id TEXT, action TEXT NOT NULL, entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL, before_json TEXT, after_json TEXT, request_id TEXT, created_at TEXT)""",
        """CREATE INDEX IF NOT EXISTS idx_outbox_unprocessed
            ON outbox_events(created_at, id) WHERE processed_at IS NULL""",
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_outbox_active_lease
            ON outbox_events(id, lease_token) WHERE processed_at IS NULL AND lease_token IS NOT NULL""",
        """CREATE INDEX IF NOT EXISTS idx_mastery_evidence_subject
            ON mastery_evidence(student_id, knowledge_point_id, evidence_date)""",
    ]
    for statement in statements:
        op.execute(statement)


def downgrade() -> None:
    for table in (
        "audit_events", "outbox_events", "mastery_snapshots", "mastery_evidence",
        "model_runs", "model_definitions", "legacy_migration_map", "rubric_scores",
        "item_responses", "attempts", "assessment_items", "assessments",
        "item_knowledge_mappings", "item_versions", "items",
        "knowledge_point_links", "curriculum_versions",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
