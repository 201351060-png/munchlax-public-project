"""Pure-white Y2K ELYMS portrait alert popup triggered when a game session ends."""
import ctypes
from dataclasses import dataclass
import os
import tkinter as tk

from .theme import (
    COLORS,
    FONTS,
    PixelCheckButton,
    RetroGradientBar,
    load_avatar_photo,
    make_badge,
    make_button,
)


@dataclass(frozen=True)
class PopupTaskSnapshot:
    """Immutable snapshot of a pending task at popup creation time."""

    id: str
    name: str
    type: str
    cycle_key: str
    badge_label: str
    badge_fg: str
    badge_bg: str


class ExitPromptPopup(tk.Toplevel):
    """Porcelain-white Y2K alert box with Yermu portrait asking about dailies/events."""

    AUTO_CLOSE_MS = 60_000

    def __init__(
        self,
        master,
        game_id: str,
        game_name: str,
        task_snapshots: list[PopupTaskSnapshot],
        played_minutes: float,
        on_complete_tasks,
        on_open_main,
        on_close=None,
        is_preview: bool = False,
    ):
        super().__init__(master)
        self.game_id = game_id
        self.game_name = game_name
        self.task_snapshots = list(task_snapshots)
        self.on_complete_tasks = on_complete_tasks
        self.on_open_main = on_open_main
        self.on_close = on_close
        self.is_preview = is_preview
        self._checked_map: dict[str, bool] = {}
        self._auto_close_job = None
        self._avatar_photo = load_avatar_photo(72)

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        try:
            self.attributes("-alpha", 0.98)
        except tk.TclError:
            pass
        self.configure(bg=COLORS["frame_black"])

        shell = tk.Frame(self, bg="#FFFFFF")
        shell.pack(fill="both", expand=True, padx=3, pady=(3, 0))

        title_tag = "─ □ ×  预览 :: 曳尔沐呼叫中..." if is_preview else "─ □ ×  数海漫游 :: 曳尔沐提醒你"
        grad = RetroGradientBar(shell, height=28, preset="namecard", steps=20, title=title_tag)
        grad.pack(fill="x")

        close_btn = tk.Label(
            grad,
            text=" × ",
            bg="#FFFFFF",
            fg=COLORS["magenta"],
            font=FONTS["mono_bold"],
            relief="raised",
            bd=1,
            cursor="hand2",
        )
        grad.create_window(370, 14, window=close_btn, anchor="e", tags="close_win")
        grad.bind(
            "<Configure>",
            lambda _e: grad.coords("close_win", max(200, grad.winfo_width() - 6), 14),
            add="+",
        )
        close_btn.bind("<Button-1>", lambda _e: self.dismiss())

        outer = tk.Frame(shell, bg="#FFFFFF", padx=14, pady=12)
        outer.pack(fill="both", expand=True)

        # Header with Yermu cat-ear portrait on the left
        head_row = tk.Frame(outer, bg="#FFFFFF")
        head_row.pack(fill="x", pady=(0, 10))

        if self._avatar_photo is not None:
            av_box = tk.Frame(
                head_row,
                bg="#FFFFFF",
                highlightthickness=2,
                highlightbackground=COLORS["border_strong"],
            )
            av_box.pack(side="left", padx=(0, 12))
            tk.Label(av_box, image=self._avatar_photo, bg="#FFFFFF", bd=0).pack()

        q_col = tk.Frame(head_row, bg="#FFFFFF")
        q_col.pack(side="left", fill="both", expand=True)

        make_badge(q_col, "曳尔沐 · 12M 呼叫", COLORS["magenta"], COLORS["magenta_dark"]).pack(
            anchor="w", pady=(0, 4)
        )

        has_daily = any(s.type == "daily" for s in self.task_snapshots)
        has_event = any(s.type == "event" for s in self.task_snapshots)
        has_story = any(s.type == "story" for s in self.task_snapshots)
        if has_daily and (has_event or has_story):
            tail_kind = "活动和主线" if (has_event and has_story) else ("活动" if has_event else "版本主线")
            question = f"唔嗯…鉴定师刚退《{game_name}》吧？曳尔沐提醒你，日常和{tail_kind}打完了没呀~"
        elif has_event and has_story:
            question = f"刚关掉《{game_name}》呢~ 曳尔沐提醒你，限时活动和当前版本主线推完了吗？"
        elif has_event and not has_daily:
            question = f"刚关掉《{game_name}》呢~ 曳尔沐提醒你，这些限时活动打完了吗？"
        elif has_story and not has_daily:
            question = f"刚退《{game_name}》呀~ 曳尔沐提醒你，当前版本主线推完了吗？"
        else:
            question = f"接通！刚玩完《{game_name}》，曳尔沐提醒你——今天的日常清完了吗？"

        tk.Label(
            q_col,
            text=question,
            bg="#FFFFFF",
            fg=COLORS["text"],
            font=FONTS["subtitle"],
            anchor="w",
            justify="left",
            wraplength=265,
        ).pack(fill="x")

        mins_text = f"信号记录：刚才玩了约 {max(1, round(played_minutes))} 分钟"
        tk.Label(
            q_col,
            text=mins_text,
            bg="#FFFFFF",
            fg=COLORS["blue"],
            font=FONTS["mono_tiny"],
            anchor="w",
        ).pack(fill="x", pady=(3, 0))

        # Sunken light ice-blue checklist
        list_frame = tk.Frame(
            outer,
            bg=COLORS["surface_alt"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            padx=10,
            pady=8,
        )
        list_frame.pack(fill="x", pady=(0, 12))

        display_tasks = self.task_snapshots[:8]
        for snap in display_tasks:
            init_val = snap.type == "daily"
            self._checked_map[snap.id] = init_val
            row = tk.Frame(list_frame, bg=COLORS["surface_alt"])
            row.pack(fill="x", pady=2)

            def _make_cb(tid=snap.id):
                return lambda val: self._checked_map.__setitem__(tid, bool(val))

            box = PixelCheckButton(row, checked=init_val, on_toggle=_make_cb(), bg=COLORS["surface_alt"])
            box.pack(side="left", padx=(0, 8))

            lbl = tk.Label(
                row,
                text=snap.name,
                bg=COLORS["surface_alt"],
                fg=COLORS["text"],
                font=FONTS["small"],
                anchor="w",
                cursor="hand2",
            )
            lbl.pack(side="left", fill="x", expand=True)
            lbl.bind("<Button-1>", lambda _e, b=box: b._click())

            make_badge(
                row, snap.badge_label, snap.badge_fg, snap.badge_bg, padx=4, pady=0
            ).pack(side="right")

        if len(self.task_snapshots) > len(display_tasks):
            tk.Label(
                list_frame,
                text=f"> 还有 {len(self.task_snapshots) - len(display_tasks)} 项未展示，可打开主终端查看",
                bg=COLORS["surface_alt"],
                fg=COLORS["text_muted"],
                font=FONTS["mono_tiny"],
                anchor="w",
            ).pack(fill="x", pady=(4, 0))

        # Actions
        actions = tk.Frame(outer, bg="#FFFFFF")
        actions.pack(fill="x")

        daily_snaps = [s for s in self.task_snapshots if s.type == "daily"]
        if daily_snaps:
            make_button(
                actions,
                "✔ 报告曳尔沐，日常全清！",
                command=self._complete_all_dailies,
                variant="success",
                padx=10,
                pady=5,
            ).pack(side="left")

        make_button(
            actions,
            "按勾选记下来",
            command=self._complete_selected,
            variant="primary" if not daily_snaps else "secondary",
            padx=10,
            pady=5,
        ).pack(side="left", padx=(6 if daily_snaps else 0, 0))

        make_button(
            actions,
            "等会再打",
            command=self.dismiss,
            variant="ghost",
            padx=8,
            pady=5,
        ).pack(side="right")

        footer = tk.Frame(self, bg=COLORS["frame_black"], padx=14, pady=6)
        footer.pack(fill="x")
        if is_preview:
            tk.Label(
                footer,
                text="N.T.E // PREVIEW_MODE",
                bg=COLORS["frame_black"],
                fg="#8C91A6",
                font=FONTS["mono_tiny"],
            ).pack(side="left")
        else:
            open_link = tk.Label(
                footer,
                text="[打开曳尔沐日常助手 ↗]",
                bg=COLORS["frame_black"],
                fg=COLORS["cyan_bright"],
                font=FONTS["mono_tiny"],
                cursor="hand2",
            )
            open_link.pack(side="left")
            open_link.bind("<Button-1>", lambda _e: self._open_main())

        tk.Label(
            footer,
            text="AUTO_HIDE: 60S",
            bg=COLORS["frame_black"],
            fg="#A698D6",
            font=FONTS["mono_tiny"],
        ).pack(side="right")

        self.update_idletasks()
        self._place_bottom_right()
        self._force_topmost()
        # Re-assert topmost shortly after fullscreen games release display control
        self.after(350, self._force_topmost)
        self._reset_timer()
        self.bind("<Enter>", lambda _e: self._cancel_timer())
        self.bind("<Leave>", lambda _e: self._reset_timer())

    def _force_topmost(self):
        if not self.winfo_exists():
            return
        try:
            self.deiconify()
            self.attributes("-topmost", True)
            self.lift()
        except tk.TclError:
            return
        if os.name == "nt":
            try:
                hwnd = self.winfo_id()
                # HWND_TOPMOST (-1), SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE|SWP_SHOWWINDOW (0x0053)
                ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0053)
            except Exception:
                pass

    def _place_bottom_right(self):
        w = max(390, self.winfo_reqwidth())
        h = self.winfo_reqheight()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x = max(16, sw - w - 20)
        y = max(16, sh - h - 64)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _cancel_timer(self):
        if self._auto_close_job is not None:
            try:
                self.after_cancel(self._auto_close_job)
            except tk.TclError:
                pass
            self._auto_close_job = None

    def _reset_timer(self):
        self._cancel_timer()
        self._auto_close_job = self.after(self.AUTO_CLOSE_MS, self.dismiss)

    def _complete_all_dailies(self):
        expected = {s.id: (s.type, s.cycle_key) for s in self.task_snapshots if s.type == "daily"}
        if expected and self.on_complete_tasks:
            self.on_complete_tasks(self.game_id, expected)
        self.dismiss()

    def _complete_selected(self):
        expected = {
            s.id: (s.type, s.cycle_key)
            for s in self.task_snapshots
            if self._checked_map.get(s.id, False)
        }
        if expected and self.on_complete_tasks:
            self.on_complete_tasks(self.game_id, expected)
        self.dismiss()

    def _open_main(self):
        self.dismiss()
        if self.on_open_main:
            self.on_open_main()

    def dismiss(self):
        self._cancel_timer()
        if self.on_close:
            cb = self.on_close
            self.on_close = None
            cb()
        if self.winfo_exists():
            self.destroy()
