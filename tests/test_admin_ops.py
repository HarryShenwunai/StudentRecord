"""Tests for password change, delete user, and business CRUD updates."""

from __future__ import annotations

import json
import os

import pytest

from auth.service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from db.factory import create_backend
from models import AppData
from services import (
    defect_service,
    homework_service,
    knowledge_point_service,
    student_service,
)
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
        yield c, data_file, app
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


def test_change_own_password(auth):
    admin = auth.backend.get_user_by_username(DEFAULT_ADMIN_USERNAME)
    assert admin is not None
    ok, msg = auth.change_own_password(
        admin, DEFAULT_ADMIN_PASSWORD, "NewAdmin9!", confirm_password="NewAdmin9!"
    )
    assert ok, msg
    ok, _, user = auth.authenticate(DEFAULT_ADMIN_USERNAME, "NewAdmin9!")
    assert ok and user is not None
    ok_bad, _, _ = auth.authenticate(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD)
    assert not ok_bad


def test_change_own_password_wrong_current(auth):
    admin = auth.backend.get_user_by_username(DEFAULT_ADMIN_USERNAME)
    ok, msg = auth.change_own_password(
        admin, "WrongPass1", "NewAdmin9!", confirm_password="NewAdmin9!"
    )
    assert not ok
    assert "当前密码" in msg


def test_delete_user_cannot_self_or_last_admin(auth):
    admin = auth.backend.get_user_by_username(DEFAULT_ADMIN_USERNAME)
    assert admin is not None
    ok, msg = auth.delete_user_account(admin, admin.id)
    assert not ok
    assert "不能删除当前登录账号" in msg

    ok, teacher, msg = auth.create_user("teacher01", "Teacher12", "teacher")
    assert ok, msg
    ok, msg = auth.delete_user_account(admin, teacher.id)
    assert ok, msg
    assert auth.backend.get_user_by_username("teacher01") is None

    ok, admin2, msg = auth.create_user("admin2", "Admin234!", "admin")
    assert ok, msg
    ok, msg = auth.delete_user_account(admin2, admin.id)
    assert ok, msg
    ok, msg = auth.delete_user_account(admin2, admin2.id)
    assert not ok
    assert "不能删除当前登录账号" in msg

    ok, t2, msg = auth.create_user("teach02", "Teacher12", "teacher")
    assert ok, msg
    ok, msg = auth.delete_user_account(t2, admin2.id)
    assert not ok
    assert "无用户管理权限" in msg


def test_delete_last_admin_blocked_when_other_actor(auth):
    admin = auth.backend.get_user_by_username(DEFAULT_ADMIN_USERNAME)
    ok, admin2, msg = auth.create_user("admin2", "Admin234!", "admin")
    assert ok, msg
    ok, msg = auth.delete_user_account(admin, admin2.id)
    assert ok, msg

    ok, admin3, msg = auth.create_user("admin3", "Admin345!", "admin")
    assert ok, msg
    ok, msg = auth.delete_user_account(admin3, admin.id)
    assert ok, msg

    ok, teacher, msg = auth.create_user("mgr_teacher", "Teacher12", "teacher")
    assert ok, msg
    auth.backend.update_user(
        teacher.id,
        permissions=list(teacher.permissions) + ["users.manage"],
    )
    teacher = auth.backend.get_user_by_id(teacher.id)
    ok, msg = auth.delete_user_account(teacher, admin3.id)
    assert not ok
    assert "不能删除最后一位有效管理员" in msg


def test_update_delete_student_cascades(auth):
    data = AppData()
    student_service.add_student(data, "S001", "Alice")
    homework_service.add_homework(
        data, "S001", "2026-07-01", "HW", 0.8, module_name="分数"
    )
    defect_service.add_defect(data, "S001", "分数", "弱", 2)
    ok, parent, msg = auth.create_user(
        "parent01", "Parent123", "parent", linked_student_ids=["S001"]
    )
    assert ok, msg

    ok, msg, stu = student_service.update_student(data, "S001", "Alicia", "note")
    assert ok and stu is not None
    assert stu.name == "Alicia"
    assert stu.comment == "note"

    ok, msg = student_service.delete_student(data, "S001")
    assert ok
    assert data.students == []
    assert data.homeworks == []
    assert data.defects == []
    n = auth.unlink_student("S001")
    assert n == 1
    parent = auth.backend.get_user_by_username("parent01")
    assert parent is not None
    assert parent.linked_student_ids == []


def test_update_delete_homework_and_defect():
    data = AppData()
    student_service.add_student(data, "S001", "Alice")
    ok, _, hw = homework_service.add_homework(
        data, "S001", "2026-07-01", "HW", 0.5, module_name="加法"
    )
    assert ok and hw is not None
    ok, msg, hw2 = homework_service.update_homework(
        data, hw.id, "2026-07-02", "HW2", "3/4", "好", module_name="减法"
    )
    assert ok, msg
    assert hw2.date == "2026-07-02"
    assert hw2.content == "HW2"
    assert abs(hw2.accuracy - 0.75) < 1e-9
    assert hw2.module_name == "减法"

    ok, _, df = defect_service.add_defect(
        data, "S001", "加法", "粗心", 1, "练", "未开始"
    )
    assert ok and df is not None
    ok, msg, df2 = defect_service.update_defect(
        data, df.id, "减法", "概念", 4, "复习", "改进中"
    )
    assert ok, msg
    assert df2.module_name == "减法"
    assert df2.freq == 4
    assert df2.progress == "Improving"

    ok, msg = homework_service.delete_homework(data, hw.id)
    assert ok
    assert data.homeworks == []
    ok, msg = defect_service.delete_defect(data, df.id)
    assert ok
    assert data.defects == []


def test_knowledge_point_update_and_safe_delete():
    data = AppData()
    ok, _, parent = knowledge_point_service.add_knowledge_point(data, "小学(加减)")
    assert ok and parent is not None
    ok, _, child = knowledge_point_service.add_knowledge_point(
        data, "加减(G1)", parent_id=parent.id
    )
    assert ok and child is not None

    ok, msg = knowledge_point_service.delete_knowledge_point(data, parent.id)
    assert not ok
    assert "下级" in msg

    student_service.add_student(data, "S001", "Alice")
    homework_service.add_homework(
        data, "S001", "2026-07-01", "", 0.9, module_name="加减(G1)"
    )
    ok, msg = knowledge_point_service.delete_knowledge_point(data, child.id)
    assert not ok
    assert "引用" in msg

    ok, msg, updated = knowledge_point_service.update_knowledge_point(
        data, child.id, "加减(G1改)", parent_id=parent.id, note="改名"
    )
    assert ok, msg
    assert updated.name == "加减(G1改)"
    assert data.homeworks[0].module_name == "加减(G1改)"

    homework_service.delete_homework(data, data.homeworks[0].id)
    ok, msg = knowledge_point_service.delete_knowledge_point(data, child.id)
    assert ok, msg
    names = {k.name for k in data.knowledge_points}
    assert "加减(G1改)" not in names
    assert "小学(加减)" in names


def test_web_account_change_password(client):
    c, data_file, app = client
    _login(c)
    resp = c.get("/account")
    assert resp.status_code == 200
    assert "我的账号".encode("utf-8") in resp.data
    resp = c.post(
        "/account",
        data={
            "current_password": DEFAULT_ADMIN_PASSWORD,
            "new_password": "NewAdmin9!",
            "confirm_password": "NewAdmin9!",
        },
        follow_redirects=True,
    )
    assert "密码已修改".encode("utf-8") in resp.data
    c.get("/logout")
    resp = _login(c, DEFAULT_ADMIN_USERNAME, "NewAdmin9!")
    assert resp.status_code == 200
    assert "你好".encode("utf-8") in resp.data


def test_web_student_homework_defect_crud_and_json(client):
    c, data_file, app = client
    _login(c)
    c.post(
        "/students",
        data={"action": "add", "stu_id": "S200", "name": "小明", "comment": ""},
        follow_redirects=True,
    )
    resp = c.post(
        "/students",
        data={"action": "edit", "stu_id": "S200", "name": "小明改", "comment": "备注"},
        follow_redirects=True,
    )
    assert "已更新学生".encode("utf-8") in resp.data

    resp = c.post(
        "/homework",
        data={
            "stu_id": "S200",
            "date": "2026-07-10",
            "content": "练习",
            "module_name": "乘法",
            "accuracy": "0.8",
            "performance": "",
        },
        follow_redirects=True,
    )
    assert "已录入作业".encode("utf-8") in resp.data
    data = app.config["APP_DATA"]
    hw_id = data.homeworks[0].id
    resp = c.post(
        "/homework/{0}/edit".format(hw_id),
        data={
            "date": "2026-07-11",
            "content": "练习改",
            "module_name": "除法",
            "accuracy": "1/2",
            "performance": "稳",
        },
        follow_redirects=True,
    )
    assert "已更新作业".encode("utf-8") in resp.data
    assert data.homeworks[0].module_name == "除法"
    assert abs(data.homeworks[0].accuracy - 0.5) < 1e-9

    resp = c.post(
        "/defects",
        data={
            "action": "add_defect",
            "stu_id": "S200",
            "module_name": "除法",
            "reason": "概念",
            "freq": "2",
            "suggestion": "",
            "progress": "Not started",
        },
        follow_redirects=True,
    )
    assert "已记录知识缺漏".encode("utf-8") in resp.data
    df_id = data.defects[0].id
    resp = c.post(
        "/defects/{0}/edit".format(df_id),
        data={
            "module_name": "除法",
            "reason": "粗心",
            "freq": "5",
            "suggestion": "多练",
            "progress": "Improving",
        },
        follow_redirects=True,
    )
    assert "已更新知识缺漏".encode("utf-8") in resp.data
    assert data.defects[0].freq == 5

    with open(data_file, "r", encoding="utf-8") as fh:
        dumped = json.load(fh)
    # Continuous JSON dual-write is disabled; DB/backend is authoritative.
    # Explicit sync export remains the path to refresh JSON snapshots.
    assert dumped.get("students") == [] or "students" in dumped
    backend = app.config["DB_BACKEND"]
    assert backend is not None
    persisted = backend.load_app_data()
    assert persisted.students[0].name == "小明改"
    assert persisted.homeworks[0].module_name == "除法"
    assert persisted.defects[0].freq == 5

    resp = c.post("/homework/{0}/delete".format(hw_id), follow_redirects=True)
    assert "已删除作业".encode("utf-8") in resp.data
    resp = c.post("/defects/{0}/delete".format(df_id), follow_redirects=True)
    assert "已删除知识缺漏".encode("utf-8") in resp.data

    resp = c.post(
        "/students",
        data={"action": "delete", "stu_id": "S200"},
        follow_redirects=True,
    )
    assert "已删除学生".encode("utf-8") in resp.data
    assert data.students == []


def test_web_delete_user_and_nav_account(client):
    c, _, app = client
    _login(c)
    home = c.get("/")
    assert "我的账号".encode("utf-8") in home.data

    svc: AuthService = app.config["AUTH_SERVICE"]
    ok, teacher, msg = svc.create_user("teach_del", "Teacher12", "teacher")
    assert ok, msg
    resp = c.post(
        "/users/{0}".format(teacher.id),
        data={"action": "delete"},
        follow_redirects=True,
    )
    assert "已删除用户".encode("utf-8") in resp.data
    assert svc.backend.get_user_by_username("teach_del") is None

    admin = svc.backend.get_user_by_username(DEFAULT_ADMIN_USERNAME)
    resp = c.post(
        "/users/{0}".format(admin.id),
        data={"action": "delete"},
        follow_redirects=True,
    )
    assert "不能删除当前登录账号".encode("utf-8") in resp.data
