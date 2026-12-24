"""Проверки сверки ASF по фиктивным провайдерам без сетевых подключений."""
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import threading

import pytest

from system_status import собрать_снимок
from web_dashboard import создать_сервер

TOKEN = "asf-evidence-test-" + "a" * 40


@contextmanager
def dashboard(plugins, instance):
    server = создать_сервер(
        lambda: собрать_снимок([]), TOKEN, порт=0,
        поставщик_плагинов_asf=plugins, поставщик_экземпляра_asf=instance,
    )
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.02), daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def request(port, path, token=TOKEN):
    connection = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", path, headers={"Authorization": "Bearer " + token} if token else {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_evidence_requires_auth_and_explicit_valid_profile():
    calls = []

    def plugins(profile):
        calls.append(("plugins", profile))
        return [{"название": "ASFEnhance", "версия": "3.0.0.6"}]

    def instance(profile):
        calls.append(("instance", profile))
        return {"состояние": "доступен", "версия": "7.0.1.0"}

    with dashboard(plugins, instance) as port:
        endpoint = "/api/steam/asf-plugin-evidence"
        assert request(port, endpoint + "?profile=one", token=None)[0] == 401
        for query in ("", "?profile=", "?profile=one&profile=two", "?profile=one&extra=1"):
            assert request(port, endpoint + query)[0] == 400
        assert calls == []
        code, body = request(port, endpoint + "?profile=one")
        assert code == 200
        data = json.loads(body)
        assert data["только_чтение"] is True
        assert data["версия_asf"] == "7.0.1.0"
        assert data["плагины"][0]["оценка"] == "загрузка подтверждена"
        assert data["плагины"][0]["источник"].startswith("docs/EVIDENCE/")
        assert calls == [("plugins", "one"), ("instance", "one")]


@pytest.mark.parametrize("instance,expected", [
    ({"состояние": "недоступен", "версия": None}, 200),
    ({"состояние": "доступен", "версия": "private"}, 503),
])
def test_unknown_version_never_claims_compatibility(instance, expected):
    with dashboard(lambda _: [{"название": "ASFEnhance", "версия": "3.0.0.6"}],
                   lambda _: instance) as port:
        code, body = request(port, "/api/steam/asf-plugin-evidence?profile=one")
        assert code == expected
        if code == 200:
            data = json.loads(body)
            assert data["версия_asf"] is None
            assert data["плагины"][0]["оценка"] == "нет данных"
        else:
            assert b"private" not in body


def test_duplicate_plugins_are_rejected_without_raw_data():
    plugins = [{"название": "ASFEnhance", "версия": "3.0.0.6"}] * 2
    with dashboard(lambda _: plugins, lambda _: {"состояние": "доступен", "версия": "7.0.1.0"}) as port:
        code, _ = request(port, "/api/steam/asf-plugin-evidence?profile=one")
        assert code == 503

def test_update_plan_requires_auth_and_never_queries_asf():
    calls = []

    def unavailable(*args):
        calls.append(args)
        raise AssertionError("План не должен обращаться к ASF")

    with dashboard(unavailable, unavailable) as port:
        def post(data, token=TOKEN):
            connection = HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                headers = {"Content-Type": "application/json"}
                if token:
                    headers["Authorization"] = "Bearer " + token
                connection.request("POST", "/api/steam/asf-plugin-update-plan", json.dumps(data).encode(), headers)
                response = connection.getresponse()
                return response.status, response.read()
            finally:
                connection.close()

        payload = {"name": "ASFEnhance", "installed": "3.0.0.5", "candidate": "3.0.0.6", "asf_version": "7.0.1.0"}
        assert post(payload, token=None)[0] == 401
        code, body = post(payload)
        assert code == 200 and json.loads(body)["разрешено_исполнение"] is False
        assert post({**payload, "candidate": "https://example.com"})[0] == 400
        assert post({**payload, "execute": True})[0] == 400
        assert calls == []
