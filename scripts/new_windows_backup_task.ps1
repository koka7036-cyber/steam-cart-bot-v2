[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$PythonPath,
    [Parameter(Mandatory = $true)]
    [string]$DataDirectory,
    [Parameter(Mandatory = $true)]
    [string]$BackupDirectory,
    [string]$ProjectDirectory,
    [datetime]$At = [datetime]::Today.AddHours(3)
)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
if (-not $ProjectDirectory) { $ProjectDirectory = $project }
$projectData = (Resolve-Path -LiteralPath $ProjectDirectory).ProviderPath
if (-not (Test-Path -LiteralPath (Join-Path $projectData 'listing_snapshots.py') -PathType Leaf)) {
    throw 'Каталог проекта для хранилищ лотов не подтверждён.'
}
$python = (Resolve-Path -LiteralPath $PythonPath).ProviderPath
$data = (Resolve-Path -LiteralPath $DataDirectory).ProviderPath
$output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($BackupDirectory)
if (-not (Test-Path -LiteralPath $python -PathType Leaf) -or
    -not (Test-Path -LiteralPath $data -PathType Container)) {
    throw 'Укажите исполняемый файл Python и существующий каталог магазина.'
}

# End directory arguments with a dot so the quote cannot follow a backslash.
$dataArgument = Join-Path $data '.'
$outputArgument = Join-Path $output '.'
$projectArgument = Join-Path $projectData '.'
$arguments = '-m runtime_backup create-store --data-dir "{0}" --project-dir "{1}" --output-dir "{2}" --offline-confirmed --windows-credential --verify-after-create' -f $dataArgument, $projectArgument, $outputArgument
$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $project
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::FromMinutes(3))

New-ScheduledTask -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'Зашифрованный снимок остановленного Steam Cart Manager'
