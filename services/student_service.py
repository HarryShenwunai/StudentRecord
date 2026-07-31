"""Student management service."""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import List, Optional, Tuple

from models import AppData, Student
from utils import generate_id, is_non_empty, now_str, parse_date, require_non_empty


# Whitelist short labels for grade cohort compare. Empty = unset (no compare).
VALID_GRADES = (
    "一年级",
    "二年级",
    "三年级",
    "四年级",
    "五年级",
    "六年级",
    "初一",
    "初二",
    "初三",
    "高一",
    "高二",
    "高三",
)

VALID_GENDERS = ("男", "女", "未填")


def normalize_grade(raw: Optional[str]) -> Tuple[bool, str, str]:
    """
    Normalize grade to whitelist label or empty.

    Returns (ok, normalized_or_empty, error_message).
    Empty input is allowed (student excluded from cohort compare).
    """
    text = (raw or "").strip()
    if not text:
        return True, "", ""
    if text in VALID_GRADES:
        return True, text, ""
    return False, "", "年级须为白名单短标签（如一年级…六年级、初一…初三、高一…高三）"


def normalize_gender(raw: Optional[str]) -> Tuple[bool, str, str]:
    """Normalize gender to 男/女/未填 or empty. Returns (ok, value, error)."""
    text = (raw or "").strip()
    if not text:
        return True, "", ""
    if text in VALID_GENDERS:
        return True, text, ""
    return False, "", "性别仅支持：男 / 女 / 未填"


def normalize_birth_date(raw: Optional[str]) -> Tuple[bool, str, str]:
    """Normalize optional ISO birth date. Empty allowed. Returns (ok, value, error)."""
    text = (raw or "").strip()
    if not text:
        return True, "", ""
    ok, value, err = parse_date(text)
    if not ok or value is None:
        return False, "", err or "生日格式应为年-月-日（例如 2015-03-01）"
    return True, value, ""


def age_from_birth_date(
    birth_date: str,
    as_of: Optional[datetime] = None,
) -> Optional[int]:
    """Derive integer age from ISO birth_date; None if unset or invalid."""
    text = (birth_date or "").strip()
    if not text:
        return None
    try:
        born = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None
    today = (as_of or datetime.now()).date()
    years = today.year - born.year
    if (today.month, today.day) < (born.month, born.day):
        years -= 1
    if years < 0:
        return None
    return years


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
    grade: str = "",
    birth_date: str = "",
    gender: str = "",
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

    ok_g, grade_n, err_g = normalize_grade(grade)
    if not ok_g:
        return False, err_g, None
    ok_b, birth_n, err_b = normalize_birth_date(birth_date)
    if not ok_b:
        return False, err_b, None
    ok_gen, gender_n, err_gen = normalize_gender(gender)
    if not ok_gen:
        return False, err_gen, None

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
        grade=grade_n,
        birth_date=birth_n,
        gender=gender_n,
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


def resolve_students_by_name_or_id(data: AppData, query: str) -> List[Student]:
    """Resolve students by name search, falling back to exact student id."""
    if not is_non_empty(query):
        return []
    text = query.strip()
    found = list(search_students_by_name(data, text))
    by_id = find_student_by_id(data, text)
    if by_id is not None and by_id not in found:
        found.append(by_id)
    return found


def list_students(data: AppData) -> List[Student]:
    """Return all students."""
    return list(data.students)


def list_students_by_grade(data: AppData, grade: str) -> List[Student]:
    """Return students whose grade exactly matches (non-empty)."""
    target = (grade or "").strip()
    if not target:
        return []
    return [s for s in data.students if (s.grade or "").strip() == target]


def update_student(
    data: AppData,
    stu_id: str,
    name: str,
    comment: str = "",
    grade: str = "",
    birth_date: str = "",
    gender: str = "",
) -> Tuple[bool, str, Optional[Student]]:
    """
    Update a student's profile fields. Student ID cannot be changed.

    Returns (success, message, student_or_none).
    """
    ok, err = require_non_empty(stu_id, "学号")
    if not ok:
        return False, err, None
    ok, err = require_non_empty(name, "姓名")
    if not ok:
        return False, err, None

    ok_g, grade_n, err_g = normalize_grade(grade)
    if not ok_g:
        return False, err_g, None
    ok_b, birth_n, err_b = normalize_birth_date(birth_date)
    if not ok_b:
        return False, err_b, None
    ok_gen, gender_n, err_gen = normalize_gender(gender)
    if not ok_gen:
        return False, err_gen, None

    stu_id = stu_id.strip()
    student = find_student_by_id(data, stu_id)
    if student is None:
        return False, "学号不存在：{0}".format(stu_id), None

    student.name = name.strip()
    student.comment = (comment or "").strip()
    student.grade = grade_n
    student.birth_date = birth_n
    student.gender = gender_n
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
) -> Tuple[bool, str, Optional[Tuple[str, str, str, str, str, str]]]:
    """
    Parse one CSV/TSV/comma row into
    (stu_id, name, comment, grade, birth_date, gender).
    """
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
    grade = cells[3] if len(cells) >= 4 else ""
    birth_date = cells[4] if len(cells) >= 5 else ""
    gender = cells[5] if len(cells) >= 6 else ""
    return True, "", (stu_id, name, comment, grade, birth_date, gender)


def parse_student_import_text(text: str) -> List[Tuple[int, List[str]]]:
    """
    Split import text into (line_no, cells) rows.

    Supports CSV (comma) and ``学号,姓名[,备注][,年级][,生日][,性别]`` / tab-separated.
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

    Each data row: ``学号,姓名[,备注][,年级][,生日][,性别]``.
    Optional header ``id,name,...`` is skipped.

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
        parsed_ok, parse_msg, fields = _parse_import_row(cells, line_no)
        if not parsed_ok:
            if "跳过" in parse_msg:
                messages.append(parse_msg)
                continue
            fail_count += 1
            messages.append(parse_msg)
            continue
        assert fields is not None
        stu_id, name, comment, grade, birth_date, gender = fields
        ok, msg, student = add_student(
            data,
            stu_id,
            name,
            comment,
            created_by=owner,
            grade=grade,
            birth_date=birth_date,
            gender=gender,
        )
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
