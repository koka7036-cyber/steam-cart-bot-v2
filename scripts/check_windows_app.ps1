param(
    [Parameter(Mandatory = $true)]
    [string]$ProgramPath,
    [switch]$IncludePlayerokSdk,
    [switch]$VerifyDesktopStartup,
    [string]$ProjectRoot
)

$ErrorActionPreference = 'Stop'
$executable = (Resolve-Path -LiteralPath $ProgramPath -ErrorAction Stop).Path
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
    throw 'Исполняемый файл панели не найден.'
}

$checks = @('--smoke-check', '--shop-sandbox-check', '--funpay-official-check', '--seller-restart-check')
if ($IncludePlayerokSdk) { $checks += '--playerok-sdk-check' }
foreach ($check in $checks) {
    $previousDiagnostic = $env:STEAM_CART_SANDBOX_DIAGNOSTICS
    $diagnostic = Join-Path ([IO.Path]::GetTempPath()) ('scm-check-' + [guid]::NewGuid().ToString('N') + '.txt')
    if ($check -eq '--funpay-official-check') { $env:STEAM_CART_SANDBOX_DIAGNOSTICS = $diagnostic }
    $process = Start-Process -FilePath $executable -ArgumentList $check -PassThru -WindowStyle Hidden
    try {
        if (-not $process.WaitForExit(60000)) {
            Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
            $null = $process.WaitForExit(5000)
            throw "Проверка $check не завершилась за 60 секунд."
        }
        $process.Refresh()
        if ($process.ExitCode -ne 0) {
            if ($check -eq '--funpay-official-check' -and (Test-Path -LiteralPath $diagnostic)) {
                Get-Content -LiteralPath $diagnostic -Encoding UTF8 | Write-Host
            }
            throw "Проверка $check завершилась с кодом $($process.ExitCode)."
        }
        Write-Host "Проверка $check пройдена."
    }
    finally {
        $process.Dispose()
        $env:STEAM_CART_SANDBOX_DIAGNOSTICS = $previousDiagnostic
    }
}

if ($VerifyDesktopStartup) {
    if (-not $ProjectRoot) { throw 'Для проверки окна нужен каталог проекта.' }
    . (Join-Path $PSScriptRoot 'windows_install_journal.ps1')
    $root = Assert-InstallPlainPath $ProjectRoot
    if (-not (Test-Path -LiteralPath $root -PathType Container)) { throw 'Каталог проекта отсутствует.' }
    $checksRoot = Assert-InstallPlainPath (Join-Path $root 'var\desktop-startup-checks')
    [IO.Directory]::CreateDirectory($checksRoot) | Out-Null
    $run = Assert-InstallPlainPath (Join-Path $checksRoot ([guid]::NewGuid().ToString('N')))
    [IO.Directory]::CreateDirectory($run) | Out-Null
    $profile = Join-Path $run 'profile'
    try {
        $arguments = @('--startup-health-check', '--health-profile-dir', ('"' + $profile + '"'))
        $process = Start-Process -FilePath $executable -ArgumentList $arguments -PassThru -WindowStyle Hidden
        try {
            if (-not $process.WaitForExit(60000)) {
                Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
                $null = $process.WaitForExit(5000)
                throw 'Проверка открытия окна не завершилась за 60 секунд.'
            }
            $process.Refresh()
            if ($process.ExitCode -ne 0) { throw "Проверка открытия окна завершилась с кодом $($process.ExitCode)." }
            Write-Host 'Нативное окно и загрузка демонстрационной панели проверены.'
        }
        finally { $process.Dispose() }
    }
    finally {
        try {
            $null = Assert-InstallPlainPath $run
            $links = @(Get-ChildItem -LiteralPath $run -Recurse -Force -ErrorAction Stop |
                Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint } | Select-Object -First 1)
            if ($links.Count) { throw 'Каталог содержит ссылки.' }
            Remove-Item -LiteralPath $run -Recurse -Force -ErrorAction Stop
        }
        catch { Write-Warning "Профиль проверки сохранён в папке проекта: $run" }
    }
}
