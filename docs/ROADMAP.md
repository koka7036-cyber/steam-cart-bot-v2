# ДОРОЖНАЯ КАРТА РАЗРАБОТКИ — Steam Cart Bot v2

## 2026-12-06 — безопасное завершение Playerok monitor

- [x] Добавить `PlayerokMonitor.stop()` с отменой asyncio task на его loop и ожиданием фонового потока.
- [x] Гарантировать вызов SDK `listener.stop()` и сохранять ошибку очистки как состояние `error`.
- [x] Останавливать monitor перед Playerok inbox worker; проверить безопасный повторный запуск.
- [x] Fake-профиль Playerok — **185 passed**; внешние сервисы и торговые операции не запускались.
- [x] Создать Draft PR [#394](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/394) по Issue #82; PR CI Python 3.11/3.12 и все смежные проверки прошли. Merge не выполнять.

## 2026-12-06 — нативная Windows-оболочка Dashboard

- [x] Добавить нативное окно demo/read-only с сохранением размера, локальным UI-профилем, диагностическим журналом и остановкой сервера по закрытию.
- [x] Собрать PyInstaller onedir и открыть EXE на Windows; проверить главную страницу, русскую навигацию и синтетические заказы в настоящем WebView2 окне.
- [x] Добавить Windows CI smoke-build, аудит закреплённых desktop-зависимостей и инструкции пересборки/установки.
- [x] Установить приложение в профиль текущего пользователя, сохранить предыдущие данные/ярлык как резерв и проверить цель рабочего ярлыка.
- [x] Получить CI результат: PR [#393](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/393) объединён; все проверки PR прошли.

## 2026-12-06 — восстановить backup после crash при sending

- [x] Снять encrypted backup после синтетического transport crash при persisted `sending`.
- [x] Восстановить архив и выполнить startup recovery: `unknown`, заказ на ручной проверке, reserve/unit заблокированы, повторного вызова нет.
- [x] `tests/test_runtime_backup.py`: **23 passed**; полный Python 3.12 набор — **2791 passed, 3 skipped**.

## 2026-12-06 — восстановление unknown выдачи после backup

- [x] После fake delivery `unknown` создать, проверить и восстановить encrypted backup в новый каталог.
- [x] Подтвердить состояние заказа `ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА`, резерв `manual_review`, блокировку единицы и отсутствие повторного вызова адаптера при replay.
- [x] `tests/test_runtime_backup.py`: **22 passed**; полный Python 3.12 — **2790 passed, 3 skipped**.

## 2026-12-06 — сквозная проверка restore fake-магазина

- [x] После fake выдачи создать, проверить и восстановить encrypted backup в новый каталог.
- [x] Повторить то же fake payment event и подтвердить сохранение завершённого заказа/выдачи и отсутствие второго вызова адаптера.
- [x] Подтверждённый и неизвестный результаты проходят restore/replay без второй выдачи; профиль backup — **22 passed**, полный набор — **2790 passed, 3 skipped**. Используются только временная SQLite и fake-компоненты.

## 2026-12-06 — read-only ASF Inventory GET transport

- [x] Добавить on-demand GET к точному `/Api/Bot/{bot}/Inventory/753/6` через существующую IPC-конфигурацию.
- [x] Отклонять небезопасный HTTP, query string и неправильный command endpoint; запретить redirects и принимать только успешный 2xx JSON.
- [x] Передавать ответ через fixture parser; mock HTTP/reader профиль — **79 passed**, полная регрессия — **2788 passed, 3 skipped**. Deployment manifest включает parser. Не подключать вызов к автозадачам, складу или выдаче и не использовать live IPC.
## 2026-12-06 — зафиксировать ASF Inventory response на fixture

- [x] Добавить parser ASF 7.0.1.0 без HTTP/IPC, конфигурации и runtime hookup.
- [x] Fail closed на неверной оболочке, неожиданном ASF bot, `null` коллекциях и несовпадающем app/context; выдавать только allowlist к текущему Steam page контракту.
- [x] Сверить композицию с account-scoped reader на synthetic fixture; targeted профиль — **62 passed**, полная регрессия — **2780 passed, 3 skipped**.
- [x] Сохранить текущий Steam inventory/Trade path и не заявлять account binding: ASF DTO не содержит SteamID64. Live IPC и реальные Steam операции не выполнялись.

## 2026-12-06 — безопасные пояснения к проблемным заказам

- [x] Добавить в общий список заказов русское поле причины/пояснения.
- [x] Показывать только известные коды FunPay и подтверждаемые флаги/состояния Playerok; неизвестный текст отбрасывать.
- [x] Указывать на не сохранённую в источнике причину, не придумывая детали для core-заказов.
- [x] Сделать поиск по пояснению, проверить авторизованный API и desktop/mobile браузер; полная регрессия — **2764 passed, 3 skipped**.
- [x] Сохранить read-only режим; данные, бота, ASF и внешние операции не затрагивать.
- [x] Обновить PR #378 после финальных локальных проверок; head `a2f6857` прошёл все 8 GitHub checks, включая Chromium Dashboard, Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. PR объединён в `main` коммитом `6b07fd8`.
- [x] На рабочем столе Windows ярлыки демо и локального read-only режима ведут в проверенную рабочую копию Dashboard; исходные `.lnk` сохранены рядом для отката.

## 2026-12-06 — read-only история операций заказа

- [x] Добавить ограниченную историю аудита точного заказа в Web Dashboard с безопасными русскими подписями и авторизованным API.
- [x] Читать только тип действия и время, не раскрывать `details_json`; неизвестные действия сводить к общей подписи.
- [x] Проверить демо UI на desktop/mobile и локальный read-only API тестами; полная регрессия: **2757 passed, 3 skipped**, браузерный профиль после финальной правки: **5 passed**.
- [x] Обновить архитектуру, состояние и тестовую документацию; PR #378 объединён в `main` коммитом `6b07fd8`, post-merge Python checks и CodeQL прошли.

Ограничение: интерфейс не показывает свободный текст причины ошибки из аудита. Бот, ASF, внешние торговые сервисы и реальные операции не запускались.

## 2026-12-05 — объединённый локальный список заказов

- [x] Подключить к read-only экрану Dashboard legacy ledgers FunPay и Playerok вместе со снимками SQLite ядра.
- [x] Объединять только при точном совпадении площадки и ID; несовпадающие состояния отправлять на ручную проверку.
- [x] Не выводить покупателя, чат, title лота, резерв, Steam asset ID или trade URL; неизвестные товар/количество оставлять явно неподтверждёнными.
- [x] Ограничить и протестировать чтение файлов без миграции/записи; добавить браузерную проверку новой таблицы.
- [ ] Не считать отображение локальных журналов подключением live Playerok/FunPay к торговому ядру; операции, синхронизация и автовыдача остаются выключенными.

## Актуальный срез на 2026-12-05

- Последний функциональный merge — PR #376 (`ce8aa40df39682ac60be6302defd983ca43fa309`): меню выделяет раздел по клику и позиции прокрутки, используя `aria-current="location"`. Post-merge проверки Python 3.11/3.12, браузера, PowerShell, Playerok SDK smoke и CodeQL прошли.
- PR #374 (`c7dac828c9ac050e52bc87c864fffd4222959a54`) отображает свежесть heartbeat выбранного процесса бота, не управляя им; post-merge CI прошёл. Последняя отдельная синхронизация документации до PR #376 — PR #375 (`fd3d55a0192e16369c5178f810f8c83e378caf2f`).
- Следующий запуск интерфейса для демонстрации: `py -3.12 -u run_dashboard.py --demo --port 0`. Демо использует синтетические данные и не запускает bot/ASF или торговые операции.
- PR #374 показывает в локальной панели свежесть `bot_heartbeat.json` из выбранного каталога данных; профиль состояния — 107 passed, браузерный — 4 passed. Компонент не проверяет Telegram API, не управляет и не перезапускает процесс. PR #371 ранее подключил read-only дату последнего `.scbkp` из явно заданного `CARDBOT_BACKUP_DIR`; имя и содержимое архива не читаются.
- PR #376 добавил активное состояние ссылки боковой навигации по клику и прокрутке; локальный Dashboard профиль — 86 passed, браузерный — 5 passed. Статус документации и post-merge CI синхронизированы после merge.
- PR #368 добавил навигацию «Система», «Аналитика», «Настройки» и защищённый read-only GET /api/settings. Проверки PR #368 и post-merge прошли; полная Python 3.12 регрессия тогда составила 2739 passed, 3 skipped.
- ASF: журнал последней ошибки указывает на активный ASFEnhance 2.3.15.2, предназначенный для ASF 6; официальные ASFEnhance 3.0.0.4 (ASF 7.0.0.x) и ASFFreeGames v1.11.0 (есть пакет ASF 7/.NET 11) найдены, но полная совместимость с установленной ASF 7.0.1.0 и ASFAchievementManager не подтверждена. Ничего в установленной ASF не менялось.
- Полная готовность к торговле остаётся **NO-GO**. Открытые внешние/операционные условия ведутся в Issues #133 (FunPay identity), #82 (Playerok), #62 (Steam/ASF) и #300 (Supplier Vault/LittleFox). Не считать наличие кода или зелёный CI подтверждением live-допуска.
- Записи ниже описывают этапы и фактические проверки на дату каждой записи; старые SHA `main` в них исторические.

## 2026-12-05 — обновить статус интеграционного ядра в main

- [x] PR #132 с общими контрактами торгового ядра объединён в `main` коммитом `405b60290f863913545a59087905fa02d199efd1`.
- [x] Текущий `main` `7434f33b844e5ffdac83e04234e1477ddfe1f42a` содержит этот merge; post-merge Python checks `47364323769` и CodeQL `47364323619` прошли.
- [ ] Не трактовать merge как допуск к торговле: production cutover, live выдача и закупки остаются выключены; FunPay identity, исторический Steam recipient mismatch и непроверенные контракты поставщиков требуют отдельных gates.
- [ ] Не вливать целиком расходящуюся интеграционную ветку без поэтапной проверки diff и CI.
- Проверка этого обновления — `git diff --check`; код и runtime не менялись. Откат — удалить эту запись.

## 2026-12-05 — отдельные статусы FunPay, Playerok и Steam в Web Dashboard

- [x] Добавить отдельную навигацию и карточки статуса на основе единственного уже загруженного `/api/status`.
- [x] Оставить неподтверждённое состояние неизвестным; не создавать отдельные сетевые проверки или действия.
- [x] Браузерный Desktop/Mobile и fail-closed профиль вместе со статусом и демо-тестами: **80 passed**; скриншоты просмотрены.
- [x] PR #355: Python 3.11/3.12, PowerShell, Playerok SDK smoke, Chromium browser, CodeQL и Dependency Review прошли (runs `47504171081`, `47504171091`, `47504171045`).
- [x] PR #355 объединён в `main` коммитом `e67a283aa19ed16b6c2cbaef60abf32006bfbe04`; post-merge Python checks `47504492810` и CodeQL `47504492771` прошли.

## 2026-12-05 — диаграмма прибыли по площадкам в Web Dashboard

- [x] Построить read-only SVG из `группы.площадки` текущего финансового API; поддержать прибыль, убыток, ноль, пустые данные и безопасные текстовые подписи.
- [x] Ограничить диаграмму 10 площадками и безопасно скрывать её при числах вне диапазона; мобильный контейнер прокручивается без переполнения страницы.
- [x] `tests/test_dashboard_browser.py tests/test_web_dashboard_status.py tests/test_dashboard_demo.py`: **79 passed**; браузерные Desktop/Mobile снимки визуально проверены.
- [x] Draft PR #353: Python 3.11/3.12, PowerShell, Playerok SDK smoke, Chromium browser, CodeQL и Dependency Review прошли (workflow runs `47501377933`, `47501377908`, `47501378027`).
- [x] PR #353 объединён в `main` коммитом `a4516f2a534f9183a8ca4d4f77dc6df4ae0b583c`; post-merge Python checks `47502098266` и CodeQL `47502098277` прошли.

## 2026-12-05 — поиск и страницы финансовых групп

- [x] Добавить отдельные поиск и пагинацию по 10 строк для групп товаров, площадок и поставщиков.
- [x] Ограничить выдачу 100 агрегированными группами на срез и показывать предупреждение при обрезке.
- [x] Целевой профиль: **100 passed**; полная регрессия: **2726 passed, 3 skipped**.

## 2026-12-05 — устойчивый запуск локальной панели

- [x] При занятом стандартном порте 8765 повторить запуск demo и local панели на свободном порте ОС.
- [x] Не переназначать явно указанный пользовательский порт; проверить конфликт для обоих режимов.
- [x] Фокусный запускной профиль: **5 passed**; полная регрессия: **2725 passed, 3 skipped**.

## 2026-12-05 — поиск и пагинация заказов и каталога Web Dashboard

- [x] Добавить поиск по площадке/ID/товару заказа и ID/категории/названию каталога.
- [x] Добавить клиентскую пагинацию по 10 строк; загрузку ограничить 100 записями.
- [x] Фокусный профиль Web Dashboard: **77 passed**; полная регрессия: **2722 passed, 3 skipped**.

## 2026-12-05 — поиск и пагинация складской таблицы Web Dashboard

- [x] Добавить поиск по ID товара и локальную пагинацию по 10 строк в загруженном списке остатков.
- [x] Сохранить безопасный `textContent` рендер и явно сообщать о пределе API в 100 SKU.
- [x] Целевой профиль `tests/test_web_dashboard_status.py tests/test_dashboard_demo.py tests/test_dashboard_local.py`: **76 passed**; полная регрессия: **2721 passed, 3 skipped**.

## 2026-12-04 — сверять получателя Steam до POST

- [x] Блокировать fake-only транспорт до POST, если SteamID64 формы не соответствует account ID единственного Referer Steam.
- [x] Общий extractor Trade URL теперь отклоняет повторные и пустые `partner`/`token`; до изменения четыре неоднозначных варианта принимались.
- [x] Фокусный профиль Steam-транспорта, адаптера и fake-магазина: **60 passed**; полный regression: **2688 passed, 3 skipped**; реальные внешние операции не запускались.
- [x] После исправления парсера: целевой профиль извлечения Trade URL — **10 passed**; полный `py -3.12 -m pytest -q` — **2702 passed, 3 skipped**; `git diff --check` прошёл.
- [x] Draft PR #324: Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли на кодовом commit `c2903cec`.
- [ ] Проверка фактического покупателя остаётся отдельной обязанностью авторизации заказа; эта сверка подтверждает только согласованность формы и Referer.

## 2026-12-04 — отклонять конфликтующие описания Steam-инвентаря

- [x] При повторном `classid_instanceid` отклонять различающиеся описания вместо тихой перезаписи; точные повторы на границе страниц сохранять.
- [x] Проверки Steam pagination — **35 passed**; расширенный профиль Steam inventory/accounts/reservations/session/transport — **78 passed**; `git diff --check` прошёл.
- [x] PR #37 объединён только в integration коммитом `9d62c22eaed065b85303100915df2c9c4e97afc6`. На точном merge SHA Python checks [47312397222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47312397222), CodeQL [47312397210](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47312397210) и Dependency Review [47312409363](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47312409363) прошли; повторные PR-triggered Python/CodeQL runs пропущены защитой от дублей. `main` не менялась.
- [x] Все проверки используют синтетические страницы; Steam API, реальные сессии, кэш, Trade Offers и выдача не запускались.

## 2026-12-04 — проверка строгих ID в Playerok INITIAL_SYNC после слияния

- [x] Обновить read-only сверку сделки, товара и чата теми же строгими границами ID, что используются callback и durable inbox.
- [x] Целевой профиль после обновления integration base: Playerok monitor/orders/event adapter/inbox worker — **165 passed**; `git diff --check` прошёл.
- [x] PR #317 squash-слит только в integration SHA `3e3bbf6414b6af4f5ec048adcad2bca2da0980b6`. На PR head прошли Python checks [47307524307](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47307524307), CodeQL [47307524429](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47307524429) и Dependency Review [47307524409](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47307524409); на merge SHA прошли Python checks [47308032784](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47308032784), CodeQL [47308032790](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47308032790) и Dependency Review [47308040440](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47308040440).
- [x] Тесты используют fake SDK; внешняя площадка, бот, Steam/ASF, production ledger и выдача не запускались. `main` не менялась.
- [ ] Не считать строгую валидацию ID подтверждением полноты удалённого Playerok snapshot или разрешением на выдачу.

## 2026-12-04 — read-only источник Azure Key Vault для Supplier Vault

- [x] Добавить явный selector `azure_key_vault` с Managed Identity; Windows остаётся default.
- [x] Читать только имена секретов для перечисленных ключевых версий через `get_secret`, без list/write и без fallback на локальные credentials.
- [x] Закрепить Azure SDK отдельно от базовой установки и добавить audit lock в CI/updater.
- [x] Локально: полный набор Python 3.12 — **2660 passed, 2 skipped**; три lock-файла прошли `pip-audit`; `git diff --check` пройден.
- [x] PR #314: Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли; после merge SHA `9fb53d62ab65e7237440e08d10345738d5259a82` Python checks run [47286897226](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286897226) и CodeQL run [47286897174](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286897174) также прошли. Dependency Review выполняется только для PR, поэтому post-merge повтор этой проверки workflow не предусмотрен.
- [ ] Generic VPS source, реальный Azure restore и производственное подключение остаются отдельными задачами.


## 2026-12-04 — отклонять непарные surrogate в общих marketplace ID

- [x] Закрыть проекцию Playerok-заказа при U+D800–U+DFFF в ID заказа или товара.
- [x] RED: четыре случая принимались; профиль — **33 passed**; полная Python 3.12 регрессия — **2643 passed, 2 skipped**.
- [x] Рабочие данные и внешние сервисы не затрагивались; откат — убрать проверку и тесты.

## 2026-12-04 — отклонять непарные surrogate из Playerok callback

- [x] Отвергать U+D800–U+DFFF в `deal_id` и `item_id` до UTF-8-кодирования и записи callback.
- [x] RED: **2 failed** с `UnicodeEncodeError`; профиль — **13 passed**; полная Python 3.12 регрессия — **2637 passed, 2 skipped**.
- [x] `compileall`, целевой `pyflakes` и `git diff --check` прошли.
- [x] PR #312: Python 3.11/3.12, PowerShell и Playerok SDK smoke — run `47278306306` прошёл; CodeQL `47278306351` и Dependency Review `47278306331` прошли.

## 2026-12-04 — закрыть callback Playerok от Unicode-разделителей ID

- [x] Отклонять C1 controls и U+2028/U+2029 в `deal_id` и `item_id` до помещения события в inbox.
- [x] Регрессия: **6 failed** до исправления; профиль callback adapter — **11 passed**; полная Python 3.12 — **2635 passed, 2 skipped**.
- [x] `compileall`, целевой `pyflakes` и `git diff --check` прошли; live Playerok и runtime не запускались.
- [x] PR #311: Python 3.11/3.12, PowerShell и Playerok SDK smoke — run `47275948252` прошёл; CodeQL `47275948298` и Dependency Review `47275948283` прошли.
- [x] PR #311 объединён только в integration (`cb764968`); post-merge Python checks `47276815727` и CodeQL `47276815795` прошли.

## 2026-12-04 — продолжать пагинацию после идентичного снимка

- [x] Сравнить повторный `deal_id` с полным нормализованным снимком и пропустить только точный повтор.
- [x] Продолжить pagination после повтора; не публиковать повторное событие и оставить проверку уникального количества против `total_count`.
- [x] Сохранить отказ `ConflictingDuplicateDeal` для отличающихся снимков; тестировать полное восстановление обхода fake-страницами.
- [x] Playerok monitor — **67 passed**; полная Python 3.12 регрессия — **2629 passed, 2 skipped**.
- [x] PR #310: GitHub Actions Python 3.11/3.12, PowerShell и Playerok SDK smoke — run `47273774306` прошёл; CodeQL `47273774229` и Dependency Review `47273774290` прошли.
- [x] PR #310 объединён только в integration (`5941d4f`); post-merge Python checks `47274696631` и CodeQL `47274696652` прошли.

## 2026-12-04 — применять новое расписание API поставщика

- [x] Воспроизвести на fake clock: смена интервала одного поставщика с 900 на 1800 секунд оставляла старый дедлайн и откладывала следующий probe.
- [x] Сохранять текущий интервал вместе с дедлайном; при изменении интервала запускать следующую проверку по новой конфигурации. Добавлен regression test.
- [x] Целевой профиль `tests/test_supplier_health_monitor.py`: **4 passed**; полный Python 3.12 набор: **2606 passed, 2 skipped**.
- [x] Только fake настройки/часы; реальные API, бот и ASF не запускались. Изменённые файлы: monitor, его тест и русская документация. Откат — revert исправления расписания.
- [x] На кодовом SHA `c0f9475` вручную запустить и проверить Actions Python checks (Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke; run `47238647673`) и CodeQL (run `47238679049`); оба успешны. Dependency-файлы не менялись, Dependency Review повторно не запускался.
- [x] PR #299 squash-слит только в интеграционную ветку `codex/publish-local-changes-2026-11-30` (merge commit `bc32245`); `main` не менялась. На итоговом SHA вручной Python checks run `47240715153` и CodeQL run `47240727426` прошли; повторный push-triggered Python run `47242029668` дублирует те же проверки и завис при завершении, отменён после прохождения идентичного запуска. Устаревший PR #298 закрыт: его функции уже покрыты текущей интеграционной реализацией. Push-triggered CodeQL run `47242029517` прошёл. Вызванный через PR CI пропущен настройкой workflow; Dependency Review прошёл.

## 2026-12-04 — устранить CodeQL alert в предпросмотре цен

- [x] Заменить regex для пользовательского числового параметра на ограниченную проверку ASCII-цифр и одной десятичной точки.
- [x] Проверки `tests/test_pricing_dashboard.py tests/test_web_dashboard_status.py`: **74 passed**; полный набор Python 3.12: **2554 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли.
- [x] PR #294 включён в интеграционную ветку коммитом `44249e7`; на head PR #132 CodeQL подтвердил отсутствие новых alerts, Python 3.11/3.12, PowerShell, Playerok SDK и Dependency Review прошли. PR #132 остаётся Draft, `main` не менялась.

## 2026-12-04 — показывать последнее состояние API поставщика

- [x] Подготовить независимое состояние до 32 поставщиков и передавать их компоненты через общий snapshot для Telegram/Web: отдельный файл на конфигурацию, запись по SHA-256 отпечатку без имени/endpoint/секрета; дубликаты блокируются. Совместный профиль `tests/test_supplier_health.py tests/test_system_status.py`: **39 passed**.
- [x] Сохранять минимальный атомарный результат уже выполняемого GET каталога без имени/URL/секретов в открытом виде; связывать его с текущей конфигурацией непрозрачным SHA-256 отпечатком.
- [x] Включить состояние в общий Telegram/Web snapshot; панель не делает сетевых запросов, успешный результат старше 15 минут обозначается устаревшим.
- [x] Добавить supplier health модуль в updater manifest и исключить runtime-файл из Git.
- [x] Не показывать успешным результат другой конфигурации поставщика; смена имени, домена или пути endpoint требует явной проверки каталога. Query-параметры и credentials не входят в отпечаток.
- [x] Старый формат health-файла v1 принимать как устаревший, но не как здоровое наблюдение; требовать новую явную проверку.
- [x] Целевой профиль на обновлённом коде: **184 passed**; GitHub Actions head `ec105df`: **2579 passed** на Python 3.11 и 3.12, CodeQL, PowerShell, Playerok SDK smoke и Dependency Review прошли.
- [x] Подключить `SUPPLIER_PROVIDERS_JSON` (до 32, строгая валидация, secret redaction, legacy single-provider compatibility), безопасный список `/suppliers` и явный выбор `/supplier_catalog НОМЕР`; разделить health-файлы по непрозрачному отпечатку.
- [x] Добавить выключенный по умолчанию monitor с opt-in интервалом 900–86400 секунд, первым bounded HTTPS GET, запретом redirect, общим lock с ручными запросами и lifecycle stop.
- [x] Целевой профиль runtime/HTTP/статуса/updater — **245 passed**; полный `py -3.12 -m pytest -q` — **2605 passed, 2 skipped**.
- [x] `py_compile` и `git diff --check` прошли; pyflakes чист для новых файлов, в `bot.py` остаются прежние предупреждения для `heartbeat.записать_heartbeat` и `expected_assets`.
- [ ] Проверка реальных API нескольких поставщиков, production credentials и закупочных путей не выполнялась; она остаётся отдельным безопасным эксплуатационным gate.

## 2026-12-04 — усилить migration restore regression

- [x] Проверить, что структурно целая, но содержательно отличающаяся SQLite-копия отклоняется после restore.
- [x] Migration rehearsal/preflight профиль: **69 passed**; compile, pyflakes и diff-check прошли.
- [ ] Полная репетиция реальных источников остаётся отдельным gate: нужны подтверждённые закрытые копии и явные карты; production-переключение не выполнялось.

## 2026-12-04 — закрепить требования ASF V7

- [x] Сохранить сообщение владельца: для запуска его обновлённого ASF требуется .NET 11.0; ASF не запускать постоянно, только при необходимости для работы.
- [x] Записать официальное требование .NET 11 для ASF V7.0.0.11 и различие package types.
- [x] Отделить runtime requirement от несовместимости API старых плагинов ASF V6.
- [x] Сверить предоставленный журнал и установленные runtime без запуска ASF: ASF V7.0.0.11 распознаёт .NET 11.0.0 и падает на `InitPlugins` с `ASFFreeGames 1.9.0.0`/`TypeLoadException`. Несовместимые изменения plugin API и исходники ASFFreeGames под ASF 6.1.3.3 делают этот плагин вероятным источником, но точный отсутствующий тип не установлен. ASF и бот выключены; ASF-файлы не менялись.

## 2026-12-04 — повторно сверить ASF V7 и текущие DLL

- [x] Подтвердить по последнему логу: ASF V7.0.1.0 распознаёт .NET 11.0.0 и падает при `InitPlugins` с `ASFEnhance, Version=2.3.15.2`.
- [x] Найти фактический каталог программы и подтвердить активную `plugins/ASFEnhance.dll` версии 2.3.15.2. Каталог `in [...]` из лога — data root BotForge; ASFEnhance 3.0.0.4 лежит только в резервной копии.
- [x] Зафиксировать дополнительные активные плагины: ASFFreeGames 1.9.0.0 и ASFAchievementManager 1.1.0.0; их совместимость с ASF 7.0.1.0 не подтверждена.
- [x] Сверить официальную матрицу ASFEnhance: активная 2.3.15.2 заявлена для ASF 6.3.0.2/.NET 10; это вероятная причина ошибки на ASF 7.0.1.0/.NET 11. Релиз 3.0.0.4 заявлен для ASF 7.0.0.x, совместимость с 7.0.1.0 не доказана.
- [x] Повторно проверить официальные релизы: ASFEnhance 3.0.0.4 (ASF 7.0.0.x) и ASFFreeGames v1.11.0 (отдельный пакет ASF 7/.NET 11) существуют; прежнее предположение об отсутствии нового ASFFreeGames больше не актуально. Эти пакеты не устанавливались.
- [x] Попытаться запустить изолированный ASF 7.0.1.0 без account-конфигов: core оставался на инициализации `GlobalDatabase`, до `InitPlugins` не дошёл за 30 секунд. Все тестовые процессы остановлены; установленную ASF не меняли.
- [ ] Проверить полный активный набор плагинов на ASF 7.0.1.0 в изоляции и определить совместимый набор; отдельно подтвердить ASFAchievementManager 1.1.0.0. Не переносить ASFEnhance 3.0.0.4 или ASFFreeGames V7 в активную установку до проверки.

## 2026-12-04 — офлайн-восстановление Supplier Vault keyring

- [x] Добавить ручной зашифрованный backup/verify/restore с предварительным обнаружением конфликтов и фальшивым backend для тестов.
- [x] Задокументировать разделённое хранение архива и парольной фразы, границы проверки и откат.
- [ ] Провести отдельное контролируемое восстановление в изолированном Windows Credential Manager перед эксплуатацией; реальное хранилище в разработке не менялось.

## 2026-12-03 — проверять атомарный резерв между процессами

- [x] Добавить Windows-совместимые `spawn` сценарии для обычного SKU и пяти точных Steam asset ID: при пересечении единиц успешен только один резерв.
- [x] Проверить повторное открытие базы и целостность после обеих гонок. Профиль SQLite core/exact reservations/marketplace conflict: **93 passed**.
- [ ] Проверка подтверждает локальную SQLite на одной машине; сетевой файловый сервер и несколько узлов не сертифицированы.

## 2026-12-03 — зафиксировать контракт LittleFox `delivery_data`

- [x] Сверить официальный OpenAPI v1.2.1 и сохранить минимальную fixture: `quantity` — integer 1–100, `delivery_data` — opaque string/null без схемы разделения на единицы.
- [x] Добавить регрессионный контрактный тест; decoder по-прежнему принимает только `quantity=1`. Профиль decoder/контракта: **9 passed**.
- [ ] Поддержка `quantity > 1` остаётся заблокированной до официальной схемы выдачи единиц для конкретного товара или подтверждённой обезличенной fixture.

## 2026-12-03 — read-only источник файлов Steam-сессий

- [x] Добавить проверяемый источник `<SteamID64>.json` в отдельную in-memory registry без миграции legacy session-файла или авторизации.
- [x] Проверить недействительный JSON, дублирующие ключи, несовпадение профиля, stale registry entry и отсутствие записи: **10 passed**; полная Python 3.12 регрессия: **2503 passed, 2 skipped**.
- [ ] Не подключать источник к runtime, пока не подтверждены безопасное создание/хранение файлов и привязка заказа, резерва и восстановления.

## 2026-12-03 — изолированный профильный Steam Trade transport

- [x] Получать сессию только из `SteamSessionRegistry` по явно выбранному SteamID64; отсутствующий/отозванный профиль должен закрывать отправку без fallback.
- [x] Сохранять однократный POST и нормализовать таймаут в `unknown` без утечки исключения; проверять только fake HTTP.
- [x] Профиль Steam/transport/manifest: **42 passed**; полная Python 3.12 регрессия: **2492 passed, 2 skipped**.
- [ ] Не подключать маршрут к runtime до отдельного безопасного связывания многопрофильного выбора, резерва и восстановления результата.

## 2026-12-03 — сквозной fake-путь Steam профиля и ядра

- [x] Проверить вместе SQLite-ядро, выбор Steam-профиля, точный пятиединичный резерв, профильную cookie, one-shot fake POST, durable offer ID и ручную сверку до списания товара.
- [x] Проверить replay оплаченного события после restart без нового резерва или Trade Offer; полный рабочий runtime остаётся изолированным.
- [x] Профиль — **144 passed**, полный Python 3.12 — **2493 passed, 2 skipped**; PR #275 объединён в `68b5ada`; PR и post-merge Python/CodeQL прошли.

## 2026-12-03 — read-only рыночная сводка Web Dashboard

- [x] Добавить ограниченный авторизованный `GET /api/market` и таблицу по сохранённой локальной истории; не запускать сетевые сканеры и не менять цены или лоты.
- [x] Не отдавать ID предложений/продавцов; при смешении валют или противоречивой истории не показывать недостоверное сравнение.
- [x] Целевой набор: **65 passed**; полный Python 3.12 набор: **2454 passed, 2 skipped**; compileall и diff-check прошли.
- [x] PR #269 (`521b64a`) объединён в integration commit `1630907`; PR и post-merge GitHub Actions Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли.

Этот срез показывает ранее сохранённые данные и не подтверждает текущие цены или наличие на площадках.

## 2026-12-03 — сценарное ценообразование в Web Dashboard

- [x] Показать безопасный `safe` и конкурентный `competitive` DRY RUN через общую модель себестоимости/ценообразования.
- [x] Принимать маржу и комиссии только как временные параметры запроса; не сохранять и не публиковать реальные цены.
- [x] Требовать явный предел изменения цены и останавливаться при его превышении.
- [x] Целевой профиль — **99 passed**; полный Python 3.12 набор — **2474 passed, 2 skipped**; updater import-closure, compileall, целевой pyflakes и diff-check прошли.
- [x] PR #270 объединён в integration squash-коммит `22a7fed`; PR и post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли (PR runs `47108809402`, `47108809441`, `47108809496`; post-merge runs `47109298305`, `47109298110`).

## 2026-12-03 — read-only заказы в Web Dashboard

- [x] Ограниченный авторизованный `GET /api/orders` с точными фильтрами площадки/состояния (по умолчанию 50, максимум 100) и русскоязычной таблицей.
- [x] SQLite read model открывается только в `mode=ro`; никакие резервы, выдачи, ключи идемпотентности и записи аудита в Dashboard не передаются.
- [x] Целевой профиль: **33 passed**; полная Python 3.12 регрессия: **2427 passed, 2 skipped**; compileall, целевой pyflakes и `git diff --check` прошли.
- [x] PR #264 объединён в integration squash-коммитом `be54fb3`; PR-проверки Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. Post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke и CodeQL прошли (Actions `47090726781`, `47090726672`).

Этот срез расширяет только read-only интерфейс; полная готовность Web Dashboard и Steam Cart Bot 3.0 не заявляется.

# Текущее уточнение — LittleFox rate limit

Обработка `429 Retry-After` в изолированном LittleFox-клиенте реализована и покрыта тестами; срок ожидания устойчив к перезапуску и общий для API-ключа. Следующий шаг поставщика — закрытие безопасных эксплуатационных блокеров из [Issue #300](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/300): фабрика runtime keyring пока не подключена к боту/импорту, VPS/Azure backend отсутствует, multi-unit формат LittleFox не подтверждён. Предиктивное ограничение запросов по минутной квоте пока не заявляется.

## 2026-12-03 — убрать повторный запуск CI на push и PR одного commit

PR #260 (`91350b1`) объединён в integration (`89a51b9`); обычные рабочие ветки проверяются один раз на PR, а post-merge push CI сохранён. Выявленный повтор для долгоживущего PR #132 устранён в PR #261 (`0e57e98`), merge commit `2a5f378`. На точном SHA Python checks `47079284461` и CodeQL `47079284370` прошли; jobs синхронизированного PR #132 были `skipped` (`47079294702`, `47079294818`). PR #261 прошёл Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Локально: новый контракт **2 passed**, полная регрессия Python 3.12 — **2406 passed, 2 skipped**.

## 2026-12-03 — валидировать диапазон SteamID64 в конфигурации

Загрузчик профилей теперь принимает только SteamID64 личного аккаунта из общего валидатора складской идентичности. Steam-тесты — **189 passed**, полный набор Python 3.12 — **2404 passed, 2 skipped**. PR #258 (`4cfc144`) объединён в integration коммитом `ca9e08f`; pre-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли; post-merge Python и CodeQL также прошли. Секреты, рабочие файлы, внешняя сеть и Steam операции не затрагивались.

## 2026-12-03 — проверять уникальность Steam и ASF-профилей

Загрузчик Steam-конфигурации fail-closed отклоняет несколько названий с одним SteamID64 или несколько SteamID, назначенных одному ASF-профилю. Целевой набор — **39 passed**, полная Python 3.12 регрессия — **2403 passed, 2 skipped**. PR #256 на `4eab995` объединён в интеграцию коммитом `b419fa9`; post-merge проверки Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. Внешние Steam API, рабочая конфигурация и Trade Offers не затрагивались.

## 2026-12-03 — блокировать выдачу по неподтверждённому FunPay lot ID

Неиспользуемый helper `mapped_sets_for_order()` больше не преобразует описательный lot candidate Cardinal в количество комплектов: он всегда возвращает отказ до подтверждения source-authored order-to-lot identity. Read-only `/catalog_funpay_preview` остаётся диагностикой и не меняет каталог, резерв или выдачу. Целевой профиль — **84 passed**; полная Python 3.12 регрессия — **2401 passed, 2 skipped**. PR #254 и post-merge Actions на integration commit `8552b4d` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Реальные FunPay события и выдача не задействованы; `main` не менялась.

## 2026-12-03 — сквозной fake-маршрут Steam

- [x] Соединить fake-магазин, атомарное SQLite-ядро и Steam account router в одном сценарии с пятью физическими asset ID; проверить выбор владельца, недостаточный остаток другого профиля и replay после рестарта без нового резерва. Целевой профиль: 74 passed; полная Python 3.12 регрессия: 2387 passed, 2 skipped; CI ожидается.

## Следующий этап — безопасная интеграция общего торгового ядра

- [x] Показывать агрегированное состояние существующего локального склада в Telegram и Web Dashboard через SQLite read-only соединение; не применять миграции и не считать локальный склад производственным остатком. Целевые тесты: 112 passed; полная Python 3.12 регрессия: 2386 passed, 2 skipped. PR #246 и post-merge Actions прошли на integration commit `871f6d3`.
- [ ] Продолжить подключение marketplace событий к durable ядру только после подтверждения идентичности лота и без перехода к реальной выдаче.
- [ ] Провести migration rehearsal на подтверждённой изолированной копии; production JSON и хранилище не переключать.

## Документация FunPay

- [x] Сверить имя `CARDBOT_DATA_DIR` в инструкции с runtime и удалить исправленные пункты из таблицы рисков.
## Обслуживание GitHub Actions — Node.js 24

- [x] Обновить checkout, setup-python и upload-artifact до major-версий Node.js 24 и закрепить выбор тестом; PR #244 и GitHub Actions на его head прошли.

## Обновление 2026-12-03 — диагностировать конфликт повторной сделки Playerok

При начальной пагинации монитор сравнивает повторный `deal_id` с сохранённым нормализованным снимком статуса, товара, названия и чата. Конфликт возвращает `ConflictingDuplicateDeal`; идентичный повтор остаётся fail-closed как неполная страница из-за проверки полноты `total_count`. Playerok профиль — **134 passed**, полная Python 3.12 регрессия — **2376 passed, 2 skipped**. PR #242 включён в integration commit `34d17c7`; post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. Реальная площадка не вызывалась.

## Обновление 2026-12-03 — покрыть пятиединичный сценарий тестового магазина

Fake-магазин теперь имеет restart/replay сценарий для комплекта из пяти товаров: событие оплаты остаётся durable при пустом складе, подтверждённое fake-пополнение попадает в общий склад через decoder/vault, затем резервируется и выдаётся ровно один раз. Профиль — **119 passed**, полная Python 3.12 регрессия — **2372 passed, 2 skipped**. PR #240 и post-merge CI на `16547db` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Проверка не расширяет LittleFox decoder и не подключается к runtime; реальные платежи, закупки и выдача не выполнялись, `main` не менялась.

## Обновление 2026-12-03 — проверять восстановление Supplier Vault без раскрытия материала

Добавлен offline preflight закрытой SQLite schema v11: временная копия, структурная проверка, keyring coverage, AEAD/HMAC всех encrypted receipts, отказ при legacy plaintext receipts. Целевой набор — **109 passed**, полный набор Python 3.12 — **2371 passed, 2 skipped**; compileall, pyflakes и diff-check прошли. Временные тесты проверяют неверный/отсутствующий ключ, tamper, sidecar и отсутствие изменений исходного файла. Все GitHub Actions PR #238 и post-merge проверки на `7405233` прошли; изменение включено в интеграционную ветку. `main` не менялась.

## Обновление 2026-12-03 — соединить fake-магазин и Playerok recovery

Сквозной fake-сценарий перенесён с зависимого PR #226 на актуальную интеграционную ветку, уже содержащую Playerok recovery. Совмещённый профиль — **249 passed**, полный набор Python 3.12 — **2247 passed, 2 skipped**; compileall, pyflakes и diff-check прошли. CI объединённой версии ожидается после push. `main`, runtime и внешние операции не затрагивались.

## Обновление 2026-12-03 — перепроверить Playerok status на актуальной интеграции

Общий read-only snapshot Telegram/Web сохраняет состояние Playerok monitor после обновления integration base `974ca1c`. Целевой профиль — **90 passed**, полный Python 3.12 набор — **2365 passed, 2 skipped**; compileall и diff-check прошли. Все GitHub Actions PR #236 на `7b1f34d` и post-merge проверки интеграции `a70d5a9` прошли; изменение включено в отдельную интеграционную ветку, `main` не менялась.

## Обновление 2026-12-03 — проверить сквозной fake поток оплаты и пополнения

Скомпонованы уже существующие фейки оплаты, marketplace inbox, поставщика, encrypted vault и выдачи в одном restart-сценарии: paid-событие ждёт при пустом складе, после fake-поставки возобновляется и выдаёт ровно один раз. Целевой профиль — **105 passed**, полный Python 3.12 набор — **2236 passed, 2 skipped**; `compileall`, pyflakes, diff-check и secret scan прошли. GitHub Actions на `507f380` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Это только тестовый стенд; реальные API и runtime не подключены.

## Обновление 2026-12-03 — быстрее осушать накопившуюся очередь Playerok

Фоновый worker может выполнить до пяти полных локальных пакетов по 10 receipts за цикл, затем выдерживает штатный интервал. Неполная партия, исключение или shutdown останавливают drain. Профиль worker — **17 passed**; runtime marketplace и выдача не задействованы.

## Обновление 2026-12-03 — не обрывать Playerok reconciliation на 120 сделках

Стартовый обход продолжает курсорную пагинацию до конца списка, независимо от количества страниц. Закреплённая модель SDK требует `total_count`, поэтому его отсутствие, неверный тип или смена значения блокируют обработку. Также fail-closed повтор ID/cursor, некорректный размер ответа, пустая страница с признаком продолжения или несовпадение наблюдаемого количества. Тесты Playerok monitor — **61 passed**, связанный профиль — **142 passed**. Стабильный snapshot API не гарантирован: проверка не доказывает полноту, если площадка заменит одну сделку другой с неизменным общим количеством.

## Обновление 2026-12-03 — включить все известные статусы в Playerok reconciliation

На предыдущем срезе read-only запрос уже использовал `statuses=None`, чтобы синхронизировать все исходящие сделки и восстанавливать их статусы после пропуска callback. Тогда сохранялся лимит пяти страниц; он снят следующим обновлением выше.

## Обновление 2026-12-03 — безопасно оценивать legacy поставочные записи

Добавлен preflight для закрытой копии SQLite: агрегирует защищённые, незашифрованные и неконсистентные receipts, не раскрывая ID/материал. Поддерживает schema v7 и закрывает migration gate при незашифрованных строках. Аудит-профиль — **5 passed**, расширенный migration audit профиль — **48 passed**, полный набор Python 3.12 — **2211 passed, 2 skipped**. CI для этого изменения запускается после push. Это не пере-шифрование, key validation или production cutover.

## Обновление 2026-12-03 — запретить открытый импорт материала поставщика

Публичный SQLite импорт caller-provided unit ID закрыт, а supplier facade теперь требует decoder и AES-GCM vault. Это устраняет простой путь, который мог записать `delivery_data` в общий склад как plaintext ID. Тесты vault и facade — **33 passed**; полный Python 3.12 набор — **2206 passed, 2 skipped**. Для кода `8861a1350bd9d95c54dcbe301136b865b089b8b2` GitHub Actions Python checks, CodeQL и Dependency Review прошли. Мигрированные legacy строки не изменяются и требуют отдельного audit перед любым production cutover.

## Обновление 2026-12-03 — восстанавливать пакет Playerok inbox после ошибок

Consumer теперь откладывает конкретное событие при неожиданной обычной ошибке ledger/catalog/projection и продолжает обработку остальных событий уже захваченного пакета. Это предотвращает лишнее ожидание lease для непроцессированных событий. Новый тест покрывает ошибку loader при двух receipts; consumer профиль — **16 passed**, полный набор — **2209 passed, 2 skipped**. Для кода `f0f8686a4eb2d0f747baa0d7f0d7318a908cc13e` GitHub Actions Python checks, CodeQL и Dependency Review прошли. Live runtime не затрагивался.

## Обновление 2026-12-03 — проверка Playerok event digest и CI

Playerok inbox consumer теперь доказывает, что хеш события соответствует его deal ID, типу, статусу и допустимым необязательным полям записи legacy ledger; подделанный digest уходит в ручную проверку до создания snapshot. Новый regression-тест проверяет отказ и отсутствие snapshot. Playerok профиль — **132 passed**, полный набор — **2208 passed, 2 skipped**. Для commit `ca7470a7cb5051f4229d97c39ca5df8a6651f351` GitHub Actions Python checks, CodeQL и Dependency Review завершились успешно. Изменение опубликовано в Draft PR #224; `main` не менялся. Runtime и реальные сделки не затрагивались.

## Обновление 2026-12-03 — физический состав резервов и SQLite schema v10

Составные резервы сверяют физические единицы отдельно от заказанного числа наборов при завершении, recovery, отмене и чтении защищённого материала. Добавлены четыре fake-регрессии; эта запись фиксирует исторические результаты на момент исправления: полный Python 3.12 набор — **2207 passed, 2 skipped** до последующей очистки SQL-запроса; Actions проходили для тогдашнего head `f89c50a`. Документация описывает миграцию v9→v10. Текущий актуальный результат отражён в верхних записях. Runtime и production миграция не затрагивались.

## Обновление 2026-12-03 — локальный spool перед Playerok callback

Playerok listener и начальная sync теперь сначала сохраняют нормализованное событие в отдельный runtime sidecar, затем вызывают legacy handler; при исключении событие повторяется при следующем запуске до сетевого соединения. Sidecar ограничен и не содержит сообщений/ссылок/секретов, включён в тест зашифрованного backup/restore и исключён из Git/updater. Playerok профиль — **115 passed**, backup/restore — **1 passed**, runtime/deployment policy — **6 passed**; полная Python 3.12 регрессия — **2191 passed, 2 skipped**; compileall и `git diff --check` прошли. Actions ещё не запускались. Это защищает уже полученное callback событие от локального сбоя, но не восстанавливает событие, которое площадка не доставила и которое уже вышло из выборки открытых статусов.

## Обновление 2026-12-03 — отклонять циклы курсора Playerok

Начальная синхронизация теперь обнаруживает повтор любого уже использованного cursor до достижения общего лимита страниц и закрывается как `IncompletePagination`. Fake-сценарий A → B → A проходит в профиле `tests/test_playerok_monitor.py`: **48 passed**; полная Python 3.12 регрессия: **2186 passed, 2 skipped**; compileall и `git diff --check` прошли. GitHub Actions для этого среза ещё не выполнялись. Это укрепляет обработку некорректного ответа пагинации, но не доказывает полноту API-выборки при пропавшем callback и не снимает известные ограничения восстановления.

## Обновление 2026-12-03 — согласовать владельца outbox при recovery Playerok

Восстановленное событие несёт `is_recovery_sync`: callback оставляет write-ahead флаг monitor-у; monitor снимает его после успешного возврата и сравнения актуального snapshot. Это устраняет двойную очистку после сбоя enqueue. Сквозная временная проверка проходит путь от отказа callback до SQLite read-only snapshot после повторного relay. Playerok профиль — **110 passed**; полная Python 3.12 регрессия — **2185 passed, 2 skipped**; compileall и `git diff --check` прошли. Production не подключается.

## Обновление 2026-12-03 — восстанавливать Playerok relay после сбоя между хранилищами

Добавлен JSON outbox-флаг `core_snapshot_sync_pending` вокруг записи минимального события в SQLite inbox. Повторный запуск Playerok monitor уже умеет передать такие снимки в ядро; обработчик теперь оставляет флаг до подтверждённого enqueue и его записи в ledger, включая случай ошибки очистки и гонку с более новым snapshot. Дедупликация учитывает listing ID и допустимое количество без раскрытия их в payload; consumer проверяет полученный digest без доступа к отредактированным полям. Целевой профиль Playerok: 63 passed; полный Python 3.12 набор: 2184 passed, 2 skipped; `compileall` и `git diff --check` прошли. Actions для `bafde045`: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review прошли. Этот механизм закрывает потерю relay в промежутке между двумя локальными хранилищами, но не является общей транзакцией и не подключает operational выдачу.

## Обновление 2026-12-03 — сохранять работу Playerok при сбое уведомлений

`handle_playerok_event()` теперь не прерывает listener из-за ошибки Telegram после записи callback в legacy ledger и durable inbox; отказ persistence/enqueue по-прежнему приводит к ошибке callback. Профиль Playerok — 41 passed, полный Python 3.12 regression — 2178 passed и 2 skipped. Это улучшает восстановление событий, но не включает live выдачу и не делает Playerok write-интеграцию.

## Обновление 2026-12-03 — изолировать проверку администратора для ручной сверки

Добавлен фасад с fail-closed checker-ом, фиксированными категориями источника и actor ID в audit JSON; SQLite schema остаётся v11. Фасад не подключён к runtime. Он закрывает только проверку полномочий в будущем доверенном интерфейсе, но не устанавливает достоверность результата и не снимает блокировку после `failed`. Локально целевой профиль — **86 passed**, полный набор — **2275 passed, 2 skipped**; `compileall`, pyflakes и diff-check прошли. GitHub Actions на `a3228ac` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review.

## Обновление 2026-12-03 — ручное подтверждение результата после recovery

SQLite core теперь позволяет вызывающему слою зафиксировать проверенный `delivered`/`failed` результат `unknown` выдачи при точном совпадении внешнего ID. Успех атомарно списывает фактический `unit_count`; подтверждённый отказ не снимает ручную блокировку и не создаёт повторную доставку. Сам store не проверяет оператора или внешний факт; эти проверки нужны в будущем административном адаптере. Тесты обнаружили старое сравнение физических единиц с числом наборов; оно исправлено в финализации и restart recovery. Полная регрессия: **2262 passed, 2 skipped**; CI на `1c1c83d` прошёл.

## Обновление 2026-12-03 — сохранять идентификатор внешней выдачи

SQLite торгового ядра расширено с schema v10 до v11: внешний provider/reference сохраняется один раз на intent, точный повтор безопасен, повторное использование ссылки блокируется, а ссылка остаётся доступна после восстановления неопределённой выдачи. Полный локальный прогон Python 3.12: **2252 passed, 2 skipped**; CI для `ddc33ba83d1a62e12577c74ddbc0383fd1a1193f` (Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL, Dependency Review) прошёл. Изменение не подключает адаптер к runtime и не разрешает автоматический повтор или реальную выдачу.

## Обновление 2026-12-03 — устойчиво читать выбор Steam-профиля

Исправлен сбой загрузчика при JSON-массиве/объекте в поле `active`: теперь некорректное значение не падает на проверке словаря, а использует прежний fallback к первому проверенному аккаунту. Синтетическая регрессия до исправления показала `TypeError`; профиль Steam account — **10 passed**, полный Python 3.12 — **2242 passed, 2 skipped**. Конфигурация и сессии не меняются.

## Обновление 2026-12-03 — склад по Steam-профилям

Добавлены owner-aware проекция остатков и read-only composer полного пакета inventory snapshots с раздельными результатами по SteamID. Composer проверяется fake reader/ledgers в тестах `test_steam_account_inventory.py` и `test_steam_account_inventory_projection.py`. Изолированный `SteamAccountReservationRouter` требует явный порядок профилей, свежий owner-scoped snapshot (не старше 120 секунд), активную сессию и точную карту `unit_id -> product_id`, затем атомарно резервирует ровно пять единиц на набор в локальном ядре. После конфликта профили автоматически не переключаются. `services/steam_product_mapping.py` теперь загружает версионированный локальный JSON allowlist, проверяя канонические unit ID и принадлежность product ID существующему локальному каталогу; отсутствующий файл даёт пустую карту. Это лишь явная операторская конфигурация: соответствие Steam Community Inventory товару не подтверждается API, поэтому не выдаётся за авторитетный источник и не подключено к runtime. Переключение production и реальная выдача остаются закрыты.

Аудит метаданных `C:\CardBot` не подтвердил production-источник legacy ledger: по именам файлов обнаружены только два `dispatcher-preflight-*/sqlite-probe.db`. Они не используются для миграции; source of truth, backup и восстановление production данных остаются неподтверждёнными.

## 1. Главная цель

Проект развивается не как бот только для Steam Cards, а как универсальный цифровой магазин и торговая система.

Steam Cards остаются одним из направлений, но архитектура должна позволять добавлять другие цифровые товары, категории, поставщиков и торговые площадки без переписывания ядра.

Главная торговая площадка на текущем этапе — FunPay.
Playerok сохраняется и не должен ломаться.

Система должна постепенно поддерживать:
- универсальные цифровые товары и категории;
- склад;
- закупки;
- закупку дешёвых лотов у других продавцов FunPay;
- закупку у внешних поставщиков;
- расчёт себестоимости и прибыли;
- сканирование рынка;
- автоматическое ценообразование;
- автоматическое пополнение склада;
- аналитику;
- подключаемые модули;
- ИИ-помощника;
- дополнительные торговые площадки.

## 2. Зафиксированный технологический стек

- Python — основной и фиксированный язык проекта.
- Текущее production/runtime-хранилище — локальные JSON-файлы с атомарной заменой. Для реализации требований P1 добавлено изолированное транзакционное ядро SQLite; оно пока не подключено к runtime.
- Перевод источника истины с JSON на SQLite выполнять только после dry run миграции, резервной копии с проверенным восстановлением, сверки записей и отдельной проверки deployment/ACL. PostgreSQL — только при реальной необходимости масштабирования.
- FastAPI — не интегрирован; рассматривать при подтверждённой потребности в серверном API.
- Telegram — интерфейс управления.
- JSON / YAML / TOML — конфигурация, где это уместно.
- PowerShell — работа в Windows.
- Bash / Docker — позже для Linux/VPS.
- Redis — только если появится конкретная необходимость в очередях, кэше, блокировках, ограничении запросов или распределённых рабочих процессах.
- Фреймворк интерфейса — не фиксируется заранее; добавляется только при реальной необходимости.

Стек не пересматривается без конкретной технической причины.

## Первый срез Steam Cart Bot 3.0

Общий прикладной слой строится поверх существующих FunPay и Playerok ledger. `services/trading_core.py` содержит контракты заказа, резерва, выдачи и события, а также интерфейсы хранилища, менеджера резервов/выдачи, шины событий и очереди задач. `services/sqlite_trading_store.py` реализует локальное транзакционное хранилище ядра, атомарный резерв, durable inbox событий, журнал intent выдачи, аудит и восстановление без автоматического повтора; миграции v1→v2→v3→v4→v5→v6→v7→v8→v9→v10 сохраняют данные; v7 атомарно регистрирует импорт подтверждённых поставок; v8 хранит только AES-GCM ciphertext материалов поставщиков и версии внешнего ключа; v9 хранит квитанции обычного зачисления нормализованных складских единиц для идемпотентного повтора; v10 отдельно хранит физическое число единиц в резерве составного заказа; `настройка_keyring_из_окружения()` строго загружает уже созданные ключи из env по явному вызову, но не подключена к runtime и не заменяет защищённое хранение/backup ключей; inbox claims защищены сроком lease и fencing token; Playerok consumer CAS-сохраняет внешний normalized snapshot отдельно от operational заказа и склада и обрабатывает receipts через `ОчередьЗадач` с namespace `Playerok`. `services/sqlite_task_queue.py` реализует durable очередь задач поверх того же inbox. `services/playerok_inbox_worker.py` периодически обрабатывает её пакетами до 10 событий с интервалом 15 секунд и управляемой остановкой; это read-only reconciliation без operational заказа, резерва или выдачи. `tests/fakes/local_shop.py` запускает локальные сценарии на настоящей тестовой логике ядра с fake-площадкой и fake-выдачей. Полная runtime-интеграция адаптеров всё ещё не выполнена, переключения источника истины и реальные торговые действия не выполнялись.

Для P3 добавлены account-scoped Steam Card unit ID (`steam-card:v1:<SteamID64>:<assetid>`), атомарный резерв точных физических единиц, `services/steam_inventory_reservation_adapter.py`, in-memory `services/steam_session_registry.py` и read-only `services/steam_account_inventory.py`. Reader поддерживает пакетное чтение нескольких заранее проверенных профилей в независимые снимки; пакетный runtime cache пока не реализован. `update_inventory_cache()` подключён к reader и текущей проверенной однопрофильной сессии: полный снимок записывается в legacy cache с `steamid64`, а picker блокирует отсутствующий/чужой owner. Новые FunPay и PIN резервы также сохраняют `steamid64`; перед POST владелец сверяется с reservation ledger и настроенным профилем. Legacy-резервы без owner остаются на ручной проверке. Многопрофильный runtime HTTP transport и переключение сессий не реализованы. Существующие cookies/session-файлы не менялись; реальные авторизация и Trade Offers не выполнялись.

Сквозной fake-магазин дополнительно проверяет конкурентные FunPay и Playerok очереди на последнюю единицу общего SKU: SQLite допускает ровно один резерв и один вызов fake-выдачи, второе событие откладывается. Это подтверждает транзакционную гарантию изолированного ядра, но не означает, что live адаптеры подключены к нему.

Срез 2026-12-02 усиливает отдельную fake-цепочку поставщика: подтверждённая fake-поставка импортируется через привязанный decoder и внешний vault, а не как обычные складские ID. Тест покрывает сбой сразу после commit, повторное восстановление без дубля, резервирование в ядре и авторизованное чтение через fake-адаптер. Реальные закупки и runtime остаются выключены; LittleFox quantity > 1 блокируется до подтверждения официального формата.

Общий прикладной слой строится поверх существующих FunPay и Playerok ledger. `services/trading_core.py` содержит контракты заказа, резерва, выдачи и события, а также интерфейсы хранилища, менеджера резервов/выдачи, шины событий и очереди задач. `services/sqlite_trading_store.py` реализует локальное транзакционное хранилище ядра, атомарный резерв, durable inbox событий, журнал intent выдачи, аудит и восстановление без автоматического повтора; v1→v2→v3→v4→v5 миграции сохранения данных покрыты тестами; inbox claims защищены сроком lease и fencing token; Playerok consumer CAS-сохраняет внешний normalized snapshot отдельно от operational заказа и склада. `tests/fakes/local_shop.py` запускает локальные сценарии на настоящей тестовой логике ядра с fake-площадкой, fake-выдачей и read-only fake-поставщиком. `ЛокальныйПлатёжныйШлюз` моделирует синтетические `payment_pending`, `paid` и `payment_failed` без сетевого/финансового IO; отказ не сохраняет operational-заказ, резерв или выдачу, новая попытка может пройти успешно. Настоящий платёжный шлюз и закупочный API не подключены. Каталог поставщика не импортируется в общий склад; событие `paid` при пустом локальном остатке откладывается, а ошибка каталога не маскируется. Всё это изолировано от существующих ledger; runtime переключения и реальные торговые действия не выполнялись.

Прикладные следующие шаги:
1. Продолжить интеграцию площадок через проверяемые границы: Playerok сохраняет legacy ledger, публикует минимальное идемпотентное metadata-событие и read-only consumer сверяет receipt с ledger и точным соответствием каталога. Начальная синхронизация открытых сделок `INITIAL_SYNC` также заполняет только CAS snapshot; operational order и резерв не создаются. Legacy ledger остаётся источником истины. FunPay Cardinal bridge остаётся только read-only кандидатом. Повторный аудит upstream commit `ca8faf3c` подтвердил, что `event.lot_id` выводится из сравнения `e.order.description`, а модели `OrderShortcut` и полного `Order` не объявляют отдельного lot ID. Parser `/api/orders/get` тоже не извлекает такой атрибут, но фактический raw payload и официальная схема не доступны; поэтому отсутствие ключа в самом ответе не доказано. Issue #133 и задача интеграции помечены **ЗАБЛОКИРОВАНО** до безопасной redacted fixture/schema сырого endpoint или официального контракта. Не передавать candidate в product mapping, резервирование или выдачу.
2. Recovery Playerok теперь сохраняет флаг ожидающей синхронизации terminal-статуса в legacy ledger и повторно публикует событие при следующем запуске, пока callback ядра не подтвердит приём. Отдельно расследовать зафиксированный Steam recipient mismatch; заказ и резерв остаются в ручной проверке до подтверждённого исхода, повторная выдача запрещена.
3. Подготовить пробный прогон сверки и обратимую миграцию в SQLite с доказательством резервного копирования и восстановления, проверкой целостности и без автоматического переключения runtime. Есть preflight legacy FunPay/Steam JSON и staging-репетиция на временной SQLite по явной карте; по умолчанию база удаляется, а дополнительная команда может атомарно сохранить её как новый staging-файл после явного подтверждения. Если cache snapshot содержит `steamid64`, rehearsal сверяет владельца и numeric asset ID в `asset_to_unit`; reservation/tombstone должен независимо подтверждать владельца. Источники JSON не меняются, `production_ready=false`, terminal-заказ `delivered`/`completed` без явных списанных единиц блокируется. Inventory cache содержит доступный остаток и отфильтровывает резервы, поэтому конфликтом считается повторное присутствие зарезервированного ID в кэше. Остаются неподтверждёнными production source of truth, соответствие реальных товаров, восстановление production backup и полноценные importer/rollback/cutover; staging export не подключён к runtime.
3. Подготовить пробный прогон сверки и обратимую миграцию в SQLite без автоматического переключения runtime. Есть preflight legacy FunPay/Steam JSON и staging-репетиция на временной SQLite по явной карте; до PASS она создаёт независимую SQLite Backup API-копию и сверяет восстановленные schema, integrity, foreign keys и все строки заказов, складских единиц, резервов и их связей. По умолчанию обе базы удаляются, а дополнительная команда может атомарно сохранить staging после явного подтверждения. Источники JSON не меняются, `production_ready=false`, terminal-заказ `delivered`/`completed` без явных списанных единиц блокируется. Inventory cache содержит доступный остаток и отфильтровывает резервы, поэтому конфликтом считается повторное присутствие зарезервированного ID в кэше. Остаются неподтверждёнными production source of truth, соответствие реальных товаров, восстановление production backup и полноценные importer/rollback/cutover; staging export не подключён к runtime.

Локальное воспроизводимое тестовое окружение — Python 3.12 в `.venv312` согласно CI. `.venv` на Python 3.15 не является проверенной средой проекта.

## 3. Архитектура

### Управление
Telegram-панель управления.

### Ядро приложения
- управление заказами;
- управление складом;
- закупки;
- автоматическое ценообразование;
- расчёт себестоимости и прибыли;
- аналитика;
- система контроля рисков;
- система подключаемых модулей;
- слой ИИ-рекомендаций.

### Подключения
- FunPay;
- Playerok;
- внешние поставщики;
- будущие торговые площадки.

## 4. Этап P0 — надёжное торговое ядро

Статус: **P0-01…P0-09 завершены и находятся в `main`.** Финальный read-only аудит P0-09 завершён; PR #90, #91, #92 и #93 смёржены после успешных проверок. Подтверждённого нового production-дефекта не найдено.


Цель: сделать безопасную основу, на которой можно строить автоматизацию.

### P0-01 — безопасность /fp
**Статус: ЗАВЕРШЕНО. PR #78 смёржен.**

- `/fp` — только чтение;
- `/fp status` — только чтение;
- `/fp_status` — только чтение;
- эти команды не меняют Golden Key;
- эти команды не меняют конфигурацию;
- безопасная проверка подключения;
- отдельная административная настройка Golden Key через `/fp_set_key`;
- регрессионные тесты read-only границы.

### P0-02 — заказы
**Статус: ЗАВЕРШЕНО. PR #79 смёржен.**

Исправлен fail-closed загрузчик журнала FunPay: повреждённый или структурно некорректный журнал больше не подменяется пустым состоянием.

Состояния:

`NEW → PROCESSING → DELIVERED`

или

`PROCESSING → FAILED / CANCELLED`

Не допускать повторной обработки после повторного события, тайм-аута, перезапуска или повторного запроса.

### P0-03 — защита от повторной выдачи
**Статус: ЗАВЕРШЕНО. PR #88 смёржен.**

Подтверждена тестами существующая restart-safe защита:
- `sending → delivery_uncertain` после прерывания;
- сохранение неопределённого состояния;
- сохранение резерва;
- восстановление до чтения новых FunPay-событий;
- состояние `sending` сохраняется до Steam POST;
- неоднозначный результат не запускает автоматическую повторную выдачу.

- проверка состояния перед критическим действием;
- идентификатор операции;
- идемпотентность;
- надёжное сохранение результата;
- неизвестное состояние → остановка → оператор.

### P0-04 — резервирование товара
**Статус: ЗАВЕРШЕНО — read-only аудит, production-дефект не подтверждён.**

Подтверждено фактическим кодом:
- резерв создаётся под `delivery_lock`;
- `pick_cards_for_sets()` исключает уже зарезервированные asset ID;
- точный reservation журналируется до изменения кэша;
- повторное событие оплаты не создаёт второй резерв;
- reservation сохраняется после перезапуска и исключает товар из доступного склада;
- безопасный возврат до начала выдачи восстанавливает товар;
- небезопасный возврат после начала/создания offer оставляет резерв и переводит заказ в `refund_review`;
- повреждённый reservation не восстанавливается автоматически.

Существующие тесты покрывают восстановление reservation, идемпотентность, фильтрацию активных резервов и cold-start защиту.

Отдельный тестовый пробел полного `reserve_funpay_order()` / `register_funpay_refund()` пути закрыт PR #93. Добавлен интеграционный happy-path тест; production-код не менялся.

`доступный товар → RESERVED → выдача → DELIVERED`

### P0-05 — внешняя сверка и восстановление
**Статус: ЗАВЕРШЕНО. PR #89 смёржен.**

Read-only аудит `send_trade_offer()` выявил конкретную классификационную проблему: успешный HTTP-ответ без `tradeofferid` ранее автоматически считался `failed`, даже без явной ошибки Steam.

Минимальное исправление:
- явный `strError` → `failed`;
- отсутствие `tradeofferid` без явной ошибки → `unknown`;
- `unknown` остаётся в безопасной ветке и не запускает автоматический повтор выдачи.

Добавлены регрессионные тесты для обоих вариантов ответа. Тесты изолируют только целевую функцию через AST и локальный fake requests object.

CI перед merge:
- run #443 — success;
- run #608 — success.

Merge-коммит:
`71263cb515933e9e11e1190d7d710e566c4451cc`.

Реальные Steam/FunPay операции не выполнялись. Playerok не затронут. Автовыдача остаётся выключенной.

Нельзя автоматически выдавать товар повторно только потому, что локально осталось состояние `PROCESSING`.

### P0-06 — журналирование
**Статус: ЗАВЕРШЕНО. PR #90 смёржен.**

Добавляет secret-free audit events для критических операций FunPay/Steam через существующий `bot_errors.log`.

Для критических операций хранить:
- идентификатор заказа;
- событие;
- состояние до;
- действие;
- результат;
- ошибку;
- время;
- источник.

Секреты в журнал не записывать.

### P0-07 — restart recovery regression coverage
**Статус: ЗАВЕРШЕНО. PR #91 смёржен.**

Подтверждает тестами `sending → delivery_uncertain`, сохранение reservation и отсутствие повторной выдачи после перезапуска.

### P0-08 — Steam API diagnostics
**Статус: ЗАВЕРШЕНО. PR #92 смёржен.**

HTTP 429 от Steam классифицируется как `unknown/uncertain`, потому что rate limit не доказывает, что POST был отклонён. Добавлен регрессионный тест.

### P0-09 — финальный read-only аудит
**Статус: ЗАВЕРШЕНО. PR #93 смёржен.**

Новый production-дефект в текущем `main` не подтверждён. Проверены:
- fail-closed FunPay ledger;
- restart-safe `sending → delivery_uncertain`;
- reservation/idempotency;
- `send_trade_offer()` и неоднозначные Steam ответы;
- read-only `/fp` команды;
- отсутствие автоматического повторения выдачи для неопределённых состояний.

Тестовый пробел закрыт PR #93: добавлен интеграционный happy-path `reserve_funpay_order()` / `register_funpay_refund()`.

### P0-10 — режимы безопасности

**Только чтение** — получение и отображение данных.

**Пробный запуск** — расчёт и показ предполагаемого действия без реального выполнения.

**Реальная работа** — фактическое выполнение; только после отдельного разрешения и проверки безопасности.

## 5. Этап P1 — торговое ядро и закупки

Статус: **СЛЕДУЮЩИЙ ЭТАП. P0-01…P0-09 завершены и проверены в `main`.**

### P1-01 — универсальные товары
Статус: **ЗАВЕРШЕНО в безопасном локальном объёме.** `product_catalog.py` атомарно сохраняет/загружает универсальные товары с fail-closed проверкой; `/catalog` показывает каталог, `/catalog_add` и `/catalog_remove` управляют только локальными метаданными. Удаление через `/catalog_remove` разрешено только при локальном количестве 0, чтобы не терять учёт доступного товара. Склад, лоты и цены не изменяются. Команда `/catalog_update` атомарно заменяет существующую запись каталога, не удаляя её и не меняя реальные лоты или склад.
Добавлена публичная read-only витрина `/shop` и кнопка «🛍 Каталог»: она показывает только название, цену, валюту, доступность и способ выдачи; оплаты, резерва и выдачи не выполняет.

Товар должен описываться независимо от конкретной категории:
- категория;
- товар;
- источник;
- идентификатор товара у источника;
- закупочная цена;
- цена продажи;
- валюта;
- остаток;
- способ выдачи;
- прибыль;
- уровень риска.

### P1-02 — склад
Статус: **ЗАВЕРШЕНО в безопасном read-only объёме.** `stock_thresholds.py` читает явные `minimum/target/maximum` из `stock_thresholds.json`, а `/stock_thresholds` и кнопка «📏 Пороги склада» показывают их без запуска пополнения. Команды `/stock_threshold_set` и `/stock_threshold_remove` позволяют администратору атомарно управлять явными порогами через Telegram; склад и закупки не изменяются.

- доступный остаток;
- зарезервированный остаток;
- проданный товар;
- минимальный остаток;
- целевой остаток;
- максимальный остаток.

Фактические `available / reserved / sold` уже подключены к `StockSnapshot`. Для `minimum / target / maximum` отдельный источник или бизнес-правило пока не найдено; значения не задаются произвольными константами.

**ProductIdentity: ЗАВЕРШЕНО. PR #101 смёржен.** В репозитории есть `ProductIdentity` и `product_identity_from_config()` для явного сопоставления идентичности продукта, но активные runtime-записи каталога в текущем окружении отсутствуют; Telegram-управление локальным каталогом реализовано.

Для текущего Steam Community Inventory flow подтверждённого стабильного `source_product_id` нет. `assetid`, `classid`, `instanceid`, `appid`, `market_hash_name` и `name` нельзя назначать `source_product_id` без подтверждённого контракта. Официальный Steamworks `itemdefid` идентифицирует тип предмета в другом Steamworks Inventory API; его наличие и связь с текущим Community Inventory flow не подтверждены. Отсутствие `source_product_id` не является дефектом текущего `inventory_cache`. Не создавать фиктивные product IDs, не менять runtime cache и production-код.

**Исторический маршрут P1:** P1-07 — универсальная система контроля рисков — завершён. Задачи, которым требуется сопоставление продукта с источником, по-прежнему выполнять только после подтверждения контракта `source_product_id`.

### P1-03 — сканер рынка
Статус: **ЗАВЕРШЕНО в read-only объёме.** Реальные сетевые сканеры и закупки не выполняются.

- цены конкурентов;
- количество предложений;
- история цен;
- доступность;
- изменения рынка;
- потенциальные возможности для закупки/продажи.

Реализовано в `market_model.py`: профиль рынка, доступное количество, средняя/минимальная цена, история снимков, направление и изменение цены, read-only проверка возможности закупки и позиция собственной цены.

### P1-04 — расчёт прибыли
Статус: **ЗАВЕРШЕНО в расчётном read-only объёме.** `profit_model.py` учитывает полную себестоимость, комиссию поставщика, конвертацию, дополнительные расходы, резерв риска, фиксированную и процентную комиссию продажи. Добавлены структурированный расчёт продажи и минимальная цена по целевой марже. Сетевые и финансовые операции не выполняются.
Команды `/pricing_preview` и `/pricing_scenario` и кнопки «💰 Предпросмотр цен» / «💹 Сценарий цены» показывают локальную прибыльность и безопасные сценарии через Telegram; второй использует общий builder с Web Dashboard и сохранённую рыночную сводку. Изменения цен и лотов не выполняются. PR #272 (`55b7a06`) объединён в integration squash-коммит `a5f2765`; PR и post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. `main` не менялась.

Учитывать:
- закупочную цену;
- комиссии;
- комиссию FunPay;
- конвертацию валют;
- дополнительные расходы;
- резерв на риски.

Система должна знать реальную минимальную рентабельную цену.

### P1-05 — Безопасный dry-run закупки на FunPay
Статус: **ЗАВЕРШЕНО в read-only/dry-run объёме.** `purchase_preview.py` фильтрует предложения по цене, количеству, продавцу, рейтингу, валюте, белому/чёрному списку, бюджету, дневному бюджету и минимальной прибыли. Функция не вызывает FunPay/Steam API и не выполняет покупку.
Команда `/purchase_preview` и кнопка «🛒 Предпросмотр закупки» показывают план только по явно сохранённому локальному `purchase_candidates.json`; повреждённые или неполные данные блокируют план.

Обобщённый механизм:

`категория → фильтр товара → целевое количество → допустимая цена → фильтр продавца → бюджет → проверка прибыли → действие`

Настройки:
- минимальная цена;
- максимальная цена;
- нужное количество;
- максимум у одного продавца;
- минимальный рейтинг;
- белый список;
- чёрный список;
- дневной бюджет;
- лимит одной покупки;
- защита минимальной прибыли.

Пример:
- категория: Steam Cards;
- товар: 1 набор;
- количество: 10;
- максимальная цена: 14 ₽.

Но код не должен быть привязан к Steam Cards — тот же механизм должен работать для любых категорий.

Сначала: **только чтение → пробный запуск → ручное подтверждение**.
Реальные покупки — только после отдельного разрешения.

### P1-06 — read-only интерфейс внешних поставщиков
Статус: **ЗАВЕРШЕНО в read-only объёме.** `supplier_model.py` определяет нормализованную запись каталога, контракт поставщика только для чтения, локальный каталог и безопасное объединение каталогов. Реальные API, получение товара, покупки и передача на склад не выполняются. Telegram-команда `/supplier_compare` и кнопка `📦 Сравнить поставщиков` показывают Pareto-сравнение только явно сохранённых кандидатов; выбор, закупка и импорт остаются ручными.

- подключение поставщика;
- получение каталога;
- получение цены;
- проверка наличия;
- сравнение поставщиков;
- расчёт полной себестоимости;
- выбор подходящего источника;
- получение товара;
- передача товара на склад.

Самый дешёвый поставщик не обязан быть лучшим: учитываются цена, наличие, скорость, успешность, стабильность, возвраты и риск.

### P1-07 — система контроля рисков
Статус: **ЗАВЕРШЕНО в детерминированном read-only объёме.** `risk_control.py` проверяет права, состояние, условия, предпросмотр и подтверждение, возвращает аудируемую цепочку проверок и fail-closed следующий шаг. Реальные операции этим модулем не разрешаются.

Перед критическим действием:
`команда → права → состояние → условия → предпросмотр → подтверждение → выполнение → фиксация → журнал → уведомление`

При провале проверки:
`STOP`

## 6. Этап P2 — автоматизация магазина

Статус: ПОСЛЕ P1.

### P2-01 — read-only предпросмотр автоматического ценообразования
Статус: **ЗАВЕРШЕНО в расчётном/dry-run объёме.** `pricing_model.py` поддерживает безопасный, конкурентный, прибыльный и агрессивный режимы, минимальную маржу, рентабельный floor, границы, ограничение резких изменений и аварийную остановку. Изменение цен на FunPay/Playerok не выполняется.

Режимы должны быть русскоязычными, например:
- Безопасный;
- Конкурентный;
- Прибыльный;
- Агрессивный.

Защиты:
- минимальная рентабельная цена;
- минимальная маржа;
- ограничение резкого изменения;
- верхняя/нижняя граница;
- аварийная остановка.

### P2-02 — read-only расчёт пополнения склада
Статус: **ЗАВЕРШЕНО в расчётном/dry-run объёме.** `replenishment_model.py` рассчитывает количество до целевого остатка, учитывает настроенные minimum/target, стоимость единицы и бюджет, но не создаёт заказ и не меняет склад. Telegram-команда `/replenishment_preview` и кнопка `🔁 Предпросмотр пополнения` показывают этот расчёт только по локальному каталогу и явным порогам.

- минимальный остаток;
- целевой остаток;
- период проверки;
- источник закупки;
- ограничение бюджета;
- защита от лишних закупок.

### P2-03 — read-only анализ спроса
Статус: **ЗАВЕРШЕНО в расчётном объёме.** `demand_model.py` считает подтверждённые продажи за период, скорость, изменение относительно предыдущего периода и осторожный прогноз. Неподтверждённые или повреждённые записи не учитываются. Адаптер `demand_preview.py` использует только завершённые FunPay-заказы с явным временем завершения; Telegram-команда `/demand_preview` и кнопка `📈 Анализ спроса` доступны в панели. Фактическая read-only проверка текущего журнала показала 1 подтверждённый заказ и прогноз 1 набор на 7 дней.

- продажи за период;
- скорость продаж;
- сезонность;
- частота покупок;
- изменение спроса;
- прогноз потребности.

### P2-04 — read-only финансовая аналитика
Статус: **ЗАВЕРШЕНО в read-only расчётном объёме.** `financial_analytics.py` считает выручку, себестоимость, комиссии, прибыль, маржу, средний чек и агрегаты по поставщикам, товарам и площадкам только по явно сохранённым подтверждённым полям. Неполные записи дают fail-closed результат без выдумывания сумм. Telegram-команда `/financial_preview` и кнопка `💼 Финансы` читают только явный `financial_records.json`; при отсутствии полей отчёт fail-closed, значения не подставляются. Preview показывает до трёх групп каждого типа, экранирует пользовательские подписи и ограничивает размер Telegram-сообщения. Реальные цены и записи не меняются.

- выручка;
- себестоимость;
- комиссии;
- прибыль;
- маржа;
- количество заказов;
- средний чек;
- остатки;
- ошибки;
- эффективность поставщиков.

### P2-05 — локальная история рынка
Статус: **ЗАВЕРШЕНО в безопасном локальном объёме.** `market_history.py` атомарно сохраняет и загружает нормализованные снимки рынка, ограничивает размер истории и останавливается на повреждённых данных. Реальные сетевые сканеры не добавляются автоматически. Telegram-команда `/market_preview` и кнопка `📊 Рынок` показывают только сохранённую локальную историю; сетевые сканеры и закупки не запускаются.

### P2-06 — fail-closed предохранитель автоматизации
Статус: **ЗАВЕРШЕНО в расчётном объёме.** `automation_pause.py` возвращает `пауза` при неизвестном/нулевом остатке, неизвестном/нулевом бюджете, невыгодной себестоимости, ошибке поставщика, критической ошибке или аномальном изменении рынка. Реальные операции этим модулем не выполняются. Telegram-команда `/automation_status` и кнопка `🛑 Автоматизация` показывают это решение только для чтения; при неизвестном остатке, бюджете или выгодности остаётся `пауза`.

Останавливать автоматизацию при:
- отсутствии товара;
- недостаточном балансе;
- невыгодной себестоимости;
- ошибке поставщика;
- критической ошибке;
- аномальном изменении рынка.

## 7. Этап P3 — расширение магазина

Статус: ПОСЛЕ P2.

### P3-01 — система подключаемых модулей
Статус: **ЗАВЕРШЕНО в безопасном локальном объёме; запуск кода не реализован.** `plugin_registry.py` проверяет манифесты, SHA-256 файлов, зависимости, уровень доверия и опасные права. `plugin_manager.py` хранит пакеты как непрозрачные BLOB, не распаковывает и не исполняет их; `/plugins` и Web Dashboard показывают только read-only сводку. Offline backup/verify/restore runtime-каталога теперь покрыт round-trip регрессией для SQLite менеджера: версия, пакет и аудит сохранены после восстановления в новый каталог. Онлайн-backup менеджера, sandbox исполнения и криптографическое подтверждение издателя не реализованы.

Подключаемые модули должны иметь:
- название;
- версию;
- автора/источник;
- контрольную сумму;
- права;
- зависимости;
- уровень риска;
- совместимую версию проекта;
- журнал изменений.

Уровни доверия:
- Доверенный;
- Проверенный;
- Требует проверки;
- Заблокирован.

Права модулей разделяются. Нельзя выдавать доступ к секретам или финансовым операциям только ради удобства.

### P3-02 — новые поставщики
Статус: **ЧАСТИЧНО: read-only каталог, DRY RUN модель, durable журнал и изолированный HTTP-клиент LittleFox.** Контракт `supplier_model.py` возвращает нормализованный результат каталога с явным состоянием ошибки; ошибки поставщика не превращаются в пустой склад и не запускают повторные закупки. `supplier_purchase.py` проверяет документированные лимиты, ключ идемпотентности, статусы и восстановление; `supplier_purchase_journal.py` фиксирует план и статус до/после внешней операции в явно переданном отдельном SQLite-файле.
`supplier_http.py` добавляет GET-only адаптер каталога. `supplier_littlefox_http.py` выполняет ровно один документированный POST/GET за явный вызов, требует сохранённый план, имеет SQLite lease/fencing, минимальный интервал опроса и оставляет неопределённый результат в `recovering`. POST закупки выключен по умолчанию и флаг не включается в runtime; HTTP-клиент не подключён к Telegram/runtime. Тесты запускают только fake HTTP. Настройки каталога передаются через `SUPPLIER_NAME`, `SUPPLIER_CATALOG_URL`, `SUPPLIER_TOKEN` и `SUPPLIER_TIMEOUT`; значения не записываются в репозиторий. Администратор может проверить имя, домен и наличие токена командой `/suppliers`; сам токен и query-параметры не выводятся.
Команда `/supplier_catalog` выполняет только явный GET настроенного поставщика и показывает нормализованный каталог без импорта или закупки.
Endpoint принимается только по HTTPS; HTTP и URL без hostname отклоняются до запроса.

Нормализованный товар и DRY RUN кандидат поставщика сохраняют оптовые ступени LittleFox (`min_quantity`, цена в валюте ответа и точные копейки). Сравнение по явно заданному количеству выбирает применимый порог, использует его в прибыли/себестоимости и показывает его в read-only отчёте. Telegram-каталог также отображает ступени. Каталог и файл кандидатов остаются раздельными, автоматической синхронизации нет; закупка/выбор к исполнению не выполняются. G-Engine OpenAPI найден, но помечен как proprietary и разрешает использование только по согласованным условиям; адаптер не создаётся до подтверждения доступа.

Базовый read-only контракт расширен через `SupplierCatalogAdapter` в `supplier_http.py`: отдельные адаптеры могут определить auth headers, извлечение строк из API payload и нормализацию полей, используя общий защищённый HTTP transport. LittleFox operation journal покрыт временной SQLite: exact replay, конфликт ключа, конкурентная регистрация, восстановление плана/POST/GET после reopen и fail-closed переходы. `tests/fakes/supplier.py` моделирует синтетический каталог и заказы, точную идемпотентность, отказ API до принятия, потерянный ответ после принятия и атомарный отказ конкурирующей заявки на последнюю единицу. Локальный тестовый поток регистрирует операцию до обращения к fake, фиксирует processing/recovering/terminal states и восстанавливает её только по journal-инструкции — повторный POST с исходным ключом и телом либо GET по сохранённому ID; сценарий processing→delivered также сверяется GET без повтора заказа. Fake и поток доступны только тестам, не поставляются updater, не подключены к Telegram или runtime и не выполняют HTTP. Следующие задачи ограничены неразрешёнными контрактами поставщика и безопасным эксплуатационным подключением; G-Engine API не подключать до подтверждения условий доступа. Реальные закупки запрещены.

Контракт `SupplierCatalogAdapter` задаёт подтверждённое отображение JSON-каталогов. LittleFox journal и изолированный HTTP-клиент проверяются временной SQLite и fake transport: exact replay, fencing/lease, пятиисекундный durable rate limit, потерянный ответ, безопасный POST replay, GET по закреплённому ID, ошибки и fail-closed статусы. Реальные API не вызываются; для ручной реальной закупки требуется отдельное решение владельца. Атомарный импорт подтверждённой поставки проверяется на fake данных. В актуальной SQLite schema v11 `services/supplier_delivery_vault.py` шифрует материал через AES-GCM, связывает импорт идемпотентно, поддерживает ротацию и авторизованное одноразовое чтение при активной выдаче; составные резервы сверяются по физическому `unit_count`. Восстановление на тестовых копиях и preflight наличия версий ключей покрыты. `services/supplier_vault_runtime.py` содержит строгую opt-in фабрику для Windows keyring, но бот и импорт поставок пока её не вызывают. Официальный LittleFox decoder поддерживает только подтверждённую одноединичную строку; multi-unit fake схема не переносится на реальный API. Эксплуатационные и форматные блокеры отслеживаются в [Issue #300](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/300). G-Engine API не подключать до подтверждения согласованных условий использования, внутренней авторизации и IP allowlist; ограничения зафиксированы в Issue #153.

### P3-03 — новые торговые площадки
Статус: **ЗАВЕРШЕНО в безопасном read-only объёме.** `marketplace_model.py` задаёт общий нормализованный контракт объявлений и fail-closed объединение snapshots. Публикация, оплата и выдача не выполняются; FunPay и Playerok не переписаны.

Архитектура должна позволять добавлять новые площадки без переписывания ядра.

### P3-04 — работа 24/7
Статус: **ЗАВЕРШЕНО для Windows-окружения.** `watchdog_model.py` принимает fail-closed решение по heartbeat и ограничивает повторные перезапуски. `watchdog_runner.py` выполняет одноразовую проверку и запускает существующий `run_bot.ps1` только при устаревшем heartbeat, наличии файла запуска и ненарушенном лимите перезапусков. История сохраняется атомарно. `install_autostart.ps1` регистрирует `CardBot - AutoStart` и отдельную задачу `CardBot - Watchdog` с проверкой раз в минуту. Фактический запуск watchdog проверен: свежий heartbeat не вызвал перезапуск. VPS/supervisor остаётся отдельным этапом.

- VPS/Azure;
- автоматический перезапуск;
- наблюдение за процессом;
- проверка работоспособности;
- централизованные журналы;
- восстановление состояния.

Локальный запуск сохраняется.

### P3-05 — панель состояния
Статус: **ЗАВЕРШЕНО в read-only модельном объёме.** `system_status.py` нормализует состояние FunPay, Playerok, Steam, Telegram, склада, заказов и внешних API, включая очередь и задержки. Локальный источник статуса показывает маркер восстановления обновления и время последнего `.scbkp` в явно настроенном `CARDBOT_BACKUP_DIR`; архив не читается и помечается непроверенным, актуальность версии релиза не запрашивается. Playerok берётся только из текущего состояния локального monitor; сетевые проверки не выполняются, текст ошибки SDK не раскрывается. Снимок подключён к Telegram и Web Dashboard; реальные операции не выполняются.

Показывать:
- FunPay;
- Steam;
- Telegram;
- базу данных;
- склад;
- заказы;
- ошибки;
- очередь;
- задержки;
- состояние внешних API.

## 8. Этап P4 — ИИ

Статус: ПОСЛЕ стабильной автоматизации.

### Уведомления
Статус: **ЗАВЕРШЕНО в Telegram read-only объёме.** `notifications.py` отправляет одноразовые уведомления без хранения токена; `/notify_test` проверяет доставку в личный чат администратора. Для другого аккаунта Telegram требуется предварительный `/start`.

### ИИ-консультант
Статус: **ЗАВЕРШЕНО только в текущем детерминированном read-only объёме.** `ai_consultant.py` формирует рекомендации по снимку состояния, сравнивает переданные подтверждённые рыночные данные и явно сообщает о недостатке данных. Telegram-команда `/ai` показывает локальный статус и не проверяет сессию Steam сетевым запросом.

Добавлен админский `/faq_preview product_id вопрос`: черновик строится только из локальных полей товара (название/категория, локальная цена/валюта, способ выдачи), неизвестный или составной вопрос и вопросы об остатке требуют ручной проверки. Команда ничего не отправляет покупателю. Эти поля — локальная запись оператора, а не отдельная проверенная FAQ-база; наличие на площадке по локальному количеству не утверждается.

Планируемые возможности, ещё не реализованные: проверенная база знаний/FAQ, ответы покупателям по этой базе и AI-маршрутизация сложных вопросов оператору. Источник проверенных FAQ-фактов пока отсутствует; характеристики и цены нельзя дополнять предположениями. Существующий обычный handoff в Telegram остаётся отдельным от AI-консультанта.

Текущая реализация может объяснять состояние, сравнивать явно переданные рыночные данные и давать только рекомендации; она не меняет цены, склад, заказы, авторизацию и не выполняет финансовые операции.

ИИ не должен самостоятельно:
- менять цену;
- покупать товар;
- выдавать товар;
- выполнять финансовые операции;
- придумывать характеристики.

Если данных недостаточно — оператор.

## 9. Что не делаем без отдельного разрешения

- реальные закупки;
- реальные продажи;
- автоматическую выдачу;
- Steam Trade Offers;
- массовое изменение цен;
- массовое изменение лотов;
- автоматический вывод денег;
- изменение секретов;
- изменение авторизации;
- обход CAPTCHA/anti-bot и ограничений площадок;
- сомнительные способы накрутки или злоупотребления.

## 10. Правило разработки

Один этап → одна задача → один небольшой результат → релевантная проверка.

Не возвращаться к уже утверждённому решению без конкретной технической причины.

Новые идеи не меняют текущую работу — они попадают в список будущих задач.

Повторные проверки не выполнять, если код и окружение не изменились.

## 11. Текущий маршрут

**Срез на 2026-12-01.** P0 safeguards и локальные механизмы каталога/склада, финансовой аналитики, ценообразования, мониторинга и очередей реализованы в read-only, dry-run или изолированном тестовом объёме. SQLite торговое ядро и Playerok snapshot consumer не подключены к production ledger/runtime. P3-02 частичен: каталог LittleFox read-only, есть журнал и изолированный HTTP-клиент с POST по умолчанию выключенным; он не подключён к runtime и не вызывался. Реальные закупки запрещены без отдельного разрешения; G-Engine и соединение HTTP-выдачи с ядром остаются незавершёнными. Это не означает готовность к live-приёмке.

GitHub Security: Secret Scanning, push protection и Dependabot security updates включены в настройках публичного репозитория. PR #161 с CodeQL/Dependency Review workflows и Dependabot version-update расписанием объединён в интеграционную ветку коммитом `1764fa5`; post-merge runs прошли. Для `main` требуется PR, актуальная ветка и шесть успешных CI checks; force push и удаление запрещены, правила действуют и для администратора. Обязательное число одобрений равно нулю. Расписания Dependabot и еженедельный CodeQL schedule активируются только после попадания конфигурации в default branch. PR #132 остаётся Draft; `main` не менялась.

Текущий readiness — **NO-GO** по незакрытым доказательным и операционным gate:

- FunPay order-to-lot identity не подтверждён: открытый issue [#133](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/133) фиксирует, что поддерживаемое событие содержит `OrderShortcut`, а кандидат lot ID выводится upstream из описания. Отдельно прочитанная модель полного заказа тоже не предоставляет подтверждённого lot ID; сырой payload и официальная схема endpoint не доступны для проверки. Нельзя связывать оплаченный заказ с товаром по тексту, подкатегории или Trade URL.
- Известный Steam recipient mismatch остаётся на ручной проверке. Текущие safeguards блокируют выдачу при отсутствующем/несовпадающем recipient, но исторический исход нельзя установить по более позднему heartbeat.
- Production migration/cutover не готов: preflight читает только явно заданные копии, SQLite core изолировано, а production backup/restore и источник истины для incident ledger не подтверждены.

Следующий безопасный маршрут: завершать проверяемую интеграцию торгового ядра и независимые тестовые сценарии, сохраняя блокеры без предположений. Для LittleFox подтверждён только decoder quantity=1; фабрика внешнего keyring работает только через явный opt-in и пока не вызвана runtime, а multi-unit формат и серверный keyring остаются открытыми в [#300](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/300). FunPay identity (#133) и Steam recipient mismatch остаются fail-closed. Не вызывать закупочный HTTP-клиент, менять production, выдавать товар или мигрировать legacy данные без требуемых доказательств готовности; локальный fake не считается live интеграцией.

Steam Cards остаются первым практическим направлением, но новые контракты проектируются универсально.

## 12. Главный принцип

Сначала надёжность и безопасность.
Потом закупка и торговля.
Потом автоматизация.
Потом масштабирование.
Потом ИИ.

Не наоборот.

- Telegram-команда /help и кнопка «❓ Помощь» показывают администратору безопасную справку по панели; реальные операции явно отмечены как требующие отдельного разрешения.
- Telegram-команда `/status` и кнопка «🔄 Проверить состояние бота» показывают сводный read-only статус основных компонентов; секретные значения не выводятся.
- В общий снимок `/status`, кнопки Telegram и Web Dashboard добавлено состояние слушателя Playerok (`запущен`, `подключается`, `остановлен`, `ошибка` или `не подтверждено`) из уже работающего monitor без сетевого запроса.
- Telegram-команда `/stock_status` и кнопка «📊 Остатки в кэше» показывают доступные полные сеты и свободные коды из локальных данных; обновление Steam-кэша остаётся отдельным действием.
- `scripts/verify_telegram_handlers.py` выполняет локальный smoke-check read-only обработчиков `/help`, `/catalog`, `/automation_status`, `/watchdog_status` и `/purchase_preview` без polling и без сетевых торговых операций.

## Завершение read-only панели состояния — 2026-12-01

- PR #146 обновляет локальную русскую панель; она использует общий read-only status snapshot и не содержит изменяющих маршрутов.
- Локальная регрессия после объединения поставщиков зелёная (2 005 passed, 2 skipped); интеграционное объединение ожидает отдельной проверки CI.
# Дорожная карта

## Ближайшая инфраструктурная работа — 2026-12-02

- [x] Закрепить runtime-зависимости Windows отдельно от тестового окружения и включить аудит уязвимостей в CI (Draft PR #178; Actions, CodeQL и Dependency Review прошли).
- [x] Сделать read-only DRY RUN-рекомендацию поставщиков по себестоимости и надёжности с fail-closed проверкой остатка; Draft PR #206, полный локальный regression и GitHub Actions прошли. Реальная закупка и автоматический выбор остаются выключены.
- [ ] Проверить и согласовать открытые Draft PR интеграционной ветки перед выпуском.
- [ ] Продолжить поэтапное подключение FunPay и Playerok к общему ядру только после проверки безопасных сценариев.

## Обновление 2026-12-03 — покрыть полную потерю callback Playerok

Сквозной fake-сценарий подтверждает, что сделка `PAID`, callback которой не был доставлен, находится через read-only многостраничную сверку, записывается в legacy ledger и durable inbox, затем отражается в core snapshot без резерва или выдачи. Повторный обход идемпотентен. Профиль — **206 passed**, полный Python 3.12 набор — **2236 passed, 2 skipped**. GitHub Actions на commit `cf35db7` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Внешняя стабильность API snapshot между страницами остаётся неподтверждённой.
## FunPay cold start — согласовать закрытые статусы

- [x] Считать `delivered` и `refunded_cancelled` терминальными только при отсутствии резерва; сохранённый резерв блокирует запуск. Некорректное, но ненулевое поле резерва тоже блокирует очистку; только отсутствующее поле или явный `null` означают отсутствие резерва.
# Обновление Plugin SDK — 2026-12-03

Добавлен отдельный SQLite lifecycle manager с транзакционными установкой, обновлением, включением/отключением, откатом, безопасным удалением, проверками прав/источника/hash/зависимостей и минимальным аудитом. Пакеты хранятся непрозрачными BLOB и никогда не запускаются. UI может показывать состояние только для чтения; изменяющее управление, sandbox исполнения и runtime подключение остаются следующими задачами.

## 2026-12-04 — ограничить рост журнала Plugin SDK

Аудит lifecycle manager теперь хранит не более 1000 последних действий. Удаление старейших строк входит в ту же SQLite-транзакцию, что и новая запись, поэтому сбой не оставляет частично обновлённый журнал. Профиль `tests/test_plugin_manager.py`: **14 passed**; тест с 1001 переходом воспроизводил отсутствие ограничения (**1002 строки**) до исправления. Полный `py -3.12 -m pytest -q` — **2681 passed, 3 skipped**; compileall, целевой pyflakes и `git diff --check` прошли. GitHub CI для PR запускается после push. История старше лимита больше недоступна из SQLite; это ограничение явно описано в `docs/PLUGIN_SDK.md`.

## Read-only список установленных плагинов — 2026-12-03

Telegram `/plugins` и Web Dashboard показывают только название, версию, включённое состояние и результат проверки целостности установленного пакета. Источник состояния открывает SQLite строго `mode=ro`, не создаёт отсутствующую базу и не включает изменяющих UI-маршрутов. Это не реализация sandbox или исполнения кода.

## Обновление 2026-12-03 — fake-сценарий маршрутизации Steam-комплекта

- [x] Проверить в изолированном fake-магазине выбор Steam-аккаунта по полноте свежего снимка, атомарное резервирование пяти карточек одного профиля и идемпотентность повторного события после перезапуска (PR #248, integration commit `18f3bf7`).
- [ ] Не считать fake-карту товара подтверждением реальной Steam-инвентаризации; реальные сделки, отправка предложений и автовыдача не выполнялись.
- [x] Post-merge Python checks, CodeQL и Dependency Review прошли на SHA `18f3bf7e2bd854ce7ce3f6e9531b1068287028ce`.

## Обновление 2026-12-03 — пакетная ротация ключей Supplier Vault

- [x] Добавить fake-only возобновляемую ротацию всех защищённых партий с полной read-only проверкой целостности до первой записи.
- [ ] Не подключать ротацию к runtime; production key delivery, защищённое хранение runtime keyring и проверка его независимого восстановления остаются незавершёнными.

## Обновление 2026-12-03 — подготовительный Windows источник ключей Supplier Vault

- [x] Добавить явно вызываемый Windows Credential Manager backend, строгую загрузку списка версий и безопасный provisioning уже существующего ключа через скрытый ввод; ключи не создаются и не подключаются к runtime.
- [ ] Проверить отдельную резервную копию ключей и реальное восстановление из неё; не считать Credential Manager backup.
- [ ] Подготовить согласованный Windows deployment runbook и безопасно подключить loader к vault только после восстановления/миграции проверки.
- [ ] Реализовать и проверить отдельный источник секретов для VPS/Azure; получить подтверждённый LittleFox multi-unit контракт.
## Web Dashboard — read-only каталог

- [x] Добавить авторизованный ограниченный `GET /api/catalog` и русскую таблицу каталога на существующем read-only источнике.
- [x] Не раскрывать закупочную цену, поставщика и привязки площадок; отдельно обозначить, что локальное количество каталога не является остатком склада ядра.
- [x] Зафиксировать результаты полного прогона и успешного CI PR #267.
## P6 — read-only финансы в Web Dashboard — 2026-12-03

- [x] Подключить Web Dashboard к общей финансовой аналитике и локальным подтверждённым записям без дублирования расчётов.
- [x] Показывать суммы только при полных полях и одном явном трёхбуквенном коде валюты; отсутствующая валюта и смешение кодов закрывают отчёт.
- [x] Ограничить группы 10 строками и не выдавать сырые финансовые записи/ID.
- [x] Зафиксировать результаты полного прогона и успешного CI PR #268.
- [ ] Подключить агрегаты к фактическому подтверждённому потоку продаж только после безопасной интеграции ядра; действующие записи не синтезировать.
## 2026-12-04 — восстановить Steam-профиль зарезервированных карточек

- [x] Добавить fail-closed восстановление SteamID64 и точных asset ID из durable резерва при активной подтверждённой сессии того же профиля.
- [x] Проверить восстановление повторно прочитанного из SQLite резерва, legacy ID, смешанные профили и отсутствие сессии: адаптер **15 passed**; вместе с маршрутизацией и локальным магазином **64 passed**; `git diff --check` прошёл.
- [x] В fake-магазине проверить повторное открытие SQLite после результата выдачи `unknown`, восстановление тех же пяти asset ID/профиля и отсутствие второго POST до сверки: профиль **80 passed**, полная Python 3.12 регрессия **2541 passed, 2 skipped**.
- [ ] Не подключать helper к реальной выдаче до отдельной проверки всего runtime-пути, подтверждения получателя и восстановления неизвестного результата Trade Offer.

## 2026-12-04 — безопасно журналировать сбои Playerok inbox

- [x] Добавить русское предупреждение о per-event ошибке consumer без текста исключения и ID заказа.
- [x] Тестом подтвердить отложенную повторную обработку: Playerok профиль — **152 passed**, полная Python 3.12 регрессия — **2578 passed, 2 skipped**; `git diff --check` пройден.
- [x] PR #296 по безопасному логированию Playerok inbox squash-слит в integration (b469fb7); Python checks 47245192471 (Python 3.11/3.12), CodeQL 47245192428 и Dependency Review 47245199701 прошли. Live Playerok не проверялся; main не менялась.
## 2026-12-04 — связать токен Steam формы с Referer

- [x] Блокировать POST, если JSON токен формы отсутствует, повреждён или не совпадает с единственным токеном Referer.
- [x] Фокусный профиль: **64 passed**; полный Python 3.12 набор: **2692 passed, 3 skipped**.
- [x] Тест отсутствующей Steam-сессии теперь использует корректную форму и проверяет нужный отказ.
- [ ] Проверка этих внутренних полей не заменяет авторизацию покупателя и не разрешает включать runtime/live POST.
## 2026-12-04 — запретить перенаправления Steam POST

- [x] Отключить redirects в профильном и фактически используемом runtime `SteamTradeTransport`; повтор запроса не добавлен.
- [x] Классифицировать все стандартные 3xx ответы как `unknown`, даже если тело содержит `tradeofferid`.
- [x] Fake-регрессия: связанный профиль **41 passed**, полный набор **2697 passed, 3 skipped**; compileall, pyflakes и `git diff --check` прошли.
- [ ] Проверка остаётся fake-only; runtime/Steam POST не запускались, а исторический recipient mismatch остаётся в ручной проверке.

## 2026-12-05 — актуализация статуса Supplier Vault

- [x] Сквозной fake-сценарий подтвердил архивирование и восстановление исторической и текущей версий keyring, загрузку восстановленных ключей штатным loader и проверку изолированного SQLite snapshot через AEAD/HMAC и `integrity_check` (PR #316; профиль — **69 passed**).
- [x] Фабрика Windows keyring требует точный opt-in и остаётся не подключённой к боту и импорту (PR #301); выключенный путь не загружает ключи.
- [ ] Не считать fake-проверку подтверждением восстановления реальных deployment credentials. VPS/Azure backend и операционная проверка целевой среды остаются открытыми.
- [ ] Не включать импорт LittleFox `quantity > 1`: официальная документация не задаёт однозначное соответствие `delivery_data` отдельным единицам; дождаться подтверждённой per-unit схемы или обезличенной fixture (Issue #300).
## Recovery Manager торгового ядра (2026-12-06)

- [x] Добавлен общий явный порядок SQLite recovery с подтверждением остановки старого процесса; delivery `sending` сначала переводится в `unknown`, затем освобождаются истёкшие leases заданных очередей.
- [x] Fake-интеграция проверяет порядок, отсутствие мутаций без подтверждения, повторный запуск и отсутствие второй выдачи; профиль — **51 passed**, полный набор — **2796 passed, 3 skipped**.
- [x] `bot.py` запускает восстановление после telegram singleton и deployment guards, до фоновых workers; существующая БД проверяется без создания новой, runtime namespace ограничен `Playerok`, ошибка блокирует запуск. `update_bot.ps1` включает модуль в deployment manifest. Профиль — **108 passed**, полный набор — **2800 passed, 3 skipped**.
