# Summit & Oil: design processing pipeline

## Context
The Etsy print shop needs a repeatable pipeline. You drop a finished AI-assisted oil-style painting into `inbox/` and run one command. It produces upscaled sources, PrintShrimp print files, 7 Etsy listing images that show the painting exactly, and a `listing.md`. Everything is tracked in a master `designs/` folder and `designs/index.csv`. The project folder `C:\Dev\summit-and-oil` is empty, so everything here is new.

**What I found on your PC**
- Upscayl CLI: `C:\Program Files\Upscayl\resources\bin\upscayl-bin.exe`, with models in `...\resources\models\`: digital-art, high-fidelity, remacri, ultramix-balanced, ultrasharp, upscayl-standard and upscayl-lite (all 4x).
- **Python is not installed.** Only the Store shortcut exists. You will run `winget install Python.Python.3.12` once.
- The first painting is at `C:\Dev\investment-app\alpine-valley-oil-ORIGINAL.png` (1536×1024, landscape), which looks like the wrong folder. I'll copy it into `inbox\alpine-valley.png`.

**Decisions made**
- Design names come from the filename: `alpine-valley.png` becomes `001-alpine-valley`.
- Rooms are a reusable library tagged by colour mood. I write ChatGPT prompts only when no room suits a painting.
- Frames match PrintShrimp's pine frames: 10–14 mm moulding and 20–25 mm deep. Code-drawn frames and the size guide use 12 mm moulding (`frame_moulding_mm = 12`), with a depth shadow based on about 22 mm.
- No mount, so the print runs edge to edge. A single `mount_mm = 0` setting in config changes this later.
- The painting is never stretched in any image.

## Folder layout
```
summit-and-oil/
  .gitignore            designs/, inbox/*, .venv/, __pycache__/, assets/rooms/**/*.png|jpg
  config.toml           Upscayl path and model, prices (reference only), brand colours,
                        frame_moulding_mm, mount_mm, Etsy image size
  requirements.txt      pillow, numpy, opencv-python
  process.py            ONE command: processes everything in inbox/
  status.py             python status.py 001 listed | printshrimp
  check_listing.py      validates listing.md
  pipeline/
    upscale.py          Upscayl CLI wrapper + model comparison sheet
    printfiles.py       A-ratio centre-crop, A4/A3/A2 @300 DPI, sRGB, DPI warning
    frames.py           code-drawn black/white/oak pine frames (12 mm moulding), shadows
    rooms.py            rooms.json loading, colour-mood matching, perspective paste
    listing_images.py   the 7 images
    brand.py            fonts, colours, logo (single-line mountains + ochre sun)
    index.py            designs/index.csv read/write
  tools/mark_room.py    one-off helper: click 4 corners, ratio check, add tags, saved to rooms.json
  assets/
    fonts/              Cormorant Garamond + Inter (OFL, plus OFL.txt)
    rooms/landscape/  rooms/portrait/  rooms/rooms.json (committed)
  docs/
    PLAN.md             copy of this plan
    room-prompts.md     ChatGPT room prompts
  inbox/  (.gitkeep)
  designs/
    index.csv
    001-alpine-valley/
      source/  original.png, upscaled-4x.png
      print-files/  A4.jpg A3.jpg A2.jpg
      listing-images/  01-hero.jpg ... 07-info-card.jpg
      listing.md
      room-prompts.md   (only when no library room fits)
  .claude/commands/process-design.md
  README.md
```
Note: room images are gitignored because they are large. Only `rooms.json` (corners and tags) is committed. Back up `designs/` and `assets/rooms/` separately, for example to OneDrive.

## How each step works

**1. Upscale.** `upscayl-bin.exe -i in -o out -s 4 -m <models dir> -n <model> -f png`. On the first run, `python process.py --compare-models` runs digital-art, high-fidelity, remacri and ultramix-balanced. It makes `compare.jpg` with 100% crops of the same textured area side by side. You pick one and it is saved in `config.toml`.

**2. Print files.** Centre-crop the 4× upscale to 1:1.414. The alpine valley gives 6144×4096 → 5793×4096. Lanczos-resize to A4 3508×2480, A3 4961×3508 and A2 7016×4961 (swapped for portrait). Save as JPG quality 95, sRGB with an ICC profile embedded, at 300 DPI. Effective DPI = crop px ÷ paper inches, and it warns below 200. Alpine valley at A2 is about 249 DPI, which is fine.

**3. Listing images.** 2800×2100 (4:3), sRGB JPG quality 88, each about 1–3 MB, well under Etsy's limit. Every image uses the same A-ratio crop as the print files, so customers see exactly what they will get. The painting pixels are only scaled or perspective-warped (both keeping the A ratio), never recoloured. The one exception is a soft frame-edge shadow at the border.
1. **Hero:** a living-room scene from the library, painting warped into the frame opening (OpenCV `getPerspectiveTransform` + `warpPerspective`, anti-aliased mask).
2. **Second room:** a bedroom or hallway with a different frame colour from the hero.
3. **Close-up:** a 1:1-pixel crop of the upscale, taken from the most textured area (highest Laplacian variance). `--closeup x,y` overrides it.
4. **Frame options:** three code-drawn pine frames (black, white, oak) with 12 mm moulding to scale, on a cream wall. Oak uses procedural grain, and each frame has a depth shadow, with small Inter labels.
5. **Size guide:** a wall with a sofa silhouette about 200 cm wide, and A4, A3 and A2 frames at true relative scale, including the 12 mm moulding, labelled with size and cm.
6. **Unframed:** the print on cream with a soft paper shadow.
7. **Info card:** cream background, logo, and the lines "PRINT ONLY / MATTE PAPER / TRACKED UK DELIVERY / PLEXIGLASS FRAMES, READY TO HANG" in uppercase Cormorant with wide letter-spacing, plus small Inter sub-labels and ochre dividers.

**4. Rooms.** `python tools/mark_room.py assets/rooms/landscape/x.png` opens an OpenCV window and you click the 4 corners of the opening.
- **Aspect check:** it measures the opening's ratio (average of the opposite side lengths) against 1.414:1 (or 1:1.414 for portrait). If it's more than 3% off, it warns you and offers to [r]eject the room or [c]rop the opening inward, centred, to the correct ratio.
- It then shows a live preview with the alpine valley warped in, and you confirm.
- It asks for the room type, frame colour and mood tags, and saves everything to `rooms.json`.

When processing, `rooms.py` re-checks the ratio (and refuses rooms outside 3%). It keeps rooms with the right orientation and picks the best match by comparing the painting's k-means palette against each room's tags and stored palette. Hero = living room; image 02 = bedroom or hallway with a different frame colour. The slash command can override the choice with `--rooms id1,id2`.

**5. Tracking.** Each processed image moves from `inbox/` into `designs/NNN-name/source/original.*`. A row goes into `index.csv`: number, name, date, orientation, upscale model, status=processed, etsy_url, notes. `status.py` updates the status to listed or printshrimp. If an image fails, it stays in the inbox and the error is reported.

**6. `/process-design` slash command** (`.claude/commands/process-design.md`):
1. Run `.venv\Scripts\python process.py`.
2. For each new design, look at the painting and listing images and check the room choice.
3. If no room suits the painting, write `room-prompts.md`.
4. Write `listing.md`:
   - Title (140 characters or fewer, keyword-led, e.g. "Alpine Valley Oil Painting Print, Mountain Wall Art...").
   - Exactly 13 tags, each 20 characters or fewer.
   - A description covering:
     - sizes with cm: A4 (21 × 29.7 cm), A3 (29.7 × 42 cm), A2 (42 × 59.4 cm), unframed or framed (no prices)
     - matte paper
     - frame options: pine frames in black, white or oak with shatter-resistant plexiglass, ready to hang
     - delivery: "Free tracked UK delivery, usually 2–3 working days after dispatch (dispatched in 1–2 working days)", UK only
     - "Print only, no physical painting."
     - disclosure: "An AI-assisted digital artwork created from a landscape photograph, refined through several rounds of edits. Not hand-painted."
5. Run `check_listing.py`. It checks the title length, that there are exactly 13 tags of 20 characters or fewer, and that the disclosure and delivery wording are present. It fails if it finds "£".

## Build order (test each step on alpine valley before moving on)
0. Copy this plan to `docs/PLAN.md` and the room prompts to `docs/room-prompts.md`. You run `winget install Python.Python.3.12`. I create `.venv` and `requirements.txt`, run `git init` and add `.gitignore`, download the fonts (google/fonts GitHub, OFL), copy the painting to the inbox, and write `config.toml`.
1. Upscale and model comparison. **You pick a model.**
2. Print files and DPI check.
3. `mark_room.py` (with the ratio check) and `rooms.json`. You generate rooms with the prompts below while I build step 4.
4. Images 03–07. **You review them.**
5. Images 01–02, using your first rooms. **You review them.**
6. `process.py` end to end, the inbox move, `index.csv` and `status.py`.
7. The `/process-design` command, `listing.md` and `check_listing.py`.
8. README: setup, the one command, model choice, how to add a room, status updates and backups.

## ChatGPT room prompts: alpine valley palette
Palette: cerulean sky into warm gold, snow white with lavender-blue shadows, olive and moss green, deep pine green, ochre light, stone grey, tiny violet and yellow flower accents. Rooms stay muted so the painting stays the hero. Tags: `sage-oak-warm`, `alpine`, `green-gold`.

Shared rules, pasted into every prompt:
> Photorealistic interior photograph, 3:2 landscape image. Camera faces the wall perfectly straight-on at the frame's height, with no tilt or angle, so the frame is a perfect rectangle. One empty picture frame hangs on the wall in LANDSCAPE orientation. Its outer proportions are about 1.414 wide to 1 tall (A-paper ratio). Thin, simple, flat pine moulding about 12 mm wide. NO mount or white border. Behind the glass is a completely blank, flat, evenly lit pale grey surface: no artwork, no pattern, no reflections or glare. Nothing overlaps the frame (no plants, lamps or furniture in front of it). The frame fills about 30–40% of the image width and sits above furniture. Soft natural daylight from the side. No people, no text, no logos.

1. **Living room (hero), black frame:** "...a calm Scandinavian-meets-cottage living room. Warm cream plaster wall with a slight sage-green undertone. Below the frame is a low oak sideboard with a stoneware vase of dried grasses off to the side and a small stack of books. To one side, the edge of a moss-green linen sofa with an ochre/mustard cushion and a dusty cornflower-blue wool throw. Light oak floor and a natural jute rug. Muted, earthy, sunlit late-afternoon mood. Thin matte BLACK frame." Tags: living, black.
2. **Bedroom, oak frame:** "...a serene bedroom. Soft warm-white wall. Below the frame is the top of an upholstered headboard in deep olive green. Bedding in oatmeal linen with a pale lavender-grey throw and one mustard cushion. A small oak bedside table at the edge of the frame with a ceramic lamp (not overlapping the frame). Golden-hour light. Thin natural OAK frame." Tags: bedroom, oak.
3. **Hallway, white frame:** "...a bright entrance hallway. Upper wall painted pale stone grey, lower half wood panelling in muted sage green. Below the frame is a narrow oak console with a small brass dish and a sprig of eucalyptus in a jar. Pale stone floor. Morning light. Thin matte WHITE frame." Tags: hallway, white.

Optional fourth prompt for portrait designs: the same rules with "PORTRAIT orientation, proportions about 1 wide to 1.414 tall, 2:3 portrait image". Save rooms as `assets/rooms/landscape/living-sage-black-01.png` and so on. Any room whose opening comes out more than 3% off the A ratio is caught by `mark_room.py`.

## Verification
- Step 1: `compare.jpg` visually shows texture differences, and the upscale is 6144×4096.
- Step 2: a Pillow check confirms the exact pixel sizes, DPI=300 and an embedded sRGB profile. The DPI warning is tested with a small dummy image.
- Step 3: `mark_room.py` warns on a deliberately skewed test quad and crops it correctly.
- Steps 4–5: I view each JPG. A pixel-diff check makes sure the unframed image's painting area matches the resized source (no recolouring). File sizes are under 5 MB and the shortest side is at least 2000 px.
- Step 6: drop the alpine valley into the inbox and run `python process.py`. The folder `001-alpine-valley` is complete, the inbox is empty and the CSV row is correct. A rerun with an empty inbox is a no-op.
- Step 7: run `/process-design`, then `check_listing.py`, which should pass: 13 tags, no "£", the approved disclosure and delivery wording, and no "Royal Mail".
