"""Dialogs for game management, task editing, process picking, and settings."""
from datetime import datetime, timedelta
import math
from pathlib import Path
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core.models import GameConfig, PRESET_NAMES, TaskItem, make_preset
from core.process_monitor import scan_process_names
from core.win_integration import get_autostart
from .theme import (
    COLORS,
    FONTS,
    WEEKDAY_NAMES,
    apply_dark_titlebar,
    make_button,
    make_entry,
)

_SYSTEM_NOISE = {
    "system", "system idle process", "registry", "memory compression",
    "smss.exe", "csrss.exe", "wininit.exe", "services.exe", "lsass.exe",
    "svchost.exe", "fontdrvhost.exe", "winlogon.exe", "dwm.exe", "sihost.exe",
    "taskhostw.exe", "ctfmon.exe", "conhost.exe", "dllhost.exe", "runtimebroker.exe",
    "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
    "textinputhost.exe", "applicationframehost.exe", "securityhealthservice.exe",
    "securityhealthsystray.exe", "spoolsv.exe", "wmiprvse.exe", "audiodg.exe",
    "msmpeng.exe", "nissrv.exe", "dashost.exe", "smartscreen.exe", "aggregatorhost.exe",
    "searchindexer.exe", "searchprotocolhost.exe", "searchfilterhost.exe",
    "backgroundtaskhost.exe", "compattelrunner.exe", "mousocoreworker.exe",
    "explorer.exe", "python.exe", "pythonw.exe",
}

CLOCK_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


def _center_dialog(dialog: tk.Toplevel, parent: tk.Misc, min_width: int, min_height: int):
    dialog.update_idletasks()
    sw = dialog.winfo_screenwidth()
    sh = dialog.winfo_screenheight()
    width = min(max(min_width, dialog.winfo_reqwidth() + 12), max(360, sw - 60))
    height = min(max(min_height, dialog.winfo_reqheight() + 12), max(300, sh - 80))
    px = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
    py = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
    px = max(20, min(px, sw - width - 20))
    py = max(20, min(py, sh - height - 40))
    dialog.geometry(f"{width}x{height}+{px}+{py}")


class ProcessPickerDialog(tk.Toplevel):
    """Pick an .exe name from currently running processes."""

    def __init__(self, parent):
        super().__init__(parent)
        self.selected_name: str | None = None
        self.title("从当前运行程序选取进程")
        self.configure(bg=COLORS["bg"])
        self.transient(parent)
        self.grab_set()
        self.resizable(True, True)

        wrap = tk.Frame(self, bg=COLORS["bg"], padx=16, pady=14)
        wrap.pack(fill="both", expand=True)

        tk.Label(
            wrap,
            text="请先打开游戏，然后在这里搜索并双击对应进程名：",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small"],
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        search_row = tk.Frame(wrap, bg=COLORS["bg"])
        search_row.pack(fill="x", pady=(0, 8))
        self.query_var = tk.StringVar()
        self.query_var.trace_add("write", lambda *_: self._refresh_list())
        entry = make_entry(search_row, textvariable=self.query_var, width=28)
        entry.pack(side="left", fill="x", expand=True)
        entry.focus_set()

        self.show_all_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            search_row,
            text="含系统进程",
            variable=self.show_all_var,
            command=self._refresh_list,
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            activebackground=COLORS["bg"],
            activeforeground=COLORS["text"],
            selectcolor=COLORS["checkbox_bg"],
            font=FONTS["small"],
            highlightthickness=0,
            bd=0,
        ).pack(side="left", padx=(8, 0))

        make_button(search_row, "刷新", command=self._reload, padx=10, pady=3).pack(
            side="left", padx=(6, 0)
        )

        list_wrap = tk.Frame(wrap, bg=COLORS["border"], padx=1, pady=1)
        list_wrap.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(
            list_wrap,
            bg=COLORS["surface"],
            fg=COLORS["text"],
            selectbackground=COLORS["accent_soft"],
            selectforeground=COLORS["accent"],
            highlightthickness=0,
            bd=0,
            font=FONTS["body"],
            activestyle="none",
        )
        sb = ttk.Scrollbar(
            list_wrap,
            orient="vertical",
            command=self.listbox.yview,
            style="Dark.Vertical.TScrollbar",
        )
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.listbox.bind("<Double-Button-1>", lambda _e: self._confirm())

        btns = tk.Frame(wrap, bg=COLORS["bg"])
        btns.pack(fill="x", pady=(10, 0))
        make_button(btns, "取消", command=self.destroy, variant="ghost").pack(side="right")
        make_button(btns, "选用此进程", command=self._confirm, variant="primary").pack(
            side="right", padx=(0, 8)
        )

        self._all_names: list[str] = []
        self._reload()
        _center_dialog(self, parent, 460, 400)
        apply_dark_titlebar(self)

    def _reload(self):
        try:
            names = scan_process_names()
        except Exception:
            names = set()
        self._all_names = sorted({n for n in names if n and n.strip()}, key=str.casefold)
        self._refresh_list()

    def _refresh_list(self):
        q = self.query_var.get().strip().casefold()
        show_all = self.show_all_var.get()
        self.listbox.delete(0, "end")
        for name in self._all_names:
            if not show_all and name.casefold() in _SYSTEM_NOISE:
                continue
            if q and q not in name.casefold():
                continue
            self.listbox.insert("end", name)

    def _confirm(self):
        sel = self.listbox.curselection()
        if not sel:
            messagebox.showwarning("提示", "请先选中一个进程名。", parent=self)
            return
        self.selected_name = self.listbox.get(sel[0])
        self.destroy()


class GameEditorDialog(tk.Toplevel):
    """Create or edit a game entry, with one-click popular presets."""

    def __init__(self, parent, game: GameConfig | None = None):
        super().__init__(parent)
        self.editing = game
        self.result: dict | None = None
        self.preset_game: GameConfig | None = None

        self.title("编辑游戏" if game else "添加游戏")
        self.configure(bg=COLORS["bg"])
        self.transient(parent)
        self.grab_set()
        self.resizable(True, True)

        wrap = tk.Frame(self, bg=COLORS["bg"], padx=20, pady=16)
        wrap.pack(fill="both", expand=True)

        # Preset strip when creating
        if game is None:
            preset_box = tk.Frame(
                wrap,
                bg=COLORS["surface"],
                highlightthickness=1,
                highlightbackground=COLORS["border"],
                padx=12,
                pady=10,
            )
            preset_box.pack(fill="x", pady=(0, 14))
            tk.Label(
                preset_box,
                text="⚡ 热门游戏一键导入（含默认刷新时间、进程名与示例任务）",
                bg=COLORS["surface"],
                fg=COLORS["accent"],
                font=FONTS["small_bold"],
                anchor="w",
            ).pack(fill="x", pady=(0, 8))

            grid = tk.Frame(preset_box, bg=COLORS["surface"])
            grid.pack(fill="x")
            for idx, pname in enumerate(PRESET_NAMES):
                r, c = divmod(idx, 4)
                make_button(
                    grid,
                    pname,
                    command=lambda n=pname: self._import_preset(n),
                    variant="secondary",
                    padx=8,
                    pady=4,
                ).grid(row=r, column=c, padx=(0, 6), pady=(0, 6), sticky="ew")
            for c in range(4):
                grid.columnconfigure(c, weight=1)

        # Form fields
        form = tk.Frame(wrap, bg=COLORS["bg"])
        form.pack(fill="both", expand=True)

        self.name_var = tk.StringVar(value=game.name if game else "")
        self.daily_var = tk.StringVar(value=game.daily_reset_time if game else "04:00")
        self.weekday_var = tk.StringVar(
            value=WEEKDAY_NAMES[game.weekly_reset_weekday] if game else "周一"
        )
        self.weekly_time_var = tk.StringVar(value=game.weekly_reset_time if game else "04:00")
        self.procs_var = tk.StringVar(
            value=", ".join(game.process_names) if game else ""
        )
        self.enabled_var = tk.BooleanVar(value=game.enabled if game else True)

        self._label(form, "游戏名称")
        name_entry = make_entry(form, textvariable=self.name_var, width=42)
        name_entry.pack(fill="x", pady=(4, 10))
        name_entry.focus_set()

        # Daily reset row
        self._label(form, "每日刷新时间（HH:MM，例如 04:00 / 05:00 / 00:00）")
        daily_row = tk.Frame(form, bg=COLORS["bg"])
        daily_row.pack(fill="x", pady=(4, 10))
        make_entry(daily_row, textvariable=self.daily_var, width=10).pack(side="left")
        for quick in ("00:00", "04:00", "05:00", "06:00"):
            make_button(
                daily_row,
                quick,
                command=lambda t=quick: self.daily_var.set(t),
                variant="secondary",
                padx=8,
                pady=3,
            ).pack(side="left", padx=(6, 0))

        # Weekly reset row
        self._label(form, "每周刷新时间")
        weekly_row = tk.Frame(form, bg=COLORS["bg"])
        weekly_row.pack(fill="x", pady=(4, 10))
        day_combo = ttk.Combobox(
            weekly_row,
            textvariable=self.weekday_var,
            values=list(WEEKDAY_NAMES.values()),
            state="readonly",
            width=8,
            style="Dark.TCombobox",
            font=FONTS["body"],
        )
        day_combo.pack(side="left")
        make_entry(weekly_row, textvariable=self.weekly_time_var, width=10).pack(
            side="left", padx=(8, 0)
        )
        tk.Label(
            weekly_row,
            text="（用于自动重置周常与截止前 48 小时提醒）",
            bg=COLORS["bg"],
            fg=COLORS["text_dim"],
            font=FONTS["tiny"],
        ).pack(side="left", padx=(8, 0))

        # Process binding
        self._label(form, "绑定游戏进程名（可选，多个用逗号分隔；仅只读检测退出，反作弊安全）")
        proc_row = tk.Frame(form, bg=COLORS["bg"])
        proc_row.pack(fill="x", pady=(4, 6))
        make_entry(proc_row, textvariable=self.procs_var, width=30).pack(
            side="left", fill="x", expand=True
        )
        make_button(
            proc_row, "从运行中选择", command=self._pick_process, variant="secondary", padx=8, pady=4
        ).pack(side="left", padx=(6, 0))
        make_button(
            proc_row, "选 .exe", command=self._browse_exe, variant="secondary", padx=8, pady=4
        ).pack(side="left", padx=(6, 0))

        tk.Checkbutton(
            form,
            text="启用此游戏（关闭后将暂停计入提醒与连击，但保留配置和历史）",
            variable=self.enabled_var,
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            activebackground=COLORS["bg"],
            activeforeground=COLORS["text"],
            selectcolor=COLORS["checkbox_bg"],
            font=FONTS["small"],
            highlightthickness=0,
            bd=0,
        ).pack(anchor="w", pady=(6, 12))

        btns = tk.Frame(wrap, bg=COLORS["bg"])
        btns.pack(fill="x")
        make_button(btns, "取消", command=self.destroy, variant="ghost").pack(side="right")
        make_button(
            btns,
            "保存修改" if game else "创建游戏",
            command=self._submit,
            variant="primary",
            padx=16,
            pady=6,
        ).pack(side="right", padx=(0, 8))

        height = 510 if game is None else 375
        _center_dialog(self, parent, 530, height)
        apply_dark_titlebar(self)

    def _label(self, parent, text):
        tk.Label(
            parent,
            text=text,
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small_bold"],
            anchor="w",
        ).pack(fill="x")

    def _import_preset(self, preset_name: str):
        self.preset_game = make_preset(preset_name)
        self.destroy()

    def _append_process(self, exe_name: str):
        existing = [p.strip() for p in re.split(r"[,;\n]+", self.procs_var.get()) if p.strip()]
        if all(p.casefold() != exe_name.casefold() for p in existing):
            existing.append(exe_name)
        self.procs_var.set(", ".join(existing))

    def _pick_process(self):
        dlg = ProcessPickerDialog(self)
        self.wait_window(dlg)
        if self.winfo_exists():
            try:
                self.grab_set()
                self.focus_force()
            except tk.TclError:
                pass
        if dlg.selected_name:
            self._append_process(dlg.selected_name)

    def _browse_exe(self):
        path = filedialog.askopenfilename(
            parent=self,
            title="选择游戏主程序 (.exe)",
            filetypes=[("可执行程序", "*.exe"), ("所有文件", "*.*")],
        )
        if path:
            self._append_process(Path(path).name)

    def _submit(self):
        name = self.name_var.get().strip()
        daily = self.daily_var.get().strip()
        weekly_t = self.weekly_time_var.get().strip()
        if not name:
            messagebox.showwarning("提示", "请输入游戏名称。", parent=self)
            return
        if not CLOCK_RE.match(daily):
            messagebox.showwarning("提示", "每日刷新时间格式应为 HH:MM（例如 04:00）。", parent=self)
            return
        if not CLOCK_RE.match(weekly_t):
            messagebox.showwarning("提示", "每周刷新时间格式应为 HH:MM（例如 04:00）。", parent=self)
            return
        inv_weekdays = {v: k for k, v in WEEKDAY_NAMES.items()}
        weekday = inv_weekdays.get(self.weekday_var.get(), 1)
        procs = [p.strip() for p in re.split(r"[,;\n]+", self.procs_var.get()) if p.strip()]
        self.result = {
            "name": name,
            "daily_reset_time": daily,
            "weekly_reset_weekday": weekday,
            "weekly_reset_time": weekly_t,
            "process_names": procs,
            "enabled": bool(self.enabled_var.get()),
        }
        self.destroy()


class TaskEditorDialog(tk.Toplevel):
    """Add or edit a daily / weekly / event task."""

    def __init__(self, parent, game_name: str, task: TaskItem | None = None, default_type: str = "daily"):
        super().__init__(parent)
        self.result: dict | None = None
        title_kind = {"event": "活动", "story": "主线"}.get(default_type, "任务") if task is None else "任务"
        self.title(f"{'编辑' if task else '添加'}{title_kind} — {game_name}")
        self.configure(bg=COLORS["bg"])
        self.transient(parent)
        self.grab_set()
        self.resizable(True, True)

        wrap = tk.Frame(self, bg=COLORS["bg"], padx=20, pady=16)
        wrap.pack(fill="both", expand=True)

        self.name_var = tk.StringVar(value=task.name if task else "")
        self.type_var = tk.StringVar(value=task.type if task else default_type)
        has_dl = (default_type == "event") if task is None else bool(task.deadline)
        self.has_deadline_var = tk.BooleanVar(value=has_dl)
        default_dl = (
            task.deadline.replace("T", " ")[:16]
            if (task and task.deadline)
            else (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d 23:59")
        )
        self.deadline_var = tk.StringVar(value=default_dl)

        tk.Label(
            wrap, text="任务名称", bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONTS["small_bold"], anchor="w"
        ).pack(fill="x")
        name_entry = make_entry(wrap, textvariable=self.name_var, width=38)
        name_entry.pack(fill="x", pady=(4, 12))
        name_entry.focus_set()

        tk.Label(
            wrap, text="任务周期类型", bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONTS["small_bold"], anchor="w"
        ).pack(fill="x")
        radio_row = tk.Frame(wrap, bg=COLORS["bg"])
        radio_row.pack(fill="x", pady=(6, 12))
        for val, label in (
            ("daily", "每日必做"),
            ("weekly", "每周必做"),
            ("event", "限时活动"),
            ("story", "版本主线"),
        ):
            tk.Radiobutton(
                radio_row,
                text=label,
                variable=self.type_var,
                value=val,
                command=self._toggle_deadline,
                bg=COLORS["bg"],
                fg=COLORS["text"],
                activebackground=COLORS["bg"],
                activeforeground=COLORS["accent"],
                selectcolor=COLORS["checkbox_bg"],
                font=FONTS["body"],
                highlightthickness=0,
                bd=0,
                cursor="hand2",
            ).pack(side="left", padx=(0, 10))

        self.deadline_frame = tk.Frame(wrap, bg=COLORS["surface"], padx=12, pady=10)
        tk.Checkbutton(
            self.deadline_frame,
            text="设置活动/版本截止时间（填了会在最后 3 天自动标黄预警，不填则持续提醒直到勾完）",
            variable=self.has_deadline_var,
            command=self._toggle_deadline_input,
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            activebackground=COLORS["surface"],
            activeforeground=COLORS["text"],
            selectcolor=COLORS["checkbox_bg"],
            font=FONTS["tiny"],
            highlightthickness=0,
            bd=0,
            anchor="w",
        ).pack(fill="x")
        self.deadline_input_box = tk.Frame(self.deadline_frame, bg=COLORS["surface"])
        self.deadline_input_box.pack(fill="x")
        make_entry(self.deadline_input_box, textvariable=self.deadline_var, width=28).pack(
            fill="x", pady=(6, 6)
        )
        quick_row = tk.Frame(self.deadline_input_box, bg=COLORS["surface"])
        quick_row.pack(fill="x")
        for days, label in ((3, "3天后"), (7, "7天后"), (14, "14天后"), (28, "4周后")):
            make_button(
                quick_row,
                label,
                command=lambda d=days: self.deadline_var.set(
                    (datetime.now() + timedelta(days=d)).strftime("%Y-%m-%d 23:59")
                ),
                variant="secondary",
                padx=8,
                pady=2,
            ).pack(side="left", padx=(0, 6))

        self._toggle_deadline()
        self._toggle_deadline_input()

        btns = tk.Frame(wrap, bg=COLORS["bg"])
        btns.pack(side="bottom", fill="x", pady=(14, 0))
        make_button(btns, "取消", command=self.destroy, variant="ghost").pack(side="right")
        make_button(
            btns,
            "保存任务",
            command=self._submit,
            variant="primary",
            padx=16,
            pady=6,
        ).pack(side="right", padx=(0, 8))

        _center_dialog(self, parent, 460, 340)
        apply_dark_titlebar(self)

    def _toggle_deadline(self):
        if self.type_var.get() in ("event", "story"):
            self.deadline_frame.pack(fill="x", pady=(0, 8))
        else:
            self.deadline_frame.pack_forget()

    def _toggle_deadline_input(self):
        if self.has_deadline_var.get():
            self.deadline_input_box.pack(fill="x")
        else:
            self.deadline_input_box.pack_forget()

    def _submit(self):
        name = self.name_var.get().strip()
        if not name:
            messagebox.showwarning("提示", "请输入任务名称。", parent=self)
            return
        t_type = self.type_var.get()
        deadline = None
        if t_type in ("event", "story") and self.has_deadline_var.get():
            raw = self.deadline_var.get().strip().replace(" ", "T")
            try:
                dt = datetime.fromisoformat(raw)
                if dt.tzinfo is not None:
                    raise ValueError
                deadline = dt.strftime("%Y-%m-%dT%H:%M")
            except ValueError:
                messagebox.showwarning(
                    "提示",
                    "截止时间格式不正确，请使用 YYYY-MM-DD HH:MM（例如 2026-12-31 23:59）。",
                    parent=self,
                )
                return
        self.result = {"name": name, "type": t_type, "deadline": deadline}
        self.destroy()


class SettingsDialog(tk.Toplevel):
    """Global settings dialog with live test buttons."""

    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.saved = False
        self.title("系统设置")
        self.configure(bg=COLORS["bg"])
        self.transient(parent)
        self.grab_set()
        self.resizable(True, True)

        with controller.state.lock:
            s = controller.state.settings
            self.times_var = tk.StringVar(value=", ".join(s.reminder_times))
            self.min_play_var = tk.StringVar(value=str(int(s.min_play_minutes) if float(s.min_play_minutes).is_integer() else s.min_play_minutes))
            self.grace_var = tk.StringVar(value=str(int(s.exit_grace_seconds)))
            self.cooldown_var = tk.StringVar(value=str(int(s.exit_cooldown_minutes)))
            self.min_tray_var = tk.BooleanVar(value=s.minimize_to_tray)
            self.topmost_var = tk.BooleanVar(value=s.widget_topmost)
            self.scanlines_var = tk.BooleanVar(value=s.enable_scanlines)
            self.bg_path_var = tk.StringVar(value=s.background_image)
            self.alpha_var = tk.DoubleVar(value=s.widget_alpha)
        self.autostart_var = tk.BooleanVar(value=bool(get_autostart()))

        wrap = tk.Frame(self, bg=COLORS["bg"], padx=20, pady=16)
        wrap.pack(fill="both", expand=True)

        # Reminder section
        self._section(wrap, "晚间兜底提醒（全部完成或请假时静默不打扰）")
        tk.Label(
            wrap,
            text="提醒时间点（HH:MM，多个用逗号分隔）",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small"],
            anchor="w",
        ).pack(fill="x", pady=(4, 4))
        make_entry(wrap, textvariable=self.times_var, width=40).pack(fill="x", pady=(0, 12))

        # Process monitor section
        self._section(wrap, "游戏退出自动询问设置（只读进程名，反作弊安全）")
        grid = tk.Frame(wrap, bg=COLORS["bg"])
        grid.pack(fill="x", pady=(6, 12))
        self._num_field(grid, 0, "最短游玩时长(分钟)", self.min_play_var)
        self._num_field(grid, 1, "退出防抖(秒)", self.grace_var)
        self._num_field(grid, 2, "同游戏冷却(分钟)", self.cooldown_var)

        # Behavior section
        self._section(wrap, "窗口、悬浮小组件与系统集成")
        for text, var in (
            ("点击关闭按钮时最小化到右下角托盘继续后台提醒", self.min_tray_var),
            ("开机自动静默启动（驻留右下角托盘，不弹窗打扰）", self.autostart_var),
            ("悬浮小组件默认置顶于其他窗口之上", self.topmost_var),
            ("启用复古 CRT 扫描线 / 摩尔纹背景纹理（致敬曳尔沐皮肤）", self.scanlines_var),
        ):
            tk.Checkbutton(
                wrap,
                text=text,
                variable=var,
                bg=COLORS["bg"],
                fg=COLORS["text"],
                activebackground=COLORS["bg"],
                activeforeground=COLORS["text"],
                selectcolor=COLORS["checkbox_bg"],
                font=FONTS["small"],
                highlightthickness=0,
                bd=0,
            ).pack(anchor="w", pady=2)

        alpha_row = tk.Frame(wrap, bg=COLORS["bg"])
        alpha_row.pack(fill="x", pady=(6, 10))
        tk.Label(
            alpha_row,
            text="悬浮小组件透明度：",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small"],
        ).pack(side="left")
        self.alpha_lbl = tk.Label(
            alpha_row,
            text=f"{int(round(self.alpha_var.get() * 100))}%",
            bg=COLORS["bg"],
            fg=COLORS["accent"],
            font=FONTS["small_bold"],
            width=5,
        )
        self.alpha_lbl.pack(side="right")
        ttk.Scale(
            alpha_row,
            from_=0.50,
            to=1.00,
            variable=self.alpha_var,
            orient="horizontal",
            style="Dark.Horizontal.TScale",
            command=lambda v: self.alpha_lbl.configure(text=f"{int(round(float(v) * 100))}%"),
        ).pack(side="left", fill="x", expand=True, padx=8)

        # Custom background image picker row
        bg_row = tk.Frame(wrap, bg=COLORS["bg"])
        bg_row.pack(fill="x", pady=(0, 12))
        tk.Label(
            bg_row,
            text="人物背景图：",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=FONTS["small"],
        ).pack(side="left")
        make_button(
            bg_row, "🖼 选择自定义图片", command=self._choose_bg, variant="secondary", padx=8, pady=3
        ).pack(side="left", padx=(6, 0))
        make_button(
            bg_row, "恢复默认曳尔沐", command=lambda: self.bg_path_var.set(""), variant="ghost", padx=8, pady=3
        ).pack(side="left", padx=(6, 0))

        # Test action bar
        test_box = tk.Frame(
            wrap,
            bg=COLORS["surface"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            padx=12,
            pady=10,
        )
        test_box.pack(fill="x", pady=(0, 14))
        tk.Label(
            test_box,
            text="快速联调体验",
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            font=FONTS["tiny"],
            anchor="w",
        ).pack(fill="x", pady=(0, 6))
        tbtns = tk.Frame(test_box, bg=COLORS["surface"])
        tbtns.pack(fill="x")
        make_button(
            tbtns,
            "🔔 发送测试系统通知",
            command=self.controller.send_test_notification,
            variant="secondary",
            padx=10,
            pady=4,
        ).pack(side="left")
        make_button(
            tbtns,
            "🎮 预览游戏退出确认弹窗",
            command=self._preview_exit_popup,
            variant="secondary",
            padx=10,
            pady=4,
        ).pack(side="left", padx=(8, 0))

        btns = tk.Frame(wrap, bg=COLORS["bg"])
        btns.pack(fill="x")
        make_button(btns, "取消", command=self.destroy, variant="ghost").pack(side="right")
        make_button(
            btns, "保存设置", command=self._submit, variant="primary", padx=16, pady=6
        ).pack(side="right", padx=(0, 8))

        _center_dialog(self, parent, 500, 520)
        apply_dark_titlebar(self)

    def _section(self, parent, title):
        tk.Label(
            parent,
            text=title,
            bg=COLORS["bg"],
            fg=COLORS["accent"],
            font=FONTS["small_bold"],
            anchor="w",
        ).pack(fill="x")

    def _num_field(self, parent, col, label, var):
        box = tk.Frame(parent, bg=COLORS["bg"])
        box.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 8, 0))
        parent.columnconfigure(col, weight=1)
        tk.Label(
            box, text=label, bg=COLORS["bg"], fg=COLORS["text_muted"], font=FONTS["tiny"], anchor="w"
        ).pack(fill="x")
        make_entry(box, textvariable=var, width=10).pack(fill="x", pady=(4, 0))

    def _choose_bg(self):
        path = filedialog.askopenfilename(
            parent=self,
            title="选择自定义背景图片",
            filetypes=[("图片文件", "*.png;*.jpg;*.jpeg;*.webp;*.bmp"), ("所有文件", "*.*")],
        )
        if path:
            self.bg_path_var.set(path)

    def _preview_exit_popup(self):
        self.controller.preview_exit_popup()

    def _submit(self):
        raw_times = [t.strip() for t in re.split(r"[,，\s]+", self.times_var.get()) if t.strip()]
        for t in raw_times:
            if not CLOCK_RE.match(t):
                messagebox.showwarning(
                    "提示", f"提醒时间「{t}」格式不正确，请使用 HH:MM（如 21:00）。", parent=self
                )
                return
        # Deduplicate while preserving order
        seen_t = []
        for t in raw_times:
            if t not in seen_t:
                seen_t.append(t)

        try:
            min_play = float(self.min_play_var.get().strip())
            grace = float(self.grace_var.get().strip())
            cooldown = float(self.cooldown_var.get().strip())
            if not all(math.isfinite(v) and v >= 0 for v in (min_play, grace, cooldown)):
                raise ValueError
        except ValueError:
            messagebox.showwarning("提示", "时长与防抖参数必须为有限的非负数字。", parent=self)
            return

        try:
            self.controller.apply_settings(
                reminder_times=seen_t,
                min_play_minutes=min_play,
                exit_grace_seconds=grace,
                exit_cooldown_minutes=cooldown,
                minimize_to_tray=bool(self.min_tray_var.get()),
                widget_topmost=bool(self.topmost_var.get()),
                widget_alpha=round(float(self.alpha_var.get()), 2),
                enable_scanlines=bool(self.scanlines_var.get()),
                background_image=self.bg_path_var.get().strip(),
                autostart=bool(self.autostart_var.get()),
            )
        except Exception as exc:
            messagebox.showerror("保存设置失败", str(exc), parent=self)
            return
        self.saved = True
        self.destroy()
