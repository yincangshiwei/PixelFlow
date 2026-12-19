// Windows 系统集成。安装器传入当前用户的卸载项、程序菜单和桌面，验收使用独立目录和临时注册表项。
using Microsoft.Win32;
using System;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;

// 仅安装器自身的错误附带英文。保留 InvalidDataException 和中文原文，供命令行与隔离验收使用。
internal static class InstallerMessages {
    static readonly object EnglishText = new object();

    internal static bool UseEnglish {
        get { return String.Equals(CultureInfo.CurrentUICulture.TwoLetterISOLanguageName,"en",StringComparison.OrdinalIgnoreCase); }
    }

    internal static InvalidDataException Error(string chinese, string english, string value=null) {
        var error = new InvalidDataException(String.Format(CultureInfo.InvariantCulture,chinese,value));
        error.Data[EnglishText] = String.Format(CultureInfo.InvariantCulture,english,value);
        return error;
    }

    internal static string Message(Exception error, bool english) {
        if (error==null) return String.Empty;
        if (english && error is InvalidDataException)
            return (error.Data[EnglishText] as string) ?? error.Message;
        return error.Message;
    }
}

internal sealed class WindowsIntegration {
    const string MenuValue = "StartMenuShortcut", DesktopValue = "DesktopShortcut";
    readonly string title, root, launcher, menuPath, desktopPath, subkey;
    readonly RegistryKey parent;
    readonly RegistryOptions options;
    string Command { get { return "\""+launcher+"\" --uninstall"; } }

    internal WindowsIntegration(string productTitle, string installRoot, string launcherPath,
                                string shortcutPath, RegistryKey registry, string keyPath,
                                RegistryOptions registryOptions=RegistryOptions.None, string desktopShortcut=null) {
        title = productTitle;
        root = installRoot;
        launcher = launcherPath;
        menuPath = shortcutPath;
        desktopPath = desktopShortcut;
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

    void CheckOwner(RegistryKey key) {
        if (key!=null && !Owned(key))
            throw InstallerMessages.Error("同名卸载记录属于其他安装，已停止。请先检查 {0}",
                "The uninstall entry belongs to another installation. Check the existing installation of {0} before continuing.",title);
    }

    // 旧版固定创建开始菜单项，没有桌面项。新版按登记的选择升级和回退。
    static bool Enabled(RegistryKey key, string name) {
        return Object.Equals(key.GetValue(name,name==MenuValue ? 1 : 0),1);
    }

    internal void ReadShortcuts(out bool menu, out bool desktop) {
        using (var key = parent.OpenSubKey(subkey)) {
            CheckOwner(key);
            menu = key==null || Enabled(key,MenuValue);
            desktop = key!=null && Enabled(key,DesktopValue);
        }
    }

    bool Link(string shortcut, bool save) {
        if (String.IsNullOrEmpty(shortcut) || Directory.Exists(shortcut)) return false;
        if (File.Exists(shortcut)) {
            if ((File.GetAttributes(shortcut) & FileAttributes.ReparsePoint)!=0) return false;
        } else if (!save) return true;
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

    void CheckLink(string shortcut, bool desktop) {
        if (String.IsNullOrEmpty(shortcut))
            throw desktop
                ? InstallerMessages.Error("找不到当前用户的桌面目录","The desktop folder for the current user could not be found.")
                : InstallerMessages.Error("找不到当前用户的开始菜单目录","The Start menu folder for the current user could not be found.");
        if (!Link(shortcut,false))
            throw InstallerMessages.Error("同名快捷方式指向其他程序，已停止。请先检查 {0}",
                "A shortcut with the same name points to another program. Check the shortcut before continuing.\n{0}",shortcut);
    }

    internal void Check(bool menu, bool desktop) {
        using (var key = parent.OpenSubKey(subkey)) CheckOwner(key);
        if (menu) CheckLink(menuPath,false);
        if (desktop) CheckLink(desktopPath,true);
    }

    internal void Check() {
        bool menu, desktop;
        ReadShortcuts(out menu,out desktop);
        Check(menu,desktop);
    }

    void RemoveLink(RegistryKey key, string name, string shortcut) {
        if (Enabled(key,name) && File.Exists(shortcut) && Link(shortcut,false)) File.Delete(shortcut);
    }

    internal void Register(string version) {
        bool menu, desktop;
        ReadShortcuts(out menu,out desktop);
        Register(version,menu,desktop);
    }

    internal void Register(string version, bool menu, bool desktop) {
        Check(menu,desktop);
        if (menu && !Link(menuPath,true)) throw InstallerMessages.Error("快捷方式已改变，无法写入 {0}",
            "The shortcut has changed and could not be updated.\n{0}",menuPath);
        if (desktop && !Link(desktopPath,true)) throw InstallerMessages.Error("快捷方式已改变，无法写入 {0}",
            "The shortcut has changed and could not be updated.\n{0}",desktopPath);
        using (var key = parent.CreateSubKey(subkey, RegistryKeyPermissionCheck.ReadWriteSubTree,options)) {
            if (key.ValueCount!=0) {
                CheckOwner(key);
                if (!menu) RemoveLink(key,MenuValue,menuPath);
                if (!desktop) RemoveLink(key,DesktopValue,desktopPath);
            }
            key.SetValue("DisplayName",title);
            key.SetValue("DisplayVersion",version);
            key.SetValue("InstallLocation",root);
            key.SetValue("DisplayIcon",launcher+",0");
            key.SetValue("UninstallString",Command);
            key.SetValue("NoModify",1,RegistryValueKind.DWord);
            key.SetValue("NoRepair",1,RegistryValueKind.DWord);
            key.SetValue(MenuValue,menu ? 1 : 0,RegistryValueKind.DWord);
            key.SetValue(DesktopValue,desktop ? 1 : 0,RegistryValueKind.DWord);
        }
    }

    internal void Unregister() {
        using (var key = parent.OpenSubKey(subkey,true)) {
            if (key==null || !Owned(key)) return;
            RemoveLink(key,MenuValue,menuPath);
            RemoveLink(key,DesktopValue,desktopPath);
            foreach (string name in new [] {"DisplayName","DisplayVersion","InstallLocation","DisplayIcon",
                                           "UninstallString","NoModify","NoRepair",MenuValue,DesktopValue})
                key.DeleteValue(name,false);
            if (key.ValueCount!=0 || key.SubKeyCount!=0) return;
        }
        parent.DeleteSubKey(subkey,false);
    }
}
