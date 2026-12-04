$ErrorActionPreference = 'Stop'

$source = Join-Path $PSScriptRoot '..\update_bot.ps1'
$runnerPath = Join-Path $PSScriptRoot '..\run_bot.ps1'
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($source, [ref]$tokens, [ref]$errors)
if ($errors.Count -gt 0) {
    $errors | ForEach-Object { Write-Error $_.Message }
    exit 1
}
$updaterText = [IO.File]::ReadAllText($source)
$workingTreeGuardIndex = $updaterText.IndexOf('Assert-CardBotWorkingTreeSafe -Path $Root')
$credentialReadIndex = $updaterText.IndexOf('$githubToken =')
if ($workingTreeGuardIndex -lt 0 -or $credentialReadIndex -lt 0 -or $workingTreeGuardIndex -gt $credentialReadIndex) {
    throw 'Updater must check local changes before reading credentials or starting deployment.'
}
$runnerTokens = $null
$runnerErrors = $null
[System.Management.Automation.Language.Parser]::ParseFile($runnerPath, [ref]$runnerTokens, [ref]$runnerErrors) | Out-Null
if ($runnerErrors.Count -gt 0) {
    $runnerErrors | ForEach-Object { Write-Error $_.Message }
    exit 1
}

$functionNames = @('Get-BotProcesses', 'Assert-CardBotWorkingTreeSafe', 'Get-CardBotGitBlobShaFromBytes', 'Get-CardBotGitBlobSha', 'Test-CardBotTreeIntegrity', 'Restore-CardBotFiles', 'Backup-CardBotFiles', 'Write-CardBotRevisionMarker', 'Enter-CardBotDeploymentMutex', 'Exit-CardBotDeploymentMutex')
$definitions = $ast.FindAll({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $functionNames -contains $node.Name
}, $true)
$foundNames = @($definitions | ForEach-Object { $_.Name })
foreach ($name in $functionNames) {
    if ($foundNames -notcontains $name) {
        throw "Updater function is missing: $name"
    }
}
$functionSource = ($definitions | ForEach-Object { $_.Extent.Text }) -join [Environment]::NewLine
. ([ScriptBlock]::Create($functionSource))

$deploymentAcquireIndex = $updaterText.IndexOf('$DeploymentMutex = Enter-CardBotDeploymentMutex')
$backupIndex = $updaterText.IndexOf('$preExisting = Backup-CardBotFiles')
$copyIndex = $updaterText.IndexOf('Copy-Item -LiteralPath (Join-Path $source.FullName $relative)')
$releaseIndex = $updaterText.IndexOf('Exit-CardBotDeploymentMutex', $updaterText.IndexOf("Write-Output ('UPDATED:'"))
$restartIndex = $updaterText.IndexOf('if ($Restart)', $releaseIndex)
if ($deploymentAcquireIndex -lt 0 -or $backupIndex -lt 0 -or $copyIndex -lt 0 -or $releaseIndex -lt 0 -or $restartIndex -lt 0 -or
    $deploymentAcquireIndex -gt $backupIndex -or $backupIndex -gt $copyIndex -or $copyIndex -gt $releaseIndex -or $releaseIndex -gt $restartIndex) {
    throw 'Updater must hold the deployment mutex across backup and copy, then release it before restart.'
}

$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ('cardbot-integrity-test-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null
try {
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archivePath = Join-Path $tempRoot 'path-traversal.zip'
    $extractPath = Join-Path $tempRoot 'path-traversal-extract'
    $escapedPath = Join-Path $tempRoot 'escaped.txt'
    $archive = [System.IO.Compression.ZipFile]::Open(
        $archivePath,
        [System.IO.Compression.ZipArchiveMode]::Create
    )
    try {
        $entry = $archive.CreateEntry('../escaped.txt')
        $entryStream = $entry.Open()
        try {
            $writer = New-Object System.IO.StreamWriter($entryStream)
            $writer.Write('synthetic traversal payload')
            $writer.Dispose()
        } finally {
            $entryStream.Dispose()
        }
    } finally {
        $archive.Dispose()
    }
    Expand-Archive -LiteralPath $archivePath -DestinationPath $extractPath -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $escapedPath) {
        throw 'Windows PowerShell archive extraction wrote a traversal entry outside its destination.'
    }

    $gitRoot = Join-Path $tempRoot 'git-root'
    New-Item -ItemType Directory -Path (Join-Path $gitRoot '.git') -Force | Out-Null
    $script:CardBotGitStatusOutput = @()
    $script:CardBotGitExitCode = 0
    function git {
        [CmdletBinding()]
        param([Parameter(ValueFromRemainingArguments = $true)][string[]]$GitArguments)
        $global:LASTEXITCODE = $script:CardBotGitExitCode
        return $script:CardBotGitStatusOutput
    }
    Assert-CardBotWorkingTreeSafe -Path $gitRoot
    $script:CardBotGitStatusOutput = @(' M bot.py', '?? CODEX_PROGRESS.md')
    try {
        Assert-CardBotWorkingTreeSafe -Path $gitRoot
        throw 'Updater allowed a dirty local working tree.'
    } catch {
        if ($_.Exception.Message -notlike 'Local working tree has uncommitted changes*') { throw }
    }
    Assert-CardBotWorkingTreeSafe -Path $gitRoot -CheckOnly
    Assert-CardBotWorkingTreeSafe -Path $gitRoot -Force
    $script:CardBotGitStatusOutput = @()
    $script:CardBotGitExitCode = 1
    try {
        Assert-CardBotWorkingTreeSafe -Path $gitRoot
        throw 'Updater allowed an uninspectable local Git working tree.'
    } catch {
        if ($_.Exception.Message -notlike 'Could not inspect the local Git working tree safely*') { throw }
    }

    $Heartbeat = Join-Path $tempRoot 'bot_heartbeat.json'
    $script:CardBotCimFailure = $false
    $script:CardBotCimProcesses = @()
    function Get-CimInstance {
        [CmdletBinding()]
        param([string]$ClassName)
        if ($script:CardBotCimFailure) { throw 'synthetic WMI failure' }
        return $script:CardBotCimProcesses
    }

    $script:CardBotCimProcesses = @([pscustomobject]@{
        Name = 'python.exe'; ProcessId = 123; CommandLine = 'py -3 bot.py'
    })
    $detectedBot = @(Get-BotProcesses)
    if ($detectedBot.Count -ne 1 -or $detectedBot[0].ProcessId -ne 123) {
        throw 'Updater failed to detect the bot by Python command line.'
    }

    $script:CardBotCimProcesses = @([pscustomobject]@{
        Name = 'python.exe'; ProcessId = 124; CommandLine = $null
    })
    $unidentifiedPython = @(Get-BotProcesses)
    if ($unidentifiedPython.Count -ne 1 -or $unidentifiedPython[0].ProcessId -ne 124) {
        throw 'Updater treated a Python process with an unreadable command line as safe.'
    }

    $script:CardBotCimFailure = $true
    try {
        Get-BotProcesses | Out-Null
        throw 'Updater continued when Windows process enumeration failed.'
    } catch {
        if ($_.Exception.Message -like 'Updater continued*') { throw }
        if ($_.Exception.Message -ne 'Could not safely enumerate Windows processes; updater is blocked.') { throw }
    }

    $filePath = Join-Path $tempRoot 'bot.py'
    [IO.File]::WriteAllText($filePath, ("print('first')" + [Environment]::NewLine), (New-Object System.Text.UTF8Encoding($false)))
    $expectedHash = Get-CardBotGitBlobSha -Path $filePath
    if ($expectedHash -notmatch '^[0-9a-f]{40}$') {
        throw 'Git blob SHA must be a 40-character lowercase SHA-1.'
    }

    $tree = @{ 'bot.py' = $expectedHash }
    $valid = Test-CardBotTreeIntegrity -Root $tempRoot -Paths @('bot.py') -RequiredPaths @('bot.py') -RemoteTree $tree
    if (-not $valid.IsValid) {
        throw ('Identical local file was rejected: ' + $valid.Reason)
    }

    [IO.File]::WriteAllText($filePath, ("print('first')`r`n"), (New-Object System.Text.UTF8Encoding($false)))
    $crlf = Test-CardBotTreeIntegrity -Root $tempRoot -Paths @('bot.py') -RequiredPaths @('bot.py') -RemoteTree $tree
    if (-not $crlf.IsValid) {
        throw ('CRLF checkout was rejected for an LF GitHub blob: ' + $crlf.Reason)
    }

    [IO.File]::WriteAllText($filePath, ("print('changed')" + [Environment]::NewLine), (New-Object System.Text.UTF8Encoding($false)))
    $changed = Test-CardBotTreeIntegrity -Root $tempRoot -Paths @('bot.py') -RequiredPaths @('bot.py') -RemoteTree $tree
    if ($changed.IsValid) {
        throw 'Modified local file was incorrectly accepted as the expected GitHub commit.'
    }

    Remove-Item -LiteralPath $filePath -Force
    $missing = Test-CardBotTreeIntegrity -Root $tempRoot -Paths @('bot.py') -RequiredPaths @('bot.py') -RemoteTree $tree
    if ($missing.IsValid) {
        throw 'Missing required local file was incorrectly accepted.'
    }

    $missingRemote = Test-CardBotTreeIntegrity -Root $tempRoot -Paths @('bot.py') -RequiredPaths @('bot.py') -RemoteTree @{}
    if ($missingRemote.IsValid) {
        throw 'Missing required remote Git tree entry was incorrectly accepted.'
    }

    $installRoot = Join-Path $tempRoot 'install'
    $backupRoot = Join-Path $tempRoot 'backup'
    New-Item -ItemType Directory -Path $installRoot, $backupRoot -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $installRoot 'restored.py'), 'new version')
    [IO.File]::WriteAllText((Join-Path $installRoot 'missing-backup.py'), 'partial update')
    [IO.File]::WriteAllText((Join-Path $installRoot 'new-file.py'), 'new file')
    [IO.File]::WriteAllText((Join-Path $backupRoot 'restored.py'), 'old version')
    $failedPaths = @(Restore-CardBotFiles -InstallRoot $installRoot -BackupRoot $backupRoot `
        -Paths @('restored.py', 'missing-backup.py', 'new-file.py') `
        -PreExisting @{ 'restored.py' = $true; 'missing-backup.py' = $true; 'new-file.py' = $false })
    if ($failedPaths.Count -ne 1 -or $failedPaths[0] -ne 'missing-backup.py') {
        throw ('Rollback did not report the missing backup path: ' + ($failedPaths -join ', '))
    }
    if ([IO.File]::ReadAllText((Join-Path $installRoot 'restored.py')) -ne 'old version') {
        throw 'Rollback did not restore an available backup.'
    }
    if ([IO.File]::ReadAllText((Join-Path $installRoot 'missing-backup.py')) -ne 'partial update') {
        throw 'Rollback unexpectedly modified a path without a backup.'
    }
    if (Test-Path -LiteralPath (Join-Path $installRoot 'new-file.py')) {
        throw 'Rollback did not remove a newly introduced file.'
    }

    $backupInstall = Join-Path $tempRoot 'backup-install'
    $backupTarget = Join-Path $tempRoot 'backup-valid'
    New-Item -ItemType Directory -Path (Join-Path $backupInstall 'nested'), $backupTarget -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $backupInstall 'nested\app.py'), 'installed bytes')
    $preExisting = Backup-CardBotFiles -InstallRoot $backupInstall -BackupRoot $backupTarget -Paths @('nested/app.py', 'new.py')
    if (-not $preExisting['nested/app.py'] -or $preExisting['new.py']) {
        throw 'Backup did not capture the pre-existing deployment map.'
    }
    if ([IO.File]::ReadAllText((Join-Path $backupTarget 'nested\app.py')) -ne 'installed bytes') {
        throw 'Backup did not preserve the installed file bytes.'
    }

    $failedBackupInstall = Join-Path $tempRoot 'backup-failure-install'
    $failedBackupTarget = Join-Path $tempRoot 'backup-failure'
    New-Item -ItemType Directory -Path (Join-Path $failedBackupInstall 'blocked'), $failedBackupTarget -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $failedBackupInstall 'blocked\app.py'), 'must remain installed')
    [IO.File]::WriteAllText((Join-Path $failedBackupTarget 'blocked'), 'not a directory')
    try {
        Backup-CardBotFiles -InstallRoot $failedBackupInstall -BackupRoot $failedBackupTarget -Paths @('blocked/app.py') | Out-Null
        throw 'Backup unexpectedly succeeded with an obstructed destination.'
    } catch {
        if ($_.Exception.Message -like 'Backup unexpectedly succeeded*') { throw }
    }
    if ([IO.File]::ReadAllText((Join-Path $failedBackupInstall 'blocked\app.py')) -ne 'must remain installed') {
        throw 'Installed files changed when backup creation failed.'
    }

    $marker = Join-Path $tempRoot '.bot_update_commit.txt'
    [IO.File]::WriteAllText($marker, "old-revision`n", [Text.Encoding]::ASCII)
    Write-CardBotRevisionMarker -Path $marker -Revision 'new-revision'
    if ([IO.File]::ReadAllText($marker) -ne ("new-revision" + [Environment]::NewLine)) {
        throw 'Atomic revision marker replacement did not install the complete new value.'
    }
    $markerDirectory = Join-Path $tempRoot 'marker-is-directory'
    New-Item -ItemType Directory -Path $markerDirectory -Force | Out-Null
    try {
        Write-CardBotRevisionMarker -Path $markerDirectory -Revision 'must-fail'
        throw 'Revision marker replacement unexpectedly overwrote a directory.'
    } catch {
        if ($_.Exception.Message -like 'Revision marker replacement unexpectedly*') { throw }
    }

    Write-Host 'Updater local integrity, backup, rollback, and marker tests passed.'
} finally {
    if (Test-Path -LiteralPath $tempRoot) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
