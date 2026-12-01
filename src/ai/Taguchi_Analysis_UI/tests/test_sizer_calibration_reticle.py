"""sizer_calibration.py with the PS20 reticle's chrome dots (profile v2, 2026-12-01): the dot rows are filed under the
chi a SPHERE shows at the same distance from focus, and moved by one edge shift so that the small dots read, at
focus, what the beads' common edge makes a sphere read (zero); a thin bead node gives way to a dot node next to it."""
from __future__ import annotations

import math

import pytest

from src.ai.Taguchi_Analysis_UI import pipeline_spec as spec

sc = spec.rdc_module("sizer_calibration")
CURVE = {"chi0_um": 13.0, "k_minus": 10.0, "k_plus": 9.0, "fits": []}
EDGE = {"column": "d_l0.50", "offset_um": 5.0, "base": "halfmax"}


def _bead(s, z, d, bead=1, group="day/mix"):
    return {"certified_um": s, "z_mm": z, "d_l0.50": d, "chi_um": 13.0, "group": group, "bead": bead}


def test_the_sphere_curve_is_used_each_side_of_focus():
    assert sc.sphere_chi(0.0, CURVE) == pytest.approx(13.0)
    assert sc.sphere_chi(-2.0, CURVE) == pytest.approx(math.hypot(13.0, 20.0))
    assert sc.sphere_chi(+2.0, CURVE) == pytest.approx(math.hypot(13.0, 18.0))


def test_dot_rows_are_filed_by_depth_and_shifted_to_the_sphere_edge():
    # dots read 3 um more than a sphere's edge at focus (+ the beads' offset), growing 1 um per mm off focus
    dots = []
    for s in (56.0, 79.2, 112.0, 316.7):
        for z in (-4.0, -2.0, -1.0, -0.5, 0.0, 0.5, 1.0, 2.0, 4.0):
            dots.append({"nominal_um": s, "z_mm": z, "d_l0.50": s + 5.0 + 3.0 + abs(z),
                         "chi_table_um": math.hypot(12.0, 8.5 * z), "dot": 1})
    B = {"through": []}
    rows, info = sc.dot_rows(dots, B, EDGE, CURVE)
    assert info["shift_um"] == pytest.approx(3.0 + 0.5, abs=0.3)       # median over |z| <= 1 mm: 3 + median|z|
    assert {r["certified_um"] for r in rows} == {79.2, 112.0, 316.7}     # 56 sets the shift, makes no row
    r = next(r for r in rows if r["certified_um"] == 112.0 and r["z_mm"] == -2.0)
    assert r["chi_um"] == pytest.approx(sc.sphere_chi(-2.0 - info["zf_dot_mm"], CURVE), rel=1e-6)
    assert r["d_l0.50"] - 5.0 - 112.0 == pytest.approx(3.0 + 2.0 - info["shift_um"], abs=1e-9)


def test_a_thin_bead_node_gives_way_to_a_dot_node_beside_it():
    beads = [_bead(37.36, 0.0, 42.0, b) for b in range(12)] + [_bead(76.39, 0.0, 81.0, b) for b in range(2)]
    extra = [{"certified_um": 79.2, "z_mm": 0.0, "d_l0.50": 84.0, "chi_um": 13.0, "group": "reticle", "bead": 3}]
    rows, dropped = sc._with_dots(beads, extra)
    assert dropped == [76.39]
    assert {r["certified_um"] for r in rows} == {37.36, 79.2}
