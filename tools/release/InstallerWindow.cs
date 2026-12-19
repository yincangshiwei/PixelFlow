// 光圈安装界面。界面只负责收集选择与显示进度，磁盘和系统登记由 WindowsHost 处理。
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;

internal sealed class InstallerWindow {
    readonly string action, installed, verb, command, operation;
    readonly Action<InstallerWindow> run;
    readonly ManualResetEventSlim resume = new ManualResetEventSlim(true);
    readonly string[] stages;
    bool expanded, busy, cancellable, success, failed;
    bool english = InstallerMessages.UseEnglish;
    string taskName;
    int currentStage;
    Exception failure;
    Action renderDialog;
    volatile bool cancelled;
    internal Window View { get; private set; }
    internal string Target { get; private set; }
    internal bool Menu { get; private set; }
    internal bool Desktop { get; private set; }
    internal int ExitCode { get; private set; }

    static Stream Asset(string name) { return typeof(InstallerWindow).Assembly.GetManifestResourceStream(name); }
    T Find<T>(string name) where T: class { return (T)View.FindName(name); }
    FrameworkElement Item(string name) { return Find<FrameworkElement>(name); }
    Button Button(string name) { return Find<Button>(name); }
    TextBlock Text(string name) { return Find<TextBlock>(name); }
    bool Checked(string name) { return Find<CheckBox>(name).IsChecked == true; }
    void Show(string name, bool visible) { Item(name).Visibility = visible ? Visibility.Visible : Visibility.Collapsed; }
    Brush Accent { get { return (Brush)View.Resources["Accent"]; } }
    Brush Muted { get { return (Brush)View.Resources["Muted"]; } }
    string T(string zh, string en) { return english ? en : zh; }
    string CancelText { get { return T("取消"+verb,"Cancel "+operation); } }

    internal InstallerWindow(string action, string root, string installed, Action<InstallerWindow> run) {
        this.action = action;
        this.installed = installed;
        this.run = run;
        Target = root;
        verb = action=="install" ? "安装" : action=="uninstall" ? "卸载" :
            action=="verify" ? "校验" : action=="rollback" ? "回退" : "更新";
        command = action=="install" ? "Install" : action=="uninstall" ? "Uninstall" :
            action=="verify" ? "Verify" : action=="rollback" ? "Roll back" : "Update";
        operation = action=="install" ? "installation" : action=="uninstall" ? "uninstall" :
            action=="verify" ? "verification" : action=="rollback" ? "rollback" : "update";
        stages = action=="uninstall" ? new[]{"检查安装目录","移除程序文件","清理安装记录"} :
            action=="rollback" ? new[]{"检查版本记录","校验上一版本","切换版本"} :
            action=="verify" ? new[]{"检查安装目录","校验程序文件","更新启动入口"} :
            new[]{"校验安装包","解压应用及图像处理引擎","校验程序文件","保存安装信息"};
        using (var stream = Asset("InstallerWindow.xaml")) View = (Window)XamlReader.Load(stream);
        double scale = Math.Min(1,Math.Min(SystemParameters.WorkArea.Width/View.Width,SystemParameters.WorkArea.Height/View.Height));
        if (scale>0) { View.Width *= scale; View.Height *= scale; }
        using (var icon = Asset("app.ico"))
            View.Icon = BitmapFrame.Create(icon,BitmapCreateOptions.PreservePixelFormat,BitmapCacheOption.OnLoad);
        using (var image = Asset("aperture.jpg"))
            Find<Image>("Art").Source = BitmapFrame.Create(image,BitmapCreateOptions.None,BitmapCacheOption.OnLoad);
        Text("Product").Text = Build.Product;
        Text("CopyrightText").Text = "© 2026 "+Build.Copyright;
        Button("LanguageZh").Click += delegate { SetLanguage(false); };
        Button("LanguageEn").Click += delegate { SetLanguage(true); };
        Text("Version").Text = "v"+Build.Version+"   ·   Windows x64";
        Item("Grip").MouseLeftButtonDown += delegate { if (Mouse.LeftButton==MouseButtonState.Pressed) View.DragMove(); };
        Button("Minimize").Click += delegate { View.WindowState=WindowState.Minimized; };
        Button("Close").Click += delegate { View.Close(); };
        View.Closing += (s,e) => {
            if (Item("Overlay").Visibility==Visibility.Visible) { e.Cancel=true; Dismiss(false); }
            else if (busy) { e.Cancel=true; AskCancel(); }
        };
        View.PreviewKeyDown += (s,e) => {
            if (e.Key==Key.Escape) { e.Handled=true; View.Close(); }
        };
        Button("Custom").Click += delegate { expanded=!expanded; Home(); };
        Button("Browse").Click += delegate { Browse(); };
        Button("License").Click += License;
        Button("Credit").Click += License;
        Button("Back").Click += delegate { Dismiss(false); };
        Button("Abort").Click += delegate { Dismiss(true); };
        Button("Secondary").Click += delegate {
            if (busy) AskCancel();
            else if (failed) Home();
            else View.Close();
        };
        Button("Primary").Click += delegate { Start(); };
        var path = Find<TextBox>("PathBox");
        path.Text = root;
        path.TextChanged += delegate { Validate(); };
        Find<CheckBox>("Agree").Checked += delegate { Validate(); };
        Find<CheckBox>("Agree").Unchecked += delegate { Validate(); };
        SetLanguage(english);
    }

    void LanguageButton(string name, bool selected) {
        var button=Button(name);
        button.Background=selected ? Accent : Brushes.Transparent;
        button.Foreground=selected ? new SolidColorBrush(Color.FromRgb(8,40,36)) : Muted;
        AutomationProperties.SetItemStatus(button,selected ? T("已选择","Selected") : "");
    }

    // 按当前状态重绘文字，不重建窗口、重启任务或更改用户已填写的值。
    void SetLanguage(bool useEnglish) {
        english=useEnglish;
        View.Language=XmlLanguage.GetLanguage(T("zh-CN","en"));
        View.Title=T(verb,command)+" "+Build.Product;
        LanguageButton("LanguageZh",!english);
        LanguageButton("LanguageEn",english);
        Text("Subtitle").Text=T("图 像 处 理 工 作 台","Image processing workspace");
        Text("Batch").Text=T("批量处理","Batch editing");
        Text("Cutout").Text=T("AI 抠图","AI cutout");
        Text("Workflows").Text=T("自动化工作流","Workflows");
        Text("Downloads").Text=T("模型与运行环境按需下载到安装目录。",
            "Models and runtimes download to this folder as needed.");
        Button("Browse").Content=T("浏览","Browse");
        Button("Credit").ToolTip=Build.Copyright+T(" · 软件许可协议"," · License agreement");
        Button("License").Content=T("《软件许可协议》","License Agreement");
        Find<CheckBox>("Agree").Content=T("已阅读并同意","I agree to the ");
        Find<CheckBox>("Desktop").Content=T("创建桌面快捷方式","Desktop shortcut");
        Find<CheckBox>("MenuLink").Content=Find<CheckBox>("UpdateMenu").Content=
            T("创建开始菜单快捷方式","Start menu shortcut");
        AutomationProperties.SetName(Item("PathBox"),T("完整安装目录","Full installation path"));
        AutomationProperties.SetName(Button("Minimize"),T("最小化","Minimize"));
        AutomationProperties.SetName(Button("Close"),T("关闭","Close"));
        if (busy) RenderProgress();
        else if (failed || success) RenderResult();
        else Home();
        if (renderDialog!=null) {
            renderDialog();
            Button("Back").Focus();
        }
    }

    void Header(bool large) {
        var brand = Item("Brand");
        brand.Height = large ? 58 : 35;
        brand.HorizontalAlignment = large ? HorizontalAlignment.Left : HorizontalAlignment.Center;
        Show("Welcome",large);
    }

    void Home() {
        bool first = action=="install";
        bool update = action=="update" || action=="verify";
        failed=false;
        success=false;
        failure=null;
        ExitCode=0;
        Header(first && !expanded);
        Show("Info",!first);
        Show("Versions",action=="update");
        Show("ActionArea",true);
        Show("Location",true);
        Show("Custom",first);
        Show("Options",first && expanded);
        Show("FolderIcon",!expanded);
        Show("Agreement",first || update);
        Show("Terms",first);
        Show("UpdateMenu",update);
        Show("Badge",false);
        Show("Secondary",!first);
        Show("ProgressArea",false);
        Button("Primary").IsEnabled=true;
        Button("Secondary").IsEnabled=true;
        Button("Secondary").Content=T("取消","Cancel");
        Button("Custom").Content = expanded ? T("收起   ︿","Show less   ︿") : T("自定义安装  ﹀","Customize  ﹀");
        Button("Primary").Content = action=="uninstall" ? T("确认卸载","Uninstall") :
            action=="verify" ? T("校验并更新入口","Verify and refresh shortcuts") :
            action=="rollback" ? T("回退到上一版本","Restore previous version") : T("立即"+verb,command+" now");
        if (action=="uninstall") {
            Button("Primary").Background=new SolidColorBrush(Color.FromRgb(181,58,49));
            Button("Primary").Foreground=Brushes.White;
            Show("Arrow",false);
        }
        Text("DirectoryText").Text=Target;
        Text("DirectoryText").ToolTip=Target;
        if (first) {
            Validate();
            return;
        }
        Text("Heading").Text = action=="verify" ? T("已安装此版本","Already installed") :
            T(verb+" "+Build.Product+"？",command+" "+Build.Product+"?");
        Text("Versions").Text = installed==Build.Version ? Build.Version+T("  ·  不同构建","  ·  Different build") :
            installed+"    →    "+Build.Version;
        string detail = action=="uninstall" ? T("将移除本机当前用户的所有桌面版本和快捷方式。",
                "All desktop versions and shortcuts for this account will be removed.") :
            action=="rollback" ? T("将校验并启用上次安装的版本。","The previous version will be verified and restored.") :
            action=="verify" ? T("将检查文件并更新快捷方式。","Files will be checked and shortcuts refreshed.") :
            T("将在原位置更新。","The app will be updated in place.");
        Text("Description").Text=T("请先退出工作台。","Close the app first. ")+detail+
            T("\n保留设置、工作区、运行环境和模型。","\nSettings, workspace, runtimes and models will be kept.");
    }

    internal void SetShortcuts(bool menu, bool desktop) {
        Find<CheckBox>("UpdateMenu").IsChecked=menu;
        Find<CheckBox>("Desktop").IsChecked=desktop;
    }

    void Validate() {
        if (action!="install" || busy || success || failed) return;
        string path=Find<TextBox>("PathBox").Text.Trim().TrimEnd('\\');
        long required=(long)Math.Ceiling(Build.RequiredBytes/1048576.0);
        string error=null, space=T("需要约 "+required+" MB","About "+required+" MB required");
        try {
            if (path.Length<4 || path[1]!=':' || path[2]!='\\' || path.IndexOfAny(new[]{'*','?','/','"','<','>','|'})>=0 ||
                !String.Equals(Path.GetFullPath(path),path,StringComparison.OrdinalIgnoreCase) ||
                !String.Equals(Path.GetFileName(path),Build.Product+" Desktop",StringComparison.OrdinalIgnoreCase))
                error=T("请填写完整路径，末级目录为 ","Enter a full path ending in ")+Build.Product+" Desktop";
            else {
                Target=Path.Combine(Path.GetDirectoryName(path),Build.Product+" Desktop");
                var drive=new DriveInfo(Path.GetPathRoot(Target));
                if (drive.DriveType==DriveType.Network || !drive.IsReady) error=T("请选择可用的本地磁盘","Select an available local drive.");
                else {
                    long available=drive.AvailableFreeSpace;
                    string free=(available/1073741824.0).ToString("0.0")+" GB";
                    space+="   ·   "+T("可用 "+free,free+" free");
                    if (available<Build.RequiredBytes) error=T("磁盘空间不足，","Not enough space. ")+space;
                }
            }
        } catch (Exception) { error=T("无法读取目录，请重新选择安装位置","Cannot read this folder. Select another location."); }
        Text("DirectoryText").Text=expanded ? T("安装位置","Installation folder") : Target;
        Text("DirectoryText").ToolTip=Target;
        Text("Space").Text=error ?? space;
        Text("Space").Foreground=error==null ? Muted : Brushes.LightSalmon;
        Button("Primary").IsEnabled=error==null && Checked("Agree");
        Button("Custom").IsEnabled=error==null || !expanded;
        if (error!=null && !expanded) { expanded=true; Home(); }
    }

    void Browse() {
        try {
            string folder=FolderPicker.Choose(new WindowInteropHelper(View).Handle,Path.GetDirectoryName(Target),english);
            if (!String.IsNullOrEmpty(folder)) {
                string title=Build.Product+" Desktop";
                Find<TextBox>("PathBox").Text=String.Equals(Path.GetFileName(folder),title,StringComparison.OrdinalIgnoreCase)
                    ? folder : Path.Combine(folder,title);
            }
        } catch (Exception ex) { Dialog("无法选择目录","Cannot select folder",ex.Message); }
    }

    void License(object sender, RoutedEventArgs e) {
        using (var reader = new StreamReader(Asset("PixelFlow.License")))
            Dialog("软件许可协议","License Agreement",reader.ReadToEnd());
    }

    void Dialog(string title,string titleEn,string text,string textEn=null, bool pause=false) {
        renderDialog=delegate {
            Text("DialogTitle").Text=T(title,titleEn);
            Text("DialogText").Text=T(text,textEn ?? text);
            Button("Abort").Content=CancelText;
            Button("Back").Content=pause ? T("继续"+verb,"Continue") : T("关闭","Close");
        };
        renderDialog();
        Show("Abort",pause);
        Show("Overlay",true);
        Find<ScrollViewer>("Scroll").ScrollToTop();
        Button("Back").Focus();
    }

    void Dismiss(bool abort) {
        renderDialog=null;
        Show("Overlay",false);
        if (abort) cancelled=true;
        resume.Set();
        Button(busy ? "Secondary" : "Primary").Focus();
    }

    void AskCancel() {
        if (!cancellable || cancelled) return;
        resume.Reset();
        bool unpack=action=="install" || action=="update";
        Dialog("确定取消"+verb+"？","Cancel "+operation+"?",
            unpack ? "已解压的临时文件会在下次安装时复用。" : "操作将停止，保留当前使用的版本。",
            unpack ? "Files already extracted will be reused the next time you install." :
                "The operation will stop. Your current version will remain active.",true);
    }

    void Start() {
        if (busy || !Button("Primary").IsEnabled) return;
        if (success) {
            if (action!="uninstall") {
                try {
                    Process.Start(new ProcessStartInfo(Path.Combine(Target,"Launch.exe")) { WorkingDirectory=Target,UseShellExecute=false });
                } catch (Exception ex) { Dialog("启动失败","Launch failed",ex.Message); return; }
            }
            View.Close();
            return;
        }
        Menu=Checked(action=="install" ? "MenuLink" : "UpdateMenu");
        Desktop=Checked("Desktop");
        BeginProgress();
        var worker=new Thread(new ThreadStart(delegate {
            Exception error=null;
            try { run(this); }
            catch (Exception ex) { error=ex; }
            View.Dispatcher.BeginInvoke(new Action(delegate { Finish(error); }));
        }));
        worker.SetApartmentState(ApartmentState.STA);
        worker.Start();
    }

    internal void BeginProgress() {
        busy=true;
        failed=false;
        cancelled=false;
        Header(false);
        Show("Info",true);
        Show("Badge",false);
        Show("Versions",false);
        Show("Description",false);
        Show("Location",false);
        Show("Agreement",false);
        Show("ProgressArea",true);
        Show("ActionArea",false);
        Show("Secondary",true);
        Button("Credit").IsEnabled=false;
        var list=Find<StackPanel>("Stages");
        list.Children.Clear();
        foreach (string stage in stages) list.Children.Add(new TextBlock { FontSize=13,Margin=new Thickness(0,5,0,5) });
        Report(0,"正在检查安装位置",action!="uninstall");
        Show("Scan",SystemParameters.ClientAreaAnimation);
        if (SystemParameters.ClientAreaAnimation)
            Item("Scan").RenderTransform.BeginAnimation(TranslateTransform.YProperty,
                new DoubleAnimation(-90,524,TimeSpan.FromSeconds(3)) { AutoReverse=true,RepeatBehavior=RepeatBehavior.Forever });
    }

    // 后台线程仅在进度发生变化时同步到 UI。进入版本切换或删除文件的阶段后不可中止。
    internal void Report(int percent,string text,bool canCancel) {
        if (!View.Dispatcher.CheckAccess()) {
            resume.Wait();
            if (cancelled) throw new OperationCanceledException();
            while (!View.Dispatcher.Invoke(new Func<bool>(delegate {
                if (!resume.IsSet || cancelled) return false;
                Report(percent,text,canCancel);
                return true;
            }))) {
                resume.Wait();
                if (cancelled) throw new OperationCanceledException();
            }
            return;
        }
        cancellable=canCancel;
        Button("Close").IsEnabled=canCancel;
        Button("Secondary").IsEnabled=canCancel;
        Text("Percent").Text=percent+"%";
        taskName=text;
        Item("Bar").Width=3.5*percent;
        currentStage=percent>=94 ? stages.Length-1 : percent<12 ? 0 : stages.Length==4 && percent>=72 ? 2 : 1;
        RenderProgress();
    }

    static readonly Dictionary<string,string> ProgressLabels = new Dictionary<string,string> {
        {"检查安装目录","Check installation folder"}, {"移除程序文件","Remove app files"},
        {"清理安装记录","Clean up installation records"}, {"检查版本记录","Check version history"},
        {"校验上一版本","Verify previous version"}, {"切换版本","Switch versions"},
        {"校验程序文件","Verify app files"}, {"更新启动入口","Refresh launcher"},
        {"校验安装包","Verify installer"}, {"解压应用及图像处理引擎","Extract app and image engine"},
        {"保存安装信息","Save installation details"},
        {"正在检查安装位置","Checking installation location"}, {"正在检查安装目录","Checking installation folder"},
        {"正在校验安装包","Verifying installer"}, {"正在解压应用及图像处理引擎","Extracting app and image engine"},
        {"正在校验程序文件","Verifying app files"}, {"正在移除程序文件","Removing app files"},
        {"正在启用新版本","Activating new version"}, {"正在更新启动入口","Refreshing launcher"},
        {"正在保存安装信息","Saving installation details"}, {"正在切换版本","Switching versions"},
        {"正在清理安装记录","Cleaning up installation records"}, {"操作完成","Done"}
    };

    string ProgressLabel(string key) {
        string label;
        return english && ProgressLabels.TryGetValue(key,out label) ? label : key;
    }

    void RenderProgress() {
        string doing=action=="install" ? "Installing" : action=="uninstall" ? "Uninstalling" :
            action=="verify" ? "Verifying" : action=="rollback" ? "Rolling back" : "Updating";
        Button("Secondary").Content=CancelText;
        Text("Heading").Text=T("正在"+verb,doing)+" "+Build.Product;
        Text("TaskName").Text=ProgressLabel(taskName);
        var list=Find<StackPanel>("Stages");
        for (int i=0;i<stages.Length;i++) {
            var row=(TextBlock)list.Children[i];
            row.Text=(i<currentStage ? "✓    " : i==currentStage ? "●    " : "○    ")+ProgressLabel(stages[i]);
            row.Foreground=i<currentStage ? Accent : i==currentStage ? Brushes.White : Muted;
        }
    }

    internal void Finish(Exception error) {
        busy=false;
        renderDialog=null;
        Show("Scan",false);
        Item("Scan").RenderTransform.BeginAnimation(TranslateTransform.YProperty,null);
        Show("Overlay",false);
        Show("Description",true);
        Show("ProgressArea",false);
        Show("ActionArea",true);
        Button("Close").IsEnabled=true;
        Button("Credit").IsEnabled=true;
        Button("Secondary").IsEnabled=true;
        if (error is OperationCanceledException) { Home(); return; }
        failure=error;
        failed=error!=null;
        success=!failed;
        Show("Badge",true);
        var icon=Find<System.Windows.Shapes.Path>("ResultIcon");
        icon.Data=Geometry.Parse(failed ? "M12,2 V16 M12,22 V23" : "M1,12 L9,20 25,3");
        icon.Stroke=failed ? Brushes.LightSalmon : Accent;
        ExitCode=failed ? 1 : 0;
        RenderResult();
        Show("Secondary",failed || action!="uninstall");
    }

    void RenderResult() {
        string result=action=="uninstall" ? T("工作区、模型和运行环境仍保留在原安装目录。",
            "Your workspace, models and runtimes remain in the original installation folder.") :
            Build.Product+T(" 已就绪。\n"," is ready.\n")+Target;
        string title=Char.ToUpperInvariant(operation[0])+operation.Substring(1);
        Text("Heading").Text=T(verb+(failed ? "未完成" : "完成"),title+(failed ? " failed" : " complete"));
        Text("Description").Text=failed ? InstallerMessages.Message(failure,english) : result;
        Button("Primary").Content=failed ? T("重试","Retry") :
            action=="uninstall" ? T("完成","Done") : T("立即体验","Launch now");
        Button("Secondary").Content=failed ? T("返回","Back") : T("稍后启动","Launch later");
    }
}
