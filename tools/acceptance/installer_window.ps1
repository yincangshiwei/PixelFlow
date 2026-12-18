#Requires -Version 5.1
# 在独立的 Windows PowerShell -STA 进程中，只加载本机可信构建的窗口类。
# powershell.exe -NoProfile -STA -File tools/acceptance/installer_window.ps1 -Setup <Setup.exe> [-Output <截图目录>]
param(
    [Parameter(Mandatory=$true)][string]$Setup,
    [string]$Output
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($PSVersionTable.PSEdition -ne 'Desktop' -or ![Environment]::Is64BitProcess -or
    [Threading.Thread]::CurrentThread.GetApartmentState() -ne 'STA') {
    throw '请使用 64 位 Windows PowerShell 5.1 的 -STA 模式。'
}
Add-Type -AssemblyName WindowsBase, PresentationCore, PresentationFramework
$flags = [Reflection.BindingFlags]'Public,NonPublic,Instance'
$setupFile = (Resolve-Path -LiteralPath $Setup).ProviderPath
$setupAssembly = [Reflection.Assembly]::LoadFile($setupFile)
$stream = $setupAssembly.GetManifestResourceStream('Launch.exe')
$memory = [IO.MemoryStream]::new()
try {
    $stream.CopyTo($memory)
    $launcherAssembly = [Reflection.Assembly]::Load($memory.ToArray())
} finally {
    $memory.Dispose()
    $stream.Dispose()
}
if ($Output) {
    $Output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
    [void][IO.Directory]::CreateDirectory($Output)
}

function Invoke-InstallerButton([Windows.Window]$View, [string]$Name) {
    $button = $View.FindName($Name)
    if (!$button.IsEnabled -or $button.Visibility -ne 'Visible') { throw "按钮不可用 $Name" }
    $button.RaiseEvent([Windows.RoutedEventArgs]::new([Windows.Controls.Button]::ClickEvent))
}

function Save-InstallerView([Windows.Window]$View, [string]$Name) {
    if ($View.IsVisible) { throw '验收窗口必须保持隐藏。' }
    # 隐藏的 Window 本身不参与布局。单独排列内容以保留窗口边距、阴影和实际设计尺寸。
    [void]$View.ApplyTemplate()
    $content = $View.Content
    $content.Measure([Windows.Size]::new([double]::PositiveInfinity, [double]::PositiveInfinity))
    $width = if ($View.Width -gt 0) { $View.Width } else { $content.DesiredSize.Width }
    $height = if ($View.Height -gt 0) { $View.Height } else { $content.DesiredSize.Height }
    $size = [Windows.Size]::new($width, $height)
    foreach ($element in $View,$content) {
        $element.Measure($size)
        $element.Arrange([Windows.Rect]::new($size))
        $element.UpdateLayout()
    }
    $image = [Windows.Media.Imaging.RenderTargetBitmap]::new(
        [Math]::Ceiling($width), [Math]::Ceiling($height), 96, 96, [Windows.Media.PixelFormats]::Pbgra32)
    $image.Render($content)
    $pixel = [byte[]]::new(4)
    $image.CopyPixels([Windows.Int32Rect]::new($width/2, $height/2, 1, 1), $pixel, 4, 0)
    if (!$pixel[3]) { throw "窗口中央为空白 $Name" }
    if ($Output) {
        $png = [Windows.Media.Imaging.PngBitmapEncoder]::new()
        $png.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($image))
        $file = [IO.File]::Create((Join-Path $Output "$Name.png"))
        try { $png.Save($file) } finally { $file.Dispose() }
    }
    Write-Host "✓ $Name $width × $height"
}

function Test-InstallerWindow([Reflection.Assembly]$Assembly, [string]$Action, [switch]$Failure) {
    $type = $Assembly.GetType('InstallerWindow', $true)
    $constructor = $type.GetConstructors($flags) | Where-Object { $_.GetParameters().Length -eq 4 }
    $build = $Assembly.GetType('Build', $true)
    $constants = [Reflection.BindingFlags]'Public,NonPublic,Static'
    $product = $build.GetField('Product', $constants).GetRawConstantValue()
    $root = [IO.Path]::Combine([IO.Path]::GetPathRoot($setupFile), 'Software', "$product Desktop")
    $installed = $null
    if ($Action -eq 'verify') { $installed = $build.GetField('Version', $constants).GetRawConstantValue() }
    elseif ($Action -ne 'install') { $installed = '1.1.7' }
    # 不调用 Main，不传入安装委托，不触发实际安装、启动或卸载按钮。
    $instance = $constructor.Invoke([object[]]@($Action, $root, $installed, $null))
    $view = $type.GetProperty('View', $flags).GetValue($instance)
    if (!$view.FindName('Art').Source.PixelWidth) { throw '光圈插图未载入。' }
    if ($Action -in 'update','verify') {
        $type.GetMethod('SetShortcuts', $flags).Invoke($instance, [object[]]@($true, $false))
        if ($view.FindName('Desktop').IsChecked -or !$view.FindName('UpdateMenu').IsChecked) {
            throw '旧版本的快捷方式偏好未还原。'
        }
    }
    if (!$Failure) { Save-InstallerView $view $Action }
    if ($Action -ne 'install') {
        if ($view.FindName('Description').Text -notmatch '保留') { throw "缺少数据保留说明 $Action" }
        if ($Action -in 'update','verify' -and !$view.FindName('Desktop').ActualWidth) {
            throw '升级或校验页面无法补建桌面快捷方式。'
        }
        return
    }
    if (!$Failure) {
        $desktop = $view.FindName('Desktop')
        if (!$desktop.IsChecked -or !$desktop.ActualWidth) { throw '首页未显示并选中桌面快捷方式。' }
        Invoke-InstallerButton $view Custom
        $box = $view.FindName('PathBox')
        Save-InstallerView $view custom
        if (!$box.ActualWidth -or $box.Text -ne $root) { throw '自定义安装未显示完整目录。' }
        $primary = $view.FindName('Primary')
        $box.Text = 'relative'
        if ($primary.IsEnabled) { throw '仍可安装到相对路径。' }
        $box.Text = $root
        foreach ($name in 'Desktop','MenuLink') {
            $control = $view.FindName($name)
            $before = $control.IsChecked
            $control.IsChecked = !$before
            if ($control.IsChecked -eq $before) { throw "快捷方式选项无法切换 $name" }
            $control.IsChecked = $before
        }
        $agree = $view.FindName('Agree')
        $agree.IsChecked = $false
        if ($primary.IsEnabled) { throw '未同意协议时仍可安装。' }
        $agree.IsChecked = $true
        if (!$primary.IsEnabled) { throw $view.FindName('Space').Text }
        Invoke-InstallerButton $view License
        if ($view.FindName('DialogText').Text -notmatch 'PixelFlow 软件许可协议') { throw '协议未载入。' }
        Save-InstallerView $view license
        Invoke-InstallerButton $view Back
    }
    $type.GetMethod('BeginProgress', $flags).Invoke($instance, $null)
    $type.GetMethod('Report', $flags).Invoke($instance, [object[]]@(62, '正在部署图像处理引擎', $true))
    if (!$Failure) {
        if ($view.FindName('Percent').Text -ne '62%') { throw '进度未更新。' }
        Save-InstallerView $view progress
        Invoke-InstallerButton $view Secondary
        Save-InstallerView $view cancel
        Invoke-InstallerButton $view Back
        $type.GetMethod('Report', $flags).Invoke($instance, [object[]]@(98, '正在保存安装信息', $false))
        if ($view.FindName('Secondary').IsEnabled) { throw '提交期间仍可取消。' }
    }
    $problem = $null
    if ($Failure) { $problem = [IO.IOException]::new('写入失败，请检查可用空间。') }
    $type.GetMethod('Finish', $flags).Invoke($instance, [object[]]@($problem))
    if ($type.GetProperty('ExitCode', $flags).GetValue($instance) -ne [int]$Failure.IsPresent) {
        throw '完成状态错误。'
    }
    if ($Failure) { Save-InstallerView $view error } else { Save-InstallerView $view success }
}

Test-InstallerWindow $setupAssembly install
Test-InstallerWindow $setupAssembly install -Failure
Test-InstallerWindow $setupAssembly update
Test-InstallerWindow $setupAssembly verify
Test-InstallerWindow $launcherAssembly rollback
Test-InstallerWindow $launcherAssembly uninstall
