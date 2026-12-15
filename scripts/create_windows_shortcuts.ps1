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
New-Item -ItemType Directory -Path $shortcutDirectory -Force | Out-Null

$shell = New-Object -ComObject WScript.Shell
$definitions = @(
    @{
        Name = 'Steam Cart Manager - Demo.lnk'
        Arguments = ''
        Description = 'Демонстрационная панель Steam Cart Manager.'
    },
    @{
        Name = 'Steam Cart Manager - Local Data.lnk'
        Arguments = '--local --data-dir "' + $DataDirectory + '" --project-dir "' + $projectRootPath + '"'
        Description = 'Локальная панель Steam Cart Manager; только чтение.'
    }
)

foreach ($definition in $definitions) {
    $shortcutPath = Join-Path $shortcutDirectory $definition.Name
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
