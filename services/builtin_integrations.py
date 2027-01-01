"""Встроенные интеграции панели. Фабрики никогда не запускают сетевые операции.

Проверка соединения выполняется только по явному вызову health(). Переданные
проверки должны быть доверенными, только для чтения и соблюдать лимиты API.
Модуль не получает учётные данные и не запускает фоновые процессы.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from threading import Lock
from types import MappingProxyType
from typing import Any

from services.builtin_plugin_host import HealthFailure


def _health_failure(error):
    # Обёртка проверки подключения может скрывать исходную ошибку через `from None`.
    # Используем только типы и ограниченные числовые поля, без str(error).
    from funpay_official_api import FunPayReadError
    from services.playerok_key_client import PlayerokAccessError
    seen = set()
    while error is not None and id(error) not in seen and len(seen) < 8:
        seen.add(id(error))
        if isinstance(error, (FunPayReadError, PlayerokAccessError)):
            delay = error.retry_after
            if isinstance(error, FunPayReadError):
                if error.code == "auth" or error.status in (401, 403):
                    return HealthFailure("auth")
                if error.code == "network":
                    return HealthFailure("network")
                if error.code == "response":
                    return HealthFailure("response")
                limited = error.code in ("rate_limit", "backoff")
            else:
                # Адаптер создаёт только эти фиксированные коды без текста ответа API.
                if error.code in ("Ключ Playerok истёк или отозван", "Playerok запретил доступ"):
                    return HealthFailure("auth")
                if error.code == "Сеть Playerok недоступна":
                    return HealthFailure("network")
                limited = delay is not None
            if limited and type(delay) in (int, float) and 0 < delay <= 3600:
                import math
                return HealthFailure("rate_limit", math.ceil(delay))
            if isinstance(error, FunPayReadError) and limited:
                return HealthFailure("rate_limit")
            return HealthFailure("access")
        error = error.__cause__ or error.__context__
    return HealthFailure("access")


@dataclass(frozen=True)
class IntegrationInfo:
    id: str
    name: str
    permissions: tuple[str, ...]
    capabilities: tuple[str, ...]
    limitation: str = ""
    supported: bool = True


INTEGRATIONS = (
    IntegrationInfo("funpay", "FunPay · официальный API", ("catalog.read", "orders.read"),
                    ("Профиль продавца", "Каталог", "Заказы", "События", "Чтение известного чата"),
                    "Список чатов недоступен. Изменения и legacy-авторизация не запускаются."),
    IntegrationInfo("playerok", "Playerok", ("catalog.read", "orders.read"),
                    ("Профиль продавца", "Лоты", "Заказы", "Чтение чатов"),
                    "Доступ ограничен методами официального API."),
    IntegrationInfo("littlefox", "LittleFox", ("catalog.read",), ("Каталог",)),
    IntegrationInfo("birgen", "Birgen", (), (),
                    "Подтверждённый адаптер не подключён.", supported=False),
    IntegrationInfo("gengine", "G-Engine", ("catalog.read",), ("Каталог",)),
    IntegrationInfo("steam", "Steam / ASF", ("inventory.read",), ("Чтение состояния ASF", "Инвентарь"),
                    "Выдача и обмены отключены."),
    IntegrationInfo("telegram", "Telegram", (), ("Проверка бота",),
                    "Отправка сообщений и запуск бота не выполняются проверкой."),
)
INTEGRATION_INFO = MappingProxyType({item.id: item for item in INTEGRATIONS})


class BuiltinIntegrationBridge:
    """Локальный жизненный цикл регистрации; не управляет торговлей и синхронизацией."""

    def __init__(self, info: IntegrationInfo, probe: Callable[[], bool] | None = None):
        self.info = info
        self._probe = probe
        self._lock = Lock()
        self._checking = Lock()
        self._running = False
        self._generation = 0
        self._health_state = "disabled"
        self._health_failure = None

    @property
    def health_state(self) -> str:
        """Безопасный код последней проверки без ответа API и текста исключения."""
        with self._lock:
            return self._health_state

    @property
    def health_failure(self):
        with self._lock:
            return self._health_failure

    def start(self) -> None:
        if not self.info.supported:
            raise ValueError("Для интеграции нет подтверждённого адаптера.")
        with self._lock:
            if not self._running:
                self._generation += 1
                self._running = True
                self._health_state = "unchecked" if self._probe else "unavailable"
                self._health_failure = None

    def stop(self) -> None:
        with self._lock:
            self._generation += 1
            self._running = False
            self._health_state = "disabled"
            self._health_failure = None

    def health(self) -> bool:
        # Одновременные нажатия не создают повторных запросов к одному API.
        if not self._checking.acquire(blocking=False):
            return False
        try:
            with self._lock:
                if not self._running or self._probe is None:
                    return False
                generation, probe = self._generation, self._probe
            try:
                ok = probe() is True
                failure = None if ok else HealthFailure("access")
            except Exception as exc:
                ok = False
                failure = _health_failure(exc)
            with self._lock:
                if not self._running or generation != self._generation:
                    return False
                self._health_state = "ok" if ok else "failed"
                self._health_failure = failure
                return ok
        finally:
            self._checking.release()


def builtin_integration_specs(workspace: Any, *, read_only_probes: Mapping[str, Callable[[], bool]] | None = None):
    """Создать статический список спецификаций для BuiltinPluginHost.

    `read_only_probes` содержит только доверенные функции приложения. Указанная
    функция вызывается исключительно при явной проверке. Для поставщиков и ASF
    без безопасной конфигурации проверка остаётся недоступной.
    """
    from services.builtin_plugin_host import BuiltinPluginSpec

    probes = dict(read_only_probes or {})
    for key, probe in probes.items():
        if key not in INTEGRATION_INFO or not INTEGRATION_INFO[key].supported or not callable(probe):
            raise ValueError("Неизвестная или неподдерживаемая проверка интеграции.")

    def workspace_probe(service: str) -> Callable[[], bool]:
        def check() -> bool:
            if getattr(workspace, "isolated", True):
                return False
            workspace.check(service)
            return True
        return check

    defaults = {"funpay": "funpay_official", "playerok": "playerok", "telegram": "telegram"}
    for identity, service in defaults.items():
        probes.setdefault(identity, workspace_probe(service))

    def factory(info: IntegrationInfo):
        def create() -> BuiltinIntegrationBridge:
            # Даже инъецированная проверка не запускается в изолированном профиле.
            probe = probes.get(info.id)
            if getattr(workspace, "isolated", True):
                probe = None
            return BuiltinIntegrationBridge(info, probe)
        return create

    return tuple(BuiltinPluginSpec(id=info.id, name=info.name, version="1.0.0", api_version=1,
                                   permissions=info.permissions, factory=factory(info))
                 for info in INTEGRATIONS)
