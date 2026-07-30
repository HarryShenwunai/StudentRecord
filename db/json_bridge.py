"""JSON ↔ database bridge (same AppData shape as storage.py)."""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any, BinaryIO, Tuple, Union

from db.base import StoreBackend
from models import AppData
from storage import clean_data, load_data, save_data
from services import knowledge_point_service


def export_app_data_to_json(backend: StoreBackend, path: str) -> Tuple[bool, str]:
    """Export business tables from backend to a JSON file."""
    try:
        data = backend.load_app_data()
        save_data(data, path)
        return True, "已导出到 {0}".format(path)
    except Exception as exc:  # noqa: BLE001
        return False, "导出失败：{0}".format(exc)


def export_app_data_to_bytes(backend: StoreBackend) -> Tuple[bool, str, bytes]:
    """Export business tables from backend as UTF-8 JSON bytes (for browser download)."""
    try:
        data = backend.load_app_data()
        knowledge_point_service.sync_catalog_from_defects(data)
        cleaned = clean_data(data)
        payload = cleaned.to_dict()
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        return True, "ok", text.encode("utf-8")
    except Exception as exc:  # noqa: BLE001
        return False, "导出失败：{0}".format(exc), b""


def import_app_data_from_json(backend: StoreBackend, path: str) -> Tuple[bool, str, AppData]:
    """Import JSON into backend (replace business tables). Auth tables untouched."""
    try:
        data = load_data(path)
        backend.save_app_data(data)
        return True, "已从 {0} 导入数据库".format(path), data
    except Exception as exc:  # noqa: BLE001
        return False, "导入失败：{0}".format(exc), AppData()


def import_app_data_from_fileobj(
    backend: StoreBackend, fileobj: Union[BinaryIO, Any]
) -> Tuple[bool, str, AppData]:
    """Import uploaded JSON into backend via a temporary file. Auth tables untouched."""
    fd, tmp_path = tempfile.mkstemp(prefix=".upload_", suffix=".json")
    try:
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = fileobj.read(65536)
                if not chunk:
                    break
                if isinstance(chunk, str):
                    chunk = chunk.encode("utf-8")
                out.write(chunk)
        ok, msg, data = import_app_data_from_json(backend, tmp_path)
        if ok:
            return True, "已从上传文件导入数据库", data
        return ok, msg, data
    except Exception as exc:  # noqa: BLE001
        return False, "导入失败：{0}".format(exc), AppData()
    finally:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass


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
