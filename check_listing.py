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
import re
import sys
from pathlib import Path

from pipeline import load_config
from pipeline import index as IX

_DASHES = str.maketrans({"–": "-", "—": "-", "‑": "-", "×": "x", " ": " "})


def normalise(text: str) -> str:
    """Compare text loosely: any dash, × or x, and runs of spaces count the same."""
    return re.sub(r"\s+", " ", text.translate(_DASHES)).strip().lower()


def parse(text: str) -> dict:
    sections: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            current = m.group(1).strip().lower()
            sections[current] = []
        elif current:
            sections[current].append(line)
    title = " ".join(l.strip() for l in sections.get("title", []) if l.strip())
    tags = [re.sub(r"^[-*]\s*", "", l).strip() for l in sections.get("tags", []) if l.strip()]
    description = "\n".join(sections.get("description", [])).strip()
    return {"title": title, "tags": tags, "description": description, "sections": list(sections)}


def check(text: str, source_type: str, cfg: dict) -> list[str]:
    """Return a list of problems (empty = pass)."""
    rules = cfg["listing"]
    listing = parse(text)
    problems = []
    for needed in ("title", "tags", "description"):
        if needed not in listing["sections"]:
            problems.append(f"missing the '## {needed.capitalize()}' section")

    title = listing["title"]
    if not title:
        problems.append("title is empty")
    elif len(title) > rules["title_max"]:
        problems.append(f"title is {len(title)} characters (max {rules['title_max']})")

    tags = listing["tags"]
    if len(tags) != rules["tag_count"]:
        problems.append(f"{len(tags)} tags (need exactly {rules['tag_count']})")
    for tag in tags:
        if len(tag) > rules["tag_max"]:
            problems.append(f"tag '{tag}' is {len(tag)} characters (max {rules['tag_max']})")
    dupes = {t for t in tags if [x.lower() for x in tags].count(t.lower()) > 1}
    if dupes:
        problems.append(f"duplicate tags: {', '.join(sorted(dupes))}")

    body = listing["description"]
    norm = normalise(body)
    disclosure = rules["disclosures"].get(source_type)
    if disclosure is None:
        problems.append(f"no approved AI disclosure for source type '{source_type}' in config.toml")
    elif normalise(disclosure) not in norm:
        problems.append(f"the approved AI disclosure for '{source_type}' is missing or reworded")
    for phrase in rules["required"]:
        if normalise(phrase) not in norm:
            problems.append(f"description is missing: \"{phrase}\"")
    everything = "\n".join([title, *tags, body])
    for word in rules["banned"]:
        if word.lower() in everything.lower():
            problems.append(f"contains \"{word}\" (not allowed)")
    return problems


def source_type_for(design: Path) -> str:
    m = re.match(r"^(\d+)-", design.name)
    row = next((r for r in IX.read_rows(design.parent) if m and r["number"] == f"{int(m.group(1)):03d}"), None)
    return (row or {}).get("source_type") or "manual"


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
