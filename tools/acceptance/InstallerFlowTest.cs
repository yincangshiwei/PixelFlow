// 仅从可信本地 Setup 加载真实界面和安装逻辑。跳过 Main、ShowDialog 和系统注册。
using System;
using System.ComponentModel;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;

[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]
static class InstallerFlowTest {
    const BindingFlags Static = BindingFlags.Static | BindingFlags.NonPublic;
    static Action<string,string> execute;
    static Window view;
    static string parent;

    static void Require(bool valid, string message) {
        if (!valid) throw new InvalidOperationException(message);
    }

    static void Run(object window) {
        Require(!view.Dispatcher.CheckAccess() && Thread.CurrentThread.GetApartmentState()==ApartmentState.STA,
                "安装委托未在独立 STA 线程运行");
        execute(parent,"");
    }

    static void Click(string name) {
        var button=(Button)view.FindName(name);
        Require(!view.IsVisible && button.IsEnabled && button.Visibility==Visibility.Visible,"按钮不可用 "+name);
        button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    }

    static void Attempt(bool cancel) {
        var progress=(FrameworkElement)view.FindName("ProgressArea");
        var percent=(TextBlock)view.FindName("Percent");
        bool aborted=false;
        var frame=new DispatcherFrame();
        var text=DependencyPropertyDescriptor.FromProperty(TextBlock.TextProperty,typeof(TextBlock));
        var visible=DependencyPropertyDescriptor.FromProperty(UIElement.VisibilityProperty,progress.GetType());
        EventHandler changed=delegate {
            // 在工作线程同步汇报解包进度时取消，避免依赖特定磁盘速度或定时器。
            int value=int.Parse(percent.Text.TrimEnd('%'));
            if (cancel && !aborted && value>12 && value<72) {
                Click("Secondary");
                Require(((UIElement)view.FindName("Overlay")).Visibility==Visibility.Visible,"未弹出取消确认");
                Click("Abort");
                aborted=true;
            }
        };
        EventHandler done=delegate {
            if (progress.Visibility==Visibility.Collapsed) frame.Continue=false;
        };
        text.AddValueChanged(percent,changed);
        visible.AddValueChanged(progress,done);
        Click("Primary");
        Dispatcher.PushFrame(frame);
        text.RemoveValueChanged(percent,changed);
        visible.RemoveValueChanged(progress,done);
        Require(aborted==cancel && (cancel || percent.Text=="100%"),
                "进度异常 "+((TextBlock)view.FindName("Description")).Text);
    }

    static void Test(string setup) {
        var assembly=Assembly.LoadFile(setup);
        var host=assembly.GetType("WindowsHost",true);
        host.GetField("Testing",Static).SetValue(null,true);
        execute=(Action<string,string>)Delegate.CreateDelegate(typeof(Action<string,string>),host.GetMethod("Execute",Static));
        var build=assembly.GetType("Build",true);
        string product=(string)build.GetField("Product",Static).GetRawConstantValue();
        string key=(string)build.GetField("Manifest",Static).GetRawConstantValue();
        string root=Path.Combine(parent,product+" Desktop");
        string active=Path.Combine(root,"active.txt"), launcher=Path.Combine(root,"Launch.exe");
        string slot=Path.Combine(root,"versions",key.Substring(0,16));
        Require(!Directory.Exists(root),"测试目录已被使用");
        var type=assembly.GetType("InstallerWindow",true);
        const BindingFlags instance=BindingFlags.NonPublic|BindingFlags.Instance;
        var run=Delegate.CreateDelegate(typeof(Action<>).MakeGenericType(type),typeof(InstallerFlowTest).GetMethod("Run",Static));
        var ui=type.GetConstructors(instance).Single().Invoke(new object[]{"install",root,null,run});
        view=(Window)type.GetProperty("View",instance).GetValue(ui);
        host.GetField("Ui",Static).SetValue(null,ui);
        ((CheckBox)view.FindName("Agree")).IsChecked=true;
        Attempt(true);
        Require(!File.Exists(active) && !File.Exists(launcher) && File.Exists(Path.Combine(slot,".installing")),
                "中止后发现版本已切换或暂存丢失");
        Require(((UIElement)view.FindName("Agreement")).Visibility==Visibility.Visible,"取消后未返回安装首页");
        Attempt(false);
        Require(File.ReadAllText(active).Trim()==key && !File.Exists(Path.Combine(slot,".installing")) &&
                File.Exists(Path.Combine(slot,product+".exe")) && (int)type.GetProperty("ExitCode",instance).GetValue(ui)==0,
                "重试后未启用完整版本");
        using (var sha=SHA256.Create())
        using (var source=assembly.GetManifestResourceStream("Launch.exe"))
        using (var file=File.OpenRead(launcher))
            Require(sha.ComputeHash(source).SequenceEqual(sha.ComputeHash(file)),"启动器与内嵌资源不一致");
    }

    [STAThread]
    static int Main(string[] args) {
        try {
            AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling",false);
            AppContext.SetSwitch("Switch.System.IO.BlockLongPaths",false);
            Require(args.Length==2 && args[1].StartsWith("--test-dir="),"需要临时测试目录");
            parent=Path.GetFullPath(args[1].Substring("--test-dir=".Length));
            Require(File.ReadAllText(Path.Combine(parent,".pf-install-test"))=="isolated","缺少隔离标记");
            Test(args[0]);
            return 0;
        } catch (Exception e) {
            byte[] bytes=Encoding.UTF8.GetBytes(e.ToString());
            Console.OpenStandardError().Write(bytes,0,bytes.Length);
            return 1;
        }
    }
}
