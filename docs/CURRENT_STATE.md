# Текущее состояние проекта

Обновлено: 2026-12-02. Описание относится к рабочей ветке `playerok-autonomous-development`, Draft PR #176, кодовый HEAD `1744bf217da98a42d1b0ecbe7156491f3ec720c3`.

## Итог

Steam Cart Bot 3.0 **не готов**. Ветка содержит набор действующих компонентов Steam Cart Bot v2 и отдельные улучшения безопасного read-only мониторинга Playerok. Общий торговый движок, единый склад FunPay/Playerok и целевые веб-/плагин-/поставщик-интерфейсы ещё не реализованы.

Production-операции не выполнялись. Автовыдача, реальные заказы, изменения цен, закупки и Steam Trade Offers не запускались.

## Что подтверждено кодом

- Существующие FunPay-обработчики, ledger заказов, Telegram-команды и процесс доставки сохранены.
- Есть учёт нескольких Steam-аккаунтов, получение/кэширование инвентаря, журнал операций освобождения активов и сверка неопределённых выдач.
- Playerok использует отдельный ledger с durable inbox/outbox, дедупликацией, ограничениями размера и межпроцессными блокировками.
- Playerok listener имеет управляемую остановку и повторное подключение; периодическая сверка ограничена 120 сделками за проход и сообщает о неполноте.
- Есть блокировка общего runtime-каталога, offline-диагностика, проверка и создание backup, production preflight, миграция администратора и проверки целостности обновления.
- Telegram содержит существующие панели управления. Отдельных Web Dashboard, общего Internal API, Plugin SDK и Supplier SDK в текущем дереве нет.

Подробная карта модулей: [Архитектура](ARCHITECTURE.md). Приоритеты и незакрытые этапы: [Дорожная карта](ROADMAP.md).

## Проверки Playerok PR #176

- Локальный целевой набор на Python 3.12 для заказов, уведомлений, монитора, inbox и production preflight: **284 passed**.
- Локальный полный набор: **765 passed, 6 failed, 2 warnings**. Шесть известных падений — четыре проверки в `tests/test_delivery_lifecycle.py` и две в `tests/test_telegram_admin_bootstrap.py`; они требуют тестовых имён `load_verified_inventory_cache` / `build_admin_start_text` в AST-fixture. Эти участки не менялись в Playerok-ветке.
- GitHub Actions run [46760087222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46760087222) для SHA `1744bf217da98a42d1b0ecbe7156491f3ec720c3`: compile, Playerok SDK smoke и PowerShell syntax прошли; regression — **763 passed, 6 failed, 2 skipped**. Падения те же шесть вне Playerok-изменений.
- Синтетические проверки Playerok не создают реальные заказы и не подключают Steam для передачи.

## Публикация

- Рабочая ветка: `playerok-autonomous-development`.
- Draft PR: [#176](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/176), базовая ветка `codex/luna-review-2026-11-27`.
- Кодовый коммит: `1744bf217da98a42d1b0ecbe7156491f3ec720c3`.
- PR открыт, не объединён. `main` не изменялась этим PR.

## Критические пробелы до готовности 3.0

1. Нет единой транзакционной модели заказов и общего конкурентно-защищённого склада обеих площадок.
2. Playerok остаётся read-only; marketplace adapters не подключены к общему ядру.
3. Steam/ASF не выделен в полностью отдельный adapter с независимым fake transport.
4. Полный regression workflow красный из-за шести известных падений; PR не готов к слиянию.
5. Нет Web Dashboard, общего API, Plugin SDK, Supplier SDK, fake-магазина полного цикла и восстановления backup в регулярном CI.
6. Не подтверждена полнота пагинации Playerok при более чем 120 открытых сделках.
7. Требуются отдельные документы развёртывания, безопасности, recovery, SDK и анализа сторонних референсов.
