---
name: bambu-multicolor-3mf
description: Turn a textured figure (Tripo, Hi3D, any mesh with a color texture) into a clean, already painted multicolor 3MF for Bambu Studio (P3C and other multi-material printers) - one filament per area, smooth borders, exact eyes/buttons/logos, no specks. Use when asked for multicolor, "colora il modello", "file 3mf a colori", AMS/filament painting, or when a color file has jagged borders, dark patches or wrong-colored spots. Scripts ready to run.
---

# Multicolor 3MF for Bambu Studio

Scripts are in `scripts/`, tested end to end on a 10 cm chibi (6 filaments, 0.12 mm, sliced without errors by the
Bambu Studio CLI). **Not yet confirmed by a physical print**: update this line after the first one.

## Why not "nearest filament per triangle"
That is what ready-made converters do (e.g. `heyixuan2/bambu-studio-ai`, MIT, good for a quick draft). On figures it gives
shadows painted black, brown patches in glasses, saw-tooth irises. Here **texture decides large areas, shape decides details**.

## Steps
Work in a scratch folder `W`, on COPIES of the .blend and STL. `BL` = Blender 5.1, `py` = Python with numpy, scipy, trimesh, Pillow.

| # | Command | What it does |
|---|---|---|
| 1 | `BL -b --factory-startup W/copy.blend --python 1_estrai.py -- W OBJECT 1000` | dense mesh + UV + texture to `mesh.npz` (last number = file units to mm) |
| 2 | `py 2_campiona.py W` | Lab color of every face; lists the colors found per height band: choose the samples of each filament |
| 3 | copy `3_zone_esempio.py` into `W`, adapt it, `MULTICOLOR=<scripts> py W/3_zone_esempio.py W` | areas on the dense mesh (`zone.npz`) |
| 3b | `py logo.py W x0 x1 z0 z1 ymax threshold zcut` | only for a flat logo or text on the front: clean mask read from the texture |
| 4 | `py 4_colora.py W print.stl 0.4` | areas onto the print mesh, denser triangles along borders, removes what the nozzle cannot print |
| 5 | `py 5_scrivi_3mf.py W out.3mf "Name"` | painted Bambu project (refuses to overwrite) |
| 6 | `BL -b --factory-startup --python 6_anteprima.py -- W` | six views `r0..r5.png`: LOOK at them, close up |
| 7 | `bambu-studio.exe --slice 1 --outputdir W/sl out.3mf` | must end with 0; time and grams are at the top of the gcode |

Step 3 is the only one written per figure. The example's coordinates belong to that one figure: never reuse the numbers.

## Rules that made the difference
- **Weld by position before any neighbour logic.** UV seams cut the mesh into hundreds of islands (239 in the test) and
  smoothing silently stops at each seam.
- **Several Lab samples per filament** (light, half-shade, shade); lightness weighs less than hue. Forbid impossible colors by
  height (no skin in the shoes, no yellow in the head).
- **Texture shadows are not black filament**: erase them (collar, jacket folds) and refill from the neighbours.
- **Eyes = ellipses** (white, iris, pupil, highlight) fitted by moments; **round buttons = 3D spheres**; **logo = mask**. Evaluated
  on the refined triangles, so the borders are true curves.
- **Glasses = depth, not color**: front depth map, lens hole, ring around it; temples = straight line fitted along the side.
  Forward-facing skin that lies BEHIND the frame plane is nose or cheek, not frame.
- **Refine only the borders**: a print mesh of 285k triangles has ~0.3 mm facets, visible in letters and irises. Splitting marked
  EDGES (not faces) keeps the mesh watertight: 285k to 372k instead of 2M.
- **Nozzle filter**: a color in the minority within ~0.85 nozzle widths gives way. Eyes, buttons and logo are exempt.
- Order of work: finish the geometry first. If expression or shape changes, run again from step 1.

## 3MF facts
- `paint_color` per `<triangle>`: filament 1 = no attribute, 2 = `8`, 3 = `0C`, 4 = `1C`, 5 = `2C`, 6 = `3C`, 7 = `4C`.
- `profili/p3c_safe_012.json` is a P3C 0.12 mm project config (tree supports, matte PLA). Step 5 stretches the per-filament arrays
  to the number of colors: on the P3C many hold 2 values per filament (`filament_self_index`), a wrong length breaks the project.
  All filaments become copies of the first one's type; for another printer or layer height pass your own `project_settings.config`.
- P3C: up to 6 standard filaments + 1 TPU. Use colors the user already owns; colors in the file are only labels.
- Do not use this preset name for files with different values, and check supports and tower in Bambu Studio before printing.

## Check before delivering
Print mesh watertight, 0 non-manifold, 0 degenerate BEFORE and AFTER refining (step 4 prints both); same volume and size; look
closely at eyes, glasses near the nose, ears, collar, cuffs, buttons, letters. Letters under ~1 mm tall may not print cleanly with 0.4.

- Half-closed eyes: optional `palpebre` array in `zone.npz` (per eye: cx, upper lid z, slope, lower lid z, lash thickness); `4_colora.py` paints skin above/below and a lash line. Check the client reference first: a suspicious look often comes from the brows, with the eyes fully open.
