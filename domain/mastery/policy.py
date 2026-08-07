"""Versionable policy evaluation for mastery evidence."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from math import pow
from typing import Mapping


@dataclass(frozen=True)
class MasteryPolicy:
    version: str = "policy-v1"
    half_life_days: float = 30.0
    context_weights: Mapping[str, float] = field(
        default_factory=lambda: {
            "INDEPENDENT": 1.0, "OPEN_BOOK": 0.75, "HINTED": 0.5,
            "TEACHER_GUIDED": 0.3, "GROUP_WORK": 0.3, "UNKNOWN": 0.5, "INVALID": 0.0,
        }
    )
    secure_threshold: float = 0.70
    mastery_threshold: float = 0.85
    min_effective_weight: float = 3.0
    min_distinct_dates: int = 2
    min_distinct_items: int = 2
    max_ci_width: float = 0.5

    def context_weight(self, context: str) -> float:
        return self.context_weights.get(context, self.context_weights["UNKNOWN"])

    def attempt_weight(self, prior_same_item_at: datetime | None, submitted_at: datetime) -> float:
        if prior_same_item_at is None:
            return 1.0
        prior, submitted = _aware(prior_same_item_at), _aware(submitted_at)
        elapsed_seconds = max(0.0, (submitted - prior).total_seconds())
        if elapsed_seconds < 30 * 60:
            return 0.25
        if prior.date() == submitted.date():
            return 0.5
        if elapsed_seconds < 7 * 86400:
            return 0.75
        return 1.0

    def validity_weight(self, verification_status: str) -> float:
        return {
            "TEACHER_CONFIRMED": 1.0, "UNVERIFIED": 0.5,
            "AUTO_UNCONFIRMED": 0.0, "INVALID": 0.0,
        }.get(verification_status, 0.0)

    def recency_weight(self, elapsed_days: float) -> float:
        return pow(2.0, -max(0.0, elapsed_days) / self.half_life_days)


class PolicyEvaluator:
    def __init__(self, policy: MasteryPolicy | None = None) -> None:
        self.policy = policy or MasteryPolicy()

    def evaluate_status(self, metrics: Mapping[str, float | int | bool]) -> str:
        get = metrics.get
        if (
            float(get("effective_evidence_weight", 0)) < self.policy.min_effective_weight
            or int(get("distinct_date_count", 0)) < self.policy.min_distinct_dates
            or int(get("distinct_item_count", 0)) < self.policy.min_distinct_items
            or float(get("credible_interval_width", 1)) > self.policy.max_ci_width
        ):
            return "INSUFFICIENT_EVIDENCE"
        lower = float(get("credible_interval_lower", 0))
        upper = float(get("credible_interval_upper", 1))
        if (
            lower >= self.policy.mastery_threshold
            and int(get("distinct_date_count", 0)) >= 3
            and int(get("distinct_item_count", 0)) >= 2
            and bool(get("has_delayed_independent_evidence", False))
        ):
            return "PROFICIENT"
        if upper < self.policy.secure_threshold:
            return "NEEDS_SUPPORT"
        if lower < self.policy.secure_threshold <= upper:
            return "DEVELOPING"
        return "SECURE"


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
