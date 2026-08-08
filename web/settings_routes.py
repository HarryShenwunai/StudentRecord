"""Capability and feature-group settings routes.

Settings are intentionally thin HTTP adapters: validation, dependency gates,
and audit writes live in application services, while secrets never enter a
template or JSON response.
"""

from __future__ import annotations

from typing import Any, Callable

from flask import abort, jsonify, redirect, render_template, request, url_for

from application.errors import ConflictError, ValidationError
from application.services.capability_service import (
    CAPABILITY_CHOICES,
    CAPABILITY_MEDIA,
    CAPABILITY_VISION,
    CapabilityPreferenceCommandService,
    CapabilityPreferenceQueryService,
    FeatureGroupConfigCommandService,
    FeatureGroupConfigQueryService,
    FeatureReadinessCommandService,
    CapabilityConnectivityTestService,
)
from application.services.capability_service import capability_state
from application.services.ability_service import (
    AbilityConfigurationQueryService,
    AbilityDimensionCommandService,
)


def _json_requested() -> bool:
    return request.args.get("format") == "json" or request.accept_mimetypes.best == "application/json"


def register_settings_routes(app: Any, *, current_user: Callable[[], Any], backend: Any) -> None:
    def _user() -> Any:
        user = current_user()
        if user is None or not getattr(user, "is_active", False):
            abort(401)
        return user

    @app.route("/settings/features", methods=["GET", "POST"])
    def feature_settings():
        user = _user()
        if getattr(user, "role", "") not in {"admin"}:
            abort(403)
        if backend is None:
            abort(503, description="Database is required for feature settings")
        command = FeatureGroupConfigCommandService(backend)
        if request.method == "POST":
            if (request.form.get("action") or "").strip() == "install_builtin_readiness":
                try:
                    FeatureReadinessCommandService(backend).install_builtin_policy_model(actor_id=user.id)
                except Exception as exc:  # sanitized setup error
                    if _json_requested():
                        return jsonify({"error": str(exc)[:200]}), 409
                    return render_template(
                        "settings/features.html", feature_groups=FeatureGroupConfigQueryService(backend).readiness(),
                        capability_state=capability_state(), error=str(exc)[:200], preferences=[],
                    ), 409
                if _json_requested():
                    return jsonify({"ok": True, "groups": FeatureGroupConfigQueryService(backend).readiness()})
                return redirect(url_for("feature_settings"))
            group_key = (request.form.get("group_key") or "").strip()
            enabled = request.form.get("enabled", "0").lower() in {"1", "true", "on", "yes"}
            force_off = request.form.get("force_off", "0").lower() in {"1", "true", "on", "yes"}
            try:
                command.set_group(
                    group_key,
                    enabled=enabled,
                    force_off=force_off,
                    actor_id=user.id,
                    readiness=request.form.get("readiness") or None,
                    reason=request.form.get("reason") or None,
                )
            except (ValidationError, ConflictError) as exc:
                if _json_requested():
                    return jsonify({"error": str(exc)}), 409
                return render_template(
                    "settings/features.html",
                    feature_groups=FeatureGroupConfigQueryService(backend).readiness(),
                    capability_state=capability_state(),
                    error=str(exc),
                ), 409
            if _json_requested():
                return jsonify({"ok": True, "groups": FeatureGroupConfigQueryService(backend).readiness()})
            return redirect(url_for("feature_settings"))
        rows = FeatureGroupConfigQueryService(backend).readiness()
        preferences = CapabilityPreferenceQueryService(backend).list(user.id)
        selected = {row.get("capability"): row for row in preferences}
        state = capability_state()
        missing_capabilities = [label for key, label, ready in (
            ("media_storage", "R2/S3 私有存储", bool(state.get("external_storage_ready"))),
            ("vision_processing", "Vision 处理", bool(state.get("vision_ready"))),
        ) if not ready and not selected.get(key)]
        payload = {
            "groups": rows,
            "preferences": preferences,
            "capabilities": state,
            "missing_capabilities": missing_capabilities,
        }
        if _json_requested():
            return jsonify(payload)
        return render_template(
            "settings/features.html",
            feature_groups=rows,
            preferences=preferences,
            capability_state=payload["capabilities"],
            missing_capabilities=missing_capabilities,
            error=None,
        )

    @app.post("/settings/capabilities/choose")
    def capability_choice():
        user = _user()
        capability = (request.form.get("capability") or "").strip()
        choice = (request.form.get("choice") or "").strip().lower()
        if request.is_json:
            body = request.get_json(silent=True) or {}
            capability = str(body.get("capability") or capability).strip()
            choice = str(body.get("choice") or choice).strip().lower()
        if capability not in {CAPABILITY_MEDIA, CAPABILITY_VISION} or choice not in CAPABILITY_CHOICES:
            return jsonify({"error": "capability and choice are invalid"}), 400
        if choice == "external" and getattr(user, "role", "") != "admin":
            # Teachers may choose local/manual or disabled, but never write
            # external credentials/preferences or enter the admin wizard.
            payload = {"state": "CONTACT_ADMIN", "message": "请联系管理员连接 R2 与 Vision"}
            if _json_requested() or request.is_json:
                return jsonify(payload)
            return render_template("capability_connect.html", teacher=True, capabilities=capability_state(), missing=[])
        if backend is None:
            abort(503)
        choices = {capability: choice}
        # The visible three-way choice represents the complete local image
        # pipeline, so keep media and Vision modes aligned atomically.
        if capability == CAPABILITY_MEDIA:
            choices[CAPABILITY_VISION] = choice
        row = CapabilityPreferenceCommandService(backend).choose_many(user.id, choices)
        if _json_requested() or request.is_json:
            return jsonify({"ok": True, "preference": row[0] if len(row) == 1 else None, "preferences": row, "capabilities": capability_state()})
        requested_next = (request.form.get("next") or request.args.get("next") or "").strip()
        target = requested_next if requested_next.startswith("/") and not requested_next.startswith("//") else url_for("feature_settings")
        return redirect(target)

    @app.get("/settings/capabilities/connect")
    def capability_connect():
        """Role-aware external connection wizard entrypoint."""
        user = _user()
        state = capability_state()
        missing = [label for key, label, ready in (
            (CAPABILITY_MEDIA, "R2/S3 私有存储", bool(state.get("external_storage_ready"))),
            (CAPABILITY_VISION, "Vision 视觉处理", bool(state.get("vision_ready"))),
        ) if not ready]
        if getattr(user, "role", "") != "admin":
            if _json_requested():
                return jsonify({"state": "CONTACT_ADMIN", "missing": missing})
            return render_template("capability_connect.html", teacher=True, capabilities=state, missing=missing)
        if _json_requested():
            return jsonify({"state": "ADMIN_CONNECT", "missing": missing, "capabilities": state})
        return render_template("capability_connect.html", teacher=False, capabilities=state, missing=missing)

    @app.route("/settings/ability", methods=["GET", "POST"])
    def ability_settings():
        """Administrator setup for the seven preset dimensions and mappings."""
        user = _user()
        if getattr(user, "role", "") != "admin":
            abort(403)
        if backend is None:
            abort(503, description="Database is required for ability settings")
        query = AbilityConfigurationQueryService(backend)
        if request.method == "POST":
            values = request.get_json(silent=True) or request.form.to_dict()
            action = str(values.get("action") or "").strip()
            command = AbilityDimensionCommandService(backend)
            try:
                if action == "seed_presets":
                    result = command.seed_presets(actor_id=user.id)
                elif action == "create_mapping":
                    result = command.create_mapping(
                        dimension_version_id=str(values.get("dimension_version_id") or ""),
                        knowledge_point_id=str(values.get("knowledge_point_id") or ""),
                        weight=float(values.get("weight") or 0), actor_id=user.id,
                    )
                elif action == "approve_mapping":
                    result = command.approve_mapping(str(values.get("mapping_id") or ""), actor_id=user.id)
                elif action == "approve_version":
                    result = command.approve_dimension_version(str(values.get("version_id") or ""), actor_id=user.id)
                else:
                    raise ValidationError("unknown ability setup action")
            except (ValidationError, ConflictError, KeyError) as exc:
                if _json_requested() or request.is_json:
                    return jsonify({"error": str(exc)}), 409
                return render_template("settings/ability.html", config=query.get(), error=str(exc)), 409
            if _json_requested() or request.is_json:
                return jsonify({"ok": True, "result": result, "config": query.get()})
            return redirect(url_for("ability_settings"))
        config = query.get()
        if _json_requested():
            return jsonify(config)
        return render_template("settings/ability.html", config=config, error=None)

    @app.route("/settings/capabilities/test", methods=["GET", "POST"])
    def capability_test():
        user = _user()
        if getattr(user, "role", "") != "admin":
            abort(403)
        # Probes are bounded and adapters are composed by web_app; route code
        # never selects a storage or Vision implementation.
        if request.method == "POST":
            result = CapabilityConnectivityTestService(
                storage_port=app.config.get("EXTERNAL_STORAGE_PORT"),
                vision_port=app.config.get("VISION_PORT"),
            ).test()
            if _json_requested() or request.is_json:
                return jsonify(result)
            return render_template(
                "settings/features.html",
                feature_groups=FeatureGroupConfigQueryService(backend).readiness() if backend else {},
                preferences=[], capability_state=capability_state(), error=None,
                connectivity=result,
            )
        state = capability_state()
        if _json_requested() or request.is_json:
            return jsonify({"state": "READY_TO_TEST", "capabilities": state})
        return render_template("settings/features.html", feature_groups=FeatureGroupConfigQueryService(backend).readiness() if backend else {}, preferences=[], capability_state=state, error=None, connectivity=None)
