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

function Assert-InstallerText([string]$Actual, [string]$Expected, [string]$Name) {
    if ($Actual -cne $Expected) { throw "$Name 文案不匹配，预期「$Expected」，实际「$Actual」。" }
}

function Assert-EnglishText([string]$Text, [string]$Name) {
    if ($Text -notmatch '[a-z]' -or $Text -match '[\u4e00-\u9fff]') { throw "$Name 缺少英文文案「$Text」。" }
}

function Test-InstallerWindow([Reflection.Assembly]$Assembly, [string]$Action, [string]$Culture, [switch]$Failure) {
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
    $thread = [Threading.Thread]::CurrentThread
    $previous = $thread.CurrentUICulture
    try {
        $thread.CurrentUICulture = [Globalization.CultureInfo]::GetCultureInfo($Culture)
        $instance = $constructor.Invoke([object[]]@($Action, $root, $installed, $null))
    } finally { $thread.CurrentUICulture = $previous }
    $view = $type.GetProperty('View', $flags).GetValue($instance)
    if (!$view.FindName('Art').Source.PixelWidth) { throw '光圈插图未载入。' }
    $primary = $view.FindName('Primary')
    $english = $Culture -in 'en-US','en-GB'
    $suffix = if ($english) { '-en' } else { '' }
    $switch = if ($english) { 'LanguageZh' } else { 'LanguageEn' }
    $restore = if ($english) { 'LanguageEn' } else { 'LanguageZh' }
    $install = if ($english) { 'Install now' } else { '立即安装' }
    $otherInstall = if ($english) { '立即安装' } else { 'Install now' }
    if ($Action -eq 'install') {
        Assert-InstallerText $primary.Content $install "$Culture 初始语言"
        if ($english) {
            foreach ($name in 'Subtitle','Batch','Cutout','Workflows','Downloads') {
                Assert-EnglishText $view.FindName($name).Text $name
            }
            foreach ($name in 'Custom','Browse','Agree','License','Desktop','MenuLink') {
                Assert-EnglishText $view.FindName($name).Content $name
            }
        }
        Invoke-InstallerButton $view $switch
        Assert-InstallerText $primary.Content $otherInstall "$Culture 切换语言"
        Invoke-InstallerButton $view $restore
        Assert-InstallerText $primary.Content $install "$Culture 恢复语言"
        if ($Culture -in 'en-GB','fr-FR') {
            Write-Host "✓ $Culture 初始匹配与双向切换"
            return
        }
    }
    if ($Action -in 'update','verify') {
        $type.GetMethod('SetShortcuts', $flags).Invoke($instance, [object[]]@($true, $false))
        if ($view.FindName('Desktop').IsChecked -or !$view.FindName('UpdateMenu').IsChecked) {
            throw '旧版本的快捷方式偏好未还原。'
        }
    }
    if (!$Failure) {
        Save-InstallerView $view "$Action$suffix"
        foreach ($name in 'LanguageZh','LanguageEn') {
            if (!$view.FindName($name).ActualWidth) { throw "语言入口未显示 $name" }
        }
    }
    if ($Action -ne 'install') {
        $description = $view.FindName('Description')
        $original = $description.Text
        if ($english) {
            Assert-EnglishText $original "$Action 数据保留说明"
            if ($original -notmatch 'workspace' -or $original -notmatch 'kept') { throw "缺少英文数据保留说明 $Action" }
            Assert-EnglishText $view.FindName('Heading').Text.Replace($product,'') "$Action 标题"
            Assert-EnglishText $primary.Content "$Action 按钮"
        } elseif ($original -notmatch '保留') { throw "缺少数据保留说明 $Action" }
        Invoke-InstallerButton $view $switch
        if ($description.Text -eq $original -or $view.FindName('DirectoryText').Text -ne $root) {
            throw "切换语言后维护界面或安装路径错误 $Action"
        }
        Invoke-InstallerButton $view $restore
        Assert-InstallerText $description.Text $original "$Action 恢复语言"
        if ($Action -in 'update','verify' -and !$view.FindName('Desktop').ActualWidth) {
            throw '升级或校验页面无法补建桌面快捷方式。'
        }
        if ($Action -in 'update','verify' -and ($view.FindName('Desktop').IsChecked -or !$view.FindName('UpdateMenu').IsChecked)) {
            throw '切换语言清除了升级或校验的快捷方式偏好。'
        }
        return
    }
    if (!$Failure) {
        $desktop = $view.FindName('Desktop')
        if (!$desktop.IsChecked -or !$desktop.ActualWidth) { throw '首页未显示并选中桌面快捷方式。' }
        Invoke-InstallerButton $view Custom
        $box = $view.FindName('PathBox')
        Save-InstallerView $view "custom$suffix"
        if (!$box.ActualWidth -or $box.Text -ne $root) { throw '自定义安装未显示完整目录。' }
        $box.Text = 'relative'
        if ($primary.IsEnabled) { throw '仍可安装到相对路径。' }
        $space = $view.FindName('Space')
        if ($english) { Assert-EnglishText $space.Text.Replace($product,'') '目录错误' }
        $warning = $space.Text
        Invoke-InstallerButton $view $switch
        if ($space.Text -eq $warning -or !$space.Text -or $primary.IsEnabled -or $box.Text -ne 'relative') {
            throw '切换语言后无效路径的校验状态错误。'
        }
        Invoke-InstallerButton $view $restore
        $customRoot = [IO.Path]::Combine([IO.Path]::GetPathRoot($root), '自定义目录', "$product Desktop")
        $box.Text = $customRoot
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
        $desktop.IsChecked = $false
        $view.FindName('MenuLink').IsChecked = $false
        foreach ($button in $switch,$restore) {
            Invoke-InstallerButton $view $button
            if ($view.FindName('Options').Visibility -ne 'Visible' -or $box.Text -cne $customRoot -or
                $type.GetProperty('Target', $flags).GetValue($instance) -cne $customRoot -or
                $desktop.IsChecked -or $view.FindName('MenuLink').IsChecked -or $agree.IsChecked -or $primary.IsEnabled) {
                throw "切换语言后自定义路径、协议或快捷方式状态丢失 $button"
            }
        }
        $agree.IsChecked = $true
        if (!$primary.IsEnabled) { throw $view.FindName('Space').Text }
        Invoke-InstallerButton $view License
        if ($view.FindName('DialogText').Text -notmatch 'PixelFlow 软件许可协议') { throw '协议未载入。' }
        $license = $view.FindName('DialogText').Text
        foreach ($button in $switch,$restore) {
            Invoke-InstallerButton $view $button
            if ($view.FindName('Overlay').Visibility -ne 'Visible' -or $view.FindName('DialogText').Text -cne $license) {
                throw '切换语言后许可弹窗关闭或许可原文被修改。'
            }
            if ($button -eq 'LanguageEn') {
                Assert-InstallerText $view.FindName('DialogTitle').Text 'License Agreement' '许可标题'
                Assert-InstallerText $view.FindName('Back').Content 'Close' '许可按钮'
            } else {
                Assert-InstallerText $view.FindName('DialogTitle').Text '软件许可协议' '许可标题'
                Assert-InstallerText $view.FindName('Back').Content '关闭' '许可按钮'
            }
        }
        Save-InstallerView $view "license$suffix"
        $languages = $view.FindName('LanguageEn')
        $bottom = $languages.TranslatePoint([Windows.Point]::new(0,$languages.ActualHeight), $view.FindName('DialogPanel'))
        if ($bottom.Y -ge 0) { throw '语言按钮与许可弹窗重叠。' }
        Invoke-InstallerButton $view Back
    }
    $type.GetMethod('BeginProgress', $flags).Invoke($instance, $null)
    $extract = '正在解压应用及图像处理引擎'
    $extractEn = 'Extracting app and image engine'
    $type.GetMethod('Report', $flags).Invoke($instance, [object[]]@(62, $extract, $true))
    if (!$Failure) {
        if ($view.FindName('Percent').Text -ne '62%') { throw '进度未更新。' }
        $task = $view.FindName('TaskName')
        $secondary = $view.FindName('Secondary')
        $expected = if ($english) { $extractEn } else { $extract }
        $other = if ($english) { $extract } else { $extractEn }
        Assert-InstallerText $task.Text $expected '解压进度'
        if ($english) {
            Assert-InstallerText $secondary.Content 'Cancel installation' '取消按钮'
            if ($view.FindName('Stages').Children.Count -ne 4) { throw '安装阶段列表不完整。' }
            foreach ($row in $view.FindName('Stages').Children) { Assert-EnglishText $row.Text '进度阶段' }
        }
        Save-InstallerView $view "progress$suffix"
        Invoke-InstallerButton $view $switch
        Assert-InstallerText $task.Text $other '切换进度语言'
        if ($view.FindName('ProgressArea').Visibility -ne 'Visible' -or $view.FindName('Percent').Text -ne '62%' -or
            !$secondary.IsEnabled -or !$view.FindName('Close').IsEnabled) { throw '切换语言丢失进度或取消权限。' }
        Invoke-InstallerButton $view $restore
        Assert-InstallerText $task.Text $expected '恢复进度语言'
        Invoke-InstallerButton $view Secondary
        if ($view.FindName('Overlay').Visibility -ne 'Visible') { throw '取消确认未显示。' }
        foreach ($button in $switch,$restore) {
            Invoke-InstallerButton $view $button
            if ($view.FindName('Overlay').Visibility -ne 'Visible' -or $view.FindName('Percent').Text -ne '62%' -or
                $view.FindName('Abort').Visibility -ne 'Visible') { throw '切换语言后取消弹窗或进度丢失。' }
            if ($button -eq 'LanguageEn') {
                Assert-InstallerText $view.FindName('DialogTitle').Text 'Cancel installation?' '取消标题'
                Assert-EnglishText $view.FindName('DialogText').Text '取消说明'
                Assert-InstallerText $view.FindName('Abort').Content 'Cancel installation' '取消确认'
                Assert-InstallerText $view.FindName('Back').Content 'Continue' '继续安装'
            } else {
                Assert-InstallerText $view.FindName('DialogTitle').Text '确定取消安装？' '取消标题'
                Assert-InstallerText $view.FindName('Abort').Content '取消安装' '取消确认'
            }
        }
        Save-InstallerView $view "cancel$suffix"
        Invoke-InstallerButton $view Back
        if ($view.FindName('Overlay').Visibility -eq 'Visible') { throw '继续后未关闭确认框。' }
        $type.GetMethod('Report', $flags).Invoke($instance, [object[]]@(98, '正在保存安装信息', $false))
        if ($view.FindName('Secondary').IsEnabled) { throw '提交期间仍可取消。' }
        foreach ($button in $switch,$restore) {
            Invoke-InstallerButton $view $button
            if ($secondary.IsEnabled -or $view.FindName('Close').IsEnabled -or $view.FindName('Percent').Text -ne '98%') {
                throw "切换语言后提交进度或取消权限错误 $button"
            }
        }
    } else {
        # 委托未运行。确认取消后模拟工作线程报告取消，再从同一窗口进入失败场景。
        Invoke-InstallerButton $view Secondary
        Invoke-InstallerButton $view Abort
        if ($view.FindName('Overlay').Visibility -eq 'Visible') { throw '取消后确认框仍然显示。' }
        $type.GetMethod('Finish', $flags).Invoke($instance, [object[]]@([OperationCanceledException]::new()))
        Assert-InstallerText $primary.Content $install '取消后返回首页'
        if ($view.FindName('ProgressArea').Visibility -ne 'Collapsed' -or !$primary.IsEnabled) {
            throw '取消后未恢复安装页面。'
        }
        $type.GetMethod('BeginProgress', $flags).Invoke($instance, $null)
        $type.GetMethod('Report', $flags).Invoke($instance, [object[]]@(62, $extract, $true))
    }
    $problem = $null
    if ($Failure) {
        # 系统异常使用原文，安装器自身的异常可随界面语言切换，路径始终按原样显示。
        $raw = [IO.IOException]::new('写入失败，请检查可用空间。')
        $type.GetMethod('Finish', $flags).Invoke($instance, [object[]]@($raw))
        Assert-InstallerText $view.FindName('Description').Text $raw.Message '底层诊断原文'
        Invoke-InstallerButton $view Secondary
        $type.GetMethod('BeginProgress', $flags).Invoke($instance, $null)
        $sample = [IO.Path]::Combine($root, '素材', 'app.dll')
        $messages = $Assembly.GetType('InstallerMessages', $true)
        $problem = $messages.GetMethod('Error', $constants).Invoke($null,
            [object[]]@('文件校验未通过 {0}', "File verification failed.`n{0}", $sample))
        $failureText = if ($english) { "File verification failed.`n$sample" } else { "文件校验未通过 $sample" }
        $otherFailureText = if ($english) { "文件校验未通过 $sample" } else { "File verification failed.`n$sample" }
    }
    $type.GetMethod('Finish', $flags).Invoke($instance, [object[]]@($problem))
    if ($type.GetProperty('ExitCode', $flags).GetValue($instance) -ne [int]$Failure.IsPresent) {
        throw '完成状态错误。'
    }
    $result = if ($Failure) { 'error' } else { 'success' }
    $heading = $view.FindName('Heading')
    $title = $heading.Text
    if ($english) {
        Assert-EnglishText $title "$result 标题"
        Assert-EnglishText $primary.Content "$result 按钮"
        if ($Failure) { Assert-InstallerText $primary.Content 'Retry' '重试按钮' }
    }
    Save-InstallerView $view "$result$suffix"
    Invoke-InstallerButton $view $switch
    if ($Failure) { Assert-InstallerText $view.FindName('Description').Text $otherFailureText '切换失败说明' }
    if ($heading.Text -eq $title -or $view.FindName('Badge').Visibility -ne 'Visible' -or
        $type.GetProperty('ExitCode', $flags).GetValue($instance) -ne [int]$Failure.IsPresent) {
        throw "切换语言丢失完成状态 $result"
    }
    Invoke-InstallerButton $view $restore
    Assert-InstallerText $heading.Text $title "$result 恢复语言"
    $detail = $view.FindName('Description').Text
    if ($Failure) { Assert-InstallerText $detail $failureText '恢复失败说明' }
    elseif (!$detail.Contains($customRoot)) { throw '安装完成路径发生变化。' }
}

foreach ($culture in 'zh-CN','en-US') {
    Test-InstallerWindow $setupAssembly install $culture
    Test-InstallerWindow $setupAssembly install $culture -Failure
    Test-InstallerWindow $setupAssembly update $culture
    Test-InstallerWindow $setupAssembly verify $culture
    Test-InstallerWindow $launcherAssembly rollback $culture
    Test-InstallerWindow $launcherAssembly uninstall $culture
}
Test-InstallerWindow $setupAssembly install en-GB
Test-InstallerWindow $setupAssembly install fr-FR
