"""Windows-only adapter. on_action runs on the tray thread; enqueue UI work."""
import ctypes as C
from ctypes import wintypes as W
from io import BytesIO
import logging
from pathlib import Path
from queue import Empty, SimpleQueue
from subprocess import list2cmdline
import sys
from threading import Event, Lock, Thread, current_thread
from time import monotonic
from uuid import uuid4
import winreg

from PIL import Image, ImageDraw, ImageFont

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "GameDailyReminder"
APP_DISPLAY_NAME = "曳尔沐日常助手"
APP_USER_MODEL_ID = "Elyms.DailyReminder.App.1"
TRAY_WINDOW_TITLE = "GameDailyReminder_TrayHost"
WM_WAKE_INSTANCE = 0x8003


def set_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> bool:
    """Bind process to a dedicated Windows AppUserModelID so taskbar/toasts never say 'Python'."""
    try:
        fn = shell.SetCurrentProcessExplicitAppUserModelID
        fn.argtypes = [W.LPCWSTR]
        fn.restype = C.c_long
        return fn(app_id) == 0
    except Exception:
        return False


def get_autostart():
    """Return the configured startup command or None."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, APP_NAME)[0]
    except FileNotFoundError:
        return None


def set_autostart(enabled, command=None):
    if command is None:
        proj_dir = Path(__file__).resolve().parents[1]
        launcher_exe = proj_dir / f"{APP_DISPLAY_NAME}.exe"
        if launcher_exe.exists():
            command = list2cmdline([str(launcher_exe), "--minimized"])
        else:
            exe = Path(sys.executable)
            pythonw = exe.with_name("pythonw.exe")
            interpreter = str(pythonw if pythonw.exists() else exe)
            command = list2cmdline([interpreter,
                                    str(proj_dir / "app.py"),
                                    "--minimized"])
    if enabled and len(command) > 260:
        raise ValueError("开机自启命令长度超过 Windows 260 字符限制")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass


kernel = C.WinDLL("kernel32", use_last_error=True)
user = C.WinDLL("user32", use_last_error=True)
shell = C.WinDLL("shell32", use_last_error=True)
P = C.c_void_p
U = W.UINT
S = W.LPCWSTR
L = C.c_ssize_t
WP = C.c_size_t
WNDPROC = C.WINFUNCTYPE(L, P, U, WP, L)


class _WindowClass(C.Structure):
    _fields_ = [("style", U), ("proc", WNDPROC), ("clsExtra", C.c_int), ("wndExtra", C.c_int),
                ("instance", P), ("icon", P), ("cursor", P), ("background", P),
                ("menu", S), ("name", S)]


class _NotifyData(C.Structure):
    _fields_ = [("size", W.DWORD), ("hwnd", P), ("id", U), ("flags", U), ("callback", U),
                ("icon", P), ("tip", W.WCHAR * 128), ("state", W.DWORD),
                ("stateMask", W.DWORD), ("info", W.WCHAR * 256), ("version", U),
                ("title", W.WCHAR * 64), ("infoFlags", W.DWORD), ("guid", C.c_byte * 16),
                ("balloonIcon", P)]


def _bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = list(args), result
    return fn


create_mutex = _bind(kernel, "CreateMutexW", P, P, W.BOOL, S)
close_handle = _bind(kernel, "CloseHandle", W.BOOL, P)
module = _bind(kernel, "GetModuleHandleW", P, S)
register = _bind(user, "RegisterClassW", W.ATOM, C.POINTER(_WindowClass))
unregister = _bind(user, "UnregisterClassW", W.BOOL, S, P)
create_window = _bind(user, "CreateWindowExW", P, W.DWORD, S, S, W.DWORD,
                      C.c_int, C.c_int, C.c_int, C.c_int, P, P, P, P)
default_proc = _bind(user, "DefWindowProcW", L, P, U, WP, L)
post = _bind(user, "PostMessageW", W.BOOL, P, U, WP, L)
destroy_window = _bind(user, "DestroyWindow", W.BOOL, P)
get_message = _bind(user, "GetMessageW", C.c_int, C.POINTER(W.MSG), P, U, U)
dispatch = _bind(user, "DispatchMessageW", L, C.POINTER(W.MSG))
notify = _bind(shell, "Shell_NotifyIconW", W.BOOL, W.DWORD, C.POINTER(_NotifyData))
create_icon = _bind(user, "CreateIconFromResourceEx", P, C.c_char_p, W.DWORD, W.BOOL,
                    W.DWORD, C.c_int, C.c_int, U)
destroy_icon = _bind(user, "DestroyIcon", W.BOOL, P)
create_menu = _bind(user, "CreatePopupMenu", P)
append_menu = _bind(user, "AppendMenuW", W.BOOL, P, U, WP, S)
track_menu = _bind(user, "TrackPopupMenu", U, P, U, C.c_int, C.c_int, C.c_int, P, P)
destroy_menu = _bind(user, "DestroyMenu", W.BOOL, P)
foreground = _bind(user, "SetForegroundWindow", W.BOOL, P)
find_window = _bind(user, "FindWindowW", P, S, S)
menu_actions = (("open", "打开面板"), ("widget", "悬浮小组件"), ("check", "立即检查提醒"),
                ("autostart", "开机自启"), ("exit", "退出"))


def _checked(value):
    if not value:
        raise C.WinError(C.get_last_error())
    return value


class SingleInstanceLock:
    def __init__(self, name=r"Local\GameDailyReminder"):
        self.name = name
        self._handle = None

    def acquire(self):
        if self._handle:
            return True
        C.set_last_error(0)
        handle = _checked(create_mutex(None, False, self.name))
        if C.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            close_handle(handle)
            return False
        self._handle = handle
        return True

    def release(self):
        if self._handle:
            close_handle(self._handle)
            self._handle = None

    def __enter__(self):
        if not self.acquire():
            raise FileExistsError(self.name)
        return self

    def __exit__(self, *_):
        self.release()


def draw_tray_icon(count):
    """Full-bleed rounded chibi Yermu headshot icon with compact bottom-right count badge."""
    im = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    assets_dir = Path(__file__).resolve().parents[1] / "assets"
    icon_path = assets_dir / "yermu_app_icon.png"
    avatar_path = assets_dir / "yermu_avatar.png"
    if icon_path.exists():
        try:
            av = Image.open(icon_path).convert("RGBA").resize((128, 128), Image.Resampling.LANCZOS)
            im.alpha_composite(av, (0, 0))
        except Exception:
            d.rounded_rectangle((4, 4, 123, 123), radius=26, fill="#FFFFFF", outline="#B45CFF", width=5)
    elif avatar_path.exists():
        try:
            av = Image.open(avatar_path).convert("RGBA").resize((120, 120), Image.Resampling.LANCZOS)
            mask = Image.new("L", (120, 120), 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, 119, 119), radius=24, fill=255)
            im.paste(av, (4, 4), mask)
            d.rounded_rectangle((4, 4, 123, 123), radius=24, outline="#B45CFF", width=4)
        except Exception:
            d.rounded_rectangle((4, 4, 123, 123), radius=26, fill="#FFFFFF", outline="#B45CFF", width=5)
    else:
        d.rounded_rectangle((6, 6, 121, 121), radius=24, fill="#FFFFFF", outline="#B45CFF", width=5)

    # Compact bottom-right pill badge so Yermu's face & hairclip stay completely unobstructed
    if count > 0:
        label = str(count) if count < 100 else "99+"
        d.rounded_rectangle((66, 74, 127, 127), radius=14, fill="#E843C8", outline="#FFFFFF", width=4)
        try:
            font = ImageFont.truetype("consolab.ttf", 32 if len(label) < 3 else 22)
        except OSError:
            try:
                font = ImageFont.truetype("arialbd.ttf", 32 if len(label) < 3 else 22)
            except OSError:
                font = ImageFont.load_default()
        d.text((96, 100), label, font=font, fill="#FFFFFF", anchor="mm")
    else:
        d.rounded_rectangle((74, 74, 127, 127), radius=16, fill="#0EB881", outline="#FFFFFF", width=4)
        d.line([(86, 101), (97, 112), (116, 89)], fill="#FFFFFF", width=7)
    return im


def _clip(text, limit):
    return text.encode("utf-16-le")[:limit * 2].decode("utf-16-le", errors="ignore")


def wake_existing_instance(title=TRAY_WINDOW_TITLE) -> bool:
    """Signal an already-running tray host window to bring its UI forward."""
    hwnd = find_window(None, title)
    if hwnd:
        return bool(post(hwnd, WM_WAKE_INSTANCE, 0, 0))
    return False


class TrayIcon:
    """One-shot lifecycle. start() waits for shell registration, stop() joins."""
    def __init__(self, on_action):
        self.on_action = on_action
        self._hwnd = None
        self._thread = None
        self._ready = Event()
        self._guard = Lock()
        self._queue = SimpleQueue()
        self._error = None
        self._count = 0
        self._tip = APP_DISPLAY_NAME
        self._registered = False
        self._last_open_at = float("-inf")
        self._restart_msg = _checked(user.RegisterWindowMessageW("TaskbarCreated"))

    def start(self, count=0, tooltip=APP_DISPLAY_NAME):
        with self._guard:
            if self._thread:
                raise RuntimeError("TrayIcon already started")
            self._count, self._tip = count, tooltip
            self._thread = Thread(target=self._run, name="game-tray", daemon=True)
            self._thread.start()
        self._ready.wait()
        if self._error:
            raise self._error

    def _data(self, flags):
        data = _NotifyData()
        data.size, data.hwnd, data.id, data.flags = C.sizeof(data), self._hwnd, 1, flags
        return data

    def _refresh(self):
        # During login Explorer can start after the Run-key application.
        # Its TaskbarCreated broadcast will register the latest icon and tip.
        if not self._registered and not find_window("Shell_TrayWnd", None):
            return
        data = self._data(7)  # NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.callback, data.tip = 0x8001, _clip(self._tip, 127)
        buf = BytesIO()
        draw_tray_icon(self._count).save(buf, "PNG")
        png = buf.getvalue()
        icon = _checked(create_icon(png, len(png), True, 0x30000, 32, 32, 0))
        try:
            data.icon = icon
            _checked(notify(1 if self._registered else 0, C.byref(data)))
            self._registered = True
        finally:
            destroy_icon(icon)  # Shell has copied it before returning

    def _enqueue(self, command):
        with self._guard:
            if not self._hwnd:
                raise RuntimeError("Tray is closed")
            self._queue.put(command)
            _checked(post(self._hwnd, 0x8002, 0, 0))

    def update(self, count, tooltip):
        self._enqueue(("update", count, tooltip))

    def show_notification(self, title, body):
        self._enqueue(("notify", title, body))

    def _command(self):
        try:
            cmd, a, b = self._queue.get_nowait()
        except Empty:
            return
        if cmd == "update":
            if (a, b) != (self._count, self._tip) or not self._registered:
                self._count, self._tip = a, b
                self._refresh()
        elif self._registered:
            data = self._data(16)  # NIF_INFO
            data.title, data.info, data.infoFlags = _clip(a, 63), _clip(b, 255), 1
            _checked(notify(1, C.byref(data)))

    def _menu(self, hwnd):
        menu = _checked(create_menu())
        try:
            for i, (action, label) in enumerate(menu_actions, 1):
                flags = 8 if action == "autostart" and get_autostart() else 0
                _checked(append_menu(menu, flags, i, label))
            point = W.POINT()
            _checked(user.GetCursorPos(C.byref(point)))
            foreground(hwnd)
            choice = track_menu(menu, 0x102, point.x, point.y, 0, hwnd, None)
            post(hwnd, 0, 0, 0)
        finally:
            destroy_menu(menu)
        if choice:
            self.on_action(menu_actions[choice - 1][0])

    def _proc(self, hwnd, msg, wp, lp):
        try:
            if msg == 0x8001:
                if lp == 0x202:
                    now = monotonic()
                    if now - self._last_open_at >= 0.45:
                        self._last_open_at = now
                        self.on_action("open")
                elif lp == 0x205:
                    self._menu(hwnd)
            elif msg == 0x8002:
                self._command()
            elif msg == WM_WAKE_INSTANCE:
                self._last_open_at = monotonic()
                self.on_action("open")
            elif msg == self._restart_msg:
                self._registered = False
                self._refresh()
            elif msg == 0x10:
                destroy_window(hwnd)
            elif msg == 2:
                if self._registered:
                    notify(2, C.byref(self._data(0)))
                self._registered = False
                with self._guard:
                    self._hwnd = None
                user.PostQuitMessage(0)
            else:
                return default_proc(hwnd, msg, wp, lp)
        except Exception:
            logging.exception("Tray message failed")
        return 0

    def _run(self):
        wc = _WindowClass()
        name = "GameReminder_" + uuid4().hex
        wc.proc, wc.instance, wc.name = WNDPROC(self._proc), module(None), name
        registered = False
        try:
            _checked(register(C.byref(wc)))
            registered = True
            self._hwnd = _checked(create_window(0, name, TRAY_WINDOW_TITLE, 0, 0, 0, 0, 0,
                                                None, None, wc.instance, None))
            self._refresh()
            self._ready.set()
            msg = W.MSG()
            while (code := get_message(C.byref(msg), None, 0, 0)) > 0:
                dispatch(C.byref(msg))
            if code < 0:
                raise C.WinError(C.get_last_error())
        except Exception as exc:
            self._error = exc
            if self._ready.is_set():
                logging.exception("Tray message loop failed")
        finally:
            if self._hwnd:
                destroy_window(self._hwnd)
            if registered:
                unregister(name, wc.instance)
            self._ready.set()

    def stop(self, timeout: float | None = 3.0) -> bool:
        with self._guard:
            hwnd = self._hwnd
            if hwnd:
                # Close any active popup menu before requesting window destruction
                post(hwnd, 0x001F, 0, 0)  # WM_CANCELMODE
                post(hwnd, 0x10, 0, 0)    # WM_CLOSE
        stopped = True
        if self._thread and self._thread is not current_thread():
            self._thread.join(timeout=timeout)
            stopped = not self._thread.is_alive()
        return stopped

