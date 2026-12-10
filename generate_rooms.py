"""Generate empty-wall rooms on this PC with ComfyUI, then accept the good ones.

    python generate_rooms.py --list                     show the room recipes
    python generate_rooms.py living-sage --count 6      generate 6 candidates
    python generate_rooms.py --accept living-sage-20261202-1405 2,5
                                                        add candidates 2 and 5 to the library

Each candidate gets an automatic frame placement and a preview with a painting in it.
Candidates where no frame fits on plain wall are marked REJECTED. Look at the batch's
sheet.jpg, then accept the numbers you like: they are upscaled, placed and saved to
assets/rooms/rooms.json, ready to use. Adjust any of them later with tools/mark_room.py.
Recipes live in assets/rooms/room-prompts.toml.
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

from PIL import Image, ImageDraw

from pipeline import ROOT, load_config
from pipeline import rooms as R
from pipeline.brand import label_font
from pipeline.comfy import ComfyError, ComfyUI, load_workflow
from pipeline.upscale import UpscaleError

RECIPES = R.ROOMS_DIR / "room-prompts.toml"
CANDIDATES = R.ROOMS_DIR / "candidates"


def load_recipes() -> tuple[dict, dict[str, dict]]:
    data = tomllib.loads(RECIPES.read_text(encoding="utf-8"))
    return data["shared"], {r["id"]: r for r in data["recipe"]}


def portrait_spot(img: Image.Image, recipe: dict, cfg: dict) -> R.Placement | None:
    """A placement for portrait paintings too, if one fits cleanly on plain wall."""
    p, furniture, note = R.suggest_placement(img, "portrait", recipe["type"], cfg)
    if p is None or not furniture or "not completely plain" in note:
        return None
    return None if R.check_placement(p, img.size, cfg, furniture, recipe["type"]) else p


def judge(img: Image.Image, recipe: dict, cfg: dict) -> tuple[R.Placement | None, list[int] | None, str]:
    """Automatic placement and a verdict: ('' = OK, else the reason it was rejected)."""
    p, furniture, note = R.suggest_placement(img, "landscape", recipe["type"], cfg)
    if p is None:
        return None, furniture, "no room for a frame"
    if not furniture:
        return p, furniture, "no furniture found"
    if "not completely plain" in note:
        return p, furniture, "wall behind the frame is not plain"
    problems = R.check_placement(p, img.size, cfg, furniture, recipe["type"])
    return p, furniture, "; ".join(problems)


def generate(recipe_id: str, count: int, seed: int | None, cfg: dict) -> Path:
    shared, recipes = load_recipes()
    if recipe_id not in recipes:
        raise SystemExit(f"No recipe '{recipe_id}'. Recipes: {', '.join(recipes)}")
    recipe = recipes[recipe_id]
    rc = cfg["comfyui"]["rooms"]
    batch = CANDIDATES / f"{recipe_id}-{datetime.now():%Y%m%d-%H%M}"
    batch.mkdir(parents=True, exist_ok=True)
    painting_path = R.default_painting()
    painting = Image.open(painting_path).convert("RGB") if painting_path else None
    seed = random.randrange(2**31) if seed is None else seed
    results = []
    with ComfyUI(cfg) as comfy:
        for i in range(1, count + 1):
            values = {"checkpoint": rc["checkpoint"], "width": rc["width"], "height": rc["height"],
                      "steps": rc["steps"], "cfg": rc["cfg"], "sampler": rc["sampler"],
                      "scheduler": rc["scheduler"], "seed": seed + i,
                      "positive": f"{recipe['prompt']}, {shared['style']}", "negative": shared["negative"]}
            t = time.time()
            img = comfy.run(load_workflow("room_sdxl", values))[0]
            img.save(batch / f"{i:02d}.png")
            p, furniture, verdict = judge(img, recipe, cfg)
            print(f"  {i:02d}: {time.time() - t:4.1f} s  {'OK' if not verdict else 'REJECTED: ' + verdict}")
            preview = R.render_in_room(img, painting, p, "black", cfg) if (p and painting) else img
            preview.save(batch / f"{i:02d}-preview.jpg", quality=85)
            results.append({"n": i, "seed": seed + i, "verdict": verdict})
    (batch / "batch.json").write_text(json.dumps({"recipe": recipe_id, "results": results}, indent=2),
                                      encoding="utf-8")
    sheet = contact_sheet(batch, results)
    print(f"\nLook at {sheet.relative_to(ROOT)}, then accept the ones you like, e.g.:\n"
          f"  python generate_rooms.py --accept {batch.name} "
          f"{','.join(str(r['n']) for r in results if not r['verdict'])[:20] or '1'}")
    return batch


def contact_sheet(batch: Path, results: list[dict]) -> Path:
    cols = 3
    tw, th = 720, 560
    rows = (len(results) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw, rows * (th + 60)), "white")
    d = ImageDraw.Draw(sheet)
    font = label_font(30, 600)
    for k, r in enumerate(results):
        im = Image.open(batch / f"{r['n']:02d}-preview.jpg")
        im.thumbnail((tw - 10, th - 10))
        x, y = (k % cols) * tw, (k // cols) * (th + 60)
        sheet.paste(im, (x + 5, y + 5))
        label = f"{r['n']}  OK" if not r["verdict"] else f"{r['n']}  REJECTED: {r['verdict'][:38]}"
        d.text((x + 10, y + th + 8), label, fill=(30, 120, 60) if not r["verdict"] else (180, 40, 40), font=font)
    path = batch / "sheet.jpg"
    sheet.save(path, quality=88)
    return path


def next_room_id(recipe_id: str) -> str:
    used = {r.id for r in R.load_rooms()} | {p.stem for p in R.ROOMS_DIR.glob("*.png")}
    n = 1
    while f"{recipe_id}-{n:02d}" in used:
        n += 1
    return f"{recipe_id}-{n:02d}"


def accept(batch_name: str, numbers: list[int], cfg: dict, reviewed: bool = False) -> int:
    batch = CANDIDATES / batch_name
    if not (batch / "batch.json").exists():
        print(f"No batch {batch_name} in {CANDIDATES.relative_to(ROOT)}")
        recipe = re.sub(r"-\d{8}-\d{4}$", "", batch_name)
        similar = sorted(p.name for p in CANDIDATES.glob(f"{recipe}-*") if (p / "batch.json").exists())
        if similar:
            print("The batches for this recipe are (the last 4 digits are the time they were made):")
            for name in similar:
                print(f"  {name}")
        return 1
    info = json.loads((batch / "batch.json").read_text(encoding="utf-8"))
    _shared, recipes = load_recipes()
    recipe = recipes[info["recipe"]]
    accepted = info.setdefault("accepted", {})        # candidate number -> room id
    for n in numbers:
        src = batch / f"{n:02d}.png"
        if not src.exists():
            print(f"  {n}: no such candidate")
            continue
        if str(n) in accepted and (R.ROOMS_DIR / f"{accepted[str(n)]}.png").exists():
            print(f"  {n}: already accepted as {accepted[str(n)]}, skipped")
            continue
        room_id = next_room_id(info["recipe"])
        staged = batch / f"{room_id}.png"            # prepare_room names the room after the file
        shutil.copy2(src, staged)
        try:
            room_path = R.prepare_room(staged, cfg)
        finally:
            staged.unlink(missing_ok=True)
        img = Image.open(room_path).convert("RGB")
        p, furniture, verdict = judge(img, recipe, cfg)
        if p is None:
            print(f"  {n}: {room_id}: no frame placement after upscaling; mark it by hand:\n"
                  f"     python tools\\mark_room.py assets\\rooms\\{room_id}.png")
            continue
        R.save_room(R.Room(id=room_id, file=room_path.name, type=recipe["type"], tags=list(recipe["tags"]),
                           palette=R.palette(img, cfg["rooms"]["palette_colours"], R.frame_box(p, cfg)),
                           landscape=p, portrait=portrait_spot(img, recipe, cfg), furniture=furniture,
                           reviewed=reviewed))
        accepted[str(n)] = room_id
        (batch / "batch.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
        has_portrait = R.load_rooms() and next(r for r in R.load_rooms() if r.id == room_id).portrait
        print(f"  {n}: saved as {room_id}" + (" (landscape and portrait)" if has_portrait else " (landscape only)")
              + (f" (check: {verdict})" if verdict else ""))
        if cfg["rooms"].get("decor_check", True):
            from pipeline import decor_check
            decor_check.run([room_id], cfg)
    from pipeline.room_review import tidy_batch
    if tidy_batch(batch_name):
        print(f"Every candidate in {batch_name} is now accepted or declined: batch folder sent to the Recycle Bin.")
    print("Done. Rebuild a design's images with the new rooms:  python process.py --redo NNN")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recipe", nargs="?", help="recipe id from assets/rooms/room-prompts.toml")
    ap.add_argument("--count", type=int, default=6)
    ap.add_argument("--seed", type=int, help="first seed (default: random)")
    ap.add_argument("--list", action="store_true", help="list the recipes")
    ap.add_argument("--reviewed", action="store_true", help="with --accept: mark them reviewed (the review page uses this)")
    ap.add_argument("--accept", nargs=2, metavar=("BATCH", "NUMBERS"), help="e.g. --accept living-sage-20261202-1405 2,5")
    ap.add_argument("--fix", nargs="?", const="", metavar="IDS",
                    help="Claude and ComfyUI repaint the problems in flagged rooms (default: every flagged room); "
                         "results wait for Use fix / Discard on the review page")
    ap.add_argument("--decor-check", nargs="?", const="", metavar="IDS|all",
                    help="Claude checks rooms for distorted objects: rooms not checked yet, 'all', or room ids")
    args = ap.parse_args()
    cfg = load_config()

    if args.fix is not None:
        from pipeline import room_fix
        ids = [i for i in re.split(r"[,\s]+", args.fix.strip()) if i] or None
        room_fix.run(ids, cfg)
        return 0
    if args.decor_check is not None:
        from pipeline import decor_check
        which = args.decor_check.strip()
        ids = None if which in ("", "all") else [i for i in re.split(r"[,\s]+", which) if i]
        decor_check.run(ids, cfg, recheck=(which == "all"))
        return 0
    if args.list or not (args.recipe or args.accept):
        _shared, recipes = load_recipes()
        for r in recipes.values():
            print(f"{r['id']:16} {r['type']:8} {', '.join(r['tags'])}")
        if not args.list:
            print("\nUsage: python generate_rooms.py <recipe> --count 6   (see --help)")
        return 0
    try:
        if args.accept:
            numbers = [int(v) for v in re.split(r"[,\s]+", args.accept[1]) if v]
            return accept(args.accept[0], numbers, cfg, reviewed=args.reviewed)
        print(f"Generating {args.count} '{args.recipe}' rooms ...")
        generate(args.recipe, args.count, args.seed, cfg)
        return 0
    except (ComfyError, UpscaleError) as e:
        print(f"ERROR: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
