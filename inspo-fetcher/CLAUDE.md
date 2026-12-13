# inspo-fetcher

Fetches free mountain and landscape photos from the Unsplash API as design inspiration for Summit &
Oil prints, rejects duplicates and weak images, curates the rest against the existing paintings, and
keeps a dated record of which photos were used for which print.

## Commands (run from this folder)

```
.venv\Scripts\python get_inspo.py --scan                         # fingerprint photos\ (read-only)
.venv\Scripts\python get_inspo.py "mountain sunset" --count 20   # search, download, check, stage
.venv\Scripts\python get_inspo.py "snowy peaks" --count 10 --orientation portrait
.venv\Scripts\python get_inspo.py "lake district" --count 10 --theme lake-district   # only photos tagged there
.venv\Scripts\python get_inspo.py --previews                     # previews + references sheet
.venv\Scripts\python get_inspo.py --curate staging\<date>\scores.json
.venv\Scripts\python get_inspo.py --mark-used <file|path|unsplash:id> --print "024-alpine-lake"
.venv\Scripts\python get_inspo.py --report | --list-unused | --list-used
```

`/inspo <query> <count> [theme]` does fetch, previews, scoring, `--curate` and the shortlist in one go.
Themed keepers go to `photos\<theme id>\` and their listings may name the place: only use `--theme`
for places in `sources\themes.toml`, and never move a photo into a theme folder by hand unless the
user says it was taken there.

## Folders

- `config.json`: the photos folder, the reference paintings (`designs\NNN-name\source\original.png`)
  and the default thresholds.
- `inspo.db`: SQLite record of every photo seen, kept, rejected and used.
- `staging\YYYY-MM-DD\`: downloads waiting for curation; `rejected\` holds curation rejects;
  `_previews\` holds small copies for Claude to look at.
- `C:\Dev\summit-and-oil\photos\`: keepers (score 7+) land here flat, each with a `.json` giving
  `"source": "unsplash"` and the licence (the photographer and page are in inspo.db). `used-for-prints.csv` lives here too.

## Quality

Automatic, before curation: at least 3000 px on the long edge, the right orientation, then
sharpness (Laplacian variance), colourfulness (Hasler-Suesstrunk) and contrast (5th-95th percentile
brightness range), all measured on a 1024 px copy. Duplicates: Unsplash id, SHA-256, then pHash
within distance 8, against everything in the database including local photos.

Curation (Claude): score 1-10 on focal point, light and colour, composition and depth, print appeal,
and fit with the existing range while adding something new. The benchmark is the finished
paintings: dramatic mountains, golden hour or alpenglow, snowy peaks, pine forests, alpine valleys,
rich saturated colour, strong depth from foreground to peaks.

## Rules

- `inspo.db` is the record of every photo seen, kept and used. Always check it before suggesting or
  downloading images, and never delete it.
- `photos\` is the main photo folder. Never move, rename, edit or delete files there, except moving
  in curated keepers (with their licence `.json`) and the `USED-` rename from `--mark-used`.
- These photos are inspiration only. Prints must be original paintings, not close copies of a photo.
  The painting pipeline's photo step keeps a photo's composition, so don't feed Unsplash photos
  through it as if they were the user's own: their `.json` makes the pipeline record them as
  licensed. Don't strip the source or licence from it.
- Never print or save the Unsplash key; it comes only from the `UNSPLASH_ACCESS_KEY` environment
  variable. The demo limit is 50 requests an hour, and `download_location` calls count.
