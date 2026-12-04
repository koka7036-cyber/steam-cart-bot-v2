"""Безопасный реестр подключаемых модулей без их импорта или запуска."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from pathlib import Path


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

    def __post_init__(self) -> None:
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
