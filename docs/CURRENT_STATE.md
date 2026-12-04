# Текущее состояние проекта

## Поздний конфликт Playerok после финального статуса — 2026-12-04

Если после сохранённого `confirmed`/`rolled_back` новая read-only сверка сообщает `problem`, платформа остаётся в исходном финальном состоянии, а внутреннее выполнение переводится в `manual_review`. Переход атомарно сохраняет одно идемпотентное уведомление администратору; повторы его не дублируют. RED воспроизвёл отсутствие ручной проверки и уведомления. Проверки: профиль monitor/orders/notifications/inbox — **297 passed**, полный набор Python 3.12 — **800 passed**; `git diff --check` прошёл. Compileall и целевой pyflakes прошли; pyflakes полного `bot.py` выявил 6 прежних предупреждений на строках 944, 5686, 5782 и 5811, вне изменённого участка. GitHub Actions run [47300368625](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47300368625) прошёл tests, PowerShell syntax и Playerok SDK smoke. Реальные площадки, бот, Steam/ASF, рабочие данные и выдача не запускались. Откат — revert логики и тестов. PR #176 остаётся Draft; GitHub сообщает `mergeable=false`, а локальная read-only проверка подтвердила конфликты в README, общих документах, сторонних тестах и `update_bot.ps1`; base не менялась. `main` не менялась.

## Playerok: конфликт `CONFIRMED` и активной проблемы — 2026-12-04

При наблюдении `status=CONFIRMED` вместе с `has_problem=true` адаптер теперь публикует только безопасный `problem`, чтобы не представить противоречивую сделку подтверждённой. RED воспроизвёл прежнее ложное `confirmed`; GREEN: четыре набора Playerok monitor/orders/notifications/inbox — **294 passed**, полный набор Python 3.12 — **797 passed**, `compileall`, целевой pyflakes и `git diff --check` прошли. GitHub Actions run [47298709258](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47298709258) прошёл regression tests, PowerShell syntax и Playerok SDK smoke. Операции выполнялись только на синтетических данных; бот, Playerok, Steam/ASF, рабочие данные и выдача не запускались. Откат — revert логики и теста. PR #176 остаётся Draft; `main` не изменялась.

Обновлено: 2026-12-04. Описание относится к рабочей ветке `playerok-autonomous-development`, Draft PR #176. Текущий кодовый SHA фиксируется историей Git и PR; предыдущие CI свидетельства указаны отдельно.

## Playerok ledger в проверенных backup — 2026-12-04

`offline_recovery.py` включает существующий `playerok_orders.json` в новый snapshot с SHA-256 и валидирует его структуру без вывода содержимого. Отсутствующий файл допустим: журнал создаётся при первой записи. Старые manifest v1 без Playerok entry продолжают проверяться. Повреждённая структура даёт CRITICAL. Безопасное восстановление добавлено ниже в отдельном блоке. Планировщик резервных копий находится в отдельном Draft PR #177, а не в этой ветке. Проверки предыдущего изменения: offline recovery **22 passed**, полный набор **792 passed**. Откат последнего изменения — revert коммита; исходные runtime-данные не затрагиваются.

## Изолированное восстановление backup — 2026-12-04

Добавлена команда `offline_recovery.py restore`: она принимает только backup, прошедший проверку manifest/SHA-256 и внутренней согласованности, и восстанавливает его только в новый каталог. Существующий путь назначения запрещён; частичная копия при сбое сохраняется для диагностики. После копирования повторно сверяются контрольные суммы и read-only диагностика. Команда не заменяет runtime и не подтверждает, что snapshot самый новый; перед использованием копии необходима ручная сверка заказов и состояния площадок. Реальные runtime-каталоги не затрагивались.

## Отклонять управляющие символы в ID Playerok — 2026-12-04

`_safe_id()` теперь отклоняет управляющие символы C0/C1 и Unicode-разделители строк U+2028/U+2029. До исправления шесть вариантов в ID проходили валидацию и сохранялись в pending event, затем могли попасть в многострочные уведомления администратора; HTML-экранирование не удаляло перевод строки. RED: **6 failed**; GREEN: профиль `tests/test_playerok_orders.py tests/test_playerok_monitor.py tests/test_playerok_inbox.py tests/test_playerok_notifications.py` — **293 passed**; полный набор Python 3.12 — **789 passed**. `compileall`, pyflakes и `git diff --check` прошли. GitHub Actions run [47262721601](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47262721601) для `46a296c` прошёл tests, Playerok SDK smoke и PowerShell syntax. Внешние API и рабочие данные не использовались; PR #176 остаётся Draft.

## Проверять результат callback перед продвижением Playerok cursor — 2026-12-04

`PlayerokMonitor._invoke_event()` теперь подтверждает callback только при точном `True` или `None` (для совместимости callback-функций, которые не возвращают значение). `False`, исключение и неожиданные типы результата блокируют событие; cursor не продвигается. Регрессия воспроизвела fail-open для `0`, `1`, пустой строки, строки и списка: до исправления **5 failed**, после — **6 passed** с существующей проверкой отказа. Все четыре Playerok набора: **282 passed**; полный Python 3.12: **778 passed**. GitHub Actions run [47235893410](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47235893410) для `5e7514b` прошёл tests, Playerok SDK smoke и PowerShell syntax. Все проверки используют fake API; реальные операции и FunPay не затрагивались.

## Проверять результат восстановления Playerok inbox — 2026-12-04

`PlayerokMonitor._update_sync()` теперь принимает результат `_on_sync` как успешный только при точном `True` или `None`. Ложный `False` сохраняет прежнюю категорию ошибки; исключение и неожиданный тип фиксируются как безопасная ошибка восстановления, не подтверждая обработку очереди. RED для `0`, `1`, пустой строки, строки и списка: **5 failed**; новые регрессии после исправления: **5 passed**. Все четыре Playerok набора: **287 passed**; полный Python 3.12: **783 passed**. `compileall`, pyflakes и `git diff --check` прошли. GitHub Actions нового кода ожидаются после push; только fake API, без реальных операций и FunPay.

## Fail-closed начальная сверка Playerok — 2026-12-03

Перед запуском event listener монитор завершает сверку открытых сделок. При ошибке сверки listener не запускается, монитор выбрасывает безопасную общую ошибку и штатный управляющий цикл выполняет повторное подключение с ограниченной задержкой. После успешного запуска listener выполняется дополнительная сверка, закрывающая промежуток между первым снимком и подпиской; ошибка этой сверки также приводит к закрытию listener и повторной попытке. Fake-регрессия подтверждает, что listener не стартует при ошибке первоначальной сверки и запускается после успешной повторной попытки. Профиль monitor/orders/notifications/inbox: **277 passed**; полный набор Python 3.12: **773 passed**. GitHub Actions run [47138961911](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47138961911) для `7894aee` прошёл тесты, PowerShell syntax и Playerok SDK smoke. Внешний API и реальные заказы не использовались.

## Контракт установленного Playerok SDK — 2026-12-02

Проверен именно закреплённый в `requirements-playerok.txt` `PyPlayerokAPI==1.1.5` (проект [`kekch127/PyPlayerokAPI`, тег `00da342`](https://github.com/kekch127/PyPlayerokAPI/tree/00da3420d86c00ec46d570ed6a8b77c8834a5a42)), а не одноимённая библиотека из внешнего списка ссылок. [`get_deals()`](https://github.com/kekch127/PyPlayerokAPI/blob/00da3420d86c00ec46d570ed6a8b77c8834a5a42/PyPlayerokAPI/account/deals.py) принимает cursor `after_cursor` и документирует максимум 24 сделки на страницу; [`ItemDealList`](https://github.com/kekch127/PyPlayerokAPI/blob/00da3420d86c00ec46d570ed6a8b77c8834a5a42/PyPlayerokAPI/models/item.py) содержит `deals`, `page_info` и `total_count` с JSON alias `totalCount`. CI SDK smoke проверяет эти поля и дефолтный размер страницы без сетевых вызовов. Предыдущий smoke на временной установке exact package прошёл; GitHub Actions run [46826103730](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46826103730) для `416b94a` прошёл tests, PowerShell syntax и Playerok SDK smoke. Лимит в 5 страниц / 120 сделок за один проход сохранён; теперь следующие проходы того же процесса продолжают безопасно обработанный курсор. Неизвестны гарантии удалённого API о сроке действия курсора, стабильности снимка и полноте длинного обхода. В исходном репозитории пакета нет файла `LICENSE`, хотя [PyPI wheel metadata](https://pypi.org/project/PyPlayerokAPI/1.1.5/) помечает лицензионный classifier MIT; сторонний код не копировался, закреплённая зависимость не менялась.

Предел сверки остаётся 5 страниц / 120 сделок за проход, но следующий проход того же процесса продолжает с последнего успешно обработанного курсора. После завершения обхода следующий цикл снова начинает с начала. Курсор хранится только в памяти, поскольку срок действия и чувствительность курсора удалённым API не подтверждены; после перезапуска обход начинается сначала, а повторные события дедуплицируются через durable inbox.

## Итог

Steam Cart Bot 3.0 **не готов**. Ветка содержит набор действующих компонентов Steam Cart Bot v2 и отдельные улучшения безопасного read-only мониторинга Playerok. Общий торговый движок, единый склад FunPay/Playerok и целевые веб-/плагин-/поставщик-интерфейсы ещё не реализованы.

Production-операции не выполнялись. Автовыдача, реальные заказы, изменения цен, закупки и Steam Trade Offers не запускались.

## Что подтверждено кодом

- Существующие FunPay-обработчики, ledger заказов, Telegram-команды и процесс доставки сохранены.
- Есть учёт нескольких Steam-аккаунтов, получение/кэширование инвентаря, журнал операций освобождения активов и сверка неопределённых выдач.
- Playerok использует отдельный ledger с durable inbox/outbox, дедупликацией, ограничениями размера и межпроцессными блокировками.
- Playerok listener имеет управляемую остановку и повторное подключение; сверка ограничена 120 сделками за проход и продолжает обход с последнего успешно обработанного курсора в памяти процесса.
- Есть блокировка общего runtime-каталога, offline-диагностика, проверка и создание backup, production preflight, миграция администратора и проверки целостности обновления.
- Telegram содержит существующие панели управления. Отдельных Web Dashboard, общего Internal API, Plugin SDK и Supplier SDK в текущем дереве нет.

Подробная карта модулей: [Архитектура](ARCHITECTURE.md). Приоритеты и незакрытые этапы: [Дорожная карта](ROADMAP.md).

## Проверки Playerok PR #176

- Текущий локальный профиль Playerok/preflight — **285 passed**; полный набор Python 3.12 — **772 passed**. GitHub Actions run [46844485119](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46844485119) на commit `5d28cdd` прошёл тесты, PowerShell syntax и Playerok SDK smoke.
- Локальный целевой набор на Python 3.12 для заказов, уведомлений, монитора, inbox и production preflight: **284 passed**.
- Ранее полный локальный и GitHub regression выявил шесть ошибок изоляции AST-тестов в `tests/test_delivery_lifecycle.py` и `tests/test_telegram_admin_bootstrap.py`: отсутствовали безопасные тестовые зависимости `load_verified_inventory_cache`, `reservation_matches_cache` и `build_admin_start_text`.
- В `74bd2e6` тестовые namespace дополнены этими stubs; production-код не менялся. Затронутый профиль: **33 passed**; полный локальный набор Python 3.12: **771 passed**; `git diff --check` прошёл.
- GitHub Actions run [46760087222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46760087222) относится к предыдущему SHA и остаётся историческим красным прогоном (**763 passed, 6 failed, 2 skipped**). Более поздние regression/PowerShell/SDK проверки на `666a92c` и `fa6f889` прошли; последующие изменения SDK smoke на `416b94a` также прошли все три проверки в run [46826103730](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46826103730).
- Синтетические проверки Playerok не создают реальные заказы и не подключают Steam для передачи.

## Публикация

- Рабочая ветка: `playerok-autonomous-development`.
- Draft PR: [#176](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/176), базовая ветка `codex/luna-review-2026-11-27`.
- Последний кодовый коммит: `416b94a4cfc752f40004d6a4348af48e56ff0449`.
- PR открыт как Draft и не объединён; его база — `codex/luna-review-2026-11-27`. `main` не изменялась этим PR.

## Критические пробелы до готовности 3.0

1. Нет единой транзакционной модели заказов и общего конкурентно-защищённого склада обеих площадок.
2. Playerok остаётся read-only; marketplace adapters не подключены к общему ядру.
3. Steam/ASF не выделен в полностью отдельный adapter с независимым fake transport.
4. Новое изменение прошло 772 локальных теста и статические проверки; GitHub Actions для текущей ревизии запустится после push.
5. Нет Web Dashboard, общего API, Plugin SDK, Supplier SDK, fake-магазина полного цикла и восстановления backup в регулярном CI.
6. Не подтверждена удалённая полнота пагинации Playerok при более чем 120 открытых сделках; курсор не переживает перезапуск, а его срок действия документально не установлен.
7. Требуются отдельные документы развёртывания, безопасности, recovery, SDK и анализа сторонних референсов.
