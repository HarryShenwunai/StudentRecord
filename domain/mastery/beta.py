"""Beta posterior used by the evidence mastery model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from scipy.stats import beta as beta_dist

from .evidence import EvidenceContribution


@dataclass(frozen=True)
class BetaPosterior:
    alpha: float
    beta: float
    mean: float
    lower: float
    upper: float
    width: float


class BetaModel:
    """Beta(1, 1) prior with weighted fractional observations."""

    def calculate(self, contributions: Iterable[EvidenceContribution]) -> BetaPosterior:
        alpha = 1.0
        beta = 1.0
        for evidence in contributions:
            # Normalized assessment facts may be Decimal values from the
            # Numeric repository.  The statistical model emits float DTOs,
            # so conversion belongs at this model boundary—not in storage.
            normalized_score = float(evidence.normalized_score)
            alpha += evidence.total_weight * normalized_score
            beta += evidence.total_weight * (1.0 - normalized_score)
        lower, upper = beta_dist.ppf([0.025, 0.975], alpha, beta)
        return BetaPosterior(
            alpha=alpha,
            beta=beta,
            mean=alpha / (alpha + beta),
            lower=float(lower),
            upper=float(upper),
            width=float(upper - lower),
        )
