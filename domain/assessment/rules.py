"""Invariant checks for assessment facts."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation

from .types import DomainError, MappingWeight, ScoreInput

WEIGHT_TOLERANCE = Decimal("0.000001")


def _decimal(value: object) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise DomainError("numeric values must be finite decimals") from exc
    if not result.is_finite():
        raise DomainError("numeric values must be finite decimals")
    return result


def _weight(value: MappingWeight | Mapping[str, object]) -> Decimal:
    return _decimal(value.weight if isinstance(value, MappingWeight) else value["weight"])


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
    total = sum(weights, Decimal("0"))
    tolerance_decimal = _decimal(tolerance)
    if abs(total - Decimal("1")) > tolerance_decimal:
        raise DomainError(f"mapping weights must sum to 1.0; got {total}")


def validate_score(score: float | ScoreInput, maximum_score: float | None = None) -> None:
    """Require a positive maximum and a score within its inclusive bounds."""
    if isinstance(score, ScoreInput):
        maximum_score = score.maximum_score
        score = score.score
    score_decimal = _decimal(score)
    maximum_decimal = _decimal(maximum_score)
    if maximum_decimal <= 0:
        raise DomainError("maximum_score must be greater than 0")
    if score_decimal < 0 or score_decimal > maximum_decimal:
        raise DomainError("score must be between 0 and maximum_score")
