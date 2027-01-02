param(
    [switch]$Force,
    [switch]$CheckOnly,
    [switch]$WaitForBot,
    [switch]$Restart,
    [string]$ExpectedSha
)

$ErrorActionPreference = 'Stop'
$Repo = 'koka7036-cyber/steam-cart-bot-v2'
$Branch = 'main'
$Root = [IO.Path]::GetFullPath($PSScriptRoot)
$Log = Join-Path $Root 'update_bot.log'
$Marker = Join-Path $Root '.bot_update_commit.txt'
$RecoveryMarker = Join-Path $Root '.bot_update_recovery_required'
$Heartbeat = Join-Path $Root 'bot_heartbeat.json'
$suppressRestart = $false
$UpdaterMutex = $null
$UpdaterMutexOwned = $false
$DeploymentMutex = $null
$DeploymentMutexOwned = $false
$CredentialTarget = 'SteamCardsBot-GitHubReadOnly'
$Backup = Join-Path $Root ('backups\update_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
$ApplicationFiles = @(
    'desktop_app.py', 'services/seller_workspace.py', 'services/seller_workspace_ui.py',
    'services/seller_operations.py', 'services/supplier_readonly.py', 'services/http_retry.py',
    'services/builtin_integrations.py', 'services/builtin_plugin_host.py',
    'services/seller_messages_ui.py', 'services/seller_plugin_service.py', 'services/seller_plugins_ui.py',
    'funpay_official_api.py', 'services/funpay_official_bridge.py', 'services/funpay_official_selfcheck.py',
    'services/seller_studio.py', 'services/seller_studio_ui.py', 'services/seller_accounts.py',
    'services/seller_marketplace_reads.py', 'services/seller_telegram_admin.py', 'services/windows_connection_secrets.py',
    'services/playerok_order_scan.py', 'services/seller_browser_acceptance.py', 'services/seller_acceptance.py',
    'services/seller_catalog_refresh.py', 'services/seller_financial_ledger.py', 'services/seller_supplier_catalogs.py',
    'services/playerok_credentials.py', 'services/playerok_key_client.py',
    'admin_help.py', 'admin_assistant.py', 'ai_consultant.py', 'buyer_consultant.py', 'local_ai.py', 'services/local_ai_settings.py', 'dashboard_logs.py', 'automation_pause.py', 'automation_status.py',
    'bot.py', 'catalog_audit.py', 'catalog_wizard.py', 'decimal_limits.py', 'demand_model.py', 'demand_preview.py',
    'financial_analytics.py', 'financial_expenses.py', 'financial_preview.py', 'inventory_turnover.py', 'funpay_orders.py', 'funpay_risk.py',
    'integrations/__init__.py', 'integrations/funpay_cardinal/__init__.py',
    'integrations/funpay_cardinal/steam_cart_bridge.py',
    'heartbeat.py', 'inventory_stock_adapter.py', 'log_redaction.py', 'low_stock_alerts.py', 'market_history.py',
    'listing_preview.py', 'listing_snapshots.py', 'market_model.py', 'market_preview.py', 'notifications.py', 'order_parser.py', 'pricing_dashboard.py', 'pricing_scheduler.py', 'platform_pricing_preview.py',
    'playerok_listing_status.py', 'playerok_monitor.py', 'playerok_notifications.py', 'playerok_orders.py', 'plugin_manager.py', 'plugin_preview.py', 'plugin_registry.py',
    'product_catalog.py', 'product_faq.py', 'product_model.py', 'profit_model.py', 'pricing_model.py', 'purchase_preview.py',
    'purchase_preview_text.py', 'replenishment_model.py', 'replenishment_preview.py',
    'risk_control.py', 'runtime_backup.py', 'runtime/__init__.py', 'runtime/backup_recovery_proof.py',
    'runtime/backup_run_status.py', 'runtime/health_service.py', 'runtime/store_backup_service.py',
    'runtime/process_guards.py', 'runtime/store_operation_gate.py', 'runtime/emergency_stop.py',
    'runtime/update_service.py', 'runtime_paths.py', 'sales_analytics.py',
    'run_dashboard.py', 'dashboard_local.py', 'dashboard_demo.py', 'dashboard_service.py', 'scripts/new_windows_dashboard_task.ps1',
    'scripts/manage_windows_dashboard_task.ps1', 'scripts/windows_dashboard_task_policy.ps1',
    'services/dashboard_activity.py',
    'scripts/connect_dashboard_ssh.ps1',
    'scripts/update_signatures.py', 'scripts/run_plugin_events.py', 'scripts/inspect_gengine_catalog.py', 'scripts/fetch_gengine_catalog.py',
    'services/__init__.py', 'services/platform_pricing_http.py', 'services/dashboard_systemd_notify.py', 'services/plugin_staging.py', 'services/plugin_settings.py', 'services/gengine_catalog_reader.py', 'services/gengine_readonly_catalog.py', 'services/gengine_snapshot_library.py', 'services/gengine_sources.py', 'services/littlefox_snapshots.py', 'services/supplier_snapshot_backup.py', 'services/gengine_catalog_preview.py', 'services/gengine_catalog_staging.py', 'services/plugin_publisher_trust.py', 'services/plugin_event_replay.py', 'services/plugin_event_projection.py', 'services/plugin_subscriptions.py', 'services/plugin_wasm_runner.py', 'services/plugin_wasm_worker.py', 'services/funpay_order_service.py', 'services/funpay_service.py', 'services/funpay_listing_reader.py', 'services/funpay_reply_preview.py', 'services/funpay_chat_reader.py', 'services/funpay_inbox_index.py',
    'services/listing_draft_journal.py', 'services/listing_observations.py', 'services/listing_backup.py', 'services/seller_state_backup.py', 'services/backup_order_links.py',
    'services/listing_backup_panel.py',
    'services/pricing_listing_reconciliation.py', 'services/pricing_proposal_history.py', 'services/pricing_rules.py', 'services/pricing_schedule.py', 'services/pricing_schedule_runner.py', 'services/listing_rules.py', 'services/listing_storage.py', 'services/buyer_faq_staging.py',
    'services/catalog_product_editor.py', 'services/catalog_activity_editor.py', 'services/catalog_buyer_details_editor.py', 'services/marketplace_order_adapter.py', 'services/digital_marketplace_binding.py', 'services/digital_binding_editor.py', 'services/digital_order_review.py', 'services/digital_order_demo.py', 'services/digital_review_staging.py',
    'services/funpay_verified_digital.py', 'services/funpay_verified_refund.py', 'services/funpay_order_reader.py', 'services/funpay_reviewed_bindings.py', 'services/funpay_attestation_review.py', 'services/funpay_sales_history.py', 'services/funpay_core_reservation_bridge.py', 'services/funpay_steam_link_dashboard.py', 'services/playerok_verified_digital.py', 'services/digital_order_event_reader.py', 'services/trading_core.py',
    'services/playerok_event_adapter.py', 'services/playerok_chat_reader.py', 'services/playerok_deal_reader.py', 'services/playerok_listing_reader.py', 'services/playerok_reviewed_quantities.py', 'services/playerok_listing_quantities.py', 'services/sqlite_trading_store.py',
    'services/sqlite_trading_read_model.py', 'services/dashboard_order_read_model.py', 'services/funpay_candidate_preview.py',
    'services/supplier_azure_key_vault.py', 'services/supplier_systemd_credentials.py', 'services/supplier_vault_runtime.py', 'services/manual_digital_stock.py',
    'services/sqlite_task_queue.py', 'services/trading_recovery.py',
    'services/playerok_inbox_consumer.py', 'services/playerok_steam_reservation.py', 'services/playerok_steam_runtime.py', 'services/playerok_steam_preview.py', 'services/steam_legacy_core_filter.py', 'services/funpay_inbox_consumer.py', 'services/funpay_core_outbox.py', 'services/playerok_deal_history.py',
    'services/playerok_inbox_worker.py',
    'services/marketplace_inbox_worker.py', 'services/funpay_reconciliation_runtime.py',
    'services/steam_account_inventory.py', 'services/steam_asset_identity.py',
    'services/asf_command_center.py', 'services/asf_plugin_evidence.py', 'services/asf_plugin_update_plan.py', 'services/asf_plugin_rollback.py', 'services/asf_plugin_archive_review.py', 'services/asf_plugin_bundle_review.py', 'services/asf_plugin_rollback_lab.py', 'services/asf_dashboard_profiles.py', 'services/asf_read_only_client.py', 'services/asf_remote_instances.py', 'services/asf_remote_store.py',
    'services/steam_asf_inventory_adapter.py',
    'services/steam_profile_snapshot_source.py',
    'services/steam_profile_delivery.py', 'services/steam_recipient_evidence.py',
    'services/steam_reserved_session.py', 'services/steam_web_identity.py',
    'services/steam_inventory_warehouse_import.py',
    'services/steam_stock_import_dashboard.py',
    'services/steam_session_registry.py', 'services/steam_account_service.py',
    'services/steam_session_file_source.py',
    'services/steam_account_routing.py', 'services/steam_account_metadata.py',
    'services/steam_inventory_reservation_adapter.py',
    'services/steam_product_mapping.py',
    'services/steam_set_product_rules.py', 'services/steam_listing_capacity.py',
    'services/supplier_delivery_vault.py', 'services/steam_stock_sandbox.py', 'services/delivery_material_adapter.py', 'services/delivery_execution.py', 'services/delivery_plan.py', 'services/delivery_plan_read_model.py', 'services/checked_delivery.py', 'services/local_shop_sandbox.py', 'services/shop_sandbox_scenarios.py', 'services/manual_delivery_reconciliation.py', 'services/shop_sandbox_playground.py', 'services/shop_sandbox_suppliers.py',
    'services/steam_mapping_preview.py', 'services/steam_move_preview.py', 'services/steam_route_advisory.py',
    'services/steam_offer_service.py', 'services/steam_service.py',
    'services/steam_trade_transport.py', 'services/steam_profile_trade_transport.py',
    'services/steam_trade_adapter.py',
    'services/steam_trade_response.py',
    'services/steam_account_inventory_projection.py',
    'services/steam_funpay_history.py',
    'services/steam_profile_import.py', 'services/steam_profile_drafts.py', 'services/asf_log_diagnostics.py',
    'services/asf_installations.py', 'services/asf_lifecycle.py', 'services/asf_runtime_requirements.py',
    'services/asf_windows_host.py', 'services/dotnet_runtime_diagnostics.py',
    'services/legacy_migration_audit.py',
    'steam_accounts.py', 'steam_asf.py', 'steam_inventory.py', 'stock_model.py',
    'stock_thresholds.py', 'storefront_preview.py', 'supplier_http.py',
    'supplier_littlefox_http.py', 'supplier_model.py', 'supplier_retry_after.py',
    'supplier_purchase.py', 'supplier_purchase_journal.py',
    'supplier_health.py', 'supplier_preview.py', 'services/supplier_health_monitor.py',
    'services/admin_report_period.py', 'services/financial_report_export.py', 'services/financial_delivery_reconciliation.py', 'services/supplier_catalog_staging.py', 'services/supplier_catalog_report.py', 'services/supplier_mapping_store.py', 'services/supplier_littlefox_staging.py', 'services/supplier_listing_drafts.py', 'services/supplier_listing_batch.py', 'services/listing_publication_plan.py', 'services/listing_stock_sync.py', 'services/listing_other_stock.py',
    'system_status.py', 'local_system_status.py', 'backup_verification.py',
    'telegram_handler_checks.py', 'web_dashboard.py',
    'watchdog_model.py', 'watchdog_runner.py', 'watchdog_status.py'
)

$DeploymentFiles = @($ApplicationFiles + @(
            'docs/RUNTIME_BACKUP_RESTORE.md',
            'run_bot.ps1', 'start.bat', 'update_bot.ps1',
            'requirements.txt', 'requirements-playerok.txt', 'requirements-playerok-key.txt',
            'configure_playerok.bat', 'configure_playerok.ps1', 'configure_playerok_key.ps1',
            'install_autostart.ps1', 'setup_windows.ps1',
            'requirements-runtime-lock.txt',
            'toggle_autostart_task.ps1', 'repair_updater.bat'
))

# Azure lock requirements-supplier-azure-lock.txt не входит в стандартный Windows runtime.
$RequiredDeploymentFiles = @($ApplicationFiles + @(
    'docs/RUNTIME_BACKUP_RESTORE.md',
    'requirements-runtime-lock.txt',
    'start.bat', 'run_bot.ps1', 'update_bot.ps1'
))


function Write-UpdateLog([string]$Message) {
    $line = '[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Add-Content -LiteralPath $Log -Value $line -Encoding UTF8
    Write-Host $line
}

function Restore-CardBotFiles(
    [string]$InstallRoot,
    [string]$BackupRoot,
    [string[]]$Paths,
    [hashtable]$PreExisting
) {
    $failedPaths = @()
    foreach ($relative in $Paths) {
        try {
            $target = Join-Path $InstallRoot $relative
            $backupTarget = Join-Path $BackupRoot $relative
            if ($PreExisting[$relative]) {
                if (-not (Test-Path -LiteralPath $backupTarget -PathType Leaf)) {
                    throw 'Required backup file is missing.'
                }
                Copy-Item -LiteralPath $backupTarget -Destination $target -Force
            } elseif (Test-Path -LiteralPath $target -PathType Leaf) {
                Remove-Item -LiteralPath $target -Force
            }
        } catch {
            $failedPaths += $relative
        }
    }
    return $failedPaths
}

function Backup-CardBotFiles(
    [string]$InstallRoot,
    [string]$BackupRoot,
    [string[]]$Paths
) {
    $preExisting = @{}
    foreach ($relative in $Paths) {
        $target = Join-Path $InstallRoot $relative
        $preExisting[$relative] = Test-Path -LiteralPath $target -PathType Leaf
        if ($preExisting[$relative]) {
            $backupTarget = Join-Path $BackupRoot $relative
            $backupParent = Split-Path -Parent $backupTarget
            New-Item -ItemType Directory -Path $backupParent -Force | Out-Null
            Copy-Item -LiteralPath $target -Destination $backupTarget -Force
            $sourceHash = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
            $backupHash = (Get-FileHash -LiteralPath $backupTarget -Algorithm SHA256).Hash
            if ($sourceHash -ne $backupHash) {
                throw ('Backup verification failed for ' + $relative)
            }
        }
    }
    return $preExisting
}

function Write-CardBotRevisionMarker([string]$Path, [string]$Revision) {
    $parent = Split-Path -Parent $Path
    $temporary = Join-Path $parent ('.bot_update_commit.' + [guid]::NewGuid().ToString('N') + '.tmp')
    $replacementBackup = $temporary + '.bak'
    try {
        [IO.File]::WriteAllText($temporary, $Revision + [Environment]::NewLine, [Text.Encoding]::ASCII)
        if ([IO.File]::Exists($Path)) {
            [IO.File]::Replace($temporary, $Path, $replacementBackup)
        } else {
            [IO.File]::Move($temporary, $Path)
        }
    } finally {
        foreach ($temporaryPath in @($temporary, $replacementBackup)) {
            if (Test-Path -LiteralPath $temporaryPath -PathType Leaf) {
                Remove-Item -LiteralPath $temporaryPath -Force
            }
        }
    }
}

function Enter-CardBotDeploymentMutex {
    $mutex = New-Object System.Threading.Mutex($false, 'Local\CardBotDeploymentGuard')
    $owned = $false
    try {
        try {
            $owned = $mutex.WaitOne(0)
        } catch [System.Threading.AbandonedMutexException] {
            $owned = $true
        }
        if (-not $owned) {
            throw 'Bot is starting or running; update stopped before backup or file replacement.'
        }
        return $mutex
    } catch {
        if (-not $owned) { $mutex.Dispose() }
        throw
    }
}

function Exit-CardBotDeploymentMutex {
    if ($script:DeploymentMutex -and $script:DeploymentMutexOwned) {
        try {
            $script:DeploymentMutex.ReleaseMutex()
        } finally {
            $script:DeploymentMutexOwned = $false
            $script:DeploymentMutex.Dispose()
            $script:DeploymentMutex = $null
        }
    }
}

function Get-BotProcesses {
    try {
        $allProcesses = @(Get-CimInstance Win32_Process -ErrorAction Stop)
    } catch {
        throw 'Could not safely enumerate Windows processes; updater is blocked.'
    }
    $pythonProcesses = @($allProcesses | Where-Object { $_.Name -match '^python(w)?\.exe$' })
    $processes = @($pythonProcesses | Where-Object {
        $_.CommandLine -and $_.CommandLine -match 'bot\.py'
    })
    # If Windows hides a Python command line, it is not safe to assume that
    # the process is unrelated to the bot; block updates until it is identified.
    $processes += @($pythonProcesses | Where-Object { -not $_.CommandLine })
    # CIM command lines can be unavailable without elevation. The heartbeat PID
    # can still identify the bot when Windows exposes that Python process.
    if (Test-Path -LiteralPath $Heartbeat -PathType Leaf) {
        try {
            $heartbeat = Get-Content -LiteralPath $Heartbeat -Raw -ErrorAction Stop | ConvertFrom-Json
            $heartbeatPid = [int]$heartbeat.pid
            $heartbeatProcess = Get-Process -Id $heartbeatPid -ErrorAction SilentlyContinue
            if ($heartbeatPid -gt 0 -and $heartbeatProcess -and $heartbeatProcess.ProcessName -match '^pythonw?$') {
                if (-not @($processes | Where-Object { [int]$_.ProcessId -eq $heartbeatPid })) {
                    $processes += [pscustomobject]@{ ProcessId = $heartbeatPid; Name = 'heartbeat-bot.exe'; CommandLine = 'heartbeat identity' }
                }
            }
        } catch {
            # A missing or malformed heartbeat is handled by the existing
            # updater integrity/runtime checks; it must not crash detection.
        }
    }
    return @($processes)
}

function Assert-CardBotWorkingTreeSafe(
    [string]$Path,
    [switch]$Force,
    [switch]$CheckOnly
) {
    if ($Force -or $CheckOnly -or -not (Test-Path -LiteralPath (Join-Path $Path '.git'))) {
        return
    }
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        throw 'Git is unavailable; the local working tree cannot be checked safely.'
    }
    try {
        $changes = @(git -C $Path status --porcelain --untracked-files=all 2>$null)
    } catch {
        throw 'Could not inspect the local Git working tree safely.'
    }
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not inspect the local Git working tree safely.'
    }
    if (@($changes | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) }).Count -gt 0) {
        throw 'Local working tree has uncommitted changes; update stopped before deployment. Preserve or review them before updating.'
    }
}

function Get-CardBotGitBlobShaFromBytes {
    param([Parameter(Mandatory = $true)][byte[]]$Bytes)

    $header = [Text.Encoding]::UTF8.GetBytes(('blob {0}' -f $Bytes.Length) + [char]0)
    $payload = New-Object byte[] ($header.Length + $Bytes.Length)
    try {
        [Buffer]::BlockCopy($header, 0, $payload, 0, $header.Length)
        [Buffer]::BlockCopy($Bytes, 0, $payload, $header.Length, $Bytes.Length)
        $sha1 = [Security.Cryptography.SHA1]::Create()
        try {
            return ([BitConverter]::ToString($sha1.ComputeHash($payload))).Replace('-', '').ToLowerInvariant()
        } finally {
            $sha1.Dispose()
        }
    } finally {
        [Array]::Clear($payload, 0, $payload.Length)
    }
}

function Get-CardBotGitBlobSha {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [switch]$NormalizeLineEndings
    )

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $null
    }

    $bytes = [IO.File]::ReadAllBytes($Path)
    try {
        if ($NormalizeLineEndings) {
            $normalized = New-Object System.Collections.Generic.List[byte]
            for ($index = 0; $index -lt $bytes.Length; $index++) {
                if ($bytes[$index] -eq 13 -and $index + 1 -lt $bytes.Length -and $bytes[$index + 1] -eq 10) {
                    continue
                }
                $normalized.Add($bytes[$index])
            }
            $bytes = $normalized.ToArray()
        }
        return Get-CardBotGitBlobShaFromBytes -Bytes $bytes
    } finally {
        [Array]::Clear($bytes, 0, $bytes.Length)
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
            $normalizedSha = Get-CardBotGitBlobSha -Path $localPath -NormalizeLineEndings
            if ($normalizedSha -eq $expectedSha) {
                $localSha = $normalizedSha
            }
        }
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
    $UpdaterMutex = New-Object System.Threading.Mutex($false, 'Local\SteamCartBotV2Updater')
    try {
        $UpdaterMutexOwned = $UpdaterMutex.WaitOne(0)
    } catch [System.Threading.AbandonedMutexException] {
        # The prior updater exited unexpectedly. Ownership is granted; continue
        # only after taking over its abandoned serialization lock.
        $UpdaterMutexOwned = $true
    }
    if (-not $UpdaterMutexOwned) {
        $suppressRestart = $true
        throw 'Another updater instance is already running. No deployment was started.'
    }

    if (Test-Path -LiteralPath $RecoveryMarker) {
        $suppressRestart = $true
        throw 'A previous update left a recovery marker. Automatic deployment is blocked.'
    }
    Assert-CardBotWorkingTreeSafe -Path $Root -Force:$Force -CheckOnly:$CheckOnly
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

    $treeUrl = 'https://api.github.com/repos/{0}/git/trees/{1}?recursive=1' -f $Repo, $remoteSha
    $treeResponse = Invoke-RestMethod -Uri $treeUrl -Headers $headers -TimeoutSec 25
    if ($treeResponse.truncated) {
        throw 'GitHub commit tree response was truncated; local files cannot be verified safely.'
    }
    $remoteTree = @{}
    foreach ($entry in @($treeResponse.tree)) {
        if ($entry.type -eq 'blob' -and $entry.path -and $entry.sha) {
            $remoteTree[[string]$entry.path] = [string]$entry.sha
        }
    }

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

        $py = Get-Command py -ErrorAction SilentlyContinue
        if (-not $py) {
            throw 'Python Launcher py.exe was not found. Installed files were not changed.'
        }
        & py -3 -m compileall -q $source.FullName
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

        # The Python runtime owns this same mutex. Acquiring it here closes the
        # process-check/startup race before backup or file replacement begins.
        $DeploymentMutex = Enter-CardBotDeploymentMutex
        $DeploymentMutexOwned = $true
        New-Item -ItemType Directory -Path $Backup -Force | Out-Null
        $preExisting = Backup-CardBotFiles -InstallRoot $Root -BackupRoot $Backup -Paths $available
        New-Item -ItemType File -LiteralPath $RecoveryMarker -ErrorAction Stop | Out-Null

        try {
            foreach ($relative in $available) {
                $target = Join-Path $Root $relative
                $targetParent = Split-Path -Parent $target
                if (-not (Test-Path -LiteralPath $targetParent -PathType Container)) {
                    New-Item -ItemType Directory -Path $targetParent -Force | Out-Null
                }
                Copy-Item -LiteralPath (Join-Path $source.FullName $relative) -Destination $target -Force
            }

            $installedIntegrity = Test-CardBotTreeIntegrity -Root $Root -Paths $available -RequiredPaths $RequiredDeploymentFiles -RemoteTree $remoteTree
            if (-not $installedIntegrity.IsValid) {
                throw ('Installed files failed GitHub integrity verification: ' + $installedIntegrity.Reason)
            }

            Write-CardBotRevisionMarker -Path $Marker -Revision $remoteSha
        } catch {
            $updateFailure = $_
            $rollbackErrors = @(Restore-CardBotFiles -InstallRoot $Root -BackupRoot $Backup -Paths $available -PreExisting $preExisting)
            if ($rollbackErrors.Count -gt 0) {
                $suppressRestart = $true
                throw ('Rollback incomplete; automatic restart suppressed. Failed paths: ' + ($rollbackErrors -join ', '))
            }
            try {
                Remove-Item -LiteralPath $RecoveryMarker -Force -ErrorAction Stop
            } catch {
                $suppressRestart = $true
                throw 'Rollback completed but the recovery marker could not be cleared; automatic restart suppressed.'
            }
            throw $updateFailure
        }

        try {
            Remove-Item -LiteralPath $RecoveryMarker -Force -ErrorAction Stop
        } catch {
            $suppressRestart = $true
            throw 'Update verified but the recovery marker could not be cleared; automatic restart suppressed.'
        }

        Write-UpdateLog ('Update installed: ' + $remoteSha)
        Write-UpdateLog ('Backup saved: ' + $Backup)
        Write-Output ('UPDATED:' + $remoteSha)

        # Release before the launcher starts a new Python runtime.
        Exit-CardBotDeploymentMutex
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
    # Do not make failure recovery wait behind the updater's own lock.
    Exit-CardBotDeploymentMutex
    if ($Restart -and -not $suppressRestart) {
        $startFile = Join-Path $Root 'start.bat'
        if (Test-Path -LiteralPath $startFile -PathType Leaf) {
            $deadline = (Get-Date).AddSeconds(45)
            while (((Get-BotProcesses).Count -gt 0 -or @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -and $_.CommandLine -match 'run_bot\.ps1' }).Count -gt 0) -and (Get-Date) -lt $deadline) {
                Start-Sleep -Seconds 1
            }
            if ((Get-BotProcesses).Count -eq 0) {
                $previousNonInteractive = $env:CARD_BOT_NONINTERACTIVE
                $env:CARD_BOT_NONINTERACTIVE = '1'
                try {
                    Start-Process -FilePath $env:ComSpec -ArgumentList ('/d /c call "' + $startFile + '"') -WorkingDirectory $Root | Out-Null
                } finally {
                    $env:CARD_BOT_NONINTERACTIVE = $previousNonInteractive
                }
                Write-UpdateLog 'Old installed version restart requested after update failure.'
            }
        }
    }
    exit 1
} finally {
    Exit-CardBotDeploymentMutex
    if ($UpdaterMutex) {
        if ($UpdaterMutexOwned) {
            try {
                $UpdaterMutex.ReleaseMutex()
            } catch {
                Write-UpdateLog ('Updater mutex release failed: ' + $_.Exception.GetType().Name)
            }
        }
        $UpdaterMutex.Dispose()
    }
}
