$ErrorActionPreference = 'Stop'
$script = Join-Path (Split-Path -Parent $PSScriptRoot) 'scripts\connect_dashboard_ssh.ps1'

function Assert-Condition([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

$plan = & $script -HostName 'server.example' -UserName 'operator' -SshPort 2222 -LocalPort 18765 -DashboardPort 8765 -DryRun
Assert-Condition ($plan.Executable -ceq 'ssh') 'Неожиданная команда.'
Assert-Condition ($plan.Url -ceq 'http://127.0.0.1:18765/') 'Неверный локальный адрес.'
$a = @($plan.Arguments)
Assert-Condition ($a[0] -ceq '-F' -and $a[1] -ceq 'none') 'Конфигурация SSH не отключена.'
Assert-Condition ($a -ccontains 'StrictHostKeyChecking=yes') 'Проверка ключа отключена.'
Assert-Condition ($a -ccontains 'UpdateHostKeys=no') 'Обновление ключей не отключено.'
Assert-Condition ($a -ccontains 'BatchMode=yes') 'Интерактивная аутентификация разрешена.'
Assert-Condition ($a -ccontains 'ForwardAgent=no' -and $a -ccontains 'ForwardX11=no') 'Разрешена пересылка агента или X11.'
Assert-Condition ($a -ccontains 'PermitLocalCommand=no' -and $a -ccontains 'ControlMaster=no') 'Разрешена локальная команда или общий сеанс.'
Assert-Condition ($a -ccontains '127.0.0.1:18765:127.0.0.1:8765') 'Неверный проброс.'
Assert-Condition (@($a | Where-Object { $_ -ceq '-L' }).Count -eq 1) 'Лишний локальный проброс.'
Assert-Condition (-not ($a -ccontains '-R') -and -not ($a -ccontains '-D') -and -not ($a -ccontains '-J')) 'Найдены дополнительные пробросы.'
Assert-Condition ($a[-1] -ceq 'server.example' -and $a -ccontains '-N' -and $a -ccontains '-T') 'Неверное назначение.'

foreach ($invalid in @('-oProxyCommand=calc', 'a;whoami', 'user@host', 'host name', 'a..b', '127.1', '999.1.1.1', '[::1]:22', '[::1]', '::1%12', ('host' + [char]10))) {
    $rejected = $false
    try { $null = & $script -HostName $invalid -UserName 'operator' -DryRun } catch { $rejected = $true }
    Assert-Condition $rejected 'Недопустимый сервер принят.'
}
foreach ($invalid in @('-oProxyCommand=calc', 'user@host', 'a b', 'a;whoami', '')) {
    $rejected = $false
    try { $null = & $script -HostName 'server.example' -UserName $invalid -DryRun } catch { $rejected = $true }
    Assert-Condition $rejected 'Недопустимый пользователь принят.'
}
foreach ($port in @(0, 65536, -1)) {
    foreach ($parameter in @('SshPort', 'LocalPort', 'DashboardPort')) {
        $parameters = @{ HostName = 'server.example'; UserName = 'operator'; DryRun = $true }
        $parameters[$parameter] = $port
        $rejected = $false
        try { $null = & $script @parameters } catch { $rejected = $true }
        Assert-Condition $rejected 'Недопустимый порт принят.'
    }
}
$null = & $script -HostName '::1' -UserName 'operator' -DryRun
$null = & $script -HostName '127.0.0.1' -UserName 'operator' -DryRun

# -G только раскрывает конфигурацию OpenSSH и завершает процесс без подключения.
$ssh = Get-Command ssh -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($ssh) {
    $configuration = @(& $ssh.Source -G @a 2>&1 | ForEach-Object { [string]$_ })
    Assert-Condition ($LASTEXITCODE -eq 0) 'OpenSSH не принял параметры.'
    Assert-Condition (@($configuration | Where-Object { $_ -match '^localforward ' }).Count -eq 1) 'Неверное число локальных пробросов.'
    Assert-Condition (@($configuration | Where-Object { $_ -match '^remoteforward |^dynamicforward |^proxycommand |^localcommand ' }).Count -eq 0) 'OpenSSH добавил неявные команды или пробросы.'
    Assert-Condition (@($configuration | Where-Object { $_ -match '^stricthostkeychecking (true|yes)$' }).Count -eq 1) 'Проверка ключа отключена.'
}
Write-Host 'Проверки SSH-туннеля прошли. Сетевое подключение не выполнялось.'
