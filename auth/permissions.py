"""Permission codes and role default templates."""

from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

VALID_ROLES = ("admin", "teacher", "parent")

ROLE_LABELS = {
    "admin": "管理员",
    "teacher": "教师",
    "parent": "家长",
}

# Fine-grained permission codes (whitelist).
ALL_PERMISSIONS: Tuple[str, ...] = (
    "students.read",
    "students.write",
    "students.edit",
    "students.import",
    "homework.write",
    "defects.write",
    "knowledge.write",
    "wrong_notebook.read",
    "wrong_notebook.write",
    "history.read",
    "summary.read",
    "summary.export",
    "users.manage",
    "data.sync",
    "diagnosis.read",
    "diagnosis.review",
    "intervention.read",
    "intervention.write",
    "mastery.override.propose",
    "mastery.override.approve",
    "jobs.manage",
)

# Legacy codes mapped onto current whitelist (e.g. stored user rows).
LEGACY_PERM_ALIASES: Dict[str, str] = {
    "trend.read": "summary.read",
}

PERMISSION_LABELS: Dict[str, str] = {
    "students.read": "学生",
    "students.write": "新增学生",
    "students.edit": "编辑学生档案",
    "students.import": "批量导入学生",
    "homework.write": "记作业",
    "defects.write": "记录知识缺漏",
    "knowledge.write": "管理知识点目录",
    "wrong_notebook.read": "查看错题本",
    "wrong_notebook.write": "管理错题本",
    "history.read": "学习情况",
    "summary.read": "学习总结",
    "summary.export": "导出总结",
    "users.manage": "用户与权限管理",
    "data.sync": "数据备份与恢复",
    "diagnosis.read": "诊断查看",
    "diagnosis.review": "诊断审核",
    "intervention.read": "干预查看",
    "intervention.write": "编辑干预",
    "mastery.override.propose": "提出掌握度修正",
    "mastery.override.approve": "审批掌握度修正",
    "jobs.manage": "队列任务与重试",
}

PERMISSION_GROUPS: List[Tuple[str, Sequence[str]]] = [
    ("学生", ("students.read", "students.write", "students.edit", "students.import")),
    (
        "作业与缺漏",
        (
            "homework.write",
            "defects.write",
            "knowledge.write",
            "wrong_notebook.read",
            "wrong_notebook.write",
        ),
    ),
    ("查询与统计", ("history.read", "summary.read", "summary.export")),
    ("系统", ("users.manage", "data.sync")),
    ("诊断与干预", ("diagnosis.read", "diagnosis.review", "intervention.read", "intervention.write")),
    ("掌握度修正", ("mastery.override.propose", "mastery.override.approve")),
    ("队列任务", ("jobs.manage",)),
]

ROLE_DEFAULTS: Dict[str, Tuple[str, ...]] = {
    "admin": ALL_PERMISSIONS,
    "teacher": (
        "students.read",
        "students.write",
        "students.import",
        "homework.write",
        "defects.write",
        "knowledge.write",
        "wrong_notebook.read",
        "wrong_notebook.write",
        "history.read",
        "summary.read",
        "summary.export",
        "diagnosis.read",
        "diagnosis.review",
        "intervention.read",
        "intervention.write",
        "mastery.override.propose",
    ),
    "parent": (
        "students.read",
        "wrong_notebook.read",
        "history.read",
        "summary.read",
        "diagnosis.read",
        "intervention.read",
    ),
}

# Parent may never hold write / admin permissions even if checked in UI.
PARENT_FORBIDDEN: Tuple[str, ...] = (
    "students.write",
    "students.edit",
    "students.import",
    "homework.write",
    "defects.write",
    "knowledge.write",
    "wrong_notebook.write",
    "summary.export",
    "users.manage",
    "data.sync",
    "diagnosis.review",
    "intervention.write",
    "mastery.override.propose",
    "mastery.override.approve",
    "jobs.manage",
)


def defaults_for_role(role: str) -> List[str]:
    """Return a mutable list of default permission codes for a role."""
    return list(ROLE_DEFAULTS.get(role, ()))


def sanitize_permissions(role: str, perms: Sequence[str]) -> List[str]:
    """Keep whitelist codes; strip forbidden ones for parents; unique preserve order.

    Legacy codes (e.g. ``trend.read``) are rewritten via ``LEGACY_PERM_ALIASES``.
    """
    seen = set()
    out: List[str] = []
    forbidden = set(PARENT_FORBIDDEN) if role == "parent" else set()
    for code in perms:
        code = (code or "").strip()
        code = LEGACY_PERM_ALIASES.get(code, code)
        if code not in ALL_PERMISSIONS:
            continue
        if code in forbidden:
            continue
        if code in seen:
            continue
        seen.add(code)
        out.append(code)
    return out
