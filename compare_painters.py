"""Side-by-side test: OpenAI vs Google Nano Banana, same photo, same prompt, same style reference.

    python compare_painters.py                       every photo in photos\\ (max 3), OpenAI + Gemini
    python compare_painters.py photos\\a.jpg photos\\b.jpg
    python compare_painters.py --gemini-models gemini-nano-banana-2.1 gemini-3-pro-image
    python compare_painters.py --only gemini         skip OpenAI (e.g. you already have its result)

Both providers get what [openai_paint] in config.toml says (prompt, style reference, photo size limit,
landscape/portrait shape); see pipeline/gemini_paint.py. OpenAI runs through the normal paint() so its
cost is logged and the monthly budget applies. Nothing here touches the main pipeline or designs/.

Output, in tmp/compare/<time>/<photo>/: photo.jpg, openai.png, <gemini model>.png (full size, uncropped),
comparison.jpg (all side by side) and crops.jpg (a 1:1 centre crop of each, to judge brushwork and sharpness).
Keys: OPENAI_API_KEY and GEMINI_API_KEY (see README).
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from pipeline import ROOT, load_config
from pipeline import gemini_paint as GP
from pipeline import openai_paint as OP

EXTS = {".jpg", ".jpeg", ".png", ".webp", ".jfif"}


def label_strip(img: Image.Image, text: str, h: int = 44) -> Image.Image:
    out = Image.new("RGB", (img.width, img.height + h), "white")
    out.paste(img, (0, h))
    try:
        font = ImageFont.truetype(str(ROOT / "assets/fonts/Inter[opsz,wght].ttf"), 26)
    except OSError:
        font = ImageFont.load_default()
    ImageDraw.Draw(out).text((12, 8), text, fill="black", font=font)
    return out


def side_by_side(items: list[tuple[str, Image.Image]], height: int) -> Image.Image:
    tiles = []
    for name, im in items:
        im = im.resize((round(im.width * height / im.height), height), Image.LANCZOS)
        tiles.append(label_strip(im, name))
    sheet = Image.new("RGB", (sum(t.width for t in tiles) + 8 * (len(tiles) - 1), tiles[0].height), "white")
    x = 0
    for t in tiles:
        sheet.paste(t, (x, 0))
        x += t.width + 8
    return sheet


def centre_crop(im: Image.Image, frac: float, ref_w: int) -> Image.Image:
    """The same centre region (fraction of the picture) of each image, scaled to a common width so
    every crop shows the same part of the scene at the same size."""
    w, h = im.size
    cw, ch = round(w * frac), round(h * frac)
    c = im.crop(((w - cw) // 2, (h - ch) // 2, (w + cw) // 2, (h + ch) // 2))
    return c.resize((ref_w, round(ref_w * ch / cw)), Image.LANCZOS)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("photos", nargs="*", type=Path, help="photos to paint (default: first 3 in photos\\)")
    ap.add_argument("--only", choices=["openai", "gemini"], help="run just one provider")
    ap.add_argument("--gemini-models", nargs="+", help="Gemini model ids (default: [gemini_paint] model)")
    ap.add_argument("--gemini-size", help="1K, 2K or 4K (default: [gemini_paint] image_size)")
    args = ap.parse_args()
    cfg = load_config()
    if args.gemini_size:
        cfg["gemini_paint"]["image_size"] = args.gemini_size
    photos = args.photos or sorted(p for p in (ROOT / "photos").iterdir() if p.suffix.lower() in EXTS)[:3]
    if not photos:
        print("No photos: put some in photos\\ or pass paths.")
        return 1
    models = args.gemini_models or [cfg["gemini_paint"]["model"]]
    out_root = ROOT / "tmp" / "compare" / datetime.now().strftime("%Y%m%d-%H%M%S")
    print(f"Comparing on {len(photos)} photo(s) -> {out_root}")
    failures = 0
    for photo in photos:
        d = out_root / photo.stem
        d.mkdir(parents=True, exist_ok=True)
        src = OP.load_photo(photo, cfg["openai_paint"]["max_photo_px"])
        src.save(d / "photo.jpg", quality=92)
        results: list[tuple[str, Image.Image]] = []
        print(f"\n{photo.name}")
        if args.only != "gemini":
            try:
                r = OP.paint(photo, cfg, n=1)
                results.append((f"OpenAI {cfg['openai_paint']['model']}", r.images[0]))
                print(f"  OpenAI  {r.images[0].size}  about £{r.cost_gbp:.3f}")
            except OP.OpenAIPaintError as e:
                failures += 1
                print(f"  OpenAI FAILED: {e}")
        if args.only != "openai":
            for m in models:
                try:
                    r = GP.paint(photo, cfg, n=1, model=m)
                    results.append((f"{m} {cfg['gemini_paint']['image_size']}", r.images[0]))
                    print(f"  {m}  {r.images[0].size}  roughly £{r.cost_gbp:.3f} (estimate)")
                except OP.OpenAIPaintError as e:
                    failures += 1
                    print(f"  {m} FAILED: {e}")
        for (name, im), fn in zip(results, [("openai" if n.startswith("OpenAI") else n.split()[0]) for n, _ in results]):
            im.save(d / f"{fn}.png")
        if results:
            items = [("Original photo", src)] + results
            side_by_side(items, 900).save(d / "comparison.jpg", quality=90)
            crops = [(n, centre_crop(im, 0.3, 700)) for n, im in results]
            side_by_side(crops, crops[0][1].height).save(d / "crops.jpg", quality=92)
    print(f"\nDone. Open the comparison.jpg and crops.jpg in each folder under {out_root}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
