[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [ValidateSet('Status', 'Register', 'Remove')][string]$Action = 'Status',
    [string]$PythonPath,
    [string]$DataDirectory,
    [string]$TokenFile,
    [string]$ProjectDirectory = (Split-Path -Parent $PSScriptRoot),
    [ValidateRange(1, 65535)][int]$Port = 8765
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows_dashboard_task_policy.ps1')
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$taskName = 'SteamCartManager-Dashboard-' + $identity.User.Value
$project = [IO.Path]::GetFullPath($ProjectDirectory).TrimEnd('\')
$tasks = @(ScheduledTasks\Get-ScheduledTask -TaskPath '\' -ErrorAction Stop | Where-Object { $_.TaskName -eq $taskName })
if ($tasks.Count -gt 1) { throw 'Найдено несколько задач с этим именем.' }
$task = if ($tasks.Count) { $tasks[0] } else { $null }
$plan = Get-DashboardTaskPlan $Action $task $project $identity.User.Value $identity.Name
if ($Action -eq 'Status') {
    [pscustomobject]@{ TaskName = $taskName; Status = $plan }
    return
}
if ($plan -eq 'None') { return }
if ($plan -eq 'Remove') {
    if ($PSCmdlet.ShouldProcess($taskName, 'Удалить задачу панели')) {
        ScheduledTasks\Unregister-ScheduledTask -TaskName $taskName -TaskPath '\' -Confirm:$false -ErrorAction Stop
    }
    return
}
if (-not $PythonPath -or -not $DataDirectory -or -not $TokenFile) {
    throw 'Для регистрации укажите PythonPath, DataDirectory и TokenFile.'
}
$definition = & (Join-Path $PSScriptRoot 'new_windows_dashboard_task.ps1') -PythonPath $PythonPath -DataDirectory $DataDirectory -TokenFile $TokenFile -ProjectDirectory $project -Port $Port
if ($PSCmdlet.ShouldProcess($taskName, 'Зарегистрировать панель при следующем входе')) {
    # Без Force существующая задача не перезаписывается. Немедленный запуск не выполняется.
    ScheduledTasks\Register-ScheduledTask -TaskName $taskName -TaskPath '\' -InputObject $definition -ErrorAction Stop | Out-Null
}
