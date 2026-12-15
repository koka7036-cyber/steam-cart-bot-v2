param(
    [Parameter(Mandatory = $true)]
    [string]$ProgramPath,
    [switch]$IncludePlayerokSdk
)

$ErrorActionPreference = 'Stop'
$executable = (Resolve-Path -LiteralPath $ProgramPath -ErrorAction Stop).Path
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
    throw 'Исполняемый файл панели не найден.'
}

$checks = @('--smoke-check', '--shop-sandbox-check')
if ($IncludePlayerokSdk) { $checks += '--playerok-sdk-check' }
foreach ($check in $checks) {
    $process = Start-Process -FilePath $executable -ArgumentList $check -PassThru -WindowStyle Hidden
    try {
        if (-not $process.WaitForExit(60000)) {
            Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
            $null = $process.WaitForExit(5000)
            throw "Проверка $check не завершилась за 60 секунд."
        }
        $process.Refresh()
        if ($process.ExitCode -ne 0) {
            throw "Проверка $check завершилась с кодом $($process.ExitCode)."
        }
        Write-Host "Проверка $check пройдена."
    }
    finally {
        $process.Dispose()
    }
}
