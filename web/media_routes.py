"""Authenticated private-media and local manual grading adapters."""

from __future__ import annotations

from io import BytesIO
from typing import Any, Callable

from flask import abort, jsonify, redirect, render_template, request, send_file, url_for

from application.services.capability_service import (
    CAPABILITY_MEDIA,
    CapabilityPreferenceQueryService,
)
from application.services.media_service import (
    ManualMediaReviewCommandService,
    ClassicDataQueryService,
    ObjectStorageError,
    PrivateMediaQueryService,
)
from application.services.capability_service import CapabilityStateQueryService
from application.errors import ApplicationError, ForbiddenError, NotFoundError


def _json_requested() -> bool:
    return request.args.get("format") == "json" or request.accept_mimetypes.best == "application/json"


def register_media_routes(app: Any, *, current_user: Callable[[], Any], backend: Any, classic_data: Any) -> None:
    def _user() -> Any:
        user = current_user()
        if user is None or not getattr(user, "is_active", False):
            abort(401)
        return user

    def _local_choice(user: Any) -> bool:
        if backend is None:
            return False
        pref = CapabilityPreferenceQueryService(backend).get(user.id, CAPABILITY_MEDIA)
        return bool(pref and pref.get("choice") == "local")

    def _student_allowed(user: Any, student_id: str) -> bool:
        if getattr(user, "role", "") == "parent":
            return student_id in set(getattr(user, "linked_student_ids", ()) or ())
        return any(getattr(row, "id", None) == student_id for row in getattr(classic_data, "students", ()) or ())

    @app.get("/media/<media_id>")
    def private_media(media_id: str):
        user = _user()
        if backend is None:
            abort(503)
        # Read metadata first to select the matching private backend.  Bytes
        # never get a public URL and are streamed only after scope validation.
        metadata = PrivateMediaQueryService(backend).metadata(media_id)
        if metadata is None:
            abort(404)
        if getattr(user, "role", "") == "parent" and not _student_allowed(user, str(metadata.get("scope_id") or "")):
            abort(404)
        if getattr(user, "role", "") == "parent" and metadata.get("status") != "ACTIVE":
            abort(404)
        if getattr(user, "role", "") == "teacher" and metadata.get("owner_id") != user.id:
            abort(404)
        try:
            row, data = PrivateMediaQueryService(backend).get(
                media_id,
                owner_id=(metadata.get("owner_id") if getattr(user, "role", "") == "parent" else user.id),
                is_admin=getattr(user, "role", "") == "admin",
            )
        except Exception:
            abort(404)
        return send_file(BytesIO(data), mimetype=row.get("mime_type") or "application/octet-stream", max_age=0, download_name="private-image")

    @app.route("/photo-grade/manual", methods=["GET", "POST"])
    def manual_photo_grade():
        user = _user()
        if getattr(user, "role", "") == "parent":
            abort(403)
        if backend is None:
            abort(503)
        local = _local_choice(user)
        if request.method == "GET":
            return render_template("photo_grade_manual.html", capability_state=CapabilityStateQueryService.get(), local_selected=local, drafts=ManualMediaReviewCommandService(backend).list_drafts(owner_id=user.id))
        if not local:
            payload = {"state": "CAPABILITY_CHOICE_REQUIRED", "capabilities": CapabilityStateQueryService.get()}
            if _json_requested():
                return jsonify(payload), 409
            return render_template("photo_grade_manual.html", **payload, local_selected=False), 409
        student_id = (request.form.get("student_id") or "").strip()
        if not _student_allowed(user, student_id):
            abort(404)
        upload = request.files.get("image")
        if upload is None or not (upload.filename or "").strip():
            return jsonify({"error": "image is required"}), 400
        try:
            correct = int(request.form.get("correct") or 0)
            wrong = int(request.form.get("wrong") or 0)
            total = int(request.form.get("total") or (correct + wrong))
            if correct < 0 or wrong < 0 or total <= 0 or correct + wrong > total:
                raise ValueError("invalid manual grade bounds")
            module = (request.form.get("module_name") or "").strip()
            if not module:
                module = getattr((getattr(classic_data, "knowledge_points", ()) or [None])[0], "name", "")
            review = ManualMediaReviewCommandService(backend, storage_choice="local").create_photo_draft(
                owner_id=user.id, student_id=student_id, data=upload.read(50 * 1024 * 1024 + 1),
                mime_type=upload.mimetype or "", date=request.form.get("date") or "",
                module_name=module, content=request.form.get("content") or "",
                correct=correct, wrong=wrong, total=total, notes=request.form.get("notes") or "",
            )
        except ObjectStorageError as exc:
            return jsonify({"error": exc.code, "message": exc.message}), 400
        except (TypeError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 400
        result = {"review_id": review["id"], "media_id": review["media_id"], "status": "PENDING_REVIEW"}
        if _json_requested():
            return jsonify(result), 201
        return render_template("photo_grade_manual.html", capability_state=CapabilityStateQueryService.get(), local_selected=True, result=result, drafts=ManualMediaReviewCommandService(backend).list_drafts(owner_id=user.id))

    @app.post("/wrong-notebook/manual")
    def manual_wrong_notebook():
        user = _user()
        if getattr(user, "role", "") == "parent":
            abort(403)
        if backend is None:
            abort(503)
        if not _local_choice(user):
            return jsonify({"state": "CAPABILITY_CHOICE_REQUIRED", "capabilities": CapabilityStateQueryService.get()}), 409
        student_id = (request.form.get("student_id") or "").strip()
        if not _student_allowed(user, student_id):
            abort(404)
        upload = request.files.get("image")
        if upload is None or not (upload.filename or "").strip():
            return jsonify({"error": "image is required"}), 400
        try:
            result = ManualMediaReviewCommandService(backend, storage_choice="local").create_notebook_draft(
                owner_id=user.id, student_id=student_id, data=upload.read(50 * 1024 * 1024 + 1),
                mime_type=upload.mimetype or "", filename=upload.filename or "image",
                markdown=(request.form.get("markdown") or "").strip(),
            )
            if _json_requested():
                return jsonify(result), 201
            return redirect(url_for("manual_review_detail", review_id=result["id"]))
        except ObjectStorageError as exc:
            return jsonify({"error": exc.code, "message": exc.message}), 400

    @app.get("/manual-reviews/<review_id>")
    def manual_review_detail(review_id: str):
        user = _user()
        if backend is None:
            abort(503)
        service = ManualMediaReviewCommandService(backend)
        is_admin = getattr(user, "role", "") == "admin"
        try:
            row = service.get_draft(review_id, actor_id=user.id, is_admin=is_admin)
        except (ForbiddenError, NotFoundError):
            abort(404)
        if row is None:
            abort(404)
        media_url = f"/media/{row['media_id']}" if row.get("media_id") else None
        return jsonify(row) if _json_requested() else render_template(
            "manual_review_detail.html", capability_state=CapabilityStateQueryService.get(),
            local_selected=True, review=row, media_url=media_url,
            is_admin=is_admin,
        )

    @app.post("/manual-reviews/<review_id>/update")
    def manual_review_update(review_id: str):
        user = _user()
        changes = request.get_json(silent=True) if request.is_json else request.form.to_dict()
        changes = dict(changes or {})
        for key in ("correct", "wrong", "total"):
            if key in changes and changes[key] not in (None, ""):
                changes[key] = int(changes[key])
        try:
            row = ManualMediaReviewCommandService(backend).update_draft(
                review_id, actor_id=user.id, is_admin=getattr(user, "role", "") == "admin", **changes,
            )
        except (ApplicationError, ValueError) as exc:
            if isinstance(exc, ApplicationError):
                return jsonify({"error": exc.code, "message": str(exc)}), exc.status_code
            return jsonify({"error": "invalid_request", "message": str(exc)}), 400
        if _json_requested() or request.is_json:
            return jsonify(row)
        return redirect(url_for("manual_review_detail", review_id=review_id))

    @app.post("/manual-reviews/<review_id>/confirm")
    def manual_review_confirm(review_id: str):
        user = _user()
        if getattr(user, "role", "") not in {"admin", "teacher"}:
            abort(403)
        try:
            row = ManualMediaReviewCommandService(backend).confirm(
                review_id, reviewer_id=user.id, is_admin=getattr(user, "role", "") == "admin",
            )
        except ApplicationError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status_code
        refreshed = ClassicDataQueryService(backend).load()
        classic_data.students[:] = refreshed.students
        classic_data.homeworks[:] = refreshed.homeworks
        classic_data.defects[:] = refreshed.defects
        classic_data.knowledge_points[:] = refreshed.knowledge_points
        if _json_requested() or request.is_json:
            return jsonify(row)
        return redirect(url_for("manual_review_detail", review_id=review_id))

    @app.post("/manual-reviews/<review_id>/reject")
    def manual_review_reject(review_id: str):
        user = _user()
        if getattr(user, "role", "") not in {"admin", "teacher"}:
            abort(403)
        reason = request.form.get("reason") if not request.is_json else (request.get_json(silent=True) or {}).get("reason")
        try:
            result = ManualMediaReviewCommandService(backend).reject(
                review_id, reviewer_id=user.id, reason=reason or "",
                is_admin=getattr(user, "role", "") == "admin",
            )
        except ApplicationError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status_code
        if _json_requested() or request.is_json:
            return jsonify(result)
        return redirect(url_for("manual_review_detail", review_id=review_id))

    @app.post("/manual-reviews/<review_id>/vision")
    def manual_review_vision(review_id: str):
        user = _user()
        if getattr(user, "role", "") not in {"admin", "teacher"}:
            abort(403)
        vision_port = app.config.get("VISION_PORT")
        if vision_port is None:
            return jsonify({"state": "CAPABILITY_CHOICE_REQUIRED", "message": "Vision 尚未配置"}), 409
        try:
            row = ManualMediaReviewCommandService(backend).request_ai_suggestion(
                review_id, actor_id=user.id, vision_port=vision_port,
                is_admin=getattr(user, "role", "") == "admin",
            )
        except Exception as exc:  # sanitized application error; no stack trace
            return jsonify({"error": "vision_unavailable", "message": str(exc)[:200]}), 409
        return jsonify(row)

    @app.post("/manual-reviews/<review_id>/apply-ai")
    def manual_review_apply_ai(review_id: str):
        user = _user()
        if getattr(user, "role", "") not in {"admin", "teacher"}:
            abort(403)
        try:
            row = ManualMediaReviewCommandService(backend).apply_ai_suggestion(
                review_id, actor_id=user.id, is_admin=getattr(user, "role", "") == "admin",
            )
        except ApplicationError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status_code
        if _json_requested() or request.is_json:
            return jsonify(row)
        return redirect(url_for("manual_review_detail", review_id=review_id))
