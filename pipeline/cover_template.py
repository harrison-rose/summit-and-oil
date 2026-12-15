"""Hands-holding-a-frame templates for the cover photo (pipeline/cover_photo.py).

A template is an RGBA PNG: hands, sleeves and a framed blank print, everything else transparent.
`clean_template` tidies one (and `strip_checkerboard` rescues a flattened one where the
"transparent" background was baked in as a grey/white checkerboard); `find_opening` locates the
blank area the painting goes into.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image


def _largest(mask: np.ndarray) -> np.ndarray:
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    if n <= 1:
        return mask.astype(bool)
    return lab == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))


def strip_checkerboard(img: Image.Image) -> Image.Image:
    """RGBA from an RGB image whose background is a baked-in grey/white checkerboard.

    Flood-fills the checker colours in from the border (so the white inside the frame is safe),
    which is only a rescue: re-export the template with real transparency if you can.
    """
    rgb = np.asarray(img.convert("RGB")).astype(np.int16)
    h, w, _ = rgb.shape
    neutral = (rgb.max(2) - rgb.min(2)) <= 6
    # the two checker tones: white, and the grey that is most common among the border pixels
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])[:, 1]
    grey = int(np.bincount(border[border < 240]).argmax())
    lum = rgb[..., 1]
    near = neutral & ((lum >= 245) | (abs(lum - grey) <= 8))
    # the blurred seams between squares are neither tone: bridge them so the squares join up
    near = cv2.morphologyEx(near.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)).astype(bool)
    # background = checker-coloured pixels reachable from the border
    n, lab = cv2.connectedComponents(near.astype(np.uint8), connectivity=4)
    edge_labels = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    bg = np.isin(lab, list(edge_labels))
    fg = ~bg
    # drop specks and the baked-in haze/artifacts: keep what is joined to the main subject
    fg = cv2.morphologyEx(fg.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)).astype(bool)
    fg = _largest(fg)
    fg = cv2.morphologyEx(fg.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)).astype(bool)
    return _finish(np.asarray(img.convert("RGB")), fg)


def _finish(rgb: np.ndarray, fg: np.ndarray) -> Image.Image:
    """Alpha from a hard mask: fill holes, pull the edge in 3px (it is blended with the old
    background), then soften by a pixel."""
    h, w = fg.shape
    # pad with background so gaps that touch the image edge (between the sleeves) count as outside
    padded = np.pad(fg.astype(np.uint8), 1)
    ff = padded.copy()
    cv2.floodFill(ff, np.zeros((h + 4, w + 4), np.uint8), (0, 0), 2)
    filled = (ff != 2).astype(np.uint8)[1:-1, 1:-1]
    m = cv2.erode(filled, np.ones((3, 3), np.uint8), iterations=3)
    # leftover white/grey checker pixels hugging the edge (the subject has none: wood, skin, wool)
    band = m.astype(bool) & ~cv2.erode(m, np.ones((3, 3), np.uint8), iterations=5).astype(bool)
    px = rgb.astype(np.int16)
    pale = ((px.max(2) - px.min(2)) < 35) & (px.min(2) > 185)
    m = (m.astype(bool) & ~(band & pale)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    alpha = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 0.9)
    out = np.dstack([rgb, np.clip(alpha * 255, 0, 255).astype(np.uint8)])
    return Image.fromarray(out, "RGBA")


def clean_template(img: Image.Image) -> Image.Image:
    """Remove every non-opaque stray pixel that is not part of the hands, sleeves or frame.

    Real transparency is kept for the soft edge of the subject only: the largest connected
    piece of the template is kept, everything else (haze, artifact lines, specks) goes to 0.
    Flattened (no alpha) images go through `strip_checkerboard`.
    """
    if img.mode != "RGBA" or np.asarray(img)[..., 3].min() == 255:
        return strip_checkerboard(img)
    a = np.asarray(img)
    alpha = a[..., 3]
    core = cv2.morphologyEx((alpha > 200).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    keep = _largest(core.astype(bool))
    keep = cv2.dilate(keep.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))).astype(bool)
    out = a.copy()
    out[..., 3] = np.where(keep, alpha, 0)
    out[..., 3][out[..., 3] < 8] = 0
    return Image.fromarray(out, "RGBA")


def opening_mask(tpl: Image.Image) -> np.ndarray:
    """Bool mask of the blank print area: the biggest pale, unsaturated piece enclosed by the frame.

    On a template with a mount this is the whole mount plus window, so the painting covers the
    mount. Hands that overlap the area are left out of the mask, so they stay on top.
    """
    a = np.asarray(tpl.convert("RGBA"))
    hsv = cv2.cvtColor(np.ascontiguousarray(a[..., :3]), cv2.COLOR_RGB2HSV)
    pale = (hsv[..., 1] < 40) & (hsv[..., 2] > 170) & (a[..., 3] > 250)
    pale = cv2.morphologyEx(pale.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    pale = cv2.morphologyEx(pale, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    region = _largest(pale.astype(bool)).astype(np.uint8)
    cnts, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cnt = max(cnts, key=cv2.contourArea)
    quad = cv2.boxPoints(cv2.minAreaRect(cnt))
    poly = np.zeros_like(region)
    cv2.fillConvexPoly(poly, np.round(quad).astype(np.int32), 1)
    # the whole rectangle (square corners, faint mount line and specks included), minus any
    # hand or sleeve that overlaps it
    hand = (a[..., 3] > 0) & ~((hsv[..., 1] < 60) & (hsv[..., 2] > 150))
    hand = cv2.dilate(hand.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    return poly.astype(bool) & ~hand


def find_opening(tpl: Image.Image) -> np.ndarray:
    """Corners (TL, TR, BR, BL; float32 4x2) of the blank print area, to the inner edge of the wood.

    A hand can overlap a corner, so a rectangle is fitted to the area rather than its outline.
    """
    region = opening_mask(tpl).astype(np.uint8)
    cnts, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cnt = max(cnts, key=cv2.contourArea)
    return order_corners(cv2.boxPoints(cv2.minAreaRect(cnt)))


def order_corners(pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, np.float32).reshape(4, 2)
    s, d = pts.sum(1), pts[:, 0] - pts[:, 1]
    return np.array([pts[np.argmin(s)], pts[np.argmax(d)], pts[np.argmax(s)], pts[np.argmin(d)]], np.float32)
