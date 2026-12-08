---
description: Process the inbox, check room choices, and write listing.md for each new design
argument-hint: "[design numbers, e.g. 001 002: only (re)write these listings]"
---

# Process designs

You are preparing Summit & Oil Etsy listings. Work from the project root. In the Bash tool use
`.venv/Scripts/python`; in instructions to the user write `.venv\Scripts\python`.

Arguments: `$ARGUMENTS`

## 1. Process the inbox

If no design numbers were given, run `.venv/Scripts/python process.py`. It builds each design and
writes its `listing.md` with Claude, already checked. Report any painting that failed (it stays in
`inbox/`), any DPI warning and any listing warning. If design numbers were given, skip this step
and work only on those designs.

The designs to review are the given numbers, or else every design that `process.py` just made.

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

## 3. Review listing.md

`process.py` writes `listing.md` itself; the rules it follows are the prompt in
`pipeline/listing_text.py` (`build_prompt`), and its limits and required wording come from
`config.toml` `[listing]`. If a design has no `listing.md` (the notes say "listing.md not
written"), run `.venv/Scripts/python process.py --text NNN`. If you change a room in step 2, run
it too, so the text matches the new images.

Read each listing against the painting. If the title or description describes something that
isn't in the painting, or the tags are weak, edit `listing.md` directly, keeping the same format
and every required phrase. Only the intro paragraph of the description is yours to change:
everything from SIZES to the end is the shop's template (`config.toml [listing] template`), word
for word. Never write "£", "GBP" or "Royal Mail", never name a real place (Alps, Swiss, Lake
District ...) unless `source/provenance.json` records its `location`, and never change the AI
disclosure. If there is no approved disclosure for the design's `source_type`, stop and ask the
user.

## 4. Check

Run `.venv/Scripts/python check_listing.py NNN` for each design. Fix and re-run until it passes.

## 5. Report

For each design: the room choice (and any change you made), the title, the 13 tags, and the
check result. List anything the user must do (add a room, regenerate a painting with low DPI).
