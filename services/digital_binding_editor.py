"""Безопасное локальное редактирование цифровых привязок каталога."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
import threading
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from uuid import uuid4
from pathlib import Path

from product_catalog import _from_dict, _json_object_without_duplicate_keys, catalog_record
from product_catalog import set_funpay_units_binding, set_playerok_units_binding
from product_model import Product
from runtime.process_guards import acquire_store_data_lock
from services.delivery_plan import СпособВыдачи


class BindingInputError(ValueError):
    """Некорректные данные или недопустимая привязка."""


class BindingConflict(Exception):
    """Каталог изменился после загрузки формы."""


class BindingBusy(Exception):
    """Хранилище занято другим процессом."""


class BindingStorageError(Exception):
    """Каталог недоступен или не может быть безопасно изменён."""


_MAX_BYTES = 8 * 1024 * 1024
_FIELDS = {
    "FunPay": ("funpay_lot_id", "funpay_units_per_item", "funpay_sets_per_item"),
    "Playerok": ("playerok_item_id", "playerok_units_per_item", "playerok_sets_per_item"),
}
_DIGITAL = frozenset(method.value for method in СпособВыдачи if method != СпособВыдачи.STEAM_TRADE)


def _identity(platform, product_id):
    if not isinstance(platform, str) or platform not in _FIELDS:
        raise BindingInputError("Выберите FunPay или Playerok.")
    if (not isinstance(product_id, str) or not 1 <= len(product_id) <= 128
            or product_id != product_id.strip() or "://" in product_id
            or any(ord(c) < 32 or 0x7F <= ord(c) <= 0x9F or
                   0xD800 <= ord(c) <= 0xDFFF or c in "\u2028\u2029" for c in product_id)):
        raise BindingInputError("Некорректный идентификатор товара.")


def _revision(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value, re.ASCII):
        raise BindingInputError("Требуется версия каталога. Загрузите привязку заново.")


def _listing(platform, listing_id, units):
    pattern = r"[1-9][0-9]{0,31}" if platform == "FunPay" else r"[A-Za-z0-9._-]{1,128}"
    if not isinstance(listing_id, str) or not re.fullmatch(pattern, listing_id, re.ASCII):
        raise BindingInputError("Некорректный идентификатор лота.")
    if type(units) is not int or not 1 <= units <= 100_000:
        raise BindingInputError("Количество единиц должно быть целым числом от 1 до 100000.")


def _validate_catalog(products):
    if any(not isinstance(item, Product) for item in products):
        raise ValueError("invalid product")
    for field in ("product_id", "funpay_lot_id", "playerok_item_id"):
        values = [getattr(item, field) for item in products if getattr(item, field) is not None]
        if len(values) != len(set(values)):
            raise ValueError("duplicate catalog identity")


def _snapshot(products, revision, platform, product_id):
    _identity(platform, product_id)
    product = next((item for item in products if item.product_id == product_id), None)
    if product is None:
        raise BindingInputError("Товар не найден в локальном каталоге.")
    listing, units, sets = _FIELDS[platform]
    return {
        "версия": revision, "товар_id": product.product_id, "название": product.name,
        "лот_id": getattr(product, listing), "единиц": getattr(product, units),
        "наборов": getattr(product, sets), "активен": product.catalog_active,
        "способ": product.delivery_method,
    }


def _change(products, platform, product_id, listing_id, units, removing):
    _identity(platform, product_id)
    current = next((item for item in products if item.product_id == product_id), None)
    if current is None:
        raise BindingInputError("Товар не найден в локальном каталоге.")
    if current.delivery_method not in _DIGITAL:
        raise BindingInputError("Редактор предназначен для цифровых товаров без выдачи через Steam.")
    if not removing:
        if current.catalog_active is not True:
            raise BindingInputError("Для привязки требуется активный товар.")
        _listing(platform, listing_id, units)
    else:
        listing_id, units = None, None
    setter = set_funpay_units_binding if platform == "FunPay" else set_playerok_units_binding
    try:
        return setter(products, product_id, listing_id, units)
    except ValueError as exc:
        raise BindingInputError("Лот уже привязан к другому товару или привязка некорректна.") from exc


class _JsonNumber:
    """Числовой токен JSON без округления неизвестных полей."""

    def __init__(self, token):
        self.token = token

    def __str__(self):
        return self.token


def _json_text(value, level=0):
    if isinstance(value, _JsonNumber):
        return str(value)
    if isinstance(value, (list, dict)):
        if not value:
            return "[]" if isinstance(value, list) else "{}"
        indent, close = "  " * (level + 1), "  " * level
        if isinstance(value, list):
            items = [_json_text(item, level + 1) for item in value]
            opening, closing = "[", "]"
        else:
            items = [json.dumps(key, ensure_ascii=False) + ": " + _json_text(item, level + 1)
                     for key, item in value.items()]
            opening, closing = "{", "}"
        return opening + "\n" + indent + (",\n" + indent).join(items) + "\n" + close + closing
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _reject_constant(_):
    raise ValueError("invalid JSON number")


def _plain_directory(path):
    if str(path).startswith("\\\\"):
        raise OSError("network path is not supported")
    for part in reversed((path, *path.parents)):
        info = part.lstat()
        if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise OSError("directory path contains a link or non-directory")


def _plain_path(path):
    _plain_directory(path.parent)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or info.st_nlink != 1):
        raise OSError("file is not a plain file")


def _write_new(path, contents):
    """Создать новый файл без перезаписи существующего."""
    _plain_directory(path.parent)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        opened = os.fstat(stream.fileno())
        _plain_path(path)
        if not os.path.samestat(opened, path.lstat()):
            raise OSError("history file changed during open")
        stream.write(contents)
        stream.flush()
        os.fsync(stream.fileno())
    if _read_bytes(path) != contents:
        raise OSError("history file verification failed")


_HISTORY_README = """# История цифровых привязок

Эта папка проекта хранит исходные байты локального каталога и записи подготовки
изменений цифровых привязок. Файлы могут содержать данные магазина. Не публикуйте
их и не передавайте третьим лицам.

Файл *.catalog.json содержит каталог до изменения. В *.operation.json указаны
площадка, товар, действие и SHA-256 каталога до и после изменения. Запись создаётся
до замены каталога. Сравнение SHA-256 текущего каталога с указанными значениями
помогает определить результат при сбое.

Для отката остановите торговый сервис, сохраните текущий каталог отдельно и
восстановите нужную копию только после проверки хешей и отсутствия новых изменений.
История автоматически не удаляется.
"""


def _history_directory(path):
    # Родитель должен быть var существующего проекта. Никаких переходов по ссылкам.
    if path.name.casefold() != "digital-binding-history" or path.parent.name.casefold() != "var":
        raise OSError("invalid history directory")
    _plain_directory(path.parent.parent)
    for directory in (path.parent, path):
        directory.mkdir(exist_ok=True)
        _plain_directory(directory)
    readme = path / "README.md"
    try:
        _write_new(readme, _HISTORY_README.encode("utf-8"))
    except FileExistsError:
        if not _read_bytes(readme).startswith("# История цифровых привязок\n".encode("utf-8")):
            raise OSError("unexpected history README")


def _record_history(path, before, after, platform, product_id, action):
    _history_directory(path)
    created = datetime.now(timezone.utc)
    stem = created.strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex
    backup = path / (stem + ".catalog.json")
    metadata = path / (stem + ".operation.json")
    operation = {
        "создано_utc": created.isoformat(), "состояние": "подготовлено",
        "площадка": platform, "товар_id": product_id, "действие": action,
        "копия": backup.name, "sha256_до": _hash(before), "sha256_после": _hash(after),
    }
    _write_new(backup, before)
    _write_new(metadata, (json.dumps(operation, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _read_bytes(path):
    _plain_path(path)
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(descriptor, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(opened, path.lstat()):
            raise OSError("catalog changed during open")
        contents = stream.read(_MAX_BYTES + 1)
        after = os.fstat(stream.fileno())
        if (opened.st_size, opened.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise OSError("catalog changed during read")
    _plain_path(path)
    if not os.path.samestat(after, path.lstat()) or len(contents) > _MAX_BYTES:
        raise OSError("catalog changed or exceeds limit")
    return contents


def _parse(contents):
    records = json.loads(contents.decode("utf-8"), object_pairs_hook=_json_object_without_duplicate_keys,
                         parse_float=_JsonNumber, parse_constant=_reject_constant)
    if not isinstance(records, list):
        raise ValueError("catalog must be a list")
    products = tuple(_from_dict(record) for record in records)
    _validate_catalog(products)
    return products, records


def _hash(contents):
    return hashlib.sha256(contents).hexdigest()


class _Editor:
    def __init__(self):
        self._mutex = threading.RLock()

    def _guard(self):
        return nullcontext()

    def read(self, platform, product_id):
        _identity(platform, product_id)
        with self._mutex:
            products, revision, _ = self._load()
            return _snapshot(products, revision, platform, product_id)

    def save(self, platform, product_id, listing_id, units, expected_revision):
        return self._edit(platform, product_id, listing_id, units, expected_revision, False)

    def remove(self, platform, product_id, expected_revision):
        return self._edit(platform, product_id, None, None, expected_revision, True)

    def _edit(self, platform, product_id, listing_id, units, expected_revision, removing):
        _identity(platform, product_id)
        _revision(expected_revision)
        if not removing:
            _listing(platform, listing_id, units)
        with self._mutex, self._guard():
            products, revision, source = self._load()
            if revision != expected_revision:
                raise BindingConflict("Каталог изменился. Загрузите привязку заново.")
            updated = _change(products, platform, product_id, listing_id, units, removing)
            if updated != products:
                self._persist(updated, revision, source, platform, product_id)
            return self.read(platform, product_id)


class DigitalBindingEditor(_Editor):
    """Редактор существующего каталога. Работающий бот блокирует запись."""

    def __init__(self, catalog_path, history_directory):
        super().__init__()
        self.path = Path(os.path.abspath(os.fspath(catalog_path)))
        self.history_directory = Path(os.path.abspath(os.fspath(history_directory)))

    @contextmanager
    def _guard(self):
        try:
            if str(self.path).startswith("\\\\"):
                raise OSError("network path is not supported")
            _plain_path(self.path)
            handle = acquire_store_data_lock(self.path.parent)
        except OSError as exc:
            raise BindingStorageError("Не удалось безопасно открыть каталог.") from exc
        if handle is None:
            raise BindingBusy("Хранилище занято. Остановите торговый сервис перед изменением каталога.")
        try:
            yield
        finally:
            handle.close()

    def _load(self):
        try:
            contents = _read_bytes(self.path)
            products, records = _parse(contents)
            return products, _hash(contents), records
        except (OSError, ValueError, UnicodeError, RecursionError, OverflowError) as exc:
            raise BindingStorageError("Каталог недоступен или повреждён.") from exc

    def _persist(self, products, revision, records, platform, product_id):
        listing, units, sets = _FIELDS[platform]
        target = next(item for item in products if item.product_id == product_id)
        action = "удаление" if getattr(target, listing) is None else "сохранение"
        self._persist_fields(products, revision, records, platform, product_id, (listing, units, sets), action)

    def _persist_fields(self, products, revision, records, platform, product_id, fields, action):
        target = next(item for item in products if item.product_id == product_id)
        record = next(item for item in records if item["product_id"] == product_id)
        serialized = catalog_record(target)
        for field in fields:
            if field in serialized:
                record[field] = serialized[field]
            else:
                record.pop(field, None)
        self._persist_records(records, revision, platform, product_id, action)

    def _persist_records(self, records, revision, platform, product_id, action, *, missing=False):
        temporary = None
        try:
            contents = (_json_text(records) + "\n").encode("utf-8")
            if len(contents) > _MAX_BYTES:
                raise ValueError("catalog exceeds limit")
            descriptor, temporary = tempfile.mkstemp(prefix="." + self.path.name + ".", dir=self.path.parent)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(contents)
                stream.flush()
                os.fsync(stream.fileno())
            if missing:
                _plain_directory(self.path.parent)
                try:
                    self.path.lstat()
                except FileNotFoundError:
                    before = b""
                else:
                    raise BindingConflict("Каталог появился. Загрузите его заново.")
            else:
                before = _read_bytes(self.path)
                if _hash(before) != revision:
                    raise BindingConflict("Каталог изменился. Загрузите привязку заново.")
            _record_history(self.history_directory, before, contents, platform, product_id, action)
            if missing:
                # Атомарная установка без перезаписи файла, появившегося извне.
                try:
                    os.link(temporary, self.path)
                except FileExistsError as exc:
                    raise BindingConflict("Каталог появился. Загрузите его заново.") from exc
                os.unlink(temporary)
            else:
                if _hash(_read_bytes(self.path)) != revision:
                    raise BindingConflict("Каталог изменился. Загрузите привязку заново.")
                os.replace(temporary, self.path)
            temporary = None
        except (OSError, ValueError, UnicodeError, RecursionError, OverflowError) as exc:
            raise BindingStorageError("Не удалось безопасно сохранить каталог.") from exc
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass


class DemoDigitalBindingEditor(_Editor):
    """Изолированный каталог в памяти для демонстрационного режима."""

    def __init__(self, products):
        super().__init__()
        self._products = tuple(products)
        _validate_catalog(self._products)

    def products(self):
        with self._mutex:
            return self._products

    def _load(self):
        contents = json.dumps([catalog_record(item) for item in self._products],
                              ensure_ascii=True, sort_keys=True).encode("utf-8")
        return self._products, _hash(contents), None

    def _persist(self, products, revision, source, platform, product_id):
        self._products = products
