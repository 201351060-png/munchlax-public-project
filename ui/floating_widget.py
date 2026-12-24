"""Compact pure-white chat-backdrop mini HUD with Yermu behind scrolling checklist."""
import ctypes
from datetime import datetime
import os
import tkinter as tk
from tkinter import ttk

from core import cycle, recommender
from .theme import (
    COLORS,
    FONTS,
    ProgressBar,
    RetroGradientBar,
    TASK_TYPE_META,
    compose_chat_wallpaper,
    load_avatar_photo,
    make_badge,
    make_frosted_rect_photo,
    resolve_bg_image_path,
)


def _virtual_desktop_bounds(widget: tk.Misc) -> tuple[int, int, int, int]:
    if os.name == "nt":
        try:
            user32 = ctypes.windll.user32
            vx = int(user32.GetSystemMetrics(76))
            vy = int(user32.GetSystemMetrics(77))
            vw = int(user32.GetSystemMetrics(78))
            vh = int(user32.GetSystemMetrics(79))
            if vw > 0 and vh > 0:
                return vx, vy, vx + vw, vy + vh
        except Exception:
            pass
    return 0, 0, widget.winfo_screenwidth(), widget.winfo_screenheight()


class FloatingWidget(tk.Toplevel):
    """Draggable pure-white Y2K mini-HUD with Yermu standing directly behind task text."""

    def __init__(self, master, controller):
        super().__init__(master)
        self.controller = controller
        self._drag_x = 0
        self._drag_y = 0
        self._avatar_photo = load_avatar_photo(36)
        self._bg_photo = None
        self._bg_item = None
        self._last_bg_y = None
        self._syncing_bg = False
        self._last_bg_key = None
        self._overlay_photos: list = []
        self._current_cursor = ""
        self._wheel_remainder = 0.0

        self.overrideredirect(True)
        self.configure(bg=COLORS["frame_black"])
        self.geometry("335x420")

        self.container = tk.Frame(self, bg="#FFFFFF")
        self.container.pack(fill="both", expand=True, padx=3, pady=(3, 0))

        # Draggable Y2K stepped gradient titlebar matching the official namecard
        self.grad_bar = RetroGradientBar(
            self.container, height=28, preset="namecard", steps=18, title="─ □ ×  数海漫游::HUD", cursor="fleur"
        )
        self.grad_bar.pack(fill="x")

        ctrl = tk.Frame(self.grad_bar, bg="#FF8CEB")
        self.grad_bar.create_window(325, 14, window=ctrl, anchor="e", tags="ctrl_win")
        self.grad_bar.bind(
            "<Configure>",
            lambda _e: self.grad_bar.coords("ctrl_win", max(140, self.grad_bar.winfo_width() - 5), 14),
            add="+",
        )

        self.pin_btn = self._icon_btn(ctrl, "PIN", self._toggle_pin)
        self.pin_btn.pack(side="left", padx=2)
        self._icon_btn(ctrl, "↗", self.controller.show_main_window).pack(side="left", padx=2)
        self._icon_btn(ctrl, "×", self.hide_widget, bg=COLORS["magenta"], fg="#FFFFFF").pack(
            side="left", padx=(2, 0)
        )

        # Top progress strip with mini Yermu portrait
        top_info = tk.Frame(self.container, bg=COLORS["surface_alt"], padx=8, pady=5)
        top_info.pack(fill="x")

        if self._avatar_photo is not None:
            av_frame = tk.Frame(
                top_info, bg="#FFFFFF", highlightthickness=1, highlightbackground=COLORS["border_strong"]
            )
            av_frame.pack(side="left", padx=(0, 8))
            tk.Label(av_frame, image=self._avatar_photo, bg="#FFFFFF", bd=0).pack()

        info_right = tk.Frame(top_info, bg=COLORS["surface_alt"])
        info_right.pack(side="left", fill="x", expand=True)

        badge_row = tk.Frame(info_right, bg=COLORS["surface_alt"])
        badge_row.pack(fill="x", pady=(0, 3))
        self.count_badge = make_badge(badge_row, "0 待办", COLORS["success"], COLORS["success_soft"])
        self.count_badge.pack(side="left")
        tk.Label(
            badge_row,
            text="12M // 在线",
            bg=COLORS["surface_alt"],
            fg=COLORS["text_dim"],
            font=FONTS["mono_tiny"],
        ).pack(side="right")

        self.progress = ProgressBar(info_right, height=11, bg="#FFFFFF")
        self.progress.pack(fill="x")

        # True transparent Canvas with Yermu wallpaper directly behind pending tasks
        body_wrap = tk.Frame(self.container, bg="#FFFFFF")
        body_wrap.pack(fill="both", expand=True, padx=4, pady=4)
        self.canvas = tk.Canvas(body_wrap, bg="#FFFFFF", highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(
            body_wrap, orient="vertical", command=self._on_scrollbar, style="Dark.Vertical.TScrollbar"
        )
        # Never mutate canvas inside yscrollcommand (prevents Tk C-level redraw spin)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.bind("<Motion>", self._on_hud_motion)
        self.canvas.bind("<Leave>", lambda _e: self._set_hud_cursor(""))
        self.bind("<MouseWheel>", self._on_mousewheel, add="+")

        # Footer quick controls (N.T.E charcoal-black bottom bar)
        footer = tk.Frame(
            self,
            bg=COLORS["frame_black"],
            padx=8,
            pady=5,
        )
        footer.pack(fill="x")
        self.footer_lbl = tk.Label(
            footer,
            text="曳尔沐盯着你清日常哦~",
            bg=COLORS["frame_black"],
            fg=COLORS["cyan_bright"],
            font=FONTS["tiny"],
        )
        self.footer_lbl.pack(side="left")
        self.alpha_btn = tk.Label(
            footer,
            text="[透明 92%]",
            bg=COLORS["frame_black"],
            fg="#D6B8FF",
            font=FONTS["mono_tiny"],
            cursor="hand2",
        )
        self.alpha_btn.pack(side="right")
        self.alpha_btn.bind("<Button-1>", lambda _e: self._cycle_alpha())

        for w in (self.grad_bar, top_info):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._on_drag)
            w.bind("<ButtonRelease-1>", self._end_drag)

        self.apply_settings()
        self._restore_position()
        self.withdraw()

    def _set_hud_cursor(self, cursor: str):
        if cursor != self._current_cursor and self.canvas.winfo_exists():
            self._current_cursor = cursor
            self.canvas.configure(cursor=cursor)

    def _on_hud_motion(self, event):
        if not self.canvas.winfo_exists():
            return
        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        want = any(
            any(t.startswith("hud_") for t in self.canvas.gettags(it))
            for it in self.canvas.find_overlapping(cx, cy, cx, cy)
        )
        self._set_hud_cursor("hand2" if want else "")

    def _sync_bg(self, force: bool = False):
        if self._bg_item is not None and self.canvas.winfo_exists():
            self.canvas.coords(self._bg_item, 0, int(round(self.canvas.canvasy(0))))

    def _on_scrollbar(self, *args):
        self.canvas.yview(*args)
        self._sync_bg()

    def _on_mousewheel(self, event):
        if not self.canvas.winfo_exists():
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
            self.canvas.yview_scroll(steps * 2, "units")
            self._sync_bg()
        return "break"

    def _icon_btn(self, parent, text, command, bg=None, fg=None):
        bg = bg or "#FFFFFF"
        fg = fg or COLORS["text"]
        lbl = tk.Label(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            font=FONTS["mono_tiny"],
            cursor="hand2",
            relief="raised",
            bd=1,
            padx=4,
            pady=1,
        )
        lbl.bind("<Button-1>", lambda _e: command())
        return lbl

    def _start_drag(self, event):
        self._drag_x = event.x_root - self.winfo_x()
        self._drag_y = event.y_root - self.winfo_y()

    def _on_drag(self, event):
        x = event.x_root - self._drag_x
        y = event.y_root - self._drag_y
        self.geometry(f"+{x}+{y}")

    def _end_drag(self, _event):
        self.controller.save_widget_position(self.winfo_x(), self.winfo_y())

    def _restore_position(self):
        with self.controller.state.lock:
            sx = self.controller.state.settings.widget_x
            sy = self.controller.state.settings.widget_y
        vx0, vy0, vx1, vy1 = _virtual_desktop_bounds(self)
        sw = self.winfo_screenwidth()
        if sx is None or sy is None or sx < vx0 - 250 or sx > vx1 - 60 or sy < vy0 or sy > vy1 - 60:
            x = max(20, sw - 360)
            y = 40
        else:
            x, y = sx, sy
        self.geometry(f"335x420+{x}+{y}")

    def apply_settings(self):
        with self.controller.state.lock:
            topmost = self.controller.state.settings.widget_topmost
            alpha = self.controller.state.settings.widget_alpha
        self.attributes("-topmost", topmost)
        try:
            self.attributes("-alpha", alpha)
        except tk.TclError:
            pass
        self.pin_btn.configure(
            bg=COLORS["success"] if topmost else "#FFFFFF",
            fg="#FFFFFF" if topmost else COLORS["text_muted"],
        )
        self.alpha_btn.configure(text=f"[透明 {int(round(alpha * 100))}%]")

    def _toggle_pin(self):
        self.controller.toggle_widget_topmost()
        self.apply_settings()

    def _cycle_alpha(self):
        self.controller.cycle_widget_alpha()
        self.apply_settings()

    def show_widget(self):
        self.apply_settings()
        self.deiconify()
        self.update_idletasks()
        self.refresh()
        self.lift()

    def hide_widget(self):
        self.withdraw()

    def refresh(self):
        if not self.winfo_exists():
            return

        now = datetime.now()
        running_ids = self.controller.monitor.running_game_ids
        total_daily = 0
        done_daily = 0
        pending_total = 0
        card_snapshots = []

        with self.controller.state.lock:
            bg_img = resolve_bg_image_path(self.controller.state.settings.background_image)
            scanlines = self.controller.state.settings.enable_scanlines
            for game in self.controller.state.games:
                if not game.enabled:
                    continue
                skipped = cycle.is_skipped(game, now)
                for t in game.tasks:
                    if t.type == "daily" and not skipped:
                        total_daily += 1
                        if cycle.is_completed(self.controller.state, game, t, now):
                            done_daily += 1
                pending = cycle.pending_tasks(self.controller.state, game, now)
                pending_total += len(pending)
                if not pending:
                    continue
                rows = []
                for task in pending:
                    t_lbl, fg, bg = TASK_TYPE_META.get(
                        task.type, ("TASK", COLORS["text_muted"], COLORS["surface_alt"])
                    )
                    status = cycle.deadline_status(game, task, now)
                    if status == "expired":
                        t_lbl, fg, bg = "过期", COLORS["magenta"], COLORS["magenta_dark"]
                    elif status == "soon":
                        t_lbl, fg, bg = f"{t_lbl}!", COLORS["warning"], COLORS["warning_soft"]
                    rows.append((task.id, task.name, t_lbl, fg, bg))
                card_snapshots.append(
                    (game.id, game.name, game.id in running_ids, cycle.daily_countdown(game, now), rows)
                )

        recs = recommender.recommend_games(self.controller.state, now)
        rec_order = {r.game_id: i for i, r in enumerate(recs)}
        top_rec = next((r for r in recs if r.score > 0), None)
        card_snapshots.sort(key=lambda item: rec_order.get(item[0], 999))

        cv = self.canvas
        w = max(280, cv.winfo_width() or 308)
        h = max(240, cv.winfo_height() or 305)
        cv.delete("all")
        self._overlay_photos.clear()

        bg_key = (str(bg_img), w, h, scanlines)
        if bg_key != self._last_bg_key or self._bg_photo is None:
            self._bg_photo = compose_chat_wallpaper(
                bg_img, w, h, scanlines=scanlines, veil_alpha=45, align_right_bias=0.56
            )
            self._last_bg_key = bg_key
        self._bg_item = cv.create_image(0, 0, image=self._bg_photo, anchor="nw", tags=("bg_layer",))
        self._last_bg_y = 0

        y = 6
        cw = w - 12
        for gid, gname, is_running, countdown, rows in card_snapshots:
            hdr_h = 26
            row_h = 26
            ch = hdr_h + 6 + len(rows) * row_h + 4
            border_rgba = (14, 184, 129, 240) if is_running else (180, 92, 255, 235)
            panel = make_frosted_rect_photo(cw, ch, (255, 255, 255, 165), border_rgba, 2)
            self._overlay_photos.append(panel)
            cv.create_image(6, y, image=panel, anchor="nw")

            h_rgba = (196, 251, 234, 225) if is_running else (225, 210, 255, 220)
            h_img = make_frosted_rect_photo(cw - 4, hdr_h - 2, h_rgba, None, 0)
            self._overlay_photos.append(h_img)
            cv.create_image(8, y + 2, image=h_img, anchor="nw")

            dot = "● " if is_running else ""
            cv.create_text(
                14, y + hdr_h // 2, text=f"{dot}{gname}",
                fill="#086343" if is_running else COLORS["text"], font=FONTS["small_bold"], anchor="w"
            )
            cv.create_text(
                6 + cw - 8, y + hdr_h // 2, text=countdown,
                fill=COLORS["blue"], font=FONTS["mono_tiny"], anchor="e"
            )

            ry = y + hdr_h + 4
            for tid, tname, t_lbl, fg, bg in rows:
                cy = ry + row_h // 2
                tag = f"hud_{tid}"
                bx0, by0 = 14, cy - 7
                cv.create_rectangle(
                    bx0, by0, bx0 + 14, by0 + 14, fill="#FFFFFF", outline=COLORS["border_strong"], width=1, tags=(tag,)
                )
                # Right badge
                disp = f"[{t_lbl}]"
                bw = sum(10 if ord(c) > 127 else 6 for c in disp) + 6
                rx = 6 + cw - 6
                cv.create_rectangle(rx - bw, cy - 8, rx, cy + 8, fill=bg, outline=fg, width=1)
                cv.create_text(rx - bw // 2, cy, text=disp, fill=fg, font=FONTS["mono_tiny"])

                max_ch = max(6, int((rx - bw - 40) // 11))
                short = tname if len(tname) <= max_ch + 2 else (tname[: max_ch] + "…")
                cv.create_text(35, cy + 1, text=short, fill="#FFFFFF", font=FONTS["small_bold"], anchor="w", tags=(tag,))
                cv.create_text(34, cy, text=short, fill=COLORS["text"], font=FONTS["small_bold"], anchor="w", tags=(tag,))

                cv.tag_bind(
                    tag, "<Button-1>",
                    lambda _e, game_id=gid, task_id=tid: self.controller.toggle_task(game_id, task_id, True),
                )
                ry += row_h
            y += ch + 8

        if not card_snapshots:
            panel = make_frosted_rect_photo(cw, 92, (255, 255, 255, 185), (14, 165, 113, 210), 1)
            self._overlay_photos.append(panel)
            cv.create_image(6, 56, image=panel, anchor="nw")
            cv.create_text(w // 2, 86, text="[ ALL CLEAR ]", fill=COLORS["success"], font=FONTS["mono_title"])
            cv.create_text(w // 2, 118, text="曳尔沐：今天全部打完啦，去摸鱼吧~", fill=COLORS["text_muted"], font=FONTS["small"])

        cv.configure(scrollregion=(0, 0, w, max(h, y + 6)))
        self._sync_bg()

        ratio = (done_daily / total_daily) if total_daily > 0 else 1.0
        self.progress.set_progress(ratio)
        if pending_total > 0:
            self.count_badge.configure(
                text=f"[剩 {pending_total} 项]",
                fg=COLORS["magenta"],
                bg=COLORS["magenta_dark"],
                highlightbackground=COLORS["magenta"],
            )
            if top_rec is not None:
                self.footer_lbl.configure(text=f"★首推:《{top_rec.game_name}》 日常 {done_daily}/{total_daily}")
            else:
                self.footer_lbl.configure(text=f"曳尔沐提醒：日常 {done_daily}/{total_daily}")
        else:
            self.count_badge.configure(
                text="[ALL CLEAR]",
                fg=COLORS["success"],
                bg=COLORS["success_soft"],
                highlightbackground=COLORS["success"],
            )
            self.footer_lbl.configure(text="曳尔沐：今天全清完咯~")
