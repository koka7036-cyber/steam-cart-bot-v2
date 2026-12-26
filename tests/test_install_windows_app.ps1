$ErrorActionPreference = 'Stop'

$repositoryRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$testRoot = Join-Path $env:TEMP ("steam-cart-install-test-$([guid]::NewGuid().ToString('N'))")
$originalLocalAppData = $env:LOCALAPPDATA
$testLocalAppData = Join-Path $testRoot 'local-app-data'
$sourceDirectory = Join-Path $testRoot 'project\dist\windows\SteamCartManager'
$scriptDirectory = Join-Path $testRoot 'project\scripts'
$oldInstallation = Join-Path $testLocalAppData 'Programs\SteamCartManager'
$newExecutableContent = 'test-install-new-executable'
$oldExecutableContent = 'test-install-old-executable'

try {
    New-Item -ItemType Directory -Path $sourceDirectory, $scriptDirectory, $oldInstallation -Force | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $sourceDirectory 'assets') -Force | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $sourceDirectory 'SteamCartManager.exe'), $newExecutableContent)
    [System.IO.File]::WriteAllText((Join-Path $oldInstallation 'SteamCartManager.exe'), $oldExecutableContent)
    [System.IO.File]::WriteAllText((Join-Path $oldInstallation 'previous-version.txt'), 'rollback copy')

    $backupDirectory = Join-Path $testRoot 'project\var\desktop-app-backups'
    $olderBackups = @(
        'SteamCartManager.backup-20261201-010101-11111111',
        'SteamCartManager.backup-20261202-010101-22222222',
        'SteamCartManager.backup-20261203-010101-33333333',
        'SteamCartManager.backup-20261204-010101-44444444'
    )
    foreach ($name in $olderBackups) {
        $path = Join-Path $backupDirectory $name
        New-Item -ItemType Directory -Path $path -Force | Out-Null
        [System.IO.File]::WriteAllText((Join-Path $path 'SteamCartManager.exe'), $name)
    }
    $foreignBackup = Join-Path $backupDirectory 'другие-данные'
    New-Item -ItemType Directory -Path $foreignBackup -Force | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $foreignBackup 'keep.txt'), 'не удалять')

    Copy-Item -LiteralPath (Join-Path $repositoryRoot 'scripts\install_windows_app.ps1') -Destination $scriptDirectory
    Copy-Item -LiteralPath (Join-Path $repositoryRoot 'scripts\windows_install_journal.ps1') -Destination $scriptDirectory
    @'
param([string]$ProgramPath, [switch]$IncludePlayerokSdk, [switch]$VerifyDesktopStartup, [string]$ProjectRoot)
if ($VerifyDesktopStartup -and (Test-Path -LiteralPath (Join-Path $ProjectRoot 'web_dashboard.py')) -and
    -not (Test-Path -LiteralPath (Join-Path $ProjectRoot 'var\windows-install-journal.json'))) {
    throw 'Во время проверки окна отсутствует журнал выбранного проекта.'
}
if ([System.IO.File]::ReadAllText($ProgramPath) -eq 'test-install-failed-health') {
    throw 'synthetic health failure'
}
if ($VerifyDesktopStartup -and [System.IO.File]::ReadAllText($ProgramPath) -eq 'test-install-failed-window') {
    if (-not $ProjectRoot) { throw 'missing project root' }
    throw 'synthetic desktop startup failure'
}
'@ | Set-Content -LiteralPath (Join-Path $scriptDirectory 'check_windows_app.ps1') -Encoding utf8
    @'
param([string]$ProjectRoot, [string]$ProgramPath, [string]$DataDirectory)
$shortcutDirectory = Join-Path $ProjectRoot 'var\desktop-shortcuts'
New-Item -ItemType Directory -Path $shortcutDirectory -Force | Out-Null
Set-Content -LiteralPath (Join-Path $shortcutDirectory 'Steam Cart Manager - Demo.lnk') -Value $ProgramPath
Set-Content -LiteralPath (Join-Path $shortcutDirectory 'Steam Cart Manager - Local Data.lnk') -Value $DataDirectory
'@ | Set-Content -LiteralPath (Join-Path $scriptDirectory 'create_windows_shortcuts.ps1') -Encoding utf8

    $env:LOCALAPPDATA = $testLocalAppData
    $installerLog = Join-Path $testRoot 'installer-output.log'
    $installerErrors = Join-Path $testRoot 'installer-errors.log'
    $installerProcess = Start-Process `
        -FilePath (Get-Process -Id $PID).Path `
        -ArgumentList @('-NoLogo', '-NoProfile', '-File', (Join-Path $scriptDirectory 'install_windows_app.ps1')) `
        -PassThru `
        -Wait `
        -WindowStyle Hidden `
        -RedirectStandardOutput $installerLog `
        -RedirectStandardError $installerErrors
    if ($installerProcess.ExitCode -ne 0) {
        $errorText = if (Test-Path -LiteralPath $installerErrors) { Get-Content -LiteralPath $installerErrors -Raw } else { '' }
        throw "Установка в изолированной тестовой папке завершилась с кодом $($installerProcess.ExitCode): $errorText"
    }
    Get-Content -LiteralPath $installerLog

    $installedExecutable = Join-Path $testLocalAppData 'Programs\SteamCartManager\SteamCartManager.exe'
    $notes = Join-Path $backupDirectory 'README.md'
    if (-not (Test-Path -LiteralPath $notes -PathType Leaf) -or
        [IO.File]::ReadAllText($notes) -notmatch 'var/desktop-app-backups') {
        throw 'Отсутствует описание папки отката.'
    }
    [IO.File]::WriteAllText($notes, 'Сохранить локальные заметки')
    if ([System.IO.File]::ReadAllText($installedExecutable) -ne $newExecutableContent) {
        throw 'Новая сборка не установлена в каталог пользователя.'
    }

    $backups = @(Get-ChildItem -LiteralPath $backupDirectory -Directory -ErrorAction Stop | Where-Object { $_.Name -match '^SteamCartManager\.backup-\d{8}-\d{6}-[0-9a-f]{8}$' })
    if ($backups.Count -ne 3) {
        throw "Ожидались три последние резервные копии в папке проекта, найдено: $($backups.Count)."
    }
    $newBackup = @($backups | Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'previous-version.txt') })
    if ($newBackup.Count -ne 1 -or [System.IO.File]::ReadAllText((Join-Path $newBackup[0].FullName 'previous-version.txt')) -ne 'rollback copy') {
        throw 'Резервная копия не содержит прежнюю установленную версию.'
    }
    if ([System.IO.File]::ReadAllText((Join-Path $newBackup[0].FullName 'SteamCartManager.exe')) -ne $oldExecutableContent) {
        throw 'Исполняемый файл резервной копии не совпадает с прежней версией.'
    }
    if (-not (Test-Path -LiteralPath (Join-Path $foreignBackup 'keep.txt'))) {
        throw 'Посторонний каталог в папке резервных копий был затронут.'
    }
    foreach ($name in $olderBackups[0..1]) {
        if (Test-Path -LiteralPath (Join-Path $backupDirectory $name)) {
            throw "Старая резервная сборка не удалена: $name"
        }
    }

    $shortcuts = @(Get-ChildItem -LiteralPath (Join-Path $testRoot 'project\var\desktop-shortcuts') -Filter '*.lnk')
    if ($shortcuts.Count -ne 2) {
        throw "Ожидались два ярлыка внутри проекта, найдено: $($shortcuts.Count)."
    }
    Write-Host 'PASS: новая версия установлена, предыдущая сохранена в var\desktop-app-backups.'

    $preservedInstall = Start-Process `
        -FilePath (Get-Process -Id $PID).Path `
        -ArgumentList @('-NoLogo', '-NoProfile', '-File', (Join-Path $scriptDirectory 'install_windows_app.ps1'), '-PreserveBackups') `
        -PassThru -Wait -WindowStyle Hidden `
        -RedirectStandardOutput $installerLog -RedirectStandardError $installerErrors
    $preservedBackups = @(Get-ChildItem -LiteralPath $backupDirectory -Directory | Where-Object { $_.Name -match '^SteamCartManager\.backup-\d{8}-\d{6}-[0-9a-f]{8}$' })
    if ($preservedInstall.ExitCode -ne 0 -or $preservedBackups.Count -ne 4) {
        throw 'Режим сохранения всех резервных копий не сработал.'
    }
    if ([IO.File]::ReadAllText($notes) -ne 'Сохранить локальные заметки') {
        throw 'Установщик перезаписал описание папки отката.'
    }
    Write-Host 'PASS: режим сохранения не удаляет старые резервные копии.'

    # Сборка находится в отдельном дереве, а ярлыки и откат принадлежат выбранному проекту.
    $selected = Join-Path $testRoot 'основной проект'
    $installer = Join-Path $scriptDirectory 'install_windows_app.ps1'
    New-Item -ItemType Directory -Path $selected | Out-Null
    Push-Location
    try {
        $rejectedRoot = $false
        try { & $installer -ProjectRoot $selected -PreserveBackups }
        catch { $rejectedRoot = $true }
        if (-not $rejectedRoot -or (Test-Path -LiteralPath (Join-Path $selected 'var'))) {
            throw 'В посторонней папке установка должна остановиться до записи файлов.'
        }
        [IO.File]::WriteAllText((Join-Path $selected 'web_dashboard.py'), '# проект')
        & $installer -ProjectRoot $selected -PreserveBackups -VerifyDesktopStartup
    }
    finally { Pop-Location }
    $selectedCopies = @(Get-ChildItem -LiteralPath (Join-Path $selected 'var\desktop-app-backups') -Directory)
    $sourceCopies = @(Get-ChildItem -LiteralPath $backupDirectory -Directory -Filter 'SteamCartManager.backup-*')
    if ($selectedCopies.Count -ne 1 -or $sourceCopies.Count -ne $preservedBackups.Count -or
        -not (Test-Path -LiteralPath (Join-Path $selected 'var\desktop-shortcuts\Steam Cart Manager - Demo.lnk')) -or
        (Test-Path -LiteralPath (Join-Path $selected 'var\windows-install-journal.json'))) {
        throw 'Ярлыки и копия для отката должны оставаться в выбранном проекте.'
    }
    Write-Host 'PASS: файлы установки из другого дерева находятся в выбранном проекте.'

    $failedExecutableContent = 'test-install-failed-executable'
    [System.IO.File]::WriteAllText((Join-Path $sourceDirectory 'SteamCartManager.exe'), $failedExecutableContent)
    Set-Content -LiteralPath (Join-Path $scriptDirectory 'create_windows_shortcuts.ps1') -Value "throw 'synthetic shortcut failure'" -Encoding utf8
    $rejectedInstall = Start-Process `
        -FilePath (Get-Process -Id $PID).Path `
        -ArgumentList @('-NoLogo', '-NoProfile', '-File', (Join-Path $scriptDirectory 'install_windows_app.ps1')) `
        -PassThru -Wait -WindowStyle Hidden `
        -RedirectStandardOutput $installerLog -RedirectStandardError $installerErrors
    if ($rejectedInstall.ExitCode -eq 0) {
        throw 'Ожидался ненулевой код при сбое создания ярлыков.'
    }
    if ([System.IO.File]::ReadAllText($installedExecutable) -ne $newExecutableContent) {
        throw 'Сбой создания ярлыков оставил неудачную версию установленной.'
    }
    $failedCopies = @(Get-ChildItem -LiteralPath $backupDirectory -Directory -Filter 'SteamCartManager.failed-*')
    if ($failedCopies.Count -ne 1 -or [System.IO.File]::ReadAllText((Join-Path $failedCopies[0].FullName 'SteamCartManager.exe')) -ne $failedExecutableContent) {
        throw 'Неудачная сборка не сохранена отдельно для диагностики.'
    }
    Write-Host 'PASS: после ошибки создания ярлыков восстановлена предыдущая установка.'

    [System.IO.File]::WriteAllText((Join-Path $sourceDirectory 'SteamCartManager.exe'), 'test-install-failed-health')
    $healthFailure = Start-Process `
        -FilePath (Get-Process -Id $PID).Path `
        -ArgumentList @('-NoLogo', '-NoProfile', '-File', (Join-Path $scriptDirectory 'install_windows_app.ps1'), '-PreserveBackups') `
        -PassThru -Wait -WindowStyle Hidden `
        -RedirectStandardOutput $installerLog -RedirectStandardError $installerErrors
    $healthError = if (Test-Path -LiteralPath $installerErrors) { Get-Content -LiteralPath $installerErrors -Raw } else { '' }
    if ($healthFailure.ExitCode -eq 0 -or $healthError -notmatch 'synthetic health failure' -or
        [System.IO.File]::ReadAllText($installedExecutable) -ne $newExecutableContent) {
        throw 'После ошибки проверки запуска предыдущая установка не восстановлена.'
    }
    $failedCopies = @(Get-ChildItem -LiteralPath $backupDirectory -Directory -Filter 'SteamCartManager.failed-*')
    if ($failedCopies.Count -ne 2) { throw 'Неудачная сборка не сохранена для диагностики.' }
    Write-Host 'PASS: после ошибки проверки запуска восстановлена предыдущая установка.'

    [System.IO.File]::WriteAllText((Join-Path $sourceDirectory 'SteamCartManager.exe'), 'test-install-failed-window')
    $windowFailure = Start-Process `
        -FilePath (Get-Process -Id $PID).Path `
        -ArgumentList @('-NoLogo', '-NoProfile', '-File', (Join-Path $scriptDirectory 'install_windows_app.ps1'), '-PreserveBackups', '-VerifyDesktopStartup') `
        -PassThru -Wait -WindowStyle Hidden `
        -RedirectStandardOutput $installerLog -RedirectStandardError $installerErrors
    $windowError = if (Test-Path -LiteralPath $installerErrors) { Get-Content -LiteralPath $installerErrors -Raw } else { '' }
    if ($windowFailure.ExitCode -eq 0 -or $windowError -notmatch 'synthetic desktop startup failure' -or
        [System.IO.File]::ReadAllText($installedExecutable) -ne $newExecutableContent) {
        throw 'После ошибки открытия окна предыдущая установка не восстановлена.'
    }
    Write-Host 'PASS: ошибка открытия окна приводит к откату установки.'

    . (Join-Path $scriptDirectory 'windows_install_journal.ps1')
    $staging = Join-Path $testLocalAppData 'Programs\.SteamCartManager-new'
    New-Item -ItemType Directory -Path $staging | Out-Null
    [IO.File]::WriteAllText((Join-Path $staging 'SteamCartManager.exe'), 'interrupted-new-version')
    $interruptedBackup = Join-Path $backupDirectory 'SteamCartManager.backup-20261216-120000-abcdef12'
    Initialize-WindowsInstallJournal -ProjectRoot (Join-Path $testRoot 'project') -TargetPath $oldInstallation -BackupPath $interruptedBackup -StagingPath $staging
    Backup-WindowsInstallJournal -ProjectRoot (Join-Path $testRoot 'project') -TargetPath $oldInstallation
    [IO.Directory]::Move($staging, $oldInstallation)
    $blocked = $false
    Push-Location
    try { & $installer -ProjectRoot $selected -RecoverOnly }
    catch { $blocked = $_.Exception.Message -like '*незавершённую установку*' }
    finally { Pop-Location }
    if (-not $blocked -or [IO.File]::ReadAllText($installedExecutable) -ne 'interrupted-new-version') {
        throw 'Смена проекта при незавершённой установке должна блокироваться.'
    }
    $recovery = Start-Process -FilePath (Get-Process -Id $PID).Path -ArgumentList @('-NoLogo', '-NoProfile', '-File', (Join-Path $scriptDirectory 'install_windows_app.ps1'), '-RecoverOnly') -PassThru -Wait -WindowStyle Hidden -RedirectStandardOutput $installerLog -RedirectStandardError $installerErrors
    if ($recovery.ExitCode -ne 0 -or [IO.File]::ReadAllText($installedExecutable) -ne $newExecutableContent -or
        (Test-Path -LiteralPath (Join-Path $testRoot 'project/var/windows-install-journal.json'))) {
        throw 'Установщик не восстановил прерванную замену.'
    }
    Write-Host 'PASS: прерванная замена восстановлена через установщик.'
}
finally {
    $env:LOCALAPPDATA = $originalLocalAppData
    $tempPrefix = [System.IO.Path]::GetFullPath($env:TEMP).TrimEnd('\') + '\steam-cart-install-test-'
    $resolvedTestRoot = [System.IO.Path]::GetFullPath($testRoot)
    if (-not $resolvedTestRoot.StartsWith($tempPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'Проверочная папка выходит за пределы временного каталога; автоматическая очистка отменена.'
    }
    if (Test-Path -LiteralPath $resolvedTestRoot) {
        Remove-Item -LiteralPath $resolvedTestRoot -Recurse -Force
    }
}
