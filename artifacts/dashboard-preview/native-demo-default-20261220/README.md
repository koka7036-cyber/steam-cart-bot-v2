# Нативное демо Steam Cart Manager — 20.12.2026

`steam-cart-manager-native-demo-1429x895.jpg` — визуально проверенный снимок окна установленного Steam Cart Manager 3.0 в синтетическом деморежиме, размер захвата 1429×895. На снимке русская главная панель; реальные площадки и торговые операции выключены. Процесс запускался с изолированным `LOCALAPPDATA` внутри `var/dashboard-demo-profile/`, без диагностического флага `--disable-gpu`.

Снимок подтверждает только текущий размер окна, не целевые 1920×1080 и 2560×1440.

Точная команда запуска из PowerShell:

```powershell
$env:LOCALAPPDATA = 'C:/Users/Koka7/.codex/worktrees/dashboard-native-screenshot-20261220/var/dashboard-demo-profile'
& 'C:/Users/Koka7/AppData/Local/Programs/SteamCartManager/SteamCartManager.exe'
```
