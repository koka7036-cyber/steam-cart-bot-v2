[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$HostName,
    [Parameter(Mandatory = $true)]
    [string]$UserName,
    [ValidateRange(1, 65535)]
    [int]$SshPort = 22,
    [ValidateRange(1, 65535)]
    [int]$LocalPort = 8765,
    [ValidateRange(1, 65535)]
    [int]$DashboardPort = 8765,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

# Разрешены DNS-имена, канонические IPv4 и IPv6 без идентификатора зоны.
if ([string]::IsNullOrEmpty($HostName) -or $HostName.Length -gt 253) {
    throw 'Некорректное имя сервера.'
}
$address = $null
if ($HostName.Contains(':')) {
    if ($HostName -notmatch '\A[0-9A-Fa-f:.]+\z' -or
        -not [System.Net.IPAddress]::TryParse($HostName, [ref]$address) -or
        $address.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetworkV6) {
        throw 'Некорректный адрес IPv6.'
    }
}
elseif ($HostName -match '\A[0-9.]+\z') {
    if (-not [System.Net.IPAddress]::TryParse($HostName, [ref]$address) -or
        $address.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork -or
        $address.ToString() -cne $HostName) {
        throw 'Некорректный адрес IPv4.'
    }
}
else {
    foreach ($label in $HostName.Split('.')) {
        if ($label -notmatch '\A[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\z') {
            throw 'Некорректное имя сервера.'
        }
    }
}
if ($UserName -notmatch '\A[A-Za-z_][A-Za-z0-9_.-]{0,63}\z') {
    throw 'Некорректное имя пользователя SSH.'
}

# Не читать ssh_config: он может добавлять команды, прокси и пробросы портов.
# Известные ключи серверов остаются включёнными и не обновляются автоматически.
[string[]]$sshArguments = @(
    '-F', 'none',
    '-N', '-T',
    '-o', 'StrictHostKeyChecking=yes',
    '-o', 'UpdateHostKeys=no',
    '-o', 'CheckHostIP=no',
    '-o', 'BatchMode=yes',
    '-o', 'ForwardAgent=no',
    '-o', 'ForwardX11=no',
    '-o', 'PermitLocalCommand=no',
    '-o', 'ControlMaster=no',
    '-o', 'ExitOnForwardFailure=yes',
    '-o', 'ServerAliveInterval=30',
    '-o', 'ServerAliveCountMax=3',
    '-p', [string]$SshPort,
    '-l', $UserName,
    '-L', "127.0.0.1:$($LocalPort):127.0.0.1:$($DashboardPort)",
    $HostName
)
$url = "http://127.0.0.1:$($LocalPort)/"
if ($DryRun) {
    [pscustomobject]@{
        Executable = 'ssh'
        Arguments = $sshArguments
        Url = $url
    }
    return
}

$ssh = Get-Command ssh -CommandType Application -ErrorAction Stop | Select-Object -First 1
Write-Host "Туннель панели будет доступен по адресу $url"
Write-Host 'Остановить туннель можно сочетанием Ctrl+C.'
& $ssh.Source @sshArguments
if ($LASTEXITCODE -ne 0) {
    throw "SSH завершился с кодом $LASTEXITCODE. Проверьте доступность сервера и известный ключ хоста."
}
