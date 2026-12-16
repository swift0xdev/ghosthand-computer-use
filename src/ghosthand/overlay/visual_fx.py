"""Signature 60 FPS Win32 per-pixel alpha VisualFX Engine v2: Arctic Frost borders, Obsidian-Cyan cursor & Target Lock-On.

Uses native `UpdateLayeredWindow` (premultiplied 32-bit BGRA DIB surfaces) and
`SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` so the DPI-scaled crystalline frost perimeter,
bold obsidian agent cursor, electric-cyan comet trail, click shockwave ripples, glowing target
lock-on brackets, and frosted keycap toasts render at 60 FPS on the user's monitor while staying
100% click-through and completely invisible to GhostHand's own screen captures and OCR.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
import ctypes
from dataclasses import dataclass
import math
import threading
import time
from typing import Literal

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ghosthand.overlay.input_shield import HumanInputShield, SystemCursorHider
from ghosthand.types import Rect
from ghosthand.win32 import api
from ghosthand.win32.dpi import ensure_dpi_awareness, get_current_desktop_name
from ghosthand.win32.monitors import get_primary_monitor, get_virtual_screen_rect
from ghosthand.win32.timing import ensure_fine_timer, sleep_until

VisualFXTheme = Literal["arctic_frost", "neon_cyan", "obsidian_pulse"]


@dataclass(frozen=True, slots=True)
class FXPalette:
    name: VisualFXTheme
    ice_core: tuple[int, int, int]       # Crisp inner crystalline rim
    glow_primary: tuple[int, int, int]   # Primary electric blue/cyan aura
    glow_deep: tuple[int, int, int]      # Outer deep glacier bloom
    cursor_fill: tuple[int, int, int]    # Bold obsidian-black pointer body
    cursor_rim: tuple[int, int, int]     # Luminous blue outline on pointer
    cursor_spec: tuple[int, int, int]    # Crisp ice-white specular highlight
    pill_bg: tuple[int, int, int]        # Translucent glass pill background
    pill_text: tuple[int, int, int]      # Crisp pill typography


_PALETTES: dict[VisualFXTheme, FXPalette] = {
    "arctic_frost": FXPalette(
        name="arctic_frost",
        ice_core=(228, 250, 255),
        glow_primary=(42, 198, 255),
        glow_deep=(12, 118, 224),
        cursor_fill=(5, 9, 18),
        cursor_rim=(56, 214, 255),
        cursor_spec=(218, 248, 255),
        pill_bg=(7, 15, 30),
        pill_text=(232, 246, 255),
    ),
    "neon_cyan": FXPalette(
        name="neon_cyan",
        ice_core=(212, 252, 255),
        glow_primary=(0, 238, 255),
        glow_deep=(6, 156, 178),
        cursor_fill=(4, 8, 15),
        cursor_rim=(0, 244, 255),
        cursor_spec=(228, 254, 255),
        pill_bg=(5, 16, 26),
        pill_text=(212, 252, 255),
    ),
    "obsidian_pulse": FXPalette(
        name="obsidian_pulse",
        ice_core=(226, 234, 255),
        glow_primary=(96, 170, 255),
        glow_deep=(59, 86, 224),
        cursor_fill=(5, 7, 15),
        cursor_rim=(132, 184, 255),
        cursor_spec=(228, 240, 255),
        pill_bg=(10, 13, 28),
        pill_text=(228, 235, 255),
    ),
}


def get_fx_palette(theme: VisualFXTheme = "arctic_frost") -> FXPalette:
    return _PALETTES.get(theme, _PALETTES["arctic_frost"])


def _load_ui_font(size: int, *, weight: Literal["semibold", "regular", "bold"] = "semibold") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates: tuple[str, ...]
    if weight == "regular":
        candidates = ("SegUIVar.ttf", "segoeui.ttf", "arial.ttf")
    elif weight == "bold":
        candidates = ("segoeuib.ttf", "seguisb.ttf", "arialbd.ttf")
    else:
        candidates = ("seguisb.ttf", "SegUIVar.ttf", "segoeui.ttf", "arialbd.ttf")
    for face in candidates:
        try:
            return ImageFont.truetype(face, max(9, int(size)))
        except Exception:
            continue
    return ImageFont.load_default()


_CURSOR_SPRITE_CACHE: dict[tuple[str, int], Image.Image] = {}


def _get_ssaa_cursor_sprite(palette: FXPalette, c_scale: float) -> Image.Image:
    """Build & cache a 4x supersampled anti-aliased Obsidian-Black cursor with true Gaussian electric-blue glow."""
    key = (palette.name, round(c_scale * 100))
    cached = _CURSOR_SPRITE_CACHE.get(key)
    if cached is not None:
        return cached

    # Local canvas: hotspot sits cleanly at (pad, pad)
    pad = round(28 * c_scale)
    w = round(56 * c_scale) + pad
    h = round(64 * c_scale) + pad
    ss = 4
    hi = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(hi)

    base_poly = (
        (0.0, 0.0),
        (0.0, 28.5),
        (7.2, 22.0),
        (12.6, 31.8),
        (16.8, 29.6),
        (11.4, 20.0),
        (21.2, 20.0),
    )
    poly_hi = [(round((pad + px * c_scale) * ss), round((pad + py * c_scale) * ss)) for (px, py) in base_poly]

    # 1. Soft Gaussian electric-blue outer glow layer (rendered cleanly at 1x after SSAA)
    glow_hi = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_hi)
    gd.polygon(poly_hi, fill=(*palette.glow_primary, 230))
    glow_1x = glow_hi.resize((w, h), Image.Resampling.LANCZOS)
    glow_outer = glow_1x.filter(ImageFilter.GaussianBlur(radius=max(2.0, 6.5 * c_scale)))
    glow_inner = glow_1x.filter(ImageFilter.GaussianBlur(radius=max(1.0, 2.2 * c_scale)))

    # 2. Crisp 4x-SSAA Obsidian body + luminous blue vector rim
    d.polygon(poly_hi, fill=(*palette.cursor_fill, 255))
    rim_w = max(2, round(1.8 * c_scale * ss))
    for i in range(len(poly_hi)):
        p0 = poly_hi[i]
        p1 = poly_hi[(i + 1) % len(poly_hi)]
        d.line([p0, p1], fill=(*palette.cursor_rim, 255), width=rim_w)
        r_j = rim_w // 2
        d.ellipse([p0[0] - r_j, p0[1] - r_j, p0[0] + r_j, p0[1] + r_j], fill=(*palette.cursor_rim, 255))
    # Subtle ice-white inner specular highlight on left blade
    d.line(
        [
            (round((pad + 1.8 * c_scale) * ss), round((pad + 3.2 * c_scale) * ss)),
            (round((pad + 1.8 * c_scale) * ss), round((pad + 23.5 * c_scale) * ss)),
        ],
        fill=(*palette.cursor_spec, 160),
        width=max(1, round(1.0 * c_scale * ss)),
    )
    body_1x = hi.resize((w, h), Image.Resampling.LANCZOS)

    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(glow_outer)
    out.alpha_composite(glow_inner)
    out.alpha_composite(body_1x)
    _CURSOR_SPRITE_CACHE[key] = out
    return out


@dataclass
class _ClickRipple:
    x: int
    y: int
    started_at: float
    button: str = "left"


@dataclass
class _ScrollPulse:
    x: int
    y: int
    direction: str
    started_at: float


@dataclass
class _TargetHighlight:
    rect: Rect
    started_at: float
    duration_s: float = 0.72
    label: str | None = None


def _perimeter_u(orientation: Literal["top", "bottom", "left", "right"], frac: float) -> float:
    """Map edge fraction [0..1] into one unbroken clockwise perimeter coordinate [0..1)."""
    if orientation == "top":
        return 0.32 * frac
    if orientation == "right":
        return 0.32 + 0.18 * frac
    if orientation == "bottom":
        return 0.50 + 0.32 * (1.0 - frac)
    return 0.82 + 0.18 * (1.0 - frac)


_MITRE_MASK_CACHE: dict[tuple[str, int, int, int], Image.Image] = {}


def _get_mitre_mask(
    orientation: Literal["top", "bottom", "left", "right"],
    w: int,
    h: int,
    corner_px: int,
) -> Image.Image:
    """Cached exact 45-degree complementary mitre mask (0 overdraw, 0 diagonal crease)."""
    c = max(1, min(corner_px, w // 2, h // 2))
    key = (orientation, w, h, c)
    cached = _MITRE_MASK_CACHE.get(key)
    if cached is not None:
        return cached
    mask = Image.new("L", (w, h), 255)
    px = mask.load()
    if px is not None:
        if orientation in ("top", "bottom"):
            is_top = orientation == "top"
            for d in range(c):
                y = d if is_top else (h - 1 - d)
                # Strict s < d belongs to left/right; s >= d belongs to top/bottom (exact partition, zero seam)
                for s in range(d):
                    px[s, y] = 0
                    px[w - 1 - s, y] = 0
        else:
            is_left = orientation == "left"
            for d in range(c):
                x = d if is_left else (w - 1 - d)
                # Complementary: s <= d belongs to top/bottom; s > d belongs to left/right
                for s in range(d + 1):
                    px[x, s] = 0
                    px[x, h - 1 - s] = 0
    if len(_MITRE_MASK_CACHE) > 24:
        _MITRE_MASK_CACHE.clear()
    _MITRE_MASK_CACHE[key] = mask
    return mask


def _apply_mitred_corner_alpha(
    img: Image.Image,
    orientation: Literal["top", "bottom", "left", "right"],
    corner_px: int,
) -> None:
    """Apply cached C-speed complementary 45-degree mitre mask to the alpha channel."""
    w, h = img.size
    mask = _get_mitre_mask(orientation, w, h, corner_px)
    r, g, b, a = img.split()
    a_masked = Image.composite(a, Image.new("L", (w, h), 0), mask)
    img.putalpha(a_masked)


def render_frost_border_strip(
    orientation: Literal["top", "bottom", "left", "right"],
    width: int,
    height: int,
    *,
    phase: float,
    palette: FXPalette,
    status_text: str | None = None,
    latency_ms: float | None = None,
    dpi_scale: float = 1.0,
    intensity: float = 1.0,
    pulse_boost: float = 0.0,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
) -> Image.Image:
    """Render a silky, zero-banding liquid Arctic Frost aurora border strip with 45-degree mitred corners."""
    scale = max(1.0, min(2.5, float(dpi_scale)))
    breath = (0.86 + 0.14 * math.sin(phase * 1.75)) * max(0.35, min(1.6, intensity))
    surge = 1.0 + 0.30 * max(0.0, min(1.0, pulse_boost))
    gain = breath * surge

    horiz = orientation in ("top", "bottom")
    long_dim = width if horiz else height
    short_dim = height if horiz else width
    thickness = max(10, min(short_dim, round(36 * scale)))

    # Compact high-precision control grid -> C-speed bilinear upscale (~2ms/strip, silky zero banding)
    samples = max(40, min(72, long_dim // 24))
    grid_d = max(10, min(thickness, 22))
    tau = 2.0 * math.pi
    buf = bytearray(samples * grid_d * 4)

    c_core = palette.ice_core
    c_pri = palette.glow_primary
    c_deep = palette.glow_deep

    # Precompute smooth continuous longitudinal aurora harmonics along unbroken screen perimeter
    waves: list[tuple[float, float]] = []
    for i in range(samples):
        frac = i / max(1, samples - 1)
        u = _perimeter_u(orientation, frac)
        # Primary silky aurora crest gliding clockwise around all 4 monitor edges
        w1 = (0.5 + 0.5 * math.cos(tau * (u - phase * 0.14))) ** 3.2
        # Secondary subtle counter-flowing glacier shimmer
        w2 = (0.5 + 0.5 * math.cos(tau * (u * 2.0 + phase * 0.09 + 0.37))) ** 4.0
        crest = min(1.0, 0.78 * w1 + 0.42 * w2)
        # Gentle corner ambient lift (smooth cosine, zero hard boxes!)
        edge_dist = min(frac, 1.0 - frac)
        corner_lift = 0.22 * math.exp(-((edge_dist / 0.055) ** 2.0))
        waves.append((crest, corner_lift))

    rim_px = max(1.6, 2.0 * scale)
    base_sigma = max(4.5, thickness * 0.31)
    edge_taper_start = thickness * 0.72
    d_scale = (thickness - 1) / max(1, grid_d - 1)

    for gd in range(grid_d):
        d = gd * d_scale
        # Smoothly taper alpha to exact 0.0 at d == thickness-1 so no hard rectangle cutoff ever appears
        if d >= edge_taper_start:
            taper = max(0.0, 1.0 - (d - edge_taper_start) / max(1.0, (thickness - 1) - edge_taper_start))
            taper = taper * taper
        else:
            taper = 1.0

        # Razor-sharp luminous inner glass rim right on the monitor bezel (0..2px)
        rim_factor = math.exp(-((d / rim_px) ** 2.2))
        deep_mix = min(1.0, (d / max(1.0, thickness * 0.85)) ** 1.15)
        r_mid = c_pri[0] * (1.0 - deep_mix) + c_deep[0] * deep_mix
        g_mid = c_pri[1] * (1.0 - deep_mix) + c_deep[1] * deep_mix
        b_mid = c_pri[2] * (1.0 - deep_mix) + c_deep[2] * deep_mix
        row_offset = gd * samples * 4

        for i in range(samples):
            crest, corner_lift = waves[i]
            sigma = base_sigma * (0.88 + 0.34 * crest + 0.22 * corner_lift)
            aura = math.exp(-((d / sigma) ** 1.65)) * taper

            core_mix = min(1.0, rim_factor * (0.72 + 0.28 * crest) + 0.22 * crest * (aura ** 2.2))

            r = int(min(255.0, r_mid * (1.0 - core_mix) + c_core[0] * core_mix))
            g = int(min(255.0, g_mid * (1.0 - core_mix) + c_core[1] * core_mix))
            b = int(min(255.0, b_mid * (1.0 - core_mix) + c_core[2] * core_mix))

            raw_a = (
                rim_factor * (185.0 + 68.0 * crest)
                + aura * (92.0 + 78.0 * crest + 36.0 * corner_lift)
            ) * gain
            a = int(max(0.0, min(248.0, raw_a)))

            idx = row_offset + i * 4
            buf[idx] = r
            buf[idx + 1] = g
            buf[idx + 2] = b
            buf[idx + 3] = a

    strip_small = Image.frombytes("RGBA", (samples, grid_d), bytes(buf))

    # Orient & smoothly upscale onto the exact target strip dimensions
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    if orientation == "top":
        band = strip_small.resize((width, thickness), Image.Resampling.BILINEAR)
        img.paste(band, (0, 0))
    elif orientation == "bottom":
        band = strip_small.transpose(Image.Transpose.FLIP_TOP_BOTTOM).resize((width, thickness), Image.Resampling.BILINEAR)
        img.paste(band, (0, height - thickness))
    elif orientation == "left":
        band = strip_small.transpose(Image.Transpose.TRANSPOSE).resize((thickness, height), Image.Resampling.BILINEAR)
        img.paste(band, (0, 0))
    else:
        band = (
            strip_small.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            .transpose(Image.Transpose.TRANSPOSE)
            .resize((thickness, height), Image.Resampling.BILINEAR)
        )
        img.paste(band, (width - thickness, 0))

    # Apply exact 45-degree anti-aliased mitre so all 4 edges fuse seamlessly with zero corner seam squares
    _apply_mitred_corner_alpha(img, orientation, thickness)

    # Optional legacy status pill (only used when caller explicitly passes status_text)
    if orientation == "top" and status_text and height >= 48:
        draw = ImageDraw.Draw(img)
        ui_font = font or _load_ui_font(round(13 * scale))
        label = f"GHOSTHAND  •  {status_text}"
        if latency_ms is not None and latency_ms > 0:
            label = f"{label}  •  {latency_ms:.0f}ms"
        tb = draw.textbbox((0, 0), label, font=ui_font)
        tw = int(tb[2] - tb[0])
        th = int(tb[3] - tb[1])
        pad_x = round(26 * scale)
        pad_y = round(8 * scale)
        pill_w = tw + pad_x * 2 + round(16 * scale)
        pill_h = max(round(30 * scale), th + pad_y * 2)
        px1 = (width - pill_w) // 2
        py1 = round(14 * scale)
        px2 = px1 + pill_w
        py2 = min(height - 3, py1 + pill_h)
        pill_h = max(20, py2 - py1)

        halo = round(4 * scale)
        draw.rounded_rectangle(
            [px1 - halo, py1 - halo, px2 + halo, py2 + halo],
            radius=pill_h // 2 + halo,
            fill=(*palette.glow_primary, int(min(200, 74 * gain))),
        )
        draw.rounded_rectangle(
            [px1, py1, px2, py2],
            radius=pill_h // 2,
            fill=(*palette.pill_bg, 224),
            outline=(*palette.glow_primary, 240),
            width=max(1, round(1.5 * scale)),
        )
        draw.line(
            [(px1 + pill_h // 2, py1 + 2), (px2 - pill_h // 2, py1 + 2)],
            fill=(*palette.ice_core, 120),
            width=1,
        )
        dot_r = max(3, round(4.5 * scale))
        dot_cx = px1 + round(18 * scale)
        dot_cy = py1 + pill_h // 2
        draw.ellipse(
            [dot_cx - dot_r - 3, dot_cy - dot_r - 3, dot_cx + dot_r + 3, dot_cy + dot_r + 3],
            fill=(*palette.glow_primary, int(min(220, 145 * gain))),
        )
        draw.ellipse(
            [dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r],
            fill=(*palette.ice_core, 250),
        )
        draw.text(
            (px1 + round(32 * scale), py1 + (pill_h - th) // 2 - 1),
            label,
            fill=(*palette.pill_text, 250),
            font=ui_font,
        )

    return img


def render_target_lockon_surface(
    width: int,
    height: int,
    *,
    progress: float,
    palette: FXPalette,
    dpi_scale: float = 1.0,
    label: str | None = None,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
) -> Image.Image:
    """Render glowing Arctic-cyan corner targeting brackets locking onto a clicked/focused element."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    scale = max(1.0, min(2.5, float(dpi_scale)))

    # Smooth fade-in (first 12%), hold, and graceful fade-out
    p = max(0.0, min(1.0, progress))
    env = (p / 0.12) if p < 0.12 else max(0.0, (1.0 - p) / 0.88)
    env = env ** 0.75
    if env <= 0.02:
        return img

    pad = round(8 * scale)
    x1, y1 = pad, pad
    x2, y2 = max(x1 + 8, width - 1 - pad), max(y1 + 8, height - 1 - pad)
    rad = round(8 * scale)

    # Soft translucent ice-cyan interior fill + outer glow frame
    draw.rounded_rectangle(
        [x1 - 2, y1 - 2, x2 + 2, y2 + 2],
        radius=rad + 2,
        outline=(*palette.glow_primary, int(95 * env)),
        width=max(2, round(3 * scale)),
    )
    draw.rounded_rectangle(
        [x1, y1, x2, y2],
        radius=rad,
        fill=(*palette.glow_primary, int(36 * env)),
        outline=(*palette.glow_primary, int(185 * env)),
        width=max(1, round(1.5 * scale)),
    )

    # Crisp luminous cyan/ice-white corner targeting brackets
    bw = max(8, min((x2 - x1) // 3, round(18 * scale)))
    bh = max(8, min((y2 - y1) // 3, round(18 * scale)))
    lw_outer = max(3, round(3.5 * scale))
    lw_inner = max(1, round(1.8 * scale))
    for (cx, cy, sx, sy) in (
        (x1, y1, 1, 1),
        (x2, y1, -1, 1),
        (x1, y2, 1, -1),
        (x2, y2, -1, -1),
    ):
        pts = [(cx + sx * bw, cy), (cx, cy), (cx, cy + sy * bh)]
        draw.line(pts, fill=(*palette.glow_primary, int(235 * env)), width=lw_outer)
        draw.line(pts, fill=(*palette.ice_core, int(250 * env)), width=lw_inner)

    # Optional micro target label at top-left edge if space allows
    if label and (x2 - x1) >= 48 and y1 >= 6:
        ui_font = font or _load_ui_font(round(10 * scale))
        short = label.strip()[:24]
        if short:
            tb = draw.textbbox((0, 0), short, font=ui_font)
            tw = int(tb[2] - tb[0])
            th = int(tb[3] - tb[1])
            lx1 = x1 + 4
            ly1 = max(0, y1 - th - 6)
            lx2 = min(width - 2, lx1 + tw + 10)
            ly2 = min(height - 2, ly1 + th + 4)
            if lx2 > lx1 + 8 and ly2 > ly1 + 6:
                draw.rounded_rectangle(
                    [lx1, ly1, lx2, ly2],
                    radius=4,
                    fill=(*palette.pill_bg, int(215 * env)),
                    outline=(*palette.glow_primary, int(210 * env)),
                    width=1,
                )
                draw.text((lx1 + 5, ly1 + 1), short, fill=(*palette.ice_core, int(245 * env)), font=ui_font)

    return img


def render_cursor_fx_surface(
    *,
    size: int = 260,
    cursor_x: int,
    cursor_y: int,
    trail_points: list[tuple[int, int, float]],
    ripples: list[_ClickRipple],
    scroll_pulse: _ScrollPulse | None,
    action_badge: str | None,
    keycap_toast: str | None = None,
    now: float,
    phase: float,
    palette: FXPalette,
    dpi_scale: float = 1.0,
    show_cursor_aura: bool = True,
    show_click_ripples: bool = True,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
) -> Image.Image:
    """Render the 60 FPS floating DPI-scaled obsidian+electric-cyan cursor, comet trail, ripples & keycaps."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    scale = max(1.0, min(2.5, float(dpi_scale)))
    c_scale = max(1.05, scale * 0.94)
    half = size // 2
    ox = cursor_x - half
    oy = cursor_y - half

    # 1. Silky luminous blue comet motion ribbon
    if show_cursor_aura and len(trail_points) >= 2:
        pts_rel = [
            (px - ox, py - oy, max(0.0, 1.0 - (now - ts) / 0.30))
            for (px, py, ts) in trail_points
            if (now - ts) <= 0.30
        ]
        for idx in range(1, len(pts_rel)):
            x0, y0, a0 = pts_rel[idx - 1]
            x1, y1, a1 = pts_rel[idx]
            life = (a0 + a1) * 0.5
            if life <= 0.03:
                continue
            w_outer = max(3, round(13 * c_scale * life))
            w_inner = max(2, round(5 * c_scale * life))
            draw.line([(x0, y0), (x1, y1)], fill=(*palette.glow_primary, int(135 * life)), width=w_outer)
            draw.line([(x0, y0), (x1, y1)], fill=(*palette.ice_core, int(195 * life)), width=w_inner)

    # 2. Concentric expanding ice-cyan click shockwave ripples
    if show_click_ripples:
        for rip in ripples:
            age = now - rip.started_at
            if age < 0.0 or age > 0.48:
                continue
            p = age / 0.48
            eased = 1.0 - (1.0 - p) ** 3
            rx = rip.x - ox
            ry = rip.y - oy
            r_outer = round((10 + eased * 64) * c_scale)
            r_inner = round((5 + eased * 38) * c_scale)
            a_outer = int(235 * (1.0 - p))
            a_inner = int(252 * max(0.0, 1.0 - p * 1.25))
            if a_outer > 2:
                draw.ellipse(
                    [rx - r_outer, ry - r_outer, rx + r_outer, ry + r_outer],
                    outline=(*palette.glow_primary, a_outer),
                    width=max(2, round(3.5 * c_scale)),
                )
            if a_inner > 2:
                draw.ellipse(
                    [rx - r_inner, ry - r_inner, rx + r_inner, ry + r_inner],
                    outline=(*palette.ice_core, a_inner),
                    width=max(2, round(2.2 * c_scale)),
                )

    # 3. Animated triple-chevron smooth scroll glow beside cursor
    if scroll_pulse is not None:
        s_age = now - scroll_pulse.started_at
        if 0.0 <= s_age <= 0.50:
            sp = s_age / 0.50
            sa = int(240 * (1.0 - sp))
            cx = half + round(36 * c_scale)
            cy = half + round(20 * c_scale)
            drift = round(sp * 16 * c_scale) * (1 if scroll_pulse.direction in ("down", "right") else -1)
            for k in range(3):
                ka = max(10, int(sa * (1.0 - k * 0.22)))
                if scroll_pulse.direction in ("down", "up"):
                    y_off = cy + drift + k * round(8 * c_scale)
                    w_ch = round(8 * c_scale)
                    h_ch = round(4 * c_scale)
                    pts = (
                        [(cx - w_ch, y_off - h_ch), (cx, y_off + h_ch), (cx + w_ch, y_off - h_ch)]
                        if scroll_pulse.direction == "down"
                        else [(cx - w_ch, y_off + h_ch), (cx, y_off - h_ch), (cx + w_ch, y_off + h_ch)]
                    )
                else:
                    x_off = cx + drift + k * round(8 * c_scale)
                    w_ch = round(4 * c_scale)
                    h_ch = round(8 * c_scale)
                    pts = (
                        [(x_off - w_ch, cy - h_ch), (x_off + w_ch, cy), (x_off - w_ch, cy + h_ch)]
                        if scroll_pulse.direction == "right"
                        else [(x_off + w_ch, cy - h_ch), (x_off - w_ch, cy), (x_off + w_ch, cy + h_ch)]
                    )
                draw.line(pts, fill=(*palette.glow_primary, int(ka * 0.8)), width=max(2, round(3.5 * c_scale)))
                draw.line(pts, fill=(*palette.ice_core, ka), width=max(1, round(2.0 * c_scale)))

    # 4. Signature 4x-SSAA Bold Obsidian-Black Cursor with True Gaussian Electric-Blue Glow
    if show_cursor_aura:
        sprite = _get_ssaa_cursor_sprite(palette, c_scale)
        pad = round(28 * c_scale)
        img.alpha_composite(sprite, dest=(half - pad, half - pad))

    # 5. Sleek 4x-SSAA Frosted-Glass Keycap Toast or Action Micro-Tag beside cursor (zero clipping!)
    badge_text = keycap_toast or action_badge
    if badge_text:
        is_keycap = bool(keycap_toast)
        ui_font = font or _load_ui_font(round((11.5 if is_keycap else 10.5) * scale), weight="semibold")
        tb = draw.textbbox((0, 0), badge_text, font=ui_font)
        tw = int(tb[2] - tb[0])
        ref_b = draw.textbbox((0, 0), "Ag", font=ui_font)
        ref_h = int(ref_b[3] - ref_b[1])
        ref_top = int(ref_b[1])

        pad_x = round((10 if is_keycap else 8) * scale)
        pad_y = round((5 if is_keycap else 4) * scale)
        bw = tw + pad_x * 2
        bh = ref_h + pad_y * 2
        bx1 = half + round(20 * c_scale)
        by1 = half + round(24 * c_scale)
        # Keep entire toast cleanly inside the surface without ever clipping text
        if bx1 + bw > size - 6:
            bx1 = max(6, size - 6 - bw)
        if by1 + bh > size - 6:
            by1 = max(6, size - 6 - bh)
        bx2 = bx1 + bw
        by2 = by1 + bh
        if bw > 14 and bh > 12:
            brad = round((7 if is_keycap else 6) * scale)
            bbox = (bx1, by1, bx2, by2)
            b_mask = _ssaa_rounded_mask(size, size, bbox, brad, ss=4)
            b_grad = _make_vertical_gradient(
                bw,
                bh,
                (22, 30, 48, 236) if is_keycap else (14, 20, 34, 220),
                (10, 14, 24, 242) if is_keycap else (8, 12, 22, 228),
            )
            b_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            b_layer.paste(b_grad, (bx1, by1))
            b_layer.putalpha(
                Image.composite(b_layer.getchannel("A"), Image.new("L", (size, size), 0), b_mask)
            )
            img.alpha_composite(b_layer)
            rim_c = (*palette.glow_primary, 175) if is_keycap else (148, 185, 225, 115)
            img.alpha_composite(_ssaa_rounded_outline(size, size, bbox, brad, rim_c, stroke_px=1.0 * scale, ss=4))
            draw = ImageDraw.Draw(img)
            draw.text(
                (bx1 + pad_x, round(by1 + bh / 2.0 - ref_h / 2.0 - ref_top)),
                badge_text,
                fill=(241, 248, 255, 250),
                font=ui_font,
            )

    return img


def _make_vertical_gradient(
    width: int,
    height: int,
    top_rgba: tuple[int, int, int, int],
    bot_rgba: tuple[int, int, int, int],
) -> Image.Image:
    """Fast smooth vertical linear RGBA gradient image."""
    strip = Image.new("RGBA", (1, max(1, height)))
    px = []
    denom = max(1, height - 1)
    for y in range(height):
        t = y / denom
        px.append(
            (
                round(top_rgba[0] + (bot_rgba[0] - top_rgba[0]) * t),
                round(top_rgba[1] + (bot_rgba[1] - top_rgba[1]) * t),
                round(top_rgba[2] + (bot_rgba[2] - top_rgba[2]) * t),
                round(top_rgba[3] + (bot_rgba[3] - top_rgba[3]) * t),
            )
        )
    strip.putdata(px)
    return strip.resize((max(1, width), max(1, height)), Image.Resampling.NEAREST)


def _ssaa_rounded_mask(
    width: int,
    height: int,
    box: tuple[int, int, int, int],
    radius: int,
    *,
    ss: int = 4,
) -> Image.Image:
    """Render an ultra-smooth 4x supersampled anti-aliased rounded rectangle alpha mask."""
    m = Image.new("L", (width * ss, height * ss), 0)
    md = ImageDraw.Draw(m)
    md.rounded_rectangle(
        [box[0] * ss, box[1] * ss, box[2] * ss, box[3] * ss],
        radius=max(1, radius * ss),
        fill=255,
    )
    return m.resize((width, height), Image.Resampling.LANCZOS)


def _ssaa_rounded_outline(
    width: int,
    height: int,
    box: tuple[int, int, int, int],
    radius: int,
    color: tuple[int, int, int, int],
    stroke_px: float = 1.0,
    *,
    ss: int = 4,
) -> Image.Image:
    """Render a razor-sharp 4x supersampled anti-aliased hairline rounded border."""
    layer = Image.new("RGBA", (width * ss, height * ss), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.rounded_rectangle(
        [box[0] * ss, box[1] * ss, box[2] * ss, box[3] * ss],
        radius=max(1, radius * ss),
        outline=color,
        width=max(2, round(stroke_px * ss)),
    )
    return layer.resize((width, height), Image.Resampling.LANCZOS)


def render_dynamic_island_hud(
    *,
    status_text: str,
    phase: float,
    palette: FXPalette,
    dpi_scale: float = 1.0,
    latency_ms: float | None = None,
    stop_hovered: bool = False,
    locked_flash: float = 0.0,
    input_locked: bool = True,
    font_brand: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
    font_status: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
    font_meta: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None,
) -> tuple[Image.Image, Rect]:
    """Render an Apple Dynamic Island / Linear / Codex-tier frosted-glass HUD with 4x SSAA & Gaussian depth.

    Returns (rgba_image, stop_button_local_rect).
    """
    scale = max(1.0, min(2.5, float(dpi_scale)))
    f_brand = font_brand or _load_ui_font(round(12.5 * scale), weight="semibold")
    f_status = font_status or _load_ui_font(round(12.0 * scale), weight="regular")
    f_meta = font_meta or _load_ui_font(round(10.8 * scale), weight="regular")
    f_stop = _load_ui_font(round(11.8 * scale), weight="semibold")

    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    brand_txt = "GhostHand"
    raw_act = (status_text or "Active").strip()
    act_txt = raw_act[:28]
    lat_txt = f"{latency_ms:.0f}ms" if (latency_ms is not None and latency_ms > 0) else ""
    stop_txt = "Stop"

    def _measure_w(txt: str, fnt: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> int:
        if not txt:
            return 0
        b = probe.textbbox((0, 0), txt, font=fnt)
        return int(b[2] - b[0])

    def _ref_metrics(fnt: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> tuple[int, int]:
        # Unified cap+descender metrics keep all text on a single razor-straight optical baseline
        b = probe.textbbox((0, 0), "Ag", font=fnt)
        return int(b[3] - b[1]), int(b[1])

    brand_w = _measure_w(brand_txt, f_brand)
    act_w = _measure_w(act_txt, f_status)
    lat_w = _measure_w(lat_txt, f_meta)
    stop_w = _measure_w(stop_txt, f_stop)
    brand_h, brand_top = _ref_metrics(f_brand)
    act_h, act_top = _ref_metrics(f_status)
    lat_h, lat_top = _ref_metrics(f_meta)
    stop_h, stop_top = _ref_metrics(f_stop)

    # Refined compact Dynamic Island geometry
    margin_x = round(24 * scale)
    margin_top = round(14 * scale)
    margin_bot = round(24 * scale)
    pill_h = round(38 * scale)
    radius = pill_h // 2

    left_pad = round(15 * scale)
    dot_slot = round(18 * scale)
    sep_gap = round(16 * scale)
    lat_gap = round(10 * scale) if lat_txt else 0
    right_gap = round(14 * scale)
    stop_icon_sz = round(7.2 * scale)
    stop_icon_gap = round(6.5 * scale)
    stop_pad_x = round(12 * scale)
    stop_btn_w = stop_pad_x * 2 + stop_icon_sz + stop_icon_gap + stop_w
    stop_btn_h = round(26 * scale)
    right_pad = round(6 * scale)

    act_slot = max(round(64 * scale), act_w)
    pill_w = (
        left_pad
        + dot_slot
        + brand_w
        + sep_gap
        + act_slot
        + lat_gap
        + lat_w
        + right_gap
        + stop_btn_w
        + right_pad
    )
    pill_w = max(round(310 * scale), pill_w)

    img_w = pill_w + margin_x * 2
    img_h = pill_h + margin_top + margin_bot

    px1, py1 = margin_x, margin_top
    px2, py2 = px1 + pill_w, py1 + pill_h
    pill_box = (px1, py1, px2, py2)

    breath = 0.80 + 0.20 * math.sin(phase * 2.4)
    warn = max(0.0, min(1.0, locked_flash))
    accent_rgb = (
        round(palette.glow_primary[0] * (1.0 - warn) + 244 * warn),
        round(palette.glow_primary[1] * (1.0 - warn) + 63 * warn),
        round(palette.glow_primary[2] * (1.0 - warn) + 94 * warn),
    )

    img = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))

    # 1. Soft true-Gaussian elevation shadow + whisper-light arctic-blue ambient bloom
    shadow_layer = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow_layer)
    sh_y = round(4 * scale)
    sd.rounded_rectangle(
        [px1, py1 + sh_y, px2, py2 + sh_y],
        radius=radius,
        fill=(0, 0, 0, 155),
    )
    img.alpha_composite(shadow_layer.filter(ImageFilter.GaussianBlur(radius=round(9 * scale))))

    bloom_layer = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bloom_layer)
    bd.rounded_rectangle(
        [px1 - round(1 * scale), py1, px2 + round(1 * scale), py2 + round(1 * scale)],
        radius=radius,
        fill=(*accent_rgb, int((52 + 34 * warn) * breath)),
    )
    img.alpha_composite(bloom_layer.filter(ImageFilter.GaussianBlur(radius=round(10 * scale))))

    # 2. Velvety Obsidian-Glass Capsule Body with smooth vertical depth gradient (4x SSAA clipped)
    pill_mask = _ssaa_rounded_mask(img_w, img_h, pill_box, radius)
    grad = _make_vertical_gradient(
        pill_w,
        pill_h,
        top_rgba=(22, 29, 46, 240),
        bot_rgba=(9, 12, 20, 244),
    )
    body_layer = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    body_layer.paste(grad, (px1, py1))
    # Subtle top-half frosted glass sheen inside the pill
    sheen = _make_vertical_gradient(
        pill_w,
        max(4, pill_h // 2),
        top_rgba=(255, 255, 255, 22),
        bot_rgba=(255, 255, 255, 0),
    )
    body_layer.alpha_composite(sheen, dest=(px1, py1))
    body_layer.putalpha(
        Image.composite(body_layer.getchannel("A"), Image.new("L", (img_w, img_h), 0), pill_mask)
    )
    img.alpha_composite(body_layer)

    # 3. Ultra-refined hairline outer glass rim + crisp top light-catch sheen (4x SSAA)
    rim_alpha = int(78 + 95 * warn)
    rim_col = (*accent_rgb, rim_alpha) if warn > 0.1 else (186, 224, 255, rim_alpha)
    img.alpha_composite(_ssaa_rounded_outline(img_w, img_h, pill_box, radius, rim_col, stroke_px=1.0 * scale))

    # Smoothly feathered liquid-glass specular sheen along top edge (zero abrupt end-caps)
    sheen_w = max(8, pill_w - radius * 2)
    sheen_h = max(2, round(1.5 * scale))
    sheen_strip = Image.new("RGBA", (sheen_w, sheen_h), (0, 0, 0, 0))
    s_px = []
    for _sy in range(sheen_h):
        for sx in range(sheen_w):
            u = sx / max(1, sheen_w - 1)
            bell = math.sin(u * math.pi) ** 1.6
            s_px.append((255, 255, 255, round(72 * bell)))
    sheen_strip.putdata(s_px)
    img.alpha_composite(sheen_strip, dest=(px1 + radius, py1 + round(1 * scale)))

    # 4. Left: Minimalist Breathing Status Orb (true Gaussian halo + 4x SSAA crisp dot)
    orb_cx = px1 + left_pad + round(4 * scale)
    orb_cy = py1 + pill_h // 2
    orb_glow = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    ogd = ImageDraw.Draw(orb_glow)
    gr = round(5.5 * scale)
    ogd.ellipse([orb_cx - gr, orb_cy - gr, orb_cx + gr, orb_cy + gr], fill=(*accent_rgb, int(215 * breath)))
    img.alpha_composite(orb_glow.filter(ImageFilter.GaussianBlur(radius=round(4.5 * scale))))

    dot_hi = Image.new("RGBA", (img_w * 4, img_h * 4), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dot_hi)
    dr = round(3.3 * scale * 4)
    dd.ellipse(
        [orb_cx * 4 - dr, orb_cy * 4 - dr, orb_cx * 4 + dr, orb_cy * 4 + dr],
        fill=(*palette.ice_core, 252) if warn < 0.2 else (255, 190, 200, 252),
    )
    img.alpha_composite(dot_hi.resize((img_w, img_h), Image.Resampling.LANCZOS))

    # 5. Sleek Modern Stop Pill (right) — 4x SSAA tinted crimson glass, blooming richly on hover!
    sx2 = px2 - right_pad
    sx1 = sx2 - stop_btn_w
    sy1 = py1 + (pill_h - stop_btn_h) // 2
    sy2 = sy1 + stop_btn_h
    stop_rad = stop_btn_h // 2
    stop_box = (sx1, sy1, sx2, sy2)

    hot = stop_hovered or warn > 0.2
    if hot:
        s_glow = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
        sgd = ImageDraw.Draw(s_glow)
        sgd.rounded_rectangle(
            [sx1, sy1, sx2, sy2],
            radius=stop_rad,
            fill=(244, 63, 94, 175 if stop_hovered else int(140 * warn)),
        )
        img.alpha_composite(s_glow.filter(ImageFilter.GaussianBlur(radius=round(6 * scale))))

    stop_mask = _ssaa_rounded_mask(img_w, img_h, stop_box, stop_rad)
    if stop_hovered:
        s_grad = _make_vertical_gradient(stop_btn_w, stop_btn_h, (244, 63, 94, 245), (205, 24, 58, 250))
        s_rim = (255, 205, 212, 185)
        s_fg = (255, 255, 255, 255)
    elif warn > 0.2:
        s_grad = _make_vertical_gradient(stop_btn_w, stop_btn_h, (225, 45, 76, 220), (185, 22, 52, 232))
        s_rim = (255, 168, 182, 175)
        s_fg = (255, 245, 247, 255)
    else:
        # Refined modern Linear/Apple translucent crimson-glass pill (never a harsh 1998 red brick!)
        s_grad = _make_vertical_gradient(stop_btn_w, stop_btn_h, (244, 63, 94, 48), (225, 29, 72, 34))
        s_rim = (251, 113, 133, 98)
        s_fg = (255, 212, 219, 248)

    s_layer = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    s_layer.paste(s_grad, (sx1, sy1))
    s_layer.putalpha(
        Image.composite(s_layer.getchannel("A"), Image.new("L", (img_w, img_h), 0), stop_mask)
    )
    img.alpha_composite(s_layer)
    img.alpha_composite(_ssaa_rounded_outline(img_w, img_h, stop_box, stop_rad, s_rim, stroke_px=1.0 * scale))

    # Crisp 4x SSAA rounded square Stop icon (■) symmetrically centered inside Stop pill
    icon_hi = Image.new("RGBA", (img_w * 4, img_h * 4), (0, 0, 0, 0))
    ihd = ImageDraw.Draw(icon_hi)
    ix1 = sx1 + stop_pad_x
    iy1 = sy1 + (stop_btn_h - stop_icon_sz) // 2
    ihd.rounded_rectangle(
        [ix1 * 4, iy1 * 4, (ix1 + stop_icon_sz) * 4, (iy1 + stop_icon_sz) * 4],
        radius=max(3, round(1.8 * scale * 4)),
        fill=s_fg,
    )
    img.alpha_composite(icon_hi.resize((img_w, img_h), Image.Resampling.LANCZOS))

    # 6. Crisp Native Anti-Aliased Typography (drawn cleanly at 1x for razor-sharp kerning)
    draw = ImageDraw.Draw(img)
    cur_x = px1 + left_pad + dot_slot
    mid_y = py1 + pill_h / 2.0

    # Brand ("GhostHand")
    draw.text(
        (cur_x, round(mid_y - brand_h / 2.0 - brand_top)),
        brand_txt,
        fill=(248, 250, 252, 250),
        font=f_brand,
    )
    cur_x += brand_w + sep_gap // 2

    # Hairline muted vertical divider
    div_h = round(13 * scale)
    draw.line(
        [(cur_x, round(mid_y - div_h / 2)), (cur_x, round(mid_y + div_h / 2))],
        fill=(148, 163, 184, 72),
        width=max(1, round(1.0 * scale)),
    )
    cur_x += sep_gap // 2

    # Action status text
    act_color = (253, 164, 175, 250) if warn > 0.15 else (196, 212, 230, 232)
    draw.text(
        (cur_x, round(mid_y - act_h / 2.0 - act_top)),
        act_txt,
        fill=act_color,
        font=f_status,
    )
    cur_x += act_slot

    # Quiet minimalist latency indicator (no clunky box!)
    if lat_txt:
        cur_x += lat_gap
        draw.text(
            (cur_x, round(mid_y - lat_h / 2.0 - lat_top)),
            lat_txt,
            fill=(100, 122, 148, 215),
            font=f_meta,
        )

    # Crisp Stop button label
    draw.text(
        (ix1 + stop_icon_sz + stop_icon_gap, round(mid_y - stop_h / 2.0 - stop_top)),
        stop_txt,
        fill=s_fg,
        font=f_stop,
    )

    _ = input_locked
    return img, Rect(left=sx1, top=sy1, right=sx2, bottom=sy2)


class _LayeredSurface:
    """Reusable Win32 per-pixel alpha WS_EX_LAYERED surface backed by a 32-bit DIB."""

    def __init__(
        self,
        class_name: str,
        hinst: int,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        click_through: bool = True,
    ) -> None:
        self.class_name = class_name
        self.hinst = hinst
        self.width = max(1, width)
        self.height = max(1, height)
        self.x = x
        self.y = y
        self.hwnd: int = 0
        self.hdc_mem: int = 0
        self.hbitmap: int = 0
        self.old_obj: int = 0
        self.bits_ptr: ctypes.c_void_p = ctypes.c_void_p(0)
        self._visible: bool = False

        ex_style = (
            api.WS_EX_LAYERED
            | api.WS_EX_TOPMOST
            | api.WS_EX_TOOLWINDOW
            | api.WS_EX_NOACTIVATE
        )
        if click_through:
            ex_style |= api.WS_EX_TRANSPARENT
        hwnd = api.user32.CreateWindowExW(
            ex_style,
            class_name,
            "GhostHand VisualFX",
            api.WS_POPUP,
            x,
            y,
            self.width,
            self.height,
            None,
            None,
            hinst,
            None,
        )
        self.hwnd = int(hwnd or 0)
        if not self.hwnd:
            return

        # Exclude overlay from GhostHand's own screenshots & OCR (Windows 10 2004+ / Windows 11)
        api.user32.SetWindowDisplayAffinity(self.hwnd, api.WDA_EXCLUDEFROMCAPTURE)
        self._alloc_dib(self.width, self.height)
        api.user32.ShowWindow(self.hwnd, api.SW_SHOW)
        self._visible = True

    def _alloc_dib(self, width: int, height: int) -> None:
        self.width = max(1, width)
        self.height = max(1, height)
        if self.old_obj and self.hdc_mem:
            api.gdi32.SelectObject(self.hdc_mem, self.old_obj)
            self.old_obj = 0
        if self.hbitmap:
            api.gdi32.DeleteObject(self.hbitmap)
            self.hbitmap = 0
        self.bits_ptr = ctypes.c_void_p(0)

        hdc_screen = api.user32.GetDC(None)
        try:
            if not self.hdc_mem:
                self.hdc_mem = int(api.gdi32.CreateCompatibleDC(hdc_screen) or 0)
            if self.hdc_mem:
                bmi = api.BITMAPINFO()
                bmi.bmiHeader.biSize = ctypes.sizeof(api.BITMAPINFOHEADER)
                bmi.bmiHeader.biWidth = self.width
                bmi.bmiHeader.biHeight = -self.height  # top-down 32-bit DIB
                bmi.bmiHeader.biPlanes = 1
                bmi.bmiHeader.biBitCount = 32
                bmi.bmiHeader.biCompression = 0  # BI_RGB
                self.hbitmap = int(
                    api.gdi32.CreateDIBSection(
                        self.hdc_mem,
                        ctypes.byref(bmi),
                        api.DIB_RGB_COLORS,
                        ctypes.byref(self.bits_ptr),
                        None,
                        0,
                    )
                    or 0
                )
                if self.hbitmap:
                    self.old_obj = int(api.gdi32.SelectObject(self.hdc_mem, self.hbitmap) or 0)
        finally:
            if hdc_screen:
                api.user32.ReleaseDC(None, hdc_screen)

    @property
    def is_valid(self) -> bool:
        return bool(self.hwnd and self.hdc_mem and self.hbitmap and self.bits_ptr.value)

    def set_visible(self, visible: bool) -> None:
        if not self.hwnd or self._visible == visible:
            return
        api.user32.ShowWindow(self.hwnd, api.SW_SHOW if visible else api.SW_HIDE)
        self._visible = visible

    def present(
        self,
        rgba_img: Image.Image,
        *,
        x: int | None = None,
        y: int | None = None,
        master_alpha: int = 255,
    ) -> None:
        if not self.hwnd:
            return
        img_w, img_h = rgba_img.size
        if img_w != self.width or img_h != self.height:
            self._alloc_dib(img_w, img_h)
        if not self.is_valid:
            return
        if not self._visible:
            self.set_visible(True)
        if x is not None:
            self.x = x
        if y is not None:
            self.y = y
        premul = rgba_img.convert("RGBa")
        raw = premul.tobytes("raw", "BGRa")
        expected = self.width * self.height * 4
        if len(raw) != expected:
            return
        ptr_val = self.bits_ptr.value
        if ptr_val is None or ptr_val == 0:
            return
        ctypes.memmove(ptr_val, raw, expected)

        alpha_byte = max(0, min(255, int(master_alpha)))
        pt_dst = api.POINT(self.x, self.y)
        pt_src = api.POINT(0, 0)
        sz = api.SIZE(self.width, self.height)
        blend = api.BLENDFUNCTION(api.AC_SRC_OVER, 0, alpha_byte, api.AC_SRC_ALPHA)
        api.user32.UpdateLayeredWindow(
            self.hwnd,
            None,
            ctypes.byref(pt_dst),
            ctypes.byref(sz),
            self.hdc_mem,
            ctypes.byref(pt_src),
            0,
            ctypes.byref(blend),
            api.ULW_ALPHA,
        )

    def destroy(self) -> None:
        if self.old_obj and self.hdc_mem:
            api.gdi32.SelectObject(self.hdc_mem, self.old_obj)
            self.old_obj = 0
        if self.hbitmap:
            api.gdi32.DeleteObject(self.hbitmap)
            self.hbitmap = 0
        if self.hdc_mem:
            api.gdi32.DeleteDC(self.hdc_mem)
            self.hdc_mem = 0
        if self.hwnd:
            api.user32.DestroyWindow(self.hwnd)
            self.hwnd = 0
        self._visible = False


class VisualFXOverlay:
    """60 FPS native Windows Arctic Frost border + Obsidian-Cyan cursor + Dynamic Island STOP HUD + Input Shield."""

    def __init__(
        self,
        *,
        theme: VisualFXTheme = "arctic_frost",
        show_border_aura: bool = True,
        show_cursor_aura: bool = True,
        show_click_ripples: bool = True,
        show_target_box: bool = True,
        show_status_pill: bool = True,
        hide_system_cursor: bool = True,
        lock_human_input: bool = True,
        on_stop_requested: Callable[[str], None] | None = None,
        border_intensity: float = 1.0,
        fps: int = 120,
        idle_timeout_s: float = 18.0,
        skip_headless: bool = True,
    ) -> None:
        self._lock = threading.Lock()
        self._theme: VisualFXTheme = theme
        self._show_border_aura = show_border_aura
        self._show_cursor_aura = show_cursor_aura
        self._show_click_ripples = show_click_ripples
        self._show_target_box = show_target_box
        self._show_status_pill = show_status_pill
        self._hide_system_cursor = hide_system_cursor
        self._lock_human_input = lock_human_input
        self._on_stop_requested = on_stop_requested
        self._border_intensity = max(0.3, min(1.6, float(border_intensity)))
        self._fps = max(20, min(90, int(fps)))
        self._idle_timeout_s = max(0.5, float(idle_timeout_s))
        self._skip_headless = skip_headless

        self._cursor_hider = SystemCursorHider(skip_headless=skip_headless)
        self._input_shield = HumanInputShield(
            on_stop=self._handle_user_stop,
            on_blocked_input=self.flash_locked_hint,
            skip_headless=skip_headless,
        )

        self._trail: deque[tuple[int, int, float]] = deque(maxlen=24)
        self._ripples: deque[_ClickRipple] = deque(maxlen=8)
        self._scroll_pulse: _ScrollPulse | None = None
        self._target_highlight: _TargetHighlight | None = None
        self._status_text: str = "Active"
        self._locked_hint_text: str | None = None
        self._locked_hint_until: float = 0.0
        self._last_latency_ms: float | None = None
        self._action_badge: str | None = None
        self._action_badge_until: float = 0.0
        self._keycap_toast: str | None = None
        self._keycap_toast_until: float = 0.0
        self._border_pulse_at: float = 0.0
        self._stop_button_screen_rect: Rect | None = None
        self._active_ops: int = 0
        self._active_until: float = 0.0
        self._pinned: bool = False

        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._started_ok = False
        self._wndproc_ref: object | None = None

    def set_agent_moving(self, moving: bool) -> None:
        """Signal the HumanInputShield while GhostHand is actively moving/clicking the cursor."""
        self._input_shield.set_agent_moving(moving)

    def flash_locked_hint(self, message: str = "Input Locked  •  Click STOP") -> None:
        """Briefly pulse the Dynamic Island and STOP button when the user tries to click/type while locked."""
        now = time.perf_counter()
        with self._lock:
            self._locked_hint_text = message[:36]
            self._locked_hint_until = now + 1.25
            self._border_pulse_at = now

    def _handle_user_stop(self, reason: str) -> None:
        """Immediate user STOP handler: release input lock, restore cursor, stop overlay, and notify runtime."""
        self._input_shield.stop()
        self._cursor_hider.restore()
        with self._lock:
            self._pinned = False
            self._active_ops = 0
            self._active_until = 0.0
        self._stop.set()
        cb = self._on_stop_requested
        if cb is not None:
            try:
                cb(reason)
            except Exception:
                pass

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and self._started_ok

    @property
    def theme(self) -> VisualFXTheme:
        return self._theme

    @property
    def is_pinned(self) -> bool:
        with self._lock:
            return self._pinned

    def set_theme(self, theme: VisualFXTheme) -> None:
        with self._lock:
            self._theme = theme

    def set_last_latency_ms(self, latency_ms: float) -> None:
        with self._lock:
            self._last_latency_ms = max(0.0, float(latency_ms))

    def pulse_border(self) -> None:
        with self._lock:
            self._border_pulse_at = time.perf_counter()

    def begin_activity(self, label: str = "Active", *, hold_s: float | None = None) -> bool:
        """Lazily activate VisualFX when an AI tool starts executing and keep it alive during activity."""
        now = time.perf_counter()
        ttl = self._idle_timeout_s if hold_s is None else max(0.2, float(hold_s))
        cleaned = label.strip()[:36]
        with self._lock:
            self._active_ops += 1
            self._active_until = max(self._active_until, now + ttl)
            self._border_pulse_at = now
            self._status_text = cleaned or "Active"
            if cleaned and cleaned.lower() != "active":
                self._action_badge = cleaned
                self._action_badge_until = now + 0.95
        if not self.is_running:
            return self.start(timeout_s=0.6, pinned=False)
        return True

    def end_activity(self, *, hold_s: float | None = None) -> None:
        """Mark an AI tool execution complete; overlay smoothly fades out after the idle cooldown."""
        now = time.perf_counter()
        ttl = self._idle_timeout_s if hold_s is None else max(0.1, float(hold_s))
        with self._lock:
            self._active_ops = max(0, self._active_ops - 1)
            self._active_until = max(self._active_until, now + ttl)

    def set_action_label(self, label: str, *, badge_ttl_s: float = 0.9) -> None:
        cleaned = label.strip()[:36]
        now = time.perf_counter()
        with self._lock:
            self._status_text = cleaned or "Active"
            self._border_pulse_at = now
            if cleaned and cleaned.lower() != "active":
                self._action_badge = cleaned
                self._action_badge_until = now + badge_ttl_s

    def trigger_keycap_toast(self, keys_label: str, *, ttl_s: float = 0.95) -> None:
        """Display a crisp frosted-glass keycap badge beside the cursor (e.g. 'CTRL + T')."""
        cleaned = keys_label.strip().upper()[:24]
        if not cleaned:
            return
        now = time.perf_counter()
        with self._lock:
            self._keycap_toast = cleaned
            self._keycap_toast_until = now + ttl_s
            self._border_pulse_at = now

    def highlight_target(self, rect: Rect | None, *, label: str | None = None, duration_s: float = 0.72) -> None:
        """Lock glowing Arctic-cyan corner targeting brackets onto an element's physical bounds."""
        if rect is None or rect.is_empty():
            return
        now = time.perf_counter()
        with self._lock:
            self._target_highlight = _TargetHighlight(
                rect=rect,
                started_at=now,
                duration_s=max(0.2, float(duration_s)),
                label=label,
            )
            self._border_pulse_at = now

    def record_cursor_point(self, x: int, y: int) -> None:
        now = time.perf_counter()
        with self._lock:
            self._trail.append((int(x), int(y), now))

    def trigger_click_ripple(self, x: int, y: int, button: str = "left") -> None:
        now = time.perf_counter()
        with self._lock:
            self._ripples.append(_ClickRipple(x=int(x), y=int(y), started_at=now, button=button))
            self._trail.append((int(x), int(y), now))
            self._action_badge = "CLICK" if button == "left" else f"{button.upper()} CLICK"
            self._action_badge_until = now + 0.75
            self._border_pulse_at = now

    def trigger_scroll_pulse(self, x: int, y: int, direction: str = "down") -> None:
        now = time.perf_counter()
        with self._lock:
            self._scroll_pulse = _ScrollPulse(x=int(x), y=int(y), direction=direction, started_at=now)
            self._action_badge = f"SCROLL {direction.upper()}"
            self._action_badge_until = now + 0.65
            self._border_pulse_at = now

    def start(self, timeout_s: float = 2.0, *, pinned: bool = True) -> bool:
        with self._lock:
            if pinned:
                self._pinned = True
        if self.is_running:
            return True
        if self._skip_headless and get_current_desktop_name().lower() != "default":
            return False
        ensure_dpi_awareness()
        self._stop.clear()
        self._ready.clear()
        self._started_ok = False
        self._thread = threading.Thread(
            target=self._run_loop, name="ghosthand-visualfx", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=timeout_s)
        return self._started_ok

    def stop(self) -> None:
        with self._lock:
            self._pinned = False
            self._active_ops = 0
            self._active_until = 0.0
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._input_shield.stop()
        self._cursor_hider.restore()
        self._thread = None
        self._started_ok = False

    def _active_monitor_info(self) -> tuple[Rect, float]:
        mon = get_primary_monitor()
        if mon is not None and not mon.bounds.is_empty():
            raw_scale = float(mon.scale_factor or (mon.dpi_x / 96.0) or 1.0)
            dpi_scale = max(1.0, min(2.5, raw_scale))
            return mon.bounds, dpi_scale
        return get_virtual_screen_rect(), 1.0

    def _run_loop(self) -> None:
        hinst = int(api.kernel32.GetModuleHandleW(None) or 0)
        class_name = f"GhostHandVisualFX_{threading.get_ident()}"
        pill_hwnd_holder: list[int] = [0]

        def _wndproc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
            # Direct WM_LBUTTONDOWN fallback for clicking STOP when HumanInputShield is off (e.g. CLI demo)
            if msg == api.WM_LBUTTONDOWN and hwnd and hwnd == pill_hwnd_holder[0]:
                pt_click = api.POINT()
                if api.user32.GetCursorPos(ctypes.byref(pt_click)):
                    sr = self._stop_button_screen_rect
                    if sr is not None and (sr.left - 6) <= pt_click.x <= (sr.right + 6) and (sr.top - 6) <= pt_click.y <= (sr.bottom + 6):
                        threading.Thread(
                            target=self._handle_user_stop,
                            args=("Stopped by user via GhostHand HUD STOP button",),
                            daemon=True,
                        ).start()
                        return 0
            return int(api.user32.DefWindowProcW(hwnd, msg, wparam, lparam))

        wndproc_cb = api.WNDPROC(_wndproc)
        self._wndproc_ref = wndproc_cb

        wc = api.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(api.WNDCLASSEXW)
        wc.lpfnWndProc = wndproc_cb
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        atom = api.user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            self._ready.set()
            return

        bounds, dpi_scale = self._active_monitor_info()
        surfaces: list[_LayeredSurface] = []
        top_surf: _LayeredSurface | None = None
        bottom_surf: _LayeredSurface | None = None
        left_surf: _LayeredSurface | None = None
        right_surf: _LayeredSurface | None = None
        target_surf: _LayeredSurface | None = None
        pill_surf: _LayeredSurface | None = None
        cursor_surf: _LayeredSurface | None = None

        try:
            if self._show_border_aura:
                # Identical thickness on all 4 strips enables exact 45-degree anti-aliased mitred corners
                edge_t = round(36 * dpi_scale)
                top_surf = _LayeredSurface(class_name, hinst, bounds.left, bounds.top, bounds.width, edge_t)
                bottom_surf = _LayeredSurface(
                    class_name, hinst, bounds.left, bounds.bottom - edge_t, bounds.width, edge_t
                )
                left_surf = _LayeredSurface(class_name, hinst, bounds.left, bounds.top, edge_t, bounds.height)
                right_surf = _LayeredSurface(
                    class_name, hinst, bounds.right - edge_t, bounds.top, edge_t, bounds.height
                )
                surfaces.extend([top_surf, bottom_surf, left_surf, right_surf])

            if self._show_target_box:
                target_surf = _LayeredSurface(class_name, hinst, bounds.left, bounds.top, 64, 64)
                target_surf.set_visible(False)
                surfaces.append(target_surf)

            # Dedicated luxury Dynamic Island top-center control bar with STOP button
            if self._show_status_pill:
                pill_surf = _LayeredSurface(
                    class_name,
                    hinst,
                    bounds.left + bounds.width // 2 - round(220 * dpi_scale),
                    bounds.top + round(6 * dpi_scale),
                    round(440 * dpi_scale),
                    round(72 * dpi_scale),
                    click_through=self._lock_human_input,
                )
                pill_hwnd_holder[0] = pill_surf.hwnd
                surfaces.append(pill_surf)

            # Cursor surface created LAST so our Obsidian-Cyan cursor always renders ON TOP of Dynamic Island & borders!
            cursor_size = round(320 * max(1.0, dpi_scale * 0.88))
            if self._show_cursor_aura or self._show_click_ripples:
                pt = api.POINT()
                api.user32.GetCursorPos(ctypes.byref(pt))
                cursor_surf = _LayeredSurface(
                    class_name,
                    hinst,
                    int(pt.x) - cursor_size // 2,
                    int(pt.y) - cursor_size // 2,
                    cursor_size,
                    cursor_size,
                )
                surfaces.append(cursor_surf)

            self._started_ok = any(s.is_valid for s in surfaces)
            self._ready.set()
            if not self._started_ok:
                return

            # Engage single-cursor mode (hide OS pointer) & human input lock shield while active
            if self._hide_system_cursor and self._show_cursor_aura:
                self._cursor_hider.hide()
            if self._lock_human_input:
                self._input_shield.start()

            brand_font = _load_ui_font(round(12.5 * dpi_scale), weight="semibold")
            status_font = _load_ui_font(round(12.0 * dpi_scale), weight="regular")
            meta_font = _load_ui_font(round(10.8 * dpi_scale), weight="regular")
            badge_font = _load_ui_font(round(11.5 * dpi_scale), weight="semibold")
            target_font = _load_ui_font(round(10.0 * dpi_scale), weight="semibold")
            frame_dt = 1.0 / max(60, self._fps)
            t0 = time.perf_counter()
            fade_alpha = 0.0
            msg = api.MSG()
            pt_cur = api.POINT()
            last_cx, last_cy = -99999, -99999
            ensure_fine_timer()
            shared: dict[str, object] = {
                "master_alpha": 1, "is_fading": True, "phase": 0.0, "palette": get_fx_palette(self._theme),
                "status_text": "Active", "latency_ms": None, "locked_flash": 0.0, "pulse_boost": 0.0,
                "cx": bounds.center_x, "cy": bounds.center_y,
            }
            decor_stop = threading.Event()

            def _decor_worker() -> None:
                """Render heavy decor (liquid aurora borders + Dynamic Island) off the cursor thread, cached & staggered."""
                strips: list[tuple[str, _LayeredSurface | None]] = [
                    ("top", top_surf), ("left", left_surf), ("bottom", bottom_surf), ("right", right_surf),
                ]
                strip_img: dict[str, Image.Image] = {}
                strip_t: dict[str, float] = {}
                strip_alpha: dict[str, int] = {}
                rr = 0
                pill_img_c: Image.Image | None = None
                pill_sig_c: tuple[str, bool, int, int] | None = None
                pill_alpha_c = -1
                pill_t = 0.0
                while not decor_stop.is_set():
                    tick = time.perf_counter()
                    try:
                        s = dict(shared)
                        ma = int(s["master_alpha"])  # type: ignore[call-overload]
                        pal = s["palette"]
                        ph = float(s["phase"])  # type: ignore[arg-type]
                        cxx, cyy = int(s["cx"]), int(s["cy"])  # type: ignore[call-overload]
                        # --- Dynamic Island: re-render only on state change or slow pulse tick (<=8 FPS), re-present on fades ---
                        if pill_surf is not None and pill_surf.is_valid:
                            sr_prev = self._stop_button_screen_rect
                            hovered = self._input_shield.is_stop_hovered or (
                                sr_prev is not None
                                and (sr_prev.left - 6) <= cxx <= (sr_prev.right + 6)
                                and (sr_prev.top - 6) <= cyy <= (sr_prev.bottom + 6)
                            )
                            lat = s["latency_ms"]
                            lf = float(s["locked_flash"])  # type: ignore[arg-type]
                            sig = (str(s["status_text"]), hovered, round(float(lat or 0.0)), round(lf * 10))  # type: ignore[arg-type]
                            if pill_img_c is None or sig != pill_sig_c or (tick - pill_t) >= 0.125:
                                pill_t = tick
                                pill_sig_c = sig
                                pill_img_c, stop_local = render_dynamic_island_hud(
                                    status_text=str(s["status_text"]),
                                    phase=ph,
                                    palette=pal,  # type: ignore[arg-type]
                                    dpi_scale=dpi_scale,
                                    latency_ms=lat,  # type: ignore[arg-type]
                                    stop_hovered=hovered,
                                    locked_flash=lf,
                                    input_locked=self._lock_human_input and self._input_shield.is_running,
                                    font_brand=brand_font,
                                    font_status=status_font,
                                    font_meta=meta_font,
                                )
                                pill_alpha_c = -1
                                px0 = bounds.left + (bounds.width - pill_img_c.width) // 2
                                py0 = bounds.top + round(2 * dpi_scale)
                                stop_screen = Rect(
                                    left=px0 + stop_local.left, top=py0 + stop_local.top,
                                    right=px0 + stop_local.right, bottom=py0 + stop_local.bottom,
                                )
                                self._stop_button_screen_rect = stop_screen
                                self._input_shield.set_stop_rect(stop_screen)
                            if pill_img_c is not None and pill_alpha_c != ma:
                                pill_alpha_c = ma
                                pill_surf.present(
                                    pill_img_c,
                                    x=bounds.left + (bounds.width - pill_img_c.width) // 2,
                                    y=bounds.top + round(2 * dpi_scale),
                                    master_alpha=ma,
                                )
                        # --- Borders: one strip rendered per tick (staggered ~20 FPS/strip), cached re-present on fades ---
                        if self._show_border_aura:
                            name, surf = strips[rr % 4]
                            rr += 1
                            if surf is not None and surf.is_valid:
                                if name not in strip_img or (tick - strip_t.get(name, 0.0)) >= 0.055:
                                    strip_t[name] = tick
                                    strip_img[name] = render_frost_border_strip(
                                        name,  # type: ignore[arg-type]
                                        surf.width, surf.height,
                                        phase=ph, palette=pal,  # type: ignore[arg-type]
                                        dpi_scale=dpi_scale,
                                        intensity=self._border_intensity,
                                        pulse_boost=float(s["pulse_boost"]),  # type: ignore[arg-type]
                                    )
                                    strip_alpha[name] = -1
                                if strip_alpha.get(name) != ma:
                                    strip_alpha[name] = ma
                                    surf.present(strip_img[name], master_alpha=ma)
                            # Fade steps: keep the other strips' alpha in sync
                            if bool(s["is_fading"]):
                                for n2, s2 in strips:
                                    if s2 is not None and s2.is_valid and n2 in strip_img and strip_alpha.get(n2) != ma:
                                        strip_alpha[n2] = ma
                                        s2.present(strip_img[n2], master_alpha=ma)
                    except Exception:
                        pass
                    sleep_until(tick + 0.0135)

            decor_thread = threading.Thread(target=_decor_worker, name="ghosthand-fx-decor", daemon=True)
            decor_thread.start()
            next_frame_t = time.perf_counter()
            last_loop_t = next_frame_t

            while not self._stop.is_set():
                while api.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, api.PM_REMOVE):
                    api.user32.TranslateMessage(ctypes.byref(msg))
                    api.user32.DispatchMessageW(ctypes.byref(msg))

                now = time.perf_counter()
                phase = now - t0

                with self._lock:
                    palette = get_fx_palette(self._theme)
                    locked_active = now <= self._locked_hint_until and bool(self._locked_hint_text)
                    locked_flash = max(0.0, min(1.0, (self._locked_hint_until - now) / 1.25)) if locked_active else 0.0
                    status_text = (self._locked_hint_text if locked_active else self._status_text) or "Active"
                    latency_ms = self._last_latency_ms
                    badge = self._action_badge if now <= self._action_badge_until else None
                    keycap = self._keycap_toast if now <= self._keycap_toast_until else None
                    trail_snapshot = list(self._trail)
                    ripples_snapshot = list(self._ripples)
                    scroll_snap = self._scroll_pulse
                    target_snap = self._target_highlight
                    pulse_age = now - self._border_pulse_at
                    pulse_boost = max(0.0, 1.0 - pulse_age / 0.45) if 0.0 <= pulse_age <= 0.45 else 0.0
                    want_visible = self._pinned or self._active_ops > 0 or now <= self._active_until

                # Smooth crystallize fade-in (200ms) and graceful fade-out (450ms) using real elapsed time
                dt_real = max(0.001, min(0.1, now - last_loop_t))
                last_loop_t = now
                prev_fade = fade_alpha
                if want_visible:
                    fade_alpha = min(1.0, fade_alpha + dt_real / 0.20)
                else:
                    fade_alpha = max(0.0, fade_alpha - dt_real / 0.45)
                    if fade_alpha <= 0.001:
                        break
                master_alpha = max(1, min(255, round(fade_alpha * 255)))
                is_fading = abs(fade_alpha - prev_fade) > 0.001

                if api.user32.GetCursorPos(ctypes.byref(pt_cur)):
                    cx, cy = int(pt_cur.x), int(pt_cur.y)
                else:
                    cx, cy = bounds.center_x, bounds.center_y

                # 2. Update cursor aura + comet trail + click ripples + keycap toast at full 60 FPS
                if cursor_surf is not None and cursor_surf.is_valid:
                    if abs(cx - last_cx) + abs(cy - last_cy) >= 2:
                        with self._lock:
                            self._trail.append((cx, cy, now))
                            trail_snapshot = list(self._trail)
                        last_cx, last_cy = cx, cy
                    cur_img = render_cursor_fx_surface(
                        size=cursor_size,
                        cursor_x=cx,
                        cursor_y=cy,
                        trail_points=trail_snapshot,
                        ripples=ripples_snapshot,
                        scroll_pulse=scroll_snap,
                        action_badge=badge,
                        keycap_toast=keycap,
                        now=now,
                        phase=phase,
                        palette=palette,
                        dpi_scale=dpi_scale,
                        show_cursor_aura=self._show_cursor_aura,
                        show_click_ripples=self._show_click_ripples,
                        font=badge_font,
                    )
                    cursor_surf.present(
                        cur_img,
                        x=cx - cursor_size // 2,
                        y=cy - cursor_size // 2,
                        master_alpha=master_alpha,
                    )

                # 3. Update glowing Target Lock-On box around clicked/focused/shortcutted element
                if target_surf is not None:
                    if target_snap is not None:
                        t_age = now - target_snap.started_at
                        if 0.0 <= t_age <= target_snap.duration_s:
                            pad = round(12 * dpi_scale)
                            r = target_snap.rect
                            bx = max(bounds.left, r.left - pad)
                            by = max(bounds.top, r.top - pad)
                            bw = min(bounds.width, max(32, r.width + pad * 2))
                            bh = min(bounds.height, max(32, r.height + pad * 2))
                            if bw < bounds.width * 0.85 or bh < bounds.height * 0.85:
                                t_img = render_target_lockon_surface(
                                    bw,
                                    bh,
                                    progress=t_age / target_snap.duration_s,
                                    palette=palette,
                                    dpi_scale=dpi_scale,
                                    label=target_snap.label,
                                    font=target_font,
                                )
                                target_surf.present(t_img, x=bx, y=by, master_alpha=master_alpha)
                            else:
                                target_surf.set_visible(False)
                        else:
                            target_surf.set_visible(False)
                    else:
                        target_surf.set_visible(False)

                # 4. Borders + Dynamic Island are rendered off-thread (decor worker) so the cursor loop never stalls
                shared.update(
                    master_alpha=master_alpha, is_fading=is_fading, phase=phase, palette=palette,
                    status_text=status_text, latency_ms=latency_ms, locked_flash=locked_flash,
                    pulse_boost=pulse_boost, cx=cx, cy=cy,
                )

                next_frame_t += frame_dt
                if next_frame_t < time.perf_counter() - frame_dt:
                    next_frame_t = time.perf_counter()  # fell behind: resync instead of bursting
                sleep_until(next_frame_t)
        finally:
            # Always release human input shield & restore native OS cursors first!
            try:
                decor_stop.set()
                decor_thread.join(timeout=0.5)
            except NameError:
                pass
            self._input_shield.stop()
            self._cursor_hider.restore()
            self._stop_button_screen_rect = None
            self._started_ok = False
            for surf in surfaces:
                surf.destroy()
            api.user32.UnregisterClassW(class_name, hinst)
            self._wndproc_ref = None
