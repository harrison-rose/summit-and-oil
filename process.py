"""Summit & Oil: process every painting in inbox/.

    python process.py --compare-models          upscale with each candidate model, build compare.jpg
    python process.py --set-model remacri-4x    save the chosen model in config.toml

Full inbox processing is added in build step 6.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pipeline import ROOT, load_config
from pipeline.upscale import UpscaleError, compare_models, set_model

INBOX = ROOT / "inbox"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def inbox_images() -> list[Path]:
    return sorted(p for p in INBOX.iterdir() if p.suffix.lower() in IMAGE_EXTS)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--compare-models", action="store_true",
                    help="upscale the first inbox image (or --image) with every compare model")
    ap.add_argument("--image", type=Path, help="image to use with --compare-models")
    ap.add_argument("--set-model", metavar="NAME", help="save the chosen Upscayl model in config.toml")
    args = ap.parse_args()
    cfg = load_config()

    try:
        if args.set_model:
            set_model(args.set_model, cfg)
            print(f"Saved model = {args.set_model} in config.toml")
            return 0
        if args.compare_models:
            src = args.image or next(iter(inbox_images()), None)
            if src is None:
                print("No image in inbox/ to compare with.")
                return 1
            out_dir = ROOT / "designs" / "_model-compare" / src.stem
            print(f"Comparing models on {src.name} -> {out_dir}")
            sheet = compare_models(src, out_dir, cfg)
            print(f"Done. Open {sheet} and pick a model, then run:\n"
                  f"  python process.py --set-model <model-name>")
            return 0
    except UpscaleError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    print("Full inbox processing arrives in build step 6. Try --compare-models.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
