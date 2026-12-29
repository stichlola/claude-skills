"""blender -b --factory-startup COPIA.blend --python 1_estrai.py -- CARTELLA OGGETTO [scala_mm=1000]
Legge la mesh densa con la sua texture (Tripo/Hi3D) e scrive CARTELLA/mesh.npz. Non salva il .blend."""
import bpy,sys,numpy as np
D,OB,*r=sys.argv[sys.argv.index('--')+1:];S=float(r[0]) if r else 1000.
o=bpy.data.objects[OB];me=o.data;me.calc_loop_triangles();n=len(me.vertices)
v=np.empty(n*3,np.float32);me.vertices.foreach_get('co',v);M=np.array(o.matrix_world);v=(v.reshape(-1,3)@M[:3,:3].T+M[:3,3])*S
lt=me.loop_triangles;k=len(lt);t=np.empty(k*3,np.int32);lt.foreach_get('vertices',t);lp=np.empty(k*3,np.int32);lt.foreach_get('loops',lp);mi=np.empty(k,np.int32);lt.foreach_get('material_index',mi)
uv=np.empty(len(me.loops)*2,np.float32);me.uv_layers.active.data.foreach_get('uv',uv)
im=max((i for i in bpy.data.images if i.packed_file and not i.name.lower().endswith(('.exr','.hdr'))),key=lambda i:i.size[0]*i.size[1]);p=np.empty(im.size[0]*im.size[1]*4,np.float32);im.pixels.foreach_get(p)
np.savez(D+'/mesh.npz',v=v,t=t.reshape(-1,3),uv=uv.reshape(-1,2)[lp].reshape(-1,3,2),mi=mi,img=(p.reshape(im.size[1],im.size[0],4)[...,:3]*255).round().astype(np.uint8))
print('ESTRATTO',k,'triangoli, mm',np.ptp(v,0).round(2),'texture',im.name,tuple(im.size))
