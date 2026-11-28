# rimuove i "denti": pareti sottili vicino al taglio (apertura morfologica in una fascia sopra/sotto il taglio)
import numpy as np, open3d as o3d, manifold3d as m3, time, sys
from scipy import ndimage
from skimage.measure import marching_cubes
t0=time.time(); q=np.load('piani.npz'); pl=q['pl']; FL=12.0
def Fz(x,y): return np.maximum(np.max([a*x+b*y+c for a,b,c in pl],axis=0),FL)
VOX=0.15; BAND=3.0; R=int(sys.argv[1]) if len(sys.argv)>1 else 4   # raggio apertura in voxel (0.6 mm)
def L(f):
    z=np.load(f); return z['V'].astype(np.float32),z['F'].astype(np.uint32)
def M(v,f):
    import trimesh
    t=trimesh.Trimesh(np.asarray(v,np.float64),np.asarray(f,np.int64),process=True); t.merge_vertices(); t.update_faces(t.nondegenerate_faces()); t.remove_unreferenced_vertices()
    mm=m3.Mesh(vert_properties=np.asarray(t.vertices,np.float32),tri_verts=np.asarray(t.faces,np.uint32)); mm.merge(); return m3.Manifold(mm)
out={}
for name,sgn in (('drago7',1),('base7',-1)):
    V,F=L(name+'.npz'); piece=M(V,F)
    near=np.abs(V[:,2]-Fz(V[:,0],V[:,1]))<0.3
    lo=V[near,:2].min(0)-2; hi=V[near,:2].max(0)+2
    nx,ny=((hi-lo)/VOX).astype(int)+1; nw=int(BAND/VOX)+R+2
    gx=lo[0]+np.arange(nx)*VOX; gy=lo[1]+np.arange(ny)*VOX; gw=(np.arange(nw)+0.5)*VOX*sgn
    X,Y,W=np.meshgrid(gx,gy,gw,indexing='ij'); Zc=Fz(X,Y)+W
    sc=o3d.t.geometry.RaycastingScene(); sc.add_triangles(o3d.core.Tensor(V),o3d.core.Tensor(F))
    P=np.stack([X,Y,Zc],-1).reshape(-1,3).astype(np.float32)
    occ=sc.compute_occupancy(o3d.core.Tensor(P)).numpy().reshape(X.shape)>0.5
    ball=np.add.outer(np.add.outer(np.arange(-R,R+1)**2,np.arange(-R,R+1)**2),np.arange(-R,R+1)**2)<=R*R
    op=ndimage.binary_opening(occ,structure=ball)
    teeth=occ&~op
    lab,n=ndimage.label(teeth); touch=np.unique(lab[:,:,0]); touch=touch[touch>0]
    keep=np.isin(lab,touch); keep[:,:,int(BAND/VOX):]=False
    sizes=ndimage.sum(keep,lab,touch)
    print(name,'griglia',occ.shape,'voxel denti',int(keep.sum()),'componenti',len(touch),round(time.time()-t0,1),flush=True)
    if keep.sum()==0: out[name]=piece; continue
    k2=ndimage.binary_dilation(keep,iterations=1)&~ndimage.binary_erosion(op,iterations=0) if False else ndimage.binary_dilation(keep,iterations=1)
    ext=np.concatenate([np.repeat(k2[:,:,:1],4,axis=2),k2],axis=2)   # 4 strati sotto il taglio
    pad=np.pad(ext,3).astype(np.float32)
    pad=ndimage.gaussian_filter(pad,0.8); vv,ff,_,_=marching_cubes(pad,0.3)
    i,j,k=vv[:,0]-3,vv[:,1]-3,vv[:,2]-3-4
    x=lo[0]+i*VOX; y=lo[1]+j*VOX; w=(k+0.5)*VOX*sgn
    z=Fz(x,y)+w; c1=M(np.c_[x,y,z],ff); c2=M(np.c_[x,y,z],ff[:,::-1])
    print(' cutter',c1.status(),round(c1.volume(),1),c2.status(),round(c2.volume(),1),'voxel vol',round(k2.sum()*VOX**3,1))
    cut=c1 if (c1.status()==m3.Error.NoError and 0<c1.volume()<1e5) else c2
    if cut.status()!=m3.Error.NoError: print('STOP cutter non valido'); out[name]=piece; continue
    res=piece-cut; parts=sorted(res.decompose(),key=lambda p:-p.volume())
    print(name,'tolti mm3',round(piece.volume()-parts[0].volume(),1),'isole',[round(p.volume(),1) for p in parts[:3]],flush=True)
    out[name]=parts[0]
    if name=='drago7': extra=[p for p in parts[1:] if p.volume()>50]
    for p in parts[1:2]:
        v=np.array(p.to_mesh().vert_properties)[:,:3]; print('  staccato',round(p.volume()),v.min(0).round(0),v.max(0).round(0)); np.save(name+'_staccato.npy',v)
B=out['base7']
for p in extra: B=B+p
bp=sorted(B.decompose(),key=lambda p:-p.volume()); print('base + roccia staccata',[round(p.volume(),1) for p in bp[:3]]); out['base7']=bp[0]
D=out['drago7']; print('interf',{t:round((D.translate([0,0,t])^out['base7']).volume(),2) for t in [0.5,1,2,4,8,15,30]})
for n,Mx in out.items():
    me=Mx.to_mesh(); np.savez(n+'_ok.npz',V=np.array(me.vert_properties)[:,:3],F=np.array(me.tri_verts))
print('tempo',round(time.time()-t0,1))
