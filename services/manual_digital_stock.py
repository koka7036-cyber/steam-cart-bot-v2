"""Локальный ручной импорт цифровых материалов в защищённый склад."""
from dataclasses import dataclass
from product_model import Product
import re
import unicodedata

from services.supplier_delivery_vault import (
    ЗашифрованноеХранилищеВыдачи, КонфликтМатериала, ОшибкаХранилищаВыдачи,
)


class ManualStockError(ValueError):
    """Безопасная ошибка проверки без содержимого материалов."""


class ManualStockConflict(ManualStockError):
    """Партия, материал или уникальность требуют проверки оператором."""


@dataclass(frozen=True)
class ManualStockPreview:
    product_id: str
    batch_id: str
    quantity: int


@dataclass(frozen=True)
class ManualStockResult:
    product_id: str
    batch_id: str
    quantity: int
    created: bool


def _validate(product_id, batch_id, keys):
    if (type(product_id) is not str or not 1 <= len(product_id) <= 256
            or product_id != product_id.strip() or "://" in product_id
            or any(unicodedata.category(c).startswith("C") for c in product_id)):
        raise ManualStockError("Некорректный идентификатор товара.")
    if type(batch_id) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", batch_id, re.ASCII):
        raise ManualStockError("Некорректный идентификатор партии.")
    if type(keys) is not tuple or not 1 <= len(keys) <= 100:
        raise ManualStockError("Нужно от 1 до 100 отдельных материалов.")
    for value in keys:
        if (type(value) is not str or not value or value != value.strip()
                or any(unicodedata.category(c).startswith("C") for c in value)):
            raise ManualStockError("Материалы не должны быть пустыми или содержать управляющие символы и краевые пробелы.")
        try:
            size = len(value.encode("utf-8"))
        except UnicodeError:
            raise ManualStockError("Некорректная кодировка материала.") from None
        if size > 4096:
            raise ManualStockError("Материал превышает допустимый размер.")
    if len(set(keys)) != len(keys):
        raise ManualStockConflict("В партии повторяется материал.")
    return ManualStockPreview(product_id, batch_id, len(keys))


class ManualStockImporter:
    """Не запускает выдачу и не обращается к поставщикам.

    Уникальность сравнивается по точным байтам UTF-8 с защищёнными поставками.
    При недоступной версии ключа, повреждении или превышении лимита проверки
    импорт блокируется. Каталог и права оператора проверяет вызывающий код.
    """

    def __init__(self, vault: ЗашифрованноеХранилищеВыдачи):
        if not isinstance(vault, ЗашифрованноеХранилищеВыдачи):
            raise ManualStockError("Защищённое хранилище недоступно.")
        self._vault = vault

    def preview(self, product_id, batch_id, keys):
        """Только проверка входа, без открытия склада и раскрытия материалов."""
        return _validate(product_id, batch_id, keys)

    def audit(self):
        """Проверить защищённые материалы без раскрытия содержимого."""
        try:
            return self._vault.проверить_уникальность_всех_материалов()
        except КонфликтМатериала:
            raise ManualStockConflict("Уникальность склада не подтверждена.") from None
        except ОшибкаХранилищаВыдачи:
            raise ManualStockError("Защищённое хранилище недоступно.") from None

    def apply(self, product_id, batch_id, keys, *, confirmed=False):
        preview = _validate(product_id, batch_id, keys)
        if confirmed is not True:
            raise ManualStockError("Требуется подтверждение локального импорта.")
        try:
            created = self._vault._импортировать_ручные_материалы(product_id, batch_id, keys)
        except КонфликтМатериала:
            raise ManualStockConflict("Конфликт партии, материала или неподтверждённая целостность склада.") from None
        except ОшибкаХранилищаВыдачи:
            raise ManualStockError("Защищённый импорт не выполнен. Проверьте состояние хранилища.") from None
        return ManualStockResult(preview.product_id, preview.batch_id, preview.quantity, created)


class ManualStockDashboard:
    """Разрешает локальный импорт только активного цифрового товара."""
    def __init__(self, read_catalog, guard, open_importer, open_auditor=None):
        self._catalog = read_catalog
        self._guard = guard
        self._open = open_importer
        self._open_auditor = open_auditor or open_importer

    @staticmethod
    def _eligible(product):
        return (isinstance(product, Product) and product.catalog_active is True
                and product.delivery_method in ("key", "digital_material"))

    def products(self):
        return [{"id": p.product_id, "name": p.name} for p in self._catalog() if self._eligible(p)]

    def audit(self):
        """Проверка по запросу под блокировкой, без изменения склада."""
        with self._guard():
            with self._open_auditor() as importer:
                return importer.audit()

    def apply(self, product_id, batch_id, keys):
        from services.digital_binding_editor import BindingInputError
        with self._guard():
            matches = [p for p in self._catalog() if isinstance(p, Product) and p.product_id == product_id]
            if len(matches) != 1 or not self._eligible(matches[0]):
                raise BindingInputError("Выберите активный цифровой товар.")
            with self._open() as importer:
                return importer.apply(product_id, batch_id, keys, confirmed=True)
