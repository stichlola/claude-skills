"""py 3_zone_esempio.py CARTELLA -> zone.npz
ESEMPIO COMPLETO E PROVATO: chibi 10 cm con occhiali, barba, giacca a bottoni e microfono, davanti = -Y, millimetri.
Per una figura nuova COPIALO nella cartella di lavoro e cambia campioni di colore, fasce di altezza e coordinate (si leggono con
2_campiona.py, componenti() e la mappa di profondita'). Non sono valori universali."""
import sys,os,numpy as np;sys.path.insert(0,os.environ.get('MULTICOLOR',os.path.dirname(os.path.abspath(__file__))));from base import *;from scipy import ndimage as nd
D_=sys.argv[1];d=np.load(D_+'/mesh.npz');t=d['t'];f=np.load(D_+'/facce.npz');lab=f['lab'];c=f['c'];ar=f['ar'];N=len(t)
# filamenti: 0 pelle 1 marrone 2 nero 3 blu 4 bianco 5 giallo. Piu' campioni Lab per filamento: luce, mezz'ombra, ombra
P=[(0,(75,14,27)),(0,(80,11,23)),(0,(67,15,27)),(0,(49,17,30)),(0,(48,13,27)),(0,(38,18,30)),
(1,(14,3,7)),(1,(24,3,7)),(1,(34,3,6)),(1,(21,11,16)),(1,(30,18,28)),(2,(5,0,0)),(2,(12,0,0)),(2,(20,0,0)),(2,(32,0,0)),
(3,(17,6,-19)),(3,(8,3,-13)),(3,(28,8,-28)),(4,(89,0,-3)),(4,(67,-1,-5)),(4,(48,-2,-5)),(5,(55,15,48)),(5,(42,14,40)),(5,(68,10,50))]
A,G=grafo(d['v'],t);D=distanze(lab,P,6)
z=c[:,2];D[z>50,5]=1e6;D[z>47,3]+=60;D[z<9,3]+=200;D[z<9,1]=1e6;D[z<9,0]=1e6
L=classifica(D,G);isole(L,A,ar,.5,6)
x,y,z=c.T;n=f['n'];Lum=lab[:,0]
# --- giacca, microfono, scarpe
cubo=(x>-3.6)&(x<3.25)&(y<-10.9)&(z>35.55)&(z<41.6)&((d['mi']==1)|(y<-17.3))
testa=(np.hypot(x,y+15.6)<3.6)&(z>41.2)&(z<47.6)&(y<-12);manico=(abs(x)<1.3)&(y<-13)&(z>24)&(z<29)&(L!=0)|(abs(x)<1.2)&(y<-13.5)&(z>24)&(z<26.6)
q=(z>9)&(z<50)&(L==2);L[q]=3
l,a=componenti(A,L,ar)
bt=(a[l]<5)&np.isin(L,(0,1,5))&(z>25)&(z<41)&(abs(x)>2.2)&(y<-7);B=[(sg*6.0,38.7,1.7) for sg in(-1,1)]+[(sg*3.9,27.5,1.4) for sg in(-1,1)];K0=np.zeros(N,bool)
for bx,bz,br in B: K0|=np.hypot(x-bx,z-bz)<br
K0|=(abs(x)>10.2)&(z<31.2);L[bt&K0&(L!=0)|bt&K0&(L==0)&(abs(x)<7)]=5;L[~K0&(L==5)]=3
L[(z>9)&(z<46)&(L==1)]=3
cubo&=~((L==0)&(z<36.4));L[testa|manico]=2;L[cubo]=3
L[(L==4)&(abs(x)<3.4)&(y<-12.5)&(z>32)&(z<36.4)]=0
L[(z<9)&(L==4)]=2;L[(z<4.5)]=2
nero0=(L==2)&(z>46)&(z<56)&~testa
# --- occhiali dalla profondita'
R=20;Z0=54;Wd,H=46*R,28*R;q=np.nonzero((n[:,1]<-.02)&(z>Z0)&(z<Z0+28)&(y<0))[0]
px=lambda q:(((z[q]-Z0)*R).astype(int).clip(0,H-1),((x[q]+23)*R).astype(int).clip(0,Wd-1))
M=np.full((H,Wd),9.);np.minimum.at(M,px(q),y[q]);M=nd.grey_closing(np.where(M>8,nd.minimum_filter(M,5),M),3)
occ=np.zeros((H,Wd),bool);h,_=nd.label(M>np.where(abs(np.arange(Wd)/R-23)<8,-18.2,-17.55)[None])
X,Zt=np.meshgrid(np.arange(Wd)/R-23,np.arange(H)/R+Z0);E={}
for sg,ex in((-1,-8.6),(1,9.25)):
    k=h[int((64.1-Z0)*R),int((ex+23)*R)];b=nd.binary_opening(h==k,iterations=6);b,_=nd.label(b);b=b==b[int((64.1-Z0)*R),int((ex+23)*R)];zz,xx=np.nonzero(b);print('lente',sg,b.sum()/R**2,xx.min()/R-23,xx.max()/R-23,zz.min()/R+Z0,zz.max()/R+Z0)
    dist=nd.distance_transform_edt(~b)/R;occ|=(dist<1.5)&~b;E[sg]=b
occ|=(abs(X)<3.2)&(Zt>65.4)&(Zt<67.2)|((abs(X)>15.2)&(Zt>65.6)&(Zt<68.6))
q=np.nonzero((z>Z0)&(z<Z0+28)&(y<-14))[0];p=px(q);gl=np.zeros(N,bool);F=nd.minimum_filter(M,9)[p];gl[q]=~((n[q,1]<-.45)&(y[q]>F+.55))&occ[p]&(y[q]<nd.minimum_filter(M,9)[p]+1.5)&(y[q]<np.where(abs(x[q])<8,-18.25,-16.9 ))
# pelle rivolta in avanti ma piu' indietro del piano della montatura (-19.6): e' naso o guancia, non occhiale
gl&=~((abs(x)<8)&(n[:,1]<-.3)&(y>-19.05)&(z<71))
# stanghette: sporgono dal lato della testa
TP={}
for sg in(-1,1):
    sx=x*sg;k=np.nonzero((sx>13)&(z>65.2)&(z<70)&(y>-17.5)&(y<-6))[0];bb=((y[k]+17.5)/.5).astype(int);R_=[]
    for j in range(23):
        w=k[bb==j];mx=sx[w].max();u=w[(sx[w]>mx-.35)];R_.append((y[w].mean(),mx,z[u].min(),z[u].max()))
    R_=np.array(R_);zc=np.polyfit(R_[:,0],(R_[:,2]+R_[:,3])/2,1);hh=np.median(R_[:,3]-R_[:,2])/2;xm=np.polyfit(R_[:,0],R_[:,1],1);print('stanghetta',sg,zc.round(3),hh.round(2),xm.round(3))
    gl|=(y>-19)&(y<-3.2)&(abs(z-np.polyval(zc,y))<hh+.15)&(sx>np.polyval(xm,y)-.9);TP[sg]=(zc,hh,xm)
EY=[]
# --- occhi: cupola, iride e pupilla come ellissi regolari
for sg,ex in((-1,-8.6),(1,9.25)):
    o=(z>58)&(z<70)&(y<-13)&~gl&(abs(x-ex)<5.5)&(n[:,1]<-.1);du=o&(((x-ex)/4.2)**2+((z-64.1)/3.45)**2<1)
    def ell(m):
        w=ar[m];cx,cz=np.average(x[m],weights=w),np.average(z[m],weights=w);return cx,cz,2*np.sqrt(np.average((x[m]-cx)**2,weights=w)),2*np.sqrt(np.average((z[m]-cz)**2,weights=w))
    core=du&(((x-ex)/3.3)**2+((z-64.1)/3.3)**2<1)
    i=ell(core&(Lum<52)&~((lab[:,2]>20)&(Lum>45)));pu=ell(core&(Lum<13));w=core&(Lum>75)&(z>64.6)&(abs(lab[:,2])<8)&(np.hypot(x-i[0],z-i[1])<2.2);r=ell(w);print('occhio',sg,'iride',np.round(i,2),'pupilla',np.round(pu,2),'riflesso',np.round(r,2))
    L[o&(L==4)]=0;L[o&(L==1)&(z<66.8)&E[sg][px(np.arange(N))]]=0
    IN=lambda e,g=0:du&(((x-e[0])/(e[2]+g))**2+((z-e[1])/(e[3]+g))**2<1)
    L[du]=4;EY.append((ex,64.1,4.2,3.45,*i,*pu,r[0],r[1],.72,-13))
L[(z>47.6)&(L==2)&~((abs(x)<15)&(z>60)&(z<69)&(y<-13))]=1;L[gl]=2
L[(L==3)&(z>56)]=1
# colletto e collo: le ombre nere prendono il colore dei vicini
riempi(L,nero0,G,6)
# bordi piu' lisci: 10 passate di media, tranne dove la forma decide gia'
L=liscia(L,G,6)
for sg,ex in((-1,-8.6),(1,9.25)):L[(L==2)&~gl&(z>57.5)&(z<62.6)&(y<-12)&(abs(x-ex)<7)&(((x-ex)/4.2)**2+((z-64.1)/3.45)**2>1)]=0
pp=px(np.arange(N))
for sg,ex in((-1,-8.6),(1,9.25)):L[(L==2)&E[sg][pp]&(z>57.5)&(z<62.6)&(y<-12)&(((x-ex)/4.2)**2+((z-64.1)/3.45)**2>1)]=0
k=(L==2)&(z>57)&(z<72)&(y<-12);l,a=componenti(A,k,ar)
L[k&(a[l]<1)&(z<66)]=0;l,a=isole(L,A,ar,.35,6)
k=(L==2)&(z>57)&(z<74)&(y<-12)&(abs(x)<16);lk,ak=componenti(A,k,ar);kk=k&(ak[lk]<1.3)
L[kk]=np.where(Lum[kk]>30,0,L[kk]);gl[kk]=False;sk=k&~gl&(abs(x)<4.6);L[sk]=0;L[kk&(L==2)]=np.where(z[kk&(L==2)]>69.5,1,0)
kb=(L==3)&(a[l]<1.2)
if kb.any():
    M=np.zeros(len(a));e=A[L[A[:,0]]!=L[A[:,1]]]
    for u,w in((e[:,0],e[:,1]),(e[:,1],e[:,0])):q=kb[u]&(L[w]==4);np.add.at(M,l[u[q]],1)
    L[kb&(M[l]>0)]=4
l5,a5=componenti(A,L==5,ar);BT=[]
for k in np.nonzero(a5>.8)[0]:
    q=(l5==k)&(L==5);lo,hi=c[q].min(0),c[q].max(0);BT.append((*((lo+hi)/2),max(hi-lo)/2));print('bottone',np.round(BT[-1],2),a5[k].round(2))
LX=L.copy();LX[gl]=6
np.savez(D_+'/zone.npz',L=LX,n=6,protetto=2,occhi=np.array(EY),col_occhi=[0,4,1,2],sfere=np.array(BT),col_sfere=[5,3],logo=np.array([4,3,36.3]),
    colori=['#E8B890','#5A3A28','#161618','#1F3C88','#F5F5F2','#EBB928'])
print('area mm2 per filamento',np.bincount(L,ar,minlength=6).round(1))
