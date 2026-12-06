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
$programsPrefix = $programs.TrimEnd('\') + '\'
if (-not $target.StartsWith($programsPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw 'Путь установки выходит за пределы локального каталога программ пользователя.'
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
    $backup = "$target.backup-$(Get-Date -Format 'yyyyMMdd-HHmmss')-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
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

$desktop = [Environment]::GetFolderPath([Environment+SpecialFolder]::DesktopDirectory)
if (-not (Test-Path -LiteralPath $desktop -PathType Container)) {
    throw 'Не удалось определить существующую папку рабочего стола; приложение установлено без ярлыка.'
}
$shortcut = Join-Path $desktop 'Steam Cart Manager — демо.lnk'
if (Test-Path -LiteralPath $shortcut) {
    $shortcutBackup = "$shortcut.backup-$(Get-Date -Format 'yyyyMMdd-HHmmss')-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
    Copy-Item -LiteralPath $shortcut -Destination $shortcutBackup
}

$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($shortcut)
$link.TargetPath = Join-Path $target 'SteamCartManager.exe'
$link.Arguments = ''
$link.WorkingDirectory = $target
$link.IconLocation = (Join-Path $target 'SteamCartManager.exe') + ',0'
$link.Description = 'Демонстрационная панель Steam Cart Manager; торговые сервисы не запускаются.'
$link.Save()

Write-Host "Steam Cart Manager установлен для текущего пользователя: $target"
Write-Host "Ярлык деморежима создан на рабочем столе: $shortcut"
if ($backup) { Write-Host "Предыдущая копия сохранена: $backup" }
