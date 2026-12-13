"""Fetch free mountain/landscape photos from Unsplash for Summit & Oil design inspiration.

    python get_inspo.py --scan                                   fingerprint photos\\ (read-only)
    python get_inspo.py "mountain sunset" --count 20             search, download, check, stage
    python get_inspo.py "snowy peaks" --count 10 --orientation portrait
    python get_inspo.py "lake district" --count 10 --theme lake-district   only photos Unsplash places there
    python get_inspo.py --previews                               small copies + reference sheet for curation
    python get_inspo.py --curate scores.json                     keep 7+ in photos\\, reject the rest
    python get_inspo.py --mark-used 2026-12-11_unsplash_AbC123xYz.jpg --print "024-alpine-lake"
    python get_inspo.py --report
    python get_inspo.py --list-unused
    python get_inspo.py --list-used

Every photo seen is recorded in inspo.db. Duplicates are caught three ways: by Unsplash id (before
downloading), by SHA-256 (exact copies) and by perceptual hash (near copies), against everything in
the database, including your own photos in photos\\. Staged photos are checked for sharpness,
colourfulness and contrast, then curated by Claude (the /inspo command) against your paintings.

The API key is read from the UNSPLASH_ACCESS_KEY environment variable and is never printed or saved.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import re
import sqlite3
import sys
import tomllib
from datetime import date, datetime
from pathlib import Path

try:
    import imagehash
    import numpy as np
    import requests
    from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError
except ImportError as e:
    sys.exit(f"Missing package ({e.name}). Set up the venv first:\n"
             "  .venv\\Scripts\\python -m pip install -r requirements.txt")

HERE = Path(__file__).resolve().parent
DB_PATH = HERE / "inspo.db"
STAGING = HERE / "staging"
CONFIG_PATH = HERE / "config.json"
API = "https://api.unsplash.com"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".jfif", ".tif", ".tiff", ".bmp"}
USED_CSV = "used-for-prints.csv"
CSV_HEADERS = ["date_used", "print_name", "file_name", "source", "photographer", "unsplash_page"]
LICENCE = "Unsplash License (https://unsplash.com/license)"

Image.MAX_IMAGE_PIXELS = 300_000_000   # big Unsplash originals are fine; this only guards against bombs


class InspoError(Exception):
    """A problem to report to the user in one clear line, then stop."""


class RateLimited(InspoError):
    pass


# ---------------------------------------------------------------- config and database

def load_config() -> dict:
    if not CONFIG_PATH.exists():
        raise InspoError(f"config.json not found next to get_inspo.py ({CONFIG_PATH})")
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    cfg["photos_dir"] = Path(cfg["photos_dir"])
    cfg["references_dir"] = Path(cfg["references_dir"])
    cfg["themes_file"] = Path(cfg.get("themes_file", HERE.parent / "sources" / "themes.toml"))
    if not cfg["photos_dir"].is_dir():
        raise InspoError(f"Photos folder not found: {cfg['photos_dir']}\n"
                         "It may have been renamed or moved. Fix \"photos_dir\" in inspo-fetcher\\config.json.")
    return cfg


SCHEMA = """
CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,              -- unsplash | local
    source_id TEXT NOT NULL,           -- Unsplash photo id, or the file name for local photos
    photographer TEXT, photographer_url TEXT, page_url TEXT, alt_text TEXT, query TEXT,
    file_path TEXT, file_mtime REAL, file_size INTEGER,
    width INTEGER, height INTEGER,
    sha256 TEXT, phash TEXT,
    sharpness REAL, colourfulness REAL, contrast REAL,
    curation_score INTEGER, curation_note TEXT, closest_print TEXT,
    status TEXT,                       -- staging | kept | rejected | missing
    reject_reason TEXT, matched_id INTEGER,
    downloaded_at TEXT,
    used INTEGER NOT NULL DEFAULT 0, used_at TEXT, print_name TEXT,
    location TEXT, theme TEXT,         -- Unsplash's location tag, and the theme it matched (--theme)
    UNIQUE (source, source_id)
);
CREATE INDEX IF NOT EXISTS idx_sha ON images (sha256);
CREATE INDEX IF NOT EXISTS idx_phash ON images (phash);
"""


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    have = {r["name"] for r in db.execute("PRAGMA table_info(images)")}
    for col in ("location", "theme"):          # databases made before themes existed
        if col not in have:
            db.execute(f"ALTER TABLE images ADD COLUMN {col} TEXT")
    db.commit()
    return db


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- image fingerprints and quality

def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def open_image(path: Path) -> Image.Image:
    """Open an image fully, or raise InspoError if it's corrupt or unreadable."""
    try:
        with Image.open(path) as im:
            im.load()
            return ImageOps.exif_transpose(im).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as e:
        raise InspoError(f"{path.name} is corrupt or unreadable ({type(e).__name__}: {e})")


def phash_of(im: Image.Image) -> str:
    return str(imagehash.phash(im))


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def quality(im: Image.Image) -> dict:
    """Sharpness, colourfulness and contrast, measured on a 1024 px copy so sizes compare fairly."""
    small = im.copy()
    small.thumbnail((1024, 1024), Image.LANCZOS)
    rgb = np.asarray(small, dtype=np.float64)
    grey = np.asarray(small.convert("L"), dtype=np.float64)
    # variance of the Laplacian: low = soft or blurry
    lap = (grey[:-2, 1:-1] + grey[2:, 1:-1] + grey[1:-1, :-2] + grey[1:-1, 2:] - 4 * grey[1:-1, 1:-1])
    # Hasler & Suesstrunk colourfulness: low = flat, washed out, near grey
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    rg, yb = r - g, 0.5 * (r + g) - b
    colourful = np.hypot(rg.std(), yb.std()) + 0.3 * np.hypot(rg.mean(), yb.mean())
    # contrast: spread between the 5th and 95th brightness percentiles (0-255)
    p5, p95 = np.percentile(grey, [5, 95])
    return {"sharpness": round(float(lap.var()), 1), "colourfulness": round(float(colourful), 1),
            "contrast": round(float(p95 - p5), 1)}


def quality_problems(q: dict, opts) -> list[str]:
    out = []
    if q["sharpness"] < opts.min_sharpness:
        out.append(f"too soft (sharpness {q['sharpness']:.0f} < {opts.min_sharpness})")
    if q["colourfulness"] < opts.min_colourfulness:
        out.append(f"washed out (colourfulness {q['colourfulness']:.0f} < {opts.min_colourfulness})")
    if q["contrast"] < opts.min_contrast:
        out.append(f"flat (contrast {q['contrast']:.0f} < {opts.min_contrast})")
    return out


def find_near(db: sqlite3.Connection, ph: str, threshold: int, exclude: int | None = None):
    """The closest stored image within threshold, as (row, distance), or None."""
    best = None
    for row in db.execute("SELECT id, source, source_id, file_path, status, phash FROM images WHERE phash IS NOT NULL"):
        if row["id"] == exclude:
            continue
        d = hamming(ph, row["phash"])
        if d <= threshold and (best is None or d < best[1]):
            best = (row, d)
    return best


def describe(row) -> str:
    name = Path(row["file_path"]).name if row["file_path"] else f"{row['source']}:{row['source_id']}"
    return f"{name} ({row['source']}, {row['status']})"


# ---------------------------------------------------------------- scanning photos\ (read-only)

def same_path(a: str | None, b: Path) -> bool:
    return bool(a) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def scan(db: sqlite3.Connection, cfg: dict, quiet: bool = False) -> dict:
    """Fingerprint every image in photos\\ and its subfolders. Never moves, renames, edits or deletes files.

    A file already recorded under its path is re-hashed only if its size or modified time changed.
    A file the pipeline moved (e.g. into done\\) is matched by its hash and its path updated.
    A recorded file that has gone is marked missing; its record is kept.
    """
    root = cfg["photos_dir"]
    stats = {"seen": 0, "new": 0, "rehashed": 0, "moved": 0, "unchanged": 0, "missing": 0, "unreadable": 0}
    rows = list(db.execute("SELECT * FROM images WHERE file_path IS NOT NULL"))
    by_path = {os.path.normcase(os.path.abspath(r["file_path"])): r for r in rows}
    seen_ids = set()
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTS):
        stats["seen"] += 1
        st = path.stat()
        row = by_path.get(os.path.normcase(os.path.abspath(path)))
        if row is not None and row["file_mtime"] == st.st_mtime and row["file_size"] == st.st_size and row["sha256"]:
            seen_ids.add(row["id"])
            stats["unchanged"] += 1
            if row["status"] == "missing":
                db.execute("UPDATE images SET status='kept' WHERE id=?", (row["id"],))
            continue
        try:
            digest = sha256_of(path)
            im = open_image(path)
        except (InspoError, OSError) as e:
            stats["unreadable"] += 1
            if not quiet:
                print(f"  skipped (unreadable): {path.relative_to(root)}: {e}")
            continue
        fields = {"file_path": str(path), "file_mtime": st.st_mtime, "file_size": st.st_size,
                  "width": im.width, "height": im.height, "sha256": digest, "phash": phash_of(im), **quality(im)}
        if row is not None:   # same path, changed contents
            set_fields(db, row["id"], fields)
            seen_ids.add(row["id"])
            stats["rehashed"] += 1
            continue
        moved = next((r for r in rows if r["sha256"] == digest and r["id"] not in seen_ids
                      and (not r["file_path"] or not Path(r["file_path"]).exists())), None)
        if moved is not None:   # e.g. the painting pipeline moved it into photos\done\
            set_fields(db, moved["id"], {**fields, "status": "kept"})
            seen_ids.add(moved["id"])
            stats["moved"] += 1
            if not quiet:
                print(f"  moved: {Path(moved['file_path']).name if moved['file_path'] else '?'} -> {path.relative_to(root)}")
            continue
        source_id = path.name
        if db.execute("SELECT 1 FROM images WHERE source='local' AND source_id=?", (source_id,)).fetchone():
            source_id = str(path.relative_to(root)).replace("\\", "/")   # same name in another subfolder
        cur = db.execute(
            "INSERT INTO images (source, source_id, status, downloaded_at, file_path, file_mtime, file_size, width, height,"
            " sha256, phash, sharpness, colourfulness, contrast) VALUES ('local', ?, 'kept', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (source_id, now(), fields["file_path"], fields["file_mtime"], fields["file_size"], fields["width"],
             fields["height"], fields["sha256"], fields["phash"], fields["sharpness"], fields["colourfulness"],
             fields["contrast"]))
        seen_ids.add(cur.lastrowid)
        stats["new"] += 1
    # anything recorded as being in photos\ that wasn't found is now missing
    for r in rows:
        if r["id"] in seen_ids or r["status"] in ("missing", "rejected", "staging"):
            continue
        try:
            inside = Path(r["file_path"]).resolve().is_relative_to(root.resolve())
        except OSError:
            inside = False
        if inside and not Path(r["file_path"]).exists():
            db.execute("UPDATE images SET status='missing' WHERE id=?", (r["id"],))
            stats["missing"] += 1
    db.commit()
    if not quiet:
        print(f"Scanned {root}: {stats['seen']} images ({stats['new']} new, {stats['rehashed']} changed, "
              f"{stats['moved']} moved, {stats['unchanged']} unchanged, {stats['unreadable']} unreadable); "
              f"{stats['missing']} newly missing.")
    return stats


def set_fields(db: sqlite3.Connection, row_id: int, fields: dict) -> None:
    cols = ", ".join(f"{k}=?" for k in fields)
    db.execute(f"UPDATE images SET {cols} WHERE id=?", (*fields.values(), row_id))


# ---------------------------------------------------------------- Unsplash

class Unsplash:
    def __init__(self, reserve: int):
        key = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
        if not key:
            raise InspoError(
                "UNSPLASH_ACCESS_KEY is not set.\n"
                "Set it in Windows: press Start, type \"environment\", open \"Edit environment variables for your\n"
                "account\", click New... under User variables, name it UNSPLASH_ACCESS_KEY and paste your\n"
                "Access Key as the value. Then close and reopen the terminal.")
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Client-ID {key}", "Accept-Version": "v1"})
        self.remaining: int | None = None
        self.limit: int | None = None
        self.used = 0
        self.reserve = reserve

    def can_call(self) -> bool:
        return self.remaining is None or self.remaining > self.reserve

    def get(self, url: str, **params) -> dict:
        if not self.can_call():
            raise RateLimited(f"Stopping: only {self.remaining} API requests left this hour.")
        try:
            r = self.session.get(url, params=params or None, timeout=30)
        except requests.RequestException as e:
            raise InspoError(f"Network error talking to Unsplash: {type(e).__name__}. Check your connection.")
        self.used += 1
        left = r.headers.get("X-Ratelimit-Remaining")
        if left is not None and left.isdigit():
            self.remaining = int(left)
        lim = r.headers.get("X-Ratelimit-Limit")
        if lim is not None and lim.isdigit():
            self.limit = int(lim)
        if r.status_code in (403, 429):
            raise RateLimited(f"Unsplash refused the request ({r.status_code}): the hourly rate limit is used up "
                              "or the key isn't allowed. Try again in an hour.")
        if r.status_code == 401:
            raise InspoError("Unsplash rejected the access key (401). Check UNSPLASH_ACCESS_KEY.")
        if r.status_code != 200:
            raise InspoError(f"Unsplash returned HTTP {r.status_code} for {url.split('?')[0]}.")
        try:
            return r.json()
        except ValueError:
            raise InspoError("Unsplash sent a response that isn't valid JSON.")

    def location(self, pid: str) -> str:
        """Unsplash's location tag for a photo ("Keswick, Cumbria, United Kingdom"), or "" if it has none.
        Search results don't include it, so this costs one request."""
        data = self.get(f"{API}/photos/{pid}")
        loc = data.get("location") or {} if isinstance(data, dict) else {}
        parts = []
        for p in (loc.get("name"), loc.get("city"), loc.get("country")):
            if p and p.strip() and not any(p.strip().lower() in q.lower() for q in parts):
                parts.append(p.strip())
        return ", ".join(parts)

    def search(self, query: str, page: int, orientation: str) -> dict:
        params = {"query": query, "page": page, "per_page": 30, "order_by": "relevant"}
        if orientation != "any":
            params["orientation"] = orientation
        data = self.get(f"{API}/search/photos", **params)
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise InspoError("Unsplash search returned an unexpected response.")
        return data

    def download(self, photo: dict, dest: Path) -> None:
        """Trigger download_location (required by Unsplash's guidelines), then fetch urls.full."""
        self.get(photo["links"]["download_location"])
        tmp = dest.with_suffix(".part")
        try:
            with requests.get(photo["urls"]["full"], stream=True, timeout=120) as r:   # image CDN: no key needed
                if r.status_code != 200:
                    raise InspoError(f"Image download failed (HTTP {r.status_code}) for {photo['id']}.")
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
        except requests.RequestException as e:
            tmp.unlink(missing_ok=True)
            raise InspoError(f"Network error downloading {photo['id']}: {type(e).__name__}.")
        tmp.replace(dest)


def orientation_of(w: int, h: int) -> str:
    if w > h * 1.1:
        return "landscape"
    if h > w * 1.1:
        return "portrait"
    return "squarish"


def load_theme(cfg: dict, tid: str) -> dict:
    """A theme from sources/themes.toml (the same file the painting pipeline uses)."""
    try:
        data = tomllib.loads(cfg["themes_file"].read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise InspoError(f"Couldn't read the themes file {cfg['themes_file']}: {e}")
    themes = {t["id"]: t for t in data.get("theme", []) if t.get("section")}
    if tid not in themes:
        raise InspoError(f"No theme \"{tid}\". Themes: {', '.join(themes)}")
    return themes[tid]


def _any_word(words, text: str) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", text, re.I) for w in words)


def theme_matches(theme: dict, location: str) -> bool:
    """Is an Unsplash location tag in the theme's place (and not one of its look-alikes)?"""
    return bool(location) and not _any_word(theme.get("exclude_tags", []), location) \
        and _any_word(theme.get("unsplash_tags", []), location)


def fetch(db: sqlite3.Connection, cfg: dict, opts) -> None:
    scan(db, cfg)
    api = Unsplash(cfg["defaults"]["rate_limit_reserve"])
    today = date.today().isoformat()
    folder = STAGING / today
    folder.mkdir(parents=True, exist_ok=True)
    s = {"saved": [], "skipped_id": 0, "too_small": 0, "wrong_orientation": 0, "exact": [], "near": [],
         "quality": [], "unreadable": 0, "wrong_place": []}
    theme = opts.theme_def
    if theme:
        print(f"Theme: {theme['name']}. Only photos whose Unsplash location is there are downloaded.")
    page, total_pages, stop_reason = 1, None, None
    try:
        while len(s["saved"]) < opts.count:
            if total_pages is not None and page > total_pages:
                stop_reason = "no more search results"
                break
            data = api.search(opts.query, page, opts.orientation)
            total_pages = data.get("total_pages") or 0
            if page == 1:
                print(f"Unsplash: {data.get('total', 0)} results for \"{opts.query}\" ({opts.orientation}).")
            for photo in data["results"]:
                if len(s["saved"]) >= opts.count:
                    break
                pid, w, h = photo.get("id"), photo.get("width") or 0, photo.get("height") or 0
                if not pid:
                    continue
                seen = db.execute("SELECT * FROM images WHERE source='unsplash' AND source_id=?", (pid,)).fetchone()
                known_loc = None
                if seen is not None:
                    # a photo refused only for being in the wrong place can still be used elsewhere
                    if (seen["reject_reason"] or "").startswith("not in theme") and seen["theme"] != opts.theme:
                        known_loc = seen["location"] or ""
                    else:
                        s["skipped_id"] += 1
                        continue
                if max(w, h) < opts.min_long_edge:
                    s["too_small"] += 1
                    continue
                if opts.orientation != "any" and orientation_of(w, h) != opts.orientation:
                    s["wrong_orientation"] += 1
                    continue
                if not api.can_call():
                    raise RateLimited(f"Stopping: only {api.remaining} API requests left this hour.")
                loc = known_loc or ""
                if theme:
                    loc = known_loc if known_loc is not None else api.location(pid)
                    if not theme_matches(theme, loc):
                        s["wrong_place"].append((pid, loc or "no location"))
                        if seen is not None:
                            db.execute("DELETE FROM images WHERE id=?", (seen["id"],))
                        user = photo.get("user") or {}
                        insert(db, {"source": "unsplash", "source_id": pid, "photographer": user.get("name"),
                                    "photographer_url": (user.get("links") or {}).get("html"),
                                    "page_url": (photo.get("links") or {}).get("html"),
                                    "alt_text": photo.get("alt_description"), "query": opts.query,
                                    "width": w, "height": h, "downloaded_at": now(), "status": "rejected",
                                    "reject_reason": f"not in theme {theme['id']}", "location": loc or None,
                                    "theme": theme["id"]})
                        db.commit()
                        continue
                    if not api.can_call():
                        raise RateLimited(f"Stopping: only {api.remaining} API requests left this hour.")
                if seen is not None:
                    db.execute("DELETE FROM images WHERE id=?", (seen["id"],))
                handle(db, api, photo, folder, today, opts, s, loc)
            page += 1
        else:
            stop_reason = f"saved {opts.count}"
    except RateLimited as e:
        stop_reason = str(e)
    db.commit()
    report_fetch(s, api, stop_reason, folder)


def handle(db, api: Unsplash, photo: dict, folder: Path, today: str, opts, s: dict, location: str = "") -> None:
    pid = photo["id"]
    dest = folder / f"{today}_unsplash_{pid}.jpg"
    user = photo.get("user") or {}
    base = {"source": "unsplash", "source_id": pid, "photographer": user.get("name"),
            "photographer_url": (user.get("links") or {}).get("html"), "page_url": (photo.get("links") or {}).get("html"),
            "alt_text": photo.get("alt_description"), "query": opts.query, "width": photo.get("width"),
            "height": photo.get("height"), "downloaded_at": now(), "location": location or None,
            "theme": opts.theme or None}
    api.download(photo, dest)

    def reject(reason: str, extra: dict | None = None):
        dest.unlink(missing_ok=True)
        insert(db, {**base, **(extra or {}), "status": "rejected", "reject_reason": reason, "file_path": None})

    try:
        digest = sha256_of(dest)
        im = open_image(dest)
    except InspoError as e:
        s["unreadable"] += 1
        print(f"  rejected {pid}: {e}")
        reject("unreadable")
        return
    exact = db.execute("SELECT * FROM images WHERE sha256=?", (digest,)).fetchone()
    if exact:
        s["exact"].append((pid, describe(exact)))
        reject("exact duplicate", {"sha256": digest, "matched_id": exact["id"]})
        return
    ph = phash_of(im)
    near = find_near(db, ph, opts.threshold)
    if near:
        row, d = near
        s["near"].append((pid, describe(row), d))
        reject("near duplicate", {"sha256": digest, "phash": ph, "matched_id": row["id"]})
        return
    q = quality(im)
    problems = quality_problems(q, opts)
    if problems:
        s["quality"].append((pid, "; ".join(problems)))
        reject("quality: " + problems[0].split(" (")[0], {"sha256": digest, "phash": ph, **q})
        return
    st = dest.stat()
    insert(db, {**base, "status": "staging", "file_path": str(dest), "file_mtime": st.st_mtime, "file_size": st.st_size,
                "width": im.width, "height": im.height, "sha256": digest, "phash": ph, **q})
    db.commit()
    s["saved"].append((dest.name, base["photographer"], q))


def insert(db: sqlite3.Connection, fields: dict) -> None:
    cols = ", ".join(fields)
    db.execute(f"INSERT INTO images ({cols}) VALUES ({', '.join('?' * len(fields))})", tuple(fields.values()))


def report_fetch(s: dict, api: Unsplash, stop_reason: str | None, folder: Path) -> None:
    print()
    print(f"Saved to staging: {len(s['saved'])}   ({folder})")
    for name, who, q in s["saved"]:
        print(f"  {name}  sharpness {q['sharpness']:.0f}, colour {q['colourfulness']:.0f}, contrast {q['contrast']:.0f}"
              f"  - Photo by {who} on Unsplash")
    print(f"Skipped, already in the database (by id): {s['skipped_id']}")
    print(f"Skipped before download: {s['too_small']} too small, {s['wrong_orientation']} wrong orientation")
    if s["wrong_place"]:
        print(f"Skipped, not tagged as the theme's place on Unsplash: {len(s['wrong_place'])}")
        for pid, loc in s["wrong_place"]:
            print(f"  {pid}: {loc}")
    print(f"Rejected as exact duplicates: {len(s['exact'])}")
    for pid, match in s["exact"]:
        print(f"  {pid} = {match}")
    print(f"Rejected as near-duplicates: {len(s['near'])}")
    for pid, match, d in s["near"]:
        print(f"  {pid} ~ {match}, distance {d}")
    print(f"Rejected on quality: {len(s['quality'])}")
    for pid, why in s["quality"]:
        print(f"  {pid}: {why}")
    if s["unreadable"]:
        print(f"Rejected as unreadable: {s['unreadable']}")
    left = "unknown" if api.remaining is None else str(api.remaining)
    print(f"API requests used this run: {api.used}; remaining this hour: {left}"
          + (f" of {api.limit}" if api.limit else ""))
    if stop_reason:
        print(f"Stopped: {stop_reason}")


# ---------------------------------------------------------------- curation

def staged_folder(day: str | None) -> Path:
    if day:
        return STAGING / day
    days = sorted(p for p in STAGING.glob("????-??-??") if p.is_dir()) if STAGING.exists() else []
    if not days:
        raise InspoError("Nothing has been staged yet.")
    return days[-1]


def reference_images(cfg: dict) -> list[Path]:
    out = []
    for d in sorted(p for p in cfg["references_dir"].iterdir() if p.is_dir() and p.name[:3].isdigit()):
        for rel in cfg["reference_files"]:
            if (d / rel).exists():
                out.append(d / rel)
                break
    return out


def previews(db: sqlite3.Connection, cfg: dict, day: str | None) -> None:
    """Small copies of the staged photos and one sheet of your paintings, for Claude to look at."""
    folder = staged_folder(day)
    out = folder / "_previews"
    out.mkdir(exist_ok=True)
    staged = [r for r in db.execute("SELECT * FROM images WHERE status='staging' ORDER BY id")
              if r["file_path"] and Path(r["file_path"]).parent == folder and Path(r["file_path"]).exists()]
    for r in staged:
        im = open_image(Path(r["file_path"]))
        im.thumbnail((1280, 1280), Image.LANCZOS)
        im.save(out / Path(r["file_path"]).name, quality=85)
    refs = reference_images(cfg)
    sheet = None
    if refs:
        cols, tw, th, lab = 4, 400, 300, 22
        rows = (len(refs) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * tw, rows * (th + lab)), "white")
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.load_default()
        for i, p in enumerate(refs):
            im = open_image(p)
            im.thumbnail((tw - 8, th - 8), Image.LANCZOS)
            x, y = (i % cols) * tw, (i // cols) * (th + lab)
            sheet.paste(im, (x + (tw - im.width) // 2, y + (th - im.height) // 2))
            draw.text((x + 6, y + th + 3), p.parents[1].name, fill="black", font=font)
        sheet.save(out / "references.jpg", quality=85)
    print(f"Previews of {len(staged)} staged photos in {out}")
    for r in staged:
        print(f"  {Path(r['file_path']).name}  sharpness {r['sharpness']:.0f}, colour {r['colourfulness']:.0f}, "
              f"contrast {r['contrast']:.0f}  \"{r['alt_text'] or ''}\"  - Photo by {r['photographer']} on Unsplash")
    if sheet:
        print(f"Your {len(refs)} paintings: {out / 'references.jpg'}")


def curate(db: sqlite3.Connection, cfg: dict, scores_path: Path, keep_score: int) -> None:
    """Apply Claude's scores: keep_score+ move into photos\\ with a licence .json, the rest to rejected\\."""
    try:
        scores = json.loads(scores_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise InspoError(f"Couldn't read the scores file {scores_path}: {e}")
    if isinstance(scores, dict):
        scores = scores.get("scores", [])
    plan = []
    for item in scores:
        name = Path(str(item.get("file", ""))).name
        row = next((r for r in db.execute("SELECT * FROM images WHERE status='staging'")
                    if r["file_path"] and Path(r["file_path"]).name == name), None)
        if row is None:
            raise InspoError(f"{name} isn't a staged photo in the database.")
        try:
            score = int(item["score"])
        except (KeyError, TypeError, ValueError):
            raise InspoError(f"{name}: score must be a whole number 1-10.")
        if not Path(row["file_path"]).exists():
            raise InspoError(f"{name} is in the database but its file is gone: {row['file_path']}")
        plan.append((row, score, str(item.get("note", "")).strip(), str(item.get("closest", "")).strip()))
    photos = cfg["photos_dir"]

    def home(row) -> Path:   # a themed photo goes in its theme folder, photos\<theme id>\
        return photos / row["theme"] if row["theme"] else photos

    clashes = [r["file_path"] for r, sc, _, _ in plan if sc >= keep_score
               and ((home(r) / Path(r["file_path"]).name).exists()
                    or (home(r) / Path(r["file_path"]).with_suffix(".json").name).exists())]
    if clashes:
        raise InspoError("Not curating: these names already exist in the photos folder (nothing was moved):\n  "
                         + "\n  ".join(Path(c).name for c in clashes))
    kept = []
    for row, score, note, closest in plan:
        src = Path(row["file_path"])
        if score >= keep_score:
            home(row).mkdir(exist_ok=True)
            dest = home(row) / src.name
            shutil.move(str(src), str(dest))
            # the licence .json makes the painting pipeline record it as a licensed photo, not your own;
            # the photographer and page are kept in inspo.db
            side = {"source": "unsplash", "licence": LICENCE}
            if row["theme"]:
                t = load_theme(cfg, row["theme"])
                side.update(theme=t["id"], location=f"{', '.join(t['places'])} ({row['location']})")
            dest.with_suffix(".json").write_text(json.dumps(side, indent=2), encoding="utf-8")
            st = dest.stat()
            set_fields(db, row["id"], {"status": "kept", "file_path": str(dest), "file_mtime": st.st_mtime,
                                       "file_size": st.st_size, "curation_score": score, "curation_note": note,
                                       "closest_print": closest})
            kept.append((score, dest.name, note, closest, row["photographer"], row["page_url"]))
        else:
            rej = src.parent / "rejected"
            rej.mkdir(exist_ok=True)
            dest = rej / src.name
            shutil.move(str(src), str(dest))
            set_fields(db, row["id"], {"status": "rejected", "file_path": str(dest), "curation_score": score,
                                       "curation_note": note, "closest_print": closest,
                                       "reject_reason": "curation"})
        db.commit()
    rejected = len(plan) - len(kept)
    print(f"Curated {len(plan)}: {len(kept)} kept in {photos} (themed ones in their theme folder), {rejected} moved to rejected\\.")
    if kept:
        print("\nShortlist:")
        for i, (score, name, note, closest, who, url) in enumerate(sorted(kept, key=lambda k: -k[0]), 1):
            print(f"{i}. {name}  score {score}/10\n   {note}\n   Closest print: {closest or '-'}\n"
                  f"   Photo by {who} on Unsplash ({url})")


# ---------------------------------------------------------------- used for prints

def find_row(db: sqlite3.Connection, cfg: dict, ref: str):
    if ":" in ref and not Path(ref).drive and ref.split(":", 1)[0] in ("unsplash", "local"):
        src, sid = ref.split(":", 1)
        row = db.execute("SELECT * FROM images WHERE source=? AND source_id=?", (src, sid)).fetchone()
    else:
        name = Path(ref).name
        rows = [r for r in db.execute("SELECT * FROM images WHERE file_path IS NOT NULL AND status='kept'")
                if Path(r["file_path"]).name.lower() == name.lower()
                and (Path(ref).name == ref or same_path(r["file_path"], Path(ref)))]
        if len(rows) > 1:
            raise InspoError(f"More than one photo is called {name}; give the full path instead.")
        row = rows[0] if rows else None
    if row is None:
        raise InspoError(f"No photo matching {ref} in the database. Run --scan if you've just added it.")
    return row


def mark_used(db: sqlite3.Connection, cfg: dict, ref: str, print_name: str) -> None:
    scan(db, cfg, quiet=True)
    row = find_row(db, cfg, ref)
    if row["used"]:
        raise InspoError(f"{Path(row['file_path']).name} is already marked used (for {row['print_name']}, {row['used_at']}).")
    src = Path(row["file_path"])
    if row["status"] != "kept" or not src.exists():
        raise InspoError(f"{src.name} isn't in the photos folder (status {row['status']}).")
    if not src.resolve().is_relative_to(cfg["photos_dir"].resolve()):
        raise InspoError(f"{src} isn't inside the photos folder.")
    today = date.today().isoformat()
    dest = src.with_name(f"USED-{today}_{src.name}")
    side, side_dest = src.with_suffix(".json"), dest.with_suffix(".json")
    if dest.exists() or (side.exists() and side_dest.exists()):
        raise InspoError(f"{dest.name} already exists; nothing renamed.")
    src.rename(dest)
    if side.exists():
        side.rename(side_dest)
    st = dest.stat()
    set_fields(db, row["id"], {"file_path": str(dest), "file_mtime": st.st_mtime, "used": 1, "used_at": today,
                               "print_name": print_name})
    db.commit()
    log = cfg["photos_dir"] / USED_CSV
    new = not log.exists()
    with open(log, "a", newline="", encoding="utf-8-sig" if new else "utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(CSV_HEADERS)
        w.writerow([today, print_name, dest.name, row["source"], row["photographer"] or "", row["page_url"] or ""])
    print(f"Marked used for \"{print_name}\": {src.name} -> {dest.name}\nLogged in {log}")


def list_used(db: sqlite3.Connection) -> None:
    rows = list(db.execute("SELECT * FROM images WHERE used=1 ORDER BY used_at DESC, id DESC"))
    if not rows:
        print("No photos marked used yet.")
    for r in rows:
        print(f"{r['used_at']}  {r['print_name']}  {r['file_path']}")


def list_unused(db: sqlite3.Connection) -> None:
    rows = list(db.execute("SELECT * FROM images WHERE status='kept' AND used=0 "
                           "ORDER BY COALESCE(downloaded_at, '') DESC, id DESC"))
    if not rows:
        print("No unused photos.")
    for r in rows:
        credit = f"  - Photo by {r['photographer']} on Unsplash" if r["source"] == "unsplash" else ""
        print(f"{r['file_path']}{credit}")


# ---------------------------------------------------------------- report

def report(db: sqlite3.Connection) -> None:
    def q(sql, *a):
        return list(db.execute(sql, a))

    print("By source:")
    for r in q("SELECT source, COUNT(*) n FROM images GROUP BY source"):
        print(f"  {r['source']}: {r['n']}")
    print("By status:")
    for r in q("SELECT status, COUNT(*) n FROM images GROUP BY status ORDER BY n DESC"):
        print(f"  {r['status']}: {r['n']}")
    used = q("SELECT SUM(used) u, SUM(CASE WHEN status='kept' AND used=0 THEN 1 ELSE 0 END) un FROM images")[0]
    print(f"Used for prints: {used['u'] or 0}   kept and unused: {used['un'] or 0}")
    print("Unsplash photos per search:")
    for r in q("SELECT query, COUNT(*) n, SUM(status='kept') k FROM images WHERE source='unsplash' "
               "GROUP BY query ORDER BY n DESC"):
        print(f"  \"{r['query']}\": {r['n']} seen, {r['k'] or 0} kept")
    print("Unsplash photos per theme:")
    for r in q("SELECT theme, COUNT(*) n, SUM(status='kept') k, SUM(reject_reason LIKE 'not in theme%') w "
               "FROM images WHERE source='unsplash' AND theme IS NOT NULL GROUP BY theme"):
        print(f"  {r['theme']}: {r['n']} checked, {r['w'] or 0} wrong place, {r['k'] or 0} kept")
    print("Rejections by reason:")
    for r in q("SELECT reject_reason, COUNT(*) n FROM images WHERE status='rejected' GROUP BY reject_reason ORDER BY n DESC"):
        print(f"  {r['reject_reason']}: {r['n']}")
    print("10 most recent Unsplash photos:")
    for r in q("SELECT * FROM images WHERE source='unsplash' ORDER BY downloaded_at DESC, id DESC LIMIT 10"):
        score = f", score {r['curation_score']}" if r["curation_score"] is not None else ""
        print(f"  {r['downloaded_at'][:10]}  {r['source_id']}  {r['status']}{score}  "
              f"- Photo by {r['photographer']} on Unsplash ({r['page_url']})")


# ---------------------------------------------------------------- command line

def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        cfg = load_config()
        d = cfg["defaults"]
        ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
        ap.add_argument("query", nargs="?", help="Unsplash search, e.g. \"mountain sunset\"")
        ap.add_argument("--count", type=int, default=d["count"], help="new photos to stage")
        ap.add_argument("--theme", help="a theme id from sources/themes.toml, e.g. lake-district")
        ap.add_argument("--orientation", choices=["landscape", "portrait", "squarish", "any"], default=d["orientation"])
        ap.add_argument("--min-long-edge", type=int, default=d["min_long_edge"], help="pixels on the long edge")
        ap.add_argument("--threshold", type=int, default=d["threshold"], help="pHash distance counted as a near-duplicate")
        ap.add_argument("--min-sharpness", type=float, default=d["min_sharpness"])
        ap.add_argument("--min-colourfulness", type=float, default=d["min_colourfulness"])
        ap.add_argument("--min-contrast", type=float, default=d["min_contrast"])
        ap.add_argument("--scan", action="store_true", help="fingerprint photos\\ (read-only)")
        ap.add_argument("--previews", nargs="?", const="", metavar="YYYY-MM-DD", help="previews for curation")
        ap.add_argument("--curate", type=Path, metavar="SCORES.json", help="apply curation scores")
        ap.add_argument("--keep-score", type=int, default=d["keep_score"])
        ap.add_argument("--mark-used", metavar="FILE", help="file name, path or unsplash:id")
        ap.add_argument("--print", dest="print_name", metavar="NAME", help="print name for --mark-used")
        ap.add_argument("--report", action="store_true")
        ap.add_argument("--list-unused", action="store_true")
        ap.add_argument("--list-used", action="store_true")
        opts = ap.parse_args()
        db = connect()
        if opts.scan:
            scan(db, cfg)
        elif opts.previews is not None:
            previews(db, cfg, opts.previews or None)
        elif opts.curate:
            curate(db, cfg, opts.curate, opts.keep_score)
        elif opts.mark_used:
            if not opts.print_name:
                raise InspoError("--mark-used needs --print \"<print name>\".")
            mark_used(db, cfg, opts.mark_used, opts.print_name)
        elif opts.report:
            report(db)
        elif opts.list_unused:
            list_unused(db)
        elif opts.list_used:
            list_used(db)
        elif opts.query:
            if opts.count < 1:
                raise InspoError("--count must be at least 1.")
            opts.theme_def = load_theme(cfg, opts.theme) if opts.theme else None
            fetch(db, cfg, opts)
        else:
            ap.print_help()
        return 0
    except InspoError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
