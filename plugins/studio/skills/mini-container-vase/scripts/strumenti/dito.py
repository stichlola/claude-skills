# Quanto deve schiacciarsi un dito per prendere la basetta da sotto. py strumenti/dito.py <aria tra basetta e parete> [...]
# Taratura: con 8.5 mm di aria un medio normale (12.5-14) entrava a fatica, e il modello da' 0.6-1.8 mm di schiacciamento.
# sezione radiale: dito che scende tra parete/filetto del tappo e basetta (z=0 fondo del tappo), polpastrello che prende lo spigolo sotto della basetta
import numpy as np
PED=2.88;ALT=12.58
def spess(s,T): return np.where(s<=0,0,np.where(s<14,T*np.sqrt(np.clip(1-(1-np.clip(s,0,14)/14)**2,0,1)),T))
zz=np.linspace(0,3.7,38);base=np.c_[np.interp(zz,[0,.2,1.2,2.1,3.0,3.7],[14.9,15,14.71,14.45,13.95,13.6]),zz+PED]
def parete(R): # R = raggio interno liscio del tappo; il filetto sporge 1.4 da z 7.4 in su
    z=np.linspace(0,ALT,120);return np.c_[np.where(z>7.4,R-1.4,R),z]
def pen(P,x0,z0,a,T):          # quanto un punto entra nel dito, misurato in largo
    d=P-[x0,z0];s=d[:,0]*np.sin(a)+d[:,1]*np.cos(a);y=d[:,0]*np.cos(a)-d[:,1]*np.sin(a);return np.where((s>0)&(s<40),spess(s,T)/2-np.abs(y),-9),y
def schiaccio(R,T,presa=1.5,off=0):
    best=(99,)
    for a in np.radians(np.arange(0,41,2)):
        for z0 in np.arange(.2,2.3,.4):
            b=base-[off,0];lo,hi=5.,40.
            for _ in range(28):           # x del dito tale che la basetta entri nel polpastrello di 'presa'
                m=(lo+hi)/2;p,y=pen(b,m,z0,a,T);dentro=(p.max()>presa) or m<b[:,0].max()-3;lo,hi=(m,hi) if dentro else (lo,m)
            p,y=pen(parete(R),hi,z0,a,T);v=p.max()
            fuori=0 if v>-9 else 0
            if v<best[0]:best=(v,np.degrees(a),z0,hi)
    return best
if __name__=='__main__':
    import sys
    for A in map(float,sys.argv[1:] or ('8.5','12.5')):
        print(f'aria {A}:',', '.join(f'dito {T} mm -> {schiaccio(15.05+A,T)[0]:+.1f}' for T in(11,12.5,14,15.5)),'(+ = si schiaccia, - = avanza spazio)')
