"""Допустимые операции чтения ASF и журнал без исходных ответов IPC."""
from __future__ import annotations

import math
import hashlib
import json
import re
import sqlite3
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from queue import Empty, Queue
from types import MappingProxyType

from services.asf_read_only_client import safe_asf_plugin_field, valid_asf_instance_version


COMMANDS = {
    "status": ("Состояние аккаунта", "Проверить ответ ASF для выбранного аккаунта."),
    "farming": ("Состояние фарма", "Посмотреть подключение и количество игр в очереди."),
    "inventory": ("Снимок инвентаря", "Прочитать количество карточек без передачи товаров."),
    "instance": ("Версия ASF", "Проверить доступность IPC и версию экземпляра."),
    "plugins": ("Список плагинов", "Прочитать названия и версии загруженных плагинов."),
    "freepackages": ("Версия FreePackages", "Проверить версию загруженного FreePackages без активации пакетов."),
}
_FREEPACKAGES_VERSION = re.compile(r"FreePackages ([0-9]{1,6}(?:\.[0-9]{1,6}){1,3})\Z")


def _name(value):
    return (isinstance(value, str) and 0 < len(value) <= 80
            and value == value.strip()
            and not any(unicodedata.category(char).startswith("C") for char in value))


def _count(value):
    if type(value) is not int or not 0 <= value <= 100_000_000:
        raise ValueError("Некорректное количество")
    return value


def _profile_revision(accounts, selected):
    bindings = []
    for profile in selected:
        account = accounts[profile]
        if not isinstance(account, dict):
            raise ValueError("Некорректная привязка профиля ASF")
        fields = [account.get(key) for key in ("asf_bot", "steam_id", "группа", "display_name")]
        if any(value is not None and not isinstance(value, str) for value in fields):
            raise ValueError("Некорректная привязка профиля ASF")
        bindings.append([profile, *fields])
    encoded = json.dumps(bindings, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _profile_bindings(accounts, selected):
    """Зафиксировать минимальные данные профиля для одного IPC-запроса."""
    bindings = {}
    for profile in selected:
        account = accounts.get(profile)
        if not isinstance(account, dict):
            raise ValueError("Некорректная привязка профиля ASF")
        bindings[profile] = MappingProxyType({
            "asf_bot": account.get("asf_bot"),
            "steam_id": account.get("steam_id"),
            "группа": account.get("группа"),
            "display_name": account.get("display_name"),
        })
    return bindings


def _summary(command, value):
    """В журнал попадают только собственные тексты, числа и проверенная версия."""
    if command == "status":
        if not isinstance(value, (tuple, list)) or len(value) != 2 or type(value[0]) is not bool:
            raise ValueError("Некорректный статус")
        return ("успех", "ASF ответил на запрос.") if value[0] else ("недоступен", "ASF не подтвердил состояние.")
    if command == "plugins":
        if not isinstance(value, (tuple, list)) or len(value) > 256:
            raise ValueError("Некорректный список плагинов")
        for plugin in value:
            if (not isinstance(plugin, dict) or set(plugin) != {"название", "версия"}
                    or safe_asf_plugin_field(plugin["название"]) is None
                    or safe_asf_plugin_field(plugin["версия"], version=True) is None):
                raise ValueError("Некорректный плагин")
        return "успех", f"Загружено плагинов: {len(value)}."
    if command == "freepackages":
        if not isinstance(value, (tuple, list)) or len(value) != 2 or type(value[0]) is not bool:
            raise ValueError("Некорректный ответ FreePackages")
        if not value[0]:
            return "недоступен", "FreePackages не подтвердил версию. Проверьте, загружен ли плагин ASF."
        result = value[1]
        match = _FREEPACKAGES_VERSION.fullmatch(result.strip()) if isinstance(result, str) and len(result) <= 128 else None
        if match is None or not valid_asf_instance_version(match.group(1)):
            raise ValueError("Некорректный ответ FreePackages")
        return "успех", f"Версия FreePackages: {match.group(1)}."
    if not isinstance(value, dict):
        raise ValueError("Некорректный ответ")
    if command == "instance":
        if value.get("состояние") in {"доступен", "демо"} and valid_asf_instance_version(value.get("версия")):
            return "успех", f"Версия ASF: {value['версия']}."
        if value.get("состояние") in {"нет доступа", "недоступен", "неверный ответ"} and value.get("версия") is None:
            return "недоступен", "IPC не подтвердил версию ASF."
        raise ValueError("Некорректная версия")
    if command == "inventory":
        total = _count(value.get("количество_карточек"))
        if type(value.get("список_обрезан")) is not bool:
            raise ValueError("Не подтверждена полнота снимка")
        return "успех", f"Карточек в снимке: {total}." + (" Список неполный." if value["список_обрезан"] else "")
    connected, state = value.get("подключено"), value.get("состояние_фарма")
    if type(connected) is not bool:
        raise ValueError("Некорректное подключение")
    if not connected and state == "не подтверждено":
        return "недоступен", "Подключение аккаунта не подтверждено."
    if ((connected and state not in {"активен", "приостановлен", "не активен"})
            or (not connected and state != "демо")):
        raise ValueError("Некорректное состояние фарма")
    current, queued = _count(value.get("игр_сейчас")), _count(value.get("игр_в_очереди"))
    return "успех", f"Фарм: {state}. Игр сейчас: {current}, в очереди: {queued}."


class AsfCommandCenter:
    """Read-only диспетчер; пути хранения определяет приложение, не HTTP-клиент.

    Таймаут ограничивает всю группу. Зависший callback не отменяется принудительно,
    но не может изменить журнал; одновременно допускаются только четыре callback.
    """

    def __init__(self, profiles, readers, history_path, *, timeout=20):
        if (set(readers) - COMMANDS.keys() or any(not callable(reader) for reader in readers.values())
                or not callable(profiles) or type(timeout) not in {int, float}
                or not math.isfinite(timeout) or timeout <= 0 or timeout > 60):
            raise ValueError("Некорректная настройка центра команд")
        self._profiles = profiles
        self._readers = dict(readers)
        self._timeout = timeout
        self._slots = threading.BoundedSemaphore(4)
        self._lock = threading.Lock()
        self._path = Path(history_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._path) as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS asf_command_history (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, command TEXT NOT NULL, profile TEXT NOT NULL, outcome TEXT NOT NULL, summary TEXT NOT NULL)")

    def catalog(self):
        return [{"id": key, "name": name, "description": description, "read_only": True,
                 "available": key in self._readers} for key, (name, description) in COMMANDS.items()]

    def preview(self, command, profiles=None, *, group=None):
        if not isinstance(command, str) or command not in self._readers:
            raise ValueError("Команда недоступна")
        config = self._profiles()
        accounts = config.get("accounts") if isinstance(config, dict) else None
        if not isinstance(accounts, dict):
            raise ValueError("Список профилей недоступен")
        if group is not None:
            if profiles is not None or not _name(group):
                raise ValueError("Нужен профиль или группа")
            profiles = sorted(key for key, account in accounts.items()
                              if isinstance(account, dict) and account.get("группа") == group)
        if (not isinstance(profiles, list) or not 1 <= len(profiles) <= 16
                or any(not _name(profile) or profile not in accounts for profile in profiles)
                or len(set(profiles)) != len(profiles)):
            raise ValueError("Выберите от одного до шестнадцати известных профилей без повторений")
        return {"command": command, "name": COMMANDS[command][0], "profiles": list(profiles),
                "read_only": True, "revision": _profile_revision(accounts, profiles)}

    def _invoke(self, reader, profile, binding, queue):
        try:
            queue.put((True, reader(profile, binding)))
        except TimeoutError:
            queue.put((False, "timeout"))
        except Exception:
            queue.put((False, None))
        finally:
            self._slots.release()

    def execute(self, command, profiles, *, group=None, revision=None):
        plan = self.preview(command, profiles)
        selected = plan["profiles"]
        if group is not None and self.preview(command, group=group)["profiles"] != selected:
            raise ValueError("Состав группы изменился после предпросмотра")
        if revision is not None and (not isinstance(revision, str) or revision != plan["revision"]):
            raise ValueError("Привязка профиля ASF изменилась после предпросмотра")
        config = self._profiles()
        accounts = config.get("accounts") if isinstance(config, dict) else None
        if not isinstance(accounts, dict):
            raise ValueError("Список профилей недоступен")
        if group is not None:
            current_group = sorted(key for key, account in accounts.items()
                                  if isinstance(account, dict) and account.get("группа") == group)
            if current_group != selected:
                raise ValueError("Состав группы изменился после предпросмотра")
        bindings = _profile_bindings(accounts, selected)
        if revision is not None and _profile_revision(accounts, selected) != revision:
            raise ValueError("Привязка профиля ASF изменилась после предпросмотра")
        deadline = time.monotonic() + self._timeout
        rows = []
        for profile in selected:
            outcome, summary = "таймаут", "Время ожидания ответа истекло."
            remaining = deadline - time.monotonic()
            if remaining > 0:
                if self._slots.acquire(blocking=False):
                    queue = Queue(maxsize=1)
                    thread = threading.Thread(target=self._invoke, args=(self._readers[command], profile, bindings[profile], queue), daemon=True)
                    try:
                        thread.start()
                    except Exception:
                        self._slots.release()
                        raise
                    try:
                        success, value = queue.get(timeout=remaining)
                        if success:
                            outcome, summary = _summary(command, value)
                        elif value == "timeout":
                            outcome, summary = "таймаут", "Время ожидания ответа истекло."
                        else:
                            outcome, summary = "ошибка", "Не удалось прочитать данные ASF."
                    except Empty:
                        pass
                    except (ValueError, TypeError, KeyError):
                        outcome, summary = "ошибка", "Ответ ASF не прошёл проверку."
                else:
                    outcome, summary = "занят", "Предыдущие запросы ещё ожидают ответа."
            stale = False
            if revision is not None:
                try:
                    current = self.preview(command, selected)
                    stale = current["revision"] != revision
                    if group is not None and self.preview(command, group=group)["profiles"] != selected:
                        stale = True
                except Exception:
                    stale = True
            if stale:
                outcome = "изменён"
                summary = "Привязка или список профилей изменились либо недоступны. Откройте новый предпросмотр."
            row = {"timestamp": datetime.now(timezone.utc).isoformat(), "command": command,
                   "profile": profile, "outcome": outcome, "summary": summary}
            with self._lock, sqlite3.connect(self._path) as connection:
                connection.execute("INSERT INTO asf_command_history (timestamp, command, profile, outcome, summary) VALUES (?, ?, ?, ?, ?)", tuple(row.values()))
                connection.execute("DELETE FROM asf_command_history WHERE id NOT IN (SELECT id FROM asf_command_history ORDER BY id DESC LIMIT 1000)")
            rows.append(row)
            if stale:
                break
        return rows

    def history(self):
        with self._lock, sqlite3.connect(self._path) as connection:
            connection.row_factory = sqlite3.Row
            return [dict(row) for row in connection.execute("SELECT timestamp, command, profile, outcome, summary FROM asf_command_history ORDER BY id DESC LIMIT 100")]
