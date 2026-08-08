"""Runtime feature flags; functions deliberately re-read the environment."""

import os
from dataclasses import dataclass


ALEMBIC_HEAD = "0009"


def _env_flag(name: str, default: bool = False) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def assessment_v2_enabled() -> bool:
    return _env_flag("ASSESSMENT_V2_ENABLED")


def mastery_shadow_enabled() -> bool:
    return _env_flag("MASTERY_SHADOW_ENABLED")


def evidence_view_enabled() -> bool:
    return _env_flag("EVIDENCE_VIEW_ENABLED")


@dataclass(frozen=True)
class FeatureReadiness:
    """Atomic readiness gate for assessment + mastery processing."""

    migration_head: bool
    policy_valid: bool
    model_valid: bool
    worker_heartbeat_normal: bool

    @property
    def ready(self) -> bool:
        return all((self.migration_head, self.policy_valid, self.model_valid, self.worker_heartbeat_normal))

    def as_dict(self) -> dict[str, bool]:
        return {
            "migration_head": self.migration_head,
            "policy_valid": self.policy_valid,
            "model_valid": self.model_valid,
            "worker_heartbeat_normal": self.worker_heartbeat_normal,
            "ready": self.ready,
        }


@dataclass(frozen=True)
class FeatureGroupReadiness:
    """Dependency gate for the diagnosis/intervention and ability groups."""

    assessment_mastery: bool
    approved_mapping: bool = False
    evidence_pipeline: bool = False

    @property
    def diagnosis_intervention_ready(self) -> bool:
        return self.assessment_mastery

    @property
    def ability_profile_ready(self) -> bool:
        return self.evidence_pipeline and self.approved_mapping

    def as_dict(self) -> dict[str, bool]:
        return {
            "assessment_mastery": self.assessment_mastery,
            "approved_mapping": self.approved_mapping,
            "evidence_pipeline": self.evidence_pipeline,
            "diagnosis_intervention_ready": self.diagnosis_intervention_ready,
            "ability_profile_ready": self.ability_profile_ready,
        }


def assessment_mastery_readiness(
    *,
    migration_head: str | None = None,
    expected_head: str = ALEMBIC_HEAD,
    policy_valid: bool = False,
    model_valid: bool = False,
    worker_heartbeat_normal: bool = False,
) -> FeatureReadiness:
    """Return readiness without enabling half of the feature group."""
    actual_head = migration_head or os.environ.get("ALEMBIC_HEAD", "")
    # A prior migration head is never evidence that the current numeric
    # assessment contract is installed.  Production callers must report the
    # exact Alembic head; SQLite fixtures may pass their explicit metadata
    # readiness through the composition root instead of this helper.
    migration_ready = actual_head == expected_head
    return FeatureReadiness(
        migration_head=migration_ready,
        policy_valid=bool(policy_valid),
        model_valid=bool(model_valid),
        worker_heartbeat_normal=bool(worker_heartbeat_normal),
    )


def assessment_mastery_enabled(**kwargs) -> bool:
    """Feature group switch: all dependencies must be ready atomically."""
    return _env_flag("ASSESSMENT_MASTERY_ENABLED") and assessment_mastery_readiness(**kwargs).ready


def assessment_mastery_ready(**kwargs) -> bool:
    """Alias used by readiness probes and deployment checks."""
    return assessment_mastery_readiness(**kwargs).ready


def diagnosis_intervention_readiness(*, assessment_mastery: bool) -> FeatureGroupReadiness:
    return FeatureGroupReadiness(assessment_mastery=bool(assessment_mastery))


def ability_profile_readiness(*, evidence_pipeline: bool, approved_mapping: bool) -> FeatureGroupReadiness:
    return FeatureGroupReadiness(
        assessment_mastery=bool(evidence_pipeline),
        evidence_pipeline=bool(evidence_pipeline),
        approved_mapping=bool(approved_mapping),
    )


def diagnosis_intervention_enabled(*, assessment_mastery: bool | None = None) -> bool:
    configured = _env_flag("DIAGNOSIS_INTERVENTION_ENABLED")
    if not configured:
        configured = _env_flag("DIAGNOSIS_ENABLED") or _env_flag("INTERVENTION_ENABLED")
    if assessment_mastery is None:
        assessment_mastery = _env_flag("ASSESSMENT_MASTERY_ENABLED")
    return configured and bool(assessment_mastery)


def ability_profile_enabled(*, evidence_pipeline: bool | None = None, approved_mapping: bool = False) -> bool:
    configured = _env_flag("ABILITY_PROFILE_ENABLED")
    if evidence_pipeline is None:
        evidence_pipeline = _env_flag("ASSESSMENT_MASTERY_ENABLED")
    return configured and bool(evidence_pipeline) and bool(approved_mapping)


def validate_feature_flags() -> None:
    """Reject every half-open legacy or atomic feature combination."""
    assessment = assessment_v2_enabled() or _env_flag("ASSESSMENT_MASTERY_ENABLED")
    mastery = mastery_shadow_enabled() or _env_flag("ASSESSMENT_MASTERY_ENABLED")
    evidence = evidence_view_enabled()
    if mastery and not assessment:
        raise ValueError("MASTERY_SHADOW_ENABLED requires ASSESSMENT_V2_ENABLED")
    if assessment and not mastery:
        raise ValueError("ASSESSMENT_V2_ENABLED requires the mastery worker group")
    if evidence and not (assessment and mastery):
        raise ValueError("EVIDENCE_VIEW_ENABLED requires the assessment+mastery group")
    diagnosis = _env_flag("DIAGNOSIS_INTERVENTION_ENABLED") or _env_flag("DIAGNOSIS_ENABLED") or _env_flag("INTERVENTION_ENABLED")
    ability = _env_flag("ABILITY_PROFILE_ENABLED")
    if diagnosis and not (assessment and mastery):
        raise ValueError("DIAGNOSIS_INTERVENTION_ENABLED requires the assessment+mastery group")
    if ability and not (assessment and mastery):
        raise ValueError("ABILITY_PROFILE_ENABLED requires the assessment+mastery evidence group")


def validate_feature_groups(*, assessment_mastery: bool, evidence_pipeline: bool,
                            active_approved_mapping: bool) -> FeatureGroupReadiness:
    """Validate runtime dependency facts rather than trusting environment flags."""
    readiness = FeatureGroupReadiness(
        assessment_mastery=bool(assessment_mastery),
        evidence_pipeline=bool(evidence_pipeline),
        approved_mapping=bool(active_approved_mapping),
    )
    if _env_flag("DIAGNOSIS_INTERVENTION_ENABLED") and not readiness.diagnosis_intervention_ready:
        raise ValueError("diagnosis_intervention group is not assessment_mastery ready")
    if _env_flag("ABILITY_PROFILE_ENABLED") and not readiness.ability_profile_ready:
        raise ValueError("ability_profile group requires evidence and an approved mapping")
    return readiness


def force_off_feature_flags() -> None:
    """Emergency-safe fallback used when bootstrap detects an invalid mix."""
    for name in (
        "ASSESSMENT_V2_ENABLED", "MASTERY_SHADOW_ENABLED",
        "EVIDENCE_VIEW_ENABLED", "ASSESSMENT_MASTERY_ENABLED",
        "DIAGNOSIS_INTERVENTION_ENABLED", "DIAGNOSIS_ENABLED",
        "INTERVENTION_ENABLED", "ABILITY_PROFILE_ENABLED",
    ):
        os.environ[name] = "0"


# Function aliases preserve concise call sites while remaining monkeypatch-safe.
ASSESSMENT_V2_ENABLED = assessment_v2_enabled
MASTERY_SHADOW_ENABLED = mastery_shadow_enabled
EVIDENCE_VIEW_ENABLED = evidence_view_enabled
ASSESSMENT_MASTERY_ENABLED = assessment_mastery_enabled
