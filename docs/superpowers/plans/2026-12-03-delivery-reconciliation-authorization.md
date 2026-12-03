# План внедрения авторизованной ручной сверки

> **Для исполнителя:** реализовывать шаги последовательно; сначала тесты, затем минимальный код. Не подключать сервис к runtime.

**Цель:** закрыть проверку полномочий и аудиттора при ручной фиксации результата неизвестной внешней выдачи.

**Архитектура:** отдельный сервис требует доверенную функцию проверки администратора и фиксированную категорию источника. SQLite audit JSON получает только actor ID и enum источника; текущие транзакционные правила остаются в store.

**Стек:** Python, SQLite, pytest; без новых зависимостей.

**Спецификация:** `docs/superpowers/specs/2026-12-03-delivery-reconciliation-authorization-design.md`.

## Общие ограничения

- Без сети, Telegram wiring, production данных, credentials и внешних выдач.
- Не менять состояние, если проверка администратора не вернула ровно `True`.
- Только положительный int ID, кроме bool, в диапазоне `1..2^63-1`.
- Категория источника — Enum; никаких свободных комментариев, ссылок или сырого payload.
- Только подтверждённые `delivered`/`failed` и только точные provider/reference из существующего intent.
- Не менять SQLite schema и не добавлять runtime-подключение.

## Проверка особых входов

- Checker возвращает `1`, а не `True`: должен быть отказ, так как авторизация допускает только буквальный `True`.
- Checker выбрасывает исключение: отказ без изменения состояния и без раскрытия текста исключения.
- Actor `True`, `0`, отрицательный, строка и слишком большое число: отказ.
- Неверный evidence enum: отказ до вызова store.
- Повторное/чужое provider-reference: существующая транзакция должна оставить заказ и резерв без изменений.

---

### Задача 1: Контракт и тесты административной сверки

**Файлы:**
- Создать: `services/manual_delivery_reconciliation.py`
- Изменить: `services/sqlite_trading_store.py`
- Создать: `tests/test_manual_delivery_reconciliation.py`
- Изменить: `tests/test_sqlite_trading_store.py`
- Изменить: `docs/ARCHITECTURE.md`, `docs/RECOVERY.md`, `docs/TESTING.md`, `docs/CURRENT_STATE.md`, `docs/ROADMAP.md`, `docs/CHANGELOG.md`

**Интерфейс:**
- `КатегорияРучнойПроверки(StrEnum)`: `STEAM_HISTORY`, `ASF_STATUS`, `MARKETPLACE_STATUS`, `SUPPLIER_STATUS`, `OTHER_READ_ONLY`.
- `АдминистративнаяСверкаВыдачи(store, проверить_администратора: Callable[[int], bool])`.
- `сверить(*, operator_id: int, delivery_id: str, provider: str, reference: str, result: СостояниеВыдачи, evidence_source: КатегорияРучнойПроверки) -> bool`.
- Store `сверить_внешнюю_выдачу(..., *, operator_id: int, evidence_source: str)` добавляет метаданные только в audit details.

- [x] Написать тест разрешённого оператора: `delivery_reconciled_confirmed` содержит `operator_id` и `evidence_source`, не содержит provider/reference.
- [x] Написать тест отказа постороннему оператору и проверить, что доставка/заказ/резерв остаются `unknown`/manual review, а audit не получает reconciliation action.
- [x] Написать тест fail-closed для результата checker, отличного от `True`, и исключения checker.
- [x] Написать тесты невалидного actor/evidence до вызова store.
- [x] Написать тест авторизованного `failed`: товар остаётся на ручной проверке и повторная выдача не создаётся.
- [x] Запустить новый профиль до реализации: импорт сервиса завершился ожидаемым `ModuleNotFoundError`; отдельный тест произвольной audit-категории сначала упал из-за отсутствия allowlist.
- [x] Добавить enum/фасад, обязательные audit metadata в метод store и оставить схему SQLite неизменной.
- [x] Запустить новые тесты вместе со store tests: **86 passed**.
- [x] Обновить русские документы: назначение, ограничение категории источника, отсутствие runtime wiring, команды и локальные результаты.
- [x] Запустить полный набор `py -3.12 -m pytest -q`: **2275 passed, 2 skipped**. Целевые `compileall`, pyflakes и `git diff --check` прошли.
- [x] Проверить diff и отсутствие runtime import/call новых методов.
- [x] Создать commit `a3228ac`, отправить тематическую ветку и открыть Draft PR #225 в базовую ветку `codex/steam-session-registry-2026-12-02`.
- [x] Проверить GitHub Actions для SHA `a3228ac`: Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли.
