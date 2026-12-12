# Сравнение ASF-плагинов для read-only интеграции

## Вывод

`FreePackages 1.7.2.4` — технический кандидат на ASF V7: официальный релиз загрузился в пустой лаборатории ASF 7.0.0.12 generic под .NET 11.0.0. Проверялась только загрузка. README версии подтверждает, что включение `EnableFreePackages` в конфигурации конкретного ASF-бота позволяет плагину автоматически активировать пакеты. Поэтому кандидат не включали в рабочую ASF и не проверяли с аккаунтами.

Для будущей узкой read-only интеграции upstream описывает `freepackages` как получение версии, а `queuestatus [Bots]` как чтение состояния очереди. Ни одна из этих команд пока не подключена в Steam Cart Manager. Вызовы очереди лицензий, активации, удаления лицензий, IPC `POST`, изменение конфигурации и включение плагина должны оставаться запрещены.

`ASFFreeGames 1.9.0.0` проверен как несовместимый с ASF V7: загрузка завершается до `RegisterBots()` на ASF 7.0.0.12/.NET 11.0.1 и 7.0.1.0; reflection-probe выявил отсутствующий `IBotCommand2`. README описывает сбор бесплатных игр из Reddit и рассылку `addlicense` вошедшим ботам. Это другое поведение, и кандидат не является совместимой заменой на проверенной версии ASF.

## Изменение в панели

На странице «Плагины ASF» добавлена статическая сравнительная справка, отделённая от загружаемого списка установленного экземпляра. У справки нет кнопок действий, она не читает профиль, не отправляет IPC-команды и не меняет конфигурацию. Реальный список плагинов по-прежнему загружается только после явного нажатия существующей кнопки.

## Проверки и безопасность

- `py -3.12 -m pytest -q tests/test_dashboard_browser.py -k asf_plugin_candidate_guide` — **1 passed**.
- `py -3.12 -m pytest -q tests/test_dashboard_browser.py` — **99 passed in 113.65s**. Набор включает desktop/mobile компоновку, отсутствие горизонтального переполнения, кнопок действий и сетевых запросов ASF при открытии справки.
- Первый GitHub Actions запуск выявил, что внешние ссылки в HTML нарушали существующий контракт «без внешних URL в Dashboard». Ссылки удалены из интерфейса; проверяемые источники приведены в этом документе. Python CI после исправления перезапускается.
- После исправления `py -3.12 -m pytest -q tests/test_web_dashboard_status.py tests/test_dashboard_browser.py` — **200 passed in 156.99s**.
- GitHub Actions PR #651 на кодовом коммите `c9e7881e`: Python 3.11 — **3174 passed, 5 skipped**; Python 3.12 — **3174 passed, 5 skipped**; Dashboard browser — **99 passed**; Windows desktop build, PowerShell syntax, Playerok SDK smoke, CodeQL и Dependency Review — **pass**. Первый неудачный run относился к предыдущему коду со ссылками и не является результатом исправленного коммита.
- Реальные ASF, Steam, учётные записи, активации пакетов и торговые операции не запускались.

## Источники

- [FreePackages README версии 1.7.2.4](https://github.com/Citrinate/FreePackages/blob/1.7.2.4/README.md).
- [Релиз FreePackages 1.7.2.4](https://github.com/Citrinate/FreePackages/releases/tag/1.7.2.4).
- [ASFFreeGames README](https://github.com/maxisoft/ASFFreeGames#readme).
- [Релиз ASFFreeGames 1.9.0](https://github.com/maxisoft/ASFFreeGames/releases/tag/v1.9.0).
- Изолированные протоколы загрузки: [FreePackages](2026-12-12-freepackages-1724-asf70012-smoke.md), [ASFFreeGames](2026-12-12-asffreegames-19-asf7012-smoke.md).

## Откат и следующий шаг

Откат UI — revert коммита, удаляющего блок `#сравнение-плагинов-asf` и его браузерный тест. Следующий шаг — проектировать read-only команды только после появления проверенной сборки FreePackages в выбранном изолированном ASF; пока кандидат остаётся информационной справкой.
