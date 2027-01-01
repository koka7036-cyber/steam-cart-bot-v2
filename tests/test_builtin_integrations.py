"""Проверки встроенных мостов без сети и доступа к хранилищу ключей."""
from threading import Event, Thread

import pytest

from services.builtin_integrations import (
    BuiltinIntegrationBridge, INTEGRATION_INFO, builtin_integration_specs,
)
from services.builtin_plugin_host import BuiltinPluginHost


class Workspace:
    def __init__(self, isolated=False):
        self.isolated = isolated
        self.calls = []

    def check(self, service):
        self.calls.append(service)
        return {"ignored": True}

    def secret(self, *args):
        raise AssertionError("Ключи не должны читаться мостом")


def test_specs_are_unique_and_lifecycle_never_checks_connections():
    workspace = Workspace()
    specs = builtin_integration_specs(workspace)
    assert {s.id for s in specs} == {"funpay", "playerok", "littlefox", "birgen", "gengine", "steam", "telegram"}
    for spec in specs:
        bridge = spec.factory()
        assert bridge.health() is False
        if spec.id == "birgen":
            with pytest.raises(ValueError):
                bridge.start()
        else:
            bridge.start()
            bridge.start()
            bridge.stop()
            assert bridge.health() is False
    assert workspace.calls == []


def test_only_explicit_health_calls_official_read_checks():
    workspace = Workspace()
    bridges = {s.id: s.factory() for s in builtin_integration_specs(workspace)}
    for identity, service in (("funpay", "funpay_official"), ("playerok", "playerok"), ("telegram", "telegram")):
        bridge = bridges[identity]
        bridge.start()
        assert bridge.health_state == "unchecked"
        assert bridge.health() is True
        assert bridge.health_state == "ok"
        assert workspace.calls[-1] == service
        bridge.stop()
    assert workspace.calls == ["funpay_official", "playerok", "telegram"]


def test_missing_probe_is_not_reported_as_connected():
    specs = builtin_integration_specs(Workspace())
    for spec in specs:
        if spec.id in ("littlefox", "gengine", "steam"):
            bridge = spec.factory()
            bridge.start()
            assert bridge.health_state == "unavailable"
            assert bridge.health() is False
    assert INTEGRATION_INFO["birgen"].supported is False


def test_trusted_probe_requires_true_and_hides_exception():
    def failing_probe():
        raise RuntimeError("credential=private-value")

    specs = builtin_integration_specs(Workspace(), read_only_probes={"littlefox": failing_probe, "gengine": lambda: 1})
    for spec in specs:
        if spec.id in ("littlefox", "gengine"):
            bridge = spec.factory()
            bridge.start()
            assert bridge.health() is False
            assert bridge.health_state == "failed"
            assert "private-value" not in repr(bridge)


def test_isolated_profile_cannot_call_even_injected_probe():
    workspace = Workspace(isolated=True)
    calls = []
    specs = builtin_integration_specs(workspace, read_only_probes={"littlefox": lambda: calls.append(1) or True})
    for spec in specs:
        if spec.id in ("funpay", "playerok", "telegram", "littlefox"):
            bridge = spec.factory()
            bridge.start()
            assert bridge.health() is False
    assert workspace.calls == calls == []


@pytest.mark.parametrize("probes", [{"unknown": lambda: True}, {"birgen": lambda: True}, {"steam": True}])
def test_rejects_unknown_unsupported_and_noncallable_probes(probes):
    with pytest.raises(ValueError):
        builtin_integration_specs(Workspace(), read_only_probes=probes)


def test_stopping_during_probe_does_not_publish_stale_success():
    entered, finish = Event(), Event()

    def probe():
        entered.set()
        assert finish.wait(3)
        return True

    bridge = BuiltinIntegrationBridge(INTEGRATION_INFO["littlefox"], probe)
    bridge.start()
    result = []
    worker = Thread(target=lambda: result.append(bridge.health()))
    worker.start()
    assert entered.wait(3)
    try:
        assert bridge.health() is False
        bridge.stop()
        bridge.start()
    finally:
        finish.set()
        worker.join(3)
    assert result == [False]
    assert bridge.health_state == "unchecked"


def test_host_routes_explicit_check_and_preserves_disabled_state(tmp_path):
    workspace = Workspace()
    specs = builtin_integration_specs(workspace)
    host = BuiltinPluginHost(specs, tmp_path / "plugins.sqlite3")
    try:
        assert all(not row["enabled"] for row in host.status())
        host.set_enabled("funpay", True)
        assert workspace.calls == []
        assert host.check("funpay")["state"] == "healthy"
        assert workspace.calls == ["funpay_official"]
        host.set_enabled("funpay", False)
        with pytest.raises(RuntimeError):
            host.check("funpay")
        with pytest.raises(RuntimeError):
            host.set_enabled("birgen", True)
    finally:
        host.close()


@pytest.mark.parametrize("code,status,delay,expected", [
    ("auth", 401, 5, "Доступ отклонён"),
    ("rate_limit", 429, 12.5, "Повторите через 13 сек."),
    ("network", None, 5, "Проверьте сеть"),
    ("response", None, 5, "неподтверждённый ответ"),
])
def test_health_reports_only_safe_typed_reason(tmp_path, code, status, delay, expected):
    from funpay_official_api import FunPayReadError

    def probe():
        try:
            raise FunPayReadError(code, "secret=private-value", status=status, retry_after=delay)
        except FunPayReadError:
            raise ValueError("secret=other-private-value") from None

    specs = builtin_integration_specs(Workspace(), read_only_probes={"funpay": probe})
    host = BuiltinPluginHost(specs, tmp_path / "plugins.sqlite3")
    try:
        host.set_enabled("funpay", True)
        result = host.check("funpay")
        assert result["state"] == "error" and expected in result["message"]
        assert "private-value" not in str(result) + str(host.logs("funpay"))
    finally:
        host.close()


def test_playerok_rate_limit_and_funpay_chat_description():
    from services.playerok_key_client import PlayerokAccessError

    def probe():
        raise PlayerokAccessError("private-value", 60)

    bridge = BuiltinIntegrationBridge(INTEGRATION_INFO["playerok"], probe)
    bridge.start()
    assert not bridge.health()
    assert "60 сек." in bridge.health_failure.message()
    assert "private-value" not in bridge.health_failure.message()
    bridge.stop()
    assert bridge.health_failure is None
    assert "Чтение известного чата" in INTEGRATION_INFO["funpay"].capabilities
    assert "Список чатов недоступен" in INTEGRATION_INFO["funpay"].limitation


@pytest.mark.parametrize("code,expected", [
    ("Ключ Playerok истёк или отозван", "auth"),
    ("Playerok запретил доступ", "auth"),
    ("Сеть Playerok недоступна", "network"),
    ("неизвестный ответ", "access"),
])
def test_playerok_health_categories(code, expected):
    from services.playerok_key_client import PlayerokAccessError
    from services.builtin_integrations import _health_failure
    assert _health_failure(PlayerokAccessError(code)).code == expected
