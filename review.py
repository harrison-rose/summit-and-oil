"""The review page: pick painting keepers and approve listings, in your browser.

    python review.py              start the page and open it in your browser
    python review.py --no-open    start it without opening a browser

Three tabs, each split into TO REVIEW and ACCEPTED:
  Rooms      room images for the listing photos: accept, decline, drag the frame to fix it, or leave
             a comment for Claude. Candidates from generate_rooms.py show here too.
  Paintings  candidates in designs/_candidates/<batch>/. Keep moves a painting into inbox/ (ACCEPTED).
  Listings   designs with status 'processed' (TO REVIEW) and approved / on Etsy (ACCEPTED): images,
             title, tags and description. Edit the text (checked as you type), rewrite it, Approve.
Declining anything sends it to the Windows Recycle Bin (restore a mis-click from there).

The page only listens on this PC (127.0.0.1). Stop it with Ctrl+C.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from pipeline import ROOT, load_config
from pipeline import index as IX
from pipeline.etsy import is_ready as etsy_ready
from pipeline.etsy import set_section
from pipeline.themes import generic_sections, load_themes, save_section, section_for, theme_for
from pipeline import room_review as RR
from pipeline import rooms as ROOMS
from pipeline.listing_text import check_design, format_listing, parse, source_type_for
from pipeline.trash import recycle

PAGE = ROOT / "pipeline" / "review_page.html"
DESIGNS = IX.DESIGNS_DIR
INBOX = ROOT / "inbox"
PHOTOS = ROOT / "photos"     # your reference photos, waiting to be painted
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
TOKEN = secrets.token_urlsafe(24)       # every action must carry it: other websites can't press buttons


# ---------- background jobs (process the inbox, rewrite text) ----------

class Job:
    """Long commands run one at a time in the background, in the order asked for; output is shown on the page.
    Asking while one runs queues it (approving several listings quickly sends them all to Etsy in turn)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.label, self.log, self.running, self.exit_code = "", "", False, None
        self.queue: list[tuple[str, list[str]]] = []
        self.current: list[str] | None = None

    def start(self, label: str, args: list[str]) -> str:
        """Returns "started", "queued", or "already" (the same command is running or waiting)."""
        with self.lock:
            if self.running:
                if self.current == args or any(a == args for _, a in self.queue):
                    return "already"
                self.queue.append((label, args))
                return "queued"
            self.label, self.log, self.running, self.exit_code, self.current = label, "", True, 0, args
        threading.Thread(target=self._run_all, args=(args,), daemon=True).start()
        return "started"

    def _run_all(self, args: list[str]) -> None:
        done = 0
        while True:
            code = self._run(args)
            done += 1
            with self.lock:
                self.exit_code = max(self.exit_code or 0, code)
                if not self.queue:
                    if done > 1:
                        self.label = f"{done} jobs"
                    self.running, self.current = False, None
                    return
                self.label, args = self.queue.pop(0)
                self.current = args
                self.log += f"\n---------- {self.label} ----------\n"

    def _run(self, args: list[str]) -> int:
        try:
            proc = subprocess.Popen([sys.executable, *args], cwd=ROOT, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                    env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8",
                                         "PYTHONUNBUFFERED": "1"})
            for line in proc.stdout:
                self.log += line
            return proc.wait()
        except OSError as e:
            self.log += f"\nCould not start: {e}"
            return 1

    def state(self) -> dict:
        return {"label": self.label, "log": self.log[-6000:], "running": self.running, "exit_code": self.exit_code,
                "queued": [label for label, _ in self.queue]}


JOB = Job()


def resume_unsent(cfg: dict) -> list[str]:
    """Queue every design that was approved but never reached Etsy (status still 'approved'), for example
    because the review page was closed while its sends were queued. Sending carries on from where it
    stopped (designs/NNN/etsy.json), so a half-sent design never becomes a second listing."""
    if not cfg["etsy"]["send_on_approve"] or etsy_ready(cfg):
        return []
    waiting = [r["number"] for r in IX.read_rows(DESIGNS) if r["status"] == "approved"]
    for number in waiting:
        JOB.start(f"Sending design {number} to Etsy", ["send_to_etsy.py", number])
    return waiting


# ---------- reading the queues ----------

def _etsy_progress(design: Path) -> dict:
    p = design / "etsy.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


def listing_state(design: Path, row: dict, cfg: dict) -> dict:
    text_path = design / "listing.md"
    stype = row.get("source_type") or source_type_for(design)
    listing = parse(text_path.read_text(encoding="utf-8")) if text_path.exists() else None
    images = sorted((design / "listing-images").glob("*.jpg"))
    return {
        "number": row["number"], "name": row["name"], "status": row["status"], "date": row["date"],
        "notes": row["notes"], "source_type": stype, "folder": design.name, "etsy_url": row["etsy_url"],
        "images": [f"/file/{design.name}/listing-images/{p.name}" for p in images],
        "video": (f"/file/{design.name}/listing-images/video-etsy.mp4"
                  if (design / "listing-images" / "video-etsy.mp4").exists() else None),
        "video_on_etsy": bool(_etsy_progress(design).get("video_id")),
        "has_text": listing is not None,
        "title": listing["title"] if listing else "", "tags": listing["tags"] if listing else [],
        "description": listing["description"] if listing else "",
        "problems": check_design(text_path.read_text(encoding="utf-8"), design, cfg) if listing else ["no listing.md yet"],
        "section": section_for(design),
        "both": (design / "source" / "other" / "original.png").exists(),
        "theme": (theme_for(design).collection if theme_for(design) else ""),
    }


def section_names(cfg: dict) -> list[str]:
    """Every section a design can go in: the generic ones, then each theme's."""
    names = [g["name"] for g in generic_sections(cfg)]
    return names + [t.section for t in load_themes().values() if t.section not in names]


def change_section(number: str, section: str, cfg: dict) -> str:
    """Record a design's section and, if it's already on Etsy, file the listing there now."""
    design = IX.find_design(number, DESIGNS)
    if design is None:
        raise ValueError("no such design")
    if section not in section_names(cfg):
        raise ValueError(f"unknown section {section}")
    save_section(design, section, "chosen on the review page")
    if not _etsy_progress(design).get("listing_id"):
        return f"{design.name[:3]}: section {section} (filed on Etsy when approved)"
    set_section(design, cfg, log=lambda *_: None)
    return f"{design.name[:3]}: moved to {section} on Etsy"


def candidate_batches() -> list[dict]:
    batches = []
    cands_dir = DESIGNS / "_candidates"
    if not cands_dir.exists():
        return batches
    for batch in sorted((p for p in cands_dir.iterdir() if p.is_dir()), reverse=True):
        cands = []
        for img in sorted(p for p in batch.iterdir() if p.suffix.lower() in IMAGE_EXTS):
            prov_path = img.with_suffix(".json")
            prov = {}
            if prov_path.exists():
                try:
                    prov = json.loads(prov_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    prov = {"error": "provenance.json could not be read"}
            cands.append({"id": img.name, "url": f"/file/_candidates/{batch.name}/{img.name}", "provenance": prov})
        kept = json.loads((batch / "kept.json").read_text(encoding="utf-8")) if (batch / "kept.json").exists() else []
        batches.append({"name": batch.name, "candidates": cands, "kept": kept})
    return batches


def state(cfg: dict) -> dict:
    rows = IX.read_rows(DESIGNS)
    listings = []
    for row in rows:
        design = IX.find_design(row["number"], DESIGNS)
        if design is not None:
            listings.append(listing_state(design, row, cfg))
    counts = {s: sum(r["status"] == s for r in rows) for s in IX.STATUSES}
    inbox = sorted(p.name for p in INBOX.glob("*") if p.suffix.lower() in IMAGE_EXTS | {".jfif"})
    photos = sorted(p.name for p in PHOTOS.glob("*") if p.suffix.lower() in IMAGE_EXTS | {".jfif"})
    return {"listings": listings, "batches": candidate_batches(), "counts": counts, "inbox": inbox, "photos": photos,
            "sections": section_names(cfg),
            "rooms": RR.rooms_state(cfg),
            "job": JOB.state(), "rules": {k: cfg["listing"][k] for k in ("title_max", "tag_count", "tag_max")}}


# ---------- actions ----------

def unique_inbox_name(stem: str, suffix: str) -> Path:
    stem = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-") or "painting"
    path, n = INBOX / f"{stem}{suffix}", 2
    while path.exists() or path.with_suffix(".json").exists():
        path, n = INBOX / f"{stem}-{n}{suffix}", n + 1
    return path


def keep_candidate(batch_name: str, cand_id: str) -> str:
    batch = safe_child(DESIGNS / "_candidates", batch_name)
    img = safe_child(batch, cand_id)
    if not img.exists():
        raise ValueError("that painting is no longer there")
    prov_path = img.with_suffix(".json")
    prov = json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.exists() else {}
    name = prov.get("name") or f"{batch.name}-{img.stem}"
    INBOX.mkdir(exist_ok=True)
    dest = unique_inbox_name(name, img.suffix.lower())
    shutil.move(img, dest)
    if prov_path.exists():
        shutil.move(prov_path, dest.with_suffix(".json"))     # process.py reads this as the provenance
    kept_path = batch / "kept.json"
    kept = json.loads(kept_path.read_text(encoding="utf-8")) if kept_path.exists() else []
    kept.append({"id": cand_id, "inbox": dest.name})
    kept_path.write_text(json.dumps(kept, indent=2), encoding="utf-8")
    return dest.name


def finish_batch(batch_name: str) -> int:
    """Decline the rest of a painting batch: the whole folder goes to the Recycle Bin."""
    batch = safe_child(DESIGNS / "_candidates", batch_name)
    left = sum(1 for p in batch.iterdir() if p.suffix.lower() in IMAGE_EXTS)
    recycle(batch)
    return left


def decline_painting(batch_name: str, cand_id: str) -> None:
    batch = safe_child(DESIGNS / "_candidates", batch_name)
    img = safe_child(batch, cand_id)
    if not img.exists():
        raise ValueError("that painting is no longer there")
    recycle(img, img.with_suffix(".json"))


def decline_listing(number: str) -> str:
    """The design folder to the Recycle Bin and its index.csv row removed. Returns its old status."""
    row = next((r for r in IX.read_rows(DESIGNS) if r["number"] == f"{int(number):03d}"), None)
    design = IX.find_design(number, DESIGNS)
    if row is None and design is None:
        raise ValueError(f"no design {number}")
    if design is not None:
        recycle(design)
    IX.delete_row(number, DESIGNS)
    return row["status"] if row else ""


def save_listing(number: str, data: dict, cfg: dict) -> list[str]:
    design = IX.find_design(number, DESIGNS)
    if design is None:
        raise ValueError(f"no design {number}")
    tags = [t.strip() for t in data.get("tags", []) if t.strip()]
    text = format_listing(data.get("title", ""), tags, data.get("description", ""))
    (design / "listing.md").write_text(text, encoding="utf-8")
    return check_design(text, design, cfg)


def safe_child(base: Path, name: str) -> Path:
    """base/name, refusing anything that would step outside base."""
    path = (base / name).resolve()
    if base.resolve() not in path.parents:
        raise ValueError("bad path")
    return path


# ---------- the web server ----------

class Handler(BaseHTTPRequestHandler):
    cfg: dict = {}

    def log_message(self, fmt, *args):      # keep the terminal quiet
        pass

    def send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data, code: int = 200) -> None:
        self.send(code, json.dumps(data).encode(), "application/json")

    def do_GET(self):
        url = urlparse(self.path)
        path = unquote(url.path)
        if path == "/":
            html = PAGE.read_text(encoding="utf-8").replace("{{TOKEN}}", TOKEN)
            return self.send(200, html.encode(), "text/html; charset=utf-8")
        if path == "/api/state":
            return self.send_json(state(load_config()))
        if path.startswith(("/file/", "/font/", "/rooms/", "/inbox/")):
            base = {"file": DESIGNS, "font": ROOT / "assets" / "fonts", "rooms": ROOMS.ROOMS_DIR,
                    "inbox": INBOX}[path.split("/")[1]]
            try:
                f = safe_child(base, path.split("/", 2)[2])
            except ValueError:
                return self.send(404, b"not found", "text/plain")
            if not f.is_file() or f.suffix.lower() not in IMAGE_EXTS | {".ttf", ".mp4"}:
                return self.send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            return self.send(200, f.read_bytes(), ctype, {"Cache-Control": "max-age=60"})
        return self.send(404, b"not found", "text/plain")

    def do_POST(self):
        if self.headers.get("X-Review-Token") != TOKEN:
            return self.send_json({"error": "missing or wrong token: reload the page"}, 403)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            return self.send_json({"error": "bad request"}, 400)
        cfg = load_config()
        path = urlparse(self.path).path
        try:
            m = re.fullmatch(r"/api/listing/(\d+)/(save|check|approve|decline|reopen|rewrite|section)", path)
            if m:
                number, action = m.groups()
                if action == "section":
                    return self.send_json({"ok": True, "message": change_section(number, data.get("section", ""), cfg)})
                if action == "check":
                    design = IX.find_design(number, DESIGNS)
                    tags = [t for t in data.get("tags", []) if t.strip()]
                    text = format_listing(data.get("title", ""), tags, data.get("description", ""))
                    return self.send_json({"problems": check_design(text, design, cfg)})
                if action == "save":
                    return self.send_json({"problems": save_listing(number, data, cfg)})
                if action == "approve":
                    problems = save_listing(number, data, cfg)
                    if problems:
                        return self.send_json({"problems": problems, "error": "fix the problems before approving"}, 400)
                    row = next(r for r in IX.read_rows(DESIGNS) if r["number"] == f"{int(number):03d}")
                    if row["status"] not in ("draft", "listed"):         # already on Etsy: just keep the text
                        IX.update_row(number, DESIGNS, status="approved")
                    if not cfg["etsy"]["send_on_approve"] or row["status"] in ("draft", "listed"):
                        return self.send_json({"ok": True, "etsy": ""})
                    missing = etsy_ready(cfg)
                    if missing:
                        return self.send_json({"ok": True, "etsy": f"Not sent to Etsy: {missing}"})
                    how = JOB.start(f"Sending design {number} to Etsy", ["send_to_etsy.py", number])
                    return self.send_json({"ok": True, "etsy": "Queued: sends to Etsy after the current job"
                                           if how == "queued" else "Sending to Etsy ..."})
                if action == "decline":
                    return self.send_json({"ok": True, "status": decline_listing(number)})
                if action == "reopen":
                    IX.update_row(number, DESIGNS, status="processed")
                    return self.send_json({"ok": True})
                if action == "rewrite":
                    JOB.start(f"Rewriting the text of design {number}", ["process.py", "--text", number]); ok = True
                    return self.send_json({"ok": ok, "error": None})
            if path == "/api/revise":
                change = str(data.get("change") or "").strip()
                if not change or len(change) > 4000:
                    raise ValueError("write what to change (up to 4000 characters)")
                if data.get("number"):
                    number = f"{int(data['number']):03d}"
                    if IX.find_design(number, DESIGNS) is None:
                        raise ValueError(f"no design {number}")
                    target, what = number, f"design {number}"
                else:
                    batch = safe_child(DESIGNS / "_candidates", str(data.get("batch") or ""))
                    if data.get("id"):
                        img = safe_child(batch, str(data["id"]))
                        if not img.exists():
                            raise ValueError("that painting is no longer there")
                        target, what = str(img), f"{batch.name} {img.stem}"
                    else:
                        target, what = str(batch), f"all of {batch.name}"
                strength = str(data.get("strength") or "medium")
                if strength not in ("small", "medium", "big"):
                    raise ValueError("strength must be small, medium or big")
                how = JOB.start(f"Changing {what} ({strength})",
                                ["generate_paintings.py", "--revise", target, "--change=" + change, "--strength", strength])
                return self.send_json({"ok": True, "queued": how == "queued"})
            if path == "/api/paint-photos":
                JOB.start("Painting your photos", ["generate_paintings.py", "--photos"])
                return self.send_json({"ok": True, "error": None})
            if path == "/api/resume-sends":
                return self.send_json({"ok": True, "numbers": resume_unsent(load_config())})
            if path == "/api/process":
                JOB.start("Processing the inbox", ["process.py"]); ok = True
                return self.send_json({"ok": ok, "error": None})
            if path == "/api/candidate/decline":
                decline_painting(data["batch"], data["id"])
                return self.send_json({"ok": True})
            m = re.fullmatch(r"/api/room/(accept|unaccept|decline|placement|comment|redo|decor-ok|decor-check|fix|fix-all|use-fix|discard-fix)", path)
            if m:
                action = m.group(1)
                if action == "redo":
                    numbers = [f"{int(n):03d}" for n in data.get("numbers", [])]
                    for n in numbers:
                        JOB.start(f"Rebuilding design {n} with its rooms", ["process.py", "--redo", n])
                    return self.send_json({"ok": True, "count": len(numbers)})
                if data.get("batch"):                       # a candidate, not yet in the library
                    batch, n = str(data["batch"]), int(data["n"])
                    if action == "accept":
                        how = JOB.start(f"Adding room {batch} #{n}", ["generate_rooms.py", "--accept", batch, str(n), "--reviewed"])
                        return self.send_json({"ok": True, "queued": how == "queued"})
                    if action == "decline":
                        RR.decline_candidate(batch, n)
                        return self.send_json({"ok": True})
                    raise ValueError("accept or decline a candidate first")
                room_id = str(data.get("id") or "")
                if action == "fix-all":
                    how = JOB.start("Fixing every flagged room (Claude + ComfyUI)", ["generate_rooms.py", "--fix"])
                    return self.send_json({"ok": True, "queued": how == "queued"})
                if action == "fix":
                    ROOMS.get_room(room_id)
                    how = JOB.start(f"Fixing {room_id} (Claude + ComfyUI)", ["generate_rooms.py", "--fix", room_id])
                    return self.send_json({"ok": True, "queued": how == "queued"})
                if action in ("use-fix", "discard-fix"):
                    from pipeline import room_fix
                    if action == "discard-fix":
                        room_fix.discard_fix(room_id)
                        return self.send_json({"ok": True})
                    return self.send_json({"ok": True, "used_by": room_fix.use_fix(room_id)})
                if action == "decor-ok":
                    from pipeline import decor_check
                    decor_check.mark_ok(room_id)
                    return self.send_json({"ok": True})
                if action == "decor-check":
                    ROOMS.get_room(room_id)
                    how = JOB.start(f"Decor check on {room_id}", ["generate_rooms.py", "--decor-check", room_id])
                    return self.send_json({"ok": True, "queued": how == "queued"})
                if action == "accept":
                    RR.accept_library_room(room_id)
                    return self.send_json({"ok": True})
                if action == "unaccept":
                    RR.unaccept_library_room(room_id)
                    return self.send_json({"ok": True})
                if action == "decline":
                    return self.send_json({"ok": True, "used_by": RR.decline_library_room(room_id)})
                if action == "placement":
                    checks = RR.set_placement(room_id, data.get("orientation", ""), data["x"], data["y"], data["w"], cfg)
                    return self.send_json({"ok": True, "checks": checks, "used_by": RR.designs_using(room_id)})
                if action == "comment":
                    RR.set_comment(room_id, data.get("comment", ""))
                    return self.send_json({"ok": True})
            if path == "/api/candidate/keep":
                return self.send_json({"ok": True, "inbox": keep_candidate(data["batch"], data["id"])})
            if path == "/api/batch/finish":
                return self.send_json({"ok": True, "deleted": finish_batch(data["batch"])})
        except (ValueError, KeyError, OSError) as e:
            return self.send_json({"error": str(e)}, 400)
        return self.send_json({"error": "unknown action"}, 404)


class QuietServer(ThreadingHTTPServer):
    """Don't print a traceback when the browser drops a request (a reload, a closed tab, an image
    it stopped loading): Windows reports that as WinError 10053/10054 and it is harmless."""

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true", help="don't open the browser")
    args = ap.parse_args()
    try:
        server = QuietServer(("127.0.0.1", args.port), Handler)
    except OSError:
        print(f"Port {args.port} is busy: is the review page already running? Try --port {args.port + 1}")
        return 1
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Review page: {url}\nLeave this window open while you review. Stop with Ctrl+C.")
    resumed = resume_unsent(load_config())
    if resumed:
        print(f"Resuming {len(resumed)} approved design{'s' if len(resumed) > 1 else ''} that weren't sent to Etsy: "
              f"{', '.join(resumed)}. Keep this window open until they're sent.")
    if not args.no_open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
