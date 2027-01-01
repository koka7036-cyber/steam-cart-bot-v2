<#
Проверка установленного EXE в новых синтетических каталогах TEMP.
Рабочая установка и ярлыки пользователя не используются. Требуется Playwright.
#>
param(
    [Parameter(Mandatory)][string]$InstallerPath,
    [string]$PreviousInstallerPath,
    [string]$ExpectedInstallerSha256,
    [string]$ExpectedExeSha256,
    [string]$PythonPath = 'python',
    [string]$ReportPath,
    [switch]$KeepProfile
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Проверка требует Windows.' }
. (Join-Path $PSScriptRoot 'windows_test_identity.ps1')
$installer = (Resolve-Path -LiteralPath $InstallerPath).Path
$previous = if ($PreviousInstallerPath) { (Resolve-Path -LiteralPath $PreviousInstallerPath).Path } else { $installer }
$python = (Get-Command $PythonPath -ErrorAction Stop).Source
$installerHash = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash
$previousHash = (Get-FileHash -LiteralPath $previous -Algorithm SHA256).Hash
if ($ExpectedInstallerSha256 -and $installerHash -ne $ExpectedInstallerSha256) { throw 'SHA256 установщика не совпал.' }
if ($ExpectedExeSha256 -and $ExpectedExeSha256 -notmatch '^[0-9a-fA-F]{64}$') { throw 'Некорректный SHA256 EXE.' }
$temp = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\', '/')
$profile = Join-Path $temp ('scb3-install-check-' + [guid]::NewGuid().ToString('N'))
$native = Join-Path $temp ('scm-native-check-' + [guid]::NewGuid().ToString('N'))
$marker = 'steam-cart-installer-test-v1'
$steps = [System.Collections.Generic.List[object]]::new()
$report = [ordered]@{ installer_sha256 = $installerHash; previous_installer_sha256 = $previousHash
    distinct_previous_installer = ($installerHash -ne $previousHash); exe_sha256 = $null
    previous_exe_sha256 = $null; distinct_previous_exe = $false; rollback_verified = $false
    failure_reason = $null; steps = $steps; success = $false }
$currentStep = 'подготовка'

function Invoke-CheckProcess([string]$File, [string[]]$Arguments, [int]$Timeout = 300000) {
    # Кавычки необходимы для путей с пробелами. Символ кавычки недопустим в путях Windows.
    foreach ($arg in $Arguments) { if ($arg.Contains('"')) { throw 'Недопустимый аргумент.' } }
    $line = ($Arguments | ForEach-Object { '"' + $_ + '"' }) -join ' '
    $p = Start-Process -FilePath $File -ArgumentList $line -PassThru -WindowStyle Hidden
    try {
        if (-not $p.WaitForExit($Timeout)) {
            $p.Kill()
            $null = $p.WaitForExit(5000)
            throw 'Проверка не завершилась вовремя.'
        }
        $p.Refresh()
        if ($p.ExitCode -ne 0) { throw "Проверка завершилась с кодом $($p.ExitCode)." }
    } finally { $p.Dispose() }
}

function Assert-OwnedTemp([string]$Path, [string]$Pattern, [string]$Marker, [string]$Value) {
    $full = [IO.Path]::GetFullPath($Path)
    if ([IO.Path]::GetDirectoryName($full) -ne $temp -or [IO.Path]::GetFileName($full) -notmatch $Pattern) {
        throw 'Недопустимый временный путь.'
    }
    $item = Get-Item -LiteralPath $full -Force
    $mark = Join-Path $full $Marker
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ((Get-Item -LiteralPath $mark -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        [IO.File]::ReadAllText($mark) -ne $Value) { throw 'Маркер временного профиля не подтверждён.' }
    $links = @(Get-ChildItem -LiteralPath $full -Force -Recurse -ErrorAction Stop |
        Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint } | Select-Object -First 1)
    if ($links.Count) { throw 'Временный профиль содержит ссылку.' }
}

try {
    New-Item -ItemType Directory -Path $profile, $native | Out-Null
    [IO.File]::WriteAllText((Join-Path $profile '.steam-cart-installer-test'), $marker)
    [IO.File]::WriteAllText((Join-Path $native '.synthetic-check'), 'scm-native-check-v1')
    $currentStep = 'чистая установка'
    Invoke-CheckProcess $previous @('--verify-install', $profile)
    $steps.Add(@{ name = $currentStep; status = 'passed' })
    $exe = Join-Path $profile 'Programs\SteamCartManager3\SteamCartManager.exe'
    $oldHash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
    $report.previous_exe_sha256 = $oldHash
    $sentinel = Join-Path $profile 'synthetic-profile.txt'
    [IO.File]::WriteAllText($sentinel, 'synthetic-only')
    $currentStep = 'обновление'
    Invoke-CheckProcess $installer @('--verify-update', $profile)
    $exeHash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
    $report.exe_sha256 = $exeHash
    if ($ExpectedExeSha256 -and $exeHash -ne $ExpectedExeSha256) { throw 'SHA256 EXE не совпал.' }
    try {
        $report.distinct_previous_exe = Test-DistinctInstalledVersion $installerHash $previousHash $exeHash $oldHash
    } catch {
        $report.failure_reason = 'Разные установщики содержат одинаковый EXE. Обновление версии не подтверждено.'
        throw
    }
    if ([IO.File]::ReadAllText($sentinel) -ne 'synthetic-only') { throw 'Профиль изменился.' }
    $steps.Add(@{ name = $currentStep; status = 'passed' })
    $currentStep = 'проверки установленного EXE'
    & (Join-Path $PSScriptRoot 'check_windows_app.ps1') -ProgramPath $exe -IncludePlayerokSdk
    $steps.Add(@{ name = $currentStep; status = 'passed' })
    $currentStep = 'браузер установленного EXE'
    Invoke-CheckProcess $python @((Join-Path $PSScriptRoot 'check_installed_seller_browser.py'), '--exe', $exe) 300000
    $steps.Add(@{ name = $currentStep; status = 'passed' })
    $currentStep = 'скрытый нативный WebView'
    Invoke-CheckProcess $exe @('--seller-native-check', $native) 90000
    $steps.Add(@{ name = $currentStep; status = 'passed' })
    $currentStep = 'откат'
    Invoke-CheckProcess $installer @('--verify-rollback', $profile)
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $oldHash -or
        [IO.File]::ReadAllText($sentinel) -ne 'synthetic-only') { throw 'Откат не подтверждён.' }
    $report.rollback_verified = $report.distinct_previous_exe
    $steps.Add(@{ name = $currentStep; status = $(if ($report.rollback_verified) { 'passed' } else { 'smoke' }) })
    $report.success = $true
} catch {
    $steps.Add(@{ name = $currentStep; status = 'failed'; error_type = $_.Exception.GetType().Name })
    throw "Проверка Windows не пройдена: $currentStep."
} finally {
    if ($ReportPath) {
        $report | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $ReportPath -Encoding UTF8
    }
    if (-not $KeepProfile) {
        foreach ($entry in @(@($profile, '^scb3-install-check-[0-9a-f]{32}$', '.steam-cart-installer-test', $marker),
                             @($native, '^scm-native-check-[0-9a-f]{32}$', '.synthetic-check', 'scm-native-check-v1'))) {
            if (Test-Path -LiteralPath $entry[0]) {
                try {
                    Assert-OwnedTemp $entry[0] $entry[1] $entry[2] $entry[3]
                    Remove-Item -LiteralPath $entry[0] -Recurse -Force -ErrorAction Stop
                } catch { Write-Warning "Тестовый каталог сохранён из соображений безопасности: $($entry[0])" }
            }
        }
    }
}
