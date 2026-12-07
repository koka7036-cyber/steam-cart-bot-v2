[CmdletBinding()]
param(
    [switch]$Enable
)

$ErrorActionPreference = 'Stop'

# By default, keep the bot and watchdog off. Use -Enable only after an explicit decision.
$botRoot = $PSScriptRoot
$startFile = Join-Path $botRoot 'start.bat'
$watchdogFile = Join-Path $botRoot 'watchdog_runner.py'
$taskName = 'CardBot - AutoStart'
$watchdogTaskName = 'CardBot - Watchdog'

function Remove-LegacyAutostartValue {
    $runPath = 'Software\Microsoft\Windows\CurrentVersion\Run'
    $runKey = $null
    try {
        $runKey = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($runPath, $true)
        if ($null -ne $runKey) {
            $runKey.DeleteValue('CardBotFarmAutostart', $false)
        }
    } finally {
        if ($null -ne $runKey) { $runKey.Dispose() }
    }
}

if (-not $Enable) {
    $disableFailures = @()

    foreach ($name in @($taskName, $watchdogTaskName)) {
        try {
            $existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
            if ($null -ne $existing -and $existing.State -ne 'Disabled') {
                Disable-ScheduledTask -TaskName $name -ErrorAction Stop | Out-Null
            }
        } catch {
            $disableFailures += "${name}: $($_.Exception.Message)"
        }
    }

    try {
        Remove-LegacyAutostartValue
    } catch {
        $disableFailures += "CardBotFarmAutostart: $($_.Exception.Message)"
    }

    if ($disableFailures.Count -gt 0) {
        throw ('Не удалось полностью отключить автозапуск: ' + ($disableFailures -join '; '))
    }

    Write-Host 'Автозапуск бота и Watchdog выключены. Уже запущенные вручную процессы не остановлены.'
    Write-Host 'Для явного включения выполните: .\install_autostart.ps1 -Enable'
    return
}

if (-not (Test-Path -LiteralPath $startFile -PathType Leaf)) {
    throw "Не найден $startFile."
}
if (-not (Test-Path -LiteralPath $watchdogFile -PathType Leaf)) {
    throw "Не найден $watchdogFile."
}

$python = (Get-Command py -ErrorAction Stop).Source
Remove-LegacyAutostartValue

$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Limited
$action = New-ScheduledTaskAction -Execute (Join-Path $env:WINDIR 'System32\cmd.exe') -Argument ('/d /c set CARD_BOT_NONINTERACTIVE=1&& call "' + $startFile + '"') -WorkingDirectory $botRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Starts the Steam card Telegram bot after this user signs in.' -Force | Out-Null

$watchdogAction = New-ScheduledTaskAction -Execute $python -Argument ('-3 "' + $watchdogFile + '" --restart --notify') -WorkingDirectory $botRoot
$watchdogTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$watchdogSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::FromMinutes(1))
Register-ScheduledTask -TaskName $watchdogTaskName -Action $watchdogAction -Trigger $watchdogTrigger -Settings $watchdogSettings -Principal $principal -Description 'Checks Steam Cart Bot heartbeat and performs bounded fail-closed restarts.' -Force | Out-Null

Write-Host "Автозапуск включён: $taskName"
Write-Host "Watchdog включён: $watchdogTaskName (проверка раз в минуту)"
Write-Host "Чтобы выключить обе задачи, запустите .\install_autostart.ps1 без параметров."
