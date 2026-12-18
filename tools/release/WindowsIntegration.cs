// Windows 系统集成。安装器传入当前用户的卸载项和程序菜单，验收使用独立目录和临时注册表项。
using Microsoft.Win32;
using System;
using System.IO;
using System.Runtime.InteropServices;

internal sealed class WindowsIntegration {
    readonly string title, root, launcher, shortcut, subkey;
    readonly RegistryKey parent;
    readonly RegistryOptions options;
    string Command { get { return "\""+launcher+"\" --uninstall"; } }

    internal WindowsIntegration(string productTitle, string installRoot, string launcherPath,
                                string shortcutPath, RegistryKey registry, string keyPath,
                                RegistryOptions registryOptions=RegistryOptions.None) {
        title = productTitle;
        root = installRoot;
        launcher = launcherPath;
        shortcut = shortcutPath;
        parent = registry;
        subkey = keyPath;
        options = registryOptions;
    }

    static bool Same(object value, string expected) {
        return string.Equals(value as string, expected, StringComparison.OrdinalIgnoreCase);
    }

    bool Owned(RegistryKey key) {
        return Same(key.GetValue("InstallLocation"),root) && Same(key.GetValue("UninstallString"),Command);
    }

    bool Link(bool save) {
        if (!save && !File.Exists(shortcut)) return true;
        if (Directory.Exists(shortcut) || (File.Exists(shortcut) &&
            (File.GetAttributes(shortcut) & FileAttributes.ReparsePoint)!=0)) return false;
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        try {
            dynamic link = shell.CreateShortcut(shortcut);
            try {
                if (File.Exists(shortcut) && (!Same(link.TargetPath,launcher) ||
                    !String.IsNullOrEmpty(link.Arguments))) return false;
                if (save) {
                    link.TargetPath = launcher;
                    link.WorkingDirectory = root;
                    link.IconLocation = launcher+",0";
                    link.Save();
                }
                return true;
            } finally { Marshal.FinalReleaseComObject(link); }
        } finally { Marshal.FinalReleaseComObject(shell); }
    }

    internal void Check() {
        using (var key = parent.OpenSubKey(subkey)) {
            if (key!=null && !Owned(key))
                throw new InvalidDataException("同名卸载记录属于其他安装，已停止。请先检查 "+title);
        }
        if (Directory.Exists(shortcut) || !Link(false))
            throw new InvalidDataException("同名快捷方式指向其他程序，已停止。请先检查 "+shortcut);
    }

    internal void Register(string version) {
        Check();
        if (!Link(true)) throw new InvalidDataException("快捷方式已改变，无法写入 "+shortcut);
        using (var key = parent.CreateSubKey(subkey, RegistryKeyPermissionCheck.ReadWriteSubTree,options)) {
            key.SetValue("DisplayName",title);
            key.SetValue("DisplayVersion",version);
            key.SetValue("InstallLocation",root);
            key.SetValue("DisplayIcon",launcher+",0");
            key.SetValue("UninstallString",Command);
            key.SetValue("NoModify",1,RegistryValueKind.DWord);
            key.SetValue("NoRepair",1,RegistryValueKind.DWord);
        }
    }

    internal void Unregister() {
        if (File.Exists(shortcut) && Link(false)) File.Delete(shortcut);
        using (var key = parent.OpenSubKey(subkey,true)) {
            if (key==null || !Owned(key)) return;
            foreach (string name in new [] {"DisplayName","DisplayVersion","InstallLocation","DisplayIcon",
                                           "UninstallString","NoModify","NoRepair"})
                key.DeleteValue(name,false);
            if (key.ValueCount!=0 || key.SubKeyCount!=0) return;
        }
        parent.DeleteSubKey(subkey,false);
    }
}
