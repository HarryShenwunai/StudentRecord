"""Tests for photo-grade settings, mocked vision API, and homework prefill."""

from __future__ import annotations

import io
import json
import os
import time
from typing import Any, Dict

import pytest

from auth.service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME
from db.factory import try_create_backend
from db.json_bridge import export_app_data_to_bytes
from services import photo_grade_service, settings_service
from services.photo_grade_service import PhotoGradeResult
from utils import parse_accuracy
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
    assert 'name="mode"' in html
    assert 'name="school_grade"' in html
    assert "统计正确率" in html
    assert "分析错题" in html
    assert "错题思路提示" in html
    assert "多图会串行" in html or "耗时" in html
    assert 'div class="lead lead-with-help"' in html
    assert "p class=\"lead lead-with-help\"" not in html
    assert 'class="lead-text"' in html


def test_settings_page_lead_not_nesting_details(client):
    page = client.get("/settings/photo-grade")
    assert page.status_code == 200
    html = page.data.decode("utf-8")
    assert 'div class="lead lead-with-help"' in html
    assert "p class=\"lead lead-with-help\"" not in html
    assert 'class="help-tip"' in html
    assert 'class="lead-text"' in html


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
    # 2 successful per-image forms + 1 server-side aggregate form
    assert html.count('action="/photo-grade/to-homework"') == 3
    assert "汇总" in html
    assert "分张" in html
    assert 'id="photo-grade-tab-per"' in html
    assert 'id="photo-grade-tab-agg"' in html
    assert 'role="tabpanel"' in html
    assert 'aria-labelledby="photo-grade-tab-per"' in html
    assert 'aria-labelledby="photo-grade-tab-agg"' in html
    assert 'tabindex="0"' in html
    # Tab keyboard navigation moved from inline <script> to shared app.js.
    assert "ArrowRight" not in html
    js = client.get("/static/app.js")
    assert js.status_code == 200
    js_body = js.data.decode("utf-8")
    assert "photo-grade-tab" in js_body
    assert "ArrowRight" in js_body and "keydown" in js_body


def test_photo_grade_form_loading_preview_and_csrf_hooks(client):
    resp = client.get("/photo-grade")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    # Upload form carries the shared-JS hooks: file thumbs preview,
    # busy-state button copy, long-operation note, and CSRF hidden input.
    assert 'data-file-preview="thumbs"' in html
    assert 'data-file-preview-unit="张"' in html
    assert 'data-loading-text="正在识别，请稍候…"' in html
    assert 'data-loading-note="#pg-loading-note"' in html
    assert 'id="pg-loading-note"' in html
    assert 'name="_csrf_token"' in html
    # AC7: mobile can use camera or album; do not force capture-only.
    assert "可拍照或从相册" in html
    assert 'capture=' not in html
    assert 'capture="' not in html


def test_photo_grade_wall_budget_skips_remaining(client, monkeypatch):
    """Slow first image exhausts wall budget; later images skipped with timeout msg."""
    client.post(
        "/settings/photo-grade",
        data={
            "api_base_url": "https://api.example.com/v1",
            "api_model": "vision-model",
            "api_key": "web-key",
        },
        follow_redirects=True,
    )
    monkeypatch.setattr(photo_grade_service, "PHOTO_GRADE_WALL_SECONDS", 0.05)
    calls = []

    def _slow_grade(backend, raw, content_type="", filename="", **kwargs):
        calls.append(filename)
        time.sleep(0.08)
        return True, "ok", PhotoGradeResult(
            correct=2, wrong=0, total=2, accuracy=1.0, notes="慢调用"
        )

    monkeypatch.setattr(photo_grade_service, "grade_image", _slow_grade)
    t0 = time.monotonic()
    resp = client.post(
        "/photo-grade",
        data={
            "image": [
                (io.BytesIO(TINY_PNG), "slow.png"),
                (io.BytesIO(TINY_PNG), "skip1.png"),
                (io.BytesIO(TINY_PNG), "skip2.png"),
            ]
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    elapsed = time.monotonic() - t0
    assert resp.status_code == 200
    assert calls == ["slow.png"]
    html = resp.data.decode("utf-8")
    assert "部分图片识别完成" in html
    assert "slow.png" in html
    assert "skip1.png" in html
    assert "skip2.png" in html
    assert photo_grade_service.PHOTO_GRADE_TIMEOUT_MSG in html
    # Should finish well under a real worker timeout (not wait on skipped images).
    assert elapsed < 2.0


def test_style_css_not_empty(client):
    resp = client.get("/static/style.css")
    assert resp.status_code == 200
    assert len(resp.data) > 1000
    # Authenticated requests must not force no-store on static assets.
    assert "no-store" not in (resp.headers.get("Cache-Control") or "")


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
    # 1 success → per-image only (no aggregate toggle)
    assert html.count('action="/photo-grade/to-homework"') == 1
    assert 'role="tablist"' not in html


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


def test_normalize_mode_invalid_falls_back_to_accuracy():
    ok, mode, err = photo_grade_service.normalize_mode("not-a-mode")
    assert not ok
    assert mode == "accuracy"
    assert err
    ok2, mode2, err2 = photo_grade_service.normalize_mode("")
    assert ok2 and mode2 == "accuracy" and err2 == ""
    ok3, mode3, _ = photo_grade_service.normalize_mode("wrong_hints")
    assert ok3 and mode3 == "wrong_hints"


def test_aggregate_results_sums_and_empty():
    a = PhotoGradeResult(correct=3, wrong=1, total=4, accuracy=0.75, notes="a")
    b = PhotoGradeResult(correct=5, wrong=5, total=10, accuracy=0.5, notes="b")
    agg = photo_grade_service.aggregate_results([a, b])
    assert agg is not None
    assert agg.correct == 8
    assert agg.wrong == 6
    assert agg.total == 14
    assert abs(agg.accuracy - round(8 / 14, 4)) < 1e-9
    assert "共 2 张成功" in agg.notes
    assert photo_grade_service.aggregate_results([]) is None


def test_grade_image_wrong_analysis_prompt_and_page(client, monkeypatch, backend):
    settings_service.save_photo_grade_settings(
        backend,
        "https://api.example.com/v1",
        "vision-model",
        "test-key",
    )
    content = json.dumps(
        {
            "correct": 2,
            "wrong": 1,
            "total": 3,
            "accuracy": 0.6667,
            "notes": "有一处红叉",
            "analysis": "分数通分步骤易错",
        }
    )
    fake = _FakeClient(
        _FakeResponse(200, {"choices": [{"message": {"content": content}}]})
    )
    ok, msg, result = photo_grade_service.grade_image(
        backend,
        TINY_PNG,
        content_type="image/png",
        filename="sheet.png",
        mode="wrong_analysis",
        school_grade="初一",
        client=fake,
    )
    assert ok, msg
    assert result is not None
    assert result.mode == "wrong_analysis"
    assert "分数通分" in result.analysis
    prompt = fake.calls[0]["json"]["messages"][0]["content"][0]["text"]
    assert "分析" in prompt or "错因" in prompt
    assert "analysis" in prompt
    assert "初一" in prompt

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
        assert kwargs.get("mode") == "wrong_analysis"
        return True, "ok", PhotoGradeResult(
            correct=2,
            wrong=1,
            total=3,
            accuracy=0.6667,
            notes="有一处红叉",
            analysis="分数通分步骤易错",
            mode="wrong_analysis",
        )

    monkeypatch.setattr(photo_grade_service, "grade_image", _fake_grade)
    resp = client.post(
        "/photo-grade",
        data={
            "mode": "wrong_analysis",
            "school_grade": "初一",
            "image": (io.BytesIO(TINY_PNG), "paper.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "分数通分步骤易错" in html
    assert "分析：" in html


def test_aggregate_fill_homework_accuracy_contract(client, monkeypatch):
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
        if filename == "a.png":
            return True, "ok", PhotoGradeResult(
                correct=3, wrong=1, total=4, accuracy=0.75, notes="a"
            )
        return True, "ok", PhotoGradeResult(
            correct=5, wrong=5, total=10, accuracy=0.5, notes="b"
        )

    monkeypatch.setattr(photo_grade_service, "grade_image", _fake_grade)
    page = client.post(
        "/photo-grade",
        data={
            "image": [
                (io.BytesIO(TINY_PNG), "a.png"),
                (io.BytesIO(TINY_PNG), "b.png"),
            ]
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert page.status_code == 200
    html = page.data.decode("utf-8")
    assert "汇总填入记作业" in html

    resp = client.post(
        "/photo-grade/to-homework",
        data={
            "correct": "8",
            "wrong": "6",
            "total": "14",
            "accuracy": "0.5714",
            "notes": "共 2 张成功",
            "analysis": "",
            "mode": "accuracy",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    hw_html = resp.data.decode("utf-8")
    assert 'value="8/14"' in hw_html
    ok, value, err = parse_accuracy("8/14")
    assert ok, err
    assert abs(value - 8 / 14) < 1e-6


def test_draft_from_result_truncates_long_analysis():
    long_text = "错因分析" * 250
    assert len(long_text) > photo_grade_service.ANALYSIS_MAX_CHARS
    result = PhotoGradeResult(
        correct=1,
        wrong=1,
        total=2,
        accuracy=0.5,
        notes="短备注",
        analysis=long_text,
        mode="wrong_analysis",
    )
    draft = photo_grade_service.draft_from_result(result)
    assert draft["accuracy"] == "1/2"
    ok, _, _ = parse_accuracy(draft["accuracy"])
    assert ok
    assert len(draft["performance"]) <= photo_grade_service.ANALYSIS_MAX_CHARS
    assert draft["performance"].endswith("…")
    assert len(long_text) > len(draft["performance"])


def test_grade_image_api_4xx_friendly_error(backend):
    settings_service.save_photo_grade_settings(
        backend,
        "https://api.example.com/v1",
        "text-only-model",
        "test-key",
    )
    fake = _FakeClient(
        _FakeResponse(400, {"error": {"message": "model does not support images"}})
    )
    # Override text with a longer body for truncation check path
    fake.response.text = "x" * 400
    ok, msg, result = photo_grade_service.grade_image(
        backend,
        TINY_PNG,
        content_type="image/png",
        filename="sheet.png",
        client=fake,
    )
    assert not ok
    assert result is None
    assert "视觉 API 返回错误 400" in msg
    assert len(msg) < 400


def test_format_vision_api_error_maps_image_url():
    msg = photo_grade_service.format_vision_api_error(
        400,
        'Invalid parameter: messages.content.parts[1].image_url expected text',
    )
    assert "不支持图片" in msg
    assert "视觉模型" in msg
    assert "image_url" not in msg


def test_grade_image_api_4xx_image_url_maps_chinese(backend):
    settings_service.save_photo_grade_settings(
        backend,
        "https://api.example.com/v1",
        "text-only-model",
        "test-key",
    )
    fake = _FakeClient(
        _FakeResponse(
            400,
            {"error": {"message": "Invalid type for image_url: expected text"}},
        )
    )
    fake.response.text = json.dumps(
        {"error": {"message": "Invalid type for image_url: expected text"}}
    )
    ok, msg, result = photo_grade_service.grade_image(
        backend,
        TINY_PNG,
        content_type="image/png",
        filename="sheet.png",
        client=fake,
    )
    assert not ok
    assert result is None
    assert "当前模型或接口不支持图片" in msg


def test_result_page_long_analysis_collapsible(client, monkeypatch):
    client.post(
        "/settings/photo-grade",
        data={
            "api_base_url": "https://api.example.com/v1",
            "api_model": "vision-model",
            "api_key": "web-key",
        },
        follow_redirects=True,
    )
    long_analysis = "错因分析内容" * 40
    assert len(long_analysis) > 160

    def _fake_grade(backend, raw, content_type="", filename="", **kwargs):
        return True, "ok", PhotoGradeResult(
            correct=1,
            wrong=1,
            total=2,
            accuracy=0.5,
            notes="短备注",
            analysis=long_analysis,
            mode="wrong_analysis",
        )

    monkeypatch.setattr(photo_grade_service, "grade_image", _fake_grade)
    resp = client.post(
        "/photo-grade",
        data={
            "mode": "wrong_analysis",
            "image": (io.BytesIO(TINY_PNG), "very_long_filename_" + ("x" * 80) + ".png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert 'class="photo-grade-filename"' in html
    assert 'class="photo-grade-expand"' in html
    assert "展开全文" in html
    assert 'div class="lead lead-with-help"' in html
    assert long_analysis in html


def test_parse_grade_payload_reconciles_total_mismatch():
    ok, msg, result = photo_grade_service.parse_grade_payload(
        {"correct": 4, "wrong": 1, "total": 99, "accuracy": 2.5, "notes": ""}
    )
    assert ok, msg
    assert result is not None
    assert result.total == 5
    assert abs(result.accuracy - 0.8) < 1e-6


def test_parent_cannot_access_photo_grade(client):
    svc = client.application.config["AUTH_SERVICE"]
    ok, _parent, msg = svc.create_user(
        "pg_parent",
        "Parent123",
        "parent",
        linked_student_ids=[],
    )
    assert ok, msg
    client.get("/logout")
    login = client.post(
        "/login",
        data={"username": "pg_parent", "password": "Parent123"},
        follow_redirects=True,
    )
    assert login.status_code == 200
    resp = client.get("/photo-grade", follow_redirects=False)
    assert resp.status_code in (302, 303)
    location = resp.headers.get("Location") or ""
    assert location.endswith("/") or location.endswith("/index") or "/login" in location


def test_single_success_hides_aggregate_tabs(client, monkeypatch):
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
    html = resp.data.decode("utf-8")
    assert "3/4（75%）" in html
    assert html.count('action="/photo-grade/to-homework"') == 1
    assert 'role="tablist"' not in html
    assert "汇总填入记作业" not in html


def test_notes_analysis_display_matches_submit(client, monkeypatch):
    client.post(
        "/settings/photo-grade",
        data={
            "api_base_url": "https://api.example.com/v1",
            "api_model": "vision-model",
            "api_key": "web-key",
        },
        follow_redirects=True,
    )
    long_notes = "备注内容ABCDEF" * 100
    long_analysis = "分析内容XYZ" * 120
    assert len(long_notes) > photo_grade_service.ANALYSIS_MAX_CHARS
    assert len(long_analysis) > photo_grade_service.ANALYSIS_MAX_CHARS

    def _fake_grade(backend, raw, content_type="", filename="", **kwargs):
        return True, "ok", PhotoGradeResult(
            correct=1,
            wrong=1,
            total=2,
            accuracy=0.5,
            notes=long_notes,
            analysis=long_analysis,
            mode="wrong_analysis",
        )

    monkeypatch.setattr(photo_grade_service, "grade_image", _fake_grade)
    resp = client.post(
        "/photo-grade",
        data={
            "mode": "wrong_analysis",
            "image": (io.BytesIO(TINY_PNG), "paper.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    result = PhotoGradeResult(
        correct=1,
        wrong=1,
        total=2,
        accuracy=0.5,
        notes=long_notes,
        analysis=long_analysis,
        mode="wrong_analysis",
    )
    assert result.notes in html
    assert result.analysis in html
    assert 'name="notes" value="{0}"'.format(result.notes) in html
    assert 'name="analysis" value="{0}"'.format(result.analysis) in html
    assert len(result.notes) <= photo_grade_service.ANALYSIS_MAX_CHARS
    assert len(result.analysis) <= photo_grade_service.ANALYSIS_MAX_CHARS


def test_disabled_start_button_has_hint(client):
    page = client.get("/photo-grade")
    assert page.status_code == 200
    html = page.data.decode("utf-8")
    assert "disabled" in html
    assert "请先完成视觉 API 配置后再识别" in html
    assert 'id="pg-disabled-hint"' in html


def test_photo_grade_result_truncates_notes_in_service():
    long_notes = "N" * (photo_grade_service.ANALYSIS_MAX_CHARS + 50)
    ok, msg, result = photo_grade_service.parse_grade_payload(
        {
            "correct": 1,
            "wrong": 0,
            "total": 1,
            "accuracy": 1,
            "notes": long_notes,
            "analysis": "A" * (photo_grade_service.ANALYSIS_MAX_CHARS + 20),
        }
    )
    assert ok, msg
    assert result is not None
    assert len(result.notes) <= photo_grade_service.ANALYSIS_MAX_CHARS
    assert len(result.analysis) <= photo_grade_service.ANALYSIS_MAX_CHARS
    assert result.notes.endswith("…")
    assert result.analysis.endswith("…")
