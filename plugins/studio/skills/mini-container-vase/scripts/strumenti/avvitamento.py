# Avvita e svita il tappo sul corpo usando i percorsi di stampa veri. Da rifare se cambi filetto, gioco, altezza del tappo o linea.
#   py strumenti/avvitamento.py corpo.stl tappo.stl       (gioco minimo durante la svitata > 0.2, presa tirando dritto > 60% del giro)
import sys, os, tempfile; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np, trimesh, contenitore_vite as cv
N = 720; LEAD, LH = cv.LEAD, cv.LH; fc, ft = sys.argv[1:3]; H = float(trimesh.load(fc).bounds[1][2]); PL = float(trimesh.load(ft).bounds[1][2])-cv.GONNA; tmp = tempfile.mkdtemp(prefix='avv_'); cv.profili(tmp)
def leggi(f): s = cv.affetta(f, tmp); return s['S'], s['stacchi']
def mappa(S,l0,c,est):
    out=[];Z=[]
    for l in range(l0,int(S[:,0].max())):
        q=S[S[:,0]==l];t=np.linspace(0,1,12)[:,None,None];p=(q[None,:,1:3]*(1-t)+q[None,:,3:5]*t).reshape(-1,2)-c;r=np.hypot(*p.T);a=np.arctan2(p[:,1],p[:,0])%(2*np.pi);o=np.argsort(a)
        out.append(np.interp(np.arange(N)*2*np.pi/N,a[o],r[o],period=2*np.pi)+est);Z.append(.25+LH*l)
    return np.array(Z),np.array(out)
def centro(S,l):
    P=S[S[:,0]==l][:,1:3];r=np.hypot(*(P-(P.max(0)+P.min(0))/2).T);P=P[r>r.max()-1.5];return np.linalg.lstsq(np.c_[2*P,np.ones(len(P))],(P**2).sum(1),rcond=None)[0][:2]
B,sb=leggi(fc);zb,RB=mappa(B,int((H-9)/LH),centro(B,8),.35)
if 1:
    S,s=leggi(ft);c=(S[:,1:3].max(0)+S[:,1:3].min(0))/2;zl,RL=mappa(S,int(round((PL-.25)/LH))+1,c,-.35);RL=RL[:,(-np.arange(N))%N]   # visto dal corpo
    zz=np.arange(H-6.4,H+.01,.05)
    Bz=lambda z:np.array([np.interp(z,zb,RB[:,k],right=0) for k in range(0,N,3)]).T
    def gap(k,up,z=zz):
        q=H+PL+up-z;ok=(q>=PL+.1)&(q<=zl[-1]);z=z[ok];R=np.roll(RL,k,1);L=np.array([np.interp(q[ok],zl,R[:,m]) for m in range(0,N,3)]).T;return L-Bz(z)
    ks=np.arange(0,N//2,4);G=[gap(k,0).min() for k in ks];k0=ks[int(np.argmax(G))]
    lib=[k for k in range(k0-60,k0+61,2) if gap(k,0).min()>0]
    ris=[]
    for sg in(1,-1):ris.append(min(gap(int(round(k0+sg*N*up/LEAD))%N,up).min() for up in np.arange(0,6.4,.2)))
    seg=[1,-1][int(np.argmax(ris))];pas=[]
    for up in np.arange(0,6.4,.4):
        kk=int(round(k0+seg*N*up/LEAD));w=[(gap(k%N,up).min(),k-kk) for k in range(kk-36,kk+37,6)];pas.append(max(w))
    print('   svitando, fase migliore: gioco',[round(float(p[0]),2) for p in pas],'scarto gradi',[p[1]/2 for p in pas])
    M=np.array([gap(k0,up).min(0) for up in np.arange(0,3.6,.1)]);m=M.min(0)
    print(f'stacchi corpo {sb} tappo {s} | gioco chiuso {max(G):.2f}, si puo\' ruotare libero {(max(lib)-min(lib))/2 if lib else 0:.0f} gradi | svitando gioco min {min(p[0] for p in pas):.2f} | tirando dritto: prende sul {100*(m<-.3).mean():.0f}% del giro, media {-m.mean():.2f}, blocca da {np.arange(0,3.6,.1)[np.nonzero(M.min(1)<0)[0][0]]:.1f} mm')
