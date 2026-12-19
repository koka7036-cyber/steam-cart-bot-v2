# Нативная демопанель из main

Снимок steam-cart-manager-main-demo-1707x912.jpg (1707×912), фактически захваченное развернутое окно Steam Cart Manager 3.0.

- Исходный коммит: aa065dd35d875558b316f23a34a9db1127dc9038.
- SHA-256 установленного EXE: 59F51CFD581C1CB87BD6AAF14D79613827D26C03CAA615C10EFDEC46530A6324.
- Данные синтетические; подключения к FunPay, Playerok, Steam и поставщикам не выполнялись. Торговые действия выключены.
- Профиль WebView изолирован в var/dashboard-demo-profile-current-main-20261220/.
- Бот и ASF не запускались; после проверки демоприложение закрывается.

Повторный запуск из корня проекта в PowerShell (пока открыто окно панели):

    $exe = Join-Path $env:USERPROFILE 'AppData\Local\Programs\SteamCartManager\SteamCartManager.exe'
    $env:LOCALAPPDATA = Join-Path (Get-Location) 'var\dashboard-demo-profile-current-main-20261220'
    & $exe

Это подтверждает нативное отображение только при размере захвата 1707×912. 1920×1080 и 2560×1440 не проверены.
