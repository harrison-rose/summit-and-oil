"""Copy Pinterest pins and their text into one folder in Downloads, ready to post from any device.

    python export_pins.py                 listed designs whose pins haven't been exported yet
    python export_pins.py 014 16 17       these designs (exported before or not)
    python export_pins.py --all           every listed design

Makes Downloads\\summit-and-oil-pins-YYYY-MM-DD\\ (and a .zip of it) with:
  NNN-name-room.jpg, NNN-name-artwork.jpg   the two pins of each design (1000x1500)
  PINS.md                                    for each design: pin title, description, board and the
                                             live Etsy link to put on both pins
Only listed (live) designs are exported, because a pin must link to a page buyers can open; a draft
named on the command line is skipped with a note. Exported designs are remembered in
designs\\_pins-exported.json, so the next plain run gives only new ones.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import sys
from pathlib import Path

from pipeline import index as IX
from pipeline.split import is_twin

DESIGNS = IX.DESIGNS_DIR
EXPORTED = DESIGNS / "_pins-exported.json"
DOWNLOADS = Path.home() / "Downloads"
LIVE = ("listed", "printshrimp")


def pin_text(design: Path) -> dict:
    """The Title, Description and Board sections of pinterest.md."""
    sections, current = {}, None
    for line in (design / "pinterest.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            current = line[3:].strip().lower()
            sections[current] = []
        elif current:
            sections[current].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("numbers", nargs="*", help="design numbers (default: listed designs not exported yet)")
    ap.add_argument("--all", action="store_true", help="every listed design")
    args = ap.parse_args()

    rows = {r["number"]: r for r in IX.read_rows(DESIGNS)}
    done = set(json.loads(EXPORTED.read_text(encoding="utf-8"))) if EXPORTED.exists() else set()
    if args.numbers:
        wanted = [f"{int(n):03d}" for n in args.numbers]
    else:
        wanted = [n for n, r in sorted(rows.items()) if r["status"] in LIVE and (args.all or n not in done)
                  and not is_twin(IX.find_design(n, DESIGNS) or DESIGNS)]   # a split-off orientation has no pins
    if not wanted:
        print("Nothing new to export: every listed design's pins have been exported already.\n"
              "  Use --all for every listed design, or name designs, e.g. python export_pins.py 014 16")
        return 0

    out = DOWNLOADS / f"summit-and-oil-pins-{dt.date.today():%Y-%m-%d}"
    out.mkdir(parents=True, exist_ok=True)
    notes, exported = [], []
    for number in wanted:
        row, design = rows.get(number), IX.find_design(number, DESIGNS)
        if row is None or design is None:
            print(f"  {number}: no such design, skipped")
            continue
        if row["status"] not in LIVE:
            print(f"  {number}: is '{row['status']}', not live on Etsy yet, skipped (publish it first)")
            continue
        pins = [design / "pinterest" / "pin-room.jpg", design / "pinterest" / "pin-artwork.jpg"]
        if not all(p.exists() for p in pins) or not (design / "pinterest.md").exists():
            print(f"  {number}: pins or pinterest.md missing, skipped (python process.py --media {number})")
            continue
        names = []
        for p in pins:
            name = f"{design.name}-{p.stem.removeprefix('pin-')}.jpg"
            shutil.copy2(p, out / name)
            names.append(name)
        t = pin_text(design)
        notes.append(f"## {design.name}\n\n"
                     f"**Pins:** {names[0]} (room), {names[1]} (artwork close-up)\n\n"
                     f"**Board:** {t.get('board', '')}\n\n"
                     f"**Link (put on both pins):** {row['etsy_url']}\n\n"
                     f"**Title:**\n{t.get('title', '')}\n\n"
                     f"**Description:**\n{t.get('description', '')}\n")
        exported.append(number)
        print(f"  {number}: {design.name}")

    if not exported:
        print("Nothing exported.")
        return 1
    # a second run on the same day adds to that day's PINS.md (a design exported again replaces its section)
    pins_md = out / "PINS.md"
    sections = {}
    if pins_md.exists():
        for block in pins_md.read_text(encoding="utf-8").split("\n## ")[1:]:
            block = "\n".join(l for l in block.splitlines() if not l.startswith("# "))   # drop board headings
            sections[block.split("\n", 1)[0].strip()] = "## " + block.strip() + "\n"
    for note in notes:
        sections[note.split("\n", 1)[0][3:].strip()] = note
    # grouped by board, so you can post one board at a time
    by_board: dict[str, list[str]] = {}
    for k in sorted(sections):
        m = re.search(r"\*\*Board:\*\* *(.*)", sections[k])
        by_board.setdefault((m.group(1).strip() if m else "") or "No board", []).append(sections[k])
    body = "".join(f"# Board: {b}\n\n" + "\n".join(by_board[b]) + "\n" for b in sorted(by_board))
    pins_md.write_text("# Summit & Oil pins to post\n\n" + body, encoding="utf-8")
    zip_path = shutil.make_archive(str(out), "zip", out)
    EXPORTED.write_text(json.dumps(sorted(done | set(exported)), indent=1), encoding="utf-8")
    print(f"\n{len(exported)} design{'s' if len(exported) > 1 else ''} ({2 * len(exported)} pins) -> {out}\n"
          f"  zip: {zip_path}\n"
          "  Post each pin with the title, description, board and link from PINS.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
