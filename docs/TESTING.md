# Тестирование Steam Cart Bot

## Атомарное применение событий Playerok — 2026-12-02

Профиль локальной проверки после объединения snapshot CAS, claim fencing и gated operational записи в одну SQLite write-транзакцию:

```powershell
py -3.12 -m pytest -q tests/test_playerok_inbox_consumer.py tests/test_sqlite_trading_store.py tests/test_catalog_command.py tests/test_playerok_orders.py
```

Профиль из четырёх тестовых файлов: 176 passed. Проверены устаревшая snapshot revision (включая совпадающий статус), истёкший claim, конкурентная гонка paid/refund, полный откат локальной транзакции и повторный callback после `INITIAL_SYNC`. Полная регрессия: `py -3.12 -m pytest -q` — 2 076 passed, 2 skipped. `py -3.12 -m compileall -q .` и `git diff --check` прошли. Точечный pyflakes изменённых service/test файлов прошёл; `bot.py` содержит два предупреждения pyflakes вне изменённых строк. Реальные площадки, Steam, выдача и рабочие данные не использовались.

## Фоновая сверка Playerok inbox — 2026-12-01

Worker обрабатывает durable receipts независимо от callback и использует существующие lease/fencing/retry очереди. Минимальный outbox в legacy JSON сохраняет receipt вместе с изменением заказа и очищается только после durable enqueue. Первичная `INITIAL_SYNC` сверка обновляет read-only snapshot без уведомления покупателя и без operational order/reservation. Тесты покрывают недоступность SQLite, сбой JSON ack после успешного enqueue, безопасный повтор и отсутствие утечки chat message/trade URL:

```powershell
py -3.12 -m pytest -q tests/test_playerok_event_adapter.py tests/test_playerok_orders.py tests/test_catalog_command.py tests/test_playerok_monitor.py tests/test_playerok_inbox_worker.py tests/test_playerok_inbox_consumer.py tests/test_updater_deployment_manifest.py
```

Проверяется и наличие worker в составе обновления. Runtime Playerok/Steam API, Telegram polling и рабочие данные не запускаются.

## GitHub Security CI — 2026-12-01

Для PR #161 фактически прошли проверки CodeQL / Python и Dependency Review. После слияния в интеграционную ветку коммита `1764fa5` успешны runs `46659610682`, `46659610900`, `46659622724`, `46659622850` и `46659622881`: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и проверка изменений зависимостей. Это CI-проверки интеграционной ветки; они не означают, что изменения включены в `main` или что расписания уже работают на default branch.

Защита `main` требует PR, эти шесть контекстов (`tests (3.11)`, `tests (3.12)`, `powershell-syntax`, `playerok-sdk-smoke`, `CodeQL / Python`, `Проверить изменения зависимостей`) и актуальную ветку. Одобрение reviewer не требуется (порог 0). На актуальном интеграционном SHA `496ad49` PR #132 все эти проверки прошли; PR остаётся Draft, поэтому его готовность к слиянию не заявляется. Post-merge проверки PR #168 для SHA `496ad49` прошли в runs `46672025767`, `46672048842`, `46672024966`, `46672048868` и `46672048838`.

Повторный локальный прогон только из-за документационной фиксации не требуется. Для соответствующего CI используются workflow `.github/workflows/codeql.yml` и `.github/workflows/dependency-review.yml`.

## Поставщики и каталог

Подтверждённый узкий decoder LittleFox проверяется на точное сохранение строки, привязку к product ID, отклонение quantity > 1 и зашифрованный round trip через vault:

```powershell
py -3.12 -m pytest -q tests/test_supplier_littlefox_decoder.py
```

Профиль decoder/vault/import/purchase/HTTP fake: 71 passed. Полная регрессия Python 3.12 после изменения: 2 016 passed, 2 skipped.

Профиль поставщиков и каталога, включая нормализацию оптовых ступеней LittleFox:

```powershell
py -3.12 -m pytest -q tests/test_supplier_model.py tests/test_supplier_http.py tests/test_supplier_preview.py tests/test_supplier_catalog_command.py tests/test_supplier_catalog_menu.py tests/test_supplier_purchase.py tests/test_supplier_purchase_journal.py tests/test_supplier_http_env.py tests/test_fake_supplier.py tests/test_purchase_preview.py tests/test_purchase_preview_text.py tests/test_supplier_status.py tests/test_supplier_status_command.py
```

Результат 2026-12-01: 264 passed; полный набор Python 3.12: 1 908 passed, 2 skipped. Compileall, pyflakes затронутых Python-файлов и `git diff --check` прошли.

## Локальный запуск

Используйте Python из локального окружения проекта:

```powershell
.venv312\Scripts\python.exe -m pytest -q
.venv312\Scripts\python.exe -m pyflakes $(git ls-files "*.py")
.venv312\Scripts\python.exe -m compileall -q .
git diff --check
```

Строгая сверка Steam offer проверяет независимого получателя, точное число зарезервированных asset ID и уникальность привязки `steam_trade_offer_id` к одной записи заказа:

```powershell
py -3.12 -m pytest -q tests/test_steam_offer_service.py tests/test_steam_offer_status.py
```

Повторный `offer_id` в двух заказах считается неоднозначным и не подтверждает завершение ни одного из них. Идентичные строки `accepted` для одного offer сворачиваются, а конфликт получателя/числа активов между строками блокирует подтверждение.

Для проверки изолированного торгового ядра:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_sqlite_trading_store.py tests/test_local_shop.py
```

Подтверждённый fake-ответ поставщика и импорт складских единиц проверяются отдельным набором; реальные запросы и закупки не выполняются:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_supplier_inventory.py tests/test_sqlite_trading_store.py
```

Предварительная проверка миграции использует только синтетические JSON-файлы в pytest:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_legacy_migration_audit.py
```

Профиль совместимости preflight с Playerok ledger:

```powershell
py -3.12 -m pytest -q tests/test_legacy_migration_audit.py tests/test_playerok_orders.py
```

Интеграционный synthetic backup/restore + повторный preflight входит в `tests/test_legacy_migration_audit.py`; связанные проверки архива и восстановления:

```powershell
py -3.12 -m pytest -q tests/test_legacy_migration_audit.py tests/test_runtime_backup.py
```

Этот набор использует только временные тестовые файлы. Успех не подтверждает production backup или runtime source of truth.

Контракт и durable-журнал закупки LittleFox проверяются только на поддельных ответах и временной SQLite-базе:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_supplier_purchase.py tests/test_supplier_purchase_journal.py tests/test_supplier_littlefox_http.py
```

Тесты проверяют безопасное тело плана, лимиты API, документированные статусы, redaction `delivery_data`, повторный ключ, конфликт параметров, конкурентную регистрацию и восстановление POST/GET после повторного открытия журнала. Fake HTTP-тесты проверяют заголовки/тело, journal-before-POST, timeout/replay, GET rate limit, ошибки с данными заказа, неверный ответ, безопасные ошибки и запрет редиректов. Запускаются только fake функции и временная SQLite; LittleFox не вызывается, реальные закупки не выполняются.

CLI принимает только явно заданные `--orders` и `--inventory`; `--playerok-orders` добавляет проверку Playerok JSON ledger. Для ручного запуска используйте временные копии. Код завершения 0 сообщает только о возможности прочитать источники; `готово_к_импорту` остаётся `false`, потому что импорт и подтверждение товарного соответствия отсутствуют. Если Playerok ledger не передан, отчёт это явно фиксирует. Проверка сверяет его с allowlist-нормализацией без записи; неизвестные поля/статусы и другие изменения требуют отдельной проверки. Команда не пишет ни в источники, ни в SQLite. Зарезервированные активы обычно исключены из кэша доступного остатка; именно их повторное присутствие в доступном кэше считается противоречием.

Для дополнительной read-only сверки с заранее закрытой SQLite-копией можно указать `--sqlite-snapshot <путь>`. Snapshot открывается через SQLite `mode=ro` + `immutable=1`; если рядом есть `-wal`/`-shm`, сверка отказывается читать базу, чтобы не игнорировать незакреплённые транзакции. Проверяются `quick_check`, точные FunPay order IDs и количество зарезервированных asset IDs относительно SQLite reservation quantity. Идентификаторы не выводятся. Общее число SQLite units приводится только как агрегат: соответствие legacy Steam `asset_id` и внутреннего SQLite `unit_id` не задано, и каталог/product mapping также не подтверждён. Поэтому эта сверка не подтверждает складскую идентичность, не запускает импорт и не меняет `готово_к_импорту=false`. Использовать только на собственной checkpointed тестовой копии; runtime DB с WAL не подходит.

Если для каждого asset подготовлен вручную проверенный JSON mapping вида `{"asset_to_unit":{"123456":"opaque-unit-id"}}`, его можно передать вместе с `--sqlite-snapshot` через `--asset-unit-map <путь>`. Эта сверка требует mapping для всех активов из доступного cache, legacy резерва и consumed tombstones; проверяет отсутствие повторных/лишних пар, наличие SQLite units, состояния доступных и списанных единиц и точный состав `reservation_units` по FunPay order ID. Она также выполняет `foreign_key_check`. Сам mapping не считается истинным автоматически: его происхождение и product mapping должны быть подтверждены отдельно; тестовый или рабочий источник не редактируется.

Тесты не обращаются к FunPay, Playerok, Steam, поставщикам или платежным системам. Сценарии используют `tests/fakes/local_shop.py`, временную SQLite-базу и тестовые события. Playerok relay и consumer проверяются fake callback → временный inbox → `SQLiteОчередьЗадач` → ledger/catalog reconciliation, без сетевого SDK и реальных учетных данных; проверки подтверждают запись изолированного CAS snapshot и отсутствие записи operational orders/reservations/deliveries.

## Защищённое содержимое поставок

`tests/test_supplier_delivery_vault.py` использует только fake JSON decoder и фиктивные секреты. Проверяются точное число единиц, атомарность, случайные opaque UUID, отсутствие plaintext в SQLite, идемпотентность и конкурентный импорт, отказ при потере ключа/повреждении ciphertext/неавторизованном или неактивном чтении, одноразовое раскрытие при повторных callers, журнал доступа без материала, восстановление после открытия новой SQLite-сессии и backup, ротация ключа с сохранением ID и целостность партии. Реальные HTTP-поставщики, runtime keyring и выдача не вызываются.

Отдельный сценарий `test_restored_backup_uses_environment_keyring_and_requires_retained_old_key` загружает фиктивный keyring тем же явным env-loader, делает SQLite backup и восстанавливает материал, зашифрованный прошлой версией ключа. Вариант без старого ключа обязан отказать; рабочие данные и системное окружение не меняются.

```powershell
py -3.12 -m pytest -q tests/test_supplier_delivery_vault.py tests/test_supplier_inventory.py tests/test_sqlite_trading_store.py
```

Playerok dashboard проверяется с синтетическим корректным ledger и failed initial sync: экран должен отобразить заказы без исключения и сообщить, что listener остановлен. Реальные события и SDK не запускаются.

## Сценарии fake-магазина

Синтетический поставщик и локальный тестовый поток в `tests/fakes/supplier.py` имитируют нормализованный каталог, принятие заказа, GET по ID, точную идемпотентность, отказ API до принятия и потерю ответа после принятия. Поток регистрирует план в отдельном временном SQLite-журнале и восстанавливает его через POST с теми же параметрами либо GET по сохранённому ID. `ЛокальнаяИнтеграцияПоставщика` требует внешний vault и decoder конкретной схемы; после `delivered` она шифрует поставку и добавляет opaque единицы в изолированный общий склад. Сквозные тесты переживают restart и неопределённый исход после commit, не дублируют партию и передают fake-содержимое адаптеру только через активный intent и авторизованный аудитируемый доступ. Отдельная synthetic JSON-array фикстура проходит `processing → delivered` с GET-восстановлением и проверяет quantity=2; она не описывает LittleFox или live API. Профиль:

```powershell
py -3.12 -m pytest -q tests/test_fake_supplier_shop.py tests/test_supplier_littlefox_decoder.py tests/test_supplier_delivery_vault.py tests/test_sqlite_trading_store.py
```

На 2026-12-02: 93 passed. Используются только временная SQLite и фиктивные данные; сеть, runtime, финансовые операции и реальные закупки/выдачи не запускаются.

После изменения полный набор Python 3.12: 2 030 passed, 2 skipped; целевые `compileall`, `pyflakes` и `git diff --check` прошли. GitHub Actions предыдущего коммита прошли; актуальный коммит ожидает запуска проверок.

- Повтор оплаченного события не создаёт повторную выдачу.
- Два конкурентных fake-заказа FunPay и Playerok на последнюю единицу общего SKU дают не более одного резерва/вызова fake-выдачи; второе событие откладывается, а SQLite integrity check остаётся успешным.

Read-only FunPay ping покрыт тестами без обращения к сети: успешный ответ обновляет только состояние в памяти; timeout, HTTP-ошибка или повреждённый ответ сбрасывают отметку свежести предыдущего успешного соединения. Запись настроек и запросы поднятия лотов для `raise_lots=False` запрещены.

- Повтор оплаченного события не создаёт повторную выдачу.
- Событие `payment_pending` подтверждает только ожидание оплаты: operational-заказ, резерв и выдача не создаются; отдельное согласованное `paid` событие продолжает обработку.
- Противоречивое `payment_pending` для уже оплаченного состояния отправляется в ручную проверку. Позднее ожидание оплаты после сохранения operational-заказа тоже требует ручной проверки.
- События `cancelled` и `refunded` освобождают резерв только при совпадении типа события с состоянием снимка заказа; противоречивый снимок требует ручной проверки, не возвращая товар на свободный склад.
- `paid` не запускает выдачу для противоречивого снимка, даже если резерв уже существует; заранее поставленные в очередь `payment_pending` и `paid` используют собственные снимки по ID события.
- Потеря срока lease не подтверждается как успешная обработка: fake-магазин возвращает отдельный результат для утерянной аренды.
- Отмена до резерва не меняет склад; подтверждённая отмена до intent освобождает резерв.
- Позднее событие оплаты после отмены блокируется.
- Отмена после intent выдачи не освобождает товар.
- Недостаток товара не оставляет частичную запись заказа; событие можно безопасно повторить после пополнения тестовой базы.
- Таймаут опроса площадки не изменяет заказ или склад.
- Неизвестный результат и перезапуск не приводят к повторному вызову адаптера.
- Потеря ответа после fake удалённого принятия отправки переводит interrupted intent в `unknown`; повтор события после restart не повторяет fake send, а резерв остаётся заблокирован.
- Потеря ACK после сохранённого успешного результата выдачи: после lease recovery и replay сохранённый intent не вызывает fake-адаптер второй раз.
- Миграции SQLite v1→v2→v3→v4→v5→v6→v7→v8 сохраняют заказы, резервы, обычный импорт поставок и остатки; v5→v6 делает прежние pending receipts доступными немедленно; v7→v8 создаёт таблицу ciphertext без изменения прежних единиц.
- Durable inbox дедуплицирует точный повтор, отклоняет повтор с изменившимися нормализованными данными и атомарно выдаёт FIFO batch одному consumer.
- Processing-события возвращаются в очередь после restart только по истёкшему lease. Тестовый clock подтверждает, что действующая аренда переживает recovery, продление меняет deadline, а просроченный token не может ACK/defer/manual-review после reclaim. Недостаток локального товара откладывает событие, а неподдерживаемые/противоречивые события попадают в ручную проверку.
- `SQLiteОчередьЗадач` сохраняет задачу и расписание повтора после повторного открытия SQLite, дедуплицирует точную повторную постановку, поддерживает claim/ack/defer/manual-review/recovery, экспоненциальный backoff с верхним пределом и отказывает до срока следующей попытки; устаревший fencing token отклоняется. Очередь не исполняет задачу и не хранит произвольный payload.
- Если сбой произошёл после записи заказа/резерва, но до intent выдачи, повторная обработка восстановленного event использует сохранённый заказ и создаёт только один intent.
- Если выдача и её результат сохранены, но процесс падает до ACK inbox receipt, восстановленное событие с тем же idempotency key завершает receipt как точный повтор без второго вызова адаптера; несовпадающий снимок или ключ не подтверждается как дубликат.
- Fake-поставщик в `tests/fakes/local_shop.py` реализует только read-only каталог. Его наличие не импортируется в общий склад; событие оплаты (`paid`) при отсутствии локального резерва остаётся отложенным и не вызывает выдачу. Ошибка/таймаут каталога возвращается как явное состояние ошибки, не как пустой список и не меняет склад.

Тестовый магазин использует `SQLiteОчередьЗадач` поверх того же SQLite торгового ядра. Fake-площадка доставляет заранее заданные события через очередь; fake-выдача возвращает настроенный результат и не выполняет IO. Inbox хранит только source, event ID/type, idempotency key и order ID; он не сохраняет исходный API payload.

Тестовый магазин вызывает тот же SQLite-модуль торгового ядра, что и будущая оркестрация. Fake-площадка доставляет заранее заданные события в durable inbox; fake-выдача возвращает настроенный результат и не выполняет IO; fake-поставщик предоставляет только нормализованный каталог без метода закупки или импорта в склад. `payment_pending` и `paid` — синтетические события площадки: отдельный платёжный шлюз и закупочный API не подключены. Inbox хранит только source, event ID/type, idempotency key и order ID; он не сохраняет исходный API payload.

## Безопасная проверка восстановления

Восстановление проверяется только на disposable базе. Прерванный `sending` переводится в `unknown`, резерв становится `manual_review`; автоматический повтор запрещён, так как внешний результат мог состояться до сбоя. Перед любой ручной сверкой нужно независимо получить достоверный статус внешней площадки/адаптера.

`tests/test_runtime_backup.py` также проверяет, что `verify` и `restore` отклоняют SQLite с повреждёнными страницами или нарушенными внешними ключами; конечный каталог восстановления при этом не публикуется, а временный staging удаляется. Валидная торговая база проходит зашифрованный round trip и повторную прикладную проверку целостности.

```powershell
py -3.12 -m pytest -q tests/test_runtime_backup.py
```

Результат 2026-12-01: 15 passed. Полная регрессия после изменения: 2 008 passed, 2 skipped.

Тесты нескольких consumers подтверждают атомарный claim и fencing lease в SQLite; отдельный тест запускает два процесса через Windows `spawn` и проверяет, что они получают разные события и fencing token. Проверка охватывает несколько процессов на локальном файле и управляемые часы; межузловая синхронизация времени, сетевые файловые системы и VPS deployment отдельно не проверялись. Для recovery delivery intent по-прежнему требуется singleton-процесс после подтверждённой остановки старого worker.

## Ограничения

SQLite торгового ядра изолирован и не подключён к существующим runtime обработчикам или production JSON-ledger. Успешные fake-тесты не подтверждают готовность реальной торговли, внешних API, Steam выдачи, резервного расписания или миграции production данных. Автовыдача остаётся выключенной.

## Слияние веб-панели и поставщиков — 2026-12-01

- Профиль SQLite/supplier: 114 passed.
- Полный набор `py -3.12 -m pytest -q`: 2 006 passed, 2 skipped.
- `git diff --check`: прошёл; GitHub Actions PR #146 прошли; post-merge CI ветки поставщиков прошёл (run 46646768839).

## Привязка доверенного decoder — 2026-12-01

- `py -3.12 -m pytest -q tests/test_supplier_delivery_vault.py`: 21 passed.
- Fake-тесты неверных supplier ID, product ID и schema ID подтверждают, что decoder не вызывается, а склад остаётся пустым.
- Полная регрессия после изменения: 2 006 passed, 2 skipped; `git diff --check` прошёл.
- После объединения PR #159 runs `46654861547` (push) и `46654870626` (pull request) завершились успешно: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.

## Восстановление vault после ротации ключа — 2026-12-02

- `tests/test_supplier_delivery_vault.py::test_ciphertext_restores_from_sqlite_backup_when_external_key_is_retained` проверяет ротацию с `test-v1` на `test-v2`, резервирование складских ID, SQLite backup, повторное открытие и расшифрование через внешнее keyring с обеими версиями ключа.
- `tests/test_catalog_audit.py` проверяет повтор атомарной замены после временного `PermissionError` и fail-closed поведение при постоянной ошибке.
- Фокусные тесты аудита и vault: 35 passed; полная регрессия Python 3.12: 2 031 passed, 2 skipped.
- Эти сценарии используют временные файлы и фиктивные ключи; production база, ключи и данные не открываются.
