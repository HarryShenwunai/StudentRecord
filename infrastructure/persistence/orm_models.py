"""SQLAlchemy mappings for the additive assessment and mastery schema."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Float, ForeignKey, Integer, String,
    Text, UniqueConstraint, func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base for tables introduced by assessment/mastery migrations."""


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
    maximum_score: Mapped[float] = mapped_column(Float, nullable=False)
    is_immutable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[Optional[str]] = mapped_column(Text)


class ItemKnowledgeMapping(Base):
    __tablename__ = "item_knowledge_mappings"
    __table_args__ = (CheckConstraint("weight > 0"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    item_version_id: Mapped[str] = mapped_column(ForeignKey("item_versions.id"), nullable=False)
    knowledge_point_id: Mapped[str] = mapped_column(Text, nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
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
    score: Mapped[float] = mapped_column(Float, nullable=False)
    maximum_score: Mapped[float] = mapped_column(Float, nullable=False)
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
    score: Mapped[float] = mapped_column(Float, nullable=False)
    maximum_score: Mapped[float] = mapped_column(Float, nullable=False)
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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    lease_token: Mapped[Optional[str]] = mapped_column(Text)
    lease_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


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
