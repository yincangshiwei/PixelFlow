"""运行 Windows 输入验收。临时窗口站拥有独立剪贴板，禁止向用户桌面读写。"""
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


def winapi(dll,name,restype,*args):
    fn = getattr(dll,name)
    fn.restype = restype
    fn.argtypes = args
    return fn


def check(value):
    if not value:
        raise c.WinError(c.get_last_error())
    return value


def object_name(user,handle):
    text = c.create_unicode_buffer(512)
    size = w.DWORD()
    info = winapi(user,"GetUserObjectInformationW",w.BOOL,w.HANDLE,c.c_int,w.LPVOID,w.DWORD,w.LPVOID)
    check(info(handle,2,text,c.sizeof(text),c.byref(size)))
    return text.value


def station_name(user):
    return object_name(user,check(winapi(user,"GetProcessWindowStation",w.HANDLE)()))


def require_tray_desktop(user):
    thread = winapi(c.WinDLL("kernel32"),"GetCurrentThreadId",w.DWORD)()
    handle = check(winapi(user,"GetThreadDesktop",w.HANDLE,w.DWORD)(thread))
    name = object_name(user,handle)
    if not name.startswith("PFTray_") or name != os.environ.get("PF_TRAY_DESKTOP"):
        raise RuntimeError("托盘测试需要独立测试桌面")
    return name


def require_private(user):
    actual = station_name(user)
    if not actual.startswith("PFTest_") or actual != os.environ.get("PF_INPUT_STATION"):
        raise RuntimeError("输入测试只能在本次专用窗口站内执行")
    return actual


def choose(user,params):
    """专用窗口站内选取文件。独立测试桌面仅检查另存默认名并取消。"""
    inspect_save = params.get("inspectSave",False)
    if inspect_save:
        require_tray_desktop(user)
    else:
        require_private(user)
    root = Path(params["root"]).resolve()
    file = Path(params["path"]).resolve()
    if (not (root/".isolated").is_file() or not file.is_relative_to(root) or not file.exists()
            or root.parent!=(ROOT/"desktop/test-results").resolve()):
        raise RuntimeError("原生对话框只能选取本次验收文件")
    titles = ("另存为",) if inspect_save else ("添加图片、相机 RAW 或文档","递归添加文件夹")
    process_id = winapi(user,"GetWindowThreadProcessId",w.DWORD,w.HWND,w.LPVOID)
    get_class = winapi(user,"GetClassNameW",c.c_int,w.HWND,w.LPWSTR,c.c_int)
    get_title = winapi(user,"GetWindowTextW",c.c_int,w.HWND,w.LPWSTR,c.c_int)
    child_id = winapi(user,"GetDlgCtrlID",c.c_int,w.HWND)
    parent = winapi(user,"GetParent",w.HWND,w.HWND)
    visible = winapi(user,"IsWindowVisible",w.BOOL,w.HWND)
    show = winapi(user,"ShowWindow",w.BOOL,w.HWND,c.c_int)
    exists = winapi(user,"IsWindow",w.BOOL,w.HWND)
    activate = winapi(user,"SetForegroundWindow",w.BOOL,w.HWND)
    post = winapi(user,"PostMessageW",w.BOOL,w.HWND,w.UINT,w.WPARAM,w.LPARAM)
    send = winapi(user,"SendMessageTimeoutW",w.LPARAM,w.HWND,w.UINT,w.WPARAM,w.LPVOID,
                  w.UINT,w.UINT,w.LPVOID)
    callback = c.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    enum = winapi(user,"EnumWindows",w.BOOL,callback,w.LPARAM)
    children = winapi(user,"EnumChildWindows",w.BOOL,w.HWND,callback,w.LPARAM)

    def kind(hwnd):
        text = c.create_unicode_buffer(256)
        get_class(hwnd,text,len(text))
        return text.value

    def owned(hwnd,_):
        pid = w.DWORD()
        process_id(hwnd,c.byref(pid))
        title = c.create_unicode_buffer(192)
        get_title(hwnd,title,len(title))
        if visible(hwnd) or kind(hwnd)=="#32770":
            seen.add((pid.value,kind(hwnd),title.value[:64]))
        # Electron 在部分 Windows 版本用独立的文件选择器进程。窗口须位于本次
        # 隔离桌面，且同时满足原生对话框类名和应用传入的完整标题。
        if kind(hwnd)=="#32770" and title.value in titles:
            dialogs.append(hwnd)
        return True

    def controls(hwnd,_):
        items.append((hwnd,kind(hwnd),child_id(hwnd),child_id(parent(hwnd))))
        return True

    deadline = time.monotonic()+18
    dialogs,items,seen = [],[],set()
    while time.monotonic()<deadline:
        dialogs.clear()
        items.clear()
        enum(callback(owned),0)
        if len(dialogs)==1:
            children(dialogs[0],callback(controls),0)
            # 旧版文件名位于 cmb13，现代另存对话框使用 1001，选择目录时改用 edt1。
            edit = next((h for h,k,i,p in items if k=="Edit" and
                         (p==1148 or i==1148 or (inspect_save and i==1001) or (file.is_dir() and i==1152))),None)
            ok = next((h for h,k,i,p in items if k=="Button" and i==1),None)
            if edit and ok:
                # 父窗口以隐藏方式启动。仅在独立测试桌面激活文件对话框，等它填好初始目录。
                dialog = dialogs[0]
                show(dialog,1)
                activate(dialog)
                time.sleep(.7)
                result = c.c_size_t()
                if inspect_save:
                    try:
                        current = c.create_unicode_buffer(1024)
                        check(send(edit,0x000D,len(current),current,2,3000,c.byref(result)))  # WM_GETTEXT
                        print(current.value,flush=True)
                    finally:
                        check(post(dialog,0x0010,0,0))  # WM_CLOSE，不确认写入
                    return
                text = c.create_unicode_buffer(str(file))
                check(send(edit,0x000C,0,text,2,3000,c.byref(result)))  # WM_SETTEXT
                time.sleep(.2)
                check(post(dialog,0x0111,1,ok))  # WM_COMMAND, IDOK
                observed = []
                for attempt in range(50):
                    if not exists(dialog):
                        return
                    if attempt in (10,30) and file.is_dir():
                        # 部分 Windows 版本先进入指定文件夹，第二次确认才返回该目录。
                        # 核对目标目录名，避免在对话框仍显示初始目录时误选。
                        current = c.create_unicode_buffer(1024)
                        if send(edit,0x000D,len(current),current,2,1000,c.byref(result)):
                            observed.append(current.value)
                            if current.value.casefold() in (file.name.casefold(),str(file).casefold()):
                                check(post(dialog,0x0111,1,ok))
                    time.sleep(.1)
                enum(callback(owned),0)
                post(dialog,0x0010,0,0)
                raise RuntimeError(f"原生文件选择窗口未关闭 {seen} {observed} {[(k,i,p) for _,k,i,p in items if k in ('Edit','Button')]}")
        time.sleep(.12)
    if len(dialogs)==1:
        post(dialogs[0],0x0010,0,0)
    raise RuntimeError(f"未找到文件名和确认按钮 {seen} {[(k,i,p) for _,k,i,p in items]}")


def html_format(html,source):
    header = ("Version:1.0\r\nStartHTML:{:010}\r\nEndHTML:{:010}\r\n"
              "StartFragment:{:010}\r\nEndFragment:{:010}\r\nSourceURL:"+source+"\r\n")
    start = len(header.format(0,0,0,0).encode())
    before = b"<html><body><!--StartFragment-->"
    after = b"<!--EndFragment--></body></html>"
    content = html.encode("utf8")
    first = start+len(before)
    last = first+len(content)
    return header.format(start,last+len(after),first,last).encode()+before+content+after+b"\0"


def fill(user,content):
    require_private(user)
    from io import BytesIO
    from PIL import Image
    kernel = c.WinDLL("kernel32",use_last_error=True)
    alloc = winapi(kernel,"GlobalAlloc",w.HANDLE,w.UINT,c.c_size_t)
    lock = winapi(kernel,"GlobalLock",w.LPVOID,w.HANDLE)
    unlock = winapi(kernel,"GlobalUnlock",w.BOOL,w.HANDLE)
    register = winapi(user,"RegisterClipboardFormatW",w.UINT,w.LPCWSTR)
    prepare = winapi(user,"OpenClipboard",w.BOOL,w.HWND)
    set_data = winapi(user,"SetClipboardData",w.HANDLE,w.UINT,w.HANDLE)
    entries = []
    if content.get("files"):
        names = "\0".join(content["files"])+"\0\0"
        entries.append((15,struct.pack("<IiiII",20,0,0,0,1)+names.encode("utf-16le")))
    if content.get("bitmap"):
        buf = BytesIO()
        Image.new("RGB",tuple(content["bitmap"]),"#ec7b21").save(buf,"BMP")
        entries.append((8,buf.getvalue()[14:]))
    if "html" in content:
        entries.append((check(register("HTML Format")),html_format(content["html"],content.get("source",""))))
    if "text" in content:
        entries.append((13,(content["text"]+"\0").encode("utf-16le")))
    if not entries:
        raise ValueError("没有验收数据")
    for _ in range(40):
        if prepare(None):
            break
        time.sleep(.05)
    else:
        raise c.WinError(c.get_last_error())
    try:
        check(user.EmptyClipboard())
        for fmt,raw in entries:
            handle = check(alloc(2,len(raw)))
            c.memmove(check(lock(handle)),raw,len(raw))
            unlock(handle)
            check(set_data(fmt,handle))
    finally:
        user.CloseClipboard()


def launch(desktop_name, test="windows-input"):
    # CPython 的 STARTUPINFO 未暴露 lpDesktop。进程启动前明确绑定命名窗口站和桌面。
    import msvcrt

    class Start(c.Structure):
        _fields_ = [
            ("cb",w.DWORD),("lpReserved",w.LPWSTR),("lpDesktop",w.LPWSTR),("lpTitle",w.LPWSTR),
            ("dimensions",w.DWORD*7),("dwFlags",w.DWORD),("wShowWindow",w.WORD),
            ("cbReserved2",w.WORD),("lpReserved2",w.LPVOID),
            ("stdin",w.HANDLE),("stdout",w.HANDLE),("stderr",w.HANDLE)]

    class Child(c.Structure):
        _fields_ = [("process",w.HANDLE),("thread",w.HANDLE),("pid",w.DWORD),("tid",w.DWORD)]

    kernel = c.WinDLL("kernel32",use_last_error=True)
    create = winapi(kernel,"CreateProcessW",w.BOOL,w.LPCWSTR,w.LPWSTR,w.LPVOID,w.LPVOID,w.BOOL,
                    w.DWORD,w.LPVOID,w.LPCWSTR,w.LPVOID,w.LPVOID)
    close = winapi(kernel,"CloseHandle",w.BOOL,w.HANDLE)
    wait = winapi(kernel,"WaitForSingleObject",w.DWORD,w.HANDLE,w.DWORD)
    get_code = winapi(kernel,"GetExitCodeProcess",w.BOOL,w.HANDLE,w.LPVOID)
    node = shutil.which("node.exe")
    if not node:
        raise RuntimeError("需要 Node.js")
    cmd = c.create_unicode_buffer(subprocess.list2cmdline([node,f"test/{test}.cjs"]))
    with tempfile.TemporaryFile() as output, open(os.devnull,"rb") as empty:
        dest = msvcrt.get_osfhandle(output.fileno())
        src = msvcrt.get_osfhandle(empty.fileno())
        os.set_handle_inheritable(dest,True)
        os.set_handle_inheritable(src,True)
        info = Start(cb=c.sizeof(Start),lpDesktop=desktop_name,dwFlags=subprocess.STARTF_USESTDHANDLES,
                     stdin=src,stdout=dest,stderr=dest)
        child = Child()
        check(create(node,cmd,None,None,True,subprocess.CREATE_NO_WINDOW,None,str(ROOT/"desktop"),
                     c.byref(info),c.byref(child)))
        try:
            if wait(child.process,240000)!=0:
                raise TimeoutError("独立桌面输入测试超时")
            code = w.DWORD()
            check(get_code(child.process,c.byref(code)))
            if code.value:
                raise SystemExit(code.value)
        finally:
            close(child.thread)
            close(child.process)
            output.seek(0)
            print(output.read().decode("utf-8",errors="replace"),flush=True)


def run_tray(user, test="tray-exit"):
    # 不切换用户桌面。此测试只操作测试应用的窗口，不读写剪贴板或发送系统按键。
    name = "PFTray_"+uuid4().hex
    desktop = winapi(user,"CreateDesktopW",w.HANDLE,w.LPCWSTR,w.LPCWSTR,w.LPVOID,w.DWORD,w.DWORD,w.LPVOID)
    area = check(desktop(name,None,None,0,0x0002 | 0x0001 | 0x0080 | 0x0040,None))
    try:
        os.environ.update(PF_TRAY_DESKTOP=name,PF_PYTHON=sys.executable)
        launch(name, test)
    finally:
        winapi(user,"CloseDesktop",w.BOOL,w.HANDLE)(area)


def run(user):
    name = "PFTest_"+uuid4().hex
    create = winapi(user,"CreateWindowStationW",w.HANDLE,w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID)
    set_station = winapi(user,"SetProcessWindowStation",w.BOOL,w.HANDLE)
    desktop = winapi(user,"CreateDesktopW",w.HANDLE,w.LPCWSTR,w.LPCWSTR,w.LPVOID,w.DWORD,w.DWORD,w.LPVOID)
    original = check(winapi(user,"GetProcessWindowStation",w.HANDLE)())
    station = check(create(name,0,0x000F037F,None))
    area = None
    try:
        check(set_station(station))
        area = check(desktop("Test",None,None,0,0x000F01FF,None))
        if station_name(user) != name:
            raise RuntimeError("专用测试窗口站创建失败")
        os.environ.update(PF_INPUT_STATION=name,PF_PYTHON=sys.executable)
        launch(name+"\\Test")
    finally:
        if area:
            winapi(user,"CloseDesktop",w.BOOL,w.HANDLE)(area)
        check(set_station(original))
        winapi(user,"CloseWindowStation",w.BOOL,w.HANDLE)(station)


if __name__=="__main__":
    if sys.platform!="win32":
        raise SystemExit("仅适用于 Windows")
    api = c.WinDLL("user32",use_last_error=True)
    if sys.argv[1:]==["--fill"]:
        fill(api,json.loads(sys.stdin.buffer.read()))
    elif sys.argv[1:]==["--choose"]:
        choose(api,json.loads(sys.stdin.buffer.read()))
    elif sys.argv[1:]==["--check"]:
        print(require_private(api),flush=True)
    elif sys.argv[1:]==["--tray"]:
        run_tray(api)
    elif sys.argv[1:]==["--completion"]:
        run_tray(api, "completion")
    elif sys.argv[1:]==["--panels"]:
        run_tray(api, "desktop-windows")
    elif sys.argv[1:]==["--single"]:
        run_tray(api, "single")
        run_tray(api, "single-names")
        run_tray(api, "single-switch")
    elif sys.argv[1:]==["--motion"]:
        run_tray(api, "single-motion")
        run_tray(api, "motion-sampling")
    elif sys.argv[1:]==["--single-matting"]:
        run_tray(api, "single-matting")
    elif sys.argv[1:]==["--check-tray"]:
        print(require_tray_desktop(api),flush=True)
    elif not sys.argv[1:]:
        run(api)
    else:
        raise SystemExit("验收参数无效")
