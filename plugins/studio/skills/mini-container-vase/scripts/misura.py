# Misura la basetta tonda di una miniatura (STL in mm) e ne ricava la clip, trasferendo la clip 5 (provata il 29/12/2026 su basetta 30).
import numpy as np, trimesh
LH = .32; FLOOR = .25+4*LH; PED = 7*LH
class NonAdatta(Exception): pass
def carica(f):
    """porta il modello con la basetta in basso (Z in alto) e centrata; restituisce mesh e profilo della basetta"""
    m0 = trimesh.load(f, force='mesh'); m0.merge_vertices(); err = []
    if m0.bounds is None: raise NonAdatta('STL non leggibile')
    R = trimesh.transformations.rotation_matrix
    for nome, T in (('Z', None), ('Y', R(np.pi/2, [1, 0, 0])), ('-Y', R(-np.pi/2, [1, 0, 0])), ('-Z', R(np.pi, [1, 0, 0]))):
        m = m0.copy()
        if T is not None: m.apply_transform(T)
        m.apply_translation([0, 0, -m.bounds[0][2]])
        try: p = profilo(m)
        except NonAdatta as e: err.append(f'{nome}: {e}'); continue
        p['asse'] = nome; m.apply_translation([-p['c'][0], -p['c'][1], 0]); return m, p
    raise NonAdatta(' | '.join(err))
def sezione(m, z):
    s = trimesh.intersections.mesh_plane(m, [0, 0, 1], [0, 0, z])
    if len(s) == 0: return None
    a, b = s[:, 0, :2], s[:, 1, :2]; n = np.ceil(np.hypot(*(b-a).T)/.3).astype(int)+1; i = np.repeat(np.arange(len(a)), n)   # un punto ogni 0.3 mm
    t = ((np.arange(len(i))-np.repeat(np.cumsum(n)-n, n))/(n[i]-1).clip(1))[:, None]; return a[i]*(1-t)+b[i]*t
def settori(P, c, n=72):
    d = P-c; r = np.hypot(*d.T); k = ((np.degrees(np.arctan2(d[:, 1], d[:, 0])) % 360)//(360/n)).astype(int) % n; o = np.full(n, np.nan)
    for i in np.unique(k): o[i] = r[k == i].max()
    return o
def profilo(m):
    zs = np.arange(.1, min(6.05, m.bounds[1][2]-.05), .1); S = [sezione(m, z) for z in zs]
    if len(S) < 10 or S[1] is None: raise NonAdatta('niente basetta in basso')
    P = S[1]; c = (P.max(0)+P.min(0))/2
    for _ in range(30):                                   # cerchio ai minimi quadrati sul contorno esterno
        d = P-c; r = np.hypot(*d.T); a = (np.degrees(np.arctan2(d[:, 1], d[:, 0])) % 360)//5 % 72; Q = np.array([P[a == k][r[a == k].argmax()] for k in np.unique(a)])
        s = np.linalg.lstsq(np.c_[2*Q, np.ones(len(Q))], (Q**2).sum(1), rcond=None)[0][:2]
        if np.hypot(*(s-c)) < 1e-4: break
        c = s
    B = np.array([settori(s, c) if s is not None else np.full(72, np.nan) for s in S]); low = B[zs < 1.05]
    if np.isnan(low[1]).mean() > .1: raise NonAdatta('il fondo non e\' un cerchio pieno')
    re = np.nanmedian(np.nanmax(low, axis=0)); ov = np.nanmax(np.nanmax(low, 0))-np.nanmin(np.nanmax(low, 0))
    if ov > .35 or re < 8: raise NonAdatta(f'basetta non tonda (scarto {ov:.2f} mm)')
    med = np.nanmedian(B, axis=1); top = zs[med > .9*re].max()
    return dict(c=c, re=re, ov=ov, zs=zs, r=med, rmax=np.nanmax(B, axis=1), alta=top)
RIF = dict(calo=.285, z=1.2)                              # la clip 5 prende dove la basetta da 30 e' rientrata di 0.285 mm, a 1.2 mm
def clip(p):
    """profilo interno della linguetta: distanze dal raggio VERO della basetta (15.00 -> la clip 5 e' disegnata a 14.96)"""
    zs, r, re = p['zs'], p['r'], p['re']; avv = []; k0 = zs[np.nanargmax(r)]
    giu = zs[(zs > k0) & (r <= re-RIF['calo'])]
    z = giu.min() if len(giu) else None
    if z is None or z > p['alta']-.3: avv.append('lati quasi dritti: la clip stringe solo per attrito, DA PROVARE'); z = RIF['z']
    sh = LH*round((z-RIF['z'])/LH); sh = max(0.0, sh)      # a passi di uno strato: la linguetta viene affettata come la 5
    if sh > 1.0: avv.append(f'presa alta {RIF["z"]+sh:.1f} mm: fuori da quanto provato')
    e = .002*(re-15)                                      # ritiro del PLA oltre la misura provata
    prof = [(0, .385), (PED+.55+sh, .385), (PED+1.2+sh, -.04), (PED+1.65+sh, -.04), (PED+2.4+sh, .485), (PED+2.88+sh, .635)]
    n = max(3, round(2*np.pi*re/31.4)); 
    if abs(re-15) > .3: avv.append(f'diametro {2*re:.1f} mai provato in stampa: stampa prima il pezzo di prova')
    return dict(prof=[(a, b+e) for a, b in prof], CLIP=PED+2.88+sh, n=n, arco=np.degrees(9.95/re), sh=sh, passaggio=2*(re-.04+e), avvisi=avv)
if __name__ == '__main__':
    import sys
    for f in sys.argv[1:]:
        try:
            m, p = carica(f); k = clip(p); g = lambda q: round(2*float(np.interp(q, p['zs'], p['r'])), 2)
            print(f.replace('\\', '/').split('/')[-1][:30].ljust(31), f"asse {p['asse']} D {2*p['re']:.2f} ov {p['ov']:.2f} alta {p['alta']:.1f} | D a 0.5/1.2/1.7/2.5: {g(.5)} {g(1.2)} {g(1.7)} {g(2.5)} | passaggio {k['passaggio']:.2f} alza {k['sh']:.2f} linguette {k['n']} {k['avvisi']}")
        except NonAdatta as e: print(f.split('/')[-1], 'NON ADATTA', e)
