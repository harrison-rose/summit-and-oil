"""Paint a photo with OpenAI's image edit API, in the style of the reference painting (001).

Two images go to the edits endpoint: the photo (image 1, whose composition is kept) and the style
reference (image 2). One call makes `n` versions. Settings: config.toml [openai_paint].

The API key is read from the OPENAI_API_KEY environment variable only; it is never written anywhere.

Every call is priced from its token usage and logged in designs/_costs/openai.csv (pounds, VAT
included), with the running total for the month. Before each call the cost is estimated from the
cost of your past calls in that log (input per call + output per image; est_gbp_per_image before
there are any), and the call is refused if it would take the month over monthly_budget_gbp.
"""
from __future__ import annotations

import base64
import csv
import io
import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

from . import ROOT
from . import index as IX

KEY_HELP = """OPENAI_API_KEY is not set. To add it (once):
  1. Press Start, type "environment" and open "Edit environment variables for your account".
  2. Under "User variables", click New... Name: OPENAI_API_KEY  Value: your key from
     https://platform.openai.com/api-keys  then OK, OK.
  3. Close and reopen the terminal (and the review page), so they see the new variable."""

COST_FIELDS = ["date", "photo", "model", "quality", "size", "n", "text_in_tokens", "image_in_tokens",
               "output_tokens", "cost_gbp", "month_total_gbp"]


class OpenAIPaintError(RuntimeError):
    pass


class BudgetError(OpenAIPaintError):
    pass


@dataclass
class PaintResult:
    images: list[Image.Image]
    cost_gbp: float          # the whole call, VAT included
    size: str
    usage: dict


def costs_path() -> Path:
    return IX.DESIGNS_DIR / "_costs" / "openai.csv"


def api_key() -> str:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise OpenAIPaintError(KEY_HELP)
    return key


def reference_image(oc: dict) -> Path:
    """The style reference; copied from 001's original the first time it's needed."""
    ref = ROOT / oc["reference"]
    if not ref.exists():
        src = ROOT / oc["reference_from"]
        if not src.exists():
            raise OpenAIPaintError(f"no style reference: put the painting at {oc['reference']}")
        ref.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, ref)
    return ref


def load_photo(photo: Path, max_px: int) -> Image.Image:
    """The photo upright (phone photos store rotation in EXIF), RGB, no bigger than max_px."""
    with Image.open(photo) as im:
        img = ImageOps.exif_transpose(im).convert("RGB")
    img.thumbnail((max_px, max_px), Image.LANCZOS)
    return img


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def size_for(img: Image.Image, oc: dict) -> str:
    return oc["sizes"]["portrait" if img.height > img.width else "landscape"]


# ---------- cost ----------

def usage_dict(usage) -> dict:
    """Token counts from the response's usage object (missing parts count as 0)."""
    if usage is None:
        return {"text_in": 0, "image_in": 0, "output": 0}
    details = getattr(usage, "input_tokens_details", None)
    image_in = getattr(details, "image_tokens", None) or 0
    text_in = getattr(details, "text_tokens", None)
    if text_in is None:
        text_in = max((usage.input_tokens or 0) - image_in, 0)
    return {"text_in": int(text_in), "image_in": int(image_in), "output": int(usage.output_tokens or 0)}


def cost_gbp(u: dict, oc: dict) -> float:
    """Pounds, VAT included. Output tokens are all priced as image output (the dearer rate)."""
    usd = (u["text_in"] * oc["text_in_usd_per_m"] + u["image_in"] * oc["image_in_usd_per_m"]
           + u["output"] * oc["image_out_usd_per_m"]) / 1_000_000
    return usd * oc["usd_to_gbp"] * oc["vat_multiplier"]


def read_costs(path: Path | None = None) -> list[dict]:
    path = path or costs_path()
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def month_total(rows: list[dict], month: str | None = None) -> float:
    month = month or datetime.now().strftime("%Y-%m")
    return sum(float(r["cost_gbp"]) for r in rows if r["date"].startswith(month))


def call_estimate(n: int, rows: list[dict], oc: dict) -> tuple[float, str]:
    """(pounds for one call making n images, where the figure came from).

    From your real calls: the input (photo + reference + prompt) costs the same however many versions
    are made, so the estimate is the average input cost per call + n x the average output cost per
    image, priced at today's rates. Calls with this model and quality are used if there are any, else
    all calls, else n x est_gbp_per_image from config."""
    for subset, label in (([r for r in rows if r["model"] == oc["model"] and r["quality"] == oc["quality"]],
                           f"your {oc['model']} {oc['quality']} calls"),
                          (rows, "all your calls")):
        images = sum(int(r["n"]) for r in subset)
        if subset and images:
            inp = sum(cost_gbp({"text_in": int(r["text_in_tokens"]), "image_in": int(r["image_in_tokens"]),
                                "output": 0}, oc) for r in subset) / len(subset)
            out = sum(cost_gbp({"text_in": 0, "image_in": 0, "output": int(r["output_tokens"])}, oc)
                      for r in subset) / images
            return inp + n * out, f"average of {label}"
    return n * float(oc["est_gbp_per_image"]), "est_gbp_per_image in config.toml (no calls logged yet)"


def check_budget(n: int, oc: dict) -> tuple[float, float]:
    """Raise BudgetError if a call making n images would take this month over budget.
    Returns (spent this month, estimate)."""
    rows = read_costs()
    spent = month_total(rows)
    estimate, source = call_estimate(n, rows, oc)
    budget = float(oc["monthly_budget_gbp"])
    if spent + estimate > budget:
        raise BudgetError(f"Stopped: this month's OpenAI spend is £{spent:.2f}; the next photo ({n} versions, "
                          f"about £{estimate:.2f} from the {source}) would pass the £{budget:.2f} budget "
                          f"(monthly_budget_gbp in config.toml [openai_paint]).")
    return spent, estimate


def log_cost(photo: Path, oc: dict, size: str, n: int, u: dict, gbp: float) -> float:
    """Append the call to the cost log. Returns the month's new total."""
    path = costs_path()
    rows = read_costs(path)
    now = datetime.now()
    total = month_total(rows, now.strftime("%Y-%m")) + gbp
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COST_FIELDS)
        if new:
            w.writeheader()
        w.writerow({"date": now.isoformat(timespec="seconds"), "photo": photo.name, "model": oc["model"],
                    "quality": oc["quality"], "size": size, "n": n, "text_in_tokens": u["text_in"],
                    "image_in_tokens": u["image_in"], "output_tokens": u["output"],
                    "cost_gbp": f"{gbp:.4f}", "month_total_gbp": f"{total:.4f}"})
    return total


# ---------- painting ----------

def paint(photo: Path, cfg: dict, n: int | None = None, client=None) -> PaintResult:
    """Paint one photo: n versions in one call. Checks the budget first and logs the cost after.
    `client` is for tests (anything with .images.edit); normally the OpenAI SDK client is made here."""
    oc = cfg["openai_paint"]
    n = n or oc["n"]
    check_budget(n, oc)
    img = load_photo(photo, oc["max_photo_px"])
    size = size_for(img, oc)
    ref = reference_image(oc)
    if client is None:
        try:
            from openai import OpenAI
        except ImportError as e:
            raise OpenAIPaintError("the openai package is missing: run  .venv\\Scripts\\python -m pip install "
                                   "-r requirements.txt") from e
        client = OpenAI(api_key=api_key(), timeout=600, max_retries=2)
    extra = {"input_fidelity": oc["input_fidelity"]} if oc.get("input_fidelity") else {}
    try:
        resp = client.images.edit(
            model=oc["model"], prompt=oc["prompt"], size=size, quality=oc["quality"], n=n,
            image=[("photo.png", png_bytes(img), "image/png"), (ref.name, ref.read_bytes(), "image/png")],
            **extra)
    except Exception as e:  # noqa: BLE001 - openai's errors: report them plainly
        if type(e).__module__.startswith("openai"):
            raise OpenAIPaintError(f"OpenAI refused the request: {e}") from e
        raise
    u = usage_dict(getattr(resp, "usage", None))
    gbp = cost_gbp(u, oc)
    images = []
    for d in resp.data or []:
        if d.b64_json:
            with Image.open(io.BytesIO(base64.b64decode(d.b64_json))) as im:
                images.append(im.convert("RGB"))
    log_cost(photo, oc, size, n, u, gbp)
    if not images:
        raise OpenAIPaintError("OpenAI returned no images")
    return PaintResult(images, gbp, size, u)
