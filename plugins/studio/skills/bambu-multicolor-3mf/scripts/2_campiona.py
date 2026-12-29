"""py 2_campiona.py CARTELLA  -> facce.npz (colore Lab, centro, normale, area) e i colori presenti per fascia di altezza,
da cui si scelgono i campioni di ogni filamento."""
import sys,numpy as np
from scipy.cluster.vq import kmeans2
D=sys.argv[1];d=np.load(D+'/mesh.npz');v,t,uv,img=d['v'],d['t'],d['uv'],d['img'];H,W=img.shape[:2];C=[]
for b in ([1/3]*3,[.7,.15,.15],[.15,.7,.15],[.15,.15,.7]):
    p=(uv*np.array(b)[None,:,None]).sum(1);C.append(img[np.clip((p[:,1]%1*H).astype(int),0,H-1),np.clip((p[:,0]%1*W).astype(int),0,W-1)])
rgb=np.median(np.stack(C),0)/255;lin=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)@np.array([[.4124,.2126,.0193],[.3576,.7152,.1192],[.1805,.0722,.9505]])/np.array([.95047,1,1.08883])
f=np.where(lin>.008856,np.cbrt(lin),7.787*lin+16/116);lab=np.c_[116*f[:,1]-16,500*(f[:,0]-f[:,1]),200*(f[:,1]-f[:,2])].astype(np.float32)
c=v[t].mean(1);n=np.cross(v[t[:,1]]-v[t[:,0]],v[t[:,2]]-v[t[:,0]]);a=np.linalg.norm(n,axis=1);n/=a[:,None]+1e-12
np.savez(D+'/facce.npz',lab=lab,c=c.astype(np.float32),n=n.astype(np.float32),ar=(a/2).astype(np.float32))
z=c[:,2];E=np.linspace(z.min(),z.max(),5);r=np.random.default_rng(0)
for lo,hi in zip(E,E[1:]):
    q=np.nonzero((z>=lo)&(z<=hi))[0];s=r.choice(q,min(40000,len(q)));m,l=kmeans2(lab[s],8,seed=1,minit='++');print('z %.0f-%.0f'%(lo,hi))
    for i in np.argsort(-np.bincount(l,minlength=8)):
        if (l==i).any():print('   Lab',m[i].round().astype(int).tolist(),'%.1f%%'%(100*(l==i).mean()),'centro',c[s][l==i].mean(0).round(0).tolist())
