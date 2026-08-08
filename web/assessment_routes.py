"""Register assessment / evidence routes onto the Flask app."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Optional

from flask import Flask, abort, flash, redirect, render_template, request, url_for, jsonify

from application.errors import ConflictError, NotFoundError, ReadModelUnavailableError, ValidationError
from application.feature_flags import (
    assessment_v2_enabled,
    evidence_view_enabled,
    mastery_shadow_enabled,
)
from application.services.assessment_command_service import AssessmentCommandService
from application.services.assessment_query_service import AssessmentQueryService
from application.services.legacy_migration import migrate_legacy_homework_batch
from application.services.processing_status_service import ProcessingStatusQueryService
from application.services.capability_service import FeatureAvailabilityQueryService
from domain.assessment.types import DomainError


def register_assessment_routes(
    app: Flask,
    *,
    require_perm: Callable[[str], Any],
    get_data: Callable[[], Any],
    current_user: Callable[[], Any],
    parent_scope_ids: Callable[[], Optional[set]],
    filter_students_for_user: Callable[[list], list],
    flash_t: Callable[..., None],
    flash_msg: Callable[..., None],
) -> None:
    """Attach feature-flagged assessment and evidence endpoints."""

    def _store():
        return app.config["ASSESSMENT_STORE"]

    def _commands() -> AssessmentCommandService:
        return AssessmentCommandService(_store())

    def _queries() -> AssessmentQueryService:
        return AssessmentQueryService(_store())

    def _flags_valid() -> bool:
        """Return whether bootstrap accepted the atomic assessment flags."""
        return not bool(app.config.get("FEATURE_FLAGS_ERROR"))

    def _group_gate(group_key: str, legacy_enabled: bool) -> None:
        backend = app.config.get("DB_BACKEND")
        if backend is not None:
            state = FeatureAvailabilityQueryService(backend).get(group_key)
            if state.get("configured"):
                if not state.get("enabled") or state.get("force_off"):
                    abort(404)
                if not state.get("ready"):
                    abort(503, description=str(state.get("reason") or "feature group is not ready"))
                return
        if not _flags_valid() or not legacy_enabled:
            abort(404)

    @app.context_processor
    def _inject_flags() -> dict:
        flags_ready = _flags_valid()
        backend = app.config.get("DB_BACKEND")
        state = FeatureAvailabilityQueryService(backend).get("assessment_mastery") if backend is not None else {}
        assessment_enabled = bool(state.get("available")) if state.get("configured") else assessment_v2_enabled()
        return {
            "assessment_v2_enabled": flags_ready and assessment_enabled,
            "evidence_view_enabled": flags_ready and assessment_enabled and evidence_view_enabled(),
            "mastery_shadow_enabled": flags_ready and assessment_enabled and mastery_shadow_enabled(),
        }

    @app.route("/assessments", methods=["GET", "POST"])
    def assessments():
        denied = require_perm("homework.write")
        if denied:
            return denied
        _group_gate("assessment_mastery", assessment_v2_enabled())
        data = get_data()
        store = _store()
        user = current_user()
        error = None
        if request.method == "POST":
            title = (request.form.get("title") or "").strip()
            prompts = request.form.getlist("item_prompt")
            max_scores = request.form.getlist("item_max_score")
            kp_names = request.form.getlist("item_knowledge")
            items = []
            try:
                for i, prompt in enumerate(prompts):
                    prompt = (prompt or "").strip()
                    if not prompt:
                        continue
                    max_score = float(max_scores[i] if i < len(max_scores) else 1)
                    kp = (kp_names[i] if i < len(kp_names) else "").strip() or "unmapped"
                    # Resolve KP name → id when catalog has a match.
                    kp_id = kp
                    for point in data.knowledge_points:
                        if point.name == kp:
                            kp_id = point.id
                            break
                    items.append(
                        {
                            "prompt": prompt,
                            "max_score": max_score,
                            "kp_mappings": [{"kp_id": kp_id, "weight": 1.0}],
                        }
                    )
                if not title or not items:
                    raise ValidationError("title and at least one item required")
                assessment = _commands().create_assessment(
                    title,
                    items,
                    "legacy-v1",
                    teacher_id=user.id if user else "",
                )
                flash_t("flash.assessment_created", "ok")
                return redirect(url_for("assessment_detail", assessment_id=assessment["id"]))
            except (DomainError, ValidationError, ValueError) as exc:
                error = str(exc)
                flash_msg(error, "error")
        assessments_list = _queries().list_assessments()
        return render_template(
            "assessments.html",
            assessments=assessments_list,
            knowledge_points=data.knowledge_points,
            error=error,
        )

    @app.route("/assessments/<assessment_id>", methods=["GET", "POST"])
    def assessment_detail(assessment_id: str):
        denied = require_perm("homework.write")
        if denied:
            return denied
        _group_gate("assessment_mastery", assessment_v2_enabled())
        store = _store()
        query = _queries()
        assessment = query.get_assessment(assessment_id)
        if assessment is None:
            abort(404)
        data = get_data()
        items = query.list_items(assessment_id)
        students = filter_students_for_user(list(data.students))
        if request.method == "POST":
            action = request.form.get("action") or "attempt"
            try:
                if action == "attempt":
                    student_id = (request.form.get("student_id") or "").strip()
                    support = (request.form.get("support_context") or "UNKNOWN").strip()
                    submitted = datetime.now(timezone.utc)
                    attempt = _commands().submit_attempt(
                        assessment_id, student_id, submitted, support
                    )
                    flash_t("flash.attempt_created", "ok")
                    return redirect(
                        url_for(
                            "assessment_score",
                            assessment_id=assessment_id,
                            attempt_id=attempt["id"],
                        )
                    )
            except (NotFoundError, ValidationError, DomainError) as exc:
                flash_msg(str(exc), "error")
        attempts = query.list_attempts(assessment_id)
        return render_template(
            "assessment_detail.html",
            assessment=assessment,
            items=items,
            students=students,
            attempts=attempts,
        )

    @app.route(
        "/assessments/<assessment_id>/attempts/<attempt_id>",
        methods=["GET", "POST"],
    )
    def assessment_score(assessment_id: str, attempt_id: str):
        denied = require_perm("homework.write")
        if denied:
            return denied
        _group_gate("assessment_mastery", assessment_v2_enabled())
        store = _store()
        query = _queries()
        assessment = query.get_assessment(assessment_id)
        attempt = query.get_attempt(attempt_id)
        if assessment is None or attempt is None:
            abort(404)
        items = query.list_items(assessment_id)
        user = current_user()
        if request.method == "POST":
            try:
                response_commands = []
                for item in items:
                    raw = request.form.get(f"score_{item['id']}")
                    if raw is None or raw == "":
                        continue
                    existing = query.responses_for_attempt(attempt_id).get(item["id"])
                    row_version = int(
                        request.form.get(f"row_version_{item['id']}")
                        or (existing["row_version"] if existing else 0)
                    )
                    verification = (
                        request.form.get(f"verification_{item['id']}")
                        or "TEACHER_CONFIRMED"
                    )
                    response_commands.append({
                        "assessment_item_id": item["id"],
                        "score": raw,
                        "maximum_score": item["maximum_score"],
                        "verification_status": verification,
                        "row_version": row_version,
                        "rubrics": None,
                    })
                receipt = _commands().score_attempt(
                    attempt_id,
                    response_commands,
                    actor_id=user.id if user else "",
                    assessment_id=assessment_id,
                )
                # Keep the two user-visible facts explicit: persistence is
                # complete, while mastery calculation is asynchronous.
                flash_t("flash.answers_saved", "ok")
                if receipt.outbox_event_ids:
                    flash_t("flash.evidence_queued", "ok")
                return redirect(
                    url_for(
                        "assessment_score",
                        assessment_id=assessment_id,
                        attempt_id=attempt_id,
                    )
                )
            except ConflictError as exc:
                if request.is_json:
                    return jsonify({"error": str(exc), "code": exc.code}), 409
                flash_msg(str(exc), "error")
            except (DomainError, ValidationError, ValueError) as exc:
                flash_msg(str(exc), "error")
        responses = query.responses_for_attempt(attempt_id)
        try:
            processing_statuses = ProcessingStatusQueryService(store).for_attempt(attempt_id)
        except ReadModelUnavailableError as exc:
            if request.is_json:
                return jsonify({"error": str(exc), "code": exc.code}), exc.status_code
            processing_statuses = []
            processing_unavailable = True
        else:
            processing_unavailable = False
        return render_template(
            "assessment_score.html",
            assessment=assessment,
            attempt=attempt,
            items=items,
            responses=responses,
            processing_statuses=processing_statuses,
            processing_unavailable=processing_unavailable,
        )

    @app.route(
        "/assessments/<assessment_id>/attempts/<attempt_id>/processing-status",
        methods=["GET"],
    )
    def assessment_processing_status(assessment_id: str, attempt_id: str):
        denied = require_perm("homework.write")
        if denied:
            return denied
        _group_gate("assessment_mastery", assessment_v2_enabled())
        store = _store()
        attempt = _queries().get_attempt(attempt_id)
        if attempt is None or attempt.get("assessment_id") != assessment_id:
            abort(404)
        try:
            statuses = ProcessingStatusQueryService(store).for_attempt(attempt_id)
        except ReadModelUnavailableError as exc:
            return jsonify({"error": str(exc), "code": exc.code}), exc.status_code
        payload = {"attempt_id": attempt_id, "statuses": statuses}
        return jsonify(payload)

    @app.route("/assessments/legacy-migrate", methods=["POST"])
    def assessments_legacy_migrate():
        denied = require_perm("homework.write")
        if denied:
            return denied
        _group_gate("assessment_mastery", assessment_v2_enabled())
        data = get_data()
        store = _store()
        curriculum = {
            "id": "legacy-v1",
            "knowledge_points": {kp.name: kp.id for kp in data.knowledge_points},
        }
        count = migrate_legacy_homework_batch(data.homeworks, curriculum, store)
        flash_t("flash.legacy_migrated", "ok", count=count)
        return redirect(url_for("assessments"))
