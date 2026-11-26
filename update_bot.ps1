param(
    [switch]$Force,
    [switch]$CheckOnly,
    [switch]$WaitForBot,
    [switch]$Restart,
    [string]$ExpectedSha
)

$ErrorActionPreference = 'Stop'
if ([Environment]::GetEnvironmentVariable('CARD_BOT_MODE', 'Process') -cne 'production') {
    Write-Output 'ERROR: updater network access is disabled outside production mode.'
    exit 1
}

$Repo = 'koka7036-cyber/steam-cart-bot-v2'
$Branch = 'main'
$Root = [IO.Path]::GetFullPath($PSScriptRoot)
$Log = Join-Path $Root 'update_bot.log'
$Marker = Join-Path $Root '.bot_update_commit.txt'
$CredentialTarget = 'SteamCardsBot-GitHubReadOnly'
$Backup = Join-Path $Root ('backups\update_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
$DeploymentFiles = @(
    'gengine_supplier.py', 'littlefox_supplier.py', 'steam_guard.py',
    'admin_migration.py', 'bot.py', 'asset_release.py', 'asset_release_transactions.py',
    'delivery_lifecycle.py', 'delivery_reconciliation.py', 'funpay_orders.py',
    'offline_recovery.py', 'operation_guard.py', 'order_parser.py',
    'playerok_monitor.py', 'playerok_orders.py', 'production_preflight.py', 'runtime_paths.py',
    'product_model.py', 'stock_model.py', 'stock_thresholds.py', 'inventory_stock_adapter.py',
    'product_identity.py',
    'market_model.py',
    'profit_model.py',
    'procurement_dry_run.py',
    'supplier_comparison.py',
    'risk_control.py', 'funpay_risk.py',
    'pricing_model.py',
    'replenishment_model.py',
    'demand_model.py',
    'analytics_report.py',
    'market_history.py',
    'automatic_pause.py',
    'plugin_model.py',
    'supplier_provider.py',
    'marketplace_adapter.py',
    'supervisor_policy.py',
    'status_panel.py',
    'operator_advice.py',
    'state_explainer.py',
    'knowledge_base.py',
    'product_analysis.py',
    'market_analysis.py',
    'buyer_reply.py',
    'reply_review.py',
    'advice_audit.py',
    'advice_audit_chain.py',
    'advice_confidence.py',
    'advice_routing.py',
    'advice_redaction.py',
    'advice_input_safety.py',
    'advice_context.py',
    'advice_context_gate.py',
    'sales_analytics.py', 'shared_storage_lock.py', 'steam_accounts.py', 'steam_inventory.py',
    'run_bot.ps1', 'start.bat', 'update_bot.ps1',
    'requirements.txt', 'requirements-playerok.txt',
    'configure_playerok.bat', 'configure_playerok.ps1',
    'install_autostart.ps1', 'setup_windows.ps1',
    'toggle_autostart_task.ps1', 'repair_updater.bat'
)

$RequiredDeploymentFiles = @(
    'gengine_supplier.py', 'littlefox_supplier.py', 'steam_guard.py',
    'admin_migration.py', 'bot.py', 'asset_release.py', 'asset_release_transactions.py',
    'delivery_lifecycle.py', 'delivery_reconciliation.py', 'funpay_orders.py',
    'offline_recovery.py', 'operation_guard.py', 'order_parser.py',
    'playerok_monitor.py', 'playerok_orders.py', 'production_preflight.py', 'runtime_paths.py',
    'product_model.py', 'stock_model.py', 'stock_thresholds.py', 'inventory_stock_adapter.py',
    'product_identity.py',
    'market_model.py',
    'profit_model.py',
    'procurement_dry_run.py',
    'supplier_comparison.py',
    'risk_control.py', 'funpay_risk.py',
    'pricing_model.py',
    'replenishment_model.py',
    'demand_model.py',
    'analytics_report.py',
    'market_history.py',
    'automatic_pause.py',
    'plugin_model.py',
    'supplier_provider.py',
    'marketplace_adapter.py',
    'supervisor_policy.py',
    'status_panel.py',
    'operator_advice.py',
    'state_explainer.py',
    'knowledge_base.py',
    'product_analysis.py',
    'market_analysis.py',
    'buyer_reply.py',
    'reply_review.py',
    'advice_audit.py',
    'advice_audit_chain.py',
    'advice_confidence.py',
    'advice_routing.py',
    'advice_redaction.py',
    'advice_input_safety.py',
    'advice_context.py',
    'advice_context_gate.py',
    'sales_analytics.py', 'shared_storage_lock.py', 'steam_accounts.py', 'steam_inventory.py',
    'run_bot.ps1', 'start.bat', 'update_bot.ps1', 'requirements.txt',
    'requirements-playerok.txt', 'configure_playerok.bat',
    'configure_playerok.ps1', 'install_autostart.ps1', 'setup_windows.ps1',
    'toggle_autostart_task.ps1', 'repair_updater.bat'
)


function Write-UpdateLog([string]$Message) {
    $line = '[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Add-Content -LiteralPath $Log -Value $line -Encoding UTF8
    Write-Host $line
}

function Get-BotProcesses {
    return @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -and $_.CommandLine -match 'bot\.py'
    })
}

function Get-CardBotGitBlobSha {
    param([Parameter(Mandatory = $true)][string]$Path)

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $null
    }

    $bytes = [IO.File]::ReadAllBytes($Path)
    $header = [Text.Encoding]::UTF8.GetBytes(('blob {0}' -f $bytes.Length) + [char]0)
    $payload = New-Object byte[] ($header.Length + $bytes.Length)
    [Buffer]::BlockCopy($header, 0, $payload, 0, $header.Length)
    [Buffer]::BlockCopy($bytes, 0, $payload, $header.Length, $bytes.Length)

    $sha1 = [Security.Cryptography.SHA1]::Create()
    try {
        return ([BitConverter]::ToString($sha1.ComputeHash($payload))).Replace('-', '').ToLowerInvariant()
    } finally {
        $sha1.Dispose()
        [Array]::Clear($bytes, 0, $bytes.Length)
        [Array]::Clear($payload, 0, $payload.Length)
    }
}

function Get-CardBotRemoteTree {
    param(
        [Parameter(Mandatory = $true)][string]$CommitSha,
        [Parameter(Mandatory = $true)][hashtable]$Headers
    )

    $commitUrl = 'https://api.github.com/repos/{0}/commits/{1}' -f $Repo, $CommitSha
    $commit = Invoke-RestMethod -Uri $commitUrl -Headers $Headers -TimeoutSec 25
    $treeSha = [string]$commit.commit.tree.sha
    if ($treeSha -notmatch '^[0-9a-f]{40}$') {
        throw 'Could not verify the installed revision tree; no files were changed.'
    }

    $treeUrl = 'https://api.github.com/repos/{0}/git/trees/{1}?recursive=1' -f $Repo, $treeSha
    $response = Invoke-RestMethod -Uri $treeUrl -Headers $Headers -TimeoutSec 25
    if ($response.truncated) {
        throw 'Installed revision tree response was truncated; no files were changed.'
    }
    $tree = @{}
    foreach ($entry in @($response.tree)) {
        if ($entry.type -eq 'blob' -and $entry.path -and $entry.sha) {
            $tree[[string]$entry.path] = [string]$entry.sha
        }
    }
    return $tree
}

function Test-LocalDeploymentFilesUnmodified {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string[]]$Paths,
        [Parameter(Mandatory = $true)][hashtable]$BaselineTree,
        [Parameter(Mandatory = $true)][hashtable]$CurrentTree
    )

    foreach ($relative in $Paths) {
        $localPath = Join-Path $Root $relative
        $exists = Test-Path -LiteralPath $localPath -PathType Leaf
        $wasTracked = $BaselineTree.ContainsKey($relative)
        if ($wasTracked -and -not $exists) {
            return [pscustomobject]@{
                IsValid = $false
                Reason = ('A tracked deployment file is missing locally: ' + $relative)
            }
        }
        if (-not $exists) {
            continue
        }

        $localHash = Get-CardBotGitBlobSha -Path $localPath
        $expectedHash = $null
        if ($wasTracked) {
            $expectedHash = [string]$BaselineTree[$relative]
        } elseif ($CurrentTree.ContainsKey($relative)) {
            $expectedHash = [string]$CurrentTree[$relative]
        }
        if (-not $expectedHash -or $localHash -ne $expectedHash) {
            return [pscustomobject]@{
                IsValid = $false
                Reason = ('A local deployment file differs from its verified baseline: ' + $relative)
            }
        }
    }

    return [pscustomobject]@{
        IsValid = $true
        Reason = ''
    }
}

function Test-CardBotTreeIntegrity {
    param(
        [Parameter(Mandatory = $true)][string]$Root,
        [Parameter(Mandatory = $true)][string[]]$Paths,
        [Parameter(Mandatory = $true)][string[]]$RequiredPaths,
        [Parameter(Mandatory = $true)][hashtable]$RemoteTree
    )

    foreach ($relative in $RequiredPaths) {
        if (-not $RemoteTree.ContainsKey($relative)) {
            return [pscustomobject]@{
                IsValid = $false
                Reason = ('GitHub commit tree is missing required file: ' + $relative)
            }
        }
    }

    foreach ($relative in $Paths) {
        $expectedSha = [string]$RemoteTree[$relative]
        if ([string]::IsNullOrWhiteSpace($expectedSha)) {
            continue
        }

        $localPath = Join-Path $Root $relative
        if (-not (Test-Path -LiteralPath $localPath -PathType Leaf)) {
            return [pscustomobject]@{
                IsValid = $false
                Reason = ('Local deployment file is missing: ' + $relative)
            }
        }

        $localSha = Get-CardBotGitBlobSha -Path $localPath
        if ($localSha -ne $expectedSha) {
            return [pscustomobject]@{
                IsValid = $false
                Reason = ('Local deployment file differs from the selected GitHub commit: ' + $relative)
            }
        }
    }

    return [pscustomobject]@{
        IsValid = $true
        Reason = ''
    }
}

if (-not ('CardBot.CredentialManager' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
namespace CardBot {
    public static class CredentialManager {
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct CREDENTIAL {
            public UInt32 Flags;
            public UInt32 Type;
            public string TargetName;
            public string Comment;
            public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
            public UInt32 CredentialBlobSize;
            public IntPtr CredentialBlob;
            public UInt32 Persist;
            public UInt32 AttributeCount;
            public IntPtr Attributes;
            public string TargetAlias;
            public string UserName;
        }

        [DllImport("advapi32.dll", EntryPoint = "CredReadW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool CredRead(string target, UInt32 type, UInt32 flags, out IntPtr credentialPtr);

        [DllImport("advapi32.dll", EntryPoint = "CredWriteW", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool CredWrite(ref CREDENTIAL credential, UInt32 flags);

        [DllImport("advapi32.dll", SetLastError = true)]
        private static extern void CredFree(IntPtr buffer);

        public static string Read(string target) {
            IntPtr ptr;
            if (!CredRead(target, 1, 0, out ptr)) return null;
            try {
                CREDENTIAL c = (CREDENTIAL)Marshal.PtrToStructure(ptr, typeof(CREDENTIAL));
                if (c.CredentialBlob == IntPtr.Zero || c.CredentialBlobSize == 0) return null;
                return Marshal.PtrToStringUni(c.CredentialBlob, (int)c.CredentialBlobSize / 2);
            } finally {
                CredFree(ptr);
            }
        }

        public static void Write(string target, string username, string secret) {
            byte[] blob = Encoding.Unicode.GetBytes(secret);
            GCHandle handle = GCHandle.Alloc(blob, GCHandleType.Pinned);
            try {
                CREDENTIAL c = new CREDENTIAL();
                c.Type = 1;
                c.TargetName = target;
                c.UserName = username;
                c.Persist = 2;
                c.CredentialBlobSize = (UInt32)blob.Length;
                c.CredentialBlob = handle.AddrOfPinnedObject();
                if (!CredWrite(ref c, 0)) {
                    throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
                }
            } finally {
                handle.Free();
                Array.Clear(blob, 0, blob.Length);
            }
        }
    }
}
'@
}

try {
    Write-UpdateLog ('Checking GitHub repository {0}, branch {1}' -f $Repo, $Branch)

    $githubToken = ''
    $saveCredential = $false
    if (-not [string]::IsNullOrWhiteSpace($env:GH_TOKEN)) {
        $githubToken = $env:GH_TOKEN
    } elseif (-not [string]::IsNullOrWhiteSpace($env:GITHUB_TOKEN)) {
        $githubToken = $env:GITHUB_TOKEN
    } else {
        try {
            $githubToken = [CardBot.CredentialManager]::Read($CredentialTarget)
        } catch {
            Write-UpdateLog ('Credential Manager read failed: ' + $_.Exception.Message)
        }
    }

    if ([string]::IsNullOrWhiteSpace($githubToken)) {
        if ($env:CARD_BOT_NONINTERACTIVE -eq '1' -or $CheckOnly -and $env:CARD_BOT_NONINTERACTIVE -eq '1') {
            throw 'GitHub token is not saved. Run update_bot.ps1 manually once to register it securely.'
        }
        Write-Host ''
        Write-Host 'Enter a fine-grained read-only GitHub token once. Input is hidden.'
        $secureToken = Read-Host 'GitHub token' -AsSecureString
        if (-not $secureToken -or $secureToken.Length -eq 0) {
            throw 'No GitHub token supplied. No files were changed.'
        }
        $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
        try {
            $githubToken = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
        } finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
        }
        $saveCredential = $true
    }

    $headers = @{
        'User-Agent' = 'SteamCardsBot-Updater'
        'Accept' = 'application/vnd.github+json'
        'Authorization' = 'Bearer ' + $githubToken
    }
    $encodedBranch = [Uri]::EscapeDataString($Branch)
    $commitUrl = 'https://api.github.com/repos/{0}/commits?sha={1}&per_page=1' -f $Repo, $encodedBranch
    try {
        $remoteCommits = Invoke-RestMethod -Uri $commitUrl -Headers $headers -TimeoutSec 25
    } catch {
        if ($saveCredential) {
            throw ('GitHub rejected the token or is unavailable. The new token was NOT saved. ' + $_.Exception.Message)
        }
        throw ('Could not read the latest GitHub commit. ' + $_.Exception.Message)
    }

    $remote = @($remoteCommits) | Select-Object -First 1
    if (-not $remote) {
        throw ('GitHub returned no commits for branch ' + $Branch + '.')
    }
    $remoteSha = [string]$remote.sha
    if ([string]::IsNullOrWhiteSpace($remoteSha) -or $remoteSha -notmatch '^[0-9a-f]{40}$') {
        throw 'GitHub returned an invalid commit SHA.'
    }
    if ($ExpectedSha -and $remoteSha -ne $ExpectedSha) {
        throw 'The main branch changed after the update check. Check for updates again before installing.'
    }

    # Save a newly entered token only after the API accepted it and returned a valid SHA.
    if ($saveCredential) {
        [CardBot.CredentialManager]::Write($CredentialTarget, 'github-readonly', $githubToken)
        Write-UpdateLog 'GitHub token saved in Windows Credential Manager.'
    }

    $remoteTree = Get-CardBotRemoteTree -CommitSha $remoteSha -Headers $headers

    $localSha = ''
    if (Test-Path -LiteralPath $Marker -PathType Leaf) {
        $localSha = (Get-Content -LiteralPath $Marker -Raw -ErrorAction Stop).Trim()
    }

    $localIntegrity = Test-CardBotTreeIntegrity -Root $Root -Paths $DeploymentFiles -RequiredPaths $RequiredDeploymentFiles -RemoteTree $remoteTree
    if (-not $localIntegrity.IsValid) {
        Write-UpdateLog ('Local file integrity check failed: ' + $localIntegrity.Reason)
    }

    if (-not $Force -and $localSha -eq $remoteSha -and $localIntegrity.IsValid) {
        Write-UpdateLog ('Already current and local files match GitHub: ' + $remoteSha)
        Write-Output ('CURRENT:' + $remoteSha)
        exit 0
    }

    if ($CheckOnly) {
        if ($localSha -eq $remoteSha -and -not $localIntegrity.IsValid) {
            Write-UpdateLog ('Repair available for local files at commit ' + $remoteSha)
        } else {
            Write-UpdateLog ('Update available: ' + $remoteSha)
        }
        Write-Output ('UPDATE_AVAILABLE:' + $remoteSha)
        exit 0
    }

    $baselineTree = $remoteTree
    if ($localSha -match '^[0-9a-f]{40}$' -and $localSha -ne $remoteSha) {
        $baselineTree = Get-CardBotRemoteTree -CommitSha $localSha -Headers $headers
    }
    $localChanges = Test-LocalDeploymentFilesUnmodified `
        -Root $Root `
        -Paths $DeploymentFiles `
        -BaselineTree $baselineTree `
        -CurrentTree $remoteTree
    if (-not $localChanges.IsValid) {
        throw ('Local changes were preserved; update stopped before installation: ' + $localChanges.Reason)
    }

    if ($WaitForBot) {
        $deadline = (Get-Date).AddSeconds(120)
        while ((Get-BotProcesses).Count -gt 0 -and (Get-Date) -lt $deadline) {
            Start-Sleep -Seconds 1
        }
    }

    $runningBots = Get-BotProcesses
    if ($runningBots.Count -gt 0) {
        throw 'Bot is still running. Stop it before updating; installed files were not changed.'
    }

    $tempRoot = Join-Path $env:TEMP ('cardbot_update_' + [guid]::NewGuid().ToString('N'))
    $extractRoot = Join-Path $tempRoot 'source'
    New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null

    try {
        $zipPath = Join-Path $tempRoot 'source.zip'
        $zipUrl = 'https://codeload.github.com/{0}/zip/{1}' -f $Repo, $remoteSha
        Invoke-WebRequest -Uri $zipUrl -OutFile $zipPath -Headers @{
            'User-Agent' = 'SteamCardsBot-Updater'
            'Authorization' = 'Bearer ' + $githubToken
        } -TimeoutSec 90

        Expand-Archive -LiteralPath $zipPath -DestinationPath $extractRoot -Force
        $source = Get-ChildItem -LiteralPath $extractRoot -Directory | Select-Object -First 1
        if (-not $source) {
            throw 'Downloaded GitHub archive has no source directory.'
        }

        $available = @($DeploymentFiles | Where-Object {
            Test-Path -LiteralPath (Join-Path $source.FullName $_) -PathType Leaf
        })
        foreach ($required in $RequiredDeploymentFiles) {
            if ($available -notcontains $required) {
                throw ('Archive is missing required file: ' + $required)
            }
        }
        if ($available.Count -ne $DeploymentFiles.Count) {
            throw 'The downloaded archive is missing deployment files; installed files were not changed.'
        }

        $pythonCommand = Join-Path $PSScriptRoot '.venv312\Scripts\python.exe'
        $pythonArguments = @()
        if (-not (Test-Path -LiteralPath $pythonCommand -PathType Leaf)) {
            $pythonCommand = 'py'
            $pythonArguments = @('-3')
        }
        $py = Get-Command $pythonCommand -ErrorAction SilentlyContinue
        if (-not $py) {
            throw 'Python Launcher py.exe was not found. Installed files were not changed.'
        }
        & $pythonCommand @pythonArguments -m compileall -q $source.FullName
        if ($LASTEXITCODE -ne 0) {
            throw 'Python compile check failed. Installed files were not changed.'
        }

        $psFiles = @($available | Where-Object { $_ -like '*.ps1' })
        foreach ($relative in $psFiles) {
            $candidate = Join-Path $source.FullName $relative
            $tokens = $null
            $parseErrors = $null
            [System.Management.Automation.Language.Parser]::ParseFile($candidate, [ref]$tokens, [ref]$parseErrors) | Out-Null
            if ($parseErrors.Count -gt 0) {
                throw ('PowerShell parser check failed for ' + $relative + ': ' + $parseErrors[0].Message)
            }
        }

        New-Item -ItemType Directory -Path $Backup -Force | Out-Null
        $preExisting = @{}
        foreach ($relative in $available) {
            $target = Join-Path $Root $relative
            $preExisting[$relative] = Test-Path -LiteralPath $target -PathType Leaf
            if ($preExisting[$relative]) {
                $backupTarget = Join-Path $Backup $relative
                $backupParent = Split-Path -Parent $backupTarget
                New-Item -ItemType Directory -Path $backupParent -Force | Out-Null
                Copy-Item -LiteralPath $target -Destination $backupTarget -Force
            }
        }

        try {
            foreach ($relative in $available) {
                Copy-Item -LiteralPath (Join-Path $source.FullName $relative) -Destination (Join-Path $Root $relative) -Force
            }

            $installedIntegrity = Test-CardBotTreeIntegrity -Root $Root -Paths $available -RequiredPaths $RequiredDeploymentFiles -RemoteTree $remoteTree
            if (-not $installedIntegrity.IsValid) {
                throw ('Installed files failed GitHub integrity verification: ' + $installedIntegrity.Reason)
            }

            $markerTemp = $Marker + '.' + [guid]::NewGuid().ToString('N') + '.tmp'
            [IO.File]::WriteAllText($markerTemp, $remoteSha + [Environment]::NewLine, [Text.Encoding]::ASCII)
            if (Test-Path -LiteralPath $Marker -PathType Leaf) {
                [IO.File]::Replace($markerTemp, $Marker, $null)
            } else {
                [IO.File]::Move($markerTemp, $Marker)
            }
        } catch {
            Write-UpdateLog ('Copy failed; rolling back from ' + $Backup)
            foreach ($relative in $available) {
                $target = Join-Path $Root $relative
                $backupTarget = Join-Path $Backup $relative
                if ($preExisting[$relative] -and (Test-Path -LiteralPath $backupTarget -PathType Leaf)) {
                    Copy-Item -LiteralPath $backupTarget -Destination $target -Force
                } elseif (-not $preExisting[$relative] -and (Test-Path -LiteralPath $target -PathType Leaf)) {
                    Remove-Item -LiteralPath $target -Force
                }
            }
            throw
        }

        Write-UpdateLog ('Update installed: ' + $remoteSha)
        Write-UpdateLog ('Backup saved: ' + $Backup)
        Write-Output ('UPDATED:' + $remoteSha)

        if ($Restart) {
            $startFile = Join-Path $Root 'start.bat'
            $previousNonInteractive = $env:CARD_BOT_NONINTERACTIVE
            $env:CARD_BOT_NONINTERACTIVE = '1'
            try {
                $arguments = '/d /c call "' + $startFile + '"'
                Start-Process -FilePath $env:ComSpec -ArgumentList $arguments -WorkingDirectory $Root | Out-Null
            } finally {
                $env:CARD_BOT_NONINTERACTIVE = $previousNonInteractive
            }
            Write-UpdateLog 'Restart launcher started.'
        }
    } finally {
        if (Test-Path -LiteralPath $tempRoot) {
            Remove-Item -LiteralPath $tempRoot -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
} catch {
    Write-UpdateLog ('UPDATE FAILED: ' + $_.Exception.Message)
    Write-Output ('ERROR:' + $_.Exception.Message)
    exit 1
}
