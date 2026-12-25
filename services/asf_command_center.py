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
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from queue import Empty, Queue
from types import MappingProxyType

from services.asf_read_only_client import safe_asf_plugin_field, valid_asf_instance_version, valid_asf_exact_bot_name


COMMANDS = {
    "status": ("Состояние аккаунта", "Проверить ответ ASF для выбранного аккаунта."),
    "farming": ("Состояние фарма", "Посмотреть подключение и количество игр в очереди."),
    "farming_queue": ("Очередь фарма", "Прочитать количество игр и первые 16 AppID без изменения фарма."),
    "inventory": ("Снимок инвентаря", "Прочитать количество карточек без передачи товаров."),
    "instance": ("Версия ASF", "Проверить доступность IPC и версию экземпляра."),
    "plugins": ("Список плагинов", "Прочитать названия и версии загруженных плагинов."),
    "freepackages": ("Версия FreePackages", "Проверить версию загруженного FreePackages без активации пакетов."),
    "freepackages_queue": ("Очередь FreePackages", "Прочитать состояние очереди без изменения или активации пакетов."),
}
_FREEPACKAGES_VERSION = re.compile(r"FreePackages ([0-9]{1,6}(?:\.[0-9]{1,6}){1,3})\Z")
_FREEPACKAGES_QUEUE_STATUS = (
    re.compile(r"(?P<queued>[0-9]{1,9}) free packages queued\. (?P<used>[0-9]{1,9})/(?P<limit>[0-9]{1,9}) activations used\."),
    re.compile(r"Бесплатных пакетов в очереди: (?P<queued>[0-9]{1,9})\. Активаций использовано: (?P<used>[0-9]{1,9})/(?P<limit>[0-9]{1,9})\."),
)
_FREEPACKAGES_QUEUE_DETAILS = (
    (re.compile(r"Activations are now paused as the account is being used to play a game\."), "paused"),
    (re.compile(r"Activations are now paused as the bot is farming cards\."), "paused"),
    (re.compile(r"Activations will resume at [^\.\r\n]{1,32}\."), "limited"),
    (re.compile(r"(?P<apps>[0-9]{1,9}) apps and (?P<packages>[0-9]{1,9}) packages discovered but not processed yet\."), "discovered"),
    (re.compile(r"Removing (?P<removing>[0-9]{1,9}) packages\."), "removing"),
    (re.compile(r"Активации приостановлены - на аккаунте запущена игра\."), "paused"),
    (re.compile(r"Активации приостановлены - бот фармит карточки\."), "paused"),
    (re.compile(r"Активации продолжатся в [^\.\r\n]{1,32}\."), "limited"),
    (re.compile(r'Обнаружены, но ещё не обработаны приложения в количестве: "(?P<apps>[0-9]{1,9})" и пакеты числом: "(?P<packages>[0-9]{1,9})"\.'), "discovered"),
    (re.compile(r"Удалено пакетов: (?P<removing>[0-9]{1,9})\."), "removing"),
)


def _name(value):
    return (isinstance(value, str) and 0 < len(value) <= 80
            and value == value.strip()
            and not any(unicodedata.category(char).startswith("C") for char in value))


def _asf_bot_target(value):
    return (
        isinstance(value, str) and 0 < len(value) <= 128 and value == value.strip()
        and value not in {".", ".."}
        and not any(char.isspace() or char in "\r\n;|&<>/\\" for char in value)
    )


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


def _freepackages_queue_summary(value, expected_bot_name):
    if not isinstance(value, str) or not 0 < len(value) <= 4096:
        raise ValueError("Некорректный ответ очереди FreePackages")
    if not _asf_bot_target(expected_bot_name):
        raise ValueError("Некорректная привязка очереди FreePackages")
    response = value.strip()
    prefix = f"<{expected_bot_name}> "
    if not response.startswith(prefix) or "\r" in response or "\n" in response:
        raise ValueError("Ответ очереди FreePackages не соответствует выбранному профилю")
    body = response[len(prefix):]
    primary = [pattern.search(body) for pattern in _FREEPACKAGES_QUEUE_STATUS]
    primary = [match for match in primary if match is not None]
    if len(primary) != 1:
        raise ValueError("Не распознано состояние очереди FreePackages")
    match = primary[0]
    queued, used, limit = (int(match.group(key)) for key in ("queued", "used", "limit"))
    for count in (queued, used, limit):
        _count(count)
    if limit == 0 or used > limit:
        raise ValueError("Некорректные счётчики очереди FreePackages")

    remainder = body[:match.start()] + " " + body[match.end():]
    details = set()
    detail_counts = {"discovered": None, "removing": None}
    for pattern, kind in _FREEPACKAGES_QUEUE_DETAILS:
        matches = list(pattern.finditer(remainder))
        if len(matches) > 1:
            raise ValueError("Повторные сведения очереди FreePackages")
        if not matches:
            continue
        details.add(kind)
        if kind == "discovered":
            detail_counts[kind] = tuple(int(item) for item in matches[0].groups() if item is not None)
        elif kind == "removing":
            detail_counts[kind] = int(matches[0].group("removing")) if "removing" in pattern.groupindex else None
        remainder = pattern.sub(" ", remainder, count=1)
    if remainder.strip():
        raise ValueError("Ответ очереди FreePackages содержит неизвестные сведения")
    if detail_counts["discovered"] is not None:
        for count in detail_counts["discovered"]:
            _count(count)
    if detail_counts["removing"] is not None:
        _count(detail_counts["removing"])

    summary = f"Пакетов FreePackages в очереди: {queued}; активаций использовано {used} из {limit}."
    if "paused" in details:
        summary += " Активации приостановлены."
    if "limited" in details:
        summary += " Действует временной лимит активаций."
    if detail_counts["discovered"] is not None:
        apps, packages = detail_counts["discovered"]
        summary += f" Ожидают обработки: приложений — {apps}, пакетов — {packages}."
    if detail_counts["removing"] is not None:
        summary += f" На обработке удаления: пакетов — {detail_counts['removing']}."
    return summary


def _summary(command, value, binding=None):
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
    if command == "freepackages_queue":
        if not isinstance(value, (tuple, list)) or len(value) != 2 or type(value[0]) is not bool:
            raise ValueError("Некорректный ответ очереди FreePackages")
        if not value[0]:
            return "недоступен", "FreePackages не подтвердил очередь. Проверьте подключение профиля и загрузку плагина."
        return "успех", _freepackages_queue_summary(
            value[1], binding.get("asf_bot") if isinstance(binding, Mapping) else None,
        )
    if not isinstance(value, dict):
        raise ValueError("Некорректный ответ")
    if command == "instance":
        if value.get("состояние") in {"доступен", "демо"} and valid_asf_instance_version(value.get("версия")):
            return "успех", f"Версия ASF: {value['версия']}."
        if value.get("состояние") in {"нет доступа", "недоступен", "неверный ответ"} and value.get("версия") is None:
            return "недоступен", "IPC не подтвердил версию ASF."
        raise ValueError("Некорректная версия")
    if command == "farming_queue":
        connected, total = value.get("подключено"), value.get("игр_в_очереди")
        ids, incomplete = value.get("app_ids"), value.get("неполная")
        if type(connected) is not bool or type(incomplete) is not bool or not isinstance(ids, list):
            raise ValueError("Некорректная очередь фарма")
        if not connected:
            if total is not None or ids or not incomplete:
                raise ValueError("Некорректная очередь отключённого профиля")
            return "недоступен", "Подключение аккаунта не подтверждено."
        total = _count(total)
        if (len(ids) > min(total, 16) or any(type(app_id) is not int or not 1 <= app_id <= 4_294_967_295 for app_id in ids)
                or len(set(ids)) != len(ids) or (not incomplete and len(ids) != total)
                or (incomplete and total == 0)):
            raise ValueError("Некорректные AppID очереди фарма")
        summary = f"Игр в очереди фарма: {total}."
        if ids:
            summary += " AppID: " + ", ".join(str(app_id) for app_id in ids) + "."
        if incomplete:
            summary += " Список AppID неполный."
        return "успех", summary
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


def _targets(config, profiles=None, group=None):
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
    return accounts, profiles


_FARMING_PLANS = {
    "pause": ("Пауза фарма", "Автоматический фарм приостанавливается до возобновления или перезапуска ASF."),
    "pause_timed": ("Пауза на время", "Автоматический фарм возобновляется по истечении заданного времени."),
    "resume": ("Возобновление фарма", "ASF сможет продолжить автоматический фарм."),
}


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
        self._memory_anchor = None
        self._uri = history_path == ":memory:"
        if self._uri:
            self._path = f"file:asf-command-history-{uuid.uuid4().hex}?mode=memory&cache=shared"
            self._memory_anchor = sqlite3.connect(self._path, uri=True)
        else:
            self._path = Path(history_path)
            self._path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._path, uri=self._uri) as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS asf_command_history (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, command TEXT NOT NULL, profile TEXT NOT NULL, outcome TEXT NOT NULL, summary TEXT NOT NULL)")

    def catalog(self):
        return [{"id": key, "name": name, "description": description, "read_only": True,
                 "available": key in self._readers} for key, (name, description) in COMMANDS.items()]

    def preview(self, command, profiles=None, *, group=None):
        if not isinstance(command, str) or command not in self._readers:
            raise ValueError("Команда недоступна")
        accounts, profiles = _targets(self._profiles(), profiles, group)
        if command == "farming_queue":
            bots = [accounts[profile].get("asf_bot") if isinstance(accounts[profile], dict) else None
                    for profile in profiles]
            if not all(valid_asf_exact_bot_name(bot) for bot in bots):
                raise ValueError("Для каждого профиля нужна однозначная привязка ASF-бота")
            if len({bot.casefold() for bot in bots}) != len(bots):
                raise ValueError("Несколько профилей привязаны к одному ASF-боту")
        if command == "freepackages_queue" and any(
            not isinstance(accounts[profile], dict)
            or not _asf_bot_target(accounts[profile].get("asf_bot"))
            for profile in profiles
        ):
            raise ValueError("Для чтения очереди FreePackages не подтверждена привязка ASF-бота")
        return {"command": command, "name": COMMANDS[command][0], "profiles": list(profiles),
                "read_only": True, "revision": _profile_revision(accounts, profiles)}

    def preview_farming(self, action, profiles=None, *, group=None, seconds=None):
        """Только план. У этого действия нет маршрута исполнения или вызова IPC."""
        if not isinstance(action, str) or action not in _FARMING_PLANS:
            raise ValueError("Неизвестное действие фарма")
        if action == "pause_timed":
            if type(seconds) is not int or not 1 <= seconds <= 86400:
                raise ValueError("Укажите длительность от 1 до 86400 секунд")
        elif seconds is not None:
            raise ValueError("Длительность допустима только для паузы на время")
        accounts, selected = _targets(self._profiles(), profiles, group)
        bots = []
        for profile in selected:
            account = accounts[profile]
            bot = account.get("asf_bot") if isinstance(account, dict) else None
            if (not isinstance(bot, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", bot)
                    or bot.lower() in {"all", "online", "offline"}):
                raise ValueError("Для каждого профиля нужна однозначная привязка ASF-бота")
            bots.append(bot.lower())
        if len(set(bots)) != len(bots):
            raise ValueError("Несколько профилей привязаны к одному ASF-боту")
        name, effect = _FARMING_PLANS[action]
        return {"action": action, "name": name, "effect": effect, "profiles": list(selected),
                "seconds": seconds, "read_only": False, "executable": False,
                "revision": _profile_revision(accounts, selected)}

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
                            outcome, summary = _summary(command, value, bindings[profile])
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
            with self._lock, sqlite3.connect(self._path, uri=self._uri) as connection:
                connection.execute("INSERT INTO asf_command_history (timestamp, command, profile, outcome, summary) VALUES (?, ?, ?, ?, ?)", tuple(row.values()))
                connection.execute("DELETE FROM asf_command_history WHERE id NOT IN (SELECT id FROM asf_command_history ORDER BY id DESC LIMIT 1000)")
            rows.append(row)
            if stale:
                break
        return rows

    def history(self):
        with self._lock, sqlite3.connect(self._path, uri=self._uri) as connection:
            connection.row_factory = sqlite3.Row
            return [dict(row) for row in connection.execute("SELECT timestamp, command, profile, outcome, summary FROM asf_command_history ORDER BY id DESC LIMIT 100")]
