"""Send an approved design to Etsy as a draft listing (the review page's Approve runs this).

    python send_to_etsy.py 001

Creates the listing (title, tags, description, shipping and processing profiles, production
partner), uploads the 9 images in order, and sets the 12 size and frame options with the prices
in config.toml. If it stops part-way, run it again: it carries on (designs/NNN/etsy.json).
"""
from __future__ import annotations

import sys

from pipeline import index as IX
from pipeline import load_config
from pipeline.etsy import EtsyError, send_design
from pipeline.listing_text import check, source_type_for

DESIGNS = IX.DESIGNS_DIR


def main() -> int:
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
    problems = check((design / "listing.md").read_text(encoding="utf-8"), source_type_for(design), cfg)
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
