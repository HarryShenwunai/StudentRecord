"""Learning-situation statistics service."""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from models import AppData, DefectModule, HomeWorkRecord, Student
from services.defect_service import filter_defects
from services.homework_service import filter_homeworks
from services.student_service import find_student_by_id, search_students_by_name
from utils import is_non_empty


def average_accuracy(homeworks: List[HomeWorkRecord]) -> Optional[float]:
    """Compute average accuracy; None if no records."""
    if not homeworks:
        return None
    total = sum(float(h.accuracy) for h in homeworks)
    return total / len(homeworks)


def most_frequent_module(defects: List[DefectModule]) -> Optional[Tuple[str, int]]:
    """
    Return (module_name, occurrence_count) for the most frequent weak module.

    Occurrence is counted by number of defect records; if tied, the module with
    higher total freq wins; then alphabetical for stability.
    """
    if not defects:
        return None

    by_name = Counter(d.module_name for d in defects)
    freq_sum: Dict[str, int] = {}
    for d in defects:
        freq_sum[d.module_name] = freq_sum.get(d.module_name, 0) + int(d.freq)

    # Prefer higher record count, then higher summed freq, then name
    best = max(
        by_name.keys(),
        key=lambda name: (by_name[name], freq_sum.get(name, 0), name),
    )
    return best, by_name[best]


def top_weak_module_by_freq(defects: List[DefectModule]) -> Optional[Tuple[str, int]]:
    """
    Return (module_name, total_freq) where total_freq is the sum of freq fields.

    Used for summary display aligned with E2E (Division freq=3 vs Logic freq=1).
    """
    if not defects:
        return None
    totals: Dict[str, int] = {}
    for d in defects:
        totals[d.module_name] = totals.get(d.module_name, 0) + int(d.freq)
    best = max(totals.keys(), key=lambda name: (totals[name], name))
    return best, totals[best]


def resolve_students_by_name(data: AppData, name: str) -> List[Student]:
    """Find students matching a name query."""
    return search_students_by_name(data, name)


def build_student_history(
    data: AppData,
    student: Student,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    knowledge_point: Optional[str] = None,
) -> Dict[str, Any]:
    """Collect homework and defect history for one student with optional filters.

    Date range applies to homework records; knowledge keyword matches homework
    content and defect module names. Defects have no date field.
    """
    homeworks = filter_homeworks(
        data,
        stu_id=student.id,
        date_from=date_from,
        date_to=date_to,
        knowledge_point=knowledge_point,
    )
    defects = filter_defects(
        data,
        stu_id=student.id,
        knowledge_point=knowledge_point,
    )
    return {
        "student": student,
        "homeworks": homeworks,
        "defects": defects,
    }


def learning_summary(
    data: AppData,
    student: Student,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    knowledge_point: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Build a learning-situation summary for a student.

    Includes average accuracy and top weak module (by summed freq).
    """
    homeworks = filter_homeworks(
        data,
        stu_id=student.id,
        date_from=date_from,
        date_to=date_to,
        knowledge_point=knowledge_point,
    )
    defects = filter_defects(
        data,
        stu_id=student.id,
        knowledge_point=knowledge_point,
    )
    avg = average_accuracy(homeworks)
    top = top_weak_module_by_freq(defects)
    return {
        "student": student,
        "homework_count": len(homeworks),
        "defect_count": len(defects),
        "average_accuracy": avg,
        "top_weak_module": top[0] if top else None,
        "top_weak_freq": top[1] if top else None,
        "homeworks": homeworks,
        "defects": defects,
    }


def summary_by_name(
    data: AppData,
    name: str,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    knowledge_point: Optional[str] = None,
) -> Tuple[bool, str, List[Dict[str, Any]]]:
    """Resolve students by name and return summaries. Supports filters."""
    if not is_non_empty(name):
        return False, "姓名不能为空", []
    students = resolve_students_by_name(data, name)
    if not students:
        # also allow exact id lookup
        by_id = find_student_by_id(data, name.strip())
        if by_id is not None:
            students = [by_id]
    if not students:
        return False, "未找到学生：{0}".format(name.strip()), []
    summaries = [
        learning_summary(
            data,
            s,
            date_from=date_from,
            date_to=date_to,
            knowledge_point=knowledge_point,
        )
        for s in students
    ]
    return True, "ok", summaries
