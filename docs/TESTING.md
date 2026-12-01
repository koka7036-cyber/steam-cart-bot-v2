# Тестирование Steam Cart Bot

## Общий read-only статус Telegram и Web

Профиль снимка состояния, локального Web API и Telegram-команды `/status`:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_system_status.py tests/test_web_dashboard_status.py tests/test_panel_status_commands.py
```

Проверяются сериализация агрегатов, безопасная подпись счётчика FunPay ledger, fail-closed результат для устаревшего склада и русский интерфейс. Текущий результат целевого профиля: 82 passed; полный набор Python 3.12: 1 930 passed, 2 skipped. Проверки используют синтетические данные; production runtime и торговые действия не запускались.

## Локальный запуск

Используйте Python из локального окружения проекта:

```powershell
.venv312\Scripts\python.exe -m pytest -q
.venv312\Scripts\python.exe -m pyflakes $(git ls-files "*.py")
.venv312\Scripts\python.exe -m compileall -q .
git diff --check
```

Для проверки изолированного торгового ядра:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_sqlite_trading_store.py tests/test_local_shop.py
```

Предварительная проверка миграции использует только синтетические JSON-файлы в pytest:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_legacy_migration_audit.py
```

Контракт и durable-журнал закупки LittleFox проверяются только на поддельных ответах и временной SQLite-базе:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_supplier_purchase.py tests/test_supplier_purchase_journal.py
```

Сквозной профиль synthetic-поставщика, журнала и fake-магазина:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_supplier_purchase.py tests/test_supplier_purchase_journal.py tests/test_fake_supplier.py tests/test_fake_supplier_shop.py tests/test_supplier_http.py tests/test_supplier_model.py tests/test_supplier_status.py tests/test_supplier_preview.py
```

Тесты проверяют безопасное тело плана, лимиты API, документированные статусы, redaction `delivery_data`, повторный ключ, конфликт параметров, конкурентную регистрацию, миграцию журнала v1→v2, персистентный cooldown после reopen, конкурентное занятие одного слота, POST/GET маршрутизацию и cooldown терминального GET. Вызов gate только резервирует локальный слот и возвращает описание запроса; HTTP-клиент покупки не создаётся, LittleFox не вызывается, данные выдачи не сохраняются и закупки не запускаются.

CLI принимает лишь явно заданные `--orders` и `--inventory`. Для ручного запуска используйте временные копии: `python -m scripts.audit_legacy_migration --orders <копия ledger> --inventory <копия inventory cache>`. Код завершения 0 сообщает только о возможности прочитать источники; `готово_к_импорту` остаётся `false`, потому что импорт и подтверждение товарного соответствия отсутствуют. Команда не пишет ни в источники, ни в SQLite. Зарезервированные активы обычно исключены из кэша доступного остатка; именно их повторное присутствие в доступном кэше считается противоречием.

Тесты не обращаются к FunPay, Playerok, Steam, поставщикам или платежным системам. Сценарии используют `tests/fakes/local_shop.py`, временную SQLite-базу и тестовые события. Playerok relay и consumer проверяются fake callback → временный inbox → `SQLiteОчередьЗадач` → ledger/catalog reconciliation, без сетевого SDK и реальных учетных данных; проверки подтверждают запись изолированного CAS snapshot и отсутствие записи operational orders/reservations/deliveries.

Профиль Playerok ledger, мониторинга, inbox, event adapter и mapping команд:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_playerok_orders.py tests/test_playerok_monitor.py tests/test_playerok_inbox_consumer.py tests/test_playerok_event_adapter.py tests/test_catalog_command.py
```

Он включает регрессию Telegram-форматтера: валидный ledger должен отображать счётчик и список сделок без ошибки чтения. Тест использует AST-выделенную функцию из `bot.py` и synthetic данные, поэтому runtime и реальные сделки не запускаются.

## Сценарии fake-магазина

Синтетический поставщик и локальный тестовый поток в tests/fakes/supplier.py имитируют нормализованный каталог, принятие заказа, GET по ID, точную идемпотентность, отказ API до принятия и потерю ответа после принятия. Поток сначала регистрирует план в отдельном временном SQLite-журнале, затем фиксирует состояние до обращения к fake-поставщику; после reopen возобновляет запрос по журналу через POST с тем же ключом/телом либо GET по сохранённому ID. Проверяется processing→delivered через GET без дублирования заказа. Остатки и выдача синтетические; сетевых вызовов, финансовых операций и подключения к runtime нет. Дополнительный контракт проверяет восстановление `refunded` как терминального состояния после reopen и блокирует повторное чтение/создание заказа. Контрактный профиль `test_supplier_purchase.py`, `test_supplier_purchase_journal.py`, `test_fake_supplier.py` и `test_fake_supplier_shop.py`: 45 passed.

`tests/test_fake_supplier_shop.py` соединяет этот поток с `tests/fakes/local_shop.py`: оплаченный заказ откладывается при пустом общем складе, `processing` не пополняет его, затем GET recovery подтверждает `delivered` и атомарно применяет synthetic units через durable receipt. Тест симулирует сбой после commit receipt, переоткрывает обе базы, повторно сверяет terminal заказ только через GET и доказывает отсутствие двойного зачисления; отложенное событие завершается одной fake-выдачей. `delivery_data` отсутствует в файлах обеих баз. Этот сценарий не является live интеграцией поставщика.

Проверка 2026-12-01: профиль поставщика, SQLite и fake-магазина — 123 passed; полный набор на Python 3.12 — 1 918 passed, 2 skipped, покрытие 90%. GitHub Actions run `46597701200` для SHA `d11c7d1366d03142be4945708703196c7ca7dcc2` завершился успешно: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke; проверка зависимостей прошла.

- Повтор оплаченного события не создаёт повторную выдачу.
- Два конкурентных fake-заказа FunPay и Playerok на последнюю единицу общего SKU дают не более одного резерва/вызова fake-выдачи; второе событие откладывается, а SQLite integrity check остаётся успешным.
- Отмена до резерва не меняет склад; подтверждённая отмена до intent освобождает резерв.
- Позднее событие оплаты после отмены блокируется.
- Отмена после intent выдачи не освобождает товар.
- Недостаток товара не оставляет частичную запись заказа; событие можно безопасно повторить после пополнения тестовой базы.
- Таймаут опроса площадки не изменяет заказ или склад.
- Неизвестный результат и перезапуск не приводят к повторному вызову адаптера.
- Потеря ACK после сохранённого успешного результата выдачи: после lease recovery и replay сохранённый intent не вызывает fake-адаптер второй раз.
- Миграции SQLite v1→v2→v3→v4→v5→v6→v7 сохраняют резервы и остатки; v5→v6 делает прежние pending receipts доступными немедленно, а v6→v7 добавляет таблицу квитанций поступлений.
- Durable зачисление поставщика проверяет exact replay после reopen, несовпадение товара/набора unit IDs, атомарный rollback на повторном unit ID и конкурентные вызовы одного receipt key.
- Durable inbox дедуплицирует точный повтор, отклоняет повтор с изменившимися нормализованными данными и атомарно выдаёт FIFO batch одному consumer.
- Processing-события возвращаются в очередь после restart только по истёкшему lease. Тестовый clock подтверждает, что действующая аренда переживает recovery, продление меняет deadline, а просроченный token не может ACK/defer/manual-review после reclaim. Недостаток локального товара откладывает событие, а неподдерживаемые/противоречивые события попадают в ручную проверку.
- `SQLiteОчередьЗадач` сохраняет задачу и расписание повтора после повторного открытия SQLite, дедуплицирует точную повторную постановку, поддерживает claim/ack/defer/manual-review/recovery, экспоненциальный backoff с верхним пределом и отказывает до срока следующей попытки; устаревший fencing token отклоняется. Очередь не исполняет задачу и не хранит произвольный payload.
- Если сбой произошёл после записи заказа/резерва, но до intent выдачи, повторная обработка восстановленного event использует сохранённый заказ и создаёт только один intent.

Тестовый магазин использует `SQLiteОчередьЗадач` поверх того же SQLite торгового ядра. Fake-площадка доставляет заранее заданные события через очередь; fake-выдача возвращает настроенный результат и не выполняет IO. Inbox хранит только source, event ID/type, idempotency key и order ID; он не сохраняет исходный API payload.

## Безопасная проверка восстановления

Восстановление проверяется только на disposable базе. Прерванный `sending` переводится в `unknown`, резерв становится `manual_review`; автоматический повтор запрещён, так как внешний результат мог состояться до сбоя. Перед любой ручной сверкой нужно независимо получить достоверный статус внешней площадки/адаптера.

Тесты нескольких consumers подтверждают атомарный claim и fencing lease в SQLite; отдельный тест запускает два процесса через Windows `spawn` и проверяет, что они получают разные события и fencing token. Проверка охватывает несколько процессов на локальном файле и управляемые часы; межузловая синхронизация времени, сетевые файловые системы и VPS deployment отдельно не проверялись. Для recovery delivery intent по-прежнему требуется singleton-процесс после подтверждённой остановки старого worker.

## Ограничения

SQLite торгового ядра изолирован и не подключён к существующим runtime обработчикам или production JSON-ledger. Успешные fake-тесты не подтверждают готовность реальной торговли, внешних API, Steam выдачи, резервного расписания или миграции production данных. Автовыдача остаётся выключенной.
