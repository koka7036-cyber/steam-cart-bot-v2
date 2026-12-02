# Защита operational-записей Playerok — план реализации

> Исполняется тест-first в ветке `codex/playerok-core-fencing-2026-12-02`, ответвлённой от head PR #174. Результат обновляет существующий Draft PR #174.

**Цель:** связать snapshot CAS, inbox lease/fencing и безопасное локальное применение Playerok-события в одной SQLite write-транзакции; не терять повторное событие оплаты.

**Архитектура:** `services/sqlite_trading_store.py` предоставляет одну транзакционную операцию применения нормализованного snapshot под активным claim. `services/playerok_inbox_consumer.py` вызывает её вместо раздельных записей. Callback `bot.py` всегда кладёт валидное нормализованное событие в уже существующий идемпотентный outbox. SQLite schema не меняется.

**Стек:** текущие Python 3.11/3.12, `sqlite3`, pytest, существующий `SQLiteТорговоеХранилище` и durable Playerok inbox.

**Спецификация:** [дизайн защиты Playerok](../specs/2026-12-02-playerok-operational-write-fencing.md).

## Глобальные ограничения

- Автовыдача остаётся выключенной; никакой Steam Trade Offer не отправлять.
- Не выполнять live marketplace writes, покупки, продажи, финансовые операции или изменение цен.
- Не менять FunPay, credentials, Golden Key, Steam-сессии и runtime-данные.
- Не удалять legacy ledger и не выполнять миграцию пользовательских данных.
- Держать проверяемые изменения в PR #174 против интеграционной ветки; `main` не менять.

## Review focus

1. Возврат между успешной обработкой `paid` и локальной записью: тест не допускает `snapshot=refunded` с operational `paid`.
2. Истёкший/заменённый lease до записи: тест подтверждает, что stale worker не меняет заказ/резерв.
3. `INITIAL_SYNC paid` → явный `ITEM_PAID paid` без изменения legacy row: тест подтверждает единственный operational order.
4. Ошибка внутри SQLite apply: snapshot и operational запись откатываются вместе; повтор проходит идемпотентно.
5. Ошибка lease/ревизии возвращает событие в безопасную повторную обработку; внешние API в тестах отсутствуют.

---

### Задача 1: воспроизвести оба дефекта регрессионными тестами

**Файлы:**
- Изменить: `tests/test_playerok_inbox_consumer.py`
- Изменить: `tests/test_catalog_command.py`

**Интерфейсы:** тесты используют текущие `PlayerokInboxConsumer`, настоящий SQLite store и реальный `bot.handle_playerok_event()` с временным JSON/SQLite каталогом.

- [x] Добавить регрессию callback: одинаковая сделка сначала приходит как `INITIAL_SYNC paid`, затем как `ITEM_PAID paid`; при включённом тестовом флаге receipt должен попасть в outbox и создать один оплаченный operational order без резерва/выдачи.
- [x] Добавить конкурентный consumer тест: paid worker удерживает прежний snapshot, refund worker фиксирует возврат, устаревший paid worker не создаёт операционную запись.
- [x] Добавить store-level тесты на отклонение устаревшей ревизии и claim после истечения lease.
- [x] Запустить новые тесты: RED подтверждён до изменения реализации, после исправления проходят.

### Задача 2: атомарно применять snapshot и локальное состояние

**Файлы:**
- Изменить: `services/trading_core.py`
- Изменить: `services/sqlite_trading_store.py`
- Изменить: `services/playerok_inbox_consumer.py`
- Изменить: `tests/test_playerok_inbox_consumer.py`
- Изменить: `tests/test_sqlite_trading_store.py`

**Интерфейс:** `сохранить_снимок_и_применить_playerok_событие(событие: ТорговоеСобытие, заказ: Заказ, *, ожидаемая_ревизия: int | None, принимать_оплаченные_заказы: bool) -> bool`; вернуть `False` при проигранном CAS или неактуальном claim.

- [x] В одной write-транзакции проверить активные `source/event_id/claim_token/lease_until`, выполнить snapshot CAS и применить разрешённое локальное действие.
- [x] Сохранить строгую идемпотентность и terminal-state guards; ошибки внутри транзакции откатывают и snapshot, и operational state.
- [x] Переключить consumer на атомарную операцию; при `False` откладывать событие и не менять заказ/резерв.
- [x] Проверить повторы, потерю CAS, истечение lease и rollback транзакции.

### Задача 3: не терять явный callback оплаты

**Файлы:**
- Изменить: `bot.py`
- Изменить: `tests/test_catalog_command.py`
- Изменить: `playerok_orders.py` только если тест выявит дефект существующей дедупликации.

- [x] Добавлять валидный нормализованный event в outbox независимо от изменения legacy row.
- [x] Проверить dedupe для повторного `ITEM_PAID` и доставку после `INITIAL_SYNC`.
- [x] Убедиться, что callback по-прежнему не выдаёт товар и не вызывает изменяющий API.

### Задача 4: проверка, документация и PR #174

**Файлы:**
- Обновить: `docs/CURRENT_STATE.md`, `docs/TESTING.md`, `docs/CHANGELOG.md`, `docs/ROADMAP.md`, этот план.

- [x] Запустить Playerok/core целевые тесты, полный pytest на Python 3.12, compileall, целевой pyflakes и `git diff --check`.
- [x] Исправить шесть устаревших ожиданий replay-тестов; повторный полный набор зелёный. В полном pyflakes остаются два предупреждения `bot.py` вне diff.
- [x] Исправить выявленный review кейс stale revision при совпадающем `paid` state; независимая повторная проверка не нашла блокирующих замечаний.
- [x] Повторный полный Python 3.12 набор после последней правки: 2 076 passed, 2 skipped.
- [x] Провести независимый code review diff и устранить блокирующие замечания.
- [x] Выполнить commit `d7704da` и fast-forward push в head PR #174 без force push; GitHub Actions на этом SHA прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review.
- [ ] Сохранить PR Draft, пока все проверки не завершены; `main` не изменять.
