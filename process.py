"""Summit & Oil: process every painting in inbox/.

    python process.py                           process everything in inbox/
    python process.py --no-text                 ... without writing listing.md
    python process.py --text 001                (re)write design 001's listing.md with Claude
    python process.py --no-finish               ... without the finish step (levels and colour)
    python process.py --refinish 001            re-apply the finish to design 001 with the current
                                                [finish] settings, and rebuild its print files and images
    python process.py --redo 001                rebuild design 001's listing images (e.g. after adding rooms)
    python process.py --redo 001 --rooms living-sage-01,hallway-sage-01
                                                ... with the rooms chosen by hand
    python process.py --closeup 1200,800        choose the texture close-up area (upscale pixels)
    python process.py --no-video                ... without the Etsy listing video
    python process.py --media 001,012           (re)make the video, Pinterest pins and pinterest.md of existing designs
    python process.py --no-pins                 ... without the Pinterest pins and pinterest.md
    python process.py --gallery 003,007,011     a gallery wall of 3 approved designs (listing image + pin)
    python process.py --gallery 003,007,011 --add-to-listings
                                                ... and add it to each as listing image 10
    python process.py --compare-models          upscale with each candidate model, build compare.jpg
    python process.py --set-model NAME          save the chosen model in config.toml

For each painting: designs/NNN-name/ with source/ (original, 4x upscale, finished 4x, provenance),
finish-compare.jpg (before/after the finish step),
print-files/ (A4, A3, A2), listing-images/ (01-09, and video-etsy.mp4: 11 s, 1080x1080),
and, unless --single, the painting in the other orientation too (source/other/, made by OpenAI
extending it): print files A4-landscape.jpg / A4-portrait.jpg ..., and listing images 10-11,
listing.md (title, tags, description,
written by Claude and checked) and a row in designs/index.csv.
A painting that fails stays in inbox/ and the error is reported.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import traceback
from pathlib import Path

from PIL import Image

from pipeline import ROOT, load_config
from pipeline import index as IX
from pipeline.finish import finish_design, master_image
from pipeline.listing_images import make_code_images, make_orientation_images, make_room_images
from pipeline.listing_text import ListingTextError, write_listing
from pipeline.pinterest import add_to_listings, make_gallery, make_pinterest
from pipeline.themes import choose_section
from pipeline.room_choice import choose as choose_rooms_for
from pipeline.split import SplitError, is_twin, split_files, twin_info
from pipeline.printfiles import a_ratio_crop, make_print_files
from pipeline.openai_paint import OpenAIPaintError
from pipeline.orientations import flip, has_both, make_other, orientation_of, other_dir, source_original
from pipeline.upscale import UpscaleError, compare_models, set_model, upscale
from pipeline.video import VideoError, make_video

INBOX = ROOT / "inbox"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".jfif"}


def inbox_images(inbox: Path = INBOX) -> list[Path]:
    return sorted(p for p in inbox.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS)


def slugify(stem: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
    return slug or "design"


def source_type(provenance: dict | None) -> str:
    return (provenance or {}).get("source_type", "manual")


def build_listing_images(design: Path, cfg: dict, rooms: list[str] | None,
                         closeup: tuple[int, int] | None, fresh_rooms: bool = False) -> list[str]:
    """(Re)build listing-images/ from the finished upscale (or the plain one). Returns notes.
    The rooms come from the design's rooms.json; fresh_rooms (or none recorded yet) chooses them again."""
    out = design / "listing-images"
    if out.exists():
        shutil.rmtree(out)
    with Image.open(master_image(design / "source")) as im:
        up = im.convert("RGB")
    rooms, notes = choose_rooms_for(design, up, cfg, rooms, fresh=fresh_rooms)
    _paths, room_notes = make_room_images(up, out, cfg, rooms)
    notes += room_notes
    make_code_images(up, out, cfg, closeup)
    if has_both(design):
        with Image.open(master_image(other_dir(design))) as im:
            other = im.convert("RGB")
        notes += make_orientation_images(up, other, out, cfg, rooms)[1]
    if cfg["video"]["enabled"]:
        notes += build_video(design, cfg, rooms)
    return notes


def build_video(design: Path, cfg: dict, rooms: list[str] | None = None) -> list[str]:
    """Make listing-images/video-etsy.mp4. A failure is a note, not a failed design."""
    print("  listing video ...")
    try:
        path = make_video(design, cfg, rooms)
    except VideoError as e:
        print(f"  WARNING: no video: {e}")
        return [f"no video: {e}"]
    print(f"  video: {path.stat().st_size / 1e6:.1f} MB")
    return []


def build_pinterest(design: Path, cfg: dict, rooms: list[str] | None = None, text: bool = True) -> list[str]:
    """The two Pinterest pins and pinterest.md. A failure is a note, not a failed design."""
    print("  Pinterest pins ...")
    try:
        return make_pinterest(design, cfg, rooms, text=text)
    except (OSError, ValueError) as e:
        print(f"  WARNING: no pins: {e}")
        return [f"no pins: {e}"]


def note_on(design: Path, designs_dir: Path, notes: list[str]) -> None:
    """Add notes to the design's row in index.csv (replacing older video/pin notes)."""
    row = next((r for r in IX.read_rows(designs_dir) if r["number"] == design.name[:3]), None)
    if row is None:
        return
    old = [n for n in row["notes"].split("; ") if n and not n.startswith(("no video", "no pins", "pinterest.md", "pin-room"))]
    IX.update_row(design.name[:3], designs_dir, notes="; ".join(old + notes))


def media(numbers: list[str], designs_dir: Path, cfg: dict, rooms: list[str] | None) -> int:
    """(Re)make the video, pins and pinterest.md of existing designs, without touching anything else."""
    failed = 0
    for number in numbers:
        design = IX.find_design(number, designs_dir)
        if design is None:
            print(f"No design {int(number):03d} in {designs_dir}")
            failed += 1
            continue
        print(f"{design.name}:")
        notes = build_video(design, cfg, rooms) if cfg["video"]["enabled"] else []
        if cfg["pinterest"]["enabled"]:
            notes += build_pinterest(design, cfg, rooms)
        note_on(design, designs_dir, notes)
        failed += bool(notes)
    return 1 if failed else 0


def gallery(numbers: list[str], cfg: dict, rooms: list[str] | None, add: bool) -> int:
    """The gallery wall: three approved designs in one room (listing image and pin)."""
    print(f"Gallery wall: {', '.join(f'{int(n):03d}' for n in numbers)}")
    try:
        folder, paths = make_gallery(numbers, cfg, rooms)
    except ValueError as e:
        print(f"  {e}")
        return 1
    for p in paths:
        print(f"  {p}")
    if add:
        for n in add_to_listings(numbers, paths[0], cfg):
            print(f"  {n}")
        print("  Designs already on Etsy: upload the NN-gallery-wall.jpg photo in Shop Manager. --redo and --refinish\n"
              "  rebuild listing-images, so add it again after those.")
    else:
        print("  To add gallery-wall.jpg to these listings after their own photos, run this again with --add-to-listings.")
    return 0


def run_finish(design: Path, cfg: dict) -> str:
    fc = cfg["finish"]
    steps = ["levels"] + [n for n, k in (("clarity", "clarity_amount"), ("sharpening", "sharpen_amount")) if fc[k] > 0]
    steps += ["saturation"] if fc["saturation"] != 1 else []
    print(f"  finish ({', '.join(steps)}) ...")
    info = finish_design(design / "source", design, cfg["finish"])
    print(f"  levels {info['black_point']}-{info['white_point']}; check finish-compare.jpg")
    return f"finish: levels {info['black_point']}-{info['white_point']}"


def make_other_version(design: Path, cfg: dict, do_finish: bool, label: str) -> list[str]:
    """source/other/: the painting in the other orientation (OpenAI extends it), upscaled and finished."""
    print("  other orientation (OpenAI extends the painting) ...")
    path, gbp = make_other(design, cfg, label)
    print(f"  {path.parent.name}/{path.name}: £{gbp:.3f}")
    print("  upscaling the other orientation ...")
    upscale(path, path.parent / "upscaled-4x.png", cfg)
    if do_finish:
        finish_design(path.parent, path.parent, cfg["finish"])
    return []


def write_print_files(design: Path, cfg: dict) -> list[str]:
    """print-files/: A4.jpg ... for one orientation; A4-landscape.jpg and A4-portrait.jpg ... for both.
    Returns warnings."""
    print("  print files ...")
    out, notes = design / "print-files", []
    jobs = [(design / "source", "")]
    if has_both(design):
        with Image.open(source_original(design)) as im:
            main = orientation_of(a_ratio_crop(im))
        jobs = [(design / "source", f"-{main}"), (other_dir(design), f"-{flip(main)}")]
    if out.exists():
        for old in out.glob("*.jpg"):
            old.unlink()
    for src, suffix in jobs:
        for pf in make_print_files(master_image(src), out, cfg, suffix):
            if pf.warning:
                notes.append(pf.warning)
                print(f"  WARNING: {pf.warning}")
    return notes


def process_image(src: Path, designs_dir: Path, cfg: dict, rooms: list[str] | None = None,
                  closeup: tuple[int, int] | None = None, do_finish: bool = True, both: bool = False) -> dict:
    """Process one inbox painting into designs_dir/NNN-name. Returns its index.csv row.

    Work happens in a hidden .work-* folder, renamed at the end; on any error it is removed
    and the painting stays in the inbox."""
    number = IX.next_number(designs_dir)
    name = slugify(src.stem)
    final = designs_dir / f"{number:03d}-{name}"
    work = designs_dir / f".work-{number:03d}-{name}"
    sidecar = src.with_suffix(".json")
    if work.exists():
        shutil.rmtree(work)
    notes: list[str] = []
    try:
        with Image.open(src) as im:
            im.load()
            art = a_ratio_crop(im)
            orientation = "portrait" if art.height > art.width else "landscape"
            source_dir = work / "source"
            source_dir.mkdir(parents=True)
            shutil.copy2(src, source_dir / f"original{src.suffix.lower()}")
            # Upscayl reads png/jpg/webp only, so give it a PNG copy
            tmp_in = source_dir / "_upscale-input.png"
            im.convert("RGB").save(tmp_in)
        provenance = None
        if sidecar.exists():
            provenance = json.loads(sidecar.read_text(encoding="utf-8"))
            shutil.copy2(sidecar, source_dir / "provenance.json")

        print("  upscaling ...")
        upscale(tmp_in, source_dir / "upscaled-4x.png", cfg)
        tmp_in.unlink()
        if do_finish:
            run_finish(work, cfg)

        if both:
            try:
                notes += make_other_version(work, cfg, do_finish, label=name)
            except (OpenAIPaintError, UpscaleError, OSError) as e:   # the design is still fine in one orientation
                shutil.rmtree(other_dir(work), ignore_errors=True)
                notes.append(f"one orientation only: {e}")
                print(f"  WARNING: no second orientation: {e}")
        notes += write_print_files(work, cfg)

        print("  listing images ...")
        room_notes = build_listing_images(work, cfg, rooms, closeup)
        for n in room_notes:
            print(f"  {n}")
        notes += room_notes
        work.rename(final)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise

    src.unlink()
    if sidecar.exists():
        sidecar.unlink()
    if has_both(final):
        orientation = f"{orientation}+{flip(orientation)}"
    return IX.add_row(designs_dir, number=f"{number:03d}", name=name, orientation=orientation,
                      upscale_model=cfg["upscayl"]["model"], source_type=source_type(provenance),
                      notes="; ".join(n for n in notes if not n.startswith(("01-02:", "03:", "11:"))))


def pick_section(design: Path, cfg: dict) -> list[str]:
    """The design's Etsy shop section (section.json): its theme's, or one Claude picks. A failure is a note."""
    print("  shop section ...")
    try:
        section, why = choose_section(design, cfg)
    except Exception as e:  # noqa: BLE001 - Claude or a bad answer: the design is still fine
        print(f"  WARNING: no section chosen ({e}); pick one on the review page")
        return [f"no section: {e}"]
    print(f"  section: {section} ({why})")
    return []


def write_text(design: Path, number: str, designs_dir: Path, cfg: dict) -> int:
    """Write listing.md with Claude, report, and record any problem in index.csv notes."""
    print("  listing text (Claude) ...")
    note = ""
    try:
        res = write_listing(design, cfg)
    except ListingTextError as e:
        note = f"listing.md not written: {e}"
        print(f"  WARNING: {note}\n  Try again later with:  python process.py --text {number}")
    else:
        if res.passed:
            print(f"  listing.md written and checked ({res.attempts} attempt{'s' if res.attempts > 1 else ''})")
        else:
            note = f"listing.md fails the check: {'; '.join(res.problems)}"
            print(f"  WARNING: {note}\n  Fix listing.md by hand, or try again:  python process.py --text {number}")
        if res.notes and res.notes.strip().lower() != "rooms suit the painting.":
            print(f"  Claude on the rooms: {res.notes}")
            note = "; ".join(n for n in (note, f"rooms: {res.notes}") if n)
    rows = {r["number"]: r for r in IX.read_rows(designs_dir)}
    row = rows.get(f"{int(number):03d}")
    if row is not None:
        old = [n for n in row["notes"].split("; ") if n and not n.startswith(("listing.md ", "rooms: "))]
        IX.update_row(number, designs_dir, notes="; ".join(old + ([note] if note else [])))
    return 0 if not note.startswith("listing.md") else 1


def text_only(number: str, designs_dir: Path, cfg: dict) -> int:
    design = IX.find_design(number, designs_dir)
    if design is None:
        print(f"No design {int(number):03d} in {designs_dir}")
        return 1
    print(f"{design.name}:")
    status = write_text(design, number, designs_dir, cfg)
    if (design / "listing.prev.md").exists():
        print("  (the previous version is in listing.prev.md)")
    return status


def refinish(number: str, designs_dir: Path, cfg: dict) -> int:
    """Re-apply the finish with the current settings; rebuild print files and listing images."""
    design = IX.find_design(number, designs_dir)
    if design is None:
        print(f"No design {int(number):03d} in {designs_dir}")
        return 1
    print(f"Finishing {design.name} again ...")
    run_finish(design, cfg)
    if has_both(design):
        finish_design(other_dir(design), other_dir(design), cfg["finish"])
    write_print_files(design, cfg)
    print("  listing images ...")
    build_listing_images(design, cfg, None, None)
    row = next((r for r in IX.read_rows(designs_dir) if r["number"] == design.name[:3]), {})
    if row.get("status") in ("draft", "listed"):
        print("  This design is already on Etsy: its photos there are the old ones. Re-upload them in Shop Manager.")
    print(f"Done. Open {design / 'finish-compare.jpg'}")
    return 0


def redo(number: str, designs_dir: Path, cfg: dict, rooms: list[str] | None,
         closeup: tuple[int, int] | None) -> int:
    design = IX.find_design(number, designs_dir)
    if design is None:
        print(f"No design {int(number):03d} in {designs_dir}")
        return 1
    print(f"Rebuilding listing images for {design.name} ...")
    notes = build_listing_images(design, cfg, rooms, closeup, fresh_rooms=True)
    if cfg["pinterest"]["enabled"] and not is_twin(design):   # a split-off orientation has no pins
        notes += build_pinterest(design, cfg, text=False)     # the pin follows the new hero room
    for n in notes:
        print(f"  {n}")
    keep = "; ".join(n for n in notes if not n.startswith(("01-02:", "03:", "11:")))
    try:
        IX.update_row(number, designs_dir, notes=keep)
    except KeyError as e:
        print(f"  note: {e}")
    print(f"Done: {design / 'listing-images'}")
    return 0


def split(numbers: list[str], designs_dir: Path, cfg: dict) -> int:
    """Split two-orientation designs into one listing per orientation (pipeline/split.py)."""
    failed = 0
    for number in numbers:
        design = IX.find_design(number, designs_dir)
        if design is None:
            print(f"No design {int(number):03d}")
            failed += 1
            continue
        done_twin = twin_info(design).get("twin")
        twin = IX.find_design(done_twin, designs_dir) if done_twin else None
        if twin is not None and (twin / "listing.md").exists():
            print(f"{design.name} is already split ({twin.name})")
            continue
        if twin is None:
            print(f"Splitting {design.name} ...")
            try:
                twin = split_files(design, designs_dir, cfg)
            except SplitError as e:
                print(f"  ERROR: {e}")
                failed += 1
                continue
            print(f"  {twin.name}: the {twin.name.rsplit('-', 1)[-1]} version, SKU "
                  f"{(twin / 'sku.txt').read_text(encoding='utf-8').strip()}")
            print(f"  {design.name}: rebuilding its 9 listing photos (same rooms) ...")
            for n in build_listing_images(design, cfg, None, None):
                print(f"    {n}")
        else:
            print(f"Finishing the split of {design.name} into {twin.name} ...")
        print(f"  {twin.name}: listing photos ...")
        notes = build_listing_images(twin, cfg, None, None)
        for n in notes:
            print(f"    {n}")
        base = {r["number"]: r for r in IX.read_rows(designs_dir)}[twin.name[:3]]["notes"]
        IX.update_row(twin.name[:3], designs_dir, notes="; ".join(
            [base] + [n for n in notes if not n.startswith(("01-02:", "03:", "11:"))]))
        if write_text(twin, twin.name[:3], designs_dir, cfg):
            failed += 1
        print(f"  done: {twin.name} is ready to review; {design.name} needs: python send_to_etsy.py --update "
              f"{int(design.name[:3])}")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--compare-models", action="store_true",
                    help="upscale the first inbox image (or --image) with every compare model")
    ap.add_argument("--image", type=Path, help="image to use with --compare-models")
    ap.add_argument("--set-model", metavar="NAME", help="save the chosen Upscayl model in config.toml")
    ap.add_argument("--redo", metavar="NNN", help="rebuild the listing images of an existing design")
    ap.add_argument("--rooms", metavar="HERO,SECOND", help="room ids for images 01-02 and 03")
    ap.add_argument("--text", metavar="NNN", help="(re)write an existing design's listing.md with Claude")
    ap.add_argument("--no-text", action="store_true", help="don't write listing.md for new designs")
    ap.add_argument("--no-finish", action="store_true", help="skip the finish step (levels and colour)")
    ap.add_argument("--single", action="store_true",
                    help="offer new designs in their own orientation only (no landscape+portrait version)")
    ap.add_argument("--refinish", metavar="NNN", help="re-apply the finish to an existing design")
    ap.add_argument("--closeup", metavar="X,Y", help="top-left of the texture close-up, in upscale pixels")
    ap.add_argument("--no-video", action="store_true", help="don't make the Etsy listing video")
    ap.add_argument("--split", metavar="NNN,NNN",
                    help="split two-orientation designs into one listing per orientation (for PrintShrimp)")
    ap.add_argument("--media", metavar="NNN,NNN", help="(re)make the video, pins and pinterest.md of existing designs")
    ap.add_argument("--no-pins", action="store_true", help="don't make Pinterest pins and pinterest.md")
    ap.add_argument("--gallery", metavar="NNN,NNN,NNN", help="a gallery wall of 3 approved designs (--rooms ID to pick the room)")
    ap.add_argument("--add-to-listings", action="store_true", help="with --gallery: add it to each design as listing image 10")
    args = ap.parse_args()
    cfg = load_config()
    if args.no_video:
        cfg["video"]["enabled"] = False
    if args.no_pins:
        cfg["pinterest"]["enabled"] = False
    rooms = args.rooms.split(",") if args.rooms else None
    closeup = tuple(int(v) for v in args.closeup.split(",")) if args.closeup else None

    try:
        if args.set_model:
            set_model(args.set_model, cfg)
            print(f"Saved model = {args.set_model} in config.toml")
            return 0
        if args.compare_models:
            src = args.image or next(iter(inbox_images()), None)
            if src is None:
                print("No image in inbox/ to compare with.")
                return 1
            out_dir = IX.DESIGNS_DIR / "_model-compare" / src.stem
            print(f"Comparing models on {src.name} -> {out_dir}")
            sheet = compare_models(src, out_dir, cfg)
            print(f"Done. Open {sheet} and pick a model, then run:\n"
                  f"  python process.py --set-model <model-name>")
            return 0
    except UpscaleError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    if args.gallery:
        return gallery([n.strip() for n in args.gallery.split(",") if n.strip()], cfg, rooms, args.add_to_listings)
    if args.split:
        return split([n.strip() for n in args.split.split(",") if n.strip()], IX.DESIGNS_DIR, cfg)
    if args.media:
        return media([n.strip() for n in args.media.split(",") if n.strip()], IX.DESIGNS_DIR, cfg, rooms)
    if args.text:
        return text_only(args.text, IX.DESIGNS_DIR, cfg)
    if args.redo:
        return redo(args.redo, IX.DESIGNS_DIR, cfg, rooms, closeup)
    if args.refinish:
        return refinish(args.refinish, IX.DESIGNS_DIR, cfg)

    images = inbox_images()
    if not images:
        print("Inbox is empty: nothing to do.")
        return 0
    failed = 0
    for src in images:
        print(f"{src.name}:")
        try:
            row = process_image(src, IX.DESIGNS_DIR, cfg, rooms, closeup,
                                do_finish=cfg["finish"]["enabled"] and not args.no_finish,
                                both=cfg["orientations"]["both"] and not args.single)
        except Exception as e:  # noqa: BLE001 - report and carry on with the next painting
            failed += 1
            print(f"  FAILED, left in inbox: {e}")
            if not isinstance(e, (UpscaleError, OSError, ValueError)):
                traceback.print_exc()
            continue
        design = IX.find_design(row["number"], IX.DESIGNS_DIR)
        text = cfg["listing_text"]["auto"] and not args.no_text
        if text:
            write_text(design, row["number"], IX.DESIGNS_DIR, cfg)
        note_on(design, IX.DESIGNS_DIR, pick_section(design, cfg))
        if cfg["pinterest"]["enabled"]:
            note_on(design, IX.DESIGNS_DIR, build_pinterest(design, cfg, rooms, text=text))
        row = next(r for r in IX.read_rows(IX.DESIGNS_DIR) if r["number"] == row["number"])
        print(f"  done: designs/{row['number']}-{row['name']} ({row['orientation']})"
              + (f"\n  notes: {row['notes']}" if row["notes"] else ""))
        if has_both(design) and cfg["orientations"].get("split", True):
            # PrintShrimp holds one file per size, so each orientation becomes its own listing
            split([row["number"]], IX.DESIGNS_DIR, cfg)
    print(f"\n{len(images) - failed} processed, {failed} failed." if failed else
          f"\n{len(images)} processed. Status is 'processed' in designs/index.csv.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
