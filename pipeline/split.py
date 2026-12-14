"""Split a two-orientation design into two one-orientation designs, one per Etsy listing.

PrintShrimp matches an order to a product by SKU and holds one print file per size, so one listing
can't sell both a landscape and a portrait A3. A design made in both orientations (source/other/) is
therefore split:

  - the design keeps its main orientation, its number, its Etsy listing and its SKU (SO-045): its
    print files become A4.jpg ..., the "landscape or portrait" sizes line goes from listing.md and
    its listing photos are rebuilt as the usual 9 (same rooms);
  - the other orientation becomes a new design, NNN-<name>-portrait (or -landscape), with its own
    SKU (SO-045-P, in sku.txt), print files, listing photos, video and listing text, filed in the
    same shop section, with no Pinterest pins (the main design's pins already show the painting).
    It's 'processed', so it goes to the review page like any new design.

twin.json links them: {"of": "045", "orientation": "portrait"} in the new design, and
{"twin": "049"} in the main one.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from PIL import Image

from . import index as IX
from .orientations import flip, has_both, orientation_of, other_dir, source_original
from .printfiles import a_ratio_crop

SIZES = ("A4", "A3", "A2")


class SplitError(Exception):
    pass


def twin_info(design: Path) -> dict:
    p = design / "twin.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def is_twin(design: Path) -> bool:
    """A design split off another one (the second orientation of a painting)."""
    return bool(twin_info(design).get("of"))


def one_orientation_sizes_line(cfg: dict) -> str:
    m = re.search(r"^Available in .*:$", cfg["listing"]["template"], flags=re.M)
    return m.group(0) if m else "Available in three sizes, each unframed or framed:"


def split_files(design: Path, designs_dir: Path, cfg: dict) -> Path:
    """Move the files: the second orientation into a new design folder; the main design's print
    files and listing.md to one orientation. Returns the new folder. No Etsy, no Claude, no images."""
    if not has_both(design):
        raise SplitError(f"{design.name} isn't in two orientations (no source/other/)")
    if twin_info(design).get("twin"):
        raise SplitError(f"{design.name} is already split (twin {twin_info(design)['twin']})")
    with Image.open(source_original(design)) as im:
        main = orientation_of(a_ratio_crop(im))
    other = flip(main)
    number = design.name[:3]
    for size in SIZES:
        for o in (main, other):
            if not (design / "print-files" / f"{size}-{o}.jpg").exists():
                raise SplitError(f"{design.name}: print-files/{size}-{o}.jpg is missing")

    new_number = f"{IX.next_number(designs_dir):03d}"
    twin = designs_dir / f"{new_number}-{design.name[4:]}-{other}"
    src = twin / "source"
    src.mkdir(parents=True)
    od = other_dir(design)
    for name in ("original.png", "upscaled-4x.png", "finished-4x.png"):
        if (od / name).exists():
            shutil.move(str(od / name), src / name)
    if (od / "finish-compare.jpg").exists():
        shutil.move(str(od / "finish-compare.jpg"), twin / "finish-compare.jpg")
    for name in ("provenance.json",):
        if (design / "source" / name).exists():
            shutil.copy2(design / "source" / name, src / name)
    if (design / "section.json").exists():
        shutil.copy2(design / "section.json", twin / "section.json")
    (twin / "print-files").mkdir()
    for size in SIZES:
        shutil.move(str(design / "print-files" / f"{size}-{other}.jpg"), twin / "print-files" / f"{size}.jpg")
        (design / "print-files" / f"{size}-{main}.jpg").rename(design / "print-files" / f"{size}.jpg")
    shutil.rmtree(od)

    suffix = "P" if other == "portrait" else "L"
    (twin / "sku.txt").write_text(f"SO-{number}-{suffix}\n", encoding="utf-8")
    (twin / "twin.json").write_text(json.dumps({"of": number, "orientation": other}, indent=2), encoding="utf-8")
    (design / "twin.json").write_text(json.dumps({"twin": new_number, "orientation": main}, indent=2),
                                      encoding="utf-8")

    listing = design / "listing.md"
    if listing.exists():
        text = listing.read_text(encoding="utf-8")
        listing.write_text(re.sub(r"^Available in .*:$", one_orientation_sizes_line(cfg), text, count=1,
                                  flags=re.M), encoding="utf-8")

    rows = {r["number"]: r for r in IX.read_rows(designs_dir)}
    row = rows[number]
    IX.update_row(number, designs_dir, orientation=main)
    IX.add_row(designs_dir, number=new_number, name=twin.name[4:], orientation=other,
               upscale_model=row["upscale_model"], source_type=row["source_type"],
               notes=f"{other} version of {number}, split off for PrintShrimp")
    return twin
