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
    static void Reject(WindowsIntegration integration) {
        bool stopped = false;
        try { integration.Register("9.9.9"); }
        catch (InvalidDataException) { stopped = true; }
        Require(stopped,"未保护同名记录");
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
