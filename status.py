"""Show or update the status of designs in designs/index.csv.

    python status.py                          list every design
    python status.py 001 listed               set a status
    python status.py 001 listed --url https://www.etsy.com/listing/...
    python status.py 001 --note "reshoot room"

Statuses: processed, approved, rejected, draft, listed, printshrimp
"""
from __future__ import annotations

import argparse
import sys

from pipeline import index as IX


def show() -> int:
    rows = IX.read_rows()
    if not rows:
        print("No designs yet: put a painting in inbox/ and run python process.py")
        return 0
    print(f"{'NO':4} {'NAME':28} {'STATUS':12} {'DATE':11} {'ETSY':40} NOTES")
    for r in rows:
        print(f"{r['number']:4} {r['name'][:28]:28} {r['status']:12} {r['date']:11} "
              f"{(r['etsy_url'] or '-')[:40]:40} {r['notes']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("number", nargs="?", help="design number, e.g. 001")
    ap.add_argument("status", nargs="?", choices=IX.STATUSES)
    ap.add_argument("--url", help="Etsy listing URL")
    ap.add_argument("--listing-id", help="Etsy listing ID")
    ap.add_argument("--note", help="replace the notes")
    args = ap.parse_args()

    if not args.number:
        return show()
    if not args.number.isdigit():
        print(f"Design number should be digits, e.g. 001 (got {args.number!r})")
        return 1
    changes = {k: v for k, v in (("status", args.status), ("etsy_url", args.url),
                                 ("etsy_listing_id", args.listing_id), ("notes", args.note)) if v is not None}
    if not changes:
        print("Nothing to change: give a status, --url, --listing-id or --note.")
        return 1
    try:
        row = IX.update_row(args.number, **changes)
    except KeyError as e:
        print(e.args[0])
        return 1
    print(f"{row['number']} {row['name']}: " + ", ".join(f"{k} = {v}" for k, v in changes.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
