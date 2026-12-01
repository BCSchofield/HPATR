#!/usr/bin/env python3
"""
reticle_calibration.py -- the PS20 reticle's opaque-dot column through focus, for optics profile v2 (2026-12-01;
plan docs/notes/2026-11-23_reticle_analysis_plan.md). Phase-gated: each phase is its own run, checked by Ben.

PHASE 1: find and identify the column's dots in the in-focus capture, and carry their positions through every depth.
PHASE 2 (0.2.0, 2026-12-01): each capture's background (the backlight), from clear glass only; see the Phase 2
section below.
PHASE 3 (0.3.0, 2026-12-01): every dot at every depth, measured as the beads were (blur.edge_sizes; the side arcs
too), and the blur compared with the beads'.
PHASE 4 (0.4.0, 2026-12-01): the scale (um/px) and distortion, from the dot array, the rulers and the column dots'
sizes. Each phase writes <out>/phaseN/ and reads the earlier phases' results from there.

The captures are GUI_Clean runs whose Notes read "RETICLE z-6.00" ... "RETICLE z+6.00" (bead_calibration.parse_notes).
The slide stands upright, so its opaque-dot row (pattern I: 21 dots, a root-2 series from 3583.3 to 3.5 um) runs
DOWN the frame. Each centre sits one larger-dot diameter below the last. The largest whole dot in view (1791.7 um) is
the anchor; the 2533.8 um dot above it is cut by the frame's top edge.

  * T = I / a ROUGH background: a masked Gaussian average with every dark pixel left out. That is enough to find
    and fit edges. Sizing waits for Phase 2's background.
  * Every dot is fitted with a 2-D edge model, T = lo + (hi - lo) Phi((rho - R) / s), with the centre free. The fit
    uses only its SIDE ARCS (within 45 degrees of perpendicular to the column), with the other dots and everything
    else dark left out. R is the half-level radius; 2 s is focus_edge's blur width chi, not the look-up table's
    (Blaisot's); that comparison is Phase 3's.
  * A dot is IDENTIFIED if: the fit holds; its centre is one larger-dot diameter below the last identified one
    (+-2 px) and on the column's axis (+-2 px); and its diameter is within 5 % of nominal. Dots that fail are
    reported, not used.
  * Positions through focus: the anchor is fitted all around in every capture, and the whole slide moves with it.
    The stage axis is ~0.5 degrees off the optical axis, so up to ~5 px over +-6 mm, more than blur.locate's
    RECENTRE_PX. Two more dots check that the shift is the same for all of them.
  * The MASK of everything else: rulers, squares, the cut 2534 um dot, the merged tip, dust. It is T < 0.9 at focus,
    minus the identified dots. For a capture it is shifted by that capture's offset and grown by 2 chi
    (capture_mask). Most dust is on the slide (it blurs with z); a few specks stay sharp at every depth (the camera
    side). The growth is always larger than the drift, so the mask covers both.

Nothing is written into the capture folders.

    python3 reticle_calibration.py "/Volumes/LaCie/Calibration/Imaging Work/2026/11/23" \\
        --out "/Volumes/LaCie/Calibration/Imaging Work/analysis/reticle_2026-11-23" --phase 1      (then --phase 2)
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

import bead_calibration as bc
import focus_edge as fe
import optics

VERSION = "0.4.0"
MAX_FRAMES = 40
ANCHOR_UM = 1791.7            # the largest whole dot in view (the sheet's 1.7917 mm)
SMALLEST_TRIED_UM = 14.0      # dots fitted down to here; smaller ones only take space in the chain
CENTRE_TOL_PX = 2.0           # one larger-dot diameter below the last, and on the axis, to this
SIZE_TOL = 0.05               # the half-level diameter at focus against nominal
SECTOR_DEG = 45.0             # side arcs: within this of perpendicular to the column
FIT_RMS_MAX = 0.08            # the fit's rms residual / its edge contrast
MASK_T = 0.9                  # dark enough to be masked (at focus)
EXCLUDE_PX = 2.0              # the other dots are left out within their radius + this (+ 3 s off focus)
AXIS_MIN_UM = 300.0           # the axis is fitted through the dots this big or bigger (clearly apart)
CHECK_UM = (1266.9, 895.9)    # the shift is checked on these
BG_DOWN = 4
BG_SIGMA_PX = 60.0
DOWN = (0.0, 1.0)             # the column runs down the frame from the anchor


class ReticleError(RuntimeError):
    pass


# ---- transmission (rough: Phase 1 only) -------------------------------------------------------------------

def rough_background(img: np.ndarray) -> np.ndarray:
    """The backlight under the slide: a Gaussian average (sigma BG_SIGMA_PX) of only the clear pixels, three
    passes, each leaving out anything darker than 97 % of the last estimate (and a pixel round it). The 1792 um dot
    and the chrome squares are far bigger than bead_calibration's 101 px median window, so that one fails here."""
    H, W = img.shape
    small = cv2.resize(img.astype(np.float32), (W // BG_DOWN, H // BG_DOWN), interpolation=cv2.INTER_AREA)
    s = BG_SIGMA_PX / BG_DOWN
    valid = small > 0.8 * float(np.median(small))
    k3 = np.ones((3, 3), np.uint8)
    bg = small
    for _ in range(3):
        num = cv2.GaussianBlur(np.where(valid, small, 0).astype(np.float32), (0, 0), s)
        den = cv2.GaussianBlur(valid.astype(np.float32), (0, 0), s)
        bg = np.where(den > 1e-3, num / np.maximum(den, 1e-3), np.nan)
        bg = np.where(np.isfinite(bg), bg, float(np.nanmedian(bg))).astype(np.float32)
        valid = ~(cv2.dilate((small <= 0.97 * bg).astype(np.uint8), k3) > 0)
    return cv2.resize(bg, (W, H), interpolation=cv2.INTER_LINEAR)


def transmission(img: np.ndarray) -> np.ndarray:
    return (img / np.maximum(rough_background(img), 1.0)).astype(np.float32)


# ---- the edge fit ------------------------------------------------------------------------------------------

def fit_dot(T: np.ndarray, cx0: float, cy0: float, R0: float, axis_u=DOWN, exclude: np.ndarray | None = None,
            sector: bool = True, band: float | None = None, s0: float = 0.6, centre_free_px: float = 4.0) -> dict:
    """Fit T = lo + (hi - lo) Phi((rho - R) / s) round (cx, cy): centre, R, s, lo, hi all free. Pixels: an annulus
    R0 +- band round the guess, only the side arcs if `sector`, never those in `exclude`. R is returned with the
    curvature term s^2 / 2R added, as focus_edge.disc_edge does."""
    from scipy.optimize import least_squares
    from scipy.special import ndtr
    H, W = T.shape
    b = band if band else max(2.5, min(0.5 * R0, 12.0))
    reach = R0 + b + 1.0
    x0, x1 = max(0, int(math.floor(cx0 - reach))), min(W, int(math.ceil(cx0 + reach)) + 1)
    y0, y1 = max(0, int(math.floor(cy0 - reach))), min(H, int(math.ceil(cy0 + reach)) + 1)
    out = {"ok": False, "cx": cx0, "cy": cy0, "n_px": 0, "why": ""}
    if x1 - x0 < 3 or y1 - y0 < 3:
        out["why"] = "outside the frame"
        return out
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dx, dy = xx - cx0, yy - cy0
    rho = np.hypot(dx, dy)
    sel = (rho >= max(0.0, R0 - b)) & (rho <= R0 + b)
    if sector:
        ux, uy = axis_u
        sel &= np.abs(dx * ux + dy * uy) <= math.sin(math.radians(SECTOR_DEG)) * np.maximum(rho, 1e-9)
    if exclude is not None:
        sel &= ~exclude[y0:y1, x0:x1]
    n = int(sel.sum())
    out["n_px"] = n
    if n < 30:
        out["why"] = f"too few pixels ({n})"
        return out
    X, Y = xx[sel].astype(float), yy[sel].astype(float)
    V = T[y0:y1, x0:x1][sel].astype(float)

    def resid(p):
        return p[4] + (p[5] - p[4]) * ndtr((np.hypot(X - p[0], Y - p[1]) - p[2]) / p[3]) - V

    f = centre_free_px
    p0 = [cx0, cy0, R0, s0, float(np.clip(np.percentile(V, 2), -0.1, 0.5)), 1.0]
    lb = [cx0 - f, cy0 - f, 0.6 * R0, 0.15, -0.2, 0.6]
    ub = [cx0 + f, cy0 + f, 1.4 * R0, 8.0, 0.6, 1.4]
    p0 = list(np.clip(p0, np.add(lb, 1e-9), np.subtract(ub, 1e-9)))
    r = least_squares(resid, p0, bounds=(lb, ub), x_scale="jac")
    cx, cy, R, s, lo, hi = (float(v) for v in r.x)
    amp = hi - lo
    rms_rel = float(math.sqrt(np.mean(r.fun ** 2)) / abs(amp)) if amp else float("inf")
    at_bound = abs(cx - cx0) > 0.97 * f or abs(cy - cy0) > 0.97 * f
    out.update({"cx": cx, "cy": cy, "R_px": R + s * s / (2 * R), "s_px": s, "lo": lo, "hi": hi, "rms_rel": rms_rel})
    if not r.success:
        out["why"] = "the fit did not converge"
    elif at_bound:
        out["why"] = "the centre ran to the search limit"
    elif rms_rel > FIT_RMS_MAX:
        out["why"] = f"poor fit (rms {rms_rel:.3f} of the contrast)"
    else:
        out["ok"] = True
    return out


def chi_um(s_px: float, um_per_px: float) -> float:
    """focus_edge's blur width (2 sigma, the pixel's own 1/12 px^2 taken out)."""
    return fe._chi_um(s_px, um_per_px)[0]


def _discs(shape, centres, radii, margin: float, skip=()) -> np.ndarray:
    m = np.zeros(shape, np.uint8)
    for i, (c, r) in enumerate(zip(centres, radii)):
        if i in skip or c is None:
            continue
        cv2.circle(m, (int(round(c[0] * 16)), int(round(c[1] * 16))), int(round((r + margin) * 16)), 1, -1,
                   lineType=cv2.LINE_8, shift=4)
    return m > 0


# ---- phase 1: identify at focus ---------------------------------------------------------------------------

def find_anchor(T: np.ndarray, um_per_px: float) -> dict:
    """The one dark, round, whole component whose size is the anchor's (+-5 %)."""
    Ts = cv2.GaussianBlur(T, (0, 0), 1.0)
    n, lab, st, cen = cv2.connectedComponentsWithStats((Ts < 0.5).astype(np.uint8), connectivity=8)
    H, W = T.shape
    want = ANCHOR_UM / um_per_px
    found = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in st[i])
        if x <= 1 or y <= 1 or x + w >= W - 1 or y + h >= H - 1:
            continue
        d = 2 * math.sqrt(area / math.pi)
        if abs(d / want - 1) > SIZE_TOL or max(w, h) / max(min(w, h), 1) > 1.1:
            continue
        if abs(area / (math.pi / 4 * w * h) - 1) > 0.05:
            continue
        found.append({"cx": float(cen[i][0]), "cy": float(cen[i][1]), "d_px": d})
    if len(found) != 1:
        raise ReticleError(f"expected one whole {ANCHOR_UM} um dot in the in-focus capture, found {len(found)}")
    return found[0]


def _axis_fit(pts: list) -> tuple[np.ndarray, np.ndarray]:
    """A line x = a + b y through the centres: (a point on it, its unit direction pointing down)."""
    P = np.asarray(pts, float)
    b, a = np.polyfit(P[:, 1], P[:, 0], 1)
    u = np.array([b, 1.0]) / math.hypot(b, 1.0)
    return np.array([a + b * P[0, 1], P[0, 1]]), u


def identify_column(T: np.ndarray, sizes_um, um_per_px: float, smallest_um: float = SMALLEST_TRIED_UM) -> dict:
    """The column's dots at focus. Returns {"dots": [...], "axis_point", "axis_u", "junk"}; dots largest first, each
    with its fit, its checks and 'identified'. `junk` is the mask of everything else (T < MASK_T, the identified dots
    taken out)."""
    a = find_anchor(T, um_per_px)
    desc = sorted((float(s) for s in sizes_um if s <= ANCHOR_UM * 1.001), reverse=True)
    above = [float(s) for s in sizes_um if s > ANCHOR_UM * 1.001]
    above_um = min(above) if above else None
    radii = [s / um_per_px / 2 for s in desc]
    n_fit = sum(1 for s in desc if s >= smallest_um)
    u = np.array(DOWN, float)
    best: list = [None] * len(desc)          # the best centre known for each dot (a fit if it held)
    best[0] = np.array([a["cx"], a["cy"]])
    junk = np.zeros(T.shape, bool)
    fits: list = [None] * len(desc)
    axis_p = best[0].copy()

    def predicted(k, last_ok):
        c = np.array(best[last_ok], float) if last_ok is not None else best[0]
        for j in range((last_ok or 0), k):
            c = c + desc[j] / um_per_px * u
        return c

    for pass_ in (1, 2):
        # every dot's place for the exclusions: the best known, else predicted along the column
        place = [best[0]]
        for k in range(1, len(desc)):
            place.append(best[k] if best[k] is not None else place[k - 1] + desc[k - 1] / um_per_px * u)
        up = place[0] - above_um / um_per_px * u if above_um else None
        if pass_ == 2:
            # everything dark that does not touch the column is junk (rulers, squares, text, dust)
            n, lab = cv2.connectedComponents((T < MASK_T).astype(np.uint8), connectivity=8)
            col = _discs(T.shape, place + ([up] if up is not None else []),
                         radii + ([above_um / um_per_px / 2] if up is not None else []), 3.0)
            touching = np.unique(lab[col])
            junk = (lab > 0) & ~np.isin(lab, touching)
            if up is not None:
                junk |= _discs(T.shape, [up], [above_um / um_per_px / 2], 3.0)
            junk = cv2.dilate(junk.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        last_ok = None
        for k in range(n_fit):
            guess = best[0] if k == 0 else (best[k] if (pass_ == 2 and best[k] is not None) else predicted(k, last_ok))
            others = _discs(T.shape, place + ([up] if up is not None else []),
                            radii + ([above_um / um_per_px / 2] if up is not None else []), EXCLUDE_PX, skip=(k,))
            f = fit_dot(T, guess[0], guess[1], radii[k], u, exclude=others | junk, sector=(k != 0))
            f["guess"] = (float(guess[0]), float(guess[1]))
            f["pred"] = predicted(k, last_ok) if k else best[0]
            fits[k] = f
            if f["ok"]:
                best[k] = np.array([f["cx"], f["cy"]])
                place[k] = best[k]
                last_ok = k
        if pass_ == 1:
            pts = [best[k] for k in range(n_fit) if fits[k]["ok"] and desc[k] >= AXIS_MIN_UM]
            if len(pts) < 3:
                raise ReticleError(f"only {len(pts)} dots >= {AXIS_MIN_UM} um fitted: no axis")
            axis_p, u = _axis_fit(pts)

    # the checks (pass 2). Every dot's half-level diameter reads a few um over nominal (an edge offset, the same
    # for all sizes: +3.9 um on 2026-11-23); the size check takes the big dots' median offset off first, so it
    # tests identity (the next size is 41 % away), not the offset.
    big = [2 * fits[k]["R_px"] * um_per_px - desc[k] for k in range(n_fit)
           if fits[k]["ok"] and desc[k] >= AXIS_MIN_UM]
    offset_um = float(np.median(big)) if big else 0.0
    dots = []
    last_ok = None
    for k in range(n_fit):
        f = fits[k]
        d_um = 2 * f.get("R_px", float("nan")) * um_per_px
        row = {"id": k + 1, "nominal_um": desc[k], "fit_ok": f["ok"], "why": [f["why"]] if f["why"] else [],
               "cx": f["cx"], "cy": f["cy"], "d_um": d_um, "size_err_pct": 100 * (d_um / desc[k] - 1),
               "size_err_after_offset_pct": 100 * ((d_um - offset_um) / desc[k] - 1),
               "chi_esf_um": chi_um(f["s_px"], um_per_px) if "s_px" in f else float("nan"),
               "lo": f.get("lo", float("nan")), "hi": f.get("hi", float("nan")),
               "rms_rel": f.get("rms_rel", float("nan")), "n_px": f["n_px"]}
        c = np.array([f["cx"], f["cy"]])
        perp = float(abs((c - axis_p) @ np.array([u[1], -u[0]])))
        if k == 0:
            along = 0.0
        else:
            along = float((c - predicted(k, last_ok)) @ u)
        row.update({"spacing_resid_px": along, "off_axis_px": perp,
                    "spacing_from": desc[last_ok] if (k and last_ok is not None) else None})
        if f["ok"]:
            if abs(along) > CENTRE_TOL_PX:
                row["why"].append(f"spacing off by {along:+.2f} px")
            if perp > CENTRE_TOL_PX:
                row["why"].append(f"{perp:.2f} px off the axis")
            if not math.isfinite(d_um) or abs((d_um - offset_um) / desc[k] - 1) > SIZE_TOL:
                row["why"].append(f"size {row['size_err_after_offset_pct']:+.1f} % after the offset")
        row["identified"] = bool(f["ok"] and not row["why"])
        if row["identified"]:
            last_ok = k
        dots.append(row)
    keep = [d for d in dots if d["identified"]]
    taken = _discs(T.shape, [(d["cx"], d["cy"]) for d in keep], [d["nominal_um"] / um_per_px / 2 for d in keep],
                   EXCLUDE_PX)
    mask = (T < MASK_T) & ~taken
    return {"dots": dots, "axis_point": axis_p.tolist(), "axis_u": u.tolist(), "junk": mask,
            "above_um": above_um, "tilt_deg": math.degrees(math.atan2(u[0], u[1])), "edge_offset_um": offset_um}


# ---- phase 1: carry through z ----------------------------------------------------------------------------

def capture_mask(base: np.ndarray, dx: float, dy: float, chi: float, um_per_px: float) -> np.ndarray:
    """The in-focus mask moved by a capture's offset and grown by 2 chi (at least 2 px)."""
    H, W = base.shape
    M = np.array([[1, 0, dx], [0, 1, dy]], dtype=np.float32)
    sh = cv2.warpAffine(base.astype(np.uint8), M, (W, H), flags=cv2.INTER_NEAREST, borderValue=0)
    g = max(2, int(math.ceil(2 * chi / um_per_px))) if math.isfinite(chi) else 2
    return cv2.dilate(sh, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * g + 1, 2 * g + 1))) > 0


def carry(T: np.ndarray, ref: dict, um_per_px: float) -> dict:
    """The anchor's offset in one capture from its in-focus place, its blur, and the same offset measured on the
    CHECK_UM dots (side arcs)."""
    dots = [d for d in ref["dots"] if d["identified"]]
    a = dots[0]
    u = np.array(ref["axis_u"])
    cen = [(d["cx"], d["cy"]) for d in dots]
    rad = [d["nominal_um"] / um_per_px / 2 for d in dots]
    above_c = (a["cx"] - ref["above_um"] / um_per_px * u[0], a["cy"] - ref["above_um"] / um_per_px * u[1]) \
        if ref.get("above_um") else None
    dx = dy = 0.0
    s = 1.0
    chi = float("nan")
    f = None
    for band in (20.0, None):
        moved = [(x + dx, y + dy) for x, y in cen] + ([(above_c[0] + dx, above_c[1] + dy)] if above_c else [])
        radii = rad + ([ref["above_um"] / um_per_px / 2] if above_c else [])
        excl = _discs(T.shape, moved, radii, EXCLUDE_PX + 3 * s, skip=(0,)) | \
            capture_mask(ref["junk"], dx, dy, chi if math.isfinite(chi) else 2 * s * um_per_px, um_per_px)
        f = fit_dot(T, a["cx"] + dx, a["cy"] + dy, rad[0], u, exclude=excl, sector=False,
                    band=band or max(10.0, 6 * s), s0=s, centre_free_px=8.0)
        if not f["ok"]:
            raise ReticleError(f"the anchor's fit failed: {f['why']}")
        dx, dy, s = f["cx"] - a["cx"], f["cy"] - a["cy"], f["s_px"]
        chi = chi_um(s, um_per_px)
    out = {"dx": dx, "dy": dy, "anchor_cx": f["cx"], "anchor_cy": f["cy"], "anchor_d_um": 2 * f["R_px"] * um_per_px,
           "anchor_chi_um": chi, "anchor_lo": f["lo"], "anchor_hi": f["hi"], "anchor_rms": f["rms_rel"]}
    excl_all = _discs(T.shape, [(x + dx, y + dy) for x, y in cen], rad, EXCLUDE_PX + 3 * s) | \
        capture_mask(ref["junk"], dx, dy, chi, um_per_px)
    worst = 0.0
    for d in dots:
        if not any(abs(d["nominal_um"] - c) < 0.5 for c in CHECK_UM):
            continue
        i = dots.index(d)
        others = _discs(T.shape, [(x + dx, y + dy) for x, y in cen], rad, EXCLUDE_PX + 3 * s, skip=(i,))
        g = fit_dot(T, d["cx"] + dx, d["cy"] + dy, rad[i], u, exclude=others | (excl_all & ~_discs(
            T.shape, [(d["cx"] + dx, d["cy"] + dy)], [rad[i]], EXCLUDE_PX + 3 * s)), sector=True,
            band=max(2.5, min(0.5 * rad[i], max(12.0, 6 * s))), s0=s)
        key = f"{d['nominal_um']:g}"
        if g["ok"]:
            ex, ey = g["cx"] - d["cx"] - dx, g["cy"] - d["cy"] - dy
            out[f"check_{key}_dx"], out[f"check_{key}_dy"] = ex, ey
            worst = max(worst, math.hypot(ex, ey))
        else:
            out[f"check_{key}_dx"] = out[f"check_{key}_dy"] = float("nan")
            out[f"check_{key}_why"] = g["why"]
    out["check_worst_px"] = worst
    # cross-check: focus_edge.disc_edge (the quick look's estimator) on a crop round the anchor
    try:
        r = rad[0] + 60
        x0, y0 = int(round(f["cx"] - r)), int(round(f["cy"] - r))
        own = _discs(T.shape, [(f["cx"], f["cy"])], [rad[0]], EXCLUDE_PX + 3 * s)
        nb = [(x + dx, y + dy) for x, y in cen] + ([(above_c[0] + dx, above_c[1] + dy)] if above_c else [])
        nr = rad + ([ref["above_um"] / um_per_px / 2] if above_c else [])
        blank = (_discs(T.shape, nb, nr, EXCLUDE_PX + 3 * s, skip=(0,))
                 | capture_mask(ref["junk"], dx, dy, chi, um_per_px)) & ~own
        Tb = np.where(blank, 1.0, T).astype(np.float32)
        crop = Tb[max(0, y0):y0 + int(2 * r) + 1, max(0, x0):x0 + int(2 * r) + 1]
        e = fe.disc_edge(crop, um_per_px)
        out["disc_edge_dcx"] = e["cx"] + max(0, x0) - f["cx"]
        out["disc_edge_dcy"] = e["cy"] + max(0, y0) - f["cy"]
        out["disc_edge_chi_um"] = e["chi_um"]
    except Exception as ex:                         # a cross-check only
        out["disc_edge_why"] = str(ex)
    return out


def fit_hyperbola(z, chi) -> dict:
    """chi = sqrt(chi0^2 + (k (z - zf))^2), k separate before and after focus (the quick look's form)."""
    from scipy.optimize import least_squares
    z, chi = np.asarray(z, float), np.asarray(chi, float)

    def res(p):
        k = np.where(z < p[2], p[1], p[3])
        return np.sqrt(p[0] ** 2 + (k * (z - p[2])) ** 2) - chi

    r = least_squares(res, [float(chi.min()), 8.0, 0.0, 8.0])
    c0, kb, zf, ka = r.x
    return {"chi0_um": round(abs(c0), 2), "k_before": round(kb, 2), "k_after": round(ka, 2), "zf_mm": round(zf, 3),
            "rms_um": round(float(math.sqrt(np.mean(r.fun ** 2))), 2)}


# ---- pictures ------------------------------------------------------------------------------------------------

GREEN, RED, BLUE, BLACK = (0, 160, 0), (0, 0, 230), (230, 120, 0), (20, 20, 20)


def _grey(T: np.ndarray) -> np.ndarray:
    g = np.clip(T / 1.1 * 255, 0, 255).astype(np.uint8)
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)


def _tint(img: np.ndarray, mask: np.ndarray, colour=BLUE, a: float = 0.45) -> np.ndarray:
    out = img.copy()
    out[mask] = ((1 - a) * out[mask] + a * np.array(colour)).astype(np.uint8)
    return out


def _ring(img, cx, cy, r, colour, scale=1.0, x0=0.0, y0=0.0, thick=1):
    S = 16
    cv2.circle(img, (int(round(((cx - x0) * scale + (scale - 1) / 2) * S)), int(round(((cy - y0) * scale + (scale - 1) / 2) * S))),
               max(1, int(round(r * scale * S))), colour, thick, lineType=cv2.LINE_AA, shift=4)


def _text(img, s, x, y, colour=BLACK, size=0.45, thick=1):
    cv2.putText(img, s, (int(x), int(y)), cv2.FONT_HERSHEY_SIMPLEX, size, (255, 255, 255), thick + 2, cv2.LINE_AA)
    cv2.putText(img, s, (int(x), int(y)), cv2.FONT_HERSHEY_SIMPLEX, size, colour, thick, cv2.LINE_AA)


def _crop_up(T, x0, y0, x1, y1, scale):
    H, W = T.shape
    x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(W, int(x1)), min(H, int(y1))
    g = _grey(T[y0:y1, x0:x1])
    interp = cv2.INTER_NEAREST if scale >= 1 else cv2.INTER_AREA
    return cv2.resize(g, None, fx=scale, fy=scale, interpolation=interp), x0, y0


def figures_phase1(out: Path, T0: np.ndarray, ref: dict, caps: list, um_per_px: float) -> list[Path]:
    """caps: [(z, T, carry dict)], sorted by z. Returns the files written."""
    files = []
    dots = ref["dots"]
    ok = [d for d in dots if d["identified"]]
    col_x = ref["axis_point"][0]

    def r_px(d):
        return d["nominal_um"] / um_per_px / 2

    # 1. the whole frame: identified dots green, failed red, the mask blue
    img = _tint(_grey(T0), ref["junk"])
    for d in dots:
        _ring(img, d["cx"], d["cy"], r_px(d) + 2, GREEN if d["identified"] else RED, thick=2 if r_px(d) > 20 else 1)
        if d["nominal_um"] >= 300:
            _text(img, f"{d['nominal_um']:g}", d["cx"] + r_px(d) + 8, d["cy"] + 5, GREEN if d["identified"] else RED)
    _text(img, "Phase 1, in-focus capture (z 0): green = identified, red = failed, blue = masked (everything else)",
          12, 1140, BLACK, 0.6)
    p = out / "1_frame_identified.png"
    cv2.imwrite(str(p), img)
    files.append(p)

    # 2. the column at x2 and the tip at x8, each dot labelled
    tipmost = max(d["cy"] for d in dots)
    strip, sx0, sy0 = _crop_up(T0, col_x - 130, 0, col_x + 220, tipmost + 60, 2.0)
    strip = _tint(strip, cv2.resize(ref["junk"][sy0:sy0 + strip.shape[0] // 2, sx0:sx0 + strip.shape[1] // 2]
                                    .astype(np.uint8), (strip.shape[1], strip.shape[0]),
                                    interpolation=cv2.INTER_NEAREST) > 0)
    for d in dots:
        c = GREEN if d["identified"] else RED
        _ring(strip, d["cx"], d["cy"], r_px(d) + 1.5, c, 2.0, sx0, sy0)
        if d["nominal_um"] >= 100:
            lab = f"{d['nominal_um']:g}  {d['d_um']:.1f} um ({d['size_err_pct']:+.1f} %)" if d["fit_ok"] else \
                f"{d['nominal_um']:g}  failed"
            _text(strip, lab, (d["cx"] - sx0 + r_px(d) + 30) * 2, (d["cy"] - sy0) * 2 + 5, c, 0.6)
    p = out / "2_column_x2.png"
    cv2.imwrite(str(p), strip)
    files.append(p)

    small = [d for d in dots if d["nominal_um"] <= 230]
    if small:
        y_top = min(d["cy"] - r_px(d) for d in small) - 8
        y_bot = max(d["cy"] + r_px(d) for d in small) + 10
        tip, tx0, ty0 = _crop_up(T0, col_x - 22, y_top, col_x + 95, y_bot, 8.0)
        for d in small:
            c = GREEN if d["identified"] else RED
            _ring(tip, d["cx"], d["cy"], r_px(d), c, 8.0, tx0, ty0)
            why = "ok" if d["identified"] else ("; ".join(d["why"]) or "failed")
            _text(tip, f"{d['nominal_um']:g} um: {why}", (col_x - tx0 + 14) * 8, (d["cy"] - ty0) * 8 + 5, c, 0.5)
        p = out / "3_tip_x8.png"
        cv2.imwrite(str(p), tip)
        files.append(p)

    # 4. every depth: the column at x0.4 and the tip at x4, rings where the carried positions put the dots
    tiles, tips = [], []
    for z, T, cr in caps:
        t, x0, y0 = _crop_up(T, col_x - 130, 0, col_x + 130, tipmost + 40, 0.4)
        for d in ok:
            if d["nominal_um"] >= 150:
                _ring(t, d["cx"] + cr["dx"], d["cy"] + cr["dy"], r_px(d), GREEN, 0.4, x0, y0)
        cv2.drawMarker(t, (int((cr["anchor_cx"] - x0) * 0.4), int((cr["anchor_cy"] - y0) * 0.4)), RED,
                       cv2.MARKER_CROSS, 8, 1)
        t = np.vstack([np.full((22, t.shape[1], 3), 255, np.uint8), t])
        _text(t, f"z{z:+.2f}", 4, 16, BLACK, 0.45)
        tiles.append(np.pad(t, ((0, 0), (0, 4), (0, 0)), constant_values=255))
        if small:
            q, qx0, qy0 = _crop_up(T, col_x - 22 + cr["dx"], y_top + cr["dy"], col_x + 22 + cr["dx"],
                                   y_bot + cr["dy"], 4.0)
            for d in small:
                if d["identified"]:
                    _ring(q, d["cx"] + cr["dx"], d["cy"] + cr["dy"], r_px(d), GREEN, 4.0, qx0, qy0)
            q = np.vstack([np.full((22, q.shape[1], 3), 255, np.uint8), q])
            _text(q, f"z{z:+.2f}", 4, 16, BLACK, 0.45)
            tips.append(np.pad(q, ((0, 6), (0, 6), (0, 0)), constant_values=255))
    p = out / "4_through_focus_column.png"
    cv2.imwrite(str(p), np.hstack(tiles))
    files.append(p)
    if tips:
        h = max(t.shape[0] for t in tips)
        w = max(t.shape[1] for t in tips)
        tips = [cv2.copyMakeBorder(t, 0, h - t.shape[0], 0, w - t.shape[1], cv2.BORDER_CONSTANT, value=(255,) * 3)
                for t in tips]
        per = 10
        rows = [np.hstack(tips[i:i + per] + [np.full_like(tips[0], 255)] * (per - len(tips[i:i + per])))
                for i in range(0, len(tips), per)]
        p = out / "5_through_focus_tip_x4.png"
        cv2.imwrite(str(p), np.vstack(rows))
        files.append(p)

    # 6. the mask carried to the two ends of the series
    panels = []
    for z, T, cr in [caps[0], min(caps, key=lambda c: abs(c[0])), caps[-1]]:
        m = capture_mask(ref["junk"], cr["dx"], cr["dy"], cr["anchor_chi_um"], um_per_px)
        t, x0, y0 = _crop_up(T, col_x - 400, 0, col_x + 220, tipmost + 120, 1.0)
        t = _tint(t, m[y0:y0 + t.shape[0], x0:x0 + t.shape[1]])
        for d in ok:
            _ring(t, d["cx"] + cr["dx"], d["cy"] + cr["dy"], r_px(d) + 1, GREEN, 1.0, x0, y0)
        _text(t, f"z{z:+.2f}: mask moved {cr['dx']:+.1f}, {cr['dy']:+.1f} px, grown {max(2, math.ceil(2 * cr['anchor_chi_um'] / um_per_px))} px",
              8, 22, BLACK, 0.55)
        panels.append(np.pad(t, ((0, 0), (0, 8), (0, 0)), constant_values=255))
    p = out / "6_mask_carried.png"
    cv2.imwrite(str(p), np.hstack(panels))
    files.append(p)

    # 7. the drift and the anchor's blur against z
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    z = np.array([c[0] for c in caps])
    fig, ax = plt.subplots(1, 2, figsize=(11, 4))
    for key, lab in (("dx", "x"), ("dy", "y")):
        v = np.array([c[2][key] for c in caps])
        k, b = np.polyfit(z, v, 1)
        ax[0].plot(z, v, "o", label=f"{lab}: {k:+.3f} px/mm")
        ax[0].plot(z, k * z + b, "-", lw=0.8)
    ax[0].set_xlabel("z (mm)")
    ax[0].set_ylabel("offset from z 0 (px)")
    ax[0].set_title("Where the slide sits in the frame")
    ax[0].legend()
    chi = np.array([c[2]["anchor_chi_um"] for c in caps])
    h = fit_hyperbola(z, chi)
    zz = np.linspace(z.min(), z.max(), 200)
    kk = np.where(zz < h["zf_mm"], h["k_before"], h["k_after"])
    ax[1].plot(z, chi, "o")
    ax[1].plot(zz, np.sqrt(h["chi0_um"] ** 2 + (kk * (zz - h["zf_mm"])) ** 2), "-", lw=0.8,
               label=f"chi0 {h['chi0_um']} um, k {h['k_before']} / {h['k_after']} um/mm")
    ax[1].set_xlabel("z (mm)")
    ax[1].set_ylabel("chi, 1792 um dot (um; focus_edge's 2 sigma)")
    ax[1].set_title("Its blur (not the table's estimator)")
    ax[1].legend()
    fig.tight_layout()
    p = out / "7_drift_and_blur.png"
    fig.savefig(p, dpi=110)
    plt.close(fig)
    files.append(p)
    return files


# ---- the run -------------------------------------------------------------------------------------------------

def _targets(day: Path, given: Path | None) -> tuple[Path, dict]:
    if given is None:
        for p in [day] + list(day.resolve().parents)[:5]:
            if (p / "targets.json").is_file():
                given = p / "targets.json"
                break
    if given is None:
        raise ReticleError("no targets.json found")
    return given, json.loads(given.read_text(encoding="utf-8"))


def _r(v, n=3):
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    return round(float(v), n) if isinstance(v, (int, float, np.floating)) and math.isfinite(v) else v


def phase1(day: Path, out: Path, targets_path: Path | None = None, max_frames: int = MAX_FRAMES) -> dict:
    out = Path(out) / "phase1"
    out.mkdir(parents=True, exist_ok=True)
    tpath, targets = _targets(Path(day), targets_path)
    sizes = [float(s) for s in targets["reticle"]["dots_um"]]
    caps = sorted((c for c in bc.find_captures([day]) if c.target == "reticle" and c.kind == "z"),
                  key=lambda c: c.z_mm)
    if not caps:
        raise ReticleError(f"no 'RETICLE z...' captures under {day}")
    refs = [c for c in caps if c.z_mm == 0.0]
    if len(refs) != 1:
        raise ReticleError(f"expected one capture at z 0, found {len(refs)}")
    um = optics.um_per_px(refs[0].run)
    img0 = bc.average_frames(refs[0].run, max_frames)
    T0 = transmission(img0)
    ref = identify_column(T0, sizes, um)
    rows_c, carried = [], []
    for c in caps:
        T = T0 if c is refs[0] else transmission(bc.average_frames(c.run, max_frames))
        cr = carry(T, ref, um)
        carried.append((c.z_mm, T, cr))
        rows_c.append({"run": c.run.name, "notes": c.notes, "z_mm": c.z_mm, **{k: _r(v) for k, v in cr.items()}})
        print(f"  z{c.z_mm:+.2f}: offset {cr['dx']:+.2f}, {cr['dy']:+.2f} px; chi {cr['anchor_chi_um']:.1f} um; "
              f"check {cr['check_worst_px']:.2f} px")
    dots = ref["dots"]
    rows_d = [{**{k: _r(v) for k, v in d.items() if k != "why"}, "why": "; ".join(d["why"])} for d in dots]
    rows_p = [{"run": c.run.name, "z_mm": c.z_mm, "dot": d["id"], "nominal_um": d["nominal_um"],
               "cx": _r(d["cx"] + cr["dx"]), "cy": _r(d["cy"] + cr["dy"])}
              for c, (_z, _T, cr) in zip(caps, carried) for d in dots if d["identified"]]
    bc._write_csv(out / "column_dots.csv", rows_d)
    bc._write_csv(out / "captures.csv", rows_c)
    bc._write_csv(out / "column_positions.csv", rows_p)
    cv2.imwrite(str(out / "mask_z0.png"), ref["junk"].astype(np.uint8) * 255)
    figs = figures_phase1(out, T0, ref, carried, um)
    z = np.array([c.z_mm for c in caps])
    drift = {k: dict(zip(("px_per_mm", "at_z0_px"), (round(v, 4) for v in np.polyfit(z, [r[2][k] for r in carried], 1))))
             for k in ("dx", "dy")}
    R = {"phase": 1, "version": VERSION, "written": datetime.now().isoformat(timespec="seconds"),
         "day": str(day), "targets": str(tpath), "um_per_px": um, "max_frames": max_frames,
         "reference_run": refs[0].run.name, "axis_point": ref["axis_point"], "axis_u": ref["axis_u"],
         "tilt_deg": round(ref["tilt_deg"], 3), "identified_um": [d["nominal_um"] for d in dots if d["identified"]],
         "failed": {f"{d['nominal_um']:g}": "; ".join(d["why"]) for d in dots if not d["identified"]},
         "drift": drift, "chi_anchor_fit": fit_hyperbola(z, [r[2]["anchor_chi_um"] for r in carried]),
         "check_worst_px": round(max(r[2]["check_worst_px"] for r in carried), 3),
         "mask_share": round(float(ref["junk"].mean()), 4), "chrome_T": _r(dots[0]["lo"], 4),
         "edge_offset_um": round(ref["edge_offset_um"], 3),
         "size_vs_nominal_fit": dict(zip(("slope", "offset_um"), (round(float(v), 6) for v in np.polyfit(
             [d["nominal_um"] for d in dots if d["fit_ok"]],
             [d["d_um"] - d["nominal_um"] for d in dots if d["fit_ok"]], 1)))),
         "files": [p.name for p in figs] + ["column_dots.csv", "captures.csv", "column_positions.csv", "mask_z0.png"]}
    (out / "phase1.json").write_text(json.dumps(R, indent=2), encoding="utf-8")
    (out / "report.md").write_text(report_phase1(R, dots, rows_c), encoding="utf-8")
    R["_out"] = out
    return R


def report_phase1(R: dict, dots: list, rows_c: list) -> str:
    L = [f"# Reticle Phase 1: the column's dots, identified and carried through focus",
         "",
         f"`reticle_calibration.py` {R['version']}, {R['written']}. Captures: `{R['day']}` (reference `{R['reference_run']}`, "
         f"z 0; {R['max_frames']} frames averaged each). Targets: `{R['targets']}`. Scale {R['um_per_px']} um/px "
         "(profile v1; Phase 4 measures it). The background is Phase 1's rough one: positions and identities only, "
         "no sizes yet.",
         "",
         "## The dots at focus",
         "",
         f"The column's axis is {R['tilt_deg']:+.2f} degrees from the frame's vertical.",
         "",
         f"**Every dot's half-level diameter reads {R['edge_offset_um']:+.2f} um over nominal** (the big dots' median). "
         f"Against size: d - nominal = {R['size_vs_nominal_fit']['slope']:+.5f} x nominal "
         f"{R['size_vs_nominal_fit']['offset_um']:+.2f} um. So it is an edge offset, the same at every size, not a scale "
         "error, and the scale (10.0 um/px) holds to a few hundredths of a percent down the column. That is provisional: "
         "the rough background, and Phase 4 measures the scale properly. The identity check takes the offset off "
         "first: at 56 um, +3.4 um is 6 %, but the next size is 41 % away.",
         "",
         f"Chrome reads T = {R['chrome_T']} inside the 1792 um dot's edge, more inside the smaller dots (column lo). The "
         "sheet gives optical density > 2.5 (< 0.3 %), so this is light scattered in (flare, a wide faint PSF tail) or "
         "camera offset. It matters to Phase 3's contrast correction.",
         "",
         "| Dot (um) | Identified | Diameter (um) | vs nominal | After offset | Spacing resid (px) | Off axis (px) "
         "| chi 2 sigma (um) | lo | hi | Why not |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for d in dots:
        L.append(f"| {d['nominal_um']:g} | {'yes' if d['identified'] else 'NO'} | {d['d_um']:.1f} | "
                 f"{d['size_err_pct']:+.2f} % | {d['size_err_after_offset_pct']:+.2f} % | "
                 f"{d['spacing_resid_px']:+.2f} | {d['off_axis_px']:.2f} | "
                 f"{d['chi_esf_um']:.1f} | {d['lo']:.3f} | {d['hi']:.3f} | {'; '.join(d['why'])} |")
    L += ["",
          "The diameters are half-level diameters on the rough background, the side arcs only, with focus_edge's edge "
          "model. They confirm identity, not size. (The edge offset and the scale are Phases 3 and 4.)",
          "",
          "## Through focus",
          "",
          f"The slide drifts {R['drift']['dx']['px_per_mm']:+.3f} px/mm in x and {R['drift']['dy']['px_per_mm']:+.3f} "
          f"px/mm in y. The check dots ({', '.join(f'{c:g}' for c in CHECK_UM)} um) move with the anchor to within "
          f"{R['check_worst_px']} px at every depth. The anchor's blur (2 sigma) fits chi0 {R['chi_anchor_fit']['chi0_um']} um, "
          f"k {R['chi_anchor_fit']['k_before']} / {R['chi_anchor_fit']['k_after']} um/mm, zf {R['chi_anchor_fit']['zf_mm']} mm, "
          f"rms {R['chi_anchor_fit']['rms_um']} um.",
          "",
          "| z (mm) | Offset x, y (px) | chi (um) | Check dots worst (px) | disc_edge minus fit, x, y (px) |",
          "|---|---|---|---|---|"]
    for r in rows_c:
        L.append(f"| {r['z_mm']:+.2f} | {r['dx']:+.2f}, {r['dy']:+.2f} | {r['anchor_chi_um']:.1f} | "
                 f"{r['check_worst_px']:.2f} | {r.get('disc_edge_dcx', float('nan')):+.2f}, "
                 f"{r.get('disc_edge_dcy', float('nan')):+.2f} |")
    L += ["",
          f"## The mask",
          "",
          f"{100 * R['mask_share']:.1f} % of the frame at focus: T < {MASK_T}, minus the identified dots. For each capture it is "
          "moved by that capture's offset and grown by 2 chi (`capture_mask`).",
          "",
          "## Pictures to check by eye",
          "",
          "1. `1_frame_identified.png`: the whole frame at focus. Green rings = identified, red = failed, blue = masked.",
          "2. `2_column_x2.png`: the column at 2x, each dot's measured diameter.",
          "3. `3_tip_x8.png`: the small end at 8x, with why each one failed.",
          "4. `4_through_focus_column.png`: all 19 depths. The rings are where the carried positions put the dots.",
          "5. `5_through_focus_tip_x4.png`: the small end at every depth, the same way.",
          "6. `6_mask_carried.png`: the mask at z -6, 0 and +6.",
          "7. `7_drift_and_blur.png`: the offset and the anchor's blur against z.",
          ""]
    return "\n".join(L)


# ---- phase 2: the background ---------------------------------------------------------------------------------
#
# T = I / B, B the backlight under the slide, fitted per capture to the CLEAR GLASS only. Left out of the fit:
#   * every column dot (all 21 sizes' places, the cut 2534 um one too) plus a RING round each, wide enough to skip
#     the bright fringe outside its edge (the light is partly coherent): 3 chi + 2 px, widened to where the anchor's
#     measured profile is back within FRINGE_TOL of clear glass;
#   * the patterns (the focus mask's pieces bigger than SPECK_MAX_AREA: rulers, squares, grating, text), moved with
#     the slide and grown by the same ring;
#   * DUST, found again in each capture where its shadow actually shows: the light-smoothed T against its local level
#     (sigma LOCAL_SIGMA_PX), beyond ANOM_HI x its noise, grown to where it is beyond ANOM_LO x (hysteresis), dark or
#     bright. Slide dust fades off focus and is masked only as far as it shows; camera-side specks are found in
#     every capture.
# The surface: the method that best predicts hidden patches of clear glass (HOLDOUT_R_PX discs left out of the fit,
# the size of the biggest dot), chosen from METHODS on z 0 and the two ends of the series.
#
# The camera's FIXED PATTERN (pixel-to-pixel gain) is measured too: the median over the captures of T, pixel by
# pixel, on clear glass only (the slide moves and blurs between captures; the sensor does not). It is saved, and its
# effect reported; Phase 3 decides whether to divide it out.

SPECK_MAX_AREA = 60          # a focus-mask piece this small is dust (found again per capture); bigger is a pattern
BG_FIT_DOWN = 4
HOLDOUT_R_PX = 100
HOLDOUT_N = 6
ANOM_HI, ANOM_LO = 5.0, 2.5
ANOM_MAX_AREA = 4000         # a deviation bigger than this is backlight structure, not dust: never masked
LOCAL_SIGMA_PX = 15.0
FLAT_TOL = 0.005             # clear glass next to the measured edges: within 0.5 % of 1
FRINGE_TOL = 0.005           # the fringe ends where the anchor's profile is back within 0.5 % of clear glass ...
FRINGE_RUN_PX = 10.0         # ... and stays there for this far
EDGE_ZONE_PX = 15            # the clear glass checked: from the ring's outer edge, this wide
FIXED_MIN_CAPTURES = 9
METHODS = (("gauss", 30), ("gauss", 40), ("gauss", 60), ("poly", 4), ("poly", 6), ("poly+gauss", 4, 60))


def _normconv(v: np.ndarray, valid: np.ndarray, sigma: float) -> np.ndarray:
    """The Gaussian average of v over the valid pixels only (normalised convolution)."""
    num = cv2.GaussianBlur(np.where(valid, v, 0).astype(np.float32), (0, 0), sigma)
    den = cv2.GaussianBlur(valid.astype(np.float32), (0, 0), sigma)
    fill = float(np.median(v[valid])) if valid.any() else 1.0
    return np.where(den > 1e-6, num / np.maximum(den, 1e-6), fill).astype(np.float32)


def _grow(mask: np.ndarray, px: float) -> np.ndarray:
    g = int(math.ceil(px))
    if g <= 0:
        return mask.copy()
    return cv2.dilate(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * g + 1, 2 * g + 1))) > 0


def _shift(mask: np.ndarray, dx: float, dy: float) -> np.ndarray:
    H, W = mask.shape
    M = np.array([[1, 0, dx], [0, 1, dy]], dtype=np.float32)
    return cv2.warpAffine(mask.astype(np.uint8), M, (W, H), flags=cv2.INTER_NEAREST, borderValue=0) > 0


def fit_background(img: np.ndarray, valid: np.ndarray, method) -> np.ndarray:
    """The backlight at 1/BG_FIT_DOWN resolution from the valid pixels: ('gauss', sigma px), ('poly', order) or
    ('poly+gauss', order, sigma px) (a polynomial, then a Gaussian average of what it leaves)."""
    H, W = img.shape
    d = BG_FIT_DOWN
    small = cv2.resize(img.astype(np.float32), (W // d, H // d), interpolation=cv2.INTER_AREA)
    vs = cv2.resize(valid.astype(np.float32), (W // d, H // d), interpolation=cv2.INTER_AREA) > 0.999
    kind = method[0]
    if kind == "gauss":
        return _normconv(small, vs, method[1] / d)
    h, w = small.shape
    yy, xx = np.mgrid[0:h, 0:w]
    X, Y = xx / (w - 1) * 2 - 1, yy / (h - 1) * 2 - 1
    terms = [(i, j) for i in range(method[1] + 1) for j in range(method[1] + 1 - i)]
    A = np.stack([X[vs] ** i * Y[vs] ** j for i, j in terms], 1)
    coef, *_ = np.linalg.lstsq(A, small[vs].astype(np.float64), rcond=None)
    poly = sum(c * X ** i * Y ** j for c, (i, j) in zip(coef, terms)).astype(np.float32)
    if kind == "poly":
        return poly
    return (poly * _normconv(small / poly, vs, method[2] / d)).astype(np.float32)


def upsample(bg_small: np.ndarray, shape) -> np.ndarray:
    H, W = shape
    return cv2.resize(bg_small, (W, H), interpolation=cv2.INTER_LINEAR)


def dust_mask(T: np.ndarray, allowed: np.ndarray) -> tuple[np.ndarray, float, int, int]:
    """Specks where they show: (mask, noise of the light-smoothed T, pieces masked, pieces too big to be dust)."""
    Ts = cv2.GaussianBlur(T, (0, 0), 1.0)
    found = np.zeros(T.shape, bool)
    noise, n_keep, n_big = float("nan"), 0, 0
    for _ in range(2):                       # the second pass takes the local level without the dust just found
        ok = allowed & ~found
        hp = Ts - _normconv(Ts, ok, LOCAL_SIGMA_PX)
        v = hp[ok]
        noise = float(1.4826 * np.median(np.abs(v - np.median(v))))
        dev = np.where(allowed, np.abs(hp), 0)
        weak = dev > ANOM_LO * noise
        n, lab, st, _ = cv2.connectedComponentsWithStats(weak.astype(np.uint8), connectivity=8)
        keep = np.zeros(n, bool)
        keep[np.unique(lab[dev > ANOM_HI * noise])] = True
        keep[0] = False
        area = st[:, cv2.CC_STAT_AREA]
        n_big = int((keep & (area > ANOM_MAX_AREA)).sum())
        keep &= area <= ANOM_MAX_AREA
        n_keep = int(keep.sum())
        found = keep[lab]
    return _grow(found, 1), noise, n_keep, n_big


def fringe_profile(T: np.ndarray, c, R: float, axis_u, exclude: np.ndarray, max_dr: float = 60.0) -> dict:
    """T against the distance from a dot's edge (side arcs, 0.5 px bins), its clear-glass level (40-60 px out) and
    the fringe's extent: the farthest bin out where T is more than FRINGE_TOL from that level."""
    H, W = T.shape
    reach = R + max_dr + 1
    x0, x1 = max(0, int(c[0] - reach)), min(W, int(c[0] + reach) + 1)
    y0, y1 = max(0, int(c[1] - reach)), min(H, int(c[1] + reach) + 1)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dx, dy = xx - c[0], yy - c[1]
    rho = np.hypot(dx, dy)
    dr = rho - R
    sel = (dr > -15) & (dr < max_dr) & ~exclude[y0:y1, x0:x1] & \
        (np.abs(dx * axis_u[0] + dy * axis_u[1]) <= math.sin(math.radians(SECTOR_DEG)) * np.maximum(rho, 1e-9))
    edges = np.arange(-15, max_dr + 0.25, 0.5)
    idx = np.digitize(dr[sel], edges) - 1
    v = T[y0:y1, x0:x1][sel]
    mid = (edges[:-1] + edges[1:]) / 2
    prof = np.array([np.median(v[idx == i]) if (idx == i).sum() >= 5 else np.nan for i in range(len(mid))])
    far = float(np.nanmedian(prof[(mid >= 40) & (mid <= max_dr)]))
    out_ = np.where(mid > 0)[0]
    peak_i = out_[np.nanargmax(prof[out_])] if np.isfinite(prof[out_]).any() else out_[0]
    run = int(FRINGE_RUN_PX / 0.5)
    within = ~np.isfinite(prof) | (np.abs(prof - far) <= FRINGE_TOL)
    extent = float(mid[-1])
    for i in range(peak_i, len(mid) - run):
        if within[i:i + run].all():
            extent = float(mid[i])
            break
    return {"dr": mid, "T": prof, "far": far, "extent_px": extent, "peak": float(prof[peak_i])}


def column_layout(R1: dict, dots: list, sizes_um, um_per_px: float) -> tuple[list, list]:
    """Every column dot's place at z 0 and radius (px): Phase 1's rows, the smaller sizes on down the axis, and the
    cut dot above the anchor (last)."""
    u = np.array(R1["axis_u"])
    cen = [(d["cx"], d["cy"]) for d in dots]
    rad = [d["nominal_um"] / um_per_px / 2 for d in dots]
    c = np.array(cen[-1])
    prev = dots[-1]["nominal_um"]
    for s in sorted((s for s in sizes_um if s < prev - 1e-6), reverse=True):
        c = c + prev / um_per_px * u
        cen.append((float(c[0]), float(c[1])))
        rad.append(s / um_per_px / 2)
        prev = s
    a = dots[0]
    above = min(s for s in sizes_um if s > a["nominal_um"] + 1e-3)
    cen.append((a["cx"] - above / um_per_px * u[0], a["cy"] - above / um_per_px * u[1]))
    rad.append(above / um_per_px / 2)
    return cen, rad


def split_focus_mask(junk: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(patterns, specks): the focus mask's pieces bigger than SPECK_MAX_AREA, and the rest."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(junk.astype(np.uint8), connectivity=8)
    big = st[:, cv2.CC_STAT_AREA] > SPECK_MAX_AREA
    big[0] = False
    pat = big[lab]
    return pat, junk & ~pat


def background_capture(img: np.ndarray, dx: float, dy: float, chi: float, layout, patterns, specks,
                       axis_u, um_per_px: float, method) -> dict:
    """One capture's backlight, its masks and the anchor's fringe profile."""
    shape = img.shape
    cen0, rad = layout
    cen = [(x + dx, y + dy) for x, y in cen0]
    ring0 = int(math.ceil(3 * chi / um_per_px)) + 2
    pat_s = _shift(patterns, dx, dy)
    none = np.zeros(shape, bool)

    def column(ring, skip=()):
        return _discs(shape, cen, rad, ring, skip=skip)

    def excluded(ring, dust):
        return column(ring) | _grow(pat_s, ring) | dust

    bg = upsample(fit_background(img, ~excluded(ring0, _grow(_shift(specks, dx, dy), 2)), method), shape)
    T = img / bg
    dust, noise, n_dust, n_big = dust_mask(T, ~excluded(ring0, none))
    prof = fringe_profile(T, cen[0], rad[0], axis_u, column(ring0, skip=(0,)) | _grow(pat_s, ring0) | dust)
    ring = max(ring0, int(math.ceil(prof["extent_px"])) + 2)
    for _ in range(2):
        bg_s = fit_background(img, ~excluded(ring, dust), method)
        T = img / upsample(bg_s, shape)
        dust, noise, n_dust, n_big = dust_mask(T, ~excluded(ring, none))
    bg_s = fit_background(img, ~excluded(ring, dust), method)
    T = (img / upsample(bg_s, shape)).astype(np.float32)
    prof = fringe_profile(T, cen[0], rad[0], axis_u, column(ring, skip=(0,)) | _grow(pat_s, ring) | dust)
    return {"bg_small": bg_s, "T": T, "dust": dust, "patterns": _grow(pat_s, ring), "column": column(ring),
            "valid": ~excluded(ring, dust), "ring_px": ring, "ring0_px": ring0, "noise": noise, "n_dust": n_dust,
            "n_big": n_big, "fringe": prof, "centres": cen, "radii": rad}


def edge_zone(T: np.ndarray, valid: np.ndarray, c, R: float, ring: float, sectors: int = 8) -> dict:
    """The clear glass just beyond a dot's ring (EDGE_ZONE_PX wide): its mean T per 45-degree sector."""
    H, W = T.shape
    r1 = R + ring + EDGE_ZONE_PX
    x0, x1 = max(0, int(c[0] - r1 - 1)), min(W, int(c[0] + r1) + 2)
    y0, y1 = max(0, int(c[1] - r1 - 1)), min(H, int(c[1] + r1) + 2)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    rho = np.hypot(xx - c[0], yy - c[1])
    sel = (rho >= R + ring) & (rho <= r1) & valid[y0:y1, x0:x1]
    ang = (np.degrees(np.arctan2(yy - c[1], xx - c[0])) + 360) % 360
    k = (ang // (360 / sectors)).astype(int)
    v = T[y0:y1, x0:x1]
    means = [float(v[sel & (k == i)].mean()) for i in range(sectors) if (sel & (k == i)).sum() >= 20]
    if not means:
        return {"n_sectors": 0, "worst_dev": float("nan"), "median_dev": float("nan")}
    dev = np.array(means) - 1
    return {"n_sectors": len(means), "worst_dev": float(dev[np.argmax(np.abs(dev))]), "median_dev": float(np.median(dev))}


def holdout_discs(valid: np.ndarray, n: int = HOLDOUT_N, r: int = HOLDOUT_R_PX) -> list[tuple[int, int]]:
    """Places for n hidden patches of clear glass: >= 80 % valid within r, inside the frame, spread out."""
    H, W = valid.shape
    d = BG_FIT_DOWN
    vs = cv2.resize(valid.astype(np.float32), (W // d, H // d), interpolation=cv2.INTER_AREA)
    rs = r // d
    k = np.zeros((2 * rs + 1, 2 * rs + 1), np.float32)
    cv2.circle(k, (rs, rs), rs, 1.0, -1)
    frac = cv2.filter2D(vs, -1, k / k.sum(), borderType=cv2.BORDER_CONSTANT)
    ys, xs = np.mgrid[0:H // d, 0:W // d]
    ok = (frac >= 0.8) & (xs >= rs + 2) & (ys >= rs + 2) & (xs < W // d - rs - 2) & (ys < H // d - rs - 2)
    cand = np.column_stack([xs[ok], ys[ok]]).astype(float)
    if not len(cand):
        return []
    pick = [cand[np.argmax(frac[ok])]]
    while len(pick) < n:
        dist = np.min([np.hypot(*(cand - p).T) for p in pick], axis=0)
        if dist.max() < 2 * rs:
            break
        pick.append(cand[np.argmax(dist)])
    return [(int(p[0] * d + d / 2), int(p[1] * d + d / 2)) for p in pick]


def holdout_test(img: np.ndarray, valid: np.ndarray, places, method) -> list[dict]:
    """Fit with the patches hidden; how far off is T inside them (mean, and the worst 5 px local mean)?"""
    shape = img.shape
    hide = _discs(shape, places, [HOLDOUT_R_PX] * len(places), 0.0)
    T = img / upsample(fit_background(img, valid & ~hide, method), shape)
    loc = _normconv(T, valid, 5.0)
    out = []
    for p in places:
        inner = _discs(shape, [p], [HOLDOUT_R_PX - 5], 0.0) & valid
        out.append({"x": p[0], "y": p[1], "mean_dev": float(T[inner].mean() - 1),
                    "worst_local_dev": float((loc[inner] - 1)[np.argmax(np.abs(loc[inner] - 1))])})
    return out


def figures_phase2(out: Path, res: list, R1: dict, junk: np.ndarray, holdout: dict, chosen, fixed: np.ndarray,
                   um_per_px: float) -> list[Path]:
    """res: [(z, capture dict, background result)] sorted by z."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    files = []
    pick = [res[0], min(res, key=lambda r: abs(r[0])), res[-1]]
    col_x = R1["axis_point"][0]

    # 1. T maps: the local mean (3 px) of clear glass, +-1 %; grey where left out
    fig, axs = plt.subplots(3, 1, figsize=(11, 18.5))
    for ax, (z, cap, b) in zip(axs, pick):
        loc = _normconv(b["T"], b["valid"], 3.0)
        m = np.ma.masked_where(~b["valid"], loc)
        cmap = matplotlib.colormaps["RdBu"].copy()
        cmap.set_bad("0.55")
        im = ax.imshow(m[::2, ::2], cmap=cmap, vmin=0.99, vmax=1.01, interpolation="nearest")
        v = b["T"][b["valid"]]
        ax.set_title(f"z {z:+.2f} mm: T on clear glass, 3 px local mean (grey = left out). Clear glass "
                     f"{100 * b['valid'].mean():.0f} % of the frame; its median T {np.median(v):.4f}", fontsize=10)
        ax.set_xticks([])
        ax.set_yticks([])
    fig.colorbar(im, ax=axs, shrink=0.5, label="T (1 = backlight)")
    p = out / "1_T_maps.png"
    fig.savefig(p, dpi=90)
    plt.close(fig)
    files.append(p)

    # 2. the mask: Phase 1's rule against Phase 2's, at z -6, 0, +6
    panels = []
    z6, c6, b6 = res[0]
    old = capture_mask(junk, c6["dx"], c6["dy"], c6["anchor_chi_um"], um_per_px)
    for title, z, cap, b, m_dust, m_rest in [("Phase 1 rule", z6, c6, b6, old, np.zeros_like(old))] + \
            [("Phase 2", z, cap, b, b["dust"], b["patterns"] | b["column"]) for z, cap, b in pick]:
        t, x0, y0 = _crop_up(b["T"], col_x - 400, 0, col_x + 220, 1000, 1.0)
        sl = (slice(y0, y0 + t.shape[0]), slice(x0, x0 + t.shape[1]))
        t = _tint(t, m_rest[sl], (0, 140, 255), 0.35)
        t = _tint(t, m_dust[sl], BLUE, 0.5)
        _text(t, f"{title}, z{z:+.2f}", 8, 24, BLACK, 0.7, 2)
        if title == "Phase 2":
            _text(t, f"blue = dust ({b['n_dust']} specks), orange = patterns + dots + {b['ring_px']} px ring", 8, 50,
                  BLACK, 0.5)
        else:
            _text(t, "every focus speck grown by 2 chi", 8, 50, BLACK, 0.5)
        panels.append(np.pad(t, ((0, 0), (0, 8), (0, 0)), constant_values=255))
    p = out / "2_mask_phase1_vs_phase2.png"
    cv2.imwrite(str(p), cv2.resize(np.hstack(panels), None, fx=0.75, fy=0.75, interpolation=cv2.INTER_AREA))
    files.append(p)

    # 3. the fringe round the anchor and the ring left out
    fig, axs = plt.subplots(1, 2, figsize=(13, 4.6))
    show = [r for r in res if r[0] in (-6.0, -3.0, -1.0, 0.0, 1.0, 3.0, 6.0)]
    cm = matplotlib.colormaps["coolwarm"]
    for z, cap, b in show:
        f = b["fringe"]
        col = cm((z + 6) / 12)
        for ax in axs:
            ax.plot(f["dr"], f["T"], "-", color=col, lw=1.2, label=f"z {z:+.0f}: ring {b['ring_px']} px")
            ax.axvline(b["ring_px"], color=col, lw=0.6, ls=":")
    axs[0].set_ylim(-0.05, 1.12)
    axs[1].set_ylim(0.97, 1.06)
    for ax in axs:
        ax.axhline(1.0, color="k", lw=0.5)
        ax.set_xlabel("distance from the 1792 um dot's half-level edge (px)")
        ax.set_ylabel("T (side arcs, median)")
    axs[1].axhspan(1 - FLAT_TOL, 1 + FLAT_TOL, color="0.85", zorder=0)
    axs[0].set_title("The edge through focus")
    axs[1].set_title("Zoom: the bright fringe; dotted = where the ring ends")
    axs[1].legend(fontsize=7)
    fig.tight_layout()
    p = out / "3_fringe_and_ring.png"
    fig.savefig(p, dpi=110)
    plt.close(fig)
    files.append(p)

    # 4. clear glass: pixel histograms (with and without the fixed pattern); the edge zones, dot x depth
    fig, axs = plt.subplots(1, 3, figsize=(20, 5.4), gridspec_kw={"width_ratios": [1, 1.25, 1.25]})
    for z, cap, b in pick:
        v = b["T"][b["valid"]]
        axs[0].hist(v, bins=np.linspace(0.96, 1.04, 161), histtype="step", lw=1.2, label=f"z {z:+.0f}")
        fx = fixed[b["valid"]]
        good = np.isfinite(fx)
        axs[0].hist(v[good] / fx[good], bins=np.linspace(0.96, 1.04, 161), histtype="step", lw=0.9, ls="--",
                    label=f"z {z:+.0f}, fixed pattern out")
    axs[0].set_xlabel("T, clear-glass pixels")
    axs[0].set_title("Pixel spread (noise + the camera's fixed pattern + dust haze)", fontsize=9)
    axs[0].legend(fontsize=8)
    dots_ok = [d for d in res[0][2]["edge"]]
    for ax, key, title in [(axs[1], "median_dev", "LEVEL: the median of each dot's edge zone (the backlight fit's "
                                                  f"error; pass within {100 * FLAT_TOL:.1f})"),
                           (axs[2], "worst_dev", "TEXTURE: its worst 45-degree sector (the glass's own haze; "
                                                 "reported, not a pass mark)")]:
        M = np.array([[r[2]["edge"][i][key] for i in range(len(dots_ok))] for r in res]).T * 100
        im = ax.imshow(M, cmap="RdBu", vmin=-1, vmax=1, aspect="auto")
        ax.set_yticks(range(len(dots_ok)), [f"{d['nominal_um']:g}" for d in dots_ok])
        ax.set_xticks(range(len(res)), [f"{r[0]:+g}" for r in res], rotation=90)
        for i in range(M.shape[0]):
            for j in range(M.shape[1]):
                if np.isfinite(M[i, j]):
                    ax.text(j, i, f"{M[i, j]:.1f}", ha="center", va="center", fontsize=6,
                            color="k" if abs(M[i, j]) < 0.5 else "w")
        ax.set_xlabel("z (mm)")
        ax.set_ylabel("dot (um)")
        ax.set_title(title, fontsize=9)
        fig.colorbar(im, ax=ax, label="% from 1")
    fig.tight_layout()
    p = out / "4_clear_glass.png"
    fig.savefig(p, dpi=110)
    plt.close(fig)
    files.append(p)

    # 5. the hidden patches (z 0, the chosen method)
    z0, c0, b0 = pick[1]
    img = _grey(b0["T"])
    for h in holdout[(z0, chosen)]:
        ok = abs(h["mean_dev"]) <= FLAT_TOL
        _ring(img, h["x"], h["y"], HOLDOUT_R_PX, GREEN if ok else RED, thick=2)
        _text(img, f"level {100 * h['mean_dev']:+.2f} %", h["x"] - 60, h["y"] - 4, GREEN if ok else RED, 0.55)
        _text(img, f"(texture {100 * h['worst_local_dev']:+.2f} %)", h["x"] - 75, h["y"] + 18, BLACK, 0.45)
    _text(img, f"z 0: each circle hidden from the fit ({chosen[0]} {', '.join(str(v) for v in chosen[1:])}); "
               "how far off T is inside it", 12, 1140, BLACK, 0.6)
    p = out / "5_hidden_patches.png"
    cv2.imwrite(str(p), img)
    files.append(p)

    # 6. the fixed pattern: a patch of clear glass (between the column and the squares) at z -6, before and after,
    #    and a close-up; light blue = pixels never clear in enough captures (dust), so not measured and not corrected
    z6, c6, b6 = res[0]
    good = np.isfinite(fixed)
    after = b6["T"] / np.where(good, fixed, 1.0)
    sel = b6["valid"] & good

    def spread(a):
        v = a[sel]
        return 100 * 1.4826 * float(np.median(np.abs(v - np.median(v))))

    y0, x0, h, w = 250, int(col_x) + 110, 140, 220
    zy, zx, zh, zw = y0 + 50, x0 + 80, 24, 40
    cmap = matplotlib.colormaps["gray"].copy()
    cmap.set_bad("#7ec8ff")
    fig, axs = plt.subplots(2, 3, figsize=(15, 8.2), gridspec_kw={"height_ratios": [1, 0.9]})
    panels = [(np.ma.masked_invalid(fixed), "1. The camera's own pattern: each pixel's gain\n(measured from all 19 "
               "captures; light blue = not measured, dust)"),
              (b6["T"], f"2. The image at z {z6:+.0f} as Phase 2 gives it\n(pixel scatter on clear glass "
               f"{spread(b6['T']):.2f} %)"),
              (after, f"3. The same, pattern 1 divided out\n(scatter {spread(after):.2f} %; the soft blobs are "
               "the slide's dust: real, kept)")]
    for col, (arr, title) in enumerate(panels):
        axs[0, col].imshow(arr[y0:y0 + h, x0:x0 + w], cmap=cmap, vmin=0.97, vmax=1.03, interpolation="nearest")
        axs[0, col].add_patch(plt.Rectangle((zx - x0 - 0.5, zy - y0 - 0.5), zw, zh, fill=False, ec="r", lw=1.2))
        axs[0, col].set_title(title, fontsize=9)
        axs[1, col].imshow(arr[zy:zy + zh, zx:zx + zw], cmap=cmap, vmin=0.97, vmax=1.03, interpolation="nearest")
        axs[1, col].set_title("close-up of the red box (each square = one pixel)", fontsize=8)
        for ax in axs[:, col]:
            ax.set_xticks([])
            ax.set_yticks([])
    fig.suptitle("Grey scale: black = 3 % darker than the backlight, white = 3 % brighter", fontsize=9)
    fig.tight_layout()
    p = out / "6_fixed_pattern.png"
    fig.savefig(p, dpi=110)
    plt.close(fig)
    files.append(p)
    return files


def _load_phase1(root: Path):
    import csv
    p1 = Path(root) / "phase1"
    if not (p1 / "phase1.json").is_file():
        raise ReticleError(f"no Phase 1 results in {p1}: run --phase 1 first")
    R1 = json.loads((p1 / "phase1.json").read_text(encoding="utf-8"))
    with open(p1 / "column_dots.csv", newline="", encoding="utf-8") as fh:
        dots = [{"nominal_um": float(r["nominal_um"]), "cx": float(r["cx"]), "cy": float(r["cy"]),
                 "identified": r["identified"] == "True"} for r in csv.DictReader(fh)]
    with open(p1 / "captures.csv", newline="", encoding="utf-8") as fh:
        caps = {r["run"]: {"z_mm": float(r["z_mm"]), "dx": float(r["dx"]), "dy": float(r["dy"]),
                           "anchor_chi_um": float(r["anchor_chi_um"])} for r in csv.DictReader(fh)}
    junk = cv2.imread(str(p1 / "mask_z0.png"), cv2.IMREAD_GRAYSCALE) > 0
    return R1, dots, caps, junk


def phase2(out_root: Path, max_frames: int = MAX_FRAMES) -> dict:
    out_root = Path(out_root)
    R1, dots, caps, junk = _load_phase1(out_root)
    out = out_root / "phase2"
    for sub in ("", "background", "masks"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    sizes = [float(s) for s in json.loads(Path(R1["targets"]).read_text(encoding="utf-8"))["reticle"]["dots_um"]]
    um = float(R1["um_per_px"])
    layout = column_layout(R1, dots, sizes, um)
    patterns, specks = split_focus_mask(junk)
    u = R1["axis_u"]
    found = {c.run.name: c for c in bc.find_captures([Path(R1["day"])]) if c.target == "reticle" and c.kind == "z"}
    order = sorted(caps, key=lambda k: caps[k]["z_mm"])
    imgs = {k: bc.average_frames(found[k].run, max_frames) for k in order}

    # choose the surface on z 0 and the two ends: the one that best predicts hidden clear glass
    trial = [order[0], min(order, key=lambda k: abs(caps[k]["z_mm"])), order[-1]]
    holdout, score, texture = {}, {}, {}
    for k in trial:
        c = caps[k]
        b = background_capture(imgs[k], c["dx"], c["dy"], c["anchor_chi_um"], layout, patterns, specks, u, um,
                               ("gauss", 40))
        places = holdout_discs(b["valid"])
        for m in METHODS:
            h = holdout_test(imgs[k], b["valid"], places, m)
            holdout[(c["z_mm"], m)] = h
            score[m] = max(score.get(m, 0.0), max(abs(x["mean_dev"]) for x in h))
            texture[m] = max(texture.get(m, 0.0), max(abs(x["worst_local_dev"]) for x in h))
    chosen = min(METHODS, key=lambda m: score[m])
    print("  surface (worst hidden-patch level):", ", ".join(f"{m}: {100 * score[m]:.2f} %" for m in METHODS),
          "->", chosen)

    res, rows = [], []
    ids = [i for i, d in enumerate(dots) if d["identified"]]
    for k in order:
        c = caps[k]
        b = background_capture(imgs[k], c["dx"], c["dy"], c["anchor_chi_um"], layout, patterns, specks, u, um, chosen)
        b["edge"] = [{"nominal_um": dots[i]["nominal_um"],
                      **edge_zone(b["T"], b["valid"], b["centres"][i], b["radii"][i], b["ring_px"])} for i in ids]
        np.save(out / "background" / f"{k}.npy", b["bg_small"])
        cv2.imwrite(str(out / "masks" / f"{k}_dust.png"), b["dust"].astype(np.uint8) * 255)
        cv2.imwrite(str(out / "masks" / f"{k}_patterns.png"), b["patterns"].astype(np.uint8) * 255)
        v = b["T"][b["valid"]]
        worst = max(b["edge"], key=lambda e: abs(e["worst_dev"]) if math.isfinite(e["worst_dev"]) else -1)
        lvl = max(b["edge"], key=lambda e: abs(e["median_dev"]) if math.isfinite(e["median_dev"]) else -1)
        rows.append({"run": k, "z_mm": c["z_mm"], "ring_px": b["ring_px"], "ring_3chi_px": b["ring0_px"],
                     "fringe_extent_px": _r(b["fringe"]["extent_px"], 1), "fringe_peak_T": _r(b["fringe"]["peak"], 4),
                     "clear_share": _r(b["valid"].mean(), 4), "clear_median_T": _r(np.median(v), 5),
                     "clear_pixel_spread": _r(1.4826 * np.median(np.abs(v - np.median(v))), 5),
                     "dust_noise": _r(b["noise"], 5), "dust_specks": b["n_dust"], "too_big_for_dust": b["n_big"],
                     "edge_level_worst": _r(lvl["median_dev"], 5), "edge_level_dot_um": lvl["nominal_um"],
                     "edge_texture_worst": _r(worst["worst_dev"], 5), "edge_texture_dot_um": worst["nominal_um"]})
        res.append((c["z_mm"], c, b))
        print(f"  z{c['z_mm']:+.2f}: ring {b['ring_px']} px (fringe to {b['fringe']['extent_px']:.1f}), "
              f"{b['n_dust']} specks, clear glass {100 * b['valid'].mean():.0f} %, edge level worst "
              f"{100 * lvl['median_dev']:+.2f} % ({lvl['nominal_um']:g} um), texture worst "
              f"{100 * worst['worst_dev']:+.2f} %")

    # the camera's fixed pattern: per pixel, the median of T over the captures where it is clear glass
    import warnings
    stack = np.stack([np.where(b["valid"], b["T"], np.nan) for _z, _c, b in res]).astype(np.float32)
    count = np.isfinite(stack).sum(0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)          # pixels never clear: all-NaN, set to nan below
        fixed = np.nanmedian(stack, axis=0)
    del stack
    fixed = np.where(count >= FIXED_MIN_CAPTURES, fixed, np.nan).astype(np.float32)
    good = np.isfinite(fixed)
    fixed = np.where(good, fixed / _normconv(np.where(good, fixed, 1.0), good, 40.0), np.nan).astype(np.float32)
    np.save(out / "fixed_pattern.npy", fixed)
    for row, (_z, _c, b) in zip(rows, res):
        sel = b["valid"] & good
        v = b["T"][sel] / fixed[sel]
        row["clear_pixel_spread_fixed_out"] = _r(1.4826 * np.median(np.abs(v - np.median(v))), 5)
    fv = fixed[good]

    figs = figures_phase2(out, res, R1, junk, holdout, chosen, fixed, um)
    bc._write_csv(out / "captures.csv", rows)
    bc._write_csv(out / "edge_zones.csv", [{"run": k, "z_mm": r[0], **{kk: _r(vv, 5) for kk, vv in e.items()}}
                                           for k, r in zip(order, res) for e in r[2]["edge"]])
    bc._write_csv(out / "hidden_patches.csv", [{"z_mm": z, "method": " ".join(str(v) for v in m),
                                                **{kk: _r(vv, 5) for kk, vv in h.items()}}
                                               for (z, m), hs in holdout.items() for h in hs])
    level = max(abs(r["edge_level_worst"]) for r in rows)
    tex = max(abs(r["edge_texture_worst"]) for r in rows)
    lv_all = [e["median_dev"] for _z, _c, b in res for e in b["edge"] if math.isfinite(e["median_dev"])]
    R = {"phase": 2, "version": VERSION, "written": datetime.now().isoformat(timespec="seconds"),
         "method": list(chosen),
         "method_hidden_level_worst": {" ".join(str(v) for v in m): round(score[m], 5) for m in METHODS},
         "method_hidden_texture_worst": {" ".join(str(v) for v in m): round(texture[m], 5) for m in METHODS},
         "edge_level_worst": round(level, 5), "edge_level_median": round(float(np.median(lv_all)), 5),
         "edge_level_sd": round(float(np.std(lv_all)), 5), "edge_texture_worst": round(tex, 5),
         "flat_tol": FLAT_TOL, "passes": bool(level <= FLAT_TOL and score[chosen] <= FLAT_TOL),
         "hidden_level_worst": round(score[chosen], 5), "hidden_texture_worst": round(texture[chosen], 5),
         "fixed_pattern_spread": round(float(1.4826 * np.median(np.abs(fv - np.median(fv)))), 5),
         "fixed_pattern_share_covered": round(float(good.mean()), 4),
         "files": [p.name for p in figs] + ["captures.csv", "edge_zones.csv", "hidden_patches.csv",
                                            "fixed_pattern.npy", "background/<run>.npy (1/4 scale)",
                                            "masks/<run>_dust.png", "masks/<run>_patterns.png"]}
    (out / "phase2.json").write_text(json.dumps(R, indent=2), encoding="utf-8")
    (out / "report.md").write_text(report_phase2(R, rows, score, texture), encoding="utf-8")
    R["_out"] = out
    return R


def load_T(out_root: Path, run: str, img: np.ndarray, fixed_pattern: bool = False) -> np.ndarray:
    """T for Phase 3: the capture's averaged frame over its Phase 2 backlight (and the fixed pattern, if asked)."""
    p2 = Path(out_root) / "phase2"
    T = img / upsample(np.load(p2 / "background" / f"{run}.npy"), img.shape)
    if fixed_pattern:
        f = np.load(p2 / "fixed_pattern.npy")
        T = T / np.where(np.isfinite(f), f, 1.0)
    return T.astype(np.float32)


def report_phase2(R: dict, rows: list, score: dict, texture: dict) -> str:
    L = ["# Reticle Phase 2: the background",
         "",
         f"`reticle_calibration.py` {R['version']}, {R['written']}. Each capture's backlight is fitted to its clear "
         "glass only. Left out of the fit: the column dots plus a ring past their bright fringe, the patterns (moved "
         "with the slide), and dust found again in each capture where its shadow actually shows.",
         "",
         "## Result",
         "",
         f"**The backlight LEVEL is right to within {100 * max(R['edge_level_worst'], R['hidden_level_worst']):.2f} % "
         f"(target {100 * R['flat_tol']:.1f} %): {'PASS' if R['passes'] else 'FAIL'}.**",
         f"- Next to the dots (each dot's edge zone, median): typically {100 * R['edge_level_median']:+.2f} % "
         f"(sd {100 * R['edge_level_sd']:.2f} %), worst {100 * R['edge_level_worst']:.2f} %. A small, steady excess "
         "near the column, perhaps the fringe's faint tail.",
         f"- Hidden patches of clear glass the size of the biggest dot, left out of the fit and predicted: within "
         f"{100 * R['hidden_level_worst']:.2f} % on average.",
         "",
         f"**The glass's own TEXTURE is up to {100 * R['edge_texture_worst']:.2f} %** (the worst 45-degree sector next "
         f"to a dot), and up to {100 * R['hidden_texture_worst']:.2f} % in 5 px patches inside the hidden ones. That's "
         "the slide's dust haze: thousands of specks too faint to mask one by one, blurred together off focus. It's "
         "real light, so no backlight fit can or should take it out.",
         "- What it can do to a size: a 1 % error in the local level moves an edge's half-level radius by about "
         "1 % / the edge's slope. At z +-6 (chi ~55 um, edge sigma ~2.7 px) that's ~0.07 px, ~1.4 um on a diameter if "
         "it were the same all round. Round a whole dot it largely averages out. On side arcs only (the small dots) "
         "less so. Near focus it's under ~0.2 um.",
         "- The plan's check read ±0.5 % \"everywhere\". This report tests the LEVEL against it and reports the "
         "texture separately (Ben to confirm). Phase 3 can take each dot's own local level as its 'clear glass' if "
         "wanted.",
         "",
         "## The surface",
         "",
         "Each method was scored on hidden patches at z -6, 0 and +6. Chosen by the level (the patch's mean): "
         f"**{' '.join(str(v) for v in R['method'])}**.",
         "",
         "| Method | Worst hidden-patch level | Worst texture inside |",
         "|---|---|---|"]
    for m in score:
        L.append(f"| {' '.join(str(v) for v in m)} | {100 * score[m]:.2f} % | {100 * texture[m]:.2f} % |")
    L += ["",
          "## Per capture",
          "",
          "| z (mm) | Ring (px; 3 chi + 2) | Fringe out to (px) | Fringe peak T | Dust specks | Clear glass | Median T "
          "| Pixel spread | Fixed pattern out | Edge level worst | Texture worst |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['z_mm']:+.2f} | {r['ring_px']} ({r['ring_3chi_px']}) | {r['fringe_extent_px']} | "
                 f"{r['fringe_peak_T']} | {r['dust_specks']} | {100 * r['clear_share']:.0f} % | {r['clear_median_T']} | "
                 f"{100 * r['clear_pixel_spread']:.2f} % | {100 * r['clear_pixel_spread_fixed_out']:.2f} % | "
                 f"{100 * r['edge_level_worst']:+.2f} % ({r['edge_level_dot_um']:g}) | "
                 f"{100 * r['edge_texture_worst']:+.2f} % ({r['edge_texture_dot_um']:g}) |")
    L += ["",
          "## The camera's fixed pattern",
          "",
          "Clear-glass pixels scatter by ~0.7 % even with 40 frames averaged, and frame-to-frame noise accounts for "
          "only ~0.24 %. Most of the rest is fixed in the sensor: it doesn't fall with more frames, and it stays at "
          "z ±6 where the slide's dust is blurred away. Measured as the median of T over the captures, pixel by pixel, "
          "on clear glass (the slide moves and blurs between captures; the sensor doesn't): spread "
          f"{100 * R['fixed_pattern_spread']:.2f} %, covering {100 * R['fixed_pattern_share_covered']:.0f} % of the "
          "frame. Dividing it out cuts the pixel spread (the 'Fixed pattern out' column); the dust haze is what's left. "
          "It is saved (`fixed_pattern.npy`), not applied. Whether Phase 3 uses it is Ben's call.",
          "",
          "## Pictures to check by eye",
          "",
          "1. `1_T_maps.png`: clear glass at z -6, 0, +6, coloured ±1 % (white = exactly the backlight, grey = left "
          "out). No large-scale colour (no slope, no halo round the column). The speckle is the dust haze.",
          "2. `2_mask_phase1_vs_phase2.png`: Phase 1's rule at z -6, then Phase 2's mask at -6, 0, +6.",
          "3. `3_fringe_and_ring.png`: the 1792 um dot's edge through focus. The bright fringe is +5 %, gone by "
          "~12-15 px, and each ring (dotted) ends past it.",
          "4. `4_clear_glass.png`: the pixel spread (with and without the fixed pattern); every dot × depth's LEVEL "
          "(the pass mark) and TEXTURE.",
          "5. `5_hidden_patches.png`: the hidden patches at z 0: each one's level (green = within 0.5 %) and texture.",
          "6. `6_fixed_pattern.png`: a patch of the camera's fixed pattern, and T there before and after, at z -6.",
          "",
          "For Phase 3: `load_T(out, run, img, fixed_pattern=False)` gives T. The dust and patterns masks are in "
          "`masks/`, and the ring per capture is in `captures.csv`.",
          ""]
    return "\n".join(L)


# ---- phase 3: every dot at every depth, measured as the beads were ---------------------------------------------
#
# Each identified dot in each capture: blur.locate (re-centre, cut the window) and blur.edge_sizes (the level curve
# on a 4x upsample; Blaisot's chi and contrast-corrected size, tau from the optics profile, the beads' 0.1115), on
# Phase 2's T with the camera's fixed pattern divided out (Ben, 2026-12-01). The other column dots are blanked to
# clear glass (to their radius + BLANK_PX) and so are the dust and patterns (Phase 2's masks, away from this dot).
# Two ways:
#   full  the whole circle, as the beads. The facing sides carry the neighbours' blur, so a value counts only while
#         every gap to a neighbour is >= FULL_MIN_GAP_CHI x chi;
#   side  the side arcs only (blur.edge_sizes wedge=: within 45 degrees of perpendicular to the column). Counts while
#         d >= SIDE_MIN_D_CHI x chi.
# Where both count (the big dots), they must agree within CROSS_TOL (d_l0.50 and chi), or the side arcs are wrong.
# The same is done without the fixed pattern (a second CSV): the beads never had it taken out.

SIDE_HALF_DEG = 45.0
SIDE_MIN_D_CHI = 1.5
FULL_MIN_GAP_CHI = 2.0
CROSS_TOL = 0.005
BLANK_PX = 1.0
WINDOW_MARGIN_PX = 30.0      # the window reaches this far past the dot's edge (4 chi at z +-6 is ~22 px). blur.locate
                             # sizes it for droplets (1.5 d + 12 px each way): too big for the 1792 um dot, 213 px
                             # from the frame's top
BEAD_DAY = "2026-10-15"
RATIO_FROM_UM = 895.0        # the blur's direction correction comes from the dots this big (whole circle counts at
                             # every depth): 1791.7, 1266.9, 895.9 um
CHI_CROSS_TOL = CROSS_TOL    # the converted side-arc chi against the whole circle, on dots the correction never saw
PAIRS = ((158.4, 155.8), (79.2, 76.39), (56.0, 56.28))      # dot, bead of about the same size


def measure_dot(T: np.ndarray, cx: float, cy: float, d_px: float, tau: float, blank: np.ndarray | None,
                axis_u, um_per_px: float, side: bool) -> dict | None:
    """One dot, as bead_calibration.measure_at measures a bead's edge (blur.locate, measure_run.droplet_core,
    blur.edge_sizes), with the others blanked and, for 'side', only the wedges across the column."""
    import blur
    import measure_run as mr
    d_window = max(0.0, (d_px / 2 + WINDOW_MARGIN_PX - 12) / 1.5)      # blur.half_window(d_window) = R + margin
    loc = blur.locate(T, cx, cy, d_window, nearest=True, blank=blank)
    if loc is None:
        return None
    Tc, Tsc, m = loc["Tc"], loc["Tsc"], loc["m"]
    row = {"cx": round(loc["cx"], 3), "cy": round(loc["cy"], 3), "t_min_smoothed": round(float(Tsc.min()), 4),
           "detected": bool(m.any())}
    if not m.any():
        return row
    core = float(mr.droplet_core(Tc, m))
    row.update(core_t=round(core, 4), contrast=round((1 - core) / (1 + core), 4))
    wedge = {"centre": (cx - loc["x0"], cy - loc["y0"]), "axis": tuple(axis_u), "half_deg": SIDE_HALF_DEG} \
        if side else None
    row.update(blur.edge_sizes(Tc, m, core, um_per_px, tau, (), wedge))
    return row


def _gaps_um(sizes_desc: list, k: int, above_um: float | None) -> tuple[float, float]:
    """The clear gap from dot k to the one above and the one below (centres one larger diameter apart)."""
    s = sizes_desc[k]
    up = sizes_desc[k - 1] if k > 0 else above_um
    dn = sizes_desc[k + 1] if k + 1 < len(sizes_desc) else None
    g_up = (up / 2 - s / 2) if up else float("inf")
    g_dn = (s / 2 - dn / 2) if dn else float("inf")
    return g_up, g_dn


def _bead_rows(path: Path) -> list[dict]:
    import csv
    out = []
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            try:
                out.append({"certified_um": float(r["certified_um"]), "z_mm": float(r["z_mm"]),
                            "chi_um": float(r["chi_um"]) if r.get("chi_um") not in ("", None) else float("nan"),
                            "d_blaisot_um": float(r["d_blaisot_um"]) if r.get("d_blaisot_um") not in ("", None)
                            else float("nan"),
                            "d_l0.50": float(r["d_l0.50"]) if r.get("d_l0.50") not in ("", None) else float("nan")})
            except (KeyError, ValueError):
                continue
    return out


def _per_z_median(rows, key, z_key="z_mm"):
    zs = sorted({r[z_key] for r in rows})
    vals = [float(np.nanmedian([r[key] for r in rows if r[z_key] == z])) if
            any(np.isfinite(r[key]) for r in rows if r[z_key] == z) else float("nan") for z in zs]
    return np.array(zs), np.array(vals)


def direction_ratio(rows: list) -> tuple[dict, dict]:
    """Per depth: whole-circle chi / side-arc chi on the dots >= RATIO_FROM_UM (both counting); the median, and each
    dot's own (for the leave-one-out check)."""
    full = {(r["dot"], r["z_mm"]): r for r in rows if r["arc"] == "full" and r["valid"]}
    by = {}
    for r in rows:
        f = full.get((r["dot"], r["z_mm"]))
        if r["arc"] == "side" and r["valid"] and r["nominal_um"] >= RATIO_FROM_UM and f is not None \
                and math.isfinite(r.get("chi_um", float("nan"))) and math.isfinite(f.get("chi_um", float("nan"))):
            by.setdefault(r["z_mm"], {})[r["dot"]] = f["chi_um"] / r["chi_um"]
    return {z: float(np.median(list(v.values()))) for z, v in by.items()}, by


def apply_direction(rows: list, ratio: dict) -> None:
    """chi_table_um: the chi a droplet (measured all round) would show; use_for_table: the row the table takes for
    that dot and depth (the whole circle where it counts, else the side arcs)."""
    full_ok = {(r["dot"], r["z_mm"]) for r in rows if r["arc"] == "full" and r["valid"]}
    for r in rows:
        chi = r.get("chi_um", float("nan"))
        if r["arc"] == "full":
            r["dir_ratio"], r["chi_table_um"] = 1.0, chi
            r["use_for_table"] = bool(r["valid"])
        else:
            q = ratio.get(r["z_mm"], float("nan"))
            r["dir_ratio"] = round(q, 5)
            r["chi_table_um"] = round(chi * q, 3) if math.isfinite(chi) else float("nan")
            r["use_for_table"] = bool(r["valid"] and (r["dot"], r["z_mm"]) not in full_ok and math.isfinite(q))


def phase3(out_root: Path, max_frames: int = MAX_FRAMES, beads_csv: Path | None = None) -> dict:
    import sizer_calibration as sc
    out_root = Path(out_root)
    R1, dots, caps, junk = _load_phase1(out_root)
    p2 = out_root / "phase2"
    if not (p2 / "phase2.json").is_file():
        raise ReticleError(f"no Phase 2 results in {p2}: run --phase 2 first")
    import csv
    with open(p2 / "captures.csv", newline="", encoding="utf-8") as fh:
        ring = {r["run"]: int(float(r["ring_px"])) for r in csv.DictReader(fh)}
    out = out_root / "phase3"
    out.mkdir(parents=True, exist_ok=True)
    sizes = [float(s) for s in json.loads(Path(R1["targets"]).read_text(encoding="utf-8"))["reticle"]["dots_um"]]
    um = float(R1["um_per_px"])
    cen0, rad = column_layout(R1, dots, sizes, um)
    desc = [d["nominal_um"] for d in dots] + sorted((s for s in sizes if s < dots[-1]["nominal_um"] - 1e-6),
                                                    reverse=True)
    above_um = min(s for s in sizes if s > dots[0]["nominal_um"] + 1e-3)
    u = tuple(R1["axis_u"])
    found = {c.run.name: c for c in bc.find_captures([Path(R1["day"])]) if c.target == "reticle" and c.kind == "z"}
    tau = float(optics.profile_for(found[next(iter(caps))].run)["calibration"]["tau"])
    ids = [i for i, d in enumerate(dots) if d["identified"]]
    order = sorted(caps, key=lambda k: caps[k]["z_mm"])

    rows = {True: [], False: []}
    for k in order:
        c = caps[k]
        img = bc.average_frames(found[k].run, max_frames)
        cen = [(x + c["dx"], y + c["dy"]) for x, y in cen0]
        dust = cv2.imread(str(p2 / "masks" / f"{k}_dust.png"), cv2.IMREAD_GRAYSCALE) > 0
        pats = cv2.imread(str(p2 / "masks" / f"{k}_patterns.png"), cv2.IMREAD_GRAYSCALE) > 0
        for fp in (True, False):
            T = load_T(out_root, k, img, fixed_pattern=fp)
            for i in ids:
                own = _discs(T.shape, [cen[i]], [rad[i]], ring[k])
                blank = ((dust | pats) & ~own) | _discs(T.shape, cen, rad, BLANK_PX, skip=(i,))
                g_up, g_dn = _gaps_um(desc, i, above_um)
                for side in (False, True):
                    r = measure_dot(T, cen[i][0], cen[i][1], 2 * rad[i], tau, blank, u, um, side)
                    if r is None:
                        continue
                    chi = r.get("chi_um", float("nan"))
                    ok = math.isfinite(chi) and (dots[i]["nominal_um"] >= SIDE_MIN_D_CHI * chi if side
                                                 else min(g_up, g_dn) >= FULL_MIN_GAP_CHI * chi)
                    r.update(bead=i + 1, certified_um=dots[i]["nominal_um"], z_mm=c["z_mm"], run=k, slide="reticle",
                             dot=i + 1, nominal_um=dots[i]["nominal_um"], arc="side" if side else "full",
                             valid=bool(ok), gap_min_um=round(min(g_up, g_dn), 2), fixed_pattern=fp)
                    rows[fp].append(r)
        print(f"  z{c['z_mm']:+.2f}: measured")
    # The optics' blur depends on direction (2026-12-01: top/bottom edges 1.5-2.6 um more chi than left/right at
    # focus, the other way by ~1 um beyond +-2 mm). Droplets are measured all round, so the table's chi is the whole
    # circle's. The side arcs see left/right only: convert them, per depth, by the big dots' whole circle / side arcs.
    ratio = {fp: direction_ratio(rows[fp]) for fp in rows}
    for fp in rows:
        apply_direction(rows[fp], ratio[fp][0])
    bc._write_csv(out / "reticle_through_focus.csv", rows[True])
    bc._write_csv(out / "reticle_through_focus_no_fixed_pattern.csv", rows[False])
    main_rows = rows[True]
    dir_ratio, dir_by = ratio[True]

    # the cross-check: side against full where both count. Sizes as they are; chi converted, tested on the dots the
    # correction never saw, and leave-one-out on the three it came from
    pairs = []
    key = lambda r: (r["dot"], r["z_mm"])
    full = {key(r): r for r in main_rows if r["arc"] == "full" and r["valid"]}
    for r in main_rows:
        f = full.get(key(r))
        if r["arc"] == "side" and r["valid"] and f is not None:
            src = r["nominal_um"] >= RATIO_FROM_UM
            others = [v for d, v in dir_by.get(r["z_mm"], {}).items() if d != r["dot"]]
            q = float(np.median(others)) if (src and others) else dir_ratio.get(r["z_mm"], float("nan"))
            pairs.append({"dot_um": r["nominal_um"], "z_mm": r["z_mm"], "chi_full": f["chi_um"],
                          "source": src, "d50_ratio": r["d_l0.50"] / f["d_l0.50"] - 1,
                          "chi_ratio_raw": r["chi_um"] / f["chi_um"] - 1,
                          "chi_ratio": r["chi_um"] * q / f["chi_um"] - 1,
                          "dbl_ratio": r["d_blaisot_um"] / f["d_blaisot_um"] - 1})
    cross_worst_d = max(abs(p["d50_ratio"]) for p in pairs) if pairs else float("nan")
    cross_worst_chi = max(abs(p["chi_ratio"]) for p in pairs) if pairs else float("nan")
    cross_worst_chi_raw = max(abs(p["chi_ratio_raw"]) for p in pairs) if pairs else float("nan")
    cross_ok = bool(pairs) and cross_worst_d <= CROSS_TOL and cross_worst_chi <= CHI_CROSS_TOL

    # blur against depth: per dot, the rows the table would use (whole circle where it counts, else the side arcs
    # converted), and the beads of BEAD_DAY the same way (sizer_calibration.chi_fit)
    fits = {}
    for kind, fp_rows in (("dot", main_rows), ("dot_nofp", rows[False])):
        for i in ids:
            s = dots[i]["nominal_um"]
            rr = [r for r in fp_rows if r["dot"] == i + 1 and r["use_for_table"]]
            if len(rr) >= 5:
                name = f"dot {s:g}" + (" (no fixed pattern)" if kind == "dot_nofp" else "")
                fits[name] = {"size_um": s, "kind": kind, "n_z": len(rr),
                              "n_side": sum(r["arc"] == "side" for r in rr),
                              **sc.chi_fit([r["z_mm"] for r in rr], [r["chi_table_um"] for r in rr])}
    if beads_csv is None:
        beads_csv = Path(R1["targets"]).parent / "analysis" / BEAD_DAY / "beads_through_focus.csv"
    beads = [b for b in (_bead_rows(beads_csv) if Path(beads_csv).is_file() else [])
             if abs(b["z_mm"]) <= 6.0 + 1e-9]          # the dots' range (and the bead day's stuck +8 row out)
    for s in sorted({b["certified_um"] for b in beads}):
        bb = [b for b in beads if b["certified_um"] == s and math.isfinite(b["chi_um"])]
        zs, ch = _per_z_median(bb, "chi_um")
        fits[f"bead {s:g}"] = {"size_um": s, "kind": "bead", "n_beads_rows": len(bb),
                               **sc.chi_fit(zs.tolist(), ch.tolist())}

    # the pairs at the same distance from each day's own focus
    compare = []
    for ds, bs in PAIRS:
        fd, fb = fits.get(f"dot {ds:g}"), fits.get(f"bead {bs:g}")
        if not fd or not fb:
            continue
        dd = [r for r in main_rows if r["nominal_um"] == ds and r["use_for_table"]]
        zs_b, chi_b = _per_z_median([b for b in beads if b["certified_um"] == bs], "chi_um")
        for r in dd:
            u_dot = r["z_mm"] - fd["zf_mm"]
            zb = u_dot + fb["zf_mm"]
            if zs_b.min() <= zb <= zs_b.max():
                cb = float(np.interp(zb, zs_b, chi_b))
                compare.append({"dot_um": ds, "bead_um": bs, "dz_from_focus_mm": round(u_dot, 3),
                                "chi_dot": r["chi_table_um"], "chi_bead": round(cb, 3),
                                "ratio": round(r["chi_table_um"] / cb, 4),
                                "delta_dot_um": round(r["d_blaisot_um"] - ds, 3)})
    bc._write_csv(out / "chi_fits.csv", [{"name": k, **v} for k, v in fits.items()])
    bc._write_csv(out / "side_vs_full.csv", [{k: _r(v, 5) for k, v in p.items()} for p in pairs])
    bc._write_csv(out / "dot_vs_bead.csv", compare)

    def kmean(kind):
        v = [f["k_um_per_mm"] for f in fits.values() if f["kind"] == kind and "k_um_per_mm" in f]
        return float(np.median(v)) if v else float("nan")

    def c0mean(kind):
        v = [f["chi0_um"] for f in fits.values() if f["kind"] == kind and "chi0_um" in f]
        return float(np.median(v)) if v else float("nan")

    # the fixed pattern's effect: side, valid, matched rows
    nofp = {(r["dot"], r["z_mm"], r["arc"]): r for r in rows[False]}
    fx_d, fx_chi = [], []
    for r in main_rows:
        q = nofp.get((r["dot"], r["z_mm"], r["arc"]))
        if q and r["valid"] and math.isfinite(r.get("chi_um", float("nan"))) and math.isfinite(q.get("chi_um", float("nan"))):
            fx_chi.append(r["chi_um"] - q["chi_um"])
            fx_d.append(r["d_blaisot_um"] - q["d_blaisot_um"])
    figs = figures_phase3(out, main_rows, fits, pairs, compare, beads, dots, ids, caps, found, R1, out_root, um, tau,
                          ring, max_frames)
    R = {"phase": 3, "version": VERSION, "written": datetime.now().isoformat(timespec="seconds"), "tau": tau,
         "beads_csv": str(beads_csv), "fixed_pattern": True,
         "direction_ratio_by_z": {f"{z:+.2f}": round(v, 4) for z, v in sorted(dir_ratio.items())},
         "cross_check": {"pairs": len(pairs), "worst_d50": round(cross_worst_d, 5), "worst_chi": round(cross_worst_chi, 5),
                         "worst_chi_unconverted": round(cross_worst_chi_raw, 5), "chi_tol": CHI_CROSS_TOL,
                         "worst_chi_unseen_dots": round(max((abs(p["chi_ratio"]) for p in pairs if not p["source"]),
                                                            default=float("nan")), 5),
                         "worst_chi_leave_one_out": round(max((abs(p["chi_ratio"]) for p in pairs if p["source"]),
                                                              default=float("nan")), 5),
                         "median_d50": round(float(np.median([p["d50_ratio"] for p in pairs])), 5) if pairs else None,
                         "median_chi": round(float(np.median([p["chi_ratio"] for p in pairs])), 5) if pairs else None,
                         "tol": CROSS_TOL, "passes": cross_ok},
         "k_dots_median": round(kmean("dot"), 3), "chi0_dots_median": round(c0mean("dot"), 3),
         "k_dots_nofp_median": round(kmean("dot_nofp"), 3),
         "k_beads_median": round(kmean("bead"), 3), "chi0_beads_median": round(c0mean("bead"), 3),
         "fits": fits,
         "pair_ratio_median": {f"{d:g}/{b:g}": round(float(np.median([c["ratio"] for c in compare
                                                                    if c["dot_um"] == d])), 4)
                               for d, b in PAIRS if any(c["dot_um"] == d for c in compare)},
         "fixed_pattern_effect": {"chi_um_median": round(float(np.median(fx_chi)), 3) if fx_chi else None,
                                  "chi_um_p95": round(float(np.percentile(np.abs(fx_chi), 95)), 3) if fx_chi else None,
                                  "d_blaisot_um_median": round(float(np.median(fx_d)), 3) if fx_d else None,
                                  "d_blaisot_um_p95": round(float(np.percentile(np.abs(fx_d), 95)), 3) if fx_d else None},
         "files": [p.name for p in figs] + ["reticle_through_focus.csv", "reticle_through_focus_no_fixed_pattern.csv",
                                            "chi_fits.csv", "side_vs_full.csv", "dot_vs_bead.csv"]}
    (out / "phase3.json").write_text(json.dumps(R, indent=2, default=float), encoding="utf-8")
    (out / "report.md").write_text(report_phase3(R, main_rows, ids, dots), encoding="utf-8")
    R["_out"] = out
    return R


def figures_phase3(out, rows, fits, pairs, compare, beads, dots, ids, caps, found, R1, out_root, um, tau, ring,
                   max_frames) -> list[Path]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    files = []
    cm = matplotlib.colormaps["viridis"]
    sizes = [dots[i]["nominal_um"] for i in ids]

    def colour(s):
        return cm(0.95 * (math.log(s) - math.log(min(sizes))) / max(1e-9, math.log(max(sizes)) - math.log(min(sizes))))

    # 1. chi against z: every dot (side arcs, valid; full circle hollow), the beads' fits dashed
    fig, axs = plt.subplots(1, 2, figsize=(15, 5.6))
    for i in ids:
        s = dots[i]["nominal_um"]
        for arc, mk, fc in (("side", "o", None), ("full", "s", "none")):
            rr = sorted((r for r in rows if r["dot"] == i + 1 and r["arc"] == arc and r["use_for_table"]),
                        key=lambda r: r["z_mm"])
            if rr:
                axs[0].plot([r["z_mm"] for r in rr], [r["chi_table_um"] for r in rr], mk, ms=4 if arc == "side" else 6,
                            color=colour(s), mfc=fc if fc else colour(s), alpha=0.85, label=f"dot {s:g}")
    zz = np.linspace(-6.5, 6.5, 200)
    for name, f in fits.items():
        if f["kind"] != "bead" or "zf_mm" not in f:
            continue
        k = np.where(zz < f["zf_mm"], f["k_minus_um_per_mm"], f["k_plus_um_per_mm"])
        axs[0].plot(zz, np.sqrt(f["chi0_um"] ** 2 + (k * (zz - f["zf_mm"])) ** 2), "--", lw=1, color="0.4")
    axs[0].plot([], [], "--", color="0.4", label="beads (2026-10-15), each size's fit")
    axs[0].set_xlabel("z (mm, each day's own focus by eye)")
    axs[0].set_ylabel("chi (um): Blaisot, tau %.4f, as the sizer" % tau)
    axs[0].set_title("Blur against depth, as the table uses it (squares = whole circle, dots = side arcs "
                     "converted)", fontsize=10)
    axs[0].legend(fontsize=7, ncol=2)
    # k by size
    for kind, mk, lab in (("dot", "o", "dots"), ("dot_nofp", "x", "dots, no fixed-pattern correction"),
                          ("bead", "s", "beads 2026-10-15")):
        ff = [f for f in fits.values() if f["kind"] == kind and "k_um_per_mm" in f]
        if ff:
            axs[1].plot([f["size_um"] for f in ff], [f["k_um_per_mm"] for f in ff], mk, ms=7, label=lab)
            axs[1].errorbar([f["size_um"] for f in ff], [f["k_um_per_mm"] for f in ff],
                            yerr=[[f["k_um_per_mm"] - min(f["k_minus_um_per_mm"], f["k_plus_um_per_mm"]) for f in ff],
                                  [max(f["k_minus_um_per_mm"], f["k_plus_um_per_mm"]) - f["k_um_per_mm"] for f in ff]],
                            fmt="none", ecolor="0.6", lw=0.8)
    axs[1].set_xscale("log")
    axs[1].set_xlabel("size (um)")
    axs[1].set_ylabel("k (um of chi per mm; bars = the two sides of focus)")
    axs[1].set_title("How fast blur grows with depth, by size")
    axs[1].legend(fontsize=8)
    fig.tight_layout()
    p = out / "1_chi_vs_z_and_k.png"
    fig.savefig(p, dpi=110)
    plt.close(fig)
    files.append(p)

    # 2. how much bigger each size reads, against chi: dots and the beads
    fig, axs = plt.subplots(1, 2, figsize=(15, 5.6), sharey=False)
    for i in ids:
        s = dots[i]["nominal_um"]
        rr = sorted((r for r in rows if r["dot"] == i + 1 and r["use_for_table"]), key=lambda r: r["chi_table_um"])
        if rr:
            for ax, col in zip(axs, ("d_blaisot_um", "d_l0.50")):
                ax.plot([r["chi_table_um"] for r in rr], [r[col] - s for r in rr], "o-", ms=3, lw=0.8,
                        color=colour(s), label=f"dot {s:g}")
    for s in sorted({b["certified_um"] for b in beads}):
        bb = [b for b in beads if b["certified_um"] == s and math.isfinite(b["chi_um"])]
        if not bb:
            continue
        edges = np.arange(10, 62, 2.5)
        for ax, col in zip(axs, ("d_blaisot_um", "d_l0.50")):
            x, y = [], []
            for a, b2 in zip(edges[:-1], edges[1:]):
                v = [q[col] - s for q in bb if a <= q["chi_um"] < b2 and math.isfinite(q[col])]
                if len(v) >= 3:
                    x.append((a + b2) / 2)
                    y.append(float(np.median(v)))
            ax.plot(x, y, "--", lw=1.4, label=f"beads {s:g}")
    for ax, col in zip(axs, ("Blaisot's contrast-corrected size", "half-max (d_l0.50)")):
        ax.axhline(0, color="k", lw=0.5)
        ax.set_xlabel("chi (um)")
        ax.set_ylabel("reads minus nominal (um)")
        ax.set_title(f"{col}: how much bigger each size reads as blur grows", fontsize=10)
        ax.legend(fontsize=6, ncol=2)
    fig.tight_layout()
    p = out / "2_reads_bigger_vs_chi.png"
    fig.savefig(p, dpi=110)
    plt.close(fig)
    files.append(p)

    # 3. the cross-check (side vs full where both count) and the dot / bead pairs at the same defocus
    fig, axs = plt.subplots(1, 3, figsize=(20, 5))
    if pairs:
        axs[0].plot([p["chi_full"] for p in pairs], [100 * p["d50_ratio"] for p in pairs], "o", ms=4,
                    label="size (d_l0.50)")
        axs[0].plot([p["chi_full"] for p in pairs], [100 * p["chi_ratio_raw"] for p in pairs], "x", ms=4, color="0.6",
                    label="chi, side arcs as measured")
        for src, mk, lab in ((False, "s", "chi converted: dots the correction never saw"),
                             (True, "^", "chi converted: leave-one-out on the three it came from")):
            pp = [p for p in pairs if p["source"] == src]
            axs[0].plot([p["chi_full"] for p in pp], [100 * p["chi_ratio"] for p in pp], mk, ms=5, mfc="none",
                        label=lab)
    axs[0].axhspan(-100 * CROSS_TOL, 100 * CROSS_TOL, color="0.88", zorder=0)
    axs[0].axhline(0, color="k", lw=0.5)
    axs[0].set_xlabel("chi (um, whole circle)")
    axs[0].set_ylabel("side arcs / whole circle - 1 (%)")
    axs[0].set_title(f"Cross-check where both count (grey: within {100 * CROSS_TOL:.1f} %)", fontsize=10)
    axs[0].legend(fontsize=7)
    zs = sorted({r["z_mm"] for r in rows})
    ratios = [next((r["dir_ratio"] for r in rows if r["z_mm"] == z and r["arc"] == "side"), float("nan")) for z in zs]
    axs[2].plot(zs, ratios, "o-")
    axs[2].axhline(1, color="k", lw=0.5)
    axs[2].set_xlabel("z (mm)")
    axs[2].set_ylabel("whole-circle chi / side-arc chi")
    axs[2].set_title("The blur's direction correction (median of the three biggest dots)", fontsize=10)
    for d, b in PAIRS:
        cc = sorted((c for c in compare if c["dot_um"] == d), key=lambda c: c["dz_from_focus_mm"])
        if cc:
            axs[1].plot([c["dz_from_focus_mm"] for c in cc], [c["ratio"] for c in cc], "o-", ms=4,
                        label=f"dot {d:g} / beads {b:g}")
    axs[1].axhline(1, color="k", lw=0.5)
    axs[1].set_xlabel("distance from each day's fitted focus (mm)")
    axs[1].set_ylabel("chi dot / chi bead")
    axs[1].set_title("Same size, same defocus: does chrome blur like glass?")
    axs[1].legend(fontsize=8)
    fig.tight_layout()
    p = out / "3_cross_check_and_pairs.png"
    fig.savefig(p, dpi=110)
    plt.close(fig)
    files.append(p)

    # 4. what is measured: four dots at five depths, the side-arc level circles (0.25 blue, 0.50 green, 0.77 red)
    #    over the T crop, the wedges' edges dotted
    show_dots = [i for i in ids if dots[i]["nominal_um"] in (1791.7, 316.7, 112.0, 56.0)]
    show_z = [z for z in (-6.0, -3.0, 0.0, 3.0, 6.0)]
    by = {(r["dot"], r["z_mm"]): r for r in rows if r["arc"] == "side"}
    tiles = []
    imgs_cache = {}
    for i in show_dots:
        R_px = dots[i]["nominal_um"] / um / 2
        row_t = []
        for z in show_z:
            k = next((kk for kk in caps if caps[kk]["z_mm"] == z), None)
            r = by.get((i + 1, z))
            if k is None or r is None:
                row_t.append(np.full((220, 220, 3), 255, np.uint8))
                continue
            if k not in imgs_cache:
                imgs_cache[k] = load_T(out_root, k, bc.average_frames(found[k].run, max_frames), fixed_pattern=True)
            T = imgs_cache[k]
            cx, cy = r["cx"], r["cy"]
            half = 28 if R_px > 30 else R_px + 18
            ox = cx + R_px if R_px > 30 else cx               # the big dot: its right-hand edge only
            t, x0, y0 = _crop_up(T, ox - half, cy - half, ox + half, cy + half, 1.0)
            sc_ = 220 / t.shape[1]
            t = cv2.resize(t, (220, int(round(t.shape[0] * sc_))), interpolation=cv2.INTER_NEAREST)
            t = cv2.copyMakeBorder(t, 0, max(0, 220 - t.shape[0]), 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))[:220]
            for lv, col in ((0.25, (230, 120, 0)), (0.50, (0, 170, 0)), (0.77, (0, 0, 230))):
                d = r.get(f"d_l{lv:.2f}")
                if d and math.isfinite(d):
                    S = 16
                    cv2.circle(t, (int(round(((cx - x0) + 0.5) * sc_ * S)), int(round(((cy - y0) + 0.5) * sc_ * S))),
                               int(round(d / um / 2 * sc_ * S)), col, 1, cv2.LINE_AA, shift=4)
            ux, uy = R1["axis_u"]
            for sgn, ang in ((1, 45), (1, -45), (-1, 45), (-1, -45)):   # the wedges: 45 degrees each side of the
                a = math.radians(ang)                                   # perpendicular, both sides
                nx, ny = -uy * sgn, ux * sgn
                dx, dy = nx * math.cos(a) - ny * math.sin(a), nx * math.sin(a) + ny * math.cos(a)
                L = 3 * half
                p0 = (int(((cx - x0) + 0.5) * sc_), int(((cy - y0) + 0.5) * sc_))
                p1 = (int(p0[0] + dx * L * sc_), int(p0[1] + dy * L * sc_))
                cv2.line(t, p0, p1, (150, 150, 150), 1, cv2.LINE_AA)
            _text(t, f"{dots[i]['nominal_um']:g} um, z{z:+.0f}", 4, 14, BLACK, 0.42)
            _text(t, f"chi {r.get('chi_um', float('nan')):.1f}" + ("" if r["valid"] else " (not valid)"), 4, 212,
                  BLACK if r["valid"] else RED, 0.42)
            row_t.append(np.pad(t, ((2, 2), (2, 2), (0, 0)), constant_values=255))
        tiles.append(np.hstack(row_t))
    p = out / "4_what_is_measured.png"
    cv2.imwrite(str(p), np.vstack(tiles))
    files.append(p)
    return files


def report_phase3(R: dict, rows: list, ids: list, dots: list) -> str:
    cc = R["cross_check"]
    L = ["# Reticle Phase 3: every dot at every depth, measured as the beads were",
         "",
         f"`reticle_calibration.py` {R['version']}, {R['written']}. Blaisot's chi and contrast-corrected size with tau "
         f"{R['tau']} (the optics profile's, as the beads and the sizer), on Phase 2's backlight with the camera's fixed "
         "pattern divided out. Each dot is measured on the whole circle (as the beads) and on its side arcs only (the "
         "neighbours along the column left out).",
         "",
         "## The blur depends on direction",
         "",
         "The optics blur the top and bottom edges 1.5-2.6 um more than the left and right ones at focus, and the "
         "other way by ~1 um beyond ±2 mm (astigmatism-like, or a small vertical smear). Droplets are measured all "
         "round, so the table's chi is the whole circle's. The side arcs see only left and right, so their chi is "
         "converted at each depth by the three biggest dots' whole-circle / side-arc ratio (`dir_ratio`, "
         "`chi_table_um`). Each dot × depth uses the whole circle where it counts, else the side arcs converted "
         "(`use_for_table`). Ratio by depth: " + ", ".join(f"{z} {v}" for z, v in R["direction_ratio_by_z"].items()) + ".",
         "",
         "## The cross-check: side arcs against the whole circle",
         "",
         f"Where both count ({cc['pairs']} dot × depth pairs): **sizes** (d_l0.50) agree to {100 * cc['worst_d50']:.2f} % "
         f"worst (median {100 * cc['median_d50']:+.3f} %). **chi, converted**: {100 * cc['worst_chi_unseen_dots']:.2f} % "
         f"worst on the dots the correction never saw (633.5-224 um) and {100 * cc['worst_chi_leave_one_out']:.2f} % "
         f"leave-one-out on the three it came from (as measured, before converting: "
         f"{100 * cc['worst_chi_unconverted']:.2f} %). Target {100 * cc['tol']:.1f} % for both: "
         f"**{'PASS' if cc['passes'] else 'FAIL'}**.",
         "",
         "## The big question: does chrome blur like glass?",
         "",
         f"Median over sizes, the same estimator and fit (sizer_calibration.chi_fit) on both, the chi the table uses: "
         f"**dots k {R['k_dots_median']} um/mm, chi0 {R['chi0_dots_median']} um; beads (2026-10-15, the same ±6 mm) k "
         f"{R['k_beads_median']} um/mm, chi0 {R['chi0_beads_median']} um.** (The profile's 9.57 / 13.15 are the "
         f"37.36 and 56.28 um beads' median over their whole range.) Without the fixed-pattern correction the dots "
         f"give k {R['k_dots_nofp_median']}. Nothing in the optics changed between the two days (Ben, 2026-12-01), "
         "so what's left is the object: chrome discs and glass spheres don't blur alike with depth. The dot rows go "
         "into the table through depth (the plan's answer 2): each dot's 'reads bigger' at a depth, paired with the "
         "chi a sphere shows at that depth.",
         "",
         "| Fit | Size (um) | chi0 (um) | k before / after focus (um/mm) | k mean | zf (mm) | rms (um) |",
         "|---|---|---|---|---|---|---|"]
    for name, f in R["fits"].items():
        if "k_um_per_mm" not in f:
            continue
        L.append(f"| {name} | {f['size_um']:g} | {f['chi0_um']} | {f['k_minus_um_per_mm']} / {f['k_plus_um_per_mm']} | "
                 f"{f['k_um_per_mm']} | {f['zf_mm']} | {f['rms_um']} |")
    L += ["",
          "Same size, same distance from each day's own fitted focus, chi dot / chi bead (median): " +
          ", ".join(f"{k} {v}" for k, v in R["pair_ratio_median"].items()) + ".",
          "",
          f"The fixed pattern's effect on the dots: chi {R['fixed_pattern_effect']['chi_um_median']:+} um median "
          f"(95 % within {R['fixed_pattern_effect']['chi_um_p95']}), size {R['fixed_pattern_effect']['d_blaisot_um_median']:+} "
          f"um median (95 % within {R['fixed_pattern_effect']['d_blaisot_um_p95']}).",
          "",
          "## Validity per dot",
          "",
          f"Side arcs count while d >= {SIDE_MIN_D_CHI} chi; the whole circle while every gap to a neighbour >= "
          f"{FULL_MIN_GAP_CHI} chi.",
          "",
          "| Dot (um) | Side arcs valid (of 19) | Full circle valid (of 19) | chi range, side valid (um) |",
          "|---|---|---|---|"]
    for i in ids:
        s = dots[i]["nominal_um"]
        sv = [r for r in rows if r["dot"] == i + 1 and r["arc"] == "side" and r["valid"]]
        fv = [r for r in rows if r["dot"] == i + 1 and r["arc"] == "full" and r["valid"]]
        rng = f"{min(r['chi_um'] for r in sv):.1f} - {max(r['chi_um'] for r in sv):.1f}" if sv else "-"
        L.append(f"| {s:g} | {len(sv)} | {len(fv)} | {rng} |")
    L += ["",
          "## Pictures to check by eye",
          "",
          "1. `1_chi_vs_z_and_k.png`: blur against depth for every dot (and the beads' fits), and k by size.",
          "2. `2_reads_bigger_vs_chi.png`: how much bigger each size reads as blur grows, dots and beads: the "
          "look-up table's raw material.",
          "3. `3_cross_check_and_pairs.png`: side arcs against the whole circle; the dot / bead pairs at the same "
          "defocus.",
          "4. `4_what_is_measured.png`: four dots at five depths, with the side-arc level circles (blue 0.25, "
          "green 0.50, red 0.77) and the wedges' edges.",
          "",
          "Data: `reticle_through_focus.csv` (the bead CSV's columns, plus dot, nominal_um, arc = full / side, valid, "
          "gap_min_um, fixed_pattern; `arc`, not `method`, because the bead CSV's `method` is the old sizer's), "
          "`reticle_through_focus_no_fixed_pattern.csv`, `chi_fits.csv`, `side_vs_full.csv`, `dot_vs_bead.csv`.",
          ""]
    return "\n".join(L)


# ---- phase 4: scale and distortion -----------------------------------------------------------------------------
#
# Three independent measures of um/px, none of which involves an edge offset:
#   * the DOT ARRAY (pattern H: 11 x 11 dots of 250 um at 500 um, the 'RETICLE array c' capture): every dot's centre
#     (the 2-D edge fit, all round), the lattice fitted as an affine map (scale along each axis, rotation, shear) plus
#     one radial distortion term about the frame centre;
#   * the RULER (pattern N: 1 mm ticks, 20 um lines) along the slide's edge: in the column captures it runs down the
#     LEFT of the frame (x ~386), and in the array capture down the RIGHT (x ~1550; the slide was turned 180 degrees
#     for it). Each tick's centre along the ruler, then a straight line through them: the vertical scale at both sides
#     of the field, and (column captures, every depth) against z;
#   * the column DOTS' SIZES at focus (Phase 3, whole circle, d_l0.50 against nominal): the slope is the scale, the
#     intercept the edge offset.
# The certificate: 0.5 um overall accuracy, i.e. 0.01 % over the array's 5 mm, 0.005 % over 10 mm of ruler.

ARRAY_DOT_UM = 250.0
ARRAY_PITCH_UM = 500.0
ARRAY_N = 11
RULER_TICK_UM = 1000.0
RULER_SIDE_PX = (5, 18)      # the ticks are read this far either side of the ruler's line (short ticks reach ~25 px)
SCALE_TOL = 0.002            # the plan's expectation: within 0.2 % of 10.0 um/px


def find_array(T: np.ndarray, um_per_px: float) -> list[dict]:
    """The array's dots: dark, round, the right size; each centre refined by the 2-D edge fit."""
    R0 = ARRAY_DOT_UM / um_per_px / 2
    Ts = cv2.GaussianBlur(T, (0, 0), 1.0)
    n, lab, st, cen = cv2.connectedComponentsWithStats((Ts < 0.5).astype(np.uint8), connectivity=8)
    H, W = T.shape
    want = math.pi * R0 ** 2
    cand = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in st[i])
        if x <= 2 or y <= 2 or x + w >= W - 2 or y + h >= H - 2:
            continue
        if not 0.7 * want <= area <= 1.3 * want or max(w, h) / max(1, min(w, h)) > 1.25:
            continue
        cand.append((float(cen[i][0]), float(cen[i][1])))
    out = []
    for k, (cx, cy) in enumerate(cand):
        excl = _discs(T.shape, cand, [R0] * len(cand), 4.0, skip=(k,))
        f = fit_dot(T, cx, cy, R0, DOWN, exclude=excl, sector=False, band=8.0)
        if f["ok"]:
            out.append({"cx": f["cx"], "cy": f["cy"], "d_um": 2 * f["R_px"] * um_per_px,
                        "chi_um": chi_um(f["s_px"], um_per_px), "rms": f["rms_rel"]})
    return out


def index_lattice(pts: list[dict], pitch_px: float) -> tuple[np.ndarray, np.ndarray]:
    """(positions N x 2, lattice indices N x 2), the indices from 0, from the nearest-neighbour vectors."""
    P = np.array([[p["cx"], p["cy"]] for p in pts])
    d = []
    for i in range(len(P)):
        v = P - P[i]
        L = np.hypot(v[:, 0], v[:, 1])
        d += [v[j] for j in np.where((L > 0.8 * pitch_px) & (L < 1.2 * pitch_px))[0]]
    d = np.array(d)
    a1 = np.median(d[(np.abs(d[:, 0]) > np.abs(d[:, 1])) & (d[:, 0] > 0)], axis=0)
    a2 = np.median(d[(np.abs(d[:, 1]) > np.abs(d[:, 0])) & (d[:, 1] > 0)], axis=0)
    A = np.column_stack([a1, a2])
    p0 = P[np.argmin(np.hypot(*(P - P.mean(0)).T))]
    ij = np.rint(np.linalg.solve(A, (P - p0).T).T).astype(int)
    return P, ij - ij.min(0)


def fit_lattice(P: np.ndarray, ij: np.ndarray, shape, pitch_um: float = ARRAY_PITCH_UM) -> dict:
    """p = q + k1 |q - o|^2 (q - o), q = c + M (ij - centre) pitch: c (px), M (px per um, 2 x 2), k1 (1/px^2), o the
    frame's centre. um/px along each lattice axis = 1 / |M column|; the uncertainties from the fit's covariance."""
    from scipy.optimize import least_squares
    H, W = shape
    o = np.array([(W - 1) / 2, (H - 1) / 2])
    mid = (ij.max(0) + ij.min(0)) / 2
    U = (ij - mid) * pitch_um

    def model(p):
        c, M, k1 = p[:2], p[2:6].reshape(2, 2), p[6]
        q = c + U @ M.T
        r2 = ((q - o) ** 2).sum(1, keepdims=True)
        return q + k1 * r2 * (q - o)

    A0 = np.linalg.lstsq(np.column_stack([U, np.ones(len(U))]), P, rcond=None)[0]
    p0 = np.r_[A0[2], A0[:2].T.ravel(), 0.0]
    r = least_squares(lambda p: (model(p) - P).ravel(), p0, x_scale="jac")
    res = (model(r.x) - P)
    dof = max(1, res.size - len(r.x))
    s2 = float((res ** 2).sum() / dof)
    cov = np.linalg.pinv(r.jac.T @ r.jac) * s2
    M = r.x[2:6].reshape(2, 2)

    def um_per_px_axis(col):
        g = np.zeros(7)
        v = M[:, col]
        L = float(np.hypot(*v))
        g[2 + col], g[4 + col] = -v[0] / L ** 3, -v[1] / L ** 3     # d(1/L)/dM
        return 1 / L, float(math.sqrt(max(g @ cov @ g, 0.0)))

    sx, ex = um_per_px_axis(0)
    sy, ey = um_per_px_axis(1)
    rot = math.degrees(math.atan2(M[1, 0], M[0, 0]))
    shear = math.degrees(math.atan2(M[1, 1], M[0, 1]) - math.atan2(M[1, 0], M[0, 0])) - 90.0
    k1 = float(r.x[6])
    r_arr = float(np.hypot(*(P - o).T).max())
    r_corner = float(np.hypot(*o))
    return {"um_per_px_axis1": sx, "err_axis1": ex, "um_per_px_axis2": sy, "err_axis2": ey,
            "rotation_deg": rot, "shear_deg": shear, "k1_per_px2": k1, "k1_err": float(math.sqrt(max(cov[6, 6], 0))),
            "distortion_at_array_edge_pct": 100 * k1 * r_arr ** 2, "r_array_edge_px": r_arr,
            "distortion_at_frame_corner_pct_extrapolated": 100 * k1 * r_corner ** 2,
            "rms_px": float(np.sqrt((res ** 2).sum(1).mean())), "max_px": float(np.hypot(*res.T).max()),
            "n": int(len(P)), "residuals": res, "fitted": model(r.x), "centre_px": r.x[:2].tolist()}


def ruler_ticks(T: np.ndarray, x_lo: int, x_hi: int, um_per_px: float) -> dict:
    """The ruler running down the frame between x_lo and x_hi: its line, its ticks' centres along y (the darkness
    centroid of the median profile either side of the line), and the straight-line fit through them."""
    H, W = T.shape
    cols = np.median(T[:, x_lo:x_hi], axis=0)
    xl = x_lo + int(np.argmin(cols))
    a, b = RULER_SIDE_PX
    side = np.r_[np.arange(max(0, xl - b), xl - a + 1), np.arange(xl + a, min(W, xl + b + 1))]
    prof = np.median(T[:, side], axis=1)
    base = float(np.median(prof))
    dark = base - prof
    step = RULER_TICK_UM / um_per_px
    ys = []
    y = 0
    while y < H:
        lo, hi = max(0, int(y)), min(H, int(y + step))
        if hi - lo < 10:
            break
        k = lo + int(np.argmax(dark[lo:hi]))
        if dark[k] > 0.3 * base:
            w0, w1 = max(0, k - 5), min(H, k + 6)
            w = np.clip(dark[w0:w1], 0, None)
            ys.append(float((np.arange(w0, w1) * w).sum() / w.sum()))
        y = (k + step / 2) if dark[k] > 0.3 * base else hi
    ys = sorted(set(round(v, 4) for v in ys))
    if len(ys) < 3:
        return {"n": len(ys)}
    y0 = ys[0]
    n_idx = np.rint((np.array(ys) - y0) / step).astype(int)
    A = np.column_stack([np.ones(len(ys)), n_idx])
    coef, *_ = np.linalg.lstsq(A, np.array(ys), rcond=None)
    res = np.array(ys) - A @ coef
    dof = max(1, len(ys) - 2)
    s2 = float((res ** 2).sum() / dof)
    cov = np.linalg.inv(A.T @ A) * s2
    px_per_tick = float(coef[1])
    return {"x_line": xl, "n": len(ys), "y": ys, "index": n_idx.tolist(), "residuals_px": res.tolist(),
            "um_per_px": RULER_TICK_UM / px_per_tick,
            "err": RULER_TICK_UM / px_per_tick ** 2 * float(math.sqrt(cov[1, 1])),
            "rms_px": float(np.sqrt((res ** 2).mean()))}


def phase4(out_root: Path, max_frames: int = MAX_FRAMES) -> dict:
    import csv
    import sizer_calibration as sc
    out_root = Path(out_root)
    R1, dots, caps, junk = _load_phase1(out_root)
    out = out_root / "phase4"
    out.mkdir(parents=True, exist_ok=True)
    um = float(R1["um_per_px"])
    allc = [c for c in bc.find_captures([Path(R1["day"])]) if c.target == "reticle"]
    arr = [c for c in allc if c.kind == "array"]
    if len(arr) != 1:
        raise ReticleError(f"expected one 'RETICLE array' capture, found {len(arr)}")
    img_a = bc.average_frames(arr[0].run, max_frames)
    Ta = transmission(img_a)

    # 1. the array
    pts = find_array(Ta, um)
    P, ij = index_lattice(pts, ARRAY_PITCH_UM / um)
    lat = fit_lattice(P, ij, Ta.shape)
    complete = len(pts) == ARRAY_N ** 2 and len({tuple(x) for x in ij.tolist()}) == ARRAY_N ** 2
    # 2. the rulers: right of the array frame; left of every column capture (z)
    rul_a = ruler_ticks(Ta, 1450, 1650, um)
    zcaps = sorted((c for c in allc if c.kind == "z"), key=lambda c: c.z_mm)
    rul_z = []
    for c in zcaps:
        T = load_T(out_root, c.run.name, bc.average_frames(c.run, max_frames), fixed_pattern=True) \
            if (out_root / "phase2" / "background" / f"{c.run.name}.npy").is_file() \
            else transmission(bc.average_frames(c.run, max_frames))
        r = ruler_ticks(T, 300, 480, um)
        r["z_mm"] = c.z_mm
        rul_z.append(r)
    zr = [r for r in rul_z if "um_per_px" in r]
    zz = np.array([r["z_mm"] for r in zr])
    sz = np.array([r["um_per_px"] for r in zr])
    slope_z = float(np.polyfit(zz, sz, 1)[0]) if len(zr) >= 3 else float("nan")
    at0 = next((r for r in zr if r["z_mm"] == 0.0), None)
    # 3. the column dots' sizes at focus (Phase 3: whole circle, valid, >= 224 um)
    sizes_fit = None
    p3 = out_root / "phase3" / "reticle_through_focus.csv"
    if p3.is_file():
        with open(p3, newline="", encoding="utf-8") as fh:
            rr = [r for r in csv.DictReader(fh) if r["arc"] == "full" and r["valid"] == "True"
                  and float(r["z_mm"]) == 0.0 and float(r["nominal_um"]) >= 224.0]
        if len(rr) >= 3:
            x = np.array([float(r["nominal_um"]) for r in rr])
            y = np.array([float(r["d_l0.50"]) for r in rr])
            (k, b), cov = np.polyfit(x, y, 1, cov=True)
            sizes_fit = {"n": len(rr), "slope": float(k), "offset_um": float(b), "um_per_px": um / float(k),
                         "err": um / float(k) ** 2 * float(math.sqrt(cov[0, 0]))}

    # the value for profile v2: the array (both axes, the centre of the field), weighted
    w1, w2 = 1 / lat["err_axis1"] ** 2, 1 / lat["err_axis2"] ** 2
    best = (lat["um_per_px_axis1"] * w1 + lat["um_per_px_axis2"] * w2) / (w1 + w2)
    best_err_fit = 1 / math.sqrt(w1 + w2)
    cert_err = 0.5 / (ARRAY_PITCH_UM * (ARRAY_N - 1)) * best          # 0.5 um over the array's 5 mm
    best_err = math.sqrt(best_err_fit ** 2 + cert_err ** 2)
    xy_diff = lat["um_per_px_axis1"] / lat["um_per_px_axis2"] - 1
    estimates = [("array, along x (centre-left)", lat["um_per_px_axis1"], lat["err_axis1"]),
                 ("array, along y (centre-left)", lat["um_per_px_axis2"], lat["err_axis2"])]
    if "um_per_px" in rul_a:
        estimates.append(("ruler, along y (right edge, x~%d)" % rul_a["x_line"], rul_a["um_per_px"], rul_a["err"]))
    if at0:
        estimates.append(("ruler, along y (left edge, x~%d, z 0)" % at0["x_line"], at0["um_per_px"], at0["err"]))
    if sizes_fit:
        estimates.append(("column dots' sizes at focus (x and y)", sizes_fit["um_per_px"], sizes_fit["err"]))

    figs = figures_phase4(out, Ta, pts, lat, rul_a, rul_z, estimates, best, best_err, um)
    rows = [{"x": p["cx"], "y": p["cy"], "i": int(a), "j": int(b2), "d_um": p["d_um"], "chi_um": p["chi_um"],
             "res_x_px": float(e[0]), "res_y_px": float(e[1])}
            for p, (a, b2), e in zip(pts, ij.tolist(), lat["residuals"])]
    bc._write_csv(out / "array_dots.csv", [{k: _r(v, 4) for k, v in r.items()} for r in rows])
    bc._write_csv(out / "ruler_by_z.csv", [{"z_mm": r["z_mm"], "x_line": r.get("x_line"), "ticks": r["n"],
                                            "um_per_px": _r(r.get("um_per_px", float("nan")), 5),
                                            "err": _r(r.get("err", float("nan")), 5),
                                            "rms_px": _r(r.get("rms_px", float("nan")), 4)} for r in rul_z])
    lat_out = {k: (float(f"{v:.8g}") if isinstance(v, float) else v) for k, v in lat.items()
               if k not in ("residuals", "fitted")}
    have = {tuple(x) for x in ij.tolist()}
    missing = [[i, j] for i in range(ARRAY_N) for j in range(ARRAY_N) if (i, j) not in have]
    vals = [v for _w, v, _e in estimates]
    spread = max(vals) - min(vals)
    R = {"phase": 4, "version": VERSION, "written": datetime.now().isoformat(timespec="seconds"),
         "um_per_px_v1": um, "um_per_px_v2": round(best, 4), "um_per_px_v2_err": round(best_err, 4),
         "change_from_v1_pct": round(100 * (best / um - 1), 3), "x_vs_y_pct": round(100 * xy_diff, 3),
         "estimates_spread": round(spread, 5), "estimates_spread_pct": round(100 * spread / best, 4),
         "array": {**lat_out, "complete": complete, "missing_ij": missing, "capture": arr[0].run.name,
                   "chi_median_um": _r(float(np.median([p["chi_um"] for p in pts])), 2),
                   "d_median_um": _r(float(np.median([p["d_um"] for p in pts])), 2)},
         "ruler_right_array_frame": {k: _r(v, 6) for k, v in rul_a.items() if k in ("x_line", "n", "um_per_px", "err", "rms_px")},
         "ruler_left_by_z": {"slope_um_per_px_per_mm": _r(slope_z, 7),
                             "telecentric_pct_over_12mm": _r(100 * slope_z * 12 / um, 4),
                             "mean": _r(float(sz.mean()), 5) if len(sz) else None,
                             "at_z0": _r(at0["um_per_px"], 5) if at0 else None},
         "column_sizes": sizes_fit,
         "estimates": [{"what": w, "um_per_px": round(v, 5), "err": round(e, 5)} for w, v, e in estimates],
         "certificate_err_um_per_px": round(cert_err, 5),
         "files": [p.name for p in figs] + ["array_dots.csv", "ruler_by_z.csv", "scale.json"]}
    (out / "scale.json").write_text(json.dumps(R, indent=2, default=float), encoding="utf-8")
    (out / "report.md").write_text(report_phase4(R), encoding="utf-8")
    R["_out"] = out
    return R


def figures_phase4(out, Ta, pts, lat, rul_a, rul_z, estimates, best, best_err, um) -> list[Path]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    files = []
    # 1. the array: centres (green), the fitted lattice (red), the residuals x 200 (blue)
    P = np.array([[p["cx"], p["cy"]] for p in pts])
    x0, y0 = int(P[:, 0].min() - 40), int(P[:, 1].min() - 40)
    x1, y1 = int(P[:, 0].max() + 40), int(P[:, 1].max() + 40)
    sc_ = 2.0
    t, cx0, cy0 = _crop_up(Ta, x0, y0, x1, y1, sc_)
    for (px, py), (fx, fy), (ex, ey) in zip(P, lat["fitted"], lat["residuals"]):
        X, Y = (px - cx0 + 0.5) * sc_, (py - cy0 + 0.5) * sc_
        cv2.circle(t, (int(X), int(Y)), 5, GREEN, 1, cv2.LINE_AA)
        cv2.drawMarker(t, (int((fx - cx0 + 0.5) * sc_), int((fy - cy0 + 0.5) * sc_)), RED, cv2.MARKER_CROSS, 8, 1)
        cv2.arrowedLine(t, (int(X), int(Y)), (int(X + 200 * ex * sc_), int(Y + 200 * ey * sc_)), BLUE, 2,
                        cv2.LINE_AA, tipLength=0.25)
    _text(t, f"{lat['n']} dots. Green = measured centre, red = the fitted grid, blue = the miss x 200 "
             f"(rms {lat['rms_px']:.3f} px)", 8, 22, BLACK, 0.55)
    _text(t, f"um/px: {lat['um_per_px_axis1']:.4f} along x, {lat['um_per_px_axis2']:.4f} along y; rotation "
             f"{lat['rotation_deg']:+.3f} deg, shear {lat['shear_deg']:+.3f} deg", 8, 46, BLACK, 0.55)
    p = out / "1_array_fit.png"
    cv2.imwrite(str(p), t)
    files.append(p)

    # 2. the rulers: tick residuals; the scale against z (telecentric)
    fig, axs = plt.subplots(1, 3, figsize=(18, 4.8))
    z0 = next((r for r in rul_z if r["z_mm"] == 0.0 and "um_per_px" in r), None)
    for r, lab in ((z0, "left ruler, z 0 (column capture)"), (rul_a if "um_per_px" in rul_a else None,
                                                             "right ruler (array capture)")):
        if r:
            axs[0].plot(r["y"], np.array(r["residuals_px"]) * um, "o-",
                        label=f"{lab}: {r['um_per_px']:.4f} +- {r['err']:.4f} um/px, rms {r['rms_px'] * um:.2f} um")
    axs[0].axhline(0, color="k", lw=0.5)
    axs[0].set_xlabel("tick position down the frame (px)")
    axs[0].set_ylabel("tick off the straight line (um)")
    axs[0].set_title("The 1 mm ticks against a constant scale", fontsize=10)
    axs[0].legend(fontsize=7)
    zr = [r for r in rul_z if "um_per_px" in r]
    axs[1].errorbar([r["z_mm"] for r in zr], [r["um_per_px"] for r in zr], yerr=[r["err"] for r in zr], fmt="o")
    axs[1].axhline(um, color="0.5", lw=0.8, ls="--", label=f"profile v1: {um}")
    axs[1].set_xlabel("z (mm)")
    axs[1].set_ylabel("um/px (left ruler)")
    axs[1].set_title("Scale against depth (a telecentric lens: flat)", fontsize=10)
    axs[1].legend(fontsize=8)
    for k, (w, v, e) in enumerate(estimates):
        axs[2].errorbar(v, k, xerr=e, fmt="o", capsize=3)
    axs[2].set_yticks(range(len(estimates)), [w for w, _v, _e in estimates], fontsize=7)
    axs[2].axvline(um, color="0.5", lw=0.8, ls="--", label=f"v1 {um}")
    axs[2].axvspan(best - best_err, best + best_err, color="C2", alpha=0.25, label=f"v2 {best:.4f} +- {best_err:.4f}")
    axs[2].set_xlabel("um/px")
    axs[2].set_title("Every estimate (bars: 1 sigma from each fit)", fontsize=10)
    axs[2].legend(fontsize=7)
    fig.tight_layout()
    p = out / "2_rulers_and_scale.png"
    fig.savefig(p, dpi=110)
    plt.close(fig)
    files.append(p)
    return files


def report_phase4(R: dict) -> str:
    a = R["array"]
    rz = R["ruler_left_by_z"]
    L = ["# Reticle Phase 4: scale and distortion",
         "",
         f"`reticle_calibration.py` {R['version']}, {R['written']}.",
         "",
         f"**um/px for profile v2: {R['um_per_px_v2']} +- {R['um_per_px_v2_err']}** (v1: {R['um_per_px_v1']}; "
         f"{R['change_from_v1_pct']:+.3f} %). From the dot array, both axes weighted; the error includes the "
         f"certificate's 0.5 um over the array's 5 mm ({R['certificate_err_um_per_px']} um/px). The independent "
         f"estimates below span {R['estimates_spread']} um/px ({R['estimates_spread_pct']} %): a fairer uncertainty "
         "than the fit's, since they come from different places in the field and two seatings of the slide.",
         "",
         "## The dot array",
         "",
         f"`{a['capture']}`: {a['n']} of 121 dots used" + ("" if a["complete"] else
         f" (left out as not round, (i, j) = {a['missing_ij']}: on 2026-11-23 each had a dust speck touching its edge)") +
         "; "
         f"blur at the array chi {a['chi_median_um']} um (2 sigma); dot diameter {a['d_median_um']} um (nominal 250, "
         "half-level, with the edge offset in it).",
         "",
         f"- um/px along x {a['um_per_px_axis1']:.5f} +- {a['err_axis1']:.5f}, along y {a['um_per_px_axis2']:.5f} +- "
         f"{a['err_axis2']:.5f}: x and y differ by {R['x_vs_y_pct']:+.3f} %.",
         f"- Rotation {a['rotation_deg']:+.3f} deg (the slide against the sensor; turned 180 degrees for this capture), "
         f"shear {a['shear_deg']:+.4f} deg.",
         f"- Radial distortion k1 {a['k1_per_px2']:.3e} +- {a['k1_err']:.1e} /px^2: {a['distortion_at_array_edge_pct']:+.3f} % "
         f"at the array's farthest dot ({a['r_array_edge_px']:.0f} px from the centre); extrapolated to the frame's corner "
         f"{a['distortion_at_frame_corner_pct_extrapolated']:+.3f} % (an extrapolation: the array covers the centre-left "
         "5 x 5 mm only).",
         f"- Fit residuals: rms {a['rms_px']:.3f} px, worst {a['max_px']:.3f} px.",
         "",
         "## The rulers (vertical scale at both sides of the field)",
         "",
         f"- Right side (array capture, line at x {R['ruler_right_array_frame'].get('x_line')}): "
         f"{R['ruler_right_array_frame'].get('um_per_px')} +- {R['ruler_right_array_frame'].get('err')} um/px from "
         f"{R['ruler_right_array_frame'].get('n')} ticks.",
         f"- Left side (column captures): {rz['at_z0']} at z 0; the mean over the 19 depths {rz['mean']}. Against z: "
         f"{rz['slope_um_per_px_per_mm']} um/px per mm, i.e. {rz['telecentric_pct_over_12mm']:+.4f} % over the 12 mm "
         "(the 1792 um dot said 0.07 %).",
         "",
         "## Every estimate",
         "",
         "| What | um/px | +- (fit) |",
         "|---|---|---|"]
    for e in R["estimates"]:
        L.append(f"| {e['what']} | {e['um_per_px']:.5f} | {e['err']:.5f} |")
    if R.get("column_sizes"):
        cs = R["column_sizes"]
        L += ["", f"The column dots' sizes: d_l0.50 = {cs['slope']:.5f} x nominal {cs['offset_um']:+.2f} um "
                  f"({cs['n']} dots, 224-1792 um, whole circle, z 0): the slope is the scale, the intercept the edge "
                  "offset (Phase 1 found +3.9 um on the rough background)."]
    L += ["",
          "## What is and isn't known",
          "",
          "- The scale at the centre-left of the field (the array) and along y at both sides (the rulers).",
          "- Distortion only over the array's 5 x 5 mm; beyond it, an extrapolation of one radial term.",
          "- With the slide turned 180 degrees and re-seated for the array, its z can differ from the column's; the "
          "lens is telecentric (the ruler against z), so the scale doesn't care.",
          "- Not through the new box's 5 mm wall (the offcut check is still open).",
          "",
          "## Pictures to check by eye",
          "",
          "1. `1_array_fit.png`: the array, each dot's measured centre (green), the fitted grid (red) and the miss "
          "magnified 200 times (blue arrows). The arrows should be short and point every which way; a pattern (all "
          "outward, all one way) would mean distortion or a wrong scale.",
          "2. `2_rulers_and_scale.png`: the ruler ticks against a straight line; the scale against depth; every "
          "estimate side by side.",
          ""]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("day", type=Path, help="the folder holding the RETICLE captures (run folders)")
    ap.add_argument("--out", type=Path, required=True, help="the analysis folder (each phase writes a subfolder)")
    ap.add_argument("--phase", type=int, choices=[1, 2, 3, 4], required=True, help="which phase to run")
    ap.add_argument("--targets", type=Path, default=None,
                    help="targets.json (default: the first found in the day folder or its parents)")
    ap.add_argument("--max-frames", type=int, default=MAX_FRAMES, help="frames averaged per capture")
    a = ap.parse_args()
    if a.phase == 4:
        R = phase4(a.out, a.max_frames)
        a4 = R["array"]
        print(f"um/px v2 {R['um_per_px_v2']} +- {R['um_per_px_v2_err']} ({R['change_from_v1_pct']:+.3f} % from v1); "
              f"x {a4['um_per_px_axis1']:.5f}, y {a4['um_per_px_axis2']:.5f} ({R['x_vs_y_pct']:+.3f} %); distortion "
              f"{a4['distortion_at_array_edge_pct']:+.3f} % at the array's edge; rulers: right "
              f"{R['ruler_right_array_frame'].get('um_per_px')}, left z0 {R['ruler_left_by_z']['at_z0']}; written to "
              f"{R['_out']}")
        return
    if a.phase == 3:
        R = phase3(a.out, a.max_frames)
        cc = R["cross_check"]
        print(f"cross-check side vs full: size {100 * cc['worst_d50']:.2f} %, chi converted "
              f"{100 * cc['worst_chi_unseen_dots']:.2f} % (unseen dots) / {100 * cc['worst_chi_leave_one_out']:.2f} % "
              f"(leave-one-out), unconverted {100 * cc['worst_chi_unconverted']:.2f} % "
              f"({'PASS' if cc['passes'] else 'FAIL'}); k dots {R['k_dots_median']} vs beads {R['k_beads_median']} um/mm; "
              f"pairs {R['pair_ratio_median']}; written to {R['_out']}")
        return
    if a.phase == 2:
        R = phase2(a.out, a.max_frames)
        print(f"surface {' '.join(str(v) for v in R['method'])}; backlight level next to the edges within "
              f"{100 * R['edge_level_worst']:.2f} %, hidden patches within {100 * R['hidden_level_worst']:.2f} % "
              f"({'PASS' if R['passes'] else 'FAIL'} at {100 * FLAT_TOL:.1f} %); the glass's own texture up to "
              f"{100 * R['edge_texture_worst']:.2f} %; written to {R['_out']}")
        return
    R = phase1(a.day, a.out, a.targets, a.max_frames)
    print(f"identified: {', '.join(f'{s:g}' for s in R['identified_um'])} um")
    for k, v in R["failed"].items():
        print(f"  {k} um failed: {v}")
    print(f"drift {R['drift']['dx']['px_per_mm']:+.3f} / {R['drift']['dy']['px_per_mm']:+.3f} px/mm; "
          f"check dots within {R['check_worst_px']} px; written to {R['_out']}")


if __name__ == "__main__":
    main()
