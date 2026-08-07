"""Invariant checks for assessment facts."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from .types import DomainError, MappingWeight, ScoreInput

WEIGHT_TOLERANCE = 1e-6


def _weight(value: MappingWeight | Mapping[str, object]) -> float:
    return float(value.weight if isinstance(value, MappingWeight) else value["weight"])


def validate_mapping_weights(
    mappings: Iterable[MappingWeight | Mapping[str, object]], *, tolerance: float = WEIGHT_TOLERANCE
) -> None:
    """Require a non-empty mapping set whose weights sum to one."""
    values = list(mappings)
    if not values:
        raise DomainError("at least one knowledge-point mapping is required")
    weights = [_weight(mapping) for mapping in values]
    if any(weight < 0 or weight > 1 for weight in weights):
        raise DomainError("mapping weights must be between 0 and 1")
    total = sum(weights)
    if abs(total - 1.0) > tolerance:
        raise DomainError(f"mapping weights must sum to 1.0; got {total}")


def validate_score(score: float | ScoreInput, maximum_score: float | None = None) -> None:
    """Require a positive maximum and a score within its inclusive bounds."""
    if isinstance(score, ScoreInput):
        maximum_score = score.maximum_score
        score = score.score
    if maximum_score is None or maximum_score <= 0:
        raise DomainError("maximum_score must be greater than 0")
    if score < 0 or score > maximum_score:
        raise DomainError("score must be between 0 and maximum_score")
