"""Generate oil-painting candidates (photos: OpenAI; themes and changes: ComfyUI on this PC), for you to pick on the review page.

    python generate_paintings.py --list                      themes, styles and photos
    python generate_paintings.py --theme alps --count 12     paintings from a theme's written scenes
    python generate_paintings.py --photos                    paint every photo in photos\\ with OpenAI
                                                             ([openai_paint] n versions each, costs money)
    python generate_paintings.py --photos --limit 3          ... only the first 3 photos
    python generate_paintings.py --photo photos\\ben-nevis.jpg --count 2
                                                             paintings from one photo
    python generate_paintings.py --photos --local            paint photos with ComfyUI on this PC instead
    python generate_paintings.py --style-sheet               the same scenes in every style, to choose the house style
    python generate_paintings.py --set-style classic         save the house style in config.toml

Options: --portrait (tall paintings), --style NAME (instead of the house style), --seed N.

Batches go to designs\\_candidates\\<batch>\\ (open the review page's Paintings tab to keep the
good ones). Weak candidates are dropped into the batch's rejected\\ folder: blurry, near-duplicates
of each other or of existing designs, and (from free CC0 photos) too close to the source photo.
Every candidate has a provenance .json: source, licence, prompt, model, seed and settings.

Photos are reference images: drop your own into photos\\. Each is repainted by OpenAI's image edit
API in the style of 001 (assets\\style\\alpine-valley-reference.png), keeping its composition and
landmarks (config.toml [openai_paint]). The key comes from the OPENAI_API_KEY environment variable;
every call's cost is logged in designs\\_costs\\openai.csv and a run stops before passing the monthly
budget. With --local, photos are painted by ComfyUI in the photo style ([paintings] photo_style)
instead, and Claude describes each photo once for the prompt. Painted photos move to photos\\done\\.
Add "location" to a photo's .json if you want the listing allowed to name the place.
Free or licensed photos go in sources\\photos\\cc0\\, each with a .json giving "url", "author" and
"licence" (photos without one are skipped). A photo in photos\\ whose .json gives a "licence" (e.g. an
Unsplash keeper from inspo-fetcher) is treated the same way: licensed, never "own".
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
from pipeline.themes import load_themes, theme_folder
from pipeline.text_check import find_writing, mask_image, paste_feathered, wipe_strokes

THEMES = ROOT / "sources" / "themes.toml"
OWN_PHOTOS = ROOT / "photos"                       # your own photos: the drop folder
CC0_PHOTOS = ROOT / "sources" / "photos" / "cc0"   # free photos, each with a licence .json
PHOTO_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".jfif"}


def candidates_dir() -> Path:
    return IX.DESIGNS_DIR / "_candidates"


# ---------- sources ----------

def load_themes() -> dict[str, dict]:
    return {t["id"]: t for t in tomllib.loads(THEMES.read_text(encoding="utf-8"))["theme"]}


def photo_folders() -> list[tuple[Path, str]]:
    """photos\\, each theme folder photos\\<theme id>\\ (sources/themes.toml), and sources\\photos\\cc0\\."""
    themed = [(OWN_PHOTOS / tid, "own_photo") for tid in load_themes() if (OWN_PHOTOS / tid).is_dir()]
    return [(OWN_PHOTOS, "own_photo"), *themed, (CC0_PHOTOS, "cc0_photo")]


def find_photos() -> list[tuple[Path, str, dict]]:
    """(photo, source_type, licence info). CC0 photos without a sidecar .json are skipped.
    A photo in a theme folder gets "theme" and "location" in its info: your own photo there counts
    as taken in that place; an Unsplash photo only gets there when its location tag matched."""
    out = []
    for folder, stype in photo_folders():
        theme = theme_folder(folder / "x", OWN_PHOTOS)
        for p in sorted(folder.glob("*")):
            if p.suffix.lower() not in PHOTO_EXTS:
                continue
            side = p.with_suffix(".json")
            info = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
            if theme:
                info.setdefault("theme", theme.id)
                info.setdefault("location", theme.location_text())
            # a photo with a licence in its .json (e.g. an Unsplash keeper from inspo-fetcher) is licensed, not yours
            kind = "cc0_photo" if info.get("licence") else stype
            if kind == "cc0_photo":   # Unsplash keepers carry only source + licence; their credit is in inspo.db
                needed = ("licence",) if info.get("source") == "unsplash" else ("url", "author", "licence")
                missing = [k for k in needed if not info.get(k)]
                if missing:
                    print(f"  skipping {p.name}: its .json needs {', '.join(missing)}")
                    continue
            out.append((p, kind, info))
    return out


DESCRIBE_PROMPT = """Read the image file {path} (a landscape photograph).
Describe the scene in one line of at most 45 words, for an image-generation prompt that will repaint it
as an oil painting: the main subject and landforms, the season, time of day and weather, the light,
and the main colours. Plain description only: no style words (no "oil painting", "photo"), no people's
names, no lead-in. Answer with the line and nothing else."""


def describe_photo(photo: Path, info: dict, cfg: dict) -> str:
    """Claude's one-line description of the photo, saved in its .json so it's asked only once."""
    if info.get("description"):
        return info["description"]
    from pipeline.listing_text import ListingTextError, run_claude
    try:
        text = " ".join(run_claude(DESCRIBE_PROMPT.format(path=photo), cfg).split()).strip().strip('"')
    except ListingTextError as e:
        print(f"  could not describe {photo.name} ({e}); using a general prompt")
        return "a mountain landscape"
    if not text or len(text) > 400:
        return "a mountain landscape"
    info["description"] = text
    side = photo.with_suffix(".json")
    side.write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"  {photo.name}: {text}")
    return text


def move_done(photos: list[tuple[Path, str, dict]]) -> None:
    """Move painted photos (and their .json) into a done\\ folder next to them, so they aren't painted again."""
    for photo, _, _ in photos:
        done = photo.parent / "done"
        done.mkdir(exist_ok=True)
        dest = done / photo.name
        k = 2
        while dest.exists():
            dest = done / f"{photo.stem}-{k}{photo.suffix}"
            k += 1
        shutil.move(photo, dest)
        side = photo.with_suffix(".json")
        if side.exists():
            shutil.move(side, dest.with_suffix(".json"))


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "painting"


# ---------- quality filters ----------

def sharpness(img: Image.Image) -> float:
    """Detail in the sharper parts of the picture: Laplacian variance per tile of a 4x4 grid, 75th percentile.
    (A whole-image score wrongly calls a misty painting blurry because its big soft sky drags it down.)"""
    g = np.asarray(img.convert("L").resize((1024, round(1024 * img.height / img.width))), dtype=np.float32)
    lap = cv2.Laplacian(g, cv2.CV_32F)
    h, w = lap.shape
    tiles = [lap[r * h // 4:(r + 1) * h // 4, c * w // 4:(c + 1) * w // 4].var() for r in range(4) for c in range(4)]
    return float(np.percentile(tiles, 75))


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


def clean_text(comfy: ComfyUI, img: Image.Image, values: dict, cfg: dict, seed: int
               ) -> tuple[Image.Image, str, str]:
    """Paint out writing (fake signatures and the like) near the edges.
    Returns (image, verdict, note): verdict is non-empty if writing is still there afterwards.
    Each attempt wipes the pen strokes, repaints the patches (more firmly on later attempts) and pastes
    them back with a soft edge; working files go in a temporary folder."""
    import tempfile
    tries = cfg["paintings"]["text_attempts"]
    base = cfg["paintings"]["text_repaint_denoise"]
    repainted = 0
    with tempfile.TemporaryDirectory(prefix="_tmp-clean-", dir=IX.DESIGNS_DIR) as tmp:   # inside the project, so Claude can read the check sheet
        work = Path(tmp)
        for attempt in range(tries + 1):
            boxes = find_writing(img, work, cfg)
            if boxes is None:
                return img, "", "text check could not run"
            if not boxes:
                return img, "", (f"writing painted out ({repainted} patch{'es' if repainted != 1 else ''})"
                                 if repainted else "")
            if attempt == tries:
                return img, f"writing left after {tries} repaints", f"writing found in {len(boxes)} patch(es)"
            src, mask_path = work / "src.png", work / "mask.png"
            wipe_strokes(img, boxes).save(src)                # 1. wipe the pen strokes from the surrounding paint
            mask = mask_image(img.size, boxes, mask_path)
            wf = load_workflow("painting_inpaint", {           # 2. repaint the patches for brush texture
                "checkpoint": values["checkpoint"], "image": comfy.upload_image(src, "summit-clean-src.png"),
                "mask": comfy.upload_image(mask_path, "summit-clean-mask.png"), "positive": values["positive"],
                "negative": values["negative"], "seed": seed + 1000 * (attempt + 1), "steps": values["steps"],
                "cfg": values["cfg"], "sampler": values["sampler"], "scheduler": values["scheduler"],
                "denoise": min(0.8, base + 0.25 * attempt)})
            img = paste_feathered(img, comfy.run(wf)[0], mask)  # 3. soft-edged paste; the rest stays as it was
            repainted += len(boxes)
    return img, "", ""


def clean_batch(source: str, cfg: dict) -> int:
    """Check every painting in a batch (or one painting) for writing and paint it out in place."""
    path = Path(source)
    if not path.exists() and (candidates_dir() / source).is_dir():
        path = candidates_dir() / source
    imgs = sorted(p for p in path.glob("*.png") if not p.name.startswith("_")) if path.is_dir() else [path]
    if not imgs or not imgs[0].exists():
        print(f"No paintings in {source}")
        return 1
    work = imgs[0].parent
    with ComfyUI(cfg) as comfy:
        for img_path in imgs:
            prov_path = img_path.with_suffix(".json")
            prov = json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.exists() else {}
            s = prov.get("settings", {})
            values = {"checkpoint": prov.get("model") or cfg["paintings"]["checkpoint"],
                      "positive": prov.get("prompt") or "oil painting of a mountain landscape",
                      "negative": cfg["paintings"]["negative"], "steps": s.get("steps", cfg["paintings"]["steps"]),
                      "cfg": s.get("cfg", cfg["paintings"]["cfg"]), "sampler": s.get("sampler", cfg["paintings"]["sampler"]),
                      "scheduler": s.get("scheduler", cfg["paintings"]["scheduler"])}
            t = time.time()
            with Image.open(img_path) as im:
                img = im.convert("RGB")
            img2, verdict, note = clean_text(comfy, img, values, cfg, prov.get("seed", 0))
            if img2 is not img:
                img2.save(img_path)
            prov["text_check"] = note or "no writing"
            if verdict:
                prov["rejected"] = verdict
                (work / "rejected").mkdir(exist_ok=True)
                shutil.move(img_path, work / "rejected" / img_path.name)
                prov_path = work / "rejected" / prov_path.name
                (work / prov_path.name).unlink(missing_ok=True)
            prov_path.write_text(json.dumps(prov, indent=2), encoding="utf-8")
            print(f"  {img_path.name}: {time.time() - t:4.1f} s  {note or 'no writing'}" + (f"  DROPPED: {verdict}" if verdict else ""))
    return 0


def generate(jobs: list[dict], label: str, cfg: dict, portrait: bool, style: str, seed: int | None) -> Path:
    """jobs: dicts with name, source_type, prompt and (for photos) photo, photo_info."""
    batch = make_batch(label)
    base = settings(cfg, portrait)
    st = style_text(cfg, style)
    seed = random.randrange(2**31) if seed is None else seed
    # Revisions are meant to look like their painting, so they're only compared with each other.
    seen = [] if jobs and all(j.get("revise") for j in jobs) else existing_hashes()
    kept = dropped = 0
    print(f"Batch {batch.name}: {len(jobs)} paintings in the '{style}' style "
          f"({base['width']}x{base['height']}, refined to x{base['hires_scale']})")
    with ComfyUI(cfg) as comfy:
        uploaded: dict[Path, str] = {}
        for i, job in enumerate(jobs, 1):
            values = {**base, "seed": seed + i, "positive": f"{job['prompt']}, {job.get('style_text') or st}"}
            if "portrait" in job:               # photos keep their own orientation
                values.update(settings(cfg, job["portrait"]))
            negative = base["negative"]
            if BUILDING_WORDS.search(job.get("scene_text") or job["prompt"]):   # the scene has a hut: don't fight it
                negative = re.sub(r",\s*buildings\b", "", negative)
            if job.get("avoid"):
                negative = f"{negative}, {job['avoid']}"
            values["negative"] = negative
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
                if job["source_type"] == "cc0_photo" and not job.get("revise"):   # someone else's photo: must clearly differ
                    with Image.open(photo) as ph:
                        photo_hash = dhash(ph)
                values.update(job.get("overrides", {}))
            t = time.time()
            img = comfy.run(load_workflow(workflow, values))[0]
            text_verdict, text_note = "", ""
            if cfg["paintings"]["text_check"]:
                img, text_verdict, text_note = clean_text(comfy, img, values, cfg, seed + i)
            h = dhash(img)
            verdict = text_verdict or judge(img, h, cfg, seen, photo_hash)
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
                "scene_text": job["scene_text"],      # the scene part of the prompt, used when revising
                "text_check": text_note or None,
            } | job.get("extra", {})
            folder = batch / "rejected" if verdict else batch
            if verdict:
                provenance["rejected"] = verdict
                dropped += 1
            else:
                seen.append((f"{batch.name}/{stem}.png", h))
                kept += 1
            img.save(folder / f"{stem}.png")
            (folder / f"{stem}.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
            print(f"  {stem}: {time.time() - t:4.1f} s  {job['name']}" + (f"  ({text_note})" if text_note else "")
                  + (f"  DROPPED: {verdict}" if verdict else ""))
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
        jobs.append({"name": s["name"], "source_type": "prompt", "prompt": s["prompt"], "scene_text": s["prompt"],
                     "theme": theme_id, "scene": s["name"],
                     # painted as this place, so its listing may name it (like a photo from a theme folder)
                     "extra": {"location": ", ".join(themes[theme_id].get("places", []))}})
    return jobs


def photo_jobs(photos: list[tuple[Path, str, dict]], count: int, cfg: dict) -> list[dict]:
    jobs = []
    for photo, stype, info in photos:
        prompt = describe_photo(photo, info, cfg)
        with Image.open(photo) as im:
            portrait = im.height > im.width
        for _ in range(count):
            jobs.append({"name": slug(info.get("name") or photo.stem), "source_type": stype, "portrait": portrait,
                         "prompt": f"an oil painting of {prompt}", "scene_text": prompt, "photo": photo, "photo_info":
                         {k: info[k] for k in ("url", "author", "licence") if info.get(k)} or None})
    return jobs


# ---------- photos painted with OpenAI ----------

def find_writing_flag(img: Image.Image, cfg: dict) -> str:
    """Claude's text check, report only (the repair needs ComfyUI): a note if writing was found."""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="_tmp-clean-", dir=IX.DESIGNS_DIR) as tmp:
        boxes = find_writing(img, Path(tmp), cfg)
    if boxes is None:
        return "text check could not run"
    return f"writing found in {len(boxes)} patch(es)" if boxes else ""


def rel(p: Path) -> Path:
    return p.relative_to(ROOT) if p.is_relative_to(ROOT) else p


def generate_openai(photos: list[tuple[Path, str, dict]], cfg: dict, n: int | None, keep_photos: bool) -> int:
    """Paint each photo with OpenAI (n versions in one call), one candidate batch per photo.
    Stops at the first photo that would pass the monthly budget; painted photos move to done\\."""
    from pipeline.openai_paint import BudgetError, OpenAIPaintError, costs_path, paint
    oc = cfg["openai_paint"]
    n = n or oc["n"]
    seen = existing_hashes()
    total_cost, made = 0.0, 0
    print(f"Painting {len(photos)} photo{'s' if len(photos) != 1 else ''} with OpenAI {oc['model']} "
          f"({oc['quality']} quality, {n} versions each)")
    for photo, stype, info in photos:
        name = slug(info.get("name") or photo.stem)
        t = time.time()
        try:
            res = paint(photo, cfg, n)
        except BudgetError as e:
            print(f"\n{e}")
            return 1
        except OpenAIPaintError as e:
            print(f"  {photo.name}: FAILED: {e}")
            return 1
        batch = make_batch(name)
        each = res.cost_gbp / max(len(res.images), 1)
        total_cost += res.cost_gbp
        print(f"  {photo.name}: {len(res.images)} versions at {res.size} in {time.time() - t:.0f} s, "
              f"£{res.cost_gbp:.2f} (£{each:.3f} each) -> {rel(batch)}")
        for i, img in enumerate(res.images, 1):
            stem = f"{i:02d}"
            note = find_writing_flag(img, cfg) if cfg["paintings"]["text_check"] else ""
            h = dhash(img)
            verdict = ("writing on the painting (" + note + ")") if note.startswith("writing") else ""
            sharp = sharpness(img)
            if not verdict and sharp < cfg["paintings"]["min_sharpness"]:
                verdict = f"blurry (sharpness {sharp:.0f} < {cfg['paintings']['min_sharpness']})"
            similar = next((nm for nm, other in seen if distance(h, other) < cfg["paintings"]["duplicate_distance"]), "")
            provenance = {
                "name": name, "source_type": stype, "generator": "openai",
                "photo": photo.name,                                    # the original photo file
                "photo_path": str(photo.relative_to(ROOT)) if photo.is_relative_to(ROOT) else str(photo),
                "ownership": "own" if stype == "own_photo" else "licensed",
                "photo_licence": {k: info[k] for k in ("url", "author", "licence") if info.get(k)} or None,
                "location": info.get("location") or None,              # recorded in the photo's .json, or its theme folder
                "theme": info.get("theme") or None,                      # photos\\<theme id>\\ (sources/themes.toml)
                "model": oc["model"], "quality": oc["quality"], "size": res.size, "n": len(res.images),
                "style_reference": oc["reference"], "prompt": oc["prompt"],
                "cost_gbp": round(each, 4),
                "created": datetime.now().isoformat(timespec="seconds"),
                "text_check": note or None,
            }
            if similar:
                provenance["similar_to"] = similar      # a note only: e.g. a photo painted before
            folder = batch / "rejected" if verdict else batch
            if verdict:
                provenance["rejected"] = verdict
            else:
                made += 1
            img.save(folder / f"{stem}.png")
            (folder / f"{stem}.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
            print(f"    {stem}" + (f"  (looks like {similar})" if similar else "")
                  + (f"  ({note})" if note and not verdict else "") + (f"  DROPPED: {verdict}" if verdict else ""))
        if not any((batch / "rejected").iterdir()):
            (batch / "rejected").rmdir()
        if not keep_photos:
            move_done([(photo, stype, info)])
    from pipeline.openai_paint import month_total, read_costs
    print(f"\n{made} candidates. This run cost £{total_cost:.2f}; this month so far £{month_total(read_costs()):.2f} "
          f"of £{oc['monthly_budget_gbp']:.2f} (log: {rel(costs_path())}).")
    if not keep_photos:
        print("Painted photos moved to their done\\ folder.")
    print("Pick the keepers on the review page:\n  .venv\\Scripts\\python review.py      (Paintings tab)")
    return 0


# ---------- changing a painting ----------

REVISE_PROMPT = """An oil painting was made with this image-generation prompt.
Scene: {scene}
Painting style: {style}

The artist wants these changes:
{change}

The painting is repainted from the current image (so its composition stays), using a new prompt.
Write that prompt as JSON with three keys, and answer with the JSON only:
- "scene": the scene with the changes made, keeping everything else. At most 60 words: subjects and
  landforms, season, light and main colours. Describe things positively (if something is removed,
  leave it out; if something is replaced, describe only the replacement, e.g. "two golden larch
  trees"). No style words here.
- "style": the painting style, at most 40 words. If the changes are about the style (brushwork,
  palette knife, detail, texture, how the sky or foreground is painted), write the new style;
  otherwise copy the current style unchanged.
- "avoid": things the changes say must not appear, as a short comma-separated list of plain
  nouns (e.g. "white specks, black shadows, text, frame"); "" if none."""

BUILDING_WORDS = re.compile(r"\b(hut|huts|cabin|chalet|barn|house|cottage|farmhouse|shed|church|chapel|building)\b", re.I)


def find_paintings(source: str) -> list[tuple[Path, dict]]:
    """A design number (its original painting), a candidate image, or a whole candidate batch."""
    if re.fullmatch(r"\d{1,3}", source):
        design = IX.find_design(f"{int(source):03d}", IX.DESIGNS_DIR)
        if design is None:
            raise SystemExit(f"No design {source}")
        img = next(iter(sorted((design / "source").glob("original.*"))), None)
        if img is None:
            raise SystemExit(f"Design {design.name} has no source\\original image")
        prov_path = design / "source" / "provenance.json"
        prov = json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.exists() else {}
        prov.setdefault("name", re.sub(r"^\d+-", "", design.name))
        row = next((r for r in IX.read_rows(IX.DESIGNS_DIR) if r["number"] == design.name[:3]), {})
        prov.setdefault("source_type", row.get("source_type") or "manual")
        return [(img, prov)]
    path = Path(source)
    if not path.exists() and (candidates_dir() / source).is_dir():
        path = candidates_dir() / source
    path = path.resolve()
    if path.is_dir():
        imgs = sorted(p for p in path.glob("*.png"))
        if not imgs:
            raise SystemExit(f"No paintings left in {path.name}")
    elif path.exists():
        imgs = [path]
    else:
        raise SystemExit(f"No such painting or batch: {source}")
    out = []
    for img in imgs:
        prov_path = img.with_suffix(".json")
        prov = json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.exists() else {}
        prov.setdefault("name", img.parent.name.rsplit("-", 2)[0] if path.is_dir() else img.stem)
        out.append((img, prov))
    return out


def scene_of(prov: dict, cfg: dict) -> str:
    """The scene part of a painting's prompt (older records only have the full prompt)."""
    if prov.get("scene_text"):
        return prov["scene_text"]
    text = prov.get("prompt") or "a mountain landscape"
    for st in cfg["paintings"]["styles"].values():
        text = text.replace(f", {st}", "")
    if prov.get("style_text"):
        text = text.replace(f", {prov['style_text']}", "")
    return re.sub(r"^an oil painting of ", "", text)


def style_of(prov: dict, cfg: dict) -> str:
    styles = cfg["paintings"]["styles"]
    return prov.get("style_text") or styles.get(prov.get("style"), styles[cfg["paintings"]["house_style"]])


def revised_prompt(scene: str, style: str, change: str, cfg: dict) -> dict:
    """Claude folds the change into the prompt: {"scene", "style", "avoid"}."""
    from pipeline.listing_text import ListingTextError, run_claude
    try:
        answer = run_claude(REVISE_PROMPT.format(scene=scene, style=style, change=change), cfg, tools="")
        m = re.search(r"\{.*\}", answer, re.S)
        data = json.loads(m.group(0)) if m else {}
        if data.get("scene"):
            return {"scene": " ".join(str(data["scene"]).split()),
                    "style": " ".join(str(data.get("style") or style).split()),
                    "avoid": " ".join(str(data.get("avoid") or "").split())}
        print("  Claude's answer had no scene; adding the change to the scene instead")
    except (ListingTextError, json.JSONDecodeError) as e:
        print(f"  Claude could not rewrite the prompt ({e}); adding the change to the scene instead")
    return {"scene": f"{scene}, {change}", "style": style, "avoid": ""}


def revise_jobs(source: str, change: str, count: int | None, cfg: dict, strength: str = "medium") -> tuple[list[dict], str]:
    paintings = find_paintings(source)
    pc = cfg["paintings"]
    count = count or (pc["revise_count"] if len(paintings) == 1 else 2)
    if strength not in pc["revise_strength"]:
        raise SystemExit(f"--strength must be one of: {', '.join(pc['revise_strength'])}")
    denoise, control, control_end = pc["revise_strength"][strength]
    cache: dict[tuple[str, str], dict] = {}
    jobs = []
    print(f"  Change: {change}")
    for img, prov in paintings:
        key = (scene_of(prov, cfg), style_of(prov, cfg))
        if key not in cache:
            cache[key] = revised_prompt(*key, change, cfg)
            r = cache[key]
            print(f"  New scene: {r['scene']}\n  Style: {r['style']}" + (f"\n  Avoid: {r['avoid']}" if r["avoid"] else ""))
        r = cache[key]
        with Image.open(img) as im:
            portrait = im.height > im.width
        for _ in range(count):
            jobs.append({
                "name": prov["name"], "source_type": prov.get("source_type") or "manual", "portrait": portrait,
                "prompt": f"an oil painting of {r['scene']}", "scene_text": r["scene"], "style_text": r["style"],
                "avoid": r["avoid"], "photo": img, "revise": True,
                "photo_info": prov.get("photo_licence"), "theme": prov.get("theme"), "scene": prov.get("scene"),
                "overrides": {"photo_denoise": denoise, "control_strength": control, "control_end": control_end},
                "extra": {"revised_from": str(img.relative_to(ROOT)) if img.is_relative_to(ROOT) else str(img),
                          "change": change, "change_strength": strength, "photo": prov.get("photo"),     # the original photo, if any
                          "changes": prov.get("changes", []) + [change], "style_text": r["style"]}})
    style = prov.get("style") if prov.get("style") in pc["styles"] else pc["house_style"]
    return jobs, style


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
    src.add_argument("--photos", action="store_true", help="every photo in photos/ and sources/photos/cc0")
    src.add_argument("--style-sheet", action="store_true", help="paint two scenes in every style")
    src.add_argument("--set-style", metavar="NAME", help="save the house style in config.toml")
    src.add_argument("--list", action="store_true", help="list themes, styles and photos")
    src.add_argument("--revise", metavar="PAINTING", help="change a painting: a design number or a candidate image")
    src.add_argument("--clean", metavar="BATCH", help="paint out writing (fake signatures) in a batch or one painting")
    ap.add_argument("--count", type=int, help="paintings per theme (default 8) or per photo "
                    "(default: [openai_paint] n, or 4 with --local)")
    ap.add_argument("--local", action="store_true", help="paint photos with ComfyUI on this PC instead of OpenAI")
    ap.add_argument("--limit", type=int, help="with --photos: paint only the first N photos")
    ap.add_argument("--keep-photos", action="store_true", help="leave painted photos where they are")
    ap.add_argument("--change", help='with --revise: the change in plain words, e.g. "warmer evening light"')
    ap.add_argument("--strength", default="medium", help="with --revise: how much to change: small, medium (default) or big")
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
    if args.clean:
        try:
            return clean_batch(args.clean, cfg)
        except ComfyError as e:
            print(f"ERROR: {e}")
            return 1
    if args.revise:
        if not (args.change or "").strip():
            print('Say what to change, e.g. --change "less snow on the peaks"')
            return 1
        try:
            jobs, rstyle = revise_jobs(args.revise, args.change.strip(), args.count, cfg, args.strength)
            generate(jobs, f"change-{jobs[0]['name']}", cfg, False, args.style or rstyle, args.seed)
        except ComfyError as e:
            print(f"ERROR: {e}")
            return 1
        return 0
    if args.list or not (args.theme or args.photo or args.photos or args.style_sheet):
        print("Themes:")
        for t in load_themes().values():
            print(f"  {t['id']:14} {t['name']} ({len(t['scenes'])} scenes)")
        print("\nStyles (house style marked *):")
        for n in cfg["paintings"]["styles"]:
            print(f"  {'*' if n == cfg['paintings']['house_style'] else ' '} {n}")
        photos = find_photos()
        print(f"\nPhotos waiting to be painted: {len(photos)}")
        for p, stype, _ in photos:
            print(f"  {p.relative_to(ROOT)}  ({stype})")
        if not args.list:
            print("\nSee: python generate_paintings.py --help")
        return 0
    try:
        if args.style_sheet:
            style_sheet(cfg, args.seed)
        elif args.theme:
            generate(theme_jobs(args.theme, args.count or 8), args.theme, cfg, args.portrait, style, args.seed)
        else:
            if args.photo:
                p = args.photo.resolve()
                if not p.exists():
                    print(f"No such photo: {args.photo}")
                    return 1
                listed = {q.resolve(): (q, t, i) for q, t, i in find_photos()}
                if p not in listed:
                    print("Put the photo in photos\\ (yours) or sources\\photos\\cc0\\ (free, with a .json "
                          "giving url, author and licence), then run this again.")
                    return 1
                photos = [listed[p]]
            else:
                photos = find_photos()
                if not photos:
                    print("No photos to paint: drop your photos into the photos\\ folder.")
                    return 1
                if args.limit:
                    photos = photos[:args.limit]
            if not args.local:
                return generate_openai(photos, cfg, args.count, args.keep_photos)
            label = slug(photos[0][0].stem) if len(photos) == 1 else "photos"
            generate(photo_jobs(photos, args.count or 4, cfg), label, cfg, args.portrait,
                     args.style or cfg["paintings"]["photo_style"], args.seed)
            if not args.keep_photos:
                move_done(photos)
                print("Painted photos moved to their done\\ folder.")
    except ComfyError as e:
        print(f"ERROR: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
