"""Unit tests for student service (README §7.1)."""

from __future__ import annotations

from datetime import datetime

from models import AppData, Student
from services.student_service import (
    add_student,
    age_from_birth_date,
    batch_import_students,
    can_mutate_student,
    list_students,
    normalize_grade,
    search_students_by_name,
    update_student,
)
from storage import clean_data, load_data, save_data


def test_add_student_success():
    data = AppData()
    ok, msg, student = add_student(
        data,
        "S001",
        "Alice",
        "good",
        created_by="UteacherA",
        grade="三年级",
        birth_date="2015-03-01",
        gender="女",
    )
    assert ok is True
    assert student is not None
    assert student.id == "S001"
    assert student.name == "Alice"
    assert student.created_by == "UteacherA"
    assert student.grade == "三年级"
    assert student.birth_date == "2015-03-01"
    assert student.gender == "女"
    assert len(data.students) == 1
    assert "成功" in msg or "已新增" in msg


def test_can_mutate_student_rules():
    owned = Student(
        id="S1", name="A", create_time="t", comment="", created_by="Ua"
    )
    legacy = Student(id="S2", name="B", create_time="t", comment="", created_by="")
    assert can_mutate_student("admin", "Ux", owned) is True
    assert can_mutate_student("teacher", "Ua", owned) is True
    assert can_mutate_student("teacher", "Ub", owned) is False
    assert can_mutate_student("teacher", "Ub", legacy) is True


def test_non_creator_cannot_update_grade():
    data = AppData()
    add_student(data, "S1", "A", created_by="Ua", grade="一年级")
    # Service itself does not enforce ownership; callers must check can_mutate.
    owned = data.students[0]
    assert can_mutate_student("teacher", "Ub", owned) is False
    ok, _, updated = update_student(
        data, "S1", "A", grade="二年级", birth_date="2016-01-01", gender="男"
    )
    assert ok is True
    assert updated.grade == "二年级"


def test_grade_whitelist_and_birth_date():
    ok, val, err = normalize_grade("自由长文年级")
    assert ok is False
    assert "白名单" in err
    ok2, val2, _ = normalize_grade("初二")
    assert ok2 and val2 == "初二"
    data = AppData()
    bad, msg, _ = add_student(data, "S1", "A", grade="九年级")
    assert bad is False
    assert "白名单" in msg
    bad2, msg2, _ = add_student(data, "S1", "A", birth_date="2015/03/01")
    assert bad2 is False
    assert "日期" in msg2 or "年-月-日" in msg2


def test_age_from_birth_date():
    age = age_from_birth_date("2015-03-01", as_of=datetime(2026, 7, 30))
    assert age == 11
    assert age_from_birth_date("") is None


def test_batch_import_extended_columns():
    data = AppData()
    text = "S010,Carol,备注,三年级,2015-03-01,女\nS011,Dave,,,,\n"
    ok_count, fail_count, _, added = batch_import_students(
        data, text, created_by="Uimporter"
    )
    assert ok_count == 2
    assert fail_count == 0
    by_id = {s.id: s for s in added}
    assert by_id["S010"].grade == "三年级"
    assert by_id["S010"].birth_date == "2015-03-01"
    assert by_id["S010"].gender == "女"
    assert by_id["S011"].grade == ""


def test_batch_import_sets_created_by():
    data = AppData()
    text = "S010,Carol\nS011,Dave\n"
    ok_count, fail_count, _, added = batch_import_students(
        data, text, created_by="Uimporter"
    )
    assert ok_count == 2
    assert fail_count == 0
    assert all(s.created_by == "Uimporter" for s in added)


def test_legacy_json_without_profile_fields(tmp_path):
    path = tmp_path / "legacy.json"
    path.write_text(
        '{"students":[{"id":"S1","name":"A","create_time":"t","comment":""}],'
        '"homeworks":[],"defects":[],"knowledge_points":[]}\n',
        encoding="utf-8",
    )
    data = load_data(str(path))
    assert len(data.students) == 1
    assert data.students[0].grade == ""
    assert data.students[0].birth_date == ""
    assert data.students[0].gender == ""
    cleaned = clean_data(data)
    save_data(cleaned, str(path))
    again = load_data(str(path))
    assert again.students[0].grade == ""


def test_add_student_duplicate_id_rejected():
    data = AppData()
    ok1, _, _ = add_student(data, "S001", "Alice")
    assert ok1 is True
    ok2, msg, student = add_student(data, "S001", "Bob")
    assert ok2 is False
    assert student is None
    assert "已存在" in msg
    assert len(data.students) == 1
    assert data.students[0].name == "Alice"


def test_add_student_empty_name_rejected():
    data = AppData()
    ok, msg, _ = add_student(data, "S001", "   ")
    assert ok is False
    assert "不能为空" in msg
    assert data.students == []


def test_add_student_empty_id_rejected():
    data = AppData()
    ok, msg, _ = add_student(data, "", "Alice")
    assert ok is False
    assert "不能为空" in msg


def test_search_and_list_students():
    data = AppData()
    add_student(data, "S001", "Alice")
    add_student(data, "S002", "Bob")
    add_student(data, "S003", "Alicia")
    assert len(list_students(data)) == 3
    found = search_students_by_name(data, "ali")
    names = {s.name for s in found}
    assert names == {"Alice", "Alicia"}
