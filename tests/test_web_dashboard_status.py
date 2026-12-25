from html.parser import HTMLParser
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from system_status import КомпонентСостояния, Состояние, СводкаОчереди, собрать_снимок
from product_model import Product
from services.sqlite_trading_read_model import (
    ОстаткиТовараЯдра,
    СводкаСкладаЯдра,
    ЗаписьИсторииСклада,
    ЗаписьСнимкаЗаказа,
)
from web_dashboard import (
    _допустимое_десятичное_значение,
    создать_сервер,
    запустить_если_включена,
)


class _ExternalResourceParser(HTMLParser):
    """Собирает внешние адреса загружаемых ресурсов, не считая обычные ссылки."""

    def __init__(self):
        super().__init__()
        self.external_urls = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        candidates = [attrs.get(name) or "" for name in ("src", "poster", "data")]
        if tag == "link":
            candidates.append(attrs.get("href") or "")
        candidates.extend(
            item.strip().split()[0]
            for item in (attrs.get("srcset") or "").split(",")
            if item.strip()
        )
        self.external_urls.extend(
            url for url in candidates
            if url.startswith(("http://", "https://", "//"))
        )


ТОКЕН = "8f44ec25b90c42d88dc0f9aa2a6d7f01"


@pytest.mark.parametrize("value", ["0", "12", "0.25", "9" * 64])
def test_pricing_decimal_validator_accepts_bounded_ascii_decimal(value):
    assert _допустимое_десятичное_значение(value) is True


@pytest.mark.parametrize(
    "value",
    ["", ".1", "1.", "1.2.3", "-1", "1e3", "١", "9" * 65, "9" * 63 + "x"],
)
def test_pricing_decimal_validator_rejects_non_decimal_and_unbounded_values(value):
    assert _допустимое_десятичное_значение(value) is False


@pytest.fixture
def web_server():
    snapshot = собрать_снимок([
        КомпонентСостояния("FunPay", Состояние.ОК),
        КомпонентСостояния("склад", Состояние.НЕИЗВЕСТНО),
        КомпонентСостояния("поставщик", Состояние.ОШИБКА, ошибка="секретная внутренняя причина"),
        КомпонентСостояния("Резервная копия", Состояние.ПРЕДУПРЕЖДЕНИЕ,
                           подробности="Последний файл: 2026-12-03 00:00 UTC; содержимое не проверено."),
    ], очередь=2, ошибки=1, доступные_сеты=4, записи_заказов_funpay=7,
        сводка_склада_ядра=СводкаСкладаЯдра(доступно=3, зарезервировано=2, использовано=1, ручная_проверка=0))
    server = создать_сервер(lambda: snapshot, ТОКЕН, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_status_endpoint_requires_bearer_token(web_server):
    for authorization in (None, "Bearer invalid-token-value-that-is-not-correct"):
        headers = {} if authorization is None else {"Authorization": authorization}
        request = urllib.request.Request(f"{web_server}/api/status", headers=headers)

        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)

        assert error.value.code == 401
        assert "секретная внутренняя причина" not in error.value.read().decode("utf-8")


def test_status_endpoint_rejects_token_in_url_and_untrusted_host(web_server):
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(f"{web_server}/api/status?token={ТОКЕН}", timeout=2)
    assert error.value.code == 401

    request = urllib.request.Request(web_server, headers={"Host": "example.invalid:8765"})
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=2)
    assert error.value.code == 421

    actual_port = int(web_server.rsplit(":", 1)[1])
    request = urllib.request.Request(web_server, headers={"Host": f"localhost:{actual_port + 1}"})
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=2)
    assert error.value.code == 421


def test_status_endpoint_returns_shared_snapshot_without_error_details(web_server):
    request = urllib.request.Request(
        f"{web_server}/api/status",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )

    with urllib.request.urlopen(request, timeout=2) as response:
        payload = json.loads(response.read().decode("utf-8"))
        headers = response.headers

    assert payload["состояние"] == "ошибка"
    assert payload["очередь"] == 2
    assert payload["доступные_сеты"] == 4
    assert payload["записи_заказов_funpay"] == 7
    assert payload["сводка_склада_ядра"] == {
        "доступно": 3,
        "зарезервировано": 2,
        "использовано": 1,
        "ручная_проверка": 0,
    }
    assert [item["имя"] for item in payload["компоненты"]] == [
        "FunPay", "склад", "поставщик", "Резервная копия",
    ]
    backup_component = payload["компоненты"][-1]
    assert backup_component["подробности"].endswith("содержимое не проверено.")
    assert "секретная внутренняя причина" not in json.dumps(payload, ensure_ascii=False)
    assert headers["Cache-Control"] == "no-store"
    assert headers["Access-Control-Allow-Origin"] is None


def test_status_endpoint_serializes_supplier_api_observation():
    snapshot = собрать_снимок([
        КомпонентСостояния(
            "API поставщиков",
            Состояние.ПРЕДУПРЕЖДЕНИЕ,
            задержка_мс=71,
            подробности="Последнее наблюдение устарело; новых запросов не было.",
        ),
    ])
    server = создать_сервер(lambda: snapshot, ТОКЕН, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/status",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["компоненты"] == [{
        "имя": "API поставщиков",
        "состояние": "предупреждение",
        "задержка_мс": 71,
        "подробности": "Последнее наблюдение устарело; новых запросов не было.",
    }]


def test_dashboard_page_is_russian_and_loads_only_local_script(web_server):
    with urllib.request.urlopen(web_server, timeout=2) as response:
        page = response.read().decode("utf-8")

    with urllib.request.urlopen(f"{web_server}/app.js", timeout=2) as response:
        script = response.read().decode("utf-8")

    assert "<title>Steam Cart Manager 3.0 — панель управления</title>" in page
    assert 'aria-label="Основная навигация"' in page
    assert 'aria-label="Основная навигация" hidden' in page
    assert 'href="#раздел-заказы"' in page
    assert 'id="раздел-заказы"' in page
    assert 'href="#раздел-каталог"' in page
    assert 'id="раздел-каталог"' in page
    assert 'href="#раздел-склад"' in page
    assert 'id="раздел-склад"' in page
    assert 'id="показать-остатки-склада"' in page
    assert 'src="/app.js"' in page
    resources = _ExternalResourceParser()
    resources.feed(page)
    assert resources.external_urls == []
    assert "fetch('/api/status'" in script
    assert "navigation.hidden = false" in script
    assert "textContent" in script
    assert "не подтверждено" in script
    assert "Доступные полные Steam-сеты" in page
    assert "Локальный склад торгового ядра" in page
    assert "сводка_склада_ядра" in script
    assert "component.подробности" in script
    assert "details.textContent" in script
    assert "Записи в журнале заказов FunPay" in page
    assert "Каталог подключаемых модулей" in page
    assert "Установленные модули" in page
    assert "установленные_модули" in script
    assert "код не запускается" in script
    assert "Пробное сравнение цен и наличия" in page
    assert "fetch('/api/suppliers/compare'" in script
    assert "renderSupplierComparison(data.текст)" in script
    assert "item.textContent = line.slice(2)" in script
    assert "comparison.innerHTML" not in script
    assert "fetch(`/api/inventory?${params}`" in script
    assert "cell.textContent = value" in script


def test_inventory_table_has_search_and_pagination_controls(web_server):
    with urllib.request.urlopen(web_server, timeout=2) as response:
        page = response.read().decode("utf-8")
    with urllib.request.urlopen(f"{web_server}/app.js", timeout=2) as response:
        script = response.read().decode("utf-8")

    assert 'id="поиск-остатков-склада"' in page
    assert 'id="предыдущая-страница-склада"' in page
    assert 'id="следующая-страница-склада"' in page
    assert "inventoryFilter" in script
    assert "inventoryPageSize" in script
    assert "inventoryRows" in script
    assert "inventoryLimitReached" in script
    assert "inventoryPrevious.addEventListener('click'" in script
    assert "inventoryNext.addEventListener('click'" in script


def test_orders_and_catalog_tables_have_search_and_pagination_controls(web_server):
    with urllib.request.urlopen(web_server, timeout=2) as response:
        page = response.read().decode("utf-8")
    with urllib.request.urlopen(f"{web_server}/app.js", timeout=2) as response:
        script = response.read().decode("utf-8")

    for element_id in (
        "поиск-заказов", "предыдущая-страница-заказов", "следующая-страница-заказов",
        "поиск-каталога", "предыдущая-страница-каталога", "следующая-страница-каталога",
    ):
        assert f'id="{element_id}"' in page
    assert "renderOrdersPage" in script
    assert "orderSearch" in script
    assert "renderCatalogPage" in script
    assert "catalogSearch" in script
    assert "Заказы магазина" in page
    assert "Загрузить заказы" in page
    assert all(
        f'<th scope="col">{heading}</th>' in page
        for heading in ("Заказ", "Товар", "Состояние", "Проверка")
    )
    assert 'id="фильтр-площадки-заказов"' in page
    assert 'id="фильтр-состояния-заказов"' in page
    assert "fetch(`/api/orders?${params}`" in script
    assert "ordersBody.replaceChildren()" in script
    assert "orderId.textContent = order.заказ_id" in script
    assert "Ожидает оплаты" in script
    assert "Результат выдачи не подтверждён" in script
    assert "Каталог товаров" in page
    assert 'id="строки-каталога"' in page
    assert "fetch(`/api/catalog?${params}`" in script
    assert "catalogBody.replaceChildren()" in script
    assert "catalogCell.textContent = value" in script
    assert "Кол-во в каталоге" in page
    assert "Финансы" in page
    assert 'id="загрузить-финансы"' in page
    assert 'id="период-обзора"' in page
    assert 'id="обзор-период-статус"' in page
    assert 'id="обзор-динамика"' in page
    assert "fetch('/api/finance' + financeQuery(period, currency)" in script
    assert "financeCurrencySelect" in script
    assert "financeCell.textContent = value" in script
    assert "Рыночные снимки" in page
    assert 'id="показать-рынок"' in page
    assert "fetch(`/api/market?${params}`" in script
    assert "Только сохранённые локальные снимки" in page
    assert "item.textContent = `${plugin.название}" in script
    assert "Сценарный расчёт цены без изменений" in page
    assert 'id="рассчитать-цену"' in page
    assert 'id="предел-изменения"' in page
    assert "fetch(`/api/pricing-preview?${params}`" in script
    assert "max_change: maxChange" in script
    assert "pricingCell.textContent = value" in script
    assert "innerHTML" not in script


def test_finance_group_tables_have_search_and_pagination_controls(web_server):
    with urllib.request.urlopen(web_server, timeout=2) as response:
        page = response.read().decode("utf-8")
    with urllib.request.urlopen(f"{web_server}/app.js", timeout=2) as response:
        script = response.read().decode("utf-8")

    for dimension in ("товары", "площадки", "поставщики"):
        for control in (
            f"поиск-финансов-{dimension}",
            f"предыдущая-страница-финансов-{dimension}",
            f"следующая-страница-финансов-{dimension}",
            f"страница-финансов-{dimension}",
            f"статус-финансов-{dimension}",
        ):
            assert f'id="{control}"' in page
    assert "financeGroupPageSize" in script
    assert "renderFinanceGroup" in script
    assert "group.rows" in script
    assert "group.search" in script
    assert "Отчёт загружен; некоторые группировки ограничены первыми 100 строками." in script


def test_dashboard_api_shows_read_only_plugin_catalog():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    manifests = ({
        "название": "catalog",
        "версия": "1.0.0",
        "автор_источник": "test",
        "контрольная_сумма": "a" * 64,
        "совместимая_версия_проекта": ">=2.0",
        "права": ["catalog.read"],
    },)
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_манифестов=lambda: manifests,
        поставщик_установленных_модулей=lambda: {
            "доступность": "доступна",
            "модули": ({"название": "catalog", "версия": "1.0.0", "включён": True,
                        "код_исполняется": False, "целостность": "проверена"},),
            "скрыто": 0,
        },
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/status",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["модули"]["доступность"] == "доступна"
    assert payload["модули"]["манифесты"][0]["название"] == "catalog"
    assert payload["модули"]["манифесты"][0]["статус"] == "только манифест"
    assert payload["установленные_модули"]["модули"][0]["включён"] is True
    assert payload["установленные_модули"]["модули"][0]["код_исполняется"] is False


def test_supplier_comparison_endpoint_is_authenticated_and_returns_plain_text():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_сравнения=lambda: "📦 <b>Сравнение</b>\nПоставщик: &lt;fake&gt;",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/suppliers/compare"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=2)
        assert error.value.code == 401

        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {ТОКЕН}"})
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            headers = response.headers
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["текст"] == "📦 Сравнение\nПоставщик: <fake>"
    assert headers["Cache-Control"] == "no-store"


def test_market_endpoint_is_authenticated_bounded_and_exposes_only_saved_summaries():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    market = {
        "лимит": 7,
        "обрезано": False,
        "товары": [{
            "товар_id": "steam-set",
            "название": "Набор карточек",
            "цена_продажи": "999.00",
            "валюта_продажи": "RUB",
            "статус": "есть_снимок",
            "минимальная_цена": "777.00",
            "валюта_рынка": "RUB",
            "предложений": 2,
            "доступно": 4,
            "позиция_цены": "выше минимума рынка",
            "направление": "вверх",
            "снимок_utc": "2026-12-03T00:00:00Z",
        }],
    }
    calls = []

    def market_provider(limit):
        calls.append(limit)
        return market

    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_рынка=market_provider,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/market?limit=7"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=2)
        assert error.value.code == 401

        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {ТОКЕН}"})
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            headers = response.headers
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == market
    assert calls == [7]
    encoded = json.dumps(payload, ensure_ascii=False)
    assert "seller_id" not in encoded
    assert "offer_id" not in encoded
    assert "живой" not in encoded.lower()
    assert headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "limit=2&limit=3", "extra=value"])
def test_market_endpoint_rejects_invalid_query_without_calling_provider(query):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    calls = []
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_рынка=lambda *_args: calls.append(True) or {},
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/market?{query}",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 400
    assert "параметры" in body.lower()
    assert calls == []


def test_market_endpoint_fails_closed_on_unexpected_provider_fields():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_рынка=lambda _limit: {
            "лимит": 1,
            "обрезано": False,
            "товары": [],
            "сырой_продавец": "private-seller-id",
        },
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/market",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 503
    assert "private-seller-id" not in body
    assert "временно недоступны" in body


def test_pricing_preview_endpoint_is_authenticated_and_returns_only_safe_dry_run_dto():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    preview = {
        "лимит": 1,
        "обрезано": False,
        "режим": "safe",
        "целевая_маржа": "0.2",
        "комиссия_продажи": "0.1",
        "комиссия_поставщика": "2",
        "лимит_изменения_процентов": "100",
        "товары": [{
            "товар_id": "steam-set",
            "название": "Набор карточек",
            "валюта": "RUB",
            "цена_сейчас": "60",
            "себестоимость_сценария": "52",
            "минимальная_цена": "74.28571428571428571428571429",
            "минимум_рынка": None,
            "валюта_рынка": None,
            "предложенная_цена": "74.28571428571428571428571429",
            "прибыль_после_комиссии": "14.85714285714285714285714286",
            "изменение_процентов": "23.80952380952380952380952382",
            "статус": "dry_run",
            "причина": "Расчёт выполнен; изменение требует ручной проверки.",
            "снимок_utc": None,
        }],
    }
    calls = []

    def provider(limit, mode, margin, sale_fee, supplier_fee, max_change):
        calls.append((limit, mode, margin, sale_fee, supplier_fee, max_change))
        return preview

    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_предпросмотра_цен=provider,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/pricing-preview?mode=safe&margin=0.2&sale_fee=0.1&supplier_fee=2&max_change=100&limit=1"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=2)
        assert error.value.code == 401
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {ТОКЕН}"})
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            headers = response.headers
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == preview
    assert calls == [(1, "safe", Decimal("0.2"), Decimal("0.1"), Decimal("2"), Decimal("100"))]
    assert "seller_id" not in json.dumps(payload)
    assert "offer_id" not in json.dumps(payload)
    assert headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("query", [
    "mode=aggressive&margin=0.2&sale_fee=0.1&supplier_fee=0&max_change=100",
    "mode=safe&margin=1&sale_fee=0.1&supplier_fee=0&max_change=100",
    "mode=safe&margin=0.2&sale_fee=1&supplier_fee=0&max_change=100",
    "mode=safe&margin=0.8&sale_fee=0.2&supplier_fee=0&max_change=100",
    "mode=safe&margin=-0.1&sale_fee=0.1&supplier_fee=0&max_change=100",
    "mode=safe&margin=0.2&sale_fee=0.1&supplier_fee=1e1001&max_change=100",
    "mode=safe&margin=0.2&sale_fee=0.1&supplier_fee=0&max_change=101",
    "mode=safe&margin=0.2&sale_fee=0.1",
    "mode=safe&margin=0.2&margin=0.3&sale_fee=0.1&supplier_fee=0&max_change=100",
    "mode=safe&margin=0.2&sale_fee=0.1&supplier_fee=0&max_change=100&unknown=x",
])
def test_pricing_preview_endpoint_rejects_invalid_scenario_without_calling_provider(query):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    calls = []
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_предпросмотра_цен=lambda *_args: calls.append(True) or {},
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/pricing-preview?{query}",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 400
    assert "параметры" in body.lower()
    assert calls == []


def test_pricing_preview_endpoint_fails_closed_on_extra_provider_fields():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_предпросмотра_цен=lambda *_args: {
            "сырой_ключ": "private-value",
        },
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/pricing-preview?mode=safe&margin=0.2&sale_fee=0.1&supplier_fee=0&max_change=100",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 503
    assert "private-value" not in body
    assert "временно недоступен" in body


def test_supplier_comparison_is_unavailable_without_provider_and_hides_provider_errors(web_server):
    request = urllib.request.Request(
        f"{web_server}/api/suppliers/compare",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=2)
    assert error.value.code == 503
    assert "Сравнение поставщиков временно недоступно" in error.value.read().decode("utf-8")

    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])

    def broken_provider():
        raise RuntimeError("SUPPLIER_PRIVATE_SECRET")

    server = создать_сервер(
        lambda: snapshot, ТОКЕН, порт=0, поставщик_сравнения=broken_provider,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/suppliers/compare",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 503
    assert "SUPPLIER_PRIVATE_SECRET" not in body


def test_orders_endpoint_requires_auth_and_returns_bounded_core_read_model():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    calls = []

    def orders_provider(limit, platform, state):
        calls.append((limit, platform, state))
        return (ЗаписьСнимкаЗаказа("Playerok", "deal-1", "steam-set", 2, "paid", 3),)

    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_заказов=orders_provider,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/orders?limit=8&platform=Playerok&state=paid"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=2)
        assert error.value.code == 401

        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {ТОКЕН}"})
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            headers = response.headers
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == {
        "лимит": 8,
        "заказы": [{
            "площадка": "Playerok", "заказ_id": "deal-1", "товар_id": "steam-set",
            "количество": 2, "состояние": "paid", "ревизия": 3,
                "источник": "sqlite_core", "состояние_площадки": None,
                "состояние_выдачи": None, "обновлено": None, "причина": None,
                "проверка_получателя": None,
        }],
    }
    assert calls == [(8, "Playerok", "paid")]
    assert "idempotency" not in json.dumps(payload).lower()
    assert headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("totals", [{}, {"всего": 12}])
def test_core_order_summary_endpoint_is_authenticated_aggregated_and_read_only(totals):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    calls = []

    def summary_provider():
        calls.append(True)
        return {
            **totals,
            "в_работе": 4,
            "ручная_проверка": 2,
            "выдача_не_подтверждена": 1,
        }

    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_сводки_заказов=summary_provider,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/orders/summary"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=2)
        assert error.value.code == 401

        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {ТОКЕН}"})
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            headers = response.headers
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == {
        "доступна": True,
        "источник": "ядро",
        **totals,
        "в_работе": 4,
        "ручная_проверка": 2,
        "выдача_не_подтверждена": 1,
    }
    assert calls == [True]
    assert "заказ_id" not in payload and "товар_id" not in payload
    assert headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("total", [6, True, 1.5])
def test_core_order_summary_rejects_invalid_or_inconsistent_total(total):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    server = создать_сервер(
        lambda: snapshot, ТОКЕН, порт=0,
        поставщик_сводки_заказов=lambda: {
            "всего": total, "в_работе": 4, "ручная_проверка": 2, "выдача_не_подтверждена": 1,
        },
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/orders/summary",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        assert error.value.code == 503
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_core_order_summary_endpoint_reports_missing_data_as_unavailable_not_zero():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_сводки_заказов=lambda: None,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/orders/summary",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == {"доступна": False, "источник": "ядро"}


@pytest.mark.parametrize("query", [
    "limit=0", "limit=101", "limit=3&limit=4", "platform=Playerok&platform=FunPay",
    "state=unknown", "extra=value", "limit=+1",
])
def test_orders_endpoint_rejects_ambiguous_or_invalid_filters_without_provider_call(query):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    calls = []
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_заказов=lambda *args: calls.append(args) or (),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/orders?{query}",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 400
    assert "параметры" in body.lower()
    assert calls == []


def test_orders_endpoint_hides_unavailable_provider_errors(web_server):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])

    def broken_provider(*_args):
        raise RuntimeError("DATABASE_PATH=private")

    server = создать_сервер(
        lambda: snapshot, ТОКЕН, порт=0, поставщик_заказов=broken_provider,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/orders",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 503
    assert "список заказов временно недоступен" in body.lower()
    assert "DATABASE_PATH" not in body


def test_catalog_endpoint_is_authenticated_bounded_and_exposes_only_public_product_fields():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    products = (
        Product(
            product_id="steam-set",
            category="Steam",
            name="Набор карточек",
            source="private-supplier",
            source_product_id="supplier-item-secret-id",
            purchase_price=Decimal("777.77"),
            sale_price=Decimal("999.00"),
            currency="RUB",
            quantity=4,
            delivery_method="steam_trade",
            risk_level="high",
            funpay_lot_id="123456",
            funpay_sets_per_item=1,
            playerok_item_id="private-listing-id",
            playerok_sets_per_item=1,
        ),
    )
    calls = []

    def catalog_provider():
        calls.append(True)
        return products

    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_каталога=catalog_provider,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/catalog?limit=7"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=2)
        assert error.value.code == 401

        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {ТОКЕН}"})
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            headers = response.headers
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == {
        "лимит": 7,
        "обрезано": False,
        "товары": [{
            "товар_id": "steam-set",
            "категория": "Steam",
            "название": "Набор карточек",
            "цена_продажи": "999.00",
            "валюта": "RUB",
            "количество_каталога": 4,
            "способ_выдачи": "steam_trade",
        }],
    }
    assert calls == [True]
    assert "777.77" not in json.dumps(payload)
    assert "private-supplier" not in json.dumps(payload)
    assert "supplier-item-secret-id" not in json.dumps(payload)
    assert "123456" not in json.dumps(payload)
    assert "private-listing-id" not in json.dumps(payload)
    assert headers["Cache-Control"] == "no-store"


def test_inventory_endpoint_is_authenticated_bounded_and_exposes_only_product_counts():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    rows = (ОстаткиТовараЯдра("steam-set", 2, 1, 3, 0),)
    calls = []

    def inventory_provider(limit):
        calls.append(limit)
        return rows

    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_остатков_склада=inventory_provider,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/inventory?limit=7"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=2)
        assert error.value.code == 401

        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {ТОКЕН}"})
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            headers = response.headers
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == {
        "лимит": 7,
        "предел_достигнут": False,
        "остатки": [{
            "товар_id": "steam-set",
            "доступно": 2,
            "зарезервировано": 1,
            "использовано": 3,
            "ручная_проверка": 0,
        }],
    }
    assert calls == [7]
    assert "unit_id" not in json.dumps(payload)
    assert headers["Cache-Control"] == "no-store"


def test_warehouse_history_endpoint_is_authenticated_and_exposes_only_safe_fields():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    rows = (ЗаписьИсторииСклада(
        "2026-01-02T00:00:00Z", "Товар зарезервирован", "steam-set", 2,
    ),)
    calls = []
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_истории_склада=lambda limit: calls.append(limit) or rows,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/inventory/history?limit=7"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=2)
        assert error.value.code == 401
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {ТОКЕН}"})
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            headers = response.headers
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == {
        "лимит": 7,
        "операции": [{
            "дата_время": "2026-01-02T00:00:00Z",
            "действие": "Товар зарезервирован",
            "товар_id": "steam-set",
            "количество": 2,
        }],
    }
    assert calls == [7]
    assert "unit_id" not in json.dumps(payload)
    assert headers["Cache-Control"] == "no-store"


def test_warehouse_history_section_is_present_in_dashboard():
    from web_dashboard import _HTML, _JS

    assert "История складских операций" in _HTML
    assert "fetch(`/api/inventory/history?${params}`" in _JS


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "limit=2&limit=3", "extra=value"])
def test_inventory_endpoint_rejects_invalid_query_without_calling_provider(query):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    calls = []
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_остатков_склада=lambda *_args: calls.append(True) or (),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/inventory?{query}",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 400
    assert "параметры" in body.lower()
    assert calls == []


def test_inventory_endpoint_hides_storage_errors():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_остатков_склада=lambda _limit: (_ for _ in ()).throw(
            RuntimeError("DATABASE_PATH=private")
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/inventory",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 503
    assert body == "Остатки склада временно недоступны"
    assert "DATABASE_PATH" not in body


@pytest.mark.parametrize("query", [
    "limit=0", "limit=101", "limit=2&limit=3", "extra=value", "activity=other",
    "activity=active&activity=all", "q=%00", "offset=-1", "offset=1000000",
])
def test_catalog_endpoint_rejects_invalid_query_without_calling_provider(query):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    calls = []
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_каталога=lambda *_args: calls.append(True) or (),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/catalog?{query}",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 400
    assert "параметры" in body.lower()
    assert calls == []


def test_catalog_endpoint_rejects_malformed_entries_even_beyond_requested_limit():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    product = Product(
        product_id="valid",
        category="Steam",
        name="Товар",
        source="supplier",
        source_product_id="source-id",
        purchase_price=Decimal("1.00"),
        sale_price=Decimal("2.00"),
        currency="RUB",
        quantity=1,
        delivery_method="key",
        risk_level="low",
    )
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_каталога=lambda: (product, object()),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/catalog?limit=1",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 503
    assert body == "Каталог товаров временно недоступен"


def test_finance_endpoint_is_authenticated_and_returns_aggregates_without_raw_records():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    records = (
        {
            "confirmed": True, "revenue": "100", "cost": "60", "commission": "10",
            "currency": "RUB", "supplier": "Поставщик", "product": "Товар A",
            "platform": "FunPay", "order_id": "private-order-id",
        },
        {
            "confirmed": True, "revenue": "200", "cost": "100", "commission": "20",
            "currency": "RUB", "supplier": "Поставщик", "product": "Товар A",
            "platform": "FunPay", "transaction_id": "private-transaction-id",
        },
    )
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_финансовых_записей=lambda: records,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/finance"
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=2)
        assert error.value.code == 401

        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {ТОКЕН}"})
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            headers = response.headers
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == {
        "статус": "готово",
        "период": "all",
        "доступные_валюты": ["RUB"],
        "заказов": 2,
        "валюта": "RUB",
        "выручка": "300",
        "себестоимость": "160",
        "комиссии": "30",
        "прибыль": "110",
        "возвраты": None,
        "расходы": None,
        "чистая_прибыль": None,
        "статус_корректировок": "нет_данных",
        "маржа_процентов": "36.67",
        "средний_чек": "150",
        "группы": {
            "товары": [{"название": "Товар A", "заказов": 2, "выручка": "300", "прибыль": "110"}],
            "категории": [{"название": "не указан", "заказов": 2, "выручка": "300", "прибыль": "110"}],
            "площадки": [{"название": "FunPay", "заказов": 2, "выручка": "300", "прибыль": "110"}],
            "поставщики": [{"название": "Поставщик", "заказов": 2, "выручка": "300", "прибыль": "110"}],
        },
        "группы_обрезаны": False,
        "причина": None,
        "динамика": [],
    }
    serialized = json.dumps(payload)
    assert "private-order-id" not in serialized
    assert "private-transaction-id" not in serialized
    assert headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    "records",
    [
        [{"confirmed": True, "revenue": "100", "cost": "60", "commission": "10"}],
        [
            {"confirmed": True, "revenue": "100", "cost": "60", "commission": "10", "currency": "RUB"},
            {"confirmed": True, "revenue": "100", "cost": "60", "commission": "10", "currency": "USD"},
        ],
        [{"confirmed": True, "revenue": "100", "cost": "60", "commission": "10", "currency": "RUB"},
         {"confirmed": True, "revenue": "100"}],
    ],
)
def test_finance_endpoint_hides_totals_when_currency_or_financial_values_are_ambiguous(records):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_финансовых_записей=lambda: records,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/finance",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["статус"] == "нужна_проверка"
    assert payload["валюта"] is None
    assert payload["выручка"] is None
    assert payload["прибыль"] is None
    assert payload["группы"] == {"товары": [], "категории": [], "площадки": [], "поставщики": []}
    assert payload["причина"]


@pytest.mark.parametrize(
    "query",
    ("unexpected=1", "period=5d", "period=", "period=7d&period=30d", "period=7d&unexpected=1"),
)
def test_finance_endpoint_rejects_invalid_query_parameters_without_calling_provider(query):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    calls = []
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_финансовых_записей=lambda: calls.append(True) or (),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/finance?{query}",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 400
    assert "параметры" in body.lower()
    assert calls == []


def test_finance_endpoint_accepts_period_and_filters_by_explicit_event_time():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(days=3)).isoformat()
    old = (now - timedelta(days=60)).isoformat()
    records = (
        {"confirmed": True, "revenue": "100", "cost": "60", "commission": "10",
         "currency": "RUB", "occurred_at": recent},
        {"confirmed": True, "revenue": "200", "cost": "100", "commission": "20",
         "currency": "RUB", "occurred_at": old},
    )
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_финансовых_записей=lambda: records,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/finance?period=30d",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["период"] == "30d"
    assert payload["статус"] == "готово"
    assert payload["заказов"] == 1
    assert payload["выручка"] == "100"
    assert payload["прибыль"] == "30"


def test_dashboard_keeps_store_status_available_when_plugin_file_is_unreadable():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])

    def broken_manifest_provider():
        raise ValueError("secret=must-not-be-shown")

    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_манифестов=broken_manifest_provider,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/status",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["состояние"] == "ок"
    assert payload["модули"] == {
        "доступность": "неизвестна",
        "манифесты": [],
        "скрыто": 0,
    }
    assert "must-not-be-shown" not in json.dumps(payload)


def test_dashboard_keeps_status_when_installed_plugin_provider_fails():
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        порт=0,
        поставщик_установленных_модулей=lambda: (_ for _ in ()).throw(
            RuntimeError("PACKAGE_BYTES_SECRET")
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/status",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["состояние"] == "ок"
    assert payload["установленные_модули"] == {
        "доступность": "неизвестна", "модули": [], "скрыто": 0,
    }
    assert "PACKAGE_BYTES_SECRET" not in json.dumps(payload)


def test_dashboard_rejects_mutating_http_methods(web_server):
    request = urllib.request.Request(
        f"{web_server}/api/status",
        data=b"{}",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
        method="POST",
    )

    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=2)

    assert error.value.code == 405
    assert error.value.headers["Allow"] == "GET"


def test_enabled_dashboard_passes_order_summary_and_history_providers(monkeypatch):
    kwargs = {}
    monkeypatch.setattr("web_dashboard.создать_сервер", lambda *args, **options: kwargs.update(options))
    summary = lambda: {"в_работе": 1}
    history = lambda platform, order, limit: ()

    запустить_если_включена(
        lambda: собрать_снимок([]),
        поставщик_сводки_заказов=summary,
        поставщик_истории_заказа=history,
        окружение={"DASHBOARD_ENABLED": "1", "DASHBOARD_TOKEN": ТОКЕН},
    )

    assert kwargs["поставщик_сводки_заказов"] is summary
    assert kwargs["поставщик_истории_заказа"] is history


def test_dashboard_configuration_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("DASHBOARD_ENABLED", raising=False)
    monkeypatch.delenv("DASHBOARD_TOKEN", raising=False)

    assert запустить_если_включена(lambda: собрать_снимок([])) is None


def test_dashboard_enabled_configuration_requires_long_token_and_loopback(monkeypatch):
    monkeypatch.setenv("DASHBOARD_ENABLED", "1")
    monkeypatch.setenv("DASHBOARD_TOKEN", "короткий")

    with pytest.raises(ValueError, match="32"):
        запустить_если_включена(lambda: собрать_снимок([]))

    with pytest.raises(ValueError, match="127.0.0.1"):
        создать_сервер(lambda: собрать_снимок([]), ТОКЕН, адрес="0.0.0.0")

    with pytest.raises(ValueError, match="ASCII"):
        создать_сервер(lambda: собрать_снимок([]), "я" * 32)


def test_dashboard_returns_generic_unavailable_when_snapshot_provider_fails():
    def provider():
        raise RuntimeError("внутренний токен=не-должен-попасть-в-ответ")

    server = создать_сервер(provider, ТОКЕН, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/status",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        response_body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 503
    assert "Состояние временно недоступно" in response_body
    assert "внутренний токен" not in response_body


def test_status_endpoint_serializes_unmeasured_counters_as_null():
    snapshot = собрать_снимок(
        [КомпонентСостояния("склад", Состояние.НЕИЗВЕСТНО)],
    )
    server = создать_сервер(lambda: snapshot, ТОКЕН, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/status",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["очередь"] is None
    assert payload["ошибки"] is None


def test_status_endpoint_serializes_measured_playerok_queue_breakdown():
    queue = СводкаОчереди(готово=2, отложено=1, обрабатывается=3, ручная_проверка=4, завершено=5)
    snapshot = собрать_снимок(
        [КомпонентСостояния("Playerok", Состояние.ОК)],
        сводка_очереди=queue,
    )
    server = создать_сервер(lambda: snapshot, ТОКЕН, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/status",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["очередь"] == 10
    assert payload["сводка_очереди"] == {
        "готово": 2,
        "отложено": 1,
        "обрабатывается": 3,
        "ручная_проверка": 4,
        "завершено": 5,
    }


def test_status_endpoint_returns_only_allowlisted_playerok_notification_counts():
    snapshot = собрать_снимок([КомпонентСостояния("Playerok", Состояние.ОК)])
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        поставщик_уведомлений_playerok=lambda: {
            "ожидают_отправки": 2,
            "отправляются": 1,
            "ручная_проверка": 3,
            "текст": "private-notification-marker",
            "chat_id": "private-chat-marker",
        },
        порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/status",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["уведомления_playerok"] == {
        "ожидают_отправки": 2,
        "отправляются": 1,
        "ручная_проверка": 3,
    }
    assert "private-notification-marker" not in json.dumps(payload)
    assert "private-chat-marker" not in json.dumps(payload)


@pytest.mark.parametrize(
    "summary",
    [
        {"ожидают_отправки": True, "отправляются": 0, "ручная_проверка": 0},
        {"ожидают_отправки": -1, "отправляются": 0, "ручная_проверка": 0},
        {"ожидают_отправки": 1001, "отправляются": 0, "ручная_проверка": 0},
    ],
)
def test_status_endpoint_marks_invalid_playerok_notification_counts_unavailable(summary):
    snapshot = собрать_снимок([])
    server = создать_сервер(
        lambda: snapshot,
        ТОКЕН,
        поставщик_уведомлений_playerok=lambda: summary,
        порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/status",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["уведомления_playerok"] is None


def test_settings_endpoint_requires_bearer_and_returns_allowlisted_snapshot(web_server):
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(f"{web_server}/api/settings", timeout=2)
    assert error.value.code == 401

    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(f"{web_server}/api/settings?token={ТОКЕН}", timeout=2)
    assert error.value.code == 401

    request = urllib.request.Request(
        f"{web_server}/api/settings",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    with urllib.request.urlopen(request, timeout=2) as response:
        payload = json.loads(response.read().decode("utf-8"))
        assert response.headers["Cache-Control"] == "no-store"

    assert payload == {
        "режим": "local_read_only",
        "источник": "явно указанный локальный каталог",
        "только_чтение": True,
        "внешние_подключения": False,
        "автовыдача": False,
        "изменение_цен_и_лотов": False,
    }


def test_dashboard_settings_navigation_is_russian_and_exposes_only_safe_mode(web_server):
    with urllib.request.urlopen(web_server, timeout=2) as response:
        page = response.read().decode("utf-8")
    assert 'href="#раздел-система"' in page
    assert 'href="#раздел-аналитика"' in page
    assert 'href="#раздел-настройки"' in page
    assert 'id="настройки-режима"' in page
    assert "Изменение настроек и конфигурации магазина из панели выключено" in page
    assert "C:\\CardBot" not in page


def test_dashboard_factory_rejects_unknown_settings_mode():
    with pytest.raises(ValueError, match="Неизвестный режим веб-панели"):
        создать_сервер(
            lambda: собрать_снимок([]),
            ТОКЕН,
            режим_панели="production",
            порт=0,
        )


def _serve_steam_accounts(provider):
    server = создать_сервер(
        lambda: собрать_снимок([]),
        ТОКЕН,
        поставщик_аккаунтов_steam=provider,
        порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}/api/steam/accounts"


def test_steam_accounts_endpoint_requires_bearer_and_does_not_read_provider():
    provider_calls = []
    server, thread, endpoint = _serve_steam_accounts(
        lambda: provider_calls.append(True) or {"active": None, "accounts": {}}
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(endpoint, timeout=2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 401
    assert provider_calls == []


def test_steam_accounts_endpoint_returns_allowlisted_fields_only():
    provider = lambda: {
        "active": "main",
        "accounts": {
            "main": {
                "display_name": "Основной профиль",
                "steam_id": "76561198000000000",
                "asf_bot": "MainBot",
                "cookie": "PRIVATE-STEAM-COOKIE",
                "steam_password": "PRIVATE-STEAM-PASSWORD",
                "резервы_ядра": {"резервов": 99},
            },
        },
    }
    server, thread, endpoint = _serve_steam_accounts(provider)
    request = urllib.request.Request(endpoint, headers={"Authorization": f"Bearer {ТОКЕН}"})
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == {
        "состояние": "настроено",
        "режим": "local_read_only",
        "связь": "не проверена",
        "аккаунты": [{
            "имя": "main",
            "отображаемое_имя": "Основной профиль",
            "steam_id": "76561198000000000",
            "asf_bot": "MainBot",
        }],
    }
    assert "PRIVATE-STEAM-COOKIE" not in json.dumps(payload)
    assert "PRIVATE-STEAM-PASSWORD" not in json.dumps(payload)


def test_steam_accounts_endpoint_rejects_query_without_reading_provider():
    provider_calls = []
    server, thread, endpoint = _serve_steam_accounts(
        lambda: provider_calls.append(True) or {"active": None, "accounts": {}}
    )
    request = urllib.request.Request(
        endpoint + "?steam_id=76561198000000000",
        headers={"Authorization": f"Bearer {ТОКЕН}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 400
    assert provider_calls == []


def test_steam_accounts_endpoint_returns_generic_unavailable_on_provider_error():
    def broken_provider():
        raise RuntimeError("steam_password=PRIVATE-STEAM-PASSWORD")

    server, thread, endpoint = _serve_steam_accounts(broken_provider)
    request = urllib.request.Request(endpoint, headers={"Authorization": f"Bearer {ТОКЕН}"})
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        response_body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert error.value.code == 503
    assert "Профили Steam временно недоступны" in response_body
    assert "PRIVATE-STEAM-PASSWORD" not in response_body


def _serve_steam_inventory(provider):
    server = создать_сервер(
        lambda: собрать_снимок([]), ТОКЕН,
        поставщик_инвентаря_steam=provider, порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}/api/steam/inventory"


def test_steam_inventory_requires_auth_before_calling_provider():
    calls = []
    server, thread, endpoint = _serve_steam_inventory(lambda profile: calls.append(profile))
    request = urllib.request.Request(
        endpoint, data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert error.value.code == 401
    assert calls == []


def test_steam_inventory_calls_provider_only_for_named_profile_and_allowlists_output():
    calls = []
    def provider(profile):
        calls.append(profile)
        return {
            "профиль": profile,
            "отображаемое_имя": "Основной",
            "steam_id_из_конфигурации": "76561198000000000",
            "профиль_asf": "MainBot",
            "связь_steamid64": "не подтверждена",
            "количество_карточек": 1,
            "полные_наборы": None,
            "доступность_наборов": "не подтверждена",
            "список_обрезан": False,
            "карточки": [{"игра": "Игра", "карточка": "Карточка", "количество": 1}],
            "asset_id": "MUST-NOT-LEAK",
        }
    server, thread, endpoint = _serve_steam_inventory(provider)
    request = urllib.request.Request(
        endpoint, data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {ТОКЕН}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert calls == ["main"]
    assert "asset_id" not in payload
    assert "MUST-NOT-LEAK" not in json.dumps(payload)
    assert payload["связь_steamid64"] == "не подтверждена"
    assert payload["карточки"] == [{"игра": "Игра", "карточка": "Карточка", "количество": 1}]


def test_steam_inventory_exchange_totals_survive_utf8_size_limit():
    cards = [
        {"игра": "И" * 125, "карточка": "К" * 115 + str(i), "количество": 1, "обменивается": flag}
        for i in range(250) for flag in (True, False)
    ]

    def provider(profile):
        return {
            "профиль": profile, "отображаемое_имя": "Основной",
            "steam_id_из_конфигурации": "76561198000000000", "профиль_asf": "MainBot",
            "связь_steamid64": "не подтверждена", "количество_карточек": len(cards),
            "доступность_наборов": "не подтверждена", "список_обрезан": False, "карточки": cards,
        }

    server, thread, endpoint = _serve_steam_inventory(provider)
    request = urllib.request.Request(
        endpoint, data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {ТОКЕН}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            body = response.read()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert len(body) <= 256 * 1024
    data = json.loads(body)
    assert data["список_обрезан"] is True
    assert data["количество_карточек"] == 500
    assert data["метки_обмена"] == {"обмениваемые": 250, "необмениваемые": 250, "нет_данных": 0}
    shown = len(data["карточки"])
    assert 0 < shown < len(cards)
    assert data["карточки"] == cards[:shown]
    data["карточки"].append(cards[shown])
    assert len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 256 * 1024


def test_steam_inventory_exchange_totals_are_checked_against_visible_rows():
    from web_dashboard import _метки_обмена_steam

    counts = {"обмениваемые": 1, "необмениваемые": 2, "нет_данных": 1}
    shown = [{"обменивается": True, "количество": 1}, {"количество": 1}]
    assert _метки_обмена_steam(counts, shown, 4, True) == counts
    assert _метки_обмена_steam(None, shown, 4, True) is None
    assert _метки_обмена_steam(None, shown, 2, False) == dict(counts, необмениваемые=0)
    with pytest.raises(ValueError):
        _метки_обмена_steam(None, shown, 1, True)
    with pytest.raises(ValueError):
        _метки_обмена_steam(None, shown, 3, False)
    with pytest.raises(ValueError):
        _метки_обмена_steam(counts, shown, 4, False)
    for bad in (dict(counts, нет_данных=True), dict(counts, обмениваемые=0, необмениваемые=3),
                dict(counts, asset_id="hidden"), dict(counts, необмениваемые=3)):
        with pytest.raises(ValueError):
            _метки_обмена_steam(bad, shown, 4, True)


def _serve_steam_route_preview(products, preview):
    server = создать_сервер(
        lambda: собрать_снимок([]), ТОКЕН,
        поставщик_товаров_маршрута_steam=products,
        поставщик_предпросмотра_маршрута_steam=preview,
        порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}"


def test_steam_route_products_requires_auth_before_reading_provider():
    calls = []
    server, thread, base = _serve_steam_route_preview(
        lambda: calls.append(True) or [{"товар": "steam-set", "название": "Набор"}],
        lambda *_args: {},
    )
    request = urllib.request.Request(f"{base}/api/steam/route-products")
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert error.value.code == 401
    assert calls == []


def test_steam_route_preview_is_post_only_and_redacts_unit_identity():
    calls = []
    def preview(product, quantity):
        calls.append((product, quantity))
        return {
            "товар": "Коллекционный набор",
            "профиль": "Основной",
            "доступно_наборов": 2,
            "запрошено_наборов": quantity,
            "доступно_карт": 4,
            "требуется_карт": quantity * 2,
            "резерв_создан": False,
        }
    server, thread, base = _serve_steam_route_preview(lambda: [], preview)
    headers = {"Authorization": f"Bearer {ТОКЕН}", "Content-Type": "application/json"}
    request = urllib.request.Request(
        f"{base}/api/steam/route-preview",
        data=json.dumps({"товар": "steam-set", "количество": 2}).encode("utf-8"),
        method="POST", headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert calls == [("steam-set", 2)]
    assert payload["профиль"] == "Основной"
    assert payload["резерв_создан"] is False
    assert "steamid64" not in payload and "unit_ids" not in payload


def test_steam_route_preview_rejects_duplicate_or_invalid_fields_before_provider():
    calls = []
    server, thread, base = _serve_steam_route_preview(
        lambda: [], lambda *_args: calls.append(True) or {},
    )
    headers = {"Authorization": f"Bearer {ТОКЕН}", "Content-Type": "application/json"}
    request = urllib.request.Request(
        f"{base}/api/steam/route-preview",
        data='{"товар":"steam-set","товар":"other","количество":1}'.encode("utf-8"),
        method="POST", headers=headers,
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert error.value.code == 400
    assert calls == []


def test_demo_mode_does_not_expose_local_steam_route_providers():
    calls = []
    server = создать_сервер(
        lambda: собрать_снимок([]), ТОКЕН,
        поставщик_товаров_маршрута_steam=lambda: calls.append("products") or [],
        поставщик_предпросмотра_маршрута_steam=lambda *_args: calls.append("preview") or {},
        режим_панели="demo",
        порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": f"Bearer {ТОКЕН}"}
    try:
        get_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/route-products",
            headers=headers,
        )
        with pytest.raises(urllib.error.HTTPError) as get_error:
            urllib.request.urlopen(get_request, timeout=2)
        post_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/route-preview",
            data=json.dumps({"товар": "steam-set", "количество": 1}).encode("utf-8"),
            method="POST",
            headers={**headers, "Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as post_error:
            urllib.request.urlopen(post_request, timeout=2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert get_error.value.code == 404
    assert post_error.value.code == 404
    assert calls == []


def _serve_steam_asf_status(provider):
    server = создать_сервер(
        lambda: собрать_снимок([]), ТОКЕН,
        поставщик_статуса_asf=provider, порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}/api/steam/asf-status"


def test_steam_asf_status_requires_auth_before_calling_provider():
    calls = []
    server, thread, endpoint = _serve_steam_asf_status(lambda profile: calls.append(profile))
    request = urllib.request.Request(
        endpoint, data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert error.value.code == 401
    assert calls == []


def test_steam_asf_status_returns_bounded_allowlisted_text_only():
    calls = []
    server, thread, endpoint = _serve_steam_asf_status(
        lambda profile: calls.append(profile) or (True, "MainBot: работает")
    )
    request = urllib.request.Request(
        endpoint, data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {ТОКЕН}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert calls == ["main"]
    assert payload == {"сообщение_asf": "MainBot: работает", "связь_steamid64": "не подтверждена"}


def test_steam_asf_status_hides_provider_errors():
    server, thread, endpoint = _serve_steam_asf_status(
        lambda _profile: (False, "steam_password=PRIVATE-SECRET")
    )
    request = urllib.request.Request(
        endpoint, data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {ТОКЕН}", "Content-Type": "application/json"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        response_body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert error.value.code == 503
    assert "PRIVATE-SECRET" not in response_body


def _serve_steam_asf_farming_status(provider):
    server = создать_сервер(
        lambda: собрать_снимок([]), ТОКЕН,
        поставщик_сводки_фарма_asf=provider, порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_port}/api/steam/asf-farming-status"


def test_steam_asf_farming_status_requires_auth_before_calling_provider():
    calls = []
    server, thread, endpoint = _serve_steam_asf_farming_status(
        lambda profile: calls.append(profile),
    )
    request = urllib.request.Request(
        endpoint, data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert error.value.code == 401
    assert calls == []


def test_steam_asf_farming_status_returns_only_bounded_allowlisted_fields():
    secret = "ASF-PRIVATE-SECRET"
    calls = []
    status = {
        "профиль_asf": "main",
        "подключено": True,
        "состояние_фарма": "активен",
        "игр_сейчас": 1,
        "игр_в_очереди": 2,
        "пароль": secret,
        "текущие_игры": [
            {"app_id": 730, "название": "CS2", "пароль": secret},
            {"app_id": True, "название": "Некорректный App ID"},
            {"app_id": 440, "название": "Недопустимый\nперенос"},
        ],
    }
    server, thread, endpoint = _serve_steam_asf_farming_status(
        lambda profile: calls.append(profile) or status,
    )
    request = urllib.request.Request(
        endpoint, data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
        headers={
            "Authorization": f"Bearer {ТОКЕН}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert calls == ["main"]
    assert payload == {
        "профиль_asf": "main",
        "подключено": True,
        "состояние_фарма": "активен",
        "игр_сейчас": 1,
        "игр_в_очереди": 2,
        "текущие_игры": [{"app_id": 730, "название": "CS2"}],
    }
    assert secret not in json.dumps(payload)


def test_steam_asf_farming_status_rejects_malformed_provider_data():
    server, thread, endpoint = _serve_steam_asf_farming_status(
        lambda _profile: {
            "профиль_asf": "main",
            "подключено": "true",
            "состояние_фарма": "активен",
            "игр_сейчас": 1,
            "игр_в_очереди": 2,
        },
    )
    request = urllib.request.Request(
        endpoint, data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
        headers={
            "Authorization": f"Bearer {ТОКЕН}",
            "Content-Type": "application/json",
        },
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        response_body = error.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert error.value.code == 503
    assert "true" not in response_body
