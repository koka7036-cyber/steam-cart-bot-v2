"""Настройки модели локальной панели через защищённый API."""
from contextlib import contextmanager
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_local import создать_локальный_сервер


@contextmanager
def panel(tmp_path, monkeypatch):
    monkeypatch.delenv("STEAM_CART_LOCAL_AI_MODEL", raising=False)
    (tmp_path / "bot.py").touch()
    server, token = создать_локальный_сервер(tmp_path, порт=0, каталог_проекта=tmp_path)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", token
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def call(base, token, path="/api/system/local-ai-settings", body=None, origin=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if origin:
        headers["Origin"] = origin
    req = urllib.request.Request(base + path, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=5) as response:
        return json.load(response)


def test_local_ai_settings_apply_without_restart_and_reject_stale_writes(tmp_path, monkeypatch):
    with panel(tmp_path, monkeypatch) as (base, token):
        initial = call(base, token)
        assert initial == {"model": None, "revision": "0" * 64, "managed": False}
        with pytest.raises(urllib.error.HTTPError) as error:
            call(base, None)
        assert error.value.code == 401
        body = {"model": "qwen3:8b", "revision": initial["revision"]}
        with pytest.raises(urllib.error.HTTPError) as error:
            call(base, token, body=body, origin="http://other.example")
        assert error.value.code == 400
        saved = call(base, token, body=body, origin=base)
        assert saved["model"] == "qwen3:8b" and saved["revision"] != initial["revision"]
        with pytest.raises(urllib.error.HTTPError) as error:
            call(base, token, body=body)
        assert error.value.code == 409
        # No model request is needed to read diagnostics without AI advice.
        assert call(base, token, "/api/admin/diagnostics?mode=local_ai")["период"] == "all"
        call(base, token, body={"model": None, "revision": saved["revision"]})
        with pytest.raises(urllib.error.HTTPError) as error:
            call(base, token, "/api/admin/diagnostics?mode=local_ai")
        assert error.value.code == 503


def test_environment_model_is_read_only(tmp_path, monkeypatch):
    monkeypatch.setenv("STEAM_CART_LOCAL_AI_MODEL", "local-model")
    (tmp_path / "bot.py").touch()
    server, token = создать_локальный_сервер(tmp_path, порт=0, каталог_проекта=tmp_path)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        result = call(base, token)
        assert result["managed"] and result["model"] == "local-model"
        with pytest.raises(urllib.error.HTTPError) as error:
            call(base, token, body={"model": None, "revision": "0" * 64})
        assert error.value.code == 404
        assert not (tmp_path / "var" / "local-ai-settings.sqlite3").exists()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

def test_provider_is_selected_once_per_request(tmp_path, monkeypatch):
    from services.local_ai_settings import LocalAISettings
    from local_ai import LocalOllamaProvider

    calls = []
    def changing_provider(self):
        calls.append(True)
        return LocalOllamaProvider("local-model") if len(calls) == 1 else None

    with panel(tmp_path, monkeypatch) as (base, token):
        monkeypatch.setattr(LocalAISettings, "provider", changing_provider)
        assert call(base, token, "/api/admin/diagnostics?mode=local_ai")["период"] == "all"
        assert len(calls) == 1
