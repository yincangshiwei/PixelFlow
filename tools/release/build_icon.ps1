# Recompile the existing PixelFlow header mark as a multi-resolution Windows icon.
# Run on Windows with powershell.exe -STA -File tools/release/build_icon.ps1
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationCore
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$view = Get-Content -LiteralPath (Join-Path $root 'desktop/renderer/App.vue') -Raw -Encoding UTF8
$mark = [regex]::Match($view, '<svg [^>]*viewBox="0 0 28 28"[^>]*>.*?</svg>', 'Singleline')
$paths = [regex]::Matches($mark.Value, '<path [^>]* d="([^"]+)"')
if ($paths.Count -ne 2) { throw 'Expected the two paths of the 28px header mark.' }
$sizes = @(16,20,24,32,40,48,64,96,128,256)
$images = foreach ($size in $sizes) {
    $visual = New-Object Windows.Media.DrawingVisual
    $draw = $visual.RenderOpen()
    $draw.PushTransform([Windows.Media.ScaleTransform]::new($size/28, $size/28))
    foreach ($path in $paths) {
        $brush = [Windows.Media.BrushConverter]::new().ConvertFromString('#087869')
        $opacity = [regex]::Match($path.Value, 'opacity="([^"]+)"')
        if ($opacity.Success) { $brush.Opacity = [double]$opacity.Groups[1].Value }
        $draw.DrawGeometry($brush, $null, [Windows.Media.Geometry]::Parse($path.Groups[1].Value))
    }
    $draw.Pop()
    $draw.Close()
    $bitmap = [Windows.Media.Imaging.RenderTargetBitmap]::new($size,$size,96,96,[Windows.Media.PixelFormats]::Pbgra32)
    $bitmap.Render($visual)
    $encoder = [Windows.Media.Imaging.PngBitmapEncoder]::new()
    $encoder.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bitmap))
    $stream = [IO.MemoryStream]::new()
    $encoder.Save($stream)
    ,$stream.ToArray()
    $stream.Dispose()
}
$buffer = [IO.MemoryStream]::new()
$writer = [IO.BinaryWriter]::new($buffer)
$writer.Write([uint16]0)
$writer.Write([uint16]1)
$writer.Write([uint16]$sizes.Length)
$offset = 6 + 16*$sizes.Length
for ($i=0; $i -lt $sizes.Length; $i++) {
    $side = [byte]($sizes[$i] % 256)
    $writer.Write([byte[]]@($side,$side,0,0,1,0,32,0))
    $writer.Write([int]$images[$i].Length)
    $writer.Write([int]$offset)
    $offset += $images[$i].Length
}
foreach ($png in $images) { $writer.Write([byte[]]$png) }
$writer.Dispose()
[IO.File]::WriteAllBytes((Join-Path $root 'resources/app.ico'), $buffer.ToArray())
