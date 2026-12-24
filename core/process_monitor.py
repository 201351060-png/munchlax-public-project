"""Poll process and window metadata. Callbacks run on the caller/monitor thread."""
import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
from datetime import datetime
import logging
import os
from threading import Event, Lock, Thread, current_thread
from time import monotonic

from .cycle import pending_tasks

_IS_WINDOWS = os.name == "nt"
_LOG = logging.getLogger(__name__)

psutil = None
if not _IS_WINDOWS:
    try:
        import psutil
    except ModuleNotFoundError as exc:
        if exc.name != "psutil":
            raise


class _ProcessEntry(C.Structure):
    _fields_ = [
        ("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
        ("th32DefaultHeapID", C.c_size_t), ("th32ModuleID", W.DWORD),
        ("cntThreads", W.DWORD), ("th32ParentProcessID", W.DWORD),
        ("pcPriClassBase", W.LONG), ("dwFlags", W.DWORD), ("szExeFile", W.WCHAR * 260),
    ]


def _snapshot_processes() -> dict[int, str]:
    kernel = C.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateToolhelp32Snapshot
    create.argtypes, create.restype = [W.DWORD, W.DWORD], W.HANDLE
    close = kernel.CloseHandle
    close.argtypes, close.restype = [W.HANDLE], W.BOOL
    first, advance = kernel.Process32FirstW, kernel.Process32NextW
    first.argtypes = advance.argtypes = [W.HANDLE, C.POINTER(_ProcessEntry)]
    first.restype = advance.restype = W.BOOL
    handle = create(2, 0)  # TH32CS_SNAPPROCESS
    if handle == C.c_void_p(-1).value:
        raise C.WinError(C.get_last_error())
    try:
        entry = _ProcessEntry()
        entry.dwSize = C.sizeof(entry)
        processes = {}
        ok = first(handle, C.byref(entry))
        while ok:
            processes[entry.th32ProcessID] = entry.szExeFile
            ok = advance(handle, C.byref(entry))
        if C.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise C.WinError(C.get_last_error())
        return processes
    finally:
        close(handle)


def _snapshot_names() -> set[str]:
    return set(_snapshot_processes().values())


def _window_process_names(processes: dict[int, str]) -> set[str]:
    user = C.WinDLL("user32", use_last_error=True)
    callback_type = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    enumerate_windows = user.EnumWindows
    enumerate_windows.argtypes, enumerate_windows.restype = [callback_type, W.LPARAM], W.BOOL
    process_id = user.GetWindowThreadProcessId
    process_id.argtypes, process_id.restype = [W.HWND, C.POINTER(W.DWORD)], W.DWORD
    visible, minimized = user.IsWindowVisible, user.IsIconic
    visible.argtypes = minimized.argtypes = [W.HWND]
    visible.restype = minimized.restype = W.BOOL
    get_style = user.GetWindowLongW
    get_style.argtypes, get_style.restype = [W.HWND, C.c_int], W.LONG
    get_rect = user.GetWindowRect
    get_rect.argtypes, get_rect.restype = [W.HWND, C.POINTER(W.RECT)], W.BOOL

    names = set()

    @callback_type
    def collect(hwnd, _):
        pid = W.DWORD()
        if process_id(hwnd, C.byref(pid)) and pid.value in processes:
            is_min = bool(minimized(hwnd))
            is_vis = bool(visible(hwnd))
            if is_vis or is_min:
                style = get_style(hwnd, -20)  # GWL_EXSTYLE
                # Ignore tool palettes unless Windows treats them as app windows.
                if not (style & 0x80) or style & 0x40000:  # WS_EX_TOOLWINDOW / WS_EX_APPWINDOW
                    if not is_min:
                        rect = W.RECT()
                        if get_rect(hwnd, C.byref(rect)):
                            if (rect.right - rect.left) <= 10 or (rect.bottom - rect.top) <= 10:
                                return True
                    names.add(processes[pid.value])
        return True

    # An empty desktop can return zero without setting an error. Toolhelp's
    # ERROR_NO_MORE_FILES from the preceding process sweep must not carry over.
    C.set_last_error(0)
    if not enumerate_windows(collect, 0):
        error = C.get_last_error()
        if error:
            raise C.WinError(error)
    return names


def scan_process_names() -> set[str]:
    if _IS_WINDOWS:
        return _snapshot_names()
    if psutil is None:
        raise RuntimeError("Process monitoring requires psutil outside Windows")
    names = set()
    for proc in psutil.process_iter():
        try:
            names.add(proc.name())
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return names


def _scan_snapshot() -> tuple[set[str], set[str] | None]:
    if not _IS_WINDOWS:
        return scan_process_names(), None
    processes = _snapshot_processes()
    try:
        windows = _window_process_names(processes)
    except OSError:
        _LOG.warning("无法枚举游戏窗口，本次继续检查进程", exc_info=True)
        windows = None
    return set(processes.values()), windows


@dataclass
class _Session:
    started: float
    played: float = 0
    missing: float | None = None
    saw_window: bool = False


class ProcessMonitor:
    def __init__(self, state, on_game_exited):
        self.state = state
        self.on_game_exited = on_game_exited
        self._sessions = {}
        self._closed_windows = set()
        self._last_alert = {}
        self._running = frozenset()
        self._stop = Event()
        self._lifecycle = Lock()
        self._thread = None

    @property
    def running_game_ids(self):
        with self.state.lock:
            return self._running

    def tick(self, running_process_names: set[str], now: datetime):
        """Deterministic replay. Use a chronological sequence, independent of start()."""
        return self.tick_snapshot(running_process_names, None, now)

    def tick_snapshot(
        self, running_process_names: set[str], window_process_names: set[str] | None, now: datetime,
    ) -> list[tuple[str, float]]:
        """Replay a local-time snapshot. None means window state is unavailable."""
        stamp = (now - datetime(1970, 1, 1)).total_seconds()
        return self._update(running_process_names, window_process_names, now, stamp)

    def _update(self, names, window_names, now, stamp):
        names = {name.casefold() for name in names}
        if window_names is not None:
            window_names = {name.casefold() for name in window_names}
        notices = []
        with self.state.lock:
            settings = self.state.settings
            games = self.state.games
            enabled = {g.id for g in games if g.enabled}
            running = set()
            self._closed_windows.intersection_update(g.id for g in games)
            for gid in self._sessions.keys() - enabled:
                del self._sessions[gid]
            for game in games:
                gid = game.id
                matches = {name.casefold() for name in game.process_names}
                has_process = not matches.isdisjoint(names)
                has_window = window_names is not None and not matches.isdisjoint(window_names)
                if gid in self._closed_windows:
                    if has_process and not has_window:
                        continue  # The remaining process belongs to an already-ended session.
                    self._closed_windows.remove(gid)
                if not game.enabled:
                    continue

                session = self._sessions.get(gid)
                if session and session.saw_window and window_names is None and has_process:
                    if gid in self._running:
                        running.add(gid)
                    continue  # Wait for a reliable window reading or confirmed process exit.

                active = has_window or (has_process and (session is None or not session.saw_window))
                if active:
                    running.add(gid)
                if session and not active and session.missing is None:
                    session.missing = stamp
                    session.played += stamp - session.started
                    cause = "游戏窗口消失" if session.saw_window and has_process else "游戏进程退出"
                    _LOG.info("%s：%s，等待 %g 秒", game.name, cause, settings.exit_grace_seconds)
                if session and session.missing is not None:
                    if stamp - session.missing >= settings.exit_grace_seconds:
                        notice = self._exit_notice(game, session.played / 60, now, stamp)
                        if notice is not None:
                            notices.append(notice)
                        if has_process and not active:
                            self._closed_windows.add(gid)
                        del self._sessions[gid]
                        session = None
                    elif active:
                        session.missing = None
                        session.started = stamp
                        _LOG.info("%s：宽限期内恢复游戏会话", game.name)
                if active and session is None:
                    self._sessions[gid] = _Session(stamp, saw_window=has_window)
                    _LOG.info("%s：检测到游戏启动（%s）", game.name, "窗口" if has_window else "进程")
                elif has_window:
                    session.saw_window = True
            self._running = frozenset(running)
        for notice in notices:
            self.on_game_exited(*notice)
        return notices

    def _exit_notice(self, game, minutes, now, stamp):
        settings = self.state.settings
        last = self._last_alert.get(game.id, float("-inf"))
        if minutes < settings.min_play_minutes:
            reason = f"时长不足（{minutes:.2f}/{settings.min_play_minutes:g} 分钟）"
        elif not pending_tasks(self.state, game, now):
            reason = "无待办或今日请假"
        elif stamp - last < settings.exit_cooldown_minutes * 60:
            reason = "冷却中"
        else:
            self._last_alert[game.id] = stamp
            _LOG.info("%s：触发退出弹窗（已玩 %.2f 分钟）", game.name, minutes)
            return game.id, minutes
        _LOG.info("%s：跳过退出弹窗，%s", game.name, reason)
        return None

    def _poll_interval(self):
        with self.state.lock:
            # Keep polling through the grace period, even when no game is visible.
            interval = self.state.settings.poll_seconds
            return min(1.0, interval) if self._sessions else interval

    def _run(self):
        while not self._stop.is_set():
            try:
                names, windows = _scan_snapshot()
                self._update(names, windows, datetime.now(), monotonic())
            except Exception:
                _LOG.exception("游戏监控轮询失败")
            self._stop.wait(self._poll_interval())

    def start(self):
        with self._lifecycle:
            if self._thread and self._thread.is_alive():
                return
            with self.state.lock:
                self._sessions.clear()
                self._closed_windows.clear()
            self._stop.clear()
            self._thread = Thread(target=self._run, name="game-process-monitor", daemon=True)
            self._thread.start()

    def stop(self, timeout: float | None = 3.0) -> bool:
        with self._lifecycle:
            thread = self._thread
            self._stop.set()
        stopped = True
        if thread and thread is not current_thread():
            thread.join(timeout=timeout)
            stopped = not thread.is_alive()
        with self.state.lock:
            self._running = frozenset()
        return stopped

