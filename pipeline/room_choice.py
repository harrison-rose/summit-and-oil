"""Choose a design's rooms once, and remember the choice.

The hero room (listing images 01-02, the video, the Pinterest room pin) and the second room
(image 03) are chosen when a design is processed, and written to designs/NNN-name/rooms.json.
Everything later (the video, the pins, --refinish, --media) reuses that file, so the Etsy
thumbnail and the Pinterest pin always show the same scene. --redo chooses again (use it after
adding rooms); --rooms ID,ID still picks them by hand.

How the hero is chosen:
1. every living room with a placement for the painting's orientation is scored on how well
   its colours suit the painting (palette distance, lower is better);
2. rooms used by recent designs are pushed down (variety_penalty per recent use, over the
   last variety_window designs), so 60 listings a month don't share the same three rooms;
3. Claude looks at the best shortlist rooms with the painting framed in them and picks the
   one that looks best (on your Claude subscription). If that fails, the best score wins.
The second room is the best-scoring bedroom, hallway or office, with the same variety rule.
Settings: config.toml [room_choice].
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path

from PIL import Image

from . import rooms as R
from .listing_images import room_shot
from .listing_text import ListingTextError, run_claude
from .printfiles import a_ratio_crop

RECORD = "rooms.json"


def recorded(design: Path) -> dict | None:
    path = design / RECORD
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def recent_use(design: Path, window: int) -> Counter:
    """How often each room was used by the last `window` other designs (by number)."""
    others = sorted((d for d in design.parent.glob("[0-9][0-9][0-9]-*") if d.is_dir() and d.name != design.name),
                    key=lambda d: d.name)
    uses: Counter = Counter()
    for d in others[-window:] if window > 0 else []:
        rec = recorded(d)
        if rec:
            uses.update(r for r in (rec.get("hero"), rec.get("second")) if r)
    return uses


def ranked(art: Image.Image, rooms: list[R.Room], types: tuple[str, ...], uses: Counter, cfg: dict
           ) -> list[tuple[float, float, R.Room]]:
    """[(score, colour distance, room)], best first."""
    orientation = "portrait" if art.height > art.width else "landscape"
    pal = R.palette(art, cfg["rooms"]["palette_colours"])
    penalty = cfg["room_choice"]["variety_penalty"]
    out = []
    for r in rooms:
        if r.type in types and r.placement(orientation) and r.path.exists() and not r.decor_issue:
            dist = R.palette_distance(pal, r.palette)
            out.append((dist + penalty * uses[r.id], dist, r))
    return sorted(out, key=lambda t: t[0])


def shortlisted(ranking: list[tuple[float, float, R.Room]], n: int, one_per_mood: bool
                ) -> list[tuple[float, float, R.Room]]:
    """The best n, taking only the best room of each colour mood (a room's first tag) first, so
    Claude compares genuinely different looks; topped up with the next best if there are few moods."""
    if not one_per_mood:
        return ranking[:n]
    seen, first, rest = set(), [], []
    for item in ranking:
        mood = item[2].tags[0] if item[2].tags else item[2].id
        (rest if mood in seen else first).append(item)
        seen.add(mood)
    return (first + rest)[:n]


PICK_PROMPT = """You are choosing the main product photo for a framed art print sold on Etsy and pinned
on Pinterest. The same framed print is shown hanging in {n} different rooms:

{files}

Read each image. Pick the room where the print looks best and most inviting: the room's colours and
mood complement the painting (they flatter it, without matching so closely that it disappears or
clashing with it), the frame stands out clearly, and the photo would make someone stop scrolling on
Pinterest and click through. Ignore small differences in frame size.

Answer in exactly this format and nothing else:
PICK: <number>
WHY: <one short sentence>"""


def claude_pick(art: Image.Image, shortlist: list[R.Room], cfg: dict) -> tuple[R.Room, str]:
    """Claude's choice from the shortlist (previews as image 02 would look) and its reason."""
    tmp = Path(tempfile.mkdtemp(prefix="_room-pick-", dir=Path(__file__).resolve().parent.parent / "designs"))
    try:
        files = []
        for i, room in enumerate(shortlist, 1):
            colour, _ = R.frame_colours(room, None, cfg)
            shot = room_shot(art, room, colour, cfg["listing_images"]["room_frame_frac"], cfg)
            shot.thumbnail((1400, 1400))
            path = tmp / f"room-{i}.jpg"
            shot.save(path, quality=88)
            files.append(f"{i}. {path.as_posix()}")
        answer = run_claude(PICK_PROMPT.format(n=len(shortlist), files="\n".join(files)), cfg, tools="Read")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    m = re.search(r"PICK:\s*(\d+)", answer)
    if not m or not 1 <= int(m.group(1)) <= len(shortlist):
        raise ListingTextError(f"no usable PICK in Claude's answer: {answer.strip()[:120]}")
    why = re.search(r"WHY:\s*(.+)", answer)
    return shortlist[int(m.group(1)) - 1], (why.group(1).strip() if why else "")


def choose(design: Path, upscaled: Image.Image, cfg: dict, override: list[str] | None = None,
           fresh: bool = False) -> tuple[list[str] | None, list[str]]:
    """The design's rooms as an override list [hero, second] for the image builders, and notes.

    Reuses designs/NNN/rooms.json unless fresh (or the rooms in it are gone); otherwise chooses
    and writes it. A hand-picked override is recorded too, so the pins and video follow it."""
    rc = cfg["room_choice"]
    rooms = R.load_rooms()
    ids = {r.id for r in rooms if r.path.exists()}
    rec = recorded(design)
    if override:
        rec = {"hero": override[0], "second": override[1] if len(override) > 1 else None,
               "chosen_by": "you (--rooms)", "date": date.today().isoformat()}
        (design / RECORD).write_text(json.dumps(rec, indent=2), encoding="utf-8")
        return override, []
    if rec and not fresh and rec.get("hero") in ids and (not rec.get("second") or rec["second"] in ids):
        return [r for r in (rec["hero"], rec.get("second")) if r], []

    art = a_ratio_crop(upscaled.convert("RGB"))
    uses = recent_use(design, rc["variety_window"])
    heroes = ranked(art, rooms, R.HERO_TYPES, uses, cfg)
    seconds = ranked(art, rooms, R.SECOND_TYPES, uses, cfg)
    notes = []
    if not heroes:
        return None, []        # the image builders note the missing room
    shortlist = [r for _s, _d, r in shortlisted(heroes, rc["shortlist"], rc["one_per_mood"])]
    hero, by, why = shortlist[0], "best colour match", ""
    if rc["claude_pick"] and len(shortlist) > 1:
        print(f"  choosing the room (Claude, from {', '.join(r.id for r in shortlist)}) ...")
        try:
            hero, why = claude_pick(art, shortlist, cfg)
            by = "Claude, from the shortlist"
        except ListingTextError as e:
            notes.append(f"room pick fell back to the best colour match ({e})")
    second = seconds[0][2] if seconds else None
    rec = {"hero": hero.id, "second": second.id if second else None, "chosen_by": by, "why": why,
           "shortlist": [{"room": r.id, "colour_distance": round(d, 1), "recent_uses": uses[r.id]}
                         for _s, d, r in shortlisted(heroes, rc["shortlist"], rc["one_per_mood"])],
           "date": date.today().isoformat()}
    (design / RECORD).write_text(json.dumps(rec, indent=2), encoding="utf-8")
    print(f"  rooms: {hero.id} ({by}{': ' + why if why else ''})" + (f", {second.id}" if second else ""))
    return [r for r in (hero.id, second.id if second else None) if r], notes


def chosen(design: Path) -> list[str] | None:
    """The recorded rooms as an override list, for the pins and video (None = not chosen yet)."""
    rec = recorded(design)
    return [r for r in (rec.get("hero"), rec.get("second")) if r] if rec and rec.get("hero") else None
