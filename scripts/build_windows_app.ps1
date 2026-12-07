$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)

$root = (Get-Location).Path
$python = Join-Path $root '.venv-desktop\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    & py -3.12 -m venv (Join-Path $root '.venv-desktop')
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать окружение сборки на Python 3.12.' }
}

& $python -m pip install -r (Join-Path $root 'requirements-desktop.lock.txt')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось подготовить закреплённые зависимости сборки.' }

$icon = Join-Path $root 'assets\steam_cart_manager.ico'
if (-not (Test-Path -LiteralPath $icon -PathType Leaf)) {
    throw 'Не найдена иконка приложения assets\steam_cart_manager.ico.'
}

& $python -m PyInstaller `
    --clean `
    --noconfirm `
    --onedir `
    --windowed `
    --name SteamCartManager `
    --icon $icon `
    --add-data "$icon;assets" `
    --hidden-import webview.platforms.edgechromium `
    --hidden-import webview.platforms.winforms `
    --distpath (Join-Path $root 'dist\windows') `
    --workpath (Join-Path $root 'build\pyinstaller') `
    (Join-Path $root 'desktop_app.py')
if ($LASTEXITCODE -ne 0) { throw 'Сборка Windows-приложения завершилась ошибкой.' }

$executable = Join-Path $root 'dist\windows\SteamCartManager\SteamCartManager.exe'
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
    throw 'PyInstaller не создал ожидаемый SteamCartManager.exe.'
}
$smokeCheck = Start-Process `
    -FilePath $executable `
    -ArgumentList '--smoke-check' `
    -PassThru `
    -WindowStyle Hidden
if (-not $smokeCheck.WaitForExit(60000)) {
    Stop-Process -Id $smokeCheck.Id -Force -ErrorAction SilentlyContinue
    throw 'Smoke-check приложения не завершился за 60 секунд.'
}
$smokeCheck.Refresh()
if ($smokeCheck.ExitCode -ne 0) { throw 'Собранное приложение не прошло smoke-check запуска.' }

Write-Host "Приложение собрано и прошло smoke-check: $executable"
