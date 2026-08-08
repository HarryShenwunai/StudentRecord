"""SQLite acceptance tests for Stage2 worker/application boundaries."""

from datetime import datetime, timedelta, timezone

import pytest

from application.errors import ConflictError, LeaseLostError
from application.feature_flags import assessment_mastery_readiness, validate_feature_flags
from application.services.assessment_command_service import AssessmentCommandService
from application.services.processing_status_service import ProcessingStatusQueryService
from application.services.worker_services import (
    ClaimWorkService,
    ProcessMasteryEventService,
    RetryDeadLetterService,
)
from infrastructure.persistence.orm_models import AuditEvent, CurriculumVersion
from infrastructure.persistence.sqlalchemy_assessment_store import SqlAlchemyAssessmentStore
from models import HomeWorkRecord, KnowledgePoint, Student
from web_app import create_app


def _assessment(store):
    with store._uow() as uow:
        uow.repositories.classic.upsert_student(Student(id="student", name="Student", create_time=""))
        uow.repositories.classic.upsert_knowledge_point(KnowledgePoint(id="kp", name="Fixture KP"))
        uow.session.add(CurriculumVersion(id="cv", name="Fixture", version="cv", status="ACTIVE"))
        uow.commit()
    command = AssessmentCommandService(store)
    assessment = command.create_assessment(
        "atomic",
        [{"prompt": "one", "max_score": "10", "kp_mappings": [{"kp_id": "kp", "weight": "1"}]},
         {"prompt": "two", "max_score": "10", "kp_mappings": [{"kp_id": "kp", "weight": "1"}]}],
        "cv", "teacher",
    )
    attempt = command.submit_attempt(
        assessment["id"], "student", datetime.now(timezone.utc), "INDEPENDENT", actor_id="teacher"
    )
    return command, assessment, attempt


def test_compound_score_rolls_back_every_fact_and_maps_conflict():
    store = SqlAlchemyAssessmentStore("memory://")
    command, assessment, attempt = _assessment(store)
    with pytest.raises(Exception):
        command.score_attempt(
            attempt["id"],
            [{"assessment_item_id": assessment["item_ids"][0], "score": 8, "row_version": 0},
             {"assessment_item_id": assessment["item_ids"][1], "score": 11, "row_version": 0}],
            actor_id="teacher",
        )
    assert not store.responses and not store.outbox

    receipt = command.score_attempt(
        attempt["id"],
        [{"assessment_item_id": assessment["item_ids"][0], "score": 8, "row_version": 0,
          "rubrics": [{"criterion_code": "c1", "score": 1, "maximum_score": 1}]}],
        actor_id="teacher",
    )
    assert receipt.processing_state == "QUEUED"
    with pytest.raises(ConflictError):
        command.score_attempt(
            attempt["id"],
            [{"assessment_item_id": assessment["item_ids"][0], "score": 7, "row_version": 0}],
            actor_id="teacher",
        )
    with store.uow_factory() as uow:
        assert uow.session.query(AuditEvent).count() >= 2
        uow.rollback()


def test_expired_lease_cannot_finalize_or_fail():
    store = SqlAlchemyAssessmentStore("memory://")
    store.enqueue_outbox({"id": "lease-event", "event_type": "X", "aggregate_type": "x",
                          "aggregate_id": "x", "payload": {}, "idempotency_key": "lease-key"})
    with store.uow_factory() as uow:
        uow.repositories.outbox.claim_batch(1, "worker", 60)
        row = uow.repositories.outbox.get("lease-event")
        row.lease_until = datetime.now(timezone.utc) - timedelta(seconds=1)
        assert not uow.repositories.outbox.mark_done("lease-event", "worker")
        assert not uow.repositories.outbox.mark_failed("lease-event", "worker", "late")
        uow.rollback()


def test_process_exception_rolls_back_snapshot_and_leaves_lease_for_retry():
    store = SqlAlchemyAssessmentStore("memory://")
    command, assessment, attempt = _assessment(store)
    command.score_attempt(attempt["id"], [{"assessment_item_id": assessment["item_ids"][0], "score": 8, "row_version": 0}], actor_id="teacher")
    event = ClaimWorkService(store.uow_factory, store=store).claim(limit=1, worker_id="worker", lease_seconds=60)[0]
    with pytest.raises(Exception):
        ProcessMasteryEventService(store.uow_factory, store=store, policy=object()).process(event, worker_id="worker")
    with store.uow_factory() as uow:
        row = uow.repositories.outbox.get(event["id"])
        assert row.status == "RUNNING" and row.processed_at is None
        assert not uow.repositories.mastery.load_facts()["mastery_snapshots"]
        uow.rollback()


def test_worker_persists_normalized_facts_and_duplicate_is_idempotent():
    store = SqlAlchemyAssessmentStore("memory://")
    command, assessment, attempt = _assessment(store)
    command.score_attempt(attempt["id"], [{"assessment_item_id": assessment["item_ids"][0], "score": 8, "row_version": 0}], actor_id="teacher")
    claim = ClaimWorkService(store.uow_factory, store=store).claim(limit=1, worker_id="worker", lease_seconds=60)
    processor = ProcessMasteryEventService(store.uow_factory, store=store)
    assert processor.process(claim[0], worker_id="worker")
    with store.uow_factory() as uow:
        run_count = len(uow.repositories.mastery.load_facts()["model_runs"])
        snapshot_count = len(uow.repositories.mastery.load_facts()["mastery_snapshots"])
        uow.rollback()
    assert run_count == 1 and snapshot_count == 1


def test_status_keeps_old_calculated_at_while_new_evidence_is_queued():
    store = SqlAlchemyAssessmentStore("memory://")
    command, assessment, attempt = _assessment(store)
    command.score_attempt(attempt["id"], [{"assessment_item_id": assessment["item_ids"][0], "score": 8, "row_version": 0}], actor_id="teacher")
    claim = ClaimWorkService(store.uow_factory, store=store).claim(limit=1, worker_id="worker", lease_seconds=60)
    ProcessMasteryEventService(store.uow_factory, store=store).process(claim[0], worker_id="worker")
    old = store.mastery_snapshots[("student", "kp")]["calculated_at"]
    command.score_attempt(attempt["id"], [{"assessment_item_id": assessment["item_ids"][0], "score": 9, "row_version": 1}], actor_id="teacher")
    status = ProcessingStatusQueryService(store).get("student", "kp")
    assert status.has_new_evidence_processing is True
    assert status.calculated_at == old
    assert status.state == "QUEUED"


def test_dead_letter_retry_creates_new_event_and_batch_is_single_uow():
    store = SqlAlchemyAssessmentStore("memory://")
    for index in range(2):
        store.enqueue_outbox({"id": f"dead-{index}", "event_type": "X", "aggregate_type": "x",
                              "aggregate_id": "x", "payload": {}, "idempotency_key": f"dead-key-{index}"})
    with store.uow_factory() as uow:
        uow.repositories.outbox.max_attempts = 1
        for index in range(2):
            uow.repositories.outbox.claim_batch(1, "worker", 60)
            assert uow.repositories.outbox.mark_failed(f"dead-{index}", "worker", "bad")
        uow.commit()
    receipts = RetryDeadLetterService(store.uow_factory).retry_many(["dead-0", "dead-1"], actor_id="admin")
    assert len(receipts) == 2
    with store.uow_factory() as uow:
        for receipt in receipts:
            new = uow.repositories.outbox.get(receipt["id"])
            assert new.status == "QUEUED" and new.attempts == 0
            assert new.retry_of_event_id in {"dead-0", "dead-1"}
        assert uow.repositories.outbox.get("dead-0").status == "DEAD_LETTER"
        assert uow.session.query(AuditEvent).count() == 2
        uow.rollback()


def test_legacy_migrate_only_queues_web_work(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSESSMENT_V2_ENABLED", "1")
    monkeypatch.setenv("MASTERY_SHADOW_ENABLED", "1")
    monkeypatch.setenv("EVIDENCE_VIEW_ENABLED", "1")
    data_file = tmp_path / "data.json"
    data_file.write_text('{"students":[],"homeworks":[],"defects":[],"knowledge_points":[]}', encoding="utf-8")
    app = create_app(data_path=str(data_file), database_url="memory://")
    app.config["TESTING"] = True
    with app.config["DB_BACKEND"].uow_factory() as uow:
        uow.repositories.classic.upsert_student(Student(id="S1", name="Student", create_time=""))
        uow.repositories.classic.upsert_homework(HomeWorkRecord("hw-web", "S1", "2026-01-01", "legacy", 0.8, module_name="kp"))
        uow.session.add(CurriculumVersion(id="legacy-v1", name="Legacy", version="legacy-v1", status="ACTIVE"))
        uow.commit()
    client = app.test_client()
    login = client.post("/login", data={"username": "admin", "password": "Admin123!"}, follow_redirects=True)
    assert login.status_code == 200
    response = client.post("/assessments/legacy-migrate", follow_redirects=True)
    assert response.status_code == 200
    store = app.config["ASSESSMENT_STORE"]
    assert store.outbox and all(row.get("status") == "QUEUED" for row in store.outbox.values())
    assert not store.mastery_snapshots
    event = ClaimWorkService(store.uow_factory, store=store).claim(limit=10, worker_id="worker", lease_seconds=60)[0]
    ProcessMasteryEventService(store.uow_factory, store=store).process(event, worker_id="worker")
    assert store.mastery_snapshots


def test_admin_jobs_json_and_ssr_require_admin_permission(tmp_path):
    data_file = tmp_path / "jobs-data.json"
    data_file.write_text('{"students":[],"homeworks":[],"defects":[],"knowledge_points":[]}', encoding="utf-8")
    app = create_app(data_path=str(data_file), database_url="memory://")
    app.config["TESTING"] = True
    client = app.test_client()
    assert client.get("/admin/jobs", headers={"Accept": "application/json"}).status_code in (302, 303)
    client.post("/login", data={"username": "admin", "password": "Admin123!"}, follow_redirects=True)
    payload = client.get("/admin/jobs", headers={"Accept": "application/json"})
    assert payload.status_code == 200
    assert "queue" in payload.get_json()
    assert client.get("/admin/jobs").status_code == 200


def test_admin_jobs_single_retry_does_not_include_checked_rows(monkeypatch, tmp_path):
    data_file = tmp_path / "jobs-single-data.json"
    data_file.write_text('{"students":[],"homeworks":[],"defects":[],"knowledge_points":[]}', encoding="utf-8")
    app = create_app(data_path=str(data_file), database_url="memory://")
    app.config["TESTING"] = True
    calls = []

    class SpyJobs:
        def __init__(self, _factory):
            pass

        def retry_many(self, event_ids, **_kwargs):
            calls.append(list(event_ids))
            return len(event_ids)

        def dashboard(self):
            return {"workers_online": 0, "heartbeats": [], "queue": {
                "queue_count": 0, "running_count": 0, "oldest_wait_seconds": 0,
                "retry_count": 0, "dead_letter_count": 0, "dead_letters": [],
            }}

    import web_app
    monkeypatch.setattr(web_app, "JobAdminService", SpyJobs)
    client = app.test_client()
    client.post("/login", data={"username": "admin", "password": "Admin123!"}, follow_redirects=True)
    response = client.post(
        "/admin/jobs",
        data={"event_id": ["dead-a", "dead-b"], "single_event_id": "dead-a"},
        follow_redirects=False,
    )
    assert response.status_code in (302, 303)
    assert calls == [["dead-a"]]
    response = client.post(
        "/admin/jobs",
        json={"event_ids": "dead-a"},
        headers={"Accept": "application/json"},
    )
    assert response.status_code == 400 and calls == [["dead-a"]]


def test_feature_flags_reject_half_open_groups(monkeypatch):
    monkeypatch.setenv("ASSESSMENT_V2_ENABLED", "1")
    monkeypatch.setenv("MASTERY_SHADOW_ENABLED", "0")
    monkeypatch.setenv("EVIDENCE_VIEW_ENABLED", "0")
    with pytest.raises(ValueError):
        validate_feature_flags()
    monkeypatch.setenv("MASTERY_SHADOW_ENABLED", "1")
    monkeypatch.setenv("EVIDENCE_VIEW_ENABLED", "1")
    validate_feature_flags()
    assert not assessment_mastery_readiness(migration_head="0006", policy_valid=True, model_valid=True, worker_heartbeat_normal=True).ready
