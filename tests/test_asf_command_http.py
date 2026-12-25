"""Проверка безопасного HTTP-сценария на синтетическом ASF."""
import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер


def test_demo_command_preview_execute_and_history_stays_in_memory(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    demo_storage = tmp_path / "SteamCartManager" / "demo-commands"
    server = создать_демо_сервер(порт=0)
    assert not demo_storage.exists()
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}"

    def request(path, data=None, token=_ДЕМО_ТОКЕН):
        headers = {"Authorization": f"Bearer {token}"}
        encoded = None
        if data is not None:
            encoded = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        req = Request(base + path, data=encoded, headers=headers)
        try:
            with urlopen(req, timeout=3) as response:
                return response.status, json.loads(response.read())
        except HTTPError as exc:
            return exc.code, None

    try:
        assert request("/api/steam/asf-commands", token="bad")[0] == 401
        code, catalog = request("/api/steam/asf-commands")
        assert code == 200 and {item["id"] for item in catalog} == {
            "status", "farming", "farming_queue", "inventory", "instance", "plugins", "freepackages", "freepackages_queue",
        }
        assert all(item["read_only"] for item in catalog)
        code, preview = request("/api/steam/asf-command-preview", {"command": "status", "group": "ДЕМО: Основные"})
        assert code == 200 and preview["profiles"] == ["demo-primary"]
        assert request("/api/steam/asf-farming-plan", {"action": "pause", "profiles": ["demo-primary"]}, token="bad")[0] == 401
        code, farming = request("/api/steam/asf-farming-plan", {"action": "pause_timed", "group": "ДЕМО: Основные", "seconds": 120})
        assert code == 200 and farming["executable"] is False and farming["seconds"] == 120
        assert request("/api/steam/asf-farming-plan", {"action": "pause_timed", "profiles": ["demo-primary"], "seconds": -1})[0] == 400
        assert request("/api/steam/asf-command-execute", {"command": "pause", "profiles": ["demo-primary"], "revision": farming["revision"]})[0] == 400
        assert request("/api/steam/asf-command-history")[1] == []
        assert request("/api/steam/asf-command-history")[1] == []
        assert isinstance(preview["revision"], str) and len(preview["revision"]) == 64
        assert request("/api/steam/asf-command-execute", {"command": "status", "profiles": preview["profiles"]})[0] == 400
        assert request("/api/steam/asf-command-execute", {
            "command": "status", "profiles": preview["profiles"], "revision": "0" * 64,
        })[0] == 400
        assert request("/api/steam/asf-command-history")[1] == []
        code, result = request("/api/steam/asf-command-execute", {
            "command": "status", "profiles": preview["profiles"], "revision": preview["revision"],
        })
        assert code == 200 and result[0]["outcome"] == "успех"
        assert len(request("/api/steam/asf-command-history")[1]) == 1
        code, queue_preview = request("/api/steam/asf-command-preview", {
            "command": "freepackages_queue", "profiles": ["demo-primary"],
        })
        assert code == 200
        code, queue_result = request("/api/steam/asf-command-execute", {
            "command": "freepackages_queue", "profiles": queue_preview["profiles"],
            "revision": queue_preview["revision"],
        })
        assert code == 200 and "Пакетов FreePackages в очереди: 2" in queue_result[0]["summary"]
        assert len(request("/api/steam/asf-command-history")[1]) == 2
        assert request("/api/steam/asf-command-execute", {"command": "transfer", "profiles": ["demo-primary"]})[0] == 400
        assert request("/api/steam/asf-command-execute", {"command": "status", "profiles": ["missing"]})[0] == 400
        assert len(request("/api/steam/asf-command-history")[1]) == 2
        code, plan = request("/api/steam/asf-command-preview", {
            "command": "farming_queue", "profiles": ["demo-primary"],
        })
        assert code == 200
        code, rows = request("/api/steam/asf-command-execute", {
            "command": "farming_queue", "profiles": plan["profiles"], "revision": plan["revision"],
        })
        assert code == 200 and "AppID: 10, 20, 30" in rows[0]["summary"]
        assert len(request("/api/steam/asf-command-history")[1]) == 3
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
    assert not demo_storage.exists()
