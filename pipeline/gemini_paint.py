"""Paint a photo with Google's Nano Banana (Gemini API image models): same job as openai_paint.paint().

Fair-comparison rule: nothing is copied from the OpenAI side. The prompt, style reference, photo
loading (EXIF upright, max_photo_px), image order (photo first, reference second) and the output
shape (landscape/portrait from `[openai_paint].sizes`) all come from config.toml [openai_paint] and
the helpers in pipeline/openai_paint.py. Only Gemini-specific settings live in [gemini_paint].

The API key is read from GEMINI_API_KEY (environment variable, or a line in the git-ignored .env).
It is never written anywhere. Same interface as openai_paint.paint(), so the provider is swappable.
"""
from __future__ import annotations

import io
import math
import os
from pathlib import Path

from PIL import Image

from . import ROOT
from . import openai_paint as OP
from .openai_paint import PaintResult

KEY_HELP = """GEMINI_API_KEY is not set. To add it (once):
  1. Create a key at https://aistudio.google.com/apikey (Google AI Studio; image output needs billing
     enabled on the key's project: "Set up billing" next to the key).
  2. Either add a line  GEMINI_API_KEY=your-key  to the file .env in this folder (it is git-ignored),
     or set it as a Windows user environment variable (Start > "Edit environment variables for your
     account" > New), then reopen the terminal."""


class GeminiPaintError(OP.OpenAIPaintError):
    pass


def api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        env = ROOT / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                name, _, val = line.partition("=")
                if name.strip() == "GEMINI_API_KEY":
                    key = val.strip().strip("\"'")
    if not key:
        raise GeminiPaintError(KEY_HELP)
    return key


def aspect_ratio(size: str) -> str:
    """'1536x1024' -> '3:2' (the shape OpenAI is asked for, so both make the same shape)."""
    w, h = (int(x) for x in size.lower().split("x"))
    g = math.gcd(w, h)
    return f"{w // g}:{h // g}"


def paint(photo: Path, cfg: dict, n: int = 1, model: str | None = None, client=None) -> PaintResult:
    """Paint one photo with Gemini: n versions (one request each; Gemini has no n parameter)."""
    oc, gc = cfg["openai_paint"], cfg["gemini_paint"]
    model = model or gc["model"]
    img = OP.load_photo(photo, oc["max_photo_px"])
    size = OP.size_for(img, oc)
    ref = OP.reference_image(oc)
    if client is None:
        try:
            from google import genai
        except ImportError as e:
            raise GeminiPaintError("the google-genai package is missing: run  python -m pip install "
                                   "-r requirements.txt") from e
        client = genai.Client(api_key=api_key())
    from google.genai import types
    parts = [oc["prompt"],
             types.Part.from_bytes(data=OP.png_bytes(img), mime_type="image/png"),          # image 1
             types.Part.from_bytes(data=ref.read_bytes(), mime_type="image/png")]           # image 2
    config = types.GenerateContentConfig(
        response_modalities=["IMAGE"],
        image_config=types.ImageConfig(aspect_ratio=aspect_ratio(size), image_size=gc["image_size"]))
    images: list[Image.Image] = []
    for _ in range(n):
        try:
            resp = client.models.generate_content(model=model, contents=parts, config=config)
        except Exception as e:  # noqa: BLE001 - google's errors: report them plainly
            raise GeminiPaintError(f"Gemini refused the request: {e}") from e
        got = False
        for cand in getattr(resp, "candidates", None) or []:
            for p in getattr(cand.content, "parts", None) or []:
                data = getattr(getattr(p, "inline_data", None), "data", None)
                if data:
                    with Image.open(io.BytesIO(data)) as im:
                        images.append(im.convert("RGB"))
                    got = True
        if not got:
            reason = getattr(getattr(resp, "prompt_feedback", None), "block_reason", None)
            raise GeminiPaintError(f"Gemini returned no image{f' (blocked: {reason})' if reason else ''}")
    gbp = n * float(gc["est_usd_per_image"].get(model, 0)) * oc["usd_to_gbp"] * oc["vat_multiplier"]
    return PaintResult(images, gbp, size, {"model": model})
