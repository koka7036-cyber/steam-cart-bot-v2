# Анализ внешних источников

## Чтение сообщений покупателей FunPay и Playerok — 2026-12-08

### Playerok

- Ранее изученная [документация PlayerokAPI](https://playerokapi.readthedocs.io/ru/latest/account.html) относится к другому пакету. README [PyPlayerokAPI](https://github.com/kekch127/PyPlayerokAPI/blob/master/README.md) называет его отдельной переработанной реализацией, а не форком; методы первого проекта нельзя переносить на второй по совпадению имён.
- В исходнике версии `1.1.5` [`account/chat.py`](https://github.com/kekch127/PyPlayerokAPI/blob/00da3420d86c00ec46d570ed6a8b77c8834a5a42/PyPlayerokAPI/account/chat.py) `get_chats` и `get_chat_messages` ограничивают `count` значением 24 и вызывают transport с `method="get"`; `mark_chat_as_read` и `send_message` используют POST. Это граница SDK, не доказательство отсутствия серверных побочных эффектов при GET.
- `AccountClient(token=...)` создаёт `Transport`; его конструктор копирует `cacert.pem` в фиксированный `%TEMP%/cacert.pem`, а `close()` закрывает сессию, но не удаляет копию. Панель направляет копию в уникальную папку внутри каталога данных проекта и удаляет её после закрытия клиента. В опубликованных wheel/sdist файл `cacert.pem` отсутствует; только при отсутствии ожидаемого файла адаптер берёт CA bundle из `certifi`, сохраняя TLS-проверку и не изменяя site-packages.
- Интеграция использует только `get_chats(count=24)` и `get_chat_messages(chat_id, count=24)`, вызываемые вручную. Listener не стартует, отдельные действия `mark_chat_as_read`/`send_message` и загрузка файлов не вызываются. Токен берётся из `PLAYEROK_TOKEN`, не возвращается в API, а SDK DEBUG-сообщения проходят временный фильтр маскировки.
- SHA-256 PyPI wheel `68e6ad5bb92669f132f0ad8cee4af7040e63a1a0f969bcf0fcac3a0b43cf5ac7` и sdist `4f8f55bdf851de19958c95daa2813236dd94ce7ea1313802b8b833f0de29b483` совпадают с [официальным JSON PyPI](https://pypi.org/pypi/pyplayerokapi/1.1.5/json). После нормализации CRLF все Python-файлы обоих артефактов совпадают с upstream-коммитом `00da3420d86c00ec46d570ed6a8b77c8834a5a42`; в них отсутствует `cacert.pem`. Sdist также не содержит `requirements.txt`, хотя `setup.py` читает его безусловно, поэтому source build завершается ошибкой. `requirements-playerok.txt` ограничен wheel-дистрибутивом. PyPI указывает отсутствие provenance. Live-побочные эффекты GET остаются непроверенными. Пакет неофициальный; FunPay inbox не подключён.

### FunPay

- В публичном коде [FunPay Cardinal `account.py`](https://github.com/sidor0912/FunPayCardinal/blob/main/FunPayAPI/account.py) `Account.get_chats(update=True)` вызывает `request_chats()`, а тот обращается к `abuse_runner` и разбирает объект `chat_bookmarks`. Это внутренний механизм Cardinal, а не подтверждённый официальный API площадки. Для ручного чтения списка не следует запускать долгоживущий `Runner`.
- В том же исходнике `get_chat_history` получает историю через `abuse_runner`; если передан `last_message_id`, используется GET `chat/history?node=...&last_message=...`. `get_chat` выполняет GET страницы чата. Это подтверждает наличие путей чтения в библиотеке, но не гарантирует стабильность схемы или отсутствие серверных побочных эффектов.

### Безопасная граница и дальнейшая работа

В Dashboard есть ручной просмотр inbox Playerok, а ответы покупателям остаются только локальными черновиками. Установка SDK в рабочее окружение, live-запросы к Playerok/FunPay и данные аккаунтов не использовались при тестах. CA fallback проверяется fake SDK. Перед live-допуском остаются анализ побочных эффектов GET и отдельный подтверждённый контракт FunPay.

## Плагины ArchiSteamFarm — 2026-12-08

Официальные описания подтверждают различия команд между текущими кандидатами и прежними плагинами: [ASFFreeGames](https://github.com/maxisoft/ASFFreeGames/blob/main/README.md) автоматизирует сбор игр с Reddit, распространяет `addlicense` на вошедшие боты и предоставляет `getip`/настройки F2P и DLC; [FreeGamesClaimer 2.0.0](https://github.com/AnotherAsianDev/ASF-FreeGamesClaimer/releases/tag/v2.0.0) (MIT) использует иной набор параметров и уведомления. Оба варианта способны менять библиотеку аккаунта. [ASFAchievementManager](https://github.com/CatPoweredPlugins/ASFAchievementManager) (Apache-2.0) документирует просмотр (`alist`), установку (`aset`) и сброс (`areset`) достижений; для ASFAchievementUnlocker проверена только загрузка/объявление `unlock` и `lock`, полный паритет неизвестен. Для V7 ASF требует адаптации плагинов к breaking changes; успешная загрузка [ASFEnhance 3.0.0.4](https://github.com/chr233/ASFEnhance/releases) (AGPL-3.0) в пустом профиле не подтверждает совместимость команд/API. Дополнительно сохранённые логи одной ASF 7.0.1.0/.NET 11 и FreeGamesClaimer 2.0.0.0 показали успех на Generic ASF и `MissingMethodException` на OS-specific `win-x64`; [официальная инструкция ASF](https://github.com/JustArchiNET/ArchiSteamFarm/wiki/Plugins-development) объясняет это trimmed runtime. Решение: для тестов плагинов использовать отдельный Generic ASF, не заменять активный набор без проверки паритета. Исходники и DLL сторонних проектов в репозиторий не копировались.

## Зависимости нативной Windows-оболочки

Для отдельного окна Dashboard выбраны [pywebview](https://github.com/r0x0r/pywebview) (BSD-3-Clause) и [PyInstaller](https://github.com/pyinstaller/pyinstaller) (GPL с исключением для bootloader). Исключение PyInstaller разрешает распространять собранное приложение без публикации кода самого приложения по GPL; условия сторонних включённых библиотек всё равно проверяются отдельно. Версии закреплены в `requirements-desktop.lock.txt`, а lock проверяется `pip-audit`. WebView2 Runtime и .NET Desktop Runtime являются системными зависимостями и не встраиваются в дистрибутив.

## Визуальные источники Dashboard — 2026-12-07

Для общей иерархии тем рассмотрены официальные [токены Fluent 2](https://fluent2.microsoft.design/design-tokens) и рекомендации по [навигации Fluent 2](https://fluent2.microsoft.design/components/web/react/core/nav/usage): семантические роли цветов, читаемые подписи и ясные группы меню. Значения и код Fluent не копировались. Запрошенные владельцем референсные изображения BotForge отсутствовали среди доступных вложений и файлов репозитория; поэтому точное визуальное сопоставление и вывод о совпадении не делались. Этот проход ограничен CSS-токенами и расположением двух существующих виджетов обзора.

## LittleFox API: `Retry-After` — 2026-12-03

Повторно изучена [официальная документация LittleFox API v1](https://littlefox-api.ru/docs?lang=ru). Для HTTP 429 она предписывает ожидание числа секунд из заголовка `Retry-After`; GET известного заказа нельзя вызывать чаще одного раза в 5 секунд. В изолированном клиенте срок 429 теперь сохраняется в SQLite-журнале и применяется ко всем операциям в пределах хэшированного scope API-ключа, в том числе после перезапуска. При отсутствующем/нечисловом заголовке локальная политика использует 60 секунд. Тесты работают на fake HTTP; live-запросов и покупок не было. Это не заменяет общее предиктивное ограничение минутной квоты.

## LittleFox API `delivery_data` — 2026-12-07

Повторно проверена текущая официальная [документация LittleFox API v1](https://littlefox-api.ru/docs) 2026-12-07 и ранее сохранённая [OpenAPI v1.2.1](https://littlefox-api.ru/api/v1/openapi.json). Публичная документация подтверждает `quantity` от 1 до 100 для одного товара и требует сохранять `delivery_data` без преобразований, включая переносы строк. Полный результат может быть обычным текстом, несколькими строками или JSON в виде строки. Пример успешного заказа показывает только `quantity: 1`; руководство не задаёт соответствие элементов выдачи отдельным единицам при `quantity > 1`. OpenAPI v1.2.1 описывает `Order.quantity` как целое число, а `Order.delivery_data` как `string|null`; массив единиц, разделитель или соответствие частей результата заказанному количеству не указаны.

Документ не задаёт универсальный разделитель или схему отдельных единиц для всех товаров и не доказывает, что количество строк/элементов равно заказанному quantity. Decoder `services/supplier_littlefox_decoder.py` поэтому поддерживает только заказ quantity=1: сохраняет полную непустую строку как одну единицу и отвергает остальные количества. Он привязан к явному ID товара и собственной версии схемы; универсальный split/JSON-guessing запрещён. Для quantity > 1 нужен дополнительный официальный контракт конкретного товара или обезличенная подтверждённая fixture. Реальные покупки и выдачи не выполнялись.

Дата последней проверки текущей документации: 2026-12-07; страницы читались без API-ключа, запросов к endpoint и покупок. Контракт OpenAPI закреплён fixture `tests/contracts/littlefox_delivery_contract_v1_2_1.json` и тестом `tests/test_supplier_littlefox_contract.py`. Из-за отсутствия multi-unit схемы decoder остаётся ограничен одной единицей на заказ. Внешние проекты используются только как источники публичной информации. Код, секреты и данные пользователей не копировались.

Повторная проверка исходников FunPayCardinal выполнена на upstream commit `ca8faf3c4464b55bbb56aab5c9ab79fc1ee72bf8`.

## G-Engine API v2.1: разрешённость доступа

Проверена [официальная документация G-Engine v2.1](https://api.g-engine.net/v2.1/docs) (OAS 3.1, UI версии 2.24.18). Она указывает, что API — проприетарный продукт ggsel, доступен только авторизованным пользователям внутренней системы, а использование вне согласованных условий запрещено. Каждый запрос требует `X-API-Key` и отправки с IP из allowlist; документированы ответы 401, 403 и method-specific 429.

Страница перечисляет Steam key storefront `GET /keys/storefront`, `GET /keys/storefront/{product_id}`, список/создание заказа `GET|POST /keys/orders`, чтение `GET /keys/orders/{order_id}` и оплату `POST /keys/orders/{order_id}/pay`. Сам факт публичной документации не подтверждает право проекта на вызовы; схема доступа, запросы и финансовые операции не проверялись. До подтверждения согласованных условий не создавать adapter, не отправлять сетевые запросы и не копировать закрытый SDK/код. См. [Issue #153](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/153).

## FunPay Cardinal: идентификация лота в заказе

### Проверенные факты

- В upstream [`handlers.py`](https://github.com/sidor0912/FunPayCardinal/blob/ca8faf3c4464b55bbb56aab5c9ab79fc1ee72bf8/handlers.py#L473) обработчик `setup_event_attributes_handler` перебирает лоты профиля, сравнивает составленное описание лота с `e.order.description` и после совпадения присваивает `lot.id` полю `event.lot_id`. Значение вычислено Cardinal из текста и не прочитано из отдельного поля заказа.
- В публичной модели [`OrderShortcut`](https://github.com/sidor0912/FunPayCardinal/blob/ca8faf3c4464b55bbb56aab5c9ab79fc1ee72bf8/FunPayAPI/types.py#L346) нет lot ID. Модель полного [`Order`](https://github.com/sidor0912/FunPayCardinal/blob/ca8faf3c4464b55bbb56aab5c9ab79fc1ee72bf8/FunPayAPI/types.py#L448) также не объявляет его.
- Обёртка [`get_orders_by_ids`](https://github.com/sidor0912/FunPayCardinal/blob/ca8faf3c4464b55bbb56aab5c9ab79fc1ee72bf8/FunPayAPI/account.py#L1398) запрашивает `/api/orders/get`; её [`__parse_order`](https://github.com/sidor0912/FunPayCardinal/blob/ca8faf3c4464b55bbb56aab5c9ab79fc1ee72bf8/FunPayAPI/account.py#L2339) использует `order_uid`, `section.local_id` и поля `type_data` (amount/player/secrets/server/side/fields), но не извлекает отдельный lot ID. `section.local_id` здесь передаётся в поиск подкатегории и не считается ID лота.
- Проверен исходный код wrapper/parser, а не фактический ответ авторизованного endpoint: upstream не предоставляет в репозитории fixture ответа `/api/orders/get` или схему этого JSON. Поэтому нельзя заключать, что неизвестные wrapper'у ключи отсутствуют в сыром ответе. Live-запрос не выполнялся.
- В локальном [steam_cart_bridge.py](../integrations/funpay_cardinal/steam_cart_bridge.py) кандидат Cardinal дополнительно сверяется с единственным совпадением по тексту заказа и локальным профилем. Команда `/catalog_funpay_preview` явно показывает результат как неподтверждённый. Эти проверки снижают неоднозначность, но не доказывают, какой лот был приобретён.
- Ветка интеграции не выполняет реальную выдачу на основании этой эвристики. Совпадение нельзя считать основанием для резервирования.

### Вывод и ограничения

Подтверждённого source-authored order-to-lot поля в изученных публичных моделях и обработчике не обнаружено. Это не доказывает, что такого значения нет в непубличном ответе или поддерживаемом endpoint. Источник пока нельзя проверить без безопасной redacted fixture/schema сырого ответа или официальной документации; до появления такого артефакта исследование помечено **BLOCKED**. Lot candidate остаётся только read-only диагностикой и не может стать product mapping, резервом или основанием выдачи.

Решение продолжить исследование и критерии приёмки заведены в [Issue #133](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/133). Лицензия upstream-репозитория не указана в GitHub metadata; сторонний код в проект не переносился.

### Что не проверялось

- Live-события, live FunPay аккаунт, Golden Key, cookies и пользовательские данные.
- Запросы к FunPay API или изменение production лотов.
- Запуск FunPay Cardinal: он отсутствует в рабочей среде.
- Авторитетность/стабильность скрытых полей HTML и внутренних API payload.

## GitHub Projects

Проект пользователя `Steam Bot Development` существует, но локальный `gh` токен не имеет OAuth scope `project`, поэтому item-add/item-edit не выполнены. Issue #133 создан и помечен FunPay/важностью; изменение OAuth-разрешений не выполнялось. Управление доской продолжится через подключённый интерфейс, если появится поддерживаемый доступ.

## Поставщики: LittleFox и G-Engine

- Официальная [документация LittleFox API v1](https://littlefox-api.ru/docs?lang=ru) подтверждает каталог `GET /api/v1/products`, параметры страниц `page`/`limit` (до 100), метаданные `total`, `pages`, `has_more`, остатки `stock`/`stock_unlimited` и `wholesale_tiers` с `min_quantity`, `unit_price`, `currency` и точной суммой `unit_price_kopeks`. LittleFox покупки с баланса не выполнялись.
- G-Engine [страница API v2.1](https://api.g-engine.net/v2.1/docs) ссылается на OpenAPI 3.1 `https://api.g-engine.net/v2.1/openapi.json`. Схема указывает `X-API-Key`, IP allowlist и доступ только согласованным авторизованным пользователям; license помечена как proprietary и запрещает использование вне согласованных условий.
- G-Engine адаптер не создавался, API-вызовы не выполнялись. Публично доступное описание API не является доказательством права на подключение. Интеграция требует документального подтверждения разрешённых условий; API key нельзя помещать в исходники или CI.
