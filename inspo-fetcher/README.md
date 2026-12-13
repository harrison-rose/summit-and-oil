# inspo-fetcher

Finds free mountain and landscape photos on Unsplash for Summit & Oil design inspiration. It skips
anything you already have, rejects soft, flat or washed-out images, lets Claude pick only the
print-worthy ones, and keeps a dated record of which photos you used for which print.

## Setup (once)

1. Create the venv and install the packages, from `C:\Dev\summit-and-oil\inspo-fetcher`:
   ```
   python -m venv .venv
   ```
   ```
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
2. Get an Access Key from https://unsplash.com/developers (New Application).
3. Set it as an environment variable. Press Start, type "environment", open **Edit environment
   variables for your account**, click **New...** under User variables, name it
   `UNSPLASH_ACCESS_KEY` and paste the key as the value. Click OK twice, then close and reopen the
   terminal. (This keeps the key out of your PowerShell history, unlike `setx`.)

The key is only ever read from that variable: it isn't printed or written to any file.

## Folders

```
inspo-fetcher\
  get_inspo.py          the tool
  config.json           photos folder, reference paintings, default thresholds
  inspo.db              every photo seen, kept, rejected and used (don't delete it)
  staging\YYYY-MM-DD\   downloads waiting for curation
    rejected\           photos Claude scored below 7
    _previews\          small copies and a sheet of your paintings, for curation
C:\Dev\summit-and-oil\photos\
  YYYY-MM-DD_unsplash_<id>.jpg   keepers, each with a .json saying "unsplash" and the licence
  used-for-prints.csv            date, print, file, source, photographer, Unsplash page
```

## Usage

```
.venv\Scripts\python get_inspo.py --scan
.venv\Scripts\python get_inspo.py "mountain sunset" --count 20
.venv\Scripts\python get_inspo.py "snowy peaks" --count 10 --orientation portrait
.venv\Scripts\python get_inspo.py "lake district" --count 10 --theme lake-district
.venv\Scripts\python get_inspo.py --previews
.venv\Scripts\python get_inspo.py --curate staging\2026-12-11\scores.json
.venv\Scripts\python get_inspo.py --mark-used 2026-12-11_unsplash_AbC123xYz.jpg --print "024-alpine-lake"
.venv\Scripts\python get_inspo.py --report
.venv\Scripts\python get_inspo.py --list-unused
.venv\Scripts\python get_inspo.py --list-used
```

Or, in Claude Code started in this folder: `/inspo mountain sunset 20`. That fetches, has Claude
score each photo against your paintings, keeps the 7+ ones in `photos\`, and gives you a shortlist.

### What a fetch does

1. Scans `photos\` and its subfolders (read-only) for anything new you've added by hand.
2. Searches Unsplash, 30 results a page, fetching more pages only when needed.
3. Skips photos already in the database (by Unsplash id), then any under the minimum size or the
   wrong orientation, all before downloading.
4. Tells Unsplash about the download (`download_location`, as their rules require), then downloads
   it into `staging\<today>\`.
5. Rejects and deletes exact copies (SHA-256), near copies (perceptual hash within `--threshold`,
   default 8) of anything in the database, including your own photos, and soft, washed-out or flat
   images.
6. Stops at `--count` new photos, when results run out, or with 2 API requests left this hour
   (the demo limit is 50 an hour). A 403 or 429 stops it straight away.

### Options

| Option | Default | Meaning |
|---|---|---|
| `--count` | 10 | new photos to stage |
| `--orientation` | landscape | landscape, portrait, squarish or any |
| `--min-long-edge` | 3000 | pixels on the long edge |
| `--threshold` | 8 | pHash distance counted as a near-duplicate |
| `--min-sharpness` | 40 | Laplacian variance on a 1024 px copy |
| `--min-colourfulness` | 15 | Hasler-Suesstrunk score |
| `--min-contrast` | 90 | 5th-95th percentile brightness range (0-255) |
| `--keep-score` | 7 | curation score needed to keep a photo |

Defaults live in `config.json`.

### Themes

`--theme <id>` (a theme in `C:\Dev\summit-and-oil\sources\themes.toml`: alps, lake-district,
highlands, dolomites, eryri) downloads only photos whose Unsplash location tag is in that place.
Search results don't include the location, so each candidate costs one extra request (about 2-3
requests per kept photo, so roughly 15 an hour on the demo limit), and many photos have no tag.
A photo tagged somewhere else is recorded and skipped next time for that theme. Keepers go to
`photos\<theme id>\`, with the theme and place in their `.json`, so the listing may name the place.

### Marking a photo used

`--mark-used` renames the file in `photos\` (and its `.json`) with a `USED-<date>_` prefix, records
the print in the database, and adds a row to `photos\used-for-prints.csv`, which opens in Excel. It
works for your own photos too (`--mark-used mountain-valley.png --print "012-mountain-valley"`). It's
the only command that renames anything in `photos\`.

## Unsplash photos and your listings

Keepers are inspiration, not your own photos. Each one's `.json` says it's from Unsplash and gives the
licence, so if one goes through **Paint photos**, the painting is recorded as made from a licensed
photo, never as your own photograph. The photographer and page are kept in `inspo.db` (`--report`). Paint an original rather than a close
copy.
