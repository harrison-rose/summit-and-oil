"""Listing text: the shop's listing rules, and writing listing.md with Claude.

listing.md is written by `claude -p` (your Claude subscription, no API key): Claude looks at the
painting and its listing images, writes the title, 13 tags and description, and the result is
checked against config.toml [listing]. If the check fails, Claude is shown the problems and
tries again (config.toml [listing_text] attempts).

listing.md format:

    ## Title
    <one line>

    ## Tags
    - tag
    (13 lines)

    ## Description
    <text>
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import ROOT
from . import index as IX
from .themes import theme_for

# ---------- the rules (shared with check_listing.py) ----------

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


def description_sections(body: str, headings: list[str]) -> tuple[str, dict[str, str], list[str]]:
    """(intro, {heading: text under it}, headings in the order found). A heading counts only alone on its line."""
    intro, sections, found, current = [], {}, [], None
    for line in body.splitlines():
        if line.strip() in headings:
            current = line.strip()
            found.append(current)
            sections[current] = ""
        elif current is None:
            intro.append(line)
        else:
            sections[current] += line + "\n"
    return "\n".join(intro).strip(), sections, found


def template_text(source_type: str, cfg: dict, both: bool = False) -> str:
    """The fixed part of every description (after the intro), with the design's disclosure. both: the
    design comes in landscape and portrait, so the sizes line says so ([orientations] sizes_line)."""
    disclosure = cfg["listing"]["disclosures"].get(source_type, "")
    text = cfg["listing"]["template"].replace("{disclosure}", disclosure).strip()
    if both:
        text = re.sub(r"^Available in .*:$", lambda _m: sizes_line(cfg), text, count=1, flags=re.M)
    return text


def sizes_line(cfg: dict) -> str:
    return cfg.get("orientations", {}).get("sizes_line",
                                           "Available in three sizes, in landscape or portrait, each unframed or framed:")


def has_both(design: Path) -> bool:
    """The design comes in landscape and portrait (pipeline/orientations.py)."""
    return (design / "source" / "other" / "original.png").exists()


def apply_template(text: str, source_type: str, cfg: dict, both: bool = False) -> str:
    """listing.md text with the description rebuilt as the intro as written + the fixed template.
    Claude only writes the intro; everything after it is the shop's wording, word for word."""
    listing = parse(text)
    intro, _, _ = description_sections(listing["description"], cfg["listing"]["headings"])
    if not intro or source_type not in cfg["listing"]["disclosures"]:
        return text
    return format_listing(listing["title"], listing["tags"], f"{intro}\n\n{template_text(source_type, cfg, both)}")


def place_problems(parts: dict[str, str], cfg: dict, location: str = "") -> list[str]:
    """Real place names in the title, tags or description. Names that appear in the recorded
    location (source/provenance.json "location") are allowed."""
    out = []
    for name in cfg["listing"].get("place_names", []):
        pattern = re.compile(rf"\b{re.escape(name)}\b", re.I)
        if location and pattern.search(location):
            continue
        where = [k for k, v in parts.items() if pattern.search(v)]
        if where:
            out.append(f"names a real place, \"{name}\" (in the {' and '.join(where)}): not allowed unless "
                       "source/provenance.json records the location")
    return out


def location_for(design: Path) -> str:
    """The real location recorded in the design's provenance (set only for photos where you added it)."""
    try:
        prov = json.loads((design / "source" / "provenance.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(prov.get("location") or "")


def check(text: str, source_type: str, cfg: dict, location: str = "", theme=None, both: bool = False) -> list[str]:
    """Return a list of problems (empty = pass). location: the design's recorded real location, if any;
    theme: its Theme (pipeline/themes.py), if it belongs to one; both: it comes in landscape and portrait."""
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
    headings = rules.get("headings", [])
    if headings and body:
        intro, sections, found = description_sections(body, headings)
        if not intro:
            problems.append(f"the description must open with an intro paragraph before {headings[0]}")
        missing = [h for h in headings if h not in found]
        if missing:
            problems.append(f"description is missing the heading(s): {', '.join(missing)} (each alone on its own line)")
        elif found != headings:
            problems.append(f"headings are out of order: {', '.join(found)} (should be {', '.join(headings)})")
        elif disclosure and normalise(disclosure) not in normalise(sections[headings[-1]]):
            problems.append(f"the AI disclosure must be under {headings[-1]}")
    everything = "\n".join([title, *tags, body])
    for word in rules["banned"]:
        if word.lower() in everything.lower():
            problems.append(f"contains \"{word}\" (not allowed)")
    problems += place_problems({"title": title, "tags": "\n".join(tags), "description": body}, cfg, location)
    if both and normalise(sizes_line(cfg)) not in norm:
        problems.append(f"this design comes in landscape and portrait: SIZES must say \"{sizes_line(cfg)}\"")
    if theme is not None:
        line = collection_line(theme, cfg)
        intro = description_sections(body, headings)[0] if headings and body else body
        if normalise(line) not in normalise(intro):
            problems.append(f"the intro must end with the collection line: \"{line}\"")
        if theme.tag and theme.tag.lower() not in [t.lower() for t in tags]:
            problems.append(f"the tags must include the theme tag \"{theme.tag}\"")
    return problems


def collection_line(theme, cfg: dict) -> str:
    fmt = cfg.get("sections", {}).get("collection_line", "Part of the Summit & Oil {collection} collection.")
    return fmt.format(collection=theme.collection)


def check_design(text: str, design: Path, cfg: dict) -> list[str]:
    """check() with everything known about the design: its source type, recorded location and theme."""
    return check(text, source_type_for(design), cfg, location_for(design), theme_for(design), has_both(design))


def source_type_for(design: Path) -> str:
    """The design's source_type from index.csv (default 'manual')."""
    m = re.match(r"^(\d+)-", design.name)
    row = next((r for r in IX.read_rows(design.parent) if m and r["number"] == f"{int(m.group(1)):03d}"), None)
    return (row or {}).get("source_type") or "manual"


# ---------- writing listing.md with Claude ----------

class ListingTextError(RuntimeError):
    pass


@dataclass
class ListingResult:
    path: Path
    passed: bool
    problems: list[str] = field(default_factory=list)
    notes: str = ""          # Claude's remarks for you (e.g. a room that clashes)
    attempts: int = 0


def _images(design: Path) -> list[Path]:
    originals = sorted((design / "source").glob("original.*"))
    li = design / "listing-images"
    wanted = [li / "08-unframed.jpg", li / "01-hero.jpg", li / "02-room.jpg", li / "03-second-room.jpg"]
    return [p for p in originals[:1] + wanted if p.exists()]


def theme_rule(theme, cfg: dict) -> str:
    """Extra prompt rules for a themed design (part of a place collection)."""
    if theme is None:
        return ""
    return (f"\n- This print is part of the {theme.collection} collection. Lead the title with the place"
            f" (e.g. \"{theme.places[0]} Oil Painting Print, ...\"). End the intro paragraph with exactly:"
            f" \"{collection_line(theme, cfg)}\" One of the tags must be exactly \"{theme.tag}\".")


def build_prompt(design: Path, source_type: str, cfg: dict) -> str:
    rules = cfg["listing"]
    disclosure = rules["disclosures"].get(source_type)
    if disclosure is None:
        raise ListingTextError(f"no approved AI disclosure for source type '{source_type}' in config.toml "
                               "[listing.disclosures]: add one before listings can be written")
    images = "\n".join(f"- {p}" for p in _images(design))
    banned = ", ".join(f'"{b}"' for b in rules["banned"])
    gifts = ", ".join(f'"{g}"' for g in rules.get("gift_tags", []))
    location = location_for(design)
    theme = theme_for(design)
    places = ", ".join(rules.get("place_names", [])[:12])
    place_rule = (f"The painting shows a real place, recorded as: {location}. You may name it, but no other real place."
                  if location else
                  f"Never name a real place (for example {places}) in the title, tags or description: describe "
                  "the scene instead (\"alpine\", \"mountain\", \"highland\" and so on are fine).")
    return f"""You are writing an Etsy listing for Summit & Oil, a UK shop selling prints of mountain
landscape oil paintings. Use the Read tool to look at these images of one design (the painting
itself, and how it looks framed in rooms):
{images}

Write the listing in exactly this format and output nothing else: no preamble, no comments.

## Title
<one line>

## Tags
- <tag>
(exactly {rules['tag_count']} lines)

## Description
<your intro paragraph>

{template_text(source_type, cfg, has_both(design))}

## Notes
<one or two sentences for the shop owner, not the customer: does each room's colour and mood
suit the painting? Say "Rooms suit the painting." if they do, else which room clashes and why.>

## End

Rules:
- Title: {rules['title_max']} characters or fewer, keyword-led with the most-searched words first,
  e.g. "Alpine Valley Oil Painting Print, Mountain Wall Art, ...". Describe what is actually in
  the painting (the scene, light, season). No prices.
- Tags: exactly {rules['tag_count']}, each {rules['tag_max']} characters or fewer (count them), lower case,
  no duplicates. Mix subject (mountain, alpine, valley ...), style (oil painting print ...),
  room or use (living room art ...) and gift searches. Include gift-intent tags where they fit
  the painting, such as {gifts}. Don't repeat one word in every tag.
- Description: write only the intro paragraph, then copy everything from SIZES to the end exactly
  as shown above (headings in capitals, each on its own line). The intro is 2-4 sentences of warm,
  plain English: what the painting shows (the landforms, light, season, weather and any building
  in it), how it is painted (thick, textured brushstrokes), and the rooms it suits. For example:
  "Snow-covered peaks rise above a deep green alpine valley, with a red-roofed chalet on a sunny
  meadow in the foreground. Tall spruce trees, wildflowers and wisps of cloud against a bright blue
  sky complete this summer mountain scene, painted in thick, textured brushstrokes. A lovely fit
  for a living room, hallway, study or bedroom."
- {place_rule}{theme_rule(theme, cfg)}
- Never write {banned}, and no prices anywhere.
- Don't invent details that aren't visible or stated here (paper weight, inks, "museum quality",
  "hand-signed", artist stories and so on).{twin_rule(design)}
"""


def twin_rule(design: Path) -> str:
    """For the second orientation of a painting, sold as its own listing (pipeline/split.py)."""
    from .split import twin_info
    info = twin_info(design)
    if not info.get("of"):
        return ""
    o = info.get("orientation", "portrait")
    word = "Vertical" if o == "portrait" else "Horizontal"
    return (f"\n- This is the {o} ({'tall' if o == 'portrait' else 'wide'}) version of a painting that is also sold "
            f"as a separate listing in the other orientation. Put \"{o.title()}\" or \"{word}\" in the title "
            f"(e.g. \"... {word} Mountain Wall Art ...\") and include one tag such as \"{word.lower()} wall art\" "
            f"or \"{o} wall art\", so buyers searching for that shape find it.")


def run_claude(prompt: str, cfg: dict, tools: str = "Read") -> str:
    exe = shutil.which("claude")
    if exe is None:
        raise ListingTextError("the claude command was not found (install Claude Code and log in)")
    lt = cfg["listing_text"]
    cmd = [exe, "-p", "--tools", tools, "--allowedTools", tools, "--no-session-persistence",
           "--output-format", "text"]
    if lt.get("model"):
        cmd += ["--model", lt["model"]]
    try:
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=lt["timeout_s"], cwd=ROOT)
    except subprocess.TimeoutExpired as e:
        raise ListingTextError(f"claude took longer than {lt['timeout_s']} s") from e
    if r.returncode != 0:
        raise ListingTextError(f"claude failed: {(r.stderr or r.stdout).strip()[:400]}")
    return r.stdout


def split_answer(answer: str) -> tuple[str, str]:
    """(listing.md text, notes) from Claude's answer: everything from '## Title' up to '## Notes'."""
    start = answer.find("## Title")
    if start < 0:
        return "", ""
    body = answer[start:]
    end = re.search(r"^##\s*End\s*$", body, re.M)
    if end:
        body = body[:end.start()]
    notes = ""
    m = re.search(r"^##\s*Notes\s*$", body, re.M)
    if m:
        notes = " ".join(body[m.end():].split())
        body = body[:m.start()]
    return body.strip() + "\n", notes


def write_listing(design: Path, cfg: dict, source_type: str | None = None) -> ListingResult:
    """Write design/listing.md with Claude and check it. A previous listing.md is kept as
    listing.prev.md. The result is saved even if it still fails the check after every attempt."""
    source_type = source_type or source_type_for(design)
    prompt = build_prompt(design, source_type, cfg)
    path = design / "listing.md"
    text, notes, problems = "", "", ["no answer yet"]
    attempts = cfg["listing_text"]["attempts"]
    for attempt in range(1, attempts + 1):
        if attempt == 1:
            answer = run_claude(prompt, cfg)
        else:
            fix = (prompt + "\n\nYour previous answer is below. It broke these rules:\n"
                   + "\n".join(f"- {p}" for p in problems)
                   + "\nFix only those problems and output the whole listing again in the same format.\n\n"
                   + text + "\n## Notes\n" + notes + "\n\n## End\n")
            answer = run_claude(fix, cfg, tools="")      # no need to look at the images again
        new_text, new_notes = split_answer(answer)
        if new_text:
            text, notes = apply_template(new_text, source_type, cfg, has_both(design)), new_notes or notes
            problems = check(text, source_type, cfg, location_for(design), theme_for(design), has_both(design))
        else:
            problems = ["the answer did not contain a '## Title' section"]
        if not problems:
            break
    if not text:
        raise ListingTextError("; ".join(problems))
    if path.exists():
        shutil.copy2(path, design / "listing.prev.md")
    path.write_text(text, encoding="utf-8")
    return ListingResult(path, not problems, problems, notes, attempt)


def format_listing(title: str, tags: list[str], description: str) -> str:
    """listing.md text in the standard format."""
    tag_lines = "\n".join(f"- {t.strip()}" for t in tags if t.strip())
    return f"## Title\n{' '.join(title.split())}\n\n## Tags\n{tag_lines}\n\n## Description\n{description.strip()}\n"
