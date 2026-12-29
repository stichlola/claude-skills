"""blender -b --factory-startup --python 6_anteprima.py -- CARTELLA -> r0..r5.png: fronte, lato, retro, viso, busto, tre quarti"""
import bpy,math,numpy as np,sys
from mathutils import Vector
D=sys.argv[-1];d=np.load(D+'/stampa.npz');v=d['v'];t=d['t'];L=d['C']
C=np.array([[int(str(h)[i:i+2],16) for i in(1,3,5)] for h in d['colori']])/255;H=float(np.ptp(v[:,2]));k_=H/100
me=bpy.data.meshes.new('m');me.from_pydata(v,[],t.tolist());o=bpy.data.objects.new('m',me);sc=bpy.context.scene
for x in list(bpy.data.objects):
    if x!=o:bpy.data.objects.remove(x)
sc.collection.objects.link(o)
for i in range(len(C)):
    m=bpy.data.materials.new(str(i));m.diffuse_color=(*(C[i]**2.2),1);me.materials.append(m)
me.polygons.foreach_set('material_index',L.astype(np.int32))
me.polygons.foreach_set('use_smooth',np.ones(len(t),bool));sc.render.engine='BLENDER_WORKBENCH';sc.display.shading.light='STUDIO';sc.display.shading.color_type='MATERIAL';sc.view_settings.view_transform='Standard'
w=bpy.data.worlds.new('w');sc.world=w;w.color=(.5,.5,.5)
cam=bpy.data.cameras.new('q');cam.type='ORTHO';co=bpy.data.objects.new('q',cam);sc.collection.objects.link(co);sc.camera=co;cam.clip_end=20*H
for k,(a,z,s,rx,ry) in enumerate([(-90,50,105,560,800),(0,50,105,560,800),(90,50,105,560,800),(-90,66,46,900,800),(-90,35,30,900,800),(-55,66,46,900,800)]):
    a=math.radians(a);q=Vector((math.cos(a),math.sin(a),0));co.location=Vector((0,0,z*k_))+q*3*H;co.rotation_euler=(-q).to_track_quat('-Z','Y').to_euler();cam.ortho_scale=s*k_;sc.render.resolution_x=rx;sc.render.resolution_y=ry;sc.render.filepath=f'{D}/r{k}.png';bpy.ops.render.render(write_still=True)
