# Reticle (PS20) analysis: the plan (2026-11-23)

For Ben and Claude on the Mac, the afternoon after the session. Read this, then `docs/STATUS.md` (the 12:05 entry)
and `docs/notes/2026-11-23_reticle_session_prep.md` ("Found at the rig"). **Phase-gated: do one phase, report, stop
for Ben's go.** Nothing here touches the captures; every output goes to the analysis folder below.

## The goal

Optics profile v2 for the current lens, for the new box's runs before January:
- the defocus look-up table's **top end** from the chrome dots (79 → 1792 µm), replacing the 2-bead 76.39 µm row
  that every larger size now reuses;
- the **scale** from the dot array;
- an answer to **why chrome and beads read different blur** (below), because that decides how dot rows go into a
  table indexed by the χ measured on droplets.

**Not in scope:**
- the small end, which stays with the beads (37.36 µm, 108 beads; 56.28 µm, 31 beads);
- re-measuring existing runs (Ben, 2026-11-23);
- a whole-column model of the merged small dots (decided against: nothing to check it on).

## The data

**Captures:** `/Volumes/LaCie/Calibration/Imaging Work/2026/11/23/` (on Windows: `E:\...`). There are 20 static GUI_Clean
runs. Notes are in each `run_summary.xlsx`, one `.cine` in `shadowgraph/raw/CINE/`:
- 59 frames, 390 fps, 4 µs, 2048 × 1152;
- auto exposure off;
- background 1376–1378 counts, dots ~50;
- frame-to-frame flicker ≤ 0.05 %.

| Run folder (`…_0sccm_norpm_0sps_or2_bh0.5`) | Notes | Quick-look χ, 1792 µm dot (µm) | Its diameter (µm) | Its centre (px) |
|---|---|---|---|---|
| 113042 | RETICLE z-6.00 | 47.8 | 1796.5 | 791.7, 215.3 |
| 113521 | RETICLE z-5.00 | 40.7 | 1797.1 | 790.9, 215.0 |
| 113614 | RETICLE z-4.00 | 33.6 | 1797.4 | 790.1, 214.7 |
| 113654 | RETICLE z-3.00 | 26.6 | 1797.6 | 789.4, 214.3 |
| 113741 | RETICLE z-2.00 | 20.1 | 1797.1 | 788.4, 213.9 |
| 113817 | RETICLE z-1.50 | 17.0 | 1796.6 | 788.1, 213.8 |
| 113854 | RETICLE z-1.00 | 14.2 | 1795.8 | 787.8, 213.6 |
| 113933 | RETICLE z-0.50 | 11.8 | 1794.6 | 787.5, 213.6 |
| 114013 | RETICLE z-0.25 | 11.0 | 1794.1 | 787.3, 213.4 |
| 114109 | RETICLE z+0.00 | 11.1 | 1794.1 | 787.0, 213.4 |
| 114154 | RETICLE z+0.25 | 11.8 | 1794.8 | 787.0, 213.2 |
| 114243 | RETICLE z+0.50 | 12.7 | 1795.7 | 786.7, 213.2 |
| 114346 | RETICLE z+1.00 | 15.1 | 1796.9 | 786.4, 213.1 |
| 114506 | RETICLE z+1.50 | 17.9 | 1797.7 | 786.0, 212.9 |
| 114612 | RETICLE z+2.00 | 20.7 | 1798.2 | 785.5, 212.8 |
| 114810 | RETICLE z+3.00 | 26.8 | 1798.6 | 784.7, 212.4 |
| 114856 | RETICLE z+4.00 | 33.4 | 1798.6 | 783.9, 212.0 |
| 114946 | RETICLE z+5.00 | 40.2 | 1798.3 | 783.2, 211.7 |
| 115033 | RETICLE z+6.00 | 47.4 | 1797.7 | 782.4, 211.3 |
| 115621 | RETICLE array c | n/a | n/a | n/a |

- The quick look is `focus_edge.disc_edge` on 12 frames averaged, at 10 µm/px. It is not the estimator the table
  uses.
- **z** is set by counting dial turns (0.5 mm per turn) from focus found by eye with the meter, after taking up the
  backlash at −6.5. The dial has no reading.
- **χ(z) fits** √(χ0² + (k(z − zf))²) with χ0 11.9 µm, k 7.97 before focus and 7.59 after (µm/mm), zf −0.10 mm,
  rms 0.6 µm. It is smooth and symmetric, so no turn was miscounted.
- **The image drifts sideways** 0.78 px/mm in x and 0.33 px/mm in y with z: the stage's axis is ~0.5° off the
  optical axis. Over ±6 mm that's ±4.7 px, **more than `blur.locate`'s RECENTRE_PX = 3**, so positions must be
  carried per capture (Phase 1).
- **Telecentric:** the diameter is 1796.5 at −6 and 1797.7 at +6 (0.07 %).
- **The frame** (one patch for the whole series):
  - the √2 dot column, 2534 µm (cut by the top edge), then 1792 µm whole at (787, 213), down to the merged tip;
  - a ruler at each side (1 mm ticks), the concentric line squares (1–5) with a crosshair;
  - a large filled chrome square and a grey (part-transmitting) rectangle along the bottom edge, ~1 mm below the
    column tip;
  - sharp dust specks everywhere, on the slide; they don't come off.
- **The array** is a separate patch (R20): 11 × 11 dots of 250 µm at 500 µm pitch (5 × 5 mm), beside a chrome block
  holding the clear-square series.
- **The dots' layout:** each centre sits one larger-dot diameter below the last, so the gap is 0.146 × the larger
  dot (46 µm at 317→224, 16 at 112→79, 3 at 20→14). At focus everything ≤ 56 µm merges.

**Not recorded** (Ben's calls): a background capture, a z0 repeat, the array corners, the wall offcut. The
consequences are noted where they matter.

**The analysis folder:** `/Volumes/LaCie/Calibration/Imaging Work/analysis/reticle_2026-11-23/`.

**Interpreter (Mac):** `/Users/benschofield/anaconda3/envs/phantom/bin/python3`. `bead_calibration.py` imports
`cine_reader`; check it imports in `phantom` first. If it doesn't, `pip install` it there; ask Ben before installing
anything.

## The big question: why the blur differs

| | χ0 (µm) | k (µm/mm) |
|---|---|---|
| Beads (optics profile v1, `blur.edge_sizes` Blaisot χ, mixed sandwich 2026-10-15) | 13.15 | 9.57 |
| Chrome 1792 µm dot (quick look, `focus_edge` σ fit) | 11.9 | ~7.8 |

There are three explanations, each with a test:
1. **The estimator.** `focus_edge` fits σ of an erf edge (χ = 2σ); the table's χ is Blaisot's √2 Δr / p_r(C0) from
   the 0.25 / 0.61 / 0.77 level radii. Run the same `blur.edge_sizes` on the dots (Phase 3). If k comes out ~9.6, it
   was only the estimator.
2. **The object.** A glass sphere refracts and has a bright centre; a chrome disc is a clean opaque edge. Test:
   compare at the same z:
   - the **158 µm dot** with the **155.8 µm falling beads** (χ per bead, single frames, 2026-10-15/16);
   - the **79.2 µm dot** (side arcs) with the 2 static 76.39 µm beads.
3. **The depth scale. Ruled out (Ben, 2026-12-01):** the bead day used the same stage and the same method: focus
   found by eye, then counted turns back to the start. Both days share the 0.5 mm/turn scale, so it can't make a
   20 % difference between them. What's left is (1) or (2).

**How the dot rows go into the table depends on the answer:**
- **(1):** directly, by χ.
- **(2):** re-index through depth. Take Δ_dot(s, z) and χ_bead(z) from both fits and form Δ(s, χ_bead). This needs
  the two days' z scales to agree, so settle (3) first.
- **(3):** correct z, then decide between (1) and (2).

## The phases

### Phase 0: targets and the slide's geometry (no code)
- **`targets.json`** (`Calibration/Imaging Work/targets.json`), reticle block:
  - `"arrived": true`;
  - `dots_um`: the whole column as 3.5 × √2ⁿ, at least 79.2 … 2534, **nominal until the certificate's values are
    in** (Ben: photo of the certificate);
  - the array `dot_um` 250 and `pitch_um` 500 are already there;
  - add the layout: `"column_spacing": "centre to centre = the larger dot's diameter"`.
- **Ben:** does he have the certificate? What tolerance does it give for the large dots and for the array pitch?
- **Done when:** targets.json has the column, and Ben has said where the certificate values come from.
- **DONE 2026-12-01 (Mac).** The "certificate" is Graticules' pattern sheet (Ben's photo IMG_7134.HEIC). It gives
  every size in mm to 0.1 µm and no per-dot measurements, with "general overall accuracy 0.5 µm" (Ben).
  - `dots_um` now holds all 21 sheet values (3583.3 … 3.5). Two differ from the old list: 158.4 (was 158.0) and
    316.7 (was 317.0).
  - The tolerance is 0.5 µm, with the column spacing, the pattern IDs and the 11 × 11 array.
  - The old file is backed up in the Mac session's scratchpad.
  - The 1792 µm dot reads 1794.1 µm at focus, +2.4 µm (+0.13 %) against 1791.7 ± 0.5. That's for Phase 4 (scale)
    and the edge offset.

### Phase 1: find and identify the column dots in each capture
- **Reference: R10** (`114109`, z+0.00). Average 40 frames (`average_frames`).
- **Find the column:**
  - Take the dark objects in a band around the column's axis (the 1792 µm dot's x ± 150 px).
  - Fit the axis (a line through the centres; it may be slightly tilted).
  - Identify by order: the largest whole one is 1792, then each next is /√2. Check each centre is one
    larger-diameter below the last (±2 px), and each at-focus half-level diameter against nominal (±5 %).
  - Dots that fail are reported, not used. Expect 1792 … ~79 clean; the merged tip is dropped.
- **Carry positions through z:**
  - Measure the 1792 µm dot's centre in every capture (`focus_edge.disc_edge`, as in the quick look, or
    `blur.locate` with a wider search).
  - Shift every dot by that capture's offset.
  - Never rely on RECENTRE_PX alone: the drift is up to ±4.7 px.
- **The mask of everything else:** from R10, threshold T < 0.9 and remove the identified dots. That leaves the
  rulers, line squares, crosshair, the 2534 dot, the bottom square and rectangle, text and dust. Dilate per capture
  by ~2χ(z), from the 1792 dot's χ.
- **Output:** `column_dots.csv` (id, nominal_um, cx, cy at z0, measured d at focus); a PNG of R10 with the identified
  dots ringed and the mask shaded.
- **Done when:** every dot from 1792 down to the smallest clean one is identified, with its position in all 19
  captures, and the PNG looks right to Ben.
- **RUN 2026-12-01 (Mac). Ben: looks good; keep 56 µm in.** So the identity check that takes off the common offset
  stays.
  - **Code:** `AI/Real_Data_Code/reticle_calibration.py --phase 1`, 0.1.0, plus
    `src/ai/Taguchi_Analysis_UI/tests/test_reticle_calibration.py` (a synthetic PS20 column; 4 tests pass).
  - **Output:** `analysis/reticle_2026-11-23/phase1/`: `report.md`, 7 pictures, `column_dots.csv`,
    `column_positions.csv`, `captures.csv`, `mask_z0.png`, `phase1.json`.
  - **Identified: 1791.7 down to 56 µm (11 dots).**
    - Each dot is fitted with focus_edge's erf edge in 2-D, centre free, on its side arcs only.
    - 39.6 µm and smaller: too few clean pixels between the neighbours (merged), so dropped.
    - Spacing residuals are 0.0 to −1.35 px and off-axis ≤ 0.02 px. The axis is −0.05° from vertical.
  - **Changed from the plan: the size check takes off a common edge offset first.** Every dot's half-level diameter
    reads **+3.7 µm** over nominal at every size: d − nominal = −0.00026 × nominal + 3.90 µm. That is an edge offset,
    not a scale error. At 56 µm it is 6 %, which failed the raw ±5 %, but the next size is 41 % away.
    - So, provisionally, 10.0 µm/px holds to ~0.03 % down the column. This is on the rough background; Phase 4
      decides.
  - **Drift:** −0.765 px/mm in x and −0.343 in y. The check dots (1267, 896) move with the anchor to within 0.10 px
    at every depth: a rigid shift.
  - **Cross-check:** `disc_edge` (with the neighbours blanked) agrees with the anchor's centre to within 0.12 px.
  - **The anchor's 2σ blur:** χ0 12.9 µm, k 9.0 / 8.6 µm/mm (rms 0.34 µm).
    - The quick look's same-model fit gave k 7.97 / 7.59 on the raw image, with the neighbours inside its band. The
      ~20 % gap to the beads' 9.57 is at least half estimator.
    - Phase 3's Blaisot χ answers it.
- **For Phases 2 and 3, seen in Phase 1:**
  - **A bright fringe just outside every edge off focus** (plain at z ±1 to ±3). The illumination is partly coherent,
    so the edge isn't a plain Gaussian blur. On the rough background, hi reads 1.02–1.03 at ±6.
  - **Chrome reads T 0.046 inside the 1.8 mm dot's edge, rising to 0.10 in the 56 µm dot.** The slide's chrome has
    optical density > 2.5, so this is scattered light (flare, a wide faint PSF tail), more of it in smaller dots.
    Blaisot's contrast correction must see it.
  - **Growing the mask by 2χ is heavy-handed at ±5–6 mm:** 11 px of growth covers most of the glass and clips the dots'
    rims wherever dust sits. Phase 2 should grow only by what a speck's blur reaches above the noise.

### Phase 2: the background
- **Why the current one fails:** `estimate_background` (101 px median, then a masked Gaussian average) assumes
  sparse objects far smaller than 101 px. Here the 1792 / 1267 µm dots are 179 / 127 px, and the bottom square is
  hundreds. So T would be wrong around the column.
- **New:**
  - Take the background from the pixels outside the Phase 1 mask *and* outside all column dots (dilated by ~3χ).
  - Fit a smooth surface: the normalised Gaussian average already in `estimate_background` pass (2), with σ ~40 px,
    or a low-order 2-D polynomial, whichever leaves the flatter residual on clear glass.
  - The backlight doesn't change between captures (1376–1378 counts), so one surface per capture is plenty.
- **Check:** T on clear glass reads 1.000 ± 0.005 across the frame, including between the column's big dots. Dust
  specks are excluded by the mask (T < 0.9 at R10; also add specks that are T < 0.97 and smaller than 5 px).
- **Output:** a T map PNG for R10 and R01, and the clear-glass T histogram.
- **Done when:** clear glass is flat to ±0.5 % everywhere the column dots' edges are measured.
- **Updated after Phase 1 (2026-12-01, proposed):**
  - **Dust:** don't grow the focus mask by 2χ. That covered most of the glass at ±6 (see `6_mask_carried.png`).
    Instead, mask each speck as far as its shadow actually shows in that capture.
    - Specks on the slide blur and fade off focus. Find them per capture as faint dark blobs (T below the clear-glass
      noise) and add the few camera-side specks that stay sharp.
  - **Around each dot:** leave out a ring wide enough to skip the bright fringe outside its edge, so the fringe isn't
    taken for backlight.
  - **The background works at every depth,** not only at R10 and R01: the T map PNGs at z −6, 0 and +6.
  - **Not Phase 2's job:** the chrome reading 5–10 % (scattered light). That's contrast, for Phase 3.
- **RUN 2026-12-01 (Mac), waiting for Ben's eye check.**
  - **Code:** `reticle_calibration.py --phase 2` (0.2.0; test added). It reads `phase1/` and writes `phase2/`:
    `report.md`, 6 pictures, per-capture backgrounds (`background/<run>.npy`, quarter scale), `masks/` (dust,
    patterns), `fixed_pattern.npy`, and CSVs.
  - **Surface:** a Gaussian average with σ 30 px, chosen by how well it predicts hidden 200 px patches of clear glass.
    The polynomials do worse (0.8–1.1 %).
  - **Ring:** 3χ + 2 px, from 6 px at focus to 19 px at ±6. The fringe peaks at +5 % and is back within 0.5 % by 3–13 px.
  - **Clear glass:** 63–70 % of the frame. Dust: ~700 specks at ±6, ~8,800 at focus.
  - **PASS: the backlight LEVEL is right to within 0.45 %.**
    - Next to each dot (edge-zone median) it's typically +0.2 %, worst +0.45 % (z −5, 316.7 µm). The small, steady
      excess near the column is probably the fringes' faint tails adding up between close dots.
    - Hidden patches: within 0.42 %.
  - **Changed from the plan's wording (for Ben to confirm):** the ±0.5 % is tested on the LEVEL.
    - The glass's own TEXTURE reaches 1.2 % in 45° sectors next to a dot. That's the slide's dust haze, real light no
      fit can take out, so it's reported, not a pass mark.
    - The first run used the worst sector and failed at 1.05 %. That number was measuring the texture.
    - Estimated effect on sizes: up to ~1.4 µm on a diameter at ±6 if one-sided, much less round a whole dot, and
      under ~0.2 µm near focus.
  - **The camera's fixed pattern:** clear-glass pixels scatter 0.7 %. Frame-to-frame noise is only 0.24 %, and the
    rest is fixed in the sensor.
    - Measured as the median of T over the 19 captures, pixel by pixel. Dividing it out cuts the pixel spread to
      0.42 % (the dust haze is the rest).
    - Saved, not applied as Phase 2's output. **Ben (2026-12-01): use it in Phase 3.** Phase 3 divides it out
      (`load_T(..., fixed_pattern=True)`).
      - The beads were never corrected for it, so for the dot-vs-bead comparison Phase 3 also reports the dots
        without it, to show the difference it makes.
      - Its own noise (the median of 19 captures) is ~0.07 %, negligible.
  - Picture 6 redrawn (Ben found it unclear): before and after, with pixel close-ups. Light blue = pixels too often
    under dust to measure, which are left uncorrected.
  - **Phase 3 not started (Ben: not yet).**

### Phase 3: measure each dot at each depth, the same way as the beads
- **Per dot, per capture:** `bead_calibration.measure_at` (which calls `blur.locate` and `blur.edge_sizes`), at the
  carried position, with `blank` set to the mask plus the other column dots. Do this on the new T.
- **The facing sides are contaminated:** a neighbour's blur tail is in this dot's pixels, not only in its own,
  so blanking the neighbour's pixels doesn't remove it. So add a **side-arc variant**:
  - the level radii r_l measured only along azimuths within ±45° of perpendicular to the column axis (left and
    right arcs);
  - d_l = 2 r_l, with Blaisot χ and d_blaisot from those radii exactly as `edge_sizes` does.
  - Put it in `blur.py` as `edge_sizes(..., sectors=...)` (default: full circle, unchanged). Every existing caller
    keeps its behaviour; the beads' numbers mustn't move. Re-run the 2026-10-15 bead analysis and diff
    `beads_through_focus.csv`.
- **Validity:**
  - A dot's side-arc value counts at a depth while d ≥ 1.5 χ(z).
  - Its full-circle value counts while the gap to each neighbour ≥ 2 χ(z).
  - Report both, with the flag.
- **Cross-check:** where both are valid (big dots near focus), side-arc and full-circle d_l0.50 and χ must agree
  within 0.5 %. If they don't, the side-arc variant is wrong; stop and report.
- **Output:** `reticle_through_focus.csv` in the **same columns as `beads_through_focus.csv`**, plus `dot`, `nominal_um`,
  `method` (full / side) and `valid`, so `sizer_calibration.py` can read it as it reads beads.
- **Then answer the big question:**
  - χ(z) per dot with `sizer_calibration`'s hyperbola fit (k each side of focus);
  - compare with the beads' 13.15 / 9.57 and the quick look's 11.9 / 7.8;
  - the 158-dot / 155.8-bead and 79.2-dot / 76.39-bead comparisons at matched z or χ.
- **Done when:** the CSV is written, the cross-check passes, and the blur question has a stated answer (or a
  stated next test, e.g. Ben re-measuring the stage pitch).

- **RUN 2026-12-01 (Mac): STOPPED at the cross-check, as the plan says. Waiting for Ben.**
  - **Code:**
    - `reticle_calibration.py --phase 3` (0.3.0).
    - `blur.edge_sizes(..., wedge=None)`: new, off by default. The 2026-10-15 bead through-focus rows (4,368) are
      byte-identical before and after it, and within 0.004 µm of the 10-17 file.
    - Tests: 8 pass, including a synthetic PS20 column. On it the side arcs recover the true χ within ~5 % down to
      d ≈ 1.8 χ, while the whole circle reads the small dots 12–26 % low.
    - The measuring window is now the radius + 30 px. blur.locate's droplet-sized window (1.5 d + 12 px) doesn't fit
      the 1792 µm dot, which is 213 px from the frame's top.
  - **Output:** `analysis/reticle_2026-11-23/phase3/`: report.md, 4 pictures, `reticle_through_focus.csv` (with the
    fixed pattern), `..._no_fixed_pattern.csv`, chi_fits / side_vs_full / dot_vs_bead CSVs. The column is `arc`, not
    `method`: the bead CSV's `method` is the old sizer's.
  - **Cross-check:**
    - Sizes PASS: side arcs vs whole circle d_l0.50 within 0.22 %.
    - Blur FAILS, but only near focus. Within ±0.5 mm (χ ~13 µm) the side arcs read 5–10 % low. Away from focus the
      medians are ~0.
  - **Cause, confirmed: the blur is not the same in every direction.**
    - On the four big dots, the top/bottom edges read 1.5–2.6 µm more χ than the left/right edges at z −0.5 to +1 mm.
      Beyond ±2 it flips: left/right read ~1 µm more.
    - That's astigmatism-like (the two directions come to focus slightly differently), or a ~0.7 px vertical smear at
      focus.
    - The side arcs see left/right only, so their χ ≠ the whole circle's near focus. The method is fine; the optics
      aren't round.
  - **Proposed fix (for Ben's go):**
    - Droplets are measured all round, so index by whole-circle χ.
    - At each depth the big dots give whole-circle χ / side-arc χ. Convert the small dots' side-arc χ with that ratio.
    - The cross-check becomes: sizes agree (they do), and the converted χ matches the whole circle on the big dots.
  - **The big question, provisional:** measured like the beads (whole circle, Blaisot, τ 0.1115) over the same
    ±6 mm:
    - Big dots: χ0 13.1–13.9 µm, k 8.6–8.95 µm/mm (mean ~8.7).
    - Beads (37.36 / 56.28 / 76.39): χ0 12.7–13.3, k 9.1–9.4 (~9.3). The profile's 9.57 used the beads' whole range.
    - So the quick look's 7.8 was mostly its estimator (focus_edge's σ on the raw image, neighbours in its band).
    - What's left is **~6–7 % slower blur growth for chrome than for glass**, with the same blur at focus.
    - At matched defocus: dot 79.2 / bead 76.39 χ ratio 0.96; dot 56 / bead 56.28 0.93.
    - The z scale is the same on both days (Ben), so it's the object (2), **or the optics changed between 10-15 and
      11-23** (aperture, illumination). Ask Ben.
  - **Fixed pattern:** no effect on any χ(z) fit (identical to 0.01 µm/mm), so the dot/bead comparison is fair.
  - **Seen for Phase 5:** Blaisot's contrast-corrected size saturates for big objects (C0 → 0.999). On the synthetic
    column it reads 1792 µm 3.5 % small and 317 µm 2.5 % small, while half-max is exact there. The table absorbs it if
    the dot rows use the same base, but the base choice matters for big drops.
  - **158.4 dot vs 155.8 bead:** not possible by depth. The 10-15 through-focus slide had no 155.8 beads that held.
    Compare "reads bigger against χ" with the falling 155.8 beads instead (Phase 5).

- **FIX APPLIED 2026-12-01 (Ben: go; nothing in the optics changed between 10-15 and 11-23, so it's the object).**
  - **The blur's direction correction:** at each depth, the median over the three biggest dots (≥ 895.9 µm) of
    whole-circle χ / side-arc χ.
    - It's +6.7 % at focus, −2 % at ±2–3 mm and 1.00 at ±6 (picture 3, right).
    - Each dot × depth row now has `dir_ratio`, `chi_table_um` (the χ a droplet would show) and `use_for_table`
      (the whole circle where it counts, else the side arcs converted).
  - **Cross-check:**
    - Sizes PASS (0.22 %).
    - χ converted, on the dots the correction never saw: unbiased (median −0.11 %), scatter sd 1.9 % (1.4 % for
      χ ≥ 15), worst 4.2 %. Leave-one-out on the three: sd 0.6 %, worst 1.6 %. Before converting: worst 9.5 %.
    - The scatter is the dots' own: the 634 µm dot reads 1–4 % low near focus (its direction effect is stronger; it
      sits nearer the frame centre, and astigmatism usually varies across the field). The 224 µm dot reads +2–4 %,
      only where its whole circle is barely valid.
    - **Still above the plan's 0.5 % on χ. Ben to decide:** accept it, because under answer (2) the table's χ comes
      from the beads' χ(z), not from the dots'. The dots' χ only sets validity and the comparison. A 2 % χ error at
      χ 30 moves 'reads bigger' by ~0.1 µm.
  - **The big question, answered:** with the same estimator, whole circle (or converted), the same ±6 mm:
    - dots k 8.7 µm/mm, χ0 ~13; beads k 9.31, χ0 ~13.2;
    - at matched defocus: dot 79.2 / bead 76.39 0.97, dot 56 / bead 56.28 0.94;
    - the optics didn't change, so chrome discs blur ~6 % slower with depth than glass spheres. **Answer (2):** the
      dot rows go into the table through depth (Phase 5).

### Phase 4: scale and distortion
- **The array (R20, `115621`):**
  - Centroid all 121 dots (the dark-blob centres, then `blur.locate` re-centring).
  - Fit a lattice: an affine fit (µm/px in x and y, rotation, shear) plus one radial distortion term about the
    frame centre.
  - Report µm/px against 10.0, x against y, and the residuals.
  - `bead_calibration.array_scale` (median nearest-neighbour spacing, by quadrant) is a quick check, but it assumes
    the array fills the frame. Here it's one 5 × 5 mm patch, so its quadrants are meaningless; use the fit.
- **The rulers (R10):** the left and right rulers have 1 mm ticks along y. Fit tick centres for the scale in y at
  both sides of the field, the only off-centre scale data there is.
- **Expect:** within ~0.2 % of 10.0 µm/px (the beads gave slope 1.002; the 1792 dot reads +0.12 % with the edge
  offset in it).
- **Output:** `scale.json`.
- **Done when:** one µm/px for profile v2, with its uncertainty, and a statement of what is and isn't known about
  distortion (the centre 5 mm only).

- **RUN 2026-12-01 (Mac): DONE, waiting for Ben's eye check.** Ben accepted Phase 3's converted χ (unbiased, ~2 %
  scatter).
  - **Code and output:** `reticle_calibration.py --phase 4` (0.4.0; 10 tests pass, including a synthetic lattice
    with x/y scales 0.3 % apart, rotation and distortion, and a synthetic ruler).
    `analysis/reticle_2026-11-23/phase4/`: report.md, `scale.json`, 2 pictures, `array_dots.csv`, `ruler_by_z.csv`.
  - **The array** (`115621`; the slide was turned 180° for it, rotation +0.47°):
    - 119 of 121 dots used. (5,4) and (10,6) each have a dust speck touching the edge, so they're left out.
    - µm/px 10.0050 ± 0.0002 along x and 10.0064 ± 0.0001 along y: x vs y −0.014 %. Shear 0.
    - Radial distortion +0.017 % at the farthest dot (818 px out), extrapolating to +0.036 % at the corner.
    - Residuals rms 0.033 px, random.
  - **The rulers** (1 mm ticks; along y):
    - Left side (column captures, x 387): 10.0049 at z 0.
    - Right side (array capture, x 1550): 10.0079.
    - Against z (left ruler, 19 depths): −0.053 % over 12 mm, so telecentric to that.
    - Both rulers bow ±1 µm along the frame, ~±0.04 % scale top to bottom, about the slide's own 0.5 µm.
  - **The column dots' sizes at focus** (Phase 3, whole circle, 224–1792 µm): d_l0.50 = 0.99983 × nominal + 3.69 µm,
    so 10.0017 ± 0.0016 µm/px and edge offset +3.69 µm.
  - **Result:** **10.006 µm/px**, +0.06 % from v1's 10.0.
    - The fit's error is ±0.001. The independent estimates span 0.006 (0.06 %), which is the fairer uncertainty.
    - Distortion < 0.05 % over what can be seen.
    - **Ben (2026-12-01): keep 10.0 µm/px in v2.** It's the datasheet value, and the measured 10.006 is within the
      spread of the independent estimates (0.06 %), so it changes nothing that matters.
- **Decided for Phase 5 (Ben, 2026-12-01; not built yet):**
  - 10.0 µm/px.
  - The dots give how much the reading GROWS with blur. The in-focus value is anchored to the beads' sphere edge,
    because droplets are spheres; the chrome's own edge offset (+3.7 µm half-max) doesn't go in.
  - The dot rows are filed under the χ a sphere shows at the same distance from focus (answer 2).
  - **For profile v2 to reach new runs:** GUI_Clean stamps `optics.current()` (the newest profile on THAT PC) into
    each run's run_summary, and that name beats the date (`optics.profile_for`). So once v2 is written, commit and
    pull it on the rig PC (and the AI PC) BEFORE the new box's runs. Runs captured before then carry v1's name and
    need `HPATR_OPTICS_PROFILE` to be analysed with v2.
  - v2 holds for this lens as set on 2026-11-23 (focus ring, aperture, working distance). A change to any of those,
    or January's 3× lens, needs a new calibration. The wall check (offcut) is still open.


### Phase 5: the table and profile v2
- **Run** `sizer_calibration.py` on the bead analysis folder(s) and the reticle folder together:
  - Rows **37.36 / 56.28** come from the beads.
  - Rows from **79.2** (or **112**, if 79.2's side arcs fail) up to **1792** come from the dots.
  - The 2-bead 76.39 row is dropped if the 79.2 dot row is good.
  - The dot rows are indexed according to the answer to the big question.
  - `sizer_calibration.py` takes bead CSVs today; it needs a small change to also accept `reticle_through_focus.csv`
    (and the `nominal_um` column).
- **Check against the falling beads** (98.1, 155.8), which never build the table: the table must size them within
  ±5 % up to χ_max (v1: +4.7 %).
- **The depth of field follows the depth scale** (added 2026-12-01, Mac). `measure_run.py` multiplies v1's
  `depth_mm.chi_max` (10.29 mm) by the frame area to get the counting volume, so it scales every number
  concentration. It was measured from the beads' χ against the bead day's z. (3) is ruled out, so the two days
  agree. Both rest on 0.5 mm/turn, though, so the absolute depth is only as good as that pitch. Report v1's and v2's
  depth side by side.
- **Write profile v2:**
  - a NEW file, `config/optics/lens1_2026-11.json`, `valid_from` 2026-11-23, `version` 2, with the same
    `um_per_px` unless Phase 4 says otherwise;
  - `optics.py` picks a profile by the capture's date, so runs from 2026-11-23 on use v2 and older ones stay on v1;
  - don't edit `lens1_2026-10.json`.
- **Done when:** profile v2 is written, the falling-bead check passes, and the report (`report.md` in the
  analysis folder) is read by Ben.

- **RUN 2026-12-01 (Mac): profile v2 WRITTEN (not committed). Waiting for Ben on the size measure.**
  - **Code:**
    - `sizer_calibration.py` gains opt-in `--reticle <phase3>` (the dots join the table) and `--new-profile NAME
      --valid-from DATE` (a NEW file, never written over).
    - Without `--reticle` it's unchanged: v1 rebuilt from the same inputs is byte-identical (lookup table and JSON,
      apart from two new empty keys).
    - `optics.um_per_px()` with no path returns the common scale when every profile agrees. Six modules ask at
      import (`extract_candidates`, `run_stats`, `score_v2`, `preview_predictions`, `validation_to_coco`,
      `composite`), and with two profiles they would have raised. Profiles at different scales still refuse.
    - test_optics is updated for two real profiles (v1 to 2026-11-22, v2 from 2026-11-23).
  - **Command:**
    `sizer_calibration.py "<LaCie>/Calibration/Imaging Work/analysis/2026-10-15" --pour-classes
    "<...>/sizer_calibration_2026-10-16/pour_classes.csv" --reticle "<...>/reticle_2026-11-23/phase3" --out
    "<...>/analysis/sizer_calibration_2026-12-01" --write-profile --new-profile lens1_2026-11 --valid-from 2026-11-23`
  - **The table:** nodes 37.36 and 56.28 (beads), then 79.2, 112, 158.4, 224, 316.7, 447.9, 633.5, 895.9, 1266.9 and
    1791.7 (dots). 76.39 (2 beads) is replaced by 79.2.
    - Dot rows are filed under the sphere's χ at the same distance from focus: χ0 13.15, k 9.9 / 9.23, the median of
      the 37.36 and 56.28 groups. The dots' focus is z +0.01.
    - **The edge shift is NOT from one pair (changed during the run).** The 56.0 dot vs the 56.28 beads gave −3.9 µm,
      but that batch reads +4 % of its own at focus, and the 79.2 / 76.39 pair gave −0.7.
    - So the shift makes the small dots (56, 79.2, 112; one vote each, as the beads' edge) read zero at focus
      against the beads' common edge: Blaisot −1.48 µm (votes −1.0 / −1.5 / −1.9), half-max −1.62.
  - **Unchanged from v1** (bead-based): edge Blaisot −5.6 µm, χ_sharp 15, χ_max 50 (now limited by the table's reach
    and the depth spread; the falling check would allow 60), depth 1.06 / 10.29 / 4.68 mm, d_min 30. Scale 10.0
    (Ben).
  - **Falling beads (never in the table), the 3.0.0 rule, bands up to χ 50:** 37.36 +0.6…+3.2 %, 56.28 +1.4…+4.6 %,
    76.39 −1.0…−3.3 %, 98.1 −0.9…+0.4 %, 155.8 −0.6…+0.9 %. v1 had 98.1 up to +3.0 and 155.8 up to +3.3. **PASS ±5 %
    (worst 4.6 %).**
  - **For Ben: Blaisot's corrected size saturates on big objects.**
    - In the table at focus (χ 13–15) the big dot rows read 2.8–3.6 % small above ~300 µm (−64 µm at 1791.7). The
      table corrects it above χ_sharp, but sharp drops are sized DIRECTLY, so they'd read that much small.
    - Half-max reads every dot ≥ 112 µm within ±0.2 % at focus, and falls within ±5.3 % (98 and 156 within ±0.9 %).
      Its table scatter on the small static beads is 3.5 % vs 2.65 %.
    - v1's rule (sharp beads alike → the more precise bead table) picks Blaisot.
    - Options:
      1. keep Blaisot (sharp big drops ~3 % small);
      2. half-max (`--base` to add, then rewrite v2);
      3. a sizer change: table at every χ beyond the beads (sizer 3.2).
  - **Before the new box's runs:** commit and pull v2 on the rig PC and the AI PC (GUI_Clean stamps the newest
    profile).
  - **Second integration fix (found by the full test suite).** With two profiles, a run whose path has no date and
    whose run_summary names no profile could no longer be placed. The Taguchi, CCD and `Real_Data` folders are like
    that, so re-analysing them would have stopped with an OpticsProfileError.
    - `optics.profile_for` now dates such a run by its own run_summary `Timestamp`, which GUI_Clean records on every
      run. Rule 3 reads "the date in the path, else the run's Timestamp".
    - Checked: `Taguchi/MAX TEST` → lens1_2026-10.
    - Tests: test_optics gains a Timestamp test. test_more_extremes' synthetic runs (no run_summary, no date) now
      name lens1_2026-10 through HPATR_OPTICS_PROFILE, as a tool on old data does.

- **DECIDED 2026-12-01 (Ben): the size measure is HALF-MAX. Profile v2 rebuilt and rewritten (not committed).**
  - **Why:** Blaisot's contrast-corrected size saturates on objects much bigger than the blur, reading sharp drops
    > 300 µm 2.8–3.6 % small (sized directly below χ_sharp, so the table never corrects them). Half-max reads every
    dot ≥ 112 µm within ±0.2 % at focus. Ben's headline numbers are volume-weighted, which big drops dominate, and
    half-max is the easier method to defend. For the thesis framing, see the memory "thesis-sizing-method-framing":
    Blaisot & Yon's χ is kept, so the citation is kept.
  - **Command:** as above, plus `--base halfmax` (new; the rule still chooses without it, and v1 rebuilds
    byte-identical).
    The Blaisot build is kept as `analysis/sizer_calibration_2026-12-01_blaisot/`.
  - **v2 (`config/optics/lens1_2026-11.json`):**
    - edge half-max (level 0.5), offset 5.24 µm; dot edge shift −1.62 µm;
    - χ_sharp 14.5 µm (was 15), χ_max 50, χ_max_direct 20.5;
    - depth 0.83 / 10.29 / 3.34 mm (the counting depth 10.29 is unchanged, so concentrations don't move); d_min 30.
  - **Falling beads (bands up to χ 50):** 37.36 −0.8…+5.3 % (one band 0.3 over ±5 %, that batch's own), 56.28
    −0.2…+3.4 %, 76.39 −2.2…+0.7 %, 98.1 −0.9…+0.8 %, 155.8 0.0…+0.7 %.
  - **Third integration fix:** `optics` also dates a folder named YYYY-MM-DD (analysis/2026-10-15, which
    sizer_calibration reads). With two profiles it could no longer place the beads.
  - **Tests:** new `test_sizer_calibration_reticle.py` (3), test_optics (9); 99 pass across optics, sizer3/3.1, blur,
    more_extremes, reticle and the new file.
  - **Next (Ben):** commit, then pull v2 on the rig PC and the AI PC before the new box's runs. The wall check
    (offcut) is still open.
  - **2026-12-01: committed and pushed (Testing).**

### The wall check (2026-12-01: no captures yet; recipe and prediction)
Nothing through a wall was recorded on 11-23, so there is nothing to analyse yet.

**The prediction (5 mm polycarbonate, n ≈ 1.585):**
- **Focus moves.** A flat sheet in front of the slide moves the focal plane t(1 − 1/n) = 1.85 mm away from the lens,
  which is about 3.7 turns at 0.5 mm per turn. The runs must be focused through the wall, on a target inside the box.
- **Scale unchanged,** because the lens is telecentric.
- **No added blur from a flat sheet.** The plate's spherical aberration at t = 5 mm is t(n² − 1)/(8n³)·NA⁴. That is
  under 1 nm at NA 0.03 and 24 nm (λ/23) even at NA 0.1.
- **Light drops by about 10 % per wall** (5 % reflected per face). With the exposure fixed the background is lower;
  T normalises that out.
- **The real risks are the sheet, not the physics:**
  - waviness in extruded sheet, which adds astigmatism (this lens already shows some: Phase 3's direction ratio);
  - scratches and dirt, which are far out of focus and become background texture;
  - tilt, which shifts the image sideways and adds a little astigmatism.

**The capture (about 25 min, same slide, lens untouched, exposure fixed):**
1. **No wall.** Focus by eye on the column. Take z −3, −2, −1, −0.5, 0, +0.5, +1, +2, +3 mm, with Notes
   `RETICLE z-3.00` … `RETICLE z+3.00` as on 11-23.
2. **Wall.** Put the offcut on the camera side, square to the axis and at its real distance from the spray. If there
   are two offcuts, put the second on the light side, so the box is as it will be. Refocus by eye and note the turns
   moved. That count is the focus-shift measurement. Take the same offsets around the new focus, with Notes
   `RETICLE WALL z-3.00` … `RETICLE WALL z+3.00`.
3. **Optional:** one background capture each (slide moved to clear glass), with Notes `RETICLE bg` and
   `RETICLE WALL bg`.

**The analysis (small code change once the captures exist):** the parser ignores `WALL` today, so add a token that
splits the series. Then run Phases 1–3 on each series and compare:
- **Focus shift,** expected 1.85 mm (this also checks the stage pitch and n).
- **χ0 and k:**
  - **Pass:** χ0 within 1 µm and k within 3 %. The counting depth √(χ_max² − χ0²)/k then holds to about 3 %, and
    v2 stands through the wall.
  - **Fail:** rebuild the dot rows from captures through the wall.
- **Dot sizes at focus,** expected within ±0.2 %.
- **The direction ratio,** which shows any astigmatism the wall adds.
- **The Phase 2 background texture.**

## Known gaps and risks
- **No wall in the light path.** The runs go through the new box's 5 mm wall; this calibration didn't. The lens is
  telecentric, so the scale is safe, but if the wall adds blur, droplets read higher χ than the table expects. One
  capture of the column at focus through an offcut settles it; flag it in the report until done.
- **No drift check** (no z0 repeat). The 20 minutes were stable (background ±1 count, positions smooth), so it's
  probably negligible.
- **Distortion** is known only over the central 5 × 5 mm.
- **Nominal sizes** until the certificate is in.
- **The square series** (clear squares in chrome, beside the array) isn't used; it's an option for shape work later.

## For January (the 3× lens)
Same column, same method. At ~3.3 µm/px the 14–56 µm dots are measurable near focus on their side arcs (each while
χ ≲ 2/3 of its diameter). The small end at large χ still needs isolated targets: certified 20–25 µm beads, or a
reticle with spaced dots. The field is ~6.8 × 3.8 mm: turn the slide so the column runs along the long side.
Record a background row and the wall check that time.
