"""Focused persistence operations for mastery model runs and snapshots."""

from __future__ import annotations

from datetime import datetime
import uuid
from typing import Iterable, Optional

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import (
    Assessment, AssessmentItem, Attempt, ItemKnowledgeMapping, ItemResponse,
    AppSetting, ItemVersion, MasteryEvidence, MasterySnapshot, ModelDefinition, ModelRun,
    RubricScore,
)


class MasteryRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def readiness_facts(self) -> dict[str, bool]:
        """Return persisted policy/model facts for feature readiness.

        Readiness must be based on deployed rows rather than a form payload or
        an environment default.  Keeping this query in the repository keeps
        SQLAlchemy details out of application services.
        """
        active_model = self.session.scalar(
            select(ModelDefinition.id).where(ModelDefinition.status == "ACTIVE").limit(1)
        ) is not None
        policy = self.session.get(AppSetting, "mastery_policy_status")
        policy_valid = bool(policy and str(policy.value).upper() in {"ACTIVE", "VALID"})
        if not policy_valid:
            policy = self.session.get(AppSetting, "mastery_policy_valid")
            policy_valid = bool(policy and str(policy.value).lower() in {"1", "true", "yes", "active", "valid"})
        return {"model_valid": active_model, "policy_valid": policy_valid}

    def install_builtin_policy_model(self, *, policy_version: str = "policy-v1",
                                     model_version: str = "beta-v1") -> dict[str, str]:
        """Explicitly activate the shipped beta model/policy pair.

        This is an administrator command, not an implicit worker side effect;
        heartbeat readiness remains independent and must still be established
        by a live worker.
        """
        from infrastructure.persistence.orm_models import ModelDefinition

        definition_id = f"model-definition-{model_version}"
        definition = self.session.get(ModelDefinition, definition_id)
        if definition is None:
            definition = ModelDefinition(
                id=definition_id, model_name="beta", model_version=model_version,
                parameter_config="{}", status="ACTIVE",
            )
            self.session.add(definition)
        else:
            definition.status = "ACTIVE"
        policy = self.session.get(AppSetting, "mastery_policy_status")
        if policy is None:
            policy = AppSetting(key="mastery_policy_status", value="ACTIVE")
            self.session.add(policy)
        else:
            policy.value = "ACTIVE"
        version = self.session.get(AppSetting, "mastery_policy_version")
        if version is None:
            self.session.add(AppSetting(key="mastery_policy_version", value=policy_version))
        else:
            version.value = policy_version
        self.session.flush()
        return {"model_version": model_version, "policy_version": policy_version}

    def get_run_by_key(self, idempotency_key: str) -> Optional[ModelRun]:
        return self.session.scalar(
            select(ModelRun).where(ModelRun.idempotency_key == idempotency_key)
        )

    def add_run(self, run: ModelRun) -> ModelRun:
        self.session.add(run)
        return run

    def add_evidence(self, evidence: Iterable[MasteryEvidence]) -> None:
        self.session.add_all(list(evidence))

    def replace_snapshot(self, snapshot: MasterySnapshot) -> MasterySnapshot:
        existing = self.session.scalar(
            select(MasterySnapshot).where(
                MasterySnapshot.model_run_id == snapshot.model_run_id,
                MasterySnapshot.student_id == snapshot.student_id,
                MasterySnapshot.knowledge_point_id == snapshot.knowledge_point_id,
            )
        )
        if existing is None:
            self.session.add(snapshot)
            return snapshot
        for column in MasterySnapshot.__table__.columns:
            if column.name != "id":
                setattr(existing, column.name, getattr(snapshot, column.name))
        return existing

    def load_facts(self) -> dict[str, dict]:
        """Hydrate normalized assessment/mastery facts for a worker command.

        This is intentionally the only place the worker needs to know the ORM
        shape.  The application service receives plain dictionaries and can
        restart from these rows without the JSON payload bridge.
        """
        facts = {
            "assessments": {}, "assessment_items": {}, "attempts": {},
            "responses": {}, "model_runs": {}, "mastery_snapshots": {},
        }
        mappings: dict[str, list[dict]] = {}
        for mapping in self.session.scalars(select(ItemKnowledgeMapping)):
            mappings.setdefault(mapping.item_version_id, []).append({
                "kp_id": mapping.knowledge_point_id, "weight": mapping.weight,
            })
        versions = {row.id: row for row in self.session.scalars(select(ItemVersion))}
        for row in self.session.scalars(select(Assessment)):
            facts["assessments"][row.id] = {
                "id": row.id, "title": row.title,
                "curriculum_version_id": row.curriculum_version_id,
                "created_at": _parse_time(row.created_at), "item_ids": [],
            }
        for row in self.session.scalars(select(AssessmentItem)):
            version = versions.get(row.item_version_id)
            if version is None:
                continue
            facts["assessment_items"][row.id] = {
                "id": row.id, "assessment_id": row.assessment_id,
                "sequence_number": row.position, "prompt": version.prompt,
                "maximum_score": version.maximum_score,
                "kp_mappings": mappings.get(version.id, []),
            }
            facts["assessments"].setdefault(row.assessment_id, {"item_ids": []})["item_ids"].append(row.id)
        for row in self.session.scalars(select(Attempt)):
            facts["attempts"][row.id] = {
                "id": row.id, "assessment_id": row.assessment_id,
                "student_id": row.student_id, "submitted_at": _parse_time(row.submitted_at),
                "support_context": row.support_context,
            }
        rubric_rows: dict[str, list[dict]] = {}
        for rubric in self.session.scalars(select(RubricScore)):
            rubric_rows.setdefault(rubric.item_response_id, []).append({
                "criterion_code": rubric.criterion_code,
                "score": rubric.score, "maximum_score": rubric.maximum_score,
                "note": rubric.note,
            })
        for row in self.session.scalars(select(ItemResponse)):
            attempt = facts["attempts"].get(row.attempt_id, {})
            facts["responses"][row.id] = {
                "id": row.id, "attempt_id": row.attempt_id,
                "assessment_item_id": row.assessment_item_id,
                "score": row.score, "maximum_score": row.maximum_score,
                "verification_status": row.verification_status,
                "evidence_granularity": row.evidence_granularity,
                "data_source": row.data_source, "row_version": row.row_version,
                "submitted_at": _parse_time(row.scored_at),
                "support_context": attempt.get("support_context", "UNKNOWN"),
                "rubrics": rubric_rows.get(row.id, []),
            }
        for row in self.session.scalars(select(ModelRun)):
            facts["model_runs"][row.idempotency_key] = {
                "id": row.id, "idempotency_key": row.idempotency_key,
                "student_id": row.student_id, "knowledge_point_id": row.knowledge_point_id,
                "as_of": _parse_time(row.as_of), "input_data_hash": row.input_data_hash,
                "policy_hash": row.policy_hash, "code_hash": row.code_hash,
                "dependency_hash": row.dependency_hash, "status": row.status,
                "model_version": row.model_definition_id,
            }
        evidence_by_run: dict[str, list[dict]] = {}
        for evidence in self.session.scalars(select(MasteryEvidence)):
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
        for row in self.session.scalars(select(MasterySnapshot)):
            value = {
                "id": row.id, "model_run_id": row.model_run_id,
                "student_id": row.student_id, "knowledge_point_id": row.knowledge_point_id,
                "posterior_alpha": row.posterior_alpha, "posterior_beta": row.posterior_beta,
                "mastery_mean": row.mastery_mean,
                "credible_interval_lower": row.credible_interval_lower,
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
                "model_version": row.model_version,
                "calculated_at": _parse_time(row.calculated_at),
                "contributions": evidence_by_run.get(row.model_run_id, []),
            }
            facts["mastery_snapshots"][(row.student_id, row.knowledge_point_id)] = value
        return facts

    def list_snapshot_history(
        self, *, student_id: str, knowledge_point_id: str | None = None
    ) -> list[dict]:
        """Return completed mastery snapshots, including historical rows."""
        stmt = select(MasterySnapshot).where(MasterySnapshot.student_id == student_id).order_by(MasterySnapshot.calculated_at)
        if knowledge_point_id is not None:
            stmt = stmt.where(MasterySnapshot.knowledge_point_id == knowledge_point_id)
        evidence_by_run: dict[str, list[dict]] = {}
        for evidence in self.session.scalars(select(MasteryEvidence)):
            evidence_by_run.setdefault(evidence.model_run_id or "", []).append({
                "response_id": evidence.item_response_id,
                "normalized_score": evidence.normalized_score,
                "mapping_weight": evidence.mapping_weight,
                "context_weight": evidence.context_weight,
                "attempt_weight": evidence.attempt_weight,
                "validity_weight": evidence.validity_weight,
                "total_weight": evidence.base_weight,
                "base_weight": evidence.base_weight,
                "evidence_date": evidence.evidence_date,
                "source_id": evidence.source_id,
                "granularity": evidence.source_type,
                "source_type": evidence.source_type,
            })
        return [
            {
                "id": row.id, "student_id": row.student_id,
                "knowledge_point_id": row.knowledge_point_id,
                "model_run_id": row.model_run_id,
                "posterior_alpha": row.posterior_alpha, "posterior_beta": row.posterior_beta,
                "mastery_mean": row.mastery_mean,
                "credible_interval_lower": row.credible_interval_lower,
                "credible_interval_upper": row.credible_interval_upper,
                "credible_interval_width": row.credible_interval_width,
                "effective_evidence_weight": row.effective_evidence_weight,
                "calculated_at": _parse_time(row.calculated_at),
                "status": row.status,
                "policy_version": row.policy_version, "model_version": row.model_version,
                "raw_response_count": row.raw_response_count,
                "distinct_item_count": row.distinct_item_count,
                "distinct_assessment_count": row.distinct_assessment_count,
                "distinct_date_count": row.distinct_date_count,
                "independent_count": row.independent_count,
                "delayed_independent_count": row.delayed_independent_count,
                "evidence": evidence_by_run.get(row.model_run_id, []),
                "contributions": evidence_by_run.get(row.model_run_id, []),
            }
            for row in self.session.scalars(stmt)
            if row.status not in {"FAILED", "RUNNING"}
        ]

    def save_model_run(self, key: str, row: dict) -> ModelRun:
        existing = self.get_run_by_key(key)
        if existing is not None:
            return existing
        model_version = str(row.get("model_version", "beta-v1"))
        definition_id = f"model-definition-{model_version}"
        definition = self.session.get(ModelDefinition, definition_id)
        if definition is None:
            definition = ModelDefinition(
                id=definition_id, model_name="beta", model_version=model_version,
                parameter_config="{}", status="ACTIVE",
            )
            self.session.add(definition)
            self.session.flush()
        run = ModelRun(
            id=str(row["id"]), model_definition_id=definition_id,
            student_id=row.get("student_id"), knowledge_point_id=row.get("knowledge_point_id"),
            scope="STUDENT_KNOWLEDGE_POINT", as_of=_string(row.get("as_of")),
            input_data_hash=row.get("input_data_hash"), policy_hash=row.get("policy_hash"),
            code_hash=row.get("code_hash"), dependency_hash=row.get("dependency_hash"),
            status=str(row.get("status", "completed")),
            started_at=_string(row.get("started_at")), completed_at=_string(row.get("completed_at")),
            error_message=row.get("error_message"), idempotency_key=str(row.get("idempotency_key", key)),
            record_count=int(row.get("record_count", 0)),
        )
        self.session.add(run)
        self.session.flush()
        return run

    def save_snapshot(self, key: tuple[str, str], row: dict) -> MasterySnapshot:
        run = self.get_run_by_key(str(row.get("idempotency_key", row["model_run_id"])))
        if run is None:
            run = self.session.get(ModelRun, str(row["model_run_id"]))
        if run is None:
            raise ValueError("model run must be persisted before snapshot")
        snapshot = self.session.scalar(select(MasterySnapshot).where(
            MasterySnapshot.model_run_id == run.id,
            MasterySnapshot.student_id == row["student_id"],
            MasterySnapshot.knowledge_point_id == row["knowledge_point_id"],
        ))
        values = {
            "model_run_id": run.id, "student_id": row["student_id"],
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
            self.session.add(snapshot)
        else:
            for name, value in values.items():
                setattr(snapshot, name, value)
        self.session.flush()
        for index, contribution in enumerate(row.get("contributions", [])):
            response_id = contribution.get("response_id")
            if not response_id:
                continue
            evidence_id = f"evidence-{snapshot.id}-{index}"
            if self.session.get(MasteryEvidence, evidence_id) is None:
                self.session.add(MasteryEvidence(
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


def _parse_time(value):
    if not isinstance(value, str):
        return value
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return value


def _string(value):
    return value.isoformat() if hasattr(value, "isoformat") else value
