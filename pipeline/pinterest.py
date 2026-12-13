"""Pinterest pins, pinterest.md, and the gallery wall.

Per design, in designs/NNN-name/pinterest/:
    pin-room.jpg      1000x1500 (2:3): the framed print in the hero room, furniture below, small logo
    pin-artwork.jpg   1000x1500: the whole painting on cream, a 1:1 brushwork close-up, small logo
    pinterest.md      title (<= 100 characters), description (<= 500), suggested board; written by
                      Claude from listing.md and checked (no prices, no real place names)

Gallery wall (process.py --gallery 003,007,011): three of your approved designs side by side in a
living room, in designs/_gallery/003-007-011/: gallery-wall.jpg (2800x2100, an optional extra listing
image) and gallery-pin.jpg (1000x1500). Both carry the caption "Other prints sold separately".

The painting is never stretched or recoloured: the room is cropped and scaled, and each print is
drawn at the output resolution (as in listing images 01-03). Settings: config.toml [pinterest].
"""
from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, ImageDraw

from . import index as IX
from . import rooms as R
from .brand import colours, draw_text, label_font, logo
from .finish import master_image
from .frames import make_frame, place_on_wall
from .listing_images import art_crop, fit_print
from .listing_text import ListingTextError, location_for, normalise, parse, place_problems, run_claude
from .printfiles import SRGB_ICC
from .room_choice import chosen
from .themes import load_themes, theme_for
from .upscale import most_textured_box


def load_art(design: Path) -> Image.Image:
    """The design's painting as it prints: finished upscale, sRGB, A-ratio crop."""
    with Image.open(master_image(design / "source")) as im:
        return art_crop(im.convert("RGB"))


def orientation_of(img: Image.Image) -> str:
    return "portrait" if img.height > img.width else "landscape"


def save_jpg(img: Image.Image, path: Path, cfg: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(path, "JPEG", quality=cfg["pinterest"]["jpg_quality"], icc_profile=SRGB_ICC, optimize=True)
    return path


# ---------- hanging prints in a room ----------

def hang(room: R.Room, arts: list[Image.Image], colour: str, paper: str, out_size: tuple[int, int],
         frame_frac: float, cfg: dict) -> tuple[Image.Image, str]:
    """The room cropped to out_size with the prints framed side by side, centred on the room's marked
    placement, gallery_gap_mm apart and aligned on their centres. Returns (image, paper size used):
    a gallery too wide for the furniture drops to A4."""
    first = orientation_of(arts[0])
    p = room.placement(first) or room.landscape or room.portrait
    px_mm = R.scale_mm(p, cfg)
    m_mm, gap_mm = cfg["frames"]["moulding_mm"], cfg["pinterest"]["gallery_gap_mm"]
    with Image.open(room.path) as im:
        room_img = im.convert("RGB")
    max_w = ((room.furniture[1] - room.furniture[0]) * 1.05 if room.furniture else room_img.width * 0.7)

    def sizes(size_name: str) -> list[tuple[float, float]]:
        short, long_ = (v * 10 for v in cfg["print"]["paper_cm"][size_name])
        return [(long_, short) if orientation_of(a) == "landscape" else (short, long_) for a in arts]

    def total_w(sz: list[tuple[float, float]]) -> float:
        return (sum(w + 2 * m_mm for w, _ in sz) + gap_mm * (len(sz) - 1)) * px_mm

    used = paper
    if len(arts) > 1 and total_w(sizes(paper)) > max_w:
        used = "A4"
    sz = sizes(used)
    # print areas (inside the moulding) in room pixels
    cx, cy = p.x + p.w / 2, p.y + p.h / 2
    x = cx - total_w(sz) / 2
    boxes = []
    for w_mm, h_mm in sz:
        x += m_mm * px_mm
        boxes.append((x, cy - h_mm * px_mm / 2, w_mm * px_mm, h_mm * px_mm))
        x += (w_mm + m_mm + gap_mm) * px_mm
    border = m_mm * px_mm
    gx0, gx1 = boxes[0][0] - border, boxes[-1][0] + boxes[-1][2] + border
    gy0 = min(b[1] for b in boxes) - border
    gy1 = max(b[1] + b[3] for b in boxes) + border
    # the crop: the gallery fills frame_frac of the width, with room to breathe above and below
    W, H = out_size
    crop_w = max((gx1 - gx0) / frame_frac, (gy1 - gy0) * 1.6 * W / H)
    crop_w = min(crop_w, room_img.width, room_img.height * W / H)
    crop_h = crop_w * H / W
    below = (room.furniture[2] - gy1) if room.furniture else (gy1 - gy0) * 0.3
    ccy = (gy0 + gy1) / 2 + min(max(below, 0) * 0.5, crop_h * (0.22 if H > W else 0.12))
    left = min(max((gx0 + gx1) / 2 - crop_w / 2, 0), room_img.width - crop_w)
    top = min(max(ccy - crop_h / 2, 0), room_img.height - crop_h)
    k = W / crop_w
    out = room_img.crop((round(left), round(top), round(left + crop_w), round(top + crop_h))).resize((W, H), Image.LANCZOS)
    for i, (art, (bx, by, bw, _bh)) in enumerate(zip(arts, boxes)):
        w, h = R.a_ratio_size(bw * k, orientation_of(art))
        pr = art.resize((w, h), Image.LANCZOS)                       # only scaled
        framed = make_frame(pr, colour, m_mm * px_mm * k, seed=i)
        b = (framed.width - w) // 2
        out = place_on_wall(out, framed, (round((bx - left) * k) - b, round((by - top) * k) - b),
                            depth_px=cfg["frames"]["depth_mm"] * px_mm * k)
    return out, used


def badge(img: Image.Image, cfg: dict, width: int, bottom: int) -> Image.Image:
    """A small logo on a soft cream badge, centred near the bottom."""
    c = colours(cfg)
    mark = logo(width, cfg)
    pad = round(width * 0.16)
    bw, bh = mark.width + 2 * pad, mark.height + 2 * pad
    x, y = (img.width - bw) // 2, img.height - bottom - bh
    plate = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(plate).rounded_rectangle([x, y, x + bw, y + bh], radius=round(pad * 0.8), fill=(*c["cream"], 225))
    out = Image.alpha_composite(img.convert("RGBA"), plate)
    out.alpha_composite(mark, (x + pad, y + pad))
    return out.convert("RGB")


def caption(img: Image.Image, cfg: dict, size: int) -> Image.Image:
    """The small "Other prints sold separately" label, bottom right, on a cream tab."""
    c = colours(cfg)
    text = cfg["pinterest"]["gallery_caption"]
    font = label_font(size, 500, cfg)
    tw = font.getlength(text) + size * 0.15 * (len(text) - 1)
    pad = size * 0.7
    x1, y1 = img.width - size * 1.2, img.height - size * 1.2
    x0, y0 = x1 - tw - 2 * pad, y1 - size - 2 * pad
    plate = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(plate).rounded_rectangle([x0, y0, x1, y1], radius=pad * 0.6, fill=(*c["cream"], 230))
    out = Image.alpha_composite(img.convert("RGBA"), plate).convert("RGB")
    draw_text(ImageDraw.Draw(out), (x0 + pad, y0 + pad * 0.85), text, font, c["slate"], tracking=size * 0.15)
    return out


# ---------- the two pins ----------

def pin_room(art: Image.Image, cfg: dict, override: list[str] | None = None) -> Image.Image | None:
    """The framed print in the hero room (same room and frame colour as listing image 01), 2:3."""
    hero, _second, _notes = R.choose_rooms(art, cfg, override)
    if hero is None:
        return None
    colour, _ = R.frame_colours(hero, None, cfg)
    pc = cfg["pinterest"]
    img, _ = hang(hero, [art], colour, cfg["rooms"]["frame_size"], tuple(pc["pin_size"]), pc["pin_frame_frac"], cfg)
    return badge(img, cfg, pc["logo_width"], round(pc["pin_size"][1] * 0.03))


def pin_artwork(art: Image.Image, cfg: dict) -> Image.Image:
    """The whole painting on cream, a 1:1 crop of its busiest brushwork below, and the logo."""
    pc = cfg["pinterest"]
    W, H = pc["pin_size"]
    c = colours(cfg)
    out = Image.new("RGB", (W, H), c["cream"])
    margin = round(W * 0.06)
    inner = W - 2 * margin
    pr = fit_print(art, inner, H * 0.45)
    y = margin + round(H * 0.01)
    out = place_on_wall(out, pr.convert("RGBA"), ((W - pr.width) // 2, y), depth_px=6, light=(0.3, 0.8), opacity=0.3)
    y += pr.height + round(H * 0.03)
    logo_h = round(pc["logo_width"] * 0.64)
    ch = H - y - margin - logo_h - round(H * 0.03)
    cw = inner
    # the close-up, 1:1 pixels from the full-size painting (as listing image 04)
    k = 0.25
    small = art.resize((max(int(art.width * k), 1), max(int(art.height * k), 1)), Image.BILINEAR)
    side = min(cw, ch, art.width, art.height)
    sx, sy = most_textured_box(small, max(int(side * k), 8))
    cx, cy = sx / k + side / 2, sy / k + side / 2
    x0 = int(min(max(cx - cw / 2, 0), max(art.width - cw, 0)))
    y0 = int(min(max(cy - ch / 2, 0), max(art.height - ch, 0)))
    crop = art.crop((x0, y0, x0 + min(cw, art.width), y0 + min(ch, art.height)))
    out.paste(crop, ((W - crop.width) // 2, y))
    d = ImageDraw.Draw(out)
    d.rectangle([(W - crop.width) // 2 - 1, y - 1, (W + crop.width) // 2, y + crop.height], outline=c["grey"], width=1)
    mark = logo(pc["logo_width"], cfg)
    out.paste(mark, ((W - mark.width) // 2, H - margin - mark.height), mark)
    return out


def make_pins(design: Path, cfg: dict, override: list[str] | None = None) -> tuple[list[Path], list[str]]:
    """Write the design's two pins into pinterest/. Returns (paths, notes)."""
    art = load_art(design)
    override = override or chosen(design)       # the same room as listing image 01
    folder = design / "pinterest"
    paths, notes = [], []
    room = pin_room(art, cfg, override)
    if room is None:
        notes.append("pin-room.jpg skipped: no living room for this orientation")
    else:
        paths.append(save_jpg(room, folder / "pin-room.jpg", cfg))
    paths.append(save_jpg(pin_artwork(art, cfg), folder / "pin-artwork.jpg", cfg))
    return paths, notes


# ---------- pinterest.md ----------

PIN_PROMPT = """You are writing a Pinterest pin for Summit & Oil, a UK shop selling prints of mountain landscape
oil paintings on Etsy. Here is the design's Etsy listing:

{listing}

Write the pin in exactly this format and output nothing else:

## Title
<one line>

## Description
<one paragraph>

## Board
<one board name>

Rules:
- Title: {title_max} characters or fewer (count them), keyword-rich, the most-searched words first
  (e.g. "Alpine Valley Oil Painting Print | Mountain Wall Art | Cabin Decor"). Describe what is in
  the painting.
- Description: {description_max} characters or fewer (count them), warm, plain English, packed with
  search words people use on Pinterest: the scene, mountain wall art, oil painting print, the rooms
  it suits (living room, cabin, hallway, bedroom), gift ideas (nature lover, hiker, housewarming).
  Say it is an art print in A4, A3 or A2, unframed or in a black, white or oak frame.
- Board: exactly one of: {boards}.
- No prices, no currency symbols, no "sale" or "discount". Never call it hand-painted or an original
  painting: it is a print.
- {place_rule}"""


def check_pin(text: str, cfg: dict, location: str = "") -> list[str]:
    pc = cfg["pinterest"]
    sections: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            current = m.group(1).strip().lower()
            sections[current] = []
        elif current:
            sections[current].append(line)
    title = " ".join(l.strip() for l in sections.get("title", []) if l.strip())
    desc = " ".join(l.strip() for l in sections.get("description", []) if l.strip())
    board = " ".join(l.strip() for l in sections.get("board", []) if l.strip())
    problems = []
    if not title:
        problems.append("title is empty")
    elif len(title) > pc["title_max"]:
        problems.append(f"title is {len(title)} characters (max {pc['title_max']})")
    if not desc:
        problems.append("description is empty")
    elif len(desc) > pc["description_max"]:
        problems.append(f"description is {len(desc)} characters (max {pc['description_max']})")
    allowed = all_boards(cfg)
    if board not in allowed:
        problems.append(f"board \"{board}\" is not one of: {', '.join(allowed)}")
    everything = f"{title}\n{desc}"
    for word in pc["banned"]:
        if word.lower() in everything.lower():
            problems.append(f"contains \"{word}\" (not allowed)")
    if re.search(r"\bhand[- ]?painted\b", everything, re.I) or "original painting" in normalise(everything):
        problems.append("calls it hand-painted or an original painting: it is a print")
    problems += place_problems({"title": title, "description": desc}, cfg, location)
    return problems


def all_boards(cfg: dict) -> list[str]:
    """The general boards in config.toml [pinterest], plus each theme's own board."""
    return list(cfg["pinterest"]["boards"]) + [t.board for t in load_themes().values() if t.board not in cfg["pinterest"]["boards"]]


def write_pin_text(design: Path, cfg: dict) -> list[str]:
    """Write pinterest.md with Claude from listing.md. Returns problems left (empty = passed)."""
    listing_path = design / "listing.md"
    if not listing_path.exists():
        return ["no listing.md yet, so no pinterest.md"]
    listing = parse(listing_path.read_text(encoding="utf-8"))
    location = location_for(design)
    theme = theme_for(design)
    pc = cfg["pinterest"]
    places = ", ".join(cfg["listing"].get("place_names", [])[:10])
    place_rule = (f"The painting shows a real place, recorded as: {location}. You may name it, but no other real place."
                  if location else f"Never name a real place (for example {places}).")
    prompt = PIN_PROMPT.format(
        listing=f"Title: {listing['title']}\nTags: {', '.join(listing['tags'])}\n\n"
                + listing["description"].split("\nSIZES")[0].strip(),
        title_max=pc["title_max"], description_max=pc["description_max"],
        boards=(f'"{theme.board}" (this print is in the {theme.collection} collection)' if theme
                else ", ".join(f'"{b}"' for b in pc["boards"])), place_rule=place_rule)
    text, problems = "", ["no answer yet"]
    for attempt in range(cfg["listing_text"]["attempts"]):
        ask = prompt if attempt == 0 else (prompt + "\n\nYour previous answer broke these rules:\n"
                                          + "\n".join(f"- {p}" for p in problems)
                                          + "\nFix them and output the whole pin again.\n\n" + text)
        answer = run_claude(ask, cfg, tools="")
        start = answer.find("## Title")
        if start < 0:
            problems = ["the answer had no '## Title'"]
            continue
        text = answer[start:].strip() + "\n"
        problems = check_pin(text, cfg, location)
        if not problems:
            break
    if text:
        (design / "pinterest.md").write_text(text, encoding="utf-8")
    return problems


def make_pinterest(design: Path, cfg: dict, override: list[str] | None = None, text: bool = True) -> list[str]:
    """Both pins and pinterest.md for one design. Returns notes (empty = all fine)."""
    paths, notes = make_pins(design, cfg, override)
    print(f"  pins: {', '.join(p.name for p in paths)}")
    if text:
        try:
            problems = write_pin_text(design, cfg)
        except ListingTextError as e:
            problems = [f"Claude could not write it ({e})"]
        if problems:
            notes.append(f"pinterest.md: {'; '.join(problems)}")
            print(f"  WARNING: pinterest.md: {'; '.join(problems)}")
        else:
            print("  pinterest.md written and checked")
    return notes


# ---------- the gallery wall ----------

GALLERY_STATUSES = ("approved", "draft", "listed", "printshrimp")


def make_gallery(numbers: list[str], cfg: dict, override: list[str] | None = None,
                 statuses: tuple[str, ...] = GALLERY_STATUSES) -> tuple[Path, list[Path]]:
    """gallery-wall.jpg (listing size) and gallery-pin.jpg for three designs. Returns (folder, paths)."""
    if len(numbers) != 3:
        raise ValueError("a gallery wall takes exactly 3 designs, e.g. --gallery 003,007,011")
    rows = {r["number"]: r for r in IX.read_rows()}
    designs = []
    for n in numbers:
        num = f"{int(n):03d}"
        d = IX.find_design(num)
        if d is None:
            raise ValueError(f"no design {num}")
        status = rows.get(num, {}).get("status", "")
        if status not in statuses:
            raise ValueError(f"design {num} is '{status}': only your approved designs ({', '.join(statuses)}) go in a gallery")
        designs.append(d)
    arts = [load_art(d) for d in designs]
    rooms = R.load_rooms()
    if override:
        hero = next((r for r in rooms if r.id == override[0] and r.path.exists()), None)
        if hero is None:
            raise ValueError(f"no room called {override[0]}")
    else:
        hero, _s, _n = R.choose_rooms(arts[0], cfg, rooms=[r for r in rooms if r.landscape])
        if hero is None:
            raise ValueError("no living room to hang a gallery in")
    colour, _ = R.frame_colours(hero, None, cfg)
    pc, li = cfg["pinterest"], cfg["listing_images"]
    folder = IX.DESIGNS_DIR / "_gallery" / "-".join(f"{int(n):03d}" for n in numbers)
    wall_img, used = hang(hero, arts, colour, pc["gallery_size"], (li["width"], li["height"]), pc["gallery_frame_frac"], cfg)
    paths = [save_jpg(caption(wall_img, cfg, 40), folder / "gallery-wall.jpg", cfg),
             save_jpg(gallery_pin(hero, arts, colour, used, cfg), folder / "gallery-pin.jpg", cfg)]
    print(f"  {hero.id}, {colour} frames, {used} prints")
    return folder, paths


def gallery_pin(room: R.Room, arts: list[Image.Image], colour: str, paper: str, cfg: dict) -> Image.Image:
    """2:3 pin: a square room view (three prints side by side don't fit a tall crop of the room),
    the three prints in a row below it, and the logo; the caption sits on the room view."""
    pc = cfg["pinterest"]
    W, H = pc["pin_size"]
    c = colours(cfg)
    out = Image.new("RGB", (W, H), c["cream"])
    view, _ = hang(room, arts, colour, paper, (W, W), pc["gallery_pin_frame_frac"], cfg)
    out.paste(caption(view, cfg, 18), (0, 0))
    gap = round(W * 0.04)
    slot_w = (W - 4 * gap) / 3
    logo_h = round(pc["logo_width"] * 0.64)
    row_top = W + gap
    slot_h = H - row_top - gap * 2 - logo_h - gap
    for i, art in enumerate(arts):
        pr = fit_print(art, slot_w, slot_h)
        x = round(gap + i * (slot_w + gap) + (slot_w - pr.width) / 2)
        y = round(row_top + (slot_h - pr.height) / 2)
        out = place_on_wall(out, pr.convert("RGBA"), (x, y), depth_px=4, light=(0.3, 0.8), opacity=0.3)
    mark = logo(pc["logo_width"], cfg)
    out.paste(mark, ((W - mark.width) // 2, H - gap - mark.height), mark)
    return out


def add_to_listings(numbers: list[str], wall: Path, cfg: dict) -> list[str]:
    """Copy gallery-wall.jpg into each design's listing-images as 10-gallery-wall.jpg, if Etsy has room
    for it and still one free photo slot (kept for a real photo of a test print)."""
    import shutil
    e = cfg["etsy"]
    notes = []
    for n in numbers:
        d = IX.find_design(f"{int(n):03d}")
        li = d / "listing-images"
        old = list(li.glob("*-gallery-wall.jpg"))
        others = [p for p in li.glob("*.jpg") if p not in old]
        target = li / f"{len(others) + 1:02d}-gallery-wall.jpg"     # after the design's own photos (10 or 12)
        if len(others) + 1 > e["max_photos"] - e["keep_free_photos"]:
            notes.append(f"{d.name}: not added, it has {len(others)} photos and Etsy allows {e['max_photos']} "
                         f"(keeping {e['keep_free_photos']} free)")
            continue
        for p in old:
            p.unlink()
        shutil.copy2(wall, target)
        notes.append(f"{d.name}: added as {target.name} ({len(others) + 1} of {e['max_photos']} photos)")
    return notes
