# Текущее состояние проекта

Обновлено: 2026-12-02. Описание относится к рабочей ветке `playerok-autonomous-development`, Draft PR #176. Последний кодовый коммит: `74bd2e62a8e6ffda1502e0d8e95429bd82dd04bf`.

## Итог

Steam Cart Bot 3.0 **не готов**. Ветка содержит набор действующих компонентов Steam Cart Bot v2 и отдельные улучшения безопасного read-only мониторинга Playerok. Общий торговый движок, единый склад FunPay/Playerok и целевые веб-/плагин-/поставщик-интерфейсы ещё не реализованы.

Production-операции не выполнялись. Автовыдача, реальные заказы, изменения цен, закупки и Steam Trade Offers не запускались.

## Что подтверждено кодом

- Существующие FunPay-обработчики, ledger заказов, Telegram-команды и процесс доставки сохранены.
- Есть учёт нескольких Steam-аккаунтов, получение/кэширование инвентаря, журнал операций освобождения активов и сверка неопределённых выдач.
- Playerok использует отдельный ledger с durable inbox/outbox, дедупликацией, ограничениями размера и межпроцессными блокировками.
- Playerok listener имеет управляемую остановку и повторное подключение; периодическая сверка ограничена 120 сделками за проход и сообщает о неполноте.
- Есть блокировка общего runtime-каталога, offline-диагностика, проверка и создание backup, production preflight, миграция администратора и проверки целостности обновления.
- Автоматический проверяемый backup runtime-данных (включая Playerok ledger) создаётся при запуске и затем раз в 6 часов; папка копий находится вне runtime и не очищается автоматически.
- Telegram содержит существующие панели управления. Отдельных Web Dashboard, общего Internal API, Plugin SDK и Supplier SDK в текущем дереве нет.

Подробная карта модулей: [Архитектура](ARCHITECTURE.md). Приоритеты и незакрытые этапы: [Дорожная карта](ROADMAP.md).

## Проверки Playerok PR #176

- Локальный целевой набор на Python 3.12 для заказов, уведомлений, монитора, inbox и production preflight: **284 passed**.
- Ранее полный локальный и GitHub regression выявил шесть ошибок изоляции AST-тестов в `tests/test_delivery_lifecycle.py` и `tests/test_telegram_admin_bootstrap.py`: отсутствовали безопасные тестовые зависимости `load_verified_inventory_cache`, `reservation_matches_cache` и `build_admin_start_text`.
- В `74bd2e6` тестовые namespace дополнены этими stubs; production-код не менялся. Затронутый профиль: **33 passed**; полный локальный набор Python 3.12: **771 passed**; `git diff --check` прошёл.
- GitHub Actions run [46760087222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46760087222) относится к предыдущему SHA и остаётся историческим красным прогоном (**763 passed, 6 failed, 2 skipped**). Для текущего HEAD `666a92c` run [46772152800](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46772152800) прошёл regression, PowerShell syntax и Playerok SDK smoke.
- Синтетические проверки Playerok не создают реальные заказы и не подключают Steam для передачи.

## Автоматические резервные копии

- Добавлен snapshot runtime при старте и с интервалом 6 часов; `playerok_orders.json` включён в manifest версии 2.
- Проверка manifest версии 1 сохранена, поэтому прежние backup по-прежнему проверяются.
- Полная регрессия после изменения: **777 passed**. GitHub Actions для коммита `4167d8b` завершился успешно ([run 46775518256](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46775518256)); локальная PowerShell-проверка deployment script и Python compileall прошли.
- Старые снимки не удаляются, backup не шифруются. Автоматическое восстановление не выполняется.
- Реальная папка данных не читалась; тесты используют только временные синтетические данные.

## Публикация

- Рабочая ветка: `playerok-autonomous-development`.
- Draft PR: [#176](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/176), базовая ветка `codex/luna-review-2026-11-27`.
- Последний кодовый коммит: `74bd2e62a8e6ffda1502e0d8e95429bd82dd04bf`.
- PR открыт, не объединён. `main` не изменялась этим PR.

## Критические пробелы до готовности 3.0

1. Нет единой транзакционной модели заказов и общего конкурентно-защищённого склада обеих площадок.
2. Playerok остаётся read-only; marketplace adapters не подключены к общему ядру.
3. Steam/ASF не выделен в полностью отдельный adapter с независимым fake transport.
4. Локальный полный regression проходит; GitHub Actions нового SHA ещё должен завершиться.
5. Нет Web Dashboard, общего API, Plugin SDK, Supplier SDK, fake-магазина полного цикла и восстановления backup в регулярном CI.
6. Не подтверждена полнота пагинации Playerok при более чем 120 открытых сделках.
7. Требуются отдельные документы развёртывания, безопасности, recovery, SDK и анализа сторонних референсов.
