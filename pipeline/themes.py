"""Themed prints: places like the Lake District, each with its Etsy section and Pinterest board.

Themes live in sources/themes.toml. A design belongs to a theme when its photo came from a theme
folder (photos/<theme id>/): your own photos there count as taken in that place, and Unsplash photos
only get there when their Unsplash location tag matches the theme (inspo-fetcher --theme).
The theme and its places are recorded in the design's source/provenance.json ("theme", "location"),
which is what lets the listing name the place.

Every design also gets an Etsy shop section, kept in design/section.json: the theme's section, or
for an unthemed design one of [sections] generic in config.toml, picked by Claude from the painting.
"""
from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
THEMES_PATH = ROOT / "sources" / "themes.toml"
PHOTOS_DIR = ROOT / "photos"


@dataclass
class Theme:
    id: str
    name: str                      # "The Lake District"
    section: str                   # Etsy shop section
    board: str                     # Pinterest board
    tag: str                       # Etsy tag every listing in the theme gets
    places: list[str] = field(default_factory=list)
    unsplash_tags: list[str] = field(default_factory=list)
    exclude_tags: list[str] = field(default_factory=list)

    @property
    def collection(self) -> str:
        """The name used in "Part of the Summit & Oil <collection> collection": no leading "The"."""
        return re.sub(r"^the\s+", "", self.name, flags=re.I)

    def location_text(self, detail: str = "") -> str:
        """What provenance.json records as the location: the theme's places, plus a detail such as
        Unsplash's own location ("Keswick, United Kingdom")."""
        text = ", ".join(self.places)
        return f"{text} ({detail})" if detail else text

    def matches(self, location: str) -> bool:
        """Does an Unsplash location ("Keswick, Cumbria, United Kingdom") belong to this theme?"""
        if not location:
            return False
        if any(_word(t).search(location) for t in self.exclude_tags):
            return False
        return any(_word(t).search(location) for t in self.unsplash_tags)


def _word(text: str) -> re.Pattern:
    return re.compile(rf"\b{re.escape(text)}\b", re.I)


def load_themes(path: Path = THEMES_PATH) -> dict[str, Theme]:
    """Themes that are set up as places (have a section). Scene lists are for generate_paintings --theme."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = {}
    for t in data.get("theme", []):
        if not t.get("section"):
            continue
        out[t["id"]] = Theme(id=t["id"], name=t["name"], section=t["section"], board=t["board"],
                             tag=t.get("tag", ""), places=list(t.get("places", [])),
                             unsplash_tags=list(t.get("unsplash_tags", [])),
                             exclude_tags=list(t.get("exclude_tags", [])))
    return out


def theme_folder(photo: Path, photos_dir: Path = PHOTOS_DIR) -> Theme | None:
    """The theme of a photo in photos/<theme id>/ (or photos/<theme id>/done/), else None."""
    try:
        rel = photo.resolve().relative_to(photos_dir.resolve())
    except ValueError:
        return None
    return load_themes().get(rel.parts[0]) if len(rel.parts) > 1 else None


def provenance(design: Path) -> dict:
    try:
        return json.loads((design / "source" / "provenance.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def theme_for(design: Path) -> Theme | None:
    tid = provenance(design).get("theme")
    return load_themes().get(tid) if tid else None


# ---------- Etsy shop sections ----------

def generic_sections(cfg: dict) -> list[dict]:
    return list(cfg.get("sections", {}).get("generic", []))


def section_for(design: Path) -> str:
    """The section recorded for a design ("" if none yet)."""
    try:
        return json.loads((design / "section.json").read_text(encoding="utf-8")).get("section", "")
    except (OSError, ValueError):
        return ""


def save_section(design: Path, section: str, why: str) -> None:
    (design / "section.json").write_text(json.dumps({"section": section, "why": why}, indent=2), encoding="utf-8")


SECTION_PROMPT = """Use the Read tool to look at this painting: {path}
It is a mountain landscape print for an Etsy shop. Which ONE of these shop sections does it belong in?
{options}
Answer with the section name exactly as written, then " | ", then a reason of at most 15 words.
Nothing else."""


def choose_section(design: Path, cfg: dict) -> tuple[str, str]:
    """Pick and save the design's section: its theme's, or a generic one chosen by Claude."""
    theme = theme_for(design)
    if theme:
        why = f"theme: {theme.name}"
        save_section(design, theme.section, why)
        return theme.section, why
    options = generic_sections(cfg)
    if not options:
        return "", "no sections set up in config.toml [sections]"
    from pipeline.listing_text import run_claude   # here, not at the top: listing_text imports this module
    painting = design / "source" / "original.png"
    prompt = SECTION_PROMPT.format(path=painting, options="\n".join(f"- {o['name']}: {o['about']}" for o in options))
    names = {o["name"].lower(): o["name"] for o in options}
    for _ in range(2):
        answer = run_claude(prompt, cfg).strip()
        name, _, why = answer.partition("|")
        chosen = names.get(name.strip().strip('"').lower())
        if chosen:
            save_section(design, chosen, why.strip())
            return chosen, why.strip()
    raise ValueError(f"Claude didn't name one of the sections: {answer[:120]}")
