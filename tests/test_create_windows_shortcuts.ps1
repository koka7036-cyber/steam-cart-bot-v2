$ErrorActionPreference = 'Stop'

$repositoryRoot = Split-Path -Parent $PSScriptRoot
$shortcutScript = Join-Path $repositoryRoot 'scripts/create_windows_shortcuts.ps1'
$testRoot = Join-Path ([System.IO.Path]::GetTempPath()) ('steamcart-shortcut-test-' + [guid]::NewGuid().ToString('N'))
$installDirectory = Join-Path $testRoot 'install'
$fakeExecutable = Join-Path $installDirectory 'SteamCartManager.exe'
$shortcutDirectory = Join-Path $testRoot 'var\desktop-shortcuts'

New-Item -ItemType Directory -Path $installDirectory -Force | Out-Null
Set-Content -LiteralPath $fakeExecutable -Value 'test-only placeholder' -Encoding utf8

try {
    . (Join-Path $repositoryRoot 'scripts/windows_install_journal.ps1')
    $fakeDesktop = Join-Path $testRoot 'Desktop'
    [IO.Directory]::CreateDirectory($fakeDesktop) | Out-Null
    $blocked = $false
    try { $null = Assert-InstallProjectRoot (Join-Path $fakeDesktop '..\Desktop') @($fakeDesktop) }
    catch { $blocked = $true }
    if (-not $blocked) { throw 'Desktop must be rejected as a project root.' }
    if ((Assert-InstallProjectRoot $testRoot @($fakeDesktop)) -ne $testRoot) {
        throw 'A regular project folder must be accepted.'
    }
    & $shortcutScript -ProjectRoot $testRoot -ProgramPath $fakeExecutable -DataDirectory 'C:\CardBot-Test'
    $notes = Join-Path $shortcutDirectory 'README.md'
    if (-not (Test-Path -LiteralPath $notes -PathType Leaf) -or
        [IO.File]::ReadAllText($notes) -notmatch 'var/desktop-shortcuts') {
        throw 'Missing project shortcut directory description.'
    }
    [IO.File]::WriteAllText($notes, 'keep local notes')
    & $shortcutScript -ProjectRoot $testRoot -ProgramPath $fakeExecutable -DataDirectory 'C:\CardBot-Test'
    if ([IO.File]::ReadAllText($notes) -ne 'keep local notes') {
        throw 'Existing project shortcut notes must be preserved.'
    }

    $links = @(Get-ChildItem -LiteralPath $shortcutDirectory -File -Filter '*.lnk')
    if ($links.Count -ne 4) {
        throw "Expected four project shortcuts after repeated installation, got $($links.Count)."
    }

    if (Get-ChildItem -LiteralPath $shortcutDirectory -File | Where-Object { $_.Name -match '\.backup-' }) {
        throw 'Shortcut backups must not accumulate beside the current shortcuts.'
    }

    $backupDirectory = Join-Path $testRoot 'var\desktop-shortcut-backups'
    if (Test-Path -LiteralPath $backupDirectory) {
        throw 'Unchanged shortcuts must not create backups.'
    }
    $shell = New-Object -ComObject WScript.Shell
    $demoPath = Join-Path $shortcutDirectory 'Steam Cart Manager - Demo.lnk'
    $edited = $shell.CreateShortcut($demoPath)
    $edited.Arguments = '--synthetic-previous-shortcut'
    $edited.Save()
    $previousHash = (Get-FileHash -LiteralPath $demoPath -Algorithm SHA256).Hash
    & $shortcutScript -ProjectRoot $testRoot -ProgramPath $fakeExecutable -DataDirectory 'C:\CardBot-Test'
    $copies = @(Get-ChildItem -LiteralPath $backupDirectory -Directory -Filter 'shortcuts-*')
    if ($copies.Count -ne 1 -or -not (Test-Path -LiteralPath (Join-Path $copies[0].FullName 'README.md'))) {
        throw 'A changed shortcut must have one documented project backup.'
    }
    $savedPath = Join-Path $copies[0].FullName 'Steam Cart Manager - Demo.lnk'
    if ((Get-FileHash -LiteralPath $savedPath -Algorithm SHA256).Hash -ne $previousHash) {
        throw 'The backup must preserve the previous shortcut exactly.'
    }
    & $shortcutScript -ProjectRoot $testRoot -ProgramPath $fakeExecutable -DataDirectory 'C:\CardBot-Test'
    if (@(Get-ChildItem -LiteralPath $backupDirectory -Directory -Filter 'shortcuts-*').Count -ne 1) {
        throw 'Repeated installation must not create duplicate backups.'
    }

    $demo = $shell.CreateShortcut((Join-Path $shortcutDirectory 'Steam Cart Manager - Demo.lnk'))
    $browser = $shell.CreateShortcut((Join-Path $shortcutDirectory 'Steam Cart Manager - Demo Browser.lnk'))
    if ($browser.TargetPath -ne $fakeExecutable -or $browser.Arguments -ne ('--browser-demo --project-dir "' + $testRoot + '"')) {
        throw 'Browser demo shortcut must use the isolated demo mode.'
    }
    $diagnostics = $shell.CreateShortcut((Join-Path $shortcutDirectory 'Steam Cart Manager - Diagnostics.lnk'))
    if ($diagnostics.TargetPath -ne $fakeExecutable -or $diagnostics.Arguments -ne ('--diagnose-startup --project-dir "' + $testRoot + '"')) {
        throw 'The diagnostics shortcut must use the project directory without starting the shop.'
    }
    $local = $shell.CreateShortcut((Join-Path $shortcutDirectory 'Steam Cart Manager - Local Data.lnk'))
    if ($demo.TargetPath -ne $fakeExecutable -or $demo.Arguments -ne ('--project-dir "' + $testRoot + '"')) {
        throw 'The demo shortcut must use the project directory for its runtime files.'
    }
    if ($local.TargetPath -ne $fakeExecutable -or $local.Arguments -ne ('--local --data-dir "C:\CardBot-Test" --project-dir "' + $testRoot + '"')) {
        throw 'The local shortcut must point to the installed executable with the configured data directory.'
    }

    Write-Host 'PASS: project shortcuts update in place without desktop backup clutter.'
}
finally {
    $tempRoot = [System.IO.Path]::GetFullPath($testRoot).TrimEnd('\')
    $tempPrefix = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath()).TrimEnd('\') + '\'
    if ((Test-Path -LiteralPath $tempRoot) -and $tempRoot.StartsWith($tempPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $tempRoot -Recurse -Force
    }
}
