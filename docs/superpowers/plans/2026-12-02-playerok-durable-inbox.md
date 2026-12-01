# Долговечная очередь событий Playerok — план

> **Для исполнителя:** выполнить автономно в текущей изолированной ветке `playerok-autonomous-development`; изменения ограничить Playerok.

**Цель:** сохранять нормализованные Playerok-события до обработки и восстанавливать незавершённые события после перезапуска без повторной выдачи и потери ссылки/текста сообщения.

**Архитектура:** события сохраняются в `pending_events` того же атомарного Playerok ledger. Новый диспетчер сериализует обработку отдельной межпроцессной блокировкой: записывает событие, вызывает существующий идемпотентный обработчик, затем удаляет запись из очереди. Сбой до подтверждения приводит к повторной обработке; обновление заказа остаётся идемпотентным. Очередь имеет предел 1000 событий и при заполнении отказывает без удаления старых.

**Варианты:** отдельная SQLite-база добавила бы второе runtime-хранилище и осложнила резервное копирование; только повторная синхронизация не восстанавливает сообщения. Выбран тот же ledger: одна резервируемая/атомарно заменяемая JSON-запись и минимальное число новых инфраструктурных компонентов.

**Ограничения:** только read-only Playerok; никаких реальных заказов, Steam выдачи, Trade Offers, секретов, токенов, ссылок или текста сообщений в spool. Не менять FunPay, delivery lifecycle/reconciliation и `.github/copilot-instructions.md`.

**Файлы:**
- `playerok_orders.py`: строгая схема, нормализация, дедупликация и атомарно совместимая сериализация pending events.
- `playerok_inbox.py`: сериализованный enqueue → обработка → ack и восстановление очереди.
- `bot.py`: обёртка callback и drain перед запуском монитора.
- `production_preflight.py`, `update_bot.ps1`: включить новый runtime-модуль в проверку и безопасное обновление.
- `tests/test_playerok_orders.py`, `tests/test_playerok_inbox.py`, `tests/test_playerok_monitor.py`: контракт, восстановление и fail-closed запуск.
- `README.md`: точная гарантия и её границы.

### Задача 1: Персистентная очередь Playerok

- [x] Добавить unit/integration regression tests на очередь, дедупликацию, crash/restart replay, атомарный ack, secret-redaction, malformed ledger и блокировку запуска при неудачном восстановлении.
- [x] Убедиться, что новые тесты падают на старой реализации: первичный RED-запуск завершился ошибкой импорта отсутствовавшего `acknowledge_pending_event`.
- [x] Добавить строгие pure-функции очереди в `playerok_orders.py` и orchestrator `playerok_inbox.py`.
- [x] Подключить callback к очереди, сохранить существующий `handle_playerok_event` как идемпотентный обработчик, выполнять drain перед запуском монитора.
- [x] Обновить русскую документацию об at-least-once обработке, fail-closed и остаточном окне до первой надёжной записи.
- [x] Завершить проверки перед публикацией. Playerok-профиль вместе с preflight: 249 passed. Полный набор на исходном Playerok checkout: 730 passed, 6 FAIL в несвязанных AST-тестах, которым не хватает test-only зависимостей (`load_verified_inventory_cache`, `build_admin_start_text`). Эти тесты и соответствующий production-код оставлены без изменений согласно Issue #72. `compileall`, `git diff --check` и pyflakes новых файлов/модуля очереди прошли; в `bot.py` остаются прежние предупреждения.
- [x] Выполнить commit/push в существующую Playerok-ветку и обновить Draft PR #176. На SHA `680cee2` GitHub Actions: Playerok SDK smoke и PowerShell syntax прошли; полный regression job завершился FAIL на 6 тестах вне Playerok scope, которые не изменялись согласно Issue #72.

**Review focus:** crash после enqueue / после обработки / до ack; конкурирующие процессы; дубликаты статусов и сообщений; битый/неизвестный queue schema; переполнение; raw URL/текст/cookie; старт бота до завершения replay.

### Задача 2: Управляемая остановка Playerok monitor

- [x] Проверить закреплённый `PyPlayerokAPI==1.1.5` без исполнения пакета: опубликованный wheel содержит async `PlayerokAccountListener.stop()`, останавливающий websocket и watchers.
- [x] Сначала добавить synthetic-тесты прерывания reconnect backoff и остановки активного listener; RED подтвердил отсутствие `PlayerokMonitor.stop()`.
- [x] Добавить программный `stop(timeout)`, отмену активной async-задачи, вызов SDK stop при очистке и безопасную остановку во время backoff.
- [x] Добавить русские статусы остановки в Telegram-уведомление и Dashboard.
- [x] Playerok inbox/orders/monitor + production preflight: 256 passed, включая неудачную очистку SDK listener и вызов stop при штатном завершении бота; compileall, pyflakes `playerok_monitor.py`, `playerok_orders.py`, `playerok_inbox.py` и тестового модуля монитора, а также `git diff --check` прошли.
- [x] Полный локальный набор: 737 passed, 6 failed — те же тесты вне Playerok scope (`load_verified_inventory_cache`, `build_admin_start_text`). Запрещённые тесты и production-код не изменялись.
- [x] Повторно изучен wheel закреплённого `PyPlayerokAPI==1.1.5` без установки и исполнения: `account/deals.py` передаёт `after_cursor` в `pagination.after`, SDK ограничивает `count` значением 24, а модель ответа содержит `page_info.end_cursor` и `has_next_page`. SHA-256 wheel: `68e6ad5bb92669f132f0ad8cee4af7040e63a1a0f969bcf0fcac3a0b43cf5ac7`. Это подтверждает интерфейс SDK, но не гарантии удалённого API о стабильности курсора/снимка и полноте длинного обхода; лимит пяти страниц (120 сделок) не увеличен, ограничение остаётся BLOCKED.
- [x] Последний проверенный commit/push: `fc5fb92` (`Record managed Playerok monitor shutdown verification`), PR #176 остаётся Draft. GitHub Actions run `46741942255`: SDK smoke и PowerShell syntax прошли; regression job завершился FAIL — 735 passed, 6 failed, 2 skipped. Шесть ошибок находятся в четырёх тестах `tests/test_delivery_lifecycle.py` и двух тестах `tests/test_telegram_admin_bootstrap.py`, вне разрешённого Playerok scope; запрещённые файлы не изменялись.

### Задача 3: Долговечные уведомления администратора Playerok

- [x] Воспроизвести разрыв между сохранением сделки и отправкой уведомления: повтор события уже не восстанавливает прежнее Telegram-сообщение.
- [x] Добавить строгую очередь `pending_notifications` с дедупликацией, ограничением 1000 записей, проверкой получателя/формата, очисткой URL и секретоподобных фрагментов.
- [x] Сохранять изменение сделки и сформированные уведомления одной атомарной записью; подтверждать уведомление после успешной отправки, сохранять очередь при отказе Telegram.
- [x] При отправке повторно проверять текущего администратора, чтобы устаревшая запись не ушла прежнему владельцу.
- [x] Ограничить отправку десятью попытками за проход (включая ошибки) и записывать экспоненциальную задержку повторов от 5 до 300 секунд; сбой Telegram не оставляет блокировку inbox на цикле повторов.
- [x] Устранить обнаруженный застой outbox при отсутствии открытых сделок: Playerok monitor теперь дренирует очереди после каждой периодической сверки, даже если API вернул пустой список.
- [x] Устранить блокировку очереди отложенным первым уведомлением; обрабатывать только готовые к повтору записи и считать неудачные попытки в лимите 10 за проход. Документация отмечает, что более новые уведомления могут быть доставлены раньше отложенных.
- [x] Ограничить долговечные истории unmatched-сообщений (10 000), ID трейд-сообщений на сделку (1000) и конфликтующих чатов на сделку (100); при заполнении не удалять записи, а оставить событие в durable inbox.
- [x] Добавить ограниченную по словарю ошибку переполнения с человекочитаемым русским логом; проверено, что raw URL и секретоподобный query не попадают в журнал диагностики.
- [x] Проверить crash/retry, повреждённые записи, повторную обработку, отказ отправки и запрет отправки бывшему администратору только на синтетических данных.
- [x] Целевой набор с проверкой oversized persisted histories и диагностики переполнения: 281 passed. Полный локальный набор: 762 passed, 6 failed, 2 warnings. Те же шесть ошибок остаются в `tests/test_delivery_lifecycle.py` (4) и `tests/test_telegram_admin_bootstrap.py` (2), вне Playerok scope; некоторые вызваны отсутствующими именами `load_verified_inventory_cache` и `build_admin_start_text`. Эти участки не изменялись.
- [x] `compileall` изменённых runtime-модулей и `bot.py`, pyflakes `playerok_orders.py`, `playerok_inbox.py`, `tests/test_playerok_notifications.py`, `git diff --check` прошли.
- [x] Коммиты `a0dddb1`, `ab22e13`, `b107824`, `e87ef33`, `9976459`, `816f60c`, `fa8ffe2` и `3143c38` отправлены в `playerok-autonomous-development`; Draft PR #176 обновлён без merge.
- [x] После диагностики переполнения: `py -3.12 -m pytest -q tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_monitor.py tests/test_playerok_inbox.py tests/test_production_preflight.py` — 281 passed; `git diff --check` перед коммитом прошёл.
- [x] GitHub Actions run `46754991066` на SHA `3143c38`: compile, Playerok SDK smoke и PowerShell syntax прошли; regression — 760 passed, 6 failed, 2 skipped. Шесть ошибок остаются в четырёх тестах `tests/test_delivery_lifecycle.py` и двух `tests/test_telegram_admin_bootstrap.py`, вне Playerok scope и без изменений в этом PR.

**Ограничение доставки уведомлений:** гарантия at-least-once. Если Telegram принял сообщение, а процесс упал до атомарного подтверждения, после восстановления возможно повторное сообщение. За проход выполняется максимум 10 попыток отправки; отложенные записи могут быть обойдены готовыми, поэтому уведомления могут прийти не по порядку. Повтор запускается новыми событиями, периодической сверкой и стартом бота. Отдельный фоновый поток отправки не добавлялся.

### Задача 4: проверка размера страницы сверки

- [x] Регрессионный тест показал, что страница из 25 сделок принималась как полная, хотя монитор запрашивает по 24 и ограничивает проход пятью страницами.
- [x] Вынести размер страницы в `_SYNC_PAGE_SIZE` и отклонять целиком страницу больше лимита до публикации любого события из неё.
- [x] RED: новый тест завершился `1 failed` с фактическим результатом `(25, None)` вместо `(0, "IncompleteDealPage")`.
- [x] GREEN: `tests/test_playerok_monitor.py` — 82 passed; целевой Playerok-набор с preflight — 282 passed.
- [x] Полный Python 3.12 набор — 763 passed, 6 failed, 2 warnings. Остались те же четыре AST-теста FunPay и два теста Telegram bootstrap; их код и тесты не изменялись согласно ограничениям Playerok-задачи.
- [x] `compileall`, pyflakes `playerok_monitor.py` и теста монитора, `git diff --check` прошли.
- [x] GitHub Actions run `46757173223` на SHA `61cdeb5`: compile, Playerok SDK smoke и PowerShell syntax прошли; regression — 761 passed, 6 failed, 2 skipped. Шесть ошибок те же: четыре `tests/test_delivery_lifecycle.py`, две `tests/test_telegram_admin_bootstrap.py`, вне Playerok scope.

### Задача 5: конкурентный replay между процессами

- [x] Добавлен Windows-совместимый тест с `spawn`: два процесса одновременно вызывают `drain_pending` с раздельными экземплярами файловых блокировок и одной общей synthetic durable-записью.
- [x] Проверено, что оба вызова завершаются успешно, обработчик получает событие ровно один раз, а очередь атомарно очищается.
- [x] Целевой набор Playerok с preflight — 283 passed; полный Python 3.12 набор — 764 passed, 6 failed, 2 warnings. Шесть прежних ошибок остаются вне Playerok scope.
- [x] `compileall`, pyflakes `tests/test_playerok_inbox.py` и `playerok_inbox.py`, `git diff --check` прошли.
- [x] GitHub Actions run `46758545196` на SHA `5b59ad3`: compile, Playerok SDK smoke и PowerShell syntax прошли; regression — 762 passed, 6 failed, 2 skipped, 2 warnings. Новых ошибок нет; шесть падений — те же тесты FunPay/Telegram вне Playerok scope.

### Задача 6: не удерживать inbox во время Telegram API

- [x] RED-тест подтвердил отсутствие отдельного `notification_lock`; разбор пути вызова показал, что Telegram-отправка выполнялась при удержанном inbox lock, поэтому callback с новым событием мог завершиться по таймауту до durable enqueue.
- [x] Разделить сериализацию событий и отправку уведомлений отдельными межпроцессными блокировками; занятый outbox lock оставляет уведомления в durable очереди, но не мешает event ingest.
- [x] Создать в runtime отдельный `.playerok-notifications.lock` с коротким ожиданием, подключить его в callback и восстановление.
- [x] Регрессионный тест блокирует synthetic отправку и подтверждает, что следующее событие атомарно записано, обработано и подтверждено до завершения отправки; дубликата уведомления нет.
- [x] Target Playerok/preflight — 284 passed; полный Python 3.12 набор — 765 passed, 6 failed, 2 warnings. Шесть старых ошибок вне Playerok scope.
- [x] `compileall`, targeted pyflakes и `git diff --check` прошли локально.
- [x] Опубликовать код и проверить GitHub Actions. Коммит `1744bf217da98a42d1b0ecbe7156491f3ec720c3` отправлен в `playerok-autonomous-development`; Draft PR #176 открыт и не объединён. На Python 3.12 целевой Playerok/preflight-набор — 284 passed. GitHub Actions run `46760087222`: SDK smoke и PowerShell syntax прошли; полный regression — 763 passed, 6 failed, 2 skipped. Падения — те же четыре теста `tests/test_delivery_lifecycle.py` и два `tests/test_telegram_admin_bootstrap.py`; Playerok-тесты новых изменений проходят.
