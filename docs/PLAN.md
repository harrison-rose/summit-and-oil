# Summit & Oil: design processing pipeline

## Context
The Etsy print shop needs a pipeline that can produce lots of listings with as little manual work as possible. The long-run flow is:

1. The painting generator turns landscape photos (your own or public domain / CC0) into oil-style painting candidates with OpenAI's image edit API, and written theme prompts into candidates on your own PC.
2. **You pick the keepers** on a review page. They go into `inbox/`.
3. One command processes the inbox: upscaled sources, PrintShrimp print files, 9 Etsy listing images that show the painting exactly, and the listing text.
4. **You approve each finished listing** on the review page, and it is sent to Etsy (as a draft at first).

Everything is tracked in a master `designs/` folder and `designs/index.csv`. You can still drop a painting into `inbox/` by hand at any time; the inbox is the meeting point between the generator and the rest of the pipeline. One paid image API is used: OpenAI's, for painting photos, with every call's cost logged and a monthly budget. Rooms, theme paintings and changes to a painting are generated locally. Etsy's own API is free to use (normal Etsy listing fees still apply).

**Your PC**
- Python 3.12 is installed, and the project uses `.venv`.
- Upscayl CLI: `C:\Program Files\Upscayl\resources\bin\upscayl-bin.exe`, with models in `...\resources\models\`: digital-art, high-fidelity, remacri, ultramix-balanced, ultrasharp, upscayl-standard and upscayl-lite (all 4x). **Chosen model: high-fidelity-4x.**
- GPU: NVIDIA GeForce RTX 3070 Ti, 8 GB. That runs SDXL models comfortably (about 10–20 s per image) and compressed (quantized) Flux schnell at about a minute per image. Full-size Flux dev is too big for 8 GB and its licence restricts commercial use, so it is not used.
- The first painting is in `inbox\alpine-valley.png` (1536×1024, landscape).

**Decisions made**
- Design names come from the filename: `alpine-valley.png` becomes `001-alpine-valley`.
- Rooms are photos of **empty walls**, with no frame in them. The pipeline draws the frame itself, so the frame is always exactly the A-paper ratio and any room can show any frame colour. Rooms are a reusable library tagged by colour mood.
- Frames match PrintShrimp's pine frames: 10–14 mm moulding and 20–25 mm deep. All code-drawn frames use 12 mm moulding (`moulding_mm = 12`), with a depth shadow based on about 22 mm.
- No mount, so the print runs edge to edge. A single `mount_mm = 0` setting in config changes this later.
- The painting is never stretched or recoloured in any image.
- Photos are painted with OpenAI's image edit API, because the local ComfyUI version changed the scene, left a yellow haze and was glitchy on 8 GB. Rooms, theme paintings and changes run locally with ComfyUI, and `--local` still paints photos there. Models must allow commercial use of their output; each model's licence or terms are checked before it is used.
- The OpenAI key is read from the `OPENAI_API_KEY` environment variable only, set in Windows' "Edit environment variables for your account" window. It is never written into code, config or git.
- Painting sources are a mix: your own photos, public domain / CC0 photos, and prompt-only paintings. The source of every design is recorded, so you can always show where it came from.
- A person always picks the painting keepers and approves listings. Nothing goes from generator to Etsy unseen. This keeps quality up, keeps the AI disclosure honest, and keeps the shop inside Etsy's rules on AI-assisted, mass-produced items.
- Etsy publishing starts as **drafts** until you trust it enough for Approve to publish straight away.

## Folder layout
```
summit-and-oil/
  .gitignore            designs/, inbox/*, sources/photos/**/*.jpg|png, .venv/, __pycache__/,
                        assets/rooms/**/*.png|jpg, .env
  .env                  Etsy API keys (never committed)
  config.toml           Upscayl path and model, prices, brand colours, frame sizes,
                        Etsy image size, ComfyUI address, generation settings
  requirements.txt      pillow, numpy, opencv-python, openai
  process.py            ONE command: processes everything in inbox/
  status.py             python status.py 001 listed | printshrimp
  check_listing.py      validates listing.md
  review.py             local review page: pick painting keepers, approve listings
  generate_rooms.py     generate new empty-wall rooms with ComfyUI
  generate_paintings.py generate painting candidates from photos / theme prompts
  pipeline/
    upscale.py          Upscayl CLI wrapper + model comparison sheet
    printfiles.py       A-ratio centre-crop, A4/A3/A2 @300 DPI, sRGB, DPI warning
    frames.py           code-drawn black/white/oak pine frames (12 mm moulding), shadows
    rooms.py            rooms.json loading, colour-mood matching, frame placement
    listing_images.py   the 9 images
    video.py            the 11 s Etsy listing video (Pillow frames piped to ffmpeg)
    pinterest.py        Pinterest pins, pinterest.md (Claude, checked), the gallery wall
    listing_text.py     runs `claude -p` to write listing.md
    brand.py            fonts, colours, logo (single-line mountains + ochre sun)
    index.py            designs/index.csv read/write
    comfy.py            ComfyUI local HTTP client (queue workflow, fetch images)
    openai_paint.py     OpenAI image edit: photo + style reference -> paintings, cost log, budget
    etsy.py             Etsy Open API v3: draft listing, images, inventory
  tools/mark_room.py    helper: drag where the frame hangs, add tags, saved to rooms.json
  workflows/            ComfyUI workflow JSON files (rooms, paintings)
  assets/
    fonts/              Cormorant Garamond + Inter (OFL, plus OFL.txt)
    style/              alpine-valley-reference.png: 001's painting, the style reference
                        for OpenAI (gitignored; copied from designs/001 when missing)
    rooms/              room images (gitignored), originals/, candidates/ (gitignored),
                        rooms.json and room-prompts.toml (committed)
  sources/
    photos/own/         your photos
    photos/cc0/         public domain / CC0 photos, each with a .json sidecar (URL, author, licence)
    themes.toml         theme prompts for prompt-only paintings (committed)
  docs/
    PLAN.md             this plan
    room-prompts.md     empty-wall room prompts
  inbox/  (.gitkeep)
  designs/
    index.csv
    _candidates/        painting candidates waiting for you to pick
    _costs/openai.csv   every OpenAI call: tokens, cost in £ with VAT, month-to-date total
    _gallery/003-007-011/  gallery-wall.jpg, gallery-pin.jpg
    001-alpine-valley/
      source/  original.png, upscaled-4x.png, provenance.json
      print-files/  A4.jpg A3.jpg A2.jpg
      listing-images/  01-hero.jpg ... 09-info-card.jpg, video-etsy.mp4
      pinterest/  pin-room.jpg, pin-artwork.jpg
      pinterest.md
      listing.md
  .claude/commands/process-design.md
  README.md
```
Note: room images, photos and designs are gitignored because they are large. Only `rooms.json`, `themes.toml` and the photo sidecars are committed. Back up `designs/`, `sources/photos/` and `assets/rooms/` separately, for example to OneDrive.

## How each step works

**1. Upscale.** `upscayl-bin.exe -i in -o out -s 4 -m <models dir> -n <model> -f png`. `python process.py --compare-models` upscales the first inbox image with digital-art, high-fidelity, remacri and ultramix-balanced. It makes `compare.jpg` with 100% crops of the same textured area side by side, and `python process.py --set-model <name>` saves the choice in `config.toml`. The chosen model is high-fidelity-4x.

**2. Print files.** Centre-crop the 4× upscale to 1:1.414. The alpine valley gives 6144×4096 → 5793×4096. Lanczos-resize to A4 3508×2480, A3 4961×3508 and A2 7016×4961 (swapped for portrait). Save as JPG quality 95, sRGB with an ICC profile embedded, at 300 DPI. Effective DPI = crop px ÷ paper inches, and it warns below 200. Alpine valley at A2 is about 248 DPI, which is fine.

**3. Listing images.** 2800×2100 (4:3), sRGB JPG quality 88, each about 1–3 MB, well under Etsy's limit. Every image uses the same A-ratio crop as the print files, so customers see exactly what they will get. The painting pixels are only scaled, never recoloured. The one exception is a soft frame-edge shadow at the border.
1. **Close hero:** the framed print filling about 70% of the image (`hero_frame_frac`), centred, on the living-room wall from the library (its real colour, light and shadows). Only the room is enlarged; the painting and frame are drawn at full output resolution. This is the search thumbnail, so it shows the print off.
2. **Room view:** the same room and placement, cropped so the frame fills about 45% of the width (`room_frame_frac`), with the furniture visible to show the true size.
3. **Second room:** a bedroom or hallway, with a different frame colour from the hero.
4. **Texture close-up:** a 1:1-pixel crop of the upscale, taken from the most textured area (highest Laplacian variance), with a small inset of the whole painting marking where the crop is. `--closeup x,y` overrides the area.
5. **Corner detail:** a close-up of one frame corner (oak, to show the grain and mitre) with the painting's edge at 1:1 and the depth shadow on the wall.
6. **Frame options:** three code-drawn pine frames (black, white, oak) with 12 mm moulding to scale, on a cream wall. Oak uses procedural grain, and each frame has a depth shadow, with small Inter labels.
7. **Size guide:** a wall with a sofa silhouette about 200 cm wide, and A4, A3 and A2 frames at true relative scale, including the 12 mm moulding, labelled with size and cm.
8. **Unframed:** the print on cream with a soft paper shadow.
9. **Info card:** cream background, logo, and the lines "PRINT ONLY / MATTE PAPER / TRACKED UK DELIVERY / PLEXIGLASS FRAMES, READY TO HANG" in uppercase Cormorant with wide letter-spacing, plus small Inter sub-labels and ochre dividers.

**The listing video** (`pipeline/video.py`, `[video]`): `listing-images/video-etsy.mp4`.
- **Format:** 1080×1080 H.264 (High, yuv420p, tagged BT.709), 30 fps, exactly 11 s (330 frames), no audio, CRF 20. That's about 4 MB, under Etsy's 20 MB; the size and the frame count are checked.
- **How it's made:** no AI. Pillow renders each frame, and the raw RGB goes to ffmpeg from `imageio-ffmpeg`.
- **No stretching:** each frame is a square window into a still that is rendered once (plus half and quarter copies, for speed), scaled equally on both axes. Crossfades blend whole frames.
- **Motion:** each zoom scales about the one point its start and end views share, so it moves like a straight dolly, with a cosine ease.
- **The sequence:**
  1. **0–3 s:** hold 0.5 s on the busiest brushwork at 1:1 (found as for image 04), then push out to the whole painting on cream with a soft paper shadow.
  2. **3–7 s:** the hero room from image 01 (same room, placement and frame colour) fades in over 0.8 s. At that moment the painting is the same size and position as at the end of part 1, so the room appears around it. The camera then pulls back to a square view with the frame at about half the width and the furniture showing.
     - The room is enlarged so the painting is drawn at least as sharp as it appears; the painting itself is never enlarged.
     - With no living room, a plain cream wall is used.
  3. **7–10 s:** crossfades (0.5 s each) from the hero's frame colour to the other two.
  4. **10–11 s:** the room dips to cream, then the logo fades in.
- **When it's made:** `process.py` makes it after the listing images. `--redo` and `--refinish` remake it, because they rebuild that folder. `--no-video` skips it, and `--media NNN,NNN` remakes it alone.
- A failed video is a note on the design, not a failed design.

**4. Rooms.** Rooms are straight-on photos of an empty wall above furniture (see `docs/room-prompts.md`). `python tools/mark_room.py assets/rooms/x.png` opens an OpenCV window:
- If the image is smaller than the listing image (2800×2100), it is upscaled with Upscayl first, using `[rooms] upscale_model` (ultrasharp-4x: the painting model, high-fidelity, invents a crazed texture on plain walls). The original is kept in `assets/rooms/originals/`.
- The window opens with a **suggested placement**. The tool finds the top edge of the furniture below the wall (and any wall-wide dado rail or panelling line), works out the scale from a typical furniture width for the room type (`[rooms] furniture_width_cm`), and places a true-size A2 frame centred over the furniture, about 20 cm above it, on plain wall (it moves sideways or up to avoid decor and its shadows). If no furniture is found it guesses the scale from the image width.
- You answer: Enter = yes (save), Esc = no (quit without saving), or adjust first. Adjusting: drag a new box (locked to the A ratio, so there is no ratio check to fail), arrow keys nudge, `+`/`-` resize, `a` restores the suggestion, `x` clears. `o` switches between the landscape and portrait placement (a room can hold both; the first switch starts from a suggestion). Closing the window also offers to save.
- A size check warns, in red, when the print would look more than about a third bigger or smaller than A2 next to the furniture, because customers judge the print size from the room photo.
- The box is the print area. The frame's 12 mm moulding is drawn around it at the scale of an A2 frame (`[rooms] frame_size`), with a 22 mm depth shadow.
- The window shows a live preview with a painting framed in place, so you see the real result while dragging.
- It warns if the frame would not fit inside the 4:3 listing crop.
- Enter saves the placement, the detected furniture and the room's palette (k-means, 5 colours) to `rooms.json` straight away. It then asks for the room type (living, bedroom, hallway, office, other; guessed from the filename) and mood tags (a few comma-separated words for the room's colours and feel, e.g. `sage-oak-warm, alpine, green-gold`), and updates the room.

When processing, `rooms.py` picks rooms that have a placement for the painting's orientation, and picks the best match by comparing the painting's k-means palette against each room's tags and stored palette. Images 01 and 02 = a living room (the same room and placement, two crops); image 03 = bedroom or hallway. The frame colour is chosen per room: black for 01–02 (the strongest thumbnail; white if the wall is dark), and for image 03 oak on a light wall or white otherwise, never the same as 01–02. If no bedroom or hallway fits, image 03 is skipped with a note, and the listing has 8 images until one is added. The slash command can override the choice with `--rooms id1,id2`.

**5. Tracking.** Each processed image moves from `inbox/` into `designs/NNN-name/source/original.*`, with its `provenance.json` if it has one. A row goes into `index.csv`: number, name, date, orientation, upscale model, source type (own photo, CC0 photo, prompt, manual), status=processed, etsy_listing_id, etsy_url, notes. `status.py` updates the status (approved, draft, listed, printshrimp). If an image fails, it stays in the inbox and the error is reported; work happens in a hidden `.work-*` folder that is removed on failure, so no half-built design is left behind. `python process.py --redo NNN` rebuilds a design's listing images (for example after adding rooms), optionally with `--rooms` or `--closeup`. A small source still processes: its print files carry the low-DPI warning in the CSV notes, and the texture close-up is enlarged instead of 1:1.

**6. Listing text.** Written by Claude from the painting and its listing images, automatically by `process.py` for each new design (`pipeline/listing_text.py`). It runs `claude -p` on your Claude subscription (no API key), with only the Read tool so Claude can look at the images and change nothing; the model and the number of tries are in `config.toml [listing_text]` (`sonnet`, 3 tries). `process.py --text NNN` rewrites one design's listing (keeping the old one as `listing.prev.md`), `--no-text` skips it. The `/process-design` slash command (`.claude/commands/process-design.md`) adds a review in Claude Code: room choice and the text.
1. Claude looks at the painting and images 01–03 and 08, and says in a short note whether each room's colours suit the painting. A clash is printed and saved in the design's notes in `index.csv`.
2. Write `listing.md` in a fixed format that later steps read: a `## Title` line, a `## Tags` list (one `- tag` per line) and a `## Description`. The rules (lengths, required wording, banned words, disclosures per source type) live in `config.toml` `[listing]`, so the checker and the writer share them.
   - Title (140 characters or fewer, keyword-led, e.g. "Alpine Valley Oil Painting Print, Mountain Wall Art...").
   - Exactly 13 tags, each 20 characters or fewer, including gift-intent tags where they fit (`gift_tags`: nature lover gift, hiking gift, housewarming gift, mountain lover gift).
   - A description: Claude writes only the intro paragraph, 2–4 sentences on what the painting shows, how it's painted and the rooms it suits. The rest is `[listing] template`, word for word (`apply_template` rebuilds it after Claude answers), under these headings in this order:
     - **SIZES:** A4 (21 × 29.7 cm), A3 (29.7 × 42 cm), A2 (42 × 59.4 cm), each unframed or framed (no prices).
     - **PRINT:** matte paper.
     - **FRAMES:** pine frames in black, white or oak, with shatter-resistant plexiglass, ready to hang.
     - **DELIVERY:** "Free tracked UK delivery, usually 2–3 working days after dispatch (dispatched in 1–2 working days). Delivery is UK only."
     - **WHAT YOU RECEIVE:** "A physical print on matte paper, either unframed or in the frame you chose. Print only, no physical painting."
     - **PLEASE NOTE:** the disclosure that matches the design's source (see step 10), and "Colours may vary slightly between screens."
   - No real place names (`[listing] place_names`: Alps, Swiss, Lake District, Dolomites and others) in the title, tags or description. The exception is a design whose `source/provenance.json` records a `location`; only the names in that location are then allowed. "Alpine" is a describing word and is fine.
3. **Checking.**
   - The result is checked with the same rules as `check_listing.py`.
   - If it fails, Claude is shown the problems and fixes them, without looking at the images again, up to 3 tries.
   - A listing that still fails is saved anyway, and the problems go in the design's notes.
   - If Claude can't run (not installed, logged out, offline), the design is still built and the notes say to run `process.py --text NNN` later.

   `check_listing.py` runs on all designs with a `listing.md`, or on one with `check_listing.py 001`. It checks:
   - the title length, and exactly 13 tags of 20 characters or fewer;
   - the right disclosure for the design's source type, under PLEASE NOTE;
   - an intro paragraph, then the six headings, each alone on its line, in order;
   - the required wording: delivery, sizes in cm, matte paper, frames, the WHAT YOU RECEIVE line and the colours line. Dashes and × may be typed as hyphens and x.

   It fails on:
   - "£", "GBP" or "Royal Mail";
   - a real place name without a recorded location;
   - a source type with no approved disclosure yet.

**6b. Pinterest** (`pipeline/pinterest.py`, `[pinterest]`). For each new design, after its listing text, `pinterest/` gets two 1000×1500 (2:3) pins:
- **`pin-room.jpg`:** the hero room from image 01 (same room and frame colour), cropped tall so the frame fills about 62% of the width with the furniture below. A small logo sits on a soft cream badge at the bottom.
- **`pin-artwork.jpg`:** the whole painting on cream with a paper shadow, then a 1:1 crop of its busiest brushwork (as image 04), then the logo.

**`pinterest.md`** (`## Title`, `## Description`, `## Board`) is written by `claude -p` (no tools) from `listing.md`'s title, tags and intro. It is checked, with up to 3 tries:
- the title is 100 characters or fewer, and the description 500 or fewer;
- the board is one of `[pinterest] boards`;
- none of `[pinterest] banned` (£, $, GBP, price, sale, discount, Royal Mail);
- no "hand-painted" or "original painting";
- the same place-name rule as the listing.

`--no-pins` skips the pins and `pinterest.md`; `--media NNN,NNN` remakes them, with the video. A failure is a note on the design.

**Gallery wall** (`process.py --gallery 003,007,011`). Exactly three designs, each approved, draft, listed or printshrimp; any other status is refused.
- **The room:** the best palette match among living rooms for the first design (or `--rooms ID`), with the hero frame colour for that room.
- **Hanging:** the prints hang side by side at A3 (`gallery_size`), 80 mm apart, centred on the room's marked placement and on a shared centre line. The scale comes from that A2 placement. If three A3s are wider than the furniture, they drop to A4.
- **Rendering:** as with images 01–03, only the room is cropped and scaled; each print is drawn at output resolution.
- **Outputs,** in `designs/_gallery/<numbers>/`:
  - `gallery-wall.jpg` (2800×2100), with the frames filling about 72% of the width;
  - `gallery-pin.jpg`: a square room view (three prints side by side don't fit a tall crop of a room), the three prints in a row below, and the logo.
- **Caption:** both carry a small "Other prints sold separately" tab. Any image showing more than one design needs it; 06 and 07 show one design's options, so they don't.
- **`--add-to-listings`:** copies `gallery-wall.jpg` into each design as `listing-images/10-gallery-wall.jpg`, which `send_to_etsy` uploads as image 10. It's skipped with a message if it would leave fewer than `[etsy] keep_free_photos` (1) of Etsy's `max_photos` (20; Etsy's API spec: a listing "can include up to 20 images") free, keeping one slot for a real photo of a test print. Not done by default.

**7. Local image generation (ComfyUI).** ComfyUI is installed once (the portable Windows build, in `C:\ComfyUI\ComfyUI_windows_portable`, outside the project) and runs on the RTX 3070 Ti. `pipeline/comfy.py` starts it in the background when needed and stops it afterwards, talks to it over its local HTTP address (`http://127.0.0.1:8188`, free, no account), queues a workflow from `workflows/` and collects the images. Rooms use RealVisXL V5.0 (fp16, licence CreativeML Open RAIL++-M, which allows commercial use of the images) with the settings on its model card (DPM++ SDE Karras, 30 steps, 1152×896). Paintings will use an SDXL model plus an oil-painting style add-on (LoRA) and ControlNet. Settings live in `config.toml [comfyui]` so every image has the same house style.

Rooms are generated from recipes in `assets/rooms/room-prompts.toml` (prompt, room type and mood tags; shared style and negative prompt). `python generate_rooms.py living-sage --count 6` makes a batch in `assets/rooms/candidates/` (about 30 seconds a room). Each candidate gets the automatic placement from step 3 and a preview with a painting framed in it; candidates where the furniture can't be found or the wall behind the frame isn't plain are marked REJECTED. One `sheet.jpg` shows the batch; `python generate_rooms.py --accept <batch> 2,5` upscales the chosen rooms, places them and adds them to `rooms.json` with the recipe's type and tags. `mark_room.py` adjusts any of them. Prompts ask for low, uncluttered furniture because tall decor (pampas grass) hides the furniture top the placement relies on. When `rooms.py` finds no good palette match for a painting, `process.py` notes it and you can add a recipe for that mood.

**8. Review page.** `python review.py` starts a small local web page (`http://127.0.0.1:8765`, this PC only, Python's built-in server, no packages) and opens it in your browser. Every button sends a secret token made when the page starts, so other websites can't press them. Two tabs:
- **Paintings:** each batch in `designs/_candidates/<batch>/` as a grid (each candidate is an image plus its provenance `.json`). **Keep** moves the painting and its provenance into `inbox/`, named from the provenance; **Finish batch** deletes the ones not kept. A **Process inbox** button at the top runs `process.py` in the background and shows its output.
- **Listings:** every design with status `processed`: the 9 images (click to enlarge), and the title, 13 tags and description in editable boxes with character counts, checked against the shop's rules as you type. **Save text** writes `listing.md`; **Rewrite with Claude** runs `process.py --text NNN`; **Approve** saves, checks and sets the status to `approved` (refused while anything fails the check); **Decline** sends the design folder to the Recycle Bin and removes its `index.csv` row; numbers are never reused. Approved designs and Etsy designs are listed under ACCEPTED, with **Back to review**. From step 12, Approve also sends the listing to Etsy.

**9. Etsy publishing.** `pipeline/etsy.py` uses the Etsy Open API v3 (checked against Etsy's published OpenAPI spec, December 2026), with Python's standard library only. You register an app once: the seller app (your own shop only, approved within minutes) or a personal app; its Callback URL is `http://localhost:3003/oauth/redirect`. The keystring and shared secret live in `.env`; every request sends `x-api-key: keystring:shared_secret`. `etsy_setup.py` signs in through OAuth 2 with PKCE (scopes `listings_r listings_w shops_r`; the browser comes back to a one-off local page), saves the tokens in `.etsy-tokens.json` (access 1 hour, refresh 90 days, renewed automatically) and finds the shop, its delivery profile, processing profile (made to order preferred), production partner (PrintShrimp preferred), return policy and the Art & Collectibles > Prints > Digital Prints category, saving their ids in `config.toml [etsy.shop]`. It changes nothing on Etsy. Approve on the review page then runs `send_to_etsy.py NNN`: createDraftListing (title, description, tags, who_made `i_did`, when_made `made_to_order`, physical, the profiles, PrintShrimp as production partner, the lowest price), the 9 images uploaded with rank 1–9 and alt text, and updateListingInventory with 12 products: custom variations Size (513: "A4 - 21 x 29.7 cm" ... Etsy doesn't allow brackets) × Frame (514: Unframed, Black, White, Oak frame), priced from `config.toml [prices_gbp]` with price_on_property on both, and every product carrying the design's one SKU (`SO-045`; sku_on_property empty), which is how PrintShrimp matches an order to the product holding that design's print files. Prices are used here only, never in the description text. Progress is kept in `designs/NNN/etsy.json`, so a send that stops part-way carries on instead of making a second listing. `publish = true` in `[etsy]` makes it publish straight away. The listing ID and URL (the draft editor link, or the live listing) are written to `index.csv` with status `draft` or `listed`.

**10. Painting generator.** `python generate_paintings.py` makes candidates into `designs/_candidates/<batch>/`:
- **From a photo** (the main way): you drop your own photos into `photos/`, or the review page's **Paint photos** button runs it. `pipeline/openai_paint.py` sends each photo to OpenAI's image edit endpoint (`[openai_paint]`).
  - **Model:** `gpt-image-2.6-sunburst`, which OpenAI's docs (December 2026) recommend "where editing precision matters most". `gpt-image-1` was shut down in October 2026.
  - **Two input images:** the photo (upright from EXIF, shrunk to 2048 px) and `assets/style/alpine-valley-reference.png` (001's painting).
  - **The prompt:**
    - keep image 1's exact composition and landmarks, and take only the style of image 2;
    - impasto foreground, softer hazy distance, calm painted sky, warm late-afternoon light, crisp edges, deep darks and bright highlights;
    - remove pylons, roads, cars, people and signs;
    - no text, signature, frame or border, and no yellow cast.
  - **Size and settings:** 1536×1024, or 1024×1536 for a portrait photo. Medium quality, and 2 versions in one call, so the input images are paid once. The first test (4 versions) was good enough to cut this to 2.
  - **Batches:** one candidate batch per photo, named after it. `--limit N` paints only the first N photos, and `--count` sets the number of versions.
  - **Text check:** Claude checks each version, and versions with writing are rejected (the repair needs ComfyUI). Blurry ones are rejected too. A version close to an existing design is kept with a `similar_to` note.
  - **Cost:**
    - Each call's `usage` tokens are priced at the per-1M rates in config ($5 text in, $8 image in, $30 image out), × `usd_to_gbp` × `vat_multiplier` (1.2).
    - The result is logged in `designs/_costs/openai.csv` with the month-to-date total.
    - Before a call, the cost is estimated from the log: the average input cost per call + n × the average output cost per image (n × `est_gbp_per_image` before any data exists).
    - The run stops if that would take the month over `monthly_budget_gbp`. It is £9.48: your $10 OpenAI monthly limit × 0.79 × 1.2 VAT.
    - Measured: £0.16 a photo at n=2, so 60 photos is about $10.11, just over the limit.
  - **Provenance:** the photo file, ownership (own / licensed plus licence), the model, quality, size, prompt, cost, date and the optional `location` from the photo's `.json`.
  - **`--local`** paints with ComfyUI instead:
    - the `detailed` photo style, with a Canny-edge ControlNet keeping the composition;
    - a partial denoise from the photo itself;
    - a Claude description of the photo for the prompt.

  Painted photos move to `photos/done/`. Free or licensed photos go in `sources/photos/cc0/` with a sidecar `.json` giving URL, author and licence, or they are skipped.
- **From a theme** in `sources/themes.toml` (e.g. Alps, Lake District, Scottish Highlands, seasons), with no photo.
- It generates about 1216×832 (close to the A ratio), then a second hi-res pass to about 1800 px on the long side (enlarged in pixels and repainted at denoise 0.35; enlarging in latent space smeared the brushwork into streaks), so the 4× upscale gives well over 200 DPI at A2.
- It makes 10–20 versions per scene and drops weak ones automatically: blurry (low Laplacian variance in the sharper parts of the picture, so misty scenes pass), near-duplicates of each other or of existing designs (perceptual hash), and, for free CC0 photos only, ones too close to the source photo.
- **Changing a painting:** a Change box on the review page (one per batch, plus one per listing) or `--revise <design number | candidate | batch> --change "..." --strength small|medium|big`.
  - Claude turns the change into a new scene, style and avoid list.
  - The painting is repainted from itself through the photo workflow. Strength sets the denoise and the outline guidance (`revise_strength` in config.toml).
  - Results are a new candidate batch, and the provenance records the change history.
  - "buildings" leaves the negative prompt when the scene has a hut or barn.
- **No text:** the negative prompt weights signature/text/watermark. After each painting, `pipeline/text_check.py` checks it:
  - It cuts the edges into 16 tiles and Claude says which tiles contain writing.
  - In those tiles, pen strokes are wiped with OpenCV inpainting, using a contrast-adaptive threshold.
  - The patches are repainted with img2img and a latent noise mask (denoise 0.5, then 0.75), then pasted back with a feathered edge.
  - If writing is still there after 2 attempts, the painting is rejected. `--clean BATCH` runs the same check on an existing batch.
- Themes spread output across scenes, so the shop does not fill with near-identical valleys.
- Every candidate gets a `provenance.json`: source type, photo file and licence (if any), prompt, model, seed and settings.
- Disclosure wording per source type (approved; in `config.toml [listing.disclosures]`):
  - Your own work refined by hand: "An AI-assisted digital artwork created from a landscape photograph, refined through several rounds of edits. Not hand-painted."
  - Generated from a photo, picked by you: "An AI-assisted digital artwork created from a landscape photograph and selected by the artist. Not hand-painted."
  - Generated from a written prompt, picked by you: "An AI-assisted digital artwork created from the artist's written description and selected by the artist. Not hand-painted."

## Build order (test each step on alpine valley before moving on)
0. **Done.** Plan and room prompts in `docs/`, Python 3.12, `.venv`, `requirements.txt`, `git init`, `.gitignore`, fonts (google/fonts GitHub, OFL), the painting in the inbox, `config.toml`.
1. **Done.** Upscale and model comparison. You picked high-fidelity-4x.
2. **Done.** Print files and DPI check. Later added: the finish step (`pipeline/finish.py`, `[finish]`), between upscaling and print files. Tested on 001: `finish-compare.jpg` reviewed. No area is crushed or blown, and the A4 print traces to `finished-4x.png`.
   - Levels at 0.5%/0.5%, measured on each pixel's darkest and brightest channel and applied to all channels. Measuring on brightness was tried first: on 001 it set 34–223 and clipped red in 8% of pixels, so the snow went cream. Per channel it sets 16–251.
   - Clarity: an unsharp mask, radius 40, now 0% (off). At 20% the brush ridges looked embossed and AI-made, and you preferred the plain version.
   - Sharpening: radius 1.2, threshold 3, now 0% (off) for the same reason. You chose levels and colour only, after comparing four options on 001.
   - Saturation up to ×1.05, gamut-safe: no pixel is pushed past 0 or 255. Pillow's plain colour boost doubled the clipped dark greens.
   - Print files and listing images use `finished-4x.png`. Each design gets `finish-compare.jpg`; `--no-finish` skips the step and `--refinish NNN` re-applies it.
3. **Done.** `frames.py` (the code-drawn frames), `rooms.py` (rooms.json, placement suggestion), and `mark_room.py` with live preview.
4. **Done.** Images 04–09 (no rooms needed), reviewed.
5. **Done.** Images 01–03, using the first rooms (living-sage-01, hallway-sage-01), reviewed.
6. **Done.** `process.py` end to end, the inbox move, `index.csv` and `status.py`. 001-alpine-valley processed.
7. **Done.** The `/process-design` command, `listing.md` and `check_listing.py`. 001-alpine-valley's listing passes.
8. **Done.** README: setup, the one command, model choice, how to add a room, status updates and backups.
9. **Done.** ComfyUI and RealVisXL V5.0 installed in `C:\ComfyUI`, `comfy.py`, `workflows/room_sdxl.json`, the room recipes and `generate_rooms.py`; furniture detection improved for generated rooms; `--accept` remembers what it accepted. You accepted living-sage-02 to 04.
10. **Done.** `pipeline/listing_text.py` (the rules, shared with `check_listing.py`, and the writer), `process.py` writes `listing.md` for every new design, `--text NNN`, `--no-text`; `/process-design` now reviews instead of writing.
11. **Done.** `review.py` and `pipeline/review_page.html`: both queues, live checking, Approve / Reject / Rewrite, Process inbox, the `rejected` status. Tested with a sample painting batch until the generator exists.
12. **Done.** `pipeline/etsy.py`, `etsy_setup.py`, `send_to_etsy.py`, Approve sending from the review page, Etsy's API-terms notice. Tested against a stand-in Etsy server, then for real: shop connected and 001-alpine-valley sent as a draft.
13. **Done.** `generate_paintings.py` (themes, photos, style sheet, quality filters, provenance), `sources/themes.toml`, SDXL 1.0 base + xinsir Canny ControlNet, approved disclosures. You chose the classic house style. Tested: style sheet, a theme batch and a photo batch; your first real Alps batch gave 002–008, all with 9 images, 3 print files and a passing listing with the written-description disclosure.
14. **Done.** Photos painted with OpenAI (`pipeline/openai_paint.py`, `[openai_paint]`), the cost log and budget, provenance, `--local`, `--limit`.
   - Tested offline with a stand-in API: orientation, cost maths, budget stop and provenance.
   - Then for real on the 011 photo. The results were good, and one became 012.
   - Cost: £0.224 a call of 4, mostly the input images. n is now 2 and the budget matches your $10 OpenAI limit.
15. **Done.** The listing template, from your example listing.
   - Intro, then SIZES, PRINT, FRAMES, DELIVERY, WHAT YOU RECEIVE and PLEASE NOTE.
   - Gift tags, the place-name rule and A4 unframed at £18.
   - `check_listing.py` and the review page enforce it.
   - 002 was rewritten and passes on the first try. 002–011 were then deleted from Etsy, and are marked rejected with that note; `check_listing.py` skips rejected designs.
16. **Done.** The listing video (`pipeline/video.py`, `[video]`, `--no-video`, `--media`).
   - Made for 001 and 012, and checked frame by frame on contact sheets.
   - A ghosted logo over the painting was replaced by a dip to cream.

21. **Done.** The listing video goes to Etsy with the photos.
   - **Upload:** `etsy.send_design` uploads `video-etsy.mp4` after the images: `uploadListingVideo`, `POST /v3/application/shops/{shop_id}/listings/{listing_id}/videos`, a multipart `video` file plus `name`, the `listings_w` scope already granted.
   - **Limits and settings:** Etsy allows one video a listing and 10 uploads a listing a day. Off with `[etsy] upload_video = false`.
   - **Progress:** the result is recorded as `video_id` in `etsy.json`. Running `send_to_etsy.py NNN` on an existing draft skips the sent images and inventory and uploads only the video.
   - **Review page:** the video plays as the last thumbnail on each listing card, marked "on Etsy" once sent. `/file/` now serves `.mp4`.
   - **Source:** the endpoint details come from Etsy's published OpenAPI spec (`etsy.com/openapi/generated/oas/3.0.0.json`, Dec 2026).
   - **Tested:** the videos are live on the 001, 012 and 013 drafts.
22. **Done.** `send_to_etsy.py --update NNN ...` brings existing listings up to date with their design folders.
   - **What it sends:** updateListing (PATCH) with title, description, tags, category, shipping profile, production partner and return policy. Etsy refuses `who_made`/`when_made` unless `is_supply` is sent with them. Then the 9 images re-uploaded with `overwrite` at ranks 1-9, and the inventory. The video is kept, and the listing state is never changed.
   - **Note:** Etsy keeps an overwritten image's id and creation date, so check a replacement by comparing pixels, not dates.
   - **Return policy:** `[etsy.shop] return_policy_id` was 0 because the shop's 14-day policy was made after `etsy_setup.py` ran, so 013 went up without one. It's now set in `config.toml`.
   - **Category:** Digital Prints is right. Etsy shows it as "Digital Prints (Physical)": physical prints of digital art. Downloads are a separate item type.
   - **Tested:** run on 001, 012 and 013. Read back from Etsy, the title, description and tags match `listing.md`, the return policy is set on all three, and photos 1-2 match the local files.
23. **Done.** Approved designs that never reached Etsy are sent when the review page starts.
   - **Why:** sends wait in the review page's in-memory queue. Closing the page after approving 014-018 sent 014 and 015 and silently dropped 016-018, which stayed `approved`.
   - **Resume:** `review.resume_unsent` queues every design whose status is still `approved` (when `send_on_approve` is on and Etsy is set up), at startup and from `POST /api/resume-sends`. `etsy.json` makes a half-sent design carry on instead of duplicating.
   - **Banner:** the Listings tab shows "N approved, waiting to send" while the queue runs, and "N approved but not sent" with a **Send now** button when nothing is running.
   - **Tested:** the resume logic with a stand-in index and queue (only `approved` rows are queued, and nothing when `send_on_approve` is off). The page JavaScript parses, and the banner renders in Chrome.
24. **Done.** Stock raised to 999, with `send_to_etsy.py --stock NNN ...`.
   - **Finding:** `quantity_on_property` is empty, so Etsy keeps one stock pool for the whole listing, not one per option. Read back from a live listing, the listing quantity was 10, so any 10 prints would have sold it out.
   - **Change:** `[etsy] quantity_per_option = 999` (Etsy's maximum), and createDraftListing now sends that number instead of multiplying it by 12. `etsy.set_stock` PUTs only the inventory (options, prices, stock).
   - **Tested:** run on all 13 listings (001, 012-023). Read back from Etsy, each has quantity 999, 12 options and the six prices £18-£79.
25. **Done.** `export_pins.py` gathers pins for posting from another device.
   - **Output:** `Downloads\summit-and-oil-pins-YYYY-MM-DD\` with `NNN-name-room.jpg` and `NNN-name-artwork.jpg` per design, a `PINS.md` (title, description, board, live Etsy link), and a `.zip` of the folder.
   - **Which designs:** listed or printshrimp designs not exported before (remembered in `designs/_pins-exported.json`), named designs, or `--all`. Drafts are skipped, because a pin must link to a live listing. A second run on the same day adds to that day's `PINS.md`; re-exporting a design replaces its section.
   - **Tested:** draft 015 was skipped. The 8 live designs gave 16 pins and 8 sections. A repeat run exported nothing new. Re-exporting 014 kept 8 sections, and the text has no place names.
   - `PINS.md` is grouped by Pinterest board (`# Board: ...`), so pins can be posted one board at a time.
26. **Done.** Themed prints and Etsy shop sections (`pipeline/themes.py`).
   - **Themes** live in `sources/themes.toml`: each place (The Alps, Lake District, Scottish Highlands, Dolomites, Eryri) has its Etsy `section`, Pinterest `board`, Etsy `tag`, the `places` its listings may name, and the Unsplash location words that count as that place (`unsplash_tags`, with `exclude_tags` for look-alikes such as New South Wales).
   - **Photos:** your own photos for a theme go in `photos\<theme id>\`; the folder records the place. `inspo-fetcher` with `--theme` reads each candidate's Unsplash location tag (one extra request) and downloads only photos tagged in that place; keepers go to the theme folder with the place in their `.json`. The painting step copies `theme` and `location` into the provenance.
   - **Listings:** a themed listing may name its place (the existing place-name rule reads the recorded location), leads the title with it, ends the intro with "Part of the Summit & Oil <place> collection." and carries the theme tag; `check_listing.py` enforces both. Every check now goes through `check_design`, so `send_to_etsy.py` also sees a design's location (before, it didn't).
   - **Sections:** each design gets `section.json`: its theme's section, or for an unthemed design one of `[sections] generic` in `config.toml` (Snowy Peaks, Sunset & Alpenglow, Alpine Valleys, Forests & Valleys), picked by Claude while processing. Approve and `--update` file the listing into it; `send_to_etsy.py --sections NNN ...` files existing listings and changes nothing else. A missing section gives a warning to create it in Shop Manager. The review page shows each listing's section with a dropdown to change it (a live listing moves straight away).
   - **Pinterest:** a themed design's `pinterest.md` uses the theme's board.
   - **Done on the shop:** the 17 live listings (places unknown) were filed into the four generic sections and read back from Etsy: Snowy Peaks 3, Sunset & Alpenglow 5, Alpine Valleys 3, Forests & Valleys 6.
   - **Tested (themes):** a real `"lake district" --theme lake-district --count 2` fetch kept Buttermere and a lakeside sunset (7 requests; one untagged photo and one tagged "Angle Tarn, Penrith" skipped, after which the Lake District tags were widened). A dry run on a copy of a design set as Lake District wrote a listing that passed the check with the place-led title, theme tag and collection line, chose the Lake District section and board. Claude's section choice for three unthemed designs matched the hand-picked ones.
20. **Done.** The decor check (`pipeline/decor_check.py`) and object erasing (`pipeline/room_fix.py`).
   - **Why:** 013's photo 02 showed a melted bowl, which the room model drew badly and the room view enlarged.
   - **Decor check:**
     - Claude reads each room rendered as photos 01 and 02/03 show it (the widest view anything uses: the video stops at 50% and pins are closer) and flags distorted objects, ignoring the print. A first run that also showed the whole room flagged 36 of 54 rooms, many for ceilings nobody sees, so the whole-room view was dropped.
     - Results are stored as `decor_checked` and `decor_issue` in `rooms.json`. Room choice (`room_choice.ranked`, `rooms.choose_rooms`) skips flagged rooms; a hand-picked `--rooms` override still works.
     - It runs after every accepted room (`[rooms] decor_check`) and on demand with `generate_rooms.py --decor-check`.
     - On the Rooms tab, flagged rooms show the problem under Needs changes, with **Mark OK** and **Check again**.
   - **Fixing** (`pipeline/room_fix.py`, the **Fix it** and **Fix all flagged** buttons, `generate_rooms.py --fix`):
     1. **Locate:** Claude reads the room with a labelled 10% grid and the print's spot marked, plus the decor issue and your comment. It returns a box around each bad object (grown by 12%) and what should be there instead, or says the problem can't be fixed by repainting.
     2. **Repaint:** each box is wiped (OpenCV), repainted with RealVisXL at denoise 0.8 through the `painting_inpaint` workflow (the negative prompt drops any word the replacement asks for), and pasted back with a soft edge.
     3. **Re-check:** the decor check runs on the result, with one retry on a new seed.
     4. **You choose:** the result waits in `assets/rooms/.fixes/` (gitignored) with before/after previews. **Use fix** keeps the old image as `originals/<id>-before-fix-<time>.png`, replaces the room, rebuilds its previews and clears the issue if the fix passed. **Discard** and **Try again** throw the fix away.
     - The first manual erase on `slate-living-03` is kept as `originals/slate-living-03-before-erase.png`.
   - **Tested:**
     - The check flagged the original `slate-living-03` (melted bowl) and `slate-office-01` (chair base, pot rim).
     - The bowl and urn were erased from `slate-living-03`; 013 was rebuilt in the same rooms.
     - One erase seed painted in a new bowl. Use seed 7, or try another and look.
19. **Done.** The review page split into TO REVIEW and ACCEPTED on every tab, with a new **Rooms** tab (`pipeline/room_review.py`).
   - **Rooms:** accept, decline, **Fix frame** (drag to move, corner to resize, A ratio kept, saved to `rooms.json` with the size check), a comment for Claude (`comment` field, Needs changes filter), and **Redo them** for designs using the room.
   - **Room review state:** stored as `reviewed` in `rooms.json`. Candidates accepted on the page use `generate_rooms.py --accept ... --reviewed`.
   - **Declining** anything sends it to the Windows Recycle Bin (`pipeline/trash.py`, `send2trash`). A declined listing loses its folder and its `index.csv` row (`IX.delete_row`).
   - **Clean-up:** the `rejected` status is retired, and 002–011 were recycled.
   - **Tested:**
     - On temp copies: `remove_room`, `set_placement`, `delete_row` and `recycle`.
     - Through the API: comment, accept and back, a frame move (preview rebuilt), and a bad token refused.
     - On a throwaway batch and design: candidate decline and accept, library decline, and listing decline.
     - In Chrome: the cards, drag-move, A-ratio resize and Cancel.
18. **Done.** A varied room library and room choice (`pipeline/room_choice.py`, `[room_choice]`).
   - **Recipes:** six colour moods in `room-prompts.toml` (sage, Nordic white, warm terracotta, slate navy, cabin timber, stone linen) across living rooms, bedrooms, hallways and studies; office rooms can be image 03.
   - **Portrait:** accepted rooms also get a portrait placement when one fits.
   - **Choice:**
     - Scored by colour distance plus 6 per use among the last 10 designs.
     - The shortlist takes the best room per mood (first tag).
     - Claude picks from 3 previews (`claude -p`, Read).
     - The choice is saved in `designs/NNN/rooms.json`, which the video, the pins and `--refinish` reuse. `--redo` re-chooses and remakes the pins.
   - **Library (2026-12-08):** 45 rooms from 15 recipes: 21 living rooms, 13 bedrooms, 7 studies and 4 hallways; 32 also fit portrait paintings. Each mood has 6–10 rooms.
   - **Recipe fixes:** cabin-living (a timber-board wall was read as panelling, so frames floated up near the ceiling), nordic-hallway (the model hung its own art) and hallway-sage (panelling up the whole wall) now ask for a plain, bare wall.
   - **Reviewing candidates:** reject any where plants or flowers would sit behind the frame, because the frame is drawn on top of the room.
17. **Done.** Pinterest pins, `pinterest.md` and the gallery wall (`pipeline/pinterest.py`, `[pinterest]`, `--no-pins`, `--gallery`, `--add-to-listings`).
   - The first gallery pin cut off the outer frames, so it became a square room view with the three prints in a row below.
   - `send_to_etsy` now logs "image N of <count>" instead of "of 9".

Rooms can still be made by hand with Gemini (free) or any image tool, using `docs/room-prompts.md`, and marked with `mark_room.py`.

## Verification
- Step 1: `compare.jpg` visually shows texture differences, and the upscale is 6144×4096.
- Step 2: a Pillow check confirms the exact pixel sizes, DPI=300 and an embedded sRGB profile. The DPI warning is tested with a small dummy image.
- Step 3: on a synthetic wall, the framed painting's opening is exactly the A ratio, the painting pixels inside match the resized source, the moulding is 12 mm at A2 scale, and `rooms.json` round-trips. On the first real room, the suggestion finds the furniture, sizes the frame as A2 for that furniture, and stays on plain wall; a synthetic hallway hangs it above the panelling line.
- Steps 4–5: I view each JPG. A pixel-diff check makes sure the unframed image's painting area matches the resized source (no recolouring). File sizes are under 5 MB and the shortest side is at least 2000 px.
- Step 6: drop the alpine valley into the inbox and run `python process.py`. The folder `001-alpine-valley` is complete, the inbox is empty and the CSV row is correct. A rerun with an empty inbox is a no-op.
- Step 7: run `/process-design`, then `check_listing.py`, which should pass: 13 tags, no "£", the approved disclosure and delivery wording, and no "Royal Mail".
- Step 9: `generate_rooms.py` generates a batch through ComfyUI; the placement finds the furniture within 2% on the existing rooms and on most candidates, rejects rooms with no furniture or a busy wall, and `--accept` adds upscaled, placed rooms to `rooms.json`.
- Step 10: `process.py` writes a `listing.md` that passes `check_listing.py` with no manual step.
- Step 11: on a scratch copy, Keep moves a painting and its provenance into the inbox, Finish batch deletes the rest, Approve is refused while the check fails and sets `approved` once it passes, Reject records the reason, and requests without the token or with paths outside the folders are refused.
- Step 12: Approve creates an Etsy draft with all 9 images in order, correct tags, variations and prices; the ID lands in `index.csv`.
- Step 13: a batch from one photo and one theme produces candidates with provenance, duplicates are filtered out, and the listing uses the matching disclosure.
- Step 18:
  - 012 kept a sage room, Claude's reason being that the sage wall flatters its greens and red roof.
  - 001's golden light went in a Nordic room ("the cool pale-blue wall sets off the painting's warm golden light").
  - The variety rule gave the two designs different bedrooms.
  - Without one-per-mood, the shortlist was three sage rooms and the Nordic rooms were never compared.
- Step 17:
  - Pins for 001 and 012 are 1000×1500, and I viewed them.
  - Both `pinterest.md` files pass: titles of 95 and 87 characters, descriptions of 384 and 446.
  - The checker catches a long title or description, a wrong board, "£", "hand-painted" and "Swiss Alps".
  - A test gallery (001, 012 and rejected 007) rendered correctly, and `--gallery` refuses 007.
  - The slot rule adds the gallery at 9 → 10 and 18 → 19, and refuses at 19.
- Step 16: for 001, the file reads back as h264 High, 1080×1080, 30 fps, 11.00 s, 330 frames, no audio, 3.8 MB.
  - A decoded frame matches the rendered one: about 3 levels mean difference from compression, and a uniform 2-level darkening with no hue shift.
  - `--redo` keeps the video, and `--redo --no-video` leaves it out.
- Step 15: 001 passes. In tests, a description with swapped headings, a missing intro, or "Swiss Alps" without a location fails. "Swiss Alps" passes when the location is recorded, and "Dolomites" still fails with an Alps location. `process.py --text 002` passes on the first try.
- Step 14: painting `photos/done/mountain-valley.png` (the photo behind 011) checks the following.
  - 4 candidates at 1536×1024 keep the photo's composition, and you compare them with 011.
  - A row appears in `openai.csv`.
  - A budget of £0.01 stops the run before any call.
  - Provenance has the photo, ownership, model and date.
  - `--local` still runs ComfyUI.
  - The report gives the actual cost per image and the projected month for 60 photos × 4.
27. **Done.** Landscape AND portrait in one listing, for new designs (`pipeline/orientations.py`).
   - **How the second version is made:** the painting's centre square (1024 px, its native pixels) is kept, and OpenAI (`images.edit` with a mask, the painting model, medium quality) paints new sky and foreground above and below it for a portrait version, or new sides for a landscape one. The kept square is pasted back over the result with a 40 px soft edge, so the part of the painting seen in both versions is identical. One call per design, about £0.045, checked against `monthly_budget_gbp` and logged in `designs/_costs/openai.csv`. A failure (budget, OpenAI) leaves the design in one orientation with a note.
   - **Files:** `source/other/` holds `original.png`, `upscaled-4x.png`, `finished-4x.png` and its own `finish-compare.jpg`. Print files become `A4-landscape.jpg`, `A4-portrait.jpg` ... (both at 300 DPI). `index.csv` records the orientation as e.g. `landscape+portrait`.
   - **Etsy:** the Size option becomes "A4 Landscape - 29.7 x 21 cm", "A4 Portrait - 21 x 29.7 cm" ... (6) x 4 frames = 24 options at the same prices. Etsy allows only two option types, so orientation lives inside Size. Existing listings keep their 12 options. PrintShrimp can't print both orientations from one listing (one SKU, one file per size), so these listings are being split into a landscape listing and a separate portrait one.
   - **Photos:** 10 `10-landscape-or-portrait.jpg` (both framed side by side at the same scale), 11 `11-portrait-room.jpg` (the other version in the hero's or photo 03's room if it has a spot for it, pulled back so the room shows). 11 photos in all; the gallery-wall photo now goes after a design's own photos.
   - **Text:** SIZES reads "Available in three sizes, in landscape or portrait, each unframed or framed:" (`[orientations] sizes_line`), and `check_listing.py` requires it for these designs.
   - **Room views:** a tall frame is never cut off at the top any more (`room_shot`).
   - **Switches:** `[orientations] both = true`; `process.py --single` makes one orientation only.
   - **Tested** on a scratch copy of 025 (nothing on Etsy or in `designs/` changed): the portrait version showed no seam at full size; six print files at 300 DPI; photos 10 and 11 checked by eye; the 24-option inventory, labels and SKUs built; a Claude-written listing passed with the new sizes line; the 17 live listings still pass and still get 12 options.
28. **In progress.** PrintShrimp matching: one SKU per listing, and one orientation per listing.
   - **Why:** PrintShrimp matches an Etsy order to a product by SKU, one SKU per design, and reads the size and frame from the order. A product holds one print file per size, so it can't hold both a landscape and a portrait A3.
   - **Done: SKUs.** Every option on a listing carries the design's one SKU, `SO-NNN` (`etsy.design_sku`; a design's `sku.txt` overrides it, e.g. `SO-045-P` for a split-off portrait listing), with `sku_on_property` empty. Set on all 38 live listings with `send_to_etsy.py --stock` and read back from Etsy: one SKU each, prices, stock and option counts unchanged.
   - **Done: `export_printshrimp.py`.** One folder per product in `Downloads\summit-and-oil-printshrimp-YYYY-MM-DD\` (`SO-001\A4.jpg`, `A3.jpg`, `A2.jpg`) and a `PRODUCTS.md` checklist (SKU, product name, Etsy link). `--uploaded NNN` sets status `printshrimp` so a design isn't exported again; `--list` shows what's left. Designs still offering both orientations in one listing are skipped. Tested: 17 folders (001, 012-027) with 300 DPI files; a second run on the same day merges into the checklist; `--uploaded` then `--list` and a re-run behaved, and the index was restored afterwards.
   - **Done: `process.py --split NNN` (`pipeline/split.py`).** The second orientation moves into a new design `NNN-<name>-<orientation>` (source, print files as `A4.jpg` ..., `finish-compare.jpg`, provenance, section), with `sku.txt` (`SO-045-P`) and `twin.json` linking the two; the main design's print files become `A4.jpg` ..., its sizes line loses "in landscape or portrait", and its photos are rebuilt as 9 in the same rooms. The new design gets photos (rooms chosen for its shape), a video and Claude-written text whose title says "Vertical" or "Portrait" (`listing_text.twin_rule`), and no pins (`export_pins.py` skips it). A split that stops part-way is finished by running it again. `update_design` now deletes Etsy photos ranked above the new count.
   - **Fixed along the way:** the video crashed on a portrait painting when a halved image had an odd size (the zoom box went half a pixel outside it); the box is now clamped. The Austrian Alps theme no longer lists Tyrol as a place every Austrian listing may name (049's first text tagged a Dachstein painting "tirol print"); 045-047 and 049's recorded locations were corrected.
   - **Tested on 045:** 045 is live with 9 photos, 12 options, SKU SO-045 and no "portrait" wording; 049 is a draft with 9 portrait photos, 12 options and SKU SO-045-P, in the Austrian Alps section; both pass `check_listing.py`.
   - **Done: all 21 split.** 028-048 are live landscape-only listings (9 photos, 12 options, SKU SO-0NN); 049-069 are their portrait listings, sent as drafts (9 photos, 12 options, SKU SO-0NN-P, same section). All 42 read back from Etsy with no problems. Seven portrait listings were redone after checking every photo: the hallways `nordic-hallway-02`/`-03` and `stone-hallway-01`/`-02` put their flowers or olive branch against a tall frame, and `living-sage-05` (now flagged) has a smudged plant. `--redo` no longer makes pins for a split-off design.
   - **Next:** split new designs automatically when they're approved.
