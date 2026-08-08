"""Bounded, authenticated Vision connectivity probes."""

import pytest

from infrastructure.vision_adapter import ConfiguredVisionBytesAdapter


class _Backend:
    def __init__(self):
        self.values = {
            "photo_grade.api_base_url": "https://vision.example/v1",
            "photo_grade.api_model": "vision-model",
            "photo_grade.api_key": "super-secret-token",
        }

    def get_setting(self, key):
        return self.values.get(key)


class _Response:
    def __init__(self, status_code):
        self.status_code = status_code


class _Client:
    def __init__(self, status_code=None, error=None):
        self.status_code = status_code
        self.error = error
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error
        return _Response(self.status_code)


@pytest.mark.parametrize("status", [200, 204])
def test_vision_probe_uses_models_endpoint_and_bearer_without_leaking_secret(status):
    client = _Client(status_code=status)
    result = ConfiguredVisionBytesAdapter(_Backend(), client=client, timeout=5).check_connectivity()
    assert result == {"ok": True}
    url, kwargs = client.calls[0]
    assert url == "https://vision.example/v1/models"
    assert kwargs["headers"]["Authorization"] == "Bearer super-secret-token"
    assert "super-secret-token" not in repr(result)


@pytest.mark.parametrize("status", [401, 403, 404, 405, 500])
def test_vision_probe_rejects_non_success_status_without_details(status):
    result = ConfiguredVisionBytesAdapter(_Backend(), client=_Client(status_code=status)).check_connectivity()
    assert result == {"ok": False}


def test_vision_probe_rejects_timeout_or_transport_failure():
    result = ConfiguredVisionBytesAdapter(
        _Backend(), client=_Client(error=TimeoutError("secret endpoint details"))
    ).check_connectivity()
    assert result == {"ok": False}
