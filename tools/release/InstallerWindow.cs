// 光圈安装界面。界面只负责收集选择与显示进度，磁盘和系统登记由 WindowsHost 处理。
using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;

internal sealed class InstallerWindow {
    readonly string action, installed, verb;
    readonly Action<InstallerWindow> run;
    readonly ManualResetEventSlim resume = new ManualResetEventSlim(true);
    readonly string[] stages;
    bool expanded, busy, cancellable, success, failed;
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

    internal InstallerWindow(string action, string root, string installed, Action<InstallerWindow> run) {
        this.action = action;
        this.installed = installed;
        this.run = run;
        Target = root;
        verb = action=="install" ? "安装" : action=="uninstall" ? "卸载" :
            action=="verify" ? "校验" : action=="rollback" ? "回退" : "更新";
        stages = action=="uninstall" ? new[]{"检查安装目录","移除程序文件","清理安装记录"} :
            action=="rollback" ? new[]{"检查版本记录","校验上一版本","切换版本"} :
            action=="verify" ? new[]{"检查安装目录","校验程序文件","更新启动入口"} :
            new[]{"校验安装包","解压应用及图像处理引擎","校验程序文件","保存安装信息"};
        using (var stream = Asset("InstallerWindow.xaml")) View = (Window)XamlReader.Load(stream);
        View.Title = verb+" "+Build.Product;
        double scale = Math.Min(1,Math.Min(SystemParameters.WorkArea.Width/View.Width,SystemParameters.WorkArea.Height/View.Height));
        if (scale>0) { View.Width *= scale; View.Height *= scale; }
        using (var icon = Asset("app.ico"))
            View.Icon = BitmapFrame.Create(icon,BitmapCreateOptions.PreservePixelFormat,BitmapCacheOption.OnLoad);
        using (var image = Asset("aperture.jpg"))
            Find<Image>("Art").Source = BitmapFrame.Create(image,BitmapCreateOptions.None,BitmapCacheOption.OnLoad);
        Text("Product").Text = Build.Product;
        Text("CopyrightText").Text = "© 2026 "+Build.Copyright;
        Button("Credit").ToolTip = Build.Copyright+" · 软件许可协议";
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
        Home();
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
        Button("Secondary").Content="取消";
        Button("Custom").Content = expanded ? "收起   ︿" : "自定义安装  ﹀";
        Button("Primary").Content = action=="uninstall" ? "确认卸载" : action=="verify" ? "校验并更新入口" :
            action=="rollback" ? "回退到上一版本" : "立即"+verb;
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
        Text("Heading").Text = action=="verify" ? "已安装此版本" : verb+" "+Build.Product+"？";
        Text("Versions").Text = installed==Build.Version ? Build.Version+"  ·  不同构建" : installed+"    →    "+Build.Version;
        string detail = action=="uninstall" ? "将移除本机当前用户的所有桌面版本和快捷方式。" :
            action=="rollback" ? "将校验并启用上次安装的版本。" :
            action=="verify" ? "将检查文件并更新快捷方式。" : "将在原位置更新。";
        Text("Description").Text="请先退出工作台。"+detail+"\n保留设置、工作区、运行环境和模型。";
    }

    internal void SetShortcuts(bool menu, bool desktop) {
        Find<CheckBox>("UpdateMenu").IsChecked=menu;
        Find<CheckBox>("Desktop").IsChecked=desktop;
    }

    void Validate() {
        if (action!="install" || busy || success || failed) return;
        string path=Find<TextBox>("PathBox").Text.Trim().TrimEnd('\\');
        string error=null, space="需要约 "+(long)Math.Ceiling(Build.RequiredBytes/1048576.0)+" MB";
        try {
            if (path.Length<4 || path[1]!=':' || path[2]!='\\' || path.IndexOfAny(new[]{'*','?','/','"','<','>','|'})>=0 ||
                !String.Equals(Path.GetFullPath(path),path,StringComparison.OrdinalIgnoreCase) ||
                !String.Equals(Path.GetFileName(path),Build.Product+" Desktop",StringComparison.OrdinalIgnoreCase))
                error="请填写完整路径，末级目录为 "+Build.Product+" Desktop";
            else {
                Target=Path.Combine(Path.GetDirectoryName(path),Build.Product+" Desktop");
                var drive=new DriveInfo(Path.GetPathRoot(Target));
                if (drive.DriveType==DriveType.Network || !drive.IsReady) error="请选择可用的本地磁盘";
                else {
                    long available=drive.AvailableFreeSpace;
                    space+="   ·   可用 "+(available/1073741824.0).ToString("0.0")+" GB";
                    if (available<Build.RequiredBytes) error="磁盘空间不足，"+space;
                }
            }
        } catch (Exception) { error="无法读取目录，请重新选择安装位置"; }
        Text("DirectoryText").Text=expanded ? "安装位置" : Target;
        Text("DirectoryText").ToolTip=Target;
        Text("Space").Text=error ?? space;
        Text("Space").Foreground=error==null ? Muted : Brushes.LightSalmon;
        Button("Primary").IsEnabled=error==null && Checked("Agree");
        Button("Custom").IsEnabled=error==null || !expanded;
        if (error!=null && !expanded) { expanded=true; Home(); }
    }

    void Browse() {
        try {
            string folder=FolderPicker.Choose(new WindowInteropHelper(View).Handle,Path.GetDirectoryName(Target));
            if (!String.IsNullOrEmpty(folder)) {
                string title=Build.Product+" Desktop";
                Find<TextBox>("PathBox").Text=String.Equals(Path.GetFileName(folder),title,StringComparison.OrdinalIgnoreCase)
                    ? folder : Path.Combine(folder,title);
            }
        } catch (Exception ex) { Dialog("无法选择目录",ex.Message,false); }
    }

    void License(object sender, RoutedEventArgs e) {
        using (var reader = new StreamReader(Asset("PixelFlow.License")))
            Dialog("软件许可协议",reader.ReadToEnd(),false);
    }

    void Dialog(string title,string text,bool pause) {
        Text("DialogTitle").Text=title;
        Text("DialogText").Text=text;
        Show("Abort",pause);
        Button("Abort").Content="取消"+verb;
        Button("Back").Content=pause ? "继续"+verb : "关闭";
        Show("Overlay",true);
        Find<ScrollViewer>("Scroll").ScrollToTop();
        Button("Back").Focus();
    }

    void Dismiss(bool abort) {
        Show("Overlay",false);
        if (abort) cancelled=true;
        resume.Set();
        Button(busy ? "Secondary" : "Primary").Focus();
    }

    void AskCancel() {
        if (!cancellable || cancelled) return;
        resume.Reset();
        Dialog("确定取消"+verb+"？",action=="install" || action=="update"
            ? "已解压的临时文件会在下次安装时复用。"
            : "操作将停止，保留当前使用的版本。",true);
    }

    void Start() {
        if (busy || !Button("Primary").IsEnabled) return;
        if (success) {
            if (action!="uninstall") {
                try {
                    Process.Start(new ProcessStartInfo(Path.Combine(Target,"Launch.exe")) { WorkingDirectory=Target,UseShellExecute=false });
                } catch (Exception ex) { Dialog("启动失败",ex.Message,false); return; }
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
        Button("Secondary").Content="取消"+verb;
        Text("Heading").Text="正在"+verb+" "+Build.Product;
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
        Text("TaskName").Text=text;
        Item("Bar").Width=3.5*percent;
        int current = percent>=94 ? stages.Length-1 : percent<12 ? 0 : stages.Length==4 && percent>=72 ? 2 : 1;
        var list=Find<StackPanel>("Stages");
        for (int i=0;i<stages.Length;i++) {
            var row=(TextBlock)list.Children[i];
            row.Text=(i<current ? "✓    " : i==current ? "●    " : "○    ")+stages[i];
            row.Foreground=i<current ? Accent : i==current ? Brushes.White : Muted;
        }
    }

    internal void Finish(Exception error) {
        busy=false;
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
        failed=error!=null;
        success=!failed;
        Show("Badge",true);
        var icon=Find<System.Windows.Shapes.Path>("ResultIcon");
        icon.Data=Geometry.Parse(failed ? "M12,2 V16 M12,22 V23" : "M1,12 L9,20 25,3");
        icon.Stroke=failed ? Brushes.LightSalmon : Accent;
        ExitCode=failed ? 1 : 0;
        string result=action=="uninstall" ? "工作区、模型和运行环境仍保留在原安装目录。" :
            Build.Product+" 已就绪。\n"+Target;
        Text("Heading").Text=verb+(failed ? "未完成" : "完成");
        Text("Description").Text=failed ? error.Message : result;
        Button("Primary").Content=failed ? "重试" : action=="uninstall" ? "完成" : "立即体验";
        Button("Secondary").Content=failed ? "返回" : "稍后启动";
        Show("Secondary",failed || action!="uninstall");
    }
}
