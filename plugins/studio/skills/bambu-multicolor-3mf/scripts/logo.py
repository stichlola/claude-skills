"""py logo.py CARTELLA x0 x1 z0 z1 ymax soglia taglio_z -> logo.npz
Logo piatto sul davanti (-Y): ridisegna la texture vista di fronte a 60 px/mm, la liscia e ne tiene la maschera chiara."""
import sys,numpy as np
from scipy import ndimage as nd
from PIL import Image
D=sys.argv[1];x0,x1,z0,z1,ym,so,tz=map(float,sys.argv[2:9]);d=np.load(D+'/mesh.npz');f=np.load(D+'/facce.npz');c=f['c'];q=(c[:,0]>x0)&(c[:,0]<x1)&(c[:,2]>z0)&(c[:,2]<z1)&(c[:,1]<ym)&(f['n'][:,1]<-.8)
v=d['v'];t=d['t'][q];uv=d['uv'][q];im=d['img'].astype(np.float32).mean(2);h,w=im.shape;R=60;Z,X=int((z1-z0)*R),int((x1-x0)*R);S=np.zeros((Z,X));K=S.copy();r=np.random.default_rng(0)
for _ in range(400):
    b=r.dirichlet([1,1,1],len(t));p=(v[t]*b[:,:,None]).sum(1);u=(uv*b[:,:,None]).sum(1);i=(((p[:,2]-z0)*R).astype(int).clip(0,Z-1),((p[:,0]-x0)*R).astype(int).clip(0,X-1));np.add.at(S,i,im[(u[:,1]%1*h).astype(int)%h,(u[:,0]%1*w).astype(int)%w]);np.add.at(K,i,1)
M=nd.gaussian_filter(S,2.6)/(nd.gaussian_filter(K,2.6)+1e-6)>so;M[:max(0,int((tz-z0)*R))]=0;l,_=nd.label(M);a=np.bincount(l.ravel());M=nd.gaussian_filter(((a[l]>600)&M).astype(float),2.2)>.5
np.savez(D+'/logo.npz',M=M,box=np.array([x0,x1,z0,z1,ym]),R=R);Image.fromarray((M[::-1]*255).astype(np.uint8)).save(D+'/logo.png')
