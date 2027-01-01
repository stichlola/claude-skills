"""py 4b_ingrossa.py CARTELLA spessore_mm [passo=0.08] -> stampa.npz: ingrossa di spessore_mm per lato la parte protetta (es. montatura occhiali) e la fonde alla mesh
Serve zone.npz con la classe protetta (n, protetto) e facce.npz. Il bordo colore della parte diventa lo spigolo esatto della fusione (campo 'fissa')."""
import sys,os,shutil,numpy as np,trimesh,manifold3d as mf,scipy.sparse as sp
from scipy.spatial import cKDTree
from scipy.sparse.csgraph import connected_components as cc
from scipy.ndimage import binary_dilation
from skimage.measure import marching_cubes
D,S=sys.argv[1],float(sys.argv[2]);H=float(sys.argv[3]) if len(sys.argv)>3 else .08
Zo=np.load(D+'/zone.npz');s=np.load(D+'/stampa.npz');v,t,C=s['v'],s['t'],s['C'];K0=int(Zo['protetto']);m=trimesh.Trimesh(v,t,process=False)
if 'fissa' in s.files:sys.exit('gia ingrossata: riparti dalla stampa.npz del passo 4')
q=(C==K0)&(cKDTree(np.load(D+'/facce.npz')['c'][Zo['L']==int(Zo['n'])]).query(v[t].mean(1),workers=6)[0]<.12)
A=m.face_adjacency;A=A[q[A].all(1)];l=cc(sp.coo_matrix((np.ones(len(A)),(A[:,0],A[:,1])),shape=(len(t),)*2),directed=False)[1];a=np.bincount(l,m.area_faces*q);q&=a[l]>3;assert q.any(),'nessuna faccia protetta'
pt=trimesh.sample.sample_surface(trimesh.Trimesh(v,t[q],process=False),int(m.area_faces[q].sum()*2000),seed=1)[0];K=cKDTree(pt);pad=S+.3
lo=pt.min(0)-pad;n=np.ceil((pt.max(0)+pad-lo)/H).astype(int)+1;G=np.ones(n,np.float32);o=np.zeros(n,bool);o[tuple(((pt-lo)/H).round().astype(int).T)]=True;I=np.argwhere(binary_dilation(o,iterations=int(S/H)+3));G[tuple(I.T)]=np.minimum(K.query(I*H+lo,workers=6,distance_upper_bound=S+.4)[0],1)
V,F,_,_=marching_cubes(G,S,spacing=(H,)*3);g=trimesh.Trimesh(V+lo,F,process=True)
if g.volume<0:g.invert()
trimesh.smoothing.filter_taubin(g,lamb=.5,nu=.52,iterations=40) # liscia i dentini senza assottigliare (NON sfocare la griglia: assottiglia)
M=lambda x:mf.Manifold(mf.Mesh(np.asarray(x.vertices,np.float32),np.asarray(x.faces,np.uint32)))
B=M(g).simplify(.008).as_original();O=M(m).as_original();U=O+B;k=max(U.decompose(),key=lambda x:x.volume()).to_mesh();ri=np.asarray(k.run_index)//3;src=np.zeros(len(k.tri_verts),int)
for j,i in enumerate(k.run_original_id):src[ri[j]:ri[j+1]]=i
w=trimesh.Trimesh(k.vert_properties[:,:3].astype(float),k.tri_verts,process=False);fr=src==B.original_id();c,nn=w.triangles_center,w.face_normals
i=cKDTree(v[t].mean(1)).query(c,k=12,workers=6)[1];dv=c[:,None]-v[t].mean(1)[i];no=m.face_normals[i];Cn=C[i[np.arange(len(c)),(abs((dv*no).sum(2))+np.linalg.norm(dv,axis=2)*.3+(1-(no*nn[:,None]).sum(2))*.5).argmin(1)]];Cn[fr]=K0
e=np.unique(np.sort(w.faces[:,[0,1,1,2,2,0]].reshape(-1,2),1),axis=0,return_counts=True)[1];print('tri',len(w.faces),'aperti',(e==1).sum(),'non-manifold',(e>2).sum(),'degeneri',(w.area_faces<1e-9).sum(),'pezzi',w.body_count,'volume',round(m.volume,1),'->',round(w.volume,1))
shutil.copy(D+'/stampa.npz',D+'/stampa_sottile.npz');np.savez(D+'/stampa.npz',v=w.vertices,t=w.faces,C=Cn,colori=s['colori'],fissa=fr);print('ok: la versione di prima e\' in stampa_sottile.npz')
