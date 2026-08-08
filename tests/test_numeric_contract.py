"""Exact numeric assessment facts and the 0008 migration contract."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import Numeric, select

from application.errors import ValidationError
from domain.assessment.types import DomainError
from application.services.assessment_command_service import AssessmentCommandService
from infrastructure.persistence.orm_models import (
    Base,
    CurriculumVersion,
    ItemKnowledgeMapping,
    ItemResponse,
    ItemVersion,
    RubricScore,
)
from infrastructure.persistence.sqlalchemy_assessment_store import SqlAlchemyAssessmentStore
from models import KnowledgePoint, Student


def _seed_assessment_refs(store):
    with store._uow() as uow:
        uow.repositories.classic.upsert_student(Student(id="student", name="Student", create_time=""))
        for key in ("a", "b", "c"):
            uow.repositories.classic.upsert_knowledge_point(KnowledgePoint(id=key, name=key))
        uow.session.add(CurriculumVersion(id="cv", name="Fixture curriculum", version="cv", status="ACTIVE"))
        uow.commit()


def test_assessment_fact_columns_are_exact_numeric():
    assert isinstance(ItemVersion.__table__.c.maximum_score.type, Numeric)
    assert isinstance(ItemKnowledgeMapping.__table__.c.weight.type, Numeric)
    assert isinstance(ItemResponse.__table__.c.score.type, Numeric)
    assert isinstance(ItemResponse.__table__.c.maximum_score.type, Numeric)
    assert isinstance(RubricScore.__table__.c.score.type, Numeric)
    assert isinstance(RubricScore.__table__.c.maximum_score.type, Numeric)
    assert ItemResponse.__table__.c.score.type.asdecimal is True


def test_decimal_weights_scores_survive_sqlalchemy_without_binary_rounding():
    store = SqlAlchemyAssessmentStore("memory://")
    _seed_assessment_refs(store)
    command = AssessmentCommandService(store)
    assessment = command.create_assessment(
        "exact",
        [{
            "prompt": "fraction",
            "max_score": "1.0",
            "kp_mappings": [
                {"kp_id": "a", "weight": "0.1"},
                {"kp_id": "b", "weight": "0.2"},
                {"kp_id": "c", "weight": "0.7"},
            ],
        }],
        "cv", "teacher",
    )
    attempt = command.submit_attempt(
        assessment["id"], "student", datetime.now(timezone.utc), "INDEPENDENT",
        actor_id="teacher",
    )
    command.score_attempt(
        attempt["id"], [{
            "assessment_item_id": assessment["item_ids"][0],
            "score": "0.3",
            "row_version": 0,
            "rubrics": [{"criterion_code": "fraction", "score": "0.1", "maximum_score": "0.2"}],
        }], actor_id="teacher",
    )
    with store.uow_factory() as uow:
        mappings = list(uow.session.scalars(select(ItemKnowledgeMapping)))
        response = uow.session.scalar(select(ItemResponse))
        rubric = uow.session.scalar(select(RubricScore))
        assert sum((row.weight for row in mappings), Decimal("0")) == Decimal("1.000000")
        assert response.score == Decimal("0.300000")
        assert response.maximum_score == Decimal("1.000000")
        assert rubric.score == Decimal("0.100000")
        uow.rollback()
    store.close()


def test_decimal_score_bound_is_rejected_before_persisting():
    store = SqlAlchemyAssessmentStore("memory://")
    _seed_assessment_refs(store)
    command = AssessmentCommandService(store)
    assessment = command.create_assessment(
        "bounds", [{"prompt": "p", "max_score": "0.3", "kp_mappings": [{"kp_id": "a", "weight": "1"}]}],
        "cv", "teacher",
    )
    attempt = command.submit_attempt(
        assessment["id"], "student", datetime.now(timezone.utc), "INDEPENDENT",
        actor_id="teacher",
    )
    with pytest.raises((ValidationError, DomainError)):
        command.score_attempt(
            attempt["id"], [{"assessment_item_id": assessment["item_ids"][0], "score": "0.300001", "row_version": 0}],
            actor_id="teacher",
        )
    assert not store.responses
    store.close()
