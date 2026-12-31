"""Рабочий профиль продавца и безопасная диагностика подключений."""
from __future__ import annotations

import asyncio
import html
import json
import os
from pathlib import Path
import re
import base64
import secrets
import tempfile
import threading
import time
from urllib.parse import urlsplit

from services.windows_connection_secrets import (
    TARGETS, create_connection_secret, read_connection_secret,
)

_MARKER = "steam-cart-workspace-v1"
_SANDBOX_MARKER = "steam-cart-workspace-sandbox-v1"
_ENV = {"telegram": "TG_TOKEN", "funpay": "FUNPAY_GOLDEN_KEY", "funpay_official": "FUNPAY_OFFICIAL_SESSION",
        "playerok": "PLAYEROK_API_KEY",
        "gengine": "GENGINE_API_KEY", "littlefox": "LITTLEFOX_API_KEY"}
_SERVICES = {"telegram": "Telegram", "funpay_official": "FunPay · официальный API",
             "funpay": "FunPay · прежнее подключение", "playerok": "Playerok",
             "steam": "Steam / ASF", "stock": "Склад", "suppliers": "Поставщики"}


class ConnectionCheckError(ValueError):
    """Безопасное сообщение проверки без содержимого ответа или ключа."""


def _plain(path: Path):
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("Профиль должен находиться в обычной локальной папке.")
    if path.exists() and getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
        raise ValueError("Перенаправленные файлы профиля не поддерживаются.")


def initialize_workspace(directory: Path, *, isolated: bool = False) -> Path:
    """Создаёт новый профиль. Чужие каталоги и существующие базы не изменяет."""
    root = Path(directory).expanduser().absolute()
    _plain(root)
    marker = root / ".steam-cart-workspace"
    expected_marker = _SANDBOX_MARKER if isolated else _MARKER
    _plain(marker)
    if root.exists():
        if not root.is_dir() or not marker.is_file() or marker.read_text(encoding="utf-8") != expected_marker:
            raise ValueError("Папка уже существует и не является рабочим профилем Steam Cart Manager.")
        for name in ("products.json", "trading_core.sqlite3", "workspace.json", "var"):
            _plain(root / name)
        if not (root / "trading_core.sqlite3").is_file():
            raise ValueError("База профиля отсутствует. Автоматическое восстановление отключено.")
        return root
    root.mkdir(parents=True, exist_ok=False)
    with (root / "README.md").open("x", encoding="utf-8") as out:
        out.write("# Рабочий профиль Steam Cart Manager\n\nЗдесь хранятся локальный каталог, база и настройки. Ключи находятся в диспетчере учётных данных Windows.\n")
    (root / "var").mkdir()
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    with SQLiteТорговоеХранилище(root / "trading_core.sqlite3"):
        pass
    with marker.open("x", encoding="utf-8") as out:
        out.write(expected_marker)
    return root


class SellerWorkspace:
    def __init__(self, root: Path, *, isolated: bool = False):
        self.root = root
        self.isolated = isolated
        self._lock = threading.RLock()
        self._checks = {}
        self._retry_at = {}
        self._market_lock = threading.Lock()
        self._telegram_process = None
        self._telegram_started = 0
        self._operations = None
        self._accounts = None
        self._supplier_refresh = None
        self._plugins = None

    def plugins(self):
        with self._lock:
            if self._plugins is None:
                from services.seller_plugin_service import SellerPluginService
                self._plugins = SellerPluginService(self)
            return self._plugins

    def require_plugin(self, identity, *, allow_busy=False):
        return self.plugins().require(identity, allow_busy=allow_busy)

    def supplier_refresh(self):
        with self._lock:
            if self._supplier_refresh is None:
                from services.seller_catalog_refresh import CatalogRefresh
                self._supplier_refresh = CatalogRefresh(self)
            return self._supplier_refresh

    def accounts(self):
        with self._lock:
            if self._accounts is None:
                from services.seller_accounts import SellerAccounts
                self._accounts = SellerAccounts(self)
            return self._accounts

    def operations(self):
        with self._lock:
            if self._operations is None:
                from services.seller_operations import SellerOperations
                self._operations = SellerOperations(self)
            return self._operations

    def settings(self):
        path = self.root / "workspace.json"
        _plain(path)
        if not path.exists():
            return {"name": "Мой магазин", "currency": "RUB", "configured": False}
        if not path.is_file() or path.stat().st_size > 8192:
            raise ValueError("Настройки профиля повреждены.")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data) not in ({"name", "currency", "configured"},
                                                          {"name", "currency", "configured", "admin_id"}):
            raise ValueError("Настройки профиля повреждены.")
        self._validate_settings(data["name"], data["currency"])
        if "admin_id" in data:
            self._validate_admin(data["admin_id"])
        if data["configured"] is not True:
            raise ValueError("Настройки профиля повреждены.")
        return data

    @staticmethod
    def _validate_settings(name, currency):
        if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 80
                or any(ord(c) < 32 or ord(c) == 127 for c in name)
                or not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency)):
            raise ValueError("Укажите название магазина и трёхбуквенный код валюты.")

    @staticmethod
    def _validate_admin(admin_id):
        if admin_id is not None and (type(admin_id) is not int or not 1 <= admin_id <= 2**53 - 1):
            raise ValueError("Укажите числовой Telegram ID администратора.")

    def save_settings(self, name, currency, admin_id=None):
        self._validate_settings(name, currency)
        self._validate_admin(admin_id)
        data = {"name": name.strip(), "currency": currency, "configured": True}
        if admin_id is not None:
            data["admin_id"] = admin_id
        with self._lock:
            path = self.root / "workspace.json"
            _plain(path)
            fd, temp = tempfile.mkstemp(prefix=".workspace-", dir=self.root)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as out:
                    json.dump(data, out, ensure_ascii=False)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(temp, path)
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
        return data

    def secret(self, service):
        if service not in TARGETS:
            raise ValueError("Неизвестное подключение.")
        if self.isolated:
            return ""
        # Официальную сессию FunPay храним отдельно в диспетчере Windows.
        value = "" if service == "funpay_official" else os.environ.get(_ENV[service], "").strip()
        if not value and os.name == "nt":
            value = read_connection_secret(service)
        if not value and service == "funpay":
            path = self.root / "funpay_config.json"
            if path.exists():
                from services.funpay_listing_reader import _read_key
                value = _read_key(path)
        if value:
            from log_redaction import register_secret
            register_secret(_ENV[service], value)
        return value

    def create_secret(self, service, value):
        if self.isolated:
            raise ValueError("В тестовом профиле внешние подключения отключены.")
        if service not in TARGETS:
            raise ValueError("Неизвестное подключение.")
        if self.secret(service):
            raise ValueError("Подключение уже настроено. Учётные данные не изменены.")
        if service == "telegram" and (not isinstance(value, str) or not re.fullmatch(r"[0-9]{5,16}:[A-Za-z0-9_-]{20,128}", value)):
            raise ValueError("Проверьте токен Telegram, полученный в BotFather.")
        if service == "funpay_official":
            self._validate_funpay_session(value)
        create_connection_secret(service, value)
        self._checks.pop(service, None)

    @staticmethod
    def _validate_funpay_session(value):
        if (not isinstance(value, str) or not 1 <= len(value) <= 2048
                or any(not 33 <= ord(c) <= 126 or c in ';,\\\"' for c in value)):
            raise ValueError("Проверьте формат сессии FunPay.")

    def replace_funpay_session(self, value, confirmed):
        if self.isolated or confirmed is not True:
            raise ValueError("Замена сессии в этом режиме запрещена.")
        self._validate_funpay_session(value)
        if self._operations is not None and self._operations.status()["running"]:
            raise ValueError("Сначала остановите рабочую сверку заказов.")
        remaining = self._retry_at.get("funpay_official", 0) - time.monotonic()
        if remaining > 0:
            raise ValueError(f"Повторите проверку через {int(remaining) + 1} сек.")
        from funpay_official_api import FunPayOfficialClient, FunPayReadError
        client = FunPayOfficialClient(value)
        try:
            account = client.account()
            if account.get("banned") is not False or account.get("is_seller") is not True:
                raise ValueError("FunPay не подтвердил доступ продавца. Старая сессия сохранена.")
        except FunPayReadError as exc:
            if exc.retry_after:
                self._retry_at["funpay_official"] = time.monotonic() + exc.retry_after
            raise ValueError(str(exc) + " Старая сессия сохранена.") from None
        finally:
            client.close()
        from services.windows_connection_secrets import replace_funpay_official_session
        replace_funpay_official_session(value)
        self._checks.pop("funpay_official", None)
        self._retry_at.pop("funpay_official", None)

    def status(self):
        rows = []
        for key, title in _SERVICES.items():
            if key in TARGETS:
                try:
                    configured = bool(self.secret(key))
                    state = ("Отключено в тестовом профиле" if self.isolated else self._checks.get(
                        key, "Настроено, доступ ещё не проверен" if configured else "Не подключено"))
                except (ValueError, RuntimeError, OSError):
                    configured, state = False, "Не удалось прочитать локальную настройку"
            else:
                configured = False
                state = {"steam": "Настройте экземпляр ASF в разделе Steam и ASF",
                         "stock": ("Тестовый склад использует только синтетические материалы" if self.isolated else
                                   "Защищённое хранилище настроено" if self.vault_environment() else
                                   "Локальная база создана; защищённый склад ещё не настроен"),
                         "suppliers": "Настройте источники в разделе Поставщики"}[key]
            rows.append({"id": key, "title": title, "state": state, "configured": configured})
        running = self._telegram_process is not None and self._telegram_process.poll() is None
        telegram_state = "Остановлен"
        if self._telegram_process is not None:
            path = self.root / "telegram-state.json"
            _plain(path)
            telegram_state = "Запускается" if running else "Помощник остановился. Проверьте подключение."
            if path.is_file() and path.stat().st_mtime >= self._telegram_started and path.stat().st_size <= 1024:
                telegram_state = json.loads(path.read_text(encoding="utf-8")).get("state", telegram_state)
        return {"settings": self.settings(), "services": rows, "profile": str(self.root), "isolated": self.isolated,
                "vault_configured": self.isolated or self.vault_environment() is not None,
                "telegram_running": running, "telegram_state": telegram_state,
                "supplier_refresh": self.supplier_refresh().status()}

    def start_telegram(self, confirmed):
        if self.isolated or confirmed is not True:
            raise ValueError("Запуск Telegram в этом режиме запрещён.")
        self.require_plugin("telegram")
        if not self.settings().get("admin_id") or not self.secret("telegram"):
            raise ValueError("Сначала задайте токен и ID администратора.")
        with self._lock:
            if self._telegram_process is not None and self._telegram_process.poll() is None:
                raise ValueError("Помощник Telegram уже запущен.")
            import subprocess
            import sys
            command = ([sys.executable] if getattr(sys, "frozen", False) else
                       [sys.executable, str(Path(__file__).resolve().parents[1] / "desktop_app.py")])
            import time
            self._telegram_started = time.time()
            self._telegram_process = subprocess.Popen(command + ["--telegram-worker", str(self.root)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return self.status()

    def close(self):
        if self._supplier_refresh is not None:
            self._supplier_refresh.close()
        if self._operations is not None:
            self._operations.stop(timeout=None)
        self._stop_telegram_process()
        if self._plugins is not None:
            self._plugins.close()

    def _stop_telegram_process(self):
        with self._lock:
            process = self._telegram_process
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except __import__("subprocess").TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            self._telegram_process = None

    def open_sandbox(self):
        if self.isolated:
            raise ValueError("Тестовый профиль уже открыт.")
        import subprocess
        import sys
        command = ([sys.executable] if getattr(sys, "frozen", False) else
                   [sys.executable, str(Path(__file__).resolve().parents[1] / "desktop_app.py")])
        subprocess.Popen(command + ["--sandbox"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return {"opened": True}

    def open_vault(self, store):
        from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи
        if self.isolated:
            import hashlib
            # Публичный тестовый ключ предназначен исключительно для синтетических материалов.
            key = hashlib.sha256(b"steam-cart-synthetic-sandbox-v1").digest()
            return ЗашифрованноеХранилищеВыдачи(store, keyring={"sandbox": key},
                текущий_ключ_id="sandbox", проверить_доступ=lambda *_: False)
        from services.supplier_vault_runtime import создать_runtime_vault
        environment = self.vault_environment()
        if environment is None:
            raise ValueError("Сначала настройте защищённое хранилище склада.")
        return создать_runtime_vault(store, проверить_доступ=lambda *_: False, environment=environment)

    def stop_telegram(self):
        self._stop_telegram_process()
        return self.status()

    def vault_environment(self):
        path = self.root / "vault-settings.json"
        _plain(path)
        if not path.exists():
            return None
        if path.stat().st_size > 1024:
            raise ValueError("Настройка склада повреждена.")
        data = json.loads(path.read_text(encoding="utf-8"))
        key_id = data.get("key_id") if isinstance(data, dict) else None
        if (not isinstance(data, dict) or set(data) != {"key_id"} or not isinstance(key_id, str)
                or not re.fullmatch(r"workspace-[0-9a-f]{32}", key_id)):
            raise ValueError("Настройка склада повреждена.")
        return {"STEAM_CART_SUPPLIER_VAULT_ENABLED": "1",
                "STEAM_CART_SUPPLIER_VAULT_KEY_SOURCE": "windows_credential_manager",
                "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID": key_id,
                "STEAM_CART_SUPPLIER_VAULT_KEY_IDS": json.dumps([key_id])}

    def provision_vault(self):
        if self.isolated:
            raise ValueError("Создание ключа Windows отключено в тестовом профиле.")
        from uuid import uuid4
        from services.supplier_delivery_vault import добавить_новый_windows_ключ
        with self._lock:
            if self.vault_environment():
                raise ValueError("Защищённый склад уже настроен. Ключ не изменён.")
            key_id = "workspace-" + uuid4().hex
            добавить_новый_windows_ключ(key_id, base64.b64encode(secrets.token_bytes(32)).decode("ascii"))
            with (self.root / "vault-settings.json").open("x", encoding="utf-8") as out:
                json.dump({"key_id": key_id}, out)
        return self.status()

    def check(self, service):
        if service not in ("telegram", "funpay", "funpay_official", "playerok"):
            raise ValueError("Для этого раздела используйте локальную диагностику.")
        self.require_plugin("funpay" if service in ("funpay", "funpay_official") else service)
        return self._check_connection(service)

    def _check_connection(self, service):
        # Вызывается также мостом healthcheck после проверки состояния модуля.
        if service not in ("telegram", "funpay", "funpay_official", "playerok"):
            raise ValueError("Для этого раздела используйте локальную диагностику.")
        key = self.secret(service)
        if not key:
            raise ValueError("Сначала настройте учётные данные подключения.")
        remaining = self._retry_at.get(service, 0) - time.monotonic()
        if remaining > 0:
            raise ConnectionCheckError(f"Достигнут лимит запросов. Повторите через {int(remaining) + 1} сек.")
        try:
            if service == "funpay_official":
                from funpay_official_api import FunPayOfficialClient
                client = FunPayOfficialClient(key)
                try:
                    account = client.account()
                finally:
                    client.close()
                if account.get("banned") is not False or account.get("is_seller") is not True:
                    raise ConnectionCheckError("FunPay не подтвердил доступ продавца.")
            elif service == "playerok":
                from services.playerok_key_client import PlayerokKeyClient
                async def read():
                    client = PlayerokKeyClient(key)
                    try:
                        await client.get_me()
                    finally:
                        await client.close()
                asyncio.run(read())
            else:
                import requests
                if service == "telegram":
                    url = "https://api.telegram.org/bot" + key + "/getMe"
                    response = requests.get(url, timeout=12, allow_redirects=False)
                else:
                    with requests.Session() as session:
                        session.cookies.set("golden_key", key, domain="funpay.com", path="/", secure=True)
                        response = session.get("https://funpay.com/", timeout=12, allow_redirects=False)
                if response.status_code in (401, 403, 302):
                    raise ConnectionCheckError("Доступ отклонён. Проверьте действительность учётных данных.")
                if response.status_code == 429:
                    delay = response.headers.get("Retry-After", "60")
                    delay = min(3600, max(1, int(delay))) if str(delay).isdigit() else 60
                    self._retry_at[service] = time.monotonic() + delay
                    raise ConnectionCheckError(f"Достигнут лимит запросов. Повторите через {delay} сек.")
                if response.status_code != 200 or len(response.content) > 1024 * 1024:
                    raise ConnectionCheckError("Сервис не подтвердил чтение. Повторите проверку позже.")
                if service == "telegram":
                    body = response.json()
                    if body.get("ok") is not True or not body.get("result", {}).get("id"):
                        raise ConnectionCheckError("Telegram не подтвердил токен.")
                else:
                    match = re.search(r'data-app-data="([^"]+)"', response.text)
                    if not match or not json.loads(html.unescape(match[1])).get("userId"):
                        raise ConnectionCheckError("FunPay не подтвердил авторизацию. Проверьте ключ.")
            self._checks[service] = "Чтение подтверждено"
        except ConnectionCheckError as exc:
            self._checks[service] = "Доступ не подтверждён"
            raise ValueError(str(exc)) from None
        except Exception as exc:
            self._checks[service] = "Ошибка проверки доступа"
            if service == "funpay_official":
                from funpay_official_api import FunPayReadError
                if isinstance(exc, FunPayReadError):
                    if exc.retry_after:
                        self._retry_at[service] = time.monotonic() + exc.retry_after
                    raise ValueError(str(exc)) from None
            from services.playerok_key_client import PlayerokAccessError
            if isinstance(exc, PlayerokAccessError):
                if exc.retry_after:
                    self._retry_at[service] = time.monotonic() + exc.retry_after
                raise ValueError(str(exc)) from None
            raise ValueError("Сервис недоступен. Проверьте сеть и повторите позже.") from None
        return self.status()

    def scenario(self):
        from services.shop_sandbox_scenarios import выполнить_сценарии_магазина
        return {"steps": list(выполнить_сценарии_магазина()), "mode": "isolated_memory"}

    def market_read(self, operation, identity=None):
        """Чтение выполняется только по нажатию. Ответы не записываются в профиль."""
        from services.seller_marketplace_reads import (
            read_funpay_listing, read_playerok_chats, read_playerok_orders, read_playerok_listing,
        )
        services = {"funpay_listing": "funpay", "funpay_official_catalog": "funpay_official",
                    "funpay_official_order": "funpay_official", "playerok_orders": "playerok",
                    "playerok_chats": "playerok", "playerok_messages": "playerok", "playerok_listing": "playerok"}
        if self.isolated or operation not in services:
            raise ValueError("Чтение площадок в этом режиме недоступно.")
        if operation in ("funpay_listing", "funpay_official_order", "playerok_messages", "playerok_listing") and (
                not isinstance(identity, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", identity)):
            raise ValueError("Проверьте номер лота или выберите чат.")
        service = services[operation]
        self.require_plugin("funpay" if service in ("funpay", "funpay_official") else service)
        key = self.secret(service)
        if not key:
            raise ValueError("Сначала подключите площадку.")
        if not self._market_lock.acquire(blocking=False):
            raise ValueError("Чтение уже выполняется. Дождитесь результата.")
        try:
            remaining = self._retry_at.get(service, 0) - time.monotonic()
            if remaining > 0:
                raise ValueError(f"Достигнут лимит запросов. Повторите через {int(remaining) + 1} сек.")
            try:
                if operation in ("funpay_official_catalog", "funpay_official_order"):
                    from funpay_official_api import FunPayOfficialClient
                    client = FunPayOfficialClient(key)
                    try:
                        if operation == "funpay_official_catalog":
                            result = client.catalog()
                        else:
                            orders = client.orders([identity], include=("details", "review"))
                            if identity not in orders:
                                raise ValueError("Заказ не найден или недоступен.")
                            order = orders[identity]
                            result = {k: order.get(k) for k in ("order_uid", "status", "role", "currency", "amount")}
                            result["quantity"] = (order.get("type_data") or {}).get("amount")
                    finally:
                        client.close()
                elif operation == "funpay_listing":
                    if not re.fullmatch(r"[1-9][0-9]{0,14}", identity):
                        raise ValueError()
                    result = read_funpay_listing(self.root, identity, key)
                elif operation == "playerok_orders":
                    result = read_playerok_orders(key)
                elif operation == "playerok_listing":
                    result = read_playerok_listing(key, identity)
                else:
                    result = read_playerok_chats(key, identity if operation == "playerok_messages" else None)
            except Exception as exc:
                if service == "funpay_official":
                    from funpay_official_api import FunPayReadError
                    if isinstance(exc, FunPayReadError):
                        if exc.retry_after:
                            self._retry_at[service] = time.monotonic() + exc.retry_after
                        raise ValueError(str(exc)) from None
                    if isinstance(exc, ValueError):
                        raise ValueError("Проверьте UID заказа FunPay. Заказ может быть недоступен.") from None
                from services.playerok_key_client import PlayerokAccessError
                if isinstance(exc, PlayerokAccessError):
                    if exc.retry_after:
                        self._retry_at[service] = time.monotonic() + exc.retry_after
                    raise ValueError(str(exc)) from None
                raise ValueError("Площадка не подтвердила чтение. Проверьте доступ, номер и сеть.") from None
            return result
        finally:
            self._market_lock.release()
