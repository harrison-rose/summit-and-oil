"""Code-drawn pine frames (black, white, oak) with mitred corners and depth shadows.

The painting is pasted into the opening unchanged. The only change to its pixels is an
optional soft inner shadow along the top and left edge, cast by the moulding.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

FRAME_COLOURS = {
    "black": (30, 30, 31),
    "white": (239, 237, 232),
    "oak": (196, 158, 110),
}
MOUNT_COLOUR = (246, 244, 238)
# light from the upper left: how bright each side of the moulding looks
SIDE_LIGHT = {"top": 1.07, "left": 1.03, "right": 0.93, "bottom": 0.88}


def _grain(length: int, width: int, rng: np.random.Generator) -> np.ndarray:
    """Oak-like grain: streaks along the length. Returns values around 1.0, shape (width, length)."""
    out = np.ones((width, length), dtype=np.float32)
    for cells, strength in ((max(length // 40, 2), 0.10), (max(length // 6, 2), 0.05)):
        noise = rng.normal(0, 1, (max(width // 2, 2), cells)).astype(np.float32)
        img = Image.fromarray(noise, mode="F").resize((length, width), Image.BICUBIC)
        out += strength * np.asarray(img)
    # fine pores
    out += 0.025 * rng.normal(0, 1, (width, length)).astype(np.float32)
    return out


def _side_texture(colour: str, length: int, width: int, rng: np.random.Generator) -> np.ndarray:
    """RGB float texture for one side, long axis horizontal, shape (width, length, 3)."""
    base = np.array(FRAME_COLOURS[colour], dtype=np.float32)
    if colour == "oak":
        mod = _grain(length, width, rng)[..., None]
        tex = base * mod
    else:
        noise = rng.normal(0, 1.2 if colour == "black" else 1.6, (width, length, 1)).astype(np.float32)
        tex = base + noise
    # flat moulding with softly rounded edges: a touch darker at the outer and inner edge
    t = np.linspace(0, 1, width, dtype=np.float32)
    profile = 1 - 0.10 * np.exp(-t / 0.08) - 0.06 * np.exp(-(1 - t) / 0.06)
    return tex * profile[:, None, None]


def make_frame(painting: Image.Image, colour: str, moulding_px: int, mount_px: int = 0,
               seed: int = 0, inner_shadow: bool = True) -> Image.Image:
    """Return an RGBA image: the painting with a mitred frame around it."""
    if colour not in FRAME_COLOURS:
        raise ValueError(f"unknown frame colour {colour!r}")
    m = max(int(round(moulding_px)), 2)
    pw, ph = painting.size
    ow, oh = pw + 2 * mount_px, ph + 2 * mount_px   # opening
    W, H = ow + 2 * m, oh + 2 * m
    rng = np.random.default_rng(seed)

    canvas = np.zeros((H, W, 3), dtype=np.float32)
    # top/bottom textures are horizontal; left/right are made horizontal then rotated
    top = _side_texture(colour, W, m, rng)                       # outer edge at row 0
    bottom = _side_texture(colour, W, m, rng)[::-1]              # outer edge at last row
    left = np.transpose(_side_texture(colour, H, m, rng), (1, 0, 2))            # outer edge at col 0
    right = np.transpose(_side_texture(colour, H, m, rng), (1, 0, 2))[:, ::-1]  # outer edge at last col

    def mask(poly):
        im = Image.new("L", (W, H), 0)
        ImageDraw.Draw(im).polygon(poly, fill=255)
        return np.asarray(im, dtype=np.float32)[..., None] / 255

    sides = {
        "top": (np.pad(top, ((0, H - m), (0, 0), (0, 0))), [(0, 0), (W, 0), (W - m, m), (m, m)]),
        "bottom": (np.pad(bottom, ((H - m, 0), (0, 0), (0, 0))), [(0, H), (W, H), (W - m, H - m), (m, H - m)]),
        "left": (np.pad(left, ((0, 0), (0, W - m), (0, 0))), [(0, 0), (m, m), (m, H - m), (0, H)]),
        "right": (np.pad(right, ((0, 0), (W - m, 0), (0, 0))), [(W, 0), (W - m, m), (W - m, H - m), (W, H)]),
    }
    for name, (tex, poly) in sides.items():
        canvas += tex * SIDE_LIGHT[name] * mask(poly)

    frame = Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), "RGB")
    draw = ImageDraw.Draw(frame)
    seam = tuple(int(c * 0.75) for c in FRAME_COLOURS[colour])
    for a, b in (((0, 0), (m, m)), ((W, 0), (W - m, m)), ((0, H), (m, H - m)), ((W, H), (W - m, H - m))):
        draw.line([a, b], fill=seam, width=1)

    if mount_px:
        frame.paste(Image.new("RGB", (ow, oh), MOUNT_COLOUR), (m, m))
    frame.paste(painting.convert("RGB"), (m + mount_px, m + mount_px))

    if inner_shadow:
        # soft shadow cast by the moulding onto the print, top and left edges only
        depth = max(m // 3, 2)
        sh = Image.new("L", (W, H), 0)
        ImageDraw.Draw(sh).rectangle([0, 0, W, m + depth // 2], fill=255)
        ImageDraw.Draw(sh).rectangle([0, 0, m + depth // 2, H], fill=255)
        sh = sh.filter(ImageFilter.GaussianBlur(depth))
        opening = Image.new("L", (W, H), 0)
        ImageDraw.Draw(opening).rectangle([m, m, m + ow - 1, m + oh - 1], fill=255)
        sh = ImageChops.multiply(sh, opening).point(lambda v: int(v * 0.35))
        dark = Image.new("RGB", (W, H), (0, 0, 0))
        frame = Image.composite(dark, frame, sh)

    out = frame.convert("RGBA")
    return out


def place_on_wall(wall: Image.Image, framed: Image.Image, xy: tuple[int, int], depth_px: float,
                  light: tuple[float, float] = (0.35, 0.55), opacity: float = 0.45) -> Image.Image:
    """Composite a framed RGBA image onto an RGB wall with a soft depth shadow.

    The shadow darkens the wall by multiplying, so it keeps the wall's colour and texture.
    """
    wall = wall.convert("RGB").copy()
    x, y = xy
    W, H = framed.size
    blur = max(depth_px * 0.7, 1)
    pad = int(blur * 3 + depth_px)
    alpha = Image.new("L", (W + 2 * pad, H + 2 * pad), 0)
    alpha.paste(framed.getchannel("A"), (pad, pad))
    alpha = alpha.filter(ImageFilter.GaussianBlur(blur))
    sx = x - pad + int(round(depth_px * light[0]))
    sy = y - pad + int(round(depth_px * light[1]))
    shadow = Image.new("L", wall.size, 0)
    shadow.paste(alpha, (sx, sy))
    darken = shadow.point(lambda v: 255 - int(v * opacity))
    wall = ImageChops.multiply(wall, Image.merge("RGB", (darken, darken, darken)))
    wall.paste(framed, (x, y), framed)
    return wall
