"""py 4_colora.py CARTELLA STAMPA.stl [ugello_mm=0.4] [pezzo=N] -> stampa.npz
Porta le zone sulla mesh da stampare, infittisce i triangoli SOLO lungo i confini (resta chiusa) e toglie cio' che l'ugello non fa."""
import sys,os,numpy as np,trimesh,scipy.sparse as sp
from scipy.spatial import cKDTree
from scipy.sparse.csgraph import connected_components as cc
PZ=[a for a in sys.argv if a.startswith('pezzo=')];sys.argv=[a for a in sys.argv if a not in PZ];PZ=int(PZ[0][6:]) if PZ else None # pezzo=N: parte tagliata, resta nelle coordinate dell'intero; perno, foro e facce di taglio nel colore N
D=sys.argv[1];UG=float(sys.argv[3]) if len(sys.argv)>3 else .4
Zo=np.load(D+'/zone.npz');L=Zo['L'];EY=Zo['occhi'];BT=Zo['sfere'];CO=Zo['colori'];n6=int(Zo['n']);PR=n6 # PR = classe protetta (es. montatura), diventa il colore 'protetto'
f=np.load(D+'/facce.npz');LO=np.load(D+'/logo.npz') if os.path.exists(D+'/logo.npz') and 'logo' in Zo else None
def controlla(m,q):
    e=np.sort(m.edges,1);_,k=np.unique(e,axis=0,return_counts=True);print(q,'tri',len(m.faces),'chiuso',m.is_watertight,'non-manifold',(k!=2).sum(),'degeneri',(m.area_faces<1e-9).sum(),'dim',np.ptp(m.vertices,0).round(2),'volume',round(m.volume,1))
m=trimesh.load(sys.argv[2]);m.merge_vertices();controlla(m,'prima:');v,t=m.vertices,m.faces;v=v-[0,0,0 if PZ is not None else v[:,2].min()]
c=v[t].mean(1);w=.35;T=cKDTree(np.c_[f['c'],f['n']*w]);dd,i=T.query(np.c_[c,m.face_normals*w],k=1,workers=4);print('distanza dalla mesh densa: max',dd.max().round(2),'p99',np.percentile(dd,99).round(3))
def lb(p,nn):
    dd,i=T.query(np.c_[p,nn*w],k=20,workers=6);W=np.exp(-(dd/.2)**2)+1e-9;X=np.zeros((len(p),n6+1),np.float32)
    for j in range(20):X[np.arange(len(p)),L[i[:,j]]]+=W[:,j]
    C=X.argmax(1);x,y,z=p.T
    if len(EY):
        pelle,bianco,iride,pupilla=Zo['col_occhi']
        for e in EY: # cupola, iride, pupilla: cx cz rx rz; riflesso: cx cz r; ymax
            q=(y<e[15])&(nn[:,1]<-.1)&(C!=PR);I=lambda cx,cz,a,b:((x-cx)/a)**2+((z-cz)/b)**2<1
            du=q&I(*e[:4]);C[q&(C==bianco)&(abs(x-e[0])<e[2]*1.3)&(abs(z-e[1])<e[3]*1.45)&~du]=pelle
            C[du]=bianco;C[du&I(*e[4:8])]=iride;C[du&I(*e[8:12])]=pupilla;C[du&(np.hypot(x-e[12],z-e[13])<e[14])]=bianco
            if 'palpebre' in Zo: # sguardo socchiuso: cx, alta, pendenza, bassa, spessore ciglia (linee in z)
                k=Zo['palpebre'][np.argmin(abs(Zo['palpebre'][:,0]-e[0]))];su=k[1]+k[2]*(x-k[0])-.035*(x-k[0])**2;C[du&((z>su)|(z<k[3]+.03*(x-k[0])**2))]=pelle;C[du&(z>su)&(z<su+k[4])]=pupilla
    if 'linee' in Zo: # linee curve dipinte (es. sorriso): cx, z al centro, salita ai lati, mezza larghezza x, mezzo spessore, ymax, colore
        for l in Zo['linee']:u=(x-l[0])/l[3];C[(abs(u)<1)&(abs(z-l[1]-l[2]*u*u)<l[4]*np.sqrt((1-u**4).clip(0)))&(y<l[5])&(nn[:,1]<.2)&(C!=PR)]=int(l[6])
    if len(BT):
        cb,fondo=Zo['col_sfere'];C[C==cb]=fondo
        for b in BT:C[np.linalg.norm(p-b[:3],axis=1)<b[3]*1.04]=cb
    if LO is not None:
        x0,x1,z0,z1,ym=LO['box'];R=int(LO['R']);M=LO['M'];g=Zo['logo'];q=(x>x0+.05)&(x<x1-.05)&(z>g[2])&(z<z1-.1)&(y<ym+.1)&(nn[:,1]<-.6)
        C[q]=np.where(M[((z[q]-z0)*R).astype(int).clip(0,M.shape[0]-1),((x[q]-x0)*R).astype(int).clip(0,M.shape[1]-1)],int(g[0]),int(g[1]))
    C[C==PR]=int(Zo['protetto'])
    if PZ is not None:C[np.linalg.norm(p-f['c'][i[:,0]],axis=1)>.3]=PZ
    return C
def norm(v,t):
    n=np.cross(v[t[:,1]]-v[t[:,0]],v[t[:,2]]-v[t[:,0]]);return n/(np.linalg.norm(n,axis=1)[:,None]+1e-15)
LMIN=.11
def dividi(v,t,seg):
    """divide in due i lati segnati: la mesh resta chiusa perche' decide il lato, non la faccia"""
    E=np.sort(np.stack([t,np.roll(t,-1,1)],-1).reshape(-1,2),1);key=E[:,0]*len(v)+E[:,1];u,inv=np.unique(key,return_inverse=True);inv=inv.reshape(-1,3)
    mk=np.zeros(len(u),bool);mk[inv[seg].ravel()]=True;eu=np.c_[u//len(v),u%len(v)];mk&=np.linalg.norm(v[eu[:,0]]-v[eu[:,1]],axis=1)>LMIN
    id_=np.full(len(u),-1);id_[mk]=len(v)+np.arange(mk.sum());nv=np.vstack([v,(v[eu[mk,0]]+v[eu[mk,1]])/2]);mm=id_[inv];cnt=(mm>=0).sum(1);out=[t[cnt==0]]
    q=cnt==3;a,b,c=t[q].T;x,y,z=mm[q].T;out+=[np.c_[a,x,z],np.c_[x,b,y],np.c_[z,y,c],np.c_[x,y,z]]
    for r in range(3):
        q=(cnt==1)&(mm[:,r]>=0);a,b,c=(t[q][:,(r+i)%3] for i in range(3));x=mm[q,r];out+=[np.c_[a,x,c],np.c_[x,b,c]]
        q=(cnt==2)&(mm[:,r]<0);a,b,c=(t[q][:,(r+i)%3] for i in range(3));y=mm[q,(r+1)%3];z=mm[q,(r+2)%3];out+=[np.c_[z,y,c],np.c_[a,b,y],np.c_[a,y,z]]
    return nv,np.vstack(out),mk.sum()
v=np.array(v);t=np.array(t)
for g in range(6):
    nn=norm(v,t);p=v[t];Bz=np.array([[1,1,1],[4,1,1],[1,4,1],[1,1,4],[4,4,1],[1,4,4],[4,1,4],[10,1,1],[1,10,1],[1,1,10]],float);Bz/=Bz.sum(1)[:,None]
    big=np.nonzero(np.linalg.norm(p-np.roll(p,1,1),axis=2).max(1)>LMIN)[0];X=np.stack([lb((p[big]*b[None,:,None]).sum(1),nn[big]) for b in Bz],1);seg=np.zeros(len(t),bool);seg[big[(X!=X[:,:1]).any(1)]]=True
    v,t,k0=dividi(v,t,seg);print('infittisco',g,'lati',k0,'tri',len(t))
    if k0==0:break
C=lb(v[t].mean(1),norm(v,t));m=trimesh.Trimesh(v,t,process=False);controlla(m,'dopo:')
A=m.face_adjacency;N=len(t);ar=m.area_faces
# filetti piu' sottili dell'ugello: se in un raggio di mezzo ugello il colore e' in minoranza, cede
cen=v[t].mean(1);K2=cKDTree(np.c_[cen,m.face_normals*.25]);es=np.zeros(N,bool)
for e in EY:es|=(((cen[:,0]-e[0])/(e[2]*1.1))**2+((cen[:,2]-e[1])/(e[3]*1.1))**2<1)&(cen[:,1]<e[15])
if 'linee' in Zo:
    for l in Zo['linee']:es|=(abs(cen[:,0]-l[0])<l[3]+.2)&(abs(cen[:,2]-l[1]-l[2]*((cen[:,0]-l[0])/l[3])**2)<l[4]+.15)&(cen[:,1]<l[5])
for b in BT:es|=np.linalg.norm(cen-b[:3],axis=1)<b[3]*1.2
if LO is not None:x0,x1,z0,z1,ym=LO['box'];es|=(cen[:,0]>x0)&(cen[:,0]<x1)&(cen[:,2]>z0)&(cen[:,2]<z1)&(cen[:,1]<ym+.1)
dk,ik=K2.query(np.c_[cen,m.face_normals*.25],k=60,distance_upper_bound=UG*.85,workers=6);ok=np.isfinite(dk);ik[~ok]=0;wk=ar[ik]*ok
for g in range(3):
    V=np.zeros((N,n6),np.float32)
    for j in range(60):V[np.arange(N),C[ik[:,j]]]+=wk[:,j]
    fr=V[np.arange(N),C]/(V.sum(1)+1e-12);q=(fr<.38)&~es;C[q]=V.argmax(1)[q];print('filetti',g,q.sum())
for r in range(6):
    s=C[A[:,0]]==C[A[:,1]];g=A[s];_,l=cc(sp.coo_matrix((np.ones(len(g)),(g[:,0],g[:,1])),shape=(N,N)),directed=False);a=np.bincount(l,ar);b=A[~s];x=np.r_[b,b[:,::-1]];x=x[(a[l[x[:,0]]]<np.where(es[x[:,0]],.12,.5))&(a[l[x[:,1]]]>a[l[x[:,0]]])]
    if not len(x):break
    M=sp.coo_matrix((np.ones(len(x)),(l[x[:,0]],C[x[:,1]])),shape=(len(a),n6)).toarray();ok=M.sum(1)>0;q=ok[l];C[q]=M.argmax(1)[l[q]]
print('area',np.bincount(C,ar,minlength=n6).round(1),'zone',len(a))
np.savez(D+'/stampa.npz',v=v,t=t,C=C,colori=CO)
