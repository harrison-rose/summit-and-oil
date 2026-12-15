"""Cover photo: hands holding the framed print in front of the real landscape it was painted from.

Pure Pillow / OpenCV / NumPy, no AI and no GPU. Put the painting into the blank frame of a
hands-and-frame template (landscape or portrait, picked from the painting) and place that on the
source photo, blurred a little, with the sleeves on the bottom edge. Prints are sold without a
mount, so the painting fills the frame opening right up to the wood.

    .venv\\Scripts\\python make_cover.py <painting> <photo> <out.jpg>

Source photos need a licence for commercial use if they are not your own.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageFilter

from . import ROOT, load_config
from .cover_template import clean_template, find_opening, opening_mask, order_corners
from .printfiles import to_srgb

TEMPLATE_DIR = ROOT / "assets" / "cover"
TEMPLATES = {"landscape": TEMPLATE_DIR / "hands-landscape.png",
             "portrait": TEMPLATE_DIR / "hands-portrait.png"}


def load_template(path: Path) -> Image.Image:
    """RGBA template with stray pixels removed. Flattened (no alpha) images are rescued too."""
    return clean_template(Image.open(path))


def cover_fit(photo: Image.Image, size: tuple[int, int], focus: tuple[float, float] = (0.5, 0.5)) -> Image.Image:
    """The photo scaled to fill `size` (never stretched); `focus` is the point (0-1) kept in view."""
    W, H = size
    k = max(W / photo.width, H / photo.height)
    big = photo.resize((max(round(photo.width * k), W), max(round(photo.height * k), H)), Image.LANCZOS)
    x = int(np.clip((big.width - W) * focus[0], 0, big.width - W))
    y = int(np.clip((big.height - H) * focus[1], 0, big.height - H))
    return big.crop((x, y, x + W, y + H))


def crop_to_aspect(img: Image.Image, aspect: float) -> Image.Image:
    """Centre crop to width/height = aspect, so the painting is cropped by a hair, not stretched."""
    if img.width / img.height > aspect:
        w = round(img.height * aspect)
        x = (img.width - w) // 2
        return img.crop((x, 0, x + w, img.height))
    h = round(img.width / aspect)
    y = (img.height - h) // 2
    return img.crop((0, y, img.width, y + h))


def shading(tpl: Image.Image, mask: np.ndarray) -> np.ndarray:
    """Low-frequency light of the blank print area, as a 0-1 multiplier (1 = lightest).

    Its fine detail (mount edge lines, paper noise) is blurred away; only the soft shadows and
    the gradient of the light stay, so multiplying the painting by it looks lit by the same room.
    """
    lum = np.asarray(tpl.convert("L")).astype(np.float32)
    m = mask.astype(np.float32)
    ref = np.percentile(lum[mask], 92)
    sigma = max(mask.sum() ** 0.5 * 0.02, 3.0)
    num = cv2.GaussianBlur(lum * m, (0, 0), sigma)
    den = cv2.GaussianBlur(m, (0, 0), sigma)
    smooth = np.where(den > 1e-3, num / np.maximum(den, 1e-3), ref)
    out = np.clip(smooth / ref, 0.0, 1.0)
    # glass-and-rebate feel: a faint darkening hugging the frame edge, so a template whose
    # light is flat (or covered by a mount) still sits in its frame
    dist = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
    ys, xs = np.nonzero(mask)
    scale = max((ys.max() - ys.min()), 1) * 0.012
    out *= 1.0 - 0.10 * np.exp(-dist / scale)
    return out.astype(np.float32)


def pick_template(painting: Image.Image) -> str:
    return "portrait" if painting.height > painting.width else "landscape"


def make_cover(painting: Image.Image, photo: Image.Image, cfg: dict, *, template: Path | None = None,
               corners: np.ndarray | None = None, size: tuple[int, int] | None = None,
               frame_height_frac: float = 0.5, blur: float = 0.004,
               focus: tuple[float, float] = (0.5, 0.5)) -> Image.Image:
    """The finished cover (RGB).

    corners: manual opening corners (TL, TR, BR, BL) in template pixels; default is auto-detected.
    frame_height_frac: hands + frame height as a share of the cover height.
    blur: background blur radius as a share of the cover width (0 = none).
    """
    li = cfg["listing_images"]
    W, H = size or (li["width"], li["height"])
    painting = to_srgb(painting)
    photo = to_srgb(photo)
    tpl_path = template or TEMPLATES[pick_template(painting)]
    tpl = load_template(tpl_path)
    mask = opening_mask(tpl)
    quad = order_corners(corners) if corners is not None else find_opening(tpl)

    # scale: hands + frame about frame_height_frac of the cover tall
    ys, xs = np.nonzero(np.asarray(tpl)[..., 3] > 16)
    bx0, bx1, by0, by1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    s = H * frame_height_frac / (by1 - by0)
    # sleeves sit on the bottom edge; the frame is centred across the cover (thumbnail crop)
    ox = W / 2 - quad[:, 0].mean() * s
    oy = H - by1 * s
    M = np.array([[s, 0, ox], [0, s, oy], [0, 0, 1]], np.float64)

    # background: the photo, a touch out of focus
    bg = cover_fit(photo, (W, H), focus)
    if blur:
        bg = bg.filter(ImageFilter.GaussianBlur(blur * W))
    canvas = np.asarray(bg).astype(np.float32)

    # template at output scale (placed on a cover-sized layer)
    tw, th = tpl.size
    layer = cv2.warpAffine(np.asarray(tpl), M[:2], (W, H), flags=cv2.INTER_LANCZOS4,
                           borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0)).astype(np.float32)
    rgb, alpha = layer[..., :3], layer[..., 3:] / 255.0
    # pre-multiplied resample avoids a dark/light fringe where the cut-out meets transparency
    alpha = np.clip(alpha, 0, 1)

    # soft shadow of hands + frame on the scenery behind
    sh = cv2.GaussianBlur(alpha[..., 0], (0, 0), W * 0.006)
    dy, dx = int(W * 0.006), int(W * 0.003)
    shifted = np.zeros_like(sh)
    shifted[dy:, dx:] = sh[:-dy, :-dx]
    sh = shifted
    canvas *= 1.0 - 0.28 * sh[..., None]

    canvas = canvas * (1 - alpha) + rgb * alpha

    # painting, warped into the opening and shaded by the template's own light
    q = quad.copy()
    c = q.mean(0)
    q += (q - c) / np.linalg.norm(q - c, axis=1, keepdims=True) * 1.5   # 1.5px under the wood
    qo = cv2.perspectiveTransform(q[None].astype(np.float64), M)[0].astype(np.float32)
    w_out = np.linalg.norm(qo[1] - qo[0])
    h_out = np.linalg.norm(qo[3] - qo[0])
    art = crop_to_aspect(painting, w_out / h_out)
    k = max(w_out / art.width, h_out / art.height)
    if k < 1:      # downscale first (area filter) so the warp does not alias
        art = art.resize((max(round(art.width * k * 1.0), 1), max(round(art.height * k), 1)), Image.LANCZOS)
    src = np.float32([[0, 0], [art.width, 0], [art.width, art.height], [0, art.height]])
    P = cv2.getPerspectiveTransform(src, qo)
    warped = cv2.warpPerspective(np.asarray(art), P, (W, H), flags=cv2.INTER_CUBIC,
                                 borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    shade = cv2.warpAffine(shading(tpl, mask), M[:2], (W, H), flags=cv2.INTER_LINEAR)
    warped *= shade[..., None]
    soft = cv2.warpAffine(cv2.dilate(mask.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32),
                          M[:2], (W, H), flags=cv2.INTER_LINEAR)
    soft = cv2.GaussianBlur(soft, (0, 0), 0.8)[..., None] * alpha
    canvas = canvas * (1 - soft) + warped * soft

    return Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), "RGB")


def main(argv: list[str] | None = None) -> int:
    import argparse
    from .listing_images import save_listing_image

    ap = argparse.ArgumentParser(description="Cover photo: hands holding the print in front of its source landscape.")
    ap.add_argument("painting", type=Path)
    ap.add_argument("photo", type=Path, help="the landscape photo the painting was made from")
    ap.add_argument("out", type=Path, help="output .jpg (or .png)")
    ap.add_argument("--template", type=Path, help="hands template; default picks landscape/portrait from the painting")
    ap.add_argument("--corners", help="manual opening corners in template pixels: x,y,x,y,x,y,x,y (TL,TR,BR,BL)")
    ap.add_argument("--scale", type=float, default=0.5, help="hands + frame height as a share of the cover (default 0.5)")
    ap.add_argument("--blur", type=float, default=0.004, help="background blur, share of width (default 0.004; 0 = off)")
    ap.add_argument("--focus", default="0.5,0.5", help="x,y (0-1) of the photo to keep in view when it is cropped")
    ap.add_argument("--print-corners", action="store_true", help="print the detected corners and exit")
    a = ap.parse_args(argv)

    cfg = load_config()
    with Image.open(a.painting) as p, Image.open(a.photo) as ph:
        painting, photo = p.copy(), ph.copy()
    from PIL import ImageOps
    photo = ImageOps.exif_transpose(photo)
    tpl_path = a.template or TEMPLATES[pick_template(painting)]
    if a.print_corners:
        print(",".join(f"{v:.0f}" for v in find_opening(load_template(tpl_path)).ravel()))
        return 0
    corners = np.array([float(v) for v in a.corners.split(",")], np.float32).reshape(4, 2) if a.corners else None
    focus = tuple(float(v) for v in a.focus.split(","))
    cover = make_cover(painting, photo, cfg, template=a.template, corners=corners,
                       frame_height_frac=a.scale, blur=a.blur, focus=focus)
    if a.out.suffix.lower() in (".jpg", ".jpeg"):
        save_listing_image(cover, a.out, cfg)
    else:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        cover.save(a.out)
    print(f"Saved {a.out} ({cover.width}x{cover.height}, {pick_template(painting) if not a.template else a.template.name} template)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
