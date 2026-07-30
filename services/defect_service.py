"""Knowledge-gap (defect module) service."""

from __future__ import annotations

from typing import List, Optional, Tuple

from models import (
    PROGRESS_DISPLAY,
    VALID_PROGRESS,
    AppData,
    DefectModule,
    normalize_progress,
)
from services import knowledge_point_service
from services.student_service import find_student_by_id
from utils import generate_id, is_non_empty, require_non_empty


def add_defect(
    data: AppData,
    stu_id: str,
    module_name: str,
    reason: str,
    freq: int,
    suggestion: str = "",
    progress: str = "Not started",
    record_id: Optional[str] = None,
) -> Tuple[bool, str, Optional[DefectModule]]:
    """
    Add a knowledge-gap record for an existing student.

    Validates: student exists, module name required, freq >= 0, progress enum.
    Accepts English or Chinese progress labels; stores English enum values.
    Ensures the module name is registered in the knowledge-point catalog.
    Returns (success, message, record_or_none).
    """
    ok, err = require_non_empty(stu_id, "学号")
    if not ok:
        return False, err, None
    stu_id = stu_id.strip()

    if find_student_by_id(data, stu_id) is None:
        return False, "学号不存在：{0}".format(stu_id), None

    ok, err, canonical_name = knowledge_point_service.resolve_module_name(
        data, module_name
    )
    if not ok:
        return False, err, None

    try:
        frequency = int(freq)
    except (TypeError, ValueError):
        return False, "错误频次格式无效", None
    if frequency < 0:
        return False, "错误频次不能为负数", None

    progress_value = normalize_progress(progress if progress is not None else "Not started")
    if progress_value not in VALID_PROGRESS:
        chinese_opts = " / ".join(PROGRESS_DISPLAY[p] for p in VALID_PROGRESS)
        return False, "进度必须是：{0}".format(chinese_opts), None

    record = DefectModule(
        id=record_id or generate_id("DF"),
        stu_id=stu_id,
        module_name=canonical_name,
        reason=(reason or "").strip(),
        freq=frequency,
        suggestion=(suggestion or "").strip(),
        progress=progress_value,
    )
    data.defects.append(record)
    return True, "已记录知识缺漏 {0}".format(record.id), record


def find_defect_by_id(data: AppData, record_id: str) -> Optional[DefectModule]:
    """Return defect record by id, or None."""
    if not is_non_empty(record_id):
        return None
    target = record_id.strip()
    for record in data.defects:
        if record.id == target:
            return record
    return None


def update_defect(
    data: AppData,
    record_id: str,
    module_name: str,
    reason: str,
    freq: int,
    suggestion: str = "",
    progress: str = "Not started",
) -> Tuple[bool, str, Optional[DefectModule]]:
    """
    Update an existing defect record.

    Student id is not changed. Module name is required (resolved via catalog).
    Returns (success, message, record_or_none).
    """
    ok, err = require_non_empty(record_id, "缺漏记录编号")
    if not ok:
        return False, err, None
    record = find_defect_by_id(data, record_id.strip())
    if record is None:
        return False, "缺漏记录不存在：{0}".format(record_id.strip()), None

    ok, err, canonical_name = knowledge_point_service.resolve_module_name(
        data, module_name
    )
    if not ok:
        return False, err, None

    try:
        frequency = int(freq)
    except (TypeError, ValueError):
        return False, "错误频次格式无效", None
    if frequency < 0:
        return False, "错误频次不能为负数", None

    progress_value = normalize_progress(progress if progress is not None else "Not started")
    if progress_value not in VALID_PROGRESS:
        chinese_opts = " / ".join(PROGRESS_DISPLAY[p] for p in VALID_PROGRESS)
        return False, "进度必须是：{0}".format(chinese_opts), None

    record.module_name = canonical_name
    record.reason = (reason or "").strip()
    record.freq = frequency
    record.suggestion = (suggestion or "").strip()
    record.progress = progress_value
    return True, "已更新知识缺漏 {0}".format(record.id), record


def delete_defect(data: AppData, record_id: str) -> Tuple[bool, str]:
    """Delete a defect record by id. Returns (success, message)."""
    ok, err = require_non_empty(record_id, "缺漏记录编号")
    if not ok:
        return False, err
    target = record_id.strip()
    before = len(data.defects)
    data.defects = [d for d in data.defects if d.id != target]
    if len(data.defects) == before:
        return False, "缺漏记录不存在：{0}".format(target)
    return True, "已删除知识缺漏 {0}".format(target)


def list_defects_for_student(data: AppData, stu_id: str) -> List[DefectModule]:
    """Return defect records for a student id."""
    if not is_non_empty(stu_id):
        return []
    target = stu_id.strip()
    return [d for d in data.defects if d.stu_id == target]


def filter_defects(
    data: AppData,
    stu_id: Optional[str] = None,
    knowledge_point: Optional[str] = None,
) -> List[DefectModule]:
    """Filter defects by student and optional knowledge-point substring."""
    results = list(data.defects)
    if is_non_empty(stu_id):
        sid = stu_id.strip()
        results = [d for d in results if d.stu_id == sid]
    if is_non_empty(knowledge_point):
        needle = knowledge_point.strip().lower()
        results = [d for d in results if needle in d.module_name.lower()]
    return results
