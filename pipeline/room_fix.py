"""Paint distorted objects out of a library room (ComfyUI inpainting with the room model).

Small decor (bowls, vases, ornaments) is what the room model draws worst, and listing photos 01-03
enlarge it. erase_objects() wipes each box, repaints it as bare surface and plain wall, and pastes it
back with a soft edge; the rest of the room is untouched. The image before the first erase is kept in
assets/rooms/originals/<id>-before-erase.png.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from pipeline import rooms as R
from pipeline.comfy import ComfyUI, load_workflow
from pipeline.text_check import paste_feathered

WINDOW = 1024          # SDXL's native size: each box is repainted inside a window this big
ERASE_PROMPT = ("bare empty surface with nothing on it, plain painted wall, {room}, "
                "photorealistic interior photograph, soft natural light, high detail, sharp focus")
ERASE_NEGATIVE = ("vase, bowl, fruit, ornament, sculpture, object, decoration, books, plant, lamp, candle, "
                  "picture frame, text, logo, watermark, blurry, lowres, cartoon, illustration, 3d render")


def erase_objects(img: Image.Image, boxes: list[tuple[int, int, int, int]], cfg: dict, room_desc: str = "",
                  seed: int = 7, denoise: float = 0.8) -> Image.Image:
    """The room with each box (x0, y0, x1, y1 in room pixels) repainted as bare surface and wall."""
    rc = cfg["comfyui"]["rooms"]
    out = img.convert("RGB").copy()
    W, H = out.size
    with ComfyUI(cfg) as comfy, tempfile.TemporaryDirectory(prefix="summit-erase-") as tmp:
        work = Path(tmp)
        for i, (x0, y0, x1, y1) in enumerate(boxes):
            side = min(max(WINDOW, int(max(x1 - x0, y1 - y0) * 2.2)), W, H)
            left = min(max((x0 + x1) // 2 - side // 2, 0), W - side)
            top = min(max((y0 + y1) // 2 - side // 2, 0), H - side)
            win = out.crop((left, top, left + side, top + side))
            mask = Image.new("L", win.size, 0)
            ImageDraw.Draw(mask).rectangle((x0 - left, y0 - top, x1 - left, y1 - top), fill=255)
            # 1. wipe: fill the box from its surroundings, so the model starts from wall and surface
            arr = cv2.inpaint(np.array(win), np.array(mask), 21, cv2.INPAINT_TELEA)
            src = Image.fromarray(arr).resize((WINDOW, WINDOW), Image.LANCZOS)
            src.save(work / "src.png")
            mask.resize((WINDOW, WINDOW), Image.NEAREST).save(work / "mask.png")
            # 2. repaint the box with the room model, for real texture and light
            wf = load_workflow("painting_inpaint", {
                "checkpoint": rc["checkpoint"], "image": comfy.upload_image(work / "src.png", "summit-erase-src.png"),
                "mask": comfy.upload_image(work / "mask.png", "summit-erase-mask.png"),
                "positive": ERASE_PROMPT.format(room=room_desc or "interior"), "negative": ERASE_NEGATIVE,
                "seed": seed + i, "steps": rc["steps"], "cfg": rc["cfg"], "sampler": rc["sampler"],
                "scheduler": rc["scheduler"], "denoise": denoise})
            painted = comfy.run(wf)[0].convert("RGB").resize(win.size, Image.LANCZOS)
            # 3. soft-edged paste; everything outside the box stays as it was
            out.paste(paste_feathered(win, painted, mask, feather=14), (left, top))
    return out


def apply_to_room(room_id: str, boxes: list[tuple[int, int, int, int]], cfg: dict, room_desc: str = "",
                  seed: int = 7, dry_run: Path | None = None) -> Path:
    """Erase the boxes from a library room. dry_run: write the result there instead of replacing the room."""
    room = R.get_room(room_id)
    img = Image.open(room.path).convert("RGB")
    fixed = erase_objects(img, boxes, cfg, room_desc, seed)
    if dry_run:
        fixed.save(dry_run)
        return dry_run
    keep = R.ROOMS_DIR / "originals" / f"{room_id}-before-erase.png"
    if not keep.exists():
        keep.parent.mkdir(parents=True, exist_ok=True)
        img.save(keep)
    fixed.save(room.path)
    for p in (R.ROOMS_DIR / ".previews").glob(f"{room_id}-*.jpg"):   # previews are keyed by placement only
        p.unlink(missing_ok=True)
    return room.path
