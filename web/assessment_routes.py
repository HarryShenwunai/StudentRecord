"""Register assessment / evidence routes onto the Flask app."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Optional

from flask import Flask, abort, flash, redirect, render_template, request, url_for

from application.errors import ConflictError, NotFoundError, ValidationError
from application.feature_flags import (
    assessment_v2_enabled,
    evidence_view_enabled,
    mastery_shadow_enabled,
)
from application.services.assessment_service import AssessmentService
from application.services.legacy_migration import migrate_legacy_homework
from application.services.mastery_service import (
    parent_evidence_report,
    teacher_evidence_report,
)
from application.services.outbox_service import OutboxService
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

    def _svc() -> AssessmentService:
        return AssessmentService(_store())

    def _drain_outbox() -> None:
        if not mastery_shadow_enabled():
            return
        worker_id = "inline-web"
        events = _store().claim_events(50, worker_id, 60)
        svc = OutboxService(_store())
        for event in events:
            svc.process_one(event, worker_id)

    @app.context_processor
    def _inject_flags() -> dict:
        return {
            "assessment_v2_enabled": assessment_v2_enabled(),
            "evidence_view_enabled": evidence_view_enabled(),
            "mastery_shadow_enabled": mastery_shadow_enabled(),
        }

    @app.route("/assessments", methods=["GET", "POST"])
    def assessments():
        denied = require_perm("homework.write")
        if denied:
            return denied
        if not assessment_v2_enabled():
            abort(404)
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
                assessment = _svc().create_assessment(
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
        assessments_list = sorted(
            store.assessments.values(), key=lambda a: a.get("created_at") or "", reverse=True
        )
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
        if not assessment_v2_enabled():
            abort(404)
        store = _store()
        assessment = store.assessments.get(assessment_id)
        if assessment is None:
            abort(404)
        data = get_data()
        items = [
            store.assessment_items[iid]
            for iid in assessment.get("item_ids", [])
            if iid in store.assessment_items
        ]
        students = filter_students_for_user(list(data.students))
        if request.method == "POST":
            action = request.form.get("action") or "attempt"
            try:
                if action == "attempt":
                    student_id = (request.form.get("student_id") or "").strip()
                    support = (request.form.get("support_context") or "UNKNOWN").strip()
                    submitted = datetime.now(timezone.utc)
                    attempt = _svc().submit_attempt(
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
        attempts = [
            a for a in store.attempts.values() if a["assessment_id"] == assessment_id
        ]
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
        if not assessment_v2_enabled():
            abort(404)
        store = _store()
        assessment = store.assessments.get(assessment_id)
        attempt = store.get_attempt(attempt_id)
        if assessment is None or attempt is None:
            abort(404)
        items = [
            store.assessment_items[iid]
            for iid in assessment.get("item_ids", [])
            if iid in store.assessment_items
        ]
        user = current_user()
        if request.method == "POST":
            try:
                for item in items:
                    raw = request.form.get(f"score_{item['id']}")
                    if raw is None or raw == "":
                        continue
                    score = float(raw)
                    existing = store.get_response_for_item(attempt_id, item["id"])
                    row_version = int(
                        request.form.get(f"row_version_{item['id']}")
                        or (existing["row_version"] if existing else 0)
                    )
                    verification = (
                        request.form.get(f"verification_{item['id']}")
                        or "TEACHER_CONFIRMED"
                    )
                    _svc().mark_response(
                        attempt_id,
                        item["id"],
                        score,
                        float(item["maximum_score"]),
                        verification,
                        row_version,
                        rubrics=None,
                        actor_id=user.id if user else "",
                    )
                _drain_outbox()
                flash_t("flash.responses_saved", "ok")
                return redirect(
                    url_for(
                        "assessment_score",
                        assessment_id=assessment_id,
                        attempt_id=attempt_id,
                    )
                )
            except ConflictError as exc:
                flash_msg(str(exc), "error")
            except (DomainError, ValidationError, ValueError) as exc:
                flash_msg(str(exc), "error")
        responses = {
            r["assessment_item_id"]: r
            for r in store.responses.values()
            if r["attempt_id"] == attempt_id
        }
        return render_template(
            "assessment_score.html",
            assessment=assessment,
            attempt=attempt,
            items=items,
            responses=responses,
        )

    @app.route("/assessments/legacy-migrate", methods=["POST"])
    def assessments_legacy_migrate():
        denied = require_perm("homework.write")
        if denied:
            return denied
        if not assessment_v2_enabled():
            abort(404)
        data = get_data()
        store = _store()
        curriculum = {
            "id": "legacy-v1",
            "knowledge_points": {kp.name: kp.id for kp in data.knowledge_points},
        }
        count = 0
        for hw in data.homeworks:
            before = len(store.migration_map)
            migrate_legacy_homework(hw, curriculum, store)
            if len(store.migration_map) > before:
                count += 1
        _drain_outbox()
        flash_t("flash.legacy_migrated", "ok", count=count)
        return redirect(url_for("assessments"))
