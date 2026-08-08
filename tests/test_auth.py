"""Auth, permissions, and JSON↔DB sync tests (uses memory:// backend)."""

from __future__ import annotations

import os

import pytest

from auth.passwords import hash_password, verify_password
from auth.permissions import defaults_for_role, sanitize_permissions
from auth.service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from auth.teacher_key import current_code
from auth.validation import validate_password, validate_username
from db.factory import create_backend
from db.json_bridge import export_app_data_to_json, import_app_data_from_json
from models import AppData, Student
from web_app import create_app


@pytest.fixture
def backend():
    b = create_backend("memory://")
    yield b
    b.close()


@pytest.fixture
def auth(backend):
    svc = AuthService(backend)
    svc.ensure_seed_admin()
    return svc


@pytest.fixture
def client(tmp_path):
    data_file = str(tmp_path / "web_data.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c
    if os.path.exists(data_file):
        try:
            os.remove(data_file)
        except OSError:
            pass


def _login(client, username=DEFAULT_ADMIN_USERNAME, password=DEFAULT_ADMIN_PASSWORD):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=True,
    )


def test_password_hash_roundtrip():
    stored = hash_password("Secret123")
    assert verify_password("Secret123", stored)
    assert not verify_password("wrong", stored)


def test_username_validation():
    ok, val = validate_username("ab")
    assert not ok
    ok, val = validate_username("teacher_01")
    assert ok and val == "teacher_01"
    # Injection-like string rejected by format rules
    ok, _ = validate_username("admin'; DROP TABLE users;--")
    assert not ok


def test_password_rules():
    ok, _ = validate_password("short")
    assert not ok
    ok, _ = validate_password("allletters")
    assert not ok
    ok, _ = validate_password("Admin123!")
    assert ok


def test_seed_admin_and_login(auth):
    ok, msg, user = auth.authenticate(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD)
    assert ok and user is not None
    assert user.role == "admin"
    assert "users.manage" in user.permissions


def test_malicious_username_login_safe(auth):
    ok, msg, user = auth.authenticate("admin' OR '1'='1", "x")
    assert not ok
    assert user is None


def test_parent_permissions_sanitized():
    perms = sanitize_permissions(
        "parent",
        list(defaults_for_role("parent"))
        + ["users.manage", "homework.write", "students.edit", "students.write"],
    )
    assert "users.manage" not in perms
    assert "homework.write" not in perms
    assert "students.edit" not in perms
    assert "students.write" not in perms
    assert "history.read" in perms


def test_trend_read_aliases_to_summary_read():
    perms = sanitize_permissions("teacher", ["trend.read", "history.read"])
    assert "trend.read" not in perms
    assert "summary.read" in perms
    assert "history.read" in perms
    # Dedup when both legacy and current are present.
    both = sanitize_permissions("parent", ["trend.read", "summary.read"])
    assert both.count("summary.read") == 1
    assert "trend.read" not in defaults_for_role("teacher")
    assert "trend.read" not in defaults_for_role("parent")
    assert "summary.read" in defaults_for_role("teacher")


def test_teacher_defaults_exclude_students_edit():
    teacher_perms = defaults_for_role("teacher")
    assert "students.write" in teacher_perms
    assert "students.edit" not in teacher_perms
    assert "students.edit" in defaults_for_role("admin")


def test_cannot_remove_own_manage(auth):
    admin = auth.backend.get_user_by_username(DEFAULT_ADMIN_USERNAME)
    assert admin is not None
    ok, msg, _ = auth.update_user_permissions(
        admin,
        admin.id,
        permissions=["students.read"],
    )
    assert not ok
    assert "不能移除自己的用户管理权限" in msg


def test_json_bridge_roundtrip(backend, tmp_path):
    data = AppData(
        students=[
            Student(id="S1", name="甲", create_time="2026-01-01 00:00:00", comment="")
        ]
    )
    backend.save_app_data(data)
    path = str(tmp_path / "snap.json")
    ok, msg = export_app_data_to_json(backend, path)
    assert ok
    backend.save_app_data(AppData())
    assert backend.business_row_count() == 0
    ok, msg, loaded = import_app_data_from_json(backend, path)
    assert ok
    assert len(loaded.students) == 1
    assert loaded.students[0].id == "S1"


def test_web_requires_login(client):
    resp = client.get("/students", follow_redirects=False)
    assert resp.status_code in (302, 303)
    assert "/login" in resp.headers.get("Location", "")


def test_landing_public(client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "我是家长" in html and "我是教师" in html
    assert 'href="/login?audience=parent"' in html
    assert 'href="/login?audience=teacher"' in html
    assert "每一次作答" in html and "都值得被看见" in html
    assert html.count("landing-parent-cta") == 1
    assert html.count("landing-teacher-entry") == 1
    assert "JOY-CINEMA-ARCHIVE-20260808" in html
    assert "landing-feature-grid" in html
    assert "landing-contract-console" in html
    assert "教师工作台" not in html
    assert "site-header-guest" in html
    assert "data-mobile-nav" not in html
    assert "record-sheet" in html
    assert "data-paper-field" in html
    assert "paper-field__wash" in html
    assert "paper-field__light" in html
    assert "paper-field__rule" in html
    assert "paper-field__grain" in html
    # Policy copy on register, not hero.
    register = client.get("/register")
    assert "通行 Key".encode("utf-8") in register.data
    reg_html = register.data.decode("utf-8")
    assert "data-paper-field" in reg_html
    assert 'data-field-intensity="quiet"' in reg_html
    assert "paper-field__wash" in reg_html
    assert "paper-field__light" in reg_html
    assert "paper-field__rule" in reg_html
    assert "paper-field__grain" in reg_html
    login = client.get("/login")
    login_html = login.data.decode("utf-8")
    assert "data-paper-field" in login_html
    assert 'data-field-intensity="quiet"' in login_html
    assert "paper-field__wash" in login_html
    assert "paper-field__light" in login_html
    assert "paper-field__rule" in login_html
    assert "paper-field__grain" in login_html


def test_logout_post_to_landing(client):
    _login(client)
    home = client.get("/")
    assert "你好".encode("utf-8") in home.data
    assert "登出".encode("utf-8") in home.data
    assert "no-store" in home.headers.get("Cache-Control", "")

    resp = client.post("/logout", follow_redirects=True)
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "已登出" in html
    assert "我是家长" in html and "我是教师" in html
    assert "data-mobile-nav" not in html
    assert "user-bar" not in html

    guarded = client.get("/students", follow_redirects=False)
    assert guarded.status_code in (302, 303)
    assert "/login" in guarded.headers.get("Location", "")


def test_logout_get_compat_to_landing(client):
    _login(client)
    resp = client.get("/logout", follow_redirects=False)
    assert resp.status_code in (302, 303)
    assert resp.headers.get("Location", "").endswith("/")
    landing = client.get("/")
    landing_html = landing.data.decode("utf-8")
    assert "我是家长" in landing_html and "我是教师" in landing_html
    assert "record-sheet" in landing_html
    register = client.get("/register")
    assert "通行 Key".encode("utf-8") in register.data


def test_register_email_and_home_greeting(client):
    key = current_code()
    resp = client.post(
        "/register",
        data={
            "email": "zhang@school.com",
            "display_name": "张老师",
            "password": "Teacher12",
            "confirm_password": "Teacher12",
            "access_key": key,
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "你好，张老师".encode("utf-8") in resp.data
    assert "教师工作台".encode("utf-8") not in resp.data

    client.get("/logout")
    resp = client.post(
        "/login",
        data={
            "username": "zhang@school.com",
            "password": "Teacher12",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "你好，张老师".encode("utf-8") in resp.data


def test_register_without_key_fails(client):
    resp = client.post(
        "/register",
        data={
            "email": "nokey@school.com",
            "display_name": "无钥匙",
            "password": "Teacher12",
            "confirm_password": "Teacher12",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "通行 Key 无效或已过期".encode("utf-8") in resp.data
    assert "你好".encode("utf-8") not in resp.data


def test_teacher_login_without_key_succeeds(client):
    key = current_code()
    reg = client.post(
        "/register",
        data={
            "email": "needkey@school.com",
            "display_name": "需钥匙",
            "password": "Teacher12",
            "confirm_password": "Teacher12",
            "access_key": key,
        },
        follow_redirects=True,
    )
    assert "你好，需钥匙".encode("utf-8") in reg.data
    client.get("/logout")
    good = client.post(
        "/login",
        data={
            "username": "needkey@school.com",
            "password": "Teacher12",
        },
        follow_redirects=True,
    )
    assert "你好，需钥匙".encode("utf-8") in good.data
    assert "通行 Key 无效或已过期".encode("utf-8") not in good.data


def test_email_login_and_admin_username(auth):
    ok, user, msg = auth.register_with_email(
        "li@school.com",
        "Teacher12",
        "李老师",
        confirm_password="Teacher12",
        access_key=current_code(),
    )
    assert ok, msg
    assert user is not None
    assert user.role == "teacher"
    ok, _, u = auth.authenticate("li@school.com", "Teacher12")
    assert ok and u is not None
    ok_bad, _, _ = auth.authenticate("li@school.com", "WrongPass1")
    assert not ok_bad
    ok, _, admin = auth.authenticate(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD)
    assert ok and admin is not None


def test_greeting_name_fallback(auth):
    from auth.service import greeting_name

    ok, user, msg = auth.register_with_email(
        "only@school.com",
        "Teacher12",
        "王老师",
        confirm_password="Teacher12",
        access_key=current_code(),
    )
    assert ok, msg
    assert greeting_name(user) == "王老师"
    user.display_name = ""
    assert greeting_name(user) == "only"
    user.email = None
    assert greeting_name(user) == user.username


def test_web_login_and_students(client):
    resp = _login(client)
    assert resp.status_code == 200
    assert "乐学 Joy".encode("utf-8") in resp.data
    assert "你好".encode("utf-8") in resp.data
    resp = client.post(
        "/students",
        data={"action": "add", "stu_id": "S100", "name": "测试生", "comment": ""},
        follow_redirects=True,
    )
    assert "已新增学生".encode("utf-8") in resp.data


def test_logged_in_redirects_from_login_register(client):
    _login(client)
    resp = client.get("/login", follow_redirects=False)
    assert resp.status_code in (302, 303)
    assert resp.headers.get("Location", "").endswith("/")
    resp = client.get("/register", follow_redirects=False)
    assert resp.status_code in (302, 303)
    assert resp.headers.get("Location", "").endswith("/")


def test_parent_cannot_write(client):
    _login(client)
    client.post(
        "/students",
        data={"action": "add", "stu_id": "S100", "name": "孩子", "comment": ""},
        follow_redirects=True,
    )
    svc = client.application.config["AUTH_SERVICE"]
    ok, parent, msg = svc.create_user(
        "parent01",
        "Parent123",
        "parent",
        linked_student_ids=["S100"],
    )
    assert ok, msg
    client.get("/logout")
    resp = _login(client, "parent01", "Parent123")
    assert resp.status_code == 200
    assert "你好".encode("utf-8") in resp.data
    # Homework page forbidden
    resp = client.get("/homework", follow_redirects=False)
    assert resp.status_code in (302, 303)
    # History allowed
    resp = client.get("/history", follow_redirects=True)
    assert resp.status_code == 200
    # Parent cannot read teacher key API
    api = client.get("/api/teacher-key")
    assert api.status_code in (302, 303, 403)


def test_admin_users_page_shows_teacher_key(client):
    _login(client)
    resp = client.get("/users")
    assert resp.status_code == 200
    assert "教师通行 Key".encode("utf-8") in resp.data
    assert current_code().encode("utf-8") in resp.data
    api = client.get("/api/teacher-key")
    assert api.status_code == 200
    payload = api.get_json()
    assert payload["code"] == current_code()
    assert 1 <= int(payload["seconds_remaining"]) <= 60


def test_bad_postgres_url_does_not_crash(tmp_path):
    data_file = str(tmp_path / "web_data.json")
    app = create_app(
        data_path=data_file,
        database_url="postgresql://user:pass@localhost:5432/homework",
    )
    assert app.config["AUTH_ENABLED"] is False
    assert app.config.get("DB_ERROR")
    assert "password" in app.config["DB_ERROR"].lower() or "无法连接" in app.config["DB_ERROR"]
    client = app.test_client()
    resp = client.get("/setup")
    assert resp.status_code == 200
    assert "数据库连接失败".encode("utf-8") in resp.data
    setup_html = resp.data.decode("utf-8")
    assert "data-paper-field" in setup_html
    assert 'data-field-intensity="quiet"' in setup_html
    assert "paper-field__wash" in setup_html
    assert "paper-field__light" in setup_html
    assert "paper-field__rule" in setup_html
    assert "paper-field__grain" in setup_html


def test_health_ok_without_database(tmp_path):
    data_file = str(tmp_path / "web_data.json")
    app = create_app(data_path=data_file, database_url=None)
    client = app.test_client()
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def _csrf_from(html: str) -> str:
    import re

    match = re.search(r'name="_csrf_token" value="([^"]+)"', html)
    assert match, "csrf token hidden input missing"
    return match.group(1)


def _csrf_app(tmp_path, name="csrf.json"):
    data_file = str(tmp_path / name)
    app = create_app(data_path=data_file, database_url="memory://")
    # Keep TESTING False so the before_request CSRF guard stays active.
    app.config["CSRF_ENABLED"] = True
    return app


def test_csrf_login_rejected_without_token(tmp_path):
    app = _csrf_app(tmp_path)
    with app.test_client() as c:
        page = c.get("/login")
        assert page.status_code == 200
        token = _csrf_from(page.data.decode("utf-8"))

        bad = c.post(
            "/login",
            data={"username": DEFAULT_ADMIN_USERNAME, "password": DEFAULT_ADMIN_PASSWORD},
            follow_redirects=True,
        )
        assert bad.status_code == 200
        assert "安全校验失败，请刷新页面后重试".encode("utf-8") in bad.data
        # Still logged out: the cinematic landing CTA is present, no greeting.
        assert "查看孩子的学习".encode("utf-8") in bad.data
        assert "你好".encode("utf-8") not in bad.data

        good = c.post(
            "/login",
            data={
                "username": DEFAULT_ADMIN_USERNAME,
                "password": DEFAULT_ADMIN_PASSWORD,
                "_csrf_token": token,
            },
            follow_redirects=True,
        )
        assert good.status_code == 200
        assert "你好".encode("utf-8") in good.data


def test_csrf_login_accepts_header_token(tmp_path):
    app = _csrf_app(tmp_path, "csrf_header.json")
    with app.test_client() as c:
        token = _csrf_from(c.get("/login").data.decode("utf-8"))
        resp = c.post(
            "/login",
            data={"username": DEFAULT_ADMIN_USERNAME, "password": DEFAULT_ADMIN_PASSWORD},
            headers={"X-CSRF-Token": token},
            follow_redirects=True,
        )
        assert resp.status_code == 200
        assert "你好".encode("utf-8") in resp.data


def test_csrf_protects_mutating_routes_when_authenticated(tmp_path):
    app = _csrf_app(tmp_path, "csrf_students.json")
    with app.test_client() as c:
        token = _csrf_from(c.get("/login").data.decode("utf-8"))
        c.post(
            "/login",
            data={
                "username": DEFAULT_ADMIN_USERNAME,
                "password": DEFAULT_ADMIN_PASSWORD,
                "_csrf_token": token,
            },
            follow_redirects=True,
        )
        blocked = c.post(
            "/students",
            data={"action": "add", "stu_id": "CSRF1", "name": "幻影生", "comment": ""},
            follow_redirects=True,
        )
        assert "安全校验失败，请刷新页面后重试".encode("utf-8") in blocked.data
        listed = c.get("/students")
        assert "幻影生".encode("utf-8") not in listed.data
        # Login calls session.clear(), so re-read the fresh post-login token.
        fresh = _csrf_from(listed.data.decode("utf-8"))

        allowed = c.post(
            "/students",
            data={
                "action": "add",
                "stu_id": "CSRF1",
                "name": "幻影生",
                "comment": "",
                "_csrf_token": fresh,
            },
            follow_redirects=True,
        )
        assert "已新增学生".encode("utf-8") in allowed.data


def test_csrf_logout_requires_token(tmp_path):
    app = _csrf_app(tmp_path, "csrf_logout.json")
    with app.test_client() as c:
        token = _csrf_from(c.get("/login").data.decode("utf-8"))
        c.post(
            "/login",
            data={
                "username": DEFAULT_ADMIN_USERNAME,
                "password": DEFAULT_ADMIN_PASSWORD,
                "_csrf_token": token,
            },
            follow_redirects=True,
        )
        blocked = c.post("/logout", follow_redirects=True)
        assert "安全校验失败，请刷新页面后重试".encode("utf-8") in blocked.data
        home = c.get("/")
        assert "你好".encode("utf-8") in home.data
        # Login calls session.clear(); the logout form carries a fresh token.
        fresh = _csrf_from(home.data.decode("utf-8"))

        done = c.post("/logout", data={"_csrf_token": fresh}, follow_redirects=True)
        assert "已登出".encode("utf-8") in done.data


def test_csrf_skipped_under_testing_config(client):
    # TESTING apps bypass the guard so view tests can drive POSTs directly.
    _login(client)
    resp = client.post(
        "/students",
        data={"action": "add", "stu_id": "NOC1", "name": "免检生", "comment": ""},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "已新增学生".encode("utf-8") in resp.data


def test_secret_key_ephemeral_when_env_missing(tmp_path, monkeypatch):
    # Empty (not deleted): load_dotenv must not refill from local .env.
    monkeypatch.setenv("FLASK_SECRET_KEY", "")
    app1 = create_app(data_path=str(tmp_path / "k1.json"), database_url="memory://")
    app2 = create_app(data_path=str(tmp_path / "k2.json"), database_url="memory://")
    assert app1.secret_key and app2.secret_key
    # No shared hardcoded fallback; each boot gets its own random key.
    assert app1.secret_key != "student-homework-local-dev"
    assert app1.secret_key != app2.secret_key


def test_secret_key_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("FLASK_SECRET_KEY", "fixed-test-secret")
    app = create_app(data_path=str(tmp_path / "k3.json"), database_url="memory://")
    assert app.secret_key == "fixed-test-secret"


def test_seed_admin_password_env_override(backend, monkeypatch):
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "SeedPass99")
    svc = AuthService(backend)
    svc.ensure_seed_admin()
    ok, _, user = svc.authenticate(DEFAULT_ADMIN_USERNAME, "SeedPass99")
    assert ok and user is not None
    ok_default, _, _ = svc.authenticate(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD)
    assert not ok_default
