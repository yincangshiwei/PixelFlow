// 安装器和启动器共享清单校验、回退和目录保护。只允许写入当前用户的独立产品目录。
using Microsoft.Win32;
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]

static class WindowsHost {
    const string Title = Build.Product + " Desktop";
    const string Owner = ".pixelflow-desktop-v1";
    const string Index = "release.sha256";
    const string Pending = ".installing";
    const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\" + Title;
    static string Root, Versions, Active, Launcher;
    static bool Testing;
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);

    static string Hash(Stream stream) {
        using (var algo = SHA256.Create()) {
            return BitConverter.ToString(algo.ComputeHash(stream)).Replace("-","").ToLowerInvariant();
        }
    }

    static string Digest(string path) {
        using (var f = File.OpenRead(path)) return Hash(f);
    }

    static void Require(bool valid, string reason) {
        if (!valid) throw new InvalidDataException(reason);
    }

    static void Physical(string path) {
        if (Directory.Exists(path) || File.Exists(path))
            Require((File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0, "安装路径包含重定向 " + path);
    }

    static string Child(string root, string relative) {
        var parts = relative.Split('/');
        foreach (string part in parts) {
            Require(part.Length>0 && part!="." && part!=".." &&
                part.IndexOfAny(Path.GetInvalidFileNameChars())<0 &&
                !part.EndsWith(".") && !part.EndsWith(" "), "无效的文件名 " + part);
            root = Path.Combine(root,part);
            Physical(root);
        }
        return root;
    }

    static string Slot(string key) {
        Require(Regex.IsMatch(key, @"\A[a-f0-9]{64}\z"), "版本记录已损坏");
        return Child(Versions,key.Substring(0,16));
    }

    static string Entry(string slot) { return Child(slot, Build.Product+".exe"); }

    // 仅对清单内文件使用扩展路径。即使系统未启用 LongPathsEnabled，
    // 解包、校验和卸载也能访问层级较深的 Python 依赖。启动和注册仍用普通路径。
    static string PayloadRoot(string folder) {
        if (folder.StartsWith(@"\\?\")) return folder;
        return folder.StartsWith(@"\\") ? @"\\?\UNC\" + folder.Substring(2) : @"\\?\" + folder;
    }

    static string[] State() {
        if (!File.Exists(Active)) return new string[0];
        var keys = File.ReadAllLines(Active);
        Require(keys.Length>=1 && keys.Length<=2,"版本记录已损坏");
        foreach (string key in keys) Slot(key);
        return keys;
    }

    static void Atomic(string path, Stream input) {
        string temp = Child(Root,".write-"+Guid.NewGuid().ToString("N"));
        using (var output = new FileStream(temp, FileMode.CreateNew, FileAccess.Write)) {
            input.CopyTo(output);
            output.Flush(true);
        }
        Physical(path);
        if (File.Exists(path)) File.Replace(temp,path,null);
        else File.Move(temp,path);
    }

    static void Switch(string next, string previous) {
        string value = next + "\n";
        if (previous!="" && previous!=next) value += previous+"\n";
        using (var data = new MemoryStream(Utf8.GetBytes(value))) Atomic(Active,data);
    }

    static string[] Manifest(string folder, string key) {
        var manifest = Child(folder,Index);
        Require(Digest(manifest)==key,"版本文件清单已改变");
        string[] lines = File.ReadAllLines(manifest);
        foreach (string line in lines)
            Require(Regex.IsMatch(line,@"\A[a-f0-9]{64}  .+\z"),"清单格式错误");
        return lines;
    }

    static void Verify(string folder, string key) {
        foreach (string line in Manifest(folder,key)) {
            string file = Child(PayloadRoot(folder),line.Substring(66));
            Require(Digest(file)==line.Substring(0,64),"文件校验未通过 " + file);
        }
        Require(File.Exists(Entry(folder)) &&
            File.Exists(Child(folder,"resources/engine/pixelflow-engine.exe")),"缺少程序文件");
    }

    static void TrimEmpty(string dir, string limit) {
        while (dir!=limit && Directory.Exists(dir) && !Directory.EnumerateFileSystemEntries(dir).Any()) {
            Directory.Delete(dir,false);
            dir = Path.GetDirectoryName(dir);
        }
    }

    // 有用户文件时留下目录的归属信息。重装只能认领有本次清单证明的目录。
    static void ForgetIfEmpty(string folder, string marker) {
        string file = Child(folder,marker);
        if (!Directory.EnumerateFileSystemEntries(folder).Any(p=>
                !String.Equals(p,file,StringComparison.OrdinalIgnoreCase))) File.Delete(file);
    }

    // 只移除有清单、摘要相符的程序文件。用户文件及已被修改的内容留在原处。
    static void RemoveSlot(string folder, string key, bool staged) {
        foreach (string line in Manifest(folder,key)) {
            var path = Child(PayloadRoot(folder),line.Substring(66));
            if (File.Exists(path) && (staged || Digest(path)==line.Substring(0,64))) File.Delete(path);
            TrimEmpty(Path.GetDirectoryName(path),PayloadRoot(folder));
        }
        ForgetIfEmpty(folder,Index);
        TrimEmpty(folder,Versions);
    }

    static bool Confirm(string message) {
        return Testing || MessageBox.Show(message,Title,MessageBoxButtons.OKCancel,
            MessageBoxIcon.Information,MessageBoxDefaultButton.Button2)==DialogResult.OK;
    }

    static WindowsIntegration Integration() {
        Require(!Testing,"隔离安装不可访问开始菜单与系统卸载项");
        var programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
        Require(!String.IsNullOrEmpty(programs),"找不到当前用户的开始菜单");
        return new WindowsIntegration(Title, Root, Launcher, Path.Combine(programs,Title+".lnk"),
                                      Registry.CurrentUser, UninstallKey);
    }

#if SETUP
    static void Extract(string folder) {
        using (var data = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip")) {
            Require(Hash(data)==Build.Archive, "安装文件校验失败，请重新获取安装包");
            data.Position=0;
            using (var archive = new ZipArchive(data,ZipArchiveMode.Read)) {
                Directory.CreateDirectory(folder);
                var index = Child(folder,Index);
                using (var src = archive.GetEntry(Index).Open()) Atomic(index,src);
                foreach (string line in Manifest(folder,Build.Manifest)) {
                    string entry = line.Substring(66);
                    string file = Child(PayloadRoot(folder),entry);
                    Directory.CreateDirectory(Path.GetDirectoryName(file));
                    if (File.Exists(file)) {
                        if (Digest(file)==line.Substring(0,64)) continue;
                        File.Delete(file);  // 同一临时槽内上次解包中断的文件
                    }
                    using (var src = archive.GetEntry(entry).Open())
                    using (var dest = new FileStream(file,FileMode.CreateNew)) src.CopyTo(dest);
                }
            }
        }
        Verify(folder,Build.Manifest);
    }

    static void Install() {
        if (!Testing) Integration().Check();
        var old = State();
        var final = Slot(Build.Manifest);
        // Windows 上防病毒扫描可能短时锁住子目录。解包和校验在同一槽内完成，
        // 只替换 active.txt 这一小文件。断电时仍由它指向完整的旧槽。
        string pending = Child(final,Pending);
        Directory.CreateDirectory(final);
        bool fresh = !Directory.EnumerateFileSystemEntries(final).Any();
        if (!fresh && !old.Contains(Build.Manifest) && !File.Exists(pending) && !File.Exists(Entry(final))) {
            // 上次卸载保留了用户新增或修改的文件。先逐个检查冲突，再进入可恢复的解包阶段。
            foreach (string line in Manifest(final,Build.Manifest)) {
                string path = Child(PayloadRoot(final),line.Substring(66));
                Require(!File.Exists(path) && !Directory.Exists(path),
                    "发现保留的同名文件，请先另存或移出再安装。\n"+path);
            }
            fresh = true;
        }
        if (fresh) {
            using (var data = new MemoryStream(Utf8.GetBytes(Build.Manifest))) Atomic(pending,data);
        }
        if (File.Exists(pending)) {
            Require(!old.Contains(Build.Manifest) && File.ReadAllText(pending)==Build.Manifest,"暂存记录无效");
            Extract(final);
            File.Delete(pending);
        } else Verify(final,Build.Manifest);
        using (var file = Assembly.GetExecutingAssembly().GetManifestResourceStream("Launch.exe"))
            Atomic(Launcher,file);
        if (old.Length==0 || old[0]!=Build.Manifest) Switch(Build.Manifest,old.Length==0?"":old[0]);
        if (!Testing) Integration().Register(Build.Version);
        if (!Testing) MessageBox.Show("安装完成，请从开始菜单启动。\n如需回退，可运行 Launch.exe --rollback。\n"+Root,Title);
    }
#else
    static void Rollback() {
        string[] pair = State();
        Require(pair.Length==2,"未找到可回退的版本");
        Verify(Slot(pair[1]),pair[1]);
        if (!Confirm("将切换到上一次安装的版本。请先关闭工作台。设置、历史与输出文件会保留。")) return;
        if (!Testing) Integration().Check();
        Switch(pair[1],pair[0]);
        if (!Testing) Integration().Register(FileVersionInfo.GetVersionInfo(Entry(Slot(pair[1]))).ProductVersion);
        if (!Testing) MessageBox.Show("已切换版本，请重新打开工作台。",Title);
    }

    static void Uninstall() {
        if (!Confirm("请先关闭工作台。卸载此用户安装的所有桌面版本？\n保留模型、预设、工作流、历史和输出文件。\n"+Root)) return;
        foreach (var dir in Directory.GetDirectories(Versions)) {
            string name = Path.GetFileName(dir);
            if (!Regex.IsMatch(name,@"\A[a-f0-9]{16}\z")) continue;
            Physical(dir);
            string manifest = Child(dir,Index);
            if (!File.Exists(manifest)) continue;
            string key = Digest(manifest);
            if (name==key.Substring(0,16)) {
                string pending = Child(dir,Pending);
                bool staged = File.Exists(pending) && File.ReadAllText(pending)==key;
                if (staged) File.Delete(pending);
                RemoveSlot(dir,key,staged);
            }
        }
        if (!Testing) Integration().Unregister();
        File.Delete(Active);
        File.Delete(Launcher);
        TrimEmpty(Versions,Root);
        ForgetIfEmpty(Root,Owner);
        TrimEmpty(Root,Path.GetDirectoryName(Root));
        if (!Testing) MessageBox.Show("已卸载。用户数据仍保留在原位置。",Title);
    }

    static void Run(string action) {
        if (action=="--rollback") Rollback();
        else if (action=="--uninstall" && !Testing) {
            // 从临时副本执行卸载，允许删除已退出的启动器。
            string copy = Path.Combine(Path.GetTempPath(),"PixelFlow-Uninstall-"+Guid.NewGuid().ToString("N")+".exe");
            File.Copy(Launcher,copy,false);
            Process.Start(copy,"--remove");
        } else if (action=="--remove" || (action=="--uninstall" && Testing)) Uninstall();
        else {
            string[] state = State();
            Require(state.Length>0,"尚未启用任何版本");
            string folder = Slot(state[0]);
            Manifest(folder,state[0]);
            if (action=="--verify") Verify(folder,state[0]);
            else {
                Require(!Testing && action=="","启动参数无效");
                Process.Start(new ProcessStartInfo(Entry(folder)) { WorkingDirectory=folder,UseShellExecute=false });
            }
        }
    }
#endif

    [STAThread]
    static int Main(string[] args) {
        AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling",false);
        AppContext.SetSwitch("Switch.System.IO.BlockLongPaths",false);
        try {
            string test = args.FirstOrDefault(a=>a.StartsWith("--test-dir="));
            Testing = test!=null;
            string parent = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs");
            if (Testing) {
                parent = Path.GetFullPath(test.Substring("--test-dir=".Length));
                Require(File.ReadAllText(Child(parent,".pf-install-test"))=="isolated","需要隔离的测试目录");
            } else {
                // 更新、回退、从临时副本卸载时均沿用此前注册的安装位置。
                using (var key = Registry.CurrentUser.OpenSubKey(UninstallKey)) {
                    string installed = key==null ? null : key.GetValue("InstallLocation") as string;
                    if (!String.IsNullOrEmpty(installed)) {
                        Require(Path.IsPathRooted(installed) && Path.GetFileName(installed)==Title,
                                "已注册的安装目录无效，请先检查 "+Title);
                        parent = Path.GetDirectoryName(Path.GetFullPath(installed));
                    }
#if SETUP
                    else {
                        using (var picker = new FolderBrowserDialog()) {
                            picker.Description = "选择安装位置。程序、runtime 环境和 models 权重将保存在所选目录下的 "+Title+" 文件夹。";
                            picker.SelectedPath = parent;
                            if (picker.ShowDialog()!=DialogResult.OK) return 0;
                            parent = picker.SelectedPath;
                        }
                    }
#endif
                }
            }
            Physical(parent);
            Root=Child(parent,Title);
            Versions=Child(Root,"versions");
            Launcher=Child(Root,"Launch.exe");
            Active=Child(Root,"active.txt");
            using (var mutex = new Mutex(false, @"Local\"+Build.Product+"-desktop-installer")) {
                try { Require(mutex.WaitOne(12000),"另一安装任务仍在运行"); }
                catch (AbandonedMutexException) { }
                try {
                    string marker=Child(Root,Owner);
#if SETUP
                    if (!Confirm("为当前用户安装 "+Title+" "+Build.Version+"？\n请先退出工作台。安装时会保留用户数据。\n"+Root)) return 0;
                    Directory.CreateDirectory(Root);
                    if (!Directory.EnumerateFileSystemEntries(Root).Any()) File.WriteAllText(marker,Title,Utf8);
#endif
                    Require(File.ReadAllText(marker)==Title,"此文件夹属于其他程序，已停止");
#if SETUP
                    Directory.CreateDirectory(Versions);
                    Install();
#else
                    Run(args.FirstOrDefault(a=>a!=test)??"");
#endif
                } finally { mutex.ReleaseMutex(); }
            }
            return 0;
        } catch (Exception ex) {
            if (!Testing) MessageBox.Show(ex.Message,Title,MessageBoxButtons.OK,MessageBoxIcon.Error);
            else {
                // WinExe 的验收进程只有重定向的错误管道，没有可更改编码的控制台。
                using (var error = Console.OpenStandardError()) {
                    byte[] bytes = Utf8.GetBytes(ex.ToString()+"\n");
                    error.Write(bytes,0,bytes.Length);
                }
            }
            return 1;
        }
    }
}
