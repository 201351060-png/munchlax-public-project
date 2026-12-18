"""Name-only process polling. Callbacks execute on the caller/monitor thread."""
import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
from datetime import datetime
import logging
from threading import Event, Lock, Thread, current_thread
from time import monotonic

from .cycle import pending_tasks

try:
    import psutil
except ModuleNotFoundError as exc:
    if exc.name != "psutil":
        raise
    psutil = None


class _ProcessEntry(C.Structure):
    _fields_ = [
        ("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
        ("th32DefaultHeapID", C.c_size_t), ("th32ModuleID", W.DWORD),
        ("cntThreads", W.DWORD), ("th32ParentProcessID", W.DWORD),
        ("pcPriClassBase", W.LONG), ("dwFlags", W.DWORD), ("szExeFile", W.WCHAR * 260),
    ]


def _snapshot_names():
    kernel = C.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateToolhelp32Snapshot
    create.argtypes, create.restype = [W.DWORD, W.DWORD], W.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [W.HANDLE]
    first, advance = kernel.Process32FirstW, kernel.Process32NextW
    first.argtypes = advance.argtypes = [W.HANDLE, C.POINTER(_ProcessEntry)]
    handle = create(2, 0)  # TH32CS_SNAPPROCESS
    if handle == C.c_void_p(-1).value:
        raise C.WinError(C.get_last_error())
    try:
        entry = _ProcessEntry()
        entry.dwSize = C.sizeof(entry)
        names = set()
        ok = first(handle, C.byref(entry))
        while ok:
            names.add(entry.szExeFile)
            ok = advance(handle, C.byref(entry))
        if C.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise C.WinError(C.get_last_error())
        return names
    finally:
        close(handle)


def scan_process_names():
    if psutil is None:
        return _snapshot_names()
    names = set()
    for proc in psutil.process_iter():
        try:
            names.add(proc.name())
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return names


@dataclass
class _Session:
    started: float
    played: float = 0
    missing: float | None = None


class ProcessMonitor:
    def __init__(self, state, on_game_exited):
        self.state = state
        self.on_game_exited = on_game_exited
        self._sessions = {}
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
        return self._update(running_process_names, now, (now - datetime(1970, 1, 1)).total_seconds())

    def _update(self, names, now, stamp):
        names = {name.casefold() for name in names}
        notices = []
        with self.state.lock:
            settings = self.state.settings
            games = {g.id: g for g in self.state.games if g.enabled}
            running = {gid for gid, g in games.items()
                       if any(p.casefold() in names for p in g.process_names)}
            self._running = frozenset(running)
            for gid in self._sessions.keys() - games.keys():
                del self._sessions[gid]
            for gid, game in games.items():
                session = self._sessions.get(gid)
                if session and gid not in running and session.missing is None:
                    session.missing = stamp
                    session.played += stamp - session.started
                if session and session.missing is not None:
                    if stamp - session.missing >= settings.exit_grace_seconds:
                        minutes = session.played / 60
                        last = self._last_alert.get(gid, float("-inf"))
                        if (minutes >= settings.min_play_minutes and pending_tasks(self.state, game, now)
                                and stamp - last >= settings.exit_cooldown_minutes * 60):
                            notices.append((gid, minutes))
                            self._last_alert[gid] = stamp
                        del self._sessions[gid]
                        session = None
                    elif gid in running:
                        session.missing = None
                        session.started = stamp
                if gid in running and session is None:
                    self._sessions[gid] = _Session(stamp)
        for notice in notices:
            self.on_game_exited(*notice)
        return notices

    def _poll_interval(self):
        with self.state.lock:
            # Keep polling through the grace period, even when no game is visible.
            interval = self.state.settings.poll_seconds
            return min(1.0, interval) if self._sessions else interval

    def _run(self):
        while not self._stop.is_set():
            try:
                names = scan_process_names()
                self._update(names, datetime.now(), monotonic())
            except Exception:
                logging.exception("Game process monitor poll failed")
            self._stop.wait(self._poll_interval())

    def start(self):
        with self._lifecycle:
            if self._thread and self._thread.is_alive():
                return
            self._sessions.clear()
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

