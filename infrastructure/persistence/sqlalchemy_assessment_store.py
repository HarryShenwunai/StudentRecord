"""SQLAlchemy-backed assessment adapter used by the web application.

The assessment services currently exchange small dictionaries.  This adapter
keeps that public contract while persisting every write through the shared
SQLAlchemy UoW and normalized v2 tables (with a JSON envelope for DTO fields
that are still being migrated).  It is intentionally separate from the
``MemoryAssessmentStore`` test fake.
"""

from __future__ import annotations

import json
import uuid
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from contextlib import AbstractContextManager
from decimal import Decimal
from typing import Any, Mapping

from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from application.errors import ConflictError, ValidationError
from application.unit_of_work import SqlAlchemyUnitOfWork
from infrastructure.persistence.orm_models import (
    Assessment,
    AssessmentItem,
    AssessmentPayload,
    Attempt,
    Base,
    CurriculumVersion,
    Item,
    ItemKnowledgeMapping,
    ItemVersion,
    ItemResponse,
    RubricScore,
    MasteryEvidence,
    MasterySnapshot,
    ModelDefinition,
    ModelRun,
    OutboxEvent,
    AuditEvent,
)
from infrastructure.persistence.session import create_engine_from_url, get_session_factory
from infrastructure.persistence.schema_readiness import missing_columns, missing_tables
from infrastructure.persistence.errors import SchemaNotReadyError
from infrastructure.persistence.schema_readiness import REQUIRED_TABLES


class SqlAlchemyAssessmentStore:
    """Compatibility-shaped repository facade backed by SQLAlchemy."""

    def __init__(self, database_url: str = "memory://", *, create_schema: bool | None = None,
                 backend: Any | None = None) -> None:
        self.database_url = database_url
        self._owns_engine = backend is None
        if backend is not None:
            self.database_url = getattr(backend, "database_url", database_url)
            self._engine = backend._engine
            self._session_factory = backend._session_factory
        else:
            self._engine = create_engine_from_url(database_url)
            self._session_factory = get_session_factory(self._engine)
            if create_schema is None:
                create_schema = database_url.startswith("sqlite") or database_url == "memory://"
            if create_schema:
                Base.metadata.create_all(self._engine)
        if self.database_url.startswith(("postgresql://", "postgresql+")) or (
            backend is not None and str(self.database_url).startswith("postgresql")
        ):
            absent = tuple(missing_tables(self._engine))
            absent += tuple(missing_columns(self._engine))
            if absent:
                if self._owns_engine:
                    self._engine.dispose()
                raise SchemaNotReadyError(absent, self.database_url)
        self._payload_available = inspect(self._engine).has_table("assessment_payloads")

        self.assessments: dict[str, dict[str, Any]] = {}
        self.assessment_items: dict[str, dict[str, Any]] = {}
        self.attempts: dict[str, dict[str, Any]] = {}
        self.responses: dict[str, dict[str, Any]] = {}
        self.outbox: dict[str, dict[str, Any]] = {}
        self.migration_map: dict[tuple[str, str, str], str] = {}
        self.mastery_snapshots: dict[tuple[str, str], dict[str, Any]] = {}
        self.model_runs: dict[str, dict[str, Any]] = {}
        self._sequence = 0
        self._load_payloads()

    @classmethod
    def from_database_url(cls, database_url: str | None) -> "SqlAlchemyAssessmentStore":
        return cls(database_url or "memory://")

    @classmethod
    def from_backend(cls, backend: Any) -> "SqlAlchemyAssessmentStore":
        """Compose an assessment facade over an existing backend engine/UoW."""
        return cls(getattr(backend, "database_url", "memory://"), backend=backend)

    def new_id(self, prefix: str) -> str:
        self._sequence += 1
        return f"{prefix}-{self._sequence}-{uuid.uuid4().hex[:8]}"

    def transaction(self) -> "AssessmentWriteTransaction":
        """Open one UoW for a compound assessment command.

        The compatibility ``save_*`` methods below intentionally retain their
        historical one-row semantics for older callers.  New application
        commands use this boundary so assessment, response, rubric, audit and
        outbox facts commit (or roll back) together.
        """
        return AssessmentWriteTransaction(self)

    def save_assessment(self, row: Mapping[str, Any]) -> None:
        value = deepcopy(dict(row))
        self.assessments[value["id"]] = value
        with self._uow() as uow:
            assert uow.repositories is not None
            if self._payload_available:
                uow.repositories.payload.upsert("assessment", value["id"], value)
            # ``AssessmentService`` is a compatibility API for legacy
            # imports/tests.  Its memory/SQLite path may bootstrap reference
            # curriculum rows; production AssessmentCommandService requires
            # the Alembic 0009 seed and never creates one at runtime.
            curriculum_id = str(value.get("curriculum_version_id") or "legacy-v1")
            if (
                self.database_url == "memory://"
                or self.database_url.startswith("sqlite")
            ) and uow.session.get(CurriculumVersion, curriculum_id) is None:
                uow.session.add(CurriculumVersion(
                    id=curriculum_id, name=curriculum_id,
                    version=curriculum_id, status="ACTIVE",
                ))
                uow.session.flush()
            self._sync_assessment(uow.session, value)
            uow.commit()

    def save_item(self, row: Mapping[str, Any]) -> None:
        value = deepcopy(dict(row))
        self.assessment_items[value["id"]] = value
        with self._uow() as uow:
            assert uow.repositories is not None
            if self._payload_available:
                uow.repositories.payload.upsert("assessment_item", value["id"], value)
            self._sync_item(uow.session, value)
            uow.commit()

    def save_attempt(self, row: Mapping[str, Any]) -> None:
        value = deepcopy(dict(row))
        self.attempts[value["id"]] = value
        with self._uow() as uow:
            assert uow.repositories is not None
            if self._payload_available:
                uow.repositories.payload.upsert("attempt", value["id"], value)
            self._sync_attempt(uow.session, value)
            uow.commit()

    def save_response(self, row: Mapping[str, Any]) -> None:
        value = deepcopy(dict(row))
        self.responses[value["id"]] = value
        with self._uow() as uow:
            assert uow.repositories is not None
            if self._payload_available:
                uow.repositories.payload.upsert("response", value["id"], value)
            self._sync_response(uow.session, value)
            uow.commit()

    def get_attempt(self, attempt_id: str) -> dict[str, Any] | None:
        row = self.attempts.get(attempt_id)
        return deepcopy(row) if row is not None else None

    def get_response_for_item(
        self, attempt_id: str, assessment_item_id: str
    ) -> dict[str, Any] | None:
        for row in self.responses.values():
            if row.get("attempt_id") == attempt_id and row.get("assessment_item_id") == assessment_item_id:
                return deepcopy(row)
        return None

    def enqueue_outbox(self, row: Mapping[str, Any]) -> None:
        value = deepcopy(dict(row))
        payload = value.get("payload")
        if not isinstance(payload, str):
            value["payload"] = json.dumps(payload or {}, ensure_ascii=False, default=_json_default)
        self.outbox[value["id"]] = value
        with self._uow() as uow:
            assert uow.repositories is not None
            canonical = uow.repositories.outbox.enqueue(value)
            value.update({
                "status": canonical.status,
                "available_at": canonical.available_at,
                "attempts": canonical.attempts,
                "retry_of_event_id": canonical.retry_of_event_id,
                "lineage_id": canonical.lineage_id,
                "dead_lettered_at": canonical.dead_lettered_at,
            })
            uow.commit()

    def claim_events(self, limit: int, worker_id: str, lease_seconds: int) -> list[dict[str, Any]]:
        with self._uow() as uow:
            assert uow.repositories is not None
            rows = uow.repositories.outbox.claim_batch(limit, worker_id, lease_seconds)
            uow.commit()
        claimed = []
        for row in rows:
            value = dict(row)
            value["payload"] = _decode_payload(value.get("payload"))
            self.outbox[value["id"]] = deepcopy(value)
            claimed.append(deepcopy(value))
        return claimed

    def complete_event(self, event_id: str, worker_id: str) -> None:
        with self._uow() as uow:
            assert uow.repositories is not None
            ok = uow.repositories.outbox.mark_done(event_id, worker_id)
            uow.commit()
        if ok and event_id in self.outbox:
            row = self.outbox[event_id]
            row["processed_at"] = datetime.now(timezone.utc)
            row["status"] = "DONE"
            row["available_at"] = None
            row["lease_token"] = ""
            row["lease_until"] = None

    def fail_event(self, event_id: str, worker_id: str, error: str) -> None:
        with self._uow() as uow:
            assert uow.repositories is not None
            ok = uow.repositories.outbox.mark_failed(event_id, worker_id, error)
            uow.commit()
        if ok and event_id in self.outbox:
            row = self.outbox[event_id]
            row["attempt_count"] = int(row.get("attempt_count", 0)) + 1
            row["attempts"] = max(int(row.get("attempts", 0)), row["attempt_count"])
            row["last_error"] = error
            row["lease_token"] = ""
            if row["attempts"] >= 5:
                row["status"] = "DEAD_LETTER"
                row["dead_lettered_at"] = datetime.now(timezone.utc)
                row["lease_until"] = None
                row["available_at"] = None
            else:
                row["status"] = "FAILED_RETRYABLE"
                row["lease_until"] = datetime.now(timezone.utc) + timedelta(seconds=30)
                row["available_at"] = row["lease_until"]

    def save_model_run(self, key: str, row: Mapping[str, Any]) -> None:
        value = deepcopy(dict(row))
        self.model_runs[key] = value
        with self._uow() as uow:
            assert uow.repositories is not None
            if self._payload_available:
                uow.repositories.payload.upsert("model_run", key, value)
            self._sync_model_run(uow.session, value)
            uow.commit()

    def save_snapshot(self, key: tuple[str, str], row: Mapping[str, Any]) -> None:
        value = deepcopy(dict(row))
        self.mastery_snapshots[key] = value
        with self._uow() as uow:
            assert uow.repositories is not None
            if self._payload_available:
                uow.repositories.payload.upsert("mastery_snapshot", "|".join(key), value)
            self._sync_snapshot(uow.session, value)
            uow.commit()

    def persist_model_run_in_session(self, session, key: str, row: Mapping[str, Any]) -> None:
        """Persist a model run using a caller-owned UoW (worker path)."""
        value = deepcopy(dict(row))
        self.model_runs[key] = value
        if self._payload_available:
            # The payload is optional; normalized facts below are authoritative.
            bundle = getattr(session, "_application_payload_repository", None)
            if bundle is not None:
                bundle.upsert("model_run", key, value)
        self._sync_model_run(session, value)
        session.flush()

    def persist_snapshot_in_session(self, session, key: tuple[str, str], row: Mapping[str, Any]) -> None:
        """Persist a mastery run snapshot without opening a nested session."""
        value = deepcopy(dict(row))
        self.mastery_snapshots[key] = value
        self._sync_snapshot(session, value)

    def close(self) -> None:
        if self._owns_engine:
            self._engine.dispose()

    def _uow(self) -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(self._session_factory, engine=self._engine)

    @property
    def uow_factory(self):
        """Public composition hook; callers do not reach into the UoW."""
        return self._uow

    def _load_payloads(self) -> None:
        payload_rows: list[tuple[str, str, str]] = []
        if not self._payload_available:
            self._load_normalized_facts()
            return
        try:
            with self._uow() as uow:
                assert uow.repositories is not None
                rows = uow.repositories.payload.all()
                payload_rows = [
                    (row.entity_type, row.entity_id, row.payload) for row in rows
                ]
                # read-only context still has a transaction; explicitly roll
                # back so no accidental commit is possible during hydration.
                uow.rollback()
        except SQLAlchemyError:
            # A present envelope table failing to read indicates a broken
            # schema/connection; do not silently start with an empty cache.
            raise
        for entity_type, entity_id, payload in payload_rows:
            value = _decode_payload(payload)
            if entity_type == "assessment":
                self.assessments[entity_id] = value
            elif entity_type == "assessment_item":
                self.assessment_items[entity_id] = value
            elif entity_type == "attempt":
                self.attempts[entity_id] = value
            elif entity_type == "response":
                self.responses[entity_id] = value
            elif entity_type == "model_run":
                self.model_runs[entity_id] = value
            elif entity_type == "mastery_snapshot":
                student_id, kp_id = entity_id.split("|", 1)
                self.mastery_snapshots[(student_id, kp_id)] = value
            self._sequence += 1
        self._load_normalized_facts()
        try:
            with self._uow() as uow:
                assert uow.repositories is not None
                for row in uow.session.scalars(select(OutboxEvent)):
                    value = {
                        "id": row.id,
                        "event_type": row.event_type,
                        "aggregate_type": row.aggregate_type,
                        "aggregate_id": row.aggregate_id,
                        "payload": _decode_payload(row.payload),
                        "idempotency_key": row.idempotency_key,
                        "retry_of_event_id": row.retry_of_event_id,
                        "lineage_id": row.lineage_id,
                        "created_at": row.created_at,
                        "processed_at": row.processed_at,
                        "status": row.status,
                        "available_at": row.available_at,
                        "attempt_count": row.attempt_count,
                        "attempts": row.attempts,
                        "last_error": row.last_error,
                        "lease_token": row.lease_token or "",
                        "lease_until": row.lease_until,
                        "dead_lettered_at": row.dead_lettered_at,
                    }
                    self.outbox[row.id] = value
                uow.rollback()
        except SQLAlchemyError:
            raise

    def _sync_assessment(self, session, row: Mapping[str, Any]) -> None:
        curriculum_id = str(row.get("curriculum_version_id") or "legacy-v1")
        curriculum = session.get(CurriculumVersion, curriculum_id)
        if curriculum is None:
            # Curriculum rows are migration-owned reference data.  Creating
            # one while writing an assessment would hide a bad import and
            # create an orphan evidence stream.
            raise ValidationError("curriculum version not found")
        existing = session.get(Assessment, row["id"])
        if existing is None:
            session.add(Assessment(
                id=row["id"], title=str(row.get("title", "")),
                curriculum_version_id=curriculum_id,
                status=str(row.get("status", "DRAFT")),
                created_by=row.get("teacher_id") or row.get("created_by"),
                created_at=_string(row.get("created_at")),
                data_source=str(row.get("data_source", "LIVE")),
            ))

    def _sync_item(self, session, row: Mapping[str, Any]) -> None:
        item_id = f"item-{row['id']}"
        version_id = f"version-{row['id']}"
        if session.get(Item, item_id) is None:
            session.add(Item(id=item_id, title=str(row.get("prompt", "")), status="ACTIVE"))
        if session.get(ItemVersion, version_id) is None:
            session.add(ItemVersion(
                id=version_id, item_id=item_id, version_no=1,
                prompt=str(row.get("prompt", "")),
                maximum_score=_decimal(row.get("maximum_score", row.get("max_score", 0))),
                is_immutable=True,
            ))
        if session.get(AssessmentItem, row["id"]) is None:
            session.add(AssessmentItem(
                id=row["id"], assessment_id=row["assessment_id"],
                item_version_id=version_id,
                position=int(row.get("sequence_number", row.get("position", 1))),
            ))
        for index, mapping in enumerate(row.get("kp_mappings", [])):
            mapping_id = f"mapping-{row['id']}-{index}"
            if session.get(ItemKnowledgeMapping, mapping_id) is None:
                session.add(ItemKnowledgeMapping(
                    id=mapping_id, item_version_id=version_id,
                    knowledge_point_id=str(mapping.get("kp_id", "")),
                    weight=_decimal(mapping.get("weight", 0)), mapping_version=1,
                ))

    def _sync_attempt(self, session, row: Mapping[str, Any]) -> None:
        if session.get(Attempt, row["id"]) is None:
            session.add(Attempt(
                id=row["id"], assessment_id=row["assessment_id"],
                student_id=str(row["student_id"]), submitted_at=_string(row.get("submitted_at")),
                support_context=str(row.get("support_context", "UNKNOWN")),
                created_by=row.get("created_by"), created_at=_string(row.get("created_at")),
            ))

    def _sync_response(
        self,
        session,
        row: Mapping[str, Any],
        *,
        expected_row_version: int | None = None,
    ) -> None:
        item = session.get(AssessmentItem, row["assessment_item_id"])
        if item is None:
            return
        response = session.get(ItemResponse, row["id"])
        if response is None:
            response = ItemResponse(
                id=row["id"], attempt_id=row["attempt_id"],
                assessment_item_id=row["assessment_item_id"], item_version_id=item.item_version_id,
                score=_decimal(row.get("score", 0)), maximum_score=_decimal(row.get("maximum_score", 0)),
                verification_status=row.get("verification_status"),
                evidence_granularity=str(row.get("evidence_granularity", "ITEM")),
                data_source=str(row.get("data_source", "LIVE")),
                row_version=int(row.get("row_version", 1)),
                scored_by=row.get("marked_by") or row.get("scored_by"),
                scored_at=_string(row.get("submitted_at") or row.get("scored_at")),
                note=row.get("note"),
            )
            session.add(response)
        else:
            # Do not rely on an ORM identity loaded by a stale process.  The
            # version predicate is the optimistic-lock boundary shared by
            # Web, CLI and workers; a lost race becomes a 409 at the command
            # service instead of silently overwriting the newer score.
            expected = int(
                response.row_version if expected_row_version is None
                else expected_row_version
            )
            from sqlalchemy import update

            changed = session.execute(
                update(ItemResponse)
                .where(ItemResponse.id == response.id, ItemResponse.row_version == expected)
                .values(
                    score=_decimal(row.get("score", 0)),
                    maximum_score=_decimal(row.get("maximum_score", 0)),
                    verification_status=row.get("verification_status"),
                    data_source=str(row.get("data_source", "LIVE")),
                    row_version=int(row.get("row_version", expected + 1)),
                    scored_by=row.get("marked_by") or row.get("scored_by"),
                    scored_at=_string(row.get("submitted_at") or row.get("scored_at")),
                    note=row.get("note"),
                )
            )
            if changed.rowcount != 1:
                raise ConflictError("stale row_version; response was updated by another process")
            session.expire(response)
        # RubricScore is the normalized home for criterion-level marks.  Any
        # unknown DTO keys remain in AssessmentPayload, but core rubric facts
        # survive independently of that bridge.
        from sqlalchemy import delete

        session.execute(delete(RubricScore).where(RubricScore.item_response_id == row["id"]))
        for index, rubric in enumerate(row.get("rubrics", []) or []):
            criterion = str(
                rubric.get("criterion_code") or rubric.get("code")
                or rubric.get("criterion") or index
            )
            session.add(RubricScore(
                id=f"rubric-{row['id']}-{index}", item_response_id=row["id"],
                criterion_code=criterion, score=_decimal(rubric.get("score", 0)),
                maximum_score=_decimal(rubric.get("maximum_score", rubric.get("max_score", 1))),
                note=rubric.get("note"),
            ))

    def _sync_model_run(self, session, row: Mapping[str, Any]) -> ModelRun:
        model_version = str(row.get("model_version", "beta-v1"))
        definition_id = f"model-definition-{model_version}"
        definition = session.get(ModelDefinition, definition_id)
        if definition is None:
            session.add(ModelDefinition(
                id=definition_id, model_name="beta", model_version=model_version,
                parameter_config="{}", status="ACTIVE",
            ))
        model_run = session.get(ModelRun, str(row["id"]))
        if model_run is None:
            model_run = ModelRun(
                id=str(row["id"]), model_definition_id=definition_id,
                student_id=row.get("student_id"), knowledge_point_id=row.get("knowledge_point_id"),
                scope="STUDENT_KNOWLEDGE_POINT", as_of=_string(row.get("as_of")),
                input_data_hash=row.get("input_data_hash"), status=str(row.get("status", "completed")),
                policy_hash=row.get("policy_hash"), code_hash=row.get("code_hash"),
                dependency_hash=row.get("dependency_hash"),
                started_at=_string(row.get("started_at")), completed_at=_string(row.get("completed_at")),
                error_message=row.get("error_message"), idempotency_key=str(row.get("idempotency_key", row["id"])),
                record_count=int(row.get("record_count", 0)),
            )
            session.add(model_run)
        else:
            model_run.status = str(row.get("status", model_run.status))
            model_run.completed_at = _string(row.get("completed_at"))
            model_run.policy_hash = row.get("policy_hash", model_run.policy_hash)
            model_run.code_hash = row.get("code_hash", model_run.code_hash)
            model_run.dependency_hash = row.get("dependency_hash", model_run.dependency_hash)
        return model_run

    def _sync_snapshot(self, session, row: Mapping[str, Any]) -> MasterySnapshot:
        run = session.get(ModelRun, str(row["model_run_id"]))
        if run is None:
            run = self._sync_model_run(session, {
                "id": row["model_run_id"],
                "idempotency_key": str(row["model_run_id"]),
                "student_id": row.get("student_id"),
                "knowledge_point_id": row.get("knowledge_point_id"),
            })
        snapshot = session.scalar(select(MasterySnapshot).where(
            MasterySnapshot.model_run_id == run.id,
            MasterySnapshot.student_id == row["student_id"],
            MasterySnapshot.knowledge_point_id == row["knowledge_point_id"],
        ))
        values = {
            "model_run_id": run.id,
            "student_id": row["student_id"],
            "knowledge_point_id": row["knowledge_point_id"],
            "posterior_alpha": float(row.get("posterior_alpha", 1)),
            "posterior_beta": float(row.get("posterior_beta", 1)),
            "mastery_mean": float(row.get("mastery_mean", 0)),
            "credible_interval_lower": float(row.get("credible_interval_lower", 0)),
            "credible_interval_upper": float(row.get("credible_interval_upper", 1)),
            "credible_interval_width": float(row.get("credible_interval_width", 1)),
            "effective_evidence_weight": float(row.get("effective_evidence_weight", 0)),
            "raw_response_count": int(row.get("raw_response_count", 0)),
            "distinct_item_count": int(row.get("distinct_item_count", 0)),
            "distinct_assessment_count": int(row.get("distinct_assessment_count", 0)),
            "distinct_date_count": int(row.get("distinct_date_count", 0)),
            "independent_count": int(row.get("independent_count", 0)),
            "delayed_independent_count": int(row.get("delayed_independent_count", 0)),
            "status": str(row.get("status", "INSUFFICIENT_EVIDENCE")),
            "policy_version": str(row.get("policy_version", "policy-v1")),
            "model_version": str(row.get("model_version", "beta-v1")),
            "calculated_at": _string(row.get("calculated_at")),
        }
        if snapshot is None:
            snapshot = MasterySnapshot(id=str(row.get("id") or uuid.uuid4()), **values)
            session.add(snapshot)
        else:
            for key, value in values.items():
                setattr(snapshot, key, value)
        for index, contribution in enumerate(row.get("contributions", [])):
            response_id = contribution.get("response_id")
            if not response_id or session.get(ItemResponse, response_id) is None:
                continue
            evidence_id = f"evidence-{snapshot.id}-{index}"
            if session.get(MasteryEvidence, evidence_id) is None:
                session.add(MasteryEvidence(
                    id=evidence_id, student_id=row["student_id"],
                    knowledge_point_id=row["knowledge_point_id"], item_response_id=response_id,
                    normalized_score=float(contribution.get("normalized_score", 0)),
                    mapping_weight=float(contribution.get("mapping_weight", 1)),
                    context_weight=float(contribution.get("context_weight", 1)),
                    attempt_weight=float(contribution.get("attempt_weight", 1)),
                    validity_weight=float(contribution.get("validity_weight", 1)),
                    base_weight=float(contribution.get("total_weight", 1)),
                    evidence_date=_string(row.get("calculated_at")),
                    source_type=str(contribution.get("granularity", "ITEM")),
                    source_id=str(response_id), policy_version=str(row.get("policy_version", "policy-v1")),
                    model_run_id=run.id, created_at=_string(row.get("calculated_at")),
                ))
        return snapshot

    def _load_normalized_facts(self) -> None:
        """Hydrate compatibility DTOs from normalized rows.

        The implementation lives below the transaction helper for historical
        layout reasons; delegate explicitly so the store owns the operation.
        """
        return AssessmentWriteTransaction._load_normalized_facts(self)


class AssessmentWriteTransaction(AbstractContextManager["AssessmentWriteTransaction"]):
    """A small command-facing transaction over :class:`SqlAlchemyAssessmentStore`.

    It deliberately exposes dictionaries rather than SQLAlchemy entities to
    application services.  All SQL is still issued by the persistence adapter
    and one UoW owns the commit.  Cache snapshots make a failed command
    indistinguishable from one that was never attempted to compatibility
    callers.
    """

    def __init__(self, store: SqlAlchemyAssessmentStore) -> None:
        self.store = store
        self.uow: SqlAlchemyUnitOfWork | None = None
        self._initial_cache: dict[str, dict[str, Any]] = {}
        self._cache: dict[str, dict[str, Any]] = {}
        self._committed = False

    @property
    def session(self):
        if self.uow is None:
            raise RuntimeError("assessment transaction is not active")
        return self.uow.session

    def __enter__(self) -> "AssessmentWriteTransaction":
        self.uow = self.store._uow()
        self.uow.__enter__()
        # Hydrate once from the transaction's current database snapshot.  A
        # long-lived Web process may have a compatibility cache, but command
        # reads must never use that stale snapshot for ownership or row
        # version decisions.
        assert self.uow.repositories is not None
        facts = self.uow.repositories.mastery.load_facts()
        self._initial_cache = {
            "assessments": deepcopy(facts.get("assessments", {})),
            "assessment_items": deepcopy(facts.get("assessment_items", {})),
            "attempts": deepcopy(facts.get("attempts", {})),
            "responses": deepcopy(facts.get("responses", {})),
            "outbox": deepcopy(self.store.outbox),
            "migration_map": deepcopy(self.store.migration_map),
        }
        self._cache = deepcopy(self._initial_cache)
        self._committed = False
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        assert self.uow is not None
        try:
            if exc_type is None:
                if not self._committed:
                    try:
                        self.uow.commit()
                    except IntegrityError as commit_error:
                        self.uow.rollback()
                        self._restore_cache()
                        raise ConflictError("assessment response conflicts with another write") from commit_error
                    self._committed = True
                self._publish_cache()
            else:
                self.uow.rollback()
                self._restore_cache()
        finally:
            self.uow.__exit__(None, None, None)
            self.uow = None

    def commit(self) -> None:
        assert self.uow is not None
        try:
            self.uow.commit()
        except IntegrityError as commit_error:
            self.uow.rollback()
            self._restore_cache()
            raise ConflictError("assessment response conflicts with another write") from commit_error
        self._committed = True

    def rollback(self) -> None:
        assert self.uow is not None
        self.uow.rollback()
        self._restore_cache()

    def new_id(self, prefix: str) -> str:
        return self.store.new_id(prefix)

    def save_assessment(self, row: Mapping[str, Any]) -> dict[str, Any]:
        value = deepcopy(dict(row))
        self._cache["assessments"][value["id"]] = value
        assert self.uow is not None and self.uow.repositories is not None
        if self.store._payload_available:
            self.uow.repositories.payload.upsert("assessment", value["id"], value)
        self.store._sync_assessment(self.session, value)
        self.session.flush()
        return value

    def save_item(self, row: Mapping[str, Any]) -> dict[str, Any]:
        value = deepcopy(dict(row))
        assert self.uow is not None and self.uow.repositories is not None
        # A version that has responses is immutable.  A duplicate import with
        # identical content remains idempotent; changing prompt/max score is a
        # conflict that must be surfaced to the command boundary.
        existing = self._cache["assessment_items"].get(value["id"])
        if existing is not None:
            changed = (
                str(existing.get("prompt", "")) != str(value.get("prompt", ""))
                or _decimal(existing.get("maximum_score", 0)) != _decimal(value.get("maximum_score", 0))
            )
            if changed:
                from sqlalchemy import select

                used = self.session.scalar(
                    select(ItemResponse.id).where(ItemResponse.assessment_item_id == value["id"])
                )
                if used is not None:
                    raise ValueError("item version is immutable after use")
        self._cache["assessment_items"][value["id"]] = value
        if self.store._payload_available:
            self.uow.repositories.payload.upsert("assessment_item", value["id"], value)
        self.store._sync_item(self.session, value)
        self.session.flush()
        return value

    def save_attempt(self, row: Mapping[str, Any]) -> dict[str, Any]:
        value = deepcopy(dict(row))
        self._cache["attempts"][value["id"]] = value
        assert self.uow is not None and self.uow.repositories is not None
        if self.store._payload_available:
            self.uow.repositories.payload.upsert("attempt", value["id"], value)
        self.store._sync_attempt(self.session, value)
        return value

    def save_response(
        self,
        row: Mapping[str, Any],
        *,
        expected_row_version: int | None = None,
    ) -> dict[str, Any]:
        value = deepcopy(dict(row))
        self._cache["responses"][value["id"]] = value
        assert self.uow is not None and self.uow.repositories is not None
        if self.store._payload_available:
            self.uow.repositories.payload.upsert("response", value["id"], value)
        self.store._sync_response(
            self.session,
            value,
            expected_row_version=expected_row_version,
        )
        return value

    def enqueue_outbox(self, row: Mapping[str, Any]) -> dict[str, Any]:
        value = deepcopy(dict(row))
        payload = value.get("payload")
        if not isinstance(payload, str):
            value["payload"] = json.dumps(payload or {}, ensure_ascii=False, default=_json_default)
        assert self.uow is not None and self.uow.repositories is not None
        canonical = self.uow.repositories.outbox.enqueue(value)
        value["id"] = canonical.id
        value["payload"] = _decode_payload(canonical.payload)
        value.update({
            "status": canonical.status,
            "available_at": canonical.available_at,
            "attempts": canonical.attempts,
            "attempt_count": canonical.attempt_count,
            "retry_of_event_id": canonical.retry_of_event_id,
            "lineage_id": canonical.lineage_id,
            "processed_at": canonical.processed_at,
            "last_error": canonical.last_error,
            "lease_token": canonical.lease_token or "",
            "lease_until": canonical.lease_until,
            "dead_lettered_at": canonical.dead_lettered_at,
        })
        self._cache["outbox"][value["id"]] = deepcopy(value)
        return value

    def add_audit(
        self, *, actor_id: str | None, action: str, entity_type: str,
        entity_id: str, before: Any = None, after: Any = None,
        request_id: str | None = None,
    ) -> str:
        """Persist an audit fact in the same transaction as the command."""
        assert self.uow is not None
        event_id = self.store.new_id("audit")
        self.session.add(AuditEvent(
            id=event_id, actor_id=actor_id, action=action,
            entity_type=entity_type, entity_id=entity_id,
            before_json=json.dumps(before, default=_json_default, ensure_ascii=False)
            if before is not None else None,
            after_json=json.dumps(after, default=_json_default, ensure_ascii=False)
            if after is not None else None,
            request_id=request_id, created_at=_string(datetime.now(timezone.utc)),
        ))
        return event_id

    def get_attempt(self, attempt_id: str) -> dict[str, Any] | None:
        row = self._cache["attempts"].get(attempt_id)
        if row is not None:
            return deepcopy(row)
        assert self.uow is not None and self.uow.repositories is not None
        return self.uow.repositories.mastery.load_facts().get("attempts", {}).get(attempt_id)

    def get_assessment(self, assessment_id: str) -> dict[str, Any] | None:
        row = self._cache["assessments"].get(assessment_id)
        if row is not None:
            return deepcopy(row)
        assert self.uow is not None and self.uow.repositories is not None
        return self.uow.repositories.mastery.load_facts().get("assessments", {}).get(assessment_id)

    def get_assessment_item(self, item_id: str) -> dict[str, Any] | None:
        row = self._cache["assessment_items"].get(item_id)
        if row is not None:
            return deepcopy(row)
        assert self.uow is not None and self.uow.repositories is not None
        return self.uow.repositories.mastery.load_facts().get("assessment_items", {}).get(item_id)

    def get_response_for_item(self, attempt_id: str, assessment_item_id: str) -> dict[str, Any] | None:
        for row in self._cache["responses"].values():
            if row.get("attempt_id") == attempt_id and row.get("assessment_item_id") == assessment_item_id:
                return deepcopy(row)
        assert self.uow is not None and self.uow.repositories is not None
        for row in self.uow.repositories.mastery.load_facts().get("responses", {}).values():
            if row.get("attempt_id") == attempt_id and row.get("assessment_item_id") == assessment_item_id:
                return deepcopy(row)
        return None

    def _restore_cache(self) -> None:
        if not self._initial_cache:
            return
        self.store.assessments = deepcopy(self._initial_cache["assessments"])
        self.store.assessment_items = deepcopy(self._initial_cache["assessment_items"])
        self.store.attempts = deepcopy(self._initial_cache["attempts"])
        self.store.responses = deepcopy(self._initial_cache["responses"])
        self.store.outbox = deepcopy(self._initial_cache["outbox"])
        self.store.migration_map = deepcopy(self._initial_cache["migration_map"])

    def _publish_cache(self) -> None:
        """Refresh the compatibility projection after a committed command."""
        self.store.assessments = deepcopy(self._cache["assessments"])
        self.store.assessment_items = deepcopy(self._cache["assessment_items"])
        self.store.attempts = deepcopy(self._cache["attempts"])
        self.store.responses = deepcopy(self._cache["responses"])
        self.store.outbox = deepcopy(self._cache["outbox"])
        self.store.migration_map = deepcopy(self._cache["migration_map"])

    def _load_normalized_facts(self) -> None:
        """Hydrate DTO caches from normalized rows (payload is only an overlay)."""
        try:
            with self._uow() as uow:
                assessments = list(uow.session.scalars(select(Assessment)))
                items = list(uow.session.scalars(select(AssessmentItem)))
                versions = {row.id: row for row in uow.session.scalars(select(ItemVersion))}
                mappings: dict[str, list[dict[str, Any]]] = {}
                for mapping in uow.session.scalars(select(ItemKnowledgeMapping)):
                    mappings.setdefault(mapping.item_version_id, []).append({
                        "kp_id": mapping.knowledge_point_id, "weight": mapping.weight,
                    })
                for row in assessments:
                    value = dict(self.assessments.get(row.id, {}))
                    value.update({
                        "id": row.id, "title": row.title,
                        "curriculum_version_id": row.curriculum_version_id,
                        "created_at": _parse_datetime(row.created_at),
                        "data_source": row.data_source,
                        "item_ids": list(value.get("item_ids", [])),
                    })
                    self.assessments[row.id] = value
                for row in items:
                    version = versions.get(row.item_version_id)
                    if version is None:
                        continue
                    value = dict(self.assessment_items.get(row.id, {}))
                    value.update({
                        "id": row.id, "assessment_id": row.assessment_id,
                        "sequence_number": row.position, "prompt": version.prompt,
                        "maximum_score": version.maximum_score,
                        "kp_mappings": mappings.get(version.id, []),
                    })
                    self.assessment_items[row.id] = value
                    item_ids = self.assessments.setdefault(row.assessment_id, {}).setdefault("item_ids", [])
                    if row.id not in item_ids:
                        item_ids.append(row.id)
                for row in uow.session.scalars(select(Attempt)):
                    value = dict(self.attempts.get(row.id, {}))
                    value.update({
                        "id": row.id, "assessment_id": row.assessment_id,
                        "student_id": row.student_id, "submitted_at": _parse_datetime(row.submitted_at),
                        "support_context": row.support_context,
                    })
                    self.attempts[row.id] = value
                for row in uow.session.scalars(select(ItemResponse)):
                    value = dict(self.responses.get(row.id, {}))
                    value.update({
                        "id": row.id, "attempt_id": row.attempt_id,
                        "assessment_item_id": row.assessment_item_id,
                        "score": row.score, "maximum_score": row.maximum_score,
                        "verification_status": row.verification_status,
                        "evidence_granularity": row.evidence_granularity,
                        "data_source": row.data_source, "row_version": row.row_version,
                        "submitted_at": _parse_datetime(row.scored_at),
                    })
                    self.responses[row.id] = value
                rubric_rows: dict[str, list[dict[str, Any]]] = {}
                for rubric in uow.session.scalars(select(RubricScore)):
                    rubric_rows.setdefault(rubric.item_response_id, []).append({
                        "criterion_code": rubric.criterion_code,
                        "score": rubric.score,
                        "maximum_score": rubric.maximum_score,
                        "note": rubric.note,
                    })
                for response_id, rubrics in rubric_rows.items():
                    self.responses.setdefault(response_id, {}).setdefault("rubrics", rubrics)
                for row in uow.session.scalars(select(ModelRun)):
                    self.model_runs.setdefault(row.idempotency_key, {
                        "id": row.id, "idempotency_key": row.idempotency_key,
                        "student_id": row.student_id, "knowledge_point_id": row.knowledge_point_id,
                        "as_of": _parse_datetime(row.as_of), "input_data_hash": row.input_data_hash,
                        "policy_hash": row.policy_hash, "code_hash": row.code_hash,
                        "dependency_hash": row.dependency_hash,
                        "status": row.status, "model_version": row.model_definition_id,
                    })
                for row in uow.session.scalars(select(MasterySnapshot)):
                    value = dict(self.mastery_snapshots.get((row.student_id, row.knowledge_point_id), {}))
                    value.update({
                        "id": row.id, "model_run_id": row.model_run_id,
                        "student_id": row.student_id, "knowledge_point_id": row.knowledge_point_id,
                        "posterior_alpha": row.posterior_alpha, "posterior_beta": row.posterior_beta,
                        "mastery_mean": row.mastery_mean, "credible_interval_lower": row.credible_interval_lower,
                        "credible_interval_upper": row.credible_interval_upper,
                        "credible_interval_width": row.credible_interval_width,
                        "effective_evidence_weight": row.effective_evidence_weight,
                        "raw_response_count": row.raw_response_count,
                        "distinct_item_count": row.distinct_item_count,
                        "distinct_assessment_count": row.distinct_assessment_count,
                        "distinct_date_count": row.distinct_date_count,
                        "independent_count": row.independent_count,
                        "delayed_independent_count": row.delayed_independent_count,
                        "status": row.status, "policy_version": row.policy_version,
                        "model_version": row.model_version, "calculated_at": _parse_datetime(row.calculated_at),
                    })
                    self.mastery_snapshots[(row.student_id, row.knowledge_point_id)] = value
                evidence_by_run: dict[str, list[dict[str, Any]]] = {}
                for evidence in uow.session.scalars(select(MasteryEvidence)):
                    evidence_by_run.setdefault(evidence.model_run_id or "", []).append({
                        "response_id": evidence.item_response_id,
                        "normalized_score": evidence.normalized_score,
                        "mapping_weight": evidence.mapping_weight,
                        "context_weight": evidence.context_weight,
                        "attempt_weight": evidence.attempt_weight,
                        "validity_weight": evidence.validity_weight,
                        "total_weight": evidence.base_weight,
                        "granularity": evidence.source_type,
                    })
                for key, snapshot in self.mastery_snapshots.items():
                    snapshot.setdefault("contributions", evidence_by_run.get(snapshot.get("model_run_id", ""), []))
                uow.rollback()
        except SQLAlchemyError:
            raise


def _json_default(value: Any) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _decimal(value: Any) -> Decimal:
    """Return a finite Decimal without introducing binary float rounding."""
    try:
        result = Decimal(str(value))
    except Exception as exc:  # pragma: no cover - malformed legacy rows
        raise ValueError("numeric assessment value is invalid") from exc
    if not result.is_finite():
        raise ValueError("numeric assessment value is not finite")
    return result


def _decode_payload(payload: Any) -> Any:
    if not isinstance(payload, str):
        return payload
    try:
        value = json.loads(payload)
    except (TypeError, ValueError):
        return payload
    return _decode_value(value)


def _decode_value(value: Any) -> Any:
    if isinstance(value, list):
        return [_decode_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _decode_value(item) for key, item in value.items()}
    if isinstance(value, str) and "T" in value:
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return value


def _string(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _parse_datetime(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return value
