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

import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import ROOT
from . import index as IX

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


def build_prompt(design: Path, source_type: str, cfg: dict) -> str:
    rules = cfg["listing"]
    disclosure = rules["disclosures"].get(source_type)
    if disclosure is None:
        raise ListingTextError(f"no approved AI disclosure for source type '{source_type}' in config.toml "
                               "[listing.disclosures]: add one before listings can be written")
    images = "\n".join(f"- {p}" for p in _images(design))
    required = "\n".join(f'- "{r}"' for r in rules["required"])
    banned = ", ".join(f'"{b}"' for b in rules["banned"])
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
<text>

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
  room or use (living room art ...) and gift searches. Don't repeat one word in every tag.
- Description: warm, plain English, short paragraphs. Open with one or two sentences about the
  scene. Then cover the sizes (each available unframed or framed), the matte paper, the frames
  (pine, in black, white or oak, with shatter-resistant plexiglass, ready to hang), delivery and
  what the customer receives. It must contain each of these exactly as written (copy them):
{required}
- It must also contain this AI disclosure word for word, as its own paragraph:
  "{disclosure}"
- Never write {banned}, and no prices anywhere.
- Don't invent details that aren't visible or stated here (paper weight, inks, "museum quality",
  "hand-signed", artist stories and so on).
"""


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
            text, notes = new_text, new_notes or notes
            problems = check(text, source_type, cfg)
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
