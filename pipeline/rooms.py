"""Room library: rooms.json, palettes, and drawing a framed painting into a room.

A room is a straight-on photo of an empty wall. Each room stores where the print hangs:
a box in room-image pixels with the exact A ratio, one for landscape and/or one for portrait.
The frame is drawn around that box by frames.py.
"""
from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from . import ROOT
from .frames import make_frame, place_on_wall
from .printfiles import A_RATIO, a_ratio_crop
from .upscale import upscale

ROOMS_DIR = ROOT / "assets" / "rooms"
ROOMS_JSON = ROOMS_DIR / "rooms.json"
ROOM_TYPES = ["living", "bedroom", "hallway", "office", "other"]
LISTING_RATIO = 4 / 3


@dataclass
class Placement:
    """The print area (inside the frame) in room-image pixels."""
    x: int
    y: int
    w: int
    h: int

    @property
    def orientation(self) -> str:
        return "portrait" if self.h > self.w else "landscape"

    def as_box(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.x + self.w, self.y + self.h


@dataclass
class Room:
    id: str
    file: str                      # relative to assets/rooms/
    type: str
    tags: list[str] = field(default_factory=list)
    palette: list[list[int]] = field(default_factory=list)
    landscape: Placement | None = None
    portrait: Placement | None = None
    furniture: list[int] | None = None     # [x0, x1, top] of the furniture below the wall, room pixels
    reviewed: bool = False         # you accepted it on the review page's Rooms tab
    comment: str = ""              # what you want changed (review page); Claude works through these
    decor_checked: bool = False    # Claude's decor check has looked at it (pipeline/decor_check.py)
    decor_issue: str = ""          # what the decor check found wrong; the room is skipped while set

    @property
    def path(self) -> Path:
        return ROOMS_DIR / self.file

    def placement(self, orientation: str) -> Placement | None:
        return self.portrait if orientation == "portrait" else self.landscape


# ---------- rooms.json ----------

def load_rooms(path: Path = ROOMS_JSON) -> list[Room]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    rooms = []
    for r in data.get("rooms", []):
        for key in ("landscape", "portrait"):
            if r.get(key):
                r[key] = Placement(**r[key])
        rooms.append(Room(**r))
    return rooms


def save_rooms(rooms: list[Room], path: Path = ROOMS_JSON) -> None:
    rooms = sorted(rooms, key=lambda r: r.id)
    data = {"rooms": [asdict(r) for r in rooms]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def save_room(room: Room, path: Path = ROOMS_JSON) -> None:
    """Add the room, replacing any existing room with the same id."""
    save_rooms([r for r in load_rooms(path) if r.id != room.id] + [room], path)


def get_room(room_id: str, path: Path = ROOMS_JSON) -> Room:
    room = next((r for r in load_rooms(path) if r.id == room_id), None)
    if room is None:
        raise KeyError(f"no room {room_id}")
    return room


def remove_room(room_id: str, path: Path = ROOMS_JSON) -> Room:
    """Take the room out of rooms.json (the image files are left to the caller). Returns it."""
    room = get_room(room_id, path)
    save_rooms([r for r in load_rooms(path) if r.id != room_id], path)
    return room


def set_placement(room_id: str, orientation: str, placement: Placement, path: Path = ROOMS_JSON) -> Room:
    """Replace one orientation's placement (an A-ratio box in room pixels)."""
    room = get_room(room_id, path)
    setattr(room, orientation, placement)
    save_room(room, path)
    return room


MIN_SIZE = (2800, 2100)   # listing image size: smaller rooms are upscaled


# ---------- preparing the room image ----------

def _show(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)



def prepare_room(src: Path, cfg: dict) -> Path:
    """Make sure the room lives in assets/rooms/ and is at least listing-image size.

    Small images are upscaled with Upscayl; the original is kept in assets/rooms/originals/.
    """
    src = src.resolve()
    ROOMS_DIR.mkdir(parents=True, exist_ok=True)
    dst = ROOMS_DIR / f"{src.stem}.png"
    with Image.open(src) as im:
        size = im.size
    if size[0] >= MIN_SIZE[0] and size[1] >= MIN_SIZE[1]:
        if src != dst:
            with Image.open(src) as im:
                im.convert("RGB").save(dst)
            if src.parent == ROOMS_DIR:   # e.g. a .jpg saved into assets/rooms: keep it in originals/
                (ROOMS_DIR / "originals").mkdir(exist_ok=True)
                shutil.move(src, ROOMS_DIR / "originals" / src.name)
            print(f"Saved {_show(dst)}")
        return dst

    originals = ROOMS_DIR / "originals"
    originals.mkdir(exist_ok=True)
    kept = originals / src.name
    if src != kept:
        shutil.copy2(src, kept) if src.parent != ROOMS_DIR else shutil.move(src, kept)
    model = cfg["rooms"]["upscale_model"]
    print(f"Room is {size[0]}x{size[1]}, smaller than {MIN_SIZE[0]}x{MIN_SIZE[1]}: upscaling with "
          f"{model} (original kept in {_show(kept)}) ...")
    tmp = ROOMS_DIR / f"{src.stem}.upscaling.png"
    upscale(kept, tmp, cfg, model=model)
    with Image.open(tmp) as up:
        # shrink back so the room is comfortably above listing size, not 4x huge
        factor = 1.15 / min(up.width / MIN_SIZE[0], up.height / MIN_SIZE[1])
        factor = min(factor, 1.0)
        up.convert("RGB").resize((round(up.width * factor), round(up.height * factor)), Image.LANCZOS).save(dst)
    tmp.unlink()
    print(f"Saved {_show(dst)}")
    return dst


def default_painting() -> Path | None:
    """A painting to preview rooms with: the first in inbox/, else the newest design's original."""
    inbox = sorted(p for p in (ROOT / "inbox").glob("*") if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".jfif"})
    if inbox:
        return inbox[0]
    originals = sorted((ROOT / "designs").glob("[0-9]*-*/source/original.*"))
    return originals[-1] if originals else None


# ---------- geometry ----------

def a_ratio_size(width: float, orientation: str) -> tuple[int, int]:
    """Print-area size from its width, locked to the A ratio."""
    w = int(round(width))
    h = int(round(w / A_RATIO)) if orientation == "landscape" else int(round(w * A_RATIO))
    return w, h


def placement_from_drag(p0: tuple[int, int], p1: tuple[int, int], orientation: str) -> Placement:
    """A-ratio box from a mouse drag: the drag's width sets the size, p0 is the anchor corner."""
    w, h = a_ratio_size(max(abs(p1[0] - p0[0]), 4), orientation)
    x = p0[0] if p1[0] >= p0[0] else p0[0] - w
    y = p0[1] if p1[1] >= p0[1] else p0[1] - h
    return Placement(x, y, w, h)


def scale_mm(placement: Placement, cfg: dict) -> float:
    """Pixels per mm, from the print area being the configured paper size."""
    paper_long_mm = max(cfg["print"]["paper_cm"][cfg["rooms"]["frame_size"]]) * 10
    return max(placement.w, placement.h) / paper_long_mm


def frame_box(placement: Placement, cfg: dict) -> tuple[int, int, int, int]:
    """Outer edge of the frame (moulding + mount) in room pixels."""
    px = scale_mm(placement, cfg)
    border = round((cfg["frames"]["moulding_mm"] + cfg["frames"]["mount_mm"]) * px)
    x0, y0, x1, y1 = placement.as_box()
    return x0 - border, y0 - border, x1 + border, y1 + border


def px_per_cm_from_furniture(furniture: list[int] | None, room_type: str, cfg: dict) -> float | None:
    if not furniture:
        return None
    widths = cfg["rooms"]["furniture_width_cm"]
    return (furniture[1] - furniture[0]) / widths.get(room_type, widths["other"])


def check_placement(placement: Placement, room_size: tuple[int, int], cfg: dict,
                    furniture: list[int] | None = None, room_type: str = "other") -> list[str]:
    """Problems with a placement: off the image, not fitting a 4:3 listing crop, or a
    size that looks wrong next to the furniture (customers judge the print size from it)."""
    problems = []
    scale = px_per_cm_from_furniture(furniture, room_type, cfg)
    if scale:
        paper = cfg["rooms"]["frame_size"]
        real_cm = max(placement.w, placement.h) / scale
        paper_cm = max(cfg["print"]["paper_cm"][paper])
        if not 0.75 <= real_cm / paper_cm <= 1.33:
            problems.append(f"next to the furniture the print looks about {real_cm:.0f} cm long; "
                            f"{paper} is {paper_cm:.0f} cm (press a for a suggested size)")
    W, H = room_size
    x0, y0, x1, y1 = frame_box(placement, cfg)
    depth = cfg["frames"]["depth_mm"] * scale_mm(placement, cfg)
    if x0 < 0 or y0 < 0 or x1 > W or y1 + depth > H:
        problems.append("the frame runs off the edge of the room image")
    crop_w = min(W, H * LISTING_RATIO)
    crop_h = min(H, W / LISTING_RATIO)
    if (x1 - x0) > crop_w * 0.92 or (y1 - y0) > crop_h * 0.92:
        problems.append("the frame is too big to fit a 4:3 listing image with some wall around it")
    return problems


# ---------- automatic placement ----------

def _analyse(img: Image.Image, width: int = 800):
    """Grey copy at a working size, its texture map, and long horizontal edge runs per row."""
    s = width / img.width
    grey = np.asarray(img.convert("L").resize((width, max(round(img.height * s), 1)), Image.BILINEAR),
                      dtype=np.float32)
    grey = cv2.GaussianBlur(grey, (5, 5), 0)
    dx = cv2.Sobel(grey, cv2.CV_32F, 1, 0, ksize=3)
    dy = cv2.Sobel(grey, cv2.CV_32F, 0, 1, ksize=3)
    texture = cv2.blur(np.hypot(dx, dy), (9, 9))
    # horizontal edges: strong change top-to-bottom, more than side-to-side
    # (feathery decor like dried grasses has edges in every direction)
    ady = np.abs(dy)
    adx = cv2.blur(np.abs(dx), (5, 5))
    strong = ((ady > max(np.percentile(ady, 92), 6.0)) & (ady > adx)).astype(np.uint8)
    return s, texture, strong


def _longest_run(row: np.ndarray, max_gap: int = 0) -> tuple[int, int]:
    """(start, end) of the longest run of set pixels, bridging gaps up to max_gap wide."""
    xs = np.flatnonzero(row)
    if xs.size == 0:
        return (0, 0)
    best, start, prev = (0, 0), xs[0], xs[0]
    for x in list(xs[1:]) + [10**9]:
        if x - prev > max_gap + 1:
            if prev + 1 - start > best[1] - best[0]:
                best = (int(start), int(prev + 1))
            start = x
        prev = x
    return best


RAIL_FRAC = 0.70        # horizontal lines at least this share of the width are rails/panelling, not furniture


def detect_furniture(img: Image.Image) -> tuple[list[int] | None, int | None]:
    """Find the furniture top below the wall: the highest strong horizontal line in the
    lower part of the image that is not a wall-wide line. Also returns the lowest
    wall-wide line above the furniture (dado rail / panelling top), if any.
    Results in room pixels: ([x0, x1, top] or None, rail_y or None)."""
    s, _texture, strong = _analyse(img)
    h, w = strong.shape
    band = max(h // 100, 2)       # look at a few rows at once: real edges are not one pixel row
    runs = []
    for y in range(int(h * 0.35), int(h * 0.95)):
        rows = strong[max(y - band, 0):y + band + 1].max(0)
        runs.append((y, *_longest_run(rows, int(0.03 * w))))   # bridge objects standing on the top
    # group neighbouring rows into lines: (top y, x0, x1) using each group's widest run
    lines, group = [], []
    for y, x0, x1 in runs + [(None, 0, 0)]:
        if y is not None and x1 - x0 >= 0.18 * w:
            group.append((y, x0, x1))
            continue
        if group:
            _, gx0, gx1 = max(group[:max(int(h * 0.015), 3)], key=lambda r: r[2] - r[1])
            lines.append((group[0][0], gx0, gx1))
            group = []
    rails = [ln for ln in lines if ln[2] - ln[1] >= RAIL_FRAC * w]
    floor = max((ln[0] for ln in rails), default=None)    # the lowest wall-wide line: skirting / floor
    pieces = [ln for ln in lines if ln[2] - ln[1] < RAIL_FRAC * w and (floor is None or ln[0] < floor)]
    furniture, rail = None, None
    if pieces:
        # the furniture top: the highest strong line (at least 60% of the longest);
        # short fragments above it (books, vases) are ignored
        longest = max(ln[2] - ln[1] for ln in pieces)
        top = next(ln for ln in pieces if ln[2] - ln[1] >= 0.6 * longest)
        furniture = [top[1], top[2], top[0]]
        above = [ln[0] for ln in rails if ln[0] < top[0]]
        rail = max(above) if above else None   # the lowest wall-wide line above the furniture
    to_room = lambda v: int(round(v / s))  # noqa: E731
    return ([to_room(v) for v in furniture] if furniture else None,
            to_room(rail) if rail is not None else None)


def suggest_placement(img: Image.Image, orientation: str, room_type: str, cfg: dict
                      ) -> tuple[Placement | None, list[int] | None, str]:
    """Suggest where an A-ratio print hangs: centred over the furniture, a realistic size for
    the configured paper, about 20 cm above it, on plain wall. Returns (placement, furniture, note)."""
    s, texture, _strong = _analyse(img)
    h, w = texture.shape
    furniture, rail = detect_furniture(img)
    paper_cm = cfg["print"]["paper_cm"][cfg["rooms"]["frame_size"]]
    print_w_cm, print_h_cm = (max(paper_cm), min(paper_cm)) if orientation == "landscape" else paper_cm
    border_cm = cfg["frames"]["moulding_mm"] / 10 + cfg["frames"]["mount_mm"] / 10

    plain_limit = max(4.0, float(np.percentile(texture, 30)) * 2.5)
    plain = texture < plain_limit
    rail_s = rail * s if rail is not None else None

    def search(px_cm: float, cx: float, ref_top: float):
        pw, ph = print_w_cm * px_cm, print_h_cm * px_cm
        b = border_cm * px_cm
        margin = 1.5 * px_cm      # clearance around the frame (the texture blur adds about 2 cm more)
        best, best_score = None, None
        for lift_cm in np.arange(15, 70, 2.5):              # gap between furniture and frame bottom
            bottom = ref_top - lift_cm * px_cm
            top = bottom - ph - 2 * b
            if top - margin < h * 0.03:
                break
            for dx_cm in np.arange(-40, 40.1, 2.5):
                left = cx + dx_cm * px_cm - pw / 2 - b
                right = left + pw + 2 * b
                if left - margin < 0 or right + margin > w:
                    continue
                box = plain[int(top - margin):int(bottom + margin), int(left - margin):int(right + margin)]
                plain_frac = box.mean() if box.size else 0
                # 97% plain counts as clear: faint wall texture must not push the frame off-centre
                score = abs(dx_cm) * 1.0 + abs(lift_cm - 20) * 1.5 + max(0.0, 0.97 - plain_frac) * 1000
                if best_score is None or score < best_score:
                    best_score, best = score, (left + b, top + b, plain_frac, pw)
        return best

    best = None
    if furniture:
        cx = (furniture[0] + furniture[1]) / 2 * s
        ref_top = furniture[2] * s
        if rail_s is not None and rail_s < ref_top:
            ref_top = rail_s         # hang above the panelling, not just the furniture
        best = search(px_per_cm_from_furniture(furniture, room_type, cfg) * s, cx, ref_top)
        note = (f"furniture found, assumed {cfg['rooms']['furniture_width_cm'].get(room_type, 150)} cm wide "
                f"({room_type})")
    if best is None:
        # no furniture, or its scale left no room: size from the image width instead
        ref_top = min(rail_s if rail_s is not None else h * 0.72,
                      furniture[2] * s if furniture else h * 0.72)
        cx = (furniture[0] + furniture[1]) / 2 * s if furniture else w / 2
        best = search(w / cfg["rooms"]["fallback_wall_width_cm"], cx, ref_top)
        note = ("size guessed from the image width (furniture scale did not fit)" if furniture
                else "no furniture found: size guessed from the image width")
    if best is None:
        return None, furniture, "couldn't find room for the frame on the wall: drag one yourself"
    x, y, plain_frac, pw = best
    pw_room, _ = a_ratio_size(pw / s, orientation)
    placement = Placement(int(round(x / s)), int(round(y / s)), *a_ratio_size(pw_room, orientation))
    if plain_frac < 0.97:
        note += "; the wall behind the frame is not completely plain, check it"
    return placement, furniture, note


# ---------- palette ----------

def palette(img: Image.Image, k: int = 5, exclude: tuple[int, int, int, int] | None = None) -> list[list[int]]:
    """k dominant colours (k-means), most common first. exclude = a box to ignore."""
    small = img.convert("RGB")
    scale = 200 / max(small.size)
    small = small.resize((max(int(small.width * scale), 1), max(int(small.height * scale), 1)), Image.BILINEAR)
    arr = np.asarray(small, dtype=np.float32)
    keep = np.ones(arr.shape[:2], dtype=bool)
    if exclude:
        x0, y0, x1, y1 = (int(v * scale) for v in exclude)
        keep[max(y0, 0):max(y1, 0), max(x0, 0):max(x1, 0)] = False
    pixels = arr[keep].reshape(-1, 3)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5)
    cv2.setRNGSeed(0)
    _, labels, centres = cv2.kmeans(pixels, k, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
    counts = np.bincount(labels.ravel(), minlength=k)
    order = np.argsort(-counts)
    return [[int(round(c)) for c in centres[i]] for i in order]


# ---------- rendering ----------

def render_in_room(room_img: Image.Image, painting: Image.Image, placement: Placement, colour: str,
                   cfg: dict, seed: int = 0) -> Image.Image:
    """The room with the painting framed where the placement says. Returns RGB at room size.

    The painting is A-ratio centre-cropped (same as the print files) and only resized.
    """
    art = a_ratio_crop(painting.convert("RGB"))
    portrait_art = art.height > art.width
    if portrait_art != (placement.orientation == "portrait"):
        raise ValueError(f"{placement.orientation} placement used for a "
                         f"{'portrait' if portrait_art else 'landscape'} painting")
    px = scale_mm(placement, cfg)
    art = art.resize((placement.w, placement.h), Image.LANCZOS)
    moulding = cfg["frames"]["moulding_mm"] * px
    mount = round(cfg["frames"]["mount_mm"] * px)
    framed = make_frame(art, colour, moulding, mount_px=mount, seed=seed)
    border = (framed.width - placement.w) // 2
    return place_on_wall(room_img, framed, (placement.x - border, placement.y - border),
                         depth_px=cfg["frames"]["depth_mm"] * px)


# ---------- choosing rooms for a painting ----------

HERO_TYPES = ("living",)
SECOND_TYPES = ("bedroom", "hallway", "office")


def _lab(colours: list[list[int]]) -> np.ndarray:
    arr = np.array(colours, dtype=np.uint8).reshape(-1, 1, 3)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)


def palette_distance(painting_palette: list[list[int]], room_palette: list[list[int]]) -> float:
    """Average distance (Lab) from each painting colour to the nearest room colour. Lower = closer mood."""
    p, r = _lab(painting_palette), _lab(room_palette)
    return float(np.mean([np.min(np.linalg.norm(r - c, axis=1)) for c in p]))


def choose_rooms(painting: Image.Image, cfg: dict, override: list[str] | None = None,
                 rooms: list[Room] | None = None) -> tuple[Room | None, Room | None, list[str]]:
    """(hero room for images 01-02, second room for image 03, notes).

    Only rooms with a placement for the painting's orientation are used. The hero is a living
    room, image 03 a bedroom or hallway; each is the closest palette match of its kind.
    override = room ids [hero, second] chosen by hand.
    """
    rooms = load_rooms() if rooms is None else rooms
    art = a_ratio_crop(painting.convert("RGB"))
    orientation = "portrait" if art.height > art.width else "landscape"
    usable = [r for r in rooms if r.placement(orientation) and r.path.exists()]
    notes = []
    if override:                                   # chosen by hand: a flagged room is still allowed
        by_id = {r.id: r for r in usable}
        missing = [i for i in override if i not in by_id]
        if missing:
            notes.append(f"--rooms: no usable {orientation} room called {', '.join(missing)}")
        picked = [by_id[i] for i in override if i in by_id]
        return (picked[0] if picked else None), (picked[1] if len(picked) > 1 else None), notes

    usable = [r for r in usable if not r.decor_issue]   # the decor check found distorted objects
    pal = palette(art, cfg["rooms"]["palette_colours"])
    ranked = sorted(usable, key=lambda r: palette_distance(pal, r.palette))
    hero = next((r for r in ranked if r.type in HERO_TYPES), None)
    second = next((r for r in ranked if r.type in SECOND_TYPES), None)
    if hero is None:
        notes.append(f"no living room with a {orientation} placement: add one for images 01-02")
    if second is None:
        notes.append(f"no bedroom or hallway with a {orientation} placement: add one for image 03")
    return hero, second, notes


def frame_colours(hero: Room | None, second: Room | None, cfg: dict) -> tuple[str, str]:
    """Hero frame: black (the strongest thumbnail) unless the wall is dark, then white.
    Image 03: whichever of oak/white stands out more against its wall, never the hero's colour."""
    def wall_lightness(room: Room | None) -> float:
        return float(_lab(room.palette[:1])[0][0]) if room and room.palette else 200.0
    hero_colour = "black" if wall_lightness(hero) > 90 else "white"
    options = [c for c in ("oak", "white", "black") if c != hero_colour]
    second_colour = options[0] if wall_lightness(second) > 150 or options[0] != "oak" else options[1]
    return hero_colour, second_colour
