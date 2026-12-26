## Расписания пробных цен

Запустите `python -m pytest -q tests/test_pricing_schedule.py tests/test_pricing_schedule_runner.py tests/test_pricing_schedule_http.py tests/test_pricing_schedule_backup.py`. Браузерная проверка находится в `tests/test_pricing_schedule_browser.py`. Проверяются повторы, аренда, перезапуск, резервирование и управление через панель. Все данные синтетические. Windows-сборка дополнительно проверяет исполняемый файл на временном каталоге.

## План подготовки лотов

Запустите `python -m pytest -q tests/test_listing_publication_plan.py tests/test_listing_dashboard.py tests/test_dashboard_browser.py::test_listing_batch_preview_in_dashboard`. Проверяются свежесть и полнота снимков, точные привязки, повторы и отображение рекомендаций. Используются синтетические данные.

## Репетиция восстановления ASF

Запустите `python -m pytest -q tests/test_asf_plugin_rollback_lab.py tests/test_asf_plugin_bundle_review.py`. Проверяются восстановление, отказ при несовпадении, ошибки записи и очистка временных файлов. Браузерный сценарий `test_asf_full_backup_comparison_is_explicit` проверяет демонстрацию в памяти.

## Очередь фарма и резервный ZIP ASF

Запустите `python -m pytest -q tests/test_asf_farming_queue.py tests/test_asf_plugin_bundle_review.py tests/test_asf_plugin_archive_review.py tests/test_asf_command_http.py`. Браузерные сценарии `test_asf_full_backup_comparison_is_explicit` и `test_demo_asf_command_center_preview_execute_and_history` находятся в `tests/test_dashboard_browser.py`. Используются синтетические данные.

## Сверка выдач и резервной DLL ASF

Запустите `python -m pytest -q tests/test_financial_delivery_reconciliation.py tests/test_asf_plugin_rollback.py tests/test_asf_plugin_update_plan.py tests/test_updater_deployment_manifest.py`. Браузерные проверки находятся в `tests/test_dashboard_browser.py` в сценариях `test_finance_delivery_reconciliation_demo_is_read_only` и `test_asf_plugin_backup_dll_hash_review_is_local`. Используются синтетические данные и файлы.

## Локальная AI-модель и восстановление выдачи

Проверки `tests/test_local_ai_settings.py`, `tests/test_local_ai_panel_settings.py`, `tests/test_listing_backup.py` и `tests/test_shop_sandbox_scenarios.py` охватывают сохранение версии, защиту API, восстановление настроек и сверку неопределённой fake-выдачи. Браузерный сценарий `local_ai_settings_can_be_saved_and_disabled_in_panel` находится в `tests/test_dashboard_browser.py`. Сетевые обращения к модели при сохранении не выполняются.

## Финансовые отчёты по валютам

Запустите `python -m pytest -q tests/test_financial_currency.py tests/test_financial_preview.py tests/test_financial_expenses.py tests/test_financial_report_export.py tests/test_financial_preview_command.py tests/test_dashboard_finance_currencies.py tests/test_dashboard_browser.py::test_finance_currency_selection_and_csv`. Проверяются фильтрация, периоды, неизвестные валюты, CSV и интерфейс на синтетических данных.

## Параметры локального черновика

Запустите `python -m pytest -q tests/test_catalog_product_editor.py tests/test_catalog_product_core_flow.py tests/test_dashboard_catalog_draft.py tests/test_dashboard_browser.py::test_catalog_draft_details_demo_workflow`. Проверяются версия, резервная копия, права редактирования после активации, сохранность сведений покупателя и работа формы.

## Редактор локального каталога

Запустите `python -m pytest -q tests/test_catalog_product_editor.py tests/test_catalog_product_core_flow.py tests/test_catalog_activity_editor.py tests/test_digital_binding_editor.py tests/test_dashboard_catalog_product.py tests/test_dashboard_browser.py::test_catalog_product_editor_demo_workflow`. Проверяются ограничения полей, конфликт версий, сохранность данных, авторизация, демонстрация и резервирование синтетического товара.

## Ручной цифровой склад

Запустите `python -m pytest -q tests/test_manual_digital_stock.py tests/test_manual_stock_core_integration.py tests/test_dashboard_manual_stock.py tests/test_dashboard_browser.py::test_manual_digital_stock_demo_workflow tests/test_supplier_delivery_vault.py`. Проверяются шифрование, повтор партии, конфликт ключей, ротация, конкуренция, блокировка хранилища, авторизация и демоформа. Все материалы синтетические.

## Сведения для покупателя

Запустите `python -m pytest -q tests/test_buyer_details.py tests/test_catalog_buyer_details_editor.py tests/test_dashboard_buyer_details.py tests/test_buyer_consultant.py tests/test_dashboard_browser.py::test_buyer_details_editor_demo_workflow`. Проверяются ограничения текста, совместимость старого каталога, языки, блокировка, конфликт версий, резервирование и форма в браузере.

## История продаж FunPay

Запустите `python -m pytest -q tests/test_funpay_sales_history.py tests/test_dashboard_funpay_sales_history.py tests/test_funpay_sales_history_browser.py`. Тесты используют синтетические HTML-страницы и демопанель. Для браузерного теста нужен Playwright с установленным Chromium. Рабочие учётные данные не используются.

## Подтверждение и резерв цифровых оплат

Запустите `python -m pytest -q tests/test_funpay_verified_inbox_pipeline.py tests/test_playerok_paid_quantity_reader.py tests/test_digital_inbox_shared_stock.py`. Тесты используют временные файлы и поддельные сетевые клиенты. Контракт закреплённого SDK Playerok проверяется при установленном SDK. Проверяются чужая сделка, неподтверждённое количество, отказ источника, повтор и отсутствие выдачи.

## Совместный склад FunPay и Playerok

Запустите `python -m pytest -q tests/test_digital_inbox_shared_stock.py tests/test_funpay_inbox_consumer.py tests/test_playerok_deal_history.py`. Тесты используют временную SQLite и подставные источники. Проверяется конкуренция двух площадок за одну единицу, повтор обработки, неподтверждённая оплата и чтение истории SDK без сети. Тесты не запускают бота и не выдают товары.

## План обновления ASF-плагинов

`tests/test_asf_plugin_update_plan.py` проверяет версии, источники, отсутствие доказательств, ограничение ответа GitHub и изоляцию демо. `tests/test_dashboard_asf_plugin_evidence.py` проверяет авторизацию и отсутствие вызовов ASF при построении плана. Браузерный сценарий проверяет форму и сброс результата при смене профиля.
## Предпросмотр действий фарма ASF

`tests/test_asf_command_center.py` и `tests/test_asf_command_http.py` проверяют параметры, неоднозначные привязки, авторизацию и запрет исполнения. Браузерный сценарий `test_demo_asf_command_center_preview_execute_and_history` проверяет форму и сброс результата. Все проверки используют локальные данные.

## Пакетные черновики поставщиков

`tests/test_supplier_catalog_staging.py` проверяет актуальность, повторное сохранение и откат всей транзакции при заполненном журнале. Браузерный сценарий `test_supplier_staging_demo_workflow` проверяет предпросмотр, сохранение и сброс подтверждения после изменения формы. Проверки используют локальные данные.

## Сравнение цифрового заказа со складом

Тесты точного чтения и локального HTTP-сценария проверяют товары за пределами первых 100, недостаток остатка, актуальность отметок и отсутствие изменений базы. Браузерный сценарий проверяет демонстрационное сравнение. Для отката кода отмените коммит этапа. Сохраните локальный журнал отметок.

## Ручная сверка цифровых заказов

Проверки `tests/test_digital_review_staging.py` и `tests/test_digital_review_staging_dashboard.py` покрывают хранение, конфликты версий, входные данные и авторизацию. Браузерный сценарий `test_manual_digital_review_demo` проверяет форму и мобильную компоновку на синтетических данных. Для отката кода отмените коммит этапа. Локальный журнал сохраните.

## Сверка заказа FunPay

Тесты поддельного транспорта проверяют адреса чтения, принадлежность заказа, статус, количество и отсутствие записи данных. Браузерный сценарий проверяет явный запуск. Реальный аккаунт не использовался.

## Сверка сделки Playerok

Контрактные тесты проверяют владельца, направление, статус и несовпадение объявления. Отдельная проверка закреплённого SDK использует поддельный транспорт в CI. Браузерный сценарий проверяет отсутствие запроса до нажатия кнопки. Реальная площадка не вызывалась.

## Проверка цифровых заказов

На Windows проверены адаптеры, чтение SQLite без изменения базы, HTTP с авторизацией, локальный журнал и пакет обновления. Проверка Edge покрывает оба демонстрационных заказа, неизвестный номер и мобильную компоновку. Первому запуску проверок установщика мешал некорректный дескриптор стандартного ввода среды. Повторный запуск с корректным вводом прошёл. [Снимок](../artifacts/dashboard-preview/digital-order-review-20261230/README.md).

## Проверка редактора цифровых привязок

На Windows прошли 163 связанных теста и 2 сценария Edge. Проверены авторизация, подтверждение, конфликт версии, блокировка хранилища, сохранение исходной копии и отказ записи при ошибке истории. Браузер проверил демонстрационные сохранение и удаление, а также мобильную компоновку. git diff --check прошёл. Реальные торговые операции не выполнялись.

Снимки находятся в [папке проверки](../artifacts/dashboard-preview/digital-binding-editor-20261224/README.md).

## Универсальные цифровые привязки

На Windows прошли 194 связанных теста, включая модель, каталог, команды, HTTP, тестовый магазин, проверку обновления и три сценария Edge. После изменения компоновки дополнительно проверен браузерный сценарий при ширине 1440 и 390 пикселей. [Снимок расчёта](../artifacts/dashboard-preview/digital-marketplace-bindings-20261230/README.md) использует вымышленные данные.

## Проверка диагностики привязки FunPay

Запустите tests/test_marketplace_order_adapter.py, tests/test_funpay_cardinal_bridge.py и tests/test_funpay_candidate_preview.py. Браузерный сценарий test_funpay_candidate_demo_is_read_only в tests/test_dashboard_browser.py проверяет отображение причины и отсутствие торговых действий. Использованы синтетические данные. На Windows прошли 115 связанных тестов, включая проверку Edge. Снимок находится в artifacts/dashboard-preview/funpay-binding-diagnostics-20261230/.

## Проверка индекса чатов FunPay

```powershell
py -3.12 -m pytest -q tests/test_funpay_inbox_index.py tests/test_funpay_inbox_index_dashboard.py tests/test_dashboard_funpay_index_integration.py tests/test_funpay_chat_reader.py tests/test_funpay_chat_dashboard.py tests/test_updater_deployment_manifest.py
```

На Windows прошли 79 тестов, включая Edge при ширине 1920 и 390 пикселей. Проверены подмена и повреждение журнала, группировка, ограничения списка, выбор ID без запроса переписки. Снимок находится в [папке проверки](../artifacts/dashboard-preview/funpay-chat-index-20261230/README.md).

## Проверка просмотра переписки FunPay

```powershell
py -3.12 -m pytest -q tests/test_funpay_chat_reader.py tests/test_funpay_listing_reader.py tests/test_funpay_chat_dashboard.py tests/test_dashboard_funpay_chat_integration.py tests/test_updater_deployment_manifest.py
```

На Windows прошли 69 тестов, включая Edge. Проверены ошибки авторизации и сети, перенаправления, неверные и повторные ID, маскирование ключа и перенос только сообщения покупателя. Использовались поддельные ответы. Снимок находится в [папке проверки](../artifacts/dashboard-preview/funpay-inbox-20261230/README.md).

## Проверка проектных черновиков Steam

```powershell
py -3.12 -m pytest -q tests/test_steam_profile_drafts.py tests/test_steam_profile_drafts_dashboard.py tests/test_dashboard_steam_drafts_integration.py tests/test_steam_profile_import.py tests/test_updater_deployment_manifest.py tests/test_dashboard_local.py
```

Локальный прогон Windows с браузером Edge дал 140 passed. Проверены импорт, конфликты версий и привязок, повреждённые файлы, авторизация, неизменность действующих профилей и браузерное редактирование с удалением. Снимок находится в [папке проверки](../artifacts/dashboard-preview/steam-profile-drafts-20261230/README.md). Для обычного браузерного запуска требуется установленный Chromium Playwright.

## Размещение файлов Windows-панели

```powershell
py -3.12 -m pytest -q tests/test_desktop_app.py
powershell -NoProfile -File tests/test_create_windows_shortcuts.ps1
```

Локально прошли 35 тестов панели и манифеста обновления, проверка ярлыков PowerShell и `desktop_app.py --smoke-check`. Проверка кодировок и `git diff --check` прошли. Проверены отдельные профили демо и локального режима, сохранение существующих заметок, отказ при недоступном или перенаправленном каталоге и аргументы ярлыков. Тесты используют временные файлы.


## Проверка перехода к кандидату FunPay

Выполнены `tests/test_dashboard_demo.py` — 9 passed и шесть затронутых браузерных сценариев — 6 passed в установленном Edge через Playwright. Отдельный сценарий `test_funpay_candidate_demo_is_read_only` подтвердил переход без запроса, чтение кандидата по нажатию и отклонение неверного ввода. Проверено игнорирование устаревшего ответа после смены номера. Использованы только синтетические данные. Снимки 1440×900 находятся в [папке проверки](../artifacts/dashboard-preview/funpay-candidate-20261224/README.md). Полная проверка Windows и Chromium выполняется в CI.

## Локальные метки Steam v2, #1030

```powershell
py -3.12 -m pytest -q tests/test_steam_account_metadata.py tests/test_dashboard_local.py
py -3.12 -m pytest -q tests/test_dashboard_browser.py -k "local_steam_legacy_metadata or local_steam_profile_labels or local_steam_metadata"
```

Проверяются чтение v1 без записи, сохранение точной копии, привязка v2, смена имени и владельца, временно отсутствующие профили, повтор идентичности, повреждённая или конкурентно изменённая запись, отдельное подтверждение в UI и отказ от неверного типа флага. Локально выполнено **70 passed** для хранилища и API и **6 passed** для затронутых браузерных сценариев в Microsoft Edge 159.0.4402.78; новый сценарий повторно прошёл **1 passed** после настройки снимка. Использовались временные синтетические файлы. Steam, ASF, `C:\CardBot` и торговые операции не запускались. CI PR ещё не проверен.

Обновление 2026-12-24: тест запускает два отдельных процесса с собственными экземплярами `SteamAccountMetadataStore` и подтверждает сохранение обоих параллельных изменений. Обновлённый прогон хранилища и API — **71 passed**; браузерные **6 passed** относятся к предыдущему коммиту до блокировки. Новая версия PR CI ожидает запуска.

## Настройка меток пробных профилей, #1026

```powershell
py -3.12 -m pytest -q tests/test_steam_demo_import.py tests/test_steam_account_metadata.py tests/test_steam_profile_import.py tests/test_steam_profile_import_dashboard.py tests/test_dashboard_demo.py tests/test_steam_account_panel.py tests/test_updater_deployment_manifest.py tests/test_dashboard_local.py
py -3.12 -m pytest -q tests/test_dashboard_browser.py -k "steam_trial or steam_account_trial or steam_account_import or steam_metadata or steam_profile_labels"
```

Прошли 139 проверок сервера и совместимости. Из девяти браузерных сценариев восемь прошли сразу. Для проверки конфликта исправлено создание второго независимого окна Playwright. Этот сценарий прошёл при повторном запуске. Проверены потеря подтверждения, параллельные изменения и сброс при отмене импорта. На ширине от 320 до 2560 пикселей нет горизонтальной прокрутки страницы. В WebView2 при 1920×1080 и 2560×1440 проверены правки обоих профилей, возврат исходных меток и отмена. Использовались только вымышленные значения.

## Пробное добавление профилей, #1024

```powershell
py -3.12 -m pytest -q tests/test_steam_demo_import.py tests/test_dashboard_demo.py tests/test_steam_profile_import_dashboard.py tests/test_dashboard_browser.py -k "steam or asf or dashboard_demo"
```

Прошли 92 проверки. Охвачены две отдельные демоверсии, два одновременных запроса одной версии, конфликт второй записи, устаревшие подтверждения, потеря ответа после добавления, запрет операции в локальном режиме и недоступность чужих снимков. В Chromium проверены ширины от 320 до 2560 пикселей. В WebView2 проверены добавление, отсутствие выбора пробных строк для команд и отмена при размерах 1920×1080 и 2560×1440. Окно и временный профиль закрыты.

## Проверка файла профилей, #1022

```powershell
py -3.12 -m pytest -q tests/test_steam_profile_import.py tests/test_steam_profile_import_dashboard.py tests/test_dashboard_browser.py -k "steam_profile_import or steam_account or steam_profile or steam_history or steam_funpay or steam_inventory_page or profile_summary or steam_move or steam_reconciliation"
```

Прошли 89 тестов. Отдельно прошли 274 проверки совместимости панели, профилей, диагностики ASF, Windows и манифеста обновления. Проверены размер и число профилей на границе лимита, повторные ключи, частичные конфликты, подмена файла, закрытие доступа, обрыв сети и запоздалый ответ. Временный каталог с вымышленной конфигурацией проверен через Chromium, в том числе при отсутствии и повреждении файла. Внешние обращения блокировались. Два размера WebView2 проверены при разных масштабах. В Chromium проверена ширина от 320 до 2560 пикселей.

## Сохранённая проверка обмена, #1020

На Windows в Python 3.12 прошли 364 серверные проверки и 26 сценариев Chromium по истории и профилям. Затем четыре дополнительных теста воспроизвели устаревшую причину спора при сомнительной дате повторной попытки. После исправления прошли 122 теста с фильтром `steam_funpay or offer_service` в модулях истории, сверки и проверки обменов. Выборки пересекаются.

На временной базе проверены спорная отметка принятия, более ранняя дата, дубль номера, ручная сверка, ошибочное количество карт и переход к другому профилю. Подмена проверила отсутствие вызовов ASF. Содержимое файла заказов и базы до и после чтения совпало. Проверка ответов не выявила исходных идентификаторов или заметок.

В Chromium сверены пять размеров от 320 до 2560 пикселей. В окне WebView2 проверены 1920 × 1080 и 2560 × 1440, фильтр, сброс профиля, одна метка времени на страницу примеров и закрытие окна. Временные профили удалены. [Снимки демо](../artifacts/dashboard-preview/steam-offer-evidence-20261223/). Все заказы вымышлены.

## Причины проверки FunPay, #1018

При повторной проверке на двух вымышленных заказах выяснилось, что несовпадение получателя и неверное количество карт сопровождались одинаковым текстом. После уточнения причин все 72 теста с фильтром `steam_funpay` прошли. В их числе 11 проверок кодов прежнего журнала и устаревших причин. Снимки Chromium и WebView2 обновлены.

На Windows с Python 3.12 прошли 263 серверные проверки и 26 сценариев Chromium по истории, профилям и сверке. Новые проверки воспроизвели отсутствие причин, потерю ожидающего подтверждения предложения и приём недопустимой подписи. После правки узкого экрана и уточнения статуса повторной попытки прошла выборка из 61 теста по фильтру `steam_funpay` в модулях истории, сверки и браузера. Выборки пересекаются.

Временные файлы и SQLite позволили проверить две одинаковые строки с разным результатом сверки оплаты. В Chromium при ширине 390 пикселей пояснение сначала занимало 88 пикселей. После исправления оно занимает 304 пикселя из 328 с учётом внутренних отступов. В WebView2 проверены две темы и два профиля, включая смену фильтра и очистку результатов. [Снимки демо](../artifacts/dashboard-preview/steam-funpay-reasons-20261222/). Pyflakes, `node --check` и `git diff --check` прошли.

## Сверка с прежним журналом FunPay, #1012

22 декабря 2026 года на Windows с Python 3.12 в выборке из 604 серверных тестов прошли 603. Единственная ошибка выявила пропуск `services/legacy_migration_audit.py` в обновляторе. После добавления зависимости прошли все 17 проверок `tests/test_updater_deployment_manifest.py`. В выборку входит 47 тестов `tests/test_steam_funpay_history.py`. В Chromium прошли 74 сценария `tests/test_dashboard_browser.py -k "steam or asf or profile or disabled_actions"`. Pyflakes, проверка JavaScript через Node.js и `git diff --check` прошли.

Два вымышленных владельца используют совпадающие номера предметов. Проверены повтор одного обмена, новый резерв того же заказа, расхождение оплаты, неразрешённая попытка SQLite, отсутствие и повреждение файлов, запрет записи служебных файлов WAL. Дополнительная проверка в Chromium с временным магазином показала 50 и 3 строки, HTTP 409 после изменения файла и HTTP 412 при смене привязки. Клиент ASF не создавался.

В WebView2 проверены четыре записи резервного профиля при 1920 × 1080, две записи с фильтром при 2560 × 1440 и переход на основной профиль. В Chromium проверена ширина от 320 до 2560 пикселей. [Снимки демо](../artifacts/dashboard-preview/steam-funpay-history-20261222/). Временные профили этой проверки закрыты и удалены. Реальные обмены и рабочие данные не использовались.

## Попытки выдачи профиля Steam, #1010

22 декабря 2026 года на Windows с Python 3.12 прошли 554 серверные проверки, включая изолированный магазин, ручную сверку тестовых выдач и обработку тестовых ответов Steam. В Chromium прошёл 71 сценарий по фильтру `steam or asf or profile or disabled_actions`. Pyflakes, `node --check` и `git diff --check` прошли.

- После добавления кнопки «Выдачи на проверке» прошли 30 целевых сценариев Chromium по фильтру `steam_history or steam_profile or steam_account or steam_dialog or disabled_actions`. Проверены переход с нужным фильтром, возврат к полному журналу того же профиля, отсутствие кнопки у профиля без спорных карт и отсутствие вызовов ASF. Переход проверен и в WebView2.
- Проверены 51 попытка на двух страницах, повтор и отсутствие события начала, несовпадение заказа и резерва, привязка без события аудита, неверный формат номера, чужой профиль и переход между разными представлениями. После сверки подтверждённые попытки исчезают из выборки «Требуют проверки».
- На изолированной SQLite локальная панель показала три события одной попытки. После добавления тестовой ссылки метка изменилась на «Есть привязка», состояние осталось «Нет подтверждения». Другой владелец получил пустой список. При смене привязки получен HTTP 412. Клиент ASF не создавался, при чтении содержимое SQLite не изменилось. В сквозной проверке Playwright тело ответа 412 прочитано при перехвате запроса с ограничением времени, поскольку чтение уже закрытого ответа зависало.
- Проверены [демо Chromium](../artifacts/dashboard-preview/steam-delivery-attempts-20261222/) и Windows WebView2 при логических размерах 1920 × 1080 и 2560 × 1440, узкий экран Chromium от 320 пикселей, выбор профиля и сброс строк. Временные каталоги этих проверок удалены.

## Поиск и страницы истории профиля Steam, #1008

22 декабря 2026 года на Windows с Python 3.12 прошли 473 проверки серверной части и 70 сценариев `tests/test_dashboard_browser.py -k "steam or asf or profile or disabled_actions"`. Pyflakes, проверка JavaScript через `node --check` и `git diff --check` прошли.

- `tests/test_steam_profile_holds.py` проверяет отбор до ограничения числа строк, совпадение времени событий, двух владельцев, расхождения в составе и изменение статуса после сверки.
- `tests/test_steam_inventory_reconciliation.py` проверяет старые выдачи за первой страницей, новый заказ между запросами, неверный формат, чужой профиль и смену привязки. До исправления «Новее» не сохраняла начало просмотра. Теперь при возврате получаются те же 50 записей, а новый запрос с начала показывает новый заказ.
- В отдельной SQLite с двумя вымышленными владельцами локальная панель Chromium показала 50 новых событий и три более ранние строки одной выдачи. Фильтр нашёл эти три строки с первой страницы. После смены привязки получен HTTP 412. Проверены отсутствие вызовов ASF и неизменность файла базы при чтении.
- В [демо Chromium](../artifacts/dashboard-preview/steam-history-pages-20261222/) проверена ширина от 320 до 2560 пикселей. В Windows WebView2 проверены логические размеры 1920 × 1080 и 2560 × 1440 при масштабе Windows 225%, обе темы, переходы и очистка истории при смене аккаунта. Временные профили удалены после закрытия окон.

## История операций выбранного профиля Steam, #1006

22 декабря 2026 года на Windows с Python 3.12 прошли 468 проверок серверной части и 69 сценариев `tests/test_dashboard_browser.py -k "steam or asf or profile or disabled_actions"`. Pyflakes, проверка синтаксиса JavaScript и `git diff --check` прошли.

- `tests/test_steam_profile_holds.py` и `tests/test_sqlite_trading_read_model.py` проверяют состав резерва, совпадение номеров предметов разных владельцев, неизвестный результат после перезапуска, подтверждение и отказ после сверки, освобождение и повторное резервирование. Противоречивое событие подтверждения при ещё не завершённой выдаче отклоняется.
- В `tests/test_steam_inventory_reconciliation.py` проверены доступ, смена привязки при ответе и при исключении, отсутствие базы, сокращение после 50 событий и запрет передачи произвольных записей аудита.
- В сквозной проверке локальной панели Chromium у первого тестового профиля показаны три события одной неподтверждённой выдачи, у второго одно событие резерва. После смены привязки получен HTTP 412, таблица очистилась. Клиент ASF не создавался, байты SQLite остались прежними, временная база и профиль удалены.
- В [демо Chromium](../artifacts/dashboard-preview/steam-profile-history-20261222/) проверены переход из карточки, фильтр, сброс при потере доступа, опоздавшие ответы и ширина 320–2560 пикселей. В Windows WebView2 проверены состояния строк двух профилей, фильтр и отсутствие переполнения при логических размерах 1920 × 1080 и 2560 × 1440. Снимки нативного окна хранятся в `var/steam-profile-history-native/`.

## Предпросмотр перемещения между профилями, #1004

22 декабря 2026 года на Windows с Python 3.12 прошли 448 проверок API, адаптеров, резервов, SQLite, правил наборов и комплекта обновления. В `tests/test_dashboard_browser.py -k "steam or asf or profile or disabled_actions"` прошли 66 сценариев. Pyflakes, проверка синтаксиса JavaScript и `git diff --check` прошли.

- `tests/test_steam_move_preview.py` проверяет взаимоисключающие причины, неизвестную выдачу, совпадение номеров у разных владельцев, некорректные и изменившиеся журналы. Тест пустого снимка выявил пропуск проверки повреждённой базы. После исправления ошибка не заменяется нулём.
- `tests/test_steam_move_dashboard.py` использует два подменённых клиента, подлинный обработчик локального API и отдельную базу. Проверены отказы до и после снимка, смена получателя во время таймаута, смена каталога и правил, неполный снимок и повтор после создания резерва. Тесты в `tests/test_sqlite_trading_read_model.py` воспроизводят потерю прямой связи с резервом и отдельно проверяют последний пакет из 10 000 единиц и историю освобождения.
- В отдельном сценарии Chromium с временной SQLite и подменой ASF получено две подходящие карты. После смены метки осталась одна. Смена получателя в файле вернула HTTP 412 без нового вызова ASF. Старые цифры исчезли, байты базы не изменились.
- В демо Chromium проверена ширина от 320 до 2560 пикселей. В окне WebView2 подтверждены логические размеры 1920 × 1080 и 2560 × 1440, восемь счётчиков и отсутствие горизонтальной прокрутки. [Снимки браузера](../artifacts/dashboard-preview/steam-move-preview-20261222/). Снимки нативного окна хранятся локально в `var/steam-move-preview-native/`.

## Снимок Steam и метки обмена, #1003

При первой проверке #1002 в GitHub Actions обнаружены пропуск источника снимков в комплекте обновления и активный цвет отключённой кнопки. Оба дефекта исправлены. В Windows на Python 3.12 прошли 361 тест API, адаптеров, SQLite, резервов и комплекта обновления, а также 64 браузерных сценария из `tests/test_dashboard_browser.py -k "steam or asf or profile or disabled_actions"`.

- В снимке из 501 строки проверены итоги по всем картам. Ещё один тест передаёт 500 строк с длинными кириллическими именами и разными метками. До исправления сервер возвращал HTTP 503. Теперь ответ укладывается в 256 КиБ и содержит максимально возможное число целых строк. Суммы сохранились, 250 карт в каждой из двух групп.
- В API и браузере проверено отклонение снимка, где только видимых карт больше общего числа. Сокращённый ответ без разбивки показывает прочерки. Фильтры игры и обмена проверены совместно, включая неизвестную метку и сброс предыдущего результата.
- В Chromium при ширине 320, 390, 1920 и 2560 пикселей таблица и страница помещаются по ширине. В демо WebView2 проверены оба профиля, строки и счётчики при 1920 × 1080 и 2560 × 1440. [Снимки интерфейса](../artifacts/dashboard-preview/steam-reconciliation-20261221/). Значения вымышлены, запросы к работающему ASF не выполнялись.

## Сверка инвентаря Steam, #1001

Локальная проверка на Windows с Python 3.12 использует вымышленные профили, подмену клиента IPC и отдельную базу SQLite. ASF, Telegram-бот и обмены не запускались.

- Сценарий с двумя владельцами подтверждает, что одинаковый asset ID не объединяет их резервы. На одном профиле из шести карт в резерве найдено две. На втором найдена одна карта в резерве и одна из двух на ручной проверке. После смены привязки старый запрос получил HTTP 412 без вызова клиента. Неполная страница скрыла результат, повтор с полной страницей вернул правильные числа. База побайтно не изменилась.
- В общем прогоне до исправления двух одновременных запросов прошли 339 проверок адаптера, профилей, API и SQLite. Дополнительные тесты воспроизвели устаревшие сведения при смене бота во время таймаута и возможность начать сверку при незавершённой проверке владельца. После исправления `py -3.12 -m pytest -q tests/test_steam_inventory_reconciliation.py tests/test_dashboard_local.py tests/test_dashboard_demo.py tests/test_web_dashboard_status.py` — 177 пройдено.
- `py -3.12 -m pytest -q tests/test_dashboard_browser.py -k "steam or asf or profile"` — 62 пройдено. Включены смена профиля, повтор, таймаут, противоречивые счётчики, отбрасывание запоздалого ответа, отказы HTTP 401, 409 и 412, фильтр игры и сброс выбора.
- Проверены [тёмная и светлая темы в Chromium](../artifacts/dashboard-preview/steam-reconciliation-20261221/), отсутствие горизонтального переполнения от 320 до 2560 пикселей и оба результата в нативном WebView2 при 1920 × 1080 и 2560 × 1440. Снимки нативного окна хранятся локально в `var/steam-reconciliation-native/`.

## Сводка резервов Steam, #999

На Windows с Python 3.12 использованы синтетические записи SQLite и подменённые ответы ASF. Сценарии включают одинаковый asset ID у двух владельцев, набор из пяти карт, повторное резервирование после отмены, восстановление прерванной выдачи, ручную проверку, повреждённые связи, отказ в доступе и смену SteamID64 или бота при прежнем имени профиля. При несовпадении версии проверено отсутствие обращения к ASF.

- `py -3.12 -m pytest -q tests/test_steam_profile_holds.py tests/test_sqlite_trading_read_model.py tests/test_dashboard_local.py tests/test_dashboard_demo.py tests/test_web_dashboard_status.py` охватывает 224 теста. После добавления проверки версии 223 прошли, при одном запросе к отключённому управлению ASF возник WinError 10053. Отдельно прошли оба сценария запрета и все 44 теста файла `test_dashboard_local.py`. В серии из 120 запросов к отключённому обработчику получены 120 ответов HTTP 405. Причина единичного обрыва не установлена.
- `py -3.12 -m pytest -q tests/test_dashboard_browser.py -k "steam or asf or profile"` — 58 пройдено. В том числе проверены разделение счётчиков, отсутствие данных, ноль, повторная загрузка, сброс при HTTP 401 и 412, ширина от 320 пикселей.
- В [Chromium](../artifacts/dashboard-preview/steam-owner-holds-20261221/) проверены обе темы и мобильное окно. В отдельном демоокне WebView2 на 1920 × 1080 и 2560 × 1440 проверены оба набора значений и отсутствие переполнения. Снимки нативного окна хранятся локально в `var/steam-owner-holds-native/`. Подключений к реальным Steam и ASF не было.

## Карточка профиля Steam от 21 декабря 2026 года

Локально проверено на Windows и Python 3.12. До реализации три сценария воспроизводили отсутствие карточки и старую отметку привязки после повторного запроса. При визуальной проверке дополнительно воспроизведены уход списка за нижний край окна и сохранение карточки при отказе в доступе. После исправлений прошли 56 браузерных тестов и 284 теста API, локальной панели, демо, Steam и ASF.

- `py -3.12 -m pytest -q tests/test_dashboard_browser.py -k "steam or asf or profile"` проверяет выбор и смену аккаунта, повторные запросы и отложенные ответы, доступ, обработку меток и мобильные карточки. Отдельно проверено, что неправильное имя бота или настроенный SteamID64 не обновляют снимок.
- Для воспроизведения изолированной проверки откройте «Профили Steam», загрузите список, откройте резервный профиль. Три проверки выполняются по отдельности. В демо видны одна текущая игра, две карточки и отсутствие подтверждённой привязки. Кнопка перехода в инвентарь сохраняет второй профиль и не запрашивает новый снимок.
- [Снимки Chromium](../artifacts/dashboard-preview/steam-profile-card-20261221/) получены без внешних запросов и ошибок страницы. В нативном WebView2 проверены карточка, три действия и переход к инвентарю. При масштабе Windows 225% и клиентской области 3456 × 1944 заданы коэффициенты тестового WebView2 0,8 и 0,6. Измеренные размеры страницы составили 1920 × 1080 и 2560 × 1440. Системные параметры монитора не менялись.

## Проверка каталога от 21 декабря 2026 года

В Windows на Python 3.12 прошли 515 тестов по каталогу, панели, консультанту, поставщикам, лотам и связанным операциям. Для мобильного режима сначала воспроизведены две ошибки вёрстки. После исправления прошли четыре проверки браузера по фильтру `synthetic_product_catalog or mobile_overflowing_tables or catalog_activity or warehouse or inventory_rows` в `tests/test_dashboard_browser.py`.

Проверены 103 товара, переход через сотую позицию и назад, поиск по кириллице, запоздалый ответ с ошибкой, недоступная сводка, отсутствие записи в каталог и отказ от рекомендации неактивного товара. Для ручного воспроизведения в демо откройте «Активные» на главной. Должны появиться три строки, включая ключ с нулевым количеством. Поиск «дополнение» оставляет одну строку.

Chromium показал тёмную и светлую темы в окнах 390 × 844, 1920 × 1080 и 2560 × 1440. При получении снимков ошибок страницы и внешних запросов не было. Отдельно проверен переход в нативном WebView2 при масштабе 225%, окно 1428 × 865 в логических пикселях. Временный профиль удалён при завершении. Физические настройки монитора не менялись.

## Обзор магазина и файлы Windows — 2026-12-20

В локальном прогоне `py -3.12 -m pytest -q tests/test_sqlite_trading_read_model.py tests/test_web_dashboard_status.py tests/test_dashboard_demo.py tests/test_dashboard_local.py tests/test_dashboard_browser.py tests/test_financial_expenses.py` прошли 360 тестов из 362. Два теста ожидали прежнюю прокрутку таблицы при ширине 1440 и шесть карточек сервисов. Теперь проверяются фактическая ширина таблицы, отсутствие лишней подсказки на ПК, её наличие на телефоне и седьмая карточка поставщиков. Оба теста после уточнения прошли отдельно. Для режима сокращённой анимации также прошла проверка цветов при смене темы и переходе к мобильному виду.

На синтетических данных проверены смена периода с задержанным ответом, нулевая прибыль, переходы по состоянию заказа, недоступная сводка, отзыв доступа и запоздавшие ответы настроек, истории и журналов. [Снимки](../artifacts/dashboard-preview/home-summary-20261220/) получены при запрете внешних запросов. Нижняя граница блоков заказов и динамики составила 834, 889 и 937 пикселей при высоте окна 900, 1080 и 1440 соответственно. Ошибок страницы и внешних запросов не было.

В первом Linux-прогоне PR #996 два теста из 145 выявили переполнение таблицы. Широкий шрифт воспроизвёл эффект в Windows. После переноса длинных ID и сокращения заголовка количества таблица занимает 499 из доступных 499 пикселей вместо 540. Все 9 связанных браузерных проверок прошли локально. В нативном WebView2 через `desktop_app.py` при масштабе 225% проверены главная и выдачи без подтверждения, видимая область 1428×865 логических пикселей. Снимки содержимого окна 3213×1947 хранятся локально в `var/dashboard-native-preview/`.

В PowerShell и Windows PowerShell прошли тесты `tests/test_create_windows_shortcuts.ps1` и `tests/test_install_windows_app.ps1`. Проверены сохранность заметок, два ярлыка после повторного запуска, восстановление после ошибки запуска и прерванной установки. Прошли `tests/test_windows_install_journal.ps1` и 19 проверок `tests/test_windows_update_package.py`. Два теста установки используют один пользовательский мьютекс. При параллельном запуске одна проверка Windows PowerShell завершилась ошибкой, при последовательном запуске прошла.

## Валюты в разделе поставщиков — 2026-12-20

`py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_supplier_batch_staging_demo_workflow tests/test_dashboard_browser.py::test_supplier_staging_demo_workflow tests/test_dashboard_browser.py::test_demo_pricing_page_shows_unsaved_preview_without_write_requests` — **3 passed**. До правки ожидание локализованного названия валюты завершилось ожидаемым провалом на прежнем значении `Российский рубль (RUB)`. Проверены русские обозначения RUB/USD, передача машинных кодов валют, суммы баланса из целых копеек, история и подготовка товаров. Все ответы — синтетические, демосервер без внешних API и торговых операций. Скриншоты находятся в `artifacts/dashboard-preview/supplier-currency-display-20261220/`.

## Windows-сборка main с SDK Playerok — 2026-12-20

`scripts/build_windows_app.ps1 -IncludePlayerokSdk` — успешно; `pip check`, `--smoke-check`, `--shop-sandbox-check`, `--plugin-wasm-check` и `--playerok-sdk-check` — успешно. `scripts/install_windows_app.ps1 -IncludePlayerokSdk -PreserveBackups` — код 0; установочные smoke-check, тестовый магазин и Playerok SDK — успешно. SHA-256 сборки и установленного EXE совпадает (`A4DFC2E3B6489CE465123C1BC93D3371F13F08BFC2EFC1CA96903849BA5DA509`). Проверка выполнена локально; внешние API, бот, ASF и реальные операции не запускались.

## ACK событий Playerok и вывод браузерных снимков — 2026-12-20

- `tests/test_playerok_monitor.py -k callback_result_is_unexpected` проверяет новый callback, replay и relay восстановления: `0`, пустая строка и произвольный объект не подтверждают обработку; durable-записи остаются на месте (**9 passed**).
- Связанные Playerok тесты — **211 passed**; полный `py -3.12 -m pytest -q` — **3902 passed, 18 skipped**.
- ASF screenshot test сохраняет файлы во временный `tmp_path`, если `DASHBOARD_SCREENSHOT_DIR` не задан; при явном каталоге CI его поведение сохраняется (**1 passed**).
- Все данные синтетические. Внешние API, бот, ASF, `C:\CardBot` и торговые операции не запускались.

## Подсказка прокрутки боковой навигации — 2026-12-19

`py -3.12 -m pytest -q tests/test_dashboard_browser.py -k 'navigation or sidebar_brand_stays_visible_when_navigation_scrolls'` — **13 passed**; затем полный `py -3.12 -m pytest -q tests/test_dashboard_browser.py` — **143 passed за 184,10 с**. Отдельно проверены dark/light при viewport 1920×1080, видимость при наличии ссылок ниже, скрытие у конца меню и отсутствие изменения мобильного горизонтального режима. Снимки synthetic demo: `artifacts/dashboard-preview/navigation-scroll-cue-20261219/dashboard-sidebar-scroll-cue-dark.png` и `dashboard-sidebar-scroll-cue-light.png`. ASF, бот, реальные площадки и торговые операции не запускались.

## 2026-12-19 — явный возврат Playerok и резерв склада

`py -3.12 -m pytest -q tests/test_web_dashboard_playerok_inbox.py tests/test_sqlite_trading_store.py tests/test_playerok_sdk_chat_contract.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_monitor.py tests/test_playerok_listing_reader.py tests/test_playerok_inbox_worker.py tests/test_playerok_inbox_consumer.py tests/test_playerok_event_spool.py tests/test_playerok_event_adapter.py tests/test_playerok_chat_reader.py tests/test_marketplace_order_adapter.py` — **356 passed, 2 skipped**. Дополнительно базовый профиль consumer/store — **111 passed**. Полный PR CI на head `0a121c94` и post-merge Python checks/CodeQL на `main` `e11b3a74` прошли; включали Python 3.11/3.12, Dashboard browser, Windows desktop build, runtime backup export/import-restore, PowerShell, Playerok SDK smoke и Dependency Review. Добавлены проверки успешного атомарного возврата, replay до ACK, возврата после попытки выдачи, ручной проверки, повреждённых единиц склада, статусного события и начальной синхронизации. Только синтетические IDs и временная SQLite; реальные API, bot, ASF, деньги и выдача не затрагивались.

## Сохранение снимков установленной Windows-панели — 2026-12-19

В установленной сборке после PR #916 визуально проверены главная и страница «Плагины ASF». Сохранены три снимка нативного окна 1648×907 в `artifacts/dashboard-preview/native-current-main-20261219/`: главная, свёрнутые карточки ASF и карточка FreePackages с раскрытыми подробностями. Хеши build/install равны (`6CC9A003B5A1FEC33A6993681600145A468667FC71ADEBA4EF87B748D81B6B78`), `--smoke-check` и `--shop-sandbox-check` прошли. Окно после проверки закрыто; бот и ASF не запускались. Native 1920×1080 и 2560×1440 не проверялись.

## Нативная установка ASF-справки после PR #916 — 2026-12-19

`scripts/build_windows_app.ps1` и `scripts/install_windows_app.ps1 -PreserveBackups` завершились успешно. Smoke-check сборки и установленной версии, а также `--shop-sandbox-check` прошли. Хеши совпали: `6CC9A003B5A1FEC33A6993681600145A468667FC71ADEBA4EF87B748D81B6B78`. Сборка и установленная версия — PR `#916`, коммит `72c6093d`; post-merge Python checks и CodeQL прошли. Страница «Плагины ASF» визуально проверена в нативном WebView, захват окна 1648×907. Процесс панели после проверки закрыт. Откатная копия: `var/desktop-app-backups/SteamCartManager.backup-20261219-044922-340844e5`. ASF, бот, реальные площадки и торговые операции не запускались.

## Компактные карточки кандидатов ASF — 2026-12-19

Целевой тест `test_asf_plugin_candidate_guide_is_static_and_separate_from_installed_plugins` — **1 passed**. Полный набор `tests/test_dashboard_browser.py` — **142 passed за 183,58 с**. Визуально проверены `asf-candidates-desktop.png`, `asf-cards-desktop.png` и `asf-cards-expanded.png` в `artifacts/dashboard-preview/asf-candidate-details-20261219/`. Проверка подтверждает короткие статусы, закрытые по умолчанию подробности и отсутствие установки/сетевых действий через карточки. Мобильный снимок не делался. ASF, аккаунты, бот и реальные операции не запускались. Для отката достаточно вернуть предыдущую разметку и тест.

## Предварительный ASFEnhance 3.0.0.7 в справке Dashboard — 2026-12-19

Тест `test_asf_plugin_candidate_guide_is_static_and_separate_from_installed_plugins` сначала упал на отсутствующем предупреждении; после изменения карточки и контракта ссылок прошёл: **1 passed**. Полный `tests/test_dashboard_browser.py` завершился результатом **142 passed за 187,62 с** под Python 3.15.1. Проверка подтверждает ссылку только на страницу предварительного выпуска, текст о неизвестной совместимости и отсутствии проверки/установки, отсутствие прямой загрузки, кнопок установки и запросов API списка ASF-плагинов. Локальный синтетический Chromium-снимок 1440×900: `artifacts/dashboard-preview/asfenhance-prerelease-20261219/asfenhance-prerelease-1440x900.png`. ASF, архивы, бот, Steam-сессии, площадки и торговые операции не запускались. `git diff --check` выполнен после обновления кода и тестов.

## Состояние очереди ручной проверки до загрузки — 2026-12-18

`py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_marketplace_review_queue_demo_is_read_only` — **1 passed**. Проверяются скрытая таблица до запроса, её появление после синтетических записей FunPay и Playerok, скрытие после выбора площадки и HTTP 503, подписи всех полей в мобильной раскладке при 390 px, отсутствие переполнения страницы и read-only GET-запросы. Скриншоты: `artifacts/dashboard-preview/system-review-20261218/queue-review-empty-state/`. Браузер подключался только к локальному демосерверу.

## Состояние истории склада до запроса — 2026-12-18

`py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_warehouse_tables_become_labeled_cards_on_mobile` — **1 passed**. Проверяется, что до запроса виден статус «История не загружена», таблица скрыта, после успешного ответа с синтетической записью таблица появляется и на мобильном экране превращается в подписанные карточки без горизонтального переполнения. Скриншоты: `artifacts/dashboard-preview/warehouse-history-empty-state-20261218/`. `py_compile`, `pyflakes` и `git diff --check` прошли. Сеть площадок, бот, ASF и торговые операции не запускались.

## Подсказка графика финансовой динамики — 2026-12-18

`tests/test_dashboard_browser.py::test_finance_sales_trend_uses_selected_period_and_clears_stale_data` — **1 passed**: после выбора «Всё время» и загрузки отчёта график по дням не создаётся, а подсказка описывает сводные итоги и варианты периода 7/30/90 дней. Скриншот 1920×1080 — `artifacts/dashboard-preview/finance-all-time-hint-20261218/`. Используется изолированный синтетический демосервер; финансовые записи не меняются. `py_compile`, `pyflakes` и `git diff --check` прошли.

Windows-сборка успешно создана и установлена. Сборочный и установленный EXE совпали по SHA-256 `B949B206B3E568DB70558CE72AF9AFF022C1166C2047DF1505E239D7290ED376`; `--smoke-check` и `--shop-sandbox-check` завершились кодом 0. Предыдущая версия сохранена в `var/desktop-app-backups/SteamCartManager.backup-20261218-213207-8886921a`. Нативный снимок финансовой страницы не получен: окно перекрывалось независимым окном FunPay Pulse, которое не изменялось. После установки Steam Cart Manager закрыт; ASF и бот не запускались.

## Состояния подготовки каталога поставщика — 2026-12-18

`tests/test_dashboard_browser.py::test_demo_supplier_page_shows_synthetic_comparison_without_writes` проверяет видимое стартовое объяснение и отсутствие формы до загрузки настроек. `test_supplier_staging_demo_workflow` проходит состояния настроек и каталога, подтверждает появление формы только после непустого каталога и ограничение ширины формы до 920 px при 1920×1080 и 2560×1440. `test_supplier_batch_staging_demo_workflow` проверяет сохранение пакетной подготовки. Полный `tests/test_dashboard_browser.py` — **138 passed**. Скриншоты: `artifacts/dashboard-preview/supplier-preparation-state-20261218/`. Используется только синтетический demo server; внешние поставщики и закупки не вызываются.

## Локальная рекомендация Steam-профиля — 2026-12-18

- `tests/test_steam_route_advisory.py`, `tests/test_steam_asf_inventory_adapter.py`, `tests/test_steam_route_advisory_integration.py`, `tests/test_dashboard_local.py` и `tests/test_web_dashboard_status.py`: свежий ASF snapshot, owner-binding, legacy holds/tombstones, exact `available` core units, fail-closed при несовпадении личности, отсутствие записей и allowlist ответа.
- `tests/test_dashboard_browser.py::test_local_steam_route_controls_are_read_only_and_request_only_on_click` проверяет desktop/mobile layout, отсутствие запросов при открытии и явный запуск; `test_demo_steam_route_preview_runs_only_on_request` подтверждает неизменность отдельного синтетического демомаршрута.
- Последний связанный запуск файлов API/ASF/read-model/Dashboard — **178 passed**; браузерные проверки local/demo — **2 passed**; `py_compile`, `pyflakes` и `git diff --check` прошли.
- Тесты используют только временные JSON, синтетические ASF pages, локальную SQLite и подменённый IPC; реальный ASF/Steam, `C:\CardBot`, бот и торговые операции не запускаются.

## Синтетический inbox Playerok в деморежиме — 2026-12-18

`tests/test_dashboard_demo.py::test_demo_playerok_inbox_returns_only_synthetic_chat_and_messages` проверяет авторизацию demo API и точные синтетические записи чата/сообщений. `tests/test_dashboard_browser.py::test_buyer_message_page_refreshes_synthetic_playerok_inbox_and_keeps_faq_local` проверяет кнопку обновления, выбор чата клавиатурой, показ сообщений и отсутствие запросов на отправку. Оба теста используют изолированный demo-сервер и завершились: **2 passed**; `git diff --check` прошёл. Вручную ранее открытая вкладка оказалась устаревшей: demo-сервер уже был остановлен, поэтому она не подтверждала состояние текущего запуска. Playerok, рабочие сообщения и внешние операции не затрагивались.

Текущая визуальная проверка: целевой браузерный сценарий — **1 passed**; Chromium-скриншоты при 1920×1080, 2560×1440 и 390×844 сохранены в `artifacts/dashboard-preview/buyer-message-current-review-20261218/`. При широких разрешениях и на телефоне нет горизонтального переполнения. При загрузке синтетического диалога зафиксированы только GET к `playerok/inbox/chats` и `playerok/inbox/messages`; вызовов отправки нет. Это проверка браузерной версии, не нативного Windows WebView.

## Справка по кандидату ASFEnhance — 2026-12-18

`py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_asf_plugin_candidate_guide_is_static_and_separate_from_installed_plugins` проверяет показ ASFEnhance 3.0.0.6 и ограничений из изолированного smoke, ссылки на официальный источник, полноширинный вид карточки, отсутствие кнопок установки и сетевых запросов ASF. `test_dashboard_page_is_russian_and_loads_only_local_script` разбирает HTML и запрещает внешние загружаемые ресурсы, сохраняя разрешённые пользовательские ссылки на первоисточники. Проверки синтетические: они не запускают ASF и не проверяют работу плагина или аккаунтов. После изменения запускаются оба теста, `py_compile`, `pyflakes` и `git diff --check`.

## 2026-12-18 — повтор ASF под .NET 11 с пустыми профилями

Команда: `py -3.12 -m pytest -q tests/test_asf_lifecycle_integration.py` с `STEAM_CART_ASF_SMOKE_EXE` на ASF `7.0.1.0` (`ASF-win-x64 (3)`, закреплённый SHA-256). Результат: **1 failed in 30.61s** — тест дождался тайм-аута, поскольку пустой ASF-профиль не дошёл до `RegisterBots()`. В журнале подтверждены `InitCore()` и `.NET 11.0.0`, далее только `Инициализация GlobalDatabase...`; ошибок `ERROR`/`FATAL` не было. Процесс принадлежал этому тесту и был остановлен его очисткой. Использовались два пустых временных профиля без учётных записей, плагинов и IPC. Проверенная временная папка pytest остаётся в `%LOCALAPPDATA%\Temp`: автоматическая проверка команды отклонила её удаление. Реальные ASF-профили и торговые операции не использовались. Это не доказывает отказ запуска настроенной ASF. Полное описание: `docs/EVIDENCE/2026-12-17-asf-standalone-isolated-smoke.md`.

## 2026-12-18 — безопасная сводка отдельного журнала ASF

Панель читает `asf.log` BotForge и `log.txt` обнаруженных установок только по явной кнопке, выбирает самый свежий допустимый журнал и отдаёт лишь поля allowlist. Добавлены проверки `log.txt`, запрета произвольного имени, выбора актуального файла между двумя установками, сокрытия путей/строк и фильтрации секретов из окружения PowerShell-помощника. `tests/test_asf_log_diagnostics.py`, `tests/test_asf_installations.py`, тест локального endpoint, браузерный тест и изоляция demo: **36 passed**. Ранее закрытые (до реализации) новые тесты дали ожидаемый red. После изменений `py_compile`, `pyflakes` по изменённым файлам и `git diff --check` прошли; полная CI-проверка выполняется в PR.

## 2026-12-18 — установленное демо и native-предпросмотр Steam-маршрута

- PR CI для #874: Python 3.11/3.12, Dashboard browser, Windows build, PowerShell, Playerok SDK smoke, Windows backup export/import-restore, CodeQL и Dependency Review — успешно.
- Post-merge для `657e9a2c`: Python checks и CodeQL — успешно.
- `scripts/build_windows_app.ps1` и `scripts/install_windows_app.ps1 -PreserveBackups` — код 0; встроенные `--smoke-check` и `--shop-sandbox-check` — успешно.
- SHA-256 собранного и установленного EXE совпал: `0E4B8FB982A1B885DEB043A9535445453CAC38FB1E073AEBE4965FB0244E8B99`.
- Вручную проверен установленный WebView в деморежиме: раздел «Инвентарь Steam», запуск синтетического предпросмотра; результат — профиль №2, 5/5, резерв не создан, внешних запросов нет. Окно закрыто после проверки.
- Снимок браузерного сценария: `artifacts/dashboard-preview/steam-route-preview-20261218/steam-route-preview.png`. Предыдущая установка для ручного отката: `var/desktop-app-backups/SteamCartManager.backup-20261218-063440-14963cb2`.
- Бот-процессы и процесс панели после проверки отсутствуют; ASF не запускалась. Реальные сделки, Steam Trade Offers, выдача и запись в рабочие данные не выполнялись.

## 2026-12-18 — установленная native-демоверсия после закрепления бренда

`scripts/build_windows_app.ps1` завершился с кодом 0: прошли `--smoke-check`, `--shop-sandbox-check` и `--plugin-wasm-check`. `scripts/install_windows_app.ps1 -PreserveBackups` завершился с кодом 0; установочные `--smoke-check` и `--shop-sandbox-check` прошли. SHA-256 сборки и установленного EXE — `57F5FF0600A3AF862635CA293AE99FD9465D6220662250ABEF2D9CD624B9E252`. В изолированном демо-профиле нативно проверено состояние меню после прокрутки; бренд остаётся сверху. Окно закрыто. Экранный видеорежим 3840×2160 при DPI 216 (225%) соответствует рабочей области 1707×960 логических пикселей; native 1920×1080/2560×1440 не подтверждены. Бот, ASF, `C:\CardBot` и торговые операции не запускались.

## 2026-12-18 — восстановление всей синтетической копии магазина

`py -3.12 -m pytest -q tests/test_listing_backup.py tests/test_runtime_backup.py` — **126 passed**. Сквозной сценарий `test_combined_store_backup_restores_full_runtime_and_project_state` — **1 passed** отдельно. Он создаёт архив только в `tmp_path`, проверяет ciphertext без синтетических voucher/deal/plugin-маркеров, восстанавливает его в новый временный каталог и сверяет ledger обеих площадок, идемпотентность FunPay, точную SQLite-резервацию, целостность core DB, пакет runtime plugin manager и проектные состояния. `py -3.12 -m pyflakes tests/test_listing_backup.py` и `git diff --check` прошли. Ни `C:\CardBot`, ни реальные площадки или операции не использовались.

## Steam Trade Offer default-off gate — 2026-12-17

`bot.py::send_trade_offer()` по умолчанию отказывает до проверки получателя и чтения сессии. `tests/test_funpay_orders.py` проверяет этот production gate отдельно. `SteamTradeTransport` и `SteamProfileTradeTransport` также отказывают до HTTP без локального `allow_live_offers=True`; адаптеры сохраняют явный запрет. Успешные тестовые POST-пути используют fake HTTP и синтетические cookies/SteamID. Шесть связанных файлов `test_steam_trade_transport.py`, `test_steam_trade_adapter.py`, `test_funpay_orders.py`, `test_steam_profile_trade_transport.py`, `test_steam_recipient_evidence.py`, `test_local_shop.py` — **456 passed**. Pyflakes целевых transport/adapter-модулей и выделенных тестов, compileall для bot/transport, `git diff --check` прошли. Более широкий pyflakes-вызов показывает уже существующие предупреждения о неиспользуемых именах в `bot.py` и `tests/test_funpay_orders.py`. Рабочий бот, ASF, реальные сессии и торговые операции не запускались.

## Все страницы меню Dashboard на широких экранах

`tests/test_dashboard_browser.py::test_demo_navigation_pages_render_without_overflow_on_wide_viewports` проходит по всем 25 пунктам меню в изолированной демо-панели при 1920×1080 и 2560×1440. Тест проверяет видимость целевой страницы, положение прокрутки, отсутствие горизонтального переполнения и ошибок JavaScript; все сетевые запросы остаются GET на loopback. Запуск: `py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_demo_navigation_pages_render_without_overflow_on_wide_viewports`. Результат: **1 passed**. 50 полноразмерных скриншотов создаются в `artifacts/dashboard-preview/wide-layout-20261217/all-sections-visual/`; для переноса снимков в другую папку укажите `DASHBOARD_SCREENSHOT_DIR`.

## Запрет архивов внутри проекта — 2026-12-17

Синтетическая регрессия для `create`, `create-store` и `create-sqlite` проверяет отказ при пути архива внутри checkout и отсутствие созданного файла. `py -3.12 -m pytest -q tests/test_runtime_backup.py tests/test_listing_backup.py` — **126 passed**. `compileall`, pyflakes `runtime_backup.py` и `tests/test_runtime_backup.py`, `git diff --check` прошли. Проверялись временные runtime-папки и синтетическая SQLite; рабочие данные и внешние сервисы не использовались.

## 2026-12-16 — переносимый ключ проверяется отдельным процессом

`tests/test_runtime_backup.py::test_portable_key_cli_verifies_archive_in_isolated_process_without_credentials` создаёт синтетический архив и `.scbkey`, передаёт фразу через stdin дочернему Python-процессу и запускает `verify-key --backup`. Проверено, что архив подтверждается без Credential Manager, а фразы не попадают в stdout/stderr. На Python 3.12 локально прошёл целевой тест (**1 passed**) и весь модуль резервного копирования (**103 passed**). Post-merge Python checks для commit `3d3fa427` прошли на Python 3.11/3.12; Windows build подтвердил целевой subprocess-сценарий и disposable WinVault round-trip. [Python checks](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/49712406594), [CodeQL](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/49712406478). Попытка локального Python 3.11 завершилась сообщением launcher, что такой runtime не установлен. Тест не моделирует отдельный Windows-профиль.

## Фоновые подписки расширений

`python -m pytest -q tests/test_plugin_subscriptions.py` проверяет явный запуск, конкурентные запросы, остановку во время обработки, закрытие сервера, ошибки и авторизацию. Браузерный сценарий `test_staged_plugin_toggle_requires_explicit_confirmation` проверяет управление подпиской в панели. Используются синтетические данные.

## Обработка истории расширениями

`python -m pytest -q tests/test_plugin_event_replay.py` проверяет ограничение пакета, повтор после перезапуска, права, отсутствие исходных идентификаторов, остановку при ошибке и явный пропуск. Браузерный сценарий `test_staged_plugin_toggle_requires_explicit_confirmation` проверяет подтверждение обработки и пропуска. Используются синтетические данные.

Связанный набор предпросмотра, обработки истории, хранилища, браузера и обновления дал **43 passed**. Снимок карточки сохранён в `artifacts/dashboard-preview/plugin-events-20261215/plugin-events.png`.

## Изолированный предпросмотр расширений

`python -m pytest -q tests/test_plugin_wasm_preview.py tests/test_plugin_staging.py tests/test_panel_status_commands.py` проверяет синтетические модули, подпись, целостность, ограничения и права администратора. Браузерный сценарий `test_staged_plugin_toggle_requires_explicit_confirmation` проверяет явный запуск предпросмотра в панели. Windows-сборка запускает `--plugin-wasm-check` для проверки упакованного Wasmtime.

## Правила подготовки лотов

`python -m pytest -q tests/test_listing_rules.py` проверяет сопоставления, оба языка, безопасные шаблоны, конфликт версий, удаление и авторизацию API. Браузерный сценарий `test_listing_category_rules_prepare_and_save` проверяет создание правила и сохранение подготовленного пакета. Сценарий журнала также проверяет отбрасывание устаревшего ответа предпросмотра.

## Журнал подготовки лотов

`python -m pytest -q tests/test_listing_draft_journal.py` проверяет версии, повторное сохранение, возврат к прежней версии, повреждённую базу, авторизацию и отказ при устаревшем предпросмотре. Браузерный сценарий `test_listing_draft_journal_in_dashboard` проверяет просмотр истории, сохранение и сброс выбора при редактировании формы.

## Сохранение наблюдений лотов

`python -m pytest -q tests/test_listing_observations.py tests/test_listing_dashboard.py tests/test_listing_snapshots.py` проверяет явное сохранение, точные ID, выбор свежего снимка, транзакции, параллельную запись и отказ при повреждённой базе. Браузерный сценарий `test_listing_observation_save_requires_explicit_selection` проверяет одноразовый выбор сохранения. Используются временные каталоги и синтетические данные.

Тест `test_missing_playerok_result_invalidates_only_requested_bindings` проверяет снятие прежнего подтверждения для отсутствующего в ответе ID и восстановление после нового чтения.

## Каталог товаров Dashboard

Проверка подменяет только `GET /api/catalog` синтетическими карточками, поэтому реальные данные каталога и внешние площадки не затрагиваются. Скриншоты сохраняются в `artifacts/dashboard-preview/product-catalog-review-20261215/`.

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/product-catalog-review-20261215'
py -3.12 -m pytest tests/test_dashboard_browser.py::test_synthetic_product_catalog_is_readable_on_mobile_and_desktop -q
Remove-Item Env:\DASHBOARD_SCREENSHOT_DIR
```

Тест проверяет данные каталога, способ выдачи, нулевой остаток, русское отображение цены (`149,00 ₽` и `1 599,00 ₽` вместо значений с десятичной точкой и кодом валюты), read-only HTTP, мобильную подсказку прокрутки и отсутствие горизонтального переполнения страницы на 390×844, 1920×1080 и 2560×1440 CSS px.

## Страница настроек деморежима Dashboard

Проверка использует изолированный демонстрационный сервер. Она подтверждает только безопасный read-only режим с синтетическими настройками; запросов записи, внешних подключений и изменения конфигурации нет. Снимки сохраняются в `artifacts/dashboard-preview/settings-review-20261215/`.

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/settings-review-20261215'
py -3.12 -m pytest tests/test_dashboard_browser.py::test_demo_settings_page_confirms_read_only_mode_across_viewports -q
Remove-Item Env:\DASHBOARD_SCREENSHOT_DIR
```

Тест проверяет значения безопасного режима, отсутствие элементов изменения настроек и не-GET запросов, отсутствие горизонтального переполнения на 390×844, 1920×1080 и 2560×1440 CSS px.

## Страница системных журналов Dashboard

Проверка использует изолированный демосервер и синтетическую длинную запись; реальные журналы, торговые сервисы и локальные секреты не читаются. Три снимка страницы сохраняются рядом в `artifacts/dashboard-preview/logs-review-20261215/`.

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/logs-review-20261215'
py -3.12 -m pytest tests/test_dashboard_browser.py::test_demo_log_page_stays_readable_with_long_synthetic_entries -q
Remove-Item Env:\DASHBOARD_SCREENSHOT_DIR
```

Тест проверяет состояние read-only, синтетическую маркировку, длинную строку, отсутствие горизонтального переполнения и отображение на 390×844, 1920×1080 и 2560×1440 CSS px.

## Очередь Playerok на мобильной ширине — 2026-12-15

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/playerok-queue-latest'
py -3.12 -m pytest tests/test_dashboard_browser.py::test_playerok_queue_metrics_are_readable_without_live_polling -q
```

Результат: **1 passed**. Сценарий использует только синтетический demo, проверяет страницу Playerok, счётчики очереди уведомлений `2/0/1`, отсутствие дополнительных API-запросов при переходе и адаптивную сетку на desktop/390/350 px. Снимок полной страницы сохранён в `artifacts/dashboard-preview/playerok-queue-latest/dashboard-playerok-queue-mobile.png` (350×844 CSS px). Live API и торговые действия не запускались.

## Обновление установленной Windows-панели — 2026-12-15

Команды сборки и установленной проверки:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_windows_app.ps1
$exe = Join-Path $env:LOCALAPPDATA 'Programs\SteamCartManager\SteamCartManager.exe'
$run = Start-Process -FilePath $exe -ArgumentList '--smoke-check' -Wait -PassThru -WindowStyle Hidden
$run.ExitCode
```

Сборка прошла встроенный smoke-check; установленный EXE вернул **0**. SHA-256 установленного файла: `79606201915E848D614E86CA1F96161B59EAD81FA27588DC8D63506A268C22E7`. В demo-режиме визуально проверена загрузка русской главной панели; отдельное автоматическое браузерное тестирование в рамках обновления не запускалось. Проверка не подключалась к рабочим данным, внешним площадкам или Steam и не запускала бота/ASF. Предыдущий EXE сохранён в `var/desktop-app-backups/SteamCartManager.backup-20261215-044330-5448aab8`.

## 2026-12-15 — агрегаты outbox Playerok в Dashboard

```powershell
py -3.12 -m pytest tests/test_web_dashboard_status.py -k "allowlisted_playerok_notification_counts or invalid_playerok_notification_counts" -q
py -3.12 -m pytest tests/test_dashboard_local.py -k "playerok_notification_counts" -q
py -3.12 -m pytest tests/test_dashboard_browser.py -k "playerok_queue_metrics_are_readable_without_live_polling" -q
```

Результат: **4 passed**, **1 passed**, **1 passed**. API-проверки подтверждают allowlist, отказ от bool/отрицательных/слишком больших чисел и отсутствие содержимого уведомлений; local read-only сценарий сравнивает байты ledger до и после чтения; browser acceptance проверяет синтетические счётчики, отсутствие запроса при навигации и сетку на desktop/mobile.

Полный связанный запуск трёх файлов дал **244 passed, 1 failed**: ASF-control тест завершился `ConnectionAbortedError` на Windows во время долгого параллельного запуска. Изолированный повтор того же теста прошёл (**1 passed**). `py_compile` и `git diff --check` прошли. Тесты не подключались к внешнему Playerok, Telegram, ASF или рабочим файлам.

Обязательные GitHub Actions для PR #690 завершились успешно: Python checks 3.11/3.12, Dashboard browser, Windows desktop build, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review.

## Нативное окно Dashboard — 2026-12-15

Установленный `SteamCartManager.exe` открыт без аргументов в изолированном деморежиме; `LOCALAPPDATA` направлен в `var/installed-ui-check-20261215/`. Фактически показанное окно — **1429×895**. Главная загрузилась, показывает синтетические данные и предупреждение «только для просмотра»; устаревшие подписи «Заказы ядра» и «SQLite-ядро» отсутствуют. Локальный снимок: `artifacts/dashboard-preview/native-dashboard-home-1429x895-20261215.png` (CI-сканер секретов отклоняет бинарный PNG, поэтому файл не включён в Git). Окно закрыто, процесс завершён. Бот, ASF, `C:\CardBot` и торговые операции не запускались. Нативные 1920×1080 и 2560×1440 не проверены из-за физического размера экрана; для браузерных снимков этих размеров см. проверку PR #677 ниже.

## Переносимый ключ runtime backup — 2026-12-15

```powershell
py -3.12 -m pytest -q tests/test_runtime_backup.py
py -3.12 -m py_compile runtime_backup.py
```

Результат: **93 passed**. Проверены AEAD round-trip с отдельной recovery-фразой, отсутствие обеих фраз в ciphertext и выводе CLI, неверная фраза до обращения к credential backend, повреждённый bundle, запрет перезаписи файла, запрет экспорта в каталог проекта, импорт в пустой fake Credential Manager, повторный импорт, отказ при конфликтующем ключе и сериализация параллельных импортов между отдельными процессами. `py_compile`, `pyflakes`, secret/runtime scans и `git diff --check` прошли. Конфигурация Windows credentials не менялась, `C:\CardBot`, бот, ASF и внешний профиль не использовались.

## Установленное Windows-приложение после PR #680 — 2026-12-14

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_windows_app.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install_windows_app.ps1
$exe = Join-Path $env:LOCALAPPDATA 'Programs\SteamCartManager\SteamCartManager.exe'
$run = Start-Process -FilePath $exe -ArgumentList @('--smoke-check') -Wait -PassThru -WindowStyle Hidden
$run.ExitCode
```

Сборка прошла встроенный smoke-check. Установленный EXE вернул **0**, SHA-256 совпадает: `50CA57EC5113DC950B916F735FDD99BA4465D0DB73022371104DBDCF182C6C1E`. После этого нативное демо-окно визуально проверено и закрыто; использован изолированный профиль `var/installed-ui-check-20261214/`. Резервная предыдущая сборка: `var/desktop-app-backups/SteamCartManager.backup-20261214-231628-d6f2b090`. `C:\CardBot`, бот, ASF и торговые операции не запускались.

## Карточки главного экрана на мобильной ширине — 2026-12-14

`test_dashboard_home_priority_layout_is_compact_desktop_and_stacks_on_mobile` проверяет, что при ширинах 320, 360, 390 и 430 px последняя одиночная карточка метрик заполняет всю сетку по ширине, остаётся по центру и не вызывает горизонтального переполнения. Команда: `py -3.12 -m pytest tests/test_dashboard_browser.py::test_dashboard_home_priority_layout_is_compact_desktop_and_stacks_on_mobile -q`. Результат: **1 passed**. Снимок: `artifacts/dashboard-preview/dashboard-mobile-kpi-fix/dashboard-home-kpi-mobile.png`.

## Установленное Windows-приложение после PR #677 — 2026-12-14

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_windows_app.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install_windows_app.ps1
$exe = Join-Path $env:LOCALAPPDATA 'Programs\SteamCartManager\SteamCartManager.exe'
$run = Start-Process -FilePath $exe -ArgumentList @('--smoke-check') -Wait -PassThru -WindowStyle Hidden
$run.ExitCode
```

Сборка прошла smoke-check; установленный EXE вернул **0**, SHA-256 совпал с исходной сборкой. В установленном окне demo WebView вручную просмотрена страница заказов; окно закрыто, процесс завершён. Post-merge CI PR #677 прошёл. Изолированный профиль находится в `var/installed-ui-check-20261214/`; удаление каталога командная защита отклонила. Содержимое — синтетическая demo-база, журналы и кэш WebView.

## Русские подписи источников заказов — 2026-12-14

Проверка добавлена в `test_demo_dashboard_renders_and_adapts_to_mobile`: видимая подпись страницы не раскрывает техническую схему хранения; источник и ограничения списка доступны в свёрнутой справке; строка заказа показывает «Локальный реестр»; страница без горизонтального переполнения при 1920, 2560 и 390 px.

После последней правки: целевой тест — **1 passed**, полный `tests/test_dashboard_browser.py` — **100 passed**; `py_compile` и `git diff --check` прошли. Снимки 1920×1080, 2560×1440 и 390×844 просмотрены визуально и сохранены в `artifacts/dashboard-preview/orders-copy-simplification/`. Использован локальный Chromium и синтетический demo-сервер.

## Пересборка и визуальная проверка native WebView — 2026-12-14

`scripts/build_windows_app.ps1` пересобрал `dist/windows/SteamCartManager/SteamCartManager.exe` и выполнил встроенный `--smoke-check` с кодом **0**. Собранный EXE был открыт в демо-режиме с одноразовым `LOCALAPPDATA` внутри `var/`; нативное окно WebView показало русские подписи, демонстрационные показатели и предупреждение о режиме только для чтения. Окно закрылось, процесс завершился. Профиль приложения с демонстрационной SQLite-базой, логами и WebView-кэшем удалён после проверки.

Фактическое окно — **1429×895** при экране **1440×900**. Это не доказывает нативное масштабирование на 1920×1080/2560×1440. Для них отдельно проверены браузерные области просмотра без горизонтального переполнения и сохранены скриншоты изолированного демо.

## Понятные подписи обзора магазина — 2026-12-14

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_demo_home_overview_uses_confirmed_data_and_shows_weekly_trend tests/test_dashboard_browser.py::test_overview_explains_snapshot_scope_on_demand tests/test_dashboard_browser.py::test_dashboard_home_priority_layout_is_compact_desktop_and_stacks_on_mobile
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q tests/test_dashboard_demo.py
py -3.12 -m py_compile web_dashboard.py tests/test_dashboard_browser.py
py -3.12 -m pyflakes web_dashboard.py
git diff --check
```

Результаты: **3 passed**, **100 passed**, **7 passed** соответственно. Снимки созданы на ширинах 1920, 2560 и 390 px и просмотрены визуально. Проверены понятные подписи, скрытие технического источника в основном обзоре, точное объяснение в раскрываемой справке, корректный неизвестный статус при недоступности агрегата и отсутствие горизонтального переполнения. `pyflakes web_dashboard.py` завершился без замечаний; полный `pyflakes tests/test_dashboard_browser.py` сообщает о старом неиспользуемом `profit_cell` (git blame — 07.12.2026, вне diff). Только локальные synthetic-данные; сетевые интеграции и операции магазина не использовались.

## Долговечные уведомления Playerok — 2026-12-15

- Команда: `py -3.12 -m pytest tests/test_playerok_chat_reader.py tests/test_playerok_event_adapter.py tests/test_playerok_event_spool.py tests/test_playerok_inbox_consumer.py tests/test_playerok_inbox_worker.py tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_sdk_chat_contract.py tests/test_web_dashboard_playerok_inbox.py tests/test_playerok_notifications.py -q`.
- Результат после обновления AST-тестов: **211 passed, 1 skipped**. Новый интеграционный тест воспроизводит отказ Telegram, проверяет сохранённый статус ручной проверки и отсутствие повторной отправки при replay.
- Дополнительные тесты проверяют redaction URL/секретоподобного текста, стабильную очередь, сверку текущего admin ID, сохранение `sending` до внешнего вызова, безопасную реакцию на timeout, сбой записи перед отправкой и сбой подтверждения после отправки.
- Все операции используют временные файлы и fake sender. Реальные Telegram/Playerok API, торговые события, выдача и production-данные не затрагиваются.
- Полный проектный `py -3.12 -m pytest -q`: **3327 passed, 13 skipped, 1 failed**. Единственный сбой потребовал добавить новый локальный модуль в манифест updater. После исправления и финального изменения обработки worker команда `py -3.12 -m pytest tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_updater_deployment_manifest.py -q` завершилась с **168 passed**. Полный suite после этих правок не повторялся.
- `py_compile` прошёл. Pyflakes новых модулей и тестов завершился без замечаний; у `bot.py` остались те же **2 предупреждения**, что и на `origin/main` (`heartbeat._heartbeat` и существующий `expected_assets`). `git diff --check` проверяется после последней правки.
- Оставшийся риск: Telegram не предоставляет транзакцию с локальной записью. Если результат запроса или локальный ACK неопределён, запись остаётся `sending`/`manual_review` и требует ручной сверки. Старый код может потерять новое поле при записи журнала; откат возможен только после проверки/обработки очереди.

## Проверка установленного окна Dashboard — 2026-12-14

- Установленный `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe --smoke-check`: код 0.
- EXE без аргументов открыт в изолированном demo-режиме; визуально подтверждены русскоязычный обзор, синтетические данные и read-only предупреждение.
- После проверки окно закрыто; отдельная проверка процесса подтвердила, что `SteamCartManager` больше не работает.
- Этот ручной просмотр не запускал бот, ASF, реальные интеграции или операции магазина. Он подтверждает открытие UI на текущем ПК, но не заменяет браузерные регрессии и CI.

## Сводка снимка Steam в таблице профилей — 2026-12-14

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/steam-profile-inventory-summary'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_demo_steam_inventory_is_synthetic_and_requested_only_on_click
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m py_compile web_dashboard.py
git diff --check
```

Целевой Chromium-сценарий — **1 passed**, полный браузерный набор — **100 passed за 116,59 с**. В изолированном demo проверено, что число карточек появляется в строке выбранного профиля только после явного запроса; подробный снимок очищается при выборе другого профиля, а уже полученная сводка остаётся привязана к прежней строке. Проверены ограничения на формат количества, пометка о неподтверждённой связи SteamID64, отсутствие расчёта наборов/резервов и обновление состояния снимка в колонке синхронизации без ложной ошибки «Нет снимка». Снимок [1920×1080](../artifacts/dashboard-preview/steam-profile-inventory-summary/steam-inventory-profile-summary.png) просмотрен визуально. ASF, реальные аккаунты, Steam API и торговые операции не запускались. Время в строке — локальное время запроса на ПК, не timestamp ASF.

Проверки PR #671 и PR #673 после слияния в `main`: обязательные Python 3.11/3.12, Dashboard browser, Windows build, PowerShell, Playerok SDK, CodeQL и Dependency Review прошли; post-merge Python checks и CodeQL также завершились успешно для обоих merge-коммитов.

## Локальная сборка и установка Windows Dashboard — 2026-12-13

```powershell
.\scripts\build_windows_app.ps1
.\scripts\install_windows_app.ps1
```

Обе команды завершились успешно. Сборка проверила EXE параметром `--smoke-check`; SHA-256 собранного и установленного файла совпал (`130F49F349A441E0DDA12A81219427792DA39297FDA0E8FF75F8199F028EE109`). Предыдущая версия перемещена в `var/desktop-app-backups/SteamCartManager.backup-20261213-023206-13e65da4` канонического проекта; его ярлыки остались в `var/desktop-shortcuts`. Новых файлов на Рабочем столе нет. Установленный EXE затем запущен без аргументов в demo-режиме, но пользователь прервал Computer Use нажатием Escape, поэтому окно не было визуально подтверждено; дальнейшее управление UI остановлено. Реальные API, бот, ASF, Steam-сессии, локальная база магазина и торговые операции не запускались. Визуальные проверки браузера прошли ранее на изолированном demo-сервере.

## Пустое состояние экрана модулей Dashboard — 2026-12-13

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/dashboard-modules-empty-state'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_local_dashboard_displays_manifest_from_explicit_data_directory tests/test_dashboard_browser.py::test_demo_automation_dashboard_reports_only_confirmed_read_only_states tests/test_dashboard_browser.py::test_demo_module_catalog_uses_readable_cards_on_desktop_and_mobile
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m py_compile web_dashboard.py
py -3.12 -m pyflakes web_dashboard.py
git diff --check
```

Целевые Chromium-тесты — **3 passed**, полный browser-профиль — **99 passed**. Проверены пустой/неинициализированный список модулей, доступный только для чтения каталог, две колонки на 1920 px, одна колонка на 390 px и отсутствие горизонтальной прокрутки. Скриншоты `dashboard-modules-empty-desktop.png` и `dashboard-modules-empty-mobile.png` просмотрены визуально. Использован только локальный demo-сервер и синтетические данные; реальные плагины, бот, ASF, API и торговые действия не запускались.

## Визуальная иерархия статусов Dashboard — 2026-12-13

`py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_demo_asf_command_center_preview_execute_and_history tests/test_dashboard_browser.py::test_table_hint_hides_when_status_refresh_fails` — целевой профиль **3 passed**; полный `py -3.12 -m pytest -q tests/test_dashboard_browser.py` — **99 passed за 114,80 с**. Chromium проверил спокойный стиль успешного обновления, отдельный стиль предупреждения при пустом токене, сохранение статуса ошибки при HTTP 503 и потере соединения. Снимок `artifacts/dashboard-preview/dashboard-status-message/home-1920x1080.png` сделан на синтетических демо-данных и просмотрен визуально. Реальные API, бот, ASF, рабочая база и торговые операции не запускались.

## Атрибуция Steam-ссылки в событиях Playerok — 2026-12-13

`py -3.12 -m pytest -q tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_sdk_chat_contract.py tests/test_playerok_inbox_worker.py tests/test_playerok_inbox_consumer.py tests/test_playerok_event_spool.py tests/test_playerok_event_adapter.py tests/test_playerok_chat_reader.py tests/test_web_dashboard_playerok_inbox.py` — **206 passed, 1 skipped** на исходном PR-коммите и **208 passed, 2 skipped** после синхронизации с актуальным `main`. Регрессия проверяет неизвестный ID автора, отсутствующий ID профиля, сообщение продавца и URL в событии оплаты. Только fake SDK и временный ledger; реальный Playerok API, бот, Steam и выдача не запускались.

## Runtime backup без созданной базы модулей — 2026-12-13

`py -3.12 -m pytest -q tests/test_runtime_backup.py` — **87 passed**. Координированная синтетическая копия четырёх обязательных store-файлов успешно восстанавливается без `plugin_manager.sqlite3`; существующая база по-прежнему покрыта round-trip тестами. Три случая осиротевших `-wal`, `-shm`, `-journal` завершаются fail-closed без публикации архива. `py_compile` и `git diff --check` выполнены после изменения. Использовались только временные тестовые каталоги; рабочие данные, бот, ASF и внешние сервисы не запускались.

## Runtime backup: архивы прежнего журнала FunPay — 2026-12-13

`py -3.12 -m pytest -q tests/test_runtime_backup.py` — **83 passed**. Проверены включение синтетического `funpay_orders.json.backup_20261212_151200_123456.json` в зашифрованный согласованный архив, восстановление с тем же именем, отсутствие содержимого и имени в ciphertext, отказ для неизвестного/некорректного имени (включая недействительную дату) и отказ для неверного типа или повторяющихся ключей JSON. Реальные файлы, FunPay, бот, ASF и торговые операции не использовались.

## Некорректный cursor Playerok — 2026-12-12

`py -3.12 -m pytest -q tests/test_playerok_monitor.py::test_sync_rejects_malformed_or_oversized_page_cursor` — **5 passed**; `py -3.12 -m pytest -q tests/test_playerok_monitor.py` — **96 passed**. Проверены числовой курсор, список, объект, пустое значение и строка длиной 4097 символов; каждый случай отклоняется до второго обращения к фальшивому SDK. Сеть и аккаунт Playerok не использовались.

## Snapshot-lock для истории watchdog — 2026-12-12

`py -3.12 -m pytest -q tests/test_watchdog_history.py tests/test_watchdog_runner.py tests/test_process_guards.py` — **44 passed, 2 skipped за 0,65 с**. Отдельно проверены отказ записи при занятой блокировке, неизменность старой истории и отсутствие запуска watchdog-процесса при отказе записи. `py -3.12 -m py_compile watchdog_model.py watchdog_runner.py` и `git diff --check` прошли. Только синтетические временные файлы и поддельный launcher; установленный watchdog и бот не запускались.

## Пауза общих JSON-записей — 2026-12-12

`py -3.12 -m pytest -q tests/test_store_gate_metadata_writers.py tests/test_json_state_saving.py` — **12 passed за 1,60 с**. Регрессия подтверждает, что обычный вызов `save_json()` ждёт снятия `StoreOperationGate`; существующие тесты атомарного сохранения JSON также прошли. `py -3.12 -m py_compile bot.py` и `git diff --check` прошли. Проверялись только синтетические временные файлы; архив, рабочие данные, бот, ASF и внешние сервисы не запускались. Это не является полным тестом согласованного снимка всех runtime-файлов.

## Отказ обычного архива при активном SQLite WAL — 2026-12-10

Тест с открытой WAL-транзакцией сначала показал, что `create_backup()` создаёт обычный архив, затем подтвердил `RuntimeBackupError` до записи выходного файла. Связанные три теста — **3 passed**; весь `py -3.12 -m pytest -q tests/test_runtime_backup.py` — **25 passed за 3,26 с**. `py_compile` и `git diff --check` прошли. Проверка использует только синтетическую базу и не удостоверяет согласованность горячего снимка всей папки.

## Совместное offline-восстановление — 2026-12-10

`py -3.12 -m pytest -q tests/test_runtime_backup.py::test_offline_archive_restores_playerok_vouchers_core_and_plugin_database` — **1 passed за 0,79 с**. Весь `py -3.12 -m pytest -q tests/test_runtime_backup.py` — **24 passed за 3,03 с**; `py_compile` и `git diff --check` прошли. Проверены только синтетические остановленные файлы: Playerok ledger, voucher и две SQLite базы. Содержимое шифруется; независимый ключ, горячий снимок и production cutover не проверялись.

## Стартовая сверка Playerok — 2026-12-10

`py -3.12 -m pytest -q tests/test_playerok_monitor.py::test_initial_sync_error_does_not_construct_or_start_listener tests/test_playerok_monitor.py` — **89 passed за 1,15 с**. Тест использует fake SDK и не запускает websocket listener при `IncompleteDealPage`; production код не менялся. `git diff --check` прошёл.

## Остановка Playerok-монитора — 2026-12-10

Регрессии на fake SDK сначала подтвердили отсутствие `PlayerokMonitor.stop()` и cleanup в `run_bot()`, затем отдельно воспроизвели потерю статуса ошибки при повторном stop. После правки `py -3.12 -m pytest -q tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_playerok_inbox_worker.py tests/test_playerok_inbox_consumer.py tests/test_playerok_event_spool.py tests/test_playerok_event_adapter.py` — **186 passed за 4,82 с**. Полный `py -3.12 -m pytest -q` — **3083 passed, 13 skipped за 260,50 с**. `py -3.12 -m compileall -q bot.py playerok_monitor.py` и `git diff --check` — успешно. Живой Playerok API, бот и реальные сделки не запускались.

## Установленная Windows-демо-панель — 2026-12-09

`scripts/build_windows_app.ps1` собрал приложение и завершил встроенный `--smoke-check` с кодом 0. `scripts/install_windows_app.ps1` завершился успешно; SHA-256 сборки и установленного EXE совпадает (`3A1AB159F1D50139615001FE635A96EB445C794E9466615A99825D69B26B1E24`). Новый GUI-визуальный снимок не подтверждён: компьютерное управление было остановлено Escape. Повторный Python/browser набор не запускался; CI на том же исходном коде прошёл до установки.

## Сборка ASFAchievementManager против ASF 7.0.1.0 — 2026-12-09

В отдельной игнорируемой лаборатории применена команда `dotnet build ASFAchievementManager\ASFAchievementManager.csproj --configuration Release` на официальном исходнике ASFAchievementManager `a292b94a1164723c7f940aae303e19f744d3a2b1` и ASF 7.0.1.0 `1c42edf67f4109caeed58032f95619e4df51d577` (`net11.0`). ASF reference собрался; plugin build завершился 10 ошибками несовместимых типов и методов API, DLL не получена. ASF runtime, аккаунты, IPC и команды не запускались. Точный протокол и вывод: [`docs/EVIDENCE/2026-12-09-asfachievementmanager-asf-701-build.md`](EVIDENCE/2026-12-09-asfachievementmanager-asf-701-build.md). Python и браузерные тесты для этого документационного обновления не запускались; производственный код не менялся.

## Ручная сводка журнала ASF — 2026-12-09

```powershell
py -3.12 -m pytest -q tests/test_dashboard_local.py::test_asf_log_diagnostics_is_authorized_and_runs_only_on_explicit_get tests/test_dashboard_local.py::test_asf_log_diagnostics_without_provider_returns_503 tests/test_dashboard_demo.py::test_demo_asf_log_diagnostics_never_reads_system_log tests/test_dashboard_browser.py::test_asf_runtime_and_log_diagnostics_are_checked_only_on_click tests/test_dashboard_browser.py::test_local_asf_log_diagnostics_shows_only_allowlisted_summary tests/test_asf_log_diagnostics.py
py -3.12 -m pytest -q tests/test_dashboard_demo.py tests/test_dashboard_local.py tests/test_dashboard_browser.py tests/test_asf_log_diagnostics.py
py -3.12 -m py_compile web_dashboard.py dashboard_local.py dashboard_demo.py services/asf_log_diagnostics.py
git diff --check
```

Целевой набор: **18 passed за 4,37 с**. Расширенный локальный, демо и Chromium набор: **106 passed за 85,09 с**. Проверяются токен, отсутствие автозапроса, GET-only, отсутствие поставщика, фиксированный безопасный ответ, отсутствие доступа демо к системному файлу, мобильная ширина, запрет UNC, защита от родительских ссылок/подмены и изменения файла во время чтения. Реальная ASF, сеть и торговые действия не запускались.

## Обзор источников аналитики — 2026-12-09

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_analytics_hub_opens_existing_read_only_sections_without_mutations
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/analytics-hub'
py -3.12 -m pytest -q tests/test_dashboard_browser.py
git diff --check
```

Целевой Chromium-сценарий сначала падал: раздел аналитики не содержал карточек. После реализации он прошёл; полный `tests/test_dashboard_browser.py` — **62 passed за 68,30 с**. Тест проверяет пять переходов, активный пункт меню, фокус рабочей области, отсутствие запросов не-GET/HEAD, настольную и мобильную ширины. Локальные снимки `dashboard-analytics-hub-desktop.png` и `dashboard-analytics-hub-mobile.png` просмотрены и не входят в Git. Проверка использует локальный demo-сервер и синтетические данные; торговые сервисы и реальные операции не затрагиваются.

## Формат среднего чека — 2026-12-09

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_finance_average_check_is_displayed_with_two_decimal_places tests/test_dashboard_browser.py::test_finance_profit_chart_handles_extremes_limits_and_empty_data
py -3.12 -m pytest -q tests/test_dashboard_demo.py tests/test_dashboard_browser.py
git diff --check
```

Первый прогон нового теста подтвердил дефект (`14.28571428571428571428571429 RUB`); после исправления отображается `14,29 RUB`. Предельные `1e10000` и конечное `100000000000000.29` сохраняются без потери точности или преобразования в `Infinity`. Целевые проверки — **2 passed**; полный набор `test_dashboard_demo.py` и `test_dashboard_browser.py` — **67 passed за 69,90 с**; `git diff --check` чистый. Снимок проверки — `artifacts/dashboard-preview/finance-average-check.png`.

## Переход FunPay к общему журналу заказов — 2026-12-09

```powershell
py -3.12 -m pytest -q tests/test_dashboard_demo.py tests/test_dashboard_browser.py::test_funpay_summary_opens_the_filtered_unified_order_list
py -3.12 -m pytest -q tests/test_dashboard_demo.py tests/test_dashboard_browser.py
git diff --check
```

Новая кнопка на странице FunPay открывает общий список заказов с фильтром площадки. Demo-провайдер теперь учитывает фильтры, включая метку «(демо)». Проверки `test_dashboard_demo.py` и Dashboard browser — **66 passed за 68,07 с**; `git diff --check` чистый. Скриншоты состояния FunPay и отфильтрованного списка визуально проверены и сохранены в `artifacts/dashboard-preview/funpay-overview-demo.png` и `artifacts/dashboard-preview/funpay-order-view-demo.png` (локальные артефакты). Сетевые интеграции и торговые операции не запускались.

## Переход между разделами после прокрутки — 2026-12-09

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_navigation_returns_page_to_top_after_scrolling
py -3.12 -m pytest -q tests/test_dashboard_browser.py
git diff --check
```

Chromium воспроизвёл сохранение прокрутки на 25 px после перехода из длинной страницы Steam к «Автоматизации». При выборе раздела навигация теперь сбрасывает прокрутку; целевой тест — **1 passed**, браузерный набор Dashboard — **59 passed за 65,99 с**, `git diff --check` — без замечаний. Реальные интеграции и торговые действия не запускались.

## Ручная изолированная проверка ASFEnhance — 2026-12-08

Официальные архивы ASF `win-x64` V7.0.1.0 и ASFEnhance 3.0.0.4 проверены по SHA-256 и запущены с отдельным ASF `--path` и пустым профилем на .NET 11.0.0. В профиле были только синтетическая `ASF.json` (`IPC=false`, `Statistic=false`); ботов и аккаунтов не было. Журнал подтвердил загрузку плагина в `InitPlugins()` без ошибок загрузки типов. Через 24 секунды smoke-процесс остановлен намеренно, оставшихся ASF-процессов не обнаружено. Это ручная проверка загрузки, не автоматический тест и не проверка команд, BotForge или полного набора плагинов. Опубликованные контрольные суммы, протокол и ограничения: `docs/EVIDENCE/2026-12-08-asf-enhance-compatibility.md`; бинарники и сырые логи остаются в локальном `var/asf-compatibility-lab-20261208/`. Production ASF, пользовательские данные и Steam не использовались.

## Контекстная подсказка таблиц — 2026-12-08

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_dashboard_visual_notice_and_table_hint_follow_viewport_and_theme
py -3.12 -m pytest -q tests/test_dashboard_browser.py
```

Chromium сверяет подсказку с реальным горизонтальным переполнением: состояние может отличаться на 1920×1080 между Windows и Ubuntu, поэтому тест проверяет соответствие измерения. На 2560×1440 таблицы помещаются, на 390×844 переполнение подтверждено. Проверяется пересчёт после изменения ширины и скрытие при ошибке загрузки. Целевые сценарии — **5 passed**; полный браузерный набор после уточнения — **57 passed за 62,08 с**. Desktop, light, wide и mobile снимки находятся в `artifacts/dashboard-preview/contextual-table-hint/`. Windows build/installed SHA-256 совпадает (`1D4BE2D4D585435B2FCEEC5D8F33BB84F6B274476B6978C3AFFAC62F3F1D82AF`); установленный smoke-check завершился кодом **0**, процесса после него нет. Предыдущая установка — `var/desktop-app-backups/SteamCartManager.backup-20261208-214015-d564637b`. Бот, ASF, `C:\CardBot` и торговые действия не запускались.

CI PR #523 выявил последнее безусловное ожидание «скрыто» после возврата с мобильной ширины к 1920 px. На Ubuntu таблица может всё ещё переполняться; финальная проверка теперь снова измеряет все таблицы домашней страницы и сопоставляет с ними видимость подсказки. Целевой тест локально — **1 passed**, полный Dashboard browser — **57 passed за 62,34 с**. Повторный CI для кода `a905c56` прошёл: Python 3.11/3.12, Dashboard browser, Windows build, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review.

## Steam ID в раскрываемых подробностях — 2026-12-08

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_steam_profiles_use_labeled_cards_on_mobile_without_horizontal_scroll tests/test_dashboard_browser.py::test_steam_profiles_table_fits_wide_desktop_without_horizontal_scroll
Remove-Item Env:DASHBOARD_SCREENSHOT_DIR
```

Проверены скрытое состояние и раскрытие исходного значения на телефоне и desktop; проверено отсутствие переполнения на мобильной ширине. Полный browser-набор — **57 passed**, полный Python-набор — **3008 passed, 13 skipped за 234,41 с**. Снимки: `artifacts/dashboard-preview/steam-id-details/`.

## Поле вопроса покупателя — 2026-12-08

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_buyer_message_page_refreshes_synthetic_playerok_inbox_and_keeps_faq_local
```

Проверка сначала упала на исходной высоте 51 px; после CSS-правки целевой тест прошёл. Полный browser-набор — **57 passed**, полный Python-набор — **3008 passed, 13 skipped за 234,98 с**. Проверка утверждает высоту не менее 120 px на desktop 1440 px и телефоне 390 px, а также отсутствие горизонтального переполнения. Снимки сохраняются в `artifacts/dashboard-preview/buyer-question-textarea/`.

## Карточки каталога модулей — 2026-12-08

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/module-card-polish'
py -3.12 -m pytest -q tests/test_plugin_preview.py
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_demo_module_catalog_uses_readable_cards_on_desktop_and_mobile
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_local_dashboard_displays_manifest_from_explicit_data_directory tests/test_dashboard_browser.py::test_demo_automation_dashboard_reports_only_confirmed_read_only_states tests/test_dashboard_local.py::test_local_dashboard_reads_plugin_manifests_from_data_dir_without_exposing_source_or_creating_db
Remove-Item Env:DASHBOARD_SCREENSHOT_DIR
py -3.12 -m pytest -q
./scripts/build_windows_app.ps1
./scripts/install_windows_app.ps1
git diff --check
```

Целевой набор `test_plugin_preview.py` — **15 passed**; целевой demo Chromium — **1 passed**; совместимые локальный/demo browser/API проверки — **3 passed**; полный набор Python — **3008 passed, 13 skipped за 169,17 с**. Первая полная регрессия до обновления старых ожиданий завершилась с 3 ошибками; после согласования их с новым DOM и расширенным совместимым API повторный полный прогон прошёл. В браузере проверены desktop 1920×1080, mobile 390×844 и узкий экран 320 px; центрирование третьего параметра и отсутствие горизонтального переполнения подтверждены. Снимки просмотрены визуально: `artifacts/dashboard-preview/module-card-polish/`. Windows-сборка и установка успешны; SHA-256 обеих копий — `2FC7800BC41D5A0C8A4E7574AD468264C8E4FB377C597AC66112174522A937E9`; установленный smoke-check — код 0, процесса не осталось. Backup установки: `var/desktop-app-backups/SteamCartManager.backup-20261208-200343-5b9f6bbb`.

## Баланс последней KPI-карточки на телефоне — 2026-12-08

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/mobile-kpi-orphan'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_dashboard_home_priority_layout_is_compact_desktop_and_stacks_on_mobile
Remove-Item Env:DASHBOARD_SCREENSHOT_DIR
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
./scripts/build_windows_app.ps1
./scripts/install_windows_app.ps1
git diff --check
```

Проверка сначала упала на старом расположении влево: при 320 px центр последней карточки отклонялся на 76,5 px. После CSS-правки тест проверил 320/360/390/430 px: ширина последней карточки совпадает с первой с допуском 1,5 px, центр — с сеткой; переполнения нет. Существующие проверки сохранили раскладку 1024/1920/2560 px. Снимок сохранён и осмотрен: `artifacts/dashboard-preview/mobile-kpi-orphan/dashboard-home-kpi-orphan-mobile.png`.

Целевой тест — **1 passed**; весь браузерный профиль — **56 passed за 59,45 с**; Python — **3007 passed, 13 skipped за 179,15 с**. Windows build и installed EXE совпадают по SHA-256 `21DBB916FF456C1C7C48145DA897701009A2CA44A507DC2A9541B8308AED9171`; установленный `--smoke-check` — код 0 и не оставил процесса. PyInstaller выдал предупреждения об опциональных `pycparser.lextab` и `pycparser.yacctab`; сборка завершилась успешно. Торговые интеграции и реальные операции не запускались.

## Мобильная метка времени главной Dashboard — 2026-12-08

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_dashboard_services_snapshot_wraps_below_heading_on_mobile
Remove-Item Env:DASHBOARD_SCREENSHOT_DIR
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
./scripts/build_windows_app.ps1
./scripts/install_windows_app.ps1
git diff --check
```

До CSS-изменения целевой браузерный тест воспроизвёл перенос ISO-времени в две строки рядом с заголовком. После правки Chromium проверил 320/360/390/430 px: заголовок выше времени, время в одну строку, документ не переполняет viewport; на 1280 px оба элемента сохраняют одну горизонтальную строку. Снимок сохранён в `artifacts/dashboard-preview/mobile-snapshot-heading/dashboard-overview-service-snapshot-mobile.png` и просмотрен.

Целевой тест — **1 passed**; весь браузерный профиль — **56 passed за 60,07 с**; полный набор Python — **3007 passed, 13 skipped за 172,31 с**. Сборка Windows и установленный EXE имеют одинаковый SHA-256 `B6B1CA4165ED887AAFEA801AE0680B476A0B92594D31C0656078605E3F8295CD`; установленный `--smoke-check` — код 0, процесса после него нет. PyInstaller сообщил об отсутствующих необязательных `pycparser.lextab` и `pycparser.yacctab`; сборка и smoke-check завершились успешно. `git diff --check` прошёл. Внешние интеграции, бот, ASF, данные `C:\CardBot` и реальные операции не запускались.

## Контекстные подсказки Dashboard — 2026-12-08

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
./scripts/build_windows_app.ps1
./scripts/install_windows_app.ps1
git diff --check
```

Полный браузерный набор — **55 passed за 59,10 с**; полный Python-набор — **3006 passed, 13 skipped за 235,57 с**. Chromium проверяет видимость подсказки на разделах с таблицами и без них, до загрузки, после HTTP-ошибки и после потери соединения; тексты ошибок сохраняются. Также проверен одинаковый статус успеха в общем и Steam-сценариях. Windows-сборка и установка прошли; SHA-256 build/installed совпадает (`2B60454E34064D5161A654DF2D3E736BA227E428F4598258A64F528007CB8B47`), установленный `--smoke-check` — код 0; процессов после проверки не осталось. Backup установки: `var/desktop-app-backups/SteamCartManager.backup-20261208-181159-edaadb8f`. Реальные интеграции, бот, ASF и торговые операции не запускались.

## Локальный каталог манифестов модулей — 2026-12-08

```powershell
py -3.12 -m pytest -q tests/test_dashboard_local.py::test_local_dashboard_reads_plugin_manifests_from_data_dir_without_exposing_source_or_creating_db tests/test_dashboard_local.py::test_local_dashboard_reads_installed_plugins_without_exposing_or_changing_packages
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/dashboard-local-plugin-catalog'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_local_dashboard_displays_manifest_from_explicit_data_directory
py -3.12 -m pytest -q
git diff --check
```

Целевые API проверки — **2 passed**, локальный Chromium-сценарий — **1 passed**. Полный Python-набор — **3004 passed, 13 skipped за 233,36 с**. Снимок проверен визуально: показываются метка только для чтения, уровень доверия и описание разрешений; источник и хэш отсутствуют. Windows EXE собран, установлен и проверен в `--smoke-check` (код 0); build/installed SHA-256 совпал (`CE2FF365BEA0642AB56919CBC139125C0030A516B84B3D83BA2358BA53624C44`). Smoke-check не оставил работающего процесса. Тестовые файлы создаются во временном каталоге; реальные данные и бот/ASF не используются.

## Синтетический каталог модулей Dashboard — 2026-12-08

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/dashboard-demo-module-catalog'
py -3.12 -m pytest -q tests/test_dashboard_demo.py::test_demo_server_exposes_only_synthetic_orders_and_products
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_demo_automation_dashboard_reports_only_confirmed_read_only_states
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
git diff --check
```

Обе целевые проверки сначала завершились ожидаемым RED: API отдавал `модули: null`, а браузер показывал «Каталог модулей не подключён». После добавления синтетического провайдера API-тест и целевой Chromium-сценарий прошли (**по 1 passed**); полный browser-профиль — **52 passed за 57,16 с**; полный набор Python — **3002 passed, 13 skipped за 231,99 с**.

Визуальный снимок `artifacts/dashboard-preview/dashboard-demo-module-catalog/dashboard-module-catalog.png` проверен: пример явно помечен «ДЕМО», имеет статус «только манифест», интерфейс говорит, что код не запускался; установленная база по-прежнему не настроена. Сборка Windows и установленный EXE совпадают по SHA-256 (`7574BE3DE8ADB991598E0A645229E062F6D1F56FEABB2AE30FEC228FB2531C2A`), smoke-check — код 0. Резервная копия: `var/desktop-app-backups/SteamCartManager.backup-20261208-165353-032a181e`. Реальные плагины, бот, ASF и внешние операции не запускались.

## Каталог модулей на отдельной странице Dashboard — 2026-12-08

Проверки:

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/dashboard-module-catalog'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_demo_automation_dashboard_reports_only_confirmed_read_only_states
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
git diff --check
```

Целевой Chromium-сценарий — **1 passed**; браузерный набор — **52 passed за 56,80 с**; полный Python-набор — **3002 passed, 13 skipped за 227,94 с**. Первый полный прогон выявил устаревшее ожидание строки «Подключаемые модули» в smoke-тесте русскоязычной страницы: заголовок каталога теперь «Каталог подключаемых модулей». Ожидание синхронизировано с видимым заголовком, целевой smoke-тест после правки прошёл (**1 passed**), повторный полный набор прошёл.

Снимок `artifacts/dashboard-preview/dashboard-module-catalog/dashboard-module-catalog.png` визуально проверен: каталог находится на странице «Модули» под списком установленных модулей, а поставщики не содержат каталог. Windows demo пересобрана и установлена; build/installed SHA-256 совпадает (`C5F1C0CF0E501FD88B396DF729110D4A39E6CFB5B9AD8992B7E26C73862261A0`), установленный `--smoke-check` вернул код 0. Откатная копия: `var/desktop-app-backups/SteamCartManager.backup-20261208-161735-a1a7aac3`. Изменение не затрагивает backend, API, торговые данные, бота или ASF.

## Верхняя панель Dashboard — проверка desktop и mobile — 2026-12-08

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/header-spacing'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_desktop_header_brand_and_mode_badges_do_not_overlap
Remove-Item Env:DASHBOARD_SCREENSHOT_DIR
py -3.12 -m pytest -q tests/test_dashboard_browser.py
git diff --check
```

До изменения целевой тест воспроизводил наложение на 1440 px: версия занимала `x=497.30..529.22`, режим начинался на `x=491.77` (пересечение **5,53 px**). После перехода на grid тест прошёл на 1024–1920 px, mobile не переполняет viewport; полный набор Chromium — **52 passed за 56,51 с**. Build/installed EXE совпадают по SHA-256 `933E417D482B950068FA86C6E12B4E9310BCFC914BD0633284006939DC18E2B6`, installed smoke-check — код 0.

## Выбор чата Playerok в Dashboard — 2026-12-08

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/playerok-inbox'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_buyer_message_page_refreshes_synthetic_playerok_inbox_and_keeps_faq_local
Remove-Item Env:DASHBOARD_SCREENSHOT_DIR
py -3.12 -m pytest -q tests/test_dashboard_browser.py
git diff --check
```

Целевой Chromium-сценарий — **1 passed**; браузерный набор — **51 passed за 55,53 с**. Тест проверяет начальное `aria-pressed="false"`, выбор клавишей Enter, изменённый фон выбранной карточки и неизменный цвет подписи предпросмотра; снимки desktop/mobile сохраняются в `artifacts/dashboard-preview/playerok-inbox/`. Windows demo пересобрана и установлена; build/installed SHA-256 совпадает (`E3B8BF6CDE9314EFAA0A3873728B5B9555A87F351191E6D9CDD561DBA26FC220`), installed `--smoke-check` вернул код 0.

## Inbox Playerok — 2026-12-08

```powershell
py -3.12 -m pip install pytest==9.2.0 -r requirements-playerok.txt
py -3.12 -m pytest -q tests/test_playerok_sdk_chat_contract.py tests/test_playerok_chat_reader.py tests/test_web_dashboard_playerok_inbox.py
py -3.12 -m pytest -q tests/test_dashboard_local.py tests/test_web_dashboard_status.py
py -3.12 -m pytest -q tests/test_dashboard_browser.py
git diff --check
```

Fake transport on the exact `PyPlayerokAPI==1.1.5` wheel: **1 passed**. It records the read-only `viewer` GraphQL query (POST), profile/list/chat reads (GET), expected chat ID filters, and absence of the `markChatAsRead`/`createChatMessage` operations. Reader/HTTP/local Dashboard checks: **124 passed**; Chromium Dashboard: **124 passed**. Opening the page issues no inbox API request; a demo chat is loaded only after explicit button presses. Desktop/mobile screenshots are in `artifacts/dashboard-preview/playerok-inbox/`. The repository regression at this stage: **3001 passed, 13 skipped**; the exact SDK contract is also run separately in the `playerok-sdk-smoke` Actions job. No live Playerok request was sent. The remote side effects of read queries have not been independently verified.

## Клавиатурный быстрый поиск Dashboard — 2026-12-08

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/navigation-keyboard'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_global_navigation_search_filters_and_activates_page tests/test_dashboard_browser.py::test_global_navigation_search_supports_arrow_and_enter_keys
Remove-Item Env:DASHBOARD_SCREENSHOT_DIR
git diff --check
```

Целевой набор — **3 passed**; полный `tests/test_dashboard_browser.py` — **51 passed за 55,78 с**. Chromium проверил `Ctrl+K`, фильтрацию по названию/группе, сообщение без результатов, движение `↑`/`↓`, возврат фокуса в поле, открытие первого результата через `Enter`, активацию мышью и закрытие `Esc`. Снимки тёмной desktop/mobile и светлой desktop темы осмотрены визуально в `artifacts/dashboard-preview/navigation-keyboard/`. Полный браузерный набор запускался без `DASHBOARD_SCREENSHOT_DIR`; три ранее изменённых ASF-снимка сверены по SHA-256 и не изменились. Windows-сборка установлена, build/installed SHA-256 совпадает (`07F24B76867A22DA2041B3A06E9228DCA63926434E546B15AF44E92B3BAB4630`), smoke-check — код 0; резервная копия находится в `var/desktop-app-backups/SteamCartManager.backup-20261208-130243-be0e28a7`. `git diff --check` прошёл. Бот, ASF, площадки и торговые операции не запускались.

Проверки ASF используют `tmp_path` и по умолчанию не обновляют изображения в проекте. Задайте `DASHBOARD_SCREENSHOT_DIR` только если намеренно обновляете локальные снимки; используйте отдельную папку, чтобы не затронуть чужие изменения.

## Диагностика .NET для ASF — 2026-12-08

```powershell
py -3.12 -m pytest -q tests/test_dotnet_runtime_diagnostics.py tests/test_dashboard_local.py::test_dotnet_runtime_check_is_authorized_and_runs_only_on_explicit_get tests/test_dashboard_browser.py::test_dotnet_runtime_is_checked_on_click_and_demo_does_not_scan_system
git diff --check
```

Целевой набор: **5 passed**. Дополнительно связанные Python local проверки — **22 passed**, полный Dashboard Chromium профиль — **48 passed**. Unit-тесты используют временные каталоги и проверяют обнаружение `11.0`, числовую сортировку версий, пропуск preview/невалидных имён и отсутствие путей в ответе. Local API проверяет отказ без bearer и отсутствие вызова provider до авторизованного GET. Chromium подтверждает, что demo endpoint запрашивается только после кнопки, сообщает о синтетических данных и не сканирует систему пользователя; проверяются desktop/mobile ширины. `py_compile` и `git diff --check` прошли.

Windows-сборка и установка прошли. SHA-256 build/installed совпадает (`2C795238B449791C2535CDFD2D28EAC726E30E8F016A1877C15DB53D7C448B27`); installed smoke-check — код 0. Предыдущая версия сохранена в `var/desktop-app-backups/SteamCartManager.backup-20261208-115420-d81f3187`; ярлыки находятся в `var/desktop-shortcuts`. Приложение закрыто после проверки; бот и ASF не запускались.

## Защита сохранения локальных меток Steam от устаревших правок — 2026-12-23

Проверены смена SteamID64 и бота ASF между загрузкой и нажатием, конкурентное изменение меток, удаление профиля, два окна, потеря ответа, конфликт после подготовки временного файла, повреждённое хранилище и сохранение соседних или временно отсутствующих записей. Снимки UI сняты в Chromium при 320, 390, 1050, 1280, 1920 и 2560 пикселях. WebView2 проверен в отдельном изолированном окружении. Все сценарии используют временные вымышленные профили. Steam, ASF и рабочие данные не подключались. Файл формата v1 остаётся привязанным к имени и не подтверждает владельца старой записи.

```powershell
py -3.12 -m pytest -q tests/test_steam_account_metadata.py tests/test_dashboard_local.py tests/test_dashboard_browser.py -k "metadata or steam_profile_labels or validated_steam_profiles or steam_account_metadata or steam_trial_labels or external_edit_during_save or checks_binding_after_staging_metadata" --basetemp=var/steam-metadata-conflicts-native/final-tests
```

Результат 31 passed, 206 deselected за 14,61 с. Отдельная Chromium-проверка прошла в шести размерах окна, WebView2 прошёл оба сценария и завершился с кодом 0.

Ниже приведены прежние тесты локальных меток, выполненные 8 декабря.

## Локальные группы и роли Steam-профилей — 2026-12-08

Проверять изменение командами:

```powershell
py -3.12 -m pytest -q tests/test_steam_account_metadata.py tests/test_dashboard_local.py
py -3.12 -m pytest -q tests/test_dashboard_browser.py
git diff --check
```

Новый локальный контракт проверяет несущий файл, round-trip, пустые/невалидные значения, неизвестный профиль, дублирующие ключи, повреждение, временные файлы и неизменность `steam_accounts.json`. Также проверяются нормализация пробелов в имени профиля и отказ при совпадении имён после нормализации. Browser acceptance проверяет авторизованное сохранение в local режиме, синтетическую demo без POST, отсутствие вызовов ASF, XSS-like значение как текст и отсутствие мобильного горизонтального переполнения. Скриншоты находятся в `artifacts/dashboard-preview/steam-account-metadata-review/`. Финальный связанный набор (metadata, local, demo, browser и HTTP) — **183 passed за 106,67 с**.

После финального исправления синтаксиса выполнен CI-эквивалентный полный прогон: `py -3.12 -m coverage run --source=. -m pytest -q` — **2 988 passed, 12 skipped за 226,92 с**; `py -3.12 -m coverage report --fail-under=75` — **89%**.

## Сетка действий инвентаря Steam — 2026-12-08

```powershell
& 'C:\Users\Koka7\AppData\Local\Python\bin\python.exe' -m pytest -q tests/test_dashboard_browser.py::test_steam_farming_status_is_requested_on_click_and_updates_profile_summary
& 'C:\Users\Koka7\AppData\Local\Python\bin\python.exe' -m pytest -q tests/test_dashboard_browser.py
git diff --check
```

Целевой Chromium-тест сначала завершился ожидаемым отказом: существовавшая flex-разметка не имела двух столбцов. После исправления целевой тест прошёл, затем весь браузерный набор завершился с результатом **45 passed за 50,09 с**. Тест проверяет 2×2 расположение действий desktop по фактическим координатам кнопок, одну колонку и отсутствие горизонтального переполнения на ширине 390 px. `py_compile` изменённых Python-модулей и `git diff --check` прошли. Снимки `artifacts/dashboard-preview/dashboard-asf-farming-readonly.png` и `dashboard-asf-farming-readonly-mobile.png` визуально проверены. Windows demo собрана и установлена; build/installed SHA-256 совпали (`5F8C026299E465CA187E74A65A44BBD151040F2F3A6B97193D3F7593B9536CD6`), installed `--smoke-check` — код 0. Предыдущая копия — `var/desktop-app-backups/SteamCartManager.backup-20261208-052405-c4bef568`; ярлыки — `var/desktop-shortcuts`. ASF и бот не запускались.

## Отдельная read-only страница инвентаря Steam — 2026-12-08

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_steam_inventory_has_dedicated_read_only_page tests/test_dashboard_browser.py::test_steam_identity_check_is_explicit_and_never_exposes_remote_account_id tests/test_dashboard_browser.py::test_demo_steam_inventory_is_synthetic_and_requested_only_on_click tests/test_dashboard_browser.py::test_all_dashboard_sections_fit_full_hd_and_qhd_viewports
git diff --check
```

Результат целевого набора — **4 passed за 5,91 с**; полный `tests/test_dashboard_browser.py` — **44 passed за 48,82 с**; после настройки снимка страницы отдельная проверка — **1 passed за 1,48 с**. Chromium проверил навигацию и подпись read-only режима при ширине 390 px, отключённые элементы до загрузки профилей, запрос снимка только после нажатия, синтетическую карточку и отсутствие горизонтального переполнения; общий desktop-тест проверил 1920×1080 и 2560×1440. Снимок viewport `artifacts/dashboard-preview/dashboard-steam-inventory-mobile.png` визуально осмотрен. `git diff --check` прошёл. Windows demo собрана и установлена; хеши совпадают (`56E1DAAAC2DA5613D78975480D62D37F992511D04AFB6011A8D273ED38D1CE4B`), оба smoke-check — код 0. Предыдущая версия — `var/desktop-app-backups/SteamCartManager.backup-20261208-042528-abd161f8`. Реальные Steam/ASF, бот и торговые операции не запускались.

## Мобильные карточки профилей Steam — 2026-12-08

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_steam_profiles_use_labeled_cards_on_mobile_without_horizontal_scroll tests/test_dashboard_browser.py::test_steam_profiles_table_fits_wide_desktop_without_horizontal_scroll tests/test_dashboard_browser.py::test_steam_profiles_table_keeps_readable_scroll_on_medium_desktop tests/test_dashboard_browser.py::test_demo_steam_account_search_filters_configured_profiles tests/test_dashboard_browser.py::test_demo_steam_account_page_shows_synthetic_profiles_as_unverified
git diff --check
```

Обновлённый целевой набор — **7 passed за 8,57 с**. Chromium проверяет все восемь подписей на ширине 390 px, читаемый статус связи, отсутствие горизонтального переполнения документа, desktop-таблицу при 1920 и 2560 px, средние ширины 1280/1366/1440 px, фильтр и синтетические данные. На 1440 px таблица сохраняет минимальную ширину 1240 px и локальную горизонтальную прокрутку; при 1920 и 2560 px помещается целиком. Снимки новых ширин сохранены в `artifacts/dashboard-preview/profile-selection-limit-20261216/`. Реальный ASF, бот и Steam-сессии не запускались.

Windows demo собрана и установлена штатными скриптами. SHA-256 build/installed совпадает (`BC4CD8B3D320F977336AD2B28ACEB4C8A90D7822AA47A9D68792F0A46A107DCD`), smoke-check обоих EXE завершился кодом 0. Предыдущая установка сохранена в `var/desktop-app-backups/SteamCartManager.backup-20261208-040053-3b06a9e2`; ярлыки — в `var/desktop-shortcuts`.

## Контракт read-only ASF IPC — 2026-12-08

```powershell
py -3.12 -m pytest -q tests/test_steam_asf.py tests/test_asf_dashboard_profiles.py
py -3.12 -m pytest -q tests/test_dashboard_local.py tests/test_dashboard_demo.py tests/test_steam_asf_identity.py
git diff --check
```

Проверяются корректный boolean `Success`, fail-closed ответы для строки, числа, `null` и отсутствующего поля, а также сохранение локальных Dashboard/Steam identity контрактов. Результаты: **36 passed за 0,24 с** и **31 passed за 9,66 с**. Используется fake transport; рабочий ASF не запускается.

## Адаптивность desktop-панели 1536/1600 px — 2026-12-08

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_dashboard_fits_minimum_native_window_width
git diff --check
```

Проверяются 960, 1150, 1280, 1350, 1366, 1440, 1536 и 1600 CSS px: горизонтальное переполнение документа, положение правого края панели и обрезание кнопок верхней панели. Отдельно сохраняется скриншот 1536×864 в `artifacts/dashboard-preview/dashboard-native-window-1536.png`. Целевой Chromium тест: **1 passed за 1,30 с**. Это только проверка интерфейса на демо-сервере, без ASF и торговых действий. Откат — убрать размеры 1536/1600, проверки геометрии и генерацию desktop-снимка из `test_dashboard_fits_minimum_native_window_width`.

## Время снимка на странице системы — 2026-12-08

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_system_page_renders_responsive_status_tiles
py -3.12 -m pytest -q tests/test_dashboard_browser.py
git diff --check
```

Тест фиксирует снимок `2026-12-07T00:00:00Z`, устанавливает браузерную зону `Asia/Krasnoyarsk` и проверяет текст `Обновлено (UTC): 07.12.2026, 00:00:00`. Целевой Chromium тест — **1 passed**; browser profile — **42 passed за 46,11 с**. Тёмный, светлый и мобильный снимки системы обновлены. Тест использует demo-сервер и синтетические данные.

## Ручной повтор GitHub checks

Если GitHub не создал PR-контексты автоматическими событиями, из PowerShell можно повторить workflow на текущей ветке командой `gh workflow run python-checks.yml --ref <имя-ветки>`. Этот запуск выполняет полную регрессию, browser-профиль, Windows-сборку и реальный Dependency Review diff относительно `main`. CodeQL запускается отдельно: `gh workflow run codeql.yml --ref <имя-ветки>`. Результаты проверяйте на head SHA и в правилах защиты `main`; ручной запуск не заменяет проверку кода.

## Баланс карточек главной Dashboard — 2026-12-08

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_dashboard_home_priority_layout_is_compact_desktop_and_stacks_on_mobile
py -3.12 -m pytest -q tests/test_dashboard_browser.py
git diff --check
```

На исходном интерфейсе новый контракт ожидаемо падал: диаграмма имела `viewBox 0 0 760 260`, карточки заметно различались по высоте. После изменения диаграмма использует `viewBox 0 0 760 170`, а мобильные подписи — 20 px внутри SVG; подробности за 7 дней остались доступны. Целевой тест — **1 passed**; браузерный профиль — **42 passed за 46,09 с**. Снимки проверены: `artifacts/dashboard-preview/overview-redesign-dark-1920.png`, `overview-redesign-dark-2560.png`, мобильный `overview-redesign-mobile.png` и светлые варианты. Тест использует demo-сервер и синтетические данные, проверяет 1920×1080, 2560×1440, 390×844, разницу высот карточек, текст диаграммы и отсутствие overflow. Windows demo собрана и установлена; SHA-256 сборки/установки совпал (`609E52192371F57107DD37AA49A9774894758D705FDA0E59CD4C1162CAB9C420`), `--smoke-check` установленного EXE завершился кодом 0. Предыдущая версия — `var/desktop-app-backups/SteamCartManager.backup-20261208-022602-3cd699ea`; ярлыки находятся в `var/desktop-shortcuts`. Откат интерфейса — вернуть `chartHeight` 260, удалить мобильный CSS override и восстановить assertions/снимки. API, торговые данные, бот, ASF и реальные операции не затронуты.

## История операций склада — 2026-12-08

`py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_demo_dashboard_renders_and_adapts_to_mobile tests/test_dashboard_browser.py::test_warehouse_tables_become_labeled_cards_on_mobile` — **2 passed**; полный `tests/test_dashboard_browser.py` — **42 passed за 46,03 с**. При `timezone_id="Asia/Krasnoyarsk"` строка `2026-12-06T00:00:00Z` отображается как `06.12.2026, 00:00:00`, заголовок и мобильная подпись содержат UTC. Поля API не изменяются. Визуально осмотрен `artifacts/dashboard-preview/dashboard-warehouse-mobile.png`.

## Установка responsive Steam-таблицы — 2026-12-08

`scripts/build_windows_app.ps1` — сборка и скрытый smoke-check завершились успешно. `scripts/install_windows_app.ps1` установил приложение и сохранил предыдущую версию в проекте. SHA-256 собранного/установленного EXE: `5124DC22E370D5C4E2EAE62EC183FC9A4183126756340255EFBAF7D0033898F8`; установленный `--smoke-check` — код 0. После проверки процесса панели и ASF нет. Код уже прошёл Python 3.11/3.12, Dashboard browser, Windows build, CodeQL и Dependency Review в PR #482.

## Профили Steam на desktop разных размеров — 2026-12-08

Параметризованные Chromium-тесты на 1280/1366/1440 px подтверждают читаемую минимальную ширину таблицы 1240 px, локальную горизонтальную прокрутку и отсутствие переполнения документа; при 1920/2560 px таблица помещается без прокрутки. Связанный набор выбора и адаптивной таблицы — **7 passed за 8,57 с**, `git diff --check` прошёл. Визуально осмотрены снимки 1440 и 2560 px в `artifacts/dashboard-preview/profile-selection-limit-20261216/`. Используются только demo-профили; ASF и аккаунты не запускались. Откат — вернуть breakpoint таблицы к 1440 px, статус выбора «из 16» и прежние параметры browser-тестов.

## Таблица профилей Steam на широком экране — 2026-12-08

`py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_steam_profiles_table_fits_wide_desktop_without_horizontal_scroll` — **1 passed**. До CSS-изменения тест завершился ожидаемым падением: ширина таблицы 1940 px при контейнере 1512 px. После изменения `py -3.12 -m pytest -q tests/test_dashboard_browser.py` — **40 passed за 44,30 с**. Визуальный снимок `artifacts/dashboard-preview/dashboard-steam-profiles-wide.png` осмотрен: восемь столбцов видны; мобильный стиль не менялся. Тест использует изолированный demo-сервер и синтетические профили; ASF и реальные аккаунты не запускались. Риск — на desktop уже 1440 px остаётся горизонтальная прокрутка. Откат — удалить media-query профилей Steam и добавленный browser-тест.

Windows-приложение собрано и установлено после PR #480. SHA-256 сборки и установленного EXE совпадает: `8474304BDA78CE18F3FC027333E025C4FBB6129691AF2D706AF85E3AEB0230D1`; установленный `--smoke-check` завершился кодом 0. После smoke-check процесс приложения закрыт, ASF не запускалась.

## Установка формата UTC времени склада в Windows demo — 2026-12-08

PR #484 прошёл все GitHub Actions: Python 3.11/3.12, Dashboard browser, Windows build, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. После merge в `main` Windows demo пересобрана и установлена штатными скриптами. Сборочный и установленный EXE совпадают по SHA-256 `C9E368B0FEAC4E1041D92006E8A3231CC9C4947155734CF91DC14AEEEAA87E4F`; оба smoke-check завершились кодом 0. Предыдущая версия — `var/desktop-app-backups/SteamCartManager.backup-20261208-015855-88e2c312`; ярлыки находятся в `var/desktop-shortcuts`. Фактический OneDrive Desktop проверен: файлов Steam Cart Manager и резервных `.lnk` там нет. После smoke-check процесс приложения закрыт, бот и ASF не запускались.

## Диагностика ASF FreeGamesClaimer — 2026-12-08

Проверка использовала сохранённые артефакты smoke ASF 7.0.1.0 от 2026-12-07; ASF повторно не запускалась. Generic ASF 7.0.1.0/.NET 11 загрузила FreeGamesClaimer 2.0.0.0 и записала `loaded`; OS-specific `win-x64` той же версии получил `MissingMethodException` в `PluginStorage.LoadConfig()`. Отдельный временный `net11.0` harness загрузил ту же `FreeGamesClaimer.dll` через стандартный .NET `AssemblyLoadContext` и вызвал только `LoadConfig()` на синтетическом профиле. Итог: **RESULT=OK Enabled=False**. Harness не загружал ASF, не имел аккаунтов и сетевых вызовов. Первый вариант harness не собрался из-за обращения к защищённым свойствам исключения; диагностический вывод исправлен, итоговый запуск завершился успешно.

Официальная [документация ASF для разработчиков плагинов](https://github.com/JustArchiNET/ArchiSteamFarm/wiki/Plugins-development) предупреждает, что OS-specific ASF может быть trimmed и не содержать runtime-методы, нужные плагину; Generic ASF проходит. Точная отсутствующая сигнатура в логе не сохранена. Тесты Python/браузера не запускались: производственный код не менялся. ASF, бот, Steam, IPC и реальные команды не запускались. Диагностическая папка `%TEMP%\steamcart-freegames-config-diagnostic-20261208` осталась после двух отклонённых политикой попыток очистки; в ней только собственный harness и его сборочные файлы, без credentials. Она не находится в репозитории или на Desktop.

## Установка Windows demo-панели — 2026-12-07

```powershell
& .\scripts\build_windows_app.ps1
& .\scripts\install_windows_app.ps1
& "$env:LOCALAPPDATA\Programs\SteamCartManager\SteamCartManager.exe" --smoke-check
```

Сборка создала приложение и прошла собственный smoke-check. Установленный EXE прошёл smoke-check с кодом **0**; SHA-256 сборки и установленного файла совпал: `3CE4A8061849DA2C0A46C0AEB90BB7BE7F78DD2F1D8EBA298FC3F3119FE4DCB2`. Предыдущая сборка сохранена в `var/desktop-app-backups/SteamCartManager.backup-20261207-235147-5bbc52b3`, ярлыки обновлены в `var/desktop-shortcuts`; проверено отсутствие файлов Steam Cart Manager на Desktop. После проверки процесса приложения нет. Бот и ASF не запускались. Полная регрессия не повторялась: после тех же файлов `main` соответствующие Python 3.11/3.12, Chromium, Windows build и прочие CI прошли в PR #474 и post-merge.

## Закрепление даты дневной финансовой динамики Dashboard — 2026-12-07

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = Join-Path $PWD 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_dashboard_home_draws_confirmed_daily_revenue_and_profit_chart
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
git diff --check
```

Целевой тест сначала обнаружил отсутствие sticky-позиции даты, затем ревью выявило desktop-переполнение, неполные заголовки на узких телефонах и перекрытую подсказку прокрутки. GitHub Actions позже выявил отдельное переполнение таблицы на 1151 px в Linux Chromium: при боковой навигации обзорная сетка сохраняла две колонки. Добавлен одноколоночный диапазон 1151–1200 px и проверка его геометрии. После исправления целевая Chromium-проверка прошла (**1 passed**), полный браузерный профиль — **39 passed за 43,07 с**, полный набор Python — **2936 passed, 12 skipped за 216,85 с**; `git diff --check` прошёл. GitHub Actions для PR #474 подтвердил успех браузера, Python 3.11/3.12, Windows-сборки, PowerShell, Playerok SDK, CodeQL и Dependency Review. Проверяются синтетические данные, прокрутка до конца, геометрия даты/прибыли, альфа-канал ячейки, шапка, подсказка прокрутки, responsive-сетка, desktop без sticky и переполнения всей страницы. Снимки: `dashboard-financial-date-sticky-mobile-dark.png`, `dashboard-financial-date-sticky-mobile-light.png` в `artifacts/dashboard-preview/`. Внешние источники не задействованы.

## Индикатор прокрутки таблиц Dashboard — 2026-12-07

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = Join-Path $PWD 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_mobile_overflowing_tables_show_local_scroll_direction
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
git diff --check
```

Результат: целевой тест — **1 passed** (до реализации — ожидаемый fail из-за отсутствующего атрибута индикатора; дополнительный RED подтвердил зависание состояния при сворачивании меню); браузерный профиль — **39 passed за 45.61 с**; полный набор — **2936 passed, 12 skipped за 217.48 с**. Chromium при 390 px проверил переполнение каталога, начало/середину/конец прокрутки, динамическое появление/исчезновение переполнения, изменение ширины контейнера, обновление после сворачивания меню, отсутствие ложной подсветки на непереполняющейся таблице заказов и отсутствие горизонтального переполнения страницы. Осмотренный снимок: `artifacts/dashboard-preview/dashboard-table-scroll-cue-mobile.png`. Windows-сборку и установку не выполняли; бот и ASF не запускались.

После merge PR #472 локальный Windows build и install прошли. Хеш сборки и `%LOCALAPPDATA%\Programs\SteamCartManager\SteamCartManager.exe` совпал (`2E13CA161A205E23F9AEAE7AF8765C0D54297F35E130482A95EDED8FA1F7FC0E`); smoke-check установленного EXE завершился с кодом **0**. Rollback-копия предыдущей версии: `var/desktop-app-backups/SteamCartManager.backup-20261207-221902-4cdba680`; ярлыки находятся в `var/desktop-shortcuts`. После smoke-check процесс приложения закрыт, на Рабочем столе резервные ярлыки не появились.

## Сводка страницы FunPay Dashboard — 2026-12-07

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = Join-Path $PWD 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_funpay_status_summary_is_clear_on_desktop_and_mobile
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Целевой Chromium тест — **1 passed**; полный профиль браузера — **37 passed за 44.84 с**; полный набор Python — **2934 passed, 12 skipped за 223.02 с**. Используются только демонстрационные значения. Проверены две колонки на широком экране, одна на 390 px, подписи показателей, состояние и количество записей. Снимок — `artifacts/dashboard-preview/dashboard-funpay-status-mobile.png`. Windows-сборка и установка прошли; SHA-256 совпадает (`5087AA1371F0B06A9F5081EB73CDD826523E0BE6F8BC85123E3A0C0B4CCFD4F3`), smoke-check установленного файла — код 0.

## Мобильная страница склада Dashboard — 2026-12-07

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = Join-Path $PWD 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_warehouse_tables_become_labeled_cards_on_mobile
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Целевой Chromium тест — **1 passed**; весь браузерный профиль — **36 passed за 42.28 с**; полный набор Python — **2933 passed, 12 skipped за 210.42 с**. Тест загружает только синтетические demo-остатки и историю, проверяет доступные имена таблиц, подписи карточек и отсутствие горизонтальной прокрутки при ширине 390 px. Визуальный снимок — `artifacts/dashboard-preview/dashboard-warehouse-mobile.png`. Windows-сборка и установка прошли; SHA-256 совпадает (`9DE68AE694747A067AB8BEB53AC8FA4A5F31E06732AC361275C61CADE35E4EF2`), установленный `--smoke-check` — код 0.

## Удобный список заказов Dashboard — 2026-12-07

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = Join-Path $PWD 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_order_rows_are_scannable_without_desktop_horizontal_scroll
py -3.12 -m pytest -q tests/test_web_dashboard_status.py::test_orders_and_catalog_tables_have_search_and_pagination_controls
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Результат: целевой тест — **1 passed**; HTML контракт и браузерный профиль — **36 passed**; профиль Chromium — **35 passed**; полный набор — **2932 passed, 12 skipped за 216.66 с**. Первый полный прогон выявил только устаревшие текстовые ожидания восьмиколоночной таблицы в `tests/test_web_dashboard_status.py`; ожидания синхронизированы с четырьмя новыми столбцами, после чего полный набор прошёл. В тесте и UI данные строятся через `textContent`; проверены синтетические записи, история, фильтры, тёмная/светлая темы, 1920 px и мобильный экран 390 px. Снимки — `dashboard-orders-summary-dark.png`, `dashboard-orders-summary-light.png`, `dashboard-orders-summary-mobile.png` в `artifacts/dashboard-preview/`. Windows-приложение собрано и установлено; оба smoke-check завершились кодом 0, SHA-256 сборки и установленной версии совпал (`7FC1F324A026503FD98E43471E853EFB4D7C050773789245328C8D949A6EC485`). Ярлыки — `var/desktop-shortcuts`; предыдущая версия — `var/desktop-app-backups/SteamCartManager.backup-20261207-192916-dd28b0c1`. Приложение закрыто. Ни бот, ни ASF, ни реальные операции не запускались.

## Страница «Система» и откат Windows-установки — 2026-12-07

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = Join-Path $PWD 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_system_page_renders_responsive_status_tiles
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q tests/test_web_dashboard_status.py::test_dashboard_page_is_russian_and_loads_only_local_script
py -3.12 -m pytest -q
pwsh -NoLogo -NoProfile -File tests/test_install_windows_app.ps1
pwsh -NoLogo -NoProfile -File tests/test_create_windows_shortcuts.ps1
```

Результат: целевой тест — **1 passed**; Chromium-профиль — **34 passed за 39.19 с**; полный набор Python — **2931 passed, 12 skipped за 206.74 с**. Изолированный PowerShell тест установщика проверяет замену exe и хранение старой версии в `var/desktop-app-backups`; тест ярлыков проверяет project-local ярлыки без Desktop backup. Снимки тёмной, светлой и мобильной страницы сохранены в `artifacts/dashboard-preview`. Windows-сборка и установка прошли; SHA-256 совпадает (`0D6D58407B749E1605B1F6A29E5E3CF71ACBEDB42CE416090F00C4CB964C5A11`), установленный `--smoke-check` — код 0. Live службы, бот, ASF и торговые операции не запускались.

## Сравнение поставщиков в Web Dashboard — 2026-12-07

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = Join-Path $PWD '.superpowers/sdd/2026-12-07-dashboard-supplier-comparison-ui/screenshots'
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q tests/test_dashboard_local.py::test_local_dashboard_compares_saved_supplier_candidates_read_only tests/test_dashboard_local.py::test_local_dashboard_reports_missing_supplier_candidates_without_error
py -3.12 -m pytest -q tests/test_web_dashboard_status.py::test_dashboard_page_is_russian_and_loads_only_local_script
py -3.12 -m pytest -q
```

Chromium-профиль — **33 passed**. Полный набор — **2930 passed, 12 skipped за 218.73 с**; `git diff --check` прошёл. Тесты подтверждают отдельную строку-кандидата, однострочный demo-текст, продолжение многострочного имени внутри карточки, пустой ответ, `aria-live`, bearer/read-only контракт `{"текст": ...}`, обычный текст для HTML-подобного имени и отсутствие внедрённого `<img>`. Снимки `artifacts/dashboard-preview/dashboard-local-suppliers.png` и `dashboard-local-suppliers-mobile.png` просмотрены визуально. Windows build и установленный EXE имеют SHA-256 `8E04E7FB6639A3F43D46FCD542EECB86935ABED51E41FFD305A246F642B724B9`; `--smoke-check` вернул 0. Использованы только синтетические поставщики, без внешнего API, закупки, оплаты, импорта или выдачи.

## Компоновка фильтров заказов — 2026-12-07

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = Join-Path $PWD 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_order_filters_use_compact_desktop_grid_and_stack_on_mobile
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Проверены 3 колонки при 1440 px, 2 колонки при 1024 px и 1 колонка при 390 px, доступность подписей и отсутствие горизонтального overflow на узких экранах. Chromium-профиль — **33 passed**, полный набор — **2930 passed, 12 skipped за 222.07 с**. Снимок: `artifacts/dashboard-preview/dashboard-orders.png`. Build и installed Windows EXE имеют одинаковый SHA-256 `FAA9ACC7CDC3CACF35BB64FA2DAA4AA21C65C5589B5ED651732347F67685E9ED`; установленный `--smoke-check` вернул код 0. Проверка использует синтетическое демо; API и бизнес-логика не менялись, бот, ASF и торговые операции не запускались.

## Русские подписи Web Dashboard — 2026-12-07

Изменения видимых строк проверяются Playwright/Chromium: раздел заказов (`ссылка на сделку`), состояния автоматизации, заголовок и колонка цен, пояснение сравнения поставщиков. Отдельные тесты `supplier_preview.py` проверяют пустой результат, рекомендацию и заголовок каталога только для просмотра.

```powershell
py -3.12 -m pytest -q tests/test_supplier_preview.py tests/test_dashboard_browser.py::test_demo_dashboard_renders_and_adapts_to_mobile tests/test_dashboard_browser.py::test_demo_automation_dashboard_reports_only_confirmed_read_only_states tests/test_dashboard_browser.py::test_local_dashboard_renders_read_only_playerok_queue_in_chromium
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Результат точечного профиля: **66 passed**; Chromium-профиль: **32 passed за 37.49 с**; полный набор Python: **2929 passed, 12 skipped за 220.74 с**. Повторный запуск трёх визуальных сценариев сохранил обновлённые снимки `dashboard-orders.png`, `dashboard-automation.png` и `dashboard-local-suppliers.png` в `artifacts/dashboard-preview`; все три просмотрены. `scripts/build_windows_app.ps1` и `scripts/install_windows_app.ps1` завершились успешно; SHA-256 build/installed EXE совпал (`001962CE5B39624B448C97BA528FE7AB6DF62957648F3E3C5FD806A4BC15486A`), установленный `--smoke-check` через `Start-Process -Wait` вернул код 0. После проверки процесс закрыт. Для повторного получения снимков перед браузерным запуском задать `$env:DASHBOARD_SCREENSHOT_DIR = Join-Path $PWD 'artifacts/dashboard-preview'`. Используются синтетические demo-данные и локальный read-only сервер; ASF, Telegram-бот, внешние торговые API и реальные операции не запускаются.

## Компоновка обзора Web Dashboard — 2026-12-07

Тест `test_dashboard_home_priority_layout_is_compact_desktop_and_stacks_on_mobile` запускает отдельный demo server и проверяет синтетические KPI, две колонки заказов/динамики при 1920 и 2560 px, те же колонки в светлой теме, вертикальную компоновку на 390×844, отсутствие горизонтального переполнения документа и ошибок JavaScript. Визуальные артефакты: `artifacts/dashboard-preview/overview-redesign-dark-1920.png`, `overview-redesign-dark-2560.png`, `overview-redesign-light-1920.png`, `overview-redesign-light-2560.png`, `overview-redesign-mobile.png`. Целевой тест — **1 passed**; весь браузерный файл — **32 passed за 38.19 с**; полный `py -3.12 -m pytest -q` — **2928 passed, 12 skipped за 229.84 с**. Windows build и установленный EXE прошли `--smoke-check` (код 0); SHA-256 обоих — `64C3C9464B76B38AB37DEF2AAA763F10439DCD40EAD1E3ABF6AD72EF5A297913`; предыдущая установка оставлена в backup, приложение закрыто.

Команда проверки и обновления снимков:

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = Join-Path $PWD 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py
```

Используются только синтетические demo данные. Локальная база, бот, ASF, внешние API и торговые операции не используются.

## Windows-ярлыки установщика — 2026-12-07

`tests/test_create_windows_shortcuts.ps1` запускает реальный helper в одноразовой папке `%TEMP%` с фиктивным исполняемым файлом, вызывает его дважды и проверяет, что ровно два `.lnk` находятся в `var/desktop-shortcuts`, демо не имеет аргументов, локальный ярлык передаёт `--local --data-dir`, а резервные `.lnk.backup-*` не появляются. Локальный результат: **PASS**; временный профиль удалён тестом. Реальный установщик и установленное приложение повторно не запускались, ASF/бот не запускались.

## Сравнение поставщиков local Dashboard — 2026-12-07

```powershell
py -3.12 -m pytest -q tests/test_dashboard_local.py tests/test_supplier_preview.py tests/test_web_dashboard_status.py
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_local_dashboard_renders_read_only_playerok_queue_in_chromium
py -3.12 -m pytest -q
```

Результаты: API/Supplier Preview/Web API — **172 passed**; после перевода «Read-only» в «Только чтение» затронутый supplier/local/browser профиль — **76 passed**; полный набор на окончательном коде — **2926 passed, 12 skipped**. Проверены кандидат из локального JSON, точный DRY RUN расчёт, неизменность файла, отсутствие кандидатов, fail-closed ошибка повреждённого JSON и отображение вывода кнопкой на странице. Сборка Windows и установленный EXE имеют одинаковый SHA-256; установленная версия прошла `--smoke-check` (код 0) и визуальную проверку с синтетическим кандидатом. Все записи синтетические; сетевые запросы к поставщикам и операции закупки не выполнялись. Процесс приложения и loopback-порт остановлены после проверки.

## Центр состояния: резервные копии и восстановление обновления — 2026-12-07

```powershell
py -3.12 -m pytest -q tests/test_dashboard_local.py tests/test_local_system_status.py tests/test_dashboard_browser.py::test_demo_dashboard_renders_and_adapts_to_mobile tests/test_dashboard_demo.py
py -3.12 -m pytest -q
```

Профиль — **24 passed**; полная регрессия — **2923 passed, 12 skipped**. Проверяются синтетические статусы демо, отображение компонентов в UI, local marker из `CARDBOT_UPDATE_RECOVERY_MARKER`, отсутствие marker path/content в `/api/status` и неизменность файла после чтения. Helper использует только `lstat`; backup архивы не открываются, update availability не проверяется. Бот, ASF, updater, внешние сервисы и торговые операции не запускаются.

## Черновик ответа покупателю в Dashboard — 2026-12-07

```powershell
py -3.12 -m pytest -q tests/test_dashboard_demo.py::test_demo_faq_preview_returns_catalog_answer_and_never_claims_to_send_it tests/test_dashboard_demo.py::test_demo_faq_preview_routes_stock_question_to_operator_without_claiming_availability tests/test_dashboard_demo.py::test_demo_faq_preview_requires_auth_and_rejects_unknown_product tests/test_dashboard_demo.py::test_demo_faq_preview_rejects_extra_fields_and_query_without_echoing_data tests/test_dashboard_browser.py::test_catalog_faq_preview_shows_only_local_draft_and_operator_handoff
py -3.12 -m pytest -q tests/test_dashboard_local.py::test_local_dashboard_reads_catalog_and_finance_without_starting_bot
```

Профили дали **5 passed** и **1 passed**; расширенный Dashboard/FAQ профиль — **187 passed**; полная Python 3.12 регрессия — **2922 passed, 12 skipped**. Проверены точный факт о цене, запрос о наличии без раскрытия локального количества, передача неизвестного вопроса оператору, bearer auth, отказ от неизвестного товара, лишних полей и query string. Chromium подтвердил, что UI показывает текст через безопасный DOM, использует только POST preview и не вызывает endpoint сообщений. Local read-only тест сверяет SHA-256 каталога до и после. Внешняя AI-модель и площадки не подключаются.

## Read-only автоматизация Dashboard — 2026-12-07

- `py -3.12 -m pytest -q tests/test_dashboard_browser.py` — **28 passed**.
- `py -3.12 -m pytest -q` — **2912 passed, 12 skipped**.
- Проверены demo/local read-only страницы, прямой `#раздел-автоматизация`, неполная схема настроек, обе темы, отсутствие кнопок автоматизации и горизонтального переполнения на 1920×1080/2560×1440.
- Скриншот синтетического демо: `artifacts/dashboard-preview/dashboard-automation.png`.
- `scripts/build_windows_app.ps1` и `scripts/install_windows_app.ps1` завершились успешно после merge PR #445; build и installed EXE `--smoke-check` — код 0, SHA-256 совпадает (`1E99DD6578DA3E21790DB4D89BAFD837F096FFBD74199E6F489A2E40BA3FB2EE`). Ярлык рабочего стола проверен, аргументы пустые.
- Live-площадки, ASF, Telegram-бот, цены, лоты, выдача и планировщик не запускались.

## Выбор ASF IPC для профиля Dashboard — 2026-12-07

CI-инцидент Windows build: журналы отменённого job показали успешный PyInstaller build в 00:22:33 UTC и оставшийся активным `SteamCartManager.exe` после запуска `--smoke-check`. `dashboard_demo` и `dashboard_local` импортировались ещё до обработки аргументов, оставляя runtime активным в headless runner. Эти импорты перенесены внутрь соответствующих функций; smoke теперь не загружает Dashboard или GUI backend. PowerShell smoke имеет предел 60 секунд. `tests/test_desktop_app.py` — **7 passed**; полная регрессия после изменения — **2910 passed, 12 skipped**. Повторный локальный build и установленный EXE smoke-check прошли, SHA-256 обоих EXE совпал.

Проверка review-fix: целевой набор ASF/Dashboard/Steam — **54 passed**. Полная регрессия — **2909 passed, 12 skipped** за 152,99 с. Включены сценарии неполной профильной настройки (профиль остаётся доступен, область помечена `not-configured`), отдельной профильной маршрутизации только в Dashboard и неизменности legacy IPC для Telegram. Для текущей рабочей копии запускать команды с корнем репозитория в `PYTHONPATH`, если используемый `pytest` launcher его не добавил.

```powershell
$env:PYTHONPATH = (Get-Location).Path
pytest -q tests/test_asf_dashboard_profiles.py tests/test_dashboard_local.py tests/test_steam_asf.py tests/test_steam_asf_identity.py
```

Первоначальный профиль — **95 passed**; после исправления review-fix полный набор — **2909 passed, 12 skipped** за 152,99 с. Проверяются два независимых URL и Authentication headers, legacy fallback, fail-closed для частичной/неоднозначной настройки и удалённого HTTP, отсутствие пароля в `repr`/ошибках/API, read-only wrapper-маршрут (включая пробелы в имени), сохранение legacy маршрута Telegram, отображение только типа источника в таблице Steam-профилей и включение модуля в updater manifest. Windows demo пересобрана, установлена и прошла оба smoke-check (код 0); build и installed EXE совпадают по SHA-256 `041EDBD44BC234BA8292495D736264C7B3CC202258E067BA6B8B22748F5CD23E`. Все endpoints и пароли синтетические; реальный ASF IPC, бот, Steam и торговые действия не запускались.

## KPI заказов ядра на главной Dashboard — 2026-12-07

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_demo_home_overview_uses_confirmed_data_and_shows_weekly_trend
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Chromium-профиль: **26 passed**; полный набор Python 3.12: **2896 passed, 12 skipped**. Браузерный сценарий проверяет значения трёх новых карточек и моделирует недоступность `/api/orders/summary`: все значения становятся «Неизвестно», интерфейс поясняет, что это не ноль. Приложение собрано PyInstaller, установленный EXE и build output имеют одинаковый SHA-256 `58457C01081C58F8BF3CBBBE34B0A48ACBFE3B073F8E05A3104CA11D83BDADDF`; оба smoke-check завершились кодом 0. Установленное окно кратко открывалось для визуальной проверки и затем было закрыто. Все тесты используют изолированный demo; live-площадки, бот, ASF, credentials и торговые действия не запускались. Снимок главной страницы: `artifacts/dashboard-preview/dashboard-core-order-kpis.png`. PR #442 и post-merge Python checks/CodeQL на `main` прошли.

## Палитра тем Web Dashboard — 2026-12-07

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_dashboard_colors_follow_selected_theme
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Точечная проверка — **1 passed**; браузерный профиль — **24 passed**; полный набор — **2885 passed, 3 skipped** за 204,28 с. Тест проверяет через Chromium вычисленные цвета подписи, рамки и placeholder поля, заголовка таблицы, поверхности и подписей финансовой диаграммы, осей, фоновых полос и рядов прибыли/убытка при обеих темах. Снимки `dashboard-theme-dark.png` и `dashboard-theme-light.png` сохранены в `%LOCALAPPDATA%\Temp\pytest-of-Koka7\pytest-3166\test_dashboard_colors_follow_s0` и визуально просмотрены. Windows-сборка и установленный EXE прошли `--smoke-check` (код 0), SHA-256 совпадает. Запуск теста использует изолированный demo и синтетические данные; бот, ASF, рабочие данные и торговые API не запускаются.

## Сворачиваемые группы меню Web Dashboard — 2026-12-07

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Chromium-профиль: **23 passed**; полный набор: **2884 passed, 3 skipped**. Проверяются клавиатурное сворачивание групп, `aria-expanded`, сохранение предпочтения, автоматическое раскрытие группы глубокой ссылки, свёрнутая боковая панель и переход между desktop и mobile. На мобильном экране активная ссылка должна целиком оставаться в видимой области и не попадать под стрелку прокрутки; горизонтального переполнения документа нет. Используется только изолированный demo-сервер и синтетические данные, бот, ASF, рабочие данные и внешние торговые API не запускаются.

## Локальная read-only сводка очереди Playerok — 2026-12-06

```powershell
py -3.12 -m pytest -q tests/test_dashboard_local.py tests/test_sqlite_trading_read_model.py tests/test_system_status.py tests/test_web_dashboard_status.py tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Профиль Dashboard/read-model/API/Chromium: **169 passed**. Полный набор: **2872 passed, 3 skipped**. Проверяется агрегирование Playerok из существующей SQLite без ID событий и заказов в ответе, неизменность файла БД после чтения, отсутствие создания отсутствующей БД и совместимость состояния системы/API. Вызовы площадок, worker, бот, ASF и выдача не используются.

## Ручная проверка привязки SteamID64 к ASF

```powershell
py -3.12 -m pytest -q tests/test_steam_asf_identity.py tests/test_dashboard_local.py::test_local_dashboard_checks_asf_identity_only_after_manual_request tests/test_dashboard_browser.py::test_steam_identity_check_is_explicit_and_never_exposes_remote_account_id
```

Проверяются ASF V7 GET `/Api/Bot/{botNames}`, IPC Authentication, отсутствие redirect, совпадение только подключённого бота, offline/mismatch/невалидные ответы, отказ от traversal и вывод без ASF SteamID64. Local provider вызывается только авторизованным явным запросом; Chromium проверяет отсутствие запроса до нажатия и синтетическую маркировку demo. Реальные ASF IPC, Steam, бот и торговые действия не используются.

## Верхняя панель Web Dashboard — 2026-12-06

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py
```

Результат: **21 passed**. Chromium проверяет название и версию, состояние снимка после demo-загрузки, безопасный список уведомлений из предупреждений снимка, свёрнутое локальное поле доступа и его раскрытие. Первая клавиша Tab фокусирует ссылку «К содержимому», ссылка входит в область экрана на desktop и mobile, Enter переводит фокус к `main`. В mobile-профиле стрелка у края меню показывается только пока последняя ссылка скрыта справа; восстановление выбранного раздела прокручивает меню по горизонтали к активной ссылке, не сдвигая страницу по вертикали. Регрессия минимального размера окна проверяет отсутствие горизонтального переполнения и минимальную ширину карточек сервисов при ширине 960, 1150, 1280, 1350, 1366 и 1440 px. Отдельный сценарий открывает все 16 ссылок навигации при 1920×1080 и 2560×1440, проверяет активный раздел и отсутствие горизонтального переполнения документа; для обоих размеров сохраняется снимок главной страницы. В тот же профиль входят существующие сценарии desktop/mobile и ошибок API. Скриншоты создаются в `artifacts/dashboard-preview/` при запуске с `$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview'`. Проверка использует только синтетические данные; бот, ASF и торговые операции не запускались.

## Изолированная диагностика ASF — 2026-12-06

Дополнительные прогоны расширили проверку до набора ASFEnhance 3.0.0.4 + ASFFreeGames 1.9.0.0 + ASFAchievementManager 1.1.0.0: ASF завершилась при `InitPlugins()` с `ReflectionTypeLoadException`/`TypeLoadException`, до `RegisterBots()`. Отдельный профиль с ASFEnhance 3.0.0.4 и ASFAchievementManager 1.1.0.0 дал такую же ошибку, назвав AchievementManager. Официальный пакет ASFFreeGames 1.9.0 совпадает с установленной DLL по SHA-256; подтверждённый официальный релиз v1.11.0/V7-пакет не найден. Архив официального ASFAchievementManager 1.1.0.0 имел SHA-256 `f4a8dbd2526482df53bf2ea320de1f4023f018a06d1fe9ee5aef3ce798a0a5c9`. Всё выполнялось в новых `%TEMP%` профилях без аккаунтов и IPC; оба процесса завершились с ошибкой и не дошли до регистрации ботов.

Пробная сборка официальных исходников ASFFreeGames не дала DLL: первый restore завершился `NU1010` (`JetBrains.Annotations`); после временной правки клона компилятор надолго завис без результата, точные процессы MSBuild/Roslyn остановлены. Это незавершённая попытка, а не результат теста плагина. Производственные файлы ASF и плагины не менялись; процессы завершены. Эти проверки ручные диагностические, не pytest и не подтверждение совместимости функциональности.

Проверены копии установленного `ArchiSteamFarm.exe` в отдельном `%TEMP%` с `--path` на отдельный каталог данных, без Steam-аккаунтов и IPC, с `AutoRestart=false` и `UpdatePeriod=0`. Без DLL плагинов процесс успешно дошёл до `RegisterBots()` с ожидаемым сообщением, что ботов нет. Единственный установленный `ASFEnhance.dll` 2.3.15.2 воспроизводит `ReflectionTypeLoadException`/`TypeLoadException` в `InitPlugins()` и код завершения 1. Отдельно проверен официальный ASFEnhance 3.0.0.4: SHA-256 архива `8c128f84088cf053be744b5964fa749082eb0c25f7e69d566ae38015b209a37b`; DLL `96C3AA6EB8958AFAF766E147147F4A67DDE89E2EE924117499E701FD2DF68CB3`; лицензия AGPL-3.0. В корректном пустом профиле 3.0.0.4 успешно загрузился, ASF дошла до `RegisterBots()`, `TypeLoadException` не было; фоновый процесс остановлен через 55 секунд. Первый прогон из-за ошибки PowerShell использовал профиль Windows как `--path`; его тестовые файлы были точечно удалены, повторная проверка выполнена в уникальном `%TEMP%`, где PID завершён по таймауту. Аккаунтов, IPC, Steam-конфигов и торговых операций не было. Это ручная диагностическая проверка загрузки плагина, не pytest и не доказательство полной совместимости/работы функций. Рабочая ASF и её плагины не менялись.

На установленном ASF 7.0.1.0 в отдельном `%TEMP%` повторно проверена комбинация ASFEnhance 3.0.0.4 + FreeGamesClaimer 2.0.0.0 + ASFAchievementUnlocker 1.0.1.0 с ItemsMatcher 7.0.1.0. Профиль был без Steam-ботов и аккаунтов, с `IPC=false`, `AutoRestart=false`, обновлениями `0` и `Enabled=false` у FreeGamesClaimer. ASF дошла до `RegisterBots()`; `TypeLoadException` и ошибка версии ItemsMatcher не возникли. FreeGamesClaimer, однако, выдал `MissingMethodException` в `PluginStorage.LoadConfig()` и продолжил инициализацию с ошибкой. Процесс остановлен через 25 секунд; торговых и аккаунтных операций не было. Это подтверждает только запуск ядра с кандидатами, не рабочее состояние FreeGamesClaimer и не паритет плагинов. Установленные файлы BotForge не изменялись.

## Устаревшая причина ручной проверки у завершённого FunPay-заказа

```powershell
py -3.12 -m pytest -q tests/test_dashboard_orders.py::test_dashboard_maps_funpay_review_reason_to_safe_russian_text
```

Проверяется, что известный `manual_review_reason` показывается в состоянии проверки, но не остаётся текущей причиной после перевода того же заказа в `completed`. Тест использует только временный синтетический ledger. Профиль `tests/test_dashboard_orders.py` — **12 passed**; полная регрессия после исправления — **2764 passed, 3 skipped**. Запуск не изменяет реальные журналы, бот, ASF и внешние сервисы.

## Обзор магазина Dashboard — 2026-12-06

```powershell
py -3.12 -m pytest -q tests/test_dashboard_browser.py tests/test_dashboard_demo.py tests/test_web_dashboard_status.py tests/test_dashboard_local.py
```

Результат текущей реализации главной страницы: **97 passed**. Дополнительно `tests/test_desktop_app.py`: **5 passed**; Windows-сборка и EXE `--smoke-check` прошли. Chromium проверяет подтверждённые demo показатели, очередь ручной проверки, склад, последние заказы, desktop/mobile ширины, ошибки загрузки финансов и отсутствие вымышленной динамики. Установленный ярлык проверен на точный путь EXE и пустую строку аргументов; приложение после проверки закрыто. Остальные тесты проверяют demo/API/local snapshots. Все PR проверки для PR #395 прошли; post-merge проверки `main` выполнялись отдельно.

## Периодная финансовая сводка и динамика

```powershell
py -3.12 -m pytest -q tests/test_financial_preview.py tests/test_web_dashboard_status.py tests/test_dashboard_browser.py
```

Профиль API и браузера: **146 passed**; полный `py -3.12 -m pytest -q`: **2865 passed, 3 skipped**. Проверяются фильтры «за всё время»/7/30/90 дней, строгая валидация API параметра, UTC-границы, группировка выручки и прибыли по дате, отказ при отсутствующей/неверной/будущей дате, календарная проверка дат графика, отсутствие интерполяции пропущенных дней, русская таблица и SVG-график на главной, полноширинная desktop-карточка, отрицательная прибыль и мобильная ширина. Только синтетические записи и Chromium demo; рабочие финансовые файлы не читаются. Для периода конечной длины каждой подтверждённой записи требуется `occurred_at`; legacy записи без него доступны только в сводке «за всё время».

## Браузерная проверка Web Dashboard

GitHub Actions запускает отдельную Chromium-проверку только на изолированном демо-сервере. Тест авторизуется демонстрационным токеном, загружает синтетические заказы, каталог, склад и финансы, проверяет Desktop/Mobile ширины и отсутствие ошибок JavaScript, разделы FunPay/Playerok/Steam из единого статуса и график прибыли по площадкам. Fixture-проверки охватывают отсутствующее состояние и сводки, безопасный вывод текста, положительные/нулевые/отрицательные значения прибыли, предел в 10 площадок, пустые данные и переполнение числового диапазона. Затем сохраняются полноразмерные снимки `dashboard-desktop.png` и `dashboard-mobile.png` в artifact `dashboard-screenshots` на 14 дней. Рабочие данные, бот, ASF и внешние API не используются.

Дополнительная регрессия меню проверяет единый набор встроенных SVG-иконок, русские доступные подписи и подсказки, а также сохранение имён ссылок в свёрнутом меню. Результат профильного прогона 2026-12-06: **17 passed**; снимок свёрнутого меню — `artifacts/dashboard-preview/dashboard-navigation-collapsed.png`.

Локальный запуск на Windows при установленном Chromium:

```powershell
py -3.12 -m pip install -r requirements-lock.txt -r requirements-dashboard-browser.txt
py -3.12 -m playwright install chromium
$env:DASHBOARD_SCREENSHOT_DIR = 'dashboard-artifacts'
py -3.12 -m pytest -q tests/test_dashboard_browser.py
```

Обычный набор pytest пропускает этот тест, если необязательный Playwright не установлен. В CI отдельная job устанавливает Chromium и выполняет проверку. См. [инструкции Playwright для CI](https://playwright.dev/python/docs/ci).

## Резервный порт локальной панели

```powershell
py -3.12 -m pytest -q tests/test_run_dashboard.py tests/test_dashboard_demo.py tests/test_dashboard_local.py
```

Проверяется автоматический переход с занятого порта по умолчанию 8765 на порт, назначенный ОС, для demo и local режимов. Явно заданный пользователем порт не меняется. Серверы в тесте подменены; проверка не запускает панель в браузере и не трогает внешние службы.

## Парсер Steam Trade URL

```powershell
py -3.12 -m pytest -q tests/test_funpay_orders.py -k extract_steam_trade_url
```

Проверяются извлечение одной корректной HTTPS-ссылки и отказ от повторных или пустых `partner`/`token`, другого домена и нескольких ссылок. Проверки офлайн и не отправляют запросы в Steam.

## Marketplace ID и управляющие символы

```powershell
py -3.12 -m pytest -q tests/test_marketplace_order_adapter.py
```

Проверяются C1 `U+0085` и строковые разделители `U+2028/U+2029` в ID заказа и товара Playerok. Эти значения не должны попадать в общий контракт заказа. Профиль: **27 passed**; полная Python 3.12 регрессия: **2628 passed, 2 skipped**. Сценарии синтетические и не вызывают runtime или внешние API.

## Межпроцессный атомарный резерв SQLite

```powershell
py -3.12 -m pytest -q tests/test_sqlite_trading_store.py tests/test_exact_unit_reservations.py tests/test_local_shop.py::test_funpay_and_playerok_cannot_reserve_the_same_last_unit_concurrently
```

Fake-процессы на `multiprocessing` spawn одновременно резервируют последнюю единицу SKU и один и тот же набор из пяти точных Steam asset ID в одном SQLite-файле. Проверяется один успешный резерв, один отказ из-за недостатка и целостность после повторного открытия. Сетевой SQLite и несколько узлов не проверяются.

## Safety-переходы CAS-снимка заказа

```powershell
py -3.12 -m pytest -q tests/test_sqlite_trading_store.py
```

Проверяются переход активного заказа в ручную проверку, неопределённая выдача только из `sending`, запрет назначать `delivery_uncertain` оплаченному заказу и сохранение ревизии при отказе. Используется временная SQLite без площадок и runtime.

## Проекция конфликтующих статусов Playerok

```powershell
py -3.12 -m pytest -q tests/test_marketplace_order_adapter.py
```

Проверяются нормализация и fail-closed обработка некорректных/конфликтующих статусов без соединения с Playerok и без изменения ledger. Также проверяется отказ от surrogate U+D800–U+DFFF в ID заказа и товара до проекции.

## Контракт LittleFox `delivery_data`

```powershell
py -3.12 -m pytest -q tests/test_supplier_littlefox_contract.py tests/test_supplier_littlefox_decoder.py
```

Сверяется сохранённая публичная OpenAPI v1.2.1: `quantity` ограничено 1–100, `delivery_data` — непрозрачная строка или `null`, схема разбиения на отдельные единицы отсутствует. Decoder должен сохранять fail-closed ограничение для `quantity > 1`.

## Источник файлов Steam-сессий (изолированный fake)

```powershell
py -3.12 -m pytest -q tests/test_steam_session_file_source.py
```

Проверяются загрузка только запрошенного SteamID64, отсутствие записи при пропущенном файле, fail-closed JSON/duplicate keys, несовпадающий профиль, очистка устаревшей in-memory сессии и запрет некорректного ID. Используются временные файлы и валидатор fake; реальные cookie, Steam-сессии и сетевые запросы не используются.

## Профильный Steam Trade transport (изолированный fake)

```powershell
py -3.12 -m pytest -q tests/test_steam_profile_trade_transport.py tests/test_steam_trade_adapter.py tests/test_steam_session_registry.py
```

Проверяются привязка cookie к точному профилю, отказ при отсутствии/несовпадении профиля, проверка session ID, однократный запрос и безопасный `unknown` при таймауте. Используются только синтетические cookie и fake HTTP; runtime, живая Steam-сессия и реальные Trade Offers не вызываются.

## Сквозной fake-путь Steam профиля через торговое ядро

```powershell
py -3.12 -m pytest -q tests/test_local_shop.py::test_fake_shop_uses_reserved_account_session_and_reconciles_steam_offer_once
```

Проверяются выбор профиля с полным набором из пяти карточек, принадлежность всех зарезервированных asset ID и `steamLoginSecure` одному SteamID64, сохранение созданного fake offer в durable выдаче, ручная сверка до потребления единиц и replay после повтора события без нового POST. Тест использует временную SQLite и fake HTTP; реальные Steam/ASF, площадки и runtime не вызываются.

## Устранение повторного CI на интеграционной ветке

`py -3.12 -m pytest -q tests/test_workflow_duplicate_ci.py` проверяет, что Python, Windows/PowerShell, Playerok smoke и CodeQL jobs пропускают PR-запуск, когда head PR — сама интеграционная ветка. Push-запуски интеграции и PR-проверки feature-веток сохраняются. Локально: **2 passed**; полная Python 3.12 регрессия — **2406 passed, 2 skipped**. После merge `2a5f378` Python checks и CodeQL прошли на push, а соответствующие jobs открытого PR #132 были `skipped` (Actions `47079284461`, `47079284370`, `47079294702`, `47079294818`).

## Сверка переменной каталога данных FunPay

`py -3.12 -m pytest -q tests/test_updater_deployment_manifest.py -k funpay_connection_guide` проверяет, что инструкция называет runtime-переменную `CARDBOT_DATA_DIR` и не содержит ошибочный вариант `CARD_BOT_DATA_DIR`.

## Контракт версий GitHub Actions

`tests/test_github_action_runtime_contract.py` читает все workflow и проверяет минимальные major-версии Node.js 24: checkout v5, setup-python v6 и upload-artifact v6. Более новые major-версии разрешены; если в workflow осталась хотя бы одна версия ниже минимума, проверка падает.

## Конфликт повторного deal ID при начальной сверке Playerok

```powershell
py -3.12 -m pytest -q tests/test_playerok_monitor.py tests/test_playerok_event_adapter.py tests/test_playerok_orders.py tests/test_playerok_event_spool.py
```

Проверяются конфликт повторного `deal_id` при смене статуса, ID товара, названия лота или чата; точный повтор остаётся неполной страницей и не ослабляет проверку уникального количества против `total_count`. Начальная сверка также отклоняет ID сделки, товара и чата с управляющими символами, C1/Unicode-разделителями, непарными surrogate, внешними пробелами, URL/секретным фрагментом, чрезмерной длиной или неподдерживаемым типом до передачи callback; безопасные числовые scalar ID приводятся к строке. Профиль использует только fake-страницы и не вызывает Playerok API или listener.

## Сквозной fake-сценарий для комплекта из пяти единиц

```powershell
py -3.12 -m pytest -q tests/test_fake_supplier_shop.py tests/test_local_shop.py tests/test_sqlite_trading_store.py
```

Проверяются ожидание fake-оплаты, durable `paid` событие при пустом складе, восстановление после переоткрытия SQLite, зачисление пяти синтетических единиц через отдельный JSON decoder fake-поставщика и encrypted vault, точный пятиединичный резерв, однократная выдача, replay оплаты, целостность базы и отсутствие plaintext в базе/журнале/audit. LittleFox и его multi-unit формат этим тестом не подтверждаются. Последний прогон: **119 passed**; полная Python 3.12 регрессия — **2372 passed, 2 skipped**. PR #240 объединён в integration; его Actions и post-merge проверки прошли на Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review.

## Совмещённая регрессия Playerok и fake-магазина

После переноса сценария из зависимого PR #226 на актуальную интеграционную ветку прогнаны совместно Playerok monitor, ledger, inbox, worker, spool, SQLite и fake-магазин: **249 passed**. Полный `py -3.12 -m pytest -q`: **2247 passed, 2 skipped**. Также прошли compileall изменённых Python-модулей и целевой pyflakes; GitHub Actions для объединённого head ожидаются после push. Проверки используют fake API, временный JSON/SQLite и не выполняют внешних операций.

## Точные резервы физических единиц для составного заказа

```powershell
py -3.12 -m pytest -q tests/test_exact_unit_reservations.py tests/test_sqlite_trading_store.py tests/test_trading_core.py
```

Проверяются резервы из переменного числа единиц, атомарный отказ при конфликте, идемпотентный повтор, параллельный доступ, миграция v9→v10 и отсутствие складских ID в аудите. Текущий целевой прогон вместе с тестами поставщика: **118 passed**. Steam runtime и внешние передачи не вызываются.

Дополнительно `test_funpay_and_playerok_orders_cannot_reserve_the_same_shared_units` синхронно запускает два независимых SQLite-клиента для FunPay и Playerok. При одной физической единице только один marketplace-заказ получает резерв, второй не сохраняется; победивший заказ остаётся привязан к своей площадке.

# Тестирование Steam Cart Bot

## Общий read-only список заказов Dashboard

```powershell
py -3.12 -m pytest -q tests/test_dashboard_orders.py tests/test_dashboard_local.py tests/test_web_dashboard_status.py tests/test_dashboard_demo.py tests/test_dashboard_browser.py tests/test_sqlite_trading_read_model.py tests/test_playerok_orders.py tests/test_updater_deployment_manifest.py
```

Профиль: **172 passed**. В том числе локальный HTTP-путь проверяет слияние конфликтующего снимка и фильтрацию уже после слияния; тесты подтверждают точное регистрозависимое сопоставление площадки, отсутствие записей в JSON-журналы и приватных полей в ответе, проверяют desktop/mobile Chromium и полноту Windows updater manifest. Полная регрессия `py -3.12 -m pytest -q`: **2750 passed, 3 skipped за 164 секунды**. `compileall`, pyflakes выбранных изменённых Python-модулей и `git diff --check` прошли. Снимки браузера просмотрены вручную. Бот, ASF, внешние сервисы и торговые операции не запускались.

## Opt-in загрузка Supplier Vault

```powershell
py -3.12 -m pytest -q tests/test_supplier_vault_runtime.py tests/test_supplier_delivery_vault.py
```

Проверяются выключенное по умолчанию состояние, отсутствие чтения Credential Manager при выключении, точное значение opt-in, обязательная политика доступа и fail-closed при ошибочной конфигурации. Все ключи синтетические; Windows Credential Manager, Telegram runtime и импорт поставок тестами не запускаются.

## Runtime-реестр и фоновые статусы поставщиков

```powershell
py -3.12 -m pytest -q tests/test_supplier_registry_env.py tests/test_supplier_health_monitor.py tests/test_supplier_health_monitor_runtime.py tests/test_supplier_http_env.py tests/test_supplier_http.py tests/test_supplier_catalog_command.py tests/test_supplier_status_command.py tests/test_panel_status_commands.py tests/test_system_status.py tests/test_runtime_file_policy.py tests/test_updater_deployment_manifest.py tests/test_telegram_update_handoff.py
```

Проверяются JSON-реестр и legacy compatibility, отказ от слишком глубокой/большой конфигурации, редактирование секретов, bounded first-page GET, отказ от redirect, отключённый по умолчанию monitor, отмена ожидания lock при shutdown, применение нового интервала поставщика при изменении конфигурации, startup/shutdown без сетевых вызовов в тестах, выбор поставщика, независимые Telegram/Web статусы, runtime denylist и updater manifest.

## Последнее состояние API поставщика

```powershell
py -3.12 -m pytest -q tests/test_supplier_health.py tests/test_supplier_catalog_command.py tests/test_system_status.py tests/test_panel_status_commands.py tests/test_web_dashboard_status.py tests/test_runtime_file_policy.py tests/test_updater_deployment_manifest.py
```

Тесты проверяют безопасную схему записи, защиту от повреждённого/лишнего содержимого, свежий и устаревший результат, запись итогов read-only запроса, отсутствие сетевого вызова из панели Telegram/Web, включение кода в updater и защиту runtime-файла от Git. Секреты и реальные API не используются.

## Источник ключей Supplier Vault для Windows

```powershell
py -3.12 -m pytest -q tests/test_supplier_delivery_vault.py -k "windows_keyring or windows_credential_manager"
```

Проверяются fake backend, строгие метаданные версий, несовпадающий ID, запрет перезаписи и отказ при недоступном скрытом вводе. Тесты не обращаются к Windows Credential Manager и не используют реальные ключи. Проверка не доказывает runtime wiring, независимое резервирование или восстановление реальных credentials.

## Read-only рыночная сводка Web Dashboard

```powershell
py -3.12 -m pytest -q tests/test_market_preview.py tests/test_market_history.py tests/test_web_dashboard_status.py
```

Проверяются загрузка сохранённой истории, агрегирование и предел строк, отсутствие seller/offer ID в DTO, отказ сравнивать разные валюты, аутентификация, параметры лимита, allowlist полей, безопасный отказ provider и русский UI. Используются временные файлы и локальный HTTP-сервер; сетевой скан, реальные цены/лоты и рабочие данные не затрагиваются. Последний целевой результат: **65 passed**; полный `py -3.12 -m pytest -q`: **2454 passed, 2 skipped**. Compileall прошёл.

## Предпросмотр ценообразования DRY RUN в Web Dashboard

```powershell
py -3.12 -m pytest -q tests/test_pricing_dashboard.py tests/test_pricing_model.py tests/test_market_history.py tests/test_web_dashboard_status.py
```

Проверяются сценарии комиссий и маржи, безопасный и конкурентный режимы, предел изменения цены, отсутствие либо другая валюта локального market snapshot, границы query-параметров, Bearer auth, allowlist DTO и русский DOM-контракт. Все торговые сведения создаются во временных файлах; источники цен, лоты и постоянные параметры не изменяются. Целевой профиль — **99 passed**; полный `py -3.12 -m pytest -q`: **2474 passed, 2 skipped**. Также проверены замыкание импортов Windows updater-манифеста, compileall, целевой pyflakes и `git diff --check`.

## Сценарий ценообразования DRY RUN в Telegram

```powershell
py -3.12 -m pytest -q tests/test_pricing_scenario_command.py tests/test_admin_help.py tests/test_pricing_dashboard.py
```

Проверяются права администратора и приватный чат, русская кнопка и помощь, передача параметров в общий builder, оба режима, пределы чисел, отсутствие записи/аудита/внешних операций, безопасное HTML-форматирование и ограничение длины Telegram-сообщения. Используются только фиктивный каталог и подменённый локальный источник; реальные цены и площадки не затрагиваются.

Целевой набор команды — **11 passed**; совместный Telegram/Web/market/pricing профиль — **113 passed**; полный набор Python 3.12 — **2485 passed, 2 skipped**. `compileall` и `git diff --check` прошли. Целевой pyflakes для новых модулей и тестов чист; `bot.py` имеет два известных предупреждения в ранее существовавших участках.

## Read-only список заказов Web Dashboard

```powershell
py -3.12 -m pytest -vv tests/test_sqlite_trading_read_model.py tests/test_web_dashboard_status.py
```

Проверяются ограниченная read-only выборка снимков ядра и JSON-журналов FunPay/Playerok, объединение только по точному ID, сортировка/фильтры/лимиты, отклонение повторных JSON-ключей и ссылочных файлов, обработка отсутствующей/неподдерживаемой БД, Bearer auth, валидация query-параметров и безопасный ответ при ошибке provider. Отдельно проверяется, что несогласованные статусы требуют ручной проверки, а buyer/chat, listing title, резерв, asset ID и trade URL не попадают в API. Хеши JSON-файлов до/после совпадают. UI-контракт проверяет русскоязычную таблицу и вставку значений через текстовые DOM API. Используются временные файлы и локальный HTTP-сервер; внешние площадки и runtime не вызываются.

Последний целевой результат: **33 passed**. Полный `py -3.12 -m pytest -q`: **2427 passed, 2 skipped**. `compileall`, целевой pyflakes и `git diff --check` прошли.

## Локальный статус резервной копии и отката обновления

```powershell
py -3.12 -m pytest -q tests/test_local_system_status.py tests/test_system_status.py tests/test_panel_status_commands.py tests/test_web_dashboard_status.py
```

Проверяются неизвестное состояние без настройки, поиск последнего `.scbkp` без чтения содержимого и раскрытия имён/путей, маркер ручного восстановления, а также передача безопасных подробностей в Telegram и Web. Используются временные каталоги и файлы; сеть и рабочие данные не затрагиваются.

Профиль статуса и updater: **117 passed**. Полный `py -3.12 -m pytest -q`: **2401 passed, 2 skipped**.

## Восстановление SQLite Plugin SDK из зашифрованной копии

```powershell
py -3.12 -m pytest -q tests/test_runtime_backup.py::test_plugin_manager_state_survives_encrypted_backup_restore
```

Проверяется offline round-trip синтетической базы менеджера модулей: сохранение состояния установки, BLOB-пакета, SHA-256-проверки при повторном открытии и аудита. Отдельная регрессия выполняет более 1000 действий и проверяет, что в таблице остаются только 1000 последних записей. База и архив создаются во временной директории; тест не обращается к runtime `C:\CardBot` и не запускает код расширения.

Профиль `py -3.12 -m pytest -q tests/test_runtime_backup.py`: **20 passed**.

## Read-only финансовые сводки по товарам и площадкам

```powershell
py -3.12 -m pytest -q tests/test_financial_analytics.py tests/test_financial_preview.py tests/test_financial_preview_command.py
```

Проверяются агрегирование подтверждённых сумм по товару, площадке и поставщику, безопасная обработка подписей, ограниченное число строк и размер Telegram-сообщения, а также существующая административная команда. Проверки используют синтетические записи и не меняют цены, заказы, финансовые данные или внешние площадки.

Последний целевой результат: **32 passed**. Полный `py -3.12 -m pytest -q`: **2395 passed, 2 skipped**.

## Авторизованная ручная сверка неопределённой выдачи

```powershell
py -3.12 -m pytest -q tests/test_manual_delivery_reconciliation.py tests/test_sqlite_trading_store.py
```

Проверяются разрешённый и посторонний оператор, отказ при некорректном ID, неизвестной категории или сбое checker, запись actor ID и фиксированной категории в audit JSON без внешней ссылки, а также сохранение резерва при подтверждённом отказе. Используются только временная SQLite и synthetic данные. Фасад не соединён с Telegram/runtime и не обращается к Steam, ASF или площадкам; категория аудита отмечает вид ручной проверки, но не доказывает её достоверность.

## Ручная сверка неопределённой выдачи

```powershell
py -3.12 -m pytest -q tests/test_sqlite_trading_store.py -k "manual_external_reconciliation"
py -3.12 -m pytest -q tests/test_exact_unit_reservations.py -k "confirmed_exact_delivery"
```

Проверяются переход только из `unknown`, exact provider/reference match, идемпотентный повтор, атомарное потребление комплекта из пяти физических карточек, сохранение блокировки после подтверждённого отказа и rollback при рассогласованном складе. Используются synthetic IDs и временная SQLite; Steam/ASF не вызываются.

## Durable внешняя ссылка попытки выдачи

```powershell
py -3.12 -m pytest -q tests/test_sqlite_trading_store.py -k "external_delivery_reference or v10_delivery_attempt"
```

Проверяются миграция v10→v11 с сохранением intent, идемпотентная привязка, конфликт замены/дублирования, запрет привязки к завершённой ошибкой выдаче, поиск после перезапуска и сохранение ссылки при `sending → unknown`. Используются синтетические ID и временная SQLite; Steam/ASF и внешние вызовы не запускаются.

## Явная карта Steam unit ID к товару каталога

```powershell
py -3.12 -m pytest -q tests/test_steam_product_mapping.py tests/test_steam_account_routing.py::test_updater_deploys_steam_account_routing_gate
```

Проверяются пустое состояние при отсутствии файла, точные канонические unit ID, принадлежность product ID каталогу, запрет дублирующихся ключей, ограничение размера, неизменяемость результата и включение модуля в Windows updater. Файл карты не читается из рабочего `C:\CardBot`; используются только временные fixture.

## Отказ stale экземпляра SQLite

`tests/test_sqlite_trading_store.py::test_stale_store_instance_refuses_transactions_after_schema_version_changes` меняет `user_version` после создания store и проверяет, что прежний экземпляр отказывается от записи без изменения склада. Это покрывает транзакционный guard; тест не заменяет требование остановить старые процессы перед миграцией.

## Устойчивость уведомлений Playerok

```powershell
py -3.12 -m pytest -q tests/test_playerok_event_adapter.py tests/test_playerok_orders.py tests/test_playerok_inbox_consumer.py tests/test_playerok_monitor.py
```

Профиль проверяет Playerok ledger, повторные события, восстановление после перезапуска, сохранение события при отказе Telegram, отдельный durable event spool до callback, восстановление sidecar до запроса профиля Playerok, write-ahead outbox-маркер, восстановление при ошибках enqueue/очистки, защиту маркера от более нового callback и дедупликацию по статусу, listing ID и количеству. Нормализатор callback отклоняет C1 controls, Unicode-разделители U+2028/U+2029 и непарные surrogate U+D800–U+DFFF в `deal_id` и `item_id` до сохранения и UTF-8-хеширования. Начальная синхронизация останавливается на конфликтующем снимке одного `deal_id`, но продолжает обход после его точного повтора без повторного callback; итог уникальных ID всё равно сверяется с `total_count`. Цикл уже использованных pagination cursors (A → B → A) останавливается как `IncompletePagination`, не ожидая лимита страниц. Consumer проверяет, что устаревший claim не может записать CAS snapshot после истечения аренды, а событие затем успешно повторяется новым claim. Spool проверяется на allowlist полей, redaction содержимого, идемпотентность, подтверждение и сохранение при обновлении legacy-ledger; отдельный тест проверяет его зашифрованное резервирование/восстановление. Сквозной сценарий использует временный JSON ledger, временную SQLite и синтетическую сделку; marketplace и выдача не вызываются.

## Привязка ASF-профиля к Steam web-сессии

```powershell
py -3.12 -m pytest -q tests/test_steam_accounts.py tests/test_steam_session_validation.py tests/test_funpay_orders.py tests/test_steam_trade_adapter.py
```

Проверяются совпадение SteamID выбранного ASF-бота с настроенным `STEAM_ID`, отказ при несовпадении до сессии/POST, выбор привязанного бота для Steam Guard и подтверждения. Только synthetic данные и mocks; реальные Steam/ASF не вызываются. Текущий результат: **372 passed**.

## Account-scoped Steam assets и резерв ядра

```powershell
py -3.12 -m pytest -q tests/test_steam_inventory_reservation_adapter.py tests/test_exact_unit_reservations.py tests/test_steam_asset_identity.py
```

Проверяются атомарное точное резервирование выбранных asset ID, одинаковые Steam asset ID разных аккаунтов и отказ преобразования резерва для чужого SteamID64/legacy ID. Тесты работают на временной SQLite и не вызывают Steam/ASF. Текущий результат: **33 passed**.

## Таймаут fake-адаптера выдачи после durable intent

```powershell
py -3.12 -m pytest -q tests/test_local_shop.py tests/test_fake_supplier_shop.py
```

Сценарий проверяет восстановление после исключения адаптера до фиксации результата: перезапуск переводит незавершённую попытку в неопределённое состояние, удерживает товар в ручной проверке и не повторяет внешний вызов. Используются только временная SQLite и fake-адаптер.

## Сравнение и рекомендации поставщиков в DRY RUN

```powershell
py -3.12 -m pytest -q tests/test_supplier_model.py tests/test_supplier_preview.py
```

Проверяются расчёт Pareto-вариантов, исключение неизвестного остатка, явное подтверждение `available=null` и отсутствие закупки/оплаты/изменения склада.

## Локальный Web Dashboard и сравнение поставщиков

```powershell
py -3.12 -m pytest -q tests/test_web_dashboard_status.py
```

Профиль проверяет локальную привязку, токен, отсутствие токена в URL, read-only HTTP методы, безопасный статус модулей и поставщиков, generic errors и plain-text вывод сравнения. Используются только тестовые callbacks; реальные каталоги/поставщики не вызываются. Текущий результат: **14 passed**; полный regression Python 3.12: **2 093 passed, 2 skipped**. GitHub Actions для среза с новым endpoint ещё не запускались.

## Read-only сверка legacy-склада с SQLite-копией

```powershell
py -3.12 -m pytest -q tests/test_legacy_migration_audit.py
```

Профиль проверяет явный asset→unit mapping, совпадение FunPay order ID и резервов, состояния available/reserved/consumed, отказ при WAL/SHM, пропущенных или конфликтных связях, приватность агрегированного отчёта и неизменность всех источников. Используется только временная SQLite; preflight всегда запрещает импорт.

## Зашифрованный онлайн-снимок SQLite

```powershell
py -3.12 -m pytest -q tests/test_runtime_backup.py
```

Профиль проверяет согласованность снимка с активным WAL, проверку и восстановление архива на временной базе, сохранность резерва и свободного остатка, а также запрет CLI без явного подтверждения. Сетевые сервисы и рабочая база не используются.

## Политика чувствительных прав плагинов

```powershell
py -3.12 -m pytest -q tests/test_plugin_registry.py tests/test_plugin_preview.py
```

Проверяется отклонение секретов и записывающих полномочий в обычном режиме и при попытке добавить их в allowlist. Исполняемый код плагинов тестами не запускается.
Отдельно проверяется, что изменение исходного изменяемого множества после создания реестра не расширяет сохранённый allowlist.

## Проверка внешнего keyring для восстановления vault

```powershell
py -3.12 -m pytest -q tests/test_supplier_delivery_vault.py tests/test_supplier_keyring_backup.py tests/test_supplier_vault_backup_verify.py
```

Тесты проверяют безопасное перечисление отсутствующих версий key ID после backup и ротации, отсутствие расшифрования при нехватке ключа и пустое хранилище. Сквозной сценарий создаёт партии под исторической и текущей версиями, шифрует внешний keyring в архив, восстанавливает обе версии через fake Credential Manager, загружает восстановленный keyring и проверяет восстановленную копию SQLite по AEAD/HMAC и `integrity_check`. Отдельные регрессии блокируют отсутствующую историческую версию, неверный ключ и повреждённый ciphertext. Используются только временная SQLite, fake backend и синтетические материалы; системный Credential Manager, реальные ключи и production база не читаются.

## Сравнение поставщиков с явным валютным курсом

```powershell
py -3.12 -m pytest -q tests/test_supplier_model.py tests/test_supplier_preview.py
```

Профиль проверяет пересчёт себестоимости в валюту продажи по указанному оператором курсу, его отображение, влияние на Pareto-доминирование и отказ при отсутствующем/некорректном курсе. Сеть и закупки не используются. Текущий результат: **107 passed**; полный набор Python 3.12: **2 091 passed, 2 skipped**. Для кода `c4bc5a3` GitHub Actions прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review.

Профиль также включает regression, который передаёт уникальный синтетический код через исключение декодера и проверяет, что код не попадает в безопасную ошибку, `repr`, тестовые логи или SQLite.

## GitHub Security CI — 2026-12-01

Для PR #161 фактически прошли проверки CodeQL / Python и Dependency Review. После слияния в интеграционную ветку коммита `1764fa5` успешны runs `46659610682`, `46659610900`, `46659622724`, `46659622850` и `46659622881`: Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и проверка изменений зависимостей. Это CI-проверки интеграционной ветки; они не означают, что изменения включены в `main` или что расписания уже работают на default branch.

Защита `main` требует PR, эти шесть контекстов (`tests (3.11)`, `tests (3.12)`, `powershell-syntax`, `playerok-sdk-smoke`, `CodeQL / Python`, `Проверить изменения зависимостей`) и актуальную ветку. Одобрение reviewer не требуется (порог 0). На актуальном интеграционном SHA `496ad49` PR #132 все эти проверки прошли; PR остаётся Draft, поэтому его готовность к слиянию не заявляется. Post-merge проверки PR #168 для SHA `496ad49` прошли в runs `46672025767`, `46672048842`, `46672024966`, `46672048868` и `46672048838`.

Повторный локальный прогон только из-за документационной фиксации не требуется. Для соответствующего CI используются workflow `.github/workflows/codeql.yml` и `.github/workflows/dependency-review.yml`.

## Поставщики и каталог

Конкурентное списание последней единицы в локальном поставщике проверяется без сети и реальных закупок:

```powershell
py -3.12 -m pytest -q tests/test_fake_supplier.py tests/test_fake_supplier_shop.py
```

Тест расширяет участок между чтением доступного остатка и фиксацией заказа, чтобы проверить отсутствие перепродажи при двух параллельных заявках.

Подтверждённый узкий decoder LittleFox проверяется на точное сохранение строки, привязку к product ID, отклонение quantity > 1 и зашифрованный round trip через vault:

```powershell
py -3.12 -m pytest -q tests/test_supplier_littlefox_decoder.py
```

Профиль decoder/vault/import/purchase/HTTP fake: 71 passed. Полная регрессия Python 3.12 после изменения: 2 016 passed, 2 skipped.

Профиль поставщиков и каталога, включая нормализацию оптовых ступеней LittleFox:

```powershell
py -3.12 -m pytest -q tests/test_supplier_model.py tests/test_supplier_http.py tests/test_supplier_preview.py tests/test_supplier_catalog_command.py tests/test_supplier_catalog_menu.py tests/test_supplier_purchase.py tests/test_supplier_purchase_journal.py tests/test_supplier_http_env.py tests/test_fake_supplier.py tests/test_purchase_preview.py tests/test_purchase_preview_text.py tests/test_supplier_status.py tests/test_supplier_status_command.py
```

Результат 2026-12-01: 264 passed; полный набор Python 3.12: 1 908 passed, 2 skipped. Compileall, pyflakes затронутых Python-файлов и `git diff --check` прошли.

## Локальный запуск

Используйте Python из локального окружения проекта:

```powershell
.venv312\Scripts\python.exe -m pytest -q
.venv312\Scripts\python.exe -m pyflakes $(git ls-files "*.py")
.venv312\Scripts\python.exe -m compileall -q .
git diff --check
```

Строгая сверка Steam offer проверяет независимого получателя, точное число зарезервированных asset ID и уникальность привязки `steam_trade_offer_id` к одной записи заказа:

```powershell
py -3.12 -m pytest -q tests/test_steam_offer_service.py tests/test_steam_offer_status.py
```

Повторный `offer_id` в двух заказах считается неоднозначным и не подтверждает завершение ни одного из них. Идентичные строки `accepted` для одного offer сворачиваются, а конфликт получателя/числа активов между строками блокирует подтверждение.

`tests/test_steam_session_validation.py` проверяет, что session cookie другого Steam-профиля отклоняется до сетевого GET, что новые auth-ответы с несовпадающим Steam ID блокируются до ASF/финализации и что эквивалентные форматы ID одного профиля совпадают. Используются только fake HTTP-ответы:

```powershell
py -3.12 -m pytest -q tests/test_steam_session_validation.py tests/test_steam_web_session_finalization.py
```

HTTP-граница Steam Trade проверяется локальным fake callable: фиксированный endpoint, форма запроса и отсутствие повтора после timeout. Fake не обращается к Steam и не использует настоящую сессию:

```powershell
py -3.12 -m pytest -q tests/test_steam_trade_transport.py tests/test_funpay_orders.py
```

Поток Bot → Steam adapter → HTTP transport и fail-closed обработка тела ответа проверяются fake transport-ом; тест также подтверждает deployment manifest для нового модуля:

```powershell
py -3.12 -m pytest -q tests/test_steam_trade_adapter.py tests/test_steam_trade_response.py tests/test_steam_trade_transport.py tests/test_updater_deployment_manifest.py
```

Проверка 2026-12-02 после добавления adapter: расширенный Steam/FunPay и deployment профиль — **381 passed**; полная регрессия `py -3.12 -m pytest -q` — **2 087 passed, 2 skipped**. `py_compile`, pyflakes новых Steam-модулей, `pwsh -NoLogo -NoProfile -File tests/test_update_bot_integrity.ps1` и `git diff --check` прошли. В тестах используется только fake transport. GitHub Actions PR #199 прошли на Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review (runs `46829116860`, `46829116787`, `46829117006`).

Классификатор ответа Trade Offer проверяется без сети на явные отказы, HTTP-конфликты/тайм-ауты, повреждённый JSON, неизвестный формат и корректный offer ID:

```powershell
py -3.12 -m pytest -q tests/test_steam_trade_response.py tests/test_steam_trade_transport.py
```

Для проверки изолированного торгового ядра:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_sqlite_trading_store.py tests/test_local_shop.py
```

Подтверждённый fake-ответ поставщика и импорт складских единиц проверяются отдельным набором; реальные запросы и закупки не выполняются:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_supplier_inventory.py tests/test_sqlite_trading_store.py
```

Предварительная проверка миграции использует только синтетические JSON-файлы в pytest:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_legacy_migration_audit.py
```

Контракт и durable-журнал закупки LittleFox проверяются только на поддельных ответах и временной SQLite-базе:

```powershell
.venv312\Scripts\python.exe -m pytest -q tests/test_supplier_purchase.py tests/test_supplier_purchase_journal.py tests/test_supplier_littlefox_http.py
```

Тесты проверяют безопасное тело плана, лимиты API, документированные статусы, redaction `delivery_data`, повторный ключ, конфликт параметров, конкурентную регистрацию и восстановление POST/GET после повторного открытия журнала. Fake HTTP-тесты проверяют заголовки/тело, journal-before-POST, timeout/replay, GET rate limit, ошибки с данными заказа, неверный ответ, безопасные ошибки и запрет редиректов. Запускаются только fake функции и временная SQLite; LittleFox не вызывается, реальные закупки не выполняются.

CLI принимает лишь явно заданные `--orders` и `--inventory`. Для ручного запуска используйте временные копии: `python -m scripts.audit_legacy_migration --orders <копия ledger> --inventory <копия inventory cache>`. Код завершения 0 сообщает только о возможности прочитать источники; `готово_к_импорту` остаётся `false`, потому что импорт и подтверждение товарного соответствия отсутствуют. Команда не пишет ни в источники, ни в SQLite. Зарезервированные активы обычно исключены из кэша доступного остатка; именно их повторное присутствие в доступном кэше считается противоречием.

Флаг `--migration-map <json>` выполняет staging-репетицию на синтетических/доверенных копиях. Перед PASS временная SQLite копируется через Backup API в отдельную базу; затем проверяются integrity, внешние ключи, версия схемы и точное совпадение записей заказов, склада, резервов и связей резерва. По умолчанию обе базы удаляются после отчёта. Явный экспорт требует вместе `--staging-output <новый абсолютный .sqlite3>` и `--staging-confirmed`; публикация выполняется atomic no-overwrite hard link только после проверки восстановления. CLI отклоняет совпадение выходного пути с любым источником, а сервис блокирует существующий файл и sidecar, symlink/reparse path, относительный путь и неправильное расширение. Оба режима требуют полных явных карт, не изменяют источники и всегда возвращают `production_ready=false`. Состояния `delivered`/`completed` без явной связи со списанными единицами блокируются. Покрытие — `tests/test_legacy_migration_rehearsal.py`; совместно с preflight CLI: `py -3.12 -m pytest -q tests/test_legacy_migration_rehearsal.py tests/test_legacy_migration_audit.py`.

Тесты не обращаются к FunPay, Playerok, Steam, поставщикам или платежным системам. Сценарии используют `tests/fakes/local_shop.py`, временную SQLite-базу и тестовые события. Playerok relay и consumer проверяются fake callback → временный inbox → `SQLiteОчередьЗадач` → ledger/catalog reconciliation, включая `INITIAL_SYNC` открытых сделок, без сетевого SDK и реальных учетных данных; проверки подтверждают запись изолированного CAS snapshot и отсутствие записи operational orders/reservations/deliveries.

Recovery-маршрут Playerok проверяется в `tests/test_playerok_monitor.py`: после read-only GET и локального обновления синтетического ledger callback получает минимальное `DEAL_STATUS_CHANGED`; при отказе callback сохраняется `core_snapshot_sync_pending`, и следующий recovery повторяет relay без внешнего GET. Успешный relay очищает маркер только если platform status, listing ID и количество всё ещё совпадают; отдельный race-тест меняет listing ID во время callback и подтверждает, что outbox остаётся ожидающим до повторной доставки нового снимка. Проверки используют временный JSON ledger, fake аккаунт и callback.

Проверка `/status` фиксирует несуществование runtime-файлов через fake `os.path.isfile`, поэтому результат диагностики не зависит от оставшихся файлов в общем тестовом каталоге. Полная регрессия Python 3.12 после этой изоляции и теста гонки: 2 063 passed, 2 skipped.

Сквозной fake-тест дополнительно проводит recovered terminal-событие через нормализатор, временный SQLite inbox и `PlayerokInboxConsumer`, затем проверяет CAS snapshot состояния `completed`, пустой inbox и отсутствие operational заказа/резерва.

Профиль поставщика проверяет encrypted facade, LittleFox decoder, vault, повторный импорт, отказ открытого SQLite API, восстановление ключей, одноразовую авторизацию выдачи, повреждение ciphertext и отсутствие plaintext в БД/аудите. Импорт использует fake material и временную SQLite; production supplier не вызывается.

Профиль Playerok event relay, read-only consumer и legacy ledger:

```powershell
py -3.12 -m pytest -q tests/test_playerok_event_adapter.py tests/test_playerok_inbox_consumer.py tests/test_playerok_monitor.py tests/test_playerok_orders.py tests/test_catalog_command.py
```

Фоновый Playerok inbox worker проверяется командой `py -3.12 -m pytest -q tests/test_playerok_inbox_worker.py`: тесты используют fake stop event/thread и проверяют продолжение после временной ошибки, остановку без busy loop, валидацию размера пакета/интервала, условный запуск только при конфигурации или существующей БД, единственный daemon-поток, безопасный отказ при ошибке старта и lifecycle shutdown с ограниченным join. Ни SDK, ни runtime-БД, ни внешние торговые API не запускаются.

## Защищённое содержимое поставок

`tests/test_supplier_delivery_vault.py` использует только fake JSON decoder и фиктивные секреты. Проверяются точное число единиц, атомарность, случайные opaque UUID, отсутствие plaintext в SQLite, идемпотентность и конкурентный импорт, отказ при потере ключа/повреждении ciphertext/неавторизованном или неактивном чтении, одноразовое раскрытие при повторных callers, журнал доступа без материала, восстановление после открытия новой SQLite-сессии и backup, ротация ключа с сохранением ID и целостность партии. Реальные HTTP-поставщики, runtime keyring и выдача не вызываются.

`tests/test_legacy_supplier_import_audit.py` проверяет read-only aggregate preflight для зашифрованных и legacy schema v7 поставок, отказ на повреждённом snapshot и CLI-вывод без supplier/order/unit ID, пути или секрета. Запуск: `py -3.12 -m pytest -q tests/test_legacy_supplier_import_audit.py`.

Отдельный сценарий `test_restored_backup_uses_environment_keyring_and_requires_retained_old_key` загружает фиктивный keyring тем же явным env-loader, делает SQLite backup и восстанавливает материал, зашифрованный прошлой версией ключа. Вариант без старого ключа обязан отказать; рабочие данные и системное окружение не меняются.

```powershell
py -3.12 -m pytest -q tests/test_supplier_delivery_vault.py tests/test_supplier_inventory.py tests/test_sqlite_trading_store.py
```

Playerok dashboard проверяется с синтетическим корректным ledger и failed initial sync: экран должен отобразить заказы без исключения и сообщить, что listener остановлен. Реальные события и SDK не запускаются.

## Сценарии fake-магазина

`tests/test_local_shop.py::test_delivery_transport_crash_is_recovered_without_a_second_attempt` проверяет сбой fake-адаптера после фиксации intent выдачи, но до сохранения результата. После повторного открытия SQLite истёкшие выдача и событие восстанавливаются, заказ остаётся `delivery_uncertain`, единицы заблокированы в `manual_review`, а replay не вызывает адаптер второй раз. Запуск профиля fake-магазина и SQLite: `py -3.12 -m pytest -q tests/test_local_shop.py tests/test_sqlite_trading_store.py`.

Синтетический поставщик и локальный тестовый поток в `tests/fakes/supplier.py` имитируют нормализованный каталог, принятие заказа, GET по ID, точную идемпотентность, отказ API до принятия и потерю ответа после принятия. Поток регистрирует план в отдельном временном SQLite-журнале и восстанавливает его через POST с теми же параметрами либо GET по сохранённому ID. `ЛокальнаяИнтеграцияПоставщика` требует внешний vault и decoder конкретной схемы; после `delivered` она шифрует поставку и добавляет opaque единицы в изолированный общий склад. Сквозные тесты переживают restart и неопределённый исход после commit, не дублируют партию и передают fake-содержимое адаптеру только через активный intent и авторизованный аудитируемый доступ. Отдельная synthetic JSON-array фикстура проходит `processing → delivered` с GET-восстановлением и проверяет quantity=2; она не описывает LittleFox или live API. Профиль:

```powershell
py -3.12 -m pytest -q tests/test_fake_supplier_shop.py tests/test_supplier_littlefox_decoder.py tests/test_supplier_delivery_vault.py tests/test_sqlite_trading_store.py
```

На 2026-12-02: 93 passed. Используются только временная SQLite и фиктивные данные; сеть, runtime, финансовые операции и реальные закупки/выдачи не запускаются.

После изменения полный набор Python 3.12: 2 030 passed, 2 skipped; целевые `compileall`, `pyflakes` и `git diff --check` прошли. GitHub Actions предыдущего коммита прошли; актуальный коммит ожидает запуска проверок.

- Повтор оплаченного события не создаёт повторную выдачу.
- Два конкурентных fake-заказа FunPay и Playerok на последнюю единицу общего SKU дают не более одного резерва/вызова fake-выдачи; второе событие откладывается, а SQLite integrity check остаётся успешным.

Read-only FunPay ping покрыт тестами без обращения к сети: успешный ответ обновляет только состояние в памяти; timeout, HTTP-ошибка или повреждённый ответ сбрасывают отметку свежести предыдущего успешного соединения. Запись настроек и запросы поднятия лотов для `raise_lots=False` запрещены.

- Повтор оплаченного события не создаёт повторную выдачу.
- Событие `payment_pending` подтверждает только ожидание оплаты: operational-заказ, резерв и выдача не создаются; отдельное согласованное `paid` событие продолжает обработку.
- Противоречивое `payment_pending` для уже оплаченного состояния отправляется в ручную проверку. Позднее ожидание оплаты после сохранения operational-заказа тоже требует ручной проверки.
- События `cancelled` и `refunded` освобождают резерв только при совпадении типа события с состоянием снимка заказа; противоречивый снимок требует ручной проверки, не возвращая товар на свободный склад.
- `paid` не запускает выдачу для противоречивого снимка, даже если резерв уже существует; заранее поставленные в очередь `payment_pending` и `paid` используют собственные снимки по ID события.
- Потеря срока lease не подтверждается как успешная обработка: fake-магазин возвращает отдельный результат для утерянной аренды.
- Отмена до резерва не меняет склад; подтверждённая отмена до intent освобождает резерв.
- Позднее событие оплаты после отмены блокируется.
- Отмена после intent выдачи не освобождает товар.
- Недостаток товара не оставляет частичную запись заказа; событие можно безопасно повторить после пополнения тестовой базы.
- Таймаут опроса площадки не изменяет заказ или склад.
- Неизвестный результат и перезапуск не приводят к повторному вызову адаптера.
- Исключение fake-адаптера после начала выдачи: после повторного открытия SQLite прерванная выдача и резерв переходят в ручную проверку, а replay события не запускает адаптер повторно.
- Потеря ACK после сохранённого успешного результата выдачи: после lease recovery и replay сохранённый intent не вызывает fake-адаптер второй раз.
- Миграции SQLite v1→v2→v3→v4→v5→v6→v7→v8→v9→v10 сохраняют заказы, резервы, обычный импорт поставок и остатки; v5→v6 делает прежние pending receipts доступными немедленно; v7→v8 создаёт таблицу ciphertext без изменения прежних единиц; v8→v9 добавляет журнал квитанций обычного поступления; v9→v10 добавляет физическое количество единиц в резерве.
- Durable inbox дедуплицирует точный повтор, отклоняет повтор с изменившимися нормализованными данными и атомарно выдаёт FIFO batch одному consumer.
- Processing-события возвращаются в очередь после restart только по истёкшему lease. Тестовый clock подтверждает, что действующая аренда переживает recovery, продление меняет deadline, а просроченный token не может ACK/defer/manual-review после reclaim. Недостаток локального товара откладывает событие, а неподдерживаемые/противоречивые события попадают в ручную проверку.
- `SQLiteОчередьЗадач` сохраняет задачу и расписание повтора после повторного открытия SQLite, дедуплицирует точную повторную постановку, поддерживает claim/ack/defer/manual-review/recovery, экспоненциальный backoff с верхним пределом и отказывает до срока следующей попытки; устаревший fencing token отклоняется. Очередь не исполняет задачу и не хранит произвольный payload.
- Если сбой произошёл после записи заказа/резерва, но до intent выдачи, повторная обработка восстановленного event использует сохранённый заказ и создаёт только один intent.
- Если выдача и её результат сохранены, но процесс падает до ACK inbox receipt, восстановленное событие с тем же idempotency key завершает receipt как точный повтор без второго вызова адаптера; несовпадающий снимок или ключ не подтверждается как дубликат.
- Fake-поставщик в `tests/fakes/local_shop.py` реализует только read-only каталог. Его наличие не импортируется в общий склад; событие оплаты (`paid`) при отсутствии локального резерва остаётся отложенным и не вызывает выдачу. Ошибка/таймаут каталога возвращается как явное состояние ошибки, не как пустой список и не меняет склад.
- `tests/test_fake_supplier_shop.py::test_paid_fake_payment_resumes_after_restart_and_encrypted_supplier_restock` объединяет fake payment gateway и fake supplier purchase в одном сценарии: событие оплаты ждёт товар в durable очереди, временная SQLite переоткрывается, зашифрованная поставка пополняет склад, доставка выполняется один раз, а replay оплаты не создаёт второй выдачи. Оба SQLite-файла проверяются на отсутствие plaintext. Запустить весь профиль: `py -3.12 -m pytest -q tests/test_local_shop.py tests/test_fake_supplier_shop.py tests/test_sqlite_trading_store.py`.

Тестовый магазин использует `SQLiteОчередьЗадач` поверх того же SQLite торгового ядра. Fake-площадка доставляет заранее заданные события через очередь; fake-выдача возвращает настроенный результат и не выполняет IO. Inbox хранит только source, event ID/type, idempotency key и order ID; он не сохраняет исходный API payload.

Тестовый магазин вызывает тот же SQLite-модуль торгового ядра, что и будущая оркестрация. Fake-площадка доставляет события в durable inbox; fake-выдача возвращает настроенный результат и не выполняет IO; fake-каталог остаётся read-only. `ЛокальныйПлатёжныйШлюз` генерирует только синтетические `payment_pending`, `paid` и `payment_failed`. Отдельный сквозной тест `test_paid_fake_payment_resumes_after_restart_and_encrypted_supplier_restock` соединяет оплату, fake-закупку, encrypted vault, склад, durable очередь и fake-выдачу через restart; импорт выполняется только после подтверждённого fake `delivered`, а replay события не создаёт второй выдачи. Настоящий платёжный шлюз, реальные закупки и runtime не подключены. Inbox хранит только source, event ID/type, idempotency key и order ID; исходный API payload не сохраняется.

## Безопасная проверка восстановления

Восстановление проверяется только на disposable базе. Прерванный `sending` переводится в `unknown`, резерв становится `manual_review`; автоматический повтор запрещён, так как внешний результат мог состояться до сбоя. Перед любой ручной сверкой нужно независимо получить достоверный статус внешней площадки/адаптера.

`tests/test_runtime_backup.py` также проверяет, что `verify` и `restore` отклоняют SQLite с повреждёнными страницами или нарушенными внешними ключами; конечный каталог восстановления при этом не публикуется, а временный staging удаляется. Валидная торговая база проходит зашифрованный round trip и повторную прикладную проверку целостности.

`tests/test_runtime_backup.py` соединяет fake-магазин с encrypted backup: после подтверждённой выдачи, уже известного `unknown` или сбоя при `sending` база восстанавливается в новый каталог. Recovery сохраняет завершённый исход или переводит interrupted attempt в `unknown`/ручную проверку; replay не вызывает адаптер второй раз. Профиль — **23 passed** на 2026-12-06. Сетевые сервисы и реальные данные не используются.

После добавления этих сценариев `py -3.12 -m pytest -q` — **2791 passed, 3 skipped** за 171.64 секунды.

```powershell
py -3.12 -m pytest -q tests/test_runtime_backup.py
```

Результат 2026-12-01: 15 passed. Полная регрессия после изменения: 2 008 passed, 2 skipped.

Тесты нескольких consumers подтверждают атомарный claim и fencing lease в SQLite; отдельный тест запускает два процесса через Windows `spawn` и проверяет, что они получают разные события и fencing token. Проверка охватывает несколько процессов на локальном файле и управляемые часы; межузловая синхронизация времени, сетевые файловые системы и VPS deployment отдельно не проверялись. Для recovery delivery intent по-прежнему требуется singleton-процесс после подтверждённой остановки старого worker.

## Ограничения

SQLite торгового ядра изолирован и не подключён к существующим runtime обработчикам или production JSON-ledger. Успешные fake-тесты не подтверждают готовность реальной торговли, внешних API, Steam выдачи, резервного расписания или миграции production данных. Автовыдача остаётся выключенной.

## Слияние веб-панели и поставщиков — 2026-12-01

- Профиль SQLite/supplier: 114 passed.
- Полный набор `py -3.12 -m pytest -q`: 2 006 passed, 2 skipped.
- `git diff --check`: прошёл; GitHub Actions PR #146 прошли; post-merge CI ветки поставщиков прошёл (run 46646768839).

## Привязка доверенного decoder — 2026-12-01

- `py -3.12 -m pytest -q tests/test_supplier_delivery_vault.py`: 21 passed.
- Fake-тесты неверных supplier ID, product ID и schema ID подтверждают, что decoder не вызывается, а склад остаётся пустым.
- Полная регрессия после изменения: 2 006 passed, 2 skipped; `git diff --check` прошёл.
- После объединения PR #159 runs `46654861547` (push) и `46654870626` (pull request) завершились успешно: Python 3.11/3.12, PowerShell syntax и Playerok SDK smoke.

## Восстановление vault после ротации ключа — 2026-12-02

- `tests/test_supplier_delivery_vault.py::test_ciphertext_restores_from_sqlite_backup_when_external_key_is_retained` проверяет ротацию с `test-v1` на `test-v2`, резервирование складских ID, SQLite backup, повторное открытие и расшифрование через внешнее keyring с обеими версиями ключа.
- `tests/test_catalog_audit.py` проверяет повтор атомарной замены после временного `PermissionError` и fail-closed поведение при постоянной ошибке.
- Фокусные тесты аудита и vault: 35 passed; полная регрессия Python 3.12: 2 031 passed, 2 skipped.
- Эти сценарии используют временные файлы и фиктивные ключи; production база, ключи и данные не открываются.

## Повторная регрессия Steam session guard на интеграционной базе — 2026-12-02

- Steam session validation + Trade adapter: 12 passed.
- Полный `py -3.12 -m pytest -q`: 2 107 passed, 2 skipped.
- Compileall, `tests/test_update_bot_integrity.ps1` и `git diff --check` прошли.
- Pyflakes новых тестов и Steam adapter ошибок не выявил; два сообщения `bot.py` относятся к строкам вне изменения session guard.
- Использованы только локальные fake/mocks; Steam-сессии и торговые операции не запускались.

## Сочетание валютного курса и подтверждённого остатка — 2026-12-02

- Профиль `tests/test_supplier_model.py tests/test_supplier_preview.py`: 112 passed; включает валютную конвертацию, подтверждённый безлимитный остаток и совместный сценарий обоих условий.
- Полный `py -3.12 -m pytest -q`: 2 118 passed, 2 skipped.
- Compileall, целевой pyflakes и `git diff --check` прошли.
- Проверки используют локальные данные; сетевые запросы и закупки не выполнялись.

## Восстановление полностью потерянного callback Playerok

`tests/test_playerok_monitor.py::test_initial_sync_recovers_fully_missed_callback_across_pages_idempotently` воспроизводит потерянный webhook без его предварительной локальной записи: fake API возвращает валидные страницы, сделка `PAID` находится на второй странице, фактический `handle_playerok_event` записывает legacy ledger и durable inbox, consumer сохраняет только read-only core snapshot. Второй полный обход дедуплицируется; тест отдельно проверяет отсутствие резерва и выдачи. Используются временные файлы и mocks, внешние действия не выполняются. На актуальной ветке профиль Playerok/inbox/SQLite: **206 passed**, полный Python 3.12 набор: **2236 passed, 2 skipped**. На commit `cf35db7` GitHub Actions Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review прошли.

## FunPay cold-start terminal status regression

Команда проверки: `py -3.12 -m pytest -q tests/test_funpay_refund_regressions.py tests/test_funpay_orders.py tests/test_funpay_ledger_fail_closed.py`. Сценарии доказывают, что `delivered` и `refunded_cancelled` без резерва не блокируют cold start, любой ненулевой объект `reservation` блокирует очистку даже при пустом/неверном значении, а сохранённый резерв продолжает блокировать запуск. Отсутствующее поле и явный `null` допускаются только с терминальным статусом.
# Plugin SDK: lifecycle и read-only каталог

Профиль manager/UI/deployment:

```powershell
py -3.12 -m pytest -q tests/test_plugin_manager.py tests/test_plugin_registry.py tests/test_plugin_preview.py tests/test_panel_status_commands.py tests/test_web_dashboard_status.py tests/test_runtime_file_policy.py tests/test_updater_deployment_manifest.py tests/test_dashboard_local.py
```

Профиль использует временные SQLite-файлы, synthetic package bytes и fake callbacks. Проверяет lifecycle, повторы, зависимости/циклы, fail-closed права и источник, ограничения размера, неизвестную схему, восстановление после повторного открытия, отсутствие содержимого пакета в сводке/аудите, read-only доступ, hash-проверку и отображение в Telegram/Web без изменений состояния. Ни один пакет не запускается; production-файлы и внешние API не используются.

Фактические результаты на интеграционной голове `d2edbec`, Python 3.12: профиль manager/UI/deployment — **141 passed**; полный набор — **2362 passed, 2 skipped**; базовый plugin manager/registry/preview профиль — **41 passed**; `compileall` и `git diff --check` прошли. Целевой pyflakes для `plugin_manager.py`, `plugin_preview.py` и `web_dashboard.py` чистый. Проверка всего `bot.py` показывает два прежних предупреждения вне изменённых строк (`heartbeat.записать_heartbeat`, `expected_assets`). GitHub Actions для головы `aaad6ab` прошли Python 3.11/3.12, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review.

Обновление 2026-12-07: standalone `local_read_only` Dashboard читает `plugin_manager.sqlite3` только в `mode=ro` и возвращает ограниченные метаданные без package/source/permissions. Профиль `tests/test_dashboard_local.py tests/test_plugin_manager.py tests/test_plugin_preview.py` — **37 passed**; полный набор — **2879 passed, 3 skipped** за 210,77 с. SHA-256 базы до/после совпадает; при отсутствующей базе файл не создаётся. Runtime, код плагина и production данные не затрагиваются.

## Общая панель Playerok — повторная проверка

Изменение добавляет нормализованное состояние существующего Playerok monitor в общий read-only snapshot Telegram и Web Dashboard. Источник — только состояние в памяти: новые сетевые запросы не выполняются, неизвестное состояние остаётся неизвестным, а сырая ошибка SDK не выводится.

На интеграционной базе `974ca1c` после разрешения пересечения с новыми plugin tests целевой профиль `tests/test_system_status.py tests/test_panel_status_commands.py tests/test_web_dashboard_status.py`: **90 passed**. Полный `py -3.12 -m pytest -q`: **2365 passed, 2 skipped**. `py -3.12 -m compileall -q bot.py system_status.py` и `git diff --check` прошли. GitHub Actions PR #236 на `7b1f34d` и post-merge проверки интеграции `a70d5a9` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. Новых сетевых запросов, чтения секретов или торговых операций нет.

## Проверка резервной копии Supplier Vault

Команда проверки закрытого SQLite snapshot schema v11:

```powershell
py -3.12 -m pytest -q tests/test_supplier_vault_backup_verify.py tests/test_supplier_delivery_vault.py tests/test_sqlite_trading_store.py
```

Профиль — **109 passed**; полный `py -3.12 -m pytest -q` — **2371 passed, 2 skipped**. Он проверяет успешный случай, отсутствующую/неверную версию ключа, подмену ciphertext, legacy receipt без шифрования, sidecar и неподдерживаемую схему; исходный snapshot остаётся неизменным. `compileall`, целевой pyflakes и `git diff --check` прошли. GitHub Actions PR #238 и post-merge SHA `7405233` прошли Python 3.11/3.12, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review. В тестах только временная SQLite и synthetic secrets.

## Результаты CI после интеграции PR #242

После интеграции PR #242 на SHA `34d17c702498d638f4eb2c502cc04b85193a499f` прошли проверки `47044712437` (push) и `47044719900` (pull request): тесты Python 3.11/3.12, синтаксис PowerShell и проверка Playerok SDK. Анализ CodeQL в запусках `47044712643` и `47044719842`, а также проверка Dependency Review `47044720062` завершились успешно. Workflow выдал предупреждение о переводе некоторых GitHub Actions с Node.js 20 на Node.js 24; оно не повлияло на результат.

## Read-only сводка локального склада ядра

```powershell
py -3.12 -m pytest -q tests/test_panel_status_commands.py tests/test_system_status.py tests/test_web_dashboard_status.py tests/test_updater_deployment_manifest.py
```

Проверяются агрегирование счётчиков из существующей схемы v11 без создания экземпляра торгового хранилища и запуска миграций, отсутствие изменений файла и SQLite sidecar, fail-closed для отсутствующей/повреждённой базы, generic ошибка без пути, передача только агрегатов в Web API, включение нового модуля в updater manifest и сохранение неизвестного статуса производственного склада. Целевой результат: **112 passed**; полная Python 3.12 регрессия: **2386 passed, 2 skipped**. PR #246 и post-merge проверки на integration commit `871f6d3` прошли. Используются только временная SQLite и synthetic данные; runtime и внешние API не вызываются.

## Сквозная маршрутизация комплекта Steam в fake-магазине

```powershell
py -3.12 -m pytest -q tests/test_local_shop.py tests/test_steam_account_routing.py tests/test_steam_inventory_reservation_adapter.py tests/test_exact_unit_reservations.py
```

Проверяется полный путь fake-заказа через SQLite, выбор аккаунта по свежему owner-scoped снимку и явной карте товара, точный резерв пяти карточек одного профиля и идемпотентный replay после перезапуска. Дополнительно между созданием fake Trade Offer (`unknown`) и административной сверкой открывается новая SQLite, резерв загружается повторно и восстанавливаются исходный профиль и asset ID; число fake POST остаётся равным одному. В тесте один аккаунт имеет лишь три карточки, второй — полный набор. Актуальный целевой профиль: **80 passed**; полная Python 3.12 регрессия: **2541 passed, 2 skipped**. PR #248 слит в integration commit `18f3bf7e2bd854ce7ce3f6e9531b1068287028ce`; post-merge Python checks `47053736632`, CodeQL `47053736598`, PR Python checks `47053746361`, PR CodeQL `47053746304` и Dependency Review `47053746296` прошли. Steam/ASF/runtime и внешние площадки не вызываются.

## Пакетная ротация защищённых поставок

```powershell
py -3.12 -m pytest -q tests/test_supplier_delivery_vault.py tests/test_supplier_inventory.py tests/test_fake_supplier_shop.py tests/test_supplier_vault_backup_verify.py
```

Проверяются предварительная проверка AEAD/HMAC всех партий до первой записи, отказ при legacy незашифрованной поставке, сохранение unit ID, повторный вызов без лишних изменений и продолжение после искусственного сбоя записи. Целевой результат: **49 passed**; полный Python 3.12 набор: **2391 passed, 2 skipped**. Используются синтетические ключи/коды и временная SQLite; runtime и внешние операции не вызываются.
# LittleFox: устойчивый `Retry-After`

```powershell
py -3.12 -m pytest -q tests/test_supplier_purchase_journal.py tests/test_supplier_littlefox_http.py
```

Проверяются миграции журнала v1/v2 → v3, сохранение ограничений `Retry-After` после переоткрытия SQLite, блокировка повторной операции и других заказов с тем же хэшированным scope API-ключа, чтение/обработка ответа 429, а также обычное состояние журнала. Полный профиль поставщиков: **324 passed**. Полный набор Python 3.12: **2409 passed, 2 skipped**. `compileall` и `git diff --check` прошли. Только fake HTTP и временные базы; реальные сетевые вызовы и закупки не выполнялись.

## Read-only каталог Web Dashboard

```powershell
py -3.12 -m pytest -q tests/test_web_dashboard_status.py
```

Проверяются русская таблица, авторизация `GET /api/catalog`, ограничение размера и параметров, публичный allowlist полей, отсутствие вызова источника при невалидном запросе и fail-closed ответ при повреждённой записи каталога. На момент добавления функциональности профиль прошёл: **30 passed**; полный Python 3.12 набор — **2433 passed, 2 skipped**. Endpoint читает существующий локальный каталог; изменения товаров и внешние операции не выполняются.

## Read-only финансовая панель Web Dashboard

```powershell
py -3.12 -m pytest -q tests/test_financial_preview.py tests/test_financial_analytics.py tests/test_web_dashboard_status.py
```

Проверяются авторизация, агрегирование только явно подтверждённых записей, отсутствие raw ID, единая валюта, fail-closed для смешанных валют/неполных сумм, ограничение групп и русская таблица. Финансовые записи, цены и заказы не меняются.

## Поиск и страницы финансовых групп Web Dashboard

```powershell
py -3.12 -m pytest -q tests/test_financial_preview.py tests/test_web_dashboard_status.py
```

Проверяется лимит 100 агрегированных групп на измерение, сообщение об обрезанном списке, наличие независимых поисков и пагинации по 10 строк для товаров, площадок и поставщиков, а также безопасный DOM-рендер через `textContent`.

## Зашифрованная резервная копия keyring поставщика

`py -3.12 -m pytest -q tests/test_supplier_keyring_backup.py tests/test_manage_supplier_keyring_backup.py tests/test_supplier_delivery_vault.py` проверяет шифрование/расшифрование, некорректный архив, неверную фразу, CLI и восстановление через fake Credential Manager. Тесты не читают и не записывают реальный Windows Credential Manager.

## Сверка содержимого восстановленной SQLite при migration rehearsal

`py -3.12 -m pytest -q tests/test_legacy_migration_rehearsal.py tests/test_legacy_migration_audit.py` включает сценарий: после создания backup изолированный источник меняется, restored SQLite остаётся структурно целой, но имеет другое число складских единиц. `_проверить_восстановление` должен вернуть отказ по полной сверке строк. Работа идёт только на временных базах.

## Восстановление Steam-профиля по сохранённому резерву

```powershell
py -3.12 -m pytest -q tests/test_steam_inventory_reservation_adapter.py
```

Проверяются чтение резерва из повторно открытой SQLite, восстановление только исходного SteamID64 и точных asset ID, а также отказ для legacy/malformed unit ID, смешанных профилей и отсутствующей подтверждённой сессии. Профиль адаптера — **15 passed**; совместно с маршрутизацией Steam и local shop — **64 passed**; полная Python 3.12 регрессия — **2541 passed, 2 skipped**. Используются временная SQLite и fake session validator; реальные Steam/ASF и runtime не вызываются.

## Статус API поставщиков с учётом конфигурации

```powershell
py -3.12 -m pytest -q tests/test_supplier_health.py tests/test_supplier_catalog_command.py tests/test_system_status.py tests/test_panel_status_commands.py tests/test_web_dashboard_status.py tests/test_runtime_file_policy.py tests/test_updater_deployment_manifest.py
```

Профиль проверяет схему локального наблюдения, безопасную привязку к текущей конфигурации через SHA-256 отпечаток, сброс достоверности после смены поставщика/домена, безопасное чтение прежней схемы v1 без подтверждения её актуальности и отсутствие сетевого запроса в статус-панели. Последний профиль после поддержки совместимости: **190 passed**. Реальные API не вызываются.

## Сбои обработки Playerok inbox

```powershell
py -3.12 -m pytest -q tests/test_playerok_inbox_consumer.py tests/test_playerok_inbox_worker.py tests/test_playerok_event_adapter.py tests/test_playerok_orders.py tests/test_playerok_monitor.py
```

Проверяются безопасная фиксация типа исключения при отложенной сверке, отсутствие текста ошибки/ID заказа в логе и повторная успешная обработка события. Профиль на изменении: **152 passed**; используются временная SQLite и synthetic данные. Runtime и live Playerok не запускаются.

## Источник Supplier Vault из Azure Key Vault

```powershell
py -3.12 -m pytest -q tests/test_supplier_azure_key_vault.py tests/test_supplier_vault_runtime.py
```

Проверяются явный выбор Azure источника, HTTPS hostname validation до создания credential, чтение только заявленных исторических/активной версии без `list`, Managed Identity client ID, закрытие SDK client/credential, отказ при недостающем или некорректном ключе и redaction ошибок. SDK surface smoke пропускается, если необязательные Azure пакеты не установлены. Все сетевые вызовы заменены fake client; live Azure, bot и supplier vault runtime не запускаются.

Для PR #314 GitHub Actions run [47286403324](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286403324) подтвердил тесты Python 3.11/3.12, PowerShell и Playerok SDK smoke; CodeQL [47286403322](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286403322) и Dependency Review [47286403339](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286403339) прошли до слияния. На точном integration SHA `9fb53d62ab65e7237440e08d10345738d5259a82` post-merge Python checks [47286897226](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286897226) и CodeQL [47286897174](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47286897174) прошли. Dependency Review workflow запускается только на PR; post-merge Dependency Review не настроен. Эти CI результаты не доказывают подключение к реальному Azure или восстановление production keyring.

## Строгие ID в начальной сверке Playerok

```powershell
py -3.12 -m pytest -q tests/test_playerok_monitor.py tests/test_playerok_event_adapter.py tests/test_playerok_orders.py tests/test_playerok_event_spool.py tests/test_playerok_inbox_worker.py
```

Профиль проверяет отказ до публикации `INITIAL_SYNC` при некорректных ID сделки, товара или чата, безопасную нормализацию числового ID и связанный inbox worker. На обновлённом integration base результат — **165 passed**. Используются fake SDK и синтетические данные; сеть, бот, Steam/ASF, рабочий ledger и выдача не запускаются.

## Конфликтующие повторные описания Steam-инвентаря

```powershell
py -3.12 -m pytest -q tests/test_steam_inventory.py
```

Проверяются два соседних ответа с одинаковым ключом `classid_instanceid`: при разных описаниях пагинатор отказывает без выдачи частичного результата; одинаковые описания дедуплицируются. Целевой профиль: **35 passed**. Связанный профиль:

```powershell
py -3.12 -m pytest -q tests/test_steam_inventory.py tests/test_steam_account_inventory.py tests/test_steam_inventory_reservation_adapter.py tests/test_steam_profile_trade_transport.py tests/test_steam_session_registry.py tests/test_steam_trade_adapter.py
```

Результат связанного профиля: **78 passed**. Используются только fake страницы; Steam API, реальные сессии, рабочий кэш, Trade Offers и выдача не затрагиваются.

## Профильный Steam POST: проверка согласованности получателя

```powershell
py -3.12 -m pytest -q tests/test_steam_profile_trade_transport.py tests/test_steam_trade_adapter.py tests/test_steam_trade_transport.py tests/test_local_shop.py
```

Account-scoped транспорт требует независимый `expected_recipient_steamid64` и до HTTP callable сверяет его с SteamID64 поля `partner` и единственным `partner` в HTTPS Referer с доменом `steamcommunity.com` и путём `/tradeoffer/new/`. Невалидный или несовпадающий ожидаемый ID блокируется до запроса. Эти тесты используют fake HTTP callable и синтетические данные; они не отправляют Steam Trade Offers и не подтверждают внешнюю авторизацию покупателя.

Исторический результат до добавления независимого ожидаемого SteamID64: **60 passed**; полный `py -3.12 -m pytest -q` тогда дал **2688 passed, 3 skipped** за 140,67 с. Последняя проверка этой границы: `py -3.12 -m pytest -q tests/test_steam_profile_trade_transport.py tests/test_steam_trade_adapter.py tests/test_local_shop.py` — **66 passed**; полный Python 3.12 набор — **2878 passed, 3 skipped** за 214,31 с.

GitHub Actions на кодовом commit `c2903cec`: Python checks [47333784887](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47333784887), CodeQL [47333784667](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47333784667), отдельный CodeQL [145044419615](https://github.com/koka7036-cyber/steam-cart-bot-v2/runs/145044419615) и Dependency Review [47333784855](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47333784855) завершились успешно.

## Steam: токен формы и Referer

Фокусные fake-тесты проверяют блокировку до HTTP-вызова для отсутствующего, повреждённого и несовпадающего `trade_offer_access_token`. Проверка использует синтетические значения и не отправляет реальные Steam Trade Offers.

Результат после изменения: **64 passed** для профильного transport/adapter/fake shop; полный `py -3.12 -m pytest -q` — **2692 passed, 3 skipped** за 136,03 с.

Профильный транспорт также передаёт `allow_redirects=False`; проверка выполняется точным сравнением аргументов fake callable. После изменения полный `py -3.12 -m pytest -q`: **2692 passed, 3 skipped** за 136,15 с.

## Runtime Steam POST без HTTP-перенаправлений

```powershell
py -3.12 -m pytest -q tests/test_steam_trade_transport.py tests/test_steam_trade_response.py tests/test_steam_profile_trade_transport.py tests/test_steam_trade_adapter.py
```

Профиль проверяет, что runtime transport передаёт `allow_redirects=False`, а ответы 301/302/303/307/308 остаются `unknown`, даже если тело содержит `tradeofferid`. Результат — **41 passed**; полный Python 3.12 набор — **2697 passed, 3 skipped**. Используются только fake callable и синтетические данные; реальные Steam-запросы, бот, ASF и Trade Offers не запускаются.

## Read-only остатки склада в Web Dashboard

```powershell
py -3.12 -m pytest -q tests/test_sqlite_trading_read_model.py tests/test_web_dashboard_status.py tests/test_dashboard_local.py tests/test_dashboard_demo.py
```

Проверяются агрегаты по SKU и статусам, отсутствие физических unit ID в DTO/API, неизвестные состояния, различение отсутствующей и пустой базы, авторизация `/api/inventory`, предел списка, некорректные лимиты и скрытие ошибок источника. Локальный режим читает только явно выбранный `trading_core.sqlite3` через SQLite `mode=ro`; demo возвращает синтетическую строку. Фокусный профиль — **92 passed**. Бот, ASF, внешние API, изменение склада и выдача не запускаются.

Профиль поиска и пагинации таблицы склада:

```powershell
py -3.12 -m pytest -q tests/test_web_dashboard_status.py tests/test_dashboard_demo.py tests/test_dashboard_local.py
```

Проверяется русскоязычный поиск по ID товара, постраничное отображение и безопасный `textContent` рендер. Фокусный профиль — **76 passed**. Поиск ограничен загруженным API списком до 100 SKU; новые запросы при вводе не выполняются.

## Поиск и пагинация заказов и каталога Web Dashboard

```powershell
py -3.12 -m pytest -q tests/test_web_dashboard_status.py tests/test_dashboard_demo.py tests/test_dashboard_local.py
```

Проверяются русские поля поиска и кнопки страниц для заказов и каталога. Площадка и состояние заказов остаются отдельными фильтрами API; текстовый поиск выполняется по уже загруженным строкам. UI запрашивает не больше 100 записей на список. Фокусный профиль — **77 passed**.

# Дополнение — история операций заказа (2026-12-06)

- `py -3.12 -m pytest tests/test_sqlite_trading_read_model.py tests/test_dashboard_local.py tests/test_web_dashboard_status.py tests/test_dashboard_demo.py tests/test_dashboard_browser.py -q`: **111 passed**.
- После изменения браузерного теста на сброс горизонтальной прокрутки: `py -3.12 -m pytest tests/test_dashboard_browser.py -q` — **5 passed**.
- Полная регрессия после реализации истории: `py -3.12 -m pytest -q` — **2757 passed, 3 skipped**.
- Compileall, целевой pyflakes и `git diff --check` прошли до последней тестовой правки; после неё браузерный тест прошёл повторно. Финальные быстрые проверки перед commit запускаются повторно.
- Визуально проверены Chromium снимки desktop и mobile из `C:\Users\Koka7\AppData\Local\Temp\steam-cart-dashboard-order-history-20261205`.
- История проверяет точную пару площадка/ID и не выбирает `details_json`; тесты подтверждают отсутствие записи в SQLite и ограничение выдаваемых полей.
- Безопасность прогона: демо данные синтетические; бот, ASF, внешние API, реальные продажи/выдачи и рабочая база не использовались.
- GitHub Actions для SHA `4440df8f7b50319dd0101f62b53adfb175d6f826`: Python 3.11/3.12, Dashboard Chromium desktop/mobile, PowerShell, Playerok SDK smoke, CodeQL и Dependency Review — **успешно**. [Python checks](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47545630043), [CodeQL](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47545630003), [Dependency Review](https://github.com/koka7036-cyber/steam-cart-bot-v2/actions/runs/47545630007).

## Дополнение — причины проблемных заказов (2026-12-06)

- Фокусный профиль `tests/test_dashboard_orders.py tests/test_dashboard_local.py tests/test_dashboard_demo.py tests/test_dashboard_browser.py tests/test_web_dashboard_status.py`: **99 passed**.
- После добавления браузерного снимка таблицы с пояснениями: `tests/test_dashboard_browser.py` — **5 passed**.
- Полная регрессия после изменений Python/HTML: `py -3.12 -m pytest -q` — **2764 passed, 3 skipped**. Compileall, pyflakes и `git diff --check` прошли.
- Проверено: только закрытые русские пояснения; сырой `wrong_recipient`, HTML/JS-текст и нестроковые значения не возвращаются. Неизвестные причины не выводятся.
- Chromium артефакты: `C:\Users\Koka7\AppData\Local\Temp\steam-cart-dashboard-order-reasons-20261206\dashboard-desktop.png`, `dashboard-mobile.png`, `dashboard-orders-reasons.png`.
- Внешние подключения, рабочие ledgers, bot/ASF и торговые операции не запускались. Новый CI будет запущен после push ветки.

## ASF Inventory fixture-contract tests

`py -3.12 -m pytest -q tests/test_steam_asf_inventory_adapter.py tests/test_steam_account_inventory.py tests/test_steam_inventory.py` проверяет synthetic ASF 7.0.1.0 envelope, точное имя bot, `Success`, коллекции Assets/Descriptions, Steam app/context `753/6`, allowlist преобразование и совместимость с существующим account-scoped reader. Отдельно проверяется, что ошибка ASF не раскрывает `Message`/имя неверного bot и parser не меняет входной JSON. Результат targeted профиля вместе с существующими Steam reader tests: **62 passed**; полный набор Python 3.12 — **2780 passed, 3 skipped**. Fixture не содержит реальных Steam данных. Тесты не обращаются к ASF IPC, Steam Community, ботам или Trade Offers; adapter не подключён к runtime.

## Mock-проверки ASF Inventory GET

`tests/test_steam_asf.py` проверяет read-only GET route для ASF Inventory на synthetic HTTP response: точный bot path и Steam context `753/6`, `Authentication` header, timeout, запрет redirects, отказ от query string, небезопасного HTTP/неожиданного пути, безопасную ошибку без server body и HTTPS reverse-proxy prefix. Реальный `requests.get` к ASF/Steam не выполнялся. Совместно с `tests/test_steam_asf_inventory_adapter.py`, `tests/test_steam_inventory.py` и `tests/test_steam_account_inventory.py`: **80 passed**.

Проверка deployment manifest обновлятора: `py -3.12 -m pytest -q tests/test_updater_deployment_manifest.py::test_updater_deploys_the_full_local_import_closure_of_bot` — **1 passed**. После включения ASF parser в `$ApplicationFiles` полный набор `py -3.12 -m pytest -q` — **2788 passed, 3 skipped** за 164.80 секунды. `pyflakes`, `compileall` изменённых Python-модулей и `git diff --check` прошли.

## Recovery Manager торгового ядра

`py -3.12 -m pytest -q tests/test_trading_recovery.py tests/test_local_shop.py tests/test_sqlite_task_queue.py` проверяет запрет восстановления без точного boolean-подтверждения остановки старого процесса, порядок `sending → unknown` до восстановления claims, сортировку пространств, повторный безопасный вызов и fake-магазин после падения транспорта. Профиль — **51 passed**; полная Python 3.12 регрессия — **2796 passed, 3 skipped**. `py_compile`, pyflakes и `git diff --check` прошли. Внешние адаптеры, бот, ASF и реальные операции не используются.

Запуск Recovery Manager из `bot.py` проверяется командой `py -3.12 -m pytest -q tests/test_trading_recovery_startup.py tests/test_telegram_update_handoff.py tests/test_playerok_inbox_worker.py tests/test_trading_recovery.py tests/test_local_shop.py tests/test_sqlite_task_queue.py`. Fake профиль подтверждает пропуск при отсутствующей базе, восстановление только `Playerok`, безопасный отказ при ошибке и порядок: singleton/deployment guards → recovery → фоновые workers. Сам bot polling не вызывается. Профиль — **108 passed**; deploy manifest — **20 passed**; полная регрессия — **2800 passed, 3 skipped**.

Проверку durable restart-пути Playerok выполняет `py -3.12 -m pytest -q tests/test_playerok_inbox_consumer.py::test_paid_playerok_event_survives_store_restart_recovery_and_reserves_once`. Тест оставляет синтетическое событие оплаты в активном claim, закрывает и повторно открывает временную SQLite-базу, восстанавливает истёкший claim и обрабатывает событие новым consumer. Проверяется ровно один точный резерв и отсутствие записи выдачи; внешние площадки и Steam не вызываются.

## Read-only список Steam-профилей в Dashboard

```powershell
py -3.12 -m pytest -q tests/test_web_dashboard_status.py -k steam_accounts
py -3.12 -m pytest -q tests/test_dashboard_local.py::test_local_dashboard_reads_only_validated_steam_profiles
py -3.12 -m pytest -q tests/test_dashboard_browser.py -k demo_steam_account_page
```

Тесты проверяют Bearer-доступ, отсутствие вызова источника при отказе авторизации, allowlist без паролей и других секретов, отказ от query-параметров, безопасную ошибку провайдера, различие отсутствующей и повреждённой локальной конфигурации, неизменность файла, синтетические demo-профили, безопасный текстовый рендер и адаптацию к ширине 390 px. Они не запускают ASF, Steam-сессию или торговые операции.

\n
# Ручной просмотр ASF Inventory в Web Dashboard

```powershell
py -3.12 -m pytest -q tests/test_steam_asf_inventory_summary.py tests/test_steam_asf_inventory_adapter.py tests/test_web_dashboard_status.py tests/test_dashboard_local.py tests/test_dashboard_demo.py tests/test_dashboard_browser.py
# 119 passed
```

Профиль проверяет pure summary parser, авторизованный endpoint с allowlist, что локальная панель не вызывает ASF до явного POST и что браузер demo не запрашивает снимок до клика. ASF Inventory тестируется только через fixture и fake callback. Не запускайте live IPC ради этих тестов.

## Проверка ручного статуса ASF — 2026-12-06

Команды, выполненные на Python 3.12:

```powershell
py -3.12 -m pytest -q tests/test_web_dashboard_status.py -k steam_asf_status
py -3.12 -m pytest -q tests/test_dashboard_local.py -k asf_status_only_after_manual_click
py -3.12 -m pytest -q tests/test_dashboard_demo.py
py -3.12 -m pytest -q tests/test_dashboard_browser.py -k steam_asf_status
```

Результат: соответственно **3 passed**, **1 passed**, **1 passed**, **1 passed**. Browser test подтвердил ручной запрос и безопасный вывод текста, похожего на HTML. Использованы fake provider и синтетический demo; реальный ASF IPC не вызывался.

После слияния PR #399 Windows demo собрана через `scripts/build_windows_app.ps1`, smoke-check сборки завершился кодом 0, затем приложение установлено через `scripts/install_windows_app.ps1`. Проверен установленный EXE командой `Start-Process -FilePath $app -ArgumentList '--smoke-check' -WindowStyle Hidden -Wait -PassThru` (код 0), SHA256 записан в `docs/CURRENT_STATE.md`. Визуальный Chromium-check синтетического demo сохранил скриншот в `%LOCALAPPDATA%\Temp\steam-cart-asf-status-demo.png`.

\r\n

## Chromium-проверка локальной очереди Playerok — 2026-12-06

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = "$env:TEMP\steam-cart-local-queue-ui"
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Браузерный профиль: **22 passed**. Полный Python 3.12 набор: **2874 passed, 3 skipped**. Тест использует только временную SQLite с синтетическим событием, явно вводимый локальный токен и loopback-сервер. Проверяются видимые счётчики очереди в разделе Playerok, отсутствие ID в тексте страницы, отсутствие JS-ошибок и переполнения, а также неизменность файла БД. Бот, ASF, внешние API и операции магазина не запускаются.

## Сводка очереди Playerok Dashboard — 2026-12-07

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = Join-Path $PWD 'artifacts/dashboard-preview'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_playerok_queue_metrics_are_readable_without_live_polling
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Целевой Chromium тест — **1 passed**; профиль браузера — **38 passed за 44.82 с**; полный набор — **2935 passed, 12 skipped за 217.85 с**. Полный первый прогон показал, что demo сам запускает загрузку нескольких разделов после получения overview; тест теперь ждёт эти локальные синтетические снимки до начала измерения запросов от навигации. Проверены агрегаты `1/0/0/1/3`, сетка 3/2/1, отсутствие переполнения при 390 px и отсутствие API-запроса при переходе в Playerok. Снимок `artifacts/dashboard-preview/dashboard-playerok-queue-mobile.png` просмотрен.

Сборка Windows и установленный EXE имеют одинаковый SHA-256 `04B1C9B215F68BCCC314AB9289A0EA3BC896FCCB2B186E2086CF72B5C907A8AD`; установленный `--smoke-check` — код 0. Предыдущая копия — `var/desktop-app-backups/SteamCartManager.backup-20261207-205710-40955e88`; оба ярлыка остаются в `var/desktop-shortcuts`. Рабочий стол не содержит `.lnk.backup-*`. Приложение закрыто; бот, ASF и реальные операции не запускались.

## Баланс KPI Dashboard — 2026-12-08

```powershell
$env:DASHBOARD_SCREENSHOT_DIR = 'artifacts/dashboard-preview/dashboard-kpi-balance'
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_dashboard_home_priority_layout_is_compact_desktop_and_stacks_on_mobile
Remove-Item Env:DASHBOARD_SCREENSHOT_DIR
py -3.12 -m pytest -q tests/test_dashboard_browser.py
py -3.12 -m pytest -q
git diff --check
```

До CSS-изменения тест подтвердил четыре колонки вместо восьми; при первом варианте правила планшетный breakpoint создавал третью неявную колонку. После корректировки тест проверил 1920/2560 px (равная ширина и симметричные поля), 1024 px (две карточки в ряду, последняя по центру) и 390 px (две колонки без переполнения). Целевой тест — **1 passed**, браузерный набор — **52 passed за 56,96 с**, полный набор — **3002 passed, 13 skipped за 230,63 с**. Визуальные снимки лежат в `artifacts/dashboard-preview/dashboard-kpi-balance/`.

Windows build/installed EXE SHA-256: `1C442452CBB887FC203D5DCBF605208EABAC4549590C44B5A45F2021C936EAEC`; установленный `--smoke-check` — код 0. PyInstaller предупредил о необязательных `pycparser.lextab` и `pycparser.yacctab`, несмотря на успешную сборку и smoke-check.

## Просмотр ASF-плагинов — 2026-12-09

```powershell
py -3.12 -m pytest -q tests/test_asf_plugins.py tests/test_steam_asf.py tests/test_dashboard_local.py tests/test_dashboard_browser.py
git diff --check
```

Результат целевого и связанного набора — **127 passed за 85,24 с**. Fake ASF transport проверяет только GET `/Api/Plugins`, bearer заголовок, отключённые redirects, allowlist `Name`/`Version`, malformed response и границы длины. Loopback-тесты проверяют авторизацию, ровно один профиль, demo-синтетический ответ и то, что выбранный профиль связан с правильным ASF-ботом без изменения `steam_accounts.json`. Chromium проверяет отсутствие запроса до клика, GET только после клика, вывод имени как текста и отсутствие горизонтального переполнения при 390 px. Полный набор `py -3.12 -m pytest -q` — **3052 passed, 13 skipped за 252,59 с**. `verify_no_tracked_secrets.py`, `verify_no_tracked_runtime_files.py`, `verify_line_endings.py` и `git diff --check` — **успешно**. Реальный ASF, бот, Steam и внешние API не запускались.

## Повторная проверка замечаний ASF review — 2026-12-09

```powershell
py -3.12 -m pytest -q tests/test_asf_plugins.py tests/test_steam_asf.py tests/test_dashboard_local.py tests/test_dashboard_browser.py
py -3.12 -m pytest -q
```

Связанный набор после исправлений — **141 passed за 92,45 с**; полный набор — **3066 passed, 13 skipped за 267,34 с**. Добавлены проверки `stream=True`, предела тела 64 КиБ с `Content-Length` и без него, закрытия ответа, отклонения путей/credential-подобных названий и неверных версий, очистки таблицы и игнорирования позднего ответа после переключения профиля, объяснения ошибки авторизации. Реальная ASF, бот и торговые операции не запускались. Последующий GitHub CI на опубликованном head прошёл для Python 3.11/3.12, Dashboard browser, Windows build, PowerShell, Playerok smoke и CodeQL; PR #537 объединён в `main`.

Поздний сетевой отказ ASF-запроса после смены профиля: `py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_asf_plugins_profile_change_clears_and_discards_late_responses` — **1 passed**; полный файл `tests/test_dashboard_browser.py` — **68 passed за 78,09 с**. Для проверки чувствительности теста guard `catch` временно снимался локально: сценарий упал на перезаписи статуса старого профиля; guard восстановлен, повторный запуск прошёл. В коде приложения изменений нет.

## Серверная часть центра команд ASF — 2026-12-10

`py -3.12 -m pytest tests/test_asf_command_center.py tests/test_asf_status_command.py tests/test_asf_plugins.py tests/test_asf_dashboard_profiles.py -q` — **48 passed**. Новые 18 сценариев проверяют отклонение неизвестных команд и профилей, предпросмотр без IPC, частичный отказ, безопасное постоянное хранение, форматы ответов, таймаут и предел зависших callbacks. Первоначальный запуск подтвердил отсутствие нового модуля; после реализации тесты прошли. Все callbacks синтетические. HTTP/UI и упакованная программа пока не проверялись для этой функции.

## Центр команд ASF: HTTP и браузер — 2026-12-10

`py -3.12 -m pytest tests/test_asf_command_center.py tests/test_asf_command_http.py tests/test_dashboard_browser.py::test_demo_asf_command_center_preview_execute_and_history -q` — **21 passed**. Chromium прошёл выбор, поиск, предпросмотр, выполнение и историю. HTTP тест проверяет авторизацию и запрет неизвестных команды и профиля. Реальный ASF не запускался. Откат — отмена коммитов ветки центра команд.

## Read-only команда FreePackages — 2026-12-12

Целевые автоматические проверки:

```powershell
py -3.12 -m pytest -q tests/test_asf_command_center.py tests/test_steam_asf.py tests/test_asf_command_http.py tests/test_dashboard_browser.py
py -3.12 -m py_compile dashboard_demo.py dashboard_local.py services/asf_command_center.py services/asf_read_only_client.py steam_asf.py web_dashboard.py
git diff --check
```

Связанный набор `py -3.12 -m pytest -q tests/test_asf_command_center.py tests/test_steam_asf.py tests/test_asf_command_http.py tests/test_dashboard_browser.py` — **154 passed за 115,75 с**. `py_compile` для изменённых Python-модулей и `git diff --check` прошли. Изолированный runtime smoke на официальном ASF generic 7.0.0.12 под .NET 11.0.0 подтвердил загрузку FreePackages 1.7.2.4 и точный ответ `FreePackages 1.7.2.4` на фиксированную команду через loopback IPC. Единственный конфигурационный профиль был синтетическим, отключённым (`Enabled=false`, `SteamLogin=null`); пользовательские аккаунты, активный ASF, Steam API и активация пакетов не использовались. После smoke тестовый IPC отключён, временный пароль удалён, профиль и процесс проверены. Этот ручной smoke не заменяет автоматические тесты; `queuestatus` не вызывался.

CI Draft PR #652: Python 3.11 и 3.12 — по **3180 passed, 5 skipped**; Dashboard browser — **99 passed**; Windows desktop build, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review — успешно.

## Read-only очередь FreePackages — 2026-12-12

```powershell
py -3.12 -m pytest -q tests/test_asf_command_center.py tests/test_steam_asf.py tests/test_asf_command_http.py tests/test_dashboard_browser.py
py -3.12 -m py_compile dashboard_demo.py dashboard_local.py services/asf_command_center.py services/asf_read_only_client.py steam_asf.py
git diff --check
```

Связанный профиль — **166 passed за 134,14 с**. Parser проверяет оба опубликованных языка, точное имя выбранного ASF-бота, отказ при неизвестном/повреждённом тексте, отсутствие сырого IPC-ответа в истории и отсутствие команды при неподтверждённой привязке; HTTP/Chromium проверяют только synthetic demo. `py_compile` и `git diff --check` прошли. Реальный ASF, Steam API, активный аккаунт и функции изменения очереди/активации не запускались.

## 2026-12-15 — demo-отчёт финансов и адаптивный график

`tests/test_dashboard_browser.py::test_demo_finance_report_is_readable_on_wide_and_mobile_viewports` открыл синтетический финансовый отчёт и проверил неизменность цены/записей, `GET`-only запрос, восемь показателей, средний чек и границы SVG при ширине 390, 1920 и 2560 px. Целевой результат — **1 passed**. Снимки сохранены и просмотрены в `artifacts/dashboard-preview/finance-demo-review-20261215/`; мобильный SVG больше не выходит за контейнер.

Полный browser-файл после этой правки: **103 passed**. Ранее проверка `test_dashboard_colors_follow_selected_theme` внедряла SVG в рабочую финансовую диаграмму, которую начальная синхронизация страницы очищает; теперь fixture изолирован в отдельном контейнере. `git diff --check` прошёл. Внешние интеграции, бот, ASF и торговые операции не запускались.

## 2026-12-15 — установленная Windows-панель после PR #700

Из дерева `origin/main` после PR #700 выполнен `scripts/build_windows_app.ps1` и установленный `SteamCartManager.exe --smoke-check`. Оба кода завершения — **0**, SHA-256 build/installed EXE совпадает: `6216A69316934AF00B8450F1F634C1EA68CAB9E6508AF8D5BDC4A75474D89B4B`. Установочный каталог процесса после проверки закрыт. Нативное окно визуально не открывалось; браузерная визуальная проверка Dashboard 390/1920/2560 px — см. предыдущую запись и PR #700. Бот, ASF, `C:\CardBot` и внешние операции не затрагивались.

## 2026-12-15 — перенос ключа runtime backup в Windows Credential Manager

Новый `tests/test_runtime_backup_windows.py` выполняется только на Windows runner GitHub-hosted CI. Он создаёт уникальную синтетическую запись Credential Manager, экспортирует её в зашифрованный bundle, удаляет только эту запись, импортирует bundle и проверяет восстановленное значение, область хранения и отсутствие секретных фраз в выводе и bundle. Уникальный сервис удаляется в `finally`; на локальном компьютере владельца тест пропускается.

Локально: `py -3.12 -m pytest -q tests/test_runtime_backup.py` — **97 passed**; `py -3.12 -m pytest -q tests/test_runtime_backup_windows.py` — **1 skipped** (защитное условие для GitHub-hosted runner); `py_compile`, `git diff --check`, проверки секретов и runtime-файлов прошли. После исправления представления `CRED_PERSIST_LOCAL_MACHINE` нативный WinVault тест прошёл в CI — **1 passed**. Общие регрессионные наборы CI: Python 3.11 — **3247 passed, 6 skipped**, Python 3.12 — **3247 passed, 6 skipped**; браузер Dashboard — **106 passed**; сборка Windows, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review — успешно.

CI использовал только уникальные синтетические credentials на одноразовом runner. Проверка не доказывает перенос ключа между отдельными Windows-профилями. Production credentials, `C:\CardBot`, бот, ASF и торговые операции не использовались. Откат — удалить CI-шаг и тест из этой ветки.

## 2026-12-15 — убран визуальный дубль периода на главной

На главной панели период уже виден в подписанном списке выбора; соседняя подпись повторяла то же значение. Текстовую строку перенесли в визуально скрытую live-region: она сохраняет `role=status` и `aria-live=polite` для экранного диктора, а в раскладке не занимает место.

Проверки: `test_demo_home_overview_uses_confirmed_data_and_shows_weekly_trend` — **1 passed**; `test_dashboard_home_priority_layout_is_compact_desktop_and_stacks_on_mobile` — **1 passed**; весь `tests/test_dashboard_browser.py` — **106 passed**; `py_compile` и `git diff --check` прошли. Снимки 1920×1080, 2560×1440 и 390×844 сохранены и просмотрены в `artifacts/dashboard-preview/period-status-accessibility-20261215/overview-language-simplification/`.

Данные были синтетическими в read-only demo; внешние сервисы и торговые операции не запускались. Native WebView 1920×1080/2560×1440 и референсы BotForge остаются непроверенными. Откат — вернуть span в обычную видимую строку и удалить эту визуальную регрессию.

## Изолированная проверка запуска ASF в Windows

`tests/test_asf_lifecycle_integration.py` по умолчанию пропускается. Для явного запуска укажите `STEAM_CART_ASF_SMOKE_EXE` с путём к официальной ASF 7.0.1.0 для Windows x64. Тест проверяет закреплённый SHA-256 EXE, создаёт два пустых профиля с выключенными IPC и обновлениями, ждёт регистрации пустого списка ботов и штатно останавливает оба дочерних процесса. Учётные записи и рабочие данные не используются.

Архив берётся из [официального выпуска ASF](https://github.com/JustArchiNET/ArchiSteamFarm/releases/tag/7.0.1.0). SHA-256 `ASF-win-x64.zip` — `e7b419779a3d6073d9fe57c851d7fb7496155109c091074b1486824e681ff6bf`. Разместите распакованную сборку в локальной папке проекта `var/`. Для `--basetemp` выберите новый, ещё не существующий каталог внутри `var/`, поскольку pytest очищает этот каталог при старте. После проверки снимите переменную `STEAM_CART_ASF_SMOKE_EXE`. При наличии неоднозначного процесса ASF проверка останавливается.

## Изолированный сценарий склада Steam

В демо-панели откройте «Инвентарь Steam» и нажмите «Запустить сценарий» в карточке проверки склада. Сценарий также запускается командой `py -3.12 -m services.steam_stock_sandbox`. Он использует SQLite в памяти и синтетические сессии, проверяет повтор события, конфликт резервов, отмену и восстановление прерванной попытки. Внешние запросы и выдача отсутствуют. Локальный режим панели не предоставляет этот сценарий.

Автоматические проверки находятся в `tests/test_steam_stock_sandbox.py` и `test_demo_steam_stock_scenario_runs_only_on_request` в `tests/test_dashboard_browser.py`.

## Проверки помощников

```powershell
py -3.12 -m pytest -q tests/test_buyer_consultant.py tests/test_admin_assistant.py tests/test_local_ai.py tests/test_store_assistants_dashboard.py
py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_store_assistants_show_approved_answers_and_local_diagnostics
```

Тесты используют синтетические данные и подставной провайдер. Запросы к платным API и установленным моделям не выполняются.

## Предпросмотр лотов

```powershell
py -3.12 -m pytest -q tests/test_listing_preview.py tests/test_listing_dashboard.py tests/test_dashboard_browser.py::test_listing_batch_preview_in_dashboard
```

Проверяются шаблоны, дубликаты, распределение общего остатка, локальная себестоимость, авторизация и браузерный сценарий двух площадок. Все данные синтетические.

## Сверка снимков лотов

```powershell
py -3.12 -m pytest -q tests/test_listing_snapshots.py tests/test_listing_dashboard.py tests/test_dashboard_browser.py::test_listing_batch_preview_in_dashboard
```

Проверяются точные привязки, возможные дубликаты, неполные и устаревшие снимки, ошибки схемы и браузерный вывод. Все снимки синтетические.

## Чтение формы FunPay

```powershell
py -3.12 -m pytest -q tests/test_funpay_listing_reader.py tests/test_listing_dashboard.py tests/test_dashboard_browser.py::test_listing_batch_preview_in_dashboard
```

Подставная сессия проверяет GET без перенаправлений, неизменность конфигурации, отказ при неподтверждённом ID и сравнение языковых полей. Реальный аккаунт не используется.

## Изолированный тестовый магазин

```powershell
py -3.12 -m services.shop_sandbox_scenarios
py -3.12 -m pytest -q tests/test_shop_sandbox_scenarios.py tests/test_local_shop.py
```

Сценарии используют синтетические площадки, платёжный шлюз и выдачу поверх SQLite в памяти. Проверяются повтор оплаты, общий остаток, отмена, возврат, таймаут и восстановление копии с неопределённой выдачей. В Windows EXE доступна проверка `--shop-sandbox-check` с кодом завершения. В деморежиме панель запускает сценарии по кнопке в разделе «Система».

## Пакеты обновления Windows

`py -3.12 -m pytest -q tests/test_windows_update_package.py` проверяет упаковку, контрольные суммы, редакции, опасные пути, ссылки и отказ без частичной публикации. На Windows тест запускает установщик с временным LOCALAPPDATA и синтетическими исполняемыми файлами, проверяя отказ и откат. Отдельный workflow собирает настоящий пакет и проверяет его распаковку.

## Просмотр обновлений панели

`py -3.12 -m pytest -q tests/test_panel_update_preview.py` проверяет выбор релиза, отказ при неполных метаданных и защиту локального API. Браузерный тест `test_demo_panel_update_preview_is_offline` в `tests/test_dashboard_browser.py` проверяет кнопку и отсутствие внешних запросов в демо. Скриншот находится в `artifacts/dashboard-preview/panel-update-preview.png`.

## Загрузка пакета панели

`py -3.12 -m pytest -q tests/test_panel_update_download.py tests/test_panel_update_preview.py` проверяет подготовку, контрольные суммы, перенаправления, авторизацию и отказ при изменении релиза. Браузерный тест `test_panel_update_prepares_only_after_explicit_click` использует синтетический пакет и проверяет явное подтверждение.

## Подтверждённая установка Windows

`py -3.12 -m pytest -q tests/test_windows_update_bridge.py` проверяет отказ при чужом адресе, изменении архива и отмене подтверждения. На Windows помощник проверяется с подставным установщиком в отдельном временном каталоге. Браузерный сценарий проверяет кнопку с подставным мостом.

## Подготовленный каталог поставщиков

`python -m pytest -q tests/test_supplier_catalog_staging.py` проверяет сопоставление, нулевой локальный остаток, конфликты, изменение цены, параллельное сохранение, экспорт и авторизацию API. Адаптеры тестируются с подставными ответами без сети.

Браузерный сценарий `test_supplier_staging_demo_workflow` проходит чтение, предпросмотр, сохранение и имитацию снимка в памяти. Проверка Windows-сборки выполняется штатным скриптом `scripts/build_windows_app.ps1 -IncludePlayerokSdk`. Реальные поставщики и торговые операции в этих проверках не вызываются.

Пакетные тесты проверяют единственное чтение каталога на запрос, откат всей транзакции при конфликте, изменение цены и дубли ID. Браузерный сценарий `test_supplier_batch_staging_demo_workflow` проверяет выбор двух товаров, сброс предпросмотра при редактировании и сохранение пакета.

Тесты истории проверяют миграцию базы версии 1, изменение, архив, восстановление и отклонение устаревшей версии. Сценарий `test_supplier_staging_demo_workflow` проверяет эти действия в Chromium на синтетических данных.

Тесты LittleFox проверяют публичную категорию, текстовое описание, отклонение некорректных полей и изменение ревизии при смене описания. Отдельная проверка подтверждает сохранение метаданных после редактирования и их JSON-экспорт.

Тесты баланса LittleFox используют подставные ответы GET. Проверены ограничение частоты, отказ для постороннего адреса, обработка 429 и фильтрация полей аккаунта. Браузерный сценарий показывает синтетический баланс.

Тесты истории LittleFox проверяют страницы заказов и операций, фильтрацию данных выдачи, UTC, некорректные запросы и общий период ожидания после 429. Браузерный сценарий проверяет оба вида истории на демонстрационных данных.

## Вопросы помощнику администратора

Тесты `tests/test_admin_assistant.py` и `tests/test_store_assistants_dashboard.py` проверяют выбор темы, отсутствие секретов в ответе и входе модели, неполные данные, авторизацию и ограничения запроса. Браузерный сценарий `test_store_assistants_show_approved_answers_and_local_diagnostics` проверяет форму в разделе «Система» на синтетических данных. Для сохранения снимков задайте `DASHBOARD_SCREENSHOT_DIR` внутри проекта.

## Финансовые категории и экспорт

`tests/test_financial_preview.py` проверяет категории, отсутствие догадок и фильтрацию периода. Браузерный сценарий `test_demo_finance_report_is_readable_on_wide_and_mobile_viewports` проверяет поиск категории, смену периода, сброс и скачивание JSON на синтетических данных. Целевой набор финансовых тестов и сценариев браузера — 53 passed на Python 3.12. Реальные записи не изменялись.

Снимки интерфейса сохранены в `artifacts/dashboard-preview/finance-categories-20261215/`.

## Возвраты и расходы

Тесты `tests/test_financial_analytics.py` и `tests/test_financial_preview.py` проверяют чистую прибыль, группировки, отрицательный результат, точность, неполные поля и валюты. Сценарий `test_demo_finance_report_is_readable_on_wide_and_mobile_viewports` проверяет отображение синтетических корректировок в Chromium.

## Общие расходы магазина

`tests/test_financial_expenses.py` проверяет период, полноту, валюты, повторные записи, отсутствие двойного вычитания и чтение локального API. Сценарий `test_demo_finance_report_is_readable_on_wide_and_mobile_viewports` проверяет синтетический итог. Тесты резервирования проверяют сохранение журнала при восстановлении.

## Оборачиваемость склада

`python -m pytest -q tests/test_inventory_turnover.py` проверяет формулы, границы периода, отсутствие и некорректность данных, авторизацию и отсутствие записи в локальные файлы. Браузерный сценарий `test_demo_finance_report_is_readable_on_wide_and_mobile_viewports` проверяет выбор периода и очистку результата при смене периода. Для сохранения синтетического снимка задайте `DASHBOARD_SCREENSHOT_DIR`.
Локальный связанный набор завершился с результатом 192 passed. Pyflakes и git diff --check завершились успешно. Снимок демо сохранён в artifacts/dashboard-preview/inventory-turnover-20261216/inventory-turnover.png.

`python -m pytest -q tests/test_inventory_turnover_command.py` проверяет авторизацию, выбор периода, общую формулу и обработку отсутствующих или повреждённых файлов без подключения к Telegram.
Связанный набор расчёта, команды, справки и манифеста установки дал 44 passed. Pyflakes для bot.py показал два прежних предупреждения, совпадающих с main.

## Динамика продаж в финансах

Браузерный сценарий `test_finance_sales_trend_uses_selected_period_and_clears_stale_data` проверяет график, дневную таблицу, мобильную ширину и очистку при смене периода. Снимок синтетических данных сохранён в `artifacts/dashboard-preview/finance-sales-trend-20261216/`.

## Расширенный тестовый магазин

`python -m pytest -q tests/test_shop_sandbox_scenarios.py tests/test_local_shop.py tests/test_local_shop_supplier.py` проверяет изоляцию и повторяемость сценариев. В частности, заказ остаётся на fake-площадке при временном таймауте, не запускает выдачу во время сбоя и после следующего опроса выдаётся ровно один раз; затем проверяются пустая очередь и целостность склада. Браузерный сценарий `test_demo_shop_scenarios_run_only_on_request` проверяет ручной запуск и десять результатов, а также совпадение числа сценариев в интерфейсе. `SteamCartManager.exe --shop-sandbox-check` выполняет тот же набор без GUI. Используются только SQLite в памяти и синтетические адаптеры.
Последний запуск трёх связанных наборов сценариев, ядра и поставщика: **48 passed**. CLI-сценарий, pyflakes и `git diff --check` прошли.

### Карта покрытия тестового магазина по P11

| Сценарий | Автоматические проверки |
| --- | --- |
| Новый и оплаченный заказ, повтор события | `tests/test_shop_sandbox_scenarios.py::test_scenarios_are_isolated_and_repeatable`; `tests/test_local_shop.py::test_payment_pending_does_not_reserve_and_later_paid_event_delivers`; `test_duplicate_paid_event_delivers_once_and_consumes_reserved_unit` |
| Отмена, возврат, нехватка товара | `tests/test_local_shop.py::test_confirmed_refund_before_delivery_releases_reservation`; `test_cancelled_reservation_is_released_and_late_paid_event_cannot_redeliver`; `test_insufficient_inventory_then_replay_after_stock_arrives` |
| Ошибка API и временный таймаут с повторным опросом | `tests/test_local_shop.py::test_marketplace_timeout_does_not_mutate_order_or_inventory`; `tests/test_local_shop_supplier.py::test_ошибка_fake_поставщика_остаётся_ошибкой_и_не_меняет_склад`; сценарий повторного опроса в `test_scenarios_are_isolated_and_repeatable` |
| Перезапуск и восстановление очереди | `tests/test_local_shop.py::test_persisted_unprocessed_marketplace_event_resumes_after_restart`; `test_restart_recovers_event_from_saved_order_without_platform_replay`; `test_delivery_adapter_exception_is_quarantined_after_restart_without_retry` |
| Конфликт резервирования общего остатка | `tests/test_sqlite_trading_store.py::test_concurrent_reservations_cannot_allocate_the_same_unit`; `tests/test_local_shop.py::test_funpay_and_playerok_cannot_reserve_the_same_last_unit_concurrently` |
| Неизвестный результат и авария транспорта выдачи | `tests/test_local_shop.py::test_unknown_delivery_is_never_retried_after_restart`; `test_delivery_transport_crash_is_recovered_without_a_second_attempt`; зашифрованное восстановление — `tests/test_runtime_backup.py::test_fake_shop_delivery_is_not_repeated_after_encrypted_backup_restore` и `test_unknown_fake_delivery_stays_quarantined_after_encrypted_backup_restore` |
| Ошибка обновления и безопасный откат | `tests/test_telegram_update_handoff.py::test_updater_checks_candidate_files_before_copy_and_preserves_rollback`; `test_incomplete_rollback_marker_blocks_launcher_and_watchdog_restarts`; Windows-установка на временном профиле — `tests/test_install_windows_app.ps1` |
| Восстановление резервной копии и отдельного Windows-профиля | `tests/test_runtime_backup.py::test_cli_creates_and_verifies_coordinated_store_backup`; `test_fake_shop_delivery_is_not_repeated_after_encrypted_backup_restore`; `tests/test_runtime_backup_cross_profile.py::test_import_verify_and_restore_bundle_under_a_separate_windows_profile` |

Пункты P11 распределены между изолированным сценарным магазином и специализированными тестами ядра, updater и резервного копирования. Все интеграционные границы используют fake-сервисы или временные данные; эта карта не является допуском к внешней торговле.

## Журнал установки Windows

`tests/test_windows_install_journal.ps1` проверяет прерывания до и после замены, частичную копию, совпадающий EXE с разными ресурсами и запрет ссылочных путей. `tests/test_install_windows_app.ps1` проверяет восстановление через установщик на временном профиле. Оба сценария выполняются в Windows PowerShell 5.1 и PowerShell 7. Локальные проверки прошли. Сверка дерева реальной сборки и установленной панели показала совпадение 243 файлов.

## Windows-сборка после PR #790

После слияния в `main` (`08d4985e`) post-merge GitHub Actions прошли: `dashboard-browser`, `windows-desktop-build`, Python 3.11/3.12, PowerShell, Playerok SDK и CodeQL. Локально выполнены `scripts/build_windows_app.ps1` и `scripts/install_windows_app.ps1 -PreserveBackups`; сборка и установленный EXE прошли `--smoke-check`, установленный EXE также прошёл `--shop-sandbox-check`. SHA-256 обеих копий: `847AC18A77BDD076A9CFB555A7A390684272FCD819590014F27C87DCA96B8374`. Предыдущая копия — `var/desktop-app-backups/SteamCartManager.backup-20261216-093640-c5791c73`; ярлыки — `var/desktop-shortcuts/`.

Новое нативное окно не удалось вывести на передний план: его перекрыл BotForge Panel, активация SCM завершилась ошибкой. Процесс тестового SCM закрыт. Это не считается визуальным PASS; имеющиеся снимки UI относятся к предыдущему установленному окну. Бот, ASF и торговые действия не запускались.

## Клавиатурная прокрутка Steam-профилей

`tests/test_dashboard_browser.py::test_steam_profiles_table_can_be_scrolled_with_keyboard` проверяет доступность области как именованного региона, подсказку и фактическую прокрутку ArrowRight/ArrowLeft. Связанный профиль viewport-проверок профилей: **7 passed, 123 deselected**. `py -3.12 -m py_compile web_dashboard.py` и `git diff --check` прошли. Снимок Chromium: `artifacts/dashboard-preview/profile-keyboard-scroll-20261216/profile-keyboard-scroll/steam-profiles-keyboard-scroll.png`.

Проверены Chromium при 1440×900, существующие medium/wide и мобильный варианты. Нативный WebView этой правкой не проверялся; реальный Steam/ASF не подключался.

## Актуальная Windows-панель 16.12.2026

`scripts/build_windows_app.ps1` завершился успешно: собранный EXE прошёл `--smoke-check`, `--shop-sandbox-check` и `--plugin-wasm-check`. После `scripts/install_windows_app.ps1 -PreserveBackups` установленный EXE прошёл `--smoke-check` и `--shop-sandbox-check`; SHA-256 сборки и установленной копии совпал (`208B2FB419EEDF18FD6C56388B2FE64DA70BD9B056A949D462721C79F5D2EAD8`). Резерв предыдущей версии создан под `var/desktop-app-backups/`, ярлыки обновлены в `var/desktop-shortcuts/`.

Post-merge Actions для `main` на `0cfd3051a010af90cc449a42aef674f975d1a686`: Python 3.11/3.12, Dashboard browser, Windows build, PowerShell, Playerok SDK smoke и CodeQL прошли; Dependency Review пропущен без изменений зависимостей. Нативное демо-окно перекрывал BotForge Panel, активация завершилась ошибкой; этот capture не считается visual PASS.

Для установленного приложения запущен headless Chromium на loopback URL из accessibility-дерева native окна. Главная ответила HTTP 200; при viewport 1920×1080 и 2560×1440 `document.documentElement.scrollWidth` равен ширине viewport. Проверены русская демо-плашка, предупреждение о синтетических данных, названия FunPay/Playerok и выключенное состояние автовыдачи; page errors — 0. Снимки: `artifacts/dashboard-preview/current-installed-demo-20261216/dashboard-home-1920x1080.png` и `dashboard-home-2560x1440.png`. Данные остаются синтетическими; бот, ASF, внешние API и торговые операции не запускались.

### Русское время снимка и навигация — 16.12.2026

Шесть целевых browser-тестов — **6 passed** на Python 3.12. Проверено русское форматирование UTC-времени, сохранение исходной ISO-строки в `title`, а также группы «Финансы», «Поставщики» и «Модули». Снимок локальной демопанели: `artifacts/dashboard-preview/snapshot-time-localization-20261216/mobile-snapshot-heading/dashboard-overview-service-snapshot-mobile.png`.

### Установленная UI-версия — 16.12.2026

`build_windows_app.ps1` завершился успешно: сборка EXE прошла `--smoke-check`, `--shop-sandbox-check` и `--plugin-wasm-check`; установка прошла `--smoke-check` и `--shop-sandbox-check`. Хеши собранного и установленного EXE совпали: `66C769FE3B54EA313202EAE48FF62D137ECC498F64CE42CBB0679080EAA8414D`. Резерв предыдущей версии: `var/desktop-app-backups/SteamCartManager.backup-20261216-120848-8d039561`.

После слияния PR #797 post-merge workflow для Python checks (run `49723789490`) и CodeQL (run `49723789570`) завершились успешно.

Изолированный демозапуск установленного приложения проверен headless Chromium на `127.0.0.1`: HTTP 200, 0 JavaScript page errors, 0 внешних HTTP-запросов, нет горизонтального переполнения при 1920×1080 и 2560×1440. Проверены русский UTC timestamp, предупреждение о синтетических данных и группы навигации. Снимки: `artifacts/dashboard-preview/installed-dashboard-20261216/`. Нативная поверхность WebView не оценивалась; приложение после проверки закрыто штатно. Бот, ASF и торговые операции не запускались.

### Стабилизация перехвата позднего ответа Steam-профиля — 16.12.2026

Post-merge Dashboard browser run `49837904154` обнаружил гонку в тесте `test_steam_profile_reload_discards_late_metadata_save_response`: Playwright зафиксировал отправку запроса раньше, чем callback `page.route` добавил маршрут в локальный список. В соседнем тесте этого сценария уже использовалось ограниченное ожидание до появления маршрута; такой же цикл до 500 мс добавлен в упавший тест. Продуктовый код не менялся.

После правки целевой тест прошёл **10/10** локальных запусков на Python 3.12. Полный browser suite и GitHub Actions для исправляющего PR должны пройти до слияния. Откат — удалить цикл ожидания из теста; на runtime и данные магазина он не влияет.
## 2026-12-18 — установленное демо и native-предпросмотр Steam-маршрута

- PR CI для #874: Python 3.11/3.12, Dashboard browser, Windows build, PowerShell, Playerok SDK smoke, Windows backup export/import-restore, CodeQL и Dependency Review — успешно.
- Post-merge для `657e9a2c`: Python checks и CodeQL — успешно.
- `scripts/build_windows_app.ps1` и `scripts/install_windows_app.ps1 -PreserveBackups` — код 0; встроенные `--smoke-check` и `--shop-sandbox-check` — успешно.
- SHA-256 собранного и установленного EXE совпал: `0E4B8FB982A1B885DEB043A9535445453CAC38FB1E073AEBE4965FB0244E8B99`.
- Вручную проверен установленный WebView в деморежиме: раздел «Инвентарь Steam», запуск синтетического предпросмотра; результат — профиль №2, 5/5, резерв не создан, внешних запросов нет. Окно закрыто после проверки.
- Снимок браузерного сценария: `artifacts/dashboard-preview/steam-route-preview-20261218/steam-route-preview.png`. Предыдущая установка для ручного отката: `var/desktop-app-backups/SteamCartManager.backup-20261218-063440-14963cb2`.

## Установленная демоверсия и синтетический inbox — 18.12.2026

PR #878: локально проверены API и браузерный сценарий Playerok demo inbox — 2 passed. Проверяется 401 без токена и синтетические чат/сообщения только в изолированном режиме; отправка сообщений не вызывается.

Post-merge CI коммита c4748de79992d8e4f11b9a6e742b0505b1c00c8b прошёл: Python 3.11/3.12, Dashboard browser, Windows build, PowerShell syntax, Playerok SDK smoke, резервный экспорт/восстановление и CodeQL. Проверка зависимостей пропущена, так как зависимости не менялись. Установленный EXE собран локально; smoke-check, shop-sandbox-check и plugin-wasm-check завершились успешно. Native WebView визуально показал русскую главную, Playerok inbox с двумя синтетическими сообщениями и ASF справочные карточки. Окно и сервер после проверки остановлены. Реальные интеграции и операции не запускались.

## Фильтрация окружения дочернего ASF — 18.12.2026

`py -3.12 -m pytest -q tests/test_asf_windows_host.py tests/test_asf_lifecycle.py tests/test_asf_lifecycle_integration.py` — **26 passed, 1 skipped**; `py -3.12 -m pytest -q tests/test_asf_instance_config.py tests/test_desktop_app.py` — **23 passed**. Тесты подтверждают сохранение Windows/.NET путей и удаление синтетических токенов, паролей, ключей, credentials и переменных приложения. Один integration smoke пропущен без `STEAM_CART_ASF_SMOKE_EXE`; реальный ASF не запускался. `git diff --check` прошёл.
## Раздельные страницы системных инструментов — 2026-12-18

`py -3.12 -m pytest -q tests/test_dashboard_browser.py` — **140 passed**. После финальной правки подписи помощника адресный повтор четырёх связанных сценариев — **4 passed**. `test_system_tools_have_independent_navigation_pages` открывает шесть отдельных разделов в Chromium при 1920×1080 и 390×844, проверяет их содержимое, уникальность маршрутов и отсутствие горизонтального переполнения. `test_demo_shop_page_explains_local_read_only_mode` подтверждает, что локальный режим не вызывает API тестовых сценариев. Полный набор также проверяет каждый маршрут на 1920×1080 и 2560×1440. Снимки новых страниц: `artifacts/dashboard-preview/system-pages-navigation-20261218/system-pages-navigation/`. `py_compile`, `pyflakes` и `git diff --check` прошли. Проверялись локальный демосервер и временный локальный read-only сервер; рабочая база, бот, ASF и торговые операции не запускались. Нативный WebView отдельно не проверялся.
## Нативный WebView системных страниц — 2026-12-18

Команды `scripts/build_windows_app.ps1` и `scripts/install_windows_app.ps1 -PreserveBackups` завершились с кодом 0; `--smoke-check` и `--shop-sandbox-check` прошли. SHA-256 собранного `dist/windows/SteamCartManager/SteamCartManager.exe` и установленного `%LOCALAPPDATA%/Programs/SteamCartManager/SteamCartManager.exe` совпал: `F10C9FAE68F23957E6718BF1F9016F14F4B4ECAEEE94E44C85B757E88A0EA3DF`. Вручную просмотрены страницы «Система», «Очереди», «Тестовый магазин», «Помощник администратора», «Резервные копии», «Обновления» в изолированном нативном демо WebView при области 1648×907. Торговые функции, сценарии магазина, создание/проверка резервных копий и проверка обновлений не запускались. После просмотра окно закрыто; процессы панели, бота и ASF не остались. Нативные 1920×1080/2560×1440 не проверялись. Резерв предыдущей установки: `var/desktop-app-backups/SteamCartManager.backup-20261218-234050-b579d96e`.

## 2026-12-18 — статус отметки получателя в таблице заказов

Прогон: `py -3.12 -m pytest -q tests/test_dashboard_orders.py tests/test_web_dashboard_status.py tests/test_dashboard_local.py tests/test_dashboard_browser.py::test_orders_render_safe_recipient_attestation_status_with_caveat tests/test_dashboard_browser.py::test_order_rows_are_scannable_without_desktop_horizontal_scroll tests/test_dashboard_browser.py::test_orders_keep_latest_filter_result` — **178 passed**. Также прошли `py -3.12 -m py_compile services/dashboard_order_read_model.py dashboard_demo.py web_dashboard.py`, `py -3.12 -m pyflakes services/dashboard_order_read_model.py dashboard_demo.py web_dashboard.py` и `git diff --check`. Тесты используют синтетические журналы и локальные серверы; реальные Steam/FunPay, бот, ASF и выдача не запускались.
## Мобильная справка кандидатов ASF — 2026-12-19

В Chromium 390×844 в деморежиме выбраны группа «Steam и ASF» и страница «Плагины ASF». Визуально проверены закреплённая панель, карточки и отсутствие наложения заголовка; после перехода прокрутка равна нулю, ширина документа не превышает viewport. Снимок: `artifacts/dashboard-preview/asf-candidate-mobile-20261219/candidates-390x844.png`. Тест `tests/test_dashboard_browser.py::test_asf_plugin_candidate_guide_is_static_and_separate_from_installed_plugins` — **1 passed**. Нативный WebView и референсы BotForge здесь не проверялись.


## 2026-12-19 — оплаченный заказ Playerok и общий склад

Команда: `py -3.12 -m pytest -q tests/test_playerok_inbox_consumer.py tests/test_sqlite_trading_store.py tests/test_sqlite_task_queue.py tests/test_marketplace_order_adapter.py tests/test_playerok_event_adapter.py tests/test_playerok_inbox_worker.py tests/test_playerok_event_spool.py` — **178 passed**. Проверены атомарное резервирование явной оплаты, отказ на устаревшем claim, повтор до ACK, уже существующий резерв, недостаток остатка и конкуренция двух заказов за последнюю единицу. Конкурентный тест синхронизирует захват событий и использует общую синтетическую ledger-карту; записи временные. Бот, ASF, `C:\CardBot`, площадки, реальные выдачи и внешние API не запускались.


## 2026-12-19 — актуальная браузерная главная Dashboard

`py -3.12 -m pytest -q tests/test_dashboard_browser.py::test_dashboard_visual_notice_and_table_hint_follow_viewport_and_theme` — **1 passed**. Тест выполнен в headless Chromium на изолированном синтетическом демосервере. Проверены viewport 1920×1080 и 2560×1440, тёмная/светлая темы, отсутствие горизонтального переполнения и видимость подсказки таблиц на 390×844. Полностраничные снимки и размеры: `artifacts/dashboard-preview/dashboard-fresh-check-20261219/README.md`. Это не подтверждает native Windows WebView или системный DPI. Внешние подключения и торговые операции не запускались.

## 2026-12-19 — уведомление об оплате после начальной синхронизации

`py -3.12 -m pytest -q tests/test_playerok_orders.py tests/test_plugin_event_replay.py` — **57 passed**. Новый regression сначала падал на пропущенном уведомлении, после исправления проходит и подтверждает ровно одно уведомление при повторе `ITEM_PAID`; тест конфликтного лота также проходит. Полный `py -3.12 -m pytest -q` — **3863 passed, 18 skipped** за 433.95 s. В первом полном прогоне обнаружен существующий таймаут теста четырёх последовательных WASM-событий; окно ожидания увеличено с 10 до 30 секунд, после чего полный набор прошёл. Внешние Playerok/Telegram, бот, ASF, C:\CardBot и торговые операции не запускались.

## 2026-12-19 — неизвестные статусы Playerok

`py -3.12 -m pytest -q tests/test_playerok_event_adapter.py tests/test_playerok_inbox_consumer.py` — **53 passed**. Временная SQLite проверила, что неизвестный статус сделки нормализуется в обезличенный `unknown`, попадает на ручную проверку и не освобождает существующий резерв. Полный `py -3.12 -m pytest -q` — **3870 passed, 18 skipped** за 432.85 s. `py_compile`, `pyflakes` изменённых Python-файлов и `git diff --check` прошли. Сторонние API, bot, ASF, `C:\CardBot`, Telegram и выдача не запускались.

## Импорт Steam-снимков в общий склад — 2026-12-19

`tests/test_steam_inventory_warehouse_import.py` проверяет preview без записи, явное применение, идемпотентный повтор, сохранение единиц, отсутствующих в текущем снимке, атомарный отказ при конфликте товара, проверку владельца, каноничность идентификаторов, строгий булев флаг и блокировку устаревшей/некорректной отметки времени. Импорт принимает пакет только в течение 120 секунд по монотонным часам текущего процесса. Вместе с источником ASF-снимков, аккаунтным inventory, картой товаров и SQLite store: **108 passed**. Полный `py -3.12 -m pytest -q`: **3893 passed, 18 skipped за 442.30 с**. `py_compile` и `pyflakes` новых файлов завершились без ошибок. Использованы изолированные временные SQLite-файлы и fake данные; реальные ASF, Steam, бот, `C:\CardBot` и торговые операции не запускались.

## 2026-12-20 — восстановление Playerok после аварийного завершения процесса

Профиль `py -3.12 -m pytest -q tests/test_playerok_inbox_consumer.py tests/test_playerok_event_spool.py tests/test_trading_recovery.py tests/test_trading_recovery_startup.py` — **46 passed**. Новый тест запускает дочерний Python-процесс, который записывает только синтетическое событие и активный claim во временную SQLite, затем аварийно завершается через `os._exit`; родитель восстанавливает просроченный claim, завершает локальную сверку, создаёт ровно один резерв и подтверждает отсутствие выдачи и повторного резерва. Первый запуск выявил пропущенную переменную ожидаемого события в тесте; после исправления повторный целевой профиль прошёл. Внешние API, бот, ASF, рабочие данные и торговые операции не запускались.

## 2026-12-20 — маршруты Dashboard на ширине нативного окна

В `test_all_dashboard_sections_fit_full_hd_and_qhd_viewports` добавлен viewport **1427×895**, соответствующий проверочному окну Windows Dashboard. Тест прошёл (**1 passed**): каждая ссылка основной навигации открывает существующий раздел, активная ссылка отмечается, горизонтального переполнения и ошибок JavaScript нет. Остальные проверяемые размеры 1648×907, 1707×960, 1920×1080 и 2560×1440 сохранены. Синтетический снимок главной при 1427×895: `artifacts/dashboard-preview/native-route-check-1427-20261220/dashboard-overview-1427.png`. Это браузерная проверка геометрии, а не физическая проверка WebView на таком разрешении; production-сервисы и операции не запускались.

## Контроль фоновых задач Playerok — 2026-12-20

`py -3.12 -m pytest -q tests/test_playerok_monitor.py tests/test_playerok_sdk_chat_contract.py tests/test_playerok_orders.py tests/test_playerok_notifications.py tests/test_playerok_inbox_worker.py` — **189 passed** при локально подключённом закреплённом `PyPlayerokAPI==1.1.5`. Контрактный тест запускает настоящий `PlayerokAccountListener.start()` с подменёнными сетевыми workers, сверяет пять приватных task-ссылок и штатную очистку; внешние запросы не выполняются. Fake-регрессия завершает один worker, проверяет переход монитора в ошибку, ровно один `listener.stop()` и сохранение необработанного события в durable spool. `py_compile`, `pyflakes` изменённых файлов и `git diff --check` прошли. Runtime Playerok, FunPay, Steam, бот, ASF и выдача не запускались.

## Удалённые ASF

Тесты `tests/test_asf_remote_instances.py`, `tests/test_dashboard_remote_asf.py` и `tests/test_dashboard_asf_remote_integration.py` проверяют конфигурацию, авторизацию, маршрутизацию, защиту ответов и размещение истории. HTTP заменён имитациями. Для браузерной проверки используется Playwright. В связанном прогоне 24.12.2026 прошли 195 тестов, после уточнения CLI прошли 6 тестов интеграции. Реальные ASF не запускались.

## Редактор удалённых ASF

Проверки `tests/test_asf_remote_store.py`, `tests/test_dashboard_asf_remote_editor.py` и `tests/test_dashboard_asf_store_integration.py` покрывают запись, конфликты, защиту путей, HTTP и браузерное редактирование. Связанный прогон 24.12.2026 дал 174 passed. Для браузерных тестов использован Edge. Запросы к реальному ASF не выполнялись.


## Общий исполнитель выдачи

`python -m pytest -q tests/test_delivery_execution.py tests/test_local_shop.py tests/test_fake_supplier_shop.py tests/test_local_shop_supplier.py tests/test_sqlite_trading_store.py tests/test_trading_recovery.py` — 143 passed на локальной Windows. Тесты используют временные SQLite и fake-адаптеры. Реальные внешние операции не выполнялись.


## План и шлюз выдачи

`python -m pytest -q tests/test_checked_delivery.py tests/test_delivery_plan.py tests/test_delivery_execution.py tests/test_sqlite_trading_store.py tests/test_steam_set_product_rules.py tests/test_updater_deployment_manifest.py` — 168 passed на локальной Windows. Проверены отключённое исполнение, смена товара, отмена перед созданием попытки, составной резерв и повтор. Использовались временные SQLite и fake-адаптеры.

## 2026-12-30 — просмотр плана выдачи

Проверки tests/test_delivery_plan_read_model.py, tests/test_dashboard_delivery_plan.py, tests/test_dashboard_demo.py и tests/test_updater_deployment_manifest.py завершились успешно, 39 тестов. Отдельный браузерный тест test_delivery_plan_demo_is_read_only_and_switches_with_history прошёл в Edge. Проверены открытие плана, переключение истории и мобильная ширина. Снимки деморежима находятся в artifacts/dashboard-preview/delivery-plan-20261230/. Реальные операции не выполнялись.
## Сверка ASF и цифровая выдача

105 профильных тестов прошли для сервиса ASF, защищённого API панели, локальной панели, адаптера цифровой выдачи и списка установки. Два браузерных сценария Edge проверили карточки сверки, смену профиля и безопасный вывод текста. Цифровая выдача проверена с временным SQLite, зашифрованным хранилищем и fake-транспортом, включая таймауты и запрет повтора. Реальные операции не выполнялись.
## 2026-12-30 — цифровые сценарии тестового магазина

Проверены 4 теста магазина и 18 тестов защищённого адаптера. Проверка списка файлов обновления сначала обнаружила отсутствие supplier_delivery_vault.py. После исправления все 17 проверок списка прошли. Два сценария Edge подтвердили показ результатов и отказ при неполном отчёте. Реальные операции не выполнялись.

## Настройки расширений и снимки G-Engine

Целевые проверки находятся в `tests/test_plugin_settings_schema.py`, `tests/test_plugin_settings_runtime.py`, `tests/test_listing_backup.py`, `tests/test_gengine_catalog_reader.py` и `tests/test_gengine_catalog_cli.py`. Браузерный сценарий `test_signed_plugin_settings_form` в `tests/test_dashboard_browser.py` сохраняет настройки синтетического подписанного модуля во временную базу. Реальные внешние API и торговые операции не используются.

Итог этапа 31.12.2026 — 155 целевых тестов прошли. Сценарий формы отдельно прошёл в Microsoft Edge. Проверены реальные подписанные тестовые модули WebAssembly, сохранение, конфликт версий, отзыв доверия и восстановление базы. [Снимок формы](../artifacts/dashboard-preview/plugin-settings-20261231/README.md).


## Предпросмотр G-Engine в панели

Целевые тесты проверяют валидацию, сортировку, страницы и авторизацию локального API. Браузерный сценарий test_gengine_snapshot_preview_demo использует синтетический JSON и проверяет мобильную ширину и отказ при ошибке формата.


## Подготовка предложения из снимка

Тесты tests/test_gengine_catalog_staging.py проверяют отсутствие записи при просмотре, подтверждение, изменение снимка, конфликт и нулевой локальный остаток. Браузерный сценарий test_gengine_staging_demo проверяет форму и сохранение только в памяти демо.

Итог этапа — 57 целевых тестов прошли. Два сценария Edge подтвердили просмотр и подготовку в деморежиме.

## Проверка двуязычных лотов

Запуск профильных тестов

    python -m pytest -q tests/test_listing_preview.py tests/test_listing_rules.py tests/test_listing_draft_journal.py

Выполнено 45 проверок и два браузерных сценария в Edge. Проверены переключение языка, сохранение переводов в журнале, изменение версии и отклонение недопустимых шаблонов. Реальные площадки не вызывались.

## Сверка возвратов FunPay

    python -m pytest -q tests/test_funpay_refund_consumer.py tests/test_funpay_verified_refund.py tests/test_funpay_inbox_consumer.py tests/test_shop_sandbox_scenarios.py

Выполнены 96 профильных тестов сверки и тестового магазина. Браузерный сценарий проверяет отображение результата в демопанели. Проверены повтор, поздняя оплата, потеря claim и временная недоступность источника. Реальные площадки не вызывались.

## Проверка ZIP ASF

    python -m pytest -q tests/test_asf_plugin_archive_review.py tests/test_updater_deployment_manifest.py

Выполнены 52 проверки ZIP, API, комплектации и браузерного сценария Edge. Профильные проверки используют синтетические ZIP и подменённый хеш только в тестах. Проверяются повреждения, опасные пути, ссылки, шифрование, коллизии, ограничения размера и отсутствие извлечения. Реальные плагины не запускались.

## Сверка резервной DLL ASF

Запустите `python -m pytest -q tests/test_dashboard_browser.py::test_asf_plugin_backup_dll_hash_review_is_local`. Тест проверяет совпадение, различие, неверное имя и сброс выбора на синтетических файлах. Реальный ASF не используется.

## Сверка оплаты с ручной отметкой

Запустите `python -m pytest -q tests/test_digital_review_staging.py tests/test_dashboard_browser.py::test_manual_review_marketplace_requires_explicit_click tests/test_dashboard_browser.py::test_manual_digital_review_demo`. Проверяются совпадение и расхождение количества, неподтверждённая оплата, устаревшие отметки и явный запуск чтения. Используются синтетические данные.

## Активность товара перед выдачей

Проверки `tests/test_delivery_plan.py`, `tests/test_checked_delivery.py` и `tests/test_delivery_material_adapter.py` охватывают отсутствующую и выключенную отметку, изменение после плана и перед отправкой. Используются временная SQLite и fake-транспорт.

## Активность каталога и LittleFox

Запустите `python -m pytest -q tests/test_catalog_activity_editor.py tests/test_dashboard_catalog_activity.py tests/test_supplier_littlefox_staging.py`. Проверки используют временные файлы и демоданные. Браузерные сценарии находятся в `tests/test_dashboard_browser.py`. Для сохранения снимков задайте `DASHBOARD_SCREENSHOT_DIR` внутри папки проекта. На этапе прошли 99 профильных проверок, включая два браузерных сценария в Edge. После уточнения подписи расчёта сценарий LittleFox проверен повторно.

## Полный финансовый CSV

Запустите python -m pytest -q tests/test_financial_report_export.py tests/test_dashboard_financial_csv.py. Браузерный сценарий test_financial_full_csv_download_demo в tests/test_dashboard_browser.py проверяет скачивание, кодировку Excel и сброс кнопки при смене периода. Используются синтетические данные.

Проверки экспорта, HTTP и установочного манифеста прошли (39 тестов). Сценарий скачивания отдельно прошёл в Edge после учёта автоматической загрузки раздела. Дополнительная проверка команды Telegram не запустилась в окружении без rsa.

## Пакетная подготовка LittleFox

Проверки расчёта, конфликтов и атомарного сохранения находятся в профильных тестах LittleFox. Браузерный сценарий `test_littlefox_batch_staging_demo_quote_and_save` проверяет изменение количества и повторный предпросмотр на синтетическом каталоге.

Профильные проверки прошли, включая откат транзакции. Три браузерных сценария прошли в Edge. После уточнения отображения цены пакетный сценарий повторно прошёл. Один HTTP-тест после прерывания соединения Windows прошёл при отдельном повторе.

## Периоды отчёта администратора

Проверки tests/test_admin_report_period.py и tests/test_store_assistants_dashboard.py сравнивают границы периода, статусы и ответы API. Браузерный сценарий test_admin_period_report_download_demo проверяет скачивание и сброс отчёта при смене периода. На этапе прошли 45 профильных проверок, включая Edge и проверку манифеста.

## SSH-туннель панели

Запустите .	ests	est_connect_dashboard_ssh.ps1 и python -m pytest -q tests/test_run_dashboard.py tests/test_updater_deployment_manifest.py. PowerShell-проверка использует ssh -G при наличии OpenSSH и не подключается к серверу. Проверяются ограничения аргументов и отсутствие дополнительных пробросов.

### Проверка хранилища одного сервера

Запустите `python -m pytest -q tests/test_single_host_storage.py`. Тесты используют временный каталог и отдельные процессы Python. Они проверяют конкурирующие блокировки, копирование и восстановление, оценку времени, отказ для сетевой файловой системы и отсутствие изменений соседних файлов. Реальные базы не открываются.

### Фоновая панель

Запустите `python -m pytest -q tests/test_dashboard_token_file.py tests/test_dashboard_systemd_unit.py tests/test_run_dashboard.py`. Тесты проверяют валидацию и сокрытие токена, параметры шаблона и запуск панели с подставным сервером. На Linux при наличии `systemd-analyze` дополнительно проверяется синтаксис unit-файла без запуска службы.

### Watchdog панели

Запустите `python -m pytest -q tests/test_dashboard_systemd_notify.py tests/test_dashboard_systemd_unit.py`. Тесты проверяют уведомления, завершение потока, локальный HTTP-ответ и обработку ошибок. Unix-сокет проверяется на POSIX.

### Сравнение цен площадок

Запустите `python -m pytest -q tests/test_platform_pricing_preview.py tests/test_platform_pricing_http.py tests/test_dashboard_browser.py::test_platform_pricing_comparison_demo`. Проверяются отдельные комиссии, история, отказ при некорректных параметрах, HTTP-авторизация и браузерная форма без запросов записи.

## ID лота из ответа FunPay

`python -m pytest -q tests/test_funpay_order_offer_link.py` проверяет синтетический полный ответ, резерв без выдачи, полный возврат, некорректные ID, продавца и явный выбор источника. Сеть и реальные аккаунты не используются. Вместе с существующими тестами чтения, цифровой сверки, возврата и очереди локально выполнено 90 тестов.

## Сквозная сверка FunPay в тестовом магазине

Сценарий использует SQLite в памяти и синтетические ответы без сети. Проверяются совпадающий лот, отсутствие лота, чужой лот, повтор и возврат после начала выдачи. Команда `python -m pytest -q tests/test_shop_sandbox_scenarios.py tests/test_funpay_order_offer_link.py` проверяет сценарий и транспортные границы.

## Правила Auto Pricing

python -m pytest -q tests/test_pricing_rules.py tests/test_platform_pricing_preview.py tests/test_platform_pricing_http.py проверяет версии, конфликты записи, приоритет товара, минимальную прибыль, валюту, ограничение изменения и HTTP-авторизацию. Демо изолировано между серверами. Браузерный тест test_demo_pricing_rules_editor_applies_scoped_rules проверяет редактор и сравнение на широком и мобильном экранах.

## Пошаговая песочница магазина

Запустите python -m pytest -q tests/test_shop_sandbox_playground.py tests/test_dashboard_shop_playground_api.py. Браузерный сценарий — tests/test_dashboard_browser.py::test_shop_playground_demo_replay. Проверки используют только синтетические данные и SQLite в памяти.
