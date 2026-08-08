"""Assessment domain rules and vocabulary."""

from .rules import validate_mapping_weights, validate_score
from .types import ConflictError, DomainError, MappingWeight, ScoreInput

SUPPORT_CONTEXTS = (
    "INDEPENDENT",
    "OPEN_BOOK",
    "HINTED",
    "TEACHER_GUIDED",
    "GROUP_WORK",
    "UNKNOWN",
    "INVALID",
)
VERIFICATION_STATUSES = (
    "UNVERIFIED",
    "TEACHER_CONFIRMED",
    "AUTO_UNCONFIRMED",
    "INVALID",
)
DATA_SOURCES = ("LIVE", "LEGACY_IMPORT")
GRANULARITIES = ("ITEM", "ASSESSMENT_SUMMARY")
# Singular aliases mirror the names used by the design specification.
VERIFICATION = VERIFICATION_STATUSES
DATA_SOURCE = DATA_SOURCES
GRANULARITY = GRANULARITIES

__all__ = [
    "ConflictError",
    "DATA_SOURCES",
    "DATA_SOURCE",
    "DomainError",
    "GRANULARITIES",
    "GRANULARITY",
    "MappingWeight",
    "SUPPORT_CONTEXTS",
    "ScoreInput",
    "VERIFICATION_STATUSES",
    "VERIFICATION",
    "validate_mapping_weights",
    "validate_score",
]
