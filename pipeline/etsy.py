"""Etsy Open API v3: sign in, find the shop's settings, and send a design as a draft listing.

Secrets live outside git: the app's keystring and shared secret in .env (ETSY_KEYSTRING,
ETSY_SHARED_SECRET), the sign-in tokens in .etsy-tokens.json. Shop settings (shop, shipping
profile, processing profile, production partner, category) are found by etsy_setup.py and saved
in config.toml [etsy.shop]. Python standard library only.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import mimetypes
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from pathlib import Path

from . import CONFIG_PATH, ROOT
from .listing_text import parse
from .themes import section_for

ENV_PATH = ROOT / ".env"
TOKENS_PATH = ROOT / ".etsy-tokens.json"
SCOPES = "listings_r listings_w shops_r"
AUTHORIZE_URL = "https://www.etsy.com/oauth/connect"
NOTICE = "The term 'Etsy' is a trademark of Etsy, Inc. This application uses the Etsy API but is not endorsed or certified by Etsy, Inc."   # required by the Etsy API Terms of Use
SIZE_PROP, FRAME_PROP = 513, 514          # Etsy's ids for a listing's first and second custom variation


class EtsyError(RuntimeError):
    pass


# ---------- keys and tokens ----------

def read_env(path: Path | None = None) -> dict[str, str]:
    path = path or ENV_PATH
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
            if m and not line.lstrip().startswith("#"):
                values[m.group(1)] = m.group(2).strip('"').strip("'")
    return values


def app_keys() -> tuple[str, str]:
    env = read_env()
    key, secret = env.get("ETSY_KEYSTRING", ""), env.get("ETSY_SHARED_SECRET", "")
    if not key or not secret:
        raise EtsyError("no Etsy app keys: put ETSY_KEYSTRING and ETSY_SHARED_SECRET in .env (see README, Etsy)")
    return key, secret


def load_tokens() -> dict:
    if not TOKENS_PATH.exists():
        raise EtsyError("not signed in to Etsy: run  python etsy_setup.py")
    return json.loads(TOKENS_PATH.read_text(encoding="utf-8"))


def save_tokens(tok: dict) -> dict:
    tok = {**tok, "expires_at": time.time() + int(tok.get("expires_in", 3600)) - 60}
    TOKENS_PATH.write_text(json.dumps(tok, indent=2), encoding="utf-8")
    return tok


def is_ready(cfg: dict) -> str:
    """'' when sending to Etsy is set up, else what is missing."""
    try:
        app_keys()
        load_tokens()
    except EtsyError as e:
        return str(e)
    if not cfg.get("etsy", {}).get("shop", {}).get("shop_id"):
        return "Etsy shop settings not found yet: run  python etsy_setup.py"
    return ""


# ---------- signing in (OAuth 2 with PKCE) ----------

def sign_in(cfg: dict, timeout: int = 300) -> dict:
    """Open Etsy's sign-in page in the browser, catch the answer on localhost, save the tokens."""
    key, _secret = app_keys()
    redirect = cfg["etsy"]["redirect_uri"]
    r = urllib.parse.urlparse(redirect)
    if r.hostname not in ("localhost", "127.0.0.1"):
        raise EtsyError("redirect_uri in config.toml must be on localhost")
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    url = AUTHORIZE_URL + "?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": key, "redirect_uri": redirect, "scope": SCOPES,
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})
    result: dict = {}

    class Catch(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            if u.path != r.path:
                self.send_response(404); self.end_headers(); return
            q = dict(urllib.parse.parse_qsl(u.query))
            result.update(q)
            ok = q.get("state") == state and "code" in q
            body = ("<h2>Signed in to Etsy.</h2><p>You can close this tab and go back to PowerShell.</p>" if ok else
                    f"<h2>Sign-in did not work</h2><p>{q.get('error_description') or q.get('error') or 'unexpected answer'}</p>")
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
            notice = NOTICE.replace("'", "&#39;")
            self.wfile.write(f"<html><body style='font-family:sans-serif;padding:40px'>{body}"
                             f"<p style='color:#666;font-size:12px;margin-top:40px'>{notice}</p></body></html>".encode())

    server = http.server.HTTPServer(("127.0.0.1" if r.hostname == "127.0.0.1" else "localhost", r.port or 80), Catch)
    server.timeout = 1
    print("Opening Etsy in your browser: sign in and press 'Grant access'.\n"
          f"If the browser doesn't open, paste this address into it:\n{url}\n")
    webbrowser.open(url)
    deadline = time.time() + timeout
    while not result and time.time() < deadline:
        server.handle_request()
    server.server_close()
    if not result:
        raise EtsyError("no answer from Etsy within 5 minutes")
    if result.get("state") != state:
        raise EtsyError("the sign-in answer didn't match this request (state); try again")
    if "code" not in result:
        raise EtsyError(f"Etsy refused: {result.get('error_description') or result.get('error')}")
    tok = _token_request(cfg, {"grant_type": "authorization_code", "client_id": key, "redirect_uri": redirect,
                               "code": result["code"], "code_verifier": verifier})
    return save_tokens(tok)


def _token_request(cfg: dict, form: dict) -> dict:
    req = urllib.request.Request(cfg["etsy"]["api_base"] + "/v3/public/oauth/token",
                                 data=urllib.parse.urlencode(form).encode(),
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise EtsyError(f"Etsy sign-in failed ({e.code}): {e.read().decode(errors='replace')[:300]}") from e


# ---------- API calls ----------

class Etsy:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.base = cfg["etsy"]["api_base"].rstrip("/")
        self.key, self.secret = app_keys()
        self.tok = load_tokens()

    @property
    def user_id(self) -> int:
        return int(self.tok["access_token"].split(".", 1)[0])

    def _refresh(self) -> None:
        self.tok = save_tokens(_token_request(self.cfg, {"grant_type": "refresh_token", "client_id": self.key,
                                                         "refresh_token": self.tok["refresh_token"]}))

    def call(self, method: str, path: str, *, form: dict | None = None, body: dict | None = None,
             files: dict | None = None, query: dict | None = None):
        if time.time() > self.tok.get("expires_at", 0):
            self._refresh()
        url = self.base + path + ("?" + urllib.parse.urlencode(query) if query else "")
        for attempt in range(4):
            headers = {"x-api-key": f"{self.key}:{self.secret}", "Authorization": f"Bearer {self.tok['access_token']}"}
            data = None
            if files is not None:
                boundary = uuid.uuid4().hex
                data = _multipart(boundary, form or {}, files)
                headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
            elif body is not None:
                data = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            elif form is not None:
                data = urllib.parse.urlencode(form).encode()
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    raw = resp.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                text = e.read().decode(errors="replace")
                if e.code == 401 and attempt == 0:
                    self._refresh()
                    continue
                if e.code == 429 and attempt < 3:
                    time.sleep(min(float(e.headers.get("retry-after") or 5), 60))
                    continue
                raise EtsyError(f"{method} {path} failed ({e.code}): {text[:500]}") from e
            except urllib.error.URLError as e:
                raise EtsyError(f"could not reach Etsy: {e.reason}") from e
        raise EtsyError(f"{method} {path}: too many retries")


def _multipart(boundary: str, fields: dict, files: dict) -> bytes:
    out = bytearray()
    for k, v in fields.items():
        out += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    for k, path in files.items():
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{path.name}\"\r\n"
                f"Content-Type: {ctype}\r\n\r\n").encode()
        out += path.read_bytes() + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return bytes(out)


# ---------- shop settings ----------

def find_shop_settings(api: Etsy) -> dict:
    """Everything setup needs to show and save: the shop, and its profiles, partners and policies."""
    shop = api.call("GET", f"/v3/application/users/{api.user_id}/shops")
    if "shop_id" not in shop:
        raise EtsyError("this Etsy account has no shop")
    sid = shop["shop_id"]
    get = lambda path: api.call("GET", f"/v3/application/shops/{sid}/{path}").get("results", [])  # noqa: E731
    return {
        "shop": {"shop_id": sid, "shop_name": shop.get("shop_name", ""), "currency": shop.get("currency_code", "")},
        "shipping_profiles": get("shipping-profiles"),
        "processing_profiles": get("readiness-state-definitions"),
        "production_partners": get("production-partners"),
        "return_policies": get("policies/return"),
        "taxonomy": api.call("GET", "/v3/application/seller-taxonomy/nodes").get("results", []),
    }


def find_print_category(nodes: list[dict]) -> tuple[int, str] | None:
    """The seller category for art prints: Art & Collectibles > Prints (> Digital Prints if it exists)."""
    def walk(ns, trail):
        for n in ns:
            path = trail + [n.get("name", "")]
            yield n, path
            yield from walk(n.get("children") or [], path)
    found = {" > ".join(p).lower(): (n["id"], " > ".join(p)) for n, p in walk(nodes, [])}
    for want in ("art & collectibles > prints > digital prints", "art & collectibles > prints"):
        if want in found:
            return found[want]
    return None


def save_shop_section(values: dict) -> None:
    """Write [etsy.shop] in config.toml (replacing an old one), keeping everything else as is."""
    text = CONFIG_PATH.read_text(encoding="utf-8")
    text = re.sub(r"(?ms)^\[etsy\.shop\][^\n]*\n.*?(?=^\[|\Z)", "", text).rstrip() + "\n"
    lines = ["", "[etsy.shop]   # found by etsy_setup.py: run it again to change these"]
    for k, v in values.items():
        lines.append(f"{k} = {json.dumps(v, ensure_ascii=False)}")
    CONFIG_PATH.write_text(text + "\n".join(lines) + "\n", encoding="utf-8")


# ---------- sending a design ----------

def design_sku(design: Path) -> str:
    """The one SKU on every option of a design's listing, which PrintShrimp matches to the product
    holding that design's print files: SO-045, or the "sku" saved in the design's sku.txt (a split-off
    portrait listing is SO-045-P). PrintShrimp reads the size and frame from the order itself."""
    saved = design / "sku.txt"
    if saved.exists() and saved.read_text(encoding="utf-8").strip():
        return saved.read_text(encoding="utf-8").strip()
    return f"SO-{design.name[:3]}"


def size_options(cfg: dict, both: bool) -> list[tuple[str, str]]:
    """(paper size, Size label) for each Size option. A design in both orientations gets
    "A4 Landscape - 29.7 x 21 cm" / "A4 Portrait - 21 x 29.7 cm"."""
    out = []
    for size, label in cfg["etsy"]["sizes"].items():
        if not both:
            out.append((size, label))
            continue
        name, _, dims = label.partition(" - ")
        short, _, rest = dims.partition(" x ")
        long_, _, unit = rest.partition(" ")
        out.append((size, f"{name} Landscape - {long_} x {short} {unit}".strip()))
        out.append((size, f"{name} Portrait - {dims}"))
    return out


def check_image_count(design: Path, images: list[Path], cfg: dict) -> None:
    """9 photos (01-09), or 11 for a design in landscape and portrait (10-11), plus an optional
    gallery-wall photo, and never more than Etsy's limit."""
    from .orientations import has_both
    need = 11 if has_both(design) else 9
    own = [p for p in images if not p.stem.endswith("gallery-wall")]
    if len(own) != need:
        raise EtsyError(f"expected {need} listing images, found {len(own)} (run process.py --redo {design.name[:3]})")
    if len(images) > cfg["etsy"]["max_photos"]:
        raise EtsyError(f"{len(images)} listing images: Etsy allows {cfg['etsy']['max_photos']}")


def inventory(cfg: dict, design: Path | None = None) -> dict:
    """Each size, unframed or in each frame colour, priced from [prices_gbp]: 12 products, or 24 for a
    design offered in landscape and portrait (source/other/), at the same prices. Every option
    carries the design's one SKU (design_sku), as PrintShrimp needs."""
    from .orientations import has_both
    e, prices, shop = cfg["etsy"], cfg["prices_gbp"], cfg["etsy"]["shop"]
    sku = design_sku(design) if design else ""
    products = []
    for size, size_label in size_options(cfg, bool(design and has_both(design))):
        for frame, frame_label in e["frames"].items():
            price = prices["unframed" if frame == "unframed" else "framed"][size]
            products.append({
                "sku": sku,
                "property_values": [
                    {"property_id": SIZE_PROP, "property_name": "Size", "value_ids": [], "values": [size_label]},
                    {"property_id": FRAME_PROP, "property_name": "Frame", "value_ids": [], "values": [frame_label]}],
                "offerings": [{"price": float(price), "quantity": e["quantity_per_option"], "is_enabled": True,
                               "readiness_state_id": shop["processing_profile_id"]}],
            })
    return {"products": products, "price_on_property": [SIZE_PROP, FRAME_PROP],
            "quantity_on_property": [], "sku_on_property": []}


def editor_url(listing_id: int | str) -> str:
    return f"https://www.etsy.com/your/shops/me/listing-editor/edit/{listing_id}"


def send_design(design: Path, cfg: dict, log=print) -> dict:
    """Create (or finish) the draft listing for a design. Progress is kept in design/etsy.json, so
    running it again after a failure carries on where it stopped instead of making a second listing."""
    missing = is_ready(cfg)
    if missing:
        raise EtsyError(missing)
    listing = parse((design / "listing.md").read_text(encoding="utf-8"))
    images = sorted((design / "listing-images").glob("*.jpg"))
    check_image_count(design, images, cfg)
    shop = cfg["etsy"]["shop"]
    sid = shop["shop_id"]
    progress_path = design / "etsy.json"
    progress = json.loads(progress_path.read_text(encoding="utf-8")) if progress_path.exists() else {}
    save = lambda: progress_path.write_text(json.dumps(progress, indent=2), encoding="utf-8")  # noqa: E731
    api = Etsy(cfg)

    if not progress.get("listing_id"):
        log("  creating the draft listing ...")
        form = {
            "quantity": cfg["etsy"]["quantity_per_option"],   # one stock pool for the listing (quantity_on_property is empty)
            "title": listing["title"], "description": listing["description"],
            "price": float(min(min(v.values()) for v in cfg["prices_gbp"].values())),
            "who_made": cfg["etsy"]["who_made"], "when_made": cfg["etsy"]["when_made"],
            "is_supply": "false", "type": "physical", "taxonomy_id": shop["taxonomy_id"],
            "tags": ",".join(listing["tags"]),
            "shipping_profile_id": shop["shipping_profile_id"],
            "readiness_state_id": shop["processing_profile_id"],
        }
        if shop.get("production_partner_id"):
            form["production_partner_ids"] = shop["production_partner_id"]
        if shop.get("return_policy_id"):
            form["return_policy_id"] = shop["return_policy_id"]
        form.update(section_form(design, api, cfg, log))
        created = api.call("POST", f"/v3/application/shops/{sid}/listings", form=form)
        progress["listing_id"] = created["listing_id"]
        save()
    lid = progress["listing_id"]

    done = set(progress.get("images_done", []))
    for rank, img in enumerate(images, 1):
        if rank in done:
            continue
        log(f"  uploading image {rank} of {len(images)} ({img.name}) ...")
        alt = f"{listing['title'][:400]} - {img.stem.split('-', 1)[-1].replace('-', ' ')}"
        api.call("POST", f"/v3/application/shops/{sid}/listings/{lid}/images",
                 form={"rank": rank, "overwrite": "true", "alt_text": alt}, files={"image": img})
        done.add(rank)
        progress["images_done"] = sorted(done)
        save()

    video = design / "listing-images" / "video-etsy.mp4"
    if cfg["etsy"].get("upload_video", True) and video.exists() and not progress.get("video_id"):
        # Etsy allows one video a listing (5-15 s, up to 100 MB) and 10 uploads a listing a day
        log(f"  uploading the video ({video.stat().st_size / 1e6:.1f} MB) ...")
        uploaded = api.call("POST", f"/v3/application/shops/{sid}/listings/{lid}/videos",
                            form={"name": f"{design.name}.mp4"}, files={"video": video})
        progress["video_id"] = uploaded.get("video_id", True)
        save()

    if not progress.get("inventory_done"):
        log("  setting sizes, frames and prices ...")
        api.call("PUT", f"/v3/application/listings/{lid}/inventory", body=inventory(cfg, design))
        progress["inventory_done"] = True
        save()

    if cfg["etsy"]["publish"] and not progress.get("published"):
        log("  publishing ...")
        api.call("PATCH", f"/v3/application/shops/{sid}/listings/{lid}", form={"state": "active"})
        progress["published"] = True
        save()
    progress["url"] = (f"https://www.etsy.com/listing/{lid}" if progress.get("published") else editor_url(lid))
    save()
    return progress


def update_design(design: Path, cfg: dict, log=print) -> dict:
    """Bring an existing Etsy listing up to date with the design folder: title, description, tags,
    category and profiles, the 9 photos (replaced in place, same order) and the sizes and prices.
    The video is kept. Works on drafts and live listings; it never publishes or unpublishes."""
    missing = is_ready(cfg)
    if missing:
        raise EtsyError(missing)
    progress_path = design / "etsy.json"
    progress = json.loads(progress_path.read_text(encoding="utf-8")) if progress_path.exists() else {}
    lid = progress.get("listing_id")
    if not lid:
        raise EtsyError("this design isn't on Etsy yet: Approve it (or send it) first")
    listing = parse((design / "listing.md").read_text(encoding="utf-8"))
    images = sorted((design / "listing-images").glob("*.jpg"))
    check_image_count(design, images, cfg)
    shop = cfg["etsy"]["shop"]
    sid = shop["shop_id"]
    api = Etsy(cfg)

    log("  updating the title, description, tags and settings ...")
    form = {
        "title": listing["title"], "description": listing["description"], "tags": ",".join(listing["tags"]),
        "taxonomy_id": shop["taxonomy_id"], "who_made": cfg["etsy"]["who_made"], "when_made": cfg["etsy"]["when_made"],
        "is_supply": "false",  # Etsy wants who_made, when_made and is_supply together
        "shipping_profile_id": shop["shipping_profile_id"],
    }
    if shop.get("production_partner_id"):
        form["production_partner_ids"] = shop["production_partner_id"]
    if shop.get("return_policy_id"):
        form["return_policy_id"] = shop["return_policy_id"]
    form.update(section_form(design, api, cfg, log))
    api.call("PATCH", f"/v3/application/shops/{sid}/listings/{lid}", form=form)

    for rank, img in enumerate(images, 1):
        log(f"  replacing image {rank} of {len(images)} ({img.name}) ...")
        alt = f"{listing['title'][:400]} - {img.stem.split('-', 1)[-1].replace('-', ' ')}"
        api.call("POST", f"/v3/application/shops/{sid}/listings/{lid}/images",
                 form={"rank": rank, "overwrite": "true", "alt_text": alt}, files={"image": img})
    # fewer photos than before (e.g. a split design going from 11 to 9): remove the extra ones
    for extra in api.call("GET", f"/v3/application/listings/{lid}/images").get("results", []):
        if extra.get("rank", 0) > len(images):
            log(f"  removing old image {extra['rank']} ...")
            api.call("DELETE", f"/v3/application/shops/{sid}/listings/{lid}/images/{extra['listing_image_id']}")

    log("  setting sizes, frames and prices ...")
    api.call("PUT", f"/v3/application/listings/{lid}/inventory", body=inventory(cfg, design))
    progress.update(images_done=list(range(1, len(images) + 1)), inventory_done=True,
                    updated=time.strftime("%Y-%m-%dT%H:%M:%S"))
    progress_path.write_text(json.dumps(progress, indent=2), encoding="utf-8")
    return progress

def shop_sections(api: "Etsy", cfg: dict) -> dict[str, int]:
    """{section title (lower case): shop_section_id} as they are on Etsy now."""
    res = api.call("GET", f"/v3/application/shops/{cfg['etsy']['shop']['shop_id']}/sections")
    return {s["title"].strip().lower(): s["shop_section_id"] for s in res.get("results", [])}


def section_form(design: Path, api: "Etsy", cfg: dict, log=print) -> dict:
    """{"shop_section_id": id} for the design's section (section.json), or {} if it has none or the
    section doesn't exist on Etsy yet (then a warning: create it in Shop Manager)."""
    name = section_for(design)
    if not name:
        return {}
    found = shop_sections(api, cfg).get(name.lower())
    if found is None:
        log(f"  WARNING: there's no section called \"{name}\" in your Etsy shop yet. Create it in Shop Manager >"
            " Listings > Sections, then run: python send_to_etsy.py --sections " + design.name[:3])
        return {}
    return {"shop_section_id": found}


def set_section(design: Path, cfg: dict, log=print) -> str:
    """File an existing listing into its section (section.json), changing nothing else. Returns the section."""
    progress_path = design / "etsy.json"
    progress = json.loads(progress_path.read_text(encoding="utf-8")) if progress_path.exists() else {}
    if not progress.get("listing_id"):
        raise EtsyError("this design isn't on Etsy yet")
    name = section_for(design)
    if not name:
        raise EtsyError("no section chosen yet (section.json)")
    api = Etsy(cfg)
    form = section_form(design, api, cfg, log)
    if not form:
        raise EtsyError(f"no section called \"{name}\" in your Etsy shop")
    api.call("PATCH", f"/v3/application/shops/{cfg['etsy']['shop']['shop_id']}/listings/{progress['listing_id']}",
             form=form)
    return name


def set_stock(design: Path, cfg: dict) -> None:
    """Reset an existing listing's sizes, frames, prices and stock from config.toml, and nothing else."""
    progress_path = design / "etsy.json"
    progress = json.loads(progress_path.read_text(encoding="utf-8")) if progress_path.exists() else {}
    if not progress.get("listing_id"):
        raise EtsyError("this design isn't on Etsy yet")
    Etsy(cfg).call("PUT", f"/v3/application/listings/{progress['listing_id']}/inventory", body=inventory(cfg, design))
