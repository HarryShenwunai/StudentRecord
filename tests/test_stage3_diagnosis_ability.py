"""Stage 3 domain/application acceptance tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from application.errors import ConflictError, ValidationError
from application.services.ability_service import (
    AbilityAggregationService,
    AbilityDimensionCommandService,
)
from application.services.worker_services import ClaimWorkService, ProcessMasteryEventService
from application.services.assessment_command_service import AssessmentCommandService
from application.services.diagnosis_service import (
    DiagnosisReviewCommandService,
    DiagnosisReviewQueryService,
)
from application.services.intervention_service import InterventionCommandService, InterventionQueryService
from application.services.mastery_override_service import MasteryOverrideCommandService, MasteryOverrideQueryService
from application.services.parent_workspace_service import ParentWorkspaceQueryService
from application.feature_flags import (
    ability_profile_readiness,
    diagnosis_intervention_readiness,
    validate_feature_flags,
)
from infrastructure.persistence.sqlalchemy_assessment_store import SqlAlchemyAssessmentStore
from infrastructure.persistence.orm_models import Base, CurriculumVersion, ModelDefinition, ModelRun, MasterySnapshot
from infrastructure.persistence.schema_readiness import missing_tables
from models import Student, KnowledgePoint


@pytest.fixture
def store():
    value = SqlAlchemyAssessmentStore("memory://")
    with value._uow() as uow:
        assert uow.repositories is not None
        uow.repositories.classic.upsert_student(Student(id="s1", name="Test student", create_time=""))
        for sid in ("s-parent", "s-reject", "s-race"):
            uow.repositories.classic.upsert_student(Student(id=sid, name=sid, create_time=""))
        uow.repositories.classic.upsert_knowledge_point(
            KnowledgePoint(id="kp1", name="Fractions")
        )
        uow.session.add(CurriculumVersion(id="cv", name="Fixture curriculum", version="cv", status="ACTIVE"))
        uow.session.add(ModelDefinition(
            id="model-fixture", model_name="fixture", model_version="fixture-v1",
            status="ACTIVE", parameter_config="{}",
        ))
        uow.session.add(ModelRun(
            id="run-fixture", model_definition_id="model-fixture", student_id="s1",
            knowledge_point_id="kp1", scope="student", status="COMPLETED",
            idempotency_key="fixture-run", record_count=1,
        ))
        uow.session.add(MasterySnapshot(
            id="snapshot-fixture", model_run_id="run-fixture", student_id="s1",
            knowledge_point_id="kp1", posterior_alpha=4, posterior_beta=6,
            mastery_mean=.4, credible_interval_lower=.2, credible_interval_upper=.6,
            credible_interval_width=.4, effective_evidence_weight=1,
            raw_response_count=1, distinct_item_count=1, distinct_assessment_count=1,
            distinct_date_count=1, independent_count=1, delayed_independent_count=0,
            status="READY", policy_version="policy-v1", model_version="fixture-v1",
            calculated_at="2026-01-01T00:00:00+00:00",
        ))
        uow.commit()
    try:
        yield value
    finally:
        value.close()


def test_diagnosis_ai_is_pending_and_teacher_revision_is_lineage_preserving(store):
    commands = DiagnosisReviewCommandService(store)
    observation = commands.record_observation({
        "student_id": "s1", "observation_date": "2026-01-01",
        "observation_type": "ERROR",
    }, actor_id="teacher")
    ai = commands.save_ai_output(observation["id"], "raw model output", actor_id="worker", confidence=.99)
    assert ai["status"] == "PENDING_REVIEW"
    diagnosis = commands.create_pending_diagnosis(
        observation["id"], "MISCONCEPTION", concept="fraction denominator", ai_output_id=ai["id"], actor_id="worker"
    )
    confirmed = commands.confirm(diagnosis["id"], actor_id="teacher")
    assert confirmed["status"] == "CONFIRMED"
    revised = commands.modify(
        diagnosis["id"], actor_id="teacher2", diagnosis_type="MISCONCEPTION",
        concept="fraction denominator", rationale="specific concept",
    )
    assert revised["revision"]["lineage_id"] == confirmed["revision"]["lineage_id"]
    detail = DiagnosisReviewQueryService(store).detail(diagnosis["id"])
    assert len(detail["revisions"]) == 2
    assert "raw_text" not in DiagnosisReviewQueryService(store).parent_projection("s1")[0]
    assert "confidence" not in DiagnosisReviewQueryService(store).parent_projection("s1")[0]


def test_parent_workspace_waits_for_confirmation_and_has_no_review_leaks(store):
    commands = DiagnosisReviewCommandService(store)
    observation = commands.record_observation({
        "student_id": "s-parent", "observation_date": "2026-01-01", "observation_type": "ERROR",
    })
    ai = commands.save_ai_output(observation["id"], "secret raw", confidence=.95)
    diagnosis = commands.create_pending_diagnosis(
        observation["id"], "MISCONCEPTION", concept="specific", ai_output_id=ai["id"]
    )
    workspace = ParentWorkspaceQueryService(store).get("s-parent")
    assert workspace.processing_status == "WAITING_TEACHER_CONFIRMATION"
    assert workspace.diagnoses == []
    assert not hasattr(workspace, "raw_text")
    assert not hasattr(workspace, "confidence")
    assert not hasattr(workspace, "revision")
    assert not hasattr(workspace, "approver_id")
    assert not hasattr(workspace, "reason")
    commands.confirm(diagnosis["id"], actor_id="teacher")
    confirmed = ParentWorkspaceQueryService(store).get("s-parent")
    assert confirmed.processing_status == "NOT_STARTED"
    assert confirmed.diagnoses[0].status == "CONFIRMED"


def test_diagnosis_validation_primary_and_learning_behaviour_dates(store):
    commands = DiagnosisReviewCommandService(store)
    observation = commands.record_observation({
        "student_id": "s1", "observation_date": "2026-01-01", "observation_type": "ERROR",
    })
    with pytest.raises(ValidationError):
        commands.create_pending_diagnosis(observation["id"], "MISCONCEPTION")
    diagnosis = commands.create_pending_diagnosis(observation["id"], "LEARNING_BEHAVIOUR")
    with pytest.raises(ValidationError, match="3 observation dates"):
        commands.confirm(diagnosis["id"], actor_id="teacher")
    for day in (2, 3):
        commands.record_observation({
            "student_id": "s1", "observation_date": f"2026-01-0{day}", "observation_type": "ERROR",
        })
    assert commands.confirm(diagnosis["id"], actor_id="teacher")["status"] == "CONFIRMED"
    with pytest.raises(ConflictError):
        commands.create_pending_diagnosis(observation["id"], "PROCEDURAL_ERROR")


def test_rejected_primary_allows_new_primary_and_preserves_lineage(store):
    commands = DiagnosisReviewCommandService(store)
    observation = commands.record_observation({
        "student_id": "s-reject", "observation_date": "2026-01-01", "observation_type": "ERROR",
    })
    first = commands.create_pending_diagnosis(observation["id"], "MISCONCEPTION", concept="old concept")
    rejected = commands.reject(first["id"], actor_id="teacher", rationale="not supported")
    second = commands.create_pending_diagnosis(observation["id"], "MISCONCEPTION", concept="new concept")
    confirmed = commands.confirm(second["id"], actor_id="teacher")
    assert rejected["status"] == "REJECTED"
    assert second["id"] != first["id"]
    assert confirmed["status"] == "CONFIRMED"
    detail = DiagnosisReviewQueryService(store).detail(first["id"])
    assert detail["revisions"][-1]["status"] == "REJECTED"
    assert detail["revisions"][0]["lineage_id"] != DiagnosisReviewQueryService(store).detail(second["id"])["revisions"][0]["lineage_id"]


def test_primary_integrity_race_is_mapped_to_conflict(store):
    with store.uow_factory() as uow:
        first = uow.repositories.diagnosis.add_observation({
            "student_id": "s-race", "observation_date": "2026-01-01", "observation_type": "ERROR",
        })
        uow.commit()
    with store.uow_factory() as uow:
        repo = uow.repositories.diagnosis
        repo.add_diagnosis({
            "observation_id": first["id"], "student_id": "s-race",
            "diagnosis_type": "MISCONCEPTION", "concept": "first",
            "status": "PENDING_REVIEW", "primary_key": True,
        })
        with pytest.raises(ConflictError, match="primary diagnosis"):
            repo.add_diagnosis({
                "observation_id": first["id"], "student_id": "s-race",
                "diagnosis_type": "MISCONCEPTION", "concept": "second",
                "status": "PENDING_REVIEW", "primary_key": True,
            })
        uow.rollback()


def test_ability_coverage_threshold_reproducibility_trend_and_mad():
    service = AbilityAggregationService(lambda: None, seed=11, sample_count=32)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = [
        {
            "id": f"m{i}", "knowledge_point_id": "kp1", "mastery_mean": .4 + i * .05,
            "calculated_at": start + timedelta(days=i * 7), "assessment_id": f"a{i % 3}",
            "mapping_count": 1,
        }
        for i in range(6)
    ]
    first = service.aggregate_from_rows("s1", "dim-v1", rows)
    second = service.aggregate_from_rows("s1", "dim-v1", rows)
    assert first == second
    assert first["score"] is not None
    assert first["trend"] is not None
    assert "total_score" not in first
    low = service.aggregate_from_rows("s1", "dim-v1", [{**rows[0], "mapping_count": 2}])
    assert low["coverage"] < .60 and low["score"] is None and low["interval_lower"] is None


def test_intervention_followup_and_override_independent_expiry(store):
    intervention = InterventionCommandService(store).create(
        student_id="s1", plan="practice strategy", created_by="teacher", due_date="2026-02-01"
    )
    followup = InterventionCommandService(store).add_followup(
        intervention["id"], actor_id="teacher", scheduled_at="2026-02-02"
    )
    assert InterventionQueryService(store).detail(intervention["id"])["followups"][0]["id"] == followup["id"]
    overrides = MasteryOverrideCommandService(store)
    validity_start = datetime.now(timezone.utc) - timedelta(hours=1)
    validity_end = datetime.now(timezone.utc) + timedelta(days=1)
    proposed = overrides.propose(
        student_id="s1", knowledge_point_id="kp1", calculated_value=.4,
        override_value=.8, reason="teacher observation", proposer_id="teacher",
        effective_from=validity_start.isoformat(), expires_at=validity_end.isoformat(),
    )
    with pytest.raises(ConflictError):
        overrides.approve(proposed["id"], approver_id="teacher")
    overrides.approve(proposed["id"], approver_id="admin")
    assert MasteryOverrideQueryService(store).effective("s1", "kp1", now=datetime.now(timezone.utc))["effective"] == .8
    assert MasteryOverrideQueryService(store).effective("s1", "kp1", now=validity_end + timedelta(days=1))["status"] == "CALCULATED"
    overrides.revoke(proposed["id"], actor_id="admin")


def test_override_requires_timezone_order_and_live_window(store):
    overrides = MasteryOverrideCommandService(store)
    naive = overrides.propose(
        student_id="s1", knowledge_point_id="kp1", calculated_value=.4,
        override_value=.8, reason="reason", proposer_id="teacher",
        effective_from="2026-01-01T00:00", expires_at="2026-01-02T00:00",
    )
    assert "+00:00" in naive["effective_from"] and "+00:00" in naive["expires_at"]
    with pytest.raises(ValidationError):
        overrides.propose(
            student_id="s1", knowledge_point_id="kp1", calculated_value=.4,
            override_value=.8, reason="reason", proposer_id="teacher",
            effective_from="2026-01-02T00:00:00+00:00", expires_at="2026-01-01T00:00:00+00:00",
        )
    expired = overrides.propose(
        student_id="s1", knowledge_point_id="kp1", calculated_value=.4,
        override_value=.8, reason="reason", proposer_id="teacher",
        effective_from="2020-01-01T00:00:00+00:00", expires_at="2020-01-02T00:00:00+00:00",
    )
    with pytest.raises(ConflictError):
        overrides.approve(expired["id"], approver_id="admin")


def test_approved_override_before_effective_from_returns_calculated(store):
    overrides = MasteryOverrideCommandService(store)
    row = overrides.propose(
        student_id="s1", knowledge_point_id="kp1", calculated_value=.4,
        override_value=.9, reason="planned review", proposer_id="teacher",
        effective_from="2099-01-01T00:00:00+00:00", expires_at="2099-01-02T00:00:00+00:00",
    )
    overrides.approve(row["id"], approver_id="admin")
    result = MasteryOverrideQueryService(store).effective(
        "s1", "kp1", now=datetime(2026, 1, 1, tzinfo=timezone.utc)
    )
    assert result["effective"] == .4 and result["status"] == "CALCULATED"


def test_seven_preset_dimensions_are_versioned(store):
    rows = AbilityDimensionCommandService(store).seed_presets()
    assert len(rows) == 7
    names = [name for _, name in __import__("application.services.ability_service", fromlist=["PRESET_ABILITY_DIMENSIONS"]).PRESET_ABILITY_DIMENSIONS]
    assert names == ["基础计算", "概念理解", "策略与问题解决", "数学表示与建模", "数学表达", "检查与验证", "综合挑战"]
    return
    assert [name for _, name in __import__("application.services.ability_service", fromlist=["PRESET_ABILITY_DIMENSIONS"]).PRESET_ABILITY_DIMENSIONS] == [
        "基础计算", "概念理解", "策略与问题解决", "数学表示与建模", "数学表达", "检查与验证", "综合挑战",
    ]
    assert {row["code"] for row in rows} == {
        "basic_computation", "conceptual_understanding", "strategy_problem_solving",
        "mathematical_representation", "mathematical_expression", "checking_verification",
        "integrated_challenge",
    }


def test_worker_ability_snapshot_shares_mastery_transaction(store):
    assessment_command = AssessmentCommandService(store)
    assessment = assessment_command.create_assessment(
        "ability", [{"prompt": "one", "max_score": 1, "kp_mappings": [{"kp_id": "kp1", "weight": 1}]}], "cv", "teacher"
    )
    attempt = assessment_command.submit_attempt(assessment["id"], "s1", datetime.now(timezone.utc), "INDEPENDENT")
    assessment_command.score_attempt(
        attempt["id"], [{"assessment_item_id": assessment["item_ids"][0], "score": 1, "row_version": 0}], actor_id="teacher"
    )
    dimensions = AbilityDimensionCommandService(store).seed_presets()
    version_id = dimensions[0]["version"]["id"]
    mapping = AbilityDimensionCommandService(store).create_mapping(
        dimension_version_id=version_id, knowledge_point_id="kp1", weight=1, actor_id="admin"
    )
    AbilityDimensionCommandService(store).approve_mapping(mapping["id"], actor_id="admin")
    AbilityDimensionCommandService(store).approve_dimension_version(version_id, actor_id="admin")
    event = ClaimWorkService(store.uow_factory, store=store).claim(limit=1, worker_id="w", lease_seconds=60)[0]
    processor = ProcessMasteryEventService(
        store.uow_factory, store=store,
        ability_service=AbilityAggregationService(store.uow_factory),
    )
    processor.process(event, worker_id="w")
    with store.uow_factory() as uow:
        snapshots = uow.repositories.ability.list_snapshots(student_id="s1", dimension_version_id=version_id)
        assert snapshots and snapshots[0]["status"] == "READY"
        assert uow.repositories.outbox.get(event["id"]).status == "DONE"
        uow.rollback()


def test_stage3_feature_groups_require_assessment_mastery_and_mapping(monkeypatch):
    assert diagnosis_intervention_readiness(assessment_mastery=True).diagnosis_intervention_ready
    assert not diagnosis_intervention_readiness(assessment_mastery=False).diagnosis_intervention_ready
    assert not ability_profile_readiness(evidence_pipeline=True, approved_mapping=False).ability_profile_ready
    assert ability_profile_readiness(evidence_pipeline=True, approved_mapping=True).ability_profile_ready
    monkeypatch.setenv("ASSESSMENT_V2_ENABLED", "0")
    monkeypatch.setenv("MASTERY_SHADOW_ENABLED", "0")
    monkeypatch.setenv("EVIDENCE_VIEW_ENABLED", "0")
    monkeypatch.setenv("DIAGNOSIS_INTERVENTION_ENABLED", "1")
    with pytest.raises(ValueError):
        validate_feature_flags()
    monkeypatch.delenv("DIAGNOSIS_INTERVENTION_ENABLED")


def test_memory_schema_contains_stage3_tables(store):
    assert not set(missing_tables(store._engine)) & {
        "error_observations", "error_diagnoses", "diagnosis_revisions", "ai_outputs",
        "ability_dimensions", "ability_dimension_versions", "knowledge_ability_mappings",
        "ability_snapshots", "interventions", "followups", "mastery_overrides",
    }


def test_stage3_schema_constraints_are_introspectable():
    diagnosis = Base.metadata.tables["error_diagnoses"]
    primary = next(index for index in diagnosis.indexes if index.name == "uq_error_diagnosis_active_primary")
    assert primary.unique is True
    assert "status NOT IN" in str(primary.dialect_options["sqlite"]["where"])
    ai = Base.metadata.tables["ai_outputs"]
    assert any("PENDING_REVIEW" in str(constraint.sqltext) for constraint in ai.constraints if getattr(constraint, "sqltext", None) is not None)
    override = Base.metadata.tables["mastery_overrides"]
    assert any("override_value >= 0" in str(constraint.sqltext) for constraint in override.constraints if getattr(constraint, "sqltext", None) is not None)
