# Журнал замены Windows-панели. Вызовите восстановление только после остановки панели.
$ErrorActionPreference = 'Stop'

function Assert-InstallPlainPath([string]$Path) {
    $full = [IO.Path]::GetFullPath($Path)
    $cursor = $full
    while ($cursor) {
        try {
            $attributes = [IO.File]::GetAttributes($cursor)
            if ($attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Ссылка в пути установки: $cursor" }
        } catch [IO.FileNotFoundException] {
        } catch [IO.DirectoryNotFoundException] {
        }
        $parent = [IO.Path]::GetDirectoryName($cursor)
        if ($parent -eq $cursor) { break }
        $cursor = $parent
    }
    return $full
}

function Assert-InstallProjectRoot([string]$ProjectRoot, [string[]]$DesktopDirectories = @(
    [Environment]::GetFolderPath('DesktopDirectory'),
    [Environment]::GetFolderPath('CommonDesktopDirectory'),
    (Join-Path $env:USERPROFILE 'Desktop')
)) {
    $root = Assert-InstallPlainPath $ProjectRoot
    if (-not (Test-Path -LiteralPath $root -PathType Container)) {
        throw 'Каталог проекта для локальных ярлыков не найден.'
    }
    foreach ($desktop in $DesktopDirectories) {
        if ([string]::IsNullOrWhiteSpace($desktop)) { continue }
        $desktopPath = [IO.Path]::GetFullPath($desktop).TrimEnd('\')
        if ([string]::Equals($root.TrimEnd('\'), $desktopPath, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Рабочий стол нельзя использовать как каталог проекта. Укажите папку проекта.'
        }
    }
    return $root
}

function Initialize-InstallProjectFolder([string]$Directory, [string]$Description) {
    $folder = Assert-InstallPlainPath $Directory
    [IO.Directory]::CreateDirectory($folder) | Out-Null
    $notes = Assert-InstallPlainPath (Join-Path $folder 'README.md')
    if ([IO.File]::Exists($notes)) { return }
    # Не перезаписываем заметки, даже если их создали между проверкой и записью.
    $file = [IO.File]::Open($notes, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes($Description + [Environment]::NewLine)
        $file.Write($bytes, 0, $bytes.Length)
    } finally { $file.Dispose() }
}

function Get-InstallJournalPaths([string]$ProjectRoot, [string]$TargetPath) {
    if (-not $env:LOCALAPPDATA) { throw 'LOCALAPPDATA не задан.' }
    $root = Assert-InstallPlainPath $ProjectRoot
    if (-not (Test-Path -LiteralPath $root -PathType Container)) { throw 'Каталог проекта отсутствует.' }
    $programs = Assert-InstallPlainPath (Join-Path $env:LOCALAPPDATA 'Programs')
    $expected = Join-Path $programs 'SteamCartManager'
    $target = Assert-InstallPlainPath $TargetPath
    if (-not [string]::Equals($target, $expected, [StringComparison]::OrdinalIgnoreCase)) { throw 'Недопустимый путь установки.' }
    $var = Assert-InstallPlainPath (Join-Path $root 'var')
    if (-not (Test-Path -LiteralPath $var -PathType Container)) {
        [IO.Directory]::CreateDirectory($var) | Out-Null
        $null = Assert-InstallPlainPath $var
    }
    [pscustomobject]@{
        Root = $root; Target = $target
        Staging = (Assert-InstallPlainPath (Join-Path $programs '.SteamCartManager-new'))
        Backups = (Assert-InstallPlainPath (Join-Path $var 'desktop-app-backups'))
        Journal = (Assert-InstallPlainPath (Join-Path $var 'windows-install-journal.json'))
        Lock = (Assert-InstallPlainPath (Join-Path $var 'windows-install-journal.lock'))
    }
}

function Get-InstallFileHash([string]$Path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $stream = [IO.File]::OpenRead($Path)
        try { return ([BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-', '').ToUpperInvariant() }
        finally { $stream.Dispose() }
    } finally { $sha.Dispose() }
}

function Get-InstallExecutableHash([string]$Directory) {
    $exe = Assert-InstallPlainPath (Join-Path $Directory 'SteamCartManager.exe')
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'EXE установки отсутствует.' }
    return (Get-InstallFileHash $exe).ToLowerInvariant()
}

function Get-InstallTreeDigest([string]$Directory) {
    $null = Assert-InstallPlainPath $Directory
    $base = [IO.Path]::GetFullPath($Directory).TrimEnd('\')
    $pending = New-Object 'System.Collections.Generic.Stack[string]'
    $pending.Push($base)
    $entries = New-Object 'System.Collections.Generic.List[string]'
    while ($pending.Count) {
        $folder = $pending.Pop()
        foreach ($item in Get-ChildItem -LiteralPath $folder -Force) {
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Ссылка в составе установки запрещена.' }
            $relative = $item.FullName.Substring($base.Length + 1)
            if ($item.PSIsContainer) { $entries.Add('D:' + $relative); $pending.Push($item.FullName) }
            else { $entries.Add('F:' + $relative + ':' + (Get-InstallFileHash $item.FullName)) }
        }
    }
    return (($entries | Sort-Object -CaseSensitive) -join "`n")
}

function Get-InstallTreeHash([string]$Directory) {
    $bytes = [Text.Encoding]::UTF8.GetBytes((Get-InstallTreeDigest $Directory))
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash($bytes))).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Assert-InstallBackupPath($Paths, [string]$BackupPath) {
    $backup = Assert-InstallPlainPath $BackupPath
    if (-not [string]::Equals([IO.Path]::GetDirectoryName($backup), $Paths.Backups, [StringComparison]::OrdinalIgnoreCase) -or
        [IO.Path]::GetFileName($backup) -cnotmatch '^SteamCartManager\.backup-\d{8}-\d{6}-[0-9a-f]{8}$') {
        throw 'Недопустимый путь резервной копии.'
    }
    return $backup
}

function Open-InstallJournalLock($Paths) {
    return [IO.File]::Open($Paths.Lock, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
}

function Read-InstallJournal($Paths) {
    if (-not (Test-Path -LiteralPath $Paths.Journal -PathType Leaf)) { throw 'Журнал установки отсутствует.' }
    $info = Get-Item -LiteralPath $Paths.Journal -Force
    if ($info.Length -gt 8192) { throw 'Журнал установки превышает лимит.' }
    $record = Get-Content -LiteralPath $Paths.Journal -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($record.version -ne 1 -or $record.originalTree -cnotmatch '^[0-9a-f]{64}$' -or
        $record.newTree -cnotmatch '^[0-9a-f]{64}$' -or $record.originalHash -cnotmatch '^[0-9a-f]{64}$' -or
        $record.newHash -cnotmatch '^[0-9a-f]{64}$' -or $record.id -cnotmatch '^[0-9a-f]{32}$' -or
        -not [string]::Equals([string]$record.target, $Paths.Target, [StringComparison]::OrdinalIgnoreCase) -or
        -not [string]::Equals([string]$record.staging, $Paths.Staging, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Журнал установки повреждён или относится к другой установке.'
    }
    $null = Assert-InstallBackupPath $Paths ([string]$record.backup)
    return $record
}

function Initialize-WindowsInstallJournal {
    param([Parameter(Mandatory)][string]$ProjectRoot, [Parameter(Mandatory)][string]$TargetPath,
          [Parameter(Mandatory)][string]$BackupPath, [Parameter(Mandatory)][string]$StagingPath)
    $paths = Get-InstallJournalPaths $ProjectRoot $TargetPath
    $staging = Assert-InstallPlainPath $StagingPath
    if (-not [string]::Equals($staging, $paths.Staging, [StringComparison]::OrdinalIgnoreCase)) { throw 'Недопустимый staging.' }
    $backup = Assert-InstallBackupPath $paths $BackupPath
    $lock = Open-InstallJournalLock $paths
    try {
        if (Test-Path -LiteralPath $paths.Journal) { throw 'Есть незавершённая установка.' }
        if (Test-Path -LiteralPath $backup) { throw 'Резервная папка уже существует.' }
        $original = Get-InstallExecutableHash $paths.Target
        $new = Get-InstallExecutableHash $paths.Staging
        $originalTree = Get-InstallTreeHash $paths.Target
        $newTree = Get-InstallTreeHash $paths.Staging
        $record = @{ version = 1; id = [guid]::NewGuid().ToString('N'); target = $paths.Target
                     staging = $paths.Staging; backup = $backup; originalHash = $original; newHash = $new
                     originalTree = $originalTree; newTree = $newTree }
        $temporary = $paths.Journal + '.' + [guid]::NewGuid().ToString('N') + '.tmp'
        $stream = [IO.File]::Open($temporary, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try {
            $bytes = [Text.Encoding]::UTF8.GetBytes(($record | ConvertTo-Json -Compress))
            $stream.Write($bytes, 0, $bytes.Length)
            $stream.Flush($true)
        } finally { $stream.Dispose() }
        [IO.File]::Move($temporary, $paths.Journal)
    } finally { $lock.Dispose() }
}

function Complete-WindowsInstallJournal {
    param([Parameter(Mandatory)][string]$ProjectRoot)
    if (-not $env:LOCALAPPDATA) { throw 'LOCALAPPDATA не задан.' }
    $target = Join-Path $env:LOCALAPPDATA 'Programs/SteamCartManager'
    $paths = Get-InstallJournalPaths $ProjectRoot $target
    $lock = Open-InstallJournalLock $paths
    try {
        $record = Read-InstallJournal $paths
        if ((Get-InstallTreeHash $paths.Target) -ne $record.newTree -or
            (Get-InstallTreeHash $record.backup) -ne $record.originalTree) {
            throw 'Установка или резервная копия не совпадает с журналом.'
        }
        Remove-Item -LiteralPath $paths.Journal -ErrorAction Stop
        Remove-InstallQuarantine $paths $record
    } finally { $lock.Dispose() }
}

function Remove-InstallQuarantine($Paths, $Record) {
    $programs = [IO.Path]::GetDirectoryName($Paths.Target)
    $quarantine = Assert-InstallPlainPath (Join-Path $programs ('.SteamCartManager-quarantine-' + $Record.id))
    if (-not (Test-Path -LiteralPath $quarantine)) { return }
    try {
        if ((Get-InstallTreeHash $Record.backup) -ne $Record.originalTree -or
            (Get-InstallTreeHash $quarantine) -ne $Record.originalTree) {
            throw 'Деревья не совпадают.'
        }
        Remove-Item -LiteralPath $quarantine -Recurse -Force -ErrorAction Stop
    } catch { Write-Warning "Папка исходной установки сохранена для проверки: $quarantine" }
}

function Save-InstallStaging($Paths, $Record) {
    if (-not (Test-Path -LiteralPath $Paths.Staging)) { return }
    try {
        if ((Get-InstallTreeHash $Paths.Staging) -ne $Record.newTree) {
            throw 'Состав staging изменился.'
        }
        [IO.Directory]::CreateDirectory($Paths.Backups) | Out-Null
        $null = Assert-InstallPlainPath $Paths.Backups
        $saved = Assert-InstallPlainPath (Join-Path $Paths.Backups ('SteamCartManager.failed-' + [guid]::NewGuid().ToString('N')))
        Copy-Item -LiteralPath $Paths.Staging -Destination $saved -Recurse
        if ((Get-InstallTreeHash $saved) -ne $Record.newTree -or
            (Get-InstallTreeHash $Paths.Staging) -ne $Record.newTree) { throw 'Копия staging не подтверждена.' }
        Remove-Item -LiteralPath $Paths.Staging -Recurse -Force -ErrorAction Stop
    } catch { Write-Warning "Папка подготовки сохранена для проверки: $($Paths.Staging)" }
}

function Backup-WindowsInstallJournal {
    param([Parameter(Mandatory)][string]$ProjectRoot, [Parameter(Mandatory)][string]$TargetPath)
    $paths = Get-InstallJournalPaths $ProjectRoot $TargetPath
    $lock = Open-InstallJournalLock $paths
    try {
        $record = Read-InstallJournal $paths
        if ((Get-InstallTreeHash $paths.Target) -ne $record.originalTree -or (Test-Path -LiteralPath $record.backup)) {
            throw 'Исходная установка изменилась или резервная папка уже существует.'
        }
        [IO.Directory]::CreateDirectory($paths.Backups) | Out-Null
        $null = Assert-InstallPlainPath $paths.Backups
        Copy-Item -LiteralPath $paths.Target -Destination $record.backup -Recurse
        if ((Get-InstallTreeHash $record.backup) -ne $record.originalTree -or
            (Get-InstallTreeHash $paths.Target) -ne $record.originalTree) {
            throw 'Резервная копия не подтверждена. Исходная установка сохранена.'
        }
        $programs = [IO.Path]::GetDirectoryName($paths.Target)
        $quarantine = Assert-InstallPlainPath (Join-Path $programs ('.SteamCartManager-quarantine-' + $record.id))
        if (Test-Path -LiteralPath $quarantine) { throw 'Папка исходной установки уже существует.' }
        [IO.Directory]::Move($paths.Target, $quarantine)
    } finally { $lock.Dispose() }
}

function Recover-WindowsInstallJournal {
    param([Parameter(Mandatory)][string]$ProjectRoot, [Parameter(Mandatory)][string]$TargetPath)
    $paths = Get-InstallJournalPaths $ProjectRoot $TargetPath
    $lock = Open-InstallJournalLock $paths
    try {
        if (-not (Test-Path -LiteralPath $paths.Journal)) { return $false }
        $record = Read-InstallJournal $paths
        $targetExists = Test-Path -LiteralPath $paths.Target
        $backupExists = Test-Path -LiteralPath $record.backup
        if ($targetExists -and (Get-InstallTreeHash $paths.Target) -eq $record.originalTree) {
            # Исходная установка цела, даже если копирование резервной папки прервано.
            Remove-Item -LiteralPath $paths.Journal -ErrorAction Stop
            Remove-InstallQuarantine $paths $record
            Save-InstallStaging $paths $record
            return $true
        }
        if (-not $backupExists) {
            # До первого rename или после уже выполненного возврата.
            if (-not $targetExists -or (Get-InstallTreeHash $paths.Target) -ne $record.originalTree) {
                throw 'Резервная копия отсутствует, состояние установки неоднозначно.'
            }
        } else {
            if ((Get-InstallTreeHash $record.backup) -ne $record.originalTree) {
                throw 'Резервная копия не совпадает с журналом.'
            }
            if ($targetExists) {
                if ((Get-InstallTreeHash $paths.Target) -ne $record.newTree) {
                    throw 'Текущая установка не совпадает с журналом.'
                }
                $failed = Assert-InstallPlainPath (Join-Path $paths.Backups ('SteamCartManager.failed-' + [guid]::NewGuid().ToString('N')))
                if (Test-Path -LiteralPath $failed) { throw 'Папка неудачной сборки уже существует.' }
                # Сначала сохраняем проверенную копию на томе проекта.
                $digest = Get-InstallTreeDigest $paths.Target
                Copy-Item -LiteralPath $paths.Target -Destination $failed -Recurse
                if ((Get-InstallTreeDigest $failed) -cne $digest -or (Get-InstallTreeDigest $paths.Target) -cne $digest) {
                    throw 'Не удалось подтвердить копию неудачной сборки.'
                }
            }
            # Резервная папка может находиться на другом томе. Готовим копию рядом с target.
            $programs = [IO.Path]::GetDirectoryName($paths.Target)
            $restore = Assert-InstallPlainPath (Join-Path $programs ('.SteamCartManager-restore-' + [guid]::NewGuid().ToString('N')))
            $digest = Get-InstallTreeDigest $record.backup
            Copy-Item -LiteralPath $record.backup -Destination $restore -Recurse
            if ((Get-InstallTreeDigest $restore) -cne $digest -or (Get-InstallTreeDigest $record.backup) -cne $digest) {
                throw 'Не удалось подтвердить восстановительную копию.'
            }
            if ($targetExists) {
                $quarantine = Assert-InstallPlainPath (Join-Path $programs ('.SteamCartManager-quarantine-' + [guid]::NewGuid().ToString('N')))
                [IO.Directory]::Move($paths.Target, $quarantine)
            }
            [IO.Directory]::Move($restore, $paths.Target)
        }
        Remove-Item -LiteralPath $paths.Journal -ErrorAction Stop
        Remove-InstallQuarantine $paths $record
        Save-InstallStaging $paths $record
        return $true
    } finally { $lock.Dispose() }
}
