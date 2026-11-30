# История изменений

## 2026-12-01

- Fake-магазин моделирует синтетическое `payment_pending`: до подтверждённого `paid` нет operational-заказа, резерва или выдачи; противоречивое состояние уходит на ручную проверку. Локально прошли 15 профильных тестов и полная регрессия: 1 829 passed, 2 skipped; `compileall`, целевой `pyflakes` и `git diff --check` прошли. CI нового PR ожидается.
- После объединения PR #135 в интеграционную ветку run `46500858942` успешно прошёл Python 3.11/3.12, аудит зависимостей, PowerShell syntax и Playerok SDK smoke.
- Fake-магазин получил read-only fake-поставщика: каталог не добавляет остатки в SQLite, а сбой каталога не маскируется пустым успешным ответом. В тесте событие `paid` при отсутствии локального резерва откладывается и не запускает выдачу; отдельные платёжный шлюз и закупочный API не моделируются.
- Фокусные проверки fake-магазина, поставщика и модели каталога: 40 passed. Полная регрессия в Python 3.12: 1 792 passed, 2 skipped; compileall, pyflakes для изменённых тестовых файлов и `git diff --check` прошли. CI для опубликованной ветки ожидается.
- Workflow Python checks теперь проверяет PR в любые base-ветки и запускается на push в `codex/**`, чтобы Draft PR в интеграционные ветки получали CI.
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
- После ревью fake-магазин защищён от противоречивых снимков `paid` при уже созданном резерве, использует снимок заказа для конкретного события, направляет позднее `payment_pending` на ручную проверку и явно обрабатывает истечение lease receipt и восстанавливает падение между фиксацией результата выдачи и ACK без второго вызова адаптера. Целевой набор `tests/test_local_shop.py`: 21 passed; несовпадающий idempotency key направляется на ручную проверку. Полный набор на окончательном diff: 1 838 passed, 2 skipped за 67,32 с; GitHub Actions run `46509980492` прошёл Python 3.11/3.12, аудит зависимостей, проверки репозитория, PowerShell syntax и Playerok SDK smoke.
