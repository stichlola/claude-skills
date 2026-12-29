"""Attrezzi comuni per il passo 3 (zone di colore sulla mesh densa)."""
import numpy as np,trimesh,scipy.sparse as sp
from scipy.sparse.csgraph import connected_components as cc
def grafo(v,t):
    """vicini attraverso le cuciture UV: senza saldatura ogni isola UV e' un pezzo a parte e la pulizia non passa"""
    _,i=np.unique(np.round(v*1e3).astype(np.int64),axis=0,return_inverse=True);A=trimesh.graph.face_adjacency(faces=i.ravel()[t]);N=len(t);w=np.ones(len(A)*2,np.float32)
    G=sp.csr_matrix((w,(np.r_[A[:,0],A[:,1]],np.r_[A[:,1],A[:,0]])),shape=(N,N));return A,sp.diags(1/np.maximum(np.asarray(G.sum(1)).ravel(),1)).astype(np.float32)@G
def distanze(lab,campioni,n):
    """campioni: [(filamento,(L,a,b)),...]; piu' campioni per filamento (luce, ombra). La luminosita' pesa meno del tono."""
    D=np.full((len(lab),n),1e9,np.float32);W=np.array([.55,1.3,1.3],np.float32)
    for k,q in campioni:D[:,k]=np.minimum(D[:,k],(((lab-np.array(q,np.float32))*W)**2).sum(1))
    return D
def classifica(D,G,passate=12):
    S=np.exp(-D/60);S/=S.sum(1,keepdims=True)+1e-9
    for _ in range(passate):S=.5*S+.5*(G@S)
    return S.argmax(1)
def componenti(A,m,ar):
    g=A[m[A[:,0]]&m[A[:,1]]] if m.dtype==bool else A[m[A[:,0]]==m[A[:,1]]];_,l=cc(sp.coo_matrix((np.ones(len(g)),(g[:,0],g[:,1])),shape=(len(m),)*2),directed=False);return l,np.bincount(l,ar*(m if m.dtype==bool else 1))
def isole(L,A,ar,lim,n,giri=6):
    """le isole sotto lim mm2 prendono il colore del vicino piu' grande"""
    for _ in range(giri):
        l,a=componenti(A,L,ar);b=A[L[A[:,0]]!=L[A[:,1]]];e=np.r_[b,b[:,::-1]];e=e[(a[l[e[:,0]]]<lim)&(a[l[e[:,1]]]>a[l[e[:,0]]])]
        if not len(e):break
        M=sp.coo_matrix((np.ones(len(e)),(l[e[:,0]],L[e[:,1]])),shape=(len(a),n)).toarray();ok=M.sum(1)>0;q=ok[l];L[q]=M.argmax(1)[l[q]]
    return componenti(A,L,ar)
def riempi(L,vuoti,G,n):
    """ombre della texture (nero nel colletto): cancellate e riempite dai vicini"""
    S=np.eye(n,dtype=np.float32)[L];S[vuoti]=0
    for _ in range(400):
        m=S.sum(1)==0
        if not m.any():break
        S[m]=(G@S)[m]
    L[vuoti]=S.argmax(1)[vuoti]
def liscia(L,G,n,passate=10):
    S=np.eye(n,dtype=np.float32)[L]
    for _ in range(passate):S=.4*S+.6*(G@S)
    return S.argmax(1)
def ellisse(x,z,ar,m):
    w=ar[m];a,b=np.average(x[m],weights=w),np.average(z[m],weights=w);return a,b,2*np.sqrt(np.average((x[m]-a)**2,weights=w)),2*np.sqrt(np.average((z[m]-b)**2,weights=w))
