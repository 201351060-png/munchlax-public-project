"""Game Daily Reminder — Windows desktop entry point & coordinator."""
import argparse
import ctypes
from datetime import datetime
import faulthandler
import logging
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import sys
import threading
from time import sleep
import tkinter as tk
from tkinter import messagebox

from PIL import ImageTk

from core import cycle, event_sync
from core.models import AppSettings, GameConfig, TaskItem
from core.process_monitor import ProcessMonitor
from core.reminder import ReminderScheduler
from core.storage import StateStore
from core.win_integration import (
    APP_DISPLAY_NAME,
    SingleInstanceLock,
    TrayIcon,
    draw_tray_icon,
    get_autostart,
    set_app_user_model_id,
    set_autostart,
    wake_existing_instance,
)
from ui.exit_popup import ExitPromptPopup, PopupTaskSnapshot
from ui.floating_widget import FloatingWidget
from ui.main_window import MainWindow
from ui.theme import COLORS, TASK_TYPE_META, configure_ttk_styles, enable_high_dpi

LOG_DIR = Path(__file__).resolve().parent / "data"


_FAULT_LOG_HANDLE = None


def _setup_logging():
    global _FAULT_LOG_HANDLE
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(LOG_DIR / "app.log", encoding="utf-8"),
        ],
    )
    try:
        _FAULT_LOG_HANDLE = open(LOG_DIR / "crash.log", "a", encoding="utf-8")
        faulthandler.enable(file=_FAULT_LOG_HANDLE, all_threads=True)
    except Exception:
        pass

    def _sys_hook(exc_type, exc_val, exc_tb):
        logging.critical("Uncaught exception", exc_info=(exc_type, exc_val, exc_tb))

    def _thread_hook(args):
        logging.critical(
            "Uncaught thread exception in %s",
            getattr(args.thread, "name", "unknown"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


def _native_alert(title: str, message: str, error: bool = False):
    """Show a native Windows dialog that works even under pythonw.exe without console."""
    if os.name == "nt":
        flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
        try:
            ctypes.windll.user32.MessageBoxW(None, message, title, flags)
            return
        except Exception:
            pass
    print(f"[{title}] {message}", file=sys.stderr if error else sys.stdout)


def _build_popup_snapshots(game: GameConfig, tasks: list[TaskItem], now: datetime) -> list[PopupTaskSnapshot]:
    snapshots = []
    for task in tasks:
        label, fg, bg = TASK_TYPE_META.get(task.type, ("任务", COLORS["text_muted"], COLORS["bg"]))
        status = cycle.deadline_status(game, task, now)
        if status == "expired":
            label, fg, bg = "已过期", COLORS["danger"], COLORS["danger_soft"]
        elif status == "soon":
            label, fg, bg = f"{label}·快截止", COLORS["warning"], COLORS["warning_soft"]
        snapshots.append(
            PopupTaskSnapshot(
                id=task.id,
                name=task.name,
                type=task.type,
                cycle_key=cycle.task_cycle_key(game, task, now),
                badge_label=label,
                badge_fg=fg,
                badge_bg=bg,
            )
        )
    return snapshots


class GameReminderApp:
    """Coordinates state store, process monitor, reminders, tray, and Tk UI."""

    def __init__(self, start_minimized: bool = False, start_widget: bool = False):
        self.store = StateStore()
        self.state = self.store.load()
        now = datetime.now()
        cycle.record_attendance(self.state, now)
        self.store.save(self.state)

        self.events: SimpleQueue = SimpleQueue()
        self._tray_hint_shown = False
        self._active_popups: dict[str, ExitPromptPopup] = {}
        self._closing = False
        self._last_running_snapshot: frozenset[str] = frozenset()
        self._last_icon_count: int | None = None
        self._jobs: dict[str, str] = {}
        self._save_job: str | None = None
        self._dirty_save = False
        self._save_failed = False

        set_app_user_model_id()
        enable_high_dpi()
        self.root = tk.Tk(className="ElymsDailyReminder")
        self.root.report_callback_exception = lambda exc, val, tb: logging.error(
            "Tk callback exception", exc_info=(exc, val, tb)
        )
        configure_ttk_styles(self.root)

        # Window taskbar/titlebar icon (clean full-bleed chibi Yermu headshot, unobstructed)
        assets_dir = Path(__file__).resolve().parent / "assets"
        ico_path = assets_dir / "yermu_app.ico"
        icon_png_path = assets_dir / "yermu_app_icon.png"
        if ico_path.exists():
            try:
                self.root.iconbitmap(default=str(ico_path))
            except Exception:
                pass
        if icon_png_path.exists():
            from PIL import Image
            self._icon_photo = ImageTk.PhotoImage(
                Image.open(icon_png_path).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
            )
        else:
            self._icon_photo = ImageTk.PhotoImage(draw_tray_icon(0).resize((64, 64)))
        self.root.iconphoto(True, self._icon_photo)

        self.monitor = ProcessMonitor(
            self.state,
            on_game_exited=lambda gid, mins: self.events.put(("game_exited", gid, mins)),
        )
        self.scheduler = ReminderScheduler(
            self.state,
            on_notify=lambda title, body: self.events.put(("notify", title, body)),
        )
        self.tray = TrayIcon(on_action=lambda act: self.events.put(("tray", act)))

        self.main_window = MainWindow(self.root, self)
        self.floating_widget = FloatingWidget(self.root, self)

        self.root.protocol("WM_DELETE_WINDOW", self._on_main_close)

        # Start background services
        pending_count, tip = self._tray_summary(now)
        self.tray.start(count=pending_count, tooltip=tip)
        self.monitor.start()

        self.refresh_all()

        if start_widget:
            self.root.withdraw()
            self.floating_widget.show_widget()
        elif start_minimized:
            self.root.withdraw()
        else:
            self.show_main_window()

        # Schedule periodic Tk main-thread pumps (first reminder check runs shortly after launch)
        self._schedule("pump", 150, self._pump_events)
        self._schedule("inbox", 2_000, self._poll_event_inbox)
        self._schedule("running", 5_000, self._poll_running_ui)
        self._schedule("reminder", 1_500, self._check_reminders_tick)
        self._schedule("refresh", 30_000, self._periodic_refresh)

    def _schedule(self, name: str, delay_ms: int, callback):
        if self._closing:
            return
        self._jobs[name] = self.root.after(delay_ms, callback)

    def _cancel_all_jobs(self):
        for job_id in list(self._jobs.values()):
            try:
                self.root.after_cancel(job_id)
            except tk.TclError:
                pass
        self._jobs.clear()

    def _close_popup_for_game(self, game_id: str):
        popup = self._active_popups.pop(game_id, None)
        if popup and popup.winfo_exists():
            popup.dismiss()

    # ---------- State helpers ----------

    def find_game(self, game_id: str) -> GameConfig | None:
        with self.state.lock:
            return next((g for g in self.state.games if g.id == game_id), None)

    def _commit_and_refresh(self):
        now = datetime.now()
        cycle.record_attendance(self.state, now)
        self.store.save(self.state)
        self.refresh_all()

    def _tray_summary(self, now: datetime) -> tuple[int, str]:
        counts = cycle.pending_counts(self.state, now)
        total = sum(counts.values())
        if total == 0:
            tip = "曳尔沐：今天全部打完啦，鉴定师安心休息吧~"
        else:
            tip = (
                f"曳尔沐提醒你：还有 {total} 项游戏待办没清完哦！"
                f"（日常 {counts['daily']} / 周常 {counts['weekly']} / 活动 {counts['event']} / 主线 {counts.get('story', 0)}）"
            )
        return total, tip

    def _schedule_save(self, delay_ms: int = 160):
        """Coalesce rapid checkbox clicks into one disk write."""
        self._dirty_save = True
        if self._save_job is not None:
            try:
                self.root.after_cancel(self._save_job)
            except tk.TclError:
                pass
        if not self._closing:
            self._save_job = self.root.after(delay_ms, self._flush_save)

    def _flush_save(self):
        self._save_job = None
        if self._dirty_save:
            try:
                self.store.save(self.state)
            except Exception:
                self._schedule_save(delay_ms=10_000)
                if not self._save_failed:
                    self._save_failed = True
                    logging.exception("Deferred state save failed")
                    self.tray.show_notification(
                        "打卡记录暂未保存", "请检查磁盘空间或文件权限。助手会自动重试，请先别退出。"
                    )
            else:
                self._dirty_save = False
                if self._save_failed:
                    self._save_failed = False
                    self.tray.show_notification("保存已恢复", "最新打卡记录已保存。")

    def _update_tray_and_icon(self, now: datetime):
        count, tip = self._tray_summary(now)
        try:
            self.tray.update(count, tip)
        except Exception:
            logging.exception("Failed to update tray icon")
        self._last_icon_count = count

    def refresh_all(self, force_main: bool = True):
        if self._closing:
            return
        now = datetime.now()
        if force_main or self.root.state() not in ("withdrawn", "iconic"):
            self.main_window.refresh()
        if self.floating_widget.winfo_exists() and self.floating_widget.winfo_viewable():
            self.floating_widget.refresh()
        self._update_tray_and_icon(now)

    # ---------- CRUD actions ----------

    def toggle_task(self, game_id: str, task_id: str, done: bool):
        now = datetime.now()
        with self.state.lock:
            game = next((g for g in self.state.games if g.id == game_id), None)
            if not game:
                return
            task = next((t for t in game.tasks if t.id == task_id), None)
            if not task:
                return
            cycle.set_completed(self.state, game, task, now, done=done)

        self._schedule_save()
        # Fast path: flip the single checkbox in-place with zero canvas rebuild / zero flicker!
        patched = self.main_window.update_task_in_place(game_id, task_id, done)
        if not patched:
            self.main_window.refresh()
        if self.floating_widget.winfo_exists() and self.floating_widget.winfo_viewable():
            self.floating_widget.refresh()
        self._update_tray_and_icon(now)

    def complete_multiple_tasks(
        self,
        game_id: str,
        expected_tasks: dict[str, tuple[str, str]],
        now: datetime | None = None,
    ) -> int:
        """Complete only tasks whose type and cycle key still match the popup snapshot."""
        now = now or datetime.now()
        applied = 0
        with self.state.lock:
            game = next((g for g in self.state.games if g.id == game_id), None)
            if not game or not game.enabled or cycle.is_skipped(game, now):
                return 0
            for task in game.tasks:
                expected = expected_tasks.get(task.id)
                if not expected:
                    continue
                exp_type, exp_key = expected
                if task.type != exp_type:
                    continue
                if cycle.task_cycle_key(game, task, now) != exp_key:
                    continue
                cycle.set_completed(self.state, game, task, now, done=True)
                applied += 1
        if applied:
            self._commit_and_refresh()
        return applied

    def toggle_skip(self, game_id: str, skipped: bool):
        now = datetime.now()
        with self.state.lock:
            game = next((g for g in self.state.games if g.id == game_id), None)
            if not game:
                return
            cycle.set_skipped(self.state, game, now, skipped=skipped)
        if skipped:
            self._close_popup_for_game(game_id)
        self._commit_and_refresh()

    def add_preset_game(self, preset_game: GameConfig):
        with self.state.lock:
            self.state.games.append(preset_game)
        self._commit_and_refresh()

    def add_game(
        self,
        name: str,
        daily_reset_time: str,
        weekly_reset_weekday: int,
        weekly_reset_time: str,
        process_names: list[str],
        enabled: bool,
    ):
        game = GameConfig(
            name=name,
            daily_reset_time=daily_reset_time,
            weekly_reset_weekday=weekly_reset_weekday,
            weekly_reset_time=weekly_reset_time,
            process_names=process_names,
            enabled=enabled,
            tasks=[TaskItem("完成每日任务", "daily")],
        )
        with self.state.lock:
            self.state.games.append(game)
        self._commit_and_refresh()

    def update_game(
        self,
        game_id: str,
        name: str,
        daily_reset_time: str,
        weekly_reset_weekday: int,
        weekly_reset_time: str,
        process_names: list[str],
        enabled: bool,
    ):
        with self.state.lock:
            game = next((g for g in self.state.games if g.id == game_id), None)
            if not game:
                return
            game.name = name
            game.daily_reset_time = daily_reset_time
            game.weekly_reset_weekday = weekly_reset_weekday
            game.weekly_reset_time = weekly_reset_time
            game.process_names = list(process_names)
            game.enabled = enabled
        if not enabled:
            self._close_popup_for_game(game_id)
        self._commit_and_refresh()

    def delete_game(self, game_id: str):
        now = datetime.now()
        self._close_popup_for_game(game_id)
        with self.state.lock:
            removed = next((g for g in self.state.games if g.id == game_id), None)
            self.state.games = [g for g in self.state.games if g.id != game_id]
            self.state.history.completed.pop(game_id, None)
            if removed is not None:
                cycle.cleanup_removed_game_attendance(self.state, removed, now)
        self._commit_and_refresh()

    def add_task(self, game_id: str, name: str, type: str, deadline: str | None):
        task = TaskItem(name=name, type=type, deadline=deadline)
        with self.state.lock:
            game = next((g for g in self.state.games if g.id == game_id), None)
            if not game:
                return
            game.tasks.append(task)
        self._commit_and_refresh()

    def update_task(self, game_id: str, task_id: str, name: str, type: str, deadline: str | None):
        with self.state.lock:
            game = next((g for g in self.state.games if g.id == game_id), None)
            if not game:
                return
            task = next((t for t in game.tasks if t.id == task_id), None)
            if not task:
                return
            TaskItem(name=name, type=type, deadline=deadline, id=task.id)
            type_changed = task.type != type
            task.name = name
            task.type = type
            task.deadline = deadline
            if type_changed and game_id in self.state.history.completed:
                self.state.history.completed[game_id].pop(task_id, None)
        self._close_popup_for_game(game_id)
        self._commit_and_refresh()

    def delete_task(self, game_id: str, task_id: str):
        with self.state.lock:
            game = next((g for g in self.state.games if g.id == game_id), None)
            if not game:
                return
            game.tasks = [t for t in game.tasks if t.id != task_id]
            if game_id in self.state.history.completed:
                self.state.history.completed[game_id].pop(task_id, None)
        self._close_popup_for_game(game_id)
        self._commit_and_refresh()

    # ---------- Settings & Widget actions ----------

    def apply_settings(
        self,
        *,
        reminder_times: list[str],
        min_play_minutes: float,
        exit_grace_seconds: float,
        exit_cooldown_minutes: float,
        minimize_to_tray: bool,
        widget_topmost: bool,
        widget_alpha: float,
        autostart: bool,
        enable_scanlines: bool | None = None,
        background_image: str | None = None,
    ):
        with self.state.lock:
            prev = self.state.settings
            candidate = AppSettings(
                reminder_times=list(reminder_times),
                min_play_minutes=min_play_minutes,
                exit_grace_seconds=exit_grace_seconds,
                exit_cooldown_minutes=exit_cooldown_minutes,
                poll_seconds=prev.poll_seconds,
                minimize_to_tray=minimize_to_tray,
                widget_alpha=widget_alpha,
                widget_topmost=widget_topmost,
                widget_x=prev.widget_x,
                widget_y=prev.widget_y,
                enable_scanlines=prev.enable_scanlines if enable_scanlines is None else enable_scanlines,
                background_image=prev.background_image if background_image is None else background_image,
            )
            self.state.settings = candidate
            try:
                self.store.save(self.state)
            except Exception:
                self.state.settings = prev
                raise

        try:
            set_autostart(autostart)
        except Exception as exc:
            logging.exception("Failed to update autostart")
            messagebox.showwarning("开机自启设置失败", str(exc), parent=self.root)
        self.floating_widget.apply_settings()
        self.refresh_all()

    def save_widget_position(self, x: int, y: int):
        with self.state.lock:
            self.state.settings.widget_x = int(x)
            self.state.settings.widget_y = int(y)
        self.store.save(self.state)

    def toggle_widget_topmost(self):
        with self.state.lock:
            self.state.settings.widget_topmost = not self.state.settings.widget_topmost
        self.store.save(self.state)

    def toggle_scanlines(self):
        with self.state.lock:
            self.state.settings.enable_scanlines = not self.state.settings.enable_scanlines
        self.store.save(self.state)
        self.refresh_all()

    def set_background_image(self, path: str):
        with self.state.lock:
            self.state.settings.background_image = str(path).strip()
        self.store.save(self.state)
        self.refresh_all()

    def cycle_widget_alpha(self):
        steps = [1.0, 0.92, 0.82, 0.72, 0.60]
        with self.state.lock:
            cur = self.state.settings.widget_alpha
            nxt = next((v for v in steps if v < cur - 0.02), steps[0])
            self.state.settings.widget_alpha = nxt
        self.store.save(self.state)

    # ---------- Window & Reminder actions ----------

    def show_main_window(self):
        if self._closing:
            return
        grabbed = self.root.grab_current()
        if grabbed is not None and grabbed is not self.root and grabbed.winfo_exists():
            grabbed.deiconify()
            grabbed.lift()
            grabbed.focus_force()
            return
        was_hidden = self.root.state() in ("withdrawn", "iconic")
        if was_hidden:
            self.root.deiconify()
            if self.root.state() == "iconic":
                self.root.state("normal")
        self.root.lift()
        self.root.focus_force()
        if was_hidden:
            self.main_window.refresh()

    def toggle_widget(self):
        if self.floating_widget.winfo_viewable():
            self.floating_widget.hide_widget()
        else:
            self.floating_widget.show_widget()

    def manual_check_reminder(self):
        notice = self.scheduler.check(datetime.now(), manual=True)
        if not notice:
            self.tray.show_notification(
                "曳尔沐发来贺电！",
                "唔嗯~ 鉴定师今天居然全都清完啦！那曳尔沐就不打扰咯，去玩吧~",
            )

    def send_test_notification(self):
        self.tray.show_notification(
            "接通，抵达！曳尔沐投影到现场咯~",
            "信号测试满格！晚上要是还有日常或活动没清，曳尔沐会准时戳你的哦~",
        )

    def preview_exit_popup(self):
        now = datetime.now()
        demo_game = GameConfig(
            name="示例游戏（预览）",
            tasks=[
                TaskItem("领取每日委托奖励", "daily"),
                TaskItem("完成本周周本", "weekly"),
            ],
        )
        with self.state.lock:
            if self.state.games:
                first = self.state.games[0]
                demo_game.name = first.name
                pending = cycle.pending_tasks(self.state, first, now)
                if pending:
                    demo_game.tasks = [
                        TaskItem(t.name, t.type, t.deadline) for t in pending
                    ]
        snapshots = _build_popup_snapshots(demo_game, demo_game.tasks, now)
        preview_key = "__preview__"
        self._close_popup_for_game(preview_key)
        logging.info(
            "展示退出弹窗：%s（已玩 %.2f 分钟，待办 %d 项）",
            game_name,
            played_minutes,
            len(snapshots),
        )
        popup = ExitPromptPopup(
            self.root,
            game_id=preview_key,
            game_name=demo_game.name,
            task_snapshots=snapshots,
            played_minutes=18.0,
            on_complete_tasks=lambda _gid, _exp: None,
            on_open_main=None,
            on_close=lambda: self._active_popups.pop(preview_key, None),
            is_preview=True,
        )
        self._active_popups[preview_key] = popup

    def _show_exit_popup(self, game_id: str, played_minutes: float):
        existing = self._active_popups.get(game_id)
        if existing and existing.winfo_exists():
            existing.lift()
            return
        now = datetime.now()
        with self.state.lock:
            game = next((g for g in self.state.games if g.id == game_id), None)
            if not game:
                return
            pending = cycle.pending_tasks(self.state, game, now)
            if not pending:
                return
            game_name = game.name
            snapshots = _build_popup_snapshots(game, pending, now)
        logging.info(
            "展示退出弹窗：%s（已玩 %.2f 分钟，待办 %d 项）",
            game_name,
            played_minutes,
            len(snapshots),
        )
        popup = ExitPromptPopup(
            self.root,
            game_id=game_id,
            game_name=game_name,
            task_snapshots=snapshots,
            played_minutes=played_minutes,
            on_complete_tasks=self.complete_multiple_tasks,
            on_open_main=self.show_main_window,
            on_close=lambda gid=game_id: self._active_popups.pop(gid, None),
            is_preview=False,
        )
        self._active_popups[game_id] = popup

    # ---------- Periodic loops & event pump ----------

    def _pump_events(self):
        if self._closing:
            return
        try:
            while not self._closing:
                ev = self.events.get_nowait()
                if self._closing:
                    return
                kind = ev[0]
                if kind == "tray":
                    self._handle_tray_action(ev[1])
                elif kind == "notify":
                    _, title, body = ev
                    self.tray.show_notification(title, body)
                elif kind == "game_exited":
                    _, gid, mins = ev
                    self._show_exit_popup(gid, mins)
        except Empty:
            pass
        except Exception:
            logging.exception("Event pump error")
        if not self._closing:
            self._schedule("pump", 150, self._pump_events)

    def _handle_tray_action(self, action: str):
        if self._closing:
            return
        if action == "open":
            self.show_main_window()
        elif action == "widget":
            self.toggle_widget()
        elif action == "check":
            self.manual_check_reminder()
        elif action == "autostart":
            try:
                enabled = not bool(get_autostart())
                set_autostart(enabled)
                self.tray.show_notification(
                    "曳尔沐收到指令~",
                    "好耶！下次开机曳尔沐会自动在托盘上线蹲你哦~" if enabled else "了解~ 曳尔沐先取消开机自动上线啦",
                )
            except Exception:
                logging.exception("Failed toggling autostart from tray")
        elif action == "exit":
            self.shutdown()

    def _poll_event_inbox(self):
        if self._closing:
            return
        try:
            res = event_sync.consume_inbox(self.state, datetime.now())
            if res is not None and res.changed:
                self.store.save(self.state)
                self.refresh_all()
                parts = []
                if res.added:
                    parts.append(f"新增 {res.added} 项活动")
                if res.updated:
                    parts.append(f"更新 {res.updated} 项截止时间")
                preview = "、".join(res.added_names[:3])
                if len(res.added_names) > 3:
                    preview += f" 等"
                body = "接通！刚刚帮你同步了 " + "，".join(parts) + (f"\n{preview}" if preview else "")
                self.tray.show_notification("曳尔沐帮你更新完活动啦~", body)
        except Exception:
            logging.exception("Event inbox sync failed")
        if not self._closing:
            self._schedule("inbox", 3_000, self._poll_event_inbox)

    def _poll_running_ui(self):
        if self._closing:
            return
        cur = self.monitor.running_game_ids
        if cur != self._last_running_snapshot:
            self._last_running_snapshot = cur
            self.refresh_all(force_main=False)
        self._schedule("running", 5_000, self._poll_running_ui)

    def _check_reminders_tick(self):
        if self._closing:
            return
        try:
            with self.state.lock:
                before = dict(self.state.history.reminder_days)
            self.scheduler.check(datetime.now(), manual=False)
            with self.state.lock:
                changed = self.state.history.reminder_days != before
            if changed:
                self.store.save(self.state)
        except Exception:
            logging.exception("Reminder tick failed")
        if not self._closing:
            self._schedule("reminder", 15_000, self._check_reminders_tick)

    def _periodic_refresh(self):
        if self._closing:
            return
        try:
            now = datetime.now()
            with self.state.lock:
                before = {d: dict(v) for d, v in self.state.history.attendance.items()}
            cycle.record_attendance(self.state, now)
            with self.state.lock:
                changed = self.state.history.attendance != before
            if changed:
                self.store.save(self.state)
            self.refresh_all(force_main=False)
        except Exception:
            logging.exception("Periodic refresh failed")
        if not self._closing:
            self._schedule("refresh", 30_000, self._periodic_refresh)

    def _on_main_close(self):
        with self.state.lock:
            min_to_tray = self.state.settings.minimize_to_tray
        if min_to_tray:
            self.root.withdraw()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.tray.show_notification(
                    "曳尔沐先缩到右下角摸鱼啦~",
                    "后台信号一直连着哦！点一下右下角托盘里的曳尔沐就能随时把我叫出来~",
                )
        else:
            self.shutdown()

    def shutdown(self):
        if self._closing or getattr(self, "_confirming_exit", False):
            return
        try:
            self.store.save(self.state)
        except Exception:
            logging.exception("Error saving state on exit")
            # Keep periodic jobs alive during the dialog's nested Tk event loop.
            self._confirming_exit = True
            try:
                discard = messagebox.askyesno(
                    "保存失败", "最新修改可能丢失。仍要退出吗？选择“否”可继续运行并自动重试。",
                    default="no", parent=self.root,
                )
            finally:
                self._confirming_exit = False
            if not discard:
                self._schedule_save(delay_ms=10_000)
                return
        self._closing = True
        logging.info("Shutting down Game Daily Reminder (pid=%s)", os.getpid())
        save_job = getattr(self, "_save_job", None)
        if save_job is not None:
            try:
                self.root.after_cancel(save_job)
            except tk.TclError:
                pass
            self._save_job = None
        self._cancel_all_jobs()
        for popup in list(self._active_popups.values()):
            try:
                popup.dismiss()
            except Exception:
                pass
        self._active_popups.clear()
        try:
            if not self.monitor.stop(timeout=3.0):
                logging.warning("ProcessMonitor thread did not stop within timeout")
        except Exception:
            logging.exception("Error stopping monitor")
        try:
            if not self.tray.stop(timeout=3.0):
                logging.warning("TrayIcon thread did not stop within timeout")
        except Exception:
            logging.exception("Error stopping tray")
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass

    def run(self):
        self.root.mainloop()


def _acquire_or_wake(lock: SingleInstanceLock, retries: int = 20, delay_s: float = 0.1) -> str:
    """Return 'acquired', 'woken', or 'busy' with bounded retry for startup races."""
    if lock.acquire():
        return "acquired"
    for _ in range(retries):
        if wake_existing_instance():
            return "woken"
        sleep(delay_s)
        if lock.acquire():
            return "acquired"
    return "busy"


def main(argv=None):
    parser = argparse.ArgumentParser(description=APP_DISPLAY_NAME)
    parser.add_argument("--minimized", action="store_true", help="启动后直接最小化到托盘")
    parser.add_argument("--widget", action="store_true", help="启动后仅显示桌面悬浮小组件")
    args = parser.parse_args(argv)

    set_app_user_model_id()
    _setup_logging()
    lock = SingleInstanceLock()
    status = _acquire_or_wake(lock)
    if status == "woken":
        return 0
    if status == "busy":
        _native_alert(
            APP_DISPLAY_NAME,
            "程序已在后台运行，请点击任务栏右下角系统托盘图标打开。",
            error=False,
        )
        return 0
    try:
        logging.info(
            "Starting %s (pid=%s, minimized=%s, widget=%s)",
            APP_DISPLAY_NAME,
            os.getpid(),
            args.minimized,
            args.widget,
        )
        app = GameReminderApp(start_minimized=args.minimized, start_widget=args.widget)
        app.run()
    except Exception as exc:
        logging.exception("Unhandled startup/runtime error")
        _native_alert(
            f"{APP_DISPLAY_NAME}启动失败",
            f"程序运行遇到错误：{exc}\n\n详细日志已保存至 data\\app.log。",
            error=True,
        )
        return 1
    finally:
        lock.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())
