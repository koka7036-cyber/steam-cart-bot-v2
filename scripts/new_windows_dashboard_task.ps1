[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$PythonPath,
    [Parameter(Mandatory = $true)][string]$DataDirectory,
    [Parameter(Mandatory = $true)][string]$TokenFile,
    [string]$ProjectDirectory = (Split-Path -Parent $PSScriptRoot),
    [ValidateRange(1, 65535)][int]$Port = 8765
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath $ProjectDirectory).ProviderPath
$data = (Resolve-Path -LiteralPath $DataDirectory).ProviderPath
$token = (Resolve-Path -LiteralPath $TokenFile).ProviderPath
$python = (Resolve-Path -LiteralPath $PythonPath).ProviderPath
if (-not (Test-Path -LiteralPath $project -PathType Container) -or
    -not (Test-Path -LiteralPath $data -PathType Container) -or
    -not (Test-Path -LiteralPath $token -PathType Leaf) -or
    -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Укажите существующие проект, данные, файл токена и Python.'
}
foreach ($name in @('dashboard_service.py', 'run_dashboard.py')) {
    if (-not (Test-Path -LiteralPath (Join-Path $project $name) -PathType Leaf)) {
        throw 'Каталог проекта панели не подтверждён.'
    }
}
if ([IO.Path]::GetFileName($python) -ieq 'python.exe') {
    $python = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
}
if ([IO.Path]::GetFileName($python) -ine 'pythonw.exe' -or
    -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Для фоновой панели нужен pythonw.exe из выбранного окружения.'
}
$entry = Join-Path $project 'dashboard_service.py'
foreach ($path in @($entry, $data, $token)) {
    if ($path.IndexOfAny([char[]]@([char]34, [char]13, [char]10)) -ge 0) { throw 'Путь содержит недопустимые символы.' }
}
$dataArgument = Join-Path $data '.'
$arguments = '"{0}" --data-dir "{1}" --token-file "{2}" --port {3}' -f $entry, $dataArgument, $token, $Port
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $project
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)

# Только описание. Регистрация и запуск выполняются отдельно.
New-ScheduledTask -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
    -Description 'Локальная панель Steam Cart Manager без бота и ASF'
