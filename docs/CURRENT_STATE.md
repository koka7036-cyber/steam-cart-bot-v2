# Текущее состояние проекта

## 2026-12-02 — сбрасывать повреждённый cursor сверки Playerok

Если API возвращает пустой, некорректный, слишком длинный или уже использованный cursor, текущий проход остаётся неполным и временный прогресс сбрасывается. Следующий ограниченный цикл начинает с первой страницы, а повтор событий защищён durable inbox. Добавлено пять регрессий на эти варианты; `tests/test_playerok_monitor.py`: **97 passed**; полный Python 3.12 набор: **786 passed**; compileall, целевой pyflakes и `git diff --check` прошли. Проверки синтетические и read-only; внешние сделки и выдача не выполнялись. Откат — вернуть сохранение прежнего cursor при `IncompletePagination` и удалить тесты/описание. PR #205 остаётся Draft согласно Issue #82.

## 2026-12-02 — продолжать ограниченную сверку Playerok

Сверка сохраняет курсор, список уже проверенных ID и полученный `total_count` между проходами процесса. Пять страниц/120 сделок за вызов по-прежнему являются пределом нагрузки; после каждого прохода начинается с последнего валидированного курсора. Полный обход проверяет число уникальных сделок против `total_count`, если API передал это поле, и повторно стартует с начала при изменении общего количества или пересечении ID. После перезапуска обход начинается с начала; курсоры в ledger не сохраняются.

Документация Playerok SDK подтверждает optional `after_cursor`, максимум 24 сделки на запрос и поле `total_count` в `ItemDealList` ([`get_deals`](https://playerokapi.readthedocs.io/ru/latest/account.html), [`ItemDealList`](https://playerokapi.readthedocs.io/ru/latest/types.html)). Срок действия курсора и консистентность снимка между API-запросами в документации не определены.

Добавлены fake-тесты на обход 130 сделок несколькими проходами, безопасный restart с начала и сброс при изменении `total_count`. Полный Python 3.12 набор: **781 passed**. GitHub Actions run [46847162091](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46847162091) прошёл все три job. Первый локальный полный запуск дал единичный `PermissionError` в существующем Windows multiprocess lock test; изолированный тест и повторный полный прогон прошли. Draft PR [#205](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/205) stacked поверх PR #203.

## 2026-12-02 — отклонять некорректный cursor сверки Playerok

Сверка сделок Playerok теперь продолжает пагинацию только для непустого строкового cursor длиной не более 4096 символов. Некорректное значение завершается статусом неполной сверки до следующего запроса. Профиль `tests/test_playerok_monitor.py`: 90 passed; полный набор Python 3.12: 779 passed; compileall, целевой pyflakes и `git diff --check` прошли. Draft PR #203 stacked поверх #197; GitHub Actions run `46838952216` — tests, PowerShell syntax и Playerok SDK smoke — PASS. Внешние API и операции не запускались.

Обновлено: 2026-12-02. Базовая Playerok-ветка: `playerok-autonomous-development`, Draft PR #176. Текущий срез восстановления всех статусов: `codex/playerok-status-recovery-2026-12-02`, Draft PR #181; последний кодовый коммит `6942a52434f1785dcaf262842d6549b2a271d99a`.

## Итог

Steam Cart Bot 3.0 **не готов**. Ветка содержит набор действующих компонентов Steam Cart Bot v2 и отдельные улучшения безопасного read-only мониторинга Playerok. Общий торговый движок, единый склад FunPay/Playerok и целевые веб-/плагин-/поставщик-интерфейсы ещё не реализованы.

Production-операции не выполнялись. Автовыдача, реальные заказы, изменения цен, закупки и Steam Trade Offers не запускались.

## Что подтверждено кодом

- Существующие FunPay-обработчики, ledger заказов, Telegram-команды и процесс доставки сохранены.
- Есть учёт нескольких Steam-аккаунтов, получение/кэширование инвентаря, журнал операций освобождения активов и сверка неопределённых выдач.
- Playerok использует отдельный ledger с durable inbox/outbox, дедупликацией, ограничениями размера и межпроцессными блокировками.
- Playerok listener имеет управляемую остановку и повторное подключение; сверка без фильтра охватывает все статусы и ограничена 120 сделками за проход. В процессе обход продолжается между циклами до проверки полного `total_count`; после рестарта сверка безопасно начинается заново.
- Есть блокировка общего runtime-каталога, offline-диагностика, проверка и создание backup, production preflight, миграция администратора и проверки целостности обновления.
- Telegram содержит существующие панели управления. Отдельных Web Dashboard, общего Internal API, Plugin SDK и Supplier SDK в текущем дереве нет.

Подробная карта модулей: [Архитектура](ARCHITECTURE.md). Приоритеты и незакрытые этапы: [Дорожная карта](ROADMAP.md).

## Проверки Playerok PR #176

- Локальный целевой набор на Python 3.12 для заказов, уведомлений, монитора, inbox и production preflight: **284 passed**.
- Ранее полный локальный и GitHub regression выявил шесть ошибок изоляции AST-тестов в `tests/test_delivery_lifecycle.py` и `tests/test_telegram_admin_bootstrap.py`: отсутствовали безопасные тестовые зависимости `load_verified_inventory_cache`, `reservation_matches_cache` и `build_admin_start_text`.
- В `74bd2e6` тестовые namespace дополнены этими stubs; production-код не менялся. Затронутый профиль: **33 passed**; полный локальный набор Python 3.12: **771 passed**; `git diff --check` прошёл.
- GitHub Actions run [46760087222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46760087222) относится к предыдущему SHA и остаётся историческим красным прогоном (**763 passed, 6 failed, 2 skipped**). Для текущего HEAD `666a92c` run [46772152800](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46772152800) прошёл regression, PowerShell syntax и Playerok SDK smoke.
- Синтетические проверки Playerok не создают реальные заказы и не подключают Steam для передачи.

## Восстановление пропущенных callback всех статусов

- Сверка вызывает закреплённый `PyPlayerokAPI==1.1.5` с `statuses=None`, чтобы получить сделки всех шести документированных SDK статусов, включая `SENT`, `CONFIRMED`, `CONFIRMED_AUTOMATICALLY` и `ROLLED_BACK`.
- Тест с потерянным callback до записи ledger подтверждает read-only восстановление трёх уже завершённых синтетических сделок. Изменения статусов площадки и выдача не вызываются.
- В отдельной stacked-ветке поверх PR #181 добавлена проверка `total_count`/`totalCount`: неполное число сделок и изменение общего количества между страницами теперь дают явную ошибку сверки. Draft PR [#197](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/197), HEAD `934fcc6`; целевой набор — **259 passed**, полный набор — **774 passed**. GitHub Actions run [46819363082](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46819363082): все три проверки прошли.
- Профиль Playerok monitor/orders: 257 passed; полный локальный Python 3.12 regression: **772 passed**. GitHub Actions run [46789623535](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46789623535) прошёл: **770 passed, 2 skipped**, PowerShell syntax и Playerok SDK smoke — PASS.
- Пагинация остаётся ограниченной пятью страницами; получение данных за пределами 120 сделок не подтверждено и остаётся открытым ограничением.

## Публикация

- Базовая ветка Playerok: `playerok-autonomous-development`, Draft PR [#176](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/176), base `codex/luna-review-2026-11-27`.
- Текущий срез: Draft PR [#181](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/181), ветка `codex/playerok-status-recovery-2026-12-02`, base `playerok-autonomous-development`.
- Кодовый коммит текущего среза: `6942a52434f1785dcaf262842d6549b2a271d99a`; GitHub Actions run `46789623535` прошёл на head `982a64a23af6c44df715233a7569effdb0dc2775`.
- Оба PR остаются Draft и не объединены. `main` не изменялась.

## Критические пробелы до готовности 3.0

1. Нет единой транзакционной модели заказов и общего конкурентно-защищённого склада обеих площадок.
2. Playerok остаётся read-only; marketplace adapters не подключены к общему ядру.
3. Steam/ASF не выделен в полностью отдельный adapter с независимым fake transport.
4. Локальный полный regression проходит; GitHub Actions нового SHA ещё должен завершиться.
5. Нет Web Dashboard, общего API, Plugin SDK, Supplier SDK, fake-магазина полного цикла и восстановления backup в регулярном CI.
6. Не подтверждена полнота пагинации Playerok при более чем 120 сделках любого статуса.
7. Требуются отдельные документы развёртывания, безопасности, recovery, SDK и анализа сторонних референсов.
