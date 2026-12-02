# Steam Trade transport Implementation Plan

> **Для исполнителя:** выполнять задачи последовательно в текущей изолированной ветке; каждый тестовый шаг следует TDD.

**Goal:** Вынести создание HTTP Trade Offer в отдельный адаптер, который можно проверять fake transport без обращения к Steam.

**Architecture:** `services/steam_trade_transport.py` фиксирует endpoint и выполняет ровно один POST через переданный callable. `bot.py` сохраняет авторизацию, повторную проверку резерва/получателя, классификацию ответа и ASF confirmation; меняется только место вызова HTTP.

**Tech Stack:** Python 3.12, `requests`, pytest; без новых зависимостей.

**Spec:** `docs/superpowers/specs/2026-12-02-steam-trade-transport-design.md`.

## Global Constraints

- Не отправлять реальные Steam Trade Offers и не подключать реальный аккаунт в тестах.
- Не ослаблять проверку независимого получателя, резерва и блокировку повторной выдачи.
- При сетевом исключении сохранять существующий исход `unknown`; не повторять POST.
- Не записывать cookies, токены, тело ответа или session в лог.
- Не менять рабочие данные, секреты, JSON-ledger, runtime-конфигурацию или `main`.
- Все пользовательские сообщения и документы проекта оставлять на русском.

## Review Focus

- Некорректный транспортный endpoint: единственный адрес задаёт адаптер, передача произвольного URL невозможна.
- Неопределённый сетевой исход: исключение проходит к существующему fail-closed обработчику и не вызывает повторную отправку.
- Проверка/резерв не пройдены: сетевой адаптер вообще не вызывается.
- Гонка состояния FunPay: существующий lock остаётся удержанным до и во время единственного POST.
- Повреждённый или неоднозначный ответ: прежняя классификация в `send_trade_offer` не меняется.

---

### Task 1: Изолированный Steam Trade transport

**Files:**
- Create: `services/steam_trade_transport.py`
- Modify: `bot.py` (только два HTTP call site внутри `send_trade_offer`)
- Test: `tests/test_steam_trade_transport.py`
- Modify: `tests/test_funpay_orders.py` (AST fixtures и проверка границы endpoint)
- Modify: `docs/ARCHITECTURE.md`, `docs/TESTING.md`, `docs/CURRENT_STATE.md`, `docs/CHANGELOG.md`

**Interfaces:**
- Produces `SteamTradeTransport(post).send_offer_form(data, cookies, headers)`, возвращающий исходный response; `post` вызывается ровно один раз с фиксированным endpoint и `timeout=20`.
- Transport исключения не перехватывает и не повторяет; внешний вызов сохраняет существующую классификацию `requests.RequestException`.

- [x] Написать тесты fake callable на точный endpoint/параметры/один вызов и propagation timeout без повторного вызова.
- [x] Запустить новый файл до реализации: 2 ожидаемых assertion failure из-за отсутствующего transport.
- [x] Добавить минимальный transport с фиксированным Steam endpoint и единственным вызовом `post`.
- [x] Перенаправить два защищённых HTTP call site `send_trade_offer` через transport, не меняя проверки или формирование запроса.
- [x] Обновить AST fixture и границу тестов; тестами подтверждены FunPay lock через POST, отказ до POST и единственный call site.
- [x] Целевой Steam/FunPay профиль: 390 passed; полный Python 3.12 regression: 2 035 passed, 2 skipped; compileall, PowerShell updater integrity, deployment manifest, pyflakes новых файлов и `git diff --check` прошли. Старые unused-import warnings в `tests/test_funpay_orders.py` перечислены в `docs/CURRENT_STATE.md`.
- [x] Проверить итоговый diff, создать локальный commit и отправить ветку в GitHub; открыть Draft PR #182 в интеграционную ветку, не объединять; Python checks run 1401 и CodeQL run 140 завершились успешно, Dependency Review run 70 завершился успешно.

### Task 2: Чистая классификация Steam ответа

**Files:** `services/steam_trade_response.py`, `bot.py`, `tests/test_steam_trade_response.py`, `tests/test_funpay_orders.py`, `update_bot.ps1`, документация.

- [x] Зафиксировать матрицу transient HTTP, явного отказа, ошибки разбора, невалидного JSON, отсутствующего/некорректного ID и валидного offer ID; новый тест сначала подтвердил отсутствие классификатора.
- [x] Вынести fail-closed классификацию, оставив один POST, исключения транспорта и ASF confirmation на прежних границах.
- [x] Проверить deployment manifest и полную регрессию: **2 047 passed, 2 skipped**; Steam/FunPay профиль — **365 passed**; compileall, updater integrity, pyflakes новых файлов и `git diff --check` прошли.
- [x] Срез классификатора отправлен коммитом `86ed9b0` в Draft PR #182; Python checks run 1405, CodeQL run 144 и Dependency Review run 72 прошли успешно.
