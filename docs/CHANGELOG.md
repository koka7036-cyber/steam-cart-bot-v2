# История изменений

Все даты указаны по UTC. Здесь фиксируются проверенные изменения разработки, а не публикации в production.

## 2026-12-02 — проверять контракт пагинации Playerok SDK

- Уточнён контракт фактически закреплённого `PyPlayerokAPI==1.1.5`: размер страницы по умолчанию 24, сделки и cursor описаны в `get_deals`, `totalCount` разбирается в `ItemDealList.total_count`. Одноимённый `alleexxeeyy/PlayerokAPI` не является устанавливаемой зависимостью проекта.
- SDK smoke в GitHub Actions дополнен проверками сигнатуры, размера страницы и модели результата; только импорт/модели, без сетевых обращений. Тот же smoke на временной установке exact package прошёл; профиль Playerok/preflight — **284 passed**; `git diff --check` прошёл.
- Предел сверки 5 страниц / 120 сделок сохранён: SDK source не задаёт лимит запросов площадки. Код монитора не менялся; реальные Playerok запросы не выполнялись. GitHub Actions run [46826103730](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46826103730) для commit `416b94a` прошёл tests, PowerShell syntax и Playerok SDK smoke.

## 2026-12-02 — Исправить зависимости в изолированных regression-тестах

- Добавлены тестовые stubs для чтения fake inventory cache и текстового ответа Telegram в AST-изолированных обработчиках. Исправление ограничено тестовым harness; production-код не менялся.
- Ранее тесты падали до проверяемой логики из-за `NameError`, из-за чего concurrent confirmation проверки не достигали mock commit/reconciliation.
- Целевой набор `tests/test_delivery_lifecycle.py` и `tests/test_telegram_admin_bootstrap.py`: 33 passed; полный Python 3.12 набор: 771 passed. GitHub Actions нового SHA ожидает результата.
- GitHub Actions run `46772152800` на текущем HEAD `666a92c`: regression, PowerShell syntax и Playerok SDK smoke — PASS.
- Откат — отменить коммит `74bd2e6`; реальные API, runtime и данные не затронуты.

## Не выпущено — Playerok inbox и восстановление

- Разделены межпроцессные блокировки входящей очереди событий и отправки Telegram-уведомлений. Медленный вызов Telegram больше не удерживает Playerok inbox.
- События сохраняются до обработки; уведомления сохраняются отдельно в durable outbox, с ограниченными повторами и проверкой текущего администратора.
- Добавлены лимиты истории, строгий отказ при переполнении и защита oversized ledger от перезаписи.
- Сверка отклоняет страницу сделок, превышающую запрошенный размер 24; монитор имеет управляемую остановку и повторное подключение.
- Целевой набор Playerok/preflight на Python 3.12: 284 теста прошли. Полный regression остаётся красным: в CI 763 passed, 6 failed, 2 skipped; детали в [TESTING.md](TESTING.md).
- Изменения находятся в Draft PR #176 и не объединены в `main`. Реальные операции не выполнялись.
