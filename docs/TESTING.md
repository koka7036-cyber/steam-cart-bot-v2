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

В Playerok cursor resume fake-сценарии проверяют обход 130 сделок за несколько ограниченных проходов, сверку накопительного `total_count` (когда API передаёт поле), полный возврат курсора к началу, повтор с начала после создания нового монитора и сброс прохода при изменении общего количества. Monitor-профиль: **92 passed**; полный набор Python 3.12 — **781 passed**. В первом полном запуске единожды упал `test_two_processes_cannot_reserve_the_same_asset_and_wal_remains_verified` с `PermissionError` при flush временного lock-файла; изолированный повтор прошёл, после чего полный набор прошёл повторно. Причина разового сбоя не установлена. GitHub Actions run [46847162091](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46847162091) на `66bd0ae`: tests, PowerShell syntax и Playerok SDK smoke — PASS.

Cursor пагинации проверяется в read-only тестах: `end_cursor` должен быть непустой строкой длиной до 4096 символов. Некорректный cursor останавливает сверку до следующего вызова API. Регрессионный тест проверяет неверные типы, пустую и чрезмерно длинную строку без живого API. Профиль `tests/test_playerok_monitor.py`: 90 passed; полный Python 3.12 набор на этом срезе: 779 passed. GitHub Actions для PR #203: run `46838952216`, tests, PowerShell syntax и Playerok SDK smoke прошли.

В рабочей ветке `codex/playerok-total-count-guard-2026-12-02`, stacked поверх Draft PR #181, выполнен целевой набор `tests/test_playerok_monitor.py tests/test_playerok_orders.py`: **259 passed**. Добавленные тесты до исправления воспроизводили успешный статус сверки при расхождении `total_count` и при изменении этого значения между страницами; после исправления оба сценария завершаются ошибкой неполной/несогласованной сверки. Полный Python 3.12 набор: **774 passed**. Изменение опубликовано Draft PR [#197](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/197); GitHub Actions run [46819363082](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46819363082): тесты, PowerShell syntax и Playerok SDK smoke — PASS.

На кодовом коммите `1744bf217da98a42d1b0ecbe7156491f3ec720c3` целевые Playerok/preflight-тесты на Python 3.12 прошли: **284 passed**. Исторический полный локальный прогон выявил шесть ошибок fixture; GitHub Actions run [46760087222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46760087222) завершился для старого SHA результатом **763 passed, 6 failed, 2 skipped**.

В кодовом коммите `74bd2e62a8e6ffda1502e0d8e95429bd82dd04bf` добавлены отсутствующие безопасные stubs в AST fixtures `tests/test_delivery_lifecycle.py` и `tests/test_telegram_admin_bootstrap.py`. Целевой профиль двух файлов прошёл: **33 passed**; полный Python 3.12 набор: **771 passed**. GitHub Actions run [46772152800](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46772152800) для HEAD `666a92cf67e7aef604ace13f3dc50ea5b1823662` прошёл regression, PowerShell syntax и Playerok SDK smoke.

## Ограничения безопасности тестирования

- Внешние marketplace API должны заменяться mock/fake транспортом.
- Не использовать реальные заказы, реальные Steam аккаунты и Steam Trade Offers.
- Резервные копии для migration/recovery-тестов создавать только в отдельном временном каталоге с synthetic данными.
- Успех синтаксиса, SDK smoke или отдельных тестов не доказывает готовность всей системы.
- Автовыдача и внешние изменяющие операции остаются выключенными до отдельного приемочного разрешения.
