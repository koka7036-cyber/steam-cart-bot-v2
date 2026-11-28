$ErrorActionPreference = 'Stop'

# Installs per-user startup and heartbeat watchdog tasks.
$botRoot = $PSScriptRoot
$startFile = Join-Path $botRoot 'start.bat'
$watchdogFile = Join-Path $botRoot 'watchdog_runner.py'
$taskName = 'CardBot - AutoStart'
$watchdogTaskName = 'CardBot - Watchdog'

if (-not (Test-Path -LiteralPath $startFile -PathType Leaf)) {
    throw "Не найден $startFile."
}
if (-not (Test-Path -LiteralPath $watchdogFile -PathType Leaf)) {
    throw "Не найден $watchdogFile."
}

$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Limited
$action = New-ScheduledTaskAction -Execute (Join-Path $env:WINDIR 'System32\cmd.exe') -Argument ('/d /c set CARD_BOT_NONINTERACTIVE=1&& call "' + $startFile + '"') -WorkingDirectory $botRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Starts the Steam card Telegram bot after this user signs in.' -Force | Out-Null

$python = (Get-Command py -ErrorAction Stop).Source
$watchdogAction = New-ScheduledTaskAction -Execute $python -Argument ('-3 "' + $watchdogFile + '" --restart --notify') -WorkingDirectory $botRoot
$watchdogTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$watchdogSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::FromMinutes(1))
Register-ScheduledTask -TaskName $watchdogTaskName -Action $watchdogAction -Trigger $watchdogTrigger -Settings $watchdogSettings -Principal $principal -Description 'Checks Steam Cart Bot heartbeat and performs bounded fail-closed restarts.' -Force | Out-Null

Write-Host "Автозапуск настроен: $taskName"
Write-Host "Watchdog настроен: $watchdogTaskName (проверка раз в минуту)"
Write-Host "Задача запускает $startFile при входе в Windows; watchdog перезапускает только устаревший heartbeat."
