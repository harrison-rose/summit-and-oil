"""Check a design's listing.md against the shop's rules.

    python check_listing.py            check every design that has a listing.md
    python check_listing.py 001        check one design
    python check_listing.py path\\to\\listing.md --source manual

listing.md format:

    ## Title
    <one line, 140 characters or fewer>

    ## Tags
    - tag one
    - ... (exactly 13, each 20 characters or fewer)

    ## Description
    <text>

Checks: title length, 13 unique tags of 20 characters or fewer, the AI disclosure for the
design's source type, the delivery wording, sizes in cm, paper, frames, "Print only", and no
"£", "GBP" or "Royal Mail". The rules live in config.toml [listing].
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pipeline import index as IX
from pipeline import load_config
from pipeline.listing_text import check, parse, source_type_for

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="*", help="design numbers (001) or listing.md paths")
    ap.add_argument("--source", help="source type, when checking a listing.md path outside designs/")
    args = ap.parse_args()
    cfg = load_config()

    jobs: list[tuple[Path, str]] = []
    if not args.targets:
        for d in IX.design_folders():
            if (d / "listing.md").exists():
                jobs.append((d / "listing.md", source_type_for(d)))
        if not jobs:
            print("No listing.md files yet.")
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
        problems = check(path.read_text(encoding="utf-8"), stype, cfg)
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
