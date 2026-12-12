# ASFFreeGames 1.9.0 на стабильной ASF 7.0.0.12

**Итог:** официальный ASFFreeGames 1.9.0 не загрузился и на стабильной ASF 7.0.0.12 под .NET 11.0.1. На этапе `InitPlugins()` ASF записала `ReflectionTypeLoadException`/`TypeLoadException` и завершилась с кодом 1. Следовательно, неисправность не ограничивается prerelease ASF 7.0.1.0; эту DLL нельзя считать совместимой с ASF V7.

## Артефакты

- Официальный релиз [ASF 7.0.0.12](https://github.com/JustArchiNET/ArchiSteamFarm/releases/tag/7.0.0.12), стабильная версия, Windows x64.
- `ASF-win-x64.zip`: SHA-256 `2f029aefd3be1df1f5442ad8b8eae119915dce6d45f0cd5c57e3f76f56c96a8f`; совпадает с опубликованным GitHub digest.
- Официальный [ASFFreeGames v1.9.0](https://github.com/maxisoft/ASFFreeGames/releases/tag/v1.9.0), commit `c9d3c472ace3153517c0b1cb7a72664516a96a1f`.
- `ASFFreeGames-generic.zip`: SHA-256 `6cb9f9ea2860fa592d7fe4abb24bf0d9e4618459a1dea7f9c810f9126ab484b1`; GitHub не публикует digest для этого актива.
- `ASFFreeGames.dll`: SHA-256 `6d0c8c83b4a6c202cb0e915d23cd6ba40ac05623a0af8f09dd41dc60a8c7c738`.
- Официальный `ASF-generic.zip` 7.0.0.12 для probe: SHA-256 `54f82576cf49f24eefb4d3046d8c2c2268b3191bc0a1aee8b55d69432b5e53ff`; совпадает с опубликованным GitHub digest.

## Метод и фактический вывод

Запуск выполнен в `var/asffreegames-asf70012-smoke-20261212/` с отдельным `--path isolated-home`. Конфигурация содержала только `IPC=false`, `AutoRestart=false`, `UpdatePeriod=0`; Steam-ботов, файлов аккаунтов, пользовательских настроек и `C:\CardBot` не было. Перед запуском проверено совпадение SHA-256 DLL.

Журнал сообщает ASF `V7.0.0.12 (win-x64; .NET 11.0.1)`, затем ошибку загрузки `ASFFreeGames, Version=1.9.0.0` в `InitPlugins()`, `ReflectionTypeLoadException` и `System.TypeLoadException`. `RegisterBots()` не достигнут. ASF сама завершилась с кодом 1 через 10 секунд после сообщения об ошибке; stderr пуст, остаточного процесса после проверки нет.

Локальный reflection-probe разрешил зависимости против официального `ASF-generic.zip` 7.0.0.12 и вызвал `Assembly.GetTypes()` для релизной DLL. `LoaderExceptions` выдал точную причину: `Could not load type 'ArchiSteamFarm.Plugins.Interfaces.IBotCommand2' from assembly 'ArchiSteamFarm, Version=7.0.0.12'`. Это подтверждает ту же несовместимость интерфейса, что и отдельный probe на ASF 7.0.1.0.

Reflection-probe собран SDK .NET 11.0.100 без сторонних пакетов; исходник, логи, архивы и конфигурация изоляции находятся в [локальной лаборатории](../../var/asffreegames-asf70012-smoke-20261212/README.md). Код возврата 2 принадлежит probe и намеренно обозначает пойманное исключение типов, а не аварийный выход ASF. Первая попытка копирования не включила DLL из-за PowerShell wildcard; она не засчитывается. Приведённый результат получен только во втором запуске после проверки наличия DLL и хеша.

## Последствия

ASFFreeGames 1.9.0 не готов для активной ASF V7 ни по результату ASF 7.0.1.0/.NET 11.0.0, ни по повторному smoke ASF 7.0.0.12/.NET 11.0.1. Не заменять им пользовательский рабочий плагин и не включать его в production. Нужен официальный ASF V7 совместимый выпуск или независимо собранный и проверенный порт с выполнением условий AGPL-3.0.

Активная ASF и плагины, BotForge, конфигурации, credentials, Golden Key, Steam-сессии, автозапуск и `C:\CardBot` не менялись. Команды, аккаунты и реальные торговые операции не запускались. Откат — revert документального коммита; тестовая лаборатория изолирована и удаляется независимо.