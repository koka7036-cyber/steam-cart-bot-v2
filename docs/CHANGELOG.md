# История изменений

## 2026-12-01

- Добавлен read-only preflight legacy FunPay order ledger и Steam inventory cache: только явные источники, агрегированный отчёт без ID/путей, проверка резервов/tombstones и без записи/импорта. Миграция и cutover всегда остаются заблокированными до отдельной реализации и доказательств.
- Проверено состояние локальной Windows-среды без изменения runtime: heartbeat указывает на живой процесс, AutoStart выключен, Watchdog работает; новое состояние не разрешает закрыть recipient incident.
- Проверки preflight: 19 focused tests; полный regression — 1 809 passed / 2 skipped, coverage 90%; targeted pyflakes, compileall и `git diff --check` успешны. Репозиторные security/runtime/line-ending/workflow/Telegram-smoke checks прошли; CI на новом commit будет записан после его фактического завершения.

- Добавлена SQLite schema v4 с отдельными CAS-снимками внешних заказов и аудитом переходов.
- Playerok inbox consumer сохраняет подтверждённую ledger/catalog проекцию до завершения receipt; operational orders, склад, резервы и выдача не затрагиваются.
- Миграции v1→v4 покрыты проверками сохранности данных.


- Добавлена SQLite schema v5: inbox lease с fencing token, heartbeat, recovery только истёкших claims и проверкой владельца при всех переходах статуса.
- Проверка срока lease перенесена внутрь SQLite write-lock; Playerok consumer подбирает просроченные receipts и не подтверждает недопустимые переходы снимка. Исправлена проекция `paid → sent → confirmed`; добавлена инструкция остановки legacy writers v4 перед миграцией.
- Межпроцессный Windows spawn regression проверяет, что два worker на одном локальном SQLite-файле claim-ят разные события и fencing token.
- Добавлены актуальные русские документы `PLUGIN_SDK.md`, `SUPPLIER_SDK.md`, `DEPLOYMENT.md`, `SECURITY.md`, `RECOVERY.md`, `REFERENCE_ANALYSIS.md` и ADR-0001; в них отделены реализованные read-only функции от ещё не существующих SDK и production-интеграций.
- Issue #133 фиксирует блокер FunPay lot identity по проверенному upstream Cardinal и добавлен в GitHub Project `Steam Bot Development` со статусом «Запланировано» через авторизованный веб-интерфейс. OAuth scope локального `gh` token не менялся.
- GitHub Actions run `46483249228` для commit `40604e4` завершился успешно: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
