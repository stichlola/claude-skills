---
name: mini-container-vase
description: Ready-made script and tested measurements for cylindrical screw containers that hold a miniature by its round base - spiral-vase body with a decorated wall, screw lid with inner clips, supports, a "lift here" arrow and an engraving. Give it the miniature STL and it outputs body + lid STLs, a clip test piece when needed, and a report (OK / do not print). Use when asked for a container, box, jar, "contenitore", "scatoletta", "barattolo" or lid for a miniature or figurine, for a new size, a new wall pattern, an oversized or odd-shaped miniature, or when a clip or thread is too tight or too loose.
---

# Screw container for miniatures (vase mode)

**The script is already here: run it, do not rebuild the geometry.**

```
py scripts/contenitore_vite.py mini.stl [nome=X] [out=folder] [motivo=prisma] [gioco=0.5] [testa=6]
py scripts/contenitore_vite.py base=30 altezza=39 nome=X        # no model: base diameter and total height
```

The STL is in mm, with a round base. Output (default: a new Desktop folder; it never overwrites): `X_corpo.stl`, `X_tappo.stl`, `X_prova_clip.stl` when the base size was never printed, `X_rapporto.md`. Exit code 1 or `NON STAMPARE` = do not deliver. Read every `ATTENZIONE` line and pass it on. About 20 s.
Needs `numpy scipy trimesh manifold3d`, Blender (mesh cleaning) and OrcaSlicer with the vase preset (toolpath check). Paths: env `BLENDER`, `ORCA`, `ORCA_PROFILO`.

## Base design and standard sizes

The **32 with the `prisma` wall is the base of the whole series**: printed and approved by the owner on 2026-12-29 (clip, finger room, screw size, look). Keep its look and measurements unless they ask. The approved STLs are in `modelli/`. Other sizes come from the same rules, one command each:

| Size | Command arguments | Tallest mini, base included | Closed size | Status |
|---|---|---|---|---|
| 25 | `base=24.84 altezza=33` | 33 mm | 51.5 mm wide | simulated only, print `prova_clip` first |
| 32 | `base=30 altezza=39` | 39 mm | 56.5 mm wide | **printed, approved** |
| 50 | `base=50 altezza=62` | 62 mm | 76.5 mm wide | clip approved by the owner 2026-12-29; full set not confirmed yet |

Most "25" library bases really measure 24.84 mm, a few 25.00; the "50" ones 50.00. The 50 wall is about half as stiff as the 32 when squeezed (same 0.7 mm line, larger radius). Make standard sizes by default; special miniatures only when the owner asks.

## Files

| File | Role |
|---|---|
| `scripts/contenitore_vite.py` | the generator and all its checks; measurements are named constants at the top |
| `scripts/motivi.py` | wall patterns: `prisma` (default, the approved one), `righe`, `esagoni`, `liscio` |
| `modelli/32_*.stl` | the approved base: exact files that were printed |
| `scripts/misura.py` | finds and measures the round base, grip height of the clip |
| `scripts/pulisci.py` | Blender mesh cleaning, prints non-manifold and degenerate counts |
| `scripts/disegni/*.json` | engravings as polygons: treble clef (lid), "this side up" (bottom) |
| `scripts/strumenti/avvitamento.py` | screws and unscrews lid and body on the real toolpaths |
| `scripts/strumenti/rigidezza.py` | compares wall stiffness between patterns (relative values only) |
| `scripts/strumenti/dito.py` | how much a finger must squash to reach under the base |

New pattern: one function in `motivi.py` plus its entry in `MOTIVI`; nothing else changes. New engraving: one JSON in `disegni/`. New check: a script in `strumenti/` that imports `contenitore_vite`. Keep client files, names and STLs out of this public repository.

## Rules that decide the size

1. **The miniature turns with the lid.** Every point sweeps a circle, so the free radius of the body must beat the *largest radius of the whole miniature* (weapon, cape, wings, tail), not its base: 3 mm of air, checked closed and while it comes out. The report prints this as "gioco minimo".
2. **Keep the base centred.** Shifting it back gains finger room but makes the miniature swing in a wider circle; the owner rejected it.
3. **A middle finger must get in at the front:** 12.5 mm between base edge and lid wall (11 at the thread crest) and 23.5 mm between the two front clips. 8.5 mm was tried: the finger went in, but with effort.
4. **Lift from below, never pull the figure** (it snaps). Hence only two long supports, an open front, and a low wide arrow engraved in the floor with its tip about 2 mm under the base. No text next to it.
5. Head to bottom: 6 mm of air. Lid height stays 14.11 mm.

## Odd miniatures: check before generating

- Parts wider than the base: the script widens the container by itself. The warning gives the free side to turn towards the arrow; a round base can be clipped in at any rotation.
- Parts sticking out at clip height (first ~3.5 mm above the underside of the base): turn them between two clips, or raise the figure.
- Parts overhanging on every side: the finger may hit them; look at the model by eye and tell the owner.
- Square, oval or missing base: the script stops. Do not force it; design a round adapter base or ask.
- Straight-sided base: the clip only holds by friction; print the test piece.
- Heavy resin figures: clip hold was only tested on small 30 mm miniatures.

## Measurements proven by hand (0.7 mm wall, 0.32 mm layers, PLA+)

- 32 mm miniatures use a base exactly **30.00 mm** wide at its widest point.
- Clip: opening 29.84 mm in the model, 3 tabs of 38 degrees, 6.08 mm high, base raised 2.88 mm. Chosen from a printed ladder. The same clip carried over to a 50 mm base (5 tabs) was approved too. Other sizes are extrapolated: print `prova_clip` first (`PROVATE` in the script lists the approved radii).
- Screw: 2 starts, 1.45 mm thread, 40 degree flanks, 0.5 mm radial gap. If it binds use `gioco=0.6`, if loose `gioco=0.4`.
- The complete 32 (wide lid, short thread, 12.5 mm finger room) is confirmed in print. 25 and the full 50 are not yet: update the table when they are.
- The model is tied to the slicer preset: vase, **5 bottom layers**, layer 0.32 (first 0.25), line 0.7. With other values the clip starts at the wrong height; the script stops if the preset changed.

## Vase-mode traps

- The lid STL looks like a solid block with hairline cuts: correct. The 0.12 mm cuts make the single wall run in, draw a clip and come back. Two cuts must never touch.
- To show the lid in a picture, draw the sliced toolpath; a render of the STL shows a plain disc.
- Walls at most 38-40 degrees from vertical. Judge a pattern sliced, not only in a smooth render: soft waves with a crease looked dented, crisp flat facets read best.
- Compare stiffness before proposing a pattern; horizontal pleats lose about 20-30% under vertical load.
- After changing thread, gap, lid height or line width, run `strumenti/avvitamento.py`: gap while unscrewing above 0.2 mm and hold above 60% of the turn.

See also `fdm-orca-tuning` (clips inside a vase part, Orca from the command line) and `mesh-hygiene`.
