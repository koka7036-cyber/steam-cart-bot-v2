function Test-DistinctInstalledVersion(
    [string]$InstallerSha256, [string]$PreviousInstallerSha256,
    [string]$ExeSha256, [string]$PreviousExeSha256
) {
    if ($InstallerSha256 -eq $PreviousInstallerSha256) { return $false }
    if ($ExeSha256 -eq $PreviousExeSha256) {
        throw 'Разные установщики содержат одинаковый EXE. Обновление версии не подтверждено.'
    }
    return $true
}
