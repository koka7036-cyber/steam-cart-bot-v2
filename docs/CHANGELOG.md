# История изменений

## 2026-12-01

- Добавлена SQLite schema v4 с отдельными CAS-снимками внешних заказов и аудитом переходов.
- Playerok inbox consumer сохраняет подтверждённую ledger/catalog проекцию до завершения receipt; operational orders, склад, резервы и выдача не затрагиваются.
- Миграции v1→v4 покрыты проверками сохранности данных.


- Добавлена SQLite schema v5: inbox lease с fencing token, heartbeat, recovery только истёкших claims и проверкой владельца при всех переходах статуса.
- Проверка срока lease перенесена внутрь SQLite write-lock; Playerok consumer подбирает просроченные receipts и не подтверждает недопустимые переходы снимка. Исправлена проекция `paid → sent → confirmed`; добавлена инструкция остановки legacy writers v4 перед миграцией.
- Межпроцессный Windows spawn regression проверяет, что два worker на одном локальном SQLite-файле claim-ят разные события и fencing token.
- Добавлены актуальные русские документы `PLUGIN_SDK.md`, `SUPPLIER_SDK.md`, `DEPLOYMENT.md`, `SECURITY.md`, `RECOVERY.md`, `REFERENCE_ANALYSIS.md` и ADR-0001; в них отделены реализованные read-only функции от ещё не существующих SDK и production-интеграций.
- Issue #133 фиксирует блокер FunPay lot identity по проверенному upstream Cardinal и добавлен в GitHub Project `Steam Bot Development`; после аудита статус карточки обновлён с «Запланировано» на «Заблокировано» через веб-интерфейс. OAuth scope локального `gh` token не менялся.
- Повторно закреплён upstream commit `ca8faf3c`: `event.lot_id` выводится из совпадения описаний, а parser заказа не извлекает отдельный ID лота. Сырой ответ endpoint не проверен, поэтому отсутствие такого ключа не утверждается. Issue #133 остаётся заблокированным до безопасной fixture/schema или официального контракта.
- GitHub Actions run `46483249228` для commit `40604e4` завершился успешно: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
