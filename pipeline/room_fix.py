"""Fix distorted objects in a library room: Claude finds them, ComfyUI repaints them, you choose.

The room model draws small objects (bowls, vases, plants, pillows) badly, and listing photos 01-03
enlarge them. For a room the decor check flagged (or that you commented on):
1. locate(): Claude reads the room with a percentage grid drawn over it, plus the problem, and gives a
   box around each bad object and what should be there instead ("bare sideboard top and plain wall").
2. repaint(): each box is wiped (OpenCV) and repainted with the room model (ComfyUI inpainting), then
   pasted back with a soft edge; the rest of the room is untouched.
3. The decor check looks at the result; if it still fails, one more try with a different seed.
The result waits in assets/rooms/.fixes/ with before/after previews until you press Use fix or Discard
on the review page's Rooms tab. Using it keeps the old image in assets/rooms/originals/.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from pipeline import index as IX
from pipeline import rooms as R
from pipeline.comfy import ComfyError, ComfyUI, load_workflow
from pipeline.listing_text import ListingTextError, run_claude
from pipeline.text_check import paste_feathered

FIXES = R.ROOMS_DIR / ".fixes"
WINDOW = 1024          # SDXL's native size: each box is repainted inside a window this big
PAD = 0.12             # boxes are grown by this share of their size, so edges and shadows go too
REPAINT_PROMPT = "{replace}, {room}, photorealistic interior photograph, soft natural light, high detail, sharp focus"
REPAINT_NEGATIVE = ["vase", "bowl", "fruit", "ornament", "sculpture", "figurine", "books", "plant", "flowers",
                    "lamp", "candle", "picture frame", "text", "letters", "logo", "watermark", "blurry", "lowres",
                    "smeared", "distorted", "deformed", "cartoon", "illustration", "3d render"]

LOCATE_PROMPT = """You are fixing an AI-generated room photo used to sell a framed art print. A check found
these problems:

{issue}

Read {grid}. It is the room with a grid drawn over it: the numbers along the edges are percentages of
the width (top) and height (left). The framed print will hang inside the box labelled PRINT; never
put a box over it.

For each problem, give one box (in those percentages) that fully covers the bad object, plus a little
of its shadow, and say what should be in the box instead. Prefer removing small decor and leaving bare
surface and plain wall. When the problem is part of something that must stay (a pillow corner, a
cushion, a chair leg), describe that part done properly instead. If a problem can't be fixed by
repainting a box (it covers most of a wall, the floor or a large piece of furniture), say so.

Answer in exactly this format and nothing else, one line per box:
BOX: <x0> <y0> <x1> <y1> | REPLACE: <what should be there, a few words>
or, if nothing can be fixed this way:
CANNOT: <why, one sentence>"""


# ---------- 1. find the objects ----------

def grid_image(img: Image.Image, placement: R.Placement | None, out: Path) -> Path:
    """The room with a labelled 10% grid and the print's spot marked, for Claude to give boxes in."""
    small = img.convert("RGB").copy()
    small.thumbnail((1600, 1600))
    W, H = small.size
    d = ImageDraw.Draw(small)
    for i in range(1, 10):
        x, y = W * i // 10, H * i // 10
        d.line((x, 0, x, H), fill=(255, 0, 255), width=1)
        d.line((0, y, W, y), fill=(255, 0, 255), width=1)
        d.text((x + 3, 3), str(i * 10), fill=(255, 0, 255))
        d.text((3, y + 3), str(i * 10), fill=(255, 0, 255))
    if placement:
        k = W / img.width
        box = (placement.x * k, placement.y * k, (placement.x + placement.w) * k, (placement.y + placement.h) * k)
        d.rectangle(box, outline=(0, 200, 255), width=3)
        d.text((box[0] + 6, box[1] + 6), "PRINT", fill=(0, 200, 255))
    small.save(out, quality=92)
    return out


def parse_boxes(answer: str, size: tuple[int, int]) -> tuple[list[tuple[tuple[int, int, int, int], str]], str]:
    """([(box in room pixels, replacement)], why it can't be fixed or "")."""
    W, H = size
    boxes = []
    for m in re.finditer(r"BOX:\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)\s*\|\s*REPLACE:\s*(.+)", answer, re.I):
        x0, y0, x1, y1 = (float(v) for v in m.groups()[:4])
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        px, py = (x1 - x0) * PAD, (y1 - y0) * PAD
        box = (max(0, round((x0 - px) * W / 100)), max(0, round((y0 - py) * H / 100)),
               min(W, round((x1 + px) * W / 100)), min(H, round((y1 + py) * H / 100)))
        if box[2] - box[0] > 8 and box[3] - box[1] > 8:
            boxes.append((box, m.group(5).strip()))
    cannot = re.search(r"CANNOT:\s*(.+)", answer, re.I)
    return boxes, ("" if boxes else (cannot.group(1).strip() if cannot else "Claude gave no boxes"))


def locate(room: R.Room, img: Image.Image, issue: str, cfg: dict) -> tuple[list, str]:
    with tempfile.TemporaryDirectory(prefix="_tmp-fix-", dir=IX.DESIGNS_DIR) as tmp:   # inside the project, so Claude can read it
        grid = grid_image(img, room.landscape or room.portrait, Path(tmp) / f"{room.id}-grid.jpg")
        answer = run_claude(LOCATE_PROMPT.format(issue=issue, grid=grid), cfg, tools="Read")
    return parse_boxes(answer, img.size)


# ---------- 2. repaint them ----------

def repaint(img: Image.Image, boxes: list[tuple[tuple[int, int, int, int], str]], cfg: dict,
            room_desc: str = "", seed: int = 7, denoise: float = 0.8) -> Image.Image:
    """The room with each box wiped and repainted as its replacement text says."""
    rc = cfg["comfyui"]["rooms"]
    out = img.convert("RGB").copy()
    W, H = out.size
    with ComfyUI(cfg) as comfy, tempfile.TemporaryDirectory(prefix="summit-fix-") as tmp:
        work = Path(tmp)
        for i, ((x0, y0, x1, y1), what) in enumerate(boxes):
            side = min(max(WINDOW, int(max(x1 - x0, y1 - y0) * 2.2)), W, H)
            left = min(max((x0 + x1) // 2 - side // 2, 0), W - side)
            top = min(max((y0 + y1) // 2 - side // 2, 0), H - side)
            win = out.crop((left, top, left + side, top + side))
            mask = Image.new("L", win.size, 0)
            ImageDraw.Draw(mask).rectangle((x0 - left, y0 - top, x1 - left, y1 - top), fill=255)
            # 1. wipe: fill the box from its surroundings, so the model starts from wall and surface
            arr = cv2.inpaint(np.array(win), np.array(mask), 21, cv2.INPAINT_TELEA)
            Image.fromarray(arr).resize((WINDOW, WINDOW), Image.LANCZOS).save(work / "src.png")
            mask.resize((WINDOW, WINDOW), Image.NEAREST).save(work / "mask.png")
            # 2. repaint the box with the room model; don't forbid what the replacement asks for
            negative = ", ".join(w for w in REPAINT_NEGATIVE if w not in what.lower())
            wf = load_workflow("painting_inpaint", {
                "checkpoint": rc["checkpoint"], "image": comfy.upload_image(work / "src.png", "summit-fix-src.png"),
                "mask": comfy.upload_image(work / "mask.png", "summit-fix-mask.png"),
                "positive": REPAINT_PROMPT.format(replace=what, room=room_desc or "interior"), "negative": negative,
                "seed": seed + i, "steps": rc["steps"], "cfg": rc["cfg"], "sampler": rc["sampler"],
                "scheduler": rc["scheduler"], "denoise": denoise})
            painted = comfy.run(wf)[0].convert("RGB").resize(win.size, Image.LANCZOS)
            # 3. soft-edged paste; everything outside the box stays as it was
            out.paste(paste_feathered(win, painted, mask, feather=14), (left, top))
    return out


# ---------- 3. the whole fix, waiting for you ----------

def fix_paths(room_id: str) -> dict[str, Path]:
    return {"image": FIXES / f"{room_id}.png", "info": FIXES / f"{room_id}.json",
            "before": FIXES / f"{room_id}-before.jpg", "after": FIXES / f"{room_id}-after.jpg"}


def pending(room_id: str) -> dict | None:
    """The fix waiting for you (its .json), or None."""
    p = fix_paths(room_id)["info"]
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _preview(room: R.Room, img: Image.Image, cfg: dict, out: Path) -> None:
    from pipeline.room_review import art_for, sample_painting
    painting = sample_painting()
    o = "landscape" if room.landscape else "portrait"
    p = room.placement(o)
    k = 1400 / img.width
    small = img.resize((1400, round(img.height * k)), Image.LANCZOS)
    if painting is not None and p is not None:
        w, h = R.a_ratio_size(p.w * k, o)
        small = R.render_in_room(small, art_for(painting, o), R.Placement(round(p.x * k), round(p.y * k), w, h),
                                 R.frame_colours(room, None, cfg)[0], cfg)
    small.save(out, quality=86)


def _room_desc(room: R.Room) -> str:
    from pipeline.room_review import recipe_prompts
    return recipe_prompts().get(room.id.rsplit("-", 1)[0], room.type + " room")


def fix_room(room_id: str, cfg: dict, attempts: int = 2) -> dict:
    """Find, repaint and re-check one room. The result waits in assets/rooms/.fixes/ for you."""
    from pipeline.decor_check import check_room
    room = R.get_room(room_id)
    issue = "; ".join(t for t in (room.decor_issue, room.comment) if t)
    if not issue:
        raise ValueError(f"{room_id} has no decor problem or comment to fix")
    FIXES.mkdir(parents=True, exist_ok=True)
    paths = fix_paths(room_id)
    img = Image.open(room.path).convert("RGB")
    info = {"room": room_id, "issue": issue, "date": datetime.now().isoformat(timespec="seconds")}
    print(f"{room_id}: finding the problem ...")
    boxes, cannot = locate(room, img, issue, cfg)
    if not boxes:
        info.update(status="cannot", note=f"Can't be fixed by repainting: {cannot}. Decline the room, or Mark OK.")
        paths["info"].write_text(json.dumps(info, indent=2), encoding="utf-8")
        print(f"  {info['note']}")
        return info
    for box, what in boxes:
        print(f"  box {box}: {what}")
    desc = _room_desc(room)
    for attempt in range(attempts):
        seed = 7 + 100 * attempt
        print(f"  repainting (try {attempt + 1} of {attempts}) ...")
        fixed = repaint(img, boxes, cfg, desc, seed=seed)
        fixed.save(paths["image"])
        ok, left = check_room(replace(room, file=paths["image"].relative_to(R.ROOMS_DIR).as_posix()), cfg)
        info.update(boxes=[[*b, w] for b, w in boxes], seed=seed, attempts=attempt + 1,
                    status="passed" if ok else "still flagged", remaining=left)
        if ok:
            break
        print(f"  still flagged: {left}")
    _preview(room, img, cfg, paths["before"])
    _preview(room, fixed, cfg, paths["after"])
    info["note"] = ("Passed the decor check." if info["status"] == "passed"
                    else f"Still flagged after {attempts} tries: {info['remaining']}")
    paths["info"].write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"  {info['note']} Waiting for you on the review page's Rooms tab (Use fix or Discard).")
    return info


def use_fix(room_id: str) -> list[str]:
    """Replace the room with its fix (the old image kept in originals/). Returns designs using the room."""
    from pipeline.room_review import PREVIEWS, designs_using
    info, paths, room = pending(room_id), fix_paths(room_id), R.get_room(room_id)
    if not info or not paths["image"].exists():
        raise ValueError(f"no fix waiting for {room_id}")
    keep = R.ROOMS_DIR / "originals" / f"{room_id}-before-fix-{datetime.now():%Y%m%d-%H%M%S}.png"
    keep.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(room.path, keep)
    with Image.open(paths["image"]) as im:
        im.convert("RGB").save(room.path)
    rooms = R.load_rooms()
    for r in rooms:
        if r.id == room_id:
            r.decor_checked = True
            r.decor_issue = "" if info.get("status") == "passed" else info.get("remaining", r.decor_issue)
    R.save_rooms(rooms)
    for p in PREVIEWS.glob(f"{room_id}-*.jpg"):
        p.unlink(missing_ok=True)
    discard_fix(room_id)
    return designs_using(room_id)


def discard_fix(room_id: str) -> None:
    for p in fix_paths(room_id).values():
        p.unlink(missing_ok=True)


def run(room_ids: list[str] | None, cfg: dict) -> int:
    """Fix these rooms (default: every flagged room without a fix waiting). Returns how many passed."""
    rooms = R.load_rooms()
    if room_ids:
        known = {r.id for r in rooms}
        missing = [i for i in room_ids if i not in known]
        if missing:
            raise SystemExit(f"No room called {', '.join(missing)}")
        todo = room_ids
    else:
        todo = [r.id for r in rooms if (r.decor_issue or r.comment) and not pending(r.id) and r.path.exists()]
    if not todo:
        print("Nothing to fix: no flagged rooms without a fix waiting.")
        return 0
    passed = 0
    print(f"Fixing {len(todo)} room(s): about 1-2 minutes each ...")
    for i, room_id in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] ", end="")
        try:
            passed += fix_room(room_id, cfg).get("status") == "passed"
        except (ListingTextError, ComfyError, ValueError) as e:
            print(f"{room_id}: could not fix ({e})")
    print(f"\n{passed} of {len(todo)} passed the decor check. Look at them on the review page's Rooms tab "
          "and press Use fix or Discard.")
    return passed
