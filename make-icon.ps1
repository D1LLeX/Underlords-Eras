# Draws the launcher's icon (launcher\icon.ico): a gold hourglass on the launcher's dark purple, in the
# sizes Windows uses. Original artwork, no game assets. Run again after changing the drawing:
#   powershell -ExecutionPolicy Bypass -File launcher\make-icon.ps1
Add-Type -AssemblyName System.Drawing
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$out  = Join-Path $here 'icon.ico'
$sizes = 16, 24, 32, 48, 64, 128, 256

function New-Rounded([single]$x, [single]$y, [single]$w, [single]$h, [single]$r) {
    $p = New-Object System.Drawing.Drawing2D.GraphicsPath
    $d = 2 * $r
    $p.AddArc($x, $y, $d, $d, 180, 90); $p.AddArc($x + $w - $d, $y, $d, $d, 270, 90)
    $p.AddArc($x + $w - $d, $y + $h - $d, $d, $d, 0, 90); $p.AddArc($x, $y + $h - $d, $d, $d, 90, 90)
    $p.CloseFigure(); return $p
}

function Draw-Icon([int]$s) {
    $bmp = New-Object System.Drawing.Bitmap $s, $s, ([System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = 'AntiAlias'; $g.PixelOffsetMode = 'HighQuality'
    $gold = [System.Drawing.Color]::FromArgb(255, 0xE8, 0xC1, 0x5A)
    $goldDark = [System.Drawing.Color]::FromArgb(255, 0xB8, 0x8E, 0x2E)
    $k = $s / 256.0
    # background: rounded square, the launcher's panel gradient, thin gold rim (dropped at 16 px)
    $bg = New-Rounded (2 * $k) (2 * $k) (252 * $k) (252 * $k) (44 * $k)
    $grad = New-Object System.Drawing.Drawing2D.LinearGradientBrush((New-Object System.Drawing.PointF 0, 0), (New-Object System.Drawing.PointF 0, $s),
        [System.Drawing.Color]::FromArgb(255, 0x2C, 0x23, 0x36), [System.Drawing.Color]::FromArgb(255, 0x15, 0x11, 0x1A))
    $g.FillPath($grad, $bg)
    if ($s -ge 24) { $g.DrawPath((New-Object System.Drawing.Pen $gold, ([single][Math]::Max(1, 6 * $k))), $bg) }
    # hourglass: top and bottom bars, two glass bulbs meeting in the middle, sand in the bottom bulb
    $goldBrush = New-Object System.Drawing.SolidBrush $gold
    $bar = [single](22 * $k)
    $g.FillPath($goldBrush, (New-Rounded (54 * $k) (40 * $k) (148 * $k) $bar (8 * $k)))
    $g.FillPath($goldBrush, (New-Rounded (54 * $k) (194 * $k) (148 * $k) $bar (8 * $k)))
    $glass = New-Object System.Drawing.Drawing2D.GraphicsPath
    $glass.AddPolygon([System.Drawing.PointF[]]@(
        (New-Object System.Drawing.PointF (72 * $k), (62 * $k)), (New-Object System.Drawing.PointF (184 * $k), (62 * $k)),
        (New-Object System.Drawing.PointF (136 * $k), (128 * $k)), (New-Object System.Drawing.PointF (184 * $k), (194 * $k)),
        (New-Object System.Drawing.PointF (72 * $k), (194 * $k)), (New-Object System.Drawing.PointF (120 * $k), (128 * $k))))
    $g.DrawPath((New-Object System.Drawing.Pen $gold, ([single][Math]::Max(1.2, 12 * $k))), $glass)
    # sand: a little left in the top bulb, a pile in the bottom one, a thin stream between
    $sand = New-Object System.Drawing.SolidBrush $goldDark
    $g.FillPolygon($sand, [System.Drawing.PointF[]]@(
        (New-Object System.Drawing.PointF (104 * $k), (100 * $k)), (New-Object System.Drawing.PointF (152 * $k), (100 * $k)),
        (New-Object System.Drawing.PointF (128 * $k), (124 * $k))))
    $g.FillPolygon($sand, [System.Drawing.PointF[]]@(
        (New-Object System.Drawing.PointF (88 * $k), (186 * $k)), (New-Object System.Drawing.PointF (168 * $k), (186 * $k)),
        (New-Object System.Drawing.PointF (128 * $k), (150 * $k))))
    if ($s -ge 32) { $g.FillRectangle($sand, [single](125 * $k), [single](124 * $k), [single](6 * $k), [single](30 * $k)) }
    $g.Dispose()
    return $bmp
}

# ICO with PNG-compressed images (Windows Vista and later)
$pngs = foreach ($s in $sizes) {
    $b = Draw-Icon $s
    $ms = New-Object System.IO.MemoryStream
    $b.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png); $b.Dispose()
    , $ms.ToArray()
}
$fs = [System.IO.File]::Create($out)
$w = New-Object System.IO.BinaryWriter $fs
$w.Write([uint16]0); $w.Write([uint16]1); $w.Write([uint16]$sizes.Count)
$offset = 6 + 16 * $sizes.Count
for ($i = 0; $i -lt $sizes.Count; $i++) {
    $s = $sizes[$i]; $d = $pngs[$i]
    $w.Write([byte]($s % 256)); $w.Write([byte]($s % 256)); $w.Write([byte]0); $w.Write([byte]0)
    $w.Write([uint16]1); $w.Write([uint16]32); $w.Write([uint32]$d.Length); $w.Write([uint32]$offset)
    $offset += $d.Length
}
foreach ($d in $pngs) { $w.Write($d) }
$w.Close()
# a preview of every size next to each other (for checking; not shipped)
$prev = New-Object System.Drawing.Bitmap 620, 270
$pg = [System.Drawing.Graphics]::FromImage($prev); $pg.Clear([System.Drawing.Color]::FromArgb(255, 240, 240, 240))
$x = 8
foreach ($s in $sizes) { $b = Draw-Icon $s; $pg.DrawImage($b, $x, 260 - $s); $x += $s + 8; $b.Dispose() }
$pg.Dispose(); $prev.Save((Join-Path $env:TEMP 'underlords-eras-icon-preview.png')); $prev.Dispose()
"Wrote $out"
