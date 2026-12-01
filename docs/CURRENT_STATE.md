# ТЕКУЩЕЕ СОСТОЯНИЕ — Steam Cart Bot v2

> Актуальный live-срез: 2026-12-01. Этот блок имеет приоритет над историческими
> записями ниже; старые записи сохранены как changelog/evidence history.

## GitHub Security CI — 2026-12-01

- PR #161 добавил CodeQL для Python, Dependency Review и расписание обновлений pip/GitHub Actions через Dependabot; изменения объединены в интеграционную ветку коммитом `1764fa5`.
- Post-merge GitHub Actions для `1764fa5` завершились успешно: runs `46659610682`, `46659610900`, `46659622724`, `46659622850` и `46659622881`; проверки Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review прошли.
- Secret Scanning, push protection и Dependabot security updates включены в настройках репозитория; на момент проверки открытых secret- и Dependabot-alerts не обнаружено. CodeQL и Dependency Review выполняются для PR; расписания CodeQL и Dependabot version updates зависят от нахождения workflow/configuration в default branch.
- Изменения находятся в `codex/publish-local-changes-2026-11-30`. PR #132 остаётся Draft к `main`; `main` не изменялась. Branch protection для `main` не настроена, обязательные CI checks не включены.

## Dashboard + Supplier SDK integration — 2026-12-01

- Read-only web dashboard объединён с Supplier SDK; общий SQLite store имеет схему v9 с обоими видами идемпотентных поступлений, импортом поставок и шифрованным материалом.
- Проверены переходы от двух вариантов схемы v7. Журнал LittleFox совмещает durable cooldown с арендой запроса и fencing; клиент не подключён к runtime, закупка выключена.
- Полная локальная регрессия до decoder LittleFox: 2 006 passed, 2 skipped. PR #146, #156 и #159 объединены в `codex/publish-local-changes-2026-11-30`; PR #159 завершился merge commit `90bd3cd`. Post-merge runs 46654861547 и 46654870626 прошли на Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Защищённый decoder сверяет поставщика, внешний товар и ID схемы до разбора. `ДекодерПоставкиLittleFox` сохраняет подтверждённую строку `delivery_data` целиком как одну складскую единицу только при quantity=1. Для quantity > 1 форматное разделение не документировано и импорт отклоняется. Профиль decoder/vault/import/purchase/HTTP fake: 71 passed; полный набор Python 3.12: 2 016 passed, 2 skipped; `compileall`, `pyflakes` и `git diff --check` прошли. Decoder и vault не подключены к runtime.
- Проверка и восстановление офлайн-копии теперь валидируют SQLite `integrity_check` и `foreign_key_check` до публикации; повреждённый архив не создаёт конечный каталог. Профиль — 15 passed, полный набор Python 3.12 — 2 008 passed, 2 skipped; `compileall`, `pyflakes` и `git diff --check` прошли. Python 3.11 локально недоступен; production-копии не использовались.

Поставщики: общий read-only каталог сохраняет оптовые ступени LittleFox и может показать применимую цену по объёму. G-Engine OpenAPI требует proprietary/согласованные условия и IP allowlist; интеграция не выполняется до подтверждения доступа.

### Оптовые ступени LittleFox — 2026-12-01

- `supplier_model.py` хранит типизированные ступени с порогом количества, ценой в валюте ответа и точными копейками. Ступени сортируются; повторные пороги, невалидные суммы и валютные конфликты отклоняются. `цена_для_количества()` выбирает наибольший порог, не превышающий заказанное количество.
- `LittleFoxCatalogAdapter` нормализует `wholesale_tiers` из официального каталога. Для RUB цена должна точно совпадать с `unit_price_kopeks`; некорректная запись блокирует весь результат без частичного каталога. Telegram-предпросмотр показывает максимум три ступени на товар.
- DRY RUN сравнение принимает тот же формат `wholesale_tiers` в отдельном `supplier_candidates.json`, пересчитывает себестоимость/прибыль на заданный объём и показывает применённый порог. Автоматической синхронизации каталога с файлом кандидатов нет.
- Профиль поставщиков и каталога: 264 passed; полный regression Python 3.12: 1 908 passed, 2 skipped за 81,54 с. Compileall, pyflakes затронутых Python-файлов и `git diff --check` прошли. Запросы к API поставщикам, закупки, импорт и production изменения не выполнялись.
- Откат — удалить класс `СтупеньОптовойЦены`, поле/метод `ТоварПоставщика`, mapping `wholesale_tiers` и отображение tier-цен; рабочие данные не затрагиваются.

### Изолированное защищённое хранилище поставок — 2026-12-01

- Добавлен `services.supplier_delivery_vault.py`: явный decoder формата конкретного товара, AES-GCM с AAD, случайные opaque UUID, HMAC idempotency, 32-байтовый ключ только извне и версия ключа в БД.
- SQLite schema v8 атомарно связывает товарные ID, ciphertext, nonce и журнал импорта; миграция v7→v8 сохраняет старые товары, поставки и резервы. Уникальность `(key_id, nonce)` защищает от повторного GCM nonce; проверка целостности обнаруживает недостающие записи.
- Расшифрование требует callback авторизации и активного durable delivery intent `sending`; SQLite атомарно разрешает раскрыть материал только одному caller для одного intent. Повторное чтение/повтор после сбоя запрещены и требуют ручной сверки. Попытки доступа логируются без содержимого. Ротация шифрует партию новой версией ключа, сохраняя unit IDs.
- Целевой набор vault/импорта/SQLite: 77 passed. Полная регрессия Python 3.12: 1 928 passed, 2 skipped за 80,51 с; `pyflakes`, `py_compile` и `git diff --check` прошли. GitHub Actions run [`46629199573`](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46629199573) на `d14b13b` прошёл все четыре job: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke. Реальные поставщики, runtime keyring и выдачи не вызываются.
- Загрузчик внешнего keyring `настройка_keyring_из_окружения()` принимает только ограниченную JSON-конфигурацию, обнаруживает повторные поля, строго декодирует 32-байтовый Base64, скрывает mapping из `repr` и не читает env до явного вызова. Профильный набор vault/импорт/SQLite: 83 passed за 1,91 с; полная регрессия Python 3.12: 1 934 passed, 2 skipped за 68,29 с. `pyflakes`, `py_compile` и `git diff --check` прошли. GitHub Actions run [`46633962409`](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46633962409) для `2678be1` завершился успешно: все четыре job прошли. Runtime не подключён.
- G-Engine v2.1 docs проверена: перечислены ключевой каталог и операции заказов, но источник указывает proprietary/internal-only доступ и запрет использования вне согласованных условий. Доступ/allowlist этого проекта не подтверждён; endpoint не вызывался, адаптер не создан. Трекинг: [Issue #153](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/153).
- Это внутренний SDK-контракт, не sandbox: не подключать к недоверенным in-process плагинам. `настройка_keyring_из_окружения()` строго загружает внешний keyring по явному вызову, не создавая/не сохраняя ключи. Узкий LittleFox decoder для quantity=1 реализован; защищённая доставка env-секрета, runtime keyring, backup/restore процедуры внешних ключей и контракт для quantity > 1 ещё не реализованы. Работа продолжается в Issue #150.

### Изолированный HTTP-клиент закупки LittleFox — 2026-12-01

- Добавлен `supplier_littlefox_http.py`: один явный вызов делает ровно один документированный POST либо GET по закреплённому `https://littlefox-api.ru/api/v1`; токен передаётся только конструктору, редиректы запрещены, ответ ограничен 2 МиБ и общим сроком чтения 90 секунд.
- POST требует заранее зарегистрированный план в явном SQLite-журнале. Неопределённый ответ переводит операцию в `recovering`, сохраняет допустимый ID заказа и не повторяет запрос автоматически. Продолжение берёт тело/ключ только из журнала; известный ID опрашивается GET не чаще раза в 5 секунд.
- Журнал закупки обновлён до schema v2: добавлены durable интервал последнего запроса и эксклюзивная аренда с fencing token. Одновременные callers блокируются; устаревший процесс не может освободить новую аренду. Миграция v1→v2 сохраняет текущие заказы.
- Перед первым POST клиент перечитывает состояние журнала под эксклюзивной арендой. Снимок `prepared`, полученный конкурентом до завершения неопределённого первого запроса, не может запустить POST в обход recovery/rate gate.
- Успешная выдача возвращается только как проверенный `ОтветЗакупки`; `delivery_data` не логируется и не попадает в журнал. Поставщик не вызывает импорт в общий склад.
- Проверка fake HTTP и журнал/контракт/updater: 74 passed. Полная регрессия Python 3.12 на актуальном коде: 1 914 passed, 2 skipped за 82,34 с. `pyflakes`, `py_compile` и `git diff --check` прошли. GitHub Actions run [`46622081319`](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46622081319) на `0b57cb3` успешно завершил все четыре job: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Модуль включён в deployment manifest, но не подключён к Telegram/runtime. POST выключен по умолчанию; включить его должен только владелец после отдельного решения. Автоматические вызовы запрещены.

### Идемпотентный импорт подтверждённой поставки — 2026-12-01

- Добавлен `services.supplier_inventory`: он принимает только нормализованный `ОтветЗакупки` в состоянии `delivered`, точный supplier product ID mapping и последовательность складских единиц. Разбор сырого `delivery_data` не выполняется.
- SQLite schema v7 добавила уникальный журнал `supplier_inventory_imports` и связь каждой единицы с поставкой; schema v8 расширяет его зашифрованным материалом и версиями внешнего ключа. Запись журнала, связь, аудит и добавление единиц выполняются в одной транзакции. Точный повтор ничего не добавляет; повтор order ID с другой привязкой/содержимым и коллизия unit ID отклоняются без частичных записей.
- Fake-магазин теперь проверяет сквозной сценарий: закупка тестового поставщика с durable journal → подтверждённый ответ → общий SQLite склад; повторный импорт не дублирует единицу.
- Аудит содержит только идентификаторы поставщика/заказа, SKU и количество; unit IDs и digest набора в audit details не попадают. Миграция v6→v7 проверена с сохранением существующего склада и резерва.
- Проверка: импорт/SQLite/закупка/fake-магазин — 116 passed; полный Python 3.12 набор — 1 899 passed, 2 skipped за 82,06 с. Compileall, pyflakes затронутых Python-файлов и `git diff --check` прошли. GitHub Actions run 46615116088 на a73bdcf прошёл Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Runtime, обновлятор, HTTP-покупка, credentials, legacy ledger и production база не подключались и не менялись. Откат — удалить модуль импортёра, метод SQLite, migration v7, тесты и соответствующие документационные записи; branch-local тестовые базы не используются runtime.

## Срез торгового ядра 3.0 — 2026-11-30

### Синтетический поставщик для тестового магазина — 2026-12-01

- Добавлен изолированный tests/fakes/supplier.py: синтетический каталог, GET заказа, создание заказа с идемпотентным ключом, отказ до принятия, потеря ответа после принятия и ограниченное списание только тестового остатка.
- Добавлен локальный тестовый поток: он регистрирует план и фиксирует processing до вызова fake-поставщика, переводит неопределённый ответ в recovering, а после reopen выбирает сохранённый POST или GET. Терминальную операцию нельзя отправить повторно через этот поток.
- Проверен recovery-сценарий: fake принимает заказ и теряет ответ, после повторного открытия SQLite восстанавливается исходный POST с тем же телом и ключом; fake возвращает прежний ID без повторного списания. Отдельно проверены GET по закреплённому ID и переход processing→delivered без создания второго заказа.
- Проверка: fake и контрактный набор — 71 passed; полный regression — 1 891 passed, 2 skipped за 82,59 с. Compileall и diff-check прошли.
- Fake не подключён к updater или runtime; внешние API и финансовые действия не выполняются.

### Durable журнал закупки LittleFox — 2026-12-01

- Добавлен изолированный `supplier_purchase_journal.py` на SQLite: заранее сохраняет план закупки, ключ идемпотентности, product/quantity/max-total, цену-котировку и текущее состояние; API key, сырой ответ и `delivery_data` не сохраняются.
- Точный replay возвращает прежнюю запись; повторное использование ключа с изменёнными параметрами блокируется. Конкурентная регистрация сериализуется через `BEGIN IMMEDIATE`; provider order ID уникален и после записи не переназначается; терминальный статус не регрессирует.
- После reopen журнал восстанавливает прежнее тело и ключ: без ID формирует повторный POST с тем же ключом, с известным ID — GET с интервалом 5 секунд. HTTP-клиент описан в более позднем актуальном срезе выше.
- Проверка журнала: 7 тестов покрывают restart, idempotency, конфликт, терминальные статусы, redaction, защиту схемы и конкуренцию. Профильный набор поставщика/журнала/updater/HTTP/model: 124 passed; полный regression: 1 880 passed, 2 skipped за 81,38 с. Compileall, `git diff --check` и PowerShell parser прошли.
- Путь задаётся явно; журнал не подключён к runtime. Операции, склад и реальные данные не менялись.

### LittleFox DRY RUN контракты закупки — 2026-12-01

- Добавлен `supplier_purchase.py` без HTTP и файлового IO: построение ограниченного DRY RUN плана, нормализация LittleFox статусов, проверка соответствия ответа плану и чистое описание восстановления прежней операции.
- Проверяются диапазоны `Idempotency-Key`, товара, quantity, stock и `max_total_kopeks`; delivery data допускаются только при `delivered` и скрыты из `repr`.
- По официальной документации LittleFox неизвестный ID означает повтор POST с тем же телом и ключом; известный ID — GET не чаще одного раза в 5 секунд. Реальный POST/GET заказа не реализован и не вызывался.
- Проверки: 23 контрактных теста и deployment manifest включены в профильный набор — 117 passed; полный regression — 1 873 passed, 2 skipped за 74,33 с. Compileall, `git diff --check` и PowerShell parser прошли. GitHub Actions run `46580186981` для коммита `132a622` завершился успешно: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, проверки репозитория и зависимостей.
- Ограничения: mock-поставщик в fake-магазине, сетевой adapter, интеграция состояний с очередью и применение подтверждённого результата к складу остаются следующими задачами. Закупки и runtime не выполнялись.

### Durable очередь задач — 2026-12-01

- Добавлен `services/sqlite_task_queue.py`: прикладная реализация `ОчередьЗадач` поверх проверенного SQLite durable inbox v5 без изменения schema и без подключения к runtime worker.
- Локальный fake-магазин переключён с прямых вызовов inbox на `SQLiteОчередьЗадач`, включая enqueue, claim, ACK, defer, manual-review и recovery; real marketplace/runtime handlers не менялись.
- Поддержаны source namespace, идемпотентная постановка нормализованного события, lease claim/fencing, продление, завершение, defer, ручная проверка и возврат только истёкших claims. Произвольный payload и исполнение задач отсутствуют.
- Синтетические проверки очереди/SQLite ядра: 68 passed; полный набор: 1 841 passed, 2 skipped. Compileall и `git diff --check` прошли. Тесты подтвердили restart persistence, дедупликацию, повтор после defer и отказ stale claim.
- Риск: production worker и интеграция с адаптерами не добавлены; очередь не имеет права на внешние операции. Откат — удалить модуль очереди, тесты и соответствующие записи документации; runtime не менялся.

### Durable retry schedule — 2026-12-01

- Схема SQLite обновлена до v6; `marketplace_events.available_at` хранит момент следующего claim. Миграция v5→v6 задаёт существующим pending событиям `available_at=0`, поэтому они остаются доступными без задержки.
- `ТорговоеСобытие.попытка` отражает долговечно сохранённое число claim; `SQLiteОчередьЗадач` рассчитывает экспоненциальный backoff по умолчанию 1→2→4 секунд с пределом 300 секунд. Задержки можно настроить; fake-магазин задаёт 0, чтобы тестовые события можно было немедленно повторять.
- Тест с управляемыми часами подтвердил отсутствие claim до `available_at`, сохранение расписания после переоткрытия БД и capped retry; migration test подтвердил immediate availability v5 receipts. Профильный набор SQLite, queue, fake-магазина и Playerok: 83 passed; полный набор: 1 847 passed, 2 skipped за 66,58 с. Compileall и `git diff --check` прошли.
- Перед v5→v6 должны быть остановлены все старые writer-процессы v5: они не проверяют `available_at` и могут нарушить backoff. Runtime SQLite не мигрировалась, deployment updater не запускался. CI будет указан после фактического запуска.

### Playerok consumer использует контракт очереди — 2026-12-01

- `PlayerokInboxConsumer` принимает очередь ядра и по умолчанию создаёт `SQLiteОчередьЗадач` с namespace `Playerok`. Consumer отказывает при namespace другой площадки.
- Recovery, claim, завершение, defer и ручная проверка receipt проходят через контракт очереди; нормализованный заказ по-прежнему сверяется с legacy ledger и точным каталогом, CAS snapshot остаётся отдельным от operational orders/склада/выдачи.
- Добавлен queue consumer regression и проверка deployment manifest. Первый полный прогон обнаружил пропущенный `services/sqlite_task_queue.py` в `$ApplicationFiles`; файл внесён в манифест, updater не запускался. После исправления: 24 профильных теста прошли; полный regression — 1 844 passed, 2 skipped за 66,54 с; PowerShell parse, compileall и `git diff --check` прошли.
- Риск: consumer не является production worker и не переключает источник истины; updater/runtime не запускались. Откат — вернуть прямые inbox вызовы, удалить тесты и убрать файл очереди из deployment manifest.

### Конкурентный общий склад FunPay/Playerok — 2026-12-01

- Fake-магазин принимает имя namespace площадки, сохраняя `FakeMarket` по умолчанию.
- Добавлен конкурентный сценарий с двумя экземплярами SQLite-хранилища и отдельными очередями FunPay/Playerok, которые обрабатывают заказ на одну последнюю единицу общего SKU. Проверено ровно одно успешное резервирование/выполнение fake-выдачи; второе событие безопасно отложено из-за недостатка товара, целостность базы сохраняется.
- Фокусные тесты fake-магазина и очереди: 15 passed; полный regression: 1 842 passed, 2 skipped за 66,47 с. Compileall и `git diff --check` прошли.
- Сценарий использует временную тестовую SQLite-базу и локальные fake-адаптеры. Он не подключает FunPay/Playerok handlers и не меняет legacy ledger, runtime или production склад.
- Остаточный риск: конкурентная гарантия подтверждена только для изолированного SQLite-ядра; live-переходы требуют подтверждённого mapping и отдельной миграционной сверки. Откат — удалить параметр namespace и тест, затем убрать этот раздел и запись changelog.

### Recovery после потери ACK доставки — 2026-12-01

- Добавлен fake-магазин сценарий: доставка уже записана как `delivered`, но ACK очереди теряется; после истечения lease receipt восстанавливается и повторно приходит от fake-площадки.
- Сохранённая попытка выдачи предотвращает второй вызов адаптера; проверены один первоначальный fake-вызов, ноль вызовов после перезапуска и целостность SQLite.
- Проверка использует управляемые часы и временную базу, без внешнего IO; production код и runtime не менялись.

### Состояние интеграционной ветки — 2026-12-01

- PR #139 (проверка согласованности отмены/возврата fake-магазина) включён в `codex/publish-local-changes-2026-11-30`, merge commit `d4bde0e1602e9f0f8b51492466a44f58452c6559`.
- PR #140 (сброс старого heartbeat при ошибке read-only ping FunPay) включён в ту же ветку, merge commit `5ab7aa16e1382d6b9db1ec5e064982c62a5a65b2`. Обновлённая база успешно прошла run `46513984078` и `46513990776`; merge push прошёл run `46514817250` и `46514833831`.
- `main` на момент проверки осталась на `b544c533a93beb1bd37ac918ea5878f902d05a90`.

### Исправление состояния панели Playerok — 2026-12-01

- Панель Playerok падала даже на корректном журнале из-за недостижимого присваивания `orders`; после ошибки initial sync показывала ложное «поток событий продолжает работать», хотя монитор корректно не запускает listener.
- Присваивание списка заказов перенесено в успешную ветку чтения, сообщение теперь указывает, что listener остановлен и поток не запущен; комментарий обработки неполной сверки приведён в соответствие с кодом.
- Фокусные тесты `tests/test_playerok_monitor.py`, `tests/test_playerok_inbox_consumer.py`, `tests/test_catalog_command.py`: 89 passed. Полный набор Python 3.12: 1 841 passed, 2 skipped за 67,04 с. GitHub Actions push run `46515685765` и PR run `46515699289` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke и проверки безопасности репозитория. Откат — вернуть правки `bot.py`, `playerok_monitor.py`, тестов и документации; внешние операции, секреты и runtime-данные не затронуты.

### Свежесть read-only статуса FunPay — 2026-12-01

- Ошибка проверки FunPay теперь очищает `last_ping_monotonic` вместе со статусом online. Старый успешный heartbeat больше не может выглядеть свежим после timeout, HTTP-ошибки, некорректного ответа или отсутствующей конфигурации.
- Набор `tests/test_funpay_readonly_commands.py`: 67 passed. Полный набор Python 3.12: 1 840 passed, 2 skipped за 66,18 с. Проверки работают на fake HTTP и не меняют Golden Key, настройки либо состояние лотов.
- Риск: состояние остаётся памятью процесса и требует нового успешного ping после перезапуска. Откат — вернуть правку `bot.py`, регрессию и эту документацию; secrets, runtime данные и реальные операции не затронуты.

### Проверка подтверждения отмены/возврата fake-магазина — 2026-12-01

- События `cancelled` и `refunded` теперь освобождают резерв только при совпадении типа события с состоянием того же снимка заказа. При расхождении inbox-событие переводится на ручную проверку, а резерв и единицы склада остаются заблокированы.
- Добавлены регрессии для противоречивых отмены и возврата; существующие положительные сценарии используют явные terminal-снимки. Тест сначала воспроизвёл дефект на прежнем коде (2 failed), после исправления fake-магазин прошёл 23 теста.
- Полная регрессия Python 3.12: 1 840 passed, 2 skipped за 65,89 с. CI после merge предыдущего PR #138 подтверждён: run `46510859242` успешно завершён; `main` осталась на commit `b544c533a93beb1bd37ac918ea5878f902d05a90`.
- Риск остаётся в том, что это изолированный fake-магазин, а не live-адаптер площадки. Откат — вернуть правку `tests/fakes/local_shop.py`, новые/уточнённые тесты и эту запись документации; runtime и торговые данные не меняются.

### Интеграционное состояние — 2026-12-01

- PR #135 включён в `codex/publish-local-changes-2026-11-30`; commit `a317d90` прошёл run `46500858942`: регрессия Python 3.11/3.12, аудит зависимостей, PowerShell syntax и Playerok SDK smoke.
- Связанная задача #134 закрыта. Импорт SQLite, переключение runtime, подтверждение live-источников и recipient incident остаются незавершёнными.

### Событие ожидания оплаты fake-магазина — 2026-12-01

- Добавлено синтетическое событие `payment_pending`: оно завершается без создания operational-заказа, резерва и вызова выдачи. Последующее согласованное `paid` событие проходит прежний SQLite flow.
- Противоречивое `payment_pending` отправляется в ручную проверку. Снимки fake-заказа выбираются по ID события, чтобы заранее поставленные в очередь события не подменяли снимок друг друга. Для `paid` проверяется допустимое состояние даже при уже существующем резерве; поздний `payment_pending` после создания operational-заказа направляется в ручную проверку.
- Переход receipt теперь проверяется: истёкшая аренда возвращает явный результат, не подтверждая событие. Регрессионный прогон fake-магазина — 21 passed, включая падение после сохранения результата выдачи до ACK receipt: восстановление подтверждает точный повтор без повторного вызова адаптера.
- До исправлений ревью: fake-магазин и SQLite unpaid-reservation сценарий — 15 passed; полный набор — 1 829 passed, 2 skipped. После исправлений: целевой fake-магазин — 19 passed; SQLite + fake-магазин + поставщик — 158 passed; полный набор с Python 3.12 — 1 838 passed, 2 skipped за 67,32 с при отключённой автозагрузке сторонних pytest-плагинов. `compileall`, targeted `pyflakes` и `git diff --check` прошли. Отдельный платёжный шлюз, реальные оплаты и live-выдача не подключены; GitHub Actions run `46509980492` для PR #138 прошёл Python 3.11/3.12 regression, аудит зависимостей, проверки репозитория, PowerShell syntax и Playerok SDK smoke.
- Откат: вернуть коммит с исправлением fake-магазина и коммит `38e5ed1`, удалив связанные fake-сценарии и записи документации; production runtime и торговые данные не меняются.

### Симуляция read-only поставщика в fake-магазине — 2026-12-01

- Добавлен `ЛокальныйПоставщик` только для тестов; он реализует существующий read-only контракт каталога и не имеет закупочного метода.
- Подтверждено на настоящем SQLite-ядре: каталог поставщика не пополняет общий склад; событие площадки `paid` при отсутствии локального товара откладывается и не запускает выдачу. Ошибка/таймаут каталога остаётся явным состоянием ошибки.
- Фокусные проверки `tests/test_local_shop_supplier.py`, `tests/test_local_shop.py`, `tests/test_supplier_model.py`: 40 passed. Полная регрессия: 1 792 passed, 2 skipped. Отдельный платёжный шлюз, реальные закупки и импорт в склад не моделируются; P11 остаётся частично незавершённым.
- Workflow Python checks теперь запускается для PR в любые base-ветки и для push в `codex/**`; это позволяет проверять Draft PR в интеграционную ветку без обхода защиты `main`.
### Предварительная read-only проверка legacy-миграции — 2026-12-01

- Добавлены `services/legacy_migration_audit.py` и `scripts/audit_legacy_migration.py`: проверка работает только на двух явно указанных JSON-источниках, отвергает symlink, нестабильный/повреждённый/слишком большой файл и дубли JSON-ключей.
- Проверяются структура FunPay ledger, известные статусы, обязательность reservation для активных состояний, уникальность Steam asset ID, совпадение `total_cards`, конфликты резервов/списанных единиц и отсутствие зарезервированных asset ID в кэше доступного инвентаря.
- Отчёт содержит агрегаты, роли/размер/SHA-256 источников и безопасные коды препятствий; пути и значения ledger не раскрываются. Любой результат остаётся `только_проверка`, `готово_к_импорту=false`; SQLite, runtime JSON, резервы, цены и внешние API не затрагиваются.
- FunPay lot→product mapping не подтверждён, recipient mismatch остаётся ручным gate, importer и production backup/restore evidence отсутствуют. Этот preflight — только подготовительная валидация, не миграционный dry run и не разрешение cutover.
- Legacy preflight сравнивает резервы с кэшем доступных активов: runtime удаляет зарезервированные ID из этого кэша, поэтому ожидается отсутствие резервов, а препятствием является их повторное присутствие среди доступных.
- Read-only проверка среды: PID из heartbeat совпал с активным Python-процессом; его старт позже даты задокументированного recipient incident. `CardBot - AutoStart` выключена, `CardBot - Watchdog` работает. Это подтверждает последующий запуск процесса, но не исход recipient/offer и не разрешает изменять заказ или резерв. В `C:\CardBot` не найден FunPay ledger; checkout ledger с incident записью не подтверждён как source of truth.
- Проверки после повторного ревью: целевые тесты — 35 passed; полный набор с coverage — 1 825 passed, 2 skipped; покрытие 90% при пороге CI 75%. Compileall, targeted pyflakes по новым файлам и `git diff --check` прошли. Проверка файлов рассчитана на стабильные доверенные локальные копии и не обещает защиту от синхронной подмены каталогов атакующим. GitHub Actions run `46494471756` для commit `0dcb05f` завершился успешно: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke и repository safety checks.
- Откат среза: удалить новые `services/legacy_migration_audit.py`, `scripts/audit_legacy_migration.py`, их тест и связанные разделы документации; runtime данные не менялись.

### Продолжение: durable snapshot заказа Playerok — 2026-12-01

- SQLite schema v4 добавляет отдельную таблицу `marketplace_order_snapshots`. Она хранит нормализованное внешнее состояние и CAS-ревизию, не связанную с operational `orders`, складом, резервом или выдачей.
- Playerok inbox consumer сначала сверяет событие с legacy ledger и точной привязкой каталога, затем CAS-сохраняет snapshot и только после этого завершает receipt. CAS-конкуренция откладывает receipt, конфликт неизменяемой идентичности уходит в ручную проверку. Повтор уже сохранённого состояния идемпотентен; устаревший/недопустимый переход не перезаписывает более новое состояние; manual review, delivery uncertainty и terminal состояния защищены.
- Миграции v1→v2→v3→v4 идут транзакционно; production JSON-ledger не переносился. Релевантные тесты: SQLite store + Playerok consumer — 55 passed. Проверены миграции, CAS revision, stale/недопустимые переходы, terminal/manual locks, identity conflict, idempotent повтор и отсутствие воздействия на operational orders/резервы. Полный regression: 1 782 passed, 2 skipped, покрытие 90%; Actions run `46473125977` на `555ef8c` прошёл все четыре jobs (Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke).

### Продолжение: lease и fencing для inbox — 2026-12-01

- SQLite schema v5 назначает UUID token и TTL 60 секунд (настраиваемый до 3600) каждому inbox claim; продление доступно только текущему владельцу. ACK/manual-review/defer отклоняются без действующего token и до `lease_until`.
- Recovery возвращает только истёкшие claims, поэтому параллельный worker не забирает активную работу; поздний token старого worker не может изменить состояние после reclaim. v4 processing claims без владельца мигрируются обратно в pending с аудитом.
- Часы читаются только после получения SQLite write-lock, чтобы ожидание блокировки не позволяло продлить устаревшую аренду и не расходовало срок нового claim. Playerok consumer выполняет source-scoped recovery перед чтением очереди; потерявший token worker получает отказ без прерывания batch.
- Проекция Playerok `paid → sent → confirmed` проходит допустимые переходы снимка. Перед запуском schema v5 все процессы с кодом v4, способные писать в ту же БД, должны быть остановлены: старый код не понимает fencing token.
- Дополнительная проверка конкурентной блокировки: ACK после ожидания SQLite write-lock отклоняется, если lease истёк до освобождения lock. Неподтверждённый или недопустимый переход snapshot не подтверждает receipt.
- Повторный полный regression после исправлений: 1 790 passed, 2 skipped за 83,96 с; покрытие 90% (25 009 statements, порог 75%). Фокусный SQLite + Playerok consumer + marketplace projection: 83 passed. `compileall` для services/tests и `git diff --check` прошли. Actions run `46479344954` на `cd64673` прошёл все jobs: Python 3.11/3.12, проверка зависимостей, PowerShell и Playerok SDK smoke.
- Фокусный прогон SQLite + Playerok consumer + fake-магазин: 70 passed; schema v1→v5 сохраняет резервы и единицы. Полный regression: 1 787 passed, 2 skipped за 85,05 с; покрытие 90%. Фокусные pyflakes, compileall и `git diff --check` прошли. Репозиторный pyflakes scan показал существующие unused-import/redefinition предупреждения в нетронутых файлах; undefined-name диагностики далее сверяются по CI gate. Actions run для текущего commit будет указан после фактического запуска.
- Межузловая работа, clock skew/изменение системного времени и SQLite на сетевой файловой системе не проверялись; этот срез подтверждает lease coordination для процессов на локальном SQLite-файле; `test_separate_processes_claim_distinct_events_from_same_sqlite_file` проверяет конкурентный claim двумя Windows spawn workers. Recovery Steam delivery intent по-прежнему требует singleton.
- FunPay lot identity остаётся BLOCKED: в upstream Cardinal commit `ca8faf3c` `event.lot_id` вычисляется по совпадению описания лота с `order.description`; модели `OrderShortcut` и `Order` не объявляют отдельного lot ID, а parser `/api/orders/get` его не извлекает. Фактический raw payload не исследован — неизвестные parser'у ключи могут существовать. До безопасной redacted fixture/schema или официального контракта bridge остаётся read-only candidate без product mapping, резервирования и выдачи. Подробности — в [REFERENCE_ANALYSIS.md](REFERENCE_ANALYSIS.md).
- Issue #133 был добавлен в GitHub Project `Steam Bot Development` со статусом «Запланировано»; после аудита статус обновлён через веб-интерфейс на «Заблокировано». OAuth scope локального `gh` token не менялся.
- Документация плагина FunPay Cardinal переведена на русский; ограничения неподтверждённого lot ID и отключённой отдельной настройки автовыдачи сохранены.
- По проверенному перечню обязательной документации добавлены отсутствовавшие Plugin SDK, Supplier SDK, Deployment, Security, Reference Analysis, Recovery и ADR. Документы описывают только фактические функции и ограничения.

- Каталог товаров хранит явные `playerok_item_id` и `playerok_sets_per_item` (1/5), проверяет уникальность listing ID и сохраняет совместимость с каталогами без этих полей. Администратор может задать/удалить локальную привязку командой `/catalog_playerok_bind`; операция аудируется и не изменяет лот Playerok. Существующие env ID остаются без изменений.
- Добавлен чистый resolver Playerok → общий контракт заказа: он принимает только точное `item_id`, требует единственное совпадение в каталоге и равенство `sets` настроенному размеру. Неизвестный/отсутствующий item ID, повторная привязка и рассогласование количества отклоняются fail-closed; resolver не изменяет ledger и не запускает резерв/выдачу.
- Telegram-команда `/playerok_core_preview deal_id` читает сохранённый Playerok ledger и каталог, чтобы показать read-only проекцию сделки в общее ядро либо причину ручной проверки.
- Callback Playerok после успешной записи legacy ledger передаёт только нормализованное событие в SQLite durable inbox. Event ID детерминированно хеширует deal ID + тип callback + статус; raw payload, item title, chat ID, сообщение и trade URL не копируются. Read-only consumer сверяет event с сохранённым ledger и точной mapping каталога: корректный receipt завершается, неизвестный/конфликтный/проблемный уходит в manual review, ошибки чтения откладываются. Текущий consumer сохраняет normalized snapshot отдельно от operational order, не меняет склад, не резервирует и не запускает выдачу.
- Новые сервисные импорты включены в явный deployment manifest `update_bot.ps1`; проверка import closure updater подтверждена. Полный regression после этого среза: 1 764 passed, 2 skipped, покрытие 90%. GitHub Actions run `46461670026` на `e91d7ad` прошёл Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Проверка текущего Playerok relay и consumer: полный regression — 1 777 passed, 2 skipped, покрытие 90%; фокусный набор — 134 passed; pyflakes, compileall и `git diff --check` прошли. GitHub Actions run `46468728797` на `1450737` прошёл Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Проверки resolver-среза: полный набор 1 762 passed, 2 skipped; покрытие 90%; compileall, pyflakes и `git diff --check` прошли. GitHub Actions run `46459749074` на commit `8cda5e3` прошёл Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Проверки этой правки: `tests/test_product_model.py`, `tests/test_product_catalog.py`, `tests/test_catalog_command.py` — 95 passed. Полный CI набор для нового коммита будет записан после его фактического запуска.
- Финальный локальный регрессионный прогон после сохранения Playerok mapping во всех обычных изменениях карточки: 1 759 passed, 2 skipped; покрытие 90%. GitHub Actions run `46458104276` на `2757b166` прошёл все jobs: Python 3.11 и 3.12, PowerShell syntax, Playerok SDK smoke. `git diff --check` прошёл.
- SQLite-схема v2 хранит неизменяемую попытку выдачи на заказ. Intent фиксируется до вызова адаптера, подтверждение выдачи атомарно потребляет резерв, а неизвестный/прерванный исход переводит резерв в ручную проверку без автоматического повтора. Резерв с любым зарегистрированным intent нельзя освободить только по событию отмены: сначала требуется сверка выдачи.
- Новый локальный срез переводит хранилище на schema v3: добавлен durable inbox нормализованных marketplace events, с source-scoped ID, дедупликацией, FIFO claims, атомарным переводом статусов и restart recovery. Сохраняются только нормализованные поля без raw payload. Fake-магазин принимает события через inbox; нехватка товара отлагает событие, неизвестный источник/состояние уходит в manual review.
- Миграции v1→v2→v3 сохраняют склад и резервы; фокусный прогон SQLite и fake-магазина: 54 passed. Полный набор: 1 751 passed, 2 skipped за 91,43 с; общее покрытие 90% (24 186 statements), SQLite-хранилище v3 — 87%, fake-магазин — 87%. Изменённые Python-файлы прошли pyflakes и compileall; secret scan, runtime-file scan, line-ending check и `git diff --check` прошли.
- GitHub Actions run #1050 на commit `de7329e` прошёл все четыре jobs: regression Python 3.11/3.12, PowerShell, Playerok SDK и аудит зависимостей. Run #1049 на предыдущем documentation-only commit `429caba` также прошёл все четыре jobs.
- Ограничение inbox: recovery требует единственного владельца после остановки прежнего worker; lease/heartbeat для распределённого multi-process сервера пока отсутствует.
- Fake-магазин и общий SQLite store остаются вне live FunPay/Playerok runtime; JSON-ledger не мигрировались, автоматическая выдача выключена.

- Добавлены общие неизменяемые контракты заказа, резерва, выдачи и торгового события в `services/trading_core.py`, а также протоколы хранилища, менеджера резерва/выдачи, шины событий и очереди задач.
- Добавлены чистые read-only проекции FunPay и Playerok ledger в общий контракт заказа. Каждая требует явно переданный `товар_id`, сохраняет исходный ledger без изменений и fail-closed обрабатывает неизвестные статусы и некорректные поля.
- Добавлено изолированное `services/sqlite_trading_store.py`: исходная транзакционная схема версии 1 и миграции v2/v3 с журналом выдачи и durable inbox, общий склад с уникальными единицами, атомарное резервирование оплаченных заказов, идемпотентность, аудит и проверка целостности.
- SQLite-хранилище не подключено к live FunPay/Playerok обработчикам и не мигрирует существующие JSON-ledger; они остаются production-источниками истины. Очередь фоновых задач и внешние операции не выполнялись.
- Зашифрованный runtime-backup create/verify/restore проверен на disposable SQLite базе: после восстановления подтверждены сохранность резерва и остатка, повторное открытие хранилища и его integrity check. Фактическая production-база не копировалась и не восстанавливалась.
- Проверки нового ядра и SQLite-хранилища: 38 passed; `pyflakes` и `compileall` для нового модуля прошли, покрытие SQLite-хранилища — 86%.
- Интеграционный тест `tests/test_runtime_backup.py::test_sqlite_trading_state_survives_encrypted_backup_restore` — 1 passed: encrypted create/verify/restore на disposable базе сохранил резерв, остаток и целостность.
- Добавлены модульные проверки нормализации, идемпотентных ключей, уникальности резервируемых единиц и неопределённого результата выдачи.
- Проверки базового среза: `.venv312\\Scripts\\python.exe -m pytest -q` — 1 679 passed, 2 skipped; сфокусированный прогон ядра/FunPay/Playerok/Steam — 64 passed; secret scan, runtime-file scan, line-ending check и `git diff --check` прошли.
- Срез проекций: adapter/core/FunPay service/FunPay ledger/Playerok ledger/monitor — 465 passed; runtime handlers и ledger write paths не подключались.
- Полный локальный прогон с `TG_TOKEN=1:ci`: 1 723 passed, 2 skipped за 86.97 с; `coverage report --fail-under=75` завершился успешно, общее покрытие 90% (23 595 statements, 2 386 пропусков), SQLite-хранилище — 86%.
- GitHub Actions run #1046 на commit `33ca749` прошёл все четыре job: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- GitHub Actions run #1044 на commit `ce3cd2a` прошёл все четыре job: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- GitHub Actions run #1037 выявил отсутствие фиктивного `TG_TOKEN` в regression job и stale `$LASTEXITCODE` в PowerShell job. Run #1038 подтвердил прохождение обоих PowerShell-скриптов, но показал, что `pwsh` возвращал exit code предыдущей внешней команды; в workflow добавлен явный успешный выход `exit 0`. Run #1039 выявил Linux-only ошибку: тест watchdog менял общий `os.name`, ломая `pathlib`/pytest. Тест теперь подменяет только `watchdog_runner.os`; локально `tests/test_watchdog_runner.py` — 26 passed. Run #1040 — все GitHub Actions jobs успешно.
- Read-only разбор recipient path подтвердил: FunPay-обработчик блокирует отсутствующий/некорректный независимый expected ID и mismatch; `send_trade_offer()` повторяет проверку у границы Steam POST; завершение требует сохранённого pre-send evidence и точного совпадения recipient/asset count. Это подтверждает fail-closed поведение текущего кода, но не объясняет исторический runtime-инцидент. Проверка 2026-12-01 обнаружила процесс с heartbeat, запущенный после даты инцидента; это не доказывает исход recipient/offer. Повторная выдача или разрешение резерва не выполнялись; заказ/резерв остаются ручным gate.
- Сводка локальных runtime-файлов: под `C:\CardBot` файл `funpay_orders.json` не найден; сам каталог не подтверждён как runtime `DATA_DIR`. В игнорируемом ledger рядом с checkout есть одна запись с причиной `wrong_recipient`, статусом `refund_review`, без expected recipient и pre-send evidence, с offer и пятью зарезервированными asset ID. Этот файл не подтверждён как production-источник и не используется для изменения/освобождения резерва; фактический runtime остаётся не сверенным.
- Остаточный риск: интеграционные адаптеры и восстановление через общие контракты ещё не реализованы; Steam recipient mismatch остаётся NO-GO/manual review.
- Откат среза: удалить новые модули проекций/SQLite, их тесты и соответствующие записи документации; существующие ledger и runtime не мигрировались.

## Актуальный live-срез

- Репозиторий `main`: текущий опубликованный SHA проверяется updater'ом перед установкой.
- Windows runtime marker и heartbeat: `1d1222a677ab06680da0b6ec4f2ae780430406e2`.
- Runtime PID после штатного запуска: `21520` на момент проверки.
- `CardBot - AutoStart` и `CardBot - Watchdog`: `Ready`; последний watchdog: `0`.
- `update_bot.ps1 -CheckOnly`: после установки возвращает `CURRENT:<SHA>`.
- Локальная проверка: `604 passed`; coverage `78%` при пороге CI `75%`; `git diff --check` без ошибок; рабочее дерево чистое до текущего изменения.
- Secret scan и Telegram-handler smoke-check: успешно; tracked runtime/secret files не обнаружены.

### Acceptance-тест FunPay/Steam

- Тестовый заказ: `K4L4EEPP`, один набор карточек.
- Steam offer: `9513468937`; read-only проверка Steam history подтвердила `accepted`.
- Ledger: `completed`; резерв снят и добавлен в terminal-order index.
- Повторная отправка той же trade-ссылки: `duplicate`, второй offer не создаётся.
- Уведомление о завершении отправлено в Telegram admin chat.
- Ограничение: это единственный контролируемый acceptance-тест; массовые покупки,
  оплаты, пополнение и изменение цен не выполнялись.

### Контролируемый acceptance-тест 2026-11-29

- Заказ `AL2A2JLW`: оплачен, 1 набор; резерв создан на 5 asset ID.
- Steam offer `9513923415`: создан один раз; ASF подтвердил создание.
- Read-only Steam history: offer `accepted`, 5 предметов.
- Защита риска остановила автоматическое завершение: partner ID в истории Steam не
  совпал с ID из входной trade-ссылки. Заказ оставлен в `delivery_uncertain`, резерв
  сохранён для ручной проверки; повторная отправка не выполняется.
- В ledger зафиксирована причина `manual_review_reason=wrong_recipient`; карточка
  заказа показывает эту причину администратору.
- Read-only разрешение текущей trade-ссылки в Steam показало канонический ID,
  соответствующий её `partner`; он отличается от получателя принятого offer. Это
  подтверждает другой профиль, а не простую перевыдачу токена.
- Replay-check той же ссылки вернул `duplicate`, число попыток отправки осталось `1`.
- Внешний runtime не перезапускался после этого заказа: активная ручная проверка не
  позволяет безопасно останавливать процесс до разрешения владельца.

### Последние изменения

- `5282ca5` добавил строгую сверку принятых Steam offers по заказу, покупателю и точному числу asset ID; неоднозначные ответы остаются в manual review.
- `dbecc59` добавил русскую карточку заказа FunPay с read-only проверкой Steam.
- Текущий follow-up добавляет безопасный валидатор каталога Steam-аккаунтов без секретов и опциональное уведомление watchdog только через `WATCHDOG_NOTIFY_CHAT_ID`.
- GitHub Actions для `dbecc59`: успешно; реальные торговые операции не запускались.
- `c94a462` добавил CI-контракт безопасности Cloud Codex; `dd1ba73` добавил русские GitHub labels и обновил Project setup.
- `2252809` добавил coverage-порог `75%` в CI; GitHub Actions run `46153957505` успешно завершил все проверки.
- `5a77e03` вынес read-only health/watchdog presentation в `runtime/health_service.py`, сохранив `HeartbeatService` и совместимый фасад `watchdog_status.py`; GitHub Actions run `46157280525` успешно завершён.
- `828701e` вынес разбор статуса updater и русское подтверждение обновления в `runtime/update_service.py`; добавлены регрессионные тесты; GitHub Actions run `46158376620` успешно завершён.
- `ab84e9e` добавил `correlation_id` в секрет-free FunPay/Steam audit-события; GitHub Actions run `46165306523` успешно завершён.
- Read-only smoke-check: FunPay подключение подтверждено с `raise_lots=False`, ASF `status` успешен, Playerok monitor не запускался, Steam trade не выполнялся.
- `70dcc70` добавил совместимые доменные фасады `services/funpay_service.py` и `services/steam_service.py`; GitHub Actions run `46165786938` успешно завершён.
- Следующий follow-up нормализует Steam accountid3, SteamID64 и `[U:1:...]` перед
  строгой сверкой offer; локальная проверка после изменения: 605 тестов.
- Последний runtime-срез: heartbeat свежий, PID `17136`, watchdog завершился с кодом `0`, marker совпадает с `main`.

## Дата обновления

2026-11-29

## Последняя проверка Telegram-панели и runtime

- Коммит `dfdd440` добавил read-only команду `/status` со сводной диагностикой FunPay, Steam, Telegram, склада, заказов и Playerok; секретные значения не выводятся.
- Поведенческое покрытие панели расширено до 564 тестов; smoke-check проверяет зарегистрированные read-only маршруты без polling и торговых операций.
- Фактическая проверка Windows runtime: `CardBot - Watchdog` отрабатывает раз в минуту с кодом `0`, heartbeat обновляется примерно каждые 30 секунд, PID в heartbeat соответствует активному процессу.
- Последний фактический runtime-срез перед документационным follow-up: задачи `CardBot - AutoStart` и `CardBot - Watchdog` находились в `Ready`, watchdog завершился с кодом `0`, PID `29072` был активен, heartbeat и marker сообщали `f99accd77ca3de6d48fec143b672afa2e6343f56`. Updater создал backup `backups/update_20261128_181015`, а повторный `-CheckOnly` вернул `CURRENT:f99accd77ca3de6d48fec143b672afa2e6343f56`. Следующий commit изменяет только evidence-документацию и после публикации должен быть повторно установлен updater’ом.
- После этого runtime был повторно синхронизирован на commits `d33c478`, `8971cdf` и `619b9db`; последний фактический срез после архитектурного изменения имеет heartbeat/marker `619b9db6d642c143d8e50a164fbc733c481d29cd`, активный PID `29560`, watchdog `0` и `CURRENT` от updater. Локальный набор после добавления `HeartbeatService`: 589 тестов.
- Ограничение доказательств: совпадение heartbeat revision с `main` подтверждено после updater, но это не заменяет подтверждение торгового acceptance-сценария. Реальные FunPay/Steam операции и выдача товара после `9fc7c99` не выполнялись.
- Реальные покупки, продажи, оплаты, Steam Trade Offers и выдача товара в этой проверке не выполнялись.

## Последние безопасные изменения

- Интеграционные тесты `test_replayed_payment_reuses_order_and_reserves_once`, `test_replayed_trade_url_never_sends_second_offer` и `test_refund_save_failure_keeps_persistent_reservation` подтверждают идемпотентность оплаты, запрет повторной Steam-выдачи и fail-closed возврат при ошибке сохранения журнала. Локальный набор: 587 тестов; реальные операции не выполнялись.
- Коммит `efd711d` исправил маршрут «📡 Статус Steam»: вместо отсутствующего `asf_command` используется импортированный read-only адаптер `проверить_доступность_asf()`. Добавлен регрессионный тест; локальный набор: 526 тестов; GitHub Actions: 2/2 успешно; runtime обновлён.
- Коммит `bbc38fd` исправил отсутствующий импорт `СостояниеКаталога` в read-only обработчике `/supplier_catalog` и добавил тесты успешного ответа, ошибки поставщика и проверки прав администратора. Локальный набор: 525 тестов; GitHub Actions: 2/2 успешно; runtime обновлён.
- Коммит `3c321c0` добавил кнопку `📦 Каталог поставщика` в Telegram-админку, связал её с read-only `/supplier_catalog` и добавил регрессионный тест маршрута. GitHub Actions: оба запуска успешны.
- Коммит `0e785be` добавил read-only кнопку каталога поставщика в существующее меню; реальные закупки и импорт склада не выполняются.
- Коммит `46b3f63` закрепил приоритет ASF-копии внутри проекта при Windows-запуске, чтобы stale-путь Desktop/OneDrive не подменял runtime; добавлен регрессионный тест.

- Коммит `16de6a2` добавил обязательную серверную проверку сохранённой Steam web-сессии перед использованием; локальный timestamp больше не является доказательством валидности. Добавлены регрессионные тесты.
- Коммит `568df69` перевёл Telegram-статусы Steam на ту же live-проверку, чтобы интерфейс не показывал сессию активной только по локальному таймеру. Локальный набор: 349 тестов.
- Коммит `2773282` добавил безопасную ручную сверку `refund_review`: команда `/fprefundresolve КЛЮЧ confirm` проверяет точные asset ID в Steam и только после этого восстанавливает резерв. `LZF3CKLB` успешно переведён в `refunded`; `GYUT3FDY` вручную сверён по принятому Steam-обмену `9486914570` и переведён в `completed`; резерв снят без возврата карт в склад. Локальный набор: 351 тест.

- PR #118 добавил обработку подтверждения выполнения заказа FunPay; подтверждение без доказанной Steam-выдачи переводит заказ в `completion_review`, не освобождая резерв автоматически.
- PR #119 сделал импорт `bot.py` безопасным: Telegram polling, mutex и фоновые потоки запускаются только через прямой `python bot.py`.
- PR #120 добавил постоянный cooldown после Steam HTTP 429 с обработкой `Retry-After`; cooldown снимается только после полного успешного обновления кэша.
- PR #121 запретил обновление inventory без подтверждённой Steam web-сессии. Все четыре PR смёржены в `main`; локальная проверка после PR #121: 315 тестов проходят.

Текущий runtime остаётся fail-closed при неоднозначных Steam-операциях. В рамках текущего этапа реальные FunPay/Steam закупки, продажи, трейды и выдача не выполнялись; read-only и dry-run функции не изменяют внешний склад или лоты.

PR #127 (`9909d20`) смёржен в `main`: Telegram-админские маршруты и callbacks требуют личный чат и совпадение `chat.id`/`from_user.id` с `admin_id`. Проверено CI и локально: 324 теста; реальные операции не выполнялись.

PR #131 (`ba593ea`) смёржен в `main`: updater корректно принимает CRLF checkout Windows при проверке Git blob и сохраняет строгую проверку содержательных изменений.

На ветке PR #130 добавлена универсальная модель сравнения поставщиков (`supplier_model.py`): наличие, цена, срок, успешность, возвраты, риск и Pareto-доминирование. Она только рассчитывает предпросмотр и не выполняет закупку; текущая локальная проверка ветки: 347 тестов.

Дополнительная защита: `send_trade_offer()` теперь принимает Steam POST только при наличии живого persistent-резерва в FunPay-журнале или PIN-журнале со статусом `sending`. Прямой вызов без заказа/резерва блокируется до сетевого запроса; это предотвращает повторную отправку и обход ledger.

На ветке `codex/p1-dry-run-purchase-preview-2026-11-27` добавлен универсальный dry-run предпросмотр закупки: выбор подходящих предложений по цене/количеству/лимиту продавца, рейтингу, валюте и бюджету, расчёт фактической прибыли от выбранных предложений. Модуль не выполняет сетевые запросы, покупки и изменения склада; локальная проверка после последних изменений: 337 тестов. PR #130 остаётся Draft, CI зелёный.

После проверки `-CheckOnly` updater штатно установил `9fc7c99`, создал backup и перезапустил runtime; повторный `-CheckOnly` подтвердил `CURRENT:9fc7c99`.

Чек-лист допуска к запуску и текущий GO-статус собраны в `docs/LAUNCH_READINESS_CHECKLIST.md`.

Актуальный краткий checklist с разделением репозиторных и runtime-доказательств: `docs/READINESS_CHECKLIST.md`.

## Зафиксированные внешние справочные источники

Добавлен постоянный реестр внешних проектов и документации, которые пользователь ранее передал для использования как справочных источников при разработке FunPay/Playerok-частей проекта.

Файл:
- `docs/REFERENCE_EXTERNAL_PROJECTS.md`

Зафиксированы:
- AUTO-STEAM-RENT — `Edemys13/AUTO-STEAM-RENT`;
- FunPayBot Knowledge Base — `funpaybot.com/kb`;
- FunPayCardinal — `sidor0912/FunPayCardinal`;
- PlayerokAPI — `alleexxeeyy/PlayerokAPI`;
- playerok-universal — `alleexxeeyy/playerok-universal`.

Правило использования: это внешние справочные источники, а не зависимости проекта. Сначала проверяется текущая локальная/репозиторная реализация Steam Cart Bot v2, затем внешние источники используются для сравнения идей и архитектурных решений. Закрытый код, секреты, cookies, сессии и credentials не переносятся.

## P0-09 — финальный read-only аудит

Статус: **ЗАВЕРШЁН. PR #93 смёржен; все запланированные P0-01…P0-09 изменения и проверки находятся в `main`. Подтверждённого нового production-дефекта не найдено.**

Проверена текущая FunPay/Steam цепочка без реальных операций:
- `send_trade_offer()` уже переводит неоднозначные timeout/network/5xx/неполные ответы в безопасный `unknown`;
- отсутствие `tradeofferid` без явного `strError` остаётся `unknown`;
- явный `strError` остаётся `failed`;
- резервирование выполняется под `delivery_lock`, reservation сохраняется до изменения кэша и защищает asset ID от повторного выбора;
- `sending` после перезапуска переводится в `delivery_uncertain` до чтения новых FunPay-событий;
- `delivery_uncertain`, `offer_sent` и `offer_pending_confirmation` защищены от автоматической повторной выдачи;
- повреждённый FunPay ledger обрабатывается fail-closed;
- `/fp`, `/fp status`, `/fp_status` остаются read-only.

Оставшихся подтверждённых пробелов P0-09 нет.

- PR #90 (P0-06) смёржен.
- PR #91 (P0-07) смёржен.
- PR #92 (P0-08) смёржен.
- PR #93 (P0-09: reserve → refund happy path) смёржен.

P0-09 не требует дополнительного production-изменения в `main`.

## Направление проекта

Универсальный цифровой магазин и торговая система.

- FunPay — главная торговая площадка.
- Playerok — существующая интеграция, которую необходимо сохранять.
- Steam Cards — первое практическое направление, но не архитектурный центр.
- Целевая модель: универсальные товары → поставщики → закупки → склад → заказы → прибыль → цены → аналитика → модули → ИИ → дополнительные площадки.

## Текущий этап

P0 — надёжное торговое ядро.

### P1-04 — read-only предпросмотр прибыли

Команда `/pricing_preview` и кнопка «💰 Предпросмотр цен» рассчитывают себестоимость, прибыль и маржу товаров каталога. Изменение цен и лотов не выполняется.

### P1-02 — read-only пороги склада

Добавлены загрузка и валидация `stock_thresholds.json`, команда `/stock_thresholds` и кнопка в Telegram. Повреждённая конфигурация блокирует автоматизацию; пополнение не выполняется.

### P1-01 — read-only универсальный каталог

Добавлены `product_catalog.py`, `/catalog`, `/catalog_add`, `/catalog_update`, `/catalog_remove`, пошаговый `/catalog_wizard`, `/catalog_quantity_set`, `/catalog_price_set` и `/catalog_audit`; повреждённый каталог блокируется, атомарное сохранение и lock защищают файл. Журнал локальных изменений ограничен и fail-closed при повреждении. Меняются только локальные метаданные, не внешний склад и не цены.

### P3-02 — read-only HTTP-поставщик

Добавлен `supplier_http.py`: GET-only адаптер JSON-каталога, нормализация товаров, таймаут и fail-closed ошибки. Секреты не хранятся в коде, реальные поставщики и закупки к runtime не подключены.

### P3-04 — фактический локальный runtime

Подтверждено: `CardBot - AutoStart` находится в состоянии Ready и запускает текущий `start.bat`; `CardBot - Watchdog` выполняет периодическую проверку, heartbeat обновляется, Telegram polling проверен. Watchdog запускает существующий `run_bot.ps1` только при устаревшем heartbeat и соблюдении лимитов; VPS/supervisor не подключён.

### P4 — read-only ИИ-консультант

Добавлен `ai_consultant.py`: рекомендации по снимку состояния и рынка, приоритеты предупреждений и явный признак недостатка данных. Модуль не выполняет торговых или финансовых действий.

### P3-04 — watchdog-модель

Добавлен `watchdog_model.py`: проверка heartbeat, ограниченный перезапуск при устаревшем heartbeat и пауза при отсутствии heartbeat, повреждении или исчерпании лимита. Автозапуск процессов не выполняется этим модулем. `heartbeat.py` атомарно записывает `bot_heartbeat.json` при старте runtime; `watchdog_model.py` также классифицирует штатные/аварийные коды выхода с лимитом. Политика подключена к Windows-задаче `CardBot - Watchdog`; автоматические действия ограничены существующим `run_bot.ps1` и fail-closed лимитами.

### P3-03 — общий контракт торговых площадок

Добавлен `marketplace_model.py`: нормализованные объявления и read-only snapshots с явными ошибками. Объединение площадок отклоняет ошибки и дубли; операции публикации, оплаты и выдачи не выполняются.

### P3-01 — безопасный реестр подключаемых модулей

Добавлен `plugin_registry.py`: immutable-манифест, уровни доверия, проверка SHA-256, зависимостей и политики разрешений. Права на секреты, платежи и запись на площадках запрещены по умолчанию. Реестр не импортирует и не запускает сторонний код; добавлены 6 тестов. Этот этап не требует перезапуска runtime.

### Завершено в P0

#### P0-01 — read-only команды FunPay

PR #78 смёржен.

Зафиксировано:
- `/fp` — только чтение;
- `/fp status` — только чтение;
- `/fp_status` — только чтение;
- эти команды не меняют Golden Key;
- эти команды не меняют конфигурацию;
- отдельная административная настройка ключа вынесена в `/fp_set_key`;
- read-only проверка подключения не поднимает лоты.

#### P0-02 — fail-closed журнал заказов FunPay

PR #79 смёржен.

Исправлено:
- отсутствующий журнал считается пустым;
- повреждённый/нечитаемый JSON больше не заменяется пустым журналом;
- некорректная структура журнала блокирует обработку через `ValueError`;
- существующее корректное состояние заказов сохраняется без изменений;
- добавлены регрессионные тесты.

Это важно для защиты от повторной выдачи после перезапуска: потеря локального журнала больше не маскируется как отсутствие заказов.

#### P0-03 — restart-safe доставка FunPay

PR #88 смёржен.

Production-код не изменялся: существующая защита была подтверждена отдельными регрессионными тестами.

Проверено тестами:
- восстановление `sending → delivery_uncertain`;
- сохранение `delivery_uncertain`;
- сохранение резерва;
- восстановление выполняется до чтения новых FunPay-событий;
- `record_funpay_buyer_input` учитывает `sending` и `delivery_uncertain`;
- состояние `sending` сохраняется до вызова `send_trade_offer()`;
- неоднозначный результат Steam POST не должен автоматически приводить к повторной выдаче.

CI перед merge PR #88:
- run #430 — success;
- run #587 — success.

Merge-коммит PR #88:
`3c6202392de6e75030baca6348b5aa5531e67df0`.

#### P0-04 — резервирование товара FunPay

Статус: **АУДИТ ЗАВЕРШЁН. Подтверждённого production-дефекта не найдено.**

Проверена фактическая цепочка резервирования:

1. `reserve_funpay_order()` работает под `delivery_lock`;
2. `pick_cards_for_sets()` каждый раз загружает кэш и применяет `apply_reserved_assets_to_cache()`;
3. уже зарезервированные asset ID исключаются из повторного выбора;
4. точные `asset_ids`, их расположение и выбранные игры записываются в reservation;
5. состояние `reserved` и reservation журналируются до изменения кэша на диске;
6. после записи журнала обновляется `inventory_cache.json`;
7. при повторном событии оплаты существующий заказ переиспользуется, второй резерв не создаётся;
8. при перезапуске сохранённая reservation продолжает исключать товар из доступного кэша;
9. `sending`, `delivery_uncertain`, `offer_sent`, `offer_pending_confirmation` и другие записи с reservation не теряют резерв;
10. безопасный возврат до начала Steam-выдачи восстанавливает товар через `restore_reservation_to_cache()`;
11. при небезопасном возврате после начала/создания Steam offer резерв не освобождается автоматически и переводится в `refund_review`;
12. ручное снятие резерва выполняется отдельным административным путём с проверкой восстановления;
13. повреждённый или неполный reservation не должен безопасно возвращаться в кэш;
14. фильтрация резервов не ограничена только отдельным статусом: наличие reservation само по себе защищает asset ID, кроме явно отменённого заказа.

Отдельно подтверждено: `retry_required` сохраняет reservation намеренно, потому что отказ Steam без tradeofferid не доказывает, что товар можно безопасно вернуть в доступный склад.

### Тестовое покрытие P0-04

Существующие тесты уже покрывают важные инварианты:
- идемпотентное восстановление reservation;
- отказ от восстановления повреждённой reservation без изменения кэша;
- исключение активных/неопределённых резервов из доступного склада;
- terminal cancelled/refunded состояния;
- cold-start блокировку незавершённых заказов;
- защиту от повторного payment event.

Интеграционный happy-path `reserve_funpay_order()` → `register_funpay_refund()` покрыт тестом `test_reserve_then_refund_restores_reserved_assets` в `tests/test_funpay_orders.py`: проверяются точный резерв, запись журнала, восстановление reservation и переход заказа в `refunded`.

## Что подтверждено по текущему FunPay lifecycle

- повторное событие оплаты не должно создавать новую выдачу;
- резервирование журналируется до изменения кэша;
- Steam URL покупателя проверяется и привязывается к однозначному заказу;
- состояние `sending` сохраняется до Steam POST;
- после перезапуска `sending` переводится в `delivery_uncertain`;
- `delivery_uncertain` не должен автоматически повторять выдачу;
- `offer_sent` и `offer_pending_confirmation` защищены от повторной выдачи;
- возврат до начала выдачи восстанавливает резерв;
- возврат после начала/создания offer переводится на ручную проверку;
- `retry_required` требует нового ввода покупателя и сохраняет резерв;
- повреждение журнала теперь fail-closed.

По P0-05 подтверждено: отсутствие `tradeofferid` само по себе не является доказательством отказа Steam. При отсутствии явной ошибки результат классифицируется как `unknown`, что сохраняет fail-closed поведение и блокирует автоматический повтор.

Отдельная следующая область: P0 завершён. Переходим к P1 — торговое ядро и закупки.

## P2-06 — fail-closed предохранитель автоматизации

Статус: **ЗАВЕРШЕНО в расчётном объёме.** Добавлен единый read-only предохранитель, который разрешает продолжение только при полном наборе проверенных фактов и включает `пауза` при критических/неизвестных условиях. Модуль не выполняет операции и не меняет runtime-настройки автоматически.

Локальная проверка: 403 теста.

## P2-05 — локальная история рынка

Статус: **ЗАВЕРШЕНО в безопасном локальном объёме.** Добавлено атомарное JSON-хранилище снимков с ограничением размера, фильтрацией товара и fail-closed загрузкой повреждённых записей. История не выполняет сетевые запросы, закупки или изменение цен.

Локальная проверка: 395 тестов.

## P2-04 — read-only финансовая аналитика

Статус: **ЗАВЕРШЕНО в расчётном объёме.** Добавлен отчёт по подтверждённым записям: выручка, себестоимость, комиссии, прибыль, маржа, средний чек и эффективность поставщиков. При отсутствии явных финансовых полей суммы не восстанавливаются догадками, отчёт помечается неполным.

Локальная проверка: 392 теста.

## P2-03 — read-only анализ спроса

Статус: **ЗАВЕРШЕНО в расчётном объёме.** Добавлен анализ подтверждённых событий продаж: количество продаж, проданное количество, скорость в день, изменение относительно предыдущего периода и прогноз. Неподтверждённые/повреждённые события игнорируются; сетевые и торговые операции не выполняются.

Локальная проверка: 388 тестов.

## P2-02 — read-only расчёт пополнения склада

Статус: **ЗАВЕРШЕНО в расчётном/dry-run объёме.** Добавлен расчёт потребности до целевого остатка с проверкой настроенных порогов и бюджета. Ненастроенные пороги и недостаточный бюджет дают `остановить`; закупка, заказ и изменение склада не выполняются.

Локальная проверка: 384 теста.

## P2-01 — read-only предпросмотр ценообразования

Статус: **ЗАВЕРШЕНО в расчётном/dry-run объёме.** Добавлены режимы цены, минимальная маржа, минимальная рентабельная цена, нижняя/верхняя границы, ограничение резкого изменения, отсутствие рыночной цены и аварийная остановка. Модуль не изменяет цены на площадках и не выполняет сетевые операции.

Локальная проверка: 379 тестов.

## P1-07 — детерминированный контроль рисков

Статус: **ЗАВЕРШЕНО в read-only объёме.** Risk gate проверяет права, состояние, условия, готовность предпросмотра и ручное подтверждение, возвращает порядок пройденных проверок и безопасный следующий шаг. Реальная операция всегда остаётся заблокированной этим модулем; сетевые, финансовые и торговые действия не выполняются. Исправлено покрытие: тесты risk control теперь действительно собираются pytest.

Локальная проверка: 373 теста.

## P1-06 — read-only интерфейс внешних поставщиков

Статус: **ЗАВЕРШЕНО в read-only объёме.** Добавлен контракт каталога поставщика и безсетевой адаптер для тестов/будущих API-коннекторов. Контракт намеренно не содержит метода покупки или передачи товара на склад; дубликаты и принадлежность товара к поставщику проверяются fail-closed.

Локальная проверка: 365 тестов.

## P1-05 — безопасный dry-run закупки

Статус: **ЗАВЕРШЕНО в read-only/dry-run объёме.** `purchase_preview.py` формирует план без сетевых вызовов и побочных эффектов: фильтрует предложения по цене, количеству, продавцу, рейтингу, валюте, белому/чёрному списку, общему и дневному бюджету, а также проверяет минимальную прибыль. Статус успешного плана остаётся `dry_run` и требует ручного подтверждения; реальная покупка не выполняется.

Локальная проверка: 362 теста.

## P1-03 — read-only сканер рынка

Статус: **ЗАВЕРШЕНО в расчётном объёме.** `market_model.py` теперь предоставляет профиль рынка, доступную сумму количества, среднюю/минимальную/максимальную цену, источники, историю снимков, изменения минимальной цены и количества, а также безопасные оценки возможности закупки и позиции цены продажи. Модуль не выполняет сеть, покупки, продажи или изменения склада.

Локальная проверка: 356 тестов.

## P1-04 — read-only расчёт себестоимости и прибыли

Статус: **ЗАВЕРШЕНО в расчётном объёме.** `profit_model.py` предоставляет полную себестоимость, структурированный расчёт продажи (комиссия, выручка после комиссии, прибыль, маржа) и минимальную цену с целевой прибылью или маржой. Все суммы должны быть приведены вызывающим слоем к одной валюте; сетевые, финансовые и складские операции не выполняются.

Локальная проверка: 359 тестов.

## P1-01 — универсальная модель товара

Статус: **ЗАВЕРШЕНО. PR #95 смёржен.**

Добавлена минимальная независимая модель `Product`, не связанная с FunPay, Playerok, Steam или кодом выдачи.

Модель фиксирует поля P1-01:
- категория;
- товар;
- источник;
- идентификатор товара у источника;
- закупочная цена;
- цена продажи;
- валюта;
- остаток;
- способ выдачи;
- уровень риска.

Прибыль вычисляется как `sale_price - purchase_price` до комиссий, конвертации и дополнительных расходов. Эти расчёты относятся к следующим P1-этапам.

Добавлены точечные тесты валидации, нормализации денежных значений и расчёта прибыли. FunPay/Playerok/Steam delivery code не изменялись, реальные операции не выполнялись.

## P1-02 — склад

Статус: **ЗАВЕРШЕНО. PR #96, #97 и #98 смёржены.**

Добавлен минимальный универсальный `StockSnapshot` и адаптер существующего `inventory_cache`.

- `available_quantity` берётся из уже работающего `count_available_sets()`;
- `reserved_quantity` берётся из активных FunPay reservation записей;
- `sold_quantity` считается по сохранённым `completed` FunPay orders;
- добавлены `minimum_quantity`, `target_quantity`, `maximum_quantity` с проверкой порядка уровней;
- существующая Steam/FunPay логика резервирования и выбора товара не переписывалась;
- реальные Steam/FunPay операции не выполнялись.

CI PR #96:
- regression tests — success;
- compile Python — success;
- PowerShell syntax — success;
- Playerok SDK smoke — success.

Открытый вопрос P1-02 — определить безопасное правило и источник для `minimum_quantity`, `target_quantity`, `maximum_quantity`; значения нельзя подменять произвольными константами. Это отдельное решение и оно не подтверждает идентичность источника товара.

### P1-02 — идентификация товара

Статус: **ЗАВЕРШЕНО. PR #101 смёржен.**

- Добавлены `ProductIdentity` и `product_identity_from_config()` для разрешения только явно заданной связи товара с источником и `inventory_key`.
- Идентификаторы не выводятся из названий; отсутствие явного соответствия не создаёт товар.
- Активных runtime-записей продуктов в текущем окружении сейчас нет; каталог создаётся только явными админскими командами. Описанная в resolver форма конфигурации не подтверждает наличие реальных записей каталога.
- Для текущего Steam Community Inventory flow подтверждённого стабильного `source_product_id` нет. `assetid`, `classid`, `instanceid`, `appid`, `market_hash_name` и `name` нельзя назначать им без подтверждённого контракта.
- Официальный Steamworks `itemdefid` идентифицирует тип предмета в отдельном Steamworks Inventory API; его наличие и связь с текущим Community Inventory flow не подтверждены.
- Отсутствие `source_product_id` не является дефектом текущего `inventory_cache`. Не создавать фиктивные product IDs, не менять runtime cache и production-код.

## Playerok

Playerok сохраняется и не должен ломаться из-за изменений FunPay.

**Зафиксированное решение:** Playerok можно точечно изменять в рамках текущей работы над проектом без отдельного разрешения на сам факт изменения, если изменение обосновано задачей, минимально по объёму и проходит релевантные проверки. При изменении общего кода и FunPay-кода влияние на Playerok обязательно оценивается.

В `main` интегрированы проверенные срезы Playerok:
- `727dee1` — fail-closed при ошибке сохранения live-события: callback выполняется до подтверждения события;
- `342ece6` — fail-closed при ошибке стартовой сверки: listener не запускается при неполном recovery;
- `660272d` — restart/replay regression coverage, включая сохранение перехода `PAID → SENT` после перезапуска и игнорирование устаревшего `PAID`.

Фокусированные тесты Playerok после интеграции: 81 passed. Реальные Playerok-операции, продажи и выдача товара не выполнялись. Старые PR #83 и #85 закрыты как заменённые актуальными срезами.

Реальные Playerok-операции, продажи и выдача товара по-прежнему запрещены без отдельного разрешения.

## Безопасность

Без отдельного разрешения запрещены:
- реальные закупки;
- реальные продажи;
- автоматическая выдача;
- Steam Trade Offers;
- массовое изменение цен/лотов;
- финансовые операции;
- автоматический вывод денег;
- изменение секретов/авторизации;
- обход CAPTCHA/anti-bot/ограничений площадок.

Режимы работы:
1. только чтение;
2. dry run;
3. ручное подтверждение;
4. реальная работа — только после отдельного разрешения.

Секреты никогда не выводятся. При необходимости использовать только `***REDACTED***`.

## Документация

- `docs/PROJECT_CONTEXT.md` — постоянные правила и архитектурный контекст.
- `docs/CURRENT_STATE.md` — последнее подтверждённое текущее состояние.
- `docs/ROADMAP.md` — этапы и порядок работ.
- `docs/REFERENCE_EXTERNAL_PROJECTS.md` — внешние FunPay/Playerok источники, переданные пользователем.


## P1-07 — русский язык внутренних идентификаторов

Статус: **БАЗОВЫЙ СЛАЙС ЗАВЕРШЁН; PR #109 смёржен в `main`.**

Зафиксировано постоянное правило проекта: новые внутренние функции, классы, переменные, перечисления, поля моделей и тесты должны иметь русские названия. Существующие английские внутренние идентификаторы переводятся постепенно, отдельными безопасными срезами. Внешние библиотечные и API-имена не переводятся, если этого требует контракт интеграции.

В текущем срезе переведены внутренние идентификаторы слоя детерминированного контроля рисков и его тестов. Поведение risk gate не расширялось: реальные FunPay/Playerok/Steam операции не подключались, реальные операции не выполнялись.

PR #109: refactor: use Russian internal identifiers in risk control.

CI для commit 5082a34f5740f75ace76d253208e7c0e6493b209:
- Python checks #517 — SUCCESS;
- Python checks #736 — SUCCESS.

PR #109 смёржен. После него следующие изменения русских внутренних идентификаторов выполняются только отдельными безопасными срезами и не являются блокером для текущей FunPay/ASF работы.


## P1 — нормальная интеграция ASF

Статус: **ПЕРВЫЙ БЕЗОПАСНЫЙ СРЕЗ ЗАВЕРШЁН; PR #114 смёржен в `main`.**

Принято решение сохранить ArchiSteamFarm и сделать его нормальным отдельным адаптером, а не разрозненным HTTP-вызовом внутри `bot.py`.

Сделано:
- добавлен `steam_asf.py` с русскими внутренними идентификаторами;
- централизован IPC-вызов ASF;
- поддержан локальный адрес IPC по умолчанию `127.0.0.1:1242`;
- добавлена поддержка `ASF_IPC_URL`;
- добавлена поддержка `ASF_IPC_PASSWORD` через заголовок `Authentication`, без вывода пароля;
- вынесены команды `status`, `2fa`, `2faok` в адаптер;
- существующая логика Steam/FunPay продолжает использовать ASF, но через единый слой;
- добавлены focused-тесты IPC-адаптера;
- добавлена документация `docs/ASF_INTEGRATION.md`;
- добавлена read-only команда `/asf_status` для администратора.

Безопасность:
- реальные Trade Offers не включались;
- реальные продажи и выдача не выполнялись;
- ASF IPC не открывался наружу;
- секреты не добавлялись в репозиторий.

Следующий минимальный шаг P1:
- зафиксировать точную совместимую версию ASF перед проектированием read-only Inventory adapter;
- официальный ASF Inventory GET endpoint оценён; текущий прямой inventory/Trade путь остаётся без изменений, так как ASF response contract и версия установленного runtime не закреплены в репозитории;
- команды ASF `loot`/`transfer` являются передачей предметов и не используются как read-only диагностика;
- не переносить текущую безопасную цепочку в ASF без version-specific fixtures и подтверждения надёжности.

Дополнение после PR `57e6722`: добавлена read-only проверка конкретного ASF-бота `status <bot>` с валидацией имени; она не запускает ASF и не изменяет его состояние.
- Read-only мониторинг Playerok inbox показывает количества готовых, отложенных, обрабатываемых и отправленных на ручную проверку событий. Диагностика не открывает SQLite-файл и не запускает миграции: счётчики доступны только если runtime уже открыл store; иначе отображается «не подключена». Запрос агрегатный, фильтруется по namespace и не раскрывает ID или payload.
- Проверка мониторинга очереди: 117 профильных тестов прошли; включая временный SQLite inbox и Telegram статусный маршрут. Runtime база не открывалась и не изменялась. CI будет зафиксирован после запуска на коммите.
