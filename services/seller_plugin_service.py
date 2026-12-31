"""Управление доверенными интеграциями панели. Сетевые действия только по запросу."""
from __future__ import annotations

from pathlib import Path
import time

from services.builtin_integrations import INTEGRATIONS, INTEGRATION_INFO, builtin_integration_specs
from services.builtin_plugin_host import BuiltinPluginHost
from services.seller_workspace import _plain

_CHECKABLE = frozenset(("funpay", "playerok", "littlefox", "gengine", "telegram"))


class SellerPluginService:
    def __init__(self, workspace):
        self.workspace = workspace
        path = Path(workspace.root) / "var" / "seller-builtin-plugins.sqlite3"
        _plain(path.parent)
        _plain(path)
        if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError("Недопустимый файл состояния модулей.")
        probes = {source: (lambda source=source: self._supplier_probe(source))
                  for source in ("littlefox", "gengine")}
        def connection_probe(service):
            def probe():
                if workspace.isolated:
                    return False
                workspace._check_connection(service)
                return True
            return probe
        probes.update({identity: connection_probe(service) for identity, service in
                       (("funpay", "funpay_official"), ("playerok", "playerok"), ("telegram", "telegram"))})
        specs = builtin_integration_specs(workspace, read_only_probes=probes)
        self.host = BuiltinPluginHost((s for s in specs if INTEGRATION_INFO[s.id].supported),
                                      path, default_enabled=True, timeout=30)
        self.host.start_enabled()

    def _supplier_probe(self, source):
        # Валюта берётся только из ранее подтверждённого снимка.
        if self.workspace.isolated:
            return False
        operations = self.workspace.operations()
        saved = operations.supplier_catalogs.load(source)
        if not saved or saved.get("currency") not in ("RUB", "USD"):
            return False
        if not operations._supplier_lock.acquire(blocking=False):
            return False
        try:
            if time.monotonic() < operations._supplier_retry.get(source, 0):
                return False
            from services.supplier_readonly import read_supplier, SupplierReadError
            deadline = time.monotonic() + 20
            try:
                read_supplier(source, self.workspace.secret(source), saved["currency"],
                              cancelled=lambda: time.monotonic() >= deadline)
            except ValueError as exc:
                delay = exc.retry_after if isinstance(exc, SupplierReadError) else 0
                operations._supplier_retry[source] = time.monotonic() + (delay or 60)
                return False
            return True
        finally:
            operations._supplier_lock.release()

    def require(self, identity, *, allow_busy=False):
        if identity not in INTEGRATION_INFO or not INTEGRATION_INFO[identity].supported:
            raise ValueError("Для интеграции нет подтверждённого адаптера.")
        if not self.host.is_running(identity, allow_busy=allow_busy):
            raise ValueError("Модуль выключен, занят или не запущен. Проверьте раздел «Плагины».")
        return True

    def list(self):
        states = {row["id"]: row for row in self.host.status()}
        return {"plugins": [
            dict(states.get(info.id, {"id": info.id, "name": info.name, "version": "1.0.0",
                                       "enabled": False, "state": "unavailable",
                                       "message": "Нет подтверждённого адаптера",
                                       "permissions": []}),
                 supported=info.supported, capabilities=list(info.capabilities),
                 limitation=info.limitation, can_check=info.id in _CHECKABLE)
            for info in INTEGRATIONS
        ]}

    def set_enabled(self, identity, enabled, confirm):
        if confirm is not True or type(enabled) is not bool:
            raise ValueError("Подтвердите изменение состояния модуля.")
        info = INTEGRATION_INFO.get(identity) if isinstance(identity, str) else None
        if not info or not info.supported:
            raise ValueError("Для интеграции нет подтверждённого адаптера.")
        if not enabled:
            # Не отключаем адаптер посреди запущенного рабочего процесса.
            if self.workspace._operations and self.workspace._operations.status()["running"]:
                raise ValueError("Сначала остановите сверку заказов.")
            if self.workspace._supplier_refresh and any(
                    item["running"] for item in self.workspace._supplier_refresh.status().values()):
                raise ValueError("Сначала остановите обновление каталогов.")
            if (identity == "telegram" and self.workspace._telegram_process is not None
                    and self.workspace._telegram_process.poll() is None):
                raise ValueError("Сначала остановите помощника Telegram.")
        try:
            self.host.set_enabled(identity, enabled)
        except (RuntimeError, TimeoutError):
            raise ValueError("Состояние модуля не подтверждено. Проверьте журнал и перезапустите приложение.") from None
        return self.list()

    def check(self, identity):
        if not isinstance(identity, str) or identity not in _CHECKABLE:
            raise ValueError("Для этого модуля проверка соединения недоступна.")
        self.require(identity)
        try:
            self.host.check(identity)
        except (RuntimeError, TimeoutError):
            raise ValueError("Проверка не завершена. Повторите позже.") from None
        return self.list()

    def logs(self, identity):
        info = INTEGRATION_INFO.get(identity) if isinstance(identity, str) else None
        if not info or not info.supported:
            raise ValueError("Журнал модуля недоступен.")
        return {"entries": self.host.logs(identity)}

    def close(self):
        self.host.close()
