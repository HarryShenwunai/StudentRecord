"""学生作业与知识缺漏管理系统 – Web 入口（Flask）。

PostgreSQL（或 memory://）为权威库；JSON 仅保留显式导入/导出，不再持续双写。
"""

from __future__ import annotations

import logging
import os
import secrets
import sys
import threading
import time
from datetime import date
from io import BytesIO
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import quote

from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from auth.permissions import (
    ALL_PERMISSIONS,
    PERMISSION_GROUPS,
    VALID_ROLES,
    defaults_for_role,
)
from auth.service import (
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_ADMIN_USERNAME,
    AuthService,
    greeting_name,
)
from auth.teacher_key import current_code, seconds_remaining
from db.base import UserRecord
from db.factory import normalize_database_url, try_create_backend
from application.feature_flags import (
    assessment_v2_enabled,
    ability_profile_enabled,
    diagnosis_intervention_enabled,
    evidence_view_enabled,
    mastery_shadow_enabled,
    validate_feature_flags,
)
from application.errors import ApplicationError, ReadModelUnavailableError
from application.services import classic_app_service
from application.persistence_runtime import build_assessment_store
from application.services import wrong_notebook_application_service as wrong_notebook_service
from application.services import settings_application_service as settings_service
from application.services.evidence_query_service import EvidenceQueryService
from application.services.job_admin_service import JobAdminService
from application.services.media_service import ClassicDataQueryService
from application.services.student_command_service import DeleteStudentCommandService
from db.json_bridge import (
    export_app_data_to_bytes,
    import_app_data_from_fileobj,
)
from models import PROGRESS_DISPLAY, VALID_PROGRESS, AppData, normalize_progress
from application.services.legacy_compat import (
    defect_service,
    export_service,
    homework_service,
    knowledge_point_service,
    photo_grade_service,
    stats_service,
    student_service,
)
from storage import DEFAULT_DATA_FILE, ensure_data_file, load_data
from i18n import get_lang, html_lang, make_t, set_lang, translate
from i18n.msg import Msg, as_text
from utils import (
    format_accuracy_delta_pct,
    format_accuracy_pct,
    parse_date,
    parse_freq,
    today_str,
)

PROGRESS_I18N_KEYS = {
    "Not started": "progress.not_started",
    "Improving": "progress.improving",
    "Mastered": "progress.mastered",
}

PERM_I18N_KEYS = {
    "students.read": "perm.students.read",
    "students.write": "perm.students.write",
    "students.edit": "perm.students.edit",
    "students.import": "perm.students.import",
    "homework.write": "perm.homework.write",
    "defects.write": "perm.defects.write",
    "knowledge.write": "perm.knowledge.write",
    "history.read": "perm.history.read",
    "summary.read": "perm.summary.read",
    "summary.export": "perm.summary.export",
    "users.manage": "perm.users.manage",
    "data.sync": "perm.data.sync",
}

PERM_GROUP_I18N_KEYS = {
    "学生": "users.group.students",
    "作业与缺漏": "users.group.records",
    "查询与统计": "users.group.query",
    "系统": "users.group.system",
}


def _setup_console_encoding() -> None:
    if sys.platform != "win32":
        return
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass


ENDPOINT_PERMS: Dict[str, str] = {
    "students": "students.read",
    "students_import": "students.import",
    "homework": "homework.write",
    "homework_edit": "homework.write",
    "homework_delete": "homework.write",
    "assessments": "homework.write",
    "assessment_detail": "homework.write",
    "assessment_score": "homework.write",
    "assessments_legacy_migrate": "homework.write",
    "photo_grade": "homework.write",
    "photo_grade_to_homework": "homework.write",
    "defects": "defects.write",
    "knowledge_points": "knowledge.write",
    "defect_edit": "defects.write",
    "defect_delete": "defects.write",
    "history": "history.read",
    "summary": "summary.read",
    "trend": "summary.read",  # compatibility redirect; same perm as summary
    "summary_export": "summary.export",
    "attention": "summary.read",
    "users": "users.manage",
    "user_edit": "users.manage",
    "user_delete": "users.manage",
    "teacher_key_api": "users.manage",
    "photo_grade_settings": "users.manage",
    "data_sync": "data.sync",
    "data_sync_download": "data.sync",
    "wrong_notebook": "wrong_notebook.read",
    "wrong_notebook_detail": "wrong_notebook.read",
    "wrong_notebook_image": "wrong_notebook.read",
    "wrong_notebook_api_uploads": "wrong_notebook.write",
    "wrong_notebook_api_upload_complete": "wrong_notebook.write",
    "wrong_notebook_api_status": "wrong_notebook.read",
    "wrong_notebook_edit": "wrong_notebook.write",
    "wrong_notebook_retry": "wrong_notebook.write",
    "wrong_notebook_apply_ai": "wrong_notebook.write",
    "wrong_notebook_delete": "wrong_notebook.write",
    "diagnoses": "diagnosis.read",
    "diagnosis_detail": "diagnosis.read",
    "diagnosis_confirm": "diagnosis.review",
    "diagnosis_modify": "diagnosis.review",
    "diagnosis_reject": "diagnosis.review",
    "interventions": "intervention.read",
    "intervention_detail": "intervention.read",
    "intervention_followup": "intervention.write",
    "mastery_overrides": "mastery.override.propose",
    "mastery_override_approve": "mastery.override.approve",
    "mastery_override_revoke": "mastery.override.approve",
    "parent_workspace": "summary.read",
    "parent_child_workspace": "summary.read",
    "parent_select_child": "summary.read",
    "feature_settings": "users.manage",
    "capability_choice": "summary.read",
    "capability_test": "users.manage",
    "private_media": "summary.read",
    "manual_photo_grade": "homework.write",
    "manual_wrong_notebook": "wrong_notebook.write",
    "manual_review_detail": "homework.write",
    "manual_review_update": "homework.write",
    "manual_review_confirm": "homework.write",
    "manual_review_reject": "homework.write",
    "manual_review_vision": "homework.write",
    "manual_review_apply_ai": "homework.write",
    # /account is available to any logged-in user (no code here).
}

# Max size for browser-uploaded business backup JSON (5 MiB).
MAX_BACKUP_UPLOAD_BYTES = 5 * 1024 * 1024

_logger = logging.getLogger(__name__)

# Serializes full-dataset persistence (DB rewrite + JSON snapshot) so
# concurrent gthread requests cannot interleave a save.
_autosave_lock = threading.RLock()


def _env_flag(name: str, default: bool) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw not in ("0", "false", "no", "off")


def _summary_chart_payload(summary: Dict[str, Any]) -> Dict[str, Any]:
    """JSON-safe subset of learning_summary for Chart.js on the summary page."""
    return {
        "average_accuracy": summary.get("average_accuracy"),
        "defect_count": summary.get("defect_count", 0),
        "accuracy_series": summary.get("accuracy_series") or [],
        "progress_distribution": summary.get("progress_distribution") or {},
        "cohort": summary.get("cohort") or {},
    }


def _is_db_operational_error(exc: BaseException) -> bool:
    """True for psycopg OperationalError (connection closed / server gone)."""
    try:
        import psycopg

        if isinstance(exc, psycopg.OperationalError):
            return True
    except ImportError:
        pass
    return type(exc).__name__ == "OperationalError"


def create_app(
    data_path: Optional[str] = None,
    database_url: Optional[str] = None,
) -> Flask:
    """创建 Flask 应用。

    ``database_url`` 默认读 ``DATABASE_URL``。
    测试请传入 ``memory://``。未配置库时 Web 仅显示配置提示页。
    """
    # Local ``.env`` (gitignored). Already-set process env wins.
    from utils import load_dotenv_file

    load_dotenv_file()

    feature_flags_error = None
    try:
        validate_feature_flags()
    except ValueError as exc:
        feature_flags_error = str(exc)

    app = Flask(__name__)
    secret_key = (os.environ.get("FLASK_SECRET_KEY") or "").strip()
    if not secret_key:
        # No shared hardcoded fallback: generate an ephemeral key so sessions
        # work for this run but are invalidated on restart.
        secret_key = secrets.token_hex(32)
        _logger.warning(
            "FLASK_SECRET_KEY 未设置，已生成临时密钥；重启后所有登录会话将失效。"
            "生产环境请设置固定的 FLASK_SECRET_KEY。"
        )
    app.secret_key = secret_key
    # CSRF protection for all mutating POSTs; disable only via env for
    # special tooling (tests use app.config["TESTING"] instead).
    app.config["CSRF_ENABLED"] = _env_flag("CSRF_ENABLED", True)

    style_path = os.path.join(app.static_folder or "", "style.css")
    try:
        app.config["STATIC_VERSION"] = str(int(os.path.getmtime(style_path)))
    except OSError:
        app.config["STATIC_VERSION"] = "0"

    path = data_path or os.environ.get("DATA_FILE") or DEFAULT_DATA_FILE
    app.config["DATA_PATH"] = path
    ensure_data_file(path)

    url = normalize_database_url(database_url)
    app.config["DATABASE_URL"] = url
    app.config["DB_ERROR"] = None
    app.config["FEATURE_FLAGS_ERROR"] = feature_flags_error

    backend = None
    auth: Optional[AuthService] = None
    if url:
        backend, err = try_create_backend(url)
        if backend is None:
            # Do not crash the process: show setup page with the real error.
            app.config["AUTH_ENABLED"] = False
            app.config["DB_ERROR"] = err or "数据库连接失败"
            app.config["APP_DATA"] = load_data(path)
        else:
            app.config["AUTH_ENABLED"] = True
            auth = AuthService(backend)
            auth.ensure_seed_admin()
            # JSON auto-import on empty DB removed — use explicit sync import/export.
            app.config["APP_DATA"] = backend.load_app_data()
    else:
        app.config["AUTH_ENABLED"] = False
        app.config["APP_DATA"] = load_data(path)

    app.config["DB_BACKEND"] = backend
    app.config["AUTH_SERVICE"] = auth
    # Compose a real bytes-only Vision adapter.  Configuration is checked at
    # request time so missing credentials produce a friendly capability state
    # instead of leaving the route permanently wired to ``None``.
    if backend is not None:
        from infrastructure.vision_adapter import build_vision_port
        from infrastructure.object_storage import S3ObjectStorage, build_object_storage, capability_state as infrastructure_capability_state
        from application.services.media_service import configure_storage_factory
        from application.services.capability_service import configure_capability_state_provider

        app.config["VISION_PORT"] = build_vision_port(backend)
        app.config["EXTERNAL_STORAGE_PORT"] = S3ObjectStorage()
        # Concrete object-storage selection belongs to this composition root;
        # application media commands receive the port through this factory.
        configure_storage_factory(build_object_storage)
        configure_capability_state_provider(infrastructure_capability_state)
        app.config["MEDIA_STORAGE_FACTORY"] = build_object_storage
    else:
        app.config["VISION_PORT"] = None
        app.config["EXTERNAL_STORAGE_PORT"] = None
    # Assessment v2 follows the same SQLAlchemy storage contract as the
    # classic backend.  ``memory://`` is a shared SQLite engine for tests and
    # local development; the old dict-only store remains available only to
    # isolated domain/application tests.
    app.config["ASSESSMENT_STORE"] = (
        build_assessment_store(url or "memory://", backend=backend)
        if backend is not None else None
    )

    @app.teardown_appcontext
    def _teardown(_exc: Optional[BaseException]) -> None:
        return None

    def csrf_token() -> str:
        """Per-session CSRF token, created lazily on first render."""
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["_csrf_token"] = token
        return token

    def t(key: str, **kwargs: Any) -> str:
        return translate(key, **kwargs)

    def flash_t(key: str, category: str = "message", **kwargs: Any) -> None:
        flash(t(key, **kwargs), category)

    def flash_msg(message: Any, category: str = "message") -> None:
        """Flash a service ``Msg`` (active lang) or plain string."""
        flash(as_text(message) if isinstance(message, (Msg, str)) else str(message), category)

    def progress_label_i18n(value: str) -> str:
        key = PROGRESS_I18N_KEYS.get(value)
        if key:
            return t(key)
        return t("progress.not_started") if not value else value

    def progress_options_i18n() -> str:
        return " / ".join(t(PROGRESS_I18N_KEYS[p]) for p in VALID_PROGRESS)

    @app.context_processor
    def inject_globals() -> Dict[str, Any]:
        user = getattr(g, "current_user", None)
        perms: Set[str] = set(user.permissions) if user else set()
        lang = get_lang()

        def has_perm(code: str) -> bool:
            return bool(auth and user and auth.user_has_perm(user, code))

        wn_enabled = wrong_notebook_service.is_enabled()
        parent_workspace_enabled = is_parent_workspace_enabled()
        nav_record = (
            bool(user and user.role != "parent")
            and (
            has_perm("students.read")
            or has_perm("homework.write")
            or has_perm("defects.write")
            or has_perm("knowledge.write")
            or (wn_enabled and has_perm("wrong_notebook.read"))
            )
        )
        nav_parent = bool(user and user.role == "parent" and has_perm("summary.read"))
        nav_view = has_perm("history.read") or has_perm("summary.read")
        nav_manage = has_perm("users.manage") or has_perm("data.sync")
        role_labels_i18n = {
            "admin": t("role.admin"),
            "teacher": t("role.teacher"),
            "parent": t("role.parent"),
        }
        flags_ready = not app.config.get("FEATURE_FLAGS_ERROR")
        return {
            "progress_label": progress_label_i18n,
            "PROGRESS_DISPLAY": PROGRESS_DISPLAY,
            "PROGRESS_I18N_KEYS": PROGRESS_I18N_KEYS,
            "VALID_PROGRESS": VALID_PROGRESS,
            "today": today_str(),
            "current_user": user,
            "user_permissions": perms,
            "role_labels": role_labels_i18n,
            "auth_enabled": app.config["AUTH_ENABLED"],
            "db_error": app.config.get("DB_ERROR"),
            "feature_flags_error": app.config.get("FEATURE_FLAGS_ERROR"),
            "has_perm": has_perm,
            "nav_record": nav_record,
            "nav_parent": nav_parent,
            "nav_view": nav_view,
            "nav_manage": nav_manage,
            "can_summary": has_perm("summary.read"),
            "wrong_notebook_enabled": wn_enabled,
            "assessment_v2_enabled": flags_ready and assessment_v2_enabled(),
            "evidence_view_enabled": flags_ready and evidence_view_enabled(),
            "mastery_shadow_enabled": flags_ready and mastery_shadow_enabled(),
            "diagnosis_intervention_enabled": flags_ready and diagnosis_intervention_enabled(),
            "ability_profile_enabled": flags_ready and ability_profile_enabled(),
            "parent_workspace_enabled": parent_workspace_enabled,
            "greeting_name": greeting_name(user) if user else "",
            "truncate_analysis": photo_grade_service.truncate_analysis,
            "format_accuracy_pct": format_accuracy_pct,
            "format_accuracy_delta_pct": format_accuracy_delta_pct,
            "static_version": app.config.get("STATIC_VERSION", "0"),
            "csrf_token": csrf_token,
            "t": make_t(lang),
            "lang": lang,
            "html_lang": html_lang(lang),
        }

    @app.route("/lang/<code>", methods=["GET", "POST"])
    def set_language(code: str):
        set_lang(code)
        target = request.referrer or url_for("index")
        return redirect(target)

    def get_data() -> AppData:
        backend_obj = app.config.get("DB_BACKEND")
        if backend_obj is not None:
            # Compatibility DTOs are a request projection only.  Always
            # reload from the UoW repository so another Web/Worker process's
            # commit is visible without restarting this app.
            fresh = ClassicDataQueryService(backend_obj).load()
            current = app.config.get("APP_DATA")
            if current is None:
                app.config["APP_DATA"] = fresh
                return fresh
            # Preserve the object identity held by legacy templates/tests
            # while replacing each projection list from the authoritative
            # repository result.
            current.students[:] = fresh.students
            current.homeworks[:] = fresh.homeworks
            current.defects[:] = fresh.defects
            current.knowledge_points[:] = fresh.knowledge_points
            return current
        return app.config["APP_DATA"]

    def get_auth() -> AuthService:
        svc = app.config["AUTH_SERVICE"]
        if svc is None:
            abort(503)
        return svc

    def is_parent_workspace_enabled() -> bool:
        """Read the persisted feature-group gate (never an env-only switch)."""
        backend_obj = app.config.get("DB_BACKEND")
        if backend_obj is None:
            return False
        try:
            from application.services.capability_service import FeatureGroupConfigQueryService

            row = next(
                (item for item in FeatureGroupConfigQueryService(backend_obj).list()
                 if item.get("group_key") == "parent_workspace"),
                None,
            )
            return bool(row and row.get("enabled") and not row.get("force_off"))
        except Exception:
            return False

    def autosave() -> None:
        data = get_data()
        backend_obj = app.config["DB_BACKEND"]
        json_path = app.config["DATA_PATH"]
        with _autosave_lock:
            try:
                if backend_obj is not None:
                    if getattr(backend_obj, "_last_command_data_id", None) == id(data):
                        backend_obj._last_command_data_id = None
                        return
                    classic_app_service.persist_app_data(backend_obj, data)
                else:
                    from storage import save_data

                    save_data(data, json_path)
            except OSError as exc:
                flash_t("flash.autosave_fail", "error", error=str(exc))
            except Exception as exc:  # noqa: BLE001
                flash_t("flash.autosave_fail", "error", error=str(exc))

    def current_user() -> Optional[UserRecord]:
        return getattr(g, "current_user", None)

    def parent_scope_ids() -> Optional[Set[str]]:
        user = current_user()
        if user is None or user.role != "parent":
            return None
        return set(user.linked_student_ids)

    def filter_students_for_user(students: List[Any]) -> List[Any]:
        scope = parent_scope_ids()
        if scope is None:
            return students
        return [s for s in students if s.id in scope]

    def require_perm(code: str) -> Optional[Response]:
        user = current_user()
        svc = app.config["AUTH_SERVICE"]
        if svc is None or user is None or not svc.user_has_perm(user, code):
            flash_t("flash.forbidden", "error")
            return redirect(url_for("index"))
        return None

    def parse_optional_date_filters() -> Tuple[bool, Optional[str], Optional[str], str]:
        date_from_raw = (request.values.get("date_from") or "").strip()
        date_to_raw = (request.values.get("date_to") or "").strip()
        date_from: Optional[str] = None
        date_to: Optional[str] = None
        if date_from_raw:
            ok, parsed, err = parse_date(date_from_raw)
            if not ok:
                return False, None, None, err
            date_from = parsed
        if date_to_raw:
            ok, parsed, err = parse_date(date_to_raw)
            if not ok:
                return False, None, None, err
            date_to = parsed
        return True, date_from, date_to, ""

    def resolve_scoped_students(
        name: str,
    ) -> Tuple[bool, str, List[Any]]:
        """Resolve students by name/id within the current user's parent scope."""
        query = (name or "").strip()
        if not query:
            return False, t("flash.name_required"), []
        found = student_service.resolve_students_by_name_or_id(get_data(), query)
        found = filter_students_for_user(found)
        if not found:
            return False, t("flash.student_not_found", query=query), []
        return True, "", found

    @app.before_request
    def load_user_and_guard() -> Optional[Response]:
        g.current_user = None
        # Always allow health checks (Railway) without auth/DB.
        if request.endpoint == "health":
            return None
        if not app.config["AUTH_ENABLED"]:
            # Allow landing/auth pages as 200 UX; only force setup for other routes.
            if request.endpoint in (
                None,
                "static",
                "setup_required",
                "index",
                "login",
                "register",
                "logout",
                "health",
                "set_language",
            ):
                return None
            return redirect(url_for("setup_required"))

        svc: AuthService = app.config["AUTH_SERVICE"]
        uid = session.get("user_id")
        if uid:
            try:
                g.current_user = svc.backend.get_user_by_id(uid)
            except Exception as exc:
                # Store layer already retried once; still failing → friendly degrade.
                if not _is_db_operational_error(exc):
                    raise
                session.clear()
                g.current_user = None
                flash_t("flash.service_unavailable", "error")
                public_eps_early = (
                    None,
                    "static",
                    "login",
                    "logout",
                    "register",
                    "index",
                    "setup_required",
                    "health",
                    "set_language",
                )
                if request.endpoint in public_eps_early:
                    return None
                return redirect(url_for("login", next=request.path))

        ep = request.endpoint
        public_eps = (
            None,
            "static",
            "login",
            "logout",
            "register",
            "index",
            "setup_required",
            "health",
            "set_language",
        )
        if ep in public_eps:
            # Logged-in users should not stay on login/register.
            if ep in ("login", "register") and g.current_user and g.current_user.is_active:
                return redirect(url_for("index"))
            return None

        if g.current_user is None or not g.current_user.is_active:
            session.clear()
            if (request.path or "").startswith("/api/"):
                return jsonify({"error": "unauthorized", "message": "请先登录"}), 401
            flash_t("flash.login_required", "error")
            return redirect(url_for("login", next=request.path))

        # Route-level permission (POST students add checked inside view).
        needed = ENDPOINT_PERMS.get(ep or "")
        if needed and not svc.user_has_perm(g.current_user, needed):
            if (request.path or "").startswith("/api/"):
                return jsonify({"error": "forbidden", "message": "无权限"}), 403
            flash_t("flash.forbidden", "error")
            return redirect(url_for("index"))
        return None

    @app.before_request
    def csrf_protect() -> Optional[Response]:
        """Reject mutating POSTs without a valid per-session CSRF token.

        Skipped under TESTING (unit tests drive views directly) or when
        explicitly disabled via ``CSRF_ENABLED=0``.
        """
        if request.method != "POST":
            return None
        if app.config.get("TESTING") or not app.config.get("CSRF_ENABLED", True):
            return None
        expected = session.get("_csrf_token") or ""
        supplied = (
            request.form.get("_csrf_token")
            or request.headers.get("X-CSRF-Token")
            or ""
        )
        if expected and supplied and secrets.compare_digest(expected, supplied):
            return None
        _logger.warning("CSRF 校验失败：%s %s", request.method, request.path)
        if (request.path or "").startswith("/api/"):
            return jsonify({"error": "csrf", "message": "CSRF 校验失败"}), 403
        flash_t("flash.csrf", "error")
        referrer = request.referrer or ""
        if referrer.startswith(request.host_url):
            return redirect(referrer)
        return redirect(url_for("index"))

    @app.route("/health")
    def health():
        """Liveness for Railway / load balancers — always 200 once the process listens."""
        return {"status": "ok"}, 200

    @app.route("/setup")
    def setup_required():
        # Use 200 so browsers and mistaken healthchecks on /setup still render.
        return render_template(
            "setup_required.html",
            db_error=app.config.get("DB_ERROR"),
            database_url_set=bool(app.config.get("DATABASE_URL")),
        )

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if not app.config["AUTH_ENABLED"]:
            return redirect(url_for("setup_required"))
        svc = get_auth()
        if current_user() is not None:
            if current_user().role == "parent" and is_parent_workspace_enabled():
                return redirect(url_for("parent_workspace"))
            return redirect(url_for("index"))
        requested_audience = request.args.get("audience") or request.form.get("audience") or "all"
        audience = (
            requested_audience
            if requested_audience in ("parent", "teacher")
            else "all"
        )
        if request.method == "POST":
            username = request.form.get("username") or ""
            password = request.form.get("password") or ""
            ok, msg, user = svc.authenticate(username, password)
            if ok and user is not None:
                session.clear()
                session["user_id"] = user.id
                session["username"] = user.username
                flash_msg(msg, "ok")
                nxt = (request.args.get("next") or request.form.get("next") or "").strip()
                if nxt.startswith("/") and not nxt.startswith("//"):
                    return redirect(nxt)
                if user.role == "parent" and is_parent_workspace_enabled():
                    return redirect(url_for("parent_workspace"))
                return redirect(url_for("index"))
            flash_msg(msg, "error")
        return render_template("login.html", audience=audience)

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if not app.config["AUTH_ENABLED"]:
            return redirect(url_for("setup_required"))
        svc = get_auth()
        if current_user() is not None:
            return redirect(url_for("index"))
        form_values = {
            "email": "",
            "display_name": "",
            "access_key": "",
        }
        if request.method == "POST":
            email = request.form.get("email") or ""
            display_name = request.form.get("display_name") or ""
            password = request.form.get("password") or ""
            confirm = request.form.get("confirm_password") or ""
            access_key = request.form.get("access_key") or ""
            form_values = {
                "email": email.strip(),
                "display_name": display_name.strip(),
                "access_key": access_key.strip(),
            }
            ok, user, msg = svc.register_with_email(
                email,
                password,
                display_name,
                confirm_password=confirm,
                access_key=access_key,
            )
            if ok and user is not None:
                session.clear()
                session["user_id"] = user.id
                session["username"] = user.username
                flash_msg(msg, "ok")
                return redirect(url_for("index"))
            flash_msg(msg, "error")
        return render_template("register.html", form_values=form_values)

    @app.route("/logout", methods=["POST", "GET"])
    def logout():
        session.clear()
        flash_t("flash.logged_out", "ok")
        return redirect(url_for("index"))

    @app.route("/account", methods=["GET", "POST"])
    def account():
        """Logged-in user changes own password."""
        user = current_user()
        if user is None:
            flash_t("flash.login_required", "error")
            return redirect(url_for("login", next="/account"))
        svc = get_auth()
        if request.method == "POST":
            current_pw = request.form.get("current_password") or ""
            new_pw = request.form.get("new_password") or ""
            confirm = request.form.get("confirm_password") or ""
            ok, msg = svc.change_own_password(
                user, current_pw, new_pw, confirm_password=confirm
            )
            flash_msg(msg, "ok" if ok else "error")
            if ok:
                # Refresh session user hash is not stored; re-fetch for greetings.
                refreshed = svc.backend.get_user_by_id(user.id)
                if refreshed is not None:
                    g.current_user = refreshed
                return redirect(url_for("account"))
        return render_template("account.html", user=user)

    @app.after_request
    def no_store_for_authenticated(response: Response) -> Response:
        """Avoid bfcache of authenticated shells after logout."""
        # Leave Flask static assets alone (avoids odd Cache-Control on CSS/JS).
        if request.endpoint == "static":
            return response
        if getattr(g, "current_user", None) is not None:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
        return response

    @app.route("/")
    def index():
        user = current_user()
        if user is None:
            return render_template("landing.html")
        if user.role == "parent" and is_parent_workspace_enabled():
            return redirect(url_for("parent_workspace"))
        data = get_data()
        students = filter_students_for_user(data.students)
        role_leads = {
            "admin": t("home.lead_admin"),
            "teacher": t("home.lead_teacher"),
            "parent": t("home.lead_parent"),
        }
        show_attention = user.role in ("admin", "teacher") and get_auth().user_has_perm(
            user, "summary.read"
        )
        attention_preview_count = 0
        if show_attention:
            attention_preview_count = stats_service.grade_attention_list(data).get(
                "count", 0
            )
        scope = parent_scope_ids()
        if scope is None:
            homework_count = len(data.homeworks)
            defect_count = len(data.defects)
        else:
            # Parents only see counts for their linked students, never global.
            homework_count = sum(1 for h in data.homeworks if h.stu_id in scope)
            defect_count = sum(1 for d in data.defects if d.stu_id in scope)
        return render_template(
            "home.html",
            greeting=greeting_name(user),
            role_lead=role_leads.get(user.role, ""),
            student_count=len(students),
            homework_count=homework_count,
            defect_count=defect_count,
            show_attention=show_attention,
            attention_preview_count=attention_preview_count,
        )

    @app.route("/students", methods=["GET", "POST"])
    def students():
        denied = require_perm("students.read")
        if denied:
            return denied
        data = get_data()
        form_values: Dict[str, str] = {}
        edit_values: Dict[str, str] = {}
        svc = get_auth()

        if request.method == "POST":
            action = (request.form.get("action") or "").strip()
            if action == "add":
                if not svc.user_has_perm(current_user(), "students.write"):
                    flash_t("flash.student_add_forbidden", "error")
                    return redirect(url_for("students"))
                stu_id = (request.form.get("stu_id") or "").strip()
                name = (request.form.get("name") or "").strip()
                comment = (request.form.get("comment") or "").strip()
                grade = (request.form.get("grade") or "").strip()
                birth_date = (request.form.get("birth_date") or "").strip()
                gender = (request.form.get("gender") or "").strip()
                form_values = {
                    "stu_id": stu_id,
                    "name": name,
                    "comment": comment,
                    "grade": grade,
                    "birth_date": birth_date,
                    "gender": gender,
                }
                ok, msg, _ = classic_app_service.add_student(
                    app.config["DB_BACKEND"], data,
                    stu_id,
                    name,
                    comment,
                    created_by=current_user().id,
                    grade=grade,
                    birth_date=birth_date,
                    gender=gender,
                )
                if ok:
                    autosave()
                    flash_msg(msg, "ok")
                    return redirect(url_for("students"))
                flash_msg(msg, "error")
            elif action == "edit":
                user = current_user()
                if not (
                    user is not None
                    and (
                        user.role == "admin"
                        or svc.user_has_perm(user, "students.edit")
                    )
                ):
                    flash_t("flash.student_edit_forbidden", "error")
                    return redirect(url_for("students"))
                stu_id = (request.form.get("stu_id") or "").strip()
                name = (request.form.get("name") or "").strip()
                comment = (request.form.get("comment") or "").strip()
                grade = (request.form.get("grade") or "").strip()
                birth_date = (request.form.get("birth_date") or "").strip()
                gender = (request.form.get("gender") or "").strip()
                edit_values = {
                    "stu_id": stu_id,
                    "name": name,
                    "comment": comment,
                    "grade": grade,
                    "birth_date": birth_date,
                    "gender": gender,
                }
                target = student_service.find_student_by_id(data, stu_id)
                if target is None or not student_service.can_mutate_student(
                    user.role, user.id, target
                ):
                    flash_t("flash.student_owner_edit", "error")
                    return redirect(url_for("students"))
                ok, msg, _ = classic_app_service.update_student(
                    app.config["DB_BACKEND"], data,
                    stu_id,
                    name,
                    comment,
                    grade=grade,
                    birth_date=birth_date,
                    gender=gender,
                )
                if ok:
                    autosave()
                    flash_msg(msg, "ok")
                    return redirect(url_for("students"))
                flash_msg(msg, "error")
            elif action == "delete":
                user = current_user()
                if not (
                    user is not None
                    and (
                        user.role == "admin"
                        or svc.user_has_perm(user, "students.edit")
                    )
                ):
                    flash_t("flash.student_delete_forbidden", "error")
                    return redirect(url_for("students"))
                stu_id = (request.form.get("stu_id") or "").strip()
                target = student_service.find_student_by_id(data, stu_id)
                if target is None or not student_service.can_mutate_student(
                    user.role, user.id, target
                ):
                    flash_t("flash.student_owner_delete", "error")
                    return redirect(url_for("students"))
                try:
                    result = DeleteStudentCommandService(app.config["DB_BACKEND"]).execute(
                        stu_id, actor_id=user.id,
                    )
                    ok, msg = True, "已删除学生及其关联记录"
                except ApplicationError as exc:
                    ok, msg = False, str(exc)
                except Exception:  # noqa: BLE001
                    ok, msg = False, "删除学生失败，请稍后重试"
                if ok:
                    # The command owns all linked-row mutations and commits
                    # once.  Refresh the compatibility projection for this
                    # request; no secondary Auth/legacy worker transaction.
                    data = get_data()
                    flash_msg(msg, "ok")
                    return redirect(url_for("students"))
                flash_msg(msg, "error")

        keyword = (request.values.get("q") or "").strip()
        if keyword:
            students_list = student_service.search_students_by_name(data, keyword)
        else:
            students_list = student_service.list_students(data)
        students_list = filter_students_for_user(students_list)

        user = current_user()
        can_write = svc.user_has_perm(user, "students.write")
        can_edit = user is not None and (
            user.role == "admin" or svc.user_has_perm(user, "students.edit")
        )
        editable_ids = set()
        if can_edit and user is not None:
            editable_ids = {
                s.id
                for s in students_list
                if student_service.can_mutate_student(user.role, user.id, s)
            }

        edit_stu_id = (request.values.get("edit") or edit_values.get("stu_id") or "").strip()
        if edit_stu_id and not edit_values:
            target = student_service.find_student_by_id(data, edit_stu_id)
            if (
                not can_edit
                or target is None
                or not student_service.can_mutate_student(user.role, user.id, target)
            ):
                flash_t("flash.student_owner_edit", "error")
                return redirect(url_for("students", q=keyword or None))
            edit_values = {
                "stu_id": target.id,
                "name": target.name,
                "comment": target.comment or "",
                "grade": getattr(target, "grade", "") or "",
                "birth_date": getattr(target, "birth_date", "") or "",
                "gender": getattr(target, "gender", "") or "",
            }

        return render_template(
            "students.html",
            students=students_list,
            keyword=keyword,
            form_values=form_values,
            edit_values=edit_values,
            can_write=can_write,
            can_edit=can_edit,
            editable_ids=editable_ids,
            grade_options=student_service.VALID_GRADES,
            gender_options=student_service.VALID_GENDERS,
            age_from_birth_date=student_service.age_from_birth_date,
        )

    @app.route("/homework", methods=["GET", "POST"])
    def homework():
        denied = require_perm("homework.write")
        if denied:
            return denied
        data = get_data()
        form_values: Dict[str, str] = {
            "stu_id": "",
            "date": today_str(),
            "content": "",
            "module_name": "",
            "accuracy": "",
            "performance": "",
        }
        from_photo_grade = False

        if request.method == "POST":
            stu_id = (request.form.get("stu_id") or "").strip()
            date_raw = (request.form.get("date") or "").strip() or today_str()
            content = (request.form.get("content") or "").strip()
            module_name = (request.form.get("module_name") or "").strip()
            acc_raw = (request.form.get("accuracy") or "").strip()
            performance = (request.form.get("performance") or "").strip()
            form_values = {
                "stu_id": stu_id,
                "date": date_raw,
                "content": content,
                "module_name": module_name,
                "accuracy": acc_raw,
                "performance": performance,
            }
            ok, msg, _ = classic_app_service.add_homework(
                app.config["DB_BACKEND"], data,
                stu_id,
                date_raw,
                content,
                acc_raw,
                performance,
                module_name=module_name,
            )
            if ok:
                session.pop("photo_grade_draft", None)
                autosave()
                flash_msg(msg, "ok")
                return redirect(url_for("homework"))
            flash_msg(msg, "error")
        else:
            draft = session.pop("photo_grade_draft", None)
            if isinstance(draft, dict):
                from_photo_grade = True
                for key in ("accuracy", "content", "performance", "date"):
                    val = draft.get(key)
                    if val is not None and str(val).strip() != "":
                        form_values[key] = str(val).strip()
                if not form_values.get("date"):
                    form_values["date"] = today_str()

        all_kps = knowledge_point_service.list_knowledge_points(data)
        kp_paths = {
            kp.id: knowledge_point_service.display_path(data, kp) for kp in all_kps
        }
        recent = sorted(
            list(data.homeworks),
            key=lambda h: (h.date, h.id),
            reverse=True,
        )[:20]
        return render_template(
            "homework.html",
            students=filter_students_for_user(student_service.list_students(data)),
            form_values=form_values,
            knowledge_points=all_kps,
            kp_paths=kp_paths,
            recent_homeworks=recent,
            from_photo_grade=from_photo_grade,
        )

    @app.route("/homework/<record_id>/edit", methods=["GET", "POST"])
    def homework_edit(record_id: str):
        denied = require_perm("homework.write")
        if denied:
            return denied
        data = get_data()
        record = homework_service.find_homework_by_id(data, record_id)
        if record is None:
            flash_t("flash.homework_missing", "error")
            return redirect(url_for("homework"))

        form_values: Dict[str, str] = {
            "stu_id": record.stu_id,
            "date": record.date,
            "content": record.content or "",
            "module_name": record.module_name or "",
            "accuracy": "{0:g}".format(record.accuracy),
            "performance": record.performance or "",
        }

        if request.method == "POST":
            date_raw = (request.form.get("date") or "").strip() or today_str()
            content = (request.form.get("content") or "").strip()
            module_name = (request.form.get("module_name") or "").strip()
            acc_raw = (request.form.get("accuracy") or "").strip()
            performance = (request.form.get("performance") or "").strip()
            form_values = {
                "stu_id": record.stu_id,
                "date": date_raw,
                "content": content,
                "module_name": module_name,
                "accuracy": acc_raw,
                "performance": performance,
            }
            ok, msg, _ = classic_app_service.update_homework(
                app.config["DB_BACKEND"], data,
                record_id,
                date_raw,
                content,
                acc_raw,
                performance,
                module_name=module_name,
            )
            if ok:
                autosave()
                flash_msg(msg, "ok")
                return redirect(url_for("homework"))
            flash_msg(msg, "error")

        all_kps = knowledge_point_service.list_knowledge_points(data)
        kp_paths = {
            kp.id: knowledge_point_service.display_path(data, kp) for kp in all_kps
        }
        student = student_service.find_student_by_id(data, record.stu_id)
        return render_template(
            "homework_edit.html",
            record=record,
            student=student,
            form_values=form_values,
            knowledge_points=all_kps,
            kp_paths=kp_paths,
        )

    @app.route("/homework/<record_id>/delete", methods=["POST"])
    def homework_delete(record_id: str):
        denied = require_perm("homework.write")
        if denied:
            return denied
        data = get_data()
        ok, msg = classic_app_service.delete_homework(
            app.config["DB_BACKEND"], data, record_id
        )
        if ok:
            autosave()
        flash_msg(msg, "ok" if ok else "error")
        nxt = (request.form.get("next") or "").strip()
        if nxt.startswith("/") and not nxt.startswith("//"):
            return redirect(nxt)
        return redirect(url_for("homework"))

    @app.route("/photo-grade", methods=["GET", "POST"])
    def photo_grade():
        denied = require_perm("homework.write")
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            flash_t("flash.no_db", "error")
            return redirect(url_for("index"))

        cfg = settings_service.get_photo_grade_config(backend_obj)
        config_ready = settings_service.photo_grade_config_ready(cfg)
        from application.services.capability_service import CAPABILITY_MEDIA, CapabilityPreferenceQueryService, capability_state

        capability_snapshot = capability_state()
        capability_preference = CapabilityPreferenceQueryService(backend_obj).get(current_user().id, CAPABILITY_MEDIA)
        results: List[Dict[str, Any]] = []
        can_manage = get_auth().user_has_perm(current_user(), "users.manage")
        selected_mode = "accuracy"
        selected_school_grade = ""
        aggregate = None

        if request.method == "POST":
            _, selected_mode, _ = photo_grade_service.normalize_mode(
                request.form.get("mode")
            )
            # Invalid grade → silent empty (same as student form normalize).
            ok_g, selected_school_grade, _ = student_service.normalize_grade(
                request.form.get("school_grade")
            )
            if not ok_g:
                selected_school_grade = ""

            uploads = [
                u
                for u in request.files.getlist("image")
                if u is not None and (u.filename or "").strip()
            ]
            if not uploads:
                flash_t("flash.photo_need_image", "error")
            elif len(uploads) > photo_grade_service.MAX_IMAGES:
                flash(
                    "一次最多上传 {0} 张图片".format(photo_grade_service.MAX_IMAGES),
                    "error",
                )
            else:
                t0 = time.monotonic()
                wall = photo_grade_service.PHOTO_GRADE_WALL_SECONDS
                http_timeout = photo_grade_service.PHOTO_GRADE_HTTP_TIMEOUT
                for upload in uploads:
                    if time.monotonic() - t0 >= wall:
                        results.append(
                            {
                                "filename": upload.filename or "未命名",
                                "ok": False,
                                "error": photo_grade_service.PHOTO_GRADE_TIMEOUT_MSG,
                                "result": None,
                            }
                        )
                        continue
                    raw = upload.read(photo_grade_service.MAX_IMAGE_BYTES + 1)
                    ok, msg, graded = photo_grade_service.grade_image(
                        backend_obj,
                        raw,
                        content_type=upload.mimetype or "",
                        filename=upload.filename or "",
                        mode=selected_mode,
                        school_grade=selected_school_grade,
                        timeout=http_timeout,
                    )
                    results.append(
                        {
                            "filename": upload.filename or "未命名",
                            "ok": bool(ok and graded is not None),
                            "error": "" if (ok and graded is not None) else msg,
                            "result": graded,
                        }
                    )
                ok_results = [
                    item["result"]
                    for item in results
                    if item["ok"] and item["result"] is not None
                ]
                aggregate = photo_grade_service.aggregate_results(ok_results)
                ok_count = len(ok_results)
                # Single success: hide redundant 分张/汇总 toggle.
                if ok_count < 2:
                    aggregate = None
                if ok_count == len(results):
                    flash_t("flash.photo_ok", "ok")
                elif ok_count > 0:
                    flash_t("flash.photo_partial", "ok")
                else:
                    # Prefer the single error when only one file failed.
                    if len(results) == 1:
                        flash(results[0]["error"] or "识别失败", "error")
                    else:
                        flash_t("flash.photo_fail", "error")

        return render_template(
            "photo_grade.html",
            config_ready=config_ready,
            results=results,
            aggregate=aggregate,
            can_manage_settings=can_manage,
            selected_mode=selected_mode,
            selected_school_grade=selected_school_grade,
            mode_options=photo_grade_service.VALID_MODES,
            mode_labels=photo_grade_service.MODE_LABELS,
            grade_options=student_service.VALID_GRADES,
            capability_state=capability_snapshot,
            capability_preference=capability_preference,
        )

    @app.route("/photo-grade/to-homework", methods=["POST"])
    def photo_grade_to_homework():
        denied = require_perm("homework.write")
        if denied:
            return denied
        try:
            correct = int(request.form.get("correct") or 0)
            wrong = int(request.form.get("wrong") or 0)
            total = int(request.form.get("total") or (correct + wrong))
            accuracy = float(request.form.get("accuracy") or 0)
        except (TypeError, ValueError):
            flash_t("flash.photo_invalid", "error")
            return redirect(url_for("photo_grade"))
        notes = (request.form.get("notes") or "").strip()
        analysis = (request.form.get("analysis") or "").strip()
        _, mode_n, _ = photo_grade_service.normalize_mode(request.form.get("mode"))
        ok, msg, graded = photo_grade_service.parse_grade_payload(
            {
                "correct": correct,
                "wrong": wrong,
                "total": total,
                "accuracy": accuracy,
                "notes": notes,
                "analysis": analysis,
            },
            mode=mode_n,
        )
        if not ok or graded is None:
            flash(msg or t("flash.photo_invalid"), "error")
            return redirect(url_for("photo_grade"))
        draft = photo_grade_service.draft_from_result(graded)
        draft["date"] = today_str()
        session["photo_grade_draft"] = draft
        flash_t("flash.photo_filled", "ok")
        return redirect(url_for("homework"))

    @app.route("/settings/photo-grade", methods=["GET", "POST"])
    def photo_grade_settings():
        denied = require_perm("users.manage")
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            flash_t("flash.no_db", "error")
            return redirect(url_for("index"))

        if request.method == "POST":
            ok, msg = settings_service.save_photo_grade_settings(
                backend_obj,
                request.form.get("api_base_url") or "",
                request.form.get("api_model") or "",
                request.form.get("api_key") or "",
            )
            flash_msg(msg, "ok" if ok else "error")
            if ok:
                return redirect(url_for("photo_grade_settings"))

        form_values = settings_service.get_photo_grade_settings_for_form(backend_obj)
        return render_template(
            "settings/photo_grade.html",
            form_values=form_values,
        )

    @app.route("/knowledge-points", methods=["GET", "POST"])
    def knowledge_points():
        data = get_data()
        kp_form: Dict[str, str] = {
            "name": "",
            "category": "",
            "note": "",
            "parent_id": "",
            "id": "",
        }
        kp_keyword = (request.values.get("kp_q") or "").strip()
        edit_kp_id = (request.values.get("edit_kp") or "").strip()

        if request.method == "POST":
            action = (request.form.get("action") or "add_knowledge_point").strip()
            name = (request.form.get("kp_name") or "").strip()
            category = (request.form.get("kp_category") or "").strip()
            note = (request.form.get("kp_note") or "").strip()
            parent_id = (request.form.get("kp_parent_id") or "").strip()

            if action == "add_knowledge_point":
                kp_form = {
                    "name": name,
                    "category": category,
                    "note": note,
                    "parent_id": parent_id,
                    "id": "",
                }
                ok, msg, _ = classic_app_service.add_knowledge_point(
                    app.config["DB_BACKEND"], data,
                    name,
                    category=category,
                    note=note,
                    parent_id=parent_id,
                )
                if ok:
                    autosave()
                    flash_msg(msg, "ok")
                    return redirect(
                        url_for("knowledge_points", kp_q=kp_keyword or None)
                    )
                flash_msg(msg, "error")
            elif action == "edit_knowledge_point":
                kp_id = (request.form.get("kp_id") or "").strip()
                kp_form = {
                    "id": kp_id,
                    "name": name,
                    "category": category,
                    "note": note,
                    "parent_id": parent_id,
                }
                edit_kp_id = kp_id
                ok, msg, _ = classic_app_service.update_knowledge_point(
                    app.config["DB_BACKEND"], data,
                    kp_id,
                    name,
                    category=category,
                    note=note,
                    parent_id=parent_id,
                )
                if ok:
                    autosave()
                    flash_msg(msg, "ok")
                    return redirect(
                        url_for("knowledge_points", kp_q=kp_keyword or None)
                    )
                flash_msg(msg, "error")
            elif action == "delete_knowledge_point":
                kp_id = (request.form.get("kp_id") or "").strip()
                ok, msg = classic_app_service.delete_knowledge_point(
                    app.config["DB_BACKEND"], data, kp_id
                )
                if ok:
                    autosave()
                    flash_msg(msg, "ok")
                    return redirect(
                        url_for("knowledge_points", kp_q=kp_keyword or None)
                    )
                flash_msg(msg, "error")
            else:
                flash_t("flash.forbidden", "error")

        if edit_kp_id and not kp_form.get("id"):
            kp_item = knowledge_point_service.find_by_id(data, edit_kp_id)
            if kp_item is not None:
                kp_form = {
                    "id": kp_item.id,
                    "name": kp_item.name,
                    "category": kp_item.category or "",
                    "note": kp_item.note or "",
                    "parent_id": kp_item.parent_id or "",
                }

        all_kps = knowledge_point_service.list_knowledge_points(data)
        filtered_kps = knowledge_point_service.search_knowledge_points(data, kp_keyword)
        kp_paths = {
            kp.id: knowledge_point_service.display_path(data, kp) for kp in all_kps
        }
        return render_template(
            "knowledge_points.html",
            knowledge_points=all_kps,
            filtered_knowledge_points=filtered_kps,
            kp_paths=kp_paths,
            kp_keyword=kp_keyword,
            kp_form=kp_form,
            editing_kp=bool(kp_form.get("id")),
        )

    @app.route("/defects", methods=["GET", "POST"])
    def defects():
        # Legacy deep-link: catalog edit lived under /defects?edit_kp=…
        if request.method == "GET":
            edit_kp = (request.args.get("edit_kp") or "").strip()
            if edit_kp:
                return redirect(
                    url_for("knowledge_points", **request.args.to_dict(flat=True)),
                    code=302,
                )

        data = get_data()
        form_values: Dict[str, str] = {
            "stu_id": "",
            "module_name": "",
            "reason": "",
            "freq": "",
            "suggestion": "",
            "progress": "Not started",
        }

        if request.method == "POST":
            action = (request.form.get("action") or "add_defect").strip()
            if action != "add_defect":
                return redirect(url_for("knowledge_points"))

            stu_id = (request.form.get("stu_id") or "").strip()
            module_name = (request.form.get("module_name") or "").strip()
            reason = (request.form.get("reason") or "").strip()
            freq_raw = (request.form.get("freq") or "").strip()
            suggestion = (request.form.get("suggestion") or "").strip()
            prog_raw = (request.form.get("progress") or "").strip()
            form_values = {
                "stu_id": stu_id,
                "module_name": module_name,
                "reason": reason,
                "freq": freq_raw,
                "suggestion": suggestion,
                "progress": prog_raw or "Not started",
            }
            ok_f, freq, err = parse_freq(freq_raw)
            if not ok_f or freq is None:
                flash(err, "error")
            else:
                progress = normalize_progress(prog_raw) if prog_raw else "Not started"
                if progress not in VALID_PROGRESS:
                    flash_t(
                        "flash.progress_invalid",
                        "error",
                        options=progress_options_i18n(),
                    )
                else:
                    ok, msg, _ = classic_app_service.add_defect(
                        app.config["DB_BACKEND"], data,
                        stu_id,
                        module_name,
                        reason,
                        freq,
                        suggestion,
                        progress,
                    )
                    if ok:
                        autosave()
                        flash_msg(msg, "ok")
                        return redirect(url_for("defects"))
                    flash_msg(msg, "error")

        all_kps = knowledge_point_service.list_knowledge_points(data)
        kp_paths = {
            kp.id: knowledge_point_service.display_path(data, kp) for kp in all_kps
        }
        recent = list(reversed(data.defects))[:20]
        return render_template(
            "defects.html",
            students=filter_students_for_user(student_service.list_students(data)),
            knowledge_points=all_kps,
            kp_paths=kp_paths,
            form_values=form_values,
            recent_defects=recent,
        )

    @app.route("/defects/<record_id>/edit", methods=["GET", "POST"])
    def defect_edit(record_id: str):
        denied = require_perm("defects.write")
        if denied:
            return denied
        data = get_data()
        record = defect_service.find_defect_by_id(data, record_id)
        if record is None:
            flash_t("flash.defect_missing", "error")
            return redirect(url_for("defects"))

        form_values: Dict[str, str] = {
            "stu_id": record.stu_id,
            "module_name": record.module_name or "",
            "reason": record.reason or "",
            "freq": str(record.freq),
            "suggestion": record.suggestion or "",
            "progress": record.progress or "Not started",
        }

        if request.method == "POST":
            module_name = (request.form.get("module_name") or "").strip()
            reason = (request.form.get("reason") or "").strip()
            freq_raw = (request.form.get("freq") or "").strip()
            suggestion = (request.form.get("suggestion") or "").strip()
            prog_raw = (request.form.get("progress") or "").strip()
            form_values = {
                "stu_id": record.stu_id,
                "module_name": module_name,
                "reason": reason,
                "freq": freq_raw,
                "suggestion": suggestion,
                "progress": prog_raw or "Not started",
            }
            ok_f, freq, err = parse_freq(freq_raw)
            if not ok_f or freq is None:
                flash(err, "error")
            else:
                progress = normalize_progress(prog_raw) if prog_raw else "Not started"
                if progress not in VALID_PROGRESS:
                    flash_t(
                        "flash.progress_invalid",
                        "error",
                        options=progress_options_i18n(),
                    )
                else:
                    ok, msg, _ = classic_app_service.update_defect(
                        app.config["DB_BACKEND"], data,
                        record_id,
                        module_name,
                        reason,
                        freq,
                        suggestion,
                        progress,
                    )
                    if ok:
                        autosave()
                        flash_msg(msg, "ok")
                        return redirect(url_for("defects"))
                    flash_msg(msg, "error")

        all_kps = knowledge_point_service.list_knowledge_points(data)
        kp_paths = {
            kp.id: knowledge_point_service.display_path(data, kp) for kp in all_kps
        }
        student = student_service.find_student_by_id(data, record.stu_id)
        return render_template(
            "defect_edit.html",
            record=record,
            student=student,
            form_values=form_values,
            knowledge_points=all_kps,
            kp_paths=kp_paths,
        )

    @app.route("/defects/<record_id>/delete", methods=["POST"])
    def defect_delete(record_id: str):
        denied = require_perm("defects.write")
        if denied:
            return denied
        data = get_data()
        ok, msg = classic_app_service.delete_defect(
            app.config["DB_BACKEND"], data, record_id
        )
        if ok:
            autosave()
        flash_msg(msg, "ok" if ok else "error")
        nxt = (request.form.get("next") or "").strip()
        if nxt.startswith("/") and not nxt.startswith("//"):
            return redirect(nxt)
        return redirect(url_for("defects"))

    @app.route("/history", methods=["GET", "POST"])
    def history():
        denied = require_perm("history.read")
        if denied:
            return denied
        data = get_data()
        name = (request.values.get("name") or "").strip()
        knowledge = (request.values.get("knowledge") or "").strip() or None
        results: List[Dict[str, Any]] = []
        searched = False

        if request.method == "POST" or name:
            searched = True
            ok_dates, date_from, date_to, err = parse_optional_date_filters()
            if not ok_dates:
                flash(err, "error")
            else:
                ok_stu, msg_stu, students_found = resolve_scoped_students(name)
                if not ok_stu:
                    flash(msg_stu, "error")
                else:
                    for student in students_found:
                        results.append(
                            stats_service.build_student_history(
                                data,
                                student,
                                date_from=date_from,
                                date_to=date_to,
                                knowledge_point=knowledge,
                            )
                        )

        return render_template(
            "history.html",
            name=name,
            date_from=(request.values.get("date_from") or "").strip(),
            date_to=(request.values.get("date_to") or "").strip(),
            knowledge=(request.values.get("knowledge") or "").strip(),
            results=results,
            searched=searched,
            can_homework_write=get_auth().user_has_perm(current_user(), "homework.write"),
            can_defect_write=get_auth().user_has_perm(current_user(), "defects.write"),
        )

    @app.route("/summary", methods=["GET", "POST"])
    def summary():
        denied = require_perm("summary.read")
        if denied:
            return denied
        data = get_data()
        name = (request.values.get("name") or "").strip()
        knowledge = (request.values.get("knowledge") or "").strip() or None
        n_raw = (request.values.get("n") or "").strip()
        try:
            n = int(n_raw) if n_raw else 3
        except ValueError:
            n = 3
        if n < 1:
            n = 3
        analysis_version = (request.values.get("analysis_version") or "classic").strip().lower()
        if analysis_version not in ("classic", "evidence"):
            analysis_version = "classic"
        if analysis_version == "evidence" and not evidence_view_enabled():
            analysis_version = "classic"
        summaries: List[Dict[str, Any]] = []
        evidence_reports: List[Dict[str, Any]] = []
        searched = False
        user = current_user()
        is_parent = bool(user and user.role == "parent")

        if request.method == "POST" or name:
            searched = True
            ok_dates, date_from, date_to, err = parse_optional_date_filters()
            if not ok_dates:
                flash(err, "error")
            else:
                ok_stu, msg_stu, students_found = resolve_scoped_students(name)
                if not ok_stu:
                    flash(msg_stu, "error")
                else:
                    summaries = [
                        classic_app_service.learning_summary(
                            data,
                            student,
                            date_from=date_from,
                            date_to=date_to,
                            knowledge_point=knowledge,
                            n=n,
                        )
                        for student in students_found
                    ]
                    if analysis_version == "evidence":
                        store = app.config["ASSESSMENT_STORE"]
                        evidence_query = EvidenceQueryService(store)
                        kp_names = {kp.id: kp.name for kp in data.knowledge_points}
                        for student in students_found:
                            try:
                                if is_parent:
                                    report = evidence_query.parent_report(student.id)
                                else:
                                    report = evidence_query.teacher_report(student.id)
                            except ReadModelUnavailableError:
                                # Keep the classic report visible, but never
                                # substitute a stale evidence cache.
                                report = {
                                    "student_id": student.id,
                                    "snapshots": [],
                                    "mastering": [], "needs_support": [], "insufficient": [],
                                    "readiness_message": "证据读取暂时延迟；已保存的学习记录不会丢失。",
                                }
                            report["student"] = student
                            report["classic"] = next(
                                (s for s in summaries if s["student"].id == student.id),
                                None,
                            )
                            for bucket in (
                                report.get("snapshots")
                                or report.get("mastering")
                                or []
                            ):
                                if isinstance(bucket, dict) and "knowledge_point_id" in bucket:
                                    bucket["knowledge_point_name"] = kp_names.get(
                                        bucket["knowledge_point_id"],
                                        bucket["knowledge_point_id"],
                                    )
                            for key in ("mastering", "needs_support", "insufficient"):
                                for row in report.get(key) or []:
                                    row["knowledge_point_name"] = kp_names.get(
                                        row["knowledge_point_id"],
                                        row["knowledge_point_id"],
                                    )
                            for snap in report.get("snapshots") or []:
                                snap["knowledge_point_name"] = kp_names.get(
                                    snap["knowledge_point_id"],
                                    snap["knowledge_point_id"],
                                )
                            evidence_reports.append(report)

        response = app.make_response(
            render_template(
            "summary.html",
            name=name,
            date_from=(request.values.get("date_from") or "").strip(),
            date_to=(request.values.get("date_to") or "").strip(),
            knowledge=(request.values.get("knowledge") or "").strip(),
            n=n,
            summaries=summaries,
            evidence_reports=evidence_reports,
            analysis_version=analysis_version,
            is_parent=is_parent,
            searched=searched,
            can_export=get_auth().user_has_perm(current_user(), "summary.export"),
            summaries_chart=[_summary_chart_payload(s) for s in summaries],
            age_from_birth_date=student_service.age_from_birth_date,
            )
        )
        if is_parent:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/summary/export")
    def summary_export():
        denied = require_perm("summary.export")
        if denied:
            return denied
        data = get_data()
        name = (request.values.get("name") or "").strip()
        knowledge = (request.values.get("knowledge") or "").strip() or None
        fmt = (request.values.get("fmt") or "txt").strip().lower()
        if fmt not in ("txt", "csv"):
            flash_t("flash.export_fmt", "error")
            return redirect(url_for("summary", name=name))
        if not name:
            flash_t("flash.name_required", "error")
            return redirect(url_for("summary"))

        ok_dates, date_from, date_to, err = parse_optional_date_filters()
        if not ok_dates:
            flash(err, "error")
            return redirect(url_for("summary", name=name))

        ok_stu, msg_stu, students_found = resolve_scoped_students(name)
        if not ok_stu:
            # Preserve privileged-export wording when the name exists outside parent scope.
            if parent_scope_ids() is not None:
                unscoped = student_service.resolve_students_by_name_or_id(data, name)
                if unscoped:
                    flash_t("flash.export_forbidden", "error")
                    return redirect(url_for("summary", name=name))
            flash(msg_stu, "error")
            return redirect(url_for("summary", name=name))

        summaries = [
            stats_service.learning_summary(
                data,
                student,
                date_from=date_from,
                date_to=date_to,
                knowledge_point=knowledge,
            )
            for student in students_found
        ]

        if fmt == "csv":
            content = export_service.render_summary_csv(summaries)
            mimetype = "text/csv; charset=utf-8"
            filename = "summary_{0}.csv".format(name)
        else:
            content = export_service.render_summary_txt(summaries)
            mimetype = "text/plain; charset=utf-8"
            filename = "summary_{0}.txt".format(name)

        return Response(
            content,
            mimetype=mimetype,
            headers={
                "Content-Disposition": "attachment; filename=\"{0}\"; filename*=UTF-8''{1}".format(
                    filename.encode("ascii", "ignore").decode("ascii")
                    or "summary.{0}".format(fmt),
                    quote(filename),
                )
            },
        )

    @app.route("/students/import", methods=["GET", "POST"])
    def students_import():
        denied = require_perm("students.import")
        if denied:
            return denied
        data = get_data()
        import_text = ""
        if request.method == "POST":
            import_text = request.form.get("import_text") or ""
            upload = request.files.get("import_file")
            if upload and upload.filename:
                try:
                    raw = upload.read()
                    import_text = raw.decode("utf-8-sig")
                except (OSError, UnicodeDecodeError) as exc:
                    flash_t("flash.upload_read_fail", "error", error=str(exc))
                    return render_template(
                        "students_import.html", import_text=import_text
                    )

            ok_count, fail_count, messages, _ = classic_app_service.batch_import_students(
                app.config["DB_BACKEND"], data, import_text, created_by=current_user().id
            )
            for item in messages[:20]:
                flash_msg(
                    item.message,
                    "ok" if item.kind in ("ok", "skip") else "error",
                )
            if len(messages) > 20:
                flash_t("flash.import_more", "error", count=len(messages) - 20)
            if ok_count:
                autosave()
                flash_t("flash.import_ok", "ok", ok=ok_count, fail=fail_count)
                return redirect(url_for("students"))
            flash_t("flash.import_none", "error", count=fail_count)

        return render_template("students_import.html", import_text=import_text)

    @app.route("/attention", methods=["GET"])
    def attention():
        denied = require_perm("summary.read")
        if denied:
            return denied
        user = current_user()
        if user is None or user.role not in ("admin", "teacher"):
            flash_t("flash.attention_forbidden", "error")
            return redirect(url_for("index"))
        data = get_data()
        grade = (request.values.get("grade") or "").strip()
        payload = stats_service.grade_attention_list(data, grade=grade)
        return render_template(
            "attention.html",
            grade=grade,
            grade_options=student_service.VALID_GRADES,
            attention=payload,
        )

    @app.route("/trend", methods=["GET", "POST"])
    def trend():
        """Deprecated: redirect to unified learning summary (preserves query args)."""
        denied = require_perm("summary.read")
        if denied:
            return denied
        args: Dict[str, str] = {}
        for key in ("name", "knowledge", "date_from", "date_to", "n"):
            val = (request.values.get(key) or "").strip()
            if val:
                args[key] = val
        return redirect(url_for("summary", **args), code=302)

    @app.route("/users", methods=["GET", "POST"])
    def users():
        denied = require_perm("users.manage")
        if denied:
            return denied
        svc = get_auth()
        actor = current_user()
        assert actor is not None
        data = get_data()

        if request.method == "POST" and request.form.get("action") == "create":
            username = request.form.get("username") or ""
            password = request.form.get("password") or ""
            confirm = request.form.get("confirm_password") or ""
            role = request.form.get("role") or "teacher"
            perms = request.form.getlist("permissions")
            links = request.form.getlist("linked_students")
            if not perms:
                perms = defaults_for_role(role)
            ok, user, msg = svc.create_user(
                username,
                password,
                role,
                permissions=perms,
                linked_student_ids=links,
                confirm_password=confirm,
            )
            flash_msg(msg, "ok" if ok else "error")
            if ok:
                return redirect(url_for("users"))

        return render_template(
            "users.html",
            users=svc.backend.list_users(),
            students=student_service.list_students(data),
            roles=VALID_ROLES,
            role_labels={
                "admin": t("role.admin"),
                "teacher": t("role.teacher"),
                "parent": t("role.parent"),
            },
            permission_groups=[
                (t(PERM_GROUP_I18N_KEYS.get(name, name)), codes)
                for name, codes in PERMISSION_GROUPS
            ],
            permission_labels={
                code: t(PERM_I18N_KEYS.get(code, code))
                for code in ALL_PERMISSIONS
            },
            all_permissions=ALL_PERMISSIONS,
            defaults_for_role=defaults_for_role,
            form_role="teacher",
            form_perms=defaults_for_role("teacher"),
            teacher_access_code=current_code(),
            teacher_key_seconds=seconds_remaining(),
        )

    @app.route("/api/teacher-key")
    def teacher_key_api():
        """JSON for admin UI countdown refresh."""
        user = current_user()
        svc = app.config["AUTH_SERVICE"]
        if svc is None or user is None or not svc.user_has_perm(user, "users.manage"):
            return jsonify({"error": "forbidden"}), 403
        return jsonify(
            {
                "code": current_code(),
                "seconds_remaining": seconds_remaining(),
                "step_seconds": 60,
            }
        )

    @app.route("/users/<user_id>", methods=["GET", "POST"])
    def user_edit(user_id: str):
        denied = require_perm("users.manage")
        if denied:
            return denied
        svc = get_auth()
        actor = current_user()
        assert actor is not None
        target = svc.backend.get_user_by_id(user_id)
        if target is None:
            flash_t("flash.user_missing", "error")
            return redirect(url_for("users"))
        data = get_data()

        if request.method == "POST":
            action = (request.form.get("action") or "save").strip()
            if action == "delete":
                ok, msg = svc.delete_user_account(actor, user_id)
                flash_msg(msg, "ok" if ok else "error")
                if ok:
                    return redirect(url_for("users"))
                target = svc.backend.get_user_by_id(user_id) or target
            else:
                role = request.form.get("role") or target.role
                perms = request.form.getlist("permissions")
                links = request.form.getlist("linked_students")
                is_active_raw = request.form.get("is_active")
                is_active = True if is_active_raw == "1" else False
                new_password = request.form.get("new_password") or ""
                confirm = request.form.get("confirm_password") or ""
                ok, msg, _ = svc.update_user_permissions(
                    actor,
                    user_id,
                    permissions=perms,
                    role=role,
                    linked_student_ids=links,
                    is_active=is_active,
                    new_password=new_password or None,
                    confirm_password=confirm if new_password else None,
                )
                flash_msg(msg, "ok" if ok else "error")
                if ok:
                    return redirect(url_for("users"))
                target = svc.backend.get_user_by_id(user_id) or target

        lock_manage = target.id == actor.id
        return render_template(
            "user_edit.html",
            target=target,
            students=student_service.list_students(data),
            roles=VALID_ROLES,
            role_labels={
                "admin": t("role.admin"),
                "teacher": t("role.teacher"),
                "parent": t("role.parent"),
            },
            permission_groups=[
                (t(PERM_GROUP_I18N_KEYS.get(name, name)), codes)
                for name, codes in PERMISSION_GROUPS
            ],
            permission_labels={
                code: t(PERM_I18N_KEYS.get(code, code))
                for code in ALL_PERMISSIONS
            },
            lock_manage=lock_manage,
            is_self=target.id == actor.id,
        )

    @app.route("/admin/jobs", methods=["GET", "POST"])
    def admin_jobs():
        """Queue/worker health; retry commands use the dedicated jobs.manage permission."""
        denied = require_perm("jobs.manage")
        if denied:
            return denied
        store = app.config.get("ASSESSMENT_STORE")
        wants_json = request.is_json or request.accept_mimetypes.best == "application/json"
        if store is None or not hasattr(store, "uow_factory"):
            if wants_json:
                return jsonify({"error": "assessment storage is not ready"}), 503
            flash_t("flash.no_db", "error")
            return redirect(url_for("index"))
        service = JobAdminService(store)
        actor = current_user()
        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            single_event_id = body.get("single_event_id") or request.form.get("single_event_id")
            # A row's single Retry button submits its checkbox as well.  The
            # explicit single id wins so one click cannot accidentally retry
            # every selected row.  JSON must carry a real list, never a string
            # (which would otherwise be iterated character-by-character).
            if single_event_id:
                event_ids = [single_event_id]
            else:
                json_ids = body.get("event_ids")
                if json_ids is not None and not isinstance(json_ids, list):
                    if wants_json:
                        return jsonify({"error": "event_ids must be a list"}), 400
                    flash_t("flash.sync_unknown", "error")
                    return redirect(url_for("admin_jobs"))
                json_ids = json_ids or []
                event_ids = list(json_ids or request.form.getlist("event_id") or [])
                event_id = body.get("event_id") or request.form.get("event_id")
                if event_id and event_id not in event_ids:
                    event_ids.append(event_id)
            if not event_ids:
                if wants_json:
                    return jsonify({"error": "at least one event id is required"}), 400
                flash_t("flash.sync_unknown", "error")
                return redirect(url_for("admin_jobs"))
            try:
                count = service.retry_many(
                    [str(value) for value in event_ids if value],
                    actor_id=actor.id if actor else "",
                    request_id=request.headers.get("X-Request-ID"),
                )
            except Exception:
                # Deliberately avoid exposing DB/stack details to operators.
                if wants_json:
                    return jsonify({"error": "retry request could not be completed"}), 400
                flash_t("flash.sync_unknown", "error")
                return redirect(url_for("admin_jobs"))
            if wants_json:
                return jsonify({"retried": count})
            flash("Queued {0} event(s) for retry".format(count), "ok")
            return redirect(url_for("admin_jobs"))
        payload = service.dashboard()
        if wants_json:
            return jsonify(payload)
        return render_template("admin_jobs.html", dashboard=payload)

    @app.route("/sync", methods=["GET", "POST"])
    def data_sync():
        denied = require_perm("data.sync")
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            flash_t("flash.no_db", "error")
            return redirect(url_for("index"))

        if request.method == "POST":
            action = (request.form.get("action") or "").strip()
            if action != "upload":
                flash_t("flash.sync_unknown", "error")
                return redirect(url_for("data_sync"))

            upload = request.files.get("backup")
            if upload is None or not (upload.filename or "").strip():
                flash_t("flash.sync_need_file", "error")
                return redirect(url_for("data_sync"))

            filename = (upload.filename or "").strip()
            if not filename.lower().endswith(".json"):
                flash_t("flash.sync_json_only", "error")
                return redirect(url_for("data_sync"))

            raw = upload.read(MAX_BACKUP_UPLOAD_BYTES + 1)
            if len(raw) > MAX_BACKUP_UPLOAD_BYTES:
                flash(
                    "备份文件过大（上限 {0} MB）".format(
                        MAX_BACKUP_UPLOAD_BYTES // (1024 * 1024)
                    ),
                    "error",
                )
                return redirect(url_for("data_sync"))
            if not raw:
                flash_t("flash.sync_empty", "error")
                return redirect(url_for("data_sync"))

            ok, msg, data = import_app_data_from_fileobj(backend_obj, BytesIO(raw))
            if ok:
                app.config["APP_DATA"] = data
                try:
                    wrong_notebook_service.reconcile_orphans(backend_obj)
                except Exception:  # noqa: BLE001
                    _logger.warning("wrong_notebook.orphan_reconcile_after_import_failed")
            flash_msg(msg, "ok" if ok else "error")
            return redirect(url_for("data_sync"))

        data = get_data()
        return render_template(
            "sync.html",
            student_count=len(data.students),
            homework_count=len(data.homeworks),
            defect_count=len(data.defects),
            kp_count=len(data.knowledge_points),
        )

    @app.route("/sync/download", methods=["GET"])
    def data_sync_download():
        denied = require_perm("data.sync")
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            flash_t("flash.no_db", "error")
            return redirect(url_for("index"))

        ok, msg, raw = export_app_data_to_bytes(backend_obj)
        if not ok:
            flash_msg(msg, "error")
            return redirect(url_for("data_sync"))

        download_name = "homework_backup_{0}.json".format(
            date.today().strftime("%Y%m%d")
        )
        return send_file(
            BytesIO(raw),
            mimetype="application/json",
            as_attachment=True,
            download_name=download_name,
        )

    def _wn_json_error(exc: WrongNotebookError) -> Response:
        return jsonify({"error": exc.code, "message": exc.message}), exc.status

    def _wn_require_enabled() -> Optional[Response]:
        if not wrong_notebook_service.is_enabled():
            abort(404)
        return None

    def _wn_student_name(data: AppData, stu_id: str) -> str:
        stu = student_service.find_student_by_id(data, stu_id)
        return stu.name if stu is not None else stu_id

    @app.route("/wrong-notebook")
    def wrong_notebook():
        denied = _wn_require_enabled()
        if denied:
            return denied
        denied = require_perm("wrong_notebook.read")
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            flash_t("flash.no_db", "error")
            return redirect(url_for("index"))

        data = get_data()
        scope = parent_scope_ids()
        student_id = (request.args.get("student_id") or "").strip()
        status = (request.args.get("status") or "").strip()
        page = wrong_notebook_service.parse_page(request.args.get("page"))
        try:
            entries, active_ids, total = wrong_notebook_service.list_entries(
                backend_obj,
                scope_ids=scope,
                student_id=student_id,
                ai_status=status,
                page=page,
            )
        except WrongNotebookError as exc:
            flash(exc.message, "error")
            return redirect(url_for("wrong_notebook"))

        worker_online = wrong_notebook_service.worker_heartbeat_fresh(backend_obj)
        cards = [
            wrong_notebook_service.entry_view_model(
                e,
                student_name=_wn_student_name(data, e.stu_id),
                worker_online=worker_online,
            )
            for e in entries
        ]
        students = filter_students_for_user(student_service.list_students(data))
        can_write = False
        user = current_user()
        svc = app.config["AUTH_SERVICE"]
        if user is not None and svc is not None:
            can_write = svc.user_has_perm(user, "wrong_notebook.write")
        from application.services.capability_service import (
            CAPABILITY_MEDIA, CAPABILITY_VISION, CapabilityPreferenceQueryService, capability_state,
        )
        from application.services.media_service import ManualMediaReviewCommandService
        capability_snapshot = capability_state()
        capability_preferences = CapabilityPreferenceQueryService(backend_obj).list(user.id) if user is not None else []
        selected_preferences = {row.get("capability"): row for row in capability_preferences}
        missing_capabilities = [label for key, label, ready in (
            (CAPABILITY_MEDIA, "R2/S3 private storage", bool(capability_snapshot.get("external_storage_ready"))),
            (CAPABILITY_VISION, "Vision processing", bool(capability_snapshot.get("vision_ready"))),
        ) if not ready and not selected_preferences.get(key)]
        media_choice = selected_preferences.get(CAPABILITY_MEDIA, {}).get("choice")
        legacy_external_ready = bool(
            media_choice in (None, "external")
            and capability_snapshot.get("external_storage_ready")
            and capability_snapshot.get("vision_ready")
            and not missing_capabilities
        )
        manual_drafts = ManualMediaReviewCommandService(backend_obj).list_drafts(
            student_id=student_id or None, owner_id=user.id if user is not None else None,
        ) if can_write else []
        page_size = wrong_notebook_service.DEFAULT_PAGE_SIZE
        total_pages = max(1, (int(total) + page_size - 1) // page_size)
        return render_template(
            "wrong_notebook.html",
            entries=cards,
            students=students,
            selected_student_id=student_id,
            selected_status=status,
            page=page,
            total_pages=total_pages,
            active_ids=active_ids,
            can_write=can_write,
            worker_online=worker_online,
            capability_state=capability_snapshot,
            capability_preference=selected_preferences.get(CAPABILITY_MEDIA),
            missing_capabilities=missing_capabilities,
            manual_drafts=manual_drafts,
            legacy_external_ready=legacy_external_ready,
        )

    @app.route("/wrong-notebook/<entry_id>")
    def wrong_notebook_detail(entry_id: str):
        denied = _wn_require_enabled()
        if denied:
            return denied
        denied = require_perm("wrong_notebook.read")
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            flash_t("flash.no_db", "error")
            return redirect(url_for("index"))
        data = get_data()
        try:
            entry = wrong_notebook_service.get_entry_for_user(
                backend_obj, entry_id, scope_ids=parent_scope_ids()
            )
        except WrongNotebookError:
            abort(404)
        worker_online = wrong_notebook_service.worker_heartbeat_fresh(backend_obj)
        view = wrong_notebook_service.entry_view_model(
            entry,
            student_name=_wn_student_name(data, entry.stu_id),
            worker_online=worker_online,
        )
        can_write = False
        user = current_user()
        svc = app.config["AUTH_SERVICE"]
        if user is not None and svc is not None:
            can_write = svc.user_has_perm(user, "wrong_notebook.write")
        return render_template(
            "wrong_notebook_detail.html",
            entry=view,
            can_write=can_write,
            conflict=False,
            conflict_entry=None,
        )

    @app.route("/wrong-notebook/<entry_id>/image")
    def wrong_notebook_image(entry_id: str):
        denied = _wn_require_enabled()
        if denied:
            return denied
        denied = require_perm("wrong_notebook.read")
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            abort(404)
        try:
            url = wrong_notebook_service.image_redirect_url(
                backend_obj, entry_id, scope_ids=parent_scope_ids()
            )
        except WrongNotebookError:
            abort(404)
        return redirect(url, code=302)

    @app.route("/api/wrong-notebook/uploads", methods=["POST"])
    def wrong_notebook_api_uploads():
        denied = _wn_require_enabled()
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            return jsonify({"error": "db_unavailable", "message": "数据库不可用"}), 503
        user = current_user()
        if user is None:
            return jsonify({"error": "unauthorized", "message": "请先登录"}), 401
        payload = request.get_json(silent=True) or {}
        try:
            result = wrong_notebook_service.issue_upload(
                backend_obj,
                get_data(),
                stu_id=str(payload.get("stu_id") or ""),
                created_by=user.id,
                client_request_id=str(payload.get("client_request_id") or ""),
                original_filename=str(payload.get("original_filename") or ""),
                image_bytes=payload.get("image_bytes") or 0,
                image_width=payload.get("image_width") or 0,
                image_height=payload.get("image_height") or 0,
                scope_ids=parent_scope_ids(),
            )
        except WrongNotebookError as exc:
            return _wn_json_error(exc)
        return jsonify(result), 201

    @app.route("/api/wrong-notebook/<entry_id>/upload-complete", methods=["POST"])
    def wrong_notebook_api_upload_complete(entry_id: str):
        denied = _wn_require_enabled()
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            return jsonify({"error": "db_unavailable", "message": "数据库不可用"}), 503
        payload = request.get_json(silent=True) or {}
        etag_hint = str(payload.get("etag") or payload.get("ETag") or "")
        try:
            result = wrong_notebook_service.confirm_upload(
                backend_obj,
                entry_id,
                scope_ids=parent_scope_ids(),
                etag_hint=etag_hint,
            )
        except WrongNotebookError as exc:
            return _wn_json_error(exc)
        return jsonify(result), 200

    @app.route("/api/wrong-notebook/status")
    def wrong_notebook_api_status():
        denied = _wn_require_enabled()
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            return jsonify({"error": "db_unavailable", "message": "数据库不可用"}), 503
        raw_ids = (request.args.get("ids") or "").strip()
        ids = [x.strip() for x in raw_ids.split(",") if x.strip()]
        try:
            items = wrong_notebook_service.status_payloads(
                backend_obj,
                ids,
                scope_ids=parent_scope_ids(),
                detail_url_builder=lambda eid: url_for(
                    "wrong_notebook_detail", entry_id=eid
                ),
            )
        except WrongNotebookError as exc:
            return _wn_json_error(exc)
        resp = jsonify({"items": items})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.route("/wrong-notebook/<entry_id>/edit", methods=["POST"])
    def wrong_notebook_edit(entry_id: str):
        denied = _wn_require_enabled()
        if denied:
            return denied
        denied = require_perm("wrong_notebook.write")
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            flash_t("flash.no_db", "error")
            return redirect(url_for("index"))
        markdown = request.form.get("markdown") or ""
        version_raw = request.form.get("version") or ""
        try:
            wrong_notebook_service.edit_markdown(
                backend_obj,
                entry_id,
                markdown=markdown,
                version=int(version_raw) if str(version_raw).strip() else -1,
                scope_ids=parent_scope_ids(),
            )
        except WrongNotebookError as exc:
            if exc.status == 409:
                latest = backend_obj.get_wrong_notebook_entry(entry_id)
                if latest is not None and latest.deleted_at is None:
                    data = get_data()
                    view = wrong_notebook_service.entry_view_model(
                        latest,
                        student_name=_wn_student_name(data, latest.stu_id),
                    )
                    return (
                        render_template(
                            "wrong_notebook_detail.html",
                            entry=view,
                            can_write=True,
                            conflict=True,
                            conflict_entry=view,
                            flash_message=exc.message,
                        ),
                        409,
                    )
            flash(exc.message, "error")
            if exc.status == 404:
                return redirect(url_for("wrong_notebook"))
            return redirect(url_for("wrong_notebook_detail", entry_id=entry_id))
        flash("内容已保存", "ok")
        return redirect(url_for("wrong_notebook_detail", entry_id=entry_id))

    @app.route("/wrong-notebook/<entry_id>/retry", methods=["POST"])
    def wrong_notebook_retry(entry_id: str):
        denied = _wn_require_enabled()
        if denied:
            return denied
        denied = require_perm("wrong_notebook.write")
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            flash_t("flash.no_db", "error")
            return redirect(url_for("index"))
        try:
            wrong_notebook_service.retry_ai(
                backend_obj, entry_id, scope_ids=parent_scope_ids()
            )
        except WrongNotebookError as exc:
            flash(exc.message, "error")
            if exc.status == 404:
                return redirect(url_for("wrong_notebook"))
            return redirect(url_for("wrong_notebook_detail", entry_id=entry_id))
        flash("已重新排队识别", "ok")
        return redirect(url_for("wrong_notebook_detail", entry_id=entry_id))

    @app.route("/wrong-notebook/<entry_id>/apply-ai", methods=["POST"])
    def wrong_notebook_apply_ai(entry_id: str):
        denied = _wn_require_enabled()
        if denied:
            return denied
        denied = require_perm("wrong_notebook.write")
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            flash_t("flash.no_db", "error")
            return redirect(url_for("index"))
        version_raw = request.form.get("version") or ""
        try:
            wrong_notebook_service.apply_ai(
                backend_obj,
                entry_id,
                version=int(version_raw) if str(version_raw).strip() else -1,
                scope_ids=parent_scope_ids(),
            )
        except WrongNotebookError as exc:
            if exc.status == 409:
                latest = backend_obj.get_wrong_notebook_entry(entry_id)
                if latest is not None and latest.deleted_at is None:
                    data = get_data()
                    view = wrong_notebook_service.entry_view_model(
                        latest,
                        student_name=_wn_student_name(data, latest.stu_id),
                    )
                    return (
                        render_template(
                            "wrong_notebook_detail.html",
                            entry=view,
                            can_write=True,
                            conflict=True,
                            conflict_entry=view,
                            flash_message=exc.message,
                        ),
                        409,
                    )
            flash(exc.message, "error")
            if exc.status == 404:
                return redirect(url_for("wrong_notebook"))
            return redirect(url_for("wrong_notebook_detail", entry_id=entry_id))
        flash("已采用 AI 稿", "ok")
        return redirect(url_for("wrong_notebook_detail", entry_id=entry_id))

    @app.route("/wrong-notebook/<entry_id>/delete", methods=["POST"])
    def wrong_notebook_delete(entry_id: str):
        denied = _wn_require_enabled()
        if denied:
            return denied
        denied = require_perm("wrong_notebook.write")
        if denied:
            return denied
        backend_obj = app.config["DB_BACKEND"]
        if backend_obj is None:
            flash_t("flash.no_db", "error")
            return redirect(url_for("index"))
        try:
            wrong_notebook_service.soft_delete(
                backend_obj, entry_id, scope_ids=parent_scope_ids()
            )
        except WrongNotebookError as exc:
            flash(exc.message, "error")
            if exc.status == 404:
                return redirect(url_for("wrong_notebook"))
            return redirect(url_for("wrong_notebook_detail", entry_id=entry_id))
        flash("已删除（原图将在后台清理）", "ok")
        return redirect(url_for("wrong_notebook"))

    @app.route("/pedagogy")
    def pedagogy():
        """Strategy reference page — any logged-in user; role switches content blocks."""
        user = current_user()
        # Guard already redirects anonymous users; keep an explicit check for clarity.
        if user is None:
            flash_t("flash.login_required", "error")
            return redirect(url_for("login", next="/pedagogy"))
        is_parent = user.role == "parent"
        return render_template(
            "pedagogy.html",
            is_parent=is_parent,
            audience="parent" if is_parent else "teacher",
        )

    from web.assessment_routes import register_assessment_routes

    register_assessment_routes(
        app,
        require_perm=require_perm,
        get_data=get_data,
        current_user=current_user,
        parent_scope_ids=parent_scope_ids,
        filter_students_for_user=filter_students_for_user,
        flash_t=flash_t,
        flash_msg=flash_msg,
    )

    from web.stage3_routes import register_stage3_routes

    register_stage3_routes(
        app,
        require_perm=require_perm,
        current_user=current_user,
    )

    from web.parent_routes import register_parent_routes

    register_parent_routes(
        app,
        current_user=current_user,
        backend=backend,
        assessment_store=app.config["ASSESSMENT_STORE"],
        classic_data=get_data(),
    )

    from web.settings_routes import register_settings_routes

    register_settings_routes(app, current_user=current_user, backend=backend)

    from web.media_routes import register_media_routes

    register_media_routes(
        app,
        current_user=current_user,
        backend=backend,
        classic_data=get_data(),
    )

    return app


def main() -> None:
    _setup_console_encoding()
    from utils import load_dotenv_file

    # Load before DATABASE_URL / PORT checks (create_app also loads; idempotent).
    load_dotenv_file()

    data_path = DEFAULT_DATA_FILE
    if len(sys.argv) > 1:
        data_path = sys.argv[1]

    db_url = normalize_database_url()
    if not db_url:
        print("警告：未设置 DATABASE_URL。")
        print("请使用你本机的 PostgreSQL 账号（不要照抄文档里的 user:pass 占位符），例如：")
        print('  $env:DATABASE_URL = "postgresql://postgres:你的密码@localhost:5432/homework"')
        print("本地快速试用：")
        print('  $env:DATABASE_URL = "memory://"')
        print("将启动为「未配置库」提示模式。")

    app = create_app(data_path=data_path, database_url=db_url or None)
    print("数据文件：{0}".format(app.config["DATA_PATH"]))
    db_label = app.config["DATABASE_URL"] or "(未配置)"
    if isinstance(db_label, str) and "://" in db_label and "@" in db_label:
        scheme, _, rest = db_label.partition("://")
        db_label = "{0}://***@{1}".format(scheme, rest.split("@", 1)[-1])
    print("数据库：{0}".format(db_label))
    if app.config.get("DB_ERROR"):
        print("数据库连接失败，已进入配置提示模式：")
        print(app.config["DB_ERROR"])
    elif app.config["AUTH_ENABLED"]:
        data = app.config["APP_DATA"]
        print(
            "已加载：学生 {0} 人，作业 {1} 条，缺漏 {2} 条，知识点 {3} 个".format(
                len(data.students),
                len(data.homeworks),
                len(data.defects),
                len(data.knowledge_points),
            )
        )
        if (os.environ.get("SEED_ADMIN_PASSWORD") or "").strip():
            print("种子管理员（仅首次）：{0} / 密码来自 SEED_ADMIN_PASSWORD 环境变量".format(DEFAULT_ADMIN_USERNAME))
        else:
            print(
                "默认管理员（仅首次）：{0} / {1} —— 请尽快登录修改密码".format(
                    DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD
                )
            )
    port = int(os.environ.get("PORT", "5000"))
    print("请在浏览器打开：http://127.0.0.1:{0}".format(port))
    app.run(host="0.0.0.0", port=port, debug=False)


if __name__ == "__main__":
    main()
