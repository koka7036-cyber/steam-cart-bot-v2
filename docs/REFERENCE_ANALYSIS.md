# Анализ внешних источников

## LittleFox API `delivery_data` — 2026-12-02

Повторно проверена официальная [документация LittleFox API v1](https://littlefox-api.ru/docs?lang=ru) 2026-12-02. В разделе «Покупка» указаны количества от 1 до 100 единиц одного товара. `data.delivery_data` описано как полный результат без преобразований: текст, несколько строк или JSON в виде строки; его нужно сохранять целиком, включая переносы строк. Однако опубликованный пример заказа имеет `quantity: 1`, а отдельная схема сопоставления элементов `delivery_data` отдельным единицам для `quantity > 1` отсутствует.

Документ не задаёт универсальный разделитель или схему отдельных единиц для всех товаров и не доказывает, что количество строк/элементов равно заказанному quantity. Decoder `services/supplier_littlefox_decoder.py` поэтому поддерживает только заказ quantity=1: сохраняет полную непустую строку как одну единицу и отвергает остальные количества. Он привязан к явному ID товара и собственной версии схемы; универсальный split/JSON-guessing запрещён. Для quantity > 1 нужен дополнительный официальный контракт конкретного товара или обезличенная подтверждённая fixture. Реальные покупки и выдачи не выполнялись.

Дата проверки: 2026-12-02; проверялась только публичная документация, API-запросы и покупки не выполнялись. Внешние проекты используются только как источники публичной информации. Код, секреты и данные пользователей не копировались.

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
