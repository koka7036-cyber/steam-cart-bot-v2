$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)

$root = (Get-Location).Path
$source = Join-Path $root 'dist\windows\SteamCartManager'
$sourceExe = Join-Path $source 'SteamCartManager.exe'
if (-not (Test-Path -LiteralPath $sourceExe -PathType Leaf)) {
    throw 'Сначала соберите приложение командой .\scripts\build_windows_app.ps1.'
}

$programs = [System.IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'Programs'))
$target = [System.IO.Path]::GetFullPath((Join-Path $programs 'SteamCartManager'))
$projectRoot = [System.IO.Path]::GetFullPath($root).TrimEnd('\')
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
$staging = Join-Path $programs '.SteamCartManager-new'
if (Test-Path -LiteralPath $staging) {
    throw "Остался временный каталог установки $staging. Проверьте его перед повторной установкой."
}
Copy-Item -LiteralPath $source -Destination $staging -Recurse

$backup = $null
if (Test-Path -LiteralPath $target) {
    New-Item -ItemType Directory -Path $backupDirectory -Force | Out-Null
    $backup = Join-Path $backupDirectory "SteamCartManager.backup-$(Get-Date -Format 'yyyyMMdd-HHmmss')-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
    Move-Item -LiteralPath $target -Destination $backup
}
try {
    Move-Item -LiteralPath $staging -Destination $target
}
catch {
    if ($backup -and (Test-Path -LiteralPath $backup) -and -not (Test-Path -LiteralPath $target)) {
        Move-Item -LiteralPath $backup -Destination $target
    }
    throw
}

$shortcutScript = Join-Path $PSScriptRoot 'create_windows_shortcuts.ps1'
& $shortcutScript -ProjectRoot $root -ProgramPath (Join-Path $target 'SteamCartManager.exe') -DataDirectory 'C:\CardBot'

Write-Host "Steam Cart Manager установлен для текущего пользователя: $target"
Write-Host "Ярлыки сохранены в папке проекта: $(Join-Path $root 'var\desktop-shortcuts')"
if ($backup) { Write-Host "Предыдущая копия сохранена в папке проекта: $backup" }
