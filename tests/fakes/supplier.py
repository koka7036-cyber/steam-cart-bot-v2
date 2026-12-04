"""Синтетический поставщик для тестов без сети и реальных закупок."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, replace
import json
import re
from threading import Lock

from supplier_model import ТоварПоставщика
from supplier_purchase import (
    ОтветЗакупки,
    ПланЗакупки,
    СостояниеЗакупки,
    проверить_переход,
    разобрать_ответ_закупки,
    собрать_план_закупки,
)
from supplier_purchase_journal import (
    КонфликтЗакупки,
    SQLiteЖурналЗакупок,
)


@dataclass(frozen=True)
class ДекодерЛокальногоПоставщика:
    """Тестовый decoder для явной одноединичной/JSON-массив схемы fake API.

    Quantity 1 возвращает строку как есть. Для нескольких единиц fake API
    возвращает JSON-массив строк; неизвестная форма и неверное число отказаны.
    Это фиктивный контракт тестового поставщика, не LittleFox и не live API.
    """

    товар_поставщика_id: int
    поставщик_id: str = field(default="local-fake-supplier", init=False)
    схема_id: str = field(default="local-fake-json-array-v1", init=False)

    def __post_init__(self) -> None:
        if (
            isinstance(self.товар_поставщика_id, bool)
            or not isinstance(self.товар_поставщика_id, int)
            or not 1 <= self.товар_поставщика_id <= 2**31 - 1
        ):
            raise ValueError("ID fake-товара должен быть положительным целым числом")

    def декодировать(self, данные: object, количество: int) -> tuple[str, ...]:
        if isinstance(количество, bool) or not isinstance(количество, int) or not 1 <= количество <= 100:
            raise ValueError("Количество fake-поставки вне допустимого диапазона")
        if not isinstance(данные, str) or not данные or len(данные) > 1024 * 1024:
            raise ValueError("Данные fake-поставки имеют недопустимый формат")
        if количество == 1:
            if re.fullmatch(r"FAKE-DELIVERY-[0-9]{6}", данные, flags=re.ASCII) is None:
                raise ValueError("Неизвестный формат одноединичной fake-поставки")
            return (данные,)
        try:
            values = json.loads(данные)
        except (json.JSONDecodeError, RecursionError):
            raise ValueError("Ожидался JSON-массив fake-поставки") from None
        if not isinstance(values, list) or len(values) != количество:
            raise ValueError("Размер JSON-массива не совпадает с количеством fake-поставки")
        if any(
            not isinstance(value, str)
            or re.fullmatch(r"FAKE-DELIVERY-[0-9]{6}-UNIT-[0-9]{3}", value, flags=re.ASCII) is None
            for value in values
        ):
            raise ValueError("JSON-массив содержит неизвестную единицу fake-поставки")
        if len(set(values)) != len(values):
            raise ValueError("JSON-массив содержит повторяющиеся fake-единицы")
        return tuple(values)


def _данные_fake_поставки(sequence: int, quantity: int) -> str:
    if quantity == 1:
        return f"FAKE-DELIVERY-{sequence:06d}"
    units = [
        f"FAKE-DELIVERY-{sequence:06d}-UNIT-{number:03d}"
        for number in range(1, quantity + 1)
    ]
    return json.dumps(units, ensure_ascii=True, separators=(",", ":"))


class ЛокальныйПоставщик:
    """В памяти имитирует каталог и идемпотентный контракт закупки."""

    def __init__(
        self,
        товары: list[ТоварПоставщика] | tuple[ТоварПоставщика, ...],
        *,
        исходный_статус: СостояниеЗакупки = СостояниеЗакупки.ВЫДАН,
    ) -> None:
        if not isinstance(товары, (list, tuple)) or any(
            not isinstance(item, ТоварПоставщика) for item in товары
        ):
            raise ValueError("Локальному поставщику нужен список нормализованных товаров")
        self._товары = {item.идентификатор_товара: item for item in товары}
        if len(self._товары) != len(товары):
            raise ValueError("Каталог локального поставщика содержит повторяющиеся ID")
        if not isinstance(исходный_статус, СостояниеЗакупки):
            raise ValueError("Локальному заказу требуется известный статус поставщика")
        self._исходный_статус = исходный_статус
        self._заказы_по_ключу: dict[str, tuple[tuple[object, ...], dict[str, object]]] = {}
        self._заказы_по_id: dict[str, dict[str, object]] = {}
        self._потерять_ответ = False
        self._отклонить_заказ = False
        self.чтений_заказа = 0
        self._заказ_lock = Lock()

    def каталог(self) -> tuple[ТоварПоставщика, ...]:
        """Вернуть независимый snapshot каталога с текущим синтетическим остатком."""
        return tuple(
            replace(item, доступно=self._доступно(item.идентификатор_товара))
            for item in self._товары.values()
        )

    def потерять_следующий_ответ(self) -> None:
        """Смоделировать таймаут после принятия очередного заказа."""
        self._потерять_ответ = True

    def отклонить_следующий_заказ(self) -> None:
        """Смоделировать ошибку API до принятия очередного заказа."""
        self._отклонить_заказ = True

    @property
    def количество_заказов(self) -> int:
        return len(self._заказы_по_id)

    def создать_заказ(self, план: ПланЗакупки) -> dict[str, object]:
        """Принять синтетический заказ; повтор ключа возвращает исходный ответ."""
        with self._заказ_lock:
            return self._создать_заказ_под_lock(план)

    def _создать_заказ_под_lock(self, план: ПланЗакупки) -> dict[str, object]:
        товар, проверенный = self._проверить_план(план)
        binding = (
            проверенный.товар_id,
            проверенный.количество,
            проверенный.цена_единицы_коп,
            проверенный.максимум_итого_коп,
            проверенный.итого_по_снимку_коп,
            tuple(sorted(проверенный.тело_для_запроса().items())),
        )
        existing = self._заказы_по_ключу.get(проверенный.ключ_идемпотентности)
        if existing is not None:
            if existing[0] != binding:
                raise ValueError("Ключ уже связан с другими параметрами заказа")
            return deepcopy(existing[1])

        if self._отклонить_заказ:
            self._отклонить_заказ = False
            raise RuntimeError("Локальный поставщик смоделировал синтетическую ошибку API")

        stock = товар.доступно
        if stock is not None and stock < проверенный.количество:
            raise ValueError("У локального поставщика недостаточно товара")
        total = проверенный.цена_единицы_коп * проверенный.количество
        if total > проверенный.максимум_итого_коп:
            raise ValueError("Расчётная сумма превышает лимит закупки")

        order_id = f"FAKE-ORDER-{len(self._заказы_по_id) + 1:06d}"
        response: dict[str, object] = {
            "ok": True,
            "data": {
                "id": order_id,
                "status": self._исходный_статус.value,
                "product": {"id": проверенный.товар_id},
                "quantity": проверенный.количество,
                "total_kopeks": total,
            },
        }
        if self._исходный_статус is СостояниеЗакупки.ВЫДАН:
            response["data"]["delivery_data"] = self._данные_выдачи(
                len(self._заказы_по_id) + 1, проверенный.количество,
            )
        self._заказы_по_id[order_id] = response
        self._заказы_по_ключу[проверенный.ключ_идемпотентности] = (binding, response)
        if stock is not None:
            self._товары[товар.идентификатор_товара] = replace(товар, доступно=stock - проверенный.количество)

        if self._потерять_ответ:
            self._потерять_ответ = False
            raise TimeoutError("Локальный поставщик смоделировал синтетический таймаут")
        return deepcopy(response)

    def получить_заказ(self, заказ_id: str) -> dict[str, object]:
        """Вернуть синтетический ответ GET, не создавая заказ повторно."""
        self.чтений_заказа += 1
        response = self._заказы_по_id.get(заказ_id)
        if response is None:
            raise KeyError("Заказ локального поставщика не найден")
        return deepcopy(response)

    def изменить_статус(self, заказ_id: str, статус: СостояниеЗакупки) -> None:
        """Продвинуть синтетический заказ только по допустимому переходу статуса."""
        if not isinstance(статус, СостояниеЗакупки):
            raise ValueError("Локальному заказу задан неизвестный статус")
        response = self._заказы_по_id.get(заказ_id)
        if response is None:
            raise KeyError("Заказ локального поставщика не найден")
        data = response.get("data")
        if not isinstance(data, dict):
            raise ValueError("Синтетический ответ заказа повреждён")
        try:
            previous = СостояниеЗакупки(data.get("status"))
        except ValueError:
            raise ValueError("Синтетический заказ содержит неизвестный статус") from None
        if not проверить_переход(previous, статус):
            raise ValueError("Недопустимый переход статуса синтетического заказа")
        delivery_data = None
        if статус is СостояниеЗакупки.ВЫДАН:
            sequence = int(заказ_id.rsplit("-", 1)[-1])
            quantity = data.get("quantity")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
                raise ValueError("Синтетический заказ содержит недопустимое количество")
            delivery_data = self._данные_выдачи(sequence, quantity)
        data["status"] = статус.value
        if delivery_data is None:
            data.pop("delivery_data", None)
        else:
            data["delivery_data"] = delivery_data

    def _проверить_план(self, план: ПланЗакупки) -> tuple[ТоварПоставщика, ПланЗакупки]:
        if not isinstance(план, ПланЗакупки):
            raise ValueError("Локальному поставщику нужен проверенный план закупки")
        товар = self._товары.get(str(план.товар_id))
        if товар is None:
            raise ValueError("Товар отсутствует в локальном каталоге поставщика")
        price_kopeks = товар.цена_единицы * 100
        if price_kopeks != price_kopeks.to_integral_value():
            raise ValueError("Цена локального товара должна быть выражена в целых копейках")
        body = план.тело_для_запроса()
        client_order_id = body.get("client_order_id")
        проверенный = собрать_план_закупки(
            ключ_идемпотентности=план.ключ_идемпотентности,
            товар_id=план.товар_id,
            количество=план.количество,
            цена_единицы_коп=int(price_kopeks),
            доступно=None,
            максимум_итого_коп=план.максимум_итого_коп,
            client_order_id=client_order_id if isinstance(client_order_id, str) else None,
        )
        if (
            план.режим != "dry_run"
            or план.закупка_разрешена is not False
            or проверенный != план
        ):
            raise ValueError("План не соответствует каталогу и безопасному режиму")
        return товар, проверенный




    def _доступно(self, товар_id: str) -> int | None:
        return self._товары[товар_id].доступно

    @staticmethod
    def _данные_выдачи(sequence: int, _quantity: int) -> str:
        """Сохранить прежнюю форму выдачи общего fake-поставщика."""
        return f"FAKE-DELIVERY-{sequence:06d}"


class ЛокальныйМультиЕдиничныйПоставщик(ЛокальныйПоставщик):
    """Явный synthetic provider для тестовой JSON-схемы multi-unit ответа."""

    @staticmethod
    def _данные_выдачи(sequence: int, quantity: int) -> str:
        return _данные_fake_поставки(sequence, quantity)


class ЛокальнаяЗакупка:
    """Тестовый поток, который пишет в журнал до обращения к fake-поставщику."""

    def __init__(self, поставщик: ЛокальныйПоставщик, журнал: SQLiteЖурналЗакупок) -> None:
        if not isinstance(поставщик, ЛокальныйПоставщик):
            raise ValueError("Локальному сценарию требуется синтетический поставщик")
        if not isinstance(журнал, SQLiteЖурналЗакупок):
            raise ValueError("Локальному сценарию требуется SQLite-журнал закупок")
        self.поставщик = поставщик
        self.журнал = журнал

    def создать(self, план: ПланЗакупки) -> ОтветЗакупки:
        запись = self.журнал.зарегистрировать(план)
        if запись.состояние.value != "prepared":
            raise КонфликтЗакупки("Операция уже запущена; для продолжения используйте восстановление")
        действие = self.журнал.начать_попытку(план.ключ_идемпотентности)
        if действие.метод != "POST":
            raise КонфликтЗакупки("Для новой операции ожидался POST поставщика")
        return self._выполнить(план.ключ_идемпотентности, план, действие.метод)

    def восстановить(self, ключ_идемпотентности: str) -> ОтветЗакупки:
        действие = self.журнал.начать_попытку(ключ_идемпотентности)
        план = self.журнал.получить_план(ключ_идемпотентности)
        if план is None:
            raise KeyError("Параметры операции не найдены в журнале")
        if действие.метод == "POST":
            return self._выполнить(ключ_идемпотентности, план, "POST")
        if действие.метод == "GET" and действие.заказ_id is not None:
            return self._выполнить(ключ_идемпотентности, план, "GET", действие.заказ_id)
        raise ValueError("Журнал вернул неподдерживаемое действие восстановления")

    def _выполнить(
        self,
        ключ_идемпотентности: str,
        план: ПланЗакупки,
        метод: str,
        заказ_id: str | None = None,
    ) -> ОтветЗакупки:
        try:
            сырой_ответ = (
                self.поставщик.создать_заказ(план)
                if метод == "POST"
                else self.поставщик.получить_заказ(заказ_id or "")
            )
            ответ = разобрать_ответ_закупки(план, сырой_ответ)
        except Exception:
            self.журнал.обновить(
                ключ_идемпотентности,
                состояние=СостояниеЗакупки.ВОССТАНАВЛИВАЕТСЯ,
            )
            raise
        self.журнал.обновить(
            ключ_идемпотентности,
            состояние=ответ.состояние,
            заказ_id=ответ.идентификатор,
        )
        return ответ
