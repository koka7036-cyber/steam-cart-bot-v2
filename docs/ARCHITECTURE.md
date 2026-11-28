# Архитектура Steam Cart Bot v2

## Точки входа

- `bot.py` — Telegram polling, административные маршруты и сборка runtime-компонентов.
- `start.bat` / `run_bot.ps1` — Windows launcher и удержание процесса.
- `watchdog_runner.py` — одноразовая проверка heartbeat и ограниченный restart.
- `update_bot.ps1` — проверка GitHub SHA, backup, integrity-check, установка и restart.
- `runtime/health_service.py` — периодическая запись heartbeat; сервис получает revision через callback и не содержит бизнес-логики.
- `runtime/update_service.py` — чистый разбор результата updater и безопасный текст подтверждения обновления.
- `services/steam_account_service.py` — валидация и выбор профиля Steam/ASF без секретов.
- `services/steam_offer_service.py` — чистые правила строгой сверки accepted offer.
- `services/funpay_order_service.py` — безопасное форматирование карточки заказа для Telegram.
- `services/funpay_service.py` — совместимая доменная граница парсеров, ledger helpers и read-only диагностики FunPay.
- `services/steam_service.py` — совместимая доменная граница inventory helpers и строгой read-only сверки Steam offers.

Watchdog при `--notify` отправляет сообщение только при stale/pause/restart-состоянии
в `admin_id` из локального ledger; актуальный heartbeat не создаёт уведомлений.

## Доменные контуры

- FunPay: `funpay_orders.py`, `funpay_risk.py`, `order_parser.py`.
- Playerok: `playerok_monitor.py`, `playerok_orders.py`.
- Steam/ASF: `steam_inventory.py`, `steam_asf.py`, `runtime_paths.py`.
- Каталог и аналитика: `product_catalog.py`, `pricing_model.py`, `profit_model.py`, `sales_analytics.py`.
- Preview-only функции: `purchase_preview.py`, `supplier_preview.py`, `market_preview.py`, `financial_preview.py`.

## Границы безопасности

- Ledger и резервирование являются источником истины для повторной обработки заказа.
- Неопределённый результат Steam-операции должен завершаться `unknown`/manual review, а не повторной выдачей.
- Read-only и preview-команды не должны изменять внешний склад, лоты, оплату или выдачу.
- Runtime-файлы, credentials, Steam-сессии и журналы исключены из Git.

## Технический долг

`bot.py` остаётся крупным orchestration-модулем. Разделение Telegram handlers, доменных сервисов и runtime-контроля следует выполнять постепенно, начиная с новых изменений и сохраняя существующие публичные маршруты.

Первые безопасные срезы уже вынесены: `HeartbeatService`, updater helpers, Steam account, Steam offer и FunPay order services содержат чистую логику без сетевых торговых действий. Совместимые фасады и существующие callbacks сохранены. Критические FunPay/Steam audit-события содержат `order_id` и автоматически создаваемый `correlation_id`.
