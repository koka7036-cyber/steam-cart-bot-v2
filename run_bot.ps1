param([switch]$PreflightOnly)

$ErrorActionPreference = 'Stop'
$mutex = New-Object System.Threading.Mutex($false, 'Local\CardBotBotSingleInstance')
$held = $false
$exitCode = 23
$pythonCommand = Join-Path $PSScriptRoot '.venv312\Scripts\python.exe'
$pythonArguments = @()
if (-not (Test-Path -LiteralPath $pythonCommand -PathType Leaf)) {
    $pythonCommand = 'py'
    $pythonArguments = @('-3')
}

try {
    try {
        $held = $mutex.WaitOne(0)
    } catch [System.Threading.AbandonedMutexException] {
        $held = $true
    }

    if ($held) {
        $exitCode = 0
        $requiredNames = @('TG_TOKEN', 'STEAM_ID', 'STEAM_LOGIN')
        $missing = @()

        foreach ($name in $requiredNames) {
            $value = [Environment]::GetEnvironmentVariable($name, 'User')
            if ([string]::IsNullOrWhiteSpace($value)) {
                $missing += $name
            } else {
                [Environment]::SetEnvironmentVariable($name, $value, 'Process')
            }
        }

        if ($missing.Count -gt 0 -and -not $PreflightOnly) {
            Write-Host ('[ERROR] Missing required Windows environment variables: ' + ($missing -join ', ')) -ForegroundColor Red
            $exitCode = 2
        } elseif (-not (Get-Command $pythonCommand -ErrorAction SilentlyContinue)) {
            Write-Host '[ERROR] Python Launcher py.exe was not found.' -ForegroundColor Red
            $exitCode = 2
        } else {
            [Environment]::SetEnvironmentVariable('STEAM_PASSWORD', '', 'Process')
            $optionalNames = @('PLAYEROK_TOKEN', 'PLAYEROK_USER_AGENT', 'PLAYEROK_ITEM_1_SET_ID', 'PLAYEROK_ITEM_5_SET_ID', 'LITTLEFOX_API_KEY', 'GENGINE_API_KEY', 'STEAM_MAFILE_PATH')
            foreach ($name in $optionalNames) {
                $value = [Environment]::GetEnvironmentVariable($name, 'User')
                if (-not [string]::IsNullOrWhiteSpace($value)) {
                    [Environment]::SetEnvironmentVariable($name, $value, 'Process')
                }
            }

            # Use the same owner setting in the diagnostic and normal launch.
            if ([string]::IsNullOrWhiteSpace($env:TG_ADMIN_ID)) {
                $adminId = [Environment]::GetEnvironmentVariable('TG_ADMIN_ID', 'User')
                if (-not [string]::IsNullOrWhiteSpace($adminId)) {
                    $env:TG_ADMIN_ID = $adminId
                }
            }

            # Bot-launched checks and updates must never prompt for credentials.
            # The first interactive start.bat run registers the GitHub token once.
            [Environment]::SetEnvironmentVariable('CARD_BOT_NONINTERACTIVE', '1', 'Process')
            Set-Location -LiteralPath $PSScriptRoot

            if ($PreflightOnly) {
                $dataDir = $env:CARDBOT_DATA_DIR
                if ([string]::IsNullOrEmpty($dataDir)) {
                    $dataDir = $PSScriptRoot
                }
                & $pythonCommand @pythonArguments (Join-Path $PSScriptRoot 'production_preflight.py') --project-root $PSScriptRoot --data-dir $dataDir --profile production
                exit $LASTEXITCODE
            }

            do {
                & $pythonCommand @pythonArguments (Join-Path $PSScriptRoot 'bot.py')
                $exitCode = $LASTEXITCODE

                if ($exitCode -eq 43) {
                    Write-Host '[INFO] Telegram requested an update. Stopping bot process is complete.' -ForegroundColor Cyan
                    $requestFile = Join-Path $PSScriptRoot '.bot_update_expected_sha.txt'
                    $expectedSha = ''
                    $updateFailed = $false

                    if (Test-Path -LiteralPath $requestFile -PathType Leaf) {
                        $expectedSha = (Get-Content -LiteralPath $requestFile -Raw -ErrorAction SilentlyContinue).Trim()
                    }

                    if ($expectedSha -match '^[0-9a-f]{40}$') {
                        $updateScript = Join-Path $PSScriptRoot 'update_bot.ps1'
                        Write-Host ('[INFO] Applying verified GitHub commit ' + $expectedSha) -ForegroundColor Cyan
                        & powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $updateScript -WaitForBot -ExpectedSha $expectedSha
                        $updateExitCode = $LASTEXITCODE

                        if ($updateExitCode -ne 0) {
                            Write-Host '[ERROR] Update failed. Bot restart is blocked.' -ForegroundColor Red
                            $updateFailed = $true
                        }
                    } else {
                        Write-Host '[ERROR] Update request SHA is missing or invalid. Bot restart is blocked.' -ForegroundColor Red
                        $updateFailed = $true
                    }

                    if (Test-Path -LiteralPath $requestFile -PathType Leaf) {
                        Remove-Item -LiteralPath $requestFile -Force -ErrorAction SilentlyContinue
                    }

                    if ($updateFailed) {
                        $exitCode = 2
                    } else {
                        $exitCode = 42
                        Start-Sleep -Seconds 2
                    }
                } elseif ($exitCode -eq 42) {
                    Write-Host '[INFO] Telegram requested a normal restart.' -ForegroundColor Cyan
                    Start-Sleep -Seconds 2
                }
            } while ($exitCode -eq 42)
        }
    } else {
        Write-Output 'Bot already running; duplicate launch skipped.'
    }
} finally {
    if ($held) {
        $mutex.ReleaseMutex()
    }
    $mutex.Dispose()
}

exit $exitCode
