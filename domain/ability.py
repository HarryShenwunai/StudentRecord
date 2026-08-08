"""Domain vocabulary for the versioned seven-dimension ability profile."""

from __future__ import annotations

from enum import Enum


class AbilityDimensionCode(str, Enum):
    BASIC_COMPUTATION = "basic_computation"
    CONCEPTUAL_UNDERSTANDING = "conceptual_understanding"
    STRATEGY_PROBLEM_SOLVING = "strategy_problem_solving"
    MATHEMATICAL_REPRESENTATION = "mathematical_representation"
    MATHEMATICAL_EXPRESSION = "mathematical_expression"
    CHECKING_VERIFICATION = "checking_verification"
    INTEGRATED_CHALLENGE = "integrated_challenge"


class AbilityMappingStatus(str, Enum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    RETIRED = "RETIRED"


ABILITY_COVERAGE_THRESHOLD = 0.60
