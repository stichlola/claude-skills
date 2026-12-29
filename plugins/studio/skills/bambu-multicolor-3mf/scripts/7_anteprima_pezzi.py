"""blender -b --factory-startup --python 7_anteprima_pezzi.py -- STACCO_mm CARTELLA_SOPRA CARTELLA_SOTTO USCITA -> p0..p4.png, due pezzi dipinti insieme (STACCO 0 = montati, 14 = esplosi)"""
import bpy,sys,numpy as np,math
from mathutils import Vector
DZ,SU,GIU,OUT=sys.argv[-4:];bpy.ops.wm.read_factory_settings(use_empty=True);sc=bpy.context.scene
for nome,dz in((SU,float(DZ)),(GIU,0)):
    d=np.load(nome+'/stampa.npz');me=bpy.data.meshes.new(nome);t=d['t'];me.from_pydata((d['v']+[0,0,dz]).tolist(),[],t.tolist())
    for h in d['colori']:
        h=str(h).lstrip('#');m=bpy.data.materials.new(h);m.diffuse_color=[int(h[i:i+2],16)/255 for i in(0,2,4)]+[1];me.materials.append(m)
    me.polygons.foreach_set('material_index',d['C'].astype(np.int32));me.polygons.foreach_set('use_smooth',np.ones(len(t),bool));sc.collection.objects.link(bpy.data.objects.new(nome,me))
sc.render.engine='BLENDER_WORKBENCH';s=sc.display.shading;s.light='STUDIO';s.color_type='MATERIAL';sc.view_settings.view_transform='Standard'
w=bpy.data.worlds.new('w');sc.world=w;w.color=(.8,.8,.8)
cam=bpy.data.cameras.new('q');cam.type='ORTHO';co=bpy.data.objects.new('q',cam);sc.collection.objects.link(co);sc.camera=co;cam.clip_end=2000
for k,(a,e,z,o,rx,ry) in enumerate(((-90,0,57,122,560,800),(-55,18,57,122,560,800),(90,0,57,122,560,800),(-60,-35,66,46,800,800),(-60,40,52,34,800,800))):
    a,e=map(math.radians,(a,e));q=Vector((math.cos(a)*math.cos(e),math.sin(a)*math.cos(e),math.sin(e)));co.location=Vector((0,0,z))+q*400;co.rotation_euler=(-q).to_track_quat('-Z','Y').to_euler();cam.ortho_scale=o;sc.render.resolution_x=rx;sc.render.resolution_y=ry;sc.render.filepath=f'{OUT}/p{k}.png';bpy.ops.render.render(write_still=True)
