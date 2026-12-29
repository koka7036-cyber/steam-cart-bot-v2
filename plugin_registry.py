"""Безопасный реестр подключаемых модулей без их импорта или запуска."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from pathlib import Path
import re
import json


class УровеньДоверия(StrEnum):
    ДОВЕРЕННЫЙ = "доверенный"
    ПРОВЕРЕННЫЙ = "проверенный"
    ТРЕБУЕТ_ПРОВЕРКИ = "требует_проверки"
    ЗАБЛОКИРОВАН = "заблокирован"


class ОшибкаМодуля(ValueError):
    """Манифест или политика модуля не прошли проверку."""


ЗАПРЕЩЕННЫЕ_ПО_УМОЛЧАНИЮ_ПРАВА = frozenset(
    {"secrets.read", "financial.write", "marketplace.write", "payments.write"}
)
ПОДДЕРЖИВАЕМЫЕ_ПРАВА = frozenset(
    {"catalog.read", "orders.read", "inventory.read", "events.subscribe"}
)
ПОДДЕРЖИВАЕМЫЕ_СОБЫТИЯ = frozenset({
    "order.created", "order.updated", "inventory.reserved", "inventory.released",
    "delivery.confirmed", "delivery.uncertain", "delivery.review",
})


_КЛЮЧ_НАСТРОЙКИ = re.compile(r"[a-z][a-z0-9_]{0,47}\Z", re.ASCII)
_СЕКРЕТНЫЕ_ЧАСТИ = ("password", "passwd", "secret", "token", "cookie", "credential",
                     "authorization", "auth", "session", "api_key", "apikey", "access_key",
                     "private_key", "secret_key", "golden_key", "парол", "токен", "ключ")
_ПРЕДЕЛ_ЦЕЛОГО = 1_000_000_000


def _вариант_настройки(value: object) -> bool:
    return (isinstance(value, str) and 1 <= len(value) <= 48 and value == value.strip()
            and all(c.isalnum() or c in "_- " for c in value))


@dataclass(frozen=True)
class НастройкаМодуля:
    ключ: str
    тип: str
    значение_по_умолчанию: bool | int | str
    минимум: int | None = None
    максимум: int | None = None
    варианты: tuple[str, ...] = ()
    название: str | None = None
    подписи_вариантов: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (not isinstance(self.подписи_вариантов, tuple) or (self.подписи_вариантов and
                (self.тип != "enum" or not isinstance(self.варианты, tuple) or len(self.подписи_вариантов) != len(self.варианты)
                 or any(not isinstance(x, str) or not 1 <= len(x) <= 64 or x != x.strip() or not x.isprintable()
                        for x in self.подписи_вариантов)))):
            raise ОшибкаМодуля("Некорректные подписи вариантов")
        if self.название is not None and (not isinstance(self.название, str) or not 1 <= len(self.название) <= 64
                or self.название != self.название.strip() or not self.название.isprintable()):
            raise ОшибкаМодуля("Некорректное название настройки")
        if (not isinstance(self.ключ, str) or not _КЛЮЧ_НАСТРОЙКИ.fullmatch(self.ключ)
                or self.ключ == "key" or self.ключ.startswith("key_") or self.ключ.endswith("_key")
                or any(part in self.ключ for part in _СЕКРЕТНЫЕ_ЧАСТИ)):
            raise ОшибкаМодуля("Недопустимый ключ настройки")
        if self.тип not in ("bool", "int", "enum") or not isinstance(self.варианты, tuple):
            raise ОшибкаМодуля("Недопустимый тип настройки или варианты")
        if self.тип == "bool":
            if type(self.значение_по_умолчанию) is not bool or self.минимум is not None or self.максимум is not None or self.варианты:
                raise ОшибкаМодуля("Некорректная логическая настройка")
        elif self.тип == "int":
            limits = (self.минимум, self.максимум)
            if (type(self.значение_по_умолчанию) is not int or self.варианты
                    or any(v is not None and (type(v) is not int or abs(v) > _ПРЕДЕЛ_ЦЕЛОГО) for v in limits)
                    or abs(self.значение_по_умолчанию) > _ПРЕДЕЛ_ЦЕЛОГО
                    or (self.минимум is not None and self.значение_по_умолчанию < self.минимум)
                    or (self.максимум is not None and self.значение_по_умолчанию > self.максимум)
                    or (self.минимум is not None and self.максимум is not None and self.минимум > self.максимум)):
                raise ОшибкаМодуля("Некорректная целочисленная настройка")
        else:
            if (self.минимум is not None or self.максимум is not None or not 1 <= len(self.варианты) <= 16
                    or not all(_вариант_настройки(v) for v in self.варианты)
                    or len(set(self.варианты)) != len(self.варианты)
                    or not isinstance(self.значение_по_умолчанию, str)
                    or self.значение_по_умолчанию not in self.варианты):
                raise ОшибкаМодуля("Некорректная перечисляемая настройка")


def проверить_настройки(манифест, значения) -> dict[str, bool | int | str]:
    """Дополнить проверенные значения значениями по умолчанию."""
    if not isinstance(манифест, МанифестМодуля) or not isinstance(значения, dict):
        raise ОшибкаМодуля("Некорректные настройки модуля")
    schema = {item.ключ: item for item in манифест.настройки}
    if set(значения) - schema.keys():
        raise ОшибкаМодуля("Неизвестные настройки модуля")
    result = {}
    for key, item in schema.items():
        value = значения.get(key, item.значение_по_умолчанию)
        if item.тип == "bool":
            valid = type(value) is bool
        elif item.тип == "int":
            valid = (type(value) is int and abs(value) <= _ПРЕДЕЛ_ЦЕЛОГО
                     and (item.минимум is None or value >= item.минимум)
                     and (item.максимум is None or value <= item.максимум))
        else:
            valid = isinstance(value, str) and value in item.варианты
        if not valid:
            raise ОшибкаМодуля("Недопустимое значение настройки")
        result[key] = value
    return result


@dataclass(frozen=True)
class МанифестМодуля:
    название: str
    версия: str
    автор_источник: str
    контрольная_сумма: str
    права: tuple[str, ...] = ()
    зависимости: tuple[str, ...] = ()
    уровень_риска: УровеньДоверия = УровеньДоверия.ТРЕБУЕТ_ПРОВЕРКИ
    совместимая_версия_проекта: str = ""
    журнал_изменений: tuple[str, ...] = ()
    лицензия: str = "не указана"
    настройки: tuple[НастройкаМодуля, ...] = ()
    события: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (not isinstance(self.события, tuple)
                or any(not isinstance(event, str) or event not in ПОДДЕРЖИВАЕМЫЕ_СОБЫТИЯ
                       for event in self.события)
                or len(set(self.события)) != len(self.события)):
            raise ОшибкаМодуля("Некорректный список событий модуля")
        if (not isinstance(self.настройки, tuple) or len(self.настройки) > 32
                or any(not isinstance(item, НастройкаМодуля) for item in self.настройки)
                or len({item.ключ for item in self.настройки}) != len(self.настройки)):
            raise ОшибкаМодуля("Некорректная схема настроек модуля")
        largest = {}
        for field in self.настройки:
            if field.тип == "enum":
                value = max(field.варианты, key=lambda x: len(json.dumps(x, ensure_ascii=True)))
            elif field.тип == "int":
                value = -_ПРЕДЕЛ_ЦЕЛОГО
            else:
                value = False
            largest[field.ключ] = value
        if len(json.dumps(largest, ensure_ascii=True, separators=(",", ":")).encode()) > 4096:
            raise ОшибкаМодуля("Схема настроек превышает лимит хранения")
        text_fields = (self.название, self.версия, self.автор_источник, self.совместимая_версия_проекта, self.лицензия)
        if any(not isinstance(value, str) or not value.strip() for value in text_fields):
            raise ОшибкаМодуля("обязательные поля манифеста не могут быть пустыми")
        if any(len(value) > 256 for value in text_fields):
            raise ОшибкаМодуля("текстовые поля манифеста не должны превышать 256 символов")
        if not isinstance(self.уровень_риска, УровеньДоверия):
            raise ОшибкаМодуля("неверный уровень доверия")
        if len(self.контрольная_сумма) != 64 or any(c not in "0123456789abcdef" for c in self.контрольная_сумма.lower()):
            raise ОшибкаМодуля("контрольная сумма должна быть SHA-256")
        item_fields = (self.права, self.зависимости, self.журнал_изменений)
        if any(not isinstance(field, tuple) for field in item_fields):
            raise ОшибкаМодуля("права, зависимости и журнал изменений должны быть кортежами")
        for field in item_fields:
            if any(not isinstance(item, str) or not item.strip() for item in field):
                raise ОшибкаМодуля("списки манифеста не могут содержать пустые значения")
        if self.события and "events.subscribe" not in self.права:
            raise ОшибкаМодуля("Для списка событий требуется право events.subscribe")
        if len(set(self.права)) != len(self.права) or len(set(self.зависимости)) != len(self.зависимости):
            raise ОшибкаМодуля("права и зависимости не должны дублироваться")


def хэш_файла(путь: str | Path) -> str:
    """Вернуть SHA-256 файла; код модуля не читается как Python-код."""
    digest = sha256()
    with Path(путь).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class РеестрМодулей:
    def __init__(self, *, разрешенные_права: frozenset[str] = frozenset()) -> None:
        if not isinstance(разрешенные_права, (set, frozenset)) or any(
            not isinstance(permission, str) or not permission.strip()
            for permission in разрешенные_права
        ):
            raise ОшибкаМодуля("allowlist должен содержать только непустые имена прав")
        self._модули: dict[str, МанифестМодуля] = {}
        self._разрешенные_права = frozenset(разрешенные_права)

    def зарегистрировать(self, манифест: МанифестМодуля) -> None:
        if манифест.название in self._модули:
            raise ОшибкаМодуля("модуль уже зарегистрирован")
        запрошенные = set(манифест.права)
        опасные = запрошенные & ЗАПРЕЩЕННЫЕ_ПО_УМОЛЧАНИЮ_ПРАВА
        if опасные:
            raise ОшибкаМодуля("запрошены опасные права: " + ", ".join(sorted(опасные)))
        неподдерживаемые = запрошенные - ПОДДЕРЖИВАЕМЫЕ_ПРАВА - self._разрешенные_права
        if неподдерживаемые:
            raise ОшибкаМодуля("запрошены неподдерживаемые права: " + ", ".join(sorted(неподдерживаемые)))
        if манифест.уровень_риска == УровеньДоверия.ЗАБЛОКИРОВАН:
            raise ОшибкаМодуля("заблокированный модуль нельзя зарегистрировать")
        missing = set(манифест.зависимости) - self._модули.keys()
        if missing:
            raise ОшибкаМодуля("отсутствуют зависимости: " + ", ".join(sorted(missing)))
        self._модули[манифест.название] = манифест

    def проверить_файл(self, название: str, путь: str | Path) -> bool:
        манифест = self.получить(название)
        return хэш_файла(путь) == манифест.контрольная_сумма

    def получить(self, название: str) -> МанифестМодуля:
        try:
            return self._модули[название]
        except KeyError as exc:
            raise ОшибкаМодуля("модуль не зарегистрирован") from exc

    def список(self) -> tuple[МанифестМодуля, ...]:
        return tuple(self._модули.values())
