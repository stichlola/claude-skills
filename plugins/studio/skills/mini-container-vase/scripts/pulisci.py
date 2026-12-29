"""blender -b --factory-startup --python pulisci.py -- FILE.stl -> cleans doubles and degenerate faces, prints counts before/after (overwrites the STL: use a copy)"""
import bpy,bmesh,sys
p=sys.argv[-1];bpy.ops.wm.read_factory_settings(use_empty=True);bpy.ops.wm.stl_import(filepath=p);o=bpy.context.object
b=bmesh.new();b.from_mesh(o.data)
def st(t):print(t,'tri',len(b.faces),'nm',sum(not e.is_manifold for e in b.edges),'deg',sum(f.calc_area()<1e-9 for f in b.faces),'vol',round(b.calc_volume(),1))
bmesh.ops.remove_doubles(b,verts=b.verts,dist=1e-5);st('PRIMA')
for d in (1e-4,5e-4,1e-3,2e-3,3e-3,5e-3):
    if not any(f.calc_area()<1e-9 for f in b.faces):break
    bmesh.ops.dissolve_degenerate(b,edges=b.edges,dist=d)
    bmesh.ops.triangulate(b,faces=[f for f in b.faces if len(f.verts)>3],quad_method='BEAUTY',ngon_method='BEAUTY')
st('DOPO')
ok=all(e.is_manifold for e in b.edges) and not any(f.calc_area()<1e-9 for f in b.faces)
b.to_mesh(o.data)
if ok:bpy.ops.wm.stl_export(filepath=p,export_selected_objects=True);print('SALVATO')

if ok:
    bpy.ops.wm.read_factory_settings(use_empty=True);bpy.ops.wm.stl_import(filepath=p);b=bmesh.new();b.from_mesh(bpy.context.object.data);st('RILETTO')
