"""reticle_calibration.py (PS20 reticle analysis, Phase 1, 2026-12-01): a synthetic dot column built like the PS20's
(the sheet's root-2 sizes, each centre one larger-dot diameter below the last, a slight tilt, a cut 2534 um dot at
the top, dust, a backlight gradient, Gaussian blur, 10 um pixels by area). Identification and the carried offset
must give back what was put in."""
from __future__ import annotations

import math

import cv2
import numpy as np
import pytest

from src.ai.Taguchi_Analysis_UI import pipeline_spec as spec

rc = spec.rdc_module("reticle_calibration")
UP = 4
SIZES = [3583.3, 2533.8, 1791.7, 1266.9, 895.9, 633.5, 447.9, 316.7, 224.0, 158.4, 112.0,
         79.2, 56.0, 39.6, 28.0, 19.8, 14.0, 9.9, 7.0, 4.9, 3.5]
TILT_DEG = 0.6


def _centres(anchor=(200.3, 150.6), tilt_deg=TILT_DEG):
    u = np.array([math.sin(math.radians(tilt_deg)), math.cos(math.radians(tilt_deg))])
    desc = [s for s in SIZES if s <= 1791.8]
    c = [np.array(anchor)]
    for k in range(1, len(desc)):
        c.append(c[-1] + desc[k - 1] / 10.0 * u)
    up = np.array(anchor) - 2533.8 / 10.0 * u
    return desc, c, up


def _image(shift=(0.0, 0.0), sigma_px=0.6, H=820, W=400, seed=1):
    desc, cs, up = _centres()
    yy, xx = np.mgrid[0:H * UP, 0:W * UP]
    xs, ys = (xx + 0.5) / UP - 0.5 - shift[0], (yy + 0.5) / UP - 0.5 - shift[1]
    m = np.zeros((H * UP, W * UP), bool)
    for s, c in list(zip(desc, cs)) + [(2533.8, up)]:
        m |= (xs - c[0]) ** 2 + (ys - c[1]) ** 2 <= (s / 20.0) ** 2
    rng = np.random.default_rng(seed)
    for _ in range(25):                                    # dust specks away from the column
        x, y = rng.uniform(20, 120), rng.uniform(20, H - 20)
        m |= (xs - x) ** 2 + (ys - y) ** 2 <= 1.2 ** 2
    t = np.where(m, 0.04, 1.0).astype(np.float32)
    t = cv2.GaussianBlur(t, (0, 0), sigma_px * UP)
    t = cv2.resize(t, (W, H), interpolation=cv2.INTER_AREA)
    bg = 1000.0 * (1 + 0.04 * np.linspace(0, 1, W))[None, :] * (1 + 0.02 * np.linspace(0, 1, H))[:, None]
    return (t * bg + rng.normal(0, 1.0, (H, W))).astype(np.float32), desc, cs


@pytest.fixture(scope="module")
def focus():
    img, desc, cs = _image()
    T = rc.transmission(img)
    return T, rc.identify_column(T, SIZES, 10.0), desc, cs


def test_identifies_the_column(focus):
    T, ref, desc, cs = focus
    got = {d["nominal_um"]: d for d in ref["dots"]}
    for s in [s for s in desc if s >= 79.2]:
        d = got[s]
        assert d["identified"], (s, d["why"])
        k = desc.index(s)
        assert math.hypot(d["cx"] - cs[k][0], d["cy"] - cs[k][1]) < 0.15, s
        assert abs(d["d_um"] / s - 1) < 0.01, (s, d["d_um"])
    assert abs(ref["tilt_deg"] - TILT_DEG) < 0.05


def test_mask_leaves_the_identified_dots_and_keeps_the_rest(focus):
    T, ref, desc, cs = focus
    for d in ref["dots"]:
        if d["identified"]:
            assert not ref["junk"][int(round(d["cy"])), int(round(d["cx"]))]
    _, _, up = _centres()
    assert ref["junk"][2, int(round(up[0]))]               # the cut 2534 um dot
    assert ref["junk"][:, :140].sum() > 25                 # the dust


def test_carry_recovers_a_known_shift_off_focus(focus):
    _, ref, _, _ = focus
    img, _, _ = _image(shift=(3.3, -1.7), sigma_px=2.2)
    cr = rc.carry(rc.transmission(img), ref, 10.0)
    assert abs(cr["dx"] - 3.3) < 0.1 and abs(cr["dy"] + 1.7) < 0.1
    assert cr["check_worst_px"] < 0.3
    assert abs(cr["anchor_chi_um"] - 2 * 2.2 * 10) < 3.0


def test_capture_mask_moves_and_grows():
    base = np.zeros((50, 50), bool)
    base[25, 25] = True
    m = rc.capture_mask(base, 4.0, -3.0, 30.0, 10.0)        # grown by 2 chi = 6 px
    assert m[22, 29] and m[22, 35] and not m[22, 36] and m[22, 23] and not m[22, 22]


# ---- Phase 2: the background ----------------------------------------------------------------------------------

def _phase2_scene(seed=3, H=420, W=600):
    """A known backlight (gradient + a broad bump), two opaque discs blurred (sigma 2 px) with a +2 % bright fringe
    outside their edges, 40 dust specks on clear glass, 0.3 % noise."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    B = 1000 * (1 + 0.04 * xx / W + 0.02 * yy / H + 0.01 * np.exp(-((xx - 420) ** 2 + (yy - 150) ** 2) / (2 * 120 ** 2)))
    discs = [((200.0, 180.0), 60.0), ((200.0, 330.0), 30.0)]
    T = np.ones((H, W), np.float32)
    for (cx, cy), R in discs:
        r = np.hypot(xx - cx, yy - cy)
        T = T * (0.05 + 0.95 * 0.5 * (1 + np.vectorize(math.erf)((r - R) / (2.0 * math.sqrt(2)))))
        T = T + 0.02 * np.exp(-((r - R - 4.0) / 2.0) ** 2)
    specks = []
    while len(specks) < 40:
        x, y = rng.uniform(20, W - 20), rng.uniform(20, H - 20)
        if all(math.hypot(x - c[0], y - c[1]) > R + 30 for c, R in discs):
            specks.append((x, y))
    m = np.zeros((H, W), np.float32)
    for x, y in specks:
        cv2.circle(m, (int(round(x)), int(round(y))), 2, 1.0, -1)
    T = T * (1 - 0.4 * cv2.GaussianBlur(m, (0, 0), 1.5))
    img = (T * B + rng.normal(0, 3.0, (H, W))).astype(np.float32)
    return img, B, discs, specks


def test_phase2_background_matches_the_backlight_and_finds_the_dust():
    img, B, discs, specks = _phase2_scene()
    layout = ([c for c, _ in discs], [R for _, R in discs])
    none = np.zeros(img.shape, bool)
    b = rc.background_capture(img, 0.0, 0.0, 40.0, layout, none, none, (0.0, 1.0), 10.0, ("gauss", 40))
    est = rc.upsample(b["bg_small"], img.shape)
    yy, xx = np.mgrid[0:img.shape[0], 0:img.shape[1]]
    near = np.zeros(img.shape, bool)
    for (cx, cy), R in discs:
        near |= np.hypot(xx - cx, yy - cy) < R + 60          # under the dots and round them
    err = np.abs(est / B - 1)
    assert err[near].max() < 0.004, err[near].max()
    assert b["ring_px"] >= 10                                 # past the fringe (edge sigma 2 px, fringe at +4 px)
    found = sum(b["dust"][int(round(y)), int(round(x))] for x, y in specks)
    assert found >= 0.9 * len(specks), found
    for (cx, cy), R in discs:
        e = rc.edge_zone(img / est, b["valid"], (cx, cy), R, b["ring_px"])
        assert abs(e["worst_dev"]) < 0.003, e


# ---- Phase 3: the side arcs ----------------------------------------------------------------------------------

def _column_T(chi_um, H=820, W=400, inside=0.04):
    """The synthetic column as T (no backlight, no noise): Blaisot's Gaussian blur, sigma = chi / 2."""
    desc, cs, up = _centres()
    yy, xx = np.mgrid[0:H * UP, 0:W * UP]
    xs, ys = (xx + 0.5) / UP - 0.5, (yy + 0.5) / UP - 0.5
    m = np.zeros((H * UP, W * UP), bool)
    for s, c in list(zip(desc, cs)) + [(2533.8, up)]:
        m |= (xs - c[0]) ** 2 + (ys - c[1]) ** 2 <= (s / 20.0) ** 2
    t = np.where(m, inside, 1.0).astype(np.float32)
    t = cv2.GaussianBlur(t, (0, 0), chi_um / 2 / 10.0 * UP)
    return cv2.resize(t, (W, H), interpolation=cv2.INTER_AREA), desc, cs


def _measure(T, desc, cs, k, side, tau=0.04):
    u = (math.sin(math.radians(TILT_DEG)), math.cos(math.radians(TILT_DEG)))
    blank = rc._discs(T.shape, cs, [s / 20.0 for s in desc], rc.BLANK_PX, skip=(k,))
    return rc.measure_dot(T, cs[k][0], cs[k][1], desc[k] / 10.0, tau, blank, u, 10.0, side)


@pytest.mark.parametrize("chi", [15.0, 40.0])
def test_side_arcs_agree_with_the_whole_circle_on_a_big_dot(chi):
    T, desc, cs = _column_T(chi)
    f, s = _measure(T, desc, cs, 0, False), _measure(T, desc, cs, 0, True)
    assert abs(s["d_l0.50"] / f["d_l0.50"] - 1) < 0.002
    assert abs(s["chi_um"] / f["chi_um"] - 1) < 0.02
    assert abs(s["chi_um"] / chi - 1) < 0.08, s["chi_um"]


def test_side_arcs_see_past_the_neighbours_where_the_whole_circle_cannot():
    chi = 30.0
    T, desc, cs = _column_T(chi)
    k = desc.index(79.2)                                    # d / chi = 2.6: side arcs valid, full circle not
    f, s = _measure(T, desc, cs, k, False), _measure(T, desc, cs, k, True)
    assert abs(s["d_blaisot_um"] - 79.2) < abs(f["d_blaisot_um"] - 79.2)
    assert abs(s["d_blaisot_um"] / 79.2 - 1) < 0.04, s["d_blaisot_um"]
    assert abs(s["chi_um"] / chi - 1) < 0.10, s["chi_um"]


# ---- Phase 4: scale and distortion ----------------------------------------------------------------------------

def _supersampled(H, W, mask_fn, sigma_px=0.6, U8=8):
    """T (opaque 0.04 on 1) of the shapes mask_fn(xs, ys) draws on an 8x grid, blurred and averaged down."""
    yy, xx = np.mgrid[0:H * U8, 0:W * U8]
    xs, ys = (xx + 0.5) / U8 - 0.5, (yy + 0.5) / U8 - 0.5
    t = cv2.GaussianBlur(np.where(mask_fn(xs, ys), 0.04, 1.0).astype(np.float32), (0, 0), sigma_px * U8)
    return cv2.resize(t, (W, H), interpolation=cv2.INTER_AREA)


def test_lattice_fit_gives_back_the_scale_rotation_and_distortion():
    H, W = 640, 700
    sx, sy, rot, k1 = 9.98, 10.01, math.radians(0.4), 2e-8            # um/px each axis, rotation, 1/px^2
    o = np.array([(W - 1) / 2, (H - 1) / 2])
    c = np.array([300.3, 318.6])                                       # off the frame's centre, as the real array
    R = np.array([[math.cos(rot), -math.sin(rot)], [math.sin(rot), math.cos(rot)]])
    centres = []
    for i in range(11):
        for j in range(11):
            q = c + R @ np.array([(i - 5) * 500 / sx, (j - 5) * 500 / sy])
            centres.append(q + k1 * ((q - o) ** 2).sum() * (q - o))

    def mask(xs, ys):
        m = np.zeros(xs.shape, bool)
        for q in centres:
            m |= (xs - q[0]) ** 2 + (ys - q[1]) ** 2 <= 12.5 ** 2
        return m

    T = _supersampled(H, W, mask)
    pts = rc.find_array(T, 10.0)
    assert len(pts) == 121
    P, ij = rc.index_lattice(pts, 50.0)
    lat = rc.fit_lattice(P, ij, T.shape)
    assert abs(lat["um_per_px_axis1"] / sx - 1) < 2e-4 and abs(lat["um_per_px_axis2"] / sy - 1) < 2e-4, lat
    assert abs(lat["rotation_deg"] - 0.4) < 0.01
    assert abs(lat["k1_per_px2"] - k1) < 0.5e-8
    assert lat["rms_px"] < 0.02


def test_ruler_gives_back_the_scale():
    H, W, s = 1152, 200, 10.013

    def mask(xs, ys):
        m = np.abs(xs - 100) <= 1.0                                    # the ruler's line, 20 um
        for n in range(11):                                            # ticks every 1 mm, long and short
            m |= (np.abs(ys - (30.4 + n * 1000 / s)) <= 1.0) & (np.abs(xs - 100) <= (50 if n % 2 == 0 else 25))
        return m

    r = rc.ruler_ticks(_supersampled(H, W, mask), 50, 150, 10.0)
    assert r["n"] == 11 and abs(r["x_line"] - 100) <= 1
    assert abs(r["um_per_px"] / s - 1) < 1e-4, r["um_per_px"]
