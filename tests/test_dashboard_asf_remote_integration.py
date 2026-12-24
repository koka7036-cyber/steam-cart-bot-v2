"""Проверки маршрутизации ASF без доступа к сети и торговым операциям."""
from types import SimpleNamespace
import json

import pytest

import dashboard_local
import desktop_app
import steam_asf
from services.asf_remote_instances import load_remote_instances
from services.desktop_runtime_paths import project_runtime_profile


class Response:
    status_code = 200
    headers = {}

    def __init__(self, value):
        self.value = value

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield json.dumps(self.value).encode("utf-8")

    def close(self):
        pass


class Transport:
    def __init__(self):
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return Response({"Success": True, "Result": {"Version": "7.0.0.0"}})

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return Response({"Success": True, "Result": "готово"})


def test_remote_status_is_explicit_and_never_uses_local_ipc(tmp_path, monkeypatch):
    config = tmp_path / "remote.json"
    config.write_text(json.dumps({"экземпляры": [{
        "id": "east", "название": "Восток",
        "адрес": "https://asf.example.test/Api/Command",
        "переменная_пароля": "ASF_REMOTE_EAST_PASSWORD", "боты": ["Storage"],
    }]}, ensure_ascii=False), encoding="utf-8")
    transport = Transport()
    registry = load_remote_instances(config, environment={"ASF_REMOTE_EAST_PASSWORD": "private-secret"}, transport=transport)
    captured = {}
    monkeypatch.setattr(dashboard_local, "создать_сервер", lambda snapshot, token, **kwargs: captured.update(kwargs) or object())
    dashboard_local.создать_локальный_сервер(tmp_path, порт=0, каталог_проекта=tmp_path, удалённые_экземпляры_asf=registry)
    assert not transport.calls
    assert captured["поставщик_удалённых_asf"]() == ({"id": "east", "название": "Восток", "боты": ("Storage",)},)
    assert captured["проверка_удалённого_asf"]("east") == {"состояние": "доступен", "версия": "7.0.0.0"}
    assert transport.calls[0][0] == "https://asf.example.test/Api/ASF"
    assert transport.calls[0][1]["allow_redirects"] is False
    assert transport.calls[0][1]["headers"] == {"Authentication": "private-secret"}
    with pytest.raises(ValueError):
        captured["проверка_удалённого_asf"]("missing")
    assert len(transport.calls) == 1
    assert (tmp_path / "var/desktop-runtime/local/asf-command-history.sqlite3").is_file()
    assert (tmp_path / "var/desktop-runtime/README.md").is_file()


def test_dashboard_functions_route_registered_and_fallback(monkeypatch):
    class Client:
        def __init__(self, tag):
            self.tag = tag
        def __getattr__(self, method):
            return lambda *args: (self.tag, method, args)

    remote, local = Client("remote"), Client("local")
    monkeypatch.setattr(steam_asf, "_создать_read_only_клиент_asf_для_бота",
                        lambda name, **kwargs: kwargs.get("client_factory", lambda _: None)(name) or local)
    factory = lambda name: remote if name.casefold() == "storage" else None
    methods = [
        (steam_asf.get_bot_status_for_dashboard, "get_bot_status"),
        (steam_asf.get_inventory_for_dashboard, "get_inventory"),
        (steam_asf.get_instance_status_for_dashboard, "get_instance_status"),
        (steam_asf.get_farming_status_for_dashboard, "get_farming_status"),
        (steam_asf.get_plugins_for_dashboard, "get_plugins"),
        (steam_asf.get_freepackages_version_for_dashboard, "get_freepackages_version"),
        (steam_asf.get_freepackages_queue_status_for_dashboard, "get_freepackages_queue_status"),
    ]
    for reader, method in methods:
        assert reader("Storage", client_factory=factory)[:2] == ("remote", method)
        assert reader("Other", client_factory=factory)[:2] == ("local", method)
    assert steam_asf.check_steam_id_binding_for_dashboard("Storage", "123", client_factory=factory) == (
        "remote", "check_steam_id_binding", ("Storage", "123"),
    )


def test_verified_inventory_routes_both_source_and_recipient(monkeypatch):
    import services.steam_profile_snapshot_source as source
    import services.steam_asf_inventory_adapter as adapter
    events = []

    class Client:
        def check_steam_id_binding(self, name, owner):
            events.append(("identity", name))
        def get_inventory(self, name):
            events.append(("inventory", name))
            return {}

    clients = {"Source": Client(), "Target": Client()}
    monkeypatch.setattr(steam_asf, "_создать_read_only_клиент_asf_для_бота",
                        lambda name, *, client_factory=None: client_factory(name))
    monkeypatch.setattr(source, "подтвердить_владельца_steam",
                        lambda check, name, owner: check(name, owner))
    monkeypatch.setattr(adapter, "validate_asf_reconciliation_page", lambda page: None)
    def read_batch(config, check, inventory):
        check("Source", "76561198000000001")
        inventory("Source")
        return SimpleNamespace(снимки=[SimpleNamespace(steamid64="76561198000000001")])
    monkeypatch.setattr(source, "прочитать_подтверждённые_снимки_профилей_steam", read_batch)
    snapshot = steam_asf.get_verified_inventory_for_dashboard(
        "profile", {"asf_bot": "Source", "steam_id": "76561198000000001"},
        recipient={"asf_bot": "Target", "steam_id": "76561198000000002"},
        client_factory=clients.get,
    )
    assert snapshot.steamid64 == "76561198000000001"
    assert events == [("identity", "Target"), ("identity", "Source"), ("inventory", "Source"),
                      ("identity", "Source"), ("identity", "Target")]


def test_remote_option_requires_local():
    with pytest.raises(SystemExit) as exc:
        desktop_app.main(["--asf-remote-instances", "remote.json"])
    assert exc.value.code == 2


def test_project_runtime_rejects_redirected_history(tmp_path):
    profile = project_runtime_profile(tmp_path, True)
    profile.mkdir()
    target = tmp_path / "other.sqlite3"
    target.write_bytes(b"untouched")
    try:
        (profile / "asf-command-history.sqlite3").symlink_to(target)
    except OSError:
        pytest.skip("Создание символических ссылок недоступно")
    with pytest.raises(ValueError):
        project_runtime_profile(tmp_path, True)
    assert target.read_bytes() == b"untouched"


def test_route_preview_passes_factory_to_identity_and_inventory(tmp_path, monkeypatch):
    import services.steam_set_product_rules as rules_module

    captured, calls = {}, []
    registry = SimpleNamespace(client_for_bot=lambda name: None, list_public=lambda: ())
    monkeypatch.setattr(dashboard_local, "создать_сервер", lambda snapshot, token, **kwargs: captured.update(kwargs) or object())
    dashboard_local.создать_локальный_сервер(tmp_path, порт=0, каталог_проекта=tmp_path, удалённые_экземпляры_asf=registry)
    (tmp_path / "steam_set_rules.json").write_text("{}", encoding="utf-8")
    (tmp_path / "steam_accounts.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(dashboard_local, "load_catalog", lambda path: [SimpleNamespace(product_id="P", name="Товар")])
    monkeypatch.setattr(dashboard_local, "загрузить_аккаунты", lambda path: {"accounts": {}})
    monkeypatch.setattr(rules_module.SteamSetProductRules, "загрузить", lambda *args: SimpleNamespace(товары=lambda: ("P",)))

    def read_identity(name, owner, *, client_factory):
        calls.append(("identity", name, client_factory))
    def read_inventory(name, *, client_factory):
        calls.append(("inventory", name, client_factory))
    monkeypatch.setattr(steam_asf, "check_steam_id_binding_for_dashboard", read_identity)
    monkeypatch.setattr(steam_asf, "get_inventory_for_dashboard", read_inventory)

    class StopBatch(Exception):
        pass
    def read_batch(config, check, inventory):
        check("Source", "1")
        check("Target", "2")
        inventory("Source")
        inventory("Target")
        raise StopBatch
    monkeypatch.setattr(dashboard_local, "прочитать_подтверждённые_снимки_профилей_steam", read_batch)
    with pytest.raises(StopBatch):
        captured["поставщик_предпросмотра_маршрута_steam"]("P", 1)
    assert [(kind, name) for kind, name, _ in calls] == [
        ("identity", "Source"), ("identity", "Target"), ("inventory", "Source"), ("inventory", "Target")]
    assert all(factory == registry.client_for_bot for _, _, factory in calls)
