---
name: resin-dice-printing
description: Methodology to model, support, print and finish polyhedral dice on an MSLA resin printer so edges stay sharp and faces flat - design rules for the STL (engraving depth, sharp vs bevelled edges, number islands, solid not hollow), vertex-down orientation with "fin" supports along the lower edges, print/wash/cure settings, then two finishing routes - opaque painted dice (filler primer, number fill flush, sealing) and translucent/clear dice (wet sanding ladder 800 -> 12000, plastic polish or clear dip coat, yellowing control) - plus masters for silicone moulds. Use for any D4-D20 set, custom/engraved dice, dice orders for clients, and when writing print instructions to send with dice STLs.
---

# Resin dice: model, print, finish

Sources: Hoffman Engineering (hoffman.engineering/tutorial/how-to-design-and-polish-custom-3d-printed-dice), Instructables "Best Support Settings for Resin", 3dx.info support removal guide, and Rybonator videos (fin supports after Rev Chumley / Imagination Labs),
plus shop practice. Pairs with `blender-engraved-dice` (building the die) and `mesh-hygiene` (export).

## 1. Model rules (Blender)

- **Engraving depth >= 1.0 mm** (1.2 mm on d20/d4 small faces is fine). 0.5 mm disappears when the
  faces are sanded. Width of strokes >= 0.6 mm or the paint will not go in / resin will not clear out.
- **Solid, not hollow**, uniform material: a die must roll fair. Never add drain holes.
- **Edges**: sharp-edged dice need fins (section 2) or they print rounded. A small bevel (0.3-0.5 mm)
  is more forgiving and hides support marks; decide per client and say which in the brief.
- **Number islands** (0, 4, 6, 8, 9, A, B...): the inner island is a separate overhang when that face
  points down; orient so those faces point up/sideways.
- **Sizes** of a standard set (checked Dec 2026 against retail sets, Dice Dragons survey; measure the finished,
  bevelled die - bevel and engraving shave ~1-1.5 mm off the nominal solid):
  | die | measure | target | retail range |
  |---|---|---|---|
  | d4 | tip to tip | ~21 | 16-27 |
  | d6 | face to face | 16 | 16-18 |
  | d8 | tip to tip | ~25 (15.5 face to face) | 24-30 |
  | d10 / d% | pole to pole x width | ~22 x 19 | 21-27 |
  | d12 | face to face | 18.5 | 18-21 |
  | d20 | face to face (tip to tip) | 20 (24) | 23-29 tip to tip |
  An earlier "d10 ~16x20" came out at 19.5 mm tip to tip: below every retail d10, too small next to the d20.
- Export: hygiene report (0 non-manifold, 0 fragments), one STL per die, plus a pre-supported STL if
  the client prints it himself. Generator for plain fonts: dicemaker.net.

## 2. Orientation and supports (Chitubox / Lychee)

- **Stand the die on one vertex**, straight up (rotate around the lowest vertex until no face leans).
  No face on the plate and no face resting on supports: the plate texture or support pits end up on
  a face and every face must be finished the same way.
- **Fin supports**: light supports, **contact 0.2 mm**, placed **touching each other** along every
  edge that leaves the bottom vertex (and on the lowest ring of edges on d12/d20). They form a solid
  wall that forces straight edges - this is what removes droopy/rounded corners on budget printers.
- Put the fin **just beside the edge, not on it**, and never over a vertex: cutting it off then
  chips nothing. Angled supports pointing at the edge work better than straight-down ones.
- **A hub under the bottom vertex is mandatory** (shaft 3 mm, cone, 0.8 mm tip, 0.15 mm into the die), plus a light
  support on number islands that overhang. Without it the first 18-46 layers (0.9-2.3 mm) of the die are printed as
  an island in the air: in real prints (Dec 2026, Saturn 4 Ultra) many dice detached and fell.

### Fins modelled in Blender (pre-supported STL): thin where they touch

Feedback from real prints: fins with a uniform thickness (0.6-0.8 mm all the way up) were hard to cut and left
a strip of fin on the die. Build every fin in three zones:

| zone | height | thickness | why |
|---|---|---|---|
| body (from the raft) | all but the last ~1.2 mm | 0.6-0.8 mm | stiff, holds the edge straight |
| neck (break line) | ~0.4 mm, about 0.8-1.0 mm below the die | taper to **0.25 mm** | the fin snaps here, not on the die |
| contact | last 0.3-0.4 mm | **0.15-0.2 mm**, knife edge | small enough to snap/cut flush |

- **Comb, not a wall, at the contact**: cut the top edge of the fin into teeth (about 0.3 mm teeth every
  0.8-1.0 mm). The continuous wall is what leaves a long ridge; teeth touching in a row still keep the edge
  straight (Hoffman: 0.2 mm contacts placed touching each other) with about half the contact area.
- **Overlap into the model only 0.05-0.1 mm**, never more: a deep overlap turns the tip into part of the die.
  Union fin and die (manifold3d) so the STL is one closed body, and check hygiene.
- Keep the fin **0.3-0.5 mm beside the edge** on the lower face, not on the edge and not on a vertex: stop every
  fin **2-3 mm short of the vertices**, so fins never join into L shapes or closed cells (suction, trapped resin).
- Fins too thin at the contact fail: dice printed with the table above (0.18 x 0.3 mm teeth, 0.08 mm overlap, no hub)
  detached and fell. **Preset `forte` (script default)**, still small witness marks:

  | | normale (old) | **forte** |
  |---|---|---|
  | body / neck / upper slab | 0.7 / 0.25 / 0.4 | **1.0 / 0.40 / 0.55** |
  | tooth (thick x wide, pitch) | 0.18 x 0.3, 0.9 | **0.30 x 0.6, 1.0** |
  | overlap into the die | 0.08 | **0.15** (3 layers) |
  | fin gap from bottom vertex / far end | 2.5 / 2.5 | **1.2 / 2.0** |
  | hub shaft / tip / overlap | 2.0 / 0.6 / 0.10 | **3.0 / 0.8 / 0.15** |
  | raft | 1.0, square edge, margin 1.5 | **1.5: 0.6 plate + 45 deg flared lip, margin 2.0** |
  | ribs | no | **triangular ribs 0.8 mm across each fin** (radial: both sides; ring: outward only) |

  Result on 8 test dice: contact area x2.7-4.1 (d20 4.4 -> 15.7 mm2, d6 1.6 -> 6.2), supports volume x1.9-2.7,
  supports one body, no closed cells (checked at every height), first contact at the vertex. Ribs are tested for
  closed cells at their wide base too (near the hub, neighbouring ribs can seal suction cups on the raft): a rib that
  closes a cell is shrunk, then made one-sided, then dropped. Lychee "Medium/Heavy" tips are 0.4/0.6 mm, Phrozen
  light supports 0.6-0.8 mm: 0.3 x 0.6 teeth are still on the light side. If 3-4 fin dice (d4, d6, d8) still fall:
  teeth 0.35 x 0.7 before adding a second row of fins.
- Removal: soak the die in warm water (40-50 C) for a few minutes before cutting, then cut fins **before the
  final cure** (green resin is softer), flush cutter flat on the face, starting from the neck. Sand the
  remaining tooth marks 400 -> 800 wet.
- Support even the d6 - do not print it flat on the plate.
- **Decimate each die to ~120k triangles before the supports** (Blender Decimate Collapse + triangulate, then the
  mesh-hygiene checks). Undecimated SDF dice gave 45 MB per die and 580 MB plates; decimated: 6 MB per die.
- Script (offline, no Blender): `python scripts/fin_supports.py die.npz|die.stl out.stl --png preview.png [--forza forte|normale]`
  For d10/d% (kite faces, uneven corner radii) add `--corner 0.85`: corners are found at 85 % of the max radius and the
  fin edges are the real hull edges (coplanar kite diagonals dropped), giving 5 fins from the bottom pole.
  (numpy, trimesh, manifold3d, scipy, matplotlib for the PNG). Stands the die on a vertex 5 mm over the raft,
  builds hub + fins (+ ribs in `forte`), unions supports first, then with the die, collapses needle slivers and
  removes/flips flat "cap" triangles. Prints: `contact_area` and `sup_vol`, `first contact above vertex` (must be 0),
  `air-start islands near vertex` (must be 0), `tip touches`, `teeth / touching` (touching >= teeth+1), `closed cells`
  (max over every height from the raft to the vertex, 0), `sup bodies` (1), `ribs/hub in die` (0), raft bbox, and hygiene (watertight, bodies, non-manifold, dup verts,
  degenerate in -> out). Ring fins only on edges whose both corners are below the equator by 8 % of the radius (an
  equator edge on the d8 used to get a 16 mm ring fin). Convex dice only (corners from the hull); ~1 min per die.

## 3. Print and post-process

- Layer 0.05 mm, normal exposure for the resin (+~2 s for cheap resins vs premium ones).
- Saturn 4 Ultra: the tilt release is fixed, not adjustable (Elegoo FAQ), so do not use the fast mode. Shop practice
  (not from the sources): normal exposure +10-20 % and resin at 25 C or more when supported dice detach.
- Wash 5 min in IPA 91%+ (or resin cleaner), dry fully.
- Cut fins before the final cure, after a warm-water soak, flush cutters lying flat on the face; pull the island supports.
- Cure: **opaque** 5-10 min; **clear** short cure (2-3 min, or under water) - over-curing yellows it.

## 4a. Opaque dice (painted, primer)

1. Sand support ridges and layer lines: 400 -> 600 -> 800 wet, **one direction per face** (circles
   round the edges). Use a flat block or glass with the paper on it to keep faces flat.
2. **Filler primer** (spray, thin coats), let dry, wet sand 800 -> 1000 so faces are smooth.
3. Base colour by airbrush/spray; optional gloss coat before step 4 so the fill wipes off cleanly.
4. **Fill the numbers**: acrylic/enamel or paint pen into the engraving, wait a minute, wipe the face
   flat with a barely damp cloth/card (enamel: thinner) so paint stays only in the recess.
5. **Seal**: 2-3 thin coats of gloss or satin varnish (2K/UV varnish lasts best for rolling dice).

## 4b. Translucent / clear dice

1. Clear resin, short cure (section 3). Remove supports.
2. **Wet sanding ladder**, ~20 strokes per face per grit, one direction, on a flat backing:
   800 -> 1500 -> 2000 paper, then Micro-Mesh 2400, 3200, 3600, 4000, 6000, 8000, 12000.
   Faces look worse (frosted) until the last grits - normal. About 1 h per set by hand; a turntable /
   pottery wheel with paper (Zona papers) speeds it up.
3. **Polish** with plastic polish (Meguiar's PlastX or similar) and a microfibre cloth.
   Shortcut instead of the full ladder: sand to 1500 then **dip/brush a thin coat of the same clear
   resin** (or spray clear 2K gloss) and cure - glassy at once.
4. Fill numbers last (opaque paint or pigmented resin, wipe flush, re-polish the face).
5. Expect visible micro-bubbles inside: degas or warm the resin, print slower lifts.

## 4c. Acrylic number fill (shop default) and UV gloss resin

- Seal the surface **before** filling (varnish or a thin UV gloss resin coat): on bare sanded resin
  acrylic stains the sanding scratches around the numbers.
- Fill with slightly thick acrylic, wait ~1 min, wipe the face with a barely damp sponge/cloth over a
  flat card; second pass if it shrinks. Let it dry fully (hours) before the top coat.
- Acrylic is not durable on a rolling die: always top-coat (varnish, or thin UV resin on faces only -
  resin pooling on edges rounds them and unbalances the die).
- Clear dice with UV gloss resin: sand to 1500, thin UV resin coat (replaces 2000-12000 + polish),
  acrylic fill, final thin UV resin/varnish. Use the shop's existing varnish/resin before buying.

## 5. Masters for silicone moulds (cast dice)

- Printed resin is softer than casting resin and scratches; for real use, cast from a mould.
- SLA resin **inhibits platinum silicone**: coat (Inhibit X or clear gloss) or let the master air out
  for weeks, and test on a scrap first. Sand masters to 2000+ before moulding: every scratch is cast.

## Checklist to give the client / user

engraving >= 1 mm - vertex down - fins beside the edges + hub under the bottom vertex (script `--forza forte`: body 1.0, neck 0.4, teeth 0.3 x 0.6, overlap 0.15, ribs, 1.5 mm chamfered raft; check first contact 0, air islands 0, closed cells 0) - 0.05 mm layers, no fast mode -
short cure if clear - sand one direction on a flat block - opaque: filler primer, fill, varnish -
clear: ladder to 12000 + polish (or dip coat).
