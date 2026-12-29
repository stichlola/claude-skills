# Motivi del corpo. Ogni motivo riceve la griglia (Z, TH), il raggio liscio R0 e le quote della zona decorata, e restituisce il raggio esterno.
# Per aggiungerne uno: scrivi la funzione, mettila in MOTIVI, poi confronta la durezza con strumenti/rigidezza.py.
# applica() pensa al resto: arrotonda appena gli spigoli, limita la pendenza (vase mode), lascia lisce base e fascia della vite.
import math, numpy as np
from scipy.ndimage import gaussian_filter
P = 2*np.pi
def ss(t): t = np.clip(t, 0, 1); return t*t*(3-2*t)
def sfuma(Z, zb, zt, a=2.6): return np.minimum(ss((Z-zb-.3)/a), ss((zt-.3-Z)/a))

def liscio(Z, TH, R0, zb, zt): return np.full(Z.shape, float(R0))
def prisma(Z, TH, R0, zb, zt):
    """facce piane che girano (9 a R0 25.6). Il numero cresce con la radice del raggio: la profondita' resta uguale."""
    n = max(6, round(9*math.sqrt(R0/25.6))); giro = math.radians(48)*25.6/R0*(Z-zb)/32
    u = ((n*(TH+giro)/P+.5) % 1-.5)*P/n; return R0+sfuma(Z, zb, zt)*((R0+1.55)*np.cos(np.pi/n)/np.cos(u)-R0)
def righe(Z, TH, R0, zb, zt):
    n = round(P*R0/5.25); u = np.abs((n*TH/P+.5) % 1-.5)*2; return R0+sfuma(Z, zb, zt, 2.4)*(1.25-2.5*ss((u-.45)/.42))
def esagoni(Z, TH, R0, zb, zt):
    n = round(P*R0/9.7); w = P*R0/n; D = np.full(Z.shape, 99.)
    for r in range(-1, int((zt-zb)/(w*.866))+2):
        dx = np.abs((n*TH/P+.5*(r % 2)+.5) % 1-.5)*w; dy = np.abs(Z-(zb+1.5+r*w*.866)); D = np.minimum(D, np.maximum(dx, dx*.5+dy*.866))
    return R0+sfuma(Z, zb, zt, 2.4)*(1.0-2.1*ss((D-(w/2-1.55))/1.45))
MOTIVI = {'prisma': prisma, 'righe': righe, 'esagoni': esagoni, 'liscio': liscio}

def applica(nome, z, th, R0, zb, zt, tondo=.12, gradi=38):
    TH, Z = np.meshgrid(th, z); X = MOTIVI[nome](Z, TH, R0, zb, zt); fermo = (z <= zb) | (z >= zt); X[fermo] = R0
    X = gaussian_filter(X, (tondo/.25, tondo/(P*R0/len(th))), mode=('nearest', 'wrap')); X[fermo] = R0; t = math.tan(math.radians(gradi)); i = np.nonzero(~fermo)[0]
    for k in i: X[k] = np.minimum(X[k], X[k-1]+t*(z[k]-z[k-1]))
    for k in i[::-1]: X[k] = np.minimum(X[k], X[k+1]+t*(z[k+1]-z[k]))
    return X
