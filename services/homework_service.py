"""Homework record service."""

from __future__ import annotations

from typing import List, Optional, Tuple

from models import AppData, HomeWorkRecord
from services.student_service import find_student_by_id
from utils import generate_id, is_non_empty, parse_date, require_non_empty


def add_homework(
    data: AppData,
    stu_id: str,
    date: str,
    content: str,
    accuracy: float,
    performance: str = "",
    record_id: Optional[str] = None,
) -> Tuple[bool, str, Optional[HomeWorkRecord]]:
    """
    Add a homework record for an existing student.

    Validates: student exists, non-empty content/date, accuracy in [0, 1].
    Returns (success, message, record_or_none).
    """
    ok, err = require_non_empty(stu_id, "学号")
    if not ok:
        return False, err, None
    stu_id = stu_id.strip()

    if find_student_by_id(data, stu_id) is None:
        return False, "学号不存在：{0}".format(stu_id), None

    ok, parsed_date, err = parse_date(date)
    if not ok or parsed_date is None:
        return False, err, None

    ok, err = require_non_empty(content, "作业内容")
    if not ok:
        return False, err, None

    try:
        acc = float(accuracy)
    except (TypeError, ValueError):
        return False, "正确率格式无效", None
    if acc < 0.0 or acc > 1.0:
        return False, "正确率必须在 0~1 之间", None

    record = HomeWorkRecord(
        id=record_id or generate_id("HW"),
        stu_id=stu_id,
        date=parsed_date,
        content=content.strip(),
        accuracy=acc,
        performance=(performance or "").strip(),
    )
    data.homeworks.append(record)
    return True, "已录入作业记录 {0}".format(record.id), record


def list_homeworks_for_student(data: AppData, stu_id: str) -> List[HomeWorkRecord]:
    """Return homework records for a student id."""
    if not is_non_empty(stu_id):
        return []
    target = stu_id.strip()
    return [h for h in data.homeworks if h.stu_id == target]


def filter_homeworks(
    data: AppData,
    stu_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    knowledge_point: Optional[str] = None,
) -> List[HomeWorkRecord]:
    """Filter homework by student, optional date range, and content keyword."""
    results = list(data.homeworks)
    if is_non_empty(stu_id):
        sid = stu_id.strip()
        results = [h for h in results if h.stu_id == sid]
    if is_non_empty(date_from):
        results = [h for h in results if h.date >= date_from.strip()]
    if is_non_empty(date_to):
        results = [h for h in results if h.date <= date_to.strip()]
    if is_non_empty(knowledge_point):
        needle = knowledge_point.strip().lower()
        results = [h for h in results if needle in (h.content or "").lower()]
    return results
