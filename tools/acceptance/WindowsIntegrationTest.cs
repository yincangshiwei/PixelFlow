// 编译时链接生产版 WindowsIntegration.cs。只在新建的临时文件夹及易失注册表键测试。
using Microsoft.Win32;
using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

internal static class WindowsIntegrationTest {
    const string Title = "PixelFlow 测试 Desktop";
    const string ProductKey = "IsolatedDesktop";
    static void Require(bool value, string reason) {
        if (!value) throw new Exception(reason);
    }
    static void Reject(WindowsIntegration integration, bool both=false) {
        bool stopped = false;
        try {
            if (both) integration.Register("9.9.9",true,true);
            else integration.Register("9.9.9");
        }
        catch (InvalidDataException) { stopped = true; }
        Require(stopped,"未保护同名记录");
    }

    static void VerifyPreferences(WindowsIntegration integration, bool menu, bool desktop) {
        bool actualMenu, actualDesktop;
        integration.ReadShortcuts(out actualMenu,out actualDesktop);
        Require(actualMenu==menu && actualDesktop==desktop,"未保留快捷方式选项");
    }

    static void TestShortcuts(string temp, RegistryKey parent, string root, string launcher, string menu) {
        string folder = Directory.CreateDirectory(Path.Combine(temp,"桌面")).FullName;
        string desktop = Path.Combine(folder,Title+".lnk");
        var integration = new WindowsIntegration(Title,root,launcher,menu,parent,ProductKey,
                                                 RegistryOptions.Volatile,desktop);
        foreach (bool withMenu in new [] {true,false}) {
            foreach (bool withDesktop in new [] {true,false}) {
                integration.Check(withMenu,withDesktop);
                integration.Register("2.0.0",withMenu,withDesktop);
                VerifyPreferences(integration,withMenu,withDesktop);
                integration.Check();
                integration.Register("2.1.0");
                integration.Register("2.0.0");
                VerifyPreferences(integration,withMenu,withDesktop);
                Require(File.Exists(menu)==withMenu && File.Exists(desktop)==withDesktop,"升级或回退改变了快捷方式");
                if (withMenu) VerifyLink(menu,launcher,root,null);
                if (withDesktop) VerifyLink(desktop,launcher,root,null);
                integration.Unregister();
                Require(!File.Exists(menu) && !File.Exists(desktop) && parent.SubKeyCount==0,"快捷方式未清理");
            }
        }
        Console.WriteLine("✓ 开始菜单与桌面的四种选择，升级、回退和卸载");

        integration.Register("1.9.0",true,false);
        using (var key = parent.OpenSubKey(ProductKey,true)) {
            key.DeleteValue("StartMenuShortcut");
            key.DeleteValue("DesktopShortcut");
        }
        VerifyPreferences(integration,true,false);
        integration.Register("2.0.0");
        Require(File.Exists(menu) && !File.Exists(desktop),"旧版本升级意外新增桌面快捷方式");
        integration.Register("2.1.0",false,true);
        Require(!File.Exists(menu) && File.Exists(desktop),"无法更换快捷方式");
        File.Copy(desktop,menu);
        integration.Unregister();
        Require(File.Exists(menu) && !File.Exists(desktop),"误删用户自行创建的快捷方式");
        File.Delete(menu);
        Console.WriteLine("✓ 旧版只保留菜单，改选后仅移除原先登记的快捷方式");

        string source = Assembly.GetExecutingAssembly().Location;
        integration.Register("2.0.0",false,true);
        VerifyLink(desktop,launcher,root,source);
        Reject(integration,true);
        Require(!File.Exists(menu),"未在写入开始菜单前检查桌面冲突");
        integration.Unregister();
        VerifyLink(desktop,source,temp,null);
        integration.Register("2.0.0",true,false);
        integration.Unregister();
        VerifyLink(desktop,source,temp,null);
        File.Delete(desktop);
        Directory.CreateDirectory(desktop);
        Reject(integration,true);
        Directory.Delete(desktop);
        File.WriteAllText(desktop,"keep");
        Reject(integration,true);
        Require(File.ReadAllText(desktop)=="keep","同名普通文件被覆盖");
        File.Delete(desktop);
        Require(!File.Exists(menu) && parent.SubKeyCount==0,"冲突检查后意外写入记录");
        integration.Register("2.0.0",true,true);
        File.WriteAllText(desktop,"keep");
        integration.Unregister();
        Require(!File.Exists(menu) && parent.SubKeyCount==0 && File.ReadAllText(desktop)=="keep",
                "卸载未保留同名普通文件或清理自有记录");
        File.Delete(desktop);
        Console.WriteLine("✓ 保留同名目录与改指向的桌面链接，未选中桌面时不覆盖同名文件");
    }

    static void VerifyLink(string linkPath, string target, string root, string replace) {
        Require(File.Exists(linkPath),"未创建快捷方式");
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic link = shell.CreateShortcut(linkPath);
        try {
            Require(String.Equals((string)link.TargetPath,target,StringComparison.OrdinalIgnoreCase),"链接目标不符");
            Require(String.Equals((string)link.WorkingDirectory,root,StringComparison.OrdinalIgnoreCase),"工作目录不符");
            if (replace!=null) {
                link.TargetPath = replace;
                link.WorkingDirectory = Path.GetDirectoryName(replace);
                link.Save();
            }
        } finally {
            Marshal.FinalReleaseComObject(link);
            Marshal.FinalReleaseComObject(shell);
        }
    }
    static void Run(string temp, RegistryKey parent) {
        string root = Directory.CreateDirectory(Path.Combine(temp,Title)).FullName;
        string launcher = Path.Combine(root,"Launch.exe");
        string source = Assembly.GetExecutingAssembly().Location;
        File.Copy(source, launcher);
        string menu = Directory.CreateDirectory(Path.Combine(temp,@"Start Menu\Programs")).FullName;
        string shortcut = Path.Combine(menu,Title+".lnk");
        var integration = new WindowsIntegration(Title,root,launcher,shortcut,parent,ProductKey,
                                                 RegistryOptions.Volatile);
        foreach (string version in new [] {"1.9.0","2.0.0","1.9.0"}) {
            integration.Register(version);
            VerifyLink(shortcut,launcher,root,null);
            using (var key = parent.OpenSubKey(ProductKey)) {
                Require((string)key.GetValue("DisplayName")==Title,"产品名称不符");
                Require((string)key.GetValue("InstallLocation")==root,"安装目录不符");
                Require((string)key.GetValue("DisplayVersion")==version,"版本不符");
                Require((string)key.GetValue("DisplayIcon")==launcher+",0","图标不符");
                Require((string)key.GetValue("UninstallString")=="\""+launcher+"\" --uninstall","卸载命令不符");
                Require(key.GetValueKind("NoModify")==RegistryValueKind.DWord &&
                        (int)key.GetValue("NoRepair")==1,"卸载项属性不符");
            }
        }
        integration.Unregister();
        Require(!File.Exists(shortcut) && parent.SubKeyCount==0,"未清除自有记录");
        Console.WriteLine("✓ Windows 快捷方式和卸载信息创建、更新、回退、移除");
        integration.Register("2.0.0");
        VerifyLink(shortcut,launcher,root,source);
        Reject(integration);
        integration.Unregister();
        VerifyLink(shortcut,source,temp,null);
        Require(parent.SubKeyCount==0,"自身卸载项未删除");
        File.Delete(shortcut);
        integration.Register("2.0.0");
        using (var key = parent.OpenSubKey(ProductKey,true)) {
            key.SetValue("InstallLocation",temp);
        }
        Reject(integration);
        integration.Unregister();
        using (var key = parent.OpenSubKey(ProductKey)) {
            Require((string)key.GetValue("InstallLocation")==temp,"误删其他安装记录");
        }
        parent.DeleteSubKey(ProductKey);
        integration.Register("2.0.0");
        using (var key = parent.OpenSubKey(ProductKey,true)) key.SetValue("Extra","keep");
        integration.Unregister();
        using (var key = parent.OpenSubKey(ProductKey)) {
            Require(key.ValueCount==1 && (string)key.GetValue("Extra")=="keep","误删附加数据");
        }
        parent.DeleteSubKey(ProductKey);
        Console.WriteLine("✓ 保留已改指向、同名外部卸载项和附加值");
        TestShortcuts(temp,parent,root,launcher,shortcut);
    }
    [STAThread]
    static int Main() {
        try {
            Console.OutputEncoding = new System.Text.UTF8Encoding(false);
            Execute();
            return 0;
        } catch (Exception ex) {
            Console.Error.WriteLine(ex.ToString());
            return 1;
        }
    }
    static void Execute() {
        string temp = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        Require(File.ReadAllText(Path.Combine(temp,".isolated"))=="integration-test","需要隔离测试目录");
        string name = @"Software\PixelFlow-Test-"+Guid.NewGuid().ToString("N");
        Require(Registry.CurrentUser.OpenSubKey(name)==null,"验收标识已占用");
        try {
            using (var parent = Registry.CurrentUser.CreateSubKey(name,RegistryKeyPermissionCheck.ReadWriteSubTree,
                                                                 RegistryOptions.Volatile)) Run(temp,parent);
        } finally {
            using (var parent = Registry.CurrentUser.OpenSubKey(name,true))
                if (parent!=null) parent.DeleteSubKey(ProductKey,false);
            Registry.CurrentUser.DeleteSubKey(name,false);
        }
        Require(Registry.CurrentUser.OpenSubKey(name)==null,"临时注册表项清理失败");
        Console.WriteLine("✓ 临时注册表项已清理");
    }
}
