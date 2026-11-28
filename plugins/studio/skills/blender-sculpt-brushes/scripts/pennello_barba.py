# Create the "Barba" sculpt brush (Blender 4.3+/5.x brush assets), give it a preview and save it to the User Library
# so it shows in the Sculpt brush shelf of every file. Run inside Blender (MCP execute or Text editor).
import bpy, os
LIB = os.path.expanduser(r"~\Documents\Blender\Assets")            # the "User Library" asset library path
FILE = os.path.join(LIB, "pennelli_sculpt_mymusicminis.blend")      # one shared file for all custom brushes
PREVIEW = os.path.join(LIB, "anteprime", "barba.png")                # 256x256 png (see assets/barba_anteprima.png)
b = bpy.data.brushes.get('Barba') or bpy.data.brushes.new('Barba', mode='SCULPT')
b.sculpt_brush_type = 'DRAW'                                         # set the type first: direction enums depend on it
tx = bpy.data.textures.get('Barba_ciocche') or bpy.data.textures.new('Barba_ciocche', 'WOOD')
tx.wood_type = 'BANDNOISE'; tx.noise_basis_2 = 'SAW'; tx.turbulence = 6; tx.noise_scale = 0.12; tx.use_fake_user = True
b.texture = tx; ts = b.texture_slot; ts.map_mode = 'VIEW_PLANE'; ts.use_rake = True; ts.scale = (1.0, 6.0, 1.0)
b.strength = 0.45; b.size = 35; b.use_frontface = True; b.use_fake_user = True
if not b.asset_data: b.asset_mark()
b.asset_data.description = 'Ciocche di barba/capelli: trascina nella direzione del pelo'
if os.path.exists(PREVIEW):
    with bpy.context.temp_override(id=b): bpy.ops.ed.lib_id_load_custom_preview(filepath=PREVIEW)
os.makedirs(LIB, exist_ok=True)
bpy.data.libraries.write(FILE, {b, tx}, fake_user=True, path_remap='ABSOLUTE')   # add the other custom brushes to this set too
