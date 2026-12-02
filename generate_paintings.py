"""Generate oil-painting candidates on this PC (ComfyUI), for you to pick on the review page.

    python generate_paintings.py --list                      themes, styles and photos
    python generate_paintings.py --theme alps --count 12     paintings from a theme's written scenes
    python generate_paintings.py --photo sources\\photos\\own\\ben-nevis.jpg --count 6
                                                             paintings from one photo
    python generate_paintings.py --photos --count 4          ... from every photo in sources\\photos
    python generate_paintings.py --style-sheet               the same scenes in every style, to choose the house style
    python generate_paintings.py --set-style classic         save the house style in config.toml

Options: --portrait (tall paintings), --style NAME (instead of the house style), --seed N.

Batches go to designs\\_candidates\\<batch>\\ (open the review page's Paintings tab to keep the
good ones). Weak candidates are dropped into the batch's rejected\\ folder: blurry, near-duplicates
of each other or of existing designs, and (from photos) too close to the source photo.
Every candidate has a provenance .json: source, licence, prompt, model, seed and settings.

Photos: your own in sources\\photos\\own\\; free photos in sources\\photos\\cc0\\, each with a
.json next to it giving "url", "author" and "licence" (photos without one are skipped).
"""
from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import sys
import time
import tomllib
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from pipeline import CONFIG_PATH, ROOT, load_config
from pipeline import index as IX
from pipeline.brand import label_font
from pipeline.comfy import ComfyError, ComfyUI, load_workflow

THEMES = ROOT / "sources" / "themes.toml"
PHOTOS = ROOT / "sources" / "photos"
PHOTO_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".jfif"}


def candidates_dir() -> Path:
    return IX.DESIGNS_DIR / "_candidates"


# ---------- sources ----------

def load_themes() -> dict[str, dict]:
    return {t["id"]: t for t in tomllib.loads(THEMES.read_text(encoding="utf-8"))["theme"]}


def find_photos() -> list[tuple[Path, str, dict]]:
    """(photo, source_type, licence info). CC0 photos without a sidecar .json are skipped."""
    out = []
    for kind, stype in (("own", "own_photo"), ("cc0", "cc0_photo")):
        for p in sorted((PHOTOS / kind).glob("*")):
            if p.suffix.lower() not in PHOTO_EXTS:
                continue
            side = p.with_suffix(".json")
            info = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
            if stype == "cc0_photo":
                missing = [k for k in ("url", "author", "licence") if not info.get(k)]
                if missing:
                    print(f"  skipping {p.name}: its .json needs {', '.join(missing)}")
                    continue
            out.append((p, stype, info))
    return out


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "painting"


# ---------- quality filters ----------

def sharpness(img: Image.Image) -> float:
    g = np.asarray(img.convert("L").resize((1024, round(1024 * img.height / img.width))), dtype=np.float32)
    return float(cv2.Laplacian(g, cv2.CV_32F).var())


def dhash(img: Image.Image) -> int:
    g = np.asarray(img.convert("L").resize((9, 8), Image.LANCZOS), dtype=np.int16)
    bits = (g[:, 1:] > g[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def distance(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def existing_hashes() -> list[tuple[str, int]]:
    """Hashes of every design's original, and of candidates still waiting in other batches."""
    out = []
    for d in IX.design_folders():
        for p in (d / "source").glob("original.*"):
            try:
                out.append((d.name, dhash(Image.open(p))))
            except OSError:
                pass
    for p in candidates_dir().glob("*/*.png"):
        out.append((f"{p.parent.name}/{p.name}", dhash(Image.open(p))))
    return out


# ---------- generating ----------

def settings(cfg: dict, portrait: bool) -> dict:
    pc = cfg["paintings"]
    w, h = (pc["height"], pc["width"]) if portrait else (pc["width"], pc["height"])
    return {"checkpoint": pc["checkpoint"], "width": w, "height": h, "steps": pc["steps"], "cfg": pc["cfg"],
            "sampler": pc["sampler"], "scheduler": pc["scheduler"], "hires_scale": pc["hires_scale"],
            "hires_steps": pc["hires_steps"], "hires_denoise": pc["hires_denoise"], "negative": pc["negative"]}


def style_text(cfg: dict, style: str) -> str:
    styles = cfg["paintings"]["styles"]
    if style not in styles:
        raise SystemExit(f"No style '{style}'. Styles: {', '.join(styles)}")
    return styles[style]


def make_batch(label: str) -> Path:
    batch = candidates_dir() / f"{slug(label)}-{datetime.now():%Y%m%d-%H%M%S}"
    (batch / "rejected").mkdir(parents=True)
    return batch


def judge(img: Image.Image, h: int, cfg: dict, seen: list[tuple[str, int]], photo_hash: int | None) -> str:
    pc = cfg["paintings"]
    sharp = sharpness(img)
    if sharp < pc["min_sharpness"]:
        return f"blurry (sharpness {sharp:.0f} < {pc['min_sharpness']})"
    if photo_hash is not None and distance(h, photo_hash) < pc["photo_distance"]:
        return "too close to the source photo"
    for name, other in seen:
        if distance(h, other) < pc["duplicate_distance"]:
            return f"near-duplicate of {name}"
    return ""


def generate(jobs: list[dict], label: str, cfg: dict, portrait: bool, style: str, seed: int | None) -> Path:
    """jobs: dicts with name, source_type, prompt and (for photos) photo, photo_info."""
    batch = make_batch(label)
    base = settings(cfg, portrait)
    st = style_text(cfg, style)
    seed = random.randrange(2**31) if seed is None else seed
    seen = existing_hashes()
    kept = dropped = 0
    print(f"Batch {batch.name}: {len(jobs)} paintings in the '{style}' style "
          f"({base['width']}x{base['height']}, refined to x{base['hires_scale']})")
    with ComfyUI(cfg) as comfy:
        uploaded: dict[Path, str] = {}
        for i, job in enumerate(jobs, 1):
            values = {**base, "seed": seed + i, "positive": f"{job['prompt']}, {st}"}
            workflow = "painting_text"
            photo_hash = None
            if job.get("photo"):
                photo = job["photo"]
                if photo not in uploaded:
                    uploaded[photo] = comfy.upload_image(photo, f"summit-{slug(photo.stem)}{photo.suffix.lower()}")
                pc = cfg["paintings"]
                values.update(photo=uploaded[photo], controlnet=pc["controlnet"], control_strength=pc["control_strength"],
                              control_end=pc["control_end"], photo_denoise=pc["photo_denoise"], canny_low=pc["canny_low"], canny_high=pc["canny_high"])
                workflow = "painting_photo"
                with Image.open(photo) as ph:
                    photo_hash = dhash(ph)
            t = time.time()
            img = comfy.run(load_workflow(workflow, values))[0]
            h = dhash(img)
            verdict = judge(img, h, cfg, seen, photo_hash)
            stem = f"{i:02d}"
            provenance = {
                "name": job["name"], "source_type": job["source_type"], "theme": job.get("theme"),
                "scene": job.get("scene"), "photo": str(job["photo"].relative_to(ROOT)) if job.get("photo") else None,
                "photo_licence": job.get("photo_info") or None, "prompt": values["positive"], "negative": values["negative"],
                "style": style, "model": base["checkpoint"],
                "controlnet": values.get("controlnet"), "seed": values["seed"],
                "settings": {k: values[k] for k in ("width", "height", "steps", "cfg", "sampler", "scheduler",
                                                    "hires_scale", "hires_steps", "hires_denoise")}
                | ({"control_strength": values["control_strength"], "control_end": values["control_end"],
                    "photo_denoise": values["photo_denoise"]}
                   if job.get("photo") else {}),
                "created": datetime.now().isoformat(timespec="seconds"),
            }
            folder = batch / "rejected" if verdict else batch
            if verdict:
                provenance["rejected"] = verdict
                dropped += 1
            else:
                seen.append((f"{batch.name}/{stem}.png", h))
                kept += 1
            img.save(folder / f"{stem}.png")
            (folder / f"{stem}.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
            print(f"  {stem}: {time.time() - t:4.1f} s  {job['name']}" + (f"  DROPPED: {verdict}" if verdict else ""))
    if not any((batch / "rejected").iterdir()):
        (batch / "rejected").rmdir()
    print(f"\n{kept} candidates kept, {dropped} dropped. Pick the keepers on the review page:\n"
          f"  .venv\\Scripts\\python review.py      (Paintings tab)")
    return batch


def theme_jobs(theme_id: str, count: int) -> list[dict]:
    themes = load_themes()
    if theme_id not in themes:
        raise SystemExit(f"No theme '{theme_id}'. Themes: {', '.join(themes)}")
    scenes = themes[theme_id]["scenes"]
    order = list(range(len(scenes)))
    random.shuffle(order)
    jobs = []
    for k in range(count):                  # round-robin over the scenes, in a shuffled order
        s = scenes[order[k % len(scenes)]]
        jobs.append({"name": s["name"], "source_type": "prompt", "prompt": s["prompt"],
                     "theme": theme_id, "scene": s["name"]})
    return jobs


def photo_jobs(photos: list[tuple[Path, str, dict]], count: int) -> list[dict]:
    jobs = []
    for photo, stype, info in photos:
        prompt = info.get("description") or "a mountain landscape"
        for _ in range(count):
            jobs.append({"name": slug(info.get("name") or photo.stem), "source_type": stype,
                         "prompt": f"an oil painting of {prompt}", "photo": photo, "photo_info":
                         {k: info[k] for k in ("url", "author", "licence") if info.get(k)} or None})
    return jobs


# ---------- the style sheet ----------

def style_sheet(cfg: dict, seed: int | None) -> Path:
    """Two scenes painted in every style, side by side, to choose the house style."""
    themes = load_themes()
    scenes = [themes["alps"]["scenes"][0], themes["lake-district"]["scenes"][0]]
    out = IX.DESIGNS_DIR / "_style-sheet" / datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    base = settings(cfg, portrait=False)
    styles = cfg["paintings"]["styles"]
    seed = 4242 if seed is None else seed
    tiles = []
    with ComfyUI(cfg) as comfy:
        for name, text in styles.items():
            row = []
            for j, scene in enumerate(scenes):
                t = time.time()
                values = {**base, "seed": seed + j, "positive": f"{scene['prompt']}, {text}"}
                img = comfy.run(load_workflow("painting_text", values))[0]
                img.save(out / f"{name}-{j + 1}.png")
                print(f"  {name} {j + 1}: {time.time() - t:4.1f} s")
                row.append(img)
            tiles.append((name, row))
    tw, th, pad, label_h = 900, round(900 * base["height"] / base["width"]), 16, 70
    sheet = Image.new("RGB", (pad + len(scenes) * (tw + pad), len(tiles) * (th + label_h + pad) + pad), "#F5F1E8")
    d = ImageDraw.Draw(sheet)
    font = label_font(34, 600)
    for r, (name, row) in enumerate(tiles):
        y = pad + r * (th + label_h + pad)
        d.text((pad, y + 14), name, fill="#1F2A2E", font=font)
        for c, img in enumerate(row):
            sheet.paste(img.resize((tw, th), Image.LANCZOS), (pad + c * (tw + pad), y + label_h))
    path = out / "sheet.jpg"
    sheet.save(path, quality=90)
    print(f"\nOpen {path.relative_to(ROOT)} (full-size images are next to it), then save your choice:\n"
          f"  .venv\\Scripts\\python generate_paintings.py --set-style <name>")
    return path


def set_style(name: str, cfg: dict) -> None:
    style_text(cfg, name)
    text = CONFIG_PATH.read_text(encoding="utf-8")
    new, n = re.subn(r'(?m)^house_style\s*=\s*"[^"]*".*$',
                     f'house_style = "{name}"    # chosen from the style sheet', text, count=1)
    if n != 1:
        raise SystemExit("Could not find the 'house_style = ...' line in config.toml")
    CONFIG_PATH.write_text(new, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--theme", help="theme id from sources/themes.toml")
    src.add_argument("--photo", type=Path, help="one photo to paint from")
    src.add_argument("--photos", action="store_true", help="every photo in sources/photos/own and cc0")
    src.add_argument("--style-sheet", action="store_true", help="paint two scenes in every style")
    src.add_argument("--set-style", metavar="NAME", help="save the house style in config.toml")
    src.add_argument("--list", action="store_true", help="list themes, styles and photos")
    ap.add_argument("--count", type=int, default=8, help="paintings per theme or per photo (default 8)")
    ap.add_argument("--portrait", action="store_true", help="tall paintings")
    ap.add_argument("--style", help="a style from config.toml [paintings.styles] (default: the house style)")
    ap.add_argument("--seed", type=int, help="first seed (default: random)")
    args = ap.parse_args()
    cfg = load_config()
    style = args.style or cfg["paintings"]["house_style"]

    if args.set_style:
        set_style(args.set_style, cfg)
        print(f"Saved house_style = {args.set_style} in config.toml")
        return 0
    if args.list or not (args.theme or args.photo or args.photos or args.style_sheet):
        print("Themes:")
        for t in load_themes().values():
            print(f"  {t['id']:14} {t['name']} ({len(t['scenes'])} scenes)")
        print("\nStyles (house style marked *):")
        for n in cfg["paintings"]["styles"]:
            print(f"  {'*' if n == cfg['paintings']['house_style'] else ' '} {n}")
        photos = find_photos()
        print(f"\nPhotos in sources\\photos: {len(photos)}")
        for p, stype, _ in photos:
            print(f"  {p.relative_to(ROOT)}  ({stype})")
        if not args.list:
            print("\nSee: python generate_paintings.py --help")
        return 0
    try:
        if args.style_sheet:
            style_sheet(cfg, args.seed)
        elif args.theme:
            generate(theme_jobs(args.theme, args.count), args.theme, cfg, args.portrait, style, args.seed)
        else:
            if args.photo:
                p = args.photo.resolve()
                if not p.exists():
                    print(f"No such photo: {args.photo}")
                    return 1
                listed = {q.resolve(): (q, t, i) for q, t, i in find_photos()}
                if p not in listed:
                    print("Put the photo in sources\\photos\\own\\ (yours) or sources\\photos\\cc0\\ (free, with a .json "
                          "giving url, author and licence), then run this again.")
                    return 1
                photos = [listed[p]]
            else:
                photos = find_photos()
                if not photos:
                    print("No photos in sources\\photos\\own or sources\\photos\\cc0.")
                    return 1
            label = slug(photos[0][0].stem) if len(photos) == 1 else "photos"
            generate(photo_jobs(photos, args.count), label, cfg, args.portrait, style, args.seed)
    except ComfyError as e:
        print(f"ERROR: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
