"""designs/index.csv: one row per design."""
from __future__ import annotations

import csv
import re
from datetime import date
from pathlib import Path

from . import ROOT

DESIGNS_DIR = ROOT / "designs"
COLUMNS = ["number", "name", "date", "orientation", "upscale_model", "source_type", "status",
           "etsy_listing_id", "etsy_url", "notes"]
STATUSES = ["processed", "approved", "rejected", "draft", "listed", "printshrimp"]
_FOLDER = re.compile(r"^(\d{3,})-(.+)$")


def index_path(designs_dir: Path = DESIGNS_DIR) -> Path:
    return designs_dir / "index.csv"


def read_rows(designs_dir: Path = DESIGNS_DIR) -> list[dict]:
    path = index_path(designs_dir)
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{c: row.get(c, "") or "" for c in COLUMNS} for row in csv.DictReader(f)]


def write_rows(rows: list[dict], designs_dir: Path = DESIGNS_DIR) -> None:
    path = index_path(designs_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    # utf-8 with BOM so Excel shows the text correctly
    with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for row in sorted(rows, key=lambda r: r["number"]):
            w.writerow({c: row.get(c, "") for c in COLUMNS})
    tmp.replace(path)


def design_folders(designs_dir: Path = DESIGNS_DIR) -> list[Path]:
    """NNN-name folders (skips _preview, _model-compare, .work-* and so on)."""
    if not designs_dir.exists():
        return []
    return sorted(p for p in designs_dir.iterdir() if p.is_dir() and _FOLDER.match(p.name))


def next_number(designs_dir: Path = DESIGNS_DIR) -> int:
    used = [int(r["number"]) for r in read_rows(designs_dir) if r["number"].isdigit()]
    used += [int(_FOLDER.match(p.name).group(1)) for p in design_folders(designs_dir)]
    return max(used, default=0) + 1


def find_design(number: str | int, designs_dir: Path = DESIGNS_DIR) -> Path | None:
    n = int(number)
    return next((p for p in design_folders(designs_dir) if int(_FOLDER.match(p.name).group(1)) == n), None)


def add_row(designs_dir: Path = DESIGNS_DIR, **values) -> dict:
    row = {c: "" for c in COLUMNS}
    row.update({"date": date.today().isoformat(), "status": "processed"})
    row.update({k: str(v) for k, v in values.items()})
    rows = [r for r in read_rows(designs_dir) if r["number"] != row["number"]] + [row]
    write_rows(rows, designs_dir)
    return row


def delete_row(number: str | int, designs_dir: Path = DESIGNS_DIR) -> bool:
    """Remove a design's row. Its number is never reused: next_number takes the highest seen."""
    key = f"{int(number):03d}"
    rows = read_rows(designs_dir)
    kept = [r for r in rows if r["number"] != key]
    if len(kept) == len(rows):
        return False
    write_rows(kept, designs_dir)
    return True


def update_row(number: str | int, designs_dir: Path = DESIGNS_DIR, **values) -> dict:
    key = f"{int(number):03d}"
    rows = read_rows(designs_dir)
    for row in rows:
        if row["number"] == key:
            row.update({k: str(v) for k, v in values.items()})
            write_rows(rows, designs_dir)
            return row
    raise KeyError(f"design {key} is not in {index_path(designs_dir)}")
