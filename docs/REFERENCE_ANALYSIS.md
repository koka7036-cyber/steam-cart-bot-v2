# Анализ внешних источников

Дата проверки: 2026-12-01. Внешние проекты используются только как источники публичной информации. Код, секреты и данные пользователей не копировались.

Повторная проверка исходников FunPayCardinal выполнена на upstream commit `ca8faf3c4464b55bbb56aab5c9ab79fc1ee72bf8`.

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
