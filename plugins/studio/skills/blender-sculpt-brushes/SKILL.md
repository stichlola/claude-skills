---
name: blender-sculpt-brushes
description: Custom sculpt brushes for miniatures in Blender 4.3+/5.x (brushes are assets) - how to build one by script (type, texture with rake, strength), give it a preview image, and save it to the User Library so it is always visible in the Sculpt brush shelf of every file; ready-made "Barba" (beard/hair locks) brush included. Use when the user asks for a new sculpt brush, a hair/beard/fur/scales brush, or says a brush is missing in Sculpt mode.
---

# Sculpt brushes that are always there

Learned Nov 2026 (Blender 5.1). Since 4.3 brushes are **assets**: a brush that only lives in the current .blend does
not show in other files. The user wants every brush I create always visible in Sculpt mode.

## Recipe
1. `bpy.data.brushes.new(name, mode='SCULPT')`, then set `sculpt_brush_type` FIRST (e.g. 'DRAW'); `direction` and
   other enums only accept values valid for the current type ('ADD' fails on a fresh brush).
2. Texture: `texture_slot.map_mode` is one of VIEW_PLANE, TILED, 3D, RANDOM, STENCIL (no AREA_PLANE in 5.1);
   `use_rake = True` turns the texture along the stroke - needed for strands.
3. `b.use_fake_user = True; b.asset_mark()`, description in `b.asset_data.description`.
4. Preview: draw a 256x256 png (PIL) that shows what the brush makes, then
   `with bpy.context.temp_override(id=b): bpy.ops.ed.lib_id_load_custom_preview(filepath=png)`.
5. Save to the User Library (Preferences > File Paths > Asset Libraries, here `~/Documents/Blender/Assets`):
   `bpy.data.libraries.write(FILE, {brush, texture, ...}, fake_user=True)` - keep ALL custom brushes in one file
   (`pennelli_sculpt_mymusicminis.blend`) and rewrite it with the whole set when adding one.
   Include the brush's texture in the set or it is lost.
6. Activate: `bpy.ops.brush.asset_activate(asset_library_type='LOCAL', relative_asset_identifier='Brush/<name>')`
   with a VIEW_3D area/region override, in Sculpt mode. `tool_settings.sculpt.brush` is read-only.
7. Verify by opening the library file in background Blender: brush present, asset, texture, preview size.

## Included
- `assets/pennelli_sculpt_mymusicminis.blend`: "Barba" (Draw + Wood BANDNOISE/SAW texture, rake, scale 1x6,
  strength 0.45, radius 35 px, front faces only). Copy it into the user's asset library folder on a new machine.
- `assets/barba_anteprima.png`: its preview. `scripts/pennello_barba.py`: rebuilds it from scratch.
- Use: drag along the hair direction; for 50 mm figures change the texture scale if locks look too wide.
