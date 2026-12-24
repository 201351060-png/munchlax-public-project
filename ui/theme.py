"""Y2K 'Digital Sea Roaming' (数海漫游) ELYMS / Yermu official namecard theme & renderer."""
import ctypes
import os
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
DEFAULT_BG_IMAGE = ASSETS_DIR / "yermu_bg.png"
DEFAULT_AVATAR_IMAGE = ASSETS_DIR / "yermu_avatar.png"
NAMECARD_IMAGE = ASSETS_DIR / "yermu_namecard_official.png"

COLORS = {
    # Crisp porcelain-white & Y2K pixel browser palette sampled from official namecard
    "bg": "#FFFFFF",
    "surface": "#FFFFFF",
    "surface_alt": "#F7F3FF",
    "surface_hover": "#EFE7FF",
    "frame_black": "#1E1F24",
    "frame_black_alt": "#262830",
    "frame_subtext": "#585D6E",
    "bevel_light": "#FFFFFF",
    "bevel_bright": "#F4EEFF",
    "bevel_dark": "#C6B2F2",
    "border": "#DFCFFF",
    "border_strong": "#B45CFF",
    "pixel_shadow": "#D9C2FF",
    # Crisp dark denim-indigo typography
    "text": "#1D1B38",
    "text_muted": "#5E5A88",
    "text_dim": "#928EB5",
    # Official namecard accents (electric cyan, neon violet-pink, candy magenta, sky blue)
    "blue": "#5E7BFF",
    "blue_soft": "#EDF1FF",
    "cyan": "#00B2D6",
    "cyan_bright": "#7AEBFF",
    "cyan_dark": "#E2FBFF",
    "lime": "#0EB881",
    "lime_dark": "#E1FBF2",
    "magenta": "#E843C8",
    "magenta_bright": "#FF62E6",
    "magenta_dark": "#FFEAF9",
    "violet": "#9B5CFF",
    "violet_soft": "#F3EAFF",
    "yellow": "#D97706",
    "yellow_dark": "#FEF3C7",
    # Semantic aliases
    "accent": "#8F5BFF",
    "accent_hover": "#7642E8",
    "accent_soft": "#F3EAFF",
    "success": "#0EB881",
    "success_soft": "#E1FBF2",
    "warning": "#D97706",
    "warning_soft": "#FEF3C7",
    "danger": "#E843C8",
    "danger_soft": "#FFEAF9",
    "weekly": "#8F5BFF",
    "weekly_soft": "#F3EAFF",
    "event": "#E843C8",
    "event_soft": "#FFEAF9",
    "story": "#EA6A00",
    "story_soft": "#FFF3E0",
    "checkbox_bg": "#FFFFFF",
}

FONT_CN = "Microsoft YaHei UI"
FONT_MONO = "Consolas"

FONTS = {
    "title": (FONT_CN, 14, "bold"),
    "subtitle": (FONT_CN, 10, "bold"),
    "section": (FONT_CN, 10, "bold"),
    "body": (FONT_CN, 10),
    "body_bold": (FONT_CN, 10, "bold"),
    "small": (FONT_CN, 9),
    "small_bold": (FONT_CN, 9, "bold"),
    "tiny": (FONT_CN, 8, "bold"),
    "strike": (FONT_CN, 10, "overstrike"),
    "mono_title": (FONT_MONO, 12, "bold"),
    "mono_bold": (FONT_MONO, 9, "bold"),
    "mono": (FONT_MONO, 9),
    "mono_tiny": (FONT_MONO, 8, "bold"),
}

WEEKDAY_NAMES = {
    1: "周一",
    2: "周二",
    3: "周三",
    4: "周四",
    5: "周五",
    6: "周六",
    7: "周日",
}

TASK_TYPE_META = {
    "daily": ("DAILY", COLORS["cyan"], COLORS["cyan_dark"]),
    "weekly": ("WEEKLY", COLORS["violet"], COLORS["violet_soft"]),
    "event": ("EVENT", COLORS["magenta"], COLORS["magenta_dark"]),
    "story": ("STORY", COLORS["story"], COLORS["story_soft"]),
}

GRADIENT_PRESETS = {
    "namecard": ("#7CEEFF", "#A588FF", "#FF86E8"),
    "violet_cyan": ("#637BFF", "#9E6BFF", "#55DDF8"),
    "magenta_violet": ("#FF64DE", "#A75CFF", "#62B8FF"),
    "lime_cyan": ("#0EB881", "#38D5C8", "#7AEBFF"),
    "soft_ice": ("#D8F6FF", "#EFE3FF", "#FFE4FA"),
}


def enable_high_dpi():
    """Enable sharp HiDPI rendering on Windows before creating Tk root."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def apply_dark_titlebar(window: tk.Misc):
    """Apply charcoal-black Win11 titlebar + neon-violet border matching the N.T.E namecard frame."""
    if os.name != "nt":
        return
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        if not hwnd:
            hwnd = window.winfo_id()
        dark_val = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(dark_val), ctypes.sizeof(dark_val)
            )
        # DWMWA_CAPTION_COLOR (35): #1E1F24 -> BGR 0x00241F1E; DWMWA_BORDER_COLOR (34): #B45CFF -> 0x00FF5CB4
        caption_bgr = ctypes.c_uint32(0x00241F1E)
        border_bgr = ctypes.c_uint32(0x00FF5CB4)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 35, ctypes.byref(caption_bgr), ctypes.sizeof(caption_bgr)
        )
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 34, ctypes.byref(border_bgr), ctypes.sizeof(border_bgr)
        )
    except Exception:
        pass


def configure_ttk_styles(root: tk.Misc):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure(
        "Dark.Vertical.TScrollbar",
        background="#E5D5FF",
        troughcolor="#F9F6FF",
        bordercolor="#D5B8FF",
        arrowcolor="#8F5BFF",
        lightcolor="#FFFFFF",
        darkcolor="#B45CFF",
        relief="raised",
        width=12,
    )
    style.map(
        "Dark.Vertical.TScrollbar",
        background=[("active", "#CFAFFF"), ("pressed", "#9B5CFF")],
    )
    style.configure(
        "Dark.TCombobox",
        fieldbackground="#FFFFFF",
        background="#F3EAFF",
        foreground=COLORS["text"],
        bordercolor=COLORS["border_strong"],
        arrowcolor=COLORS["violet"],
        insertcolor=COLORS["violet"],
        padding=4,
    )
    style.map(
        "Dark.TCombobox",
        fieldbackground=[("readonly", "#FFFFFF")],
        foreground=[("readonly", COLORS["text"])],
        selectbackground=[("readonly", COLORS["violet_soft"])],
        selectforeground=[("readonly", COLORS["text"])],
    )
    style.configure(
        "Dark.Horizontal.TScale",
        background="#FFFFFF",
        troughcolor="#F3EAFF",
        bordercolor=COLORS["border_strong"],
        lightcolor=COLORS["violet"],
        darkcolor=COLORS["magenta"],
    )


def _hex_to_rgb(hx: str) -> tuple[int, int, int]:
    hx = hx.lstrip("#")
    return int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)


def _lerp_color(c1: str, c2: str, t: float) -> str:
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    r = int(r1 + (r2 - r1) * t)
    g = int(g1 + (g2 - g1) * t)
    b = int(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


def _sample_gradient(stops: tuple[str, ...], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, float(t)))
    if len(stops) == 1:
        return _hex_to_rgb(stops[0])
    scaled = t * (len(stops) - 1)
    idx = min(len(stops) - 2, int(scaled))
    frac = scaled - idx
    r1, g1, b1 = _hex_to_rgb(stops[idx])
    r2, g2, b2 = _hex_to_rgb(stops[idx + 1])
    return (
        int(r1 + (r2 - r1) * frac),
        int(g1 + (g2 - g1) * frac),
        int(b1 + (b2 - b1) * frac),
    )


def resolve_bg_image_path(custom_path: str | None) -> Path | None:
    if custom_path:
        p = Path(custom_path)
        if p.exists() and p.is_file():
            return p
    if DEFAULT_BG_IMAGE.exists():
        return DEFAULT_BG_IMAGE
    return None


def load_avatar_photo(size: int = 72) -> ImageTk.PhotoImage | None:
    if not DEFAULT_AVATAR_IMAGE.exists():
        return None
    try:
        im = Image.open(DEFAULT_AVATAR_IMAGE).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(im)
    except Exception:
        return None


def _draw_halftone_dots(
    draw: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    *,
    step: int = 12,
    max_r: float = 3.2,
    color: tuple[int, int, int, int] = (130, 232, 245, 95),
    diagonal_fade: bool = True,
):
    """Draw Y2K halftone dots matching the official Digital Sea Roaming namecard."""
    w = max(1, x1 - x0)
    h = max(1, y1 - y0)
    for row_i, y in enumerate(range(y0 + step // 2, y1, step)):
        offset = (step // 2) if (row_i % 2 == 1) else 0
        for x in range(x0 + offset + step // 2, x1, step):
            if diagonal_fade:
                u = (x - x0) / w
                v = (y - y0) / h
                # Stronger along top-right & bottom-left sweep like the official card
                strength = max(0.0, 1.0 - abs((u * 0.85 + v * 0.65) - 0.65) * 1.9)
            else:
                strength = 0.65
            r = max_r * strength
            if r >= 0.8:
                ri = int(round(r))
                draw.ellipse((x - ri, y - ri, x + ri, y + ri), fill=color)


_BANNER_CACHE: dict[tuple[int, int], ImageTk.PhotoImage] = {}


def compose_namecard_banner(width: int, height: int = 148) -> ImageTk.PhotoImage:
    """Compose an adaptive 'Digital Sea Roaming' (数海漫游) Y2K namecard header banner.

    Right side displays the crisp official chibi Yermu + rainbow + pixel bubble from the namecard.
    Left side extends seamlessly into a retro Y2K pixel browser window with cyan-pink gradient
    title bar, '- □ ×' buttons, and halftone white interior for live status & Yermu speech text.
    """
    w = max(560, int(width))
    h = max(120, int(height))
    key = (w, h)
    cached = _BANNER_CACHE.get(key)
    if cached is not None:
        return cached

    canvas = Image.new("RGBA", (w, h), (96, 118, 255, 255))
    draw = ImageDraw.Draw(canvas)

    # 1. Dreamy electric blue -> periwinkle -> candy-pink backdrop matching the namecard sky
    sky_stops = ("#6A84FF", "#7D7EFF", "#9C7DFF", "#D882FF")
    for x in range(0, w, 4):
        rgb = _sample_gradient(sky_stops, x / max(1, w - 1))
        draw.rectangle((x, 0, min(w, x + 4), h), fill=(*rgb, 255))

    # Subtle Y2K pixel grid over backdrop
    for gx in range(0, w, 16):
        draw.line([(gx, 0), (gx, h)], fill=(255, 255, 255, 28), width=1)
    for gy in range(0, h, 16):
        draw.line([(0, gy), (w, gy)], fill=(255, 255, 255, 28), width=1)

    # 2. Right side: Official chibi Yermu art slice from yermu_namecard_official.png (above the N.T.E black bar)
    right_art_x = w
    if NAMECARD_IMAGE.exists():
        try:
            raw = Image.open(NAMECARD_IMAGE).convert("RGBA")
            # Main art region sits at x=330..872, y=10..412 (pixel bubble + rainbow + full chibi Yermu!)
            art_crop = raw.crop((300, 10, 872, 412))
            scale = h / art_crop.height
            aw = max(120, int(round(art_crop.width * scale)))
            ah = h
            art_resized = art_crop.resize((aw, ah), Image.Resampling.LANCZOS)
            # Soft left-edge feather so it blends effortlessly into the left cyber sky
            feather_w = min(56, aw // 4)
            alpha_mask = Image.new("L", (aw, ah), 255)
            am_draw = ImageDraw.Draw(alpha_mask)
            for fx in range(feather_w):
                a = int(255 * (fx / max(1, feather_w)))
                am_draw.line([(fx, 0), (fx, ah)], fill=a)
            art_resized.putalpha(alpha_mask)
            right_art_x = max(0, w - aw)
            canvas.alpha_composite(art_resized, (right_art_x, 0))
        except Exception:
            pass

    # 3. Left side: Retro Y2K pixel browser window (matching left half of official namecard)
    win_x0 = 12
    win_y0 = 10
    # Leave full breathing room for chibi Yermu on the right (~220px visible on right)
    chibi_reserve = min(245, max(195, int(h * 1.48)))
    win_x1 = max(win_x0 + 340, w - chibi_reserve)
    win_y1 = h - 10
    title_h = 24

    # Hard pixel drop shadow
    draw.rectangle((win_x0 + 4, win_y0 + 4, win_x1 + 4, win_y1 + 4), fill=(91, 56, 200, 120))
    # White pixel browser body
    draw.rectangle((win_x0, win_y0, win_x1, win_y1), fill=(255, 255, 255, 244))
    # Halftone cyan dots inside the white browser body (signature look of the namecard!)
    _draw_halftone_dots(
        draw,
        win_x0 + 6,
        win_y0 + title_h + 2,
        win_x1 - 6,
        win_y1 - 4,
        step=11,
        max_r=3.0,
        color=(135, 232, 245, 76),
        diagonal_fade=True,
    )

    # Cyan -> lavender -> pink pixel title bar
    title_stops = ("#74EEFF", "#A7B4FF", "#FFA0EE")
    bar_w = max(1, win_x1 - win_x0 - 4)
    for sx in range(0, bar_w, 6):
        rgb = _sample_gradient(title_stops, sx / max(1, bar_w - 1))
        draw.rectangle(
            (win_x0 + 2 + sx, win_y0 + 2, min(win_x1 - 2, win_x0 + 2 + sx + 6), win_y0 + title_h),
            fill=(*rgb, 255),
        )

    # Neon purple-magenta 2px outer pixel border & title divider
    draw.rectangle((win_x0, win_y0, win_x1, win_y1), outline=(182, 86, 255, 255), width=2)
    draw.line([(win_x0, win_y0 + title_h), (win_x1, win_y0 + title_h)], fill=(182, 86, 255, 255), width=2)

    # Crisp pixel '- □ ×' glyphs on top-left of browser bar (exact homage to the namecard!)
    gy = win_y0 + title_h // 2 + 1
    gx = win_x0 + 12
    # minus '-'
    draw.rectangle((gx, gy - 1, gx + 9, gy + 1), fill=(166, 70, 236, 255))
    # square '□'
    gx += 16
    draw.rectangle((gx, gy - 5, gx + 9, gy + 4), outline=(166, 70, 236, 255), width=2)
    # cross '×'
    gx += 16
    draw.line([(gx, gy - 4), (gx + 8, gy + 4)], fill=(232, 67, 200, 255), width=2)
    draw.line([(gx + 8, gy - 4), (gx, gy + 4)], fill=(232, 67, 200, 255), width=2)

    # Tiny decorative pixel sparkle near bottom-right of browser frame
    sp_x, sp_y = win_x1 - 14, win_y1 - 14
    draw.line([(sp_x - 5, sp_y), (sp_x + 5, sp_y)], fill=(232, 67, 200, 190), width=2)
    draw.line([(sp_x, sp_y - 5), (sp_x, sp_y + 5)], fill=(232, 67, 200, 190), width=2)

    # Subtle black border along bottom separating banner from controls
    draw.line([(0, h - 2), (w, h - 2)], fill=(30, 31, 36, 255), width=2)

    photo = ImageTk.PhotoImage(canvas.convert("RGB"))
    if len(_BANNER_CACHE) > 8:
        _BANNER_CACHE.clear()
    _BANNER_CACHE[key] = photo
    return photo


def make_button(
    parent,
    text,
    command=None,
    variant="secondary",
    padx=10,
    pady=4,
    font=None,
    width=None,
):
    """Crisp Y2K pixel-outlined button matching the Digital Sea Roaming palette."""
    palettes = {
        "primary": (COLORS["violet"], "#FFFFFF", COLORS["accent_hover"], COLORS["violet"]),
        "success": (COLORS["success"], "#FFFFFF", "#0A996A", "#0A996A"),
        "danger": (COLORS["magenta_dark"], COLORS["magenta"], "#FFD2F3", COLORS["magenta"]),
        "magenta": (COLORS["magenta"], "#FFFFFF", "#CE2EB0", COLORS["magenta"]),
        "warning": (COLORS["yellow_dark"], COLORS["warning"], "#FDE68A", COLORS["warning"]),
        "secondary": ("#FFFFFF", COLORS["text"], "#F3EAFF", COLORS["border_strong"]),
        "ghost": ("#FFFFFF", COLORS["text_muted"], "#F7F3FF", "#FFFFFF"),
        "pill_active": (COLORS["violet"], "#FFFFFF", COLORS["accent_hover"], COLORS["violet"]),
    }
    bg, fg, hover, bdr = palettes.get(variant, palettes["secondary"])
    relief = "flat" if variant == "ghost" else "raised"
    bd = 0 if variant == "ghost" else 2
    btn = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=hover,
        activeforeground=fg,
        relief=relief,
        bd=bd,
        highlightthickness=1 if variant != "ghost" else 0,
        highlightbackground=bdr,
        cursor="hand2",
        font=font or FONTS["small_bold"],
        padx=padx,
        pady=pady,
    )
    if width is not None:
        btn.configure(width=width)
    btn.bind("<Enter>", lambda _e: btn.configure(bg=hover) if btn["state"] != "disabled" else None)
    btn.bind("<Leave>", lambda _e: btn.configure(bg=bg))
    return btn


def make_entry(parent, textvariable=None, width=28):
    return tk.Entry(
        parent,
        textvariable=textvariable,
        width=width,
        bg="#FFFFFF",
        fg=COLORS["text"],
        insertbackground=COLORS["violet"],
        relief="sunken",
        bd=2,
        highlightthickness=1,
        highlightbackground=COLORS["border"],
        highlightcolor=COLORS["violet"],
        font=FONTS["body"],
    )


def make_badge(parent, text, fg, bg, padx=5, pady=1, mono=True):
    """Crisp bracketed Y2K tag badge on white surface."""
    display = text if (text.startswith("[") and text.endswith("]")) else f"[{text}]"
    return tk.Label(
        parent,
        text=display,
        fg=fg,
        bg=bg,
        font=FONTS["mono_tiny"] if mono else FONTS["tiny"],
        padx=padx,
        pady=pady,
        highlightthickness=1,
        highlightbackground=fg,
    )


class RetroGradientBar(tk.Canvas):
    """Stepped Y2K pixel-dithered multi-stop gradient title strip matching the official namecard."""

    def __init__(self, parent, height=28, preset="namecard", steps=24, title="", **kwargs):
        super().__init__(parent, height=height, highlightthickness=0, bd=0, bg=COLORS["violet"], **kwargs)
        self._preset = preset
        self._steps = steps
        self._title = title
        self.bind("<Configure>", lambda _e: self._redraw())

    def set_preset(self, preset: str):
        if preset != self._preset:
            self._preset = preset
            self._redraw()

    def set_title(self, title: str):
        if title != self._title:
            self._title = title
            self._redraw()

    def _redraw(self):
        self.delete("grad")
        self.delete("title_txt")
        w = max(1, self.winfo_width())
        h = max(1, self.winfo_height())
        stops = GRADIENT_PRESETS.get(self._preset, GRADIENT_PRESETS["namecard"])
        step_w = max(4, w / self._steps)
        for i in range(self._steps):
            x0 = int(i * step_w)
            x1 = int((i + 1) * step_w) + 1
            r, g, b = _sample_gradient(stops, i / max(1, self._steps - 1))
            col = f"#{r:02x}{g:02x}{b:02x}"
            self.create_rectangle(x0, 0, x1, h, fill=col, outline="", tags="grad")
        self.create_line(0, 0, w, 0, fill="#FFFFFF", stipple="gray50", tags="grad")
        self.create_line(0, h - 1, w, h - 1, fill=COLORS["border_strong"], tags="grad")
        self.tag_lower("grad")
        if self._title:
            cy = h // 2
            self.create_text(
                11, cy + 1, text=self._title, fill="#1E1B3A", font=FONTS["mono_bold"], anchor="w", tags="title_txt"
            )
            self.create_text(
                10, cy, text=self._title, fill="#FFFFFF", font=FONTS["mono_bold"], anchor="w", tags="title_txt"
            )


def compose_chat_wallpaper(
    image_path: Path | None,
    width: int,
    height: int,
    *,
    scanlines: bool = True,
    veil_alpha: int = 28,
    align_right_bias: float = 0.66,
) -> ImageTk.PhotoImage:
    """Render pure-white Digital Sea Roaming backdrop with halftone dots & Yermu behind checklist."""
    w = max(64, int(width))
    h = max(64, int(height))
    base = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    draw = ImageDraw.Draw(base)

    # Subtle Y2K lavender-cyan grid & halftone dot corners on crisp white
    if scanlines:
        for x in range(0, w, 28):
            draw.line([(x, 0), (x, h)], fill=(244, 239, 255, 255), width=1)
        for y in range(0, h, 28):
            draw.line([(0, y), (w, y)], fill=(244, 239, 255, 255), width=1)
        _draw_halftone_dots(
            draw, 0, 0, w, h, step=20, max_r=3.4, color=(138, 232, 248, 52), diagonal_fade=True
        )

    if image_path and image_path.exists():
        try:
            src = Image.open(image_path).convert("RGBA")
            alpha_extrema = src.getchannel("A").getextrema()
            has_transparency = alpha_extrema[0] < 245

            if has_transparency:
                target_h = int(h * 1.03)
                scale = min((w * 0.85) / src.width, target_h / src.height)
                nw = max(1, int(src.width * scale))
                nh = max(1, int(src.height * scale))
                resized = src.resize((nw, nh), Image.Resampling.LANCZOS)
                cx = int(w * align_right_bias)
                cy = int(h * 0.48)
                rad = int(min(w, h) * 0.42)
                draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(245, 240, 255, 255))
                ox = max(0, min(w - nw, int(w * align_right_bias - nw * 0.50)))
                oy = max(6, h - nh + 12)
                base.alpha_composite(resized, (ox, oy))
            else:
                scale = max(w / src.width, h / src.height)
                nw = max(1, int(src.width * scale))
                nh = max(1, int(src.height * scale))
                resized = src.resize((nw, nh), Image.Resampling.LANCZOS)
                left = max(0, (nw - w) // 2)
                top = max(0, (nh - h) // 2)
                base.alpha_composite(resized.crop((left, top, left + w, top + h)))

            if veil_alpha > 0:
                veil = Image.new("RGBA", (w, h), (255, 255, 255, min(230, max(0, veil_alpha))))
                base.alpha_composite(veil)
        except Exception:
            pass

    return ImageTk.PhotoImage(base.convert("RGB"))


_FROSTED_CACHE: dict[tuple, ImageTk.PhotoImage] = {}


def make_frosted_rect_photo(
    width: int,
    height: int,
    fill_rgba: tuple[int, int, int, int],
    border_rgba: tuple[int, int, int, int] | None = None,
    border_width: int = 1,
) -> ImageTk.PhotoImage:
    """Create (with small cache) a true-alpha frosted RGBA rectangle for Canvas overlays."""
    w = max(4, int(width))
    h = max(4, int(height))
    key = (w, h, fill_rgba, border_rgba, border_width)
    cached = _FROSTED_CACHE.get(key)
    if cached is not None:
        return cached
    im = Image.new("RGBA", (w, h), fill_rgba)
    if border_rgba is not None and border_width > 0:
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, w - 1, h - 1), outline=border_rgba, width=border_width)
    photo = ImageTk.PhotoImage(im)
    if len(_FROSTED_CACHE) > 96:
        _FROSTED_CACHE.clear()
    _FROSTED_CACHE[key] = photo
    return photo


def make_namecard_card_photo(
    width: int,
    height: int,
    header_h: int = 34,
    *,
    is_running: bool = False,
    is_muted: bool = False,
) -> ImageTk.PhotoImage:
    """Create a cached Y2K pixel-browser window card matching the left side of the official namecard."""
    w = max(40, int(width))
    h = max(header_h, int(height))
    key = ("nc_card", w, h, header_h, is_running, is_muted)
    cached = _FROSTED_CACHE.get(key)
    if cached is not None:
        return cached

    shadow = 3
    im = Image.new("RGBA", (w + shadow, h + shadow), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    if is_running:
        border_col = (14, 184, 129, 255)
        shadow_col = (130, 232, 198, 170)
        hdr_stops = ("#B8FBE2", "#8DF0E2", "#B5F2FF")
    elif is_muted:
        border_col = (176, 170, 206, 235)
        shadow_col = (212, 206, 232, 140)
        hdr_stops = ("#ECEAF6", "#E5E2F3", "#EFEAF6")
    else:
        border_col = (180, 92, 255, 245)
        shadow_col = (206, 174, 255, 165)
        hdr_stops = ("#B6F4FF", "#D8C9FF", "#FFC2F2")

    # Pixel offset shadow
    d.rectangle((shadow, shadow, w + shadow - 1, h + shadow - 1), fill=shadow_col)
    # Frosted translucent white window body so Yermu stays visible right behind the tasks
    d.rectangle((0, 0, w - 1, h - 1), fill=(255, 255, 255, 168))

    # Stepped Y2K cyan->lavender->pink header gradient bar
    inner_w = max(1, w - 4)
    for sx in range(0, inner_w, 8):
        rgb = _sample_gradient(hdr_stops, sx / max(1, inner_w - 1))
        d.rectangle((2 + sx, 2, min(w - 2, 2 + sx + 8), header_h), fill=(*rgb, 232))

    # Crisp 2px pixel outer border & header separator
    d.rectangle((0, 0, w - 1, h - 1), outline=border_col, width=2)
    if h > header_h + 2:
        d.line([(1, header_h), (w - 2, header_h)], fill=border_col, width=1)

    photo = ImageTk.PhotoImage(im)
    if len(_FROSTED_CACHE) > 96:
        _FROSTED_CACHE.clear()
    _FROSTED_CACHE[key] = photo
    return photo


class ProgressBar(tk.Canvas):
    """Segmented Y2K cyan->violet->magenta pixel-block progress bar."""

    def __init__(self, parent, height=14, bg=None, track=None, fill=None, **kwargs):
        super().__init__(
            parent,
            height=height,
            bg=bg or "#FFFFFF",
            highlightthickness=1,
            highlightbackground=COLORS["border_strong"],
            bd=0,
            **kwargs,
        )
        self._track = track or "#F7F3FF"
        self._fill = fill or COLORS["violet"]
        self._ratio = 0.0
        self.bind("<Configure>", lambda _e: self._redraw())

    def set_progress(self, ratio: float, fill: str | None = None):
        self._ratio = max(0.0, min(1.0, float(ratio)))
        if fill is not None:
            self._fill = fill
        self._redraw()

    def _redraw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 4 or h <= 4:
            return
        self.create_rectangle(0, 0, w, h, fill=self._track, outline="")
        self.create_line(0, 0, w, 0, fill=COLORS["bevel_dark"])
        self.create_line(0, 0, 0, h, fill=COLORS["bevel_dark"])
        self.create_line(0, h - 1, w, h - 1, fill="#FFFFFF")
        self.create_line(w - 1, 0, w - 1, h, fill="#FFFFFF")

        pad = 2
        seg_w = 10
        gap = 3
        usable_w = max(0, w - pad * 2)
        total_segs = max(1, (usable_w + gap) // (seg_w + gap))
        lit_segs = int(round(total_segs * self._ratio))
        if self._ratio > 0 and lit_segs == 0:
            lit_segs = 1

        stops = ("#25D4F7", "#8F5BFF", "#10B981") if self._ratio >= 1.0 else ("#25D4F7", "#8F5BFF", "#FF5ED8")

        for i in range(total_segs):
            x0 = pad + i * (seg_w + gap)
            x1 = min(w - pad, x0 + seg_w)
            if x1 <= x0:
                break
            if i < lit_segs:
                r, g, b = _sample_gradient(stops, i / max(1, total_segs - 1))
                col = f"#{r:02x}{g:02x}{b:02x}"
                self.create_rectangle(x0, pad, x1, h - pad, fill=col, outline="")
                self.create_line(x0, pad, x1, pad, fill="#FFFFFF", stipple="gray50")
            else:
                self.create_rectangle(x0, pad, x1, h - pad, fill="#EDE4FF", outline="")


class PixelCheckButton(tk.Canvas):
    """Custom hand-drawn 18x18 crisp Y2K pixel checkbox."""

    def __init__(self, parent, checked: bool, on_toggle, bg=None):
        super().__init__(
            parent,
            width=18,
            height=18,
            bg=bg or "#FFFFFF",
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._checked = bool(checked)
        self._on_toggle = on_toggle
        self._hover = False
        self._redraw()
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))

    def _set_hover(self, flag: bool):
        self._hover = flag
        self._redraw()

    def _click(self, _event=None):
        self._checked = not self._checked
        self._redraw()
        if self._on_toggle:
            self._on_toggle(self._checked)

    def set_checked(self, value: bool):
        self._checked = bool(value)
        self._redraw()

    def _redraw(self):
        self.delete("all")
        if self._checked:
            self.create_rectangle(1, 1, 16, 16, fill=COLORS["success"], outline="#0A855C", width=1)
            self.create_line(4, 9, 7, 13, 14, 4, fill="#FFFFFF", width=2)
        else:
            outline = COLORS["magenta"] if self._hover else COLORS["border_strong"]
            fill = COLORS["violet_soft"] if self._hover else "#FFFFFF"
            self.create_rectangle(1, 1, 16, 16, fill=fill, outline=outline, width=1)
            self.create_line(2, 2, 15, 2, fill="#EFE4FF")
            self.create_line(2, 2, 2, 15, fill="#EFE4FF")


class ScrollFrame(tk.Frame):
    """Clean white scrollable container that safely scopes mouse wheel events."""

    def __init__(self, parent, bg=None, **kwargs):
        bg = bg or COLORS["bg"]
        super().__init__(parent, bg=bg, **kwargs)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(
            self,
            orient="vertical",
            command=self.canvas.yview,
            style="Dark.Vertical.TScrollbar",
        )
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        self._hovering = False
        self._wheel_remainder = 0.0
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.canvas.bind("<Enter>", self._on_enter)
        self.canvas.bind("<Leave>", self._on_leave)
        self.inner.bind("<Enter>", self._on_enter)
        self.inner.bind("<Leave>", self._on_leave)

        top = self.winfo_toplevel()
        top.bind("<MouseWheel>", self._on_mousewheel, add="+")

    def _on_enter(self, _event=None):
        self._hovering = True

    def _on_leave(self, _event=None):
        self._hovering = False

    def _on_inner_configure(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self._win_id, width=event.width)

    def _on_mousewheel(self, event):
        if not self.winfo_exists():
            return
        x, y = self.winfo_pointerxy()
        widget_under = self.winfo_containing(x, y)
        if widget_under is None:
            return
        cur = widget_under
        belongs = False
        while cur is not None:
            if cur is self:
                belongs = True
                break
            cur = cur.master
        if not belongs:
            return
        bbox = self.canvas.bbox("all")
        if not bbox or (bbox[3] - bbox[1]) <= self.canvas.winfo_height():
            return
        self._wheel_remainder += -event.delta / 120.0
        steps = int(self._wheel_remainder)
        if steps != 0:
            self._wheel_remainder -= steps
            self.canvas.yview_scroll(steps * 3, "units")
        return "break"
