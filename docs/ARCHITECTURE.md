# Архитектура Steam Cart Bot v2

## Точки входа

- `bot.py` — Telegram polling, административные маршруты и сборка runtime-компонентов.
- `start.bat` / `run_bot.ps1` — Windows launcher и удержание процесса.
- `watchdog_runner.py` — одноразовая проверка heartbeat и ограниченный restart.
- `update_bot.ps1` — проверка GitHub SHA, backup, integrity-check, установка и restart. Во время замены файлов держит `.bot_update_recovery_required`; launcher и watchdog блокируют автозапуск, если обновление прервано или rollback не завершён. Снять marker можно только после ручной проверки/восстановления файлов из `backups/`.
- Updater backup covers deployment files only. `runtime_backup.py` separately provides a manual encrypted offline backup and restore for runtime data; it is not integrated with the updater or automated workflows. No live runtime backup or restore has been performed as part of verification; see `docs/RUNTIME_BACKUP_RESTORE.md` for safe use and limits.
- `runtime/health_service.py` — периодическая запись heartbeat; сервис получает revision через callback и не содержит бизнес-логики.
- `runtime/process_guards.py` — POSIX file locks для singleton/deployment guard в `bot.py`; Windows сохраняет named mutex. Linux startup/lock acceptance и updater/watchdog для VPS пока не проверены и не считаются готовыми.
- `runtime/update_service.py` — чистый разбор результата updater и безопасный текст подтверждения обновления.
- `web_dashboard.py` и `system_status.py` — локальная read-only панель и общий снимок статуса; GET API требует Bearer-токен, не импортирует `bot.py` и не открывает изменяющие маршруты.
- `services/steam_account_service.py` — валидация и выбор профиля Steam/ASF без секретов.
- `services/steam_offer_service.py` — чистые правила строгой сверки accepted offer.
- `services/steam_trade_transport.py` — HTTP-граница Steam Trade с фиксированным endpoint и ровно одним POST через внедряемый callable. Проверки заказа, получателя и резерва остаются в `bot.py` до вызова; повтор запроса и журналирование параметров транспортом не выполняются.
- `services/steam_trade_response.py` — чистая fail-closed классификация HTTP/JSON результата создания Trade Offer. `bot.py` сохраняет сетевую обработку и ASF confirmation; недостоверный исход не запускает повторный POST.
- `services/trading_core.py` — общие неизменяемые контракты заказа, резерва, выдачи, события и интерфейсы хранилища/очереди. Существующие platform ledger остаются источником истины; интеграция выполняется отдельными совместимыми срезами.
- `services/sqlite_task_queue.py` — реализация `ОчередьЗадач` поверх durable inbox SQLite: source namespace, идемпотентная постановка, lease claim с fencing token, продление, завершение, отложенный retry, ручная проверка, recovery только истёкших задач и read-only агрегатная сводка состояний. Сводка не возвращает идентификаторы событий/заказов или payload. Очередь не запускает обработчики и не выполняет торговые side effects.
- `services/marketplace_order_adapter.py` — чистые read-only проекции FunPay/Playerok ledger в общую модель заказа; Playerok resolver требует точный уникальный listing ID из каталога.
- `services/playerok_event_adapter.py` — переводчик callback Playerok в минимальное inbox-событие с детерминированным ID; payload, чат, название товара и trade URL не переносятся.
- `services/playerok_inbox_consumer.py` — сверка receipt с legacy ledger и точной mapping каталога; перед завершением receipt сохраняет normalized order snapshot через CAS. Snapshot не создаёт operational order, не резервирует склад и не запускает выдачу.
- `services/playerok_inbox_worker.py` — управляемый периодический drain Playerok inbox (пакет до 10 событий, интервал 15 секунд); запускается при настроенном Playerok или уже существующей БД ядра, а ошибки логирует без текста потенциально чувствительного исключения. Он не создаёт operational-заказы, резервы или выдачи.
- `services/sqlite_trading_store.py` — SQLite-хранилище общего ядра с транзакционным складом, резервами, inbox событий, CAS-снимками внешних заказов, аудитом, миграциями и проверкой целостности. Playerok monitor лениво создаёт `trading_core.sqlite3` рядом с runtime данными и пишет туда normalized inbox event после legacy ledger. Это не миграция ledger и не подключение общего склада к live-заказам.
- `services/supplier_inventory.py` — принимает только проверенный ответ со статусом `delivered`, точный supplier product mapping и нормализованные складские единицы; общий склад атомарно регистрирует пакет и блокирует повторную привязку заказа. Модуль не вызывается runtime и не разбирает сырой `delivery_data`.
- `supplier_littlefox_http.py` — изолированный LittleFox POST/GET клиент с durable journal, rate gate и fencing lease. Он не подключён к Telegram/runtime; POST закупки выключен по умолчанию. Явное включение флага и вызов `создать` с рабочим ключом списывает баланс поставщика, поэтому закупки без отдельного разрешения запрещены.
- `services/funpay_order_service.py` — безопасное форматирование карточки заказа и read-only панели FunPay для Telegram.
- `services/funpay_service.py` — совместимая доменная граница парсеров, ledger helpers и read-only диагностики FunPay.
- `services/steam_service.py` — совместимая доменная граница inventory helpers и строгой read-only сверки Steam offers.

Watchdog при `--notify` отправляет сообщение только при stale/pause/restart-состоянии
в `admin_id` из локального ledger; актуальный heartbeat не создаёт уведомлений.

## Доменные контуры

- FunPay: `funpay_orders.py`, `funpay_risk.py`, `order_parser.py`.
- Playerok: `playerok_monitor.py`, `playerok_orders.py`.
- Steam/ASF: `steam_inventory.py`, `steam_asf.py`, `services/steam_trade_transport.py`, `services/steam_trade_response.py`, `runtime_paths.py`.
- Каталог и аналитика: `product_catalog.py`, `pricing_model.py`, `profit_model.py`, `sales_analytics.py`.
- Preview-only функции: `purchase_preview.py`, `supplier_preview.py`, `market_preview.py`, `financial_preview.py`.

## Общее торговое ядро

Playerok callback сначала сохраняется в существующий JSON ledger, затем безопасный relay записывает в SQLite inbox только источник, хеш события, тип/статус, idempotency key и deal ID. Chat-only callbacks без сделки и типы/статусы за пределами явного allowlist отбрасываются из core inbox. Playerok consumer забирает только receipts с source `Playerok`, сверяет текущую запись ledger и точную binding каталога, CAS-сохраняя отдельный normalized snapshot и завершая receipt после успешной записи. При конфликте CAS receipt откладывается; повтор сохранённого состояния безопасен. Operational order, склад, резерв и выдача не меняются. Повтор callback идемпотентен. Если запись SQLite не удалась после успешной записи JSON, callback возвращает failure и уведомляет администратора; автоматической выдачи/резервирования нет. `/playerok_core_preview deal_id` отдельно показывает read-only разрешение записи через точную привязку каталога. Файл SQLite входит в локальную зашифрованную ручную runtime backup как обычный файл и игнорируется Git; live backup consistency и восстановление operational базы ещё не проверялись.

`services/trading_core.py` задаёт нормализованные контракты поверх существующих FunPay и Playerok ledger. Доменная модель требует ключ идемпотентности для заказов, выдачи и событий, уникальные идентификаторы единиц в резерве и отдельные состояния `unknown`/ручной проверки. `services/sqlite_trading_store.py` реализует протокол менеджера резерва и атомарно записывает заказ, резерв и связь со складскими единицами; повтор события возвращает прежний резерв, а конфликт идентичности блокируется. Схема v2 добавляет единственную долговечную попытку выдачи на заказ: перед внешним вызовом создаётся intent `sending`, повтор события получает сохранённую попытку без права повторить вызов. Подтверждённая выдача атомарно потребляет резерв; неизвестный/ошибочный результат блокирует товар на ручную проверку. После перезапуска незавершённый intent переводится в `unknown`, автоматической повторной выдачи нет. Схема v3 добавляет durable inbox для нормализованных событий с source-scoped ID, дедупликацией и FIFO claim. Схема v5 добавляет token владельца и срок lease: claim выдаётся на 60 секунд (настраиваемый TTL до 3600 секунд), token уникален для каждого claim; продлить lease или изменить статус можно только с действующим token до истечения срока. Схема v6 добавляет `available_at`; отложенные задачи не доступны до срока повтора, очередь использует настраиваемый экспоненциальный backoff с верхним пределом (по умолчанию 1–300 секунд). Восстановление истёкшего claim сохраняет fencing и не запускает выдачу автоматически. v4 claims без fencing при миграции переотправляются и записываются в аудит. Сохраняются только нормализованные поля, raw payload не записывается. Schema v4 хранит CAS-снимок внешнего заказа отдельно от operational `orders`; только явные допустимые переходы увеличивают ревизию, устаревшее/недопустимое состояние не перезаписывает snapshot. Резервирование разрешено только для оплаченного заказа. Освободить резерв можно только после подтверждённой отмены/возврата и только до регистрации intent выдачи; затем требуется сверка. Резерв создаётся только через владельца складского ядра; площадка не получает прямого метода списания.

Новая схема создаётся транзакционными миграциями до `PRAGMA user_version = 8`; v1–v3 переходят на текущую схему без изменения существующих заказов, резервов и склада; v4 добавляет отдельную таблицу snapshot-заказов; v5 — fencing lease для inbox; v6 — долговечный график повторов; v7 — журнал уникального импорта подтверждённых поставок, связь единиц с заказом и digest набора; v8 — AES-GCM ciphertext содержимого, внешний key ID и keyed HMAC метаданные с атомарным импортом в склад. Секреты не хранятся открытым текстом. Точный повтор секретной партии идемпотентен только с доступной версией ключа; для восстановления/ротации старые ключи должны оставаться во внешнем keyring. Доступ к plaintext выдаёт отдельный фасад после callback авторизации: SQLite атомарно позволяет раскрыть содержимое только один раз для активного durable intent `sending`. Второе чтение и повторное раскрытие после сбоя требуют ручной сверки; попытки аудируются без содержимого. Неизвестная будущая версия блокирует запуск, а частично применённая миграция откатывается. Проверка целостности сверяет SQLite, внешние ключи, связи резерва со складом, состав подтверждённых поставок и согласованность результата выдачи. Inbox событий не хранит произвольные payload; обработчики по-прежнему должны валидировать источник события и загрузить нормализованные данные заказа. После restart прерванные выдачи переводятся в manual review/unknown, а только истёкшие inbox claims возвращаются в очередь. Несколько процессов могут независимо забирать события из одного локального SQLite файла: BEGIN IMMEDIATE сериализует claim, а fencing token блокирует поздний ACK/defer старого владельца. `SQLiteОчередьЗадач` повторно использует этот механизм как durable queue без отдельной таблицы и без исполнения задач; defer назначает экспоненциальную задержку из номера попытки с настраиваемым пределом. Межузловое использование, clock skew и SQLite на сетевой файловой системе не проверялись; не следует считать это готовым multi-host deployment. Перед миграцией v5→v6 все старые writers v5 должны быть остановлены, поскольку они не учитывают `available_at`. Recovery незавершённых Steam delivery intent по-прежнему требует singleton владельца после подтверждённой остановки прежнего worker. Полноценная шина pub/sub и production worker не подключены. `tests/fakes/local_shop.py` предоставляет тестовые события и выдачу без сети, но использует настоящее изолированное ядро SQLite. Runtime JSON-ledger не мигрировались, новые хранилища не объединены и не подключены к production обработчикам.

База хранит только непрозрачные идентификаторы единиц склада. В неё нельзя передавать содержимое цифровых ключей, Steam-секреты, токены или cookies. `runtime_backup.py` может включить остановленный файл SQLite в зашифрованную копию runtime-каталога; create/verify/restore путь проверен на disposable базе. Production-backup, автоматическое расписание, ACL и переключение на восстановленную базу не выполнялись.

`services/marketplace_order_adapter.py` проецирует отдельные уже загруженные записи FunPay и Playerok. Вызвавший код обязан передать явно подтверждённый `товар_id`; без него заказ не создаётся. Имя покупателя, текст заказа, количество, название лота и резервные asset ID не используются как замена идентичности товара. Неизвестный/повреждённый статус становится `manual_review`; нестабильный ID или некорректное количество отклоняются. Проекции неизменяемы и не записываются обратно в платформенные ledger.

## Границы безопасности

- Ledger и резервирование являются источником истины для повторной обработки заказа.
- Для FunPay перед Steam POST обязателен независимо установленный `expected_steam_partner_id`; partner из buyer Trade URL используется как адрес доставки и не служит подтверждением получателя. Проверка повторяется внутри `send_trade_offer()` непосредственно перед Steam POST. Несовпадение блокирует отправку и сохраняет заказ/резерв для ручной проверки. Автовыдача без expected ID не разрешается.
- Завершение и восстановление принятого offer требуют сохранённого pre-send recipient evidence, совпадения expected/фактического Steam ID и точного состава зарезервированных asset ID. Нет доказательства или сведения расходятся — заказ остаётся в manual review, повторный Steam POST запрещён.
- Неопределённый результат Steam-операции должен завершаться `unknown`/manual review, а не повторной выдачей.
- Read-only и preview-команды не должны изменять внешний склад, лоты, оплату или выдачу.
- Runtime-файлы, credentials, Steam-сессии и журналы исключены из Git.

## Технический долг

`bot.py` остаётся крупным orchestration-модулем. Разделение Telegram handlers, доменных сервисов и runtime-контроля следует выполнять постепенно, начиная с новых изменений и сохраняя существующие публичные маршруты.

Первые безопасные срезы уже вынесены: `HeartbeatService`, updater helpers, Steam account, Steam offer и FunPay order services содержат чистую логику без сетевых торговых действий. Совместимые фасады и существующие callbacks сохранены. Критические FunPay/Steam audit-события содержат `order_id` и автоматически создаваемый `correlation_id`.

## Карта структуры и read-only аудит — 2026-12-01

Статический обзор выполнен на интеграционном SHA `71e8530`. AST-проверка 89 исходных Python-модулей без каталога `tests/` нашла 138 связей локальных импортов и 0 циклов; динамическая загрузка и runtime-поведение этим способом не доказываются. Приложение, watchdog, updater, внешние API и рабочие данные во время аудита не запускались и не читались.

```mermaid
flowchart LR
    start["start.bat"] --> runner["run_bot.ps1"] --> bot["bot.py: оркестрация"]
    bot --> legacy["FunPay / Playerok JSON и Steam"]
    bot --> services["services/: адаптеры и контракты ядра"]
    bot --> relay["Playerok inbox"] --> consumer["read-only consumer"] --> snapshot["SQLite CAS-снимок заказа"]
    watchdog["watchdog_runner.py"] --> heartbeat["heartbeat и ограниченный restart"]
    dashboard["web_dashboard.py"] --> status["system_status.py"]
    bot -. "передаёт read-only callback" .-> dashboard
```

- Windows runtime проходит через `start.bat:83` → `run_bot.ps1:54` → `bot.py:7650`. Последний модуль собирает Telegram polling, FunPay worker, опциональный Playerok monitor, Steam/ASF маршруты, heartbeat и веб-панель. `watchdog_runner.py:114,205`, `runtime_backup.py:539` и `scripts/audit_legacy_migration.py:25` — отдельные команды/процессы.
- Корневые модули содержат текущие платформенные JSON-ledger и доменные модели/предпросмотры; `services/` содержит адаптеры, общие контракты и изолированное SQLite-ядро; `runtime/` — health/update/process helpers; `tests/fakes/` — синтетические сценарии. Общий SQLite-склад не подключён к FunPay/Steam runtime и не заменяет их legacy-ledger.
- Веб-панель получает статус через предоставленный callback (`bot.py:7683–7687`, `web_dashboard.py:13–14,151`); она не импортирует `bot.py` и не открывает изменяющие маршруты.

### Подтверждённые риски и границы

| Приоритет | Наблюдение | Доказательства и практическое влияние |
|---|---|---|
| Высокий | `bot.py` остаётся крупной точкой оркестрации с прямыми зависимостями от 53 локальных модулей. | Области FunPay, Steam, Telegram и запусков находятся в `bot.py:719,2669,3600,7650`. Это повышает стоимость изолированной проверки и риск сцепления новых изменений; постепенное выделение сервисов уже описано выше. |
| Высокий | Импорт `bot.py` имеет эффекты и требует Telegram-токен. | На уровне импорта вызываются `resolve_runtime_paths()` (`bot.py:55`, `runtime_paths.py:17–22`), проверяется `TG_TOKEN` и создаётся `TeleBot` (`bot.py:131–137`), настраивается файловый логгер (`bot.py:227–239`). Polling при этом ещё не запускается. Прямой импорт для диагностики может создать каталог/лог и изменить глобальный logger. |
| Высокий | Каталог данных не является самостоятельной границей изоляции копий. | Без `CARDBOT_DATA_DIR` состояние хранится рядом с кодом; относительный заданный путь разрешается от текущего рабочего каталога (`runtime_paths.py:17–22`). `run_bot.ps1:20–54` берёт Telegram/Steam/Playerok-настройки из Windows User environment, а `install_autostart.ps1:7–8,22,28` использует общие имена задач с `-Force`; mutex `Local\CardBotBotSingleInstance` фиксирован (`run_bot.ps1:2`). Разные папки могут всё ещё использовать одну учётную среду или переназначить задачи автозапуска. |
| Высокий | Запуск launcher из произвольной рабочей копии не является read-only проверкой. | `start.bat:21–24` вызывает updater; `update_bot.ps1:10–12` направлен на GitHub `main` и разворачивает файлы в каталог своего скрипта после проверок безопасности. `repair_updater.bat:12` жёстко указывает `C:\CardBot_repo` и `C:\CardBot`. Не запускать эти сценарии из worktree для диагностики или тестов. |
| Высокий | Обработка Playerok inbox зависит от поступления callback, отдельный постоянный consumer не запущен. | `bot.py:3774–3835` сначала сохраняет JSON, затем пишет SQLite inbox и синхронно обрабатывает максимум одно событие; `_process_playerok_core_inbox` вызывается только из обработчика события (`bot.py:3902–3924`). Ошибка между двумя сохранениями может оставить событие только в JSON, а отложенный SQLite receipt может ждать нового callback. Legacy-ledger остаётся источником истины; автоматической выдачи consumer не выполняет. |
| Средний | Startup recovery Playerok может не обновить read-only SQLite snapshot для terminal-сделок. | Начальная сверка открытых PAID/PENDING сделок публикует `INITIAL_SYNC` в inbox; consumer сохраняет только CAS snapshot. `playerok_monitor.py:244–270` отдельно меняет legacy запись при восстановлении terminal-статуса, а startup listing запрашивает только PAID/PENDING (`playerok_monitor.py:275–287`); отдельное событие в core inbox для такого terminal-перехода не гарантируется. Legacy order/stock этим не заменяются. |
| Средний | Две операции импорта поставок поддерживают общие таблицы разными методами. | Обычная нормализованная партия (`services/supplier_inventory.py:10–42`) и защищённый decoder/vault (`services/supplier_delivery_vault.py:170–240`) проходят разные ветви `sqlite_trading_store.py:700–885`. Защищённая ветвь намеренно шифрует материал, но общие проверки/идемпотентность нужно удерживать контрактными тестами, чтобы поведение не разошлось. Ни один путь не подключён к runtime. |
| Средний | Окружения установки и CI используют разные уровни фиксации версий. | `setup_windows.ps1:35–38` ставит незакреплённые версии из `requirements.txt`; CI устанавливает `requirements-lock.txt` (`.github/workflows/python-checks.yml:26–27,63`). Это даёт разные воспроизводимость и риск зависимого от даты поведения при установке. |
| Низкий | В инструкции FunPay указано имя каталога данных с опечаткой. | `docs/CONNECT_FUNPAY_RU.md:55` пишет `CARD_BOT_DATA_DIR`, тогда как код читает `CARDBOT_DATA_DIR` (`bot.py:55`). Пользователь может сохранить конфигурацию не в том каталоге, который ожидает код. |

Linux/VPS/Azure не считаются принятым deployment (`docs/DEPLOYMENT.md:5`). Выявленные gaps оформлять отдельными задачами; этот аудит не меняет runtime, credentials, updater, scheduled tasks, заказы, склад или конфигурацию продаж.
