"""Learning-situation statistics service."""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from models import AppData, DefectModule, HomeWorkRecord, Student, progress_label
from services.defect_service import filter_defects
from services.homework_service import filter_homeworks
from services.student_service import resolve_students_by_name_or_id
from utils import format_accuracy_delta_pct, format_accuracy_pct, is_non_empty

# Minimum peers with homework before cohort bands are shown.
COHORT_MIN_SAMPLE = 3
# Weak-module Top-K default.
WEAK_TOP_K = 3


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


def progress_distribution(defects: List[DefectModule]) -> Dict[str, int]:
    """Count defects by progress: Not started / Improving / Mastered."""
    counts = {"Not started": 0, "Improving": 0, "Mastered": 0}
    for d in defects:
        key = d.progress if d.progress in counts else "Not started"
        counts[key] += 1
    return counts


def mastery_rate(defects: List[DefectModule]) -> Optional[float]:
    """Share of defects marked Mastered; None if no defects."""
    if not defects:
        return None
    mastered = sum(1 for d in defects if d.progress == "Mastered")
    return mastered / len(defects)


def module_accuracy_breakdown(
    homeworks: List[HomeWorkRecord],
) -> List[Dict[str, Any]]:
    """Per-module average accuracy from homework records (named modules only)."""
    buckets: Dict[str, List[float]] = {}
    for h in homeworks:
        name = (h.module_name or "").strip()
        if not name:
            continue
        buckets.setdefault(name, []).append(float(h.accuracy))
    rows: List[Dict[str, Any]] = []
    for name in sorted(buckets.keys()):
        vals = buckets[name]
        rows.append(
            {
                "module_name": name,
                "count": len(vals),
                "average_accuracy": sum(vals) / len(vals),
            }
        )
    rows.sort(key=lambda r: (r["average_accuracy"], r["module_name"]))
    return rows


def weak_modules_top_k(
    defects: List[DefectModule],
    k: int = WEAK_TOP_K,
) -> List[Dict[str, Any]]:
    """Top-K weak modules by summed freq (descending)."""
    if k < 1:
        k = WEAK_TOP_K
    totals: Dict[str, int] = {}
    for d in defects:
        name = (d.module_name or "").strip() or "(未命名)"
        totals[name] = totals.get(name, 0) + int(d.freq)
    ordered = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    return [
        {"module_name": name, "total_freq": freq}
        for name, freq in ordered[:k]
    ]


def accuracy_series(homeworks: List[HomeWorkRecord]) -> List[Dict[str, Any]]:
    """Chronological accuracy points for charts: date, accuracy, content, module."""
    ordered = _sort_homeworks_chronological(homeworks)
    return [
        {
            "date": h.date,
            "accuracy": float(h.accuracy),
            "content": h.content or "",
            "module_name": h.module_name or "",
            "id": h.id,
        }
        for h in ordered
    ]


def build_attention_tags(
    defects: List[DefectModule],
    average_acc: Optional[float],
    cohort: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """Personal risk / opportunity tags for RTI-style triage."""
    tags: List[str] = []
    dist = progress_distribution(defects)
    high_freq_stuck = [
        d
        for d in defects
        if d.progress == "Not started" and int(d.freq) >= 3
    ]
    improving = [d for d in defects if d.progress == "Improving"]

    if high_freq_stuck:
        tags.append("高频未开始")
    if improving:
        tags.append("改进中可推进")
    if average_acc is not None and average_acc < 0.6:
        tags.append("正确率偏低")
    if defects and dist["Mastered"] == 0 and dist["Not started"] > 0:
        tags.append("掌握停滞")

    if cohort:
        band = cohort.get("cohort_band")
        if cohort.get("cohort_status") == "ok" and band == "后25%":
            tags.append("年级后段")
        delta = cohort.get("vs_cohort_delta")
        if (
            cohort.get("cohort_status") == "ok"
            and isinstance(delta, (int, float))
            and delta < -0.1
        ):
            tags.append("低于年级均值")

    if not tags and average_acc is not None and average_acc >= 0.85:
        tags.append("表现稳定")
    return tags


def build_strategy_hints(tags: List[str], defects: List[DefectModule]) -> List[str]:
    """Short formative / mastery / ZPD strategy prompts from tags."""
    hints: List[str] = []
    tag_set = set(tags)
    if "高频未开始" in tag_set:
        hints.append("形成性反馈：优先对高频未开始知识点安排小步诊断与即时纠正。")
    if "改进中可推进" in tag_set:
        improving_names = sorted(
            {d.module_name for d in defects if d.progress == "Improving"}
        )
        if improving_names:
            hints.append(
                "最近发展区：优先推进「改进中」主题（{0}），巩固后再拓新。".format(
                    "、".join(improving_names[:3])
                )
            )
        else:
            hints.append("最近发展区：优先巩固「改进中」主题，避免过早切换难点。")
    if "掌握停滞" in tag_set or "正确率偏低" in tag_set:
        hints.append("掌握学习：对未掌握模块安排补测，达到掌握标准后再进入下一单元。")
    if "年级后段" in tag_set or "低于年级均值" in tag_set:
        hints.append("分层干预：相对同年级位置偏弱，建议纳入关注名单并缩短复盘周期。")
    if "表现稳定" in tag_set and not hints:
        hints.append("保持现有练习节奏，可适当提高挑战难度。")
    if not hints:
        hints.append("继续按作业与缺漏记录做过程性观察。")
    return hints


def _student_mean_accuracy(
    data: AppData,
    student: Student,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    knowledge_point: Optional[str] = None,
) -> Optional[float]:
    homeworks = filter_homeworks(
        data,
        stu_id=student.id,
        date_from=date_from,
        date_to=date_to,
        knowledge_point=knowledge_point,
    )
    return average_accuracy(homeworks)


def grade_cohort_compare(
    data: AppData,
    student: Student,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    knowledge_point: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Anonymous same-grade cohort stats for student ``S``.

    Uses full-grade peers (not parent-scoped). Peers without homework are
    excluded from the mean. Sample size < COHORT_MIN_SAMPLE → insufficient.
    """
    grade = (getattr(student, "grade", None) or "").strip()
    personal = _student_mean_accuracy(
        data, student, date_from=date_from, date_to=date_to, knowledge_point=knowledge_point
    )
    base: Dict[str, Any] = {
        "grade": grade,
        "cohort_status": "no_grade",
        "cohort_message": "未设置年级，暂不作同年级对比",
        "cohort_size": 0,
        "cohort_avg_accuracy": None,
        "vs_cohort_delta": None,
        "cohort_band": None,
        "cohort_attention_count": 0,
        "cohort_attention_ratio": None,
        "personal_accuracy": personal,
    }
    if not grade:
        return base

    peers = [
        s
        for s in data.students
        if (getattr(s, "grade", None) or "").strip() == grade
    ]
    peer_avgs: List[Tuple[str, float]] = []
    for peer in peers:
        avg = _student_mean_accuracy(
            data,
            peer,
            date_from=date_from,
            date_to=date_to,
            knowledge_point=knowledge_point,
        )
        if avg is not None:
            peer_avgs.append((peer.id, avg))

    base["cohort_size"] = len(peer_avgs)
    if len(peer_avgs) < COHORT_MIN_SAMPLE:
        base["cohort_status"] = "insufficient"
        base["cohort_message"] = "样本不足，暂不作对比（同年级有效人数至少 {0}）".format(
            COHORT_MIN_SAMPLE
        )
        return base

    cohort_avg = sum(a for _, a in peer_avgs) / len(peer_avgs)
    base["cohort_status"] = "ok"
    base["cohort_message"] = ""
    base["cohort_avg_accuracy"] = cohort_avg

    if personal is None:
        base["cohort_message"] = "该生暂无作业数据，仅展示年级均值"
        return base

    base["vs_cohort_delta"] = personal - cohort_avg

    # Quartile band by personal mean among peers with homework.
    ranked = sorted(peer_avgs, key=lambda kv: kv[1], reverse=True)
    n = len(ranked)
    rank_index = next(
        (i for i, (sid, _) in enumerate(ranked) if sid == student.id),
        None,
    )
    if rank_index is None:
        base["cohort_band"] = None
    else:
        # Top 25% / middle / bottom 25% by rank position (0 = highest).
        pct_from_top = rank_index / max(n - 1, 1) if n > 1 else 0.0
        if pct_from_top <= 0.25:
            band = "前25%"
        elif pct_from_top >= 0.75:
            band = "后25%"
        else:
            band = "中间"
        base["cohort_band"] = band

    # Optional: share of grade peers flagged for attention (anonymous count).
    attention_count = 0
    for peer in peers:
        peer_defects = filter_defects(data, stu_id=peer.id)
        peer_avg = _student_mean_accuracy(data, peer)
        tags = build_attention_tags(peer_defects, peer_avg, cohort=None)
        risk = {"高频未开始", "正确率偏低", "掌握停滞", "低于年级均值", "年级后段"}
        if risk.intersection(tags):
            attention_count += 1
    base["cohort_attention_count"] = attention_count
    if peers:
        base["cohort_attention_ratio"] = attention_count / len(peers)
    return base


def resolve_students_by_name(data: AppData, name: str) -> List[Student]:
    """Find students matching a name query (or exact id)."""
    return resolve_students_by_name_or_id(data, name)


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
    n: int = 3,
) -> Dict[str, Any]:
    """
    Build a learning-situation summary for a student.

    Includes average accuracy, mastery, weak Top-K, attention tags,
    strategy hints, accuracy series, grade cohort compare, and
    accuracy trend over the latest ``n`` filtered homeworks.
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
    dist = progress_distribution(defects)
    cohort = grade_cohort_compare(
        data,
        student,
        date_from=date_from,
        date_to=date_to,
        knowledge_point=knowledge_point,
    )
    tags = build_attention_tags(defects, avg, cohort=cohort)
    hints = build_strategy_hints(tags, defects)
    series = accuracy_series(homeworks)

    return {
        "student": student,
        "homework_count": len(homeworks),
        "defect_count": len(defects),
        "average_accuracy": avg,
        "top_weak_module": top[0] if top else None,
        "top_weak_freq": top[1] if top else None,
        "homeworks": homeworks,
        "defects": defects,
        "trend": homework_accuracy_trend(homeworks, n=n),
        "mastery_rate": mastery_rate(defects),
        "progress_distribution": dist,
        "progress_distribution_labels": {
            k: progress_label(k) for k in ("Not started", "Improving", "Mastered")
        },
        "module_accuracy": module_accuracy_breakdown(homeworks),
        "weak_top_k": weak_modules_top_k(defects, k=WEAK_TOP_K),
        "attention_tags": tags,
        "strategy_hints": hints,
        "accuracy_series": series,
        "cohort": cohort,
        "needs_attention": bool(
            set(tags).intersection(
                {
                    "高频未开始",
                    "正确率偏低",
                    "掌握停滞",
                    "年级后段",
                    "低于年级均值",
                }
            )
        ),
    }


def summary_by_name(
    data: AppData,
    name: str,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    knowledge_point: Optional[str] = None,
    n: int = 3,
) -> Tuple[bool, str, List[Dict[str, Any]]]:
    """Resolve students by name/id and return summaries. Supports filters."""
    if not is_non_empty(name):
        return False, "姓名不能为空", []
    students = resolve_students_by_name(data, name)
    if not students:
        return False, "未找到学生：{0}".format(name.strip()), []
    summaries = [
        learning_summary(
            data,
            s,
            date_from=date_from,
            date_to=date_to,
            knowledge_point=knowledge_point,
            n=n,
        )
        for s in students
    ]
    return True, "ok", summaries


def grade_attention_list(
    data: AppData,
    grade: str = "",
) -> Dict[str, Any]:
    """
    Teacher/admin attention roster: students needing follow-up, optional grade filter.

    Returns named rows (stu_id, name, tags) — not for parent anonymous compare.
    """
    grade_filter = (grade or "").strip()
    rows: List[Dict[str, Any]] = []
    for student in data.students:
        stu_grade = (getattr(student, "grade", None) or "").strip()
        if grade_filter and stu_grade != grade_filter:
            continue
        summary = learning_summary(data, student)
        if not summary.get("needs_attention"):
            continue
        rows.append(
            {
                "student": student,
                "stu_id": student.id,
                "name": student.name,
                "grade": stu_grade or "未设置",
                "attention_tags": summary["attention_tags"],
                "average_accuracy": summary["average_accuracy"],
                "top_weak_module": summary["top_weak_module"],
            }
        )
    rows.sort(key=lambda r: (r["grade"], r["stu_id"]))
    return {
        "grade": grade_filter,
        "count": len(rows),
        "rows": rows,
    }


def _sort_homeworks_chronological(homeworks: List[HomeWorkRecord]) -> List[HomeWorkRecord]:
    """Sort homework by date ascending, then id for stability."""
    return sorted(homeworks, key=lambda h: (h.date, h.id))


def homework_accuracy_trend(
    homeworks: List[HomeWorkRecord],
    n: int = 3,
) -> Dict[str, Any]:
    """
    Compare the latest ``n`` homework accuracies (default 3).

    Returns a dict with:
    - ``records``: up to n latest homeworks (oldest → newest among the window)
    - ``accuracies``: their accuracy values
    - ``deltas``: successive differences (len = max(0, len(records)-1))
    - ``direction``: ``improving`` / ``declining`` / ``stable`` / ``insufficient``
    - ``label``: Chinese short description
    """
    if n < 1:
        n = 3
    ordered = _sort_homeworks_chronological(homeworks)
    window = ordered[-n:] if ordered else []
    accuracies = [float(h.accuracy) for h in window]
    deltas = [
        round(accuracies[i] - accuracies[i - 1], 6)
        for i in range(1, len(accuracies))
    ]

    if len(window) < 2:
        direction = "insufficient"
        label = "作业记录不足（至少需要 2 条才能比较趋势）"
    else:
        first, last = accuracies[0], accuracies[-1]
        change = round(last - first, 6)
        # tiny changes treated as stable
        if abs(change) < 1e-9:
            direction = "stable"
            label = "最近 {0} 次正确率持平（{1} → {2}）".format(
                len(window),
                format_accuracy_pct(first),
                format_accuracy_pct(last),
            )
        elif change > 0:
            direction = "improving"
            label = "最近 {0} 次正确率上升（{1} → {2}，Δ={3}）".format(
                len(window),
                format_accuracy_pct(first),
                format_accuracy_pct(last),
                format_accuracy_delta_pct(change),
            )
        else:
            direction = "declining"
            label = "最近 {0} 次正确率下降（{1} → {2}，Δ={3}）".format(
                len(window),
                format_accuracy_pct(first),
                format_accuracy_pct(last),
                format_accuracy_delta_pct(change),
            )

    return {
        "records": window,
        "accuracies": accuracies,
        "deltas": deltas,
        "direction": direction,
        "label": label,
        "count": len(window),
        "window_n": n,
    }


def trend_by_name(
    data: AppData,
    name: str,
    n: int = 3,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    knowledge_point: Optional[str] = None,
) -> Tuple[bool, str, List[Dict[str, Any]]]:
    """Resolve students by name/id and return latest-n homework trends.

    Prefer ``summary_by_name`` / ``learning_summary`` (trend is included).
    This helper remains for CLI/tests; filters match the summary path.
    """
    ok, msg, summaries = summary_by_name(
        data,
        name,
        date_from=date_from,
        date_to=date_to,
        knowledge_point=knowledge_point,
        n=n,
    )
    if not ok:
        return ok, msg, []
    results = [{"student": s["student"], "trend": s["trend"]} for s in summaries]
    return True, "ok", results
