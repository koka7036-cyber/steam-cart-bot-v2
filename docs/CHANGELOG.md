# История изменений

## 2026-12-01

- Тестовый fake-магазин теперь проходит через `SQLiteОчередьЗадач` вместо прямого вызова inbox API; restart recovery, duplicate/replay и fencing regression используют тот же прикладной queue contract. Проверки local-shop/task-queue: 14 passed; полный набор: 1 841 passed, 2 skipped; compileall и diff-check прошли.
- Добавлен `SQLiteОчередьЗадач` поверх durable inbox v5 без schema migration: namespace, идемпотентная постановка, fencing lease, продление, завершение, defer, ручная проверка и recovery истёкших задач; протокол ядра расширен до этих операций. Очередь не хранит payload и не исполняет задачи. Целевые queue/store/fake-shop tests: 68 passed; полный набор: 1 841 passed, 2 skipped; compileall и diff-check прошли. Runtime не подключался. Риск: production worker/backoff и шина pub/sub остаются отсутствующими. Откат — удалить модуль очереди, тесты и соответствующие документационные записи; схема БД не менялась.
- Модель каталога и рекомендаций поставщика теперь сохраняет явное безлимитное наличие (`None` из `stock=null` + `stock_unlimited=true`), показывает его как «без ограничений» и включает такого кандидата в DRY RUN независимо от требуемого количества. Нет импорта/списания в локальном складе. Supplier regression: 152 passed; полный набор: 1 837 passed, 2 skipped; compileall и diff-check прошли.
- Исправлен CI trigger: Draft PR #142 на integration base ранее не получал проверок, потому что workflow слушал PR только в `main`, а push не включал ветки `codex/**`. Добавлены PR в `feature/**` и push `codex/**`; проверка CI отслеживается на коммите ниже.
- Расширен Draft PR #142: LittleFox GET-адаптер теперь читает документированную пагинацию, проверяет целостность `page/limit/total/pages`, ограничивает снимок 10 000 товаров/100 страниц и отвергает неполные или изменяющиеся каталоги. Supplier-набор: 150 passed; полный набор: 1 833 passed, 2 skipped; compileall и `git diff --check` прошли. Реальные внешние API не вызывались. Откат — отменить коммит пагинации и соответствующие тесты/документацию.
- Добавлен read-only адаптер каталога LittleFox по официальной схеме API v1. Запросы ограничены общим HTTPS GET-клиентом; неполная пагинация и безлимитный stock отклоняются. Покупки и импорт в склад не реализованы. Фокусные supplier tests: 146 passed; compileall и `git diff --check` прошли. `pyflakes` недоступен в текущем системном Python 3.12. G-Engine не подключён: официальный контракт не удалось прочитать/подтвердить. Откат: удалить `LittleFoxCatalogAdapter`, `LittleFoxПоставщикТолькоЧтение`, соответствующие тесты и запись в `SUPPLIER_SDK.md`/changelog.
- Добавлен preflight legacy FunPay order ledger и Steam inventory cache: только явные источники, агрегированный отчёт без ID/путей, проверка резервов/tombstones и без записи/импорта. Учитывается, что доступный кэш уже исключает зарезервированные активы. Миграция и cutover всегда остаются заблокированными до отдельной реализации и доказательств.
- Проверено состояние локальной Windows-среды без изменения runtime: heartbeat указывает на живой процесс, AutoStart выключен, Watchdog работает; новое состояние не разрешает закрыть recipient incident.
- После повторного ревью: 35 целевых тестов и полный набор с coverage — 1 825 passed / 2 skipped; покрытие 90% при пороге 75%. Compileall, targeted pyflakes изменённых Python-файлов и `git diff --check` прошли. CI итогового коммита ожидается.
- GitHub Actions run `46494471756` для `0dcb05f` завершился успешно на Python 3.11/3.12; также прошли PowerShell syntax, Playerok SDK smoke и проверки безопасности репозитория.

- Добавлена SQLite schema v4 с отдельными CAS-снимками внешних заказов и аудитом переходов.
- Playerok inbox consumer сохраняет подтверждённую ledger/catalog проекцию до завершения receipt; operational orders, склад, резервы и выдача не затрагиваются.
- Миграции v1→v4 покрыты проверками сохранности данных.


- Добавлена SQLite schema v5: inbox lease с fencing token, heartbeat, recovery только истёкших claims и проверкой владельца при всех переходах статуса.
- Проверка срока lease перенесена внутрь SQLite write-lock; Playerok consumer подбирает просроченные receipts и не подтверждает недопустимые переходы снимка. Исправлена проекция `paid → sent → confirmed`; добавлена инструкция остановки legacy writers v4 перед миграцией.
- Межпроцессный Windows spawn regression проверяет, что два worker на одном локальном SQLite-файле claim-ят разные события и fencing token.
- Добавлены актуальные русские документы `PLUGIN_SDK.md`, `SUPPLIER_SDK.md`, `DEPLOYMENT.md`, `SECURITY.md`, `RECOVERY.md`, `REFERENCE_ANALYSIS.md` и ADR-0001; в них отделены реализованные read-only функции от ещё не существующих SDK и production-интеграций.
- Issue #133 фиксирует блокер FunPay lot identity по проверенному upstream Cardinal и добавлен в GitHub Project `Steam Bot Development` со статусом «Запланировано» через авторизованный веб-интерфейс. OAuth scope локального `gh` token не менялся.
- GitHub Actions run `46483249228` для commit `40604e4` завершился успешно: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
