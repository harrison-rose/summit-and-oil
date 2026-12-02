# Summit & Oil

The design pipeline for the Summit & Oil Etsy print shop. Drop a finished painting into `inbox\`, run one command, and get:

- a 4x upscale of the painting,
- PrintShrimp print files at A4, A3 and A2 (300 DPI, sRGB),
- 9 Etsy listing images (2800×2100) that show the painting exactly as it will print,
- a row in `designs\index.csv` to track it,
- a `listing.md` (title, 13 tags, description) written by Claude and checked against the shop's rules.

The full design, and what comes next, is in [`docs/PLAN.md`](docs/PLAN.md).

All commands below are for PowerShell, run from the project folder (`C:\Dev\summit-and-oil`).

---

## Setup (once per PC)

1. **Python 3.12:**
   ```
   winget install Python.Python.3.12
   ```
2. **Upscayl** (the desktop app, which includes the command-line upscaler): install it from upscayl.org. The pipeline expects it at `C:\Program Files\Upscayl\`; if yours is elsewhere, change `[upscayl] bin` and `models_dir` in `config.toml`.
3. **The project's Python environment:**
   ```
   py -3.12 -m venv .venv
   ```
   ```
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
4. **ComfyUI and the room model** (for generating rooms; about 9 GB):
   - Download the portable NVIDIA build from https://github.com/Comfy-Org/ComfyUI/releases/latest/download/ComfyUI_windows_portable_nvidia.7z and unpack it with 7-Zip into `C:\ComfyUI\`.
   - Download `RealVisXL_V5.0_fp16.safetensors` from https://huggingface.co/SG161222/RealVisXL_V5.0 into `C:\ComfyUI\ComfyUI_windows_portable\ComfyUI\models\checkpoints\`.

   You never need to start ComfyUI yourself: `generate_rooms.py` starts and stops it. If you install it somewhere else, change `config.toml [comfyui] dir`.
5. **Restore your backups** of `designs\` and `assets\rooms\` (see [Backups](#backups)). Room images are not in git; only their positions and tags (`assets\rooms\rooms.json`) are.

---

## Everyday use: one painting to a listing

1. Save the finished painting into `inbox\`. The filename becomes the design name: `alpine-valley.png` → `001-alpine-valley`. PNG, JPG, WEBP and JFIF all work.
2. Process it:
   ```
   .venv\Scripts\python process.py
   ```
   This builds everything, including `listing.md`. Claude looks at the painting and its room images, writes the text, and fixes anything that breaks the shop's rules. This runs `claude -p` on your Claude subscription, so Claude Code must be installed and logged in. Claude also says if a room's colours clash with the painting. Clashes and any listing problems are shown, and saved in the design's notes.

   To also get a second look at the rooms and text inside Claude Code, type `/process-design` instead.
3. Review it on the review page:
   ```
   .venv\Scripts\python review.py
   ```
   Your browser opens on the **Listings** tab, with each new design's 9 images (click one to enlarge) and its title, tags and description. Edit the text in the page if you like; it's checked as you type. Then:
   - **Approve** marks the design approved. It is refused while anything breaks the rules.
   - **Save text** keeps your edits without approving.
   - **Rewrite with Claude** writes the text again (about 15 seconds).
   - **Reject** sets the design aside, with an optional reason saved in its notes. The files are kept.

   Leave the PowerShell window open while you use the page; press Ctrl+C in it when you're done. The page only works on this PC. If you add a painting to `inbox\` while the page is open, a **Process inbox** button appears at the top.
4. Create the Etsy listing: upload the 9 images in order, and copy the title, tags and description from `listing.md`. (Step 12 will make Approve do this for you, as an Etsy draft.)
5. Record it:
   ```
   .venv\Scripts\python status.py 001 listed --url https://www.etsy.com/listing/...
   ```

Each painting takes about 30 seconds. A painting that fails stays in `inbox\` and the error is shown; nothing half-built is left behind. Running `process.py` with an empty inbox does nothing.

### What each design folder holds

```
designs\001-alpine-valley\
  source\          original.png, upscaled-4x.png (and provenance.json if it came with one)
  print-files\     A4.jpg, A3.jpg, A2.jpg  -> upload these to PrintShrimp
  listing-images\  01-hero ... 09-info-card  -> upload these to Etsy, in order
  listing.md       title, tags, description
```

The 9 listing images: 01 close hero (the thumbnail), 02 room view, 03 second room, 04 texture close-up, 05 frame corner, 06 frame options, 07 size guide, 08 unframed, 09 info card.

### Low resolution warnings

If a painting is too small for a size, `process.py` warns, for example `A2: only 97 effective DPI`. Below 200 DPI the print may look soft. Use a larger source or don't offer that size. The warning is saved in the design's notes in `index.csv`.

### Useful extras

| Command | What it does |
|---|---|
| `.venv\Scripts\python status.py` | List every design and its status |
| `.venv\Scripts\python status.py 001 printshrimp` | Set a status: `processed`, `approved`, `rejected`, `draft`, `listed`, `printshrimp` |
| `.venv\Scripts\python status.py 001 --note "reshoot rooms"` | Replace a design's notes |
| `.venv\Scripts\python process.py --redo 001` | Rebuild design 001's listing images, e.g. after adding rooms |
| `.venv\Scripts\python process.py --redo 001 --rooms living-sage-01,hallway-sage-01` | ... choosing the rooms for 01–02 and 03 yourself |
| `.venv\Scripts\python process.py --redo 001 --closeup 1200,800` | ... choosing where the texture close-up (04) is taken from |
| `.venv\Scripts\python process.py --text 001` | Rewrite design 001's `listing.md` with Claude (the old one is kept as `listing.prev.md`) |
| `.venv\Scripts\python process.py --no-text` | Process the inbox without writing listing text |
| `.venv\Scripts\python check_listing.py 001` | Check one listing |

---

## Rooms

Images 01–03 show the painting framed in real-looking rooms. Rooms are photos of an **empty wall** above furniture; the pipeline draws the frame itself (black, white or oak pine, 12 mm moulding, the exact A-paper shape, true to size).

For each painting the pipeline picks the living room (01–02) and the bedroom or hallway (03) whose colours best match the painting. If there is no bedroom or hallway yet, image 03 is skipped and you get a note.

### Generating rooms (the usual way)

Rooms are made on this PC from recipes in `assets\rooms\room-prompts.toml` (a prompt, the room type and the mood tags). List them with:
```
.venv\Scripts\python generate_rooms.py --list
```
1. Generate a batch. Each room takes about 30 seconds, plus a minute to start ComfyUI:
   ```
   .venv\Scripts\python generate_rooms.py living-sage --count 6
   ```
2. Open the batch's `sheet.jpg`. The command prints where it is, e.g. `assets\rooms\candidates\living-sage-20261202-0015\sheet.jpg`. Each room shows a painting already framed where it would hang. Rooms marked REJECTED had no furniture to measure from, or no plain wall.
3. Accept the numbers you like, using the batch name and numbers from the sheet:
   ```
   .venv\Scripts\python generate_rooms.py --accept living-sage-20261202-0015 2,5
   ```
   Each one is upscaled and placed, then added to `rooms.json` (as `living-sage-02`, `living-sage-03` and so on) with the recipe's type and tags. If a frame sits off-centre, run `mark_room.py` on that room (see below) to adjust it.

For a new colour mood, copy a `[[recipe]]` block in `room-prompts.toml`, give it a new `id`, and change the prompt and tags. Keep the furniture low and its top uncluttered, because tall decor hides the furniture top that the frame size is measured from. You can delete old batches in `assets\rooms\candidates\` at any time.

### Adding a room by hand

1. Make the room image in any tool. For example, in Google Gemini (free), open `docs\room-prompts.md`, copy one prompt (only the text in the grey box) into a **new** Gemini chat, and download the image. Don't attach a painting.
2. Save it into `assets\rooms\` with a name that starts with the room type, e.g. `bedroom-olive-01.jfif`. The type in the name (`living`, `bedroom`, `hallway`, `office`) sets the assumed furniture width, and so the frame size.
3. Mark it:
   ```
   .venv\Scripts\python tools\mark_room.py assets\rooms\bedroom-olive-01.jfif
   ```
   Small downloads are upscaled automatically (the original is kept in `assets\rooms\originals\`, and the room becomes a `.png`). A window opens with the frame already placed: centred over the furniture, a true A2 size, on plain wall.
   - **Enter** = yes, save it.
   - **Esc** = no, quit without saving.
   - Or adjust first: drag a new box, arrow keys to nudge, `+`/`-` to resize, `a` to go back to the suggestion, `o` to add a portrait position, `f` to preview another frame colour.
4. Answer the two questions in the terminal: the room type (press Enter to accept the guess) and mood tags, a few words for the room's colours and feel, e.g. `sage-oak-warm, alpine, green-gold`.
5. To use the new room for designs you have already processed, run `process.py --redo NNN`.

To adjust a room later, run `mark_room.py` on its `.png` again: your saved position is loaded. A red warning means the frame looks the wrong size next to the furniture (customers judge the print size from these photos); press `a` for the suggested size.

---

## Settings (`config.toml`)

| Section | What it controls |
|---|---|
| `[upscayl]` | Upscayl's location and the painting upscale model (`high-fidelity-4x`) |
| `[print]` | Print sizes, 300 DPI, JPG quality, the 200 DPI warning level |
| `[listing_images]` | Listing image size and how much of 01 and 02 the frame fills |
| `[frames]` | Frame colours, 12 mm moulding, 22 mm depth, mount (0 = none) |
| `[rooms]` | Frame size shown in rooms (A2), the room upscale model, typical furniture widths |
| `[comfyui]` | Where ComfyUI is installed, the room model and its generation settings |
| `[listing]` | Listing rules: title and tag limits, required wording, banned words, the approved AI disclosure |
| `[listing_text]` | Writing listing text with Claude: on or off, the model (`sonnet`), how many tries to pass the check |
| `[prices_gbp]` | Your prices. Not used in descriptions; kept for the future Etsy step |
| `[brand]` | Colours and fonts |

### Choosing the upscale model again

Put a painting in `inbox\`, then:
```
.venv\Scripts\python process.py --compare-models
```
Open `designs\_model-compare\<name>\compare.jpg`, which shows 100% crops from each model, and save your choice:
```
.venv\Scripts\python process.py --set-model high-fidelity-4x
```
Room photos use a separate model (`[rooms] upscale_model = "ultrasharp-4x"`), because high-fidelity invents a cracked texture on plain walls.

---

## Backups

These folders are **not** in git, because they are large. Back them up yourself, for example to OneDrive:

- `designs\`: every design, its print files, listing images and `listing.md`, and `index.csv`
- `assets\rooms\`: the room images (`rooms.json` and `room-prompts.toml` are in git, but the images are not)
- `sources\photos\`: source photos for the painting generator (when that is built)

This copies them into OneDrive, adding new and changed files and never deleting anything there:
```
robocopy designs "$env:OneDrive\Summit and Oil backup\designs" /E
```
```
robocopy assets\rooms "$env:OneDrive\Summit and Oil backup\rooms" /E
```

---

## Coming next

Planned in [`docs/PLAN.md`](docs/PLAN.md), steps 12–13:

- **12.** Sending approved listings to Etsy as drafts.
- **13.** The painting generator: from your photos, free photos and theme prompts, with you picking the keepers.
