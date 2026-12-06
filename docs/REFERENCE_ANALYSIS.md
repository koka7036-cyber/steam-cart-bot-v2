# Анализ внешних источников

## Зависимости нативной Windows-оболочки

Для отдельного окна Dashboard выбраны [pywebview](https://github.com/r0x0r/pywebview) (BSD-3-Clause) и [PyInstaller](https://github.com/pyinstaller/pyinstaller) (GPL с исключением для bootloader). Исключение PyInstaller разрешает распространять собранное приложение без публикации кода самого приложения по GPL; условия сторонних включённых библиотек всё равно проверяются отдельно. Версии закреплены в `requirements-desktop.lock.txt`, а lock проверяется `pip-audit`. WebView2 Runtime и .NET Desktop Runtime являются системными зависимостями и не встраиваются в дистрибутив.

## LittleFox API: `Retry-After` — 2026-12-03

Повторно изучена [официальная документация LittleFox API v1](https://littlefox-api.ru/docs?lang=ru). Для HTTP 429 она предписывает ожидание числа секунд из заголовка `Retry-After`; GET известного заказа нельзя вызывать чаще одного раза в 5 секунд. В изолированном клиенте срок 429 теперь сохраняется в SQLite-журнале и применяется ко всем операциям в пределах хэшированного scope API-ключа, в том числе после перезапуска. При отсутствующем/нечисловом заголовке локальная политика использует 60 секунд. Тесты работают на fake HTTP; live-запросов и покупок не было. Это не заменяет общее предиктивное ограничение минутной квоты.

## LittleFox API `delivery_data` — 2026-12-04

Повторно проверена текущая официальная [документация LittleFox API v1](https://littlefox-api.ru/docs?lang=ru) 2026-12-04 и ранее сохранённая [OpenAPI v1.2.1](https://littlefox-api.ru/api/v1/openapi.json). Текущая страница описывает `GET /api/v1/orders/{id}` и указывает `delivery_data` как одну непрозрачную строку. Она не задаёт, как это поле представляет заказ с `quantity > 1`. OpenAPI v1.2.1 по-прежнему описывает `Order.quantity` как целое число, а `Order.delivery_data` как `string|null` — полный исходный результат, который нужно сохранять непрозрачным значением; массив единиц, разделитель или соответствие частей результата заказанному количеству не указаны.

Документ не задаёт универсальный разделитель или схему отдельных единиц для всех товаров и не доказывает, что количество строк/элементов равно заказанному quantity. Decoder `services/supplier_littlefox_decoder.py` поэтому поддерживает только заказ quantity=1: сохраняет полную непустую строку как одну единицу и отвергает остальные количества. Он привязан к явному ID товара и собственной версии схемы; универсальный split/JSON-guessing запрещён. Для quantity > 1 нужен дополнительный официальный контракт конкретного товара или обезличенная подтверждённая fixture. Реальные покупки и выдачи не выполнялись.

Дата последней проверки текущей документации: 2026-12-04; API-запросы и покупки не выполнялись. Контракт OpenAPI закреплён fixture `tests/contracts/littlefox_delivery_contract_v1_2_1.json` и тестом `tests/test_supplier_littlefox_contract.py`. Из-за отсутствия multi-unit схемы decoder остаётся ограничен одной единицей на заказ. Внешние проекты используются только как источники публичной информации. Код, секреты и данные пользователей не копировались.

## FunPay order-to-lot identity: повторная проверка — 2026-12-07

Проверен текущий HEAD публичного [`sidor0912/FunPayCardinal`](https://github.com/sidor0912/FunPayCardinal/commit/d813d29a0f2a6ca3476c682945c4070a8aceef50), commit `d813d29a0f2a6ca3476c682945c4070a8aceef50` от 2026-12-06. В `handlers.py::setup_event_attributes_handler` обработчик всё ещё ищет текст, собранный из `server`, `side` и `description` профиля, внутри `e.order.description`; затем присваивает найденный `lot.id` полю `event.lot_id`. Следовательно, это вычисленный из описания кандидат, а не идентификатор, прочитанный из заказа.

В той же ревизии `OrderShortcut` описывает описание заказа, покупателя, статус, дату и подкатегорию, но не lot ID. Парсер полного заказа `FunPayAPI/account.py::__parse_order` читает `order_uid`, `section.local_id` как ID подкатегории и `type_data` (amount, player, secrets, server, side, fields); seller lot ID он не извлекает и модель `Order` его не хранит. `ChatShortcut.lot_id` относится только к ссылке открытого лота и не связывает заказ с лотом. Это подтверждает отсутствие источника в проверенных моделях и обработчике на указанном commit, но не доказывает отсутствие поля в необработанном ответе FunPay: официальная схема/raw fixture для него не найдена.

Локальный gate остаётся закрытым: `mapped_sets_for_order()` всегда возвращает отказ, а candidate допускается только в read-only preview. Существующие regression-тесты покрывают отсутствие кандидата, неподтверждённое совпадение описания, конфликтующие ID и неизменность read-only пути. Код и тесты не менялись, потому что новый первичный источник или воспроизводимый дефект gate не обнаружен; реальные обращения и торговые операции не выполнялись. Issue [#133](https://github.com/koka7036-cyber/steam-cart-bot-v2/issues/133) остаётся **BLOCKED** до появления официальной схемы или безопасной обезличенной fixture сырого ответа, подтверждающей стабильную связь order-to-lot.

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
