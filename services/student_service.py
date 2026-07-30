"""Student management service."""

from __future__ import annotations

import csv
import io
from typing import List, Optional, Tuple

from models import AppData, Student
from utils import generate_id, is_non_empty, now_str, require_non_empty


def find_student_by_id(data: AppData, stu_id: str) -> Optional[Student]:
    """Return the student with the given id, or None."""
    if not is_non_empty(stu_id):
        return None
    target = stu_id.strip()
    for student in data.students:
        if student.id == target:
            return student
    return None


def add_student(
    data: AppData,
    stu_id: str,
    name: str,
    comment: str = "",
    created_by: str = "",
) -> Tuple[bool, str, Optional[Student]]:
    """
    Add a student. Student ID must be unique and non-empty; name required.

    Returns (success, message, student_or_none).
    """
    ok, err = require_non_empty(stu_id, "学号")
    if not ok:
        return False, err, None

    ok, err = require_non_empty(name, "姓名")
    if not ok:
        return False, err, None

    stu_id = stu_id.strip()
    name = name.strip()
    comment = (comment or "").strip()
    created_by = (created_by or "").strip()

    if find_student_by_id(data, stu_id) is not None:
        return False, "学号已存在：{0}".format(stu_id), None

    student = Student(
        id=stu_id,
        name=name,
        create_time=now_str(),
        comment=comment,
        created_by=created_by,
    )
    data.students.append(student)
    return True, "已新增学生 {0}（{1}）".format(name, stu_id), student


def can_mutate_student(actor_role: str, actor_id: str, student: Student) -> bool:
    """
    Whether actor may edit/delete this student's profile.

    Admin always may; empty created_by (legacy) is editable by any writer;
    otherwise only the creator.
    """
    if (actor_role or "").strip() == "admin":
        return True
    owner = (getattr(student, "created_by", None) or "").strip()
    if not owner:
        return True
    return owner == (actor_id or "").strip()


def search_students_by_name(data: AppData, name: str) -> List[Student]:
    """Search students by name (case-insensitive substring)."""
    if not is_non_empty(name):
        return []
    needle = name.strip().lower()
    return [s for s in data.students if needle in s.name.lower()]


def list_students(data: AppData) -> List[Student]:
    """Return all students."""
    return list(data.students)


def update_student(
    data: AppData,
    stu_id: str,
    name: str,
    comment: str = "",
) -> Tuple[bool, str, Optional[Student]]:
    """
    Update a student's name and comment. Student ID cannot be changed.

    Returns (success, message, student_or_none).
    """
    ok, err = require_non_empty(stu_id, "学号")
    if not ok:
        return False, err, None
    ok, err = require_non_empty(name, "姓名")
    if not ok:
        return False, err, None

    stu_id = stu_id.strip()
    student = find_student_by_id(data, stu_id)
    if student is None:
        return False, "学号不存在：{0}".format(stu_id), None

    student.name = name.strip()
    student.comment = (comment or "").strip()
    return True, "已更新学生 {0}（{1}）".format(student.name, stu_id), student


def delete_student(data: AppData, stu_id: str) -> Tuple[bool, str]:
    """
    Delete a student and cascade-remove related homeworks and defects.

    Parent bindings must be cleaned by the caller via ``AuthService.unlink_student``.
    Returns (success, message).
    """
    ok, err = require_non_empty(stu_id, "学号")
    if not ok:
        return False, err

    stu_id = stu_id.strip()
    student = find_student_by_id(data, stu_id)
    if student is None:
        return False, "学号不存在：{0}".format(stu_id)

    data.homeworks = [h for h in data.homeworks if h.stu_id != stu_id]
    data.defects = [d for d in data.defects if d.stu_id != stu_id]
    data.students = [s for s in data.students if s.id != stu_id]
    return True, "已删除学生 {0}（{1}）及其相关作业与缺漏".format(student.name, stu_id)


def ensure_record_id(prefix: str = "S") -> str:
    """Helper to generate a student-related record id (not used for user-facing stu_id)."""
    return generate_id(prefix)


def _parse_import_row(
    row: List[str], line_no: int
) -> Tuple[bool, str, Optional[Tuple[str, str, str]]]:
    """Parse one CSV/TSV/comma row into (stu_id, name, comment)."""
    cells = [c.strip() for c in row]
    while cells and cells[-1] == "":
        cells.pop()
    if not cells or all(c == "" for c in cells):
        return False, "第{0}行：空行已跳过".format(line_no), None
    if line_no == 1 and cells[0].lower() in ("id", "stu_id", "学号"):
        return False, "第{0}行：表头已跳过".format(line_no), None
    if len(cells) < 2:
        return False, "第{0}行：至少需要学号与姓名".format(line_no), None
    stu_id, name = cells[0], cells[1]
    comment = cells[2] if len(cells) >= 3 else ""
    return True, "", (stu_id, name, comment)


def parse_student_import_text(text: str) -> List[Tuple[int, List[str]]]:
    """
    Split import text into (line_no, cells) rows.

    Supports CSV (comma) and ``学号,姓名[,备注]`` / tab-separated lines.
    """
    if text is None:
        return []
    raw = str(text).replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not raw.strip():
        return []
    first_line = next((ln for ln in raw.split("\n") if ln.strip()), "")
    if "\t" in first_line and "," not in first_line:
        delimiter = "\t"
    elif ";" in first_line and "," not in first_line:
        delimiter = ";"
    else:
        delimiter = ","
    reader = csv.reader(io.StringIO(raw), delimiter=delimiter)
    rows: List[Tuple[int, List[str]]] = []
    for idx, row in enumerate(reader, start=1):
        rows.append((idx, list(row)))
    return rows


def batch_import_students(
    data: AppData,
    text: str,
    created_by: str = "",
) -> Tuple[int, int, List[str], List[Student]]:
    """
    Batch-import students from multi-line CSV/text.

    Each data row: ``学号,姓名[,备注]``. Optional header ``id,name,comment`` is skipped.

    Returns (success_count, fail_count, messages, added_students).
    Continues on per-row errors without raising.
    """
    rows = parse_student_import_text(text)
    if not rows:
        return 0, 0, ["导入内容为空"], []

    ok_count = 0
    fail_count = 0
    messages: List[str] = []
    added: List[Student] = []
    owner = (created_by or "").strip()

    for line_no, cells in rows:
        parsed_ok, parse_msg, triple = _parse_import_row(cells, line_no)
        if not parsed_ok:
            if "跳过" in parse_msg:
                messages.append(parse_msg)
                continue
            fail_count += 1
            messages.append(parse_msg)
            continue
        assert triple is not None
        stu_id, name, comment = triple
        ok, msg, student = add_student(data, stu_id, name, comment, created_by=owner)
        if ok and student is not None:
            ok_count += 1
            added.append(student)
            messages.append("第{0}行：{1}".format(line_no, msg))
        else:
            fail_count += 1
            messages.append("第{0}行：{1}".format(line_no, msg))

    return ok_count, fail_count, messages, added


def batch_import_students_from_file(
    data: AppData,
    path: str,
    created_by: str = "",
) -> Tuple[int, int, List[str], List[Student]]:
    """Load a UTF-8 text/CSV file and batch-import students."""
    if not is_non_empty(path):
        return 0, 1, ["文件路径不能为空"], []
    try:
        with open(path.strip(), "r", encoding="utf-8-sig") as fh:
            text = fh.read()
    except OSError as exc:
        return 0, 1, ["读取文件失败：{0}".format(exc)], []
    return batch_import_students(data, text, created_by=created_by)
