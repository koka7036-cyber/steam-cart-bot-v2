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

Профиль автоматического резервирования: `py -3.12 -m pytest -q tests/test_scheduled_backup.py tests/test_offline_recovery.py tests/test_steam_account_cache.py` — **38 passed**. Набор на синтетических временных каталогах проверяет Playerok ledger в manifest, checksum snapshot, немедленный запуск, повтор после ошибки, безопасную остановку и сохранение прежних резервных копий. Отдельная проверка также подтвердила чтение manifest версии 1.

После интеграции планировщика в `bot.py` и deployment manifest: полный `py -3.12 -m pytest -q` — **777 passed**; `py -3.12 -m compileall -q bot.py scheduled_backup.py offline_recovery.py` и `git diff --check` прошли. Синтаксис `update_bot.ps1` проверен локальным PowerShell parser. GitHub Actions для коммита `4167d8b946fe979b6b67a3ebdb76505ff612e756` прошёл: [run 46775518256](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46775518256).

На кодовом коммите `1744bf217da98a42d1b0ecbe7156491f3ec720c3` целевые Playerok/preflight-тесты на Python 3.12 прошли: **284 passed**. Исторический полный локальный прогон выявил шесть ошибок fixture; GitHub Actions run [46760087222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46760087222) завершился для старого SHA результатом **763 passed, 6 failed, 2 skipped**.

В кодовом коммите `74bd2e62a8e6ffda1502e0d8e95429bd82dd04bf` добавлены отсутствующие безопасные stubs в AST fixtures `tests/test_delivery_lifecycle.py` и `tests/test_telegram_admin_bootstrap.py`. Целевой профиль двух файлов прошёл: **33 passed**; полный Python 3.12 набор: **771 passed**. GitHub Actions run [46772152800](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46772152800) для HEAD `666a92cf67e7aef604ace13f3dc50ea5b1823662` прошёл regression, PowerShell syntax и Playerok SDK smoke.

## Ограничения безопасности тестирования

- Внешние marketplace API должны заменяться mock/fake транспортом.
- Не использовать реальные заказы, реальные Steam аккаунты и Steam Trade Offers.
- Резервные копии для migration/recovery-тестов создавать только в отдельном временном каталоге с synthetic данными.
- Успех синтаксиса, SDK smoke или отдельных тестов не доказывает готовность всей системы.
- Автовыдача и внешние изменяющие операции остаются выключенными до отдельного приемочного разрешения.
