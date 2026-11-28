# blender -b --python render.py -- out.png "mesh.npz[:r,g,b]" ... [--line pts.npy] [--view az el] [--tr dx dy dz (per l'ultimo mesh)] [--res 1400]
import bpy, sys, numpy as np, math
from mathutils import Vector
a = sys.argv[sys.argv.index('--') + 1:]; out = a[0]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene; objs = []; lo = np.full(3, 1e9); hi = -lo
def mat(col):
    m = bpy.data.materials.new('m'); m.diffuse_color = (*col, 1); return m
i = 1; az, el, res = 30.0, 35.0, 1400; lines = []; focus = None
while i < len(a):
    if a[i] == '--view': az, el = float(a[i + 1]), float(a[i + 2]); i += 3; continue
    if a[i] == '--focus': focus = [float(x) for x in a[i + 1:i + 5]]; i += 5; continue
    if a[i] == '--res': res = int(a[i + 1]); i += 2; continue
    if a[i] == '--line': lines.append(a[i + 1]); i += 2; continue
    if a[i] == '--tr': objs[-1].location = [float(x) for x in a[i + 1:i + 4]]; i += 4; continue
    if a[i] == '--rot': objs[-1].rotation_euler = [math.radians(float(x)) for x in a[i + 1:i + 4]]; i += 4; continue
    p = a[i].rsplit(':', 1); col = [float(x) for x in p[1].split(',')] if len(p) > 1 and ',' in p[1] else [.7, .7, .72]
    z = np.load(p[0] if len(p) > 1 and ',' in p[1] else a[i]); V, F = z['V'], z['F']
    me = bpy.data.meshes.new('m'); me.from_pydata(V.tolist(), [], F.tolist()); me.update()
    ob = bpy.data.objects.new('o', me); sc.collection.objects.link(ob); me.materials.append(mat(col))
    # Smooth by Angle 30 gradi: spigoli vivi oltre 30, il resto liscio
    me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
    bpy.context.view_layer.objects.active = ob; ob.select_set(True)
    try: bpy.ops.object.shade_auto_smooth(angle=math.radians(30))
    except Exception: bpy.ops.object.shade_smooth_by_angle(angle=math.radians(30))
    ob.select_set(False); objs.append(ob); i += 1
for k, f in enumerate(lines):
    P = np.load(f); cu = bpy.data.curves.new('c', 'CURVE'); cu.dimensions = '3D'; sp = cu.splines.new('POLY'); sp.points.add(len(P) - 1)
    sp.points.foreach_set('co', np.c_[P, np.ones(len(P))].ravel()); sp.use_cyclic_u = True; cu.bevel_depth = 0.12
    ob = bpy.data.objects.new('l', cu); sc.collection.objects.link(ob); cu.materials.append(mat([(1, 0, 0), (0, .3, 1)][k % 2]))
bpy.context.view_layer.update()
for ob in objs:
    for c in ob.bound_box:
        w = np.array(ob.matrix_world @ Vector(c)); lo = np.minimum(lo, w); hi = np.maximum(hi, w)
cen = (lo + hi) / 2; rad = np.linalg.norm(hi - lo) / 2
if focus: cen = np.array(focus[:3]); rad = focus[3]
cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam')); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = 'ORTHO'; cam.data.ortho_scale = 2.05 * rad; cam.data.clip_end = 2000
dz = math.radians(az); de = math.radians(el); dirv = Vector((math.cos(de) * math.cos(dz), math.cos(de) * math.sin(dz), math.sin(de)))
cam.location = Vector(cen) + dirv * (2.2 * rad if focus else 400); cam.data.clip_start = 0.5; cam.rotation_euler = (-dirv).to_track_quat('-Z', 'Y').to_euler()
sc.render.engine = 'BLENDER_WORKBENCH'; sh = sc.display.shading; sh.light = 'STUDIO'; sh.color_type = 'MATERIAL'
sh.show_cavity = True; sh.cavity_type = 'BOTH'; sh.show_shadows = False
sc.render.resolution_x = res; sc.render.resolution_y = int(res * 0.75); sc.render.filepath = out
sc.render.film_transparent = False; sc.world = bpy.data.worlds.new('w'); sc.world.color = (.12, .12, .13)
bpy.ops.render.render(write_still=True)
