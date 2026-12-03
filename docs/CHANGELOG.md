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
