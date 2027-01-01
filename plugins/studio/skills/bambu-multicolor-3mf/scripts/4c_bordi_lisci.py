"""py 4c_bordi_lisci.py CARTELLA [sigma_mm=0.32] -> stampa.npz con bordi colore lisci (quella di prima resta in stampa_dentini.npz)
Diffonde i colori sulla superficie e TAGLIA i triangoli sul confine; occhi, linee e bottoni sono tagliati sulle loro curve esatte. La mesh resta chiusa."""
import sys,os,shutil,numpy as np,trimesh,scipy.sparse as sp
from scipy.sparse.linalg import splu
from concurrent.futures import ThreadPoolExecutor
D=sys.argv[1];SB=float(sys.argv[2]) if len(sys.argv)>2 else .32;SO=.12
z=np.load(D+'/stampa.npz');v,t,C=z['v'],z['t'],z['C'].copy();Zo=np.load(D+'/zone.npz');EY,BT=Zo['occhi'],Zo['sfere'];LI=Zo['linee'] if 'linee' in Zo else [];K0=int(Zo['protetto']);NC=len(z['colori']);fr=z['fissa'].copy() if 'fissa' in z.files else np.zeros(len(t),bool);mont=fr.any()
def occhio(p):
    r=np.zeros(len(p),bool)
    for e in EY:r|=(((p[:,0]-e[0])/(e[2]*1.12))**2+((p[:,2]-e[1])/(e[3]*1.25))**2<1)&(p[:,1]<e[15])
    return r
c=v[t].mean(1);oc=occhio(c);ig=(C==K0)&~oc&~fr if mont else np.zeros(len(t),bool) # parte ingrossata: il suo colore fuori di li' e' sbavatura
if 'logo' in Zo and os.path.exists(D+'/logo.npz'):x0,x1,z0,z1,ym=np.load(D+'/logo.npz')['box'];fr|=(c[:,0]>x0)&(c[:,0]<x1)&(c[:,2]>z0)&(c[:,2]<z1)&(c[:,1]<ym+.1) # logo: maschera gia' esatta, non si tocca
fo=lambda e,k:(lambda p:np.where(p[:,1]<e[15],((p[:,0]-e[k])/e[k+2])**2+((p[:,2]-e[k+1])/e[k+3])**2-1,1.))
fr_=lambda e:(lambda p:np.where(p[:,1]<e[15],((p[:,0]-e[12])**2+(p[:,2]-e[13])**2)/e[14]**2-1,1.))
def fl(l):
    def g(p):u=(p[:,0]-l[0])/l[3];return np.where((p[:,1]<l[5])&(abs(u)<1),abs(p[:,2]-l[1]-l[2]*u*u)-l[4]*np.sqrt((1-u**4).clip(0)),1.)
    return g
CUR=[g for e in EY for g in(fo(e,0),fo(e,4),fo(e,8),fr_(e))]+[fl(l) for l in LI]+[(lambda p,b=b:np.linalg.norm(p-b[:3],axis=1)/(b[3]*1.04)-1) for b in BT]
for e in EY:ig|=(fo(e,0)(c)<0)&~fr
for b in BT:ig|=(np.linalg.norm(c-b[:3],axis=1)<b[3]*1.04)&~fr
for l in LI:ig|=(fl(l)(c)<.12)&(C==int(l[6]))&~fr
print('nero sbavato tolto',ig.sum())
m=trimesh.Trimesh(v,t,process=False);ar=m.area_faces;nf=~fr;T=t[nf];N=len(v);p=v[T];I=[];J=[];W=[]
for k in range(3):
    a,b=p[:,(k+1)%3]-p[:,k],p[:,(k+2)%3]-p[:,k];ct=((a*b).sum(1)/(np.linalg.norm(np.cross(a,b),axis=1)+1e-12)).clip(0.02,20)/2;s=np.where(oc[nf],SO,SB)**2*ct;i,j=T[:,(k+1)%3],T[:,(k+2)%3];I+=[i,j];J+=[j,i];W+=[s,s]
L=sp.coo_matrix((np.concatenate(W),(np.concatenate(I),np.concatenate(J))),shape=(N,N)).tocsr();L=sp.diags(np.asarray(L.sum(1)).ravel())-L
w=np.where(ig,1e-4,1.)*ar;w[fr]=0;inc=lambda x:np.bincount(t.ravel(),np.repeat(x,3)/3,minlength=N);M=inc(w);S=splu((sp.diags(M+1e-9)+L).tocsc());ks=[k for k in np.unique(C[nf])]
U=np.array(list(ThreadPoolExecutor(3).map(lambda k:S.solve(inc(np.where((C==k)&~ig,w,0))),ks))).T;U/=U.sum(1)[:,None]+1e-15;lab=U.argmax(1)
E=np.sort(np.stack([t,np.roll(t,-1,1)],-1).reshape(-1,2),1);u,inv=np.unique(E[:,0]*N+E[:,1],return_inverse=True);inv=inv.reshape(-1,3);eu=np.c_[u//N,u%N]
vivo=np.zeros(len(u),bool);vivo[inv[nf].ravel()]=True;mk=vivo&(lab[eu[:,0]]!=lab[eu[:,1]]);a,b=eu[mk].T;la,lb=lab[a],lab[b];r=np.arange(len(a));da=U[a,la]-U[a,lb];db=U[b,lb]-U[b,la];s=(da/(da+db+1e-15)).clip(.1,.9)[:,None]
nv=np.vstack([v,v[a]*(1-s)+v[b]*s]);Un=np.vstack([U,U[a]*(1-s)+U[b]*s]);id_=np.full(len(u),-1);id_[mk]=N+r;mm=id_[inv];n=(mm>=0).sum(1);O=[];F=[];own=np.arange(len(t))
def add(q,*ts):
    for x in ts:O.append(np.c_[x]);F.append(own[q])
q=n==0;add(q,t[q]);q=n==3;A_,B_,C_=t[q].T;x,y,w_=mm[q].T;add(q,np.c_[A_,x,w_],np.c_[x,B_,y],np.c_[w_,y,C_],np.c_[x,y,w_])
for k in range(3):
    q=(n==1)&(mm[:,k]>=0);A_,B_,C_=(t[q][:,(k+i)%3] for i in range(3));x=mm[q,k];add(q,np.c_[A_,x,C_],np.c_[x,B_,C_])
    q=(n==2)&(mm[:,k]<0);A_,B_,C_=(t[q][:,(k+i)%3] for i in range(3));y=mm[q,(k+1)%3];w_=mm[q,(k+2)%3];add(q,np.c_[w_,y,C_],np.c_[A_,B_,y],np.c_[A_,y,w_])
t2=np.vstack(O);f=np.concatenate(F)
# colore: vertici originali dicono il lato, i punti di taglio no
ori=t2<N;V=np.zeros((len(t2),len(ks)));
for k in range(3):V[np.arange(len(t2)),lab[np.where(ori[:,k],t2[:,k],0)]]+=ori[:,k]*10
V+=Un[t2].mean(1);C2=np.array(ks)[V.argmax(1)];C2=np.where(fr[f],C[f],C2);fr2=fr[f]
# macchioline sotto 0.25 mm2
m2=trimesh.Trimesh(nv,t2,process=False);A=m2.face_adjacency;from scipy.sparse.csgraph import connected_components as cc
for g in range(4):
    s_=C2[A[:,0]]==C2[A[:,1]];_,l=cc(sp.coo_matrix((np.ones(s_.sum()),(A[s_,0],A[s_,1])),shape=(len(t2),)*2),directed=False);aa=np.bincount(l,m2.area_faces);bb=A[~s_];x=np.r_[bb,bb[:,::-1]];x=x[(aa[l[x[:,0]]]<.25)&(aa[l[x[:,1]]]>aa[l[x[:,0]]])&~fr2[x[:,0]]]
    if not len(x):break
    H=sp.coo_matrix((np.ones(len(x)),(l[x[:,0]],C2[x[:,1]])),shape=(len(aa),NC)).tocsr();ok=np.asarray(H.sum(1)).ravel()>0;best=np.asarray(H.argmax(1)).ravel();qq=ok[l]&~fr2;C2[qq]=best[l[qq]]
def taglia(v,t,C,fr,g):
    """taglia i triangoli lungo g=0 (radice trovata per bisezione sul lato)"""
    N=len(v);E=np.sort(np.stack([t,np.roll(t,-1,1)],-1).reshape(-1,2),1);u,inv=np.unique(E[:,0]*N+E[:,1],return_inverse=True);inv=inv.reshape(-1,3);eu=np.c_[u//N,u%N];G=g(v);mk=(G[eu[:,0]]<0)!=(G[eu[:,1]]<0);vivo=np.zeros(len(u),bool);vivo[inv[~fr].ravel()]=True;mk&=vivo
    a,b=eu[mk].T;lo=np.zeros(len(a));hi=np.ones(len(a));sa=G[a]<0
    for _ in range(25):h=(lo+hi)/2;x=(g(v[a]+(v[b]-v[a])*h[:,None])<0)==sa;lo=np.where(x,h,lo);hi=np.where(x,hi,h)
    ok=((lo>.03)&(lo<.97));im=np.nonzero(mk)[0];mk[im[~ok]]=False;h=lo[ok][:,None];nv=np.vstack([v,v[a[ok]]*(1-h)+v[b[ok]]*h]);id_=np.full(len(u),-1);id_[mk]=N+np.arange(ok.sum());mm=id_[inv];n=(mm>=0).sum(1);O=[];F=[];own=np.arange(len(t))
    def add(q,*ts):
        for x in ts:O.append(x);F.append(own[q])
    q=n==0;add(q,t[q]);q=n==3;A,B,D=t[q].T;x,y,w=mm[q].T;add(q,np.c_[A,x,w],np.c_[x,B,y],np.c_[w,y,D],np.c_[x,y,w])
    for k in range(3):
        q=(n==1)&(mm[:,k]>=0);A,B,D=(t[q][:,(k+i)%3] for i in range(3));x=mm[q,k];add(q,np.c_[A,x,D],np.c_[x,B,D])
        q=(n==2)&(mm[:,k]<0);A,B,D=(t[q][:,(k+i)%3] for i in range(3));y=mm[q,(k+1)%3];w=mm[q,(k+2)%3];add(q,np.c_[w,y,D],np.c_[A,B,y],np.c_[A,y,w])
    f=np.concatenate(F);return nv,np.vstack(O),C[f],fr[f]
for g in CUR:nv,t2,C2,fr2=taglia(nv,t2,C2,fr2,g)
k=nv[t2].mean(1);nn=trimesh.Trimesh(nv,t2,process=False).face_normals
if len(EY):pelle,bianco,iride,pup=Zo['col_occhi']
for e in EY:
    du=(fo(e,0)(k)<0)&~fr2&(nn[:,1]<-.05);C2[du]=bianco;C2[du&(fo(e,4)(k)<0)]=iride;C2[du&(fo(e,8)(k)<0)]=pup;C2[du&(fr_(e)(k)<0)]=bianco
for r_ in LI:C2[(fl(r_)(k)<0)&~fr2&(nn[:,1]<.2)]=int(r_[6])
for b in BT:C2[(np.linalg.norm(k-b[:3],axis=1)<b[3]*1.04)&~fr2]=int(Zo['col_sfere'][0])
vo,to,Co=v,t,C;v,t=nv,t2
u=v.copy()
# unisce solo i vertici ai capi dei lati a lunghezza zero; i doppioni che si toccano soltanto si scostano di 2 micron
L=np.arange(len(v))
for a_,b_ in((0,1),(1,2),(2,0)):
    q=np.linalg.norm(v[t[:,a_]]-v[t[:,b_]],axis=1)<1e-7;x=np.sort(t[q][:,[a_,b_]],1);L[x[:,1]]=L[x[:,0]]
t=L[t];k=(t[:,0]!=t[:,1])&(t[:,1]!=t[:,2])&(t[:,0]!=t[:,2]);t,C2,fr2=t[k],C2[k],fr2[k];us,t=np.unique(t,return_inverse=True);t=t.reshape(-1,3);u=u[us]
_,i,n=np.unique(u.round(6),axis=0,return_inverse=True,return_counts=True);d=np.nonzero(n[i.ravel()]>1)[0];nn=trimesh.Trimesh(u,t,process=False).vertex_normals;u[d]-=nn[d]*.002;print('scostati',len(d))
# triangoli quasi nulli: accorcia il lato piu' corto, solo se la mesh resta chiusa (2 vicini in comune)
for _ in range(5):
    bad=np.nonzero(trimesh.Trimesh(u,t,process=False).area_faces<1e-8)[0]
    if not len(bad):break
    for j in bad:
        x=t[j]
        if len(set(x))<3:continue
        y=np.linalg.norm(u[x]-u[np.roll(x,-1)],axis=1);
        for r_ in np.argsort(y):
            a_,b_=x[r_],x[(r_+1)%3];na,nb=(t==a_).any(1),(t==b_).any(1)
            if y[r_]<.05 and len(np.setdiff1d(np.intersect1d(t[na],t[nb]),[a_,b_]))==2:t[t==b_]=a_;k=(t[:,0]!=t[:,1])&(t[:,1]!=t[:,2])&(t[:,0]!=t[:,2]);t[~k]=-1;break
    k=t[:,0]>=0;t,C2,fr2=t[k],C2[k],fr2[k];us,t=np.unique(t,return_inverse=True);t=t.reshape(-1,3);u=u[us]
nv,t2=u,t;m2=trimesh.Trimesh(nv,t2,process=False)
def lung(vv,tt,cc_):
    mm_=trimesh.Trimesh(vv,tt,process=False);a=mm_.face_adjacency;e=mm_.face_adjacency_edges;s=cc_[a[:,0]]!=cc_[a[:,1]];return np.linalg.norm(vv[e[s,0]]-vv[e[s,1]],axis=1).sum()
e=np.unique(np.sort(t2[:,[0,1,1,2,2,0]].reshape(-1,2),1),axis=0,return_counts=True)[1]
print('mm',m2.extents.round(2),'tri',len(t2),'doppi',len(nv)-len(np.unique(nv,axis=0)),'aperti',(e==1).sum(),'nonman',(e>2).sum(),'degeneri',(m2.area_faces<1e-9).sum(),'min area',m2.area_faces.min(),'pezzi',m2.body_count)
print('lunghezza bordi mm',lung(vo,to,Co).round(1),'->',lung(nv,t2,C2).round(1),'aree',np.bincount(C,ar,minlength=NC).round(1),'->',np.bincount(C2,m2.area_faces,minlength=NC).round(1))
shutil.copy(D+'/stampa.npz',D+'/stampa_dentini.npz');np.savez(D+'/stampa.npz',v=nv,t=t2,C=C2,colori=z['colori'])
