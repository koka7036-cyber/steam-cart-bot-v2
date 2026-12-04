@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title Steam Cards Bot Launcher
cd /d "%~dp0"
set "LOG=%~dp0launcher_start.log"
> "%LOG%" echo [%date% %time%] Launcher started from "%~dp0"

if exist "%~dp0.bot_update_recovery_required" (
  echo [ERROR] Update recovery marker is present. Automatic startup is blocked; inspect the updater backup and recover manually.
  >> "%LOG%" echo [%date% %time%] ERROR: update recovery marker present; startup blocked.
  exit /b 24
)

echo ==================================================
echo Steam Cards Bot Launcher
echo ==================================================
echo.
echo Log: "%LOG%"
echo.
echo Checking for bot updates...
if exist "%~dp0update_bot.ps1" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0update_bot.ps1"
  if errorlevel 1 (
    echo [WARN] Update failed; continuing with the current installed version.
    >> "%LOG%" echo [%date% %time%] Update failed; continuing with current version.
  )
) else (
  echo [WARN] update_bot.ps1 missing; automatic updates unavailable.
)
echo.

echo [INFO] ASF is not started by this launcher. Start it manually only when required.
>> "%LOG%" echo [%date% %time%] ASF autostart skipped; manual launch is required when needed.

if not exist "%~dp0run_bot.ps1" (
  echo [ERROR] run_bot.ps1 not found beside start.bat.
  >> "%LOG%" echo [%date% %time%] ERROR: run_bot.ps1 missing.
  pause
  exit /b 2
)
echo Starting Telegram bot...
>> "%LOG%" echo [%date% %time%] Starting run_bot.ps1
if defined CARD_BOT_NONINTERACTIVE (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_bot.ps1"
) else (
  powershell.exe -NoProfile -NoExit -ExecutionPolicy Bypass -File "%~dp0run_bot.ps1"
)
echo.
echo Launcher finished. Log: "%LOG%"
if not defined CARD_BOT_NONINTERACTIVE pause
endlocal
