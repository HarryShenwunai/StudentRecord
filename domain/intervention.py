"""Intervention plan vocabulary; plans do not imply causal outcomes."""

from enum import Enum


class InterventionStatus(str, Enum):
    PLANNED = "PLANNED"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class FollowupStatus(str, Enum):
    PLANNED = "PLANNED"
    DUE = "DUE"
    COMPLETED = "COMPLETED"
    MISSED = "MISSED"
