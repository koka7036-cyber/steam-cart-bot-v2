# Архитектура Steam Cart Bot v2

## Точки входа

- `bot.py` — Telegram polling, административные маршруты и сборка runtime-компонентов.
- `start.bat` / `run_bot.ps1` — Windows launcher и удержание процесса.
- `watchdog_runner.py` — одноразовая проверка heartbeat и ограниченный restart.
- `update_bot.ps1` — проверка GitHub SHA, backup, integrity-check, установка и restart.
- `runtime/health_service.py` — периодическая запись heartbeat; сервис получает revision через callback и не содержит бизнес-логики.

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

Первый runtime-срез уже вынесен: `HeartbeatService` заменяет локальный worker в `bot.py`, сохраняя прежний интервал, формат heartbeat и fail-safe логирование.
