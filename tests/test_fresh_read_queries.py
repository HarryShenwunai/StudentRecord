"""Read services observe commits made by another long-lived process."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from application.errors import ReadModelUnavailableError
from application.services.assessment_command_service import AssessmentCommandService
from application.services.evidence_query_service import EvidenceQueryService
from application.services.processing_status_service import ProcessingStatusQueryService
from application.services.worker_services import ClaimWorkService, ProcessMasteryEventService
from infrastructure.persistence.sqlalchemy_assessment_store import SqlAlchemyAssessmentStore
from infrastructure.persistence.orm_models import CurriculumVersion
from infrastructure.persistence.orm_models import AuditEvent, OutboxEvent
from sqlalchemy import select
from models import KnowledgePoint, Student


def _seed_assessment_refs(store):
    with store._uow() as uow:
        uow.repositories.classic.upsert_student(Student(id="student", name="Student", create_time=""))
        uow.repositories.classic.upsert_knowledge_point(KnowledgePoint(id="kp", name="Fixture KP"))
        uow.session.add(CurriculumVersion(id="cv", name="Fixture curriculum", version="cv", status="ACTIVE"))
        uow.commit()


def test_web_store_reads_worker_commit_without_restart(tmp_path):
    url = f"sqlite+pysqlite:///{tmp_path / 'cross-process.db'}"
    web_store = SqlAlchemyAssessmentStore(url)
    worker_store = SqlAlchemyAssessmentStore(url)
    try:
        _seed_assessment_refs(web_store)
        command = AssessmentCommandService(web_store)
        assessment = command.create_assessment(
            "cross-process", [{"prompt": "p", "max_score": "1", "kp_mappings": [{"kp_id": "kp", "weight": "1"}]}],
            "cv", "teacher",
        )
        attempt = command.submit_attempt(
            assessment["id"], "student", datetime.now(timezone.utc), "INDEPENDENT",
        )
        command.score_attempt(
            attempt["id"], [{"assessment_item_id": assessment["item_ids"][0], "score": "1", "row_version": 0}],
            actor_id="teacher",
        )
        claim = ClaimWorkService(worker_store.uow_factory, store=worker_store).claim(
            limit=1, worker_id="worker", lease_seconds=60,
        )
        assert ProcessMasteryEventService(worker_store.uow_factory, store=worker_store).process(
            claim[0], worker_id="worker",
        )
        status = ProcessingStatusQueryService(web_store).get("student", "kp")
        assert status.calculated_at is not None
        report = EvidenceQueryService(web_store).teacher_report("student")
        assert report["snapshots"] and report["snapshots"][0]["knowledge_point_id"] == "kp"
    finally:
        worker_store.close()
        web_store.close()


def test_uow_read_failure_never_falls_back_to_stale_cache():
    class BrokenStore:
        mastery_snapshots = {("student", "kp"): {"status": "READY"}}
        outbox = {}
        responses = {}
        assessment_items = {}
        attempts = {}

        def uow_factory(self):
            raise RuntimeError("database unavailable")

    with pytest.raises(ReadModelUnavailableError):
        ProcessingStatusQueryService(BrokenStore()).get("student", "kp")
    with pytest.raises(ReadModelUnavailableError):
        EvidenceQueryService(BrokenStore()).teacher_report("student")


def test_stale_row_version_from_second_store_is_conflict_without_side_effects(tmp_path):
    url = f"sqlite+pysqlite:///{tmp_path / 'optimistic.db'}"
    first = SqlAlchemyAssessmentStore(url)
    second = SqlAlchemyAssessmentStore(url)
    try:
        _seed_assessment_refs(first)
        command_a = AssessmentCommandService(first)
        command_b = AssessmentCommandService(second)
        assessment = command_a.create_assessment(
            "optimistic", [{"prompt": "p", "max_score": "1", "kp_mappings": [{"kp_id": "kp", "weight": "1"}]}],
            "cv", "teacher",
        )
        attempt = command_a.submit_attempt(assessment["id"], "student", datetime.now(timezone.utc), "INDEPENDENT")
        item_id = assessment["item_ids"][0]
        command_a.score_attempt(
            attempt["id"], [{"assessment_item_id": item_id, "score": "0.5", "row_version": 0}], actor_id="teacher"
        )
        command_b.score_attempt(
            attempt["id"], [{"assessment_item_id": item_id, "score": "0.8", "row_version": 1}], actor_id="teacher"
        )
        with second.uow_factory() as uow:
            before_audit = len(list(uow.session.scalars(select(AuditEvent))))
            before_outbox = len(list(uow.session.scalars(select(OutboxEvent))))
            uow.rollback()
        with pytest.raises(Exception, match="row_version"):
            command_a.score_attempt(
                attempt["id"], [{"assessment_item_id": item_id, "score": "0.2", "row_version": 1}], actor_id="teacher"
            )
        with second.uow_factory() as uow:
            response = uow.repositories.mastery.load_facts()["responses"]
            assert next(iter(response.values()))["score"] == Decimal("0.8")
            assert len(list(uow.session.scalars(select(AuditEvent)))) == before_audit
            assert len(list(uow.session.scalars(select(OutboxEvent)))) == before_outbox
            uow.rollback()
    finally:
        second.close()
        first.close()
