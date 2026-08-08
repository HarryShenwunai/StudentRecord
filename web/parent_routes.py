"""Read-only parent workspace routes.

The routes deliberately contain no persistence or model mutation logic.  They
bind every request to the authenticated parent's linked student scope and use
``ParentWorkspaceQueryService`` for the safe, parent-facing projection.
"""

from __future__ import annotations

from typing import Any, Callable

from flask import abort, jsonify, redirect, render_template, request, url_for

from application.services.capability_service import (
    CAPABILITY_PARENT_CHILD,
    CapabilityPreferenceCommandService,
    CapabilityPreferenceQueryService,
    FeatureGroupConfigQueryService,
)
from application.services.parent_workspace_service import ParentWorkspaceQueryService


def _json_requested() -> bool:
    return request.args.get("format") == "json" or request.accept_mimetypes.best == "application/json"


def _parent_workspace_enabled(backend: Any) -> bool:
    if backend is None:
        return False
    try:
        rows = FeatureGroupConfigQueryService(backend).list()
    except Exception:
        return False
    row = next((item for item in rows if item.get("group_key") == "parent_workspace"), None)
    return bool(row and row.get("enabled") and not row.get("force_off"))


def register_parent_routes(
    app: Any,
    *,
    current_user: Callable[[], Any],
    backend: Any,
    assessment_store: Any,
    classic_data: Any,
) -> None:
    """Register parent workspace and child-selection endpoints."""

    def _parent_or_forbidden() -> Any:
        user = current_user()
        if user is None or not getattr(user, "is_active", False):
            abort(401)
        if getattr(user, "role", "") != "parent":
            abort(403)
        return user

    def _linked_students(user: Any) -> list[Any]:
        linked = set(getattr(user, "linked_student_ids", ()) or ())
        rows = [student for student in getattr(classic_data, "students", ()) or () if getattr(student, "id", None) in linked]
        rows.sort(key=lambda row: (getattr(row, "name", "") or "", getattr(row, "id", "")))
        return rows

    def _workspace(user: Any, student_id: str) -> Any:
        linked = set(getattr(user, "linked_student_ids", ()) or ())
        if student_id not in linked:
            # Do not disclose whether an unrelated student exists.
            abort(404)
        return ParentWorkspaceQueryService(
            # The production backend owns both classic facts and normalized
            # v2/media repositories.  Keep one UoW/read port so confirmed
            # manual reviews are visible to the parent projection after
            # restart.  ``assessment_store`` remains a compatibility target
            # for isolated legacy tests only.
            backend or assessment_store,
            classic_data=classic_data,
            backend=backend,
        ).get(student_id, scope_ids=linked)

    @app.get("/parent")
    def parent_workspace():
        user = _parent_or_forbidden()
        students = _linked_students(user)
        selected = None
        if backend is not None:
            pref = CapabilityPreferenceQueryService(backend).get(user.id, CAPABILITY_PARENT_CHILD)
            selected = (pref or {}).get("value")
        if selected not in {getattr(row, "id", None) for row in students}:
            selected = getattr(students[0], "id", None) if students else None
        workspaces: list[dict[str, Any]] = []
        if selected:
            workspaces.append(_workspace(user, selected).to_dict())
        if _json_requested():
            return jsonify({
                "selected_student_id": selected,
                "students": [
                    {"id": row.id, "name": getattr(row, "name", row.id), "grade": getattr(row, "grade", "")}
                    for row in students
                ],
                "workspaces": workspaces,
            })
        return render_template(
            "parent_overview.html",
            parent_students=students,
            selected_student_id=selected,
            selected_workspace=workspaces[0] if workspaces else None,
            parent_workspace_enabled=_parent_workspace_enabled(backend),
        )

    @app.get("/parent/children/<student_id>")
    def parent_child_workspace(student_id: str):
        user = _parent_or_forbidden()
        workspace = _workspace(user, student_id)
        result = workspace.to_dict()
        if _json_requested():
            return jsonify(result)
        return render_template(
            "parent_child.html",
            workspace=workspace,
            workspace_data=result,
            parent_students=_linked_students(user),
            selected_student_id=student_id,
        )

    @app.post("/parent/select-child")
    def parent_select_child():
        user = _parent_or_forbidden()
        if request.is_json:
            body = request.get_json(silent=True) or {}
            student_id = str(body.get("student_id") or "").strip()
        else:
            student_id = (request.form.get("student_id") or "").strip()
        if not student_id or student_id not in set(getattr(user, "linked_student_ids", ()) or ()):
            abort(404)
        CapabilityPreferenceCommandService(backend).choose_last_child(user.id, student_id)
        if _json_requested() or request.is_json:
            return jsonify({"selected_student_id": student_id})
        return redirect(url_for("parent_child_workspace", student_id=student_id))
