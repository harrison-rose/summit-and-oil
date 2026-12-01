"""Upscayl CLI wrapper and the model comparison sheet."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import CONFIG_PATH, ROOT


class UpscaleError(RuntimeError):
    pass


def upscale(src: Path, dst: Path, cfg: dict, model: str | None = None) -> Path:
    """Run upscayl-bin on one image. Returns the output path."""
    up = cfg["upscayl"]
    model = model or up["model"]
    bin_path = Path(up["bin"])
    models_dir = Path(up["models_dir"])
    if not bin_path.exists():
        raise UpscaleError(f"Upscayl not found at {bin_path} (check [upscayl] bin in config.toml)")
    if not (models_dir / f"{model}.param").exists():
        raise UpscaleError(f"Model '{model}' not found in {models_dir}")

    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(bin_path), "-i", str(src), "-o", str(dst),
        "-s", str(up.get("scale", 4)), "-m", str(models_dir), "-n", model, "-f", "png",
    ]
    # upscayl-bin prints progress bytes that are not valid cp1252, so decode leniently
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0 or not dst.exists():
        raise UpscaleError(
            f"Upscayl failed for {src.name} with {model} (exit {result.returncode}):\n"
            f"{(result.stderr or result.stdout).strip()[-1500:]}"
        )

    scale = up.get("scale", 4)
    with Image.open(src) as a, Image.open(dst) as b:
        expected = (a.width * scale, a.height * scale)
        if b.size != expected:
            raise UpscaleError(f"Upscale of {src.name} is {b.size}, expected {expected}")
    return dst


def most_textured_box(img: Image.Image, size: int) -> tuple[int, int]:
    """Top-left (x, y) of the size x size window with the highest Laplacian variance."""
    gray = np.asarray(img.convert("L"), dtype=np.float32)
    lap = cv2.Laplacian(gray, cv2.CV_32F)
    # local variance = E[x^2] - E[x]^2 over a size x size box
    mean = cv2.boxFilter(lap, -1, (size, size), normalize=True, borderType=cv2.BORDER_REFLECT)
    mean_sq = cv2.boxFilter(lap * lap, -1, (size, size), normalize=True, borderType=cv2.BORDER_REFLECT)
    var = mean_sq - mean * mean
    h, w = gray.shape
    half = size // 2
    # only consider centres where the whole window fits
    valid = np.full_like(var, -1.0)
    valid[half:h - (size - half) + 1, half:w - (size - half) + 1] = \
        var[half:h - (size - half) + 1, half:w - (size - half) + 1]
    cy, cx = np.unravel_index(int(np.argmax(valid)), valid.shape)
    return int(cx - half), int(cy - half)


def compare_models(src: Path, out_dir: Path, cfg: dict, crop: int = 700) -> Path:
    """Upscale src with every compare model and build compare.jpg from 100% crops."""
    models = cfg["upscayl"]["compare_models"]
    scale = cfg["upscayl"].get("scale", 4)
    out_dir.mkdir(parents=True, exist_ok=True)

    with Image.open(src) as im:
        original = im.convert("RGB")
    # find the textured area on the original, then map it into upscaled pixels
    ox, oy = most_textured_box(original, max(crop // scale, 16))
    x, y = ox * scale, oy * scale

    tiles = []
    for model in models:
        dst = out_dir / f"{model}.png"
        if not dst.exists():
            print(f"  upscaling with {model} ...")
            upscale(src, dst, cfg, model=model)
        else:
            print(f"  {model}: already done, reusing")
        with Image.open(dst) as up:
            tiles.append((model, up.convert("RGB").crop((x, y, x + crop, y + crop))))
    # the original, nearest-neighbour enlarged, as a reference
    ref = original.crop((ox, oy, ox + crop // scale, oy + crop // scale)).resize((crop, crop), Image.NEAREST)
    tiles.insert(0, ("original (pixels enlarged)", ref))

    gap, label_h = 20, 70
    sheet = Image.new("RGB", (len(tiles) * crop + (len(tiles) + 1) * gap, crop + label_h + 2 * gap), "#F5F1E8")
    draw = ImageDraw.Draw(sheet)
    font = _font(cfg, 30)
    for i, (name, tile) in enumerate(tiles):
        left = gap + i * (crop + gap)
        sheet.paste(tile, (left, gap))
        draw.text((left, gap + crop + 18), name, fill="#1F2A2E", font=font)
    path = out_dir / "compare.jpg"
    sheet.save(path, quality=92)
    print(f"  crop area in upscale: x={x}, y={y}, {crop}x{crop} px")
    return path


def set_model(model: str, cfg: dict) -> None:
    """Save the chosen model in config.toml, keeping the rest of the file as is."""
    models_dir = Path(cfg["upscayl"]["models_dir"])
    if not (models_dir / f"{model}.param").exists():
        available = sorted(p.stem for p in models_dir.glob("*.param"))
        raise UpscaleError(f"Unknown model '{model}'. Available: {', '.join(available)}")
    text = CONFIG_PATH.read_text(encoding="utf-8")
    new, n = re.subn(r'(?m)^model\s*=\s*"[^"]*".*$', f'model = "{model}"   # chosen with --compare-models',
                     text, count=1)
    if n != 1:
        raise UpscaleError("Could not find the 'model = ...' line in config.toml")
    CONFIG_PATH.write_text(new, encoding="utf-8")


def _font(cfg: dict, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(str(ROOT / cfg["brand"]["label_font"]), size)
    except OSError:
        return ImageFont.load_default(size)
