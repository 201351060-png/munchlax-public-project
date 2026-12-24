"""'Digital Sea Roaming' (数海漫游) Y2K namecard dashboard with zero-flicker in-place check updates."""
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core import cycle, recommender
from .dialogs import GameEditorDialog, SettingsDialog, TaskEditorDialog
from .theme import (
    COLORS,
    FONTS,
    ProgressBar,
    TASK_TYPE_META,
    WEEKDAY_NAMES,
    apply_dark_titlebar,
    compose_chat_wallpaper,
    compose_namecard_banner,
    load_avatar_photo,
    make_badge,
    make_button,
    make_frosted_rect_photo,
    make_namecard_card_photo,
    resolve_bg_image_path,
)


class MainWindow:
    """Official Yermu 'Digital Sea Roaming' namecard style dashboard with instant in-place toggles."""

    BANNER_H = 152

    def __init__(self, root: tk.Tk, controller):
        self.root = root
        self.controller = controller
        self.filter_mode = "all"
        self.sort_by_recommend = True
        self._filter_buttons: dict[str, tk.Button] = {}
        self._collapsed_games: set[str] = set()
        self._avatar_photo = load_avatar_photo(48)

        # Namecard header banner state
        self._banner_photo = None
        self._banner_bg_item = None
        self._banner_title_item = None
        self._banner_pct_item = None
        self._banner_panel_win = None
        self._last_banner_w = 0
        self._banner_resize_job = None

        # Canvas backdrop & in-place task item handles
        self._bg_photo = None
        self._bg_item = None
        self._last_bg_key = None
        self._last_canvas_size = (0, 0)
        self._overlay_photos: list = []
        self._task_widgets: dict[str, dict] = {}
        self._current_cursor = ""
        self._hovered_rect: int | None = None
        self._wheel_remainder = 0.0
        self._last_snapshots: list[dict] = []
        self._last_has_games = True
        self._last_now = datetime.now()
        self._last_scanlines = True
        self._last_bg_path = None
        self._resize_job = None

        self.root.title("曳尔沐日常助手 · 数海漫游")
        self.root.configure(bg=COLORS["frame_black"])
        self.root.geometry("920x740")
        self.root.minsize(780, 580)

        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(30, (sw - 920) // 2)
        y = max(20, (sh - 740) // 2)
        self.root.geometry(f"920x740+{x}+{y}")

        # Outer N.T.E charcoal-black namecard bezel wrapping the crisp white pixel-browser body
        self._outer = tk.Frame(self.root, bg=COLORS["frame_black"])
        self._outer.pack(fill="both", expand=True)

        self._body = tk.Frame(self._outer, bg="#FFFFFF")
        self._body.pack(fill="both", expand=True, padx=4, pady=(4, 0))

        self._build_top_header()
        self._build_controls_and_filters()
        self._build_recommend_strip()
        self._build_backdrop_canvas()
        self._build_status_bar()
        apply_dark_titlebar(self.root)

    # ---------- Layout construction ----------

    def _build_top_header(self):
        self.banner_canvas = tk.Canvas(
            self._body,
            height=self.BANNER_H,
            bg="#7482FF",
            highlightthickness=0,
            bd=0,
        )
        self.banner_canvas.pack(fill="x")

        # Live Yermu speech & progress panel hosted cleanly inside the left pixel-browser window
        self.banner_panel = tk.Frame(self.banner_canvas, bg="#FFFFFF")
        panel_inner = tk.Frame(self.banner_panel, bg="#FFFFFF", padx=8, pady=5)
        panel_inner.pack(fill="both", expand=True)

        if self._avatar_photo is not None:
            av_box = tk.Frame(
                panel_inner,
                bg="#FFFFFF",
                highlightthickness=2,
                highlightbackground=COLORS["border_strong"],
            )
            av_box.pack(side="left", padx=(0, 10), anchor="center")
            tk.Label(av_box, image=self._avatar_photo, bg="#FFFFFF", bd=0).pack()

        bubble_col = tk.Frame(panel_inner, bg="#FFFFFF")
        bubble_col.pack(side="left", fill="both", expand=True)

        top_line = tk.Frame(bubble_col, bg="#FFFFFF")
        top_line.pack(fill="x")
        make_badge(top_line, "曳尔沐 · 12M", COLORS["magenta"], COLORS["magenta_dark"]).pack(side="left")
        self.streak_badge = make_badge(top_line, "全勤 x00D", COLORS["cyan"], COLORS["cyan_dark"])
        self.streak_badge.pack(side="left", padx=(6, 0))
        self.progress_pct_lbl = tk.Label(
            top_line,
            text="[ 00% ]",
            bg="#FFFFFF",
            fg=COLORS["violet"],
            font=FONTS["mono_bold"],
        )
        self.progress_pct_lbl.pack(side="right")

        self.greeting_lbl = tk.Label(
            bubble_col,
            text="唔嗯…接通中，曳尔沐正在读取鉴定师今天的待办清单~",
            bg="#FFFFFF",
            fg=COLORS["text"],
            font=FONTS["small_bold"],
            anchor="w",
            justify="left",
            wraplength=440,
        )
        self.greeting_lbl.pack(fill="x", pady=(4, 5))

        self.progress_bar = ProgressBar(bubble_col, height=13, bg="#FFFFFF")
        self.progress_bar.pack(fill="x")

        self._banner_bg_item = self.banner_canvas.create_image(0, 0, anchor="nw")
        self._banner_title_item = self.banner_canvas.create_text(
            78,
            22,
            text="ELYMS_NET // 数海漫游 · 曳尔沐日常助手",
            fill="#4B2B8C",
            font=FONTS["mono_tiny"],
            anchor="w",
        )
        self._banner_pct_item = self.banner_canvas.create_text(
            520,
            22,
            text="12M ★ ONLINE",
            fill="#C929A8",
            font=FONTS["mono_tiny"],
            anchor="e",
        )
        self._banner_panel_win = self.banner_canvas.create_window(
            18, 39, window=self.banner_panel, anchor="nw", width=560, height=self.BANNER_H - 54
        )
        self.banner_canvas.bind("<Configure>", self._on_banner_configure)

    def _on_banner_configure(self, event):
        w = max(560, int(event.width))
        if abs(w - self._last_banner_w) < 2 and self._banner_photo is not None:
            return
        self._last_banner_w = w
        if self._banner_resize_job is not None:
            try:
                self.root.after_cancel(self._banner_resize_job)
            except tk.TclError:
                pass
        self._banner_resize_job = self.root.after(60, lambda width=w: self._redraw_banner(width))

    def _redraw_banner(self, width: int):
        self._banner_resize_job = None
        if not self.banner_canvas.winfo_exists():
            return
        w = max(560, int(width))
        h = self.BANNER_H
        self._banner_photo = compose_namecard_banner(w, h)
        self.banner_canvas.itemconfigure(self._banner_bg_item, image=self._banner_photo)

        # Match the left pixel-browser window geometry defined in compose_namecard_banner
        chibi_reserve = min(245, max(195, int(h * 1.48)))
        win_x0 = 12
        win_x1 = max(win_x0 + 340, w - chibi_reserve)
        inner_w = max(316, (win_x1 - win_x0) - 12)
        self.banner_canvas.coords(self._banner_pct_item, win_x1 - 10, 22)
        self.banner_canvas.coords(self._banner_panel_win, win_x0 + 6, 38)
        self.banner_canvas.itemconfigure(self._banner_panel_win, width=inner_w, height=h - 52)
        wrap_w = max(210, inner_w - 84)
        self.greeting_lbl.configure(wraplength=wrap_w)

    def _build_controls_and_filters(self):
        bar = tk.Frame(self._body, bg="#FFFFFF", padx=12, pady=7)
        bar.pack(fill="x")

        filters = (
            ("all", "ALL 全部"),
            ("pending", "未完成"),
            ("daily", "日常"),
            ("weekly", "周常"),
            ("event", "活动"),
            ("story", "主线"),
        )
        for key, label in filters:
            btn = make_button(
                bar,
                label,
                command=lambda k=key: self._set_filter(k),
                variant="pill_active" if key == self.filter_mode else "secondary",
                font=FONTS["tiny"],
                padx=8,
                pady=3,
            )
            btn.pack(side="left", padx=(0, 5))
            self._filter_buttons[key] = btn

        self.moire_btn = make_button(
            bar,
            "波点:ON",
            command=self.controller.toggle_scanlines,
            variant="ghost",
            font=FONTS["mono_tiny"],
            padx=5,
            pady=3,
        )
        self.moire_btn.pack(side="right")

        self.sort_btn = make_button(
            bar,
            "★ 推荐序",
            command=self._toggle_sort_mode,
            variant="secondary",
            font=FONTS["tiny"],
            padx=6,
            pady=3,
        )
        self.sort_btn.pack(side="right", padx=(0, 4))

        make_button(
            bar, "⚙ 设置", command=self._open_settings, variant="secondary", font=FONTS["tiny"], padx=7, pady=3
        ).pack(side="right", padx=(0, 4))
        make_button(
            bar, "🖼 换背景", command=self._quick_change_bg, variant="secondary", font=FONTS["tiny"], padx=7, pady=3
        ).pack(side="right", padx=(0, 4))
        make_button(
            bar, "⚡ 查提醒", command=self.controller.manual_check_reminder, variant="secondary", font=FONTS["tiny"], padx=7, pady=3
        ).pack(side="right", padx=(0, 4))
        make_button(
            bar, "◈ 悬浮HUD", command=self.controller.toggle_widget, variant="secondary", font=FONTS["tiny"], padx=7, pady=3
        ).pack(side="right", padx=(0, 4))
        make_button(
            bar, "+ 游戏", command=self._add_game, variant="primary", font=FONTS["tiny"], padx=8, pady=3
        ).pack(side="right", padx=(0, 4))

    def _build_recommend_strip(self):
        """Compact Digital-Sea-Roaming pixel strip showing today's #1 priority game & reasons."""
        outer = tk.Frame(
            self._body,
            bg=COLORS["border_strong"],
            padx=2,
            pady=2,
        )
        outer.pack(fill="x", padx=12, pady=(0, 6))

        strip = tk.Frame(outer, bg="#FDF9FF", padx=10, pady=5)
        strip.pack(fill="x")

        self.rec_badge = make_badge(strip, "★ 今日首推", COLORS["magenta"], COLORS["magenta_dark"])
        self.rec_badge.pack(side="left")

        self.rec_game_lbl = tk.Label(
            strip,
            text="正在分析今日最该玩哪款游戏...",
            bg="#FDF9FF",
            fg=COLORS["text"],
            font=FONTS["small_bold"],
            anchor="w",
        )
        self.rec_game_lbl.pack(side="left", padx=(8, 6))

        self.rec_reason_lbl = tk.Label(
            strip,
            text="",
            bg="#FDF9FF",
            fg=COLORS["text_muted"],
            font=FONTS["small"],
            anchor="w",
        )
        self.rec_reason_lbl.pack(side="left", fill="x", expand=True)

        self.rec_next_lbl = tk.Label(
            strip,
            text="",
            bg="#FDF9FF",
            fg=COLORS["violet"],
            font=FONTS["mono_tiny"],
            anchor="e",
        )
        self.rec_next_lbl.pack(side="right", padx=(8, 0))

    def _toggle_sort_mode(self):
        self.sort_by_recommend = not self.sort_by_recommend
        self.refresh()

    def _build_backdrop_canvas(self):
        wrap = tk.Frame(self._body, bg=COLORS["border_strong"], padx=2, pady=2)
        wrap.pack(fill="both", expand=True, padx=12, pady=(0, 8))

        inner = tk.Frame(wrap, bg="#FFFFFF")
        inner.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(inner, bg="#FFFFFF", highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(
            inner,
            orient="vertical",
            command=self._on_scrollbar,
            style="Dark.Vertical.TScrollbar",
        )
        # IMPORTANT: Bind native scrollbar.set directly; NEVER mutate canvas items inside yscrollcommand!
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Motion>", self._on_canvas_motion)
        self.canvas.bind("<Leave>", self._on_canvas_leave)
        self.root.bind("<MouseWheel>", self._on_mousewheel, add="+")

    def _build_status_bar(self):
        # Signature N.T.E Neverness To Everness charcoal-black bottom bar matching the official namecard
        bar = tk.Frame(
            self._outer,
            bg=COLORS["frame_black"],
            padx=14,
            pady=7,
        )
        bar.pack(fill="x")

        self.status_left = tk.Label(
            bar,
            text="● 曳尔沐守护中 :: 后台信号连接正常",
            bg=COLORS["frame_black"],
            fg=COLORS["cyan_bright"],
            font=FONTS["mono_tiny"],
        )
        self.status_left.pack(side="left")

        self.status_right = tk.Label(
            bar,
            text="",
            bg=COLORS["frame_black"],
            fg="#CBB8FF",
            font=FONTS["mono_tiny"],
        )
        self.status_right.pack(side="right")

        tk.Label(
            bar,
            text="N.T.E // NEVERNESS TO EVERNESS",
            bg=COLORS["frame_black"],
            fg="#494D5C",
            font=FONTS["mono_tiny"],
        ).pack(side="right", padx=(0, 14))

    # ---------- Safe Scrolling & Fixed Chat-Wallpaper Synchronization ----------

    def _set_canvas_cursor(self, cursor: str):
        if cursor != self._current_cursor and self.canvas.winfo_exists():
            self._current_cursor = cursor
            self.canvas.configure(cursor=cursor)

    def _on_canvas_motion(self, event):
        if not self.canvas.winfo_exists():
            return
        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        items = self.canvas.find_overlapping(cx, cy, cx, cy)
        want_hand = False
        new_hover_rect = None
        for item in reversed(items):
            tags = self.canvas.gettags(item)
            for t in tags:
                if t.startswith(("btn_", "fold_", "tdel_", "tedit_")):
                    want_hand = True
                    break
                if t.startswith("row_"):
                    want_hand = True
                    tid = t[4:]
                    info = self._task_widgets.get(tid)
                    if info:
                        new_hover_rect = info.get("hover_id")
                    break
            if want_hand:
                break
        if new_hover_rect != self._hovered_rect:
            if self._hovered_rect is not None:
                try:
                    self.canvas.itemconfigure(self._hovered_rect, state="hidden")
                except tk.TclError:
                    pass
            self._hovered_rect = new_hover_rect
            if self._hovered_rect is not None:
                try:
                    self.canvas.itemconfigure(self._hovered_rect, state="normal")
                except tk.TclError:
                    pass
        self._set_canvas_cursor("hand2" if want_hand else "")

    def _on_canvas_leave(self, _event=None):
        if self._hovered_rect is not None and self.canvas.winfo_exists():
            try:
                self.canvas.itemconfigure(self._hovered_rect, state="hidden")
            except tk.TclError:
                pass
            self._hovered_rect = None
        self._set_canvas_cursor("")

    def _align_bg_to_viewport(self):
        """Move bottom-most wallpaper image to viewport top ONLY on explicit user scroll."""
        if self._bg_item is not None and self.canvas.winfo_exists():
            self.canvas.coords(self._bg_item, 0, int(round(self.canvas.canvasy(0))))

    def _on_scrollbar(self, *args):
        self.canvas.yview(*args)
        self._align_bg_to_viewport()

    def _on_canvas_configure(self, event=None):
        if event is not None:
            new_size = (event.width, event.height)
            if new_size == self._last_canvas_size:
                return
            self._last_canvas_size = new_size
        if self._resize_job is not None:
            try:
                self.root.after_cancel(self._resize_job)
            except tk.TclError:
                pass
        self._resize_job = self.root.after(90, self._redraw_canvas)

    def _on_mousewheel(self, event):
        if not self.canvas.winfo_exists():
            return
        x, y = self.root.winfo_pointerxy()
        widget_under = self.root.winfo_containing(x, y)
        if widget_under is not self.canvas:
            return
        sr = self.canvas.cget("scrollregion")
        if not sr:
            return
        parts = [float(p) for p in str(sr).split()]
        if len(parts) == 4 and (parts[3] - parts[1]) <= self.canvas.winfo_height():
            return
        self._wheel_remainder += -event.delta / 120.0
        steps = int(self._wheel_remainder)
        if steps != 0:
            self._wheel_remainder -= steps
            self.canvas.yview_scroll(steps * 3, "units")
            self._align_bg_to_viewport()
        return "break"

    # ---------- Lightweight Header Update & Zero-Flicker In-Place Toggle ----------

    def _update_header_and_status(self, now: datetime):
        running_ids = self.controller.monitor.running_game_ids
        total_daily = 0
        done_daily = 0
        counts = cycle.pending_counts(self.controller.state, now)
        streak_days = cycle.streak(self.controller.state, now.date())

        running_names = []
        with self.controller.state.lock:
            reminder_times = list(self.controller.state.settings.reminder_times)
            min_play = self.controller.state.settings.min_play_minutes
            scanlines = self.controller.state.settings.enable_scanlines
            for game in self.controller.state.games:
                if game.id in running_ids:
                    running_names.append(game.name)
                if game.enabled and not cycle.is_skipped(game, now):
                    for t in game.tasks:
                        if t.type == "daily":
                            total_daily += 1
                            if cycle.is_completed(self.controller.state, game, t, now):
                                done_daily += 1

        self.moire_btn.configure(
            text=f"波点:{'ON' if scanlines else 'OFF'}",
            fg=COLORS["violet"] if scanlines else COLORS["text_dim"],
        )

        pending_total = sum(counts.values())
        ratio = (done_daily / total_daily) if total_daily > 0 else 1.0
        self.progress_bar.set_progress(ratio)
        pct = int(round(ratio * 100))
        self.progress_pct_lbl.configure(
            text=f"[ {pct:02d}% ]",
            fg=COLORS["success"] if pending_total == 0 else COLORS["violet"],
        )

        streak_text = f"全勤 x{streak_days:02d}D" if streak_days > 0 else "今日冲刺"
        self.streak_badge.configure(text=f"[{streak_text}]")

        if pending_total == 0:
            self.greeting_lbl.configure(
                text="唔嗯~ 今天全部清空了耶！鉴定师超靠谱的，曳尔沐先去摸鱼啦~",
                fg=COLORS["success"],
            )
        elif counts["daily"] > 0:
            extra = []
            if counts["weekly"]:
                extra.append(f"周常 {counts['weekly']} 项")
            if counts["event"]:
                extra.append(f"活动 {counts['event']} 项")
            if counts.get("story"):
                extra.append(f"主线 {counts['story']} 项")
            tail = f"（另外还有 {'、'.join(extra)} 哦）" if extra else ""
            self.greeting_lbl.configure(
                text=f"鉴定师在不在~ 曳尔沐提醒你：今天还有 {counts['daily']} 项日常没清完呢！{tail}",
                fg=COLORS["magenta"],
            )
        else:
            parts = []
            if counts["weekly"]:
                parts.append(f"周常 {counts['weekly']} 项")
            if counts["event"]:
                parts.append(f"活动 {counts['event']} 项")
            if counts.get("story"):
                parts.append(f"主线 {counts['story']} 项")
            self.greeting_lbl.configure(
                text=f"今天日常都打完啦，赞！曳尔沐顺手提醒你：还有 {'、'.join(parts)} 挂着，抽空清掉哦~",
                fg=COLORS["text"],
            )

        # Update today's priority recommendation strip
        recs = recommender.recommend_games(self.controller.state, now)
        actionable = [r for r in recs if r.score > 0]
        self.sort_btn.configure(
            text="★ 推荐序" if self.sort_by_recommend else "≡ 原顺序",
            fg=COLORS["violet"] if self.sort_by_recommend else COLORS["text_muted"],
        )
        if actionable:
            top = actionable[0]
            if top.level == "urgent":
                self.rec_badge.configure(
                    text="[🔥 紧急首推]", fg="#FFFFFF", bg=COLORS["magenta"], highlightbackground=COLORS["magenta"]
                )
            elif top.level == "high":
                self.rec_badge.configure(
                    text="[★ 今日首推]", fg=COLORS["magenta"], bg=COLORS["magenta_dark"], highlightbackground=COLORS["magenta"]
                )
            else:
                self.rec_badge.configure(
                    text="[★ 建议先玩]", fg=COLORS["violet"], bg=COLORS["violet_soft"], highlightbackground=COLORS["violet"]
                )
            self.rec_game_lbl.configure(text=f"《{top.game_name}》", fg=COLORS["text"])
            reason_summary = " · ".join(top.reasons[:2])
            self.rec_reason_lbl.configure(text=reason_summary)
            runners = actionable[1:3]
            if runners:
                next_txt = "  ".join(f"#{idx} {r.game_name}" for idx, r in enumerate(runners, 2))
                self.rec_next_lbl.configure(text=f"其次: {next_txt}")
            else:
                self.rec_next_lbl.configure(text="")
        else:
            self.rec_badge.configure(
                text="[✔ 今日全清]", fg=COLORS["success"], bg=COLORS["success_soft"], highlightbackground=COLORS["success"]
            )
            self.rec_game_lbl.configure(text="全部二游待办已清完！", fg=COLORS["success"])
            self.rec_reason_lbl.configure(text="活动、周常、日常和版本主线都没有欠账，安心摸鱼~")
            self.rec_next_lbl.configure(text="")

        if running_names:
            self.status_left.configure(
                text=f"● 信号捕获：正在玩《{' / '.join(running_names)}》，退出满 {min_play:g}m 我会弹窗问你~",
                fg="#5FFFD2",
            )
        else:
            self.status_left.configure(
                text=f"● 曳尔沐蹲守中 :: 只读进程监测（游玩满 {min_play:g}m 退出提醒）",
                fg=COLORS["cyan_bright"],
            )

        slot_text = " / ".join(reminder_times) if reminder_times else "未开启"
        self.status_right.configure(text=f"晚间提醒: {slot_text}")

    def update_task_in_place(self, game_id: str, task_id: str, done: bool) -> bool:
        """Instantly flip a single checkbox row without clearing or flickering the canvas."""
        if self.filter_mode == "pending":
            return False
        info = self._task_widgets.get(task_id)
        if not info or not self.canvas.winfo_exists():
            return False

        cv = self.canvas
        info["done"] = done
        now = datetime.now()

        if done:
            cv.itemconfigure(info["box_id"], fill=COLORS["success"], outline="#0A855C")
            cv.itemconfigure(info["check_id"], state="normal")
        else:
            cv.itemconfigure(info["box_id"], fill="#FFFFFF", outline=COLORS["border_strong"])
            cv.itemconfigure(info["check_id"], state="hidden")

        inactive = done or info["skipped"] or (not info["game_enabled"])
        fg = COLORS["text_dim"] if inactive else COLORS["text"]
        font = FONTS["strike"] if done else FONTS["body_bold"]
        cv.itemconfigure(info["text_id"], fill=fg, font=font)
        cv.itemconfigure(info["halo_id"], state="hidden" if done else "normal", font=font)

        for item_id in info["badge_ids"]:
            cv.delete(item_id)
        info["badge_ids"] = self._draw_row_badges(
            cv, info["rx_start"], info["cy"], info["task_type"], done, info["status"],
            info["weekly_hrs"], info["deadline"], now
        )

        for card in self._last_snapshots:
            if card["id"] == game_id:
                for t in card["tasks"]:
                    if t["id"] == task_id:
                        t["done"] = done
                        break
        self._update_header_and_status(now)
        return True

    # ---------- Full Data Refresh & Canvas Rendering ----------

    def _quick_change_bg(self):
        path = filedialog.askopenfilename(
            parent=self.root,
            title="选择自定义曳尔沐背景图片（PNG/JPG/WEBP）",
            filetypes=[("图片文件", "*.png;*.jpg;*.jpeg;*.webp;*.bmp"), ("所有文件", "*.*")],
        )
        if path:
            self.controller.set_background_image(path)

    def _set_filter(self, mode: str):
        self.filter_mode = mode
        for key, btn in self._filter_buttons.items():
            is_active = key == mode
            bg = COLORS["violet"] if is_active else "#FFFFFF"
            fg = "#FFFFFF" if is_active else COLORS["text"]
            hover = COLORS["accent_hover"] if is_active else COLORS["violet_soft"]
            btn.configure(bg=bg, fg=fg, activebackground=hover, activeforeground=fg)
            btn.bind("<Enter>", lambda _e, b=btn, h=hover: b.configure(bg=h))
            btn.bind("<Leave>", lambda _e, b=btn, c=bg: b.configure(bg=c))
        self.refresh()

    def _toggle_collapse(self, game_id: str):
        if game_id in self._collapsed_games:
            self._collapsed_games.remove(game_id)
        else:
            self._collapsed_games.add(game_id)
        self.refresh()

    def refresh(self):
        now = datetime.now()
        running_ids = self.controller.monitor.running_game_ids

        card_snapshots = []
        recs = recommender.recommend_games(self.controller.state, now)
        rec_rank_map = {
            r.game_id: (rank, r)
            for rank, r in enumerate([x for x in recs if x.score > 0], 1)
        }
        with self.controller.state.lock:
            scanlines = self.controller.state.settings.enable_scanlines
            bg_img = self.controller.state.settings.background_image
            has_games = bool(self.controller.state.games)

            for idx, game in enumerate(self.controller.state.games, 1):
                is_running = game.id in running_ids
                skipped = cycle.is_skipped(game, now)
                tasks_to_show = []
                pending_in_game = 0
                for task in game.tasks:
                    done = cycle.is_completed(self.controller.state, game, task, now)
                    if not done and game.enabled and not skipped:
                        pending_in_game += 1
                    if self.filter_mode == "pending" and (done or skipped or not game.enabled):
                        continue
                    if self.filter_mode in ("daily", "weekly", "event", "story") and task.type != self.filter_mode:
                        continue
                    status = cycle.deadline_status(game, task, now)
                    weekly_hrs = cycle.weekly_remaining_hours(game, now) if task.type == "weekly" else None
                    tasks_to_show.append(
                        {
                            "id": task.id,
                            "name": task.name,
                            "type": task.type,
                            "deadline": task.deadline,
                            "done": done,
                            "status": status,
                            "weekly_hrs": weekly_hrs,
                        }
                    )

                if self.filter_mode != "all" and not tasks_to_show:
                    continue

                rec_info = rec_rank_map.get(game.id)
                card_snapshots.append(
                    {
                        "index": idx,
                        "id": game.id,
                        "name": game.name,
                        "enabled": game.enabled,
                        "skipped": skipped,
                        "is_running": is_running,
                        "daily_reset_time": game.daily_reset_time,
                        "daily_countdown": cycle.daily_countdown(game, now),
                        "weekly_reset_weekday": game.weekly_reset_weekday,
                        "weekly_reset_time": game.weekly_reset_time,
                        "process_names": list(game.process_names),
                        "pending_count": pending_in_game,
                        "rec_rank": rec_info[0] if rec_info else None,
                        "rec_level": rec_info[1].level if rec_info else "clear",
                        "rec_reason": rec_info[1].reasons[0] if (rec_info and rec_info[1].reasons) else "",
                        "tasks": tasks_to_show,
                    }
                )

        if self.sort_by_recommend:
            card_snapshots.sort(
                key=lambda c: (
                    c["rec_rank"] if c["rec_rank"] is not None else 999,
                    c["index"],
                )
            )

        self._last_snapshots = card_snapshots
        self._last_has_games = has_games
        self._last_now = now
        self._last_scanlines = scanlines
        self._last_bg_path = resolve_bg_image_path(bg_img)

        self._update_header_and_status(now)
        self._redraw_canvas()

    def _redraw_canvas(self):
        self._resize_job = None
        if not self.canvas.winfo_exists():
            return
        cv = self.canvas
        w = max(480, cv.winfo_width())
        h = max(320, cv.winfo_height())

        try:
            prev_top = cv.yview()[0]
        except Exception:
            prev_top = 0.0

        cv.delete("all")
        self._overlay_photos.clear()
        self._task_widgets.clear()
        self._hovered_rect = None
        self._set_canvas_cursor("")

        bg_key = (str(self._last_bg_path), w, h, self._last_scanlines)
        if bg_key != self._last_bg_key or self._bg_photo is None:
            self._bg_photo = compose_chat_wallpaper(
                self._last_bg_path,
                w,
                h,
                scanlines=self._last_scanlines,
                veil_alpha=36,
                align_right_bias=0.68,
            )
            self._last_bg_key = bg_key
        self._bg_item = cv.create_image(0, 0, image=self._bg_photo, anchor="nw", tags=("bg_layer",))

        pad_x = 14
        card_w = max(360, w - pad_x * 2 - 4)
        y = 12

        if not self._last_has_games:
            y = self._draw_empty_card(
                cv, pad_x, y, card_w, "还没有添加游戏呢~", "点右上角「+ 游戏」把你常玩的二游交给曳尔沐管吧！"
            )
        elif not self._last_snapshots:
            y = self._draw_empty_card(
                cv, pad_x, y, card_w, "唔嗯…这一栏空空如也！", "点「ALL 全部」就可以看到所有任务和已完成记录哦~"
            )
        else:
            for game in self._last_snapshots:
                y = self._draw_game_card(cv, pad_x, y, card_w, game, self._last_now)
                y += 14

        total_h = max(h, y + 12)
        cv.configure(scrollregion=(0, 0, w, total_h))
        if total_h > h and prev_top > 0:
            cv.yview_moveto(min(prev_top, max(0.0, (total_h - h) / total_h)))
        else:
            cv.yview_moveto(0.0)
        self._align_bg_to_viewport()

    def _draw_empty_card(self, cv: tk.Canvas, x: int, y: int, w: int, title: str, desc: str) -> int:
        ch = 110
        panel = make_namecard_card_photo(w, ch, header_h=24, is_running=False, is_muted=False)
        self._overlay_photos.append(panel)
        cv.create_image(x, y, image=panel, anchor="nw")
        cv.create_text(x + 12, y + 12, text="─ □ ×  EMPTY_LOG", fill="#6C41B8", font=FONTS["mono_tiny"], anchor="w")
        cv.create_text(x + w // 2, y + 52, text=title, fill=COLORS["violet"], font=FONTS["subtitle"])
        cv.create_text(x + w // 2, y + 80, text=desc, fill=COLORS["text_muted"], font=FONTS["small"])
        return y + ch + 14

    def _draw_pill_btn(
        self,
        cv: tk.Canvas,
        rx: int,
        cy: int,
        text: str,
        fg: str,
        bg: str,
        border: str,
        command,
        tag_prefix: str,
    ) -> int:
        est_w = sum(12 if ord(ch) > 127 else 7 for ch in text) + 12
        bh = 21
        x0 = rx - est_w
        y0 = cy - bh // 2
        tag = f"btn_{tag_prefix}_{rx}_{cy}"
        cv.create_rectangle(x0, y0, rx, y0 + bh, fill=bg, outline=border, width=1, tags=(tag,))
        cv.create_text((x0 + rx) // 2, cy, text=text, fill=fg, font=FONTS["tiny"], tags=(tag,))
        cv.tag_bind(tag, "<Button-1>", lambda _e, fn=command: fn())
        return x0 - 5

    def _draw_badge_right(
        self, cv: tk.Canvas, rx: int, cy: int, text: str, fg: str, bg: str
    ) -> tuple[int, list[int]]:
        display = f"[{text}]"
        est_w = sum(11 if ord(ch) > 127 else 7 for ch in display) + 8
        bh = 19
        x0 = rx - est_w
        y0 = cy - bh // 2
        r_id = cv.create_rectangle(x0, y0, rx, y0 + bh, fill=bg, outline=fg, width=1)
        t_id = cv.create_text((x0 + rx) // 2, cy, text=display, fill=fg, font=FONTS["mono_tiny"])
        return x0 - 5, [r_id, t_id]

    def _draw_row_badges(
        self, cv: tk.Canvas, rx: int, cy: int, task_type: str, done: bool,
        status: str | None, weekly_hrs: float | None, deadline: str | None, now: datetime
    ) -> list[int]:
        ids: list[int] = []
        if done:
            rx, b = self._draw_badge_right(cv, rx, cy, "CLR", COLORS["success"], COLORS["success_soft"])
            ids.extend(b)
        elif status == "expired":
            rx, b = self._draw_badge_right(cv, rx, cy, "过期", COLORS["magenta"], COLORS["magenta_dark"])
            ids.extend(b)
        elif status == "soon":
            if task_type == "weekly":
                hrs = max(1, int(weekly_hrs or 1))
                tip = f"! 剩{hrs}h"
            else:
                rem = datetime.fromisoformat(deadline) - now
                hrs = max(1, int(rem.total_seconds() // 3600))
                tip = f"! 剩{hrs}h" if hrs < 48 else f"! 剩{hrs // 24}天"
            rx, b = self._draw_badge_right(cv, rx, cy, tip, COLORS["warning"], COLORS["warning_soft"])
            ids.extend(b)
        elif task_type in ("event", "story") and deadline:
            rx, b = self._draw_badge_right(
                cv, rx, cy, f"DDL {deadline.replace('T', ' ')[5:10]}", COLORS["text_muted"], "#FFFFFF"
            )
            ids.extend(b)
        elif task_type == "event":
            rx, b = self._draw_badge_right(cv, rx, cy, "进行中", COLORS["magenta"], COLORS["magenta_dark"])
            ids.extend(b)
        elif task_type == "story":
            rx, b = self._draw_badge_right(cv, rx, cy, "版本主线", COLORS["story"], COLORS["story_soft"])
            ids.extend(b)

        t_lbl, b_fg, b_bg = TASK_TYPE_META.get(
            task_type, ("TASK", COLORS["text_muted"], COLORS["surface_alt"])
        )
        _rx, b = self._draw_badge_right(cv, rx, cy, t_lbl, b_fg, b_bg)
        ids.extend(b)
        return ids

    def _draw_game_card(
        self, cv: tk.Canvas, x: int, y: int, w: int, game: dict, now: datetime
    ) -> int:
        gid = game["id"]
        collapsed = gid in self._collapsed_games
        skipped = game["skipped"]
        is_running = game["is_running"]
        is_muted = (not game["enabled"]) or skipped
        tasks = game["tasks"]

        header_h = 34
        meta_h = 22
        row_h = 31
        body_pad = 8
        if collapsed:
            card_h = header_h
        else:
            content_h = max(row_h, len(tasks) * row_h) if tasks else 34
            card_h = header_h + meta_h + body_pad + content_h + body_pad

        card_photo = make_namecard_card_photo(
            w, card_h, header_h=header_h, is_running=is_running, is_muted=is_muted
        )
        self._overlay_photos.append(card_photo)
        cv.create_image(x, y, image=card_photo, anchor="nw")

        if is_running:
            tag_bg, tag_fg, title_fg = COLORS["success"], "#FFFFFF", "#086343"
        elif is_muted:
            tag_bg = COLORS["warning"] if skipped else COLORS["text_dim"]
            tag_fg, title_fg = "#FFFFFF", COLORS["text_muted"]
        else:
            tag_bg, tag_fg, title_fg = COLORS["violet"], "#FFFFFF", COLORS["text"]

        cy = y + header_h // 2

        fold_tag = f"fold_{gid}"
        arrow = "▶" if collapsed else "▼"
        cv.create_text(x + 14, cy, text=arrow, fill=COLORS["violet"], font=FONTS["mono_tiny"], tags=(fold_tag,))
        cv.create_rectangle(x + 24, cy - 9, x + 64, cy + 9, fill=tag_bg, outline="", tags=(fold_tag,))
        cv.create_text(x + 44, cy, text=f"CH.{game['index']:02d}", fill=tag_fg, font=FONTS["mono_tiny"], tags=(fold_tag,))
        name_id = cv.create_text(
            x + 74, cy, text=game["name"], fill=title_fg, font=FONTS["subtitle"], anchor="w", tags=(fold_tag,)
        )
        cv.tag_bind(fold_tag, "<Button-1>", lambda _e, game_id=gid: self._toggle_collapse(game_id))

        nb = cv.bbox(name_id)
        badge_x = (nb[2] + 8) if nb else (x + 160)
        if is_running:
            cv.create_rectangle(badge_x, cy - 9, badge_x + 56, cy + 9, fill="#FFFFFF", outline=COLORS["success"], width=1)
            cv.create_text(badge_x + 28, cy, text="[● LIVE]", fill=COLORS["success"], font=FONTS["mono_tiny"])
            badge_x += 62
        elif not game["enabled"]:
            cv.create_rectangle(badge_x, cy - 9, badge_x + 62, cy + 9, fill="#FFFFFF", outline=COLORS["text_dim"], width=1)
            cv.create_text(badge_x + 31, cy, text="[OFFLINE]", fill=COLORS["text_muted"], font=FONTS["mono_tiny"])
            badge_x += 68
        elif skipped:
            cv.create_rectangle(badge_x, cy - 9, badge_x + 64, cy + 9, fill=COLORS["warning_soft"], outline=COLORS["warning"], width=1)
            cv.create_text(badge_x + 32, cy, text="[今日请假]", fill=COLORS["warning"], font=FONTS["mono_tiny"])
            badge_x += 70

        rec_rank = game.get("rec_rank")
        if rec_rank == 1 and game["enabled"] and not skipped:
            cv.create_rectangle(badge_x, cy - 9, badge_x + 76, cy + 9, fill=COLORS["magenta"], outline="#FFFFFF", width=1)
            cv.create_text(badge_x + 38, cy, text="★ 今日首推", fill="#FFFFFF", font=FONTS["tiny"])
            badge_x += 82
        elif rec_rank == 2 and game["enabled"] and not skipped:
            cv.create_rectangle(badge_x, cy - 9, badge_x + 56, cy + 9, fill="#FFFFFF", outline=COLORS["violet"], width=1)
            cv.create_text(badge_x + 28, cy, text="[推荐 #2]", fill=COLORS["violet"], font=FONTS["mono_tiny"])
            badge_x += 62

        if collapsed and game["enabled"] and not skipped:
            if game["pending_count"] > 0:
                txt = f"[{game['pending_count']} 待办]"
                cv.create_rectangle(badge_x, cy - 9, badge_x + 58, cy + 9, fill=COLORS["magenta_dark"], outline=COLORS["magenta"], width=1)
                cv.create_text(badge_x + 29, cy, text=txt, fill=COLORS["magenta"], font=FONTS["mono_tiny"])
            else:
                cv.create_rectangle(badge_x, cy - 9, badge_x + 54, cy + 9, fill=COLORS["success_soft"], outline=COLORS["success"], width=1)
                cv.create_text(badge_x + 27, cy, text="[CLEAR]", fill=COLORS["success"], font=FONTS["mono_tiny"])

        rx = x + w - 8
        rx = self._draw_pill_btn(
            cv, rx, cy, "×", COLORS["magenta"], "#FFFFFF", COLORS["magenta"],
            lambda game_id=gid, gname=game["name"]: self._delete_game(game_id, gname), f"del_{gid}"
        )
        rx = self._draw_pill_btn(
            cv, rx, cy, "配置", COLORS["text"], "#FFFFFF", COLORS["border_strong"],
            lambda game_id=gid: self._edit_game(game_id), f"cfg_{gid}"
        )
        rx = self._draw_pill_btn(
            cv, rx, cy, "+任务", COLORS["violet"], "#FFFFFF", COLORS["violet"],
            lambda game_id=gid: self._add_task(game_id, default_type="daily"), f"task_{gid}"
        )
        rx = self._draw_pill_btn(
            cv, rx, cy, "+主线", "#FFFFFF", COLORS["story"], COLORS["story"],
            lambda game_id=gid: self._add_task(game_id, default_type="story"), f"st_{gid}"
        )
        rx = self._draw_pill_btn(
            cv, rx, cy, "+活动", "#FFFFFF", COLORS["magenta"], COLORS["magenta"],
            lambda game_id=gid: self._add_task(game_id, default_type="event"), f"ev_{gid}"
        )
        if game["enabled"]:
            rx = self._draw_pill_btn(
                cv,
                rx,
                cy,
                "销假" if skipped else "请假",
                COLORS["warning"] if skipped else COLORS["text_muted"],
                COLORS["warning_soft"] if skipped else "#FFFFFF",
                COLORS["warning"] if skipped else COLORS["border_strong"],
                lambda game_id=gid, s=not skipped: self.controller.toggle_skip(game_id, s),
                f"skip_{gid}",
            )

        if collapsed:
            return y + card_h

        my = y + header_h + meta_h // 2 + 1
        meta_parts = [
            f"刷新 {game['daily_reset_time']} (剩 {game['daily_countdown']})",
            f"周常 {WEEKDAY_NAMES[game['weekly_reset_weekday']]} {game['weekly_reset_time']}",
        ]
        if game["process_names"]:
            meta_parts.append(f"进程 {game['process_names'][0]}")
        cv.create_text(
            x + 14,
            my,
            text="  |  ".join(meta_parts),
            fill=COLORS["text_muted"],
            font=FONTS["mono_tiny"],
            anchor="w",
        )
        cv.create_line(x + 10, y + header_h + meta_h, x + w - 10, y + header_h + meta_h, fill="#E8D8FF")

        ry = y + header_h + meta_h + body_pad
        if not tasks:
            cv.create_text(
                x + 16,
                ry + 14,
                text="> 还没有任务呢，点右上角「+活动」或「+任务」让曳尔沐记下来吧~",
                fill=COLORS["text_muted"],
                font=FONTS["small"],
                anchor="w",
            )
            return y + card_h

        for task in tasks:
            self._draw_task_row(cv, x + 10, ry, w - 20, row_h, gid, game["enabled"], task, skipped, now)
            ry += row_h

        return y + card_h

    def _draw_task_row(
        self,
        cv: tk.Canvas,
        x: int,
        y: int,
        w: int,
        h: int,
        game_id: str,
        game_enabled: bool,
        task: dict,
        skipped: bool,
        now: datetime,
    ):
        done = task["done"]
        tid = task["id"]
        cy = y + h // 2
        hit_tag = f"row_{tid}"

        hover_rect = cv.create_rectangle(
            x, y + 1, x + w, y + h - 1, fill="", outline=COLORS["magenta"], width=1, state="hidden"
        )

        bx0, by0 = x + 6, cy - 9
        box_id = cv.create_rectangle(
            bx0,
            by0,
            bx0 + 17,
            by0 + 17,
            fill=COLORS["success"] if done else "#FFFFFF",
            outline="#0A855C" if done else COLORS["border_strong"],
            width=1,
            tags=(hit_tag,),
        )
        check_id = cv.create_line(
            bx0 + 3,
            by0 + 8,
            bx0 + 7,
            by0 + 13,
            bx0 + 14,
            by0 + 4,
            fill="#FFFFFF",
            width=2,
            state="normal" if done else "hidden",
            tags=(hit_tag,),
        )

        rx = x + w - 4

        del_tag = f"tdel_{tid}"
        cv.create_text(rx - 14, cy, text="[删]", fill=COLORS["text_dim"], font=FONTS["mono_tiny"], tags=(del_tag,))
        cv.tag_bind(
            del_tag,
            "<Button-1>",
            lambda _e, gid=game_id, task_id=tid, tname=task["name"]: self._delete_task(gid, task_id, tname),
        )
        rx -= 30

        edit_tag = f"tedit_{tid}"
        cv.create_text(rx - 14, cy, text="[改]", fill=COLORS["text_dim"], font=FONTS["mono_tiny"], tags=(edit_tag,))
        cv.tag_bind(edit_tag, "<Button-1>", lambda _e, gid=game_id, task_id=tid: self._edit_task(gid, task_id))
        rx -= 32

        rx_badges_start = rx
        badge_ids = self._draw_row_badges(
            cv, rx_badges_start, cy, task["type"], done, task["status"],
            task["weekly_hrs"], task["deadline"], now
        )

        fg = COLORS["text_dim"] if (done or skipped or not game_enabled) else COLORS["text"]
        font = FONTS["strike"] if done else FONTS["body_bold"]
        text_x = bx0 + 26
        max_text_w = max(120, rx_badges_start - 140 - text_x)
        display_name = task["name"]
        est_chars = max(10, int(max_text_w // 12))
        if len(display_name) > est_chars + 6:
            display_name = display_name[: est_chars + 4] + "…"

        halo_id = cv.create_text(
            text_x + 1,
            cy + 1,
            text=display_name,
            fill="#FFFFFF",
            font=font,
            anchor="w",
            state="hidden" if done else "normal",
            tags=(hit_tag,),
        )
        text_id = cv.create_text(text_x, cy, text=display_name, fill=fg, font=font, anchor="w", tags=(hit_tag,))

        self._task_widgets[tid] = {
            "game_id": game_id,
            "done": done,
            "skipped": skipped,
            "game_enabled": game_enabled,
            "hover_id": hover_rect,
            "box_id": box_id,
            "check_id": check_id,
            "halo_id": halo_id,
            "text_id": text_id,
            "badge_ids": badge_ids,
            "rx_start": rx_badges_start,
            "cy": cy,
            "task_type": task["type"],
            "status": task["status"],
            "weekly_hrs": task["weekly_hrs"],
            "deadline": task["deadline"],
        }

        def _on_row_click(_e, gid=game_id, task_id=tid):
            cur = self._task_widgets.get(task_id, {}).get("done", False)
            self.controller.toggle_task(gid, task_id, not cur)

        cv.tag_bind(hit_tag, "<Button-1>", _on_row_click)

    # ---------- Dialog launchers ----------

    def _add_game(self):
        dlg = GameEditorDialog(self.root, None)
        self.root.wait_window(dlg)
        if dlg.preset_game is not None:
            self.controller.add_preset_game(dlg.preset_game)
        elif dlg.result is not None:
            self.controller.add_game(**dlg.result)

    def _edit_game(self, game_id: str):
        game = self.controller.find_game(game_id)
        if not game:
            return
        dlg = GameEditorDialog(self.root, game)
        self.root.wait_window(dlg)
        if dlg.result is not None:
            self.controller.update_game(game_id, **dlg.result)

    def _delete_game(self, game_id: str, game_name: str):
        if messagebox.askyesno("曳尔沐确认一下", f"确定要移除《{game_name}》和里面的全部任务吗？", parent=self.root):
            self.controller.delete_game(game_id)

    def _add_task(self, game_id: str, default_type: str = "daily"):
        game = self.controller.find_game(game_id)
        if not game:
            return
        dlg = TaskEditorDialog(self.root, game.name, None, default_type=default_type)
        self.root.wait_window(dlg)
        if dlg.result is not None:
            self.controller.add_task(game_id, **dlg.result)

    def _edit_task(self, game_id: str, task_id: str):
        game = self.controller.find_game(game_id)
        if not game:
            return
        task = next((t for t in game.tasks if t.id == task_id), None)
        if not task:
            return
        dlg = TaskEditorDialog(self.root, game.name, task)
        self.root.wait_window(dlg)
        if dlg.result is not None:
            self.controller.update_task(game_id, task_id, **dlg.result)

    def _delete_task(self, game_id: str, task_id: str, task_name: str):
        if messagebox.askyesno("曳尔沐确认一下", f"要把「{task_name}」删掉吗？", parent=self.root):
            self.controller.delete_task(game_id, task_id)

    def _open_settings(self):
        dlg = SettingsDialog(self.root, self.controller)
        self.root.wait_window(dlg)
        if dlg.saved:
            self.refresh()
