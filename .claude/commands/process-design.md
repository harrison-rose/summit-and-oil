---
description: Process the inbox, check room choices, and write listing.md for each new design
argument-hint: "[design numbers, e.g. 001 002: only (re)write these listings]"
---

# Process designs

You are preparing Summit & Oil Etsy listings. Work from the project root. In the Bash tool use
`.venv/Scripts/python`; in instructions to the user write `.venv\Scripts\python`.

Arguments: `$ARGUMENTS`

## 1. Process the inbox

If no design numbers were given, run `.venv/Scripts/python process.py`. Report any painting that
failed (it stays in `inbox/`) and any DPI warning. If design numbers were given, skip this step
and work only on those designs.

The designs to write listings for are the given numbers, or else every design in
`designs/index.csv` with status `processed` and no `listing.md` yet.

## 2. Look at each design

For each design `designs/NNN-name/`, view `source/original.*` (or `listing-images/08-unframed.jpg`)
and `listing-images/01-hero.jpg`, `02-room.jpg`, `03-second-room.jpg`.

- **Room choice:** does each room's mood suit the painting (colours, warmth, season)? If a room
  clashes and a better one exists in `assets/rooms/rooms.json`, rebuild with
  `.venv/Scripts/python process.py --redo NNN --rooms hero_id,second_id` and look again.
  If `03-second-room.jpg` is missing, the shop has no bedroom or hallway for this orientation:
  say so.
- **No suitable room at all:** write `designs/NNN-name/room-prompts.md` with 2-3 room prompts in the
  style of `docs/room-prompts.md` (empty wall, straight-on camera, nothing hanging on the wall,
  4:3), using colours that suit this painting, a suggested filename and mood tags for each.

## 3. Write listing.md

Write `designs/NNN-name/listing.md` in exactly this format:

```
## Title
<one line>

## Tags
- <tag>
(exactly 13 lines)

## Description
<text>
```

**Title:** 140 characters or fewer, keyword-led, the most-searched words first, e.g.
"Alpine Valley Oil Painting Print, Mountain Wall Art, ...". Describe what is actually in the
painting. No prices.

**Tags:** exactly 13, each 20 characters or fewer (count them), no duplicates, lower case. Mix
subject (mountain, alpine, valley), style (oil painting print), room/use (living room art) and
gift searches. Don't repeat the same word in every tag.

**Description:** warm, plain English, short paragraphs. Open with one or two sentences about the
scene. Then it must include, worded exactly as below where quoted (`check_listing.py` checks this):

- Sizes with cm: A4 (21 × 29.7 cm), A3 (29.7 × 42 cm), A2 (42 × 59.4 cm), each available
  unframed or framed. **No prices anywhere.**
- Printed on matte paper.
- Frames: pine frames in black, white or oak, with shatter-resistant plexiglass, ready to hang.
- "Free tracked UK delivery, usually 2–3 working days after dispatch (dispatched in 1–2 working days)"
  and that delivery is UK only.
- "Print only, no physical painting."
- The AI disclosure for the design's `source_type` in `designs/index.csv`, copied word for word
  from `config.toml` `[listing.disclosures]`. If there is no approved wording for that source
  type, stop and ask the user.

Never write "£", "GBP" or "Royal Mail". Don't invent details you can't see or that aren't in this
file (paper weight, inks, "museum quality", "hand-signed", and so on).

## 4. Check

Run `.venv/Scripts/python check_listing.py NNN` for each design. Fix and re-run until it passes.

## 5. Report

For each design: the room choice (and any change you made), the title, the 13 tags, and the
check result. List anything the user must do (add a room, regenerate a painting with low DPI).
