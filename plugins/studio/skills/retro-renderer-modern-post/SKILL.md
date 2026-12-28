---
name: retro-renderer-modern-post
description: Adding modern rendering effects to an old-console game's PC renderer (OpenGOAL Jak 3 here, OpenGL) without touching its assets - one post pass between the 3D buckets and the HUD, view-space positions rebuilt from the game's own projection, then TAA by wrapping the world shaders' main() with a per-frame jitter, volumetric mist marched in view space, sun shadow maps from the loader's world-space buffers, dynamic lights from the levels' own lamp data, screen-space sun shadows, SSAO/SSGI, bloom, god rays, water reflections; plus how to test sun-dependent effects and what screen space cannot do. Use when the user wants "next-gen" or remaster-style graphics in a decompiled/ported game's renderer, or asks for TAA, volumetrics, AO or similar in such a renderer.
---

# Modern post effects in a retro game's renderer

From Jak 3 Enhanced (an OpenGOAL fork). The game's levels have no normals (light is baked into
vertex colours) and no motion vectors; everything below works from the depth buffer and the
camera the game hands over each frame.

## The frame

- Run the effects **once, on the finished 3D scene, before the HUD buckets** (minimap, text stay
  sharp and ungraded). Copy the scene and the depth into textures first (a blit also resolves MSAA).
- **Save the game's projection where the renderer builds its camera matrix** (here
  `make_new_cam_mat`): depth constants, fx, fy, the world->view rotation and the camera position.
  With them: view position from depth, world position, world up in view space (fog by height),
  the previous frame's view (reprojection), the sun in view space.
- Check the scale factors the vertex shaders apply (here y is scaled by 512/416 * 0.5): the
  rebuilt positions are wrong by exactly that factor otherwise.
- Every effect is a setting with an ImGui slider and an env switch (`JAK_ENHANCED_<X>`), so test
  runs can turn one off without rebuilding.

## TAA in a renderer that has no velocity buffer

- **Jitter**: wrap the vertex shader source at load time - rename `void main()` to
  `enh_original_main()` and append a `main()` that calls it and adds `enh_jitter * gl_Position.w`
  to `gl_Position.xy`. Only for the shaders that draw the world into the frame (level, actors,
  particles, water, sky); never the HUD, post passes or anything drawing into offscreen textures
  (texture animation, eyes, sky blend). Set the uniform once per frame for every program
  (Halton 2,3, 8 samples, in NDC: pixels * 2 / size).
- **Resolve**: reproject with the camera only (depth for the world, rotation only for the sky),
  Catmull-Rom history fetch (stays sharp), variance clipping in YCoCg against the 3x3
  neighbourhood (this is what stops trails on characters that move with the camera), less history
  on fast pixels, reset on a camera cut. Ping-pong two RGBA16F buffers.
- Composite then reads the TAA output; switch FXAA off while TAA runs.
- Cost here: ~0.1 ms. Compare a still shot with it on/off, zoomed on thin diagonals.

## Volumetric mist

- Half resolution, march the view ray to the depth (24 steps, jittered per pixel and frame - the
  TAA smooths the noise), density = ground mist falling with height above the camera, patches of
  drifting 3D noise in world space; light = fog colour + sun * Henyey-Greenstein phase * sun
  visibility. Upsample with depth weights or the mist behind a character bleeds over it.
- **Sun visibility in screen space** (march toward the sun through the depth buffer) only gives
  soft darkening; crisp shafts in alleys need a real sun shadow map (below). Keep the visibility
  test in one function so the shadow map can replace it.
- **Energy**: forward scattering toward the sun blows out quickly; cap the sun term and start
  subtle (density ~0.004/m, falloff ~4 m). Water and low ground far below the camera are inside the
  densest layer - judge the defaults on a view over water.

## Sun shadow map from the loader's data

- No need to touch each renderer: the loader already holds the static level geometry on the GPU
  with **world-space vertex positions** (tfrag and non-wind tie are pre-transformed; here
  `LevelData::tfrag_vertex_data`, `tie_data`, stride = `PreloadedVertex`). Draw it depth-only from
  the sun with one tiny shader and one VAO rebound per buffer. Tfrag keeps its indices on the CPU
  (streamed after culling) - upload them once per level load id, free them when the level goes.
  Skip LOD/low-res and water trees, honour strips + primitive restart.
- Orthographic map around a point ahead of the camera, **snapped to whole texels** in light space
  (no crawling edges), 4096 over ~160 m; depth 32F with hardware compare (`sampler2DShadow`),
  polygon offset, normal offset at lookup, fade at the edge. Save and restore the game's depth
  clear value and depth func.
- **Snap from an anchor near the camera, not the world origin** (lesson, Jak Enhanced): snapping
  `dot(right, center)` in absolute world coordinates makes the sun's slow turn slide the grid by
  angle x km (9 cm a frame) in random sub-texel fractions: crawl. Stepping the light direction
  (0.15 deg) hid it but made every shadow jump ~once a second with a fast game day. Snap
  `dot(right, center - A) + dot(right, A)` with A re-set near the camera every ~32 m: the direction
  can follow the sun every frame, drift is angle x distance from the camera (slow, even), cost zero.
  Log the sun's turn per 5 s (0.2 deg/s in Jak 3) before choosing a step or crossfade.
- A "giant" character shadow at night was the game's own shadow volume (kept under a low sun/moon) stacked on the moon map's: find the pass by toggling each in one run and measuring mean luma of the dark patch vs the lit side (only the game-shadow toggle moved it, 36.7 -> 47.4 vs 45), then hide the game's at night.
- Point-light cube maps: leave out characters within ~1.5 m of the light (a shoulder-mounted
  sidekick passing a wall lamp cast a shadow 5-10x his size); a real lamp is no point.
- Test configs may run a preset with the shadow map off: force it (`JAK_ENHANCED_PRESET=2`,
  `JAK_ENHANCED_SHADOWS=1`) and check the pass shows in the log before measuring anything.
- Any geometry the game's shaders discard (cut volumes) must be discarded in the shadow pass too.
- Apply it only on surfaces facing the sun (normals from depth), at ~35 %: the baked vertex light
  already darkens what faces away, and a full-strength shadow over a mostly-shaded area crushes it.
- Characters: the skinned renderer (here Merc2) uploads one bone buffer per flush and reuses it.
  Copy its bones (CPU side, at an aligned offset) and its opaque draws as it flushes, then replay
  them in the shadow pass with a depth-only copy of its vertex shader. The bones end in camera
  space: back to the world with the saved camera. **Check the sign**: here merc's camera space is
  the view space negated (`-X * p`), and the first try put every shadow behind the camera. Debug
  it by logging the bone translation nearest the player in world space - it should land within
  centimeters. Many bone slots are uninitialized garbage; only the ones vertices reference matter.
- Wind-swayed props (instanced, a matrix per instance swayed each frame): bake the still instance
  matrices into one world-space buffer per level; only the translation's xyz is a position (w holds
  other data). Alpha-test their textures in the shadow pass or leaf cards cast solid squares.
- The game may already draw its own short shadow under the player; the sun-map one just adds the
  long cast, so leave the game's on. Test casters with the strength at 1.0 and the sun turned
  sideways (`JAK_ENHANCED_SUN_YAW`), then judge at the real strength.
- The volumetric mist's sun test becomes one shadow-map lookup -> crisp shafts through gaps.

## Dynamic lights from the game's own lamps

- **Steady light slots (Haven at night: 200+ lights in view, 32 uniform slots).** Picking the 32
  best scores each frame (or a "kept" list with a hard cap) pops lights on/off. What worked: a
  persistent track per light by world place (exclusive nearest match, ~1.5 m), kept while out of
  view (frustum only decides the upload, so a light is back at full strength after a camera turn);
  a wanted set of 28 that may only take a slot when one is free, losers fading out *in* their slot;
  a light in view with no slot held at 0 (else it pops in at its old strength when a slot frees);
  one limiter on the uploaded r+g+b per frame (fade and colour easing together, ~3/s, max 0.06 a
  frame). Shadow casters (the first N the shader shadows) as their own hysteresis set uploaded
  first, their shadow weight eased and packed into the existing per-light float (16*w + slot +
  0.9*map share) instead of new uniforms. Flashes match only flash tracks (an explosion near the
  lantern stole its track). Measure with an algorithm-agnostic log from the uploaded list alone
  (new/gone-in-view/per-frame luma jump/caster changes).
- Follow-ups that mattered: match tracks at their *predicted* place (velocity), plus a second
  chance within ~8 m for a track seen last frame (same hue), and snap the position (ease only on a
  live/memory handover): with a 1.5 m match and eased position, car lights lost their track every
  few frames and shots got a new track at w=0 each frame (no light). Moving lights fade fast and
  are counted apart in the metric. Match the metric by track id, not by place: two tracks at one
  lamp (one leaving view, one entering) read as a 1.2 luma "jump". Shadow cube maps: more slots
  than casters (12 for 8), the map's place uploaded per light instead of per slot (same uniform
  size), maps only for near casters (~35 m): assigns per 360 turn fell 15 -> 2 on the second turn.
  A remembered lamp peak must ignore other-hue glows (a passing shot turned a lamp red for 4 s).
- Test setup: `-TestCfg` boots the Performance preset, which turns dynamic lights off (0
  candidates): add `-Env @{ JAK_ENHANCED_PRESET = '2' }`. Test instance n reads
  `local\tuning_i<n>.json`, not the user's `local\tuning.json`: drive phases (debug.pad camera turn,
  debug.route walk, a tag key printed in the log) there. PowerShell: `R` is an alias of
  Invoke-History, don't name a helper function R.


- First try: every glow sprite (the renderer's "flare" quads) as a point light. Almost invisible:
  glows are few, faint (colours ~0.15), often doubled, mostly high up or far away (the moon is
  one) - normalise the hue, merge duplicates, cull by distance, but don't rely on them alone.
- The real source is the level data: Jak's levels carry **light spheres** (`light-hash` ->
  `light-sphere-array`: bsphere = position + radius, rgb colour, brightness, a time-of-day
  palette index whose `mood-context times[i].w` switches night lamps on). The game only uses them
  to light actors. A small GOAL function in the time-of-day update sends the ones within 80 m of
  the camera through one kernel call (array of vector pairs, copied under a mutex because the
  renderer runs on another thread). That's what lights the street at night.
- Shade them in the composite: normals rebuilt from depth (pick the smaller-difference neighbour
  on each axis), `(1 - d^2/r^2)^2` falloff, wrap lighting (`ndl*0.85+0.15`), tinted by the scene
  colour plus a small constant so dark surfaces still pick up light. Up to 32 per frame, sorted by
  brightness * r/(dist+r). Start ~0.75: a strong lamp next to a wall burns it white.
- Test at night: a switch that sets the hour after boot (`JAK_ENHANCED_HOUR`), on/off pairs
  side by side. The AO debug view hides the lights - take the shots without it.
- Shadows for them in screen space: per pixel, for the few strongest lights in range, 8 jittered
  steps toward the light through the depth buffer (up to ~3 m, stopping short of the light: lamps
  sit inside their housing), blocked when the depth is in front by less than a thickness (~1.5 m).
  Back faces only get wrap light, so a "blocked" debug view must weight by the light actually
  removed or it looks wrong everywhere. Cost ~0.05 ms.
- Runs aren't deterministic (camera, NPCs): for an A/B in one frame, apply the effect to half the
  screen (`tex_coord.x > 0.5`) temporarily.

## Glowing surfaces as lights (lava, eco, crystals, lamp/neon textures)

- Source: the loader keeps tfrag/tie **world-space vertices on the CPU** (`tree.unpacked`) and
  texture names (`debug_name`) plus RGBA texels. Once per level load, gather the triangles of the
  draws whose texture is in a per-game name table into 2-7 m cells (area-weighted centroid, lifted
  off the surface); colour from the texture's brightest quarter, hue boosted (glow textures are
  painted near white). Feed them into the same steady-track candidate list as the lamps, capped
  (~10 a frame), flagged in the light colour's alpha so the shader gives them soft wrap, no shadow
  and no air halo. Cost (Jak 1 lavatube, 6.9k cells, 2560x1600): GPU +0.4 ms, CPU +0.8 ms.
- Find the names with a dump (every texture a level draws: name, triangles, bright colour, share of
  near-white texels), never by a bare substring: all of Jak 1 lavatube's textures start "lava-".
- Jak 1 has no glow sprites: its eco (vents, clusters) is additive Sprite3 particles of a few
  pictures (hotdot, middot, bigpuff, starflash); keep the saturated non-orange ones (the same
  pictures make dust and fire). Sprite vertex rgba is /255 (128 = 0.5). Jak 1 runs the post pass
  **before** the sprite buckets: read last frame's list.
- A/B at Haven's Hip Hog is useless: its signs blink and an hour set by tuning takes ~30 s to settle.

## More lights than uniform slots: a block, tiles and depth slices (lesson, Jak Enhanced)

- **Light arrays as plain uniforms eat the constant registers** (NVIDIA: 1024 a program, error
  `C6020: Constant register limit exceeded`; `vec4 pos[32]` + `vec4 color[32]` are 64 of them, and a
  big uber-shader has none to spare). Move them to a **std140 uniform block** (`layout(std140,
  binding = N)`, one `glBufferSubData` a frame): 160 lights cost no register, the loops keep the same
  names, and a member reads as fast as a uniform. Packing the lights into an integer texture instead
  costs a fetch per light and pixel: 21 lights went from 12.3 to 13.2 ms at 2560x1600. A block is
  not copied by a "copy the uniforms to the variant programs" helper: bind it by binding point.
- **Which lights a pixel walks**: one small RGBA32UI texture holds the per-tile masks (32x18 tiles,
  32 lights a channel, more rows for more lights) and, in two more rows, the lights per **depth
  slice** (32 slices, 4 an octave from 1 m). A surface pixel ANDs its tile with its slice: a street's
  lamps stand behind one another and share their tiles, so the slices are what cuts (150 lights at
  Haven's port: 18.3 -> 17.3 ms; no tiles at all 26.2). Effects along the whole ray (glow in the
  air, halos) take the tile mask only.
- **Tile span = the sphere's outline, not its box's hull.** Per axis the two tangent lines from the
  eye: slopes `(a*t -+ r*z) / (z*t +- r*a)` with `t = sqrt(a*a + z*z - r*r)`; the hull of the 8
  projected box corners gives a far light about twice the tiles. Grow the radius only by what that
  light really takes (highlights, air glow, halo), not by the worst case for all.
- **Per-view effects stay with a few "main" lights** (air glow, images on water, halos): pick them
  with hysteresis and ease a per-light share in and out (0.7 s), or they switch as the order
  changes. Send the subset as a bit mask from the CPU (`tile & fx_bits`) so the shader's loop
  doesn't read every light to find out it has nothing to do.
- **Signs drawn as sprites as lights**: the sprite renderer hands over the quads of the named
  pictures, merged by place into steady lights. A sprite has no normal or depth, so its own light
  tints its picture: send the posters' quads too and skip the glow lights where the view ray crosses
  a quad at or before the surface; skip them in the sprite renderer's own lighting as well.
- **Timing shader compiles needs the driver's cache under control** (NVIDIA): the same text links
  in ~70 ms, the same code with other text (a renamed local, a new comment elsewhere) ~10 s, cold
  ~27 s for this shader; a trailing unique comment does not make it cold, and the cache is per
  executable. "The new shader compiles twice as slow" was warm against cold: compare cold with
  cold (a tiny offline GL program that compiles each variant once).
- **A/B against the released shader in one run**: keep sending the old uniforms (no-ops for the new
  shader, location -1) and hot-swap the old shader file in; with other games on the same GPU only
  such same-run numbers mean anything (the same shader read 12.3 ms in one run, 17.4 in another).

## Fires from the glow sprites

- The glow sprites are the cheapest source of "where is a fire": an orange-to-yellow glow, flame
  sized. But colour alone also catches muzzle flashes and shots (a firefight lit the whole test
  scene). Keep a small memory of warm glows by world position (merge within ~1.5 m: a flame is
  several glows that come and go): a fire is one that has glowed there for a second in most frames
  (~60%+); a gun fired from a standing enemy glows in bursts, shots move on.
- Texture names don't help (fires and lamps share the generic glow texture).
- Don't key the lamps' and fires' strength only on the clock (night factor): indoors (temples,
  caves, palace halls) at noon they then stay at day strength (Jak 3 temple: ~1/4 of the night's), so
  the torches light nothing on the floor. Give the light rig an "enclosed" factor too (area flag, or
  little sky visible on screen / no sun shadow coverage).
- Gate a night-only fix on the real night factor, not an option's share: in Jak Enhanced
  `night_dark.x` is the dark-nights option (~0 in Haven), `clouds.w` the night itself. A fix keyed on
  the wrong one "does nothing" in A/B; prove the path runs first with an absurd value (x30).
- Night water: a constant body color that is night-dimmed, between walls whose reflection is also
  dark, turns into a black hole beside lit pavement (Haven canal 23h: 0.26x vanilla, open harbour
  0.77x). Floor the body at a share of the game's own water color by night (0.5).
- Before you call a dark band on the far sea at night a bug, measure the same rows in vanilla.
  At Spargus 22h the far rows were 0.4x the near water, and vanilla's were 0.6x. The rippled
  reflected ray at grazing angles climbs ~50 px into the darker upper sky, not into the horizon glow.
  Feeding the reflection the composite's own sky (clouds, city glow, stars) in place of the scene's
  raw sky changed nothing measurable there or at the Haven port, so it was dropped. Whole-scene
  darkness against vanilla (about 0.25x here) is the deliberate look, not a water defect.
- With the fire positions: flicker their light, wobble the scene's uv in a column above each flame
  (only for pixels behind it), and draw procedural embers in the composite (hash per ember and per
  life cycle, rise + sway, depth-tested against the scene, a screen-rect early-out per fire).
- To find a test spot, log the glows with their position, then drop a debug dot at the projected
  fire position to check the projection before tuning anything.
- Many placed fires are story-state gated (spawner perm "subtask-complete", kill-mask): a spawner
  list from the level's actors is not proof a fire burns in your save. Look for a burning one from
  a wide shot first (far beacon/glow), then teleport toward it along the view ray.
- "Pale flame" is often the game's own sum of additive sprites (clipped to cream), not your grade:
  keeping the raw game pixels made it paler. Restore hue past the grade instead (saturate toward
  orange, luma held), masked by warm color inside a tall column above each reported fire.

## Testing light-dependent effects

- The key light the game hands over is not the sun disc in the sky texture; log its view-space
  direction before judging shafts or shadows.
- Add a test switch that **turns the sun around the up axis** (`JAK_ENHANCED_SUN_YAW`), not one
  that negates it (that puts it under the horizon and every sun effect switches off). Log the
  view-space sun for a few yaws, pick the one in front of the review camera.
- Exaggerate first (10x density, 3-5x sun) to see the structure, then tune down.
- Continue points rarely frame what you need (water from close by, a shallow beach). A test switch
  that **teleports the player** shortly after boot (`JAK_ENHANCED_TP=x,y,z,yaw` in meters) takes
  any spot from the logged camera positions; plus an off switch per feature for A/B pairs.
- Test boots log the loaded levels and a census of live actors by type name: it settles "are there
  enemies / is this bank loaded" questions in seconds instead of guessing from screenshots.
- "Dark horizontal bands on the sand, in any weather" (Jak Enhanced desert, Nov 2026): no post toggle
  (shadow map, AO, detail octaves, haze) moved them; `tune_raw_view` still had them, so bisect the
  *scene* shader: hot-edit hfrag.frag to output red (is it this mesh?), then the vertex color, then the
  texture. The vertex colors (time-of-day palette) held the bake's mountain shadows as soft blots; a
  top-down held camera (`debug.view [x,y,z,yaw,-89]`) shows world-fixed blots vs a camera ring at once.
  Fix: per frame take the palette's brightest-fifth mean as the "sunlit" reference and compress darker
  vertices toward it (keep differences under ~15% so noon is untouched). Gotchas: a hot-reloaded edit
  that drops a uniform's use logs "uniform moved ... restart" and is NOT applied (keep a `* 0.001`
  use); `debug.hour` only takes effect after leaving photo mode once (photo freezes the clock).

## Water in post

- Same bug, the user's real case (review round 2): reproduce the *user's* scene (weather, hour, gameplay
  camera, not only a held photo-mode view: photo mode pauses dt, so puddles/hour don't evolve). The lines
  were rows of puddles: a depth-based "hollow" test read depth GL_NEAREST but rebuilt the point at the
  asked uv, not the texel center, so on level ground seen from low each sample took a neighbour row's
  depth (a few mm off) and the error drifted row to row into stripes (and 1 cm = a full puddle). Paint the
  measure itself as a debug colour (dips red, bumps green): constant-amplitude stripes that don't grow
  with z are sampling, not depth precision. Fix: snap uv to `(floor(uv*size)+0.5)/size` for every
  reconstructed point. Puddles linger minutes after rain, so "also in Clear" can still be the rain code.
  Harness traps: a worktree game reads the MAIN tree's shaders unless JAK_DEV_OWN_TREE=1 is set in the
  same shell call as dev_launch; enh_composite hot reload takes ~23 s (wait for "reloaded" in the log).
  The test config (-TestCfg) boots the Performance preset, which turns water reflections off: the whole
  water composite (colors, ripples, dbg views) is skipped and A/B shows nothing; pass
  `-Env @{ JAK_ENHANCED_PRESET = '2' }` (Maximum). Spargus sea spot: travel wascityb-start, then
  tuning `debug.tp` [1722.4, 40, -420.1, 0] (Jak swims; a tp into an unloaded area just drops him).
- The sea's own renderers write no usable surface: keep its depth (copy right after the far-sea
  bucket; make the near sea write its surface, then restore the depth) and shade it in the
  composite: noise ripples faded by pixel footprint, a long swell in the normals only (calm it in
  shallow water and at distance or it shimmers), Fresnel, screen-space reflections.
- Shallow water: depth below the surface from the sea-bed depth; refract the sea-bed sample by
  the slope, but only where the bent sample is still under water, or things standing out of the
  water smear into it. Caustics = two drifting ridged-noise layers multiplied, scaled by the sun
  and faded with depth.
- Effects lying on the water (splash and ripple discs) write depth a few cm above the sea, so a
  naive "scene in front of the sea = not water" test shows the game's darker water there as a
  disc. Treat a pixel as water when the scene is just above the sea surface, and composite with
  `max(ours, game)` there so the foam still shows. Only trust a sea depth that is really behind the
  scene (a plane under the whole level, or a depth copy where something hid the sea, matches the
  scene itself: docks turned into water and lost their shadows). Check with an A/B of a dry scene.
- Pale band under a far quay (Jak Enhanced, Haven port 17h, 4-8 px at 640x360): first prove whether it is a  reflection *miss* with a hit/no-hit debug view (hits red, planar-mirror share green) before tuning. It missed in  both the Hi-Z trace and the old march, and none of near-reject 0.5 -> 25 m, +25 m hit thickness, the planar  mirror ray on Hi-Z, 400 iterations changed the hit count (count debug-colored pixels, 4 shots, A/B/A/B): drop  variants that move nothing instead of shipping them. Next suspect: the water point p itself (which depth  feeds it right at the waterline).
- Before calling dark vertical shapes on near water an artifact, check the hits view and the geometry: from a camera 2-3 m over a harbour (Jak swimming), the mirror of 20-30 m tall dark buildings 60-150 m off lands near the camera, close to a mirror about the horizon. The direction-only fallback (the screen where the reflected ray ends at infinity) is close to right there. Jak Enhanced water spots: `ctyslumc-start` (a pool, its edge in view), `ctygenb-start` (the camera faces the canal wall, no view of the bed), `desert-ashelin` (the oasis pond is out of view: needs a turn).
- Moon on the water (Jak Enhanced, Nov 2026): a reflected lobe toward the night sky's moon showed no change even at
  200x from ctyport-start 22h. Paint the gate's inputs as the water colour first (`clouds.w`, `sky_sun.w`): both were
  on, the moon just stood at ~53 deg, so its image fell below the frame. Put it low ahead with
  `JAK_ENHANCED_SKY_TEST=<sine of height>` (0.12) to see the path. Guards walking through the port swamp mean-luma A/B:
  count over several interleaved frames.
- A "no darker than X x the game's water" floor read from the scene texture can't be sized against `tune_raw_view`
  luma: the grade runs after it, so 0.7x of the raw value moved the final only ~+15% (Spargus sea 18h, within the
  swimming camera's frame noise). Compare floor variants against each other, in one run, not against raw view.
- Re-checking a user's old water report (Jak Enhanced, Nov 2026): a hard-edged band between two water
  classes shows as an edge in the depth-source view (`tune_water_dbg 7`: white = deep, far-sea copy under the
  near surface; blue = shallow over a bed; yellow = far sea only). Measure the colour of a 6-12 px band on each
  side of that edge in the final and in `tune_raw_view 1`: if the step ratio matches vanilla's (canal 12h:
  1.26 vs 1.29; slums pool edge 57/58/57 vs 54/58/57) the old artifact is gone, don't "fix" it. `ctygenb-start`
  is not deterministic: some boots drop Jak into the canal (camera 2.6 m over it, facing the wall), others leave
  him on the ledge. To see a pond or canal bed, add `JAK_ENHANCED_PLAYER_TEST=orbit` and capture a burst of ~8
  frames 1 s apart (desert-ashelin: the oasis shows in ~1 of 8).
- Moon glitter is invisible at real hours from `ctyport-start` (2h, 4h, 20h, 22h: on/off within 0.3 luma over
  3 interleaved pairs): the moon stands too high there. The Spargus-sea teleport `3:1722.4/40/-420.1` from
  `wascitya-start` (at 22 s or 40 s of the script) left Jak at the continue point twice: check the log's
  `Jak at` before reading a sea shot.
- Spargus sea that works: `4:1:12,45:2:wascityb-flut,70:3:1594.3/27/-357.8/0` (continue first, then the
  teleport, '/' for ','): Jak swims at y 7 m and the camera hangs overhead looking straight down at the sea.
  `1594.3/27/-437.8` is a rock ledge with water beside it. Chaining a third continue (`wascitya-seem` after
  `wascityb-defend`) crashes gk: "could not find free small-center bank in the level-group heap" (the game's,
  not ours); one or two continues per boot. A teleport's yaw does not set the camera's heading.
- Things the game camera can't frame (Spargus palm crowns 20-40 m up: the follow camera pitches ~7 deg down
  with a ~39 deg vertical view, teleports near them drop Jak into the sea) are shot from a held camera
  instead: Jak Enhanced's tuning `debug.photo 1` (photo mode on) + `debug.view [x,y,z,yaw,pitch]` (meters,
  degrees; yaw 0 = +z, 90 = +x) writes photo mode's camera position and rotation in the hook GOAL already
  calls every frame (`pc-enhanced-editor-cam`), so no GOAL change. The game is held still and the camera
  doesn't drift, so a frame pair 0.5 s apart differs only by what the renderer animates (wind, water):
  count changed pixels in a crown box vs a trunk box per strength (0 / 1 / 3) as proof of motion. Find
  the spots from a loader log of instance origins (here `log/tie_wind_<level>.csv`). Posting WM_KEYDOWN
  to an unfocused SDL game window does nothing (no camera tilt via keys).
- Before claiming "x3 in a sandstorm", log the weather wind itself (`[enhanced] wind now`): the desert
  sandstorm spell reached 1.96 (speed/9 + 1.4 x dust), not the clamp's 3, and Spargus' streets and Haven
  get no sandstorm at all, so a tuned x3 at calm (0.71 x 3) stood in for a sandstorm, not for its peak.
- Overhead at noon the sun's tight glint (pow 900 x 7) on smooth swell is one solid white oval a sixth of
  the screen wide: break it into glitter with two noise octaves at 2.5 and 6 cycles/m (9/m averages out to
  grey at 26 m up) and roll it off `g/(1+g)`. Toggle each water term inside one run with `tune_water_dbg`
  (1 lamps, 2 beacons, 3 no reflection but the glints still added after it, 11 reflection only).
  Do the same to every tight lobe: the moon's (pow 700 x 2) made the same solid oval there at 22h
  (`tune_water_moon_soft`). The "dark blue oval" around the glint was the game's own sea pattern
  (drifting dark patches): corner-vs-middle luma ratio 0.67 ours vs 0.60 vanilla. Measure a patch's
  ratio against vanilla in the same run before hunting its cause in your shader.
- A feature that "does nothing" in an A/B (lit night windows, luma equal on/off at Haven port 22h) may
  just have no tagged surface in view: show its tag view first (`tune_night_win 10`: no cyan panes in the
  port, many in `ctyslumc-start`, where on/off differs 59.4 vs 56.0).
- Night lamp columns on water: gate each lamp's specular by its own cube shadow map at the water point
  (`lamp_map_lit`). The SSR "ray met a wall" test misses lamps behind a canal wall when the reflected ray
  leaves the top of the screen. Before blaming a column, check `tune_raw_view 1`: the soft blue column on
  the left of the ctygenb canal at 22h is in vanilla too.
- Water brighter than the yard around it, a pale stepped band along a pool's far edge (Jak Enhanced, Haven slums 18h): the reflection reads the game's raw picture, the composite then shades every non-water pixel (sun shadow x0.67, occlusion x0.82), so the mirror image of a shaded wall was 1.7x the wall. Shade the reflected sample by the place it was read from (shadow map at the hit's position, the AO texture at its uv) and the water point's own body, glint and caustics by its shadow. Find which stage darkens the scene by saving `c` after each stage and showing it ungraded at the end (a debug value per stage, no new uniform), measured against the raw view on a wall strip.
- An additive grey puff (a vent's steam) over water stood out from the game's dark water, counted as a "light effect" and took the day gain: a burnt yellow-white patch on the shore. Over water, effects go back at gain 1.
- The "game's picture shows through where it is brighter than our water" rule is what gives a sunlit beach its pale shallows (Spargus): don't remove it to fix a canal, check a beach first (`tune_water_dbg 34`).
- Water A/B needs: clear weather (`JAK_ENHANCED_WEATHER=0`, rain came at random), a frozen clock (menu script `12:4:0`: an hour passes in ~30 s, the light drifted between shots), the user's preset (`JAK_ENHANCED_PRESET=2`: the test config's Performance preset has no water pass at all), and 4-6 averaged frames per variant (ripples move the reflection: single-frame diffs are noise). An hour change needs ~10 s to settle.
- A worktree's shaders are only used if gk gets `--proj-path <worktree>` (junction `out\jak3` and `out\enhanced` to the main tree's); `dev_launch.ps1 -Repo <wt>` still passes the main tree. A dev goalc started with `-NoMi` drives the camera and teleports through `define-extern` forms (`*enhanced-pad-rightx*`, `enhanced-teleport`) without a rebuild.
- Python edits of a CRLF shader: open with `newline=''`, or the file is rewritten with LF and later anchors with `
` stop matching.
- Hour schedules in `JAK_ENHANCED_MENU_SCRIPT` run on the game clock from its first frame, not from when the launcher returns (boot 15-40 s). Give each hour a window of at least 50 s and shoot in the middle of it, or the "18h" shot shows noon.
- `JAK_ENHANCED_MENU_SCRIPT` entries are separated by `,` (a `;` is read as part of the previous value: the log shows
  `request 4 '0;45:2:...'` and nothing else runs); commas inside a value are written `/`.
- A test game peaks at ~7-9 GB of private memory while the loader reads the scenery (2048 px textures): launched with
  7 GB of free commit it died with "bad allocation" in loader_thread (`[die] Assertion failed`). Wait for ~9 GB free,
  and stop your game (and its goalc, ~4 GB) as soon as the shots are taken: two test games plus goalc took the
  machine to 0.2 GB of commit and Python/OpenBLAS could no longer allocate. A goalc that cannot start for lack of
  commit leaves `dev_goalc` evals hanging ("nREPL never came up"): run camera forms in a job with a timeout.
- Teleports beside a Haven canal (ctygenb) are unreliable for a "from the ledge" view: Jak lands in the water or an
  ambient creature knocks him in within seconds. The canal from the ledge at 12h, 18.5h and 21.5h (walkway over
  `ctygenb` at ~142,8,-232 m) showed no hard dark shapes on the bed any more.
- A swimming camera (Spargus rock ledge) bobs too much for a per-cell A/B of a thin effect (shore foam): 80 px cells
  moved by +-5 luma between identical variants over 3 interleaved rounds. Test thin shore effects from a standing
  camera over a beach.
- Standing shore spot that works (Spargus, from `wascityb`): teleport `1620,9,-420` leaves Jak standing at y 8.0 in
  the shallows, camera still, waterline along a rock in view. Teleports to wascitya coordinates (x > 2000) from
  there fail and drop Jak back at the market continue. Per-pixel masks of animated foam don't carry across rounds
  (no correlation): compare 40 px cells or region means. Lit shore foam at noon measured +8 luma (old) vs +4..7
  (new) over none: still white; cost 3.24 vs 3.26 ms. The pale shallows there at 19.5h are vanilla's look
  (`tune_raw_view 1` equally pale; `tune_water_dbg 34` turns them dark green): not a band to fix.
- Slums pool (`ctyslumc-start`) at 12/18/21.5h and the oasis (`desert-ashelin` + orbit, 8-frame burst, 3 show the
  pond) at 17h: no shore band or dark shapes, same character as the raw view.
- The creek-edge rule (`tune_water_dbg 30`) is reached in the Spargus cove at the same `1620,9,-420` spot:
  `dbg 13` shows deep far-sea water within 30 m ringed by rock. dbg 0 vs 30 differs 17-20 luma on the edge band
  (identical-variant noise <= 12); without the rule a pale haze sits over the near edge, with it the edge is clean.
- Spargus's north side (z -305..-335 m) is sea cliffs with no beach: 14 ring probes found no wide shore-foam band.
  To show a thin effect (shore foam) at dusk you need a gently sloping beach; look for one before booking the run.
- With three test games up the machine runs out of commit and games die silently (no error in the log). The dev
  goalc then keeps its control port but loses the game (`g >` prompt, "Compilation generated code, but wasn't
  supposed to"): `dev_goalc -Stop` reports "not running" and a new one says "control port busy"; kill that
  dev_goalc.py (your own, by its command line) and check that the game is still alive before retrying.
- After an outage, an orphaned test game of your own lane (lock with your lane name, pid file in your scratchpad)
  can be reused instead of relaunched when free commit is too low to boot a new one.
- Run `scripts/enhanced/check_shaders.py` after merges: a u-umlaut in a tfrag3.frag comment (from the PBR merge)
  would have made AMD drivers refuse the level shader.

## Real normals for levels that have none

- Compute them **at load, not at extraction**: the loader already unpacks the level's vertices
  (here `TfragTree/TieTree/ShrubTree::unpack`), so no re-extraction and no file format change.
  Weld vertices by quantized position across strips, average area-weighted face normals that lie
  within ~60 degrees of the vertex's own faces. Winding isn't consistent in these meshes: compare
  with |dot| and align signs, flip toward the camera in the post pass. Keep the game's own normals
  where it has them (envmapped ties). Spare words in the vertex struct hold them (10:10:10).
- Strip vertices sit on both sides of hard edges, so some smooth normals still round a corner off
  (big lit triangles on flat walls). Fix in the fragment shader: the face normal from
  `cross(dFdx(pos), dFdy(pos))` (pos relative to the camera, for precision), keep the smooth one
  only within ~35 degrees of it.
- Write them to a **second color attachment** of the game's framebuffer (RGB10_A2, a = 1 written,
  cleared to 0 each frame), but only while the level renderers draw (`glDrawBuffers(2)` in a scope
  that checks the bound framebuffer) and only for opaque, depth-writing draws (`glColorMaski(1,
  ...)` in the shared draw-mode setup). Every shader that can run in that scope must declare
  location 1 (write 0 where there's no normal, e.g. wind or envmap passes).
- Post: one `surface_normal()` that uses the stored normal where a = 1 and the depth-rebuilt one
  elsewhere (characters, water). A split debug view (stored vs depth-rebuilt, same colors) proves
  the space conversion in one shot.
- A/B shots at night can differ because the lamps arrive a few frames late: retake before blaming
  the change.
- The normal target only gets what's drawn while it's on: characters drawn later keep the level's
  normal behind them unless their renderer writes one too. Skinned-mesh normals may be in view
  space even when the lighting code reads like world space: test both spaces against the face
  normal from derivatives (color the pixels where each agrees within ~35 degrees) - one wins
  everywhere. Write the smooth normal where it agrees with the face, else the face's.
- Once the stored normals exist, feed them to SSAO/SSGI too (same texture, same conversion).
- **Marking a material in the normal target**: RGB10_A2's alpha has only **2 bits** (0, 1/3, 2/3,
  1), so a marker like a = 0.92 reads back as 1. Encode it in the **normal's length** instead (sand:
  `n * 0.9`, detected with `length(rgb*2-1)` in 0.85-0.95) and have every other reader normalize.
  Tag the material by texture name at load (e.g. contains "sand" but not "stone/rock/wall/bag").
- **Procedural detail in post** (sand ripples, grain) faded by distance shows as a ring that follows
  the player. Fade each octave only by its **pixel footprint** (m per pixel = dist x pixel angle /
  |cos of the view to the surface|; visible while a wave spans ~3+ pixels) and add bigger octaves
  (0.24, 1.1, 3.6, 11 m) so a fading small one is never the edge.
  Better still (what the user accepted): measure the footprint **across the crests** with
  `fwidth(dot(world_xz, across))` computed outside any branch - crests running toward the camera stay
  sharp far beyond the isotropic worst case. Make each size a scaled copy of the smallest (wiggles
  too) and **renormalize** the octave weights so contrast stays constant as small ones drop out; then
  fade crests that run across the view with distance (they read as strong horizon stripes).
- **Don't gate post detail on the color** when a haze runs earlier in the same shader: the warm haze
  turned far sand orange, the hue test failed and the ripples "stopped" at a fixed distance.
- **Triplanar detail in post**: don't fade by texel size; read with `textureLod` at
  `log2(m_per_pixel * tex_size / tile_m)` (no implicit derivatives inside branches) and let the mips
  average it out; add a big tile (~40 m) so whole mountains get strata. Debug a material marker by
  painting marked pixels pure red first - it showed the marker was fine and the fade was the bug.

## Grass that reacts to the player

- Vertex shader only: the game sends the player's position each frame (one kernel call), cutout
  vegetation draws lean away within ~1.3 m and press down, scaled by tip^2 (texture v as height:
  feet stay planted), on top of the wind sway. Test it with a huge radius (25 m) from the spawn
  point and a difference image: the effect is too local to see at the real radius in one still.

## Denser vegetation without new assets

- At level load, after the loader unpacks the shrubs: group strips into plants (welded by
  position), keep the small ones made of crossed cards standing on the floor (floor = the level's
  upward triangles on a 2D grid). Copy each a few times nearby, turned and scaled, only where the
  floor continues halfway (no copies over ledges or through walls).
- Fuller patches: tufts of a nearby plant's **own upright cards** (tall and slim, so pebbles and
  litter never become brushes), only on floor textures that already carry 3+ plants and fading out
  within ~4.5 m of one - the desert stays bare. Count candidates first, then thin evenly to a
  budget; capping as you go spends it all on the first floors in the file.
- Extra draws carry a tier (moderate / lush) and the renderer skips tiers above the setting, so the
  menu switches density live. Judge it on A/B stills of the same spot.
- Climbing plants: don't lay grass cards flat on walls (they read as spiky grass). Look for the
  game's **own** wall vines first (shrub textures named `*vine*`, flat on a wall) and copy those
  onto nearby walls, turned so their facing matches the new wall and kept as high above the floor.
  A wall is many small triangles: chain the coplanar ones above and below the spot to get its real
  height, or every tall vine gets rejected. One vine per small cell, so copies don't pile up.
- To find where a loader-placed effect landed, log a few positions, then teleport *several meters
  out* facing it. Teleporting next to it puts the camera inside the bush or the wall.

## An in-game menu for the player

- Once there are many effects, give the player one ImGui window on a free key (here `\`): the
  effect switches, the time of day, quick travel. Register the key as an input command (those fire
  on the SDL event even while ImGui has focus), draw the window after the debug windows.
- The renderer thread can't call game code: the menu queues **one request** (kind + string under
  a mutex), the game polls it each frame through one kernel call and acts in its own code
  (time-of-day event, continue point, teleport).
- Free the cursor while it's open (a mouse camera keeps it in relative mode) and leave out the
  window's close button, so the key is the only way out and always restores the mouse.
- A test switch that opens it at boot and queues one request lets a scripted run check every
  path with a screenshot.

## Reading the per-pass GPU timers

- Wrap the whole post pass in one timestamp scope too and log it next to the passes: **total minus the
  sum of the passes is the untimed work**. In Jak 3 Enhanced (640x360, 60 fps) the total was ~10-12 ms
  while the timed passes summed to ~2-3 ms, with frame GPU ~15 ms: the gap, not any named pass, was
  the budget to hunt first (untimed draws, synchronous uploads/readbacks, or CPU gaps inside the scope,
  which GPU timestamps also count). Time every draw before tuning any single effect.

## What screen space can't do

Off-screen occluders, light from behind the camera, anything hidden behind the foreground. The
next real steps are geometry-side: normals computed at extraction (better dynamic lights), shadows
for the point lights, then ray tracing (compute-shader BVH, or Vulkan).

## Menu presets and saved choices

- Keep the in-game menu's choices in one JSON next to the port's own settings (OpenGOAL:
  `file_util::get_user_settings_dir(g_game_version) / "enhanced-settings.json"`). Load it in the
  renderer's constructor *before* the env test switches, so test runs stay reproducible; write it from
  the menu by comparing the dumped JSON with the last one written (no per-widget "changed" plumbing).
- Values the *game* owns (e.g. population read by GOAL at boot) must be re-sent at start through the
  same request queue the menu uses, or the saved choice shows in the menu but not in the world.
- Presets = three buttons that set the fields, not a separate mode: Classic (pass off), Medium
  (drop the passes that cost the most: volumetrics, SSGI, DOF, god rays, light shadows, refraction),
  Max (struct defaults, taken from a default-constructed `Settings`).
- Test configs (`--config-path`) get their own settings file: delete it after a load/save test.
- Writing C++ through a shell heredoc + Python: `"\0"` can reach the file as a raw NUL byte (grep then
  calls the file "binary", ImGui combo strings still compile). Write such bytes with `bytes([92, 48])`
  and scan edited sources for `\x00`.

## Footprints, ruts and other "pressed in" decals in post

- Let the game say *where* (the player's ground collision material: sand/dirt/snow) and keep the
  shader test loose (flat, not green): retro sand is often neutral white after the game's lighting, so
  a "warm color" test rejects it.
- Bright ground is over 1.0 before tonemapping: multiplying it by 0.7 still clips to white. Clamp it to
  1 inside the decal (`mix(c, min(c, 1), mask)`) before darkening.
- Debug decals by painting a flat color where each test passes (`c = vec3(sandy, level, rim)`), not by
  adding to the color (invisible on clipped white).
- Synthetic test data must land where the camera sees it: a row "straight ahead past the player"
  hides behind the player's body from a chase camera. Lay it beside the player, re-seed every few
  seconds (a seed at the first valid frame lands where the player was during loading).
- Injected key events (`keybd_event`) did not reach the OpenGOAL window in test runs: prefer a test
  switch that fakes the state over driving the player.

## Lighting the particles (smoke, dust, steam)

- Hand the post pass's strongest lights (already sorted, view space) back to world space for the
  next frame's particle draws; light the *normally blended* particles only (additive ones are
  light already), per vertex, multiplicatively (`rgb *= 1 + light`) so the particle keeps its own hue.
- Check a per-draw effect with a counter of draws by blend mode and of draws that took the path,
  before guessing at the shader: here the path was fine and the strength was 0 because an A/B run
  had saved its test switch into the settings file.
- Saved settings: take what's in effect after loading the file *and* the env switches as the
  "already saved" baseline, so a test run never writes its switches to the player's file.

## Software ray-traced reflections on an OpenGL 4.3 renderer (lesson)

- No hardware RT in OpenGL, but SSBOs are there: build a BVH per level on the loader thread (binned
  SAH, 4 triangles a leaf, depth-first so the left child is the next node; a 160k-triangle PS2 level
  takes ~0.06 s), upload each once, copy the levels in use into one buffer set with
  glCopyBufferSubData when the set changes, pass per-level bases as uniforms.
- Trace only where the screen-space reflection misses: same picture where SSR works, real geometry
  where it fails (off-screen, occluded). At 60 fps the cost didn't show.
- Shade hits like the game would: keep per triangle the texture's mean color and the vertex's
  baked time-of-day color index, and weight the 8 palettes with the frame's itimes (64 = 1), so
  night reflections are dark.
- A debug mode that paints only the traced color (misses in magenta) proves it works; mixed into
  the normal image the difference is easy to miss.
- Mean colors per triangle look flat and blocky ("non funziona bene"): users notice at once. Keep
  a small texture per material (64x64 layers of a GL_TEXTURE_2D_ARRAY, mipmapped, REPEAT) plus
  per-triangle UVs (80-byte triangles = 5 vec4), interpolate with the hit's barycentrics and pick
  the mip from the hit distance. Combine the per-level arrays with glCopyImageSubData.
- Never switch traced/untraced reflections at a hard distance on water: it draws a horizon line.
  Fade the traced contribution over a band (150-200 m).
- Far water's SSR found nothing (Jak Enhanced, Haven harbour 120-200 m off): from a low camera the
  view grazes the water by 2-5 deg, so a ripple normal tilted ~1 deg toward the eye sends the reflected
  ray down into the sea. Past ~25-50 m march the calm plane's mirror ray (`reflect(v, up)`) instead and
  wobble the hit's uv by the ripple slope (a screen-space planar mirror); loosen the "occluder in front"
  reject there too (a quay rises only 2-5 m behind the water's edge, inside a 3%-of-depth margin).
  Debug first with a hit/distance/fresnel false-color view: it showed the harbour lay at 150-200 m,
  past the march's 80 m cutoff, before any tuning. Cost at 640x360 within noise (32 growing steps).
- Metal/glass SSR artifacts (Jak Enhanced, Nov 2026): two cheap fixes, no new uniforms. (1) Reject a screen hit whose g-buffer normal points along the ray (dot > 0.15): the ray met a surface's back, the pixel shows its front. (2) The 'screen where the ray vanishes' fallback samples whatever covers that pixel (Jak, a near wall); trust it only where the depth there is sky or 40-150 m off, and scale the reflection's weight by mix(0.3, 1, trust) so the surface's own color shows. A trust-as-grey debug view finds the bad pixels at once. Cost within noise. A fresh dev goalc -Eval for camera moves can hang minutes; pick a start point with the target in view instead (or retry: the first -NoMi eval may return "EVAL ERROR prompt=g", the second works in ~0.1 s). Proving the fix: full-frame A/B diffs drown in animation noise. Average 4 frames per variant, shoot new / old / new again (new-vs-new = the noise floor), and crop where the trust view is black next to a character: the leak is a small colored copy (Jak's red scarf on the metal rail below him), invisible at full frame. Apply the same back-face reject to the water SSR (Hi-Z and its march), and check RT mode separately (trust = 1 there, diff within noise).
- Ray-traced AO falls out of the same BVH: 6 cosine-weighted 3 m rays per pixel in the SSAO pass
  (nearest-hit traversal, linear distance weight). Take min(traced, SSAO): characters aren't in
  the BVH and keep their screen-space contact shadows. In open squares it barely shows; check in
  a debug view that outputs the traced term alone (window recesses darken) before tuning.
- Call the BVH update once per frame before the first pass that uses it (here SSAO), not inside
  the composite.

## Area looks, weather, soft shadows and cutscene DoF in post (lesson)

- **Tell the renderer where the player is.** One kernel call per frame from the game's time-of-day
  update (level name of the level the player is "inside", the hour as a float, whether a cutscene
  runs) unlocks a lot: a color grade per area and per day/night, weather by area, cutscene-only
  effects. Ease every target (grade ~1.5 s, weather ~4 s) so level changes and nightfall don't snap.
  Gate sky/weather effects on "is there a 3D scene this frame", or they paint over loading screens.
- **Grade per area** as lift (added in the shadows: `c*gain + lift*(1-c)`), gain, saturation,
  contrast and warmth on top of the global settings; a small table of day/night looks per area is
  enough. Classify areas by level-name prefix.
- **Rain that sells it at night** is mostly the wet ground, not the streaks: darken level ground,
  reflect the screen with the existing SSR march (windows and signs on the street), more in puddles
  from a world-space noise and at grazing angles, plus the dynamic lights' Blinn glints on wet
  surfaces. Streaks: a few layers on a grid of the view ray's world azimuth/elevation (they turn with
  the camera), each layer hidden behind nearer depth; derive line width from `fwidth` computed in
  uniform control flow, before any per-layer `continue`. Raindrop rings: keep them sparse (skip
  cells per cycle by hash) or they read as bubbles.
- **Soft shadows (PCSS) with a hardware-compare shadow map**: bind the same depth texture to a
  second unit through a *sampler object* with `GL_TEXTURE_COMPARE_MODE = GL_NONE` for the blocker
  search; unbind the sampler after the draw. Penumbra = blocker gap x ~0.02; grow the bias with the
  filter radius; rotate the Vogel disk per pixel and frame and let TAA average it.
- **Cutscene autofocus without a stall**: `glReadPixels` a few depth texels around the screen center
  into two alternating pixel-pack buffers, map last frame's, ease the focus in log space. Gather DoF
  with per-sample CoC: a sample counts where its blur reaches the pixel; a farther sample only up to
  the pixel's own CoC (no sharp-subject bleed).
- **Clouds without a volume march**: one noise sheet at a fixed altitude along the view ray
  (flattened toward the horizon), lit by sampling the sheet again offset toward the sun.
- **Window capture in test runs**: `PrintWindow` gets a 0x0 client rect when the game window is
  minimized; restore it with `ShowWindow(h, SW_SHOWNOACTIVATE)` first.
- **Weather must live in the world, not on the screen**: any noise indexed by screen angle reads as
  "blotches stuck to the lens". Dust and fog: march a few jittered steps (quadratic spacing, more
  near) through 3D noise at *world* points, stretched along the wind and offset by an accumulated
  drift (wrap it rarely; rotating a wrapped drift breaks periodicity). Use an integer hash for 3D
  noise far from the origin (`sin` hashes band at kilometer coordinates).
- **Start from the game's own effect**: if the original has a storm (e.g. a dust-storm process with
  intensity and wind globals), have it call a kernel function each frame to hand those to the
  renderer, and time the values out when the process stops sending. The post effect then follows
  the game's own triggers and matches its particles' wind.
- **Adding kernel functions can break boot (OpenGOAL jak3)**: one more `make_func_symbol_func`
  made gk crash a few seconds into gameplay (access violation in GOAL code, no useful stack), with
  the game's GOAL code untouched. Bisect C++ and GOAL separately (revert GOAL to HEAD first: if it
  still crashes, it's the kernel). Instead of a new symbol, widen an existing call's buffer (a
  `(new 'static 'inline-array vector 2)` passed to the same function) and pass values in and out
  through the extra slots; guard the extra slots by game version when the C function is shared.
- **Analog L2 on PC**: the game only sees L2 as a button; read the SDL trigger axis
  (`SDL_GAMEPAD_AXIS_LEFT_TRIGGER`, 0..32767, small deadzone) in the controller code and hand it to
  the game through a kernel call, falling back to the digital button (keyboard).
- **Showcase weather states**: a "changing" cycle (clouds build, rain, thunderstorm with bolts and
  flashes, sun back on wet ground with shafts, steam and a rainbow at 42/51 degrees from the
  antisolar point, slow drying) shows off wet reflections, halos and shafts far better than a
  static toggle. Keep ground wetness separate from rain (soak fast, dry over ~90 s).
- **Storms read through the sky, not just bolts**: add sheet lightning (the whole cloud layer
  flickering from inside, 2-3 pulses within ~0.4 s, every 2-6 s) on top of the bolts, and let the
  puddles spread with storm strength. A timed weather script from level entry (`<s>:<mode>,...`)
  makes videos repeatable.
- **Social cuts of gameplay** (vertical 9:16 from a 16:10 capture): crop around the player below any
  capture strip, paint out debug markers (`delogo`), skip stretches where the game's own subtitles
  would be cut by the crop. Small captions low on screen (~79% height) with soft shadows read
  better than big titles. Encode per platform: YouTube Shorts upscaled to 1440x2560 (much higher
  bitrate tier), TikTok 1080x1920 60 fps, Instagram 1080x1920 **30 fps** (~25 Mbps, H.264 High,
  BT.709, AAC 320k, faststart); on the IG phone app turn on "Upload at highest quality". Rain and
  particles are the encoder's worst case, so a light unsharp after the Lanczos scale helps.

## One post renderer for several games of the same engine family (lesson)

When one runtime runs several games (OpenGOAL: Jak 1, 2, 3), keep the effects in one shared
renderer and give each game only three thin layers:

- **A hook in the game's bucket dispatch**: post on the finished 3D scene right before the first
  sprite/HUD bucket, ocean depth captures around that game's ocean buckets. Find the HUD bucket per
  game; the enum names differ.
- **Bridges in the game's own scripts** for what only the game knows (sun direction, level, hour,
  cutscene, player position, who pushes the grass, menu requests, test boot point). Shared kernel
  functions, one call site per game. Older engines lack things (Jak 1 has no light spheres): send
  zero rather than skipping the bridge.
- **Data, not code, for everything tunable**: zones by level-name prefix per game, day/night grade
  per zone, weather per zone (fixed values, a periodic "harder" window, spells of fair/wet weather
  picked by a hashed roll per spell, morning mist), per-game scale for bounced light and lamps. One
  commented JSON, polled once a second and reloaded on save: tune while playing. Level names
  collide across games (Jak 1 and Jak 2 both have "sunken"): one prefix list per game.
- A **checker script** that greps each game for the hooks and bridges, validates the data and
  lists the levels in no zone makes porting the next feature a checklist.

Per-game tuning matters: the same GI is too bright on a game whose levels are lit brighter, and an
already saturated game (Jak 1) burns under a "sunny" grade meant for a duller one; scale it to ~0.3.

Snow in post: the rain's world-cell columns walked along the view ray (2D DDA), but round flakes
(miss distance and vertical offset as one 2D distance), ~1 m/s fall, the whole column swaying, the
wind shearing space a little. Hot air over lava: offset the sampling uv with a rising sine pattern,
stronger where the pixels a little below are lava-colored (red minus blue, bright red).

## Dark nights, light and reflections in post (lesson)

- **Dark nights**: the game's night is a uniformly dim, blue-tinted day. Darken by a zone factor
  (desert darkest, cities least) but *keep the brightest pixels* (`smoothstep(0.4, 0.85, luma)`):
  those are windows, fires, signs. Then the dynamic lights re-light the darkened image using the
  pre-darkening color as albedo (warm-corrected: the game tints night albedo blue). Add a little
  eye adaptation from a 5x4 grid of scene samples, and spare a few meters around the player.
- **Everything that reads the scene texture must be darkened too**: reflections (SSR, ray-traced,
  screen-edge env) sample the undarkened scene and glow in the dark; water's own body color isn't
  part of the scene pass either. One `night_dim(color)` applied where reflections are returned
  fixes all of them at once. Fog, mist, rain haze, GI: scale them down at night as well.
- **Light spill** from emissive pixels: the bloom texture is already "the bright pixels spread
  wide"; at night add `albedo * min(bloom, 0.5) * k` to surfaces that aren't bright themselves.
  Cap it hard: in a zone lit by one color (a red factory) the bloom is everywhere and floods it.
- **Many lamps add up without end**: soft-saturate the summed light (`added /= 1 + 0.35*max`)
  and let an over-1 colored result bleach toward white (`mix(c, vec3(max), (max-1)*0.35)`)
  before the highlight roll-off; per-channel clipping alone leaves flat pure-red walls.
- **Lamp images on water**: a Blinn highlight per light with the water's wave normal (`pow(nh,
  500)`), *not* limited by the light's radius (you see a lamp's reflection far beyond its light),
  makes the shimmering column of a harbor at night. Headlights: only from in front of the beam.
- **Cloud shadows**: march from the ground point toward the sun to 2-3 heights in the same 3D
  cloud field the sky draws (2 noise octaves is enough); patches drift with the clouds for free.
  Fade when the sky is fully overcast (all shade then).
- **Lights placed by hand**: a JSON list per game (world position in meters, radius, color,
  flicker, night-only) merged into the light candidates, plus a menu button "add a light where
  the player stands" that writes the file. A light with no visible source looks fake: place them
  at real lamps/windows, don't sprinkle them blind. Log the player's world position in the
  periodic stats line so you can place them from test runs.
- **Testing a screen-anchored effect (lens flare)**: force its anchor and multiply the output x20
  with a magenta tint in a throwaway shader edit to see that it draws and where; then hunt the
  real-world multipliers (a sun-height factor near 0 hid it). Remove the hack with a marker grep.
- Before blaming your post pass for an artifact, take the same shot with the post pass off: a
  checkerboard over a Haven district at night was the game's own.
- Patch scripts: normalize CRLF (`git stash pop` can bring a file back with CRLF and an exact-match
  assert fails); and never put a `//` comment between `if (...)` and its `{` in a sed edit.
- **Keeping the game's light over a replaced sky: weigh by the neighbourhood, not the pixel** (Jak 3
  Enhanced, Nov 2026): keeping `dc = game - game_sky` scaled by `smoothstep(lo, hi, dc)` per pixel squares
  a soft additive beam away (dc * w(dc)): the searchlights became flat hard-edged slabs cut off midway.
  Take the weight from the brightest kept light on rings sized as a **share of the screen height**
  (1.2% and 3.5%, not a fixed 10 px: a close beam is 100+ px wide at 2560x1600, and a fixed reach drew
  a faint box at its edge) and add `dc` as drawn; isolated faint light (rain streaks, card seams) still
  fails the test. Dim the stars only by the pixel's own light, not the whole reach (dark band).
  Check "also on main?" by flipping the switch back to the old rule in the same run (`-1` = old).
- **"Sky" includes the game's far cloud cards**: a rule gated on `z == 0` misses light drawn over a
  card that the sky pass treats as sky (z > 2.8 km): the beams were cut clean at every card edge,
  slabs floating mid-air. Find it with a linear debug view written at the very end of the shader
  (R = card pixel, G = luma(game - sky copy), B = what was kept): green without blue = dropped light.
  Judge such fixes close up at the user's framing (a free camera: OpenGOAL `*external-cam-mode*`
  'pad-0 + setting `*math-camera*` trans from the REPL), not from far shots where beams are 8 px wide.

## Puddles, embers, beam dust and presets (lesson)

- **Puddles that outlast the rain**: keep a separate `puddle_level` that rises fast (~20 s) and
  falls slowly (~220 s), apart from the surface wetness; shrink the puddle mask's threshold with it
  so puddles dry from the edges in, and only on flat ground (normal.y gate), with a darker damp rim.
- **Rain bounces** reuse the footstep splash slots: tiny strength-0 splashes spawned a few meters
  around the player at a rate tied to the rain, short life; the shader treats strength < 0.5 as
  "rain drop" (three 1 cm droplets) instead of a step splash.
- **Fires from the game's own particle spawners**: the glow-sprite detection misses fires whose
  sprites are dim; hook the part-spawner's update to report FIRE-kind spawners within ~40 m and
  merge them (one entry per 2 m) into the fire list that gets embers and heat haze. Some embers
  as rare white-hot "pops" (fast, only some cycles) make a fire feel alive.
- **Dust motes in headlight cones**: a world-space grid (one mote per 0.3 m) tested against each
  cone, with a per-cell hash that *skips* most cells; without the skip the motes line up in visible
  vertical columns. Size from distance (`max(1 cm, depth*pixel*1.2)`), stronger in sandstorm/rain.
- **Hand-placed fill lights need a `bulb` flag**: a light in a dark alley has no lamp model, and
  drawing its beacon dot shows a light floating in mid-air. Pure-hue colors read as tinted
  (a purple-ish industrial light): use warm whites.
- **A Performance preset**: start from Medium and turn off what costs GPU (shadow map, SSAO, sun
  shadows, water reflections, far view, light spill, lit smoke, cloud shadows, relief, extra
  vegetation). Renderer timers on the CPU barely move; measure on the GPU or by fps.
- **Pad access to a debug/settings menu**: a two-button combo (Select+R3) read with the pad's own
  button state; while the menu is open zero the game's axes and swallow button-downs, and turn
  ImGui gamepad navigation on only then.

## A start menu over a booting game, and testing it by keys (lesson)

- **Start menu without a second program**: draw it as a fullscreen ImGui page over the game that is
  already booting (darkened), and pick another game by the runtime's in-process switch. The game's
  own title/intro keeps running behind; the menu only has to own the pad (same flag as the
  settings menu) and the keyboard (skip the game's keyboard poll and the global shortcuts while it
  is up). Show it once per process, so a later switch goes straight into the game.
- **Launcher remembers**: the game writes "last game played" next to its settings; the launcher
  boots that one, so the most common choice (same game again) costs no restart.
- **Path helpers**: check what a "config dir" helper already appends (OpenGOAL's
  `get_user_config_dir()` already ends in `OpenGOAL`, adding it again made `OpenGOAL\OpenGOAL`);
  deriving from the settings dir (`parent.parent`) also respects a `--config-path` override.
- **Driving it from a script**: `WScript.Shell.AppActivate(pid)` + `SendKeys` works for Enter and
  letters, but `{LEFT}`/`{RIGHT}` arrive without the extended-key flag, which SDL reads as the
  keypad (KP_4/KP_6): bind A/D as well (useful anyway) and test with those.

## Holding the boot behind a menu, and HD art for streamed windows (lesson)

- **Holding the boot** (wait before the game's main until the menu closes): the IOP/overlord and the
  debugger link are already waiting for the EE. To leave without booting, release them first
  (send the overlord its stop status, kill the IOP library, disable DECI2) or shutdown hangs.
  While held, the window shows nothing: bind the default framebuffer, clear it and draw the menu
  yourself every frame; switch a windowed start to borderless on the first menu frame.
- **HD replacement of a texture the game streams in windows** (e.g. a pause map uploaded 256x416 at
  a time from a bigger image): have the game script tell the runtime which image is up (one kernel
  call with its index and address), recognise the window upload by destination and size, derive
  strip/row from the upload address minus the image's pixel start, crop the same window from the
  HD picture and register a texel scale so the game's UVs (in its own texels) still land right.
  Forget the scale when the normal path reuses that GL texture.

## Scripted cameras, screen-space light shadows, normal targets (lesson)

- **A scripted shot inside gameplay** (e.g. a nap on a bed): OpenGOAL's external camera has a
  `'locked` mode: set `*math-camera*` trans, a look-at matrix in `*save-camera-inv-rot*`
  (`forward-up->inv-matrix`), `*external-cam-mode*` = `'locked`; reset it to `#f` in the state's
  `:exit` so any way out of the state gives the camera back.
- **Shadows for a spot light far from the surface** (headlights): reuse the point lights' screen-space
  march but cap the reach (~12 m) and stop a few meters short of the lamp: the vehicle carrying it is
  in the depth buffer and would shadow everything.
- **Before adding normals to a renderer**, check what reads them: the composite already used an
  analytic normal for the sea and skipped the G-buffer there, so the visible gain was small. A
  surface drawn with depth test ALWAYS under the level (the far sea) must not write the normal target:
  later draws that write none (generic) would inherit it.
- Heredoc Python writing C++: `"\n"` inside the heredoc becomes a real newline in the C++ string;
  fix string escapes with the Edit tool.

## Profiling and auto quality on a vsynced renderer (lesson)

- **Per-pass GPU cost**: wrap each pass in `glFinish(); child node; pass; glFinish();` behind an env
  switch, and force the renderer's per-bucket sync; dump the profiler tree every few seconds. A pass
  with no finish after it leaks its cost into the next bucket's time (the "HUD" bucket looked like 11 ms).
- Toggling one setting at a time from a copied settings file (one game run per variant) showed no single
  feature dominating the big composite shader; the wins were whole passes (volume + GI ~1.7 ms).
- **GPU timestamps across a whole frame lie under vsync**: with spare time the GPU waits for the screen
  inside the frame, so frame start->end reads ~16.5 ms at 60 fps whatever the load. Only trust it while
  the frame rate is actually below target; measure the post pass alone (no waits inside) for headroom.
- **"The post costs 10 ms" can be the frame limiter's sleep** (Jak Enhanced): the frame's last commands
  sat unflushed in the driver while the CPU slept to 60 fps, so the GPU idled, then drew the tail after
  the sleep, and every timestamp up to there counted it (post 9.6 ms, real 2.3). `glFlush()` right before
  the limiter sleeps fixes timers and latency at no fps cost. To tell GPU-bound from CPU-bound, compare a
  `glQueryCounter(GL_TIMESTAMP)` with `glGetInteger64v(GL_TIMESTAMP)` read as the CPU queues it: the GPU
  running >4 ms behind = GPU-bound, <2 ms = it waits for the CPU (gate auto quality on that, not on
  timestamp spans the driver's downclock inflates). Test it with switches that redraw a fullscreen pass n
  times (GPU-bound) or busy-wait the render thread (CPU-bound); keep the test above the "loading" floor.
- **An RGBA16F frame "costs +5 ms CPU" = a PBO readback in the wrong format** (Jak Enhanced HDR scene):
  `glReadPixels(..., GL_RGBA, GL_UNSIGNED_BYTE)` into a pixel buffer from a half-float FBO makes the
  driver convert on the CPU, so each read waits for the GPU (48 one-pixel exposure reads = 4.9 ms). Read in
  the attachment's own type (`GL_HALF_FLOAT`; query `GL_FRAMEBUFFER_ATTACHMENT_COMPONENT_TYPE`) and
  convert halves yourself. When a format switch looks expensive, profile CPU per pass before blaming
  bandwidth. A second game instance on the same GPU makes GPU ms swing 6-14 ms: alternate A/B 3x.
- **Screen blend (`GL_ONE_MINUS_DST_COLOR`) breaks in a float frame**: past 1 the factor goes negative
  and subtracts light. The 8-bit trick that tamed big additive glow pools can't follow into RGBA16F, where
  the plain sum no longer clips and spreads as a wide saturated wash. Scale only the big quads with a
  constant factor (`glBlendColor` + `GL_CONSTANT_COLOR`, 0.7 in Jak 3's arena) and let the final
  shoulder roll the core to white; small lamp/thruster glows keep the full sum.
- **PS2-emulating shaders need a per-fragment clamp in a float frame**: they do `color *= 2` and rely on
  the RGBA8 target clamping each fragment (GL clamps source colour AND blend factors for fixed-point
  buffers). In RGBA16F a 2.0 alpha turns `SRC_ALPHA/ONE_MINUS_SRC_ALPHA` into add-and-subtract, HUD textures
  (minimap) go over-bright, orange flames go white. Fix once at shader load: rename `main`, append a
  wrapper that clamps the `out vec4` to 0..1; skip shaders that copy the frame (distortion, depth cue).
  Only additive sums of several fragments then pass 1, which is the point of HDR. Identical in RGBA8.
- **Auto quality** that works: step down only after ~3 s continuously under ~58 fps but above ~40
  (loading hitches are CPU and inflate GPU clocks); remember what each step saved in post-pass time;
  step back up when other + post + saved fits in ~15.3 ms, or after a minute at 60 fps as a retry.
- Measure at the same hour of the game: day vs night changed the same spot from 60 to 50 fps.
- **Even the post pass alone reads flat under vsync**: at 60 fps the driver lowers the GPU clock to just
  meet the frame, so a 1.3 ms cheaper composite still showed "post 13 ms". Compare passes only in the
  glFinish profile mode (it drops the frame rate, so the clock is at full speed).
- A switch that zeroes named uniforms of the big shader just before its draw (type from
  `glGetActiveUniform`) measures each feature without new settings; but the auto quality moves between
  runs and changes which passes run, so pin the level or read the deltas as +-0.5 ms noise.
- Cheap wins in a big hand-written composite: a `sin`-based `hash2` inside gradient noise called ~20
  times a pixel -> an arithmetic hash (Dave Hoskins') saved 1.3 ms of 8.5 with no visible change;
  the occlusion + contact shadows at half resolution (depth-aware blur at half too, normals still from
  full-res depth) went 1.65 -> 0.95 ms, no halos; auto-quality levels past "passes off" that lower the
  game's internal resolution (85%, 72%) stretched by the final blit.
- **A pass that reuses an uber-shader behind a uniform branch pays the whole shader's registers** (Jak 3
  Enhanced clouds: `if (cloud_pass == 1) { color = cloud_march(); return; }` at the top of a 4000-line
  composite). Compile the same file a second time with `#define ONLY_X` inserted after `#version` (main
  calls only that function; the rest moves into an uncalled function and is stripped), and copy the
  values of its few active uniforms from the big program each frame (`glGetActiveUniform` list built once
  per program pair, `glGetUniform*v` -> `glUniform*`; 30 uniforms, no visible CPU cost). Same picture,
  0.75 -> 0.51 ms at 2560x1600. At that resolution the composite itself is 11-16 ms, and zeroing each
  feature's uniforms in turn finds only ~2 ms (lights 1.4, rock detail 0.4, water 0.35).
- **Find where an uber-shader's time goes by early exits, hot-reloaded in one run**: a script inserts
  `#if PROF_EXIT == k  color = vec4(c, 1); return;  #endif` before every top-level statement of main
  ~25 lines apart, then sets `#define PROF_EXIT k` per variant (hot reload, ~10 s each, pass timer read
  from the log); the curve of cumulative ms shows the hot stretches. Learned on the 13 ms Jak 3 composite:
  (1) compiling out *dead* code (night sky, a never-taken fallback march) saved ~0.1 ms, and skipping
  single executed pieces (PCSS taps, contact march, a 14-tap sky test) only 0.1-0.4 ms each: the cost
  is spread over everything that runs (a thousand cuts at low occupancy), not in a few lines;
  (2) the win was a **loop of dependent reads over a low-frequency term** (rays toward the sun: 10 x
  depth + cloud texel per pixel), moved to its own slim program at quarter size (`#define ONLY_RAYS`,
  R16F, bilinear read back): composite 13.3 -> 12.35 ms for a 0.2 ms pass, same picture. Look for that
  shape first; (3) NVIDIA `#pragma optionNV(unroll none)` +1.5 ms, `optionNV(inline none)` +10 ms,
  `unroll all` / `fastmath on` no gain: keep the driver's defaults; (4) NVIDIA's `glGetProgramBinary`
  no longer carries the assembly or register count, only its size.
- **A big branch that runs on few pixels can still halve every pixel's speed: split the program by
  region, not by feature.** Jak 3 Enhanced, Spargus at dusk (2560x1600): composite 30 ms at full rate,
  and zeroing each feature found nothing big (2.7 ms at most). Compiling out the ~700-line water-surface
  block (`#ifdef ENH_NO_WATER`) made it 15 ms, with water off-screen. Fix: two programs over the same
  quad, the dry variant `discard`s pixels where the water mask is set, the full one (a uniform mode
  already in the shader, no new uniform) `discard`s the others and is skipped when no water is on.
  Uniforms copied as above (remember cube-array shadow samplers in the copy's type list, or the copy
  leaves them on unit 0: GL "undefined behavior" warning spam). Unlike (1) above, here the cut code was
  live and large; try compiling out each *big* branch once with a `#define` before trusting the
  feature-zeroing table. On VRS, also reproject last frame's per-tile flags with the camera's move
  instead of dilating 3x3: shaded share 59 -> 53 %.
- **VRS (NV shading-rate image) makes per-pixel noise band**: a coarse fragment's gl_FragCoord is the centre
  of the 2 or 4 pixels it shades (a whole number), so interleaved gradient noise read there steps 0.11 instead
  of 0.55 between neighbours: dither and every jittered tap turned into slow wavy bands on smooth dark rock at
  night, which kept VRS off for weeks. Key the noise to the coarse cell (`fc` where `fract(fc) > 0.25`, else
  `fc * 0.5`) and the bands go; then VRS on by default took Jak 3 Haven 22h at 2560x1600 from composite 13 to
  5 ms (40 -> 60 fps). Edge/texture thresholds 0.15 / 0.03 instead of 0.1 / 0.02 saved another 1.8 ms in the
  Jak 2 forest with no visible change at 1:1. Judge VRS looks at 1:1 (`JAK_ENHANCED_TEST_RES` = window size),
  not at 2560 shrunk into a small window, which hides 2x2 blocks.
- An early `discard` in the water program where no 2x2 quad has sea (dFdxFine of a has-sea flag) gained
  nothing at the harbour (3.3 vs 3.4 ms, noise): the water fills the frame there; measure before keeping it.
- Before GPU culling / Hi-Z for a PS2-era scene, measure: all the geometry buckets together were ~4 ms
  against 8 ms of post; the work belongs in the post pass.
- Rock detail over a game's cliffs, as AAA terrain does: each tiling size only within its own distance
  band (1.6 m tile to ~45 m, 7 m tile to ~160 m), past that only a soft macro light/dark noise; a huge
  tile (30 m) printed a repeated pattern on far faces that fought their own texture.
- Mountain shadows in a sunlit haze from the screen: in the god-rays pass (half res) march ~24 taps
  toward the sun's screen point (away from the anti-sun point when it's behind), count far surfaces
  closer than the pixel; exclude near things (no shafts from the player) and anything kilometers away
  (the game's sky clouds write depth); output in the shafts texture's alpha, blur 5 taps when reading.
- **Plan perf work from the profile mode, not from the vsynced log**: "post 12.9 ms of 15 ms GPU"
  under vsync was the downclocked GPU; in the glFinish profile the whole post was 2.4-3.0 ms and the
  4000-line composite 0.6-0.9 ms. Screen-tile culling of its 32-light loop (Jak 3, CPU-binned masks
  in a `uvec4[144]` uniform, `findLSB` loop) measured 0.00 ms gained: at that count the loop is no
  bottleneck. Toggle such a switch from the tuning file and split the profile lines by switch time.
- Reusing a flag slot for a new light class (alpha 2 = "flash" in a list where branches test
  `a < 0.5`) silently moves the new lights into the *other* branch (wrap lighting, no shadow), and the
  feature's "off" no longer equals the old code: the A/B baseline lied (floor 59 vs 36). Make every
  existing test treat the new value as before, then check off == old.
- A flash (explosion) under a lamp list's soft ceiling (`added /= 1 + k*max(added)`) can't light a
  torch-lit room more than a torch: give it its own accumulator, on top of the lamp term, with a much
  higher roll-off.
- Golden-hour "black slope" in the desert was not the sun shadow (shadows off changed nothing): stage
  views showed four multiplies stacking on one material class (rocky ground's low-light x0.5, relight,
  stop-down, dark-part deepening): x0.3 of the game's color. A floor relative to the game's own color
  (`max(c, raw * 0.75)` by the hour, by tags) fixes it without touching sunlit ground.

## TAA goes after every depth-based post effect (measured)

- If TAA resolves the raw scene and a later composite builds AO, shadows, lights or procedural
  ground detail from the *jittered* depth buffer, those edges move a fraction of a pixel every frame
  and nothing averages them: thin things (grass blades, pebbles) flicker, and turning TAA off "fixes"
  it. Resolve TAA on the finished composite instead (blit the composite out, resolve, blit back).
- Measure flicker objectively: camera and character still, burst of 8 window captures, mean
  per-pixel |frame[i+1]-frame[i]| over the ground (mask the character and HUD). Cycle the variants
  inside one run (env switch that changes mode every 6 s and logs it; capture right after each
  switch). Jak 3 desert: early 1.40 / late 0.30 / off 2.11; pixels changing >8 levels 2.1% -> 0.16%.
- Half-res AO read with plain bilinear also bleeds across depth edges: upsample it with the four
  texels weighted by depth similarity to the full-res pixel.

## Bright desert ground: exposure, not a highlight squeeze

- Compressing everything above the mid tones (a strong "shoulder") kills the ground's own variation:
  the sand reads flat and still looks overexposed. Darken the sunlit ground with a multiply that
  depends on sun height (keeps relative contrast), keep the shoulder only for near-whites.
- A per-zone grade with gain > 1 and high contrast is the usual culprit for burned-out noon; hue-based
  recolors (olive -> sand) must cap saturation at a sand's (~0.3), or the yellower patches turn
  orange in blotches and bands; pale near-white slopes need their own branch (no hue to key on).
- Characters in a cast shadow: the game lights them fully with its own lights (no shadows), and a
  composite that only looks the shadow map up on faces toward the sun leaves the rest lit, so at golden
  hour Jak glowed inside a wall's shadow. Look the map up ~70 cm toward the sun from every character
  pixel (past the body's thickness) and take ~0.85 of that shadow off. One lookup, no measurable cost.
- That lookup point (70 cm toward the sun) sits inside the body for legs and hips at a high sun: the
  character shades itself. Better: test the map at the pixel with a bias of ~1.6 m along the light
  (`s.z - gap_m / depth_span_m`): only casters that far count, so the own body, a shoulder pet and
  the screen-space contact march stop counting. And never give characters the land's shade tint: a
  lilac shade (takes much more red than blue) turned yellow hair and an orange sidekick olive green.
  A neutral tint at noon, toward brown at dusk (darkened yellow under a cool tint also reads olive);
  less shade under a high sun (bounce from the bright ground), deeper as the sun gets low.
- Check the shadow debug view before "fixing" a character shadow: here a "Jak in open sun" was really
  inside a 12 m rock's shadow (gap view: red/green/blue = 2/20/200 m to the caster); only the colour
  of the shade was wrong.
- Game glows and torch spawners turned into dynamic lights must fade out in full daylight, or they lay
  bright colored pools with hard shadows on sunlit ground.
- Far cloud "cards" (sky geometry kilometers out) need the same sky treatment at night/dusk as by day,
  or their sharp painted silhouettes drift across the dim sky.

## Matching a reference picture fast

- Don't restart the game per attempt: hot-reload the post shaders (poll the files' mtime once a second,
  compile, swap the program only if it compiled; uniform locations looked up per frame) and keep the
  tuning values in a hot-reloaded JSON. One boot, then ~10 s per attempt.
- Sweep a value inside the same run (rewrite the JSON key, wait for the easing, capture; restore at
  the end) and judge all variants on one sheet.
- Score each zone as the Lab delta E of its mean color against the reference AND against the last
  accepted shot, flagging zones that got worse: stops fixing one zone while silently breaking another.
- Check the framing automatically, on edge maps rather than luma (a lighting change drops luma
  correlation like a moved camera does).
- Before relighting to darken a region, ask whether it is dark in the reference because of the
  material (a rock texture) or the light. Lowering the sun to shade a "slope" darkened the flat plain
  that the reference keeps bright: a content problem cannot be fixed with light.
- Hold everything that moves still for scored shots (a test switch pinning the cloud time): drifting
  cloud shadows swung a zone's delta E by 10+ between identical shaders and hid real changes.
- After tuning one hour (golden), shoot another (noon) in the same run: effects keyed to a material tag
  but not to the hour (darkening a rocky ground) regress the rest of the day silently.
- A tiling detail picture laid over a flat ground shows its tile as a grid. Use it small and rotated
  (two sizes, turned differently), keep its dark crack lines faint (asymmetric gain) and carry the
  larger variation with noise; a relief from its finite-difference gradient lit by the sun reads as 3D.
- Tags packed in the normal's length get blended at alpha-blended edges: lengths between two tags are a
  mix, so fade the effect over the gap instead of thresholding (hard-edged patches otherwise).
- When the reference is backlit and the game's sun is not, light far objects by the sun's glow bearing
  (a low sun where the sky glows) instead of the scene's sun: faces toward the camera fall into shade.
- A relief from a tiling crack picture's gradient still crosses into a hatching up close: take the height
  from smooth noise lumps (half a meter and more) and keep the picture as a faint crust on them.
- Impostors (flat quads of a model's pictures) miss the shade the model's blades or stones cast on each
  other: the detailed copies read dark, their far pictures bright puffs. Darken the picture toward its
  foot. Check which batch flag a fix keys on (a "foliage" flag that was never set made it a no-op).
- A hard-edged "phantom" shadow: bisect its casters before fixing the receiver, with a test switch
  that skips a level, then a tree, then a draw range (one build, then restarts only). Here the culprit
  was a real building behind the camera. Things that should never cast: alpha-blended draws (veils,
  decals), water, envmap second draws. Not alpha-tested ones: in Jak 3 every draw has the test on, so
  dropping them dropped every static shadow (and only looked like a fix).
- When the reference lights its mountains from a side the game's sun isn't on, sweep a rotation of
  the bearing used to light them (here +57 degrees won); don't move the warm backlit glow with it, that
  put the glow on the mountains in view.
- An exposure cut for a bright ground (the high sun) applied evenly blackens the dark things (rocks):
  scale it by brightness, and keep it out of hours tuned separately (the low sun).
- A single scored shot can mislead about distance gates: a "far" fade already at 1 for a big far
  rock makes threshold sweeps change nothing. Paint the tags/gates in debug colors before tuning.

## Depthless sprites in post: flames, glows (lesson)

- A transparent sprite (a torch's flame) writes no depth or normals: every post effect shades it as
  whatever is behind it. In front of a palm trunk in shadow it got the trunk's sun shadow, SSAO
  and tag-based recolors: dim, green-blue, see-through. It only showed with something dark behind.
- Don't trust the game's object list to find them: not every flame is a particle spawner (the
  desert's torches weren't). Log the names/distances the hook receives before assuming the mask
  works; a debug overlay of the mask (`c = vec3(mask)`) plus one of the raw scene color settles it
  in two shots.
- A color mask that works: the raw pre-post color, very bright (luma > 0.85), full red, yellow to
  white (g >= 0.9 r, b <= g), and NOT over a land tag (sunlit pale sand matches the same color).
  Then at the end of the composite put back the raw color (`mix(c, raw, mask)`), not `max(c, raw)`
  (max keeps the blue tint).
- Hot-reload pitfall: editing GLSL with PowerShell string replacements, a `\n` inside a single-quoted
  string stays a literal backslash-n: the new code ended up inside a `//` comment and silently did
  nothing. Grep the result after a scripted edit.
- Effects recovered as "scene after sprites minus scene before" (to boost them by day) also catch
  **blended dust and smoke**: a tan puff over darker ground gives a warm, saturated difference, so a
  chroma or brightness test can't tell it from a flame (tried: it still glowed as an orange orb). What
  works: clear the frame's alpha to 1 right before the sprite buckets (color mask alpha-only +
  `glClearBufferfv`, scissor off), and draw the normally blended non-flame sprites with
  `glBlendFuncSeparate(SRC_ALPHA, ONE_MINUS_SRC_ALPHA, ZERO, ONE_MINUS_SRC_ALPHA)`: alpha becomes
  1 - their coverage. Added light (`ONE, ONE` / `SRC_ALPHA, ONE`) only adds to an alpha that is
  already 1, so it never marks. The post-sprite copy then carries the mask for free; leave marked
  pixels in the scene's grade (composite and bloom key alike).
- Sky glows (sun, moon) must stay out of that recovery: the weight's threshold cut in at the glow
  quad's edge and the gain saturated it, the sun became a purple diamond. Give sky pixels (depth 0
  or km away) weight 0; their glow then comes back as drawn with the rest of the sprites' difference.
- A blown light shape on water: give every reflection term its own test switch (lamp columns,
  far-beacon columns, screen/RT reflection, mask view) and shoot them in one run. Here the "SSR
  rectangles" were the far beacons' columns: near beacons summed with no occlusion and no roll-off.
  Mask them with the SSR hit (a wall in front hides the lamp) and soft-saturate the sum.
- Before blaming the TAA for a missing 1 px lamp (the jitter draws it on only some frames), shoot
  the same spot twice with the history off: tower beacons blink, and a single "TAA off shows it"
  pair proved nothing.
- Characters spared from a grade step (the land's evening deepening) and see-through cloth restored
  from the game's own color both skip the shadow's darkening: in a wall's shade Jak's hair and Daxter
  stayed sunlit. Darken character pixels by their shadow once more after the grade, last.

## Small traps (lesson)

- `far` and `near` are Windows macros: a variable or parameter with that name breaks the build in an
  unrelated-looking way; a build script that echoes its exit can still "succeed", so grep the log for
  ` error[: ]`.
- A NaN in a history buffer (clouds, TAA) stays forever and grows into a black block: guard every fetch
  and every result with `isnan`/`isinf` and fall back to "nothing" (alpha -1), not to a color.
- Shader hot reload only runs when its env switch is set in the test script; without it a "fixed" shader
  silently isn't the one on screen.
- **Constants (not uniforms) A/B'd in one run**: rewrite the `const` lines in the shader files between shots with shader hot reload on for every shader (`JAK_ENHANCED_SHADER_RELOAD=all`: tfrag3/merc2 are the game's), wait ~16 s per swap, `git checkout` the shaders at the end. Score crops numerically (mean, Laplacian high-frequency energy, % under luma 0.06, p99) besides the eye: Jak Enhanced's stronger true PBR (relief 1.6, spec 1.4, per-class K +30%) measured +4% detail, no added crushed shade, golden-hour p99 +8%, character highlights unchanged: kept as is.
- **A worktree gk that dies at boot (0xC0000005 in an unknown module = GOAL heap) right after the first menu request**, even after touching every .cpp/.h and rebuilding, while another lane's shadow bin of the same C++ boots fine with this worktree's `--proj-path`: swap binaries first (one boot each) to split binary vs data, then test with the working bin; don't (mi) or copy DGOs on a hunch.
- Finding which pass draws an artifact without editing code: measure it as a number (e.g. a dark row =
  row mean minus the mean of rows +-2, over the affected columns) and compare it against vanilla and per
  env switch, one short boot each (~28 s); then bisect the composite's uniform groups with a "zero group X
  every 3 s" probe, capturing once a second and reading the dips (the probe starts ~10 s after the first
  frame, so a dip's slot is ambiguous: test the suspect alone, a toggle every 3 s shows as alternating
  values). Then open the pass's debug view. Jak 3 Enhanced: dark ground rows at fixed screen heights were
  SSAO (`JAK_ENHANCED_AO_DEBUG=1` showed them), only made visible by the point-light term it multiplies.
- A black blotch over a transparent effect (Jak 3 arena's light shaft): check the normal target's tag
  length there. A draw that blended into it left vectors longer than any tag (> 1.02); SSAO took them for
  the surface's normal and returned 0.07. Treat |n| > 1.02 as "no normal" in every reader (AO, GI,
  composite), then find the writer. Locate the stage cheaply: a `tune_stage` uniform plus one line per
  top-level section (`if (abs(tune_stage - K) < 0.5) dbg_c = c;`, final `c = dbg_c`), swept through the
  tuning file in one run, mean of a crop per stage: the drop showed at the AO multiply (159 -> 52).
  Commit with those lines stripped (tag them `// STAGEDBG`, filter them out of the staged blob, LF only:
  hashing the CRLF working file rewrote every line).
- Night skies that smooth the game's sky (painted cloud cards) also erase the lights drawn over it
  (beacons, searchlight beams). Keep the sky copy by night too and add back `max(scene - sky copy, 0)`
  where it is brighter than the sky, as light after the stars; replacing the pixel instead drew a dark box
  around the glow, and a sharpness test kept only a hollow ring of an even core.
- A sky glow kept out of an effects' gain and re-added as `after - before` loses its core where the sum
  clipped to white (almost nothing left to add): keep at least white where the copy after the sprites is
  clipped and they brightened it, and drop the faintest light (its quad's edge shows over a new sky).- **Brightness vs a reference build: pin the hour, shoot both builds the same way, twice.** A tour that
  jumps 12->18->22h and shoots 12 s after each jump gave the same build 53.9 then 59.3 luma at desert 22h
  (dark pixels 12% vs 2%), and Spargus 18h 33.6 then 22.9: transients, not code. One boot per build with
  the hour re-set every 15 s and a `base` shot at the start and end of each spot (drift +-5%) made branch
  vs main comparable to ~2% (Jak 3: arena 20h 62.0/61.9, desert 22h 47.5/46.6). Bisect the branch's
  tuning switches in that same boot (one tune.json write + 2.5 s per variant, ~4 spots x 10 variants in 8 min).
- **Multi-bounce AO brightens the whole picture**: Jimenez's fit returns more than the grey AO for any
  albedo over ~0.3, so a "color of the crevices" change lifted a night scene ~5%. Keep its hue only:
  `ao_mb *= ao / luma(ao_mb)`.
- A night that spares "what's bright in the game's own picture" (to save a light shaft that AO/shadows
  had dimmed) needs its own, higher threshold than the composite's: from 0.4 it also spared every
  lamp-lit floor (+7%); from 0.6 the shaft alone.
- A low-sun "never darker than x of the game's color" floor must skip cast shadows: weight it by
  `1 - shadow * smoothstep(0, 0.1, N.L)` inside the shadow-map block (where N.L and the shadow are in
  scope) and carry that weight down to the end of `main()`.
- Uniform budget: an experimental `uniform uvec4 x[144]` on a composite already at ~860 vectors risks the
  1024 minimum of Intel/Mesa. Put it behind `#ifdef` (off by default); the C++ `glUniform*` on location -1
  is a silent no-op, so nothing else changes.

## Per-pass GPU timers, light columns, clipped pools (lesson, Jak 3 Enhanced, Nov 2026)

- **Time every pass with timestamp pairs, not the frame's "post" interval**: two `glQueryCounter(GL_TIMESTAMP)`
  per pass in a 4-frame ring, read only when `GL_QUERY_RESULT_AVAILABLE` (never wait; timestamps nest, unlike
  `GL_TIME_ELAPSED`), one log line every 5 s. Jak 3 at 640x360: the named passes summed 1.3-1.7 ms
  (composite 0.7, shadow near/far 0.25 each, clouds 0.1) inside an 11.4 ms "post" interval measured the same
  way: the interval is mostly the GPU idling for the CPU's submissions and the vsync clock, not shading.
  A plan to save 2-4 ms by halving passes would have saved < 0.5 ms; measure before planning perf work.
- **A translucent light column the game draws over a wall (Jak 3 arena shaft)** vanishes under post shade,
  AO and dusk grade: the wall behind is taken for the surface. Its blended draw leaves the normal target
  longer than any tag (|n|^2 > 1.04): there use `max(c, game picture - effects)` (gated by the game
  picture's luma > 0.3-0.5, decal strips mark it too). Restored the beam, nothing changed in the desert.
- **A jagged, blobby edge on a bright additive pool** (arena sun pool at dusk) is the 8-bit target's clip
  contour: where floor + pool >= 1 the copy holds 1 - floor (the texture upside down). Toggling the night
  keep, the effects' gain, a softened threshold or a mip of the difference changed nothing; it needs an
  RGBA16F scene target. Check the clip mask (`smoothstep(0.94, 0.99, after)`) before tuning thresholds.
- A "night glitch" colour can be an Enhanced feature's own light: Jak's desert lantern (14 m, orange) and
  placed torches (13 m) turned moonlit ground salmon. Give such lights tuning keys (reach, strength) and
  A/B them in one run before suspecting the grade. Palace "glowing blob with no source": shoot vanilla at
  the same spot first; it was the game's own glow.
- **A warm light's hue at night lives in the night branch, not in its reach**: Jak 3's lantern/torches at 9 m and
  x0.6 still left the moonlit ground salmon. Stage views (before night 51,65,88 -> after night 19,25,34 -> after
  lamps 98,72,66) showed the lamps' "own colour, warmer" term times orange light dominating the darkened blue.
  Fix: the faint part of the summed light (luma < ~0.9) loses its hue toward the moon's, as dim light does to
  the eye (Purkinje); the core by the flame stays warm. Desert box 96,65,56 -> 66,66,82 (vanilla 52,69,92).
- **Look at the mask view before tuning a gate**: an arena column's "crushed dim outer third" was the wall
  beside the column (the draw's mask ended where vanilla's column ends); lowering the luma gate did nothing.
  What softened the cut: the wall within ~13% of the screen of a bright mask pixel never darker than the game's
  picture x0.8 x a falloff (8 spiral taps turned per pixel/frame, TAA-averaged).
- Moon glints from `sky_sun` (the moon at night) showed nothing at Haven port 22h: the moon was behind the
  camera (reflection dot ~0, read from a debug view). Check where the light is before writing a glint.
  In Jak Enhanced's composite `clouds.w` is the night, not overcast (`clouds.y` is the cover).
- World.json's `golden` is not a dusk-only knob: it lowers the sun all day, moves the midday elevation and
  turns off dawn fog. A dusk-only grade for a city needs its own key.

## Dusk colour casts, cloud shade, GTAO pitfalls (lesson, Jak 3 Enhanced, Nov 2026)

- **A whole frame turning navy at dusk is many small cool pushes compounding, not one bug.** With the sun low the
  whole street is in the post's shade, so every "shade is cooler" tint becomes the frame's colour: the shade tint
  (more red than blue taken off), the cloud shadows' tint, and the warm grade's split-tone
  `warmth * (1, .25, -.75) * (luma - 0.35)`, which for a dark frame *cools* everything (dusk adds warmth, so dusk
  went bluer). Stage views showed each step at x1.1-1.15 blue/red; together frame B-R 19 vs the game's 4. Fixes:
  a warm grade leaves the shadows alone (`luma < 0.35` part x0), shade/cloud tints neutral as the sun goes down.
- **Gate "low sun" by the clock, not the area's sun height**: area looks clamp the post's sun (max elevations), so at
  19h it still stood ~20 deg up while the game's light was full dusk; an elevation-based fade did nothing until a
  `dusk` uniform (the hour ramp) was passed to the shader. Read the value in a debug view before tuning a gate.
- **A cloud only takes the sun away**: multiply cloud shadows by the sun-lit share (`mix(0.3, 1, sun_lit)`), or they
  stack on the sun's shadow (arena walls x0.65 x0.69 -> black).
- **Reproducing a scout's dusk shot**: `JAK_ENHANCED_MENU_SCRIPT` hour requests are integers (`'18.5'` -> 18), and
  game time runs ~1 h per 100 s: the glitch lived in 18.3-19 h and appeared 20-30 s after "hour reached". A direct
  boot at 18h looked fine. Pin the nearest integer hour that shows it (repeat every 15 s) and bisect there.
- A slums/arena spot with a fight is noisy (explosions, camera knocked): interleave A/B several times (n,o,n,o) and
  read the pattern, not one pair.
- **GTAO port pitfalls** (XeGTAO naming): the low horizon on the +offset side is `cos(n + pi/2)`, on the -offset side
  `cos(n - pi/2)`; swapping them made the AO view 71 instead of 155 (everything half-occluded). Take the slice's
  view-space direction from a real point at the same depth (mirrored view spaces). On a game's coarse depth, open the
  horizons by ~7 deg as the old Alchemy bias did, or grazing ground turns grey toward the horizon. At half res it cost
  nothing measurable (ssao pass 0.09 ms both).
- Interiors: fire/glow light strength keyed only to the clock left noon temples flat; a per-level "enclosed" list
  (plus indoor zones) giving night strength by day added the warm floor pools at no GPU cost.

## Floors after the grade, windows indoors, fog under the camera (lesson, Jak 3 Enhanced, Nov 2026)

- **A "never darker than x of the game's colour" floor goes last, not mid-composite.** Placed before the golden
  block and the per-channel contrast S-curve, its blue was taken again (curve on B=0.18 -> 0.09): arena wall
  69,51,29 (game) -> 33,24,13 orange. Last step: a luma floor whose colour is the game's, taken over by how far
  the post fell under it (`mix(c, fl * max(lc,lf)/lf, w * smoothstep(0, 0.3, (lf-lc)/lf))`): 49,35,20, hue = vanilla's.
- Stage views (`tune_stage` snapshot after each top-level step, crop mean per stage) find the step in one run;
  a per-channel S-curve and gain/lift are the usual saturation/hue culprits at low light, not the tint you suspect.
- **Interiors with windows onto the sky** (palace honeycomb): the post's sky filled the panes between the lattice
  lines, then bloom on itself (+40%) and eye adaptation (+20%) blew them white. Under a roof (per-level
  "enclosed" list) keep the game's own sky pixels (depth 0) at the end, and let adaptation's lift spare bright
  pixels (`mix(ea, 1, smoothstep(0.5, 0.9, maxc))`). A wider sharpness ring for the sky-keep test did nothing.
- **Height fog relative to the camera explodes when looking down** from a dock or cliff: `exp(-dy*t/H)` grows
  past the ground (15 m over the sea: x8) and the whole sea goes one opaque slab with a hard top edge. Stop the
  density growing a couple of metres under the camera (analytic: integral to the floor + rest at the floor's
  density). Waves came back (std 6 -> 12). Reproduce with the weather that has the mist, not a clear script.
- Morning lime/orange ground: cap a pixel's saturation at ~1.1x the game's own (`(max-min)/max`), weighted
  by the morning; the desert's designed peach morning moved only 2-3 levels.
- Night ground gone grey-lilac: at the end move the dim land's hue to the game's moonlit one at the same
  luma, fading out over luma 0.3-0.6 so lamp cores and flames stay warm.
- A "one-frame blob" in a street with a fight: interleaved bursts with the effects off (`fx.off`) still spiked;
  the brightest frames were a passing hover car's thrusters and enemy shots. Look at the spike frames before
  writing a temporal fix.
- **Caching far shadow maps**: keep each map's own matrix and read it with that one (never the new matrix over
  the old map); snap its square in steps of N texels (still whole texels); redraw on square move, depth window
  slide > 5%, light step, a generation counter bumped when a level's casters load/unload, or max age. Log
  redraws per 300 frames: desert parked 8-21 of 300 vs 150 every-other-frame; shadow bucket 0.35-0.85 -> 0.15-0.27 ms.
- PowerShell: `& script | Select -First 1` **stops the script** after its first output line (pipeline stop):
  a sweep died after launching the game, no shots, the game left running. Use `| Out-Null` or `Select -Last`.
- A "stale binary" claim from commit times: compare the sources' mtimes with the exe's; the C++ was edited and
  built before it was committed.

## Player brightness sliders without a new look (lesson, Jak 3 Enhanced, Nov 2026)

- Exposure per time of day = one `vec4` uniform: gain weighted by day/twilight/night factors, shadow
  lift, night fill. Send the gain **as an offset from 1** (`day*(b_day-1) + tw*(b_dusk-1) + ...`): neutral
  sliders give an exact 0 and the shader's `if (u != vec4(0.0))` skips the block, so the default is
  pixel-identical (a `day*1 + tw*1 + night*1` sum is 0.99999994, and an unset uniform is 0 = black).
- Keep it moody: gain tapered on bright pixels (`mix(g, 1+(g-1)*0.35, smoothstep(0.5,1,maxc))`), a toe
  `c *= 1 + L*(t/(y+t))^2` (t ~0.09: black stays black, mids barely move), a tiny cool additive only by
  night. Place it right after the eye adaptation, before the shoulder.
- Measured (desert 22h, mean luma /255): neutral 58, gain 1.3 + lift .2 -> 76, gain 1.7 + lift .4 -> 99;
  noon barely moves (bright sand sits on the shoulder): a day slider needs bigger values to show.

## Weather veils, flight, dither, a float frame (lesson, Jak 3 Enhanced, Nov 2026)

- **A "haze only in flight" can be the weather's cycle, not altitude**: the scout's ground shot (clear) and flight
  shot (beige veil, rocks chalk white) were different phases of a 4-minute changing-weather cycle (a sandstorm
  spell). Pin the weather for every A/B (a weather script: clear, or the storm itself) before bisecting.
- A volumetric dust/fog that takes "the ground" as a few metres under the camera fills the whole way down with
  its densest air once the camera flies: take the ground as the ray's end when it is lower, thin the density
  above the layer, and count only the layer's thickness of a long downward ray (`dist * H / max(drop, H)`).
- **Material relights applied after a veil brighten the veil itself** (x1.2-1.6 "sunlit rock" on dust-covered
  pixels = chalk white): keep the colour before the relight block and mix it back by the veil's coverage.
- Stage views found it in one flight: 12 `tune_stage` snapshots swept from the tuning file every 1.6 s, one
  sheet of 6; the jump sat between two snapshots 560 lines apart (the weather block).
- **Output dither**: a triangular +-1 step from two interleaved-gradient-noise samples, turned every frame, at the
  composite's 8-bit write; a TAA whose RGBA16F history is blitted into the 8-bit frame needs its own (else the
  smooth average bands again). Zero mean, so the history averages it out. Equal neighbouring sky pixels 57 -> 44%.
- **An RGBA16F game frame behind a live switch**: give the Fbo a format flag and re-make it when the tuning value
  changes (also the post's scene copy and the before/after-effects copies, or they clip again); A/B in one run.
  The clipped additive pool on a bright floor became a smooth falloff with its texture. In the float target the
  glow sprites' quads write alpha > 1 (debug view `alpha > 1.01`): clamp before trusting DST_ALPHA blends.
- Characters crushed at a low sun: a luma floor at x0.5 of the game's own colour (its hue), weighted by the
  low sun and off by night, last in the character block; merc props share the tag and get it too.
- .NET file calls (`[IO.File]::ReadAllText('rel\path')`) resolve against the process's start directory, not
  PowerShell's `cd`: always pass absolute paths.

## Random weather veils, cached near shadows, HDR cost (lesson, Jak 3 Enhanced, Nov 2026)

- **A glitch that "doesn't reproduce" may be a random weather spell**: Spargus' noon orange veil came from a
  sandstorm spell (32% odds per spell in the desert zone, a random offset per visit), not from the haze code
  the scout blamed (`tune_haze_layer` 0/1 changed nothing). Give spells a live test key (`weather.test_spell`)
  and log the post's dust and the game storm's intensity on change (per tenth): the cause is then one log line.
  Fix: a walled town scales the dust (`weather.town_dust` 0 in `was*` levels): 135,112,92 -> 95,82,70.
- **Characters float at a low sun when the sun map replaces the game's own shadow**: the map's character
  shadow is a long band off the feet. Keep the game's short projected shadow (Shadow2) too below ~25 deg.
- **Near shadow map cache**: keep the static part (all but wind-blown trees) in its own depth map, redrawn on
  snap move / depth slide / level change / age (the far map's rules), then each frame `glBlitFramebuffer` it
  into the live map and draw only the trees and characters. The 4096^2 DEPTH32F blit costs ~0.3 ms by itself,
  so it pays only where the static draw is heavy: forest 1.66 -> 1.05 ms, a town 0.51 -> 0.45. Frames on/off
  differed less than two consecutive frames (diff the pair *and* a same-setting pair to know the noise).
- **An RGBA16F game frame is not free**: +1.4 ms renderer time at 640x360 (3.8-4.2 -> 5.2-5.7 ms/frame,
  repeated A/B), for a partly better clipped pool. Additive glow quads also sum alpha past 1 there: give the
  glow draw `glBlendFuncSeparate(ONE, ONE, ZERO, ONE)` so DST_ALPHA readers see what the 8-bit frame had.
  Before a "stopgap in the LDR path", check the blob isn't in the game's own frame: `fx.off` changed nothing.
- **Thresholds on values mid-composite**: a "compress above luma 0.35 x night" knee never fired: after the
  night darkening the pale slum ground was luma ~0.04 (exposure and grade lift it later). A debug view
  (weights in R/G/B, written at the end of main) showed it in one shot; knee 0.025 then worked (-10%).
- Fights make A/B noisy: use the same-frame split (`tune_x 2` = right half) and pick measuring boxes away
  from coloured effects (magenta goo made a "no change" box).

## Clipped glow pools, late compression, nested profiler nodes (lesson, Jak 3 Enhanced, Nov 2026)

- **A big additive glow over a lit floor clips in the 8-bit frame** (Jak 3 arena light column pool: vanilla
  too). Without an HDR frame, blend the big quads as a screen, `glBlendFuncSeparate(ONE_MINUS_DST_COLOR,
  ONE, ONE, ONE)` (D + S(1-D)): a soft knee, the floor's texture stays. Choose per quad by its screen
  size (GS x span / 512, y / 256; >= 0.2 of the screen) so small lamp/thruster glows keep the plain sum
  and the effects' day boost (after - before) still finds them. Pool 205 -> 173 at 19h, no cost.
- **A darkening mid-composite can be undone by what follows**: the night "pale ground" compression at
  -90% came back as -5% after eye adaptation and the lights. Mark the pixels where the conditions are
  known (a weight in a global), apply the compression on the final values just before the shoulder.
  Check the weight's parts in a debug view first: the night factor's gate (0.3..0.8) was only ~0.5 at
  21h. Slums flagstones 157 -> 87, walls unchanged.
- `JAK_ENHANCED_ENEMIES=0 JAK_ENHANCED_POPULATION=0` quiets the city for A/B in Haven's slums (no fight,
  camera stays put).
- **Profiler nodes in a `std::vector`**: a timing macro that calls `prof.make_scoped_child()` on the outer
  node from inside a nested timed call adds siblings to the vector holding the still-open node: it
  reallocates, the scope finishes freed memory ("finish() not called on ..." spam). Bind the child as the
  wrapped call's `prof` (`[[maybe_unused]] auto& prof = node;` in the macro's block). Don't bracket passes
  with glFinish to profile: keep the timestamp-query timers on.
- Hour drift kills low-sun A/B: a menu script that pins the hour ends, and 30 s later the 18h long
  shadow is gone. Pin the hour for the whole cycle, and test hot reloads only inside the pinned window.
- A main-vs-branch tour (one boot per build) can't judge night luma: Jak 3 slums/desert 22h read 11%
  darker on the branch, yet 3 repeated shots per build, each boot started straight at the hour, put the
  branch 5-20% brighter, and in-run toggles of every new default moved it only within that noise. Before
  calling a night darker, re-run both builds with repeated shots at the same pinned hour.
- Before extending a reflection's range, check it finds anything: Haven harbour 19h far water looked the
  same with water SSR capped at 80, 200 or 300 m (composite 0.76 ms all); the cap was not the cause.

## Pass timers that stop early, violet FX light, flattened night ground (lesson, Jak 3 Enhanced, Nov 2026)

- **A per-pass GPU timestamp pair can read 0.7 ms for a pass that costs ~9.5 ms.** On NVIDIA GL the end stamp
  after a full-screen draw is written before its fragment work finishes; the cost lands in whatever later span
  waits for that output. Jak 3's composite read 0.77 ms while a "tail-span" timer from its draw to the end of
  the post read 9.7 ms (total 11.8). A glFinish before the post left the total unchanged (not 3D spill, not
  CPU: CPU to the composite 0.6 ms). Bracket the big pass with spans up to the next dependent blit before
  trusting a "this pass is cheap" plan; old "0.00 ms gained" results read off such a timer are void.
- A heavy uber-shader near the constant limit: 144 extra `uvec4` uniforms failed on NVIDIA with
  `C6020 Constant register limit exceeded` (the shader silently kept its old version). Per-tile masks go in a
  small `R32UI` texture (`usampler2D` + `texelFetch`) instead; it costs a sampler, not constants.
  Every other per-pixel loop over screen-space points (far beacons with a pixel-radius cutoff) can share
  it as more channels (`RGBA32UI`, flags in one existing uniform): binning 64 beacons by the shader's own
  cutoff saved 0.5 ms at 2560x1600. Prove a culling mask by painting its bit count into the frame for one
  hot reload (and wait past the reload's compile time, ~11 s for a 4000-line shader, before capturing).
- **Parallel lanes each under the constant limit can be over it together.** Three lanes added 4-16
  `tune_*` floats each to one uber-shader; each booted fine, the merge failed to link (`C6020`) and gk died
  at boot (`shader.okay()`); hot reload would only have kept the old shader silently. After every merge
  of lanes, boot the merged build once before trusting the lanes' reports. Each scalar or `vec2` uniform
  and each element of a `float[n]` takes a whole vec4 register: count them per revision (a regex over
  `^uniform`, arrays x n, mat4 = 4) to bound the limit between a revision that links and one that fails.
  Cheapest cut with no feature lost: pack parallel `float[4]` arrays into one `vec4[4]` (`.x/.y/.z`) and a
  `float[4]` into one `vec4` (12 -> 4 and 4 -> 1 registers).
- **Many faint effect glows sum into a saturated light**: a dark eco cloud is ~12 violet glows (0.1, 0, 0.12)
  each; with per-glow damping they still lit Jak magenta. Cap the summed light per hue class (scale each by
  `min(1, N/count)`) and pale it toward its luma; also hold the bloom-based light spill's violet chroma and
  reduce it on characters (they stand in front of the cloud). Fights are random: alternate old/new every
  0.4 s through the fight's start in fresh boots and compare the peak hue share, not single frames.
- **A knee compression flattens texture**: a night "pale ground" press with slope 0.35 above a knee also cut
  the boards' grain to a third (one even sheet). Multiply the game picture's own local grain back on
  (`luma(px) / mean(4 taps 2 px away)`, clamped 0.6-1.4, weighted by the press): grain std 4.9 -> 6.0, mean unchanged.
## Painted window panes, a volume pass that never ran, finding a sprite by hiding textures (lesson, Jak 3 Enhanced, Nov 2026)

- **"Sky through the windows" may not be sky**: the palace honeycomb panes at 18h were a blended pane with the sky
  painted on, ~25 m away (debug view z/40 m, tag length): a depth-0 "keep the game's sky" fix never touched them,
  they were shaded, relit and bloomed as a wall (cream, drifting blotches). Their draw leaves the normal target
  over-long (the translucent-column test): under a roof keep the game's colour there too. Look at a depth/tag view
  of the glitch pixels before writing the gate.
- **A cheap feature riding on a gated pass can be dead twice over**: the volumetric pass ran only with fog > 0
  (fog is off on purpose) and the auto quality's first level sheds it (a 60 fps machine sits at level 1 because the
  post's idle tail counts as GPU time). Light-only in-scatter (8 lamps, 24 steps, half res: 0.09 ms) needed its own
  gate and the second level. Check the pass is in the "[enhanced] passes" line before tuning its look.
- A game light's reach is not a halo size: slum street lamps reach 27-30 m; as halos they washed a wall pale (frame
  mean 35 -> 49). Clamp the halo radius (6-8 m) and skip sky-sized lights; log reach/distance/colour once first.
- **Which sprite is it?** A temporary tune key that skips the sprite buckets whose texture name matches entry N of a
  list, cycled in one run (11 names x 4 shots, ~1 min), narrows a glitch to a texture without a rebuild per guess.
  Count a hue that flames don't share (lime: g >= 0.97 r) or flames swamp the metric. If the glitch is already in
  the raw game frame (debug view of tex_T0), no post gate will fix it.
- PowerShell 5.1 `Set-Content -Encoding utf8` writes a BOM: a commit message file made that way starts the subject
  with U+FEFF. Write it with `[IO.File]::WriteAllText` (no BOM).
## An albedo target, stacked haze, test weather (lesson, Jak 3 Enhanced, Nov 2026)

- A post that only has the lit frame can't relight properly: lamps multiply the night-darkened colour. A third MRT
  (RGBA8, texture colour before the vertex light, a = baked light luma / 2) beside the normal target fixes the
  input. Every shader that runs while the extra draw buffer is on must declare and write location 2 (0 = none
  for characters/water), or the target holds undefined values; renderers whose shaders don't (generic, grass,
  a blended water) mask it with `glColorMaski(2, false...)` where they already mask attachment 1, and the
  per-draw mask that keeps blended draws out of the normals covers it too. Cost measured: ~+0.4 ms GPU at
  640x360. Prove it with a split debug view first (right half = albedo / baked light): Jak and water black,
  textures unlit.
- Far ground lifted by four stacked haze layers (sun haze, golden glow, low dust, sand haze) went flat beige;
  no single term was the cause (each ~-10 luma when skipped). One debug uniform skipping each term in turn,
  then a cap on the block's total lift over the pre-haze luma (1.2x, hue kept) restored the relief.
- `weather.test_spell` acts only in weather mode 1 (changing): with `JAK_ENHANCED_WEATHER_SCRIPT=0:0` it does
  nothing. Boot with `0:1` to force a shower/overcast spell from the tuning file.
- Removing a line with an editor's exact-replace (old = "\n<line>", new = "") on a CRLF file joined the next
  declaration into a comment and the composite failed at boot (a failed composite at boot is fatal, not a
  hot-reload warning). After any line deletion, read `git diff` before relaunching.
## Scoping a look fix by level, area-scaled uniforms, locale in tuning files (lesson, Jak 3 Enhanced, Nov 2026)

- **A fix made for one place belongs behind that place's flag**: a night "pale ground" press made for the slums'
  flagstones (up-facing, away from lamp bloom) also took a third off every night level (desert 22h, port 21h).
  A 1-line C++ flag from the level name (`level.rfind("ctyslum", 0) == 0`) as a uniform kept it where it was
  meant: slums 38.9 -> 31.6, desert/port A/B diff equal to the same-setting noise. Cheaper and surer than a
  "brighter than its surroundings" pixel test.
- **Uniforms scaled by an area grade are not 0..1 factors**: `golden` = hour curve x the area's grade (desert
  0.5), so a gate `1 - golden` only halved a cap at 18h. Gate on the onset (`1 - smoothstep(0, 0.2, golden)`).
- **PowerShell on an Italian (comma) locale writes 1.2 as `1,2`** in string interpolation: a tuning JSON
  `{"tune_x": 1,2}` is invalid and silently ignored, so the "variant" shot is the old value. Pass values as
  strings ('1.2') and check the log's `shaders.tune_x = ...` line for every variant.
- Menu-script hour steps every 15 s land in the middle of a variant set: fit all variants of a point inside one
  interval (3-4 shots at 2.5-3.5 s) or the last shot shows the next hour/travel and reads as a huge diff.
- Before "adding" a light flicker or a specular occlusion, grep the CPU side too: glow-detected fires and manual
  lights already flicker (EnhancedPostScene.cpp), glossy/puddle reflections already had Lagarde occlusion.
  An extra occlusion on wet lamp glints measured within noise at the port after rain: reverted.

## Hi-Z pyramid for screen-space reflections (lesson, Jak 3 Enhanced, Nov 2026)

- Build it from the depth copy as R32F *view z* (not raw depth), with sky and the reflector itself (the sea's
  own depth) written as 1e30: rays then never stop on them, no per-step sky/sea test needed. Levels sized
  `size >> L` (floor); at an odd edge the last texel takes a 3-wide footprint so the shader can use
  `min(ivec2(s) >> L, lsize - 1)` and the last tile's far edge = the screen edge.
- Write level L while reading L-1 of the same texture: set `GL_TEXTURE_BASE_LEVEL = MAX_LEVEL = L-1` per pass
  (texelFetch lod is relative to the base level), restore 0..N-1 after. One FBO, re-attach per level.
- Traversal in screen pixels with 1/z linear along the segment: tile fully behind the ray (ray's far z <
  tile min z) -> skip to the tile exit, one level up; else jump to where 1/z reaches the tile's min, one level
  down; at level 0 a hit if just behind the surface, and reject surfaces nearer than the reflector (the
  rock the camera stands on). Clip the segment to the screen and to z > near first.
- Cost at 640x360: pyramid 0.06-0.1 ms, composite unchanged with 40 tile visits vs 32 linear steps.
- Texture units: grep every `tex_T<n>` in the big composite shader before picking one (28 was already the
  light-tile bitmask there: glslang said "redefinition"). Run `check_shaders.py` before booting: a shader
  that fails to compile at startup asserts the whole game.
- Before a staged "move pass X onto the pyramid" milestone, read the per-pass timings in a log you already
  have: the planned GTAO-on-Hi-Z step was dropped in 2 minutes because GTAO wasn't the shipping AO and the
  shipping SSAO was 0.07-0.18 ms at 640x360 (nothing left to save), and it ran before the pyramid was built.
  Short rays (0.5 m contact shadows) gain nothing either. Pyramids pay off for long rays only.
- PowerShell `.Replace()` on a .cpp with CRLF silently misses multi-line needles written with `` `n ``: use the
  Edit tool, or match one line at a time.

## Cheap ray-traced AO: 1 ray + reprojected history (lesson, Jak 3 Enhanced, Nov 2026)

- Traced AO depends only on the world point and its normal, so reprojecting last frame's result is
  exact for static geometry: rebuild the world point from depth, project it with LAST frame's camera,
  fetch an RG16F history (r = AO, g = view distance), reject when the stored distance differs > ~3 %,
  mix with keep ~0.9. 1 ray a pixel turned each frame (R2 sequence per frame on top of the per-pixel
  noise) matched 6 rays every frame, at a quarter of the cost (+0.06 vs +0.26 ms at 320x180 half res).
- Write the history as a second colour attachment of the AO pass itself (MRT): no extra pass.
- A pixel checkerboard (or 8x8-tile one) to halve traced pixels gave NO gain: the traversal is
  divergent, and once a ray is 1/pixel the reprojection + history fetch is most of what's left.
  Time it with a GPU timer query on that one draw, cycled inside one run: fps and the 5 s pass
  averages are swamped when another game shares the GPU.
- A resource cache keyed on "which levels are in use" must be cleared when the feature is switched
  off, or switching it back on finds the same key, skips the rebuild and runs with count 0.
- Judge it INDOORS before shipping, not in an open courtyard: in a hall (Hip Hog) the same 1-ray pass
  cost 8x more (+0.5 ms at 640x360: every ray hits something within its 3 m) and still looked the
  same as a good GTAO in the AO debug view. Short per-pixel rays only find corners SSAO already finds;
  the occlusion that matters indoors (a roof 5+ m up blocking the sky) is far and low-frequency, so it
  belongs in probes (sky visibility per probe), not in a per-pixel pass. Kept opt-in.
- First step toward probes, cheap and useful alone: a top-down **sky map** (rain occlusion) traced
  through the same BVH: one ray straight down per 0.5 m cell, 256^2 around the camera, a band of rows
  a frame into a back texture, swapped whole (0.01 ms). Store the first 4 surfaces from the top
  (continue each ray just past its hit), not only the topmost: for slanted rain the cover that counts
  is the lowest one over the point (an arch's underside at 3 m, not the roof at 15 m). Covered =
  topmost surface above point + gap; then 4 taps at (lowest cover - y) x 0.35 around: open if any is.
  Look it up offset 0.6 m along the normal, or every wall under an eave reads covered. Debug view
  (green open / red covered) first; most spawn points have no roofed ground, so proving it needs a
  hand-picked spot (arcade, market awning). Don't guess spots: let the map find them. A debug switch
  reads the finished map back once (glReadPixels, 1 MB) and logs the roofed floors nearest the camera
  (lowest surface, next one 2.2-12 m over it, over a whole 5x5 block); then teleport there. Expect
  false "floors" (under a pier deck, inside closed buildings: teleport lands black), so try 2-3.
- Probes on a game with **baked vertex light** (Jak 3, gfx-tech2 M2/M3): the baked light already holds
  the indoor darkness, and a deliberately dark look forbids adding bounce brightness, so the probes can
  only steer hues (characters' night rim by open sky, shade's sky-blue -> bounce hue under a roof).
  Both measured at or under frame noise (palace 12h: diff 5.7 vs 5.3-6.2 between frames of one variant,
  because that area's sun shadow strength is low) for 0.3-2 ms: kept opt-in. Judge "is the effect bigger
  than two frames of the same variant" before spending more milestones on it. The probe pass cost did
  not scale with rays (2 rays 0.5 ms, 8 rays 1-2 ms, 16 ~ 8): divergence and the per-level BVH restarts
  dominate. A finder spot can also land the camera looking straight down on Jak (no view of the cover).
- **Physical sun color** (Rayleigh lambda^-4 + Angstrom aerosols lambda^-1.3 at 680/550/440 nm over the
  Kasten-Young air mass, relative to the sun overhead, hue only with the old ramp's luma): map the area's
  haze to aerosols gently (beta 0.04 + 0.08 x haze); 0.2 x haze turned the desert's 18h sun blood red. Pin
  the hour while comparing (menu script hour every 10 s, 4 s per variant): the clock otherwise moves the
  sunset more between two shots than the variant does.
- **Physical sky dome, cheap** (single scattering over a flat layer, closed form per channel:
  `L = sum(tau_i P_i)/tau * m_v (e^(-tau m_s) - e^(-tau m_v)) / (m_v - m_s)`, Rayleigh + HG g 0.7 phases,
  white balanced on the sun overhead, hue only so the art's brightness and dark look stay). Two fixes
  are mandatory: cap the view air mass at ~10 (the flat layer's 38 at the horizon made the whole low sky
  deep red at sunset, even away from the sun), and add ozone's Chappuis absorption (300 DU:
  tau 0.004/0.027/0.001 at 680/550/440, along both paths): without it the morning's low sky goes
  olive-green, with it the twilight pink/violet appears on its own. Check offline in Python first (a table
  of hues by sun height x view direction), it costs seconds instead of game runs. Judge it against the
  user's reference picture by band: mean RGB distance of 3 horizontal sky bands, off 29/37/25 -> on
  10/23/21 at the reference hour, a measurable win where a side-by-side alone is taste. A `>= 10` debug
  that returns the hue x 0.5 shows little when the sky's luma is ~0.5 anyway: debug at full saturation.
  At dusk the game's own painted sky replaces ours (`game_w`), so a sky-dome change is invisible there.
- **Physical shade tint** (shade loses sun/(sun+sky) per channel, ratio from the shade's own darkness):
  match the darkening by luma, not by the plain channel mean (3.5% lighter noon shade). It came out equal
  to the hand-tuned desert lilac (b/r 0.676 vs 0.675): a hand tint already tuned to a reference is often
  physically right; measure the shaded crop's b/r against frame noise before replacing it.

## Measure GPU cost at the player's resolution, tile every light loop (lesson, Jak 3 Enhanced, Nov 2026)

- A 640x360 test window hides the GPU budget: post read 2.2 ms there but 15-20 ms at the player's
  2560x1600 (18x the pixels). Add a test-only override of the internal render size
  (`JAK_ENHANCED_TEST_RES=2560x1600`) so a small window still draws, and times, the real frame. Pin
  the auto-quality level while measuring (`JAK_ENHANCED_AUTO_MAX=0`), or it drops the resolution mid-A/B.
- In an uber composite, per-pixel loops over the light array add up even when each light is culled
  early: 4 loops x 32 lights cost ~2 ms at 4 MP, while the lamps' shadow march (the suspected cost)
  was 0.12 ms. Zero uniform groups one at a time (cost probe) before optimizing a guess.
- A screen-tile light mask pays off only when every loop uses it: grow each light's sphere to the
  widest reach any loop needs (highlights 1.6 r, air glow 1.5 r, halo angle as a fraction of
  distance) and walk the tile's bits with findLSB in all of them. Main loop only: -0.2 ms; all: -0.6 ms.
- An A/B pixel diff is "equal" when it matches the diff between two frames of the same variant
  (TAA jitter noise), not when it is zero.
- Another game on the same GPU (the user playing) inflates every absolute GPU time: compare variants
  cycled in one run, never across runs.- A flame the "is it a fire" test misses: dump the glows near the camera (Jak Enhanced `lights.dump <m>`
  in the tuning file) before guessing. Spargus palace braziers drew only 8-18 m warm halos, past the
  6 m size cap of a fire glow, so no flame mask and the grade dimmed the flame: count wide warm halos
  as fires with the flame size clamped (0.2x, max 2.5 m), behind a tuning key.
- Char look checks at golden hour need a backlit sunlit spot (desert-start 18h: Jak's shadow points at
  the camera); a street in shade shows nothing for a sun_lit-masked effect.

## Splitting an uber composite: what pays and what doesn't (lesson, Jak 3 Enhanced, Nov 2026)

- Before splitting work out of a big composite, test whether its cost is registers or work: move
  one costly feature into its own full-size program (same file, a define compiles only it) and
  compare the composite's drop with the new pass's time. Jak Enhanced's rock detail + sand ripples:
  composite -1.22 ms, own pass 1.21 ms at 2560x1600: pure per-pixel work, no occupancy win. A
  split pays only when the new pass runs at fewer pixels (cloud rays at a quarter: -0.75 ms net).
- Pack many per-pixel factors into one RGBA32UI target with packHalf2x16 (eight halves, one
  texelFetch), and `discard` the pixels the composite won't read, to save the write bandwidth.
- Refactoring inline code into a function with outs cost the NVIDIA build +0.15 ms: re-measure the
  old path after any refactor, not only the new one.
- Cheap A/B of "what if X were free": swap one helper's body for a trivial one by hot reload
  (a cheap gnoise: -0.55 ms), then decide if a real replacement is worth building. A bilinear
  lookup of the same noise (1024^2 R16F, 16 texels a cell, period 64 cells, exact at the lattice)
  kept only -0.12 ms: the fetch latency ate most of the ALU saved.
- No gain: Vogel disc taps turned incrementally instead of sin/cos per tap, and fewer PCF taps for
  narrow penumbrae. Zeroing uniform groups one at a time (cost probe) showed a 12 ms composite with
  only ~3.5 ms in nameable features: the rest is base cost spread over every pixel.

## Profiling an uber composite: exits lie, skips and compile-outs tell (lesson, Jak 3 Enhanced, Nov 2026)

- An early-exit bisection (`#if EXIT == k  color = c; return;`) does NOT measure each block's cost: every
  exit also strips the later code (dead), changing the register allocation. Jak Enhanced's sky block read
  1.7 ms by exits; skipping it at run time (`if (EXIT == k ? false : (cond))`) saved 0.2 ms, and
  returning early on every sky pixel saved 0.1. Measure with run-time skips of one block at a time, all
  variants hot-reloaded in ONE run with the baseline repeated (the GPU drifted 12.4 -> 13.1 ms in 15 min).
- A python helper that wraps every top-level `if (...)` of main() with `ENH_PROF_EXIT == k ? false : (...)`
  (matching the condition's parentheses across lines) gives the whole per-block table in one ~12 min run.
  Result there: no block over 0.4 ms except the sun shadows (1.25), rock detail (0.9) and sand (0.7);
  some skips came out SLOWER (+0.5 ms): the compiler's scheduling swings more than most blocks cost.
- Compiling out blocks that never run in the frame (water, wet, blasts, headlights, cutscene DoF) gave
  only -0.26 ms: register pressure was not the hidden cost either. A "lean" program variant chosen per
  frame wasn't worth an extra 1 MB program (and its gate failed anyway: the far sea, 5 lamp glows and a
  random dust veil were "on" in the plain desert frame; log the gate's uniforms before building one).
- What paid: temporal half-sampling of the half-resolution passes. Each frame takes every other tap
  (`i = frame & 1; i += 2`), the result averaged 50/50 with last frame's other half fetched at the same
  world point (view -> previous view as the TAA's, an R(G)16F history written as a second colour
  attachment, rejected when the stored distance differs > 3 % or after a cut). SSAO 0.77 -> 0.55 ms,
  one-bounce GI 0.53 -> 0.36 ms at 2560x1600; occlusion equal within 0.9/255.
- An A/B of shots taken a few seconds apart at dusk differs by the clock (the later shot darker): take
  the pair in both orders before blaming the variant.
- A block that costs 1.25 ms when skipped does not give 1.25 ms back when moved out: the world's sun
  shadows (map, rough look, contact march) as a half-size pass (the composite's own file, only that block
  compiled in) cost 0.33-0.45 ms and took only 0.6 ms off the composite, net -0.15..-0.27 ms. Read the
  half picture back with the occlusion's upsample: same size `(w + 1) / 2`, so keep its four texels and
  depth weights in globals and reuse them (no second set of depth reads). Even rendered at 640x360 the
  picture stayed equal; characters keep full-size shadows.
- The user playing another instance on the same GPU doubles pass timers mid-run (SSAO 0.5 -> 0.8):
  interleave A/B/A/B and compare within pairs, never across runs.

## TAA motion vectors for skinned characters without touching the game (lesson, Jak 3 Enhanced, Nov 2026)

- No G-buffer attachment and no per-renderer change: replay the skinned draws you already keep for
  the character shadow map (vertex buffers, index ranges, camera-space bones per model) a second time
  after the frame, into an RG16F target cleared to a sentinel (64, 0 = none). Vertex shader skins each
  vertex with this frame's bones AND last frame's bones of the same model; gl_Position from the post's
  own projection with z = 0 (never depth-clipped); the fragment keeps only pixels where its view z is
  within ~3 % of the scene depth (the front surface). TAA: take the offset of the nearest-depth pixel in
  the 3x3 it already scans; elsewhere the camera reprojection as before. 0.09 ms at 2560x1600.
- Finding "the same model last frame" with no stable id from the game: name hash + bone count, nearest
  mean of its bone translations once the camera's move is taken out (view -> previous view), within a
  few meters, one-to-one. Skip non-finite / kilometer-away bone translations (spare bone slots hold
  garbage: the mean went NaN and the Hellcat never matched) and copies of a model with no draws.
- A debug view written by the TAA itself feeds its own history (the TAA output is next frame's input):
  a "how much was clipped" overlay turned the whole screen red by feedback. Keep debug views to masks.
- Proof that works at 640x360: render the test at the window's size and crop a vehicle the camera
  chases right after take-off, A/B toggled by hot tuning ~1 s apart (off: smeared edges; on: crisp).
- **CPU cost of that replay** (measured, Spargus 18h): ~60 models, 360 draws, 0.5 ms of render-thread
  CPU, which was most of a 1 ms "renderer CPU regress". Find such a regress with in-run toggles and a
  per-step CPU profile (no glFinish), each feature off ~12 s in turn with the baseline repeated, and
  read the post's own CPU line, not the total (the total swings +-0.5 ms with other games on the
  machine). Fixes that helped: skip models whose own motion on screen is under ~0.03 px (every bone
  compared with last frame's after the camera's move is taken out, a rotation column's change counted
  at 2 m from the bone), send a model's draws on the same buffers as one glMultiDrawElements, upload
  only the moving models' bones (packed, orphaned), and set `glUniformBlockBinding` and locations once
  per program id. Setting them every frame cost more than the draws themselves. Time each stage
  (match / upload / draws) in the feature's own log line. Traps: animated NPCs and flags really do move
  (only ~7 of 60 models are still), and props whose skeleton count is a placeholder (OpenGOAL's
  merc_replacement gives a joint-less glb `max_bones` 100) carry garbage spare slots that look like
  motion. Bones past the end of the list count as "spare, stop" rather than "moved".
- **Split the post's CPU into named steps before guessing** (a static accumulator, `mark("name")` at
  the top level of each block, sequential index, report every 5 s, only under a profile switch). The
  hot spots were single GL calls, not loops: 48 one-pixel `glReadPixels` into a PBO (exposure) cost
  0.23 ms; one nearest `glBlitFramebuffer` to an 8x6 target at the same pixel centers
  ((2x+1)w/16) plus one read cost 0.06 ms. A `glClear` of the w x h motion target cost 0.13-0.23 ms of
  CPU whatever the clear color, `glClearBufferfv`, or a second target in turn; making the target
  RGBA16F with a frame stamp in b (TAA trusts only this frame's stamp; one clear when the stamp wraps
  at 1024) dropped it with the same coverage. One `glDrawArrays` of a big program (SSAO with SSBOs and
  many samplers) costs ~0.19 ms of driver validation by itself: the next thing to attack.
- **Comparing against an old commit's build**: `git archive <old> | tar -x` into the scratchpad,
  configure Ninja + clang with the cached vcvars env, build `gk` at idle priority (~5 min on this
  laptop), junction the data folders (`out\jak3`, `decompiler_out\jak3_pal`, merc/texture
  replacements, `iso_data\jak3\*`) from the worktree, run with `--proj-path` = the archive. Turn
  the menu's auto quality off in both test configs: an old build without the pre-limiter flush sees
  ~16 ms GPU timers and drops passes, which changes its CPU too. Across separate runs the renderer
  CPU still swings +-0.5 ms with other games' load: only in-run toggles give sub-0.1 ms answers.
- **Placeholder skeleton sizes cost twice**: OpenGOAL's merc_replacement gives a joint-less glb
  `max_bones` 100, so every prop copy uploaded 101 matrices, and its spare slots held the previous
  model's matrices, which the motion-vector pass read as "moving". Count at load the highest bone
  index the model's vertices really use (every draw's indices + the mod vertices, all three `mats`,
  weight or not) and upload min(max_bones + 1, that). Spargus: still models 7 -> 39, motion draws
  ~55 -> ~20, bones 490 -> 100 KB a frame, motion CPU 0.17 -> 0.08 ms; picture diff = noise.
- **A big draw's CPU cost is deferred validation, not the draw**: issue it twice under a probe
  switch. The second identical draw cost < 0.005 ms, the first ~0.2 ms; a glFlush before it, skipping
  the blits that feed it, unbinding its SSBOs or a fixed FBO did not move it. Only fewer state
  changes between draws (fewer programs / bindings per frame) can reclaim it.
- **Old-vs-new build parity**: alternate the two builds run by run (A B, B A, ...), same spot, each
  ~70 s, and compare within pairs; drop pairs where another game on the GPU halves one side. Jak
  Enhanced: `(vsync #f)` alone stays at 60 (the game's `(fps 60)` limiter): `JAK_ENHANCED_UNCAPPED=1`
  uncaps. Result there: renderer CPU new 4.25 vs old 4.20 ms capped, 3.82 vs 3.87 uncapped, fps
  new >= old in every clean pair: the "regress" was mostly run-to-run noise plus 0.5 ms really fixed.

## Trees in the wind on a TIE renderer (lesson, Jak 3 Enhanced, Nov 2026)

- **Check the game's own wind moves anything before tuning it**: Jak 3's forest has 697 wind ties (whole small
  trees, bark + foliage) and none moved, even with the bend drawn x20. Prove it with a frame-pair diff (two shots
  0.7 s apart, share of pixels changed > 12) at gain 0 vs 20: identical. Then replace, don't amplify: add your own
  gust as a shear from the instance's foot (`mat[i].x += s * mat[i].y` for the 3 basis rows = x moves by s x height).
- Static TIE (trees baked into world-space vertices) has no instance origin. A per-vertex weight fits in the vertex's
  **padding** (tfrag3 PreloadedVertex had 2 spare bytes after `color_index`, already read by the u16x2 attribute):
  height above the plant's foot + a leaf bit. Foot = a **smooth field** (lowest swaying vertex within ~6 m, bilinear
  between 2 m cell centres): trunk and its leaves then get the same lean and never tear apart.
- Find what is drawn by which renderer before classifying: a weight debug view that also darkens everything with
  weight 0 showed the orange canopies kept their brightness: not static TIE at all, but wind ties. Log each level's
  cutout and wind-draw texture names once (Jak 3: only `fora-foliage`/`fora-bark`; Haven and Spargus have no TIE
  foliage, `wstd-canopy` is a stadium awning: keep "canopy" out of the leaf words).
- Motion has no still-frame proof: report the frame-pair change share (forest top: off 0.3-0.8 %, on 1-2 %) and the
  debug view; the vertex cost was below the GPU-time noise.
- Frame pairs fail when the game's idle camera drifts (desert: 10-16 % "change" with the wind off). Paint the
  **displacement itself** instead (a debug value that colours each vertex by how far the sway moved it, red = 30 cm),
  new vs old and calm vs storm in one run: one still shot per variant proves "trunk still, fronds move".
- Palm-like sway: a lean by height moves the trunk as much as the fronds. Store each leaf vertex's **reach** = distance
  to the nearest trunk point of its plant (trunk vertices thinned to 0.5 m, 3D hash of 2 m cells, growing shells
  with an early out: 90 ms for 40k leaf / 94k trunk verts), and swing it by reach; the trunk gets only a tiny lean.
  Plants with no trunk (planters, hanging vines: their "foot" is their lowest tip) need a reach cap, or they swing
  from the wrong end. Classify the trunk strictly (trunk/bark/root): a palm's crown and frond stems (`des-palm-top`)
  must swing with the blades or the blades tear off a still stem (the weight view showed green midribs on blue
  fronds). For instanced wind trees use the distance from the instance's axis, and turn the world wind into the
  instance's own axes before its matrix. Pack two fields in a spare u16 (7-bit height in dm + 8-bit reach) rather
  than growing the vertex.
- Check what draws a tree in each area before tuning (Jak 3: desert palms static TIE; Spargus palms a static TIE
  trunk under a wind-tie crown whose origin sits up in the crown; Haven trees wind ties). A uniform on a program
  shared by two renderers (tfrag and TIE) keeps whatever the last one set: set it in every renderer that uses it.
## Vanilla A/B in one run, measuring detail, finding what a surface is (lesson, Jak 3 Enhanced, Nov 2026)

- Put a "show the game's own picture" switch in the composite (Jak Enhanced: `tune_raw_view` 1 full, 2 right
  half). Then you can compare against vanilla at the same spot and hour without a second boot. Arena 19h:
  the wall "too dark beside the light column" measured 43-50 vs the game's 61-71, but the far wall was
  46 vs 63 too. The whole room sat at the dusk floor's 0.7x, so it was the deliberate dark look and not
  a local hole.
- Mean luma can't measure a detail term that adds and subtracts. Use the mean |dx| between neighbouring
  pixels (high frequency) or the std over the region. A cavity term on rocky ground: mean 106.2 -> 106.6
  (looked like "no effect"), hf 1.73 -> 2.01 (+17%).
- To find what a surface is, paint the material classes by tag length in the composite (sand 0.9 red, rock
  0.75 green, plain/wall 1.0 blue, the rest grey). Do this before guessing texture names. The desert-start
  "flat slab" turned out to be rocky ground (0.6, wascity-ground-01), not hfrag and not a cave floor. The
  guessed retag changed the material counts but not one pixel there. `JAK_ENHANCED_MATERIAL_NAMES=1` logs
  every texture's class per level. It also turned up wascity-stain-window-01, a streak decal that had been
  tagged as a window pane.
- Haven port 22h from ctyport-start: 0 lamp-tag pixels, ~3 window-pane pixels. The glossy pixels on the
  far quay are marble facades (city-port-green/dark-marble). Lit-window or lamp tags can't light the far
  city from there: that needs another source.
- A shader hot reload that catches a file between two edits fails ("enh_sun_half failed, keeping the old
  one") and recovers at the next save. Wait for the "reloaded" log line after your last edit before you
  shoot. A composite reload at 640x360 took 19-28 s, not 12.
- Far-quay pale band, follow-up: from ctyport-start at 17h it doesn't show (hits reach the quay's foot,
  only a 1-2 px miss line). A wider first-pixel thickness on Hi-Z (one pixel's ray span) moved misses
  within noise (381-411 vs 399-407), so it was dropped. The band depends on the camera spot: record the
  exact spot (teleport) with every water glitch.

## PowerShell pixel scripts: parameters are case-insensitive (trap)

- `param([int]$X)` and a loop `for ($x = $X; ...)` are the same variable: the loop overwrites the
  parameter and never ends (GetPixel out of range, 58 MB of errors in a background task). Name loop
  variables differently, or do pixel statistics in Python + numpy (`python -I`), which also takes
  milliseconds instead of minutes.

## Dense grass by ground class (lesson, Jak 3 Enhanced, Nov 2026)

- Find grassy floor from the level itself: floor textures named grass/moss/lawn/meadow/turf (or green on average and
  not named rock/dirt/path/...), sampled on the **highest tfrag floor** every 2 m. Skip tie triangles there: in a
  forest the tree canopies and rock tops are the highest floor and hide two thirds of the grass (20.7k -> 50.7k m2).
  Then drop spots with anything 0.15-3 m above (rock, roots, ledge), so blades never poke through.
- Cut the grassy area into aligned 64 m squares (one blade field each, the existing zone renderer unchanged), lush
  mask box-blurred ~2 m so edges thin out; hang them on the nearest shrub tree for its time-of-day light. Several
  fields per tree need a list on the tree's field (a holder with n = 0 when the tree has none of its own).
- Colour: never the painted meadow green on a game floor (it read as a green carpet over an autumn forest). A texture's
  mean alone is not the floor's tone either: the same `fora-grass` reads olive in one spot and bright orange in
  another, its tfrag vertex colours are grey (22-38), so the hue difference comes from the post lighting. Per-spot
  colour (texture mean x vertex colour / host light, packed 8+8+8 bits in a float channel, read with texelFetch) plus
  a gain/saturation tune matched the orange spots; keep it behind a switch until the colour comes from the floor as
  drawn. Measure tone with region means of A/B shots (floor 79,51,15 vs blades 60,33,11), not by eye.
- GPU timings from a shared machine (other test instances) swing 6-15 ms between identical variants: interleave
  off/on several times and report ranges, or use per-pass timers.
- **Why the floor's tone differed from its texture: a blended layer drawn later.** Jak 3 draws each level's
  NORMAL tfrag, then tie, then shrub, then the TRANS ("alpha") tfrag. The forest's olive floor is the orange
  `fora-grass` under a translucent TRANS layer. Grass drawn with the shrubs hid that layer, so the blades came out
  orange. Found in one run with the composite's raw view (`tune_raw_view` 1): before the post, the blades
  already differed from the floor. With `tune_ao_view` 1, SSAO over dense grass showed 146 -> 108.
  Fix: queue the ground-class fields and draw them from the TRANS tfrag renderer, using an RAII guard at the top
  of `TFragment::render` so every early return still flushes. Rebind the shrub tree's time-of-day 1D texture,
  which you save with `glGetIntegerv(GL_TEXTURE_BINDING_1D)` on unit 10 when you queue the field.
  Then blit the frame so far (color mipmapped RGBA16F, DEPTH24_STENCIL8, normals) and have each blade read the
  floor under its foot in the vertex shader. Accept the sample only where the scene depth lies between the depths
  of foot ± 1 m along the view ray. For feet just off the screen edge, clamp to the edge. Undo the frag's foliage
  desaturation. Blades vs floor went from 0.64/0.56/0.45 to 0.98/0.97 (G/R equal) at both spots. The cost could
  not be measured: 60 fps either way.
- When the light drifts during a run (hour moving, clouds), put an off shot before and after every variant and
  compare each variant with the mean of its two neighbours. Name the off shots o1..oN, or each capture
  overwrites the last one.
- **The blended layer is also the path map**: the forest's veil over `fora-grass` is `fora-dirt` (TRANS tfrag),
  and its vertex alpha (0..128, spread evenly over the floor) says how much dirt shows. Read the TRANS layer
  a few cm over each grassy spot (with its tfrag time-of-day colours, channel 3 = alpha) and thin the grass
  from alpha 40 to 90: paths and their leaf litter stay bare instead of a meadow over them (blades vs floor
  0.84 -> 0.96 on a leafy path). Also skip spots under the level's WATER tfrag (a grassy pond bed).
- Far blades read brighter than the floor (+14% at 50-80 m): from the side the tips cover the darker feet.
  Fade the tip gain to 0.8x over 15-60 m; a smaller colour mip at range changed nothing.
- In Jak 3 only the forest has a grassy floor texture (Haven ctygenb, desert, Spargus: 0 m2), so "dense grass
  in meadows/desert edges" means the forest there. Check the per-level m2 log before planning other areas.

## Scenery LOD by size, not one distance (lesson, Jak 3 Enhanced, Nov 2026)

- A far-version + impostor chain that swaps every copy at the same distance wastes most triangles on small
  things: desert-start drew 4.6M scenery triangles, mostly 0.4-0.7 m pebble heaps of 1600-4000 triangles,
  a few pixels tall at 60 m. Scale each copy's swap distance by its bounding radius below ~2 m (min 0.3x):
  4.6M -> 1.65M triangles, +5-10% fps at 640x360 uncapped, same look in a 2x crop. Count first: a test log
  of copies and triangles per version and per batch (with radius) finds this in one run.
- Keep hot test switches in the draw loop (no scenery / skip a version by mask / log): they turn "what does
  this cost" into one interleaved run. Read cost as GPU ms minus the post-pass total per 5 s window; at
  1600x900 the post dominates, so vertex savings show best at a small resolution uncapped.
- After sizing the swaps, look again at the copies an exception keeps detailed: tilted stones (whose
  impostor would show what the ground hides) held their far version to 250 m, 1190 copies = 1.28M of
  2.5M triangles at one cliff. Make a coarse version at load (meshopt_simplify of the far version to
  15%, sloppy as fallback, keep only used vertices, share the texture by key) and dither far -> coarse
  -> impostor: same look at noise level, no new asset files. Skip cutouts (blades/leaves die).
- When the GPU is shared with other test instances, use medians of (GPU - post) over 7-10 alternations;
  single 5 s windows swung 2-7 ms. Whole Jak 3 desert scenery after this: 0.63 ms at 640x360, its
  8000 impostors 0.16 ms, so cluster impostors were not worth building.
- A test log keyed on "every N draws" with several trees drawn per frame always lands on the same tree
  (N even): log every tree drawn in the frame a timer fires instead.

## Flat band under the horizon on far water (lesson, Jak 3 Enhanced, Nov 2026)

- A screen-space env reflection that lifts every reflected ray to a fixed minimum rise (0.03, to keep
  ripples tilted toward the eye from seeing the sea) makes the last rows under the horizon all sample ONE
  sky pixel: a flat band with no ripples (luma std 1.4 vs the game's ~6). Debug the env sample's screen y per
  row: constant = this. Make the floor follow the calm mirror ray: `min(0.03, 0.5 * rise_of_calm_ray + 0.002)`.
- Read such bands numerically, not by eye: row means and std over a column strip of each debug view.
  A debug value that comes out "graded mush" equal to the normal picture means the shader had not reloaded yet.

## Variable rate shading for an uber composite (lesson, Jak 3 Enhanced, Nov 2026)

- When an uber composite's cost is "base cost spread over every pixel" (no block worth splitting),
  shade fewer pixels: `GL_NV_shading_rate_image` (NVIDIA Turing+, functions via
  `SDL_GL_GetProcAddress`, `SDL_GL_ExtensionSupported`) works on a fullscreen pass too. Enable it
  only around that one draw (`glShadingRateImagePaletteNV` once, `glShadingRateImageBarrierNV`,
  `glBindShadingRateImageNV`, `glEnable(GL_SHADING_RATE_IMAGE_NV)`); the rate image is an immutable
  `GL_R8UI` texture (glTexStorage2D), one texel per 16x16 pixels. Force all 2x2 first for the upper
  bound: Jak Enhanced's composite 13.07 -> 3.70 ms at 2560x1600 (linear in shaded pixels).
- Pick the rate per tile with a compute pass (one 8x8 workgroup per tile, each thread a 2x2 quad,
  shared atomics; 0.15 ms at 2560x1600, 0.02 at 640x360): luma steps in sqrt space of this frame's
  input picture (max step > 0.1 = edge, mean step > 0.01 = texture) and of LAST frame's finished
  picture (the TAA history: the composite's own shadows/AO detail), the latter's edges dilated over
  the 3x3 tiles around (motion). Per axis -> 1x1 / 2x1 / 1x2 / 2x2. A max-step-only test (0.02)
  left 87 % of tiles at full rate (every textured tile has one step); mean + max kept 60 % coarse.
- Result: composite 12.97 -> 7.46 ms, 42 -> 55 fps; full-size frames equal within TAA noise. A
  looser texture threshold (0.02) saved 0.2 ms more but softened ground speckle at 2x zoom.
- Judge it at the real size: a 640x360 window shrinks 2x2 blocks to nothing. Dump the frame at
  internal size after the TAA (`glReadPixels` GL_FLOAT once, a tuning counter triggers it) and
  compare 2x NEAREST crops; a debug switch that draws coarse tiles as 4x4 shows where it applies.
- Any GPU readback of statistics (tile counts) waits for the frame before: test switch only.

## Shadow maps for local lamps in a post composite (lesson, Jak 3 Enhanced, Nov 2026)

- One `GL_TEXTURE_CUBE_MAP_ARRAY` (DEPTH32F, 512², 6 layers per slot, 4 slots) read as
  `samplerCubeArrayShadow`; render each face with `glFramebufferTextureLayer(slot*6+face)` and GL's
  cube convention (+X/-X/+Z/-Z up (0,-1,0), +Y up (0,0,1), -Y up (0,0,-1), lookAt + 90° perspective).
  The lookup reference from the direction alone: `zf = max(|d.x|,|d.y|,|d.z|)`,
  `ref = 0.5*((f+n)/(f-n) - 2fn/((f-n)*zf)) + 0.5`; normal offset ~1.5 texels (`2*zf/res` each).
- Reuse the sun map's static caster list (level geometry in world space) and its character replay
  (merc bones): only the matrix changes. Draw a lamp's static part once, two faces a frame, and keep it;
  per frame copy back (`glCopyImageSubData`) and redraw characters only in the faces that hold a
  character now or held one last frame. Copying every cube every frame cost more than the draws.
- Near plane ~0.5 m: the game's light sits inside its own lamp housing, which otherwise blacks out the cube.
- Only lamps that stay put get a map (same place ±2 cm for ~30 frames): some "lamps" follow Jak or the
  camera and would redraw their static faces every frame. Give lamps that already own a map priority
  among the strongest N+2, or the slots thrash as the score order shifts while the camera turns.
- Limit characters to ~12 m from the lamp: big town lamps reach 45 m and took every NPC (700 draws).
- The light list is built in the composite's setup, after the passes: keep last frame's list in world
  space for this frame's pass, and match slots back to this frame's light indices by place.
- Measured at Haven's port 21h: 4 lamps, 0.10 ms GPU, 0.09 ms CPU; Jak and Daxter's real shape on the pier
  instead of the depth march's blur. Windows `#define far`: never name a member `far`.
- "Still" means near where the light was **first** seen (~0.5 m), not 2 cm from last frame: fire lights
  jitter ~20 cm with the flame every second or so, lost their maps and re-took slots (6-9 cube refills per
  5 s with the camera still). Keep the map at that first place and match lights to slots with the same
  tolerance. Log refills and new slots per 300 frames: a per-frame sample ("0 static faces") hid the churn.
- Rank a lamp that has its map a couple of places higher instead of a hard top-N+2 rule, and draw the
  characters near the camera into any lamp whose reach they're in (Jak under a far brazier), not only
  those near the lamp. Skip the whole pass where the composite won't read it (lights' shadows off in
  lower presets). Default on after 4 spots (port, Spargus, temple, slums): 0.05-0.2 ms GPU+CPU each.
- **Give every shadow-casting lamp a map, not the "strongest" 4**: the light list's order isn't what
  the player looks at. In the temple courtyard the braziers in view ranked 5th-8th, behind lamps up
  the stairs, so they kept the 3 m depth march and washed the wall flat; with 8 slots the wall's arches
  shade their light. The cost hardly moved (static faces are cached; only faces with characters are
  redrawn). Size the cube array to the setting (6 MB per 512² depth cube, x2 for static + live), pass
  the composite a slot per light (not a light per slot), and merge two lights at one place into one map
  (Spargus lamps come as pairs). Redraw the kept faces when the near plane changes.
- Telling a new shadow from flame flicker in A/B shots: take A/B/A/B in one run and diff the averages
  (signed, x6); a per-slot debug view (`dbg_slot`: only that map's shadow in red) names the lamp, and
  logging the camera position puts the slots' places in context.

## Made-up night windows, backlight gates (lesson, Jak 3 Enhanced, Nov 2026)

- **A far city with no window textures**: Haven's quay across the harbour is the port's own metal walls, and the
  skyline level's low-res walls have windows only as a few painted texels. Tag lists found 0 pixels there (a tag
  debug view in one boot proves it before any tuning). What worked: a window grid on the wall's own plane in world
  space (u = position along the horizontal tangent of the G-buffer normal, v = height; storeys 3.5 m), a hash per
  cell (plus the plane's offset, so walls differ) picks ~22% lit, vertical faces only, past ~70 m in the city
  (near walls keep their texture). Box-filter the pulse train over the pixel's `fwidth` footprint (integral of the
  pulse: `floor(x)*(hi-lo) + clamp(fract(x)-lo, 0, hi-lo)`), and past half a cell use the rooms' mean: no sparkle.
  Compute `fwidth` at the top of main (uniform control flow). Far-band luma +8%, frame mean +3%, cost in noise.
- **Gate it per city**: on Spargus' round adobe towers the same grid became horizontal stripes over everything
  (curved walls, cliffs): a C++ flag from the level name (Haven only) as a uniform.
- **A new material tag that must not change the day**: write it as a spare normal length (0.1, under the lamps'
  0.2), and right after the composite reads the length, remap it back to the plain-scenery value, so every other
  test sees what it saw before; keep metal classes out (the tag forces the plain alpha).
- **Backlit foliage: don't gate by the composite's `sun_lit`** if it is N.L-based: it is 0 on exactly the faces
  that are lit through. Sample the shadow map ~0.6 m toward the sun instead (past the blades), so a tree's shade
  still stops it. A debug view with two colours (weight vs "toward the sun but held back") tells which gate kills
  it; an orbiting camera (Jak Enhanced `JAK_ENHANCED_PLAYER_TEST=orbit`) plus 8-frame bursts counted by colour finds
  sun-facing views without screenshots to look at. A shaded forest gave almost no lit-through pixels: prove it on
  an open lawn at a low sun.

## Soft ceilings that ignore the gain, held flashes, lightning as a light (lesson, Jak 3 Enhanced, Nov 2026)

- **A roll-off `x*k / (1 + a*x*k)` tends to 1/a for a big x whatever k is**: halving an explosion flash's gain
  at night changed a blast's peak by ~10% (mean 95 -> 86 only after the fix). Scale the ceiling with the gain
  (`/ (1 + a*x*k/g)`), then night 0.5 halved the near-white area (5.2% -> 2.3% of pixels > 200).
- **Hold a short effect lit for A/B**: a 0.5 s flash is caught by chance in timed captures (5 shots, 0-2 hits).
  A test that spawns one more often than it lives (blast every 0.25 s) gives a steady state to compare.
- A gain that changes nothing (day flash x1..x3 within 1%) means the limit is elsewhere (grade, exposure,
  roll-offs downstream): stop tuning it and look at the term in a debug view.
- **Lightning that lights the scene**: the sky flash after the grade only lifted the ground faintly. A short
  cold light from the bolt's azimuth (high) plus a sky-dome share, by the surface's own colour, times the
  sky map's "open" (no flash under roofs): port 22h lower half 35-38 -> 48 at the bolt's peak. Hold the bolt
  at its peak for shots (a test env that pins its age).
- **Tag TIE tree leaves without new data**: their per-vertex flutter flag (wind weights) already marks
  leaves; pass it vertex -> fragment and write a spare normal length (0.675), mapped back to plain right
  after the composite reads it, so only the new effect (backlight) sees it.
- **Sun ahead without an orbit camera**: keep Jak idle (fixed camera) and switch the hour in one run with a
  menu script (7h then 18h, each repeated every 15 s): one of them puts the sun in front; A/B on/off at each.
- **A gain that changes nothing is often flattened downstream**: a day blast flash x1/x2/x3 left the noon frame
  within 1%. A debug view of the term alone (magenta) proved it reached the shader; the highlight squeeze
  further down (luma knee 0.7, then 0.85) flattened it on bright sand. The same light added again just before
  the final shoulder read at once (frame mean +8..+20). Bisect with "show the term alone" and "add it again at
  the end" before tuning its gain.
- **Short effects A/B**: a 0.6 s flash sampled by timed shots lands in half of them, so variants compare noise.
  Repeat the effect faster than it fades (blast test every 0.3 s): a steady state that every variant sees.
- **Wet ground reads flat when it only darkens**: soaked sand/stone is deeper in color. Mix toward c*c scaled
  back to c's luma: saturation up (desert rain 29 -> 39), brightness unchanged (keeps a deliberate dark look).

## "Blurry lamps" = a post effect redrawing the glow, not the glow (lesson, Jak 3 Enhanced, Nov 2026)

- Night lamps read as big soft yellow discs with no core (Haven port, 22h). The game's glow sprites were
  fine: the composite's raw view (`tune_raw_view 1`) showed small crisp points. The culprit was the
  "beacons" (far glows past 40 m redrawn as points so they don't vanish): a gaussian as wide as the game's
  glow, in its hue normalized to peak (never white), plus a 5-11 px halo. Fix: core 0.45x, halo reach 0.5x and
  gain 0.12, the middle mixed toward white (`tune_beacon_hot 0.7`). Night only, so day is untouched.
- Method that found it in ~4 one-run A/Bs: raw view vs composite first (is it the game or us?), then a
  kill switch per suspect as a tuning key. Bloom, VRS, shoulder and fx switches looked identical.
- Moving lights (flitters) are fine test subjects if each variant is a strip crop of a wide band,
  stacked into one montage image: one screenshot to look at for 5 variants.
- A test gk window that pops up while the user plays can get closed (shutdown reason 2, twice in ~3 min):
  do launch + all captures in one command; `-Minimized` captures come back 640x480 only.

## Flat, washed-out noon (lesson, Jak 3 Enhanced desert, Nov 2026)

- Look at the luma percentiles per hour before touching the grade: the flat noon had p5..p95 = 80..170
  of 255 (no darks at all), the hours that looked good 30..150. Missing darks are a light problem
  (direction), not a curve problem.
- A key light at 65 degrees coming from behind the view gives no cast shadows and no shaded faces. Lower it
  (48) and hold it to one bearing through the midday, from the side of the views that matter: the short
  way round from the sun's own bearing, by the same eased midday factor as the height. The bearing that
  kept the spawn area out of a wall's shadow was found by sweeping a yaw tune in one run (4 shots).
- When hour looks were stretched ("the morning's look lasts through noon"), check which hour-keyed steps
  died with it: the high sun's stop-down was keyed to a `noon` factor that had become 0 all day, so the
  sand sat on the highlight shoulder: one pale tone. A tint added before a shoulder that pulls
  near-whites to a fixed color changes nothing: get the surface under the shoulder first (exposure).
- A change that "does nothing" on one surface: paint the gate (tag and factor) in debug colors once,
  then walk the later steps (shoulder, saturation caps against the game's own color, leveling).
- No spare uniform slots: carry a new 0..1 factor in an unused component of an existing vec4, and test
  the used components (`.xyz != vec3(0)`) where the whole vector was a skip test.
- Hot-reload traps while shooting: a big shader takes ~20 s to recompile (the frame stalls: wait before
  the shot), a "set hour" switch that fires on change must be re-armed (the clock runs on: alternate a
  tiny epsilon), and two writes of a polled file within a second can be missed.
- The evening sky and the night can be random per run (red sunset, night kind): pin them or say so,
  before reading a 19h/22h difference as a regression.

## One black frame at every resolution change, and a probe that finds it (lesson, Jak 3 Enhanced, Nov 2026)

- "A black frame now and then" (the world black under the sky, HUD fine): read the **player's own log**
  first (the installed game's `data\log`, not the dev tree's). Every flash matched an `FBO Setup` line:
  the auto quality changing the render scale, twice within seconds right after a save load.
- Cause: passes that make their textures again on a size change **in the middle of another pass's
  setup** (`glBindTexture(GL_TEXTURE_2D, tex)` ... `glBindTexture(GL_TEXTURE_2D, 0)` on the active unit).
  The unit was 0, where the composite had just bound the scene: that frame's composite sampled nothing,
  only what it computes itself showed (sky, glows, fog). The same pattern took the depth away from the
  AO and GI passes for a frame (two through their histories). Fix: an RAII guard that saves and restores
  `GL_TEXTURE_BINDING_2D` around every allocation block, and the main input bound again right before
  the big draw. Rule: a block that allocates leaves the bindings as it found them; never "unbind to be
  tidy" inside a pass.
- Finding it without screenshots: a frame probe behind a tuning flag. Each stage (scene copy, post
  result, finished frame, window back buffer before the swap) blitted to 8x8, read through pixel buffers
  two swaps later, mean luma and share of black samples per stage; rows logged around one-frame dips
  (darker than both neighbours; a drop that stays is a cut) and around noted events (render target made
  again, auto quality step, no display list). The first stage that goes dark names the pass (here:
  scene fine, post dark). A PNG dump of the noted frames tells what is missing: black geometry under an
  intact sky = the scene texture is gone, not exposure or NaN.
- Deterministic repro: a tuning switch that holds the auto quality level, stepped 4/5/4/3 every 2 s:
  10 of 10 changes dark before, 0 of 35 after.
- A display loop that swaps the window without drawing (the game is late with its frame) shows the
  frame from **two swaps ago** on Windows (the two buffers exchange): proven by matching the window's
  8x8 samples against the frames before. Draw the last finished frame again instead of swapping as is.
- A worktree's fix must be tested with its own gk and shaders: copy `out\build\Release\bin` of the
  worktree and pass `--proj-path <worktree>` (the dev launcher's `-Repo` still ran the main tree's).
  `bad allocation in loader_thread` at boot = other agents' games ate the RAM: wait for memory, relaunch.

## HD font icons: one colored glyph, no stacked shadows, sharper mip (lesson, Jak 3 Enhanced, Nov 2026)

- Font icons built from several glyphs (body, shine, letter, rim) each get the font's drop shadow: the
  inner glyphs' shadows draw dark rings inside the icon and a flat-grey rim glyph reads as a halo. Put
  the whole body in ONE spare (empty) font cell in its own RGB, draw it with the white color code
  (`~1L`, texture colors pass through), then only the letter on top: two glyphs, two shadows.
- Colored cells: average color by coverage (premultiplied) when downsampling the supersampled drawing,
  and give the transparent texels around the shape its edge color (dilate): bilinear and mipmaps mix
  RGB regardless of alpha, so white/black there becomes a fringe.
- HUD text is usually shown SMALLER than its HD texels: trilinear then blends the half-size mip and
  softens everything. A LOD bias (-0.6) for textures with an HD texel scale > 1 fixes it; draw at 8x
  so 4K never magnifies.
- Test overlay with no goalc running alongside (RAM): append the test draw code to a late GOAL file +
  a `define-extern` call in a per-frame hook, `(mi)`, stop goalc, boot gk; revert and `(mi)` again after.
## A character's dusk shadow as a pale strip down a slope (lesson, Jak 3 Enhanced, Nov 2026)

- Symptom: low sun, Jak on a slope turned from the sun, his shadow a long flat lavender strip lighter
  than the ground, hard parallel edges. Two causes stacked: (1) faces turned from the sun used a
  "look 2 m toward the sun" probe (meant for a mountain's shade) with four fixed taps, so a thin caster
  (a leg) printed a hard strip far down the slope; (2) the low-sun "shade never under X of the game's
  color" floor replaced that shade with the game's own hue, which was lighter than the post's lit ground.
- Fix: for faces turned from the sun only wide shade counts (4 taps on a ~0.9 m ring, rotated per
  pixel, all must be blocked); and every shade floor is capped by the same ground's lit luma
  (ratio kept from the shadow step, at least 30% darker). A floor that lifts shade must never cross
  the lit value: carry the shade/lit ratio through later grading steps.
- Debug-switch trap: `tune_shadow_dbg > 1.5` was already a full-screen view, so the stopped agent's
  "8 = old behavior" switch showed a debug picture. Check how a debug uniform is range-tested before
  giving it a new value (and fence the view range: `> 1.5 && < 7.5`).
- Worktree testing: the dev wrappers run the main tree's bin and `--proj-path` (a lane's build was never
  tested). Patch a copy: dev_bin `-From <wt>\out\build\Release\bin`, `--proj-path`/working dir/log dir
  = worktree, a private `JAK_ENHANCED_TUNE_FILE`; take instance locks atomically
  (`[IO.File]::Open(lock,'CreateNew')`): other lanes grabbed the same slot between check and write.
- Cost: none measurable (composite 3.54-3.56 ms both ways, alternated in one run).

## Splashes over a post-shaded sea: sprites by coverage, the warp mesh as water (lesson, Jak 3 Enhanced, Nov 2026)

- A "flat pale-blue hexagon" where Jak jumps in was not a sprite: it was the splash's ripple *mesh*
  (`skel-generic-ripples`, a manipy spawned by `spawn-ripples`, drawn in the warp bucket after the sprites).
  It redraws a bent copy of the game's own picture and writes depth a few cm over the sea, so a
  "decal on water: `max(ours, game)`" rule painted the game's lighter water as a flat polygon. Find it with a
  debug view of `|final scene - copy after the sprite buckets|` (red = drawn after the sprites), water and
  decal masks in g/b: one shot told mesh from sprites.
- Put the game's sprites over your own water instead of letting "brighter" pixels through: with copies
  before (T23) and after (T24) the sprite buckets and T24's alpha = 1 - blended coverage (frame alpha
  cleared to 1 first), `final = under * keep + (T24 - T23 * keep)`. Cap the coverage by the colour change
  (`keep >= 1 - 4 * max|T24 - T23|`): some sprites write an alpha that isn't their coverage and a quad that
  barely changed the picture let the game's water through as a hard rectangle.
- Keep that sprite layer out of the grade (subtract before, add back after at gain 1): in the grade a dark
  canal's lift turned the foam's streaks into one solid pink-white blob. Dim it like your own foam at dusk.
- The warp mesh also covers what stands in the water: under the surface it hid the sea's depth (the near
  sea's depth had been restored), so "something drawn after the sea covers it" fired and the mesh showed as a
  tan slab over Jak. Where the picture changed since the sprite copy and the depth is within ~3 m of the
  surface: keep it water, use the depth before the near sea as the bed, and read the picture from the
  pre-warp copy (refraction samples too).
- A jump-in ring without new uniforms: mark the player's path point where he stopped after falling > 5 m/s
  (w + 20 on the existing wake array); the shader only rings points at the water's height, so dry landings
  show nothing.
- Verify on a canal from the side (Haven `ctygenb-start`, teleport 6 m over Jak's swim spot) with a 12-frame
  burst per variant, the old path one tuning value away (`tune_water_dbg 35`): the splash lasts ~1 s and a
  single shot rarely lands on it. Jak grabbing a pool's ledge ignores the teleport: use open water.
- Dim at dusk only the foam: sprites the frame's alpha says were *blended* (coverage) plus pale, low-saturation
  ones (a splash's spray is additive and reaches past its disc). Coloured additive light over water (shots,
  flashes, eco, lamp glows, beams) goes back at gain 1. A "dim every sprite" version (kept as a debug value)
  showed the splash fine but put the whole sprite layer at risk; measure both on a shot before choosing.
- The copies around the sprite buckets stop at full night: fade the new path into the old rule with the
  day factor (smoothstep over its last ~8%), so a splash doesn't jump at the hand-over. Check with a pair
  at ~20.5h and 22h.
- The old "brighter game pixel shows through" rule turned a big blast lying over water into a flat white
  blob with a hard, jagged edge along the waterline (vanilla: soft). The coverage path fixes that too.
- Shooting in a test without a pad (Jak Enhanced): the save may have no guns, and a `-NoMi` goalc doesn't
  know `pad-buttons` (declare `*enhanced-pad-press*` / `*enhanced-pad-hold*` as `int`, R1 = #x800, D-pad
  right = #x20). Re-arm the "shoot" player test from the REPL instead: copy "shoot" into
  `*enhanced-player-test-buf*`, set `*enhanced-player-test*` to it and `*enhanced-player-test-frames*` to 585:
  it grants the Peacemaker with full ammo, takes it out and fires every 0.5 s. Ammo is 10: re-arm per
  variant. Measure the glow as luma above the per-pixel median of all frames at that hour (the shot moves,
  so the median is the background). Jak auto-aims, so pick the spot by where he ends up aiming (Haven
  port dock at `ctyport-start`: shots fly over the harbour).
- Start the dev goalc on its own (`-NoMi`, no `-Eval`) after the level has loaded, then eval: an `-Eval` as the
  first call on a fresh gk hung for minutes on `(lt)` twice.

## Pale polygons ringing flat rock patches on sand (lesson, Jak 3 Enhanced desert, Nov 2026)

- Symptom: at golden hour, flat rock patches lying on the dunes get a pale, hard-edged hexagon-like rim,
  lighter than both rock and sand. In vanilla it is invisible: the patches' rims are vertex-painted
  to match the sand.
- Cause: the per-material post grade. The rim pixels carry the rock class tag, so they get the rock
  grade (grey-slab lift, rock exposure, sun relight, saturation cap) while the sand next to them gets
  the sand grade. Pixels with the same raw colour come out ~1.7x apart.
- Fix: decide "rock that is really sand" in the level shader, and send a sub-range of the class tag
  (rock 0.75 + 0.07 * weight). The composite reads it back as a weight and mixes each rock step with
  the input, with no new uniforms. The weight is the product of three factors:
  - height over the ground: sample the terrain renderer's height grid, handed to the other shader by
    the C++ each frame, together with the frame index so it is never stale;
  - facing up;
  - baked light compared with the terrain's mean time-of-day light. The rims are lit like the sand
    (ratio ~0.7-1.1). The patches' dark middles are ~0.5, so they keep the rock grade.
- Trap: a geometry-only weight also flattens the dark middles into dull ellipses, because the rock
  lift was what made them read. Check the ratio's scale too: the vertex colour is often stored 2x.
  Measure it with a debug view (R = ratio, G = texture luma) and sample pixels before picking
  thresholds.
- Second pass (the reviewer found pale wedges left on the sun-facing slopes): the real cause there was
  the game's *alpha-blended sand layer* painted over the rock. Blended draws did not write the normal
  target, so those pixels kept the rock tag underneath. Fix: let blended sand-class draws blend their
  normal and tag into the normal target by their coverage (rgb only, keep the class alpha), with an
  alpha window [lo, hi] as the switch; widen the composite's tag window to the blended values. Check
  with a "blended draws by class" debug view before tuning thresholds any further.
- The thin dark line along a ledge edge, same patches: rim normals leaned out over the edge, crossed
  the view plane when seen almost edge-on, and the composite's "flip toward the camera" turned them
  downward. Keep the written normal on its face's seen side in the level shader (switch to 0 = old).
- Verify with the user's framing, low sun *and* noon, a zoomed crop plus one wide shot (mountains
  unchanged), and off / previous / on / raw in one run.

## A zone look leaking into a town: bisect the grade, test on the real preset (lesson, Jak 3 Enhanced, Nov 2026)

- Spargus at noon read orange (ground sat 0.45) because the town sits in the desert zone: the desert's all-day
  morning look, its midday tan and its area grade all applied. Holding back only the two suspected terms
  (look, tan) got 0.40; a live bisect found the area grade (gain/lift hue + warm split) the largest term left.
  Neutralize a grade's hue toward its channel mean (brightness kept) in C++ before the uniform, gated by a
  per-level eased factor: no new composite uniforms. Result 0.34, warm tan, shadows intact, cost 0.
- Bisect without rebuilds: a script rewrites the composite with `#define X_<name> (<uniform> * k)` and
  replaces each uniform's uses after its declaration, the shader hot reload picks it up, one shot per factor
  in the same run; restore the original in `finally`.
- Test on the user's preset: the Performance test preset (`JAK_ENHANCED_PRESET=3`) showed no orange at all
  (sat 0.21). Also pin the weather (`JAK_ENHANCED_WEATHER=0`): a sandstorm spell began mid-run and every
  later shot got darker, which looks like each variant "working".
- Python measuring scripts in a scratch dir: run with `-I` (a stray `inspect.py` there broke numpy), and
  downscale shots first when RAM is tight (games running).

## A tileable detail material in the level shaders (lesson, Jak 3 Enhanced desert sand, Nov 2026)

- Lay it in **world space** in the level shader (tfrag/TIE and the terrain's own shader), not in post: one
  RGBA picture (R G normal along world X/Z, B roughness offset, A AO), slopes added UDN-style to the level
  normal after the PBR map's, the game's texture keeps the color. Two layers (tile + a copy 2.7x bigger,
  turned 37 degrees, weights varied by a slow noise) hide the repeat; mips flatten it with distance, a
  5-45 m fade only saves the reads. Wrap the camera's part of the UV first (`fract(cam*s) + rel*s`): precision.
- Map it by texture name and class from a JSON (`contains`/`not` words + class), and log each match: in the
  Jak 3 desert only `des-sand-grass-01` (tfrag) matched; the open sand is the hfrag height field.
- **Check the test preset**: the agents' test config boots Performance, which turns PBR/relief (and the new
  material) off. The first A/B showed "no difference" because the picture was never even loaded (no load
  log line). Boot test runs with the preset the user plays (`JAK_ENHANCED_PRESET=2`).
- A shade term by the sun alone vanishes at noon (a sun overhead lights all small slopes alike): cap the
  light's height (~55 degrees) for the fine detail only. Shade with the bumped normal **projected back onto
  the base's tangent plane** (`n_det / dot(n_det, n_base) - n_base`): linear in the slopes, so the mean stays
  put; the plain `dot(n_det - n_base, L)` darkened the sand ~12% at 3x strength.
- Source art that is "nearly periodic" at half its size (measure `|a[:h-d]-a[d:]|` for d = h/2 against a
  small shift): crop the quarter as the tile, same texel size at a quarter of the file (2.9 MB -> 0.7 MB).
- One-run A/B: teleport spots and hours from the tuning file (`debug.tp`, `debug.hour`), but put a throwaway
  shot after every hour change: the sky and light still blend for several seconds and spoil the first shot.
  GPU ms with another test game on the same GPU is noise (±5 ms, auto quality moving): judge cost by fps held.
- Watch the commit charge before every boot, not once: a 5.6 GB test gk died with `bad allocation` when another
  agent's game grew after launch; wait for >= 8.5 GB free when two games share the laptop.
## Surface detail that changes as you walk: measure by distance band, fix the mips and the clamps (lesson, Jak 3 Enhanced desert, Nov 2026)

- Symptom: rock slabs a flat pale yellow far off, covered in black speckles close up. Measure it: mask the class
  (tag view), cut the frame into 40 px rows (rows ~ distance), and per row take ours/vanilla mean luma and
  high-frequency |dx| (`tune_raw_view` for vanilla in the same run). Close up 3.6-6.4x vanilla's detail, 20-40 m ~1x.
- Then turn each term off in the same frame (pbr.on 0, the grain's strength 0, ...): the guessed cause (the ground
  grain) was the smaller one; the normal maps' relief was most of it.
- Normal maps lose their slope to the mips (RMS 0.28 at mip 0, 0.18 at 2, 0.11 at 3, 0.055 at 4: a fifth by
  40 m), so near and far shade differently. Scale the tilt by the mip the anisotropic filter really reads
  (`lod = 0.5*log2(max(minor^2, major^2/256))`): softer at full size (x0.7), part of the loss given back
  farther ((lost)^0.6), the slope capped (~70 deg).
- A shade clamped at -0.5 x 1.6 turns a pit facing away from a low sun to a fifth of its light: roll the dark side
  off (`-k*(1-exp(s/k))`) instead of a hard clamp. Same for any procedural relief: take its slope over at least
  two pixels (`max(6 cm, 2*footprint)`), or each texel shades as a pit up close.
- Switches without new uniforms in a full uber-shader: the sign of an existing strength uniform (`< 0` = old path,
  `abs()` where it is used). Camera for repeatable A/B: after a teleport, a short left-stick push makes the
  camera trail Jak; never leave the right stick override at -1 after pulsing it (the last value sticks and the
  camera orbits): restart the game if it does.
- Follow-up (review): the first pass cut close-up detail by only 27%. To reach near/far <= ~1.5-2x it took a softer full-size
  relief (x0.5), a dark side capped at ~24%, the grain's dark side x0.4 and 0.7 of the near grade's darkening kept on the far
  colour. Walking toward one slab at noon (45/25/12/3 m, detail over vanilla's): 0.82/2.21/2.24/2.08x -> 0.76/1.27/1.20/1.18x.
- Verify with a walk-in, not one frame: teleport along a line to the same rock at ~45/25/12/3 m and measure the same masked
  pixels at each stop (tag view mask, view/raw ratios). Find a lit low-sun hour per spot: here 17h was in building shadow
  and 8:00 lit the slab's face.
- Turn cloud shadows off for A/B means (menu setting `cloud_shadows` in enhanced-settings.json, patched at launch). Moving
  cloud shade changed one slab's mean by 60% between two shots seconds apart. Hour changes between morning and noon take
  >15 s to settle: change the hour once and walk all distances, and repeat a view at the end to check that it settled.
- The tuning file is polled. Write it atomically (temp file + move), and wait for its "shaders.tune_x =" log line before
  shooting. Back-to-back writes a few seconds apart were dropped, and a stale view was shot under the wrong name.
- Prove an off switch by hot-swapping the pre-change shader file (git show <old>:path) and shooting the same frame. Off vs
  pre-change differed by about as much as two "new" shots differ from each other (mean |d| ~5 of 255).
- A rock that is darker close up at a low sun can be the sun shadow map, not the detail: `tune_shadow_dbg` 2 showed
  sun_lit ~0.02 on a face that vanilla lights.

## Explosions by day, evening palettes, switch bits, worktree test runs (lesson, Jak 3 Enhanced, Nov 2026)

- **A blast over noon sand clipped to a white blot**: a half see-through fireball at 2.2x emission plus the
  flash added again after the highlight squeeze pushed the bright sand past 1 and the shoulder took it white.
  By day: the fireball more opaque (body 0.5 -> 0.85), its hot core orange-yellow not cream, emission ~1.15,
  soot x1.4; the late flash adds only the room the pixel has left (up to 0.95 at its brightest channel) and
  the rest shifts the hue toward orange (luma's max kept). It reads by color and dark smoke, not brightness.
- **An evening palette per zone** costs no shader work: an optional `"evening"` look in the zone table, eased
  over the day's grade by the dusk factor x (1 - night) in C++ before the existing grade uniforms.
- **No spare uniform slots, several on/off switches**: pack them as bits in one unused vec4 component
  (`int(fog.w + 0.5) & 1`, `& 2`), each bit from its own tuning key on the CPU side.
- **Testing a worktree**: the stock dev launcher passes `--proj-path <main tree>`, so the worktree's shaders and
  data were never what ran. Launch gk with `--proj-path <worktree>`: its `local\tuning_i<n>.json` and `log\` are
  then the worktree's too.
- **`JAK_ENHANCED_MENU=<kind>:<value>` opens the menu** over every shot; queue test requests (frozen clock,
  hour, travel) through the timed menu script instead. Travel values hold commas? Use a continue point name.
- **PowerShell traps in a test driver**: a variable `$plan` assigned a hashtable is the `[string]$Plan`
  parameter (names are case-insensitive) and becomes "System.Collections.Hashtable" (no env, no steps); and
  `Select-String '^DONE'` is case-insensitive too: the game's "Done birth" lines matched (`-CaseSensitive`).
- **A sun disk drawn dark**: when the sky is brought under a highlight cap (scaled so its peak is 0.9, then half
  desaturated) the disk keeps only its hue and reads as a dark ochre disk on the paler sky. Exempt the disk and
  the aureole from the cap: mix them back toward a warm white, weighted by how much the cloud volume lets through
  (keep its transmittance in a variable before the clouds are composited) and by the sun's elevation.
- **A mist halo nobody saw** at a lamp-poor spot: test volume local lights where a torch is within ~10 m of the
  camera at night; a gain sweep (1-4) in one run shows gain 1 already reads and 2+ hides the character.
- **Never run a plain `cmake --build` in a worktree without the vcvars environment**: it re-configures, fails
  the compiler test (`undefined symbol: mainCRTStartup`) and leaves `build.ninja` pointing at a missing
  `rules.ninja`. Repair: load the cached vcvars env, delete `CMakeFiles/<cmake version>` and `CMakeCache.txt`,
  configure with `-G Ninja -DCMAKE_BUILD_TYPE=Release` and the explicit clang paths; a full rebuild follows.

## Effects meant for wheels on hover vehicles; GOAL tests in a worktree (lesson, Jak 3 Enhanced, Nov 2026)

- A post effect keyed on "driving" (dust plumes, wet-ground spray, ruts) must know whether the vehicle
  touches the ground. Jak 3: every piloted vehicle but the desert's `wvehicle` hovers (zoomers, hover
  cars, gunship, Hellcat); walk the process type's parents for `'wvehicle` and send a flag. The user's
  "white-blue blobs behind the zoomer in the rain" were wheel spray from the ride puffs, not rain.
- `dev_goalc.ps1 -Repo <worktree>` still compiles the MAIN tree (its project path is the git common dir):
  a worktree's GOAL change needs the worktree's own `goalc.exe --game jak3 --proj-path <wt> -p <free>
  --debug-port <free> -c "(mi)"` (no `--iso-path`: it makes goalc look for `iso_data/VAG` directly).
- A `-NoMi` dev goalc knows no types at all (`process`, `format`, `*target*` unknown): eval `(mi)` once
  (~75 s, main tree already built) and then `send-event`, `focus-test?` work. Put Jak on a zoomer with
  `(send-event *target* 'change-mode 'pilot #f 0 #f)` (0 = h-bike-a; the handler spawns and boards it).
  A/B the ride puffs standing still with `JAK_ENHANCED_PUFF_TEST=1` and the tuning switch.
## Puddles from the depth buffer, per-draw "no rain", flash shadows (lesson, Jak 3 Enhanced, Nov 2026)

- Puddles in noise read as random blotches. Put them where the ground is really lower: for each level
  wet pixel, project 12 points on two world-space rings (0.6 and 1.4 m) into the depth buffer, rebuild
  each hit and average its height over the pixel (skip hits that land more than half a radius from where
  they were asked: occluded; count steps over 25 cm as level: walls). About 1 cm of dip = full puddle.
  It finds the foot of steps and curbs, flagstone joints and real hollows; keep the noise only for ragged
  rims and the flooding in a downpour. +0.2 ms at 1280x720 (near 70 m only).
- No new uniforms, yet one model must skip an effect (rain on hover vehicles): pick it per draw in the
  renderer by model name (Jak 3: bikea/b/c, newbike, cara/b/c, hellcat, kg-robot-transport; Jak and
  Daxter only while the player flag says he pilots a hover vehicle), set an EXISTING per-draw uniform to an
  out-of-range value (enh_wet -1), and write a slightly different tag length in the normal target
  (0.36 vs 0.45; 8-bit normals keep +-0.004) so the composite can tell those pixels apart too.
- Lightning shadows: march the depth buffer toward the bolt's side of the sky only while the flash is on
  (weather2.w > 0.04): cost exists for ~0.4 s per bolt. A/B under JAK_ENHANCED_BOLT_TEST still flickers
  (sheet lightning is random, rain streaks move): judge with a debug view that paints the shadow mask.
- The composite's hot reload takes ~30 s: wait for the "enh_composite reloaded" log line before a shot.
  A `(mi)` eval through dev_goalc can die on a transport timeout (no result); run it in the background
  and check that a type-using eval works before relying on it.
## A "flat, blurry" surface under a remade texture: detail material by class (lesson, Jak 3 Enhanced desert, Nov 2026)

- Check what replaces the texture before tuning post: desert-start's slab (wascity-ground-01) had a smooth AI
  remade picture (1024, `texture_remade/_all`) while its PBR map (256) was still made from the old HD picture,
  so no relief matched the colors, and the composite's ground grain only shaded brightness. A remade picture
  needs its own PBR map, or a world-space detail material.
- The cheap fix: a second tileable detail material (normal/rough/AO) in the level shader, mapped by texture
  name + class in the JSON (the loader took only `"class": "sand"`; add the others). Make it from the same
  generated art the composite already uses for that ground, so color grain and relief feel alike.
- Keep its AO soft (min ~0.8) and the normal moderate: AO 0.3 x min 0.55 at 1.6 normal turned the cracks into
  black specks and the slab 10% darker. Result: high-frequency detail +26% noon / +30% low sun, mean -4..-7%.
- Live off switch without composite uniforms: a strength uniform in the level shader gated by class
  (`tune_detail_rock`), multiplied into the detail's per-pixel weight.
- Check the spot is lit at the test hour: at 16:30-18:30 the slab sits in the hill's shade (no change is right);
  8:00 lights it. A mid-run `ReadAllText`/`WriteAllText` with a relative path in PowerShell resolves against the
  process dir, not `cd`: it emptied a JSON once. Use absolute paths or the Edit tool.
## Shot ribbons that never drew, and reading by hue at noon (lesson, Jak 3 Enhanced, Nov 2026)

- **A hook added to a renderer with per-game paths must go in every path**: `enhanced_draw_shots` sat only in
  `Sprite3::render_jak1`; Jak 2/3 render through `render_jak2`, so the effect and its test switch never ran.
- **Then it was still invisible**: a custom shader copying the Jak 1 sprite projection. Jak 2/3's sprite camera
  gives **w < 0 in front** (`sprite3_3d.vert` negates the transform); the NDC math comes out the same, but with
  `xyz *= w` the clip w stays negative and the GPU clips every triangle. Pass a sign uniform (-1 for Jak 2/3).
  Prove "nothing draws" with a per-pixel max deviation from the burst's median (only the idle character moved).
- **Additive light disappears over pale sand by day** (red + sand clips to the sand's white). Blend premultiplied
  "over" with an alpha that is 0 at night and up to ~0.85 by day (`glBlendFuncSeparate(ONE, ONE_MINUS_SRC_ALPHA,
  ZERO, ONE)`, frame alpha untouched), slightly wider by day: it reads by hue, the night look is unchanged.
- **Test hooks fed from a tuning file must wait for a loaded level**: a teleport left in the file from the last
  run crashed gk during the boot's level load; gate them on "level up for N s" and keep the request pending.

## Load-in pop-in: re-enabling a level fade (lesson, Jak 3 Enhanced, Nov 2026)

- Before writing a new fade, grep for one that is already there and switched off (`bg.fade_in` was
  in the code at default 0, "suspected of smearing"). Find why it was turned off and fix that cause.
  Then turn it back on, rather than building a second mechanism.
- Restart a per-level fade only after a real absence of the level (here 30 frames). With a gap of 2
  frames, a level that skipped a few frames while a city loaded dithered in again and again, which
  read as a streaky far side. Log a "fades in" line per restart: one travel should log one line per
  level.
- The extra draw paths (instanced scenery, impostors, grass fields) need the same fade uniform.
  If they miss it, they pop in whole over the dithered ground. Use the same 4x4 dither so the pixels
  match. Objects that are not tied to a level (hand-placed) get their own gap fade, because a level
  loading nearby must not dither them away. The last tenth of their reach fades them out through the
  per-instance discard share instead of a hard cut.
- Test with a slow fade (6 s instead of 0.4) and `debug.travel` between areas in one run, so a
  2-second shot interval catches the fade. Measure on/off in 5 alternations: with a shared GPU,
  single 5 s windows swung 13-25 ms, and only the medians (16.0 vs 16.7) say "no cost".
- Watching a harness status file with `tail -f` from Git Bash locks it on Windows, and the
  PowerShell `Add-Content` writer died. Write with a retry (`[IO.File]::AppendAllText` in try/catch),
  or poll the task output instead of tailing.
- Game lights over a replaced sky at dusk and dawn (Jak Enhanced, Nov 2026): a keep rule weighted by the game's share of the sky (0 until full night) loses lights that are on before it (Jak 3 searchlights 19:00-7:00 vs a night ramp 19-21h). The day rule that puts the game's *pixel* back (sharp lines) turns additive light into dark slabs when the game's sky is still night-dark under our pale dawn sky. While the sun is low, add brighter-than-the-game's-sky light (minus the sprites, already kept elsewhere) instead of replacing the pixel; check a no-lights hour for diffs within the clouds' own frame noise. Gate faint sprite edges with a soft smoothstep, not by subtracting the edge level from the whole halo (that thins every halo's middle too).
- **Real traversal in automated runs, not teleports** (a reviewer rejects "debug.travel" as proof that streaming pop-in is fixed): drive pad 0 from the tuning file in the EE's pad read (`scePadRead`, after the real pad is copied): raw sticks/buttons (`debug.pad`) plus a waypoint follower (`debug.route` [x,z,...] m) that steers from the camera (forward = camera->player on the ground, right = the view matrix's x column, which in OpenGOAL points to the screen's LEFT: the first run turned the car away from its point). Cars' throttle is the X button's *pressure* (`abutton`), not its bit: set pressure 255 for held buttons. Stuck handling that made routes finish: on foot 70 deg off for 1.5 s plus a jump, in a car Square (brake = reverse) steering the other way. Log progress once a second and per point; the driver waits on log lines ("level X fades in", "route done") and shoots at +0/0.4/1.5/4 s. Routes that work in Jak 3: desert-start (Sand Shark, `debug.vehicle` 13) out to z 1760 m and back into the wasdoors garage at ~50 m/s (desertd/desertb/wasdoors/wascitya stream, each once); Haven ctyinda-start on foot via 940,951 > 963,1057 > 909,1082 > 861,1098 > 804,1166 (ctyport streams in near 870,1095). Spargus city is NOT walkable from the garage (an elevator, `wascity-elevator-door`); straight lines between 5 s position samples of a vehicle drive end in canals and walls, on-foot samples (30-50 m apart) are walkable.
- An `EnhancedTune` array key keeps the length of its built-in list (the file's extra values are dropped, logged as "tune key = first two"): give a variable-length key a long built-in list of sentinels (-1e9) and stop at the first one. `g_enhanced_camera.valid` is only true inside the render frame: from the EE thread test "trans was ever written" instead.
- Test-driver pitfalls (PowerShell): `Select-String 'DONE'` is case-insensitive and matches "step01.json done" (use `-CaseSensitive`); `if ($v.shots)` with `[0]` is false (a single 0); a driver that only checks its quit file between batches of steps runs every queued step: check it before each step.
- Showing a placed-object fade in a shot: the fade-in on return is clear at the game camera after a travel with `placed.fade_in` 3 and `bg.fade_in` 0 (only the placed objects dither: +0.3 s sparse dots, +1 s a third, +2 s two thirds, +4 s whole), crops x2.5 of the same box. The reach-edge fade at 400 m is a few pixels: widen the band temporarily (`placed.fade_edge` 1 = dithered from the camera out) and shoot from a held photo camera (`debug.photo` 1 + `debug.view`) 150 m from a boulder.
- **A procedural effect drawn before the grade is graded as scene** (Jak Enhanced explosions, Nov 2026): the fireball composited before the day's stop-down, highlight squeeze and desert grade came out the sand's own color, a "hollow red ring", while tuning its colors did nothing. Find it in one step: a global that copies the picture right after the effect and a debug switch that outputs it at the very end; if it is right there, the later stages are the bug. Emissive things (fire, flames, shots) go **after** the grade with the brightest channel held at 1 (hue kept); dust and smoke stay before it. Same for a sprite flame at night: put its hue back at the end, not only before the night grade.
- A ball effect clipped by the depth buffer is a thin slice where it meets the ground (seen from above: see-through middle). Thickness from the unclipped sphere, lifted to stand on the ground, plus a soft fade against scene depth.
- Transient effects (0.5 s): trigger them on a fixed period inside the game (`debug.blast_every`), grab a burst of window captures 100 ms apart for one period, rotate the list so the biggest frame-to-frame jump comes first, and read one contact sheet; ON, vanilla and hours in the same run via tuning keys (`debug.classic`, `debug.hour`). A `shaders.tune_*` key removed from the tuning file keeps its last value in the running game: always write the reset value explicitly. JSON fragments through bash -> PowerShell lose their quotes: pass a file.

## Puddle lattice from depth "dips", and test-run traps (lesson, Jak 3 Enhanced desert rain, Nov 2026)

- A ring-average height test calls any straight valley a dip: the foot of a mesh lying 12-25 cm over
  another (flat rock plates, sand-painted sheets over the dunes) and folds between flat triangles became
  straight puddle lines, a lattice of dark lines over open sand in rain. Fix: per opposite pair of ring
  samples take the bend `(dh_a + dh_b) / 2` (slope cancels) and use the smallest bend over the directions:
  water pools where the ground bends up every way. Keep a curb/gutter term (one side 5+ cm up, other level)
  only where meshes don't overlap (gated by the area's sand grade). Diagnose with a step-height debug view
  (max sample rise, 12 cm = full): the lines were 12+ cm steps nobody sees.
- Test runs: the stock test config showed no rain at all with `JAK_ENHANCED_WEATHER=2`; a copy of the
  user's `enhanced-settings.json` in a `-Config` dir (windowed display settings) rained. `debug.dump_frame`
  only saves with TAA on. Editing a hot-reloaded shader can crash the game mid-write ("couldn't open
  ...frag"): verify with `-NoShaderReload` once the edits are done. `JAK_ENHANCED_WEATHER_SCRIPT=0:2,200:0`
  gives rain then clear-after-rain in one run.

## Dust that glows like a light: coverage below the "not a light" mark (lesson, Jak 3 Enhanced Spargus, Nov 2026)

- Symptom: the game's tan dust puffs (citizens' `dirtpuff01`, `bigpuff`) glowed yellow over shaded
  ground at golden hour; a fix that darkened them by the hour did nothing at 18h (night factor ~1).
- Cause: the composite re-adds "light effects" (scene after sprites minus before) ungraded with a
  gain; blended dust is excluded by its coverage written into the copy's alpha, but the mark ramped
  from 0.03 to 0.25, so thin puffs and soft edges (alpha 0.05-0.2) still counted as light.
- Find it with the composite's debug view of the effects' weight (`tune_fx_debug` 2): dust should be
  black there. Fix = lower ramp (0.005..0.06), existing tunables only.
- Restrict "darken with the hour" to dust pictures by texture name, not by low saturation: splashes,
  foam, glints and eco blend the same way and must keep their color at night.
- Photo mode does not pause actors: compare A/B with counts on a debug mask over several alternating
  samples (before, after, before...), not pixel diffs of two animated frames.

## Steady shadow casters, and finding which shadow term draws an artifact (lesson, Jak 3 Enhanced Haven night, Nov 2026)

- Choosing N shadow-casting lights each frame by a raw score churns (Haven 22h walk: ~20 on/off per
  20 s). What made it steady (~0.5-2 per 20 s, no pops): an eased importance seen from a point ahead
  of the camera (velocity x ~1.5 s), a long dwell (5 s), a challenger needing 3x the weakest, ONE swap
  at a time with a budget (one every 3 s) and a slow fade, joins rate-limited too, and the lamp by the
  player joining free. Keep the old behaviour reachable by tunes so A/B runs in one game session.
- Debug views that ADD a tint scaled by the light's falloff (k^2) are invisible for far, bright
  lights: the artifact looked "not from the lamps". Show the term itself: keep the strongest value per
  pixel in a global and override the final color at the end of the shader (grey scene + red/green/blue).
- A binary screen-space march (return 1 at the first hit, coarse jittered steps) gives ragged shadow
  edges: shade each hit by its depth gap over the threshold (smoothstep), steps only mildly packed
  near the surface (t between u and u^2; u^2 alone doubles the far gaps and breaks long leg shadows).
- A "broken shadow at the feet" was not a shadow at all: Jak's own footprints. The game tags city
  paving "dirt", and a colour-based "sandy" test passed on brick under pink lamps, so every step left
  a dark sole. Before tuning shadow terms, upscale the user's crop 4x and count the shapes (foot-sized
  blobs 0.7 m apart = prints), and list every effect that draws near the player (prints, decals,
  contact blobs). A test switch that seeds the effect on demand proves it without finding the spot.
- Shadow casters among ~90 city lights: keep a caster's upload slot, rank by a decaying peak (blinking
  signs), never seat a light that ever moved (traffic), and define "near" as the pool the player stands
  in (distance < reach), not distance from the camera. Run A/B legs with a teleport reset before each,
  and format route numbers with the invariant culture (an Italian decimal comma split every point).
- Uniform budget: on a shader at NVIDIA's 1024 constant-register edge, ONE new float uniform fails the
  link (C6020) and the hot reload silently keeps the old program. Reuse an existing tune, and always
  grep the log for "failed, keeping the old one" after a reload before judging a screenshot.
- Lighting that cycles (signs, passing traffic) makes single screenshots lie: tile 4-6 shots taken
  seconds apart, alternating A and B, and compare within the same light phase.

## "Slow over the water at night" (lesson, Jak 3 Enhanced, Nov 2026)

- REAL CAUSE (found on the second pass, at the player's 2000x1250): the water pass ran the whole uber
  composite, its land code skipped at run time but still holding registers, so few water pixels ran at
  once: water pixels cost ~5x a dry pixel. A program with only the water in it (land-only conditions
  turned into compile-time constants with a macro, `WS_DRY false` / `WS_WET true`, so the compiler
  drops that code) took the pass 10.0 -> 4.4 ms with the camera low over the harbour, 52 -> 60 fps,
  same picture. When one pass of an uber shader serves a subset of pixels, compile a variant for it.
- Bisect a pass's per-pixel cost with run-time exits on its own pixels (`if (wet && dbg == k) return`):
  discard-all, exit after block A, exit after block B... At 960x540 under vsync this never showed:
  measure at the player's resolution (`JAK_ENHANCED_TEST_RES`) with `JAK_ENHANCED_PROFILE`.
- Laptop GPU drift: slot-to-slot readings swing 1-3 ms (even with `debug.gpu_burn`); single-loop skips
  that "saved 2 ms" in 5 s cycles were < 0.3 ms in an interleaved probe (1 s slots, A/B repeated 4x).
  A photo camera moved to a new spot streams levels for ~30 s: 5-10 fps readings that mean nothing.
- The first pass's findings below are true but small (~0.5 ms):
- Check the suspected cause before optimizing it. The bug report blamed the low camera. In Haven's harbor at
  22h (960x540) the composite took 4.3-4.8 ms whether the camera was 5 m, 1 m or 0.3 m above the water,
  because the water fills the frame at all three heights. Away from the water it took 3.3 ms. The cost
  grows with how much of the screen is water, times the per-pixel loops over lights. With the hover bike
  (2 headlights plus far glows) it reached 6.7 ms, and 2.2 ms of that was the light loops.
- On a lobe loop (`pow(nh, k)` columns of lamps and beacons), cull each light on `nh` before the pows and the
  shadow-map taps. Take the threshold from the exponent: `nh_c = exp(ln(eps / gain) / k)`, which is 0.9 for
  k 70 and 0.97 for k 220. Result: -0.6 to -0.8 ms with the same picture (A/B of 4-frame averages within noise).
  Most of the remaining cost is the per-light setup (normalize, dot) that comes before the test.
- Do not skip the screen-space fallback march where the Hi-Z ray already reached the screen's edge. The march's
  thicker hit test (it grows with step length) finds hits that Hi-Z rejects. By day this cut visible reflection
  in the near water (+13 luma in a corner, noise 1-4), and it only saved 0.16 ms.
- Measure with a probe that zeroes groups of uniforms (here `JAK_ENHANCED_COMPOSITE_OFF` plus a new
  `debug.composite_probe` n for each variant). It reports waited GPU ms for each group in one run. Watch for
  two traps: a debug switch that only changes the output after the work (`tune_water_dbg 3`) measures
  nothing, and zeroing a count like `spot_count` also removes the land loops that use it.

## Instanced grass and replaced trees: lessons (Jak Enhanced, 2026-12)

- **A grass border that is a straight line seen from above is a rule, not paint.** Hold a camera straight
  down over it and photograph with the grass on and off: the ground was one smooth slope, the grass ended on a
  dead straight diagonal = a height contour (the zone's "no grass below the water line" key, 12 m above the
  real pond). Three guesses (paint edge, another surface covering it, another zone taking it) cost three runs;
  a probe that logs the field's height, lushness and the floors along a line would have shown lushness 1 on
  both sides of the border in the first one. Fix a contour cut by thinning and shortening over a height band
  above the line, with a noise that moves the line.
- **Draw only the blades that can show.** Each blade already has its own reach (density fades with distance);
  a tile then needs only the blades whose reach passes the tile's nearest point. Order blades by reach, give
  each tile the smallest of a few fixed instance counts: -44% blades, same pixels; measure the time saved with nothing else on the GPU
  (compare with the wind frozen, against the difference of two shots of the same setting).
- **Timers on a shared GPU lie.** With other games rendering, one span read 2.8 ms for 172k blades and 0.9 ms
  for 310k in consecutive samples. Keep only samples taken at the frame rate the game has alone, and say so.
- **A tree is several protos.** Match parts to their trunk by touching boxes, level by level from all trunks
  at once (a palm's leaves are 12 m to the side and 26 m above the trunk's middle: distance from it matches a
  third of them). Check the count hidden against the count that exists (613 of 613).
- **Replacing an object by another of a different shape needs one reach for both.** The far crossfade that is
  invisible for a rock (model fades to the original at 240 m) shows a doubled, stippled tree: give the tree's
  model its far pictures' reach and hide its original as far, per object, not per level.
- A debug switch that hides the models but leaves the originals hidden (`scenery.test_dist 0`) is a good test
  that a thing on screen is a model, and that nothing of the original is left behind.
- Windows: `far` and `near` are macros (windef.h). A variable named `far` fails with "expected unqualified-id".
- **A thing that looks see-through may be drawn opaque.** With the post pass off it was solid: the composite
  lit it with the albedo and normals of what's behind, as its draw no longer wrote those targets. Cause: a
  scope object that turns the extra targets on was nested (the tree's wind draws made their own), and the
  inner one's destructor turned them off for the outer. Such scopes must know they're nested. Test it with
  the post off before touching blend modes.
- A stand-in model must not copy the replaced draw's blend settings: game foliage has blending *and* alpha
  test on. Set its own: opaque, depth written, cut out only if its texture has holes.
- If two shapes swap over a dither band, both show at once: match the band and the dither on every path that
  draws the original (static, instanced in the wind), or don't swap back while it's more than a few pixels.

## Limits a lenient driver hides, and mirrored bodies (Jak Enhanced, 2026-12)

- **NVIDIA links a fragment shader with more than 32 samplers without a word; Mesa/AMD refuses it** ("Too many
  fragment shader texture samplers"). Count the samplers of every shader variant in CI (32 fragment, 16 vertex and
  compute), as a build on the developer's PC proves nothing. To get under the limit, make render targets of the
  same size and format layers of one array texture. Attach **depth** layers with `glFramebufferTextureLayer`: on NVIDIA,
  blitting depth into a `glTextureView` of a layer left rectangles at 0 (blocks in the water).
- An optional effect whose shader fails must turn itself off and say so in the menu, never stop the game.
- **Physics on characters drawn mirrored:** if the mirror plane moves with the body, a push out of a wall becomes
  a push into it. Hold the plane still while the body is simulated and convert blow, gravity and collision to and
  from world space. Test with mirrored *and* plain bodies: here only some throws crossed the wall.

## The post-shaded sea in another game of the family: three hidden faults (lesson, Jak 1 Enhanced, Dec 2026)

The sea looked "buggy" in Jak 1 only. Three causes, each hidden by another:

- **The projection scale is per game.** The vertex shaders scale y by `SCISSOR_ADJUST * HEIGHT_SCALE`
  (Jak 1: 512/448, Jak II and 3: 512/416 * 0.5); the post passes used one constant for all. Every
  position rebuilt from the depth was 1.86x too tall in Jak 1: a false horizon the sea mirrored the
  coast around, stretched clouds. Check: `fy / fx` of the `proj` the passes use must equal the
  window's aspect (0.863 vs 1.602 at 1600x1000). Do it once per game, with a debug view if needed.
- **A "the game's picture shows where it is brighter than ours" rule hides a broken term.** It is
  meant for foam and splashes. Where the game's own sea is brighter than the post's body (Jak 1's
  turquoise, 2x), it lets the whole sea through, and what is left of ours are dark smudges in the
  darkest bands of the game's texture and loose bright bars of reflection. It also hid that the
  reflection was black. Look at each term alone (body only, reflection only) in every game.
  Fix: there the game's own sea is the body (per pixel: right in every level and at any hour, no
  constants to tune), the rule is off, and the sky's share of the mirror is kept low (0.25) so the
  game's color stays the look; what a traced ray finds still mirrors in full.
- **The game's picture may have no sky.** Jak 1's framebuffer had a black sky by day (our own sky
  is drawn over it in post, so nobody saw it; the Classic preset shows it). A reflection that reads
  the picture at the ray's vanishing point mirrored black. A sky pixel the game left black, where
  our sky is drawn, takes our sky's color, by the same share the sky itself is drawn with. Keep
  it to black pixels: elsewhere depth-less backdrops (far walls) are drawn as sky and must stay.

Test notes: Jak 1 has no teleport or `debug.view`; use the continues (`beach-start` is at sea
level), the photo mode and `debug.pad` (wait for 60 fps in the log before moving: while the level
loads the same pad times walk elsewhere). Before/after in one run: the old paths behind tuning keys
(`debug.jak1_fy_old`, `water.jak1_unify`, a `tune_*_dbg` value), alternated A/B/A/B with the auto
quality held (`debug.auto_level`), since other test games share the GPU.

## A fog that was switched off, brought back in two strengths (lesson, Jak 3 Enhanced, Dec 2026)

The post's own fog had been switched off in all three games ("it gave trouble"). Before writing a
line, list the old troubles from `git log` and the skill, one fix or test for each: a slab under a
high camera, the day's color at night, glow flooding around lamps, relights after the veil, fog in
rooms, the pass shed by the auto quality.

- **One level, two strengths.** `fog` 0..1: up to 0.3 the light fog fades in, past it the heavy one
  thickens out of it; one function turns the level into the numbers every pass reads. Weather,
  menu ("with the weather / off / always light / always heavy") and test keys only set the level.
- **The common strength lives in the composite alone** (an analytic height integral, at most a
  fifth of the picture): no pass, so the auto quality can't make it pop, and it costs nothing
  measurable. Only the rare heavy one adds the volumetric pass (+1 ms), and without that pass its
  haze stays.
- **Bring it back in the game it was tuned for** and leave the others exactly as with it off
  (one `fog_game()` gate, read the diff for every place the old switch was tested).
- **The mist's ambient must be the haze's color in full.** At 0.6 of it the volumetric mist lay
  over the analytic haze as a darker band along a bright horizon and as a grey film on a harbour's
  water. Find it by cycling "heavy / heavy without the volume" in one run with region means: with
  the right ambient the two differ by a few percent.
- **A test's "none" must zero every layer of the feature** (here the morning's low fog too), or the
  baseline already holds part of it and the light strength reads as nothing.
- **Under a roof**: rooms that are their own level inside an outdoor zone need a list (level name
  prefixes), and going through the door must move the fog in seconds, not at the weather's pace.
  Test both ways (start inside with the heavy weather forced, then travel out).
- **How rare is "rare"**: speed the weather's clock (x1000), count the spell lines in the log (10
  of 113 in the city, 5 of 158 in the desert) instead of trusting the odds table.
- Checks worth their few seconds: two captures 1 s apart of a paused view (mean abs difference
  with and without the mist: the jitter must not show), a 2x crop of silhouettes against the mist
  (half-res upsample halos), every zone at noon, dawn, dusk and night, and the dark night's region
  means before/after (it must not rise).
- **A/B scripts that swap shader files keep stale copies.** The script restored its saved "mine"
  shaders at the end: after a later edit that would have reverted it silently. Refresh the saved
  copies (and compare hashes after the run) every time.
- Asking the harness for a new hour and a photo view in the same step left the old hour: change
  the hour first, let it settle, then set the view.

## Damp streets without rain, lamp contact shadows, a gate that gained nothing (lesson, Jak 3 Enhanced, Dec 2026)

- **Damp streets reuse the rain's wet path** with a level under 1 and world-space noise patches; no
  puddles, no ripples. What makes them read as wet is the **lamp streak**: an anisotropic lobe
  around the mirrored lamp (wide along the view, narrow across), on the street's own plane with
  only a quarter of the normal map (with all of it the streak breaks into sparks).
- **Cull streaks by screen column**: a streak lies under its lamp on screen, so a bit list of
  lamps per column (64) leaves two or three per pixel. All 40 lamps at every damp pixel: 1.3 ms.
- **Trace a damp film short** (12 steps of the depth pyramid, screen-only fallback): +0.4-0.5 ms
  at 2560x1600 instead of +2.4, and no visible loss.
- **Contact shadows toward lamps** need no depth march: 8 jittered steps through the small
  top-down map of the characters' lowest points (already there for the ground occlusion). No boxes
  from the hero's own body, no dashes along bricks, about +0.1 ms.
- **Dips read from the depth buffer must skip characters**: boots counted as curbs and drew hard
  dark shards of puddle around the feet.
- **An eased value leaks into the next A/B phase.** "Off" measured right after "on" still paid for
  the effect while it faded out, which made a 0.06 ms effect look like 0.3-0.4 ms and got an
  "early-out" pyramid built for it; in clean rounds the early-out was no faster, and it was
  removed. Put an unmeasured phase after every "on", and measure before optimizing.
- **Every start froze ~16 s and linked for ~33 s: the driver's shader cache was full, not a regression.** Dozens of
  test shaders filled NVIDIA's GLCache (1 GB); then nothing new is kept. Proof: `__GL_SHADER_DISK_CACHE_PATH`/`_SIZE`
  on a private folder, launch twice, the second is normal. Give test instances their own cache from the start.
- **VRS without coarse cells**: the coarse fragment shades one of its pixels in turn, the TAA takes the frame only for that
  pixel and keeps the others' history; a better rate mask alone wasn't enough.
- **A photo/pause key in the launch tuning froze the start's fade: a whole measured run was black**
  (character shadow passes at 0.01 ms were the hint). Look at one frame before timing anything.

## Lessons, December 2026 (Jak Enhanced)

- **A draw path left out of a pass stays out of all the later ones.** Cloth marked "leave alone" to fix a transparency
  bug also skipped normals, PBR and lamp light, and glowed at night beside the body. After such a fix check the part at
  night, in the rain and moving, with old and new alternated in one run.
- **Array sizes shared by C++ and GLSL** (`kWake` 32 against `wake[16]`) read past the end without any error and show
  as a flicker. Keep them equal, with a comment on both sides.
- **Every light term needs a ceiling.** One highlight term without it burned a patch metres wide on wet ground.
- **Flashes: measure pairs in one run** (old/new/old/new). Separate runs vary more than the fix does, so one good pair
  proves nothing; report the bad pairs too.
- **Screenshots of a game window:** capture the window itself (gfxcapture by hwnd, `capture_window.ps1`), never the
  screen area: `gdigrab` caught the user's browser lying over it.

## Testing Linux / AMD reports from a Windows PC (Jak Enhanced, December 2026)

- **No Linux machine needed:** WSL2 (Ubuntu) + WSLg runs the Linux build. `GALLIUM_DRIVER=llvmpipe
  LIBGL_ALWAYS_SOFTWARE=1` = Mesa's own GL checks on the processor: right for errors and wrong pictures, useless for
  speed. The `d3d12` driver on an AMD iGPU hung before the first frame, even with our effects off: not our bug.
- **Mesa reports what NVIDIA lets pass:** a depth `glBlitFramebuffer` between two formats is GL_INVALID_OPERATION. Read
  the GL debug log on llvmpipe before guessing at shaders.
- **A slow renderer is a magnifying glass:** at 4 fps a 24-frame level fade lasts seconds and looks exactly like the
  handheld user's "broken" photo. Take a series of pictures: if it ends up right, it is a transition, not corruption.
- **A fade for things that join the scene must not run when the whole scene comes back** (start, pause menu closed).
- **WSL eats RAM as file cache:** `echo 1 > /proc/sys/vm/drop_caches` after big copies and builds; one game at a time
  (two restarted the VM). Quotes get lost through `wsl bash -c`: put the commands in a script file.
- **Forcing the iGPU on a hybrid laptop:** `NvOptimusEnablement` exported by the exe wins; check GL_RENDERER in the log
  before believing any "AMD" result.

## The cheap preset needs its own tests; games switched in one process (Jak Enhanced, December 2026)

- **"No depth" must not read as "sky".** With the depth copy off (the cheapest preset) the composite's depth
  sampler was a 1x1 black texture, so `z == 0` held on every pixel: the sky's roll-off took half the color of
  the whole picture by day and drew the sun's disk in the middle of the screen. It shipped, because tests
  looked at the high presets and at night. Every `z == 0.0` branch wants a "there is a depth" test too
  (`textureSize(depth, 0).x > 1`).
- Look at the cheapest preset **by day, at full resolution**, in every game: a small white disk or a black sky
  disappears in a contact sheet. When the high preset covers something (its own sky), the lower ones show what
  the game itself draws.
- New passes: also test in enclosed levels, at noon and in rooms full of lamps. Rules that pick surfaces by
  color: run them over the textures of all the games.
- Costs: hold the automatic quality still, and log it, inside a measuring window. Fine geometry loses what
  variable rate shading saved. Cap how many lamps glow in the air.
- Switching the game inside one process left GL names of the old context in statics (queries, programs,
  per-game lists): thousands of GL errors a second. Relaunching a process per game was simpler and safe: the
  parent waits (Windows, with a kill-on-close job object) or `execv`s (Linux).
- A test launcher whose output is piped never returns when the game inherits the pipe: write to a file, give it
  a timeout, and free the shared test lock in a trap.

## Material rules by color, register tiers after a merge, silent size checks (Jak Enhanced, December 2026)

- **A rule that picks a material by its color catches other things.** "Hot orange at night = lava" also lit
  Daxter, Jak's hair and the Precursor orbs. Test the rule against every model texture of the levels it runs
  in, on the raw picture and not the graded one; where it can't separate them, tag the real material by
  texture name at load and let the shader read the tag.
- **Read the register count again after every merge**, not only per branch. Two branches, each at 168
  registers on NVIDIA, gave 248 together and would have lost a third of the speed. A value kept alive across
  a big block, or a test inside an `if`, can cost a whole tier; the same test as a factor was free.
- **A silent skip on a size mismatch hides a missing feature.** Jak 1's sky is mixed on the CPU from small
  textures: the 4x HD ones were skipped for their size and the sky went black. Nobody saw it, because the top
  preset draws its own day sky over it. Resize or log, never just skip.
- **Never read a bone slot the game did not send this frame**: it holds the previous model's matrices. From
  some angles the simulated cloth found no wearer and stayed pale.
- Force the random parts of the evening (red sunset, weather, night kind) before comparing shots of two runs,
  and wait about 2 s after changing a tuning value: at 0.9 s some shots still showed the previous one.

## A big post shader that stops linking, and rain under roofs (lesson, Jak Enhanced, Dec 2026)

- NVIDIA links no program of more than 65536 instructions ("too many instructions"). glslang doesn't see
  it, and a game that falls back to its original picture still looks plausible: after every shader change
  grep the game's log for link errors before trusting a screenshot.
- Read the whole link log (`GL_INFO_LOG_LENGTH`) and drop the `: warning ` lines, or they hide the error.
- Every call of a big GLSL function is a copy of it. Call it once inside a loop whose count comes from a
  uniform (a constant count gets unrolled) and pick the parameters by index.
- Screen-space rain needs a roof test per drop (a top-down height map, compared at the drop's position),
  plus a list of rooms where weather is off, plus a test over the camera for the drops on the lens.
- Take the before/after photos in the real rooms and in a cutscene there, with heavy rain forced on.
