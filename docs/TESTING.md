# Проверки и фактические результаты

## Локальные команды

Python-тесты запускаются из корня репозитория. Базовые зависимости перечислены в `requirements.txt`, тестовые — в `requirements-dev.txt`, необязательный SDK Playerok — в `requirements-playerok.txt`.

Полный набор:

```powershell
py -3.12 -m pytest -q
```

Целевой набор Playerok и безопасного preflight:

```powershell
py -3.12 -m pytest -q tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_monitor.py tests/test_playerok_inbox.py tests/test_production_preflight.py
```

Проверка синтаксиса Python:

```powershell
py -3.12 -m compileall -q .
```

Проверка пробелов и конфликтных маркеров diff:

```powershell
git diff --check
```

GitHub Actions workflow `Python checks` дополнительно проверяет синтаксис deployment PowerShell, локальные PowerShell regression-тесты и контракты установленного Playerok SDK. Эти проверки не являются тестом доступности production API.

## Последние проверенные результаты

На кодовом коммите `1744bf217da98a42d1b0ecbe7156491f3ec720c3` целевые Playerok/preflight-тесты на Python 3.12 прошли: **284 passed**. Локальный полный набор: **765 passed, 6 failed, 2 warnings**. GitHub Actions run [46760087222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46760087222) завершился: Playerok SDK smoke и PowerShell syntax — PASS; Python regression — **763 passed, 6 failed, 2 skipped**.

Шесть известных regression-падений находятся в четырёх случаях `tests/test_delivery_lifecycle.py` и двух случаях `tests/test_telegram_admin_bootstrap.py`. AST-фикстуры не задают имена `load_verified_inventory_cache` и `build_admin_start_text` в изолированном namespace; некоторые конкурентные проверки поэтому завершаются раньше ожидаемого вызова. Эти тесты нельзя считать пройденными, а общий workflow — зелёным.

## Ограничения безопасности тестирования

- Внешние marketplace API должны заменяться mock/fake транспортом.
- Не использовать реальные заказы, реальные Steam аккаунты и Steam Trade Offers.
- Резервные копии для migration/recovery-тестов создавать только в отдельном временном каталоге с synthetic данными.
- Успех синтаксиса, SDK smoke или отдельных тестов не доказывает готовность всей системы.
- Автовыдача и внешние изменяющие операции остаются выключенными до отдельного приемочного разрешения.
