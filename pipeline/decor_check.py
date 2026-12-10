"""Claude's decor check: distorted or AI-looking objects in a library room.

The room model draws walls and furniture well but small objects (bowls, vases, ornaments, pots) badly,
and listing photos 01-03 enlarge them. Each room is rendered the way the listings show it (the close
hero shot and the room view, the widest anything shows: the video and pins stop closer) with a sample
painting, and Claude looks at every object except the print. Parts of the room no listing shows
(ceilings, the far edges) are never judged. A room with a problem gets decor_issue set:
room choice skips it and the review page's Rooms tab lists it under Needs changes.
Runs on your Claude subscription (claude -p), about half a minute a room.
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

from PIL import Image

from pipeline import index as IX
from pipeline import rooms as R
from pipeline.listing_images import room_shot
from pipeline.listing_text import ListingTextError, run_claude

PROMPT = """You are checking a room photo used to sell a framed art print on Etsy and Pinterest. The rooms
are AI-generated; the framed mountain painting was added afterwards and is correct, so ignore the print
and its frame completely.

Read each image (the same room cropped as the listing photos show it):
{files}

Look closely at every other object: furniture, lamps, vases, bowls, fruit, plants and pots, books,
cushions, throws, curtains, ornaments, handles, cables, window frames. Flag anything a shopper would
notice as wrong or AI-made at these sizes: melted, blobby or smeared shapes, objects fused into each
other or into the furniture or wall, impossible geometry, warped or missing legs and edges, garbled
text or labels, extra or broken parts. Do not flag style choices, soft focus, shadows, plain walls,
or tiny flaws nobody would notice.

Answer in exactly this format and nothing else:
VERDICT: OK
or
VERDICT: FLAG
ISSUES: <each problem: what it is and where in the room, e.g. "bowl on the sideboard, left, looks melted">"""


def render_views(room: R.Room, painting: Image.Image, cfg: dict, out: Path) -> list[Path]:
    """The room as listing photos show it: 01 (close, living rooms only) and 02/03 (the room view)."""
    li = cfg["listing_images"]
    fracs = ([li["hero_frame_frac"]] if room.type in R.HERO_TYPES else []) + [li["room_frame_frac"]]
    paths = []
    for i, frac in enumerate(fracs):
        p = out / f"{room.id}-view{i + 1}.jpg"
        room_shot(painting, room, "black", frac, cfg).save(p, quality=90)
        paths.append(p)
    return paths


def parse(answer: str) -> tuple[bool, str] | None:
    """(ok, issues) from Claude's answer, or None if it didn't answer in the format."""
    m = re.search(r"VERDICT:\s*(OK|FLAG)", answer, re.I)
    if not m:
        return None
    if m.group(1).upper() == "OK":
        return True, ""
    issues = re.search(r"ISSUES:\s*(.+)", answer, re.I | re.S)
    return False, (issues.group(1).strip().splitlines()[0] if issues else "distorted object (no detail given)")[:300]


def check_room(room: R.Room, cfg: dict, painting: Image.Image | None = None) -> tuple[bool, str]:
    """(ok, issues) for one room. Raises ListingTextError if Claude can't be run or doesn't answer."""
    if painting is None:
        painting = Image.open(R.default_painting()).convert("RGB")
    with tempfile.TemporaryDirectory(prefix="_tmp-decor-", dir=IX.DESIGNS_DIR) as tmp:   # inside the project, so Claude can read it
        paths = render_views(room, painting, cfg, Path(tmp))
        files = "\n".join(f"- {p}" for p in paths)
        result = None
        for _ in range(2):                      # one retry if the answer isn't in the format
            result = parse(run_claude(PROMPT.format(files=files), cfg, tools="Read"))
            if result:
                break
    if result is None:
        raise ListingTextError("Claude didn't give a decor verdict")
    return result


def record(room_id: str, ok: bool, issue: str) -> None:
    rooms = R.load_rooms()
    for r in rooms:
        if r.id == room_id:
            r.decor_checked, r.decor_issue = True, ("" if ok else issue)
    R.save_rooms(rooms)


def mark_ok(room_id: str) -> None:
    """You looked and disagree with the check (or fixed it): use the room again."""
    R.get_room(room_id)
    record(room_id, True, "")


def run(room_ids: list[str] | None, cfg: dict, recheck: bool = False) -> int:
    """Check these rooms (default: every room not checked yet). Returns how many were flagged."""
    rooms = [r for r in R.load_rooms() if r.path.exists()]
    if room_ids:
        known = {r.id for r in rooms}
        missing = [i for i in room_ids if i not in known]
        if missing:
            raise SystemExit(f"No room called {', '.join(missing)}")
        rooms = [r for r in rooms if r.id in room_ids]
    elif not recheck:
        rooms = [r for r in rooms if not r.decor_checked]
    if not rooms:
        print("No rooms to check (every room has been checked; use --decor-check all to check again).")
        return 0
    painting = Image.open(R.default_painting()).convert("RGB")
    flagged = 0
    print(f"Decor check on {len(rooms)} room(s) with Claude (about half a minute each) ...")
    for i, room in enumerate(rooms, 1):
        try:
            ok, issue = check_room(room, cfg, painting)
        except ListingTextError as e:
            print(f"  {i:2d}/{len(rooms)} {room.id}: could not check ({e})")
            continue
        record(room.id, ok, issue)
        flagged += not ok
        print(f"  {i:2d}/{len(rooms)} {room.id}: " + ("OK" if ok else f"FLAGGED: {issue}"))
    print(f"\n{flagged} flagged. They are skipped by room choice and listed under Needs changes on the "
          "review page's Rooms tab; fix or decline them there, or press Mark OK if the check is wrong.")
    return flagged
