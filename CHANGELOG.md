# Changelog

## 2026-12-02 — Импортировать fake-поставки через vault

- Тестовый магазин теперь добавляет данные поставщика в изолированный склад через decoder и шифрованный vault; retry после commit не создаёт вторую партию.
- Добавлен изолированный synthetic JSON-array контракт только для multi-unit fake-сценария; существующая форма обычного fake-поставщика и LittleFox decoder не изменены. Новый сценарий проходит `processing → delivered`, GET восстановления, две единицы через шифрованный vault и однократное авторизованное чтение с аудитом без содержимого.
- Проверен и исправлен отказ fake-заказа с неверным количеством без частичного перехода в `delivered`.
- Профиль fake-поставки и закупок: 40 passed; профиль vault/LittleFox/SQLite: 93 passed; полный набор Python 3.12: 2 030 passed, 2 skipped. `compileall`, целевой `pyflakes` и `git diff --check` прошли; Actions для предыдущего коммита прошли, новый коммит ожидает CI.
- Runtime, рабочие данные и реальные закупки/выдачи не затрагивались. Откат — вернуть изменения тестового стенда и удалить эту запись.

## 2026-12-01 — Узкий decoder поставки LittleFox

- Добавлен decoder для документированного строкового `delivery_data`: при quantity=1 он сохраняет весь текст без split/JSON-преобразований и шифрует его через существующий vault как одну складскую единицу.
- Decoder привязан к явному LittleFox product ID и versioned schema ID. Quantity > 1, пустая или нестроковая выдача закрываются до изменения склада.
- Официальный контракт не описывает разделение multi-unit выдачи. Runtime, HTTP закупки, keyring startup, реальные покупки и выдачи не подключались.
- Профиль: 71 passed; полный набор Python 3.12: 2 016 passed, 2 skipped. `compileall`, `pyflakes` затронутых Python-файлов и `git diff --check` прошли. Python 3.11 локально не установлен; совместимость проверит GitHub Actions.

## 2026-12-01 — Проверка SQLite при восстановлении офлайн-копии

- `verify` и `restore` выполняют `integrity_check` и `foreign_key_check` для SQLite-баз из архива, до публикации восстановленного каталога; проверка работает по неизменяемому снимку в памяти и не применяет миграции.
- Добавлены регрессии на повреждённые страницы и нарушенные внешние ключи; восстановление отклоняется, staging удаляется, целевой каталог не появляется. `tests/test_runtime_backup.py`: 15 passed; полный набор Python 3.12: 2 008 passed, 2 skipped.
- `compileall`, `pyflakes` для затронутых Python-файлов и `git diff --check` прошли. Python 3.11 локально не установлен; совместимость проверит GitHub Actions.
- Проверка выполнялась только на синтетических временных базах; production-данные не открывались.

## 2026-12-01 — Fake recovery возврата поставщика

- Проверено восстановление `processing→refunded` через GET по сохранённому provider ID после reopen журнала.
- `refunded` сохраняется как terminal state без delivery data; последующее восстановление не делает повторный GET/POST.
- Профиль supplier purchase/journal/fake shop: 45 passed; внешние API и закупки не запускались.

## 2026-12-01 — Сквозной fake-сценарий пополнения склада поставщиком

- Добавлена только тестовая связка `tests/fakes/supplier_shop.py`: она сверяет статус fake-закупки по сохранённому журналу, после `delivered` зачисляет в изолированный SQLite-склад детерминированные synthetic ID и позволяет завершить отложенный заказ.
- Новый тест проверяет `processing → GET recovery → delivered → одна fake-выдача`, а также сбой сразу после durable receipt commit и безопасный GET/no-op после restart. Synthetic `delivery_data` отсутствует в обеих SQLite-базах.
- Профильный набор — 123 passed; полный regression — 1 918 passed, 2 skipped, покрытие 90%; compileall, pyflakes новых файлов и diff-check прошли. Проверка целостности также обнаруживает отсутствие таблицы поступлений. GitHub Actions run `46597701200` для SHA `d11c7d1366d03142be4945708703196c7ca7dcc2` прошёл все проверки.
- Отдельно проверено зашифрованное резервирование/восстановление SQLite v7: квитанция поставщика, существующий резерв и склад восстанавливаются вместе; повтор того же receipt после восстановления остаётся no-op. `tests/test_runtime_backup.py` — 13 passed.
- Runbook восстановления обновлён для перехода v6→v7: обязательная остановка SQLite writers и backup до миграции; синтетический restore подтверждён, согласованность копирования работающего runtime явно отмечена непроверенной.
- Helper остаётся в `tests/fakes`; runtime, updater, внешние API, production склад и реальные закупки не затрагивались.

## 2026-12-01 — Долговечные квитанции поступлений SQLite

- Схема торгового ядра обновлена до v7. `зачислить_поступление()` транзакционно сохраняет ключ/SKU/количество/digest unit IDs, добавляет склад и записывает аудит.
- Точный повтор после reopen становится no-op; payload conflict и уже существующая единица блокируют операцию целиком. В квитанции нет повторного списка IDs или `delivery_data`.
- SQLite store, очередь и fake-магазин: 123 passed; полный regression 1 918 passed, 2 skipped; покрытие 90%. Compileall, pyflakes затронутых файлов и diff-check прошли. Production/runtime хранилища не мигрировались.

## 2026-11-30 — Playerok inbox reconciliation consumer

- Monitor callback запускает безопасный consumer одного старейшего pending receipt после durable enqueue.
- Consumer проверяет identity callback, ищет точную сделку в Playerok ledger, применяет точную catalog mapping и завершает receipt только при достоверной read-only projection.
- Unknown status, mapping conflict, отсутствующая запись и статусы ручной проверки переводятся в manual review. Ошибки чтения возвращают receipt в pending. Заказы и склад не изменяются, резервы и выдача не запускаются.
- Новый consumer включён в updater manifest; тестируется на временной SQLite базе, fake ledger и каталоге.
- Consumer фильтрует claim только по source `Playerok`; receipts других площадок остаются pending для собственного адаптера.
- Полный набор: 1 777 passed, 2 skipped, coverage 90%; фокусный набор — 134 passed. GitHub Actions run `46468728797` на `1450737`: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke — все jobs passed.

## 2026-11-30 — Playerok inbox relay

- Monitor Playerok после записи legacy ledger передаёт минимальное событие сделки в локальный SQLite inbox: хешированный event ID, тип/статус и deal ID; сообщения, чат, названия лотов, raw payload и trade URL не копируются.
- На том промежуточном relay этапе consumer ещё отсутствовал. Повтор callback идемпотентен; если SQLite недоступна, legacy запись остаётся сохранённой, callback не подтверждается, администратор получает уведомление. Резервирование и выдача relay не выполняет.
- Новый `trading_core.sqlite3` и его WAL/SHM файлы исключены из Git. Updater включает relay и SQLite зависимости; ручное зашифрованное runtime backup охватывает файлы каталога данных, но оперативное восстановление live базы отдельно не проверялось.
- Проверки: полный набор — 1 771 passed, 2 skipped, coverage 90%; фокусный Playerok relay, updater и runtime policy — 92 passed. GitHub Actions run `46465434703` на `ed81892`: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke — все jobs passed.

## 2026-11-30 — durable inbox marketplace events

- Схема SQLite обновлена до v3, добавлена транзакционная миграция из v2.
- Inbox сохраняет нормализованные поля события, отклоняет конфликт source/event ID, возвращает `false` для точного повтора и не пишет raw payload.
- Добавлены FIFO batch claims с блокировкой конкурирующих consumers, попытки, terminal `processed`/`manual_review`, отложенный retry и restart recovery.
- Fake-магазин переведён на durable inbox: обработанные дубли игнорируются, события `processing` восстанавливаются после перезапуска, нехватка товара оставляет событие ожидающим.
- Фокусные SQLite/fake tests: 54 passed; полный набор — 1 751 passed, 2 skipped, общее покрытие 90%. GitHub Actions run #1050 на commit `de7329e` прошёл все четыре jobs.

## 2026-11-30 — устойчивый intent выдачи и тестовый магазин

- SQLite-схема обновлена до v2 с миграцией поверх v1 без потери складских остатков и резервов.
- Добавлен durable intent выдачи на заказ: только первый вызов может обратиться к адаптеру; повтор и восстановление после перезапуска не запускают выдачу заново.
- Подтверждение выдачи атомарно закрывает заказ и резерв; неизвестный/ошибочный результат сохраняет товар заблокированным до ручной сверки. Отмена после intent не освобождает товар.
- Добавлен локальный fake-магазин, покрывающий повторы, отмену, отсутствие товара, timeout площадки, неизвестный результат и restart recovery без сетевых запросов.
- Релевантные тесты: 43 passed; полный набор — 1 740 passed, 2 skipped, покрытие 90%. GitHub Actions run #1048 на commit `fd7bdda` прошёл все четыре jobs.

## 2026-11-30 — транзакционное торговое хранилище

- Добавлено изолированное SQLite-хранилище общего ядра с версионируемой схемой, уникальным складом, атомарным резервированием, идемпотентностью, аудитом и проверкой целостности.
- Резервирование разрешено только для оплаченного заказа; повтор возвращает исходный резерв, освобождение требует подтверждённой отмены или возврата.
- Добавлены тесты конфликтов, гонки резервирования, отказа при нехватке товара, отката миграции и восстановления после повторного открытия базы.
- Существующая зашифрованная runtime backup/restore процедура проверена с disposable SQLite базой; production данные не использовались.
- SQLite пока не подключено к runtime и не мигрирует существующие FunPay/Playerok ledger. В базу передаются только непрозрачные несекретные идентификаторы.

## 2026-11-29 — recipient mismatch fail-closed

- Добавлена нормализация Steam ID и классификация `same_profile`, `wrong_recipient`, `unknown_recipient`.
- Принятый offer с несовпадающим получателем переводится в `delivery_uncertain` с причиной `wrong_recipient`; резерв сохраняется, повторная отправка запрещена.
- В карточке заказа отображается причина ручной проверки.
- Заказ `AL2A2JLW` оставлен в ручной проверке; runtime не перезапускался до разрешения резерва.

## 2026-11-28 — runtime readiness baseline

- Heartbeat worker вынесен в `runtime/health_service.py`; добавлены регрессионные тесты, поведение polling не изменено.
- Runtime обновлён штатным updater до `db15831`.
- После перезапуска подтверждены heartbeat, новый PID и watchdog.
- Добавлены readiness-документы и acceptance runbook.
- CI переведён на reproducible core/test lock-файл.
- В CI добавлены updater credential contract и runtime-file tracking checks.
- Реальные покупки, оплаты, Steam Trade Offers и автоматическая выдача не выполнялись.

Исторические изменения и промежуточные commit SHA остаются в Git history и не дублируются здесь.
