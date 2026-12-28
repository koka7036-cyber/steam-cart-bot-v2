function Test-DashboardTaskOwnership($Task, [string]$Project, [string]$UserSid, [string]$UserName) {
    if ($Task.Description -cne 'Локальная панель Steam Cart Manager без бота и ASF' -or @($Task.Actions).Count -ne 1) { return $false }
    $action = $Task.Actions[0]
    if ([string]$Task.Principal.LogonType -ne 'Interactive' -or [string]$Task.Principal.RunLevel -ne 'Limited') { return $false }
    $user = [string]$Task.Principal.UserId
    if ($user -ine $UserSid -and $user -ine $UserName) {
        try {
            $resolved = (New-Object Security.Principal.NTAccount($user)).Translate([Security.Principal.SecurityIdentifier]).Value
            if ($resolved -ine $UserSid) { return $false }
        }
        catch { return $false }
    }
    if ([IO.Path]::GetFileName([string]$action.Execute) -ine 'pythonw.exe') { return $false }
    if ([string]$action.WorkingDirectory -ine $Project) { return $false }
    $prefix = '"' + (Join-Path $Project 'dashboard_service.py') + '" --data-dir '
    $pattern = '\A' + [regex]::Escape($prefix) + '"[^"\r\n]+" --token-file "[^"\r\n]+" --port ([0-9]{1,5})\z'
    $match = [regex]::Match([string]$action.Arguments, $pattern, [Text.RegularExpressions.RegexOptions]::IgnoreCase)
    return $match.Success -and [int]$match.Groups[1].Value -ge 1 -and [int]$match.Groups[1].Value -le 65535
}

function Get-DashboardTaskPlan([string]$Action, $Task, [string]$Project, [string]$UserSid, [string]$UserName) {
    if ($Task -and -not (Test-DashboardTaskOwnership $Task $Project $UserSid $UserName)) {
        if ($Action -eq 'Status') { return 'Чужая или изменённая задача' }
        throw 'Задача с таким именем не подтверждена как задача этой панели. Изменения запрещены.'
    }
    switch ($Action) {
        'Status' { if ($Task) { return [string]$Task.State }; return 'Не зарегистрирована' }
        'Register' { if ($Task) { throw 'Задача уже зарегистрирована. Сначала удалите остановленную задачу.' }; return 'Register' }
        'Remove' {
            if (-not $Task) { return 'None' }
            if ($Task.State -eq 'Running') { throw 'Сначала остановите фоновую панель штатным способом.' }
            return 'Remove'
        }
        default { throw 'Неизвестное действие.' }
    }
}
