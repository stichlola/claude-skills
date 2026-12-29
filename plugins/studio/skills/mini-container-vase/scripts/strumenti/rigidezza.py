# Durezza del corpo premuto tra due dita (aperto, chiuso) e dall'alto, per confrontare i motivi TRA LORO: i valori assoluti non sono tarati.
#   py strumenti/rigidezza.py 25.6 45 prisma liscio righe      (raggio liscio R0, altezza, motivi)
# guscio sottile lineare (membrana CST + cerniere di flessione): confronto RELATIVO di rigidezza, parete 0.7
import os,sys;sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..'))
import contenitore_vite as cv
import numpy as np,scipy.sparse as sp
from scipy.sparse.linalg import splu
R0,ALT=float(sys.argv[1]),float(sys.argv[2]);D={}
for k in sys.argv[3:]:
    z0,_,G=cv.griglia_corpo(R0,ALT,k);D[k]=np.repeat(G,2,1)
E,nu,t=2500.,.35,.7
def rig(R):
    zi=np.linspace(0,ALT,int(ALT*1.82));st=4;Rr=np.array([np.interp(zi,z0,R[:,j]) for j in range(0,R.shape[1],st)]).T-.35;m,n=Rr.shape;th=np.arange(n)*2*np.pi/n
    X=np.stack([Rr*np.cos(th),Rr*np.sin(th),np.repeat(zi[:,None],n,1)],-1).reshape(-1,3);i=np.arange(m-1)[:,None]*n;j=np.arange(n)[None];jn=(j+1)%n
    a,b,c,d=(i+j).ravel(),(i+jn).ravel(),(i+n+jn).ravel(),(i+n+j).ravel();alt=((np.arange(m-1)[:,None]+j)%2==0).ravel()
    F=np.concatenate([np.where(alt[:,None],np.c_[a,b,c],np.c_[a,b,d]),np.where(alt[:,None],np.c_[a,c,d],np.c_[b,c,d])])
    p=X[F];e1=p[:,1]-p[:,0];u=e1/np.linalg.norm(e1,axis=1)[:,None];nn=np.cross(e1,p[:,2]-p[:,0]);A2=np.linalg.norm(nn,axis=1);nn/=A2[:,None];v=np.cross(nn,u);Ar=A2/2
    q=np.stack([np.einsum('fij,fj->fi',p-p[:,:1],u),np.einsum('fij,fj->fi',p-p[:,:1],v)],-1)
    bx=np.stack([q[:,1,1]-q[:,2,1],q[:,2,1]-q[:,0,1],q[:,0,1]-q[:,1,1]],1)/A2[:,None];by=np.stack([q[:,2,0]-q[:,1,0],q[:,0,0]-q[:,2,0],q[:,1,0]-q[:,0,0]],1)/A2[:,None]
    B=np.zeros((len(F),3,9))
    for k in range(3):B[:,0,3*k:3*k+3]=bx[:,k,None]*u;B[:,1,3*k:3*k+3]=by[:,k,None]*v;B[:,2,3*k:3*k+3]=by[:,k,None]*u+bx[:,k,None]*v
    C=E/(1-nu**2)*np.array([[1,nu,0],[nu,1,0],[0,0,(1-nu)/2]]);Ke=np.einsum('fki,kl,flj,f->fij',B,C,B,Ar*t)
    dof=(3*F[:,:,None]+np.arange(3)).reshape(-1,9);I=[np.repeat(dof,9,1).ravel()];J=[np.tile(dof,(1,9)).ravel()];V=[Ke.ravel()]
    ed={}
    for f,(x,y,w) in enumerate(F):
        for s,e,o in((x,y,w),(y,w,x),(w,x,y)):ed.setdefault((min(s,e),max(s,e)),[]).append((o,f))
    H=np.array([(k[0],k[1],q[0][0],q[1][0],q[0][1],q[1][1]) for k,q in ed.items() if len(q)==2])
    x0,x1,x2,x3=(X[H[:,k]] for k in range(4));e=x1-x0;L=np.linalg.norm(e,axis=1);
    def nrm(w):
        g=np.cross(e,w-x0);return g/np.linalg.norm(g,axis=1)[:,None],np.linalg.norm(g,axis=1)/L
    n2,h2=nrm(x2);n3,h3=nrm(x3);n3=-n3
    g2=n2/h2[:,None];g3=n3/h3[:,None];s2=np.einsum('ij,ij->i',x2-x0,e)/L**2;s3=np.einsum('ij,ij->i',x3-x0,e)/L**2
    g=np.concatenate([-(1-s2)[:,None]*g2-(1-s3)[:,None]*g3,-s2[:,None]*g2-s3[:,None]*g3,g2,g3],1)
    kb=E*t**3/12/(1-nu**2)*3*L**2/(Ar[H[:,4]]+Ar[H[:,5]]);Kh=np.einsum('fi,fj,f->fij',g,g,kb);dh=(3*H[:,:4,None]+np.arange(3)).reshape(-1,12)
    I.append(np.repeat(dh,12,1).ravel());J.append(np.tile(dh,(1,12)).ravel());V.append(Kh.ravel())
    nd=3*len(X);Kg=sp.csc_matrix((np.concatenate(V),(np.concatenate(I),np.concatenate(J))),(nd,nd));out=[]
    for chiuso in(0,1):
        fx=np.zeros(nd,bool);fx[:3*n]=1
        if chiuso:
            top=np.arange((m-1)*n,m*n);fx[3*top]=fx[3*top+1]=1
        fr=np.nonzero(~fx)[0];lu=splu(Kg[fr][:,fr].tocsc());r=[]
        for a0 in(0,np.pi/16,np.pi/4,np.pi/2):                     # due dita opposte a meta' altezza, macchia 10 mm
            f=np.zeros(nd)
            for s,ac in((1,a0),(1,a0+np.pi)):
                w=np.exp(-((((np.arctan2(X[:,1],X[:,0])-ac+np.pi)%(2*np.pi)-np.pi)*R0)**2+(X[:,2]-(.467*ALT if chiuso else ALT-11))**2)/25);w/=w.sum();f[0::3]-=w*np.cos(ac);f[1::3]-=w*np.sin(ac)
            U=np.zeros(nd);U[fr]=lu.solve(f[fr]);r.append(2/(f@U))
        out.append(r)
    top=np.arange((m-1)*n,m*n);f=np.zeros(nd);f[3*top+2]=-1/n;fx=np.zeros(nd,bool);fx[:3*n]=1;fx[3*top]=fx[3*top+1]=1;fr=np.nonzero(~fx)[0];U=np.zeros(nd);U[fr]=splu(Kg[fr][:,fr].tocsc()).solve(f[fr]);out.append([1/(f@U)])
    return out
if __name__=='__main__':
    for k in D:o=rig(D[k]);print(k.ljust(8),'aperto min %.1f N/mm (%s)'%(min(o[0]),' '.join('%.1f'%x for x in o[0])),'| chiuso min %.1f (%s)'%(min(o[1]),' '.join('%.1f'%x for x in o[1])),'| verticale %.0f'%o[2][0],flush=True)
