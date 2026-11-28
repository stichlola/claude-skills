# live-wire: Dijkstra sui bordi della mesh, costo basso nei solchi, corridoio attorno all'annotazione
import numpy as np, trimesh, time
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra
t0=time.time()
z=np.load('in.npz'); V,F,S,L=z['V'],z['F'],z['S'],z['L']
st=np.split(S,np.cumsum(L)[:-1])
loop=[st[0]]; rest=list(range(1,len(st)))
while rest:
    e=loop[-1][-1]; best=min(rest,key=lambda i:min(np.linalg.norm(st[i][0]-e),np.linalg.norm(st[i][-1]-e)))
    s=st[best]; s=s if np.linalg.norm(s[0]-e)<=np.linalg.norm(s[-1]-e) else s[::-1]; loop.append(s); rest.remove(best)
A=np.concatenate(loop)
def resample(P,step):
    Q=np.vstack([P,P[:1]]); d=np.r_[0,np.cumsum(np.linalg.norm(np.diff(Q,axis=0),axis=1))]; s=np.arange(0,d[-1],step)
    return np.stack([np.interp(s,d,Q[:,i]) for i in range(3)],1)
A=resample(A,0.5)
tm=trimesh.Trimesh(V,F,process=False); vn=tm.vertex_normals; E=tm.edges_unique
# cavita: (media vicini - v).n, poi 2 passate di media
deg=np.bincount(E.ravel(),minlength=len(V))
acc=np.zeros_like(V); np.add.at(acc,E[:,0],V[E[:,1]]); np.add.at(acc,E[:,1],V[E[:,0]])
cav=np.einsum('ij,ij->i',acc/np.maximum(deg,1)[:,None]-V,vn)
el=np.linalg.norm(V[E[:,0]]-V[E[:,1]],axis=1); cav/=np.median(el)
for _ in range(2):
    a=np.zeros(len(V)); np.add.at(a,E[:,0],cav[E[:,1]]); np.add.at(a,E[:,1],cav[E[:,0]]); cav=0.5*cav+0.5*a/np.maximum(deg,1)
cn=np.clip(cav/np.percentile(np.abs(cav),90),-1,1)        # +1 solco, -1 cresta
# corridoio
CR=4.0; ka=cKDTree(A); dA,_=ka.query(V,distance_upper_bound=CR+1)
inn=dA<=CR
ec=inn[E[:,0]]&inn[E[:,1]]; Ec=E[ec]
cm=0.5*(cn[Ec[:,0]]+cn[Ec[:,1]]); dm=0.5*(dA[Ec[:,0]]+dA[Ec[:,1]])
w=el[ec]*(0.08+((1-cm)/2)**2+0.25*(dm/CR)**2)
G=coo_matrix((w,(Ec[:,0],Ec[:,1])),shape=(len(V),len(V))).tocsr(); G=G+G.T
print('corridoio vertici',inn.sum(),'archi',len(Ec),round(time.time()-t0,1))
# ancore ogni ~10 mm, agganciate al vertice piu' concavo entro 2 mm
idxV=np.where(inn)[0]; kv=cKDTree(V[idxV])
step=20; anc=[]
for p in A[::step]:
    ii=idxV[kv.query_ball_point(p,2.0)]
    if len(ii)==0: ii=idxV[[kv.query(p)[1]]]
    anc.append(ii[np.argmax(cn[ii]-0.3*np.linalg.norm(V[ii]-p,axis=1)/2)])
path=[]
for i in range(len(anc)):
    s,t=anc[i],anc[(i+1)%len(anc)]
    _,pred=dijkstra(G,directed=False,indices=s,return_predecessors=True,limit=60)
    seq=[t]
    while seq[-1]!=s and pred[seq[-1]]>=0: seq.append(pred[seq[-1]])
    if seq[-1]!=s: print('salto',i); seq=[t,s]
    path+=seq[::-1][:-1]
P=V[np.array(path)]
P=(np.roll(P,1,0)+2*P+np.roll(P,-1,0))/4
dd=cKDTree(A).query(P)[0]
print('punti',len(P),'dist da annotazione media/max',round(dd.mean(),2),round(dd.max(),2),'cavita media linea',round(cn[path].mean(),2),'vs annotazione',round(cn[cKDTree(V).query(A)[1]].mean(),2))
np.save('linea.npy',resample(P,0.5)); print('tempo',round(time.time()-t0,1))
