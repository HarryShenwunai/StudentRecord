"""SQLAlchemy mappings for the additive assessment and mastery schema."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, Numeric,
    String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Single metadata registry for legacy and additive application tables.

    The first release of the application used ``db/schema.sql`` and a
    hand-written psycopg store.  Keeping all tables in one SQLAlchemy metadata
    object lets the test backend use the same schema as production while the
    compatibility store is migrated one bounded area at a time.
    """


# ---------------------------------------------------------------------------
# Classic application/auth tables
# ---------------------------------------------------------------------------


class Student(Base):
    __tablename__ = "students"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    create_time: Mapped[str] = mapped_column(Text, nullable=False, default="")
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(Text, nullable=False, default="")
    grade: Mapped[str] = mapped_column(Text, nullable=False, default="")
    birth_date: Mapped[str] = mapped_column(Text, nullable=False, default="")
    gender: Mapped[str] = mapped_column(Text, nullable=False, default="")


class Homework(Base):
    __tablename__ = "homeworks"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    stu_id: Mapped[str] = mapped_column(Text, nullable=False)
    date: Mapped[str] = mapped_column(Text, nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    accuracy: Mapped[float] = mapped_column(Float, nullable=False)
    performance: Mapped[str] = mapped_column(Text, nullable=False, default="")
    module_name: Mapped[str] = mapped_column(Text, nullable=False, default="")


class Defect(Base):
    __tablename__ = "defects"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    stu_id: Mapped[str] = mapped_column(Text, nullable=False)
    module_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    freq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    suggestion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    progress: Mapped[str] = mapped_column(Text, nullable=False, default="Not started")


class KnowledgePoint(Base):
    __tablename__ = "knowledge_points"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    create_time: Mapped[str] = mapped_column(Text, nullable=False, default="")
    parent_id: Mapped[str] = mapped_column(Text, nullable=False, default="")


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    username: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default="")
    email: Mapped[Optional[str]] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False, default="")


class UserPermission(Base):
    __tablename__ = "user_permissions"
    __table_args__ = (UniqueConstraint("user_id", "perm_code"),)

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    perm_code: Mapped[str] = mapped_column(Text, primary_key=True)


class ParentStudent(Base):
    __tablename__ = "parent_students"
    __table_args__ = (UniqueConstraint("user_id", "student_id"),)

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    student_id: Mapped[str] = mapped_column(Text, primary_key=True)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")


class WrongNotebookEntry(Base):
    __tablename__ = "wrong_notebook_entries"
    __table_args__ = (
        UniqueConstraint("object_key"),
        UniqueConstraint("created_by", "client_request_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    stu_id: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    client_request_id: Mapped[str] = mapped_column(Text, nullable=False)
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False, default="")
    image_mime: Mapped[str] = mapped_column(Text, nullable=False, default="image/webp")
    image_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    image_width: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    image_height: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    object_etag: Mapped[str] = mapped_column(Text, nullable=False, default="")
    upload_status: Mapped[str] = mapped_column(Text, nullable=False, default="issued")
    ai_status: Mapped[str] = mapped_column(Text, nullable=False, default="waiting_upload")
    ai_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    ai_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_token: Mapped[str] = mapped_column(Text, nullable=False, default="")
    lease_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    ai_markdown: Mapped[str] = mapped_column(Text, nullable=False, default="")
    markdown: Mapped[str] = mapped_column(Text, nullable=False, default="")
    markdown_source: Mapped[str] = mapped_column(Text, nullable=False, default="none")
    ai_model: Mapped[str] = mapped_column(Text, nullable=False, default="")
    prompt_version: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ai_error_code: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ai_error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    ai_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    ai_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    object_delete_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_cleanup_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    cleanup_lease_token: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cleanup_lease_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class AssessmentPayload(Base):
    """Lossless JSON envelope for fields not present in the v2 SQL tables.

    The application service DTOs intentionally remain small and backwards
    compatible while the normalized tables evolve.  This envelope lets the
    SQLite test backend and the migration bridge round-trip those DTO fields
    without reintroducing a dict-only production store.
    """

    __tablename__ = "assessment_payloads"
    __table_args__ = (UniqueConstraint("entity_type", "entity_id"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)


class CurriculumVersion(Base):
    __tablename__ = "curriculum_versions"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class KnowledgePointLink(Base):
    __tablename__ = "knowledge_point_links"
    __table_args__ = (UniqueConstraint("curriculum_version_id", "knowledge_point_id"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    curriculum_version_id: Mapped[str] = mapped_column(ForeignKey("curriculum_versions.id"), nullable=False)
    knowledge_point_id: Mapped[str] = mapped_column(Text, nullable=False)
    parent_id: Mapped[Optional[str]] = mapped_column(Text)
    code: Mapped[Optional[str]] = mapped_column(Text)


class Item(Base):
    __tablename__ = "items"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    code: Mapped[Optional[str]] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class ItemVersion(Base):
    __tablename__ = "item_versions"
    __table_args__ = (UniqueConstraint("item_id", "version_no"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    maximum_score: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    is_immutable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class ItemKnowledgeMapping(Base):
    __tablename__ = "item_knowledge_mappings"
    __table_args__ = (CheckConstraint("weight > 0"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    item_version_id: Mapped[str] = mapped_column(ForeignKey("item_versions.id"), nullable=False)
    knowledge_point_id: Mapped[str] = mapped_column(Text, nullable=False)
    weight: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    mapping_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class Assessment(Base):
    __tablename__ = "assessments"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    curriculum_version_id: Mapped[str] = mapped_column(ForeignKey("curriculum_versions.id"), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[str]] = mapped_column(Text)
    data_source: Mapped[str] = mapped_column(Text, nullable=False, default="LIVE")


class AssessmentItem(Base):
    __tablename__ = "assessment_items"
    __table_args__ = (UniqueConstraint("assessment_id", "position"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("assessments.id"), nullable=False)
    item_version_id: Mapped[str] = mapped_column(ForeignKey("item_versions.id"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)


class Attempt(Base):
    __tablename__ = "attempts"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("assessments.id"), nullable=False)
    student_id: Mapped[str] = mapped_column(Text, nullable=False)
    submitted_at: Mapped[Optional[str]] = mapped_column(Text)
    support_context: Mapped[str] = mapped_column(Text, nullable=False, default="UNKNOWN")
    created_by: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class ItemResponse(Base):
    __tablename__ = "item_responses"
    __table_args__ = (
        UniqueConstraint("attempt_id", "assessment_item_id"),
        CheckConstraint("score >= 0 AND score <= maximum_score"),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("attempts.id"), nullable=False)
    assessment_item_id: Mapped[str] = mapped_column(ForeignKey("assessment_items.id"), nullable=False)
    item_version_id: Mapped[str] = mapped_column(ForeignKey("item_versions.id"), nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    maximum_score: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    verification_status: Mapped[Optional[str]] = mapped_column(Text)
    evidence_granularity: Mapped[str] = mapped_column(Text, nullable=False, default="ITEM")
    data_source: Mapped[str] = mapped_column(Text, nullable=False, default="LIVE")
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    scored_by: Mapped[Optional[str]] = mapped_column(Text)
    scored_at: Mapped[Optional[str]] = mapped_column(Text)
    note: Mapped[Optional[str]] = mapped_column(Text)


class RubricScore(Base):
    __tablename__ = "rubric_scores"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    item_response_id: Mapped[str] = mapped_column(ForeignKey("item_responses.id"), nullable=False)
    criterion_code: Mapped[str] = mapped_column(Text, nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    maximum_score: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text)


class LegacyMigrationMap(Base):
    __tablename__ = "legacy_migration_map"
    __table_args__ = (UniqueConstraint("legacy_source_type", "legacy_source_id", "migration_version"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    legacy_source_type: Mapped[str] = mapped_column(Text, nullable=False)
    legacy_source_id: Mapped[str] = mapped_column(Text, nullable=False)
    migration_version: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[str] = mapped_column(Text, nullable=False)
    mapping_status: Mapped[str] = mapped_column(Text, nullable=False)
    mapping_note: Mapped[Optional[str]] = mapped_column(Text)
    migrated_at: Mapped[Optional[str]] = mapped_column(Text)


class ModelDefinition(Base):
    __tablename__ = "model_definitions"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    model_version: Mapped[str] = mapped_column(Text, nullable=False)
    parameter_config: Mapped[Optional[str]] = mapped_column(Text)
    code_version: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class ModelRun(Base):
    __tablename__ = "model_runs"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    model_definition_id: Mapped[str] = mapped_column(ForeignKey("model_definitions.id"), nullable=False)
    student_id: Mapped[Optional[str]] = mapped_column(Text)
    knowledge_point_id: Mapped[Optional[str]] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    as_of: Mapped[Optional[str]] = mapped_column(Text)
    input_data_hash: Mapped[Optional[str]] = mapped_column(Text)
    policy_hash: Mapped[Optional[str]] = mapped_column(Text)
    code_hash: Mapped[Optional[str]] = mapped_column(Text)
    dependency_hash: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[Optional[str]] = mapped_column(Text)
    completed_at: Mapped[Optional[str]] = mapped_column(Text)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    record_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class MasteryEvidence(Base):
    __tablename__ = "mastery_evidence"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    student_id: Mapped[str] = mapped_column(Text, nullable=False)
    knowledge_point_id: Mapped[str] = mapped_column(Text, nullable=False)
    item_response_id: Mapped[str] = mapped_column(ForeignKey("item_responses.id"), nullable=False)
    mapping_version_id: Mapped[Optional[str]] = mapped_column(Text)
    normalized_score: Mapped[float] = mapped_column(Float, nullable=False)
    mapping_weight: Mapped[float] = mapped_column(Float, nullable=False)
    context_weight: Mapped[float] = mapped_column(Float, nullable=False)
    attempt_weight: Mapped[float] = mapped_column(Float, nullable=False)
    validity_weight: Mapped[float] = mapped_column(Float, nullable=False)
    base_weight: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_date: Mapped[Optional[str]] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[str] = mapped_column(Text, nullable=False)
    policy_version: Mapped[str] = mapped_column(Text, nullable=False)
    model_run_id: Mapped[Optional[str]] = mapped_column(ForeignKey("model_runs.id"))
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class MasterySnapshot(Base):
    __tablename__ = "mastery_snapshots"
    __table_args__ = (UniqueConstraint("model_run_id", "student_id", "knowledge_point_id"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    model_run_id: Mapped[str] = mapped_column(ForeignKey("model_runs.id"), nullable=False)
    student_id: Mapped[str] = mapped_column(Text, nullable=False)
    knowledge_point_id: Mapped[str] = mapped_column(Text, nullable=False)
    posterior_alpha: Mapped[float] = mapped_column(Float, nullable=False)
    posterior_beta: Mapped[float] = mapped_column(Float, nullable=False)
    mastery_mean: Mapped[float] = mapped_column(Float, nullable=False)
    credible_interval_lower: Mapped[float] = mapped_column(Float, nullable=False)
    credible_interval_upper: Mapped[float] = mapped_column(Float, nullable=False)
    credible_interval_width: Mapped[float] = mapped_column(Float, nullable=False)
    effective_evidence_weight: Mapped[float] = mapped_column(Float, nullable=False)
    raw_response_count: Mapped[int] = mapped_column(Integer, nullable=False)
    distinct_item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    distinct_assessment_count: Mapped[int] = mapped_column(Integer, nullable=False)
    distinct_date_count: Mapped[int] = mapped_column(Integer, nullable=False)
    independent_count: Mapped[int] = mapped_column(Integer, nullable=False)
    delayed_independent_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    policy_version: Mapped[str] = mapped_column(Text, nullable=False)
    model_version: Mapped[str] = mapped_column(Text, nullable=False)
    calculated_at: Mapped[Optional[str]] = mapped_column(Text)


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    aggregate_type: Mapped[str] = mapped_column(Text, nullable=False)
    aggregate_id: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    retry_of_event_id: Mapped[Optional[str]] = mapped_column(Text)
    lineage_id: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text, nullable=False, default="QUEUED", server_default="QUEUED")
    available_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), server_default=func.now())
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # ``attempt_count`` is retained for 0001/0002 compatibility; ``attempts``
    # is the explicit public name used by the worker contract.
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    lease_token: Mapped[Optional[str]] = mapped_column(Text)
    lease_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    dead_lettered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    actor_id: Mapped[Optional[str]] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[str] = mapped_column(Text, nullable=False)
    before_json: Mapped[Optional[str]] = mapped_column(Text)
    after_json: Mapped[Optional[str]] = mapped_column(Text)
    request_id: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class WorkerHeartbeat(Base):
    """Liveness record used by readiness and the admin jobs view."""

    __tablename__ = "worker_heartbeats"
    __table_args__ = (UniqueConstraint("worker_type", "instance_id"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    worker_type: Mapped[str] = mapped_column(Text, nullable=False)
    instance_id: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# ---------------------------------------------------------------------------
# Diagnosis, ability profile, intervention and mastery override tables
# ---------------------------------------------------------------------------


class ErrorObservation(Base):
    """A normalized observation of a student's error or learning behaviour."""

    __tablename__ = "error_observations"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), nullable=False)
    item_response_id: Mapped[Optional[str]] = mapped_column(ForeignKey("item_responses.id"))
    knowledge_point_id: Mapped[Optional[str]] = mapped_column(ForeignKey("knowledge_points.id"))
    observed_at: Mapped[Optional[str]] = mapped_column(Text)
    observation_date: Mapped[Optional[str]] = mapped_column(Text)
    observation_type: Mapped[str] = mapped_column(Text, nullable=False, default="ERROR")
    details_json: Mapped[Optional[str]] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text, nullable=False, default="ASSESSMENT")
    source_id: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class AIOutput(Base):
    """Immutable AI response retained for review/audit only."""

    __tablename__ = "ai_outputs"
    __table_args__ = (
        CheckConstraint("status = 'PENDING_REVIEW'", name="ck_ai_output_pending_review"),
        CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="ck_ai_output_confidence"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    observation_id: Mapped[str] = mapped_column(ForeignKey("error_observations.id"), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    raw_json: Mapped[Optional[str]] = mapped_column(Text)
    model_name: Mapped[Optional[str]] = mapped_column(Text)
    model_version: Mapped[Optional[str]] = mapped_column(Text)
    confidence: Mapped[Optional[float]] = mapped_column(Float)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDING_REVIEW")
    created_at: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[str]] = mapped_column(Text)


class ErrorDiagnosis(Base):
    """Current diagnosis projection; revisions preserve every teacher edit."""

    __tablename__ = "error_diagnoses"
    __table_args__ = (
        Index(
            "uq_error_diagnosis_active_primary", "observation_id", unique=True,
            sqlite_where=text("primary_key = 1 AND status NOT IN ('REJECTED','ARCHIVED')"),
            postgresql_where=text("primary_key = TRUE AND status NOT IN ('REJECTED','ARCHIVED')"),
        ),
        CheckConstraint("status IN ('PENDING_REVIEW','CONFIRMED','REJECTED','ARCHIVED')", name="ck_error_diagnosis_status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    observation_id: Mapped[str] = mapped_column(ForeignKey("error_observations.id"), nullable=False)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), nullable=False)
    diagnosis_type: Mapped[str] = mapped_column(Text, nullable=False)
    concept: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDING_REVIEW")
    primary_key: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    current_revision_id: Mapped[Optional[str]] = mapped_column(Text)
    ai_output_id: Mapped[Optional[str]] = mapped_column(ForeignKey("ai_outputs.id"))
    created_at: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[Optional[str]] = mapped_column(Text)


class DiagnosisRevision(Base):
    """Append-only teacher review lineage for one diagnosis."""

    __tablename__ = "diagnosis_revisions"
    __table_args__ = (
        UniqueConstraint("diagnosis_id", "revision_no"),
        CheckConstraint("status IN ('PENDING_REVIEW','CONFIRMED','REJECTED','ARCHIVED')", name="ck_diagnosis_revision_status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    diagnosis_id: Mapped[str] = mapped_column(ForeignKey("error_diagnoses.id"), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    lineage_id: Mapped[str] = mapped_column(Text, nullable=False)
    diagnosis_type: Mapped[str] = mapped_column(Text, nullable=False)
    concept: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[Optional[str]] = mapped_column(Text)
    actor_id: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class AbilityDimension(Base):
    __tablename__ = "ability_dimensions"
    __table_args__ = (UniqueConstraint("code"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class AbilityDimensionVersion(Base):
    __tablename__ = "ability_dimension_versions"
    __table_args__ = (
        UniqueConstraint("dimension_id", "version_no"),
        CheckConstraint("status IN ('DRAFT','APPROVED','ACTIVE','RETIRED')", name="ck_ability_dimension_version_status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    dimension_id: Mapped[str] = mapped_column(ForeignKey("ability_dimensions.id"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="DRAFT")
    approved_by: Mapped[Optional[str]] = mapped_column(Text)
    approved_at: Mapped[Optional[str]] = mapped_column(Text)
    effective_from: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class KnowledgeAbilityMapping(Base):
    __tablename__ = "knowledge_ability_mappings"
    __table_args__ = (
        UniqueConstraint("dimension_version_id", "knowledge_point_id"),
        CheckConstraint("weight > 0 AND weight <= 1", name="ck_knowledge_ability_mapping_weight"),
        CheckConstraint("status IN ('PENDING_APPROVAL','APPROVED','RETIRED')", name="ck_knowledge_ability_mapping_status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    dimension_version_id: Mapped[str] = mapped_column(ForeignKey("ability_dimension_versions.id"), nullable=False)
    knowledge_point_id: Mapped[str] = mapped_column(ForeignKey("knowledge_points.id"), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    mapping_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDING_APPROVAL")
    approved_by: Mapped[Optional[str]] = mapped_column(Text)
    approved_at: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class AbilitySnapshot(Base):
    __tablename__ = "ability_snapshots"
    __table_args__ = (
        UniqueConstraint("student_id", "dimension_version_id", "calculated_at"),
        CheckConstraint("status IN ('READY','INSUFFICIENT_EVIDENCE')", name="ck_ability_snapshot_status"),
        CheckConstraint("coverage >= 0 AND coverage <= 1", name="ck_ability_snapshot_coverage"),
        CheckConstraint("score IS NULL OR (score >= 0 AND score <= 1)", name="ck_ability_snapshot_score"),
        CheckConstraint("interval_lower IS NULL OR (interval_lower >= 0 AND interval_lower <= 1)", name="ck_ability_snapshot_interval_lower"),
        CheckConstraint("interval_upper IS NULL OR (interval_upper >= 0 AND interval_upper <= 1)", name="ck_ability_snapshot_interval_upper"),
        CheckConstraint("interval_lower IS NULL OR interval_upper IS NULL OR interval_lower <= interval_upper", name="ck_ability_snapshot_interval_order"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), nullable=False)
    dimension_version_id: Mapped[str] = mapped_column(ForeignKey("ability_dimension_versions.id"), nullable=False)
    calculated_at: Mapped[Optional[str]] = mapped_column(Text)
    score: Mapped[Optional[float]] = mapped_column(Float)
    interval_lower: Mapped[Optional[float]] = mapped_column(Float)
    interval_upper: Mapped[Optional[float]] = mapped_column(Float)
    coverage: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    evidence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    assessment_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    distinct_date_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    trend: Mapped[Optional[float]] = mapped_column(Float)
    volatility_mad: Mapped[Optional[float]] = mapped_column(Float)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="INSUFFICIENT_EVIDENCE")
    model_run_id: Mapped[Optional[str]] = mapped_column(ForeignKey("model_runs.id"))
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class Intervention(Base):
    __tablename__ = "interventions"
    __table_args__ = (
        CheckConstraint("status IN ('PLANNED','ACTIVE','PAUSED','COMPLETED','CANCELLED')", name="ck_intervention_status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), nullable=False)
    diagnosis_id: Mapped[Optional[str]] = mapped_column(ForeignKey("error_diagnoses.id"))
    ability_snapshot_id: Mapped[Optional[str]] = mapped_column(ForeignKey("ability_snapshots.id"))
    plan: Mapped[str] = mapped_column(Text, nullable=False)
    owner_id: Mapped[Optional[str]] = mapped_column(Text)
    due_date: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PLANNED")
    teacher_note: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[Optional[str]] = mapped_column(Text)


class Followup(Base):
    __tablename__ = "followups"
    __table_args__ = (
        CheckConstraint("status IN ('PLANNED','DUE','COMPLETED','MISSED')", name="ck_followup_status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    intervention_id: Mapped[str] = mapped_column(ForeignKey("interventions.id"), nullable=False)
    scheduled_at: Mapped[Optional[str]] = mapped_column(Text)
    retest_response_id: Mapped[Optional[str]] = mapped_column(ForeignKey("item_responses.id"))
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PLANNED")
    qualitative_note: Mapped[Optional[str]] = mapped_column(Text)
    teacher_id: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class MasteryOverride(Base):
    __tablename__ = "mastery_overrides"
    __table_args__ = (
        CheckConstraint("override_value >= 0 AND override_value <= 1", name="ck_mastery_override_value"),
        CheckConstraint("calculated_value IS NULL OR (calculated_value >= 0 AND calculated_value <= 1)", name="ck_mastery_override_calculated"),
        CheckConstraint("effective_value IS NULL OR (effective_value >= 0 AND effective_value <= 1)", name="ck_mastery_override_effective"),
        CheckConstraint("status IN ('PENDING_APPROVAL','APPROVED','REVOKED','CALCULATED')", name="ck_mastery_override_status"),
        CheckConstraint("expires_at > effective_from", name="ck_mastery_override_window"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), nullable=False)
    knowledge_point_id: Mapped[str] = mapped_column(ForeignKey("knowledge_points.id"), nullable=False)
    calculated_value: Mapped[Optional[float]] = mapped_column(Float)
    override_value: Mapped[float] = mapped_column(Float, nullable=False)
    effective_value: Mapped[Optional[float]] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    proposer_id: Mapped[str] = mapped_column(Text, nullable=False)
    approver_id: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDING_APPROVAL")
    effective_from: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    revoked_at: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[Optional[str]] = mapped_column(Text)


# ---------------------------------------------------------------------------
# Parent workspace, capability preferences and private media
# ---------------------------------------------------------------------------


class UserCapabilityPreference(Base):
    """An explicit per-user capability choice.

    ``choice`` is deliberately constrained to the three supported modes.  A
    small opaque ``value`` field stores non-capability UI preferences (for
    example the last linked child) without exposing settings as environment
    variables or browser-only state.
    """

    __tablename__ = "user_capability_preferences"
    __table_args__ = (
        UniqueConstraint("user_id", "capability", name="uq_user_capability_preference"),
        CheckConstraint("choice IN ('external','local','disabled')", name="ck_capability_preference_choice"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    capability: Mapped[str] = mapped_column(Text, nullable=False)
    choice: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[Optional[str]] = mapped_column(Text)
    selected_at: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[Optional[str]] = mapped_column(Text)


class PrivateMediaObject(Base):
    """Metadata for a private image; bytes live behind ObjectStorage."""

    __tablename__ = "private_media_objects"
    __table_args__ = (
        CheckConstraint("backend IN ('local','r2','s3')", name="ck_private_media_backend"),
        CheckConstraint("status IN ('ACTIVE','DELETED','PENDING_REVIEW')", name="ck_private_media_status"),
        CheckConstraint("size_bytes > 0 AND size_bytes <= 52428800", name="ck_private_media_size"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False, default="user")
    scope_id: Mapped[Optional[str]] = mapped_column(Text)
    backend: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    object_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    retention_until: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="ACTIVE")
    deleted_at: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class FeatureGroupConfig(Base):
    """Administrator-controlled feature group state and readiness reason."""

    __tablename__ = "feature_group_configs"
    __table_args__ = (
        UniqueConstraint("group_key", name="uq_feature_group_config_key"),
        CheckConstraint("group_key IN ('assessment_mastery','diagnosis_intervention','ability_profile','parent_workspace')", name="ck_feature_group_key"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    group_key: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    force_off: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    readiness: Mapped[str] = mapped_column(Text, nullable=False, default="NOT_READY")
    reason: Mapped[Optional[str]] = mapped_column(Text)
    updated_by: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[Optional[str]] = mapped_column(Text)


class ManualMediaReview(Base):
    """Normalized draft/review record for local photo and notebook workflows.

    Uploaded bytes and this draft are created together, while classic
    homework/wrong-notebook facts are published only in the confirmation
    transaction.  The review columns are intentionally scalar so the draft
    is not an opaque JSON source of truth.
    """

    __tablename__ = "manual_media_reviews"
    __table_args__ = (
        CheckConstraint("kind IN ('PHOTO_GRADE','WRONG_NOTEBOOK')", name="ck_manual_review_kind"),
        CheckConstraint("status IN ('PENDING_REVIEW','CONFIRMED','REJECTED')", name="ck_manual_review_status"),
        CheckConstraint("correct IS NULL OR correct >= 0", name="ck_manual_review_correct"),
        CheckConstraint("wrong IS NULL OR wrong >= 0", name="ck_manual_review_wrong"),
        CheckConstraint("total IS NULL OR total > 0", name="ck_manual_review_total"),
        CheckConstraint("total IS NULL OR correct IS NULL OR wrong IS NULL OR correct + wrong <= total", name="ck_manual_review_bounds"),
        CheckConstraint("ai_status IN ('PENDING_REVIEW','CONFIRMED','REJECTED')", name="ck_manual_review_ai_status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    media_id: Mapped[str] = mapped_column(ForeignKey("private_media_objects.id"), nullable=False)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDING_REVIEW")
    date: Mapped[Optional[str]] = mapped_column(Text)
    module_name: Mapped[Optional[str]] = mapped_column(Text)
    content: Mapped[Optional[str]] = mapped_column(Text)
    correct: Mapped[Optional[int]] = mapped_column(Integer)
    wrong: Mapped[Optional[int]] = mapped_column(Integer)
    total: Mapped[Optional[int]] = mapped_column(Integer)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    markdown: Mapped[Optional[str]] = mapped_column(Text)
    # Vision suggestions are isolated from the teacher-authored Markdown and
    # remain pending until an explicit review/apply command.
    ai_markdown: Mapped[Optional[str]] = mapped_column(Text)
    ai_status: Mapped[str] = mapped_column(Text, nullable=False, default="PENDING_REVIEW")
    reviewer_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[Optional[str]] = mapped_column(Text)
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text)
    applied_homework_id: Mapped[Optional[str]] = mapped_column(ForeignKey("homeworks.id"))
    wrong_notebook_entry_id: Mapped[Optional[str]] = mapped_column(ForeignKey("wrong_notebook_entries.id"))
    created_at: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[Optional[str]] = mapped_column(Text)
