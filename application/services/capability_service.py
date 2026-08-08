"""Explicit capability choices and dependency-aware feature group commands."""

from __future__ import annotations

from typing import Any, Callable
import os

from application.errors import ConflictError, FeatureDisabledError, FeatureNotReadyError, ValidationError
from application.feature_flags import ALEMBIC_HEAD
from application.services.ability_service import PRESET_ABILITY_DIMENSIONS


# Kept in the application layer so feature-group commands do not import a
# persistence module merely to validate a key.  Repository rows remain the
# runtime source of truth.
FEATURE_GROUPS = (
    "assessment_mastery",
    "diagnosis_intervention",
    "ability_profile",
    "parent_workspace",
)

_CAPABILITY_STATE_PROVIDER: Callable[[], dict[str, bool | str]] | None = None


def configure_capability_state_provider(provider: Callable[[], dict[str, bool | str]]) -> None:
    """Inject the infrastructure capability probe at composition time."""

    global _CAPABILITY_STATE_PROVIDER
    _CAPABILITY_STATE_PROVIDER = provider


def _default_capability_state() -> dict[str, bool | str]:
    # Safe compatibility probe for isolated application tests.  Production
    # composition injects the bounded infrastructure adapter instead.
    storage_ready = bool(
        (os.environ.get("R2_ENDPOINT_URL") or "").strip()
        and (os.environ.get("R2_BUCKET") or os.environ.get("S3_BUCKET") or "").strip()
        and (os.environ.get("R2_ACCESS_KEY_ID") or "").strip()
        and (os.environ.get("R2_SECRET_ACCESS_KEY") or "").strip()
    )
    vision_ready = bool(
        (os.environ.get("PHOTO_GRADE_API_BASE_URL") or "").strip()
        and (os.environ.get("PHOTO_GRADE_API_MODEL") or "").strip()
        and (os.environ.get("PHOTO_GRADE_API_KEY") or "").strip()
    )
    return {
        "external_storage_ready": storage_ready,
        "external_storage_configured": storage_ready,
        "vision_ready": vision_ready,
        "local_available": True,
    }


CAPABILITY_EXTERNAL = "external"
CAPABILITY_LOCAL = "local"
CAPABILITY_DISABLED = "disabled"
CAPABILITY_CHOICES = frozenset({CAPABILITY_EXTERNAL, CAPABILITY_LOCAL, CAPABILITY_DISABLED})
CAPABILITY_MEDIA = "media_storage"
CAPABILITY_VISION = "vision_processing"
CAPABILITY_PARENT_CHILD = "parent_last_child"


def _factory(target):
    return getattr(target, "uow_factory", target)


class CapabilityPreferenceCommandService:
    """Persist only a deliberate user choice; absence remains unconfigured."""

    def __init__(self, target) -> None:
        self.uow_factory = _factory(target)

    def choose(self, user_id: str, capability: str, choice: str, *, value: str | None = None) -> dict[str, Any]:
        if not user_id or not capability:
            raise ValidationError("user and capability are required")
        if choice not in CAPABILITY_CHOICES:
            raise ValidationError("capability choice must be external, local, or disabled")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.capabilities.set(user_id, capability, choice, value=value)
            uow.commit()
            return row

    def choose_many(self, user_id: str, selections: dict[str, str]) -> list[dict[str, Any]]:
        """Persist a related capability choice set in one transaction."""
        if not user_id or not selections:
            raise ValidationError("user and capability choices are required")
        if any(choice not in CAPABILITY_CHOICES for choice in selections.values()):
            raise ValidationError("capability choice must be external, local, or disabled")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            rows = [uow.repositories.capabilities.set(user_id, key, choice) for key, choice in selections.items()]
            uow.commit()
            return rows

    def choose_last_child(self, user_id: str, student_id: str) -> dict[str, Any]:
        if not student_id:
            raise ValidationError("student is required")
        return self.choose(user_id, CAPABILITY_PARENT_CHILD, CAPABILITY_DISABLED, value=student_id)


class CapabilityPreferenceQueryService:
    def __init__(self, target) -> None:
        self.uow_factory = _factory(target)

    def get(self, user_id: str, capability: str) -> dict[str, Any] | None:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            value = uow.repositories.capabilities.get(user_id, capability)
            uow.rollback()
            return value

    def list(self, user_id: str) -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            value = uow.repositories.capabilities.list_for_user(user_id)
            uow.rollback()
            return value


class CapabilityStateQueryService:
    """Report capability availability without exposing credentials/secrets."""

    @staticmethod
    def get() -> dict[str, bool | str]:
        provider = _CAPABILITY_STATE_PROVIDER
        return dict(provider() if provider is not None else _default_capability_state())


def capability_state() -> dict[str, bool | str]:
    """Application-facing capability state adapter for HTTP/process entrypoints."""
    return CapabilityStateQueryService.get()


class CapabilityConnectivityTestService:
    """Run bounded, secret-free connectivity probes through injected ports."""

    def __init__(self, *, storage_port: Any | None = None, vision_port: Any | None = None) -> None:
        self.storage_port = storage_port
        self.vision_port = vision_port

    def test(self) -> dict[str, Any]:
        storage = self._probe(self.storage_port, "external storage")
        vision = self._probe(self.vision_port, "Vision")
        return {
            "storage": storage,
            "vision": vision,
            "ok": bool(storage["ok"] and vision["ok"]),
        }

    @staticmethod
    def _probe(port: Any | None, label: str) -> dict[str, Any]:
        if port is None:
            return {"ok": False, "state": "NOT_CONFIGURED", "message": f"{label} is not configured"}
        try:
            probe = getattr(port, "check_connectivity", None)
            result = probe() if callable(probe) else bool(getattr(port, "configured", False))
            ok = bool(result.get("ok")) if isinstance(result, dict) else bool(result)
            return {"ok": ok, "state": "READY" if ok else "UNAVAILABLE",
                    "message": "connected" if ok else f"{label} is unavailable"}
        except Exception:
            return {"ok": False, "state": "UNAVAILABLE", "message": f"{label} is unavailable"}

class FeatureGroupConfigCommandService:
    """Manage groups atomically and reject dependency half-open states."""

    def __init__(self, target) -> None:
        self.target = target
        self.uow_factory = _factory(target)

    def set_group(self, group_key: str, *, enabled: bool, actor_id: str,
                  readiness: str | None = None, reason: str | None = None,
                  force_off: bool = False) -> dict[str, Any]:
        if group_key not in FEATURE_GROUPS:
            raise ValidationError("unknown feature group")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            current = {row["group_key"]: row for row in uow.repositories.feature_groups.list()}
            dependents = ("diagnosis_intervention", "ability_profile")
            if group_key == "assessment_mastery" and not enabled and not force_off:
                if any(current.get(key, {}).get("enabled") and not current.get(key, {}).get("force_off") for key in dependents):
                    raise ConflictError("assessment_mastery cannot be disabled while dependent groups are enabled")
            if enabled and not force_off:
                dependencies = {
                    "diagnosis_intervention": ("assessment_mastery",),
                    "ability_profile": ("assessment_mastery",),
                }.get(group_key, ())
                for dependency in dependencies:
                    dep = current.get(dependency)
                    if dep is None or not dep.get("enabled") or dep.get("force_off"):
                        raise ConflictError(f"{group_key} requires {dependency}")
                runtime = _runtime_readiness(self.target, uow)
                if group_key in {"assessment_mastery", "diagnosis_intervention", "ability_profile"}:
                    required = runtime["assessment_mastery"]
                    if group_key == "ability_profile":
                        required = required and runtime["approved_mapping"]
                    if not required:
                        if group_key == "ability_profile" and runtime["assessment_mastery"] and not runtime["approved_mapping"]:
                            preset = runtime.get("ability_preset_readiness") or {}
                            missing_dims = preset.get("missing_dimensions") or []
                            missing_maps = preset.get("missing_mappings") or []
                            if missing_dims:
                                raise ConflictError(
                                    "ability_profile requires active seven-dimension presets; "
                                    "open /settings/ability and seed/activate dimensions first"
                                )
                            if missing_maps:
                                raise ConflictError(
                                    "ability_profile requires an approved knowledge-point mapping "
                                    "on every active dimension; finish approvals in /settings/ability"
                                )
                            raise ConflictError(
                                "ability_profile requires approved seven-dimension mappings in /settings/ability"
                            )
                        raise ConflictError(runtime["reason"])
            state = "READY" if enabled and not force_off else ("FORCE_OFF" if force_off else "NOT_READY")
            row = uow.repositories.feature_groups.set(
                group_key, enabled=enabled, force_off=force_off,
                # ``readiness`` is a legacy DTO field; never trust it as a
                # capability assertion from an HTTP form.
                readiness=state, reason=reason, updated_by=actor_id,
            )
            uow.repositories.audit.record(
                actor_id=actor_id, action="FEATURE_GROUP_UPDATED",
                entity_type="feature_group_config", entity_id=row["id"], after=row,
            )
            if group_key == "assessment_mastery" and force_off:
                for dependent in dependents:
                    dep = current.get(dependent)
                    if dep and dep.get("enabled") and not dep.get("force_off"):
                        updated = uow.repositories.feature_groups.set(
                            dependent, enabled=False, force_off=True,
                            readiness="FORCE_OFF", reason="assessment_mastery emergency force-off",
                            updated_by=actor_id,
                        )
                        uow.repositories.audit.record(
                            actor_id=actor_id, action="FEATURE_GROUP_FORCE_OFF",
                            entity_type="feature_group_config", entity_id=updated["id"], after=updated,
                        )
            uow.commit()
            return row

    def force_off(self, group_key: str, *, actor_id: str, reason: str = "emergency") -> dict[str, Any]:
        return self.set_group(group_key, enabled=False, force_off=True, actor_id=actor_id, reason=reason)


class FeatureReadinessCommandService:
    """Explicit administrator bootstrap for the built-in beta policy/model."""

    def __init__(self, target) -> None:
        self.uow_factory = _factory(target)

    def install_builtin_policy_model(self, *, actor_id: str) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            result = uow.repositories.mastery.install_builtin_policy_model()
            uow.repositories.audit.record(
                actor_id=actor_id, action="BUILTIN_POLICY_MODEL_ACTIVATED",
                entity_type="feature_readiness", entity_id="policy-v1/beta-v1", after=result,
            )
            uow.commit()
            return result


class FeatureGroupConfigQueryService:
    def __init__(self, target) -> None:
        self.target = target
        self.uow_factory = _factory(target)

    def list(self) -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            rows = {row["group_key"]: row for row in uow.repositories.feature_groups.list()}
            uow.rollback()
        return [rows.get(key) or {
            "group_key": key, "enabled": False, "force_off": False,
            "readiness": "NOT_READY", "reason": "not configured",
        } for key in FEATURE_GROUPS]

    def readiness(self, *, migration_head: str | None = None,
                  policy_valid: bool | None = None, model_valid: bool | None = None,
                  worker_heartbeat_normal: bool | None = None,
                  approved_mapping: bool | None = None) -> dict[str, dict[str, Any]]:
        # Optional arguments are retained for diagnostics/tests, but omitted
        # values are always read from schema/repository state.  A caller cannot
        # make production readiness true by posting a readiness form field.
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            facts = _runtime_readiness(self.target, uow)
            uow.rollback()
        migration_ready = facts["migration_head"] if migration_head is None else bool(migration_head == ALEMBIC_HEAD)
        policy_ready = facts["policy_valid"] if policy_valid is None else bool(policy_valid)
        model_ready = facts["model_valid"] if model_valid is None else bool(model_valid)
        heartbeat_ready = facts["worker_heartbeat_normal"] if worker_heartbeat_normal is None else bool(worker_heartbeat_normal)
        mapping_ready = facts["approved_mapping"] if approved_mapping is None else bool(approved_mapping)
        rows = {row["group_key"]: row for row in self.list()}
        assessment_ready = (
            migration_ready and policy_ready and model_ready and heartbeat_ready
        )
        assessment_enabled = bool(rows["assessment_mastery"].get("enabled")) and not bool(rows["assessment_mastery"].get("force_off")) and assessment_ready
        return {
            "assessment_mastery": {
                "ready": assessment_ready,
                "enabled": bool(rows["assessment_mastery"].get("enabled")) and not bool(rows["assessment_mastery"].get("force_off")) and assessment_ready,
                "reason": "ready" if assessment_ready else "schema/policy/model/worker dependencies are not ready",
                **{key: facts[key] for key in ("migration_head", "migration_head_value", "policy_valid", "model_valid", "worker_heartbeat_normal", "approved_mapping", "ability_preset_readiness")},
            },
            "diagnosis_intervention": {
                "ready": assessment_enabled,
                "enabled": bool(rows["diagnosis_intervention"].get("enabled")) and not bool(rows["diagnosis_intervention"].get("force_off")) and assessment_enabled,
                "reason": "requires assessment_mastery",
                **{key: facts[key] for key in ("migration_head", "migration_head_value", "policy_valid", "model_valid", "worker_heartbeat_normal", "approved_mapping", "ability_preset_readiness")},
            },
            "ability_profile": {
                "ready": assessment_enabled and mapping_ready,
                "enabled": bool(rows["ability_profile"].get("enabled")) and not bool(rows["ability_profile"].get("force_off")) and assessment_enabled and mapping_ready,
                "reason": (
                    "ready"
                    if assessment_enabled and mapping_ready
                    else (
                        "requires assessment_mastery"
                        if not assessment_enabled
                        else (
                            "seed and activate seven dimensions in /settings/ability"
                            if (facts.get("ability_preset_readiness") or {}).get("missing_dimensions")
                            else "approve a knowledge-point mapping for every active dimension in /settings/ability"
                        )
                    )
                ),
                **{key: facts[key] for key in ("migration_head", "migration_head_value", "policy_valid", "model_valid", "worker_heartbeat_normal", "approved_mapping", "ability_preset_readiness")},
            },
            "parent_workspace": {
                "ready": True,
                "enabled": bool(rows["parent_workspace"].get("enabled")),
                "reason": "classic read mode remains available while disabled",
                **{key: facts[key] for key in ("migration_head", "migration_head_value", "policy_valid", "model_valid", "worker_heartbeat_normal", "approved_mapping", "ability_preset_readiness")},
            },
}


def _runtime_readiness(target: Any, uow: Any) -> dict[str, Any]:
    """Read actual readiness facts through repository/query ports.

    SQLite/memory bootstraps create their schema explicitly, so a successful
    schema probe is the migration gate.  PostgreSQL requires the deployed
    Alembic head marker; no runtime DDL or implicit production default is
    accepted.
    """
    url = str(getattr(target, "database_url", "") or "")
    schema_ready = bool(getattr(target, "schema_ready", lambda: False)())
    configured_head = uow.repositories.schema.alembic_head()
    if url.startswith("postgresql"):
        migration_ready = schema_ready and configured_head == ALEMBIC_HEAD
    else:
        # SQLite/memory stores are explicitly metadata-bootstrapped by their
        # composition root; no env var is accepted as proof of migration.
        migration_ready = schema_ready and (configured_head in (None, ALEMBIC_HEAD))
    mastery_facts = uow.repositories.mastery.readiness_facts()
    # Only the mastery worker can satisfy the assessment/mastery readiness
    # gate; a healthy wrong-notebook worker is unrelated evidence processing.
    worker_ready = uow.repositories.worker_heartbeats.healthy("mastery")
    preset_mapping = uow.repositories.ability.preset_readiness(
        code for code, _name in PRESET_ABILITY_DIMENSIONS
    )
    approved_mapping = bool(preset_mapping.get("ready"))
    return {
        "migration_head": migration_ready,
        "migration_head_value": configured_head or (ALEMBIC_HEAD if schema_ready and not url.startswith("postgresql") else None),
        "policy_valid": bool(mastery_facts.get("policy_valid")),
        "model_valid": bool(mastery_facts.get("model_valid")),
        "worker_heartbeat_normal": bool(worker_ready),
        "approved_mapping": approved_mapping,
        "ability_preset_readiness": preset_mapping,
        "assessment_mastery": migration_ready and bool(mastery_facts.get("policy_valid")) and bool(mastery_facts.get("model_valid")) and bool(worker_ready),
        "reason": "schema/policy/model/worker dependencies are not ready",
    }


class FeatureAvailabilityQueryService:
    """Runtime gate for persisted feature groups and their readiness facts."""

    def __init__(self, target) -> None:
        self.target = target
        self.query = FeatureGroupConfigQueryService(target)

    def all(self) -> dict[str, dict[str, Any]]:
        return self.query.readiness()

    def get(self, group_key: str) -> dict[str, Any]:
        rows = self.all()
        value = dict(rows.get(group_key) or {
            "group_key": group_key, "enabled": False, "ready": False,
            "configured": False, "reason": "feature group is not configured",
        })
        # Synthetic rows are intentionally marked unconfigured so legacy
        # memory fixtures can opt into compatibility; any persisted row is the
        # authoritative runtime switch.
        configured = False
        for row in self.query.list():
            if row.get("group_key") == group_key and row.get("id"):
                configured = True
                break
        value["configured"] = configured
        value["available"] = bool(value.get("enabled") and value.get("ready"))
        return value

    def require(self, group_key: str, *, compatibility_if_unconfigured: bool = False) -> dict[str, Any]:
        value = self.get(group_key)
        if not value.get("configured") and compatibility_if_unconfigured:
            return value
        if not value.get("enabled") or value.get("force_off"):
            raise FeatureDisabledError(f"{group_key} is disabled")
        if not value.get("ready"):
            raise FeatureNotReadyError(str(value.get("reason") or f"{group_key} is not ready"))
        return value


# Naming aliases used by route/integration callers.
FeatureSettingsCommandService = FeatureGroupConfigCommandService
FeatureSettingsQueryService = FeatureGroupConfigQueryService
CapabilityPreferenceService = CapabilityPreferenceCommandService
