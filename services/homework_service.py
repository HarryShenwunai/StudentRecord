"""Homework record service."""

from __future__ import annotations

from typing import List, Optional, Tuple

from i18n.msg import Msg
from models import AppData, HomeWorkRecord
from services import knowledge_point_service
from services.student_service import find_student_by_id
from utils import generate_id, is_non_empty, parse_accuracy, parse_date, require_non_empty


def _msg_from_date_error(err: str) -> Msg:
    text = err or ""
    if "格式" in text:
        return Msg("svc.date_invalid")
    return Msg("svc.date_required")


def _msg_from_accuracy_error(err: str) -> Msg:
    text = err or ""
    if "必须在" in text or "0~1" in text:
        return Msg("svc.accuracy_range")
    return Msg("svc.accuracy_invalid")


def add_homework(
    data: AppData,
    stu_id: str,
    date: str,
    content: str,
    accuracy,
    performance: str = "",
    record_id: Optional[str] = None,
    module_name: str = "",
) -> Tuple[bool, Msg, Optional[HomeWorkRecord]]:
    """
    Add a homework record for an existing student.

    Validates: student exists, non-empty module_name/date, accuracy in [0, 1]
    (decimal or fraction like ``1/2``). Content/scope is optional.
    Ensures the module name is registered in the knowledge-point catalog.
    Returns (success, message, record_or_none).
    """
    ok, err = require_non_empty(stu_id, "学号")
    if not ok:
        return False, Msg("svc.stu_id_required"), None
    stu_id = stu_id.strip()

    if find_student_by_id(data, stu_id) is None:
        return False, Msg("svc.stu_id_missing", {"id": stu_id}), None

    ok, parsed_date, err = parse_date(date)
    if not ok or parsed_date is None:
        return False, _msg_from_date_error(err), None

    ok, err, canonical_name = knowledge_point_service.resolve_module_name(
        data, module_name
    )
    if not ok:
        return False, Msg("svc.module_required"), None

    ok_acc, acc, err = parse_accuracy(accuracy)
    if not ok_acc or acc is None:
        return False, _msg_from_accuracy_error(err or ""), None

    record = HomeWorkRecord(
        id=record_id or generate_id("HW"),
        stu_id=stu_id,
        date=parsed_date,
        content=(content or "").strip(),
        accuracy=acc,
        performance=(performance or "").strip(),
        module_name=canonical_name,
    )
    data.homeworks.append(record)
    return True, Msg("svc.homework_added", {"id": record.id}), record


def find_homework_by_id(data: AppData, record_id: str) -> Optional[HomeWorkRecord]:
    """Return homework record by id, or None."""
    if not is_non_empty(record_id):
        return None
    target = record_id.strip()
    for record in data.homeworks:
        if record.id == target:
            return record
    return None


def update_homework(
    data: AppData,
    record_id: str,
    date: str,
    content: str,
    accuracy,
    performance: str = "",
    module_name: str = "",
) -> Tuple[bool, Msg, Optional[HomeWorkRecord]]:
    """
    Update an existing homework record.

    Student id is not changed. Module name is required (resolved via catalog).
    Content may be empty. Returns (success, message, record_or_none).
    """
    ok, err = require_non_empty(record_id, "作业记录编号")
    if not ok:
        return False, Msg("svc.homework_id_required"), None
    record = find_homework_by_id(data, record_id.strip())
    if record is None:
        return False, Msg("svc.homework_missing", {"id": record_id.strip()}), None

    ok, parsed_date, err = parse_date(date)
    if not ok or parsed_date is None:
        return False, _msg_from_date_error(err), None

    ok, err, canonical_name = knowledge_point_service.resolve_module_name(
        data, module_name
    )
    if not ok:
        return False, Msg("svc.module_required"), None

    ok_acc, acc, err = parse_accuracy(accuracy)
    if not ok_acc or acc is None:
        return False, _msg_from_accuracy_error(err or ""), None

    record.date = parsed_date
    record.content = (content or "").strip()
    record.accuracy = acc
    record.performance = (performance or "").strip()
    record.module_name = canonical_name
    return True, Msg("svc.homework_updated", {"id": record.id}), record


def delete_homework(data: AppData, record_id: str) -> Tuple[bool, Msg]:
    """Delete a homework record by id. Returns (success, message)."""
    ok, err = require_non_empty(record_id, "作业记录编号")
    if not ok:
        return False, Msg("svc.homework_id_required")
    target = record_id.strip()
    before = len(data.homeworks)
    data.homeworks = [h for h in data.homeworks if h.id != target]
    if len(data.homeworks) == before:
        return False, Msg("svc.homework_missing", {"id": target})
    return True, Msg("svc.homework_deleted", {"id": target})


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
    """Filter homework by student, optional date range, and knowledge keyword.

    Knowledge filter prefers ``module_name``; also matches ``content`` so older
    records without module_name remain findable.
    """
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

        def _matches(h: HomeWorkRecord) -> bool:
            if needle in (h.module_name or "").lower():
                return True
            return needle in (h.content or "").lower()

        results = [h for h in results if _matches(h)]
    return results
