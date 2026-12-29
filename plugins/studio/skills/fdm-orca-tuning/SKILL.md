---
name: fdm-orca-tuning
description: Tune OrcaSlicer profiles for a fast FDM printer (Klipper, high-flow/CHT nozzle) from evidence instead of guesses - finding why fast walls are rough (temperature vs speed) with one banded test plate, max volumetric flow test and safe limit, headless Orca CLI slicing on Windows for A/B comparisons on a real large model, breaking down print time by feature, safe profile editing with backups. Use when prints are rough at speed, when choosing filament/speed/quality presets, when asked "is this setting worth it", or before raising a flow limit.
---

# FDM / OrcaSlicer tuning

Verified on a Sovol SV08 (mainline Klipper, 0.4 CHT nozzle) with a high-speed PLA+. Numbers are examples, not universal values.

## Rough walls at speed: test temperature first
- One plate, several pieces with different process settings, each with height bands at the two temperatures (hot/normal/normal/hot). If the grain follows the bands on every piece, it is temperature, not speed or wall count.
- Result here: 240 C was grainy even with quality settings; 225 C was smooth even with 450 mm/s inner walls. Short layers when hot were the worst.
- A hotter "fast" filament preset gains nothing on thin parts: time there goes to corners, outer walls and minimum layer time. Prefer ONE filament preset with a measured flow limit.

## Max flow
- Orca max-flow test: requested flow = start + step x height. Look for the first dull/rough, thin, weak or holed band, or extruder clicks. A sideways step, bend or missing brim is adhesion or motion, not flow.
- Limit = flow at first defect minus ~15%. Simulate or compute the real flow: acceleration keeps it below the requested one (42 requested was ~38 real).
- Better test when the result matters: generate a single-wall wavy ring (R ~138 mm, 0.75 mm segments, ~900 mm per turn) whose speed is set from the real extruded area (flow ratio included), flow = height + constant. No corners, so real flow equals requested flow and turns stay above ~4 s. Use a wide base (12 mm out, 25 mm in) so it cannot detach.
- Verify after printing: map `sd_pos` in the klippy.log Stats lines to G-code E values; that gives commanded flow per height (matched within 0.3 mm3/s here). It does not detect extruder slip: compare wall thickness low vs high with a caliper.
- Example: 225 C, CHT 0.4: no visible defect up to 45 mm3/s, daily limit kept at 35. Looks say nothing about layer strength: bend a strip at several heights.
- Vendor "up to 50 mm3/s" figures are maxima at unstated conditions. Do not use them as a daily limit.
- Check the gain before pushing: on a 26 cm mask, 23 -> 30 mm3/s saved only 4-7 min of ~4 h.

## Scattered dashes or seeds on flat walls: check layer order
- Symptom: short horizontal marks scattered on smooth walls, not on the seam line. Do not start from seam gap or retraction.
- Cause found on the SV08: `detect_thin_wall=1` (inherited from the stock Sovol profile) with the Classic wall generator makes Orca print sparse infill BEFORE the walls on some layers, even with `is_infill_first=0`.
- Check in the gcode: per layer and object, flag layers where `;TYPE:Sparse infill` comes before the first `;TYPE:Inner wall`. Compare those heights with the marks.
- Fix: `detect_thin_wall=0`. Same time, same wall count. Side effect: details under about 0.8 mm may vanish, check the preview.
- Proven in print (0.28 mm, 2 walls, 225 C): option on = marks, off = clean, infill first everywhere = much worse. Test = three copies of a real band of the model, one setting changed per copy.
- When a counter reports zero, slice the old preset too: it must report non-zero on the same part.

## Compare settings on a real, large model
Tiny parts mislead. Slice the kind of object the user prints and report time, grams and where it changes.
- Overhang slowdown cost 1-2% on the mask: worth leaving on for curved shapes.
- Quality vs speed: 6h23/271 g vs 4h36/195 g. The cause was the third wall and supports everywhere instead of critical areas only; outer wall speed was identical. Always break time down by `;TYPE:` before explaining a difference.
- Ironing by default costs time on curved models (14 min here). Enable per object.
- Organic supports do not work with variable layer height; use tree hybrid.

## Clips and ribs inside a spiral-vase part
- A solid part with a thin slot (0.12 mm) cut in from the outer edge keeps ONE contour, so spiral mode stays on: the wall runs in, draws the clip or rib, and comes back. Widen the slot behind the clip (0.8 mm) so it can flex. Slots under ~0.1 mm get closed by the slicer (slice closing radius).
- A clip is stiff near the solid floor. Raise the held part on ribs (~2.2 mm) so the clip gets free height, and use several short tabs (3 x 38 degrees on a 30 mm disc) instead of long arcs.
- Verified by hand on 0.7 mm PLA+ walls, 0.32 mm layers, 30.00 mm base with sloped sides: opening 29.92 mm holds well and comes off easily; 30.07 was slightly loose, 29.77 too tight. Print a ladder in 0.08 mm steps with notches as labels; do not guess one value. Other diameters are extrapolation: print a test piece first.
- Draw the part for the real number of bottom layers (first layer + n x height), or the clip starts at the wrong height.
- Measure the opening in the sliced G-code (path minus half a line), not only in the STL, and count travels and retractions above the floor: 0 means a real vase. A final move with `E0.00000` is the spiral fading out, not a travel.
- Measure a base at its widest section, not at one arbitrary height: a chamfered rim read just above the edge gave 29.87 instead of 30.00.

## Orca CLI on Windows
- Launch with PowerShell `Start-Process -Wait` and WorkingDirectory = the Orca install folder; direct calls from other shells failed.
- Use a COPY of the datadir and copies of the presets: `--datadir --slice 0 --load-settings "machine.json;process.json" --load-filaments f.json --arrange 1 --orient 0 --outputdir out model.stl`.
- Run 2-4 slices in parallel; a 3.6M triangle mesh takes under a minute.
- Read `; estimated printing time` and the settings at the end of the gcode to confirm the setting really changed.

## Editing user presets
- Only with Orca closed, after the user's ok, with a dated backup first. Replace the single value (regex with an exact match count of 1), re-parse the JSON, then `diff` against the backup.
- Presets live in `%APPDATA%\OrcaSlicer\user\default\{machine,process,filament}`; keep the `.info` files with the `.json`.

## Printing
Never start a print, heat or move on a question or an old ok: name the file, wait for an explicit go and a clear plate. Compare the checksum after upload.
