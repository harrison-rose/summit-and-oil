"""Copy print files into one folder per PrintShrimp product, ready to upload.

    python export_printshrimp.py                 live designs not uploaded to PrintShrimp yet
    python export_printshrimp.py 014 16 17       these designs
    python export_printshrimp.py --uploaded 1 12 13
                                                 after creating them in PrintShrimp: mark them done
    python export_printshrimp.py --list          which live designs still need a PrintShrimp product

Makes Downloads\\summit-and-oil-printshrimp-YYYY-MM-DD\\ with:
  SO-001\\A4.jpg, A3.jpg, A2.jpg     one folder per product, named by its SKU (300 DPI print files)
  PRODUCTS.md                       for each product: the SKU, a product name, its files and the
                                    Etsy listing, as a checklist

In PrintShrimp, each design is one product with that SKU and its three files. Every size and frame
option on the Etsy listing carries the same SKU, and PrintShrimp reads the size and frame colour
from the order; framed and unframed prints use the same files.

A design still offered in landscape AND portrait in one listing is skipped: PrintShrimp holds one
file per size, so a portrait order would print the landscape file. Split it into two listings first.
Designs marked with --uploaded get the status 'printshrimp' in designs\\index.csv and aren't
exported again (name them to export them anyway).
"""
from __future__ import annotations

import argparse
import datetime as dt
import shutil
import sys
from pathlib import Path

from pipeline import index as IX
from pipeline.etsy import design_sku
from pipeline.orientations import has_both

DESIGNS = IX.DESIGNS_DIR
DOWNLOADS = Path.home() / "Downloads"
SIZES = ("A4", "A3", "A2")


def product_name(design: Path) -> str:
    """'SO-001 Alpine Valley' from 001-alpine-valley."""
    return f"{design_sku(design)} " + design.name[4:].replace("-", " ").title()


def print_files(design: Path) -> dict[str, Path] | None:
    """A4/A3/A2 print files of a one-orientation design, or None if any is missing."""
    files = {s: design / "print-files" / f"{s}.jpg" for s in SIZES}
    return files if all(f.exists() for f in files.values()) else None


def ready(row: dict, design: Path | None) -> str:
    """'' if the design can become a PrintShrimp product, else why not."""
    if design is None:
        return "no such design"
    if row["status"] not in ("listed", "printshrimp"):
        return f"is '{row['status']}', not live on Etsy yet (publish it first)"
    if has_both(design):
        return "offers landscape and portrait in one listing: split it first"
    if print_files(design) is None:
        return "print files missing (python process.py --redo " + design.name[:3] + ")"
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("numbers", nargs="*", help="design numbers (default: live designs not uploaded yet)")
    ap.add_argument("--uploaded", action="store_true", help="mark the named designs as set up in PrintShrimp")
    ap.add_argument("--list", action="store_true", help="show which live designs still need a product")
    args = ap.parse_args()

    rows = {r["number"]: r for r in IX.read_rows(DESIGNS)}
    wanted = [f"{int(n):03d}" for n in args.numbers]

    if args.uploaded:
        if not wanted:
            print("Name the designs you've created in PrintShrimp, e.g. --uploaded 1 12 13")
            return 1
        for number in wanted:
            row = rows.get(number)
            if row is None or row["status"] not in ("listed", "printshrimp"):
                print(f"  {number}: {'no such design' if row is None else 'is ' + repr(row['status'])}, not marked")
                continue
            IX.update_row(number, DESIGNS, status="printshrimp")
            print(f"  {number}: marked as set up in PrintShrimp ({design_sku(IX.find_design(number, DESIGNS))})")
        return 0

    if args.list:
        todo = [(n, r) for n, r in sorted(rows.items()) if r["status"] == "listed"]
        done = sum(1 for r in rows.values() if r["status"] == "printshrimp")
        print(f"{done} design(s) set up in PrintShrimp; {len(todo)} live design(s) still need a product:")
        for n, r in todo:
            design = IX.find_design(n, DESIGNS)
            why = ready(r, design)
            print(f"  {design_sku(design) if design else n:<10} {design.name if design else n}"
                  + (f"   (not yet: {why})" if why else ""))
        return 0

    if not wanted:
        wanted = [n for n, r in sorted(rows.items()) if r["status"] == "listed"]
    out = DOWNLOADS / f"summit-and-oil-printshrimp-{dt.date.today():%Y-%m-%d}"
    notes, exported, to_split = [], [], []
    for number in wanted:
        row, design = rows.get(number), IX.find_design(number, DESIGNS)
        why = ready(row, design) if row else "no such design"
        if why.startswith("offers landscape and portrait") and not args.numbers:
            to_split.append(number)
            continue
        if why:
            print(f"  {number}: skipped, {why}")
            continue
        sku = design_sku(design)
        folder = out / sku
        folder.mkdir(parents=True, exist_ok=True)
        for size, f in print_files(design).items():
            shutil.copy2(f, folder / f"{size}.jpg")
        notes.append(f"- [ ] **{sku}**  (design {number}; product name: {product_name(design)})\n"
                     f"  - Files: `{sku}\\A4.jpg`, `A3.jpg`, `A2.jpg`\n"
                     f"  - Etsy: {row['etsy_url']}\n")
        exported.append(number)
        print(f"  {number}: {sku}  {design.name}")

    if to_split:
        print(f"  skipped {len(to_split)} design(s) offering landscape and portrait in one listing "
              f"({to_split[0]}-{to_split[-1]}): split them first, or a portrait order prints the landscape file")
    if not exported:
        print("Nothing to export." if args.numbers else
              "Nothing to export: every live design that can be is already set up in PrintShrimp.")
        return 1 if args.numbers else 0
    products = out / "PRODUCTS.md"
    # a second run on the same day adds to that day's checklist (a product exported again replaces its entry)
    blocks = {}
    if products.exists():
        body = products.read_text(encoding="utf-8").split("\nFor each one:")[0]
        for b in body.split("\n- [ ] ")[1:]:
            blocks[b.split("**")[1]] = "- [ ] " + b.strip("\n") + "\n"
    for note in notes:
        blocks[note.split("**")[1]] = note
    sku_to_number = {design_sku(d): d.name[:3] for d in (IX.find_design(n, DESIGNS) for n in rows) if d}
    in_list = " ".join(str(int(sku_to_number[k])) for k in sorted(blocks) if k in sku_to_number)
    products.write_text(
        "# Summit & Oil: PrintShrimp products to create\n\n"
        + "".join(blocks[k] for k in sorted(blocks))
        + "\nFor each one: in PrintShrimp, create a product with exactly this SKU and upload its three\n"
          "files (A4, A3, A2). Framed and unframed orders use the same files. Then mark them done:\n"
          "  .venv\\Scripts\\python export_printshrimp.py --uploaded " + in_list + "\n"
          "(or only the ones you've done so far)\n",
        encoding="utf-8")
    print(f"\n{len(exported)} product folder(s) -> {out}\n"
          f"  Checklist: {products}\n"
          f"  When they're created in PrintShrimp: .venv\\Scripts\\python export_printshrimp.py --uploaded "
          + " ".join(str(int(n)) for n in exported))
    return 0


if __name__ == "__main__":
    sys.exit(main())
