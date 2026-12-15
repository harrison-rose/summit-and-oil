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

   - For paintings (about 9.4 GB more):
     - Download `sd_xl_base_1.0.safetensors` from https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0 into the same `checkpoints\` folder.
     - Download `diffusion_pytorch_model.safetensors` from https://huggingface.co/xinsir/controlnet-canny-sdxl-1.0, save it as `xinsir-controlnet-canny-sdxl-1.0.safetensors` in `...\ComfyUI\models\controlnet\`.

   You never need to start ComfyUI yourself: `generate_rooms.py` and `generate_paintings.py` start and stop it. If you install it somewhere else, change `config.toml [comfyui] dir`.
5. **OpenAI API key** (for painting your photos; paid per image, see below):
   - Create a key at https://platform.openai.com/api-keys and add some credit to the account.
   - Press Start, type "environment" and open **Edit environment variables for your account**.
   - Under "User variables", click **New...**: name `OPENAI_API_KEY`, value your key. Click OK, then OK.
   - Close and reopen PowerShell (and the review page) so they see it.

   Don't type the key into a PowerShell command (it would be saved in PowerShell's history), and never put it in `config.toml` or any file in the project.
6. **Restore your backups** of `designs\` and `assets\rooms\` (see [Backups](#backups)). Room images are not in git; only their positions and tags (`assets\rooms\rooms.json`) are.

---

## Making paintings

Your photos are painted by OpenAI's image API (paid, a few pence an image). Theme paintings and changes to a painting are made on this PC with ComfyUI and SDXL, for free. Either way, you pick the keepers.

### From your photos (the usual way)

Your photos are the reference. Each one is repainted as an oil painting in the style of 001, keeping the photo's exact composition and landmarks. OpenAI's `gpt-image-2.6-sunburst` model does the painting; OpenAI recommends it where editing precision matters most. It gets two images: your photo, and 001's painting (`assets\style\alpine-valley-reference.png`) as the style reference. The prompt asks it to:
- paint with impasto in the foreground, a softer, hazier distance and a calm sky;
- use warm late-afternoon light, crisp edges, deep darks and bright highlights;
- remove pylons, roads, cars, people and signs;
- add no text, signature, frame or border, and no yellow cast.

The prompt is `prompt` in `config.toml [openai_paint]`, and you can edit it.

1. Drop your photos into the `photos\` folder. Use photos you took yourself. Landscape and portrait photos both work: the painting is 1536×1024 or 1024×1536 to match.
2. On the review page, click **Paint photos** (top right), or run:
   ```
   .venv\Scripts\python generate_paintings.py --photos
   ```
   - Each photo gets 2 versions (`n`), made in one call, in about 1–2 minutes. Each photo has its own batch, named after it.
   - `--limit 3` paints only the first 3 photos, and `--count 2` makes 2 versions instead of 4.
   - Painted photos move to `photos\done\`, so they aren't painted again.
   - Claude checks each version's edges for writing, and versions with writing go to the batch's `rejected\` folder.
   - A version that looks like an existing design (for example, a photo you've painted before) is kept with a note.
3. On the **Paintings** tab, **Keep** the best version of each photo and **Decline** the rest (or **Decline the rest** for the whole batch).
4. Click **Process inbox**. The listings use the disclosure for paintings made from a photograph.

**Cost and budget.**
- Every call is priced from the tokens OpenAI reports, at the rates in `config.toml [openai_paint]`, converted to pounds with VAT added (`usd_to_gbp`, `vat_multiplier`).
- Each call is logged in `designs\_costs\openai.csv`, with the month's running total.
- Before each photo, the cost is estimated from your past calls, and the run stops if it would take the month over `monthly_budget_gbp`.
  - The estimate is the average input cost per call plus n × the average output cost per image, because the photo and reference are paid once per call.
  - The budget is £9.48, which is your $10 OpenAI monthly limit with VAT added, so the pipeline stops before OpenAI refuses calls.
- `quality` (medium) and `n` (2) are the main things that change the cost.
  - Measured in December 2026: about £0.16 a photo at n=2 (£0.08 an image), £0.13 at n=1 and £0.22 at n=4.
  - 60 photos a month at n=2 is about £9.59 ($10.11), just over the $10 limit.

**Provenance.** Each version's `.json` records:
- the original photo file and whether it's yours or licensed;
- the model, quality, size and date;
- the prompt and the cost.

It travels with the painting into `source\provenance.json`. If you add `"location": "..."` to a photo's `.json` before painting it, the listing may name that place.

**On this PC instead:** `--local` paints photos with ComfyUI as before (free, but the result drifts from the photo):
```
.venv\Scripts\python generate_paintings.py --photos --local
```
Claude describes each photo once (season, light, colours) for the prompt. The description is saved in the photo's `.json`.

Free or licensed photos from other photographers go in `sources\photos\cc0\` instead, each with a `.json` giving the `url`, `author` and `licence`; photos without one are skipped.

### From a theme (no photo)

Written scenes in `sources\themes.toml` (Alps, Lake District, Highlands, Dolomites, Eryri), painted in the house style:
```
.venv\Scripts\python generate_paintings.py --theme alps --count 12
```

Both ways, blurry results and near-duplicates are dropped automatically, into the batch's `rejected\` folder.

**No text on paintings.** Image models often add a fake painter's signature, even when told not to. After each painting, Claude checks its edges for any writing: signatures, initials, letters or dates. Each patch with writing is wiped, lightly repainted and blended back in, and the rest of the painting isn't touched. If writing is still there after two tries, the painting is dropped. This adds about 4 seconds per painting, plus about 40 seconds per repair. To clean a batch made before this existed:
```
.venv\Scripts\python generate_paintings.py --clean photos-20261203-154540
```
The settings are `text_check`, `text_attempts` and `text_repaint_denoise` in `config.toml [paintings]`.
2. Open the review page and go to the **Paintings** tab:
   ```
   .venv\Scripts\python review.py
   ```
   Click a painting to see it large. **Keep** the good ones; they move into `inbox\` with their record of how they were made, and show under ACCEPTED. **Decline** sends one to the Recycle Bin, and **Decline the rest** does that for the whole batch.
3. Press **Process inbox** at the top of the page, and the kept paintings become listings (below). Each listing uses the AI disclosure for how its painting was made.

### Changing a painting

Not quite right? Describe a change in plain words in the **Change** box on the Paintings tab, for example "warmer evening light, less snow" or a full brief with bullet points. Then press **Change this** on one painting, or **Change all** for the whole batch. Listings have their own box (**Change painting**).

Claude turns your words into a new prompt (scene, style and things to avoid), and new versions of the painting appear on the Paintings tab as a new batch. Each takes about 45 seconds; 3 versions of one painting, or 2 of each in a batch. Pick how much to change:

- **Small:** light and colour touch-ups; the painting stays almost the same.
- **Medium:** change things in it (replace a hut, swap trees) and keep the composition.
- **Big:** restyle it (palette knife, simpler shapes, a new sky); the composition moves a little.

You can change a changed version again: for example a big restyle, then a small "lighten the forest". Keeping a changed version of a listing makes a new design, so decline the old one.

From PowerShell:
```
.venv\Scripts\python generate_paintings.py --revise 007 --change "warmer evening light" --strength small
```

Other options: `--count 6` for more versions, `--portrait` for tall theme paintings, `--style romantic` to try another style for one batch, and `--list` to see the themes, styles and photos. To add a theme, copy a `[[theme]]` block in `sources\themes.toml`.

**The house style** is set in `config.toml [paintings] house_style`. To compare the styles again, paint the same two scenes in every style, then save your choice:
```
.venv\Scripts\python generate_paintings.py --style-sheet
```
```
.venv\Scripts\python generate_paintings.py --set-style classic
```

---

## Everyday use: one painting to a listing

1. Save the finished painting into `inbox\`, or keep one on the review page's Paintings tab. The filename becomes the design name: `alpine-valley.png` → `001-alpine-valley`. PNG, JPG, WEBP and JFIF all work.
2. Process it:
   ```
   .venv\Scripts\python process.py
   ```
   This builds everything, including `listing.md`. Claude looks at the painting and its room images, writes the text, and fixes anything that breaks the shop's rules. This runs `claude -p` on your Claude subscription, so Claude Code must be installed and logged in. Claude also says if a room's colours clash with the painting. Clashes and any listing problems are shown, and saved in the design's notes.

   To also get a second look at the rooms and text inside Claude Code, type `/process-design` instead.

   **The listing text.**
   - The title is keyword-led, up to 140 characters.
   - There are 13 tags, including gift searches where they fit (nature lover gift, hiking gift, housewarming gift, mountain lover gift).
   - The description starts with Claude's intro paragraph: what the painting shows, how it's painted, and which rooms it suits.
   - After the intro comes your fixed wording, word for word, from `config.toml [listing] template`: **SIZES**, **PRINT**, **FRAMES**, **DELIVERY**, **WHAT YOU RECEIVE** and **PLEASE NOTE**.
   - PLEASE NOTE holds the design's AI disclosure and "Colours may vary slightly between screens." To change the wording for every future listing, edit the template.
   - No real place names (Alps, Swiss, Lake District and others, listed in `place_names`) appear in the title, tags or description. The exception is a design whose `source\provenance.json` records a `location`, which happens when you added one to the photo's `.json`.
   - `check_listing.py` and the review page refuse a listing that breaks any of this.
3. Review it on the review page:
   ```
   .venv\Scripts\python review.py
   ```
   Your browser opens on the **Listings** tab. Every tab has a **TO REVIEW** section at the top and a folded **ACCEPTED** section below it, which you open by clicking its heading. The tabs are **Rooms**, **Paintings** and **Listings**, and the number on each is how many items are waiting.

   Under TO REVIEW, each new design shows its 9 images (click one to enlarge) and its title, tags and description. Edit the text in the page if you like; it's checked as you type. Then:
   - **Approve** marks the design approved and, once Etsy is connected (see [Etsy](#etsy)), sends it to Etsy as a draft: the title, tags and description, the 9 images in order, the listing video, and the 12 size and frame options with your prices. Progress shows at the bottom of the page, and the design's card then links to the draft. Approve is refused while anything breaks the rules.
   - Approving several in a row queues the sends, which go to Etsy one at a time. Keep the review page open until they're all sent: a banner at the top of Listings says how many are waiting. If the page is closed first, nothing is lost. Approved designs that didn't reach Etsy are sent automatically the next time the review page starts, or straight away with the banner's **Send now** button. A half-sent design carries on from where it stopped instead of becoming a second listing.
   - **Save text** keeps your edits without approving.
   - **Rewrite with Claude** writes the text again (about 15 seconds).
   - **Decline** deletes the design:
     - Its folder goes to the Windows Recycle Bin, so you can restore it from there if you mis-click.
     - It leaves `index.csv`, and its number is never reused.
     - If the design is already on Etsy, the page reminds you to delete that listing in Shop Manager as well. Declining here doesn't touch Etsy.

   Approved designs and Etsy drafts move to ACCEPTED. There you can still edit their text, move an approved one **Back to review**, or Decline it.

   Leave the PowerShell window open while you use the page; press Ctrl+C in it when you're done. The page only works on this PC. If you add a painting to `inbox\` while the page is open, a **Process inbox** button appears at the top.
4. Open the draft on Etsy (Shop Manager > Listings > Drafts, or the link on the review page), check it, and press **Publish**. Then record it as live:
   ```
   .venv\Scripts\python status.py 001 listed --url https://www.etsy.com/listing/...
   ```
   If Etsy isn't connected yet, Approve only approves; create the listing by hand from the 9 images and `listing.md`.

Each painting takes about 30 seconds. A painting that fails stays in `inbox\` and the error is shown; nothing half-built is left behind. Running `process.py` with an empty inbox does nothing.

### What each design folder holds

```
designs\001-alpine-valley\
  source\          original.png, upscaled-4x.png, finished-4x.png (and provenance.json if it came with one)
  print-files\     A4.jpg, A3.jpg, A2.jpg  -> upload these to PrintShrimp
  listing-images\  01-hero ... 09-info-card  -> upload these to Etsy, in order
  finish-compare.jpg  before/after the finish step
  listing.md       title, tags, description
```

### The finish step

After upscaling, each painting gets a finish before the print files and listing images are made from it. Both use the finished version.

1. **Levels:** the black and white points are set so only about 0.5% of pixels clip at each end, which removes grey haze. They are measured on each pixel's darkest and brightest colour channel, not its overall brightness. Measuring on brightness clipped the red in about 8% of 001's pixels and turned sunlit snow flat cream. The points are applied equally to all colours, so the hues don't shift.
2. **Clarity:** a wide unsharp mask for midtone punch. **Off** (`clarity_amount = 0`): it made the brush ridges look embossed and AI-made. 10% is the most worth trying.
3. **Sharpening:** a fine unsharp mask with a threshold. **Off** (`sharpen_amount = 0`) for the same reason.
4. **Saturation:** up to 5% more colour, for matte paper, held back on any pixel where a colour channel would clip.

Check `finish-compare.jpg` in each design folder: the whole painting before and after, plus a 1:1 detail. The settings are in `config.toml [finish]`. To try different settings on a design that's already processed, change them and run:
```
.venv\Scripts\python process.py --refinish 009
```
This redoes the finish, the print files and the listing images. For a design already on Etsy, upload the new photos in Shop Manager yourself. To process without the finish, add `--no-finish`; to turn it off for good, set `enabled = false`.

The 9 listing images: 01 close hero (the thumbnail), 02 room view, 03 second room, 04 texture close-up, 05 frame corner, 06 frame options, 07 size guide, 08 unframed, 09 info card.

**The listing video** (`listing-images\video-etsy.mp4`) is 11 seconds long, 1080×1080 and silent, and about 4 MB. Etsy allows 20 MB. It's made from the painting, room and frames you already have, with no AI:
1. **0–3 s:** a slow push out from a 1:1 close-up of the brushwork to the whole painting.
2. **3–7 s:** the room fades in around the painting, and the camera pulls back into the room from image 01.
3. **7–10 s:** crossfades between the black, white and oak frames.
4. **10–11 s:** the Summit & Oil logo on cream.

The painting is only ever scaled, never stretched or recoloured. A video takes about 13 seconds.

On the review page, the video plays as the last tile beside a listing's photos: hover to play it, or click for sound and controls. **Approve** sends it to Etsy with the photos, as the listing's video. The tile then says "on Etsy".
- Etsy allows one video a listing, 5–15 seconds long, and 10 uploads a listing a day.
- To add the video to a draft that's already on Etsy, run `.venv\Scripts\python send_to_etsy.py 001`. It skips everything already sent and uploads only the video.
- To stop sending videos, set `[etsy] upload_video = false` in `config.toml`.

To skip making the video, add `--no-video`. To remake it for existing designs, for example after changing rooms or the finish:
```
.venv\Scripts\python process.py --media 001,012
```
The timings are in `config.toml [video]`. ffmpeg comes with the `imageio-ffmpeg` package, so there's nothing to install separately.

### Pinterest

Every new design also gets a `pinterest\` folder:
- `pin-room.jpg` (1000×1500): the framed print in the same room as image 01, with the furniture below and a small logo.
- `pin-artwork.jpg` (1000×1500): the whole painting on cream, a 1:1 close-up of its brushwork, and the logo.
- `pinterest.md`: written by Claude from the listing and checked.
  - A keyword-rich title of up to 100 characters.
  - A description of up to 500 characters, covering the scene, the rooms it suits, gift ideas, and the sizes and frames.
  - One suggested board from `[pinterest] boards`: Mountain Wall Art, Alpine Art Prints, Cabin Decor, Landscape Oil Painting Prints, Living Room Wall Art or Nature Lover Gifts.
  - No prices, no "hand-painted", and no real place names unless the photo's location is recorded.

Paste the title and description into Pinterest when you pin, and link the pin to the live Etsy listing.

To post from another device (a laptop or your phone), gather the pins in one place:
```
.venv\Scripts\python export_pins.py
```
It copies both pins of every listed design not exported before into `Downloads\summit-and-oil-pins-YYYY-MM-DD\` and makes a `.zip` of that folder. It also writes a `PINS.md` with each design's pin title, description, board and the live Etsy link for both pins. Drafts are skipped, because a pin must link to a page buyers can open. Exported designs are remembered, so the next run gives only new ones. To export particular designs again, name them (`export_pins.py 014 16`); for every listed design, add `--all`.

To skip pins, add `--no-pins`. To remake them, with the video, for existing designs, run `--media 001,012`.

**Gallery wall.** This shows three of your approved designs (approved, draft or listed) together in a living room:
```
.venv\Scripts\python process.py --gallery 003,007,011
```
- It makes `designs\_gallery\003-007-011\` with two images:
  - `gallery-wall.jpg` (2800×2100), an optional extra listing image;
  - `gallery-pin.jpg` (1000×1500): the room, the three prints in a row below, and the logo.
- Both carry the small caption "Other prints sold separately", as must any image showing more than one print.
- The prints hang at A3, or at A4 if three A3s would be wider than the furniture. `--rooms living-sage-02` picks the room.
- Add `--add-to-listings` to copy the gallery into each of the three designs as listing image `10-gallery-wall.jpg`.
  - Etsy allows 20 photos, and one is always kept free for a real photo of a test print, so a design that would go over is skipped with a message.
  - For designs already on Etsy, upload it in Shop Manager.
  - `--redo` and `--refinish` rebuild the listing images, so add it again after those.

### Low resolution warnings

If a painting is too small for a size, `process.py` warns, for example `A2: only 97 effective DPI`. Below 200 DPI the print may look soft. Use a larger source or don't offer that size. The warning is saved in the design's notes in `index.csv`.

### Useful extras

| Command | What it does |
|---|---|
| `.venv\Scripts\python status.py` | List every design and its status |
| `.venv\Scripts\python status.py 001 printshrimp` | Set a status: `processed`, `approved`, `draft`, `listed`, `printshrimp`. Declining on the review page deletes a design instead |
| `.venv\Scripts\python status.py 001 --note "reshoot rooms"` | Replace a design's notes |
| `.venv\Scripts\python process.py --redo 001` | Rebuild design 001's listing images and video, e.g. after adding rooms |
| `.venv\Scripts\python process.py --media 001,012` | Remake the listing video, Pinterest pins and `pinterest.md` of existing designs |
| `.venv\Scripts\python process.py --gallery 003,007,011` | A gallery wall of three approved designs (add `--add-to-listings` for listing image 10) |
| `.venv\Scripts\python process.py --redo 001 --rooms living-sage-01,hallway-sage-01` | ... choosing the rooms for 01–02 and 03 yourself |
| `.venv\Scripts\python process.py --redo 001 --closeup 1200,800` | ... choosing where the texture close-up (04) is taken from |
| `.venv\Scripts\python process.py --text 001` | Rewrite design 001's `listing.md` with Claude (the old one is kept as `listing.prev.md`) |
| `.venv\Scripts\python process.py --no-text` | Process the inbox without writing listing text |
| `.venv\Scripts\python check_listing.py` | Check every listing except rejected ones |
| `.venv\Scripts\python check_listing.py 001` | Check one listing (even a rejected one) |

---

## Rooms

Images 01–03 show the painting framed in real-looking rooms. Rooms are photos of an **empty wall** above furniture; the pipeline draws the frame itself (black, white or oak pine, 12 mm moulding, the exact A-paper shape, true to size).

**How a design's rooms are chosen** (once, when it's processed):
1. Every living room is scored on how well its colours suit the painting. Rooms used by the last 10 designs are pushed down, so a month of listings doesn't keep reusing the same three rooms.
2. The shortlist takes the best room from each colour mood: sage, Nordic white, warm terracotta, slate navy, cabin timber or stone linen. This gives a real choice, not three versions of one room.
3. Claude looks at the 3 shortlisted rooms with the print framed in them and picks the one that looks best: colours that flatter the painting, a frame that stands out, and a photo that would stop someone scrolling on Pinterest. This runs on your Claude subscription.
4. Image 03 gets the best-scoring bedroom, hallway or study.
5. The choice is saved in the design's `rooms.json`, including Claude's reason. The video and Pinterest room pin always use the same room as image 01, so a pin leads to a listing whose first photo matches it.

The rooms are chosen again only when you run `--redo` (use it after adding rooms); this also remakes the pins. `--rooms ID,ID` still picks them by hand. If there is no bedroom, hallway or study yet, image 03 is skipped and you get a note. The settings are in `config.toml [room_choice]`; set `claude_pick = false` to use the best colour match without asking Claude.

### Generating rooms (the usual way)

Rooms are made on this PC from recipes in `assets\rooms\room-prompts.toml` (a prompt, the room type and the mood tags). List them with:
```
.venv\Scripts\python generate_rooms.py --list
```
1. Generate a batch. Each room takes about 30 seconds, plus a minute to start ComfyUI:
   ```
   .venv\Scripts\python generate_rooms.py living-sage --count 6
   ```
2. Review them on the review page's **Rooms** tab: run `.venv\Scripts\python review.py`, then click **Rooms**.
   - New candidates appear under TO REVIEW, each with a painting already framed where it would hang.
   - A warning shows when the automatic check found no furniture to measure from, or a busy wall.
   - **Accept** adds a candidate to the room library and moves it to ACCEPTED. This takes about 20 seconds, because the room is upscaled and the frame placed.
   - **Decline** sends a candidate to the Recycle Bin.
   - Once every candidate in a batch is accepted or declined, the batch folder goes to the Recycle Bin too. Accepted rooms keep their own copy in `assets\rooms\originals\`.

   You can still accept from the command line, using the batch name and numbers the command prints. The batch's `sheet.jpg` shows all the numbers.
   ```
   .venv\Scripts\python generate_rooms.py --accept living-sage-20261202-0015 2,5
   ```

### Reviewing and fixing rooms

Every room in the library is a card on the **Rooms** tab. It shows the room with a sample painting framed in place, and the room's type, mood and colours. A **Landscape print / Portrait print** switch appears when the room has a spot for both.

- **Accept** moves the room to ACCEPTED. Rooms still under TO REVIEW are used for listings until you decline them.
- **Fix frame** is for when the print sits in an awkward place or is the wrong size:
  - Drag the box to move it, and drag the dot at its corner to resize it. It keeps the A-paper shape.
  - Press **Save frame**. A warning appears if the size looks wrong next to the furniture.
- **Comment** is for anything a drag can't fix, such as "remove the plant", "frame too small for this sofa" or "make one like this with a lamp":
  - Write it in the box and press **Save comment**. The card gets a **Needs changes** badge, and the **Needs changes** button lists every room with a comment.
  - Ask Claude to "work through the room comments", and it will fix, regenerate or delete those rooms.
  - Clear a comment once it's done.
- **Decline** removes the room from the library and sends its image to the Recycle Bin.
- **Used by design 001 · Redo them** appears when existing designs use the room. After you fix or decline it, this button rebuilds their listing images, video and pins.

To see one mood at a time, pick it from the mood drop-down.

### Decor check (distorted objects)

The room model draws walls and furniture well, but small objects such as bowls, vases, pots and ornaments often come out melted or merged. Listing photos 01–03 enlarge them, so Claude checks every room for this:
- It looks at the room as the listings show it: the close hero shot and the room view, the widest any listing photo, video or pin goes. It ignores the print, and parts of the room no listing shows, such as the ceiling.
- A room with a problem gets a **Decor check** note on its card, saying what's wrong and where, and shows under **Needs changes**. Room choice skips it until it's fixed.
- New rooms are checked automatically when you accept them (about 15 seconds). To check by hand:
  ```
  .venv\Scripts\python generate_rooms.py --decor-check
  ```
  With no room named, it checks rooms not checked yet. Add `all` to check every room again, or name rooms, e.g. `--decor-check slate-living-03,slate-office-01`.
- **Fixing a flagged room:** press **Fix it** on the card, or **Fix all flagged** at the top of the Rooms tab. Each room takes about 1–2 minutes, free on this PC.
  1. Claude marks a box around each problem and says what should be there instead, for example "bare sideboard top and plain wall" or "clean white pillow corner".
  2. ComfyUI repaints only those boxes. The rest of the room is untouched.
  3. The decor check looks at the result, and tries once more if it still fails.
  4. The card shows **Before** and **After**. Click either to see it large.
     - **Use fix** replaces the room and uses it for listings again. The old image is kept in `assets\rooms\originals\`.
     - **Discard** throws the fix away. **Try again** makes a fresh attempt.
     - If a design already uses the room, press **Redo them** afterwards to update its photos.
- Some problems can't be painted out, for example when they cover a whole wall. The card then says so: **Decline** the room, or press **Mark OK** if you can live with it.
- A comment you type on a room is used too. Write "remove the plant", save the comment, then press **Fix it**.
- **Mark OK** means you disagree with the check, and **Check again** re-runs the check without changing anything.
- From the command line, `.venv\Scripts\python generate_rooms.py --fix` fixes every flagged room, or name rooms, e.g. `--fix cabin-bedroom-01`.
- Turn off the automatic check with `[rooms] decor_check = false` in `config.toml`.

There are recipes for six colour moods, each matched to a kind of painting:

| Mood | Suits | Recipes |
|---|---|---|
| Sage and oak | green meadows | `living-sage`, `bedroom-olive`, `hallway-sage` |
| Nordic white | snow, blue skies | `nordic-living`, `nordic-bedroom`, `nordic-hallway` |
| Warm terracotta | golden hour, autumn | `warm-living`, `warm-bedroom` |
| Slate navy | dramatic skies, dusk | `slate-living`, `slate-office` |
| Cabin timber | pine forests, lakes | `cabin-living`, `cabin-bedroom` |
| Stone linen | anything | `stone-living`, `stone-hallway`, `stone-office` |

Aim for 2–3 accepted rooms per recipe, which gives about 35–40 rooms. Accepted rooms also get a placement for portrait paintings when one fits on plain wall. Reject candidates where the model hung its own pictures on the wall or leaned a frame on the furniture, because they compete with your print.

For a new colour mood, copy a `[[recipe]]` block in `room-prompts.toml`, give it a new `id`, and change the prompt and tags. The first tag names the mood, and the shortlist takes one room per mood. Keep the furniture low and its top uncluttered, because tall decor hides the furniture top that the frame size is measured from. You can delete old batches in `assets\rooms\candidates\` at any time.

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

## Etsy

Connecting the pipeline to your shop is done once. Etsy's API is free; normal listing fees still apply.

1. **Register an app** on Etsy's developer site, signed in as your shop. Use the seller app form, which is for your own shop only and is usually approved within minutes: https://www.etsy.com/developers/register-seller-app. If Etsy says you aren't eligible, use https://www.etsy.com/developers/register instead, which takes longer to review. Give it any name, e.g. "Summit and Oil pipeline".
2. In **Manage your apps** (https://www.etsy.com/developers/your-apps), open the app and set its **Callback URL** to exactly:
   ```
   http://localhost:3003/oauth/redirect
   ```
3. When the app is approved, copy its **Keystring** and **Shared secret** into a file called `.env` in the project folder (git never commits it), like this:
   ```
   ETSY_KEYSTRING=your-keystring
   ETSY_SHARED_SECRET=your-shared-secret
   ```
   To create the file, run this, then paste the two lines into Notepad and save:
   ```
   notepad .env
   ```
4. In Etsy's **Shop Manager > Settings**, make sure the shop has:
   - a **delivery (shipping) profile** for free tracked UK delivery,
   - a **processing profile**: made to order, 1–2 days (matching "dispatched in 1–2 working days"),
   - **PrintShrimp** as a **production partner**.

   **SKUs and PrintShrimp:** every option on a listing (each size and frame) carries the same SKU,
   one per design: `SO-001`, `SO-045` and so on (`design_sku` in `pipeline/etsy.py`; a design can
   override it with a one-line `sku.txt`). In PrintShrimp, each design is a product with that SKU
   and its A4, A3 and A2 print files; PrintShrimp reads the size and frame colour from the order,
   and framed and unframed prints use the same files. An order with no matching product shows
   "No product found": use **Add Image** to pick the file before paying.

   To gather the files for new PrintShrimp products:
   ```
   .venv\Scripts\python export_printshrimp.py
   ```
   It makes `Downloads\summit-and-oil-printshrimp-YYYY-MM-DD\` with one folder per product, named by
   its SKU (`SO-001\A4.jpg`, `A3.jpg`, `A2.jpg`), and a `PRODUCTS.md` checklist with each SKU, a
   product name and the Etsy link. Create each product in PrintShrimp with exactly that SKU and its
   three files, then mark them done, e.g. `export_printshrimp.py --uploaded 1 12 13` (their status
   becomes `printshrimp`, so they aren't exported again). `--list` shows which live designs still
   need a product. A listing that still offers landscape and portrait together is skipped, because
   PrintShrimp holds one file per size and a portrait order would print the landscape file.
5. Connect:
   ```
   .venv\Scripts\python etsy_setup.py
   ```
   Your browser opens Etsy: sign in and grant access. The command lists your shop's profiles and partners, and saves the ones it will use in `config.toml [etsy.shop]`. Read what it picked; to choose a different one, run it again with its id, e.g. `--shipping 123`. It changes nothing on Etsy.

After that, **Approve** on the review page sends each listing as a draft. You can also send one yourself:
```
.venv\Scripts\python send_to_etsy.py 001
```
If sending stops part-way (no internet, an Etsy error), approve or send again: it carries on from where it stopped and never makes a second listing.

To bring listings already on Etsy (drafts or live) up to date after you change a design, for example after `process.py --redo`, a new finish or edited text, run:
```
.venv\Scripts\python send_to_etsy.py --update 001 12 13
```
It re-sends the title, description, tags, category, return policy and prices, and replaces the 9 photos in place, keeping their order. The video is kept. It never publishes or unpublishes anything.

**Stock:** each listing has one stock number shared by all 12 size and frame options (`quantity_per_option = 999` in `config.toml [etsy]`, Etsy's maximum). The prints are made to order, so it's just a number to sell from, but every sale counts it down. If a listing ever runs low, or after you change a price in `config.toml`, reset the stock, options and prices without touching anything else:
```
.venv\Scripts\python send_to_etsy.py --stock 001 12 13
```

The sign-in lasts 90 days from your last send; if it runs out, run `etsy_setup.py` again.

### Etsy API terms

The tool follows Etsy's API Terms of Use:

- **Own shop only:** it reads and edits your own shop's listings and settings. Its permissions are only `listings_r listings_w shops_r`, so it can't see buyers, orders, addresses or other sellers.
- **No scraping:** it uses only the public API, never Etsy's web pages or internal feeds.
- **Light use:** about a dozen requests per listing, well under Etsy's 10,000 a day. If Etsy says to slow down, it waits and tries again.
- **Stored data:** nothing from Etsy is kept except your own listing IDs and links, and your shop's setting IDs.
- **Secrets:** the keys and sign-in are kept off git, in `.env` and `.etsy-tokens.json`. No Etsy password is ever stored.
- **Required notice:** the review page, the sign-in page and `etsy_setup.py` show Etsy's notice.
- **No Etsy branding:** there's no Etsy logo or Etsy styling.

Terms and privacy for this tool: it is a private tool, used only by the owner of the Summit and Oil shop. It collects no one's personal data; questions go to the shop owner through the Summit and Oil Etsy shop.

The term 'Etsy' is a trademark of Etsy, Inc. This application uses the Etsy API but is not endorsed or certified by Etsy, Inc.

**Check your first draft carefully on Etsy**: the category, the size and frame options and prices, the production partner, and the delivery and processing profiles. The pipeline was tested against a stand-in for Etsy, so the first real draft is the real test. Once you trust the drafts, set `publish = true` in `config.toml [etsy]` and Approve will publish straight away.

---

## Trying Google's Nano Banana against OpenAI

`compare_painters.py` paints the same photos with OpenAI and with Gemini (Nano Banana) and saves them side by
side. Gemini gets exactly OpenAI's `[openai_paint]` prompt, style reference, photo size limit and
landscape/portrait shape (one source, `config.toml`); only `[gemini_paint]` is Gemini's own. The main
pipeline still uses OpenAI.

1. Create a key at https://aistudio.google.com/apikey and turn on billing for its project (needed for image output).
2. Put `GEMINI_API_KEY=your-key` on its own line in `.env` in this folder (git-ignored), or set it as a user
   environment variable like `OPENAI_API_KEY`.
3. `python -m pip install -r requirements.txt`, then `python compare_painters.py` (first 3 photos in `photos\`).
   Results: `tmp\compare\<time>\<photo>\comparison.jpg` (all side by side) and `crops.jpg` (same centre crop of each).

Options: `--gemini-models gemini-nano-banana-2.1 gemini-3-pro-image`, `--gemini-size 1K|2K|4K`, `--only gemini`.

## Settings (`config.toml`)

| Section | What it controls |
|---|---|
| `[upscayl]` | Upscayl's location and the painting upscale model (`high-fidelity-4x`) |
| `[print]` | Print sizes, 300 DPI, JPG quality, the 200 DPI warning level |
| `[finish]` | The finish step after upscaling: levels clipping, clarity, sharpening, saturation |
| `[video]` | The listing video: size, frame rate, quality, the length of each part |
| `[room_choice]` | How rooms are chosen: shortlist size, one per mood, Claude's pick, the variety window and penalty |
| `[pinterest]` | Pins: size, logo, title and description limits, the boards, banned words; the gallery wall's print size, spacing and caption |
| `[listing_images]` | Listing image size and how much of 01 and 02 the frame fills |
| `[frames]` | Frame colours, 12 mm moulding, 22 mm depth, mount (0 = none) |
| `[rooms]` | Frame size shown in rooms (A2), the room upscale model, typical furniture widths |
| `[openai_paint]` | Painting your photos with OpenAI: model, quality, versions per photo, the prompt, prices, VAT, the monthly budget |
| `[comfyui]` | Where ComfyUI is installed, the room model and its generation settings |
| `[listing]` | Listing rules: title and tag limits, the description template and its headings, required wording, banned words, place names, gift tags, the approved AI disclosure |
| `[listing_text]` | Writing listing text with Claude: on or off, the model (`sonnet`), how many tries to pass the check |
| `[etsy]` | Sending to Etsy: on Approve or not, draft or publish, option names, stock per option; `[etsy.shop]` is filled in by `etsy_setup.py` |
| `[prices_gbp]` | Your prices, used for the Etsy size and frame options. Never written in descriptions |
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
- `photos\` and `sources\photos\`: your reference photos (`themes.toml` is in git)

This copies them into OneDrive, adding new and changed files and never deleting anything there:
```
robocopy designs "$env:OneDrive\Summit and Oil backup\designs" /E
```
```
robocopy assets\rooms "$env:OneDrive\Summit and Oil backup\rooms" /E
```

---

## The whole flow

1. `generate_paintings.py` makes candidates.
2. You **Keep** the good ones on the review page.
3. **Process inbox** builds the print files, listing images and checked text.
4. You **Approve**, and a draft appears on Etsy.
5. You **Publish** on Etsy.

The full design is in [`docs/PLAN.md`](docs/PLAN.md).

## Inspiration photos (`inspo-fetcher\`)

`inspo-fetcher\` finds free mountain photos on Unsplash, skips anything you already have, and keeps
only print-worthy ones (Claude scores them against your paintings) in `photos\`, named
`YYYY-MM-DD_unsplash_<id>.jpg`. Each keeper has a `.json` giving its source and licence, so
**Paint photos** records it as a licensed photo, never your own. See
[`inspo-fetcher/README.md`](inspo-fetcher/README.md).

## Themes and shop sections

Themed prints are places: **The Alps**, **Lake District**, **Scottish Highlands**, **Dolomites** and
**Eryri (Snowdonia)**, set up in `sources\themes.toml` (add a block there for a new place).

- **Your own photos:** put them in the theme's folder, e.g. `photos\lake-district\`. Being in that
  folder records where they were taken, so the listing may name the place.
- **Unsplash photos:** `inspo-fetcher\.venv\Scripts\python inspo-fetcher\get_inspo.py "lake district" --count 10 --theme lake-district`
  downloads only photos Unsplash tags as being in the Lake District, and puts the keepers in
  `photos\lake-district\`.
- **Listings:** a themed listing leads its title with the place, ends its intro with "Part of the
  Summit & Oil Lake District collection." and has the theme's tag (e.g. "lake district art").
  `check_listing.py` checks both. Unthemed listings still never name a real place.
- **Shop sections:** every design gets one (`designs\NNN-name\section.json`): its theme's, or one of
  Snowy Peaks, Sunset & Alpenglow, Alpine Valleys and Forests & Valleys, picked by Claude while
  processing (`[sections]` in `config.toml`). **Approve** files the listing there. Create a theme's
  section in Shop Manager > Listings > Sections before its first print is approved (names must match
  `section` in `themes.toml`). To change one, use the **Shop section** dropdown on the listing's card:
  a live listing moves straight away. `python send_to_etsy.py --sections 001 12` files existing
  listings into their sections and changes nothing else.
- **Pinterest:** themed pins go on the theme's board (e.g. "Lake District Art Prints"), and
  `export_pins.py` groups `PINS.md` by board.

## Landscape and portrait

New designs are offered in both orientations in one listing. While processing, OpenAI extends the
painting (new sky and foreground for a portrait version, new sides for a landscape one), keeping the
centre exactly as painted: about £0.05 a design, inside the monthly budget.

- `designs\NNN-name\source\other\` holds the second version; check its `finish-compare.jpg` too.
- Print files: `A4-landscape.jpg`, `A4-portrait.jpg` and so on, for each size.
- Etsy: the Size option lists "A4 Landscape" and "A4 Portrait" etc. (24 options, same prices).
  PrintShrimp can't tell the two apart (one SKU, one file per size), so split each such design into
  two listings:
  ```
  .venv\Scripts\python process.py --split 45
  ```
  The design keeps its main orientation, number, Etsy listing and SKU (`SO-045`); its print files
  become `A4.jpg` ... and its photos the usual 9. The other orientation becomes a new design,
  e.g. `049-<name>-portrait`, with its own SKU (`SO-045-P`, in `sku.txt`), print files, photos,
  video and listing text (with "Vertical" or "Portrait" in the title), in the same shop section and
  with no Pinterest pins. `twin.json` links the two. Then update the main listing and approve the new
  one: `send_to_etsy.py --update 45`, which also removes the old photos 10 and 11 on Etsy. If a split
  stops part-way, run the same `--split` again to finish it.
- Two extra listing photos: `10-landscape-or-portrait.jpg` and `11-portrait-room.jpg` (or `-landscape-`).
- `process.py --single` makes one orientation only; `both = false` in `[orientations]` turns it off.
  Existing listings are unchanged.
