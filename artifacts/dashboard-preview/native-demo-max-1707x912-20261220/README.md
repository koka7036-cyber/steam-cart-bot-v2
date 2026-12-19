# Нативный снимок демопанели — 20.12.2026

Файл `steam-cart-manager-native-demo-1707x912.jpg` показывает главную страницу установленного Windows-приложения в развернутом окне WebView при захвате 1707×912 логических пикселей.

На экране видны русская навигация, сводка магазина и предупреждение о синтетических данных. Заголовок окна содержит «демо», торговые действия отключены. ASF, Telegram-бот и внешние торговые сервисы этой проверкой не запускались. После снимка окно закрыто, процесс `SteamCartManager.exe` завершён.

Проверялась существующая локальная сборка с SHA-256 `F29A99B19B94A008BE72E63F7148250542B71DFD31DE67B5487A954EF528A4B9`; отдельную пересборку перед снимком не выполняли. Профиль WebView изолирован в `var/dashboard-demo-profile-native-20261220/`.

Точная команда повторного демозапуска из PowerShell:

```powershell
$project = (git rev-parse --show-toplevel)
$env:LOCALAPPDATA = Join-Path $project 'var\dashboard-demo-profile-native-20261220'
$exe = Join-Path $env:USERPROFILE 'AppData\Local\Programs\SteamCartManager\SteamCartManager.exe'
& $exe
```

Этот снимок подтверждает нативное отображение только при размере захвата 1707×912. Он не подтверждает 1920×1080 или 2560×1440.
