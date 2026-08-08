from datetime import datetime, timedelta, timezone

import pytest

from domain.assessment import DomainError, validate_mapping_weights
from domain.mastery import BetaModel, EvidenceBuilder, EvidenceContribution, MasteryPolicy, PolicyEvaluator


def test_mapping_weights_must_sum_to_one():
    with pytest.raises(DomainError):
        validate_mapping_weights([{"kp_id": "a", "weight": 0.6}, {"kp_id": "b", "weight": 0.3}])


def test_beta_mean_for_known_weights():
    posterior = BetaModel().calculate([
        EvidenceContribution(1, 1, 1, 1, 1, 1, 1, 1),
        EvidenceContribution(0, 1, 1, 1, 1, 1, 1, 1),
    ])
    assert posterior.alpha == 2
    assert posterior.beta == 2
    assert posterior.mean == 0.5


def test_insufficient_evidence_is_preferred():
    status = PolicyEvaluator().evaluate_status({
        "effective_evidence_weight": 1, "distinct_date_count": 1, "distinct_item_count": 1,
        "credible_interval_width": 0.1, "credible_interval_lower": 0.9, "credible_interval_upper": 0.95,
    })
    assert status == "INSUFFICIENT_EVIDENCE"


def test_auto_unconfirmed_evidence_does_not_change_prior():
    now = datetime.now(timezone.utc)
    evidence = EvidenceBuilder(MasteryPolicy()).build_evidence_contribution(
        score=1, maximum_score=1, mapping_weight=1, support_context="INDEPENDENT",
        verification_status="AUTO_UNCONFIRMED", submitted_at=now, as_of=now,
    )
    posterior = BetaModel().calculate([evidence])
    assert (posterior.alpha, posterior.beta) == (1, 1)


def test_evidence_recency_depends_on_as_of():
    now = datetime.now(timezone.utc)
    builder = EvidenceBuilder(MasteryPolicy())
    current = builder.build_evidence_contribution(
        score=1, maximum_score=1, mapping_weight=1, support_context="INDEPENDENT",
        verification_status="TEACHER_CONFIRMED", submitted_at=now, as_of=now,
    )
    later = builder.build_evidence_contribution(
        score=1, maximum_score=1, mapping_weight=1, support_context="INDEPENDENT",
        verification_status="TEACHER_CONFIRMED", submitted_at=now, as_of=now + timedelta(days=30),
    )
    assert current.recency_weight == 1
    assert later.recency_weight == 0.5
