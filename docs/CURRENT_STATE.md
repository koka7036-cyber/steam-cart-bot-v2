## 2026-12-07 — сводка страницы FunPay Dashboard

Статус FunPay и количество записей журнала заказов теперь отображаются отдельными подписанными показателями. Сохранились подробности компонента и предупреждение, что данные взяты из последнего локального снимка; внешние проверки не выполняются. Значения вставляются как текст, API и интеграция не изменены.

Acceptance test подтвердил разметку и поведение в двух колонках на широком экране и одной на 390 px (**1 passed**). Профиль Chromium — **37 passed за 44.84 с**, полный набор — **2934 passed, 12 skipped за 223.02 с**. Скриншот — `artifacts/dashboard-preview/dashboard-funpay-status-mobile.png`. Windows-сборка установлена, build/installed SHA-256 совпадает (`5087AA1371F0B06A9F5081EB73CDD826523E0BE6F8BC85123E3A0C0B4CCFD4F3`), smoke-check — код 0; GUI закрыт. Предыдущая установка — `var/desktop-app-backups/SteamCartManager.backup-20261207-201636-fa8e4065`; ярлыки хранятся в `var/desktop-shortcuts`. Откат — вернуть FunPay-разметку/CSS/передаваемое значение в `web_dashboard.py` и тест `test_funpay_status_summary_is_clear_on_desktop_and_mobile`; внешние сервисы, ключи, лоты, цены, сообщения, резервы и заказы не затрагивались.

## 2026-12-07 — адаптивная страница склада Dashboard

Таблицы агрегированных остатков и истории имеют доступные русские имена и подписи столбцов. На ширине телефона строки показываются карточками с названиями показателей; на широком экране остаются таблицами. Содержимое по-прежнему формируется через `textContent`, источники данных и read-only API не менялись.

Новый Chromium тест сначала подтвердил отсутствие `aria-label` у исходной таблицы, затем прошёл после правки (**1 passed**); полный профиль — **36 passed за 42.28 с**, полный набор — **2933 passed, 12 skipped за 210.42 с**. `git diff --check` прошёл. Скриншот синтетического мобильного интерфейса — `artifacts/dashboard-preview/dashboard-warehouse-mobile.png`. Windows-сборка установлена, build/installed SHA-256 совпадает (`9DE68AE694747A067AB8BEB53AC8FA4A5F31E06732AC361275C61CADE35E4EF2`), installed smoke-check — код 0; GUI закрыт. Предыдущая установка — `var/desktop-app-backups/SteamCartManager.backup-20261207-195057-d7608806`; ярлыки — `var/desktop-shortcuts`, Desktop не изменён. Откат — отменить CSS/HTML/рендер меток в `web_dashboard.py` и тест `test_warehouse_tables_become_labeled_cards_on_mobile`; API, склад, торговые операции, ASF и постоянные данные не затронуты.

## 2026-12-07 — список заказов Dashboard

Таблица заказов показывает четыре группы: заказ, товар, состояние и проверка. В них сохранены площадка и ID, товар и количество, статусы площадки и выдачи, причина и раскрытие истории. Ширина 1920 px помещает таблицу без боковой прокрутки; при ширине 390 px строки становятся карточками с подписями, страница не переполняет viewport. API и бизнес-логика не менялись; демо остаётся синтетическим, локальный режим — read-only.

Проверки: новый browser test зафиксирован в состоянии RED на исходных восьми заголовках; после реализации профиль `tests/test_dashboard_browser.py` — **35 passed**, HTML контракт и браузерный профиль вместе — **36 passed**; полный `py -3.12 -m pytest -q` — **2932 passed, 12 skipped за 216.66 с**. `git diff --check` прошёл. Снимки сохранены в `artifacts/dashboard-preview/dashboard-orders-summary-{dark,light,mobile}.png`. Windows-приложение собрано и прошло build smoke-check; установлено, installed smoke-check — код 0, SHA-256 сборки и установленного EXE совпадает (`7FC1F324A026503FD98E43471E853EFB4D7C050773789245328C8D949A6EC485`). Запуск демо: `& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe"`. Предыдущая копия — `var/desktop-app-backups/SteamCartManager.backup-20261207-192916-dd28b0c1`; ярлыки — `var/desktop-shortcuts`. Приложение закрыто, Desktop чист от его файлов. Откат — восстановить копию средствами `scripts/install_windows_app.ps1` и revert UI-коммита; хранилища и внешние службы не затронуты. Риск: остальные страницы Dashboard требуют дальнейшей визуальной полировки.

## 2026-12-07 — страница «Система»

Показатели страницы собраны в карточки: общий статус, очередь, ошибки, Steam-сеты, FunPay, очередь/склад, резервная копия и маркер восстановления. Службы отображаются адаптивными плитками с цветовыми состояниями. Все существующие API и ID сохранены; локальные данные остаются read-only, а демо явно синтетической. Проверены тёмная и светлая темы, desktop и мобильная ширина 390 px. Снимки: `artifacts/dashboard-preview/dashboard-system-status-tiles.png`, `dashboard-system-status-tiles-light.png`, `dashboard-system-status-tiles-mobile.png`.

Проверки: профиль Chromium — **34 passed**; `py -3.12 -m pytest -q` — **2931 passed, 12 skipped за 206.74 с**; новый изолированный тест PowerShell установщика и существующий тест ярлыков прошли; `git diff --check` прошёл. Визуальный diff не меняет источники данных, торговые операции, ASF или Telegram-бота. Windows-приложение собрано и установлено; build/installed SHA-256 совпадает: `0D6D58407B749E1605B1F6A29E5E3CF71ACBEDB42CE416090F00C4CB964C5A11`; установленный `--smoke-check` завершился с кодом 0. Предыдущая установка сохранена внутри checkout: `var/desktop-app-backups/SteamCartManager.backup-20261207-185254-b23ff797`; ярлыки — `var/desktop-shortcuts`. Рабочий стол не содержит ярлыков или backup-файлов Steam Cart Manager. После проверки приложение закрыто; бот и ASF не запускались.

Ограничение: статусы служб отражают локальный снимок и не подтверждают live-доступность. Референсные изображения BotForge в доступных вложениях не найдены. Откат — revert коммита экрана; установочный backup остаётся в проектной папке, ярлыки — в `var/desktop-shortcuts`. Следующий шаг — полировать следующие самостоятельные страницы Dashboard.

## 2026-12-07 — экран сравнения поставщиков

Страница «Поставщики» показывает ответ существующего `/api/suppliers/compare` как заголовок, параметры, отдельные карточки-кандидаты и заметку о пробном режиме. Однострочное демо-сообщение отображается как сводка без ложного пустого состояния; продолжение перенесённого имени и цена остаются внутри карточки своего кандидата. Контракт `{"текст": ...}`, авторизация, Supplier Preview и цены не изменялись. JavaScript не пересчитывает результат и не выбирает поставщика; все данные выводятся через `textContent`. HTML-подобное имя остаётся обычным текстом. Пустое сообщение также сохраняет заметку о запрете закупки/импорта. Проверены desktop и 390 px, горизонтального переполнения нет.

Проверки: Chromium — **33 passed**; `py -3.12 -m pytest -q` — **2930 passed, 12 skipped за 218.73 с**; `git diff --check` прошёл. Снимки: `artifacts/dashboard-preview/dashboard-local-suppliers.png` и `dashboard-local-suppliers-mobile.png`. Windows demo установлена в `%LOCALAPPDATA%\Programs\SteamCartManager`; SHA-256 совпадает со сборкой: `8E04E7FB6639A3F43D46FCD542EECB86935ABED51E41FFD305A246F642B724B9`; установленный `--smoke-check` — код 0. Предыдущая установка для отката: `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-180255-0395b5ed`. Окно после проверки закрыто; Steam Cart Manager ярлыков на Desktop нет, два ярлыка находятся в `var/desktop-shortcuts`. Использованы только синтетические данные; бот, ASF, внешние поставщики и торговые действия не запускались.

Ограничение: renderer распознаёт существующие маркеры строк заголовка, `•` и `ℹ️`; при изменении формата Supplier Preview нужно обновить отображение и его browser-тест. Откат приложения — восстановить указанную резервную установку; откат кода — revert коммита, содержащего UI и тесты.

## 2026-12-07 — компактная панель фильтров заказов

Фильтры площадки, состояния и поиска сгруппированы в адаптивную сетку: три колонки на широком окне, две на промежуточной ширине и одна на мобильном экране. Подписи связаны с полями; существующие ID, запросы API, read-only поведение и таблица не изменялись. Chromium проверил 1440, 1024 и 390 px, в том числе отсутствие горизонтального переполнения; снимок синтетического демо — `artifacts/dashboard-preview/dashboard-orders.png`.

Новый acceptance test сначала ожидаемо упал на отсутствующей панели, затем прошёл. Полный `tests/test_dashboard_browser.py` — **33 passed**; полный `py -3.12 -m pytest -q` — **2930 passed, 12 skipped за 222.07 с**; `git diff --check` прошёл. Windows demo собрана и установлена; SHA-256 исходного и установленного EXE совпадает (`FAA9ACC7CDC3CACF35BB64FA2DAA4AA21C65C5589B5ED651732347F67685E9ED`), установленный `--smoke-check` завершился кодом 0. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-171102-feb2e21f`. Ярлыки находятся в `var/desktop-shortcuts`, совпадающих файлов на Desktop нет; приложение, бот и ASF остановлены. Риск: остальные страницы продолжают проходить постепенную визуальную полировку; доступных референсных изображений BotForge нет. Откат — восстановить указанную резервную установку и отменить изменения фильтров в `web_dashboard.py` и браузерном тесте.

## 2026-12-07 — повторная сверка LittleFox `delivery_data`

Свежая официальная [документация LittleFox API v1](https://littlefox-api.ru/docs) подтверждает заказ одного товара в количестве 1–100 и сохранение полного `delivery_data` без преобразований; значение может содержать текст, несколько строк или JSON как строку. Показанный ответ содержит `quantity: 1`; правило разбиения результата на единицы и соответствие частей заказанному количеству не описаны. Поэтому LittleFox decoder остаётся fail-closed для `quantity > 1`. Обновлены `docs/REFERENCE_ANALYSIS.md`, `docs/SUPPLIER_SDK.md` и контрактный пункт roadmap. Запросов к API, использования ключей, закупок и импортов не было; код не менялся. Следующий шаг — дождаться официальной per-unit схемы или обезличенной подтверждённой fixture; ограничения keyring/VPS остаются в Issue #300.

## 2026-12-07 — русские подписи Dashboard

В разделах заказов, автоматизации, цен и поставщиков заменены видимые английские UI-термины русскими формулировками. Технические идентификаторы API, значения состояний и логика расчёта остались прежними. Подписи явно называют ценовой расчёт пробным и сохраняют запрет на закупку, импорт, выдачу и публикацию изменений. Функции записи не добавлялись.

RED→GREEN: браузерный тест заказов подтвердил отображение `trade URL`, затем прошёл после замены на «ссылка на сделку». Целевой набор поставщиков и браузерных сценариев — **66 passed**; полный `tests/test_dashboard_browser.py` — **32 passed за 37.49 с**; полный `py -3.12 -m pytest -q` — **2929 passed, 12 skipped за 220.74 с**. Во время первого полного прогона выявлены и исправлены четыре устаревших тестовых ожидания; изменённые проверки прошли (**4 passed**), после чего полный набор прошёл целиком. Три Chromium-снимка обновлены в `artifacts/dashboard-preview`: заказы, автоматизация и поставщики. Windows demo пересобрана и установлена; build/installed SHA-256 совпадает (`001962CE5B39624B448C97BA528FE7AB6DF62957648F3E3C5FD806A4BC15486A`), smoke-check установленного EXE через `Start-Process -Wait` завершился с кодом 0. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-162251-9fc9a5ed`. Ярлыки обновлены только в `var/desktop-shortcuts`; резервных ярлыков на Desktop нет. После проверки процесса SteamCartManager нет. Бот, ASF, внешние API и реальные торговые операции не запускались. Откат — восстановить указанный каталог предыдущей установки; откат интерфейса — отменить строковые изменения `web_dashboard.py`, `supplier_preview.py` и соответствующие ожидания тестов.

## 2026-12-07 — компоновка обзора Dashboard

Текущая работа в `codex/dashboard-p0-redesign-2026-12-07`: скорректированы семантические цвета тёмной и светлой темы, расстояния и состояния карточек. На широком экране последние заказы и динамика показываются рядом; мобильная сетка остаётся одноколоночной. Только UI: API, источники данных, demo/local разделение и торговое ядро не менялись. Визуально проверены скриншоты 1920×1080, 2560×1440, светлая тема и 390×844; обновлённые файлы находятся в `artifacts/dashboard-preview/overview-redesign-*.png`.

Целевой Chromium тест для компоновки прошёл (**1 passed**); полный `tests/test_dashboard_browser.py` прошёл (**32 passed за 38.19 с**); полный `py -3.12 -m pytest -q` — **2928 passed, 12 skipped за 229.84 с**. Windows-сборка и установленный EXE прошли `--smoke-check` (код 0); SHA-256 совпадает: `64C3C9464B76B38AB37DEF2AAA763F10439DCD40EAD1E3ABF6AD72EF5A297913`. Демо установлено в `%LOCALAPPDATA%\Programs\SteamCartManager`; прежняя копия сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-154654-b444a614`. Два ярлыка созданы в `var/desktop-shortcuts` текущего worktree, не на рабочем столе. После проверки приложение закрыто. Бот, ASF, внешние торговые операции и производство не запускались. Риск: референсы BotForge недоступны, поэтому соответствие им неизвестно. Откат UI — восстановить backup установленного приложения и отменить изменения `web_dashboard.py`/browser regression; не менять данные магазина.

## 2026-12-07 — ярлыки Windows больше не засоряют рабочий стол

Установщик теперь создаёт и обновляет два ярлыка внутри игнорируемой `var/desktop-shortcuts` проекта: демо и локальный read-only режим с `C:\CardBot`. Имена файлов используют ASCII для совместимости с Windows Shell в CI, описания остаются русскими. Повторный запуск обновляет ссылки на месте, не копирует старые `.lnk` на рабочий стол. Резервная копия установленной программы сохраняется без изменений. Две старые локальные копии проекта перенесены в `var/desktop-archives`; все файлы сверены по SHA-256, содержимое конфигов и сессий не просматривалось.

Regression сценарий дважды вызвал helper в отдельном временном проекте и проверил ровно два ярлыка, их executable/arguments и отсутствие `.backup` файлов. `tests/test_create_windows_shortcuts.ps1` — PASS. ASF и Telegram-бот не запускались. Откат — создать ссылки заново запуском `scripts/create_windows_shortcuts.ps1`; установка приложения и локальные данные не затрагиваются.

## 2026-12-07 — кандидатные плагины на установленной ASF 7.0.1.0

В изолированной копии установленного ASF 7.0.1.0 под .NET 11 новый набор плагинов дошёл до `RegisterBots()` без `TypeLoadException`; FreeGamesClaimer 2.0.0.0 сообщил `MissingMethodException` при чтении конфигурации, хотя ASF продолжила запуск. Тест был без аккаунтов, IPC, реальных Steam-сессий и торговых действий. Все установленные DLL и профили оставлены без изменений. Это подтверждает только инициализацию ядра; работа FreeGamesClaimer и совместимость функций плагинов не подтверждены. Подробности и ограничения: [`docs/ASF_INTEGRATION.md`](ASF_INTEGRATION.md).

## 2026-12-07 — сравнение поставщиков в local Dashboard

Standalone local read-only Dashboard передаёт `/api/suppliers/compare` в существующие `load_supplier_candidates()` и `build_supplier_comparison()` из `supplier_preview.py`, читая только `<каталог-данных>/supplier_candidates.json` по явному нажатию. Отсутствующий файл показывает безопасное сообщение об отсутствии сохранённых кандидатов; повреждённый файл даёт общий 503 без пути и содержимого. Проверенный вывод — только DRY RUN с сохранённой рекомендацией Pareto; внешняя сеть, закупка, оплата, импорт, запись и запуск бота не подключаются.

RED→GREEN: два local API теста сначала получили 503 на штатном local сервере, затем подтвердили сравнение синтетического кандидата и пустой результат. Третий API тест закрывает утечку пути/содержимого при повреждённом JSON. Browser local тест нажимает кнопку «Показать сравнение» и проверяет результат на странице; [снимок Chromium](../artifacts/dashboard-preview/dashboard-local-suppliers.png). Профиль API/Supplier Preview/Web API — **172 passed**; браузерный local сценарий — **1 passed**; полный набор после browser-проверки — **2926 passed, 12 skipped**.

Проверено и установленное Windows-приложение: оно прочитало только синтетический `supplier_candidates.json`, показало цену 10 RUB, прибыль 10, русское предупреждение «Только чтение · DRY RUN» и явные ограничения. Тестовый файл сохранил SHA-256 `F8378D2DC542171EB40EFD1F9D8EFD80DA5326658596FB7CE6CB2BF1D74BD06D`. Сборка и установленный EXE совпали: SHA-256 `3DF881671F24249EF08EEB1D92C8BF8781F28E11F46A640B5166DD8D9466229C`; `--smoke-check` установленной версии завершился с кодом 0. Backup предыдущей установки: `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-130145-2c1bc08f`. После проверки приложение и слушатель Dashboard закрыты.

Ограничения: кандидатный JSON остаётся ручным отдельным входом и не синхронизируется с каталогом поставщика; источник не обращается к LittleFox/G-Engine и не исполняет выбор или закупку. Откат — убрать provider callback, его local API/browser проверки и эту документацию.

## 2026-12-07 — read-only статусы резервной копии и восстановления обновления

Раздел «Система» теперь отдельно показывает последнюю найденную резервную копию и состояние маркера восстановления после сбоя обновления. Local Dashboard читает маркер только по пути из `CARDBOT_UPDATE_RECOVERY_MARKER`; без настройки сообщает «не настроено». При найденном маркере локальный helper выдаёт безопасный статус ошибки для ручной проверки, не читая содержимое и не удаляя файл. UI берёт обе строки из уже существующих компонентных сводок; схема `/api/status` не менялась. В демонстрации оба значения синтетические и явно помечены непроверенными.

RED→GREEN: local интеграционный тест сначала выявил отсутствие update-компонента, затем подтвердил состояние при наличии маркера, отсутствие его пути и содержимого в ответе и неизменность файла. Browser test проверяет обе строки в разделе «Система». Целевой профиль `tests/test_dashboard_local.py tests/test_local_system_status.py tests/test_dashboard_browser.py::test_demo_dashboard_renders_and_adapts_to_mobile tests/test_dashboard_demo.py` — **24 passed**. Полная Python 3.12 регрессия — **2923 passed, 12 skipped**. Скриншот: [`artifacts/dashboard-preview/dashboard-system-health-2026-12-07.png`](../artifacts/dashboard-preview/dashboard-system-health-2026-12-07.png), SHA-256 `81F371FE5C2D7FB1CB1ABC5C60D1BC347A37125660C20795A78AC254E097F47C`.

Ограничения: найденный `.scbkp` архив не открывается и его содержимое/восстановимость этим статусом не подтверждаются; marker сообщает только о необходимости ручной проверки отката, не о доступных обновлениях. Сетевые запросы и изменения runtime не выполняются. Откат — убрать provider wiring, две строки UI, регрессионные проверки и записи документации.

## 2026-12-07 — проверка установленного Windows Dashboard

После сборки и установки локально проверено окно приложения: открыт каталог с синтетическим товаром `DEMO-CARD-001`, введён вопрос «Сколько стоит?», кнопка сформировала текст «В локальном каталоге указана цена: 100.00 RUB.» и показала, что черновик не отправлен. Внешние площадки и торговые операции не вызывались. Установленный `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe` и build EXE совпали по SHA-256 `64A7C95D10B0D825529D6F568753FBFC1E7769549D6EB402D62B974411194B6E`; `--smoke-check` установленной версии завершился с кодом 0. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-114356-7b685c1b`. Ярлык `C:\Users\Koka7\OneDrive\Desktop\Steam Cart Manager — демо.lnk` указывает на установленный EXE без аргументов.

После проверки приложение закрыто, процесс SteamCartManager и слушатель локального порта отсутствуют. Планировщики `CardBot - AutoStart` и `CardBot - Watchdog` выключены; бот и ASF не запускались. Запуск Dashboard по запросу: `& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe"`. Откат установки — восстановить каталог из указанной backup-копии средствами `scripts/install_windows_app.ps1`.

## 2026-12-07 — черновик ответа покупателю в Web Dashboard

На странице каталога добавлена форма, использующая авторизованный loopback `POST /api/catalog/faq-preview` и общую детерминированную функцию `product_faq.py`. Ответ строится только по локальным полям выбранного товара; неизвестная тема, неподтверждённое наличие, длинный вопрос и неоднозначный источник переходят к оператору. Запрос не пишет каталог, не вызывает внешнюю AI-модель или площадку и ничего не отправляет покупателю. Добавлены ограничения JSON body, строгая схема, Bearer auth и безопасные тексты ошибок. Demo и local read-only покрыты тестами; local test подтверждает неизменность `products.json`. API/browser профиль — **5 passed**, local read-only интеграция — **1 passed**, полная Python 3.12 регрессия — **2922 passed, 12 skipped**. Снимок synthetic demo: [`artifacts/dashboard-preview/dashboard-faq-preview.png`](../artifacts/dashboard-preview/dashboard-faq-preview.png), SHA-256 `6C6E9556A658A8C86FF6CDF44BA671F9BD6B911ADF0616D96B4CA52457C2E1E9`. Риск: это каталог-основанный детерминированный preview, не AI, FAQ-база или проверка live товара; ответ должен проверить оператор. Откат — убрать endpoint, форму, тесты и записи документации; catalog/runtime data не меняются.

## 2026-12-07 — компактное пояснение к сводке Dashboard

На главной странице пояснение о локальных снимках, SQLite-счётчиках и отсутствии сетевой проверки перенесено в раскрываемый блок «Как читать сводку». Метка режима и запрет изменений остаются видимыми. Торговая логика и API не менялись. RED→GREEN: Chromium-регрессия сначала обнаружила отсутствие блока; после изменения полный профиль `tests/test_dashboard_browser.py` — **29 passed**. Скриншот синтетического демо: [`artifacts/dashboard-preview/dashboard-home-summary-details.png`](../artifacts/dashboard-preview/dashboard-home-summary-details.png). Windows demo пересобрана и установлена с backup; сборка и установленный EXE совпадают по SHA-256 `B797F9AB0BA9EC4405F46E269A6CCF715602EB9AE92E9260EB2C9EEACBA4B3E2`, установленный `--smoke-check` завершился с кодом 0, ярлык проверен, бот и ASF остановлены. Риск: точное сравнение с BotForge остаётся неподтверждённым, так как его изображения отсутствуют во вложениях. Откат — вернуть прежний абзац `.обзор-пояснение`, убрать тест `test_overview_explains_snapshot_scope_on_demand` и восстановить сохранённую предыдущую установку из `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-102016-8c66fa06`.

## 2026-12-07 — fail-closed обработка некорректной конфигурации в статусе FunPay

Обработчик Telegram-кнопки «Статус FunPay 24/7» теперь проверяет, что конфигурация — объект, а заданный `golden_key` имеет строковый тип. При некорректной форме он отвечает русским сообщением, не вызывает FunPay ping и не записывает конфигурацию. Реальные файлы, Golden Key и авторизация не читались и не менялись специально для проверки.

RED→GREEN подтверждён: новый тест сначала воспроизвёл `AttributeError` для JSON-массива, затем тесты массива, `golden_key: null` и `golden_key: []` прошли. `tests/test_funpay_readonly_commands.py` — **70 passed**; `py -3.12 -m py_compile bot.py` и `git diff --check` прошли. PR [#448](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/448) объединён squash-коммитом `ea070353902273703f5b3fff9303540c7f760828`; PR CI Python 3.11/3.12, Windows build, Dashboard browser, Playerok SDK smoke, CodeQL и Dependency Review, а также post-merge Python checks/CodeQL завершились успешно.

Ограничение: исправлена только обработка legacy read-only статуса; это не подтверждает live-интеграцию FunPay и не меняет блокировку order-to-lot mapping в Issue #133. Бот и ASF не запускались. Откат — `git revert ea070353902273703f5b3fff9303540c7f760828`.

## 2026-12-07 — read-only раздел автоматизации Dashboard

Добавлена отдельная страница меню «Автоматизация». Она читает существующий `/api/settings` и снимок `/api/status`: автовыдача и публикация цен/лотов помечаются выключенными только при точных подтверждённых `false`. Ошибка, отсутствующий флаг или некорректная схема отображаются как «Не подтверждено». Ручной расчёт Auto Pricing подписан как DRY RUN. Автосоздание лотов явно не подключено к Dashboard, а состояние планировщика не заявляется без источника. Агрегаты Playerok помечены как очередь событий и не смешиваются с планировщиком; event/order ID не показываются. Страница не содержит кнопок запуска и не меняет торговую логику.

Chromium-профиль `tests/test_dashboard_browser.py`: **28 passed**; полный Python 3.12 набор: **2912 passed, 12 skipped**. Тесты проверили демо и local read-only, прямой hash, неполную схему настроек, отсутствие управляющих кнопок и переполнения на 1920×1080/2560×1440. Скриншот синтетического демо: [`artifacts/dashboard-preview/dashboard-automation.png`](../artifacts/dashboard-preview/dashboard-automation.png), SHA-256 `9EB3BF416D14519658FDEB81BA4D59D3B9B8F508F0B4327DDF335B5189CA687B`.

PR [#445](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/445) объединён squash-коммитом `7f1dece4ae7478910e075799a23cff9ee7470026`; PR Actions и post-merge Python checks/CodeQL завершились успешно. После merge `scripts/build_windows_app.ps1` и `scripts/install_windows_app.ps1` успешно пересобрали и установили demo для текущего пользователя. Сборочный и установленный `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe` прошли `--smoke-check` с кодом 0; SHA-256 обоих EXE совпадает: `1E99DD6578DA3E21790DB4D89BAFD837F096FFBD74199E6F489A2E40BA3FB2EE`. Ярлык `C:\Users\Koka7\OneDrive\Desktop\Steam Cart Manager — демо.lnk` указывает на установленный EXE без аргументов. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-085756-1ae86d06`. Команда запуска: `& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe"`.

После smoke-check приложение закрыто; SteamCartManager, ASF и Telegram-бот не запущены. Сборка не подключалась к рабочим данным, внешним API или торговым операциям.

Риск/ограничение: `/api/settings` описывает безопасный режим Dashboard, не live-конфигурацию отдельного торгового процесса; страница прямо маркирует контекст и не подтверждает production-состояние. Read-only API не сообщает состояние планировщика. Откат — убрать страницу/ссылку, render-функции, browser-регрессии и этот раздел документации; API и рабочие данные не меняются.

## 2026-12-07 — выбор ASF IPC для профилей Dashboard

Standalone Dashboard теперь выбирает IPC-клиент по `asf_bot` выбранного профиля Steam. Индивидуальный endpoint задаётся переменными `ASF_IPC_PROFILE_<BOT>_URL` и необязательной `ASF_IPC_PROFILE_<BOT>_PASSWORD`; если индивидуальная пара отсутствует, используются прежние `ASF_IPC_URL` / `ASF_IPC_PASSWORD`. Частичная индивидуальная настройка закрывается ошибкой без fallback. Пароль остаётся в окружении и памяти процесса, не попадает в JSON, ответ Dashboard, журнал или подпись UI. В таблице видна только область настройки: общий, индивидуальный, не настроен или демо.

Маршрутизация профильных переменных применяется только к отдельным read-only wrappers локального Dashboard. Публичные функции ASF, используемые Telegram-ботом и legacy-вызовами, продолжают обращаться к `ASF_IPC_URL` / `ASF_IPC_PASSWORD`; 2FA и другие пути не перенаправляются. Открытие страницы и загрузка списка профилей не создают IPC-запросов. Частичная или неоднозначная индивидуальная настройка закрывает сетевой запрос, а профиль остаётся в списке с меткой `not-configured`. Переменные окружения не шифруются и доступны процессам того же пользователя/администратору; приложение не меняет credentials. Живой ASF IPC не проверялся.

Целевой набор после review-fix — **54 passed**; он проверяет сохранение legacy IPC для Telegram и новое профильное IPC только в Dashboard. Полный `pytest -q` (Python 3.15 launcher с корнем проекта в `PYTHONPATH`) — **2909 passed, 12 skipped** за 152,99 с. Изначальная проверка полного набора ранее выявила временную ошибку в демо: записи сегодняшнего дня на 12:00 UTC были будущими при раннем запуске. Перенос синтетических точек на 00:00 UTC восстановил финансовые карточки и прежний счётчик уведомлений; браузерные проверки прошли.

В CI подтверждено зависание Windows build после успешного PyInstaller: smoke запускал entrypoint, который импортировал Dashboard-модули до разбора `--smoke-check`. Эти импорты перенесены в обычный запуск окна; smoke-check пропускает Dashboard и WebView. Build script ждёт не более 60 секунд и завершает только собственный тестовый процесс. Целевой набор `tests/test_desktop_app.py` — **7 passed**; полная регрессия после исправления — **2910 passed, 12 skipped** за 149,40 с. Windows demo повторно пересобрана и установлена; build smoke-check и установленный `--smoke-check` завершились кодом 0. SHA-256 build и installed EXE совпадает: `DFACD86149558DC9E498DE6B17891ECDFF9E1270D519884D8AADB0F2DB533FED`. Ярлык «Steam Cart Manager — демо» указывает на установленный EXE без аргументов. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-082154-a094351f`. Приложение после smoke-check закрыто; ASF и Telegram-бот не запущены. Chromium-снимок страницы профилей: [`artifacts/dashboard-preview/dashboard-steam-accounts-ipc.png`](artifacts/dashboard-preview/dashboard-steam-accounts-ipc.png).

Откат — revert соответствующего PR; для локальной установки восстановить указанную backup-копию. Источник значения credentials и сетевой доступ к реальным ASF-инстансам остаются настройкой владельца/операционной среды.

## 2026-12-07 — статусы заказов ядра на главной Dashboard

На главной странице появились отдельные карточки «В работе», «Ручная проверка» и «Выдача не подтверждена». Они используют уже существующий read-only `/api/orders/summary` и показывают только подтверждённые состояния SQLite-ядра; legacy-журналы площадок не суммируются. При недоступном, повреждённом или неполном ответе все три значения отображаются как «Неизвестно», а не как ноль. Это делает проблемы выдачи заметнее, не добавляя сетевых запросов или торговых действий.

Chromium-профиль `tests/test_dashboard_browser.py`: **26 passed**; полная регрессия `py -3.12 -m pytest -q`: **2896 passed, 12 skipped** за 216,50 с. Временный regression был сначала воспроизведён (карточки отсутствовали), затем прошёл после изменения. PyInstaller собрал Windows demo; build smoke-check завершился кодом 0. Приложение установлено для текущего пользователя, исходный и установленный EXE совпадают по SHA-256 `58457C01081C58F8BF3CBBBE34B0A48ACBFE3B073F8E05A3104CA11D83BDADDF`; установленный `--smoke-check` также завершился кодом 0. Ярлык «Steam Cart Manager — демо» указывает на установленный EXE без аргументов. Нативное окно визуально проверено и закрыто после снимка; бот и ASF не запускались.

Скриншот синтетического демо: [`artifacts/dashboard-preview/dashboard-core-order-kpis.png`](artifacts/dashboard-preview/dashboard-core-order-kpis.png). Риск/ограничение: эти три карточки охватывают только SQLite-ядро, не дают полного числа заказов площадок и не подтверждают live-связь. Скриншот BotForge среди доступных вложений не найден, поэтому точное визуальное сопоставление остаётся неподтверждённым. Откат кода — revert коммита; локально предыдущая установка сохранена в timestamped backup рядом с `%LOCALAPPDATA%\Programs`.

Дальше — продолжить визуальную полировку по доступным требованиям и добавлять метрики только после подтверждения их источника. Реальные операции по-прежнему запрещены.

PR [#442](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/442) объединён squash-коммитом `db4f54bed944ef65ebdde1629bc20c70eb5ff786`. На PR прошли Python 3.11/3.12, Dashboard browser, Windows build, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. Post-merge Python checks и CodeQL на `main` также завершились успешно.

## 2026-12-07 — read-only ASF IPC для нескольких экземпляров

Добавлен `services/asf_read_only_client.py`: независимый клиент на один ASF endpoint поддерживает только `status`, статус выбранного бота, GET Inventory и GET сверки SteamID64. Несколько экземпляров могут использовать разные адреса и Authentication headers одновременно; пароль живёт только в памяти клиента и скрыт в `repr`. Удалённый HTTP отклоняется, удалённый HTTPS и локальный loopback HTTP сохраняются; запросы не следуют redirect. Существующие обёртки `steam_asf.py` оставлены совместимыми и строят клиент из прежних env globals; 2FA и произвольная команда не входят в новый read-only API. Новый модуль включён в манифест `update_bot.ps1`.

Проверки ASF — **52 passed**; проверка манифеста обновления и ASF вместе — **68 passed**; полная регрессия `py -3.12 -m pytest -q` — **2891 passed, 3 skipped** за 208,80 с. Проверены независимость адресов/паролей на fake-транспорте, HTTPS gate, отсутствие перехода по redirect, валидация ответов и маскирование ошибки JSON. GitHub Actions в Draft PR #439 прошли: Python 3.11/3.12, CodeQL, Dashboard browser, Windows build, PowerShell syntax, Playerok smoke и Dependency Review. Production ASF/бот не запускались, секреты и плагины не читались/не менялись, внешних торговых запросов не было. На тот момент прикладной выбор именованных экземпляров не был подключён к Dashboard; он добавлен в разделе «выбор ASF IPC для профилей Dashboard» выше. Изменения PR #439 объединены в `main` коммитом `447df362c62c0891d36d898cf194f9f21857b4e5`; post-merge GitHub Actions для Python 3.11/3.12, Dashboard browser, Windows build, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. PR: https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/439. Откат — revert коммита, затронуты только клиентский код, манифест обновления, тесты и документация.

Независимое ревью не выявило блокирующих замечаний к новому клиенту. Отдельно отмечен прежний универсальный путь 2FA в `steam_asf.py`: он не входит в новый клиент и пока не отключает redirects. Это существующий риск, который требует отдельной проверки; он не изменён в этой работе.

## 2026-12-07 — systemd credentials source для Supplier Vault

PR #437 добавил изолированный read-only loader для Linux VPS: он читает фиксированный credential из `CREDENTIALS_DIRECTORY`, проверяет обычный файл и предел 64 КиБ, передаёт JSON строгому валидатору keyring и работает только при явном opt-in/selector без fallback. Код и тесты вошли в `main` коммитом `2badcd6c15616fcad1c8f1efd3d559e01e1515ab`. Post-merge CI прошёл: tests Python 3.11/3.12, Dashboard browser, Windows build, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Бот и поставочный runtime не вызывают эту фабрику; реальные credentials и VPS не использовались. Issue #300 остаётся открытым для независимого восстановления keyring, проверки прав на целевом VPS и подтверждённого LittleFox multi-unit контракта.

## 2026-12-07 — обзор Dashboard и экран профилей Steam

В отдельной ветке `codex/dashboard-commercial-redesign-2026-12-07` улучшен обзор изолированного Web Dashboard: период 7 дней выбран по умолчанию, demo API возвращает семь датированных синтетических точек, а заметная метка объясняет, что подключения и сделки выключены. Страница Steam получила поиск, фильтр состояния, счётчик и таблицу с явными неизвестными полями; проверки ASF и снимок инвентаря выполняются только по нажатию и не меняют склад. Chromium — **26 passed**; полная регрессия — **2887 passed, 3 skipped**; `py_compile` и `git diff --check` прошли. Desktop/mobile screenshots визуально проверены в `%LOCALAPPDATA%\Temp\pytest-of-Koka7\pytest-3182\test_steam_account_table_disti0`; обзор — `%LOCALAPPDATA%\Temp\pytest-of-Koka7\pytest-3182\test_demo_home_overview_uses_c0`. Windows-приложение собрано и установлено штатными скриптами; smoke-check EXE завершился кодом 0, SHA-256 сборки и установленной версии совпадает (`9A969723E988F0E72E7545F5BBE7BE5D259951F375FCD59753880344F0964F33`). Ярлык `C:\Users\Koka7\OneDrive\Desktop\Steam Cart Manager — демо.lnk` ведёт к установленному EXE без аргументов. Предыдущая версия сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-043038-002433a7`. После smoke-check приложение закрыто; бот и ASF не запускались, использовались только синтетические данные. Commit `f51ce8e` отправлен в GitHub; все проверки Python 3.11/3.12, Chromium, Windows build, CodeQL, PowerShell, Playerok SDK smoke и Dependency Review прошли; PR #438 затем объединён в `main` коммитом `c94275e3aa31e49349d656f5fddf2a79cecc7ec6`, post-merge CI запущен. Откат приложения — закрыть панель и восстановить backup; код откатывается revert коммита.

## 2026-12-07 — единая цветовая палитра обеих тем Dashboard

Светлая и тёмная темы Web Dashboard используют общий набор цветов для подписей, полей ввода, рамок, заголовков таблиц, финансовой диаграммы, статусов, подсветки строк и фокуса. Браузерный тест сравнивает вычисленные цвета компонентов с активными CSS-переменными обеих тем. Точечный тест сначала подтвердил дефект на прежней жёстко заданной подписи, после исправления прошёл; браузерный профиль — **24 passed**, полный набор `py -3.12 -m pytest -q` — **2885 passed, 3 skipped** за 204,28 с. `git diff --check` пройден. В Chromium проверены и визуально просмотрены снимки `dashboard-theme-dark.png` и `dashboard-theme-light.png` в `%LOCALAPPDATA%\Temp\pytest-of-Koka7\pytest-3166\test_dashboard_colors_follow_s0`. Windows-приложение собрано, smoke-check исходного и установленного EXE завершился кодом 0, их SHA-256 совпадает: `A8CF8FB8450E97743D6905CF3DA673ADBBA03924C802AABE93EE1A97E6E8BE91`. Ярлык ведёт на установленный EXE без аргументов. Предыдущая версия сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-025835-bb0214ed`. После smoke-check процесс приложения закрылся; бот и ASF не запускались. Использовались только синтетические данные демо. Откат приложения — закрыть панель и восстановить указанную backup-папку; код откатывается revert коммита.

## 2026-12-07 — сворачиваемые группы навигации Dashboard

Создана отдельная ветка `codex/dashboard-collapsible-navigation-2026-12-07`. Web Dashboard получил раскрываемые кнопки пяти групп меню; состояние запоминается в локальном хранилище браузера, а выбранная глубокая ссылка раскрывает свою группу. При смене desktop → mobile активный пункт прокручивается в видимую область с учётом стрелки-подсказки. Проверены клавиатурный ввод, свёрнутая боковая панель, 390 px, прямой hash и восстановление состояния. `tests/test_dashboard_browser.py`: **23 passed**; полный набор `py -3.12 -m pytest -q`: **2884 passed, 3 skipped**; `git diff --check` пройден. Снимки: `%LOCALAPPDATA%\Temp\pytest-of-Koka7\pytest-3163\test_navigation_groups_collaps0\dashboard-navigation-groups.png` и `dashboard-navigation-groups-mobile.png`. GitHub Actions для PR #434 прошли: Python 3.11/3.12, Windows desktop build, Dashboard browser, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Preview из ветки PR собран и установлен через штатные скрипты; исходный и установленный EXE имеют SHA-256 `D907A1FFB0D0417E21BDEFF48E3284B195388BFFC53B1E3256143957DFFEC2CD`, smoke-check установленного приложения завершился с кодом 0. Ярлык `C:\Users\Koka7\OneDrive\Desktop\Steam Cart Manager — демо.lnk` указывает на `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe` без аргументов. Запуск: `& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe"`. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-024000-1a081de8`. Приложение закрыто после проверки; бот и ASF не запущены. Тесты и сборка не подключались к рабочим данным и внешним торговым API. Оставшийся риск: исходные скриншоты BotForge не были доступны, точное сравнение с ними не подтверждено. Откат приложения — закрыть панель и восстановить указанную backup-папку; откат кода — revert коммита PR.

## 2026-12-07 — сводка заказов и актуальная Windows demo-панель после PR #431

PR [#431](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/431) объединён в `main` коммитом `1d618e2ca820eb0aaeab4e9160b1d56badd5f9a3`. PR-проверки Python 3.11/3.12, полный Chromium Dashboard, Windows build, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли; post-merge Python checks `47684785743` и CodeQL `47684785717` тоже успешны. На главную добавлена read-only сводка заказов SQLite ядра. После merge сборка пересоздана и установлена через штатные скрипты. Исходная и установленная `SteamCartManager.exe` имеют SHA-256 `C7D5654ABA0A1CFF64E3152DB558829239300D8904CCCDDE5087B8911A044675`; установленный smoke-check завершился кодом 0. Ярлык рабочего стола указывает на EXE без аргументов. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-012353-2bedb0b2`. Browser screenshots desktop/mobile просмотрены: `%LOCALAPPDATA%\Temp\pytest-of-Koka7\pytest-3153\test_demo_home_overview_uses_c0\dashboard-home-overview.png` и `dashboard-home-overview-mobile.png`. Команда запуска: `& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe"`. После проверок приложение, бот и ASF остановлены. Реальные сделки, цены, внешние поставщики и автовыдача не использовались. Откат приложения — закрыть панель и восстановить указанную backup-папку; код откатывается revert merge-коммита.

## 2026-12-07 — обновлённая Windows demo-панель после PR #429

Содержимое `HEAD` совпадает с `origin/main` на `73a76f9d6646133c47df87ab80bd1d2739e3d45a`. После merge выполнена локальная сборка `scripts/build_windows_app.ps1`, затем установка через `scripts/install_windows_app.ps1` поверх предыдущей копии. Сборка и установленный `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe` прошли `--smoke-check` с кодом 0; SHA-256 обоих EXE совпадает (`5710896C56EA3B8E0B1B1262A006447563EDE5C6C6B1124A3C02BB62F289E43D`). Ярлык «Steam Cart Manager — демо» указывает на установленный EXE без аргументов. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-004526-149b9dd3`. Браузерный профиль `tests/test_dashboard_browser.py` — **22 passed**; просмотрены desktop и mobile скриншоты изолированного demo. Запуск: `& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe"`. После проверок SteamCartManager и ArchiSteamFarm не запущены. Это обновление не меняло исходники, рабочие данные, ASF, бота или торговые настройки. Откат локальной установки — восстановить сохранённую папку backup после закрытия панели; откат записи — удалить этот раздел и соответствующую строку из changelog/roadmap.

## 2026-12-07 — установленные плагины в локальном Dashboard

Standalone `local_read_only` Dashboard подключён к уже существующему `plugin_manager.sqlite3` через `прочитать_состояние_модулей()`, который открывает SQLite в `mode=ro`, проверяет целостность пакета и не возвращает BLOB, источник, лицензию или права. Панель показывает только название, версию, включённость, отметку целостности и `код_исполняется=false`; при отсутствующей базе сообщает «не настроена» и не создаёт файл. Интеграционный тест использует временную БД и синтетический payload, сравнивает SHA-256 до/после и проверяет отсутствие приватных полей. Профиль `tests/test_dashboard_local.py tests/test_plugin_manager.py tests/test_plugin_preview.py` — **37 passed**; полный набор — **2879 passed, 3 skipped** за 210,77 с. `py_compile`, `git diff --check` и pyflakes `dashboard_local.py` прошли. В тестовом файле остаётся одно прежнее предупреждение pyflakes о неиспользуемом локальном импорте. Бот, плагины и внешние сервисы не запускаются. Откат — убрать provider callback и регрессионный тест.

## 2026-12-07 — независимый получатель для профильного Steam транспорта

Профильный `SteamTradeAdapter`/`SteamProfileTradeTransport` теперь требуют отдельный `expected_recipient_steamid64` и до HTTP-вызова сверяют его с полем `partner` формы и Steam account ID в HTTPS Referer. Некорректный или несовпадающий ID закрывает путь до fake/HTTP callable; попытка не повторяется. Это укрепляет только отдельный account-scoped адаптер и его fake-магазин; live runtime по-прежнему не подключён, историческое расхождение получателя не разрешено, реальные Steam POST не выполнялись. Проверки: связанный профиль — **66 passed**; полный `py -3.12 -m pytest -q` — **2878 passed, 3 skipped** за 214,31 с; `py_compile`, целевой pyflakes и `git diff --check` — успешно. Откат — revert коммита этой правки.

## 2026-12-06 — PR #426: браузерная проверка локальной сводки Playerok

PR [#426](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/426) объединён в `main` коммитом `9de35fadc39255c008853cf05e3b00453f49deb9`. Post-merge GitHub Actions для Python checks (run `47675825237`) и CodeQL (run `47675825219`) завершились успешно. Browser-профиль — **22 passed**; локальный полный набор до слияния — **2874 passed, 3 skipped**. Тест использует временную SQLite с синтетическим событием, подтверждает агрегаты очереди без event/order ID и неизменность базы после чтения. Реальные данные и внешние сервисы не использовались; бот, ASF и торговые операции не запускались. Откат — revert merge-коммита; он удалит только browser acceptance test и его запись документации.

## 2026-12-06 — read-only сводка очереди Playerok в локальной панели

Standalone Dashboard теперь читает агрегаты `marketplace_events` для Playerok из существующей `trading_core.sqlite3` только через SQLite `mode=ro`. Перед запросом проверяются версия схемы, целостность базы и обязательные столбцы; результат содержит только готовые, отложенные, обрабатываемые, требующие ручной проверки и завершённые счётчики. Локальный экран состояния показывает доступность этой сводки и предупреждает о событиях на ручной проверке. При отсутствующей БД остаётся состояние «неизвестно»; запись, создание/миграция БД и запуск worker не выполняются.

Регрессионный тест проверяет API `/api/status`, отсутствие event/order ID и неизменность файла БД. Профиль панели и read-model — **169 passed**; полный `py -3.12 -m pytest -q` — **2872 passed, 3 skipped**. `git diff --check` проверен после правки. Бот, ASF, внешние API и торговые операции не запускались. Откат — revert изменения read-model, `dashboard_local.py`, тестов и этого раздела документации.

## 2026-12-06 — все страницы Dashboard на 1920 и 2560 px

Добавлен Chromium-регрессионный сценарий, который обходит 16 пунктов навигации на 1920×1080 и 2560×1440, проверяет существование целевого раздела, активное состояние ссылки, отсутствие горизонтального переполнения документа и ошибок JavaScript. Визуально просмотрены снимки главной страницы и разделов заказов, склада и финансов; обнаруженных обрезаний нет. Снимки главной страницы: `C:\Users\Koka7\AppData\Local\Temp\steamcart-ui-review-20261206\dashboard-overview-1920.png` и `dashboard-overview-2560.png`. `tests/test_dashboard_browser.py` включён в полный `py -3.12 -m pytest -q`: **2871 passed, 3 skipped** за 210,49 с. Проверялись только синтетические данные; торговая логика и настройки не изменялись. Откат — убрать браузерный сценарий и эту запись; изменения интерфейса и данных не требуются.

## 2026-12-06 — надёжный smoke-check GUI-сборки

PowerShell не обновляет `$LASTEXITCODE` для запущенного Win32 GUI EXE; прежний build script мог читать код предыдущей команды и не дожидаться проверки. `build_windows_app.ps1` теперь запускает `--smoke-check` через `Start-Process -Wait -PassThru -WindowStyle Hidden` и проверяет фактический `ExitCode`. Проверка установленного приложения тем же способом: **ExitCode 0**, процесс после завершения отсутствует. Hash собранного и установленного EXE совпал (`B7D287C98386B4FE73918C3E9C6A3E66D61EFB038FAD269A881916D4CFEA2037`). Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-204549-b90db5fb`; ярлык рабочего стола проверен и указывает на установленный EXE без аргументов. Автоматизированный контракт добавлен в `tests/test_desktop_app.py`; локально: **6 passed**, PowerShell parser — `OK`, Windows build script и установленный EXE smoke-check прошли. Откат — вернуть вызов `& $executable --smoke-check` и убрать контрактный тест; интерфейс, данные и торговая логика не менялись.

## 2026-12-06 — единые доступные иконки навигации

Пункты бокового меню получили единый набор локальных SVG-иконок и русские `aria-label`/`title`; в свёрнутом режиме визуально скрытые подписи остаются доступными. Проверка Chromium: `py -3.12 -m pytest -q tests/test_dashboard_browser.py` — **17 passed**. Скриншот синтетического демо: `artifacts/dashboard-preview/dashboard-navigation-collapsed.png`. `git diff --check` выполнен после правки. Сеть и торговые операции не использовались. Откат — вернуть изменения `web_dashboard.py`, новый browser test и связанный скриншот; бизнес-логика и API не менялись.

## 2026-12-06 — график финансовой динамики главной панели

Главная Dashboard показывает подтверждённую дневную выручку и прибыль в полноширинной SVG-диаграмме для периода 7/30/90 дней; на desktop карточка занимает всю строку обзора, а точная таблица сохранена. Дни без записей не интерполируются. Нечисловые, неполные, календарно неверные или чрезмерно большие значения скрывают график до сверки. Скриншот сделан только на синтетическом демо. Chromium/финансовый профиль — **146 passed**; полный `py -3.12 -m pytest -q` — **2865 passed, 3 skipped**; `py_compile`, `pyflakes` и `git diff --check` прошли. Скриншот: `artifacts/dashboard-preview/dashboard-financial-chart.png`. Рабочие данные, бот, ASF, внешние API и операции не использовались. Откат кода — отменить отрисовщик, CSS, браузерный тест, скриншот и связанные записи документации.

PR [#411](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/411) объединён в `main` коммитом `16dc2c85`. Windows demo-приложение пересобрано из этого дерева и установлено; установленный EXE прошёл `--smoke-check` (код 0). SHA-256 EXE: `84875DFA76C08D2D02625860D7E45F9B2A20E2099B8883871227A24400CB5DD7`. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-191821-356ced3e`. Ярлык `C:\Users\Koka7\OneDrive\Desktop\Steam Cart Manager — демо.lnk` указывает на `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe`, аргументы пустые. После smoke-check приложение закрыто; бот и ASF не запущены.

Проверенная команда запуска установленного приложения:

```powershell
& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe"
```

Для отката установки переименуйте текущий каталог `SteamCartManager`, затем верните указанную backup-папку под именем `SteamCartManager`. Запуск production, ASF или внешних торговых операций этим обновлением не выполняется.

## 2026-12-06 — состояние ASF-проверки в таблице Steam

После ручной ASF-проверки таблица профилей обновляет строку только выбранного профиля: «Подтверждена», «Не совпадает», «ASF не подключён» или «Демо: привязка не проверялась». Сырые ID ASF не отображаются. Браузерная regression проверяет явный demo запрос и обновление нужной ячейки. ASF/Dashboard профиль — **123 passed**, полный набор — **2847 passed, 3 skipped**. Windows-приложение пересобрано через `scripts/build_windows_app.ps1`, прошло `--smoke-check` и установлено; EXE SHA-256 `3CD04027877D6A19353D99A3D69AB2681D7B7EA85970D511DF58218F8B277586`. Backup: `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-174057-3ec927bf`. Ярлык указывает на установленный EXE без аргументов. Скриншот синтетического демо: `artifacts/dashboard-preview/dashboard-asf-identity-demo.png`. Bot и ASF не запускались; установленное приложение после smoke-check не оставлено работать. Откат — вернуть резервную папку установки и при необходимости резерв ярлыка.

## 2026-12-06 — установка Dashboard с ручной проверкой ASF

После merge PR #406 приложение Windows собрано через `scripts/build_windows_app.ps1`, прошло `--smoke-check` и установлено для текущего пользователя через `scripts/install_windows_app.ps1`. Установленный EXE: `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe`, SHA-256 `BBF7FD960690AE50060B454671BBBE0FC7C455B100F719C405A3F6BFBF36BA25`. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-172120-d2820404`; ярлык «Steam Cart Manager — демо» указывает на новую сборку с пустой строкой аргументов. Chromium проверил список профилей и ручной identity check исключительно на synthetic demo; скриншот `artifacts/dashboard-preview/dashboard-asf-identity-demo.png`. Bot и ASF не запускались, установленное приложение после smoke-check не оставлено работать. Откат — вернуть резервную папку установки и при необходимости резерв ярлыка.

## 2026-12-06 — адаптация панели к минимальному размеру Windows-окна

Устранено горизонтальное переполнение шапки на минимальной ширине нативного окна 960 px: бренд и действия верхней панели переходят на отдельные строки, а блоки главного обзора располагаются в одну колонку до 1150 px. Проверены отсутствие переполнения и достаточная ширина карточек сервисов при 960, 1150, 1280, 1350, 1366 и 1440 px в Chromium; профиль `tests/test_dashboard_browser.py` — **13 passed**. Скриншот минимального окна: `artifacts/dashboard-preview/dashboard-minimum-window.png`. Windows-приложение пересобрано; сборка прошла `--smoke-check`, установлена с резервированием предыдущей версии. Установленный EXE: `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe`, SHA-256 `667BF9549AAE9A500D902535AACF2B56B27AD9535FB51674299911AFEF492C89`. Ярлык `C:\Users\Koka7\OneDrive\Desktop\Steam Cart Manager — демо.lnk` указывает на этот EXE без аргументов. Резерв: `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-163042-4a43d4e5`. После проверки процесс приложения не оставлен запущенным. Изменён только CSS и браузерная регрессия; backend, торговая логика и настройки не менялись, бот, ASF и реальные операции не запускались. Откат — вернуть резерв установки или revert кода, теста и документации.

## 2026-12-06 — верхняя панель Steam Cart Manager

Обновлена оболочка существующего read-only Dashboard: в верхней панели теперь есть название и версия 3.0, демонстрационный режим, состояние последнего снимка, кнопка обновления, свёрнутая форма локального токена и центр уведомлений. Уведомления формируются только из уже загруженных предупреждений локального снимка; исторические события не выдумываются. Неподтверждённый токен раскрывает форму повторного ввода. На мобильной ширине действия переносятся на несколько строк без общего переполнения страницы.

Проверки `tests/test_dashboard_browser.py`: **12 passed** на Python 3.12, включая Chromium desktop/mobile, snapshot, уведомления, ввод токена, ошибки API и переполнение. Дополнительный профиль `tests/test_desktop_app.py tests/test_run_dashboard.py tests/test_dashboard_demo.py tests/test_dashboard_local.py tests/test_web_dashboard_status.py`: **106 passed**. Windows-приложение собрано, установленный EXE прошёл `--smoke-check`; SHA-256 `189D0ACBB7D54D1CFD7E86DF7215CD51618743567E975D2B12477651AB399964`. Ярлык `C:\Users\Koka7\OneDrive\Desktop\Steam Cart Manager — демо.lnk` проверен: он указывает на установленный EXE без аргументов. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-160731-7b90e3ec`. Скриншоты: `artifacts/dashboard-preview/dashboard-desktop.png`, `dashboard-mobile-viewport.png`, `dashboard-mobile.png`. Откат кода — revert этого изменения UI и связанных тестов; откат установленной версии — вернуть сохранённую резервную копию. Торговая логика и API не менялись; бот, ASF и реальные операции не запускались. Следующий шаг P0 — продолжить визуальную доработку, используя референсы BotForge, когда они будут приложены.

## 2026-12-06 — результат проверки полного набора ASF-плагинов

Изолированный профиль с ASFEnhance 3.0.0.4, установленной ASFFreeGames 1.9.0.0 и ASFAchievementManager 1.1.0.0 остановился на `InitPlugins()` с `TypeLoadException` по ASFFreeGames. Отдельный профиль без FreeGames, но с AchievementManager тоже упал до `RegisterBots()`. Официальная DLL ASFFreeGames 1.9.0 совпадает с локальной по SHA-256; официальный релиз v1.11.0/V7-пакет не подтверждён. Пробная сборка исходников в `%TEMP%` зависла без DLL, попытка прекращена. Все тесты были без аккаунтов/IPC, процессы остановлены; установленные ASF, плагины, настройки и автозапуск не изменялись. Риск: на данный момент нет подтверждённого рабочего полного набора для ASF 7.0.1.0. Откат не нужен — изменена только документация; дальнейший шаг — найти официальный совместимый релиз и повторить isolated smoke.

## 2026-12-06 — smoke ASFEnhance 3.0.0.4 в отдельном профиле

Проверен официальный архив 3.0.0.4: SHA-256 `8c128f84088cf053be744b5964fa749082eb0c25f7e69d566ae38015b209a37b`; лицензия исходников — AGPL-3.0. Единственная DLL версии 3.0.0.4 (`96C3AA6EB8958AFAF766E147147F4A67DDE89E2EE924117499E701FD2DF68CB3`) в отдельной `%TEMP%` копии ASF 7.0.1.0/.NET 11 успешно прошла `InitPlugins()` и ASF дошла до `RegisterBots()` без ботов; `TypeLoadException` не обнаружена. `IPC=false`, `AutoRestart=false`, `UpdatePeriod=0`, конфиги Steam отсутствовали; фоновый процесс остановлен через 55 секунд. Проверена только загрузка ASFEnhance, его функции и полный набор плагинов не проверялись. Релиз заявляет ASF 7.0.0.x, поэтому полная поддержка 7.0.1.0 не подтверждена. Первый ошибочно направленный запуск создал известные тестовые файлы в профиле Windows; они точечно удалены, а корректная проверка повторена в отдельном `%TEMP%`. Рабочая ASF, DLL, конфигурация, авторизация и автозапуск не менялись.

## 2026-12-06 — изолированно подтверждена несовместимость ASFEnhance 2.3.15.2

На дату этой первичной проверки тестировались ASFEnhance 2.3.15.2 и 3.0.0.4 по отдельности; полный набор тогда не проверялся. Позднейшие результаты полного изолированного прогона и ошибки AchievementManager зафиксированы в записи выше. Установленные ASF, плагины, auth и автозапуск не менялись; процессы ASF и Steam Cart Manager остановлены.

## 2026-12-06 — установленная демо-панель после PR #399

После merge PR #399 (`4583cbf13ffd30b0de72e3c9ee5d7bd17857e587`) собрана и установлена Windows demo-панель с ручной проверкой статуса ASF. EXE: `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe`, SHA256 `1C1807F6CAF929E59FF961A9133CD0F9077BD8C5835D5CACA12341F3A99FDFD4`. Запуск: `& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe"`. Установленный EXE прошёл `--smoke-check` с кодом 0. Ярлык `C:\Users\Koka7\OneDrive\Desktop\Steam Cart Manager — демо.lnk` указывает на этот EXE без аргументов. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-142517-689e6bbb`. Скриншот страницы профилей и новой кнопки: `%LOCALAPPDATA%\Temp\steam-cart-asf-status-demo.png`; Chromium проверил только синтетический demo. Окно после теста закрыто; ASF, бот и реальные операции не запускались. Для отката восстановить указанный backup-каталог штатной установкой/восстановлением; резерв не удалён.

## 2026-12-06 — обновить установленное Windows demo после ASF inventory

После merge PR #397 (`9b4d52520253b3c3338e188e23335301be79fed0`) повторно собрана и установлена нативная demo-панель. Установленный EXE: `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe`, SHA256 `20B322AC119608842AF88C6CC629E7029ADFBCA59E5D2C682D9E6C9287F98909`. Запуск: `& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe"`. Smoke-check установленной копии вернул код 0 через `Start-Process -Wait -PassThru`; ярлык `C:\Users\Koka7\OneDrive\Desktop\Steam Cart Manager — демо.lnk` указывает на этот EXE без аргументов. Предыдущая сборка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-135511-0a25a516`. Chromium открыл synthetic demo и проверил ручной снимок профиля; изображение: `%LOCALAPPDATA%\Temp\steamcart-asf-inventory-demo.png`. Окно после проверки закрыто, ASF и бот не запущены. Rollback: вернуть резервный каталог на место через штатную установку/восстановление; резерв не удалять. Риск: реальный IPC ASF не проверялся; результаты доступны только после явного запроса и identity binding остаётся неподтверждённым. Следующий шаг — продолжить ASF account UX без изменения credentials или live trade actions.

## 2026-12-06 — главная страница обзора магазина

Статичная домашняя страница заменена обзором из подтверждённых локальных снимков: выручка/прибыль из `/api/finance`, очередь ручной проверки Playerok и общий доступный склад из `/api/status`, статусы компонентов и последние заказы. Все статусы явно помечены как снимки; временных графиков нет, пока API не предоставляет историю. Демонстрационный статус склада теперь согласован с синтетическими остатками. Desktop/mobile браузерные проверки и связанные demo/API/local тесты: **97 passed** (`py -3.12 -m pytest -q tests/test_dashboard_browser.py tests/test_dashboard_demo.py tests/test_web_dashboard_status.py tests/test_dashboard_local.py`); `tests/test_desktop_app.py` — **5 passed**, `py_compile`, `git diff --check`, Windows build и EXE `--smoke-check` прошли. GitHub Actions PR #395 для коммита `992e373` прошли: Python 3.11/3.12, Chromium Dashboard, Windows build, CodeQL, PowerShell, Dependency Review, Playerok smoke. PR #395 объединён с `main` коммитом `63a1cb5fa926c87a3644cb584ff97456d668d543`; post-merge проверки `main` при фиксации статуса ещё выполнялись. Сборка установлена в `%LOCALAPPDATA%\Programs\SteamCartManager`; SHA256 EXE: `62AAF4072DDC2738EA7BBF8906D1D22FC4AA52DD4CE6F2D38CE5ECED979EE493`. Ярлык рабочего стола проверен; установщик очищает старые аргументы Python при замене ярлыка. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-131211-37d87c5c`; более ранняя копия — `.backup-20261206-131107-7060ca21`. Скриншоты изолированного Chromium: `%TEMP%\pytest-of-Koka7\pytest-3043\test_demo_home_overview_uses_c0\dashboard-home-overview.png` и `dashboard-home-overview-mobile.png`. Приложение и бот/ASF закрыты; реальные торговые операции не запускались.

## 2026-12-06 — список локальных профилей Steam в Dashboard

В отдельном разделе «Профили Steam» отображаются имя, SteamID64 и имя профиля ASF из `steam_accounts.json`. Локальная панель использует существующий валидатор и только читает файл по запросу; demo использует синтетические `DEMO-STEAM-*` записи. Endpoint требует Bearer-токен, не принимает query-параметры, ограничивает выдачу 100 профилями и возвращает только allowlist-поля. UI прямо сообщает, что связь с Steam/ASF не проверялась; ASF IPC, Steam-сессии, бот и торговые действия не запускались. Связанный профиль Dashboard/API/local/demo/browser: **96 passed**; `py_compile` и `git diff --check` прошли. GitHub Actions для кода `59d2992` прошёл: Python 3.11/3.12, Chromium Dashboard, Windows build, CodeQL, PowerShell, Dependency Review и Playerok SDK smoke; Draft PR [#395](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/395). Обновлённая Windows demo-сборка прошла `scripts/build_windows_app.ps1` и установленный EXE smoke-check; установлена в `%LOCALAPPDATA%\Programs\SteamCartManager`. SHA256 сборки и установленного EXE совпали (`C5372A2FCFE1C9DA34E8DF78B80E4AB86AA5D4E8E2976BDE95ACED3B7304337B`), ярлык рабочего стола проверен, приложение сейчас закрыто. Предыдущая сборка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-124250-b5dc895f`. Запуск: `& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe"`. Откат установленной копии: закрыть приложение, переименовать новую папку `SteamCartManager`, затем вернуть папку `.backup-20261206-124250-b5dc895f` к имени `SteamCartManager`. Откат кода — удалить endpoint `/api/steam/accounts`, callback в `bot.py`, `dashboard_local.py` и `dashboard_demo.py`, страницу/JS и тесты; локальная Steam-конфигурация не изменялась.

## 2026-12-06 — нативная Windows-сборка Dashboard

Добавлены `desktop_app.py`, сборочные/установочные сценарии и оригинальная иконка приложения. Windows-сборка открывает изолированное демо в pywebview/WebView2; опциональный локальный режим ограничен read-only данными. Окно изменяемого размера запоминается, диагностический журнал ротируется, а loopback-сервер закрывается после выхода. Проверены сборка PyInstaller, EXE `--smoke-check`, реальный запуск и просмотр нативного окна, раздел «Заказы» с синтетическими FunPay/Playerok записями и завершение процесса после закрытия окна. Установлено в `%LOCALAPPDATA%\Programs\SteamCartManager`; ярлык рабочего стола проверен. Целевой профиль — **5 passed**, связанные Dashboard/launcher проверки — **11 passed**; desktop `pip-audit` и Windows CI-сборка прошли локально/на первом GitHub CI запуске. PR [#393](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/393) открыт как Draft. Первый общий CI запуск отклонил скриншот из-за срабатывания секрет-сканера на снимке с маскированным полем токена; снимок удалён из Git и сохранён локально. Полный PR CI после этого исправления ещё выполняется. Автовыдача, бот, ASF и торговые операции не запускались.

## 2026-12-06 — остановка demo-сервера после закрытия окна Dashboard

Launcher `--app-window` открывает Edge с отдельным временным профилем, ждёт завершения процесса окна и затем закрывает локальный HTTP-сервер и временный профиль. Это предотвращает повторное использование существующего Edge-процесса и оставшийся сервер после закрытия приложения. Если Edge недоступен, fallback в обычный браузер сохраняет ручную остановку через `Ctrl+C`. `tests/test_run_dashboard.py` — **5 passed**; связанный локальный профиль Dashboard — **95 passed**. PR [#391](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/391) объединён коммитом `a4a902586f752787fde29ee678f0efbbc973101a`; PR и post-merge проверки Python 3.11/3.12, Chromium, PowerShell, Playerok smoke, Dependency Review и CodeQL прошли (Actions `47605759740`, `47605759703`, `47605759704`, `47606036527`, `47606036636`). Реальные данные, бот, ASF и торговые операции не запускались.

## 2026-12-06 — app-окно Dashboard для Windows

Добавлен необязательный `--app-window` launcher-флаг: он открывает панель через установленный Microsoft Edge как отдельное app-окно с гостевым профилем; если Edge недоступен, используется браузер по умолчанию. Обычный launcher не изменён. Связанный профиль browser/API/launcher — **95 passed**; Edge process и сервер проверялись через безопасные тестовые подмены. Сам Edge app UI в этом подэтапе отдельно не запускался. Все PR проверки для [#390](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/390) прошли: Python 3.11/3.12, Chromium, CodeQL, PowerShell, Playerok smoke и Dependency Review. Ярлык «Steam Cart Manager — демо» переключён на `--app-window`, использует только синтетический demo и эту рабочую копию. Сервер не оставлен работающим.

## 2026-12-06 — новая оболочка Web Dashboard

Frontend получил графитовую тему с оранжевым акцентом и переключатель светлой темы, сгруппированную боковую навигацию, отдельное отображение страниц и верхнюю панель с режимом работы. Выбор страницы, тема и свёрнутое меню хранятся локально в браузере; токен не сохраняется в `localStorage`. Существующие read-only API и DOM-обработчики сохранены. Demo использует синтетические данные. Браузерный профиль `tests/test_dashboard_browser.py` и связанные API/launcher-проверки — **93 passed**; включены проверки 1920×1080, 2560×1440, мобильной ширины, страниц, темы и состояния меню. Штатная команда `py -3.12 -u run_dashboard.py --demo --port 0` запущена, HTTP вернул **200**, процесс остановлен. Ярлык «Steam Cart Manager — демо» указывает на эту копию и изолированный demo-режим. Скриншоты — `artifacts/dashboard-preview/`. Production, бот, ASF и торговые операции не запускались.

## 2026-12-06 — учитывать прямое добавление единиц в историю склада

После слияния истории склада уточнён allowlist: событие `inventory_units_added` теперь отображается с ID товара из `order_id` только при `order_platform='inventory'`. Проверено через настоящую операцию SQLite store; ID единицы остаётся скрытым. Связанный профиль Dashboard и read model — **116 passed**. Откат — убрать действие и условное сопоставление из `прочитать_историю_операций_склада()` и тест.

## 2026-12-06 — read-only история складских операций в Web Dashboard

В складской раздел добавлена таблица последних событий из `audit_log`: поступление, резервирование/освобождение и исходы выдачи. SQLite открывается только для чтения; вывод ограничен 100 событиями и закрытым списком полей. `details_json`, ID заказов/резервов и ID единиц не передаются. Локальная панель подключает read model, demo показывает отдельную синтетическую запись. Браузерная проверка demo прошла; полный Python 3.12 набор — **2804 passed, 3 skipped**. Бот, ASF, внешние API и торговые операции не запускались. Откат — удалить endpoint `/api/inventory/history`, reader и его подключение в `web_dashboard.py`, `dashboard_local.py`, `dashboard_demo.py`, затем убрать тесты и этот пункт.

## 2026-12-06 — восстановить архив, снятый во время незавершённой выдачи

Новый fake-сценарий аварийно останавливает адаптер после сохранения `sending`, архивирует runtime SQLite, восстанавливает её в новый каталог и запускает recovery. Восстановление переводит attempt в `unknown`, заказ — в `ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА`, резерв и единицу — в ручную проверку; adapter повторно не вызывается. Целевой профиль `tests/test_runtime_backup.py` — **23 passed**; полный Python 3.12 набор — **2791 passed, 3 skipped**. Только fake/временные данные.

## 2026-12-06 — неизвестная выдача остаётся quarantined после backup restore

Сквозной fake-сценарий создаёт encrypted backup после результата `unknown`, восстанавливает его и replay-ит то же событие. После восстановления заказ остаётся `ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА`, резерв — `manual_review`, единица недоступна к повторному выбору, вызова адаптера второй раз нет. `tests/test_runtime_backup.py` — **22 passed**; полный Python 3.12 набор — **2790 passed, 3 skipped**. Только fake/временная SQLite.

## 2026-12-06 — восстановление fake-магазина из encrypted backup

Добавлены сквозные проверки подтверждённой и неизвестной выдачи через encrypted backup restore. Подтверждённая попытка остаётся завершённой, неизвестная остаётся quarantined; оба replay не вызывают адаптер второй раз. `tests/test_runtime_backup.py` — **22 passed**; полный Python 3.12 — **2790 passed, 3 skipped**. Только fake/временная SQLite.

## 2026-12-06 — on-demand read-only GET ASF Inventory

В `steam_asf.получить_инвентарь_asf` добавлен явно вызываемый GET для ASF 7.0.1.0, который использует parser fixture из PR #380 и не вызывает торговые команды. Endpoint должен безопасно завершаться `/Api/Command`; query/небезопасный HTTP отклоняются, редиректы не следуются, принимаются только 2xx, токен передаётся только в `Authentication`, ошибки не раскрывают body. Runtime call sites не добавлялись. Mock-профиль ASF client + parser + Steam inventory/account reader — **79 passed**; полная Python 3.12 регрессия после исправления deployment manifest — **2788 passed, 3 skipped**. Обновлятор включает новый parser в список deployable application files. Код проверялся только на fake HTTP.
## 2026-12-06 — ASF Inventory fixture parser

Добавлен чистый `parse_asf_inventory_response` для зафиксированного ASF 7.0.1.0 DTO. Он валидирует оболочку, ровно один выбранный ASF bot, Steam Community context `753/6` и shape полей, затем отдаёт только allowlist данных в существующий Steam inventory page контракт. `null` в `Assets`/`Descriptions`, неверный bot или неподдерживаемая структура завершаются fail-closed. ASF DTO не содержит SteamID64, поэтому принадлежность bot конкретному Steam account не выводится. Профиль parser + существующие account inventory tests — **62 passed**; полная Python 3.12 регрессия — **2780 passed, 3 skipped** за 173.94 секунды; compileall, целевой pyflakes и `git diff --check` прошли. Источник проверки — synthetic fixture; live ASF IPC, Steam runtime, бот и Trade Offers не запускались. Откат — удалить parser, fixture, тесты и эту запись.

## Фактический статус на 2026-12-06

PR #378 «Объединить заказы SQLite, FunPay и Playerok в Web Dashboard» слит в `main` коммитом `6b07fd8b9eedf8175e62d8b749de7e50c9c15cb4`. Все PR checks прошли; post-merge Python checks run [47552130721](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47552130721) и CodeQL run [47552130714](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47552130714) также завершились успешно. Локальная Chromium-проверка деморежима — **5 passed**; Desktop/Mobile снимки просмотрены и сохранены вне репозитория в `C:\Users\Koka7\.codex\visualizations\2026\12\06\steam-dashboard`. Проверенный запуск: `py -3.12 -u run_dashboard.py --demo --port 0`; временный сервер остановлен после проверки. Ярлыки рабочего стола продолжают запускать проверенную рабочую копию Dashboard. Бот, ASF, площадки, внешние API и торговые операции не запускались.

## Срез до слияния PR #378 на 2026-12-06

В той же ветке добавлено поле «Причина / пояснение» в таблицу заказов. Для FunPay оно отображает только заранее известные коды `manual_review_reason` и только пока заказ находится в состоянии проверки; устаревший код после завершения заказа игнорируется. Для Playerok причины подтверждаются сохранёнными конфликтами и статусами. Поиск учитывает поле; raw-коды и свободный текст не выдаются. Регрессионный тест устаревшей причины сначала воспроизвёл дефект, затем прошёл после исправления. Полная регрессия после исправления — **2764 passed, 3 skipped**; compileall, pyflakes и `git diff --check` прошли. GitHub CI для `7edac01` прошёл: Python 3.11/3.12, Dashboard Chromium desktop/mobile, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. [Python checks](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47549353078), [CodeQL](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47549353170), [Dependency Review](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47549353049). Скриншоты Desktop/Mobile и таблицы с причинами: `C:\Users\Koka7\AppData\Local\Temp\steam-cart-dashboard-order-reasons-20261206`. Бот и ASF не запускались.

В Draft PR #378 добавлена read-only история операций для точного заказа: API и UI показывают до 50 безопасных русских типов событий и времён из SQLite audit log. Чувствительные детали аудита не выбираются. Desktop/Mobile демо снимки просмотрены; полная регрессия Python 3.12 — **2757 passed, 3 skipped**, после последней правки браузерный профиль — **5 passed**. Коммит `4440df8` отправлен в GitHub; независимое ревью дельты не выявило блокирующих проблем. GitHub Actions для этого SHA завершились успешно: Python checks 3.11/3.12, Dashboard Chromium desktop/mobile, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. [CI run](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47545630043), [CodeQL](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47545630003), [Dependency Review](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47545630007). PR #378 обновлён и остаётся Draft; в main не объединялся. История не меняет данные. Бот, ASF и торговые операции не запускались.

Откат: revert отдельного коммита с историей заказа; удаляются endpoint, read model callback, UI-кнопка и соответствующие тесты/описания. Существующие заказы, SQLite и legacy ledgers не мигрируются.

## Предыдущий срез на 2026-12-05

Текущая рабочая ветка `codex/dashboard-unified-orders` добавляет единый read-only список заказов Web Dashboard: только точные строки площадки и ID связывают снимки SQLite с локальными журналами FunPay/Playerok; расхождения переводятся на ручную проверку. Фильтры применяются после объединения. Локальный API и браузерный UI покрыты; в Chromium просмотрены Desktop/Mobile снимки из `C:\Users\Koka7\AppData\Local\Temp\steam-cart-dashboard-unified-orders-final-20261205`. Целевой профиль — **172 passed**, полный Python 3.12 набор — **2750 passed, 3 skipped** за 164 секунды; compileall, pyflakes, манифест Windows updater и `git diff --check` прошли. Ветка отправлена в GitHub; Draft PR #378 создан. GitHub Actions для SHA `46fb369bc2d0c081c20608bb78bbc5b7755d21b1` прошли: Python 3.11/3.12, Dashboard Chromium desktop/mobile, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. [CI run](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47543184280); браузерные скриншоты доступны в artifact `dashboard-screenshots` до 2026-12-19. Откат — revert PR-коммита и удалить read model, UI-поля, provider hookup, updater manifest entry и тесты; ledgers и SQLite при этом не менялись. Бот, ASF, внешние API и торговые операции не запускались.

PR #376 добавил подсветку активного раздела Web Dashboard и объединён в `main` коммитом `ce8aa40df39682ac60be6302defd983ca43fa309`. `aria-current="location"` следует за кликом и прокруткой; браузер проверяет ровно один активный пункт. Фокусный профиль Dashboard — **86 passed**, отдельный браузерный профиль — **5 passed**; скриншоты Desktop/Mobile просмотрены. Post-merge Python 3.11/3.12, Dashboard browser, PowerShell, Playerok SDK smoke и CodeQL прошли. Изменён только клиентский интерфейс; API, бот, ASF и торговые операции не запускались.

PR #374 добавил в локальную панель свежесть `bot_heartbeat.json` из выбранного каталога данных и объединён в `main` коммитом `c7dac828c9ac050e52bc87c864fffd4222959a54`. Статус описывает только heartbeat процесса; Telegram и площадки не проверяются, процесс не запускается и не перезапускается. Профиль локального состояния — **107 passed**, браузерный — **4 passed**; `py_compile`, pyflakes и `git diff --check` прошли. На merge-коммите успешно завершились Python 3.11/3.12, браузер, PowerShell, Playerok SDK smoke и CodeQL.

PR #371 подключил существующую read-only сводку `.scbkp` к локальному Web Dashboard через явно заданный `CARDBOT_BACKUP_DIR` и объединён в `main` коммитом `508706a0ad48084b6695ecd24c72d2769d1b6b42`. Локально профиль состояния прошёл: **103 passed**, браузерный профиль: **4 passed**; `py_compile`, pyflakes и `git diff --check` прошли. На merge-коммите успешно завершились post-merge Python 3.11/3.12, браузер, PowerShell, Playerok SDK smoke и CodeQL. Панель показывает только время файла и помечает содержимое непроверенным; бот, ASF и создание/восстановление архивов не запускались.

Последний функциональный merge в `main` — PR #376, коммит `ce8aa40df39682ac60be6302defd983ca43fa309`. PR #374 отображает свежесть heartbeat, PR #371 подключил read-only сводку резервной копии. PR #368 добавил read-only настройки Web Dashboard, PR #362 — автозагрузку синтетических данных в изолированном demo, а PR #364 уточнил версии ASF V7.

Web Dashboard запускается отдельно от бота. Для демонстрации используется `py -3.12 -u run_dashboard.py --demo --port 0`; деморежим не читает данные магазина и не подключается к внешним площадкам. Локальный режим сохраняет авторизацию и read-only доступ к настроенным локальным источникам. Недавняя визуальная проверка прошла в Chromium на настольном и мобильном размерах; после проверки сервер остановлен.

PR #368 добавляет ссылки «Система», «Аналитика» и «Настройки», а GET /api/settings отдаёт только безопасный allowlist режима и выключенных действий. Путь C:\CardBot, токен и конфигурационные значения не раскрываются; настройки нельзя изменять из панели. Профиль — 84 passed, проверка неверного режима — 1 passed, полная регрессия — 2739 passed и 3 skipped; GitHub checks Python 3.11/3.12, браузер, PowerShell, Playerok SDK, CodeQL и Dependency Review прошли. Bot/ASF и внешние операции не запускались.

Реальная торговля по-прежнему **NO-GO**. Не включены auto-delivery и live-маршрутизация. Открытые условия остаются в [#133 FunPay order-to-lot identity](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/133), [#82 Playerok operational-интеграция](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/82), [#62 Steam/ASF runtime и подтверждение получателя](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/62) и [#300 deployment keyring / LittleFox multi-unit](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/300). #133 зависит от подтверждённой идентичности лота; #300 — от целевого deployment и доказанного формата отдельных единиц. Не обходить эти gates предположениями или реальными операциями.

Зафиксированное здесь состояние относится к текущему SHA и заменяет более старые формулировки ниже, где `main` ещё указан как `7434f33` или «не изменялась». Подробности исторических проверок остаются в последующих записях.

## 2026-12-05 — фактический статус интеграционного PR #132

PR #132 «Добавить общие контракты торгового ядра» объединён в `main` 2026-12-04 коммитом `405b60290f863913545a59087905fa02d199efd1`. Текущий `main` на момент записи — `7434f33b844e5ffdac83e04234e1477ddfe1f42a`; GitHub API и локальная ancestry-проверка подтверждают, что merge-коммит входит в эту историю. Post-merge Python checks `47364323769` и CodeQL `47364323619` завершились успешно.

Merge перенёс в `main` общий контракт торгового ядра, изолированное SQLite-хранилище, fake-магазин, Playerok/Steam safeguards, migration preflight, Supplier/Plugin SDK и read-only Dashboard согласно составу PR. Это не означает готовность к реальной торговле: production cutover и подключение ядра к live обработчикам остаются выключены; FunPay order-to-lot identity, исторический Steam recipient mismatch и условия поставщиков остаются отдельными gates. Реальные продажи, закупки, выдача и Trade Offers не выполнялись.

Эта запись уточняет исторические срезы за 2026-12-01 ниже. Изменение только документальное; доказательство — метаданные merge PR #132, ancestry и успешные post-merge workflows. Откат — удалить эту запись.

## 2026-12-05 — отдельные разделы FunPay, Playerok и Steam Web Dashboard

Навигация панели теперь открывает отдельные карточки FunPay, Playerok и Steam. Рендер берёт последний общий `/api/status`, показывает только подтверждённые счётчики и сохраняет неизвестное состояние при отсутствующем компоненте. Подробности и счётчики вставляются как текст. Браузерный Desktop/Mobile профиль `tests/test_dashboard_browser.py tests/test_web_dashboard_status.py tests/test_dashboard_demo.py` — **80 passed**; снимки просмотрены; `git diff --check` прошёл. PR #355 объединён в `main` коммитом `e67a283aa19ed16b6c2cbaef60abf32006bfbe04`. На PR прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, Chromium, CodeQL и Dependency Review; post-merge Python checks `47504492810` и CodeQL `47504492771` тоже прошли. Откат — revert merge commit и убрать три ссылки, карточки и рендер снимка вместе с соответствующими browser assertions. Сеть, заказные/финансовые операции, bot runtime, Steam и ASF не запускались.

## 2026-12-05 — диаграмма прибыли по площадкам Web Dashboard

Финансовый раздел показывает горизонтальную read-only SVG-диаграмму из уже загруженного API-агрегата `группы.площадки`; расчёты, API и таблицы не менялись. Поддержаны положительная, нулевая и отрицательная прибыль, пустой отчёт, до 10 площадок и fail-closed обработка переполняющих диапазон значений. Тесты `tests/test_dashboard_browser.py tests/test_web_dashboard_status.py tests/test_dashboard_demo.py` — **79 passed**; Desktop и Mobile скриншоты просмотрены; `git diff --check` прошёл. PR #353 объединён в `main` коммитом `a4516f2a534f9183a8ca4d4f77dc6df4ae0b583c`; на PR прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, Chromium browser, CodeQL и Dependency Review; post-merge Python checks `47502098266` и CodeQL `47502098277` тоже прошли. Откат — revert merge commit и удалить renderer, разметку и стили диаграммы вместе с browser assertions. Проверялся только изолированный синтетический demo; бот, ASF, реальные данные и торговые операции не запускались.

## 2026-12-05 — согласовать инструкции запуска Web Dashboard

README и руководство по развёртыванию теперь описывают фактические read-only разделы панели и команду изолированного демозапуска на свободном loopback-порту. `docs/MANAGER_DEMO.md` уточняет, что выбранные адрес и токен печатаются после выбора порта. Изменён только текст документации; тесты приложения не запускались, так как поведение не менялось. Визуальная проверка текущей версии браузера остаётся невыполненной. Откат — вернуть затронутые абзацы в README, руководстве демо и инструкции развёртывания; runtime и данные магазина не затронуты.

## 2026-12-05 — оформить интерфейс Web Dashboard

Обновлён встроенный CSS: тёмная палитра с общими токенами, боковая навигация, контрастные карточки и таблицы, заметный клавиатурный фокус и мобильная прокрутка меню. Функции и API не менялись. `tests/test_web_dashboard_status.py` — **76 passed**; `git diff --check` прошёл, баланс CSS-блоков проверен. Скриншот и визуальная проверка браузером не выполнены, поэтому точная компоновка в реальном браузере остаётся непроверенной. Откат — вернуть CSS-блок `web_dashboard.py` к родительскому коммиту; рабочие данные и торговые операции не затронуты.

## 2026-12-05 — поиск и страницы финансовых групп Web Dashboard

Финансовая сводка теперь отдаёт до 100 агрегированных групп по товарам, площадкам и поставщикам; каждая таблица позволяет искать по названию и листать по 10 строк. Если данных больше лимита, интерфейс сообщает, что поиск ограничен первыми 100 группами. Целевой профиль `tests/test_financial_preview.py tests/test_web_dashboard_status.py` — **100 passed**; полная регрессия — **2726 passed, 3 skipped**; `node --check`, pyflakes, compileall и `git diff --check` прошли. Снимки остаются read-only и содержат агрегаты без raw order ID; реальный запуск панели и визуальная проверка не выполнялись.

## 2026-12-05 — резервный порт локальной панели

`run_dashboard.py` при занятом порте по умолчанию 8765 повторяет запуск на назначенном ОС временном порте для demo и local режимов. Явно заданный пользователем порт не переназначается; прочие ошибки запуска остаются ошибками. Регрессия сначала воспроизвела конфликт порта для обоих режимов, затем профиль `tests/test_run_dashboard.py tests/test_dashboard_demo.py tests/test_dashboard_local.py` прошёл (**5 passed**). Полный набор: **2725 passed, 3 skipped**; pyflakes, compileall и `git diff --check` прошли. Ярлыки рабочего стола настроены на свободный порт (`--port 0`). При проверке существующий demo-процесс на loopback не запускался и не останавливался; ручной запуск новой версии в браузере не выполнялся.

## 2026-12-05 — обновить согласованные зависимости

`requirements-lock.txt` обновлён до `coverage==7.18.0`, `curl_cffi==0.17.0` и `setuptools==84.2.1`. На PR #342 прошли Python checks 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. `git diff --check` прошёл. Изменение не запускает runtime и не меняет рабочие данные. Откатить можно возвратом трёх фиксаций к значениям из родительского коммита.

## 2026-12-05 — обновить Node.js 24 GitHub Actions

Workflow используют major v7 checkout, setup-python и upload-artifact; контракт `tests/test_github_action_runtime_contract.py` допускает версии не ниже минимально поддерживаемых и отвергает смешение с устаревшими major. Фокусный профиль — **2 passed**, `git diff --check` прошёл. Полная Python 3.12 регрессия — **2706 passed, 3 skipped** за 160,43 с; GitHub CI проверит ветку в PR. Runtime магазина, бот, ASF и production-настройки не затрагивались.

## 2026-12-05 — согласовать версии Pydantic

В `requirements-lock.txt` установлена совместимая пара `pydantic==2.14.4` и `pydantic_core==2.50.5`. GitHub checks PR #343 завершены успешно для Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review; локальный `git diff --check` прошёл. Исходные PR #330/#331 отдельно тесты не прошли. Runtime и рабочие данные не менялись. Откатить можно возвратом двух pins к значениям родительского коммита.

## 2026-12-05 — синхронизировать интеграционную ветку с main

Разрешены конфликты с сохранением Dashboard из `main` и новых тестов Dashboard, а также сквозного теста восстановления Supplier Vault из интеграционной ветки. Проверка объединённого дерева: `py -3.12 -m pytest -q` — **2705 passed, 3 skipped** за 161,06 с; проверки staged и unstaged diff прошли. PR #339 объединён в интеграционную ветку (`d763d68`); post-merge GitHub Actions для Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. Сверка с `main` оставила только 5 файлов Supplier Vault для отдельного продвижения. Реальные торговые компоненты не запускались. Откат — revert merge-коммита синхронизации.

## 2026-12-04 — отключить автоматический запуск ASF

`start.bat` больше не ищет и не запускает ASF и не открывает диалог выбора файла; бот запускается отдельно. ASF по-прежнему запускается владельцем вручную только при необходимости. Launcher regression RED был подтверждён двумя падениями; после исправления связанные Windows автозапуск/update-тесты — **63 passed**, `git diff --check` прошёл. В этой среде задачи `CardBot - AutoStart` и `CardBot - Watchdog` отключены; процессы бота и ASF не обнаружены. Ни бот, ни ASF, ни updater не запускались. Откат — вернуть удалённый ASF-блок в `start.bat` и прежние строки в документации. GitHub Actions для изменения запускаются после push.

## 2026-12-04 — ограничить журнал Plugin SDK

Транзакционный plugin manager оставляет последние 1000 записей аудита; при новой операции старейшая строка удаляется в той же транзакции. До изменения новая регрессия показывала 1002 строки после 1001 перехода и установки; после фикса focused профиль `tests/test_plugin_manager.py` — **14 passed**. Полный `py -3.12 -m pytest -q` — **2681 passed, 3 skipped**; compileall, целевой pyflakes и `git diff --check` прошли. GitHub CI для PR запускается после push. Старые записи сверх лимита намеренно не сохраняются; runtime и выполнение плагинов не менялись.
## 2026-12-04 — защита интеграционной ветки

Для `main` и `codex/publish-local-changes-2026-11-30` настроены обязательные PR и актуальная база, шесть CI-проверок (`tests (3.11)`, `tests (3.12)`, `powershell-syntax`, `playerok-sdk-smoke`, `CodeQL / Python`, `Проверить изменения зависимостей`), запрет force push/удаления и применение правил к администраторам; обязательные одобрения не требуются. Настройка integration подтверждена GitHub API, а проверки на merge SHA `9d62c22eaed065b85303100915df2c9c4e97afc6` завершились успешно.

## 2026-12-04 — read-only ключи Supplier Vault из Azure Key Vault

Добавлен opt-in источник на Azure Managed Identity; текущий Windows Credential Manager остаётся источником по умолчанию. Loader читает только конкретные именованные secrets, проверяет все перечисленные версии ключей и отказывает при отсутствующей версии, некорректном Base64/длине или ошибке Azure. URL ограничен публичным `*.vault.azure.net`; SDK optional и закреплён отдельным lock-файлом. Бот и импорт vault не подключены к фабрике; Azure-запросы и реальные ключи не использовались. Локально на PR #314 полный набор Python 3.12 — 2660 passed, 2 skipped; `pip-audit` для основного, Windows runtime и Azure lock-файлов прошёл без известных уязвимостей. PR проверки Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли. На merge SHA `9fb53d62ab65e7237440e08d10345738d5259a82` post-merge Python checks run [47286897226](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286897226) и CodeQL run [47286897174](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286897174) прошли. Dependency Review workflow запускается только на PR; успешная проверка до merge — run [47286403339](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286403339). Generic VPS, реальное восстановление Azure и production подключение не проверялись. Откат документационной записи — вернуть прежние формулировки; код и runtime не менялись.

## 2026-12-04 — отклонять непарные surrogate в общих marketplace ID

Общий marketplace-проектор Playerok теперь отклоняет U+D800–U+DFFF в ID заказа и товара до создания общего заказа. Четыре новых синтетических случая до изменения принимались; после — профиль `tests/test_marketplace_order_adapter.py`: **33 passed**, полная Python 3.12 регрессия: **2643 passed, 2 skipped**. Реальные площадки, бот, Steam/ASF, рабочие данные и выдача не запускались. Откат — убрать проверку диапазона surrogate и соответствующие тесты.

## 2026-12-04 — отклонять непарные surrogate в callback ID Playerok

`services/playerok_event_adapter.py` теперь отбрасывает U+D800–U+DFFF в `deal_id` и `item_id` до UTF-8-кодирования; обработчик не может аварийно завершиться на некодируемой строке. До исправления оба теста завершались `UnicodeEncodeError`; профиль нормализатора **13 passed**, полная Python 3.12 регрессия **2637 passed, 2 skipped**. GitHub Actions PR #312: Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review — **успешно** (runs `47278306306`, `47278306351`, `47278306331`). Целевые `compileall`, `pyflakes` и `git diff --check` прошли.

## 2026-12-04 — отклонять Unicode-разделители в callback ID Playerok

`services/playerok_event_adapter.py` теперь закрывает callback до помещения в inbox, если `deal_id` или `item_id` содержит C1 control либо U+2028/U+2029. До исправления шесть синтетических вариантов принимались; после — профиль нормализатора **11 passed**, полная Python 3.12 регрессия **2635 passed, 2 skipped**. GitHub Actions PR #311: Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review — **успешно** (runs `47275948252`, `47275948298`, `47275948283`). PR объединён в integration (`cb764968`); post-merge Python checks `47276815727` и CodeQL `47276815795` прошли. Целевые `compileall`, `pyflakes` и `git diff --check` прошли; внешняя площадка, runtime и выдача не использовались.

## 2026-12-04 — продолжать сверку Playerok после идентичного повтора

В `playerok_monitor.py` точное совпадение нормализованного снимка сделки на следующей странице больше не прерывает обход: сделка уже учтена и callback повторно не публикуется. Различие любого отслеживаемого поля остаётся `ConflictingDuplicateDeal`; после полного обхода уникальное число всё ещё сверяется с `total_count`. Новая регрессия проходит, профиль monitor — **67 passed**, полная Python 3.12 регрессия — **2629 passed, 2 skipped**. GitHub Actions PR #310: Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review — **успешно** (runs `47273774306`, `47273774229`, `47273774290`). PR squash-слит только в integration (`5941d4f`); post-merge Python checks `47274696631` и CodeQL `47274696652` прошли. Использовались fake-страницы и синтетические сделки. Реальный Playerok, рабочий ledger, бот, Steam/ASF и выдача не запускались.

## 2026-12-04 — проверять управляющие символы в marketplace ID

`services/marketplace_order_adapter.py` отклоняет ID заказа и продукта с C0/C1 control и Unicode-разделителями U+2028/U+2029 до создания общего заказа. RED: **6 failed** на синтетических ID; GREEN: профиль адаптера — **27 passed**, полный набор Python 3.12 — **2628 passed, 2 skipped**. Pyflakes, compileall и `git diff --check` прошли. Внешние площадки, Telegram-бот, Steam/ASF, рабочие данные и выдача не запускались. Изменение изолировано в ветке `codex/marketplace-id-controls`; `main` не менялась. Риск: остальные правила допустимых символов не менялись. Откат — revert валидатора, регрессий и документации.

## 2026-12-04 — разрешить переходы снимка в safety-состояния

Исправлена таблица переходов CAS-снимков SQLite: нетерминальные состояния могут перейти в `manual_review`, а `sending` — в `delivery_uncertain`. Неопределённость из `paid` по-прежнему отклоняется; ручная проверка и неопределённость остаются блокирующими состояниями. Точечный профиль `tests/test_sqlite_trading_store.py` — **79 passed**; полный Python 3.12 набор — **2622 passed, 2 skipped**. PR #307 объединён в integration коммитом `d8c6fe7668901bd8abf70c3ce39742a7630057bd`; pre-merge Python checks `47258098775`, CodeQL `47258098748` и Dependency Review `47258098722` прошли. Post-merge Python checks `47258465952` и CodeQL `47258465872` были пропущены защитой от повторного запуска; Dependency Review `47258465896` прошёл. Тесты используют временную SQLite; бот, площадки, ASF, склад и выдача не запускались. `main` не менялась. Откат — revert переходов, регрессий и записей документации.

## 2026-12-04 — fail-closed при конфликтующих статусах Playerok

Проекция Playerok теперь отправляет `sent`, `confirmed` и `rolled_back` на ручную проверку, если `platform_status` не совпадает с соответствующим `fulfillment_status`; конфликтующая запись больше не превращается, например, в «оплаченный» заказ. Добавлена регрессия для сочетания `paid`/`sent`. Профиль проекций — **21 passed**; полный набор Python 3.12 — **2619 passed, 2 skipped**; `git diff --check` прошёл. PR #304 объединён в integration коммитом `7c43de84af46c678652d9a6ec4899b4b6b6a0858`; post-merge Python checks run `47254973333` и CodeQL run `47254973324` прошли. Внешняя площадка, бот, реальные заказы и выдача не запускались; `main` не менялась. Откат — revert изменения кода, теста и документации.

## 2026-12-04 — проверить общий резерв склада между FunPay и Playerok

В `tests/test_exact_unit_reservations.py` добавлен конкурентный сценарий с двумя SQLite-клиентами и одной общей физической единицей: FunPay и Playerok пытаются зарезервировать её одновременно, успешно завершается только один запрос, проигравший заказ не сохраняется, площадка победителя сохраняется корректно. Профиль файла: **17 passed**; полный Python 3.12 набор: **2618 passed, 2 skipped**. Тест использует временную SQLite, не запускает бота и не вызывает API площадок, production, Steam или ASF. `docs/TESTING.md` дополнена. Откат — удалить новый тест и описание; рабочий код и данные не менялись.

## 2026-12-04 — безопасно готовить Supplier Vault к явному runtime opt-in

Добавлена `services/supplier_vault_runtime.py`: фабрика возвращает `None` без настройки или при `STEAM_CART_SUPPLIER_VAULT_ENABLED=0`, читает Windows Credential Manager только при точном значении `1`, требует существующее SQLite-ядро и явный callback авторизации, а при недоступном keyring отказывает без перехода к plaintext. Сам бот и импорт поставок пока фабрику не вызывают; переменная окружения сама по себе не подключает закупки или выдачу. Проверки `tests/test_supplier_vault_runtime.py tests/test_supplier_delivery_vault.py`: **55 passed**; `py_compile`, целевой `pyflakes` и `git diff --check` прошли. Тесты используют синтетические ключи и не обращаются к Credential Manager. PR #301 объединён только в интеграционную ветку коммитом `ed028fe69161cc3659a704e5316f302f7b455cbd`; на merge SHA Python checks run `47249873605` прошёл (Python 3.11/3.12, PowerShell и Playerok SDK smoke), CodeQL run `47249873625` и Dependency Review run `47249883563` прошли. `main` осталась на `b544c533a93beb1bd37ac918ea5878f902d05a90`. VPS/Azure keyring, независимое восстановление реальных credentials, официальный multi-unit формат LittleFox и подключение полного runtime-потока остаются в [Issue #300](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/300). Изменение не запускает бота/ASF и не меняет рабочую БД, credentials, цены или товары. Откат — удалить модуль, тест и соответствующие записи документации.

## 2026-12-04 — runtime-реестр и фоновые статусы поставщиков

Runtime принимает до 32 read-only поставщиков из `SUPPLIER_PROVIDERS_JSON`, при этом legacy `SUPPLIER_*` single-provider конфигурация сохранена. Конфликт двух способов конфигурации, повторные JSON-поля, чрезмерно вложенный или oversized JSON (свыше 16 КиБ), неподдерживаемые поля/типы, дублирующиеся отпечатки, таймаут вне 0–60 секунд, чрезмерно большой integer timeout, токены с CR/LF и интервалы вне 900–86400 секунд отклоняются безопасно. Токены не входят в `repr` и регистрируются в redactor. Telegram `/suppliers` выводит safe список; `/supplier_catalog НОМЕР` выбирает read-only каталог. Отдельные health наблюдения реестра связываются с отпечатком и идут в общий Telegram/Web snapshot.

`SupplierHealthMonitor` выключен без явно заданного интервала; при opt-in он запускается только вместе с ботом. Один probe делает HTTPS GET только первой страницы, запрещает redirects, ограничивает тело 128 КиБ и deadline пятью секундами, содержимое не сохраняет. Ручные и фоновые запросы сериализованы lock; ожидание lock можно прервать при остановке, после сигнала отмены новый GET не начинается. Бот штатно сигнализирует остановку и ждёт worker до шести секунд; ASF/бот для тестов не запускались.

Проверки после исправления расписания: профиль монитора — **4 passed**; полный Python 3.12 набор — **2606 passed, 2 skipped**. Изменение `monitor_interval_seconds` для того же поставщика применяется на следующем цикле и не ждёт дедлайн старого интервала. На кодовом SHA `c0f9475` Actions Python checks (Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke; run `47238647673`) и CodeQL (run `47238679049`) прошли. Dependency-файлы не менялись, Dependency Review отдельно не запускался. Реальные API и credentials не проверялись. Риск: включённый владельцем opt-in монитор создаёт внешнюю read-only нагрузку с заданной частотой; работоспособность конкретного endpoint проверяется только на первой странице. Откат — revert исправления расписания; интеграцию реестра, монитора, команд/status и updater entry можно откатить отдельно.

PR #299 с изменением расписания squash-слит в интеграционную ветку коммитом `bc32245`; `main` не менялась. Для этого итогового SHA GitHub Actions Python checks run `47240715153` прошёл (Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke), CodeQL runs `47240727426` и `47242029517` прошли. Повторный Python run `47242029668` выполнял те же проверки, но завис на завершении; отменён после прохождения идентичного запуска. Устаревший PR #298 закрыт: его функции уже покрыты текущей интеграционной реализацией. Dependency Review run `47242072540` прошёл; workflow на PR пропустил дублирующие проверки по своей конфигурации.

## 2026-12-04 — требование runtime ASF по сообщению владельца

Владелец сообщил, что обновлённой ASF для работы нужен .NET 11.0, и попросил не держать бота включённым постоянно — запускать только при необходимости для работы. Требование добавлено в `docs/ASF_INTEGRATION.md`; это документальная фиксация и не меняет ASF, .NET, автозапуск, bot runtime или пользовательские данные. Откат — удалить эту запись и соответствующий пункт дорожной карты.

## 2026-12-04 — раздельные наблюдения API поставщиков

`supplier_health.py` теперь может хранить результат проверки каждого из максимум 32 настроенных поставщиков в отдельном файле с именем из SHA-256 отпечатка; duplicate-конфигурации отклоняются. Отображаемые компоненты не содержат произвольные labels, а файлы не сохраняют имя поставщика, URL или секрет. Общий `собрать_снимок_магазина()` принимает список статусов, используемый Telegram/Web. Новые функции не выполняют сетевых запросов и пока не подключены к runtime: там остаётся одна env-конфигурация и нет фонового мониторинга. Проверка `py -3.12 -m pytest -q tests/test_supplier_health.py tests/test_system_status.py`: **39 passed**; `py_compile`, `pyflakes` и `git diff --check` прошли. Внешние API, бот, ASF, закупки и выдача не запускались. Откат — удалить новые функции, параметр snapshot, тесты и соответствующие записи; старый однофайловый формат не меняется.

## 2026-12-04 — CodeQL: проверка числового параметра Web Dashboard

CodeQL сообщил о потенциально дорогом regex в `/api/pricing-preview`. Источник — регулярное выражение для значения, контролируемого HTTP-запросом; прежняя проверка длины ограничивала его 64 символами, но не устраняла статическое предупреждение. Regex заменён детерминированной линейной проверкой допустимой ASCII-формы, верхний предел сохранён. Локально целевые Web Dashboard/цены — **74 passed**, полный набор Python 3.12 на актуальной интеграционной базе — **2554 passed, 2 skipped**, compileall, целевой pyflakes и `git diff --check` прошли. Исправление PR #294 включено squash-коммитом `44249e7` в интеграционную ветку; на обновлённом head PR #132 CodeQL подтвердил «No new alerts», Python checks 3.11/3.12, PowerShell, Playerok SDK smoke и Dependency Review прошли. PR #132 остаётся Draft, `main` не менялась. Откат — вернуть regex и убрать тесты валидатора. Бот, ASF, внешние API и торговые данные не запускались и не менялись.

## 2026-12-03 — межпроцессная проверка атомарного резерва

SQLite trading core проверен при одновременных попытках двух spawned Python-процессов зарезервировать последнюю единицу SKU и один и тот же комплект из пяти точных Steam asset ID. В каждой гонке только один получил резерв, повторное открытие базы подтвердило целостность. Профиль `tests/test_sqlite_trading_store.py tests/test_exact_unit_reservations.py` и тест конфликтующих площадок — **93 passed**. Код ядра и схема не менялись. Вывод ограничен локальным SQLite на проверенной файловой системе; VPS/network filesystem не сертифицированы.

## 2026-12-03 — предпросмотр сценария цены в Telegram

Добавлены `/pricing_scenario` и кнопка «💹 Сценарий цены» в разделе инструментов. Команда повторно использует `build_pricing_dashboard_snapshot()` из Web Dashboard: принимает безопасный/конкурентный режим, маржу, комиссии и предел изменения, выводит ограниченный русский отчёт и агрегированный минимум рынка со временем снимка. Доступ только администратору в личном чате. Параметры не сохраняются; каталог, audit, цены, лоты, внешний рынок и торговое ядро не изменяются. Профиль команды — **11 passed**; совместный Telegram/Web/market/pricing профиль — **113 passed**; полная Python 3.12 регрессия — **2485 passed, 2 skipped**. Compileall и `git diff --check` прошли. Целевой pyflakes для новых модулей и тестов чист; в `bot.py` остаются прежние предупреждения для `heartbeat.записать_heartbeat` и `expected_assets`. PR #272 (`55b7a06`) объединён в integration commit `a5f2765`; PR и post-merge CI прошли, `main` не изменялась. Риск: локальный снимок может устареть; результат предназначен только для ручной оценки.

## 2026-12-03 — показать сохранённые снимки рынка в Web Dashboard

Добавлены авторизованный read-only `GET /api/market` и таблица рыночной сводки на основе локального `market_history.json`. История загружается один раз, ответ содержит только ограниченные агрегаты без ID предложений и продавцов; сетевой скан не выполняется. При несовпадении валют собственная цена не сравнивается с рыночной, а противоречивая история помечается для ручной проверки. Снимки могут устареть; цены, лоты, склад и продажи не меняются. Проверки: рыночная история/агрегатор/Web Dashboard — **65 passed**; полный Python 3.12 набор — **2454 passed, 2 skipped**; compileall, целевой pyflakes и diff-check прошли. PR #269 (`521b64a`) объединён в integration squash-коммит `1630907`; PR CI и post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли (Actions `47103253945`, `47103254012`, `47103253989`, `47103739894`, `47103739734`, `47103750838`). `main` осталась на `b544c53`. Риск: локальный сохранённый снимок не подтверждает текущую цену/остаток; распознавание кода валюты не подтверждает его реестр. Откат — удалить provider, маршрут, UI и тесты; формат и рабочие данные истории не меняются.

## 2026-12-03 — предпросмотр ценообразования в Web Dashboard

Добавлены `pricing_dashboard.py` и авторизованный `GET /api/pricing-preview` с русской формой сценариев. `safe` применяет введённые маржу/комиссии и не снижает текущую цену; `competitive` рассчитывается по сохранённому минимуму только при совпадении валют и иначе останавливается. Маржа, комиссия продажи, добавочная сумма комиссии поставщика и предел изменения 0–100% проверяются до источника; значения не сохраняются и не влияют на production-настройки. Резкое изменение выше предела блокирует предложение. Ответ содержит только allowlist DTO; цены, лоты и каталог не изменяются. Целевой профиль ценообразования/Web/рынка — **99 passed**; полный набор Python 3.12 — **2474 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. Полная регрессия сначала выявила пропуск `pricing_dashboard.py` в Windows updater-манифесте; импортный контракт исправлен и повторный полный прогон успешен. PR #270 (`b5a7897`) объединён в integration commit `22a7fed`; PR и post-merge CI прошли, `main` осталась без изменений. Риски: локальные снимки могут устареть, поставочные комиссии вводятся вручную суммой, внешние тарифы не проверяются. Откат — удалить builder, маршрут, форму, manifest entry и тесты без изменения данных.

## 2026-12-03 — read-only список заказов торгового ядра в Web Dashboard

Добавлены ограниченный endpoint `GET /api/orders` и русскоязычная таблица снимков заказов. Web-панель получает данные через callback из SQLite read model в режиме `mode=ro`; отсутствие базы, неизвестная схема и ошибки чтения не трактуются как пустой список. По умолчанию возвращается до 50 записей, максимум — 100; доступны точные фильтры по площадке и состоянию. DTO не раскрывает idempotency key, резервы, выдачу или аудит. Проверки: Web Dashboard и read model — **33 passed**; полный набор Python 3.12 — **2427 passed, 2 skipped**; целевой pyflakes, compileall и `git diff --check` прошли. PR #264 объединён в integration squash-коммитом `be54fb3`; post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke и CodeQL прошли (Actions `47090726781`, `47090726672`). Dependency Review прошёл до merge. Использованы временные SQLite и fake HTTP; runtime и внешние площадки не запускались. `main` не затрагивалась. Откат — удалить endpoint/UI/provider и read model с тестами; SQLite схема не менялась.

## 2026-12-03 — исправить инструкцию подключения FunPay

`docs/CONNECT_FUNPAY_RU.md` теперь направляет передачу Golden Key в `/fp_set_key`, которая удаляет входящее сообщение до разбора и сохранения; если удалить его не удалось, ключ не сохраняется. `/fp`, `/fp status` и `/fp_status` описаны как read-only диагностика. Исправлена повторная попытка при неуспешном подключении и таблица диагностики. Production-код, ключи и внешний FunPay не затрагивались. Проверки: `tests/test_funpay_readonly_commands.py` — **67 passed**; `git diff --check` прошёл.

## 2026-12-03 — сохранять `Retry-After` LittleFox между перезапусками

LittleFox HTTP-клиент теперь соблюдает `Retry-After` ответа 429: срок ожидания хранится в durable SQLite-журнале закупок и применяется ко всем операциям с тем же API-ключом (ключ представлен в таблице только SHA-256 областью, исходный токен не сохраняется). Миграция журнала v2 → v3 сохраняет операции и добавляет таблицу ограничений частоты. Если заголовок отсутствует или некорректен, используется локальная консервативная задержка 60 секунд; обычный интервал повтора операции остаётся 5 секунд. Профиль поставщиков — **324 passed**; полная регрессия Python 3.12 — **2409 passed, 2 skipped**; `compileall` и `git diff --check` прошли. Тесты используют fake HTTP и временные базы; LittleFox API, закупки и выдача не вызывались. Ограничение: это соблюдение полученного 429, а не предиктивное enforcement квоты запросов в минуту. Откат — вернуть клиент к прежнему фиксированному интервалу и откатить миграцию только после закрытия/резервирования журнала; новая версия кода должна продолжать читать v3 до подготовленного обратного преобразования, поэтому автоматический downgrade схемы не предусмотрен.

## 2026-12-03 — убрать повторный CI интеграционной ветки

PR #260 (`91350b1`) убрал дубли push+PR для обычных рабочих веток и объединён в integration коммитом `89a51b9`; PR-проверки прошли. Post-merge запуск выявил повтор через head открытого PR #132. Исправление PR #261 (`0e57e98`) объединено коммитом `2a5f378`; post-merge Python checks `47079284461` и CodeQL `47079284370` прошли. В синхронизированном PR #132 Python jobs и CodeQL были пропущены (`47079294702`, `47079294818`), Dependency Review `47079294696` прошёл. Новый контракт `tests/test_workflow_duplicate_ci.py` проверяет guards для четырёх jobs. Локально контракт — **2 passed**, полный набор Python 3.12 — **2406 passed, 2 skipped**; PR #261 прошёл Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Откат — удалить условия `if` из четырёх jobs двух workflow и контрактный тест.

## 2026-12-03 — проверять диапазон SteamID64 в профилях

Загрузчик Steam-профилей теперь использует общий валидатор складской идентичности; 17-значное число вне диапазона личного аккаунта Steam пропускается как некорректная запись. Регрессия подтверждала, что раньше такой профиль попадал в конфигурацию. Все `tests/test_steam*.py`: **189 passed**; полный Python 3.12 набор: **2404 passed, 2 skipped**. Тест использует временный файл; настройки, сессии, сеть и Trade Offers не трогались. PR #258 (`4cfc144`) объединён в integration коммитом `ca9e08f`; PR-проверки Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review, а также post-merge Python и CodeQL прошли. Откат — убрать общий валидатор и эту регрессию.

## 2026-12-03 — отклонять неоднозначные Steam-профили

Загрузчик конфигурации теперь отклоняет повтор SteamID64 и повтор имени ASF-профиля среди корректных записей. Это не позволяет двум именам конфигурации указывать на один Steam-аккаунт или направлять разные SteamID через один ASF-бот. Проверки Steam-конфигурации/панели/маршрутизации/сессий и резерва: **39 passed**; полный Python 3.12 набор: **2403 passed, 2 skipped**. Тесты используют временный файл с фиктивными ID; рабочая конфигурация и сессии не читались и не менялись. PR #256 (`4eab995`) объединён в интеграцию коммитом `b419fa9`; post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли (Actions `47071237391`, `47071237457`, `47071237550`). Откат — удалить проверки уникальности и две регрессии.

## 2026-12-03 — закрыть FunPay mapping по текстовому кандидату

Публичный helper `mapped_sets_for_order()` ранее мог вернуть число комплектов на основании lot ID, который FunPay Cardinal вычисляет поиском описания в `order.description`. Хотя вызовов из runtime не найдено, такая поверхность противоречила fail-closed ограничению. Helper сохранён для совместимости, но теперь всегда отклоняет mapping; read-only preview остаётся визуальной подсказкой без записи состояния. Целевой профиль: **84 passed**; полная Python 3.12 регрессия: **2401 passed, 2 skipped**. PR #254 и post-merge Actions на integration commit `8552b4d` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Реальные API, заказы, резервы, товар и выдача не менялись; `main` не затрагивалась.

## GitHub Actions используют Node.js 24

Workflow-файлы используют `actions/checkout@v5`, `actions/setup-python@v6` и `actions/upload-artifact@v6`, чтобы убрать предупреждения о запуске JavaScript actions на Node.js 20. Контрактный тест проверяет, что старые major-версии checkout v4, setup-python v5 и upload-artifact v4 не возвращаются.

## 2026-12-03 — различать конфликтующие повторные сделки Playerok

Начальная read-only сверка сохраняет нормализованный снимок каждого `deal_id`. Повтор со сменой статуса, ID товара, нормализованного названия лота или chat ID теперь возвращает `ConflictingDuplicateDeal`; повтор идентичной записи всё ещё завершает сверку как неполная страница, а не пропускается, чтобы сохранить обязательную сверку числа уникальных сделок с `total_count`. Listener не запускается при обоих случаях. Playerok профиль — **134 passed**; полная Python 3.12 регрессия — **2376 passed, 2 skipped**. Compileall, pyflakes и `git diff --check` прошли. Тесты используют синтетические страницы; внешние API и сделки не вызываются. PR #242 включён в integration commit `34d17c7`; post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли.

## 2026-12-03 — проверять fake-выдачу комплекта из пяти наборов

Сквозной fake-сценарий проверяет `payment_pending` → `paid`, остановку при пустом складе, восстановление после перезапуска, подтверждённое пополнение пятью синтетическими единицами через fake decoder и encrypted vault, выдачу полного комплекта ровно один раз и защиту от повторного платежного события. Проверены целостность SQLite, отсутствие материалов в plaintext в базе магазина/журнале закупок и отсутствие содержимого в аудите. Профиль fake-магазина/SQLite: **119 passed**; полная Python 3.12 регрессия: **2372 passed, 2 skipped**. `py_compile`, целевой pyflakes и `git diff --check` прошли. PR #240 объединён в integration коммитом `16547db`; проверки PR и post-merge CI прошли на Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Использованы только временные базы, fake API и фиктивные данные; официальная LittleFox схема для quantity > 1 не задействована, реальные платежи/закупки/выдачи и `main` не затрагивались.

## 2026-12-03 — синхронизировать fake-магазин с новым Playerok recovery

Сценарий сквозной fake-оплаты перенесён с зависимого PR #226 на актуальную интеграционную ветку, уже содержащую Playerok recovery. На объединённом состоянии профиль Playerok/inbox/SQLite + fake-магазин: **249 passed**; полная регрессия Python 3.12: **2247 passed, 2 skipped**. Compileall, pyflakes и `git diff --check` прошли. GitHub Actions для объединённого head запущены после публикации. Реальные API, runtime, оплаты, закупки и выдача не использовались; `main` не изменялась.# ТЕКУЩЕЕ СОСТОЯНИЕ — Steam Cart Bot v2

## 2026-12-03 — подтверждённый контракт LittleFox `delivery_data`

Официальная OpenAPI v1.2.1 подтверждает `quantity` как integer 1–100, а `delivery_data` как непрозрачную строку или `null`; разделение результата на единицы не описано. Контракт сохранён в `tests/contracts/littlefox_delivery_contract_v1_2_1.json`, его регрессия в `tests/test_supplier_littlefox_contract.py`. Профиль contract + decoder: **9 passed**. Decoder по-прежнему блокирует `quantity > 1`; внешние запросы и закупки не выполнялись.

## Исправить имя переменной пути данных FunPay

Инструкция подключения указывает `CARDBOT_DATA_DIR`, как и runtime; тест предотвращает повторное появление ошибочного `CARD_BOT_DATA_DIR`. В архитектурной таблице рисков удалены устаревшие пункты про незакреплённые runtime-зависимости Windows и опечатку пути данных. Реализация и рабочие данные не менялись.

## 2026-12-03 — соединить fake-оплату и защищённое пополнение склада

Добавлен сквозной тест `test_paid_fake_payment_resumes_after_restart_and_encrypted_supplier_restock`: после `payment_pending` резерв и operational-заказ отсутствуют; успешная fake-оплата при пустом складе оставляет событие в durable очереди; после переоткрытия SQLite подтверждённая fake-поставка пополняет склад через decoder/vault, очередь продолжает выдачу ровно один раз, replay payment event не запускает повтор. Проверены отсутствие plaintext fake-материала в обоих SQLite-файлах и целостность базы. Профиль `tests/test_local_shop.py tests/test_fake_supplier_shop.py tests/test_sqlite_trading_store.py` — **105 passed**, актуальная полная Python 3.12 регрессия — **2247 passed, 2 skipped**. `compileall`, целевой pyflakes, `git diff --check` и проверка отслеживаемых секретов прошли. GitHub Actions для кода `507f380` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review (runs `47010335471`, `47010287188`, `143926562581`, `47010335420`). Внешняя сеть, runtime, реальные оплаты, закупки и выдача не использовались.

## 2026-12-03 — моделировать fake платежный поток в тестовом магазине

Добавлен изолированный `ЛокальныйПлатёжныйШлюз`: он генерирует синтетические события ожидания, успеха и отказа, проверяет повтор платежа по ID, сумму/валюту и взаимоисключающий terminal-исход. `payment_failed` завершает событие без operational order, резерва или выдачи; новую попытку можно завершить оплаченной. Fake-магазин профиль — **38 passed**; py_compile, pyflakes и `git diff --check` прошли. Сеть и реальные платежи не использовались. Откат — удалить fake gateway, ветку `payment_failed` и сценарии тестов.

## 2026-12-03 — быстрее осушать накопившуюся очередь Playerok

Фоновый worker теперь за один цикл может обработать до пяти полных пакетов по 10 событий вместо одного пакета с ожиданием 15 секунд после каждого. Он завершает drain при неполном пакете, ошибке или запросе остановки; верхняя граница ограничивает нагрузку и не создаёт бесконечный tight loop. Worker профиль — **17 passed**. Внешние API и заказы не вызывались; проверен lifecycle на fake обработчике. Откат — вернуть один пакет на цикл.

## 2026-12-03 — показывать завершённые события Playerok в мониторинге очереди

Общие агрегаты SQLite inbox теперь отдельно считают завершённые (`processed`) события. Telegram-команда и кнопка диагностики, а также Web Dashboard показывают этот счётчик вместе с текущими состояниями очереди; он не включается в число активных задач. Сводка остаётся read-only и не раскрывает ID или содержимое событий. Профиль проверок: **92 passed** (`test_sqlite_task_queue`, `test_system_status`, `test_panel_status_commands`, `test_web_dashboard_status`). Runtime данные не открывались. Откат — убрать счётчик из агрегата SQLite и представлений статуса.

## 2026-12-03 — завершать Playerok-пагинацию без лимита 120 записей

Начальная сверка больше не останавливается после пяти страниц: она продолжает читать страницы по 24 сделки до `has_next_page=False`. В PyPlayerokAPI 1.1.5 `ItemDealList.total_count` обязателен; теперь каждая страница без целого неотрицательного count отклоняется. Проверяются размер страницы, ID, известные статусы, направление `OUT`, повторные ID/cursor, стабильность `total_count` и равенство итога числу уникальных сделок; listener не запускается при неполном результате. Добавлен тест, который до изменения воспроизводил ошибочное признание страницы без count полной синхронизацией. Всего тестов monitor — **61 passed**; связанный набор Playerok — **142 passed**; py_compile, pyflakes и `git diff --check` прошли. Проверялись только fake-страницы; внешний API и runtime не использовались. Откат — разрешить отсутствующий `total_count` и убрать тест отсутствующего поля. Неизменность снимка API между запросами всё ещё не гарантирована: одинаковое число не доказывает, что площадка не заменила одну сделку другой в ходе обхода.

## 2026-12-03 — сверять Playerok сделки без фильтра статусов

На этом предыдущем срезе начальная read-only синхронизация уже запрашивала все исходящие сделки, включая `SENT`, `CONFIRMED`, `CONFIRMED_AUTOMATICALLY` и `ROLLED_BACK`; оставался лимит пяти страниц/120 сделок. В следующем обновлении ниже этот лимит снят, добавив полную курсорную пагинацию с проверками полноты.

## 2026-12-03 — проверять сохранённую staging-миграцию по связям и состояниям

Тест экспорта миграционной репетиции теперь после публикации сохранённого SQLite-файла отдельно проверяет `foreign_key_check`, запись `reservation_units`, и физические состояния зарезервированной и доступной единиц. Ранее он подтверждал только `integrity_check` и число строк. Профиль `tests/test_legacy_migration_rehearsal.py`: **21 passed**; `git diff --check` прошёл. Изменение проверяет только синтетическую staging-копию; рабочие JSON/SQLite, `D:\проекты`, `C:\CardBot` и runtime не читались и не менялись. Откат — удалить дополнительные проверки в `test_явное_сохранение_публикует_проверенную_staging_sqlite`. Следующий gate — доступ к доверенным закрытым копиям и явным картам для полноценной репетиции реальных источников; переключение production остаётся запрещено без отдельного разрешения.

## 2026-12-03 — read-only preflight legacy-поставок

Добавлены `аудировать_legacy_поставки()` и CLI `scripts/audit_legacy_supplier_imports.py`: explicit closed SQLite snapshot, immutable/read-only подключение, защита от symlink/WAL/SHM, агрегированный отчёт по protected, unprotected и неконсистентным receipts. Запросы возвращают только counts; supplier/order/unit ID, HMAC, ключи и материал не выводятся. Поддерживается schema v7: все её receipts учитываются как незащищённые. Тесты аудита: **5 passed**; расширенный migration audit профиль: **48 passed**; полный набор Python 3.12: **2211 passed, 2 skipped**. База остаётся неизменной. Проверка не подтверждает значение ключей или AEAD, не преобразует legacy-данные и не разрешает cutover. Production данные не использовались.

## 2026-12-03 — закрыть открытый импорт материалов поставщика

`services.supplier_inventory` теперь принимает только `ЗашифрованноеХранилищеВыдачи` и привязанный decoder; общий публичный `SQLiteТорговоеХранилище.импортировать_поставку()` отказывает, чтобы caller не записал код в `inventory_units` как ID. Миграционный legacy helper переименован приватно и используется только при создании synthetic v7 fixtures. Тесты подтверждают успешный encrypted import, идемпотентный повтор, отказ plaintext обхода и неизменность SQLite/audit при отказе. LittleFox/vault профиль — **33 passed**; полный набор Python 3.12 — **2206 passed, 2 skipped**. GitHub Actions Python checks, CodeQL и Dependency Review прошли для кода `8861a1350bd9d95c54dcbe301136b865b089b8b2`. Legacy v7 данные не удаляются и не перешифровываются; production подключение остаётся выключенным. Откат — не открывать plaintext API снова; для возврата старого поведения требуется отдельный безопасный план миграции.

## 2026-12-03 — откладывать Playerok claim при неожиданной ошибке обработчика

Consumer ловил только известные ошибки чтения. Неожиданный `RuntimeError` из загрузчика ledger обрывал цикл с уже захваченным пакетом: все оставшиеся события зависали до истечения lease. Теперь обычное исключение из обработки конкретного события откладывает его, после чего consumer продолжает пакет; отдельный регрессионный тест проверяет, что оба события доступны для повтора. Тест consumer: **16 passed**; полный набор Python 3.12: **2209 passed, 2 skipped**; compileall и `git diff --check` прошли. GitHub Actions Python checks, CodeQL и Dependency Review для кода `f0f8686a4eb2d0f747baa0d7f0d7318a908cc13e` завершились успешно. Использовались только временная SQLite и synthetic события; live Playerok и operational orders/склад не затронуты. Откат — вернуть ограниченный список исключений и удалить регрессию.

## 2026-12-03 — связывать Playerok inbox digest с записью ledger

Consumer проверял лишь формат 64-символьного digest и строку ключа идемпотентности; произвольный digest с согласованным ключом принимался и создавал CAS snapshot. Теперь после поиска сделки consumer пересчитывает допустимые digest по её типу/статусу и доступным item ID/количеству из ledger, учитывая, что callback может законно опустить эти два необязательных поля. Несовпадение отправляется в ручную проверку до создания snapshot. Новый тест до исправления завершился как успешно сверенный заказ; после исправления он подтверждает отказ и отсутствие snapshot. Playerok профиль: **132 passed**; полный Python 3.12 набор: **2208 passed, 2 skipped**; compileall и `git diff --check` прошли. GitHub Actions для commit `ca7470a7cb5051f4229d97c39ca5df8a6651f351`: Python checks, CodeQL и Dependency Review — **успешно**. Изменение находится в Draft PR #224 на рабочей ветке; `main` не менялся. Использовались только временная SQLite и синтетические события; live Playerok и operational orders/склад не затронуты. Откат — удалить проверку digest в consumer и regression-тест.

## 2026-12-03 — считать физические единицы составного резерва

Схема v10 хранит в резерве `quantity` (число заказанных наборов) отдельно от `unit_count` (число физических единиц склада). Успешное завершение, восстановление после перезапуска, подтверждённая отмена и чтение защищённого материала сравнивали складские строки с `quantity`, поэтому составной заказ «1 набор / 5 карт» ошибочно завершался конфликтом или отказом в чтении. Теперь эти проверки используют `unit_count`. Добавлены четыре регрессии: успешная выдача всех пяти карт, возврат всех пяти карт при отмене, перевод всех пяти карт в ручную проверку после перезапуска и чтение материала пяти кодов для заказа одного набора. Все четыре падали до исправления и проходят после; полный смежный SQLite/core, local shop и vault профиль — **131 passed**. Compileall и `git diff --check` прошли. Использовались только временные SQLite и синтетические единицы/коды; реальные заказы, склад и выдача не затрагивались. Откат — вернуть физические сравнения к `quantity`, удалить четыре регрессии и эту запись.

## 2026-12-03 — не освобождать неполный складской резерв

`освободить_резерв()` раньше переводила заказ и резерв в отменённое состояние, не проверяя, что каждая физическая единица резерва действительно была освобождена из `inventory_units`. При повреждённой связи транзакция могла зафиксировать неполное восстановление склада. Теперь метод сравнивает число обновлённых строк с физическим `unit_count` резерва и выбрасывает ошибку внутри транзакции; переход заказа, резерва и аудит откатываются целиком. Тест использует временную БД с намеренно повреждённой связью; рабочий склад не использовался. Откат — вернуть проверку количества обновлённых строк к бизнес-полю `quantity` и удалить соответствующую регрессию.

## 2026-12-03 — переводить Steam offer с неполным подтверждением в ручную проверку

Проверка принятого Steam offer раньше блокировала завершение при неверном recipient или составе, но не всегда явно останавливала заказ; несоответствие числа активов могло оставить его в `offer_sent`, а панель показывала просто «принято». Теперь при каждом принятом offer для активного заказа сверяются независимый expected recipient и точное число зарезервированных активов. Любое отсутствие/несовпадение доказательства переводит заказ в `delivery_uncertain`, сохраняет резерв, запрещает повторную отправку и записывает безопасную причину (`wrong_recipient`, `recipient_unverified`, `asset_count_mismatch`). Команда состояния показывает русское пояснение. Регрессия до исправления воспроизвела пропуск ручного статуса для двух сценариев. Steam offer + FunPay risk профиль: **403 passed**. Тесты работали на синтетических данных; Steam-сессия, сеть, Trade Offers и реальные резервы не использовались. Откат — убрать сверку asset count в `_strictly_reconcile_accepted_offers`, предупреждение в `steam_offers_status_cmd` и тесты.

## 2026-12-03 — проверять счётчики read-only панели FunPay

Рендерер `панель_funpay()` напрямую вставлял значения счётчиков в HTML Telegram. При повреждённой или неожиданной сводке это позволяло включить HTML-разметку, а булевы/отрицательные/дробные/строковые значения показывались как достоверные числа. Теперь только целые неотрицательные значения до 999 999 999 отображаются как числа; остальные показываются как «неизвестно». Регрессионный тест до исправления подтвердил интерполяцию `<b>999</b>`. Панель + read-only Telegram handlers: **72 passed**. Внешние вызовы и изменения FunPay не выполнялись. Откат — вернуть прямое отображение полей сводки и удалить тест.

## 2026-12-03 — учитывать ручную проверку Playerok в панели

Сводка заказов раньше считала только `needs_review`: сделки в `manual_review` не попадали в счётчик «Ручная проверка» и могли отображаться среди оплаченных, ожидающих данных. Агрегатор теперь считает оба статуса и исключает обе категории из ожидающих данных. Регрессионный тест сначала показал 1 вместо 2 ручных проверок, после исправления подтверждает ожидаемые агрегаты. Профиль Playerok + SQLite: **181 passed**. Внешние сервисы и торговые действия не вызывались. Откат — вернуть условие агрегирования `needs_review` к прежнему единственному статусу и убрать тестовый сценарий.

## 2026-12-03 — уведомлять о закрытии спора Playerok без автовыдачи

Событие `problem_resolved` переводило сделку в `manual_review`, но новое событие сообщало администратору только о создании сделки, а обновление уже известной сделки не попадало в список уведомляемых статусов. Теперь оба пути явно сообщают, что спор закрыт на площадке, сделка требует ручной проверки, автоматическая выдача не выполнялась и остаётся выключенной. Добавлен AST-тест callback для новой и уже существующей сделки. Профиль Playerok + SQLite: **181 passed**. Внешние сервисы и торговые действия не вызывались. Откат — убрать `problem_resolved` из статусов уведомлений, пояснение ручной проверки и регрессионный тест.

## 2026-12-03 — останавливать транзакции устаревшего SQLite экземпляра

Экземпляр `SQLiteТорговоеХранилище` теперь сверяет `PRAGMA user_version` внутри каждой транзакции после получения SQLite lock и отказывает, если схема изменилась после его открытия. RED-тест подтвердил, что до guard устаревший instance записывал склад после смены версии; теперь запись отклоняется без изменений данных. Guard выявляет stale instance, но не заменяет плановую остановку всех старых writers перед миграцией. Профиль SQLite ядра проверяется вместе с Playerok consumer; реальные данные и production не использовались. Откат — убрать `_schema_ready` guard, тест и пояснение в DEPLOYMENT; это восстановит доступ устаревших экземпляров к новой схеме.

## 2026-12-03 — fencing Playerok snapshot активной арендой inbox

Consumer теперь передаёт claim события при записи внешнего CAS-снимка. SQLite проверяет namespace, event ID, fencing token, состояние `processing` и срок аренды внутри той же `BEGIN IMMEDIATE` транзакции, что записывает снимок. Устаревший worker больше не может изменить snapshot после истечения или перехвата lease; событие остаётся доступным для восстановления. Регрессия с управляемыми часами сначала воспроизвела прежнее поведение (устаревший снимок сохранялся), затем подтвердила отказ записи и успешное повторное выполнение новым claim. Профиль consumer + SQLite: **74 passed**; `git diff --check` прошёл. Внешние сервисы и торговые действия не вызывались. Откат — убрать `требуемый_claim` из контракта, проверки SQLite и передачи из consumer; это вернёт возможность записи snapshot устаревшим worker.

## 2026-12-03 — проверять каждую сделку в начальной сверке Playerok

Начальная read-only сверка теперь проверяет, что каждая сделка соответствует запрошенным фильтрам: направление продавца `OUT`, статус `PAID` или `PENDING`. При отсутствующем или неожиданном значении обработка прекращается с `UnexpectedDealInSync`, до публикации этой записи. Это защищает восстановление от несоблюдения фильтра на стороне SDK/API. Основание — модель `ItemDeal` закреплённой версии PyPlayerokAPI 1.1.5, где `direction` и `status` обязательны. Добавлены четыре fake-регрессии, включая отсутствующие поля. `tests/test_playerok_monitor.py`: **54 passed**; `git diff --check` прошёл. Внешний API и реальные сделки не вызывались. Откат — убрать проверку в `_sync_open_deals` и четыре отрицательных сценария; адаптер вернётся к доверию серверному фильтру.

## 2026-12-03 — сохранять Playerok-событие до записи callback

Монитор сначала атомарно записывает нормализованное Playerok-событие в отдельный `playerok_orders.pending-events.json`, затем вызывает legacy handler. Успешный callback снимает запись; отказ или исключение оставляют её для повтора в начале следующего старта — ещё до обращения к SDK/профилю площадки. Sidecar ограничен 500 событиями и строгим allowlist; сырые сообщения, трейд-ссылки и токены не сохраняются. Он отделён от legacy ledger, поэтому прежняя версия не мигрирует и не стирает очередь при откате. Добавлены Git ignore/runtime denylist и проверка, что зашифрованный runtime backup восстанавливает sidecar. Playerok профиль — **115 passed**; runtime backup sidecar round trip — **1 passed**; runtime-file/deployment checks — **6 passed**; полная Python 3.12 регрессия — **2191 passed, 2 skipped**. Compileall и `git diff --check` прошли. Откат — вернуть прямой callback в monitor; sidecar оставить для повторного чтения обновлённой версией. Реальные сделки не использовались.

## 2026-12-03 — немедленно отклонять цикл курсора Playerok

Начальная read-only синхронизация теперь запоминает все уже использованные pagination cursors и останавливается с `IncompletePagination`, если API вернул повторный, пустой или нестроковый следующий курсор. Раньше цикл из нескольких разных значений обнаруживался только общим лимитом страниц. Регрессионный fake проверяет последовательность A → B → A и подтверждает остановку до четвёртого запроса. Проверено: Playerok monitor — **48 passed**; полная Python 3.12 регрессия — **2186 passed, 2 skipped**; compileall и `git diff --check` прошли. Тесты локальные, без marketplace API. Откат — убрать множество `seen_cursors`, вернуть проверку только текущего курсора и удалить новый тест; внешние данные не затрагиваются.

## 2026-12-03 — закрепить владение Playerok outbox при восстановлении

Сквозной сценарий «callback не смог записать inbox → monitor восстановил событие → callback записал событие в core» выявил двойное управление флагом `core_snapshot_sync_pending`. Обычный callback очищает флаг после enqueue, а при `is_recovery_sync` оставляет это monitor, который проверяет snapshot и очищает его после успешного callback. Это убирает ложный `RecoveryRecordChanged` при успешно восстановленном relay.

RED до исправления воспроизвёл `RecoveryRecordChanged`; после фикса `tests/test_playerok_event_adapter.py tests/test_playerok_orders.py tests/test_playerok_inbox_consumer.py tests/test_playerok_monitor.py`: **110 passed**. Полная Python 3.12 регрессия: **2185 passed, 2 skipped**; compileall и `git diff --check` прошли. Используются только временный JSON, SQLite и синтетическая сделка; marketplace GET, Telegram, выдача и production-данные не вызываются. Откат — удалить условие владения маркером и сквозной тест; последствием будет потеря корректной отметки восстановления.

## 2026-12-03 — восстанавливать Playerok relay после сбоя между хранилищами

Перед записью нормализованного события в SQLite inbox обработчик теперь сохраняет в JSON-ledger флаг `core_snapshot_sync_pending`. Он очищается только после принятия события очередью и успешного сохранения ledger; enqueue или очистка при ошибке оставляют флаг для безопасного повторения после перезапуска. Снимок сравнивается перед очисткой, поэтому старый callback не снимает флаг более нового обновления. Идентификатор события включает проверенные listing ID и число комплектов, но само событие по-прежнему не содержит эти значения.

Профиль `tests/test_playerok_event_adapter.py tests/test_playerok_orders.py tests/test_playerok_inbox_consumer.py`: **63 passed**; полная Python 3.12 регрессия: **2184 passed, 2 skipped**. Compileall и `git diff --check` прошли. Actions для коммита `bafde045`: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review прошли. Тесты используют синтетические сделки и моки; реальные Playerok/Telegram операции, выдача и конфигурация не затрагивались. Ограничение: JSON и SQLite остаются разными хранилищами, поэтому применяется повторная доставка с идемпотентностью, а не общая транзакция. Откат — вернуть прежний callback/нормализатор и удалить новые тесты и записи документации; существующие флаги в ledger совместимы и безопасны.

## 2026-12-03 — не прерывать Playerok callback из-за отказа Telegram

Уведомления из `handle_playerok_event()` теперь проходят через локальную защитную функцию. Сбой отправки администратору логируется без текста исключения и не выходит из callback после записи события в Playerok ledger и durable inbox. Ошибки записи ledger и enqueue ядра по-прежнему возвращают отказ, чтобы listener не подтверждал незаписанное событие. Реальные сделки и Telegram API не вызывались.

Добавлен regression, который симулирует сбой Telegram при уведомлении новой оплаченной сделки и подтверждает сохранение ledger и enqueue. Профиль `tests/test_playerok_orders.py`: **41 passed**; полная Python 3.12 регрессия: **2178 passed, 2 skipped**. `git diff --check` прошёл. Целевой pyflakes для `bot.py` также показал два прежних предупреждения вне изменённого участка (`heartbeat.записать_heartbeat` и `expected_assets`); новые строки ошибок не добавили. Откат — вернуть прямые отправки из обработчика и удалить regression; рабочие данные и FunPay не затрагиваются.
## 2026-12-03 — fail-closed проверка формы FunPay-резерва перед очисткой

Холодный старт FunPay больше не считает `{}`, `[]`, `false`, `0` или пустую строку отсутствием резерва. Очистка журнала разрешается только при терминальном статусе и когда поле `reservation` отсутствует либо явно равно `null`; иначе остаётся блокирующее состояние. До правки пять новых вариантов воспроизводили ложный пропуск. Профиль FunPay: **382 passed**; полный Python 3.12 набор: **2 187 passed, 2 skipped**. Статические проверки и CI для этой ветки ожидают завершения. Изменение не очищает данные само, не меняет авторизацию и не вызывает внешние API. Откат — вернуть исходную truthy-проверку и удалить тесты/описания.

## 2026-12-03 — проверять восстановление staging-миграции

Перед успешным отчётом dry run теперь делает изолированную резервную копию созданной SQLite через Backup API, повторно открывает её, проверяет SQLite integrity, внешние ключи, версию схемы и полное совпадение строк заказов, складских единиц и резервов. Ошибка восстановления блокирует staging-экспорт; `production_ready` остаётся `false`. Профиль миграции: **65 passed**; полная Python 3.12 регрессия: **2 178 passed, 2 skipped**. Compileall, targeted pyflakes и `git diff --check` прошли. Источники legacy JSON, runtime и рабочие данные не менялись. Откат — убрать проверку backup/restore и новое поле отчёта вместе с тестом и документацией.

## 2026-12-03 — ограничить авторизацию ручной сверки (локальная проверка)

Добавлен отдельный фасад `АдминистративнаяСверкаВыдачи`: перед изменением store он требует подтверждение внедрённого администрационного checker-а, фиксированный enum-класс источника и валидный actor ID. Существующий audit JSON сохраняет actor ID и категорию проверки, но не внешний provider/reference и не произвольное сообщение. SQLite schema и runtime-подключение не менялись. Новые тесты покрывают отказ без изменения состояния при постороннем/некорректном операторе и сбое checker, успешный аудит, фиксированный перечень категорий и сохранение блокировки после отказа выдачи. Целевой профиль — **86 passed**, полный Python 3.12 набор — **2275 passed, 2 skipped**; `compileall`, pyflakes изменённых файлов и `git diff --check` прошли. GitHub Actions для кода `a3228ac` завершились успешно: Python checks runs **47008273477** и **47008227518**, CodeQL run **143919406392** и Dependency Review **47008273480**; Python 3.11/3.12, PowerShell и Playerok SDK smoke прошли. Категория источника не доказывает достоверность внешнего факта.

## 2026-12-03 — ручная сверка неопределённой внешней выдачи (локальная проверка)

Добавлен переход только из `unknown` по точному provider/reference и только в подтверждённые состояния `delivered` или `failed`. Успех потребляет физические единицы `unit_count`; отказ оставляет склад заблокированным, повторная выдача не запускается. Регрессионный тест выявил и исправил прежнюю проверку, сравнивавшую число карточек с количеством наборов и в обычном финализаторе, и при recovery. Профиль — **138 passed**, полный набор Python 3.12 — **2262 passed, 2 skipped**; compileall, pyflakes и `git diff --check` прошли. CI на `1c1c83d39562ee2660ff25fbbee76c653b8a47b9` прошёл Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Store не подключён к runtime и не аутентифицирует вызывающего; будущий административный слой должен проверять оператора и сам факт результата.

## 2026-12-03 — durable внешняя ссылка выдачи (локальная проверка)

SQLite-ядро schema v11 хранит неизменяемую пару внешнего провайдера и ID операции на попытке выдачи. Точная повторная привязка безопасна; замена или повторное использование ссылки отклоняется. После восстановления `sending → unknown` ссылка остаётся доступна для сверки. Полный набор Python 3.12: **2252 passed, 2 skipped**; миграция и профильные тесты входят в этот прогон. `compileall`, pyflakes изменённых Python-файлов и `git diff --check` прошли. CI на `ddc33ba83d1a62e12577c74ddbc0383fd1a1193f`: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review — **PASS**. Изменение изолировано от runtime, Steam/ASF, production базы и внешних API; реальная выдача не выполнялась.

## 2026-12-03 — игнорировать некорректный тип `active` Steam-профиля

`services.steam_account_service.загрузить_аккаунты()` проверяет, что `active` является строковым ключом до поиска в уже проверенном словаре. JSON-массив или объект больше не вызывает `TypeError`; выбирается первый валидный профиль, как и для неизвестного строкового имени. Проверки: Steam account — **10 passed**, полный набор Python 3.12 — **2242 passed, 2 skipped**; GitHub Actions на SHA `43731db9269b6af3ed3e8f150ffe73558a5fe977` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. Тесты подтверждают, что источник не переписывается. Steam-сессии, ASF/runtime и внешние сервисы не затрагивались.

## 2026-12-03 — загружать только явную карту Steam-товаров

Добавлен `services/steam_product_mapping.py`: версия формата фиксирована, неизвестные поля, повторяющиеся JSON-ключи, слишком большой/повреждённый файл, неканонические Steam unit ID и product ID вне локального каталога отклоняются. Отсутствующий файл возвращает неизменяемую пустую карту. Сервис не выводит product ID из названий и не подключён к runtime; ручное назначение остаётся утверждением оператора, а не подтверждённым стабильным Steam API идентификатором. Модуль включён в application manifest Windows updater.

Тесты `tests/test_steam_product_mapping.py` и проверка манифеста updater: **7 passed**. Запуск Python 3.12. Изменения касаются только кода, тестов и документации; конфигурация, рабочий каталог, runtime и внешние сервисы не менялись. Откат — удалить модуль и его тесты, убрать его из updater и отменить эту запись.

## 2026-12-03 — изолированная маршрутизация Steam-резерва

Добавлен `SteamAccountReservationRouter`: он идёт по явно переданному приоритету аккаунтов, принимает только свежий (до 120 секунд) кэш с совпадающим SteamID64, проверяет живую web-сессию и требует явную точную карту `Steam unit ID -> product_id`. При успехе через `SteamInventoryReservationAdapter` создаёт точный SQLite-резерв из пяти карточек на набор. Сессия перепроверяется непосредственно перед резервированием; если ядро отклоняет точные единицы, второй аккаунт автоматически не пробуется. Это предотвращает скрытый переход профиля после конфликта.

Модуль включён в `update_bot.ps1`, но не подключён к runtime: действующая `SESSION_FILE` и `update_inventory_cache()` остаются однопрофильными, а авторитетный источник product mapping ещё не определён. Тесты используют fake cookies и временную SQLite. Метаданные `C:\CardBot` не подтвердили production ledger: name-filter нашёл только два `dispatcher-preflight-*/sqlite-probe.db`; их содержимое не открывалось и для миграции они не применялись.

Профиль Steam routing/inventory/reservation/updater — **60 passed**; полная регрессия Python 3.12 локально — **2233 passed, 2 skipped**; целевые pyflakes, compileall, PowerShell integrity/credential-storage checks и `git diff --check` прошли. GitHub Actions run **46948932832** завершился success: Python 3.11/3.12 — **2235 passed** на каждом, Windows и Playerok SDK smoke прошли. CodeQL workflow run **46948931886** завершился success на `38a5f2e`; однако отдельный PR check `CodeQL` всё ещё находится в состоянии queued.

## 2026-12-03 — ручной запуск Python CI

Workflow `Python checks` получил `workflow_dispatch`: выбранную ветку можно явно проверить полным CI, если автоматический запуск отсутствует. Состав jobs и фильтры push/PR сохранены. GitHub Actions run **46945226597** на кодовом SHA `e59660a` завершился успешно для Python 3.11/3.12, Windows PowerShell и Playerok SDK smoke; CodeQL run **46945907626** на SHA `05347a9` также завершился успешно. Этот запуск Python CI проверил кодовый workflow commit; последующий коммит только записывает результат в документацию. Изменение trigger проверено `git diff --check` и проверкой наличия одного manual trigger; actionlint недоступен в текущей среде.

## 2026-12-03 — проверять SteamID в карте migration rehearsal

Если legacy inventory snapshot содержит `steamid64`, staging rehearsal теперь проверяет, что каждый `asset_to_unit` — это Steam unit ID соответствующего владельца и с тем же asset ID. Владелец доступного остатка берётся из snapshot, владелец зарезервированной/списанной единицы — из reservation/tombstone ledger. Ownerless legacy reservation/tombstone, чужой аккаунт, неверная Steam-идентичность или несоответствующий asset блокируют репетицию до создания SQLite. Источники без Steam owner сохраняют прежнюю проверку, но это не подтверждает production готовность.

Проверки: migration rehearsal — **24 passed**; полная регрессия Python 3.12 — **2224 passed, 2 skipped**; pyflakes, compileall и `git diff --check` прошли. Данные и production миграция не затрагивались. Откат — убрать сверку Steam unit identity, тесты и эту запись.

## 2026-12-03 — соединить multi-account reader и read-only остатки

`SteamAccountInventoryReader.получить_несколько_остатков()` теперь выполняет полный read-only путь: сначала preflight всех проверенных сессий и получение целых отдельных snapshots, затем формирует отдельные кэши по владельцам и вычитает общие owner-scoped резервы/ваучеры/tombstone. Метод не сохраняет результат; runtime `update_inventory_cache()` по-прежнему использует только существующую однопрофильную сессию. Модуль проекции добавлен в application manifest `update_bot.ps1`, чтобы его импорт не потерялся при обновлении.

Reader/projection/deployment tests — **40 passed**; полный набор Python 3.12 — **2 221 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. Реальные Steam API/сессии и выдача не использовались. Откат — удалить метод и его тест, исключить проекционный модуль из application manifest и удалить эту запись; single-account runtime не менялся.

## 2026-12-03 — объединять многопрофильные inventory snapshots с owner-aware ledger

`проецировать_остатки_снимков()` соединяет полные snapshots `SteamAccountInventoryReader` с безопасным legacy-shaped cache для каждого владельца и применяет общий FunPay/PIN ledger через owner-aware фильтр. Результаты остаются раздельными по SteamID; одинаковый числовой asset ID на другом профиле не вычитается. Повторный owner или некорректный snapshot отклоняется. Это read-only композиция для будущего multi-account routing, не live runtime path и не авторизация резервирования/выдачи.

Projection/reader tests — **26 passed**; полный набор Python 3.12 — **2 220 passed, 2 skipped**. Compileall и `git diff --check` прошли. Реальные Steam API, рабочие файлы, резервирование и Trade Offers не затрагивались. Откат — удалить composer, тесты и эту запись; предыдущая owner-aware проекция останется отдельным модулем.

## 2026-12-03 — проецировать остатки раздельно по Steam-аккаунтам

Добавлена чистая проекция `проектировать_остаток_аккаунта`: owner-aware резервы, ваучеры и проданные asset ID фильтруются только в snapshot соответствующего аккаунта. Новые завершённые резервы сохраняют `consumed_steamid64`, а безопасная очистка FunPay ledger переносит сопоставимые tombstone в `consumed_asset_ids_by_steamid`. Старый плоский список принимается лишь когда его ID полностью покрыты owner-map; legacy записи без владельца продолжают сохраняться, но блокируют account-aware проекцию. Проекция пока не подключена к runtime складу, поэтому multi-account резервирование/выдача не готово.

Целевые тесты проекции и FunPay ledger — **373 passed**; полный набор Python 3.12 — **2 218 passed, 2 skipped**. Compileall и `git diff --check` прошли. Реальные данные, Steam API и выдача не затрагивались. Откат — удалить новый projection service и тесты и вернуть изменения сборщика/фиксации owner и документации; существующие ledger/cache файлы не изменялись.

## 2026-12-03 — читать инвентари нескольких проверенных профилей

`SteamAccountInventoryReader.получить_несколько()` читает инвентари для набора SteamID64 через реестр проверенных сессий. До сети проверяет все уникальные ID и живость каждой сессии, затем возвращает только полный набор отдельных снимков; asset ID остаётся account-scoped, одинаковые числовые asset ID разных аккаунтов не смешиваются. Ошибка чтения одного профиля отклоняет весь результат. Метод не пишет кэш или рабочий склад и не вызывается текущим runtime; `update_inventory_cache()` и `SESSION_FILE` всё ещё однопрофильные.

Профиль inventory/session registry — **16 passed**; полный набор Python 3.12 — **2 200 passed, 2 skipped**. `compileall` и `git diff --check` прошли. Сценарии используют синтетические cookies и fake fetcher; реальные Steam API и сессии не вызывались. CI для этого изменения ещё не запускался. Откат — удалить пакетный метод, его тесты и эту запись; схема БД и рабочие данные не меняются.

## 2026-12-03 — сохранять владельца Steam вместе с резервом

Новые резервы FunPay и PIN теперь сохраняют `steamid64` из проверенного снимка склада. Перед сетевой отправкой Steam авторизация сверяет канонический SteamID с настроенным `STEAM_ID` и с owner в durable ledger; отсутствующий или изменённый владелец блокирует отправку до чтения сессии/POST. При однозначном отказе PIN резерв и owner освобождаются вместе; неопределённый результат сохраняет их для ручной проверки. Legacy-резервы без owner не назначаются аккаунту автоматически и требуют ручной сверки. Runtime остаётся однопрофильным; этот шаг не реализует переключение сессий.

Целевой набор FunPay/PIN — **370 passed**; полный набор Python 3.12 — **2 196 passed, 2 skipped**. Compileall и `git diff --check` прошли. Реальные Steam/ASF, сессии, продажи и Trade Offers не вызывались. CI для этого изменения ещё не запускался. Откат — вернуть формирование owner-полей и owner-проверку, удалить соответствующие тесты и эту запись; рабочие ledger файлы не изменяются.

## 2026-12-03 — подключить Steam reader к обновлению кэша

`update_inventory_cache()` теперь использует `SteamAccountInventoryReader` с текущей cookie из `get_steam_session()`, строит кэш из полного снимка и записывает owner `steamid64`. Существующий picker перед резервом проверяет owner; старый кэш без этого поля и кэш другого профиля отклоняются до отбора asset ID. Существующая проверка cookie, сессия на диске и проверка reservation/voucher-состояния сохранены.

Проверки Steam reader/runtime/picker — **39 passed**. Сценарии используют синтетическую сессию, fake Steam HTTP и существующие AST-тесты; реальный Steam API, файлы сессий, credentials и Trade Offers не вызывались. Перед дальнейшим резервированием старый кэш требуется обновить. Полный regression suite, compileall, pyflakes и `git diff --check` для этого среза ещё предстоит выполнить. Изменения локальные в ветке Draft PR #223 до публикации этого коммита. Откат — вернуть прежний путь парсинга в `update_inventory_cache()`, удалить owner gate и новые регрессии; данные session не меняются.

## 2026-12-02 — связывать проверенную Steam-сессию с точным резервом

Адаптер точного резерва теперь умеет создавать наборный резерв и восстанавливать asset ID через `SteamSessionRegistry`. Реестр повторно валидирует cookie на каждом чтении. Сессия отсутствует, отозвана или относится к другому SteamID64 — операция отклоняется до записи/резерва. Это связывает проверенный контекст аккаунта с account-scoped unit ID внутри ядра.

Проверки: адаптер резерва и реестр сессий — **17 passed**; compileall, pyflakes и `git diff --check` прошли. Использованы только временная SQLite, синтетические cookies и fake validator. Runtime, внешняя сеть, credentials и Trade Offers не затрагивались. Live inventory/cache и существующий FunPay order ledger ещё не account-scoped, поэтому runtime остаётся single-account. Изменения добавлены к Draft PR #223; новые проверки GitHub для обновлённого commit ожидаются. Откат — удалить новые методы и тесты адаптера и соответствующие строки документации; схема БД не меняется.

## 2026-12-02 — проверять cookie для явно выбранного Steam-профиля

Новый helper `_steam_session_cookie_is_valid_for_profile()` проверяет cookie против явно выбранного SteamID; совместимый `_steam_session_cookie_is_valid(cookie_value)` продолжает использовать `STEAM_ID`. Синтетические проверки подтвердили выбор второго ID, отказ от fallback на основной ID и отказ до сети при mismatch. Профиль авторизации и панели аккаунтов — **20 passed**; полный Python 3.12 набор — **2 177 passed, 2 skipped**; compileall и `git diff --check` прошли. Runtime-поток по-прежнему использует только один `SESSION_FILE`; новые сессии, cookies, конфигурация и реальная авторизация не менялись. Откат — удалить helper и регрессионные тесты, вернуть исходный вызов; данные не затрагиваются.

## 2026-12-02 — проверять состав Steam-набора перед резервированием

`SteamInventoryReservationAdapter.зарезервировать_наборы()` теперь требует ровно пять уникальных asset ID на каждый оплаченный набор заказа и только после этого передаёт точные единицы атомарному резерву ядра. Ошибочный состав не создаёт заказ или резерв и не меняет остаток. Профиль Steam adapter, точных резервов и asset identity — **38 passed**; compileall, целевой pyflakes и `git diff --check` прошли. Проверки используют только временную SQLite и синтетические ID; адаптер всё ещё не подключён к runtime, Steam API или отправке Trade Offers. Откат — удалить метод, его тесты и эту запись; схема БД и рабочие данные не меняются.
## 2026-12-02 — изолированный реестр Steam web-сессий

Добавлен `services/steam_session_registry.py`: он может держать в памяти подтверждённые cookie нескольких аккаунтов, проверяет совпадение ID cookie с переданным SteamID64, повторно вызывает внедрённый validator при чтении, скрывает секрет из `repr` и удаляет сессию после отказа проверки. Состояние синхронизировано для параллельных операций.

Проверки: профиль — **6 passed**; `compileall` и `git diff --check` прошли. Ruff отсутствует. Тесты используют синтетические cookie и validator. Реальные файлы сессий, credentials и сеть не затрагивались. Реестр пока не подключён к авторизации, выбору ASF-профиля, загрузке инвентаря, складским резервам или Steam выдаче. Runtime остаётся однопрофильным до account-scoped связывания этих данных. Откат — удалить модуль, тест и соответствующие строки документации; существующие session-файлы и runtime не меняются.

## 2026-12-02 — сохранять проверенную staging-копию миграции по подтверждению

Staging-репетиция legacy FunPay/Steam получила отдельный режим постоянного экспорта. CLI требует полную явную `--migration-map`, новый абсолютный `.sqlite3`-путь и `--staging-confirmed`; исходные файлы нельзя указать как назначение. Сервис сначала строит базу во временном каталоге рядом с назначением, проверяет SQLite integrity и счётчики, затем атомарно публикует hard link без перезаписи. Существующее назначение, SQLite sidecar, symlink/reparse path, относительный путь, неподходящее расширение и ошибка публикации закрывают экспорт. По умолчанию прежний временный dry run не меняется. Результат неизменно содержит `production_ready=false` и не подключается к runtime.

Проверки: миграция/rehearsal профиль — **64 passed**; полный Python 3.12 — **2169 passed, 2 skipped**; compileall, целевой pyflakes и `git diff --check` прошли. Тесты используют синтетические данные и временные файлы. Реальные рабочие источники, runtime, внешние сервисы и продажи не затрагивались. Ограничения: hard link может быть запрещён файловой системой, тогда экспорт безопасно завершится без выходного файла; явно созданный staging-файл остаётся пользовательским артефактом и не удаляется при откате кода. Откат — вернуть опциональный параметр staging в сервисе и флаги CLI, удалить регрессии и записи документации; существующие пользовательские staging-копии не удалять автоматически.

## 2026-12-02 — переводить исключение Steam-транспорта в неопределённый исход

`SteamTradeAdapter.create_offer()` теперь перехватывает исключение одноразового транспорта и возвращает безопасный `unknown`; сетевой POST не повторяется, текст исключения не попадает в сообщение. Существующий контракт текста обрыва связи со Steam сохранён. До изменения focused regression воспроизводил проброс `TimeoutError` из адаптера. Проверки: Steam adapter/session профиль — **13 passed**; целевой отбор transport, timeout и unknown — **8 passed**; полный Python 3.12 набор — **2157 passed, 2 skipped**. Первый полный прогон выявил несовпадение прежней русской формулировки в одном существующем тесте; после восстановления совместимого текста повторный полный прогон прошёл. Внешний Steam, сессии, рабочие данные и выдача не использовались. Адаптер сам не сохраняет состояние заказа: это обязанность вызывающего слоя, который уже сохраняет неопределённую выдачу в ручную проверку. Откат — вернуть проброс исключения из `services/steam_trade_adapter.py` и удалить focused regression.

## 2026-12-02 — сверять профиль ASF с владельцем Steam web-сессии

Добавлена строгая привязка ASF-профиля к настроенному `STEAM_ID`. При новой авторизации Steam Guard запрашивается у ASF-бота, соответствующего этому ID; при несовпадении авторизация завершается до Steam Guard. Перед Trade Offer та же проверка выполняется до чтения Steam-сессии и сетевого POST; при сбое предложение не отправляется. Целевой набор аккаунтов, session validation, FunPay и Steam Trade adapter: **372 passed**; полный Python 3.12 набор: **2156 passed, 2 skipped**. CI PR #218 — Python 3.11/3.12, CodeQL, Dependency Review, PowerShell и Playerok smoke — **pass**. Compileall и `git diff --check` прошли. Существующие cookies, `.env`, логины, пароли и сессии не менялись; тесты используют mock. Профиль всё ещё не переключает web-сессию и не создаёт полноценную multi-account выдачу. Откат — вернуть вызовы ASF к прежнему `STEAM_LOGIN`, удалить resolver/тесты и отменить соответствующие строки документации.

## 2026-12-02 — связать Steam asset ID с точным резервом ядра

Добавлен `services/steam_inventory_reservation_adapter.py`: он принимает явный SteamID64 и выбранные asset ID, создаёт account-scoped unit ID и передаёт их менеджеру точных резервов. Обратное преобразование отклоняет любой резерв, содержащий единицу другого аккаунта или legacy ID. Контракт точного резервирования добавлен в `МенеджерРезервов`. Целевой профиль: **33 passed**; полный набор Python 3.12: **2151 passed, 2 skipped**; CI PR #217 — Python 3.11/3.12, CodeQL, Dependency Review, PowerShell и Playerok smoke — **pass**. Модуль не подключён к runtime, не загружает inventory и не отправляет Trade Offers. Реальная маршрутизация Steam web-сессии к выбранному аккаунту остаётся незавершённой; переключение существующего меню влияет только на ASF. Откат — удалить адаптер и тесты, убрать метод из Protocol и соответствующие строки документации; схема БД и рабочие данные не меняются.

## 2026-12-02 — атомарный резерв физических единиц Steam-комплекта

В интеграционную ветку слит PR #216: SQLite schema v10 отдельно учитывает физическое число карточек в резерве, а ядро атомарно закрепляет переданный список точных складских ID, включая разные SKU. Старые резервы мигрируют с сохранением прежнего количества; rehearsal миграции обновлён. Полный Python 3.12 набор: **2147 passed, 2 skipped**; проверки Python 3.11/3.12, CodeQL, Dependency Review, PowerShell и Playerok smoke в GitHub Actions прошли. Метод пока не подключён к Steam runtime или cache; реальные предложения обмена и выдачи не выполнялись. Откат требует остановки writers и восстановления согласованной резервной копии до schema v10 вместе с прежней версией приложения.

## 2026-12-02 — учитывать аккаунт в идентичности Steam asset

Добавлен чистый helper `services/steam_asset_identity.py`: общий склад может хранить один и тот же числовой `assetid` разных SteamID64 без коллизии; parser проверяет версию, диапазоны и каноническую форму. Модуль пока не подключён к inventory cache, SQLite или выдаче; реальные сессии, API и Trade Offers не затрагивались. Профиль Steam asset/accounts/inventory/adapter: **56 passed**; полный Python 3.12 набор: **2 136 passed, 2 skipped**. Compileall, pyflakes целевых файлов и `git diff --check` прошли. CI PR #215: Python 3.11/3.12, CodeQL, Dependency Review, PowerShell и Playerok smoke — **pass**. Риск: адресация account-scoped unit ID не доказывает авторизацию/доступность инвентаря; отдельная маршрутизация Steam web-session к выбранному профилю всё ещё требуется.

## Повторно проверить состояние Playerok после обновления интеграции

Компонент общего статуса использует только текущее in-memory состояние Playerok monitor, не запрашивает внешний API и безопасно показывает неизвестное состояние/ошибку. На интеграционной базе после merge `39b9847` профиль `tests/test_system_status.py tests/test_panel_status_commands.py tests/test_web_dashboard_status.py`: **89 passed**; полный Python 3.12 набор: **2 173 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. GitHub Actions для head PR #179 завершились успешно: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. По issue #82 PR остаётся Draft и не объединяется; реальные Playerok/Steam операции не запускались.

## Повторно проверить рекомендации поставщиков на актуальной интеграции

Сведены вместе ручная конвертация валюты и новая защита рекомендации по подтверждённому остатку: кандидат принимает оба независимых признака, включая `exchange_rate_to_sale` и `availability_confirmed=true` для подтверждённого безлимитного наличия. Добавлен регрессионный сценарий совместного использования. `tests/test_supplier_model.py tests/test_supplier_preview.py`: **112 passed**; полный Python 3.12 набор: **2 118 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. Сеть и закупки не использовались; GitHub Actions для обновлённого PR ожидают проверок.

## 2026-12-02 — подтвердить ограничение формата LittleFox

Свежая проверка официальной документации подтвердила диапазон заказа 1–100 единиц одного товара, но пример `delivery_data` относится только к `quantity: 1`; отдельного контракта сопоставления нескольких элементов с единицами нет. LittleFox decoder по-прежнему принимает только одну единицу и fail-closed отклоняет большее количество. Обновлены `docs/REFERENCE_ANALYSIS.md` и `docs/SUPPLIER_SDK.md`; это документальная проверка без запросов к API LittleFox и без изменения кода. Issue #150 остаётся открытым до подтверждённой схемы для количества больше 1 и эксплуатационной защиты keyring.

## 2026-12-02 — сравнивать поставщиков с явным курсом валюты

DRY RUN сравнение больше не отклоняет все предложения в иностранной валюте: запись кандидата может задать `exchange_rate_to_sale`, по которому прибыль и себестоимость считаются в валюте продажи. Курс виден в рекомендации; отсутствующий/некорректный курс и курс, отличный от 1 для той же валюты, блокируют расчёт. Автозагрузка или актуальность курса не предполагается — значение вводится и проверяется оператором. Профиль модели и предпросмотра: **107 passed**; полный Python 3.12 regression: **2 091 passed, 2 skipped**. GitHub Actions для кода `c4bc5a3` прошли: tests Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review (runs `46821195582`, `46821195621`, `46821195876`; дублирующий прогон `46821165387` тоже прошёл). Откат — убрать поле курса и конвертацию из `supplier_model.py`, parsing/вывод из `supplier_preview.py` и соответствующие тесты/документацию; каталоги, рабочие данные и внешние API не затрагиваются.

## 2026-12-02 — показать DRY RUN поставщиков в Web Dashboard

В локальную панель добавлен защищённый `GET /api/suppliers/compare` и кнопка «Показать сравнение». Веб-экран вызывает тот же read-only supplier preview, что и Telegram, показывает результат как обычный текст через `textContent` и возвращает общую ошибку без подробностей при сбое. Профиль веб-панели: **14 passed**; полный regression Python 3.12: **2 093 passed, 2 skipped**. `compileall`, `git diff --check` и pyflakes веб-модуля/тестов прошли; pyflakes `bot.py` показывает те же два предупреждения на базовом commit, изменения их не затрагивали. GitHub Actions для этого среза ещё не запускались.

## Повторная проверка Steam session guard на актуальной интеграционной ветке

После включения Steam Trade adapter и восстановления тестового магазина `tests/test_steam_session_validation.py tests/test_steam_trade_adapter.py` прошли: **12 passed**. Полный Python 3.12 набор: **2 107 passed, 2 skipped**. Compileall, PowerShell integrity-тест и `git diff --check` прошли. Целевой pyflakes для новых тестов/адаптера чист; в `bot.py` остаются два замечания в строках вне изменения Steam session guard (неиспользуемый импорт и локальная переменная). GitHub Actions для обновлённой ветки ожидают проверки. Сетевые Steam-входы, Trade Offers и реальные операции не выполнялись.
## 2026-12-02 — закрыть regression утечки материала в ошибках vault

Добавлен fake-сценарий с уникальным синтетическим цифровым кодом: исключение декодера не раскрывает его через текст/`repr` безопасной ошибки, журнал тестов, SQLite или остаток склада. Production-код не менялся, так как vault уже подавляет исходное исключение декодера. `tests/test_supplier_delivery_vault.py`: 27 passed; полный Python 3.12 набор на актуальной интеграционной базе: 2 099 passed, 2 skipped. Compileall, целевой pyflakes и `git diff --check` прошли. GitHub Actions для обновлённого PR ещё не запускались. Реальные поставщики и данные не использовались.

## 2026-12-02 — документация SQLite schema v9

Архитектура, дорожная карта, тестовая справка и восстановление теперь описывают схему v9 и `supplier_stock_receipts`: атомарное идемпотентное зачисление нормализованных складских единиц. Текущая runtime-база не мигрировалась. PR #211 объединён в integration коммитом `45ae07c`; PR checks для Python 3.11/3.12, PowerShell, Playerok smoke, CodeQL и Dependency Review прошли. Post-merge Actions на SHA `45ae07c` при записи этого состояния ещё выполняются. Целевой набор SQLite store/migration rehearsal — 68 passed; код и runtime не менялись.
## 2026-12-02 — закрыть сценарий таймаута адаптера выдачи в тестовом магазине

Добавлен fake-сценарий, в котором адаптер выдачи выбрасывает таймаут после сохранения intent, но до фиксации результата. Тест перезапускает ядро, переводит прерванную попытку в `unknown`, подтверждает блокировку складской единицы и отсутствие повторного вызова адаптера. `tests/test_local_shop.py` и `tests/test_fake_supplier_shop.py`: 30 passed. Полный Python 3.12 regression: 2 094 passed, 2 skipped; compileall, целевой pyflakes и `git diff --check` прошли. GitHub Actions для отдельной ветки ещё не запускались. Изменены только тесты; production runtime и внешние операции не затрагивались. Откат — удалить новый тест; риск — модель подтверждает только поведение локальной SQLite и fake-адаптера.

## 2026-12-02 — рекомендовать поставщиков по подтверждённым данным

Добавлена read-only DRY RUN-рекомендация всех Pareto-вариантов по итоговой себестоимости, срокам, успешности, возвратам и риску. Неизвестный остаток исключается; `available=null` допускается к рекомендации только с явным `availability_confirmed=true`, поэтому подтверждённый безлимит LittleFox остаётся поддержан. При равных/несравнимых вариантах система показывает все рекомендации и оставляет решение оператору. Профиль `tests/test_supplier_model.py tests/test_supplier_preview.py`: 103 passed; полная Python 3.12 регрессия: 2 089 passed, 2 skipped. Compileall, pyflakes и `git diff --check` прошли. Draft PR [#206](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/206); GitHub Actions прошли на SHA `507ad9637fdfd31f4669b0a031f97bc4033d1bb3` (оба Python 3.11/3.12 набора, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review). `main` не менялась.

## 2026-12-02 — блокировать выданные заказы без подтверждённых единиц миграции

Репетиция теперь отклоняет `delivered`/`completed` заказы, если legacy-запись не содержит явной связи со списанными единицами: такой перенос иначе мог бы отметить заказ выданным без истории выданного товара. Для обоих состояний тест сначала воспроизвёл прежний ложный успех, затем прошёл после исправления; временная SQLite при блокировке не создаётся. Целевой набор preflight/репетиции — 51 passed; полная Python 3.12 регрессия — 2 093 passed, 2 skipped. Compileall, целевой pyflakes и `git diff --check` прошли. PR #208 объединён в integration коммитом `e6a9713`; проверки PR и post-merge Actions на Python 3.11/3.12, PowerShell, Playerok smoke, CodeQL и Dependency Review прошли (runs `46858310344`, `46858355966`, `46858801454`, `46858793459`, `46858801783`, `46858801468`). `main` не менялась. Риск: правило намеренно блокирует старые записи без tombstones и требует ручного подтверждённого mapping до любого будущего импорта. Откат — убрать правило и регрессионный тест; безопаснее оставить блокировку до подтверждения пропущенных связей. Production данные не затронуты.

## 2026-12-02 — изолированная репетиция миграции в SQLite

Добавлены явная карта legacy→core соответствий и временная staging-репетиция: она создаёт schema v9 SQLite только в автоматически удаляемом каталоге, проверяет целостность и счётчики заказов, резервов и складских единиц, возвращает digest staging-файла и не раскрывает ID или пути. CLI доступна через `--migration-map`; исходники JSON не изменяются, а `production_ready` всегда `false`. Исправлено закрытие SQLite-соединений перед удалением каталога на Windows. Целевой набор preflight/репетиции: 49 passed; полная регрессия Python 3.12: 2 091 passed, 2 skipped; compileall, целевой pyflakes и `git diff --check` прошли. GitHub Actions PR #207 прошли Python 3.11/3.12, PowerShell syntax, Playerok smoke, CodeQL и Dependency Review; PR объединён в интеграционную ветку коммитом `eb6f5a6`. `main` не менялась. Риск: успешная локальная репетиция не подтверждает производственный источник, реальную карту соответствий или пригодность к cutover. Откат — удалить новый сервис, тест и CLI-флаг/роль источника, затем вернуть эти описания; production база и runtime не менялись.


## 2026-12-02 — проверять целостность vault при восстановлении без раскрытия

Добавлена явная локальная проверка одной защищённой партии: сверяются версия внешнего ключа, AEAD-теги всех единиц, формат содержимого и keyed HMAC receipt. Метод возвращает только количество проверенных единиц; не записывает материал в аудит, не возвращает plaintext и не меняет `material_released`. При ошибке проверка закрывается. Runtime не подключён. `tests/test_supplier_delivery_vault.py`: 26 passed; полный Python 3.12 набор: 2 085 passed, 2 skipped; compileall, целевой pyflakes и `git diff --check` прошли. Draft PR #202 создан; GitHub Actions run `46835769024`, CodeQL `46835768934` и Dependency Review `46835768924` прошли.

## 2026-12-02 — выделить Steam Trade adapter ответа

`bot.py` передаёт создание предложения через `services/steam_trade_adapter.py`: adapter вызывает внедрённый одноразовый transport и возвращает нормализованный исход классификатора. Проверка авторизации/резерва, получателя, FunPay lock и подтверждение ASF остаются в существующем потоке. Fake-тесты покрывают успех, HTTP 5xx без чтения тела, ошибку парсера без утечки текста и отсутствие повтора; модуль включён в manifest updater. Steam/FunPay целевой профиль — **381 passed**; полная Python 3.12 регрессия — **2 087 passed, 2 skipped**. `py_compile`, pyflakes для Steam-модулей, PowerShell updater integrity-тест и `git diff --check` прошли. GitHub Actions PR #199 прошли на Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review (runs `46829116860`, `46829116787`, `46829117006`). Реальные Steam запросы и передачу товаров не выполняли.

## 2026-12-02 — моделировать сбой Steam/выдачи до фиксации результата

Fake-адаптер выдачи теперь может прервать вызов исключением после начала попытки. Сквозной SQLite-сценарий повторно открывает базу, переводит прерванную выдачу и резерв в ручную проверку и подтверждает, что повторное событие не вызывает второй адаптер. Профиль `tests/test_local_shop.py tests/test_sqlite_trading_store.py`: **87 passed**; полный Python 3.12 набор: **2 100 passed, 2 skipped**. Compileall, целевой pyflakes и `git diff --check` прошли. Используются только синтетические данные.

## 2026-12-02 — привязать Steam web-сессию к настроенному профилю

Сохранённый `steamLoginSecure` теперь отклоняется до сетевой проверки, если профиль cookie расходится с `STEAM_ID`; новая авторизация блокируется до Steam Guard, если ответ не содержит совпадающий Steam ID. Это снижает риск смешать Steam-инвентарь и web-сессию разных профилей. Панель выбора Steam аккаунта пока меняет только профиль ASF; переключение web-сессий и полная multi-account выдача не реализованы. Steam session/auth/offer regression: **371 passed**; полный Python 3.12 regression: **2 086 passed, 2 skipped**. Реальная Steam авторизация и Trade Offers не выполнялись.

## 2026-12-02 — зафиксировать allowlist прав реестра плагинов

Реестр копирует allowlist расширенных прав при создании, чтобы последующее изменение исходного изменяемого набора вызывающим кодом не меняло политику уже созданного реестра. Чувствительные права по-прежнему всегда запрещены, а запуск кода плагинов отсутствует. Профиль plugin registry/preview: 32 passed; полная регрессия Python 3.12: 2 083 passed, 2 skipped; целевые pyflakes, compileall и diff-check прошли.

## 2026-12-02 — актуализировать состояние Supplier SDK и vault

Объединённая схема SQLite — v9. Защищённое хранилище шифрует материал поставщика, а тесты покрывают точный импорт и повтор, восстановление из тестовой копии с внешним keyring, проверку наличия нужных key ID, ротацию, повреждение, потерю ключа и атомарный отказ. Keyring может быть прочитан из переменной окружения только при явном вызове; он не подключён к runtime. LittleFox decoder принимает документированную строку `delivery_data` только для количества 1; многоединичный JSON-массив существует только в fake-поставщике и не считается контрактом LittleFox. Issue #150 остаётся открытым для эксплуатационной поставки/защиты keyring и подтверждения официального multi-unit формата. Реальные закупки и выдача не выполнялись.

## 2026-12-02 — атомарная конкуренция в fake-поставщике

Тестовая модель поставщика сериализует проверку остатка, приём идемпотентного заказа и списание синтетического остатка. Конкурентный regression с принудительным окном между проверкой и фиксацией доказывает: две заявки на последнюю единицу дают ровно один принятый заказ; второй получает отказ без заказа. Профиль fake-поставщика/магазина: 18 passed; полная регрессия Python 3.12: 2 082 passed, 2 skipped; целевые pyflakes, compileall и `git diff --check` прошли. Это относится только к fake-поставщику в `tests/fakes`; живые API, runtime и деньги не затрагиваются.

## 2026-12-02 — расширить read-only сверку миграции SQLite

Preflight принимает только явно переданную карту `asset_to_unit` и закрытую SQLite-копию без WAL/SHM. Он агрегированно сравнивает список FunPay order ID, явные соответствия legacy asset ID→SQLite unit ID, состояния складских единиц и состав резервов; запускает `quick_check` и `foreign_key_check`. Коды, ID и пути не выводятся. Импорт, миграции SQLite и runtime не вызываются; `готово_к_импорту` остаётся `false`, поскольку карта не подтверждает связь площадочного заказа с товаром или источник истины. Профиль: 43 passed; полная регрессия Python 3.12: 2 081 passed, 2 skipped. Compileall, целевой pyflakes и `git diff --check` прошли. PR #192 объединён в integration коммитом `69983f2567b7e53d438492ac5e7f4889e1ffbcd2`; post-merge GitHub Actions Python 3.11/3.12, PowerShell, Playerok smoke, CodeQL и Dependency Review прошли.

## 2026-12-02 — ручной зашифрованный снимок работающей SQLite

Утилита резервирования получила отдельную команду `create-sqlite`: SQLite Backup API создаёт согласованный снимок, включая подтверждённые WAL-транзакции; снимок проходит проверки целостности и шифруется существующим форматом архива. CLI требует явного `--online-confirmed`. Это ручная копия только одной базы, не затрагивает источник и не является автоматическим резервированием runtime. Профиль `tests/test_runtime_backup.py`: 18 passed; полная регрессия перед последующим этапом: 2 073 passed, 2 skipped. PR #191 объединён в integration; post-merge Actions на `020452cd5ca75e5473607cbc211e43a80c498dae` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review.

## 2026-12-02 — чувствительные права плагина нельзя переопределить allowlist

Манифест плагина теперь отклоняется для `secrets.read`, `financial.write`, `marketplace.write`, `payments.write`, даже если вызывающий передал эти значения в `разрешенные_права`. Allowlist остаётся только для собственных расширенных полномочий. Реестр по-прежнему не запускает код; изоляция плагинов не реализована.

## 2026-12-02 — предварительная проверка keyring для восстановления vault

`ЗашифрованноеХранилищеВыдачи.проверить_ключи_для_восстановления()` сверяет все key ID в импортных receipts и зашифрованных единицах с переданным внешним keyring, не расшифровывая материал. Без отсутствующих версий отчёт помечен готовым; при пропуске ключа перечисляет только ID версии. Это не проверяет правильность key bytes или тег AEAD. Runtime не подключён. После восстановления нужны `integrity_check` и изолированная проверка чтения; production keyring не использовался.

## Агрегаты legacy-статусов в migration preflight — 2026-12-02

- Read-only preflight показывает количества известных legacy-статусов и число неизвестных значений без раскрытия исходного текста. Это инвентаризация для будущей таблицы перехода; совместимость статусов не утверждается.
- Проверки на синтетических временных JSON: `tests/test_legacy_migration_audit.py` — 35 passed; pyflakes, compileall и diff-check прошли. PR #187 объединён в интеграционную ветку коммитом `cbd77d9`; post-merge Python 3.11/3.12, PowerShell, Playerok smoke, CodeQL и Dependency Review прошли.
- Импорт остаётся не реализован: preflight всегда сообщает `готово_к_импорту=false`, не открывает SQLite и не меняет runtime. `main` и рабочие данные не затронуты.
- Откат — удалить агрегатные поля отчёта, тест и пояснение в `docs/RECOVERY.md`, затем убрать этот блок.

## Проверки Playerok recovery outbox — 2026-12-02

- Добавлен тест гонки: изменение listing ID во время relay оставляет outbox ожидающим, а повторная доставка отправляет актуальный снимок без повторного GET площадки. Тест `/status` изолирован от файлов общего runtime-каталога, чтобы диагностика не зависела от порядка тестов.
- Проверки: профиль Playerok/status — 133 passed; после изоляции целевые status/recovery — 106 passed; полная регрессия Python 3.12 — 2 063 passed, 2 skipped; `pyflakes`, `compileall`, `git diff --check` прошли.
- PR #186 объединён в интеграционную ветку коммитом `a142225`. Post-merge GitHub Actions на этом SHA прошли: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. `main` остаётся на прежнем коммите; production-файлы и торговые операции не затронуты.
- Откат — удалить race-тест и fake `isfile` настройку вместе с этим блоком и соответствующей записью `docs/TESTING.md`; продуктовый код не менялся.

## Recovery-события Playerok повторно доставляются в ядро — 2026-12-02

- После read-only восстановления статуса сделки monitor публикует минимальный `DEAL_STATUS_CHANGED` callback в core inbox. В legacy ledger сохраняется `core_snapshot_sync_pending`; при ошибке callback маркер остаётся, и следующий запуск повторяет relay без дополнительного сетевого запроса. После успешного callback запись повторно проверяется под lock, и флаг очищается лишь при совпадении статуса, listing ID и количества.
- Охват: успешный read-only GET уже обновляет legacy JSON; теперь event/snapshot ядра получает повторяемую доставку. Резервирование, выдача, реальные API-записи и runtime данные не меняются.
- Профиль monitor/orders: 85 passed. Сквозной fake recovery → inbox → CAS snapshot прошёл, без operational-заказа/резерва. Полная регрессия Python 3.12 на совместной базе worker/recovery: 2 048 passed, 2 skipped; GitHub Actions Python checks, CodeQL и Dependency Review прошли. PR #185 объединён коммитом `0c3d6c2`; далее Steam PR обновлён поверх этого коммита.
- Риск: outbox маркер хранится в том же legacy ledger и требует работающего recovery monitor при следующем старте; отдельного worker для offline backlog нет. Откат — убрать relay и allowlist-поле, удалить тесты/документацию; переключение хранилища не затрагивается.
- Recovery relay и outbox включены в интеграционную ветку; `main` не менялась.

> Актуальный live-срез: 2026-12-03. Этот блок имеет приоритет над историческими
> записями ниже; старые записи сохранены как changelog/evidence history.

## Offline проверка резервной копии Supplier Vault — 2026-12-03

- Добавлен read-only CLI для закрытого SQLite schema v11: проверяет копию во временной директории, целостность SQLite, наличие key ID и AEAD/HMAC каждой защищённой партии; legacy поставки без шифрования закрывают проверку.
- Результат содержит только суммарные числа. Путь исходной базы, supplier/order ID, ключи и цифровой материал не выводятся. Исходный snapshot не открывается на запись и не меняется; runtime и реальные данные не используются.
- Целевой набор backup/vault/SQLite — **109 passed**; полный Python 3.12 набор — **2371 passed, 2 skipped**. Compileall, pyflakes изменённых файлов и `git diff --check` прошли.
- PR #238 на `82e93f6` объединён в интеграционную ветку как `7405233`; проверки PR и post-merge CI Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review прошли. `main` осталась на `b544c53`.
- Ротация одной партии уже поддерживалась. В обновлении 2026-12-03 добавлен fake-only пакетный helper; защищённая передача production key и его runtime-интеграция по-прежнему не реализованы. См. runbook в `docs/RECOVERY.md`.

## Пакетная ротация ключей Supplier Vault — 2026-12-03

- Добавлен явный метод `ротировать_все_поставки()`: сначала проверяет наличие legacy незашифрованных партий и криптографическую целостность каждой защищённой партии, затем вызывает существующую транзакционную ротацию по одной партии.
- Отчёт раскрывает только числа перешифрованных и уже актуальных партий. Если операция прервалась после части партий, повторный запуск пропускает уже активную версию и продолжает оставшиеся; тест также подтверждает, что повреждение второй партии обнаруживается до изменения первой.
- Профиль vault/import/fake-магазина/backup: **49 passed**; полный Python 3.12 набор: **2391 passed, 2 skipped**. Изменённые Python-файлы скомпилированы, целевой pyflakes и `git diff --check` прошли.
- Только временная SQLite и fake-ключи; метод не подключён к runtime. Перед будущим администрированием нужны остановленные импортёры, резервная копия с проверенным восстановлением и сохранение старых ключей до завершения проверки копий.

## Повторная регрессия общего статуса Playerok — 2026-12-03

- Состояние слушателя показано в общей панели на базе последнего доступного in-memory snapshot; внешние запросы и секреты не затрагиваются.
- На базе интеграции `974ca1c`: целевой профиль status/Telegram/Web — **90 passed**, полный Python 3.12 набор — **2365 passed, 2 skipped**. `compileall` и `git diff --check` прошли.
- PR #236 (`7b1f34d`) объединён в интеграцию как `a70d5a9`; GitHub показывает исходный PR #179 как merged. PR и post-merge Actions Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review прошли. `main` осталась на `b544c53`.

## Состояние слушателя Playerok в общей панели — 2026-12-02

- Общий read-only snapshot теперь включает Playerok в Telegram `/status`, кнопку проверки состояния и Web Dashboard. Состояние читается из памяти уже существующего monitor; никакие сетевые вызовы и обращения к секретам не добавлены.
- `listening` отображается как успешное состояние, `connecting`/`stopped` — предупреждение, `error`/`missing_dependency` — ошибка, отсутствующий или неизвестный статус — неизвестное состояние. Сырой текст ошибки SDK не включается в снимок.
- Проверки: `tests/test_system_status.py`, `tests/test_panel_status_commands.py`, `tests/test_web_dashboard_status.py` — 87 passed; полная Python 3.12 регрессия после обновления кода поверх интеграционной базы — 2 036 passed, 2 skipped. После этого в ветку вошли только документальные изменения PR #180; CI обновлённой ветки выполняется.
- Риск: состояние отражает память текущего процесса, не делает запрос доступности к Playerok и не подтверждает возможность торговых действий. Откат — вернуть правки `system_status.py`, `bot.py` и соответствующий регрессионный тест; рабочие ledger и настройки не затрагиваются.

## Выделение границ Steam Trade — 2026-12-02

- Создание Steam offer использует `services/steam_trade_transport.py`: фиксированный endpoint, один POST, без автоматического повтора и без журналирования формы/cookies.
- `services/steam_trade_response.py` — чистый классификатор HTTP/JSON результата: достоверный числовой offer ID передаётся на прежнее ASF confirmation, явный отказ остаётся `failed`, а timeout/408/409/429/5xx и неоднозначные ответы остаются `unknown`. Текст Steam не возвращается покупателю или в лог.
- `bot.py` по-прежнему проверяет независимого получателя и живой резерв непосредственно перед вызовом; FunPay lock удерживается через единственный POST. Сетевой exception handler и ASF confirmation остаются в отправителе.
- Новый модуль включён в updater deployment manifest. Regression полного набора сначала нашёл этот пропуск; после исправления тест deployment manifest и transport-профиль прошли.
- Профиль ответа + transport + FunPay: **365 passed**. Полный regression Python 3.12 после текущего изменения: **2 047 passed, 2 skipped**; включает updater deployment manifest. `compileall`, `git diff --check`, pyflakes новых файлов и `tests/test_update_bot_integrity.ps1` прошли.
- Целевой `pyflakes` для существующего `tests/test_funpay_orders.py` вывел unused-import warnings в старых местах (строки 5, 1256, 1288, 1327, 1572 и 5804); эти места не менялись. CI workflow игнорирует существующие unused-import warnings, но завершится ошибкой при undefined name.
- PR #182 на момент этого исходного среза был Draft; далее ветка обновлена поверх интеграции Playerok worker. Финальный статус указан в актуальной записи ниже.
- Проверки используют синтетические данные и fake HTTP callable; реальные offers, Steam-сессии и рабочие данные не затрагивались. Автовыдача не включалась.
- Откат нового среза — вернуть классификацию ответа в `send_trade_offer()`, удалить `services/steam_trade_response.py` и его тест, убрать manifest entry и связанные записи документации. Откат HTTP transport описан в changelog.
- После обновления Steam ветки поверх интеграционных PR #184 и #185 полный regression на совместном дереве: **2 062 passed, 2 skipped**. Steam transport/response профиль — 14 passed; compileall, целевой pyflakes Steam-модулей и `git diff --check` прошли. CI финального SHA выполняется.
## Фоновая сверка Playerok inbox — 2026-12-02

- Добавлен daemon worker с пакетами до 10 durable событий и интервалом 15 секунд. Он запускается только при настроенном Playerok или уже существующем файле БД ядра; повторный старт не создаёт дубликат, shutdown бота выставляет stop event и ждёт поток до 3 секунд. Ошибка создания потока не прекращает запуск остальных функций бота; логируются только класс ошибки.
- Worker использует read-only consumer: очередь и normalized CAS-снимки могут обновляться, operational-заказы, резервы, общий склад и выдача не затрагиваются. Реальные SDK/API не вызываются.
- До расширения lifecycle были выполнены профиль: 9 passed; целевые worker/consumer/adapter/updater проверки: 35 passed; полная регрессия: 2 042 passed, 2 skipped. После расширения lifecycle профиль — 11 passed, целевой набор — 39 passed с поддержкой `INITIAL_SYNC`, полная регрессия объединённой базы `py -3.12 -m pytest -q` — 2 046 passed, 2 skipped; `compileall`, `pyflakes` новых файлов и `git diff --check` прошли. GitHub Actions на обновлённом head прошли; runtime не запускался.
- Риски: worker сверяет только доступные inbox receipts; JSON-ledger и SQLite по-прежнему отдельные источники/записи, а production switching не выполнялся. Откат — удалить подключение worker, updater manifest entry, модуль, тест и документацию, без изменений схемы/рабочих ledger.
- PR #184 прошёл Python checks, CodeQL и Dependency Review и объединён в интеграционную ветку коммитом `462098b`; `main` не менялась.

## Начальная синхронизация Playerok в read-only ядро — 2026-12-02

- Событие `INITIAL_SYNC` для открытых сделок теперь проходит через минимальный нормализатор Playerok и durable inbox.
- Consumer повторно сверяет событие с legacy ledger и точным каталогом, записывает только CAS snapshot; заказ ядра, резерв и выдача не создаются, остаток остаётся свободен.
- Тесты Playerok adapter/consumer/monitor/orders/catalog: 136 passed. Полный regression Python 3.12: 2 035 passed, 2 skipped. GitHub Actions для кода `3f0303a`: Python checks run 1409, CodeQL run 148 и Dependency Review run 74 — success. PR #183 объединён в интеграционную ветку коммитом `388b2c0` после успешного CI актуального head.
- Terminal-сделки, изменённые startup recovery напрямую в JSON, теперь имеют повторяемый relay через outbox-маркер; синхронизация ядра не создаёт operational order/reservation/delivery.
- Реальный SDK, credentials, runtime и торговые операции не использовались. Откат: убрать `INITIAL_SYNC` из allowlist события и удалить его fake-тесты вместе с этой записью.

## Проверки защищённого склада и keyring — 2026-12-02

- PR #175 с изолированными fake-сценариями зашифрованной выдачи и восстановления объединён в интеграционную ветку коммитом `d0e10d8345de5c12d11d7b6753f0c48051447c8d`; post-merge Python checks, CodeQL и Dependency Review прошли (runs `46782535075`, `46782534850`, `46782534930`).
- PR #167 обновлён поверх этого интеграционного коммита и объединён коммитом `d30dacf14cae70a2afb3b01b3b1f1279808730fe`. После обновления профиль `tests/test_supplier_delivery_vault.py` — 22 passed; полный Python 3.12 набор — 2 033 passed, 2 skipped; `git diff --check` прошёл.
- GitHub Actions на обновлённой ветке прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review; post-merge проверки на `d30dacf` тоже прошли (runs `46783300622`, `46783300687`, `46783300609`, `46783697355`, `46783696946`, `46783696988`).
- Тесты используют только временную SQLite, синтетические материалы и фиктивные ключи. Runtime, production keyring, рабочие данные и внешние операции не затрагивались. Production-интеграция vault, независимое защищённое хранение ключей и подтверждённая многотоварная схема LittleFox остаются незавершёнными. `main` не менялась.

## Fake-поставка через защищённый склад — 2026-12-02

- Тестовая интеграция поставщика теперь требует отдельный vault и привязанный decoder; она больше не обходит защищённый путь генерацией обычных складских ID.
- Изолированный сценарий проходит `processing → delivered`, фиксирует импорт, имитирует сбой сразу после commit SQLite, повторно открывает журнал и склад, затем подтверждает идемпотентный импорт одной зашифрованной единицы.
- Дополнительный сценарий проходит `processing → delivered` с GET-восстановлением и импортирует две synthetic единицы через выделенную тестовую JSON-array схему; форма базового fake-поставщика и LittleFox decoder остаются без изменений.
- Fake-адаптер выдачи получает содержимое только через активный intent, вызывает авторизованное чтение vault и оставляет в аудите только факт доступа. Синтетический код отсутствует в журнале закупок и SQLite.
- Резервная копия SQLite после ротации ключа восстановлена с внешним keyring обеих версий; тест подтверждает расшифрование материалов и сохранение ID в резерве. Каталожный аудит повторяет атомарную замену файла при кратком `PermissionError` Windows, сохраняя отказ после исчерпания попыток.
- Профиль аудита и vault этого среза: 35 passed; полная регрессия на обновлённой интеграционной базе: 2 033 passed, 2 skipped. Post-merge CI PR #175 прошёл на Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review.
- Изменения ограничены тестовым стендом: реальные поставщики, runtime, рабочие данные, закупки и выдача не задействованы; автодоставка не менялась.
- Ограничения остаются: документирован только одноединичный `delivery_data`; runtime keyring и подключение vault к производственному worker не реализованы.

## Повторные и противоречивые строки Steam offer — 2026-12-01

- Строгая сверка сворачивает идентичные повторные строки `accepted` одного Steam offer в одно подтверждение; если повторные строки расходятся по получателю или количеству активов, offer не подтверждает завершение.
- До исправления helper возвращал дубликат одной записи заказа при повторной строке и принимал первую из противоречивых строк. После исправления профиль Steam offer — 22 passed; полный набор Python 3.12 — 2 028 passed, 2 skipped за 75,78 с.
- PR #170 объединён в интеграционную ветку коммитом `11f98ab`; post-merge runs `46675967942` (Python checks) и `46675967953` (CodeQL) прошли. Проверки PR #170 для Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review также прошли.
- Реальные Steam/FunPay запросы и рабочие данные не затрагивались; автодоставка остаётся выключенной. `compileall`, целевой `pyflakes`, `git diff --check` и аудит секретов выполнены перед публикацией ветки.

## Неоднозначная привязка Steam offer — 2026-12-01

- Строгая read-only сверка больше не выбирает произвольный заказ, если один Steam `offer_id` повторяется в нескольких записях ledger. Такой offer не может автоматически подтвердить завершение заказа.
- Регрессия была воспроизведена: до исправления helper возвращал одну из конфликтующих записей. После исправления профиль Steam offer — 20 passed; полный набор Python 3.12 — 2 026 passed, 2 skipped за 75,61 с. Реальные Steam-запросы и данные не использовались.
- `compileall`, целевой `pyflakes`, `git diff --check` и аудит отслеживаемых секретов прошли.
- PR #168 объединён в интеграционную ветку коммитом `496ad49`. Post-merge runs `46672025767`, `46672048842`, `46672024966`, `46672048868` и `46672048838` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review; `main` не менялась.
- `main`, Steam-сессии, JSON-ledger, резерв и выдача не изменялись. Автовыдача остаётся выключенной.

## GitHub Security CI — 2026-12-01

- PR #161 добавил CodeQL для Python, Dependency Review и расписание обновлений pip/GitHub Actions через Dependabot; изменения объединены в интеграционную ветку коммитом `1764fa5`.
- Post-merge GitHub Actions для `1764fa5` завершились успешно: runs `46659610682`, `46659610900`, `46659622724`, `46659622850` и `46659622881`; проверки Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review прошли.
- Secret Scanning, push protection и Dependabot security updates включены в настройках репозитория; на момент проверки открытых secret- и Dependabot-alerts не обнаружено. CodeQL и Dependency Review выполняются для PR; расписания CodeQL и Dependabot version updates зависят от нахождения workflow/configuration в default branch.
- Для `main` настроена защита: изменения только через PR, актуальная ветка и шесть проверок (`tests (3.11)`, `tests (3.12)`, `powershell-syntax`, `playerok-sdk-smoke`, `CodeQL / Python`, `Проверить изменения зависимостей`); force push и удаление запрещены. Правила подтверждены API GitHub и действуют для администратора. Число обязательных одобрений равно нулю.
- PR #162–#170 объединены в `codex/publish-local-changes-2026-11-30`; актуальный интеграционный SHA — `11f98ab`. Post-merge runs `46675967942` и `46675967953` прошли. PR #132 к `main` остаётся Draft; `main` остаётся на `b544c53`.

## Разрешения Plugin SDK — 2026-12-01

- Реестр манифестов теперь fail-closed для неподдерживаемых прав: по умолчанию допускаются только `catalog.read`, `orders.read`, `inventory.read`, `events.subscribe`; расширения требуют явного разрешения при создании реестра. Запрещённые секретные/финансовые/торговые права продолжают требовать того же явного разрешения и сами по себе не получают исполняемого доступа.
- Проверка реестра и предпросмотра: 24 passed; полный набор Python 3.12: 2 021 passed, 2 skipped. Модули плагинов не импортируются и не запускаются.

## Каталог модулей в Web Dashboard — 2026-12-01

- Локальный Web Dashboard теперь показывает read-only список до 30 plugin manifests, проверяет их тем же реестром, что Telegram, и использует `textContent` для вывода. Источник, SHA-256, журнал изменений и код плагина браузеру не передаются; ошибка манифестов не ломает общую сводку. Dashboard остаётся выключенным по умолчанию.
- Проверка панели/плагинов/админ-маршрутов/manifest: 95 passed; полный набор Python 3.12: 2 025 passed, 2 skipped. `compileall`, targeted pyflakes для `web_dashboard.py`, `plugin_preview.py` и тестов, а также `git diff --check` прошли.

## Dashboard + Supplier SDK integration — 2026-12-01

- Read-only web dashboard объединён с Supplier SDK; общий SQLite store имеет схему v9 с обоими видами идемпотентных поступлений, импортом поставок и шифрованным материалом.
- Проверены переходы от двух вариантов схемы v7. Журнал LittleFox совмещает durable cooldown с арендой запроса и fencing; клиент не подключён к runtime, закупка выключена.
- Полная локальная регрессия до decoder LittleFox: 2 006 passed, 2 skipped. PR #146, #156 и #159 объединены в `codex/publish-local-changes-2026-11-30`; PR #159 завершился merge commit `90bd3cd`. Post-merge runs 46654861547 и 46654870626 прошли на Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Защищённый decoder сверяет поставщика, внешний товар и ID схемы до разбора. `ДекодерПоставкиLittleFox` сохраняет подтверждённую строку `delivery_data` целиком как одну складскую единицу только при quantity=1. Для quantity > 1 форматное разделение не документировано и импорт отклоняется. Профиль decoder/vault/import/purchase/HTTP fake: 71 passed; полный набор Python 3.12: 2 016 passed, 2 skipped; `compileall`, `pyflakes` и `git diff --check` прошли. Decoder и vault не подключены к runtime.
- Проверка и восстановление офлайн-копии теперь валидируют SQLite `integrity_check` и `foreign_key_check` до публикации; повреждённый архив не создаёт конечный каталог. Профиль — 15 passed, полный набор Python 3.12 — 2 008 passed, 2 skipped; `compileall`, `pyflakes` и `git diff --check` прошли. Python 3.11 локально недоступен; production-копии не использовались.

Поставщики: общий read-only каталог сохраняет оптовые ступени LittleFox и может показать применимую цену по объёму. G-Engine OpenAPI требует proprietary/согласованные условия и IP allowlist; интеграция не выполняется до подтверждения доступа.

### Оптовые ступени LittleFox — 2026-12-01

- `supplier_model.py` хранит типизированные ступени с порогом количества, ценой в валюте ответа и точными копейками. Ступени сортируются; повторные пороги, невалидные суммы и валютные конфликты отклоняются. `цена_для_количества()` выбирает наибольший порог, не превышающий заказанное количество.
- `LittleFoxCatalogAdapter` нормализует `wholesale_tiers` из официального каталога. Для RUB цена должна точно совпадать с `unit_price_kopeks`; некорректная запись блокирует весь результат без частичного каталога. Telegram-предпросмотр показывает максимум три ступени на товар.
- DRY RUN сравнение принимает тот же формат `wholesale_tiers` в отдельном `supplier_candidates.json`, пересчитывает себестоимость/прибыль на заданный объём и показывает применённый порог. Автоматической синхронизации каталога с файлом кандидатов нет.
- Профиль поставщиков и каталога: 264 passed; полный regression Python 3.12: 1 908 passed, 2 skipped за 81,54 с. Compileall, pyflakes затронутых Python-файлов и `git diff --check` прошли. Запросы к API поставщикам, закупки, импорт и production изменения не выполнялись.
- Откат — удалить класс `СтупеньОптовойЦены`, поле/метод `ТоварПоставщика`, mapping `wholesale_tiers` и отображение tier-цен; рабочие данные не затрагиваются.

### Изолированное защищённое хранилище поставок — 2026-12-01

- Добавлен `services.supplier_delivery_vault.py`: явный decoder формата конкретного товара, AES-GCM с AAD, случайные opaque UUID, HMAC idempotency, 32-байтовый ключ только извне и версия ключа в БД.
- SQLite schema v8 атомарно связывает товарные ID, ciphertext, nonce и журнал импорта; миграция v7→v8 сохраняет старые товары, поставки и резервы. Уникальность `(key_id, nonce)` защищает от повторного GCM nonce; проверка целостности обнаруживает недостающие записи.
- Расшифрование требует callback авторизации и активного durable delivery intent `sending`; SQLite атомарно разрешает раскрыть материал только одному caller для одного intent. Повторное чтение/повтор после сбоя запрещены и требуют ручной сверки. Попытки доступа логируются без содержимого. Ротация шифрует партию новой версией ключа, сохраняя unit IDs.
- Целевой набор vault/импорта/SQLite: 77 passed. Полная регрессия Python 3.12: 1 928 passed, 2 skipped за 80,51 с; `pyflakes`, `py_compile` и `git diff --check` прошли. GitHub Actions run [`46629199573`](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46629199573) на `d14b13b` прошёл все четыре job: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke. Реальные поставщики, runtime keyring и выдачи не вызываются.
- Загрузчик внешнего keyring `настройка_keyring_из_окружения()` принимает только ограниченную JSON-конфигурацию, обнаруживает повторные поля, строго декодирует 32-байтовый Base64, скрывает mapping из `repr` и не читает env до явного вызова. Профильный набор vault/импорт/SQLite: 83 passed за 1,91 с; полная регрессия Python 3.12: 1 934 passed, 2 skipped за 68,29 с. `pyflakes`, `py_compile` и `git diff --check` прошли. GitHub Actions run [`46633962409`](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46633962409) для `2678be1` завершился успешно: все четыре job прошли. Runtime не подключён.
- G-Engine v2.1 docs проверена: перечислены ключевой каталог и операции заказов, но источник указывает proprietary/internal-only доступ и запрет использования вне согласованных условий. Доступ/allowlist этого проекта не подтверждён; endpoint не вызывался, адаптер не создан. Трекинг: [Issue #153](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/153).
- Это внутренний SDK-контракт, не sandbox: не подключать к недоверенным in-process плагинам. `настройка_keyring_из_окружения()` строго загружает внешний keyring по явному вызову, не создавая/не сохраняя ключи. Узкий LittleFox decoder для quantity=1 реализован; защищённая доставка env-секрета, runtime keyring, backup/restore процедуры внешних ключей и контракт для quantity > 1 ещё не реализованы. Работа продолжается в Issue #150.

### Изолированный HTTP-клиент закупки LittleFox — 2026-12-01

- Добавлен `supplier_littlefox_http.py`: один явный вызов делает ровно один документированный POST либо GET по закреплённому `https://littlefox-api.ru/api/v1`; токен передаётся только конструктору, редиректы запрещены, ответ ограничен 2 МиБ и общим сроком чтения 90 секунд.
- POST требует заранее зарегистрированный план в явном SQLite-журнале. Неопределённый ответ переводит операцию в `recovering`, сохраняет допустимый ID заказа и не повторяет запрос автоматически. Продолжение берёт тело/ключ только из журнала; известный ID опрашивается GET не чаще раза в 5 секунд.
- Журнал закупки обновлён до schema v2: добавлены durable интервал последнего запроса и эксклюзивная аренда с fencing token. Одновременные callers блокируются; устаревший процесс не может освободить новую аренду. Миграция v1→v2 сохраняет текущие заказы.
- Перед первым POST клиент перечитывает состояние журнала под эксклюзивной арендой. Снимок `prepared`, полученный конкурентом до завершения неопределённого первого запроса, не может запустить POST в обход recovery/rate gate.
- Успешная выдача возвращается только как проверенный `ОтветЗакупки`; `delivery_data` не логируется и не попадает в журнал. Поставщик не вызывает импорт в общий склад.
- Проверка fake HTTP и журнал/контракт/updater: 74 passed. Полная регрессия Python 3.12 на актуальном коде: 1 914 passed, 2 skipped за 82,34 с. `pyflakes`, `py_compile` и `git diff --check` прошли. GitHub Actions run [`46622081319`](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/46622081319) на `0b57cb3` успешно завершил все четыре job: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Модуль включён в deployment manifest, но не подключён к Telegram/runtime. POST выключен по умолчанию; включить его должен только владелец после отдельного решения. Автоматические вызовы запрещены.

### Идемпотентный импорт подтверждённой поставки — 2026-12-01

- Добавлен `services.supplier_inventory`: он принимает только нормализованный `ОтветЗакупки` в состоянии `delivered`, точный supplier product ID mapping и последовательность складских единиц. Разбор сырого `delivery_data` не выполняется.
- SQLite schema v7 добавила уникальный журнал `supplier_inventory_imports` и связь каждой единицы с поставкой; schema v8 расширяет его зашифрованным материалом и версиями внешнего ключа. Запись журнала, связь, аудит и добавление единиц выполняются в одной транзакции. Точный повтор ничего не добавляет; повтор order ID с другой привязкой/содержимым и коллизия unit ID отклоняются без частичных записей.
- Fake-магазин теперь проверяет сквозной сценарий: закупка тестового поставщика с durable journal → подтверждённый ответ → общий SQLite склад; повторный импорт не дублирует единицу.
- Аудит содержит только идентификаторы поставщика/заказа, SKU и количество; unit IDs и digest набора в audit details не попадают. Миграция v6→v7 проверена с сохранением существующего склада и резерва.
- Проверка: импорт/SQLite/закупка/fake-магазин — 116 passed; полный Python 3.12 набор — 1 899 passed, 2 skipped за 82,06 с. Compileall, pyflakes затронутых Python-файлов и `git diff --check` прошли. GitHub Actions run 46615116088 на a73bdcf прошёл Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Runtime, обновлятор, HTTP-покупка, credentials, legacy ledger и production база не подключались и не менялись. Откат — удалить модуль импортёра, метод SQLite, migration v7, тесты и соответствующие документационные записи; branch-local тестовые базы не используются runtime.

## Срез торгового ядра 3.0 — 2026-11-30

### Синтетический поставщик для тестового магазина — 2026-12-01

- Добавлен изолированный tests/fakes/supplier.py: синтетический каталог, GET заказа, создание заказа с идемпотентным ключом, отказ до принятия, потеря ответа после принятия и ограниченное списание только тестового остатка.
- Добавлен локальный тестовый поток: он регистрирует план и фиксирует processing до вызова fake-поставщика, переводит неопределённый ответ в recovering, а после reopen выбирает сохранённый POST или GET. Терминальную операцию нельзя отправить повторно через этот поток.
- Проверен recovery-сценарий: fake принимает заказ и теряет ответ, после повторного открытия SQLite восстанавливается исходный POST с тем же телом и ключом; fake возвращает прежний ID без повторного списания. Отдельно проверены GET по закреплённому ID и переход processing→delivered без создания второго заказа.
- Проверка: fake и контрактный набор — 71 passed; полный regression — 1 891 passed, 2 skipped за 82,59 с. Compileall и diff-check прошли.
- Fake не подключён к updater или runtime; внешние API и финансовые действия не выполняются.

### Durable журнал закупки LittleFox — 2026-12-01

- Добавлен изолированный `supplier_purchase_journal.py` на SQLite: заранее сохраняет план закупки, ключ идемпотентности, product/quantity/max-total, цену-котировку и текущее состояние; API key, сырой ответ и `delivery_data` не сохраняются.
- Точный replay возвращает прежнюю запись; повторное использование ключа с изменёнными параметрами блокируется. Конкурентная регистрация сериализуется через `BEGIN IMMEDIATE`; provider order ID уникален и после записи не переназначается; терминальный статус не регрессирует.
- После reopen журнал восстанавливает прежнее тело и ключ: без ID формирует повторный POST с тем же ключом, с известным ID — GET с интервалом 5 секунд. HTTP-клиент описан в более позднем актуальном срезе выше.
- Проверка журнала: 7 тестов покрывают restart, idempotency, конфликт, терминальные статусы, redaction, защиту схемы и конкуренцию. Профильный набор поставщика/журнала/updater/HTTP/model: 124 passed; полный regression: 1 880 passed, 2 skipped за 81,38 с. Compileall, `git diff --check` и PowerShell parser прошли.
- Путь задаётся явно; журнал не подключён к runtime. Операции, склад и реальные данные не менялись.

### LittleFox DRY RUN контракты закупки — 2026-12-01

- Добавлен `supplier_purchase.py` без HTTP и файлового IO: построение ограниченного DRY RUN плана, нормализация LittleFox статусов, проверка соответствия ответа плану и чистое описание восстановления прежней операции.
- Проверяются диапазоны `Idempotency-Key`, товара, quantity, stock и `max_total_kopeks`; delivery data допускаются только при `delivered` и скрыты из `repr`.
- По официальной документации LittleFox неизвестный ID означает повтор POST с тем же телом и ключом; известный ID — GET не чаще одного раза в 5 секунд. Реальный POST/GET заказа не реализован и не вызывался.
- Проверки: 23 контрактных теста и deployment manifest включены в профильный набор — 117 passed; полный regression — 1 873 passed, 2 skipped за 74,33 с. Compileall, `git diff --check` и PowerShell parser прошли. GitHub Actions run `46580186981` для коммита `132a622` завершился успешно: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, проверки репозитория и зависимостей.
- Ограничения: mock-поставщик в fake-магазине, сетевой adapter, интеграция состояний с очередью и применение подтверждённого результата к складу остаются следующими задачами. Закупки и runtime не выполнялись.

### Durable очередь задач — 2026-12-01

- Добавлен `services/sqlite_task_queue.py`: прикладная реализация `ОчередьЗадач` поверх проверенного SQLite durable inbox v5 без изменения schema и без подключения к runtime worker.
- Локальный fake-магазин переключён с прямых вызовов inbox на `SQLiteОчередьЗадач`, включая enqueue, claim, ACK, defer, manual-review и recovery; real marketplace/runtime handlers не менялись.
- Поддержаны source namespace, идемпотентная постановка нормализованного события, lease claim/fencing, продление, завершение, defer, ручная проверка и возврат только истёкших claims. Произвольный payload и исполнение задач отсутствуют.
- Синтетические проверки очереди/SQLite ядра: 68 passed; полный набор: 1 841 passed, 2 skipped. Compileall и `git diff --check` прошли. Тесты подтвердили restart persistence, дедупликацию, повтор после defer и отказ stale claim.
- Риск: production worker и интеграция с адаптерами не добавлены; очередь не имеет права на внешние операции. Откат — удалить модуль очереди, тесты и соответствующие записи документации; runtime не менялся.

### Durable retry schedule — 2026-12-01

- Схема SQLite обновлена до v6; `marketplace_events.available_at` хранит момент следующего claim. Миграция v5→v6 задаёт существующим pending событиям `available_at=0`, поэтому они остаются доступными без задержки.
- `ТорговоеСобытие.попытка` отражает долговечно сохранённое число claim; `SQLiteОчередьЗадач` рассчитывает экспоненциальный backoff по умолчанию 1→2→4 секунд с пределом 300 секунд. Задержки можно настроить; fake-магазин задаёт 0, чтобы тестовые события можно было немедленно повторять.
- Тест с управляемыми часами подтвердил отсутствие claim до `available_at`, сохранение расписания после переоткрытия БД и capped retry; migration test подтвердил immediate availability v5 receipts. Профильный набор SQLite, queue, fake-магазина и Playerok: 83 passed; полный набор: 1 847 passed, 2 skipped за 66,58 с. Compileall и `git diff --check` прошли.
- Перед v5→v6 должны быть остановлены все старые writer-процессы v5: они не проверяют `available_at` и могут нарушить backoff. Runtime SQLite не мигрировалась, deployment updater не запускался. CI будет указан после фактического запуска.

### Playerok consumer использует контракт очереди — 2026-12-01

- `PlayerokInboxConsumer` принимает очередь ядра и по умолчанию создаёт `SQLiteОчередьЗадач` с namespace `Playerok`. Consumer отказывает при namespace другой площадки.
- Recovery, claim, завершение, defer и ручная проверка receipt проходят через контракт очереди; нормализованный заказ по-прежнему сверяется с legacy ledger и точным каталогом, CAS snapshot остаётся отдельным от operational orders/склада/выдачи.
- Добавлен queue consumer regression и проверка deployment manifest. Первый полный прогон обнаружил пропущенный `services/sqlite_task_queue.py` в `$ApplicationFiles`; файл внесён в манифест, updater не запускался. После исправления: 24 профильных теста прошли; полный regression — 1 844 passed, 2 skipped за 66,54 с; PowerShell parse, compileall и `git diff --check` прошли.
- Риск: consumer не является production worker и не переключает источник истины; updater/runtime не запускались. Откат — вернуть прямые inbox вызовы, удалить тесты и убрать файл очереди из deployment manifest.

### Конкурентный общий склад FunPay/Playerok — 2026-12-01

- Fake-магазин принимает имя namespace площадки, сохраняя `FakeMarket` по умолчанию.
- Добавлен конкурентный сценарий с двумя экземплярами SQLite-хранилища и отдельными очередями FunPay/Playerok, которые обрабатывают заказ на одну последнюю единицу общего SKU. Проверено ровно одно успешное резервирование/выполнение fake-выдачи; второе событие безопасно отложено из-за недостатка товара, целостность базы сохраняется.
- Фокусные тесты fake-магазина и очереди: 15 passed; полный regression: 1 842 passed, 2 skipped за 66,47 с. Compileall и `git diff --check` прошли.
- Сценарий использует временную тестовую SQLite-базу и локальные fake-адаптеры. Он не подключает FunPay/Playerok handlers и не меняет legacy ledger, runtime или production склад.
- Остаточный риск: конкурентная гарантия подтверждена только для изолированного SQLite-ядра; live-переходы требуют подтверждённого mapping и отдельной миграционной сверки. Откат — удалить параметр namespace и тест, затем убрать этот раздел и запись changelog.

### Recovery после потери ACK доставки — 2026-12-01

- Добавлен fake-магазин сценарий: доставка уже записана как `delivered`, но ACK очереди теряется; после истечения lease receipt восстанавливается и повторно приходит от fake-площадки.
- Сохранённая попытка выдачи предотвращает второй вызов адаптера; проверены один первоначальный fake-вызов, ноль вызовов после перезапуска и целостность SQLite.
- Проверка использует управляемые часы и временную базу, без внешнего IO; production код и runtime не менялись.

### Состояние интеграционной ветки — 2026-12-01

- PR #139 (проверка согласованности отмены/возврата fake-магазина) включён в `codex/publish-local-changes-2026-11-30`, merge commit `d4bde0e1602e9f0f8b51492466a44f58452c6559`.
- PR #140 (сброс старого heartbeat при ошибке read-only ping FunPay) включён в ту же ветку, merge commit `5ab7aa16e1382d6b9db1ec5e064982c62a5a65b2`. Обновлённая база успешно прошла run `46513984078` и `46513990776`; merge push прошёл run `46514817250` и `46514833831`.
- `main` на момент проверки осталась на `b544c533a93beb1bd37ac918ea5878f902d05a90`.

### Исправление состояния панели Playerok — 2026-12-01

- Панель Playerok падала даже на корректном журнале из-за недостижимого присваивания `orders`; после ошибки initial sync показывала ложное «поток событий продолжает работать», хотя монитор корректно не запускает listener.
- Присваивание списка заказов перенесено в успешную ветку чтения, сообщение теперь указывает, что listener остановлен и поток не запущен; комментарий обработки неполной сверки приведён в соответствие с кодом.
- Фокусные тесты `tests/test_playerok_monitor.py`, `tests/test_playerok_inbox_consumer.py`, `tests/test_catalog_command.py`: 89 passed. Полный набор Python 3.12: 1 841 passed, 2 skipped за 67,04 с. GitHub Actions push run `46515685765` и PR run `46515699289` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke и проверки безопасности репозитория. Откат — вернуть правки `bot.py`, `playerok_monitor.py`, тестов и документации; внешние операции, секреты и runtime-данные не затронуты.

### Свежесть read-only статуса FunPay — 2026-12-01

- Ошибка проверки FunPay теперь очищает `last_ping_monotonic` вместе со статусом online. Старый успешный heartbeat больше не может выглядеть свежим после timeout, HTTP-ошибки, некорректного ответа или отсутствующей конфигурации.
- Набор `tests/test_funpay_readonly_commands.py`: 67 passed. Полный набор Python 3.12: 1 840 passed, 2 skipped за 66,18 с. Проверки работают на fake HTTP и не меняют Golden Key, настройки либо состояние лотов.
- Риск: состояние остаётся памятью процесса и требует нового успешного ping после перезапуска. Откат — вернуть правку `bot.py`, регрессию и эту документацию; secrets, runtime данные и реальные операции не затронуты.

### Проверка подтверждения отмены/возврата fake-магазина — 2026-12-01

- События `cancelled` и `refunded` теперь освобождают резерв только при совпадении типа события с состоянием того же снимка заказа. При расхождении inbox-событие переводится на ручную проверку, а резерв и единицы склада остаются заблокированы.
- Добавлены регрессии для противоречивых отмены и возврата; существующие положительные сценарии используют явные terminal-снимки. Тест сначала воспроизвёл дефект на прежнем коде (2 failed), после исправления fake-магазин прошёл 23 теста.
- Полная регрессия Python 3.12: 1 840 passed, 2 skipped за 65,89 с. CI после merge предыдущего PR #138 подтверждён: run `46510859242` успешно завершён; `main` осталась на commit `b544c533a93beb1bd37ac918ea5878f902d05a90`.
- Риск остаётся в том, что это изолированный fake-магазин, а не live-адаптер площадки. Откат — вернуть правку `tests/fakes/local_shop.py`, новые/уточнённые тесты и эту запись документации; runtime и торговые данные не меняются.

### Интеграционное состояние — 2026-12-01

- PR #135 включён в `codex/publish-local-changes-2026-11-30`; commit `a317d90` прошёл run `46500858942`: регрессия Python 3.11/3.12, аудит зависимостей, PowerShell syntax и Playerok SDK smoke.
- Связанная задача #134 закрыта. Импорт SQLite, переключение runtime, подтверждение live-источников и recipient incident остаются незавершёнными.

### Событие ожидания оплаты fake-магазина — 2026-12-01

- Добавлено синтетическое событие `payment_pending`: оно завершается без создания operational-заказа, резерва и вызова выдачи. Последующее согласованное `paid` событие проходит прежний SQLite flow.
- Противоречивое `payment_pending` отправляется в ручную проверку. Снимки fake-заказа выбираются по ID события, чтобы заранее поставленные в очередь события не подменяли снимок друг друга. Для `paid` проверяется допустимое состояние даже при уже существующем резерве; поздний `payment_pending` после создания operational-заказа направляется в ручную проверку.
- Переход receipt теперь проверяется: истёкшая аренда возвращает явный результат, не подтверждая событие. Регрессионный прогон fake-магазина — 21 passed, включая падение после сохранения результата выдачи до ACK receipt: восстановление подтверждает точный повтор без повторного вызова адаптера.
- До исправлений ревью: fake-магазин и SQLite unpaid-reservation сценарий — 15 passed; полный набор — 1 829 passed, 2 skipped. После исправлений: целевой fake-магазин — 19 passed; SQLite + fake-магазин + поставщик — 158 passed; полный набор с Python 3.12 — 1 838 passed, 2 skipped за 67,32 с при отключённой автозагрузке сторонних pytest-плагинов. `compileall`, targeted `pyflakes` и `git diff --check` прошли. Отдельный платёжный шлюз, реальные оплаты и live-выдача не подключены; GitHub Actions run `46509980492` для PR #138 прошёл Python 3.11/3.12 regression, аудит зависимостей, проверки репозитория, PowerShell syntax и Playerok SDK smoke.
- Откат: вернуть коммит с исправлением fake-магазина и коммит `38e5ed1`, удалив связанные fake-сценарии и записи документации; production runtime и торговые данные не меняются.

### Симуляция read-only поставщика в fake-магазине — 2026-12-01

- Добавлен `ЛокальныйПоставщик` только для тестов; он реализует существующий read-only контракт каталога и не имеет закупочного метода.
- Подтверждено на настоящем SQLite-ядре: каталог поставщика не пополняет общий склад; событие площадки `paid` при отсутствии локального товара откладывается и не запускает выдачу. Ошибка/таймаут каталога остаётся явным состоянием ошибки.
- Фокусные проверки `tests/test_local_shop_supplier.py`, `tests/test_local_shop.py`, `tests/test_supplier_model.py`: 40 passed. Полная регрессия: 1 792 passed, 2 skipped. Отдельный платёжный шлюз, реальные закупки и импорт в склад не моделируются; P11 остаётся частично незавершённым.
- Workflow Python checks теперь запускается для PR в любые base-ветки и для push в `codex/**`; это позволяет проверять Draft PR в интеграционную ветку без обхода защиты `main`.
### Предварительная read-only проверка legacy-миграции — 2026-12-01

- Добавлены `services/legacy_migration_audit.py` и `scripts/audit_legacy_migration.py`: проверка работает только на двух явно указанных JSON-источниках, отвергает symlink, нестабильный/повреждённый/слишком большой файл и дубли JSON-ключей.
- Проверяются структура FunPay ledger, известные статусы, обязательность reservation для активных состояний, уникальность Steam asset ID, совпадение `total_cards`, конфликты резервов/списанных единиц и отсутствие зарезервированных asset ID в кэше доступного инвентаря.
- Отчёт содержит агрегаты, роли/размер/SHA-256 источников и безопасные коды препятствий; пути и значения ledger не раскрываются. Любой результат остаётся `только_проверка`, `готово_к_импорту=false`; SQLite, runtime JSON, резервы, цены и внешние API не затрагиваются.
- FunPay lot→product mapping не подтверждён, recipient mismatch остаётся ручным gate, importer и production backup/restore evidence отсутствуют. Этот preflight — только подготовительная валидация, не миграционный dry run и не разрешение cutover.
- Legacy preflight сравнивает резервы с кэшем доступных активов: runtime удаляет зарезервированные ID из этого кэша, поэтому ожидается отсутствие резервов, а препятствием является их повторное присутствие среди доступных.
- Read-only проверка среды: PID из heartbeat совпал с активным Python-процессом; его старт позже даты задокументированного recipient incident. `CardBot - AutoStart` выключена, `CardBot - Watchdog` работает. Это подтверждает последующий запуск процесса, но не исход recipient/offer и не разрешает изменять заказ или резерв. В `C:\CardBot` не найден FunPay ledger; checkout ledger с incident записью не подтверждён как source of truth.
- Проверки после повторного ревью: целевые тесты — 35 passed; полный набор с coverage — 1 825 passed, 2 skipped; покрытие 90% при пороге CI 75%. Compileall, targeted pyflakes по новым файлам и `git diff --check` прошли. Проверка файлов рассчитана на стабильные доверенные локальные копии и не обещает защиту от синхронной подмены каталогов атакующим. GitHub Actions run `46494471756` для commit `0dcb05f` завершился успешно: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke и repository safety checks.
- Откат среза: удалить новые `services/legacy_migration_audit.py`, `scripts/audit_legacy_migration.py`, их тест и связанные разделы документации; runtime данные не менялись.

### Продолжение: durable snapshot заказа Playerok — 2026-12-01

- SQLite schema v4 добавляет отдельную таблицу `marketplace_order_snapshots`. Она хранит нормализованное внешнее состояние и CAS-ревизию, не связанную с operational `orders`, складом, резервом или выдачей.
- Playerok inbox consumer сначала сверяет событие с legacy ledger и точной привязкой каталога, затем CAS-сохраняет snapshot и только после этого завершает receipt. CAS-конкуренция откладывает receipt, конфликт неизменяемой идентичности уходит в ручную проверку. Повтор уже сохранённого состояния идемпотентен; устаревший/недопустимый переход не перезаписывает более новое состояние; manual review, delivery uncertainty и terminal состояния защищены.
- Миграции v1→v2→v3→v4 идут транзакционно; production JSON-ledger не переносился. Релевантные тесты: SQLite store + Playerok consumer — 55 passed. Проверены миграции, CAS revision, stale/недопустимые переходы, terminal/manual locks, identity conflict, idempotent повтор и отсутствие воздействия на operational orders/резервы. Полный regression: 1 782 passed, 2 skipped, покрытие 90%; Actions run `46473125977` на `555ef8c` прошёл все четыре jobs (Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke).

### Продолжение: lease и fencing для inbox — 2026-12-01

- SQLite schema v5 назначает UUID token и TTL 60 секунд (настраиваемый до 3600) каждому inbox claim; продление доступно только текущему владельцу. ACK/manual-review/defer отклоняются без действующего token и до `lease_until`.
- Recovery возвращает только истёкшие claims, поэтому параллельный worker не забирает активную работу; поздний token старого worker не может изменить состояние после reclaim. v4 processing claims без владельца мигрируются обратно в pending с аудитом.
- Часы читаются только после получения SQLite write-lock, чтобы ожидание блокировки не позволяло продлить устаревшую аренду и не расходовало срок нового claim. Playerok consumer выполняет source-scoped recovery перед чтением очереди; потерявший token worker получает отказ без прерывания batch.
- Проекция Playerok `paid → sent → confirmed` проходит допустимые переходы снимка. Перед запуском schema v5 все процессы с кодом v4, способные писать в ту же БД, должны быть остановлены: старый код не понимает fencing token.
- Дополнительная проверка конкурентной блокировки: ACK после ожидания SQLite write-lock отклоняется, если lease истёк до освобождения lock. Неподтверждённый или недопустимый переход snapshot не подтверждает receipt.
- Повторный полный regression после исправлений: 1 790 passed, 2 skipped за 83,96 с; покрытие 90% (25 009 statements, порог 75%). Фокусный SQLite + Playerok consumer + marketplace projection: 83 passed. `compileall` для services/tests и `git diff --check` прошли. Actions run `46479344954` на `cd64673` прошёл все jobs: Python 3.11/3.12, проверка зависимостей, PowerShell и Playerok SDK smoke.
- Фокусный прогон SQLite + Playerok consumer + fake-магазин: 70 passed; schema v1→v5 сохраняет резервы и единицы. Полный regression: 1 787 passed, 2 skipped за 85,05 с; покрытие 90%. Фокусные pyflakes, compileall и `git diff --check` прошли. Репозиторный pyflakes scan показал существующие unused-import/redefinition предупреждения в нетронутых файлах; undefined-name диагностики далее сверяются по CI gate. Actions run для текущего commit будет указан после фактического запуска.
- Межузловая работа, clock skew/изменение системного времени и SQLite на сетевой файловой системе не проверялись; этот срез подтверждает lease coordination для процессов на локальном SQLite-файле; `test_separate_processes_claim_distinct_events_from_same_sqlite_file` проверяет конкурентный claim двумя Windows spawn workers. Recovery Steam delivery intent по-прежнему требует singleton.
- FunPay lot identity остаётся BLOCKED: в upstream Cardinal commit `ca8faf3c` `event.lot_id` вычисляется по совпадению описания лота с `order.description`; модели `OrderShortcut` и `Order` не объявляют отдельного lot ID, а parser `/api/orders/get` его не извлекает. Фактический raw payload не исследован — неизвестные parser'у ключи могут существовать. До безопасной redacted fixture/schema или официального контракта bridge остаётся read-only candidate без product mapping, резервирования и выдачи. Подробности — в [REFERENCE_ANALYSIS.md](REFERENCE_ANALYSIS.md).
- Issue #133 был добавлен в GitHub Project `Steam Bot Development` со статусом «Запланировано»; после аудита статус обновлён через веб-интерфейс на «Заблокировано». OAuth scope локального `gh` token не менялся.
- Документация плагина FunPay Cardinal переведена на русский; ограничения неподтверждённого lot ID и отключённой отдельной настройки автовыдачи сохранены.
- По проверенному перечню обязательной документации добавлены отсутствовавшие Plugin SDK, Supplier SDK, Deployment, Security, Reference Analysis, Recovery и ADR. Документы описывают только фактические функции и ограничения.

- Каталог товаров хранит явные `playerok_item_id` и `playerok_sets_per_item` (1/5), проверяет уникальность listing ID и сохраняет совместимость с каталогами без этих полей. Администратор может задать/удалить локальную привязку командой `/catalog_playerok_bind`; операция аудируется и не изменяет лот Playerok. Существующие env ID остаются без изменений.
- Добавлен чистый resolver Playerok → общий контракт заказа: он принимает только точное `item_id`, требует единственное совпадение в каталоге и равенство `sets` настроенному размеру. Неизвестный/отсутствующий item ID, повторная привязка и рассогласование количества отклоняются fail-closed; resolver не изменяет ledger и не запускает резерв/выдачу.
- Telegram-команда `/playerok_core_preview deal_id` читает сохранённый Playerok ledger и каталог, чтобы показать read-only проекцию сделки в общее ядро либо причину ручной проверки.
- Callback Playerok после успешной записи legacy ledger передаёт только нормализованное событие в SQLite durable inbox. Event ID детерминированно хеширует deal ID + тип callback + статус; raw payload, item title, chat ID, сообщение и trade URL не копируются. Read-only consumer сверяет event с сохранённым ledger и точной mapping каталога: корректный receipt завершается, неизвестный/конфликтный/проблемный уходит в manual review, ошибки чтения откладываются. Текущий consumer сохраняет normalized snapshot отдельно от operational order, не меняет склад, не резервирует и не запускает выдачу.
- Новые сервисные импорты включены в явный deployment manifest `update_bot.ps1`; проверка import closure updater подтверждена. Полный regression после этого среза: 1 764 passed, 2 skipped, покрытие 90%. GitHub Actions run `46461670026` на `e91d7ad` прошёл Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Проверка текущего Playerok relay и consumer: полный regression — 1 777 passed, 2 skipped, покрытие 90%; фокусный набор — 134 passed; pyflakes, compileall и `git diff --check` прошли. GitHub Actions run `46468728797` на `1450737` прошёл Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Проверки resolver-среза: полный набор 1 762 passed, 2 skipped; покрытие 90%; compileall, pyflakes и `git diff --check` прошли. GitHub Actions run `46459749074` на commit `8cda5e3` прошёл Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- Проверки этой правки: `tests/test_product_model.py`, `tests/test_product_catalog.py`, `tests/test_catalog_command.py` — 95 passed. Полный CI набор для нового коммита будет записан после его фактического запуска.
- Финальный локальный регрессионный прогон после сохранения Playerok mapping во всех обычных изменениях карточки: 1 759 passed, 2 skipped; покрытие 90%. GitHub Actions run `46458104276` на `2757b166` прошёл все jobs: Python 3.11 и 3.12, PowerShell syntax, Playerok SDK smoke. `git diff --check` прошёл.
- SQLite-схема v2 хранит неизменяемую попытку выдачи на заказ. Intent фиксируется до вызова адаптера, подтверждение выдачи атомарно потребляет резерв, а неизвестный/прерванный исход переводит резерв в ручную проверку без автоматического повтора. Резерв с любым зарегистрированным intent нельзя освободить только по событию отмены: сначала требуется сверка выдачи.
- Новый локальный срез переводит хранилище на schema v3: добавлен durable inbox нормализованных marketplace events, с source-scoped ID, дедупликацией, FIFO claims, атомарным переводом статусов и restart recovery. Сохраняются только нормализованные поля без raw payload. Fake-магазин принимает события через inbox; нехватка товара отлагает событие, неизвестный источник/состояние уходит в manual review.
- Миграции v1→v2→v3 сохраняют склад и резервы; фокусный прогон SQLite и fake-магазина: 54 passed. Полный набор: 1 751 passed, 2 skipped за 91,43 с; общее покрытие 90% (24 186 statements), SQLite-хранилище v3 — 87%, fake-магазин — 87%. Изменённые Python-файлы прошли pyflakes и compileall; secret scan, runtime-file scan, line-ending check и `git diff --check` прошли.
- GitHub Actions run #1050 на commit `de7329e` прошёл все четыре jobs: regression Python 3.11/3.12, PowerShell, Playerok SDK и аудит зависимостей. Run #1049 на предыдущем documentation-only commit `429caba` также прошёл все четыре jobs.
- Ограничение inbox: recovery требует единственного владельца после остановки прежнего worker; lease/heartbeat для распределённого multi-process сервера пока отсутствует.
- Fake-магазин и общий SQLite store остаются вне live FunPay/Playerok runtime; JSON-ledger не мигрировались, автоматическая выдача выключена.

- Добавлены общие неизменяемые контракты заказа, резерва, выдачи и торгового события в `services/trading_core.py`, а также протоколы хранилища, менеджера резерва/выдачи, шины событий и очереди задач.
- Добавлены чистые read-only проекции FunPay и Playerok ledger в общий контракт заказа. Каждая требует явно переданный `товар_id`, сохраняет исходный ledger без изменений и fail-closed обрабатывает неизвестные статусы и некорректные поля.
- Добавлено изолированное `services/sqlite_trading_store.py`: исходная транзакционная схема версии 1 и миграции v2/v3 с журналом выдачи и durable inbox, общий склад с уникальными единицами, атомарное резервирование оплаченных заказов, идемпотентность, аудит и проверка целостности.
- SQLite-хранилище не подключено к live FunPay/Playerok обработчикам и не мигрирует существующие JSON-ledger; они остаются production-источниками истины. Очередь фоновых задач и внешние операции не выполнялись.
- Зашифрованный runtime-backup create/verify/restore проверен на disposable SQLite базе: после восстановления подтверждены сохранность резерва и остатка, повторное открытие хранилища и его integrity check. Фактическая production-база не копировалась и не восстанавливалась.
- Проверки нового ядра и SQLite-хранилища: 38 passed; `pyflakes` и `compileall` для нового модуля прошли, покрытие SQLite-хранилища — 86%.
- Интеграционный тест `tests/test_runtime_backup.py::test_sqlite_trading_state_survives_encrypted_backup_restore` — 1 passed: encrypted create/verify/restore на disposable базе сохранил резерв, остаток и целостность.
- Добавлены модульные проверки нормализации, идемпотентных ключей, уникальности резервируемых единиц и неопределённого результата выдачи.
- Проверки базового среза: `.venv312\\Scripts\\python.exe -m pytest -q` — 1 679 passed, 2 skipped; сфокусированный прогон ядра/FunPay/Playerok/Steam — 64 passed; secret scan, runtime-file scan, line-ending check и `git diff --check` прошли.
- Срез проекций: adapter/core/FunPay service/FunPay ledger/Playerok ledger/monitor — 465 passed; runtime handlers и ledger write paths не подключались.
- Полный локальный прогон с `TG_TOKEN=1:ci`: 1 723 passed, 2 skipped за 86.97 с; `coverage report --fail-under=75` завершился успешно, общее покрытие 90% (23 595 statements, 2 386 пропусков), SQLite-хранилище — 86%.
- GitHub Actions run #1046 на commit `33ca749` прошёл все четыре job: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- GitHub Actions run #1044 на commit `ce3cd2a` прошёл все четыре job: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.
- GitHub Actions run #1037 выявил отсутствие фиктивного `TG_TOKEN` в regression job и stale `$LASTEXITCODE` в PowerShell job. Run #1038 подтвердил прохождение обоих PowerShell-скриптов, но показал, что `pwsh` возвращал exit code предыдущей внешней команды; в workflow добавлен явный успешный выход `exit 0`. Run #1039 выявил Linux-only ошибку: тест watchdog менял общий `os.name`, ломая `pathlib`/pytest. Тест теперь подменяет только `watchdog_runner.os`; локально `tests/test_watchdog_runner.py` — 26 passed. Run #1040 — все GitHub Actions jobs успешно.
- Read-only разбор recipient path подтвердил: FunPay-обработчик блокирует отсутствующий/некорректный независимый expected ID и mismatch; `send_trade_offer()` повторяет проверку у границы Steam POST; завершение требует сохранённого pre-send evidence и точного совпадения recipient/asset count. Это подтверждает fail-closed поведение текущего кода, но не объясняет исторический runtime-инцидент. Проверка 2026-12-01 обнаружила процесс с heartbeat, запущенный после даты инцидента; это не доказывает исход recipient/offer. Повторная выдача или разрешение резерва не выполнялись; заказ/резерв остаются ручным gate.
- Сводка локальных runtime-файлов: под `C:\CardBot` файл `funpay_orders.json` не найден; сам каталог не подтверждён как runtime `DATA_DIR`. В игнорируемом ledger рядом с checkout есть одна запись с причиной `wrong_recipient`, статусом `refund_review`, без expected recipient и pre-send evidence, с offer и пятью зарезервированными asset ID. Этот файл не подтверждён как production-источник и не используется для изменения/освобождения резерва; фактический runtime остаётся не сверенным.
- Остаточный риск: интеграционные адаптеры и восстановление через общие контракты ещё не реализованы; Steam recipient mismatch остаётся NO-GO/manual review.
- Откат среза: удалить новые модули проекций/SQLite, их тесты и соответствующие записи документации; существующие ledger и runtime не мигрировались.

## Актуальный live-срез

- Репозиторий `main`: текущий опубликованный SHA проверяется updater'ом перед установкой.
- Windows runtime marker и heartbeat: `1d1222a677ab06680da0b6ec4f2ae780430406e2`.
- Runtime PID после штатного запуска: `21520` на момент проверки.
- `CardBot - AutoStart` и `CardBot - Watchdog`: `Ready`; последний watchdog: `0`.
- `update_bot.ps1 -CheckOnly`: после установки возвращает `CURRENT:<SHA>`.
- Локальная проверка: `604 passed`; coverage `78%` при пороге CI `75%`; `git diff --check` без ошибок; рабочее дерево чистое до текущего изменения.
- Secret scan и Telegram-handler smoke-check: успешно; tracked runtime/secret files не обнаружены.

### Acceptance-тест FunPay/Steam

- Тестовый заказ: `K4L4EEPP`, один набор карточек.
- Steam offer: `9513468937`; read-only проверка Steam history подтвердила `accepted`.
- Ledger: `completed`; резерв снят и добавлен в terminal-order index.
- Повторная отправка той же trade-ссылки: `duplicate`, второй offer не создаётся.
- Уведомление о завершении отправлено в Telegram admin chat.
- Ограничение: это единственный контролируемый acceptance-тест; массовые покупки,
  оплаты, пополнение и изменение цен не выполнялись.

### Контролируемый acceptance-тест 2026-11-29

- Заказ `AL2A2JLW`: оплачен, 1 набор; резерв создан на 5 asset ID.
- Steam offer `9513923415`: создан один раз; ASF подтвердил создание.
- Read-only Steam history: offer `accepted`, 5 предметов.
- Защита риска остановила автоматическое завершение: partner ID в истории Steam не
  совпал с ID из входной trade-ссылки. Заказ оставлен в `delivery_uncertain`, резерв
  сохранён для ручной проверки; повторная отправка не выполняется.
- В ledger зафиксирована причина `manual_review_reason=wrong_recipient`; карточка
  заказа показывает эту причину администратору.
- Read-only разрешение текущей trade-ссылки в Steam показало канонический ID,
  соответствующий её `partner`; он отличается от получателя принятого offer. Это
  подтверждает другой профиль, а не простую перевыдачу токена.
- Replay-check той же ссылки вернул `duplicate`, число попыток отправки осталось `1`.
- Внешний runtime не перезапускался после этого заказа: активная ручная проверка не
  позволяет безопасно останавливать процесс до разрешения владельца.

### Последние изменения

- `5282ca5` добавил строгую сверку принятых Steam offers по заказу, покупателю и точному числу asset ID; неоднозначные ответы остаются в manual review.
- `dbecc59` добавил русскую карточку заказа FunPay с read-only проверкой Steam.
- Текущий follow-up добавляет безопасный валидатор каталога Steam-аккаунтов без секретов и опциональное уведомление watchdog только через `WATCHDOG_NOTIFY_CHAT_ID`.
- GitHub Actions для `dbecc59`: успешно; реальные торговые операции не запускались.
- `c94a462` добавил CI-контракт безопасности Cloud Codex; `dd1ba73` добавил русские GitHub labels и обновил Project setup.
- `2252809` добавил coverage-порог `75%` в CI; GitHub Actions run `46153957505` успешно завершил все проверки.
- `5a77e03` вынес read-only health/watchdog presentation в `runtime/health_service.py`, сохранив `HeartbeatService` и совместимый фасад `watchdog_status.py`; GitHub Actions run `46157280525` успешно завершён.
- `828701e` вынес разбор статуса updater и русское подтверждение обновления в `runtime/update_service.py`; добавлены регрессионные тесты; GitHub Actions run `46158376620` успешно завершён.
- `ab84e9e` добавил `correlation_id` в секрет-free FunPay/Steam audit-события; GitHub Actions run `46165306523` успешно завершён.
- Read-only smoke-check: FunPay подключение подтверждено с `raise_lots=False`, ASF `status` успешен, Playerok monitor не запускался, Steam trade не выполнялся.
- `70dcc70` добавил совместимые доменные фасады `services/funpay_service.py` и `services/steam_service.py`; GitHub Actions run `46165786938` успешно завершён.
- Следующий follow-up нормализует Steam accountid3, SteamID64 и `[U:1:...]` перед
  строгой сверкой offer; локальная проверка после изменения: 605 тестов.
- Последний runtime-срез: heartbeat свежий, PID `17136`, watchdog завершился с кодом `0`, marker совпадает с `main`.

## Дата обновления

2026-11-29

## Последняя проверка Telegram-панели и runtime

- Коммит `dfdd440` добавил read-only команду `/status` со сводной диагностикой FunPay, Steam, Telegram, склада, заказов и Playerok; секретные значения не выводятся.
- Поведенческое покрытие панели расширено до 564 тестов; smoke-check проверяет зарегистрированные read-only маршруты без polling и торговых операций.
- Фактическая проверка Windows runtime: `CardBot - Watchdog` отрабатывает раз в минуту с кодом `0`, heartbeat обновляется примерно каждые 30 секунд, PID в heartbeat соответствует активному процессу.
- Последний фактический runtime-срез перед документационным follow-up: задачи `CardBot - AutoStart` и `CardBot - Watchdog` находились в `Ready`, watchdog завершился с кодом `0`, PID `29072` был активен, heartbeat и marker сообщали `f99accd77ca3de6d48fec143b672afa2e6343f56`. Updater создал backup `backups/update_20261128_181015`, а повторный `-CheckOnly` вернул `CURRENT:f99accd77ca3de6d48fec143b672afa2e6343f56`. Следующий commit изменяет только evidence-документацию и после публикации должен быть повторно установлен updater’ом.
- После этого runtime был повторно синхронизирован на commits `d33c478`, `8971cdf` и `619b9db`; последний фактический срез после архитектурного изменения имеет heartbeat/marker `619b9db6d642c143d8e50a164fbc733c481d29cd`, активный PID `29560`, watchdog `0` и `CURRENT` от updater. Локальный набор после добавления `HeartbeatService`: 589 тестов.
- Ограничение доказательств: совпадение heartbeat revision с `main` подтверждено после updater, но это не заменяет подтверждение торгового acceptance-сценария. Реальные FunPay/Steam операции и выдача товара после `9fc7c99` не выполнялись.
- Реальные покупки, продажи, оплаты, Steam Trade Offers и выдача товара в этой проверке не выполнялись.

## Последние безопасные изменения

- Интеграционные тесты `test_replayed_payment_reuses_order_and_reserves_once`, `test_replayed_trade_url_never_sends_second_offer` и `test_refund_save_failure_keeps_persistent_reservation` подтверждают идемпотентность оплаты, запрет повторной Steam-выдачи и fail-closed возврат при ошибке сохранения журнала. Локальный набор: 587 тестов; реальные операции не выполнялись.
- Коммит `efd711d` исправил маршрут «📡 Статус Steam»: вместо отсутствующего `asf_command` используется импортированный read-only адаптер `проверить_доступность_asf()`. Добавлен регрессионный тест; локальный набор: 526 тестов; GitHub Actions: 2/2 успешно; runtime обновлён.
- Коммит `bbc38fd` исправил отсутствующий импорт `СостояниеКаталога` в read-only обработчике `/supplier_catalog` и добавил тесты успешного ответа, ошибки поставщика и проверки прав администратора. Локальный набор: 525 тестов; GitHub Actions: 2/2 успешно; runtime обновлён.
- Коммит `3c321c0` добавил кнопку `📦 Каталог поставщика` в Telegram-админку, связал её с read-only `/supplier_catalog` и добавил регрессионный тест маршрута. GitHub Actions: оба запуска успешны.
- Коммит `0e785be` добавил read-only кнопку каталога поставщика в существующее меню; реальные закупки и импорт склада не выполняются.
- Коммит `46b3f63` закрепил приоритет ASF-копии внутри проекта при Windows-запуске, чтобы stale-путь Desktop/OneDrive не подменял runtime; добавлен регрессионный тест.

- Коммит `16de6a2` добавил обязательную серверную проверку сохранённой Steam web-сессии перед использованием; локальный timestamp больше не является доказательством валидности. Добавлены регрессионные тесты.
- Коммит `568df69` перевёл Telegram-статусы Steam на ту же live-проверку, чтобы интерфейс не показывал сессию активной только по локальному таймеру. Локальный набор: 349 тестов.
- Коммит `2773282` добавил безопасную ручную сверку `refund_review`: команда `/fprefundresolve КЛЮЧ confirm` проверяет точные asset ID в Steam и только после этого восстанавливает резерв. `LZF3CKLB` успешно переведён в `refunded`; `GYUT3FDY` вручную сверён по принятому Steam-обмену `9486914570` и переведён в `completed`; резерв снят без возврата карт в склад. Локальный набор: 351 тест.

- PR #118 добавил обработку подтверждения выполнения заказа FunPay; подтверждение без доказанной Steam-выдачи переводит заказ в `completion_review`, не освобождая резерв автоматически.
- PR #119 сделал импорт `bot.py` безопасным: Telegram polling, mutex и фоновые потоки запускаются только через прямой `python bot.py`.
- PR #120 добавил постоянный cooldown после Steam HTTP 429 с обработкой `Retry-After`; cooldown снимается только после полного успешного обновления кэша.
- PR #121 запретил обновление inventory без подтверждённой Steam web-сессии. Все четыре PR смёржены в `main`; локальная проверка после PR #121: 315 тестов проходят.

Текущий runtime остаётся fail-closed при неоднозначных Steam-операциях. В рамках текущего этапа реальные FunPay/Steam закупки, продажи, трейды и выдача не выполнялись; read-only и dry-run функции не изменяют внешний склад или лоты.

PR #127 (`9909d20`) смёржен в `main`: Telegram-админские маршруты и callbacks требуют личный чат и совпадение `chat.id`/`from_user.id` с `admin_id`. Проверено CI и локально: 324 теста; реальные операции не выполнялись.

PR #131 (`ba593ea`) смёржен в `main`: updater корректно принимает CRLF checkout Windows при проверке Git blob и сохраняет строгую проверку содержательных изменений.

На ветке PR #130 добавлена универсальная модель сравнения поставщиков (`supplier_model.py`): наличие, цена, срок, успешность, возвраты, риск и Pareto-доминирование. Она только рассчитывает предпросмотр и не выполняет закупку; текущая локальная проверка ветки: 347 тестов.

Дополнительная защита: `send_trade_offer()` теперь принимает Steam POST только при наличии живого persistent-резерва в FunPay-журнале или PIN-журнале со статусом `sending`. Прямой вызов без заказа/резерва блокируется до сетевого запроса; это предотвращает повторную отправку и обход ledger.

На ветке `codex/p1-dry-run-purchase-preview-2026-11-27` добавлен универсальный dry-run предпросмотр закупки: выбор подходящих предложений по цене/количеству/лимиту продавца, рейтингу, валюте и бюджету, расчёт фактической прибыли от выбранных предложений. Модуль не выполняет сетевые запросы, покупки и изменения склада; локальная проверка после последних изменений: 337 тестов. PR #130 остаётся Draft, CI зелёный.

После проверки `-CheckOnly` updater штатно установил `9fc7c99`, создал backup и перезапустил runtime; повторный `-CheckOnly` подтвердил `CURRENT:9fc7c99`.

Чек-лист допуска к запуску и текущий GO-статус собраны в `docs/LAUNCH_READINESS_CHECKLIST.md`.

Актуальный краткий checklist с разделением репозиторных и runtime-доказательств: `docs/READINESS_CHECKLIST.md`.

## Зафиксированные внешние справочные источники

Добавлен постоянный реестр внешних проектов и документации, которые пользователь ранее передал для использования как справочных источников при разработке FunPay/Playerok-частей проекта.

Файл:
- `docs/REFERENCE_EXTERNAL_PROJECTS.md`

Зафиксированы:
- AUTO-STEAM-RENT — `Edemys13/AUTO-STEAM-RENT`;
- FunPayBot Knowledge Base — `funpaybot.com/kb`;
- FunPayCardinal — `sidor0912/FunPayCardinal`;
- PlayerokAPI — `alleexxeeyy/PlayerokAPI`;
- playerok-universal — `alleexxeeyy/playerok-universal`.

Правило использования: это внешние справочные источники, а не зависимости проекта. Сначала проверяется текущая локальная/репозиторная реализация Steam Cart Bot v2, затем внешние источники используются для сравнения идей и архитектурных решений. Закрытый код, секреты, cookies, сессии и credentials не переносятся.

## P0-09 — финальный read-only аудит

Статус: **ЗАВЕРШЁН. PR #93 смёржен; все запланированные P0-01…P0-09 изменения и проверки находятся в `main`. Подтверждённого нового production-дефекта не найдено.**

Проверена текущая FunPay/Steam цепочка без реальных операций:
- `send_trade_offer()` уже переводит неоднозначные timeout/network/5xx/неполные ответы в безопасный `unknown`;
- отсутствие `tradeofferid` без явного `strError` остаётся `unknown`;
- явный `strError` остаётся `failed`;
- резервирование выполняется под `delivery_lock`, reservation сохраняется до изменения кэша и защищает asset ID от повторного выбора;
- `sending` после перезапуска переводится в `delivery_uncertain` до чтения новых FunPay-событий;
- `delivery_uncertain`, `offer_sent` и `offer_pending_confirmation` защищены от автоматической повторной выдачи;
- повреждённый FunPay ledger обрабатывается fail-closed;
- `/fp`, `/fp status`, `/fp_status` остаются read-only.

Оставшихся подтверждённых пробелов P0-09 нет.

- PR #90 (P0-06) смёржен.
- PR #91 (P0-07) смёржен.
- PR #92 (P0-08) смёржен.
- PR #93 (P0-09: reserve → refund happy path) смёржен.

P0-09 не требует дополнительного production-изменения в `main`.

## Направление проекта

Универсальный цифровой магазин и торговая система.

- FunPay — главная торговая площадка.
- Playerok — существующая интеграция, которую необходимо сохранять.
- Steam Cards — первое практическое направление, но не архитектурный центр.
- Целевая модель: универсальные товары → поставщики → закупки → склад → заказы → прибыль → цены → аналитика → модули → ИИ → дополнительные площадки.

## Текущий этап

P0 — надёжное торговое ядро.

### P1-04 — read-only предпросмотр прибыли

Команда `/pricing_preview` и кнопка «💰 Предпросмотр цен» рассчитывают себестоимость, прибыль и маржу товаров каталога. Изменение цен и лотов не выполняется.

### P1-02 — read-only пороги склада

Добавлены загрузка и валидация `stock_thresholds.json`, команда `/stock_thresholds` и кнопка в Telegram. Повреждённая конфигурация блокирует автоматизацию; пополнение не выполняется.

### P1-01 — read-only универсальный каталог

Добавлены `product_catalog.py`, `/catalog`, `/catalog_add`, `/catalog_update`, `/catalog_remove`, пошаговый `/catalog_wizard`, `/catalog_quantity_set`, `/catalog_price_set` и `/catalog_audit`; повреждённый каталог блокируется, атомарное сохранение и lock защищают файл. Журнал локальных изменений ограничен и fail-closed при повреждении. Меняются только локальные метаданные, не внешний склад и не цены.

### P3-02 — read-only HTTP-поставщик

Добавлен `supplier_http.py`: GET-only адаптер JSON-каталога, нормализация товаров, таймаут и fail-closed ошибки. Секреты не хранятся в коде, реальные поставщики и закупки к runtime не подключены.

### P3-04 — фактический локальный runtime

Подтверждено: `CardBot - AutoStart` находится в состоянии Ready и запускает текущий `start.bat`; `CardBot - Watchdog` выполняет периодическую проверку, heartbeat обновляется, Telegram polling проверен. Watchdog запускает существующий `run_bot.ps1` только при устаревшем heartbeat и соблюдении лимитов; VPS/supervisor не подключён.

### P4 — read-only ИИ-консультант

Добавлен `ai_consultant.py`: рекомендации по снимку состояния и рынка, приоритеты предупреждений и явный признак недостатка данных. Модуль не выполняет торговых или финансовых действий.

### P3-04 — watchdog-модель

Добавлен `watchdog_model.py`: проверка heartbeat, ограниченный перезапуск при устаревшем heartbeat и пауза при отсутствии heartbeat, повреждении или исчерпании лимита. Автозапуск процессов не выполняется этим модулем. `heartbeat.py` атомарно записывает `bot_heartbeat.json` при старте runtime; `watchdog_model.py` также классифицирует штатные/аварийные коды выхода с лимитом. Политика подключена к Windows-задаче `CardBot - Watchdog`; автоматические действия ограничены существующим `run_bot.ps1` и fail-closed лимитами.

### P3-03 — общий контракт торговых площадок

Добавлен `marketplace_model.py`: нормализованные объявления и read-only snapshots с явными ошибками. Объединение площадок отклоняет ошибки и дубли; операции публикации, оплаты и выдачи не выполняются.

### P3-01 — безопасный реестр подключаемых модулей

Добавлен `plugin_registry.py`: immutable-манифест, уровни доверия, проверка SHA-256, зависимостей и политики разрешений. Права на секреты, платежи и запись на площадках запрещены по умолчанию. Реестр не импортирует и не запускает сторонний код; добавлены 6 тестов. Этот этап не требует перезапуска runtime.

### Завершено в P0

#### P0-01 — read-only команды FunPay

PR #78 смёржен.

Зафиксировано:
- `/fp` — только чтение;
- `/fp status` — только чтение;
- `/fp_status` — только чтение;
- эти команды не меняют Golden Key;
- эти команды не меняют конфигурацию;
- отдельная административная настройка ключа вынесена в `/fp_set_key`;
- read-only проверка подключения не поднимает лоты.

#### P0-02 — fail-closed журнал заказов FunPay

PR #79 смёржен.

Исправлено:
- отсутствующий журнал считается пустым;
- повреждённый/нечитаемый JSON больше не заменяется пустым журналом;
- некорректная структура журнала блокирует обработку через `ValueError`;
- существующее корректное состояние заказов сохраняется без изменений;
- добавлены регрессионные тесты.

Это важно для защиты от повторной выдачи после перезапуска: потеря локального журнала больше не маскируется как отсутствие заказов.

#### P0-03 — restart-safe доставка FunPay

PR #88 смёржен.

Production-код не изменялся: существующая защита была подтверждена отдельными регрессионными тестами.

Проверено тестами:
- восстановление `sending → delivery_uncertain`;
- сохранение `delivery_uncertain`;
- сохранение резерва;
- восстановление выполняется до чтения новых FunPay-событий;
- `record_funpay_buyer_input` учитывает `sending` и `delivery_uncertain`;
- состояние `sending` сохраняется до вызова `send_trade_offer()`;
- неоднозначный результат Steam POST не должен автоматически приводить к повторной выдаче.

CI перед merge PR #88:
- run #430 — success;
- run #587 — success.

Merge-коммит PR #88:
`3c6202392de6e75030baca6348b5aa5531e67df0`.

#### P0-04 — резервирование товара FunPay

Статус: **АУДИТ ЗАВЕРШЁН. Подтверждённого production-дефекта не найдено.**

Проверена фактическая цепочка резервирования:

1. `reserve_funpay_order()` работает под `delivery_lock`;
2. `pick_cards_for_sets()` каждый раз загружает кэш и применяет `apply_reserved_assets_to_cache()`;
3. уже зарезервированные asset ID исключаются из повторного выбора;
4. точные `asset_ids`, их расположение и выбранные игры записываются в reservation;
5. состояние `reserved` и reservation журналируются до изменения кэша на диске;
6. после записи журнала обновляется `inventory_cache.json`;
7. при повторном событии оплаты существующий заказ переиспользуется, второй резерв не создаётся;
8. при перезапуске сохранённая reservation продолжает исключать товар из доступного кэша;
9. `sending`, `delivery_uncertain`, `offer_sent`, `offer_pending_confirmation` и другие записи с reservation не теряют резерв;
10. безопасный возврат до начала Steam-выдачи восстанавливает товар через `restore_reservation_to_cache()`;
11. при небезопасном возврате после начала/создания Steam offer резерв не освобождается автоматически и переводится в `refund_review`;
12. ручное снятие резерва выполняется отдельным административным путём с проверкой восстановления;
13. повреждённый или неполный reservation не должен безопасно возвращаться в кэш;
14. фильтрация резервов не ограничена только отдельным статусом: наличие reservation само по себе защищает asset ID, кроме явно отменённого заказа.

Отдельно подтверждено: `retry_required` сохраняет reservation намеренно, потому что отказ Steam без tradeofferid не доказывает, что товар можно безопасно вернуть в доступный склад.

### Тестовое покрытие P0-04

Существующие тесты уже покрывают важные инварианты:
- идемпотентное восстановление reservation;
- отказ от восстановления повреждённой reservation без изменения кэша;
- исключение активных/неопределённых резервов из доступного склада;
- terminal cancelled/refunded состояния;
- cold-start блокировку незавершённых заказов;
- защиту от повторного payment event.

Интеграционный happy-path `reserve_funpay_order()` → `register_funpay_refund()` покрыт тестом `test_reserve_then_refund_restores_reserved_assets` в `tests/test_funpay_orders.py`: проверяются точный резерв, запись журнала, восстановление reservation и переход заказа в `refunded`.

## Что подтверждено по текущему FunPay lifecycle

- повторное событие оплаты не должно создавать новую выдачу;
- резервирование журналируется до изменения кэша;
- Steam URL покупателя проверяется и привязывается к однозначному заказу;
- состояние `sending` сохраняется до Steam POST;
- после перезапуска `sending` переводится в `delivery_uncertain`;
- `delivery_uncertain` не должен автоматически повторять выдачу;
- `offer_sent` и `offer_pending_confirmation` защищены от повторной выдачи;
- возврат до начала выдачи восстанавливает резерв;
- возврат после начала/создания offer переводится на ручную проверку;
- `retry_required` требует нового ввода покупателя и сохраняет резерв;
- повреждение журнала теперь fail-closed.

По P0-05 подтверждено: отсутствие `tradeofferid` само по себе не является доказательством отказа Steam. При отсутствии явной ошибки результат классифицируется как `unknown`, что сохраняет fail-closed поведение и блокирует автоматический повтор.

Отдельная следующая область: P0 завершён. Переходим к P1 — торговое ядро и закупки.

## P2-06 — fail-closed предохранитель автоматизации

Статус: **ЗАВЕРШЕНО в расчётном объёме.** Добавлен единый read-only предохранитель, который разрешает продолжение только при полном наборе проверенных фактов и включает `пауза` при критических/неизвестных условиях. Модуль не выполняет операции и не меняет runtime-настройки автоматически.

Локальная проверка: 403 теста.

## P2-05 — локальная история рынка

Статус: **ЗАВЕРШЕНО в безопасном локальном объёме.** Добавлено атомарное JSON-хранилище снимков с ограничением размера, фильтрацией товара и fail-closed загрузкой повреждённых записей. История не выполняет сетевые запросы, закупки или изменение цен.

Локальная проверка: 395 тестов.

## P2-04 — read-only финансовая аналитика

Статус: **ЗАВЕРШЕНО в read-only расчётном объёме.** Добавлен отчёт по подтверждённым записям: выручка, себестоимость, комиссии, прибыль, маржа, средний чек и эффективность поставщиков, товаров и площадок. Группы выводятся с ограничением по количеству и экранированием подписей. При отсутствии явных финансовых полей суммы не восстанавливаются догадками, отчёт помечается неполным. Цены и финансовые записи остаются неизменными.

Локальная проверка: 392 теста.

## P2-03 — read-only анализ спроса

Статус: **ЗАВЕРШЕНО в расчётном объёме.** Добавлен анализ подтверждённых событий продаж: количество продаж, проданное количество, скорость в день, изменение относительно предыдущего периода и прогноз. Неподтверждённые/повреждённые события игнорируются; сетевые и торговые операции не выполняются.

Локальная проверка: 388 тестов.

## P2-02 — read-only расчёт пополнения склада

Статус: **ЗАВЕРШЕНО в расчётном/dry-run объёме.** Добавлен расчёт потребности до целевого остатка с проверкой настроенных порогов и бюджета. Ненастроенные пороги и недостаточный бюджет дают `остановить`; закупка, заказ и изменение склада не выполняются.

Локальная проверка: 384 теста.

## P2-01 — read-only предпросмотр ценообразования

Статус: **ЗАВЕРШЕНО в расчётном/dry-run объёме.** Добавлены режимы цены, минимальная маржа, минимальная рентабельная цена, нижняя/верхняя границы, ограничение резкого изменения, отсутствие рыночной цены и аварийная остановка. Модуль не изменяет цены на площадках и не выполняет сетевые операции.

Локальная проверка: 379 тестов.

## P1-07 — детерминированный контроль рисков

Статус: **ЗАВЕРШЕНО в read-only объёме.** Risk gate проверяет права, состояние, условия, готовность предпросмотра и ручное подтверждение, возвращает порядок пройденных проверок и безопасный следующий шаг. Реальная операция всегда остаётся заблокированной этим модулем; сетевые, финансовые и торговые действия не выполняются. Исправлено покрытие: тесты risk control теперь действительно собираются pytest.

Локальная проверка: 373 теста.

## P1-06 — read-only интерфейс внешних поставщиков

Статус: **ЗАВЕРШЕНО в read-only объёме.** Добавлен контракт каталога поставщика и безсетевой адаптер для тестов/будущих API-коннекторов. Контракт намеренно не содержит метода покупки или передачи товара на склад; дубликаты и принадлежность товара к поставщику проверяются fail-closed.

Локальная проверка: 365 тестов.

## P1-05 — безопасный dry-run закупки

Статус: **ЗАВЕРШЕНО в read-only/dry-run объёме.** `purchase_preview.py` формирует план без сетевых вызовов и побочных эффектов: фильтрует предложения по цене, количеству, продавцу, рейтингу, валюте, белому/чёрному списку, общему и дневному бюджету, а также проверяет минимальную прибыль. Статус успешного плана остаётся `dry_run` и требует ручного подтверждения; реальная покупка не выполняется.

Локальная проверка: 362 теста.

## P1-03 — read-only сканер рынка

Статус: **ЗАВЕРШЕНО в расчётном объёме.** `market_model.py` теперь предоставляет профиль рынка, доступную сумму количества, среднюю/минимальную/максимальную цену, источники, историю снимков, изменения минимальной цены и количества, а также безопасные оценки возможности закупки и позиции цены продажи. Модуль не выполняет сеть, покупки, продажи или изменения склада.

Локальная проверка: 356 тестов.

## P1-04 — read-only расчёт себестоимости и прибыли

Статус: **ЗАВЕРШЕНО в расчётном объёме.** `profit_model.py` предоставляет полную себестоимость, структурированный расчёт продажи (комиссия, выручка после комиссии, прибыль, маржа) и минимальную цену с целевой прибылью или маржой. Все суммы должны быть приведены вызывающим слоем к одной валюте; сетевые, финансовые и складские операции не выполняются.

Локальная проверка: 359 тестов.

## P1-01 — универсальная модель товара

Статус: **ЗАВЕРШЕНО. PR #95 смёржен.**

Добавлена минимальная независимая модель `Product`, не связанная с FunPay, Playerok, Steam или кодом выдачи.

Модель фиксирует поля P1-01:
- категория;
- товар;
- источник;
- идентификатор товара у источника;
- закупочная цена;
- цена продажи;
- валюта;
- остаток;
- способ выдачи;
- уровень риска.

Прибыль вычисляется как `sale_price - purchase_price` до комиссий, конвертации и дополнительных расходов. Эти расчёты относятся к следующим P1-этапам.

Добавлены точечные тесты валидации, нормализации денежных значений и расчёта прибыли. FunPay/Playerok/Steam delivery code не изменялись, реальные операции не выполнялись.

## P1-02 — склад

Статус: **ЗАВЕРШЕНО. PR #96, #97 и #98 смёржены.**

Добавлен минимальный универсальный `StockSnapshot` и адаптер существующего `inventory_cache`.

- `available_quantity` берётся из уже работающего `count_available_sets()`;
- `reserved_quantity` берётся из активных FunPay reservation записей;
- `sold_quantity` считается по сохранённым `completed` FunPay orders;
- добавлены `minimum_quantity`, `target_quantity`, `maximum_quantity` с проверкой порядка уровней;
- существующая Steam/FunPay логика резервирования и выбора товара не переписывалась;
- реальные Steam/FunPay операции не выполнялись.

CI PR #96:
- regression tests — success;
- compile Python — success;
- PowerShell syntax — success;
- Playerok SDK smoke — success.

Открытый вопрос P1-02 — определить безопасное правило и источник для `minimum_quantity`, `target_quantity`, `maximum_quantity`; значения нельзя подменять произвольными константами. Это отдельное решение и оно не подтверждает идентичность источника товара.

### P1-02 — идентификация товара

Статус: **ЗАВЕРШЕНО. PR #101 смёржен.**

- Добавлены `ProductIdentity` и `product_identity_from_config()` для разрешения только явно заданной связи товара с источником и `inventory_key`.
- Идентификаторы не выводятся из названий; отсутствие явного соответствия не создаёт товар.
- Активных runtime-записей продуктов в текущем окружении сейчас нет; каталог создаётся только явными админскими командами. Описанная в resolver форма конфигурации не подтверждает наличие реальных записей каталога.
- Для текущего Steam Community Inventory flow подтверждённого стабильного `source_product_id` нет. `assetid`, `classid`, `instanceid`, `appid`, `market_hash_name` и `name` нельзя назначать им без подтверждённого контракта.
- Официальный Steamworks `itemdefid` идентифицирует тип предмета в отдельном Steamworks Inventory API; его наличие и связь с текущим Community Inventory flow не подтверждены.
- Отсутствие `source_product_id` не является дефектом текущего `inventory_cache`. Не создавать фиктивные product IDs, не менять runtime cache и production-код.

## Playerok

Playerok сохраняется и не должен ломаться из-за изменений FunPay.

**Зафиксированное решение:** Playerok можно точечно изменять в рамках текущей работы над проектом без отдельного разрешения на сам факт изменения, если изменение обосновано задачей, минимально по объёму и проходит релевантные проверки. При изменении общего кода и FunPay-кода влияние на Playerok обязательно оценивается.

В `main` интегрированы проверенные срезы Playerok:
- `727dee1` — fail-closed при ошибке сохранения live-события: callback выполняется до подтверждения события;
- `342ece6` — fail-closed при ошибке стартовой сверки: listener не запускается при неполном recovery;
- `660272d` — restart/replay regression coverage, включая сохранение перехода `PAID → SENT` после перезапуска и игнорирование устаревшего `PAID`.

Фокусированные тесты Playerok после интеграции: 81 passed. Реальные Playerok-операции, продажи и выдача товара не выполнялись. Старые PR #83 и #85 закрыты как заменённые актуальными срезами.

Реальные Playerok-операции, продажи и выдача товара по-прежнему запрещены без отдельного разрешения.

## Безопасность

Без отдельного разрешения запрещены:
- реальные закупки;
- реальные продажи;
- автоматическая выдача;
- Steam Trade Offers;
- массовое изменение цен/лотов;
- финансовые операции;
- автоматический вывод денег;
- изменение секретов/авторизации;
- обход CAPTCHA/anti-bot/ограничений площадок.

Режимы работы:
1. только чтение;
2. dry run;
3. ручное подтверждение;
4. реальная работа — только после отдельного разрешения.

Секреты никогда не выводятся. При необходимости использовать только `***REDACTED***`.

## Документация

- `docs/PROJECT_CONTEXT.md` — постоянные правила и архитектурный контекст.
- `docs/CURRENT_STATE.md` — последнее подтверждённое текущее состояние.
- `docs/ROADMAP.md` — этапы и порядок работ.
- `docs/REFERENCE_EXTERNAL_PROJECTS.md` — внешние FunPay/Playerok источники, переданные пользователем.


## P1-07 — русский язык внутренних идентификаторов

Статус: **БАЗОВЫЙ СЛАЙС ЗАВЕРШЁН; PR #109 смёржен в `main`.**

Зафиксировано постоянное правило проекта: новые внутренние функции, классы, переменные, перечисления, поля моделей и тесты должны иметь русские названия. Существующие английские внутренние идентификаторы переводятся постепенно, отдельными безопасными срезами. Внешние библиотечные и API-имена не переводятся, если этого требует контракт интеграции.

В текущем срезе переведены внутренние идентификаторы слоя детерминированного контроля рисков и его тестов. Поведение risk gate не расширялось: реальные FunPay/Playerok/Steam операции не подключались, реальные операции не выполнялись.

PR #109: refactor: use Russian internal identifiers in risk control.

CI для commit 5082a34f5740f75ace76d253208e7c0e6493b209:
- Python checks #517 — SUCCESS;
- Python checks #736 — SUCCESS.

PR #109 смёржен. После него следующие изменения русских внутренних идентификаторов выполняются только отдельными безопасными срезами и не являются блокером для текущей FunPay/ASF работы.


## P1 — нормальная интеграция ASF

Статус: **ПЕРВЫЙ БЕЗОПАСНЫЙ СРЕЗ ЗАВЕРШЁН; PR #114 смёржен в `main`.**

Принято решение сохранить ArchiSteamFarm и сделать его нормальным отдельным адаптером, а не разрозненным HTTP-вызовом внутри `bot.py`.

Сделано:
- добавлен `steam_asf.py` с русскими внутренними идентификаторами;
- централизован IPC-вызов ASF;
- поддержан локальный адрес IPC по умолчанию `127.0.0.1:1242`;
- добавлена поддержка `ASF_IPC_URL`;
- добавлена поддержка `ASF_IPC_PASSWORD` через заголовок `Authentication`, без вывода пароля;
- вынесены команды `status`, `2fa`, `2faok` в адаптер;
- существующая логика Steam/FunPay продолжает использовать ASF, но через единый слой;
- добавлены focused-тесты IPC-адаптера;
- добавлена документация `docs/ASF_INTEGRATION.md`;
- добавлена read-only команда `/asf_status` для администратора.

Безопасность:
- реальные Trade Offers не включались;
- реальные продажи и выдача не выполнялись;
- ASF IPC не открывался наружу;
- секреты не добавлялись в репозиторий.

Следующий минимальный шаг P1:
- зафиксировать точную совместимую версию ASF перед проектированием read-only Inventory adapter;
- официальный ASF Inventory GET endpoint оценён; текущий прямой inventory/Trade путь остаётся без изменений, так как ASF response contract и версия установленного runtime не закреплены в репозитории;
- команды ASF `loot`/`transfer` являются передачей предметов и не используются как read-only диагностика;
- не переносить текущую безопасную цепочку в ASF без version-specific fixtures и подтверждения надёжности.

Дополнение после PR `57e6722`: добавлена read-only проверка конкретного ASF-бота `status <bot>` с валидацией имени; она не запускает ASF и не изменяет его состояние.
- Read-only мониторинг Playerok inbox показывает количества готовых, отложенных, обрабатываемых и отправленных на ручную проверку событий. Диагностика не открывает SQLite-файл и не запускает миграции: счётчики доступны только если runtime уже открыл store; иначе отображается «не подключена». Запрос агрегатный, фильтруется по namespace и не раскрывает ID или payload.
- Проверка мониторинга очереди: 117 профильных тестов прошли; включая временный SQLite inbox и Telegram статусный маршрут. Runtime база не открывалась и не изменялась. CI будет зафиксирован после запуска на коммите.
## Runtime-зависимости Windows — 2026-12-02

- Установка Windows использует отдельный закреплённый `requirements-runtime-lock.txt`; тестовые и необязательные пакеты Playerok не устанавливаются этим шагом. Updater поставляет lock-файл, CI проверяет отдельно runtime и полный набор.
- Проверки: deployment manifest — 12 passed; полный Python 3.12 набор — 2 029 passed, 2 skipped; `pip-audit` двух lock-файлов — уязвимостей не найдено. Actions run `46778741033` прошёл Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke; CodeQL `46778741042` и Dependency Review `46778741036` прошли. Итоговый `git diff --check` прошёл.
- Риск: закреплённые версии нужно обновлять совместно с полным lock-файлом после аудита и тестов. Установщик не запускался, production не затрагивался.
- Откат — вернуть предыдущее содержимое `setup_windows.ps1`, `update_bot.ps1` и workflow, удалить `requirements-runtime-lock.txt` и новый тест; удалить эту запись.
- Дальше: продолжить проверку и безопасное согласование интеграционных PR; эта правка находится в Draft PR #178, `main` не изменялась.

## 2026-12-03 — регрессия восстановления пропущенного callback Playerok

Добавлен сквозной fake-сценарий полного отсутствия callback: read-only пагинация находит сделку `PAID` на второй странице и передаёт её через реальный обработчик в legacy ledger и durable inbox; consumer формирует core snapshot без резервирования/выдачи. Повторный обход не дублирует событие и snapshot. Проверки: профиль — **206 passed**, полный Python 3.12 набор — **2236 passed, 2 skipped**. Пока тест проходит на существующем поведении; внешняя консистентность snapshot Playerok между запросами всё ещё не подтверждена. Изменение опубликовано в Draft PR #224, commit `cf35db7`; GitHub Actions на нём прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. `main`, runtime и реальные сделки не затрагивались.
## FunPay cold-start terminal status regression — 2026-12-03

`funpay_cold_start_blockers()` теперь согласован с `OPEN_STATUSES` и `filter_reserved_assets()` для терминальных `delivered` и `refunded_cancelled`. Эти состояния пропускают cold start только при отсутствии резерва; сохранённый резерв остаётся блокирующим. Проверки используют только синтетический ledger.
# Plugin SDK: локальный lifecycle manager

Восстановление Plugin SDK проверено на synthetic базе через общую зашифрованную offline-копию runtime: версия расширения, BLOB пакета и запись аудита сохраняются после восстановления в новый каталог и повторного открытия менеджера. Профиль `tests/test_runtime_backup.py` — **20 passed**; изменённый тест прошёл pyflakes, `git diff --check` прошёл. Использовалась временная база; `C:\CardBot` и запуск расширений не затрагивались. Live-backup Plugin SDK, расписание, sandbox исполнения и подтверждённая подпись издателя остаются нереализованными.

В PR #235 на актуальной интеграционной базе подготовлен SQLite lifecycle manager и read-only каталог установленных модулей в Telegram `/plugins` и Web Dashboard. Менеджер поддерживает установку/обновление/откат/включение/отключение/удаление с проверками администратора, источника, SHA-256, лицензии, прав и зависимостей; пакет хранится как непрозрачный BLOB, никогда не распаковывается и не запускается. Панели читают отдельную SQLite-базу строго `mode=ro`, показывая только имя, версию, включённое состояние и проверку целостности; изменяющих UI-операций нет. База и sidecar исключены из Git, `plugin_manager.py` включён в updater manifest. Проверки: полный Python 3.12 набор **2362 passed, 2 skipped**, профиль manager/UI/deployment **141 passed**, базовый профиль менеджера/реестра/preview **41 passed**, `git diff --check` прошёл. GitHub Actions для головы `aaad6ab` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review. Остаются обязательными sandbox, проверяемая криптографическая подпись и безопасный backup/recovery БД.

## 2026-12-03 — показать локальную сводку общего склада в диагностике

Общий статус Telegram и Web Dashboard получает read-only агрегаты существующей SQLite базы торгового ядра: доступно, зарезервировано, использовано и требует ручной проверки. Читатель открывает файл только в SQLite `mode=ro`, требует текущую схему v11 и проверяет целостность; он не создаёт базу, не применяет миграции и не возвращает складские ID или содержимое. Отсутствующая база остаётся «не подтверждена», повреждённая отображается общей ошибкой без пути. Локальная сводка не меняет статус производственного склада, который остаётся неизвестным. Целевые проверки — 112 passed; полная регрессия Python 3.12 — 2386 passed, 2 skipped. PR #246 объединён в integration commit `871f6d387be572c76a1fc0c44dab67955006bad7`; post-merge Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли (runs `47050938004`, `47050937976`, `47050939890`, `47050939906`, `47050939954`). Риск: этот показатель относится только к локальной базе ядра. Откат: revert PR #246; рабочие ledger и база не менялись.

## 2026-12-03 — сквозной fake-сценарий Steam-аккаунта и резерва комплекта

Тестовый магазин теперь может передать резервирование в реальный `SteamAccountReservationRouter` поверх временного SQLite ядра. Сценарий выбирает профиль с полным набором из пяти карточек, пропускает аккаунт с тремя единицами и проверяет повтор платежного события после перезапуска без нового резерва. Целевой профиль: 74 passed; полная Python 3.12 регрессия: 2387 passed, 2 skipped. PR #248 слит в integration commit `18f3bf7e2bd854ce7ce3f6e9531b1068287028ce`; post-merge Python checks `47053736632`, CodeQL `47053736598`, PR Python checks `47053746361`, PR CodeQL `47053746304` и Dependency Review `47053746296` завершились успешно. Используются synthetic session registry, снимки, asset ID и fake marketplace/delivery; Steam, ASF и runtime не вызываются. Риск: профиль и явная карта товара синтетические и не подтверждают фактический инвентарь. Откат — revert PR #248; рабочие данные и `main` не менялись.
## 2026-12-03 — локальная диагностика резервирования и обновлений

Единый снимок Telegram/Web получил два локальных статуса: время последнего `.scbkp` в явно указанном `CARDBOT_BACKUP_DIR` и наличие marker восстановления updater. Учитываются только метаданные; архив помечается непроверенным, путь и имя не выводятся. Отсутствие настройки остаётся «неизвестно», отсутствие recovery marker не означает, что приложение обновлено до последней версии.

Профиль статуса, интерфейсов и updater — **117 passed**; полный набор Python 3.12 — **2401 passed, 2 skipped**. Новые модули и затронутые тесты прошли pyflakes, изменённые Python-файлы скомпилированы, `git diff --check` прошёл. В `bot.py` остаются два предупреждения pyflakes в неизменённых строках; проверка исходной версии подтвердила, что они существовали до этой работы. Первая регрессия выявила отсутствующий новый модуль в Windows updater manifest; manifest исправлен, повторный полный прогон прошёл. Временные архивы/маркеры использовались в тестах; сетевых и файловых торговых операций не было.
## 2026-12-03 — read-only каталог товаров в Web Dashboard

В Web Dashboard добавлен авторизованный `GET /api/catalog` и таблица каталога из существующего `products.json`. Endpoint ограничивает выдачу 1–100 товарами и возвращает только ID/название/категорию, цену продажи, валюту, локальное количество каталога и способ выдачи; закупочная себестоимость, поставщик и привязки лотов не раскрываются. Интерфейс явно предупреждает, что локальное количество каталога не является остатком склада ядра. Профиль `tests/test_web_dashboard_status.py` — **30 passed**; полный набор Python 3.12 — **2433 passed, 2 skipped**. `compileall`, pyflakes выбранных изменённых модулей и `git diff --check` завершились без ошибок. PR #267: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review прошли (runs `47095891824`, `47095891796`, `47095891810`). Запись каталога и внешние операции не выполняются. Откат — revert PR #267; рабочие данные и `main` не затрагиваются.
## 2026-12-03 — read-only финансовый отчёт в Web Dashboard

Добавлен авторизованный `GET /api/finance` и русская финансовая панель на основе существующего `financial_records.json` и общего расчёта `financial_analytics.py`. Web API выдаёт только агрегаты по подтверждённым записям, без сырых заказов и идентификаторов. Итоги блокируются при неполных суммах, отсутствующей валюте или смешении валютных кодов; конвертация не выполняется. Код проверяется только на трёхбуквенный формат, принадлежность к официальному реестру не проверяется. Каждая группа ограничена 10 строками. Профиль финансовой аналитики, preview и Web Dashboard — **70 passed**; полный Python 3.12 набор — **2445 passed, 2 skipped**. `compileall`, pyflakes выбранных изменённых файлов и `git diff --check` прошли. Риск: старые записи без кода валюты не попадут в расчёт; поток записей должен сохранять валюту явно. Откат — revert соответствующего PR; изменения цен и финансовых записей не выполнялись.

PR #268 объединён в integration squash-коммит `de8899a`; проверки PR и post-merge Python/CodeQL завершились успешно. Изменение остаётся read-only и не подключено к live-потоку продаж.
# 2026-12-03 — профильный Steam Trade transport

Добавлены `services/steam_profile_trade_transport.py` и `SteamTradeAdapter.create_offer_for_account()`. Транспорт получает cookie только через `SteamSessionRegistry` для точного SteamID64, проверяет 24-символьный session ID и вызывает фиксированный endpoint один раз. Неизвестный/отозванный профиль отказывает до HTTP; исключение после отправки нормализуется в `unknown` без повторного POST и вывода текста ошибки. Модуль включён в Windows updater manifest. Профиль Steam/transport/manifest: **42 passed**; полная Python 3.12 suite: **2492 passed, 2 skipped**. Реальный Steam и runtime не подключались. Откат — удалить модуль, метод адаптера, тесты и manifest entry; конфигурация/сессии/рабочие данные не меняются.

Сквозной fake-тест дополнительно соединяет account router, owner-scoped SQLite reservation, `SteamProfileTradeTransport`, durable external offer reference и авторизованную сверку. Для заказа из пяти карточек аккаунт с тремя единицами пропускается; все пять asset ID и cookie принадлежат выбранному полному профилю. Создание fake offer сохраняется как `unknown`; reserved stock потребляется только после проверки оператора и подтверждения Steam history. Replay события после restart не повторяет отправку. Профиль fake-магазина/Steam/store/reconciliation — **144 passed**; полный Python 3.12 набор — **2493 passed, 2 skipped**; compileall, целевой pyflakes и `git diff --check` прошли. PR #275 объединён в integration squash-коммит `68b5ada`; PR CI Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review прошли; post-merge Python `47121628491` и CodeQL `47121628320` тоже прошли. Риск: продуктовая карта и сессии синтетические; тест не удостоверяет реальный Steam inventory или внешнюю готовность. Откат — revert PR #275; он меняет только тесты и документацию, без схемы, runtime или рабочих данных. Следующий шаг — подготовить доверенный runtime bridge после проверки источника аккаунтов и привязки Trade Offer к авторитетному заказу; мультиаккаунтная выдача пока не подключена.

## 2026-12-03 — read-only источник файлов Steam-сессий


### Подготовительный Windows источник ключей Supplier Vault — 2026-12-03

- Добавлен явный loader Windows Credential Manager с раздельными записями ключей по версиям, строгой проверкой метаданных и соответствия ID учётной записи.
- Добавлен provisioning только уже существующего Base64 ключа через скрытый ввод; перезапись существующей версии и небезопасный ввод закрываются. Runtime, vault startup и рабочий Windows Credential Manager не менялись.
- `keyring==25.7.0` закреплён для Windows и добавлен в runtime lock. Fake тесты проверяют loader/provisioning без доступа к реальным credentials. Независимый backup, его восстановление и VPS/Azure backend не реализованы; права того же Windows пользователя не образуют sandbox.
- Проверка профиля: **13 passed**; полная Python 3.12 регрессия: **2519 passed, 2 skipped**; runtime `pip-audit` — известных уязвимостей не найдено. `py_compile`, `pyflakes` и `git diff --check` прошли.
## 2026-12-04 — ручной offline backup и restore keyring

Добавлен отдельный зашифрованный архив версий Supplier Vault keyring и ручной CLI `--backup`/`--verify`/`--restore`. Восстановление сначала обнаруживает конфликты, не перезаписывает существующие значения и пропускает уже записанные версии при повторе. Целевой профиль: **62 passed**, полный набор Python 3.12: **2536 passed, 2 skipped**; оба lock-файла прошли `pip-audit`. Тесты использовали fake backend и временные файлы. Настоящий Windows Credential Manager, ключи, бот, ASF, поставщики и runtime не запускались. Это не доказательство production-восстановления; архив и парольная фраза хранятся раздельно. См. `docs/RECOVERY.md`.
## 2026-12-04 — требование runtime для ASF V7

Документировано: ASF V7.0.0.11 требует .NET 11 в общей сборке; OS-specific дистрибутивы включают runtime. Переход на V7 также ломает совместимость старых ASF-плагинов. Сведения основаны на официальных примечаниях релиза. Никакие ASF/.NET файлы, плагины, конфигурация и автозапуск не менялись; ASF и бот не запускались. Это не подтверждает исправность текущей локальной установки.

## 2026-12-04 — диагностика локального запуска ASF

Этот вывод основан на раннем снимке журнала ASF V7.0.0.11 и устарел после повторной сверки ниже: предположение о `ASFFreeGames` больше не является основным. Поздняя запись относится к ASF V7.0.1.0, называет `ASFEnhance 2.3.15.2`, а эта DLL активна в каталоге программы. По официальной таблице ASFEnhance 2.3.15.2 предназначена для ASF 6.3.0.2 и .NET 10; это сильное свидетельство несовместимости с ASF 7.0.1.0/.NET 11 и вероятная причина `InitPlugins`. Официальная 3.0.0.4 указывает ASF 7.0.0.x, но её работа с 7.0.1.0 не подтверждена. См. актуальную сверку ниже.
## 2026-12-04 — сверка содержимого резервного восстановления миграции

Новый regression проверяет расхождение таблицы складских единиц между источником и восстановленной SQLite-копией при успешных `integrity_check` и структурной проверке копии. Rehearsal должен отклонить содержательно несовпадающий снимок. Целевой профиль `tests/test_legacy_migration_rehearsal.py tests/test_legacy_migration_audit.py`: **69 passed**; compile, целевой pyflakes и diff-check прошли. Только fake/temporary данные, без рабочего каталога `C:\CardBot`, production cutover или runtime.
## 2026-12-04 — восстановление Steam-профиля из durable резерва

Добавлен helper, извлекающий профиль и точные asset ID из сохранённых account-scoped единиц после повторного открытия SQLite. Тест повторного запуска заново читает резерв из переоткрытой БД; legacy unit ID и смешанные профили отклоняются, как и отсутствие подтверждённой сессии владельца. Точечные тесты адаптера — **15 passed**, совместно с account routing и local shop — **64 passed**; полная Python 3.12 регрессия — **2541 passed, 2 skipped**. `git diff --check` прошёл. Использовались только временные базы и fake session validator; Steam/ASF, runtime и рабочие данные не затрагивались. Helper не подключён к выдаче; риск runtime-сценариев сохраняется. Откат — revert соответствующего изменения адаптера и тестов.

## 2026-12-04 — fake-восстановление Steam после неопределённой выдачи

Расширен интеграционный тест fake-магазина: после единственного синтетического Trade Offer со статусом `unknown` закрывается и повторно открывается SQLite, из durable резерва восстанавливаются тот же Steam-профиль и точные пять asset ID. Сверка выполняется только после этой проверки; дополнительных fake POST нет, три карточки неполного профиля остаются свободны. Целевой набор — **80 passed**, полная Python 3.12 регрессия — **2541 passed, 2 skipped**. Только fake transport, временная БД и сессии; runtime и реальные Steam/ASF операции не вызываются. Тест не подключает helper к production.
## 2026-12-04 — последнее состояние API поставщика

Добавлен `supplier_health.py`: он атомарно сохраняет только версию, время, успех/ошибку и длительность уже выполнявшегося явного read-only GET каталога. `/supplier_catalog` и предпросмотр импорта обновляют это наблюдение. Общий snapshot передаёт компонент Telegram и Web Dashboard; панели только читают файл и не запускают сетевые запросы. Свежий успех отображается 15 минут, затем помечается устаревшим; ошибка и повреждённая запись показываются общими безопасными формулировками. Имя поставщика, URL, токен, тело ответа, данные каталога и сырой текст исключения в запись не входят. Модуль добавлен в updater manifest, runtime-файл — в `.gitignore` и denylist. Проверки: целевой набор с updater манифестом — **185 passed**; полный Python 3.12 набор — **2559 passed, 2 skipped**. Первым полным прогоном найден и исправлен пропуск файла в updater manifest. Реальные API, бот, ASF, credentials, закупки, импорт склада и выдача не выполнялись. Ограничения: хранится только один последний агрегированный исход; это не фоновый мониторинг и не подтверждение состояния остальных API. Откат — revert Draft PR; runtime-запись является только диагностическим файлом.
## 2026-12-04 — привязать статус поставщика к конфигурации

Последнее наблюдение каталога хранит версию схемы 2 и SHA-256 отпечаток имени поставщика и endpoint (scheme, authority и путь); исходный URL и путь в файл не записываются, query и credentials в отпечатке не учитываются. Общий статус сравнивает его с текущими локальными настройками; при смене поставщика, домена или пути состояние неизвестно до явного GET каталога. Старый файл схемы v1 принимается только как legacy и требует новой явной проверки. Панель по-прежнему не обращается к сети. На head PR #292 `ec105df` GitHub Actions прошли: **2579 тестов** на Python 3.11 и Python 3.12; CodeQL, PowerShell syntax, Playerok SDK smoke и Dependency Review успешны. Реальные API, бот, ASF, credentials, закупки, импорт склада и выдача не запускались. Откат — revert соответствующего коммита; диагностический runtime-файл остаётся локальным.

## 2026-12-04 — безопасно диагностировать сбой сверки Playerok inbox

Предупреждение consumer содержит только тип исключения, без его текста и ID заказа; сбой откладывает событие для повторной обработки. Профиль Playerok: 152 passed; полный Python 3.12 набор: 2578 passed, 2 skipped. PR #296 squash-слит в integration (b469fb7); Python checks 47245192471, CodeQL 47245192428 и Dependency Review 47245199701 прошли. Live Playerok и торговые операции не запускались; main не менялась.

## Playerok — fail-closed проверка ID начальной сверки, 2026-12-04

`playerok_monitor.py` раньше без валидации преобразовывал внешние `deal.id`, `item.id` и `chat.id` из SDK в строки при read-only пагинации, минуя проверку durable callbacks. Теперь некорректный идентификатор останавливает проход как неполную страницу до отправки события; безопасные числовые scalar ID сохраняют совместимость через строковую нормализацию. До исправления семь регрессионных вариантов deal ID доходили до callback; для item/chat добавлены ещё 6 проверок. Профиль Playerok monitor/event adapter/orders/spool — **147 passed**; полный Python 3.12 набор после расширения — **2677 passed, 3 skipped**. Compileall и `git diff --check` прошли. Live API, runtime, торговые данные и выдача не использовались. На merge SHA `3e3bbf6414b6af4f5ec048adcad2bca2da0980b6` Python checks, CodeQL и Dependency Review прошли (runs `47308032784`, `47308032790`, `47308040440`).

## Steam: отклонять конфликтующие описания инвентаря — 2026-12-04

В `collect_inventory_pages()` поздняя страница больше не может молча заменить описание, уже полученное для того же `classid_instanceid`. Если повторное описание отличается, загрузка всего снимка останавливается с `SteamInventoryPaginationError`; одинаковые повторы разрешены. Это защищает классификацию карточек и последующее обновление кэша от противоречивых страниц. Профиль `tests/test_steam_inventory.py` — **35 passed**, связанный Steam профиль — **78 passed**. PR #37 объединён только в integration коммитом `9d62c22eaed065b85303100915df2c9c4e97afc6`; post-merge Python checks [47312397222](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47312397222), CodeQL [47312397210](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47312397210) и Dependency Review [47312409363](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47312409363) прошли. Тесты используют синтетические страницы; Steam API, реальные сессии, runtime cache, Trade Offers и выдача не запускались; `main` не менялась.
## 2026-12-04 — сверять получателя Steam до POST

В профильном fake-only транспорте до HTTP-вызова сопоставляются SteamID64 в форме и account ID единственного Referer. Общий extractor Trade URL также отклоняет повторные и пустые `partner`/`token`: иначе runtime мог взять первое значение, сохранив неоднозначный исходный Referer. Четыре из пяти новых параметризованных вариантов воспроизводились до исправления; порт `:443` и раньше не проходил регулярное выражение. Целевой профиль извлечения URL — **10 passed**, полный `py -3.12 -m pytest -q` — **2702 passed, 3 skipped**; `git diff --check` прошёл. Внешние Steam/FunPay/Playerok операции не запускались; автоматическая выдача не включалась. Проверка согласованности формы не доказывает личность покупателя.
## 2026-12-04 — сверять токен Steam с Referer до POST

Профильный Steam транспорт сопоставляет получателя формы и Referer, а также токен `trade_offer_create_params` и query-токен Referer. Повреждённые или несовпадающие значения останавливаются до HTTP callable; `SteamTradeAdapter` возвращает безопасный `unknown` без повтора. Тест отсутствующего профиля исправлен: теперь его форма валидна, поэтому он проверяет именно отказ при отсутствии сессии. Профиль — **64 passed**, полный набор — **2692 passed, 3 skipped**; compileall, целевой pyflakes и `git diff --check` прошли. Реальный Steam, бот, ASF и выдача не запускались; профильный runtime не подключён.
## 2026-12-04 — запретить перенаправления профильного Steam POST

Профильный transport явно запрещает HTTP redirects, чтобы запрос к Steam не порождал скрытый дополнительный вызов. Тест проверяет параметр на fake callable; профиль — **64 passed**, полный набор — **2692 passed, 3 skipped**. compileall, целевой pyflakes и `git diff --check` прошли. Live Steam, бот, ASF и выдача не запускались.

## 2026-12-04 — защита runtime Steam POST от перенаправлений

Общий runtime `SteamTradeTransport` теперь тоже запрещает HTTP redirects. Ответы 3xx fail-closed классифицируются как `unknown`, даже при наличии `tradeofferid`; автоматического повтора нет. Связанный профиль — **41 passed**, полный Python 3.12 набор — **2697 passed, 3 skipped**; compileall, целевой pyflakes и `git diff --check` прошли. Проверялись только fake HTTP вызовы; Steam, бот, ASF и реальные передачи не запускались. Неизвестный исторический исход уже созданного Trade Offer это изменение не разрешает.

## 2026-12-04 — повторно сверить журналы ASF V7 с установленными плагинами

`dotnet --list-runtimes` показывает `Microsoft.NETCore.App 11.0.0` и `Microsoft.AspNetCore.App 11.0.0`. Журнал ASF V7.0.1.0 называет ошибку `ASFEnhance, Version=2.3.15.2`; в реальном каталоге `%LOCALAPPDATA%\Programs\appwin\resources\asf\plugins` активный `ASFEnhance.dll` имеет ту же версию. Официальная таблица ASFEnhance указывает, что 2.3.15.2 собрана для ASF 6.3.0.2 и .NET 10 ([источник](https://github.com/chr233/ASFEnhance/blob/master/README.md)); это сильное свидетельство несовместимости с ASF 7.0.1.0/.NET 11 и вероятная причина ошибки. Релиз 3.0.0.4 предназначен для ASF 7.0.0.x, но не подтверждает совместимость с 7.0.1.0 ([источник](https://github.com/chr233/ASFEnhance/releases/tag/3.0.0.4)). Строка `in [...]` в логе указывает на каталог данных BotForge, не на каталог программы. ASFFreeGames 1.9.0.0 и ASFAchievementManager 1.1.0.0 также активны; их совместимость с ASF 7.0.1.0 не проверена.

Изолированный запуск ASF 7.0.1.0 с .NET 11 и без аккаунт-конфигов остановился на инициализации глобальной базы и не дошёл до плагинов за 30 секунд. Поэтому plugin smoke test не завершён. Тестовые процессы остановлены; установленная ASF, DLL плагинов, авторизация и автозапуск не менялись, процессов ASF/бота после теста нет.
## 2026-12-04 — навигация Web Dashboard

В локальной Web-панели добавлено русское боковое меню с переходами к существующим экранам состояния, заказов, каталога, рынка, цен, финансов, поставщиков и модулей; на узком экране меню прокручивается по горизонтали. Навигация показывается только после успешной авторизации и скрывается вместе с данными при ошибке. Проверки `tests/test_web_dashboard_status.py` — **67 passed**; `git diff --check` прошёл. API и бизнес-логика не менялись; торговые сервисы не запускались. Откат — удалить изменения разметки/CSS, JS-переключения навигации, тесты и эту запись.
## 2026-12-04 — отдельный демозапуск Steam Cart Manager

Добавлены `run_dashboard.py --demo` и `dashboard_demo.py`: самостоятельный локальный сервер, synthetic orders/catalog/finance/provider comparison и явный статус деморежима. Режим не импортирует Telegram-бот и не читает данные магазина/SQLite; процесс останавливается по Ctrl+C. Браузерная проверка подтвердила загрузку статуса, заказов FunPay/Playerok, каталога и финансовой сводки; сервер после проверки остановлен. `tests/test_dashboard_demo.py` и тесты Web Dashboard: **68 passed**; `git diff --check` прошёл. Создан ярлык рабочего стола, открывающий тот же демозапуск. Откат — удалить launcher, synthetic provider, его тесты, ярлык и `docs/MANAGER_DEMO.md`/эту запись.

## 2026-12-04 — standalone-панель на безопасных локальных источниках

Добавлен режим `run_dashboard.py --local --data-dir <путь>`: существующие read-only loaders каталога, подтверждённых финансовых записей, сохранённой рыночной истории, ценообразования DRY RUN и SQLite-снимков заказов. В режиме не импортируется `bot.py`, не читаются credentials/Steam-сессии/настройки площадок, не выполняются сетевые запросы и запись. Если источники отсутствуют, разделы остаются пустыми или неизвестными. Проверка интеграции с временным каталогом подтверждает чтение каталога и финансовой сводки без изменения файла.

## 2026-12-05 — read-only остатки SQLite в standalone панели

Standalone локальная панель подключена к существующему `прочитать_сводку_склада`: показывает только агрегаты доступно/зарезервировано/использовано/ручная проверка, без ID единиц. Повреждённая или неподтверждённая БД отражается как ошибка компонента без вывода внутренних данных; отсутствующая БД остаётся неизвестной. RED тест падал, так как поле сводки было `null`; после исправления тестовый временный склад вернул ожидаемые агрегаты. Группа панели **69 passed**, compileall и `git diff --check` прошли. DB открывается штатным read-only reader, рабочая база не трогалась.

## Supplier Vault — сквозная проверка восстановления, 2026-12-05

Fake-only сценарий архивирует и восстанавливает историческую и текущую версии keyring, затем проверяет изолированную SQLite-копию по AEAD/HMAC и `integrity_check`; профиль — **69 passed**. Полная регрессия integration до синхронизации с main: **2703 passed, 3 skipped**; PR #316 объединён в integration (`3cad4fb`), PR CI и post-merge Python/CodeQL прошли. Реальный Credential Manager, Azure, ключи, поставщик, бот, ASF и production-база не использовались. Issue #300 остаётся открытой до отдельной deployment-проверки и подтверждённого per-unit формата LittleFox.
## 2026-12-05 — Web Dashboard: просмотр склада по товарам

Добавлен read-only список агрегированных остатков SQLite торгового ядра: доступно, зарезервировано, использовано и ручная проверка. Web API требует локальный токен, принимает лимит 1–100 и не возвращает идентификаторы физических единиц. Demo режим использует синтетические значения; local mode читает только `trading_core.sqlite3` через `mode=ro`. Фокусный набор — 92 passed; полная Python 3.12 регрессия — **2720 passed, 3 skipped**. PR #345 объединён в `main` коммитом `5b53966`. PR CI прошёл для Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review; post-merge Python checks и CodeQL также прошли. Визуальный скриншот не получен: встроенный Computer Use не смог активировать окно браузера. Торговый runtime, бот, ASF и реальные операции не запускались. Откат — revert PR #345.

## 2026-12-05 — складская таблица Web Dashboard: поиск и страницы

Добавлены поиск по ID и 10 строк на страницу для уже загруженных остатков. Лимит API 100 SKU сохраняется и отражается в статусе списка. Фокусный профиль `tests/test_web_dashboard_status.py tests/test_dashboard_demo.py tests/test_dashboard_local.py` — **76 passed**; полная регрессия — **2721 passed, 3 skipped**. `node --check` встроенного JS и `git diff --check` прошли. Скриншот браузерной проверки по-прежнему отсутствует; бот, ASF и внешние операции не запускались.

## 2026-12-05 — поиск и страницы заказов и каталога Web Dashboard

Списки заказов и каталога загружают до 100 строк и поддерживают локальный поиск с пагинацией по 10 строк. Для заказов фильтры площадки и состояния остаются отдельными API параметрами. Целевой профиль панели — **77 passed**; полная Python 3.12 регрессия — **2722 passed, 3 skipped**. `node --check`, pyflakes, compileall и `git diff --check` прошли. GitHub CI ещё ожидается.

## 2026-12-05 — визуальная проверка Dashboard в Chromium

Добавлен отдельный browser acceptance test для изолированного `dashboard_demo`: проверены desktop 1440 px и mobile 390 px, навигация, отсутствие горизонтального переполнения страницы, таблицы заказов/каталога/склада/финансов, сравнение поставщика и отсутствие ошибок JavaScript. Chromium локально выполнил тест: **1 passed**; получены и визуально проверены `dashboard-desktop.png` и `dashboard-mobile.png`. Скриншоты находятся в локальном каталоге `%TEMP%\steam-cart-dashboard-qa`; CI приложил artifact `dashboard-screenshots` к PR #352 до 2026-12-19 ([скачать](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47499041420/artifacts/15924220785)). На SHA `d0594cd1167fe88125613f5dfa4017c01c90e0a2` прошли Python checks 3.11/3.12, PowerShell, Playerok SDK smoke, Chromium browser, Dependency Review и CodeQL. Установлена только необязательная зависимость Playwright для Python 3.12. Автоматический тест запускает сервер в отдельном потоке и завершает его; бот, ASF, рабочие файлы, внешние API и торговые операции не запускались. Локальная панель по-прежнему запускается командой `py -3.12 -u run_dashboard.py --demo --port 0`; ярлык рабочего стола проверен и указывает на этот checkout.
## 2026-12-05 — read-only журналы Web Dashboard

В локальную панель добавлен раздел «Системные журналы» и авторизованный `GET /api/logs`. Читаются только четыре allowlist-файла в корне выбранного каталога; запрос не принимает пути, вложенные файлы и ссылки исключены. На файл читается не более 128 КиБ/200 строк, вывод маскирует типовые secret-поля, Authorization, cookie/session и Steam trade-ссылки; UI использует `textContent`. В демо доступны только явно синтетические записи. Профиль `tests/test_dashboard_logs.py tests/test_dashboard_local.py tests/test_dashboard_demo.py tests/test_dashboard_browser.py`: **12 passed**; `node --check` для JS и `git diff --check` проверены. Первая браузерная проверка выявила ошибку escape-последовательности JS; исправлено до зелёного прогона. Реальные журналы не выводились и не изменялись, бот/ASF и внешние операции не запускались. Риск: маскирование покрывает типовые форматы, но не гарантирует обнаружение произвольного секрета. Откат — убрать provider/route/UI и `dashboard_logs.py` с тестом; файлы магазина не затрагиваются.
## Recovery Manager торгового ядра (2026-12-06)

`services/trading_recovery.py` восстанавливает незавершённые выдачи в `unknown`, затем возвращает истёкшие claims перечисленных очередей. `bot.py:run_bot()` вызывает его только при наличии существующей БД, после telegram singleton/deployment guards и до background workers; сейчас указан только namespace `Playerok`. Ошибка восстановления блокирует запуск до workers; в логи попадают только тип ошибки и агрегаты. `update_bot.ps1` включает модуль в манифест приложения. Startup/deploy fake-профиль — **108 passed**, проверка деплой-манифеста — **20 passed**, полная регрессия Python 3.12 — **2800 passed, 3 skipped**. `py_compile` и `git diff --check` прошли. В `bot.py` pyflakes продолжает показывать два предупреждения в неизменённых строках. Бот и production не запускались. Дальше: при подключении новых runtime consumers перечислять их namespaces и сохранять общий startup guard. Откат — удалить вызов helper из `run_bot()`, helper, строку манифеста updater и startup-тесты; standalone Recovery Manager остаётся доступен.
## 2026-12-06 — ручной просмотр инвентаря ASF в Dashboard

В «Профилях Steam» добавлена явная кнопка разового запроса ASF Inventory `753/6`. Локальный режим перечитывает выбранный профиль из валидированной `steam_accounts.json` и вызывает только существующий GET-only IPC адаптер; запуска ASF/бота при старте панели нет. Демо показывает исключительно синтетическую карточку. Ответ ограничен сводкой карточек и не содержит asset ID; связь SteamID64 с ASF профилем, полные наборы и доступность передачи явно остаются неподтверждёнными. Снимок не пишется в общий склад, каталог, кэш или базу данных. Связанный профиль тестов: **119 passed** (`py -3.12 -m pytest -q tests/test_steam_asf_inventory_summary.py tests/test_steam_asf_inventory_adapter.py tests/test_web_dashboard_status.py tests/test_dashboard_local.py tests/test_dashboard_demo.py tests/test_dashboard_browser.py`). Реальный ASF IPC не вызывался.

## Ручная проверка статуса ASF — 2026-12-06

В «Профилях Steam» появилась кнопка «Проверить статус ASF». Авторизованный loopback endpoint вызывает `steam_asf.получить_статус_бота_asf` только после нажатия; просмотр списка профилей и запуск панели ничего не отправляют. ASF отвечает человекочитаемым текстом, поэтому он ограничивается 4000 символами и выводится как текст. Ошибки upstream не раскрываются. Demo использует синтетический ответ. Команда статуса не подтверждает, что выбранный ASF-профиль принадлежит указанному SteamID64. Live ASF, Steam, бот и торговые действия не запускались.

## 2026-12-06 — ручная проверка SteamID64↔ASF

В «Профилях Steam» добавлена отдельная кнопка явного запроса. Локальный provider перечитывает выбранную запись из валидированной `steam_accounts.json`; адаптер выполняет только ASF V7 GET `/Api/Bot/{botNames}` с IPC Authentication и запретом redirect. Совпадение считается подтверждённым, только когда ASF сообщает `IsConnectedAndLoggedOn=true` и строковый `s_SteamID` точно совпадает с настроенным ASCII SteamID64. Сырые ID ASF не входят в ответ API панели и текст статуса. Невалидный, неоднозначный или offline ответ не подтверждает связь; демо возвращает только синтетическое состояние. Запрос не выполняется при запуске панели или загрузке профилей, ASF не запускается автоматически, склад не меняется.

Проверены адаптер, loopback-маршрут, локальный профиль и Chromium: целевой ASF/Dashboard профиль — **140 passed**, полный набор проекта — **2847 passed, 3 skipped**. Реальный ASF IPC, Steam, бот и торговые действия не запускались. Остался риск, что `s_SteamID` отсутствует или изменит формат в другой версии ASF: в таком случае проверка закрывается ошибкой без подтверждения. Откат — удалить identity provider/route/UI и `проверить_привязку_steamid_asf` вместе с их тестами; исходные профили не меняются.

\r\n
# Центр уведомлений Dashboard — 2026-12-06

Обзор теперь включает компоненты локального снимка со статусом «предупреждение» в центр уведомлений. Для них выводятся только имя компонента и общий текст; поле `подробности` и локальные пути в уведомления не копируются. Chromium тест инъектирует synthetic состояние резервной копии и проверяет текст без `C:/CardBot/...`. Браузерный профиль — **15 passed**, полный `py -3.12 -m pytest -q` — **2848 passed, 3 skipped**. Реальная база, архивы, бот, ASF и внешние API не использовались. Откат — убрать ветку статуса «предупреждение» из `renderOverviewWarnings()` и соответствующую browser-регрессию.
## 2026-12-06 — период финансовой сводки в Dashboard

На главной панели появились периоды «За всё время», «Последние 7 дней», «Последние 30 дней» и «Последние 90 дней»; выбранный диапазон фильтрует подтверждённые финансовые итоги и показывает суточную таблицу выручки/прибыли по UTC. Конечный период fail-closed, если у любой подтверждённой записи нет корректного timezone-aware ISO `occurred_at`, запись имеет дату в будущем либо суммы/валюта не подтверждены. Старый формат без даты по-прежнему агрегируется только за всё время; график не выдумывает историю. Демо содержит только синтетическую текущую дату; скриншот `artifacts/dashboard-preview/dashboard-financial-period.png`. Профиль `tests/test_financial_preview.py tests/test_web_dashboard_status.py tests/test_dashboard_browser.py` — **145 passed**; полный `py -3.12 -m pytest -q` — **2864 passed, 3 skipped**. Реальные финансовые файлы, бот, ASF, площадки и торговые операции не использовались. Откат — revert API/helper/UI/tests/docs этого изменения.

## 2026-12-06 — полноширинная карточка динамики

PR [#413](https://github.com/koka7036-cyber/steam-cart-bot-v2/pull/413) объединён в `main` коммитом `a693676aaa796720adff684499dcba587e040942`. Все CI проверки PR прошли; браузерный тест сравнил ширину карточки графика с полноширинной таблицей заказов, а скриншот обновлён на синтетических данных. Установленное Windows demo-приложение прошло `--smoke-check` (код 0). SHA-256 EXE: `AD58EA73FE7A7BD9855373983701098820546D18F0C07FA1E44AC357584C527A`. Предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-194334-77afba36`. Ярлык `C:\Users\Koka7\OneDrive\Desktop\Steam Cart Manager — демо.lnk` указывает на `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe`, аргументы пустые. После smoke-check demo закрыт; бот и ASF не запущены. Откат — вернуть предыдущий каталог из указанной backup-копии.

## 2026-12-06 — повторная сверка ASF plugin compatibility

Проверены официальные страницы [ASFEnhance 3.0.0.4](https://github.com/chr233/ASFEnhance/releases/tag/3.0.0.4), [ASFEnhance 3.0.0.1 prerelease](https://github.com/chr233/ASFEnhance/releases/tag/3.0.0.1), [ASFFreeGames v1.9.0](https://github.com/maxisoft/ASFFreeGames/releases/tag/v1.9.0), его текущие [csproj](https://github.com/maxisoft/ASFFreeGames/blob/main/ASFFreeGames/ASFFreeGames.csproj) и [.gitmodules](https://github.com/maxisoft/ASFFreeGames/blob/main/.gitmodules), а также [ASFAchievementManager 1.1.0.0](https://github.com/CatPoweredPlugins/ASFAchievementManager/releases/tag/1.1.0.0). ASFFreeGames `main` обновлён до ASF 7.0.0.11 в commit `f817536`, но ещё задаёт `net9.0`; временная копия имеет тот же commit, а прошлый build не создал DLL. Нет опубликованного и проверенного полного набора для ASF 7.0.1.0/.NET 11. Файл `LICENSE.txt` в этом commit содержит GNU AGPL v3; портирование и распространение требуют отдельного соблюдения лицензии. Никакие ASF/плагины/настройки production не менялись; аккаунты и IPC не запускались. Не повторять build этого же commit без изменения кода или toolchain.

Повторная сборка временной копии после изменения только там target framework до `net11.0` и package references восстановила пакеты и собрала ASF 7.0.0.11, но сам ASFFreeGames не скомпилировался (23 ошибки, включая несовместимые интерфейсы ASF 7 и OpenAPI references). DLL не получена, runtime smoke невозможен. Изменённый checkout остался в `%TEMP%`; production ASF и проект не менялись.

## 2026-12-06 — клавиатурный переход к основному содержимому Dashboard

Добавлена первая в порядке Tab ссылка «К содержимому», скрытая до фокуса и доступная с клавиатуры. После перехода ссылка появляется внутри видимой области; Enter фокусирует основной блок страницы. Chromium проверил desktop 1440×900 и mobile 390×844; `tests/test_dashboard_browser.py` — **19 passed**. Снимок focused-состояния сохранён во временном каталоге `C:\Users\Koka7\AppData\Local\Temp\steamcart-dashboard-skip-link.png`. Полный `py -3.12 -m pytest -q` — **2869 passed, 3 skipped**; `git diff --check` прошёл. Windows demo пересобран, установлен со smoke-check (код 0), ярлык проверен. SHA-256 EXE: `4AD70F71D29C89399FDB43EB0FC0D44A34C760F1FAAC684D7DF1F67981E9DF0A`; предыдущая установка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-211902-ef0c91cb`. После проверки процессов SteamCartManager — 0. Бот и ASF не запускались. Откат — вернуть предыдущий каталог из указанной backup-копии и revert ссылки/style/test.

## 2026-12-06 — подсказка прокрутки мобильной навигации

В режиме до 760 px край меню показывает стрелку, если пункты продолжаются за пределами экрана; при достижении конца стрелка пропадает и возвращается после прокрутки назад. Это визуальная подсказка поверх прежнего горизонтального меню: все пункты остаются обычными ссылками, DOM-порядок и бизнес-логика не менялись. Chromium проверил 390×844: `scrollWidth` больше `clientWidth`, подсказка появляется/исчезает при движении, последний пункт доступен. `tests/test_dashboard_browser.py` — **19 passed**; полный набор — **2869 passed, 3 skipped**. Снимок: `C:\Users\Koka7\AppData\Local\Temp\steamcart-dashboard-mobile-nav-cue.png`. Windows demo пересобран, установлен со smoke-check (код 0); SHA-256 EXE: `AA4D17CAB76F2D9763CD07BA9926066ECE478DF94CC2C54D442065A1430A7BD4`; предыдущая сборка сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-213853-3e98b4e7`. Процесс после проверки завершён; бот и ASF не запускались. Откат — вернуть предыдущий каталог из указанной backup-копии и удалить `span`, CSS/JS-индикатор и браузерную регрессию.

## 2026-12-06 — восстановление выбранного мобильного раздела

При восстановлении последней выбранной страницы Dashboard (или переходе по deep link) активная ссылка меню автоматически попадает в видимую область мобильного горизонтального меню. Прокручивается только `nav`, вертикальная позиция страницы остаётся прежней. Прокрутка округляется до целого пикселя: GitHub CI на Linux выявил остаточное обрезание в **0,140625 px**, устранённое округлением в сторону прокрутки. Если активна последняя ссылка, подсказка скрывается и не перекрывает её. Chromium проверил viewport 390×844; `tests/test_dashboard_browser.py` — **20 passed**, полный `py -3.12 -m pytest -q` — **2870 passed, 3 skipped**. Снимок синтетического demo: `C:\Users\Koka7\AppData\Local\Temp\steamcart-dashboard-mobile-restored-navigation.png`. Windows demo пересобран и установлен; smoke-check установленного приложения — код 0, SHA-256 EXE: `CBC0A8485862F9D9BEB5349465396C737B01CD74B942BC912FA5811153251E14`; предыдущая версия сохранена в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261206-221044-10e31b3c`. Ярлык `Steam Cart Manager — демо.lnk` указывает на установленный EXE без аргументов; после smoke-check процессов не осталось. Бот и ASF не запускались. Откат — вернуть предыдущий каталог из указанной backup-копии и отменить изменения `web_dashboard.py` и соответствующий browser regression.
## 2026-12-06 — браузерная проверка локальной сводки Playerok

Добавлен Chromium acceptance test standalone `local_read_only` Dashboard с временной SQLite и одним синтетическим событием Playerok. После ввода локального токена интерфейс показывает агрегаты очереди, скрывает event/order ID, не даёт ошибок JavaScript и не переполняет окно; SHA-256 базы до и после браузерного чтения совпадает. Снимок экрана: `%TEMP%\steam-cart-local-queue-ui\dashboard-local-playerok-queue.png`. Browser профиль — **22 passed**; полный `py -3.12 -m pytest -q` — **2874 passed, 3 skipped**. Реальные данные, внешние API, бот, ASF и торговые операции не использовались. Откат — удалить acceptance test и эту запись.

## 2026-12-07 — подготовительный systemd источник Supplier Vault

Добавлен отдельный Linux loader для фиксированного файла systemd service credentials: только чтение из нормализованного `CREDENTIALS_DIRECTORY`, отказ при symlink и не обычном файле, ограничение 64 КиБ, строгий UTF-8/JSON parser, безопасное закрытие файловых дескрипторов. Фабрика выбирает его только при точном opt-in и `STEAM_CART_SUPPLIER_VAULT_KEY_SOURCE=systemd_credentials`; при ошибке не переключается на другой источник. Добавлены тесты источника и selector, а deployment/security документы описывают systemd `LoadCredential=`. Профиль Windows — **13 passed, 9 skipped**; полная Python 3.12 регрессия — **2888 passed, 12 skipped**. GitHub Actions для PR #437 прошли: Python 3.11/3.12 на Ubuntu (включая Linux-only file tests), browser Dashboard, Windows build, Playerok smoke, PowerShell syntax, CodeQL и Dependency Review. Реальный VPS, секреты, бот, ASF, поставщики и runtime не использовались; фабрика остаётся не подключена к боту. Риск: реальные права на credential, deployment и восстановление на VPS не проверены. Откат — удалить новый loader/тест/ADR/план и revert selector/documentation change.

## 2026-12-07 — сводка заказов ядра на главной странице

Главная read-only панель показывает агрегаты заказов SQLite ядра отдельно от списка последних пяти доступных записей. Авторизованный `/api/orders/summary` возвращает только количества состояний «в работе», «ручная проверка» и «выдача не подтверждена»; legacy-журналы FunPay/Playerok в сводку не входят. Отсутствующая или повреждённая SQLite не превращается в нулевой итог. Демо использует только синтетические записи. Профили на этом этапе: SQLite — **30 passed**, HTTP API — **97 passed**, local Dashboard — **8 passed**, demo API — **1 passed**, полный Chromium dashboard — **22 passed**. Бот, ASF, внешние API и торговые операции не запускались. Риск: показатель намеренно охватывает только durable snapshots торгового ядра, а не все исторические заказы площадок. Откат — revert отдельного коммита, рабочие данные не затрагиваются.

## 2026-12-07 — повторная сверка ASF plugin releases


Актуальные страницы релизов по-прежнему не подтверждают полный набор плагинов для ASF 7.0.1.0/.NET 11: ASFEnhance 3.0.0.4 заявляет ASF 7.0.0.x, ASFFreeGames v1.9.0 остаётся релизом от 2025-03-06, ASFAchievementManager 1.1.0.0 не заявляет совместимость с ASF 7. Найденный отдельный ASF-FreeGamesClaimer MIT v2.0.0 предназначен для ASF 7.0.0.5/.NET 11, но автоматически выполняет `!addlicense asf` для всех настроенных ботов; его не устанавливали и не запускали. Изменения вносились только в документацию проекта; ASF, плагины, настройки, аккаунты, Steam-сессии и автозапуск не затрагивались. Полный активный набор остаётся неподтверждённым, проверенного обновления не выполнялось. Источники и следующее безопасное действие записаны в `docs/ASF_INTEGRATION.md`.

## 2026-12-07 — изолированный smoke кандидатных ASF-плагинов

В отдельной временной копии ASF 7.0.1.0/.NET 11.0.0 одновременно загрузились ASF-FreeGamesClaimer 2.0.0, ASFAchievementUnlocker 1.0.1.0 и ASFEnhance 3.0.0.4; ASF достигла `RegisterBots()` и сообщила об отсутствии настроенных ботов. FreeGamesClaimer явно запускался с `Enabled:false`, что подтвердил журнал; `IPC:false`, `AutoRestart:false`, обновления отключены, файлов аккаунтов не было, команды плагинов не вызывались. Тест остановлен, процессов ASF после запуска не осталось. Хеши официальных архивов и ограничения записаны в `docs/ASF_INTEGRATION.md`.

Результат подтверждает только загрузку этих трёх бинарных файлов в пустом профиле. Он не подтверждает работу с аккаунтами или совместимость замен с прежними рабочими возможностями. FreeGamesClaimer автоматически вызывает `addlicense` по умолчанию, а ASFAchievementUnlocker умеет менять состояние достижений; к production их не подключали. ASFEnhance IPC-подмодуль в тесте не загружался, поскольку IPC был выключен. Активные ASF, бот, конфигурации и автозапуск не менялись; торговые действия не запускались.

## 2026-12-07 — автозапуск бота оставлен выключенным

Проверка Task Scheduler показала `CardBot - AutoStart` и `CardBot - Watchdog` в состоянии Disabled; устаревшего значения `CardBotFarmAutostart` в Windows Run нет. Процессов Telegram-бота, SteamCartManager и ASF не было. `install_autostart.ps1` изменён: без параметров он выключает эти задачи и удаляет только устаревшее значение CardBot, без запуска бота; постоянный запуск доступен только с явным `-Enable`. Целевой regression-test сначала упал на старом скрипте, затем прошёл; профиль Windows/autostart, deployment manifest и launcher — **81 passed**; полный `py -3.12 -m pytest -q` — **2917 passed, 12 skipped**. PowerShell parser и проверенный запуск скрипта без параметров прошли. Ветку `-Enable` намеренно не запускал, чтобы не включать постоянный запуск. Текущие задачи остались выключены, процессов нет. Рабочие данные, credentials, ASF и Telegram runtime не менялись. Откат — revert коммита; он вернёт старое поведение установщика, но не включит ранее выключенные задачи автоматически.

## 2026-12-07 — кандидатный набор ASF проверен на стабильной версии

Официальный `ASF-generic.zip` 7.0.0.11 (стабильный релиз) проверен по опубликованному SHA-512 и запущен только в новой временной копии под .NET 11.0.0. ASF-FreeGamesClaimer 2.0.0, ASFAchievementUnlocker 1.0.1.0 и ASFEnhance 3.0.0.4 загрузились; ASF достиг `RegisterBots()` и сообщил, что конфигов ботов нет. FreeGamesClaimer был явно выключен, IPC и AutoRestart выключены, обновления отключены, команды не вызывались. Тестовый процесс остановлен, активный ASF не запускался. Повторный запуск с аккаунтами, Steam-сессиями и торговыми командами не выполнялся.

Результат закрывает только проверку загрузки трёх DLL на стабильной ASF 7.0.0.11. Совместимость с аккаунтами, восстановление функций ASFAchievementManager и прежнего ASFFreeGames, IPC-модуль ASFEnhance и эксплуатация не проверены. Production ASF, настройки, DLL, credentials, Golden Key, Steam-сессии и автозапуск не менялись. Полная запись и откат — `docs/ASF_INTEGRATION.md`; отмена этого документационного обновления — revert коммита.

## 2026-12-07 — первый визуальный срез Dashboard

Главная read-only панель получила более явное оформление режима просмотра и коротких статусов, подсказка прокрутки таблиц стала компактной и остаётся видимой в desktop/mobile, в тёмной теме добавлен мягкий тёплый radial-gradient. Светлая тема остаётся нейтральной. Бизнес-логика, API, навигация, рабочие данные и торговые операции не менялись.

Новый Chromium-сценарий проверяет акцентную заметку в обеих темах, тёмный градиент, отсутствие градиента в светлой теме, подсказку на 1440×900 и 390×844, отсутствие горизонтального переполнения. Браузерный профиль — **31 passed**, полная Python 3.12 регрессия — **2927 passed, 12 skipped**. Скриншоты синтетического Dashboard: [`dashboard-visual-refresh-dark.png`](../artifacts/dashboard-preview/dashboard-visual-refresh-dark.png), [`dashboard-visual-refresh-light.png`](../artifacts/dashboard-preview/dashboard-visual-refresh-light.png). Вложения BotForge в текущем рабочем наборе отсутствуют, поэтому точное сопоставление с ними не подтверждено. Откат — revert отдельного коммита, который затрагивает шаблон/CSS, браузерный тест и документацию.

## 2026-12-07 — новая сборка установлена в Windows

`scripts/build_windows_app.ps1` завершился успешно и smoke-check сборки прошёл. `scripts/install_windows_app.ps1` установил демо для текущего пользователя и сохранил предыдущую копию в `%LOCALAPPDATA%\Programs\SteamCartManager.backup-20261207-140302-38ab372f`. SHA-256 установленного `SteamCartManager.exe` и сборки совпадает: `B7D272A6AADD2778213381CDE196B2DBC8BE5897C1FDD35189696AD90ED8997C`; дополнительный установленный `--smoke-check` завершился кодом 0. Ярлык `Steam Cart Manager — демо` указывает на `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe` без аргументов. Точная команда запуска: `& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe"`. После проверки процесс закрыт; бот и ASF не запускались. Откат установки: восстановить каталог из указанной backup-копии средствами `scripts/install_windows_app.ps1`.
## 2026-12-07 — сводка очереди Playerok Dashboard

Страница Playerok показывает состояние из последнего локального снимка и пять агрегатов очереди: готово, отложено, обрабатывается, ручная проверка и завершено. Карточки адаптируются под 3/2/1 колонку для широкого, мобильного и очень узкого окна. Текст прямо поясняет, что listener не запущен и не опрашивается, а содержимое событий и ID не показываются. Источники, API и бизнес-логику не меняли.

Проверки: целевой Chromium — **1 passed**; браузерный профиль — **38 passed за 44.82 с**; полный набор Python — **2935 passed, 12 skipped за 217.85 с**. В первом полном прогоне новый тест поймал гонку с отложенной автозагрузкой демонстрационных разделов; тест исправлен ожиданием завершённых UI-снимков и повторный полный прогон прошёл. Мобильный снимок [`dashboard-playerok-queue-mobile.png`](../artifacts/dashboard-preview/dashboard-playerok-queue-mobile.png) визуально проверен.

Windows-приложение собрано и установлено. SHA-256 сборки и установленного EXE совпадает (`04B1C9B215F68BCCC314AB9289A0EA3BC896FCCB2B186E2086CF72B5C907A8AD`), smoke-check — код 0; GUI закрыт. Предыдущая версия — `var/desktop-app-backups/SteamCartManager.backup-20261207-205710-40955e88`. Ярлыки — `var/desktop-shortcuts`; файлы рабочего стола не изменялись. Бот, ASF, внешние подключения и торговые операции не запускались. Откат — вернуть разметку/CSS/счётчики Playerok и тест `test_playerok_queue_metrics_are_readable_without_live_polling`; установленную сборку восстановить из указанной rollback-копии.
