# Матрица приёмки функций

Срез исходников цикла после PR #1248. Матрица показывает наличие пути в интерфейсе и место проверки. Наличие теста в репозитории само по себе не означает успешного запуска на этом ПК. Результаты текущего прогона и Windows-проверки следует читать вместе с [порядком проверки](CONTINUOUS_QUALITY.md) и отчётом прогона. Исторические результаты не подтверждают текущую эксплуатацию.

Результаты цикла сохранены в [отчёте](QUALITY_CYCLE_20270102.md).

## Как читать

- **Код / тест** означает, что реализация и профильный тест найдены. Обычно тест использует подставные ответы, временные файлы или SQLite. Реальная интеграция этим не подтверждается.
- **Демо UI** означает синтетическую панель. Проверенные в WebView2 страницы перечислены в [снимках](../artifacts/dashboard-preview/native-webview-100-20261229/README.md). Они не проверяют авторизацию площадок.
- **Нет live** означает, что актуальная проверка через установленное приложение или Telegram на рабочем подключении здесь не подтверждена. Команда в таблице указывает обработчик, а не факт доставки ответа Telegram.
- **—** означает, что отдельная команда в перечне обработчиков не найдена. Не означает отсутствия функции в другом интерфейсе.
- Реальные покупки, продажи, сообщения покупателям, обмены и включение автовыдачи требуют отдельного разрешения. Успех синтетической проверки не даёт разрешения на такие действия.

## Интерфейсы и управление

| Функция | Windows / Web Dashboard | Telegram | Доказательство и граница |
|---|---|---|---|
| Главная, показатели, фильтры, графики | Главная | `/status` | Код / тест [главной](../tests/test_dashboard_home_trend.py), [обзора](../tests/test_dashboard_overview_currency.py). Демо UI, нет live. |
| Поиск разделов, навигация, темы, доступ | Меню, поиск, тема, доступ | — | Код / тест [браузера](../tests/test_dashboard_browser.py), [токена](../tests/test_dashboard_token_file.py). Нет live. |
| Состояние системы, очереди, предупреждения | Система, очереди | `/status`, `/automation_status` | Код / тест [состояния](../tests/test_web_dashboard_status.py), [переходов](../tests/test_dashboard_warning_navigation.py). Демо UI, нет live. |
| Журналы с маскированием | Журналы | — | Код / тест [журналов](../tests/test_dashboard_logs.py). Нет live. |
| Настройки и остановка автоматизации | Настройки, автоматизация | `/automation_status`, `/automation_stop` | Код [бота](../bot.py), [границы безопасности](SECURITY.md). Реальное изменение конфигурации не проверено. |
| Помощник администратора | Помощник администратора | `/ai` | Код / тест [помощника](../tests/test_admin_assistant.py), [панели](../tests/test_store_assistants_dashboard.py). Нет live. |
| Консультант и FAQ покупателей | Черновик ответа, сообщения | `/buyer_preview`, `/faq_preview` | Код / тест [консультанта](../tests/test_buyer_consultant.py), [черновика](../tests/test_funpay_reply_dashboard.py). Отправка покупателю не проверялась. |
| Локальный тестовый магазин, сбои и восстановление | Тестовый магазин | — | Код / тест [сценариев](../tests/test_shop_sandbox_scenarios.py), [игровой площадки](../tests/test_shop_sandbox_playground.py). Только синтетика. |
| Фоновая панель Windows | Запуск и диагностика | — | Код / тест [задачи](../tests/test_windows_dashboard_task.py), [управления](../tests/test_windows_dashboard_task_manager.py). Регистрация и восстановление на отдельной машине остаются отдельной проверкой. |
| Настольное приложение | Ярлыки, демо, локальный режим, диагностика | — | Код / тест [приложения](../tests/test_desktop_app.py), [диагностики](../tests/test_desktop_diagnostics.py), [запуска](../tests/test_desktop_startup_health.py). Фактический результат установки фиксируется в отчёте прогона. |

## Заказы и выдача

| Функция | Windows / Web Dashboard | Telegram | Доказательство и граница |
|---|---|---|---|
| Заказы FunPay, проверка оплаты и связи с товаром | FunPay, заказы, сверка кандидата | `/fp`, `/fp_status`, `/fp_status` через `/fp_status`, `/fporders`, `/fporder` | Код / тест [заказов](../tests/test_funpay_orders.py), [сверки](../tests/test_funpay_reconciliation_runtime.py), [аттестаций](../tests/test_funpay_attestation_review.py). `/fp` и `/fp_status` только чтение. Независимый машинный контракт связи лота с заказом не подтверждён, см. [Issue 133](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/133). |
| Заказы Playerok, события и количество | Playerok, ручные отметки, заказы | `/playerok_core_preview`, `/catalog_playerok_bind` | Код / тест [очереди](../tests/test_playerok_inbox_consumer.py), [количества](../tests/test_playerok_listing_quantity_dashboard.py), [контракта SDK](../tests/test_playerok_sdk_chat_contract.py). Количество не считать подтверждённым SDK без независимого источника. Нет live. |
| История, сообщения площадок | FunPay, Playerok, сообщения | `/fporders` | Код / тест [чтения чата](../tests/test_funpay_chat_reader.py), [Playerok](../tests/test_playerok_chat_reader.py), [истории продаж](../tests/test_dashboard_playerok_sales_history.py). Отправка сообщений не проверялась. |
| Общий склад и атомарный резерв | Склад, заказы, связь резерва | `/stock_status` | Код / тест [ядра](../tests/test_trading_core.py), [связи FunPay](../tests/test_funpay_core_reservation_bridge.py), [резерва Playerok](../tests/test_playerok_steam_reservation.py). Подключение отдельных режимов условное, см. [состояние](CURRENT_STATE.md). Нет live. |
| Выдача Steam, владелец, получатель, результат | Steam, заказ, ручная сверка | `/fpreceiver`, `/fpofferresolve` | Код / тест [получателя](../tests/test_steam_recipient_evidence.py), [транспорта](../tests/test_steam_trade_transport.py), [статуса](../tests/test_steam_offer_status.py). Реальный обмен и подтверждение не выполнялись. |
| Цифровой склад, выдача и ручная проверка | Склад, заказы, план выдачи | `/stock_status` | Код / тест [ручного склада](../tests/test_dashboard_manual_stock.py), [плана](../tests/test_dashboard_delivery_plan.py), [песочницы](../tests/test_shop_sandbox_scenarios.py). Реальная выдача отключена. |
| Повтор, сбой, таймаут, неизвестный результат | Заказы, тестовый магазин, система | `/fporder` | Код / тест [восстановления](../tests/test_trading_recovery.py), [запуска](../tests/test_trading_recovery_startup.py), [сценариев](../tests/test_shop_sandbox_scenarios.py). Нужна проверка каждого пути в установленном интерфейсе. |
| Возврат и снятие резерва | Заказы, ручная проверка | `/fprefundresolve`, `/fprelease` | Код / тест [возврата FunPay](../tests/test_funpay_verified_refund.py), [регрессий](../tests/test_funpay_refund_regressions.py), [Playerok](../tests/test_playerok_refund_runtime_wiring.py). Реальный возврат не выполнялся. |
| Уведомления и финансовый учёт выдачи | Система, финансы | `/financial_preview` | Код / тест [сверки](../tests/test_financial_delivery_reconciliation.py), [уведомлений](../tests/test_playerok_notifications.py). Внешняя доставка уведомления не подтверждена. |

## Каталог, поставщики и эксплуатация

| Функция | Windows / Web Dashboard | Telegram | Доказательство и граница |
|---|---|---|---|
| Каталог, карточки, привязки и количество | Каталог, лоты | `/catalog`, `/catalog_wizard`, `/catalog_add`, `/catalog_update`, `/catalog_remove`, `/catalog_quantity_set`, `/catalog_funpay_bind`, `/catalog_playerok_bind`, `/catalog_funpay_preview`, `/catalog_audit` | Код / тест [редактора](../tests/test_catalog_product_editor.py), [привязок](../tests/test_digital_binding_editor_dashboard.py), [аудита](../tests/test_catalog_audit.py). Не подтверждает публикацию лота. |
| Лоты и синхронизация остатков | Лоты, предпросмотр | `/catalog_funpay_preview`, `/playerok_core_preview` | Код / тест [лотов](../tests/test_listing_dashboard.py), [ёмкости Steam](../tests/test_listing_steam_capacity_browser.py), [сверки цены](../tests/test_pricing_listing_reconciliation.py). Запись площадки не проверялась. |
| Steam-профили и инвентарь | Steam, профили, инвентарь | `/asf_status` | Код / тест [профилей](../tests/test_steam_account_panel.py), [импорта](../tests/test_steam_profile_import.py), [сверки владельца](../tests/test_steam_asf_identity.py). Нет актуального live IPC/Steam. |
| ASF состояние, фарм, плагины | Steam / ASF | `/asf_status` | Код / тест [IPC](../tests/test_steam_status_asf_route.py), [плагинов](../tests/test_asf_plugin_evidence.py), [матрица возможностей](ASF_CAPABILITY_MATRIX.md). Исторические отдельные smoke в [доказательствах](EVIDENCE/). Запуск и изменение ASF не проверяются автоматически. |
| Поставщики, каталог, сопоставления | Поставщики, каталог, предпросмотр | `/suppliers`, `/supplier_catalog`, `/supplier_import_preview`, `/supplier_compare` | Код / тест [G-Engine](../tests/test_gengine_catalog_reader.py), [LittleFox](../tests/test_supplier_littlefox_contract.py), [сопоставлений](../tests/test_supplier_mapping_store.py). Реальные закупки запрещены; live зависит от доступной авторизации. |
| Ошибки, таймауты и ограничения поставщиков | Поставщики, система | `/suppliers` | Код / тест [HTTP](../tests/test_supplier_http.py), [Retry-After](../tests/test_supplier_retry_after.py), [здоровья](../tests/test_supplier_health_monitor.py). Подставной транспорт. |
| Цены, комиссии, Auto Pricing | Цены, лоты | `/catalog_price_set`, `/pricing_preview`, `/pricing_dry_run`, `/pricing_scenario` | Код / тест [правил](../tests/test_pricing_rules.py), [планировщика](../tests/test_pricing_schedule_runner.py), [панели](../tests/test_pricing_dashboard.py). Публикация цен запрещена. |
| Финансы, прибыль, выгрузка | Финансы, аналитика | `/financial_preview`, `/inventory_turnover` | Код / тест [аналитики](../tests/test_financial_analytics.py), [расходов](../tests/test_financial_expenses.py), [выгрузки](../tests/test_financial_report_export.py). Нет live сверки с выплатами. |
| Спрос, пополнение, рынок | Аналитика, рынок, склад | `/demand_preview`, `/replenishment_preview`, `/market_preview`, `/purchase_preview` | Код / тест [спроса](../tests/test_demand_model.py), [пополнения](../tests/test_replenishment_preview.py), [покупки](../tests/test_supplier_purchase.py). Реальных закупок не было в этом срезе. |
| Плагины, права и события | Модули | `/plugins`, `/plugin_plan`, `/plugin_plan_set`, `/plugin_plan_action`, `/plugin_plan_preview`, `/plugin_plan_audit` | Код / тест [реестра](../tests/test_plugin_registry.py), [событий](../tests/test_plugin_event_manifest.py), [WASM](../tests/test_plugin_wasm_preview.py), [SDK](PLUGIN_SDK.md). Проверка изолированная. |
| Уведомление администратора | Система, очереди | `/notify_test` | Код / тест [уведомлений](../tests/test_playerok_notifications.py). `/notify_test` не запускать без разрешения на внешнее сообщение. |
| Резервирование данных и восстановление | Резервные копии | — | Код / тест [хранилища](../tests/test_live_store_backup.py), [восстановления](../tests/test_runtime_backup_restored.py), [инструкция](RECOVERY.md). Реальная копия требует отдельного зафиксированного результата восстановления. |
| Обновление, откат, watchdog | Обновления, система | `/watchdog_status` | Код / тест [watchdog](../tests/test_watchdog_runner.py), [обновления Windows](../tests/test_windows_update_package.py). Фактическая установка, обновление и откат фиксируются отдельно. |

## Telegram и безопасная приёмка

Список команд берётся из декораторов [bot.py](../bot.py). Существуют также `/start`, `/help`, `/shop`, `/reset`, `/fpcoldstart`, `/fpdiag`, `/fp_set_key`, `/fpofferresolve`, `/fprefundresolve`, `/fprelease`. Команды изменения состояния не вызывать на рабочих данных при проверке. [Локальная проверка обработчиков](../scripts/verify_telegram_handlers.py) заменяет отправку сообщений сборщиком и не подтверждает соединение с Telegram. [Проверки обработчиков](../tests/test_telegram_handler_checks.py) и [передачи обновлений](../tests/test_telegram_update_handoff.py) дополняют её. Для проверки через настоящий Telegram требуется разрешённый тестовый чат и явный допуск на отправку ответа.

Результат приёмки торгового цикла считается сквозным только при прослеживаемом заказе от события оплаты до подтверждения выдачи, уведомления и финансовой записи. Тестовый магазин и профильные тесты дают свидетельства только для синтетического пути. Для рабочего допуска отдельно нужны свежие проверки подключений на чтение и разрешение владельца на реальный торговый сценарий. Непроверенные внешние операции остаются открытыми.

В текущем цикле добавлен изолированный сценарий шифрования, восстановления и повтора заказа. Проверяются привязки и шаблоны, состояние модулей, каталог, финансовый журнал, единственный вызов тестового поставщика и отказ при несовпадении владельца. Доказательство ограничено синтетическим профилем и тестовым поставщиком. См. [сценарий](../tests/test_seller_backup_replay.py) и [границы проверки](CONTINUOUS_QUALITY.md).
