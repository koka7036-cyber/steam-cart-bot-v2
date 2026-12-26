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

foreach ($definition in $definitions) {
    $shortcutPath = Assert-InstallPlainPath (Join-Path $shortcutDirectory $definition.Name)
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
