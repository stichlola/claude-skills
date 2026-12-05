---
name: mesh-hygiene
description: General rule for ALL 3D modelling work (Blender, scans, Tripo/AI models, booleans, remesh, sculpt, cuts, imports, STL/OBJ/FBX/GLB export for printing or games) - check and clean dirty geometry before handing a mesh over or exporting it, and report the numbers - duplicate vertices and edges, degenerate or zero-thickness triangles, non-manifold edges and holes, bowtie vertices, flipped normals, tiny loose islands. Includes a background Blender script that checks and cleans, and what "clean" means for print vs game meshes. Read it at the start of any session that touches 3D models.
---

# Mesh hygiene (every 3D job, user rule)

Every time a mesh leaves your hands (export, delivery to a client, hand-off to another tool or agent, or before
reporting a modelling step as done), check it for dirty geometry, clean it, and put the numbers in your report.
Boolean operations, voxel remesh, decimation, sculpt, cuts, mirror/merge, AI generators (Tripo) and imports all leave
defects that Blender's viewport does not show and that only appear later in a slicer or game engine.

## What to check (numbers, before and after)

| Defect | How to measure | Why it matters |
|---|---|---|
| duplicate vertices | positions rounded to 0.001 mm, count repeats | hidden seams, non-manifold edges, broken normals |
| duplicate edges / faces | same vertex pair or set twice | slicer errors, z-fighting |
| degenerate triangles | after triangulating: area < 1e-8, or height (2*area / longest edge) < 0.001 mm | slicers report "zero-thickness geometry", engines get NaN normals |
| non-manifold edges, holes | edges with != 2 faces | not watertight: slicer guesses, booleans fail |
| bowtie vertices | two fans of faces touching in one vertex | non-manifold in slicers, breaks booleans |
| flipped normals | signed volume < 0, or normals inconsistent with neighbours | inside-out prints, black faces in games |
| loose specks | islands with a handful of vertices | stray blobs in the slicer, wasted draw calls |
| volume | `bmesh.calc_volume()` before/after cleaning | proves the cleaning did not change the part |

"0 non-manifold" in Blender is not enough: a 2-million-triangle mask body with 0 non-manifold edges still had
1060 zero-thickness faces and 738 doubled vertices, which OrcaSlicer flagged only at slicing time.

## How to clean (Blender, background run on a copy)

`scripts/mesh_clean.py`:

```
blender -b copy.blend --python mesh_clean.py -- <out_dir> [object names]          # check + clean + STL export
blender -b copy.blend --python mesh_clean.py -- <out_dir> [object names] --check  # report only
```

Steps it runs: triangulate; `remove_doubles(0.002)` + `dissolve_degenerate(0.002)`, collapse the shortest edge of
faces that are still flat (three passes); then until manifold: delete two rings of faces around each non-manifold
edge, `split_edges` on bowties, `holes_fill(sides=0)`, triangulate, merge by 0.0005; delete islands under 50
vertices; recalc normals. On 1-2 M-triangle print parts the volume changed < 0.5 cm3 and pins/sockets stayed intact.
Then swap the cleaned mesh data into the live file (load the objects from the cleaned blend, assign their `data` to
the live objects, remove the orphans) and re-export from there.

Heavy meshes: run it in a background Blender, not through an MCP call (60 s timeout).

Big boolean results (a 2.6 M-triangle base with several Tripo parts unioned in) can need many repair rounds: each round
fills holes that open new bad edges nearby. The script loops up to 30 rounds; always read the DOPO line and run it
again on `cleaned.blend` if non_manifold is still above 0.

## Booleans: simplify first, never after

Decimate every cutter / fill shape **before** the boolean (pymeshlab quadric edge collapse with `preservetopology`,
`planarquadric`, `optimalplacement`; keep the decimated shape only if it is still watertight and its volume moved < 3 %),
then boolean with manifold3d. Marching-cubes cutters for engraved dice gave 0.6-1.5 M-face results that made the
3D Print Toolbox and renders crawl; decimating the boolean *result* afterwards (and then `dissolve_degenerate`) reopened
3-8 non-manifold edges per die and left hundreds of slivers. Decimating the cutters first keeps the result light and clean.

## Print vs game meshes

- **Print (STL/3MF):** everything above, and the result must be watertight (0 non-manifold, positive volume).
  Also check wall thickness where you cut or sculpted (a sculpted base went down to 0.2 mm).
- **Decimate the finished mesh before exporting for print** (user rule, Dec 2026). SDF/voxel/remesh output is huge:
  a 20 mm engraved die came out at 0.7-1.2 M triangles, and a plate of 12 supported dice weighed 580 MB, too heavy for
  the slicer. Decimate (Collapse, triangulate) to ~120k triangles per small part (dice, minis up to ~30 mm), then
  re-run the checks above and report the numbers before/after. At 120k the engraving stayed sharp and every die was
  still 0 non-manifold, one body; a supported die went from ~45 MB to 6 MB.
  Order: build -> clean -> decimate -> add supports -> plate. This is the final export step. It is not the boolean
  rule below: there you simplify the *cutters*, never the boolean result that you are still going to edit.
- **Games (FBX/GLB/OBJ):** duplicates, degenerate triangles, flipped normals and specks matter; open meshes are
  fine, so do NOT fill holes on purpose-open geometry (planes, cards, foliage). Keep UV seams: merge doubles only
  with UV-aware tools, or the seams collapse.

## Report format

Per part: faces, duplicate vertices, degenerate faces, flat faces, non-manifold edges, specks removed, volume
before -> after. One line each; say plainly if something could not be fixed.
