"""Check a design's listing.md against the shop's rules.

    python check_listing.py            check every design that has a listing.md (except rejected ones)
    python check_listing.py 001        check one design
    python check_listing.py path\\to\\listing.md --source manual

listing.md format:

    ## Title
    <one line, 140 characters or fewer>

    ## Tags
    - tag one
    - ... (exactly 13, each 20 characters or fewer)

    ## Description
    <intro paragraph>

    SIZES
    ... (config.toml [listing] template, word for word)
    PLEASE NOTE
    <the AI disclosure>
    Colours may vary slightly between screens.

Checks:
- title length, and 13 unique tags of 20 characters or fewer;
- the AI disclosure for the design's source type, under PLEASE NOTE;
- an intro paragraph, then SIZES, PRINT, FRAMES, DELIVERY, WHAT YOU RECEIVE and PLEASE NOTE, each
  alone on its line, in that order;
- the required wording: delivery, sizes in cm, paper, frames, the WHAT YOU RECEIVE line and
  "Colours may vary slightly between screens.";
- no "£", "GBP" or "Royal Mail";
- no real place names (Alps, Swiss, Lake District ...) unless the design's source/provenance.json
  records "location".
The rules live in config.toml [listing].
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pipeline import index as IX
from pipeline import load_config
from pipeline.listing_text import check, has_both, location_for, parse, source_type_for
from pipeline.themes import theme_for

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="*", help="design numbers (001) or listing.md paths")
    ap.add_argument("--source", help="source type, when checking a listing.md path outside designs/")
    args = ap.parse_args()
    cfg = load_config()

    jobs: list[tuple[Path, str]] = []
    skipped = 0
    if not args.targets:
        rejected = {r["number"] for r in IX.read_rows() if r["status"] == "rejected"}
        for d in IX.design_folders():
            if not (d / "listing.md").exists():
                continue
            if d.name[:3] in rejected:          # rejected designs aren't going to Etsy: name one to check it anyway
                skipped += 1
                continue
            jobs.append((d / "listing.md", source_type_for(d)))
        if skipped:
            print(f"(skipping {skipped} rejected design{'s' if skipped != 1 else ''}; "
                  "name one to check it, e.g. check_listing.py 003)")
        if not jobs:
            print("No listing.md files to check.")
            return 0
    for t in args.targets:
        if t.isdigit():
            d = IX.find_design(t)
            if d is None:
                print(f"{t}: no such design")
                return 1
            jobs.append((d / "listing.md", source_type_for(d)))
        else:
            p = Path(t)
            jobs.append((p, args.source or (source_type_for(p.parent) if p.parent.name[:1].isdigit() else "manual")))

    failed = 0
    for path, stype in jobs:
        label = path.parent.name if path.name == "listing.md" else str(path)
        if not path.exists():
            print(f"FAIL  {label}: no listing.md")
            failed += 1
            continue
        problems = check(path.read_text(encoding="utf-8"), stype, cfg, location_for(path.parent), theme_for(path.parent),
                         has_both(path.parent))
        if problems:
            failed += 1
            print(f"FAIL  {label}")
            for pr in problems:
                print(f"      - {pr}")
        else:
            listing = parse(path.read_text(encoding="utf-8"))
            print(f"PASS  {label}  (title {len(listing['title'])} chars, {len(listing['tags'])} tags, "
                  f"disclosure: {stype})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
