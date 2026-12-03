# Интеграция ArchiSteamFarm

## Совместимость runtime ASF V7

Для ASF V7.0.0.11 нужен .NET 11. В официальных примечаниях выпуска уточняется: общая сборка требует установленный .NET 11, а OS-specific сборки поставляются со встроенным runtime. Поэтому перед установкой проверьте тип загруженного архива и фактическую версию `dotnet`; не устанавливайте второй runtime, если он уже включён в сборку. ASF V7 также содержит breaking change внутренних API: плагины ASF V6 требуют совместимой версии для V7. Ошибка загрузки старого плагина — отдельная проблема и не исправляется одной установкой .NET.

Источник версии и требований: [официальный релиз ASF V7.0.0.11](https://github.com/JustArchiNET/ArchiSteamFarm/releases/tag/7.0.0.11). Версия ASF и runtime в проектном коде не закреплены; это описание не обновляет ASF, .NET, плагины, автозапуск или настройки и не подтверждает, что локальный ASF сейчас запускается. Не запускать ASF в диагностике проекта без отдельной необходимости.

## Результат локальной диагностики журналов — 2026-12-04

В среде проверки установлены `Microsoft.NETCore.App 11.0.0` и `Microsoft.AspNetCore.App 11.0.0`. Журнал подтверждает, что ASF V7.0.0.11 распознаёт `.NET 11.0.0`, проходит инициализацию конфигурации и базы, затем завершается с кодом 1 на этапе `InitPlugins`. Последние попытки указывают на `ASFFreeGames 1.9.0.0` и `ReflectionTypeLoadException`/`TypeLoadException`; более ранние строки упоминают `ASFEnhance 2.3.15.2`.

ASF V7.0.0.11 опубликован 29 ноября 2026 года; официальный changelog объявляет несовместимые изменения plugin API ([официальный релиз ASF V7.0.0.11](https://github.com/JustArchiNET/ArchiSteamFarm/releases/tag/7.0.0.11)). Последний найденный релиз ASFFreeGames — v1.9.0 от 6 марта 2025 года; его исходники указывают `net9.0` и ASF 6.1.3.3 ([релизы ASFFreeGames](https://github.com/maxisoft/ASFFreeGames/releases), [`.gitmodules`](https://github.com/maxisoft/ASFFreeGames/blob/v1.9.0/.gitmodules), [проект плагина](https://github.com/maxisoft/ASFFreeGames/blob/v1.9.0/ASFFreeGames/ASFFreeGames.csproj)). Это делает несовместимость `ASFFreeGames 1.9.0.0` с ASF V7 вероятной причиной `TypeLoadException`, но точный отсутствующий тип в журнале не указан, поэтому причина не доказана окончательно; более нового официального V7-релиза ASFFreeGames при проверке не найдено.

Текущий `ASFEnhance.dll` имел версию `3.0.0.4`; официальный релиз указывает совместимость с ASF `7.0.0.x` ([релиз ASFEnhance 3.0.0.4](https://github.com/chr233/ASFEnhance/releases/tag/3.0.0.4)); ранние строки журнала упоминают `ASFEnhance 2.3.15.2`. Установленный `ASFAchievementManager 1.1.0.0` ссылается на ASF 6.3.2.3; его последний найденный релиз опубликован 10 февраля 2026 года ([релизы ASFAchievementManager](https://github.com/CatPoweredPlugins/ASFAchievementManager/releases), [`.gitmodules`](https://github.com/CatPoweredPlugins/ASFAchievementManager/blob/1.1.0.0/.gitmodules)). Совместимость этого плагина с ASF V7 не подтверждена, но в предоставленном журнале он не назван как источник сбоя.

Вывод: отсутствие .NET 11 не объясняет наблюдаемое завершение; установленный ASF запускает runtime и падает при инициализации плагинов. На момент проверки процесс ASF не работал. ASF, DLL плагинов, конфигурация, авторизация и автозапуск не менялись; ASF повторно не запускался.

## Решение

ArchiSteamFarm (ASF) остаётся частью Steam Cart Bot и используется как отдельный Steam-провайдер/адаптер.

ASF не является бизнес-ядром проекта. Бизнес-логика не должна зависеть от конкретного IPC-вызова ASF.

Текущая интеграция:

`Telegram / Order Manager → Steam-логика → адаптер ASF → ASF IPC → Steam`

## Что уже используется

- проверка доступности ASF через IPC;
- получение Steam Guard 2FA-кода через команду ASF `2fa`;
- read-only статус конкретного ASF-бота через `status <bot>` с валидацией имени;
- подтверждение ожидающего действия через `2faok`;
- подтверждение создания Trade Offer через ASF;
- запуск ASF через `start.bat`;
- обнаружение `ArchiSteamFarm.exe` по настройке `CARD_BOT_ASF_DIR` или сохранённому пути.

## Техническая граница

Внутренний код проекта обращается к ASF через `steam_asf.py`.

Это позволяет:
- централизовать IPC;
- задавать адрес IPC через `ASF_IPC_URL`;
- при необходимости использовать `ASF_IPC_PASSWORD`;
- не дублировать HTTP-логику в `bot.py`;
- не выводить IPC-пароль в логи и сообщения;
- в будущем заменить способ подключения без переписывания Order Manager.

## Безопасность

ASF IPC по умолчанию используется локально на `127.0.0.1:1242`.

Если в ASF включён `IPCPassword`, пароль передаётся через HTTP-заголовок `Authentication` и не должен попадать в журналирование. Незащищённый HTTP разрешён только для loopback-адреса; удалённый IPC endpoint должен использовать HTTPS. Учётные данные в самом URL запрещены.

Не открывать ASF IPC наружу без отдельной сетевой защиты и необходимости; HTTPS не заменяет контроль сетевого доступа.

## Правило эксплуатации

ASF должен запускаться раньше бота и быть доступен через IPC.

Если ASF недоступен:
- бот не должен выдумывать успешный статус;
- диагностические функции должны показывать недоступность;
- операции, которым действительно требуется ASF, должны завершаться безопасно;
- реальные Trade Offers остаются выключенными до отдельного разрешения.

## Управление из Telegram

Добавлена read-only команда `/asf_status` для администратора.

Она:
- проверяет доступность ASF через IPC;
- показывает результат команды `status`;
- не меняет конфигурацию ASF;
- не меняет Steam-сессию;
- не выполняет Trade Offer и другие production-операции.

## Дальнейшее развитие

### Проверка возможностей Steam inventory и Trade

По официальному ASF API есть read-only endpoint `GET /Api/Bot/{botNames}/Inventory/{appID}/{contextID}`. ASF получает инвентарь через `bot.Actions.GetInventory()` и возвращает описание inventory assets. Для Steam Community cards целевая пара в текущем проекте — `753/6`.

Команды ASF `loot` и `transfer` отправляют инвентарь на Master/целевой ASF-бот; они являются торговыми действиями, не read-only диагностикой, и не должны использоваться для выдачи покупателю.

Текущая выдача использует direct Steam Community inventory snapshot, который связан с собственными проверками карточек, резервированием asset ID и фильтрацией неопределённых предложений. Репозиторий не закрепляет точную версию установленного ASF, а проект пока не реализует и не тестирует JSON-контракт ASF Inventory response. Поэтому оснований заменять production cache/Trade path нет.

Следующий безопасный шаг перед возможной интеграцией: зафиксировать совместимую версию ASF и добавить отдельный read-only adapter с fixtures для её API response; сравнивать нормализованный результат с текущей моделью только в тестах. До такой проверки сохранять текущий inventory/Trade path. Не выполнять live IPC-запросы, `loot`, `transfer` или Steam Trade Offers в ходе разработки.

Источники:
- [ASF IPC API](https://github.com/JustArchiNET/ArchiSteamFarm/wiki/IPC) описывает локальный API и указывает на актуальную Swagger-спецификацию запущенной версии.
- [ASF BotController.cs](https://github.com/JustArchiNET/ArchiSteamFarm/blob/e6e550ea094160676fadcdda88f42f85b2072e33/ArchiSteamFarm/IPC/Controllers/Api/BotController.cs) документирует Inventory GET endpoint и вызов `GetInventory`.
- [ASF Commands](https://github.com/JustArchiNET/ArchiSteamFarm/wiki/Commands) описывает `loot` и `transfer` как отправку предметов.
