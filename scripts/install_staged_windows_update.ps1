param(
    [Parameter(Mandatory = $true)]
    [string]$ArchivePath,
    [Parameter(Mandatory = $true)]
    [string]$ExpectedSha256,
    [Parameter(Mandatory = $true)]
    [int]$ParentProcessId,
    [switch]$IncludePlayerokSdk
)

$ErrorActionPreference = 'Stop'
try {
    if ($ExpectedSha256 -cnotmatch '^[0-9a-f]{64}$' -or $ParentProcessId -le 0) {
        throw 'Некорректные параметры установки.'
    }
    $root = [System.IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
    $staging = [System.IO.Path]::GetFullPath((Join-Path $root 'var\update-staging'))
    $archive = [System.IO.Path]::GetFullPath($ArchivePath)
    $directory = Split-Path -Parent $archive
    $id = Split-Path -Leaf $directory
    $edition = if ($IncludePlayerokSdk) { 'playerok' } else { 'standard' }
    $name = Split-Path -Leaf $archive
    if ((Split-Path -Parent $directory) -ne $staging -or $id -cnotmatch '^[0-9a-f]{32}$' -or
        $name -cnotmatch ('^SteamCartManager-[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}-' + $edition + '\.zip$')) {
        throw 'Пакет находится вне каталога подготовки или имеет неверную редакцию.'
    }
    foreach ($path in @((Join-Path $root 'var'), $staging, $directory, $archive)) {
        $item = Get-Item -LiteralPath $path -Force
        if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            throw 'Ссылки в пути пакета запрещены.'
        }
    }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $ExpectedSha256) {
        throw 'Контрольная сумма пакета изменилась.'
    }
    $parent = Get-Process -Id $ParentProcessId -ErrorAction SilentlyContinue
    if ($parent -and -not $parent.WaitForExit(90000)) {
        throw 'Панель не закрылась за 90 секунд. Установка отменена.'
    }
    & (Join-Path $PSScriptRoot 'install_windows_app.ps1') -UpdateArchive $archive `
        -ExpectedSha256 $ExpectedSha256 -IncludePlayerokSdk:$IncludePlayerokSdk -PreserveBackups -RequireSignedUpdate
    Write-Host 'Установка завершена. Панель можно открыть снова.'
    exit 0
}
catch {
    Write-Error -ErrorAction Continue $_.Exception.Message
    exit 1
}
