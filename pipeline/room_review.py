"""The review page's Rooms tab: what's waiting, previews, and the accept / decline / fix / comment actions.

TO REVIEW  library rooms you haven't accepted yet (they are still used by the pipeline meanwhile),
           plus candidates in assets/rooms/candidates/<batch>/ that were never added to the library.
ACCEPTED   library rooms you accepted.

Declining sends the images to the Recycle Bin. Previews (the room with a sample painting framed in
place) are cached in assets/rooms/.previews/ and remade when a placement changes.
"""
from __future__ import annotations

import json
import tomllib
from pathlib import Path

from PIL import Image

from . import load_config
from . import rooms as R
from .index import DESIGNS_DIR
from .printfiles import A_RATIO, a_ratio_crop
from .trash import recycle

CANDIDATES = R.ROOMS_DIR / "candidates"
PREVIEWS = R.ROOMS_DIR / ".previews"
PREVIEW_W = 1400            # preview width in pixels (the page shows them smaller; click to enlarge)


# ---------- previews ----------

def sample_painting() -> Image.Image | None:
    path = R.default_painting()
    if path is None:
        return None
    with Image.open(path) as im:
        return im.convert("RGB")


def art_for(painting: Image.Image, orientation: str) -> Image.Image:
    """The painting cropped to the wanted orientation (a portrait preview of a landscape painting)."""
    art = a_ratio_crop(painting)
    if (art.height > art.width) == (orientation == "portrait"):
        return art
    if orientation == "portrait":
        w = round(art.height / A_RATIO)
        return art.crop(((art.width - w) // 2, 0, (art.width - w) // 2 + w, art.height))
    h = round(art.width / A_RATIO)
    return art.crop((0, (art.height - h) // 2, art.width, (art.height - h) // 2 + h))


def _key(room: R.Room, orientation: str) -> str:
    p = room.placement(orientation)
    return f"{room.id}-{orientation}-{p.x}-{p.y}-{p.w}" if p else f"{room.id}-{orientation}-none"


def room_image(room: R.Room) -> Path:
    """The plain room, scaled down (shown while you drag the frame)."""
    PREVIEWS.mkdir(parents=True, exist_ok=True)
    out = PREVIEWS / f"{room.id}-room.jpg"
    if not out.exists() or out.stat().st_mtime < room.path.stat().st_mtime:
        with Image.open(room.path) as im:
            img = im.convert("RGB")
        img.thumbnail((PREVIEW_W, PREVIEW_W))
        img.save(out, quality=86)
    return out


def preview(room: R.Room, orientation: str, painting: Image.Image | None, cfg: dict) -> Path | None:
    """The room with the sample painting framed at its placement (cached)."""
    p = room.placement(orientation)
    if p is None or painting is None:
        return None
    PREVIEWS.mkdir(parents=True, exist_ok=True)
    out = PREVIEWS / f"{_key(room, orientation)}.jpg"
    if out.exists():
        return out
    for old in PREVIEWS.glob(f"{room.id}-{orientation}-*.jpg"):     # placement changed: drop the stale one
        old.unlink(missing_ok=True)
    with Image.open(room.path) as im:
        img = im.convert("RGB")
    k = PREVIEW_W / img.width
    small = img.resize((PREVIEW_W, round(img.height * k)), Image.LANCZOS)
    w, h = R.a_ratio_size(p.w * k, orientation)
    q = R.Placement(round(p.x * k), round(p.y * k), w, h)
    colour, _ = R.frame_colours(room, None, cfg)
    R.render_in_room(small, art_for(painting, orientation), q, colour, cfg).save(out, quality=86)
    return out


# ---------- state ----------

def designs_using(room_id: str) -> list[str]:
    """Design numbers whose chosen rooms (designs/NNN/rooms.json) include this room."""
    used = []
    for rec_path in sorted(DESIGNS_DIR.glob("[0-9][0-9][0-9]-*/rooms.json")):
        try:
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if room_id in (rec.get("hero"), rec.get("second")):
            used.append(rec_path.parent.name[:3])
    return used


def _url(path: Path | None) -> str | None:
    if path is None:
        return None
    return "/rooms/" + path.relative_to(R.ROOMS_DIR).as_posix() + f"?v={int(path.stat().st_mtime)}"


def library_card(room: R.Room, painting: Image.Image | None, cfg: dict) -> dict:
    with Image.open(room.path) as im:
        size = im.size
    views = {}
    for o in ("landscape", "portrait"):
        p = room.placement(o)
        if p:
            views[o] = {"preview": _url(preview(room, o, painting, cfg)), "placement": [p.x, p.y, p.w, p.h],
                        "checks": R.check_placement(p, size, cfg, room.furniture, room.type)}
    return {"kind": "room", "id": room.id, "type": room.type, "mood": room.tags[0] if room.tags else "",
            "tags": room.tags, "palette": room.palette, "reviewed": room.reviewed, "comment": room.comment,
            "decor_checked": room.decor_checked, "decor_issue": room.decor_issue, "fix": fix_card(room.id),
            "size": list(size), "room_image": _url(room_image(room)), "views": views,
            "used_by": designs_using(room.id)}


def leftover_candidates() -> list[dict]:
    """Candidates never added to the library (and not declined), newest batch first."""
    out = []
    if not CANDIDATES.exists():
        return out
    for batch in sorted((b for b in CANDIDATES.iterdir() if (b / "batch.json").exists()), reverse=True):
        info = json.loads((batch / "batch.json").read_text(encoding="utf-8"))
        accepted = info.get("accepted", {})
        declined = set(info.get("declined", []))
        for res in info.get("results", []):
            n = res["n"]
            img = batch / f"{n:02d}.png"
            if str(n) in accepted or n in declined or not img.exists():
                continue
            prev = batch / f"{n:02d}-preview.jpg"
            out.append({"kind": "candidate", "id": f"{batch.name}/{n}", "batch": batch.name, "n": n,
                        "recipe": info.get("recipe", ""), "verdict": res.get("verdict", ""),
                        "preview": _url(prev if prev.exists() else img)})
    return out


def recipe_moods() -> dict[str, str]:
    """recipe id -> its mood (first tag), from room-prompts.toml."""
    try:
        data = tomllib.loads((R.ROOMS_DIR / "room-prompts.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return {r["id"]: (r.get("tags") or [""])[0] for r in data.get("recipe", [])}


def recipe_prompts() -> dict[str, str]:
    """recipe id -> its prompt, from room-prompts.toml."""
    try:
        data = tomllib.loads((R.ROOMS_DIR / "room-prompts.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return {r["id"]: r.get("prompt", "") for r in data.get("recipe", [])}


def fix_card(room_id: str) -> dict | None:
    """The fix waiting for you on this room (before/after previews), or None."""
    from pipeline import room_fix
    info = room_fix.pending(room_id)
    if not info:
        return None
    paths = room_fix.fix_paths(room_id)
    return {"status": info.get("status", ""), "note": info.get("note", ""),
            "before": _url(paths["before"]) if paths["before"].exists() else None,
            "after": _url(paths["after"]) if paths["after"].exists() else None}


def rooms_state(cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    painting = sample_painting()
    library = [library_card(r, painting, cfg) for r in R.load_rooms() if r.path.exists()]
    return {"to_review": [c for c in library if not c["reviewed"]] + leftover_candidates(),
            "accepted": [c for c in library if c["reviewed"]],
            "needs_changes": sum(1 for c in library if c["comment"] or c["decor_issue"]),
            "recipe_moods": recipe_moods()}


# ---------- actions ----------

def _batch(name: str) -> Path:
    batch = (CANDIDATES / name).resolve()
    if CANDIDATES.resolve() not in batch.parents or not (batch / "batch.json").exists():
        raise ValueError(f"no candidate batch {name}")
    return batch


def accept_library_room(room_id: str) -> None:
    room = R.get_room(room_id)
    room.reviewed = True
    R.save_room(room)


def unaccept_library_room(room_id: str) -> None:
    room = R.get_room(room_id)
    room.reviewed = False
    R.save_room(room)


def decline_library_room(room_id: str) -> list[str]:
    """Out of rooms.json, image and original to the Recycle Bin. Returns the designs that used it."""
    room = R.remove_room(room_id)
    originals = list((R.ROOMS_DIR / "originals").glob(f"{room_id}.*"))
    recycle(room.path, *originals)
    for p in PREVIEWS.glob(f"{room_id}-*.jpg"):
        p.unlink(missing_ok=True)
    return designs_using(room_id)


def decline_candidate(batch_name: str, n: int) -> None:
    """The candidate's images to the Recycle Bin; the batch folder too once nothing is left in it."""
    batch = _batch(batch_name)
    info_path = batch / "batch.json"
    info = json.loads(info_path.read_text(encoding="utf-8"))
    recycle(batch / f"{n:02d}.png", batch / f"{n:02d}-preview.jpg")
    info.setdefault("declined", [])
    if n not in info["declined"]:
        info["declined"].append(n)
    info_path.write_text(json.dumps(info, indent=2), encoding="utf-8")
    tidy_batch(batch_name)


def tidy_batch(batch_name: str) -> bool:
    """Recycle a candidate batch once every candidate in it is accepted or declined.

    Accepted rooms keep their own copy in assets/rooms/originals/, so nothing is lost."""
    batch = CANDIDATES / batch_name
    info_path = batch / "batch.json"
    if not info_path.exists():
        return False
    info = json.loads(info_path.read_text(encoding="utf-8"))
    accepted, declined = info.get("accepted", {}), set(info.get("declined", []))
    if all(str(r["n"]) in accepted or r["n"] in declined or not (batch / f"{r['n']:02d}.png").exists()
           for r in info.get("results", [])):
        recycle(batch)
        return True
    return False


def set_placement(room_id: str, orientation: str, x: float, y: float, w: float, cfg: dict) -> list[str]:
    """Save a placement dragged on the page (room pixels; the height follows the A ratio). Returns checks."""
    if orientation not in ("landscape", "portrait"):
        raise ValueError("orientation must be landscape or portrait")
    room = R.get_room(room_id)
    with Image.open(room.path) as im:
        size = im.size
    pw, ph = R.a_ratio_size(max(float(w), 20), orientation)
    px = int(round(min(max(float(x), 0), size[0] - pw)))
    py = int(round(min(max(float(y), 0), size[1] - ph)))
    p = R.Placement(px, py, pw, ph)
    R.set_placement(room_id, orientation, p)
    return R.check_placement(p, size, cfg, room.furniture, room.type)


def set_comment(room_id: str, comment: str) -> None:
    room = R.get_room(room_id)
    room.comment = " ".join(str(comment).split())[:1000]
    R.save_room(room)
