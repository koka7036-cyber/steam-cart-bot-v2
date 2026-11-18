@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title Steam Cards Bot Launcher
cd /d "%~dp0"
set "LOG=%~dp0launcher_start.log"
> "%LOG%" echo [%date% %time%] Launcher started from "%~dp0"

echo ==================================================
echo Steam Cards Bot Launcher
echo ==================================================
echo.
echo Log: "%LOG%"
echo.

REM Network updates are allowed only in the exact production profile.
powershell.exe -NoProfile -NonInteractive -Command "if ([Environment]::GetEnvironmentVariable('CARD_BOT_MODE', 'Process') -ceq 'production') { exit 0 } else { exit 1 }" >nul 2>&1
if errorlevel 1 (
  echo [INFO] Safe/test mode: updater network access is skipped.
  >> "%LOG%" echo [%date% %time%] Safe/test mode: updater skipped.
  goto UPDATE_CHECK_COMPLETE
)

echo Checking for bot updates...
if exist "%~dp0update_bot.ps1" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0update_bot.ps1"
  if errorlevel 1 (
    echo [ERROR] Update failed; bot startup is blocked.
    >> "%LOG%" echo [%date% %time%] Update failed; startup blocked.
    exit /b 1
  )
) else (
  echo [ERROR] update_bot.ps1 missing; bot startup is blocked.
  >> "%LOG%" echo [%date% %time%] update_bot.ps1 missing; startup blocked.
  exit /b 2
)
:UPDATE_CHECK_COMPLETE
echo.

REM Only an exact production mode may start ASF. A failed policy check is safe mode.
powershell.exe -NoProfile -NonInteractive -Command "if ([Environment]::GetEnvironmentVariable('CARD_BOT_MODE', 'Process') -ceq 'production') { exit 0 } else { exit 1 }" >nul 2>&1
if errorlevel 1 (
  powershell.exe -NoProfile -NonInteractive -Command "try { $p = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object { $_.Name -eq 'ArchiSteamFarm.exe' }); if ($p.Count -gt 0) { exit 0 }; exit 1 } catch { exit 2 }" >nul 2>&1
  if errorlevel 2 (
    echo [WARN] Safe/test mode: could not verify ASF process state; no ASF process will be started.
    >> "%LOG%" echo [%date% %time%] Safe/test mode: ASF state check failed; startup skipped.
  ) else if not errorlevel 1 (
    echo [WARN] Safe/test mode: ASF is already running and will be left untouched.
    >> "%LOG%" echo [%date% %time%] Safe/test mode: existing ASF process left untouched.
  ) else (
    echo [INFO] Safe/test mode: ASF will not be started.
    >> "%LOG%" echo [%date% %time%] Safe/test mode: ASF startup skipped.
  )
  goto ASF_READY
)

powershell.exe -NoProfile -NonInteractive -Command "try { $p = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object { $_.Name -eq 'ArchiSteamFarm.exe' }); if ($p.Count -gt 0) { exit 0 }; exit 1 } catch { exit 2 }" >nul 2>&1
if errorlevel 2 (
  echo [WARN] Production mode: could not verify ASF process state; ASF startup is blocked.
  >> "%LOG%" echo [%date% %time%] Production mode: ASF state check failed; startup skipped.
  goto ASF_READY
) else if not errorlevel 1 (
  echo [INFO] Production mode: ASF is already running; leaving it untouched.
  >> "%LOG%" echo [%date% %time%] Production mode: ASF already running; launch skipped.
  goto ASF_READY
)

REM Delayed expansion prevents parentheses in paths such as "ASF-win-x64 (1)" breaking CMD blocks.
set "ASF_EXE="
set "CACHE=%~dp0.asf_path.txt"
if defined CARD_BOT_ASF_DIR if exist "%CARD_BOT_ASF_DIR%\ArchiSteamFarm.exe" set "ASF_EXE=%CARD_BOT_ASF_DIR%\ArchiSteamFarm.exe"
if not defined ASF_EXE if exist "%CACHE%" set /p ASF_EXE=<"%CACHE%"
if defined ASF_EXE if not exist "!ASF_EXE!" set "ASF_EXE="

if not defined ASF_EXE (
  echo Searching for ArchiSteamFarm.exe...
  >> "%LOG%" echo [%date% %time%] Searching for ASF with PowerShell.
  powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='SilentlyContinue'; $roots=@([Environment]::GetFolderPath('Desktop'),(Join-Path $env:USERPROFILE 'Downloads'),$env:OneDrive,'C:\CardBot',(Get-Location).Path); $roots=$roots|Where-Object{$_ -and (Test-Path -LiteralPath $_)}|Select-Object -Unique; foreach($root in $roots){$hit=Get-ChildItem -LiteralPath $root -Filter 'ArchiSteamFarm.exe' -File -Recurse -ErrorAction SilentlyContinue|Select-Object -First 1; if($hit){[IO.File]::WriteAllText((Join-Path $env:TEMP 'cardbot_asf_path.txt'),$hit.FullName,[Text.Encoding]::ASCII); exit 0}}; [IO.File]::WriteAllText((Join-Path $env:TEMP 'cardbot_asf_path.txt'),'',[Text.Encoding]::ASCII); exit 1"
  if exist "%TEMP%\cardbot_asf_path.txt" set /p ASF_EXE=<"%TEMP%\cardbot_asf_path.txt"
  del "%TEMP%\cardbot_asf_path.txt" >nul 2>&1
)

if not defined ASF_EXE if not defined CARD_BOT_NONINTERACTIVE (
  echo ASF was not found automatically.
  echo Select ArchiSteamFarm.exe, or cancel to continue without ASF.
  powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Add-Type -AssemblyName System.Windows.Forms; $d=New-Object System.Windows.Forms.OpenFileDialog; $d.Title='Select ArchiSteamFarm.exe (Cancel to continue without ASF)'; $d.Filter='ArchiSteamFarm.exe|ArchiSteamFarm.exe|Executable files (*.exe)|*.exe'; $p=''; if($d.ShowDialog() -eq 'OK'){$p=$d.FileName}; [IO.File]::WriteAllText((Join-Path $env:TEMP 'cardbot_asf_path.txt'),$p,[Text.Encoding]::ASCII)"
  if exist "%TEMP%\cardbot_asf_path.txt" set /p ASF_EXE=<"%TEMP%\cardbot_asf_path.txt"
  del "%TEMP%\cardbot_asf_path.txt" >nul 2>&1
) else if not defined ASF_EXE (
  >> "%LOG%" echo [%date% %time%] Non-interactive startup: skipping ASF file picker.
)

if defined ASF_EXE if exist "!ASF_EXE!" (
  echo [INFO] ASF found: "!ASF_EXE!"
  >> "%LOG%" echo [%date% %time%] ASF found: "!ASF_EXE!"
  set "CARD_BOT_ASF_LAUNCH_PATH=!ASF_EXE!"
  powershell.exe -NoProfile -NonInteractive -Command "$mutex = New-Object System.Threading.Mutex($false, 'Global\CardBotASFStart'); $held = $false; try { if ([Environment]::GetEnvironmentVariable('CARD_BOT_MODE', 'Process') -cne 'production') { exit 4 }; try { $held = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $held = $true }; if (-not $held) { exit 3 }; try { $running = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object { $_.Name -eq 'ArchiSteamFarm.exe' }) } catch { exit 2 }; if ($running.Count -gt 0) { exit 1 }; $path = [Environment]::GetEnvironmentVariable('CARD_BOT_ASF_LAUNCH_PATH', 'Process'); if ([string]::IsNullOrWhiteSpace($path)) { exit 2 }; try { Start-Process -FilePath $path -WorkingDirectory (Split-Path -Parent $path) -ErrorAction Stop | Out-Null } catch { exit 2 }; exit 0 } finally { if ($held) { $mutex.ReleaseMutex() }; $mutex.Dispose() }" >nul 2>&1
  set "ASF_START_RESULT=!ERRORLEVEL!"
  set "CARD_BOT_ASF_LAUNCH_PATH="
  if "!ASF_START_RESULT!"=="0" (
    >"!CACHE!" echo !ASF_EXE!
    echo [INFO] ASF started in production mode.
    >> "%LOG%" echo [%date% %time%] ASF started in production mode.
    timeout /t 2 /nobreak >nul
  ) else if "!ASF_START_RESULT!"=="1" (
    echo [INFO] ASF became active; leaving the existing process untouched.
    >> "%LOG%" echo [%date% %time%] ASF became active before launch; skipped.
  ) else if "!ASF_START_RESULT!"=="3" (
    echo [WARN] Another launcher is checking ASF; no second process was started.
    >> "%LOG%" echo [%date% %time%] ASF launch mutex unavailable; launch skipped.
  ) else (
    echo [WARN] ASF process state or launch could not be verified; startup is blocked.
    >> "%LOG%" echo [%date% %time%] ASF process check/launch failed; launch skipped.
  )
) else (
  echo [WARN] ASF not found/selected. Continuing without ASF.
  >> "%LOG%" echo [%date% %time%] ASF not found/selected; bot-only startup.
)

:ASF_READY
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
