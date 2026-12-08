"""Find writing in a painting (fake signatures, letters, numbers) so it can be painted out.

Image models add a painter's signature to many paintings even when told not to, almost always near
the edges. The edges are cut into labelled tiles (bottom strip, top strip, left and right edges),
laid out on one sheet, and Claude (claude -p) says which tiles contain any writing. Coarse, but
reliable: a tile is small enough to repaint without changing the painting.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from PIL import Image, ImageDraw

from .brand import label_font

CHECK_PROMPT = """Read the image file {sheet}. It shows numbered tiles cut from the edges of an oil painting
(each tile's number is in a red box at its top left; the red box itself is not part of the painting).

Which tiles contain any writing: a signature, initials, letters, numbers, a date, a monogram or a
scribbled name, however small, faint or stylised? Brushstrokes, grass, rocks, branches and snow are
not writing. When a mark looks like handwriting rather than part of the scene, count it.

Answer with JSON only, like {{"tiles": [3, 7]}}, or {{"tiles": []}} if there is no writing."""


def edge_tiles(w: int, h: int, frac: float = 0.16, cols: int = 6) -> list[tuple[int, int, int, int]]:
    """Boxes along the edges: a bottom strip and a top strip of `cols` tiles, and the left and right
    edges between them in 2 tiles each."""
    bh = round(h * frac)
    tw = w / cols
    boxes = [(round(i * tw), h - bh, round((i + 1) * tw), h) for i in range(cols)]          # bottom
    boxes += [(round(i * tw), 0, round((i + 1) * tw), bh) for i in range(cols)]             # top
    sw = round(w * frac * 0.8)
    mid = (h - 2 * bh) / 2
    for x0 in (0, w - sw):                                                                    # left, right
        boxes += [(x0, round(bh + k * mid), x0 + sw, round(bh + (k + 1) * mid)) for k in range(2)]
    return boxes


def tile_sheet(img: Image.Image, boxes: list[tuple[int, int, int, int]], out: Path) -> Path:
    """The tiles at full resolution, numbered, two per row."""
    tiles = [img.crop(b) for b in boxes]
    cw = max(t.width for t in tiles)
    ch = max(t.height for t in tiles)
    pad = 14
    rows = (len(tiles) + 1) // 2
    sheet = Image.new("RGB", (2 * cw + 3 * pad, rows * (ch + pad) + pad), "white")
    d = ImageDraw.Draw(sheet)
    font = label_font(26, 700)
    for k, t in enumerate(tiles):
        x, y = pad + (k % 2) * (cw + pad), pad + (k // 2) * (ch + pad)
        sheet.paste(t, (x, y))
        d.rectangle((x, y, x + 46, y + 34), fill="#C0392B")
        d.text((x + 8, y + 2), str(k + 1), fill="white", font=font)
    sheet.save(out, quality=92)
    return out


def find_writing(img: Image.Image, work: Path, cfg: dict) -> list[tuple[int, int, int, int]] | None:
    """Boxes (in image pixels) that contain writing; [] if none; None if the check couldn't run."""
    from .listing_text import ListingTextError, run_claude
    boxes = edge_tiles(*img.size)
    sheet = tile_sheet(img.convert("RGB"), boxes, work / "_text-check.jpg")
    try:
        answer = run_claude(CHECK_PROMPT.format(sheet=sheet), cfg)
    except ListingTextError as e:
        print(f"    text check failed: {e}")
        return None
    finally:
        sheet.unlink(missing_ok=True)
    m = re.search(r"\{.*\}", answer, re.S)
    try:
        nums = json.loads(m.group(0)).get("tiles", []) if m else None
    except json.JSONDecodeError:
        nums = None
    if nums is None:
        print("    text check: could not read Claude's answer")
        return None
    return [boxes[n - 1] for n in nums if isinstance(n, int) and 1 <= n <= len(boxes)]


def mask_image(size: tuple[int, int], boxes: list[tuple[int, int, int, int]], out: Path | None = None) -> Image.Image:
    """White patches (to repaint) on black, a little larger than the tiles."""
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    for x0, y0, x1, y1 in boxes:
        d.rectangle((max(0, x0 - 8), max(0, y0 - 8), min(size[0], x1 + 8), min(size[1], y1 + 8)), fill=255)
    if out:
        m.convert("RGB").save(out)
    return m


def wipe_strokes(img: Image.Image, boxes: list[tuple[int, int, int, int]]) -> Image.Image:
    """Wipe thin pen-like strokes (writing) in the boxes, filling them from the surrounding paint.
    A stroke is a pixel far from the local median colour; strokes are filled with OpenCV inpainting."""
    import cv2
    import numpy as np
    arr = np.asarray(img.convert("RGB")).copy()
    for x0, y0, x1, y1 in boxes:
        tile = arr[y0:y1, x0:x1]
        med = cv2.medianBlur(tile, 21)
        diff = np.abs(tile.astype(np.int16) - med.astype(np.int16)).max(axis=2)
        # On dark, flat paint a signature is faint, so the threshold follows the patch's own contrast.
        threshold = max(6.0, min(28.0, float(np.percentile(diff, 90)) * 2.5))
        strokes = (diff > threshold).astype(np.uint8) * 255
        strokes = cv2.dilate(strokes, np.ones((5, 5), np.uint8))
        arr[y0:y1, x0:x1] = cv2.inpaint(tile, strokes, 7, cv2.INPAINT_TELEA)
    return Image.fromarray(arr)


def paste_feathered(original: Image.Image, repainted: Image.Image, mask: Image.Image, feather: int = 28) -> Image.Image:
    """Repainted patches pasted into the original with a soft edge; everything else stays as it was."""
    from PIL import ImageFilter
    soft = mask.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(feather))
    return Image.composite(repainted.convert("RGB").resize(original.size), original.convert("RGB"), soft)
