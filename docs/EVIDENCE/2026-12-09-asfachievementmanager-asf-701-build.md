# Проверка сборки ASFAchievementManager для ASF 7.0.1.0

## Исходники и версия ASF

Проверен официальный репозиторий [CatPoweredPlugins/ASFAchievementManager](https://github.com/CatPoweredPlugins/ASFAchievementManager), commit `a292b94a1164723c7f940aae303e19f744d3a2b1`. Репозиторий распространяется по Apache-2.0. В `.gitmodules` указана ветка ASF `7.0.0.11`, однако gitlink основного commit закреплён на ASF `6dca024487b9cfe47fc8cc86a38d9dcaa17f5cc8` и этот исходник ориентирован на `net10.0`.

Для отдельной проверки только в локальной лаборатории подмодуль переключён на официальный ASF 7.0.1.0, commit `1c42edf67f4109caeed58032f95619e4df51d577`. Его `Directory.Build.props` задаёт `Version=7.0.1.0` и `TargetFramework=net11.0`. Исходники плагина — commit `a292b94a1164723c7f940aae303e19f744d3a2b1`; production ASF и рабочий репозиторий проекта не изменялись.

## Сборка

Из корня отдельной копии исходников плагина выполнено:

```powershell
dotnet build ASFAchievementManager\ASFAchievementManager.csproj --configuration Release
```

Ссылка ASF собралась, но сам плагин завершился **10 ошибками компиляции**. Среди несовместимостей: отсутствуют `IBotCommand2` и `EAccess`; не совпадают сигнатуры `IBotSteamClient.OnBotSteamCallbacksInit`, `IBotSteamClient.OnBotSteamHandlersInit`, `IASF.OnASFInit` и `IPlugin.OnLoaded`, поскольку API ASF V7 передаёт `CancellationToken`. DLL плагина не получена.

## Граница проверки и вывод

Это проверка компиляции API, а не runtime-тест. ASF не запускалась; Steam-аккаунты, BotForge, IPC, команды плагина и Steam-операции не использовались. Лабораторная копия находится в игнорируемом `var/asf-achievement-manager-lab-20261209/`; исходники и сборочные артефакты не включены в Git.

**Вывод: текущий официальный commit ASFAchievementManager нельзя использовать как готовую замену для ASF 7.0.1.0/.NET 11.** Не заменять активную DLL. Следующий шаг — дождаться или получить совместимый порт, затем отдельно проверить сборку, безопасную загрузку и функциональный паритет команд на пустом тестовом профиле. До этого сохранённый рабочий набор ASF остаётся без изменений.

Откат не требуется: проектные изменения ограничены документацией; удаление этой записи и соответствующих строк в журналах отменит документационное обновление. Источники: [официальный репозиторий](https://github.com/CatPoweredPlugins/ASFAchievementManager), [официальный commit ASF 7.0.1.0](https://github.com/JustArchiNET/ArchiSteamFarm/commit/1c42edf67f4109caeed58032f95619e4df51d577).
