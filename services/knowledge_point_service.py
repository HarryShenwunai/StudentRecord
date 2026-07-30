"""Knowledge-point / module catalog service."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from models import AppData, KnowledgePoint
from utils import generate_id, is_non_empty, now_str, require_non_empty


def _norm_name(name: str) -> str:
    """Normalize a name for duplicate comparison."""
    return name.strip().lower()


def find_by_id(data: AppData, kp_id: str) -> Optional[KnowledgePoint]:
    """Return catalog entry by id, or None."""
    if not is_non_empty(kp_id):
        return None
    target = kp_id.strip()
    for item in data.knowledge_points:
        if item.id == target:
            return item
    return None


def find_by_name(data: AppData, name: str) -> Optional[KnowledgePoint]:
    """Return catalog entry by name (case-insensitive), or None."""
    if not is_non_empty(name):
        return None
    needle = _norm_name(name)
    for item in data.knowledge_points:
        if _norm_name(item.name) == needle:
            return item
    return None


def get_parent(data: AppData, item: KnowledgePoint) -> Optional[KnowledgePoint]:
    """Return the parent entry if ``parent_id`` resolves, else None."""
    if not item or not is_non_empty(item.parent_id):
        return None
    return find_by_id(data, item.parent_id)


def display_path(data: AppData, item: KnowledgePoint) -> str:
    """Return hierarchical path like ``小学(加减) / 加减(G1)``."""
    if item is None:
        return ""
    parts: List[str] = []
    seen = set()
    current: Optional[KnowledgePoint] = item
    while current is not None:
        if current.id in seen:
            break
        seen.add(current.id)
        parts.append(current.name)
        current = get_parent(data, current)
    parts.reverse()
    return " / ".join(parts)


def indent_label(data: AppData, item: KnowledgePoint) -> str:
    """Return a display name with indentation reflecting depth."""
    depth = 0
    seen = set()
    current: Optional[KnowledgePoint] = item
    while current is not None and is_non_empty(current.parent_id):
        if current.id in seen:
            break
        seen.add(current.id)
        parent = get_parent(data, current)
        if parent is None:
            break
        depth += 1
        current = parent
    prefix = "  " * depth
    return "{0}{1}".format(prefix, item.name)


def _children_map(data: AppData) -> Dict[str, List[KnowledgePoint]]:
    """Map parent_id -> sorted children (unknown parents treated as roots later)."""
    by_parent: Dict[str, List[KnowledgePoint]] = {}
    for item in data.knowledge_points:
        key = (item.parent_id or "").strip()
        by_parent.setdefault(key, []).append(item)
    for kids in by_parent.values():
        kids.sort(key=lambda k: k.name.lower())
    return by_parent


def list_knowledge_points(data: AppData) -> List[KnowledgePoint]:
    """Return catalog entries in tree order (parents before children)."""
    by_parent = _children_map(data)
    id_set = {k.id for k in data.knowledge_points}
    ordered: List[KnowledgePoint] = []
    visited = set()

    def walk(parent_key: str) -> None:
        for child in by_parent.get(parent_key, []):
            if child.id in visited:
                continue
            visited.add(child.id)
            ordered.append(child)
            walk(child.id)

    # True roots: empty parent_id, or parent missing from catalog.
    roots = []
    for item in data.knowledge_points:
        pid = (item.parent_id or "").strip()
        if not pid or pid not in id_set:
            roots.append(item)
    roots.sort(key=lambda k: k.name.lower())

    for root in roots:
        if root.id in visited:
            continue
        visited.add(root.id)
        ordered.append(root)
        walk(root.id)

    # Any leftover (cycles) — append by name.
    leftovers = [k for k in data.knowledge_points if k.id not in visited]
    leftovers.sort(key=lambda k: k.name.lower())
    ordered.extend(leftovers)
    return ordered


def _matches_keyword(data: AppData, item: KnowledgePoint, needle: str) -> bool:
    """True if keyword matches name, category, note, or any ancestor name."""
    if needle in item.name.lower():
        return True
    if needle in (item.category or "").lower():
        return True
    if needle in (item.note or "").lower():
        return True
    seen = set()
    current: Optional[KnowledgePoint] = get_parent(data, item)
    while current is not None:
        if current.id in seen:
            break
        seen.add(current.id)
        if needle in current.name.lower():
            return True
        if needle in (current.category or "").lower():
            return True
        current = get_parent(data, current)
    return False


def search_knowledge_points(data: AppData, keyword: str) -> List[KnowledgePoint]:
    """Search catalog by name / parent path / category / note (case-insensitive).

    Empty keyword returns the full tree-ordered list.
    Searching a parent label (e.g. 「加减」) finds both the parent and its children.
    """
    items = list_knowledge_points(data)
    if not is_non_empty(keyword):
        return items
    needle = keyword.strip().lower()
    return [k for k in items if _matches_keyword(data, k, needle)]


def _resolve_parent_id(
    data: AppData,
    parent_id: str = "",
    parent_name: str = "",
) -> Tuple[bool, str, str]:
    """
    Resolve parent reference to a catalog id (or empty for root).

    Returns (ok, error_message, resolved_parent_id).
    """
    pid = (parent_id or "").strip()
    pname = (parent_name or "").strip()
    if pid:
        parent = find_by_id(data, pid)
        if parent is None:
            return False, "父级知识点不存在", ""
        return True, "", parent.id
    if pname:
        parent = find_by_name(data, pname)
        if parent is None:
            return False, "父级知识点不存在：{0}".format(pname), ""
        return True, "", parent.id
    return True, "", ""


def add_knowledge_point(
    data: AppData,
    name: str,
    category: str = "",
    note: str = "",
    record_id: Optional[str] = None,
    parent_id: str = "",
    parent_name: str = "",
) -> Tuple[bool, str, Optional[KnowledgePoint]]:
    """
    Create a new catalog entry. Rejects empty or duplicate names.

    Optional ``parent_id`` / ``parent_name`` attaches the entry under a parent
    (e.g. parent ``小学(加减)``, child ``加减(G1)``).

    Returns (success, message, record_or_none).
    """
    ok, err = require_non_empty(name, "知识点/模块名")
    if not ok:
        return False, err, None

    name = name.strip()
    category = (category or "").strip()
    note = (note or "").strip()

    existing = find_by_name(data, name)
    if existing is not None:
        return False, "知识点已存在：{0}".format(existing.name), None

    ok_p, err_p, resolved_parent = _resolve_parent_id(data, parent_id, parent_name)
    if not ok_p:
        return False, err_p, None

    item = KnowledgePoint(
        id=record_id or generate_id("KP"),
        name=name,
        category=category,
        note=note,
        create_time=now_str(),
        parent_id=resolved_parent,
    )
    data.knowledge_points.append(item)
    path = display_path(data, item)
    return True, "已新建知识点 {0}".format(path), item


def ensure_knowledge_point(
    data: AppData,
    name: str,
    category: str = "",
    note: str = "",
    parent_id: str = "",
    parent_name: str = "",
) -> Tuple[bool, str, Optional[KnowledgePoint]]:
    """
    Resolve by name or create if missing.

    Returns existing entry (message notes reuse) or newly created one.
    Parent is only applied when creating a new entry.
    """
    ok, err = require_non_empty(name, "知识点/模块名")
    if not ok:
        return False, err, None

    existing = find_by_name(data, name)
    if existing is not None:
        return True, "已使用已有知识点 {0}".format(display_path(data, existing)), existing
    return add_knowledge_point(
        data,
        name,
        category=category,
        note=note,
        parent_id=parent_id,
        parent_name=parent_name,
    )


def resolve_module_name(data: AppData, name: str) -> Tuple[bool, str, str]:
    """
    Ensure ``name`` is in the catalog and return the canonical catalog name.

    Returns (ok, error_or_empty, canonical_name).
    """
    ok, msg, item = ensure_knowledge_point(data, name)
    if not ok or item is None:
        return False, msg, ""
    return True, "", item.name


def _is_descendant(data: AppData, ancestor_id: str, candidate_id: str) -> bool:
    """True if ``candidate_id`` is ``ancestor_id`` or under it in the tree."""
    if not is_non_empty(ancestor_id) or not is_non_empty(candidate_id):
        return False
    if ancestor_id == candidate_id:
        return True
    seen = set()
    current = find_by_id(data, candidate_id)
    while current is not None and is_non_empty(current.parent_id):
        if current.id in seen:
            break
        seen.add(current.id)
        if current.parent_id == ancestor_id:
            return True
        current = find_by_id(data, current.parent_id)
    return False


def _module_name_in_use(data: AppData, name: str) -> bool:
    """True if homework or defect records reference this module name."""
    needle = _norm_name(name)
    for h in data.homeworks:
        if _norm_name(h.module_name or "") == needle:
            return True
    for d in data.defects:
        if _norm_name(d.module_name or "") == needle:
            return True
    return False


def update_knowledge_point(
    data: AppData,
    kp_id: str,
    name: str,
    category: str = "",
    note: str = "",
    parent_id: str = "",
    parent_name: str = "",
) -> Tuple[bool, str, Optional[KnowledgePoint]]:
    """
    Update catalog entry name / parent / category / note.

    Rejects empty or duplicate names and parent cycles.
    When the display name changes, also rewrite matching homework/defect module_name.
    Returns (success, message, record_or_none).
    """
    ok, err = require_non_empty(kp_id, "知识点编号")
    if not ok:
        return False, err, None
    item = find_by_id(data, kp_id.strip())
    if item is None:
        return False, "知识点不存在：{0}".format(kp_id.strip()), None

    ok, err = require_non_empty(name, "知识点/模块名")
    if not ok:
        return False, err, None

    name = name.strip()
    category = (category or "").strip()
    note = (note or "").strip()

    existing = find_by_name(data, name)
    if existing is not None and existing.id != item.id:
        return False, "知识点已存在：{0}".format(existing.name), None

    ok_p, err_p, resolved_parent = _resolve_parent_id(data, parent_id, parent_name)
    if not ok_p:
        return False, err_p, None
    if resolved_parent and _is_descendant(data, item.id, resolved_parent):
        return False, "不能将父级设为自己或自己的下级", None

    old_name = item.name
    item.name = name
    item.category = category
    item.note = note
    item.parent_id = resolved_parent

    if _norm_name(old_name) != _norm_name(name):
        for h in data.homeworks:
            if _norm_name(h.module_name or "") == _norm_name(old_name):
                h.module_name = name
        for d in data.defects:
            if _norm_name(d.module_name or "") == _norm_name(old_name):
                d.module_name = name

    path = display_path(data, item)
    return True, "已更新知识点 {0}".format(path), item


def delete_knowledge_point(data: AppData, kp_id: str) -> Tuple[bool, str]:
    """
    Delete a catalog entry only when unused and without children.

    Returns (success, message).
    """
    ok, err = require_non_empty(kp_id, "知识点编号")
    if not ok:
        return False, err
    target = kp_id.strip()
    item = find_by_id(data, target)
    if item is None:
        return False, "知识点不存在：{0}".format(target)

    children = [k for k in data.knowledge_points if (k.parent_id or "").strip() == item.id]
    if children:
        return False, "知识点「{0}」仍有下级，无法删除".format(item.name)
    if _module_name_in_use(data, item.name):
        return False, "知识点「{0}」仍被作业或缺漏引用，无法删除".format(item.name)

    data.knowledge_points = [k for k in data.knowledge_points if k.id != item.id]
    return True, "已删除知识点 {0}".format(item.name)


def sync_catalog_from_defects(data: AppData) -> int:
    """
    Backfill catalog from unique defect / homework module names.

    Adds missing names only; does not modify existing entries.
    Returns the number of newly added catalog entries.
    """
    added = 0
    names = []
    for defect in data.defects:
        names.append(defect.module_name)
    for homework in data.homeworks:
        names.append(getattr(homework, "module_name", None) or "")
    for raw_name in names:
        raw = (raw_name or "").strip()
        if not raw:
            continue
        if find_by_name(data, raw) is not None:
            continue
        ok, _, _ = add_knowledge_point(data, raw)
        if ok:
            added += 1
    return added
