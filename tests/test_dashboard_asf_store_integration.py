"""Подключение проектного реестра ASF к локальной панели."""

import json

import dashboard_local
import requests


def test_project_registry_is_editable_and_routes_only_on_request(tmp_path, monkeypatch):
    captured = {}
    monkeypatch.setattr(dashboard_local, "создать_сервер", lambda snapshot, token, **kwargs: captured.update(kwargs) or object())
    monkeypatch.setenv("ASF_REMOTE_EAST_PASSWORD", "test-only-password")
    calls = []

    class Response:
        status_code = 200
        headers = {}

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size):
            yield json.dumps({"Success": True, "Result": {"Version": "7.0.0.0"}}).encode()

        def close(self):
            pass

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr(requests, "get", fake_get)
    dashboard_local.создать_локальный_сервер(tmp_path, порт=0, каталог_проекта=tmp_path)
    store = captured["хранилище_удалённых_asf"]
    initial = store.snapshot()
    assert initial["экземпляры"] == []
    assert not (tmp_path / "var/asf-remote/instances.json").exists()
    entry = {
        "id": "east", "название": "Восток", "адрес": "https://asf.example.test/Api/Command",
        "переменная_пароля": "ASF_REMOTE_EAST_PASSWORD", "боты": ["Storage"],
    }
    saved = store.save([entry], initial["версия"])
    assert not calls
    assert captured["поставщик_удалённых_asf"]() == ({"id": "east", "название": "Восток", "боты": ("Storage",)},)
    assert captured["проверка_удалённого_asf"]("east") == {"состояние": "доступен", "версия": "7.0.0.0"}
    assert calls[0][0] == "https://asf.example.test/Api/ASF"
    assert calls[0][1]["allow_redirects"] is False
    assert calls[0][1]["headers"] == {"Authentication": "test-only-password"}
    store.save([], saved["версия"])
    assert captured["поставщик_удалённых_asf"]() == ()
    assert len(calls) == 1


def test_explicit_registry_is_not_editable(tmp_path, monkeypatch):
    class ExplicitRegistry:
        def list_public(self):
            return ()

        def client_for_bot(self, name):
            return None

    captured = {}
    monkeypatch.setattr(dashboard_local, "создать_сервер", lambda snapshot, token, **kwargs: captured.update(kwargs) or object())
    dashboard_local.создать_локальный_сервер(tmp_path, порт=0, каталог_проекта=tmp_path, удалённые_экземпляры_asf=ExplicitRegistry())
    assert captured["хранилище_удалённых_asf"] is None
    assert captured["поставщик_удалённых_asf"]() == ()
    assert not (tmp_path / "var/asf-remote/instances.json").exists()


def test_project_editor_persists_through_authenticated_http(tmp_path, monkeypatch):
    from http.client import HTTPConnection
    from threading import Thread

    def unexpected_network(*args, **kwargs):
        raise AssertionError("Настройка реестра не должна обращаться к ASF")

    monkeypatch.setattr(requests, "get", unexpected_network)
    monkeypatch.setattr(requests, "post", unexpected_network)
    token = "local-asf-editor-integration-test-token"
    server, _ = dashboard_local.создать_локальный_сервер(
        tmp_path, порт=0, токен=token, каталог_проекта=tmp_path,
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(method, payload=None):
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            headers = {"Authorization": "Bearer " + token}
            body = None
            if payload is not None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                headers["Content-Type"] = "application/json"
            connection.request(method, "/api/system/asf-remote-config", body=body, headers=headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    try:
        status, body = request("GET")
        assert status == 200
        initial = json.loads(body)
        entry = {
            "id": "east", "название": "Восток", "адрес": "https://asf.example.test/Api/Command",
            "переменная_пароля": "ASF_REMOTE_EAST_PASSWORD", "боты": ["Storage"],
        }
        change = {"версия": initial["версия"], "экземпляры": [entry]}
        status, body = request("PUT", change)
        assert status == 200
        saved = json.loads(body)
        assert saved["экземпляры"] == [entry]
        assert saved["версия"] != initial["версия"]
        assert request("PUT", change)[0] == 409
        assert json.loads(request("GET")[1]) == saved
        assert (tmp_path / "var/asf-remote/instances.json").is_file()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
