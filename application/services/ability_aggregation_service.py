"""Compatibility module for ability aggregation services."""

from application.services.ability_service import (
    PRESET_ABILITY_DIMENSIONS,
    AbilityAggregationQueryService,
    AbilityAggregationService,
    AbilityDimensionCommandService,
)

__all__ = [
    "PRESET_ABILITY_DIMENSIONS", "AbilityAggregationQueryService",
    "AbilityAggregationService", "AbilityDimensionCommandService",
]

