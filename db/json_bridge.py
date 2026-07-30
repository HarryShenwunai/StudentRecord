"""JSON ↔ database bridge (same AppData shape as storage.py)."""

from __future__ import annotations

from typing import Any, Tuple

from db.base import StoreBackend
from models import AppData
from storage import load_data, save_data


def export_app_data_to_json(backend: StoreBackend, path: str) -> Tuple[bool, str]:
    """Export business tables from backend to a JSON file."""
    try:
        data = backend.load_app_data()
        save_data(data, path)
        return True, "已导出到 {0}".format(path)
    except Exception as exc:  # noqa: BLE001
        return False, "导出失败：{0}".format(exc)


def import_app_data_from_json(backend: StoreBackend, path: str) -> Tuple[bool, str, AppData]:
    """Import JSON into backend (replace business tables). Auth tables untouched."""
    try:
        data = load_data(path)
        backend.save_app_data(data)
        return True, "已从 {0} 导入数据库".format(path), data
    except Exception as exc:  # noqa: BLE001
        return False, "导入失败：{0}".format(exc), AppData()


def sync_json_into_backend_if_empty(
    backend: StoreBackend, json_path: str
) -> Tuple[bool, str, AppData]:
    """If DB business tables are empty and JSON has data, import once."""
    data = backend.load_app_data()
    if backend.business_row_count() > 0:
        return True, "数据库已有业务数据，跳过自动导入", data
    file_data = load_data(json_path)
    if file_data.empty():
        return True, "JSON 为空，无需导入", data
    backend.save_app_data(file_data)
    return True, "已将 JSON 自动导入空数据库", file_data


def dual_write(
    backend: StoreBackend, data: AppData, json_path: str
) -> Tuple[bool, str]:
    """Persist AppData to database then export isomorphic JSON snapshot."""
    try:
        backend.save_app_data(data)
        save_data(data, json_path)
        return True, "已写入数据库并导出 JSON"
    except Exception as exc:  # noqa: BLE001
        return False, "双写失败：{0}".format(exc)
