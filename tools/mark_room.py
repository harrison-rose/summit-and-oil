"""Mark where the print hangs in a room photo, and save the room to assets/rooms/rooms.json.

    .venv\\Scripts\\python tools\\mark_room.py assets\\rooms\\living-sage-01.png

In the window:
    The window opens with a suggested placement: centred over the furniture,
    a realistic A2 size, on plain wall.
    Enter           yes: save it
    Esc             no: quit without saving
    a               suggest again (after adjusting)
    drag            draw the print area yourself (locked to the A ratio)
    arrow keys      nudge          + / -    bigger / smaller
    o               switch landscape / portrait placement (a room can have both)
    f               change the preview frame colour
    x               clear the current placement
    (closing the window also offers to save)
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import ROOT, load_config  # noqa: E402
from pipeline import rooms as R  # noqa: E402
from pipeline.frames import FRAME_COLOURS  # noqa: E402
from pipeline.printfiles import A_RATIO, a_ratio_crop  # noqa: E402
from pipeline.upscale import UpscaleError, upscale  # noqa: E402

WINDOW = "mark room"
MAX_VIEW = (1500, 900)
KEY_LEFT, KEY_UP, KEY_RIGHT, KEY_DOWN = 2424832, 2490368, 2555904, 2621440
MIN_SIZE = (2800, 2100)


# ---------- preparing the room image ----------

def prepare_room(src: Path, cfg: dict) -> Path:
    """Make sure the room lives in assets/rooms/ and is at least listing-image size.

    Small images are upscaled with Upscayl; the original is kept in assets/rooms/originals/.
    """
    src = src.resolve()
    R.ROOMS_DIR.mkdir(parents=True, exist_ok=True)
    dst = R.ROOMS_DIR / f"{src.stem}.png"
    with Image.open(src) as im:
        size = im.size
    if size[0] >= MIN_SIZE[0] and size[1] >= MIN_SIZE[1]:
        if src != dst:
            with Image.open(src) as im:
                im.convert("RGB").save(dst)
            if src.parent == R.ROOMS_DIR:   # e.g. a .jpg saved into assets/rooms: keep it in originals/
                (R.ROOMS_DIR / "originals").mkdir(exist_ok=True)
                shutil.move(src, R.ROOMS_DIR / "originals" / src.name)
            print(f"Saved {dst.relative_to(ROOT)}")
        return dst

    originals = R.ROOMS_DIR / "originals"
    originals.mkdir(exist_ok=True)
    kept = originals / src.name
    if src != kept:
        shutil.copy2(src, kept) if src.parent != R.ROOMS_DIR else shutil.move(src, kept)
    model = cfg["rooms"]["upscale_model"]
    print(f"Room is {size[0]}x{size[1]}, smaller than {MIN_SIZE[0]}x{MIN_SIZE[1]}: upscaling with "
          f"{model} (original kept in {kept.relative_to(ROOT)}) ...")
    tmp = R.ROOMS_DIR / f"{src.stem}.upscaling.png"
    upscale(kept, tmp, cfg, model=model)
    with Image.open(tmp) as up:
        # shrink back so the room is comfortably above listing size, not 4x huge
        factor = 1.15 / min(up.width / MIN_SIZE[0], up.height / MIN_SIZE[1])
        factor = min(factor, 1.0)
        up.convert("RGB").resize((round(up.width * factor), round(up.height * factor)), Image.LANCZOS).save(dst)
    tmp.unlink()
    print(f"Saved {dst.relative_to(ROOT)}")
    return dst


def default_painting() -> Path | None:
    for folder in (ROOT / "inbox", ROOT / "designs"):
        for p in sorted(folder.rglob("*")):
            if p.suffix.lower() in {".png", ".jpg", ".jpeg"} and "_model-compare" not in p.parts:
                return p
    return None


def preview_art(painting: Image.Image, orientation: str) -> Image.Image:
    """A-ratio art in the wanted orientation; a centre crop of the painting if it doesn't match."""
    art = a_ratio_crop(painting)
    if (art.height > art.width) == (orientation == "portrait"):
        return art
    if orientation == "portrait":
        w = round(art.height / A_RATIO)
        return art.crop(((art.width - w) // 2, 0, (art.width - w) // 2 + w, art.height))
    h = round(art.width / A_RATIO)
    return art.crop((0, (art.height - h) // 2, art.width, (art.height - h) // 2 + h))


# ---------- the window ----------

class Marker:
    def __init__(self, room_img: Image.Image, painting: Image.Image, cfg: dict,
                 existing: R.Room | None = None, room_type: str = "other"):
        self.room = room_img.convert("RGB")
        self.cfg = cfg
        self.room_type = room_type
        self.suggested: dict[str, R.Placement | None] = {}
        self.notes: dict[str, str] = {}
        self.furniture, _rail = R.detect_furniture(self.room)
        self.s = min(MAX_VIEW[0] / self.room.width, MAX_VIEW[1] / self.room.height, 1.0)
        self.view = self.room.resize((round(self.room.width * self.s), round(self.room.height * self.s)),
                                     Image.LANCZOS)
        small = painting.convert("RGB")
        small.thumbnail((900, 900), Image.LANCZOS)
        self.art = {o: preview_art(small, o) for o in ("landscape", "portrait")}
        self.placements: dict[str, R.Placement | None] = {
            "landscape": existing.landscape if existing else None,
            "portrait": existing.portrait if existing else None,
        }
        self.orientation = "landscape" if self.placements["landscape"] or not self.placements["portrait"] \
            else "portrait"
        self.colours = list(FRAME_COLOURS)
        self.colour = 0
        self.drag_start: tuple[int, int] | None = None
        self.visited = {self.orientation}
        if not any(self.placements.values()):
            self.apply_suggestion()

    def suggestion(self, orientation: str) -> R.Placement | None:
        if orientation not in self.suggested:
            p, _f, note = R.suggest_placement(self.room, orientation, self.room_type, self.cfg)
            self.suggested[orientation], self.notes[orientation] = p, note
        return self.suggested[orientation]

    def apply_suggestion(self):
        self.placements[self.orientation] = self.suggestion(self.orientation)

    def is_suggested(self) -> bool:
        p = self.placements[self.orientation]
        return p is not None and p == self.suggested.get(self.orientation)

    # placements are stored in room pixels; the window shows them scaled by self.s
    def _to_view(self, p: R.Placement) -> R.Placement:
        w, h = R.a_ratio_size(p.w * self.s, p.orientation)
        return R.Placement(round(p.x * self.s), round(p.y * self.s), w, h)

    def _view_point_to_room(self, x: int, y: int) -> tuple[int, int]:
        return round(x / self.s), round(y / self.s)

    def on_mouse(self, event, x, y, flags, _param):
        if event == cv2.EVENT_LBUTTONDOWN:
            self.drag_start = self._view_point_to_room(x, y)
        elif event in (cv2.EVENT_MOUSEMOVE, cv2.EVENT_LBUTTONUP) and self.drag_start:
            end = self._view_point_to_room(x, y)
            if abs(end[0] - self.drag_start[0]) > 8:
                self.placements[self.orientation] = R.placement_from_drag(self.drag_start, end, self.orientation)
            if event == cv2.EVENT_LBUTTONUP:
                self.drag_start = None

    def nudge(self, dx: int, dy: int):
        p = self.placements[self.orientation]
        if p:
            step = max(round(2 / self.s), 1)
            self.placements[self.orientation] = R.Placement(p.x + dx * step, p.y + dy * step, p.w, p.h)

    def resize(self, factor: float):
        p = self.placements[self.orientation]
        if p:
            w, h = R.a_ratio_size(p.w * factor, self.orientation)
            cx, cy = p.x + p.w / 2, p.y + p.h / 2
            self.placements[self.orientation] = R.Placement(round(cx - w / 2), round(cy - h / 2), w, h)

    def problems(self) -> list[str]:
        p = self.placements[self.orientation]
        return R.check_placement(p, self.room.size, self.cfg, self.furniture, self.room_type) if p else []

    def render(self) -> np.ndarray:
        img = self.view
        p = self.placements[self.orientation]
        if p:
            img = R.render_in_room(img, self.art[self.orientation], self._to_view(p),
                                   self.colours[self.colour], self.cfg)
        bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        other = "portrait" if self.orientation == "landscape" else "landscape"
        state = "SUGGESTED" if self.is_suggested() else ("your placement" if p else "no placement")
        lines = [
            f"{self.orientation.upper()}: {state}  |  {other}: "
            f"{'set' if self.placements[other] else 'none'}  |  frame preview: {self.colours[self.colour]}",
            "Enter = yes, save   Esc = no, quit   adjust: drag / arrows / +- size   a = suggest again   "
            "o = orientation   f = frame   x = clear",
        ]
        if self.is_suggested() and self.notes.get(self.orientation):
            lines.append(f"({self.notes[self.orientation]})")
        elif not p and self.suggested.get(self.orientation, 1) is None:
            lines.append(f"! no suggestion: {self.notes.get(self.orientation, '')}")
        lines += [f"! {msg}" for msg in self.problems()]
        # dark band behind the text (one text pass: outline + fill don't line up in OpenCV)
        band = 12 + 26 * len(lines)
        bgr[:band] = (bgr[:band] * 0.35).astype(np.uint8)
        y = 26
        for line in lines:
            colour = (90, 90, 255) if line.startswith("!") else (255, 255, 255)
            cv2.putText(bgr, line, (12, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, colour, 1, cv2.LINE_AA)
            y += 26
        return bgr

    def run(self) -> str:
        """Show the window. Returns 'accept' (Enter), 'closed' (window X) or 'quit' (Esc)."""
        cv2.namedWindow(WINDOW, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(WINDOW, self.on_mouse)
        try:
            while True:
                cv2.imshow(WINDOW, self.render())
                key = cv2.waitKeyEx(30)
                if key == 27:
                    return "quit"
                if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                    return "closed"
                if key in (13, 10):
                    if any(self.placements.values()):
                        return "accept"
                    print("Draw a placement first (drag on the wall).")
                elif key in (KEY_LEFT, KEY_RIGHT, KEY_UP, KEY_DOWN):
                    self.nudge(*{KEY_LEFT: (-1, 0), KEY_RIGHT: (1, 0), KEY_UP: (0, -1), KEY_DOWN: (0, 1)}[key])
                elif key in (ord("+"), ord("=")):
                    self.resize(1.02)
                elif key in (ord("-"), ord("_")):
                    self.resize(1 / 1.02)
                elif key == ord("o"):
                    self.orientation = "portrait" if self.orientation == "landscape" else "landscape"
                    if self.orientation not in self.visited and not self.placements[self.orientation]:
                        self.apply_suggestion()    # first visit: start from a suggestion
                    self.visited.add(self.orientation)
                elif key == ord("a"):
                    self.apply_suggestion()
                elif key == ord("f"):
                    self.colour = (self.colour + 1) % len(self.colours)
                elif key == ord("x"):
                    self.placements[self.orientation] = None
        finally:
            cv2.destroyAllWindows()


# ---------- questions ----------

def ask(prompt: str, default: str = "") -> str:
    answer = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    return answer or default


def ask_room_details(room_id: str, existing: R.Room | None) -> tuple[str, list[str]]:
    guess = existing.type if existing else next((t for t in R.ROOM_TYPES if room_id.startswith(t)), "living")
    while True:
        rtype = ask(f"Room type ({', '.join(R.ROOM_TYPES)})", guess).lower()
        if rtype in R.ROOM_TYPES:
            break
        print(f"  Please type one of: {', '.join(R.ROOM_TYPES)}")
    default_tags = ", ".join(existing.tags) if existing else ""
    tags = ask("Mood tags, comma separated (e.g. sage-oak-warm, alpine, green-gold)", default_tags)
    return rtype, [t.strip().lower() for t in tags.split(",") if t.strip()]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("room", type=Path, help="room image (put it in assets/rooms/)")
    ap.add_argument("--painting", type=Path, help="painting to preview (default: first one in inbox/)")
    args = ap.parse_args()
    cfg = load_config()

    if not args.room.exists():
        print(f"Not found: {args.room}")
        return 1
    painting_path = args.painting or default_painting()
    if painting_path is None:
        print("No painting to preview with: put one in inbox/ or pass --painting.")
        return 1

    try:
        room_path = prepare_room(args.room, cfg)
    except UpscaleError as e:
        print(f"ERROR: {e}")
        return 1
    room_id = room_path.stem
    existing = next((r for r in R.load_rooms() if r.id == room_id), None)
    if existing:
        print(f"'{room_id}' is already in rooms.json: its placements are loaded so you can adjust them.")

    room_type = existing.type if existing else next((t for t in R.ROOM_TYPES if room_id.startswith(t)), "other")
    print("Finding the wall and furniture ...")
    marker = Marker(Image.open(room_path), Image.open(painting_path), cfg, existing, room_type)
    if existing and marker.problems():
        print("Your saved placement has a warning (shown in red): press a in the window for a suggestion.")
    print(__doc__.split("In the window:")[1])
    result = marker.run()
    if result == "closed" and any(marker.placements.values()):
        if ask("Window closed. Save the placement you drew? y/n", "y").lower() != "y":
            result = "quit"
    elif result == "closed":
        result = "quit"
    if result == "quit":
        print("Quit without saving.")
        return 0

    print("\n" + "=" * 60)
    for orientation, p in marker.placements.items():
        if p:
            for msg in R.check_placement(p, marker.room.size, cfg, marker.furniture, room_type):
                print(f"WARNING ({orientation}): {msg}. Saved anyway; run again to adjust.")

    # save the placement straight away, so nothing is lost if the questions below are skipped
    main_p = marker.placements["landscape"] or marker.placements["portrait"]
    room = R.Room(
        id=room_id,
        file=room_path.relative_to(R.ROOMS_DIR).as_posix(),
        type=room_type,
        tags=existing.tags if existing else [],
        palette=R.palette(marker.room, cfg["rooms"]["palette_colours"], R.frame_box(main_p, cfg)),
        landscape=marker.placements["landscape"],
        portrait=marker.placements["portrait"],
        furniture=marker.furniture,
    )
    R.save_room(room)
    print(f"Placement saved to {R.ROOMS_JSON.relative_to(ROOT)} "
          f"({', '.join(o for o, p in marker.placements.items() if p)}).")
    print("Two quick questions to finish (press Enter to accept the [default]):")

    room.type, room.tags = ask_room_details(room_id, room if (existing or room.type != "other") else None)
    R.save_room(room)
    print(f"Done: '{room_id}' saved (type {room.type}; tags {', '.join(room.tags) or 'none'}).")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
