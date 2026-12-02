# Текущее состояние проекта

Обновлено: 2026-12-02. Описание относится к рабочей ветке `playerok-autonomous-development`, Draft PR #176. Последний кодовый коммит: `416b94a4cfc752f40004d6a4348af48e56ff0449`.

## Контракт установленного Playerok SDK — 2026-12-02

Проверен именно закреплённый в `requirements-playerok.txt` `PyPlayerokAPI==1.1.5` (проект [`kekch127/PyPlayerokAPI`, тег `00da342`](https://github.com/kekch127/PyPlayerokAPI/tree/00da3420d86c00ec46d570ed6a8b77c8834a5a42)), а не одноимённая библиотека из внешнего списка ссылок. [`get_deals()`](https://github.com/kekch127/PyPlayerokAPI/blob/00da3420d86c00ec46d570ed6a8b77c8834a5a42/PyPlayerokAPI/account/deals.py) принимает cursor `after_cursor` и документирует максимум 24 сделки на страницу; [`ItemDealList`](https://github.com/kekch127/PyPlayerokAPI/blob/00da3420d86c00ec46d570ed6a8b77c8834a5a42/PyPlayerokAPI/models/item.py) содержит `deals`, `page_info` и `total_count` с JSON alias `totalCount`. CI SDK smoke проверяет эти поля и дефолтный размер страницы без сетевых вызовов. Тот же smoke на временной установке exact package прошёл; профиль Playerok/preflight — **284 passed**. GitHub Actions run [46826103730](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46826103730) для `416b94a` прошёл тесты, PowerShell syntax и Playerok SDK smoke. Пять страниц/120 сделок за проход остаются жёстким пределом, после которого сверка сообщает `SyncPageLimitReached`; увеличивать его нельзя без оценки лимитов платформы и нагрузки. В исходном репозитории пакета нет файла `LICENSE`, хотя [PyPI wheel metadata](https://pypi.org/project/PyPlayerokAPI/1.1.5/) помечает лицензионный classifier MIT; сторонний код не копировался, закреплённая зависимость не менялась.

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
- Ранее полный локальный и GitHub regression выявил шесть ошибок изоляции AST-тестов в `tests/test_delivery_lifecycle.py` и `tests/test_telegram_admin_bootstrap.py`: отсутствовали безопасные тестовые зависимости `load_verified_inventory_cache`, `reservation_matches_cache` и `build_admin_start_text`.
- В `74bd2e6` тестовые namespace дополнены этими stubs; production-код не менялся. Затронутый профиль: **33 passed**; полный локальный набор Python 3.12: **771 passed**; `git diff --check` прошёл.
- GitHub Actions run [46760087222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46760087222) относится к предыдущему SHA и остаётся историческим красным прогоном (**763 passed, 6 failed, 2 skipped**). Более поздние regression/PowerShell/SDK проверки на `666a92c` и `fa6f889` прошли; последующие изменения SDK smoke на `416b94a` также прошли все три проверки в run [46826103730](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46826103730).
- Синтетические проверки Playerok не создают реальные заказы и не подключают Steam для передачи.

## Публикация

- Рабочая ветка: `playerok-autonomous-development`.
- Draft PR: [#176](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/176), базовая ветка `codex/luna-review-2026-11-27`.
- Последний кодовый коммит: `416b94a4cfc752f40004d6a4348af48e56ff0449`.
- PR открыт, не объединён. `main` не изменялась этим PR.

## Критические пробелы до готовности 3.0

1. Нет единой транзакционной модели заказов и общего конкурентно-защищённого склада обеих площадок.
2. Playerok остаётся read-only; marketplace adapters не подключены к общему ядру.
3. Steam/ASF не выделен в полностью отдельный adapter с независимым fake transport.
4. Локальные целевые regression-проверки проходят; GitHub Actions кода `416b94a` прошёл. Изменения в документации после него подлежат отдельной проверке diff.
5. Нет Web Dashboard, общего API, Plugin SDK, Supplier SDK, fake-магазина полного цикла и восстановления backup в регулярном CI.
6. Не подтверждена полнота пагинации Playerok при более чем 120 открытых сделках.
7. Требуются отдельные документы развёртывания, безопасности, recovery, SDK и анализа сторонних референсов.
