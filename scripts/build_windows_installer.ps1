param(
    [Parameter(Mandatory)][string]$SourceDirectory,
    [Parameter(Mandatory)][string]$OutputPath
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$source = (Resolve-Path -LiteralPath $SourceDirectory).Path
$output = [IO.Path]::GetFullPath($OutputPath)
if (-not (Test-Path -LiteralPath (Join-Path $source 'SteamCartManager.exe') -PathType Leaf)) {
    throw 'В папке сборки отсутствует SteamCartManager.exe.'
}
if (Test-Path -LiteralPath $output) { throw 'Файл установщика уже существует.' }
$links = @(Get-ChildItem -LiteralPath $source -Force -Recurse |
    Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint } | Select-Object -First 1)
if ($links.Count) { throw 'Ссылки в сборке не поддерживаются.' }
$root = Split-Path -Parent $PSScriptRoot
$scratch = Join-Path $root ('build\installer-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($scratch) | Out-Null
$zip = Join-Path $scratch 'SteamCartManager.zip'
$hashFile = Join-Path $scratch 'SteamCartManager.sha256'
[IO.Compression.ZipFile]::CreateFromDirectory($source, $zip, [IO.Compression.CompressionLevel]::Fastest, $false)
(Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant() |
    Set-Content -LiteralPath $hashFile -Encoding ASCII
$compiler = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$arguments = @('/nologo', '/target:winexe', '/platform:x64', '/reference:System.Windows.Forms.dll',
    '/reference:System.Drawing.dll', '/reference:System.IO.Compression.dll', '/reference:Microsoft.CSharp.dll',
    ("/resource:" + $zip + ",SteamCartManager.zip"), ("/resource:" + $hashFile + ",SteamCartManager.sha256"),
    ("/out:" + $output), (Join-Path $PSScriptRoot 'windows_installer.cs'))
& $compiler @arguments
if ($LASTEXITCODE -ne 0) { throw 'Не удалось собрать установщик.' }
Write-Host "Установщик создан: $output"
