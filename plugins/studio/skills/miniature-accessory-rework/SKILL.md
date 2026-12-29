---
name: miniature-accessory-rework
description: Add or replace costume parts on an existing AI-generated (Hi3D/Tripo/Gemini) or scanned resin miniature in Blender, measured with ray casts instead of guessed - remove an old part with ray cross-sections and a lofted cutter, relief capes built as heightfield slabs, wrist rings/covers as shells from ray-measured sections, lathe tassels, curve cords, one MANIFOLD collection union, then remesh pitfalls (inner voids, volume growth), the sculpt-on-hidden-active-object trap, and client renders (grey resin, WoW-style backdrop, contact sheet without white gaps). Use for client change requests on a figure ("add a cape/cords/tassels", "new hand pose", "make it closer to the concept"), regenerating parts with Gemini + Hi3D, and preparing renders for approval.
---

# Reworking a miniature: new parts on an existing figure

Learned on a 44 mm WoW warlock for resin (Nov 2026). 1 BU = 1 mm (scale_length 0.001). Always work on a copy
(`_v2`, `_v3`), never overwrite the client file. Read `mesh-hygiene` first; report its numbers before any export.

## 1. Decide: model it, or regenerate it

- Small additions (cords, tassels, rings, an emblem, a cape pattern) -> model them on the existing mesh (sections 2-5).
- A new pose of a hand/arm, or "make it closer to the concept" -> regenerate the figure: give Gemini the client
  concept + a clean A-pose render of the current model, ask it to pose the character while keeping every detail,
  then Hi3D/Tripo. Ask the client clarifying questions first (which hand, how the prop is held, may angles change).
  Compare the result side by side with the concept image before touching Blender.
- Generated parts arrive at any scale: scale to the agreed height (measure the world bounding box), hide the old
  model, keep it in the file.

## 2. Measure with ray casts, not by eye

- `BVHTree.FromObject` + repeated `ray_cast` along a line gives the cross-section hit list (enter/exit pairs).
- Inside test: cast from the point; if the first hit has `normal . dir > 0` you are inside.
- Limb sections (wrist, neck): start from a guessed centre, cast 24-36 radial rays in the plane normal to the limb
  axis, set the centre to the centroid of the hits, repeat 3-4 times; this gives centre and radius per slice. For a
  bent hand use the wrist->knuckle axis, not the forearm axis.
- Old part to remove (an old cape): sample its back surface y(z) with rays at several heights, build a lofted cutter
  solid just behind the body (+0.3 mm margin), MANIFOLD DIFFERENCE. Then delete leftover small islands (they sit
  where the cutter was tangent, e.g. near the base).

## 3. Parts that follow the body

- **Cape / panel with relief:** a heightfield slab on a regular (u, z) grid: inner surface = sampled body back
  (smoothed, minus 0.35 mm) with curled edges, outer = inner + thickness + relief. The relief comes from distance
  fields (KDTree to polylines of the pattern: lattice, border, emblem, scrolls) through a smoothstep profile. Put
  per-face material indices and a float point attribute (`rilievo`) on it so a shader can colour raised parts.
  Keep relief at least 0.5 mm high and lines at least 0.4 mm wide for resin at 1:50-ish.
- **Rings, cuffs, covers:** build the shell directly from the measured section radii (closed tube: inner r - 0.15,
  outer r + 0.2..0.38 for a flare). Do NOT region-grow the body surface and solidify it: it catches the hand and
  sleeve and makes spikes (even-offset solidify on noisy AI meshes = huge spikes).
- **Tassels:** lathe. A polyline profile in XZ + SCREW modifier (axis Z, 36-40 steps, merge vertices) -> clean
  manifold solid. Knot = UV sphere r 0.6.
- **Cords:** a curve along a dense path snapped to the surface (pick the ray hit nearest the expected depth), bevel
  depth 0.5 with fill caps. Its mesh is non-manifold by itself, but it unions cleanly.

## 4. Join

- Put all parts in one collection and do a single MANIFOLD boolean UNION with `operand_type='COLLECTION'`. Faster and
  cleaner than many pairwise unions.
- Then: components (delete specks), thickness sample (rays inward from surface points): flag anything under 0.8 mm
  to the user instead of silently thickening.

## 5. Remesh after joining generated parts

- Voxel size from area: `sqrt(area / target_faces)` (1.5-3 M faces for a 45 mm figure).
- Voxel remesh creates **inner void islands** (closed bubbles inside the body): delete every island except the
  largest, after checking where they are (do not assume small attached parts are the islands).
- A bigger voxel fills gaps narrower than the voxel: the "light" remesh (0.06 vs 0.042) grew volume by ~10 % and
  closed gaps between fingers. Compare volume and check fingers/props before choosing.

## 6. Sculpt trap

Sculpt mode works on the **active** object even if it is hidden. If brushes "barely work" or "act at the wrong
scale", check `context.active_object`: it was a hidden older remesh with another copy (old cape collection)
overlapping. Fix: exclude stale collections from the view layer (`layer_collection.exclude = True`), hide the
rest, make the target active, re-enter Sculpt.

## 7. Client renders

- Cycles GPU, 128 samples, denoise, AgX, look "Medium High Contrast", exposure ~+0.8 (default looked dull grey),
  shadow-catcher floor, area lights re-aimed at the figure centre. Grey resin material: the client sees what prints.
- Views: front, 3/4 front, back, 3/4 back + close-ups of what changed (check each close-up frames the right part).
- Styled backdrop (e.g. WoW): render with `film_transparent=True` into one folder, composite the background in PIL
  into a second folder, so background changes need no re-render. Dark neutral radial gradient read best; coloured
  rim lights (purple/fel green) look good on dark purple but tint a grey figure on a neutral background. Avoid
  sparkles (read as snow).
- Contact sheet: rows scaled to the same height so each row fills the sheet width exactly, thin gaps in the
  background colour, no white holes.
- Draft message to the client (English), user sends it.

## 8. Splitting a big statue for shipping (dragon wings, Nov 2026)
> SUPERATA per i tagli (heightfield, piani, tagli da script): usare la **Procedura standard di taglio** in fondo. Restano validi perni, magneti, ordine di montaggio.

- Voxelize first (parity ray fill along one axis, 0.5 mm) and find the real contacts with connected-component
  tests: AI wings are fused along the back far lower than they look (membrane root down to z~62 on a 207 mm dragon),
  so a box-limited plane beside the spine does not free them. A min-cut on voxels tends to slice through thin
  membrane: use it only to locate joins, not as the seam.
- Wing cut that hides well: a thin swept "ribbon" cutter (kerf 0.1 mm) crossing the membrane 1-2 mm outboard of
  the back, following the root along the spine spikes, plus a flat clipped disc across the wing arm 8-10 mm from the
  shoulder (clean round section, room for pins). Check both ribbon edges are in air with BVH inside tests.
- Pins only where the section is thick (arm, 12 mm): 2 per wing, D4 + D3 separate printed pins, 0.12 mm radial
  clearance, walls >= 1 mm measured with radial rays; membrane edges get glued.
- After MANIFOLD booleans on an AI mesh, test assembled interference: self-intersections leave 0.05 mm slivers;
  subtract the body from each wing (MANIFOLD) to clear them. Skip the base-disc cut when an ornament is fused across it.
- Fast path without agents or Blender: `pip install manifold3d trimesh pymeshlab`. Load the STL with trimesh, wrap
  it in `manifold3d.Manifold(Mesh(vert_properties=float32, tri_verts=uint32))`: a 1.2 M-face body loads in ~3 s and a
  disc-limited plane cut (`M ^ cutter`, `M - cutter`, `decompose()` for islands) takes well under a second.
- Generic joint recipe (Vritra, Nov 2026): label voxels per piece (wings = free above the shoulder + membrane more than
  1.5 mm outboard of the eroded body core; arm = disc plane across the thick-voxel arm axis), revoxelise the mesh in the
  joint frame (rows e1,e2,d) and turn the labels into a heightfield G along d (mid air-gap, or the shared face): zero
  pull-out interference by construction. Fix-ups must not oscillate: move a fragment only if no voxel of the other main
  piece crosses the cut. Interpolated G between differently labelled columns shaves 0.1-0.5 mm slivers off the skin
  (wings lost ~175 mm3 in ~700 bits); unions of the slivers back into the piece do NOT fuse (touching faces -> islands),
  so accept and report them. Odd columns can leave a 0.5 mm "needle" through the piece: add a cylinder to the cutter.
  Pin/magnet candidates = faces lying on the cutter (open3d distance < 0.02), prefiltered with open3d rays on the uncut
  skin, then the manifold wall test; an AI dragon sitting on its base with mid-gap cuts has few real contact faces, so
  magnets often do not fit anywhere (report it). Code: adi silverman/vritra_pezzi/script (vlib.py, v2-v8).
- Interactive add-ons (CatPin etc.) are mouse/modal tools, not scriptable: the user draws, we check and render.
- Body joints (Nov 2026, Karna v3): base cut as a heightfield in coordinates sheared along a tilted assembly
  direction (no undercut by construction, legs over the tail block a vertical pull); neck as a plane limited to a
  disc; D5x14 pins along each joint direction, walls by rays on the uncut skin (rays on the slanted cut face give
  false negatives). Check assembly order: the head pulled along its axis hit the mounted wings -> head before wings.
- Joints that hold WITHOUT glue (resin, Nov 2026; researched online): resin is brittle, so no snap fits. Use
  pins for alignment + 2 neodymium magnets (8x3) per joint for hold; only the magnets get CA glue in their pockets.
  - Ribbed press-fit pins: core d/2 (0.12 radial clearance in the d+0.24 hole), 3 ribs 0.6 mm wide reaching
    0.10 mm beyond the hole wall, 1.5 mm ramps and 0.4 chamfers at both ends. Build = (core + ribs) INTERSECT a
    revolved envelope profile. Tell the user to test-print one pin + hole and adjust the rib interference
    (0.05 tight printer / 0.15 loose).
  - Magnet pockets: dia 8.2, depth 3.2 (magnet 0.2 below the face), axis = joint assembly direction, walls >= 1.2
    tested as `(shell_cylinders - (lo + hi)).volume() < 0.3` against the ASSEMBLED pair (testing each piece alone
    fails on an uneven heightfield seam), >= 8.2 mm (perpendicular) from pin holes, pair as far apart as possible.
    On a flat neck cut sample a grid on the plane; on curved seams sample cut-face centres (normal . d < -0.97) near
    the other piece (cKDTree, NOT trimesh closest_point: 2 GB on 1 M faces). Verify by volume removed per piece.
  - Script: `scripts/perni_magneti_manifold.py` (Karna, runs in ~30 s on 1.4 M faces total). Remind the user to
    mark magnet polarity before gluing.
- Undercut-free cuts by construction (Kala, Nov 2026): any cut that must slide off along d is a heightfield in a frame
  with one axis = d (base: d = +z; wings: d = arm axis). For wings: split first with a voxel bisector (EDT(body) - EDT(wing),
  marching tetrahedra), then voxelize wing and "rest" (body + other wing) in the d-frame and per column cut at the top of
  the rest below the wing top; max-filter G (5x5) where there is no wing, or the interpolated slopes shave 0.2 mm skin
  slivers off neighbouring spikes (hundreds of islands). A plain bisector or a sleeve around an arm stub always
  interferes 0.1-45 mm3 when pulled. Scripts: kala_pezzi/script/kl1b_ali_hf.py, mt.py (marching tets), vox.py (winding voxelizer).
- Base seam on a decorated plinth: if the rocks sit on a moulded band, cut 0.3 mm above the band's top rail (natural
  groove), drop F to the flange top under ornaments that hang over the band so they stay whole on the upper piece.
- STL written by trimesh reloads as triangle soup: `merge_vertices()` before building a Manifold, else NotManifold and
  every boolean/interference silently returns 0.
- Thin wing arms (inscribed r ~3 mm): even D3 pins with 1 mm walls may not fit; say so instead of forcing it.
- Speed stack (installed Nov 2026, `pip install --user manifold3d trimesh open3d embreex pymeshlab`):
  manifold3d for booleans/cuts/hulls, `open3d.t.geometry.RaycastingScene` for rays (200k rays on 600k faces
  in 0.4 s; also `compute_occupancy` / `compute_signed_distance` instead of voxel parity fills), trimesh with
  Embree for simple queries. Use Blender only for renders and .blend files. Commercial alternatives seen:
  MeshLib (fast, paid licence for business), Meshy Auto Split API / Hi3D Split-to-Print (automatic splits with
  connectors, but seams not placed to hide on statues).

## [SUPERATA: vedi Procedura standard di taglio] Cut line from the user's annotation (live-wire)
- The user draws the cut in Blender with Annotate, Placement **Surface**. Read the strokes with
  `bpy.data.annotations[...].layers/frames/strokes`, chain them by nearest endpoints into one loop,
  and resample every 0.5 mm.
- To snap the line to nearby grooves, run `scripts/livewire_annotazione.py`. It runs Dijkstra on the
  mesh edges inside a 4 mm corridor around the annotation.
  - Edge cost: `len*(0.08+((1-cav)/2)^2+0.25*(d/4)^2)`, where `cav` is normalized concavity
    (+1 groove) and `d` is the distance from the annotation.
  - Anchors every ~10 mm, each snapped to the most concave vertex within 2 mm.
- Measured on Kāla: mean concavity along the line 0.53 against 0.04 for the raw annotation, mean
  deviation 0.9 mm, 0.4 s on 370k faces. Snapping point by point (best vertex within 2.5 mm) is
  worse: the line jumps from groove to groove.
- Cut solid for a base loop: harmonic heightfield, 0.5 mm grid over the whole model. Dirichlet
  values are the loop's z, plus z = plinth top for cells more than 20 mm outside the loop.
  Solve with scipy `spsolve`, then build the prism up to z 300 with manifold.
  - Upper piece = largest component of `model ^ prism`; base = model minus that piece.
  - Check interference along +z.
- Neck loop: PCA plane of the strokes, then w(θ) in 2° bins, blended to the mean towards the
  centre. A single 8x3 magnet fits at the centre, where the surface is almost flat.

## [SUPERATA: vedi Procedura standard di taglio] Seam that follows the geometry with clean cut faces: harmonic bisector (Kāla base, Nov 2026)

Use this when the cut line is irregular (grooves between rocks, scale rows) and climbs steep faces. A
single heightfield or plane through such a line grazes near-tangent walls and leaves teeth and slivers.

`scripts/taglio_bisettore_armonico.py in.npz out_dir` (V, F, plus Annotate strokes S/L or a vertex loop
`path`; lift must be +z; ~30 s on 370k faces):

1. Directed live-wire on mesh edges. Same cost as above, plus a penalty (`--back 4`) for edges that go
   backwards in plan relative to the drawn line, so the seam itself has no undercut.
2. Min-cut on the face graph between the two sides of the seam (scipy `maximum_flow`, capacity low in
   grooves). It labels every skin face upper/lower and finds the extra rings where other parts touch
   (Kāla: one 52 mm ring across the tail tip resting on the base), so they are cut in a groove too.
3. Solve Laplace inside the solid with phi = +1 on the upper skin and -1 on the lower skin: 1 mm grid
   everywhere, 0.3 mm grid in a 4 mm tube around the seam. The surface phi = 0 passes through the seam,
   enters along the bisector of the two skins and cannot touch the skin anywhere else.
4. Draft constraint: in every column, voxels under lower skin are fixed to -1 and voxels above upper skin
   to +1, set back 0.9 mm from the seam in plan (`--arretra`). Without it the surface bulges under the
   base rocks; with no set-back it leaves a 0.3 mm feather edge all along the seam.
5. Marching cubes of phi = 0 (masked to the solid plus 3 voxels of air), thickened to a 0.06 mm blade
   (`--kerf`), `model - blade`, `decompose()`, `simplify(0.002)`.

Measured on Kāla (`scripts/misure_taglio.py original.npz pieces...`; thin = less than 0.8 mm of
material behind a cut face, upper + base piece):

| method | thin cut area mm2 | lift interference mm3 (worst step) |
|---|---|---|
| harmonic heightfield through the loop | 756 + 65 | 0 by construction |
| 2 fitted planes + voxel opening of the teeth | 37 + 52 | not re-measured (seam only roughly on the line) |
| harmonic bisector, no draft constraint | 17 + 13 | 157 |
| harmonic bisector + draft, no set-back | 226 + 21 | 10 |
| harmonic bisector + draft, set-back 0.9 | 56 + 11 | 11.5 |

- What is left: 11.5 mm3 of interference at 2 mm of lift (8 at 1 mm, 0 from 15 mm), mostly where the
  seam drops 9 mm down a vertical rock face; 354 mm3 lost to the kerf; ~460 flat triangles per piece
  (run `mesh-hygiene` before export); three paired 3 mm bumps on the cut faces. Tell the user.
- Check first whether the seam is liftable at all: cast rays up from the upper skin and sum the area that
  has lower skin above it (Kāla: 4 mm2 of 80 000). If that is large, move the line, not the cut surface.
- Rejected: splitting the skin along the seam and capping both pieces with one shared mesh (collar strips
  plus a harmonic membrane, or an obstacle-constrained heightfield). Volume is conserved exactly and the
  pieces mate with no boolean, but where the seam runs vertically or folds back in plan the cap crosses
  the skin (-2 to -32 mm3 of inverted volume) or blocks the lift (50 mm3).
- Traps: vertex ids from `scipy.sparse.csgraph` are int32, so `a * n_vertices + b` edge keys overflow
  on 185k vertices (cast to int64). Taubin smoothing of the open blade pulls its border inside the skin
  and the blade stops separating: smooth the field, not the mesh. Compute occupancy on the whole fine box;
  a mask around the coarse zero set leaves holes in the blade.
- Render the cut faces with `scripts/render_pezzo_workbench.py` (Workbench, Smooth by Angle 30°, ortho
  camera placed 2.2 radii from a `--focus x y z r` point so nearer geometry does not hide the cut).

## [Storico, superata dalla Procedura standard di taglio] Cut lessons (Kāla, 28 Nov 2026)
- **Streaky cut faces are shading, not geometry.** A mesh imported with `foreach_set` in Blender 4.1+
  is smooth, so flat caps fan their normals. Run `me.set_sharp_from_angle(angle=radians(30))` on every
  piece before rendering or showing it.
- **Live-wire line:** remove the backtracks before using it.
  - When a vertex repeats in the Dijkstra path, cut out the loop between the two visits.
  - Then remove the small self-crossings in plan view. If you skip this, the inside/outside test of the
    loop fails and the cut tears.
- **A heightfield or a single spanning surface grazing the rock walls** leaves teeth, slivers and
  fringes. The user rejects it.
  - Plane cuts keep the faces clean but follow the line only roughly (RMS 4.5 mm).
  - Use the harmonic bisector (section above).
- **Saw teeth on the cut edge** (thin walls next to the cut): `scripts/rimuovi_denti_taglio.py`.
  - Voxel grid 0.15 mm in a 3 mm band sheared on the cut, binary opening r = 3-4 voxels.
  - Keep only the components touching the cut. Marching cubes (gaussian 0.8, level 0.3, field padded
    with 4 layers below the cut), then subtract with manifold.
  - If a large chunk comes loose (it was held by a thin wall), give it to the other piece.
- **Fragments disconnected by the cut:** "the largest one stays, the others go to the other piece"
  only works for real pieces (wing tips, tail). Thin slivers do not go to the other piece: drop them
  (volume/area < 0.35 mm).
- **Process:** the user wants every cut job done with `/squadra`, a preview in Blender before cutting,
  and a mandatory check of thin walls, teeth, interference and hygiene before showing the result.

## Procedura standard di taglio (taglio_v2, 29 nov 2026)
Unico processo per dividere una statua. Script in `scripts/taglio_v2/` (taglio_v2.py regia; cucitura_v2, campo_v2,
separa_v2, perni_v2; bench.py banco; prep_casi.py prepara i casi .npz da Blender). Sostituisce heightfield, piani e
bisettore armonico delle sezioni sopra.

Passi con l'utente
1. L'utente disegna la linea in Blender con **Annotate, Placement Surface** (anche approssimativa) e indica il verso di sfilo.
2. Esporta il caso: `prep_casi.py` -> caso.npz (V, F in mm, S, L tratti, d sfilo, auto=1 se senza linea).
3. Anteprima: `python taglio_v2.py caso.npz out` -> out/anteprima.png (rosso cucitura, verde linea utente,
   arancio tratti spostati, magenta lembi previsti) + un dettaglio (raggio 12 mm) per ogni voce DA APPROVARE.
   Mostrarla all'utente in Blender/immagine e **aspettare l'ok**. In Blender: collezione `Anteprima_taglio` con copia
   della mesh colorata per lato (materiale per `side` di cucitura.npz) + curva della cucitura (`punti`), originale nascosto.
   **Linea liscia (Joseph Hollo, 5 dic 2026)**: la linea a mano dell'utente e' sporca e la capacita' dei solchi faceva
   seguire alla cucitura ogni piega a dente di sega. Ora `cucitura_v2.liscia` (sempre attiva, `CUCITURA_LISCIA=1.5`,
   fascia `CUCITURA_LISCIA_R=4` mm) rifà il min-cut con un costo di lunghezza piu' alto: segue la geometria, linea
   omogenea, senza curve inutili; accettata solo se sfilo e spessore non peggiorano (rep.json -> `liscia`). Su Joseph:
   svolte > 60 gradi da 48 a 7, 218 -> 202 mm. Se l'utente la vuole ancora piu' tesa alzare CUCITURA_LISCIA (es. 3).
   **Se il taglio non passa per lembi < 0.8 mm (lama radente)**: su Joseph con 1.5 restavano 2 lembi sotto (0.12 mm);
   risolto con `CUCITURA_LISCIA=3` + `campo_kw={'spessore': 1.5}` (esegui da Python, riusa=True). Oltre 5 la concavita'
   scende e la cucitura viene rifiutata. Perni robusti per resina, statua ~21 cm: `perni_v2.aggiungi` con perno_d=4,
   perno_prof=5, gioco=0.15 per lato (foro 4.3) via functools.partial su TG.PE.aggiungi: 3 perni, parete min 4.7 mm.
4. Taglio: `python taglio_v2.py caso.npz out --taglia [--approvo] [--perni] [--gioco 0.06] [--sformo 3]`.
   Riusa out/cucitura.npz e verifica l'hash dell'ingresso (codice 8 se cambiato). Con voci DA APPROVARE serve `--approvo`
   (codice 6 altrimenti), che si passa solo dopo l'ok esplicito dell'utente sulle immagini di dettaglio.

Codici di uscita: 2 cancello fallito (pezzi in out/scartati/), 3 colonne non sfilabili, 6 manca --approvo, 7 ingresso
non valido (isole > 1 mm3, gusci sovrapposti: "unire i gusci prima", mesh aperta), 8 hash diverso dall'anteprima.

Controlli obbligatori (cancello a due livelli, gia' nello script)
- BLOCCANTI: interferenza lungo d, sovrapposizione, non-manifold, degeneri, doppi, aghi < 0.005 mm, autointersezioni
  nuove, isole, denti, volume perso, pareti sottili: densita' (taglio + pelle nuova < 0.8 mm entro 4 mm) <= 0.12 mm2/mm
  di cucitura, ogni regione <= 5 mm2 e <= 10 mm (piu' grande solo in tratto DA APPROVARE con --approvo).
- AVVISI (pezzi consegnati con riga AVVISI): bozzi oltre 2 mm dal bordo (0.6 max / 0.2 p95), tempo > 60 s.
- Ingresso: isole < 1 mm3 tolte e riportate a parte.
- Pulizia: pulisci con hmin 0.01, poi sciogli (collassa le facce autointersecanti), se serve liscia_locale.
- Dopo: igiene mesh-hygiene sugli STL riletti e numeri riportati all'utente; mai consegnare un pezzo di scartati/.
- Banco dopo ogni modifica agli script: `python bench.py --metodo taglio_v2.py --out finaleN`, poi `--perni --no-render`.

Numeri del banco (finale3, senza perni)
| caso | esito | interf mm3 | sottile mm2/mm (s/s) | regione max area/lung (s ; s) | bozzi max >2mm | igiene | isole | vol perso | tempo s |
|---|---|---|---|---|---|---|---|---|---|
| kala_base | OK (1 lembo approvato) | 0 | 0.094/0.043 | 7.43/18.4 ; 3.92/7.0 | 0.57/0.58 | 0 | 1/1 | 0.087% | 67 |
| kala_collo | OK | 0 | 0.055/0.097 | 0.52/3.1 ; 4.26/9.3 | 0.40/0.40 | 0 | 1/1 | 0.005% | 15 |
| karna_base | NON PASSA (lembo 5.8 mm2, 12.1 mm) | 0 | 0.099/0.068 | 5.76/12.1 ; 3.46/6.7 | 0.79/0.94 | 0 | 1/1 | 0.072% | 121 |
| senza_linea | OK | 0 | 0.057/0.073 | 0.86/4.3 ; 1.25/6.8 | 0.57/0.56 | 0 | 1/1 | 0.003% | 37 |
Con --perni: tutti "OK con avvisi" (bozzi, tempo), interferenza e igiene 0; karna regione max 4.11 mm2 / 9.8 mm; 76/18/142/49 s.

Limiti noti
- karna_base: lembo di pelle sopra 12.1 mm a 0.22 mm a 1.45 mm dalla cucitura, dovuto alla lama radente; non lo prevede
  l'anteprima. Da correggere nel campo.
- Soglie pareti sottili (0.12, 5, 10) tarate sui 4 casi (+20%); soglie dei lembi previsti (2 mm2 / 6 mm) scelte a mano.
- Soglia bozzi da decidere con l'utente; con i perni la superano tutti; magnete su kala_collo non riverificato.
- Il banco approva da solo (approvo=True): nel lavoro vero l'utente guarda anteprima_approva*.png.
- Tempi 15-140 s; aghi < 0.01 mm solo riportati, bloccano sotto 0.005.

## taglio_v2, v3 version (efficiency, 29 Nov 2026)
Same commands as before (`python taglio_v2.py caso.npz out` for the preview, then add `--taglia [--approvo] [--perni]`).
The package is self-contained: no fixed paths to the bench. The only external path is the Blender default, which the
`BLENDER` env var overrides.
- **Local work:** cut only a crop around the seam (16k-464k faces), then rejoin the untouched rest.
- **Phi field:** narrow band, faster solver.
- **Gate checks:** run in parallel, only near the cut (`cancello_v3.py`).
- **Lift-off interference:** rays instead of booleans.

Bench results, fresh run on the same day (time in s; old in brackets):

| case | v3 | old | gain | v3 with pins |
|---|---|---|---|---|
| kala_base | 34 | (100) | 2.9x | 40 |
| kala_collo | 11 | (22) | 2.1x | 13 |
| karna_base | 61 | (180) | 3.0x | 62 |
| senza_linea | 26 | (53) | 2.0x | 33 |

- **Quality:** same as before. Pieces are byte-identical on 3 cases; on karna_base, 59 vertices on the lower piece moved
  by ≤0.017 mm. All 4 cases still have 0 interference, 0 non-manifold/degenerate/duplicate faces, 0 teeth and 1/1 islands.
- **Deterministic:** two runs give identical pieces.
- **Not yet verified:** rotated case, other clearances, peak memory.
- **Still open:** the karna_base flap (5.8 mm²) and the bumps of up to 1.1 mm on karna's cut faces.

## Which cut script to use (Dec 2026)
- **Solid figure, seam follows the geometry** -> `scripts/taglio_v2/` (standard procedure above). Always start here.
- **You already know which regions belong to which piece** (e.g. head above, collar below) -> same tool with seeds: add to
  the case `.npz` `semi` (one int per face: +1 upper piece, -1 lower piece, 0 free) and optionally `semi_C` (face centres,
  used to remap the seeds if welding changes the face count). Use `auto=0` and still pass `S`/`L` (a rough loop near the
  seam): with `auto=1` it stops with `KeyError: 'sezioni'`. Only the free faces are cut by min-cut. Checked: seeds are
  respected, and without `semi` the output is identical to the previous version.
- **Hollow shell** (mask, helmet, horns) -> `scripts/guscio_flangia_pioli.py`: flat planes, inner flange, chamfered edges,
  peg and socket joints, assembly test, STL and previews. It is a worked example (3 horns): adapt `BIG`, `TOP`, `SYM` and
  the input trace. Not confirmed by a physical print.
- `perni_magneti_manifold.py` adds ribbed pins and magnet pockets to pieces that are already cut.
