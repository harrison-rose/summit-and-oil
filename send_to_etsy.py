"""Send an approved design to Etsy as a draft listing (the review page's Approve runs this).

    python send_to_etsy.py 001
    python send_to_etsy.py --update 001 12 13

--update brings listings already on Etsy (draft or live) up to date with their design folders:
title, description, tags, category, return policy, the 9 photos (replaced in place) and prices.
The video is kept, and it never publishes or unpublishes a listing.

    python send_to_etsy.py --stock 001 12 13

--stock resets only the sizes, frames, prices and stock ([etsy] quantity_per_option) on listings
already on Etsy, for example after a sale runs the stock down or a price changes.

    python send_to_etsy.py --sections 001 12 13

--sections files listings already on Etsy into their shop section (designs/NNN/section.json) and
changes nothing else. New listings are filed on Approve.

Creates the listing (title, tags, description, shipping and processing profiles, production
partner), uploads the 9 images in order, and sets the 12 size and frame options with the prices
in config.toml. If it stops part-way, run it again: it carries on (designs/NNN/etsy.json).
"""
from __future__ import annotations

import sys

from pipeline import index as IX
from pipeline import load_config
from pipeline.etsy import EtsyError, inventory, send_design, set_section, set_stock, update_design
from pipeline.listing_text import check_design

DESIGNS = IX.DESIGNS_DIR


def update(numbers: list[str], cfg: dict) -> int:
    failed = 0
    rows = {r["number"]: r for r in IX.read_rows(DESIGNS)}
    for raw in numbers:
        number = f"{int(raw):03d}"
        design = IX.find_design(number, DESIGNS)
        if design is None or number not in rows:
            print(f"No design {number}")
            failed += 1
            continue
        problems = check_design((design / "listing.md").read_text(encoding="utf-8"), design, cfg)
        if problems:
            print(f"{number}: listing.md fails the check, not updated:\n" + "\n".join(f"  - {p}" for p in problems))
            failed += 1
            continue
        print(f"Updating {design.name} on Etsy ...")
        try:
            update_design(design, cfg)
        except EtsyError as e:
            print(f"ERROR: {e}\nSafe to run again: python send_to_etsy.py --update {number}")
            failed += 1
            continue
        print(f"Done: {number} is up to date on Etsy.\n  {rows[number]['etsy_url']}")
    return 1 if failed else 0


def stock(numbers: list[str], cfg: dict) -> int:
    failed = 0
    for raw in numbers:
        number = f"{int(raw):03d}"
        design = IX.find_design(number, DESIGNS)
        try:
            if design is None:
                raise EtsyError("no such design")
            set_stock(design, cfg)
            options = len(inventory(cfg, design)["products"])
            print(f"{number}: stock {cfg['etsy']['quantity_per_option']}, {options} options and prices set")
        except EtsyError as e:
            print(f"{number}: ERROR {e}")
            failed += 1
    return 1 if failed else 0


def sections(numbers: list[str], cfg: dict) -> int:
    failed = 0
    for raw in numbers:
        number = f"{int(raw):03d}"
        design = IX.find_design(number, DESIGNS)
        try:
            if design is None:
                raise EtsyError("no such design")
            print(f"{number}: filed in \"{set_section(design, cfg)}\"")
        except EtsyError as e:
            print(f"{number}: ERROR {e}")
            failed += 1
    return 1 if failed else 0


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "--sections" and all(a.isdigit() for a in sys.argv[2:]):
        return sections(sys.argv[2:], load_config())
    if len(sys.argv) >= 3 and sys.argv[1] == "--stock" and all(a.isdigit() for a in sys.argv[2:]):
        return stock(sys.argv[2:], load_config())
    if len(sys.argv) >= 3 and sys.argv[1] == "--update" and all(a.isdigit() for a in sys.argv[2:]):
        return update(sys.argv[2:], load_config())
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        print(__doc__)
        return 1
    number = f"{int(sys.argv[1]):03d}"
    cfg = load_config()
    design = IX.find_design(number, DESIGNS)
    row = next((r for r in IX.read_rows(DESIGNS) if r["number"] == number), None)
    if design is None or row is None:
        print(f"No design {number}")
        return 1
    if row["status"] not in ("approved", "draft"):
        print(f"{number} is '{row['status']}': approve it on the review page first")
        return 1
    problems = check_design((design / "listing.md").read_text(encoding="utf-8"), design, cfg)
    if problems:
        print(f"{number}: listing.md fails the check, not sent:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    print(f"Sending {design.name} to Etsy ...")
    try:
        result = send_design(design, cfg)
    except EtsyError as e:
        print(f"ERROR: {e}\nNothing is lost: fix the problem and send it again (Approve, or python send_to_etsy.py {number}).")
        return 1
    status = "listed" if result.get("published") else "draft"
    IX.update_row(number, DESIGNS, status=status, etsy_listing_id=result["listing_id"], etsy_url=result["url"])
    print(f"Done: {number} is a {'live listing' if status == 'listed' else 'draft on Etsy'}.\n  {result['url']}")
    if status == "draft":
        print("  Check it in Shop Manager and press Publish when you're happy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
