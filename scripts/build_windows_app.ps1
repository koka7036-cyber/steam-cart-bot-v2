param(
    [switch]$IncludePlayerokSdk
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)

$root = (Get-Location).Path
$environment = if ($IncludePlayerokSdk) { '.venv-desktop-playerok' } else { '.venv-desktop' }
$output = if ($IncludePlayerokSdk) { 'dist\windows-playerok' } else { 'dist\windows' }
$python = Join-Path $root "$environment\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    & py -3.12 -m venv (Join-Path $root $environment)
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать окружение сборки на Python 3.12.' }
}

& $python -m pip install -r (Join-Path $root 'requirements-desktop.lock.txt')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось подготовить закреплённые зависимости сборки.' }

$sdkFlags = @('--exclude-module', 'PyPlayerokAPI', '--exclude-module', 'PlayerokAPI')
if ($IncludePlayerokSdk) {
    & $python -m pip install -r (Join-Path $root 'requirements-playerok.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось подготовить необязательный SDK Playerok.' }
    & $python -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Зависимости сборки Playerok несовместимы.' }
    $sdkFlags = @('--collect-all', 'PyPlayerokAPI', '--collect-all', 'PlayerokAPI', '--collect-all', 'curl_cffi',
        '--hidden-import', 'PyPlayerokAPI.account', '--hidden-import', 'PyPlayerokAPI.transport')
}

& $python -X utf8 (Join-Path $root 'scripts\check_windows_build_dependencies.py')
if ($LASTEXITCODE -ne 0) { throw 'Файлы pywebview отсутствуют или повреждены. Восстановите окружение сборки.' }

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
    --hidden-import keyring.backends.Windows `
    --collect-all wasmtime `
    @sdkFlags `
    --distpath (Join-Path $root $output) `
    --workpath (Join-Path $root 'build\pyinstaller') `
    (Join-Path $root 'desktop_app.py')
if ($LASTEXITCODE -ne 0) { throw 'Сборка Windows-приложения завершилась ошибкой.' }

$schedulerBuild = Join-Path $root "build\pyinstaller-scheduler"
New-Item -ItemType Directory -Path $schedulerBuild -Force | Out-Null
$tools = Join-Path $root "$output\SteamCartManager\tools"
& $python -m PyInstaller --clean --noconfirm --onedir --console --name SteamCartPricingScheduler `
    --distpath $tools --specpath $schedulerBuild --workpath (Join-Path $root 'build\pyinstaller-scheduler') `
    (Join-Path $root 'pricing_scheduler.py')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось собрать планировщик пробных цен.' }
$scheduler = Join-Path $tools 'SteamCartPricingScheduler\SteamCartPricingScheduler.exe'
if (-not (Test-Path -LiteralPath $scheduler -PathType Leaf)) { throw 'Исполняемый файл планировщика отсутствует.' }
$schedulerCheck = Start-Process -FilePath $scheduler -ArgumentList '--help' -PassThru -WindowStyle Hidden
if (-not $schedulerCheck.WaitForExit(60000)) {
    Stop-Process -Id $schedulerCheck.Id -Force -ErrorAction SilentlyContinue
    throw 'Проверка планировщика не завершилась.'
}
$schedulerCheck.Refresh()
if ($schedulerCheck.ExitCode -ne 0) { throw 'Планировщик не прошёл проверку запуска.' }
& $python (Join-Path $root 'scripts\check_pricing_scheduler.py') --executable $scheduler --scratch $schedulerBuild
if ($LASTEXITCODE -ne 0) { throw 'Планировщик не выполнил синтетический расчёт.' }


$executable = Join-Path $root "$output\SteamCartManager\SteamCartManager.exe"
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

$shopDiagnostic = Join-Path $root ('build\shop-check-' + [guid]::NewGuid().ToString('N') + '.txt')
$previousDiagnostic = $env:STEAM_CART_SANDBOX_DIAGNOSTICS
try {
    $env:STEAM_CART_SANDBOX_DIAGNOSTICS = $shopDiagnostic
    $shopCheck = Start-Process -FilePath $executable -ArgumentList '--shop-sandbox-check' -PassThru -WindowStyle Hidden
    if (-not $shopCheck.WaitForExit(60000)) {
        Stop-Process -Id $shopCheck.Id -Force -ErrorAction SilentlyContinue
        throw 'Проверка тестового магазина не завершилась за 60 секунд.'
    }
    $shopCheck.Refresh()
    if ($shopCheck.ExitCode -ne 0) {
        if (Test-Path -LiteralPath $shopDiagnostic) { Get-Content -LiteralPath $shopDiagnostic -Encoding UTF8 | Write-Host }
        throw 'Тестовый магазин недоступен в собранном приложении.'
    }
} finally {
    $env:STEAM_CART_SANDBOX_DIAGNOSTICS = $previousDiagnostic
}

$previewDirectory = Join-Path $root 'var'
New-Item -ItemType Directory -Path $previewDirectory -Force | Out-Null
$wasmCheck = Start-Process -FilePath $executable -ArgumentList @('--plugin-wasm-check', ('"' + $previewDirectory + '"')) -PassThru -WindowStyle Hidden
if (-not $wasmCheck.WaitForExit(60000)) {
    Stop-Process -Id $wasmCheck.Id -Force -ErrorAction SilentlyContinue
    throw 'Проверка изоляции расширений не завершилась за 60 секунд.'
}
$wasmCheck.Refresh()
if ($wasmCheck.ExitCode -ne 0) { throw 'Изолированный WebAssembly недоступен в собранном приложении.' }

if ($IncludePlayerokSdk) {
    $sdkCheck = Start-Process -FilePath $executable -ArgumentList '--playerok-sdk-check' -PassThru -WindowStyle Hidden
    if (-not $sdkCheck.WaitForExit(60000)) {
        Stop-Process -Id $sdkCheck.Id -Force -ErrorAction SilentlyContinue
        throw 'Проверка SDK Playerok не завершилась за 60 секунд.'
    }
    $sdkCheck.Refresh()
    if ($sdkCheck.ExitCode -ne 0) { throw 'SDK Playerok недоступен в собранном приложении.' }
}

Write-Host "Приложение собрано и прошло smoke-check: $executable"
