# 2026-12-06

- Главная страница Dashboard теперь показывает проверяемые показатели магазина, статусы сервисов, предупреждения и последние доступные заказы; данные берутся из существующих read-only API. История не имитируется.
- Связанные браузерные и локальные demo/API тесты: **97 passed**, desktop launcher — **5 passed**; Windows EXE собран, установлен, прошёл smoke-check, хеш сборки записан в `docs/CURRENT_STATE.md`. Ярлык запуска очищается от прежних Python-аргументов. Скриншоты desktop/mobile сохранены в `%TEMP%`. PR #395 объединён с `main` после успешных проверок Python 3.11/3.12, Chromium, Windows build, CodeQL, PowerShell, Dependency Review и Playerok SDK smoke.

- Добавлена нативная Windows-оболочка демо Dashboard на pywebview/WebView2, повторяемая PyInstaller-сборка и пользовательская установка с резервом предыдущей версии и ярлыка.
- Окно сохраняет размер и локальные настройки, пишет ограниченный диагностический журнал и закрывает собственный loopback сервер при выходе. Торговые действия, бот и ASF не запускаются.
- Windows CI собирает приложение и запускает smoke-check; desktop-зависимости добавлены в `pip-audit`.

## 2026-12-06 — отдельное окно Web Dashboard в Windows

- Добавлен необязательный `--app-window`: при наличии Microsoft Edge открывает локальный Dashboard в app-окне с гостевым профилем.
- При отсутствии Edge сохраняется запуск через браузер по умолчанию; стандартный режим launcher не изменён.
- Демонстрационный ярлык Windows запускает изолированный demo, не бота и не ASF.

## 2026-12-06 — обновить Web Dashboard

- Добавлены графитовая оболочка, страницы с группированной навигацией, переключатель светлой темы и сворачиваемое боковое меню.
- Тема, текущая страница и ширина меню сохраняются в браузере; токен доступа не сохраняется.
- Существующие API и доступные read-only действия оставлены на месте; новые торговые функции не добавлялись.
- Браузерные проверки расширены на навигацию страниц, сохранение настроек и большие desktop-размеры.

## 2026-12-06 — останавливать demo после закрытия окна Edge

Обособленный app-window Edge запускается с временным гостевым профилем. Launcher обслуживает локальный HTTP только пока живёт процесс окна; после его закрытия сервер останавливается, временный профиль удаляется. Если Edge недоступен, обычный браузер сохраняет прежний запуск с остановкой по `Ctrl+C`. `tests/test_run_dashboard.py` — **5 passed**, связанный локальный профиль Dashboard — **95 passed**. PR #391 объединён в `main`; все PR и post-merge проверки прошли. Реальные данные и торговые операции не использовались.

## 2026-12-06 — включить прямое добавление единиц в историю склада

История склада учитывает `inventory_units_added`; ID товара читается из пары полей аудита только для системного пространства `inventory`. Регрессионный профиль Dashboard/read model — **116 passed**; сами unit IDs в DTO не входят.

## 2026-12-06 — история складских операций в Web Dashboard

Добавлены read-only SQLite reader и авторизованный `GET /api/inventory/history`; Dashboard показывает ограниченную историю поступлений, резервов и исходов выдачи без ID единиц и произвольного содержимого аудита. Demo endpoint использует синтетическое событие. Браузерная проверка demo прошла; полный Python 3.12 набор — **2804 passed, 3 skipped**. Реальные данные и торговые операции не запускались.

## 2026-12-06 — восстановить sending после crash из encrypted backup

Добавлен fake-only сценарий, который создаёт архив после сбоя адаптера в persisted `sending`, восстанавливает БД и запускает recovery. Попытка становится `unknown`, заказ и единица — ручной проверкой; повторная передача не выполняется. Backup-профиль — **23 passed**, полный набор — **2791 passed, 3 skipped**.

## 2026-12-06 — сохранить quarantine неизвестной fake-выдачи через backup restore

Добавлен fake-only сценарий восстановления архива после результата выдачи `unknown`: после restore заказ остаётся неподтверждённым, резерв и складская единица остаются заблокированы, replay не вызывает адаптер повторно. Профиль backup — **22 passed**; полный Python 3.12 набор — **2790 passed, 3 skipped**.

## 2026-12-06 — проверить restore fake-магазина без повторной выдачи

Первый encrypted backup сценарий проверил восстановление после подтверждённой fake-выдачи; затем добавлен соседний сценарий для неизвестного результата. Совместный профиль `tests/test_runtime_backup.py`: **22 passed**; полный Python 3.12 набор: **2790 passed, 3 skipped**. Реальные данные и торговые операции не использовались.

## 2026-12-06 — добавить on-demand read-only ASF Inventory GET

В `steam_asf.py` добавлен явно вызываемый ASF Inventory GET, который строит точный `/Api/Bot/{bot}/Inventory/753/6` из безопасного command endpoint и отдаёт JSON fixture parser-у. Query string, небезопасный HTTP, неправильный путь и redirect отвергаются; используется timeout и существующий Authentication header. Deployment manifest обновлятора включает parser. Targeted HTTP/parser/reader/updater профиль — **79 passed**, полная Python 3.12 регрессия — **2788 passed, 3 skipped**. Метод не подключён к runtime и не меняет склад/выдачу. HTTP проверяется только fake responses. Откат — удалить GET wrapper, запись parser в deployment manifest и связанные тесты/документацию.
## 2026-12-06 — добавить fixture-only ASF Inventory parser

Зафиксирован безопасный ASF 7.0.1.0 JSON контракт и добавлен чистый parser, который преобразует ровно один выбранный bot inventory в существующий Steam page формат. Неверные/неполные ответы, `null`-коллекции и чужой app/context отвергаются без выдачи частичного результата. Parser не выполняет IPC, не подключён к runtime и не заявляет SteamID64 account binding. Targeted parser+reader tests — **62 passed**; полная Python 3.12 регрессия — **2780 passed, 3 skipped**. Откат — revert parser, fixture, тестов и документации. Реальная ASF, бот, Steam и внешние операции не запускались.

## 2026-12-06 — объединить read-only заказы Web Dashboard в main

PR #378 объединил снимки заказов SQLite и локальные журналы FunPay/Playerok в единый read-only список и добавил безопасную историю операций. Merge-коммит `6b07fd8b9eedf8175e62d8b749de7e50c9c15cb4`; все 8 PR checks и post-merge Python checks/CodeQL прошли. Локальный Chromium smoke деморежима — **5 passed**, Desktop/Mobile скриншоты просмотрены. Демо-сервер остановлен; бот, ASF, площадки и торговые операции не запускались. Откат — revert merge-коммита PR #378.
## 2026-12-06 — не показывать устаревшую причину у завершённого FunPay-заказа

Независимое ревью выявило, что `manual_review_reason` мог оставаться в журнале после перевода заказа в `completed`; Dashboard теперь использует эту причину только для состояний проверки. Регрессионный тест проверяет, что завершённый заказ не показывает её как текущую. Тест сначала падал на старом поведении, затем профиль `tests/test_dashboard_orders.py` прошёл (**12 passed**); полная Python 3.12 регрессия — **2764 passed, 3 skipped**. `compileall`, pyflakes и `git diff --check` прошли. GitHub CI коммита `7edac01` прошёл для Python 3.11/3.12, Chromium Dashboard, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Откат — revert коммита исправления. Изменены только read-only проекция, тест и документация; ledger не переписывался, бот, ASF и торговые операции не запускались. Изменение находится в Draft PR #378 и не объединялось в `main`.

## 2026-12-05 — активный раздел боковой навигации Dashboard

PR #376 выделяет раздел по позиции прокрутки и выставляет `aria-current="location"`. После успешной загрузки данных активен пункт «Главная»; клик по ссылке обновляет его сразу, прокрутка синхронизирует выделение. Сохранены sticky-меню Desktop, горизонтальное Mobile-меню и существующая авторизация. Dashboard профиль — **86 passed**; `tests/test_dashboard_browser.py` — **5 passed**. Desktop/Mobile screenshots просмотрены; `py_compile`, pyflakes и `git diff --check` прошли. PR #376 объединён в `main` коммитом `ce8aa40df39682ac60be6302defd983ca43fa309`; post-merge Python 3.11/3.12, Dashboard browser, PowerShell, Playerok SDK smoke и CodeQL прошли. Откат — revert merge PR #376. API, бот, ASF и торговые операции не запускались.

## 2026-12-05 — показывать свежесть heartbeat в локальной панели

Standalone Dashboard читает только метаданные `bot_heartbeat.json` из выбранного каталога данных и сообщает свежесть heartbeat. Отсутствующий файл оставляет состояние неизвестным; повреждённый или небезопасный файл выдаёт общую ошибку. PID, revision и пути не выводятся. Компонент не проверяет Telegram API, не управляет и не перезапускает процесс. Профиль `tests/test_local_system_status.py tests/test_dashboard_local.py tests/test_system_status.py tests/test_web_dashboard_status.py` — **107 passed**; браузерный профиль — **4 passed**; `py_compile`, pyflakes и `git diff --check` прошли. PR #374 объединён в `main` коммитом `c7dac828c9ac050e52bc87c864fffd4222959a54`; post-merge Python 3.11/3.12, браузер, PowerShell, Playerok SDK smoke и CodeQL прошли. Откат — revert merge PR #374. Бот, ASF, пользовательские данные и внешние операции не запускались.

## 2026-12-05 — показывать состояние резервной копии в локальной панели

Локальный read-only Dashboard передаёт `CARDBOT_BACKUP_DIR` в существующий reader состояния и показывает дату последнего `.scbkp`. При отсутствии настройки состояние остаётся неизвестным; архивы не открываются, запуск/проверка резервного копирования не выполняются, имя файла и путь не раскрываются. Профиль `tests/test_dashboard_local.py tests/test_local_system_status.py tests/test_system_status.py tests/test_web_dashboard_status.py` — **103 passed**; браузерный профиль — **4 passed**; `py_compile`, pyflakes и `git diff --check` прошли. PR #371 объединён в `main` коммитом `508706a0ad48084b6695ecd24c72d2769d1b6b42`; post-merge Python 3.11/3.12, браузер, PowerShell, Playerok SDK smoke и CodeQL прошли. Откат — revert merge PR #371 и удалить подключение компонента и его проверку. Бот, ASF, данные и внешние операции не запускались.

## 2026-12-05 — системные настройки Web Dashboard только для чтения

В навигации появились «Система», «Аналитика» и «Настройки». За Bearer-токеном `GET /api/settings` показывает безопасный режим запуска, источник данных и выключенные внешние подключения, автовыдачу и изменения цен/лотов. Режим выбирается только точками запуска demo/local; неизвестные значения отклоняются. Endpoint не читает конфигурацию/credentials и не показывает пути. Профиль Dashboard — **84 passed**, проверка неверного режима — **1 passed**; полная регрессия — **2739 passed, 3 skipped**. Откат — убрать endpoint, раздел настроек и параметр режима из `web_dashboard.py`, `dashboard_demo.py`, `dashboard_local.py` и соответствующие тесты. bot/ASF, площадки и торговые операции не запускались.
## 2026-12-05 — автозагрузка изолированной демоверсии Dashboard

При запуске демо Dashboard автоматически открывает только синтетические данные заказов, каталога, склада, финансов, рынка, сравнения поставщиков и журналов. Фиксированный демо-токен добавляется только в HTML демо-сервера; локальный режим по-прежнему требует обычной авторизации. Бизнес-операции не выполняются. Проверки: профиль Web Dashboard — **82 passed**, `py_compile` и `git diff --check` прошли. Откат — убрать флаг автозагрузки из `dashboard_demo.py` и связанную обработку демо-флага в `web_dashboard.py`.

## 2026-12-05 — подсказка о прокрутке таблиц на мобильном Dashboard

На узких экранах появилась короткая подсказка о горизонтальной прокрутке таблиц; на широких экранах она скрыта. Браузерный тест прошёл RED до правки и GREEN после неё. Профиль Web Dashboard (`test_dashboard_browser.py`, `test_web_dashboard_status.py`, `test_dashboard_demo.py`, `test_dashboard_local.py`) — **82 passed**. Свежий mobile screenshot просмотрен. Демо остаётся изолированным; бот, ASF и внешние операции не запускались.

## 2026-12-05 — уточнить слияние PR #132 в main

Обновлено описание текущего состояния: PR #132 действительно объединён в `main` коммитом `405b60290f863913545a59087905fa02d199efd1`, post-merge Python checks и CodeQL прошли. Исторический NO-GO для реальной торговли сохраняется. Изменение только документальное; проверка — `git diff --check`. Откат — убрать эту запись.

## 2026-12-05 — поиск и страницы финансовой аналитики

Таблицы финансов по товарам, площадкам и поставщикам получили поиск по названию и постраничное отображение. Ядро отдаёт до 100 агрегированных строк на каждую группировку; UI показывает ограничение, если список обрезан. Записи и цены не меняются.

## 2026-12-05 — резервный порт Web Dashboard

При занятом порте 8765 launcher автоматически выбирает свободный временный порт для demo и local режимов. Явные пользовательские порты не меняются. Тесты покрывают оба режима и проверяют, что ошибка конфликта на заданном вручную порте сохраняется.

## 2026-12-05 — обновить согласованные зависимости

Обновлены `coverage` 7.18.0, `curl_cffi` 0.17.0 и `setuptools` 84.2.1 в `requirements-lock.txt`. Отдельные обновления Dependabot прошли CI; совместный PR #342 также прошёл Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Runtime, секреты и торговые операции не затрагивались. Откат — вернуть три прежние фиксации из родительского коммита.

## 2026-12-05 — обновить Node.js 24 GitHub Actions

Workflow переведены на `actions/checkout@v7`, `actions/setup-python@v7` и `actions/upload-artifact@v7`. Контрактный тест проверяет минимальные поддерживаемые major-версии и не блокирует безопасное обновление до более новых. До исправления точный контракт падал на CI Dependabot PR #327–329; целевой набор `tests/test_github_action_runtime_contract.py` — **2 passed**, полная Python 3.12 регрессия — **2706 passed, 3 skipped** за 160,43 с, `git diff --check` прошёл. GitHub CI проверит объединённый набор на PR. Изменения не запускают торговый runtime и не меняют его настройки.

## 2026-12-05 — согласовать версии Pydantic

В `requirements-lock.txt` обновлены парой `pydantic==2.14.4` и `pydantic_core==2.50.5`, поскольку отдельные PR #330 и #331 ломали тестовую установку. PR #343 прошёл Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Runtime, секреты и торговые операции не затрагивались. Откат — вернуть обе фиксации из родительского коммита.

## 2026-12-05 — синхронизировать интеграционную ветку с main

PR #339 синхронизировал интеграционную ветку с `main` (merge-коммит `d763d68`): актуальные файлы Web Dashboard и тесты сохранены, fake-сценарий Supplier Vault не потерян. Полная локальная регрессия — **2705 passed, 3 skipped** за 161,06 с. PR CI и post-merge Actions (Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL, Dependency Review) прошли. Сверка дерева оставила относительно `main` только 5 файлов Supplier Vault. Бот, ASF, реальные площадки, секреты и рабочие данные не затрагивались. Откат PR #339 — revert merge-коммита `d763d68`.

## 2026-12-04 — ограничить журнал Plugin SDK

Транзакционный plugin manager оставляет последние 1000 записей аудита; при новой операции старейшая строка удаляется в той же транзакции. До изменения новая регрессия показывала 1002 строки после 1001 перехода и установки; после фикса focused профиль `tests/test_plugin_manager.py` — **14 passed**. Полный `py -3.12 -m pytest -q` — **2681 passed, 3 skipped**; compileall, целевой pyflakes и `git diff --check` прошли. GitHub CI для PR запускается после push. Старые записи сверх лимита намеренно не сохраняются; runtime и выполнение плагинов не менялись.
## 2026-12-04 — защитить интеграционную ветку проверками GitHub

Для `codex/publish-local-changes-2026-11-30` включены обязательный PR, актуальность базовой ветки, шесть реально работающих CI проверок, запрет force push/удаления и применение правил к администраторам; обязательные одобрения остаются равны нулю. Настройка подтверждена GitHub API. На merge SHA `9d62c22eaed065b85303100915df2c9c4e97afc6` Python checks, CodeQL и Dependency Review прошли; PR-triggered дубли Python/CodeQL пропущены настройкой CI. `main`, runtime и рабочие данные не менялись.

## 2026-12-04 — зафиксировать CI Azure Key Vault после интеграции

Проверены результаты PR #314 и точного merge SHA `9fb53d62ab65e7237440e08d10345738d5259a82`: PR Python 3.11/3.12, PowerShell, Playerok SDK smoke и CodeQL прошли; Dependency Review run [47286403339](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286403339) прошёл до слияния. На integration SHA Python checks run [47286897226](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286897226) и CodeQL run [47286897174](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286897174) прошли. Dependency Review workflow настроен только на `pull_request`, поэтому post-merge запуска для него нет. Это документальная правка: Azure, бот, реальные ключи и runtime не запускались.

## 2026-12-04 — read-only ключи Supplier Vault из Azure Key Vault

Добавлен opt-in источник на Azure Managed Identity; текущий Windows Credential Manager остаётся источником по умолчанию. Loader читает только конкретные именованные secrets, проверяет все перечисленные версии ключей и отказывает при отсутствующей версии, некорректном Base64/длине или ошибке Azure. URL ограничен публичным `*.vault.azure.net`; SDK optional и закреплён отдельным lock-файлом. Бот и импорт vault не подключены к фабрике, Azure-запросы и реальные ключи не использовались. Локально: полный набор Python 3.12 — 2660 passed, 2 skipped; `pip-audit` для основного, Windows runtime и Azure lock-файлов — без известных уязвимостей; `git diff --check` пройден. CI, CodeQL, Dependency Review и post-merge проверки ожидают Draft PR. Откат — revert PR/коммита; Azure, бот и runtime не запускались.

## 2026-12-04 — отклонять непарные surrogate в общих marketplace ID

Общий marketplace-проектор Playerok теперь отклоняет U+D800–U+DFFF в ID заказа и товара до создания общего заказа. Четыре новых синтетических случая до изменения принимались; после — профиль `tests/test_marketplace_order_adapter.py`: **33 passed**, полная Python 3.12 регрессия: **2643 passed, 2 skipped**. Реальные площадки, бот, Steam/ASF, рабочие данные и выдача не запускались. Откат — убрать проверку диапазона surrogate и соответствующие тесты.

## 2026-12-04 — отклонять непарные surrogate в callback ID Playerok

Нормализатор Playerok callback отклоняет кодовые точки U+D800–U+DFFF в `deal_id` и `item_id` до UTF-8-кодирования и сохранения события. RED: **2 failed** с `UnicodeEncodeError`; профиль `tests/test_playerok_event_adapter.py` — **13 passed**; полная Python 3.12 регрессия — **2637 passed, 2 skipped**. `compileall`, целевой `pyflakes` и `git diff --check` прошли. GitHub Actions для PR #312: Python 3.11/3.12, PowerShell и Playerok SDK smoke — run `47278306306` **success**; CodeQL — `47278306351` **success**; Dependency Review — `47278306331` **success**. Площадки, бот, Steam/ASF, рабочий ledger и выдача не запускались; `main` не менялась. Откат — убрать проверку диапазона surrogate и новые тесты.

## 2026-12-04 — отклонять Unicode-разделители в callback ID Playerok

Нормализатор Playerok callback теперь отклоняет C1 controls и U+2028/U+2029 в `deal_id` и `item_id` до записи события в durable inbox. RED: **6 failed** на синтетических значениях; профиль `tests/test_playerok_event_adapter.py` — **11 passed**; полная Python 3.12 регрессия — **2635 passed, 2 skipped**. `compileall`, целевой `pyflakes` и `git diff --check` прошли. GitHub Actions для PR #311: Python 3.11/3.12, PowerShell и Playerok SDK smoke — run `47275948252` **success**; CodeQL — `47275948298` **success**; Dependency Review — `47275948283` **success**. PR объединён в integration коммитом `cb764968`; post-merge Python checks `47276815727` и CodeQL `47276815795` прошли. Live Playerok, рабочий ledger, бот, Steam/ASF и выдача не запускались; `main` не менялась. Откат — вернуть предыдущие фильтры и убрать тесты.

## 2026-12-04 — продолжать Playerok сверку после точного повтора сделки

Начальная read-only пагинация теперь пропускает идентичный нормализованный снимок уже увиденной сделки и продолжает чтение страниц; повторный callback не отправляется. Если итоговое число уникальных сделок всё ещё не совпадает с `total_count`, сверка остаётся неполной; конфликтующий снимок по-прежнему останавливает проход. Playerok monitor профиль — **67 passed**, полная Python 3.12 регрессия — **2629 passed, 2 skipped**. GitHub Actions для PR #310: Python 3.11/3.12, PowerShell и Playerok SDK smoke — run `47273774306` **success**; CodeQL — `47273774229` **success**; Dependency Review — `47273774290` **success**. PR squash-слит только в integration коммитом `5941d4f`; post-merge Python checks `47274696631` и CodeQL `47274696652` прошли. Реальная площадка, бот, Steam/ASF и выдача не запускались; `main` не менялась. Откат — вернуть ранний отказ на точном повторе и удалить новую регрессию.

## 2026-12-04 — отклонять разделители в marketplace ID

Общий marketplace-проектор теперь закрывает проекцию Playerok-заказа, если order ID или product ID содержит C0/C1 control либо Unicode-разделитель строк U+2028/U+2029. До исправления все 6 синтетических случаев проходили как валидные ID; после — профиль `tests/test_marketplace_order_adapter.py`: **27 passed**, полная Python 3.12 регрессия: **2628 passed, 2 skipped**. Pyflakes, compileall и `git diff --check` прошли. Тесты не вызывали площадки, бот, Steam/ASF или выдачу. `main` не менялась; откат — revert проверки, тестов и этого описания.

## 2026-12-04 — разрешить safety-переходы снимков заказов

Таблица переходов SQLite CAS-снимка теперь разрешает ручную проверку из нетерминальных состояний и `sending → delivery_uncertain`; недопустимый `paid → delivery_uncertain` остаётся отклонённым. Точечный профиль — **79 passed**, полная регрессия Python 3.12 — **2622 passed, 2 skipped**. PR #307 объединён в integration (`d8c6fe7`); pre-merge Python/CodeQL/Dependency Review прошли, post-merge Python и CodeQL были пропущены защитой от дублирующих запусков, Dependency Review прошёл. Использовалась временная SQLite, runtime не запускался; `main` не менялась.

## 2026-12-04 — повторно проверить контракт LittleFox `delivery_data`

Текущая официальная [документация LittleFox API](https://littlefox-api.ru/docs?lang=ru) по `GET /api/v1/orders/{id}` описывает `delivery_data` как одну непрозрачную строку и не документирует представление нескольких единиц при `quantity > 1`. Код и fixture не менялись; multi-unit импорт остаётся закрытым. Проверялась только публичная документация, API и покупки не вызывались. `git diff --check` прошёл; тесты не запускались, поскольку код/контрактная fixture не менялись.

## 2026-12-04 — безопасно обрабатывать конфликт статусов Playerok

Несовпадающие `platform_status` и терминальные `fulfillment_status` (`sent`, `confirmed`, `rolled_back`) теперь переводят нормализованный заказ в ручную проверку. Добавлен тест для конфликта `paid`/`sent`; профиль — **21 passed**, полный набор Python 3.12 — **2619 passed, 2 skipped**. PR #304 объединён в integration (`7c43de8`); post-merge Python checks `47254973333` и CodeQL `47254973324` прошли. Реальная площадка и runtime не затрагивались, `main` не менялась.

## 2026-12-04 — проверить конфликт общего склада между площадками

Добавлена конкурентная регрессия для FunPay и Playerok через два независимых SQLite-подключения: физическую единицу может получить только один заказ и его marketplace identity сохраняется. Профиль резерва — **17 passed**, полная Python 3.12 регрессия — **2618 passed, 2 skipped**. Торговая логика и runtime не менялись.

## 2026-12-04 — безопасно загружать Supplier Vault только по opt-in

Добавлена фабрика runtime keyring: unset/`0` не читают Credential Manager; включение возможно только точным `STEAM_CART_SUPPLIER_VAULT_ENABLED=1`, с обязательной SQLite store и явной политикой доступа. Ошибки keyring закрывают путь. Фабрика пока не подключена к Telegram-боту и импорту; реальный runtime не менялся. Тесты vault/runtime: **55 passed**; compile, целевой pyflakes и diff-check прошли. PR #301 влит в integration как `ed028fe`; pre-merge Python 3.11/3.12, PowerShell, Playerok smoke, CodeQL и Dependency Review прошли; post-merge Python `47249873605`, CodeQL `47249873625` и Dependency Review `47249883563` также прошли. `main` не менялась.

## 2026-12-04 — уточнить статус защищённого импорта поставок

Убрано противоречие в `docs/SUPPLIER_SDK.md`: актуальная SQLite schema — v11; facade принимает цифровой материал только через vault и привязанный decoder, а открытый импорт caller-provided `unit_id` запрещён. Изолированный путь соответствует критериям Issue #150; runtime-подключение намеренно отсутствует, multi-unit формат LittleFox без подтверждённого контракта отклоняется. Полный кодовый CI на `6540600` прошёл (Python checks `47246319613`, CodeQL `47246319577`, Dependency Review `47246327490`); документационная правка проверена `git diff --check`, тесты повторно не запускались.

## 2026-12-04 — подключить runtime-реестр поставщиков и opt-in монитор

Добавлены строгий `SUPPLIER_PROVIDERS_JSON` (до 32 записей, JSON schema allowlist, duplicate detection, limit 16 КиБ, защита от глубокой вложенности, redaction секретов) и поддержка `adapter=default|littlefox`; прежние `SUPPLIER_*` env-настройки продолжают работать, одновременная конфигурация запрещена. Telegram `/suppliers` показывает нумерованные настройки без секретов, `/supplier_catalog НОМЕР` выполняет явный read-only запрос выбранного каталога. Telegram/Web snapshot читает независимые hash-привязанные статусы; runtime health-директория добавлена в Git ignore и denylist.

Добавлен `SupplierHealthMonitor`: без `monitor_interval_seconds` сетевых запросов нет. При явном интервале 900–86400 секунд и запущенном владельцем боте он выполняет только bounded first-page HTTPS GET с лимитом 128 КиБ, запретом redirects, коротким deadline и общим lock с ручной проверкой. Ожидание lock отменяется при shutdown, после сигнала новый GET не начинается. Worker входит в lifecycle бота. Если интервал конфигурации изменён во время работы, новый интервал применяется на следующем цикле, а старое расписание не задерживает проверку. Тесты: профиль монитора — **4 passed**, полный набор Python 3.12 — **2606 passed, 2 skipped**. На кодовом SHA `c0f9475` успешно прошли Python checks (Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke; Actions `47238647673`) и CodeQL (`47238679049`). Dependency-файлы не менялись; Dependency Review повторно не запускался. Внешние API, бот, ASF, закупки, импорт, цены и выдача не запускались. Откат — revert исправления расписания; прежние single-provider env-настройки и runtime health-файл продолжают читаться.

## 2026-12-04 — раздельное состояние API поставщиков

Добавлены функции хранения/чтения отдельных последних наблюдений для до 32 read-only конфигураций поставщика. Путь строится по SHA-256 отпечатку; имена, endpoint, query, credentials и данные каталога не сохраняются. Повторные конфигурации отклоняются. Общий snapshot принимает их как отдельные компоненты для Telegram/Web. Функции не выполняют HTTP и пока не подключены к runtime-конфигурации: активным остаётся существующий единственный поставщик. Профиль supplier health/system status — **39 passed**; вместе с Telegram/Web status и каталогом — **174 passed**. `py_compile`, `pyflakes` и `git diff --check` прошли. Внешние API и процессы не запускались. Откат — удалить новые функции, параметр snapshot и тесты; формат существующей runtime-записи не меняется.

## 2026-12-04 — подтвердить исправление CodeQL в интеграционной ветке

Проверка PR #294 включена в `codex/publish-local-changes-2026-11-30` squash-коммитом `44249e7`. На обновлённом head PR #132 (`44249e7`) CodeQL сообщил «No new alerts in code changed by this pull request»; Python checks 3.11/3.12, PowerShell, Playerok SDK smoke и Dependency Review прошли (Actions `47207209343`, `47207209242`, `47207221153`, CodeQL check `144615074157`). Полный локальный набор на этой базе — **2554 passed, 2 skipped**. PR #132 оставлен Draft; `main` не изменялась. Бот, ASF и реальные операции не запускались.

## 2026-12-04 — заменить regex числового параметра Web Dashboard

После CodeQL alert в изменённом `/api/pricing-preview` проверка десятичного параметра заменена на ограниченный линейный разбор ASCII-цифр и максимум одной точки. Добавлены тесты корректных значений, Unicode-цифр, неверных форматов и граничной длины. Целевой набор Web Dashboard/цен — **74 passed**; полный Python 3.12 набор на актуальной интеграционной базе — **2554 passed, 2 skipped**; compileall, целевой pyflakes и `git diff --check` прошли. На синхронизированном коммите `eff3df5` прошли CodeQL, Python checks 3.11/3.12, PowerShell, Playerok SDK smoke и Dependency Review (Actions `47205657355`, `47205657173`, `47205657153`); для ветки нет открытых CodeQL alerts. Внешние API, цены, лоты, бот и ASF не затрагивались. Откат — вернуть regex и удалить прямые тесты валидатора.

## 2026-12-04 — уточнить вероятную причину сбоя ASF V7

Сверены даты официальных релизов ASF V7.0.0.11, ASFFreeGames v1.9.0 и ASFAchievementManager 1.1.0.0. Changelog ASF V7 прямо описывает несовместимые изменения plugin API; у ASFFreeGames не найден более новый официальный V7-релиз, поэтому его несовместимость наиболее вероятно объясняет зарегистрированный `TypeLoadException`, но имя отсутствующего типа неизвестно. Удалён повторный раздел о .NET 11: основное требование уже описано выше в `docs/ASF_INTEGRATION.md`. Проверка: `git diff --check`; ASF, плагины и бот не запускались.

## 2026-12-03 — проверить резервирование через отдельные процессы

Добавлены fake regression для двух отдельных процессов Python, одновременно резервирующих последнюю единицу SKU и один и тот же набор из пяти точных Steam asset ID. В каждой гонке только один процесс получает резерв; после переоткрытия база целостна и единицы заняты ровно один раз. Профиль — **93 passed**. Используются `multiprocessing` spawn и временная SQLite; площадки, runtime и выдача не вызываются.

## 2026-12-03 — закрепить официальный LittleFox delivery contract

Добавлены минимальная fixture публичной OpenAPI v1.2.1 и регрессионный тест: `quantity` допускает 1–100, а `delivery_data` определено как непрозрачная `string|null` без схемы отдельных единиц. Документация источников и инструкция проверок обновлены. Decoder остаётся ограничен `quantity=1`; для количества больше одного нужен подтверждённый контракт товара. Профиль decoder/контракта — **9 passed**; реальные API и закупки не вызывались. Откат — удалить fixture, тест и соответствующие записи документации.

## 2026-12-03 — read-only источник Steam-сессий по профилям

- Добавлен изолированный loader для файлов `<SteamID64>.json`, без записи и миграции legacy session-файла.
- Сессия проходит проверку соответствия профиля и текущий validator `SteamSessionRegistry`; ошибки не включают cookie.
- Проверка профиля: **10 passed**; полная Python 3.12 регрессия — **2503 passed, 2 skipped**. Источник не подключён к runtime и не выполняет реальные Steam операции.

## 2026-12-03 — сценарное ценообразование DRY RUN в Telegram

- Добавлены `/pricing_scenario` и кнопка в «Инструменты»; интерфейс вызывает общий builder Web Dashboard для safe/competitive расчёта по локальному каталогу и сохранённой истории рынка.
- Параметры не сохраняются, а цены, лоты, аудит и внешние API не меняются; сообщение ограничено по длине и показывает агрегированный market minimum с датой снимка.
- Проверка TDD: новый профиль Telegram-команды — **11 passed**; совместный Telegram/Web/market/pricing профиль — **113 passed**; полный Python 3.12 набор — **2485 passed, 2 skipped**. Compileall и diff-check прошли. PR #272 (`55b7a06`) объединён в integration squash-коммит `a5f2765`; PR и post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли (PR runs `47113706848`, `47113706787`, `47113706792`; post-merge runs `47114297356`, `47114297353`). `main` не изменялась.

## 2026-12-03 — предпросмотр ценообразования в Web Dashboard

- Добавлены чистый сценарный builder и авторизованный маршрут `/api/pricing-preview`; интерфейс позволяет временно задать режим, маржу, комиссии и максимум изменения 0–100%.
- `safe` и `competitive` используют существующую финансовую модель; конкурентный расчёт требует сохранённый снимок рынка в той же валюте.
- Параметры не сохраняются, результат остаётся DRY RUN и не меняет цены/лоты.
- Целевой набор — **99 passed**; полная Python 3.12 регрессия — **2474 passed, 2 skipped**; updater import-closure, compileall, целевой pyflakes и diff-check прошли. После первого прогона Windows manifest был расширен новым модулем, затем полная регрессия повторно прошла. PR #270 (`b5a7897`) объединён в integration squash-коммит `22a7fed`; PR и post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. `main` не изменялась.

## 2026-12-03 — рыночные снимки в Web Dashboard

- Добавлены агрегатор сохранённой локальной истории и авторизованный endpoint `GET /api/market` с русской таблицей.
- Ответ ограничен по числу товаров, полям и размеру; ID предложений, продавцы и источники не передаются. Сравнение цены выключается при разной валюте.
- Сетевые сканеры, изменение цен/лотов, склад и реальные торговые операции не запускались.
- Целевой набор — **65 passed**; полная Python 3.12 регрессия — **2454 passed, 2 skipped**; compileall, целевой pyflakes и diff-check прошли. PR #269 (`521b64a`) объединён в integration squash-коммит `1630907`; PR и post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли.

## 2026-12-03 — Web Dashboard: read-only список заказов

- Добавлены `GET /api/orders` и русскоязычная таблица снимков торгового ядра с фильтрами по площадке и состоянию.
- SQLite reader использует `mode=ro`, проверяет версию/целостность схемы и ограничивает выборку 100 строками; API не раскрывает резервы, данные выдачи, ключи идемпотентности или audit.
- Проверки: 33 целевых и 2427 полных теста прошли (2 пропущено); compileall, целевой pyflakes и `git diff --check` прошли. PR #264 объединён в integration коммитом `be54fb3`; PR-проверки и post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. Post-merge runs: `47090726781`, `47090726672`.

## 2026-12-03 — исправить инструкцию подключения FunPay

- Документация теперь использует `/fp_set_key` для настройки Golden Key; `/fp`, `/fp status` и `/fp_status` указаны как read-only команды.
- Уточнено, что при неудачном удалении командного сообщения ключ не сохраняется, а повторная диагностика выполняется read-only командами.
- Проверки: `tests/test_funpay_readonly_commands.py` — **67 passed**; `git diff --check` прошёл. Код и рабочие данные не менялись.

## 2026-12-03

- PR #260 (`91350b1`) убрал повторные push+PR проверки рабочих веток и объединён в integration коммитом `89a51b9`. Post-merge запуск обнаружил повтор через head открытого PR #132; guards в PR #261 (`0e57e98`) объединили в `2a5f378`. На merge SHA Python checks и CodeQL прошли (`47079284461`, `47079284370`), duplicate jobs PR #132 пропущены (`47079294702`, `47079294818`), Dependency Review прошёл (`47079294696`). Локальная полная регрессия — **2406 passed, 2 skipped**.
- Загрузчик Steam-профилей использует общий валидатор SteamID64 и пропускает числовые ID вне диапазона личного аккаунта. Добавлена регрессия для ранее принимаемого невалидного значения. Все Steam-тесты — **189 passed**, полный Python 3.12 набор — **2404 passed, 2 skipped**. PR #258 (`4cfc144`) объединён коммитом `ca9e08f`; PR и post-merge CI прошли. Рабочие данные и внешние операции не затронуты.
- Загрузчик конфигурации Steam теперь отказывает при повторе SteamID64 или ASF-профиля между допустимыми профилями; добавлены две регрессионные проверки. Steam-конфигурация/панель/маршрутизация/сессии/резерв — **39 passed**, полный набор Python 3.12 — **2403 passed, 2 skipped**. PR #256 (`4eab995`) объединён коммитом `b419fa9`; PR и post-merge CI на Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. Данные и торговые действия не затрагивались.
- Закрыто преобразование непроверенного FunPay lot candidate в количество комплектов; preview остаётся read-only. PR #254 и post-merge CI на `8552b4d` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review.

## Исправить путь данных в инструкции FunPay

- Документация теперь использует фактическое имя переменной `CARDBOT_DATA_DIR`; тест сверяет инструкцию с runtime-кодом.
- Из таблицы рисков удалены два устаревших замечания: ошибка имени переменной исправлена, а Windows-установка уже использует закреплённый runtime lock.
- Проверка: `py -3.12 -m pytest -q tests/test_updater_deployment_manifest.py` и `git diff --check`. Откат — вернуть документационные строки и убрать контрактный тест; код и runtime-состояние не менялись.
## Обновить GitHub Actions до Node.js 24

- В workflow проверки Python обновлены `actions/checkout` до v5 и `actions/setup-python` до v6; в ручном рабочем процессе Cloud Codex обновлены checkout до v5 и upload-artifact до v6.
- Добавлен регрессионный контракт, запрещающий возврат известных Node.js 20 major-версий этих действий в workflow-файлы.
- Официальные примечания издателей подтверждают среду выполнения Node.js 24 для checkout v5, setup-python v6 и upload-artifact v6. Рабочие процессы выполняются на управляемых GitHub runners; production и торговые операции не затрагиваются.
- Риск: закреплены только major-версии actions, поэтому издатель может выпускать совместимые обновления в пределах major. Откат — вернуть версии действий в двух workflow и удалить тест контракта; откат не требует изменения данных.

## 2026-12-03 — уточнять конфликт Playerok deal ID при сверке

- Сверка сохраняет нормализованный снимок статуса, товара, названия лота и чата для каждого уникального `deal_id`. Идентификатор, повторившийся с конфликтующими данными, теперь получает причину `ConflictingDuplicateDeal`.
- Точный повтор по-прежнему блокирует начальную сверку как неполная страница: он не выкидывается из проверки `total_count`, а listener не запускается при неполном результате.
- Playerok профиль — **134 passed**; полная Python 3.12 регрессия — **2376 passed, 2 skipped**; compileall, целевой pyflakes и `git diff --check` прошли. Проверялись только синтетические страницы API. PR #242 включён в integration commit `34d17c7`; post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли.

## 2026-12-03 — проверять пятиединичный комплект в fake-магазине

- Добавлен сквозной сценарий пяти оплаченных синтетических единиц: очередь переживает остановку из-за пустого склада, затем после переоткрытия SQLite получает fake-пополнение через encrypted vault и выдаёт комплект один раз.
- Проверены replay оплаты, целостность, отсутствие fake-материалов в SQLite и журнале закупок, а также redaction аудита. Fake-магазин/SQLite профиль — **119 passed**; полная Python 3.12 регрессия — **2372 passed, 2 skipped**; `py_compile` и `git diff --check` прошли.
- Тест использует отдельную документированную JSON-схему fake-поставщика; это не подтверждает и не меняет формат LittleFox. PR #240 объединён в integration коммитом `16547db`; Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли также после merge. Реальные API и операции не выполнялись; `main` не менялась.

## 2026-12-03 — проверять восстановление зашифрованных поставок

- Добавлен standalone read-only verifier для закрытого SQLite schema v11. Он проверяет структуру копии, наличие версий keyring и AEAD/HMAC всех защищённых партий, не раскрывая поставочные ID или цифровой материал.
- Неверный/отсутствующий ключ, изменённый ciphertext, legacy незашифрованные receipts, sidecar и неподдерживаемая схема закрывают проверку. Исходная копия остаётся неизменной; тесты используют временную SQLite и фиктивные ключи.
- Целевой профиль — **109 passed**, полный Python 3.12 — **2371 passed, 2 skipped**. Compileall, pyflakes изменённых файлов и `git diff --check` прошли. PR #238 на `82e93f6` и post-merge CI integration SHA `7405233` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. Bulk rotation, production key delivery и runtime integration не реализованы; `main` не менялась.

## 2026-12-03 — добавить изолированную авторизацию ручной сверки

- Добавлен фасад ручной сверки с внедрённым fail-closed checker администратора и закрытым перечнем read-only категорий внешней проверки.
- Audit JSON фиксирует числовой ID оператора и категорию источника, не копируя provider/reference или свободный текст. SQLite schema не менялась.
- Фасад не подключён к Telegram/runtime и не обращается к внешним системам. Ручное подтверждение остаётся ответственностью доверенного оператора.
- Локально: целевые SQLite/reconciliation — **86 passed**, полный набор Python 3.12 — **2275 passed, 2 skipped**. `compileall`, целевой pyflakes и `git diff --check` прошли. GitHub Actions для кода `a3228ac` завершились успешно: Python checks runs **47008273477** и **47008227518**, CodeQL run **143919406392** и Dependency Review **47008273480**; Python 3.11/3.12, PowerShell и Playerok SDK smoke прошли.

## 2026-12-03 — вручную сверять неопределённую выдачу

- Добавлен явный переход `unknown → delivered/failed`, требующий совпадающей сохранённой пары внешнего provider/reference. Точная повторная сверка идемпотентна; другое значение или состояние отклоняется.
- Подтверждённый успех атомарно потребляет `reservations.unit_count`; подтверждённый отказ сохраняет резерв в ручной проверке, без автоматического освобождения или повтора.
- Исправлена проверка числа физических единиц при фиксации обычной выдачи и восстановлении прерванной выдачи: сравнение выполняется с `unit_count`, а не с количеством комплектов. До исправления тест воспроизводил ошибку на одном комплекте из пяти карточек.
- Используются только временная SQLite и синтетические ID; runtime и внешние API не вызываются. Профиль SQLite/резервов/контрактов/поставок: **138 passed**; полный Python 3.12 набор — **2262 passed, 2 skipped**. `compileall`, целевой pyflakes и `git diff --check` прошли. GitHub Actions для `1c1c83d39562ee2660ff25fbbee76c653b8a47b9`: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review — **PASS**. Проверку полномочий и достоверности внешнего результата должен выполнить будущий вызывающий административный слой; store к runtime не подключён.

## 2026-12-03 — повторно проверить статус Playerok на актуальной интеграции

- Сохранён read-only показ нормализованного состояния monitor в Telegram и Web Dashboard после объединения с текущими изменениями Plugin SDK.
- Целевой профиль status/Telegram/Web — **90 passed**; полный Python 3.12 набор — **2365 passed, 2 skipped**; compileall и diff-check прошли.
- Используются только in-memory состояние и тестовые подмены. GitHub Actions PR #236 на `7b1f34d` и post-merge проверки интеграционного SHA `a70d5a9` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. PR #236 объединён в интеграционную ветку; `main` (`b544c53`), реальные API, продажи и выдача не затрагивались.

## 2026-12-03 — сохранять внешнюю ссылку выдачи в торговом ядре

- Схема SQLite v11 добавляет пару `external_provider` / `external_reference` к durable попытке выдачи. Первая привязка атомарна, точный повтор идемпотентен, замена пары и её повторное использование другим intent отклоняются.
- Ссылка читается после перезапуска и сохраняется при переходе `sending → unknown`, чтобы оператор мог сверить уже созданную внешнюю операцию без автоматического повтора. В аудит пишется только внутренний ID выдачи; provider и внешний reference туда не копируются.
- Проверка миграции v10 и поведения выполняется на временной SQLite с синтетическими ID; полный Python 3.12 набор — **2252 passed, 2 skipped**. `compileall`, pyflakes изменённых Python-файлов и `git diff --check` прошли. GitHub Actions для `ddc33ba83d1a62e12577c74ddbc0383fd1a1193f`: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review — **PASS**. Runtime и реальные выдачи не вызываются. Откат — остановить писателей, восстановить согласованную резервную копию v10 и предыдущую версию приложения; автоматического downgrade нет.

## 2026-12-03 — безопасно выбирать активный Steam-профиль

- Загрузчик конфигурации теперь проверяет, что `active` — строка до поиска ключа в словаре аккаунтов. Некорректный массив/объект приводит к существующему fallback на первый проверенный профиль; конфигурация не переписывается.
- Регрессии воспроизвели `TypeError` до исправления и подтвердили fallback для JSON array/object без изменения файла. Профиль Steam account — **10 passed**; полный Python 3.12 набор — **2242 passed, 2 skipped**.
- GitHub Actions для `43731db9269b6af3ed3e8f150ffe73558a5fe977`: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review — **PASS**.
- Изменения не касаются Steam-сессий, ASF, runtime и внешних операций.

## 2026-12-03 — принимать только явную карту Steam unit к товару каталога

- Добавлен строгий загрузчик локальной версионированной JSON-карты; проверяются дубли ключей, канонические account-scoped unit ID, размер файла и точное наличие product ID в текущем каталоге. Без файла карта пуста; результат нельзя изменить после загрузки.
- Загрузчик включён в Windows updater. Он не подключён к runtime и не считает ручную карту доказательством идентичности Steam Community Inventory. Названия карточек и игр не используются.
- Проверка: `py -3.12 -m pytest -q tests/test_steam_product_mapping.py tests/test_steam_account_routing.py::test_updater_deploys_steam_account_routing_gate` — **7 passed**. Тестовые данные синтетические.

## 2026-12-03 — зарезервировать Steam-набор через явную маршрутизацию аккаунта

- Добавлен изолированный маршрутизатор: явный приоритет профилей, свежесть snapshot до 120 секунд, проверка владельца/сессии и точная product-карта по account-scoped `unit_id`; резерв атомарный, без автоматического перехода на другой аккаунт после конфликта.
- Добавлены тесты выбора профиля, stale snapshot, revalidation сессии, неверного mapping, чужого snapshot и конфликта; модуль добавлен в application manifest Windows updater-а. Runtime не подключён.
- Метаданные `C:\CardBot` не подтвердили production ledger: обнаружены только два `sqlite-probe.db`; эти файлы не использовались.
- Проверки: профиль routing/inventory/reservation/updater — **60 passed**; полная регрессия Python 3.12 локально — **2233 passed, 2 skipped**; целевые pyflakes, compileall, PowerShell integrity/credentials и diff-check прошли. GitHub run **46948932832**: Python 3.11/3.12 — **2235 passed** на каждом, Windows и Playerok SDK smoke — success; CodeQL run **46948931886** — success на `38a5f2e`.
- Отдельный PR check с именем `CodeQL` всё ещё отображается как queued, хотя workflow `Анализ кода CodeQL` завершился success; status rollup PR пока не зелёный.

## 2026-12-03 — разрешить ручной запуск полного Python CI

- Для Python checks добавлен `workflow_dispatch`, чтобы вручную проверять выбранную ветку, если GitHub не создал запуск на push/PR. Состав и правила самих CI jobs не менялись.
- Проверка конфигурации: наличие единственного manual trigger и `git diff --check`; actionlint в рабочей среде не установлен. GitHub Actions run **46945226597** на кодовом SHA `e59660a` завершился успешно: Python 3.11/3.12, Windows PowerShell и Playerok SDK smoke. CodeQL run **46945907626** на SHA `05347a9` также завершился успешно.

## 2026-12-03 — сверять владельца Steam при staging-миграции

- Migration rehearsal проверяет owner и asset ID у явного Steam unit mapping, когда исходный cache содержит `steamid64`; резервы/списания требуют своего owner в ledger, несовпадение блокирует создание staging SQLite.
- Legacy snapshot без owner поддерживается для прежней изолированной проверки, но не даёт разрешения на production migration.
- Проверки: migration rehearsal — **24 passed**; полная регрессия Python 3.12 — **2224 passed, 2 skipped**; pyflakes, compileall и `git diff --check` прошли. Данные не менялись.

## 2026-12-03 — добавить read-only пакет остатков к Steam reader

- Добавлен прямой метод reader, который объединяет preflight/получение нескольких snapshots с account-aware ledger-проекцией и возвращает остатки по каждому SteamID. Модуль проекции включён в application manifest Windows updater-а.
- Запись файлов и runtime cache не выполняются; реальный runtime остаётся single-account.
- Reader/projection/deployment tests — **40 passed**; полный набор Python 3.12 — **2 221 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. Откат — удалить метод, тест и запись из manifest.

## 2026-12-03 — проецировать пакет Steam-снимков с общей owner-aware историей

- Добавлен read-only composer для полного набора snapshots: он строит отдельные cache-shaped остатки по профилям и применяет общий заказной ledger с проверкой SteamID владельца. Повторный owner отклоняется.
- Composer не записывает кэш и не резервирует/выдаёт товар; runtime остаётся single-account.
- Composer/reader tests — **26 passed**; полный набор Python 3.12 — **2 220 passed, 2 skipped**. Compileall и `git diff --check` прошли. Откат — удалить composer, тесты и соответствующую запись документации.

## 2026-12-03 — учитывать Steam asset ID в пределах владельца

- Добавлена проверяемая проекция остатков одного Steam-профиля: одинаковые числовые asset ID другого профиля больше не должны интерпретироваться как его резерв. Ownerless legacy reservation/tombstone/voucher fail-closed блокируют проекцию.
- Новые tombstone записывают SteamID из reservation; архивирование журнала переносит безопасно сопоставимые ID в `consumed_asset_ids_by_steamid`, сохраняя исходный плоский список для обратной совместимости. Проекция ещё не подключена к runtime складу.
- Целевой набор — **373 passed**, полный набор Python 3.12 — **2 218 passed, 2 skipped**; compileall и `git diff --check` прошли. Никакие реальные аккаунты или операции выдачи не использовались. Откат — удалить projection service/тесты и связанный owner-map код.

## 2026-12-03 — привязать runtime Steam cache к профилю

- `update_inventory_cache()` переведён на `SteamAccountInventoryReader`, который получает все страницы через текущую проверенную single-account cookie, оставляет обычные карточки и формирует совместимый JSON-кэш с владельцем `steamid64`. Picker отклоняет кэш без owner или другого профиля до чтения/резервирования asset ID.
- Steam reader/runtime/picker — **39 passed**. Runtime-тесты используют fake HTTP и синтетическую cookie; реальные сессии, инвентарь и Trade Offers не затрагивались. Legacy cache нужно обновить перед новым резервом.
- Многопрофильная session routing, owner-scoped order ledger и выдача всё ещё не выполнены. Откат — вернуть прежний парсинг в `update_inventory_cache()`, убрать owner gate и добавленные тесты; существующие session/cache файлы не редактировать вручную.

## 2026-12-02 — связывать Steam-сессию с точным резервом

- `SteamInventoryReservationAdapter` получил пути резервирования набора и восстановления asset ID через `SteamSessionRegistry`. Реестр повторно подтверждает выбранную сессию; отсутствующая или отозванная сессия останавливает операцию до изменения SQLite.
- Проверки Steam reservation adapter + session registry — **17 passed**; compileall, pyflakes и `git diff --check` прошли. Использованы fake cookies, временная SQLite и fake validator; Steam API и Trade Offer не вызывались.
- Runtime вызовы пока не переключены: live inventory и FunPay ledger остаются однопрофильными. Откат — удалить новые методы и тесты адаптера вместе с документацией; схема и рабочие данные не меняются.
## 2026-12-03 — синхронизировать fake-магазин с Playerok recovery

- Сценарий сквозной fake-оплаты перенесён с зависимого PR #226 на актуальную интеграционную ветку, уже включающую Playerok recovery.
- Объединённый профиль Playerok/inbox/SQLite + fake-магазин: **249 passed**; полный Python 3.12 набор: **2247 passed, 2 skipped**. Compileall, pyflakes и `git diff --check` прошли.
- GitHub Actions ожидают запуск на опубликованном merge head. Внешние сервисы и реальные операции не затрагивались; `main` не менялась.
## 2026-12-03 — соединить fake-оплату и поставку в сквозном сценарии

- Добавлен тест: fake-заказ сначала ждёт оплату, затем получает `paid` без свободного товара; после перезапуска магазина отложенное событие возобновляется после зашифрованного fake-импорта от поставщика.
- Проверяется ровно одна выдача, replay оплаченного события без повтора, сохранность opaque-материала в двух SQLite-файлах и целостность торговой базы.
- Профиль fake-магазина/поставок/SQLite: **105 passed**; полный Python 3.12 набор — **2236 passed, 2 skipped**. `compileall`, целевой pyflakes, `git diff --check` и проверка отслеживаемых секретов прошли. GitHub Actions для кода `507f380` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review (runs `47010335471`, `47010287188`, `143926562581`, `47010335420`).

## 2026-12-03 — добавить синтетические платежи в fake-магазин

- Тестовый fake gateway моделирует ожидание, оплату и отказ без HTTP/финансового IO. Отказ не создаёт заказ/резерв; повторная попытка может быть оплачена.
- Идемпотентность и конфликт повторов, сумма/валюта и противоположные terminal-исходы проверяются автоматически. Локальный fake-shop профиль: **38 passed**.

## 2026-12-03 — ограниченно осушать полные пакеты Playerok

- Inbox worker за цикл забирает до пяти полных пакетов, но прерывает drain при коротком результате, ошибке или запросе остановки.
- Тесты worker: **17 passed**. Внешние API и торговые действия не использовались.

## 2026-12-03 — показывать завершённые события в сводке очереди

- SQLite агрегат очереди и интерфейсы диагностики Telegram/Web теперь показывают число событий Playerok в состоянии `processed` отдельно от активной очереди.
- Профиль SQLite task queue, system status, Telegram status и Web status: **92 passed**. Сводка не читает и не выводит содержимое событий.
- Откат — удалить агрегат `завершено` и строки отображения в статус-панелях.

## 2026-12-03 — требовать счётчик сделок из закреплённого Playerok SDK

- PyPlayerokAPI 1.1.5 wheel показывает, что `ItemDealList.total_count` — обязательное целое поле. Монитор теперь отклоняет страницу без этого поля и продолжает проверять стабильность значения и точное число уникальных сделок по завершении.
- Добавлен регрессионный тест: до изменения fake-ответ без `total_count` ошибочно завершал сверку успешно. Monitor — **61 passed**; связанные тесты Playerok — **142 passed**.
- SDK wheel только скачан для локального read-only просмотра; не устанавливался и не импортировался как live-клиент. API, аккаунты и реальные сделки не вызывались.

## 2026-12-03 — читать все страницы Playerok reconciliation

- Убран локальный предел в пять страниц. Начальная read-only сверка продолжает запросы по курсору до конца списка, сохраняя таймаут каждого API-запроса.
- Проверяются повтор ID и курсора, размер страницы и поле `total_count`: смена значения или несовпадение итогового числа unique сделок блокирует запуск listener.
- Добавлены тесты для семи страниц, дубля сделки, пустой продолжающейся страницы и конфликтующих/неверных totals. `tests/test_playerok_monitor.py`: **60 passed**; связанные тесты Playerok — **141 passed**; py_compile, pyflakes и `git diff --check` прошли. Тесты работают на fake API.
- Ограничение: стабильность снимка Playerok между запросами не подтверждена; неизменный total_count не доказывает, что API не заменил сделку во время обхода.

## 2026-12-03 — запрашивать все известные статусы сделок Playerok

- Стартовая read-only сверка теперь передаёт `statuses=None`, чтобы API вернул оплаченные, отправленные, подтверждённые и возвращённые исходящие сделки; это позволяет восстановить локальный ledger при пропуске callback.
- Сохранена строгая проверка направления `OUT` и allowlist шести известных SDK статусов. Неизвестный статус продолжает блокировать синхронизацию.
- Добавлен регрессионный тест всех статусов и проверки аргумента SDK; тесты Playerok monitor — **55 passed**. Сохраняется лимит 5 страниц (120 сделок), поэтому неполная синхронизация по-прежнему блокирует listener. Реальные сделки не использовались.

## 2026-12-03 — проверять digest Playerok-события по ledger

- Consumer теперь связывает event digest с `deal_id`, типом и статусом события и его точными item ID/sets из legacy ledger (либо с корректно отсутствующими необязательными полями). Повреждённое событие переводится в ручную проверку до создания core snapshot.
- Регрессия с валидно выглядящим, но произвольным SHA-256 digest до исправления создала snapshot; после исправления событие не принимается. Playerok профиль — **132 passed**; полный Python 3.12 набор — **2208 passed, 2 skipped**; compileall и `git diff --check` прошли.
- Тест использует временную SQLite и синтетическую сделку; runtime, площадка и склад не менялись. Откат — убрать сверку digest, тест и эту запись.

## 2026-12-03 — считать физические единицы составных резервов

- Исправлены проверки успешной выдачи, восстановления после перезапуска, подтверждённой отмены и выдачи зашифрованного материала: они используют физический `unit_count`, а `quantity` остаётся числом заказанных наборов.
- Добавлены регрессии для «1 набор / 5 единиц»: завершение выдачи, освобождение при отмене, manual review после перезапуска и чтение пяти fake-кодов из vault. Четыре дефекта воспроизводились до исправления.
- Актуализированы описания SQLite schema v10 и миграции v9→v10 в документации восстановления, Supplier SDK, roadmap и тестирования.
- Смежный профиль — **131 passed**; migration + vault + exact-unit профиль — **63 passed**; полный Python 3.12 набор на исходном исправлении — **2207 passed, 2 skipped**. GitHub Actions Python, CodeQL и Dependency Review прошли на документационном head `f89c50a`; последующая одно-строчная очистка SQL-запроса локально проверена тремя vault тестами, её CI запущен отдельно.
- Использовались временные SQLite и fake-коды. Реальные заказы, склад, выдача и production-данные не затрагивались. Откат — вернуть физические проверки к `quantity`, удалить четыре regression-теста и соответствующие документационные записи.

## 2026-12-03 — durable spool для Playerok callback

- Событие из live listener и начальной read-only синхронизации атомарно записывается в отдельный `playerok_orders.pending-events.json` до вызова существующего обработчика. После успешного callback запись подтверждается и удаляется; ошибки сохраняют её для повторной отправки при следующем запуске, до соединения с Playerok.
- Spool содержит только нормализованные разрешённые поля, ограничен 500 записями, дедуплицируется стабильным digest; не сохраняет текст сообщений, трейд-ссылки и токены. Отдельный sidecar переживает rollback на прежний код без изменения legacy ledger.
- Проверки: Playerok профиль — **115 passed**; зашифрованный backup/restore sidecar — **1 passed**; runtime file policy и updater manifest — **6 passed**; полная Python 3.12 регрессия — **2191 passed, 2 skipped**; compileall и `git diff --check` прошли. CI ещё не выполнялся. Откат к старому monitor не удаляет sidecar; новый monitor безопасно повторит события.

## 2026-12-03 — отклонять повторный курсор Playerok при синхронизации

- Монитор фиксирует использованные курсоры и сразу возвращает `IncompletePagination` при цикле значений, пустом или неверно типизированном следующем курсоре; общий лимит страниц сохраняется как дополнительная граница.
- Регрессионный fake проверяет цикл A → B → A и подтверждает, что третий ответ прекращает обход. Профиль `tests/test_playerok_monitor.py`: **48 passed**; полная Python 3.12 регрессия: **2186 passed, 2 skipped**; compileall и `git diff --check` прошли. CI для этого изменения ещё не запускался.
- Тесты изолированы; marketplace запросов и действий над сделками не было. Откат — вернуть прежнюю проверку курсора и удалить тест/эту запись.

## 2026-12-03 — согласовать владельца outbox при recovery Playerok

- Для `is_recovery_sync` обработчик callback оставляет маркер `core_snapshot_sync_pending` monitor-у. Monitor очищает его только после успешного возврата callback и проверки текущей сделки, без двойной записи одного флага.
- Сквозной тест инъецирует сбой первой записи inbox, повторно запускает monitor recovery без сети и подтверждает read-only snapshot в SQLite и очистку маркера.
- Playerok профиль (`test_playerok_event_adapter.py`, `test_playerok_orders.py`, `test_playerok_inbox_consumer.py`, `test_playerok_monitor.py`): **110 passed**; полная Python 3.12 регрессия: **2185 passed, 2 skipped**; compileall и `git diff --check` прошли. Изменения используют временные файлы и синтетические данные; real Playerok, выдача и production ledger не используются. Откат — вернуть очистку callback без исключения `is_recovery_sync` и удалить этот тест/запись.

## 2026-12-03 — восстанавливать Playerok relay после сбоя между хранилищами

- Добавлен write-ahead `core_snapshot_sync_pending` в JSON-ledger до enqueue события в SQLite; флаг снимается только после принятия события и успешной записи ledger. Ошибка enqueue или сохранения очистки оставляет его для повторного безопасного relay.
- Перед очисткой сравниваются поля snapshot, чтобы старый callback не снимал маркер более нового события. Идентификатор inbox включает проверенные listing ID и комплекты, при этом значения не сохраняются в самом событии.
- Целевой профиль `tests/test_playerok_event_adapter.py tests/test_playerok_orders.py tests/test_playerok_inbox_consumer.py`: **63 passed**; полная Python 3.12 регрессия: **2184 passed, 2 skipped**; compileall и `git diff --check` прошли. Consumer проверяет форму digest и idempotency key без доступа к скрытым listing ID/количеству. Actions для `bafde045` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. Использованы синтетические данные и mocks; real Playerok, Telegram и выдача не запускались. Откат — вернуть callback/нормализатор/проверку consumer и удалить регрессионные тесты/эту запись; JSON-данные не удалять.

## 2026-12-03 — изолировать сбой Telegram от Playerok listener

- Уведомления из `handle_playerok_event()` проходят через защитную функцию: сбой отправки логируется без текста исключения и не прерывает callback после durable обработки события. Ошибки записи ledger и enqueue по-прежнему возвращаются как отказ.
- Regression симулирует недоступный Telegram при событии новой оплаченной сделки и проверяет, что запись ledger и inbox остаётся успешной.
- Проверка профиля `tests/test_playerok_orders.py`: **41 passed**; полная Python 3.12 регрессия: **2178 passed, 2 skipped**; `git diff --check` прошёл. pyflakes на `bot.py` по-прежнему сообщает два предупреждения в старом коде, вне diff. Реальный Telegram, Playerok и выдача не запускались.
## 2026-12-03 — блокировать очистку журнала при некорректном резерве

- `funpay_cold_start_blockers()` теперь считает существующее ненулевое поле `reservation` потенциально активным, даже когда его значение пустое или имеет неверный тип. Очистка допускается только при отсутствующем поле либо явном `null` и терминальном статусе.
- Добавлены регрессии для `{}`, `[]`, `false`, `0` и пустой строки; корректные `null` и отсутствующее поле сохраняют прежнее поведение.

## 2026-12-03 — проверять восстановление staging-миграции

- Репетиция миграции теперь восстанавливает временную SQLite-копию через SQLite Backup API до отчёта PASS и сверяет схему, целостность, внешние ключи и полное содержимое таблиц заказов, склада и резервов.
- При ошибке восстановления staging-копия не публикуется, `готова=false`, а `production_ready` всегда остаётся `false`. Источники JSON и runtime не меняются.

## 2026-12-02 — проверять cookie для явно выбранного Steam-профиля

- Добавлен `_steam_session_cookie_is_valid_for_profile()` для явного SteamID; старый `_steam_session_cookie_is_valid(cookie_value)` сохраняет совместимость и использует настроенный `STEAM_ID`.
- Проверка профиля авторизации и Steam account panel: **20 passed**; полный Python 3.12 набор — **2 177 passed, 2 skipped**; compileall и `git diff --check` прошли.
- Runtime пока использует единственный `SESSION_FILE`. Никакие cookies, сессии, авторизация и внешние операции не затрагивались. Откат — вернуть сигнатуры валидаторов и удалить регрессионные тесты и записи.

## 2026-12-02 — проверять состав Steam-набора перед резервированием

- Добавлен отдельный метод ядрового Steam-адаптера: он проверяет пять уникальных asset ID на каждый набор и резервирует точный список только после полной проверки входа.
- Профиль Steam adapter, точных резервов и asset identity — **38 passed**; compileall, целевой pyflakes и `git diff --check` прошли. Тесты работают на временной SQLite с синтетическими asset ID.
- Runtime и Steam API не подключались, Trade Offers не отправлялись. Откат — удалить метод, тесты и записи документации; схема и рабочие данные не меняются.
## 2026-12-02 — добавить временный реестр Steam web-сессий

- Добавлен потокобезопасный in-memory реестр нескольких Steam web-сессий. Он сверяет ID внутри cookie с выбранным SteamID64, требует внешнюю проверку сессии при записи и каждом чтении, скрывает cookie в `repr` и удаляет отозванную сессию из памяти.
- Реестр не подключён к авторизации, выбору профиля, инвентарю или выдаче и не сохраняет сессии на диск. Существующий runtime остаётся однопрофильным; инвентарь и резервы сначала должны получить сквозную привязку к владельцу.
- Проверки: **6 профильных тестов прошли**, `compileall` и `git diff --check` прошли. Ruff в этой среде не установлен. Использованы только синтетические cookies и validator; сетевые вызовы и Steam операции не выполнялись.
- Риск: актуальность сессии зависит от переданного вызывающим кодом validator; сетевой runtime validator не подключён. Откат — удалить реестр, его тесты и записи документации; существующие session-файлы не затрагиваются.

## 2026-12-02 — сохранять staging-копию SQLite миграции

- Добавлен явный CLI-экспорт `--staging-output ... --staging-confirmed` поверх полной `--migration-map`. По умолчанию временная репетиция по-прежнему удаляет базу после отчёта.
- Проверенная staging SQLite публикуется атомарным hard link только в новый абсолютный `.sqlite3`-файл. Существующие файлы/sidecar, symlink/reparse paths, относительные назначения и совпадение с источником блокируются; `production_ready` всегда `false`.
- Тесты: migration/rehearsal профиль — **64 passed**; полный Python 3.12 набор — **2169 passed, 2 skipped**; compileall, целевой pyflakes и `git diff --check` прошли.
- Реальные источники, runtime и внешние операции не использовались. Hard link может быть запрещён файловой системой, тогда файл не публикуется. Созданные явно staging-копии не удаляются автоматическим rollback кода. Откат — вернуть новый API/CLI, тесты и записи документации; пользовательские выходные файлы сохраняются.

## 2026-12-02 — сохранять неопределённый исход ошибки Steam-транспорта

- `SteamTradeAdapter.create_offer()` теперь преобразует исключение HTTP-транспорта в безопасный `unknown`. Текст исключения не раскрывается, повторного POST нет; формулировка для вызывающего FunPay-пути сохранена.
- RED был подтверждён: fake transport с `TimeoutError` раньше пробрасывал исключение. После исправления Steam adapter/session профиль — **13 passed**, отбор transport/timeout/unknown — **8 passed**, полный Python 3.12 набор — **2157 passed, 2 skipped**.
- Реальный Steam, сессии, runtime и выдача не использовались. Адаптер не сохраняет заказ; неопределённый исход должен обработать вызывающий слой. Откат — вернуть прежний проброс исключения и удалить regression-тест.

## 2026-12-02 — атомарно резервировать точные единицы составного Steam-заказа

- Добавлена миграция SQLite v10 с `reservations.unit_count`; старые резервы сохраняют физическое количество из прежнего `quantity`.
- Новый метод ядра закрепляет точные складские ID разных SKU одним резервом. Список проверяется целиком, повтор с изменённым составом отклоняется, в аудит записывается только число единиц без ID. Метод ещё не подключён к Steam runtime.
- Проверки: целевой связанный набор — **118 passed**; полный `py -3.12 -m pytest -q` — **2147 passed, 2 skipped**. `compileall` прошёл. GitHub Actions для этой ветки ещё не запускались.
- Риски: downgrade схемы не поддерживается; резервные копии до обновления обязательны. Автовыдача и реальные Steam Trade Offers не затрагивались.
- Откат: остановить приложение, восстановить согласованную резервную копию БД до v10 и предыдущую версию кода. Следующий шаг — проверить GitHub Actions после публикации.

# История изменений

## 2026-12-04 — запускать ASF только вручную

- `start.bat` больше не ищет, не запрашивает путь и не запускает ASF. Бот запускается отдельно; ASF владелец запускает вручную только когда он нужен. В документации закреплено требование .NET 11.0 для общей сборки ASF V7 и необходимость проверить, не включает ли runtime загруженная OS-specific сборка.
- RED: две регрессии launcher падали на автоматическом запуске ASF; после изменения связанные наборы `tests/test_win_autostart.py` и `tests/test_telegram_update_handoff.py` — **63 passed**; `git diff --check` прошёл.
- Бот, ASF, updater и рабочие данные не запускались и не менялись. Откат — вернуть удалённый блок поиска/запуска ASF в `start.bat` и прежние формулировки документации.

## 2026-12-03 — аудит legacy поставок без раскрытия данных

- Добавлены read-only функция и standalone CLI для подсчёта защищённых, незашифрованных и неконсистентных supplier receipts на закрытой SQLite-копии, включая schema v7.
- Результат ограничен агрегатами и нейтральными blockers; значения ID, содержимое, ключи, HMAC и пути не печатаются. База открывается immutable/read-only; WAL/SHM и небезопасные пути отклоняются.
- Регрессии: plaintext и encrypted receipts, v7, отсутствующая таблица ciphertext, повреждённый файл, CLI redaction и отсутствие записей — **5 passed** (расширенный migration audit профиль — **48 passed**). Это preflight, а не миграция и не доказательство корректности key bytes/AEAD.

## 2026-12-03 — запретить открытый импорт цифровых поставок

- Supplier inventory facade теперь направляет подтверждённый ответ только через привязанный decoder и AES-GCM vault.
- Публичный SQLite метод, который принимал произвольные складские ID и записывал их открыто, закрыт; остался приватный legacy helper только для synthetic migration fixtures.
- Добавлены проверки шифрования, idempotent повторов, отказа plaintext обхода и отсутствия записей в складе/audit при отказе. Профиль supplier vault — **33 passed**; полный Python 3.12 набор — **2206 passed, 2 skipped**. GitHub Actions Python checks, CodeQL и Dependency Review прошли для кода `8861a1350bd9d95c54dcbe301136b865b089b8b2`.
- Исторические записи и runtime данные не изменялись. Изменение проверено на временных SQLite и синтетическом материале.

## 2026-12-03 — устойчивость пакета Playerok inbox

- Неожиданное обычное исключение при обработке одного Playerok inbox event теперь откладывает это событие и не оставляет остальной уже захваченный пакет в ожидании истечения lease.
- Добавлен регрессионный тест с двумя событиями и временной ошибкой loader. Профиль consumer — **16 passed**; полный Python 3.12 набор — **2209 passed, 2 skipped**.
- Использовались синтетические данные и временная SQLite; runtime и реальные сделки не затрагивались.

## 2026-12-02 — привязать ASF подтверждение к Steam web-профилю

- Добавлен resolver ASF-бота, проверяющий точное совпадение его SteamID с настроенным `STEAM_ID`; account IDs с не-ASCII цифрами отклоняются.
- Новая Steam-авторизация получает Steam Guard только через связанный ASF-профиль. Перед отправкой Trade Offer несовпадение блокирует операцию до Steam-сессии и сетевого POST; успешное предложение подтверждается тем же проверенным ASF-профилем.
- Целевой набор account/session/FunPay/Steam adapter: **372 passed**; полный Python 3.12: **2156 passed, 2 skipped**. Compileall и `git diff --check` прошли. CI PR #218: Python 3.11/3.12, CodeQL, Dependency Review, PowerShell и Playerok smoke — **pass**.
- Никакие credentials, `.env`, сохранённые cookies или Steam-сессии не менялись; тесты используют mocks. Переключение web-сессии между несколькими аккаунтами пока не поддерживается.
- Откат — вернуть вызовы ASF к прежнему `STEAM_LOGIN`, удалить resolver/тесты и отменить соответствующие строки документации.

## 2026-12-02 — связать account-scoped Steam assets с ядровым резервом

- Добавлен адаптер между выбранными Steam asset ID и точным резервом торгового ядра. При обратном чтении он требует соответствия всех единиц явно переданному SteamID64.
- Контракт `МенеджерРезервов` теперь включает точный резерв списка единиц. Добавлены тесты для разных аккаунтов с одинаковым asset ID и отказа при несовпадении аккаунта.
- Проверка профиля `tests/test_steam_inventory_reservation_adapter.py tests/test_exact_unit_reservations.py tests/test_steam_asset_identity.py`: **33 passed**; полный набор Python 3.12: **2151 passed, 2 skipped**. CI PR #217: Python 3.11/3.12, CodeQL, Dependency Review, PowerShell и Playerok smoke — **pass**.
- Адаптер не подключён к runtime, не загружает inventory и не отправляет Steam Trade Offers. Отдельная маршрутизация Steam web-session к выбранному профилю остаётся обязательной.
- Откат — удалить адаптер, его тесты и метод точного резерва из Protocol; схема и рабочие данные не меняются.

## 2026-12-02 — идентифицировать Steam asset с учётом аккаунта

- Добавлен чистый составной unit ID `steam-card:v1:<SteamID64>:<assetid>` и обратный parser. Повторяющийся `assetid` у разных аккаунтов получает независимую идентичность; SteamID64 и asset ID проверяются по формату и диапазону, asset ID нормализуется.
- Тесты: account/inventory/Steam adapter profile — **56 passed**; полный Python 3.12 набор — **2 136 passed, 2 skipped**; compileall, целевой pyflakes и `git diff --check` прошли. GitHub Actions для PR #215: Python 3.11/3.12, CodeQL, Dependency Review, PowerShell и Playerok smoke — **pass**.
- Helper не подключён к runtime/SQLite, не вызывает API и не меняет сессии или выдачу. Откат — удалить `services/steam_asset_identity.py`, его тест и ссылки в архитектуре/текущем состоянии.

## 2026-12-02 — перепроверить Playerok status snapshot на новой интеграции

- После merge `39b9847` повторно проверены общий Telegram/Web status: профиль — **89 passed**, полный Python 3.12 набор — **2 173 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. GitHub Actions head PR #179: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review — **успешно**. Проверки используют in-memory состояние; внешние запросы и торговые операции не выполнялись. PR остаётся Draft и не объединяется согласно issue #82.

## 2026-12-02 — Добавить Playerok в общую read-only панель

- Общий snapshot Telegram и Web Dashboard теперь отображает состояние существующего Playerok monitor. Новый компонент использует только in-memory status, без сетевого запроса; неизвестные состояния остаются неизвестными, а ошибки SDK заменяются общим русским сообщением.
- `/status`, кнопка состояния и read-only рекомендации показывают нормализованное состояние Playerok.
- Проверки: профиль system status/Telegram/Web Dashboard — 87 passed; полный Python 3.12 набор — 2 032 passed, 2 skipped; `compileall` и `git diff --check` прошли.
- Откат: вернуть изменения `system_status.py`, `bot.py`, тестов и удалить этот раздел. Playerok ledger, настройки, рынок и Steam операции не менялись.

## 2026-12-02 — совместить курс валюты с подтверждением остатка поставщика

- Объединены ручной `exchange_rate_to_sale` и защита DRY RUN-рекомендации через `availability_confirmed`: кандидат теперь может использовать оба поля, а неизвестное наличие по-прежнему не рекомендуется.
- Добавлена регрессия для подтверждённого безлимитного товара в иностранной валюте. Профиль поставщиков — **112 passed**, полный Python 3.12 набор — **2 118 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. GitHub Actions для новой версии PR ещё выполняются; API и закупки не вызывались.

## 2026-12-02 — подтвердить ограничение LittleFox multi-unit

- Повторно проверена официальная документация: заказ допускает quantity 1–100, но пример `delivery_data` показывает только quantity 1 и не задаёт разделение материала на складские единицы. В `docs/REFERENCE_ANALYSIS.md`, `docs/SUPPLIER_SDK.md` и `docs/CURRENT_STATE.md` зафиксировано, почему decoder остаётся ограничен одной единицей.
- Только документация; код не менялся, тесты не запускались. Запросы к API LittleFox, покупки и выдача не выполнялись. Следующий шаг — получить официальный формат или обезличенную подтверждённую fixture от поставщика; без неё multi-unit import остаётся закрыт.

## 2026-12-02 — показать DRY RUN поставщиков в Web Dashboard

- Добавлен аутентифицированный GET `/api/suppliers/compare`, подключённый к тому же preview callback, что использует Telegram.
- Результат HTML-предпросмотра преобразуется в обычный текст; браузер вставляет его через `textContent`. Ошибки источника и отсутствие provider возвращают общее сообщение без внутренних деталей. Меняющие HTTP-методы остаются запрещены.
- Профиль веб-панели: **14 passed**; полный regression Python 3.12: **2 093 passed, 2 skipped**. Compileall, diff-check и pyflakes веб-модуля/тестов прошли; два существующих pyflakes-предупреждения в `bot.py` подтверждены на базовом commit. GitHub Actions для этого изменения ещё не запускались. Внешние поставщики и торговые операции не вызывались.
- Откат — убрать provider при запуске панели, endpoint/UI и соответствующие тесты/документацию.

## 2026-12-02 — учитывать явный курс валюты в сравнении поставщиков

- Сравнение поставщиков пересчитывает цену кандидата в валюту продажи по явно сохранённому `exchange_rate_to_sale`; без него иностранная валюта отклоняется. Рекомендация показывает исходную цену и курс, а себестоимость/прибыль сравниваются в общей валюте.
- Добавлены проверки валидности курса, конвертации, Pareto-сравнения и read-only вывода. Профиль модели/предпросмотра — **107 passed**; полный Python 3.12 regression — **2 091 passed, 2 skipped**. `compileall`, целевой pyflakes и `git diff --check` прошли. GitHub Actions для кода `c4bc5a3` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review (runs `46821195582`, `46821195621`, `46821195876`).
- Курсы ручные и без автоматического обновления; закупки, платежи, импорт склада и изменение цен не выполняются. Откат — удалить поле курса, его расчёт/отображение и связанные тесты/документацию.

## 2026-12-02 — перепроверить Steam session guard на интеграционной базе

- После обновления Steam PR #201 на актуальную интеграционную ветку целевые тесты session validation и Steam Trade adapter: **12 passed**; полный набор Python 3.12: **2 107 passed, 2 skipped**. Compileall, updater integrity и `git diff --check` прошли. GitHub Actions для нового коммита ещё выполняются; реальные Steam-входы и Trade Offers не выполнялись.
## 2026-12-02 — выделить Steam Trade adapter ответа

- Добавлен `services/steam_trade_adapter.py`, который объединяет одноразовый HTTP transport и fail-closed классификатор ответа; `bot.py` получает нормализованный исход и сохраняет существующие проверки заказа/резерва/получателя и ASF-подтверждение.
- Ошибка чтения JSON не раскрывается и считается неопределённым исходом; HTTP 408/409/429/5xx не разбирает тело и не повторяет POST.
- Adapter включён в deployment manifest updater. Тесты используют только фиктивный transport и synthetic ответы; реальные Steam Trade Offers не отправлялись.
- На исходном SHA `c32dc13` профиль Steam/FunPay был **381 passed**, полный набор Python 3.12 — **2 087 passed, 2 skipped**. GitHub Actions на исходных коммитах PR #199 прошли все перечисленные workflow; PR требует перепроверки на новой интеграционной базе.

## 2026-12-02 — расширить восстановление прерванной выдачи и durable-события

- Локальный fake-адаптер теперь может выбрасывать синтетическое исключение. Тест проверяет перезапуск, восстановление истёкших intent и события, состояние заказа `delivery_uncertain`, ручную блокировку резерва и отсутствие повторного вызова адаптера.
- Целевой профиль `tests/test_local_shop.py tests/test_sqlite_trading_store.py`: **87 passed**; полный Python 3.12 набор: **2 100 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. Изменены только fake-тесты и документация; внешние сервисы и реальные передачи не затронуты.

## 2026-12-02 — синхронизировать документацию текущей SQLite schema v9

- Архитектура, roadmap, recovery и testing docs указывали schema v8, хотя SQLite-код уже использовал v9. Документы теперь фиксируют v9, назначение журнала `supplier_stock_receipts`, атомарность и безопасные границы будущей миграции.
- Проверка связанного кода миграций: `tests/test_sqlite_trading_store.py tests/test_legacy_migration_rehearsal.py` — 68 passed; `git diff --check` прошёл. В PR #211 проверки Python 3.11/3.12, PowerShell, Playerok smoke, CodeQL и Dependency Review прошли; post-merge Actions для `45ae07c` выполняются. Runtime и схема кода не менялись.
- Откат — вернуть документационные строки к предыдущему описанию; риска для runtime нет, поскольку изменялись только документы.
## 2026-12-02 — добавить таймаут fake-адаптера выдачи в сценарии восстановления

- Добавлен тест падения адаптера после фиксации intent: после перезапуска попытка остаётся неопределённой, резерв заблокирован, повторного вызова адаптера нет.
- Целевой набор `tests/test_local_shop.py tests/test_fake_supplier_shop.py`: 30 passed; полный Python 3.12 regression: 2 094 passed, 2 skipped; compileall, целевой pyflakes и `git diff --check` прошли. GitHub Actions для отдельной ветки ещё не запускались. Production-код, внешние сервисы и торговые операции не затрагивались. Откат — удалить тест; ограничение — сценарий проверяет fake-адаптер и локальное SQLite-ядро.

## 2026-12-02 — рекомендовать поставщиков только по подтверждённым остаткам

- Добавлен `рекомендовать_поставщиков()`: возвращает все Pareto-варианты по себестоимости, срокам и надёжности без произвольного весового коэффициента и без автоматического выбора единственного продавца.
- DRY RUN-предпросмотр помечает рекомендации; неизвестная доступность не участвует в сравнении. Безлимитный остаток допускается при явном `availability_confirmed=true`.
- Targeted: `py -3.12 -m pytest -q tests/test_supplier_model.py tests/test_supplier_preview.py` — **103 passed**; полный Python 3.12 regression — **2 089 passed, 2 skipped**. `compileall`, целевой `pyflakes` и `git diff --check` прошли. GitHub Actions на SHA `507ad9637fdfd31f4669b0a031f97bc4033d1bb3` прошли: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review (runs `46851095423`, `46851095357`, `46851095580`). Draft PR #206 направлен в интеграционную ветку; `main` не менялась.
- Реальные API, закупки, платежи, импорт и изменение склада не выполнялись. Откат: удалить рекомендацию и поле подтверждения доступности, вернуть прежний текст preview и отменить этот раздел и записи в `CURRENT_STATE.md`, `SUPPLIER_SDK.md`, `TESTING.md`.

## 2026-12-02 — блокировать terminal-заказ без связи с выданными единицами

- Состояния `delivered` и `completed` теперь требуют явного списка списанных legacy-активов. Иначе заказ блокируется до создания staging SQLite, чтобы миграция не переносила «выданный» заказ без подтверждённого товара.
- Добавлены регрессии для обоих состояний; новый тест зафиксировал ложный успех до исправления. Профиль migration audit/rehearsal: **51 passed**; полная Python 3.12 регрессия: **2 093 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. PR #208 объединён в integration коммитом `e6a9713`; проверки PR и post-merge Actions на Python 3.11/3.12, PowerShell, Playerok smoke, CodeQL и Dependency Review прошли.
- Риск: старые завершённые записи без tombstones требуют подтверждённого ручного сопоставления. Откат — убрать валидатор и регрессию; production и runtime не затронуты.

## 2026-12-02 — репетировать legacy migration в изолированной SQLite

- Добавлены полная явная карта миграции и локальная staging-репетиция в автоматически удаляемой временной базе schema v9. CLI принимает `--migration-map`, проверяет целостность/счётчики и выводит только агрегаты и digest; production readiness всегда `false`, исходники и рабочий runtime не меняются.
- Исправлено закрытие соединений SQLite до очистки временного каталога, необходимое на Windows. Профиль `tests/test_legacy_migration_rehearsal.py tests/test_legacy_migration_audit.py`: **49 passed**; полная регрессия Python 3.12: **2 091 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. GitHub Actions PR #207 прошли Python 3.11/3.12, PowerShell syntax, Playerok smoke, CodeQL и Dependency Review; PR объединён в интеграционную ветку.
- Откат: убрать модуль репетиции, его тесты, CLI-флаг и роль источника, восстановить соответствующие пояснения `RECOVERY.md`, `TESTING.md`, `ROADMAP.md` и `CURRENT_STATE.md`.


## 2026-12-02 — криптографическая проверка поставки при восстановлении

- Добавлен read-only метод проверки защищённой партии: сверяет AEAD, формат каждой единицы и keyed HMAC с квитанцией, возвращает только количество единиц. Проверка не создаёт delivery audit и не использует/меняет одноразовый gate `material_released`.
- Добавлены тесты успешного восстановления без раскрытия и повреждённого ciphertext. Профиль `tests/test_supplier_delivery_vault.py`: **26 passed**; полный Python 3.12 набор: **2 085 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. Draft PR #202; GitHub Actions run `46835769024`, CodeQL `46835768934` и Dependency Review `46835768924` прошли.
- Откат: удалить метод проверки и два теста, затем вернуть прежнюю формулировку процедуры в `RECOVERY.md`, `SECURITY.md` и `CURRENT_STATE.md`.

## 2026-12-02 — блокировать Steam-сессию другого профиля

- Сохранённый session cookie проверяется на соответствие `STEAM_ID` до сетевой проверки профиля.
- Новая авторизация требует совпадающий Steam ID из ответа Steam до вызова Steam Guard и финализации web-cookie.
- Steam session/auth/offer regression: **371 passed**; полный Python 3.12 regression: **2 086 passed, 2 skipped**. `py_compile`, `pyflakes` нового тестового файла и `git diff --check` прошли. В `bot.py` остаются два прежних предупреждения pyflakes; тот же baseline имеет те же предупреждения до изменения.
- Проверка профиля работает локально на fake данных; реальный Steam login и trade не выполнялись. Полная multi-account маршрутизация остаётся незавершённой.

## 2026-12-02 — фиксировать allowlist прав при создании реестра

- Реестр делает неизменяемый снимок набора разрешённых расширенных прав; последующее изменение переданного набора не меняет политику допуска новых манифестов.
- Добавлен regression: изменение исходного множества после инициализации больше не разрешает ранее неизвестные права.
- Профиль plugin registry/preview: **32 passed**; полная регрессия Python 3.12: **2 083 passed, 2 skipped**. Целевые pyflakes, compileall и `git diff --check` прошли. Исполняемый код плагинов не запускался.

## 2026-12-02 — сериализовать конкурентные заказы fake-поставщика

- Синтетическая модель поставщика блокирует гонку при покупке последней единицы: проверка каталога, идемпотентный replay и уменьшение остатка проходят под одним lock.
- Добавлен конкурентный тест с управляемым окном гонки; до исправления он принимал оба заказа на одну единицу, после — только один.
- Профиль fake-поставщика/магазина: **18 passed**; полная регрессия Python 3.12: **2 082 passed, 2 skipped**. Целевые pyflakes, compileall и `git diff --check` прошли.
- Реальные API, закупки, runtime и рабочие данные не затрагивались. Откат — удалить lock и конкурентный regression из `tests/fakes/supplier.py` и `tests/test_fake_supplier.py`.

## 2026-12-02 — read-only сверка legacy IDs с SQLite-копией

- Добавлены явные флаги `--sqlite-snapshot` и `--asset-unit-map`; они вместе включают read-only сравнение FunPay order IDs, asset→unit identity, состояния наличия и состава резервов. Требуется закрытая копия без WAL/SHM; отчёт агрегированный, товарная идентичность и gate импорта остаются неподтверждёнными.
- Целевой набор `tests/test_legacy_migration_audit.py`: **43 passed**; полная регрессия Python 3.12: **2 081 passed, 2 skipped**. Compileall, pyflakes затронутых Python-файлов и `git diff --check` прошли. PR #192 объединён в integration коммитом `69983f2567b7e53d438492ac5e7f4889e1ffbcd2`; post-merge Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review прошли (runs `46813756476`, `46813756456`, `46813764092`, `46813764100`, `46813764061`).
- Откат: убрать `сверить_склад_со_sqlite_snapshot`, CLI-флаги, новые тесты и соответствующий раздел в `RECOVERY.md`, `TESTING.md` и `CURRENT_STATE.md`.

## 2026-12-02 — ручной онлайн-снимок SQLite

- Добавлена команда `create-sqlite` для согласованного снимка работающей базы через SQLite Backup API, включая WAL, с проверками `integrity_check` и `foreign_key_check` и шифрованием существующим архивным форматом. Для создания требуется явное подтверждение.
- Целевой набор `tests/test_runtime_backup.py`: **18 passed**; полная регрессия Python 3.12 до следующего этапа: **2 073 passed, 2 skipped**. Compileall, pyflakes затронутых Python-файлов и `git diff --check` прошли. PR #191 объединён в integration; post-merge Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review прошли на `020452cd5ca75e5473607cbc211e43a80c498dae` (runs `46811410026`, `46811410039`, `46811416850`, `46811416842`, `46811416894`).
- Откат: удалить `create_sqlite_backup` и CLI-команду, тесты и соответствующие разделы `RUNTIME_BACKUP_RESTORE.md`, `RECOVERY.md`, `TESTING.md` и `CURRENT_STATE.md`.

## 2026-12-02 — безусловно блокировать чувствительные права плагинов

- Ужесточен реестр манифестов: allowlist расширенных прав больше не может разрешить `secrets.read`, `financial.write`, `marketplace.write` и `payments.write`.
- Добавлены регрессии для каждого опасного права с allowlist override; пользовательские расширенные права по-прежнему проверяются отдельно.
- Профиль `tests/test_plugin_registry.py tests/test_plugin_preview.py`: **31 passed**; полный Python 3.12 набор: **2 070 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. GitHub Actions на кодовом SHA `ce183e7` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review (runs `46808648685`, `46808677303`, `46808648622`, `46808677287`, `46808677345`). Код плагинов не импортируется и не запускается.
- Откат: вернуть прежний allowlist override в `plugin_registry.py`, убрать новые тесты и соответствующую формулировку `PLUGIN_SDK.md`.

## 2026-12-02 — предварительно сверять версии ключей vault при восстановлении

- Добавлен read-only отчёт, который сопоставляет версии ключей из SQLite receipts/ciphertext с внешним keyring до расшифрования. Отчёт содержит только ID требуемых и отсутствующих версий; при пропуске ключа восстановление считается неполным.
- Проверка не подтверждает значение ключа или целостность AEAD и не подключена к runtime; после неё всё ещё нужны `integrity_check` и изолированная проверка восстановления.
- Профиль `tests/test_supplier_delivery_vault.py`: **24 passed**. Полный Python 3.12 набор: **2 065 passed, 2 skipped**; compileall, целевой pyflakes и `git diff --check` прошли. GitHub Actions на feature SHA `0cf95b1` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review (runs `46806939425`, `46806903803`, `46806939833`, `46806903703`, `46806939481`).
- Откат: убрать `версии_ключей_защищённых_поставок()`, `проверить_ключи_для_восстановления()`, тесты и соответствующие разделы `RECOVERY.md` и `SUPPLIER_SDK.md`.

## 2026-12-02 — агрегировать legacy-статусы в migration preflight

- Read-only отчёт показывает счётчики известных состояний заказа и количество записей с неизвестным состоянием; неизвестные значения не попадают в вывод.
- Это диагностические данные для будущей явной таблицы миграции, а не утверждение о совместимости. Импорт и runtime cutover остаются выключены.
- 35 migration-тестов прошли; post-merge CI на `cbd77d9` прошёл Python 3.11/3.12, PowerShell, Playerok smoke, CodeQL и Dependency Review.
- Откат: удалить новые поля сводки и тест с соответствующими описаниями в `RECOVERY.md` и `CURRENT_STATE.md`.

## 2026-12-02 — Выделить классификацию ответа Steam Trade

- Добавлен `services/steam_trade_response.py`; отправитель сохраняет существующие outcome для explicit refusal, transient HTTP/неопределённых ответов и валидного offer ID. Для валидного ID ASF confirmation выполняется прежним кодом.
- Новый модуль включён в updater manifest. Тесты новой классификации и регрессия Steam/FunPay: **365 passed**; до обновления базы полная регрессия Python 3.12: **2 047 passed, 2 skipped**. После включения Playerok worker, `INITIAL_SYNC` и recovery outbox в интеграционную базу комбинированная регрессия: **2 062 passed, 2 skipped**. Compileall, updater integrity, pyflakes новых файлов и `git diff --check` прошли. CI старого SHA `86ed9b0` прошёл; финальный Steam PR CI ещё выполняется.
- Откат: вернуть блок разбора ответа в `send_trade_offer()`, удалить модуль и его тест, убрать manifest entry и документационные ссылки.

## 2026-12-02 — Выделить transport Steam Trade

- В `services/steam_trade_transport.py` создана тестируемая HTTP-граница с фиксированным endpoint и единственным POST. Авторизация заказа/получателя/резерва, FunPay lock, ASF confirmation и обработка неопределённого исхода остались в существующем отправителе.
- Fake-тест подтверждает точную форму запроса и отсутствие повтора после timeout. Первый полный regression нашёл недостающий модуль в updater manifest; файл добавлен и тест deployment manifest проходит.
- Профиль Steam/FunPay — 390 passed; полный Python 3.12 regression после исправления manifest — 2 035 passed, 2 skipped. Compileall, updater manifest tests, PowerShell updater integrity test, `git diff --check` и `pyflakes` новых файлов прошли. Целевой `pyflakes` существующего `tests/test_funpay_orders.py` показал прежние unused-import warnings вне изменённых строк. Реальные Steam offers и рабочие данные не использовались; автовыдача остаётся выключенной.
- Откат: вернуть HTTP вызовы в `bot.py`, удалить transport и тест, убрать manifest entry и связанные записи `ARCHITECTURE.md`, `TESTING.md`, `CURRENT_STATE.md`.

## 2026-12-02 — надёжный relay статусов Playerok recovery

- Recovery monitor теперь передаёт восстановленный статус в core callback через минимальное нормализуемое событие. Additive allowlist ledger хранит `core_snapshot_sync_pending`; если callback не принял событие, следующая startup-сверка повторяет его из локальной записи без нового API GET. Маркер сбрасывается только после принятого callback и проверки, что заказ не изменился.
- Это синхронизирует JSON ledger и CAS snapshot после recovery terminal-статуса; operational-заказ, резерв и выдача не создаются.
- Проверка профиля `tests/test_playerok_monitor.py tests/test_playerok_orders.py`: 85 passed. Сквозной fake recovery → inbox → CAS snapshot проходит без операционного заказа и резерва. Полная регрессия Python 3.12 совместной базы worker/recovery — 2 048 passed, 2 skipped; CI Python checks, CodeQL и Dependency Review для PR #185 прошёл, затем PR объединён в интеграционную ветку коммитом `0c3d6c2`.
- Откат — удалить relay/outbox-логику из monitor, поле из sanitizer ledger, fake-тесты и эту документацию; уже сохранённые false-маркеры безвредны и могут остаться до обычной записи ledger.

## 2026-12-02 — фоновая сверка Playerok inbox

- Добавлен управляемый периодический worker durable inbox Playerok: пакеты до 10 событий каждые 15 секунд, запуск только при настроенном Playerok или уже существующей БД ядра, ограниченная остановка вместе с ботом. Ошибка старта не срывает запуск остальных функций; сообщения логов не раскрывают текст исключений. Consumer остаётся read-only: обновляет очередь и CAS-снимки, не создавая operational-заказы, резервы и выдачи.
- Базовая проверка профиля `tests/test_playerok_inbox_worker.py`: 9 passed; целевые worker/consumer/adapter/updater проверки: 39 passed; полная регрессия Python 3.12 — 2 046 passed, 2 skipped. GitHub Actions для head `9e2c6c7`: Python checks run 1419, CodeQL run 158 и Dependency Review run 79 — success. PR #184 объединён в интеграционную ветку коммитом `462098b`.
- Откат: убрать вызов worker и его shutdown из `bot.py`, импорт и globals, модуль, запись в updater manifest, тесты и соответствующие разделы документации. Существующие ledger и схема SQLite не меняются.

## 2026-12-02 — Начальная синхронизация Playerok в read-only ядро

- Минимальный event adapter теперь принимает `INITIAL_SYNC` для открытых сделок, полученных монитором из PAID/PENDING listing. Durable consumer сверяет их с legacy ledger и точным каталогом и сохраняет CAS snapshot.
- Изменение не создаёт operational order/reservation/delivery и не списывает склад; неизвестное соответствие остаётся в ручной проверке.
- Playerok профиль: 136 passed; полная регрессия Python 3.12 — 2 035 passed, 2 skipped. Для кода `3f0303a` GitHub Actions: Python checks run 1409, CodeQL run 148 и Dependency Review run 74 — success.
- PR #183 объединён в интеграционную ветку коммитом `388b2c0` после успешных Python checks, CodeQL и Dependency Review.
- Откат: убрать `INITIAL_SYNC` из allowlist `services/playerok_event_adapter.py`, удалить тесты адаптера/consumer и связанные записи документации.

## 2026-12-02 — Объединить проверки защищённого склада в интеграционной ветке

- PR #175 добавил fake-сценарии импорта и восстановления зашифрованного материала поставщика; merge-коммит интеграционной ветки — `d0e10d8345de5c12d11d7b6753f0c48051447c8d`.
- PR #167 обновлён поверх интеграционной базы и добавил проверку восстановления с внешним keyring; merge-коммит — `d30dacf14cae70a2afb3b01b3b1f1279808730fe`.
- После обновления профиля keyring — 22 passed, полный Python 3.12 набор — 2 033 passed, 2 skipped. PR и post-merge GitHub Actions прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review.
- Все операции выполнены на синтетических данных. `main`, runtime, production keyring и рабочие данные не менялись; реальные закупки и выдачи не выполнялись.
- Откат — отменить merge-коммиты PR #167 и #175 отдельными обратными коммитами только в интеграционной ветке; при необходимости удалить эту запись.

## 2026-12-01 — Проверить восстановление vault через внешний keyring

- Добавлен регрессионный сценарий, который восстанавливает SQLite-копию с фиктивным шифрованным материалом через env-loader keyring и сохраняет старую версию ключа для чтения.
- Проверяется fail-closed отказ, если старая версия отсутствует; production env, runtime и ключи не затрагиваются.
- Профиль vault/import/SQLite: 90 passed за 1,97 с; полный regression Python 3.12: 2 026 passed, 2 skipped за 75,86 с.
- GitHub Actions SHA `6e7a745267fd59cbdc314c3ec20a158bdaaa5c84` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. Draft PR #167 направлен в интеграционную ветку и оставлен открытым.
- Откат — удалить новый изолированный тест и эту запись; код runtime и рабочие данные не менялись. Остаточный риск — тест не настраивает защищённую доставку production keyring или независимое хранилище резервных копий ключей.

## 2026-12-02 — Проводить fake-поставку через защищённый склад

- `ЛокальнаяИнтеграцияПоставщика` в тестовом стенде теперь требует внешний vault и явный decoder вместо создания обычных складских ID.
- Fake-сценарий подтверждает `processing → delivered`, безопасный повтор после сбоя сразу после SQLite commit, отсутствие plaintext в базе и авторизованное чтение только из активной попытки выдачи.
- Добавлен отдельный fake-класс с явно синтетической JSON-array схемой; multi-unit сценарий проходит `processing → delivered` через GET-восстановление, импортирует две единицы через vault, затем проверяет авторизованное однократное чтение и отсутствие plaintext. Форма обычного fake-поставщика и LittleFox decoder сохранены.
- Дополнен отказ fake-заказа: некорректное количество теперь не оставляет частично изменённый `delivered` статус.
- Проверено восстановление SQLite-копии после ротации ключа с внешним keyring обеих версий; складские ID в активном резерве сохраняются. Каталожный аудит ограниченно повторяет атомарную замену при кратком Windows `PermissionError`.
- Профиль аудита и vault: 35 passed; полный набор Python 3.12: 2 031 passed, 2 skipped. Целевые `compileall`, `pyflakes` и `git diff --check` прошли. GitHub Actions для нового коммита ожидают CI. Сеть, runtime, production данные и реальные закупки не использовались.
- Откат — вернуть `catalog_audit.py` и оба изменённых теста к предыдущему состоянию, затем удалить связанные записи документации; рабочие данные не менялись.

## 2026-12-01 — Зафиксировать результаты интеграции повторных Steam статусов

- Документация синхронизирована после PR #170: интеграционная ветка обновлена до `11f98ab`, post-merge Python checks `46675967942` и CodeQL `46675967953` прошли.
- Проверка документационного diff — `git diff --check`; изменения runtime, заказов, склада и торговых операций отсутствуют.
- Откат — удалить эту запись и вернуть предыдущие актуальные SHA и сведения о CI в `docs/CURRENT_STATE.md`.

## 2026-12-01 — Обработать повторные строки Steam offer безопасно

- Повторные идентичные строки `accepted` одного offer теперь дают одно подтверждение; несовпадающий получатель или asset count блокирует все строки этого offer.
- Новый тест до исправления подтвердил два сбоя: дублирование одного результата и принятие противоречивого повтора. Профиль Steam offer — 22 passed; полный regression Python 3.12 — 2 028 passed, 2 skipped за 75,78 с.
- Реальные Steam запросы и рабочие данные не использовались; автодоставка не менялась. Откат — вернуть `services/steam_offer_service.py` и соответствующие тесты к предыдущему состоянию и удалить эту запись.

## 2026-12-01 — Остановить подтверждение неоднозначного Steam offer

- Read-only helper строгой сверки больше не связывает один `offer_id` с произвольным заказом, когда этот идентификатор продублирован в ledger.
- До исправления новый тест воспроизвёл ошибку: helper возвращал один из двух заказов; после исправления завершение обоих блокируется.
- Профиль Steam offer: 20 passed; полный regression Python 3.12: 2 026 passed, 2 skipped за 75,61 с. Реальные Steam/FunPay запросы и рабочие данные не затрагивались; автодоставка не менялась.
- `compileall`, целевой `pyflakes`, `git diff --check` и аудит отслеживаемых секретов прошли. GitHub Actions для SHA `67f67c160466b300ca2ae646b6fd5eb144cd2d3b` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review.
- PR #168 объединён в интеграционную ветку коммитом `496ad49`; post-merge runs `46672025767`, `46672048842`, `46672024966`, `46672048868` и `46672048838` прошли. `main` не менялась.
- Откат — вернуть `services/steam_offer_service.py` и тест к предыдущей версии и удалить эту запись; остаточный риск до исправления — неверное автоматическое завершение одной записи при конфликте ID.

## 2026-12-01 — Сверить интеграционную ветку после PR #162–#165

- PR #162, #163, #164 и #165 объединены в интеграционную ветку; актуальный SHA `e28a385`. Post-merge Actions `46665470306`, `46665470356`, `46665486331`, `46665486587` и `46665486678` прошли.
- Обновлены текущий статус и раздел CI-тестирования: все обязательные проверки PR #132 подтверждены на SHA `e28a385`. PR #132 остаётся Draft, `main` code не менялась.
- Проверка документационного diff: `git diff --check`. Изменения runtime, данных магазина и торговых операций отсутствуют.

## 2026-12-01 — Показать read-only каталог модулей в Web Dashboard

- `/api/status` и русская локальная панель отображают ограниченный список plugin manifests с версией, состоянием и безопасно очищенными правами/зависимостями. При повреждении файла статус магазина доступен, каталог помечается неизвестным.
- Web: 95 профильных тестов и полный набор 2 025 passed, 2 skipped. `compileall` и targeted `pyflakes` для `web_dashboard.py`, `plugin_preview.py` и тестов прошли; производственный runtime не запускался. Панель остаётся выключенной по умолчанию.
- Источники и SHA-256 не сериализуются в API; фронтенд выводит недоверенные значения через `textContent`. Код модулей не исполняется.
- Откат — убрать provider манифестов из `bot.py`, раздел UI/API и helper `build_plugin_catalog`, затем удалить добавленные тесты и записи из `PLUGIN_SDK.md`, `DEPLOYMENT.md`, `CURRENT_STATE.md` и этого журнала.

## 2026-12-01 — Ограничить неизвестные права плагинов

- Реестр плагинов отклоняет права, которых нет в списке поддерживаемых scope и явных локальных разрешениях; добавлены проверки известных read-only scope и дополнительного явного разрешения.
- Профиль реестра/предпросмотра — 24 passed; полный набор Python 3.12 — 2 021 passed, 2 skipped. `compileall` и `git diff --check` прошли. Плагины по-прежнему не импортируются и не исполняются.
- Риск: будущие SDK-права нужно добавить в allowlist и документировать до использования; текущий реестр не предоставляет механизм реальных capability.
- Откат — вернуть `plugin_registry.py` и `tests/test_plugin_registry.py` к предыдущему состоянию и удалить соответствующую запись из `PLUGIN_SDK.md`, `CURRENT_STATE.md` и этого журнала.

## 2026-12-01 — Защитить main проверенными CI условиями

- Для `main` включено требование PR, актуальной ветки и шести фактически существующих проверок: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL / Python и Dependency Review. Запрет force push/удаления и действие правил для администраторов подтверждены через GitHub API.
- Число обязательных одобрений — 0: PR обязателен, но настройка не требует недоступного независимого reviewer. PR #132 остаётся Draft и не объединялся в `main`; актуальные проверки перенесены в запись `«Сверить интеграционную ветку после PR #162–#165»`.
- Обновлены security/runbook-документы. Защита GitHub внешняя к репозиторию; её ручное отключение потребует повторного включения через настройки или API. Код приложения и рабочие данные не менялись.

## 2026-12-01 — Подтвердить GitHub Security CI в интеграционной ветке

- PR #161 объединён в `codex/publish-local-changes-2026-11-30` коммитом `1764fa5`. Post-merge runs `46659610682`, `46659610900`, `46659622724`, `46659622850` и `46659622881` прошли: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review.
- Обновлены текущий статус, тестовая документация и дорожная карта. `main` не менялась, PR #132 остаётся Draft, защита ветки `main` не настроена; production/runtime и торговые операции не затрагивались.
- Откат документационной записи: удалить этот раздел и соответствующие подтверждения из `CURRENT_STATE.md`, `TESTING.md` и `ROADMAP.md`; код и рабочие данные не меняются.

## 2026-12-01 — Настроить GitHub Security CI

- Добавлены CodeQL для Python, проверка новых зависимостей в PR и Dependabot-расписание для pip и GitHub Actions.
- В настройках публичного репозитория включены Secret Scanning, push protection и Dependabot security updates; открытых secret alerts на момент проверки не было (ответ проверен с `hide_secret=true`).
- Workflow не становятся обязательными branch checks до подтверждённого успешного CI; `main` не менялась. Dependabot version updates начнут работать после включения конфигурации в default branch.


## 2026-12-01 — Закрепить декодер за поставщиком и товаром

- Контракт доверенного декодера защищённых поставок объявляет точные ID поставщика, внешнего товара и версии схемы. Vault сверяет их с подтверждённым заказом до обработки `delivery_data`; несовпадение блокирует декодер и запись склада.
- Fake-тесты покрывают неверную привязку поставщика, товара и схемы; профиль vault: 21 passed. Полная регрессия: 2 006 passed, 2 skipped.
- PR #159 добавил ограниченный `ДекодерПоставкиLittleFox`: точная строка `delivery_data` сохраняется как одна единица только для `quantity=1`; для большего количества импорт отклоняется до записи. Схема разбивки нескольких единиц документами не подтверждена.
- PR #159 объединён в интеграционную ветку commit `90bd3cd`; post-merge CI runs `46654861547` и `46654870626` прошли Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke. `main` не менялась.


## 2026-12-01 — Объединение read-only панели и SDK поставщика

- Сведены изменения PR #146 и ветки поставщиков: SQLite schema v9 сохраняет импорт поставок, шифрованное хранение материалов, одноразовую выдачу материала и отдельные идемпотентные квитанции складских поступлений.
- Миграция поддерживает прежнюю schema v7 с квитанциями склада и schema v7 с журналом поставок; существующие складские единицы сохраняются.
- Журнал закупки LittleFox совмещает durable cooldown, аренду и fencing конкурентных HTTP-запросов.
- Веб-панель локальная и read-only. Закупки LittleFox не подключены к runtime; реальные внешние операции не запускались.
- Проверка: целевой набор — 114 passed; полный Python 3.12 набор — 2 005 passed, 2 skipped. CI PR #146 прошёл на исходной feature-ветке; post-merge CI ветки поставщиков прошёл (run 46646768839).


## 2026-12-01

- Исправлен Playerok dashboard: корректный журнал заказов больше не приводит к `UnboundLocalError`, а при ошибке первичной сверки интерфейс сообщает об остановленном listener. Уточнён комментарий к fail-closed запуску. Целевой набор Playerok/каталога — 89 passed; полный Python 3.12 набор — 1 841 passed / 2 skipped. Push run `46515685765` и PR run `46515699289` прошли.

- Общая read-only модель и DRY RUN сравнение поставщиков поддерживают оптовые ступени LittleFox: проверяются пороги, цена в валюте ответа, точные копейки и совпадение RUB с суммой копеек; дублирующиеся пороги и валютные конфликты блокируют данные. Сравнение рассчитывает себестоимость/прибыль по выбранной для объёма цене, а Telegram показывает порог в рекомендации и до трёх ступеней в каталоге. Профиль supplier/catalog: 264 passed; полный набор Python 3.12: 1 908 passed, 2 skipped за 81,54 с. Compileall, pyflakes затронутых Python-файлов и `git diff --check` прошли. Запросы к API поставщикам, закупки и импорт не выполнялись. Откат — убрать tier-поля, выбор цены, парсер candidate-конфигурации и вывод применённого порога.

- Проверена официальная документация G-Engine v2.1: задокументированы `X-API-Key`, IP allowlist и ключевые endpoints, но также прямо указаны proprietary/internal-only условия и запрет использования вне соглашения. Реальные вызовы и adapter не выполнялись; интеграция поставлена на блокер #153 до подтверждения доступа.

- Добавлен явный загрузчик внешнего keyring из `STEAM_CART_SUPPLIER_VAULT_KEYRING`: ограниченный JSON, строгая проверка повторных полей, ID и Base64 ключей, неизменяемая mapping с `repr=False` и безопасные ошибки. Загрузчик не запускается при import, не генерирует и не записывает ключи и не включён в runtime. Профильный набор vault/импорт/SQLite: 83 passed; полная регрессия Python 3.12: 1 934 passed, 2 skipped за 68,29 с. `pyflakes`, `py_compile` и `git diff --check` прошли. GitHub Actions run [`46633962409`](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46633962409) для `2678be1` завершился успешно: все четыре job прошли.

- Добавлен изолированный `ЗашифрованноеХранилищеВыдачи`: явный trusted decoder должен вернуть точное число отдельных материалов; `delivery_data` автоматически не парсится. Содержимое шифруется AES-GCM с AAD и случайным nonce, который уникален для версии ключа в SQLite; keyring передаётся только внешним вызывающим слоем. SQLite schema v8 атомарно добавляет ciphertext с opaque UUID склада, keyed HMAC делает повторы идемпотентными, чтение проверяет право и активный durable intent и атомарно выдаёт содержимое только одному caller. Повторный доступ/повтор после сбоя запрещён и требует ручной сверки. Попытки аудируются без содержимого; ротация ключа сохраняет складские ID. Миграция v7→v8 оставляет прежние записи неизменными. Fake-тесты покрывают недостающий/неверный материал, конфликт, конкурентный повтор импорта, отсутствие plaintext, key loss, AEAD corruption, восстановление после reopen/backup и rotation. Полная регрессия Python 3.12: 1 928 passed, 2 skipped за 80,51 с; `pyflakes`, `py_compile` и `git diff --check` прошли. GitHub Actions run [`46629199573`](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46629199573) на `d14b13b` прошёл все четыре job: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke. Реальные HTTP, runtime keyring и выдачи не подключены.
- Добавлен изолированный `LittleFoxКлиентЗакупки`: явный вызов выполняет один документированный POST/GET, сначала сохраняет план в journal, закрепляет ID только после ответа, а при таймауте/невалидном ответе оставляет `recovering` без автоматического повтора. POST выключен по умолчанию. Ответы ограничены 2 МиБ/90 секундами, редиректы запрещены, секреты и данные выдачи не попадают в журнал или сообщения ошибок. Journal schema v2 добавляет долговечный интервал опроса и fencing lease; миграция v1→v2 сохраняет старые записи. Повторно читается актуальное состояние журнала под арендой, чтобы конкурентный устаревший снимок `prepared` не обошёл recovery. Модуль включён в updater, но не связан с runtime. Fake HTTP + journal + контракт + updater: 74 passed; полный Python 3.12 набор — 1 914 passed, 2 skipped за 82,34 с; `pyflakes`, `py_compile` и `git diff --check` прошли. GitHub Actions run [46622081319](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46622081319) на `0b57cb3` прошёл все четыре job: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke. Реальные HTTP и закупки не выполнялись.
- Добавлен изолированный идемпотентный импорт подтверждённой поставки в общий склад SQLite: только для проверенного `delivered`, явной привязки supplier product → локальный SKU и нормализованных единиц. Миграция schema v6→v7 сохраняет существующие данные; повтор заказа, конфликт SKU/содержимого и коллизия единиц блокируются, коды и digest не попадают в аудит. Таблица связей позволяет проверке целостности обнаружить потерянные/отвязанные единицы. Fake-магазин проверяет весь синтетический путь закупки до общего склада и повтор без дубликата. Импортёр не подключён к HTTP, Telegram или runtime. Фокусный набор — 116 passed; полный Python 3.12 regression — 1 899 passed, 2 skipped. GitHub Actions run 46615116088 на a73bdcf прошёл все четыре job. Откат — удалить сервис/метод импорта и миграцию v7 с тестами/описаниями; изолированные базы этой ветки не подключены к runtime.
- Добавлен test-only поставщик и поток локальной закупки: поток фиксирует журнал до вызова fake, а после сбоя восстанавливает POST по прежнему ключу/телу или GET по сохранённому ID. Fake моделирует in-memory каталог, идемпотентный заказ, отказ до принятия, потерю ответа, конечный/безлимитный остаток и переход processing→delivered при GET-сверке без повторного заказа. Набор fake/поставщика/журнала/модели: 71 passed; полный regression: 1 891 passed, 2 skipped за 82,59 с; compileall и diff-check прошли. Сетевые запросы, закупки и runtime не затрагиваются.
- Добавлен изолированный SQLite-журнал LittleFox операции: перед возможным POST сохраняются неизменяемые параметры и Idempotency-Key; после restart восстанавливается та же POST/GET-инструкция; exact replay идемпотентен, конфликт параметров, повторный provider order ID и terminal regression fail-closed. API-ключи, сырые ответы и данные выдачи не записываются. Runtime и внешние API не подключены. Набор поставщика/журнала/updater/HTTP/model: 124 passed; полный regression: 1 880 passed, 2 skipped за 81,38 с; compileall, diff-check и PowerShell parser прошли.
- Добавлен чистый DRY RUN контракт закупки LittleFox: проверка `Idempotency-Key`, product ID, количества, наличия и `max_total_kopeks`; fail-closed разбор статусов processing/recovering/delivered/failed/refunded и безопасный план повторной сверки. Данные выдачи исключены из `repr`, запросы и закупки не выполняются. Профильный набор — 117 passed; полный regression — 1 873 passed, 2 skipped; compileall и diff-check прошли. GitHub Actions run `46580186981` для коммита `132a622` прошёл все jobs на Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke и repository/dependency checks.
- Inbox schema v6 хранит `available_at`; SQLite task queue применяет экспоненциальную задержку по attempt count (по умолчанию 1 секунда, затем x2, ограничение 300 секунд), а claim до срока не выдаётся. Добавлены миграция v5→v6 и проверки persistence/backoff/cap. Целевой набор SQLite/queue/fake-shop/Playerok: 83 passed; полный regression: 1 847 passed, 2 skipped; compileall и diff-check прошли. Перед миграцией должны быть остановлены старые v5 writers, иначе они проигнорируют срок отложенной задачи. Runtime не мигрировался и updater не запускался. CI будет указан после фактического запуска.
- Добавлен recovery regression для потери ACK после уже подтверждённой fake-выдачи: событие возвращается после истечения lease, но сохранённая delivered-попытка блокирует второй вызов адаптера. Управляемые часы, временная SQLite и fake-сервисы; полный regression: 1 845 passed, 2 skipped; целевой тест, compileall и diff-check прошли. Production-код и runtime не менялись. CI будет указан после фактического запуска. Откат — удалить сценарий и соответствующие документационные записи.
- Playerok read-only consumer подключён к интерфейсу `ОчередьЗадач`: восстановление, claim, ACK, defer и manual-review теперь проходят через namespace `Playerok`; CAS snapshot по-прежнему хранится отдельно от operational заказов/склада. Updater получил недостающий `services/sqlite_task_queue.py` в deployment manifest, найденный полным import-closure тестом. Проверки consumer/queue/updater: 24 passed; полный набор после исправления manifest: 1 844 passed, 2 skipped; compileall, PowerShell parse и diff-check прошли. Live Playerok и runtime не менялись. Откат — вернуть прямые inbox вызовы, удалить тесты и запись manifest, затем отменить документационные записи.
- Добавлен конкурентный fake-сценарий общего склада: два отдельных SQLite-подключения и очереди FunPay/Playerok одновременно резервируют последнюю тестовую единицу. Подтверждено ровно одно резервирование/выдача, второе событие отложено из-за отсутствия товара; integrity check проходит. Fake-магазин теперь принимает namespace площадки (по умолчанию прежний `FakeMarket`). Локальный полный набор: 1 842 passed, 2 skipped; фокусные проверки: 15 passed; compileall и diff-check прошли. Live-интеграции и runtime не менялись. Риск: результат относится к локальному SQLite fake-магазину и не подтверждает подключение production ledger. Откат — удалить параметр namespace и конкурентный тест с записью документации.
- Тестовый fake-магазин теперь проходит через `SQLiteОчередьЗадач` вместо прямого вызова inbox API; restart recovery, duplicate/replay и fencing regression используют тот же прикладной queue contract. Проверки local-shop/task-queue: 14 passed; полный набор: 1 841 passed, 2 skipped; compileall и diff-check прошли.
- Добавлен `SQLiteОчередьЗадач` поверх durable inbox v5 без schema migration: namespace, идемпотентная постановка, fencing lease, продление, завершение, defer, ручная проверка и recovery истёкших задач; протокол ядра расширен до этих операций. Очередь не хранит payload и не исполняет задачи. Целевые queue/store/fake-shop tests: 68 passed; полный набор: 1 841 passed, 2 skipped; compileall и diff-check прошли. Runtime не подключался. Риск: production worker/backoff и шина pub/sub остаются отсутствующими. Откат — удалить модуль очереди, тесты и соответствующие документационные записи; схема БД не менялась.
- Модель каталога и рекомендаций поставщика теперь сохраняет явное безлимитное наличие (`None` из `stock=null` + `stock_unlimited=true`), показывает его как «без ограничений» и включает такого кандидата в DRY RUN независимо от требуемого количества. Нет импорта/списания в локальном складе. Supplier regression: 152 passed; полный набор: 1 837 passed, 2 skipped; compileall и diff-check прошли.
- Исправлен CI trigger: Draft PR #142 на integration base ранее не получал проверок, потому что workflow слушал PR только в `main`, а push не включал ветки `codex/**`. Добавлены PR в `feature/**` и push `codex/**`; проверка CI отслеживается на коммите ниже.
- Расширен Draft PR #142: LittleFox GET-адаптер теперь читает документированную пагинацию, проверяет целостность `page/limit/total/pages`, ограничивает снимок 10 000 товаров/100 страниц и отвергает неполные или изменяющиеся каталоги. Supplier-набор: 150 passed; полный набор: 1 833 passed, 2 skipped; compileall и `git diff --check` прошли. Реальные внешние API не вызывались. Откат — отменить коммит пагинации и соответствующие тесты/документацию.
- Добавлен read-only адаптер каталога LittleFox по официальной схеме API v1. Запросы ограничены общим HTTPS GET-клиентом; неполная пагинация и безлимитный stock отклоняются. Покупки и импорт в склад не реализованы. Фокусные supplier tests: 146 passed; compileall и `git diff --check` прошли. `pyflakes` недоступен в текущем системном Python 3.12. G-Engine не подключён: официальный контракт не удалось прочитать/подтвердить. Откат: удалить `LittleFoxCatalogAdapter`, `LittleFoxПоставщикТолькоЧтение`, соответствующие тесты и запись в `SUPPLIER_SDK.md`/changelog.

- Ошибка read-only проверки FunPay теперь сбрасывает сохранённый monotonic heartbeat, поэтому недоступность, повреждённый ответ и невалидная авторизация не оставляют прежнюю отметку свежей. Целевой набор — 67 passed, полная регрессия Python 3.12 — 1 840 passed / 2 skipped; сетевых обращений тесты не выполняли.

## 2026-12-01

- Fake-магазин теперь требует согласованный снимок заказа для подтверждения отмены или возврата до освобождения резерва. Добавлены два контрсценария; target — 23 passed, полный набор Python 3.12 — 1 840 passed / 2 skipped. Изменение объединено в интеграционную ветку PR #139; затем обновлённая ветка повторно проверена в run #46513984078 и #46513990776.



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
- Issue #133 фиксирует блокер FunPay lot identity по проверенному upstream Cardinal и добавлен в GitHub Project `Steam Bot Development`; после аудита статус карточки обновлён с «Запланировано» на «Заблокировано» через веб-интерфейс. OAuth scope локального `gh` token не менялся.
- Повторно закреплён upstream commit `ca8faf3c`: `event.lot_id` выводится из совпадения описаний, а parser заказа не извлекает отдельный ID лота. Сырой ответ endpoint не проверен, поэтому отсутствие такого ключа не утверждается. Issue #133 остаётся заблокированным до безопасной fixture/schema или официального контракта.
- GitHub Actions run `46483249228` для commit `40604e4` завершился успешно: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- После ревью fake-магазин защищён от противоречивых снимков `paid` при уже созданном резерве, использует снимок заказа для конкретного события, направляет позднее `payment_pending` на ручную проверку и явно обрабатывает истечение lease receipt и восстанавливает падение между фиксацией результата выдачи и ACK без второго вызова адаптера. Целевой набор `tests/test_local_shop.py`: 21 passed; несовпадающий idempotency key направляется на ручную проверку. Полный набор на окончательном diff: 1 838 passed, 2 skipped за 67,32 с; GitHub Actions run `46509980492` прошёл Python 3.11/3.12, аудит зависимостей, проверки репозитория, PowerShell syntax и Playerok SDK smoke.
## 2026-12-02 — Закрепить runtime-зависимости Windows

- Добавлен отдельный `requirements-runtime-lock.txt` с закреплёнными runtime-библиотеками; тестовые и необязательные Playerok-пакеты не включены.
- `setup_windows.ps1` использует этот lock-файл; updater включает его в манифест поставки, CI проверяет оба lock-файла через `pip-audit`.
- Проверки: тесты deployment manifest — 12 passed; полный Python 3.12 набор — 2 029 passed, 2 skipped; `pip-audit` обоих lock-файлов — уязвимостей не найдено; GitHub Actions run `46778741033` (Python 3.11/3.12, PowerShell, Playerok SDK) и CodeQL run `46778741042` прошли; Dependency Review run `46778741036` прошёл; `git diff --check` прошёл.
- Откат: вернуть установщик и updater к предыдущему списку зависимостей, убрать runtime-lock и проверку его аудита из CI, удалить этот раздел. Production установщик не запускался.

## 2026-12-03 — проверять восстановление полностью потерянного callback Playerok

- Сквозной fake-тест проверяет, что read-only многостраничная сверка находит `PAID` сделку, callback которой вообще не поступил, и проводит её через реальный `handle_playerok_event`, ledger, durable inbox и read-only core snapshot.
- Повторная сверка не создаёт дубликат события, snapshot, резерв или выдачу. Профиль Playerok/inbox/SQLite: **206 passed**; полный Python 3.12 набор: **2236 passed, 2 skipped**.
- Откат — удалить новый тест и разделы документации. Для коммита `cf35db7` GitHub Actions Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review завершились успешно. Реальные сделки, API, runtime и `main` не затрагивались.
- FunPay cold start: терминальные состояния `delivered` и `refunded_cancelled` без активного резерва не должны останавливать запуск; сохранённый резерв остаётся блокировкой. Добавлены focused regression tests.
# 2026-12-03 — Plugin lifecycle manager

- Добавлен изолированный SQLite менеджер пакетов с установкой, обновлением, версиями, откатом, включением/отключением и безопасным удалением.
- Добавлены fail-closed callbacks источника и администратора, проверка SHA-256, лицензии, прав и графа зависимостей.
- Пакет сохраняется как ограниченный opaque BLOB; загрузка, импорт и выполнение кода не поддерживаются.
- Автоматические тесты менеджера находятся в `tests/test_plugin_manager.py`; Telegram/Web показывают статус только для чтения, lifecycle mutations и исполнение не подключены к runtime.
- После переноса на интеграционную голову профиль manager/UI/deployment: **141 passed**; полный Python 3.12 набор: **2362 passed, 2 skipped**; базовый manager/registry/preview профиль: **41 passed**. GitHub Actions для головы `aaad6ab` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review.
- Telegram `/plugins` и Web Dashboard показывают установленное состояние из SQLite `mode=ro`; полный install/update control из UI не предоставляется.
- `plugin_manager.py` добавлен в updater application manifest; SQLite база менеджера и её journal/WAL sidecar запрещены к Git tracking.
- Проверки на актуальной интеграционной голове: профиль manager/UI/deployment — 141 passed; полный Python 3.12 — 2362 passed, 2 skipped; updater integrity и `git diff --check` прошли.

## 2026-12-03 — read-only сводка локального склада ядра

Добавлены агрегаты локального SQLite склада в общий статус Telegram и Web Dashboard. Чтение ограничено существующей базой схемы v11 в режиме `mode=ro`, только счётчики состояний; миграции, создание базы и раскрытие складских ID исключены. Повреждение отображается безопасным общим сообщением; отсутствие базы не интерпретируется как пустой склад. Целевые проверки: **112 passed**; полная Python 3.12 регрессия: **2386 passed, 2 skipped**. PR #246 смёржен в integration (`871f6d3`); post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. Риск: локальные данные не подтверждают производственный остаток. Откатить revert-коммитом PR #246.

## 2026-12-03 — интеграционный тест маршрутизации Steam в fake-магазине

Fake-магазин принимает опциональный callback точного резервирования. Новый сквозной сценарий использует SQLite ядро и `SteamAccountReservationRouter`: заказ одного набора резервирует пять единиц только с аккаунта, где снимок свежий и полон; повтор после перезапуска не вызывает маршрутизатор повторно. Целевой профиль — **74 passed**; полная Python 3.12 регрессия: **2387 passed, 2 skipped**. PR #248 слит в integration commit `18f3bf7`; post-merge Python checks, CodeQL и Dependency Review прошли. Реальные Steam/ASF, площадки и выдача не вызываются.

## 2026-12-03 — возобновляемая пакетная ротация ключей Supplier Vault

- Добавлен метод, который до первой записи проверяет шифрование/целостность всех партий и блокирует работу при наличии legacy незашифрованных записей.
- Существующая ротация остаётся атомарной на одну партию. Повторный запуск после частичного сбоя пропускает уже обновлённые партии; сводка не раскрывает supplier/order ID или содержимое.
- Профиль vault, supplier inventory, fake-магазина и verifier backup — **49 passed**; полная регрессия Python 3.12 — **2391 passed, 2 skipped**.
- Production runtime, рабочие данные и реальные поставки не затрагивались.
## 2026-12-03 — расширить read-only сводку финансов

- Финансовый preview теперь группирует прибыль, выручку и число подтверждённых заказов по товарам и площадкам, сохраняя сводку по поставщикам. При отсутствии подписи используется «не указан»; вывод ограничен тремя группами на измерение, подписи экранируются, длина ответа Telegram ограничена.
- Проверка: профиль финансовой аналитики — **32 passed**; полная Python 3.12 регрессия — **2395 passed, 2 skipped**. Compile, pyflakes изменённых файлов и `git diff --check` прошли. Изменение читает только `financial_records.json`, не меняет цены, заказы или финансовые данные.
- Риск: старые записи без `product` или `platform` попадут в агрегат «не указан». Откат — вернуть предыдущие версии `financial_analytics.py`, `financial_preview.py` и тестов и восстановить прежнее описание P2-04.
## 2026-12-03 — проверить восстановление базы Plugin SDK

- Добавлен регрессионный сценарий: зашифрованная offline-копия runtime с синтетическим `plugin_manager.sqlite3` проверяется, восстанавливается в новый каталог и повторно открывается. Подтверждены сохранность версии, непрозрачного пакета и записи аудита.
- Проверка: `tests/test_runtime_backup.py` — **20 passed**; pyflakes изменённого теста и `git diff --check` прошли. Проверки используют временные файлы и не затрагивают `C:\CardBot`.
- Offline-копия требует остановки бота и watchdog; автоматическое резервирование, онлайн-снимок Plugin SDK и sandbox плагинов не добавлены. Откат — удалить интеграционный тест и связанные с ним абзацы в `PLUGIN_SDK.md`, `RUNTIME_BACKUP_RESTORE.md`, `ROADMAP.md` и `TESTING.md`.

## 2026-12-03 — расширить read-only центр состояния

- Telegram и Web показывают последний файл `.scbkp` из явно заданного `CARDBOT_BACKUP_DIR` и локальный маркер восстановления обновления. Имена файлов, пути, содержимое архива и детали ошибок не раскрываются; наличие файла не считается проверкой резервной копии.
- Проверки: профиль статуса, панелей, Web и updater — **117 passed**; полная Python 3.12 регрессия — **2401 passed, 2 skipped**. Pyflakes новых модулей и затронутых тестов, компиляция и `git diff --check` прошли. В `bot.py` остаются два ранее существовавших pyflakes-предупреждения; те же строки предупреждали и в исходной версии.
- Риск/ограничение: каталог копий не настроен — статус остаётся неизвестным; актуальность версии из сети и целостность архива не проверяются. Откат — удалить источник `local_system_status.py`, возвратить прежнюю модель компонент, снять отображение подробностей и убрать изменения deployment manifest, документации и тестов.
# Изменения — 2026-12-03

- LittleFox: сохраняется `Retry-After` для 429 в SQLite-журнале поставщика; блокировка действует после перезапуска и на другие операции того же API-ключа. Добавлена миграция схемы v2 → v3. При отсутствующем/некорректном заголовке используется локальный fallback 60 секунд.
## Read-only каталог товаров в Web Dashboard — 2026-12-03

- Web Dashboard: добавлен read-only каталог с ограничением ответа 100 товарами; выдаются только публичные поля и цена продажи, без себестоимости и данных поставщика. Профиль панели — **30 passed**, полная регрессия Python 3.12 — **2433 passed, 2 skipped**. CI PR #267 прошёл для Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review.
## Read-only финансы в Web Dashboard — 2026-12-03

- Добавлена авторизованная панель финансов по явному локальному журналу. Web использует существующий расчётный модуль, показывает только агрегаты, требует единую явно записанную валюту и скрывает суммы при неполных/противоречивых данных.
- Проверки: профиль финансовой аналитики, preview и Web — **70 passed**; полный Python 3.12 набор — **2445 passed, 2 skipped**. CI PR #268 прошёл для Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review.
## 2026-12-03 — профильный Steam Trade transport (изолированный)

- Добавлен `SteamProfileTradeTransport`: cookie выбирается только из проверенного in-memory реестра для явного SteamID64; endpoint фиксирован, POST выполняется один раз.
- Добавлен `SteamTradeAdapter.create_offer_for_account()` с безопасным `unknown` при транспортной ошибке. Runtime не переключён на новый путь; тестирование выполняется через fake HTTP.

## 2026-12-03 — сквозная fake-регрессия Steam выдачи

- Тестовый магазин связал фактический выбор Steam-профиля, точный резерв из пяти карточек, профильный transport и durable SQLite offer reference.
- Подтверждено, что создание offer само по себе не списывает товар: единицы потребляются только после авторизованной ручной сверки; повтор оплаты не создаёт второй POST.

## 2026-12-03 — подготовительный Windows источник ключей Supplier Vault

- Добавлены явный Windows Credential Manager loader и provisioning уже существующего ключа скрытым вводом; версии хранятся отдельно, запись версии нельзя перезаписать.
- Закреплён Windows runtime пакет `keyring`; документация описывает same-user доступ и отсутствие независимой резервной копии.
- Профиль fake-тестов Windows keyring: **13 passed**; полный набор Python 3.12: **2519 passed, 2 skipped**. `pip-audit -r requirements-runtime-lock.txt` сообщил об отсутствии известных уязвимостей; `py_compile`, `pyflakes` и `git diff --check` прошли. Реальные credentials, runtime, выдача и внешние операции не затрагивались. Откат — удалить backend/скрипт/тесты и условную runtime зависимость вместе с этой записью ADR.
## 2026-12-04 — ручная зашифрованная копия Supplier Vault keyring

Добавлены зашифрованные `--backup`, `--verify` и `--restore` с Scrypt/AES-256-GCM, скрытым вводом фразы, запретом перезаписи архива и предварительной проверкой конфликтов всех записей. Восстановление использует только fake backend в тестах и не подключено к runtime. Профиль keyring/CLI/vault: **62 passed**; полный Python 3.12 набор: **2536 passed, 2 skipped**. Оба lock-файла прошли `pip-audit`; реальный Windows Credential Manager не использовался. Откат — не запускать CLI и вернуть код предыдущей версии; archive restore не удаляет автоматически уже записанные значения.
## 2026-12-04 — уточнить требование .NET для ASF V7

В `docs/ASF_INTEGRATION.md` записано требование .NET 11 для ASF V7.0.0.11, разница между generic и OS-specific сборками и отдельная несовместимость старых плагинов с V7 API. Ссылка ведёт на официальный релиз ASF. Runtime, ASF, плагины и автозапуск не менялись; запуск и внешние Steam-действия не выполнялись.

## 2026-12-04 — диагностика ASF по локальному журналу

Проверены только журнал, метаданные ASF/плагинов и перечень установленных .NET runtime: ASF V7.0.0.11 видит .NET 11, затем завершается на `InitPlugins` с ошибкой загрузки `ASFFreeGames 1.9.0.0`; ранние попытки сообщают `ASFEnhance 2.3.15.2`. Текущий `ASFEnhance.dll` — 3.0.0.4, для ASF 7.0.0.x. Теги исходников `ASFFreeGames 1.9.0` и `ASFAchievementManager 1.1.0.0` указывают соответственно ветки ASF 6.1.3.3 и 6.3.2.3; второй плагин не указан в логе как упавший. Журнал не содержит отсутствующих имён типов. ASF, плагины, настройки и автозапуск не менялись; ASF не запускался, Steam-действий не было.
## 2026-12-04 — регрессия сверки содержимого при restore migration rehearsal

Добавлен fake-сценарий, в котором backup SQLite создан до изменения исходной БД: обе базы остаются структурно целыми, но строки `inventory_units` расходятся. Проверка restore отклоняет такую копию. Профиль rehearsal/preflight: **69 passed**; `py_compile`, целевой `pyflakes` и `git diff --check` прошли. Использованы только временные SQLite и синтетический товар; реальные ledger и `C:\CardBot` не читались.
## 2026-12-04 — восстановление Steam-резерва

- Добавлено восстановление точного Steam-профиля и asset ID из сохранённого резерва после перезапуска, с отказом при смешении профилей или отсутствии подтверждённой сессии.
- Проверка: целевой набор — **15 passed**; связанный набор — **64 passed**; полная Python 3.12 регрессия — **2541 passed, 2 skipped**; `git diff --check` прошёл. В тесте повторного запуска резерв повторно загружается из SQLite. Реальные Steam/ASF и выдача не запускались.

## 2026-12-04 — fake recovery после неизвестного результата Steam

- Fake-магазин теперь после перезапуска восстанавливает профиль и точные asset ID из SQLite между `unknown` Trade Offer и ручной сверкой; второй POST не выполняется.
- Проверка: Steam/fake профиль — **80 passed**; полная Python 3.12 регрессия — **2541 passed, 2 skipped**. Production-путь не менялся.

## 2026-12-04 — последнее наблюдение API поставщика в общем статусе

- Добавлено безопасное локальное состояние результата явного GET каталога; Telegram и Web Dashboard показывают его через общий snapshot без нового сетевого запроса. Устаревший результат через 15 минут переводится в предупреждение.
- Обновлён updater manifest, runtime denylist и `.gitignore`; добавлены локальные тесты безопасного хранения, интерфейсов, повторного результата и ошибок.
- Проверка: полная Python 3.12 регрессия — **2559 passed, 2 skipped**. Один полный прогон выявил отсутствие нового модуля в updater manifest; файл добавлен, полный прогон после исправления прошёл.
- Реальные API, бот, поставщики и торговые операции не запускались. Не реализованы фоновые проверки и мониторинг нескольких поставщиков. Откат — revert изменения модуля, двух вызовов каталога, общего snapshot и manifest.
## 2026-12-04 — не переиспользовать статус для другого поставщика

Запись результата каталога получила версию схемы 2 и непрозрачный отпечаток конфигурации. Telegram и Web статус показывают сохранённое наблюдение только для совпадающих текущих настроек; при несовпадении нужен явный read-only запрос каталога. Файл прежней версии отображается как устаревший формат, а не как ошибка или актуальный успех. Ни URL, ни имя, ни секреты в health-файл не записываются. Целевые тесты: **190 passed**; полная Python 3.12 регрессия: **2564 passed, 2 skipped**. Сеть и торговые операции не выполнялись.

## 2026-12-04 — привязать supplier health к пути endpoint

После ревью включён scheme, authority и путь endpoint в вычисление SHA-256 отпечатка; исходный URL и путь в runtime-файл не записываются, query и credentials остаются вне отпечатка. Добавлен тест, что изменение пути сбрасывает статус до неизвестного, а смена query и credentials сохраняет идентичность endpoint. Целевой профиль `tests/test_supplier_health.py tests/test_system_status.py tests/test_web_dashboard_status.py tests/test_supplier_catalog_command.py tests/test_panel_status_commands.py`: **184 passed**. На head PR #292 `ec105df` GitHub Actions прошли: **2579 тестов** на Python 3.11 и 3.12; CodeQL, PowerShell syntax, Playerok SDK smoke и Dependency Review успешны. Откат — вернуть отпечаток к полям имени/authority и убрать regression. Внешний API и торговые операции не затрагивались.



## 2026-12-04 — безопасно диагностировать сбой Playerok inbox

Consumer продолжает откладывать событие при сбое загрузки или проекции и обрабатывать остальные события пакета. В журнал попадает только тип исключения; сообщение и ID сделки не раскрываются. Профиль: 152 passed; полная Python 3.12 регрессия: 2578 passed, 2 skipped. PR #296 squash-слит в integration (b469fb7); после слияния Python checks 47245192471, CodeQL 47245192428 и Dependency Review 47245199701 прошли. Live Playerok и реальные сделки не запускались; main не менялась.

## 2026-12-04 — проверять ID в начальной сверке Playerok

Начальная read-only сверка теперь применяет строгую проверку ID сделки, товара и чата до публикации `INITIAL_SYNC`, согласованную с durable callback: отклоняются управляющие символы, C1 и Unicode-разделители, непарные surrogate, внешние пробелы, URL/секретный фрагмент, чрезмерная длина и неподдерживаемый тип. Семь ID сделки были воспроизведены до исправления; добавлено ещё 6 сценариев item/chat. Playerok monitor/orders/event adapter/spool — **147 passed**, полный Python 3.12 набор на исходном PR — **2677 passed, 3 skipped**. После обновления ветки и добавления защиты перезапуска worker целевой профиль — **165 passed**. PR #317 squash-слит только в integration (`3e3bbf6414b6af4f5ec048adcad2bca2da0980b6`); CI на head `bf6bf007d1fc3eb072acc98df7eb487b0d9e264e`: Python checks [47307524307](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47307524307), CodeQL [47307524429](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47307524429), Dependency Review [47307524409](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47307524409) прошли. На merge SHA Python checks [47308032784](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47308032784), CodeQL [47308032790](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47308032790) и Dependency Review [47308040440](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47308040440) также прошли. Все сценарии используют fake SDK; площадка, бот, Steam/ASF, рабочие данные и выдача не запускались. `main` не менялась. Откат — revert проверки ID и тестов.
## 2026-12-04 — корректно сообщать о перезапуске Playerok worker

Запуск больше не сообщает успех, если старый inbox worker ещё жив, но уже получил сигнал остановки; второй параллельный поток не создаётся. До исправления регрессионный тест воспроизводился как **1 failed**; после исправления профиль `tests/test_playerok_inbox_worker.py` — **18 passed**, `git diff --check` прошёл. Полная Python 3.12 регрессия — **2660 passed, 3 skipped**. Изменение проверяет только синтетический поток и не запускает бота или площадку. Риск: вызывающий код должен повторить запуск после завершения старого потока. Откат — убрать проверку stop-события и регрессионный тест.

## 2026-12-04 — fail-closed при конфликтующих описаниях Steam

Пагинатор Steam теперь отклоняет разные payload описания для одного ключа `classid_instanceid`; одинаковое описание на соседних страницах по-прежнему принимается. Ранее поздняя страница молча перезаписывала описание, которое затем использовалось для классификации активов этого класса. Целевой `tests/test_steam_inventory.py` — **35 passed**; связанный Steam профиль — **78 passed**. PR #37 объединён только в integration коммитом `9d62c22eaed065b85303100915df2c9c4e97afc6`; post-merge Python checks [47312397222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47312397222), CodeQL [47312397210](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47312397210) и Dependency Review [47312409363](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47312409363) прошли. Использованы синтетические страницы: реальные Steam-сессии, API, runtime cache, Trade Offers и выдача не запускались; `main` не менялась.
## 2026-12-04 — сверять получателя Steam до POST

Профильный транспорт теперь до POST проверяет, что `partner` формы содержит допустимый SteamID64, а единственный HTTPS Referer ведёт на `steamcommunity.com/tradeoffer/new/` и указывает соответствующий account ID. Несовпадение или неоднозначная ссылка блокируются без вызова транспорта; проверка подтверждает согласованность полей, но сама по себе не подтверждает личность покупателя. Fake-профиль: **60 passed**; полный `py -3.12 -m pytest -q`: **2688 passed, 3 skipped** за 140,67 с; `compileall`, целевой `pyflakes` и `git diff --check` прошли. На кодовом commit `c2903cec`: Python checks [47333784887](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47333784887), CodeQL [47333784667](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47333784667), отдельный CodeQL [145044419615](https://github.com/koka7036-cyber/steam-cart-bot-v2/runs/145044419615) и Dependency Review [47333784855](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47333784855) прошли. Реальные Steam-запросы и передачи не выполнялись. Откат — вернуть транспорт, тесты и синтетический пример fake-магазина к предыдущему состоянию.
## 2026-12-04 — сверять токен Steam с Referer до POST

Профильный транспорт дополнительно проверяет, что `trade_offer_access_token` в JSON формы совпадает с единственным `token` в Referer; отсутствующий, некорректный или противоречивый параметр блокирует POST. Тест профиля теперь передаёт валидные синтетические данные и действительно проверяет отказ при отсутствии проверенной сессии. Профиль Steam transport/adapter/fake shop — **64 passed**; полный набор Python 3.12 — **2692 passed, 3 skipped** за 136,03 с; compileall, целевой pyflakes и `git diff --check` прошли. Использованы только fake вызовы; реальные Steam-запросы и передачи не выполнялись.
## 2026-12-04 — запретить автоматические перенаправления Steam POST

Профильный транспорт передаёт `allow_redirects=False`, чтобы один вызов не скрывал переход на дополнительный URL; неопределённый ответ по-прежнему не повторяется. RED/GREEN проверено fake HTTP callable. Связанный профиль — **64 passed**; полный набор Python 3.12 — **2692 passed, 3 skipped** за 136,15 с. Реальные Steam-запросы и передачи не выполнялись.

## 2026-12-04 — запретить перенаправления в runtime Steam POST

Фактический runtime `SteamTradeTransport` также передаёт `allow_redirects=False`. Ответы HTTP 301/302/303/307/308 больше не могут считаться успешной выдачей только по `tradeofferid`; классификатор возвращает `unknown`, без автоматического повтора. RED/GREEN проверено на fake HTTP callable и синтетических ответах: транспорт/ответ/профильный адаптер — **41 passed**, полный Python 3.12 набор — **2697 passed, 3 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. Steam, бот, ASF и реальные передачи не запускались.

## 2026-12-04 — отклонять неоднозначные Steam Trade URL

`extract_steam_trade_url()` теперь требует ровно один непустой `partner` и `token`, включая явный учёт пустых повторов. Иначе runtime брал первое значение, но сохранял исходный URL с конфликтующими параметрами в Referer. Четыре из пяти новых вариантов до исправления принимались; явный `:443` уже отклонялся extractor-ом. Целевой профиль — **10 passed**, полный Python 3.12 набор — **2702 passed, 3 skipped** за 136,72 с; `git diff --check` прошёл. Реальные внешние операции не запускались.

## 2026-12-04 — определить активный плагин, на котором падает ASF

Сверка исправила прежний вывод: путь из `InitCore() ... in [...]` — каталог данных BotForge, тогда как программа находится в `%LOCALAPPDATA%\Programs\appwin\resources\asf`. В активном `plugins` ASFEnhance.dll — **2.3.15.2**, совпадает со сборкой, названной последней ошибкой ASF V7.0.1.0; версия 3.0.0.4 есть только в резервной копии и официально заявлена для ASF 7.0.0.x. Найдены также активные ASFFreeGames 1.9.0.0 и ASFAchievementManager 1.1.0.0, совместимость которых с 7.0.1.0 не подтверждена.

Изолированная копия без bot/account-конфигов не дошла до `InitPlugins` за 30 секунд и остановилась на глобальной базе; это не подтверждает совместимость/несовместимость плагинов. Тестовые процессы остановлены, установленная ASF не менялась. `git diff --check` выполнен. На PR #325 для head `57c246f1bdc0195afe51e822ad5a24ad7f5fed31` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review (runs `47355134166`, `47355134156`, `47355134188`, `145118116500`).

## 2026-12-04 — подтвердить целевую версию ASFEnhance

Официальная таблица ASFEnhance указывает для 2.3.15.2 целевую ASF 6.3.0.2 и адаптацию под .NET 10; активный ASF 7.0.1.0/.NET 11 не соответствует этой матрице. Поэтому `ASFEnhance` является вероятной причиной `ReflectionTypeLoadException` при `InitPlugins`, хотя изолированный запуск не дошёл до загрузки плагина. ASFEnhance 3.0.0.4 заявлен для ASF 7.0.0.x, а совместимость с 7.0.1.0 не подтверждена. Установленный DLL не заменяли. Источники: [официальная таблица ASFEnhance](https://github.com/chr233/ASFEnhance/blob/master/README.md), [релиз 3.0.0.4](https://github.com/chr233/ASFEnhance/releases/tag/3.0.0.4).

## 2026-12-05 — сквозная fake-проверка восстановления Supplier Vault

Проверка keyring backup и SQLite snapshot ранее была разнесена по отдельным тестам. Добавлен полный синтетический сценарий: два материала шифруются разными исторической и текущей версиями; keyring архивируется, восстанавливается через fake Credential Manager и загружается тем же loader; восстановленная копия SQLite проходит AEAD/HMAC и `integrity_check`. Профиль keyring/vault — **69 passed**. Тест использует только временную SQLite и fake backend; системный Credential Manager, Azure, реальные ключи, поставщик и runtime не затрагивались. Полная регрессия до синхронизации с main: **2703 passed, 3 skipped**; проверки PR #316 и post-merge integration CI прошли. Issue #300 остаётся открытой до контролируемой deployment-проверки и подтверждённого per-unit формата LittleFox.

## 2026-12-05 — поиск и пагинация складской таблицы Web Dashboard

Добавлены локальный поиск по ID товара и постраничное отображение по 10 строк в списке остатков. Список остаётся авторизованным и ограничен API 100 SKU; интерфейс сообщает, когда достигнут этот предел. Фокусный профиль Web Dashboard — **76 passed**; полная регрессия — **2721 passed, 3 skipped**. Runtime и склад не меняются.
# 2026-12-05 — read-only остатки склада по товарам в Web Dashboard

Добавлены агрегаты остатков ядра по товару и endpoint `GET /api/inventory`, защищённый токеном и лимитом до 100 строк. В Web Dashboard появился отдельный раздел склада; локальная панель читает явный SQLite файл в режиме `mode=ro`, demo использует только синтетические данные. Физические ID складских единиц не отдаются. Фокусный профиль — 92 passed; полная регрессия — **2720 passed, 3 skipped**. PR #345 объединён в `main` коммитом `5b53966`; PR CI Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. Post-merge Python checks run [47487286776](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47487286776) и CodeQL run [47487286764](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47487286764) прошли. Визуальный скриншот не получен: встроенный Computer Use не смог активировать окно браузера. Торговый runtime, бот, ASF и реальные операции не запускались. Откат — revert PR #345.

## 2026-12-05 — поиск и пагинация заказов и каталога

Добавлены локальный поиск и страницы по 10 строк для заказов и каталога. Список загружается до 100 записей; фильтры площадки и состояния заказов продолжают работать через авторизованный API. Фокусный профиль — **77 passed**; полная регрессия — **2722 passed, 3 skipped**. Бизнес-состояние и внешние операции не меняются.

## 2026-12-05 — синхронизировать актуальный срез main

После слияния PR #364 актуальный `main` — `c220b970d7b0b30088b44ad3e85b9b7a35f7c0c1`. Верхние срезы `CURRENT_STATE.md` и `ROADMAP.md` обновлены; PR- и post-merge-проверки Python 3.11/3.12, браузерного Dashboard, PowerShell, Playerok SDK, CodeQL и Dependency Review прошли (post-merge run `47518803524`, CodeQL `47518803484`). Только документация; приложение и рабочий runtime не менялись. Проверка — `git diff --check`. Откат — вернуть SHA и состояние PR #362 в двух срезах и удалить эту запись.
## 2026-12-05 — уточнить актуальные пакеты ASF V7

По официальным страницам релизов подтверждены кандидаты ASFEnhance 3.0.0.4 для ASF 7.0.0.x и ASFFreeGames v1.11.0 с отдельной сборкой ASF 7/.NET 11. Предыдущая запись об отсутствии нового официального ASFFreeGames помечена как устаревшая; совместимость ASFEnhance с 7.0.1.0 и ASFAchievementManager с ASF 7 остаётся неподтверждённой. Только документация; активные DLL, настройки, авторизация, ASF и торговые операции не затрагивались. Проверка — сверка официальных release notes и `git diff --check`. Откат — удалить эту запись и соответствующее уточнение ASF в `ROADMAP.md` и `ASF_INTEGRATION.md`.
## 2026-12-06 — добавить явный Recovery Manager торгового ядра

Создан `МенеджерВосстановленияТорговогоЯдра`: при точном offline-подтверждении сначала переводит прерванные выдачи в `unknown`, затем восстанавливает истёкшие события перечисленных очередей. Без подтверждения не меняется состояние хранилища; тест проверяет порядок и повторный запуск. Компонент не подключён к автоматическому запуску и не вызывает внешние API. Targeted fake-профиль — **51 passed**; полная Python 3.12 регрессия — **2796 passed, 3 skipped**. `py_compile`, pyflakes и `git diff --check` прошли. Риск: production startup пока не гарантирует единый singleton/recovery owner. Откат — удалить модуль, интеграционный тест, unit tests и соответствующие записи документации.

## 2026-12-06 — запускать Recovery Manager под startup guards

`bot.py` теперь восстанавливает существующую SQLite-базу после telegram singleton/deployment guards и до запуска фоновых workers. Список ограничен текущей runtime-очередью `Playerok`; если база отсутствует, новая не создаётся. Ошибка восстановления блокирует workers и логирует только тип ошибки. `update_bot.ps1` включает новый модуль в deployment manifest. Fake-профиль — **108 passed**, deployment manifest — **20 passed**, полный набор — **2800 passed, 3 skipped**. В PR #386 прошли Python 3.11/3.12, Dashboard browser, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review; слияние в `main` ожидается. Бот, ASF, внешние API и торговые операции не запускались. Откат — revert PR #386; standalone Recovery Manager оставить.
## 2026-12-06 — read-only список профилей Steam в Dashboard

Добавлены bearer-защищённый `/api/steam/accounts` и отдельная страница «Профили Steam». Локальный источник проходит через текущий валидатор `steam_accounts.json`; demo показывает только синтетические записи. Отдаются только имя, отображаемое имя, SteamID64 и имя ASF-профиля (до 100 записей). Повреждённая конфигурация не маскируется под пустой список; интерфейс не утверждает, что Steam/ASF подключены. Связанные API/local/demo/browser тесты — **96 passed**; `py_compile` и `git diff --check` прошли. CI для кода `59d2992` прошёл по Python 3.11/3.12, Chromium, Windows build, CodeQL, PowerShell, Dependency Review и Playerok SDK smoke в Draft PR #395. Windows demo пересобран, smoke-check пройден, установленный файл совпадает с артефактом по SHA256; предыдущая сборка сохранена для отката. Бот, ASF, Steam и торговые операции не запускались. Откат — восстановить сохранённую установщиком предыдущую папку приложения; откат кода — убрать provider/endpoint, страницу, тесты и связанные записи из `CURRENT_STATE.md`, `ROADMAP.md`, `TESTING.md` и этой записи.

\n
