"""Tests for photo-grade settings, mocked vision API, and homework prefill."""

from __future__ import annotations

import io
import json
import os
from typing import Any, Dict

import pytest

from auth.service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME
from db.factory import try_create_backend
from db.json_bridge import export_app_data_to_bytes
from services import photo_grade_service, settings_service
from services.photo_grade_service import PhotoGradeResult
from web_app import create_app


TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f"
    b"\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _FakeResponse:
    def __init__(self, status_code: int, payload: Dict[str, Any]) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self) -> Dict[str, Any]:
        return self._payload


class _FakeClient:
    def __init__(self, response: _FakeResponse) -> None:
        self.response = response
        self.calls = []

    def post(self, url, headers=None, json=None):  # noqa: A002
        self.calls.append({"url": url, "headers": headers, "json": json})
        return self.response

    def close(self) -> None:
        return None


@pytest.fixture
def client(tmp_path):
    data_file = str(tmp_path / "photo_grade_web.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        login = c.post(
            "/login",
            data={
                "username": DEFAULT_ADMIN_USERNAME,
                "password": DEFAULT_ADMIN_PASSWORD,
            },
            follow_redirects=True,
        )
        assert login.status_code == 200
        yield c
    if os.path.exists(data_file):
        try:
            os.remove(data_file)
        except OSError:
            pass


@pytest.fixture
def backend():
    backend, err = try_create_backend("memory://")
    assert backend is not None, err
    return backend


def test_mask_secret():
    assert settings_service.mask_secret("") == ""
    assert settings_service.mask_secret("abcd") == "****"
    masked = settings_service.mask_secret("sk-abcdefghijklmnop")
    assert masked.startswith("sk-")
    assert "*" in masked
    assert masked.endswith("mnop")


def test_save_settings_empty_key_keeps_existing(backend):
    ok, msg = settings_service.save_photo_grade_settings(
        backend,
        "https://api.example.com/v1",
        "gpt-4o",
        "secret-key-123456",
    )
    assert ok, msg
    ok, msg = settings_service.save_photo_grade_settings(
        backend,
        "https://api.example.com/v1",
        "gpt-4o-mini",
        "",
    )
    assert ok, msg
    cfg = settings_service.get_photo_grade_config(backend)
    assert cfg["api_model"] == "gpt-4o-mini"
    assert cfg["api_key"] == "secret-key-123456"


def test_settings_page_masks_key(client):
    resp = client.post(
        "/settings/photo-grade",
        data={
            "api_base_url": "https://api.example.com/v1",
            "api_model": "vision-model",
            "api_key": "my-secret-api-key-9999",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "已保存".encode("utf-8") in resp.data
    assert b"my-secret-api-key-9999" not in resp.data
    assert "api_key".encode("utf-8") in resp.data or "API Key".encode("utf-8") in resp.data
    page = client.get("/settings/photo-grade")
    assert page.status_code == 200
    assert b"my-secret-api-key-9999" not in page.data
    assert b"***" in page.data or "*".encode("utf-8") in page.data


def test_photo_grade_nav_and_page(client):
    home = client.get("/")
    assert "拍照判卷".encode("utf-8") in home.data
    assert "拍照判卷设置".encode("utf-8") in home.data
    resp = client.get("/photo-grade")
    assert resp.status_code == 200
    assert "上传".encode("utf-8") in resp.data
    html = resp.data.decode("utf-8")
    assert 'type="file"' in html
    assert "multiple" in html


def test_validate_image_rejects_oversize():
    oversized = b"x" * (photo_grade_service.MAX_IMAGE_BYTES + 1)
    ok, msg, mime = photo_grade_service.validate_image(
        oversized,
        content_type="image/png",
        filename="big.png",
    )
    assert not ok
    assert "过大" in msg
    assert mime == ""


def test_grade_image_mocked_http(backend):
    settings_service.save_photo_grade_settings(
        backend,
        "https://api.example.com/v1",
        "vision-model",
        "test-key",
    )
    content = json.dumps(
        {"correct": 8, "wrong": 2, "total": 10, "accuracy": 0.8, "notes": "红笔清晰"}
    )
    fake = _FakeClient(
        _FakeResponse(
            200,
            {"choices": [{"message": {"content": content}}]},
        )
    )
    ok, msg, result = photo_grade_service.grade_image(
        backend,
        TINY_PNG,
        content_type="image/png",
        filename="sheet.png",
        client=fake,
    )
    assert ok, msg
    assert result is not None
    assert result.correct == 8
    assert result.wrong == 2
    assert result.total == 10
    assert abs(result.accuracy - 0.8) < 1e-6
    assert fake.calls
    assert fake.calls[0]["url"].endswith("/chat/completions")
    assert "Bearer test-key" in fake.calls[0]["headers"]["Authorization"]


def test_photo_grade_web_upload_mocked(client, monkeypatch):
    client.post(
        "/settings/photo-grade",
        data={
            "api_base_url": "https://api.example.com/v1",
            "api_model": "vision-model",
            "api_key": "web-key",
        },
        follow_redirects=True,
    )

    def _fake_grade(backend, raw, content_type="", filename="", **kwargs):
        return True, "ok", PhotoGradeResult(
            correct=3, wrong=1, total=4, accuracy=0.75, notes="测"
        )

    monkeypatch.setattr(photo_grade_service, "grade_image", _fake_grade)
    resp = client.post(
        "/photo-grade",
        data={"image": (io.BytesIO(TINY_PNG), "paper.png")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "识别完成".encode("utf-8") in resp.data
    assert "填入记作业".encode("utf-8") in resp.data
    assert b"3" in resp.data


def test_photo_grade_web_multi_upload_mocked(client, monkeypatch):
    client.post(
        "/settings/photo-grade",
        data={
            "api_base_url": "https://api.example.com/v1",
            "api_model": "vision-model",
            "api_key": "web-key",
        },
        follow_redirects=True,
    )
    calls = []

    def _fake_grade(backend, raw, content_type="", filename="", **kwargs):
        calls.append(filename)
        if filename == "fail.png":
            return False, "模拟识别失败", None
        n = len(calls)
        return True, "ok", PhotoGradeResult(
            correct=n,
            wrong=1,
            total=n + 1,
            accuracy=round(n / (n + 1), 4),
            notes="多图测",
        )

    monkeypatch.setattr(photo_grade_service, "grade_image", _fake_grade)
    resp = client.post(
        "/photo-grade",
        data={
            "image": [
                (io.BytesIO(TINY_PNG), "a.png"),
                (io.BytesIO(TINY_PNG), "b.png"),
                (io.BytesIO(TINY_PNG), "fail.png"),
            ]
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert calls == ["a.png", "b.png", "fail.png"]
    html = resp.data.decode("utf-8")
    assert "部分图片识别完成" in html
    assert "a.png" in html
    assert "b.png" in html
    assert "fail.png" in html
    assert "模拟识别失败" in html
    assert html.count('action="/photo-grade/to-homework"') == 2


def test_photo_grade_web_rejects_oversize(client, monkeypatch):
    client.post(
        "/settings/photo-grade",
        data={
            "api_base_url": "https://api.example.com/v1",
            "api_model": "vision-model",
            "api_key": "web-key",
        },
        follow_redirects=True,
    )
    grade_calls = []

    def _grade_via_validate(backend, raw, content_type="", filename="", **kwargs):
        grade_calls.append(len(raw))
        ok, msg, _mime = photo_grade_service.validate_image(
            raw, content_type=content_type, filename=filename
        )
        if not ok:
            return False, msg, None
        return True, "ok", PhotoGradeResult(
            correct=1, wrong=0, total=1, accuracy=1.0, notes=""
        )

    monkeypatch.setattr(photo_grade_service, "grade_image", _grade_via_validate)
    oversized = b"x" * (photo_grade_service.MAX_IMAGE_BYTES + 1)
    resp = client.post(
        "/photo-grade",
        data={
            "image": [
                (io.BytesIO(TINY_PNG), "ok.png"),
                (io.BytesIO(oversized), "too-big.png"),
            ]
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert len(grade_calls) == 2
    html = resp.data.decode("utf-8")
    assert "部分图片识别完成" in html
    assert "ok.png" in html
    assert "too-big.png" in html
    assert "过大" in html
    assert html.count('action="/photo-grade/to-homework"') == 1


def test_photo_grade_web_rejects_too_many_files(client, monkeypatch):
    client.post(
        "/settings/photo-grade",
        data={
            "api_base_url": "https://api.example.com/v1",
            "api_model": "vision-model",
            "api_key": "web-key",
        },
        follow_redirects=True,
    )
    called = {"n": 0}

    def _fake_grade(backend, raw, content_type="", filename="", **kwargs):
        called["n"] += 1
        return True, "ok", PhotoGradeResult(
            correct=1, wrong=0, total=1, accuracy=1.0, notes=""
        )

    monkeypatch.setattr(photo_grade_service, "grade_image", _fake_grade)
    files = [
        (io.BytesIO(TINY_PNG), "p{0}.png".format(i))
        for i in range(photo_grade_service.MAX_IMAGES + 1)
    ]
    resp = client.post(
        "/photo-grade",
        data={"image": files},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert called["n"] == 0
    assert "一次最多上传".encode("utf-8") in resp.data


def test_fill_homework_prefills_accuracy_not_student(client):
    resp = client.post(
        "/photo-grade/to-homework",
        data={
            "correct": "7",
            "wrong": "3",
            "total": "10",
            "accuracy": "0.7",
            "notes": "注意计算",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "来自拍照判卷".encode("utf-8") in resp.data
    html = resp.data.decode("utf-8")
    assert 'name="accuracy"' in html
    assert 'value="7/10"' in html
    assert "拍照判卷：对 7 / 错 3 / 共 10" in html
    assert "注意计算" in html
    # Student / module must not be prefilled from photo grade.
    assert 'name="module_name"' in html
    assert 'value=""' in html.split('name="module_name"', 1)[1][:200]


def test_homework_save_still_required_after_prefill(client):
    client.post(
        "/students",
        data={"action": "add", "stu_id": "PG1", "name": "判卷生", "comment": ""},
        follow_redirects=True,
    )
    client.post(
        "/photo-grade/to-homework",
        data={
            "correct": "4",
            "wrong": "1",
            "total": "5",
            "accuracy": "0.8",
            "notes": "",
        },
        follow_redirects=True,
    )
    # Prefill alone must not create homework records.
    assert len(client.application.config["APP_DATA"].homeworks) == 0

    resp = client.post(
        "/homework",
        data={
            "stu_id": "PG1",
            "date": "2026-07-30",
            "content": "",
            "module_name": "分数",
            "accuracy": "4/5",
            "performance": "拍照判卷：对 4 / 错 1 / 共 5",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "已录入作业记录".encode("utf-8") in resp.data
    after = client.get("/homework")
    assert b"PG1" in after.data


def test_backup_excludes_api_key(client):
    client.post(
        "/settings/photo-grade",
        data={
            "api_base_url": "https://api.example.com/v1",
            "api_model": "vision-model",
            "api_key": "backup-must-not-leak-key",
        },
        follow_redirects=True,
    )
    resp = client.get("/sync/download")
    assert resp.status_code == 200
    body = resp.data
    assert b"backup-must-not-leak-key" not in body
    assert b"photo_grade" not in body
    assert b"api_key" not in body
    payload = json.loads(body.decode("utf-8"))
    assert "students" in payload
    assert "app_settings" not in payload


def test_export_bytes_excludes_settings(backend):
    settings_service.save_photo_grade_settings(
        backend,
        "https://api.example.com/v1",
        "m",
        "hidden-key-xyz",
    )
    ok, msg, raw = export_app_data_to_bytes(backend)
    assert ok, msg
    assert b"hidden-key-xyz" not in raw


def test_parse_grade_payload_markdown_fence():
    text = '```json\n{"correct": 1, "wrong": 1, "total": 2, "accuracy": 0.5, "notes": "x"}\n```'
    parsed = photo_grade_service._extract_json_object(text)
    assert parsed is not None
    ok, _, result = photo_grade_service.parse_grade_payload(parsed)
    assert ok and result is not None
    assert result.total == 2
