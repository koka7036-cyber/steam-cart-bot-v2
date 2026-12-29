"""Транзакционное локальное управление пакетами расширений без исполнения кода."""
from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Any

from log_redaction import redact_text
from plugin_registry import (
    ОшибкаМодуля,
    МанифестМодуля,
    НастройкаМодуля,
    РеестрМодулей,
    УровеньДоверия,
)


МАКСИМАЛЬНЫЙ_РАЗМЕР_ПАКЕТА = 10 * 1024 * 1024
МАКСИМАЛЬНЫЙ_РАЗМЕР_АУДИТА = 1000
ВЕРСИЯ_СХЕМЫ = 1


class МенеджерМодулей:
    """Хранит проверенные opaque-пакеты в отдельной SQLite-базе.

    Флаг «включён» разрешает будущую интеграцию host, но этот менеджер никогда
    не импортирует, не распаковывает и не запускает содержимое пакета.
    """

    def __init__(
        self,
        db_path: str | Path,
        *,
        authorize: Callable[[int, str, str], bool],
        verify_source: Callable[[МанифестМодуля, bytes], bool],
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not callable(authorize) or not callable(verify_source):
            raise ОшибкаМодуля("не заданы обязательные проверки прав и источника")
        self._db_path = str(db_path)
        self._authorize = authorize
        self._verify_source = verify_source
        self._clock = clock
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._db_path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")
        return db

    def _initialize(self) -> None:
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            version = int(db.execute("PRAGMA user_version").fetchone()[0])
            if version not in (0, ВЕРСИЯ_СХЕМЫ):
                raise ОшибкаМодуля("неподдерживаемая версия схемы хранилища модулей")
            if version == 0:
                db.executescript(
                    """
                    BEGIN IMMEDIATE;
                    CREATE TABLE IF NOT EXISTS plugin_current (
                        name TEXT PRIMARY KEY,
                        active_version TEXT NOT NULL,
                        enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0, 1)),
                        updated_at REAL NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS plugin_versions (
                        name TEXT NOT NULL,
                        version TEXT NOT NULL,
                        manifest_json TEXT NOT NULL,
                        package BLOB NOT NULL,
                        package_sha256 TEXT NOT NULL,
                        installed_at REAL NOT NULL,
                        PRIMARY KEY(name, version)
                    );
                    CREATE TABLE IF NOT EXISTS plugin_audit (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        plugin_name TEXT NOT NULL,
                        action TEXT NOT NULL,
                        actor_id INTEGER NOT NULL,
                        version TEXT,
                        result TEXT NOT NULL,
                        created_at REAL NOT NULL
                    );
                    PRAGMA user_version=1;
                    COMMIT;
                    """
                )

    @staticmethod
    def _manifest_json(item: МанифестМодуля) -> str:
        value = {
            "название": item.название,
            "версия": item.версия,
            "автор_источник": item.автор_источник,
            "контрольная_сумма": item.контрольная_сумма.lower(),
            "права": list(item.права),
            "зависимости": list(item.зависимости),
            "уровень_риска": item.уровень_риска.value,
            "совместимая_версия_проекта": item.совместимая_версия_проекта,
            "журнал_изменений": list(item.журнал_изменений),
            "лицензия": item.лицензия,
        }
        # Отсутствие схемы сохраняет прежние байты и подписи манифеста.
        if item.события:
            value["события"] = list(item.события)
        if item.настройки:
            value["настройки"] = [
                {"ключ": x.ключ, "тип": x.тип, "значение_по_умолчанию": x.значение_по_умолчанию,
                 "минимум": x.минимум, "максимум": x.максимум, "варианты": list(x.варианты),
                 **({"название": x.название} if x.название is not None else {}),
                 **({"подписи_вариантов": list(x.подписи_вариантов)} if x.подписи_вариантов else {})}
                for x in item.настройки
            ]
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    @staticmethod
    def _manifest_from_json(raw: str) -> МанифестМодуля:
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ОшибкаМодуля("Повторяющееся поле манифеста")
                result[key] = value
            return result

        def invalid_constant(_):
            raise ОшибкаМодуля("Некорректное число в манифесте")

        if not isinstance(raw, str) or len(raw.encode("utf-8", errors="surrogatepass")) > 65536:
            raise ОшибкаМодуля("Манифест превышает допустимый размер")
        try:
            value = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_constant)
            allowed = {"название", "версия", "автор_источник", "контрольная_сумма", "права",
                       "зависимости", "уровень_риска", "совместимая_версия_проекта",
                       "журнал_изменений", "лицензия", "настройки", "события"}
            if not isinstance(value, dict) or set(value) - allowed:
                raise ОшибкаМодуля("Неизвестные поля манифеста")
            for field in ("права", "зависимости", "журнал_изменений", "события"):
                items = value.get(field, [])
                if not isinstance(items, list) or len(items) > 1000:
                    raise ОшибкаМодуля("Некорректный список манифеста")
                value[field] = tuple(items)
            settings = value.get("настройки", [])
            if not isinstance(settings, list) or len(settings) > 32:
                raise ОшибкаМодуля("Некорректный список настроек")
            parsed = []
            for item in settings:
                required = {"ключ", "тип", "значение_по_умолчанию"}
                optional = {"минимум", "максимум", "варианты", "название", "подписи_вариантов"}
                if not isinstance(item, dict) or not required <= set(item) or set(item) - required - optional:
                    raise ОшибкаМодуля("Некорректные поля настройки")
                item = dict(item)
                variants = item.get("варианты", [])
                if not isinstance(variants, list) or len(variants) > 16:
                    raise ОшибкаМодуля("Некорректный список вариантов")
                item["варианты"] = tuple(variants)
                labels = item.get("подписи_вариантов", [])
                if not isinstance(labels, list) or len(labels) > 16:
                    raise ОшибкаМодуля("Некорректные подписи вариантов")
                item["подписи_вариантов"] = tuple(labels)
                parsed.append(НастройкаМодуля(**item))
            value["настройки"] = tuple(parsed)
            value["уровень_риска"] = УровеньДоверия(value["уровень_риска"])
            return МанифестМодуля(**value)
        except (TypeError, KeyError, ValueError, RecursionError, UnicodeError) as exc:
            if isinstance(exc, ОшибкаМодуля):
                raise
            raise ОшибкаМодуля("Некорректный манифест модуля") from exc

    def _authorize_action(self, actor_id: int, action: str, name: str) -> None:
        if isinstance(actor_id, bool) or not isinstance(actor_id, int) or actor_id <= 0:
            raise ОшибкаМодуля("требуется положительный идентификатор администратора")
        try:
            allowed = self._authorize(actor_id, action, name)
        except Exception as exc:
            raise ОшибкаМодуля("проверка прав администратора завершилась ошибкой") from exc
        if allowed is not True:
            raise ОшибкаМодуля("операция запрещена: администратор не подтверждён")

    def _record(self, db: sqlite3.Connection, name: str, action: str, actor: int,
                version: str | None = None) -> None:
        db.execute(
            "INSERT INTO plugin_audit(plugin_name,action,actor_id,version,result,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (name, action, actor, version, "успех", float(self._clock())),
        )
        db.execute(
            "DELETE FROM plugin_audit WHERE id < ("
            "SELECT id FROM plugin_audit ORDER BY id DESC LIMIT 1 OFFSET ?)",
            (МАКСИМАЛЬНЫЙ_РАЗМЕР_АУДИТА - 1,),
        )

    def _validate_package(self, item: МанифестМодуля, package: bytes) -> None:
        if not isinstance(item, МанифестМодуля):
            raise ОшибкаМодуля("передан неверный манифест модуля")
        if item.лицензия.strip().casefold() in {"не указана", "unknown", "none", "n/a"}:
            raise ОшибкаМодуля("для установки требуется явно заявленная лицензия")
        if not isinstance(package, bytes) or not package or len(package) > МАКСИМАЛЬНЫЙ_РАЗМЕР_ПАКЕТА:
            raise ОшибкаМодуля("размер пакета должен быть от 1 байта до 10 МиБ")
        digest = sha256(package).hexdigest()
        if digest != item.контрольная_сумма.lower():
            raise ОшибкаМодуля("контрольная сумма пакета не совпадает с манифестом")
        registry = РеестрМодулей()
        # Зависимости будут проверены по установленным версиям ниже.
        standalone = МанифестМодуля(
            название=item.название, версия=item.версия, автор_источник=item.автор_источник,
            контрольная_сумма=item.контрольная_сумма, права=item.права,
            зависимости=(), уровень_риска=item.уровень_риска,
            совместимая_версия_проекта=item.совместимая_версия_проекта,
            журнал_изменений=item.журнал_изменений, лицензия=item.лицензия,
            настройки=item.настройки, события=item.события,
        )
        registry.зарегистрировать(standalone)
        try:
            verified = self._verify_source(item, package)
        except Exception as exc:
            raise ОшибкаМодуля("проверка доверенного источника завершилась ошибкой") from exc
        if verified is not True:
            raise ОшибкаМодуля("источник пакета не прошёл обязательную проверку")

    @staticmethod
    def _check_dependencies(db: sqlite3.Connection, item: МанифестМодуля) -> None:
        if item.название in item.зависимости:
            raise ОшибкаМодуля("модуль не может зависеть от самого себя")
        rows = db.execute(
            "SELECT c.name,c.active_version,v.manifest_json FROM plugin_current c "
            "JOIN plugin_versions v ON v.name=c.name AND v.version=c.active_version"
        ).fetchall()
        installed = {row["name"]: МенеджерМодулей._manifest_from_json(row["manifest_json"]) for row in rows}
        missing = set(item.зависимости) - installed.keys()
        if missing:
            raise ОшибкаМодуля("отсутствуют зависимости: " + ", ".join(sorted(missing)))

    @staticmethod
    def _check_graph(db: sqlite3.Connection, item: МанифестМодуля) -> None:
        graph = {}
        for row in db.execute(
            "SELECT c.name,v.manifest_json FROM plugin_current c JOIN plugin_versions v "
            "ON v.name=c.name AND v.version=c.active_version"
        ):
            graph[row["name"]] = set(МенеджерМодулей._manifest_from_json(row["manifest_json"]).зависимости)
        graph[item.название] = set(item.зависимости)
        complete = set()
        def visit(node, active):
            if node in active:
                raise ОшибкаМодуля("обнаружен цикл зависимостей")
            if node in complete:
                return
            active.add(node)
            for dependency in graph.get(node, ()):
                visit(dependency, active)
            active.remove(node)
            complete.add(node)
        for node in graph:
            visit(node, set())

    def _store(self, item: МанифестМодуля, package: bytes, actor_id: int, *, update: bool) -> None:
        action = "обновление" if update else "установка"
        self._authorize_action(actor_id, action, item.название)
        self._validate_package(item, package)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                self._check_dependencies(db, item)
                self._check_graph(db, item)
                current = db.execute(
                    "SELECT active_version,enabled FROM plugin_current WHERE name=?", (item.название,),
                ).fetchone()
                if current is None and update:
                    raise ОшибкаМодуля("нельзя обновить неустановленный модуль")
                if current is not None and not update:
                    if current["active_version"] == item.версия:
                        old = db.execute(
                            "SELECT package_sha256,manifest_json FROM plugin_versions WHERE name=? AND version=?",
                            (item.название, item.версия),
                        ).fetchone()
                        if (old and old["package_sha256"] == sha256(package).hexdigest()
                                and old["manifest_json"] == self._manifest_json(item)):
                            db.execute("ROLLBACK")
                            return
                    raise ОшибкаМодуля("модуль уже установлен; используйте обновление")
                if current is not None and current["enabled"]:
                    active = {r[0] for r in db.execute("SELECT name FROM plugin_current WHERE enabled=1")}
                    if set(item.зависимости) - active:
                        raise ОшибкаМодуля("сначала включите зависимости новой версии")
                existing = db.execute(
                    "SELECT package_sha256,manifest_json FROM plugin_versions WHERE name=? AND version=?",
                    (item.название, item.версия),
                ).fetchone()
                if existing and (existing["package_sha256"] != sha256(package).hexdigest()
                                 or existing["manifest_json"] != self._manifest_json(item)):
                    raise ОшибкаМодуля("та же версия уже сохранена с другим содержимым")
                db.execute(
                    "INSERT OR IGNORE INTO plugin_versions(name,version,manifest_json,package,package_sha256,installed_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (item.название, item.версия, self._manifest_json(item), package,
                     sha256(package).hexdigest(), float(self._clock())),
                )
                enabled = 0 if current is None else None
                if current is None:
                    db.execute(
                        "INSERT INTO plugin_current(name,active_version,enabled,updated_at) VALUES(?,?,?,?)",
                        (item.название, item.версия, enabled, float(self._clock())),
                    )
                else:
                    db.execute(
                        "UPDATE plugin_current SET active_version=?,updated_at=? WHERE name=?",
                        (item.версия, float(self._clock()), item.название),
                    )
                self._record(db, item.название, action, actor_id, item.версия)
                db.execute("COMMIT")
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def установить(self, manifest: МанифестМодуля, package: bytes, *, actor_id: int) -> None:
        self._store(manifest, package, actor_id, update=False)

    def обновить(self, manifest: МанифестМодуля, package: bytes, *, actor_id: int) -> None:
        self._store(manifest, package, actor_id, update=True)

    def _change_state(self, name: str, actor_id: int, enabled: bool, expected_version: str | None = None) -> None:
        action = "включение" if enabled else "отключение"
        self._authorize_action(actor_id, action, name)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT c.active_version,c.enabled,v.manifest_json,v.package,v.package_sha256 "
                    "FROM plugin_current c LEFT JOIN plugin_versions v ON v.name=c.name AND v.version=c.active_version "
                    "WHERE c.name=?", (name,),
                ).fetchone()
                if row is None:
                    raise ОшибкаМодуля("модуль не установлен")
                if expected_version is not None and row["active_version"] != expected_version:
                    raise ОшибкаМодуля("версия модуля изменилась; обновите список")
                if enabled:
                    if row["manifest_json"] is None or row["package"] is None:
                        raise ОшибкаМодуля("сохранённый пакет не найден")
                    manifest = self._manifest_from_json(row["manifest_json"])
                    package = bytes(row["package"])
                    if (manifest.название != name or manifest.версия != row["active_version"]
                            or not package or len(package) > МАКСИМАЛЬНЫЙ_РАЗМЕР_ПАКЕТА
                            or sha256(package).hexdigest() != row["package_sha256"]
                            or row["package_sha256"] != manifest.контрольная_сумма.lower()):
                        raise ОшибкаМодуля("сохранённый пакет не прошёл проверку целостности")
                    active = {r[0] for r in db.execute("SELECT name FROM plugin_current WHERE enabled=1")}
                    if set(manifest.зависимости) - active:
                        raise ОшибкаМодуля("сначала включите зависимости модуля")
                else:
                    for dependent in db.execute(
                        "SELECT v.manifest_json FROM plugin_current c JOIN plugin_versions v "
                        "ON v.name=c.name AND v.version=c.active_version WHERE c.enabled=1 AND c.name<>?", (name,),
                    ):
                        if name in self._manifest_from_json(dependent[0]).зависимости:
                            raise ОшибкаМодуля("сначала отключите зависимые модули")
                db.execute(
                    "UPDATE plugin_current SET enabled=?,updated_at=? WHERE name=?",
                    (int(enabled), float(self._clock()), name),
                )
                self._record(db, name, action, actor_id, row["active_version"])
                db.execute("COMMIT")
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def включить(self, name: str, *, actor_id: int, expected_version: str | None = None) -> None:
        self._change_state(name, actor_id, True, expected_version)

    def отключить(self, name: str, *, actor_id: int, expected_version: str | None = None) -> None:
        self._change_state(name, actor_id, False, expected_version)

    def откатить(self, name: str, *, actor_id: int, expected_version: str | None = None) -> str:
        self._authorize_action(actor_id, "откат", name)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                current = db.execute("SELECT active_version,enabled FROM plugin_current WHERE name=?", (name,)).fetchone()
                if current is None:
                    raise ОшибкаМодуля("модуль не установлен")
                if expected_version is not None and current["active_version"] != expected_version:
                    raise ОшибкаМодуля("версия модуля изменилась; обновите список")
                versions = db.execute(
                    "SELECT version FROM plugin_versions WHERE name=? AND version<>? ORDER BY installed_at DESC, version DESC",
                    (name, current["active_version"]),
                ).fetchall()
                if not versions:
                    raise ОшибкаМодуля("нет сохранённой предыдущей версии для отката")
                version = versions[0]["version"]
                candidate = db.execute(
                    "SELECT manifest_json,package,package_sha256 FROM plugin_versions WHERE name=? AND version=?",
                    (name, version),
                ).fetchone()
                if candidate is None or sha256(bytes(candidate["package"])).hexdigest() != candidate["package_sha256"]:
                    raise ОшибкаМодуля("предыдущая версия повреждена; откат отменён")
                manifest = self._manifest_from_json(candidate["manifest_json"])
                if (manifest.название != name or manifest.версия != version
                        or sha256(bytes(candidate["package"])).hexdigest() != manifest.контрольная_сумма.lower()):
                    raise ОшибкаМодуля("контрольная сумма предыдущей версии не совпадает; откат отменён")
                self._check_dependencies(db, manifest)
                self._check_graph(db, manifest)
                if current["enabled"]:
                    active = {r[0] for r in db.execute("SELECT name FROM plugin_current WHERE enabled=1")}
                    if set(manifest.зависимости) - active:
                        raise ОшибкаМодуля("сначала включите зависимости предыдущей версии")
                db.execute(
                    "UPDATE plugin_current SET active_version=?,updated_at=? WHERE name=?",
                    (version, float(self._clock()), name),
                )
                self._record(db, name, "откат", actor_id, version)
                db.execute("COMMIT")
                return version
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def удалить(self, name: str, *, actor_id: int, expected_version: str | None = None) -> None:
        self._authorize_action(actor_id, "удаление", name)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                current = db.execute("SELECT active_version FROM plugin_current WHERE name=?", (name,)).fetchone()
                if current is None:
                    raise ОшибкаМодуля("модуль не установлен")
                if expected_version is not None and current["active_version"] != expected_version:
                    raise ОшибкаМодуля("версия модуля изменилась; обновите список")
                dependents = []
                for row in db.execute(
                    "SELECT c.name,v.manifest_json FROM plugin_current c JOIN plugin_versions v "
                    "ON v.name=c.name AND v.version=c.active_version", (),
                ):
                    if row["name"] != name and name in self._manifest_from_json(row["manifest_json"]).зависимости:
                        dependents.append(row["name"])
                if dependents:
                    raise ОшибкаМодуля("нельзя удалить модуль: от него зависят другие модули")
                db.execute("DELETE FROM plugin_current WHERE name=?", (name,))
                db.execute("DELETE FROM plugin_versions WHERE name=?", (name,))
                # Сохраняем минимальную запись аудита без package и свободного текста.
                self._record(db, name, "удаление", actor_id, current["active_version"])
                db.execute("COMMIT")
            except Exception:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def список(self) -> tuple[dict[str, Any], ...]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT c.name,c.active_version,c.enabled,v.manifest_json,c.updated_at "
                "FROM plugin_current c JOIN plugin_versions v "
                "ON v.name=c.name AND v.version=c.active_version ORDER BY c.name"
            ).fetchall()
        result = []
        for row in rows:
            manifest = self._manifest_from_json(row["manifest_json"])
            if sha256(self._get_package(row["name"], row["active_version"])).hexdigest() != manifest.контрольная_сумма.lower():
                raise ОшибкаМодуля("сохранённый пакет не прошёл проверку целостности")
            result.append({
                "название": row["name"], "версия": row["active_version"],
                "включён": bool(row["enabled"]), "код_исполняется": False,
                "источник": manifest.автор_источник, "лицензия": manifest.лицензия,
                "права": manifest.права, "зависимости": manifest.зависимости,
                "контрольная_сумма": manifest.контрольная_сумма,
                "обновлено": row["updated_at"],
            })
        return tuple(result)

    def _get_package(self, name: str, version: str) -> bytes:
        """Внутренне проверить содержимое для сводки; публично не выдавать BLOB."""
        with self._connect() as db:
            row = db.execute(
                "SELECT package,package_sha256 FROM plugin_versions WHERE name=? AND version=?",
                (name, version),
            ).fetchone()
        if row is None:
            raise ОшибкаМодуля("версия пакета не найдена")
        package = bytes(row["package"])
        if sha256(package).hexdigest() != row["package_sha256"]:
            raise ОшибкаМодуля("повреждён сохранённый пакет")
        return package

    def сводка(self) -> dict[str, Any]:
        return {"модули": self.список(), "исполнение_кода": False}


    def аудит(self, *, limit: int = 100) -> tuple[dict[str, Any], ...]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ОшибкаМодуля("лимит аудита должен быть от 1 до 1000")
        with self._connect() as db:
            rows = db.execute(
                "SELECT plugin_name,action,actor_id,version,result,created_at FROM plugin_audit "
                "ORDER BY id DESC LIMIT ?", (limit,),
            ).fetchall()
        return tuple(dict(row) for row in rows)


def проверить_снимок_модулей(db: sqlite3.Connection) -> None:
    """Проверить структуру и все версии пакетов без запуска модулей."""
    expected = {
        "plugin_current": (("name", "TEXT", 0, 1), ("active_version", "TEXT", 1, 0),
                           ("enabled", "INTEGER", 1, 0), ("updated_at", "REAL", 1, 0)),
        "plugin_versions": (("name", "TEXT", 1, 1), ("version", "TEXT", 1, 2),
                            ("manifest_json", "TEXT", 1, 0), ("package", "BLOB", 1, 0),
                            ("package_sha256", "TEXT", 1, 0), ("installed_at", "REAL", 1, 0)),
        "plugin_audit": (("id", "INTEGER", 0, 1), ("plugin_name", "TEXT", 1, 0),
                         ("action", "TEXT", 1, 0), ("actor_id", "INTEGER", 1, 0),
                         ("version", "TEXT", 0, 0), ("result", "TEXT", 1, 0),
                         ("created_at", "REAL", 1, 0)),
    }
    if db.execute("PRAGMA user_version").fetchone()[0] != ВЕРСИЯ_СХЕМЫ:
        raise ValueError("Неподдерживаемая версия снимка модулей")
    for kind, name, table in db.execute("SELECT type,name,tbl_name FROM sqlite_schema"):
        if kind == "table" and name in {*expected, "sqlite_sequence"}:
            continue
        if kind == "index" and name.startswith("sqlite_autoindex_") and table in expected:
            continue
        raise ValueError("Неожиданный объект в снимке модулей")
    for table, columns in expected.items():
        rows = tuple(db.execute(f"PRAGMA table_xinfo({table})"))
        if any(r[6] != 0 for r in rows):
            raise ValueError("Неожиданные скрытые поля снимка модулей")
        actual = tuple((r[1], r[2].upper(), r[3], r[5]) for r in rows)
        if actual != columns:
            raise ValueError("Повреждена структура снимка модулей")
    versions = set()
    for name, version, raw, package, digest in db.execute(
        "SELECT name,version,manifest_json,package,package_sha256 FROM plugin_versions"
    ):
        try:
            manifest = МенеджерМодулей._manifest_from_json(raw)
            if (not isinstance(package, bytes) or not 1 <= len(package) <= МАКСИМАЛЬНЫЙ_РАЗМЕР_ПАКЕТА
                    or not isinstance(digest, str) or sha256(package).hexdigest() != digest
                    or manifest.контрольная_сумма.lower() != digest
                    or manifest.название != name or manifest.версия != version):
                raise ValueError("Повреждён пакет модуля")
        except (ОшибкаМодуля, TypeError, UnicodeError) as exc:
            raise ValueError("Повреждён манифест модуля") from exc
        versions.add((name, version))
    current = set()
    for name, version, enabled in db.execute("SELECT name,active_version,enabled FROM plugin_current"):
        if (name, version) not in versions or type(enabled) is not int or enabled not in (0, 1):
            raise ValueError("Повреждена активная версия модуля")
        current.add(name)
    if any(name not in current for name, _ in versions):
        raise ValueError("Обнаружена версия удалённого модуля")


def прочитать_состояние_модулей(db_path: str | Path) -> dict[str, Any]:
    """Прочитать минимальный каталог только через SQLite mode=ro.

    Функция не создаёт базу, не журналирует просмотр и не возвращает package BLOB,
    источник, лицензию, права или другие поля манифеста.
    """
    path = Path(db_path)
    if not path.is_file():
        return {"доступность": "не настроена", "модули": (), "скрыто": 0}
    uri = path.resolve().as_uri() + "?mode=ro"
    modules: list[dict[str, Any]] = []

    def reject_duplicate_manifest_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate plugin manifest field")
            result[key] = value
        return result

    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            schema_version = int(db.execute("PRAGMA user_version").fetchone()[0])
            if schema_version != ВЕРСИЯ_СХЕМЫ:
                raise ValueError("unsupported plugin store schema")
            total = int(db.execute(
                "SELECT COUNT(*) FROM plugin_current c JOIN plugin_versions v "
                "ON v.name=c.name AND v.version=c.active_version"
            ).fetchone()[0])
            rows = db.execute(
                "SELECT c.name,c.active_version,c.enabled,v.manifest_json,v.package,v.package_sha256 "
                "FROM plugin_current c JOIN plugin_versions v "
                "ON v.name=c.name AND v.version=c.active_version ORDER BY c.name LIMIT 30"
            )
            for row in rows:
                raw_manifest = json.loads(
                    row["manifest_json"], object_pairs_hook=reject_duplicate_manifest_fields
                )
                if not isinstance(raw_manifest, dict):
                    raise ValueError("invalid manifest")
                package = bytes(row["package"])
                stored_hash = row["package_sha256"]
                manifest_hash = raw_manifest.get("контрольная_сумма")
                actual_hash = sha256(package).hexdigest()
                if (
                    not package
                    or len(package) > МАКСИМАЛЬНЫЙ_РАЗМЕР_ПАКЕТА
                    or not isinstance(stored_hash, str)
                    or actual_hash != stored_hash
                    or not isinstance(manifest_hash, str)
                    or actual_hash != manifest_hash.lower()
                    or raw_manifest.get("название") != row["name"]
                    or raw_manifest.get("версия") != row["active_version"]
                    or type(row["enabled"]) is not int
                    or row["enabled"] not in (0, 1)
                ):
                    raise ValueError("plugin integrity check failed")
                modules.append({
                    "название": redact_text(row["name"])[:80],
                    "версия": redact_text(row["active_version"])[:32],
                    "включён": bool(row["enabled"]),
                    "код_исполняется": False,
                    "целостность": "проверена",
                })
    except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
        raise ValueError("plugin store is unavailable or corrupted") from exc
    return {
        "доступность": "доступна",
        "модули": tuple(modules),
        "скрыто": max(0, total - len(modules)),
    }
