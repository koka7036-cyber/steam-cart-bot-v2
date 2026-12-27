param(
    [Parameter(Mandatory = $true)]
    [string]$ProjectRoot,
    [Parameter(Mandatory = $true)]
    [string]$ProgramPath,
    [string]$DataDirectory = 'C:\CardBot'
)

$ErrorActionPreference = 'Stop'

$projectRootPath = [System.IO.Path]::GetFullPath($ProjectRoot).TrimEnd('\')
$programPathResolved = (Resolve-Path -LiteralPath $ProgramPath -ErrorAction Stop).Path
if (-not (Test-Path -LiteralPath $projectRootPath -PathType Container)) {
    throw 'Каталог проекта для локальных ярлыков не найден.'
}
if (-not (Test-Path -LiteralPath $programPathResolved -PathType Leaf)) {
    throw 'Установленный исполняемый файл Steam Cart Manager не найден.'
}

$shortcutDirectory = [System.IO.Path]::GetFullPath((Join-Path $projectRootPath 'var\desktop-shortcuts'))
$projectPrefix = $projectRootPath + '\'
if (-not $shortcutDirectory.StartsWith($projectPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw 'Папка ярлыков должна находиться внутри каталога проекта.'
}
. (Join-Path $PSScriptRoot 'windows_install_journal.ps1')
Initialize-InstallProjectFolder $shortcutDirectory @'
# Ярлыки Steam Cart Manager

Папка `var/desktop-shortcuts/` находится в проекте. Ярлыки обновляются на месте. Рабочий стол не используется.

- `Steam Cart Manager - Demo.lnk` открывает демоверсию с синтетическими данными.
- `Steam Cart Manager - Demo Browser.lnk` открывает демоверсию в системном браузере.
- `Steam Cart Manager - Local Data.lnk` открывает локальные данные только для чтения.
- `Steam Cart Manager - Diagnostics.lnk` сохраняет диагностику запуска без открытия панели.

Предыдущие сборки для отката хранятся в `var/desktop-app-backups/`.
Копии изменённых ярлыков хранятся в `var/desktop-shortcut-backups/`.
Настройки окна, журналы и профили WebView2 хранятся в `var/desktop-runtime/` по режимам. Папка исключена из Git и может содержать локальные данные браузера.
'@

$shell = New-Object -ComObject WScript.Shell
$definitions = @(
    @{
        Name = 'Steam Cart Manager - Demo.lnk'
        Arguments = '--project-dir "' + $projectRootPath + '"'
        Description = 'Демонстрационная панель Steam Cart Manager.'
    },
    @{
        Name = 'Steam Cart Manager - Demo Browser.lnk'
        Arguments = '--browser-demo --project-dir "' + $projectRootPath + '"'
        Description = 'Изолированное демо в системном браузере.'
    },
    @{
        Name = 'Steam Cart Manager - Diagnostics.lnk'
        Arguments = '--diagnose-startup --project-dir "' + $projectRootPath + '"'
        Description = 'Проверить компоненты запуска без торговых сервисов.'
    },
    @{
        Name = 'Steam Cart Manager - Local Data.lnk'
        Arguments = '--local --data-dir "' + $DataDirectory + '" --project-dir "' + $projectRootPath + '"'
        Description = 'Локальная панель Steam Cart Manager; только чтение.'
    }
)

$changes = @()
foreach ($definition in $definitions) {
    $shortcutPath = Assert-InstallPlainPath (Join-Path $shortcutDirectory $definition.Name)
    $exists = [IO.File]::Exists($shortcutPath)
    if ($exists) {
        $existing = $shell.CreateShortcut($shortcutPath)
        Write-Verbose ("{0} target={1} args={2} directory={3} icon={4} description={5}" -f $definition.Name,
            ($existing.TargetPath -eq $programPathResolved), ($existing.Arguments -ceq $definition.Arguments),
            ($existing.WorkingDirectory -eq (Split-Path -Parent $programPathResolved)),
            ($existing.IconLocation -eq ($programPathResolved + ',0')), ($existing.Description -ceq $definition.Description))
        if ($existing.TargetPath -eq $programPathResolved -and
            $existing.Arguments -ceq $definition.Arguments -and
            $existing.WorkingDirectory -eq (Split-Path -Parent $programPathResolved) -and
            $existing.IconLocation -eq ($programPathResolved + ',0') -and
            $existing.Description -ceq $definition.Description) { continue }
    }
    $changes += [pscustomobject]@{ Definition = $definition; Path = $shortcutPath; Exists = $exists; Hash = $null }
}

# Сначала сохраняем все прежние ярлыки. При ошибке копирования ничего не обновляем.
$existingChanges = @($changes | Where-Object { $_.Exists })
if ($existingChanges.Count) {
    $backupRoot = Assert-InstallPlainPath (Join-Path $projectRootPath 'var\desktop-shortcut-backups')
    Initialize-InstallProjectFolder $backupRoot @'
# Резервные копии ярлыков

Здесь хранятся прежние ярлыки для отката установки. Рабочие ярлыки находятся в `var/desktop-shortcuts/`.
'@
    $backupName = 'shortcuts-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N')
    $backupFolder = Assert-InstallPlainPath (Join-Path $backupRoot $backupName)
    [IO.Directory]::CreateDirectory($backupFolder) | Out-Null
    $manifest = @('# Резервная копия ярлыков', '', 'Назначение — восстановление ярлыков перед обновлением.', '', 'Исходная папка `var/desktop-shortcuts/`. Файлы в этой папке можно скопировать обратно после проверки.', '', '## Файлы', '')
    $manifest += @($existingChanges | ForEach-Object { '- `' + $_.Definition.Name + '`' })
    [IO.File]::WriteAllLines((Join-Path $backupFolder 'README.md'), [string[]]$manifest, (New-Object Text.UTF8Encoding($false)))
    foreach ($change in $existingChanges) {
        $change.Hash = Get-InstallFileHash $change.Path
        $copy = Assert-InstallPlainPath (Join-Path $backupFolder $change.Definition.Name)
        [IO.File]::Copy($change.Path, $copy, $false)
        if ((Get-InstallFileHash $copy) -ne $change.Hash -or (Get-InstallFileHash $change.Path) -ne $change.Hash) {
            throw 'Ярлык изменился во время резервирования. Обновление остановлено.'
        }
    }
    Write-Host "Прежние ярлыки сохранены в папке проекта: $backupFolder"
}

foreach ($change in $changes) {
    $definition = $change.Definition
    $shortcutPath = Assert-InstallPlainPath $change.Path
    if ($change.Exists -and (Get-InstallFileHash $shortcutPath) -ne $change.Hash) {
        throw 'Ярлык изменился перед обновлением. Проверьте резервную копию.'
    }
    if (-not $change.Exists -and [IO.File]::Exists($shortcutPath)) {
        throw 'Новый ярлык появился во время установки. Обновление остановлено.'
    }
    $link = $shell.CreateShortcut($shortcutPath)
    $link.TargetPath = $programPathResolved
    $link.Arguments = $definition.Arguments
    $link.WorkingDirectory = Split-Path -Parent $programPathResolved
    $link.IconLocation = $programPathResolved + ',0'
    $link.Description = $definition.Description
    $link.Save()

    $savedLink = $shell.CreateShortcut($shortcutPath)
    if ($savedLink.TargetPath -ne $programPathResolved -or $savedLink.Arguments -ne $definition.Arguments) {
        throw "Не удалось проверить ярлык: $($definition.Name)"
    }
}

Write-Host "Ярлыки Steam Cart Manager обновлены в папке проекта: $shortcutDirectory"
