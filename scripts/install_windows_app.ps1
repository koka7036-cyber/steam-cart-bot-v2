param(
    [switch]$PreserveBackups,
    [switch]$IncludePlayerokSdk,
    [string]$UpdateArchive,
    [string]$ExpectedSha256,
    [switch]$RequireSignedUpdate,
    [switch]$VerifyDesktopStartup,
    [switch]$RecoverOnly,
    [string]$ProjectRoot
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)

$root = (Get-Location).Path
. (Join-Path $PSScriptRoot 'windows_install_journal.ps1')
$userSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$installMutex = New-Object System.Threading.Mutex($false, "Local\SteamCartManagerInstall-$userSid")
$installLocked = $false
try {
    try { $installLocked = $installMutex.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $installLocked = $true }
    if (-not $installLocked) { throw 'Другая установка Steam Cart Manager уже выполняется.' }
if ([bool]$UpdateArchive -ne [bool]$ExpectedSha256) {
    throw 'Для пакета обновления нужны путь и доверенная контрольная сумма SHA-256.'
}
if ($RequireSignedUpdate -and -not $UpdateArchive) { throw 'Для проверки подписи нужен пакет обновления.' }
$programs = [System.IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'Programs'))
$target = [System.IO.Path]::GetFullPath((Join-Path $programs 'SteamCartManager'))
# Читаем сборку из дерева скрипта. Ярлыки, журнал и откат относятся к одному проекту.
if ($PSBoundParameters.ContainsKey('ProjectRoot')) {
    if ($ProjectRoot -notmatch '^[A-Za-z]:[\\/]') {
        throw 'Укажите абсолютный путь к локальному проекту Steam Cart Manager.'
    }
    $projectRoot = (Assert-InstallPlainPath $ProjectRoot).TrimEnd('\')
    if ($projectRoot.Length -le 3 -or -not (Test-Path -LiteralPath $projectRoot -PathType Container) -or
        -not (Test-Path -LiteralPath (Assert-InstallPlainPath (Join-Path $projectRoot 'web_dashboard.py')) -PathType Leaf)) {
        throw 'В выбранной папке не найден проект Steam Cart Manager.'
    }
    if ($projectRoot -ne $root -and (Test-Path -LiteralPath (Join-Path $root 'var\windows-install-journal.json'))) {
        throw 'Сначала восстановите незавершённую установку в папке сборки.'
    }
}
else { $projectRoot = $root }
$backupDirectory = [System.IO.Path]::GetFullPath((Join-Path $projectRoot 'var\desktop-app-backups'))
$programsPrefix = $programs.TrimEnd('\') + '\'
if (-not $target.StartsWith($programsPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw 'Путь установки выходит за пределы локального каталога программ пользователя.'
}
$projectPrefix = $projectRoot + '\'
if (-not $backupDirectory.StartsWith($projectPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw 'Папка резервных копий должна находиться внутри каталога проекта.'
}

if (-not (Test-Path -LiteralPath $programs -PathType Container)) {
    New-Item -ItemType Directory -Path $programs | Out-Null
}
$targetExe = Join-Path $target 'SteamCartManager.exe'
foreach ($running in @(Get-Process -Name SteamCartManager -ErrorAction SilentlyContinue)) {
    if (-not $running.Path -or [string]::Equals($running.Path, $targetExe, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'Закройте установленное окно Steam Cart Manager перед обновлением.'
    }
}
$recovered = Recover-WindowsInstallJournal -ProjectRoot $projectRoot -TargetPath $target
if ($recovered) { Write-Host 'Прерванная установка восстановлена из резервной копии.' }
if ($RecoverOnly) { return }
$buildDirectory = if ($IncludePlayerokSdk) { 'dist\windows-playerok' } else { 'dist\windows' }
$source = Join-Path $root "$buildDirectory\SteamCartManager"
if ($UpdateArchive) {
    if ($ExpectedSha256 -cnotmatch '^[0-9a-f]{64}$') { throw 'Ожидается SHA-256 в нижнем регистре.' }
    $archivePath = (Resolve-Path -LiteralPath $UpdateArchive -ErrorAction Stop).Path
    $stagingRoot = Assert-InstallPlainPath (Join-Path $projectRoot 'var\update-staging')
    $source = Join-Path $stagingRoot ([guid]::NewGuid().ToString('N'))
    $edition = if ($IncludePlayerokSdk) { 'playerok' } else { 'standard' }
    $signatureArguments = if ($RequireSignedUpdate) { @('--require-signature') } else { @() }
    & py -3.12 (Join-Path $PSScriptRoot 'windows_update_package.py') stage `
        --package $archivePath --sha256 $ExpectedSha256 --destination $source --edition $edition @signatureArguments
    if ($LASTEXITCODE -ne 0) { throw 'Пакет обновления не прошёл проверку.' }
}
$sourceExe = Join-Path $source 'SteamCartManager.exe'
if (-not (Test-Path -LiteralPath $sourceExe -PathType Leaf)) {
    throw 'Сначала соберите приложение командой .\scripts\build_windows_app.ps1.'
}

$staging = Join-Path $programs '.SteamCartManager-new'
if (Test-Path -LiteralPath $staging) {
    throw "Остался временный каталог установки $staging. Проверьте его перед повторной установкой."
}
Initialize-InstallProjectFolder $backupDirectory @'
# Резервные сборки Steam Cart Manager

В папке проекта `var/desktop-app-backups/` установщик хранит предыдущие версии программы для отката.
В каталогах `SteamCartManager.backup-*` находятся прежние сборки, в `SteamCartManager.failed-*` сохраняются неудачные установки для диагностики.
Порядок восстановления приведён в `docs/DEPLOYMENT.md`. Резервные копии данных магазина создаются отдельно.
'@
Copy-Item -LiteralPath $source -Destination $staging -Recurse

$backup = $null
$journalStarted = $false
$published = $false
try {
    if (Test-Path -LiteralPath $target) {
        $backup = Join-Path $backupDirectory "SteamCartManager.backup-$(Get-Date -Format 'yyyyMMdd-HHmmss')-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
        Initialize-WindowsInstallJournal -ProjectRoot $projectRoot -TargetPath $target -BackupPath $backup -StagingPath $staging
        $journalStarted = $true
        Backup-WindowsInstallJournal -ProjectRoot $projectRoot -TargetPath $target
    }
    Move-Item -LiteralPath $staging -Destination $target
    $published = $true
    $healthScript = Join-Path $PSScriptRoot 'check_windows_app.ps1'
    & $healthScript -ProgramPath $targetExe -IncludePlayerokSdk:$IncludePlayerokSdk `
        -VerifyDesktopStartup:($VerifyDesktopStartup -or $RequireSignedUpdate) -ProjectRoot $projectRoot
    $shortcutScript = Join-Path $PSScriptRoot 'create_windows_shortcuts.ps1'
    & $shortcutScript -ProjectRoot $projectRoot -ProgramPath (Join-Path $target 'SteamCartManager.exe') -DataDirectory 'C:\CardBot'
    if ($journalStarted) { Complete-WindowsInstallJournal -ProjectRoot $projectRoot }
}
catch {
    $failure = $_
    if ($journalStarted) {
        try { $null = Recover-WindowsInstallJournal -ProjectRoot $projectRoot -TargetPath $target }
        catch { Write-Warning "Автоматическое восстановление остановлено. Сохраните журнал и копии: $($_.Exception.Message)" }
    }
    elseif ($published) {
        $failed = Join-Path $backupDirectory "SteamCartManager.failed-$([guid]::NewGuid().ToString('N'))"
        Move-Item -LiteralPath $target -Destination $failed
        Write-Warning "Неудачная сборка перемещена в папку проекта: $failed"
    }
    throw $failure
}

# После успешной установки оставляем три последние копии для ручного отката.
# Удаляем только каталоги установщика без reparse points внутри папки проекта.
if (-not $PreserveBackups -and (Test-Path -LiteralPath $backupDirectory -PathType Container)) {
    $backupRoot = Get-Item -LiteralPath $backupDirectory -Force
    if ($backupRoot.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
        Write-Warning 'Папка резервных копий является ссылкой; автоматическая очистка пропущена.'
    }
    else {
        $backupPrefix = $backupDirectory.TrimEnd('\') + '\'
        $managedBackups = @(
            Get-ChildItem -LiteralPath $backupDirectory -Directory -Force |
                Where-Object { $_.Name -cmatch '^SteamCartManager\.backup-\d{8}-\d{6}-[0-9a-f]{8}$' -and
                    (Test-Path -LiteralPath (Join-Path $_.FullName 'SteamCartManager.exe') -PathType Leaf) } |
                Sort-Object Name -Descending
        )
        foreach ($oldBackup in @($managedBackups | Select-Object -Skip 3)) {
            $resolvedBackup = [System.IO.Path]::GetFullPath($oldBackup.FullName)
            if (-not $resolvedBackup.StartsWith($backupPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
                throw 'Резервная копия выходит за пределы папки проекта.'
            }
            try {
                $hasLinks = ($oldBackup.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -or
                    @(Get-ChildItem -LiteralPath $resolvedBackup -Recurse -Force -ErrorAction Stop |
                        Where-Object { $_.Attributes -band [System.IO.FileAttributes]::ReparsePoint } |
                        Select-Object -First 1).Count -gt 0
                if ($hasLinks) {
                    Write-Warning "Резервная копия содержит ссылку; очистка пропущена: $($oldBackup.Name)"
                    continue
                }
                Remove-Item -LiteralPath $resolvedBackup -Recurse -Force -ErrorAction Stop
            }
            catch {
                Write-Warning "Не удалось очистить резервную копию $($oldBackup.Name): $($_.Exception.Message)"
            }
        }
    }
}

Write-Host "Steam Cart Manager установлен для текущего пользователя: $target"
Write-Host "Ярлыки сохранены в папке проекта: $(Join-Path $projectRoot 'var\desktop-shortcuts')"
if ($backup) { Write-Host "Предыдущая копия сохранена в папке проекта: $backup" }
}
finally {
    if ($installLocked) { $installMutex.ReleaseMutex() }
    $installMutex.Dispose()
}
