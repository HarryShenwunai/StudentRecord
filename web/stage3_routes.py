"""Diagnosis, intervention and mastery-override HTTP adapters."""

from __future__ import annotations

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

from application.errors import ApplicationError
from application.services.diagnosis_service import DiagnosisReviewCommandService, DiagnosisReviewQueryService
from application.services.intervention_service import InterventionCommandService, InterventionQueryService
from application.services.mastery_override_service import MasteryOverrideCommandService, MasteryOverrideQueryService
from application.services.capability_service import FeatureAvailabilityQueryService


def register_stage3_routes(app: Flask, *, require_perm, current_user) -> None:
    def store():
        # Every stage-3 query/command uses the one composition-root UoW.
        return app.config.get("DB_BACKEND") or app.config["ASSESSMENT_STORE"]

    def wants_json() -> bool:
        return request.is_json or request.accept_mimetypes.best == "application/json"

    def body() -> dict:
        return request.get_json(silent=True) or request.form.to_dict()

    def group_ready(group_key: str = "diagnosis_intervention"):
        backend = app.config.get("DB_BACKEND")
        if backend is not None:
            state = FeatureAvailabilityQueryService(backend).get(group_key)
            if state.get("configured"):
                if not state.get("enabled") or state.get("force_off"):
                    if wants_json():
                        return jsonify({"error": "feature group is disabled", "code": "FEATURE_DISABLED"}), 404
                    abort(404)
                if not state.get("ready"):
                    if wants_json():
                        return jsonify({"error": str(state.get("reason") or "feature group is not ready"), "code": "FEATURE_NOT_READY"}), 503
                    abort(503, description=str(state.get("reason") or "feature group is not ready"))
                return None
        if not app.config.get("FEATURE_FLAGS_ERROR"):
            return None
        if wants_json():
            return jsonify({"error": "feature group is not ready"}), 503
        abort(503, description="diagnosis/intervention feature group is not ready")

    def result_or_error(fn, *, redirect_endpoint: str, **kwargs):
        try:
            result = fn(**kwargs)
        except ApplicationError as exc:
            if wants_json():
                return jsonify({"error": str(exc), "code": exc.code}), exc.status_code
            return redirect(url_for(redirect_endpoint))
        if wants_json():
            return jsonify(result)
        return redirect(url_for(redirect_endpoint))

    @app.route("/diagnoses", methods=["GET"])
    def diagnoses():
        blocked = group_ready()
        if blocked:
            return blocked
        denied = require_perm("diagnosis.read")
        if denied:
            return denied
        query = DiagnosisReviewQueryService(store())
        rows = query.list(
            student_id=request.args.get("student_id") or None,
            status=request.args.get("status") or None,
        )
        if wants_json():
            return jsonify({"diagnoses": rows})
        return render_template("diagnoses.html", diagnoses=rows, students=query.student_options(), error=None)

    @app.post("/diagnoses/observations")
    def diagnosis_observation_create():
        """Teacher-authored observation -> pending diagnosis queue item."""
        blocked = group_ready()
        if blocked:
            return blocked
        denied = require_perm("diagnosis.review")
        if denied:
            return denied
        values = body()
        service = DiagnosisReviewCommandService(store())
        try:
            result = service.record_observation_with_pending_diagnosis(
                {
                    "student_id": values.get("student_id") or "",
                    "item_response_id": values.get("item_response_id") or None,
                    "observation_date": values.get("observation_date") or None,
                    "observation_type": values.get("observation_type") or "TEACHER_NOTE",
                    "details_json": values.get("details_json") or {"note": values.get("note") or ""},
                },
                str(values.get("diagnosis_type") or "INCOMPLETE_EVIDENCE"),
                concept=values.get("concept") or None,
                actor_id=current_user().id,
            )
        except ApplicationError as exc:
            if wants_json():
                return jsonify({"error": str(exc), "code": exc.code}), exc.status_code
            return render_template(
                "diagnoses.html", diagnoses=DiagnosisReviewQueryService(store()).list(),
                students=DiagnosisReviewQueryService(store()).student_options(), error=str(exc),
            ), exc.status_code
        if wants_json():
            return jsonify(result), 201
        return redirect(url_for("diagnoses"))

    @app.route("/diagnoses/<diagnosis_id>", methods=["GET"])
    def diagnosis_detail(diagnosis_id: str):
        blocked = group_ready()
        if blocked:
            return blocked
        denied = require_perm("diagnosis.read")
        if denied:
            return denied
        row = DiagnosisReviewQueryService(store()).detail(diagnosis_id)
        if row is None:
            abort(404)
        if wants_json():
            return jsonify(row)
        return render_template("diagnosis_detail.html", diagnosis=row)

    @app.route("/diagnoses/<diagnosis_id>/confirm", methods=["POST"])
    def diagnosis_confirm(diagnosis_id: str):
        blocked = group_ready()
        if blocked:
            return blocked
        denied = require_perm("diagnosis.review")
        if denied:
            return denied
        values = body()
        return result_or_error(
            DiagnosisReviewCommandService(store()).confirm,
            redirect_endpoint="diagnoses", diagnosis_id=diagnosis_id,
            actor_id=current_user().id, diagnosis_type=values.get("diagnosis_type") or None,
            concept=values.get("concept") or None, rationale=values.get("rationale") or None,
        )

    @app.route("/diagnoses/<diagnosis_id>/modify", methods=["POST"])
    def diagnosis_modify(diagnosis_id: str):
        blocked = group_ready()
        if blocked:
            return blocked
        denied = require_perm("diagnosis.review")
        if denied:
            return denied
        values = body()
        return result_or_error(
            DiagnosisReviewCommandService(store()).modify,
            redirect_endpoint="diagnoses", diagnosis_id=diagnosis_id,
            actor_id=current_user().id, diagnosis_type=values.get("diagnosis_type") or "MISCONCEPTION",
            concept=values.get("concept") or None, rationale=values.get("rationale") or None,
        )

    @app.route("/diagnoses/<diagnosis_id>/reject", methods=["POST"])
    def diagnosis_reject(diagnosis_id: str):
        blocked = group_ready()
        if blocked:
            return blocked
        denied = require_perm("diagnosis.review")
        if denied:
            return denied
        values = body()
        return result_or_error(
            DiagnosisReviewCommandService(store()).reject,
            redirect_endpoint="diagnoses", diagnosis_id=diagnosis_id,
            actor_id=current_user().id, rationale=values.get("rationale") or None,
        )

    @app.route("/interventions", methods=["GET", "POST"])
    def interventions():
        blocked = group_ready()
        if blocked:
            return blocked
        if request.method == "GET":
            denied = require_perm("intervention.read")
            if denied:
                return denied
            query = InterventionQueryService(store())
            rows = query.list(
                student_id=request.args.get("student_id") or None,
                status=request.args.get("status") or None,
            )
            if wants_json():
                return jsonify({"interventions": rows})
            return render_template("interventions.html", interventions=rows, students=query.student_options(), error=None)
        denied = require_perm("intervention.write")
        if denied:
            return denied
        values = body()
        try:
            result = InterventionCommandService(store()).create(
                student_id=values.get("student_id") or "", plan=values.get("plan") or "",
                created_by=current_user().id, owner_id=values.get("owner_id") or None,
                due_date=values.get("due_date") or None,
                diagnosis_id=values.get("diagnosis_id") or None,
                ability_snapshot_id=values.get("ability_snapshot_id") or None,
                teacher_note=values.get("teacher_note") or None,
            )
        except ApplicationError as exc:
            if wants_json():
                return jsonify({"error": str(exc), "code": exc.code}), exc.status_code
            query = InterventionQueryService(store())
            return render_template("interventions.html", interventions=query.list(), students=query.student_options(), error=str(exc)), exc.status_code
        if wants_json():
            # Preserve the classic JSON route's 200 contract for plan create.
            return jsonify(result), 200
        return redirect(url_for("interventions"))

    @app.route("/interventions/<intervention_id>", methods=["GET"])
    def intervention_detail(intervention_id: str):
        blocked = group_ready()
        if blocked:
            return blocked
        denied = require_perm("intervention.read")
        if denied:
            return denied
        row = InterventionQueryService(store()).detail(intervention_id)
        if row is None:
            abort(404)
        if wants_json():
            return jsonify(row)
        return render_template("intervention_detail.html", intervention=row)

    @app.route("/interventions/<intervention_id>/followups", methods=["POST"])
    def intervention_followup(intervention_id: str):
        blocked = group_ready()
        if blocked:
            return blocked
        denied = require_perm("intervention.write")
        if denied:
            return denied
        values = body()
        try:
            result = InterventionCommandService(store()).add_followup(
                intervention_id, actor_id=current_user().id,
                scheduled_at=values.get("scheduled_at") or None,
                retest_response_id=values.get("retest_response_id") or None,
                status=values.get("status") or "PLANNED",
                qualitative_note=values.get("qualitative_note") or None,
            )
        except ApplicationError as exc:
            if wants_json():
                return jsonify({"error": str(exc), "code": exc.code}), exc.status_code
            row = InterventionQueryService(store()).detail(intervention_id)
            if row is None:
                abort(404)
            return render_template("intervention_detail.html", intervention=row, error=str(exc)), exc.status_code
        if wants_json():
            return jsonify(result), 201
        return redirect(url_for("intervention_detail", intervention_id=intervention_id))

    @app.route("/mastery/overrides", methods=["GET", "POST"])
    def mastery_overrides():
        blocked = group_ready("assessment_mastery")
        if blocked:
            return blocked
        if request.method == "GET":
            denied = require_perm("mastery.override.propose")
            if denied:
                return denied
            query = MasteryOverrideQueryService(store())
            rows = query.list(
                student_id=request.args.get("student_id") or None,
                knowledge_point_id=request.args.get("knowledge_point_id") or None,
            )
            if wants_json():
                return jsonify({"overrides": rows})
            return render_template("mastery_overrides.html", overrides=rows, options=query.options(), error=None)
        denied = require_perm("mastery.override.propose")
        if denied:
            return denied
        values = body()
        try:
            result = MasteryOverrideCommandService(store()).propose(
                student_id=values.get("student_id") or "", knowledge_point_id=values.get("knowledge_point_id") or "",
                # The service hydrates the current model value and rejects a
                # mismatching compatibility argument; the HTML form never
                # supplies this field.
                calculated_value=_float_or_none(values.get("calculated_value")),
                override_value=_float_or_none(values.get("override_value")),
                reason=values.get("reason") or "", proposer_id=current_user().id,
                effective_from=values.get("effective_from") or None, expires_at=values.get("expires_at") or None,
            )
        except ApplicationError as exc:
            if wants_json():
                return jsonify({"error": str(exc), "code": exc.code}), exc.status_code
            query = MasteryOverrideQueryService(store())
            return render_template("mastery_overrides.html", overrides=query.list(), options=query.options(), error=str(exc)), exc.status_code
        if wants_json():
            return jsonify(result), 201
        return redirect(url_for("mastery_overrides"))

    @app.route("/mastery/overrides/<override_id>/approve", methods=["POST"])
    def mastery_override_approve(override_id: str):
        blocked = group_ready("assessment_mastery")
        if blocked:
            return blocked
        denied = require_perm("mastery.override.approve")
        if denied:
            return denied
        return result_or_error(
            MasteryOverrideCommandService(store()).approve,
            redirect_endpoint="mastery_overrides", override_id=override_id,
            approver_id=current_user().id,
        )

    @app.route("/mastery/overrides/<override_id>/revoke", methods=["POST"])
    def mastery_override_revoke(override_id: str):
        blocked = group_ready("assessment_mastery")
        if blocked:
            return blocked
        denied = require_perm("mastery.override.approve")
        if denied:
            return denied
        return result_or_error(
            MasteryOverrideCommandService(store()).revoke,
            redirect_endpoint="mastery_overrides", override_id=override_id,
            actor_id=current_user().id,
        )


def _float_or_none(value):
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("override value must be a number") from exc
