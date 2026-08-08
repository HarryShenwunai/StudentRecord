"""Assessment value objects and domain exceptions."""

from __future__ import annotations

from dataclasses import dataclass


class DomainError(ValueError):
    """A business invariant was violated."""


class ConflictError(DomainError):
    """An optimistic-concurrency invariant was violated."""


@dataclass(frozen=True)
class MappingWeight:
    knowledge_point_id: str
    weight: float


@dataclass(frozen=True)
class ScoreInput:
    score: float
    maximum_score: float
