"""Проверки сеансового обновления без сетевых обращений."""
import threading

import pytest

from services.seller_catalog_refresh import CatalogRefresh


class Workspace:
    isolated = False

    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = []

    def require_plugin(self, identity):
        return True

    def secret(self, source):
        return "configured"

    def operations(self):
        return self

    def check_supplier(self, source, currency, confirmed, *, cancelled):
        self.calls.append((source, currency, confirmed))
        self.started.set()
        assert self.release.wait(5)


def test_refresh_requires_confirmation_and_is_stopped_without_waiting_for_network():
    workspace = Workspace()
    refresh = CatalogRefresh(workspace)
    with pytest.raises(ValueError):
        refresh.start("littlefox", "RUB", False)
    workspace.isolated = True
    with pytest.raises(ValueError):
        refresh.start("littlefox", "RUB", True)
    workspace.isolated = False
    try:
        refresh.start("littlefox", "RUB", True)
        assert workspace.started.wait(2)
        with pytest.raises(ValueError):
            refresh.start("littlefox", "RUB", True)
        assert refresh.stop("littlefox")["littlefox"]["state"] == "Останавливается"
    finally:
        workspace.release.set()
        refresh.close()
    assert refresh.status()["littlefox"]["running"] is False
    assert workspace.calls == [("littlefox", "RUB", True)]


def test_new_session_does_not_start_refresh():
    refresh = CatalogRefresh(Workspace())
    assert all(not row["running"] for row in refresh.status().values())
    with pytest.raises(ValueError):
        refresh.stop("unknown")


@pytest.mark.parametrize("source", ["littlefox", "gengine"])
def test_cancelled_read_does_not_contact_provider(source):
    from services.supplier_readonly import SupplierReadError, read_supplier
    def forbidden(*args, **kwargs):
        pytest.fail("Запрос не должен начинаться после отмены")
    with pytest.raises(SupplierReadError, match="остановлено"):
        read_supplier(source, "synthetic", "RUB", get=forbidden, cancelled=lambda: True)
