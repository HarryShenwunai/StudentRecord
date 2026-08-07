"""Traceable evidence contribution construction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


@dataclass(frozen=True)
class EvidenceContribution:
    normalized_score: float
    mapping_weight: float
    context_weight: float
    attempt_weight: float
    recency_weight: float
    validity_weight: float
    base_weight: float
    total_weight: float


class EvidenceBuilder:
    """Build model inputs without changing the immutable response fact."""

    def __init__(self, policy) -> None:
        self.policy = policy

    def build_evidence_contribution(
        self,
        *,
        score: float,
        maximum_score: float,
        mapping_weight: float,
        support_context: str,
        verification_status: str,
        submitted_at: datetime,
        as_of: datetime,
        prior_same_item_at: datetime | None = None,
    ) -> EvidenceContribution:
        if maximum_score <= 0:
            raise ValueError("maximum_score must be greater than 0")
        submitted_at = _aware(submitted_at)
        as_of = _aware(as_of)
        y = clamp(score / maximum_score, 0.0, 1.0)
        context = self.policy.context_weight(support_context)
        attempt = self.policy.attempt_weight(prior_same_item_at, submitted_at)
        validity = self.policy.validity_weight(verification_status)
        elapsed_days = max(0.0, (as_of - submitted_at).total_seconds() / 86400)
        recency = self.policy.recency_weight(elapsed_days)
        base = mapping_weight * context * attempt * validity
        return EvidenceContribution(
            normalized_score=y,
            mapping_weight=mapping_weight,
            context_weight=context,
            attempt_weight=attempt,
            recency_weight=recency,
            validity_weight=validity,
            base_weight=base,
            total_weight=base * recency,
        )


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def build_evidence_contribution(**kwargs) -> EvidenceContribution:
    """Convenience function retained for callers without an explicit builder."""
    policy = kwargs.pop("policy")
    return EvidenceBuilder(policy).build_evidence_contribution(**kwargs)
