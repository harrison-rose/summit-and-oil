"""Brand: colours, fonts (with weights and letter-spacing) and the logo."""
from __future__ import annotations

from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from . import ROOT, load_config


def hex_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def colours(cfg: dict | None = None) -> dict[str, tuple[int, int, int]]:
    b = (cfg or load_config())["brand"]
    return {k: hex_rgb(b[k]) for k in ("cream", "slate", "grey", "ochre")}


@lru_cache(maxsize=64)
def _font(path: str, size: int, weight: int, opsz: int | None) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(path, size)
    try:
        axes = font.get_variation_axes()
        values = []
        for axis in axes:
            name = axis.get("name", b"")
            name = name.decode() if isinstance(name, bytes) else str(name)
            if name.lower().startswith("weight") or name.lower() == "wght":
                values.append(max(axis["minimum"], min(axis["maximum"], weight)))
            elif "optical" in name.lower() or name.lower() == "opsz":
                values.append(max(axis["minimum"], min(axis["maximum"], opsz or size)))
            else:
                values.append(axis["default"])
        font.set_variation_by_axes(values)
    except (OSError, AttributeError):
        pass  # not a variable font
    return font


def heading_font(size: int, weight: int = 500, cfg: dict | None = None) -> ImageFont.FreeTypeFont:
    return _font(str(ROOT / (cfg or load_config())["brand"]["heading_font"]), size, weight, None)


def label_font(size: int, weight: int = 400, cfg: dict | None = None) -> ImageFont.FreeTypeFont:
    return _font(str(ROOT / (cfg or load_config())["brand"]["label_font"]), size, weight, min(size, 32))


def text_width(text: str, font: ImageFont.FreeTypeFont, tracking: float = 0) -> float:
    """Width with extra letter-spacing (tracking, in pixels between letters)."""
    if not text:
        return 0
    return sum(font.getlength(c) for c in text) + tracking * (len(text) - 1)


def draw_text(draw: ImageDraw.ImageDraw, xy: tuple[float, float], text: str, font, fill,
              tracking: float = 0, anchor: str = "l") -> None:
    """Draw text with letter-spacing. anchor: 'l' left, 'm' centred, 'r' right (x); y is the top."""
    x, y = xy
    w = text_width(text, font, tracking)
    x = {"l": x, "m": x - w / 2, "r": x - w}[anchor]
    if not tracking:
        draw.text((x, y), text, font=font, fill=fill)
        return
    for c in text:
        draw.text((x, y), c, font=font, fill=fill)
        x += font.getlength(c) + tracking


def logo(width: int, cfg: dict | None = None, with_name: bool = True) -> Image.Image:
    """Single-line mountain ridge with an ochre sun, optionally with SUMMIT & OIL below. RGBA."""
    c = colours(cfg)
    scale = 4                                   # draw large, then shrink for smooth lines
    W = width * scale
    mark_h = int(W * 0.42)
    name_h = int(W * 0.22) if with_name else 0
    img = Image.new("RGBA", (W, mark_h + name_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    line = max(int(W * 0.022), 2)
    base = mark_h - line
    ridge = [(0.00, 1.00), (0.18, 0.55), (0.30, 0.72), (0.50, 0.08), (0.62, 0.40),
             (0.72, 0.28), (1.00, 1.00)]
    pts = [(x * W, line + y * (base - line)) for x, y in ridge]
    sun_r = W * 0.085
    sun_c = (W * 0.80, mark_h * 0.22)
    d.ellipse([sun_c[0] - sun_r, sun_c[1] - sun_r, sun_c[0] + sun_r, sun_c[1] + sun_r], fill=c["ochre"])
    d.line(pts, fill=c["slate"], width=line, joint="curve")
    if with_name:
        size = int(name_h * 0.62)
        while True:                                  # shrink until the name fits the mark's width
            font = heading_font(size, 500, cfg)
            tracking = size * 0.2
            if text_width("SUMMIT & OIL", font, tracking) <= W * 0.98 or size < 8:
                break
            size = int(size * 0.94)
        draw_text(d, (W / 2, mark_h + name_h * 0.18), "SUMMIT & OIL", font, c["slate"],
                  tracking=tracking, anchor="m")
    return img.resize((width, (mark_h + name_h) // scale), Image.LANCZOS)
