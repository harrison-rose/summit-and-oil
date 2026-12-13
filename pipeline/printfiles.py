"""PrintShrimp print files: A-ratio centre crop, A4/A3/A2 at 300 DPI, sRGB JPG."""
from __future__ import annotations

import io
import math
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageCms

A_RATIO = math.sqrt(2)  # 1.414...
CM_PER_INCH = 2.54

_SRGB = ImageCms.createProfile("sRGB")
SRGB_ICC = ImageCms.ImageCmsProfile(_SRGB).tobytes()


@dataclass
class PrintFile:
    size: str
    path: Path
    pixels: tuple[int, int]
    effective_dpi: float
    warning: str | None


def is_portrait(img: Image.Image) -> bool:
    return img.height > img.width


def to_srgb(img: Image.Image) -> Image.Image:
    """RGB image in sRGB. Converts from an embedded profile if there is one, else assumes sRGB."""
    icc = img.info.get("icc_profile")
    if icc:
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            converted = ImageCms.profileToProfile(img.convert("RGB"), src, _SRGB, outputMode="RGB")
            if converted is not None:
                return converted
        except (ImageCms.PyCMSError, OSError):
            pass  # unreadable profile: fall back to treating it as sRGB
    return img.convert("RGB")


def a_ratio_box(width: int, height: int) -> tuple[int, int, int, int]:
    """Largest centred box with long:short = 1.414 (orientation kept)."""
    long_side, short_side = max(width, height), min(width, height)
    if long_side / short_side > A_RATIO:
        crop_long, crop_short = round(short_side * A_RATIO), short_side
    else:
        crop_long, crop_short = long_side, round(long_side / A_RATIO)
    cw, ch = (crop_long, crop_short) if width >= height else (crop_short, crop_long)
    left, top = (width - cw) // 2, (height - ch) // 2
    return left, top, left + cw, top + ch


def a_ratio_crop(img: Image.Image) -> Image.Image:
    return img.crop(a_ratio_box(img.width, img.height))


def make_print_files(upscaled: Path | Image.Image, out_dir: Path, cfg: dict, suffix: str = "") -> list[PrintFile]:
    """Write A4.jpg, A3.jpg, A2.jpg into out_dir (A4-portrait.jpg ... with suffix "-portrait").
    Returns one PrintFile per size."""
    pcfg = cfg["print"]
    dpi, min_dpi = pcfg["dpi"], pcfg["min_effective_dpi"]
    img = Image.open(upscaled) if isinstance(upscaled, Path) else upscaled
    img = to_srgb(img)
    crop = a_ratio_crop(img)
    portrait = is_portrait(crop)
    crop_long = max(crop.size)

    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for size, (long_px, short_px) in pcfg["sizes"].items():
        target = (short_px, long_px) if portrait else (long_px, short_px)
        paper_long_in = max(pcfg["paper_cm"][size]) / CM_PER_INCH
        eff = crop_long / paper_long_in
        warning = None
        if eff < min_dpi:
            warning = (f"{size}: only {eff:.0f} effective DPI from the source "
                       f"(below {min_dpi}); the print may look soft")
        path = out_dir / f"{size}{suffix}.jpg"
        crop.resize(target, Image.LANCZOS).save(
            path, "JPEG", quality=pcfg["jpg_quality"], dpi=(dpi, dpi),
            icc_profile=SRGB_ICC, subsampling=0, optimize=True,
        )
        results.append(PrintFile(size, path, target, eff, warning))
    return results
