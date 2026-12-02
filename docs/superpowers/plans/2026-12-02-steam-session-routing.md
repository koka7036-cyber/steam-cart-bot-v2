# Маршрутизация Steam web-сессий Implementation Plan

> **For agentic workers:** Выполнить последовательно в текущей рабочей ветке; каждый шаг должен пройти отдельную проверку.

**Goal:** Подготовить безопасный in-memory реестр подтверждённых Steam web-сессий с явной привязкой к аккаунту, не меняя существующие файлы сессий.

**Architecture:** Сессия содержит SteamID64 и скрытый cookie; реестр проверяет профиль cookie и вызывает переданный валидатор до сохранения. Запись/удаление защищены блокировкой. Runtime авторизация и постоянное хранение секретов остаются вне этого среза.

**Tech Stack:** Python, `threading.RLock`, существующая нормализация Steam account ID, pytest.

**Spec:** P3 Steam / ASF из пользовательского ТЗ; текущие ограничения в `docs/SECURITY.md` и `docs/ROADMAP.md`.

## Global Constraints

- Не читать, менять или сохранять production cookies, Steam-сессии, логины и пароли.
- Не выполнять сетевые вызовы и Steam Trade Offers.
- Cookie не должен попадать в `repr`, ошибки и логи.
- Несовпадающий профиль или неуспешная проверка блокирует регистрацию.

## Review Focus

- Cookie другого аккаунта — регистрация отклоняется до validator.
- Отозванная/неподтверждённая сессия — validator отклоняет запись.
- Повтор аккаунта — обновляет только эту запись, остальные аккаунты сохраняются.
- Неизвестный аккаунт и удаление — безопасный пустой результат.
- Одновременные операции — не повреждают состояние реестра.

---

### Task 1: Контракт и потокобезопасный реестр Steam web-сессий

**Files:** `services/steam_session_registry.py`, `tests/test_steam_session_registry.py`, `docs/ARCHITECTURE.md`, `docs/SECURITY.md`, `docs/CURRENT_STATE.md`, `docs/CHANGELOG.md`.

**Interfaces:** `SteamWebSession(steamid64: str, cookie: str)`; `SteamSessionRegistry(validator: Callable[[str, str], bool])`; `register(steamid64, cookie)`, `get(steamid64)`, `remove(steamid64)`.

- [x] Написать тесты несовпадения ID, отказа validator, скрытого cookie, нескольких профилей, замены, удаления, отзыва и параллельной регистрации.
- [x] Убедиться, что целевые тесты падают до реализации: импорт отсутствовал.
- [x] Реализовать минимальный контракт и синхронизированный реестр без постоянного хранения.
- [x] Запустить целевые тесты и проверки синтаксиса/diff: 6 тестов прошли; `compileall`, pyflakes и `git diff --check` прошли. Ruff отсутствует.
- [x] Обновить русскую документацию, явно указав ограничения интеграции.

**Ограничение этого среза:** реестр не подключает runtime. Следующий этап требует account-scoped inventory cache, владельца в reservation/order ledger, согласования ASF-профиля и SteamID перед trade и тестов повторного запуска; простая передача cookie в существующие single-account функции запрещена, потому что она может смешать инвентарь разных аккаунтов.

### Task 2: Требовать проверенную сессию для account-scoped резерва

**Files:** `services/steam_inventory_reservation_adapter.py`, `tests/test_steam_inventory_reservation_adapter.py`, `docs/ARCHITECTURE.md`, `docs/SECURITY.md`, `docs/CURRENT_STATE.md`, `docs/CHANGELOG.md`, `docs/ROADMAP.md`.

**Interfaces:** `зарезервировать_наборы_для_сессии(order, reservation_id, registry, steamid64, asset_ids)` и `asset_ids_для_резерва_сессии(reservation, registry, steamid64)`.

- [x] Сначала добавить тесты валидной сессии, отсутствующего профиля и отозванной сессии; до реализации оба новых сценария падали с `AttributeError`.
- [x] Добавить методы, которые извлекают только SteamID из активной записи реестра; cookie не выходит из реестра.
- [x] Проверить вместе с реестром: **17 passed**, compileall, pyflakes и diff-check прошли.
- [x] Документировать ограничения: runtime инвентарь/ledger/выдача не подключены.

### Task 3: Read-only account-scoped snapshot Steam inventory

**Files:** `services/steam_account_inventory.py`, `tests/test_steam_account_inventory.py`, `docs/ARCHITECTURE.md`, `docs/SECURITY.md`, `docs/CURRENT_STATE.md`, `docs/CHANGELOG.md`, `docs/ROADMAP.md`.

**Interfaces:** `SteamAccountInventoryReader(registry, fetch_page)`; `получить(steamid64) -> SteamAccountInventorySnapshot`. Fetcher получает только выбранные `steamid64`, cookie и cursor; результат содержит карточки с opaque account-scoped unit ID и не содержит cookie.

- [x] Написать synthetic tests для account binding, pagination, missing session, sanitized transport failure и полного fake пути до точного резерва.
- [x] Сначала увидеть RED из-за отсутствующего reader.
- [x] Реализовать read-only reader поверх общего fail-closed paginator; shared store/cache не меняется.
- [x] Профиль registry/inventory/reservation — **22 passed**, compileall, pyflakes и diff-check прошли.
- [x] Обновить документы; live runtime transport ещё не подключён.


### Task 4: Подключить account-scoped reader к текущему runtime cache

**Files:** `bot.py`, `steam_inventory.py`, `services/steam_account_inventory.py`, `tests/test_steam_inventory.py`, `tests/test_steam_account_inventory.py`, `tests/test_pin_delivery.py`, `update_bot.ps1`, `docs/ARCHITECTURE.md`, `docs/SECURITY.md`, `docs/ROADMAP.md`, `docs/CURRENT_STATE.md`, `docs/CHANGELOG.md`.

- [x] Сначала добавить synthetic runtime regression: текущая подтверждённая сессия → account-bound fetcher → полный кэш с owner.
- [x] Заменить дублирующий парсер runtime на `SteamAccountInventoryReader`; сохранить защиту от частичного снимка и reservation/voucher-проверку перед записью.
- [x] Добавить `steamid64` в JSON cache и блокировать reserve picker для кэша без владельца или чужого профиля.
- [x] Не менять session format, credentials, реальную авторизацию и сетевые побочные эффекты; runtime endpoint остаётся только GET.
- [x] Выполнить целевой профиль — **39 passed**, полный Python 3.12 regression — **2193 passed, 2 skipped**; `compileall` и `git diff --check` прошли. `pyflakes` и `ruff` в текущем окружении отсутствуют.
- [ ] Обновить GitHub Draft PR после проверенного commit.

**Совместимость/откат:** существующий кэш без поля `steamid64` намеренно не допускается к новому резервированию; его нужно обновить штатным read-only обновлением склада. Откат кода не требует изменения файлов сессии; старый runtime до отката должен использовать совместимый cache reader. Автовыдача остаётся выключенной.
