"""Unit tests for knowledge-point catalog service."""

from __future__ import annotations

import json

from models import AppData, DefectModule, Student
from services.defect_service import add_defect
from services import knowledge_point_service
from services.student_service import add_student
from storage import clean_data, load_data, save_data


def test_add_and_search_knowledge_points():
    data = AppData()
    ok, msg, item = knowledge_point_service.add_knowledge_point(
        data, "分数除法", category="小学数学", note="基础"
    )
    assert ok
    assert item is not None
    assert item.name == "分数除法"
    assert "已新建" in msg

    knowledge_point_service.add_knowledge_point(data, "小数乘法")
    hits = knowledge_point_service.search_knowledge_points(data, "分数")
    assert len(hits) == 1
    assert hits[0].name == "分数除法"

    all_items = knowledge_point_service.search_knowledge_points(data, "")
    assert len(all_items) == 2


def test_hierarchy_create_search_and_display_path():
    data = AppData()
    ok, _, parent = knowledge_point_service.add_knowledge_point(data, "小学(加减)")
    assert ok and parent is not None

    ok1, _, c1 = knowledge_point_service.add_knowledge_point(
        data, "加减(G1)", parent_id=parent.id
    )
    ok2, _, c2 = knowledge_point_service.add_knowledge_point(
        data, "加减(G2)", parent_name="小学(加减)"
    )
    assert ok1 and ok2
    assert c1 is not None and c2 is not None
    assert c1.parent_id == parent.id
    assert c2.parent_id == parent.id

    assert knowledge_point_service.display_path(data, parent) == "小学(加减)"
    assert knowledge_point_service.display_path(data, c1) == "小学(加减) / 加减(G1)"
    assert knowledge_point_service.display_path(data, c2) == "小学(加减) / 加减(G2)"

    # Search "加减" finds parent and both children
    hits = knowledge_point_service.search_knowledge_points(data, "加减")
    names = {h.name for h in hits}
    assert names == {"小学(加减)", "加减(G1)", "加减(G2)"}

    # Search parent label substring finds children via ancestor match
    hits_parent = knowledge_point_service.search_knowledge_points(data, "小学")
    assert {h.name for h in hits_parent} == {"小学(加减)", "加减(G1)", "加减(G2)"}

    # Tree order: parent before children
    ordered = knowledge_point_service.list_knowledge_points(data)
    assert [k.name for k in ordered] == ["小学(加减)", "加减(G1)", "加减(G2)"]
    assert knowledge_point_service.indent_label(data, c1).startswith("  ")


def test_hierarchy_invalid_parent_rejected():
    data = AppData()
    ok, msg, _ = knowledge_point_service.add_knowledge_point(
        data, "加减(G1)", parent_id="KP_MISSING"
    )
    assert not ok
    assert "父级" in msg


def test_defect_binds_hierarchical_catalog_name():
    data = AppData()
    add_student(data, "S001", "Alice")
    ok, _, parent = knowledge_point_service.add_knowledge_point(data, "小学(加减)")
    assert ok and parent is not None
    knowledge_point_service.add_knowledge_point(
        data, "加减(G1)", parent_id=parent.id
    )
    ok_d, _, record = add_defect(data, "S001", "加减(g1)", "计算慢", 3)
    assert ok_d
    assert record is not None
    assert record.module_name == "加减(G1)"
    path_item = knowledge_point_service.find_by_name(data, "加减(G1)")
    assert path_item is not None
    assert knowledge_point_service.display_path(data, path_item) == "小学(加减) / 加减(G1)"


def test_load_old_json_without_parent_id(tmp_path):
    path = tmp_path / "legacy_kp.json"
    path.write_text(
        json.dumps(
            {
                "students": [],
                "homeworks": [],
                "defects": [],
                "knowledge_points": [
                    {
                        "id": "KP1",
                        "name": "分数",
                        "category": "",
                        "note": "",
                        "create_time": "2026-07-01 00:00:00",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    loaded = load_data(str(path))
    assert len(loaded.knowledge_points) == 1
    assert loaded.knowledge_points[0].name == "分数"
    assert loaded.knowledge_points[0].parent_id == ""


def test_save_persists_parent_id(tmp_path):
    path = str(tmp_path / "hierarchy.json")
    data = AppData()
    _, _, parent = knowledge_point_service.add_knowledge_point(data, "小学(加减)")
    knowledge_point_service.add_knowledge_point(
        data, "加减(G1)", parent_id=parent.id
    )
    save_data(data, path)

    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    by_name = {k["name"]: k for k in raw["knowledge_points"]}
    assert by_name["加减(G1)"]["parent_id"] == parent.id

    loaded = load_data(path)
    child = knowledge_point_service.find_by_name(loaded, "加减(G1)")
    assert child is not None
    assert child.parent_id == parent.id
    assert knowledge_point_service.display_path(loaded, child) == "小学(加减) / 加减(G1)"


def test_add_duplicate_name_rejected():
    data = AppData()
    knowledge_point_service.add_knowledge_point(data, "除法")
    ok, msg, _ = knowledge_point_service.add_knowledge_point(data, "除法")
    assert not ok
    assert "已存在" in msg

    ok2, msg2, _ = knowledge_point_service.add_knowledge_point(data, " 除法 ")
    assert not ok2
    assert "已存在" in msg2


def test_ensure_reuses_existing_canonical_name():
    data = AppData()
    knowledge_point_service.add_knowledge_point(data, "Logic")
    ok, msg, item = knowledge_point_service.ensure_knowledge_point(data, "logic")
    assert ok
    assert item is not None
    assert item.name == "Logic"
    assert "已有" in msg
    assert len(data.knowledge_points) == 1


def test_add_defect_binds_existing_catalog_name():
    data = AppData()
    add_student(data, "S001", "Alice")
    knowledge_point_service.add_knowledge_point(data, "Division")
    ok, _, record = add_defect(data, "S001", "division", "weak", 2)
    assert ok
    assert record is not None
    assert record.module_name == "Division"
    assert len(data.knowledge_points) == 1


def test_add_defect_creates_new_catalog_entry():
    data = AppData()
    add_student(data, "S001", "Alice")
    assert data.knowledge_points == []
    ok, _, record = add_defect(data, "S001", "分数除法", "概念不清", 1)
    assert ok
    assert record is not None
    assert record.module_name == "分数除法"
    assert len(data.knowledge_points) == 1
    assert data.knowledge_points[0].name == "分数除法"


def test_load_old_json_without_catalog_backfills(tmp_path):
    path = tmp_path / "legacy.json"
    path.write_text(
        json.dumps(
            {
                "students": [
                    {
                        "id": "S001",
                        "name": "Alice",
                        "create_time": "2026-07-01 00:00:00",
                        "comment": "",
                    }
                ],
                "homeworks": [],
                "defects": [
                    {
                        "id": "D1",
                        "stu_id": "S001",
                        "module_name": "小学除法",
                        "reason": "",
                        "freq": 2,
                        "suggestion": "",
                        "progress": "Not started",
                    },
                    {
                        "id": "D2",
                        "stu_id": "S001",
                        "module_name": "小学除法",
                        "reason": "",
                        "freq": 1,
                        "suggestion": "",
                        "progress": "Improving",
                    },
                    {
                        "id": "D3",
                        "stu_id": "S001",
                        "module_name": "分数加减",
                        "reason": "",
                        "freq": 1,
                        "suggestion": "",
                        "progress": "Not started",
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    loaded = load_data(str(path))
    assert len(loaded.defects) == 3
    names = sorted(k.name for k in loaded.knowledge_points)
    assert names == ["分数加减", "小学除法"]


def test_save_persists_knowledge_points(tmp_path):
    path = str(tmp_path / "with_kp.json")
    data = AppData()
    add_student(data, "S001", "Alice")
    knowledge_point_service.add_knowledge_point(data, "模块A", category="预留")
    add_defect(data, "S001", "模块A", "", 1)
    save_data(data, path)

    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    assert "knowledge_points" in raw
    assert len(raw["knowledge_points"]) == 1
    assert raw["knowledge_points"][0]["name"] == "模块A"

    loaded = load_data(path)
    assert len(loaded.knowledge_points) == 1
    assert loaded.knowledge_points[0].category == "预留"


def test_clean_data_keeps_knowledge_points():
    data = AppData(
        students=[Student("S001", "Alice", "2026-07-01 00:00:00", "")],
        defects=[
            DefectModule("D1", "S001", "Division", "", 1, "", "Not started"),
        ],
        knowledge_points=[],
    )
    cleaned = clean_data(data)
    knowledge_point_service.sync_catalog_from_defects(cleaned)
    assert len(cleaned.knowledge_points) == 1
    assert cleaned.knowledge_points[0].name == "Division"
