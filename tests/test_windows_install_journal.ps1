$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../scripts/windows_install_journal.ps1')
$oldLocal = $env:LOCALAPPDATA
$base = Join-Path ([IO.Path]::GetTempPath()) ('scm-journal-test-' + [guid]::NewGuid().ToString('N'))
try {
    $env:LOCALAPPDATA = Join-Path $base 'local'
    $project = Join-Path $base 'project'
    $target = Join-Path $env:LOCALAPPDATA 'Programs/SteamCartManager'
    $staging = Join-Path $env:LOCALAPPDATA 'Programs/.SteamCartManager-new'
    $backups = Join-Path $project 'var/desktop-app-backups'
    $backup = Join-Path $backups 'SteamCartManager.backup-20261216-120000-1234abcd'
    foreach ($dir in @($project, $target, $staging, $backups)) { [IO.Directory]::CreateDirectory($dir) | Out-Null }
    [IO.File]::WriteAllText((Join-Path $target 'SteamCartManager.exe'), 'same-exe')
    [IO.File]::WriteAllText((Join-Path $target 'resource.txt'), 'old')
    [IO.File]::WriteAllText((Join-Path $staging 'SteamCartManager.exe'), 'same-exe')
    [IO.File]::WriteAllText((Join-Path $staging 'resource.txt'), 'new')
    function Assert-True($Value, $Message) { if (-not $Value) { throw $Message } }
    function Assert-Rejected([scriptblock]$Action) {
        $rejected = $false
        try { & $Action | Out-Null } catch { $rejected = $true }
        Assert-True $rejected 'Ожидался отказ.'
    }
    function New-TestStaging {
        [IO.Directory]::CreateDirectory($staging) | Out-Null
        [IO.File]::WriteAllText((Join-Path $staging 'SteamCartManager.exe'), 'same-exe')
        [IO.File]::WriteAllText((Join-Path $staging 'resource.txt'), 'new')
    }
    Assert-Rejected { Initialize-WindowsInstallJournal -ProjectRoot $project -TargetPath $base -BackupPath $backup -StagingPath $staging }
    Assert-Rejected { Initialize-WindowsInstallJournal -ProjectRoot $project -TargetPath $target -BackupPath (Join-Path $base 'evil') -StagingPath $staging }
    New-TestStaging
    Initialize-WindowsInstallJournal -ProjectRoot $project -TargetPath $target -BackupPath $backup -StagingPath $staging
    Assert-Rejected { Initialize-WindowsInstallJournal -ProjectRoot $project -TargetPath $target -BackupPath $backup -StagingPath $staging }
    Assert-True (Recover-WindowsInstallJournal -ProjectRoot $project -TargetPath $target) 'До rename журнал должен восстановиться.'
    Assert-True ((Get-Content -LiteralPath (Join-Path $target 'resource.txt') -Raw) -eq 'old') 'Исходная установка изменилась.'
    Assert-True (-not (Recover-WindowsInstallJournal -ProjectRoot $project -TargetPath $target)) 'Повторное восстановление должно быть пустым.'

    New-TestStaging
    Initialize-WindowsInstallJournal -ProjectRoot $project -TargetPath $target -BackupPath $backup -StagingPath $staging
    [IO.Directory]::Move($target, $backup)
    Assert-True (Recover-WindowsInstallJournal -ProjectRoot $project -TargetPath $target) 'Не восстановлена отсутствующая установка.'
    Assert-True ((Get-Content -LiteralPath (Join-Path $target 'resource.txt') -Raw) -eq 'old') 'Неверная копия.'
    Assert-True (Test-Path -LiteralPath $backup) 'Резервная копия потеряна.'
    # Новая транзакция использует отдельное имя резервной копии.
    $backup2 = Join-Path $backups 'SteamCartManager.backup-20261216-120001-1234abcd'
    New-TestStaging
    Initialize-WindowsInstallJournal -ProjectRoot $project -TargetPath $target -BackupPath $backup2 -StagingPath $staging
    [IO.Directory]::Move($target, $backup2)
    [IO.Directory]::Move($staging, $target)
    Assert-True (Recover-WindowsInstallJournal -ProjectRoot $project -TargetPath $target) 'Не восстановлена старая версия.'
    Assert-True ((Get-Content -LiteralPath (Join-Path $target 'resource.txt') -Raw) -eq 'old') 'Неверные ресурсы.'
    Assert-True (@(Get-ChildItem -LiteralPath $backups -Directory | Where-Object Name -Like 'SteamCartManager.failed-*').Count -ge 1) 'Не сохранена неудачная версия.'

    [IO.Directory]::CreateDirectory($staging) | Out-Null
    [IO.File]::WriteAllText((Join-Path $staging 'SteamCartManager.exe'), 'third-exe')
    [IO.File]::WriteAllText((Join-Path $staging 'resource.txt'), 'third')
    $backup3 = Join-Path $backups 'SteamCartManager.backup-20261216-120002-1234abcd'
    Initialize-WindowsInstallJournal -ProjectRoot $project -TargetPath $target -BackupPath $backup3 -StagingPath $staging
    # Частичная копия не должна вытеснять целый target.
    [IO.Directory]::CreateDirectory($backup3) | Out-Null
    [IO.File]::WriteAllText((Join-Path $backup3 'SteamCartManager.exe'), 'same-exe')
    Assert-True (Recover-WindowsInstallJournal -ProjectRoot $project -TargetPath $target) 'Не восстановлен целый target.'
    Assert-True (Test-Path -LiteralPath $backup3) 'Частичная копия удалена.'
    $backup4 = Join-Path $backups 'SteamCartManager.backup-20261216-120003-1234abcd'
    [IO.Directory]::CreateDirectory($staging) | Out-Null
    [IO.File]::WriteAllText((Join-Path $staging 'SteamCartManager.exe'), 'third-exe')
    [IO.File]::WriteAllText((Join-Path $staging 'resource.txt'), 'third')
    Initialize-WindowsInstallJournal -ProjectRoot $project -TargetPath $target -BackupPath $backup4 -StagingPath $staging
    Backup-WindowsInstallJournal -ProjectRoot $project -TargetPath $target
    Assert-True (-not (Test-Path -LiteralPath $target)) 'Target не перемещён.'
    [IO.Directory]::Move($staging, $target)
    Complete-WindowsInstallJournal -ProjectRoot $project
    Assert-True (-not (Recover-WindowsInstallJournal -ProjectRoot $project -TargetPath $target)) 'Журнал не завершён.'
    Assert-True ((Get-Content -LiteralPath (Join-Path $target 'resource.txt') -Raw) -eq 'third') 'Новая версия потеряна.'

    $link = Join-Path $project 'link'
    New-Item -ItemType Junction -Path $link -Target $base | Out-Null
    Assert-Rejected { Assert-InstallPlainPath (Join-Path $link 'project') }
    # Удаляем только созданную тестом junction без обхода содержимого.
    [IO.Directory]::Delete($link)
    Write-Host 'PASS: журнал установки, восстановление и проверка путей.'
} finally {
    $env:LOCALAPPDATA = $oldLocal
    $full = [IO.Path]::GetFullPath($base)
    $temp = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
    if ($full.StartsWith($temp, [StringComparison]::OrdinalIgnoreCase) -and
        [IO.Path]::GetFileName($full) -cmatch '^scm-journal-test-[0-9a-f]{32}$' -and (Test-Path -LiteralPath $full)) {
        Remove-Item -LiteralPath $full -Recurse -Force
    }
}
