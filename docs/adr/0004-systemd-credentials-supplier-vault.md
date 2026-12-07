# ADR 0004: systemd credentials для keyring Supplier Vault

## Статус

Принято для реализации в изолированном opt-in factory. Не подключает Supplier Vault к `bot.py` и не активирует импорт поставок.

## Контекст

Windows Credential Manager и Azure Managed Identity уже поддерживаются отдельной фабрикой. Generic VPS источник отсутствует. Официальный systemd API передаёт `CREDENTIALS_DIRECTORY` с абсолютным путём к неизменяемым credentials конкретной службы; документация рекомендует `LoadCredential=` для загрузки файла и ограничивает доступ учётной записью службы.

## Рассмотренные варианты

- Переменная окружения с JSON: опирается на существующий loader, но секрет наследуется дочерними процессами и может быть доступен через процессное окружение.
- systemd `LoadCredential`: фиксированный файл, read-only потребление через `CREDENTIALS_DIRECTORY`, без изменения окружения приложения секретным значением. Подходит для Linux VPS с systemd.
- Azure Key Vault: уже существует для Azure Managed Identity, но не покрывает общий VPS.

## Решение

Добавить Linux-only источник `systemd_credentials` в фабрику Supplier Vault. Она читает только credential с фиксированным именем `steam-cart-supplier-vault-keyring`, проверяет нормализованный абсолютный каталог, открывает файл без следования финальной symlink, требует обычный файл и ограничивает размер существующим пределом keyring (65 536 байт). JSON затем проходит существующую строгую проверку keyring. Ошибки не раскрывают путь или содержимое; fallback на другой источник запрещён.

Источник доступен только при точном `STEAM_CART_SUPPLIER_VAULT_ENABLED=1` и явном `STEAM_CART_SUPPLIER_VAULT_KEY_SOURCE=systemd_credentials`. По умолчанию ничего не читается. Код не создаёт, не изменяет и не резервирует credentials. Текущий бот фабрику не вызывает.

## Последствия и границы

- VPS должен отдельно настроить systemd `LoadCredential=steam-cart-supplier-vault-keyring:/путь/к/защищённой/копии/keyring.json`; проект не управляет исходным keyring или его резервной копией.
- Проверка тестами с синтетическим временным файлом не подтверждает ACL, systemd unit или production deployment.
- Windows и Azure пути остаются неизменными.
- Отсутствующий, недоступный, некорректный, слишком большой или небезопасно разрешаемый файл останавливает запуск factory без fallback.
