$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)

Add-Type -AssemblyName System.Drawing
Add-Type -Namespace SteamCartNative -Name IconMethods -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("user32.dll", SetLastError = true)]
public static extern bool DestroyIcon(System.IntPtr handle);
'@

function New-RoundedPath([int]$X, [int]$Y, [int]$Width, [int]$Height, [int]$Radius) {
    $path = [System.Drawing.Drawing2D.GraphicsPath]::new()
    $diameter = $Radius * 2
    $path.AddArc($X, $Y, $diameter, $diameter, 180, 90)
    $path.AddArc($X + $Width - $diameter, $Y, $diameter, $diameter, 270, 90)
    $path.AddArc($X + $Width - $diameter, $Y + $Height - $diameter, $diameter, $diameter, 0, 90)
    $path.AddArc($X, $Y + $Height - $diameter, $diameter, $diameter, 90, 90)
    $path.CloseFigure()
    return $path
}

$bitmap = [System.Drawing.Bitmap]::new(256, 256, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$graphics.Clear([System.Drawing.Color]::Transparent)

$background = New-RoundedPath 12 12 232 232 54
$graphics.FillPath([System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(28, 32, 38)), $background)
$rearCard = New-RoundedPath 43 103 164 105 20
$graphics.FillPath([System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(42, 46, 54)), $rearCard)
$graphics.DrawPath([System.Drawing.Pen]::new([System.Drawing.Color]::FromArgb(242, 140, 40), 10), $rearCard)
$frontCard = New-RoundedPath 59 48 150 112 20
$graphics.FillPath([System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(242, 140, 40)), $frontCard)
$graphics.DrawLine([System.Drawing.Pen]::new([System.Drawing.Color]::FromArgb(28, 32, 38), 12), 86, 81, 182, 81)
$graphics.DrawLine([System.Drawing.Pen]::new([System.Drawing.Color]::FromArgb(28, 32, 38), 12), 86, 111, 146, 111)
$graphics.FillEllipse([System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(242, 140, 40)), 75, 173, 18, 18)
$graphics.FillEllipse([System.Drawing.SolidBrush]::new([System.Drawing.Color]::FromArgb(242, 140, 40)), 160, 173, 18, 18)

$iconPath = Join-Path (Get-Location) 'assets\steam_cart_manager.ico'
$iconHandle = $bitmap.GetHicon()
try {
    $icon = [System.Drawing.Icon]::FromHandle($iconHandle)
    $stream = [System.IO.File]::Open($iconPath, [System.IO.FileMode]::Create, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try { $icon.Save($stream) }
    finally { $stream.Dispose() }
}
finally {
    [void][SteamCartNative.IconMethods]::DestroyIcon($iconHandle)
    $graphics.Dispose()
    $bitmap.Dispose()
    $background.Dispose()
    $rearCard.Dispose()
    $frontCard.Dispose()
}

Write-Host "Иконка приложения создана: $iconPath"
