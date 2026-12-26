# Проверки и фактические результаты

## Не подтверждать неожиданные результаты Playerok callbacks — 2026-12-26

RED регрессии воспроизвели ACK durable события при `0`, строке, списке и словаре, а также удаление outbox уведомления при таких же невалидных результатах отправителя. Теперь событие остаётся в очереди, а исход уведомления переходит в `manual_review` без повторной отправки. Явный `False` отправителя по-прежнему использует ограниченный retry.

- Целевой набор `tests/test_playerok_inbox.py tests/test_playerok_notifications.py` — **30 passed**.
- Профиль Playerok/bootstrap: `./.venv/Scripts/python.exe -m pytest -q tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox.py tests/test_telegram_admin_bootstrap.py tests/test_production_preflight.py` — **331 passed**.
- `./.venv/Scripts/python.exe -m pyflakes playerok_inbox.py tests/test_playerok_inbox.py tests/test_playerok_notifications.py`, `./.venv/Scripts/python.exe -m compileall -q playerok_inbox.py tests/test_playerok_inbox.py tests/test_playerok_notifications.py` и `git diff --check` прошли.
- .venv находится в изолированной рабочей копии и игнорируется Git. Внешние API, Telegram, реальные сделки и выдача не запускались.
- GitHub Actions run [52000046069](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/52000046069) tests, Playerok SDK smoke и PowerShell syntax — **success**.

## Повторный обход Playerok после перезапуска — 2026-12-18

Синтетический аккаунт с семью страницами и лимитом пять проверяет остановку на границе прохода, сброс курсора нового экземпляра и повтор безопасной обработки первых страниц через file-backed SQLite таблицу с уникальным ID сделки. Ожидается семь уникальных записей при двенадцати вызовах callback. Тест не подтверждает поведение удалённого API.

- Целевой сценарий: `py -3.12 -m pytest -q tests/test_playerok_monitor.py::test_sync_restart_replays_pages_idempotently_without_losing_deals` — **1 passed**.
- Профиль Playerok/bootstrap: `py -3.12 -m pytest -q tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox.py tests/test_telegram_admin_bootstrap.py tests/test_production_preflight.py` — **323 passed**.

## Ошибка чтения очереди ручной сверки Playerok — 2026-12-17

Регрессии подтвердили, что ошибочный тип `pending_notifications`, некорректная запись и исключение чтения возвращают состояние ошибки; callback администратора показывает alert и не вызывает сборку/редактирование панели. Отдельно проверено, что ошибка между подсчётом страниц и сборкой текста не отображается как пустая очередь. `py -3.12 -m pytest -q tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox.py tests/test_telegram_admin_bootstrap.py tests/test_production_preflight.py` — **322 passed**. `py -3.12 -m compileall -q bot.py tests/test_playerok_orders.py` завершился успешно. Pyflakes проверяемых файлов показывает шесть прежних предупреждений `bot.py` (строки 944, 5818, 5914, 5943), новых предупреждений нет; тестовый файл чист. `git diff --check` выполнен. GitHub Actions run [50054401684](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/50054401684) — **success**. Сеть и Telegram не вызываются; тесты используют синтетические данные.

## Постраничная read-only сверка уведомлений Playerok — 2026-12-17

RED-сценарий подтвердил, что панель не могла открыть уведомления после первых пяти: вызов с `notification_page=1` завершался `TypeError`. После исправления страницы по пять записей, безопасное ограничение устаревшего номера страницы, кнопки навигации и admin-only callback проверены синтетически. Четыре целевых сценария — **4 passed**; полный профиль `py -3.12 -m pytest -q tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox.py tests/test_telegram_admin_bootstrap.py tests/test_production_preflight.py` — **320 passed**. `compileall`, pyflakes тестового файла и `git diff --check` прошли. В `bot.py` новых pyflakes предупреждений нет; шесть предупреждений совпадают с HEAD. GitHub Actions для нового изменения ещё не запускались. Внешние площадки и Telegram не вызываются; тесты не меняют очередь и не выполняют отправку.

## Не обрывать экранирование в панели Playerok — 2026-12-04

Регрессия с 277 обычными символами и следующим `<` воспроизводила незакрытую HTML-сущность `&lt` на границе лимита 280 символов; после исправления незавершённая сущность отсекается целиком. Playerok monitor/orders/notifications/inbox/bootstrap — **310 passed**, полный `py -3.12 -m pytest -q` — **809 passed**. Compileall, целевой pyflakes и `git diff --check` прошли; Telegram API не вызывается. GitHub Actions run [47330650696](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47330650696) прошёл regression tests, PowerShell syntax и Playerok SDK smoke.

## Приоритет прерванной отправки в панели Playerok — 2026-12-04

Новая регрессия создала шесть старых `manual_review` и одну `sending`, проверив, что незавершённая отправка оказывается в пределах первых пяти и явно помечается. Профиль monitor/orders/notifications/inbox/bootstrap — **309 passed**, полный `py -3.12 -m pytest -q` — **808 passed**. Compileall, целевой pyflakes и `git diff --check` прошли; проверки синтетические и не подключают внешние сервисы. GitHub Actions run [47329151902](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47329151902) прошёл regression tests, PowerShell syntax и Playerok SDK smoke.

## Read-only панель ручной сверки Playerok — 2026-12-04

Три новые регрессии проверяют список `manual_review`, безопасное HTML-экранирование, запрет доступа не-администратору и кнопку панели. Профиль `tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox.py tests/test_telegram_admin_bootstrap.py` — **308 passed**; полный `py -3.12 -m pytest -q` — **807 passed**. `compileall`, целевой pyflakes и `git diff --check` прошли. CI run [47328545856](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47328545856) на `8b326ff` прошёл все три job. Проверки синтетические; Telegram, площадки, бот, Steam/ASF и рабочие данные не запускались.

## Не повторять неясную отправку Telegram-уведомления Playerok — 2026-12-04

Новые синтетические тесты проверили: timeout после возможного принятия сообщения не вызывает автоматический повтор; сбой записи ACK после успешного send оставляет `sending`, а при восстановлении переводится в `manual_review`; старый outbox без состояния остаётся совместимым; явный отрицательный ответ отправителя продолжает отложенный retry. Профиль `tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox.py tests/test_telegram_admin_bootstrap.py` — **305 passed**. Полный `py -3.12 -m pytest -q` — **804 passed**. `compileall`, целевой pyflakes `playerok_inbox.py playerok_orders.py tests/test_playerok_notifications.py` и `git diff --check` прошли. GitHub Actions на head `358bcfc` — tests, PowerShell syntax и Playerok SDK smoke — прошли, run [47326919011](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47326919011). Внешний Telegram, Playerok, FunPay, Steam/ASF, runtime и рабочие данные не вызывались.

## Bootstrap администратора перед подключением Playerok — 2026-12-04

Добавлены синтетические регрессии: до настройки администратора клиент Playerok не создаётся; после первого успешного приватного bootstrap вызывается запуск монитора; повторный `/start` существующего администратора не создаёт повторный запуск. Команда `py -3.12 -m pytest -q tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox.py tests/test_telegram_admin_bootstrap.py` — **302 passed**. Полный `py -3.12 -m pytest -q` — **801 passed**. Compileall, pyflakes двух изменённых тестовых файлов и `git diff --check` прошли. Использованы fake/stub объекты; сеть, runtime-бот, внешние операции, Steam/ASF и рабочие данные не затрагивались. GitHub Actions для нового коммита ещё не запускались.

## Поздний конфликт сделки после финального статуса — 2026-12-04

Синтетические проверки подтвердили: после `confirmed`/`rolled_back` статус площадки остаётся неизменным, поздний `problem` переводит исполнение в `manual_review`, durable уведомление администратору ставится ровно один раз, replay не дублирует его. Playerok профиль (`monitor`, `orders`, `notifications`, `inbox`) — **297 passed**; полный набор `py -3.12 -m pytest -q` — **800 passed**. Compileall и целевой pyflakes `playerok_orders.py`/`tests/test_playerok_orders.py` прошли. Полный pyflakes `bot.py` сообщает 6 прежних предупреждений в импортах/строках 944, 5686, 5782 и 5811; изменённая функция чистая. `git diff --check` прошёл. GitHub Actions run [47300368625](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47300368625) прошёл tests, PowerShell syntax и Playerok SDK smoke.

## Противоречивый статус Playerok — 2026-12-04

Синтетический тест подтвердил, что `CONFIRMED` вместе с `has_problem=true` не должен становиться подтверждённой выдачей: до исправления он давал `confirmed`, после — `problem`. Команда `py -3.12 -m pytest -q tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox.py` — **294 passed**; `py -3.12 -m pytest -q` — **797 passed**. `compileall`, целевой pyflakes и `git diff --check` прошли. GitHub Actions run [47298709258](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47298709258) прошёл tests, PowerShell syntax и Playerok SDK smoke.

## Изолированное восстановление backup — 2026-12-04

Добавлены synthetic-only проверки восстановления согласованного snapshot в новую папку через API и CLI, отказа при существующем назначении и отказа при неполном backup. Восстановление сверяет исходные и записанные SHA-256, запускает read-only диагностику и не копирует manifest в рабочую папку. Профиль `tests/test_offline_recovery.py` — **26 passed**; полный набор Python 3.12 — **796 passed**. Pyflakes, compileall и `git diff --check` прошли. Ни один рабочий каталог или внешний сервис не использовался.

## Backup и диагностика Playerok — 2026-12-04

`offline_recovery.py` проверяет файл `playerok_orders.json`, если он существует. Новый backup включает байты журнала и SHA-256; старые manifest v1 без этой записи совместимы. Добавлены проверки hash mismatch, legacy manifest и повреждённой схемы без раскрытия содержимого. Профиль offline recovery: **22 passed**; полный набор Python 3.12: **792 passed**. Preflight тестовая пустая запись приведена к схеме `{"orders":{}}`. Плановое резервное копирование и restore пока отдельно не реализованы.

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

Защита Playerok ID от переводов строк проверяется синтетическими CR/LF, табуляцией, C0/C1 и Unicode-разделителями U+2028/U+2029. После изменения валидатора профиль `tests/test_playerok_orders.py tests/test_playerok_monitor.py tests/test_playerok_inbox.py tests/test_playerok_notifications.py` прошёл (**293 passed**), полный набор Python 3.12 — **789 passed**. GitHub Actions run [47262721601](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47262721601) на commit `46a296c` прошёл tests, Playerok SDK smoke и PowerShell syntax. Реальные API не вызываются.

SDK smoke устанавливает только закреплённый optional `PyPlayerokAPI==1.1.5` и проверяет сигнатуру `get_deals`, размер страницы по умолчанию и модель `ItemDealList.total_count`/alias `totalCount`. Сетевые запросы и авторизация в этом smoke не выполняются.

Пагинация Playerok проверяется fake-аккаунтом: после лимита пяти страниц следующий проход продолжает с сохранённого в памяти курсора; полный обход возвращается к началу; отказ durable callback, исключение и неожиданный результат callback не продвигают курсор. Callback восстановления durable очереди также должен вернуть только точный `True` или совместимый `None`; иначе статус фиксирует ошибку восстановления. Это не подтверждает стабильность курсоров на стороне удалённого API и не сохраняет курсор через перезапуск процесса.

Проверка 2026-12-04: тесты `tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox.py` — **282 passed**; полный `py -3.12 -m pytest -q` — **778 passed**. Пять новых вариантов (`0`, `1`, `""`, непустая строка и список) воспроизводили прежнее подтверждение события без доказательства сохранения; после исправления все закрыты. GitHub Actions run [47235893410](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47235893410) для кода `5e7514b` прошёл regression tests, Playerok SDK smoke и PowerShell syntax.

Проверка 2026-12-04: пять невалидных результатов callback recovery воспроизводили отсутствие ошибки; после правки `tests/test_playerok_monitor.py -k invalid_durable_queue_recovery_result` — **5 passed**. Все четыре Playerok-файла — **287 passed**, полный `py -3.12 -m pytest -q` — **783 passed**; `compileall`, целевой pyflakes и `git diff --check` прошли. GitHub Actions нового кода ожидаются после push.

Проверка 2026-12-02: SDK smoke на временной установке точной версии — PASS; целевой профиль Playerok/preflight — **284 passed**. На кодовом commit `416b94a` GitHub Actions run [46826103730](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46826103730): tests, PowerShell syntax и Playerok SDK smoke — PASS.

## Последние проверенные результаты

На изменении fail-closed начальной сверки Playerok (`7894aee`): профиль `tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox.py` — **277 passed**, полный набор — **773 passed** на Python 3.12. Проверены fake-сценарии: сбой до запуска listener, успешная повторная попытка, сверка сразу после подписки и обработка ошибок событий. GitHub Actions run [47138961911](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47138961911) прошёл regression tests, PowerShell syntax и Playerok SDK smoke.

На изменении Playerok pagination hardening (`5d28cdd`): целевой профиль `tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox.py tests/test_production_preflight.py` — **285 passed**; полный локальный набор Python 3.12 — **772 passed**. GitHub Actions run [46844485119](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46844485119) прошёл regression, PowerShell syntax и Playerok SDK smoke.

На кодовом коммите `1744bf217da98a42d1b0ecbe7156491f3ec720c3` целевые Playerok/preflight-тесты на Python 3.12 прошли: **284 passed**. Исторический полный локальный прогон выявил шесть ошибок fixture; GitHub Actions run [46760087222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46760087222) завершился для старого SHA результатом **763 passed, 6 failed, 2 skipped**.

В кодовом коммите `74bd2e62a8e6ffda1502e0d8e95429bd82dd04bf` добавлены отсутствующие безопасные stubs в AST fixtures `tests/test_delivery_lifecycle.py` и `tests/test_telegram_admin_bootstrap.py`. Целевой профиль двух файлов прошёл: **33 passed**; полный Python 3.12 набор: **771 passed**. GitHub Actions run [46772152800](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46772152800) для HEAD `666a92cf67e7aef604ace13f3dc50ea5b1823662` прошёл regression, PowerShell syntax и Playerok SDK smoke.

## Ограничения безопасности тестирования

- Внешние marketplace API должны заменяться mock/fake транспортом.
- Не использовать реальные заказы, реальные Steam аккаунты и Steam Trade Offers.
- Резервные копии для migration/recovery-тестов создавать только в отдельном временном каталоге с synthetic данными.
- Успех синтаксиса, SDK smoke или отдельных тестов не доказывает готовность всей системы.
- Автовыдача и внешние изменяющие операции остаются выключенными до отдельного приемочного разрешения.
