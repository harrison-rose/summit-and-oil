"""Landscape AND portrait: the second orientation of a painting, made by extending it.

A landscape painting's centre square is kept pixel for pixel, and OpenAI paints new sky above it and
new foreground below it to make it tall; a portrait painting gets new sides to make it wide. The
kept centre is pasted back over OpenAI's result with a soft edge, so the part of the painting
buyers see in both versions is identical.

The second version lives in source/other/ (original.png, upscaled-4x.png, finished-4x.png,
finish-compare.jpg). A design that has it is offered in both orientations: print files
A4-landscape.jpg / A4-portrait.jpg ..., Etsy sizes "A4 Landscape" / "A4 Portrait" ..., and listing
photos 10 (the two side by side) and 11 (the other version in a room).

    python -m pipeline.orientations designs/NNN-name     make source/other/ for one design (costs ~£0.07)
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import load_config
from . import openai_paint as OP
from .printfiles import a_ratio_crop

OTHER = "other"
CANVAS = {"portrait": (1024, 1536), "landscape": (1536, 1024)}
SQUARE = 1024


def other_dir(design: Path) -> Path:
    return design / "source" / OTHER


def has_both(design: Path) -> bool:
    """True if the design is offered in landscape and portrait."""
    return (other_dir(design) / "original.png").exists()


def orientation_of(img: Image.Image) -> str:
    return "portrait" if img.height > img.width else "landscape"


def flip(orientation: str) -> str:
    return "landscape" if orientation == "portrait" else "portrait"


def source_original(design: Path) -> Path:
    found = sorted((design / "source").glob("original.*"))
    if not found:
        raise FileNotFoundError(f"{design.name}: no source/original.*")
    return found[0]


def _centre_square(art: Image.Image) -> Image.Image:
    """The largest centred square, at SQUARE px (the painting's native size for a 1536x1024 original)."""
    s = min(art.size)
    left, top = (art.width - s) // 2, (art.height - s) // 2
    sq = art.crop((left, top, left + s, top + s))
    return sq if s == SQUARE else sq.resize((SQUARE, SQUARE), Image.LANCZOS)


def canvas_and_mask(art: Image.Image, to: str) -> tuple[Image.Image, Image.Image, tuple[int, int]]:
    """(image to send, mask, where the square sits). The empty bands are filled with a blurred mirror
    of the painting's edge so the model has colour to work from; the mask marks them transparent."""
    W, H = CANVAS[to]
    sq = _centre_square(art)
    pos = ((W - SQUARE) // 2, (H - SQUARE) // 2)
    canvas = Image.new("RGB", (W, H))
    canvas.paste(sq, pos)
    if to == "portrait":                                    # bands above and below
        band = pos[1]
        top = sq.crop((0, 0, SQUARE, band)).transpose(Image.FLIP_TOP_BOTTOM)
        bottom = sq.crop((0, SQUARE - band, SQUARE, SQUARE)).transpose(Image.FLIP_TOP_BOTTOM)
        canvas.paste(top.filter(ImageFilter.GaussianBlur(24)), (0, 0))
        canvas.paste(bottom.filter(ImageFilter.GaussianBlur(24)), (0, pos[1] + SQUARE))
    else:                                                   # bands left and right
        band = pos[0]
        left = sq.crop((0, 0, band, SQUARE)).transpose(Image.FLIP_LEFT_RIGHT)
        right = sq.crop((SQUARE - band, 0, SQUARE, SQUARE)).transpose(Image.FLIP_LEFT_RIGHT)
        canvas.paste(left.filter(ImageFilter.GaussianBlur(24)), (0, 0))
        canvas.paste(right.filter(ImageFilter.GaussianBlur(24)), (pos[0] + SQUARE, 0))
    mask = Image.new("RGBA", (W, H), (0, 0, 0, 0))          # transparent = paint here
    ImageDraw.Draw(mask).rectangle((pos[0], pos[1], pos[0] + SQUARE - 1, pos[1] + SQUARE - 1),
                                   fill=(0, 0, 0, 255))
    return canvas, mask, pos


def paste_back(result: Image.Image, art: Image.Image, to: str, feather: int) -> Image.Image:
    """The kept square pasted over the model's result, fading out over `feather` px at the edges
    that meet new paint (the other two edges are the picture's own edges)."""
    W, H = CANVAS[to]
    result = result.convert("RGB")
    if result.size != (W, H):
        result = result.resize((W, H), Image.LANCZOS)
    sq = _centre_square(art)
    pos = ((W - SQUARE) // 2, (H - SQUARE) // 2)
    alpha = Image.new("L", (SQUARE, SQUARE), 255)
    d = ImageDraw.Draw(alpha)
    for i in range(feather):
        v = round(255 * (i + 1) / (feather + 1))
        if to == "portrait":
            d.line([(0, i), (SQUARE, i)], fill=v)
            d.line([(0, SQUARE - 1 - i), (SQUARE, SQUARE - 1 - i)], fill=v)
        else:
            d.line([(i, 0), (i, SQUARE)], fill=v)
            d.line([(SQUARE - 1 - i, 0), (SQUARE - 1 - i, SQUARE)], fill=v)
    result.paste(sq, pos, alpha)
    return result


def extend(art: Image.Image, to: str, cfg: dict, label: str, client=None) -> tuple[Image.Image, float]:
    """The painting reframed to orientation `to`. Returns (image, cost in £). Checks the budget first
    and logs the call in the OpenAI cost log, like painting a photo."""
    oc, xc = cfg["openai_paint"], cfg["orientations"]
    OP.check_budget(1, oc)
    canvas, mask, _pos = canvas_and_mask(art, to)
    where = xc["portrait_bands"] if to == "portrait" else xc["landscape_bands"]
    prompt = xc["extend_prompt"].format(bands=where).strip()
    if client is None:
        try:
            from openai import OpenAI
        except ImportError as e:
            raise OP.OpenAIPaintError("the openai package is missing: run  .venv\\Scripts\\python -m pip "
                                      "install -r requirements.txt") from e
        client = OpenAI(api_key=OP.api_key(), timeout=600, max_retries=2)
    size = f"{CANVAS[to][0]}x{CANVAS[to][1]}"
    try:
        resp = client.images.edit(model=oc["model"], prompt=prompt, size=size, quality=oc["quality"], n=1,
                                  image=[("painting.png", OP.png_bytes(canvas), "image/png")],
                                  mask=("mask.png", OP.png_bytes(mask), "image/png"))
    except Exception as e:  # noqa: BLE001 - openai's errors: report them plainly
        if type(e).__module__.startswith("openai"):
            raise OP.OpenAIPaintError(f"OpenAI refused the request: {e}") from e
        raise
    u = OP.usage_dict(getattr(resp, "usage", None))
    gbp = OP.cost_gbp(u, oc)
    OP.log_cost(Path(f"{label} ({to} version)"), oc, size, 1, u, gbp)
    data = [d for d in (resp.data or []) if d.b64_json]
    if not data:
        raise OP.OpenAIPaintError("OpenAI returned no image")
    import base64
    with Image.open(io.BytesIO(base64.b64decode(data[0].b64_json))) as im:
        result = im.convert("RGB")
    return paste_back(result, art, to, xc["feather_px"]), gbp


def make_other(design: Path, cfg: dict, label: str | None = None, client=None) -> tuple[Path, float]:
    """Write source/other/original.png: the painting in the other orientation, A-ratio cropped.
    Returns (path, cost in £)."""
    with Image.open(source_original(design)) as im:
        art = a_ratio_crop(im.convert("RGB"))
    to = flip(orientation_of(art))
    img, gbp = extend(art, to, cfg, label or design.name, client)
    out = other_dir(design)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "original.png"
    a_ratio_crop(img).save(path)
    return path, gbp


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    p, cost = make_other(Path(sys.argv[1]), load_config())
    print(f"{p}  (£{cost:.3f})")
