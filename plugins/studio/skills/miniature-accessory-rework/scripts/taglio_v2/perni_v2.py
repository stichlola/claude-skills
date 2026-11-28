"""Perni di riscontro e tasche per magneti integrati nel taglio, compatibili con lo sfilo.  Unita' mm.
Misure da perni_magneti_manifold.py (skill miniature-accessory-rework): tasca magnete 8x3 = d 8.2 x 3.2, parete 1.2.

  candidati(sopra, sotto, lama, d, r, prof, ...) -> punti validi sulla faccia di taglio (+ misure)
  aggiungi(sopra, sotto, lama, d, tipo='auto', perno_d=3.0, perno_prof=4.0, gioco=0.15, magnete=(8.2, 3.2)) -> {'sopra','sotto','rep'}
  taglia(caso, out_dir)  interfaccia del banco: pezzi della baseline (baseline/<caso>/*.npz, sistema ruotato) + aggiungi -> mondo

Regole: perni con asse parallelo a d (lo sfilo resta libero): maschio sul pezzo sotto, foro con gioco sul pezzo sopra.
Basi: >= 2 perni (3 se c'e' posto, disposti a triangolo scaleno = antirotazione e verso unico), distanza >= 30% del diametro
della faccia. Colli: 1 coppia di tasche coassiali per magnete sull'asse = normale locale, dove la faccia e' piana
(scarto <= 0.15 mm in raggio 5), + 1 perno antirotazione. Booleane manifold3d in doppia precisione; il volume tolto/aggiunto
e' confrontato con quello atteso integrato con i raggi (stop se lo scarto supera 1 mm3). Pareti misurate con i raggi."""
import numpy as np, manifold3d as m3, open3d as o3d, os, sys, time, json
from scipy.spatial import cKDTree, ConvexHull
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, H)
from metodo_attuale import rot_dz

PARETE = 1.2        # parete minima attorno a fori e tasche
MARG_CUC = 1.5      # distanza dalla cucitura oltre il raggio
GIOCO_ASS = 0.3     # gioco in cima al foro del perno
INCASTRO = 0.6      # il perno parte 0.6 mm sotto il punto piu' basso della faccia (fusione col pezzo sotto)
PIANO_TOL, PIANO_R = 0.15, 5.0
SEG_P, SEG_M = 48, 64
TOL_V = 1.0         # mm3
SEMPL = 1e-3        # tolleranza di Manifold.simplify (mm)
T32 = lambda x: o3d.core.Tensor(np.ascontiguousarray(x, np.float32))


# ---------------------------------------------------------------- utilita'
def _VF(x):
    if isinstance(x, dict) or hasattr(x, 'files'): return np.asarray(x['V'], float), np.asarray(x['F'], np.int64)
    return np.asarray(x[0], float), np.asarray(x[1], np.int64)


def _scena(V, F):
    s = o3d.t.geometry.RaycastingScene(); s.add_triangles(T32(V), o3d.core.Tensor(np.asarray(F, np.uint32))); return s


def _man(V, F):
    m = m3.Mesh64(vert_properties=np.asarray(V, np.float64), tri_verts=np.asarray(F, np.uint32)); m.merge(); return m3.Manifold(m)


def _mesh(M, V0):
    """mesh di uscita; i vertici che coincidono con quelli d'ingresso riprendono le coordinate originali esatte"""
    mm = M.to_mesh64(); V = np.array(mm.vert_properties)[:, :3].astype(float); F = np.array(mm.tri_verts, np.int64)
    dd, ii = cKDTree(V0).query(V, distance_upper_bound=1e-6); k = np.isfinite(dd); V[k] = V0[ii[k]]
    return V, F


def _base(a):
    a = np.asarray(a, float); a = a / np.linalg.norm(a); e1 = np.cross(a, [1, 0, 0] if abs(a[0]) < .9 else [0, 1, 0])
    e1 /= np.linalg.norm(e1); return e1, np.cross(a, e1)


def _rot_to(n):
    n = np.asarray(n, float); n = n / np.linalg.norm(n); z = np.array([0, 0, 1.]); v = np.cross(z, n); s = np.linalg.norm(v); c = z @ n
    if s < 1e-9: return np.eye(3) if c > 0 else np.diag([1., -1, -1])
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]]); return np.eye(3) + K + K @ K * ((1 - c) / s ** 2)


def _cil(p0, a, r, h, seg):
    R = _rot_to(a); return m3.Manifold.cylinder(h, r, r, seg).transform(np.hstack([R, np.asarray(p0, float).reshape(3, 1)]).tolist())


def _area_poli(r, seg): return 0.5 * seg * r * r * np.sin(2 * np.pi / seg)


def _anelli(rr, fr=(0.5, 1.0), na=12, centro=True):
    o = [np.zeros(2)] if centro else []
    for f in fr:
        for k in range(na): t = 2 * np.pi * k / na; o.append(f * rr * np.array([np.cos(t), np.sin(t)]))
    return np.array(o)


def _griglia(rr, h=0.1):
    x = np.arange(-rr, rr + h / 2, h); g = np.stack(np.meshgrid(x, x), -1).reshape(-1, 2); return g[np.hypot(g[:, 0], g[:, 1]) <= rr]


def _due(sc, O, D):
    """primo e secondo colpo lungo D: t1, t2, coseno (normale . D) al primo colpo, punto del primo colpo"""
    O = np.asarray(O, float).reshape(-1, 3); D = np.asarray(D, float).reshape(-1, 3)
    r = sc.cast_rays(T32(np.c_[O, D])); t1 = r['t_hit'].numpy().astype(float); cs = (r['primitive_normals'].numpy() * D).sum(1)
    f = np.isfinite(t1); P1 = O + D * np.where(f, t1, 0)[:, None]
    r2 = sc.cast_rays(T32(np.c_[P1 + D * 1e-4, D])); t2 = t1 + 1e-4 + r2['t_hit'].numpy().astype(float)
    return t1, t2, cs, P1


class _Pezzo:
    def __init__(s, V, F, lama_sc):
        s.V, s.F = V, F; s.sc = _scena(V, F); s.lama = lama_sc

    def su_lama(s, P, tol=0.1):
        """punto sulla faccia di taglio = a meno di 0.1 mm dall'altro pezzo (tra le due facce c'e' una fessura di ~0.05)"""
        return s.altro.compute_distance(T32(P)).numpy() < tol


# ---------------------------------------------------------------- faccia di taglio
def _faccia(sotto):
    c = sotto.V[sotto.F].mean(1); m = sotto.su_lama(c)
    a = 0.5 * np.linalg.norm(np.cross(sotto.V[sotto.F[m, 1]] - sotto.V[sotto.F[m, 0]], sotto.V[sotto.F[m, 2]] - sotto.V[sotto.F[m, 0]]), axis=1)
    # cucitura = spigoli tra faccia di taglio e pelle
    F = sotto.F; e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]); fi = np.tile(np.arange(len(F)), 3)
    k = np.sort(e, 1); key = k[:, 0] * len(sotto.V) + k[:, 1]; o = np.argsort(key); ks = key[o]
    st = np.r_[True, ks[1:] != ks[:-1]]; g = np.cumsum(st) - 1
    cnt = np.bincount(g); msum = np.bincount(g, weights=m[fi[o]].astype(float))
    bord = (cnt == 2) & (msum == 1); ee = k[o][st][bord]
    cuc = np.concatenate([sotto.V[ee[:, 0]], 0.5 * (sotto.V[ee[:, 0]] + sotto.V[ee[:, 1]])]) if len(ee) else np.zeros((0, 3))
    return c[m], a, cuc


def _diametro(P2):
    if len(P2) < 4: return 0.0
    h = P2[ConvexHull(P2).vertices]; return float(np.sqrt(((h[:, None] - h[None]) ** 2).sum(-1)).max())


# ---------------------------------------------------------------- candidati
def _cand_punti(cf, passo):
    """punti della faccia di taglio su una griglia (xy) di passo dato"""
    q = np.round(cf[:, :2] / passo).astype(np.int64); _, i = np.unique(q, axis=0, return_index=True); return cf[np.sort(i)]


def _laterali(sc, A, a, rmin, nd=16, altro=None):
    """da punti dell'asse A (k,3) raggi perpendicolari ad a: distanza minima all'uscita verso la pelle (0 se il punto non e'
    dentro). Le uscite sulla faccia di taglio (a < 0.09 mm dall'altro pezzo) non sono pareti: li' c'e' l'altro pezzo."""
    e1, e2 = _base(a); th = 2 * np.pi * np.arange(nd) / nd; D = np.cos(th)[:, None] * e1 + np.sin(th)[:, None] * e2
    O = np.repeat(A, nd, 0); DD = np.tile(D, (len(A), 1)); t1, _, cs, H1 = _due(sc, O, DD)
    if altro is not None:
        f = np.isfinite(t1); cut = np.zeros(len(t1), bool); cut[f] = altro.compute_distance(T32(H1[f])).numpy() < 0.09
        t1 = np.where(cut & (cs > 0), np.inf, t1)
    t1 = np.where(cs > 0, t1, 0.0)    # colpo entrante = il punto non e' dentro al pezzo
    return t1.reshape(len(A), nd).min(1)


def candidati(sopra, sotto, lama, d=(0, 0, 1), r=1.5, prof=4.0, gioco=0.15, passo=0.75, _ctx=None):
    """Perni con asse d. Punti P sulla faccia di taglio dove: cucitura >= r+1.5; materiale lungo l'asse >= prof+1.2 nei due
    pezzi; parete laterale del foro (r+gioco) nel pezzo sopra >= 1.2; faccia a quota unica (sfilo) nel disco.
    Ritorna dict: P (k,3) nel sistema d'ingresso, parete (k,), z_max (quota max faccia lungo d), info."""
    ctx = _ctx or _contesto(sopra, sotto, lama, d)
    R, so, st, cf, cuc = ctx['R'], ctx['so'], ctx['st'], ctx['cf'], ctx['cuc']
    rh = r + gioco; P = _cand_punti(cf, passo)
    if len(cuc): P = P[cKDTree(cuc).query(P)[0] >= rh + MARG_CUC]
    info = {'punti_faccia': int(len(_cand_punti(cf, passo))), 'dopo_cucitura': int(len(P))}
    if len(P) == 0: return {'P': np.zeros((0, 3)), 'parete': np.zeros(0), 'zmax': np.zeros(0), 'zmin': np.zeros(0), 'info': info}
    off = _anelli(rh, (0.5, 1.0), 12); K = len(off); X = P[:, None, :] + np.c_[off, np.zeros(K)][None]
    X = X.reshape(-1, 3); z = np.array([0, 0, 1.]); up = prof + 3.0
    # pezzo sotto: dall'alto verso il basso -> faccia (prima) e uscita
    t1, t2, cs, H1 = _due(st.sc, X + z * up, np.tile(-z, (len(X), 1)))
    zt = (X[:, 2] + up - t1); ok_t = np.isfinite(t1) & (cs < 0) & st.su_lama(H1); spt = t2 - t1
    # pezzo sopra: dal basso verso l'alto
    t1s, t2s, css, H1s = _due(so.sc, X - z * 3.0, np.tile(z, (len(X), 1)))
    zs = X[:, 2] - 3.0 + t1s; ok_s = np.isfinite(t1s) & (css < 0) & so.su_lama(H1s); sps = t2s - t1s
    sh = lambda v: v.reshape(len(P), K)
    zt, zs, ok = sh(zt), sh(zs), sh(ok_t & ok_s & (np.abs(zt - zs) < 0.12))
    zmax, zmin = np.where(ok, zt, -1e9).max(1), np.where(ok, zt, 1e9).min(1)
    top = zmax + prof + GIOCO_ASS
    m_ok = ok.all(1) & (zmax - zmin <= 2.0) & (zmax < P[:, 2] + 2.5) & (zmin > P[:, 2] - 2.0)
    m_ok &= (sh(spt) >= prof + PARETE).all(1)
    ztop_s = zs + sh(sps); m_ok &= (ztop_s >= top[:, None] + PARETE).all(1)
    info['dopo_assiale'] = int(m_ok.sum())
    P, zmax, zmin, top = P[m_ok], zmax[m_ok], zmin[m_ok], top[m_ok]
    if len(P) == 0: return {'P': P, 'parete': np.zeros(0), 'zmax': zmax, 'zmin': zmin, 'info': info}
    hs = np.stack([zmax + 0.3, 0.5 * (zmax + top), top - 0.05], 1)
    A = np.repeat(P, 3, 0).copy(); A[:, 2] = hs.ravel()
    lat = _laterali(so.sc, A, z, rh, altro=st.sc).reshape(len(P), 3).min(1) - rh
    k = lat >= PARETE; info['dopo_laterale'] = int(k.sum())
    dc = cKDTree(cuc).query(P[k])[0] - rh if len(cuc) else np.full(k.sum(), 99.0)
    return {'P': P[k], 'parete': lat[k], 'zmax': zmax[k], 'zmin': zmin[k], 'cuc': dc, 'info': info}


def _cand_magneti(ctx, mr, mh, passo=0.4):
    so, st, cf, cuc = ctx['so'], ctx['st'], ctx['cf'], ctx['cuc']
    P = _cand_punti(cf, passo); info = {'punti_faccia': int(len(P))}
    if len(cuc): P = P[cKDTree(cuc).query(P)[0] >= mr + MARG_CUC]
    info['dopo_cucitura'] = int(len(P))
    kd = cKDTree(cf); out = []; scarti = []
    offp = _anelli(PIANO_R, (0.33, 0.66, 1.0), 16); offm = _anelli(mr, (0.5, 1.0), 12)
    spes_max = [0.0, 0.0]
    for p in P:
        nb = cf[kd.query_ball_point(p, PIANO_R)]
        if len(nb) < 8: continue
        c0 = nb.mean(0); n = np.linalg.svd(nb - c0, full_matrices=False)[2][2]; n = n if n[2] > 0 else -n
        e1, e2 = _base(n); X = p + offp[:, :1] * e1 + offp[:, 1:] * e2
        t1, _, cs, H1 = _due(st.sc, X + n * 1.0, np.tile(-n, (len(X), 1)))
        if not (np.isfinite(t1).all() and (cs < 0).all() and st.su_lama(H1).all()): continue
        c0 = H1.mean(0); n2 = np.linalg.svd(H1 - c0, full_matrices=False)[2][2]; n2 = n2 if n2[2] > 0 else -n2
        dev = np.abs((H1 - c0) @ n2).max()
        if PIANO_TOL < dev <= 2 * PIANO_TOL:     # piano minimax: piccole rotazioni della normale (scarto = meta' dello spessore)
            f1, f2 = _base(n2); best = (dev, n2)
            for ga in np.radians(np.linspace(-4, 4, 17)):
                for gb in np.radians(np.linspace(-4, 4, 17)):
                    m_ = n2 + np.tan(ga) * f1 + np.tan(gb) * f2; m_ /= np.linalg.norm(m_); h_ = H1 @ m_; dv = 0.5 * (h_.max() - h_.min())
                    if dv < best[0]: best = (dv, m_)
            dev, n2 = best; h_ = H1 @ n2; c0 = c0 + (0.5 * (h_.max() + h_.min()) - c0 @ n2) * n2
        scarti.append(dev)
        n = n2; q = p - ((p - c0) @ n) * n; e1, e2 = _base(n); Y = q + offm[:, :1] * e1 + offm[:, 1:] * e2
        a1, a2, ca, Ha = _due(so.sc, Y - n * 1.0, np.tile(n, (len(Y), 1)))
        b1, b2, cb, Hb = _due(st.sc, Y + n * 1.0, np.tile(-n, (len(Y), 1)))
        if not (np.isfinite(a1).all() and np.isfinite(b1).all() and (ca < 0).all() and (cb < 0).all()): continue
        sa, sb = (a2 - 1.0).min(), (b2 - 1.0).min(); spes_max = [max(spes_max[0], sa), max(spes_max[1], sb)]
        if dev > PIANO_TOL: continue
        if sa < mh + PARETE or sb < mh + PARETE or np.abs(a1 - 1).max() > 0.3 or np.abs(b1 - 1).max() > 0.3: continue
        hh = (0.4, 0.5 * mh, mh - 0.05)
        la = _laterali(so.sc, np.array([q + h * n for h in hh]), n, mr, altro=st.sc).min() - mr
        lb = _laterali(st.sc, np.array([q - h * n for h in hh]), n, mr, altro=so.sc).min() - mr
        w = min(la, lb)
        if w >= PARETE: out.append((q, n, w))
    info['piani'] = int(np.sum(np.array(scarti) <= PIANO_TOL)) if scarti else 0
    info['scarto_piano_min'] = round(float(min(scarti)), 3) if scarti else None
    info['spessore_max_lungo_normale_sopra_sotto'] = [round(float(x), 2) for x in spes_max]
    info['validi'] = len(out)
    return out, info


def _contesto(sopra, sotto, lama, d):
    d = np.asarray(d, float); d /= np.linalg.norm(d); R = rot_dz(d)
    (V1, F1), (V2, F2), (VL, FL) = _VF(sopra), _VF(sotto), _VF(lama)
    lsc = _scena(VL @ R.T, FL); so = _Pezzo(V1 @ R.T, F1, lsc); st = _Pezzo(V2 @ R.T, F2, lsc)
    so.altro, st.altro = st.sc, so.sc; cf, ca, cuc = _faccia(st)
    return {'R': R, 'so': so, 'st': st, 'cf': cf, 'area': float(ca.sum()), 'cuc': cuc, 'V1': V1, 'V2': V2,
            'diam': _diametro(cf[:, :2])}


# ---------------------------------------------------------------- volume atteso e pareti
def _vol_atteso(sc, p, a, rr, s_lo, s_hi, seg, dentro=True):
    """volume del cilindro (asse a, da p+s_lo*a a p+s_hi*a) che sta dentro (o fuori) il pezzo, integrato con i raggi"""
    e1, e2 = _base(a); g = _griglia(rr); O = p + g[:, :1] * e1 + g[:, 1:] * e2 + a * s_lo
    D = np.tile(a, (len(O), 1)); L = s_hi - s_lo; ins = np.zeros(len(O)); t0 = np.zeros(len(O)); Oc = O.copy()
    for _ in range(6):                     # fino a 3 intervalli dentro il pezzo
        r = sc.cast_rays(T32(np.c_[Oc, D])); t = r['t_hit'].numpy().astype(float); cs = (r['primitive_normals'].numpy() * D).sum(1)
        tt = np.minimum(t0 + np.where(np.isfinite(t), t, 1e9), L)
        ins += np.where(cs > 0, tt - t0, 0.0) * (t0 < L)   # uscita: il tratto prima era dentro
        t0 = np.where(np.isfinite(t), t0 + t + 1e-5, L); Oc = O + D * t0[:, None]
        if (t0 >= L).all(): break
    v = ins.mean() * _area_poli(rr, seg); return v if dentro else L * _area_poli(rr, seg) - v


def _pareti(sc, p, a, rr, s_lo, s_hi, nd=24, altro=None):
    """foro vuoto: dai punti dell'asse raggi radiali -> spessore = 2o colpo - 1o colpo (uscite sulla faccia di taglio
    escluse, come in _laterali); dal fondo lungo a idem"""
    hs = np.linspace(s_lo, s_hi - 0.1, 5); e1, e2 = _base(a); th = 2 * np.pi * np.arange(nd) / nd
    D = np.cos(th)[:, None] * e1 + np.sin(th)[:, None] * e2; A = p + np.outer(hs, a)
    O = np.repeat(A, nd, 0); DD = np.tile(D, (len(A), 1)); t1, t2, cs, _ = _due(sc, O, DD)
    if altro is not None:
        f = np.isfinite(t2); P2 = O + DD * np.where(f, t2, 0)[:, None]; cut = np.zeros(len(t2), bool)
        cut[f] = altro.compute_distance(T32(P2[f])).numpy() < 0.09; t2 = np.where(cut, np.inf, t2)
    lat = float(np.min(np.where(cs < 0, t2 - t1, np.inf)))
    g = _anelli(rr * 0.9, (0.5, 1.0), 8); O = p + g[:, :1] * e1 + g[:, 1:] * e2 + a * (s_hi - 0.2)
    u1, u2, cu, _ = _due(sc, O, np.tile(a, (len(O), 1))); fondo = float(np.min(np.where(cu < 0, u2 - u1, np.inf)))
    return round(lat, 2), round(fondo, 2), round(float(np.nanmin(np.where(cs < 0, t1, np.nan))), 3)


# ---------------------------------------------------------------- scelta posizioni
def _lat(a, b): return float(np.hypot(*(np.asarray(a)[:2] - np.asarray(b)[:2])))


def _qualita(C):
    """punteggio di un punto: parete laterale (fino a 3 mm), faccia piana nel disco, lontano dalla cucitura (niente orli
    sottili vicino al bordo del taglio)"""
    return np.minimum(C['parete'], 3.0) - 4.0 * (C['zmax'] - C['zmin']) + 0.5 * np.minimum(C['cuc'], 4.0)


def _scegli_perni(C, D, rh, n=3, quota=0.4):
    """coppia con la qualita' minima piu' alta tra quelle a distanza >= quota*D (poi 30%), poi un terzo perno che faccia un
    triangolo scaleno (verso di montaggio unico)"""
    P = C['P']
    if len(P) < 2: return None
    q = _qualita(C); k = np.argsort(-q)[:1500]; Q = P[k, :2]; qk = q[k]
    M = np.sqrt(((Q[:, None] - Q[None]) ** 2).sum(-1)); sep = 2 * rh + PARETE + 2.0
    for f in (quota, 0.3):
        S = np.where(M >= f * D, np.minimum(qk[:, None], qk[None]) + 0.01 * M, -1e9)
        i, j = np.unravel_index(np.argmax(S), S.shape)
        if S[i, j] > -1e8: break
    else: return None
    sel = [k[i], k[j]]
    if n >= 3:
        d1, d2 = M[i], M[j]
        ok = (np.minimum(d1, d2) >= max(sep, 0.2 * D)) & (np.abs(d1 - d2) >= max(2.0, 0.1 * D))
        if ok.any(): sel.append(k[np.argmax(np.where(ok, qk + 0.01 * np.minimum(d1, d2), -1e9))])
    return sel


def aggiungi(sopra, sotto, lama, d=(0, 0, 1), tipo='auto', perno_d=3.0, perno_prof=4.0, gioco=0.15, magnete=(8.2, 3.2)):
    t0 = time.time(); ctx = _contesto(sopra, sotto, lama, d); R, so, st = ctx['R'], ctx['so'], ctx['st']
    z = np.array([0, 0, 1.]); r = perno_d / 2; rh = r + gioco; mr, mh = magnete[0] / 2, magnete[1]
    D = ctx['diam']; tipo = tipo if tipo != 'auto' else ('collo' if D < 40 else 'base')
    rep = {'tipo': tipo, 'faccia_area_mm2': round(ctx['area'], 1), 'faccia_diametro_mm': round(D, 1), 'perni': [], 'magneti': [], 'note': []}
    C = candidati(None, None, None, _ctx=ctx, r=r, prof=perno_prof, gioco=gioco); rep['candidati_perni'] = C['info']
    perni, magneti = [], []
    if tipo == 'collo':
        M, mi = _cand_magneti(ctx, mr, mh); rep['candidati_magneti'] = mi
        if M:
            q, n, w = max(M, key=lambda x: x[2]); magneti.append((q, n, w))
            tilt = np.sqrt(max(0.0, 1 - n[2] ** 2)) / max(n[2], 1e-3)
            sep = mr + rh + PARETE + (mh + 0.5) * tilt + 0.3
            dist = np.array([_lat(p, q) for p in C['P']]) if len(C['P']) else np.zeros(0)
            ok = dist >= sep
            if (ok & (C['cuc'] >= 3.0) & (C['zmax'] - C['zmin'] <= 0.3)).any(): ok &= (C['cuc'] >= 3.0) & (C['zmax'] - C['zmin'] <= 0.3)
            if ok.any(): perni.append(int(np.argmax(np.where(ok, dist, -1))))
            else: rep['note'].append('perno antirotazione non ci sta: %d candidati, distanza max dal magnete %.1f < %.1f mm'
                                     % (len(dist), dist.max() if len(dist) else 0, sep))
        else:
            rep['note'].append('magnete non ci sta: area faccia %.0f mm2, diametro %.1f mm, punti piani (<=%.2f in r %.0f) %d, '
                               'scarto minimo %s mm, spessore max lungo la normale sopra/sotto %s mm (servono %.1f), validi 0'
                               % (ctx['area'], D, PIANO_TOL, PIANO_R, mi['piani'], mi['scarto_piano_min'],
                                  mi['spessore_max_lungo_normale_sopra_sotto'], mh + PARETE))
            s = _scegli_perni(C, D, rh, n=2); perni = s or []
    else:
        s = _scegli_perni(C, D, rh, n=3)
        if s is None: rep['note'].append('meno di 2 perni a distanza >= 30%% del diametro: candidati %s' % C['info'])
        else:
            perni = s
            if len(s) == 2: rep['note'].append('terzo perno non ci sta: 2 perni simmetrici, montaggio a 180 gradi possibile')
    # ---- booleane
    A, B = _man(so.V, so.F), _man(st.V, st.F); vA0, vB0 = A.volume(), B.volume(); attA = 0.0
    fori = []
    for i in perni:
        p = C['P'][i]; zx, zn = C['zmax'][i], C['zmin'][i]; base = np.array([p[0], p[1], 0.])
        top_p, top_h = zx + perno_prof, zx + perno_prof + GIOCO_ASS; lo_p, lo_h = zn - INCASTRO, zn - 0.5
        attA += _vol_atteso(so.sc, base, z, rh, lo_h, top_h, SEG_P, dentro=True)
        B = B + _cil(base + z * lo_p, z, r, top_p - lo_p, SEG_P); A = A - _cil(base + z * lo_h, z, rh, top_h - lo_h, SEG_P)
        fori.append(('perno', base + z * zx, z, rh, top_h - zx))
        rep['perni'].append({'centro_faccia': np.round(p @ R, 2).tolist(), 'asse': np.round(z @ R, 4).tolist(), 'd': perno_d,
                             'foro_d': round(2 * rh, 2), 'sporge_mm': perno_prof, 'faccia_dz_mm': round(float(zx - zn), 2),
                             'parete_candidato_mm': round(float(C['parete'][i]), 2)})
    for q, n, w in magneti:
        attA += _vol_atteso(so.sc, q, n, mr, -0.5, mh, SEG_M, True)
        A = A - _cil(q - n * 0.5, n, mr, mh + 0.5, SEG_M); B = B - _cil(q + n * 0.5, -n, mr, mh + 0.5, SEG_M)
        fori.append(('magnete', q, n, mr, mh))
        rep['magneti'].append({'centro_faccia': np.round(q @ R, 2).tolist(), 'asse': np.round(n @ R, 4).tolist(),
                               'tasca': [2 * mr, mh], 'parete_candidato_mm': round(float(w), 2)})
    # pulizia: collasso degli spigoli < 1 micron (schegge delle booleane sulla faccia fitta); volume invariato
    A, B = A.simplify(SEMPL), B.simplify(SEMPL)
    dA, dB = vA0 - A.volume(), B.volume() - vB0      # sopra: tolto (>0); sotto: aggiunto perni - tolto tasche
    expA = attA
    aggB = sum(_vol_atteso(st.sc, np.array([C['P'][i][0], C['P'][i][1], 0.]), z, r, C['zmin'][i] - INCASTRO, C['zmax'][i] + perno_prof, SEG_P, False) for i in perni)
    tolB = sum(_vol_atteso(st.sc, q, -n, mr, -0.5, mh, SEG_M, True) for q, n, w in magneti)
    rep['volume'] = {'sopra_tolto': round(dA, 2), 'sopra_tolto_atteso': round(expA, 2),
                     'sotto_aggiunto_netto': round(dB, 2), 'sotto_atteso_netto': round(aggB - tolB, 2),
                     'sotto_aggiunto_perni_atteso': round(aggB, 2), 'sotto_tolto_tasche_atteso': round(tolB, 2)}
    rep['stato'] = [str(A.status()), str(B.status())]
    errA, errB = abs(dA - expA), abs(dB - (aggB - tolB)); rep['volume']['scarto'] = [round(errA, 3), round(errB, 3)]
    if errA > TOL_V or errB > TOL_V:
        raise RuntimeError('STOP volume inatteso: scarto sopra %.2f, sotto %.2f mm3 (%s)' % (errA, errB, rep['volume']))
    V1, F1 = _mesh(A, so.V); V2, F2 = _mesh(B, st.V)
    # ---- pareti misurate sui pezzi finali (raggi dal vuoto del foro)
    s1, s2 = _scena(V1, F1), _scena(V2, F2); pm = []
    for k, (kind, p, a, rr, h) in enumerate(fori):
        if kind == 'perno':
            lat, fondo, r0 = _pareti(s1, p, a, rr, 0.3, h, altro=s2); voce = rep['perni'][k]
            # sotto il perno: materiale del pezzo sotto lungo l'asse (dalla faccia)
            t1, t2, cs, _ = _due(st.sc, p + a * (h + 1), -a); voce['sotto_spessore_asse_mm'] = round(float(t2[0] - t1[0]), 2)
            voce.update({'parete_laterale_mm': lat, 'parete_fondo_mm': fondo, 'raggio_foro_misurato': r0}); pm += [lat, fondo]
        else:
            voce = rep['magneti'][k - len(perni)]
            la, fa, ra = _pareti(s1, p, a, rr, 0.3, h, altro=s2); lb, fb, rb = _pareti(s2, p, -a, rr, 0.3, h, altro=s1)
            voce.update({'parete_sopra_lat_fondo_mm': [la, fa], 'parete_sotto_lat_fondo_mm': [lb, fb], 'raggio_tasca_misurato': [ra, rb]})
            pm += [la, fa, lb, fb]
    rep['parete_min_mm'] = round(float(min(pm)), 2) if pm else None
    if len(ctx['cuc']) and fori:
        rep['cucitura_dist_min_meno_raggio_mm'] = round(float(min(cKDTree(ctx['cuc']).query(p)[0] - rr for _, p, a, rr, h in fori)), 2)
    if len(perni) >= 2:
        Q = [C['P'][i][:2] for i in perni]; dd = [float(np.hypot(*(Q[i] - Q[j]))) for i in range(len(Q)) for j in range(i + 1, len(Q))]
        rep['distanze_perni_mm'] = [round(x, 1) for x in dd]; rep['distanza_max_su_diametro'] = round(max(dd) / max(D, 1e-9), 3)
    if rep['parete_min_mm'] is not None and rep['parete_min_mm'] < PARETE - 0.02:
        rep['note'].append('ATTENZIONE parete misurata %.2f < %.1f' % (rep['parete_min_mm'], PARETE))
    rep['tempo_s'] = round(time.time() - t0, 2)
    return {'sopra': (V1 @ R, F1), 'sotto': (V2 @ R, F2), 'rep': rep}


# ---------------------------------------------------------------- banco
TIPO = {'kala_base': 'base', 'karna_base': 'base', 'kala_collo': 'collo', 'senza_linea': 'collo'}


def taglia(caso, out_dir):
    os.makedirs(out_dir, exist_ok=True); n = caso['nome']; bd = os.path.join(H, 'baseline', n)
    ld = lambda k: (lambda z: (z['V'], z['F']))(np.load(os.path.join(bd, k + '.npz')))
    so, st, la = ld('sopra'), ld('sotto'), ld('lama')
    # pezzi della baseline: sistema ruotato (d -> +z); mondo = V @ rot_dz(d)
    out = aggiungi(so, st, la, (0, 0, 1), tipo=TIPO.get(n, 'auto'))
    R = rot_dz(caso['d']); rep = out['rep']
    json.dump(rep, open(os.path.join(out_dir, 'perni_rep.json'), 'w'), indent=1)
    for k in ('sopra', 'sotto'): np.savez(os.path.join(out_dir, k + '.npz'), V=out[k][0], F=out[k][1])   # sistema ruotato
    cp = os.path.join(bd, 'cucitura.npy')
    return {'sopra': (out['sopra'][0] @ R, out['sopra'][1]), 'sotto': (out['sotto'][0] @ R, out['sotto'][1]),
            'cucitura': np.load(cp) @ R if os.path.exists(cp) else None, 'note': rep}
