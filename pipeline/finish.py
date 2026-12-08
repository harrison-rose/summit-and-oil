"""The finish step: after upscaling, before print files and listing images.

1. Levels: black and white points set so only about clip_low % / clip_high % of pixels clip (in any
   channel), removing grey haze. Applied equally to R, G and B, so the hues don't shift.
2. Clarity: a gentle large-radius unsharp mask (midtone punch).
3. Sharpening: a small-radius unsharp mask with a threshold, so flat areas and edges don't halo.
4. A slight saturation lift, for matte paper, held back where a channel would clip.

Settings: config.toml [finish]. The plain upscale stays as source/upscaled-4x.png; the result is
source/finished-4x.png, and print files and listing images use it (see master_image).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .brand import label_font

FINISHED = "finished-4x.png"
UPSCALED = "upscaled-4x.png"


def master_image(source_dir: Path) -> Path:
    """The image print files and listing images are made from: finished if there is one."""
    finished = source_dir / FINISHED
    return finished if finished.exists() else source_dir / UPSCALED


def levels_points(img: Image.Image, clip_low: float, clip_high: float) -> tuple[int, int]:
    """Black and white points (0-255) so that only about clip_low % of pixels lose a channel to pure black
    and clip_high % to pure white. Measured on each pixel's darkest and brightest channel, not its
    brightness: in warm highlights (sunlit snow, a golden sky) red is far brighter than the average,
    and a white point from brightness alone clipped red in ~8% of 001's pixels, flattening the snow to cream."""
    small = img.convert("RGB")
    small.thumbnail((2048, 2048))
    px = np.asarray(small)
    lo = np.percentile(px.min(axis=2), clip_low)
    hi = np.percentile(px.max(axis=2), 100 - clip_high)
    lo, hi = int(round(lo)), int(round(hi))
    if hi - lo < 32:                       # a very flat image: leave it alone rather than blow it up
        return 0, 255
    return lo, hi


def finish(img: Image.Image, fc: dict) -> tuple[Image.Image, dict]:
    """The finished image, and what was done (for the comparison and notes)."""
    img = img.convert("RGB")
    lo, hi = levels_points(img, fc["clip_low_pct"], fc["clip_high_pct"])
    lut = [min(255, max(0, round((v - lo) * 255 / (hi - lo)))) for v in range(256)]
    out = img.point(lut * 3)
    if fc["clarity_amount"] > 0:
        out = out.filter(ImageFilter.UnsharpMask(radius=fc["clarity_radius"], percent=fc["clarity_amount"], threshold=0))
    if fc["sharpen_amount"] > 0:
        out = out.filter(ImageFilter.UnsharpMask(radius=fc["sharpen_radius"], percent=fc["sharpen_amount"],
                                                 threshold=fc["sharpen_threshold"]))
    if fc["saturation"] != 1:
        out = safe_saturation(out, fc["saturation"])
    return out, {"black_point": lo, "white_point": hi}


def safe_saturation(img: Image.Image, amount: float, rows: int = 512) -> Image.Image:
    """More colour without clipping: each pixel moves away from its grey by up to `amount`, but only as
    far as it can before a channel would pass 0 or 255. (A plain colour boost pushed the weakest channel
    of saturated dark greens below 0 and doubled 001's crushed blacks.) Done in strips to save memory."""
    src = np.asarray(img, dtype=np.float32)
    out = np.empty(src.shape, dtype=np.uint8)
    for y in range(0, src.shape[0], rows):
        px = src[y:y + rows]
        grey = (px @ np.array([0.299, 0.587, 0.114], dtype=np.float32))[..., None]
        diff = px - grey
        with np.errstate(divide="ignore", invalid="ignore"):
            room = np.where(diff > 0, (255 - grey) / diff, np.where(diff < 0, -grey / diff, np.inf))
        k = np.clip(room.min(axis=2, keepdims=True), 1.0, amount) if amount > 1 else amount
        out[y:y + rows] = np.clip(np.rint(grey + diff * k), 0, 255)
    return Image.fromarray(out, "RGB")


def compare_image(before: Image.Image, after: Image.Image, out: Path, info: dict, fc: dict) -> Path:
    """Before / after side by side, whole painting on top and a 1:1 detail below."""
    pad, label_h, tw = 24, 64, 1200
    th = round(tw * before.height / before.width)
    # 1:1 detail: a 1200 x 700 window around the busiest part of the middle third
    cw, ch = min(1200, before.width), min(700, before.height)
    gray = np.asarray(before.convert("L").resize((before.width // 8, before.height // 8)), dtype=np.float32)
    gy, gx = np.gradient(gray)
    energy = np.hypot(gx, gy)
    h8, w8 = energy.shape
    best, cx, cy = -1.0, (before.width - cw) // 2, (before.height - ch) // 2
    for y in range(h8 // 3, 2 * h8 // 3, 4):
        for x in range(0, w8 - cw // 8, 8):
            e = float(energy[y:y + ch // 8, x:x + cw // 8].mean())
            if e > best:
                best, cx, cy = e, x * 8, min(y * 8, before.height - ch)
    W = pad + 2 * (tw + pad)
    H = label_h + th + pad + label_h + ch + pad + 44     # last 44 px: the settings line
    sheet = Image.new("RGB", (W, H), "#F5F1E8")
    d = ImageDraw.Draw(sheet)
    font, small = label_font(30, 600), label_font(22, 400)
    for k, (name, im) in enumerate((("Before", before), ("After (finished)", after))):
        x = pad + k * (tw + pad)
        d.text((x, 16), name, fill="#1F2A2E", font=font)
        sheet.paste(im.resize((tw, th), Image.LANCZOS), (x, label_h))
        d.text((x, label_h + th + pad + 16), f"{name}: 1:1 detail", fill="#1F2A2E", font=small)
        crop = im.crop((cx, cy, cx + cw, cy + ch))
        sheet.paste(crop, (x + (tw - cw) // 2, label_h + th + pad + label_h))
    d.text((pad, H - 36),
           f"levels {info['black_point']}-{info['white_point']} · clarity r{fc['clarity_radius']} {fc['clarity_amount']}% · "
           f"sharpen r{fc['sharpen_radius']} {fc['sharpen_amount']}% · saturation x{fc['saturation']}",
           fill="#6B7275", font=small)
    sheet.save(out, quality=90)
    return out


def finish_design(source_dir: Path, design_dir: Path, fc: dict) -> dict:
    """Finish source/upscaled-4x.png into source/finished-4x.png and write finish-compare.jpg."""
    with Image.open(source_dir / UPSCALED) as im:
        before = im.convert("RGB")
    after, info = finish(before, fc)
    after.save(source_dir / FINISHED)
    compare_image(before, after, design_dir / "finish-compare.jpg", info, fc)
    return info
