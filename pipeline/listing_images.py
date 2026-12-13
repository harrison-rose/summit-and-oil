"""Etsy listing images (2800x2100, sRGB JPG).

Every image uses the same A-ratio crop as the print files. Painting pixels are only scaled
(or shown 1:1), never recoloured; the one exception is the soft frame-edge shadow.

Preview all images without processing a design:
    .venv\\Scripts\\python -m pipeline.listing_images <upscaled.png> <out_dir> [--rooms hero_id,second_id]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import load_config
from . import rooms as R
from .brand import colours, draw_text, heading_font, label_font, logo, text_width
from .frames import make_frame, place_on_wall
from .printfiles import SRGB_ICC, a_ratio_crop, to_srgb
from .upscale import most_textured_box

FRAME_LABELS = {"black": "BLACK", "white": "WHITE", "oak": "OAK"}


# ---------- helpers ----------

def canvas_size(cfg: dict) -> tuple[int, int]:
    li = cfg["listing_images"]
    return li["width"], li["height"]


def save_listing_image(img: Image.Image, path: Path, cfg: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(path, "JPEG", quality=cfg["listing_images"]["jpg_quality"],
                            icc_profile=SRGB_ICC, optimize=True)
    return path


def wall(size: tuple[int, int], base: tuple[int, int, int], seed: int = 0) -> Image.Image:
    """A softly lit plain wall: light from the upper left, faint plaster grain."""
    w, h = size
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    light = 1.03 - 0.06 * (xx / w) - 0.05 * (yy / h)
    grain = Image.fromarray(rng.normal(0, 1, (h // 4, w // 4)).astype(np.float32), mode="F") \
        .resize((w, h), Image.BICUBIC)
    arr = np.asarray(base, np.float32) * light[..., None] + 1.2 * np.asarray(grain)[..., None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def art_crop(upscaled: Image.Image) -> Image.Image:
    return a_ratio_crop(to_srgb(upscaled))


def is_portrait(img: Image.Image) -> bool:
    return img.height > img.width


def fit_print(art: Image.Image, max_w: float, max_h: float) -> Image.Image:
    """The art resized (never stretched) to fit inside max_w x max_h."""
    k = min(max_w / art.width, max_h / art.height)
    return art.resize((max(round(art.width * k), 1), max(round(art.height * k), 1)), Image.LANCZOS)


def framed_size_mm(art: Image.Image, paper: str, cfg: dict) -> tuple[float, float, float]:
    """(print long side mm, moulding mm, depth mm) for a paper size."""
    long_mm = max(cfg["print"]["paper_cm"][paper]) * 10
    return long_mm, cfg["frames"]["moulding_mm"], cfg["frames"]["depth_mm"]


# ---------- 04 texture close-up ----------

def texture_closeup(upscaled: Image.Image, cfg: dict, closeup: tuple[int, int] | None = None) -> Image.Image:
    W, H = canvas_size(cfg)
    art = art_crop(upscaled)
    if art.width < W or art.height < H:
        # small source (it will also have a low-DPI warning): use 60% of the painting, enlarged
        cw = int(min(art.width, art.height * W / H) * 0.6)
        ch = int(cw * H / W)
        k = 0.25
        small = art.resize((max(int(art.width * k), 1), max(int(art.height * k), 1)), Image.BILINEAR)
        sx, sy = most_textured_box(small, max(int(min(cw, ch) * k), 8))
        x = max(0, min(int(sx / k + min(cw, ch) / 2 - cw / 2), art.width - cw))
        y = max(0, min(int(sy / k + min(cw, ch) / 2 - ch / 2), art.height - ch))
        return art.crop((x, y, x + cw, y + ch)).resize((W, H), Image.LANCZOS)
    if closeup:
        x, y = closeup
    else:
        # search on a reduced copy for speed, then map back
        k = 0.25
        small = art.resize((int(art.width * k), int(art.height * k)), Image.BILINEAR)
        sx, sy = most_textured_box(small, int(min(W, H) * k))
        cx, cy = (sx + min(W, H) * k / 2) / k, (sy + min(W, H) * k / 2) / k
        x, y = int(cx - W / 2), int(cy - H / 2)
    x = max(0, min(x, art.width - W))
    y = max(0, min(y, art.height - H))
    out = art.crop((x, y, x + W, y + H))           # 1:1 pixels

    # inset: the whole painting with the crop marked
    c = colours(cfg)
    inset = fit_print(art, W * 0.24, H * 0.24)
    k = inset.width / art.width
    d = ImageDraw.Draw(inset)
    box = [x * k, y * k, (x + W) * k - 1, (y + H) * k - 1]
    d.rectangle(box, outline=c["slate"], width=9)          # dark edge so it shows on any colour
    d.rectangle(box, outline=(255, 255, 255), width=5)
    border = 10
    framed = Image.new("RGB", (inset.width + 2 * border, inset.height + 2 * border), c["cream"])
    framed.paste(inset, (border, border))
    pos = (W - framed.width - 60, H - framed.height - 60)
    shadow = Image.new("L", out.size, 0)
    ImageDraw.Draw(shadow).rectangle([pos[0] + 8, pos[1] + 12, pos[0] + framed.width + 8,
                                      pos[1] + framed.height + 12], fill=110)
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    out = Image.composite(Image.new("RGB", out.size, (0, 0, 0)), out, shadow)
    out.paste(framed, pos)
    return out


# ---------- 05 corner detail ----------

def corner_detail(upscaled: Image.Image, cfg: dict, colour: str = "oak") -> Image.Image:
    W, H = canvas_size(cfg)
    c = colours(cfg)
    art = art_crop(upscaled)
    long_mm, moulding_mm, depth_mm = framed_size_mm(art, "A2", cfg)
    px_mm = max(art.size) / long_mm                 # 1:1 art pixels at A2
    m = moulding_mm * px_mm
    # frame corner sits at (cx, cy); everything right/below is painting at 1:1
    cx, cy = int(W * 0.22), int(H * 0.24)
    piece_w, piece_h = W - cx + 40, H - cy + 40
    piece = art.crop((0, 0, min(piece_w, art.width), min(piece_h, art.height)))
    framed = make_frame(piece, colour, m, seed=3)
    # the frame was drawn around the whole piece; only its top-left corner is in view
    bg = wall((W, H), (226, 220, 204), seed=5)
    m_px = (framed.width - piece.width) // 2       # moulding as drawn (rounded)
    out = place_on_wall(bg, framed, (cx - m_px, cy - m_px), depth_px=depth_mm * px_mm * 0.5)
    label = label_font(34, 500, cfg)
    draw_text(ImageDraw.Draw(out), (cx - m_px, int(H * 0.08)),
              f"{colour.upper()} PINE FRAME  ·  {moulding_mm} MM MOULDING", label, c["slate"], tracking=6)
    return out


# ---------- 06 frame options ----------

def frame_options(upscaled: Image.Image, cfg: dict) -> Image.Image:
    W, H = canvas_size(cfg)
    c = colours(cfg)
    art = art_crop(upscaled)
    out = wall((W, H), c["cream"], seed=6)
    gap = W * 0.035
    slot_w = (W - 4 * gap) / 3
    portrait = is_portrait(art)
    max_h = H * (0.56 if portrait else 0.42)
    long_mm, moulding_mm, depth_mm = framed_size_mm(art, "A2", cfg)
    tops = []
    for i, colour in enumerate(cfg["frames"]["colours"]):
        pr = fit_print(art, slot_w * 0.92, max_h)
        px_mm = max(pr.size) / long_mm
        framed = make_frame(pr, colour, moulding_mm * px_mm, seed=10 + i)
        x = gap + i * (slot_w + gap) + (slot_w - framed.width) / 2
        y = H * 0.47 - framed.height / 2
        out = place_on_wall(out, framed, (int(x), int(y)), depth_px=depth_mm * px_mm)
        tops.append((x + framed.width / 2, y + framed.height))
    d = ImageDraw.Draw(out)
    big, small = heading_font(64, 500, cfg), label_font(30, 400, cfg)
    for (cx, bottom), colour in zip(tops, cfg["frames"]["colours"]):
        draw_text(d, (cx, bottom + 70), FRAME_LABELS.get(colour, colour.upper()), big, c["slate"],
                  tracking=14, anchor="m")
        draw_text(d, (cx, bottom + 160), "PINE  ·  12 MM MOULDING", small, c["grey"], tracking=4, anchor="m")
    title = heading_font(54, 500, cfg)
    draw_text(d, (W / 2, H * 0.06), "FRAME OPTIONS", title, c["slate"], tracking=18, anchor="m")
    d.line([(W / 2 - 60, H * 0.06 + 90), (W / 2 + 60, H * 0.06 + 90)], fill=c["ochre"], width=3)
    return out


# ---------- 07 size guide ----------

def _sofa(d: ImageDraw.ImageDraw, x0: float, floor: float, px_cm: float, colour) -> None:
    """A simple sofa silhouette 200 cm wide, 85 cm tall."""
    w, h = 200 * px_cm, 85 * px_cm
    arm_w, seat_h, leg_h = 22 * px_cm, 45 * px_cm, 10 * px_cm
    r = 6 * px_cm
    top = floor - h
    d.rounded_rectangle([x0 + arm_w * 0.6, top, x0 + w - arm_w * 0.6, floor - leg_h - seat_h * 0.55],
                        radius=r, fill=colour)                                     # back
    d.rounded_rectangle([x0 + arm_w * 0.5, floor - leg_h - seat_h, x0 + w - arm_w * 0.5, floor - leg_h],
                        radius=r * 0.6, fill=colour)                               # seat
    for ax in (x0, x0 + w - arm_w):
        d.rounded_rectangle([ax, floor - leg_h - seat_h * 1.35, ax + arm_w, floor - leg_h],
                            radius=r, fill=colour)                                 # arms
    for lx in (x0 + arm_w * 0.4, x0 + w - arm_w * 0.4 - 3 * px_cm):
        d.rectangle([lx, floor - leg_h, lx + 3 * px_cm, floor], fill=colour)       # legs


def size_guide(upscaled: Image.Image, cfg: dict) -> Image.Image:
    W, H = canvas_size(cfg)
    c = colours(cfg)
    art = art_crop(upscaled)
    portrait = is_portrait(art)
    px_cm = W / 330                                  # the image shows 3.3 m of wall
    out = wall((W, H), c["cream"], seed=7)
    floor = H * 0.90
    d = ImageDraw.Draw(out)
    d.rectangle([0, floor, W, H], fill=(214, 205, 186))
    sofa_x = (W - 200 * px_cm) / 2
    sofa_col = (203, 205, 196)                       # quiet: the frames are the subject
    _sofa(d, sofa_x, floor, px_cm, sofa_col)

    moulding_cm = cfg["frames"]["moulding_mm"] / 10
    sizes = list(cfg["print"]["paper_cm"].items())   # A4, A3, A2
    framed_w = []
    for name, (short, long_) in sizes:
        pw, ph = (short, long_) if portrait else (long_, short)
        framed_w.append(pw + 2 * moulding_cm)
    gap_cm = 18
    total = sum(framed_w) + gap_cm * (len(sizes) - 1)
    x = W / 2 - total * px_cm / 2
    bottom = floor - 85 * px_cm - 22 * px_cm         # frames hang 22 cm above the sofa back
    lab_big, lab_small = heading_font(48, 600, cfg), label_font(28, 400, cfg)
    for i, ((name, (short, long_)), fw) in enumerate(zip(sizes, framed_w)):
        pw, ph = (short, long_) if portrait else (long_, short)
        pr = art.resize((round(pw * px_cm), round(ph * px_cm)), Image.LANCZOS)
        framed = make_frame(pr, "black", moulding_cm * px_cm, seed=20 + i)
        y = bottom - framed.height
        out = place_on_wall(out, framed, (int(x), int(y)), depth_px=2.2 * px_cm)
        d = ImageDraw.Draw(out)
        cx = x + framed.width / 2
        draw_text(d, (cx, y - 120), name, lab_big, c["slate"], tracking=8, anchor="m")
        dims = f"{pw:g} × {ph:g} cm"
        draw_text(d, (cx, y - 58), dims, lab_small, c["grey"], tracking=2, anchor="m")
        x += (fw + gap_cm) * px_cm
    draw_text(d, (W / 2, floor + 40), "SOFA  200 CM  ·  FRAMES SHOWN TO SCALE", label_font(26, 500, cfg),
              c["grey"], tracking=6, anchor="m")
    draw_text(d, (W / 2, H * 0.05), "SIZE GUIDE", heading_font(54, 500, cfg), c["slate"], tracking=18,
              anchor="m")
    return out


# ---------- 08 unframed ----------

def unframed(upscaled: Image.Image, cfg: dict) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """The print on cream with a soft paper shadow. Also returns the print's box (for checks)."""
    W, H = canvas_size(cfg)
    c = colours(cfg)
    art = art_crop(upscaled)
    pr = fit_print(art, W * 0.80, H * 0.80)
    x, y = (W - pr.width) // 2, (H - pr.height) // 2 - int(H * 0.01)
    out = wall((W, H), c["cream"], seed=8)
    rgba = pr.convert("RGBA")
    out = place_on_wall(out, rgba, (x, y), depth_px=9, light=(0.3, 0.8), opacity=0.32)
    return out, (x, y, x + pr.width, y + pr.height)


# ---------- 09 info card ----------

INFO_LINES = [
    ("PRINT ONLY", "A print of the artwork. No physical painting"),
    ("MATTE PAPER", "A4  ·  A3  ·  A2"),
    ("TRACKED UK DELIVERY", "Free, usually 2–3 working days after dispatch"),
    ("PLEXIGLASS FRAMES, READY TO HANG", "Pine frames in black, white or oak"),
]


def info_card(cfg: dict) -> Image.Image:
    W, H = canvas_size(cfg)
    c = colours(cfg)
    out = Image.new("RGB", (W, H), c["cream"])
    mark = logo(int(W * 0.17), cfg)
    out.paste(mark, ((W - mark.width) // 2, int(H * 0.08)), mark)
    d = ImageDraw.Draw(out)
    big, small = heading_font(72, 500, cfg), label_font(32, 400, cfg)
    top = H * 0.08 + mark.height + H * 0.07
    step = (H * 0.90 - top) / len(INFO_LINES)
    for i, (head, sub) in enumerate(INFO_LINES):
        y = top + i * step
        tracking = 16
        while text_width(head, big, tracking) > W * 0.86 and tracking > 4:
            tracking -= 2
        draw_text(d, (W / 2, y), head, big, c["slate"], tracking=tracking, anchor="m")
        draw_text(d, (W / 2, y + 100), sub, small, c["grey"], tracking=2, anchor="m")
        if i < len(INFO_LINES) - 1:
            ly = y + step - step * 0.18
            d.line([(W / 2 - 70, ly), (W / 2 + 70, ly)], fill=c["ochre"], width=3)
    return out


# ---------- 01-03 room shots ----------

def room_shot(upscaled: Image.Image, room: "R.Room", colour: str, frame_frac: float, cfg: dict,
              seed: int = 0, headroom: float = 1.25) -> Image.Image:
    """The room cropped to 4:3 so the frame fills frame_frac of the width.

    Only the room is enlarged; the painting and frame are drawn at the output resolution,
    so the painting stays sharp however close the crop is.
    """
    W, H = canvas_size(cfg)
    room_img = Image.open(room.path).convert("RGB")
    art = art_crop(upscaled)
    orientation = "portrait" if art.height > art.width else "landscape"
    p = room.placement(orientation)
    x0, y0, x1, y1 = R.frame_box(p, cfg)
    fw, fh = x1 - x0, y1 - y0
    crop_w = fw / frame_frac
    crop_w = max(crop_w, (fh * headroom) * W / H)      # tall portrait frames: keep the whole frame in view
    crop_w = min(crop_w, room_img.width, room_img.height * W / H)
    crop_h = crop_w * H / W
    cx = (x0 + x1) / 2
    # room views: frame slightly above centre, so the furniture shows below it.
    # close shots (the hero): frame centred; the furniture would only show as a sliver at the edge
    below = (room.furniture[2] - y1) if room.furniture else fh * 0.3
    shift = 0 if frame_frac >= 0.6 else min(below * 0.5, crop_h * 0.12)
    cy = (y0 + y1) / 2 + shift
    left = min(max(cx - crop_w / 2, 0), room_img.width - crop_w)
    top = min(max(cy - crop_h / 2, 0), room_img.height - crop_h)
    top = max(min(top, y0 - crop_h * 0.05), 0)        # never cut off the top of a tall frame
    k = W / crop_w
    bg = room_img.crop((round(left), round(top), round(left + crop_w), round(top + crop_h))) \
        .resize((W, H), Image.LANCZOS)
    w, h = R.a_ratio_size(p.w * k, orientation)
    q = R.Placement(round((p.x - left) * k), round((p.y - top) * k), w, h)
    return R.render_in_room(bg, art, q, colour, cfg, seed=seed)


def make_room_images(upscaled: Image.Image, out_dir: Path, cfg: dict,
                     override: list[str] | None = None) -> tuple[list[Path], list[str]]:
    """Images 01-03. Returns (paths written, notes such as a missing room)."""
    hero, second, notes = R.choose_rooms(upscaled, cfg, override)
    hero_colour, second_colour = R.frame_colours(hero, second, cfg)
    li = cfg["listing_images"]
    written = []
    if hero:
        written.append(save_listing_image(room_shot(upscaled, hero, hero_colour, li["hero_frame_frac"], cfg),
                                          out_dir / "01-hero.jpg", cfg))
        written.append(save_listing_image(room_shot(upscaled, hero, hero_colour, li["room_frame_frac"], cfg),
                                          out_dir / "02-room.jpg", cfg))
        notes.append(f"01-02: {hero.id}, {hero_colour} frame")
    if second:
        written.append(save_listing_image(room_shot(upscaled, second, second_colour, li["room_frame_frac"], cfg,
                                                    seed=1), out_dir / "03-second-room.jpg", cfg))
        notes.append(f"03: {second.id}, {second_colour} frame")
    return written, notes


# ---------- 10-11 landscape or portrait ----------

def orientation_options(main_up: Image.Image, other_up: Image.Image, cfg: dict) -> Image.Image:
    """Image 10: both versions framed side by side at the same paper size, landscape on the left."""
    W, H = canvas_size(cfg)
    c = colours(cfg)
    arts = sorted((art_crop(main_up), art_crop(other_up)), key=is_portrait)     # landscape first
    out = wall((W, H), c["cream"], seed=7)
    slot_w = W * 0.42
    long_px = min(slot_w * 0.88, H * 0.52)          # both prints drawn at the same size (A2) and scale
    long_mm, moulding_mm, depth_mm = framed_size_mm(arts[0], "A2", cfg)
    px_mm = long_px / long_mm
    centres = (W * 0.29, W * 0.71)
    bottoms = []
    for i, (art, cx) in enumerate(zip(arts, centres)):
        pr = fit_print(art, long_px, long_px)
        framed = make_frame(pr, "black", moulding_mm * px_mm, seed=20 + i)
        x, y = cx - framed.width / 2, H * 0.5 - framed.height / 2
        out = place_on_wall(out, framed, (int(x), int(y)), depth_px=depth_mm * px_mm)
        bottoms.append(y + framed.height)
    d = ImageDraw.Draw(out)
    big, small = heading_font(64, 500, cfg), label_font(30, 400, cfg)
    label_y = max(bottoms)
    for cx, name in zip(centres, ("LANDSCAPE", "PORTRAIT")):
        draw_text(d, (cx, label_y + 70), name, big, c["slate"], tracking=14, anchor="m")
    draw_text(d, (W / 2, label_y + 165), "SAME PAINTING  ·  SAME PRICE  ·  CHOOSE AT CHECKOUT", small, c["grey"],
              tracking=4, anchor="m")
    title = heading_font(54, 500, cfg)
    draw_text(d, (W / 2, H * 0.06), "LANDSCAPE OR PORTRAIT", title, c["slate"], tracking=18, anchor="m")
    d.line([(W / 2 - 60, H * 0.06 + 90), (W / 2 + 60, H * 0.06 + 90)], fill=c["ochre"], width=3)
    return out


def make_orientation_images(main_up: Image.Image, other_up: Image.Image, out_dir: Path, cfg: dict,
                            rooms: list[str] | None = None) -> tuple[list[Path], list[str]]:
    """Images 10 (both versions) and 11 (the other version in a room: the hero's or image 03's room
    if it has a spot for that orientation, else the best match)."""
    written = [save_listing_image(orientation_options(main_up, other_up, cfg),
                                  out_dir / "10-landscape-or-portrait.jpg", cfg)]
    orientation = "portrait" if is_portrait(art_crop(other_up)) else "landscape"
    room = None
    for rid in rooms or []:
        try:
            r = R.get_room(rid) if rid else None
        except KeyError:
            continue
        if r and r.path.exists() and r.placement(orientation):
            room = r
            break
    if room is None:
        room, _second, _ = R.choose_rooms(other_up, cfg)
    if room is None:
        return written, [f"11: no room has a {orientation} spot, so no image 11"]
    colour = R.frame_colours(room, None, cfg)[0]
    written.append(save_listing_image(room_shot(other_up, room, colour, cfg["listing_images"]["room_frame_frac"],
                                                cfg, seed=2, headroom=1.9), out_dir / f"11-{orientation}-room.jpg", cfg))
    return written, [f"11: {room.id}, {orientation} version, {colour} frame"]


# ---------- all code-only images ----------

def make_code_images(upscaled: Image.Image, out_dir: Path, cfg: dict,
                     closeup: tuple[int, int] | None = None) -> list[Path]:
    """Images 04-09 (the ones that need no room)."""
    un, _box = unframed(upscaled, cfg)
    images = {
        "04-texture.jpg": texture_closeup(upscaled, cfg, closeup),
        "05-corner.jpg": corner_detail(upscaled, cfg),
        "06-frame-options.jpg": frame_options(upscaled, cfg),
        "07-size-guide.jpg": size_guide(upscaled, cfg),
        "08-unframed.jpg": un,
        "09-info-card.jpg": info_card(cfg),
    }
    return [save_listing_image(img, out_dir / name, cfg) for name, img in images.items()]


if __name__ == "__main__":
    args = sys.argv[1:]
    override = None
    if "--rooms" in args:
        i = args.index("--rooms")
        override = args[i + 1].split(",")
        del args[i:i + 2]
    if len(args) != 2:
        print(__doc__)
        sys.exit(1)
    cfg = load_config()
    up, out = Image.open(args[0]), Path(args[1])
    paths, notes = make_room_images(up, out, cfg, override)
    for p in paths + make_code_images(up, out, cfg):
        print(p)
    for n in notes:
        print("note:", n)
