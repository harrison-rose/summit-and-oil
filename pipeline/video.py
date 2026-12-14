"""The Etsy listing video: 1080x1080 H.264, 30 fps, 11 s, no audio. No AI: Pillow frames piped to ffmpeg.

    0-3 s   push out from a 1:1 brushwork close-up to the whole painting on cream
    3-7 s   the room fades in around the painting, and the camera pulls back into the hero room
            (the same room, placement and frame colour as listing image 01)
    7-10 s  crossfades between the black, white and oak frames in that room
    10-11 s the Summit & Oil logo on cream

Every frame is a square window into a still that is rendered once, scaled by the same amount
on both axes, so the painting is never stretched; crossfades blend whole frames only, and the
RGB -> video conversion is tagged BT.709 so players show the colours as rendered. Each zoom scales
about one fixed point, so it moves like a straight dolly, with cosine easing.

ffmpeg comes from the imageio-ffmpeg package (in requirements.txt). Settings: config.toml [video].

    .venv\\Scripts\\python -m pipeline.video designs\\001-alpine-valley        (re)make one design's video
"""
from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from . import load_config
from . import rooms as R
from .brand import colours, logo
from .finish import master_image
from .frames import place_on_wall
from .listing_images import wall
from .printfiles import a_ratio_crop, to_srgb
from .room_choice import chosen
from .upscale import most_textured_box

VIDEO_NAME = "video-etsy.mp4"


class VideoError(RuntimeError):
    pass


def ease(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return 0.5 - 0.5 * math.cos(math.pi * t)


class Stage:
    """A large still and its half / quarter copies, for fast, sharp square views of any size."""

    def __init__(self, img: Image.Image, out: int):
        self.out = out
        self.levels = [(1.0, img)]
        while max(self.levels[-1][1].size) > out * 4:
            k, im = self.levels[-1]
            self.levels.append((k / 2, im.resize((im.width // 2, im.height // 2), Image.LANCZOS)))

    @property
    def size(self) -> tuple[int, int]:
        return self.levels[0][1].size

    def view(self, cx: float, cy: float, side: float) -> Image.Image:
        """The square side x side around (cx, cy), in full-size pixels, scaled to out x out."""
        k, im = next(((k, im) for k, im in reversed(self.levels) if side * k >= self.out * 1.5), self.levels[0])
        W, H = self.size
        x0 = min(max(cx - side / 2, 0), W - side)
        y0 = min(max(cy - side / 2, 0), H - side)
        # a halved level is floor(W / 2) wide, so an odd size can put the box half a pixel outside it
        box = (x0 * k, y0 * k, min((x0 + side) * k, im.width), min((y0 + side) * k, im.height))
        return im.resize((self.out, self.out), Image.LANCZOS, box=box)


def dolly(a: tuple[float, float, float], b: tuple[float, float, float], t: float) -> tuple[float, float, float]:
    """View (cx, cy, side) part-way from a to b, scaling about the one point both views share,
    with the size changing geometrically (a steady zoom speed)."""
    (ax, ay, as_), (bx, by, bs) = a, b
    side = as_ * (bs / as_) ** t
    if abs(bs - as_) < 1e-6:
        return ax + (bx - ax) * t, ay + (by - ay) * t, side
    px, py = (bx * as_ - ax * bs) / (as_ - bs), (by * as_ - ay * bs) / (as_ - bs)
    r = side / as_
    return px + (ax - px) * r, py + (ay - py) * r, side


# ---------- the stills ----------

def painting_stage(art: Image.Image, cfg: dict, out: int) -> tuple[Stage, tuple[float, float, float], tuple[float, float, float]]:
    """The painting on cream with a soft paper shadow. Returns (stage, close-up view, whole view)."""
    margin = cfg["video"]["painting_margin"]
    side = round(max(art.size) * (1 + 2 * margin))
    canvas = Image.new("RGB", (side, side), colours(cfg)["cream"])
    x, y = (side - art.width) // 2, (side - art.height) // 2
    canvas = place_on_wall(canvas, art.convert("RGBA"), (x, y), depth_px=max(art.size) * 0.004,
                           light=(0.3, 0.8), opacity=0.30)
    # the close-up: the busiest brushwork at 1:1 pixels (or 60% of a small painting)
    k = 0.25
    small = art.resize((max(int(art.width * k), 1), max(int(art.height * k), 1)), Image.BILINEAR)
    close = out if min(art.size) >= out * 1.2 else min(art.size) * 0.6
    sx, sy = most_textured_box(small, max(int(close * k), 8))
    cx = min(max(sx / k + close / 2, close / 2), art.width - close / 2) + x
    cy = min(max(sy / k + close / 2, close / 2), art.height - close / 2) + y
    return Stage(canvas, out), (cx, cy, close), (side / 2, side / 2, side)


def room_and_placement(upscaled: Image.Image, cfg: dict, override: list[str] | None
                       ) -> tuple[Image.Image, R.Placement, list[int] | None, str]:
    """The hero room (as image 01), its placement, furniture and frame colour; a plain cream wall if none."""
    hero, _second, _notes = R.choose_rooms(upscaled, cfg, override)
    art = a_ratio_crop(upscaled)
    orientation = "portrait" if art.height > art.width else "landscape"
    if hero is not None:
        colour, _ = R.frame_colours(hero, None, cfg)
        with Image.open(hero.path) as im:
            return im.convert("RGB"), hero.placement(orientation), hero.furniture, colour
    w_img, h_img = 4000, 3000
    w, h = R.a_ratio_size(w_img * (0.32 if orientation == "landscape" else 0.22), orientation)
    return wall((w_img, h_img), colours(cfg)["cream"], seed=9), R.Placement((w_img - w) // 2, int(h_img * 0.42) - h // 2, w, h), None, "black"


def room_stages(upscaled: Image.Image, art_on_screen: float, cfg: dict, out: int, override: list[str] | None
                ) -> tuple[dict[str, Stage], str, tuple[float, float, float], tuple[float, float, float]]:
    """The room with the painting framed in each colour, enlarged so the painting is drawn at least
    as sharp as it appears on screen. Returns (stage per colour, hero colour, start view, end view)."""
    room, p, furniture, hero_colour = room_and_placement(upscaled, cfg, override)
    k = max(1.0, art_on_screen / p.w)                 # only ever enlarge the room, never the painting
    if k > 1:
        room = room.resize((round(room.width * k), round(room.height * k)), Image.LANCZOS)
        p = R.Placement(round(p.x * k), round(p.y * k), *R.a_ratio_size(p.w * k, p.orientation))
        furniture = [round(v * k) for v in furniture] if furniture else None
    art = a_ratio_crop(to_srgb(upscaled))             # as listing image 01 draws it
    stages = {c: Stage(R.render_in_room(room, art, p, c, cfg, seed=0), out) for c in cfg["frames"]["colours"]}
    # start: the painting the same size and place on screen as at the end of the push-out
    pcx, pcy = p.x + p.w / 2, p.y + p.h / 2
    start = (pcx, pcy, p.w * out / art_on_screen)
    # end: a square room view with the frame about half the width, a little above centre so furniture shows
    x0, y0, x1, y1 = R.frame_box(p, cfg)
    side = min(room.width, room.height, (x1 - x0) / cfg["video"]["room_frame_frac"])
    below = (furniture[2] - y1) if furniture else (y1 - y0) * 0.3
    cy = (y0 + y1) / 2 + min(below * 0.5, side * 0.12)
    cx = min(max(pcx, side / 2), room.width - side / 2)
    cy = min(max(cy, side / 2), room.height - side / 2)
    return stages, hero_colour, start, (cx, cy, side)


def end_card(cfg: dict, out: int) -> Image.Image:
    card = Image.new("RGB", (out, out), colours(cfg)["cream"])
    mark = logo(int(out * cfg["video"]["logo_frac"]), cfg)
    card.paste(mark, ((out - mark.width) // 2, (out - mark.height) // 2), mark)
    return card


# ---------- the frames ----------

def frames(upscaled: Image.Image, cfg: dict, override: list[str] | None = None):
    """Yield every frame of the video, in order (PIL RGB images, out x out)."""
    vc = cfg["video"]
    out, fps = vc["size"], vc["fps"]
    art = a_ratio_crop(to_srgb(upscaled))
    stage1, close, whole = painting_stage(art, cfg, out)

    # 1. push out from the brushwork to the whole painting
    n1, hold = round(vc["push_s"] * fps), round(vc["push_hold_s"] * fps)
    for i in range(n1):
        yield stage1.view(*dolly(close, whole, ease((i - hold) / max(n1 - hold - 1, 1))))
    last = stage1.view(*whole)

    # 2. the room fades in around the painting, then the camera pulls back into the room
    art_on_screen = art.width * out / whole[2]
    stages, hero, start, end = room_stages(upscaled, art_on_screen, cfg, out, override)
    n2, fade = round(vc["room_s"] * fps), round(vc["room_fade_s"] * fps)
    for i in range(n2):
        img = stages[hero].view(*dolly(start, end, ease(i / (n2 - 1))))
        yield Image.blend(last, img, ease((i + 1) / fade)) if i < fade else img

    # 3. crossfades between the frame colours, starting with the hero's
    order = [hero] + [c for c in cfg["frames"]["colours"] if c != hero]
    stills = [stages[c].view(*end) for c in order]
    n3 = round(vc["frames_s"] * fps)
    steps = len(stills) - 1
    fade3 = round(vc["frame_fade_s"] * fps)
    hold3 = (n3 - steps * fade3) / len(stills)
    i = 0
    for k, still in enumerate(stills):
        for _ in range(round(hold3 * (k + 1)) - round(hold3 * k)):
            yield still; i += 1
        if k < steps:
            for j in range(fade3):
                yield Image.blend(still, stills[k + 1], ease((j + 1) / fade3)); i += 1
    for _ in range(n3 - i):
        yield stills[-1]

    # 4. the logo: the room dips to plain cream, then the logo fades in (no ghost of one over the other)
    card, n4, fade4 = end_card(cfg, out), round(vc["logo_s"] * fps), round(vc["logo_fade_s"] * fps)
    blank = Image.new("RGB", (out, out), colours(cfg)["cream"])
    for i in range(n4):
        t = (i + 1) / fade4
        if t <= 0.5:
            yield Image.blend(stills[-1], blank, ease(t * 2))
        else:
            yield Image.blend(blank, card, ease(t * 2 - 1)) if t < 1 else card


# ---------- encoding ----------

def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg
    except ImportError as e:
        raise VideoError("ffmpeg is missing: run  .venv\\Scripts\\python -m pip install -r requirements.txt") from e
    return imageio_ffmpeg.get_ffmpeg_exe()


def make_video(design: Path, cfg: dict, override: list[str] | None = None) -> Path:
    """Write design/listing-images/video-etsy.mp4 from the finished (or plain) upscale."""
    vc = cfg["video"]
    out_path = design / "listing-images" / VIDEO_NAME
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp.mp4")
    with Image.open(master_image(design / "source")) as im:
        upscaled = im.convert("RGB")
    override = override or chosen(design)       # the same room as listing image 01
    size = vc["size"]
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size}x{size}", "-r", str(vc["fps"]), "-i", "-",
           "-an", "-c:v", "libx264", "-preset", "slow", "-crf", str(vc["crf"]),
           "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-pix_fmt", "yuv420p",
           "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
           "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
           "-movflags", "+faststart", "-f", "mp4", str(tmp)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    count = 0
    try:
        for frame in frames(upscaled, cfg, override):
            proc.stdin.write(frame.convert("RGB").tobytes())
            count += 1
        proc.stdin.close()
    except BrokenPipeError:
        pass
    err = proc.stderr.read().decode(errors="replace")
    if proc.wait() != 0:
        tmp.unlink(missing_ok=True)
        raise VideoError(f"ffmpeg failed: {err.strip()[:400]}")
    mb = tmp.stat().st_size / 1e6
    if mb > vc["max_mb"]:
        tmp.unlink()
        raise VideoError(f"the video is {mb:.1f} MB (Etsy's limit is {vc['max_mb']} MB): raise crf in [video]")
    expected = round(vc["fps"] * (vc["push_s"] + vc["room_s"] + vc["frames_s"] + vc["logo_s"]))
    if count != expected:
        tmp.unlink()
        raise VideoError(f"made {count} frames, expected {expected}")
    tmp.replace(out_path)
    return out_path


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    p = make_video(Path(sys.argv[1]), load_config())
    print(f"{p} ({p.stat().st_size / 1e6:.1f} MB)")
