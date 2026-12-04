# Codex progress

## P0-01 — проверка получателя Steam Offer

- Статус: DONE
- Результат: добавлена fail-closed preflight-проверка независимого expected Steam Account ID до Steam POST.
- Изменённые файлы: `bot.py`, `services/steam_offer_service.py`, `tests/test_steam_offer_service.py`
- Проверки: `py -m pytest -q tests/test_steam_offer_service.py` — 4 passed; `git diff --check` — PASS.
- Следующая задача: P0-02.

## P0-02 — защита от повторной выдачи

- Статус: DONE
- Результат: подтверждено, что replay, `sending`, `delivery_uncertain`, restart/cold-start и неопределённые ответы Steam блокируют второй offer; production-дефект не найден.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_funpay_orders.py -k "replayed_trade_url or send_trade_offer or delivery_uncertain or cold_start or register_funpay_payment" tests/test_steam_offer_status.py tests/test_steam_offer_service.py` — 12 passed, 108 deselected; `git diff --check` — PASS.
- Следующая задача: P0-03/P0-04 — аудит ledger, состояний и резервирования склада.

## P0-03/P0-04 — ledger, состояния и резервирование склада

- Статус: DONE
- Результат: подтверждены идемпотентность платежей и резервов, запись reservation до изменения кэша, restart-safe фильтрация зарезервированных asset ID, fail-closed восстановление повреждённых reservation и ручная проверка возвратов после начала Steam-операции; production-дефект не найден.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_funpay_orders.py -k "reserve or reservation or restore_reserved_assets or filter_reserved_assets or register_funpay_payment or register_funpay_refund or cold_start or refund or stock" tests/test_stock_adapter_funpay_reservation.py tests/test_stock_model.py tests/test_funpay_ledger_fail_closed.py` — 44 passed, 85 deselected; `git diff --check` — PASS.
- Следующая задача: P0-05 — read-only проверка FunPay Golden Key и команд `/fp`, `/fp status`, `/fp_status`.

## P0-05 — FunPay Golden Key и read-only команды

- Статус: DONE
- Результат: подтверждено, что `/fp`, `/fp status` и `/fp_status` не записывают Golden Key или конфигурацию; изменение ключа выполняется только через `/fp_set_key`.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_funpay_readonly_commands.py tests/test_panel_status_commands.py -k "funpay or golden or fp or status"` — 27 passed; `git diff --check` — PASS.
- Следующая задача: P0-06 — ошибки FunPay/Steam и secret-free диагностика.

## P0-06 — ошибки FunPay/Steam и secret-free диагностика

- Статус: DONE
- Результат: подтверждены fail-closed обработка timeout, HTTP 429/5xx и неполных Steam-ответов, quarantine неопределённых результатов, secret-redacting formatter для логов и отсутствие Trade URL/Golden Key в audit-сообщениях.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_log_redaction.py tests/test_funpay_orders.py -k "secret or redaction or audit or timeout or unknown or 429 or send_trade_offer" tests/test_steam_offer_status.py tests/test_steam_offer_service.py` — 16 passed, 106 deselected; `git diff --check` — PASS.
- Следующая задача: P0-07 — Telegram-команды, права доступа, callback handlers и FSM.

## P0-07 — Telegram-команды, права доступа, callbacks и FSM

- Статус: DONE
- Результат: подтверждены admin/private-chat проверки, callback authorization, защита update/FunPay selection callbacks, read-only status handlers и безопасная обработка `/start`; production-дефект не найден.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_telegram_handler_checks.py tests/test_telegram_update_handoff.py tests/test_admin_help.py tests/test_panel_status_commands.py` — 43 passed; `git diff --check` — PASS.
- Следующая задача: P1 — Windows-запуск, защита от двух экземпляров, watchdog и heartbeat.

## P1 — Windows-запуск, single-instance, watchdog и heartbeat

- Статус: DONE
- Результат: подтверждены Windows single-instance mutex, autostart guard, heartbeat, stale/missing heartbeat fail-closed поведение и bounded watchdog restart policy; production-дефект не найден.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_win_autostart.py tests/test_watchdog_runner.py tests/test_watchdog_model.py tests/test_heartbeat.py tests/test_health_service.py` — 28 passed; `git diff --check` — PASS.
- Следующая задача: P1 — read-only проверка updater, backup и rollback без запуска обновления.

## P1 — updater, backup и rollback

- Статус: DONE
- Результат: подтверждены SHA revalidation, CheckOnly, проверка Python/PowerShell-кандидатов до копирования, backup и rollback при ошибке, безопасный handoff после остановки бота и credential-manager contract без вывода токена.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_telegram_update_handoff.py` — 23 passed; `powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tests/test_update_bot_integrity.ps1` — PASS; `powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tests/test_update_bot_credential_manager.ps1` — PASS; `git diff --check` — PASS.
- Следующая задача: P1 — read-only аудит Telegram Dashboard и системной диагностики.

## P1 — Telegram Dashboard и системная диагностика

- Статус: DONE
- Результат: подтверждены admin/private ограничения, read-only FunPay/stock/watchdog/automation/system status handlers и fail-closed отображение повреждённых heartbeat/состояний; production-дефект не найден.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_system_status.py tests/test_automation_status.py tests/test_watchdog_status.py tests/test_panel_status_commands.py` — 24 passed; `git diff --check` — PASS.
- Следующая задача: P2 — read-only аудит склада, каталога, 1/5 сетов и остатков.

## P2 — склад, каталог, 1/5 сетов и остатки

- Статус: DONE
- Результат: подтверждены модели остатков и каталога, расчёт 1/5 сетов, связь reservation с доступным складом, безопасные изменения локального каталога и fail-closed пороги остатков; production-дефект не найден.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_stock_model.py tests/test_stock_adapter_funpay_reservation.py tests/test_product_catalog.py tests/test_catalog_quantity.py tests/test_catalog_price.py tests/test_product_model.py tests/test_catalog_audit.py tests/test_stock_thresholds.py tests/test_stock_threshold_mutations.py` — 52 passed; `git diff --check` — PASS.
- Следующая задача: P2 — read-only проверка supplier adapters и preview/import boundaries без закупок.

## P2 — supplier adapters и preview/import boundaries

- Статус: DONE
- Результат: подтверждены read-only HTTP supplier adapter, безопасная обработка env-конфигурации, dry-run purchase/replenishment previews и отсутствие автоматических закупок или импорта в production-путь.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_supplier_http.py tests/test_supplier_http_env.py tests/test_supplier_model.py tests/test_supplier_preview.py tests/test_supplier_status.py tests/test_supplier_status_command.py tests/test_supplier_catalog_command.py tests/test_purchase_preview.py tests/test_replenishment_preview.py tests/test_preview_commands.py` — 55 passed; `git diff --check` — PASS.
- Следующая задача: P3 — read-only аудит pricing, себестоимости, минимальной рентабельности и DRY RUN.

## P3 — pricing, себестоимость, рентабельность и DRY RUN

- Статус: DONE
- Результат: подтверждены расчёт себестоимости/прибыли, минимальная рентабельность, ограничения бюджета и валют, рыночная история и pricing preview без изменения реальных цен.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_profit_model.py tests/test_financial_preview.py tests/test_market_preview.py tests/test_market_history.py tests/test_purchase_preview.py tests/test_replenishment_preview.py` — 41 passed; `git diff --check` — PASS.
- Следующая задача: P4 — read-only аудит AI-консультанта, FAQ, подтверждённых данных и ограничений действий.

## P4 — AI-консультант и безопасные рекомендации

- Статус: DONE
- Результат: подтверждены ответы только по переданным подтверждённым данным, отказ от выдумывания рыночных сведений, передача ценовых решений оператору и отсутствие самостоятельных действий по выдаче, ценам или финансам.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_ai_consultant.py tests/test_preview_commands.py tests/test_admin_help.py` — 12 passed; `git diff --check` — PASS.
- Следующая задача: P5 — read-only аудит подключаемых интеграций, аналитики и migration/backup boundaries.

## P5 — интеграции, аналитика и migration/backup boundaries

- Статус: DONE
- Результат: подтверждены plugin registry/preview boundaries, FunPay/Playerok analytics на синтетических данных, restart-safe optional adapter behavior и отсутствие миграций или изменений внешних площадок в текущем цикле.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_plugin_registry.py tests/test_plugin_preview.py tests/test_sales_analytics.py tests/test_financial_analytics.py tests/test_demand_model.py tests/test_demand_preview.py tests/test_playerok_orders.py tests/test_playerok_monitor.py tests/test_cloud_codex_workflow.py` — 112 passed; `git diff --check` — PASS.
- Следующая задача: повторно открыть только подтверждённые BLOCKED пункты — независимый expected Steam recipient и безопасная controlled acceptance procedure.

## Acceptance readiness — read-only audit

- Статус: BLOCKED
- Результат: эксплуатационный runbook и readiness-документы согласованы; реальные операции явно требуют отдельного разрешения. `AL2A2JLW` оставлен в ручном разборе с сохранённым резервом; повторная выдача запрещена.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: read-only сверка `docs/ACCEPTANCE_RUNBOOK.md`, `docs/CURRENT_STATE.md`, `docs/LAUNCH_READINESS_CHECKLIST.md`, `docs/READINESS_CHECKLIST.md`; реальные операции не выполнялись.
- Причина блокировки: отсутствует независимый trusted Steam recipient ID и отдельное разрешение на controlled acceptance trade.
- Следующая задача: ожидать появления независимого источника recipient ID или отдельного разрешения на controlled acceptance; до этого выполнять только read-only/dry-run проверки.

## Финальная локальная валидация текущего цикла

- Статус: DONE
- Результат: полный локальный набор и репозиторные safety-проверки прошли; внешние операции не выполнялись.
- Изменённые файлы: `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q` — 607 passed; `py scripts/verify_no_tracked_secrets.py` — OK; `py scripts/verify_no_tracked_runtime_files.py` — OK; `py scripts/verify_line_endings.py` — PASS; `git diff --check` — PASS.
- Следующая задача: ожидать только разрешённого снятия acceptance-блокировки; до этого сохранять read-only/dry-run режим.

## Trusted Steam recipient validation — fail-closed

- Статус: BLOCKED
- Результат: FunPay delivery передаёт только сохранённое `expected_steam_partner_id`, а отправка Steam блокируется при отсутствующем или несовпадающем expected ID. Steam profile lookup по partner из той же Trade URL не считается независимым доказательством.
- Изменённые файлы: `bot.py`, `services/steam_offer_service.py`, `tests/test_steam_offer_service.py`
- Проверки: `py -m pytest -q tests/test_steam_offer_service.py tests/test_funpay_orders.py -k "replayed_trade_url or send_trade_offer or recipient or strict_offer" tests/test_steam_offer_status.py` — 12 passed, 109 deselected; `py -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_without_independent_expected_recipient or send_trade_offer_without_reservation"` — 2 passed, 112 deselected; комбинированный recipient/FunPay regression набор — 140 passed; secret scan — OK; runtime scan — OK; `git diff --check` — PASS.
- Причина блокировки: доверенный ожидаемый Steam ID независимо от Trade URL пока не предоставляется системой.
- Следующая задача: сохранять эту блокировку до появления независимого источника expected Steam Account ID; продолжать автономные задачи, не зависящие от неё.

## Исправление Telegram-формы команды /fp

- Статус: DONE
- Результат: `/fp@BotName` и `/fp@BotName status` нормализуются и попадают в существующий read-only status handler.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`
- Проверки: `py -m pytest -q tests/test_funpay_readonly_commands.py` — 19 passed; `git diff --check` — PASS.
- Следующая задача: следующая независимая безопасная проверка в очереди P1/P2.

## Аргументы read-only команды /fp

- Статус: DONE
- Результат: подтверждено, что неподдерживаемые аргументы, в том числе адресованные формы команды, получают подсказку и не вызывают статусный ping.
- Изменённые файлы: `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`
- Проверки: `py -m pytest -q tests/test_funpay_readonly_commands.py` — 19 passed; `git diff --check` — PASS.
- Следующая задача: следующая независимая безопасная проверка P1/P2; Steam delivery остаётся fail-closed до доверенного expected recipient ID.

## Steam ID и подтверждение принятого offer

- Статус: DONE для проверок ID и безопасного ledger-перехода; отправка остаётся BLOCKED без независимого expected ID.
- Результат: нормализация отклоняет нулевые и выходящие за диапазон unsigned 32-bit account ID значения. Автозавершение принятого offer теперь требует `expected_steam_partner_id`; при его отсутствии заказ переводится в `delivery_uncertain`, резерв сохраняется, требуется ручная сверка.
- Изменённые файлы: `services/steam_offer_service.py`, `bot.py`, `tests/test_steam_offer_service.py`, `tests/test_steam_offer_status.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_steam_offer_service.py tests/test_steam_offer_status.py` — 9 passed; расширенный связанный набор `py -m pytest -q tests/test_steam_offer_service.py tests/test_steam_offer_status.py tests/test_funpay_orders.py` — 123 passed; `git diff --check` — PASS. Проверка добавленных строк diff на секретные маркеры совпадений не обнаружила. Git вывел только предупреждение о будущей нормализации CRLF/LF в ранее изменённом тестовом файле.
- Следующая задача: продолжить read-only аудит P0/P1 на независимые места, где ID из Trade URL принимается за доверенного покупателя.

## Подписи Steam ID в карточке FunPay-заказа

- Статус: DONE
- Результат: карточка отдельно показывает partner, извлечённый из Trade URL, и `expected_steam_partner_id`; отсутствующее независимое значение обозначается как «не задано». Локальный FunPay buyer ID не является Steam ID и не используется как доказательство получателя.
- Изменённые файлы: `services/funpay_order_service.py`, `tests/test_funpay_order_service.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_funpay_order_service.py` — 2 passed; `git diff --check` — PASS (есть только ранее наблюдавшееся предупреждение Git о нормализации CRLF/LF в другом изменённом тестовом файле).
- Следующая задача: искать в коде и интеграционных данных независимое подтверждение Steam ID; не выводить его из trade-ссылки или FunPay user ID.

## Диагностика отсутствующего expected Steam ID

- Статус: DONE
- Результат: отсутствие независимого expected ID теперь возвращает отдельный исход `recipient_unverified`; FunPay-заказ сохраняется в `review` с причиной ручной проверки и прежним резервом. Повторная trade-ссылка блокируется до появления подтверждённого ID. Уведомление оператору не предлагает прислать ссылку повторно и сообщает, что Steam POST не выполнялся.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанные FunPay и Steam regressions — 129 passed; `git diff --check` — PASS. Добавленные строки не содержат совпадений с проверяемыми маркерами секретов. В текущем цикле реальные операции и данные заказов не запускались/не менялись.
- Следующая задача: продолжить проверку безопасных маршрутов восстановления и ручной верификации получателя; не обходить блокировку без независимого ID.

## Проверка `/fprelease` для recipient review

- Статус: DONE
- Результат: подтверждено, что явная админ-команда может вернуть в склад резерв заказа `review/recipient_unverified`, поскольку эта ветка формируется только до Steam POST. Если у заказа есть Steam offer ID, release блокируется; `delivery_uncertain` также остаётся заблокированным существующей проверкой.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: FunPay/Steam order regression набор — 131 passed; `git diff --check` — PASS.
- Следующая задача: продолжить аудит независимых путей ручной проверки получателя и их аудита; не освобождать резервы для неопределённых доставок.

## Ручное завершение заказа с проблемой Steam recipient

- Статус: DONE
- Результат: `/fpofferresolve accepted` больше не может закрыть `wrong_recipient`/`recipient_unverified` одним фактом принятия offer. Для такого случая требуются независимый expected ID, совпадающий Steam-history partner ID и точное число зарезервированных карточек. Проверенные данные и Telegram admin ID записываются в ledger. При несовпадении заказ и резерв не меняются.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `docs/ACCEPTANCE_RUNBOOK.md`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam набор — 138 passed; `git diff --check` — PASS.
- Следующая задача: продолжить аудит P0 переходов состояния после ручного разрешения и сохранения evidence; независимый источник expected ID всё ещё обязателен.

## Повтор после `returned` при неподтверждённом получателе

- Статус: DONE
- Результат: после ручного возврата offer заказ с причиной `wrong_recipient` или `recipient_unverified` блокируется до повторного резервирования, пока не появится корректный independent expected ID. Уточнена ручная процедура в acceptance runbook; принятие offer закрывает такие заказы только при сверке получателя и точного числа карточек.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `docs/ACCEPTANCE_RUNBOOK.md`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam набор — 140 passed; `git diff --check` — PASS.
- Следующая задача: продолжить аудит иных ручных переходов и тестировать их без реальных вызовов Steam.

## Подтверждение Steam-инвентаря перед `/fpofferresolve returned`

- Статус: DONE
- Результат: ручное восстановление резерва теперь требует read-only подтверждения, что все точные зарезервированные asset ID находятся в инвентаре продавца. Если проверка не удалась или предметы отсутствуют, ledger, кэш и аудит не меняются. Для `accepted` при проблеме получателя остаются обязательны expected ID, Steam-history partner ID и точное число карточек.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `docs/ACCEPTANCE_RUNBOOK.md`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam набор — 141 passed; `git diff --check` — PASS. Steam/Telegram production-процессы не запускались.
- Следующая задача: проверить остальные ручные переходы завершения/возврата на независимую сверку состояния и точных asset ID.

## Сверка ручных разрешений Steam offer

- Статус: DONE
- Результат: принятие заказа с recipient-проблемой требует независимо заданный expected ID, совпадающий Steam-history ID и точный count резервных asset ID; evidence сохраняется вместе с Telegram admin ID и временем. Лишние аргументы отклоняются. Для `returned` восстановление склада требует read-only проверки наличия всех исходных asset ID. Повторная ссылка после возврата блокируется до появления expected ID.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `docs/ACCEPTANCE_RUNBOOK.md`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam regression набор — 141 passed; `git diff --check` — PASS.
- Следующая задача: продолжить аудит нормализации и проверки входных Steam ID на граничные значения, затем проверить оставшиеся состояния ledger.

## Границы входного Steam ID

- Статус: DONE
- Результат: нормализатор отклоняет не-ASCII цифроподобные символы и строки длиннее 17 цифр до преобразования в integer, предотвращая исключение на некорректном partner ID.
- Изменённые файлы: `services/steam_offer_service.py`, `tests/test_steam_offer_service.py`, `CODEX_PROGRESS.md`.
- Проверки: Steam/FunPay recipient набор — 25 passed; полный связанный модульный набор `test_steam_offer_service.py`, `test_steam_offer_status.py`, `test_funpay_orders.py` — 140 passed; `git diff --check` — PASS.
- Следующая задача: проверить оставшиеся переходы ledger для recipient review и сохранения резерва.

## Ручное `accepted` после неопределённого результата

- Статус: DONE
- Результат: `/fpofferresolve accepted` теперь всегда требует expected Steam ID, фактический partner ID из Steam history и точное количество asset ID резерва — включая `delivery_uncertain` после перезапуска без отдельной recipient-причины. Без полного совпадения заказ и резерв не меняются. Обновлены подсказки и acceptance runbook.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `docs/ACCEPTANCE_RUNBOOK.md`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam набор — 143 passed; `git diff --check` — PASS.
- Следующая задача: проверить сохранившиеся переходы rollback/refund для заказов после ручной recipient-сверки.

## Refund после ручного подтверждения accepted

- Статус: DONE
- Результат: подтверждено, что FunPay refund после ручного `accepted` переводит заказ в `refund_review`, не возвращает товар в склад и сохраняет данные ручной сверки; отсутствие reservation не трактуется как наличие товара у продавца.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam набор — 144 passed; `git diff --check` — PASS.
- Следующая задача: проверить повторное FunPay refund-событие после ручного `accepted` и сохранение идемпотентности.

## Повторное FunPay refund после ручного `accepted`

- Статус: DONE
- Результат: первое refund-событие после подтверждённой Steam-передачи переводит заказ в `refund_review` без восстановления товара; повторное событие возвращает `duplicate`, не сохраняет ledger повторно и не вызывает восстановление склада.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam regression набор — 144 passed; `git diff --check` — PASS.
- Следующая задача: проверить persisted evidence ручной проверки получателя при reload/restart и отсутствие обхода повторным событием.

## Перезагрузка evidence и повторный refund

- Статус: DONE
- Результат: подтверждено изолированным тестом через фактический fail-closed loader, что `manual_recipient_verification` переживает JSON reload. Refund после ручного `accepted` переводит заказ в `refund_review`; повторное уведомление остаётся `duplicate` и не вызывает второе сохранение или восстановление склада.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam набор — 145 passed; `git diff --check` — PASS.
- Следующая задача: продолжить проверку rollback/refund переходов без запуска production и торговли.

## Повтор `/fprefundresolve` после успешного возврата

- Статус: DONE
- Результат: повторный вызов для уже `refunded` заказа отклоняется без второго inventory proof, восстановления кэша, сохранения ledger или повторного success audit. Неуспешное доказательство inventory по-прежнему сохраняет `refund_review` и reservation.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam набор — 145 passed; `git diff --check` — PASS.
- Следующая задача: проверить recovery после перезапуска для `sending` с ручным expected ID/evidence, чтобы убедиться, что неопределённый POST не возвращает резерв.

## Recovery `sending` с expected Steam ID

- Статус: DONE
- Результат: restart recovery переводит `sending` в `delivery_uncertain`, сохраняет reservation и ранее установленный `expected_steam_partner_id`; соседний `offer_sent` не затрагивается. Повторный refund resolver уже покрыт тестом как no-op после `refunded`.
- Изменённые файлы: `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `test_telegram_update_handoff.py`, `test_funpay_orders.py`, `test_steam_offer_service.py`, `test_steam_offer_status.py` — 166 passed; `git diff --check` — PASS.
- Следующая задача: проверить восстановление после restart и повторную FunPay payment/refund нотификацию в одном переходном сценарии на синтетическом ledger.

## Повтор rollback после сбоя записи ledger

- Статус: DONE
- Результат: покрыт случай, когда `/fpofferresolve returned` успешно восстанавливает cache, но сохранение ledger падает. Повтор команды повторно подтверждает inventory, идемпотентно восстанавливает тот же asset ID без дубликата, после чего обновляет ledger и пишет audit только после успешного сохранения.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанные FunPay/Steam/restart наборы — 169 passed; `git diff --check` — PASS.
- Следующая задача: проверить restart recovery вместе с повторной payment/refund нотификацией на синтетическом ledger.

## Restart + повторная payment/refund нотификация

- Статус: DONE
- Результат: на синтетическом ledger `sending` после recovery становится `delivery_uncertain`; повторная payment notification не создаёт заказ и не меняет reservation/expected ID; refund переводит запись в `refund_review`, сохраняет резерв, а повторный refund возвращает `duplicate` без повторного восстановления.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: FunPay/Steam/restart regression набор — 170 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P0-аудит ручных ledger переходов, не вызывая production Steam/FunPay операции.

## FunPay completion требует подтверждённого Steam recipient

- Статус: DONE
- Результат: FunPay completion notification больше не снимает резерв и не закрывает заказ без сохранённого до отправки совпадающего recipient proof; неподтверждённый случай переходит в `completion_review`, повтор уведомления идемпотентен, refund сохраняет резерв, а `/fprelease` блокирует этот статус даже без offer ID. Ручной `accepted` дополнительно требует числовой Steam offer ID из ledger, чтобы сверка Steam history относилась к конкретному предложению. Runbook обновлён.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `docs/ACCEPTANCE_RUNBOOK.md`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_funpay_orders.py tests/test_steam_offer_service.py tests/test_steam_offer_status.py tests/test_funpay_order_service.py tests/test_telegram_update_handoff.py` — 178 passed; `git diff --check` — PASS. Только изолированные тесты, production-процессы и торговые операции не запускались.
- Следующая задача: проверить независимые ручные переходы ledger, способные закрыть заказ или освободить резерв без проверяемого offer ID.

## Некорректный `asset_count` в Steam offer status

- Статус: DONE
- Результат: сверка accepted offer пропускает некорректную запись статуса и malformed `asset_count` (включая нечисловой Unicode-текст, bool и неверные типы) вместо исключения; принятие возможно только при валидном точном количестве.
- Изменённые файлы: `services/steam_offer_service.py`, `tests/test_steam_offer_service.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam/restart набор — 179 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P0-аудит read-only обработки статусов Steam и переходов ledger; независимый expected recipient ID всё ещё не настроен, поэтому отправка остаётся fail-closed.

## Некорректные элементы Steam offer status в ledger reconciler

- Статус: DONE
- Результат: ledger reconciler теперь пропускает элементы статуса неправильного типа без исключения или изменения заказа и резерва. Это согласует вызывающий reconciler с fail-closed проверкой сервиса Steam status.
- Изменённые файлы: `bot.py`, `tests/test_steam_offer_status.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam/restart набор — 180 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P0-аудит переходов при несовпадении/отсутствии recipient и review после перезапуска; доверенный независимый expected Steam ID не задан.

## Повторная проверка ledger перед Steam POST

- Статус: DONE
- Результат: после проверки риска FunPay-обработчик повторно читает ledger непосредственно перед Steam-запросом. Если во время проверки пришёл возврат или сменился статус, POST не выполняется; обработчик контроля риска также больше не откатывает `refund_review` в прежнее состояние.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam/restart набор — 182 passed; `git diff --check` — PASS. Сетевые и торговые вызовы замоканы.
- Следующая задача: продолжить проверку конкуренции событий и промежуточных состояний без реального Steam/FunPay.

## Исключён fallback повторного вызова Steam без authorization

- Статус: DONE
- Результат: после исключения при вызове Steam повторный вызов без authorization не выполняется. Любая ошибка на границе вызова считается неопределённым результатом, заказ получает `delivery_uncertain`, резерв сохраняется, повтор блокируется.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam/restart набор — 184 passed; `git diff --check` — PASS.
- Следующая задача: продолжить аудит сетевых/внутренних исключений в точке Steam POST и гарантировать fail-closed переход ledger для неопределённого исхода.

## Административная фиксация independently verified Steam recipient

- Статус: DONE
- Результат: добавлена `/fpreceiver КЛЮЧ STEAM_ID CONFIRM_INDEPENDENT`. Команда сохраняет expected Steam Account ID и аудируемую аттестацию администратора только для допустимых pre-send состояний либо `recipient_unverified` review; запрещает изменение после отправки/неопределённого результата/возврата и запрещает замену уже установленного ID. Синтетический сквозной тест подтверждает, что mismatch блокируется до POST, совпадающий URL допускается через замоканный Steam API, а replay не создаёт второй offer. Команда не выполняет торговую операцию, не меняет резерв и не трогает конфигурацию. Runbook объясняет, что оператор обязан проверить ID отдельно от Trade URL.
- Изменённые файлы: `bot.py`, `admin_help.py`, `tests/test_funpay_orders.py`, `tests/test_admin_help.py`, `docs/ACCEPTANCE_RUNBOOK.md`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam/restart/admin-help набор — 199 passed; `git diff --check` — PASS. Команда проверена только в изолированных тестах, включая запрет доступа неадминистратору.
- Следующая задача: проверить все входящие пути установки expected ID и аудита; ни один реальный заказ не изменён.

## Проверка доступа FunPay callback handlers

- Статус: DONE
- Результат: проверены order selection, order card, Steam status и FunPay dashboard callbacks. Все операции сверяют инициатора с настроенным admin ID; order selection также требует приватный admin chat, истечение токена проверяется до обработки, callback токен удаляется до вызова доставки. Подтверждённого обхода прав не найдено; production-код не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_readonly_commands.py tests/test_admin_help.py` — 22 passed; связанный FunPay/Steam/restart набор — 196 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P0-проверку обработки сетевых ошибок и Telegram-диагностики без запуска production.

## Секреты в FunPay/Steam диагностических ошибках

- Статус: DONE
- Результат: FunPay connectivity errors, ответ FunPay на сообщение администратора, сетевые ошибки скачивания вложений и Steam inventory exceptions больше не передают сырые upstream exception/response payload в Telegram или журналы; выводится только тип ошибки и безопасное общее сообщение. Существующие read-only status диагностики сохраняют штатную разметку.
- Изменённые файлы: `bot.py`, `tests/test_funpay_chat_messages.py`, `tests/test_funpay_readonly_commands.py`, `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam/admin-набор — 236 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P0 проверку всех путей нотификации об ошибках, затем перейти к следующему незакрытому риску доставки/склада.

## Stale reservation in cancelled ledger entries

- Статус: DONE
- Результат: stock filter больше не игнорирует `cancelled` запись, если в ней остался reservation. Все asset ID из существующего reservation исключаются из доступного кэша независимо от статуса ledger; это fail-closed при разрыве между возвратом cache и записью ledger.
- Изменённые файлы: `funpay_orders.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam/stock/Telegram набор — 236 passed; `git diff --check` — PASS.
- Следующая задача: проверить атомарность reservation и cache при сбое каждой записи, затем продолжить P0 ledger recovery.

## Ошибка записи при двухфазном резервировании

- Статус: DONE
- Результат: проверены сбои ledger write и cache write при резервировании. Если ledger write падает, cache write не начинается. Если cache write падает после сохранения ledger, durable reservation остаётся, а старый cache snapshot по-прежнему исключает этот asset ID через stock filter.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam/stock/Telegram набор — 238 passed; `git diff --check` — PASS.
- Следующая задача: продолжить аудит ledger/cache reconciliation после restart и ошибок обратного восстановления резерва.

## Malformed reservation ledger fails closed

- Статус: DONE
- Результат: stock filter теперь блокирует весь available cache, если order/voucher record некорректен либо активный reservation не содержит непустой список уникальных ASCII numeric asset ID. Активные состояния заказа без reservation тоже fail-closed; исключение — `retry_required` без резерва после подтверждённого возврата, где assets уже доступны для нового резервирования. Для used voucher с offer ID, но без сохранённых reserved_asset_ids, stock закрывается до ручной сверки. Валидные резервы продолжают исключать только свои asset ID.
- Изменённые файлы: `funpay_orders.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam/stock/Telegram/admin набор — 258 passed; `git diff --check` — PASS.
- Следующая задача: продолжить проверку fail-closed поведения при несовпадении ledger/cache после restart и ручного возврата.

## Recipient и reservation повторно проверяются у Steam POST boundary

- Статус: DONE
- Результат: `send_trade_offer` повторно проверяет durable authorization после Steam session setup и непосредственно перед POST. Для FunPay сверяются текущие expected ID, partner ID и состояние `sending`; изменение ledger между начальной проверкой и POST блокирует запрос. Это закрывает TOCTOU окно во время подготовки сессии.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay/Steam/stock/Telegram/admin набор — 250 passed; `git diff --check` — PASS. POST замокан.
- Следующая задача: продолжить P0-02/03 анализ повторных событий, rollback и восстановления ledger.

## Recovery после ошибки записи ledger/cache

- Статус: DONE
- Результат: добавлены изолированные проверки повторного `/fprefundresolve` после отказа записи cache или orders ledger; резерв восстанавливается ровно один раз, а audit появляется только после durable перехода. Startup recovery теперь продолжает обработку независимого voucher ledger при ошибке записи FunPay ledger, сообщает только тип исключения, не включает PIN-код в Telegram и помечает recovery как неподтверждённый до успешной записи.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_telegram_update_handoff.py -k "interrupted_funpay_delivery_recovery or interrupted_delivery_recovery_reports"` — 3 passed; связанный FunPay/Steam/admin/restart набор — 262 passed; `git diff --check` — PASS.
- Следующая задача: проверить другие команды ручного разрешения неопределённой доставки на сохранение доказательств и fail-closed поведение при ошибке ledger write.

## Audit регистрации платёжного события после durable save

- Статус: DONE
- Результат: событие `register_payment` теперь попадает в audit только после успешного сохранения FunPay ledger. При ошибке записи оно не создаёт ложное впечатление, что платёжное событие закреплено на диске.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: целевые тесты payment audit/idempotency — 2 passed; `tests/test_funpay_orders.py` — 184 passed; `git diff --check` — PASS.
- Следующая задача: продолжить проверку ledger write failure для регистрации платежа и резервирования, включая безопасное поведение при повторном FunPay событии.

## P1 Windows singleton startup guard

- Статус: DONE
- Результат: проверены оба штатных пути запуска. `run_bot.ps1` удерживает mutex на всём polling/restart-цикле; Scheduled Task использует `MultipleInstances IgnoreNew`; прямой `py bot.py` проверяет отдельный mutex до запуска workers и polling. Изменения не требуются.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_win_autostart.py tests/test_telegram_update_handoff.py` — 39 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P0-аудит safe retry/restart вокруг регистрации payment и двухфазного reservation; при первой же неподтверждённой записи добавить targeted failure-injection тест.

## Payment replay после сбоя двухфазного reservation

- Статус: DONE
- Результат: добавлен интеграционный failure-injection тест через реальные `register_funpay_payment` и `reserve_funpay_order`. При отказе записи reservation ledger повтор безопасно завершает резервирование; при отказе cache write уже durable reservation не создаётся повторно, а stale cache asset остаётся недоступным через stock filter.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: целевой параметризованный тест — 2 passed; `tests/test_funpay_orders.py` — 186 passed; `git diff --check` — PASS.
- Следующая задача: проверить reconciliation после восстановления процесса для durable `reserved` ledger с устаревшим cache, включая доступность имеющихся команд безопасной доставки и ручного возврата.

## Stale inventory cache after confirmed Steam sale

- Статус: DONE
- Результат: найдено, что после сбоя cache write ledger reservation корректно блокировал asset, но успешное подтверждение offer очищало reservation без удаления asset из stale cache. Добавлен валидируемый idempotent `consume_reserved_assets` и durable cache cleanup перед снятием reservation в FunPay completion, read-only Steam offer reconciliation и `/fpofferresolve accepted`. Если cache cleanup/write не проходит, order остаётся в `completion_review` с reservation либо команда отказывает без изменения ledger.
- Изменённые файлы: `funpay_orders.py`, `services/funpay_service.py`, `bot.py`, `tests/test_funpay_orders.py`, `tests/test_steam_offer_status.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный order/Steam status/inventory/service набор — 213 passed; targeted manual resolution tests — 2 passed; `git diff --check` — PASS.
- Следующая задача: проверить сценарии cache refresh и completion одновременно, чтобы reservation не терялась между durable cache cleanup и ledger terminal transition.

## Поздний inventory refresh после завершения Steam offer

- Статус: DONE
- Результат: закрыта гонка, когда refresh успел получить pre-trade Steam snapshot, но применял его после completion и снятия reservation. Завершённые заказы теперь сохраняют валидированный `consumed_asset_ids`; stock filter исключает эти tombstones даже из новых cache snapshots. Tombstones добавляются во всех путях завершения: FunPay confirmation, строгая Steam offer reconciliation и ручное `/fpofferresolve accepted`. Повреждённый список consumed IDs fail-closed закрывает available cache.
- Изменённые файлы: `funpay_orders.py`, `bot.py`, `services/funpay_service.py`, `tests/test_funpay_orders.py`, `tests/test_steam_offer_status.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный order/Steam status/inventory/service набор — 218 passed; `git diff --check` — PASS.
- Следующая задача: проверить сохранение/загрузку новых `consumed_asset_ids` в реальном ledger round-trip и соответствие backup/restore фильтрации остатков.

## Round-trip backup для consumed asset tombstones

- Статус: DONE
- Результат: проверено, что `load_funpay_orders` сохраняет `consumed_asset_ids` при JSON reload, stock filter не показывает проданные IDs в позднем cache snapshot, а архив `/fpcoldstart` сохраняет tombstones побайтно через copy до очистки текущего ledger. Terminal order key остаётся в рабочем ledger.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: round-trip/backup/filter тесты — 3 passed; связанный order/Steam status/inventory/service набор — 219 passed; `git diff --check` — PASS.
- Следующая задача: проверить рестарт бота между cache cleanup и ledger save, убедившись, что reservation либо tombstone после reload всегда продолжает исключать sold asset.

## Restart между cache cleanup и terminal ledger save

- Статус: DONE
- Результат: failure-injection моделирует успешную запись очищенного cache, сбой записи completed ledger и рестарт. Старый durable `offer_sent` ledger сохраняет reservation, поэтому asset остаётся недоступным; повтор strict reconciliation идемпотентно завершает операцию и сохраняет consumed tombstone, блокирующий asset в позднем pre-trade snapshot.
- Изменённые файлы: `tests/test_steam_offer_status.py`, `CODEX_PROGRESS.md`.
- Проверки: restart failure-injection тест — 1 passed; связанный order/Steam status/inventory/service набор — 220 passed; `git diff --check` — PASS.
- Следующая задача: выполнить точечную проверку, что все пути завершения FunPay/Steam записывают tombstones до очистки reservation, а пути возврата/отмены их не создают.

## Проверка всех terminal-путей и различия sale vs return

- Статус: DONE
- Результат: точечно проверены все места, очищающие FunPay reservation. Все три успешных sale completion пути пишут consumed tombstone до `reservation = None`; safe refund, `/fpofferresolve returned` и `/fprelease` возвращают актив в cache и не помечают его проданным. Refunded order после уже подтверждённой продажи сохраняет tombstones.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: связанные order/Steam status/inventory/service тесты — 220 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P0 аудит stock ledger load/filter и cold-start blockers для повреждённых или устаревших terminal records.

## Tombstones переживают FunPay cold start

- Статус: DONE
- Результат: `/fpcoldstart` раньше удалял per-order consumed IDs, не очищая inventory cache. Добавлен durable top-level `consumed_asset_ids`: cold-start агрегирует tombstones из завершённых заказов и сохраняет их вместе с terminal order keys; malformed tombstones блокируют backup/clear. Все stock-cache projections применяют ledger-level tombstones, фильтр также принимает списки заказов dashboard и нормализует их. Backup сохраняет исходные per-order IDs.
- Изменённые файлы: `funpay_orders.py`, `services/funpay_service.py`, `bot.py`, `tests/test_funpay_orders.py`, `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: связанные order/Steam status/inventory/service/read-only admin тесты — 245 passed; cold-start malformed/backup tests — 2 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P0-аудит долгосрочного роста tombstone ledger и корректного поведения migration/backup без потери защиты от повторной продажи.

## Audit полных замен FunPay ledger

- Статус: DONE
- Результат: проверены writers заказа, возврата, completion и recovery — они сохраняют top-level ledger поля, загруженные из durable JSON. Единственный full-object replacement, `/fpcoldstart`, теперь агрегирует и переносит per-order и глобальные consumed IDs; повреждённые данные отклоняются до архивации или очистки. Ledger loader сохраняет tombstone schema без преобразований; cache projection получает global список и обрабатывает dashboard order list.
- Изменённые файлы: `bot.py`, `funpay_orders.py`, `services/funpay_service.py`, `tests/test_funpay_orders.py`, `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: FunPay orders/Steam status/inventory/order service/read-only commands — 245 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P0 проверку влияния persistent tombstones на новые reservations, подсчёт stock и повторные payment keys после `/fpcoldstart`.

## Stock availability counters honor reservations and sold tombstones

- Статус: DONE
- Результат: проверено, что новая выдача уже получает stock через reservation-aware picker. Исправлены read-only доступные-сеты счётчики: FunPay dashboard, `/automation_status`, `/fpdiag` preview и `/stock_status` фильтруют cache через активные reservations, voucher holds и ledger tombstones до подсчёта. Dashboard также передаёт полный order mapping вместо списка, чтобы stock filter не терял ledger records.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: связанных order/Steam/inventory/service/read-only/restart/Telegram тесты — 271 passed; `git diff --check` — PASS.
- Следующая задача: проверить startup/backup rollback сценарий, где top-level tombstones отсутствуют в старом ledger, но per-order tombstones ещё есть; убедиться, что cache protection применяется до любых новых резервов.

## Legacy per-order tombstones, picker и updater rollback

- Статус: DONE
- Результат: legacy ledger без top-level `consumed_asset_ids`, но с per-order tombstones, продолжает исключать sold IDs через stock projection и непосредственно новый reservation picker. `/fpcoldstart` агрегирует эти IDs перед архивированием. Проверен updater: deployment/rollback работает только по списку кода/скриптов и не включает runtime FunPay ledger или inventory cache, поэтому их состояние не перезаписывается при обновлении/откате.
- Изменённые файлы: `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: связанный FunPay order/Steam status/inventory/service/read-only/restart набор — 272 passed; `git diff --check` — PASS. Updater исследован по локальному `update_bot.ps1`, реальное обновление не выполнялось.
- Следующая задача: продолжить P0 проверку ограничения роста tombstones без удаления защиты и изучить, может ли подтверждённо отсутствующий asset быть безопасно снят с tombstone.

## P0-06 — Санация ответов Steam и ASF

- Статус: DONE
- Результат: upstream `strError` Steam и текст ASF больше не включаются в FunPay delivery result/ledger; отказ Steam для ваучера отдаёт покупателю фиксированную диагностику без upstream payload. Ошибки получения Steam Guard из ASF также возвращают безопасное обобщённое сообщение. Unknown/created_unconfirmed классификация и запрет автоматического повтора сохранены.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `tests/test_steam_session_validation.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py tests/test_steam_session_validation.py tests/test_steam_offer_service.py` — 212 passed; `git diff --check` — PASS (есть только предупреждения Git о нормализации CRLF).
- Следующая задача: продолжить P0-06 аудит других Steam/ASF diagnostic payload до Telegram/логов, не раскрывая авторизационные ответы.

## P0-07 re-audit — first-run administrator bootstrap

- Статус: DONE
- Результат: удалён небезопасный bootstrap, при котором любой первый личный `/start` мог стать администратором. Пустой `admin_id` теперь инициализируется только из настроенного `TG_ADMIN_ID`, когда одновременно совпадают ID отправителя и личного чата; значение должно быть положительным ASCII числом разумной длины. `.env`, окружение и существующая запись администратора не изменялись.
- Изменённые файлы: `bot.py`, `tests/test_win_autostart.py`, `README.md`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_win_autostart.py` — 23 passed; `py -3 -m pytest -q tests/test_funpay_orders.py -k "funpay_callbacks_require_admin_in_private_chat or funpay_reply_callback_rejects_invalid_context_or_target"` — 9 passed, 255 deselected; `py -3 -m py_compile bot.py` — PASS; `git diff --check` — PASS. Telegram/production не запускались.
- Следующая задача: продолжить независимый P0/P1 аудит, не читая и не меняя runtime authorization data.

## Документация статуса приёмки

- Статус: DONE
- Результат: README больше не представляет проект как готовый к ограниченным продажам и указывает актуальный блокер несовпадения получателя. Launch checklist теперь явно запрещает включать автовыдачу в ходе подготовки и требует независимой сверки Steam ID до отправки.
- Изменённые файлы: `README.md`, `docs/LAUNCH_READINESS_CHECKLIST.md`, `CODEX_PROGRESS.md`.
- Проверки: сопоставление с верхним актуальным live-срезом `docs/CURRENT_STATE.md` и `CODEX_PROGRESS.md`; `git diff --check` — PASS. Тесты не запускались: изменялась только документация.
- Следующая задача: продолжить независимый аудит fail-closed Telegram-команд, не меняя механизм авторизации.

## P1 — updater deploys all bot import dependencies

- Статус: DONE
- Результат: updater manifest пропускал локальные зависимости `bot.py` (включая `services/*`, `runtime/*` и прикладные root-модули), поэтому обновление могло установить несовместимые версии или оставить отсутствующие модули. Manifest теперь содержит транзитивное локальное import closure приложения, эти файлы входят в required set, а updater создаёт родительские каталоги для вложенных путей перед копированием. Rollback остаётся на прежнем пути и включает все доступные manifest-файлы.
- Изменённые файлы: `update_bot.ps1`, `tests/test_updater_deployment_manifest.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_updater_deployment_manifest.py tests/test_telegram_update_handoff.py` — 27 passed; PowerShell `tests/test_update_bot_integrity.ps1` — PASS; `tests/test_update_bot_credential_manager.ps1` — PASS; `git diff --check` — PASS. Реальный updater/runtime не запускался.
- Следующая задача: продолжить независимые безопасные P1/P0 проверки; first-admin bootstrap остаётся BLOCKED из-за запрета менять авторизацию.

## P0/P1 — readiness docs reflect unresolved recipient review

- Статус: DONE
- Результат: readiness checklist содержал устаревшее утверждение, что нет незакрытых резервов, хотя актуальный live-срез фиксирует `wrong_recipient`/`delivery_uncertain` с сохранённым резервом. Checklist теперь явно NO-GO до ручного разрешения; acceptance runbook запрещает стартовать при этом блокере, повторять offer или автоматически освобождать резерв.
- Изменённые файлы: `docs/LAUNCH_READINESS_CHECKLIST.md`, `docs/ACCEPTANCE_RUNBOOK.md`, `CODEX_PROGRESS.md`.
- Проверки: сверка этих документов с верхним live-срезом `docs/CURRENT_STATE.md`; поиск по конфликтовавшим формулировкам; `git diff --check` — PASS. Тесты не запускались: изменялась только документация.
- Следующая задача: продолжать безопасные P0/P1 исправления; recipient review, first-admin bootstrap и любые реальные операции требуют внешнего разрешения/достоверных данных.

## P0-02/P0-03 — PIN выдача не повторяет Steam-вызов после исключения

- Статус: DONE
- Результат: удалён legacy TypeError fallback, который повторно вызывал `send_trade_offer` без authorization. Любое исключение после записи durable reservation теперь консервативно переводит PIN в `uncertain`, сохраняет `reserved_asset_ids`, выдаёт обобщённое уведомление и не запускает второй Steam-вызов.
- Изменённые файлы: `bot.py`, `tests/test_pin_delivery.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pin_delivery.py tests/test_funpay_orders.py -k "pin_delivery or send_trade_offer or uncertain or duplicate"` — 24 passed, 181 deselected; `git diff --check` — PASS. Steam API не вызывался.
- Следующая задача: продолжить P0 проверку других PIN recovery путей на точное сохранение reservation при ошибке durable write.

## P0-03/P0-04 — PIN cache-save failure preserves sold-asset exclusion

- Статус: DONE
- Результат: failure-injection проверка подтвердила, что после принятого offer запись PIN сначала сохраняет `used`, offer ID и точные `reserved_asset_ids`; если последующая запись кэша падает, старый inventory snapshot по-прежнему фильтрует проданный asset через ledger reservation.
- Изменённые файлы: `tests/test_pin_delivery.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pin_delivery.py tests/test_funpay_orders.py -k "pin_delivery or voucher_redemption or reserved_assets"` — 35 passed, 171 deselected; `git diff --check` — PASS. Реальный Steam и файловый runtime не использовались.
- Следующая задача: продолжить аудит crash-recovery PIN ledger writes, сохраняя asset reservation при любой неподтверждённой записи.

## P0-03/P0-04 — PIN completion-ledger write failure

- Статус: DONE
- Результат: failure-injection тестом подтверждено: если Steam вернул offer ID, но финальная запись PIN-ledger не сохранилась, durable состояние остаётся `sending` с точным reservation; stock cache не записывается, а повторное погашение блокируется.
- Изменённые файлы: `tests/test_pin_delivery.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pin_delivery.py tests/test_funpay_orders.py -k "pin_delivery or voucher_redemption or reserved_assets"` — 36 passed, 171 deselected; `git diff --check` — PASS. Реальный Steam API не вызывался.
- Следующая задача: проверить начальную reservation ledger write failure — Steam вызов должен быть недостижим при неподтверждённой записи резерва.

## P0-03/P0-04 — PIN reservation persistence gates Steam POST

- Статус: DONE
- Результат: failure-injection regression подтверждает, что если начальная запись `sending` + точных `reserved_asset_ids` падает, исключение останавливает обработчик до `send_trade_offer`; Steam mock не вызван.
- Изменённые файлы: `tests/test_pin_delivery.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pin_delivery.py tests/test_funpay_orders.py -k "pin_delivery or voucher_redemption or reserved_assets"` — 37 passed, 171 deselected; `git diff --check` — PASS. Steam API не вызывался.
- Следующая задача: проверить ограниченный PIN redemption path после restart recovery и убедиться, что `uncertain` нельзя снять обычной командой `/reset`.

## P0-02 — /reset блокирует PIN с uncertain delivery

- Статус: DONE
- Результат: прямой тест Telegram handler подтверждает, что `/reset` для ваучера `uncertain` не вызывает ledger save, не очищает reservation и сообщает об отказе. Это покрывает обычный reset после startup recovery, наряду с существующей проверкой `sending` → `uncertain` recovery.
- Изменённые файлы: `tests/test_pin_delivery.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pin_delivery.py tests/test_funpay_orders.py -k "pin_delivery or voucher_redemption or voucher_reset or reserved_assets"` — 38 passed, 171 deselected; `git diff --check` — PASS.
- Следующая задача: продолжить независимый P0/P1 аудит; unresolved first-admin authorization и wrong-recipient acceptance остаются внешними блокерами.

## P0-02/P0-03 — startup recovery idempotency and exact reservations

- Статус: DONE
- Результат: recovery failure-injection tests теперь проверяют точные `asset_ids` на обеих сторонах ledger при отказе одной записи; reservation остаётся даже если другой ledger успел сохранить `uncertain`. Повторный запуск recovery после успешного перехода `sending → delivery_uncertain` не выполняет дополнительную запись и сохраняет reservation.
- Изменённые файлы: `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_telegram_update_handoff.py -k interrupted_delivery_recovery` — 2 passed, 23 deselected; `git diff --check` — PASS.
- Следующая задача: продолжить независимый аудит startup fail-closed поведения при недоступном/повреждённом FunPay ledger, без запуска бота.

## P0-03 — corrupt FunPay ledger blocks buyer-input delivery

- Статус: DONE
- Результат: добавлена boundary regression: если durable order-ledger loader сигнализирует повреждение, `record_funpay_buyer_input` прекращает обработку до записи или вызова Steam sender. Существующие file-based loader tests отдельно подтверждают, что повреждённый JSON/structure не подменяется пустым ledger.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k corrupt_funpay_ledger_blocks_buyer_input` — 1 passed, 202 deselected; `tests/test_funpay_ledger_fail_closed.py` — 8 passed; `git diff --check` — PASS.
- Следующая задача: продолжить точечную проверку boundary поведения при недоступном файле ledger и исключить аварийный обход fail-closed через watcher.

## P0-03 — unreadable FunPay ledger blocks processing

- Статус: DONE
- Результат: тест с инъекцией `PermissionError` подтверждает, что недоступный ledger преобразуется в fail-closed ошибку и исходный файл не перезаписывается.
- Изменённые файлы: `tests/test_funpay_ledger_fail_closed.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_ledger_fail_closed.py` — 9 passed; `git diff --check` — PASS.
- Следующая задача: точечно проверить Windows single-instance protection и безопасное поведение при втором запуске, не запуская бота.

## P1 — Windows single-instance guards

- Статус: DONE
- Результат: regression проверяет, что launcher захватывает mutex до запуска Python и держит его на цикле restart, а прямой Python запуск захватывает отдельный mutex до Telegram polling и освобождает handle в `finally`. По текущему коду второй запуск завершается без старта второго polling процесса.
- Изменённые файлы: `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_telegram_update_handoff.py -k "single_instance or module_import_does_not_start_polling"` — 2 passed, 24 deselected; `git diff --check` — PASS. Launcher и бот не запускались.
- Следующая задача: безопасно закрепить тестом watchdog fail-closed: отсутствующий/повреждённый heartbeat не должен запускать процесс.

## P1 — watchdog pauses on missing or corrupt heartbeat

- Статус: DONE
- Результат: тесты подтверждают, что отсутствующий heartbeat даёт PAUSE без запуска процесса и записи истории, а повреждённый heartbeat блокирует выполнение до `Popen`.
- Изменённые файлы: `tests/test_watchdog_runner.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_watchdog_runner.py` — 6 passed; `git diff --check` — PASS. Watchdog и bot process не запускались.
- Следующая задача: продолжить проверку безопасного rollback updater; обновление и восстановление файлов не запускать.

## P1 — updater suppresses restart after incomplete rollback

- Статус: DONE
- Результат: rollback теперь обрабатывает ошибки восстановления по каждому файлу и продолжает попытки для остальных. Отсутствующий backup для ранее существовавшего файла считается ошибкой; неполный rollback запрещает автоматический restart. Изолированный harness на временном каталоге проверяет восстановление доступного backup, сохранение ошибки отсутствующего backup и удаление нового файла.
- Изменённые файлы: `update_bot.ps1`, `tests/test_update_bot_integrity.ps1`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: PowerShell `tests/test_update_bot_integrity.ps1` — PASS (parser, Git blob integrity и rollback на временных файлах); целевой Python regression — 1 passed; `tests/test_updater_deployment_manifest.py` — 2 passed; `git diff --check` — PASS. Реальное обновление/rollback не запускались.
- Следующая задача: продолжить P1 проверку updater deployment и резервных копий на изолированных данных; не выполнять установку.

## P1 — updater verifies backup before deployment

- Статус: DONE
- Результат: backup preparation is isolated in `Backup-CardBotFiles`, records which deployment files existed, creates nested backup directories, and compares SHA-256 of each backup against its installed source before deployment begins. A backup-preparation failure aborts before the updater's deployment-copy loop. Revision marker replacement now uses a same-directory temporary file and atomic replace/move, preserving the old marker if writing the new marker fails.
- Изменённые файлы: `update_bot.ps1`, `tests/test_update_bot_integrity.ps1`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: PowerShell `tests/test_update_bot_integrity.ps1` — PASS (backup success, backup destination failure leaves installed source intact, rollback cases, marker replacement); `tests/test_telegram_update_handoff.py -k updater_checks_candidate_files_before_copy_and_preserves_rollback` — 1 passed; `tests/test_updater_deployment_manifest.py` — 2 passed; `git diff --check` — PASS. Updater not run.
- Следующая задача: продолжить к ближайшей незавершённой безопасной задаче P1/P2; не менять authorization и не выполнять live операции.

## P0-06 — ASF status command redacts upstream payload

- Статус: DONE
- Результат: `/asf_status` теперь показывает только факт доступности IPC и не пересылает произвольный текст из ASF `Result` в Telegram. Steam Guard code flow остаётся отдельным путём; ошибка получения кода уже обобщена.
- Изменённые файлы: `bot.py`, `tests/test_asf_status_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_asf_status_command.py tests/test_steam_asf.py tests/test_steam_session_validation.py` — 10 passed; `git diff --check` — PASS. Соседние Steam/ASF logging paths проверены: они логируют только тип исключения или фиксированные тексты; Steam Guard `Result` используется только для извлечения кода, а текст ошибки наружу не передаётся.
- Следующая задача: продолжить следующий независимый P0/P1/P2 пункт; recipient verification и admin bootstrap остаются внешними блокерами, не препятствующими безопасной работе над другими задачами.

## P0-04 — Golden Key status reveals no key fragments

- Статус: DONE
- Результат: FunPay key status теперь сообщает только configured/not-configured и больше не показывает первые/последние символы Golden Key. Тест подтверждает отсутствие фрагментов в Telegram, отсутствие записи конфигурации и сохранение исходных настроек. `/fp` status read-only tests остаются зелёными.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_readonly_commands.py tests/test_asf_status_command.py` — 23 passed; `git diff --check` — PASS.
- Следующая задача: проверить расчёт доступных комплектов для 1 и 5 сетов по текущему inventory/order implementation; без обновления склада или торговых действий.

## P2 — payment ledger validates supported set sizes and quantity

- Статус: DONE
- Результат: `register_payment` теперь отклоняет unsupported set size до создания/изменения записи и принимает только целые комплекты 1 или 5, quantity 1–100. Некорректные значения (включая bool/float/string) не мутируют ledger.
- Изменённые файлы: `funpay_orders.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: payment-registration выборка — 13 passed, 201 deselected; `tests/test_order_parser.py` — 7 passed; `git diff --check` — PASS.
- Следующая задача: проверить, что расчёт доступных полных сетов для текущей модели inventory не включает повторно зарезервированные или проданные asset IDs.

## P2 — available set count excludes both sold and reserved assets

- Статус: DONE
- Результат: расширен isolated stock-picker regression: cache содержит три экземпляра каждой из пяти card types, один полный сет записан как consumed tombstones, второй зарезервирован в `delivery_uncertain`; picker выбирает только третий набор, а `count_available_sets` сообщает ровно один доступный сет.
- Изменённые файлы: `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_steam_inventory.py -k "stock_cache_projection or new_reservation_picker"` — 2 passed, 14 deselected; `git diff --check` — PASS.
- Следующая задача: продолжить P0 аудит независимого Steam-recipient evidence и P1/P2 безопасные проверки; никаких внешних Steam/FunPay операций.

## P0-02 — concurrent duplicate FunPay input reaches one Steam call

- Статус: DONE
- Результат: добавлен threaded regression с двумя одинаковыми buyer inputs для одного заказа. Первый тестовый вызов фиксирует `sending` и удерживается на Steam mock boundary; параллельный вызов получает `in_progress`. Всего вызывается один sender, а после неизвестного результата заказ остаётся `delivery_uncertain` с исходным резервом.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: выборка `concurrent_funpay_buyer_input or fpreceiver or corrupt_funpay_ledger_blocks_buyer_input` — 13 passed, 202 deselected; `git diff --check` — PASS. Только mock sender, Steam API не вызывался.
- Следующая задача: продолжать ближайшие безопасные P0/P1 проверки; независимое подтверждение Steam ID и live acceptance остаются вне локальных тестов.

## P0-02/P0-03 — sending ledger write failure blocks Steam and preserves retry state

- Статус: DONE
- Результат: failure-injection regression makes the initial durable `sending` transition fail. The Steam mock is not called and persisted `reserved` state plus exact asset reservation remain intact. A subsequent isolated retry persists `sending`, reaches exactly one mock call, then stores `delivery_uncertain` with the same reservation.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k "sending_ledger_write_failure or concurrent_funpay_buyer_input"` — 2 passed, 214 deselected; `git diff --check` — PASS. No Steam API call.
- Следующая задача: continue P0 failure-injection review of post-offer ledger write and recovery boundaries; do not retry any real uncertain order.

## P0-02/P0-03 — post-offer ledger write failure blocks replay

- Статус: DONE
- Результат: если Steam mock сообщает `sent`, но durable переход из `sending` в `offer_sent` не сохраняется, persisted ledger остаётся в `sending` с исходным резервом и без сохранённого offer ID. Повторное событие получает `in_progress`, второй sender не вызывается; startup recovery separately maps interrupted `sending` to `delivery_uncertain`.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k "post_offer_ledger_write_failure or sending_ledger_write_failure or concurrent_funpay_buyer_input"` — 3 passed, 214 deselected; `git diff --check` — PASS. Только Steam mock.
- Следующая задача: continue P0 review of ambiguous/timeout outcomes and recovery; live orders remain untouched.

## P0-02 — Steam timeout exception quarantines delivery and blocks replay

- Статус: DONE
- Результат: расширена интеграционная failure-injection проверка с `requests.Timeout` наряду с внутренними исключениями. После call-boundary exception order сохраняет `delivery_uncertain` и точный reservation; replay получает `uncertain`, sender остаётся вызван ровно один раз.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k "steam_call_exception_is_not_retried or post_offer_ledger_write_failure or sending_ledger_write_failure or concurrent_funpay_buyer_input"` — 6 passed, 212 deselected; `git diff --check` — PASS. Timeout mock, network не использовался.
- Следующая задача: continue P0 verification of restart recovery and manual resolution for uncertain delivery; do not touch live orders.

## P0-02/P0-03 — restart recovery and manual resolution re-audit

- Статус: DONE
- Результат: read-only review confirms interrupted `sending` is quarantined before watcher processing; manual `accepted` requires a recorded offer ID, matching independent expected recipient, and exact reserved asset count; `returned` checks exact seller inventory presence before idempotent cache restore. No new production defect found in these paths.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: focused recovery/manual resolution/timeout subset across `test_funpay_orders.py`, `test_steam_offer_status.py`, and `test_telegram_update_handoff.py` — 31 passed, 221 deselected; `git diff --check` — PASS. No runtime or live order was touched.
- Следующая задача: continue the closest unresolved P0/P1 item; independent Steam recipient evidence for any live order remains unavailable to local code/tests.

## P0-03 — `/fprelease` blocks every potentially sent offer state

- Статус: DONE
- Результат: expanded regression matrix confirms `/fprelease` leaves ledger, exact reservation, cache, and audit unchanged for `sending`, `delivery_uncertain`, `completion_review`, `offer_sent`, `offer_pending_confirmation`, `completed`, and `delivered`, and also blocks `retry_required` whenever an offer ID exists.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: focused release/returned-resolution subset — 11 passed, 213 deselected; `git diff --check` — PASS.
- Следующая задача: continue P0 stock/recovery gates; do not manually resolve or modify any real order.

## P1 — backup integrity and revision marker atomicity follow-up

- Статус: DONE
- Результат: backup helper проверяет байты SHA-256 до deployment copy; PowerShell harness подтверждает успешное копирование, отказ backup destination без изменения установленного файла, восстановление backup и удаление новых файлов. Revision marker обновляется атомарно через same-directory temporary file и backup для `File.Replace`.
- Изменённые файлы: `update_bot.ps1`, `tests/test_update_bot_integrity.ps1`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_update_bot_integrity.ps1` — PASS; updater Python source regression — 1 passed; manifest tests — 2 passed; `git diff --check` — PASS. Реальный updater не запускался.
- Следующая задача: продолжать безопасный аудит P0/P1; не запускать updater на установленной копии.

## P1 — watchdog pauses on missing or corrupt heartbeat

- Статус: DONE
- Результат: regression tests подтверждают, что отсутствующий heartbeat даёт PAUSE без spawn и без записи restart history, а повреждённый heartbeat выбрасывает fail-closed ошибку до запуска процесса.
- Изменённые файлы: `tests/test_watchdog_runner.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_watchdog_runner.py` — 6 passed; `git diff --check` — PASS. Watchdog и bot process не запускались.
- Следующая задача: проверить тестами безопасную обработку backup/restore manifest; реальное восстановление не запускать.

## P0/P2 — reserved asset restore rejects malformed IDs and cross-location duplicates

- Статус: DONE
- Результат: restore fails closed for non-ASCII numeric IDs, malformed cache structure, and a reserved asset already present under another game/card; idempotent restore at its recorded location remains supported.
- Изменённые файлы: `funpay_orders.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k restore_reserved_assets` — 5 passed; related release/returned-resolution subset — 3 passed; `git diff --check` — PASS (CRLF normalization warnings only).
- Следующая задача: inspect sold-reservation consumption for duplicate-ID and stale-cache edge cases using isolated tests.

## P0/P2 — stock picker fails closed on duplicate or malformed asset IDs

- Статус: DONE
- Результат: `pick_cards_for_sets` validates the filtered cache before popping any inventory entries; non-ASCII/non-numeric and globally duplicated IDs block selection with a refresh diagnostic.
- Изменённые файлы: `bot.py`, `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_steam_inventory.py -k "reservation_picker"` — 2 passed; full `tests/test_steam_inventory.py` — 17 passed; `git diff --check` — PASS (CRLF normalization warnings only).
- Следующая задача: continue P0 stock integrity review with the test suite for reservation creation and durable cache/ledger ordering.

## P0-04 — reservation persistence order and replay recovery review

- Статус: DONE
- Результат: existing code writes the exact ledger reservation before the reduced cache; if either write fails, replay keeps the asset excluded through the persisted reservation or retries from the still-current cache. Existing failure-injection tests cover both write stages; no additional defect found.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k "reservation_write_failure_never_exposes_assets_for_reuse or payment_replay_recovers_reservation_write_failure_without_reusing_asset"` — 4 passed; `git diff --check` — PASS.
- Следующая задача: continue auditing refund/restore and sold tombstone persistence failures, without touching live order data.

## P0-04 — refund restore retry after cache/ledger write failures

- Статус: DONE
- Результат: existing operator-resolution flow requires live asset-presence proof, restores idempotently, and keeps the order in review until ledger persistence succeeds. Retrying after either cache or ledger write failure does not duplicate returned stock.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k "fprefundresolve"` — 4 passed; `git diff --check` — PASS.
- Следующая задача: continue P0 review of consumed asset tombstones across cold start and stale inventory refresh.

## P0/P2 — consumed asset tombstones survive cold start and stale inventory snapshots

- Статус: DONE
- Результат: review confirms sold IDs merge from per-order and ledger-level tombstones, malformed/duplicate tombstones block cold-start clearing, archived orders retain sold IDs, and filtering excludes them from later stale snapshots. No new defect found.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k "consumed_asset_ids or tombstone or fpcoldstart"` — 12 passed; `git diff --check` — PASS.
- Следующая задача: continue P0 Telegram admin authorization review, starting with callback handlers that can change FunPay order state.

## P0-07 — FunPay order and dashboard callbacks are private-admin only

- Статус: DONE
- Результат: order-card, Steam-status, and dashboard callbacks now fail closed unless sender exists and both sender/chat match the configured admin in a private chat. No callback action is performed for group or malformed sender contexts.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: focused callback matrix — 6 passed; full `tests/test_funpay_orders.py` — 233 passed; `git diff --check` — PASS (CRLF normalization warnings only).
- Следующая задача: inspect the FunPay reply callback and its authorization/context checks; do not send any message to FunPay.

## P0-07 — FunPay reply callback requires private admin context and valid node ID

- Статус: DONE
- Результат: reply-mode callback now rejects missing sender, non-private context, and malformed/non-numeric FunPay node IDs before storing a reply target.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: callback focused matrix — 9 passed; `tests/test_funpay_orders.py tests/test_win_autostart.py` — 250 passed; `git diff --check` — PASS (CRLF normalization warnings only). No Telegram or FunPay message was sent.
- Следующая задача: review read-only FunPay status command variants and their config/key side effects.

## P0-06 — redact ASF IPC authentication secret in diagnostics

- Статус: DONE
- Результат: `RedactingFormatter` now redacts `ASF_IPC_PASSWORD` from formatted log records and tracebacks, matching the secret's use in the ASF Authorization header.
- Изменённые файлы: `log_redaction.py`, `tests/test_log_redaction.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_log_redaction.py tests/test_asf_status_command.py tests/test_steam_asf.py` — 10 passed; `git diff --check` — PASS (CRLF normalization warnings only). No ASF request was made.
- Следующая задача: review the safe FunPay acceptance runbook against current fail-closed gates; no live sale or offer.

## P1 — safe acceptance runbook review

- Статус: DONE
- Результат: reviewed the existing runbook against current recipient, offer-resolution, reservation, restart, and stop gates. It explicitly blocks real acceptance pending independent recipient review and requires separate authorization for any live purchase or Steam POST; no documentation correction needed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only review only; no live service or order data was accessed.
- Следующая задача: review supplier preview/import validation for malformed input handling without invoking supplier APIs.

## P2 — supplier catalog preview validates and escapes external prices

- Статус: DONE
- Результат: catalog preview now parses prices as finite, non-negative Decimal values and HTML-escapes the normalized value before Telegram rendering; malformed strings and markup are rejected.
- Изменённые файлы: `supplier_preview.py`, `tests/test_supplier_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: preview and supplier catalog command/menu tests — 16 passed; `git diff --check` — PASS (CRLF normalization warnings only). No supplier API was called and no import/purchase occurred.
- Следующая задача: inspect supplier catalog item quantity/price validation for overflow, non-finite values, and safe preview boundaries.

## P2 — normalized supplier model validation review

- Статус: DONE
- Результат: reviewed normalized supplier item validation; unit price is finite/non-negative Decimal, availability is non-negative integer, and duplicate item IDs are rejected per supplier. No additional model defect confirmed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_supplier_model.py` — 9 passed. No supplier API or import path invoked.
- Следующая задача: inspect Telegram catalog preview message length and rendering limits for unusually large supplier records.

## P2 — supplier preview stays within Telegram message limits

- Статус: DONE
- Результат: preview clips oversized display fields, rejects prices whose Decimal representation could expand excessively, and truncates on complete item boundaries while reserving room for the read-only footer; output is capped at 3500 characters.
- Изменённые файлы: `supplier_preview.py`, `tests/test_supplier_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_supplier_preview.py tests/test_supplier_catalog_command.py tests/test_supplier_catalog_menu.py` — 17 passed; `git diff --check` — PASS (CRLF normalization warnings only). No external supplier request occurred.
- Следующая задача: continue P2 catalog import preview audit; verify malformed source records fail closed before any local catalog write.

## P2 — supplier read-only GET refuses redirects

- Статус: DONE
- Результат: supplier catalog HTTP requests now set `allow_redirects=False`, so configured HTTPS endpoint redirects are not followed with supplier authorization context.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_supplier_http.py tests/test_supplier_http_env.py` — 8 passed; `git diff --check` — PASS (CRLF normalization warnings only). Tests use mocks; no network call was made.
- Следующая задача: review dry-run pricing calculation boundaries; keep all real lot/price updates disabled.

## P3 — pricing calculation dry-run review

- Статус: DONE
- Результат: pricing model enforces finite non-negative monetary inputs, margin below one, explicit market-price requirements for competitive modes, lower/upper profitability bounds, change limits, and emergency stop. Telegram preview is private-admin only and read-only; no price/lots write path is called.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pricing_model.py tests/test_pricing_preview_command.py` — 9 passed; no marketplace API or price mutation executed.
- Следующая задача: return to P2 product catalog quantity and duplicate/product identity invariants.

## P2 — local product model rejects non-finite prices

- Статус: DONE
- Результат: both purchase and sale prices must now be finite as well as non-negative, so NaN and ±Infinity cannot enter the local product catalog or downstream calculations.
- Изменённые файлы: `product_model.py`, `tests/test_product_catalog.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_product_catalog.py tests/test_catalog_price.py tests/test_catalog_quantity.py` — 23 passed; `git diff --check` — PASS (CRLF normalization warnings only).
- Следующая задача: review market preview parsing and currency assumptions; preserve dry-run and perform no price changes.

## P3 — market snapshots reject mixed currencies

- Статус: DONE
- Результат: a market snapshot for one product now rejects offers in more than one currency, preventing minimum/average price comparisons across incomparable units and misleading preview labels.
- Изменённые файлы: `market_model.py`, `tests/test_market_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_market_model.py tests/test_market_history.py tests/test_market_preview.py` — 15 passed; `git diff --check` — PASS (CRLF normalization warnings only). No market scan or price update occurred.
- Следующая задача: continue P2/P3 boundary review with market preview rendering limits and escaped external strings.

## P3 — market preview escapes external currency text

- Статус: DONE
- Результат: market currency is HTML-escaped before Telegram rendering, matching the existing escaping for product names and IDs.
- Изменённые файлы: `market_preview.py`, `tests/test_market_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_market_preview.py tests/test_market_history.py` — 6 passed; `git diff --check` — PASS (CRLF normalization warnings only).
- Следующая задача: verify final local diff scope and current remaining blockers before continuing the next safe roadmap item.

## P3 — market preview output is bounded for Telegram

- Статус: DONE
- Результат: long product names/IDs/currency labels are clipped before HTML escaping, market rows are added only while the full message including read-only footer fits within 3500 characters, and truncation occurs at row boundaries.
- Изменённые файлы: `market_preview.py`, `tests/test_market_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_market_preview.py tests/test_market_history.py tests/test_market_model.py` — 17 passed; `git diff --check` — PASS (CRLF normalization warnings only).
- Следующая задача: continue safe P2/P3 work while keeping market scans and live price actions disabled.

## P2 — explicit supplier-to-catalog import dry-run

- Статус: DONE
- Результат: added private-admin `/supplier_import_preview` requiring an exact external ID and explicit local ID/category/sale price/currency/delivery/risk mapping. It rejects duplicate local IDs before supplier GET, requires sale currency to match supplier currency, reports supplier availability separately, sets prospective local quantity to zero, and never writes the catalog or buys.
- Изменённые файлы: `bot.py`, `supplier_preview.py`, `tests/test_supplier_catalog_command.py`, `tests/test_supplier_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: supplier preview/command/HTTP/model suites — 37 passed; `git diff --check` — PASS (CRLF normalization warnings only). Supplier GET and catalog writes were mocked; no external network request or local catalog mutation occurred.
- Следующая задача: review the next safe P2 stock/catalog boundary; keep supplier purchase and automatic replenishment disabled.

## P2 — one-set and five-set stock selection is all-or-nothing

- Статус: DONE
- Результат: isolated picker checks confirm a one-set order selects exactly five unique assets when available; a five-set request with only four complete sets returns no partial reservation and leaves the source cache unchanged.
- Изменённые файлы: `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: focused 1/5-set and duplicate-picker cases — 4 passed; full `tests/test_steam_inventory.py` — 19 passed; `git diff --check` — PASS (CRLF normalization warnings only).
- Следующая задача: continue P2 inventory invariants and review concurrent cache refresh versus reservation serialization.

## P0/P2 — inventory refresh rereads voucher reservations inside delivery lock

- Статус: DONE
- Результат: moved inventory snapshot filtering/persistence into `_persist_inventory_snapshot`; voucher DB is now loaded only after `delivery_lock` is acquired. A reservation created while refresh waits can no longer be missed and reintroduced as available stock.
- Изменённые файлы: `bot.py`, `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: focused interleaving test and picker cases — 5 passed; `tests/test_steam_inventory.py tests/test_pin_delivery.py` — 27 passed; `git diff --check` — PASS (CRLF normalization warnings only). No Steam API call was made.
- Следующая задача: review remaining stock snapshot and reservation lock interactions for another independently confirmed race.

## P3 — Telegram price preview discloses excluded fees

- Статус: DONE
- Результат: pricing preview now labels gross profit/margin as “до комиссий” and states that marketplace commissions and other expenses are not included; no unsupported fee rate is assumed.
- Изменённые файлы: `bot.py`, `tests/test_pricing_preview_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pricing_preview_command.py tests/test_pricing_model.py` — 9 passed; `git diff --check` — PASS (CRLF normalization warnings only). No price changes occurred.
- Следующая задача: continue P3 competitor filtering review with explicit, operator-supplied criteria only.

## P3 — explicit competitor filtering model

- Статус: DONE
- Результат: added a pure market snapshot filter for explicitly allowed sources, excluded seller IDs, and minimum rating. With a rating threshold, offers lacking a rating are excluded; with no filters, the snapshot is unchanged.
- Изменённые файлы: `market_model.py`, `tests/test_market_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_market_model.py tests/test_market_history.py tests/test_market_preview.py` — 20 passed; `git diff --check` — PASS (CRLF normalization warnings only). No scan or price update occurred.
- Следующая задача: expose these explicit filters in dry-run market preview without persisting configuration or changing prices.

## P3 — operator-supplied competitor filters in dry-run market preview

- Статус: DONE
- Результат: `/market_preview sources|excluded-sellers|min-rating` now applies one-time explicit filters to every saved snapshot before calculating min/average/trend. Filters are not persisted; empty filtered histories are reported without substituting raw competitor data.
- Изменённые файлы: `bot.py`, `market_preview.py`, `tests/test_market_preview.py`, `tests/test_market_preview_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_market_model.py tests/test_market_preview.py tests/test_market_preview_command.py tests/test_market_history.py` — 26 passed; `git diff --check` — PASS (CRLF normalization warnings only). No scan or price update occurred.
- Следующая задача: continue P3 guard review and verify dry-run previews never call marketplace mutation APIs.

## P3 — dry-run pricing and market previews have no mutation call path

- Статус: DONE
- Результат: source review confirms `/pricing_preview` only loads the local catalog and performs `РасходыТовара` calculations; `/market_preview` only loads local history and filters in-memory snapshots. No marketplace HTTP write or lot-price setter is called from either preview path.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: prior focused pricing/market model and command suites passed (9 pricing tests; 26 market tests); static call-path review only, no marketplace request made.
- Следующая задача: continue P3/P2 data integrity review; keep all live price and listing changes disabled.

## P2 — low-stock warning in local stock dashboard

- Статус: DONE
- Результат: `/stock_status` now marks a local catalog item whose quantity is at or below its explicit minimum threshold and states that replenishment was not performed. It does not infer stock from Steam or supplier inventory. The dashboard also rejects a malformed Steam cache shape instead of displaying a false zero-stock summary.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_panel_status_commands.py tests/test_stock_thresholds.py tests/test_stock_threshold_mutations.py` — 25 passed; `git diff --check` — PASS (CRLF normalization warnings only).
- Следующая задача: continue P2/P4 review of remaining bounded, read-only operator features; no replenishment or AI action enabled.

## P4 — AI price advice requires matching currency

- Статус: DONE
- Результат: deterministic consultant no longer compares own and market prices unless the own-price currency is explicitly supplied and matches the market currency. Invalid/non-finite own prices are rejected; no price is inferred by `/ai`.
- Изменённые файлы: `ai_consultant.py`, `tests/test_ai_consultant.py`, `CODEX_PROGRESS.md`.
- Проверки: focused `tests/test_ai_consultant.py tests/test_panel_status_commands.py -k "ai or consultant"` — 11 passed, 11 deselected; `git diff --check` — PASS (CRLF normalization warnings only).
- Следующая задача: continue P4 review of product answer sources; avoid fabricating product facts or enabling any order/price action.

## P2 — supplier catalog treats HTTP 3xx as failure

- Статус: DONE
- Результат: the read-only supplier adapter now rejects redirect status codes even if the response body resembles a valid catalog; it does not parse or accept a 3xx body.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_supplier_http.py tests/test_supplier_http_env.py tests/test_supplier_catalog_command.py` — 18 passed; `git diff --check` — PASS (CRLF normalization warnings only). Requests are mocked.
- Следующая задача: continue with another safe P2/P4 item; no supplier import or purchase.

## P4 — verified FAQ content unavailable

- Статус: BLOCKED
- Результат: tracked project files contain no verified FAQ/product knowledge source. No product facts or prices were invented; `/ai` remains read-only and status-oriented.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only repository search.
- Следующая задача: continue independent roadmap work; populate FAQ only from verified product information when available.

## P3 — explicit-input pricing dry-run command

- Статус: DONE
- Результат: added admin-only `/pricing_dry_run` which feeds explicit same-currency cost, marketplace fee fraction, target margin and base price into the existing constrained pricing model. It reports a suggested value and minimum viable price without loading or changing catalog/listings or using invented market data.
- Изменённые файлы: `bot.py`, `admin_help.py`, `tests/test_pricing_preview_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_preview_command.py tests/test_pricing_model.py tests/test_admin_help.py` — 14 passed; `git diff --check` — PASS (line-ending normalization warnings only). Direct `python` launcher is a WindowsApps stub; `py -3` is the working runner.
- Следующая задача: inspect P3 controls and suggested-change audit path for a safe read-only gap.

## P3 — dry-run Telegram handler registration

- Статус: DONE
- Результат: included `/pricing_dry_run` in required-command startup validation and the isolated Telegram handler smoke check, so a future missing registration fails visibly.
- Изменённые файлы: `telegram_handler_checks.py`, `scripts/verify_telegram_handlers.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_telegram_handler_checks.py tests/test_pricing_preview_command.py tests/test_admin_help.py` — 10 passed; `git diff --check` — PASS (line-ending normalization warnings only).
- Следующая задача: locate a product-linked source before implementing persistent pricing suggestion history; ad hoc inputs are insufficient for a reliable audit record.

## P3 — persistent suggestion journal

- Статус: BLOCKED
- Результат: current dry-run uses arbitrary explicit inputs and has no product/lot identity or verified market snapshot. Persisting these as product price recommendations would create misleading audit history, so no journal write was added.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only code search of pricing and audit paths.
- Следующая задача: review another safe bounded P2/P3 item.

## P1 — updater manifest includes pricing model

- Статус: DONE
- Результат: deployment manifest omitted `pricing_model.py` even though `bot.py` imports it; added the module to the application file list so verified updates deploy the command dependency.
- Изменённые файлы: `update_bot.ps1`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 2 passed; `git diff --check` — PASS (line-ending normalization warnings only). The test failed before the fix on the missing `pricing_model.py` entry and passed afterward.
- Следующая задача: P0 Steam recipient remains fail-closed until an independent recipient identity source is available; do not process uncertain existing orders.

## P0-01 — recipient attestation and pre-POST recheck review

- Статус: DONE
- Результат: re-reviewed the current local path: expected Steam ID is kept separate from the Trade URL partner, manual attestation is private-admin-only, and recipient ID cannot be set on sending, uncertain, already-offered, or unrelated review orders. Authorization is re-read immediately before POST; tests cover changed recipient ledger and no POST when the second check fails. No order data was accessed or changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "fpreceiver or independently_recorded_recipient_mismatch" tests/test_steam_offer_service.py` — 12 passed, 231 deselected; `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_rechecks_order_authorization or funpay_post_authorization_rejects_changed_recipient"` — 2 passed, 234 deselected; `git diff --check` — PASS (line-ending warnings only). No live API used.
- Следующая задача: retain the recipient fail-closed gate until a human operator independently verifies the Steam profile for each eligible order; continue P1/P2 code-level checks without operating the bot.

## P1 — watchdog failed-spawn restart accounting

- Статус: DONE
- Результат: if Windows cannot create the watchdog's `run_bot.ps1` process, the recorded restart timestamp is rolled back so a missing launcher executable does not consume the restart limit. If rollback of the history itself fails, the watchdog pauses and retains the attempt, failing closed.
- Изменённые файлы: `watchdog_runner.py`, `tests/test_watchdog_runner.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_watchdog_runner.py tests/test_watchdog_model.py tests/test_watchdog_history.py` — 13 passed; `git diff --check` — PASS (line-ending warnings only). Process creation was mocked; bot was not started.
- Следующая задача: review heartbeat lifecycle and restart/watchdog integration without starting the bot or watchdog process.

## P1 — watchdog rejects non-finite timestamps

- Статус: DONE
- Результат: watchdog now rejects NaN, infinity, booleans and unrepresentably large timestamps in heartbeat and restart-history data, plus non-finite time/window values at model boundaries. Corrupt values are normalized as `ValueError`, allowing read-only status to fail closed cleanly; corrupt restart history cannot be silently undercounted and bypass the restart limit.
- Изменённые файлы: `watchdog_model.py`, `tests/test_watchdog_model.py`, `tests/test_watchdog_history.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_watchdog_model.py tests/test_watchdog_history.py tests/test_watchdog_runner.py tests/test_heartbeat.py tests/test_watchdog_status.py` — 29 passed; `git diff --check` — PASS (line-ending warnings only). No bot/watchdog process launched.
- Следующая задача: continue P1 review with a bounded safe check of heartbeat failure diagnostics and admin status.

## P1 — heartbeat thread transient write recovery

- Статус: DONE
- Результат: added an isolated regression test confirming `HeartbeatService` logs a transient write failure and attempts the next heartbeat instead of terminating its worker loop.
- Изменённые файлы: `tests/test_heartbeat.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_heartbeat.py tests/test_watchdog_model.py tests/test_watchdog_history.py tests/test_watchdog_runner.py` — 25 passed; `git diff --check` — PASS (line-ending warnings only).
- Следующая задача: continue safe P1/P2 work; runtime watchdog and bot startup remain unexecuted.

## P1 — bound Windows Task Scheduler restart loop

- Статус: DONE
- Результат: reduced automatic Task Scheduler retry count for the bot autostart task from 999 to 3 attempts at one-minute intervals. This prevents an effectively unbounded restart loop outside the watchdog's own restart budget; scheduled tasks were not installed or run.
- Изменённые файлы: `install_autostart.ps1`, `tests/test_win_autostart.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_win_autostart.py` — 15 passed; `git diff --check` — PASS (line-ending warnings only). Configuration was inspected statically; no scheduled task was installed or run.
- Следующая задача: continue code-level P1/P2 readiness review; keep runtime startup and sales disabled.

## P2 — supplier comparison requires one explicit currency

- Статус: DONE
- Результат: supplier candidates now carry an explicit currency, and comparison requires it to match the sale currency for every candidate. The read-only comparison prints the currency beside sale and supplier prices; missing or mixed-currency candidate sets fail closed without conversion. Candidate rows must also agree on sale price, sale currency and required quantity; booleans and fractional quantities/availability are rejected instead of being silently coerced.
- Изменённые файлы: `supplier_model.py`, `supplier_preview.py`, `tests/test_supplier_model.py`, `tests/test_supplier_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_model.py tests/test_supplier_preview.py tests/test_supplier_catalog_command.py tests/test_purchase_preview.py` — 49 passed; `git diff --check` — PASS (line-ending warnings only). No supplier API or purchase was used.
- Следующая задача: continue P2 checks for supplier import preview and local inventory boundaries; no imports or stock writes.

## P0-06 — supplier adapter exception text redaction

- Статус: DONE
- Результат: the generic read-only supplier adapter result now retains only the exception class, not arbitrary exception text that could contain authorization headers, tokens or URL parameters.
- Изменённые файлы: `supplier_model.py`, `tests/test_supplier_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_model.py tests/test_supplier_preview.py tests/test_supplier_http.py tests/test_supplier_catalog_command.py` — 45 passed; `git diff --check` — PASS (line-ending warnings only). Secret-like test text was synthetic and not a real credential.
- Следующая задача: continue safe P2 supplier/inventory review; no supplier requests or writes.

## P2 — purchase preview validates product, quantity and currency

- Статус: DONE
- Результат: purchase dry-run now requires an explicit sale currency, validates integer order/availability/seller-limit counts without bool or fractional coercion, and rejects candidate rows with mixed product IDs or inconsistent shared settings. Offer currency is filtered against the explicit sale currency, which is displayed with the financial totals. Domain limits independently reject bool quantities.
- Изменённые файлы: `purchase_preview.py`, `purchase_preview_text.py`, `tests/test_purchase_preview_text.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_purchase_preview.py tests/test_purchase_preview_text.py tests/test_preview_commands.py tests/test_market_model.py` — 37 passed; `git diff --check` — PASS (line-ending warnings only). No purchase/API call or stock write occurred.
- Следующая задача: continue P2 local inventory checks; existing saved candidate rows without explicit `sale_currency` now fail closed and need deliberate review before use.

## P2 — supplier import preview keeps supplier and local stock separate

- Статус: DONE
- Результат: reviewed the existing explicit supplier mapping dry-run. It sets the proposed local quantity to zero, displays supplier availability separately, requires matching currency and an unused local product ID, and the command does not save/import the catalog. No production change was needed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_preview.py tests/test_supplier_catalog_command.py` — 28 passed; catalog save is mocked to fail the test if called. No supplier request or catalog write occurred during verification.
- Следующая задача: continue with an independent P1/P2 code-only review; recipient identity remains fail-closed without trusted independent data.

## P2 — catalog quantity is explicitly separate from Steam/PIN stock

- Статус: DONE
- Результат: подтвердил по коду, что PIN-выдача изменяет voucher ledger/Steam cache, а универсальный каталог обновляется отдельными локальными командами и не участвует в PIN-селекторе. Административный `/catalog` теперь называет поле «локальное количество» и прямо указывает, что оно не синхронизируется с Steam-кэшем или PIN-выдачей.
- Изменённые файлы: `bot.py`, `tests/test_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_command.py tests/test_catalog_quantity.py tests/test_storefront_preview.py tests/test_panel_status_commands.py` — 30 passed; `git diff --check` — PASS. PIN, склад и реальные заказы не менялись.
- Следующая задача: продолжить P2 безопасную проверку локального каталога и цепочки предпросмотра поставщиков.

## P2 — reservation picker rejects invalid set quantities

- Статус: DONE
- Результат: `pick_cards_for_sets` теперь отклоняет ноль, отрицательное число, bool, дробное, строковое и отсутствующее количество до чтения складского кэша. Это не позволяет повреждённому заказу пройти подбор и создать пустой резерв.
- Изменённые файлы: `bot.py`, `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_steam_inventory.py tests/test_pin_delivery.py tests/test_funpay_orders.py -k "reservation or reserve or picker or set_quantity or all_or_nothing or filter_reserved_assets or pin_delivery"` — 89 passed, 186 deselected; `git diff --check` — PASS. Реальные заказы и склад не менялись.
- Следующая задача: продолжить P2 проверку локальных остатков и границ складского адаптера.

## P2 — stock dashboards filter reservations and reject corrupt counts

- Статус: DONE
- Результат: read-only аналитика и FunPay dashboard считают доступный остаток после общего фильтра резервов/проданных asset ID. Общий подсчёт отвергает некорректную структуру, asset ID и дубликаты; повреждённый кэш до фильтрации отображается как неизвестный, а не как ложный нулевой остаток.
- Изменённые файлы: `bot.py`, `tests/test_sales_analytics.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_sales_analytics.py tests/test_funpay_readonly_commands.py tests/test_panel_status_commands.py tests/test_steam_inventory.py` — 70 passed; `git diff --check` — PASS (только предупреждения Git о нормализации CRLF/LF). Реальные заказы и складские данные не читались и не менялись.
- Следующая задача: продолжить точечную проверку P2 подсчёта и отображения локального остатка.

## P0/P2 — recipient review without reservation fails closed

- Статус: DONE
- Результат: inventory filtering now returns no available stock if an order is in `review` for `wrong_recipient` or `recipient_unverified` but its reservation is missing. Other non-delivery review states without a reservation remain usable. The shared filter also fails closed on duplicate, malformed or structurally invalid cache asset IDs, so dashboard stock counts and reservation pickers cannot overstate availability.
- Изменённые файлы: `funpay_orders.py`, `tests/test_funpay_orders.py`, `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "filter_reserved_assets"` — 32 passed, 210 deselected; `py -3 -m pytest -q tests/test_steam_inventory.py tests/test_pin_delivery.py tests/test_panel_status_commands.py` — 43 passed; `git diff --check` — PASS (line-ending warnings only). No order state or inventory data was touched.
- Следующая задача: continue P2 checks on local stock counts and cache validation; preserve all uncertain-order reservations.

## P1 — watchdog does not spend restart budget while bot mutex is held

- Статус: DONE
- Результат: before recording or announcing a restart, Windows watchdog now probes the Python Telegram polling mutex. A held mutex or an indeterminate probe changes the outcome to a fail-closed pause; it neither starts the launcher nor consumes restart budget. This handles a stale heartbeat while the bot process is still alive, and notifications report the final pause decision rather than a false restart. A free mutex retains the bounded restart path.
- Изменённые файлы: `watchdog_runner.py`, `tests/test_watchdog_runner.py`, `CODEX_PROGRESS.md`.
- Проверки: watchdog, heartbeat and status tests — 32 passed; mutex and process launch were mocked; neither bot nor watchdog runtime was started.
- Следующая задача: continue code-only P1/P2 verification; no live operations.

## P1 — updater deploys watchdog runner mutex guard

- Статус: DONE
- Результат: added `watchdog_runner.py` to the updater application manifest because the installed Scheduled Task invokes it directly. Tests verify the updater contains the local import closures of both bot and watchdog, and that the runner flows through `$DeploymentFiles`/`$available` into both `Backup-CardBotFiles` and `Restore-CardBotFiles`.
- Изменённые файлы: `update_bot.ps1`, `tests/test_updater_deployment_manifest.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 3 passed; `powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tests/test_update_bot_integrity.ps1` — PASS (isolated temporary files); `git diff --check` — PASS. The updater and scheduled task were not run.
- Следующая задача: continue safe P1 readiness checks; leave live runtime acceptance gated.

## P1 — updater blocks when running-process detection is uncertain

- Статус: DONE
- Результат: updater no longer suppresses Windows process-enumeration failures and then assumes the bot is stopped. A Python process with an unavailable command line is now treated as a possible bot; heartbeat fallback only identifies a Python process. Process detection errors block deployment with a generic diagnostic.
- Изменённые файлы: `update_bot.ps1`, `tests/test_update_bot_integrity.ps1`, `CODEX_PROGRESS.md`.
- Проверки: `powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tests/test_update_bot_integrity.ps1` — PASS; isolated mocks cover bot command-line detection, hidden Python command line, and CIM failure. `py -3 -m pytest -q tests/test_telegram_update_handoff.py tests/test_updater_deployment_manifest.py` — 29 passed; `git diff --check` — PASS. Updater was not run.
- Следующая задача: continue P1 updater/restart handoff review without performing a real update or restart.

## P1 — incomplete updater rollback blocks launcher and watchdog restart

- Статус: DONE
- Результат: updater now creates a persistent recovery marker before replacing deployment files. It clears the marker only after verified installation or successful rollback; incomplete rollback, abrupt updater interruption, or marker-cleanup failure leaves recovery required. `run_bot.ps1` blocks startup and suppresses its post-update relaunch while the marker exists; watchdog also pauses without consuming restart budget. The marker is ignored and forbidden from tracked runtime files; architecture documentation describes the manual recovery gate. Existing updater invocation and normal safe rollback still restart the installed version.
- Изменённые файлы: `update_bot.ps1`, `run_bot.ps1`, `watchdog_runner.py`, `.gitignore`, `scripts/verify_no_tracked_runtime_files.py`, `docs/ARCHITECTURE.md`, `tests/test_update_bot_integrity.ps1`, `tests/test_watchdog_runner.py`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: watchdog/heartbeat/status/handoff pytest suites — 66 passed; `powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tests/test_update_bot_integrity.ps1` — PASS, including PowerShell parsing and isolated updater function tests; `py -3 scripts/verify_no_tracked_runtime_files.py` — PASS; `git diff --check` — PASS. No updater, bot or watchdog process was started.
- Следующая задача: continue code-only P1 restart/rollback review; retain recovery gate until an operator verifies and clears any marker.

## P1 — Telegram watchdog status exposes updater recovery gate

- Статус: DONE
- Результат: `/watchdog_status` now checks the recovery marker read-only. If present, it reports `pause`, says automatic startup is blocked, and instructs the operator to compare installed files with `backups/`, restore a consistent version, and remove the marker only after integrity verification. If marker access is indeterminate, status fails closed and reports the block.
- Изменённые файлы: `bot.py`, `runtime/health_service.py`, `tests/test_watchdog_status.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: watchdog status, panel access, update handoff, deployment manifest and handler checks — 54 passed; `git diff --check` — PASS. The status command and runtime were not launched.
- Следующая задача: continue safe P1/P2 code checks; production startup and live operations remain gated.

## P1 — direct Python startup honors updater recovery gate

- Статус: DONE
- Результат: direct `py bot.py` startup now checks the persistent updater recovery marker before taking the singleton mutex or starting heartbeat, workers, or Telegram polling. Marker presence and marker-check errors both fail closed. The standard launcher, scheduled task, and watchdog already route through the gated PowerShell launcher.
- Изменённые файлы: `bot.py`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_telegram_update_handoff.py tests/test_watchdog_runner.py tests/test_win_autostart.py` — 62 passed; `git diff --check -- bot.py tests/test_telegram_update_handoff.py` — PASS. No bot, launcher, scheduled task, watchdog, or updater was started.
- Следующая задача: continue the next safe, unverified P1/P2 task from the project roadmap.

## P1 — batch launcher blocks ASF during updater recovery

- Статус: DONE
- Результат: `start.bat` now exits on the updater recovery marker before invoking the updater, starting ASF, or entering the bot launcher. Static regression coverage confirms both scheduled-task setup paths call `start.bat`, and the watchdog checks the same marker before launching `run_bot.ps1`.
- Изменённые файлы: `start.bat`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_telegram_update_handoff.py tests/test_win_autostart.py tests/test_watchdog_runner.py` — 63 passed; `powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tests/test_update_bot_integrity.ps1` — PASS; `git diff --check -- start.bat tests/test_telegram_update_handoff.py CODEX_PROGRESS.md` — PASS. A first pytest invocation mistakenly included the PowerShell script as a pytest target and ran no tests; it was rerun correctly as a PowerShell script. No launcher, updater, ASF, bot, watchdog, or scheduled task was started.
- Следующая задача: continue independent safe P1/P2 verification; retain the marker and manual recovery gate until an operator verifies a consistent installation.

## P2 — read-only supplier adapter security recheck

- Статус: DONE
- Результат: rechecked current supplier HTTP and preview code. The adapter uses HTTPS GET only, refuses redirects, sanitizes upstream exception details, and validates catalog rows. Import preview keeps local stock at zero and has no catalog-save path. No new production issue was confirmed; no code change was needed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py tests/test_supplier_model.py tests/test_supplier_preview.py tests/test_supplier_catalog_command.py` — 45 passed; `git diff --check -- CODEX_PROGRESS.md` — PASS. Tests use mocked requests; no supplier network request or import occurred.
- Следующая задача: continue a separate safe P1/P2 code-level review; keep recipient verification and live operations gated.

## P1 — FunPay dashboard command owner-context regression coverage

- Статус: DONE
- Результат: added isolated AST-level coverage for the FunPay dashboard message handler. It verifies group chat, wrong chat owner, and wrong sender do not render or send the dashboard, while the configured owner in private chat can view it. Production authorization logic already enforced these checks; no Playerok code was changed.
- Изменённые файлы: `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py tests/test_panel_status_commands.py tests/test_funpay_orders.py -k "dashboard or callback or status_command or readonly_status"` — 35 passed, 250 deselected; `git diff --check -- tests/test_funpay_readonly_commands.py CODEX_PROGRESS.md` — PASS. No Telegram or production runtime was started.
- Следующая задача: continue independent P1/P2 code-level verification; keep P0 recipient identity fail-closed until independently trusted evidence exists.

## P0-04 — recheck FunPay status command aliases and dashboard

- Статус: DONE
- Результат: rechecked `/fp`, `/fp status`, `/fp_status`, the status button and FunPay dashboard callbacks. They route through the read-only path, require configured-owner private context, and pass `raise_lots=False`; config/Golden Key persistence remains separate in the explicit key-setting handler. No production defect was found.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py tests/test_funpay_orders.py -k "fp_commands or readonly_status or funpay_callbacks_require_admin_in_private_chat or dashboard_command_requires_private_owner_context"` — 14 passed, 254 deselected; `git diff --check -- tests/test_funpay_readonly_commands.py bot.py` — PASS. No FunPay request or lot action was performed.
- Следующая задача: continue independent P1/P2 code-level verification; keep recipient identity fail-closed until independently trusted evidence exists.

## P0-05 — FunPay/Steam exception diagnostics redaction audit

- Статус: DONE
- Результат: traced current FunPay attachment, order-selection, audit, Steam session, inventory and offer failure paths. User-facing and structured audit messages use fixed/sanitized errors; traceback-producing handlers run under `RedactingFormatter`, while delivery paths log exception types rather than request contents. Attachment parser errors are fixed messages; no trade URL or auth data is intentionally logged. No confirmed new leak was found and no code change was needed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_log_redaction.py tests/test_funpay_chat_messages.py tests/test_funpay_orders.py -k "redact or secret_free or steam_call_exception or attachment" tests/test_steam_session_validation.py` — 18 passed, 234 deselected; `git diff --check -- CODEX_PROGRESS.md bot.py funpay_orders.py` — PASS. Synthetic secret fixtures only; no real service calls.
- Следующая задача: continue independent P1/P2 code-level checks; retain recipient verification and live operation gates.

## P2 — local catalog quantity command regression coverage

- Статус: DONE
- Результат: added isolated command tests covering successful quantity update, audit event, unchanged product pricing/identity, invalid negative/fractional quantity, unknown product ID, and non-owner denial before catalog access. The production command already changes only local catalog metadata; no production code or real catalog data was touched.
- Изменённые файлы: `tests/test_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_command.py tests/test_product_catalog.py` — 21 passed; `git diff --check -- tests/test_catalog_command.py CODEX_PROGRESS.md` — PASS. Initial attempts exposed test-only missing imports/fixture and case mismatch; corrected and reran successfully.
- Следующая задача: continue independent P2 catalog/stock review; do not connect this local quantity to Steam inventory or enable supplier replenishment.

## P2 — catalog add/update handle local storage failure

- Статус: DONE
- Результат: `/catalog_add` and `/catalog_update` now catch local `OSError` from catalog persistence and report that the catalog was not saved. Audit is not appended on that failure. The write remains atomic, so the existing catalog stays intact when replace/write fails.
- Изменённые файлы: `bot.py`, `tests/test_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_command.py tests/test_product_catalog.py` — 23 passed; isolated failure-injection verifies both handlers do not report success or audit after save failure; `git diff --check -- bot.py tests/test_catalog_command.py CODEX_PROGRESS.md` — PASS. No real catalog file was accessed or changed.
- Следующая задача: continue independent P2 catalog/stock integrity review; keep supplier import, stock replenishment and live sales disabled.

## P2 — prove atomic catalog and audit replacement failure

- Статус: DONE
- Результат: added temp-directory failure-injection tests that make `os.replace` fail during catalog save and audit append. Both preserve the prior file byte-for-byte and remove the staged temporary file; the failure propagates to the caller for safe handling.
- Изменённые файлы: `tests/test_product_catalog.py`, `tests/test_catalog_audit.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_product_catalog.py tests/test_catalog_audit.py tests/test_catalog_command.py tests/test_catalog_quantity.py tests/test_catalog_remove.py tests/test_catalog_price.py` — 42 passed; `git diff --check -- tests/test_product_catalog.py tests/test_catalog_audit.py CODEX_PROGRESS.md` — PASS. Only temporary test paths were written.
- Следующая задача: continue P2 local catalog/stock boundaries; no real catalog, warehouse, supplier or marketplace changes.

## P2 — local quantity command is isolated from delivery state

- Статус: DONE
- Результат: strengthened the quantity-command test so runtime JSON writes and `send_trade_offer` fail immediately if invoked. The command only reads owner config, updates the local product catalog and emits its local audit event; it does not read/write voucher or Steam cache state and cannot send a Steam offer.
- Изменённые файлы: `tests/test_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_command.py tests/test_catalog_quantity.py tests/test_pin_delivery.py` — 23 passed; `git diff --check -- tests/test_catalog_command.py CODEX_PROGRESS.md` — PASS. Delivery tests are isolated/mocked; no real offer was sent.
- Следующая задача: continue independent P2 local catalog/stock-boundary review; keep supplier import, replenishment and live sales disabled.

## P2 — catalog wizard final persistence failure recovery

- Статус: DONE
- Результат: when a completed wizard draft cannot be persisted due to an I/O error or catalog validation/duplicate-ID rejection, the handler discards that completed draft and reports that no product was confirmed. Invalid intermediate field values still retain the current wizard stage. Audit runs only after successful catalog persistence.
- Изменённые файлы: `bot.py`, `tests/test_catalog_wizard_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_wizard.py tests/test_catalog_wizard_command.py tests/test_catalog_command.py` — 16 passed; `git diff --check -- bot.py tests/test_catalog_wizard_command.py CODEX_PROGRESS.md` — PASS. Handler tests mock all persistence and delivery endpoints; no runtime data or Steam operation was used.
- Следующая задача: continue independent P2 local catalog/stock-boundary review; keep supplier imports, replenishment and live sales disabled.

## P2 — reject malformed required fields in local catalog

- Статус: DONE
- Результат: catalog loading no longer stringifies JSON values for required product fields. Invalid `null` values now fail closed through the product model instead of becoming plausible text such as `"None"`; price parsing is delegated to the model's validated decimal conversion.
- Изменённые файлы: `product_catalog.py`, `tests/test_product_catalog.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_product_catalog.py tests/test_catalog_command.py tests/test_catalog_quantity.py tests/test_catalog_wizard.py tests/test_catalog_wizard_command.py` — 39 passed; `git diff --check -- product_catalog.py tests/test_product_catalog.py bot.py tests/test_catalog_wizard_command.py CODEX_PROGRESS.md` — PASS. Tests use temporary paths only.
- Следующая задача: continue P2 local catalog validation review; do not connect local quantity to delivery or supplier operations.

## P1 — Windows startup and watchdog review

- Статус: DONE
- Результат: reviewed launcher mutex/recovery-marker gates, watchdog heartbeat and restart budget handling, and existing isolated checks. No additional defect was confirmed, so no startup or watchdog code was changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: source review of `run_bot.ps1`, `start.bat`, `watchdog_runner.py`, `watchdog_model.py`, and existing `tests/test_watchdog_runner.py`, `tests/test_watchdog_status.py`, `tests/test_heartbeat.py`, `tests/test_win_autostart.py`; no runtime process was started. Existing repo-wide dirty state preserved.
- Следующая задача: continue P2 domain-model validation and catalog/stock boundary review.

## P2 — Product rejects non-string currency values consistently

- Статус: DONE
- Результат: `Product` now raises the documented `ValueError` for `None`, numeric, or boolean currency values instead of leaking `AttributeError`; currency string normalization is unchanged.
- Изменённые файлы: `product_model.py`, `tests/test_product_catalog.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_product_catalog.py tests/test_catalog_command.py tests/test_catalog_quantity.py tests/test_catalog_wizard.py tests/test_catalog_wizard_command.py tests/test_stock_model.py tests/test_replenishment_model.py` — 52 passed; `py -3 -m pytest -q tests/test_product_model.py tests/test_product_catalog.py tests/test_stock_model.py tests/test_replenishment_model.py` — 45 passed; `git diff --check` on relevant files — PASS.
- Следующая задача: continue P2 validation review; keep warehouse accounting separate from the existing Steam inventory and delivery flows.

## P2 — reject malformed supplier catalog text fields

- Статус: DONE
- Результат: the read-only supplier HTTP adapter now rejects rows whose required `id`, `name`, or `currency` fields are not strings. It no longer converts null/numeric values into misleading text; complete supplier responses remain all-or-nothing, redirects remain disabled, and errors expose only exception types.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py tests/test_supplier_model.py tests/test_supplier_preview.py tests/test_supplier_catalog_command.py` — 51 passed; `git diff --check` on relevant files — PASS. HTTP call was stubbed; no network request was made.
- Следующая задача: continue P3 pricing dry-run validation; no supplier imports, purchases or live marketplace updates.

## P3 — reject unknown pricing mode

- Статус: DONE
- Результат: `ОграниченияЦены` now normalizes recognized string/enum modes and rejects any unknown mode at construction, preventing silent fallback to base-price behavior.
- Изменённые файлы: `pricing_model.py`, `tests/test_pricing_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_market_preview.py tests/test_profit_model.py` — 25 passed; `git diff --check` on relevant files — PASS. All pricing paths were dry-run/read-only; no listing price was changed.
- Следующая задача: continue P3 pricing safety review; preserve manual confirmation and the no-live-price-change gate.

## P3 — require an explicit boolean emergency stop

- Статус: DONE
- Результат: pricing constraints now reject `None`, numeric and string values for the emergency-stop flag. Only explicit `True` or `False` is accepted, preventing configuration coercion from silently changing the stop state.
- Изменённые файлы: `pricing_model.py`, `tests/test_pricing_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_market_preview_command.py` — 21 passed; `git diff --check` on relevant files — PASS. No live pricing or listing operation was invoked.
- Следующая задача: continue P3 guard review; all real price changes remain disabled.

## P4 — avoid unverified healthy states in AI recommendations

- Статус: DONE
- Результат: `/ai` now marks order-ledger health and external API reachability as unknown because the handler does not validate either source. It no longer treats a configured Playerok token as proof that external APIs are healthy. AI recommendations remain deterministic and read-only.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_ai_consultant.py tests/test_panel_status_commands.py` — 24 passed; `git diff --check` on relevant files — PASS. No external API calls, order writes or Playerok operations were made.
- Следующая задача: continue P4 grounding/handoff review; no AI actions on orders, prices or stock.

## P5 — redact platform adapter exception details

- Статус: DONE
- Результат: generic read-only marketplace adapters now return only the exception type in failed results. Exception text, which may contain credentials or private URLs, is no longer propagated into caller-visible errors.
- Изменённые файлы: `marketplace_model.py`, `tests/test_marketplace_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_marketplace_model.py tests/test_plugin_registry.py tests/test_plugin_preview.py` — 14 passed; `git diff --check` on relevant files — PASS. Redaction fixture uses a synthetic token only.
- Следующая задача: continue P5 integration-contract and safe deployment review; do not import or execute third-party modules.

## P4 — operator handoff for non-automated FunPay messages

- Статус: DONE
- Результат: verified that buyer messages without a recognized trade-link input are sent to the configured admin chat with a manual reply action. The AI consultant itself remains admin-only and has no buyer-facing or transactional route; no unverified FAQ response was added.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only review of `funpay_check_unread_chats` and `callback_fp_reply`, plus existing invalid-context/target coverage in `tests/test_funpay_orders.py`; no buyer message or outbound reply was sent.
- Следующая задача: maintain the manual handoff until a verified product FAQ is available.

## P5 — updater backup, rollback and deployment manifest checks

- Статус: DONE
- Результат: reviewed updater integrity/backup/rollback branches; no new defect confirmed. Existing tests exercise SHA verification, required deployment files, backup failure, rollback failure tracking and recovery marker behavior using temporary directories.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `pwsh -NoLogo -NoProfile -NonInteractive -File tests/test_update_bot_integrity.ps1` — PASS; `py -3 -m pytest -q tests/test_updater_deployment_manifest.py tests/test_telegram_update_handoff.py` — 34 passed. No updater invocation against the project, network request, installation or restart occurred.
- Следующая задача: continue P5 deployment/recovery audit; keep any VPS migration or live updater run outside this code-only session.

## P5 — prevent FunPay ledger backup overwrite

- Статус: DONE
- Результат: `/fpcoldstart CONFIRM` now creates its archive with an exclusive file create, microsecond timestamp and collision suffix. A repeated archive cannot truncate an earlier backup; the ledger clear remains after a fully copied and `fsync`'d archive. A failed source read removes the incomplete archive and aborts the clear.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k fpcoldstart` — 6 passed, 238 deselected; `py -3 -m py_compile bot.py tests/test_funpay_orders.py` — PASS; `git diff --check` on relevant files — PASS. Tests use temporary directories or mocks; no production order ledger was touched.
- Следующая задача: continue P5 backup/restore review; no production backup or restore operation without explicit authorization.

## P5 — cover shared atomic JSON state writer failures

- Статус: DONE
- Результат: added regression coverage for the shared `save_json` path used by the FunPay ledger. A failed `os.replace` or JSON serialization error leaves the previous state file byte-for-byte unchanged and removes the temporary file.
- Изменённые файлы: `tests/test_json_state_saving.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_json_state_saving.py tests/test_funpay_ledger_fail_closed.py` — 11 passed; `git diff --check` on relevant files — PASS. All writes occurred under pytest temporary directories.
- Следующая задача: continue P5 recovery audit; do not run production backup or restore operations.

## P5 — fail closed when FunPay ledger metadata is inaccessible

- Статус: DONE
- Результат: `load_funpay_orders` now distinguishes a genuinely absent ledger from `stat` permission/I/O errors. Only a missing path with no existing directory entry yields an empty ledger; unreadable paths and dangling symlinks block processing instead of appearing empty.
- Изменённые файлы: `bot.py`, `tests/test_funpay_ledger_fail_closed.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_ledger_fail_closed.py tests/test_funpay_orders.py -k "ledger or recover_interrupted_funpay_deliveries or restart_then_replayed"` — 31 passed, 223 deselected; `py -3 -m py_compile bot.py tests/test_funpay_ledger_fail_closed.py` — PASS; `git diff --check` — PASS. Permission failure is synthetic; ledger fixtures use pytest temp paths.
- Следующая задача: continue P0/P5 ledger recovery audit; no real ledger or order was touched.

## P1 — повторная проверка Windows single-instance и update recovery

- Статус: DONE
- Результат: проверены mutex в `run_bot.ps1`, блокировка автозапуска при recovery marker, приоритет локального ASF и ограниченные повторные запуски Scheduled Task. Подтверждённого дефекта в просмотренном участке не найдено; production-запуск не выполнялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_win_autostart.py tests/test_telegram_update_handoff.py -k "start_prefers_project_local_asf or scheduled_task_auto_restart_is_bounded or recovery_marker or update_handoff"` — 33 passed, 13 deselected; `git diff --check` — PASS.
- Следующая задача: проверить watchdog heartbeat и restart lock на безопасное поведение при ошибках чтения/неопределённом состоянии.
## P1 — watchdog heartbeat и fail-closed restart

- Статус: DONE
- Результат: подтверждено, что отсутствующий/stale heartbeat не запускает восстановление без безопасного решения; повреждённая/недоступная история блокирует автоматику; recovery marker, занятый/неизвестный mutex и ошибки запуска также переводят watchdog в паузу. Поведение уже реализовано, production-процессы не запускались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_watchdog_model.py tests/test_watchdog_runner.py tests/test_heartbeat.py tests/test_watchdog_status.py` — 37 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P0 read-only Telegram команд и административных прав FunPay.
## P0-05/P0-07 — read-only FunPay status и права доступа

- Статус: DONE
- Результат: `/fp`, `/fp status`, `/fp_status` и status-кнопки требуют личный чат администратора. Проверки статуса не сохраняют конфигурацию, не меняют Golden Key и не поднимают лоты; установка ключа отделена в явную admin-команду. Проверены безопасный вывод HTML-диагностики и отсутствие ключа в ответах.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py` — 26 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P0 проверку Telegram callback/FSM доступа и утечки чувствительных данных.
## P0-07 — FunPay callback/FSM reply authorization

- Статус: DONE
- Результат: проверен callback выбора ответа и краткоживущее состояние заказа. `callback_fp_reply` уже требует личный чат, совпадающий ID администратора и совпадающий ID отправителя; callback выбора заказа повторно проверяет администратора и истечение срока, удаляет одноразовый token до обработки. Не было сетевых отправок и утечки trade URL в лог.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "callback and private_chat or reply_callback_rejects_invalid_context"` — 9 passed, 235 deselected; `git diff --check` — PASS.
- Следующая задача: продолжить P0 диагностику сетевых ошибок FunPay/Steam и безопасного отображения исключений.
## P0-06 — сетевые ошибки и диагностические сообщения FunPay/Steam

- Статус: DONE
- Результат: проверены Steam POST timeout/429/5xx/непонятный ответ — они переводят результат в unknown и не допускают автоматический повтор. Исключения в вызовах выдачи сохраняют тип без текста; Telegram-диагностика не раскрывает upstream payload, токен ссылки или секрет. Ошибки чтения вложений показывают только контролируемую причину/тип исключения.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_chat_messages.py tests/test_steam_offer_service.py tests/test_steam_offer_status.py tests/test_log_redaction.py` — 22 passed; `git diff --check` — PASS.
- Следующая задача: проверить P0-02/P0-03 состояния восстановления и атомарность склада на отказах записи ledger/cache.
## P0-02/P0-03/P0-04 — повторные события, ledger и резерв

- Статус: DONE
- Результат: повторно проверены пути reserve/refund/completion, replay оплаты/ссылки, restart после `sending`, late Steam result после возврата и ручное освобождение. Подтверждено по кодовым путям и регрессиям: при неопределённом результате резерв сохраняется; восстановление идемпотентно; повторный Steam offer блокируется; ошибки ledger/cache не приводят к повторному использованию asset ID. Нового подтверждённого дефекта не найдено.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "reserve_then_refund or reservation_write_failure or completion_keeps_reservation or restart_then_replayed or replayed_payment_reuses or payment_replay_recovers or refund_save_failure or late_steam_result or refund_during_risk_check or replayed_trade_url or accepted_keeps_reservation or fprelease_keeps_reservation or fprefundresolve_retry"` — 25 passed, 219 deselected; `git diff --check` — PASS.
- Следующая задача: проверить FunPay recipient ручную процедуру подтверждения и её audit trail без изменения реальных заказов.
## P0-01 — independent expected Steam recipient procedure

- Статус: DONE (код); production acceptance: BLOCKED без независимых данных оператора
- Результат: `/fpreceiver` принимает только явное подтверждение `CONFIRM_INDEPENDENT`, нормализует account ID/SteamID64, доступна только администратору в личном чате, записывает verifier/time и audit, запрещает замену существующего ID и не отправляет Steam offer/не меняет резерв. По одному Trade URL expected ID не формируется. Ни один реальный заказ не изменялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "fpreceiver or independently_recorded_recipient_mismatch or independent_expected_recipient"` — 13 passed, 231 deselected; `git diff --check` — PASS.
- Следующая задача: продолжить P2 локальные каталог/импортные preview проверки без публикации лотов и закупок.
## P2 — reject negative supplier availability in catalog preview

- Статус: DONE
- Результат: supplier catalog preview теперь отклоняет отрицательный остаток, как уже делает mapping/import preview; некорректные данные больше не отображаются оператору как обычный остаток.
- Изменённые файлы: `supplier_preview.py`, `tests/test_supplier_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_preview.py` — 20 passed; `git diff --check -- supplier_preview.py tests/test_supplier_preview.py CODEX_PROGRESS.md` — PASS.
- Следующая задача: проверить корректность low-stock thresholds и расчёта доступного запаса для карточек и универсального каталога.
## P2 — low-stock threshold и доступный остаток

- Статус: DONE
- Результат: проверены валидация min/target/max, явный `None` для ненастроенных порогов, расчёт Steam-доступности через отфильтрованный резерв/проданные asset ID и показ `unknown` при повреждённом кэше. Подтверждённого дефекта в рассмотренном контуре не найдено; закупок и изменений каталога не было.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_stock_thresholds.py tests/test_stock_threshold_mutations.py tests/test_stock_model.py tests/test_replenishment_model.py tests/test_replenishment_preview.py tests/test_panel_status_commands.py -k "stock or threshold or replenishment or preview"` — 31 passed, 10 deselected; `git diff --check` — PASS.
- Следующая задача: продолжить P5 резервное копирование и восстановление — проверить поведение при недоступной backup-директории и повреждённом источнике на временных тестовых путях.
## P5 — updater backup/rollback failure handling

- Статус: DONE
- Результат: изолированный PowerShell harness извлекает только updater helper-функции и проверяет временные install/backup пути. Backup сверяется SHA-256, obstruction/failure не изменяет исходные файлы, rollback сообщает отсутствующую копию и восстанавливает только подтверждённые файлы; marker пишется атомарно. Сам updater и production-файлы не запускались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tests/test_update_bot_integrity.ps1` — PASS; `git diff --check` — PASS.
- Следующая задача: проверить launcher/autostart и watchdog взаимодействие в тестовом режиме; не устанавливать и не менять реальные scheduled tasks.
## P3 — Auto Pricing DRY RUN and anti-dumping guards

- Статус: DONE (preview contour)
- Результат: подтверждено, что команды доступны администратору, рассчитывают только предложения цены, явно сообщают об отсутствии изменений лотов/каталога и блокируют недопустимую маржу, границы, резкие изменения и аварийную остановку. Реальные marketplace update endpoints в этом потоке не вызываются.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_market_model.py tests/test_market_preview.py tests/test_market_preview_command.py` — 39 passed; `git diff --check` — PASS.
- Следующая задача: проверить P4 AI-консультанта на запрет действий с заказами и на использование только подтверждённых данных.
## P4 — AI-консультант read-only и отсутствие выдуманных фактов

- Статус: DONE
- Результат: консультант формирует только рекомендации из переданных snapshots, сообщает о недостатке фактов, не сравнивает цены при неподтверждённой/разной валюте и не имеет команд для изменения заказов, цен, склада или финансовых операций. `/ai` ограничена личным чатом администратора.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_ai_consultant.py tests/test_panel_status_commands.py -k "ai or status_commands_require_admin"` — 12 passed, 12 deselected; `git diff --check` — PASS.
- Следующая задача: проверить контрольные static/safety scripts и итоговую целостность ограниченных diff, затем продолжить оставшиеся безопасные roadmap-задачи.
## P1/P5 — Windows/autostart static controls

- Статус: DONE (кодовые/static проверки)
- Результат: Windows launcher/autostart assertions прошли; ранее проверенные mutex/recovery marker и watchdog lock остаются fail-closed. Telegram handler verifier распознал обязательные панели/команды; tracked runtime file verifier не обнаружил runtime-файлов в Git. Реальные Scheduled Tasks, бот и ASF не запускались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_win_autostart.py` — 15 passed; `py -3 scripts/verify_telegram_handlers.py` — ok; `py -3 scripts/verify_no_tracked_runtime_files.py` — ok; `git diff --check` — PASS.
- Следующая задача: продолжить безопасный аудит документации эксплуатации и оставшихся P1/P2 пробелов; Steam recipient production acceptance требует независимой ручной сверки и отдельного разрешения на реальную операцию.
## P2 — successful reservation coverage for five-set orders

- Статус: DONE
- Результат: добавлен успешный сценарий picker для 5 полных сетов. Проверяются ровно 25 уникальных asset ID и неизменность исходного кэша; сохранён сценарий отказа при нехватке одного сета. Это закрывает пробел покрытия без запуска Steam/API.
- Изменённые файлы: `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_steam_inventory.py -k "all_or_nothing_for_one_and_five_set_orders"` — 3 passed, 24 deselected; `git diff --check` — PASS.
- Следующая задача: продолжить аудит фактических P2 складских сигналов и P5 локального/VPS deployment boundaries.
## P1 — watchdog honors CARDBOT_DATA_DIR

- Статус: DONE
- Результат: watchdog теперь читает heartbeat, restart history и admin state из того же настроенного runtime data directory, что и бот. `run_bot.ps1` и updater recovery marker остаются в каталоге приложения. Добавлена regression на configured data path; тест восстанавливает module state и environment.
- Изменённые файлы: `watchdog_runner.py`, `tests/test_watchdog_runner.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_watchdog_runner.py tests/test_watchdog_status.py tests/test_heartbeat.py` — 25 passed; `py -3 -m py_compile watchdog_runner.py tests/test_watchdog_runner.py` — PASS; `git diff --check` — PASS.
- Следующая задача: проверить setup/autostart contract при заданном `CARDBOT_DATA_DIR` и отдельном каталоге приложения.
## P1 — runtime data path and scheduled watchdog contract

- Статус: DONE (кодовый контракт)
- Результат: подтверждено, что оба Scheduled Task запускаются в каталоге проекта, а процесс watchdog наследует пользовательские environment variables, включая `CARDBOT_DATA_DIR`; после исправления он читает heartbeat/history из той же директории, что и бот. Реальные задачи Windows не устанавливались и не запускались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_win_autostart.py tests/test_watchdog_runner.py` — 33 passed; `git diff --check` — PASS.
- Следующая задача: проверить deployment checklist и тестовые инструкции на несоответствие текущему NO-GO и ограничениям автовыдачи.
## P1 — deployment checklist and acceptance instructions

- Статус: DONE (documentation audit)
- Результат: README, launch checklist, acceptance runbook, architecture and Windows launch contract are consistent: readiness remains NO-GO, documentation is not permission for a live operation, recipient review is required, and autodelivery must not be enabled. All local Markdown links in the reviewed docs resolve. No documentation edit was needed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_telegram_update_handoff.py tests/test_win_autostart.py` — 46 passed; local Markdown link scan — 0 broken links; `git diff --check` — PASS.
- Следующая задача: продолжить P2 проверку складских уведомлений и поддержки остатков каталога без закупки/публикации.
## P2 — low-stock warning coverage

- Статус: DONE (текущая модель эксплуатации)
- Результат: Steam inventory предупреждает администратора после успешной выдачи при остатке ниже 10/5 полных сетов; `/stock_status` показывает пороги универсального каталога и отметку на/ниже минимума. Каталог пока локальный/read-only для внешней продажи, поэтому автоматического уведомления при внешнем изменении его количества нет; закупок и импорта не выполнялось.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pin_delivery.py tests/test_panel_status_commands.py -k "pin_delivery or stock_status"` — 15 passed, 10 deselected; `git diff --check` — PASS.
- Следующая задача: продолжить P1/P5 аудит локального data directory для health/status и backup путей.
## P5 — runtime data Git exclusion coverage

- Статус: DONE
- Результат: denylist tracked-file verifier расширен на все runtime `*_FILE` пути, объявленные в `bot.py`, включая точное `inventory_cache.json`, Playerok order state и updater handoff markers. `.gitignore` теперь исключает недостающие отдельные DATA_DIR файлы. Добавлены тесты на соответствие denylist реальным bot paths и на git-ignore для runtime names.
- Изменённые файлы: `.gitignore`, `scripts/verify_no_tracked_runtime_files.py`, `tests/test_runtime_file_policy.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_runtime_file_policy.py tests/test_telegram_update_handoff.py` — 33 passed; `py -3 scripts/verify_no_tracked_runtime_files.py` — `ok`; `py -3 -m py_compile scripts/verify_no_tracked_runtime_files.py tests/test_runtime_file_policy.py` — PASS; `git diff --check` — PASS.
- Следующая задача: продолжить P5 state backup feasibility; runtime backup не должен копировать Steam/FunPay secrets без защищённого ключевого контура.
## P5 — close remaining runtime artifact denylist gaps

- Статус: DONE
- Результат: verifier также запрещает tracking временных FunPay inputs, DPAPI GitHub token, installed-requirements marker, update commit marker, runtime lock и initialization markers. `.gitignore` уже исключает эти файлы; regression теперь проверяет и denylist, и ignore behavior.
- Изменённые файлы: `scripts/verify_no_tracked_runtime_files.py`, `tests/test_runtime_file_policy.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_runtime_file_policy.py` — 2 passed; `py -3 scripts/verify_no_tracked_runtime_files.py` — `ok`; py_compile и `git diff --check` — PASS.
- Следующая задача: продолжить независимые безопасные P1/P2 проверки; полноценный runtime backup потребует защищённого ключевого/восстановительного контура и не должен создаваться в открытом виде.
## P5 — clarify updater versus runtime backup boundary

- Статус: DONE (кодовая граница и документация)
- Результат: добавлена regression, запрещающая включать runtime state/credentials в updater deployment/rollback manifest. README, architecture and launch checklist теперь явно говорят, что updater backup — только deployment files, а защищённый backup/restore `CARDBOT_DATA_DIR` пока не реализован. Runtime backups не создавались.
- Изменённые файлы: `tests/test_updater_deployment_manifest.py`, `README.md`, `docs/ARCHITECTURE.md`, `docs/LAUNCH_READINESS_CHECKLIST.md`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 4 passed; локальные Markdown links — 0 broken; `git diff --check` — PASS.
- Следующая задача: продолжить P5 design-safe backup implementation only after defining an encryption/recovery mechanism; until then runtime data remains outside updater rollback.
## P1 — Steam/ASF status and saved-session validation

- Статус: DONE (изолированные status/session checks)
- Результат: `/asf_status` показывает только безопасное состояние доступности, не upstream payload; сохранённая Steam-сессия валидируется перед использованием, а ASF Steam Guard error redacted. Все сетевые ответы и сохранения в тестах подменены mocks; реальный Steam login/ASF IPC не запускались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_asf_status_command.py tests/test_steam_session_validation.py` — 5 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P1/P2 независимые проверки; runtime data backup остаётся явно обозначенным отсутствующим, а acceptance FunPay — NO-GO до ручного recipient review.

## P2 — prevent duplicate purchase offers in dry-run

- Статус: DONE
- Результат: purchase preview now rejects repeated source/offer ID pairs and missing/non-string offer identity fields, preventing one listing from inflating planned availability. No purchase, import, external request, or warehouse mutation occurred.
- Изменённые файлы: `purchase_preview_text.py`, `tests/test_purchase_preview_text.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_purchase_preview_text.py tests/test_purchase_preview.py` — 20 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P2 dry-run input validation review; keep suppliers and all purchase execution disabled.

## P3 — reject repeated listings in market snapshots

- Статус: DONE
- Результат: рыночный снимок теперь отклоняет повтор одной пары «источник + ID предложения» (с нормализацией регистра источника), чтобы аналитика доступного количества не считала одну публикацию дважды. Ограничено расчётной моделью; запросов и действий на площадках не было.
- Изменённые файлы: `market_model.py`, `tests/test_market_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_market_model.py tests/test_market_preview.py tests/test_purchase_preview_text.py` — 28 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P3 dry-run safety review; реальные цены остаются без изменений.

## P3 — fail closed for undefined aggressive pricing mode

- Статус: DONE
- Результат: режим `АГРЕССИВНЫЙ` теперь возвращает stop без предлагаемой цены с причиной `режим_не_реализован`; ранее он фактически повторял конкурентный расчёт без отдельного агрессивного правила. Цены и лоты не менялись.
- Изменённые файлы: `pricing_model.py`, `tests/test_pricing_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_model.py tests/test_pricing_preview_command.py` — 17 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P3 контроль границ dry-run; все цены остаются read-only.

## P4 — verify consultant grounding and read-only boundary

- Статус: DONE (аудит; исправление не требовалось)
- Результат: `/ai` формирует только детерминированные рекомендации из переданного system status; рыночные сравнения требуют явной цены и совпадающей валюты, неизвестные order/API состояния остаются UNKNOWN. Нет вызова генеративного API или действия над заказом, ценой и складом в проверенной цепочке.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: статический просмотр `ai_consultant.py`, handler в `bot.py` и соответствующих тестов; отдельный тест не запускался, так как код не менялся.
- Следующая задача: продолжить P2/P5 read-only supplier contract validation; внешние запросы и закупки не выполнять.

## P2 — validate generic supplier adapter output

- Статус: DONE
- Результат: общая read-only обёртка теперь проверяет, что каждый элемент каталога адаптера является `ТоварПоставщика`; некорректный тип возвращает sanitized `ОШИБКА` вместо ложного `УСПЕХ`. Никакие сетевые запросы или закупки не выполнялись.
- Изменённые файлы: `supplier_model.py`, `tests/test_supplier_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_model.py tests/test_supplier_http.py tests/test_supplier_preview.py` — 44 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P2/P5 проверку поведения ошибок read-only адаптеров и безопасного предпросмотра; закупки остаются выключенными.

## P2 — reject missing fields in supplier import preview

- Статус: DONE
- Результат: сопоставление поставщика больше не превращает `None` и другие типы в строковые значения через `str()`; обязательные поля источника, локального маппинга и обе валюты проверяются явно до формирования preview.
- Изменённые файлы: `supplier_preview.py`, `tests/test_supplier_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_preview.py tests/test_supplier_catalog_command.py` — 37 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P2/P5 проверку прочих read-only импортных preview и сохранения границ между каталогом и фактическим складом.

## P2 — verify Telegram supplier preview boundary

- Статус: DONE (аудит текущего handler)
- Результат: `/supplier_catalog` и `/supplier_import_preview` требуют личный чат администратора; внешний catalog GET выполняется только после проверки формы и дубликата локального ID. Импорт-preview требует единственное совпадение внешнего ID и вызывает только renderer; `save_catalog`, склад, закупка и платежи в handler не вызываются. Исправление не потребовалось.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: статический просмотр `bot.py` и изолированных handler tests; `tests/test_supplier_preview.py tests/test_supplier_catalog_command.py` ранее в этой задаче — 37 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P2/P5 проверку read-only catalogue normalization and message bounds.

## P2 — enforce supplier catalog Telegram message limit

- Статус: DONE
- Результат: для каталога, близкого к лимиту, строка с количеством оставшихся позиций теперь учитывается до добавления; если она не помещается, применяется сокращённый маркер и сообщение остаётся в пределах 3500 символов.
- Изменённые файлы: `supplier_preview.py`, `tests/test_supplier_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: граничное воспроизведение до изменения давало 3502 символа; `py -3 -m pytest -q tests/test_supplier_preview.py tests/test_supplier_catalog_command.py` — 38 passed после изменения; `git diff --check` — PASS.
- Следующая задача: продолжить P2 нормализацию supplier catalog identity и проверки границы между импорт-preview и локальным складом.

## P2 — normalize supplier catalog identity before deduplication

- Статус: DONE
- Результат: `ТоварПоставщика` теперь сохраняет очищенные supplier/product IDs and name, canonicalizes currency, and rejects non-string identity fields. `КаталогПоставщика` trims its own name, so lookup, ownership checks and duplicate detection use consistent identifiers.
- Изменённые файлы: `supplier_model.py`, `tests/test_supplier_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_model.py tests/test_supplier_http.py tests/test_supplier_preview.py` — 54 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P2/P5 контроль размерных ограничений и общей валидации read-only supplier results.

## P2 — enforce generic supplier ownership and unique IDs

- Статус: DONE
- Результат: `получить_каталог_безопасно` теперь отклоняет отсутствующую идентичность адаптера, позиции чужого поставщика и повторные product IDs; результат ошибки содержит только тип исключения. Это распространяет целостность каталога за пределы HTTP-адаптера.
- Изменённые файлы: `supplier_model.py`, `tests/test_supplier_model.py`, `CODEX_PROGRESS.md`.
- Проверки: первый тестовый запуск поймал ошибку fixture setup, исправлен только тест; повторный `py -3 -m pytest -q tests/test_supplier_model.py tests/test_supplier_http.py` — 27 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P2/P5 проверки read-only адаптеров, уделить внимание ограничениям объёма ответа до полной загрузки JSON.

## P2/P5 — bound read-only supplier HTTP response size

- Статус: DONE
- Результат: HTTP-каталог запрашивается потоково; тело ограничено 2 MiB как по Content-Length, так и по декодированным chunks, JSON парсится только после проверки, а response закрывается и при ошибке. Ошибка возвращает только тип исключения. Сетевой запрос не запускался.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py tests/test_supplier_model.py tests/test_supplier_catalog_command.py` — 38 passed; `git diff --check` — PASS.
- Следующая задача: продолжить аудит зависимых read-only preview на работу с ограниченным и неполным результатом каталога.

## P2/P5 — cap supplier catalog item count

- Статус: DONE
- Результат: HTTP-адаптер отклоняет каталог более чем из 10,000 записей целиком до нормализации элементов; oversized result возвращает sanitized error с пустым списком и не выглядит частично успешным.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py tests/test_supplier_catalog_command.py tests/test_supplier_model.py` — 39 passed; `git diff --check` — PASS.
- Следующая задача: продолжить ревизию supplier adapter result path и установить, какие P2/P5 проверки ещё дают подтверждённое улучшение.

## P2 — enforce supplier catalog result invariants

- Статус: DONE
- Результат: `РезультатКаталога` теперь валидирует enum-состояние, тип причины и тип элементов, сохраняет товары как tuple, и запрещает частичные товары при `ОШИБКА`. Пустой успешный каталог остаётся допустимым; HTTP adapter errors остаются sanitized.
- Изменённые файлы: `supplier_model.py`, `tests/test_supplier_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_model.py tests/test_supplier_http.py tests/test_supplier_catalog_command.py tests/test_supplier_preview.py` — 69 passed; `git diff --check` — PASS.
- Следующая задача: продолжить audit public supplier adapter return paths and confirm failure status cannot be mistaken for an empty successful catalog.

## P0-01 — close recipient ledger race before Steam POST

- Статус: DONE (локальная синхронизация)
- Результат: повторное чтение reservation/recipient ledger и вызов Steam POST для FunPay выполняются под `funpay_orders_lock`; `/fpreceiver` изменяет тот же ledger под тем же lock. Это устраняет внутрипроцессную гонку между финальной сверкой и началом запроса. Сетевая операция в тесте была замокана; реальный offer не отправлялся.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer or authorization"` — 13 passed, 232 deselected; `git diff --check` — PASS.
- Следующая задача: продолжить P0 audit всех order-to-offer путей и проверить, что тестовые/legacy call sites не обходят recipient authorization.

## P0-01 — serialize recipient recheck with Steam POST

- Статус: DONE (внутрипроцессная race protection)
- Результат: FunPay recipient/reservation ledger перечитывается под `funpay_orders_lock`, и Steam POST начинается до освобождения этого же lock. `/fpreceiver` использует тот же lock, поэтому не может изменить expected ID между финальной сверкой и POST.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "voucher_offer or send_trade_offer or authorization or redemption_guard"` — 16 passed, 230 deselected; `py_compile bot.py funpay_orders.py` — PASS; `git diff --check` — PASS.
- Следующая задача: проверить оставшиеся вызовы Trade Offer и подтвердить, что каждый проходит через общий recipient gate.

## P0 — keep voucher recipient-unverified outcome quarantined

- Статус: DONE
- Результат: PIN delivery теперь отдельно обрабатывает `recipient_unverified`: код не помечается использованным, зарезервированные asset ID сохраняются, Steam cache не списывается, повторное погашение блокируется, клиенту сообщается обратиться к продавцу. `voucher_redemption_block_reason` распознаёт это состояние даже при отсутствующем reservation field.
- Изменённые файлы: `bot.py`, `funpay_orders.py`, `tests/test_pin_delivery.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pin_delivery.py` — 8 passed; recipient/offer/redemption-focused tests — 16 passed, 230 deselected; py_compile и `git diff --check` — PASS. Steam POST был только mock.
- Следующая задача: завершить static audit всех offer-creation call sites; voucher delivery остаётся заблокированной без независимого expected ID.

## P0-01 — guard every direct Steam offer call site

- Статус: DONE
- Результат: AST regression verifies both direct `send_trade_offer` call sites in `bot.py` pass an authorization object; future unguarded call sites fail the focused test.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "every_bot_trade_offer_call"` — 1 passed, 246 deselected; `git diff --check` — PASS.
- Следующая задача: continue P0 audit for all other mechanisms that can invoke Steam offer creation outside `send_trade_offer`.

## P0-01 — audit alternate Steam offer creation mechanisms

- Статус: DONE (static audit)
- Результат: во first-party application code единственный Steam create-offer endpoint `/tradeoffer/new/send` находится в `bot.py::send_trade_offer`; ASF calls are IPC commands for status/2FA, and other POSTs target Steam authentication or FunPay endpoints. Добавлен AST regression для endpoint ownership и для обязательного authorization на обоих direct call sites.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: endpoint search по first-party `.py` коду — только `bot.py`; `py -3 -m pytest -q tests/test_funpay_orders.py -k "trade_offer_send_endpoint_exists_only or every_bot_trade_offer_call"` — 2 passed, 246 deselected; `git diff --check` — PASS.
- Следующая задача: продолжить P0 review lifecycle ledger persistence после locked Steam POST и сверить неопределённые/созданные outcomes.

## P0-02/P0-03 — verify post-POST ledger failure and replay handling

- Статус: DONE (аудит текущей модели)
- Результат: confirmed/unknown offer outcomes are persisted separately; if post-POST ledger save fails, durable pre-POST `sending` record and reservation remain, and replay is blocked. Voucher completion-ledger failure likewise keeps `sending` plus reserved assets; unknown offer result stays quarantined. No order data was touched.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k "post_offer_ledger_write_failure or sending_ledger_write_failure or restart_then_replayed_payment"` — 3 passed, 245 deselected; `tests/test_pin_delivery.py -k "completion_ledger_write_failure or recipient_unverified"` — 2 passed, 6 deselected; `git diff --check` — PASS.
- Следующая задача: continue P0 review of order state restoration after restart, focusing on wrong-recipient review reservations.

## P0-03 — restore voucher recipient-review reservation after restart

- Статус: DONE
- Результат: voucher state `recipient_unverified` теперь входит в состояния, чьи reserved asset IDs фильтруются из доступного Steam cache. При отсутствующем/повреждённом резерве фильтр fail-closed и скрывает весь склад вместо повторного использования актива.
- Изменённые файлы: `funpay_orders.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: filter-reservation regressions — 2 passed, 248 deselected; PIN recipient-review test — 1 passed, 7 deselected; `git diff --check` — PASS. Runtime order/voucher data не читались и не менялись.
- Следующая задача: проверить аналогичное восстановление FunPay `review/wrong_recipient` reservation и отсутствие автоматического освобождения.

## P0-03 — preserve FunPay wrong-recipient review reserve

- Статус: DONE (код уже fail-closed; добавлена точечная регрессия)
- Результат: `review/wrong_recipient` retains its reservation in cache filtering and remains a cold-start blocker. No automatic restore/release path was found; manual returned-resolution verifies the exact reserved assets in Steam before cache restoration.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "wrong_recipient_review_keeps_assets_reserved or cold_start_is_blocked_for_unresolved_orders or filter_reserved_assets_excludes_pending"` — 3 passed, 248 deselected; `git diff --check` — PASS. Real order ledger and Steam inventory were not opened.
- Следующая задача: continue P0 audit of restart recovery and manual resolution boundaries; known AL2A2JLW remains untouched.

## P0-03 — block manual release of ambiguous wrong-recipient review

- Статус: DONE
- Результат: `/fprelease` теперь отказывает для `review/wrong_recipient`, включая legacy-запись без Steam offer ID. Guard оставляет резерв и ledger нетронутыми и направляет администратора к ручной сверке Steam history.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "fprelease_rejects_ambiguous_wrong_recipient or fprelease_rejects_recipient_review or fprelease_allows_admin_release_of_pre_post_recipient_review"` — 3 passed, 249 deselected; `py -3 -m py_compile bot.py` — PASS; `git diff --check` — PASS (показаны только существующие предупреждения CRLF/LF). No order data or Steam operations touched.
- Следующая задача: audit other manual FunPay order resolution commands for release paths that can bypass recipient uncertainty.

## P0-03 — audit manual offer/refund resolution boundaries

- Статус: DONE (audited; no further change required)
- Результат: `/fpofferresolve returned` requires a complete reservation and positive exact asset presence in seller Steam inventory before cache restoration; failure leaves ledger/cache untouched. `/fprefundresolve` is restricted to `refund_review`, requires exact inventory proof, and restore retries are idempotent. `accepted` requires a recorded offer ID, independent expected recipient match, and exact reserved asset count. No additional release bypass found.
- Изменённые файлы: `CODEX_PROGRESS.md` (кроме предшествующего `/fprelease` fix/test: `bot.py`, `tests/test_funpay_orders.py`).
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "fprefundresolve or fpofferresolve_returned or fprelease_rejects_ambiguous_wrong_recipient"` — 8 passed, 244 deselected. Review was code/test-only; live Steam inventory and order data were not accessed.
- Следующая задача: continue the closest safe P1/P2 code-level task; Steam recipient verification and live acceptance remain gated on independent operator confirmation and authorization.

## P2/P3 — bound monetary inputs before catalog and pricing calculations

- Статус: DONE
- Результат: воспроизводилось принятие конечных экстремальных `Decimal` значений, из-за которых `Product.profit`/расчёт себестоимости могли завершиться `decimal.Overflow`. Общий helper ограничивает денежный порядок и масштаб диапазоном ±1000; Product, expense model и pricing model отклоняют значения за границей до сохранения/расчёта.
- Изменённые файлы: `decimal_limits.py`, `product_model.py`, `profit_model.py`, `pricing_model.py`, `tests/test_product_model.py`, `tests/test_profit_model.py`, `tests/test_pricing_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_product_model.py tests/test_product_catalog.py tests/test_catalog_wizard.py tests/test_catalog_wizard_command.py tests/test_profit_model.py tests/test_pricing_model.py tests/test_pricing_preview_command.py` — 76 passed; `py -3 -m py_compile decimal_limits.py product_model.py profit_model.py pricing_model.py` — PASS; `git diff --check` — PASS (только CRLF/LF warnings). Тест охватывает сумму нескольких верхнеграничных значений и процентное изменение на границах диапазона. Реальные цены/лоты и runtime-каталог не менялись.
- Следующая задача: продолжить проверку иных P3 ограничений и dry-run output invariants.

## P3 — compare upper price cap against conservatively rounded floor

- Статус: DONE
- Результат: подтверждена граница взаимодействия price cap с upward-rounded minimum price. Cap на единицу последнего Decimal разряда ниже рассчитанного floor возвращает `остановить` и `цена=None`; cap ровно на уровне floor разрешает только `dry_run`.
- Изменённые файлы: `tests/test_pricing_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_model.py tests/test_profit_model.py tests/test_pricing_preview_command.py` — 38 passed; `git diff --check` — PASS (line-ending warnings only). Никакие реальные цены/лоты не менялись.
- Следующая задача: продолжить P3 тестирование read-only предложений на отсутствие пути применения цены и корректную аварийную остановку.

## P3 — lock pricing DRY RUN against mutation regressions

- Статус: DONE
- Результат: `/pricing_dry_run` source path только строит результат и Telegram-ответ; regression теперь заменяет `save_catalog`, `save_json` и `send_trade_offer` на немедленный fail, так что будущий путь записи/выдачи сломает тест.
- Изменённые файлы: `tests/test_pricing_preview_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_preview_command.py tests/test_pricing_model.py tests/test_profit_model.py` — 38 passed; `git diff --check` — PASS (line-ending warnings only). Бот, Steam и торговые операции не запускались.
- Следующая задача: продолжить P3 проверку ограничений аварийной остановки и preview command authorization.

## P3 — round maximum price change away from zero

- Статус: DONE
- Результат: `abs((new-current)/current*100)` округлялся стандартным ROUND_HALF_EVEN. При изменении 1 к 3 точное значение 33.333… могло округлиться до заданного лимита 33.333…33 и пройти, хотя превышает его. Абсолютный процент теперь округляется вверх в локальном context, знак применяется после; лимит безопасно блокирует как повышение, так и снижение, если истинное изменение превышает cap.
- Изменённые файлы: `pricing_model.py`, `tests/test_pricing_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_model.py tests/test_profit_model.py tests/test_pricing_preview_command.py` — 36 passed; `py -3 -m py_compile pricing_model.py profit_model.py` — PASS.
- Следующая задача: продолжить P3 проверку dry-run правил price floor/caps и отрицательного profit при округлённой предложенной цене.

## P3 — round aggregate costs upward before deriving price floor

- Статус: DONE
- Результат: обычное суммирование в стандартном Decimal context могло отбросить малый расход при сложении с крупной суммой (например, `1e27 + 0.1`). Совокупная себестоимость и числители минимальной цены теперь суммируются с ROUND_CEILING; итог за установленным денежным диапазоном fail-closed отклоняется. Это не занижает floor из-за потери малых расходов.
- Изменённые файлы: `profit_model.py`, `tests/test_profit_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_profit_model.py tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_product_model.py tests/test_product_catalog.py` — 76 passed; `py -3 -m py_compile profit_model.py pricing_model.py` — PASS. Дополнительно проверено, что рассчитанная минимальная цена сохраняет фактическую прибыль не ниже целевой для малых и крупных расходов с комиссией.
- Следующая задача: продолжить P3 review сухого расчёта по комиссии и целевой марже; реальные цены остаются неизменными.

## P3 — round fee and margin denominator downward

- Статус: DONE
- Результат: знаменатель минимальной цены вычислялся обычным ROUND_HALF_EVEN; при высокоточных значениях комиссии/маржи он мог округлиться вверх и уменьшить необходимую цену. Остаток доли после комиссии и маржи теперь округляется вниз, затем положительная цена делится с округлением вверх. Regression сравнивает рассчитанный floor с high-precision фактической прибылью.
- Изменённые файлы: `profit_model.py`, `tests/test_profit_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_profit_model.py tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_product_model.py tests/test_product_catalog.py` — 78 passed; `py -3 -m py_compile decimal_limits.py product_model.py profit_model.py pricing_model.py` — PASS.
- Следующая задача: продолжить review формы прибыли и безопасного округления результата при отрицательном/нулевом profit; цены и лоты не менять.

## P3 — cap monetary input precision to calculation context

- Статус: DONE
- Результат: денежный validator ограничивал только adjusted exponent и принимал коэффициенты длиннее стандартной точности расчётов. Теперь допускается не более `DefaultContext.prec` значащих цифр; Product, costs and pricing share the same bound. Добавлен regression для допустимых границ и rejection excess precision.
- Изменённые файлы: `decimal_limits.py`, `tests/test_decimal_limits.py`, `tests/test_product_model.py`, `tests/test_profit_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_decimal_limits.py tests/test_product_model.py tests/test_product_catalog.py tests/test_profit_model.py tests/test_pricing_model.py tests/test_pricing_preview_command.py` — 83 passed; `py -3 -m py_compile decimal_limits.py product_model.py profit_model.py pricing_model.py` — PASS.
- Следующая задача: продолжить P3 audit отрицательной и нулевой маржи, убедиться, что preview не выдаёт рентабельный статус при неподходящей цене.

## P3 — distinguish loss, break-even, and profit in catalog preview

- Статус: DONE
- Результат: `/pricing_preview` показывал числовую прибыль до комиссий, но не помечал отрицательный результат как убыток и нулевой как безубыточность. Теперь каждая позиция явно подписывается «убыток», «безубыточно» или «прибыль» до комиссий. Negative/zero outcomes are not reported as profitable.
- Изменённые файлы: `bot.py`, `tests/test_pricing_preview_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_preview_command.py tests/test_profit_model.py tests/test_pricing_model.py tests/test_decimal_limits.py` — 49 passed; `py -3 -m py_compile bot.py profit_model.py pricing_model.py decimal_limits.py` — PASS. Isolated preview asserts no catalog save or Steam offer.
- Следующая задача: проверить отрицательную и нулевую прибыль в других read-only financial previews, сохраняя разделение между доходом и фактическим запасом.

## P2/P3 — label negative and zero results in financial preview

- Статус: DONE
- Результат: `/financial_preview` показывал числовую отрицательную сумму под заголовком «Прибыль». Теперь отчёт на основании только подтверждённых явных финансовых записей различает «убыток», «безубыточно» и «прибыль». Отсутствующие данные по-прежнему блокируют расчёт; records, orders, catalog and stock не меняются.
- Изменённые файлы: `financial_preview.py`, `tests/test_financial_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_financial_preview.py tests/test_financial_analytics.py tests/test_sales_analytics.py tests/test_pricing_preview_command.py` — 32 passed; `py -3 -m py_compile financial_preview.py` — PASS.
- Следующая задача: проверить, что финансовый preview в Telegram ограничивает длину ответа и сохраняет read-only доступ.

## P2/P3 — bound financial preview values and Telegram output

- Статус: DONE
- Результат: financial analytics принимала finite суммы вне общего monetary range, а `format(..., "f")` мог сформировать Telegram-ответ длиннее лимита. Теперь сумма за денежным диапазоном делает отчёт неполным/fail-closed; итоговый preview выше 3900 символов заменяется коротким диагностическим ответом. `/financial_preview` остаётся private-admin-only и read-only.
- Изменённые файлы: `financial_analytics.py`, `financial_preview.py`, `tests/test_financial_analytics.py`, `tests/test_financial_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_financial_analytics.py tests/test_financial_preview.py tests/test_sales_analytics.py tests/test_pricing_preview_command.py tests/test_profit_model.py` — 52 passed; `py -3 -m py_compile financial_analytics.py financial_preview.py` — PASS. Тесты используют только in-memory/temporary data.
- Следующая задача: продолжить проверку P2 финансовых/складских отчётов на явное разделение проданных, зарезервированных и доступных остатков.

## P2 — reserved stock count follows persisted reservation

- Статус: DONE
- Результат: `count_reserved_sets` исключал `cancelled` только по статусу, даже когда запись reservation ещё оставалась. При этом `filter_reserved_assets` продолжал исключать те же asset ID, так что складской отчёт занижал число зарезервированных сетов. Счётчик теперь следует наличию reservation; нормально отменённые записи с `reservation=None` не считаются.
- Изменённые файлы: `funpay_orders.py`, `tests/test_stock_adapter_funpay_reservation.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_stock_model.py tests/test_stock_adapter_funpay_reservation.py` — 8 passed; `py -3 -m pytest -q tests/test_funpay_orders.py -k "count_sold_sets or cold_start_is_blocked or wrong_recipient_review_keeps_assets_reserved"` — 4 passed, 248 deselected; `py -3 -m py_compile funpay_orders.py` — PASS.
- Следующая задача: продолжить stock-аудит размерностей доступных сетов и резервов, не используя runtime-кэш и ledger.

## P3 — round minimum profitable price upward

- Статус: DONE
- Результат: минимальная цена с целевой маржой делилась с обычным ROUND_HALF_EVEN; воспроизводимая цена для cost=100 и margin=10% давала фактическую маржу на `1E-26` ниже цели. Расчёт минимальной цены и целевой прибыли теперь округляет вверх в локальном Decimal context и отклоняет результат за денежным диапазоном. Предложенная минимальная цена не занижается округлением.
- Изменённые файлы: `profit_model.py`, `tests/test_profit_model.py`, `tests/test_pricing_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_profit_model.py tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_product_model.py tests/test_product_catalog.py tests/test_catalog_wizard.py tests/test_catalog_wizard_command.py` — 76 passed; `py -3 -m py_compile decimal_limits.py product_model.py profit_model.py pricing_model.py` — PASS; `git diff --check` — PASS (предупреждения только об окончаниях строк).
- Следующая задача: проверить, что все P3 dry-run результаты сохраняют минимум после price caps, max-change checks и аварийной остановки.


## P2 — audit stock report quantity dimensions

- Статус: DONE
- Результат: проверены Steam inventory reports, FunPay panel и generic stock adapter. Полный доступный остаток везде считается в полных сетах (5 distinct card types), тогда как панель FunPay отдельно и явно показывает количество заказов с reservation; эти показатели не суммируются. Общий StockSnapshot оставляет неизвестные sold/reserved quantities как `None`, поэтому total tracked quantity не выдумывается. Подтверждённого смешения сетов, карточек и заказов в отчётах не найдено; production-код не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_stock_model.py tests/test_stock_adapter_funpay_reservation.py tests/test_steam_inventory.py tests/test_sales_analytics.py tests/test_panel_status_commands.py` — 65 passed; `git diff --check` — PASS (предупреждения только об окончаниях строк).
- Следующая задача: продолжить независимый P2 аудит складского резерва и reconciliation; не читать и не менять runtime cache/ledger.

## P2 — audit reservation restoration and cache reconciliation

- Статус: DONE
- Результат: reviewed `filter_reserved_assets`, `restore_reserved_assets`, reserve/consume persistence order, and admin reconciliation call sites. Malformed ledger/cache states fail closed; restoration validates the complete reservation before changing a copy; ambiguous deliveries retain ledger holds; a failed ledger save after restoration still leaves the persisted reservation available to filter restored IDs on subsequent selection. No additional production defect confirmed; runtime cache/ledger were not read or changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "restore_reserved_assets or filter_reserved_assets_fails_closed or consume_reserved_assets or wrong_recipient_review_keeps_assets_reserved or fprelease_keeps_reservation_after_uncertain_delivery_is_refunded or fpofferresolve_returned_requires_exact_assets_in_seller_inventory or fprelease_audit_requires_successful_restore_and_ledger_save or fpofferresolve_returned_retry_after_ledger_save_failure_does_not_duplicate_assets"` — 39 passed, 213 deselected; `git diff --check` — PASS (line-ending warnings only).
- Следующая задача: продолжить P3 audit, проверить price floor и DRY RUN при max-change limits и аварийном стопе; реальные цены/лоты не менять.

## P3 — verify price floor, max-change guard, emergency stop, and DRY RUN boundary

- Статус: DONE
- Результат: checked the complete pure pricing calculation path and Telegram `/pricing_dry_run`. The candidate is raised to the profit floor before lower/upper caps and maximum-change checks; conflicts stop with no price. Emergency stop returns no candidate, and the command has no catalog/ledger/network write path. Existing regression tests explicitly forbid catalog saves, state writes, and Steam offers. No production defect confirmed; no live prices or listings touched.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_model.py tests/test_profit_model.py tests/test_pricing_preview_command.py tests/test_decimal_limits.py` — 49 passed; `py -3 -m py_compile pricing_model.py profit_model.py` — PASS; `git diff --check` — PASS (line-ending warnings only).
- Следующая задача: продолжить P1 audit backup/restore integrity and updater rollback with isolated temporary files only.

## P1 — include shared money validator in updater deployment

- Статус: DONE
- Результат: проверка import closure выявила, что обновление пропускало `decimal_limits.py`, хотя каталог, прибыль и pricing modules импортируют его. Добавлен этот модуль в application deployment manifest; existing manifest test now enforces the dependency closure. Не менялись runtime data, auth, Playerok или торговые действия.
- Изменённые файлы: `update_bot.ps1`, `CODEX_PROGRESS.md`.
- Проверки: до исправления `tests/test_updater_deployment_manifest.py` падал с отсутствующим `decimal_limits.py`; после исправления `py -3 -m pytest -q tests/test_updater_deployment_manifest.py tests/test_telegram_update_handoff.py -k "updater or manifest or rollback or deployment"` — 8 passed, 27 deselected; `pwsh -NoProfile -File tests/test_update_bot_integrity.ps1` — PASS, временные файлы; `git diff --check` — PASS (line-ending warnings only). Updater не запускался.
- Следующая задача: продолжить независимый P1 аудит процесса старта и восстановления watchdog на mock/temp harness.

## P1 — return failure code when updater recovery blocks runner

- Статус: DONE
- Результат: both initial startup and post-update recovery-marker guards suppressed bot launch/restart but returned exit code 0. They now return launcher block code 24 consistently with `start.bat`; tests assert both branches stop before Python launch/restart. No updater or bot was executed.
- Изменённые файлы: `run_bot.ps1`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_telegram_update_handoff.py -k "incomplete_rollback_marker or batch_launcher_blocks or windows_launcher_and_python_polling"` — 3 passed, 28 deselected; `pwsh -NoProfile -File tests/test_update_bot_integrity.ps1` — PASS (parsing and helper tests on temporary paths); `git diff --check` — PASS (line-ending warning only).
- Следующая задача: проверить P4 AI-консультант на безопасную обработку пользовательского ввода и ограничение ответа; без новых API вызовов.

## P4 — audit deterministic consultant input and read-only output

- Статус: DONE
- Результат: `/ai` is admin-private, constructs a fixed local status snapshot, treats orders and external APIs as unknown, escapes HTML output, and has no code path to price/order/stock mutations. The consultant is deterministic rule-based code (no generative API or arbitrary user prompt); its recommendation list is bounded by fixed internal components. No verified FAQ source is present, so no product knowledge was added or invented. No defect confirmed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_ai_consultant.py tests/test_panel_status_commands.py -k "ai or consultant"` — 12 passed, 12 deselected; `py -3 -m py_compile ai_consultant.py system_status.py` — PASS; `git diff --check` — PASS (line-ending warnings only). Steam session validation was mocked in tests; no API call was made.
- Следующая задача: P4 verified FAQ remains blocked until confirmed product details are available; continue with another independent P1/P0-safe check.

## P1 — verify watchdog heartbeat, mutex, restart budget, and recovery gate

- Статус: DONE
- Результат: проверены модель heartbeat, атомарная restart history, stale/missing/corrupt heartbeat, spawn failure accounting, Windows mutex states, recovery-marker pause, read-only watchdog status, и bounded scheduled-task restart. Все сценарии работают fail-closed; дополнительных production-дефектов не обнаружено. Тесты не запускали реальный watchdog, launcher или процесс бота.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_watchdog_runner.py tests/test_watchdog_model.py tests/test_watchdog_history.py tests/test_watchdog_status.py tests/test_win_autostart.py` — 55 passed; `git diff --check` — PASS (предупреждения только об окончаниях строк).
- Следующая задача: продолжить P0 диагностику секретов в сетевых ошибках и Telegram-уведомлениях, только на mocks и sanitized fixtures.

## P0-06 — redact persisted FunPay and Steam session secrets

- Статус: DONE
- Результат: redactor masked environment credentials but did not know persisted Golden Key or `steamLoginSecure` values, so a bare occurrence inside an exception could pass through. Added a thread-safe named secret registry; loading or saving the FunPay config and Steam session refreshes/removes the corresponding registered value, and `RedactingFormatter` removes registered values from message and traceback text. Credential rotation replaces the old registry value. Tests use synthetic strings only.
- Изменённые файлы: `log_redaction.py`, `bot.py`, `tests/test_log_redaction.py`, `tests/test_panel_status_commands.py`, `tests/test_json_state_saving.py`, `CODEX_PROGRESS.md`.
- Проверки: сначала изолированный JSON writer harness упал, потому что извлекал только `save_json` и не включал новый helper; harness обновлён. Затем `py -3 -m pytest -q tests/test_log_redaction.py tests/test_panel_status_commands.py tests/test_json_state_saving.py tests/test_funpay_readonly_commands.py` — 53 passed; `py -3 -m pytest -q tests/test_asf_status_command.py tests/test_steam_offer_service.py tests/test_steam_offer_status.py` — 17 passed; `py -3 -m py_compile log_redaction.py bot.py` — PASS; `git diff --check` — PASS (line-ending warnings only). Реальные файлы секретов, сеть и Steam/FunPay операции не использовались.
- Следующая задача: продолжить P0-06 аудит сообщений ошибок на сетевых путях FunPay/Steam и статусов ASF, используя синтетические исключения и mocks.

## P0-06 — audit network exception messages for FunPay/Steam paths

- Статус: DONE
- Результат: reviewed attachment errors, FunPay chat-send responses, Steam inventory pagination, offer creation, ASF diagnostics, and traceback formatting. Network exception paths expose exception type or fixed internal validation text; Steam pagination messages are fixed strings; upstream offer/chat payload text is not echoed. Registered persisted credentials are removed by the global formatter. No additional leak or production-code defect confirmed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_chat_messages.py -k "attachment or error or upstream"` — 2 passed; `tests/test_steam_inventory.py -k "inventory_refresh or collect_inventory_pages"` — 13 passed; `tests/test_steam_offer_service.py tests/test_log_redaction.py` — 12 passed. All use mocks/synthetic values; no network calls. `git diff --check` — PASS (line-ending warnings only).
- Следующая задача: продолжить P0/P1 безопасные проверки; реальная Steam выдача остаётся заблокированной без независимого подтверждения ожидаемого получателя.

## P2/P0-06 — audit supplier HTTP error boundary

- Статус: DONE
- Результат: supplier GET adapter disables redirects, does not log upstream bodies/URLs/headers, and returns only the exception type; status text displays only the host and whether a token is configured. No credential or URL parameter is rendered. No defect confirmed and no production code changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py -k "error or redirect" tests/test_supplier_catalog_command.py -k "error"` — 3 passed, 22 deselected; `git diff --check` — PASS (line-ending warnings only). All HTTP behavior was mocked.
- Следующая задача: продолжить следующий незавершённый P0/P1 пункт; P0-01 real-send acceptance remains blocked until the expected Steam Account ID has an independent trusted source.

## P0-01 — reject invalid Steam trade URL partner representations before POST

- Статус: DONE (format validation)
- Результат: pre-send comparison normalized both Account ID and SteamID64, but URL construction unconditionally added the SteamID64 base to `partner`. A numeric SteamID64 supplied in the URL could therefore pass normalization and be double-converted before POST. `send_trade_offer` now accepts only ASCII decimal Account IDs in `1..2^32-1`, with at most 10 digits, before session access; SteamID64, zero, Unicode digits, out-of-range and oversized IDs are rejected. Independent expected-recipient verification remains required. No offer was sent.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_rejects_non_account_id_partner_before_session_or_network or send_trade_offer_wrong_expected_recipient_is_rejected_before_network or send_trade_offer_without_independent_expected_recipient_is_blocked_before_network or send_trade_offer_rechecks_order_authorization_immediately_before_post or send_trade_offer_holds_funpay_lock_across_final_check_and_post"` — 9 passed, 248 deselected; `py -3 -m py_compile bot.py` — PASS; `git diff --check` — PASS. Tests assert invalid partners cause neither session access nor POST.
- Следующая задача: продолжить P0-02 повторную обработку и неопределённый результат доставки; реальная выдача остаётся запрещена.

## P0-02 — quarantine replayed payment with changed quantity

- Статус: DONE
- Результат: повторный FunPay payment с тем же order number, но отличающимся/некорректным количеством больше не переиспользует запись и не переназначает chat. Заказ переводится на ручную проверку только если отправка ещё не началась; уже существующая причина проверки сохраняется, а состояния sending/uncertain/post-send не демотируются. Ввод покупателя блокируется при `payment_terms_mismatch`, резерв остаётся неизменным. Изменения только в коде и тестах; runtime orders не читались и не изменялись.
- Изменённые файлы: `funpay_orders.py`, `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "payment_registration_is_idempotent or payment_replay_with_different_set_total or payment_terms_mismatch or replayed_trade_url_never_sends_second_offer or concurrent_funpay_buyer_input_creates_only_one_steam_call or restart_then_replayed_payment"` — 14 passed, 246 deselected; `py -3 -m py_compile funpay_orders.py bot.py` — PASS; `git diff --check -- funpay_orders.py bot.py tests/test_funpay_orders.py` — PASS.
- Следующая задача: проверить, что повторное событие FunPay не меняет цену/набор товара заказа после начала отправки.

## P0-02 — compare replayed payment product and quantity fields

- Статус: DONE
- Результат: обнаружено, что одинаковый `sets_total` мог скрыть изменение комбинации SKU и количества (например, один товар на пять сетов против пяти товаров на один сет). Повторное уведомление теперь требует совпадения сохранённых `sets_per_item`, `quantity` и `sets_total`; несоответствие переводит только ещё не отправленный заказ в ручную проверку и не меняет исходные поля, чат или резерв. Неопределённые и уже начатые отправки остаются в прежнем состоянии.
- Изменённые файлы: `funpay_orders.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "payment_registration_is_idempotent or payment_replay_with_different_set_total or payment_replay_with_same_total_but_different_product_quantity or payment_terms_mismatch or rebind_only_unfulfilled or replayed_trade_url_never_sends_second_offer or concurrent_funpay_buyer_input_creates_only_one_steam_call or restart_then_replayed_payment"` — 15 passed, 246 deselected; `py -3 -m py_compile funpay_orders.py bot.py` — PASS; `git diff --check -- funpay_orders.py bot.py tests/test_funpay_orders.py CODEX_PROGRESS.md` — PASS.
- Следующая задача: продолжить P0-аудит повторных/изменённых входящих сообщений при неопределённом результате Steam Offer.

## P0-02 — preserve chat binding for orders under manual review

- Статус: DONE
- Результат: повторная запись платежа могла перепривязать незавершённый `review` заказ к другому чату, даже при `manual_review_reason=wrong_recipient`. Перепривязка теперь разрешена только при отсутствии причины ручной проверки и флага несоответствия платежа. Это не снимает ручную блокировку и не меняет существующую привязку.
- Изменённые файлы: `funpay_orders.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "register_payment_rebinds_only_unfulfilled or register_payment_does_not_rebind or payment_registration_is_idempotent or payment_replay_with_different_set_total or payment_replay_with_same_total_but_different_product_quantity or payment_terms_mismatch or rebind_only_unfulfilled or replayed_trade_url_never_sends_second_offer or concurrent_funpay_buyer_input_creates_only_one_steam_call or restart_then_replayed_payment"` — 18 passed, 244 deselected; `py -3 -m py_compile funpay_orders.py bot.py` — PASS; `git diff --check -- funpay_orders.py bot.py tests/test_funpay_orders.py CODEX_PROGRESS.md` — PASS.
- Следующая задача: продолжить проверку P0 повторных событий и неопределённых результатов доставки.

## P0-03 — bind completion and refund events to the order chat

- Статус: DONE
- Результат: completion/refund handlers previously resolved a ledger record only by order number and ignored the event chat ID. A misrouted or wrong-chat system notification could therefore consume a reservation as sold or restore it as refunded. Both handlers now require a present `node_id` matching the event chat before changing the order, cache, refund dedupe map, or reservation; mismatches are audited and blocked. Tests verify no save/cache mutation on mismatches and retain valid same-chat flows.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "funpay_completion_requires_matching_pre_send_recipient_evidence or funpay_completion_closes_order_only_with_persisted_pre_send_recipient_evidence or funpay_completion_keeps_reservation_when_cache_consumption_fails or funpay_completion_from_different_chat_cannot_consume_reservation or funpay_refund_from_different_chat_cannot_restore_reserved_assets or reserve_then_refund_restores_reserved_assets or restart_then_replayed_payment_and_refund_keep_uncertain_reservation or refund_save_failure_keeps_persistent_reservation or funpay_late_steam_result_preserves_refund_review or refund_during_risk_check_prevents_steam_post_and_preserves_refund"` — 15 passed, 249 deselected; `py -3 -m py_compile bot.py` — PASS; `git diff --check -- bot.py tests/test_funpay_orders.py CODEX_PROGRESS.md` — PASS.
- Следующая задача: продолжить P0 проверку контекста и идентичности на обработчиках FunPay событий.
- Дополнение: обработчик событий теперь отправляет администратору уведомление при блокировке completion/refund из несовпадающего чата; сообщение содержит только номер заказа и результат (состояние/склад не изменены), без trade URL или данных покупателя. Повторный целевой прогон: 15 passed; `py_compile bot.py` и `git diff --check` — PASS.
- Дополнительная проверка восстановления оплаты/резерва: `py -3 -m pytest -q tests/test_funpay_orders.py -k "reservation_write_failure_never_exposes_assets_for_reuse or payment_replay_recovers_reservation_write_failure_without_reusing_asset or replayed_payment_reuses_order_and_reserves_once or restart_then_replayed_payment_and_refund_keep_uncertain_reservation or funpay_completion_from_different_chat_cannot_consume_reservation or funpay_refund_from_different_chat_cannot_restore_reserved_assets"` — 8 passed, 256 deselected. Сбой на этапе ledger/cache остаётся fail-closed; автоматический повтор резервирует только ещё не зарезервированный заказ, существующий резерв не списывается повторно.

## P1 — serialize concurrent updater deployments

- Статус: DONE
- Результат: updater не сериализовал ручной запуск и scheduled/update запуск между recovery-marker check, созданием timestamped backup, deployment и rollback. Добавлен named Windows mutex на весь updater run. Второй процесс завершится без deployment и без попытки перезапустить бота во время чужого обновления; abandoned mutex может быть безопасно принят следующим запуском. Runtime-data backup этим механизмом не затрагивается.
- Изменённые файлы: `update_bot.ps1`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: целевые updater/rollback проверки `tests/test_telegram_update_handoff.py` — 3 passed, 29 deselected; `tests/test_update_bot_integrity.ps1` — PASS на временных каталогах; PowerShell parser — PASS; `git diff --check` — PASS. Реальный updater и deployment не запускались.
- Следующая задача: продолжить P1 безопасный backup/restore аудит; runtime `CARDBOT_DATA_DIR` backup отсутствует и требует отдельного проектирования ключа восстановления.

## P1 — runtime-data backup feasibility review

- Статус: BLOCKED
- Результат: подтвердил по текущему коду и документации, что updater сохраняет только deployment files, а `CARDBOT_DATA_DIR` содержит ledgers, склад и авторизационные данные. В проекте нет переносимого recovery-key механизма; Windows DPAPI/credential helpers привязаны к локальному пользователю и не подтверждают восстановление при потере/переносе профиля. Не создавал backup и не читал runtime-файлы, чтобы не выпускать непереносимую или незащищённую копию с ложной гарантией восстановления.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: сопоставлены `runtime_paths.py`, updater manifest и `README.md`/`docs/ARCHITECTURE.md`/`docs/LAUNCH_READINESS_CHECKLIST.md`; runtime data не читались.
- Следующая задача: продолжить доступные read-only проверки P2/P3; резерв runtime-данных требует отдельного подтверждённого recovery-key и destination contract.

## P1 — updater handoff suite after serialization change

- Статус: DONE
- Результат: после добавления updater mutex целиком повторён связанный handoff набор.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_telegram_update_handoff.py` — 32 passed; `tests/test_update_bot_integrity.ps1` на временных каталогах — PASS; PowerShell parser — PASS.
- Следующая задача: P2/P3 read-only проверки по дорожной карте.

## P3 — normalize observed competitor source and seller during filtering

- Статус: DONE
- Результат: explicit allowlist/exclusion inputs were trimmed and case-folded, but observed offer source/seller were only case-folded, allowing whitespace-padded identifiers to bypass those explicit filters. Comparison now trims both observed fields before case-insensitive matching. Read-only market preview/pricing proposal only; no price or listing mutations.
- Изменённые файлы: `market_model.py`, `tests/test_market_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_market_model.py tests/test_market_preview.py` — 20 passed; `git diff --check` — PASS.
- Следующая задача: продолжить P2/P3 read-only аудит финансового preview и автоматических закупок/ценовых mutation boundaries.

## P2/P3 — bound financial preview input size and record count

- Статус: DONE
- Результат: financial preview loaded an entire JSON file and aggregated an unbounded number of rows. Loader now performs a bounded read of at most 2 MiB + 1 byte, rejects oversize files before parsing, rejects malformed UTF-8, and caps parsed/direct preview input at 10,000 records. Errors fail closed; preview remains read-only.
- Изменённые файлы: `financial_preview.py`, `tests/test_financial_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_financial_preview.py tests/test_financial_analytics.py` — 17 passed; `py -3 -m py_compile financial_preview.py` — PASS; `git diff --check` — PASS. No runtime financial records were read or changed.
- Следующая задача: продолжить P2/P3 аудит read-only previews и mutation boundaries.

## P2 — cap read-only stock status output

- Статус: DONE
- Результат: `/stock_status` ограничивал число catalog entries, но итог мог превысить Telegram message limit из-за длинных Steam game details, product names или threshold values. Добавлен общий лимит 3,500 символов для всех ответных веток; oversize summary заменяется фиксированным безопасным сообщением без частичного HTML. Никаких складских изменений/закупок команда не выполняет.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py -k "stock_status"` — 9 passed, 12 deselected; `py -3 -m py_compile bot.py` — PASS; `git diff --check` — PASS.
- Следующая задача: продолжить P2/P3 read-only audit границ складских и финансовых previews.

## P2 — validate supplier candidate name type

- Статус: DONE
- Результат: malformed non-string supplier names previously raised `AttributeError` during model validation. The candidate now rejects non-string/blank names with the same explicit `ValueError` validation path; existing local changes in the module were preserved.
- Изменённые файлы: `supplier_model.py`, `tests/test_supplier_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_model.py` — 17 passed; `py -3 -m py_compile supplier_model.py tests/test_supplier_model.py` — PASS; `git diff --check` — pending.
- Следующая задача: audit generic stock threshold and replenishment previews for bounded, fail-closed input handling.

## P2 — cap replenishment preview message size

- Статус: DONE
- Результат: one oversized product name could make `/replenishment_preview` exceed Telegram's message limit. The renderer now returns a fixed safe diagnostic when the complete preview exceeds 3,500 characters; no partial HTML is sent and no stock/order action is performed.
- Изменённые файлы: `replenishment_preview.py`, `tests/test_replenishment_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_replenishment_preview.py tests/test_replenishment_model.py tests/test_stock_thresholds.py` — 15 passed; `py -3 -m py_compile replenishment_preview.py tests/test_replenishment_preview.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 read-only аудит каталога и импортных preview границ.

## P2 — bound supplier comparison preview inputs and output

- Статус: DONE
- Результат: supplier comparison previously read an unbounded JSON file, accepted unlimited rows for an O(n²) comparison, and could produce a Telegram message over the platform limit. Loading now caps input at 1 MiB and 100 candidates; the direct builder enforces the row cap and replaces oversized rendered output with a fixed diagnostic.
- Изменённые файлы: `supplier_preview.py`, `tests/test_supplier_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_preview.py tests/test_supplier_model.py` — 49 passed; `py -3 -m py_compile supplier_preview.py tests/test_supplier_preview.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 read-only аудит каталога и импортных preview границ.

- Уточнение проверок для двух предыдущих задач P2: `git diff --check` завершился с кодом 0; сообщения только о нормализации CRLF/LF при будущих операциях Git.

## P2 — reject padded product identifiers

- Статус: DONE
- Результат: stock thresholds are keyed by trimmed product IDs, while catalog preview previously used the untrimmed model value; a padded ID could therefore silently miss its configured thresholds and coexist with its canonical spelling. Product construction now rejects surrounding whitespace on `product_id` rather than rewriting persisted identifiers.
- Изменённые файлы: `product_model.py`, `tests/test_product_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_product_model.py tests/test_product_catalog.py tests/test_stock_thresholds.py tests/test_replenishment_preview.py` — 49 passed; `py -3 -m py_compile product_model.py tests/test_product_model.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 audit, проверяя только каталог и preview paths; не менять существующие runtime order/stock data.

## P2 — cap admin catalog response size

- Статус: DONE
- Результат: `/catalog` limited rows to 20 but accepted unbounded product names/categories, so one entry could exceed Telegram's message limit. The handler now returns a fixed diagnostic above 3,500 characters rather than sending an oversized response.
- Изменённые файлы: `bot.py`, `tests/test_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_command.py` — 12 passed; `py -3 -m py_compile bot.py tests/test_catalog_command.py` — PASS; `git diff --check` — pending.
- Следующая задача: проверить публичные карточки товара и каталог магазина на тот же лимит сообщений.

## P2 — cap public storefront preview messages

- Статус: DONE
- Результат: product detail, `/shop` listings, and no-results search could echo unbounded catalog fields into a Telegram response. All storefront render paths now replace output above 3,500 characters with a fixed safe diagnostic.
- Изменённые файлы: `storefront_preview.py`, `tests/test_storefront_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_storefront_preview.py tests/test_catalog_command.py tests/test_catalog_wizard_command.py` — 21 passed; `py -3 -m py_compile storefront_preview.py tests/test_storefront_preview.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 read-only аудит по каталогу/остаткам; не читать и не изменять runtime order/stock data.

## P2 — cap stock threshold status response

- Статус: DONE
- Результат: `/stock_thresholds` rendered every configured product without a message-length guard. It now substitutes a fixed diagnostic when the complete read-only list exceeds 3,500 characters.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py -k 'stock_thresholds_command or stock_status'` — 10 passed, 12 deselected; `py -3 -m py_compile bot.py tests/test_panel_status_commands.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 read-only проверку границ конфигурации порогов без чтения production data.

## P2 — bound stock threshold status output

- Статус: DONE
- Результат: `/stock_thresholds` could exceed Telegram's message limit when many explicit entries were configured. The read-only handler now substitutes a fixed diagnostic over 3,500 characters.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py -k 'stock_thresholds_command or stock_status'` — 10 passed, 12 deselected; `py -3 -m py_compile bot.py tests/test_panel_status_commands.py` — PASS; `git diff --check` — PASS.
- Следующая задача: проверить согласованность идентификаторов товаров и ключей порогов.

## P2 — reject padded stock threshold identifiers

- Статус: DONE
- Результат: threshold setters trimmed IDs while resolution and persisted config could accept padded keys, silently disconnecting entries from canonical product IDs. Resolver/set/remove now reject surrounding whitespace; saving a config with a padded product key fails before writing.
- Изменённые файлы: `stock_thresholds.py`, `tests/test_stock_thresholds.py`, `tests/test_stock_threshold_file.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_stock_thresholds.py tests/test_stock_threshold_file.py` — 9 passed; `py -3 -m pytest -q tests/test_stock_threshold_file.py tests/test_stock_thresholds.py tests/test_stock_threshold_mutations.py` — 15 passed; `py -3 -m py_compile stock_thresholds.py tests/test_stock_thresholds.py tests/test_stock_threshold_file.py` — PASS; `git diff --check` — PASS.
- Следующая задача: ограничить размер stock threshold config на чтении и сохранении.

## P2 — bound stock threshold config size

- Статус: DONE
- Результат: stock threshold config was read fully into memory and could be saved larger than the supported read path. Loading now reads at most 1 MiB + 1 byte and rejects oversize input; saving serializes and checks the same 1 MiB limit before creating/replacing the target file.
- Изменённые файлы: `stock_thresholds.py`, `tests/test_stock_threshold_file.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_stock_threshold_file.py tests/test_stock_thresholds.py tests/test_stock_threshold_mutations.py` — 15 passed; `py -3 -m py_compile stock_thresholds.py tests/test_stock_threshold_file.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 read-only аудит по складу/каталогу; не читать и не менять runtime orders/cache.

## P2 — clarify low stock threshold warning

- Статус: DONE
- Результат: stock status warns when local quantity is less than or equal to the configured minimum, but the label said only "below minimum". The label now accurately says the minimum was reached or crossed; trigger condition is unchanged. The warning is currently shown in the requested stock status view; a separate background notification mechanism remains unimplemented.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py -k 'stock_status_includes_universal_catalog_quantity_and_thresholds or stock_status_warns_when_local_quantity_is_at_minimum or stock_thresholds_command_caps_large_read_only_list'` — 3 passed, 19 deselected; `py -3 -m py_compile bot.py tests/test_panel_status_commands.py` — PASS; `git diff --check` — pending.
- Следующая задача: изучить безопасные варианты low-stock alerts и их антиспам/дедупликацию без добавления фоновой отправки без проверки.

## P2 — correct minimum-stock warning wording and verify set sizes

- Статус: DONE
- Результат: stock status warns at `quantity <= minimum`; the message now accurately states that the minimum threshold is reached or lower. Read-only tests also confirm payment registration computes one- and five-set quantities, rejects replayed order terms that differ, and rejects unsupported set sizes without enabling any delivery operation. The background worker sends FunPay traffic every 15 seconds; background low-stock messaging remains a separate design task requiring deduplication and failure semantics, so no worker side effects were added.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py -k 'stock_status_includes_universal_catalog_quantity_and_thresholds or stock_status_warns_when_local_quantity_is_at_minimum or stock_thresholds_command_caps_large_read_only_list'` — 3 passed, 19 deselected; `py -3 -m pytest -q tests/test_funpay_orders.py -k 'payment_registration or payment_replay_with_different_set_total or payment_replay_with_same_total'` — 14 passed, 250 deselected; `py -3 -m py_compile bot.py tests/test_panel_status_commands.py` — PASS; `git diff --check` — PASS.
- Следующая задача: оценить безопасную архитектуру low-stock notification deduplication without starting the bot or sending messages.

## P2 — add deduplicated low-local-stock notifications

- Статус: DONE
- Результат: added a pure alert planner and integrated a five-minute check into the existing background worker. It alerts the configured admin once per product/minimum-threshold low-stock episode; recovery above minimum clears that episode, and changing the threshold starts a new one. State is atomically persisted before Telegram send (at-most-once semantics), so an uncertain send is not retried and cannot spam; `/stock_status` remains the manual recovery/verification view. Messages explicitly say they use local catalog quantity, do not confirm external stock, and do not trigger replenishment. Added runtime path to ignore rules and tracked-runtime denylist. No bot or messages were run during implementation.
- Изменённые файлы: `low_stock_alerts.py`, `bot.py`, `admin_help.py`, `.gitignore`, `scripts/verify_no_tracked_runtime_files.py`, `tests/test_low_stock_alerts.py`, `tests/test_admin_help.py`, `tests/test_runtime_file_policy.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_low_stock_alerts.py tests/test_runtime_file_policy.py tests/test_admin_help.py` — 18 passed; `py -3 -m pytest -q tests/test_low_stock_alerts.py tests/test_panel_status_commands.py tests/test_runtime_file_policy.py tests/test_admin_help.py` — 40 passed; `py -3 -m py_compile low_stock_alerts.py bot.py admin_help.py tests/test_low_stock_alerts.py tests/test_admin_help.py scripts/verify_no_tracked_runtime_files.py` — PASS; `py -3 scripts/verify_no_tracked_runtime_files.py` — PASS; `git check-ignore --no-index -q stock_alert_state.json` — PASS; `git diff --check` — pending.
- Ограничение: Telegram Bot API не даёт idempotency key для `sendMessage`; состояние намеренно фиксируется до отправки, поэтому timeout может привести к пропуску уведомления, но не к автоматическому дублю. Отправка ошибок не логирует исключение/URL/секреты.
- Следующая задача: продолжить P2 аудит каталога/остатков; low-stock notifications работают по локальному каталогу и не равны подтверждению внешнего склада.

- Уточнение предыдущей записи: фоновый low-stock alert теперь реализован описанным выше способом; прежняя формулировка «не реализован» относится к состоянию до этой задачи.

## P2 — bound universal product catalog file size

- Статус: DONE
- Результат: catalog loading previously read the complete JSON file, while saving had no size ceiling. Both paths now use an 8 MiB cap; oversized loads fail before parsing and oversized saves fail before creating/replacing the destination, keeping self-written files loadable under the same contract.
- Изменённые файлы: `product_catalog.py`, `tests/test_product_catalog.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_product_catalog.py tests/test_catalog_command.py tests/test_catalog_wizard.py tests/test_catalog_wizard_command.py tests/test_storefront_preview.py` — 47 passed; `py -3 -m py_compile product_catalog.py tests/test_product_catalog.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 audit on catalog/stock consistency; runtime product catalog was not read or changed.

## P2 — bound local catalog audit log

- Статус: DONE
- Результат: JSONL catalog audit retained 5,000 events but read the entire file and did not bound the final retained output by bytes. Both loading and append now read at most 40 MiB + 1 byte; oversized input is rejected, and append checks the post-retention UTF-8 size before atomic replacement, preserving the existing history on rejection.
- Изменённые файлы: `catalog_audit.py`, `tests/test_catalog_audit.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_audit.py tests/test_catalog_audit_command.py tests/test_catalog_command.py` — 23 passed; `py -3 -m py_compile catalog_audit.py tests/test_catalog_audit.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 аудит каталога/остатков на корректность связей и восстановление; production audit/catalog files не читать.

## P2 — bound and preserve catalog JSONL audit integrity

- Статус: DONE
- Результат: catalog audit loading/appending now reads at most 40 MiB + 1 byte and checks the retained UTF-8 output before atomic replacement. JSONL parsing now splits only on the actual `\n` delimiter, preserving valid U+2028/U+2029 characters inside JSON strings instead of treating them as record separators. Rejected oversized inputs leave existing history untouched.
- Изменённые файлы: `catalog_audit.py`, `tests/test_catalog_audit.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_audit.py tests/test_catalog_audit_command.py tests/test_catalog_command.py` — 24 passed; `py -3 -m py_compile catalog_audit.py tests/test_catalog_audit.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 проверку каталога и stock reconciliation; не читать runtime catalog/audit files.

## P2 — serialize catalog mutation audit writes

- Статус: DONE
- Результат: local `telebot.TeleBot` is threaded by default (`threaded=True`, two worker threads). Catalog mutations previously released `catalog_lock` before audit append, and concurrent JSONL read-modify-replace calls could lose records or reorder them against the corresponding catalog writes. All six mutation flows now append their audit event before releasing `catalog_lock`; the audit module also serializes all in-process append transactions with a dedicated lock.
- Изменённые файлы: `bot.py`, `catalog_audit.py`, `tests/test_catalog_audit.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_audit.py tests/test_catalog_quantity.py tests/test_catalog_price.py tests/test_catalog_remove.py tests/test_catalog_wizard_command.py tests/test_catalog_command.py` — 36 passed; `py -3 -m py_compile bot.py catalog_audit.py tests/test_catalog_audit.py` — PASS; concurrent append regression confirms all 40 events survive; `git diff --check` — pending.
- Следующая задача: продолжить P2 audit по связи каталога, предупреждений и складских остатков.

## P2 — bound low-stock alert dedupe state

- Статус: DONE
- Результат: low-stock dedupe state previously used the generic unbounded JSON loader and had no limit on the state generated from catalog product IDs. Added a bounded 8 MiB loader; missing state starts empty, malformed/oversized state fails closed, and planned state is size-checked before atomic persistence. Alert delivery still persists the dedupe episode before sending and never retries an uncertain send.
- Изменённые файлы: `low_stock_alerts.py`, `bot.py`, `tests/test_low_stock_alerts.py`, `CODEX_PROGRESS.md`.
- Проверки: combined focused suite `tests/test_low_stock_alerts.py`, runtime file policy, admin help, catalog audit and catalog mutation tests — 57 passed; `py -3 -m py_compile ...` — PASS; runtime denylist verifier — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 аудит согласованности catalog IDs, threshold entries and alert reset behavior; no runtime data read.

## P2 — prevent concurrent catalog audit loss

- Статус: DONE
- Результат: installed TeleBot configuration is threaded by default with two worker threads. Catalog mutation handlers previously released `catalog_lock` before appending the corresponding audit record, allowing simultaneous mutations/audit read-modify-replace operations to lose or reorder history. All six mutation flows now append before releasing `catalog_lock`; `catalog_audit` also serializes in-process appends. The concurrency test preserved all 40 submitted events.
- Изменённые файлы: `bot.py`, `catalog_audit.py`, `tests/test_catalog_audit.py`, `CODEX_PROGRESS.md`.
- Проверки: six focused catalog/audit test modules — 36 passed; `py -3 -m py_compile bot.py catalog_audit.py tests/test_catalog_audit.py` — PASS; `git diff --check` — pending.
- Следующая задача: continue P2 catalog/stock reconciliation audit.

## P2 — mark orphaned stock thresholds

- Статус: DONE
- Результат: catalog removal intentionally retains separate threshold settings, but `/stock_thresholds` rendered orphaned entries like active product thresholds. The read-only command now checks catalog IDs and labels missing-product entries as not applied, preserving settings for a possible re-add without implying that they currently affect stock.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py tests/test_low_stock_alerts.py tests/test_stock_thresholds.py tests/test_stock_threshold_file.py` — 50 passed; `py -3 -m py_compile bot.py tests/test_panel_status_commands.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 catalog/stock consistency audit; runtime catalog and threshold data were not read or changed.

## P2 — verify low-stock alert reset on catalog removal/re-add

- Статус: DONE
- Результат: added a regression test for the alert lifecycle: a product absent from a catalog snapshot clears its active dedupe episode, and re-adding it below minimum produces a fresh alert. Threshold entries remain preserved and are labeled inactive when their product is missing.
- Изменённые файлы: `tests/test_low_stock_alerts.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_low_stock_alerts.py tests/test_panel_status_commands.py tests/test_stock_thresholds.py tests/test_stock_threshold_file.py` — 51 passed; `py -3 -m py_compile low_stock_alerts.py tests/test_low_stock_alerts.py bot.py tests/test_panel_status_commands.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 audit of product/stock linkage; production catalog, threshold, and alert-state files were not read.

## P2 — show available, reserved, and completed FunPay stock dimensions

- Статус: DONE
- Результат: stock status displayed only Steam sets remaining after reservation filtering, while existing ledger helpers already tracked reserved and completed FunPay set counts. The read-only dashboard now labels and displays available Steam sets, active reserved FunPay sets, and historically completed FunPay sets separately. It loads one fail-closed ledger snapshot and reuses it for reservation filtering; no order, cache, inventory, or marketplace data is changed.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py tests/test_stock_adapter_funpay_reservation.py tests/test_funpay_orders.py -k 'stock_status or count_reserved_sets or count_sold_sets'` — 14 passed, 277 deselected; `py -3 -m py_compile bot.py tests/test_panel_status_commands.py` — PASS; `git diff --check` — pending.
- Следующая задача: продолжить P2 audit remaining stock/catelog dimensions; production ledger/cache files were not read.

## P2 — FunPay stock counts when Steam cache is missing
- Статус: DONE
- Результат: read-only stock status previously omitted ledger reservation and completed-set counts when the Steam cache was absent. It now displays those counts from the fail-closed FunPay ledger, and reports them blocked if the ledger cannot be read safely.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py tests/test_stock_adapter_funpay_reservation.py tests/test_funpay_orders.py -k 'stock_status or count_reserved_sets or count_sold_sets'` — 15 passed, 277 deselected; `py -3 -m py_compile bot.py tests/test_panel_status_commands.py` — PASS; `git diff --check -- bot.py tests/test_panel_status_commands.py CODEX_PROGRESS.md` — PASS (CRLF normalization warning only).
- Следующая задача: проверить связь локального каталога и доступного Steam-склада без чтения production-данных.

## P2 — catalog/inventory linkage and supplier HTTP adapter audit
- Статус: DONE
- Результат: проверены код и изолированные тесты. Steam inventory counts и локальное quantity каталога явно разделены; явный resolver не угадывает отсутствующие mappings и запрещает неоднозначные mappings. Read-only supplier HTTP adapter ограничивает ответ (2 MiB) и число товаров (10,000), запрещает redirects, требует HTTPS, закрывает response, отклоняет duplicate IDs целиком и отдаёт только класс ошибки. Подтверждённых дефектов не найдено; production-код не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: анализ существующих `tests/test_stock_model.py`, `tests/test_stock_adapter_funpay_reservation.py`, `tests/test_product_identity.py`, `tests/test_supplier_http.py`; кодовые тесты ранее запускались отдельными задачами, в рамках данного аудита повторно не запускались.
- Следующая задача: продолжить P2 review catalog import preview и ограничений отображаемых данных.

## P2 — supplier import preview safety audit
- Статус: DONE
- Результат: read-only preview verifies private admin access, complete explicit mapping, non-existing local product ID before supplier request, unique external item, matching currency, and leaves local stock at zero rather than copying supplier availability. Tests prohibit catalog save. No confirmed defect; production code unchanged.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_catalog_command.py tests/test_supplier_preview.py -k 'supplier_import_preview or supplier_catalog_preview'` — 14 passed, 27 deselected; `git diff --check -- bot.py tests/test_supplier_catalog_command.py tests/test_supplier_preview.py CODEX_PROGRESS.md` — PASS (CRLF normalization warning only).
- Следующая задача: продолжить P2 audit stock warning/low-stock boundary behavior using isolated tests.

## P2 — verify product, FunPay lot, and inventory linkage
- Статус: BLOCKED
- Результат: code inspection confirmed the local catalog has no production link to FunPay lots/orders. `product_identity_from_config` is referenced only by its module and unit tests; FunPay payment registration records chat `node_id`, buyer/text, and set quantity without a product ID or trusted lot mapping. No authoritative mapping source was found in the reviewed code. Did not infer identity from titles or change delivery behavior.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only inspection of `bot.py` payment registration, `product_identity.py`, and repository call sites; no production-data files read.
- Необходимое действие для снятия блокировки: определить и предоставить/настроить доверенный явный FunPay lot ID → local product ID mapping source.
- Следующая задача: continue independent P2 stock/threshold checks.

## P2 — low-stock boundary and threshold regression checks
- Статус: DONE
- Результат: existing implementation alerts at or below minimum, deduplicates until recovery, starts a new episode on a changed minimum, and validates threshold configuration fail-closed; no defect found.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_low_stock_alerts.py tests/test_stock_thresholds.py tests/test_stock_threshold_file.py` — 28 passed.
- Следующая задача: continue P2 audit of stock and catalog behavior using code and isolated tests.

## P2 — verify 1-set and 5-set FunPay order quantities
- Статус: DONE
- Результат: parser handles one- and five-set labels and bounded quantities; payment registration validates supported set size/quantity, derives consistent totals, and quarantines conflicting replays; reservation helpers account for set totals. No defect found.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_order_parser.py tests/test_funpay_orders.py tests/test_stock_adapter_funpay_reservation.py -k 'set or quantity or payment_registration or payment_replay or count_reserved_sets'` — 88 passed, 186 deselected; `git diff --check -- CODEX_PROGRESS.md` — PASS.
- Следующая задача: continue P2 stock/catalog audit; product-to-FunPay-lot mapping remains BLOCKED pending an authoritative mapping source.

## P2 — reservation, consumption, and no-reuse audit
- Статус: DONE
- Результат: reviewed asset selection, duplicate detection, consumed-ID tombstones, reserve restoration/consumption, fail-closed cold start, and uncertain-delivery retention. Initial focused run exposed two malformed local test fixtures: missing matching FunPay `node_id` (refund intentionally blocks) and nonnumeric placeholder Steam asset ID. Corrected only those test fixtures; production behavior was unchanged.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: initial run — 94 passed, 2 failed due to fixture errors; rerun of the two tests — 2 passed; focused suite `py -3 -m pytest -q tests/test_steam_inventory.py tests/test_funpay_orders.py -k 'reservation or consum or asset or cold_start or completion_keeps_reservation or different_chat or uncertain_reservation or all_or_nothing'` — 96 passed, 195 deselected; `py -3 -m py_compile tests/test_funpay_orders.py tests/test_steam_inventory.py` — PASS; `git diff --check -- tests/test_funpay_orders.py tests/test_steam_inventory.py bot.py CODEX_PROGRESS.md` — PASS (CRLF warning only).
- Следующая задача: continue P2 stock/catalog review; lot-to-product mapping remains BLOCKED pending an authoritative explicit source.

## P2 — catalog quantity and threshold mutation consistency
- Статус: DONE
- Результат: verified add/update/remove/local quantity handlers and threshold commands. Quantity changes update only the catalog; thresholds are keyed by exact stable product_id. Removing a product leaves its threshold entry intact but `/stock_thresholds` labels it inactive while the product ID is absent; re-adding the same ID intentionally reactivates that entry. No confirmed defect; no production code changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_quantity.py tests/test_catalog_command.py tests/test_catalog_remove.py tests/test_stock_threshold_mutations.py tests/test_stock_threshold_file.py tests/test_stock_thresholds.py` — 34 passed; `git diff --check -- bot.py product_catalog.py stock_thresholds.py tests/test_catalog_quantity.py tests/test_stock_threshold_mutations.py tests/test_stock_threshold_file.py CODEX_PROGRESS.md` — PASS (CRLF warning only).
- Следующая задача: continue P2 audit of product and inventory availability reporting; lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 safety — reject non-finite inventory timestamps and expose FunPay cache freshness
- Статус: DONE
- Результат: found and fixed a real freshness-guard bypass: NaN timestamps passed age comparisons and could be treated as fresh. `inventory_cache_freshness_error` now rejects NaN/infinite timestamps and non-finite/overflowing clock values. FunPay admin dashboard now shows whether cache freshness is confirmed, stale, missing, or unavailable because inventory structure is invalid; set count remains a separate informational value.
- Изменённые файлы: `funpay_orders.py`, `bot.py`, `tests/test_funpay_orders.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: freshness guard — 7 passed; picker regressions — 11 passed; FunPay dashboard fresh/stale/missing/corrupt cases — 6 passed; `tests/test_sales_analytics.py` — 12 passed; `py -3 -m py_compile funpay_orders.py bot.py tests/test_funpay_orders.py tests/test_funpay_readonly_commands.py` — PASS; `git diff --check -- funpay_orders.py bot.py tests/test_funpay_orders.py tests/test_funpay_readonly_commands.py CODEX_PROGRESS.md` — PASS (CRLF warning only).
- Следующая задача: continue P2 stock/inventory audit; FunPay lot-to-product mapping remains BLOCKED pending a trusted explicit source.

## P2 — stock status must not turn corrupt inventory into zero
- Статус: DONE
- Результат: found that `filter_reserved_assets` intentionally converts malformed cache projections to an empty fail-closed projection. `/stock_status` previously filtered before validating individual asset IDs, which could display a real corruption/duplicate-ID error as `0` available sets. It now validates raw cache through `count_available_sets` before filtering; added a duplicate-ID regression. Delivery remains fail-closed.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py` — 26 passed; `py -3 -m pytest -q tests/test_funpay_orders.py -k 'filter_reserved_assets or collect_consumed_asset_ids'` — 37 passed, 233 deselected; `py -3 -m py_compile bot.py tests/test_panel_status_commands.py` — PASS; `git diff --check -- bot.py tests/test_panel_status_commands.py funpay_orders.py tests/test_funpay_orders.py tests/test_funpay_readonly_commands.py CODEX_PROGRESS.md` — PASS (CRLF warnings only).
- Следующая задача: apply the same raw-cache validation audit to other status paths; lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 — automation status validates raw stock before reservation filtering
- Статус: DONE
- Результат: applied the raw-cache integrity check to `/automation_status`. The reservation projection deliberately fails closed to an empty cache on malformed inventory; the status command now validates the source first, so duplicate/corrupt assets trigger the existing pause/error path instead of appearing as a normal zero balance. Added an isolated regression asserting filtering is not invoked on corrupt input.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py` — 27 passed; `py -3 -m pytest -q tests/test_automation_status.py tests/test_automation_pause.py` — 11 passed; `py -3 -m py_compile bot.py tests/test_panel_status_commands.py` — PASS; `git diff --check -- bot.py tests/test_panel_status_commands.py CODEX_PROGRESS.md` — PASS (CRLF warning only).
- Следующая задача: continue P2 audit of remaining stock reporting paths; lot-to-product mapping remains BLOCKED pending a trusted explicit source.

## P2 — validate raw cache in FunPay diagnostic risk preview and preflight
- Статус: DONE
- Результат: found two `/fpdiag` availability paths that filtered a corrupt cache before validating it, allowing duplicate/invalid asset IDs to appear as zero stock. Added `_count_available_sets_after_reservation_filter`, which validates the raw cache before the fail-closed reservation projection. Risk preview now passes unknown stock (`None`) on invalid data, and preflight marks the stock check failed rather than reporting a numeric count.
- Изменённые файлы: `bot.py`, `tests/test_sales_analytics.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_sales_analytics.py` — 14 passed; `py -3 -m pytest -q tests/test_funpay_risk.py` — 9 passed; `py -3 -m pytest -q tests/test_panel_status_commands.py` — 27 passed; `py -3 -m py_compile bot.py tests/test_sales_analytics.py` — PASS; `git diff --check -- bot.py tests/test_sales_analytics.py tests/test_panel_status_commands.py CODEX_PROGRESS.md` — PASS (CRLF warnings only).
- Следующая задача: continue P2 audit of any remaining inventory-to-status paths; lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 — validate raw Steam inventory before diagnostic projection and delivery selection
- Статус: DONE
- Результат: centralized validate-before-filter counting for `/fpdiag` risk preview and preflight; corrupt raw inventory now yields unknown stock in the preview and a failed integrity check in preflight. The core picker also validates the raw cache before reservation filtering, returning an explicit corruption error before any selection/projection instead of reporting a normal empty cache.
- Изменённые файлы: `bot.py`, `tests/test_sales_analytics.py`, `tests/test_steam_inventory.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_steam_inventory.py` — 27 passed; `tests/test_sales_analytics.py` — 14 passed; `tests/test_funpay_readonly_commands.py` — 30 passed; `tests/test_funpay_risk.py` — 9 passed; `tests/test_panel_status_commands.py` — 27 passed; `py -3 -m py_compile bot.py tests/test_steam_inventory.py tests/test_sales_analytics.py` — PASS; `git diff --check -- bot.py tests/test_steam_inventory.py tests/test_sales_analytics.py tests/test_panel_status_commands.py CODEX_PROGRESS.md` — PASS (CRLF warnings only).
- Следующая задача: continue P2 audit of remaining stock consumers; lot-to-product mapping remains BLOCKED pending an authoritative explicit source.

## P2 — expose cache freshness in stock status and audit remaining cache consumers
- Статус: DONE
- Результат: `/stock_status` now labels cache freshness independently from the computed set count and shows the shared stale/missing-time warning. Audited remaining direct consumers: delivery picker validates raw inventory before filtering; snapshot input is validated by the Steam paginator; reservation restore/consume reject malformed reservation structures; reporting paths validate integrity before projection. No additional confirmed defect in those reviewed paths.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py` — 28 passed; `py -3 -m pytest -q tests/test_steam_inventory.py` — 27 passed; `py -3 -m pytest -q tests/test_sales_analytics.py` — 14 passed; `py -3 -m py_compile bot.py tests/test_panel_status_commands.py` — PASS; `git diff --check -- bot.py tests/test_panel_status_commands.py CODEX_PROGRESS.md` — PASS (CRLF warning only); pure in-memory filter check preserved all five valid assets.
- Следующая задача: continue P2 stock/catalog audit; FunPay lot-to-product mapping remains BLOCKED pending an authoritative explicit source.

## P2 — cache/ledger reservation transaction failure audit
- Статус: DONE
- Результат: verified all production reservation call sites pass the ledger snapshot; reservation ledger is persisted before cache projection. Cache-write failures keep the durable reservation, ledger-write failures stop before cache mutation, payment replay resumes safely, and refund/restore failure preserves reservation or consumed tombstones. No confirmed defect; no production code changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k 'reservation_write_failure or payment_replay_recovers_reservation_write_failure or cache_consumption_fails or refund_save_failure or cold_start or consumed_asset_tombstones or returned_retry_after_ledger_save_failure'` — 18 passed, 252 deselected; `git diff --check -- bot.py funpay_orders.py tests/test_funpay_orders.py tests/test_steam_inventory.py CODEX_PROGRESS.md` — PASS (CRLF warning only).
- Следующая задача: continue P2 review of supplier replenishment preview arithmetic and currency/target bounds; no purchases or imports.

## P2 — replenishment preview reports omitted configured products
- Статус: DONE
- Результат: found that preview silently inspected only the first 30 catalog items and could claim there were no configured thresholds when the only configured product was later in the catalog. It now counts configured products beyond the display limit and explicitly reports omitted configured entries; no orders, purchases, imports, or stock writes were added.
- Изменённые файлы: `replenishment_preview.py`, `tests/test_replenishment_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_replenishment_preview.py tests/test_replenishment_model.py` — 11 passed; `py -3 -m pytest -q tests/test_preview_commands.py -k replenishment` — 3 passed, 3 deselected; `py -3 -m py_compile replenishment_preview.py tests/test_replenishment_preview.py` — PASS; `git diff --check -- replenishment_preview.py tests/test_replenishment_preview.py CODEX_PROGRESS.md` — PASS (CRLF warnings only).
- Следующая задача: continue P2 supplier cost/currency and stock preview checks; lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 — reject invalid supplier comparison quantities
- Статус: DONE
- Результат: прямые вызовы `сравнить_поставщиков` теперь отклоняют bool, дробное, нулевое и отрицательное количество до любых расчётов; регрессионные случаи добавлены. Предпросмотр и поставщики остаются read-only.
- Изменённые файлы: `supplier_model.py`, `tests/test_supplier_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_model.py tests/test_supplier_preview.py` — 53 passed; `git diff --check -- supplier_model.py tests/test_supplier_model.py supplier_preview.py tests/test_supplier_preview.py` — PASS (показаны только предупреждения Git о CRLF).
- Следующая задача: P2 review of supplier cost and currency boundaries; lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 — enforce shared monetary bounds in supplier comparison
- Статус: DONE
- Результат: supplier unit prices and calculated total costs/profits now use the shared monetary range limits; out-of-range calculations fail closed. Added direct model regression tests. The first test run exposed an undersized test fixture (candidate stock was below requested quantity); fixture corrected, production behavior unchanged by that test correction.
- Изменённые файлы: `supplier_model.py`, `tests/test_supplier_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_model.py tests/test_supplier_preview.py` — 55 passed; `git diff --check -- supplier_model.py tests/test_supplier_model.py supplier_preview.py tests/test_supplier_preview.py` — PASS (CRLF warnings only).
- Следующая задача: inspect remaining P2 read-only supplier import preview boundaries; FunPay lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 — read-only supplier import preview audit
- Статус: DONE
- Результат: verified that import preview requires an explicit local product mapping, matching supplier/sale currency, valid local Product prices and fields, non-negative integer supplier availability, escaped output and a bounded message. It initializes local quantity to zero and states that nothing was imported or changed. No defect found; production code unchanged.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_model.py tests/test_supplier_preview.py` — 55 passed; this includes supplier catalog and import-preview tests. `git diff --check -- supplier_model.py tests/test_supplier_model.py CODEX_PROGRESS.md` — PASS (CRLF warnings only).
- Следующая задача: continue P2 catalog/stock safety review; FunPay lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 — block inaccurate FunPay reservation totals in stock status
- Статус: DONE
- Результат: `count_reserved_sets` no longer silently omits a present but malformed reservation or invalid/missing `sets_total`; it raises and the stock status reports the FunPay reservation summary as blocked instead of displaying a false zero. Added unit and `/stock_status` regression coverage for the missing-Steam-cache path.
- Изменённые файлы: `funpay_orders.py`, `tests/test_stock_adapter_funpay_reservation.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_stock_adapter_funpay_reservation.py tests/test_panel_status_commands.py tests/test_funpay_orders.py -k 'count_reserved or stock_status or reservation'` — 58 passed, 248 deselected; the first run had one assertion capitalization mismatch, corrected in the test, then passed. `git diff --check` — PASS (CRLF warnings only).
- Следующая задача: continue P2 verification of reservation and inventory consistency across stock status paths; FunPay lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 — fail closed on malformed completed-sale totals
- Статус: DONE
- Результат: `count_sold_sets` now rejects completed ledger records with missing, non-integer, bool, zero, or negative `sets_total` instead of silently undercounting historical sales. The missing-cache `/stock_status` warning now accurately blocks the full FunPay accounting summary (reserved and sold). Non-terminal order states remain excluded from sold totals.
- Изменённые файлы: `funpay_orders.py`, `bot.py`, `tests/test_funpay_orders.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py tests/test_stock_adapter_funpay_reservation.py tests/test_panel_status_commands.py -k 'count_reserved or count_sold_sets or stock_status'` — 28 passed, 284 deselected; `git diff --check` — PASS (CRLF warnings only).
- Следующая задача: continue P2 reservation/stock consistency review across cached and cache-missing status paths; lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 — validate asset allocation before stock summary filtering
- Статус: DONE
- Результат: `count_reserved_sets` now validates each reservation's non-empty numeric unique `asset_ids`, the ledger's consumed ID list, and disallows an asset allocated to multiple reservations or both consumed and reserved. This runs before cache filtering, so malformed reservations cannot be silently projected as a real zero stock figure. Malformed completed-sale totals also fail closed, and the status warning covers both cache and FunPay-ledger corruption.
- Изменённые файлы: `funpay_orders.py`, `bot.py`, `tests/test_stock_adapter_funpay_reservation.py`, `tests/test_panel_status_commands.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_stock_adapter_funpay_reservation.py tests/test_panel_status_commands.py tests/test_funpay_orders.py -k 'count_reserved or count_sold_sets or stock_status or filter_reserved_assets'` — 67 passed, 250 deselected; `git diff --check` — PASS (CRLF warnings only).
- Следующая задача: continue P2 inventory consistency review of consumed asset IDs and ledger recovery; FunPay lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 — verify consumed-asset recovery across restart and ledger archive
- Статус: DONE
- Результат: verified that completed orders retain consumed asset tombstones, reservation filtering excludes those IDs after a fresh inventory snapshot, and `/fpcoldstart` copies tombstones to the top-level ledger before clearing order records. Corrupt tombstones prevent archive/clear. No production change was needed in this verification step.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py tests/test_steam_inventory.py -k 'fpcoldstart_backup_preserves_consumed_asset_tombstones or fpcoldstart_refuses_to_drop_malformed_consumed_asset_tombstones or filter_reserved_assets_applies_ledger_level_tombstones_after_cold_start or filter_reserved_assets_preserves_recipient_unverified_voucher_across_restart or stock_cache_projection_keeps_ledger_level_consumed_asset_ids'` — 5 passed, 297 deselected; `git diff --check` — PASS (CRLF warnings only).
- Следующая задача: continue P2 stock/catalog consistency review; FunPay lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 — verify picker excludes archived per-order tombstones
- Статус: DONE
- Результат: confirmed the new-reservation picker loads ledger-level tombstones and legacy per-order consumed IDs before selecting from a refreshed cache; it selects only an unconsumed complete set. This complements the archive/reload regression coverage already recorded above. No code change was needed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py tests/test_steam_inventory.py -k 'fpcoldstart_backup_preserves_consumed_asset_tombstones or fpcoldstart_refuses_to_drop_malformed_consumed_asset_tombstones or filter_reserved_assets_applies_ledger_level_tombstones_after_cold_start or filter_reserved_assets_preserves_recipient_unverified_voucher_across_restart or stock_cache_projection_keeps_ledger_level_consumed_asset_ids or new_reservation_picker_honors_legacy_per_order_tombstones'` — 6 passed, 296 deselected; `git diff --check` — PASS (CRLF warnings only).
- Следующая задача: continue P2 stock/catalog audit; FunPay lot-to-product mapping remains BLOCKED pending an authoritative source.

## P2 — validate storefront preview inputs
- Статус: DONE
- Результат: storefront selection/rendering now rejects bool, fractional and non-positive limits with ValueError, and rejects non-string queries explicitly rather than leaking TypeError/AttributeError. Public catalog data and sales flows are unchanged.
- Изменённые файлы: `storefront_preview.py`, `tests/test_storefront_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_storefront_preview.py` — 14 passed; `git diff --check -- storefront_preview.py tests/test_storefront_preview.py` — PASS. Initial test collection required adding the test module's missing `pytest` import; rerun passed.
- Следующая задача: continue P2 catalog/stock review; authoritative FunPay lot-to-product mapping remains unavailable.

## P2 — validate storefront preview inputs
- Статус: DONE
- Результат: public storefront helpers now reject bool/fractional/non-positive item limits and non-string queries explicitly, instead of accepting bool as 1 or leaking slice/strip exceptions. Local catalog data and sales flows are not modified.
- Изменённые файлы: `storefront_preview.py`, `tests/test_storefront_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_storefront_preview.py` — 14 passed; `git diff --check -- storefront_preview.py tests/test_storefront_preview.py CODEX_PROGRESS.md` — PASS.
- Следующая задача: continue P2/P5 work where independent safe implementation remains; FunPay lot mapping lacks an authoritative source, and portable encrypted runtime backup lacks a recovery-key contract.

## P5 — include low-stock alert dependency in updater manifest
- Статус: DONE
- Результат: strengthened the manifest regression to derive runtime data filenames from `bot.py` and reject them from deploy/rollback lists. The import-closure test then exposed an omitted local dependency: `bot.py` imports `low_stock_alerts.py`, which was absent from `$ApplicationFiles`. Added it to the manifest; updater was not run.
- Изменённые файлы: `update_bot.ps1`, `tests/test_updater_deployment_manifest.py`, `CODEX_PROGRESS.md`.
- Проверки: initial `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` failed on the newly detected missing dependency; after the manifest fix, same suite — 4 passed. `git diff --check -- update_bot.ps1 tests/test_updater_deployment_manifest.py` — PASS.
- Следующая задача: continue P5 updater manifest verification against all application import dependencies and runtime data exclusions; no live update/rollback operation.

## P5 — verify secondary Windows installer references
- Статус: DONE
- Результат: inspected Windows installer/launcher references: autostart requires `start.bat` and `watchdog_runner.py`, while setup requires `requirements.txt`; all are present in the deployment file set. No additional manifest gap found.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 4 passed; `git diff --check -- update_bot.ps1 tests/test_updater_deployment_manifest.py` — PASS. Updater and installers were not executed.
- Следующая задача: continue P5/P2 work where code-only safe progress remains; runtime backup still lacks a portable recovery-key contract and lot mapping lacks an authoritative source.

## P5 — validate updater manifest paths before deployment
- Статус: DONE
- Результат: updater manifest regression now also rejects duplicate (case-insensitive) entries, absolute/traversal paths, and any listed file missing from the local repository. This complements import-closure and runtime-data exclusion checks; no updater operation was executed.
- Изменённые файлы: `tests/test_updater_deployment_manifest.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 5 passed; `git diff --check -- tests/test_updater_deployment_manifest.py update_bot.ps1` — PASS.
- Следующая задача: continue safe P5 updater/deployment verification; runtime-data backup and FunPay lot mapping remain blocked on missing key/source contracts.

## P5 — verify updater PowerShell syntax and local rollback helpers
- Статус: DONE
- Результат: parsed the current updater and launcher and exercised integrity, backup, rollback, and revision-marker helpers against generated temporary directories. The test cleans only its own uniquely named temp directory; no installed files, runtime data, network, or updater operation were used.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `pwsh -NoProfile -File tests/test_update_bot_integrity.ps1` — PASS (`Updater local integrity, backup, rollback, and marker tests passed.`).
- Следующая задача: continue code-only P5/P2 work; portable runtime backup still requires a recovery-key contract and FunPay lot mapping needs an authoritative source.

## P0/P1 — regression-test FunPay auto-delivery default
- Статус: DONE
- Результат: added isolated coverage that missing, string, numeric, and false config values cannot enable FunPay auto-delivery; only explicit boolean `True` is reported as enabled. The policy function reads config once and does not mutate it. No config or runtime data was read or changed.
- Изменённые файлы: `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py` — 35 passed; `git diff --check -- tests/test_funpay_readonly_commands.py bot.py` — PASS (CRLF warning only).
- Следующая задача: continue independent P0 readiness checks; production acceptance of expected recipient still requires operator-supplied independent identity.

## P0-01 — reverify direct offer creation boundaries
- Статус: DONE (код); independent production recipient evidence remains operator-supplied
- Результат: current call-site search shows one Steam offer POST endpoint in `bot.py`, reached through `send_trade_offer`; FunPay rechecks recipient/reservation under lock immediately before POST. Voucher/PIN calls without an independently supplied expected recipient return `recipient_unverified` before session/network. No bypass or alternate first-party offer endpoint found.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k 'every_bot_trade_offer_call or trade_offer_send_endpoint_exists_only or voucher_offer_without_independent_expected_recipient or send_trade_offer_without_independent_expected_recipient or send_trade_offer_wrong_expected_recipient or send_trade_offer_holds_funpay_lock'` — 6 passed, 269 deselected; `git diff --check` — PASS (CRLF warning only). No Steam API was called.
- Следующая задача: continue independent P0/P1 verification; real recipient acceptance requires an operator's independently verified Steam Account ID.

## P0-01 — handle expected-recipient ledger write failure
- Статус: DONE
- Результат: `/fpreceiver` now catches a failed atomic ledger save, logs only the exception type, tells the admin verification was not saved, and returns before audit-success logging or success notification. Persistent ledger/reservation remains unchanged; no Steam call is reachable from this command.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k 'fpreceiver'` — 12 passed, 264 deselected; `py -3 -m py_compile bot.py tests/test_funpay_orders.py` — PASS; `git diff --check -- bot.py tests/test_funpay_orders.py` — PASS.
- Следующая задача: continue independent P0 reliability checks; real recipient acceptance still depends on an operator's identity verification.

## P0-02/P0-03 — cover failed persistence during interrupted delivery recovery
- Статус: DONE
- Результат: added an isolated regression proving that when startup recovery cannot persist `sending` → `delivery_uncertain`, the durable `sending` record remains quarantined, reservation and expected recipient remain intact, no successful recovery audit is emitted, and admin notification explicitly reports unconfirmed persistence/manual Steam history review. No production behavior or order data changed.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k 'restart_then_replayed_payment_and_refund_keep_uncertain_reservation or interrupted_funpay_recovery_write_failure_keeps_retry_quarantined'` — 2 passed, 275 deselected; `git diff --check -- tests/test_funpay_orders.py` — PASS.
- Следующая задача: continue independent P0/P1 reliability checks; production recipient acceptance remains blocked on independent identity evidence.

## P0-02/P0-04 — verify concurrent payment replay reserves stock once
- Статус: DONE
- Результат: added a two-thread regression using the real FunPay payment registration function and an isolated in-memory ledger. The ledger lock serializes duplicate payment events; exactly one order and one reservation are persisted, and only one reserve call occurs. No real stock or order was accessed.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k 'concurrent_funpay_payment_events_create_one_reservation or replayed_payment_reuses_order_and_reserves_once'` — 2 passed, 276 deselected; `git diff --check -- tests/test_funpay_orders.py CODEX_PROGRESS.md` — PASS.
- Следующая задача: continue independent P0/P1 reliability checks; recipient acceptance still requires independently verified operator identity evidence.

## P1 — cover Windows runner single-instance mutex
- Статус: DONE
- Результат: added regression coverage that verifies the launcher acquires its named mutex before environment checks/Python launch, treats an abandoned mutex as acquired, skips a duplicate launch, and releases/disposes the mutex in `finally`. No bot process was started.
- Изменённые файлы: `tests/test_win_autostart.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_win_autostart.py -k bot_runner_mutex_gates_start_and_is_released_in_finally` — 1 passed, 23 deselected; `pwsh -NoProfile -File tests/test_update_bot_integrity.ps1` — PASS (temporary local helpers only); `git diff --check -- tests/test_win_autostart.py CODEX_PROGRESS.md` — PASS.
- Следующая задача: inspect whether `start.bat` can invoke the updater concurrently before reaching the protected bot runner.

## P0-06 — cover ambiguous Steam request timeout
- Статус: DONE
- Результат: added an isolated test for a Steam POST request exception after authorization. It verifies the outcome is `unknown`, the function issues exactly one POST attempt, returns no offer ID, and does not expose exception text that may contain credentials. No Steam API was called.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k 'send_trade_offer_request_timeout_is_uncertain_without_retry_or_secret_leak or send_trade_offer_rate_limit_is_uncertain or send_trade_offer_without_offer_id_and_without_error_is_uncertain'` — 3 passed, 276 deselected; `git diff --check -- tests/test_funpay_orders.py CODEX_PROGRESS.md` — PASS.
- Следующая задача: continue independent P0/P1 reliability checks; production acceptance remains blocked on independent recipient identity and manual Steam history reconciliation.

## P0 — rerun focused FunPay order, ledger, and PIN regressions
- Статус: DONE
- Результат: the focused suite initially exposed two incomplete AST-test fixtures: the accepted-offer refund fixture omitted the required `node_id`, and the PIN delivery fixture omitted the extracted production helper `count_available_sets`. Updated only those test fixtures; no production behavior changed. The complete focused suite then passed.
- Изменённые файлы: `tests/test_funpay_orders.py`, `tests/test_pin_delivery.py`, `CODEX_PROGRESS.md`.
- Проверки: first targeted run found the two fixture errors; after correction, `py -3 -m pytest -q tests/test_funpay_orders.py tests/test_funpay_ledger_fail_closed.py tests/test_pin_delivery.py` — 297 passed; `git diff --check -- tests/test_funpay_orders.py tests/test_pin_delivery.py CODEX_PROGRESS.md` — PASS.
- Следующая задача: continue P1 recovery/watchdog checks without launching the bot or contacting external services.

## P1 — reverify watchdog heartbeat and bounded recovery
- Статус: DONE
- Результат: current watchdog implementation fails closed on missing/corrupt heartbeat, updater recovery marker, held/unknown bot mutex, and exhausted restart budget; failed process creation rolls back its recorded attempt. Existing isolated tests cover these boundaries, so no production change was necessary.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_watchdog_model.py tests/test_watchdog_history.py tests/test_watchdog_runner.py` — 35 passed. No bot process or external service was started.
- Следующая задача: continue safe review of backup/runtime state recovery.

## P1 — verify atomic JSON state writes and runtime-file exclusion
- Статус: DONE
- Результат: existing state writer uses same-directory temp files, flush/fsync, and atomic replace; failure-injection coverage confirms replace/serialization errors preserve the previous file and clean temporary files. Runtime path denylist/ignore checks cover bot data paths. No project state files were read or modified.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_json_state_saving.py tests/test_json_state_loading.py tests/test_runtime_file_policy.py` — 6 passed; `scripts/verify_no_tracked_runtime_files.py` — PASS (output was reduced to status only); `git diff --check -- CODEX_PROGRESS.md` — PASS.
- Следующая задача: continue independent safe P1/P2 checks; production recipient acceptance remains blocked on authoritative identity evidence.

## P2 — verify supplier catalog adapter remains read-only
- Статус: DONE
- Результат: reviewed the adapter and admin status path: network access is limited to HTTPS GET with redirects disabled, bounded streamed responses/items, closed responses, and error-type-only diagnostics. No purchase/write methods exist; status output is HTML-escaped. Tests inject local response objects/functions, so no supplier endpoint was contacted.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py tests/test_supplier_catalog_command.py` — 25 passed; `git diff --check -- CODEX_PROGRESS.md` — PASS.
- Следующая задача: continue P4 AI consultant safety review; no order or financial actions may be exposed.

## P4 — verify AI consultant remains advisory-only
- Статус: DONE
- Результат: reviewed the consultant module and `/ai` handler. Recommendations are deterministic from supplied snapshots; no AI API, order mutation, price mutation, purchase, or delivery call exists. The command is restricted to the configured private admin and HTML-escapes recommendation text.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_ai_consultant.py` — 6 passed; `git diff --check -- CODEX_PROGRESS.md` — PASS.
- Следующая задача: review pricing calculation/DRY RUN boundaries without changing marketplace prices.

## P3 — verify pricing preview has no live price mutation path
- Статус: DONE
- Результат: calculation model returns `dry_run` or a stop decision and has no marketplace write operation. Pricing and market preview handlers are covered as read-only; tests use local inputs and do not change actual listings or catalog prices.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_market_preview.py tests/test_market_preview_command.py` — 39 passed; `git diff --check -- CODEX_PROGRESS.md` — PASS.
- Следующая задача: continue safe review of local-only P2/P5 readiness; no real price or lot change is authorized.

## P1/P5 — prevent FunPay ledger archives from Git tracking
- Статус: DONE
- Результат: `/fpcoldstart` creates timestamped ledger archives beside the runtime ledger, but those archive names were absent from `.gitignore` and the tracked-runtime verifier. Added an ignore glob and a forbidden filename prefix, with a regression test. No archive or order data was opened, created, or modified.
- Изменённые файлы: `.gitignore`, `scripts/verify_no_tracked_runtime_files.py`, `tests/test_runtime_file_policy.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_runtime_file_policy.py` — 3 passed; `git check-ignore --no-index -q funpay_orders.json.backup_20261129_120000_000001.json` — PASS; `git diff --check` по изменённым файлам — PASS.
- Следующая задача: continue safe P2/P5 deployment and data-protection review; no live backup, archive, or ledger clear operation.

## P0-06 — redact Steam trade-link access tokens from diagnostics
- Статус: DONE
- Результат: the existing root logging formatter redacted Telegram and registered runtime credentials but left Steam trade-link `token` values visible if an exception included the URL. Added host/path-scoped URL token masking while preserving the partner ID for diagnosis, with message and traceback regressions. No real trade URL or session was used.
- Изменённые файлы: `log_redaction.py`, `tests/test_log_redaction.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_log_redaction.py` — 7 passed; `git diff --check -- log_redaction.py tests/test_log_redaction.py CODEX_PROGRESS.md` — PASS (CRLF normalization warning only).
- Следующая задача: continue P0 diagnostics review for credentials or buyer links exposed through Telegram errors/logging.

## P0-07 — bound FunPay recent-orders Telegram panel
- Статус: DONE
- Результат: the recent-orders callback escaped untrusted ledger fields but had no message-size bound; a synthetic ledger rendered to 11,852 characters. The callback now checks the final HTML-rendered line length, stops before exceeding a 3,400-character budget, and appends a concise omission marker when it fits. Malformed set counts are rendered as `?` instead of causing integer-conversion failure. No order data or Telegram API was used.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py` — 32 passed; `git diff --check -- bot.py tests/test_panel_status_commands.py CODEX_PROGRESS.md` — PASS (CRLF normalization warning only).
- Следующая задача: continue P0/P1 diagnostics review; real recipient acceptance remains gated on independent identity and manual Steam history evidence.

## P0 — combined regression run after logging and panel hardening
- Статус: DONE
- Результат: reran the connected order/recovery, fail-closed ledger, PIN delivery, admin panel, log redaction, and FunPay chat suites after the latest production changes. All passed; no bot or external operation was started.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py tests/test_funpay_ledger_fail_closed.py tests/test_pin_delivery.py tests/test_panel_status_commands.py tests/test_log_redaction.py tests/test_funpay_chat_messages.py` — 340 passed; `git diff --check` — PASS.
- Следующая задача: continue remaining safe deployment/data integrity review; live acceptance still requires independent recipient proof.

## P5 — verify current deployment manifest and rollback safeguards
- Статус: DONE
- Результат: reviewed updater backup/rollback control flow. Deployment files are copied and SHA-verified before replacement; missing backup files are reported without overwriting the installed file, and incomplete rollback keeps automatic restart suppressed via recovery marker. Current import closure and manifest paths pass. No network, update, rollback, or runtime data operation was performed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 5 passed; `git diff --check -- CODEX_PROGRESS.md` — PASS.
- Следующая задача: continue independent safe deployment/data-integrity work; runtime backup still needs an approved recovery-key contract, and real acceptance remains gated on independent Steam recipient evidence.

## P2 — reverify set-unit stock counts and fail-closed cache status
- Статус: DONE
- Результат: reviewed reservation accounting in set units, full-set inventory counting, and cache freshness handling for both absent and present cache paths. Existing ledger validation rejects duplicate/corrupt asset allocation before stock status can report availability; cached paths validate source cache before subtracting reservations. No runtime cache or order data was opened.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_stock_adapter_funpay_reservation.py tests/test_stock_thresholds.py tests/test_panel_status_commands.py -k "count_reserved_sets or stock_adapter or stock_status or threshold"` — 35 passed, 14 deselected.
- Следующая задача: continue safe P2/P5 review; FunPay lot-to-product mapping still lacks an authoritative source, and live acceptance remains separately gated.

## P2 — verify local catalog, audit, and supplier import previews
- Статус: DONE
- Результат: reviewed current local catalog persistence and supplier import preview paths; they remain bounded/read-only until a separate local catalog command is invoked, and no supplier purchase or marketplace mutation is exposed by the preview functions. Test suite found no confirmed defect; no production changes were needed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_product_catalog.py tests/test_catalog_audit.py tests/test_supplier_preview.py tests/test_supplier_model.py` — 87 passed. All tests use temporary local data or pure models; no external supplier was contacted.
- Следующая задача: continue safe P2/P5 review; authoritative FunPay lot mapping and runtime backup key contract remain unavailable.

## P2/P3 — verify admin-only local catalog and pricing commands
- Статус: DONE
- Результат: confirmed local catalog add/update/quantity and pricing preview handlers require the configured private admin, reject invalid input, and do not invoke Steam offers or write runtime order ledgers in these paths. Test doubles isolate all persistence and messaging; no real catalog or price data was changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_command.py tests/test_catalog_wizard_command.py tests/test_pricing_preview_command.py` — 23 passed.
- Следующая задача: continue remaining safe deployment/data-integrity checks; actual FunPay mapping, Steam recipient evidence, and portable runtime-backup recovery key remain external prerequisites.

## P5 — detect literal dynamic imports in updater dependency closure
- Статус: DONE
- Результат: deployment manifest closure previously followed static imports only. Extended its AST scanner to include literal `__import__()` and `importlib.import_module()` references, and added synthetic coverage. Current bot/watchdog closure still resolves to files present in the updater manifest; no dynamic local import is currently omitted.
- Изменённые файлы: `tests/test_updater_deployment_manifest.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 6 passed; `git diff --check -- tests/test_updater_deployment_manifest.py CODEX_PROGRESS.md` — PASS.
- Следующая задача: continue safe P5/P2 implementation; recipient identity, lot mapping, and portable runtime backup key remain external prerequisites.

## P3 — journal manual pricing dry-run proposals
- Статус: DONE
- Результат: valid `/pricing_dry_run` calculations now append their explicit inputs, status, reason, suggested price, floor, and change percentage to the existing bounded local catalog audit. The command distinguishes a saved proposal from an audit-write failure. `/catalog_audit` renders proposal status/price and caps the final HTML message at 3,500 characters. No marketplace price or catalog product was changed.
- Изменённые файлы: `bot.py`, `tests/test_pricing_preview_command.py`, `tests/test_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_preview_command.py tests/test_catalog_command.py` — 23 passed; `py -3 -m pytest -q tests/test_catalog_audit.py tests/test_pricing_model.py` — 29 passed; `git diff --check` по связанным файлам — PASS (CRLF normalization warning only).
- Следующая задача: continue safe P3 protection/limits and P5 deployment checks; no real price changes are authorized.

## P3 — ensure emergency stop precedes floor calculation
- Статус: DONE
- Результат: pricing preview now returns an explicit stop with no computed floor before evaluating the minimum profitable price; invalid fee/margin combinations therefore cannot bypass the emergency stop by raising during floor calculation. Dry-run output and audit accept an absent floor.
- Изменённые файлы: `pricing_model.py`, `bot.py`, `tests/test_pricing_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_model.py tests/test_pricing_preview_command.py` — 31 passed; `git diff --check -- pricing_model.py bot.py tests/test_pricing_model.py tests/test_pricing_preview_command.py` — passed (only Git CRLF normalization warnings).
- Следующая задача: continue safe P3/P5 review; no live pricing changes are authorized.

## P0-06 — improve low-stock Telegram failure diagnostics safely
- Статус: DONE
- Результат: low-stock notification failures now log only the exception class, never exception text; deduplication after an uncertain send remains unchanged. Regression verifies the failure type is visible and sensitive response details are absent.
- Изменённые файлы: `bot.py`, `tests/test_low_stock_alerts.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_low_stock_alerts.py` — 17 passed; `git diff --check -- bot.py tests/test_low_stock_alerts.py` — passed.
- Следующая задача: continue safe diagnostics and deployment review; no external or production operations.

## P0-02 — recheck FunPay retry gates before Steam POST
- Статус: DONE
- Результат: reviewed the current order transition and final pre-POST checks. `sending` and `delivery_uncertain` orders are rejected before another attempt; immediately before POST the code reloads the ledger and checks order status/refund, then Steam reservation authorization revalidates expected recipient and trade partner. No additional defect found; no production code changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "missing_recipient_confirmation or independently_recorded_recipient_mismatch or restart_then_replayed_payment_and_refund or concurrent_funpay_payment_events"` — 4 passed, 275 deselected; `git diff --check -- bot.py funpay_orders.py services/funpay_order_service.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue safe P0/P1 work; independently verified buyer recipient evidence remains an external operational prerequisite.

## P0-06 — recheck Steam POST timeout and API outcomes
- Статус: DONE
- Результат: reviewed the authorized POST boundary and response classification. Request exceptions, HTTP 429/5xx, and successful responses without an offer ID remain `unknown`; the order path retains its reservation and blocks retry. Error messages expose exception type/status only, not raw response text. No production code changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_without_offer_id or send_trade_offer_rate_limit or send_trade_offer_request_timeout or send_trade_offer_with_explicit_steam_error or send_trade_offer_rechecks_order_authorization or send_trade_offer_holds_funpay_lock"` — 6 passed, 273 deselected; `git diff --check -- bot.py funpay_orders.py services/funpay_order_service.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P1 review of watchdog recovery and bounded restart behavior; no production process will be started.

## P1 — bound watchdog state reads and reject invalid UTF-8
- Статус: DONE
- Результат: heartbeat and restart-history JSON now use bounded 64 KiB reads. Invalid UTF-8 and oversized files raise the same fail-closed `ValueError` as other corrupt state, instead of leaking a decode exception or reading unbounded input. No watchdog process was started.
- Изменённые файлы: `watchdog_model.py`, `tests/test_watchdog_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_watchdog_model.py tests/test_watchdog_history.py tests/test_watchdog_runner.py` — 39 passed; `git diff --check -- watchdog_model.py tests/test_watchdog_model.py` — passed (Git reported only CRLF normalization warnings).
- Следующая задача: continue safe P1 review of local startup/lock behavior; do not launch the bot or watchdog.

## P1 — statically verify Windows startup serialization
- Статус: DONE
- Результат: confirmed bot startup acquires its named mutex before Python launch, updater has a separate serialization mutex and refuses deployment while bot processes are detected, and the updater recovery marker blocks startup. No defect confirmed; scripts were inspected only and were not executed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_win_autostart.py tests/test_watchdog_runner.py` — 42 passed; `git diff --check -- run_bot.ps1 start.bat update_bot.ps1 watchdog_runner.py tests/test_win_autostart.py tests/test_watchdog_runner.py` — passed.
- Следующая задача: continue safe P1 backup/recovery review without invoking updater or reading production runtime data.

## P1 — protected runtime backup and restore contract
- Статус: BLOCKED
- Результат: source and project documentation confirm updater backups deployment files only; protected backup/restore for `CARDBOT_DATA_DIR` (ledgers, inventory state, and credentials) is not implemented. Adding one safely requires an approved recovery-key and Windows/VPS portability contract. No runtime data or backup archives were inspected and no backup/restore operation was run.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only source/documentation search; runtime files untouched.
- Следующая задача: review AI consultant data boundaries and operator handoff as an independent, read-only code task.

## P4 — verify current consultant stays factual and read-only
- Статус: DONE
- Результат: reviewed the deterministic consultant boundary. It accepts only explicit system/market snapshots, declines price comparison when currency is missing or mismatched, labels missing market data, and returns recommendations without action interfaces. No factual or side-effect defect found; no AI API or external source was called.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_ai_consultant.py` — 6 passed; `git diff --check -- ai_consultant.py tests/test_ai_consultant.py system_status.py market_model.py` — passed (CRLF normalization warnings only).
- Следующая задача: continue safe P2/P5 source review; verified product FAQ and independent buyer Steam ID remain missing external inputs.

## P2 — bound market-history reads and atomic writes
- Статус: DONE
- Результат: local market-history reads are capped at 16 MiB and malformed UTF-8 is reported as corrupt state. Writes stream through a temporary file with a byte limit and replace the existing history only after successful serialization; oversized input preserves the previous file. No marketplace or live price data was accessed.
- Изменённые файлы: `market_history.py`, `tests/test_market_history.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_market_history.py tests/test_market_preview.py` — 13 passed; `git diff --check -- market_history.py tests/test_market_history.py` — passed (CRLF normalization warnings only).
- Следующая задача: continue safe P2/P5 review; authoritative FunPay lot mapping and supplier sources are still unavailable.

## P0-01 — verify independent Steam recipient operator gate
- Статус: DONE (кодовая проверка)
- Результат: `/fpreceiver` accepts an expected account ID only in a private configured-admin chat with explicit `CONFIRM_INDEPENDENT`; the order entry records operator/time/audit, does not derive the ID from Trade URL, and cannot replace an existing ID or alter post-send/uncertain orders. Pre-POST sender compares normalized independent expected ID with Trade URL partner. No order data was read or changed; live acceptance remains a separate manual step.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "fpreceiver or pre_send_recipient or independently_recorded_recipient_mismatch"` — 18 passed, 261 deselected; `git diff --check -- bot.py services/steam_offer_service.py tests/test_funpay_orders.py docs/ACCEPTANCE_RUNBOOK.md` — passed.
- Следующая задача: review FunPay order callbacks for private-admin authorization and read-only behavior.

## P0-07 — review FunPay order callback access
- Статус: DONE
- Результат: order-card refresh and Steam-status callbacks both require a configured admin sender in the matching private chat before reading or invoking downstream status handlers. Card refresh only reads the ledger; Steam status is read-only. Unauthorized callback contexts stop at the access response. No code defect found.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "funpay_callbacks_require_admin_in_private_chat"` — 6 passed, 273 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue remaining safe P0 diagnostics and P2 catalog integrity checks.

## P2 — reject boolean market-history timestamps
- Статус: DONE
- Результат: market-history load and save now reject `true`/`false` timestamps instead of coercing them to numeric 1/0. Invalid writes leave no new history file and cannot replace an existing record.
- Изменённые файлы: `market_history.py`, `tests/test_market_history.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_market_history.py tests/test_market_preview.py` — 15 passed; `git diff --check -- market_history.py tests/test_market_history.py` — passed (CRLF normalization warnings only).
- Следующая задача: continue P2 catalog and stock integrity review.

## P2 — recheck FunPay asset reservation and replay invariants
- Статус: DONE
- Результат: reviewed lock order and reservation flow. Selection applies current ledger reservations and consumed-asset tombstones before picking; reservation is journaled before cache removal; inventory refresh takes the same FunPay-then-delivery lock order. No double-allocation defect found, no runtime ledger/cache opened.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py tests/test_stock_adapter_funpay_reservation.py -k "concurrent_funpay_payment_events or reservation_write_failure_never_exposes_assets or payment_replay_recovers_reservation_write_failure or count_reserved_sets_rejects_cross_order or excludes_consumed_ids_from_late_inventory or applies_ledger_level_tombstones or reserve_then_refund_restores_reserved_assets"` — 9 passed, 281 deselected; `git diff --check -- bot.py funpay_orders.py tests/test_funpay_orders.py tests/test_stock_adapter_funpay_reservation.py` — passed.
- Следующая задача: verify P2 replenishment preview remains bounded, data-driven, and side-effect free.

## P2 — verify replenishment preview is bounded and side-effect free
- Статус: DONE
- Результат: preview uses explicit per-product thresholds, validates stock quantity, computes only a recommendation, escapes user-controlled product labels, caps output length and clearly states that no order/payment/stock mutation occurred. No defect found and no purchase integration invoked.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_replenishment_preview.py tests/test_replenishment_model.py` — 11 passed; `git diff --check -- replenishment_preview.py replenishment_model.py stock_model.py tests/test_replenishment_preview.py tests/test_replenishment_model.py` — passed (CRLF normalization warnings only).
- Следующая задача: continue P2 supplier preview/import review; no real supplier requests or purchases.

## P0-07 — delete Golden Key command message before handling
- Статус: DONE
- Результат: `/fp_set_key` now attempts to delete the incoming command before parsing, saving, or pinging FunPay. The key is not saved and no connectivity check runs if deletion fails. The failure log and admin response contain no command text or key. Tests verify operation order, fail-closed behavior, and no secret in response/log.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py` — 37 passed; `git diff --check -- bot.py tests/test_funpay_readonly_commands.py` — passed (CRLF normalization warning only).
- Следующая задача: review remaining Steam password message handling and Telegram text-length limits without sending messages or credentials.

## P0-07 — fail closed when Steam password message deletion fails
- Статус: DONE
- Результат: Steam password input now routes through an isolated helper. It attempts deletion before calling Steam authentication; on deletion failure it clears the pending prompt, returns a generic warning, and does not use or log the password. Successful flow reports deletion only after the delete call succeeds.
- Изменённые файлы: `bot.py`, `tests/test_steam_session_validation.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_steam_session_validation.py tests/test_funpay_readonly_commands.py` — 42 passed; `git diff --check -- bot.py tests/test_steam_session_validation.py tests/test_funpay_readonly_commands.py` — passed (CRLF normalization warnings only).
- Следующая задача: review Telegram output length limits for admin order/status messages.

## P0-07 — bound and escape the `/fporders` Telegram output
- Статус: DONE
- Результат: recent FunPay order list now escapes ledger-controlled fields as HTML, bounds displayed field lengths and total message size, substitutes invalid set counts, and emits callback data only when its UTF-8 size is within Telegram's 64-byte limit. Existing callback routing and read-only behavior remain intact.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py -k "fporders_command_escapes or funpay_recent_orders_panel_bounds"` — 2 passed; full `tests/test_panel_status_commands.py` — 33 passed; `git diff --check -- bot.py tests/test_panel_status_commands.py` — passed (CRLF normalization warning only).
- Следующая задача: continue P0-07 review of Telegram status and order-card message output limits.

## P0-07 — bound FunPay order list and order-card messages
- Статус: DONE
- Результат: `/fporders` now HTML-escapes and bounds ledger fields, caps the full message, and validates callback payload size in UTF-8 bytes. Individual order cards cap every untrusted field, reject invalid set counts, and stay within the message limit.
- Изменённые файлы: `bot.py`, `services/funpay_order_service.py`, `tests/test_panel_status_commands.py`, `tests/test_funpay_order_service.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py` — 33 passed; `py -3 -m pytest -q tests/test_funpay_order_service.py tests/test_funpay_orders.py -k "order_card or funpay_callbacks_require_admin_in_private_chat"` — 9 passed, 273 deselected; `git diff --check` по изменённым handler/service/test файлам — passed (CRLF normalization warning only).
- Следующая задача: check length and secret-free behavior of the read-only Steam offer status response.

## P0-07 — bound the read-only Steam offer status message
- Статус: DONE
- Результат: Steam offer status now escapes and caps order labels, tolerates malformed status rows, limits the rendered message and safely truncates long offer lists; error text is escaped and bounded. Reconciliation behavior was not changed.
- Изменённые файлы: `bot.py`, `tests/test_steam_offer_status.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_steam_offer_status.py` — 9 passed; `git diff --check -- bot.py tests/test_steam_offer_status.py` — passed.
- Следующая задача: review remaining Telegram-facing diagnostics for bounded, secret-free rendering.

## P0-07 — bound `/fpdiag` output
- Статус: DONE
- Результат: read-only FunPay diagnostics now pass its final 32-line response through a bounded renderer with an explicit truncation marker. The renderer reserves space for the marker and handles oversized individual fields without exceeding 3500 characters.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py` — 34 passed; an initial boundary test caught marker truncation and passed after correcting separator accounting; `git diff --check -- bot.py tests/test_panel_status_commands.py` — passed (CRLF normalization warning only).
- Следующая задача: continue P0-07 review of other Telegram-facing list/status renderers.

## P0-07 — bound the inventory refresh summary
- Статус: DONE
- Результат: successful cache-refresh notification now renders Steam game names as escaped HTML, validates the total-card count, and uses the shared 3500-character line limiter. No inventory refresh or Steam request was run; tests inject synthetic cache data.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py` — 35 passed; `git diff --check -- bot.py tests/test_panel_status_commands.py` — passed (CRLF normalization warning only).
- Следующая задача: continue P0-07 review of admin notifications and remaining dynamic status fields.

## P0-07 — sanitize FunPay input-result notifications
- Статус: DONE
- Результат: уведомления администратора о результате обработки trade-ссылки скрывают Steam trade URL, удаляют управляющие символы и ограничены 3500 символами, включая поля ошибки и метку заказа.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "recipient_unverified_operator_message or funpay_input_notifications_redact_trade_urls"` — 2 passed, 278 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: продолжить P0-07 проверкой уведомлений о новых сообщениях FunPay и их ограничений.

## P0-07 — bound buyer names in FunPay inbox notices
- Статус: DONE
- Результат: имя отправителя в административном уведомлении очищается от управляющих символов и сокращается до 120 символов; исходное сообщение уже ограничивается 900 символами и Steam trade URL скрывается.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "funpay_input_notifications_redact_trade_urls or funpay_sender_name_for_admin_notification or recipient_unverified_operator_message"` — 3 passed, 278 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: продолжить P0-07 аудит динамических FunPay completion/refund уведомлений.

## P0-07 — prevent exception text leakage in FunPay logs
- Статус: DONE
- Результат: FunPay worker/input exception logs no longer include exception strings or tracebacks, which can expose request URLs and query parameters; only a fixed context and exception class are recorded. Completion/refund notification order IDs were checked: the parser accepts only 4–24 alphanumeric characters, and notification bodies do not echo raw system-event text.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py` — 282 passed; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-06 by reviewing Steam offer transport exception logging and timeout behavior.

## P0-06 — classify Steam HTTP 408 as an uncertain offer result
- Статус: DONE
- Результат: HTTP 408 from the Steam offer POST now enters the existing `unknown`/quarantine path. It is not treated as a definite rejection, so retry remains blocked and reserved assets stay protected.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_http_408 or send_trade_offer_rate_limit_is_uncertain or send_trade_offer_request_timeout_is_uncertain or send_trade_offer_with_explicit_steam_error"` — 4 passed, 279 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-02 review for other HTTP statuses that may leave Steam offer creation ambiguous.

## P0-02 — quarantine non-object Steam success responses
- Статус: DONE
- Результат: HTTP success with valid JSON of an unsupported type (for example, a list) now returns `unknown`, not `failed`. The caller therefore preserves the reservation and blocks automatic retry because the response does not prove that Steam rejected offer creation.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_non_object_success_json or send_trade_offer_without_offer_id_and_without_error or send_trade_offer_http_408 or send_trade_offer_rate_limit_is_uncertain"` — 4 passed, 280 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-02 review of empty and malformed successful Steam responses and caller reservation handling.

## P0-02 — review empty and malformed Steam offer responses
- Статус: DONE
- Результат: invalid JSON on 2xx already returns `unknown`; 2xx JSON without `tradeofferid` and unsupported JSON shapes now also return `unknown`. `record_funpay_buyer_input` maps this outcome to `delivery_uncertain`, saves the record while retaining its reservation, and refuses replay; no code path frees the reservation here.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md` (the HTTP 408 fix is recorded separately above).
- Проверки: focused malformed-shape/timeout/408 tests passed (see adjacent task entries); inspected the outcome mapping and existing replay/reservation tests. No live POST was made.
- Следующая задача: continue P0-02 review around non-2xx Steam response classification and replay protection.

## P0-02 — classify Steam HTTP 409 as an uncertain offer result
- Статус: DONE
- Результат: HTTP 409 Conflict from offer creation now enters `unknown`/`delivery_uncertain`, since it does not establish that no offer exists; automatic retry remains blocked and reservation is preserved by the existing caller path.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_http_409 or send_trade_offer_http_408 or send_trade_offer_non_object_success_json or send_trade_offer_request_timeout_is_uncertain"` — 4 passed, 281 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-02 by validating explicit 4xx rejection handling remains definite and reservation-safe.

## P0-02 — preserve definite ordinary Steam 4xx rejections
- Статус: DONE
- Результат: reviewed classification after adding uncertain handling for timeout, conflict, and rate-limit responses. Ordinary HTTP 400 remains a definite rejection (`failed`), while 408/409/429 and 5xx are quarantined as uncertain. Added a focused HTTP 400 regression test.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_http_400 or send_trade_offer_http_409 or send_trade_offer_http_408 or send_trade_offer_with_explicit_steam_error"` — 4 passed, 282 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-02 review of reservation retention after definite rejects and ensure no retry bypasses `retry_required` gating.

## P0-02 — retain reservations after a definite Steam rejection
- Статус: DONE
- Результат: verified and regression-tested that a definite Steam rejection moves the order to `retry_required` but leaves the persistent asset reservation in place. A later retry remains a controlled new buyer input; no automatic repeat is started.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "definite_steam_rejection_retains_reservation_for_controlled_retry or send_trade_offer_http_400 or send_trade_offer_http_409 or send_trade_offer_http_408"` — 4 passed, 283 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-02/P0-03 audit of restart recovery for in-flight `sending` orders.

## P0-02/P0-03 — audit recovery of interrupted `sending` orders
- Статус: DONE
- Результат: startup recovery changes persisted `sending` orders to `delivery_uncertain` without dropping their reservations; replayed payment/refund remains quarantined. If recovery persistence fails, the durable `sending` state is still non-retryable, audit is not falsely recorded, and the admin notice says persistence was not confirmed.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "restart_then_replayed_payment_and_refund_keep_uncertain_reservation or interrupted_funpay_recovery_write_failure_keeps_retry_quarantined"` — 2 passed, 285 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-03 audit of manual release/refund paths that may clear a reservation after uncertainty.

## P0-03 — audit manual release and refund resolution
- Статус: DONE
- Результат: `/fprelease` blocks `sending`, `delivery_uncertain`, `completion_review`, offer-sent/pending/completed, offer IDs, `refund_review`, and `wrong_recipient`; it only clears the ledger reservation after cache restoration succeeds. `/fprefundresolve` is restricted to `refund_review`, requires explicit confirmation and proof that every reserved asset is present in Steam, then restores stock.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "fprelease or fprefundresolve"` — 19 passed, 268 deselected; reviewed guards and restoration ordering; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-03 audit of `/fpofferresolve` accepted/returned reconciliation and exact asset checks.

## P0-03 — audit `/fpofferresolve` reconciliation
- Статус: DONE
- Результат: `accepted` requires a persisted numeric offer ID, independently recorded expected recipient, matching operator-supplied Steam history ID, and exact reserved asset count before consuming inventory assets. `returned` requires a complete reservation and a read-only Steam inventory check proving all exact asset IDs returned before restoring stock. Failed checks leave ledger/reservation untouched.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "fpofferresolve"` — 17 passed, 270 deselected; reviewed validation and mutation order; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-04 review of stock projection and prevention of double allocation after cache refresh.

## P0-07 — bound buyer name in payment notifications
- Статус: DONE
- Результат: FunPay payment notifications now use the existing control-character-free, 120-character sender-name sanitizer also used by inbox notices. Order identifier and quantity come from bounded parsers.
- Изменённые файлы: `bot.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "funpay_sender_name_for_admin_notification or restart_then_replayed_payment_and_refund_keep_uncertain_reservation"` — 2 passed, 285 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-07 audit of errors displayed by stock and inventory callbacks.

## P0-07 — bound corrupt-code stock status output
- Статус: DONE
- Результат: the malformed voucher-ledger branch of `/stock_status` now routes its HTML catalog summary through the same 3500-character fail-closed renderer as other branches. Oversized output is replaced by a concise safe notice.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py` — 36 passed; focused oversized-output regression passed; `git diff --check -- bot.py tests/test_panel_status_commands.py` — passed (Git reported its normal CRLF normalization warning).
- Следующая задача: continue P0-07 review of administrative inventory error messages for untrusted exception details.

## P0-07 — audit inventory callback error text
- Статус: DONE
- Результат: Steam inventory refresh returns fixed validation/pagination messages or exception class names, not raw exception text or credentials; ASF login errors are similarly normalized. `/stock_status` remains local/read-only and bounded after the previous fix. No additional code change was needed.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: inspected `update_inventory_cache`, `collect_inventory_pages`, and admin output paths; `py -3 -m pytest -q tests/test_panel_status_commands.py` — 36 passed in the immediately preceding stock-status change; `git diff --check -- bot.py tests/test_panel_status_commands.py` — passed with CRLF normalization warning.
- Следующая задача: continue P1 audit of Windows single-instance launch protection.

## Автономный цикл — финальная проверка этой сессии
- Статус: DONE
- Результат: после точечных исправлений повторно проверены затронутые FunPay order и Telegram panel suites. Автовыдача, процессы бота, реальные Steam/FunPay запросы, существующие заказы и runtime-данные не затрагивались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py tests/test_panel_status_commands.py` — 323 passed; `git diff --check -- bot.py services/funpay_order_service.py tests/test_funpay_orders.py tests/test_panel_status_commands.py` — passed (только предупреждение о нормализации CRLF).
- Следующая задача: controlled acceptance остаётся заблокирована до независимого подтверждения Steam recipient; runtime backup/restore остаётся заблокирован до определения переносимого recovery-key контракта. Других доступных безопасных изменений в текущем проходе не осталось.

## P1 — align acceptance runbook with ambiguous Steam POST responses
- Статус: DONE
- Результат: the immediate-stop section now explicitly includes HTTP 408/409/429, 5xx, and successful responses without a verifiable offer ID. It states that these do not prove non-creation and prohibit another POST until Steam history is manually checked.
- Изменённые файлы: `docs/ACCEPTANCE_RUNBOOK.md`, `CODEX_PROGRESS.md`.
- Проверки: manual review of the runbook prerequisites/stop conditions; `git diff --check -- docs/ACCEPTANCE_RUNBOOK.md` — passed. No bot or trading operation ran.
- Следующая задача: continue with the remaining read-only safe checks; actual acceptance remains gated by independent Steam recipient confirmation.

## P0-07 — redact registered credentials from FunPay buyer notifications
- Статус: DONE
- Результат: administrative notifications for buyer messages now hide Steam trade URLs, pass the remaining text through the existing credential redactor (including registered FunPay Golden Key and Steam session values), and cap the result at 900 characters.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py tests/test_log_redaction.py` — 295 passed; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-07 audit of buyer-directed Telegram replies and any dynamically interpolated input.

## P0-07 — avoid echoing operator replies into Telegram
- Статус: DONE
- Результат: after a successful FunPay reply, the bot now confirms only the destination chat number and no longer echoes the operator's full message (which could include credentials or exceed Telegram's message limit).
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py` — 37 passed; synthetic-secret reply test confirms the input is not echoed; `git diff --check -- bot.py tests/test_panel_status_commands.py` — passed (CRLF normalization warning only).
- Следующая задача: continue P0-07 audit of Telegram-visible admin diagnostic fields and status output.

## P0-02/P0-07 — validate Steam tradeofferid before confirmation or success
- Статус: DONE
- Результат: a POST response with an empty, non-ASCII-decimal, or over-32-character `tradeofferid` now becomes `unknown`; ASF confirmation and success state are not attempted. This preserves the caller's quarantine path instead of marking a malformed result delivered.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py` — 292 passed; parameterized malformed-ID cases assert one POST, no ASF confirmation, and an unknown result; `git diff --check -- bot.py tests/test_funpay_orders.py` — passed.
- Следующая задача: continue P0-07 review of remaining Telegram-visible dynamic fields, then re-evaluate only external blockers.

## P0-07 — bound and redact Steam-derived voucher delivery summaries
- Статус: DONE
- Результат: names of games included in post-delivery customer/admin notices now pass through the existing credential redactor and a compact 1200-character limit, preventing unbounded inventory metadata from breaking Telegram notices after an offer is created.
- Изменённые файлы: `bot.py`, `tests/test_pin_delivery.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pin_delivery.py` — 9 passed; regression uses a synthetic registered secret and oversized game names; successful sender mocks use numeric offer IDs; `git diff --check -- bot.py tests/test_pin_delivery.py` — passed (CRLF normalization warning only).
- Следующая задача: finish the remaining safe Telegram diagnostic review, then record external acceptance/backup prerequisites without attempting production operations.

## P0-07 — redact credentials in low-stock alerts
- Статус: DONE
- Результат: product names and IDs rendered in low-stock admin alerts now pass through the shared registered/environment credential redactor before HTML escaping. Message bounds and deduplication semantics are unchanged.
- Изменённые файлы: `low_stock_alerts.py`, `tests/test_low_stock_alerts.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_low_stock_alerts.py` — 18 passed; regression registers only a synthetic secret and confirms it is redacted from both name and ID; `git diff --check -- low_stock_alerts.py tests/test_low_stock_alerts.py` — passed.
- Следующая задача: re-evaluate remaining Telegram-visible diagnostics and enumerate any blockers that require external evidence.

## Автономный цикл — final affected suites
- Статус: DONE
- Результат: после связанных P0-02/P0-07 изменений объединённо проверены FunPay order flow, Telegram admin panel, voucher delivery и low-stock alerts. Production процессы, Steam/FunPay запросы, существующие заказы, авторизация и runtime data не затрагивались.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py tests/test_panel_status_commands.py tests/test_pin_delivery.py tests/test_low_stock_alerts.py` — 356 passed; `git diff --check` для изменённых code/test/runbook файлов — passed (Git сообщил только о CRLF normalization).
- Следующая задача: реальная acceptance по-прежнему требует независимого Steam recipient evidence и отдельного разрешения на торговую операцию; protected runtime backup требует согласованного переносимого recovery-key контракта. Остальные P0-07 динамические сообщения из проверенных путей очищаются/ограничиваются.

## P2 — document FunPay lot-to-product mapping gate
- Статус: BLOCKED
- Результат: подтверждено, что текущий платежный путь не извлекает/сохраняет доверенный lot ID → local product ID mapping; идентичность по названию не используется. Launch checklist теперь явно удерживает catalog-linked automation до предоставления такого источника.
- Изменённые файлы: `docs/LAUNCH_READINESS_CHECKLIST.md`, `CODEX_PROGRESS.md`.
- Проверки: read-only review parser/payment registration call path; `git diff --check -- docs/LAUNCH_READINESS_CHECKLIST.md` — passed. Production order data не читались и не менялись.
- Необходимое действие: определить доверенный источник FunPay lot ID → local product ID mapping.
- Следующая задача: continue remaining safe code-only P0/P1 work; не активировать лоты или продажи.

## Автономный цикл — проверка оставшихся интерфейсных заглушек и Telegram callback ответов
- Статус: DONE
- Результат: `NotImplementedError` встречается только в методах контрактов read-only площадки и поставщика; конкретные тестовые/HTTP-адаптеры реализуют методы, а заглушки обозначают обязательный метод интерфейса. Проверенные callback acknowledgements используют фиксированные строки; дополнительное отражение пользовательских данных в коротком ответе callback не обнаружено.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: точечный поиск по двум интерфейсным модулям и связанным тестам; `git diff --check -- docs/LAUNCH_READINESS_CHECKLIST.md CODEX_PROGRESS.md` — passed. Изменения кода не требовались.
- Следующая задача: безопасные локальные задачи по P0/P1 исчерпаны; ожидание независимого Steam recipient evidence, lot-to-product mapping и согласованного recovery-key контракта.

## Уточнение после сверки с проектными evidence-файлами
- Статус: DONE
- Результат: подтверждено, что проект уже содержит предыдущий успешный FunPay/Steam acceptance-тест, контролируемый acceptance от 2026-11-29, свежие runtime/updater доказательства и runbook с процедурой `/fpreceiver`. Предыдущее сообщение ошибочно обобщило отсутствие acceptance evidence. Отдельный более поздний в актуальном срезе mismatch оставлен на ручном разборе; исторические доказательства не использованы для изменения его заказа/резерва или запуска новой операции.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: сверены `docs/CURRENT_STATE.md`, `docs/LAUNCH_READINESS_CHECKLIST.md`, `docs/ACCEPTANCE_RUNBOOK.md`, `docs/EVIDENCE/2026-11-28-acceptance-test.md`, `docs/EVIDENCE/2026-11-28-runtime.md`; `git diff --check -- CODEX_PROGRESS.md` — запущу ниже.
- Следующая задача: продолжить только локальные безопасные задачи, опираясь на имеющиеся evidence; не требовать повторно уже задокументированные сведения.

## Roadmap follow-up after evidence review
- Статус: DONE
- Результат: повторная точечная сверка подтвердила, что FunPay payment registration currently keys the conversation by chat/node and does not persist an authoritative lot ID → product ID mapping. `CARDBOT_DATA_DIR` is configurable, but protected runtime backup/restore is explicitly unimplemented; VPS supervisor is documented as a later phase. No source-of-truth contract can be added safely from local code alone. Existing prior acceptance evidence remains valid for its own test; it does not resolve the separate documented recipient-mismatch review.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: read-only inspection of `funpay_orders.py`, `bot.py`, `README.md`, `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`; `git diff --check -- CODEX_PROGRESS.md` — passed. No production/runtime files inspected or changed.
- Следующая задача: continue local P0/P1/P2 work if new code-level evidence appears; do not infer lot mapping, backup-key semantics, or recipient identity.

## P2 — verify low-stock alert integration
- Статус: DONE
- Результат: уведомитель подключён к `funpay_background_worker`, запускается периодически, читает локальный каталог и пороги, сохраняет dedupe episode до Telegram send, не повторяет уведомление после неопределённой ошибки и отказывает при повреждённом состоянии. Подтверждённого integration defect не найдено.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_low_stock_alerts.py tests/test_stock_thresholds.py` — 24 passed; `git diff --check -- bot.py low_stock_alerts.py tests/test_low_stock_alerts.py CODEX_PROGRESS.md` — passed; проверено подключение worker без запуска бота.
- Следующая задача: продолжить локальный аудит только при появлении конкретного дефекта; не создавать новые внешние/production-контракты без источника.

## P0-01 — reconcile evidence scope for current recipient review
- Статус: BLOCKED
- Результат: повторно сверены локальные evidence-файлы без чтения runtime ledger. Они содержат успешные acceptance-примеры для других тестовых заказов и протокол текущего `wrong_recipient` случая с сохранённым резервом, но не содержат независимого Steam account ID, связанного с покупателем этого текущего случая. Trade URL и получатель offer расходятся; выводить ожидаемый ID из одного из этих источников небезопасно.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: read-only поиск по `docs/CURRENT_STATE.md`, `docs/LAUNCH_READINESS_CHECKLIST.md`, `docs/ACCEPTANCE_RUNBOOK.md`; вывод ID редактировался до просмотра; `git diff --check -- CODEX_PROGRESS.md` — запускаю ниже.
- Необходимое действие: сохранить заказ и резерв без изменений до ручной независимой сверки buyer account по имеющимся у владельца Steam/FunPay evidence; этот кодовый проход не запускает или не разрешает сделку.
- Следующая задача: оставшиеся безопасные кодовые пункты в текущем checkout исчерпаны; возобновить после появления нового локального evidence либо отдельного задания для независимой feature-задачи.

## P0/P2 — confirm concurrent ledger and catalog mutations
- Статус: DONE
- Результат: review подтвердил единый вложенный lock order `funpay_orders_lock` → `delivery_lock` в путях регистрации/резервирования; обратного захвата не найдено. Все catalog read-modify-write handlers держат `catalog_lock` во время сохранения и append audit. Production code change не понадобился.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py tests/test_catalog_audit.py -k "concurrent_funpay_payment_events_create_one_reservation or concurrent_funpay_buyer_input_creates_only_one_steam_call or concurrent"` — 3 passed, 298 deselected; `git diff --check` — passed (CRLF normalization warnings only).
- Следующая задача: продолжать по независимым локальным P0/P1/P2 пунктам; recipient review и любые реальные операции остаются вне этого цикла.

## P2 — prevent deleting catalog items with remaining local quantity
- Статус: DONE
- Результат: `remove_product()` теперь отклоняет товар с ненулевым количеством; `/catalog_remove` проверяет локальный остаток до записи и предлагает сначала выставить локальное количество в 0. Добавлены проверки pure model и command handler; при отказе исходный каталог остаётся byte-for-byte неизменным.
- Изменённые файлы: `product_catalog.py`, `bot.py`, `tests/test_product_catalog.py`, `tests/test_catalog_remove.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_product_catalog.py tests/test_catalog_remove.py` — 26 passed; `git diff --check` — запускаю ниже.
- Следующая задача: продолжить P2/P5 независимыми локальными пунктами; recipient review и runtime data не затрагивались.

## P2 — document catalog removal stock guard
- Статус: DONE
- Результат: `/help` теперь явно предупреждает, что `/catalog_remove` разрешён только при локальном количестве 0.
- Изменённые файлы: `admin_help.py`, `tests/test_admin_help.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_admin_help.py` — 3 passed; `git diff --check` по всем затронутым файлам — passed (line-ending normalization warnings only).
- Следующая задача: продолжить независимый P2/P5 аудит без доступа к recipient review.

## P2 — align roadmap with quantity-protected catalog removal
- Статус: DONE
- Результат: P1-01 roadmap entry now states that `/catalog_remove` is allowed only at local quantity 0 to preserve stock accounting.
- Изменённые файлы: `docs/ROADMAP.md`, `CODEX_PROGRESS.md`.
- Проверки: `git diff --check` across all catalog-removal implementation, test, help, and roadmap files — passed; focused implementation tests already passed in this cycle.
- Следующая задача: перейти к следующему независимому P2/P5 вопросу по фактическому коду.

## P2 — validate partial stock threshold ordering
- Статус: DONE
- Результат: `StockSnapshot` ранее проверял `minimum <= target <= maximum` только когда заданы все три порога. При `minimum > target` и неуказанном maximum dry-run мог рекомендовать пополнение, которое всё равно оставляло запас ниже минимума. Теперь каждая известная пара порогов проверяется отдельно; добавлены regressions для min/target, target/max и min/max.
- Изменённые файлы: `stock_model.py`, `tests/test_stock_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_stock_model.py tests/test_replenishment_model.py` — 13 passed; `py -3 -m pytest -q tests/test_replenishment_preview.py` — 6 passed; `git diff --check` — passed (CRLF normalization warnings only).
- Следующая задача: продолжить независимый складской P2 аудит; реальные резервы и операции не затрагивались.

## P2 — verify replenishment math separates available and reserved stock
- Статус: DONE
- Результат: dry-run использует `available_quantity` для проверки минимума и расчёта до цели; `reserved_quantity` передаётся отдельно в решение и не учитывается как свободный товар. Подтверждённого double-counting defect не найдено.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: просмотр `replenishment_model.py`, `replenishment_preview.py`, `StockSnapshot` и существующего теста с 3 available + 2 reserved (рекомендация до target 10 равна 7); профильные тесты модели/preview прошли выше в этой сессии; `git diff --check -- CODEX_PROGRESS.md` — запускаю ниже.
- Следующая задача: продолжить независимую складскую/каталожную проверку; реальные резервы и операции не затрагивались.

## P2 — verify quantity editing and catalog removal remain consistent
- Статус: DONE
- Результат: `/catalog_quantity_set` edits only local catalog metadata and reports that Steam cache/PIN delivery are not synchronized; `/catalog_update` also remains local. Neither path bypasses the domain and command guards preventing removal while quantity is non-zero. No additional production code change was needed.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_quantity.py tests/test_catalog_remove.py tests/test_product_catalog.py` — 31 passed; `git diff --check` — passed (CRLF normalization warnings only).
- Следующая задача: продолжить P2 inventory audit, затем перейти к доступным P5 задачам.

## P2/P3/P5 — audit adjacent completed paths
- Статус: DONE (read-only review)
- Результат: one/five-set payment parsing validates `sets_per_item` in `{1,5}`, bounds quantity, derives consistent totals and quarantines mismatching replays; prior focused regression evidence is already recorded, so tests were not repeated. Competitor filtering uses explicit source/seller/rating criteria and its preview is dry-run only. Bot diagnostics already use a size-bounded rotating runtime file handler with `RedactingFormatter`; this confirms persistence/redaction locally but does not implement centralized aggregation or protected runtime backup.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: read-only inspection of relevant source and existing tests; `git diff --check -- CODEX_PROGRESS.md` — запускаю ниже. No Steam/FunPay/Playerok calls or runtime logs/data were accessed.
- Следующая задача: continue independent implementation where a concrete code-level gap exists; centralized log aggregation and runtime backup remain separate P5 work.

## P1 — revalidate updater deployment manifest and rollback
- Статус: DONE
- Результат: current updater manifest contains the local application dependency closure and the Windows launcher/watchdog scripts; backup/restore operate only on the deployment file list. Regression proves generated runtime data paths are excluded. No manifest omission or rollback defect found; the real updater was not invoked.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 6 passed; `pwsh -NoProfile -File tests/test_update_bot_integrity.ps1` — PASS on isolated temporary fixtures; `git diff --check` — PASS.
- Следующая задача: continue independent P1/P5 work; protected runtime backup remains a distinct design gap.

## P1 — verify runtime and credential files remain untracked
- Статус: DONE
- Результат: denylist covers runtime ledgers, inventory/catalog state, watchdog/update markers, backups, sessions/cookies and logs. Current Git index contains no forbidden runtime paths; verifier output was `ok` with an empty violation list.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_runtime_file_policy.py` — 3 passed; `py -3 scripts/verify_no_tracked_runtime_files.py` — PASS. Runtime file contents were not opened.
- Следующая задача: continue independent P1/P5 code work; protected runtime backup remains unimplemented.

## P5 — add offline authenticated runtime backup and staged restore
- Статус: DONE (tool and isolated regression tests)
- Результат: добавлен ручной CLI для portable backups: Scrypt-derived key, AES-GCM authenticated encryption, interactive passphrase prompt, bounded archive, integrity/path validation, refusal to overwrite, and restore only to a new directory. A dangling destination symlink is rejected before path resolution, preventing restore through the link. The tool is not integrated into bot/watchdog operations. Runtime files and real backup/restore were not accessed or exercised.
- Изменённые файлы: `runtime_backup.py`, `tests/test_runtime_backup.py`, `requirements.txt`, `update_bot.ps1`, `tests/test_updater_deployment_manifest.py`, `docs/RUNTIME_BACKUP_RESTORE.md`, `README.md`, `.gitignore`, `scripts/verify_no_tracked_runtime_files.py`, `tests/test_runtime_file_policy.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_runtime_backup.py tests/test_updater_deployment_manifest.py` — 14 passed; after symlink regression, `py -3 -m pytest -q tests/test_runtime_backup.py` — 8 passed; `pwsh -NoProfile -File tests/test_update_bot_integrity.ps1` — PASS; `py -3 -m pytest -q tests/test_runtime_file_policy.py` — 4 passed; `py -3 scripts/verify_no_tracked_runtime_files.py` — PASS, no tracked runtime files; `git check-ignore --no-index -q offline-runtime.scbkp` — PASS; `git diff --check` — PASS (only pre-existing CRLF normalization warnings in other dirty files).
- Следующая задача: continue with the next independent P1/P5 safety gap; no live backup or restore has been performed.

## P2 — reject credentials embedded in supplier catalog URLs
- Статус: DONE
- Результат: supplier HTTPS URL validation now rejects embedded username/password, preventing an implicit HTTP Basic Auth channel alongside the explicitly configured bearer token. The validation error omits the supplied credentials. No supplier API was contacted.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py` — 18 passed; `git diff --check -- supplier_http.py tests/test_supplier_http.py` — PASS (CRLF normalization warnings only).
- Следующая задача: continue independent P2 supplier/catalog safety review without configuring or contacting a real supplier.

## P2 — verify supplier HTTP stream failures close and fail closed
- Статус: DONE (regression coverage)
- Результат: added isolated coverage for a timeout raised mid-stream and invalid UTF-8/JSON bodies. Each case returns an empty error result, closes the response, and does not expose provider exception text or synthetic credentials. Existing implementation already satisfied these assertions; no production code change was required.
- Изменённые файлы: `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py` — 21 passed; `git diff --check -- tests/test_supplier_http.py` — PASS (CRLF normalization warning only). No supplier request was made.
- Следующая задача: continue an independent P2/P5 safety check without configuring external services.

## P0-05/P2 — redact supplier credentials in Telegram previews
- Статус: DONE
- Результат: supplier catalog, import, comparison previews and `/suppliers` status now redact `SUPPLIER_TOKEN` from provider-controlled names/IDs, candidate labels and configured supplier name before Telegram rendering. This covers a provider response that echoes the configured bearer token; markup escaping and message-size bounds remain in place. No provider request was made.
- Изменённые файлы: `supplier_preview.py`, `supplier_http.py`, `tests/test_supplier_preview.py`, `tests/test_supplier_status.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py tests/test_supplier_status.py tests/test_supplier_preview.py tests/test_supplier_catalog_command.py` — 63 passed; `git diff --check` on supplier adapter/preview files — PASS (CRLF normalization warnings only).
- Следующая задача: continue independent P2 supplier/catalog safety review without configuring or contacting a real supplier.

## P2 — verify supplier import preview cannot mutate catalog or stock
- Статус: DONE
- Результат: both `/supplier_import_preview` and `/supplier_catalog` handler regressions use a real temporary product catalog and sentinel inventory cache, stock thresholds, low-stock state and catalog audit files. Each command returned successfully while all state files remained byte-for-byte unchanged; catalog/state/audit writers are guarded to fail if called. Supplier API responses are mocked; no network or import ran.
- Изменённые файлы: `tests/test_supplier_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_catalog_command.py` — 9 passed; `git diff --check -- tests/test_supplier_catalog_command.py` — PASS.
- Следующая задача: continue independent P2/P5 review; FunPay lot-to-product mapping still needs an authoritative lot ID in the payment flow.

## P1 — audit updater recovery marker across startup gates
- Статус: DONE (read-only source review)
- Результат: incomplete rollback leaves the recovery marker and suppresses updater restart; the Windows launcher checks it before starting the loop, Python checks it before acquiring the polling mutex, and watchdog uses `lstat` to suppress restart. No additional fail-open route was found. A temporary dangling-symlink behavior probe was rejected by the execution environment; no symlink test is claimed.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_telegram_update_handoff.py -k "recovery_marker_gate or recovery_marker_suppresses or blocks_startup"` — 3 passed, 29 deselected; `git diff --check -- CODEX_PROGRESS.md` — PASS.
- Следующая задача: continue an independent P1/P2 safety check; no updater or bot process was run.

## P5 — document runtime backup dependency for existing Windows installs
- Статус: DONE
- Результат: corrected README's stale statement that runtime backup/restore is not implemented; it now distinguishes manual encrypted runtime backup from updater's application-only backup. The runbook states that fresh Windows setup installs `requirements.txt`, while existing installations must install only the added `cryptography` package because updater does not install Python dependencies. Updater now deploys and integrity-requires the runbook alongside `runtime_backup.py`.
- Изменённые файлы: `README.md`, `docs/RUNTIME_BACKUP_RESTORE.md`, `update_bot.ps1`, `tests/test_updater_deployment_manifest.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 9 passed; `pwsh -NoProfile -File tests/test_update_bot_integrity.ps1` — PASS; `py -3 -c "import cryptography; print(cryptography.__version__)"` — available, version 50.0.2; `git diff --check` — PASS.
- Следующая задача: continue independent P2/P5 work; no package installation, bot start, backup or restore operation was performed.

## P2 — enforce total deadline for supplier catalog streams
- Статус: DONE
- Результат: HTTP-адаптер теперь применяет общий deadline от начала запроса до завершения потокового чтения каталога. Requests scalar timeout ограничивает ожидание данных между чтениями, поэтому проверка времени на каждом блоке закрывает риск медленного потока; прежний сетевой timeout остаётся. Просроченный ответ даёт fail-closed результат без частичных товаров и закрывается.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py` — 22 passed; `git diff --check -- supplier_http.py tests/test_supplier_http.py CODEX_PROGRESS.md` — см. итог проверки. Тесты полностью изолированы, реальный запрос к поставщику не выполнялся.
- Основание: официальная документация Requests уточняет, что `timeout` не ограничивает общую длительность загрузки: [Requests Quickstart — Timeouts](https://requests.readthedocs.io/en/latest/user/quickstart/#timeouts).
- Следующая задача: проверить read-only команду статуса поставщика на утечки контролируемого текста из URL/config без изменения конфигурации.

## P2 — verify supplier status is read-only
- Статус: DONE
- Результат: добавлена поведенческая регрессия для `/suppliers`: настроенные значения окружения остаются неизменными, секрет не попадает в ответ, а HTTP-клиент поставщика не создаётся.
- Изменённые файлы: `tests/test_supplier_status_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_status_command.py tests/test_supplier_status.py` — 8 passed; `git diff --check -- tests/test_supplier_status_command.py CODEX_PROGRESS.md` — см. итоговую проверку. Сетевых запросов не было.
- Следующая задача: проверить границы цены и валюты в read-only каталоге поставщика перед передачей товара в preview.

## P2 — audit supplier price and currency validation before previews
- Статус: DONE (existing protections verified)
- Результат: no additional code change was needed. Supplier items reject negative/non-finite prices and empty currencies; supplier comparison requires matching currency; import preview requires explicit currency match and constructs the bounded Product model before rendering. Catalog previews constrain numeric formatting and message size. Currency is intentionally not restricted to a hard-coded ISO list because the supplier contract does not establish the supported currencies.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_model.py tests/test_supplier_preview.py tests/test_supplier_http.py` — 78 passed; `git diff --check -- CODEX_PROGRESS.md` — см. итоговую проверку.
- Следующая задача: перепроверить P0-01 Steam recipient gate по текущему checkout и его регрессионным тестам, не обращаясь к заказам или Steam API.

## P0-01 — revalidate Steam recipient gate in current checkout
- Статус: DONE (code-level; live acceptance remains gated)
- Результат: confirmed current code normalizes Account ID/SteamID64/[U:1:…], obtains expected ID only through a separate admin attestation command, rejects unknown or mismatched recipients before Steam POST, rechecks expected/actual recipient and reservation immediately before POST under the FunPay lock, and requires matching Steam-history evidence for manual completion. No code change was justified. Live acceptance still requires an operator to supply independently checked buyer identity; this review did not use any real order.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_steam_offer_service.py tests/test_funpay_orders.py -k "recipient or offer_authorization"` — 35 passed, 264 deselected; `git diff --check -- CODEX_PROGRESS.md` — см. итоговую проверку. Tests are isolated and mock POST; no Steam API call occurred.
- Следующая задача: inspect adjacent P0 duplicate/uncertain-delivery regression coverage, without changing or loading real order data.

## P0-02 — audit duplicate and uncertain FunPay delivery
- Статус: DONE (existing safeguards verified)
- Результат: confirmed current checkout quarantines interrupted `sending` as `delivery_uncertain`, blocks a replay while uncertain, preserves reservations after timeouts/rate limits/ambiguous responses, serializes concurrent order processing, and prevents a second offer for recorded sent/uncertain states. Recovery persistence failure leaves durable `sending`, which is still non-retryable. No production edit was warranted.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_rate_limit or send_trade_offer_http_408 or send_trade_offer_http_409 or send_trade_offer_request_timeout or concurrent_funpay_buyer_input_creates_only_one_steam_call or post_offer_ledger_write_failure or restart_then_replayed_payment_and_refund_keep_uncertain_reservation or interrupted_funpay_recovery_write_failure or missing_recipient_confirmation_enters_review_and_replay_does_not_retry or replayed_trade_url_never_sends_second_offer"` — 17 passed, 275 deselected. Tests are isolated; no order data or Steam API was accessed.
- Следующая задача: проверить, что все путьки освобождения резерва отказываются снимать резерв при `delivery_uncertain`/`wrong_recipient`.

## P0-03 — verify uncertain-delivery reservation release gates
- Статус: DONE (existing safeguards verified)
- Результат: release command blocks `sending`, `delivery_uncertain`, any recorded offer, and `wrong_recipient`; the explicit recipient-unverified pre-POST review may be released because no Steam request was sent. Manual `returned` resolution additionally requires the exact reserved asset IDs to be confirmed in seller inventory before restoring stock. Refund after uncertain delivery keeps the reservation. No code change was justified.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "wrong_recipient_review or blocked_fprelease or fprelease_keeps_reservation_after_uncertain_delivery_is_refunded or fpofferresolve_returned_requires_exact_assets_in_seller_inventory or fpofferresolve_accepts_recipient_review_only_with_full_matching_evidence"` — 13 passed, 279 deselected. Tests use isolated ledgers/mocks; no production order or inventory was read.
- Следующая задача: проверить `/fp`, `/fp status` и `/fp_status` на read-only поведение и отсутствие записи/сброса Golden Key.

## P0-04 — verify FunPay status commands do not mutate Golden Key
- Статус: DONE (existing protections verified)
- Результат: `/fp`, `/fp status`, `/fp_status`, and the separate key-status view read the stored connection/key state without assigning or saving Golden Key/config. The connection check passes `raise_lots=False`, whose branch returns before lot scans, raises, and timestamp writes. Key updates remain in the distinct `/fp_set_key` flow; status output does not expose the key.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py` — 37 passed; `git diff --check -- CODEX_PROGRESS.md` — см. итоговую проверку. No FunPay account call or config mutation was performed.
- Следующая задача: inspect FunPay/Steam error reporting for secret-bearing exception details and buyer-facing leakage.

## P0-05 — stop FunPay attachment redirects before external fetch
- Статус: DONE
- Результат: обнаружено, что `requests.Session.get` следовал редиректу по умолчанию, а доверенный хост проверялся уже после перехода. Загрузчик теперь запрещает автоматические редиректы и отказывает на 3xx до чтения тела; исходный ответ закрывается. Сохраняются HTTPS/доменная проверка, лимит размера и разбор только текстовых файлов.
- Изменённые файлы: `funpay_orders.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "download_text_attachment"` — 3 passed, 289 deselected; `py -3 -m pytest -q tests/test_funpay_chat_messages.py tests/test_log_redaction.py` — 11 passed; `git diff --check -- funpay_orders.py tests/test_funpay_orders.py` — PASS. Все ответы/клиенты замоканы; запросов к FunPay не выполнялось.
- Следующая задача: проверить оставшиеся Telegram-диагностические ответы на небезопасные upstream error strings, без изменения Playerok.

## P0-05 — verify FunPay/Steam diagnostic errors do not expose upstream secrets
- Статус: DONE (existing safeguards verified)
- Результат: confirmed Steam offer errors suppress provider payloads, ambiguous network outcomes expose only fixed text/status, Steam inventory failures report exception type and never replace cache with partial data, ASF errors return exception type only, and FunPay chat errors are normalized before admin Telegram output. Logging uses `RedactingFormatter` for messages and tracebacks. The only newly confirmed issue in this review—the attachment redirect fetch—was fixed in the preceding entry.
- Изменённые файлы: только `CODEX_PROGRESS.md` for this audit (the redirect fix is recorded separately).
- Проверки: `py -3 -m pytest -q tests/test_funpay_chat_messages.py tests/test_log_redaction.py` — 11 passed; `tests/test_steam_inventory.py::test_inventory_refresh_does_not_echo_or_log_exception_secrets` was inspected but not rerun. No upstream API was called.
- Следующая задача: continue P0-07 Telegram diagnostics review, prioritizing error strings and authorization of FunPay admin notices.

## P2 follow-up — check supplier stream deadline at byte granularity
- Статус: DONE
- Результат: tightened the prior deadline check: streamed reads now request one byte at a time and use a one-second maximum read-inactivity timeout (or the smaller configured timeout), so slow body trickle returns control for deadline checks instead of buffering a large chunk. The deadline is checked immediately after headers arrive and during/after body reading. This is a best-effort deadline for synchronous Requests: DNS/connect/header parsing cannot be asynchronously interrupted and still depend on Requests' timeouts.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py tests/test_supplier_status_command.py tests/test_supplier_status.py` — 30 passed; `git diff --check` — итоговая проверка ниже. All HTTP responses are mocked; no supplier network request.
- Следующая задача: continue P0-07 Telegram diagnostic review based on current checkout.

## P0-07 — redact secrets from FunPay delivery diagnostics sent to admin
- Статус: DONE
- Результат: `_report_funpay_input_result` now applies the shared credential redactor to every admin notification after suppressing full Steam trade URLs. This prevents future upstream error text or diagnostic detail from echoing registered/runtime credentials; message control-character and length bounds remain. Added regression coverage with a synthetic registered upstream token.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "funpay_input_notifications_redact_trade_urls_and_bound_untrusted_fields"` — 1 passed, 302 deselected; `py -3 -m pytest -q tests/test_funpay_chat_messages.py tests/test_log_redaction.py` — 11 passed; `git diff --check -- bot.py tests/test_funpay_orders.py CODEX_PROGRESS.md` — см. итоговую проверку. No network or real order was used.
- Следующая задача: review remaining FunPay/Steam Telegram diagnostics for paths that interpolate provider-controlled values outside the shared safe notifier.

## P0-07 — redact Steam offer status diagnostics
- Статус: DONE
- Результат: Steam offer status errors are now passed through the shared credential redactor before HTML escaping and Telegram delivery. Added regression coverage with synthetic registered secret and markup; exception details continue to expose only the exception type.
- Изменённые файлы: `bot.py`, `tests/test_steam_offer_status.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_steam_offer_status.py` — 10 passed; `git diff --check -- bot.py tests/test_steam_offer_status.py CODEX_PROGRESS.md` — итоговая проверка ниже. No Steam API or order ledger was accessed.
- Следующая задача: continue P0-07 review of remaining Telegram-facing admin notifications and auth gates; do not repeat the already-covered `/fp` or supplier status checks.

## P0-07 — hash operator replies before persisting FunPay chat state
- Статус: DONE
- Результат: fixed a confirmed plaintext retention path: successful FunPay replies were written into `FP_CONFIG_FILE` as `me:{text}`. The config now stores only `sha256:` plus a one-way digest, and the existing migration path converts this legacy-compatible marker without retaining reply text. Added a regression assertion that persisted config contains no outgoing message plaintext.
- Изменённые файлы: `bot.py`, `tests/test_funpay_chat_messages.py`, `CODEX_PROGRESS.md`.
- Проверки: first isolated test run exposed a missing `message_signature` injection in the AST test harness; after fixing only the test fixture, `py -3 -m pytest -q tests/test_funpay_chat_messages.py` — 4 passed; `git diff --check -- bot.py tests/test_funpay_chat_messages.py CODEX_PROGRESS.md` — итоговая проверка below. No FunPay request or secret was used.
- Следующая задача: continue P0-07 audit of remaining privileged Telegram operations and ensure operator-visible errors stay normalized.

## P0-07 — redact FunPay status diagnostics
- Статус: DONE
- Результат: `/fp`, `/fp_status` и панель FunPay теперь пропускают отображаемую диагностику из ответа проверки соединения и сохранённого состояния через общий redactor перед Telegram-выводом. Регрессионный тест проверяет маскирование синтетического секрета в обоих путях.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py -k preserves_error_text_without_telegram_markup` — 2 passed, 35 deselected; `git diff --check -- bot.py tests/test_funpay_readonly_commands.py` — exit 0 (Git сообщил о нормализации CRLF в тестовом файле).
- Следующая задача: продолжить адресный аудит сообщений и прав административных FunPay-команд; отдельно проверить, что изменённые read-only/админские ветки покрыты тестами.

## P0-07 — verify FunPay callback access gates
- Статус: DONE
- Результат: текущие FunPay order card, Steam status и dashboard callbacks требуют личный чат владельца; reply callback также отклоняет некорректную цель. Проверил существующую защиту тестами; код этих callback-ов не менялся.
- Изменённые файлы: только `CODEX_PROGRESS.md` для этой проверки.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "funpay_callbacks_require_admin_in_private_chat or funpay_reply_callback_rejects_invalid_context_or_target"` — 9 passed, 283 deselected; `py -3 -m pytest -q tests/test_funpay_orders.py -k "fpreceiver and (private or admin or access or unauthorized)"` — 2 passed, 290 deselected. Общая проверка read-only статусов: 37 passed.
- Следующая задача: завершить P0-07 адресной проверкой оставшихся FunPay админских команд и Telegram-вывода исключений.

## P0-07 — verify administrative FunPay resolution commands
- Статус: DONE
- Результат: проверены защищённые административные процедуры независимой проверки получателя, разрешения Steam offer, восстановления и снятия резерва. Существующие проверки private-owner контекста, учёта аудита, сохранения резерва и защиты от повтора подтверждены профильными тестами; production-код команд не менялся в этой проверке.
- Изменённые файлы: только `CODEX_PROGRESS.md` для этой проверки.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "fpreceiver or fpofferresolve or fprelease or fprefundresolve"` — 48 passed, 244 deselected.
- Следующая задача: продолжить P0-07 по командам диагностики и пользовательским Telegram-путям, сверяясь с текущим покрытием; Playerok-пути оставить неизменными.

## P0-07 — cover read-only FunPay diagnostics
- Статус: DONE
- Результат: добавлены изолированные регрессионные тесты для `/fpdiag`: доступ отклоняется вне личного чата владельца; при исключении сетевого запроса Telegram получает только тип ошибки и сообщение о read-only характере команды, без текста исключения. Проверка использует mock-сессию и не вызывает сеть или Steam.
- Изменённые файлы: `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py -k "fpdiag_"` — 3 passed; полный профильный файл `py -3 -m pytest -q tests/test_funpay_readonly_commands.py` — 40 passed; `git diff --check` — exit 0 (предупреждение Git о CRLF в тестовом файле).
- Следующая задача: проверить оставшиеся команды обзора FunPay-заказов и ограничение размера/экранирование операторских сообщений.

## P0-07 — verify FunPay order review output
- Статус: DONE
- Результат: существующий `/fporders` экранирует и ограничивает непроверенные поля и Telegram callback payload; карточка заказа экранирует пользовательские поля и ограничивает длину. Добавлен тест, подтверждающий, что `/fporders` и `/fporder` не читают ledger и не отвечают не владельцу. Обзор прочитанного кода не выявил подтверждённой production-ошибки.
- Изменённые файлы: `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `/fporders`/обзорные тесты — 4 passed, 34 deselected; `tests/test_funpay_order_service.py` — 3 passed; `git diff --check` — exit 0 (предупреждение о CRLF).
- Следующая задача: продолжить P0-07 с оставшимися административными Telegram-путями FunPay, не затрагивая Playerok.

## P0-07 — redact FunPay operator reply failures
- Статус: DONE
- Результат: подтверждён риск на границе Telegram: обработчик показывал `res_msg` напрямую. Теперь перед отправкой администратору ошибка проходит через общий redactor и ограничивается 500 символами; режим ответа сохраняется для безопасного повтора. Добавлен тест с синтетическим секретом и длинным текстом ошибки.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: целевые тесты reply — 2 passed, 37 deselected; весь `tests/test_panel_status_commands.py` — 39 passed; `git diff --check` — exit 0 (предупреждение Git о CRLF).
- Следующая задача: продолжить P0-07 по оставшимся административным входящим/исходящим FunPay уведомлениям и чувствительным сообщениям.

## P0-07 — redact Golden Key verification failure
- Статус: DONE
- Результат: ответ неудачной проверки подключения в `/fp_set_key` теперь проходит через общий redactor и ограничивается 500 символами до отправки администратору. Существующие проверки подтверждают удаление команды с ключом до сохранения и отказ от сохранения, если Telegram не удалил сообщение.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: тесты `/fp_set_key` — 3 passed; FunPay incoming notification redaction — 2 passed; `tests/test_funpay_chat_messages.py` — 4 passed; `git diff --check` — exit 0 (предупреждение Git о CRLF).
- Следующая задача: продолжить P0-07 аудитом оставшихся путей обработки Telegram-команд и чувствительных уведомлений, не изменяя Playerok.

## P0-07 — cover one-use order selection and sensitive-message handling
- Статус: DONE
- Результат: добавлена регрессия на одноразовый callback выбора FunPay-заказа: повторное нажатие после расходования временного токена не вызывает второй ввод в обработчик. Этот callback также включён в тест отказа без владельца/личного чата. Проверен Steam password FSM: пароль не проверяется, если Telegram не удалил исходное сообщение; при успешном удалении проверка начинается только после удаления.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: callback tests — 9 passed, 286 deselected; Steam password deletion/order tests — 2 passed, 3 deselected; `git diff --check` — exit 0. Тесты полностью изолированные; Steam и Telegram API не вызывались.
- Следующая задача: продолжить P0-07 аудитом оставшихся FunPay административных сообщений и callback-веток; избегать проверки, которая запускает реальную доставку.

## P0-07 — bound FunPay order-card callback payloads
- Статус: DONE
- Результат: устранил подтверждённое расхождение лимитов Telegram: кнопки `/fporders` уже учитывали предел 64 UTF-8 байта, а кнопки отдельной карточки формировали callback data без проверки. `_funpay_order_card_markup` теперь добавляет только кнопки, чьи payload не превышают лимит; если ключ слишком длинный для обеих кнопок, клавиатура не создаётся. Добавлен тест с ASCII, многобайтным и чрезмерно длинным ключом.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: тесты карточки/списка — 3 passed, 37 deselected; тесты доступа и одноразового выбора callback — 9 passed, 286 deselected; `git diff --check` — exit 0 (предупреждение о CRLF).
- Следующая задача: продолжить аудит прочих FunPay callback payload и административных уведомлений.

## P0-07 — bound incoming FunPay reply callback data
- Статус: DONE
- Результат: обнаружено, что chat ID из удалённой FunPay-разметки ограничивался только форматом «цифры» и напрямую попадал в `fpreply_` callback. Добавлен `_funpay_reply_markup`: кнопка создаётся только при payload не длиннее 64 UTF-8 байт; при превышении уведомление остаётся пригодным для обычного Telegram Reply по `#node...`. Добавлен тест граничного размера.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: тесты reply/card callback byte limit — 2 passed, 39 deselected; тесты доступа, одноразового выбора и reply callback — 12 passed, 283 deselected; `git diff --check` — exit 0 (предупреждение о CRLF).
- Следующая задача: продолжить P0-07 проверкой callback- и notification-веток, затем перейти к ближайшей незавершённой задаче P0.

## P0-07 — finish remaining FunPay callback payload checks
- Статус: DONE
- Результат: проверены callback-ы выбора заказа, карточки, Steam read-only статуса, панели и ответа оператором. Кнопки карточки заказа и входящего чата теперь не формируют callback_data свыше 64 UTF-8 байт. Для слишком длинного chat ID остаётся штатный Telegram Reply на уведомление. Одноразовый выбор заказа и проверки владельца покрыты изолированными тестами.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: callback byte-limit tests — 2 passed, 39 deselected; callback access/replay/reply tests — 12 passed, 283 deselected; `git diff --check` — exit 0 (предупреждение Git о CRLF).
- Следующая задача: перейти к адресной перепроверке P0-02 на неопределённый результат именно Steam Offer POST и сохранение блокировки повторной выдачи.

## P0-02 — revalidate Steam Offer POST uncertainty quarantine
- Статус: DONE
- Результат: адресная перепроверка текущего кода и тестов подтвердила: transport exceptions, HTTP 408/409/429/5xx, malformed success responses, missing/malformed offer ID и неизвестный результат переходят в unknown/quarantine; durable `sending` после перезапуска переводится в uncertainty, а reservation сохраняется. Дефинитивный HTTP 400/явный отказ классифицируется отдельно и автоматический повтор не запускает прежнюю Steam POST. В этой проверке код не менялся.
- Изменённые файлы: только `CODEX_PROGRESS.md` для этой проверки.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer or restart_then_replayed_payment_and_refund_keep_uncertain_reservation or interrupted_funpay_recovery_write_failure_keeps_retry_quarantined or missing_recipient_confirmation_enters_review_and_replay_does_not_retry"` — 26 passed, 269 deselected. Тесты использовали изолированные mock-ответы; Steam API не вызывался.
- Следующая задача: перейти к P0-06 и адресно проверить, что ошибки после успешного POST не приводят к потере offer ID, повтору выдачи или утечке данных в журнал/уведомления.

## P0-06 — retain known Steam offer ID across ledger write errors
- Статус: DONE
- Результат: после успешного Steam POST запись результата в FunPay ledger теперь повторяется один раз при ошибке сохранения. Если обе записи неудачны, обработчик возвращает `delivery_uncertain`, сохраняет durable `sending` как replay-blocking state, не выполняет новый Steam POST и передаёт оператору известный offer ID и требование ручной сверки. Ветки завершившегося возвратом заказа также сообщают известный offer ID при ошибке ledger update. Ошибки логируются только по типу, без текста исключения.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer or post_offer_ledger_write_failure_retries_once_and_blocks_replay or funpay_late_steam_result_preserves_refund_review"` — 27 passed, 269 deselected; `git diff --check` — exit 0. Все Steam POST-пути в этих тестах замоканы; реальный API не вызывался.
- Следующая задача: перепроверить P0-06 вокруг ошибок audit-log после устойчивого сохранения offer ID и доставки операторского уведомления.

## P0-06 — audit-log failure after durable offer persistence
- Статус: DONE
- Результат: сбой audit-события после успешного сохранения offer ID больше не прерывает возврат результата и путь операторского уведомления; оператор получает redacted предупреждение, что ledger сохранён, но audit-событие отсутствует. Для позднего результата Steam после refund_review добавлено отдельное audit-событие после успешного сохранения ID; при audit-сбое ручная сверка всё равно сообщается. Ошибки audit sink логируются только типом.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer or post_offer_ledger_write_failure_retries_once_and_blocks_replay or audit_log_failure_after_offer_persistence or funpay_input_notifications_redact_trade_urls_and_bound_untrusted_fields or funpay_late_steam_result_preserves_refund_review"` — 29 passed, 268 deselected; `git diff --check` — exit 0. Steam/Telegram API не вызывались.
- Следующая задача: продолжить P0-06 проверкой отказов Telegram API при доставке результата, подтверждая, что durable ledger не разрешает повторный offer.

## P0-06 — Telegram notification failure after Steam offer commit
- Статус: DONE
- Результат: изолированный regression test моделирует исключение Telegram API после сохранения `offer_sent` и offer ID. Повтор FunPay buyer input классифицируется как `duplicate`; Steam POST вызывается только один раз. Durable ledger сохраняет offer ID, так что сбой уведомления не превращает заказ в повторную выдачу.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "telegram_notification_failure_after_offer_commit or audit_log_failure_after_offer_persistence or post_offer_ledger_write_failure_retries_once_and_blocks_replay"` — 4 passed, 294 deselected; `git diff --check` — exit 0. Все Steam/Telegram операции замоканы.
- Следующая задача: продолжить P0-06 аудитом доставки уведомлений после uncertain результата и проверкой, что timeout/ошибка Telegram не снимает quarantine и резерв.

## P0-06 — Telegram failure after uncertain Steam result
- Статус: DONE
- Результат: добавлен сценарий исключения Telegram API после durable перехода в `delivery_uncertain`. Reservation остаётся в ledger и исключает asset IDs из доступного склада; replay остаётся `uncertain` и Steam POST не повторяется. Это дополняет ранее проверенный сбой уведомления после `offer_sent`.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: уведомление после sent/uncertain + restart recovery — 3 passed; фильтрация reservation при `delivery_uncertain` и сбой Telegram — 2 passed; `git diff --check` — exit 0. Telegram/Steam вызовы замоканы.
- Следующая задача: перейти к следующей незакрытой проверке P0-03/P0-04 — восстановление и учёт доступного склада при uncertain заказе после перезапуска.

## P0-03/P0-04 — prove reservation exclusion after recovery and restart
- Статус: DONE
- Результат: расширены существующие recovery-тесты: после перезапуска сохранённый `sending` фиксируется как `delivery_uncertain` вместе с reservation, и asset ID исключаются из cache; если запись recovery сама падает, durable `sending` также остаётся неторгуемым, а reservation продолжает исключать asset ID. Повторные payment/refund события не освобождают reservation.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "restart_then_replayed_payment_and_refund_keep_uncertain_reservation or interrupted_funpay_recovery_write_failure_keeps_retry_quarantined or filter_reserved_assets_excludes_pending_and_uncertain_offers"` — 3 passed, 296 deselected; `git diff --check` — exit 0. Только isolated ledger/cache fixtures.
- Следующая задача: выбрать следующую подтверждённую незакрытую проверку P0; не повторять уже проверенные recovery и replay сценарии без нового риска.

## P0-01 — revalidate recipient attestation against changed links and ledger
- Статус: DONE
- Результат: подтверждено тестами, что независимая expected ID attestation не заменяется; trade URL с другим partner ID отклоняется до Steam POST, а исправленная ссылка проходит только при совпадении с тем же expected ID. Финальная авторизация повторно проверяет ledger под FunPay lock непосредственно перед POST.
- Изменённые файлы: только `CODEX_PROGRESS.md` для этой перепроверки.
- Проверки: mismatch/corrected-link/attestation tests — 4 passed; final recipient authorization and lock/POST ordering — 3 passed; `git diff --check` — проверяется итоговой командой ниже. Все сетевые POST замоканы.
- Следующая задача: выбрать следующую незавершённую P0 по текущему журналу; не использовать настоящие заказы и не запускать Steam/FunPay операции.

## P0-05 — pin read-only FunPay ping to homepage only
- Статус: DONE
- Результат: усилен тест успешного `/fp`-статусного ping: он разрешает только запрос homepage, не допускает profile/lots GET или POST, не сохраняет config и не меняет состояние последнего поднятия лотов.
- Изменённые файлы: `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py` — 41 passed; `git diff --check` — проверяется ниже.
- Следующая задача: продолжить следующую незакрытую подтверждённую P0-проверку из roadmap, не затрагивая реальные настройки FunPay.

## P0-06 — preserve known offer ID if ASF confirmation raises
- Статус: DONE
- Результат: после успешного Steam ответа с корректным `tradeofferid` исключение на шаге ASF confirmation теперь возвращает `created_unconfirmed` с известным offer ID. В журнал попадает только тип исключения; его текст не уходит в ответ. Повторная отправка явно запрещена.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_preserves_known_id_when_asf_confirmation_raises or send_trade_offer_does_not_echo_asf_confirmation_response or malformed_offer_id_is_uncertain_without_confirmation"` — 6 passed, 294 deselected; `git diff --check` — exit 0. HTTP и ASF вызовы изолированы mocks.
- Следующая задача: проверить, что обработчик записывает возвращённый `created_unconfirmed` offer ID в durable ledger и повторный вход не вызывает второй Steam POST.

## P0-06/P0-02 — durable ledger for ASF confirmation exception
- Статус: DONE
- Результат: интеграционный ledger-тест подтверждает, что `created_unconfirmed` сохраняет numeric offer ID и reservation в `offer_pending_confirmation`; повтор того же buyer input возвращает duplicate и не вызывает повторный Steam path.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: интеграционный тест — 1 passed, 300 deselected; focused ASF/result tests — 6 passed, 294 deselected; `git diff --check` — итоговая проверка ниже. Вызовы Steam/ASF замоканы.
- Следующая задача: продолжить аудит P0-06 — проверить persistence/audit исключения после записи `offer_pending_confirmation`, сохраняя durable блокировку повтора.

## P0-06 — post-offer persistence retry for ASF-unconfirmed offers
- Статус: DONE
- Результат: существующая проверка ошибки записи post-offer ledger теперь охватывает `sent` и `created_unconfirmed`: один transient save error допускает ровно одну повторную запись; при двух ошибках durable `sending` остаётся заблокированным, а replay не повторяет Steam POST. Audit failure и durable ID/replay покрыты соседними тестами.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "post_offer_ledger_write_failure_retries_once_and_blocks_replay or audit_log_failure_after_offer_persistence or created_unconfirmed_offer_id_is_durable_and_replay_never_posts_again"` — 6 passed, 297 deselected; `git diff --check` — exit 0. Все API вызовы заменены mocks.
- Следующая задача: продолжить P0-06/P0-02 по неопределённому Steam результату и проверить соответствующие тесты против текущего кода перед любым дальнейшим изменением.

## P0-02/P0-03/P0-06 — direct unknown Steam result replay quarantine
- Статус: DONE
- Результат: добавлен интеграционный тест прямого результата `unknown` от Steam: `record_funpay_buyer_input` устойчиво сохраняет `delivery_uncertain`, не снимает reservation, сохраняет ожидаемый recipient и при повторе возвращает uncertain без второго вызова send path. Ранее существовавшее покрытие ограничивалось исключением транспорта и recovery `sending`.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "unknown_steam_result_is_durable_and_replay_keeps_reservation_without_retry or steam_call_exception_is_not_retried_without_authorization or restart_then_replayed_payment_and_refund_keep_uncertain_reservation"` — 5 passed, 299 deselected; `git diff --check` — exit 0. Steam call замокан.
- Следующая задача: продолжить P0-06 проверкой response classification для HTTP 5xx и malformed responses, затем сопоставить её с сетевыми исключениями без реального запроса.

## P0-06 — Steam HTTP 5xx and malformed response classification
- Статус: DONE
- Результат: production-код уже fail-closed для HTTP 5xx, 408/409/429, non-object JSON и malformed success body; автоматический retry отсутствует. Добавлены тесты 500/502/503, malformed JSON и response parse RequestException. Первичный тестовый сбой оказался несовпадением fake/real RequestException классов; harness скорректирован, production-код не менялся.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "http_5xx_is_uncertain_without_parsing_or_retry or malformed_success_body_is_uncertain_without_retry or non_object_success_json_is_uncertain_and_not_retried or http_408_is_uncertain_and_not_retried or http_409_is_uncertain_and_not_retried or rate_limit_is_uncertain"` — 9 passed, 300 deselected; `git diff --check` — exit 0. Все HTTP ответы и вызовы замоканы.
- Следующая задача: продолжить P0-06 с подтверждением, что 5xx и malformed body через `record_funpay_buyer_input` также сохраняют uncertain ledger и блокируют replay; объединить это с уже добавленным direct-unknown integration coverage, если сценарии не дублируются.

## P0-02/P0-03/P0-06 — end-to-end uncertain Steam HTTP handling
- Статус: DONE
- Результат: добавлен end-to-end тест, связывающий `send_trade_offer` с `record_funpay_buyer_input` для HTTP 503 и malformed success JSON. Оба ответа переводят order в durable `delivery_uncertain`, reservation сохраняется; повтор возвращает uncertain без повторного sender и HTTP POST.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "steam_5xx_and_malformed_response_flow_to_durable_quarantine"` — 2 passed, 309 deselected; прежние unit classification tests — 9 passed; `git diff --check` — итоговая проверка ниже. HTTP POST полностью замокан.
- Следующая задача: продолжить P0-06 аудитом Telegram-уведомления на 5xx/malformed uncertainty, убедиться, что ошибка уведомления не меняет quarantine и не создаёт повторный Steam POST.

## P0-06 — notification failure after Steam HTTP uncertainty
- Статус: DONE
- Результат: проверено совместное покрытие: реальные mocked HTTP 503/malformed ответы через `send_trade_offer` устойчиво создают `delivery_uncertain` с reservation и replay quarantine; существующий отдельный test уведомления подтверждает, что Telegram send failure после uncertain не меняет состояние и не вызывает второй Steam send. Объединённые проверки подтверждают обе границы без дублирования fixture.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "steam_5xx_and_malformed_response_flow_to_durable_quarantine or telegram_notification_failure_after_uncertain_result_keeps_quarantine_and_reservation or unknown_steam_result_is_durable_and_replay_keeps_reservation_without_retry"` — 4 passed, 307 deselected; `git diff --check` — exit 0. HTTP и Telegram вызовы замоканы.
- Следующая задача: перейти к следующей незакрытой безопасной задаче P0 по текущему журналу; прежде сверить roadmap и исключить повтор ранее закрытых проверок.

## P0-10 — prove disabled FunPay delivery gate
- Статус: DONE (guard coverage)
- Результат: тест подтверждает, что при `auto_delivery=False` buyer input returns `disabled` before ledger load/write and before the Steam sender; persisted reservation remains unchanged. Existing policy test confirms absent config defaults to off and reading policy does not mutate it. Автовыдача/configuration не менялись. Acceptance requiring a real order remains gated by `docs/ACCEPTANCE_RUNBOOK.md` and is not performed.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "delivery_off_policy_blocks_before_ledger_mutation_or_steam_call or steam_5xx_and_malformed_response_flow_to_durable_quarantine" tests/test_funpay_readonly_commands.py -k "delivery_policy or delivery_off_policy_blocks_before_ledger_mutation_or_steam_call or steam_5xx_and_malformed_response_flow_to_durable_quarantine"` — 8 passed, 345 deselected; `git diff --check` — exit 0.
- Следующая задача: сверить текущие блокеры readiness/runbook и найти независимую read-only задачу в roadmap; real acceptance и автовыдачу не включать.

## P1 — reconcile launch checklist with offline runtime backup implementation
- Статус: DONE
- Результат: readiness checklist ошибочно утверждал, что runtime backup/restore не реализован. Проверены `runtime_backup.py`, офлайн-инструкция и тесты; формулировка обновлена: ручной зашифрованный инструмент реализован, live runtime backup не проводился, updater integration отсутствует.
- Изменённые файлы: `docs/LAUNCH_READINESS_CHECKLIST.md`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_runtime_backup.py` — 8 passed; `git diff --check -- docs/LAUNCH_READINESS_CHECKLIST.md CODEX_PROGRESS.md` — проверяется после обновления журнала. Никакие runtime-данные не читались и backup/restore не запускались.
- Следующая задача: продолжить сверку readiness-документов на stale claims и отделить подтверждённые локальные возможности от непроверенного runtime-состояния.

## P1 — mark historical readiness snapshot as superseded
- Статус: DONE
- Результат: в `docs/READINESS_CHECKLIST.md` добавлено заметное предупреждение, что snapshot от 2026-11-28 исторический; текущий источник — более поздний `docs/CURRENT_STATE.md` и `docs/ACCEPTANCE_RUNBOOK.md`, содержащие NO-GO из-за recipient review/reservation. Старые цифры сохранены как evidence на дату проверки.
- Изменённые файлы: `docs/READINESS_CHECKLIST.md`, `CODEX_PROGRESS.md`.
- Проверки: `git diff --check -- docs/READINESS_CHECKLIST.md docs/LAUNCH_READINESS_CHECKLIST.md CODEX_PROGRESS.md` — exit 0. Тесты не запускались: только документационные правки; связанные runtime backup tests перед этим — 8 passed.
- Следующая задача: проверить ещё один ограниченный набор readiness-документов на stale runtime claims, не выполнять runtime-команды и не читать секретную конфигурацию.

## P1 — include encrypted runtime backup dependency in reproducible CI lock
- Статус: DONE
- Результат: `setup_windows.ps1` использует `requirements.txt` с cryptography, но GitHub Python workflow устанавливает `requirements-lock.txt`, где обязательной для импорта `runtime_backup.py` зависимости не было. Добавлен pin `cryptography==50.0.2` в lock и assertion в deployment-manifest regression test, чтобы установки CI/test среды были согласованы.
- Изменённые файлы: `requirements-lock.txt`, `tests/test_updater_deployment_manifest.py`, `CODEX_PROGRESS.md`.
- Проверки: targeted deployment dependency test — 1 passed, 8 deselected; `tests/test_runtime_backup.py` — 8 passed; `git diff --check -- requirements-lock.txt tests/test_updater_deployment_manifest.py` — exit 0. Установка пакетов/сеть не выполнялись.
- Следующая задача: продолжить сверку текущего deployment packaging для Python scripts/doc artifacts с updater manifest, не запускать updater и не затрагивать runtime.

## P1 — updater manifest coverage audit
- Статус: DONE
- Результат: текущий manifest покрывает AST import closure `bot` и `watchdog_runner`, включает обязательные nested/runtime modules и backup runbook, проверяет уникальность/безопасность/наличие путей и исключает runtime state/credentials. Подтверждённого пропуска поставки не найдено; manifest не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 9 passed.
- Следующая задача: сверить открытые дорожные блокеры; продолжить только локально проверяемую работу, не запускать updater/runtime и не исполнять real acceptance.

## P1 — strengthen updater import closure scanner
- Статус: DONE
- Результат: AST scanner в manifest test теперь следует по локальным submodule imports формы `from package import submodule`, если такой import разрешается в локальный `.py`/package path. Добавлена regression на `services.steam_offer_service`; это закрывает false-negative в проверке будущих package-style imports. Updater manifest и production code не менялись.
- Изменённые файлы: `tests/test_updater_deployment_manifest.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 9 passed; `git diff --check -- tests/test_updater_deployment_manifest.py CODEX_PROGRESS.md` — exit 0.
- Следующая задача: продолжить безопасный read-only audit по roadmap; реальные acceptance/recipient review остаются ручным gate.

## P1 — updater blocks deployment over a dirty local Git worktree
- Статус: DONE
- Результат: updater раньше сравнивал deployment files с удалённым commit, но в обычном режиме мог продолжить установку при незакоммиченных локальных изменениях. Добавлена проверка Git status до чтения credentials/network/deployment; грязное дерево блокирует обычный update, ошибки проверки fail-closed. `-CheckOnly` остаётся read-only; `-Force` сохраняет явный override, запрещённый для грязной копии readiness checklist.
- Изменённые файлы: `update_bot.ps1`, `tests/test_update_bot_integrity.ps1`, `CODEX_PROGRESS.md`.
- Проверки: `powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tests/test_update_bot_integrity.ps1` — PASS; тест включает clean/dirty/error/mode cases и проверяет расположение guard до credential access; `git diff --check -- update_bot.ps1 tests/test_update_bot_integrity.ps1` — exit 0. Тест работает только с временными файлами и mock git; updater/network/runtime не запускались.
- Следующая задача: проверить установленный launcher/updater handoff contract на локальную копию с dirty state, используя существующие unit fixtures без запуска скрипта обновления.

## P1 — launcher/updater dirty-worktree handoff
- Статус: DONE
- Результат: проверено и закреплено, что `start.bat` и Telegram-driven `run_bot.ps1` вызывают updater без `-Force`; dirty-tree guard стоит до credential/network access; updater failure при отсутствии recovery marker возвращает запуск к установленной локальной версии, а recovery marker блокирует запуск.
- Изменённые файлы: `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_telegram_update_handoff.py -k "launcher_handoff_never_forces_updates_over_dirty_local_changes or windows_controller_updates_only_after_python_exits_and_restarts or incomplete_rollback_marker_blocks_launcher_and_watchdog_restarts"` — 3 passed, 30 deselected; `tests/test_update_bot_integrity.ps1` — PASS; `git diff --check` — exit 0. Updater, launcher, bot и сеть фактически не запускались.
- Следующая задача: выбрать ближайшую remaining безопасную проверку P0/P1, сверив журнал и актуальные readiness blockers без чтения runtime-секретов.

## P0-06 — ASF confirmation exception secret-free log regression
- Статус: DONE
- Результат: ASF exception regression теперь проверяет logger args: пишутся только известный offer ID и exception class; текст исключения с synthetic secret не попадает в logs или операторское сообщение. Production-код не требовал изменений.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_preserves_known_id_when_asf_confirmation_raises or send_trade_offer_does_not_echo_asf_confirmation_response"` — 2 passed, 310 deselected; `git diff --check -- tests/test_funpay_orders.py CODEX_PROGRESS.md` — exit 0. Steam/ASF вызовы замоканы.
- Следующая задача: продолжить P0-06 secret-free audit по сетевым Steam error branches, начиная с `requests.post` transport exception и malformed response; не повторять уже покрытые invariants.

## P0-06 — secret-free Steam transport/parser failures
- Статус: DONE
- Результат: request transport exception и malformed-success-body regressions теперь явно проверяют, что synthetic credential text не возвращается оператору и не попадает ни в logging вызовы; ошибки остаются generic `unknown` и не приводят к retry. Production-код не менялся.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "malformed_success_body_is_uncertain_without_retry or request_timeout_is_uncertain_without_retry_or_secret_leak or preserves_known_id_when_asf_confirmation_raises"` — 4 passed, 308 deselected; `git diff --check -- tests/test_funpay_orders.py CODEX_PROGRESS.md` — exit 0. Сеть/Steam/ASF полностью замоканы.
- Следующая задача: продолжить P0-06 secret-redaction audit для явного Steam `strError` и HTTP ошибки, чтобы исключить отражение token/session фрагментов в сообщениях и логах.

## P0-06 — secret-free definite Steam rejection responses
- Статус: DONE
- Результат: definite HTTP 400 body и успешный HTTP `strError` теперь тестируются с synthetic token/session fragments. Проверено, что наружу возвращается только generic rejection, response body не логируется, секреты отсутствуют в сообщениях.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "http_400_is_definite_rejection or with_explicit_steam_error_is_definite_failure or rate_limit_is_uncertain or http_5xx_is_uncertain_without_parsing_or_retry"` — 6 passed, 306 deselected; `git diff --check -- tests/test_funpay_orders.py CODEX_PROGRESS.md` — exit 0. Сетевые ответы замоканы.
- Следующая задача: продолжить P0-06 secret-redaction проверкой ASF helper failure text и Telegram operator report, не подключая ASF или Telegram API.

## P0-07 — ASF command name validation
- Статус: DONE
- Результат: все специализированные команды ASF (`status`, `2fa`, `2faok`) теперь используют общую проверку имени бота и отклоняют пробелы и символы разделения/перенаправления до IPC-вызова. Добавлен регрессионный тест для обеих Steam Guard команд.
- Изменённые файлы: `steam_asf.py`, `tests/test_steam_asf.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_steam_asf.py` — 6 passed; `git diff --check -- steam_asf.py tests/test_steam_asf.py` — exit 0. ASF/Steam/Telegram не подключались.
- Следующая задача: проверить validation границы имени ASF для пустых и некорректных типов значений и покрыть их изолированным тестом, если контракт позволяет.

## P0-07 — ASF command validation boundaries
- Статус: DONE
- Результат: регрессионная проверка подтверждает, что команды `2fa` и `2faok` отклоняют разделитель команд, перевод строки, пустое имя и `None` до IPC. Текущая read-only команда ASF status также прошла соседнюю регрессионную проверку.
- Изменённые файлы: `tests/test_steam_asf.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_steam_asf.py tests/test_asf_status_command.py` — 8 passed; `git diff --check` по связанным файлам — exit 0. Реальные IPC вызовы не выполнялись.
- Следующая задача: P0-01 остаётся BLOCKED для реальной отправки до ручной проверки независимого Steam recipient; продолжать только локально проверяемые P0/P1 задачи, не менять существующие заказы.

## P0-03/P0-04 — ручное accepted resolve при сбое ledger
- Статус: DONE
- Результат: добавлен regression test: после проверенного ручного accepted resolve сбой записи ledger оставляет резерв в persisted ledger, но уже списанный товар не появляется в cache повторно; повтор команды завершает ledger и сохраняет tombstone asset ID. Production-код не менялся.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "fpofferresolve_accepted_retry_after_ledger_save_failure or fpofferresolve_returned_retry_after_ledger_save_failure"` — 2 passed, 311 deselected; `git diff --check` по связанным файлам — exit 0.
- Следующая задача: продолжить локальный аудит безопасных retry/state transitions; реальные recipient verification и acceptance остаются ручным gate.

## P0-01 — isolated recipient gate regression audit
- Статус: DONE (локальная safety gate); real recipient review: BLOCKED на независимое ручное подтверждение.
- Результат: повторно проверены блокировка offer без independent expected ID, отказ при несовпадении, admin attestation без отправки offer и условия ручного accepted resolve. Продукционные данные и существующие заказы не загружались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_without_independent_expected_recipient_is_blocked_before_network or send_trade_offer_wrong_expected_recipient_is_rejected_before_network or fpreceiver_records_independent_admin_attestation_without_sending_offer or fpofferresolve_accepted_cannot_bypass_recipient_review or fpofferresolve_accepts_recipient_review_only_with_full_matching_evidence"` — 6 passed, 307 deselected; `git diff --check` — exit 0.
- Следующая задача: продолжить оставшиеся локально проверяемые переходы заказа/резерва; реальные recipient review, acceptance и автовыдача не выполняются без ручного gate.

## P2 — FunPay lot-to-product binding audit
- Статус: BLOCKED
- Результат: проверен фактический payment path. Он принимает только trusted author=0 system event, извлекает order number, число сетов и количество, затем создаёт ledger record; достоверный FunPay lot/listing ID в этом пути не извлекается и поле Product не содержит подтверждённой связи с FunPay lot. Связать товар или склад с конкретным lot без нового авторитетного идентификатора нельзя; данные и лоты не менялись.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only инспекция `bot.py`, `funpay_orders.py`, `product_model.py`, `services/funpay_order_service.py`; runtime и FunPay не запускались.
- Следующая задача: продолжать независимую локальную проверку P4/P5 либо P2, не назначая отсутствующий lot ID по догадке.

## P1/P5 — reconcile architecture backup description
- Статус: DONE
- Результат: исправлено устаревшее утверждение, будто защищённый runtime backup/restore вовсе не реализован. Архитектура теперь отличает updater backup deployment-файлов от ручного encrypted offline инструмента и указывает, что live runtime backup/restore не проверялись.
- Изменённые файлы: `docs/ARCHITECTURE.md`, `CODEX_PROGRESS.md`.
- Проверки: сверено с `runtime_backup.py` и `docs/RUNTIME_BACKUP_RESTORE.md`; поиск подтверждает отсутствие старого утверждения; `git diff --check` — exit 0. Тесты не запускались: исправлена только документация.
- Следующая задача: продолжить локальный P4/P5 аудит; FunPay lot-to-product binding требует достоверного lot ID и остаётся BLOCKED.

## P4 — keep `/ai` consultant free of Steam session requests
- Статус: DONE
- Результат: команда `/ai` больше не читает `steamLoginSecure` и не вызывает сетевую проверку Steam-сессии ради рекомендаций. Steam отображается как `НЕИЗВЕСТНО`, поскольку локальное наличие cookie не подтверждает её действительность. Остальные команды проверки Steam-сессии не менялись.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_ai_consultant.py tests/test_panel_status_commands.py` — 47 passed; регрессионный тест запрещает чтение `SESSION_FILE` и сетевой helper в `/ai`; `git diff --check` — exit 0. Бот и Steam не запускались.
- Следующая задача: продолжить независимую read-only проверку P4/P5; FunPay lot binding и внешняя recipient review остаются заблокированными на достоверные внешние данные/операторскую сверку.

## P2/P0 — align roadmap status with verified local gates
- Статус: DONE
- Результат: roadmap теперь отличает реализованные локальные safeguards/read-only модули от live readiness: текущий Steam recipient mismatch требует ручного review (NO-GO), а FunPay payment path не даёт достоверного lot ID для привязки order/product/stock. Убрано обобщённое утверждение о завершённости всего P2.
- Изменённые файлы: `docs/ROADMAP.md`, `CODEX_PROGRESS.md`.
- Проверки: утверждения сверены с `docs/LAUNCH_READINESS_CHECKLIST.md`, `docs/CURRENT_STATE.md`, `bot.py` и P2 lot mapping audit; `git diff --check` — exit 0. Тесты не запускались: документационное изменение.
- Следующая задача: продолжить безопасный P4/P5 аудит; внешние recipient/lot evidence остаются необходимыми для соответствующих live-гейтов.

## P4 — verify customer card-delivery FAQ against voucher flow
- Статус: DONE (аудит; исправления не требуются)
- Результат: проверены кнопка `Как получить карточки?`, генерация ваучеров `SET<n>-...` и обработчик ввода. Инструкция о ваучере и Trade URL соответствует текущему клиентскому Telegram-потоку: код может быть отправлен отдельно, затем принимается Trade URL. Текст FAQ не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only сверка `bot.py` (FAQ, генерация ваучера и обработчик); сетевых/торговых операций не выполнялось.
- Следующая задача: продолжить локальный P4/P5 аудит; не менять подтверждённый ваучерный FAQ без новой фактической причины.

## P0-01 — state recipient precondition in README
- Статус: DONE
- Результат: описание возможности Steam offer теперь явно говорит, что отправка возможна только при independently verified expected recipient ID и fail-closed блокируется без него.
- Изменённые файлы: `README.md`, `CODEX_PROGRESS.md`.
- Проверки: формулировка сверена с локальным recipient gate в `bot.py`/`services/steam_offer_service.py` и NO-GO readiness docs; `git diff --check` — exit 0. Тесты не запускались: документационная правка.
- Следующая задача: продолжить P5/P4 read-only аудит; live recipient review и lot mapping остаются ручными/внешними гейтами.

## P5 — revalidate updater manifest after local application changes
- Статус: DONE
- Результат: локальная import-closure проверка подтверждает покрытие текущих `bot`/watchdog dependencies; runtime backup tool и runbook включены как обязательные deployment paths; runtime state и credentials исключены из manifest. Подтверждённого пропуска файлов после изменений не найдено.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 9 passed; `git diff --check` — exit 0. Updater и runtime не запускались.
- Следующая задача: продолжить P4/P5 audit; проверенный FAQ знаний и FunPay lot ID mapping требуют внешних подтверждённых данных, live recipient review остаётся операторским gate.

## P4 — distinguish implemented consultant from future FAQ work
- Статус: DONE
- Результат: roadmap теперь описывает только реализованный deterministic read-only консультант как текущую возможность. Verified FAQ, ответы покупателям на базе каталога и AI-маршрутизация сложных вопросов помечены как будущие; указано, что проверенного FAQ-источника пока нет и обычный Telegram handoff отдельный.
- Изменённые файлы: `docs/ROADMAP.md`, `CODEX_PROGRESS.md`.
- Проверки: формулировки сверены с `ai_consultant.py`, `/ai` handler, отсутствием FAQ data source в tracked code/docs и существующими buyer handoff путями; `git diff --check` — exit 0. Тесты не запускались: документационная правка.
- Следующая задача: продолжить локальный P4/P5 аудит; verified FAQ и external buyer/lot evidence остаются необходимыми для отложенных функций.

## P0-02/P0-03 — serialize FunPay voucher writers with delivery
- Статус: PARTIAL; shared cross-platform ledger race remains BLOCKED by the no-Playerok-change constraint.
- Результат: FunPay code generation now re-reads and saves `vouchers.json` under `delivery_lock`; FunPay `/reset` also re-reads, re-authorizes, and re-checks the live voucher while holding that lock. These paths no longer overwrite current delivery state from stale snapshots. Playerok generation/reset branches remain on their existing unlocked behavior and were regression-tested. Because both platforms share `vouchers.json`, a concurrent Playerok write can still race with a FunPay delivery; fully serializing that writer would modify Playerok handling, which is outside the authorized scope.
- Изменённые файлы: `bot.py`, `tests/test_pin_delivery.py`, `CODEX_PROGRESS.md`.
- Проверки: before the fix, two synthetic concurrent-state tests failed by observing a single unlocked read and an unsafe reset; after the fix, `py -3 -m pytest -q tests/test_pin_delivery.py` — 13 passed; `git diff --check` — exit 0. All state and delivery calls were mocks; no bot, order, Steam, FunPay, or Playerok operation ran.
- Следующая задача: continue independent P4/P5 work; shared voucher-file serialization across a Playerok writer remains blocked until Playerok changes are authorized.

## P0-02/P0-03 — serialize cold-start voucher recovery
- Статус: DONE для recovery; shared Playerok/FunPay ledger race остаётся BLOCKED.
- Результат: cold-start recovery теперь читает `vouchers.json`, переводит зависшие `sending` ваучеры в `uncertain` и сохраняет их под `delivery_lock`, согласованно с обработчиком выдачи. Это закрывает окно, когда recovery могло сохранить устаревший снимок одновременно с новой выдачей. Playerok writer paths не изменялись.
- Изменённые файлы: `bot.py`, `tests/test_pin_delivery.py`, `tests/test_funpay_orders.py`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pin_delivery.py` — 14 passed; focused restart/recovery tests в `tests/test_funpay_orders.py` — 2 passed, 311 deselected; в `tests/test_telegram_update_handoff.py` — 4 passed, 29 deselected; `git diff --check` — exit 0. Runtime и внешние сервисы не запускались.
- Ограничение: Playerok generation/reset остаются незаблокированными writers того же `vouchers.json` согласно запрету менять Playerok; cross-platform stale write всё ещё возможен.
- Следующая задача: продолжить независимую P4/P5 работу; полный shared-file writer serialization не выполнять, пока это требует изменения Playerok.

## P0-02/P0-03 — serialize first-admin bootstrap with voucher delivery
- Статус: DONE для bootstrap writer.
- Результат: когда `/start` назначает первого администратора, handler теперь перечитывает `vouchers.json` под `delivery_lock` и сохраняет только при всё ещё пустом `admin_id`; состояние ваучеров из актуального снимка сохраняется. Регрессия с параллельным `sending` состоянием падала до фикса и теперь проходит. Playerok generation/reset code paths не менялись.
- Изменённые файлы: `bot.py`, `tests/test_win_autostart.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_win_autostart.py -k "start_"` — 18 passed, 7 deselected; `py -3 -m pytest -q tests/test_pin_delivery.py` — 14 passed; `git diff --check` — exit 0.
- Следующая задача: продолжить независимую P4/P5 работу; известная межплатформенная stale-write гонка остаётся из-за немодифицируемых по текущему заданию Playerok writer paths в общем `vouchers.json`.

## P5 — reject backup symlinks during restore
- Статус: DONE
- Результат: `restore_backup` теперь отклоняет backup path, являющийся symlink, до разрешения пути. Ранее `resolve()` снимал ссылку перед вызовом существующей проверки в `_decrypt_backup`, обходя запрет, который соблюдался командами verify/create.
- Изменённые файлы: `runtime_backup.py`, `tests/test_runtime_backup.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_runtime_backup.py` — 9 passed; проверка diff выполняется отдельно. Тест использует только временные файлы.
- Следующая задача: продолжить независимый безопасный аудит P0/P4/P5; ручные recipient review и FunPay lot mapping остаются внешними гейтами.

## P5 — update backup test evidence in readiness checklist
- Статус: DONE
- Результат: строка readiness теперь сохраняет исторический результат 8 тестов на 2026-11-28 и указывает свежий результат 9 тестов на 2026-11-29 после добавления symlink-регрессии. Дата остальных исторических проверок не переинтерпретирована.
- Изменённые файлы: `docs/LAUNCH_READINESS_CHECKLIST.md`, `CODEX_PROGRESS.md`.
- Проверки: строка сверена с `tests/test_runtime_backup.py` и фактическим targeted запуском — 9 passed; `git diff --check` — exit 0.
- Следующая задача: продолжить локальный P0/P4/P5 аудит; фактические Steam recipient review и FunPay lot mapping требуют внешних подтверждений.

## P0-01/P2 — recheck Steam recipient gate and low-stock alerts
- Статус: DONE (read-only audit; code changes not indicated)
- Результат: повторно прослежена FunPay-цепочка от URL partner ID до POST: ожидаемый recipient ID проверяется до отправки, финальная FunPay ledger authorization удерживает lock на POST. Проверен low-stock flow: локальный catalog/threshold источник, bounded/validated dedupe state, persist-before-send и подавление неопределённого Telegram retry. Потенциальный oversized `asset_count` не является production input: HTML parser формирует это поле через `len(...)` как `int`; production-дефект не подтверждён.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only просмотр `bot.py`, `services/steam_offer_service.py`, `low_stock_alerts.py`, связанных unit tests и roadmap. Тесты не запускались: code/environment не менялись; ранее релевантные recipient/alert regressions уже зафиксированы в журнале.
- Следующая задача: продолжить локальный P2/P3 аудит; FunPay lot-to-product mapping остаётся заблокированным до появления авторитетного lot ID, а фактический recipient review требует внешней ручной сверки.

## P2 — reject rounded supplier comparison totals
- Статус: DONE
- Результат: сравнение поставщиков теперь использует повышенную временную Decimal precision для точного расчёта с количеством до проверки существующего лимита значащих цифр. Ранее стандартный 28-digit context молча округлял допустимые суммы, когда точный результат превышал лимит (регрессия воспроизведена даже при количестве 2). Теперь такие суммы fail closed.
- Изменённые файлы: `supplier_model.py`, `tests/test_supplier_model.py`, `CODEX_PROGRESS.md`.
- Проверки: новая регрессия падала до изменения (`DID NOT RAISE`); после исправления `py -3 -m pytest -q tests/test_supplier_model.py tests/test_supplier_preview.py` — 57 passed. Все данные синтетические; закупки/сеть не выполнялись.
- Следующая задача: продолжить локальный P2/P3 аудит финансовых расчётов и dry-run границ; live lot/product binding остаётся заблокированным до авторитетного lot ID.

## P2/P3 — round sale fees and profit conservatively
- Статус: DONE
- Результат: комиссия продажи теперь округляется вверх, а остаточная выручка, прибыль и маржа — вниз. Ранее стандартное округление могло уменьшить комиссию на последнем поддерживаемом десятичном разряде и завысить read-only profit. Оба публичных расчёта (`прибыль()` и `рассчитать()`) используют общие helpers и согласованный результат.
- Изменённые файлы: `profit_model.py`, `tests/test_profit_model.py`, `CODEX_PROGRESS.md`.
- Проверки: новая high-precision regression падала до исправления на комиссии `...5154` вместо консервативного `...5155`; `py -3 -m pytest -q tests/test_profit_model.py tests/test_pricing_model.py tests/test_supplier_model.py tests/test_supplier_preview.py` — 97 passed. Сетевых/торговых операций не выполнялось.
- Следующая задача: продолжить локальный аудит расчёта себестоимости, комиссий и dry-run границ; реальная pricing/lot operation остаётся запрещена без отдельного разрешения.

## P2 — preserve exact financial aggregates within supported precision
- Статус: DONE
- Результат: финансовая аналитика суммирует explicit records в повышенном Decimal-контексте, нормализует точные результаты и блокирует отчёт, если итог или supplier aggregate превышает поддерживаемые 28 значащих цифр/денежный диапазон. До исправления 100 допустимых строк давали округлённую выручку `123.4567890123456789012345683` вместо точной `123.4567890123456789012345678`; 101 строка теперь блокируется как неподдерживаемая точность. Отдельная проверка экстремального нулевого exponent не подтвердила проблему: общий валидатор уже её отклоняет.
- Изменённые файлы: `financial_analytics.py`, `tests/test_financial_analytics.py`, `CODEX_PROGRESS.md`.
- Проверки: регрессия на прежнем коде получила округлённый неверный итог; после исправления `py -3 -m pytest -q tests/test_financial_analytics.py tests/test_financial_preview.py` — 19 passed. Использованы только синтетические записи; production-данные не читались.
- Следующая задача: продолжить локальный аудит P2/P3 dry-run вычислений; реальные финансовые записи, цены и площадки не менялись.

## P3 — enforce price-change cap before lossy subtraction
- Статус: DONE
- Результат: percentage guard теперь вычисляет абсолютную разность цен с precision, достаточной для поддерживаемого диапазона, затем округляет рассчитанный процент вверх перед сравнением с cap. Ранее падение с `1e27` до `1e-1000` показывало значение ровно на лимите `99.99999999999999999999999999%` и пропускало dry-run, хотя точное изменение превышало cap. В profit helper канонизирован отрицательный ноль после округления вниз, чтобы безубыточность показывалась как `0`.
- Изменённые файлы: `pricing_model.py`, `tests/test_pricing_model.py`, `profit_model.py`, `tests/test_profit_model.py`, `CODEX_PROGRESS.md`.
- Проверки: новая regression падала до изменения (возвращался `dry_run` вместо остановки); финальная связанная проверка `py -3 -m pytest -q tests/test_profit_model.py tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_supplier_model.py tests/test_supplier_preview.py` — 108 passed. Изменение цен/лотов и внешние операции не выполнялись.
- Следующая задача: продолжить локальный P2/P3 dry-run аудит; реальные цены и лоты не менялись.

## P3 — preserve minimum-price floors across combined costs
- Статус: DONE (regression coverage; no production defect found)
- Результат: добавлены высокоточные инвариантные тесты для minimum-margin и target-profit floors при нескольких cost components, fixed sale fee и high-precision sale commission. Независимый Decimal-100 пересчёт подтвердил, что floor не ниже заявленной цели.
- Изменённые файлы: `tests/test_profit_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_profit_model.py tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_supplier_model.py tests/test_supplier_preview.py` — 110 passed; тесты используют только синтетические денежные значения.
- Следующая задача: продолжить локальную проверку P2/P3 финансовых и dry-run границ, не выполнять реальные цены/закупки.

## P2 — prevent rounded-up financial margin
- Статус: DONE
- Результат: финансовый отчёт округляет долю прибыли вниз на поддерживаемой точности, чтобы повторяющаяся дробь не показывала маржу выше точной. Добавлена регрессия для 2/3; обновлено ожидание существующего теста для 110/300.
- Изменённые файлы: `financial_analytics.py`, `tests/test_financial_analytics.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_financial_analytics.py tests/test_financial_preview.py` — 20 passed; `git diff --check` и scoped whitespace check прошли. Использованы только синтетические значения.
- Следующая задача: найти следующую подтверждаемую локальную P2/P3 границу финансовой аналитики или предпросмотра; не менять реальные цены, закупки или заказы.

## P2 — verify one- and five-set stock selection
- Статус: DONE (existing behavior verified)
- Результат: локальный подбор карточных наборов уже проверяет атомарность запросов на 1 и 5 наборов и отказывает целиком при наличии только 4 наборов на запрос 5; некорректное количество отклоняется до чтения кэша. В текущем коде причины менять поведение не обнаружено.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_steam_inventory.py -k "one_and_five_set_orders or invalid_set_quantities" tests/test_stock_model.py tests/test_stock_adapter_funpay_reservation.py` — 9 passed, 37 deselected; `git diff --check` прошёл. Тесты используют локальные синтетические кэши.
- Следующая задача: продолжить точечный аудит P2 учёта доступного и зарезервированного остатка, не выполнять реальные выдачи.

## P2 — exclude wrapped FunPay ledger reservations in stock status
- Статус: DONE
- Результат: read-only `/stock_status` передавал полный ledger в фильтр, ожидающий плоский словарь заказов. При ledger без верхнеуровневого `consumed_asset_ids` один и тот же набор показывался одновременно доступным и зарезервированным. Сводка теперь передаёт `ledger["orders"]`; добавлен регрессионный тест.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: новая регрессия до исправления падала (панель показывала 1 доступный и 1 зарезервированный сет); `py -3 -m pytest -q tests/test_panel_status_commands.py` — 42 passed; `git diff --check` и scoped whitespace check прошли. Steam/ledger использовались только через синтетические данные и mocks.
- Следующая задача: продолжить проверку путей восстановления доступного остатка и резервов на холодном старте; реальные заказы и склад не читать и не изменять.

## P2 — prevent rounded gross profit in product model
- Статус: DONE
- Результат: `Product.profit` теперь вычитает цены с точностью, покрывающей допустимый диапазон exponent, и отклоняет точный результат с неподдерживаемой значащей точностью вместо возврата округлённой прибыли. Синтетический пример `1e27 - 1e-27` в обычном Decimal context терял себестоимость и возвращал `1e27`; ограниченное свойство теперь fail-closed.
- Изменённые файлы: `product_model.py`, `tests/test_product_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_product_model.py tests/test_product_catalog.py` — 42 passed; ручной локальный Decimal-пример подтвердил старый округлённый ответ и новый `ValueError`; `git diff --check` и scoped whitespace check прошли. Только синтетические цены.
- Следующая задача: продолжить P2/P3 проверки товарной себестоимости и маржи без изменения реальных цен, закупок или количества.

## P2/P3 — make profit calculations independent of caller Decimal precision
- Статус: DONE
- Результат: расчёты в `profit_model.py` теперь задают явно поддерживаемую значащую точность во всех локальных Decimal-контекстах, сохраняя направленное округление. Внешний код с `Decimal` precision=6 больше не меняет рассчитанные комиссию, прибыль, маржу, минимальную цену или полный pricing dry-run. Добавлены regressions для продаж, margin floor, сравнения поставщиков, финансовой аналитики и price preview.
- Изменённые файлы: `profit_model.py`, `pricing_model.py`, `financial_analytics.py`, `tests/test_profit_model.py`, `tests/test_pricing_model.py`, `tests/test_supplier_model.py`, `tests/test_financial_analytics.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_profit_model.py tests/test_pricing_model.py tests/test_pricing_preview_command.py` — 54 passed; после ambient-context regressions `py -3 -m pytest -q tests/test_financial_analytics.py tests/test_financial_preview.py tests/test_profit_model.py tests/test_supplier_model.py` — 68 passed и `py -3 -m pytest -q tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_profit_model.py` — 55 passed; `git diff --check` и scoped whitespace check прошли. Только синтетические денежные значения.
- Следующая задача: продолжить аудит financial/pricing API boundaries; реальные цены не менялись.

## P2/P3 — isolate intentional rounding from caller Decimal traps
- Статус: DONE
- Результат: денежные helpers в `profit_model.py`, процентный guard в `pricing_model.py` и округляемые отношения в `financial_analytics.py` больше не наследуют `Inexact`/`Rounded` traps вызывающего контекста. До исправления минимальная цена, price preview и отчётная маржа отдельно воспроизводимо падали на таких traps. Остальные traps не отключались.
- Изменённые файлы: `profit_model.py`, `pricing_model.py`, `financial_analytics.py`, `tests/test_profit_model.py`, `tests/test_pricing_model.py`, `tests/test_financial_analytics.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_profit_model.py tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_financial_analytics.py tests/test_financial_preview.py tests/test_supplier_model.py` — 104 passed; отдельный синтетический вызов supplier comparison с включёнными rounding traps прошёл; `git diff --check` и scoped whitespace check прошли.
- Следующая задача: продолжить аудит высокоточных финансовых границ; реальные цены, закупки и остатки не менялись.

## P2/P3 — audit supported monetary-range edges
- Статус: DONE (no additional defect confirmed)
- Результат: повторно проверены пределы shared Decimal validator, суммирование себестоимости вверх, продажная комиссия вверх, выручка/прибыль вниз, деление цены вверх и точность маржи. Подтверждённые пути либо сохраняют направленное округление, либо отклоняют итог за пределами 28 значащих цифр/денежного диапазона. Нового исправления не потребовалось.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: опирается на неизменившееся после прошлого прогона покрытие — `tests/test_profit_model.py`, `tests/test_pricing_model.py`, `tests/test_financial_analytics.py`, `tests/test_supplier_model.py` (104 passed в связанном наборе); код после этого прогона не менялся. Реальные финансовые значения не читались.
- Следующая задача: продолжить незакрытую P2 сверку каталога и складских отчётов; FunPay lot-to-product binding остаётся заблокированным без авторитетного lot ID.

## P2 — verify catalog quantity is distinct from Steam stock
- Статус: DONE (existing safeguards verified)
- Результат: `/stock_status` labels Steam full sets, FunPay reservations and local catalog quantity separately; `/catalog` explicitly states local quantity is not synchronized with Steam cache or PIN delivery. Threshold warnings use only catalog quantity and state that replenishment was not performed. No misleading mapping or additional code defect was found.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: current implementation read; existing `tests/test_panel_status_commands.py` assertions cover local quantity labels, Steam stock, thresholds, stale/corrupt cache and read-only status. The scoped panel suite previously passed 42 tests; no code changed since that run except the separately tested wrapped-ledger filter correction.
- Следующая задача: continue independent P2 audit of catalog import preview and quantity/audit consistency; no runtime catalog or external lot data access.

## P2 — verify local quantity and supplier preview boundaries
- Статус: DONE (no additional defect confirmed)
- Результат: `/catalog_quantity_set` persists only local catalog metadata, reports audit-write failure separately, and does not call Steam/cache/delivery code. Supplier catalog/import preview remains read-only and performs no catalog, stock, threshold, or audit writes. No new production defect was confirmed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_quantity.py tests/test_catalog_audit.py tests/test_supplier_catalog_command.py` — 23 passed; `git diff --check` and scoped whitespace check passed. Tests use temporary catalogs and mocks; no runtime data or supplier network was accessed.
- Следующая задача: продолжить независимую P2/P4/P5 проверку; FunPay lot mapping still needs an authoritative lot ID.

## P4 — recheck consultant grounding and action boundary
- Статус: DONE
- Результат: `/ai` остаётся admin-only, deterministic и read-only; не читает Steam session и не выполняет торговые/складские действия. Найден и исправлен ложный статус склада: наличие файла кэша больше не обозначает здоровый остаток без проверки содержимого, свежести и резервов; компонент остаётся `НЕИЗВЕСТНО`.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_ai_consultant.py tests/test_panel_status_commands.py -k "ai"` — 17 passed, 31 deselected; регрессия запрещает вызов `os.path.exists` для определения здоровья склада; `git diff --check` и scoped whitespace check прошли.
- Следующая задача: продолжить независимую P5-проверку updater rollback/readiness; updater/runtime не запускать.

## P5 — verify updater rollback and recovery gate
- Статус: DONE (focused verification; no new defect confirmed)
- Результат: обработка неудачного развертывания сохраняет recovery marker и подавляет автоматический рестарт при неполном rollback или невозможности удалить marker; перед установкой создаётся и проверяется файловый backup. Existing dirty-worktree guard remains active. Production updater не запускался.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `pwsh -NoProfile -File tests/test_update_bot_integrity.ps1` — passed (local integrity, backup, rollback, marker); `git diff --check` далее выполняется для журнала. Только временные данные теста.
- Следующая задача: точечно проверить P0-07 права доступа для Telegram callback, начиная с наиболее критичных FunPay/Steam административных обработчиков; не вызывать обработчики против runtime.

## P0-07 — verify Telegram callback authorization
- Статус: DONE (focused audit; no authorization defect confirmed)
- Результат: FunPay order selection, order detail/Steam status, dashboard actions, reply target and updater callbacks require the configured administrator in a private chat; order selection also validates its short-lived admin-bound token before proceeding. Steam profile callback is admin/private-only. Storefront product-detail callback is intentionally public and read-only. Playerok callback was inspected only for context and left unchanged.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_win_autostart.py -k 'callback or admin_navigation or general_admin_routes'` — 3 passed, 22 deselected; static review of callback handlers in `bot.py`; `git diff --check` далее выполняется для журнала.
- Следующая задача: P0-07, проверить admin-only маршрутизацию чувствительных текстовых команд и callback/message boundary без вызова production-обработчиков.

## P0-07 — verify sensitive Telegram message routes
- Статус: DONE (focused audit; no access-control defect confirmed)
- Результат: sensitive admin commands and general admin routes check private-chat context plus configured sender identity; `/start` does not bootstrap admin identity from group messages and only permits the configured private admin. Callback paths and message paths keep distinct Telegram identities. The repository's tests cover the audited guard conditions; no production handler was invoked.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_win_autostart.py -k 'sensitive_admin_message_handlers or funpay_order_admin_commands or general_admin_routes or legacy_admin_handlers or start_does_not_bootstrap_admin_from_group_chat or start_bootstraps_only_configured_private_admin'` — 13 passed, 12 deselected; `git diff --check` далее выполняется для журнала.
- Следующая задача: P0-04, повторно проверить только связку `/fp`, `/fp_status` и `/fp status` на read-only поведении и отсутствие записи Golden Key; искать регрессию, не перепроверяя уже подтверждённые общие status-команды.

## P0-04 — verify FunPay status commands are read-only
- Статус: DONE (focused verification; no defect confirmed)
- Результат: `/fp`, `/fp status`, Telegram-addressed variants and `/fp_status` route to read-only status; unsupported `/fp` arguments do not ping or mutate state. Golden Key status reveals no key fragments and preserves configuration; lot-raise behavior remains disabled in status path. Explicit key setup is separate.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py -k 'fp_commands_are_read_only or readonly_funpay_ping or funpay_status_documented or funpay_status_accepts or funpay_status_rejects or readonly_status_preserves or readonly_status_rejects or key_status_never'` — 14 passed, 27 deselected; `git diff --check` далее выполняется для журнала. Tests use synthetic config and mocks.
- Следующая задача: P0-06, inspect FunPay status/diagnostic network error paths for exception leakage or state mutation; begin with read-only ping tests and existing service wrapper.

## P0-06 — verify FunPay status and diagnostic network failures
- Статус: DONE (focused verification; no error-handling defect confirmed)
- Результат: read-only ping uses a bounded 15-second GET and catches timeout/HTTP/parse errors by exception type, not raw exception text; it does not persist config or post to FunPay. Admin Telegram status HTML-escapes and redacts diagnostics. `/fpdiag` reports exception type without echoing the exception body and performs no order, stock or Steam mutation.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py -k 'readonly_ping_reports_current_connection or fpdiag_reports_exception_type or fpdiag_rejects_non_owner or readonly_status_preserves_error_text'` — 9 passed, 32 deselected; mocked requests only; `git diff --check` далее выполняется для журнала.
- Следующая задача: P0-02, inspect restart/timeout duplicate-offer regression cases in FunPay delivery tests; no production Steam/FunPay requests.

## P0-02 — verify uncertain Steam delivery replay barriers
- Статус: DONE (focused verification; no duplicate-offer defect confirmed)
- Результат: timeout and unknown offer results remain uncertain; durable unconfirmed offer IDs and recipient-unverified orders block replay after restart, and replaying payment/refund or the same trade URL does not issue another offer or free uncertain reservation.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k 'send_trade_offer_request_timeout_is_uncertain or created_unconfirmed_offer_id_is_durable_and_replay_never_posts_again or restart_then_replayed_payment_and_refund_keep_uncertain_reservation or unknown_steam_result_is_durable_and_replay_keeps_reservation_without_retry or missing_recipient_confirmation_enters_review_and_replay_does_not_retry or replayed_trade_url_never_sends_second_offer'` — 13 passed, 300 deselected; mocked Steam calls only; `git diff --check` далее выполняется для журнала.
- Следующая задача: P0-03/P0-04, inspect recovery state transitions for unresolved offer and reservation persistence; avoid changing order records and do not access runtime ledgers.

## P0-03 — verify restart recovery and reservation persistence
- Статус: DONE (focused verification; no recovery defect confirmed)
- Результат: interrupted `sending` orders are quarantined as uncertain before watcher startup; recovery-write failure keeps retries quarantined and reports only safe identifiers; uncertain delivery preserves the reserved asset set across restart/replay. Consumed-asset tombstones remain fail-closed. No runtime ledger was read or changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k 'restart_then_replayed_payment_and_refund_keep_uncertain_reservation or interrupted_funpay_recovery_write_failure_keeps_retry_quarantined or interrupted_funpay_delivery_recovery_preserves_reservation_and_persists_state or filter_reserved_assets_excludes_uncertain_voucher_assets or funpay_cold_start_refuses_to_drop_malformed_consumed_asset_tombstones'` — 3 passed, 310 deselected; `py -3 -m pytest -q tests/test_telegram_update_handoff.py -k 'interrupted_funpay_delivery_is_persisted_as_uncertain or interrupted_funpay_delivery_recovery_preserves_reservation_and_persists_state or interrupted_delivery_recovery_reports_save_failure_without_exposing_pin'` — 4 passed, 29 deselected; isolated fixtures only; `git diff --check` далее выполняется для журнала.
- Следующая задача: P0-01, inspect how independent expected Steam recipient identity is populated and enforced; do not change unresolved order records or enable delivery.

## P0-01 — re-verify recipient validation at the Steam POST boundary
- Статус: DONE (code-path verification); live recipient identity remains operator-confirmed per order
- Результат: recipient IDs normalize Steam Account ID/SteamID64; missing or mismatched expected IDs block before network/session work. FunPay order authorization re-reads persisted order/reservation and recipient values under `funpay_orders_lock` immediately before Steam POST, preventing a ledger change between validation and request. `/fpreceiver` is private-admin-only, requires explicit `CONFIRM_INDEPENDENT`, refuses replacement or post-send changes, and records an audit attestation. The code cannot independently prove the operator's real-world identity evidence; without the attestation, dispatch fails closed. No existing/runtime order was read or changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k 'send_trade_offer_without_independent_expected_recipient_is_blocked_before_network or send_trade_offer_wrong_expected_recipient_is_rejected_before_network or funpay_post_authorization_rejects_changed_recipient_in_ledger or fpreceiver_records_independent_admin_attestation_without_sending_offer or fpreceiver_save_failure_does_not_claim_verification_or_audit_success or fpreceiver_rejects_unsafe_or_unrelated_orders or fpreceiver_never_replaces_an_existing_expected_id or fpreceiver_requires_private_configured_admin or fpreceiver_requires_explicit_attestation_and_valid_id or independently_recorded_recipient_mismatch_blocks_steam_post'` — 16 passed, 297 deselected; mocked network only. `git diff --check -- CODEX_PROGRESS.md` passed.
- Следующая задача: P0-06, inspect Steam offer HTTP/error handling and redaction tests, focusing on unexpected non-JSON responses and auth failures; never issue a real offer.

## P0-06 — verify Steam offer error classification and redaction
- Статус: DONE (focused verification; no unsafe retry path confirmed)
- Результат: request timeout, HTTP 408/409/429, HTTP 5xx and malformed/non-object success responses remain uncertain and are not retried; explicit rejection is reported without exposing raw response data. ASF confirmation failures after offer creation preserve the created offer ID and instruct manual review. No real Steam request was issued.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k 'send_trade_offer_http_408_is_uncertain or send_trade_offer_http_409_is_uncertain or send_trade_offer_http_5xx_is_uncertain_without_parsing_or_retry or send_trade_offer_malformed_success_body_is_uncertain_without_retry or send_trade_offer_http_400_is_definite_rejection or send_trade_offer_request_timeout_is_uncertain_without_retry_or_secret_leak or send_trade_offer_with_explicit_steam_error_is_definite_failure or send_trade_offer_does_not_echo_asf_confirmation_response'` — 11 passed, 302 deselected; mocked HTTP only; `git diff --check` далее выполняется.
- Следующая задача: сверить актуальный журнал/roadmap и выбрать следующую незакрытую безопасную задачу после P0; no runtime/production operations.

## P0-P5 — reconcile remaining safe work against roadmap
- Статус: BLOCKED (remaining work needs authoritative external inputs)
- Результат: current roadmap and progress journal show no additional confirmed code defect that can be safely fixed from local data. Remaining gates are: independent real-world Steam recipient confirmation per order; authoritative FunPay lot-to-product identifier; portable recovery-key/credential contract before protected runtime backup can be safely automated. These values were not inferred, and no runtime records, external accounts, Playerok paths, prices or trade operations were touched.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only comparison of `docs/ROADMAP.md` with latest progress entries; `git diff --check` is run below. No test was appropriate for this status-only reconciliation.
- Следующая задача: resume implementation when one authoritative input becomes available; until then, retain fail-closed recipient and lot-mapping gates.

## P1 — fail closed on unverified recipient in FunPay dry-run diagnostics
- Статус: DONE
- Результат: `/fpdiag` previously treated any latest Trade URL as a checked link and could report a green dry-run despite missing/mismatched independent recipient evidence. The redacted chat summary now exposes only normalized `partner` ID (never URL/token); the risk preflight requires the latest partner to match the expected ID and its admin attestation, with the attestation explicitly bound to that ID. Open manual review and payment-terms mismatch block the preflight. The diagnostic shows a safe match/blocked reason and remains read-only. A stale test assertion expecting a removed stock-mutating helper was corrected to require the reservation-aware read-only counter.
- Изменённые файлы: `bot.py`, `funpay_orders.py`, `funpay_risk.py`, `tests/test_funpay_orders.py`, `tests/test_funpay_risk.py`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_risk.py` — 11 passed; `py -3 -m pytest -q tests/test_funpay_orders.py -k 'funpay_diagnostic_summarizes_order_match_without_exposing_trade_url or funpay_diagnostic_does_not_reuse_old_buyer_url_after_latest_refund or fpreceiver_records_independent_admin_attestation_without_sending_offer or fpreceiver_save_failure_does_not_claim_verification_or_audit_success'` — 4 passed, 309 deselected; `py -3 -m pytest -q tests/test_telegram_update_handoff.py -k 'funpay_chat_diagnostic_is_admin_only_and_read_only'` — 1 passed, 32 deselected; `git diff --check` passed. One initial combined invocation surfaced the stale assertion; after correcting that test to match the read-only contract, all focused checks passed. No network/Steam POST/runtime data accessed.
- Следующая задача: продолжить P1/P2 read-only audit; отдельно проверить, что low-stock notifications не invent stock state or trigger purchasing.

## P2 — verify low-stock notification safety and deduplication
- Статус: DONE (focused verification; no defect confirmed)
- Результат: alerts use only explicit local catalog quantity and configured thresholds, label that external stock is unverified, redact product labels/IDs, cap message/state sizes and batch count, persist the dedupe episode before Telegram send, and suppress retries after an ambiguous send. Corrupt state or persistence failure blocks notification. No purchasing or inventory mutation path exists.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_low_stock_alerts.py` — 18 passed; mocked Telegram only; `git diff --check` далее выполняется.
- Следующая задача: continue a narrow read-only audit of the supplier/catalog preview boundary; no provider credentials or network access.

## P2 — recheck supplier/catalog preview boundaries
- Статус: DONE (read-only source review; no new defect confirmed)
- Результат: supplier import preview validates a unique provider item and explicit mapping/currency, starts local quantity at zero, and has no catalog, stock, threshold, audit, purchase, or payment write path. Catalog rendering bounds rows/messages and redacts provider-controlled fields. The HTTP adapter remains GET-only with redirects disabled, bounded response/time, and type/duplicate validation. No provider credentials or network were used.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: source review; existing isolated evidence in this journal includes supplier HTTP/import preview mock suites (30+63 passed after relevant changes) and financial/model suites; no source changed in this audit, so tests were not repeated. `git diff --check` далее выполняется.
- Следующая задача: P0-05, audit exception logging and Telegram notification paths for raw exception/credential leakage.

## P0-05 — audit FunPay/Steam exception logs and Telegram notices
- Статус: DONE (focused audit; no secret leak confirmed)
- Результат: root log handlers use `RedactingFormatter` over complete formatted records including tracebacks; critical FunPay exception helper logs only exception type. Telegram notices redact dynamic diagnostics, and the inspected attachment validation errors are fixed safe messages. Steam pagination errors returned to the operator are generated from fixed internal strings; request failures use exception type only. No credential or runtime content was printed during this audit.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_log_redaction.py` — 7 passed; `py -3 -m pytest -q tests/test_funpay_orders.py -k 'funpay_exception_log_omits_sensitive_exception_text or funpay_input_notifications_redact_trade_urls_and_bound_untrusted_fields or funpay_buyer_notification_redacts_registered_secret_and_trade_url'` — 3 passed, 310 deselected; `py -3 -m pytest -q tests/test_funpay_readonly_commands.py -k 'fp_set_key_redacts_connection_error_before_telegram_notification or fpdiag_reports_exception_type_without_echoing_exception_or_network_side_effects'` — 2 passed, 39 deselected; mocks/synthetic secrets only.
- Следующая задача: continue code-only security review of startup/watchdog reporting and recovery paths; no production process execution.

## P1 — verify watchdog recovery gate and restart budget
- Статус: DONE (focused verification; no recovery-gate defect confirmed)
- Результат: corrupt/missing heartbeat and invalid restart history fail closed; stale heartbeat restart is bounded, checks the bot mutex, records budget before spawn and rolls it back if process creation fails. Updater recovery marker uses `lstat` and suppresses restart on presence or inspection error; launcher/runtime gates provide a second check. Notifications/logs use fixed reason/type text. No bot, watchdog process, updater, or runtime data was executed/read.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_watchdog_runner.py tests/test_watchdog_model.py tests/test_watchdog_status.py tests/test_telegram_update_handoff.py -k 'watchdog or recovery_marker'` — 44 passed, 29 deselected; mocked process/files only; `git diff --check` далее выполняется.
- Следующая задача: continue focused local verification of remaining P1 startup/recovery contracts; do not launch services or inspect production ledgers.

## P1 — serialize updater deployment with bot startup/runtime
- Статус: DONE
- Результат: closed the race where the updater's process check could pass immediately before a new Python bot started. The bot now owns a shared Windows deployment mutex throughout runtime, with a second recovery-marker check after acquisition. The updater takes the same mutex before backup, recovery marker creation, and file replacement, and releases it on both success and failure before any restart flow. Read-only updater checks remain outside this deployment lock.
- Изменённые файлы: `bot.py`, `update_bot.ps1`, `tests/test_telegram_update_handoff.py`, `tests/test_update_bot_integrity.ps1`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_telegram_update_handoff.py -k 'windows_launcher_and_python_polling_each_hold_single_instance_guards or incomplete_rollback_marker_blocks_launcher_and_watchdog_restarts'` — 2 passed, 31 deselected; `pwsh -NoProfile -File tests/test_update_bot_integrity.ps1` — passed; `git diff --check` — exit 0 (Git emitted existing CRLF-to-LF normalization warnings across dirty files). No bot, updater, Steam, or live transaction was started.
- Следующая задача: continue P1/P2 code-only verification; check backup recovery/credential handling against the documented restore contract without reading or changing runtime secrets/data.

## P1 — refuse raced restore destination in manual runtime backup
- Статус: DONE
- Результат: restore already staged and authenticated all files before publishing, but on POSIX a directory created between the destination check and `os.rename` could be replaced if empty. Publication now uses the platform's atomic no-replace rename (`os.rename` on Windows, `renameat2(RENAME_NOREPLACE)` on Linux or `renamex_np(RENAME_EXCL)` where available); unsupported systems fail closed. Added an isolated regression that creates an empty destination at the publication boundary and proves its contents survive.
- Изменённые файлы: `runtime_backup.py`, `tests/test_runtime_backup.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_runtime_backup.py` — 10 passed; `git diff --check -- runtime_backup.py tests/test_runtime_backup.py CODEX_PROGRESS.md` — exit 0. Synthetic temporary files only; no live runtime or credentials read.
- Следующая задача: continue P1/P2 code-only verification; assess startup deployment mutex coverage and updater integrity tests after this change, without launching the bot/updater.

## P2 — verify local catalog wizard, quantity, and audit isolation
- Статус: DONE (focused review; no new defect confirmed)
- Результат: checked the admin-only catalog wizard and mutation handlers, product validation/atomic local save, and audit log behavior. Catalog quantity is explicitly local metadata; tested handlers do not write order/runtime ledgers, stock reservations, FunPay/Playerok lots, or Steam offers. Persistence failures do not claim a successful catalog save; audit failure is reported as a warning without falsely claiming rollback.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_wizard_command.py tests/test_catalog_command.py tests/test_catalog_audit.py tests/test_product_catalog.py` — 47 passed; tests use isolated fixtures/mocks.
- Следующая задача: P3 read-only review of price proposal calculation and DRY RUN journal/stop controls; never change marketplace prices.

## P3 — verify pricing proposal math, market filters, and dry-run boundary
- Статус: DONE (focused review; no new defect confirmed)
- Результат: reviewed profitability floors and upward rounding, fee/margin validation, price bounds and change caps, emergency stop, explicit competitor filters, admin-only `/pricing_dry_run`, and local proposal journaling. The command uses only operator-supplied values, does not read or write marketplace listings, and does not mutate the product catalog or send trade offers. Aggressive mode remains blocked.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_market_model.py tests/test_market_preview.py` — 54 passed; pure/model and mocked Telegram tests.
- Следующая задача: P2 read-only review of supplier import mapping and quantity-zero behavior, especially duplicate product/source IDs; do not contact providers or import catalog data.

## P0-01 — revalidate independent Steam recipient at POST boundary
- Статус: DONE (code-path verification; real-world operator evidence remains manual)
- Результат: rechecked current entry points from FunPay and voucher delivery. The expected recipient is supplied through the private admin attestation flow and is not extracted from the buyer's Trade URL; IDs normalize Account ID, SteamID64, or `[U:1:...]`. Missing/mismatched IDs are rejected before Steam session/network work. For FunPay, persisted expected ID, stored Trade URL partner and the call authorization are re-read and compared under `funpay_orders_lock` immediately before POST. The voucher path also fails closed when no expected identity is supplied. The code still cannot prove that the operator's external identity check was truthful; live delivery remains gated on that human evidence. No runtime orders were read or changed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_steam_offer_service.py tests/test_funpay_orders.py -k 'normalize_steam or send_trade_offer_without_independent_expected_recipient_is_blocked_before_network or send_trade_offer_wrong_expected_recipient_is_rejected_before_network or funpay_post_authorization_rejects_changed_recipient_in_ledger or fpreceiver_records_independent_admin_attestation_without_sending_offer or fpreceiver_never_replaces_an_existing_expected_id or independently_recorded_recipient_mismatch_blocks_steam_post'` — 10 passed, 310 deselected; mocked requests only.
- Следующая задача: continue P2 read-only supplier import/mapping review; do not contact providers or mutate catalog/stock.

## P2 — verify supplier source IDs and import preview uniqueness
- Статус: DONE (read-only source review; no defect confirmed)
- Результат: the HTTP adapter rejects duplicate supplier item IDs and partial/malformed catalogs; the import preview requires exactly one external ID match, rejects a duplicate local product ID before requesting supplier data, requires explicit matching currency and mapping fields, and always previews local quantity as zero. It has no catalog/stock/audit write path. Existing local source mappings are not treated as proof of a FunPay lot/product binding; authoritative platform lot IDs are still unavailable, so no such relationship was inferred.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: inspected current `supplier_http.py`, `supplier_model.py`, `supplier_preview.py`, and admin command/test paths. Did not repeat supplier suites because these files are unchanged since the prior logged isolated supplier HTTP/import preview runs (30+63 passed); no provider credentials or network were used. `git diff --check` is run below.
- Следующая задача: continue P2 inventory/catalog boundary review; retain the FunPay lot-to-product gate until a trustworthy lot identifier is present in the local event model.

## P2 — verify catalog quantity stays separate from Steam stock and order reservations
- Статус: DONE (focused source review; no new defect confirmed)
- Результат: the generic stock adapter takes available quantity only from the existing Steam inventory counter and leaves unknown dimensions `None`; catalog quantity remains a separate local metadata field. FunPay reservations are counted from persisted reservation records, malformed/duplicate asset allocations fail closed, and uncertain/sent/review reservations remain filtered from available inventory. The current stock model does not infer a FunPay lot/product link.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: inspected `inventory_stock_adapter.py`, `stock_model.py`, `funpay_orders.py`, `services/funpay_service.py` reservation filtering and existing focused tests. No code changed, so previously logged stock model, 1/5-set, and reservation regression suites were not repeated. Runtime inventory/ledger files were not opened. `git diff --check` is run below.
- Следующая задача: retain the P2 FunPay lot-to-product/stock binding as blocked until an authoritative lot ID is present in the local event data; continue independent local work only.

## P2 — fail closed on malformed reservation state containers
- Статус: DONE
- Результат: `filter_reserved_assets` previously replaced malformed order/voucher containers with empty state, failed to hold a voucher marked used when its offer ID was missing, ignored explicit reservation fields in some voucher states, treated unknown/missing order statuses as no reservation, and did not reject asset collisions across orders, vouchers, or sold tombstones. These could expose a reserved/possibly sold asset as available. The projection now fails closed for malformed/unknown state and any cross-allocation collision; it never mutates its input. A separate ledger validator rejects duplicate FunPay reservations/tombstone collisions during ledger load, which also gates delivery authorization before Steam POST. Added regressions. An unrelated stale AST-test fixture was corrected to inject the production `redact_text` dependency; production code was not changed for that failure.
- Изменённые файлы: `funpay_orders.py`, `bot.py`, `tests/test_stock_adapter_funpay_reservation.py`, `tests/test_funpay_ledger_fail_closed.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_ledger_fail_closed.py tests/test_stock_adapter_funpay_reservation.py` — 37 passed; `py -3 -m pytest -q tests/test_funpay_orders.py -k 'filter_reserved_assets or manual_recipient_verification_survives_funpay_ledger_reload or send_trade_offer_without_independent_expected_recipient_is_blocked_before_network or funpay_post_authorization_rejects_changed_recipient_in_ledger'` — 37 passed, 276 deselected; full focused module `py -3 -m pytest -q tests/test_funpay_orders.py` — 313 passed after correcting the stale AST fixture; `py -3 -m pytest -q tests/test_stock_adapter_funpay_reservation.py tests/test_pin_delivery.py tests/test_steam_inventory.py -k 'reservation or one_set or five_sets or duplicate_asset or voucher'` — 42 passed, 20 deselected; `git diff --check` далее выполняется. No production ledger/cache, Steam POST, or real delivery was accessed.
- Следующая задача: inspect voucher-state loading and reservation projection for any other malformed nested-state fail-open paths; no live ledger access or delivery.

## P0-03/P0-04 — refund/completion reservation lifecycle regression audit
- Статус: DONE (focused audit; no production defect confirmed)
- Результат: verified that uncertain/sent orders retain reservations during refund review, and that reserve restoration is gated on explicit safe-return evidence or a no-offer state. Found a contradictory stale test expecting cancelled orders with a persisted reservation to become available, despite the fail-closed stock projection correctly keeping that asset excluded. The test also used nonnumeric fake asset IDs, which intentionally makes the whole projection fail closed. Corrected the fixture to valid numeric IDs, asserted the remaining asset only, and renamed the test to state the safety invariant. No production order or stock data was accessed.
- Изменённые файлы: `tests/test_funpay_refund_regressions.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_funpay_refund_regressions.py tests/test_funpay_orders.py -k 'cancelled_order_with_stale_reservation or refund_save_failure_keeps_persistent_reservation or fprelease_audit_requires_successful_restore_and_ledger_save or fprelease_keeps_reservation_after_uncertain_delivery_is_refunded or fprefundresolve_retry_after_cache_or_ledger_write_failure_is_idempotent'` — 6 passed, 311 deselected; `git diff --check` — exit 0 (only existing CRLF normalization warnings).
- Следующая задача: P1 verify Windows launch and single-instance protection; do not start bot/watchdog.

## P1 — verify updater rollback and backup integrity boundaries
- Статус: DONE (focused review; no defect confirmed)
- Результат: inspected the updater's deployment mutex, local dirty-tree gate, explicit deployment manifest, required-file integrity checks, pre-copy backup SHA-256 comparison, recovery marker, rollback error handling, and restart suppression. Runtime backup is documented as offline and separate from updater backups; its create/verify/restore path authenticates content, refuses overwrite and unsafe paths, and stages restore into a new destination. No updater, restore, runtime credentials, or production files were touched.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `pwsh -NoProfile -File tests/test_update_bot_integrity.ps1` — passed; `py -m pytest -q tests/test_updater_deployment_manifest.py` — 9 passed; `py -m pytest -q tests/test_runtime_backup.py` — 10 passed. Tests use local temporary fixtures. `git diff --check` is run below.
- Следующая задача: P1 verify Windows launch and single-instance protection; do not start bot/watchdog.

## P1 — verify Windows launch and single-instance protection
- Статус: DONE (focused code/test verification; no defect confirmed)
- Результат: confirmed `run_bot.ps1` holds a named mutex across its restart loop and releases it in `finally`; direct Python entry also has its own cross-process mutex, so concurrent bot polling is blocked even when bypassing the launcher. Startup fails closed on an update recovery marker and rechecks after acquiring the updater deployment guard. The scheduled task uses bounded restart attempts. `start.bat` checks the recovery marker before invoking updater/startup, and duplicate ASF startup is skipped when a process is already present. No bot, watchdog, or ASF process was started.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_win_autostart.py tests/test_telegram_update_handoff.py -k 'mutex or launcher or autostart or recovery_marker_gate or recovery_marker_blocks or single_instance'` — 34 passed, 24 deselected; source inspection only for `start.bat` and scheduled-task script. `git diff --check` run below.
- Следующая задача: continue independent P2/P3 work; watchdog verification is already recorded earlier in this journal. The P4 FAQ source is absent and remains blocked pending verified facts.

## P3 — enforce market snapshot invariants for every constructor
- Статус: DONE
- Результат: `СнимокРынка` previously enforced product identity, unique offers, single-currency content, and immutable tuple storage only when created through `собрать_снимок_рынка`; direct construction could bypass those checks, and a caller-provided list could mutate a frozen snapshot afterward. The dataclass now validates the same invariants and copies offers to a tuple. Added regressions for mismatched product and mutable-list aliasing. No real market data, prices, or listing operations were used.
- Изменённые файлы: `market_model.py`, `tests/test_market_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_market_model.py tests/test_ai_consultant.py tests/test_market_history.py tests/test_market_preview.py` — 38 passed; `git diff --check -- market_model.py tests/test_market_model.py CODEX_PROGRESS.md` is run below.
- Следующая задача: P4 checked FAQ/source data remains BLOCKED because the project contains no verified product FAQ facts; continue with an independent local P2/P3/P5 task without inventing product content.

## P4 — verify verified FAQ source availability
- Статус: BLOCKED (source data missing)
- Результат: checked the roadmap, product catalog schema, consultant, project docs, and tests. The catalog contains editable local product metadata but no provenance/verification contract; the consultant is deterministic and read-only. The roadmap explicitly says verified FAQ facts and buyer-answer routing are not implemented because no verified source exists. No FAQ claims were invented or added.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only source review; no test applicable. `git diff --check` is run below.
- Следующая задача: use only an authoritative, verified FAQ source when one exists; meanwhile continue independent safe code work.

## P3 — expose market snapshot timestamp in read-only preview
- Статус: DONE
- Результат: the market preview showed the latest saved price and trend but discarded the persisted timestamp, so the age of displayed data was invisible. Added a bounded-history reader that preserves timestamps and display time in UTC. When explicit filters exclude the newest snapshot, the preview reports the timestamp of the latest snapshot that actually contributes offers. No freshness threshold was invented and no network or listing operation was used.
- Изменённые файлы: `market_history.py`, `market_preview.py`, `tests/test_market_history.py`, `tests/test_market_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_market_history.py tests/test_market_preview.py tests/test_market_model.py tests/test_ai_consultant.py` — 39 passed; `git diff --check` is run below.
- Следующая задача: P5 compare documented storage choices with current code and existing failure/recovery guarantees; no runtime data access or migration.

## P5 — reconcile documented storage with current implementation
- Статус: DONE (read-only architecture review; migration not justified by available evidence)
- Результат: runtime persistence uses atomically replaced JSON files; the bot enforces single-instance operation and applies in-process locks around state transitions. SQLite and FastAPI are not imported or configured. With no safe runtime size/throughput measurements, multi-process requirement, or server-API requirement, those components are not justified now. Corrected two project-context docs that described SQLite and FastAPI as active components; they remain conditional future options.
- Изменённые файлы: `docs/ROADMAP.md`, `docs/PROJECT_CONTEXT.md`, `CODEX_PROGRESS.md`.
- Проверки: inspected `load_json`/`save_json`, storage modules, single-instance guards, and atomic-write tests; source and requirements searches found no SQLite/FastAPI imports or dependencies. `git diff --check -- docs/ROADMAP.md docs/PROJECT_CONTEXT.md` — exit 0 (CRLF normalization warnings only). No runtime files were opened and no migration was run.
- Следующая задача: retain recipient verification, FunPay lot/product binding, and FAQ facts as blocked gates until authoritative external inputs are available; continue other code-only work where a concrete defect is evidenced.

## P3 — regression check for timestamped market previews
- Статус: DONE
- Результат: confirmed the new UTC timestamp line remains compatible with Telegram market preview rendering and pricing model consumers. No external market scan or real price change occurred.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_market_preview_command.py tests/test_pricing_model.py tests/test_market_model.py tests/test_market_preview.py` — 52 passed; targeted `git diff --check` — exit 0 (CRLF normalization warnings only).
- Следующая задача: continue an independent safe roadmap task; do not repeat prior audits of recipient gates, watchdog, updater, supplier preview, or FAQ source absence.

## P0-02/P0-03 — require explicit payment evidence in FunPay event parser
- Статус: DONE
- Результат: `is_paid_order_notification` accepted the generic instruction “переведите товар покупателю” as payment evidence by itself. Since payment registration can reserve inventory after that classifier accepts a system event, an instruction without an explicit payment-success marker could create an unpaid order record and reservation. Removed only that weak marker; actual payment phrases such as “Оплата получена, переведите товар покупателю” remain accepted. Added a regression for the instruction alone. No FunPay messages or order records were accessed.
- Изменённые файлы: `order_parser.py`, `tests/test_order_parser.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_order_parser.py tests/test_funpay_orders.py -k 'only_explicit_payment_confirmation_is_accepted or explicit_paid_order_notification_is_recognized or order_creation_notification_is_not_treated_as_paid or order_number_and_product_description_are_not_payment_proof or extract_paid_order_events_detects_standalone_funpay_payment_alert'` — 5 passed, 315 deselected; `py -m pytest -q tests/test_order_parser.py` — 7 passed; `git diff --check -- order_parser.py tests/test_order_parser.py` — exit 0 (CRLF warning only).
- Следующая задача: continue P0 review only for a separately evidenced payment-state gap; do not repeat established replay/reservation checks or access runtime order data.

## P0-02/P0-03 — block fallback payment records without stable order IDs
- Статус: DONE
- Результат: a paid FunPay event without an authoritative order number previously received a chat-derived `fp-chat-*` key, could enter the normal buyer-input/delivery path, and could not be reliably reconciled by completion/refund events. Such records now persist in manual review with `missing_order_number`, create no stock reservation, are rejected by the buyer-input path, and are blocked again by the pre-POST authorizer. If an explicit order number exists, the authorizer also rejects a mismatch between it and the persisted order key. No existing order, runtime state, or trade was accessed or changed.
- Изменённые файлы: `funpay_orders.py`, `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_funpay_orders.py tests/test_funpay_ledger_fail_closed.py` — 330 passed; `py -m pytest -q tests/test_order_parser.py` — 7 passed; `py -m py_compile bot.py funpay_orders.py order_parser.py` — exit 0; targeted `git diff --check` — exit 0 (CRLF normalization warning only). One earlier focused run exposed a test-fixture mismatch; the fixture was corrected and the full focused FunPay/ledger suite then passed.
- Следующая задача: continue with a separately evidenced code-only P0/P1 issue; authoritative buyer-recipient confirmation and lot/product identity remain gates and must not be inferred from a trade URL or message text.

## P0 — current-worktree regression recheck
- Статус: DONE (verification only)
- Результат: повторно проверена актуальная локальная FunPay ledger/доставка safety suite. Все 330 тестов прошли; сетевые торговые действия и runtime-заказы не запускались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_funpay_orders.py tests/test_funpay_ledger_fail_closed.py` — 330 passed; `git diff --check` — exit 0 (CRLF/LF normalization warnings only).
- Следующая задача: продолжить только после появления нового подтверждённого локального дефекта или авторитетных входных данных для recipient/lot mapping/backup recovery; сохранять текущие fail-closed gates.

## P0/P1 — align FunPay watcher source check with current message sanitizer
- Статус: DONE
- Результат: интеграционный прогон выявил один устаревший статический тест: он требовал прежний inline-вызов `compact_funpay_text`, тогда как watcher уже использует `_safe_funpay_buyer_text`, который удаляет Steam trade URL, применяет redaction и ограничивает текст 900 символами. Обновил assertion под текущий путь и добавил прямую проверку лимита; production-код менять не потребовалось.
- Изменённые файлы: `tests/test_telegram_update_handoff.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: до исправления полный `py -m pytest -q` — 1 failed, 1255 passed (только устаревший assertion); после исправления — 1256 passed; targeted `git diff --check -- tests/test_telegram_update_handoff.py tests/test_funpay_orders.py` — exit 0 (CRLF warning only). Реальные API и Telegram отправки не вызывались.
- Следующая задача: продолжить работу по независимому безопасному пункту P1/P2; recipient confirmation, authoritative FunPay lot mapping и ручное разрешение runtime backup restore остаются внешними gates.

## P2 — enforce shared monetary bounds during catalog wizard input
- Статус: DONE
- Результат: catalog wizard accepted finite prices outside the product model's supported Decimal range, advancing the draft until final Product construction failed. Price input now uses the shared monetary-range validator, so invalid exponent/precision is rejected at the current step and the draft remains recoverable.
- Изменённые файлы: `catalog_wizard.py`, `tests/test_catalog_wizard.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_catalog_wizard.py tests/test_catalog_wizard_command.py tests/test_product_model.py tests/test_product_catalog.py` — 50 passed; `py -m py_compile catalog_wizard.py` — exit 0; targeted `git diff --check` — exit 0.
- Следующая задача: continue with an independent local P2/P3 issue; do not infer real platform lot/product identity from catalog metadata.

## P2 — reject supplier catalog prices outside shared monetary bounds
- Статус: DONE
- Результат: normalized `ТоварПоставщика` accepted finite prices that violated the common product/comparison Decimal limits, allowing an out-of-range item to be reported as a successful supplier catalog. It now applies the shared monetary validator; the HTTP adapter consequently reports the whole catalog as failed without partial products. Added regressions for exponent and precision overflow at model and HTTP boundaries.
- Изменённые файлы: `supplier_model.py`, `tests/test_supplier_model.py`, `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_supplier_model.py tests/test_supplier_http.py tests/test_supplier_preview.py tests/test_decimal_limits.py tests/test_product_model.py` — 107 passed; `py -m py_compile supplier_model.py supplier_http.py` — exit 0; targeted `git diff --check` — exit 0 (CRLF warnings only). HTTP is mocked; no provider connection, import, or purchase occurred.
- Следующая задача: continue with an independent local P2/P3 issue; retain manual gates for authoritative platform identity and all purchases/listing mutations.

## P3 — enforce shared monetary bounds for market offer prices
- Статус: DONE
- Результат: `РыночноеПредложение` accepted finite prices outside the common product/pricing Decimal contract. Market offers now reject values beyond the shared exponent or significant-digit range at construction, before they enter snapshots or dry-run calculations.
- Изменённые файлы: `market_model.py`, `tests/test_market_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_market_model.py tests/test_market_history.py tests/test_market_preview.py tests/test_purchase_preview.py tests/test_pricing_model.py tests/test_decimal_limits.py` — 73 passed; `py -m py_compile market_model.py` — exit 0; targeted `git diff --check` — exit 0 (CRLF warnings only).
- Следующая задача: audit bounded work for local purchase-preview inputs; never execute the proposed purchase.

## P2/P3 — bound purchase dry-run quantity and aggregate value
- Статус: DONE
- Результат: purchase preview expanded selected quantities into a repeated-object list without an upper bound, and did not reject an aggregate cost outside the supported monetary range. The requested quantity is now capped at 10,000 units for this materialized preview; total cost, total profit, and per-unit profit fail closed when outside the shared monetary range. This is preview-only; no purchase or provider call is made.
- Изменённые файлы: `purchase_preview.py`, `tests/test_purchase_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_purchase_preview.py tests/test_purchase_preview_text.py tests/test_market_model.py tests/test_pricing_model.py tests/test_decimal_limits.py` — 68 passed; `py -m py_compile purchase_preview.py` — exit 0; targeted `git diff --check` — exit 0 (CRLF warnings only).
- Следующая задача: continue with independent bounded-input audits in read-only preview models; do not execute purchase or listing operations.

## P3 — validate purchase-preview monetary limits against shared bounds
- Статус: DONE
- Результат: purchase preview constraints previously accepted finite but out-of-range max price, budget, minimum profit, and recorded spending values. Added a dedicated bounded-money validator for those fields while keeping the distinct rating validator unchanged.
- Изменённые файлы: `purchase_preview.py`, `tests/test_purchase_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_purchase_preview.py tests/test_purchase_preview_text.py tests/test_pricing_model.py tests/test_decimal_limits.py` — 63 passed; `py -m py_compile purchase_preview.py` — exit 0; targeted `git diff --check` — exit 0 (CRLF warnings only).
- Следующая задача: continue with an independent read-only model boundary review; all live purchase and price changes remain disabled.

## P2 — bound replenishment cost inputs and calculated total
- Статус: DONE
- Результат: the replenishment calculator accepted finite unit costs/budgets outside the shared monetary range and could return an aggregate cost beyond that range. Both inputs and the computed total now fail closed under the common Decimal limits. Stock quantities and thresholds remain integer-domain values and no arbitrary quantity limit was introduced here.
- Изменённые файлы: `replenishment_model.py`, `tests/test_replenishment_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_replenishment_model.py tests/test_replenishment_preview.py tests/test_stock_model.py tests/test_stock_thresholds.py tests/test_decimal_limits.py` — 32 passed; `py -m py_compile replenishment_model.py` — exit 0; targeted `git diff --check` — exit 0 (CRLF warnings only).
- Следующая задача: continue with another independent read-only P2/P3 boundary only if a concrete contract gap is found; no real procurement, stock mutation, or price change.

## P2/P3 — integrated regression after bounded-input fixes
- Статус: DONE (verification only)
- Результат: full local suite passed after catalog wizard, supplier catalog, market offer, purchase preview, and replenishment monetary-bound changes. No live API, bot process, real purchase, price change, or stock mutation was run.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q` — 1290 passed; full `git diff --check` — exit 0 (line-ending normalization warnings only).
- Следующая задача: continue autonomous code-only work on a separately evidenced issue; external recipient and lot identity gates remain unresolved.

## P0/P2 — redact catalog-controlled fields in replenishment Telegram preview
- Статус: DONE
- Результат: replenishment preview HTML-escaped product names and IDs but did not pass them through the shared credential redactor, unlike the low-stock notification path. It now redacts both fields before HTML escaping; added a synthetic registered-secret regression.
- Изменённые файлы: `replenishment_preview.py`, `tests/test_replenishment_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_replenishment_preview.py tests/test_replenishment_model.py tests/test_log_redaction.py` — 24 passed; `py -m py_compile replenishment_preview.py` — exit 0; targeted `git diff --check` — exit 0 (CRLF warnings only).
- Следующая задача: continue with an independent local P0/P2 boundary review; do not read runtime stock or order data.

## P0/P2 — redact stock-threshold product IDs in Telegram commands
- Статус: DONE
- Результат: `/stock_thresholds` and the set/remove success confirmations HTML-escaped product IDs but did not apply the shared credential redactor. All three Telegram output paths now redact IDs before escaping; a synthetic registered-secret regression covers status and both command confirmations.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_panel_status_commands.py -k 'stock_threshold'` — 3 passed, 40 deselected; `py -m py_compile bot.py` — exit 0; targeted `git diff --check` — exit 0 (CRLF warning only). Only mocked Telegram was used.
- Следующая задача: continue with an independent local P0/P2 secret-output review; do not expose credentials or access live runtime values.

## P0/P2 — redact local catalog metadata in Telegram views and acknowledgements
- Статус: DONE
- Результат: catalog-controlled names, IDs, categories, currencies, and audit labels were HTML-escaped but several Telegram views/command confirmations did not apply the shared registered-secret redactor. Added `_safe_html_text` (redaction before escaping) and used it in catalog/pricing/audit/stock summaries and local catalog mutation confirmations. Stored catalog/config values are unchanged. A regression checks secret-bearing catalog display and quantity acknowledgement.
- Изменённые файлы: `bot.py`, `tests/test_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: first test collection caught an indentation error in the edited remove acknowledgement; corrected before continuing. Then `py -m py_compile bot.py` — exit 0; `py -m pytest -q tests/test_catalog_command.py tests/test_catalog_audit_command.py tests/test_catalog_price.py tests/test_catalog_remove.py tests/test_catalog_wizard_command.py tests/test_panel_status_commands.py` — 73 passed; targeted `git diff --check` — exit 0 (CRLF warnings only). Telegram was mocked; no runtime catalog was read or written.
- Следующая задача: continue with a separately evidenced secret-output path; do not inspect runtime data or print credentials.

## P0/P2 — full suite after local metadata redaction
- Статус: DONE (verification only)
- Результат: integrated full suite passed after applying redaction to catalog-controlled Telegram outputs. No live Telegram calls or runtime data access occurred.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q` — 1294 passed; full `git diff --check` — exit 0 (line-ending normalization warnings only).
- Следующая задача: continue local security review without touching Playerok or real commerce flows.

## P0-02 — повторные события, timeout и recovery повторно проверены
- Статус: DONE (verification only)
- Результат: в проверенном FunPay пути запись `sending` блокирует конкурентный повтор; повторный Trade URL не создаёт второй offer; timeout/неопределённый ответ и прерывание при перезапуске переводят операцию в fail-closed состояние с сохранением резерва. Новый подтверждённый дефект не обнаружен; production-код не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: шесть выбранных тестов по повторному событию, timeout, перезапуску и резерву — 13 passed; `git diff --check` — см. результат последующего запуска.
- Следующая задача: продолжить независимый безопасный аудит локальных P0/P1 участков, сохраняя запрет на реальные операции.

## P3 — повторная проверка price DRY RUN
- Статус: DONE (verification only)
- Результат: `/pricing_preview` и `/pricing_dry_run` считают предложение локально; dry-run пишет только локальную запись аудита. В покрытых тестами ветках каталог, цены/лоты, ledger и Steam offer не изменяются; ошибка сохранения журнала явно отражается оператору. Новый дефект не обнаружен.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_catalog_audit.py` — 43 passed; `git diff --check` — exit 0 (только предупреждения нормализации CRLF).
- Следующая задача: продолжить P1/P2 безопасную статическую проверку, не выполняя live операции.

## P1 — нормализовать ошибки чтения зашифрованного backup
- Статус: DONE
- Результат: ZIP member CRC/decompression/unsupported-codec ошибки теперь преобразуются в безопасный `RuntimeBackupError`, который CLI обрабатывает без traceback и раскрытия путей. Добавлен regression на AES-GCM-аутентифицированный архив с повреждённым CRC; до изменения он воспроизводил необработанный `zipfile.BadZipFile`. Проверялся только временный синтетический архив.
- Изменённые файлы: `runtime_backup.py`, `tests/test_runtime_backup.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_runtime_backup.py tests/test_updater_deployment_manifest.py` — 20 passed; `py -m py_compile runtime_backup.py` — exit 0; `git diff --check` — exit 0 (предупреждения нормализации CRLF).
- Следующая задача: продолжить P1/P2 code-only проверку; реальные runtime backup/restore не запускать.

## P2/P0 — redact registered secrets in the public storefront
- Статус: DONE
- Результат: storefront товарные поля и эхо поискового запроса теперь проходят redaction перед HTML escaping; redaction запроса выполняется до casefold-представления. Кнопка не передаёт product ID, если redactor распознаёт в нём секрет; названия кнопок также очищаются. Каталог и склад не изменяются.
- Изменённые файлы: `storefront_preview.py`, `bot.py`, `tests/test_storefront_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_storefront_preview.py tests/test_catalog_command.py` — 31 passed; `py -m py_compile storefront_preview.py bot.py` — exit 0; `git diff --check` — exit 0 (предупреждения CRLF).
- Следующая задача: продолжить независимую проверку P1/P2; реальный FunPay lot mapping остаётся неподтверждённым и не должен выводиться из текста события.

## P2 — block claims of verified FunPay lot-to-stock mapping
- Статус: BLOCKED (требуется авторитетный контракт события/lot ID)
- Результат: локальный payment path определяет набор и quantity текстовым парсером; при отсутствии quantity используется значение 1, а достоверного lot ID в событии не найдено. Это не позволяет доказать соответствие платежа товару/остатку. Production-логику не менял, отсутствующие сведения не выводил из текста заказа или Trade URL.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only проверены `bot.py`, `order_parser.py`, `funpay_orders.py` и тесты parser/order registration; тесты не запускались, так как исправления не было.
- Следующая задача: запросить/найти проверенную спецификацию FunPay paid-event, включающую lot/product ID и однозначное количество; до этого сохранять ручной gate.

## P0/P2 — redact registered credentials after case normalization
- Статус: DONE
- Результат: общий redactor теперь скрывает зарегистрированные и environment secrets без учёта регистра, чтобы дальнейшая нормализация текста (например, uppercasing currency) не открывала исходное значение. Supplier comparison/import previews редактируют уже нормализованную валюту перед HTML выводом. Regression tests сначала воспроизвели раскрытие, затем прошли после исправления; расчётные значения не меняются.
- Изменённые файлы: `log_redaction.py`, `supplier_preview.py`, `tests/test_log_redaction.py`, `tests/test_supplier_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_log_redaction.py tests/test_supplier_preview.py tests/test_storefront_preview.py tests/test_catalog_command.py` — 74 passed; `py -m py_compile log_redaction.py supplier_preview.py storefront_preview.py bot.py` — exit 0; `git diff --check` — exit 0 (предупреждения нормализации CRLF).
- Следующая задача: продолжить независимый P1/P2 аудит; живые FunPay/Steam операции и импорт каталога не запускать.

## P0/P2 — redact market and purchase preview fields
- Статус: DONE
- Результат: локальный market preview пропускал товарные name/ID/currency через прямой HTML escape; purchase dry-run выводил product ID и валюту напрямую, включая нормализованную валюту. Все эти поля теперь проходят общий redactor до HTML escape. Regression tests до исправления воспроизвели раскрытие; экономика, фильтры рынка, каталог и запуск закупки не менялись.
- Изменённые файлы: `market_preview.py`, `purchase_preview_text.py`, `tests/test_market_preview.py`, `tests/test_purchase_preview_text.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -m pytest -q tests/test_market_preview.py tests/test_purchase_preview_text.py tests/test_purchase_preview.py tests/test_market_model.py tests/test_log_redaction.py` — 73 passed; `py -m py_compile market_preview.py purchase_preview_text.py` — exit 0; `git diff --check` — exit 0 (предупреждения нормализации CRLF).
- Следующая задача: продолжить независимую проверку P1/P2; не выполнять сетевой скан, закупку или изменение цены.

## P0/P1 — redact Steam cache game names in Telegram stock summaries
- Статус: DONE
- Результат: имена игр из Steam cache в сводке склада и сообщении после обновления кэша теперь проходят зарегистрированный/environment secret redaction до HTML escaping; для обоих выводов установлен предел длины имени. Реальный Steam/ASF вызов не выполнялся.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: четыре выбранных теста для stock summary, refresh summary, HTML escaping и FunPay order views — 4 passed; `py -m py_compile bot.py tests/test_panel_status_commands.py` и `git diff --check` проверяются в текущем цикле.
- Следующая задача: продолжить независимый локальный аудит безопасных Telegram read-only сообщений; Playerok и реальные операции не трогать.

## P0 — redact Steam inventory refresh errors in Telegram
- Статус: DONE
- Результат: операторское уведомление об ошибке обновления Steam inventory теперь редактирует зарегистрированные/environment secrets и ограничивает диагностику 1000 символами до отправки. Ошибку не подавляет; живой Steam/ASF вызов не выполнялся.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: пять выбранных Telegram-output regression tests — 5 passed; `py -m py_compile bot.py tests/test_panel_status_commands.py` — exit 0; `git diff --check` — exit 0 (предупреждение CRLF).
- Следующая задача: продолжить узкий безопасный аудит других операторских ошибок, не трогая Playerok, секреты и production-операции.

## P0 — redact FunPay text attachment diagnostics
- Статус: DONE
- Результат: `ValueError` из загрузчика FunPay текстового вложения теперь редактируется до включения в уведомление оператора и ограничивается 180 символами. Разбор trade URL и обработка заказа не менялись.
- Изменённые файлы: `bot.py`, `tests/test_funpay_chat_messages.py`, `CODEX_PROGRESS.md`.
- Проверки: две проверки статической обработки attachment errors и тесты downloader-а `-k download_text_attachment` — 3 passed, 316 deselected; `py -m py_compile bot.py tests/test_funpay_chat_messages.py` — exit 0; `git diff --check` — exit 0 (предупреждения CRLF). Сетевых запросов и торговых операций нет.
- Следующая задача: продолжить безопасную проверку оставшихся Telegram error boundaries.

## P0-07 — cover ASF profile callback admin gate
- Статус: DONE (coverage only)
- Результат: добавлен regression test, что callback выбора профиля ASF завершается до чтения списка профилей или записи выбранного профиля, если вызван из группы либо без Telegram sender. Проверенный production gate уже требовал private admin chat; код авторизации не менялся.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: тест ASF callback и существующие проверки FunPay/reply callback access control — 13 passed; `git diff --check` запускается в текущем цикле. ASF/Steam не запускался, профиль не менялся.
- Следующая задача: продолжить P0-07 проверку Telegram admin callbacks, не меняя Playerok.

## P0-07/P1 — cover updater confirmation callback access gate
- Статус: DONE (coverage only)
- Результат: добавлен regression test для отказа callback подтверждения обновления при групповом контексте или отсутствующем отправителе. В таких сценариях handoff не доходит до записи update request; production updater и его gate не менялись.
- Изменённые файлы: `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: два контекста access test и существующий тест handoff — 3 passed; `py_compile` и `git diff --check` выполняются в текущем цикле. Updater не запускался.
- Следующая задача: продолжить проверку оставшихся админских Telegram callbacks, Playerok не затрагивать.

## P0-07 — verify administrator message command boundaries
- Статус: DONE (focused verification)
- Результат: проверены зарегистрированные command handlers: публичные `/shop` и `/start` отделены от админских команд; `/fp`/`/fp_status` и `/stock_status` делегируют авторизованным read-only обработчикам; навигация, FunPay order commands и legacy admin routes требуют личный чат/identity. В этой выборке дополнительных production-дефектов не выявлено.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: 11 адресных проверок прав и bootstrap — 18 passed. Сетевых запросов, генерации кодов, изменений заказа или профиля не было.
- Следующая задача: продолжить P0-07 аудит оставшихся административных обработчиков; не менять Playerok workflows.

## P0-07 — review FunPay mutation command authorization
- Статус: DONE (focused code verification)
- Результат: просмотрены команды установки Golden Key, установки expected Steam recipient, разрешения offer/refund, освобождения резерва и cold-start. Проверенные handlers требуют личный чат и sender/admin identity до изменения ledger/config; `/fp_set_key` удаляет командное сообщение раньше gate, но запись ключа происходит только после gate. Подтверждённой ошибки в этой выборке нет; файлы авторизации не менялись.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: статический осмотр перечисленных handlers и существующей матрицы authorization tests; тесты не запускались, так как исправления не было. `git diff --check` запускается ниже.
- Следующая задача: продолжить P0/P1 проверку конкретного незавершённого участка из roadmap, без live операций и без изменения Playerok.

## P1 — оценить передачу Steam inventory/Trade функций ASF
- Статус: DONE (оценка; runtime integration заблокирована отсутствием закреплённой ASF version)
- Результат: установлен официальный read-only ASF endpoint `GET /Api/Bot/{botNames}/Inventory/{appID}/{contextID}`, который вызывает `GetInventory`; текущий Steam Cards scope соответствует `753/6`. ASF `loot`/`transfer` отправляют предметы, поэтому не подходят для read-only проверки или безопасной выдачи покупателю. Production cache и Trade path оставлены без изменений: точная установленная версия ASF и response contract не закреплены/не протестированы локально.
- Изменённые файлы: `docs/ASF_INTEGRATION.md`, `docs/CURRENT_STATE.md`, `CODEX_PROGRESS.md`.
- Проверки: сопоставлены локальный `steam_asf.py`, inventory/cache path и официальный ASF `BotController.cs` на зафиксированном upstream commit; сетевые ASF/Steam вызовы и торговые действия не выполнялись. `git diff --check -- docs/ASF_INTEGRATION.md docs/CURRENT_STATE.md CODEX_PROGRESS.md` — exit 0 (предупреждения о нормализации CRLF).
- Следующая задача: выбрать другую незавершённую безопасную задачу по roadmap; version-specific ASF adapter не внедрять до надёжной фиксации целевой версии и её контракта.

## P2 — проверить локальные команды изменения каталога
- Статус: DONE (focused code review; дефектов не выявлено)
- Результат: проверены `/catalog_add`, `/catalog_update`, `/catalog_quantity_set`, `/catalog_price_set`, модель `Product` и их адресные тесты. Изменения ограничены локальным каталогом; валидируются отрицательные/нечисловые количества и цены, неизвестные ID, админ-доступ и ошибки сохранения. Продажа ниже закупки явно предупреждается и не меняет лоты. Подтверждённого дефекта нет; production-код не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: статический осмотр связанных обработчиков и тестов; тесты не запускались, поскольку код не менялся. Проверка diff whitespace выполняется ниже.
- Следующая задача: найти конкретную независимую локально проверяемую задачу; реальные торговые проверки и выведение FunPay lot ID из текста события остаются заблокированы.

## P0/P1 — проверить read-only acceptance-предпросмотр до Steam POST
- Статус: DONE (focused code review; существующие gates подтверждены)
- Результат: `/fpdiag` использует локальные ledger/cache и read-only FunPay chat GET, после чего вызывает pure `оценить_выдачу_в_пробном_режиме`; preview требует attestation expected recipient и совпадение с partner последней trade URL. `send_trade_offer` отвергает отсутствующий/несовпадающий expected ID до Steam session, затем повторно валидирует persistent order/reservation под lock непосредственно перед POST. Нового дефекта в границе POST не выявлено; торговые операции не выполнялись.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: статический осмотр `/fpdiag`, `funpay_risk.py`, `send_trade_offer` и адресных тестов; тесты в этом ходе не запускались, так как код не менялся.
- Следующая задача: продолжить по roadmap только при появлении нового подтверждённого локального дефекта; независимое подтверждение recipient и реальные acceptance trade остаются ручными gates.

## P0-03 — отклонять повреждённый список зарезервированных Steam asset ID
- Статус: DONE
- Результат: `_trade_offer_authorization_is_valid` больше не фильтрует нечисловые ID и не схлопывает дубликаты перед сравнением. Входной, авторизованный и persistent reservation списки должны состоять только из уникальных ASCII-цифровых ID; некорректный список fail-closed блокирует FunPay и voucher отправку до получения Steam session/POST. Regression покрывает дубликаты, нечисловой и Unicode ID во всех трёх источниках списка. Заказы, склад и Playerok runtime не затрагивались.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "offer_post_rejects_malformed_asset_ids or send_trade_offer or funpay_post_authorization"` — 49 passed; `py -3 -m pytest -q tests/test_pin_delivery.py` — 14 passed; `py -3 -m py_compile bot.py` — exit 0; `git diff --check -- bot.py tests/test_funpay_orders.py` — exit 0. Первичные прогоны выявили только дефекты тестовой фикстуры/слишком узкую проверку сообщения; исправленная регрессия прошла.
- Следующая задача: продолжить P0 review порядка восстановления ledger и сохранения неопределённых доставок, не выполняя Steam/торговых операций.

## P0-04 — не перезаписывать повреждённый voucher JSON при /start bootstrap
- Статус: DONE
- Результат: найдено окно потери данных: общий `load_json` возвращает default на повреждённом JSON, после чего первый `/start` настроенного администратора мог записать пустую структуру поверх `vouchers.json`. Перед этим конкретным bootstrap write добавлена строгая загрузка существующего файла и проверка структуры `vouchers`; при повреждении/неверной структуре handler сообщает об отказе, ничего не сохраняет. Regression покрывает невалидный JSON и валидный JSON со структурно неверным `vouchers`. Остальные read paths и Playerok handlers не менялись.
- Изменённые файлы: `bot.py`, `tests/test_json_state_loading.py`, `tests/test_win_autostart.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_json_state_loading.py tests/test_win_autostart.py` — 31 passed; `py -3 -m py_compile bot.py` — exit 0; `git diff --check -- bot.py tests/test_json_state_loading.py tests/test_win_autostart.py` — exit 0 (предупреждение нормализации CRLF в существующем тестовом файле). Первый прогон выявил только отсутствующий pytest import в новом тесте; после добавления import тесты прошли.
- Следующая задача: проверить другие FunPay-only записи в `vouchers.json` на fail-closed поведение, сохраняя Playerok workflow без изменений.

## P3 — проверить идентичность продавца в allowlist закупочного dry-run
- Статус: DONE (гипотеза проверена; дефект не подтверждён)
- Результат: рассмотрен риск, что предложение без `seller` пройдёт allowlist за счёт `source`. Модель намеренно поддерживает `source` как fallback-идентификатор продавца; существующий тест `test_dry_run_applies_seller_allow_and_deny_lists` фиксирует это поведение. Предложенное изменение ломало бы совместимость и было отменено; production-код и тесты после проверки не менялись.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_purchase_preview.py` — 28 passed, 1 failed: существующий allowlist-тест опроверг предположение об ошибке. Исследовательская регрессия была удалена вместе с отвергнутым изменением; полный набор повторно не запускался.
- Следующая задача: продолжить ближайшую независимую безопасную P1/P2/P5 проверку только при наличии подтверждённой локальной проблемы.

## P1 — статическая проверка защиты restore destination runtime backup
- Статус: DONE (существующие защитные проверки подтверждены; новых изменений не требуется)
- Результат: восстановление требует несуществующий destination, повторно проверяет его непосредственно перед публикацией и использует no-replace rename; существующий путь, symlink и гонка создания destination покрыты изолированными регрессиями. Restore на runtime-данные не запускался.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: статически сверены `restore_backup` и тесты `test_restore_refuses_existing_destination_without_modification`, `test_restore_does_not_replace_empty_destination_created_during_publication`, `test_restore_refuses_dangling_destination_symlink`; тесты в этом ходе не запускались, потому что соответствующий код не менялся.
- Следующая задача: ближайшая независимая безопасная проблема по P1/P2; подтверждённые внешние FunPay/Steam операции остаются вне локальной приёмки.

## P0-05/P1 — не считать склад исправным только по наличию кэш-файла в /status
- Статус: DONE
- Результат: обе общие диагностики (`/status` и кнопка «Проверить состояние бота») помечали склад как `ОК`, когда `CACHE_FILE` просто существовал, и заказы как `ОК`, не проверяя ledger. Это не подтверждало целостность/свежесть кэша, свободный остаток или состояние заказов. Оба компонента теперь остаются `НЕИЗВЕСТНО`; подробная read-only проверка склада доступна через `/stock_status`.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py -k 'status_command_does_not_mark_stock_healthy_from_cache_file_presence or general_status_button_does_not_mark_stock_healthy_from_cache_file_presence or status_command_renders_read_only_diagnostics'` — 3 passed, 45 deselected; `py -3 -m py_compile bot.py` — exit 0; `git diff --check -- bot.py tests/test_panel_status_commands.py CODEX_PROGRESS.md` — exit 0 (предупреждение нормализации CRLF). Regression подтверждает, что наличие свежего файла и отсутствие проверки ledger не переводят соответствующие компоненты в `ОК`.
- Следующая задача: проверить другие summary-команды на необоснованные статусы `ОК` по одному источнику косвенного признака; реальные данные и внешние операции не использовать.

## P0-03 — повторная проверка recovery и shared voucher write gates
- Статус: DONE (focused static review; новых дефектов не выявлено)
- Результат: сверены startup recovery, retry после `delivery_uncertain`, post-offer persistence и все текущие `save_json(DB_FILE, ...)` call sites. Восстановление FunPay `sending` сохраняет reservation и переводит только in-memory snapshot в `delivery_uncertain`; при ошибке durable запись остаётся `sending` и остаётся non-retryable. `/reset` и FunPay code generation проходят admin/voucher checks прежде чем писать; `_execute_delivery_locked` вызывается только после повторной проверки кода под `delivery_lock`. `/start` был единственным обнаруженным bootstrap write, обходившим сохранённый admin gate, и теперь строго защищён предыдущей задачей. Playerok branches не менялись. Уже имеющиеся recovery regressions покрывают restart, повтор платежа/refund, write failure и неопределённый Steam результат.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: статический осмотр call sites и существующего журнала тестов; повторный запуск recovery-тестов не выполнялся, поскольку код recovery не менялся и их успешные targeted результаты уже записаны в журнале.
- Следующая задача: продолжить ближайшую локально проверяемую задачу P1/P2 без сетевых, торговых или Playerok изменений.

## P0-07 — fail closed для read-only status при неверной структуре DB JSON
- Статус: DONE
- Результат: `/ai`, `/status` и общий текстовый router вызывали `.get()` на результате `load_json` до проверки верхнего уровня. Для синтаксически корректного, но структурно неверного JSON (например, список) они падали с `AttributeError`; теперь fail closed завершаются без ответа и без побочных действий, если DB не является объектом.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: две regressions для `/ai` и `/status` сначала воспроизводимо завершились `AttributeError`; тест общего router аналогично воспроизвёл сбой. После исправления `py -3 -m pytest -q tests/test_panel_status_commands.py -k 'read_only_status_commands_fail_closed_on_non_object_database or general_message_router_fails_closed_on_non_object_database or status_command_does_not_mark_stock_healthy_from_cache_file_presence or general_status_button_does_not_mark_stock_healthy_from_cache_file_presence or cached_funpay_online or ai_command'` — 8 passed, 44 deselected; `py -3 -m py_compile bot.py` — exit 0; `git diff --check -- bot.py tests/test_panel_status_commands.py` — exit 0 (CRLF warning only).
- Следующая задача: проверить ближайший независимый локальный дефект, не заходя в Playerok ветки и внешние операции.

## P1 — системная сводка считает внешний API здоровым по наличию Playerok token
- Статус: BLOCKED (явный запрет изменять Playerok без отдельного задания)
- Результат: в `/status` и общей кнопке поле «внешние API» равно `ОК` только при непустом `PLAYEROK_TOKEN`; проверка доступности API не выполняется. Обнаружена только status-интерпретация; Playerok и общий status code в рамках этой задачи не изменялись.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: подтверждено статически по двум текущим call sites в `bot.py`; тесты не запускались, код не менялся.
- Следующая задача: общий Telegram text router malformed-state guard; Playerok status label остаётся нетронутым до отдельного задания.

## P0-04 — fail closed при не-объектном DB JSON в /start
- Статус: DONE
- Результат: `/start` защищал строгую повторную загрузку bootstrap state и структуру `vouchers`, но сначала без проверки вызывал `.get()` на общем JSON. Валидный JSON-массив приводил к `AttributeError`. Теперь malformed state останавливается до lock/write; безопасное предупреждение показывается только отправителю с настроенным `TG_ADMIN_ID` в личном чате.
- Изменённые файлы: `bot.py`, `tests/test_win_autostart.py`, `CODEX_PROGRESS.md`.
- Проверки: добавленный вариант регрессии `non_object` сначала воспроизводимо падал с `AttributeError`; после guard `py -3 -m pytest -q tests/test_win_autostart.py -k 'start_'` — 21 passed, 7 deselected; `py -3 -m pytest -q tests/test_json_state_loading.py -k 'strict or corrupt'` — 3 passed, 1 deselected; `py -3 -m py_compile bot.py` и `git diff --check -- bot.py tests/test_win_autostart.py tests/test_json_state_loading.py` — exit 0 (CRLF warning only).
- Следующая задача: закрыть ту же malformed DB shape для read-only `/fp` status, не выполняя ping при недостоверной авторизации.

## P0-04 — fail closed при не-объектном DB JSON в FunPay read-only status
- Статус: DONE
- Результат: `_send_funpay_readonly_status` и `show_funpay_key_status` вызывали `.get()` до проверки верхнего уровня DB JSON; структурно неверный JSON ронял `/fp`, `/fp status`, `/fp_status` и кнопку статуса Golden Key. Добавлена ранняя проверка объекта: команды не запускают ping, не читают FP_CONFIG и не отправляют ответ при некорректном state.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: новая regression сначала воспроизвела `AttributeError`; после guard `py -3 -m pytest -q tests/test_funpay_readonly_commands.py` — 43 passed; `py -3 -m pytest -q tests/test_win_autostart.py -k 'start_'` — 21 passed, 7 deselected; `py -3 -m py_compile bot.py` и `git diff --check -- bot.py tests/test_funpay_readonly_commands.py tests/test_win_autostart.py` — exit 0 (CRLF warnings only). Ping и Golden Key не трогались.
- Следующая задача: продолжить проверку других независимых безопасных P0/P1 проблем; авторизацию и Playerok не менять.

## P0-06 — отклонять структурно неверную FunPay-конфигурацию до создания сессии
- Статус: DONE
- Результат: `get_fp_session()` ранее без проверки вызывал `.get().strip()` на `fp_config.json`; не-объектный JSON или нестроковый `golden_key` давал `AttributeError`. Добавлены проверки в session factory и двух read-only status handlers: malformed config блокирует подключение/статус до network ping, вместо ложного вывода о Golden Key; конфигурация не записывается, секрет не читается/не выводится.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: новая regression сначала воспроизвела `AttributeError` в `get_fp_session` и `/fp status`; после фикса тесты покрывают malformed root config и неверный тип `golden_key`. `py -3 -m pytest -q tests/test_funpay_readonly_commands.py` — 47 passed; `py -3 -m py_compile bot.py` и `git diff --check -- bot.py tests/test_funpay_readonly_commands.py` — exit 0 (CRLF warning only). Сетевые запросы и конфигурационные записи отсутствовали.
- Следующая задача: продолжить ближайшую безопасную P0/P1 задачу по обработке malformed state; реальные FunPay/Steam операции не выполнять.

## P0-06/P1 — не повторять FunPay worker ошибки на каждом цикле при malformed config
- Статус: DONE
- Результат: background worker раньше обращался к `.get()` у `fp_config.json`; неверная структура каждый 15-секундный цикл генерировала exception log. Теперь worker пропускает ping и unread-chat polling при нестроковом/malformed key state, пишет только фиксированное предупреждение максимум раз в 300 секунд и сбрасывает throttle после восстановления валидной конфигурации. Секреты не логируются.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: синтетический AST-тест двух циклов сначала выявил два `_log_funpay_exception` вызова вместо rate-limited warning; после исправления `py -3 -m pytest -q tests/test_funpay_readonly_commands.py -k 'worker_pauses_on_malformed_config_without_repeated_errors'` — 1 passed, 47 deselected; полный `py -3 -m pytest -q tests/test_funpay_readonly_commands.py` — 48 passed; `py -3 -m py_compile bot.py` и `git diff --check -- bot.py tests/test_funpay_readonly_commands.py` — exit 0. Worker, сеть и торговые операции не запускались.
- Следующая задача: после ошибочного FunPay ping не запускать unread-chat polling в том же цикле.

## P0-06 — пропускать FunPay chat polling после неуспешной проверки подключения
- Статус: DONE
- Результат: worker игнорировал результат `funpay_ping_and_raise` и затем всегда вызывал `funpay_check_unread_chats`; при offline/неавторизованном аккаунте выполнялся лишний отдельный chat GET и повторная попытка сессии. Теперь unread chats опрашиваются лишь после успешной проверки подключения; между ping-интервалами используется freshness gate последней успешной проверки.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: изолированный AST regression сначала подтвердил chat poll даже после `(False, ...)`; после изменения `py -3 -m pytest -q tests/test_funpay_readonly_commands.py -k 'worker_'` — 3 passed, 47 deselected; полный модуль `py -3 -m pytest -q tests/test_funpay_readonly_commands.py` — 50 passed; `py -3 -m py_compile bot.py` и `git diff --check -- bot.py tests/test_funpay_readonly_commands.py` — exit 0. Все ping/chat endpoints mocked, никакого реального FunPay запроса не было.
- Следующая задача: продолжить ближайшую независимую локально проверяемую P0/P1 проблему; production worker не запускать.

## P0-07 — fail closed для unread-chat poll при не-объектном DB JSON
- Статус: DONE
- Результат: `funpay_check_unread_chats()` раньше вызывал `.get("admin_id")` до проверки формы DB JSON; структурно повреждённое состояние приводило к исключению на каждом успешном цикле подключения. Теперь polling завершается до получения FunPay session, если корень DB не объект.
- Изменённые файлы: `bot.py`, `tests/test_funpay_chat_messages.py`, `CODEX_PROGRESS.md`.
- Проверки: новая AST-isolated regression сначала воспроизвела `AttributeError`; после guard `py -3 -m pytest -q tests/test_funpay_chat_messages.py` — 6 passed; `py -3 -m py_compile bot.py` и `git diff --check -- bot.py tests/test_funpay_chat_messages.py` — exit 0. FunPay session и сеть не создавались.
- Следующая задача: продолжить независимую проверку FunPay order/update state без чтения или изменения runtime данных.

## P0-02/P0-03 — проверить локальные переходы состояния FunPay-заказа
- Статус: DONE (focused review; исправление не требовалось)
- Результат: проверены `register_payment()` и `mark_input_received()`: повторная оплата переиспользует существующую запись; несовпадение условий не открывает повторную выдачу; переезд на новый chat node ограничен незавершёнными заказами без ручной блокировки/offer; входящее сообщение не откатывает заказ из `review`, `delivered` или иных закрытых/неподходящих состояний. Подтверждённой ошибки в этом узком наборе переходов не обнаружено.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "input_received or register_payment or unknown_steam_result_is_durable_and_replay_keeps_reservation_without_retry or replayed_trade_url_never_sends_second_offer or late_steam_result_preserves_refund_review"` — 15 passed, 322 deselected. Runtime ledger, FunPay/Steam API и бот не запускались.
- Следующая задача: продолжить локальный P0/P1 аудит с отдельного подтверждённого риска; не повторять уже покрытые replay/recovery проверки.

## P1 — проверить read-only watchdog status на stale/future heartbeat
- Статус: DONE (review-only; новый дефект не обнаружен)
- Результат: watchdog status использует общий `оценить_сторожа`: отсутствие heartbeat даёт pause, устаревание ограничивает restart budget, timestamp в будущем за пределом допуска приостанавливает действие. Report age отображает безопасно ограниченное значение и не запускает процесс/не меняет файлы. Реализация и изолированные тесты подтверждают fail-closed границу.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: статически сверены `runtime/health_service.py`, `watchdog_model.py`, `tests/test_watchdog_status.py`, `tests/test_watchdog_model.py`; watchdog-тесты в этом ходе не повторялись, успешные прогоны ранее зафиксированы в журнале. В рамках текущей задачи бот/watchdog не запускались.
- Следующая задача: продолжить ближайшую независимую локальную задачу P1/P2; внешние проверки FunPay, Steam и Playerok не выполнять.

## P1 — ограничить срок актуальности cached FunPay online status
- Статус: DONE
- Результат: общий статус и passive FunPay dashboard ранее доверяли бессрочному `fp_state.online`. После последнего успешного ping worker мог остановиться, а UI продолжил бы показывать онлайн. Добавлена метка на `time.monotonic()` при успешном read-only ping/диагностике и общий freshness gate на 360 секунд (два интервала фонового опроса). Устаревшее, отсутствующее, будущее или некорректное время отображается как неподтверждённое; пассивные команды не делают сеть.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_panel_status_commands.py -k 'status_command or general_status_button or cached_funpay_online or ai_command' tests/test_funpay_readonly_commands.py` — 49 passed, 41 deselected; `py -3 -m py_compile bot.py` — exit 0; `git diff --check -- bot.py tests/test_panel_status_commands.py tests/test_funpay_readonly_commands.py` — exit 0 (предупреждение нормализации CRLF). Никакие FunPay запросы не выполнялись.
- Следующая задача: продолжить адресную проверку P1 status/watchdog границы на устаревшие heartbeat данные; watchdog или bot не запускать.

## P5/P1 — добавить POSIX singleton guard для подготовки Linux/VPS
- Статус: DONE (локальная реализация; Linux kernel acceptance BLOCKED окружением)
- Результат: прямой `bot.py` запуск безусловно вызывал `ctypes.WinDLL`, что блокировало стартап вне Windows. Добавлен POSIX `flock` fallback для singleton и deployment lock; Windows named mutex path сохранён. POSIX lock использует файл в системном temp с project/user scoped именем, проверкой типа файла и владельца, правами `0600`, non-blocking duplicate rejection и bounded deployment wait. Автозапуск, updater и бот не запускались; Playerok-код не менялся.
- Изменённые файлы: `bot.py`, `runtime/process_guards.py`, `tests/test_process_guards.py`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_process_guards.py tests/test_telegram_update_handoff.py -k "process_lock or posix_lock_control_flow or windows_launcher_and_python_polling_each_hold_single_instance_guards"` — 11 passed, 2 skipped, 34 deselected; тесты с fake `fcntl` покрывают duplicate/close/timeout control flow, не kernel semantics. `py -3 -m py_compile bot.py runtime/process_guards.py tests/test_process_guards.py` — exit 0; `git diff --check -- bot.py tests/test_telegram_update_handoff.py` и whitespace-проверка новых файлов/журнала — exit 0 (предупреждение нормализации CRLF). Два фактических POSIX `flock` теста пропущены на Windows; WSL в среде не установлен, поэтому Linux acceptance остаётся непроверенным.
- Следующая задача: независимая проверка/приёмка POSIX process locks в Linux-окружении; до неё не считать Linux/VPS deployment готовым.

## P1/P5 — включить POSIX singleton module в updater manifest
- Статус: DONE
- Результат: локальная import-closure regression выявила, что `runtime/process_guards.py` отсутствовал в `$ApplicationFiles`; updater мог развернуть `bot.py` без POSIX lock-зависимости. Модуль добавлен в application manifest, Playerok-модули и runtime data manifest не менялись.
- Изменённые файлы: `update_bot.ps1`, `CODEX_PROGRESS.md`.
- Проверки: сначала `py -3 -m pytest -q tests/test_updater_deployment_manifest.py -k "full_local_import_closure or manifest_paths_are_unique_relative_and_present"` воспроизвёл ошибку missing dependency; после добавления `py -3 -m pytest -q tests/test_updater_deployment_manifest.py` — 9 passed; `pwsh -NoProfile -File tests/test_update_bot_integrity.ps1` — PASS (temporary fixtures/mock git: integrity, backup, rollback, marker); `git diff --check -- update_bot.ps1 tests/test_updater_deployment_manifest.py tests/test_update_bot_integrity.ps1` — exit 0. Updater не запускался.
- Следующая задача: продолжить независимый локальный P1/P2/P5 аудит; Linux kernel acceptance для POSIX lock остаётся непроверенным в текущей Windows-среде.

## Интеграционная контрольная проверка локального состояния
- Статус: DONE
- Результат: после накопленных P0–P5 изменений запущена полная локальная pytest suite как контрольный рубеж. Runtime-заказы, секреты, Playerok data и торговые операции не изменялись; бот и updater не запускались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q` — 1359 passed, 2 skipped за 29.03 s; оба skip — фактические POSIX `flock` проверки на Windows. `git diff --check` — exit 0, только предупреждения Git о нормализации CRLF.
- Следующая задача: продолжить только с отдельным подтверждённым дефектом либо получить Linux-среду для реального POSIX lock acceptance; recipient, lot/product и проверенные FAQ факты не выводить предположениями.

## P5 — документировать незавершённую POSIX/VPS готовность
- Статус: DONE (documentation)
- Результат: архитектурная документация теперь перечисляет POSIX guard и явно ограничивает его объём: Linux kernel acceptance и Linux updater/watchdog не подтверждены, поэтому VPS не объявляется готовым.
- Изменённые файлы: `docs/ARCHITECTURE.md`, `CODEX_PROGRESS.md`.
- Проверки: `git diff --check -- docs/ARCHITECTURE.md` — exit 0; whitespace-проверка `docs/ARCHITECTURE.md` — none. Тесты не запускались: только документационное уточнение.
- Следующая задача: продолжить по roadmap при доступном независимом локальном дефекте; Linux acceptance требует Linux-среды.

## P5/P1 — проверить fail-closed границу Windows-only watchdog
- Статус: DONE (read-only review; исправление не требовалось)
- Результат: `watchdog_runner.run_once()` проверяет `os.name` до Windows mutex probe и до `Popen`; запрос `--restart` вне Windows приводит к `pause`, не запускает `powershell.exe` и не расходует restart budget. POSIX lock в боте не был ошибочно принят за полную поддержку Linux watchdog/updater.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: статически сверены `watchdog_runner.py`, `tests/test_watchdog_runner.py` и архитектурная документация; тесты не запускались, код не менялся.
- Следующая задача: продолжить только при обнаружении нового локального дефекта; полноценная Linux/VPS acceptance требует отдельной Linux-среды.

## P2 — повторно проверить наличие FunPay lot ID в локальном payment path
- Статус: BLOCKED (нет подтверждённого lot/product ID контракта)
- Результат: текущий paid-event extractor возвращает authenticated system-message fragment и текст; payment handler получает set size/quantity через текстовый parser и сохраняет order key/node/buyer. В inspected path нет `lot_id` или `product_id`. Runtime catalog `products.json` в активном data directory отсутствует. Поиск внешнего reverse-engineered API нашёл возможный order-details endpoint, но полученные сведения не являются официальным контрактом и устанавливают subcategory, не individual seller lot; mapping по ним не добавлялся.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: read-only просмотр `funpay_orders.py`, `order_parser.py`, `bot.py`, `services/funpay_service.py`, product model и схемы каталога; тесты не запускались (код не менялся). Runtime orders, credentials и внешние аккаунты не читались.
- Следующая задача: если появится официальный контракт order detail или обезличенный пример с устойчивым seller-lot ID, реализовать read-only resolver и synthetic regressions; пока не выводить связь из текста заказа.

## P4 — проверить наличие подтверждённых FAQ-фактов в локальных источниках
- Статус: BLOCKED (подтверждённый источник фактов отсутствует)
- Результат: локальная модель `Product` содержит только идентификатор, категорию, имя, source IDs, цены, currency, quantity, delivery method и risk level; schema не содержит подтверждённых характеристик/ограничений. Runtime catalog отсутствует, а проектные документы не дают продуктовых FAQ-фактов. Ответы о свойствах товара без источника не добавлялись.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: статически сверены `ai_consultant.py`, `product_model.py`, `product_catalog.py`, `catalog_wizard.py`, README/docs; runtime data existence/schema проверены без вывода значений. Тесты не запускались: production code не менялся.
- Следующая задача: если будет доступен утверждённый product sheet/FAQ, построить grounded answer path с операторским handoff; до этого не сообщать неподтверждённые характеристики.

## P2 — отклонять дубли ключей в конфигурации складских порогов
- Статус: DONE
- Результат: загрузчик JSON-конфигурации порогов теперь fail closed при повторе ключа на любом уровне; конфликтующие записи больше не схлопываются незаметно в последнее значение.
- Изменённые файлы: `stock_thresholds.py`, `tests/test_stock_threshold_file.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_stock_threshold_file.py tests/test_stock_thresholds.py tests/test_stock_threshold_mutations.py` — 17 passed; `py -3 -m py_compile stock_thresholds.py` и целевой `git diff --check` — exit 0.
- Следующая задача: продолжить безопасную локальную проверку P2/P3; FunPay lot mapping и FAQ остаются заблокированы отсутствием достоверного источника данных.

## P2 — отклонять повторяющиеся поля локального товара в JSON-каталоге
- Статус: DONE
- Результат: загрузчик каталога теперь отклоняет JSON-объекты с повторяющимися ключами до создания Product; неоднозначные значения ID, quantity или цены не выбираются молча.
- Изменённые файлы: `product_catalog.py`, `tests/test_product_catalog.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_product_catalog.py tests/test_product_model.py` — 43 passed; `py -3 -m py_compile product_catalog.py` и целевой `git diff --check` — exit 0.
- Следующая задача: продолжить P2/P3 по подтверждённым локальным дефектам; реальные лоты, остатки и цены не изменялись.

## P0-03 — отклонять повторяющиеся ключи в FunPay order ledger JSON
- Статус: DONE
- Результат: `load_funpay_orders()` теперь обнаруживает дубли ключей во всех JSON-объектах ledger и блокирует обработку до проекции резерва или разрешения выдачи. Повтор order ID и повтор `reservation.asset_ids` больше не схлопываются в последнее значение.
- Изменённые файлы: `bot.py`, `tests/test_funpay_ledger_fail_closed.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_ledger_fail_closed.py tests/test_stock_adapter_funpay_reservation.py` — 39 passed; `py -3 -m py_compile bot.py` и целевой `git diff --check` — exit 0. Тест использует только временные фиктивные ledger файлы; runtime ledger и Steam не открывались.
- Следующая задача: продолжить P0/P2 локальную проверку fail-closed загрузчиков и stock projection; фактический FunPay lot mapping остаётся заблокированным отсутствием достоверного ID в payment event.

## P0-02/P0-03 — fail closed при неоднозначном voucher JSON перед доставкой
- Статус: DONE
- Результат: строгий loader для записываемого JSON теперь отклоняет повторяющиеся ключи. Startup recovery voucher-операций, повторная проверка PIN под delivery lock и повторная авторизация резерва непосредственно перед Steam POST используют этот loader; повреждённый JSON или неверная форма `vouchers` блокирует обработку до выбора активов/POST.
- Изменённые файлы: `bot.py`, `tests/test_json_state_loading.py`, `tests/test_pin_delivery.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_json_state_loading.py tests/test_pin_delivery.py` — 20 passed; `py -3 -m pytest -q tests/test_funpay_orders.py -k 'voucher_offer or offer_post_rejects_malformed_asset_ids or funpay_post_authorization_rejects_changed_recipient_in_ledger'` — 21 passed, 317 deselected; cold-start/recovery regressions — 3 passed, 350 deselected; `py_compile bot.py` и целевой `git diff --check` — exit 0. Только синтетические тестовые базы; рабочий DB, Steam и Playerok не использовались.
- Следующая задача: продолжить проверку fail-closed путей восстановления и повторного события, не затрагивая реальные заказы или авторизацию.

## P0-02/P0-04 — не выдавать voucher-reserved assets из FunPay picker
- Статус: DONE
- Результат: обнаружен fail-open путь: FunPay stock picker и inventory snapshot читали voucher DB через permissive `load_json`, где duplicate PIN keys могли скрыть сохранённый резерв. Production stock paths теперь используют strict loader с duplicate-key detection и проверяют форму `vouchers`; stock picker блокируется до выбора карточек, snapshot не сохраняется. `/fpdiag` и dashboard также показывают неизвестный остаток вместо ложного доступного stock. Ошибка snapshot возвращается безопасным сообщением без exception details.
- Изменённые файлы: `bot.py`, `tests/test_steam_inventory.py`, `tests/test_pin_delivery.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_readonly_commands.py tests/test_steam_inventory.py tests/test_pin_delivery.py` — 102 passed; `py_compile bot.py` и целевой `git diff --check` — exit 0. Регрессии проверяют отказ при duplicate voucher state, исключение валидного PIN-резерва из picker, блокировку сохранения snapshot и fail-closed read-only stock projections. Только фиктивные данные; рабочая база, Steam и Playerok не использовались.
- Следующая задача: проверить остальные места, где локальные stock projections читают voucher reservations, и убедиться, что все production callers проходят strict gate.

## P0-02/P0-03 — блокировать FunPay ledger с несовпадающим ключом заказа
- Статус: DONE
- Результат: fail-closed загрузчик теперь проверяет, что сохранённый `record.key`, если он присутствует, совпадает с внешним ключом записи в `orders`. Несовпадение блокирует replay/обработку до создания второй записи; legacy записи без поля `key` сохраняют совместимость.
- Изменённые файлы: `bot.py`, `tests/test_funpay_ledger_fail_closed.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_ledger_fail_closed.py tests/test_stock_adapter_funpay_reservation.py tests/test_funpay_orders.py -k "ledger or payment_registration_is_idempotent or payment_replay or register_payment or repeated"` — 58 passed, 321 deselected после расширения регрессии на legacy-запись без поля `key`; `py_compile bot.py` и `git diff --check` — exit 0. Регрессия использует только временный синтетический ledger и проверяет отсутствие перезаписи.
- Следующая задача: продолжить аудит переходов FunPay ledger и доставки на узкий fail-open случай с независимой тестовой проверкой.

## P0-01 — перепроверить независимую Steam recipient validation
- Статус: DONE
- Результат: подтверждено, что `/fpreceiver` принимает ожидаемый Account ID только от администратора в личном чате с явной аттестацией; ID нормализуется, не выводится из Trade URL, не заменяется повторно. `send_trade_offer` повторно проверяет ledger под `funpay_orders_lock` и держит этот lock на Steam POST, поэтому изменение recipient между финальной проверкой и запросом не проходит. Новая независимая функция не потребовалась.
- Изменённые файлы: только журнал прогресса для этой проверки; функциональный diff отсутствует.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k "send_trade_offer_holds_funpay_lock_across_final_check_and_post or send_trade_offer_rechecks_order_authorization_immediately_before_post or fpreceiver_records_independent_admin_attestation_without_sending_offer or fpreceiver_never_replaces_an_existing_expected_id or fpreceiver_requires_private_configured_admin or independently_recorded_recipient_mismatch_blocks_steam_post or funpay_post_authorization_rejects_changed_recipient_in_ledger"` — 8 passed, 330 deselected; mock only, network/Steam POST не вызывались.
- Следующая задача: продолжить P0 по резерву/складу, проверить восстановление и согласованность канонических order identity без чтения runtime-заказов.

## P1 — отклонять неоднозначный JSON heartbeat/watchdog
- Статус: DONE
- Результат: общий reader heartbeat/restart history теперь отвергает дублирующиеся JSON-ключи на любом уровне. Повтор `timestamp`, `pid` или `revision` больше не может тихо схлопнуться к последнему значению; повреждённое состояние приводит к отказу проверки watchdog.
- Изменённые файлы: `watchdog_model.py`, `tests/test_watchdog_model.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_watchdog_model.py tests/test_watchdog_runner.py tests/test_heartbeat.py` — 39 passed; `py -3 -m py_compile watchdog_model.py` и целевой `git diff --check` — exit 0. Синтетические временные файлы; процессы и production runtime не запускались.
- Следующая задача: продолжить P1 с безопасной проверкой ограничений запуска и восстановления updater; не запускать production updater или watchdog.

## P0-06 — повторно проверить безопасную диагностику сетевых ошибок
- Статус: DONE
- Результат: статически проверены FunPay history/attachment обработчики, Steam authentication/inventory и send-offer boundary: наружу передаётся тип ошибки или очищенный диагностический текст; таймаут POST/неизвестный Steam-ответ остаётся uncertain и не повторяется автоматически. Подтверждённого нового дефекта в просмотренных участках не найдено.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py` — 3 целевых теста прошли; `tests/test_steam_inventory.py -k inventory_refresh_does_not_echo_or_log_exception_secrets` — 1 passed; `tests/test_log_redaction.py` — 8 passed. Только synthetic secrets и mocks.
- Следующая задача: продолжить P1 аудит updater/backup статически и на изолированных тестах; не запускать updater.

## P1 — fail closed на duplicate keys в backup manifest и актуализировать recovery test doubles
- Статус: DONE
- Результат: зашифрованный backup с неоднозначным JSON manifest теперь отклоняется до принятия состава файлов. Статические updater тесты сначала выявили три устаревших тестовых окружения: recovery-функция уже использует `load_json_for_update`, но stubs предоставляли только `load_json`; stubs обновлены без изменения production recovery logic.
- Изменённые файлы: `runtime_backup.py`, `tests/test_runtime_backup.py`, `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_runtime_backup.py` — 12 passed; после обновления stubs `py -3 -m pytest -q tests/test_telegram_update_handoff.py tests/test_updater_deployment_manifest.py tests/test_runtime_backup.py` — 56 passed. `py_compile runtime_backup.py` и целевой `git diff --check` — exit 0. Был первоначальный запуск с 3 ошибками `NameError` в тестовых stubs; после их исправления тот же набор зелёный. Updater не запускался.
- Следующая задача: продолжить безопасный P1/P2 аудит точечных loader и backup/recovery путей, не затрагивая production данные.

## P2 — отклонять неоднозначный low-stock alert state
- Статус: DONE
- Результат: `load_low_stock_alert_state()` теперь отклоняет повторяющиеся JSON keys до планирования уведомлений. Дубли `version` и ID товара в `active` больше не могут молча менять состояние дедупликации; файл остаётся без перезаписи.
- Изменённые файлы: `low_stock_alerts.py`, `tests/test_low_stock_alerts.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_low_stock_alerts.py tests/test_stock_threshold_file.py tests/test_stock_thresholds.py` — 33 passed; `py -3 -m py_compile low_stock_alerts.py` и целевой `git diff --check` — exit 0.
- Следующая задача: продолжить P2 проверку безопасных импортов каталога/поставщиков и persistence preview без реальных API или закупок.

## P2 — отклонять повторяющиеся ключи в локальных supplier candidates
- Статус: DONE
- Результат: `load_supplier_candidates()` теперь блокирует дубли JSON keys на любом уровне и не переписывает source file; сравнение не выбирает неоднозначные поля последним значением.
- Изменённые файлы: `supplier_preview.py`, `tests/test_supplier_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_preview.py tests/test_supplier_model.py tests/test_profit_model.py` — 88 passed; `py_compile supplier_preview.py` и `git diff --check` — exit 0.
- Следующая задача: проверить remote supplier JSON parser на тот же ambiguity.

## P2 — отклонять повторяющиеся ключи в HTTP-каталоге поставщика
- Статус: DONE
- Результат: streaming parser read-only supplier adapter теперь отвергает duplicate JSON keys в ответе до нормализации товаров; ответ закрывается, частичный каталог не публикуется.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_supplier_http.py tests/test_supplier_preview.py tests/test_supplier_model.py` — 91 passed; `py_compile supplier_http.py supplier_preview.py` и `git diff --check` — exit 0. HTTP только замокан.
- Следующая задача: перейти к P3 проверке dry-run расчёта цены и минимальной рентабельной цены.

## P3 — перепроверить floor-price и локальный DRY RUN
- Статус: DONE
- Результат: изучены price floor, округление вверх, максимальный процент изменения, emergency stop, не реализованный aggressive режим и Telegram DRY RUN. Расчёт не меняет каталог/лоты; предложение попадает только в локальный audit журнал. Нового подтверждённого дефекта не найдено.
- Изменённые файлы: только `CODEX_PROGRESS.md` для фиксации результата.
- Проверки: `py -3 -m pytest -q tests/test_pricing_model.py tests/test_profit_model.py tests/test_pricing_preview_command.py` — 57 passed; `py_compile pricing_model.py profit_model.py` и целевой `git diff --check` — exit 0.
- Следующая задача: проверить фильтрацию конкурентных предложений в read-only market preview.

## P3 — проверка фильтров read-only market preview
- Статус: DONE
- Результат: подтверждено, что preview строится только из локальных снимков, применяет только явные source/seller/rating критерии и пересчитывает направление/время по снимкам после фильтра. Реальные сканы, предложения и цены не выполнялись/не менялись; нового дефекта фильтрации не найдено.
- Изменённые файлы: только `CODEX_PROGRESS.md` для результата проверки.
- Проверки: покрытие фильтров входит в `tests/test_market_preview.py`; объединённый market набор ниже прошёл 46 тестов.
- Следующая задача: продолжить целостность локальной истории market snapshots.

## P3 — fail closed на duplicate keys в истории рынка
- Статус: DONE
- Результат: loader истории рынка отклоняет повторяющиеся JSON keys на любом уровне. Рыночные значения price/seller/rating и индекс `entries` больше не выбираются молча; повреждённая история блокирует как просмотр, так и append, без перезаписи.
- Изменённые файлы: `market_history.py`, `tests/test_market_history.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_market_history.py tests/test_market_model.py tests/test_market_preview.py tests/test_market_preview_command.py` — 46 passed; `py_compile market_history.py market_preview.py market_model.py` и целевой `git diff --check` — exit 0.
- Следующая задача: проверить P4 AI-консультанта на границы фактических данных, handoff и утечки prompt/input.

## P4 — повторная проверка детерминированного read-only консультанта
- Статус: DONE
- Результат: подтверждено, что `/ai` строит только локальный системный статус; консультант не использует generative API и не имеет пути к заказам, складу или ценовым мутациям. Сравнение своей цены требует совпадающей явно переданной валюты; текущие тесты проверяют конечность цены. Проверенной базы FAQ по-прежнему нет, поэтому customer product facts не добавлялись.
- Изменённые файлы: только `CODEX_PROGRESS.md` для результата проверки.
- Проверки: `py -3 -m pytest -q tests/test_ai_consultant.py tests/test_system_status.py` — 9 passed; `git diff --check` — exit 0.
- Следующая задача: сверить runbook offline backup и продолжить persistence audit.

## P5 — сверка runbook offline backup с CLI
- Статус: DONE
- Результат: инструкции соответствуют ручному CLI: create требует подтверждения остановки runtime, restore требует явного подтверждения и создаёт только новый каталог, существующие файлы не перезаписываются. `cryptography` уже присутствует в requirements и lock; инструкция для существующих установок соответствует setup. Live runtime не открывался.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: ранее в этой сессии `tests/test_runtime_backup.py` — 12 passed; `tests/test_updater_deployment_manifest.py` и `tests/test_telegram_update_handoff.py` вошли в общий зелёный запуск — всего 56 passed. Сам updater/restore не запускались.
- Следующая задача: проверить финансовые записи и purchase preview inputs на неоднозначный JSON и ограничения объёма.

## P3 — отклонять повторяющиеся поля финансовых записей
- Статус: DONE
- Результат: loader финансовых записей отклоняет duplicate JSON keys во всех вложенных объектах, включая `confirmed`, revenue/cost/commission; damaged input не превращается в отчёт и не переписывается.
- Изменённые файлы: `financial_preview.py`, `tests/test_financial_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_financial_preview.py tests/test_financial_analytics.py tests/test_financial_preview_command.py` — 28 passed; `py_compile financial_preview.py financial_analytics.py` и `git diff --check` — exit 0.
- Следующая задача: ограничить и валидировать сохранённые purchase preview candidates.

## P2/P3 — ограничить и строго читать purchase preview candidates
- Статус: DONE
- Результат: локальный purchase candidate loader теперь ограничен 2 MiB и 10 000 записей, отклоняет дубли JSON keys, а прямой renderer блокирует слишком большой список до расчёта. Это остаётся read-only DRY RUN.
- Изменённые файлы: `purchase_preview_text.py`, `tests/test_purchase_preview_text.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_purchase_preview_text.py tests/test_purchase_preview.py tests/test_market_model.py` — 62 passed; `py_compile purchase_preview_text.py` и `git diff --check` — exit 0. Никакие API и закупки не вызывались.
- Следующая задача: продолжить безопасную проверку P2/P3 persistence/restore путей и не выполнять внешние операции.

## P2/P3 — fail closed на duplicate keys в catalog audit JSONL
- Статус: DONE
- Результат: общий parser audit JSONL отвергает повторяющиеся поля в корневой записи и вложенном `details`. Чтение журнала и append нового события оба блокируются при неоднозначной истории; исходный файл не перезаписывается.
- Изменённые файлы: `catalog_audit.py`, `tests/test_catalog_audit.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_catalog_audit.py tests/test_catalog_command.py tests/test_catalog_quantity.py` — 33 passed; `py_compile catalog_audit.py` и `git diff --check` — exit 0.
- Следующая задача: продолжить persistence audit на оставшихся read-only локальных источниках; секретные Steam account/auth файлы не изменять.

## P1 — fail closed на watchdog admin chat state
- Статус: DONE
- Результат: fallback уведомлений ограничен 64 KiB, отвергает повторяющиеся JSON keys и требует положительный числовой chat ID; заданный `WATCHDOG_NOTIFY_CHAT_ID` сохраняет приоритет.
- Изменённые файлы: `watchdog_runner.py`, `tests/test_watchdog_runner.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_watchdog_runner.py tests/test_watchdog_model.py tests/test_heartbeat.py` — 47 passed; `py_compile watchdog_runner.py`; `git diff --check` — exit 0.
- Следующая задача: проверить bounded parsing для read-only manifests модулей.

## P5 — ограничить и валидировать read-only plugin manifests
- Статус: DONE
- Результат: manifest loader ограничен 1 MiB и 1000 записей, отклоняет duplicate JSON keys и некорректный UTF-8; файл остаётся только данными и не исполняется.
- Изменённые файлы: `plugin_preview.py`, `tests/test_plugin_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_plugin_preview.py tests/test_plugin_registry.py tests/test_watchdog_runner.py tests/test_watchdog_model.py tests/test_heartbeat.py` — 61 passed; `py_compile watchdog_runner.py plugin_preview.py`; `git diff --check` — exit 0.
- Следующая задача: продолжить аудит read-only локальных JSON sources; runtime-заказы и auth files не менять.

## P0/P1 — аудит duplicate JSON keys в общем loader vouchers.json
- Статус: BLOCKED
- Результат: обнаружено, что `bot.py:load_json` использует стандартный JSON parser для `vouchers.json`; при повторяющемся `admin_id` выбирается последнее значение. Общий parser обслуживает и другие runtime данные, а часть обработчиков использует fallback при ошибке, поэтому глобальное изменение без аудита всех путей записи может создать риск перезаписи состояния. В этой задаче production loader не менялся.
- Изменённые файлы: только этот журнал.
- Проверки: read-only анализ вызовов `load_json(DB_FILE, ...)`; тесты не запускались, код не изменялся.
- Следующий шаг: отдельный точечный аудит путей чтения/записи `vouchers.json` и изоляция проверки admin identity, сохраняя fail-closed поведение для мутаций.

## P0/P1 — неоднозначный admin_id в общем JSON loader
- Статус: DONE
- Результат: `load_json` отклоняет повторяющиеся ключи JSON любого уровня и возвращает существующий fail-closed default с диагностикой типа ошибки; duplicate `admin_id` больше не выбирает последнее значение. Файл не переписывается. Специальный строгий loader перед state mutations сохранён без изменений.
- Изменённые файлы: `bot.py`, `tests/test_json_state_loading.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_json_state_loading.py tests/test_panel_status_commands.py tests/test_funpay_readonly_commands.py tests/test_pin_delivery.py tests/test_playerok_orders.py tests/test_playerok_monitor.py` — 210 passed; `py_compile bot.py`; `git diff --check` — exit 0. Реальные API не вызывались.
- Следующая задача: продолжить P0 audit недетерминированных/повторных JSON reads в FunPay authorization and delivery state; Steam recipient validation остаётся блокирующей, пока независимый buyer ID не подтверждён.

## P1 — изолированная проверка process guard и Windows autostart
- Статус: DONE
- Результат: текущие тесты подтверждают блокировку второго экземпляра и условия автозапуска через mocks; два Windows-only теста среды пропущены на текущей платформе. Runtime бот не запускался.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_process_guards.py tests/test_win_autostart.py tests/test_watchdog_status.py tests/test_watchdog_runner.py` — 69 passed, 2 skipped.
- Следующая задача: безопасно проверить устойчивость read-only FunPay status и redaction по текущим регрессионным тестам; не выполнять API вызовы.

## P0 — read-only FunPay status и диагностика
- Статус: DONE
- Результат: регрессионные тесты read-only команд, панели, log redaction и risk прошли без обращения к реальным API.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_funpay_readonly_commands.py tests/test_panel_status_commands.py tests/test_log_redaction.py tests/test_funpay_risk.py` — 127 passed.
- Следующая задача: проверить recipient barrier тестами перед дальнейшим рассмотрением acceptance; реальные предложения не отправлять.

## P0 — Steam recipient barrier и неопределённые результаты
- Статус: DONE
- Результат: адресная регрессия подтвердила блокировку отсутствующего/несовпадающего независимого ожидаемого ID до сетевого вызова и существующую обработку неопределённого Steam результата без повтора. Достоверный источник ID всё ещё требует ручной attestation; это не открывает автоматическую выдачу.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_funpay_orders.py tests/test_steam_offer_service.py tests/test_steam_offer_status.py -k "recipient or partner_id or recipient_match or account_id"` — 44 passed, 311 deselected.
- Следующая задача: сохранять отправку заблокированной без independently confirmed Steam buyer ID.

## P4 — проверка локального AI-консультанта
- Статус: DONE
- Результат: интеграция использует локальные status/market snapshots и выдаёт read-only рекомендации; внешний AI API не вызывается, действия с заказами и ценами отсутствуют.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_ai_consultant.py tests/test_system_status.py tests/test_market_model.py tests/test_market_preview_command.py` — 34 passed.
- Следующая задача: сверить количество сетов и резервирование склада.

## P2 — quantity и FunPay asset reservation регрессии
- Статус: DONE
- Результат: изолированные тесты количества товара, каталога, выдачи PIN и FunPay asset reservation прошли; API и сделки не вызывались.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_stock_model.py tests/test_stock_adapter_funpay_reservation.py tests/test_pin_delivery.py tests/test_product_model.py tests/test_product_catalog.py` — 90 passed.
- Следующая задача: продолжить безопасный аудит P1/P2; не выполнять внешние операции.

## P1 — ZIP path traversal regression для Windows updater
- Статус: DONE
- Результат: добавлен temp-only тест с синтетическим ZIP entry `../escaped.txt`; установленный Windows PowerShell `Expand-Archive` не записывает файл вне extraction root. Проверил локальную реализацию cmdlet: per-entry validation и containment check выполняются до записи, поэтому production updater не менялся.
- Изменённые файлы: `tests/test_update_bot_integrity.ps1`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_update_bot_integrity.ps1` в Windows PowerShell 5.1 и PowerShell Core — обе PASS; `git diff --check -- tests/test_update_bot_integrity.ps1` — exit 0. Создавался и удалялся только временный синтетический каталог теста.
- Следующая задача: продолжить P1/P2 аудит безопасного восстановления и эксплуатации; сам updater не запускать.

## P0/P1 — безопасное чтение admin ID Telegram smoke verifier
- Статус: DONE
- Результат: fallback verifier использует `bot.DB_FILE` и `bot.load_json`, значит уважает `CARDBOT_DATA_DIR` и duplicate-key fail-closed поведение. Env override и загруженное значение принимаются только как положительный integer. Существующее локальное добавление проверки `/pricing_dry_run` сохранено.
- Изменённые файлы: `scripts/verify_telegram_handlers.py`, `tests/test_telegram_handler_checks.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_telegram_handler_checks.py` — 4 passed; `py_compile scripts/verify_telegram_handlers.py`; `git diff --check` — exit 0. Сам verifier/бот не запускался.
- Следующая задача: продолжить аудит безопасной обработки админских команд; не запускать live smoke verifier без изолированного runtime state.

## P1 — обзор offline restore и supplier HTTP boundaries
- Статус: DONE
- Результат: backup restore проверен статически: auth/decrypt precedes parse, paths reject traversal/absolute/drive forms and symlinks, file-count/expanded-size/manifest bounds enforced, digests verified before publication, destination must be new. Supplier adapter enforces HTTPS without embedded credentials, disables redirects, bounds streamed bytes/items/deadline, rejects duplicate keys and closes responses; no code issue found.
- Изменённые файлы: только этот журнал.
- Проверки: актуальные источники `runtime_backup.py`, `supplier_http.py` и существующие тесты изучены; прежние фактические запуски записаны выше в журнале (`runtime_backup` 12 passed; supplier HTTP/model/preview 91 passed). Внешние запросы и restore не выполнялись.
- Следующая задача: проверить P3 price dry-run boundary.

## P3 — проверка DRY RUN Auto Pricing
- Статус: DONE
- Результат: команда доступна только администратору, считает предложение из явных значений и журналирует локальный audit event; не вызывает сохранение каталога/ledger и не отправляет Steam offer или меняет площадочные лоты.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_pricing_preview_command.py tests/test_pricing_model.py tests/test_profit_model.py` — 57 passed; `py_compile pricing_model.py bot.py`; `git diff --check` — exit 0.
- Следующая задача: продолжить независимую задачу P1/P2, сохраняя реальные цены неизменными.

## P0-07 — запрет обработки админских FSM сообщений из другого чата
- Статус: DONE
- Результат: добавлены end-to-end regressions для активного Steam password prompt и catalog wizard draft. Сообщения из группы и личного чата не-администратора не доходят до secret handler и не продвигают/сохраняют admin draft. Production routing уже имел private-admin guard; код не менялся.
- Изменённые файлы: `tests/test_steam_session_validation.py`, `tests/test_catalog_wizard_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_steam_session_validation.py` — 6 passed; `tests/test_catalog_wizard_command.py tests/test_catalog_wizard.py` — 10 passed; `py_compile bot.py`; адресный `git diff --check` — exit 0.
- Следующая задача: продолжить P0-07 только при новом подтверждённом gap; реальные авторизационные и Steam операции не запускать.

## P1/P5 — повторная проверка Linux acceptance среды
- Статус: BLOCKED
- Результат: на текущей машине доступен `wsl.exe`, но `wsl.exe --list --quiet` подтвердил отсутствие установленных Linux distributions; `docker.exe` и `bash.exe` недоступны. Реальный Linux kernel acceptance для POSIX process locks здесь не проводится, Windows mocks не считаются его заменой. Системные компоненты не устанавливались.
- Изменённые файлы: только этот журнал.
- Проверки: read-only `Get-Command wsl.exe/docker.exe/bash.exe`; `wsl.exe --list --quiet` — WSL без установленного Linux distribution.
- Следующая задача: продолжать локальные Windows-verifiable задачи; повторить POSIX acceptance только в доступной Linux-среде.

## P1 — runtime/credential файлы исключены из Git
- Статус: DONE
- Результат: verifier подтвердил отсутствие запрещённых runtime-файлов в Git index; `.gitignore` и denylist покрывают актуальные runtime paths из `bot.py`, snapshots, ledger archives и `.scbkp` backups.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_runtime_file_policy.py` — 4 passed; `py -3 scripts/verify_no_tracked_runtime_files.py` — `ok: true`, пустой список; `git diff --check` — exit 0.
- Следующая задача: проверить Windows updater credential contract без чтения/изменения реального Credential Manager.

## P1 — статическая проверка updater credential contract
- Статус: DONE
- Результат: source-only проверка подтвердила синтаксис updater, использование Credential Manager, сохранение нового токена только после валидного GitHub SHA и отсутствие legacy DPAPI token-file path. Сам updater и Credential Manager не вызывались.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_update_bot_credential_manager.ps1` в Windows PowerShell 5.1 и PowerShell Core — обе PASS; `git diff --check -- tests/test_update_bot_credential_manager.ps1 update_bot.ps1` — exit 0.
- Следующая задача: продолжить независимые локально проверяемые пункты P1/P2; updater deployment/live операции не запускать.

## P1 — неоднозначные JSON поля Steam account profiles
- Статус: DONE
- Результат: текущий `services/steam_account_service.py` уже использует `object_pairs_hook` и отклоняет duplicate keys во всех JSON-объектах до выбора `active`, `steam_id` или `asf_bot`. Дополнительные изолированные regression cases в локальном diff подтверждают отказ и отсутствие перезаписи файла; production auth/profile config не менялась и не читалась.
- Изменённые файлы: `CODEX_PROGRESS.md`; локальные тестовые изменения `tests/test_steam_accounts.py` сохранены без перезаписи.
- Проверки: `tests/test_steam_accounts.py tests/test_steam_account_panel.py` — 5 passed на синтетических `tmp_path` данных.
- Следующая задача: продолжать независимые P1/P2 проверки; реальные профили и авторизация не затрагивались.

## P1 — переносимость runtime data paths
- Статус: DONE
- Результат: текущий resolver базирует default data directory на директории скрипта, а настроенный каталог разрешает отдельно; CWD на результат не влияет. Перемещение проверялось только на временных тестовых файлах.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_runtime_paths.py` — 3 passed; `py_compile runtime_paths.py`; `git diff --check` — exit 0.
- Следующая задача: продолжать независимый локально проверяемый P1/P2 участок без изменения Steam/FunPay auth и Playerok.

## P2 — fail-closed обработка уведомлений о низком остатке
- Статус: DONE (аудит существующей реализации)
- Результат: состояние эпизода записывается до отправки, поэтому timeout Telegram не создаёт дубликат; ошибка записи прекращает отправку, повреждённое состояние блокирует уведомление, исключение проверки перехватывается фоновым циклом.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_low_stock_alerts.py` — 20 passed. Первый запуск без `PYTHONPATH=.` не собрался (`ModuleNotFoundError: bot`); штатный повтор с корнем проекта в `PYTHONPATH` прошёл.
- Следующая задача: продолжить безопасные P1/P2 аудиты.

## P0-05 — read-only команды статуса FunPay
- Статус: DONE (аудит существующей реализации)
- Результат: `/fp`, `/fp status` и `/fp_status` направляются в read-only обработчики; изменение Golden Key вынесено в отдельную административную команду, а регрессионные проверки контролируют отсутствие сохранения из status handlers.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_funpay_readonly_commands.py` — 56 passed.
- Следующая задача: продолжить P1 проверку Windows запуска и эксплуатации.

## P1 — защита Windows запуска от второго экземпляра
- Статус: DONE (аудит существующей реализации)
- Результат: прямой запуск Python удерживает именованный singleton mutex; runner имеет свою блокировку; deployment mutex сериализует запуск с обновлением; recovery marker повторно проверяется перед запуском служб; блокировки освобождаются в `finally`. Реальный бот и updater не запускались.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_telegram_update_handoff.py` — 35 passed; это тесты контрактов исходного кода и порядка mutex, не проверка запуска Windows-процессов.
- Следующая задача: продолжить локально проверяемые задачи P1/P2, не выполняя live операции.

## P1 — watchdog recovery fail-closed
- Статус: DONE (аудит существующей реализации)
- Результат: watchdog ставит recovery marker выше перезапуска; при занятом или неопределённом Python mutex не запускает runner и не расходует restart budget; запись попытки атомарна, а при ошибке старта history откатывается или выполнение остаётся fail-closed. В рамках тестов subprocess подменён; рабочий runner не запускался.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_watchdog_runner.py tests/test_watchdog_history.py` — 30 passed.
- Следующая задача: продолжить безопасные локальные проверки P1/P2.

## P2 — поставщик: read-only HTTP каталог
- Статус: DONE (аудит существующей реализации)
- Результат: адаптер выполняет только GET, требует HTTPS без URL credentials, отключает redirect, ограничивает размер ответа и число позиций, отклоняет дубли ID/JSON-полей и скрывает подробности исключений. URL задаётся конфигурацией окружения; допустимые домены проектом не определены, поэтому allowlist без спецификации провайдеров не добавлялся. Сеть не вызывалась: тесты используют mock.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_supplier_http.py tests/test_supplier_status_command.py tests/test_supplier_catalog_command.py` — 40 passed.
- Следующая задача: продолжить безопасные локальные проверки P1/P2.

## P3 — Auto Pricing dry-run граница
- Статус: DONE (аудит существующей реализации)
- Результат: ценовая модель возвращает только `dry_run` либо `остановить`, учитывает минимальную рентабельную цену, верхнюю/нижнюю границы, лимит изменения и аварийную остановку; агрессивный режим без определённого правила блокируется. Telegram dry-run тестами защищён от записи каталога, ledger и Steam Offer; отдельный журнал предложений проверяется.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_market_model.py tests/test_market_preview.py` — 61 passed. Marketplace API не вызывались.
- Следующая задача: продолжить доступные локальные проверки P2/P3.

## P4 — граница реализации AI-консультанта
- Статус: BLOCKED (проверка текущего объёма)
- Результат: текущий `ai_consultant.py` — детерминированный read-only модуль рекомендаций, без AI API, утверждённой базы товаров/FAQ или способности вызывать инструменты. Новые ответы о товарах не добавлялись, чтобы не выдумывать характеристики и цены; самостоятельных действий с заказами, ценами и финансами нет.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_ai_consultant.py tests/test_panel_status_commands.py` — 58 passed.
- Причина блокировки расширения P4: отсутствуют проверенные записи товаров/FAQ и заданные пределы/конфигурация AI API. Без этих данных безопасно добавлять предметные консультации нельзя.
- Следующая задача: продолжить независимые технические проверки P5 и инфраструктуры, не выполняя внешние операции.

## P0-01 — административная установка независимо подтверждённого recipient
- Статус: DONE (проверка существующей реализации)
- Результат: `/fpreceiver` уже предоставляет private-admin процедуру аттестации Steam Account ID, проверяет допустимое состояние заказа, запрещает замену заданного ID и изменение после возможной отправки, записывает источник/оператора/время и не меняет резерв/статус. Acceptance runbook требует источник вне Trade URL и оставляет тест закрытым при незавершённом recipient review.
- Изменённые файлы: только этот журнал.
- Проверки: `tests/test_funpay_orders.py -k 'fpreceiver or recipient_verification or independently_recorded_recipient_mismatch' tests/test_steam_offer_service.py` — 14 passed, 331 deselected.
- Следующая задача: поддерживать live acceptance как BLOCKED до независимой ручной сверки и отдельного допуска; продолжать только безопасные изолированные проверки.

## P1 — Steam account profile duplicate JSON keys
- Статус: DONE
- Результат: `services.steam_account_service.загрузить_аккаунты()` теперь отклоняет любые повторяющиеся JSON-ключи, включая `active` и вложенные `steam_id`, вместо неявного выбора последнего значения. Данные профилей/credentials не читались и не менялись; тесты используют только временные фиктивные файлы.
- Изменённые файлы: `services/steam_account_service.py`, `tests/test_steam_accounts.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_steam_accounts.py tests/test_steam_account_panel.py` — 5 passed; `git diff --check -- services/steam_account_service.py tests/test_steam_accounts.py` — PASS.
- Следующая задача: продолжить только offline/read-only проверки; live acceptance остаётся заблокирован до ручного разрешения recipient review и отдельного допуска.

## P0-01 — recipient gate перед Steam POST (повторная сверка)
- Статус: PASS для кодового барьера; live acceptance остаётся BLOCKED.
- Результат: проверка использует partner, разобранный из неизменяемой trade URL строки; ожидаемый ID берётся из независимо аттестованного поля заказа. Для FunPay финальный guard повторно читает ledger и, удерживая lock до POST, сверяет актуальные expected ID, trade partner и asset reservation. Изменение ledger между preflight и POST блокирует вызов.
- Изменённые файлы: только этот журнал в рамках повторной сверки.
- Проверки: ранее в этой сессии `tests/test_funpay_orders.py -k 'fpreceiver or recipient_verification or independently_recorded_recipient_mismatch' tests/test_steam_offer_service.py` — 14 passed, 331 deselected; сетевые вызовы были замоканы.
- Ограничение: код не может самостоятельно подтвердить, что оператор выбрал верный аккаунт покупателя; поэтому фактический acceptance остаётся ручным.
- Следующая задача: не трогать real orders/резервы; продолжать только безопасную локальную разработку.

## P1/P0 — offline acceptance dry-run
- Статус: DONE для локального сценария; live acceptance по-прежнему не разрешён.
- Результат: существующий изолированный тест проходит FunPay recipient gate end-to-end на синтетическом order/ledger, использует in-memory reservation и mock Steam POST: mismatch блокируется до POST, matching проходит только через синтетический mock-ответ, replay не создаёт повтор. Точная безопасная команда и границы теста добавлены в `docs/ACCEPTANCE_RUNBOOK.md`.
- Изменённые файлы: `docs/ACCEPTANCE_RUNBOOK.md`, `CODEX_PROGRESS.md`.
- Проверки: `PYTHONPATH=. pytest -q tests/test_funpay_orders.py -k independently_recorded_recipient_mismatch_blocks_steam_post` — 1 passed, 337 deselected; `git diff --check -- docs/ACCEPTANCE_RUNBOOK.md` — PASS (только предупреждение Git о CRLF нормализации).
- Следующая задача: продолжать offline/read-only проверки; live acceptance требует ручного recipient review и отдельного допуска.

## P0-01 — поиск независимого источника recipient в документации
- Статус: BLOCKED (только live recipient resolution)
- Результат: просмотрены относящиеся к acceptance `docs/ACCEPTANCE_RUNBOOK.md`, `docs/CURRENT_STATE.md`, `docs/LAUNCH_READINESS_CHECKLIST.md`, `docs/READINESS_CHECKLIST.md` и `docs/ROADMAP.md`; они описывают mismatch, сохранённый резерв и процесс ручной сверки, но не содержат независимо подтверждённого Steam ID покупателя для проблемного заказа или достоверного источника такого ID. Другая завершённая сделка не является доказательством для этого заказа. Runtime ledger и Steam/FunPay не читались.
- Изменённые файлы: только этот журнал в рамках поиска.
- Проверки: read-only поиск по документации; числовые Steam ID в выводе замаскированы.
- Следующая задача: продолжать локальные кодовые проверки; live resolution и acceptance не выполнять без внешнего подтверждения.

## P2 — supplier HTTP catalog read chunk size
- Статус: DONE
- Результат: увеличен потоковый chunk с 1 байта до 64 KiB, чтобы не обрабатывать крупный ответ миллионами Python-итераций. Ограничения 2 MiB/10 000 позиций, запрет redirect, total deadline, fail-closed parsing и закрытие response не менялись; тестовый mock закрепляет используемую константу.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_supplier_http.py` — 26 passed; `git diff --check -- supplier_http.py tests/test_supplier_http.py` — PASS (Git предупреждает только о предстоящей CRLF-нормализации).
- Следующая задача: продолжить безопасные локальные P1/P2/P3 проверки; внешние API не вызывались.

## P0-07 — fail-closed структура admin state в FunPay recovery-командах
- Статус: DONE
- Результат: `/fpreceiver` и `/fpofferresolve` теперь прекращают обработку, если `vouchers.json` содержит валидный JSON не-объект (например, список), до вызова `.get`, чтения ledger или отправки ответа. Добавлен параметризованный регрессионный тест для обеих команд; при неверной структуре нет ledger read/write, аудита или Telegram reply.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k 'non_object_admin_state or fpreceiver_requires_private_configured_admin or fpofferresolve_rejects_sending_without_side_effects'` — 5 passed, 335 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — PASS.
- Следующая задача: продолжить безопасные P0/P1/P2 локальные участки.

## P0-07 — не-объектное admin state в recipient/recovery командах
- Статус: DONE
- Результат: `/fpreceiver` и `/fpofferresolve` теперь безопасно прекращают обработку при валидном JSON неверного типа, до чтения FunPay ledger или ответа в Telegram. Добавлена регрессия для обеих команд на синтетическом списке; проверяется отсутствие side effects.
- Изменённые файлы: `bot.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k 'non_object_admin_state or fpreceiver_requires_private_configured_admin or fpofferresolve_rejects_sending_without_side_effects'` — 5 passed, 335 deselected; `git diff --check -- bot.py tests/test_funpay_orders.py` — PASS.
- Следующая задача: продолжить точечный аудит Telegram handlers с авторизацией и malformed local state.

## P0-07 — central fail-closed validation for vouchers.json root type
- Статус: DONE
- Результат: общий `load_json` теперь требует JSON object для `DB_FILE` (`vouchers.json`); массив, строка или `null` возвращают штатный default и safe warning с типом ошибки. Файл не переписывается. Добавлены синтетические проверки loader; ранее добавленные recipient/recovery handler guards оставлены как defence in depth.
- Изменённые файлы: `bot.py`, `tests/test_json_state_loading.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_json_state_loading.py` — 9 passed; `tests/test_panel_status_commands.py -k 'non_object_database or general_message_router'` — 3 passed, 49 deselected; `tests/test_funpay_orders.py -k 'non_object_admin_state or fpreceiver_requires_private_configured_admin or fpofferresolve_rejects_sending_without_side_effects'` — 5 passed, 335 deselected; `git diff --check` по целевым файлам — PASS.
- Следующая задача: продолжить локальный P0/P1/P2 Telegram state audit; не менять Playerok и runtime данные.

## P0-07 — строгая схема admin_id в общем vouchers.json loader
- Статус: DONE
- Результат: для `DB_FILE` общий loader требует корневой JSON object и принимает `admin_id` только как `null` либо положительный signed-64-bit integer; `bool`, string, ноль, отрицательное и переполненное значения fail closed с безопасным warning по типу ошибки. Это исключает Python-равенство `True == 1` на authorization checks. Некорректный файл не переписывается; штатные `int` и `null` сохраняются. Recipient/recovery handlers дополнительно проверяют тип объекта.
- Изменённые файлы: `bot.py`, `tests/test_json_state_loading.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_json_state_loading.py` — 16 passed; `tests/test_panel_status_commands.py -k 'non_object_database or general_message_router'` — 3 passed, 49 deselected; `tests/test_funpay_orders.py -k 'non_object_admin_state or fpreceiver_requires_private_configured_admin or fpofferresolve_rejects_sending_without_side_effects'` — 5 passed, 335 deselected; `git diff --check` по целевым файлам — PASS.
- Следующая задача: продолжить P0/P1 обработчики статуса/callback с malformed local state; live-операции не запускать.

## P0-07 — nested vouchers schema and strict update path
- Статус: DONE
- Результат: общий validator применяется и при чтении, и перед update-write. Если `vouchers` задан, он обязан быть object; отсутствующее legacy-поле допускается. Некорректная схема не доходит до admin handlers и не может быть перезаписана через strict loader. Тесты проверяют корневые типы, admin ID, nested vouchers и неизменность файлов.
- Изменённые файлы: `bot.py`, `tests/test_json_state_loading.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_json_state_loading.py` — 20 passed; `tests/test_panel_status_commands.py -k 'non_object_database or general_message_router'` — 3 passed, 49 deselected; `tests/test_funpay_orders.py -k 'non_object_admin_state or fpreceiver_requires_private_configured_admin or fpofferresolve_rejects_sending_without_side_effects'` — 5 passed, 335 deselected; `git diff --check` — PASS.
- Следующая задача: продолжить проверку Telegram callbacks/admin persistence с malformed local state.

## P0-04 — не перезаписывать повреждённый FunPay config при установке ключа
- Статус: DONE
- Результат: `/fp`, `/fp status`, `/fp_status` остаются read-only и fail-closed для malformed config. Дополнительно `/fp_set_key` теперь строго читает текущую конфигурацию через `load_json_for_update`, проверяет корневой object и строковый тип существующего `golden_key`; при parse error или неверной структуре сообщает об отказе и не сохраняет конфиг/ключ, не выполняет ping. Исправление не читает и не меняет runtime Golden Key.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_readonly_commands.py` — 59 passed; `git diff --check -- bot.py tests/test_funpay_readonly_commands.py` — PASS.
- Следующая задача: продолжить локальную проверку других FunPay read/write границ без вызова реальных API.

## P0-04 — запрет перезаписи повреждённого FunPay config общим writer
- Статус: DONE
- Результат: общий `save_json` теперь строго проверяет уже существующий `funpay_config.json` до создания временного файла; повреждённый JSON, неверный корневой тип или нестроковый `golden_key` блокируют любую запись (включая фоновые сохранения и переключатели) с сохранением исходных байтов. Strict update loader выполняет схематическую проверку FunPay config. Добавлены изолированные тесты отказа без API/торговых операций.
- Изменённые файлы: `bot.py`, `tests/test_json_state_loading.py`, `tests/test_json_state_saving.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_json_state_loading.py` — 24 passed; `tests/test_json_state_saving.py` — 3 passed; `tests/test_funpay_readonly_commands.py` — 59 passed; `git diff --check` — PASS.
- Следующая задача: продолжить точечный аудит Telegram/FunPay state write paths на безопасную обработку повреждённого локального состояния.

## P0-04 — безопасная startup migration FunPay config
- Статус: DONE
- Результат: startup migration теперь использует строгую загрузку существующей конфигурации; неверный тип корня или невалидная/отрицательная workflow version блокирует миграцию до любых изменений объекта и записи. Валидная миграция сохраняет явно выключенную автовыдачу.
- Изменённые файлы: `bot.py`, `tests/test_json_state_loading.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_json_state_loading.py` — 30 passed; `git diff --check` по целевым файлам — PASS. Во время разработки тест выявил мутацию объекта до проверки версии; порядок guard исправлен и повторный тест прошёл.
- Следующая задача: точечно проверить FunPay config writers в сообщениях чата и фоновой синхронизации на fail-closed поведение.

## P0-02/P0-04 — fail-closed tracking state в FunPay chat poller
- Статус: DONE
- Результат: если `seen_msgs` или `seen_input_events` имеют неверный тип либо нестроковое значение, chat poller теперь останавливается до HTTP-запроса и обработки событий. Общая проверка FunPay config блокирует запись некорректной tracking-схемы, чтобы другие writers не затёрли состояние. Допустимые исторические fingerprint-строки и текущие hash-форматы не меняются.
- Изменённые файлы: `bot.py`, `tests/test_funpay_chat_messages.py`, `tests/test_json_state_loading.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_chat_messages.py` — 8 passed; `tests/test_json_state_loading.py` — 34 passed; `tests/test_telegram_update_handoff.py` — 35 passed; `git diff --check` по целевым файлам — PASS.
- Следующая задача: проверить согласованность фоновых FunPay config writes с административными настройками; не выполнять внешние сообщения/выдачу.

### Дополнительная проверка tracking persistence
- Результат: повторный аудит подтвердил, что до Steam POST сохраняется durable order state `sending`, а неопределённый ответ переводится в `delivery_uncertain`; replay payment/input использует ключ заказа и статусы ledger. Сбой сохранения chat fingerprint не является основанием для повторного Steam POST.
- Проверки: `tests/test_funpay_orders.py -k 'unknown_steam_result_is_durable_and_replay_keeps_reservation_without_retry or replayed_trade_url_never_sends_second_offer or replayed_payment_reuses_order_and_reserves_once or payment_replay_recovers_reservation_write_failure_without_reusing_asset or post_offer_ledger_write_failure_retries_once_and_blocks_replay'` — 16 passed, 324 deselected.

## P0-04/P1 — сериализация FunPay config mutations
- Статус: DONE
- Результат: подтверждённую stale-snapshot гонку закрывает `update_funpay_config`: под одним `RLock` каждое изменение перечитывает строгую актуальную конфигурацию и меняет только относящиеся к операции поля. На неё переведены все FunPay config write paths (background raise timestamps, chat reply/poll tracking, startup migration, key setter, админские toggles); явное выключение автовыдачи не перезаписывается старым background snapshot.
- Изменённые файлы: `bot.py`, `tests/test_json_state_saving.py`, `tests/test_json_state_loading.py`, `tests/test_funpay_chat_messages.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: объединённый целевой набор четырёх файлов — 106 passed; `python -m py_compile bot.py` — PASS; `git diff --check` по целевым файлам — PASS. Отдельная regression проверяет сохранение актуального `auto_delivery_funpay=False` при фоновой записи и отказ при malformed tracking config.
- Следующая задача: проверить чтение FunPay delivery policy и фоновых timestamps на fail-closed обработку неверных типов без внешних запросов.

## P0-04/P0-05 — fail-closed FunPay policy и lot-raise timestamps
- Статус: DONE
- Результат: delivery policy при неверном корневом типе возвращает `allow_chat_trade_url=False` и `auto_delivery=False`. Перед profile/raise запросами проверяются оба локальных timestamp: bool, отрицательные, нечисловые и non-finite значения блокируют lot raise с безопасной диагностикой; homepage connectivity check остаётся единственным запросом.
- Изменённые файлы: `bot.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_readonly_commands.py` — 67 passed; `python -m py_compile bot.py` — PASS; `git diff --check` — PASS. Использованы только mock-сессии; реальных запросов FunPay не было.
- Следующая задача: сверить текущую проверку Steam получателя на границе отправки с активными регрессионными тестами P0-01.

## P0-01 — финальная recipient проверка перед Steam POST
- Статус: DONE
- Результат: проверено, что `send_trade_offer` после извлечения Steam Account ID из URL добавляет фактический `trade_partner_id` в authorization и повторно валидирует FunPay ledger под order lock непосредственно перед Steam POST. Независимый `expected_steam_partner_id` сверяется с URL partner и текущим recipient ledger; неизвестный/несовпадающий recipient блокируется. Укреплён тест, подтверждающий фактический partner на финальной проверке. Реальный заказ `AL2A2JLW` не читался и не изменялся.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_steam_offer_service.py` — 7 passed; recipient/auth набор в `tests/test_funpay_orders.py` — 10 passed, 330 deselected; `git diff --check` — PASS.
- Следующая задача: сверить ключевые P0-02 повторы/неопределённый результат на уровне durable ledger и final POST lock.

## P0-02 — защита от повторной отправки
- Статус: DONE
- Результат: проверено, что состояние `sending` сохраняется в ledger до Steam-вызова; повтор `sending`, `delivery_uncertain` и уже созданного offer блокируется; timeout остаётся неопределённым, резерв сохраняется. Финальная проверка актуального FunPay ledger и Steam POST выполняются под одним `funpay_orders_lock`.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: целевой набор ledger write failure, replay после рестарта/timeout, повторного payment/trade URL и lock через POST — 17 passed, 323 deselected.
- Следующая задача: проверить атомарность reserve/consume/restore asset IDs в stock cache и order ledger.

## P0-03/P0-04 — reserve, consume, restore и stock cache
- Статус: DONE
- Результат: локальный аудит подтвердил journal-first резерв (ledger раньше cache), удержание reservation при ошибках cache/ledger, durable tombstones для проданных assets и проверяемое идемпотентное восстановление только точных reservation assets. Потеря или дублирование товара при частичном отказе предотвращается fail-closed удержанием резерва.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: релевантный subset `tests/test_funpay_orders.py` (reserve/restore/consume, запись сбоев, concurrent payment, tombstones, cold start) — 16 passed, 324 deselected.
- Следующая задача: проверить P1 запуск Windows и одновременный второй экземпляр на реально вызываемый startup guard.

## P1 — Windows single-instance guards
- Статус: DONE
- Результат: проверено: `run_bot.ps1` удерживает launcher mutex до завершения child/restart loop; `bot.py` дополнительно блокирует прямые повторы своим mutex, а startup проверяет update-recovery marker и deployment guard до polling. Watchdog не расходует restart budget при занятом или неопределённом Python mutex. Production запуск не выполнялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: Windows launcher/Python guard — 1 passed; runner mutex gate — 1 passed; `tests/test_process_guards.py` — 10 passed, 2 skipped (POSIX-only integration cases).
- Следующая задача: проверить watchdog heartbeat/recovery и остановку перезапуска при невалидном runtime state.

## P1 — heartbeat и watchdog recovery
- Статус: DONE
- Результат: проверены атомарная запись heartbeat/history, fail-closed pause на missing/corrupt/non-finite state и recovery marker, bounded restart budget, mutex probe и откат history при ошибке запуска. Реальный watchdog/process restart не запускались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_heartbeat.py`, `tests/test_watchdog_history.py`, `tests/test_watchdog_model.py`, `tests/test_watchdog_runner.py`, `tests/test_watchdog_status.py` — 56 passed.
- Следующая задача: проверить updater backup/rollback guard и целостность manifest без применения обновления.

## P1 — updater backup, rollback и manifest
- Статус: DONE
- Результат: проверены local rollback/backup/hash/recovery-marker сценарии в изолированном temp directory и deployment manifest: явный import closure, безопасные относительные пути, отсутствие runtime state/credentials и наличие required application files. Updater не запускался в режиме обновления; сеть и локальные данные проекта не затрагивались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_update_bot_integrity.ps1` (Windows PowerShell) — PASS; `tests/test_updater_deployment_manifest.py` — 9 passed.
- Следующая задача: проверить изолированное резервное копирование runtime state и безопасную проверку/восстановление архива.

## P1 — runtime backup tool
- Статус: DONE
- Результат: проверены offline-only create/verify/restore пути, encryption/authentication, size/path limits, no-overwrite и staging publish. Тесты запущены в доступном Python 3.15, где `cryptography` уже установлена; проектные venv Python 3.12 по-прежнему без этой зависимости. Ничего не устанавливали; реальные runtime данные не читались и не копировались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3.15 -m pytest tests/test_runtime_backup.py` — 12 passed.
- Ограничение: тесты не выполнены под Python 3.12, используемым проектным venv; установка отсутствующей зависимости не выполнялась.
- Следующая задача: продолжить независимые безопасные задачи P1/P2/P5.

## P1 — Telegram FunPay dashboard
- Статус: DONE
- Результат: read-only dashboard command/callback доступны только владельцу в private chat, callback повторно проверяет admin identity; недоверенные ledger поля HTML-экранируются и ограничиваются по длине, зарегистрированные секреты не попадают в order views.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: dashboard ownership/diagnostic gates — 6 passed; recent order view bounds/owner/secret redaction — 3 passed.
- Следующая задача: проверить P2 единицы складского учёта для 1- и 5-set товаров и резервов.

## P2 — stock units для 1-set/5-set товаров
- Статус: DONE
- Результат: подтверждено, что доступный Steam stock считается как полные card sets, FunPay reservations используют то же значение `sets_total`, а order parser/model допускают ровно 1 или 5 sets per item с проверенным положительным quantity. Проданные считаются только в `completed`, некорректные резервы и пересечения asset IDs fail closed.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_stock_adapter_funpay_reservation.py` + `tests/test_stock_model.py` — 32 passed; payment 1/5-set/quantity и sold-accounting subset — 18 passed.
- Следующая задача: проверить supplier catalog import preview на read-only поведение и подтверждённую схему данных.

## P2 — supplier catalog/import preview
- Статус: DONE
- Результат: `/supplier_catalog` выполняет только read-only каталог; `/supplier_import_preview` требует явное сопоставление и уникальный внешний ID, проверяет local ID и валюту, показывает локальный остаток 0, не пишет каталог, склад, thresholds или audit и не покупает товар. В текущей проверке реальные supplier API не вызывались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: supplier catalog command, preview, adapter model и HTTP mock suites — 100 passed; `git diff --check` — PASS.
- Следующая задача: проверить P2 low-stock notification thresholds, повторные оповещения и устойчивость состояния.

## P3 — Auto Pricing расчёт и DRY RUN
- Статус: DONE
- Результат: проверены локальный расчёт минимальной рентабельной цены, ограничения на резкие изменения, аварийная остановка и команда `/pricing_dry_run`; dry-run не изменяет каталог/лоты и сохраняет только запись в локальный аудит. Фильтры market preview применяются к локальной истории; внешние API и реальные цены не затрагивались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_market_model.py tests/test_market_preview.py tests/test_market_preview_command.py` — 66 passed; `git diff --check` — PASS.
- Следующая задача: проверить P4 AI-консультант на ответы только из подтверждённой базы знаний и безопасную передачу оператору.

## P4 — AI-консультант, admin diagnostics
- Статус: DONE
- Результат: проверена read-only команда `/ai` для владельца в личном чате. Неизвестные состояния остаются неизвестными; сравнение цен требует конечную цену и совпадающую валюту. Команда не делает запросы к Steam или другим API и не выполняет торговых действий. Это диагностическая функция, не пользовательский FAQ-консультант.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_ai_consultant.py tests/test_panel_status_commands.py -k "ai or consultant"` — 20 passed, 38 deselected.
- Следующая задача: P5 — аудит тестов/моделей интеграций на сохранение изоляции Playerok.

## P4 — подтверждённая товарная FAQ-база и операторский handoff
- Статус: BLOCKED
- Результат: локально не найдено подтверждённой FAQ-базы и реализации передачи покупательского вопроса оператору; `/ai` — только admin diagnostics. Вымышленные характеристики или произвольный канал связи не добавлялись.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: поиск по `ai_consultant.py`, `bot.py`, `tests`; связанные admin diagnostics tests — 20 passed.
- Необходимое действие: предоставить подтверждённые ответы по товарам и определить существующую точку handoff либо подтвердить желаемый рабочий процесс.
- Следующая задача: проверить независимую P5 изоляцию интеграций.

## P2 — финансовая аналитика (read-only)
- Статус: DONE
- Результат: расчёт использует только подтверждённые записи с явными revenue/cost/commission; неполные, неподтверждённые, повреждённые и превышающие лимиты данные не превращаются в оценки. Предпросмотр не меняет записи и ограничен по размеру/количеству.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_financial_analytics.py tests/test_financial_preview.py` — 24 passed.
- Следующая задача: проверить сохранность Playerok-интеграции профильными тестами.

## P5 — проверка изоляции Playerok
- Статус: DONE
- Результат: профильные monitor/orders suites прошли; в текущей работе файлы Playerok и их обработчики не изменялись. В смешанном `bot.py` уже присутствуют локальные изменения Playerok из существующего diff, которые сохранены и не переписывались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_playerok_monitor.py tests/test_playerok_orders.py` — 81 passed; обзор диффа `bot.py` без изменений Playerok-секторов.
- Следующая задача: продолжить с ближайшей безопасной незавершённой задачи P1/P2; прежде сверить журнал и локальный diff, чтобы не повторять выполненное.

## P5 — оценка необходимости миграции хранилища
- Статус: BLOCKED
- Результат: production-код использует локальные JSON/JSONL и атомарную замену для отдельных файлов; SQLite/PostgreSQL persistence path не найден. В локальных данных/документации нет измерений нагрузки или согласованной схемы для обоснования миграции. Смена backend без этих подтверждений создаст ненужный риск для данных.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: read-only поиск persistence реализаций и записей roadmap/progress; миграции или подключения к runtime данным не выполнялись.
- Необходимое действие: принимать решение о миграции только при появлении измеренного ограничения текущего хранилища и утверждённого плана обратимой миграции.
- Следующая задача: продолжить независимые локальные задачи P1/P2/P5, не повторяя уже пройденные пункты.

## P1/P5 — runtime-файлы исключены из Git
- Статус: DONE
- Результат: denylist покрывает data paths из `bot.py`, тест проверяет ignore patterns для runtime ledgers, backups, stock/catalog и updater state. Полный verifier не нашёл tracked runtime-файлов.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_runtime_file_policy.py` — 4 passed; `scripts/verify_no_tracked_runtime_files.py` — `ok: true`, `tracked_runtime_files: []`.
- Следующая задача: продолжить независимую безопасную P1/P2 работу по дорожной карте.

## P2 — безопасность мастера каталога
- Статус: DONE
- Результат: проверена обработка ошибки сохранения/дубликата и граница FSM: неадминский пользователь и групповой чат не могут продвинуть черновик; при ошибке хранилища бот не подтверждает добавление. Внешние операции и запись заказов запрещены mocks в тесте.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_catalog_wizard_command.py tests/test_catalog_wizard.py tests/test_product_catalog.py` — 34 passed.
- Следующая задача: продолжить ближайшую безопасную незавершённую задачу P1/P2/P5.

## P2/P3 — общие Decimal monetary limits
- Статус: DONE
- Результат: проверены общие лимиты диапазона и значащих цифр в товарной модели, profit, purchase preview, replenishment и supplier calculations. Новых несоответствий тесты не выявили; production-код в этой задаче не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_decimal_limits.py tests/test_product_model.py tests/test_profit_model.py tests/test_purchase_preview.py tests/test_replenishment_model.py tests/test_supplier_model.py` — 110 passed.
- Следующая задача: продолжить ближайшую безопасную незавершённую задачу дорожной карты.

## P2 — каталог и публичный storefront preview
- Статус: DONE
- Результат: проверен read-only локальный каталог и пользовательский предпросмотр: HTML-экранирование и secret redaction, ограничение длины, отсутствие внутренних cost/source данных, явное указание что реальный остаток не подтверждается и покупку/выдачу выполняет оператор. Реальные лоты/заказы не затронуты.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_storefront_preview.py tests/test_catalog_command.py` — 31 passed.
- Следующая задача: продолжить ближайшую безопасную незавершённую задачу дорожной карты.

## P2 — статус поставщика
- Статус: DONE
- Результат: status command остаётся read-only и admin-only, конфигурация/token/query secrets редактируются, HTTP client и внешний запрос не создаются.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_supplier_status.py tests/test_supplier_status_command.py` — 8 passed.
- Следующая задача: продолжить следующую безопасную незавершённую задачу дорожной карты.

## P1/P2 — Telegram read-only handler smoke check
- Статус: DONE
- Результат: one-shot smoke прошёл для read-only admin handler набора и storefront list/detail. Использовались синтетический admin ID и отдельный новый temp `CARDBOT_DATA_DIR`; polling и внешние API не запускались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `scripts/verify_telegram_handlers.py` — `ok: true`, все 23 handler checks true.
- Следующая задача: продолжить ближайший безопасный пункт P1/P2/P5; ручные gates для независимой идентификации Steam recipient и подтверждённой связи заказа с товаром сохраняются.

## P2/P0 — fail-closed резервирование и карточка заказа
- Статус: DONE
- Результат: актуальные изменения складского projection скрывают assets при malformed/unknown reservation state и cross-allocation; частичные пороговые границы валидируются. Карточка FunPay заказа различает Steam partner из URL и independently confirmed expected ID, экранирует поля и ограничивает размер сообщения. Runtime ledger и заказы не читались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: stock adapter/model/threshold/file suites — 45 passed; order card/dashboard subset — 9 passed, 46 deselected; PIN delivery и fail-closed FunPay ledger — 32 passed.
- Следующая задача: продолжить ближайшую безопасную незавершённую задачу дорожной карты.

## P2 — low-stock alerts
- Статус: DONE
- Результат: уведомление строится только по явно заданному threshold; episode state валидируется и ограничен. Состояние episode атомарно сохраняется до Telegram send, повтор подавляется после uncertain send; восстановление stock/изменение порога завершает старый episode. Corrupt state блокирует отправку.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_low_stock_alerts.py`, `tests/test_stock_thresholds.py`, `tests/test_stock_threshold_file.py` — 33 passed; `git diff --check` — PASS.
- Следующая задача: проверить P3 pricing preview/DRY RUN на отсутствие writes и защиту от цены ниже себестоимости/минимальной маржи.

## Контрольный regression run текущего дерева
- Статус: DONE
- Результат: полный локальный pytest suite прошёл в Python 3.15; внешние операции, бот и updater не запускались.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `py -3.15 -m pytest -q` — 1467 passed, 2 skipped; `compileall` CI subset — PASS; `verify_no_tracked_secrets.py` — пустой список; `verify_no_tracked_runtime_files.py` — пустой список; `verify_line_endings.py` — PASS; `git diff --check` — PASS с предупреждениями о CRLF нормализации.
- Ограничение: полный suite выполнялся в Windows/Python 3.15; Linux/POSIX lock kernel tests здесь не исполнялись, а проектные CI matrix версии 3.11/3.12 отдельно не запускались.
- Следующая задача: продолжить разработку по roadmap; live recipient identity, FunPay lot mapping и FAQ source остаются ручными/данными gates.

## P4 — grounded product FAQ preview
- Статус: DONE для admin preview; buyer-facing ответы и AI handoff не реализованы.
- Результат: добавлен `/faq_preview product_id вопрос`, доступный только владельцу в личном чате. Черновик выводится только из каталожных полей name/category, sale_price/currency или delivery_method. Unknown/multi-intent и stock questions fail closed для ручной проверки; purchase cost/source/quantity не используются. Текст HTML-экранируется и помечается как неотправленный покупателю. Каталог является локальным вводом оператора, не отдельной проверенной FAQ-базой.
- Изменённые файлы: `product_faq.py`, `bot.py`, `admin_help.py`, `telegram_handler_checks.py`, `scripts/verify_telegram_handlers.py`, `docs/ROADMAP.md`, `tests/test_product_faq.py`, `tests/test_faq_preview_command.py`, `tests/test_admin_help.py`, `tests/test_telegram_handler_checks.py`, `update_bot.ps1`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_product_faq.py tests/test_faq_preview_command.py tests/test_admin_help.py tests/test_telegram_handler_checks.py` — 22 passed; isolated `scripts/verify_telegram_handlers.py` — all 24 checks true; `py_compile product_faq.py bot.py`; `git diff --check` — PASS.
- Следующая задача: продолжить P4, только если есть подтверждённые FAQ-факты и согласованный process handoff; иначе идти к следующей безопасной roadmap-задаче.

## P1 — updater manifest включает FAQ-модуль
- Статус: DONE
- Результат: полный Python 3.12 suite выявил, что `$ApplicationFiles` не включал новый imported `product_faq.py`. Модуль добавлен в явный deployment manifest; updater не запускался.
- Изменённые файлы: `update_bot.ps1`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_updater_deployment_manifest.py` — 9 passed; PowerShell AST parse `update_bot.ps1` — PASS; полный suite после исправления на Python 3.12 — 1482 passed, 2 skipped; secret/runtime verifiers — пустые списки; line-ending policy — PASS; `git diff --check` — PASS. До исправления полный suite на Python 3.12 показал 1481 passed, 2 skipped и ровно 1 отказ этой проверки manifest.
- Следующая задача: продолжить локально проверяемые P1/P2 задачи; повторный полный suite не нужен для однострочного manifest fix, релевантный manifest suite прошёл.

## P3 — pricing dry-run и фильтры рынка
- Статус: DONE (профильная проверка текущей реализации)
- Результат: проверены защитный расчёт цены, минимальная рентабельная цена, ограничения и аварийная остановка; команды Telegram остаются read-only, dry-run предложение журналируется локально. Проверены фильтры источников/исключённых продавцов/рейтинга только в предпросмотре. Подтверждённых дефектов не найдено; production-код не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_market_preview.py tests/test_market_preview_command.py` — 46 passed.
- Следующая задача: аудит локального P5 состояния резервного копирования и восстановления, включая безопасные ограничения и проверяемые rollback сценарии.

## P5 — аудит локального backup/restore
- Статус: DONE (профильная проверка текущей реализации)
- Результат: проверены offline/encrypted backup, проверка целостности, ограничения путей/размеров, публикация восстановления без перезаписи и CLI gate. Инструмент изолирован от бота/updater; runtime данные в проверке не использовались. Подтверждённых дефектов не найдено; production-код не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_runtime_backup.py tests/test_runtime_file_policy.py` — 16 passed.
- Следующая задача: проверить Windows single-instance, запускные guard и watchdog изолированными тестами; не запускать бота.

## P1 — Windows single-instance и watchdog
- Статус: DONE для Windows-локального тестового объёма
- Результат: Windows process guard, автозапуск и watchdog runner/status проходят; POSIX flock-тесты корректно пропущены, поскольку этот kernel-specific путь запускается в Linux CI. Бот, watchdog service и polling не запускались; код не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_process_guards.py tests/test_win_autostart.py tests/test_watchdog_runner.py tests/test_watchdog_status.py` — 69 passed, 2 skipped (POSIX flock — Linux CI).
- Следующая задача: проверить heartbeat, историю watchdog и восстановление после последовательных сбоев.

## P1 — heartbeat и watchdog recovery
- Статус: DONE (профильная проверка текущей реализации)
- Результат: проверены атомарная запись heartbeat, восстановление после временной ошибки записи, окно/лимит перезапусков, fail-closed обработка повреждённых данных и read-only статус. Watchdog/service и бот не запускались; подтверждённых дефектов не найдено, код не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_heartbeat.py tests/test_watchdog_history.py tests/test_watchdog_model.py tests/test_watchdog_status.py` — 30 passed.
- Следующая задача: проверить блокировку запуска и сохранение recovery marker updater.

## P1 — updater rollback/recovery gate
- Статус: DONE (регрессионная проверка текущей реализации)
- Результат: подтверждено, что recovery marker блокирует Python/batch/watchdog запуск, updater не снимает marker при неполном rollback, а статус диагностики read-only. Изолированный PowerShell сценарий использовал временные тестовые данные; updater/бот на проекте не запускались. Подтверждённых дефектов не найдено, production-код не менялся.
- Изменённые файлы: `CODEX_PROGRESS.md`.
- Проверки: `tests/test_telegram_update_handoff.py` — 35 passed; `tests/test_update_bot_integrity.ps1` — PASS.
- Следующая задача: независимая идентификация Steam recipient и достоверная FunPay lot→product связь остаются ручными/data gates; продолжить локально проверяемый пункт дорожной карты.

## P0-01 — обязательная регистрация процедуры expected recipient
- Статус: DONE
- Результат: `/fpreceiver` уже реализован как private-admin команда с явным независимым подтверждением, неизменяемой записью expected Steam ID и запретом изменения после начала/неопределённой отправки. Обнаружено, что команда отсутствовала в fail-closed `REQUIRED_COMMANDS`; добавлена обязательная проверка регистрации и регрессия, которая требует ошибку при отсутствии handler. Заказ, резерв, Trade URL, Steam и FunPay данные не менялись.
- Изменённые файлы: `telegram_handler_checks.py`, `tests/test_telegram_handler_checks.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_telegram_handler_checks.py tests/test_funpay_orders.py -k "telegram_handler or independent_recipient or expected_recipient or fpreceiver"` — 21 passed, 324 deselected; `git diff --check` — PASS.
- Следующая задача: повторно проверить, что реальный список зарегистрированных Telegram handlers удовлетворяет расширенному fail-closed набору; затем продолжить локально проверяемый backlog.
- Дополнительная интеграционная проверка после изменения: безопасный импорт с синтетическим Telegram token и отдельным временным CARDBOT_DATA_DIR; `validate_required_handlers(bot.bot.message_handlers)` — 46 команд зарегистрированы, `fpreceiver` присутствует. Polling не запускался.

## P2 — повторная проверка FunPay lot→product source
- Статус: BLOCKED (доверенная схема отсутствует в локальном event payload)
- Результат: текущий parser получает system message `id/author/html` и очищенный текст; регистрация платежа строит стабильный ключ по FunPay order number и выводит число Steam sets из текста. Авторитетный lot/product ID в локальном контракте и тестовых fixtures не присутствует. Не добавлял сопоставление по названию/Trade URL и не менял заказные данные.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k "extract_paid_order_events or payment_event_with_unrecognized_order_description or payment_history_extractor"` — 4 passed; read-only проверены parser и регистрация платежа.
- Следующая задача: продолжить независимую локальную задачу P4; lot mapping остаётся закрытым до достоверного идентификатора источника.

## P0-02 — replay и отказ persistence после Steam POST
- Статус: DONE (профильная повторная проверка)
- Результат: повторный POST блокируется в состояниях `sending`, `delivery_uncertain` и при сохранённом offer ID; двойная ошибка сохранения оставляет на диске исходный `sending`, который startup recovery переводит в `delivery_uncertain` с сохранением резерва. Ошибка audit после сохранённого offer не скрывает offer ID и явно сообщается.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py -k "post_offer_ledger_write_failure or audit_log_failure_after_offer_persistence or concurrent_funpay_buyer_input or created_unconfirmed_offer_id_is_durable or unknown_steam_result_is_durable"` — 8 passed.
- Следующая задача: продолжить безопасные локальные P4/P5 пункты.

## P2 — explicit FunPay quantity fail-closed
- Статус: DONE
- Результат: не ограничивать явно указанное количество значением 100 и не превращать большие/неоднозначные количества в меньшую автоматическую выдачу. Значения выше поддержанного лимита, ноль, слишком длинные и количества с разделителем тысяч отправляются на ручную проверку без резерва и без запроса Trade URL.
- Изменённые файлы: `order_parser.py`, `funpay_orders.py`, `bot.py`, `tests/test_order_parser.py`, `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_order_parser.py tests/test_funpay_orders.py` — 353 passed; `git diff --check -- order_parser.py tests/test_order_parser.py funpay_orders.py bot.py` — PASS (предупреждение Git о нормализации CRLF).
- Следующая задача: безопасно проверить оставшиеся локальные P4/P5 задачи; независимые expected-recipient/lot mapping data gates остаются заблокированы без доверенного источника.

## P4 — FAQ intent word-boundary safety
- Статус: DONE
- Результат: исправлено ложное определение намерения по подстроке внутри слова (например, «оценить» не вызывает ответ с ценой). Неоднозначные фразы «получить скидку» и «сколько стоит и как получить» отправляются оператору; ответ о способе выдачи формируется только для явных формулировок про товар/заказ.
- Изменённые файлы: `product_faq.py`, `tests/test_product_faq.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_product_faq.py tests/test_faq_preview_command.py` — 18 passed (после расширения теста); `git diff --check -- product_faq.py tests/test_product_faq.py` — PASS. Первоначальный расширенный прогон обнаружил неоднозначный mixed-intent случай; он исправлен и повторная проверка прошла.
- Следующая задача: сверить ограничения P3 по dry-run/аварийной остановке и проверить соответствующие тесты.

## P3 — dry-run pricing limits and emergency stop
- Статус: DONE (профильная проверка текущей реализации)
- Результат: подтверждено, что расчёт выдаёт только `dry_run`/`остановить`, аварийная остановка и неподдерживаемый агрессивный режим не возвращают применимую цену, минимальный рентабельный floor соблюдается, а слишком резкое изменение блокируется. Сетевые и ценовые операции не выполнялись; код не менялся.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pricing_model.py tests/test_profit_model.py tests/test_market_preview.py tests/test_market_model.py` — 74 passed; `git diff --check` по этим файлам — PASS (Git выдал предупреждения о нормализации CRLF).
- Следующая задача: профильная проверка устойчивости сохранения/восстановления локального JSON состояния.

## P0/P1 — отказобезопасная запись локального JSON
- Статус: DONE (профильная проверка текущей реализации)
- Результат: fault-injection тесты подтвердили сохранение исходного файла при сбое атомарной замены и ошибке сериализации, очистку временного файла, fail-closed для повреждённой FunPay конфигурации и сохранение выключенного auto-delivery при конкурентном обновлении конфигурации.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_json_state_saving.py tests/test_json_state_loading.py` — 39 passed; `git diff --check` — PASS (предупреждения только о CRLF).
- Следующая задача: проверить текущий backup/restore контракт на независимое восстановление и безопасные границы путей, затем выбрать следующий локально проверяемый backlog.

## P0-01 — контрольная проверка recipient POST gate
- Статус: DONE (повторная проверка неизменённого кода)
- Результат: код сохраняет fail-closed поведение: неизвестный/не совпадающий ID блокируется до сетевого вызова, final FunPay authorization сверяет persisted expected ID и trade partner под lock перед POST. Реальная независимая идентификация пользователя остаётся человеческим data gate; известный заказ не открывался и не изменялся.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_steam_offer_service.py tests/test_funpay_orders.py -k "normalize_steam or send_trade_offer_without_independent_expected_recipient_is_blocked_before_network or send_trade_offer_wrong_expected_recipient_is_rejected_before_network or funpay_post_authorization_rejects_changed_recipient_in_ledger or send_trade_offer_rechecks_order_authorization_immediately_before_post or send_trade_offer_holds_funpay_lock_across_final_check_and_post"` — 8 passed, 344 deselected; только моки.
- Следующая задача: продолжить ближайший незавершённый пункт P2/P5 по актуальному хвосту журнала; не выводить FunPay lot/product mapping без доверенного lot ID.

## P1/P5 — контрольная проверка runtime backup/restore
- Статус: DONE (повторная профильная проверка)
- Результат: подтверждены аутентификация и проверка содержимого до записи, восстановление в новое staging-дерево, запрет перезаписи существующего destination и безопасный no-replace publish. Все данные теста временные; runtime каталог, заказы и секреты не читались.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_runtime_backup.py` — 12 passed; `git diff --check -- runtime_backup.py tests/test_runtime_backup.py docs/RUNTIME_BACKUP_RESTORE.md` — PASS.
- Следующая задача: общий регрессионный прогон текущих тестов; после него вернуться к подтверждённым data gates или новым локальным дефектам.

## Регрессионный checkpoint автономной сессии
- Статус: DONE (текущая локальная тестовая база)
- Результат: общий набор тестов текущего worktree прошёл; два теста пропущены согласно pytest summary. Бот, Steam, FunPay, Playerok, реальные runtime данные и торговые операции не запускались.
- Изменённые файлы: только `CODEX_PROGRESS.md` в этой записи.
- Проверки: `.venv312\\Scripts\\python.exe -m pytest -q` — 1492 passed, 2 skipped in 75.51s; полный `git diff --check` — PASS; отдельная проверка trailing whitespace в новых untracked `product_faq.py`, `tests/test_product_faq.py`, `CODEX_PROGRESS.md` — PASS.
- Следующая задача: продолжать только при новом локально проверяемом дефекте или появлении достоверных recipient/lot данных; не выдумывать эти данные и не открывать live gates.

## P0-01/P2 — feasibility автоматической привязки Steam и FunPay лота
- Статус: BLOCKED (не хватает публичного callback endpoint и доверенного lot ID в локальном event contract)
- Результат: официальная документация Steam подтверждает OpenID как способ проверить SteamID и связать его со сторонним аккаунтом. Для такой автоматизации боту необходим доступный по HTTPS callback endpoint, который валидирует OpenID assertion и связывает SteamID с конкретным FunPay order/chat buyer; текущий проект не содержит callback web server, а `send_funpay_chat_message` намеренно блокирует внешние URL. Этот guard не ослаблялся.
- Результат P2: локальный FunPay payment event содержит только system message `id/author/html` и текст; product/lot ID в нём отсутствует. Публичная community FunPayAPI-модель заказа содержит order/buyer/section/type fields, но не подтверждает individual lot ID; это не официальный контракт FunPay, поэтому production mapping не добавлялся и по названию/цене ничего не выводится.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: изучены локальные `extract_paid_order_events`, `register_payment`, `parse_funpay_history_payload`, `send_funpay_chat_message`, Steam POST gate и order model; официальная Steamworks OpenID documentation и публичная community FunPayAPI implementation просмотрены. Сетевые вызовы к FunPay/Steam не выполнялись.
- Следующая задача: подготовить OpenID binding только после появления стабильного публичного HTTPS callback origin и разрешённого канала для ссылки; для lot mapping сначала получить доверенный lot ID в конкретном событии/ответе заказа или официальном API.

## Upstream reference review — read-only Playerok startup timeout
- Статус: DONE
- Результат: изучены [PlayerokAPI](https://github.com/alleexxeeyy/PlayerokAPI), [playerok-universal](https://github.com/alleexxeeyy/playerok-universal), [FunPayCardinal](https://github.com/sidor0912/FunPayCardinal) и [funpaybot.com](https://funpaybot.com/). Первые три — сторонние неофициальные проекты; Universal/Cardinal и коммерческий сайт описывают функции автоматической выдачи/управления, которые не копировались. Локальные read-only Playerok обработчик событий, журнал и fail-closed сверка уже реализованы. Найдена конкретная надёжностная щель: профиль и постраничный стартовый read запрос могли зависнуть без предела времени. Добавлен 20-секундный предел на загрузку профиля и каждой страницы сверки; при таймауте действующая fail-closed обработка возвращает ошибку и не допускает перехода монитора к live событиям до полной сверки.
- Изменённые файлы: `playerok_monitor.py`, `tests/test_playerok_monitor.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_playerok_monitor.py tests/test_playerok_orders.py` — 82 passed; `git diff --check` для двух tracked-файлов — ожидает итоговой проверки.
- Следующая задача: изучать следующую безопасную интеграционную возможность только при наличии локального контракта и тестового пути; не переносить торговые write-функции из upstream.

## P0-01 — recipient authorization для явно включённой FunPay-автовыдачи
- Статус: DONE (изолированная реализация и регрессии)
- Результат: при выключенной по умолчанию автовыдаче автоматическая отправка не разрешается. Если администратор отдельно включает существующую настройку, partner ID из trade-ссылки покупателя в чате оплаченного заказа может задать адрес доставки; это не считается независимым подтверждением владельца. Сохранённый независимый expected Steam ID имеет приоритет, mismatch блокирует отправку и оставляет резерв. Финальный POST gate сверяет заказ, чат, тип входа, partner ID и зарезервированные asset ID; подтверждение FunPay списывает резерв только при совпадающем persisted pre-send evidence. Ранее отмеченные заказы и runtime ledger не читались и не менялись.
- Изменённые файлы: `bot.py`, `services/steam_offer_service.py`, `tests/test_funpay_orders.py`, `tests/test_steam_offer_service.py`, `README.md`, `docs/ARCHITECTURE.md`, `CODEX_PROGRESS.md`.
- Проверки: `.venv312\\Scripts\\python.exe -m pytest -q tests/test_funpay_orders.py tests/test_steam_offer_service.py tests/test_steam_offer_status.py tests/test_funpay_risk.py` — 380 passed; отдельная проверка FunPay completion — 9 passed; `git diff --check` — PASS до последней стилевой правки, повторить после неё.
- Следующая задача: продолжить безопасное выделение новых частей orchestration из `bot.py` или ближайшую незавершённую задачу roadmap; реальные предложения/продажи не запускать.

## P5 — строгая схема манифеста плагина
- Статус: DONE
- Результат: `права`, `зависимости` и `журнал_изменений` теперь принимаются только как кортежи; строка больше не трактуется как последовательность односимвольных значений. Добавлена регрессия для всех трёх полей. Код плагинов по-прежнему не импортируется и не выполняется.
- Изменённые файлы: `plugin_registry.py`, `tests/test_plugin_registry.py`, `CODEX_PROGRESS.md`.
- Проверки: перед исправлением новая регрессия упала ожидаемо (3 failed); после исправления `tests/test_plugin_registry.py tests/test_plugin_preview.py` — 17 passed; `git diff --check -- plugin_registry.py tests/test_plugin_registry.py` — PASS.
- Следующая задача: выбрать следующий небольшой безопасный модуль для отделения от orchestration `bot.py`.

## P5 — выделение форматтера аналитики из `bot.py`
- Статус: DONE
- Результат: форматирование сводки продаж перенесено в чистую функцию `sales_analytics.format_sales_summary`; сбор данных, чтение локального состояния и фильтрация резервов остались в совместимом `bot.build_sales_analytics_text`. Добавлен прямой тест форматтера; пользовательские строки не менялись. Playerok интеграция и данные не затрагивались.
- Изменённые файлы: `sales_analytics.py`, `bot.py`, `tests/test_sales_analytics.py`, `CODEX_PROGRESS.md`.
- Проверки: новая регрессия до реализации упала ожидаемо; затем `tests/test_sales_analytics.py` — 15 passed.
- Следующая задача: найти следующий независимый чистый форматтер/расчёт для выноса; не переносить торговые side effects.

## P0-02 — неопределённый Steam результат и защита от повтора
- Статус: DONE (повторная профильная проверка)
- Результат: POST timeout/HTTP 408, 409, 429, 5xx, malformed ответ или отсутствующий/некорректный offer ID переводят доставку в неопределённое состояние без сетевого retry. До POST заказ и точные asset ID сохраняются как `sending`; после рестарта такое состояние карантинируется. Повтор события, конкурентный вход, ошибка записи результата и неудачная Telegram-нотификация не создают второй offer и не освобождают резерв. Созданный offer ID без подтверждения ASF сохраняется как `offer_pending_confirmation` и блокирует replay.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py tests/test_steam_offer_status.py` с фильтром на timeout/unknown/replay/recovery — 35 passed, 325 deselected; только локальные mocks.
- Следующая задача: P0-03 — проверить переходы ledger и консистентность резерва/списания при завершении и сбоях сохранения.

## P0-03 — ledger и tombstone при сбое completion save
- Статус: DONE
- Результат: добавлена интеграционная регрессия для сбоя записи FunPay ledger после удаления проданных asset ID из кэша. Durable ledger сохраняет заказ и резерв до успешного повторного completion; повторное идемпотентное списание оставляет tombstone и не возвращает товар в доступный остаток. Подтверждённого production-дефекта в проверенном переходе не выявлено; production-код не менялся.
- Изменённые файлы: `tests/test_funpay_orders.py`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_orders.py` с фильтром на completion/reservation/refund/retry — 15 passed, 336 deselected; `git diff --check -- tests/test_funpay_orders.py` — PASS.
- Следующая задача: P0-04 — проверить read-only границу `/fp`, `/fp status`, `/fp_status`.

## P0-04 — склад, резервирование и tombstone
- Статус: DONE (повторная профильная проверка)
- Результат: валидность конкретных asset ID, резерв, исключение резервов/проданных tombstone из доступного кэша, idempotent restore/consume и fail-closed обработка повреждённого ledger подтверждены имеющимися тестами. Нового production-дефекта не выявлено, склад/runtime данные не читались.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_stock_adapter_funpay_reservation.py tests/test_funpay_ledger_fail_closed.py tests/test_funpay_orders.py` с фильтром на reservation/consume/tombstone/reconcile — 103 passed, 289 deselected.
- Следующая задача: P0-05 — проверить read-only статус FunPay и Golden Key.

## P0-05 — read-only статус FunPay и Golden Key
- Статус: DONE (повторная профильная проверка)
- Результат: `/fp`, `/fp status` и `/fp_status` используют общий статусный handler без `save_json`/изменения конфигурации. Проверка соединения идёт с `raise_lots=False`, а просмотр Golden Key показывает только наличие ключа без его фрагментов. Ошибочная или невалидная конфигурация не перезаписывается.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_funpay_readonly_commands.py tests/test_panel_status_commands.py` с фильтром на fp/status/key/dashboard — 42 passed, 77 deselected.
- Следующая задача: P0-06 — проверить redaction секретов в сетевых ошибках и Telegram-уведомлениях.

## P0-06 — ошибки FunPay/Steam и redaction секретов
- Статус: DONE (повторная профильная проверка)
- Результат: ошибки логируются с типом исключения, пользовательские сообщения проходят редактирование токенов/Steam trade URL; глобальный `RedactingFormatter` редактирует также exception tracebacks. Проверены уведомления, аудит и read-only диагностика. Подтверждённого нового секрета в логах/Telegram не выявлено.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_log_redaction.py tests/test_steam_session_validation.py tests/test_funpay_orders.py tests/test_funpay_readonly_commands.py` с фильтром на redact/secret/diagnostic/timeout — 21 passed, 411 deselected.
- Следующая задача: P0-07 — проверить права доступа и границы Telegram handlers/callbacks/FSM.

## P0-07 — Telegram handlers, callbacks и доступ владельца
- Статус: DONE (повторная профильная проверка)
- Результат: критические команды зарегистрированы fail-closed; административные панели и callback требуют личный чат и совпадение chat/sender с admin ID. Выбор FunPay-заказа использует одноразовый callback token; completion/refund события из другого чата не меняют резерв. FSM framework в проекте не используется; интерактивные состояния хранятся в ограниченных runtime maps и проверяются в связанных handler-тестах. Нового подтверждённого дефекта нет.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_telegram_handler_checks.py tests/test_panel_status_commands.py tests/test_telegram_update_handoff.py tests/test_admin_help.py` — 95 passed; FunPay owner/callback/context subset — 19 passed, 332 deselected.
- Следующая задача: P1-01 — проверить Windows launcher и singleton guard.

## P1-01 — Windows launcher и singleton guard
- Статус: DONE (кодовые и изолированные проверки; без запуска бота)
- Результат: `start.bat` проверяет updater recovery marker, `run_bot.ps1` захватывает именованный Windows mutex до запуска Python и освобождает его в `finally`; сам `bot.py` имеет отдельный singleton guard. Автоперезапуск Windows ограничен, а локальные/повреждённые состояния startup проверяются fail-closed. Живой Windows launch не выполнялся.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_process_guards.py tests/test_win_autostart.py tests/test_telegram_update_handoff.py` с фильтром на process lock/mutex/launcher — 12 passed, 2 skipped (POSIX-only на Windows), 61 deselected.
- Следующая задача: P1-02 — проверить watchdog, heartbeat и сценарии восстановления без запуска production-процесса.

## P1-02 — watchdog и heartbeat
- Статус: DONE (использована существующая проверка)
- Результат: код и тесты не изменились после уже задокументированной проверки: watchdog fail-closed при missing/corrupt heartbeat и recovery marker, уважает mutex, ограничивает перезапуски и атомарно сохраняет историю; heartbeat восстанавливается после временного сбоя записи. Тесты повторно не запускались, чтобы не дублировать недавнюю проверку.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: ранее `tests/test_heartbeat.py tests/test_watchdog_history.py tests/test_watchdog_model.py tests/test_watchdog_status.py` — 30 passed; `tests/test_watchdog_runner.py tests/test_watchdog_history.py` — 30 passed, по предыдущим записям этого журнала.
- Следующая задача: P1-03 — проверка Steam/ASF без реальной авторизации и торговых действий.

## P1-03 — безопасный транспорт ASF IPC
- Статус: DONE
- Результат: выявлена возможность отправить `ASF_IPC_PASSWORD` на удалённый HTTP endpoint через `ASF_IPC_URL`. Добавлена preflight-проверка: HTTP допускается только для loopback, удалённый endpoint требует HTTPS, userinfo/fragment и управляющие символы отклоняются до HTTP запроса. HTTPS удалённый IPC остаётся поддержан. Обновлена инструкция; реальные настройки, секреты и ASF не использовались.
- Изменённые файлы: `steam_asf.py`, `tests/test_steam_asf.py`, `docs/ASF_INTEGRATION.md`, `CODEX_PROGRESS.md`.
- Проверки: новая регрессия до исправления показала, что удалённый HTTP достигал клиента; после исправления `tests/test_steam_asf.py tests/test_steam_accounts.py` — 12 passed; профильный `git diff --check` — PASS.
- Следующая задача: P1-04 — проверить updater backup/rollback и deployment marker локальными изолированными тестами.

## P1-04 — updater backup/rollback и recovery marker
- Статус: DONE (использованы недавние изолированные проверки)
- Результат: локальные проверки уже охватывают манифест зависимостей deployment, исключение runtime/secrets, проверку Git blob SHA, сохранение установленного дерева при неудачном backup, rollback и updater recovery marker. Runtime backup зашифрован, проверяет архив до записи и восстанавливает только в новый каталог. В этом цикле updater и backup/restore повторно не запускались; production/runtime данные не использовались.
- Изменённые файлы: только `CODEX_PROGRESS.md` в этой записи.
- Проверки: по предыдущим записям журнала `tests/test_updater_deployment_manifest.py` — 9 passed; `tests/test_update_bot_integrity.ps1` — PASS на временных синтетических файлах; `tests/test_runtime_backup.py` — 12 passed. Реальный updater и restore не запускались.
- Следующая задача: P1-05 — оценить безопасное разделение и проверку Telegram Dashboard без изменения Playerok-путей.

## P1-05 — read-only FunPay Dashboard formatting
- Статус: DONE
- Результат: форматирование HTML панели вынесено в чистую функцию сервиса; сбор данных и подсчёт склада остались в текущем read-only builder. Ограничены/экранированы отображаемые значения, ошибки проходят redaction до вывода; команда и права доступа не менялись, Playerok не затронут.
- Изменённые файлы: `bot.py`, `services/funpay_order_service.py`, `tests/test_funpay_order_service.py`, `tests/test_funpay_readonly_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: `.venv312\\Scripts\\python.exe -m pytest -q tests/test_funpay_order_service.py tests/test_funpay_readonly_commands.py -k dashboard` — 17 passed, 54 deselected; `git diff --check` — PASS (Git показал только предупреждения о нормализации CRLF, ошибок diff нет).
- Следующая задача: P1-06 — проверить централизованное журналирование и безопасную ротацию логов без изменения runtime-данных.

## P1-06 — централизованное журналирование и ротация
- Статус: DONE (проверка существующей реализации)
- Результат: бот пишет в `DATA_DIR/bot_errors.log` через `RotatingFileHandler` с лимитом 5 MiB и тремя архивами; `DATA_DIR` создаётся до настройки handler. `RedactingFormatter` назначается каждому root handler и чистит сообщения/traceback. Runtime-логи исключены из Git и покрыты проверкой denylist. Подтверждённого дефекта не найдено, код не менялся.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_log_redaction.py tests/test_runtime_file_policy.py` — 12 passed; `git diff --check` — PASS (только предупреждения CRLF).
- Следующая задача: P1-07 — проверить документированные варианты конфигурации локального запуска и внешнего runtime-каталога без изменения секретов и runtime-данных.

## P1-07 — локальный запуск и изоляция runtime-каталога
- Статус: DONE (Windows/local scope; VPS deployment remains unaccepted)
- Результат: документация описывает стандартное хранение рядом с `bot.py`, опциональный `CARDBOT_DATA_DIR`, ограничения доступа к каталогу данных и отдельную проверку Linux/VPS до эксплуатации. Архитектурная карта синхронизирована с форматтером FunPay Dashboard. Текущие Windows launchers и локальный режим сохранены; runtime-данные не читались и не менялись.
- Изменённые файлы: `README.md`, `docs/ARCHITECTURE.md`, `CODEX_PROGRESS.md`.
- Проверки: `tests/test_runtime_paths.py tests/test_process_guards.py tests/test_win_autostart.py` — 41 passed, 2 skipped (Windows-only/POSIX-only несовместимые варианты); `git diff --check` — PASS.
- Следующая задача: P2-01 — проверить модель складских состояний и расчёт остатков для наборов из 1 и 5 Steam-карточек без изменения runtime-склада.

## P2-01 — складские единицы и заказы на 1/5 сетов
- Статус: DONE (проверка существующей модели)
- Результат: парсер поддерживает позиции на 1 и 5 сетов и количество экземпляров; ledger хранит `sets_per_item`, `quantity`, `sets_total`. Резерв picker выбирает ровно 5 уникальных asset ID на сет, выполняет all-or-nothing и не меняет переданный cache object. Нераспознанное/слишком большое количество уходит в review без резерва. Подтверждённого дефекта нет, production-код не менялся.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: parser/product/stock/adapter/inventory subset — 78 passed, 12 deselected; `tests/test_funpay_orders.py -k "payment_registration or unsupported_quantity or payment_replay_with_same_total_but_different_product_quantity"` — 18 passed, 333 deselected.
- Следующая задача: P2-02 — проверить каталог цифровых товаров на изоляцию от реального склада и внешней выдачи.

## P2-02 — каталог цифровых товаров и изоляция от runtime-склада
- Статус: DONE
- Результат: локальный каталог использует собственный `products.json` и атомарное сохранение; Telegram CRUD проверяет владельца в личном чате и изменяет только каталог. Просмотр явно сообщает, что количество не синхронизируется с Steam-кэшем/PIN-выдачей; удаление товара с ненулевым локальным остатком запрещено. Изменений кода не потребовалось.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_product_catalog.py tests/test_product_model.py tests/test_catalog_audit.py tests/test_catalog_command.py tests/test_catalog_remove.py tests/test_catalog_price.py tests/test_catalog_quantity.py` — 85 passed.
- Следующая задача: P2-03 — проверить supplier API adapter на GET-only поведение, TLS и отсутствие закупки/импорта побочным эффектом.

## P2-03 — read-only supplier API adapter и import preview
- Статус: DONE
- Результат: адаптер выполняет только HTTPS GET без redirect, ограничивает timeout/body/item count, закрывает response, валидирует каталог и скрывает exception text. Import preview строит сопоставление с локальным каталогом и не сохраняет его; закупочные HTTP-методы отсутствуют. Конфигурация берётся из окружения, секрет не журналируется. Изменений кода не потребовалось.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_supplier_http.py tests/test_supplier_preview.py tests/test_supplier_catalog_command.py tests/test_supplier_status_command.py` — 77 passed.
- Следующая задача: P2-04 — проверить точность себестоимости, валют и комиссий в моделях поставщика/прибыли, не подключая реальные API.

## P2-04 — себестоимость, валюты и комиссии
- Статус: DONE (проверка существующих расчётов)
- Результат: supplier candidates сравниваются только в единой валюте и учитывают себестоимость/комиссии; конвертация требуется до вызова и явно входит в расходы. Денежные операции используют Decimal с консервативным округлением и fail-closed пределами. Разные валюты блокируются, автоматической конвертации/закупки нет. Подтверждённого дефекта не найдено.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_supplier_model.py tests/test_profit_model.py tests/test_financial_analytics.py tests/test_financial_preview.py` — 75 passed.
- Следующая задача: P2-05 — проверить оповещения о низком остатке на пороги, повторное подавление и безопасное сохранение состояния.

## P2-05 — уведомления о низком локальном остатке
- Статус: DONE
- Результат: предупреждения строятся только по явно заданным порогам каталога; episode дедуплицируется до восстановления остатка. Состояние сохраняется до Telegram send, повтор при неопределённом timeout не выполняется; corrupt state/ошибка сохранения блокирует уведомление. Текст ограничен и redacted. Пополнений нет.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_low_stock_alerts.py tests/test_stock_thresholds.py` — 26 passed.
- Следующая задача: P3-01 — проверить расчёт минимальной рентабельной цены и защиту от демпинга в dry-run моделях; реальные лоты не менять.

## P3-01 — floor цены и защита от демпинга
- Статус: DONE (проверка dry-run модели)
- Результат: минимальная цена выводится из полной себестоимости, комиссии и явной маржи с округлением в безопасную сторону. Верхний предел ниже floor блокирует предложение; максимальное изменение проверяется до dry-run результата; агрессивный режим fail-closed. Рыночный снимок фильтруется только по явным критериям и одной валюте. Реальные лоты не менялись, дефекта не найдено.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_market_model.py tests/test_market_preview_command.py` — 59 passed.
- Следующая задача: P3-02 — проверить журналирование ценовых предложений и аварийную остановку, подтвердить отсутствие пути изменения реальных цен.

## P3-02 — ценовой dry-run, аудит и аварийная остановка
- Статус: DONE
- Результат: `/pricing_dry_run` принимает явные значения, записывает предложение как `pricing_dry_run` в локальный audit и не меняет каталог/лот. Ошибка записи аудита сообщается без попытки live-изменения. `аварийная_остановка` возвращает остановленный результат до расчёта floor. `/catalog_price_set` меняет только локальные метаданные каталога; внешнего price API в проверенном контуре нет.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_pricing_model.py tests/test_pricing_preview_command.py tests/test_market_model.py tests/test_market_preview_command.py` — 59 passed.
- Следующая задача: P3-03 — проверить источники/фильтры рыночных данных и ограничения, исключающие выводы о конкуренте при неоднозначных снимках.

## P3-03 — фильтрация конкурентов и рынок
- Статус: DONE (проверка текущей read-only модели)
- Результат: snapshots ограничены одним товаром и одной валютой; повторные предложения отвергаются. Фильтры применяются только по явно переданным разрешённым источникам, исключённым продавцам и минимальному рейтингу. Повреждённая история блокирует чтение/запись, история ограничена и хранится локально. Реальных сканеров и изменения цен проверка не запускала; дефекта в reviewed scope не найдено.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_market_model.py tests/test_market_history.py tests/test_market_preview.py tests/test_market_preview_command.py` — 46 passed.
- Следующая задача: P4-01 — проверить базу FAQ и AI-консультанта на ответы только из подтверждённого каталога и передачу неизвестного оператору.

## P4-01 — консультант и FAQ по подтверждённым полям
- Статус: DONE (локальный deterministic контур)
- Результат: консультант анализирует только переданные статусы и рынок; при нехватке фактов отвечает об этом. FAQ preview использует только поля локального каталога; вопросы об остатке/наличии и неизвестные или смешанные намерения передаются оператору. Preview доступен владельцу в личном чате, покупателю не отправляет. AI API сейчас не подключён, поэтому API-расходов нет; добавление платного внешнего вызова отложено до отдельной настройки.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_ai_consultant.py tests/test_product_faq.py tests/test_faq_preview_command.py` — 24 passed.
- Следующая задача: P5-01 — сопоставить существующую plugin/integration boundary с ранее указанными Playerok/FunPay проектами, только read-only исследование источников.

## P5-01 — изучение внешних интеграций и модульной модели
- Статус: DONE (read-only исследование)
- Результат: публичные README просмотрены для PlayerokAPI, playerok-universal, FunPay Cardinal и FunPayBot. Playerok API/бот используют cookies/токены и поддерживают write-функции; Playerok остаётся нетронутым. FunPay Cardinal рекламирует plugin execution широких полномочий; FunPayBot — облачный сервис с тарифом/proxy/Golden Key, его сайт не является исходным кодом для интеграции. В локальном проекте plugin registry только валидирует manifests/SHA и не импортирует/не запускает код; менять эту границу ради загрузки произвольных плагинов не следует. У FunPay Cardinal LICENSE в корне не найден; код не копировался. Playerok репозитории указывают MIT.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_plugin_registry.py tests/test_plugin_preview.py tests/test_catalog_audit.py` — 30 passed; `git diff --check` — PASS.
- Следующая задача: P5-02 — оценить необходимость SQLite/PostgreSQL по локальной модели атомарной записи и существующим тестам; runtime-данные не читать.

## P5-02 — оценка необходимости SQLite/PostgreSQL
- Статус: DONE (evidence-based assessment)
- Результат: текущие JSON state writes используют temporary file + flush/fsync + atomic replace; malformed files fail closed. Bot singleton guards удерживают один активный экземпляр, поэтому межпроцессная конкурентная запись сейчас не требуется. Проектная документация оставляет SQLite только при измеренном размере/скорости или multi-process потребности; таких новых доказательств в проверенном кодовом контуре нет. Миграция БД не нужна и не запускалась; runtime-данные не читались.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `tests/test_json_state_loading.py tests/test_json_state_saving.py tests/test_runtime_file_policy.py tests/test_process_guards.py` — 53 passed, 2 skipped.
- Следующая задача: P5-03 — проверить, что deployment/restore остаётся ограниченным локальными проверками и не притворяется готовым к Linux/VPS без соответствующей приёмки.

## P5-03 — deployment и restore readiness
- Статус: DONE (статическая проверка; без эксплуатации)
- Результат: документация явно ограничивает автозапуск/watchdog Windows и не заявляет готовность Linux/VPS; live backup/restore обозначены непроверенными и остаются ручными. Запуск/восстановление на VPS или с runtime-копией не выполнялись.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: сверены `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, `docs/LAUNCH_READINESS_CHECKLIST.md`, `docs/ACCEPTANCE_RUNBOOK.md`, `docs/RUNTIME_BACKUP_RESTORE.md` и фактические OS guards; новых runtime-команд не запускалось.
- Следующая задача: P2-06 — source-backed проверка наличия lot ID в системном событии FunPay.

## P2-06 — доверенная связь FunPay lot ID с локальным товаром
- Статус: BLOCKED (источник ID не найден)
- Результат: локальный payment event и `register_payment` сохраняют текст/номер заказа, buyer/chat и количество, но не lot ID. В read-only проверенном FunPay Cardinal API `get_sales` возвращает order shortcuts с subcategory, а `get_order` parser извлекает `section.local_id` (категорию), type fields и order metadata; отдельного lot ID в типе `Order` нет. Извлечение из названия или guess по категории было бы недостоверным. Код и Playerok не менялись. Для надёжной автоматизации нужен подтверждённый FunPay API/HTML field либо вручную проверяемый источник mapping; без него lot-linked выдача остаётся закрыта.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки/источники: GitHub read-only: `sidor0912/FunPayCardinal/FunPayAPI/account.py`, `FunPayAPI/types.py`, `FunPayAPI/updater/runner.py`; локальный `bot.py`, `funpay_orders.py`. Внешняя библиотека не устанавливалась и не запускалась.
- Следующая задача: P5-04 — проверить существующую read-only систему состояния и панели на слепые зоны для локальной эксплуатации, без изменений Playerok.

## P5-04 — диагностическая панель состояния
- Статус: DONE
- Результат: проверены `/status`, кнопка состояния и `/ai`. Найдено ложное «внешние API: OK» при одном лишь наличии Playerok token в двух status entrypoints. Исправлено на `unknown` до фактической проверки связи; отдельный текст всё ещё сообщает только о наличии настройки. Добавлены регрессионные тесты для `/status` и кнопки. Playerok-клиент не вызывался и его код не менялся.
- Изменённые файлы: `bot.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: новый регрессионный тест до исправления — 2 failed ожидаемо на ложном статусе; после исправления `tests/test_panel_status_commands.py` — 54 passed; `git diff --check` — PASS.
- Следующая задача: P5-05 — проверить оставшиеся эксплуатационные read-only панели на корректное различение конфигурации и доступности внешнего компонента.

## P5-05 — статусы read-only панелей
- Статус: DONE
- Результат: проверены `/fp`, `/fp status`, `/fp_status`, `/status` и статусная кнопка. Доступность FunPay в панелях основана на свежем ping/state; Playerok token обозначается только как заданная настройка, а состояние внешних API остаётся неизвестным без проверки связи. `/fp` использует `raise_lots=False`, `/fp_status` не инициирует сетевую проверку, status-команды не сохраняют конфигурацию и Golden Key.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_funpay_readonly_commands.py tests/test_panel_status_commands.py -k "status or golden_key" -q` — 71 passed, 50 deselected; `git diff --check` — PASS (выход 0; только предупреждения Git о нормализации CRLF в существующем worktree).
- Следующая задача: P0-01 — повторно проверить локальный pre-send recipient gate и изолированные регрессионные тесты; не выполнять реальную выдачу.

## P0-01 — запрет buyer-directed обхода независимой проверки Steam recipient
- Статус: DONE
- Результат: устранён путь, где включённая FunPay-автовыдача принимала Steam partner из той же buyer trade URL за независимое подтверждение. Отправка теперь требует ожидаемый ID в ledger и повторную сверку ожидаемого, извлечённого, текущего и авторизованного partner до POST. Legacy buyer-directed записи не подтверждают отправку, reconciliation или завершение; при отсутствии независимого ID резерв сохраняется и требуется ручная проверка. Админская процедура отдельной записи expected ID остаётся доступна. Реальные Steam/FunPay операции не запускались.
- Изменённые файлы: `README.md`, `bot.py`, `services/steam_offer_service.py`, `tests/test_funpay_orders.py`, `tests/test_steam_offer_service.py`, `tests/test_steam_offer_status.py`, `CODEX_PROGRESS.md`.
- Проверки: сначала 6 новых/изменённых регрессий упали на прежнем buyer-directed обходе; затем адресные модули `tests/test_funpay_orders.py tests/test_steam_offer_service.py tests/test_steam_offer_status.py` — 370 passed.
- Следующая задача: изучить точный source-backed FunPay lot ID в локальном торговом событии; пока источник не найден, не связывать заказ с товаром по названию/категории.

## P2-06 — уточнение по lot_id в FunPay Cardinal
- Статус: BLOCKED (есть только выводимое сопоставление)
- Результат: актуальная документация Cardinal сообщает о `NewOrderEvent.lot_id` и `lot_shortcut`, но исходный handler получает ID не из поля заказа: он перебирает лоты профиля в той же подкатегории, ищет их собранное описание как подстроку `e.order.description`, сортирует по длине и берёт первое совпадение. В модели `Order` отдельного lot ID нет. Такой атрибут годится для кандидата, но неоднозначные/пересекающиеся описания могут выбрать неверный лот; локальный бот к Cardinal event bus не подключён. Не стал переносить heuristic в авторизацию складской выдачи.
- Изменённые файлы: только `CODEX_PROGRESS.md` для этой проверки.
- Проверки/источники: read-only просмотр документации и `handlers.py`, `FunPayAPI/types.py` в `sidor0912/FunPayCardinal`; локально сверены `bot.py` и `funpay_orders.py`. Новые зависимости, авторизация и API вызовы не добавлялись.
- Следующая задача: при дальнейшем продвижении P2-06 найти стабильный lot ID в FunPay order payload либо использовать только заранее подтверждённую оператором привязку; без такого источника выдача остаётся закрыта.

## P2-06a — изолированный Cardinal metadata bridge
- Статус: IN_PROGRESS
- Результат: добавлен отдельный optional Cardinal handler для записи минимального события заказа и уникально найденного lot ID в локальный атомарный spool; неоднозначное описание сохраняет событие без lot ID. Повторное совпадающее событие идемпотентно, конфликтующий replay отклоняется. Подготовлена валидация явной lot→1/5 mapping (по умолчанию отключена) и pure gate, принимающий только точный ID, уникальный lot, ожидающий ручной review без резерва и неподтверждённых offer полей. Этот bridge пока не подключён к core резервированию/выдаче и не устанавливает mapping; включать его для продаж нельзя.
- Изменённые файлы: `.gitignore`, `integrations/__init__.py`, `integrations/funpay_cardinal/__init__.py`, `integrations/funpay_cardinal/steam_cart_bridge.py`, `tests/test_funpay_cardinal_bridge.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_funpay_cardinal_bridge.py tests/test_runtime_file_policy.py -q` — 20 passed; `git diff --check` — exit 0, только предупреждения о нормализации CRLF в других локально изменённых файлах. Callback binding сверён с текущим `BIND_TO_NEW_ORDER` контрактом Cardinal; реальный Cardinal не запускался.
- Следующая задача: проверить Cardinal model/profile contract и завершить тестируемый consumer, который связывает событие только с неоплаченным/не зарезервированным локальным заказом; оставить consumer выключенным и не трогать текущую автовыдачу.

## P0-02 — повторы и неопределённый результат выдачи
- Статус: DONE
- Результат: аудит текущего ledger/send path и имеющихся регрессий подтвердил single-flight обработку по order lock, durable `sending` до Steam POST, перевод timeout/неопределённого результата в quarantine, блокировку replay по уже начатой/неясной выдаче и идемпотентное повторное событие оплаты. Исправление не потребовалось.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_funpay_orders.py -k "request_timeout_is_uncertain_without_retry or unknown_steam_result_is_durable_and_replay_keeps_reservation_without_retry or concurrent_funpay_buyer_input_creates_only_one_steam_call or concurrent_funpay_payment_events_create_one_reservation or replayed_trade_url_never_sends_second_offer or restart_then_replayed_payment_and_refund_keep_uncertain_reservation" -q` — 13 passed, 338 deselected.
- Следующая задача: P0-03 — проверить fail-closed ledger validation и восстановление reserved assets после interrupted delivery.

## P0-03 — ledger, склад и восстановление резервов
- Статус: DONE
- Результат: проверены валидация FunPay ledger, уникальность reservations/tombstones, фильтрация недоступных и неопределённых asset ID после рестарта, recovery interrupted `sending` и запрет автоматического освобождения резерва при uncertain delivery. Проверенные локальные критерии закрыты; production-код менять не потребовалось.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_funpay_orders.py -k "filter_reserved_assets_fails_closed or filter_reserved_assets_excludes_pending_and_uncertain_offers or filter_reserved_assets_excludes_consumed_ids or reservation_write_failure_never_exposes_assets_for_reuse or refund_after_completion_review_keeps_reservation_without_offer_id or refund_save_failure_keeps_persistent_reservation or interrupted_funpay_recovery_write_failure_keeps_retry_quarantined or restart_then_replayed_payment_and_refund_keep_uncertain_reservation or fprelease_keeps_reservation_after_uncertain_delivery_is_refunded or load_funpay_orders" -q` — 36 passed, 315 deselected.
- Следующая задача: P0-05 — проверить секретную редактировку ошибок и сетевую диагностику FunPay/Steam на пути исключений и уведомлений.

## P0-05 — redaction секретов в диагностике
- Статус: DONE
- Результат: formatter установлен на все root logging handlers и очищает готовую запись вместе с traceback; проверены trade URL token, Telegram token, зарегистрированные FunPay/Steam cookies и ASF IPC password. FunPay error paths журналируют тип исключения, а не чувствительный текст. Исправление не потребовалось.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_log_redaction.py tests/test_funpay_orders.py -k "redact or secret_free or timeout_is_uncertain_without_retry" -q` — 12 passed, 347 deselected; `git diff --check` — exit 0 (предупреждения о CRLF в других существующих изменённых файлах).
- Следующая задача: P0-06 — проверить FunPay polling/network error recovery и сохранение курсора событий при кратковременных отказах.

## P0-06 — FunPay polling и сетевые отказы
- Статус: DONE
- Результат: проверены пауза polling при невалидной конфигурации, запрос истории только после успешной страницы/сессии, отсутствие продвижения seen-message cursor при ошибке загрузки истории, поведение повторного polling после временного отказа и диагностика исключений без вывода upstream текста/секретов. Ошибка истории ведёт к `continue` до сохранения нового cursor, поэтому событие будет повторно обработано. Исправление не потребовалось.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_funpay_chat_messages.py tests/test_funpay_readonly_commands.py -k "unread_chat_poll or funpay_worker or attachment or connection_check" -q` — 8 passed, 67 deselected.
- Следующая задача: P1-01 — проверить Windows single-instance/deployment guard и recovery при ошибке получения mutex.

## P1-01 — single-instance и deployment guard
- Статус: DONE
- Результат: проверены direct Python и launcher guards, порядок приобретения mutex до запуска сервисов, занятое/abandoned состояние deployment mutex и освобождение ресурсов в `finally`. Обновлятор сериализует backup/deploy и перед заменой файлов выставляет recovery marker; старт повторно проверяет marker после ожидания guard. Изменение кода не потребовалось. Нативный запуск бота и Windows mutex не выполнялся.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_process_guards.py tests/test_watchdog_runner.py tests/test_win_autostart.py tests/test_telegram_update_handoff.py -k "process_lock or mutex or bot_runner_mutex or python_instance_mutex or deployment_guard" -q` — 19 passed, 2 skipped, 80 deselected. Skips относятся к POSIX flock тестам, предназначенным для Linux CI.
- Следующая задача: P1-02 — проверить heartbeat/watchdog stale detection и восстановление после нескольких перезапусков без старта бота.

## P1-02 — heartbeat и watchdog
- Статус: DONE
- Результат: проверены stale/future/missing/corrupt heartbeat, лимит restart attempts, отсутствие расходования лимита при неудачном spawn, блокировка при занятом/неизвестном bot mutex и update recovery marker. Всё покрыто изолированными тестами; процессы бота/PowerShell не запускались.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_watchdog_model.py tests/test_watchdog_runner.py tests/test_heartbeat.py tests/test_watchdog_history.py -q` — 51 passed.
- Следующая задача: P1-03 — проверить Steam/ASF статусный путь без торговых операций и без изменения авторизации.

## P1-03 — read-only Steam/ASF diagnostics
- Статус: DONE
- Результат: проверены ASF IPC transport constraints (remote HTTP отклоняется, HTTPS поддержан), status command выводит только нормализованное состояние, опасные имена отклоняются до IPC, Steam session validation не отправляет trade offer. Реальные ASF/Steam вызовы и изменение авторизации не выполнялись; production-изменения не потребовались.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_steam_asf.py tests/test_asf_status_command.py tests/test_steam_status_asf_route.py tests/test_steam_session_validation.py -q` — 17 passed.
- Следующая задача: P1-04 — проверить admin-only Telegram dashboard и callback authorization на приватный admin chat.

## P1-04 — права Telegram dashboard/callback
- Статус: DONE
- Результат: проверены read-only панели и order actions на owner/admin identity, private chat и callback authorization; публичные customer commands отделены от административных операций. Адресные проверки прошли, правки не потребовались.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_panel_status_commands.py tests/test_funpay_orders.py tests/test_telegram_handler_checks.py -k "admin_only or private_owner_only or callback_requires_admin or callback_rejects_invalid_context or status or required_handlers" -q` — 58 passed, 352 deselected.
- Следующая задача: P1-05 — проверить backup/restore и updater rollback на запрет перезаписи секретов и восстановление после частичной ошибки.

## P1-05 — runtime backup/restore и updater recovery
- Статус: DONE
- Результат: encrypted runtime backup/restore проверен на authenticated archive, file digests, небезопасные пути, symlink, лимиты, отказ от overwrite существующих backup/destination и атомарную публикацию. Deployment manifest/rollback handoff проверен на integrity gate и recovery marker. Backup содержит runtime state только в зашифрованном архиве; команды backup/restore и updater не запускались на пользовательских данных.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_runtime_backup.py tests/test_updater_deployment_manifest.py -q` — 21 passed; `py -3 -m pytest tests/test_telegram_update_handoff.py -k "backup or rollback or deployment or recovery_marker or sha or integrity" -q` — 8 passed, 27 deselected.
- Следующая задача: P1-06 — проверить безопасный FunPay acceptance runbook на dry-run и ручную сверку recipient до любой разрешённой тестовой продажи.

## P1-06 — безопасный acceptance runbook
- Статус: DONE
- Результат: runbook явно запрещает считать документ разрешением на реальную покупку/выдачу, требует разрешить прошлый wrong-recipient review до controlled test, требует независимую recipient сверку до Steam POST и exact asset/offer reconciliation. Offline dry-run отделён от acceptance и не обращается к внешним системам. Реальный тест не запускался.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest -q tests/test_funpay_orders.py -k independently_recorded_recipient_mismatch_blocks_steam_post` — 1 passed, 350 deselected; `git diff --check` — exit 0 (предупреждения о CRLF в локально изменённых файлах).
- Следующая задача: P1-07 — подтвердить сохранение локального Windows запуска через существующие launcher/autostart проверки.

## P1-07 — локальный Windows launcher
- Статус: DONE
- Результат: проверены `start.bat`, `run_bot.ps1`, scheduled-task path и mutex/recovery gating. Первая широкая проверка выявила устаревший contract assertion: dashboard label живёт в `services/funpay_order_service.py`, а не в `bot.py`; исправлено только расположение проверяемого источника и проверка текста вложения. Локальный бот/ASF не запускались.
- Изменённые файлы: `tests/test_telegram_update_handoff.py`, `CODEX_PROGRESS.md`.
- Проверки: первоначальный прогон — 1 fail/62 pass (ошибка тестового source path); после исправления targeted test — 1 passed, затем `py -3 -m pytest tests/test_win_autostart.py tests/test_telegram_update_handoff.py -q` — 63 passed.
- Следующая задача: P1-08 — проверить единый лог redaction/rotation и мониторинг на корректность границ размера и диагностической полноты.

## P1-08 — logging, redaction и rotation
- Статус: DONE
- Результат: root handlers используют `RedactingFormatter`; application log ограничен 5 MiB с тремя ротируемыми копиями. Секреты/Steam trade token удаляются также из traceback; аудит FunPay/Steam пишет структурированные нормализованные события через тот же ротируемый logger. Дополнительный production diff не потребовался.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: повторно использованы проверки P0-05: `tests/test_log_redaction.py` и адресные FunPay secret-free diagnostics — 12 passed; `git diff --check` проверяется в текущем цикле.
- Следующая задача: P1-09 — проверить локальный data-dir override и VPS/Azure путь без переноса/миграции пользовательских данных.

## P1-09 — runtime data directory portability
- Статус: DONE (локальный путь)
- Результат: `CARDBOT_DATA_DIR` выбирает отдельный runtime-каталог; без переменной данные остаются рядом с проектом. `start.bat` наследует окружение PowerShell-процесса, `run_bot.ps1` переменную не очищает и не переписывает. VPS/Azure deployment не выполнялся и не считается принятым.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_runtime_paths.py -q` — 3 passed; `git diff --check` — PASS.
- Следующая задача: P2-01 — проверить учёт товара в 1 и 5 сетов и соответствие ledger резерву склада.

## P2-01 — наборы 1/5 и резерв склада
- Статус: DONE
- Результат: parser сохраняет размер набора 1/5 и quantity без угадывания; unsupported/oversized quantity уходит в review без резерва. Stock adapter считает quantity по фактическому наличию reservation, сверяет `sets_total`, блокирует malformed/cross-order/consumed asset reuse. Исправление не потребовалось.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_order_parser.py tests/test_stock_adapter_funpay_reservation.py tests/test_funpay_orders.py -k "quantity or count_reserved_sets or reservation_filter or reservation_is or reserve_then_refund" -q` — 47 passed, 336 deselected.
- Следующая задача: P2-02 — связать явный FunPay lot ID и размер набора с каталогом без автоматического резерва.

## P2-02 — локальная привязка каталога к FunPay lot
- Статус: IN_PROGRESS
- Результат: каталог хранит однозначную ручную привязку товара к lot ID и размеру набора 1/5; административная команда меняет только локальные метаданные. Cardinal bridge рассматривает `NEW_ORDER.lot_id`/`lot_shortcut.id` только как upstream-кандидат и записывает его в spool, лишь если совпадает с единственным локальным совпадением. В Cardinal кандидат сам выводится из описания заказа, поэтому это не независимое подтверждение покупки; spool не меняет ledger, резерв или выдачу.
- Изменённые файлы в этом шаге: `bot.py`, `admin_help.py`, `telegram_handler_checks.py`, `integrations/funpay_cardinal/steam_cart_bridge.py`, `integrations/funpay_cardinal/README.md`, `tests/test_catalog_command.py`, `tests/test_funpay_cardinal_bridge.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_funpay_cardinal_bridge.py tests/test_catalog_command.py tests/test_product_model.py tests/test_product_catalog.py tests/test_telegram_handler_checks.py tests/test_admin_help.py tests/test_runtime_file_policy.py -q` — 125 passed; `py -3 -m py_compile bot.py integrations/funpay_cardinal/steam_cart_bridge.py` — exit 0; `git diff --check` — exit 0 (Git сообщил только CRLF/LF предупреждения по другим локально изменённым файлам).
- Проверки дополнительного fail-closed шага: отсутствующий/повреждённый spool и дублирующийся FunPay order number отклоняются без продолжения чтения каталога и без записи; эти случаи включены в общий результат.
- Результат окружения: `pip show FunPayCardinal funpay-cardinal` подтвердил, что Cardinal не установлен, исходников Cardinal в workspace нет. Документация upstream требует plugin metadata и загрузку из `plugins/`; bridge получил необходимые поля. Установка Cardinal или запуск его runtime не выполнялись.
- Следующая задача: P2-06a — сверить FPC `load_plugins` контракт текущей ветки/релиза с plugin file; затем продолжить независимые задачи, оставив runtime acceptance явно непроверенным.

## P2-06a — installable Cardinal plugin и read-only consumer
- Статус: DONE (локальная часть; runtime acceptance не выполнен)
- Результат: bridge получил обязательные поля plugin loader (NAME/VERSION/DESCRIPTION/CREDITS/UUID4/SETTINGS_PAGE/BIND_TO_DELETE), обрабатывает `BIND_TO_NEW_ORDER`, требует общий `CARDBOT_DATA_DIR`, атомарно пишет только candidate event, а `/catalog_funpay_preview` сверяет одноимённый ledger order и локальный lot mapping без записи. Документация upstream подтверждает plugin path/metadata и порядок встроенных обработчиков перед plugin handlers; `lot_id` при этом вычисляется из текста заказа, потому помечен неподтверждённым кандидатом. Отдельная штатная Cardinal auto-delivery настройка не меняется.
- Изменённые файлы: `integrations/funpay_cardinal/steam_cart_bridge.py`, `integrations/funpay_cardinal/README.md`, `bot.py`, `admin_help.py`, `telegram_handler_checks.py`, `tests/test_funpay_cardinal_bridge.py`, `tests/test_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_funpay_cardinal_bridge.py tests/test_catalog_command.py tests/test_product_model.py tests/test_product_catalog.py tests/test_telegram_handler_checks.py tests/test_admin_help.py tests/test_runtime_file_policy.py -q` — 125 passed; `py -3 -m py_compile bot.py integrations/funpay_cardinal/steam_cart_bridge.py` — exit 0; `git diff --check` — exit 0 с предупреждениями о CRLF/LF в локально изменённых файлах.
- Ограничение проверки: Cardinal не установлен, его исходников в workspace нет; плагин не копировался в неизвестный экземпляр `plugins/`, FPC не запускался. Совместимость с фактической версией и live event payload не подтверждена.
- Следующая задача: продолжить P3/P4 read-only проверки и оставить включение реальной выдачи до подтверждённого order/lot контракта и acceptance.

## P4 — fail closed для составных FAQ-вопросов
- Статус: DONE
- Результат: FAQ preview раньше выбирал единственный распознанный intent даже если в тексте также была неподдерживаемая часть (например, цена вместе с вопросом о гарантии). Теперь compound question, несколько вопросительных знаков и comma/semicolon clause требуют оператора вместо частичного ответа. Одноинтентные ответы по каталогу и handoff вопросов об остатке сохранены.
- Изменённые файлы: `product_faq.py`, `tests/test_product_faq.py`, `CODEX_PROGRESS.md`.
- Проверки: сначала 4 новых теста упали на прежнем частичном ответе; после исправления `py -3 -m pytest tests/test_product_faq.py tests/test_faq_preview_command.py tests/test_ai_consultant.py -q` — 28 passed; `git diff --check` — exit 0 (Git сообщил только CRLF/LF нормализацию в других локально изменённых файлах).
- Следующая задача: следующая независимая P3 задача — проверить, что market preview отбрасывает смешанные/неоднозначные конкурентные данные и не превращает их в предложение цены.

## P3 — mixed/ambiguous market data preview audit
- Статус: DONE (read-only audit; code unchanged)
- Результат: current constructors reject mixed product/currency snapshots and duplicate offer keys. Preview applies only explicitly passed source/seller/rating filters before computing the latest surviving snapshot, minimum, average and direction; there is no network scan or live price writer in this path. No defect found in reviewed scope.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: тесты не запускались повторно; ранее проверенный `py -3 -m pytest tests/test_market_model.py tests/test_market_history.py tests/test_market_preview.py tests/test_market_preview_command.py -q` — 46 passed (запуск записан выше в P3-03).
- Следующая задача: следующая независимая задача P5 — проверить redaction недоверенных metadata и ошибок в plugin preview.

## P5 — redact plugin manifest fields in read-only preview
- Статус: DONE
- Результат: plugin preview ранее только HTML-экранировал заголовок и validation error, из-за чего зарегистрированный секрет в `plugins.json` мог появиться в `/plugins`. Прогоняет оба поля через общий `redact_text` до HTML escaping, ограничивает поля и весь ответ 3500 символами; помечает пропуск строк как из-за размера сообщения, так и при лимите в 30 манифестов. `/plugins` остаётся приватной admin-only read-only командой и не импортирует модули.
- Изменённые файлы: `plugin_preview.py`, `tests/test_plugin_preview.py`, `tests/test_panel_status_commands.py`, `CODEX_PROGRESS.md`.
- Проверки: новые проверки выявили утечку секрета, превышение лимита Telegram и тихое отсечение списка после 30 строк; исправления проверены `py -3 -m pytest tests/test_plugin_preview.py tests/test_plugin_registry.py tests/test_panel_status_commands.py tests/test_catalog_audit.py tests/test_log_redaction.py -q` — 95 passed; `git diff --check` выполнен в конце сессии.
- Следующая задача: P2-06a runtime compatibility с локальной установленной версией FunPay Cardinal остаётся непроверенной, поскольку Cardinal отсутствует в workspace; продолжить независимые локальные задачи и не включать выдачу автоматически.

## P2-06a — строгая проверка Cardinal inbox event
- Статус: DONE
- Результат: локальный read-only consumer раньше читал весь JSON event из общей inbox-папки до разбора и принимал `true` там, где схема требует integer `1` из-за равенства типов Python. Теперь `read_order_event` читает максимум 4097 байт и отказывает для payload свыше 4096 байт до JSON decode; требует точный набор полей и настоящие integer для числовых значений. Формат валидных событий не менялся, ledger/каталог/склад остаются read-only.
- Изменённые файлы: `integrations/funpay_cardinal/steam_cart_bridge.py`, `tests/test_funpay_cardinal_bridge.py`, `CODEX_PROGRESS.md`.
- Проверки: новые тесты сначала упали на неограниченном чтении и boolean-as-integer; затем `py -3 -m pytest tests/test_funpay_cardinal_bridge.py tests/test_catalog_command.py tests/test_runtime_file_policy.py -q` — 64 passed.
- Ограничение: фактическая Cardinal runtime совместимость по-прежнему не проверена, так как Cardinal отсутствует в workspace.
- Дополнительная проверка: конкурентные разные события одного order ID оставляют ровно один payload, а конфликт проигравшей записи не перезаписывает файл; проверено на Windows с thread barrier.
- Проверки: первоначально `py -3 -m pytest tests/test_funpay_cardinal_bridge.py tests/test_catalog_command.py tests/test_runtime_file_policy.py -q` — 64 passed; после добавления concurrency regression адресный файл — 35 passed, связанный набор повторно — 65 passed. `git diff --check` — exit 0, Git сообщил только CRLF/LF нормализацию в других локально изменённых файлах.
- Следующая задача: продолжить локальную проверку Cardinal inbox/parser границ без подключения к ledger, резерва или выдачи.

## P2-06a — сверка с актуальным upstream FunPay Cardinal
- Статус: DONE (source review; локальный runtime не подтверждён)
- Результат: просмотр текущего `main` в `sidor0912/FunPayCardinal`: loader требует `NAME`, `VERSION`, `DESCRIPTION`, `CREDITS`, `SETTINGS_PAGE`, `UUID`, `BIND_TO_DELETE`; handler discovery принимает `BIND_TO_NEW_ORDER`. Встроенный `setup_event_attributes_handler` задаёт `event.lot_id`/`lot_shortcut` до добавления plugin handlers, поэтому bridge contract соответствует текущей upstream ветке. Built-in Cardinal auto-delivery также вызывается раньше plugin handler; bridge остаётся только spool writer и сам ничего не выдаёт.
- Проверки/источники: GitHub `cardinal.py` (`load_plugin`, `init`, `add_handlers_from_plugin`, `run_handlers`) и `handlers.py` (`setup_event_attributes_handler`, `BIND_TO_NEW_ORDER`) просмотрены read-only; локальные файлы не менялись. Исходники взяты из движущейся ветки `main`, точный commit и установленная у пользователя версия Cardinal неизвестны.
- Ограничение: это не заменяет проверку на фактической установленной версии; live Cardinal не запускался.
- Следующая задача: продолжить локальные проверки без runtime acceptance; при появлении локального Cardinal сначала зафиксировать его версию/commit и проверить загрузку плагина в изолированной конфигурации с автовыдачей выключенной.

## P2-06a — строгая типизация pure lot mapping gates
- Статус: DONE
- Результат: два pure gate ранее принимали `True` вместо версии schema/candidate count `1` из-за Python bool/int equality. Оба gate теперь требуют integer (не bool) для этих полей; mapped gate также fail-closed проверяет версию и тип `lots` mapping и возвращает no-match при malformed lot ID.
- Изменённые файлы: `integrations/funpay_cardinal/steam_cart_bridge.py`, `tests/test_funpay_cardinal_bridge.py`, `CODEX_PROGRESS.md`.
- Проверки: две новые регрессии сначала прошли неправильно (gate вернул mapping), затем `py -3 -m pytest tests/test_funpay_cardinal_bridge.py tests/test_catalog_command.py tests/test_runtime_file_policy.py -q` — 67 passed.
- Следующая задача: продолжать P2-02/P2-06a локальные проверки; Cardinal runtime acceptance остаётся непроверенным до появления версии в workspace.

## P2-02 — уникальность FunPay lot ID после нормализации
- Статус: DONE
- Результат: `set_funpay_lot_binding` проверял дубликаты до нормализации, хотя `Product` превращает строковые lot IDs с ведущими нулями в каноническое значение. Теперь duplicate check использует уже нормализованный ID и pure mutation не возвращает каталог с коллизией.
- Изменённые файлы: `product_catalog.py`, `tests/test_product_catalog.py`, `CODEX_PROGRESS.md`.
- Проверки: regression сначала упала (дубликат не отклонялся); затем `py -3 -m pytest tests/test_product_catalog.py tests/test_catalog_command.py tests/test_funpay_cardinal_bridge.py -q` — 94 passed.
- Следующая задача: продолжить проверку P2 lot/catalog связи, сохраняя отсутствие резерва/выдачи в preview path.

## P2-02 — канонический lot ID в admin audit/подтверждении
- Статус: DONE
- Результат: `/catalog_funpay_bind` сохранял канонический lot ID через модель `Product`, но текст успешного ответа и audit details использовали сырую строку ввода с ведущими нулями. Теперь оба берутся из нормализованной записи, фактически сохранённой в каталоге.
- Изменённые файлы: `bot.py`, `tests/test_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: regression сначала зафиксировала raw ID в audit; затем bind tests прошли 7 passed, 20 deselected. Добавлен отдельный regression на ошибку storage: audit не вызывается и false success не выдаётся; bind tests после этого — 8 passed, 20 deselected. Связанный общий набор повторно проверен: 124 passed.
- Следующая задача: продолжить P2 lot/catalog integrity проверки, не связывая preview с резервированием или выдачей.

## P2-02 — отказ привязки при ошибке каталога
- Статус: DONE
- Результат: добавлен regression, что ошибка сохранения каталога при `/catalog_funpay_bind` не запускает audit и не показывает успешную привязку; исходный immutable Product остаётся без изменения.
- Изменённые файлы: `tests/test_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_catalog_command.py -k "funpay_bind" -q` — 8 passed, 20 deselected.
- Следующая задача: продолжить P2 lot/catalog integrity проверки.

## P2-06a — одинаковая строгая схема Cardinal event reader/writer
- Статус: DONE
- Результат: writer проверял поля через равенство словарей, где `True == 1`, и мог записать event, который строгий reader отвергал. Reader/writer теперь используют общий точный набор ключей и проверку настоящих integer до записи/разбора; malformed event writer отклоняет до создания spool файла.
- Изменённые файлы: `integrations/funpay_cardinal/steam_cart_bridge.py`, `tests/test_funpay_cardinal_bridge.py`, `CODEX_PROGRESS.md`.
- Проверки: новые writer regressions сначала выявили принятие bool-полей и payload больше reader limit; затем `py -3 -m pytest tests/test_funpay_cardinal_bridge.py tests/test_catalog_command.py tests/test_runtime_file_policy.py -q` — 74 passed.
- Следующая задача: продолжить P2 lot/catalog integrity проверки без runtime выдачи.

## P2-02 — отдельная диагностика повреждённого каталога в FunPay preview
- Статус: DONE
- Результат: `/catalog_funpay_preview` раньше сводил ошибку `load_catalog` к сообщению «уникальное сопоставление не найдено». Теперь повреждённый/недоступный каталог получает отдельную операторскую диагностику; ledger, каталог и склад не меняются.
- Изменённые файлы: `bot.py`, `tests/test_catalog_command.py`, `CODEX_PROGRESS.md`.
- Проверки: regression сначала получила misleading generic message; затем `py -3 -m pytest tests/test_catalog_command.py -k "catalog_funpay_preview" -q` — 6 passed, 23 deselected; `py -3 -m pytest tests/test_catalog_command.py tests/test_product_catalog.py tests/test_funpay_cardinal_bridge.py tests/test_product_model.py tests/test_runtime_file_policy.py -q` — 134 passed.
- Следующая задача: продолжить P2 lot/catalog preview проверки; выдача остаётся отключённой.

## P4 — handoff неподтверждённых гарантийных условий
- Статус: DONE
- Результат: FAQ требует оператора при неподтверждённых гарантийных темах в вопросе о цене/выдаче, включая гарантию, скидки/комиссии/налоги, валюту, регион/страну, срок, активацию, совместимость, цифровой формат/ключ, edition/DLC и состав товара. Регрессии подтвердили, что поддержанный intent цены не скрывает эти вопросы; короткие токены `key`/`DLC` проверяются по границам слова.
- Изменённые файлы: `product_faq.py`, `tests/test_product_faq.py`, `CODEX_PROGRESS.md`.
- Проверки: первый проход новых compound случаев выявил 2 частичных ответа; после исправления фильтра и граничных тестов `py -3 -m pytest tests/test_product_faq.py tests/test_faq_preview_command.py tests/test_ai_consultant.py -q` — 52 passed.

## P4 — лимит длины FAQ preview
- Статус: DONE
- Результат: пользовательский FAQ-вопрос ограничен 1000 символами в preview-модели; длинный вопрос требует операторской проверки и не включается в Telegram-ответ. Добавлены unit и handler regressions.
- Изменённые файлы: `product_faq.py`, `bot.py`, `tests/test_product_faq.py`, `tests/test_faq_preview_command.py`, `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_product_faq.py tests/test_faq_preview_command.py tests/test_ai_consultant.py -q` — 54 passed; `git diff --check` — PASS.
- Проверки: `py -3 -m pytest tests/test_product_faq.py tests/test_faq_preview_command.py tests/test_ai_consultant.py -q` — 54 passed; `git diff --check` — PASS.
- Следующая задача: проверить неизвестные и неоднозначные формулировки FAQ; handoff остаётся операторским, автоматическая отправка отключена.

## P4 — handoff вопросов о неподдержанном контексте цены/товара
- Статус: DONE
- Результат: вопрос «Цена зависит от чего?» ранее получал частичный ответ с текущей ценой, хотя просит неподтверждённую причину/условие. FAQ теперь передаёт оператору вопросы о зависимости, причинах, рекомендациях и продавце; неизвестные формулировки остаются без каталожного ответа.
- Изменённые файлы: `product_faq.py`, `tests/test_product_faq.py`, `CODEX_PROGRESS.md`.
- Проверки: целевой тест сначала выявил 1 частичный ответ; после исправления `py -3 -m pytest tests/test_product_faq.py tests/test_faq_preview_command.py tests/test_ai_consultant.py -q` — 59 passed.
- Следующая задача: проверить актуальную обработку FAQ preview handler на ошибки каталога и исключения формирования ответа, чтобы сбой не прекращал Telegram polling.

## P4 — fail-closed при ошибке FAQ preview handler
- Статус: DONE
- Результат: неожиданное исключение формирования FAQ preview теперь возвращает короткое безопасное сообщение без деталей исключения; ошибка Telegram `send_message` остаётся вне catch и не маскируется.
- Изменённые файлы: `bot.py`, `tests/test_faq_preview_command.py`, `CODEX_PROGRESS.md`.
- Проверки: failure-injection test подтвердил отсутствие утечки исключения; `py -3 -m pytest tests/test_product_faq.py tests/test_faq_preview_command.py tests/test_ai_consultant.py -q` — 60 passed; `git diff --check` — PASS.
- Следующая задача: проверить readiness checklist проекта и выбрать ближайшую незавершённую безопасную P0/P1/P2 задачу по фактическому журналу.

## P2 — аудит low-stock alert episode/dedup
- Статус: DONE (read-only audit; code unchanged)
- Результат: локально проверены повторное подавление alert до recovery, переотправка после recovery/удаления товара, новый episode после изменения минимума, persist-before-send, отсутствие send при ошибке state write и отсутствие retry после неопределённого Telegram timeout. Pending batch сохраняет неподтверждённые IDs на следующий проход. Дефекта в проверенном объёме не найдено.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: `py -3 -m pytest tests/test_low_stock_alerts.py tests/test_stock_thresholds.py tests/test_stock_threshold_file.py -q` — 33 passed; `git diff --check` — PASS (CRLF/LF warnings только в других локально изменённых файлах).
- Следующая задача: P1 — проверить Windows process guard на stale PID reuse и fail-closed поведение при некорректном lock state.

## P1 — повторная сверка Windows process guard и restart recovery
- Статус: DONE (read-only audit; повторные тесты не запускались)
- Результат: текущие `run_bot.ps1` и Python guard используют named mutex без PID state; abandoned mutex принимается как освобождённый системный lock, direct-run mutex закрывается в shutdown path, launcher mutex освобождается в `finally`. Stale PID reuse к этой реализации неприменим. Recovery marker проверяется до запуска и после updater; отдельные tests уже покрывают marker, поэтому повторный прогон не требовался. Нативный bot/runtime не запускался.
- Изменённые файлы: только `CODEX_PROGRESS.md`.
- Проверки: source inspection; ранее выполненные P1-01 isolated tests — 19 passed, 2 skipped (см. запись выше); `git diff --check` — PASS.
- Следующая задача: P5 — проверить plugin preview на отсутствие импортирования/исполнения plugin кода и ограничение отображаемых недоверенных manifest данных.

## P2/P5 — итоги автономного цикла supplier/Cardinal (2026-11-30)
- Статус: DONE для локальных проверок; live order→lot mapping остаётся BLOCKED независимым источником данных.
- Результат: Cardinal spool replay с тем же order/subcategory/lot/candidate count и новым timestamp идемпотентен, первое событие неизменно; конфликт бизнес-полей отклоняется. Failure-injection подтвердил очистку temp при недоступном hard-link. Supplier HTTPS settings теперь отклоняет malformed authority/port. Supplier adapter не следует 301/302/303/307/308 и не имеет purchase/mutation API. Supplier status скрывает URL path/query/fragment и token. Import preview fail-closed при client exception/duplicate external ID и показывает supplier availability отдельно от локального `quantity=0`. Supplier display sanitization убирает Cc/Cf controls (кроме ZWJ) и bidi controls, сохраняя combining marks/RTL/emoji.
- Изменённые файлы за цикл: `integrations/funpay_cardinal/steam_cart_bridge.py`, `supplier_http.py`, `supplier_preview.py`, `tests/test_funpay_cardinal_bridge.py`, `tests/test_supplier_http.py`, `tests/test_supplier_preview.py`, `tests/test_supplier_catalog_command.py`, `tests/test_supplier_status.py`, `CODEX_PROGRESS.md`.
- Проверки: Cardinal/catalog/model/runtime file policy — 138 passed; supplier suite последним прогоном — 128 passed; plugin/supplier suite — 129 passed; low-stock suite — 33 passed; P1 guard tests уже были ранее проверены (19 passed, 2 skipped). Последний `git diff --check` — PASS, Git сообщал только newline normalization warnings. Реальные торговые операции и сетевые вызовы поставщиков не выполнялись.
- Остаточные ограничения: `docs/LAUNCH_READINESS_CHECKLIST.md` остаётся NO-GO до ручного recipient review и свежей live-проверки; FunPay payment ingestion не предоставляет независимый lot ID. Новая sanitization не меняет Playerok, credentials или runtime data.
- Следующая задача: проверить monetary bounds supplier import preview на экстремальные Decimal exponent/precision значения.

## P2 — monetary bounds supplier import preview
- Статус: DONE (существующая модельная защита подтверждена integration regressions)
- Результат: direct tests на import preview подтвердили отказ для extreme exponent и excess precision как purchase price, так и sale price. Product validation блокирует товар до вывода/импорта; HTTP adapter не является единственной границей проверки.
- Изменённые файлы: `tests/test_supplier_preview.py`, `CODEX_PROGRESS.md`.
- Проверки: 6 новых bounds cases passed; полный supplier HTTP/preview/command/model/status набор — 134 passed; `git diff --check` — PASS (newline normalization warnings).
- Следующая задача: завершить текущий supplier P2 аудит проверкой интеграции low-stock alert с локальным, а не поставщицким остатком.

## P2 — extensible read-only supplier API adapter base
- Статус: DONE (базовый extension contract; конкретные vendor integrations требуют их API docs)
- Результат: введён `SupplierCatalogAdapter` protocol и `DefaultSupplierAdapter`. Адаптер поставщика может построить auth headers, извлечь rows из произвольной read-only JSON структуры и нормализовать vendor fields к `ТоварПоставщика`; общий HTTP transport сохраняет HTTPS, timeouts, redirect refusal, bounded streaming/body, strict JSON, duplicate-ID rejection и response close. Header injection проверяется до GET. README и roadmap объясняют процесс будущего подключения и явно перечисляют пока не реализованные pagination/OAuth refresh/signatures.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `README.md`, `docs/ROADMAP.md`, `CODEX_PROGRESS.md`.
- Проверки: 2 новые contract tests и 3 malformed-header tests прошли; `py -3 -m pytest tests/test_supplier_http.py tests/test_supplier_http_env.py tests/test_supplier_preview.py tests/test_supplier_catalog_command.py tests/test_supplier_model.py tests/test_supplier_status.py -q` — 141 passed; `git diff --check` — PASS (newline normalization warnings).
- Ограничения: только read-only GET каталога; network не запускался, покупка/импорт/заказ/платёж отсутствуют. Ни один конкретный поставщик ещё не подключён без его API документации.
- Следующая задача: выделить reusable field-mapping adapter, чтобы подключение нового API не требовало наследования и переопределения Python кода для простых JSON схем.

## P2 — декларативный JSON field-map для supplier APIs
- Статус: DONE (универсальная read-only основа; конкретные API ещё не подключены)
- Результат: добавлен `JSONFieldMapSupplierAdapter`: настраиваемые вложенный `rows_path`, ID/name/price/currency/availability fields и auth header/prefix. Добавлены validation guards для path/field и CRLF header injection. Нестандартный API подключается через `SupplierCatalogAdapter`; shared transport остаётся единой безопасной HTTP границей. README показывает пример подключения и требования к документации.
- Изменённые файлы: `supplier_http.py`, `tests/test_supplier_http.py`, `README.md`, `CODEX_PROGRESS.md` (также ранее в этом цикле обновлён `docs/ROADMAP.md`).
- Проверки: nested field-map/auth test и 4 invalid-config regressions passed; `py -3 -m pytest tests/test_supplier_http.py tests/test_supplier_http_env.py tests/test_supplier_preview.py tests/test_supplier_catalog_command.py tests/test_supplier_model.py tests/test_supplier_status.py -q` — 146 passed; `git diff --check` — PASS с CRLF/LF normalization warnings.
- Ограничения: generic GET JSON only. Пагинация, OAuth refresh, request signing и закупки потребуют документации конкретного API и отдельных адаптеров; live requests не выполнялись.
- Следующая задача: при получении API-документации добавить отдельный vendor adapter и isolated contract fixtures, сохраняя shared transport.
