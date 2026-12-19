using System;
using System.IO;
using System.Runtime.InteropServices;

// 从安装窗口的 STA 线程调用系统文件对话框，返回用户选择的父目录。
internal static class FolderPicker {
    const uint NoChangeDir=0x8, PickFolders=0x20, ForceFileSystem=0x40,
               PathMustExist=0x800, DontAddToRecent=0x02000000, FileSystemPath=0x80058000;
    const int Cancelled = unchecked((int)0x800704C7);

    internal static string Choose(IntPtr owner, string initialParent, bool english) {
        var dialog = (IFileDialog)new FileOpenDialog();
        try {
            dialog.SetOptions(dialog.GetOptions() | PickFolders | ForceFileSystem | PathMustExist |
                              NoChangeDir | DontAddToRecent);
            dialog.SetTitle(english ? "Choose the parent folder for installation" : "选择安装位置的父目录");
            dialog.SetOkButtonLabel(english ? "Select folder" : "选择此目录");
            Guid iid = typeof(IShellItem).GUID;
            IShellItem start;
            if (Directory.Exists(initialParent) &&
                SHCreateItemFromParsingName(initialParent,IntPtr.Zero,ref iid,out start)==0) {
                try { dialog.SetFolder(start); }
                finally { Marshal.ReleaseComObject(start); }
            }
            int status = dialog.Show(owner);
            if (status==Cancelled) return null;
            Marshal.ThrowExceptionForHR(status);
            IShellItem result = dialog.GetResult();
            try { return result.GetDisplayName(FileSystemPath); }
            finally { Marshal.ReleaseComObject(result); }
        } finally { Marshal.ReleaseComObject(dialog); }
    }

    [DllImport("shell32.dll", CharSet=CharSet.Unicode, ExactSpelling=true)]
    static extern int SHCreateItemFromParsingName(string path, IntPtr context, ref Guid iid, out IShellItem item);

    [ComImport, Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")]
    class FileOpenDialog {}

    // 按 Windows SDK 的 ShObjIdl_core.h 保留到所用方法为止的 COM 方法顺序。
    [ComImport, Guid("42F85136-DB7E-439C-85F1-E4075D135FC8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IFileDialog {
        [PreserveSig] int Show(IntPtr owner);
        void SetFileTypes(uint count, IntPtr filters);
        void SetFileTypeIndex(uint index);
        uint GetFileTypeIndex();
        uint Advise(IntPtr events);
        void Unadvise(uint cookie);
        void SetOptions(uint options);
        uint GetOptions();
        void SetDefaultFolder(IShellItem folder);
        void SetFolder(IShellItem folder);
        IShellItem GetFolder();
        IShellItem GetCurrentSelection();
        void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
        [return: MarshalAs(UnmanagedType.LPWStr)] string GetFileName();
        void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
        void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
        void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
        IShellItem GetResult();
    }

    [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellItem {
        IntPtr BindToHandler(IntPtr context, ref Guid handler, ref Guid iid);
        IShellItem GetParent();
        [return: MarshalAs(UnmanagedType.LPWStr)] string GetDisplayName(uint format);
    }
}
