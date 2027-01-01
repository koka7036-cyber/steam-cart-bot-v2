"""Изоляция хранилищ только для дочерних процессов полного тестового прогона."""
import importlib.abc
import importlib.machinery
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace


class SyntheticCredentials:
    """Память одного процесса. Никакого резервного обращения к Windows."""

    def __init__(self):
        self.connections = {}
        self.vault = {}
        self.persist = None

    def read(self, target):
        return self.connections.get(target, "")

    def write(self, target, secret, *, replace):
        if (not isinstance(secret, str) or not 1 <= len(secret) <= 2048
                or any(not 33 <= ord(c) <= 126 for c in secret)):
            raise ValueError("Проверьте формат ключа. Пробелы и управляющие знаки недопустимы.")
        exists = bool(self.read(target))
        if exists and not replace:
            raise ValueError("Запись уже существует. Она оставлена без изменений.")
        if replace and not exists:
            raise ValueError("Запись не найдена. Сначала подключите FunPay.")
        self.connections[target] = secret

    def get_credential(self, service, username):
        password = self.vault.get((service, username))
        return None if password is None else SimpleNamespace(username=username, password=password)

    def get_password(self, service, username):
        credential = self.get_credential(service, username)
        return None if credential is None else credential.password

    def set_password(self, service, username, password):
        self.vault[(service, username)] = password

    def delete_password(self, service, username):
        self.vault.pop((service, username), None)


def _forbidden(*args, **kwargs):
    raise PermissionError("Системное хранилище недоступно в полном тестовом прогоне.")


class _GuardedLoader(importlib.abc.Loader):
    def __init__(self, loader, configure):
        self.loader, self.configure = loader, configure

    def create_module(self, spec):
        create = getattr(self.loader, "create_module", None)
        return create(spec) if create else None

    def exec_module(self, module):
        self.loader.exec_module(module)
        self.configure(module)

    def __getattr__(self, name):
        return getattr(self.loader, name)


class _GuardedImports(importlib.abc.MetaPathFinder):
    def __init__(self, root):
        self.root = root
        self.store = SyntheticCredentials()

    def configure(self, module):
        if module.__name__ == "services.windows_connection_secrets":
            module._api = _forbidden
            module._read_secret = self.store.read
            module._write_secret = self.store.write
        elif module.__name__ == "services.playerok_credentials":
            module._windows_key = lambda: self.store.read(module.TARGET)
        elif module.__name__ == "services.supplier_delivery_vault":
            def synthetic_backend():
                if module.sys.platform != "win32":
                    raise module.ОшибкаКонфигурацииКлючей("Системный keyring сейчас поддерживается только в Windows")
                return self.store
            module._создать_windows_credential_backend = synthetic_backend
        elif module.__name__ == "services.funpay_listing_reader":
            original = module._read_key

            def synthetic_read_key(path):
                # Старые JSON-конфигурации допустимы только внутри временного корня прогона.
                if not Path(path).resolve().is_relative_to(self.root):
                    raise PermissionError("Конфигурация вне тестового профиля недоступна.")
                return original(path)
            module._read_key = synthetic_read_key

    def find_spec(self, fullname, path=None, target=None):
        if fullname in {"win32cred", "win32ctypes.pywin32.win32cred", "keyring.backends.Windows"}:
            raise ImportError("Системный keyring недоступен в полном тестовом прогоне.")
        if fullname not in {"services.windows_connection_secrets", "services.playerok_credentials",
                            "services.supplier_delivery_vault", "services.funpay_listing_reader"}:
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        if spec is None or spec.loader is None:
            raise ImportError("Не удалось установить изоляцию хранилища.")
        spec.loader = _GuardedLoader(spec.loader, self.configure)
        return spec


def install_credentials_guard(root):
    """Установить до импорта приложения. Прямые обращения к Win32 также запрещены."""
    targets = {"services.windows_connection_secrets", "services.playerok_credentials",
               "services.supplier_delivery_vault", "services.funpay_listing_reader"}
    if targets.intersection(sys.modules):
        raise RuntimeError("Хранилища загружены до установки тестовой изоляции.")

    def audit(event, args):
        if event in ("ctypes.dlsym", "ctypes.dlsym/handle") and len(args) > 1:
            symbol = args[1]
            if isinstance(symbol, bytes):
                symbol = symbol.decode("ascii", errors="replace")
            if isinstance(symbol, str) and symbol.lower().startswith("cred"):
                _forbidden()

    sys.addaudithook(audit)
    sys.meta_path.insert(0, _GuardedImports(Path(root).resolve(strict=True)))
