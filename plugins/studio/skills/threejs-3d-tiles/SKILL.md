---
name: threejs-3d-tiles
description: Stream big worlds in three.js with automatic LOD using NASA's 3d-tiles-renderer (3D Tiles 1.1, glb content) - real cities from OSM/LiDAR or invented game worlds (RPG regions, world map zooming down to a town). Covers the tileset tree and geometricError/errorTarget, Z-up tileset vs Y-up glTF, plugins (meshopt/KTX2, fade, batched, debug), one shared material, per-vertex IDs for picking that survive compression, memory caps, budgets and what stays outside the tileset (collisions, sponsors/dynamic props). Use when a three.js scene is too big to load at once, needs distance LOD or streaming, or when building a city/world pipeline.
---

# Big worlds in three.js with 3D Tiles (NASA 3d-tiles-renderer)

From Pordenone 3D (a real city, OSM + LiDAR, phones in the browser, 2026-12). The same setup fits invented
worlds (QuestWorld regions): 3D Tiles does not need real geography, a local metre frame is fine.

## What it is

- `3d-tiles-renderer` (npm; repo NASA-AMMOS/3DTilesRendererJS; 0.5.4 used) loads an OGC **3D Tiles** tileset:
  `tileset.json` = a tree of tiles, each with a bounding box, a `geometricError` and a `.glb` content.
- Each frame it picks the tiles to show: a tile refines into its children when its geometricError, projected
  to screen pixels, exceeds `tiles.errorTarget`. It loads/unloads tiles itself (LRU cache). That **is** the
  LOD system: no hand-written streamer (it saved ~14 h of planned work).
- Not an engine: three.js stays the engine. It also has Babylon.js and PlayCanvas adapters, so the data
  outlives an engine change; Cesium for Unreal/Unity reads the same tilesets.

## Tileset layout that worked

| Level | Tile | Content | geometricError |
|---|---|---|---|
| root | whole area | merged massing, no roads | 16 (tileset 64) |
| leaf | 100 m square | full detail: buildings, ground, roads | 0 |

- `refine: "REPLACE"` (children replace the parent). Start simple; `ADD` (detail added on top of the
  parent) saves data but is harder - try it later.
- Add LOD1/LOD2 levels (e.g. 400 m and 200 m tiles, errors ~8 and ~2) when the area grows; 100 m leaves
  kept a dense centre under the per-tile budget where 200 m did not.
- geometricError = metres of error versus the full model. Raise `errorTarget` on phones (12 vs 6 desktop):
  detail arrives closer, fewer tiles loaded.
- Bounding volume per tile: `{"box": [cx, cy, cz, hx,0,0, 0,hy,0, 0,0,hz]}` from the content bounds + a margin.

## Axes (the classic trap)

- Tileset frame is **Z-up** (x east, y north, z up). glTF content is **Y-up**; the renderer converts glTF to
  Z-up by the spec. So write glb vertices as `(east, up, -north)` and boxes in `(east, north, up)`.
- In three.js rotate the whole group: `tiles.group.rotation.x = -Math.PI / 2` → game frame x east, y up,
  z = -north. Check it on the first tile (a building must stand up and sit where its box is).
- Local origin in metres (a square in the centre), no ECEF/geodetic frame needed for a game.

## Engine setup

```js
import { TilesRenderer } from '3d-tiles-renderer';
import { GLTFExtensionsPlugin, TilesFadePlugin, DebugTilesPlugin, BatchedTilesPlugin } from '3d-tiles-renderer/plugins';
const tiles = new TilesRenderer('/tiles/area/tileset.json');
tiles.registerPlugin(new GLTFExtensionsPlugin({ meshoptDecoder: MeshoptDecoder, ktxLoader: ktx2 }));
tiles.registerPlugin(new TilesFadePlugin());                 // no popping between levels
tiles.registerPlugin(new DebugTilesPlugin({ enabled: false })); // toggle: colour by level, boxes
// optional: new BatchedTilesPlugin({ renderer }) - fewer draw calls, measure it
tiles.setCamera(camera); tiles.setResolutionFromRenderer(camera, renderer); scene.add(tiles.group);
// loop: camera.updateMatrixWorld(); tiles.update(); renderer.render(scene, camera);
```

- **One shared material** for the whole world (palette in vertex colours): on `load-model` swap every mesh's
  material for it. Tiles dispose their materials on unload, so neutralise it: `shared.dispose = () => {}`,
  otherwise the program is dropped and recompiled (see threejs-performance). Result: 2 programs total.
- Picking/collision: three-mesh-bvh `computeBoundsTree()` on `load-model`, `disposeBoundsTree()` on
  `dispose-model`, `Mesh.prototype.raycast = acceleratedRaycast`, `raycaster.firstHitOnly = true`.
- Memory: `tiles.lruCache` caps (`maxSize`, `maxBytesSize`) are hard: when full, refinement stops and coarse
  tiles stay. Watch `lruCache.cachedBytes` / `isFull()` on phones.
- Other plugins worth knowing: `LoadRegionPlugin` (load around the player, not only the view),
  `ReorientationPlugin` (geo tilesets), `GLTFMeshFeaturesExtension`/`GLTFStructuralMetadataExtension`
  (standard feature IDs + metadata).

## Per-object IDs (click a building / door / NPC)

- Write a per-vertex float attribute `_bid` (index into a side `buildings.json`; 0 = ground) when exporting
  the glb (trimesh: `mesh.vertex_attributes["_bid"] = ids`).
- **gltfpack drops custom attributes** ("ignoring custom attribute"). Compress with gltf-transform instead:
  `normals()`, `dedup()`, `prune()`, `quantize({pattern: /^(POSITION|NORMAL|COLOR_0)$/, quantizePosition: 14})`
  (keep the ID float), `meshopt()`. Pordenone: 1572 KB → 491 KB for 26 tiles, IDs intact.
- In three: `hit.object.geometry.attributes._bid.getX(hit.face.a)` → look up the side JSON.
- Quantisation: 12 bits over a 200 m tile is ~5 cm and flattens bevels; use 14+.

## Pipeline shape

`source data → raw glb per tile (data/build, gitignored) → pack + budget check (exit 1 if over) → public/tiles/<area>/`
- Budget file (`budget.json`): triangles and KB per tile level, triangles and draw calls on screen.
  Pordenone start: leaf ≤ 60k tri / 1 MB, screen ≤ 400k tri / 100 draw calls - tune on real phones.
- Keep outside the tileset: collisions (per-tile JSON loaded around the player: visible tiles change with
  the view, physics must not), dynamic props (cars, NPCs, sponsor signs/shop banners - change them without
  rebuilding tiles), animated foliage (InstancedMesh).
- Fog end = farthest LOD distance (450 m in Pordenone) hides the horizon cut.
- Validate tilesets with CesiumGS `3d-tiles-validator` before publishing.

## For invented worlds (RPG)

- Same tree: world map painting as the coarse root, regions, towns, then battle maps as leaves - one
  continuous zoom with fades instead of separate loads.
- Tiles are static files on a CDN: publish a new region without shipping a client update.
- Small single maps (a tabletop battle map) don't need it: one compressed glb is enough.
