"""Cucitura v2: cucitura sfilabile, visibile prima del taglio, anche senza linea dell'utente.
  python cucitura_v2.py casi/<nome>.npz _A/<nome> [--anteprima]

Passi (trova_cucitura):
 0. igiene: doppi saldati (se la saldatura rompe la mesh e la mesh e' chiusa per indici si prosegue senza; se non e' chiusa: stop,
    pulire con la skill mesh-hygiene).
 1. cucitura iniziale: live-wire della skill sui tratti (caso auto: anelli di sezione vicino al minimo dell'area lungo d).
 2. min-cut sulla pelle (lato per faccia + anelli extra), estrazione dei cicli con un giro per mezzi spigoli (mai "non semplice").
 3. pulizia: isole di etichetta < 2 mm2 o con meno di 10 spigoli di bordo ribaltate.
 4. sfilabilita' (raggi lungo +d dai centri faccia della pelle 'sopra' contro la sola pelle 'sotto'). Se > 0: secondo min-cut
    con vincoli di monotonia lungo d (faccia sopra => la pelle piu' avanti lungo d e' sopra), libero in una fascia attorno ai
    cicli e alle violazioni, preferenza debole per l'etichetta di partenza. Poi di nuovo pulizia.
 5. se la violazione resta > 0.5 mm2: cerca d entro 20 gradi, la riporta in rep (d_proposta) e la usa solo se serve.
(interfaccia del banco: taglio_v2.taglia)
"""
import numpy as np, trimesh, open3d as o3d, os, sys, json, time, subprocess
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import maximum_flow, breadth_first_order, connected_components

H = os.path.dirname(os.path.abspath(__file__))
BLENDER = os.environ.get('BLENDER', 'C:/Program Files/Blender Foundation/Blender 5.1/blender.exe')   # solo per l'anteprima


import base_tba as T                                                   # concavita, livewire, anelli_extra (copie locali)
rot_dz = T.rot_dz
T32 = lambda x: o3d.core.Tensor(np.ascontiguousarray(x, np.float32))
nrm = lambda a: a / np.linalg.norm(a)
SOGLIA_SFIL = 0.5       # mm2
MIN_AREA_ISOLA = 2.0    # mm2
MIN_SPIGOLI = 10
AREA_MAGNETE = 85.0     # mm2, magnete 8x3


def scena(V, F):
    s = o3d.t.geometry.RaycastingScene(); s.add_triangles(T32(V), o3d.core.Tensor(np.ascontiguousarray(F, np.uint32))); return s


# ------------------------------------------------------------------ igiene
def _chiave_righe(Q):
    """chiave int64 1D con lo stesso ordine lessicografico delle righe intere di Q (None se non entra in 62 bit)"""
    mn = Q.min(0); R = Q - mn; ex = [int(x) + 1 for x in R.max(0)]
    if ex[0] * ex[1] * ex[2] >= 2 ** 62: return None
    return (R[:, 0] * ex[1] + R[:, 1]) * ex[2] + R[:, 2]


def _unique_righe(Q, **kw):
    """come np.unique(Q, axis=0, **kw) per Q intera n x 3, ma su chiave 1D (stesso risultato, molto piu' veloce)"""
    k = _chiave_righe(Q)
    if k is None: return np.unique(Q, axis=0, **kw)
    r = np.unique(k, **kw)
    return r


def salda(V, F):
    """doppi (posizioni uguali a 0.001 mm): saldati se la mesh resta chiusa e manifold, altrimenti si tengono se la mesh e' chiusa
    per indici. Mesh aperta: stop con rimando a mesh-hygiene."""
    V = np.asarray(V, float); F = np.asarray(F, np.int64)
    def chiusa(F_, n):
        e = np.sort(np.concatenate([F_[:, [0, 1]], F_[:, [1, 2]], F_[:, [2, 0]]]), axis=1)
        _, c = np.unique(e[:, 0] * n + e[:, 1], return_counts=True); return int((c != 2).sum())
    _, idx, inv = _unique_righe(np.round(V / 0.001).astype(np.int64), return_index=True, return_inverse=True); inv = inv.ravel()
    nd = len(V) - len(idx); info = {'doppi': int(nd)}
    if nd and os.environ.get('CUCITURA_SALDA', '1') == '0': info['nota'] = 'saldatura disattivata (CUCITURA_SALDA=0)'
    elif nd:
        # salda i gruppi di doppi; quelli che renderebbero la mesh non-manifold restano separati (al massimo 4 giri)
        tieni = np.zeros(len(idx), bool)                      # gruppi da NON saldare
        for _ in range(4):
            lab = np.where(tieni[inv], len(idx) + np.arange(len(V)), inv)
            _, lab = np.unique(lab, return_inverse=True); lab = lab.ravel(); n = lab.max() + 1
            F2 = lab[F]; ok = (F2[:, 0] != F2[:, 1]) & (F2[:, 1] != F2[:, 2]) & (F2[:, 0] != F2[:, 2]); F2 = F2[ok]
            e = np.sort(np.concatenate([F2[:, [0, 1]], F2[:, [1, 2]], F2[:, [2, 0]]]), axis=1); k = e[:, 0] * n + e[:, 1]
            u, c = np.unique(k, return_counts=True); bad = np.unique(np.c_[u[c != 2] // n, u[c != 2] % n])
            fs = np.sort(F2, axis=1); kf = _chiave_righe(fs); dupf = len(fs) - (len(np.unique(kf)) if kf is not None else len(np.unique(fs, axis=0)))
            if len(bad) == 0 and dupf == 0:
                V2 = np.zeros((n, 3)); V2[lab] = V; nl = int(tieni.sum())
                info.update(saldati=int(nd - (np.bincount(inv)[tieni] - 1).sum()), lasciati=int((np.bincount(inv)[tieni] - 1).sum()), facce_tolte=int((~ok).sum()))
                if nl: info['nota'] = 'alcuni doppi non saldabili senza rompere la mesh: restano (topologia per indici chiusa); pulire con mesh-hygiene prima di esportare'
                return V2, F2, info          # bad vuoto: ogni spigolo ha 2 facce, quindi chiusa(F2, n) == 0
            vb = np.zeros(n, bool); vb[bad] = True; orig = np.zeros(len(V), bool); orig[vb[lab]] = True
            tieni[inv[orig]] = True
        info.update(saldati=0, nota_saldatura='saldatura non riuscita')
    nm0 = chiusa(F, len(V))
    if nm0:
        raise SystemExit('STOP: mesh non chiusa (%d spigoli non-manifold, %d doppi). Pulirla prima con la skill mesh-hygiene '
                         '(scripts/mesh_clean.py) e rifare il caso.' % (nm0, nd))
    if nd: info['nota'] = 'doppi non saldabili senza rompere la mesh: si lavora sulla topologia per indici (chiusa); pulire con mesh-hygiene prima di esportare'
    return V, F, info


# ------------------------------------------------------------------ geometria condivisa
def prepara(V, F):
    tm = trimesh.Trimesh(V, F, process=False)
    g = {'V': V, 'F': F, 'tm': tm, 'nV': len(V), 'nF': len(F)}
    g['cn'] = T.concavita(V, tm); g['area'] = tm.area_faces; g['cen'] = tm.triangles_center
    fa = tm.face_adjacency; fe = np.sort(tm.face_adjacency_edges, axis=1); g['fa'], g['fe'] = fa, fe
    el = np.linalg.norm(V[fe[:, 0]] - V[fe[:, 1]], axis=1); cm = 0.5 * (g['cn'][fe[:, 0]] + g['cn'][fe[:, 1]])
    g['cap'] = np.maximum(1000 * el * (0.03 + ((1 - cm) / 2) ** 2), 1.0)
    de = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]); df = np.tile(np.arange(len(F)), 3)
    k = de[:, 0] * len(V) + de[:, 1]; o = np.argsort(k); g['hk'], g['hf'] = k[o], df[o]
    g['sc'] = scena(V, F); g['_cache'] = {}; return g


def _celle(g, s=1.0):
    """centri faccia raggruppati in celle di s mm: (centri delle celle, cella di ogni faccia, mezza diagonale)"""
    C = g['_cache']
    if 'celle' not in C:
        k = np.floor(g['cen'] / s).astype(np.int64); key = _chiave_righe(k)
        if key is None: _, first, inv = np.unique(k, axis=0, return_index=True, return_inverse=True)
        else: _, first, inv = np.unique(key, return_index=True, return_inverse=True)
        C['celle'] = ((k[first] + 0.5) * s, inv.ravel(), s * np.sqrt(3) / 2)
    return C['celle']


def _entro(g, tree, R, ub, gia=None):
    """facce con tree.query(centro, distance_upper_bound=ub)[0] <= R (R <= ub), stesso risultato: le celle tutte dentro o tutte
    fuori si decidono dal centro della cella, si interrogano solo le facce delle celle di bordo (e non gia' vere in `gia`)"""
    cen = g['cen']; out = np.zeros(len(cen), bool)
    if tree.n == 0: return out
    cc, inv, h = _celle(g)
    dc = tree.query(cc, distance_upper_bound=R + h + 1e-3)[0]
    dentro = dc <= R - h - 1e-6; bordo = ~dentro & (dc <= R + h + 1e-6)
    out = dentro[inv]; m = bordo[inv]
    if gia is not None: m &= ~gia
    i = np.where(m)[0]
    if len(i): out[i] = tree.query(cen[i], distance_upper_bound=ub)[0] <= R
    return out


def _hs(a):
    import hashlib
    a = np.ascontiguousarray(a); return hashlib.sha1(a.view(np.uint8)).hexdigest() + str(a.dtype) + str(a.shape)


def _cr(g):
    """centri/aree/normali come li calcola _viol senza argomenti (prodotto vettoriale), calcolati una volta per mesh"""
    c = g['_cache']
    if 'cr' not in c:
        V, F = g['V'], g['F']; cr = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        c['cr'] = (V[F].mean(1), 0.5 * np.linalg.norm(cr, axis=1), cr / np.maximum(np.linalg.norm(cr, axis=1, keepdims=True), 1e-12))
    return c['cr']


def _viol_g(g, side, d, modo='g'):
    """_viol su tutta la pelle con cache per (modo, side, d). modo 'g': centri/aree/normali di prepara (come in monotono);
    'cr': prodotto vettoriale (come sfilabilita)"""
    hs = _hs(side); key = ('viol', modo, hs, np.asarray(d, float).tobytes()); c = g['_cache']
    if key not in c:
        sl = c.setdefault('scene_low', {})               # scena della pelle sotto per etichette (le ultime 2): la usano i due modi
        if hs not in sl:
            if len(sl) >= 2: sl.pop(next(iter(sl)))
            sl[hs] = scena(g['V'], g['F'][~side])
        if modo == 'g': c[key] = _viol(g['V'], g['F'], side, d, sc_low=sl[hs], cen=g['cen'], area=g['area'], fn=g['tm'].face_normals)
        else:
            ce, ar, fn = _cr(g); c[key] = _viol(g['V'], g['F'], side, d, sc_low=sl[hs], cen=ce, area=ar, fn=fn)
    return c[key]


def ctx(g):
    """dati gia' calcolati per chi riusa la cucitura (anteprima -> taglio): non vanno in cucitura.npz ne' nel json"""
    return {'scena': g['sc'], 'V': g['V'], 'F': g['F'], 'centri': g['cen'], 'aree': g['area'], 'normali': g['tm'].face_normals,
            'tm': g['tm'], 'concavita': g['cn'], 'face_adjacency': g['fa'], 'face_adjacency_edges': g['fe']}


def faccia_di(g, a, b):
    """faccia che contiene il mezzo spigolo a->b (array)"""
    k = np.asarray(a, np.int64) * g['nV'] + np.asarray(b, np.int64); i = np.searchsorted(g['hk'], k)
    i = np.minimum(i, len(g['hk']) - 1); ok = g['hk'][i] == k; return np.where(ok, g['hf'][i], -1)


def campiona(V, loops, passo=0.25):
    out = []
    for lp in loops:
        P = V[np.r_[lp, lp[:1]]]
        for p, q in zip(P[:-1], P[1:]): out.append(p + (q - p) * np.linspace(0, 1, max(2, int(np.linalg.norm(q - p) / passo) + 1))[:-1, None])
    return np.vstack(out) if out else np.zeros((0, 3))


# ------------------------------------------------------------------ min-cut
def mincut(g, free, hardU, pu, pv, pc, us=None, ut=None):
    """min-cut su facce. free: facce incognite; le altre fissate (hardU -> sopra/S, altrimenti sotto/T).
    archi u->v di capacita' c (tagliato se u sopra e v sotto). us/ut: capacita' S->f / f->T per le facce libere.
    Ritorna l'etichetta (True = sopra) delle facce libere."""
    nf = int(free.sum()); idx = np.full(len(free), -1, np.int64); idx[free] = np.arange(nf); S, Tn = nf, nf + 1
    fu, fv = free[pu], free[pv]; k = fu | fv
    if not k.all(): pu, pv, pc, fu, fv = pu[k], pv[k], pc[k], fu[k], fv[k]
    R, C, W = [], [], []
    m = fu & fv; R.append(idx[pu[m]]); C.append(idx[pv[m]]); W.append(pc[m])
    m = fu & ~fv & ~hardU[pv]; R.append(idx[pu[m]]); C.append(np.full(m.sum(), Tn)); W.append(pc[m])
    m = ~fu & fv & hardU[pu]; R.append(np.full(m.sum(), S)); C.append(idx[pv[m]]); W.append(pc[m])
    if us is not None:
        R += [np.full(nf, S), np.arange(nf)]; C += [np.arange(nf), np.full(nf, Tn)]; W += [us[free], ut[free]]
    R, C, W = np.concatenate(R), np.concatenate(C), np.concatenate(W)
    keep = W > 0
    G = coo_matrix((np.round(W[keep]).astype(np.int64), (R[keep], C[keep])), shape=(nf + 2, nf + 2)).tocsr()
    G.data = np.clip(G.data, 1, 2 ** 31 - 1).astype(np.int32); G = csr_matrix(G)
    res = maximum_flow(G, S, Tn)
    Rr = G - res.flow; Rr.data = np.maximum(Rr.data, 0); Rr.eliminate_zeros()
    lab = np.zeros(nf + 2, bool); lab[breadth_first_order(Rr, S, return_predecessors=False)] = True
    return lab[:nf], int(res.flow_value)


def lati_da_cucitura(g, path, h=1.0, Rn=2.0, Rb=8.0):
    """come anelli_extra della skill: semi sulle due facce di ogni spigolo della cucitura, min-cut con capacita' basse nei solchi.
    Due livelli (il max-flow di scipy su 370k facce richiede ~8 s): grossolano con le facce lontane dalla cucitura raggruppate in
    celle di h mm connesse, poi rifinitura a piena risoluzione in una fascia di Rb mm attorno ai bordi trovati."""
    a, b = path, np.roll(path, -1); Lf, Rf = faccia_di(g, a, b), faccia_di(g, b, a)
    if (Lf < 0).any() or (Rf < 0).any(): raise SystemExit('la cucitura non e un ciclo di spigoli della mesh')
    conf = np.intersect1d(Lf, Rf); hardU = np.zeros(g['nF'], bool); hardL = np.zeros(g['nF'], bool)
    hardU[Lf] = True; hardL[Rf] = True; hardU[conf] = False; hardL[conf] = False
    fa, cap, nF = g['fa'], g['cap'], g['nF']
    pu = np.r_[fa[:, 0], fa[:, 1]]; pv = np.r_[fa[:, 1], fa[:, 0]]; pc = np.r_[cap, cap]
    ks = cKDTree(campiona(g['V'], [path], 0.5)); near = _entro(g, ks, Rn, Rn + 0.1)
    vk = np.floor(g['cen'] / h).astype(np.int64); vk = (vk[:, 0] * 73856093) ^ (vk[:, 1] * 19349663) ^ (vk[:, 2] * 83492791)
    m = ~near[fa[:, 0]] & ~near[fa[:, 1]] & (vk[fa[:, 0]] == vk[fa[:, 1]])
    nc, cl = connected_components(coo_matrix((np.ones(m.sum()), (fa[m, 0], fa[m, 1])), shape=(nF, nF)), directed=False)
    cu, cv = cl[pu], cl[pv]; k = cu != cv
    hU = np.zeros(nc, bool); hU[cl[hardU]] = True; hL = np.zeros(nc, bool); hL[cl[hardL]] = True
    lab, _ = mincut(None, ~(hU | hL), hU, cu[k], cv[k], pc[k])
    sc_ = hU.copy(); sc_[~(hU | hL)] = lab; side = sc_[cl]
    # rifinitura
    bd = side[fa[:, 0]] != side[fa[:, 1]]
    if bd.any():
        kb = cKDTree(g['cen'][np.unique(fa[bd])]); band = _entro(g, kb, Rb, Rb + 0.1)
        free = band & ~(hardU | hardL); hU2 = (side & ~free) | hardU
        lab, _ = mincut(None, free, hU2, pu, pv, pc); side = hU2.copy(); side[free] = lab
    return side


def orienta(g, side, d):
    c = g['cen'] @ d; a = g['area']
    if (c[side] * a[side]).sum() / a[side].sum() < (c[~side] * a[~side]).sum() / a[~side].sum(): side = ~side
    return side


# ------------------------------------------------------------------ cicli dal bordo delle etichette
def cicli(g, side):
    """cicli (vertici) del bordo tra facce sopra e sotto: giro per mezzi spigoli con 'sopra' a sinistra (anche dove due anelli si
    toccano in un vertice i cicli restano semplici come spigoli)"""
    F = g['F']; fa, fe = g['fa'], g['fe']; b = side[fa[:, 0]] != side[fa[:, 1]]
    if not b.any(): return []
    e = fe[b]; fU = np.where(side[fa[b, 0]], fa[b, 0], fa[b, 1])
    # orientamento: il mezzo spigolo che sta nella faccia sopra
    a0, b0 = e[:, 0], e[:, 1]; inU = faccia_di(g, a0, b0) == fU
    A = np.where(inU, a0, b0); B = np.where(inU, b0, a0)
    A = A.astype(np.int64); B = B.astype(np.int64); hk = A * g['nV'] + B
    if len(np.unique(hk)) != len(hk): return _cicli_lento(g, side, A, B, fU)
    cur = fU.astype(np.int64).copy(); v = B; cc = np.full(len(A), -1, np.int64); att = np.arange(len(A))
    for _ in range(64):                                        # mezzo spigolo v->c nella faccia cur; si gira finche' la faccia opposta e' sotto
        r = F[cur[att]]; k = np.argmax(r == v[att, None], axis=1); c = r[np.arange(len(att)), (k + 1) % 3]
        gopp = faccia_di(g, c, v[att]); fine = ~side[gopp]
        cc[att[fine]] = c[fine]; cur[att[~fine]] = gopp[~fine]; att = att[~fine]
        if not len(att): break
    else: raise RuntimeError('giro attorno al vertice %d non chiuso' % v[att[0]])
    pos = {x: i for i, x in enumerate(hk.tolist())}; nk = (v * g['nV'] + cc).tolist()
    nxt = [pos[x] for x in nk]; Al = A.tolist(); seen = np.zeros(len(A), bool); loops = []
    for h0 in range(len(A)):
        if seen[h0]: continue
        cyc = []; h = h0
        while not seen[h]:
            seen[h] = True; cyc.append(Al[h]); h = nxt[h]
        loops.append(np.array(cyc, np.int64))
    return loops


def _cicli_lento(g, side, A, B, fU):
    """versione originale (mezzi spigoli ripetuti)"""
    F = g['F']
    nxt = {}; start = {}
    for i in range(len(A)): start[(int(A[i]), int(B[i]))] = int(fU[i])
    Fl = F.tolist(); sl = side
    for (a, bb), f in start.items():
        cur = f; v = bb
        for _ in range(64):
            r = Fl[cur]; k = r.index(v); c = r[(k + 1) % 3]          # mezzo spigolo v->c nella faccia cur
            gopp = int(faccia_di(g, c, v))
            if not sl[gopp]: nxt[(a, bb)] = (v, c); break
            cur = gopp
        else: raise RuntimeError('giro attorno al vertice %d non chiuso' % v)
    seen = set(); loops = []
    for h0 in start:
        if h0 in seen: continue
        cyc = []; h = h0
        while h not in seen:
            seen.add(h); cyc.append(h[0]); h = nxt[h]
        loops.append(np.array(cyc, np.int64))
    return loops


def incroci_pianta(V, lp, d):
    """numero di auto-incroci della cucitura proiettata sul piano perpendicolare a d (0 = ciclo semplice in pianta)"""
    d = nrm(d); e1 = nrm(np.cross(d, [1, 0, 0] if abs(d[0]) < .9 else [0, 1, 0])); e2 = np.cross(d, e1)
    P = np.c_[V[lp] @ e1, V[lp] @ e2]; A, B = P, np.roll(P, -1, 0); n = len(P); cnt = 0
    cr = lambda o, a, b: (a[..., 0] - o[..., 0]) * (b[..., 1] - o[..., 1]) - (a[..., 1] - o[..., 1]) * (b[..., 0] - o[..., 0])
    for i in range(n):
        j = np.arange(i + 2, n) if i > 0 else np.arange(2, n - 1)
        if not len(j): continue
        d1 = cr(A[i], B[i], A[j]); d2 = cr(A[i], B[i], B[j]); d3 = cr(A[j], B[j], A[i][None]); d4 = cr(A[j], B[j], B[i][None])
        cnt += int(((d1 * d2 < 0) & (d3 * d4 < 0)).sum())
    return cnt


def area_ciclo(V, lp):
    P = V[lp]; return float(np.linalg.norm(0.5 * np.cross(P - P.mean(0), np.roll(P, -1, 0) - P.mean(0)).sum(0)))


def lunghezza(V, lp):
    return float(np.linalg.norm(V[lp] - V[np.roll(lp, -1)], axis=1).sum())


def concav_media(g, lp):
    w = np.linalg.norm(g['V'][lp] - g['V'][np.roll(lp, -1)], axis=1); c = 0.5 * (g['cn'][lp] + g['cn'][np.roll(lp, -1)])
    return float((w * c).sum() / max(w.sum(), 1e-9))


# ------------------------------------------------------------------ pulizia isole
def pulisci(g, side, min_area=MIN_AREA_ISOLA, min_sp=MIN_SPIGOLI):
    # componenti calcolate una volta; dopo ogni ribaltamento si fondono solo lungo gli spigoli di bordo diventati interni.
    # Etichette rinumerate per faccia minima (come connected_components): stesse componenti, stesso ordine, stesse somme.
    side = side.copy(); fa = g['fa']; a = g['area']; nflip = 0; aflip = 0.0
    same = side[fa[:, 0]] == side[fa[:, 1]]
    n, lab = connected_components(coo_matrix((np.ones(same.sum()), (fa[same, 0], fa[same, 1])), shape=(g['nF'], g['nF'])), directed=False)
    bE = fa[~same]
    for it in range(8):
        if it:
            ns = side[bE[:, 0]] == side[bE[:, 1]]
            if ns.any():
                pr = lab[bE[ns]]
                n2, cl = connected_components(coo_matrix((np.ones(len(pr)), (pr[:, 0], pr[:, 1])), shape=(n, n)), directed=False)
                mn = np.full(n2, n, np.int64); np.minimum.at(mn, cl, np.arange(n)); rk = np.empty(n2, np.int64); rk[np.argsort(mn)] = np.arange(n2)
                lab = rk[cl][lab]; n = n2; bE = bE[~ns]
        ar = np.bincount(lab, weights=a, minlength=n)
        nb = np.bincount(lab[bE[:, 0]], minlength=n) + np.bincount(lab[bE[:, 1]], minlength=n)
        lab_side = np.zeros(n, bool); lab_side[lab] = side
        prot = np.zeros(n, bool)
        for s in (True, False):
            ii = np.where(lab_side == s)[0]
            if len(ii): prot[ii[np.argmax(ar[ii])]] = True
        fl = ~prot & ((ar < min_area) | ((nb < min_sp) & (ar < 20)))
        if not fl.any(): break
        m = fl[lab]; side[m] = ~side[m]; nflip += int(fl.sum()); aflip += float(ar[fl].sum())
    return side, {'isole_ribaltate': nflip, 'area_ribaltata_mm2': round(aflip, 2)}


# ------------------------------------------------------------------ sfilabilita
SPESS = 0.9    # mm: spessore minimo dietro la pelle vicino alla cucitura (integrazione: area < 0.8 mm e denti)
EPS_IN = 0.1   # mm: secondo raggio partito appena dentro la pelle (vede le pareti verticali, dove il raggio esterno e' radente)


def _viol(V, F, side, d, sorgenti=None, sc_low=None, cen=None, area=None, fn=None):
    """facce 'sopra' (tra `sorgenti`) con pelle 'sotto' piu' avanti lungo +d. Due raggi per faccia: dal centro (appena fuori)
    e dal centro spostato di EPS_IN dentro il solido. Ritorna (area mm2, facce sopra, facce sotto colpite)"""
    d = nrm(np.asarray(d, float)); low = np.where(~side)[0]
    if sc_low is None: sc_low = scena(V, F[low])
    if cen is None: cen = V[F].mean(1)
    cr = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]) if (area is None or fn is None) else None
    if area is None: area = 0.5 * np.linalg.norm(cr, axis=1)
    if fn is None: fn = cr / np.maximum(np.linalg.norm(cr, axis=1, keepdims=True), 1e-12)
    up = np.where(side)[0] if sorgenti is None else sorgenti
    if len(up) == 0: return 0.0, up, up
    D = np.tile(d, (len(up), 1)); n = len(up)              # un solo cast con i due gruppi di raggi (stessi raggi, stesso esito)
    r = sc_low.cast_rays(T32(np.r_[np.c_[cen[up] + d * 1e-3, D], np.c_[cen[up] - fn[up] * EPS_IN, D]]))
    t = r['t_hit'].numpy(); pid = r['primitive_ids'].numpy()
    h1 = np.isfinite(t[:n]) & (t[:n] > 0.02); h2 = np.isfinite(t[n:]) & (t[n:] > 0.02) & ~h1; hit = h1 | h2
    gl = np.zeros(n, np.int64); gl[h1] = low[pid[:n][h1].astype(np.int64)]; gl[h2] = low[pid[n:][h2].astype(np.int64)]
    return float(area[up][hit].sum()), up[hit], gl[hit]


def _viol_spess(g, side, d, spess=SPESS, sub=None):
    """spessore: il punto p a `spess` mm sotto una faccia sopra (sotto) appartiene allo stesso pezzo, quindi la colonna da p
    lungo +d (-d) deve uscire dal solido da pelle sopra (sotto). Coppie (u, v) = violazione se u sopra e v sotto.
    Ritorna (area mm2 delle facce in violazione, u, v)"""
    sub = np.arange(g['nF']) if sub is None else sub; U, Vv = [], []; A = 0.0
    for sg, (f, h) in zip((1, -1), _raggi_spess_base(g, d, sub, spess)):
        bad = (side[f] & ~side[h]) if sg == 1 else (side[h] & ~side[f])
        if sg == 1: U.append(f[bad]); Vv.append(h[bad])
        else: U.append(h[bad]); Vv.append(f[bad])
        A += float(g['area'][f[bad]].sum())
    return A, np.concatenate(U), np.concatenate(Vv)


def _raggi_spess_base(g, d, sub, spess):
    """da p = centro - spess*normale (solo p dentro il solido) lungo +d e -d: [(f, h) per +d, (f, h) per -d], h = prima faccia
    colpita. Non dipende dalle etichette: in cache per (d, sub, spess)"""
    key = ('rsp', np.asarray(d, float).tobytes(), float(spess), _hs(sub)); C = g['_cache']
    if key in C: return C[key]
    c = g['cen'][sub]; fn = g['tm'].face_normals[sub]; p = c - fn * spess
    ins = g['sc'].compute_occupancy(T32(p)).numpy() > 0.5; sub, p = sub[ins], p[ins]; n = len(p); out = []
    r = g['sc'].cast_rays(T32(np.r_[np.c_[p, np.tile(d, (n, 1))], np.c_[p, np.tile(-d, (n, 1))]]))
    tt = r['t_hit'].numpy(); pp = r['primitive_ids'].numpy()
    for j in range(2):
        t = tt[j * n:(j + 1) * n]; ok = np.isfinite(t)
        f = sub[ok]; h = pp[j * n:(j + 1) * n][ok].astype(np.int64); k = f != h; out.append((f[k], h[k]))
    C[key] = out; return out


def raggi_spess(g, d, sub, spess=SPESS):
    """vincoli di spessore (stessa forma di raggi): da p = centro - spess*normale lungo +d e -d, prima uscita dal solido"""
    U, Vv, Sr = [], [], []
    for sg, (f, h) in zip((1, -1), _raggi_spess_base(g, d, sub, spess)):
        if sg == 1: U.append(f); Vv.append(h)
        else: U.append(h); Vv.append(f)
        Sr.append(f)
    return np.concatenate(U), np.concatenate(Vv), np.concatenate(Sr)


def sfilabilita(V, F, side, d):
    """mm2 di pelle 'sopra' che ha pelle 'sotto' piu' avanti lungo +d (raggi dai centri faccia)"""
    return _viol(np.asarray(V, float), np.asarray(F, np.int64), np.asarray(side, bool), d)[0]


def ritorni_pianta(V, lp, d):
    """mm di cucitura che in pianta (perpendicolare a d) torna indietro rispetto al verso medio locale (finestra 5 mm)"""
    d = nrm(d); P = V[lp]; s = np.roll(P, -1, 0) - P; s -= np.outer(s @ d, d); L = np.linalg.norm(V[np.roll(lp, -1)] - P, axis=1)
    cs = np.r_[0, np.cumsum(L)]; tot = cs[-1]; n = len(P); tang = np.zeros_like(s)
    for i in range(n):           # verso medio: corda in pianta su +-2.5 mm
        j = np.searchsorted(cs, (cs[i] + 2.5) % tot) % n; k = np.searchsorted(cs, (cs[i] - 2.5) % tot) % n; tang[i] = P[j] - P[k]
    tang -= np.outer(tang @ d, d); tang /= np.maximum(np.linalg.norm(tang, axis=1, keepdims=True), 1e-9)
    return float(L[(s * tang).sum(1) < -0.02 * np.maximum(L, 1e-9)].sum())


# ------------------------------------------------------------------ monotonia
def raggi(g, d, sub):
    """vincoli di monotonia per le facce `sub`: raggi lungo +d e -d dal centro (appena fuori) e da EPS_IN dentro il solido"""
    c = g['cen'][sub]; fn = g['tm'].face_normals[sub]; D = np.tile(d, (len(sub), 1)); U, Vv, Sr = [], [], []; n = len(sub)
    gr = [(o if sg == 1 else o - 2e-3 * d, sg) for o in (c + d * 1e-3, c - fn * EPS_IN) for sg in (1, -1)]
    r = g['sc'].cast_rays(T32(np.concatenate([np.c_[oo, sg * D] for oo, sg in gr]))); tt = r['t_hit'].numpy(); pp = r['primitive_ids'].numpy()
    for j, (oo, sg) in enumerate(gr):
            t = tt[j * n:(j + 1) * n]; ok = np.isfinite(t) & (t > 0.02)
            f = sub[ok]; h = pp[j * n:(j + 1) * n][ok].astype(np.int64); k = f != h; f, h = f[k], h[k]
            if sg == 1: U.append(f); Vv.append(h)          # f sopra => h (piu' avanti) sopra
            else: U.append(h); Vv.append(f)                # h (piu' indietro) sopra => f sopra
            Sr.append(f)
    return np.concatenate(U), np.concatenate(Vv), np.concatenate(Sr)


def monotono(g, side0, loops, d, rounds=4, R1=0.0, R2=6.0, k_pref=150.0, k_mono=1e5, spess=0.0, k_spess=None, rif=None, r_fed=3.0, k_fed=4e4):
    """R1 > 0 libera anche una fascia attorno ai cicli (il min-cut la riottimizza: sposta la cucitura anche dove non serve)"""
    V, F, a, fnr = g['V'], g['F'], g['area'], g['tm'].face_normals
    fa, cap = g['fa'], g['cap']; Au, Av, Ac = np.r_[fa[:, 0], fa[:, 1]], np.r_[fa[:, 1], fa[:, 0]], np.r_[cap, cap]
    ks = cKDTree(campiona(V, loops, 0.5)); Rmax = R2 + 4.0 * rounds + 2
    k_spess = k_mono if k_spess is None else k_spess
    def VIOL(sd):
        v, fu, gl = _viol_g(g, sd, d)
        if spess > 0:
            v2, u2, w2 = _viol_spess(g, sd, d, spess, sub=np.where(zona)[0]); v, fu, gl = v + v2, np.r_[fu, u2], np.r_[gl, w2]
        return v, fu, gl
    zona = np.ones(g['nF'], bool)
    v0, fu0, gl0 = _viol_g(g, side0, d)
    zona = _entro(g, ks, Rmax, Rmax); free0 = _entro(g, ks, R1, Rmax)
    if len(fu0): zona |= _entro(g, cKDTree(g['cen'][np.r_[fu0, gl0]]), Rmax, Rmax, gia=zona)
    v0, fu0, gl0 = VIOL(side0); best = (v0, side0, 0); hist = [round(v0, 2)]
    pu, pv, src = raggi(g, d, np.where(zona)[0]); pc = k_mono * np.maximum(a[src], 0.01)
    if spess > 0:
        qu, qv, qs = raggi_spess(g, d, np.where(zona)[0], spess); pu, pv, pc = np.r_[pu, qu], np.r_[pv, qv], np.r_[pc, k_spess * np.maximum(a[qs], 0.01)]
    kp = np.full(len(a), k_pref)
    if rif is not None:     # fedelta': lontano piu' di r_fed mm dal disegno l'etichetta di partenza costa k_fed (sopra lo spessore, sotto lo sfilo)
        kp[~_entro(g, cKDTree(rif), r_fed, r_fed)] = k_fed
    us = np.where(side0, kp * a, 0.0); ut = np.where(side0, 0.0, kp * a)
    side = side0; xu, xv = np.zeros(0, np.int64), np.zeros(0, np.int64); fu_, gl_ = fu0, gl0; free = free0
    for it in range(rounds):
        if best[0] <= 0.05: break
        if len(fu_):
            kv = cKDTree(g['cen'][np.r_[fu_, gl_]]); free |= _entro(g, kv, R2, R2 + 0.1, gia=free)
        xu, xv = np.r_[xu, fu_], np.r_[xv, gl_]                     # violazioni dirette: sopra -> sotto colpita
        # solo gli archi con un estremo libero (mincut ignora gli altri): stessi archi, stesso ordine
        ka, kr, kx = free[Au] | free[Av], free[pu] | free[pv], free[xu] | free[xv]
        PU, PV = np.r_[Au[ka], pu[kr], xu[kx]], np.r_[Av[ka], pv[kr], xv[kx]]; PC = np.r_[Ac[ka], pc[kr], (4 * k_mono * np.maximum(a[xu], 0.01))[kx]]
        hardU = side0 & ~free
        lab, _ = mincut(g, free, hardU, PU, PV, PC, us, ut)
        side = side0.copy(); side[free] = lab; side, _ = pulisci(g, side)
        v, fu_, gl_ = VIOL(side); hist.append(round(v, 2))
        if v < best[0] - 1e-6: best = (v, side, it + 1)
        R2 += 4.0
    return best[1], {'sfil_storia': hist, 'giri': best[2]}


def cerca_d(g, side, d, loops, gradi=(5, 10, 15, 20), naz=12, Rsub=25.0):
    """direzione entro 20 gradi che minimizza la violazione (etichette fisse, sorgenti entro Rsub dai cicli)"""
    V, F = g['V'], g['F']; low = np.where(~side)[0]; sc_low = scena(V, F[low])
    ks = cKDTree(campiona(V, loops, 1.0)); near = np.where(side & (ks.query(g['cen'], distance_upper_bound=Rsub)[0] <= Rsub))[0]
    f = lambda v: _viol(V, F, side, v, sorgenti=near, sc_low=sc_low, cen=g['cen'], area=g['area'], fn=g['tm'].face_normals)[0]
    e1 = nrm(np.cross(d, [1, 0, 0] if abs(d[0]) < .9 else [0, 1, 0])); e2 = np.cross(d, e1); cand = [(f(d), 0.0, d)]
    for gr in gradi:
        for k in range(naz):
            ph = 2 * np.pi * k / naz; v = np.cos(np.radians(gr)) * d + np.sin(np.radians(gr)) * (np.cos(ph) * e1 + np.sin(ph) * e2)
            cand.append((f(v), float(gr), v))
    cand.sort(key=lambda c: (round(c[0], 2), c[1])); return cand


# ------------------------------------------------------------------ fedelta
def _strokes(caso):
    S, L = np.asarray(caso['S'], float), np.asarray(caso['L']).astype(int); out = []
    for s in np.split(S, np.cumsum(L)[:-1]):
        if len(s) < 2: out.append(s); continue
        dd = np.r_[0, np.cumsum(np.linalg.norm(np.diff(s, axis=0), axis=1))]; t = np.arange(0, dd[-1] + 1e-9, 0.1)
        out.append(np.stack([np.interp(t, dd, s[:, i]) for i in range(3)], 1))
    return np.vstack(out)


def fedelta(caso, path, cn=None):
    """scarto della cucitura (vertici + punti ogni 0.25 mm) dal disegno S: medio/p95/max; concavita' media (se nota)"""
    V = caso.get('Vs', caso['V']) if np.issubdtype(np.asarray(path).dtype, np.integer) else None
    P = campiona(V, [np.asarray(path)], 0.25) if V is not None else np.asarray(path, float)
    dS = cKDTree(_strokes(caso)).query(P)[0]
    r = {'scarto_medio': round(float(dS.mean()), 2), 'scarto_p95': round(float(np.percentile(dS, 95)), 2), 'scarto_max': round(float(dS.max()), 2)}
    if cn is None and '_cn' in caso: cn = caso['_cn']
    if cn is not None and V is not None:
        lp = np.asarray(path); w = np.linalg.norm(V[lp] - V[np.roll(lp, -1)], axis=1); c = 0.5 * (cn[lp] + cn[np.roll(lp, -1)])
        r['concav_media'] = round(float((w * c).sum() / w.sum()), 3)
    return r


# ------------------------------------------------------------------ caso senza linea: sezioni lungo l'asse
def sezioni(g, p0, d, offs, hint):
    """per ogni offset lungo d: anello di sezione che contiene l'indizio (segue il baricentro). Area con segmenti orientati
    dalla normale delle facce, senza ordinare i punti. Ritorna lista (offset, area, punti ordinati o None, hint)"""
    V, F, tm = g['V'], g['F'], g['tm']; h = (V - p0) @ d; fh = h[F]; lo, hi = min(offs) - 1, max(offs) + 1
    fmx, fmn = fh.max(1), fh.min(1); sl = np.where((fmx >= lo) & (fmn <= hi))[0]; FE = tm.faces_unique_edges[sl]; EU = tm.edges_unique
    fn = tm.face_normals[sl]; e1 = nrm(np.cross(d, [1, 0, 0] if abs(d[0]) < .9 else [0, 1, 0])); e2 = np.cross(d, e1)
    fmx, fmn = fmx[sl], fmn[sl]; res = {}
    def una(o, hint):
        cf = np.where((fmx >= o - 1e-6) & (fmn <= o + 1e-6))[0]           # le altre facce non attraversano il piano
        FEc = FE[cf]; hA, hB = h[EU[FEc, 0]] - o + 1e-7, h[EU[FEc, 1]] - o + 1e-7
        cr = (hA > 0) != (hB > 0); st = cr.sum(1) == 2
        if not st.any(): return None
        fe = FEc[st]; c = cr[st]; ea = np.where(c[:, 0], fe[:, 0], fe[:, 1]); eb = np.where(c[:, 2], fe[:, 2], fe[:, 1])
        ue, inv = np.unique(np.r_[ea, eb], return_inverse=True); ia, ib = inv[:len(ea)], inv[len(ea):]
        va, vb = EU[ue, 0], EU[ue, 1]; hva, hvb = h[va] - o + 1e-7, h[vb] - o + 1e-7; tt = hva / (hva - hvb); X = V[va] + tt[:, None] * (V[vb] - V[va])
        p, q = X[ia], X[ib]; tg = np.cross(d, fn[cf[st]]); flip = ((q - p) * tg).sum(1) < 0
        p, q = np.where(flip[:, None], q, p), np.where(flip[:, None], p, q); ia2 = np.where(flip, ib, ia); ib2 = np.where(flip, ia, ib)
        n, lab = connected_components(coo_matrix((np.ones(len(ia)), (ia, ib)), shape=(len(ue), len(ue))), directed=False)
        sa = 0.5 * np.cross(p - p0, q - p0) @ d; area = np.bincount(lab[ia], weights=sa, minlength=n)
        P2, Q2 = np.c_[(p - hint) @ e1, (p - hint) @ e2], np.c_[(q - hint) @ e1, (q - hint) @ e2]
        ang = np.arctan2(P2[:, 0] * Q2[:, 1] - P2[:, 1] * Q2[:, 0], (P2 * Q2).sum(1)); wind = np.bincount(lab[ia], weights=ang, minlength=n)
        ok = np.where((np.abs(wind) > np.pi) & (area > 0))[0]
        if not len(ok): return None
        k = ok[np.argmin(area[ok])]; m = lab[ia] == k
        nx = dict(zip(ia2[m].tolist(), ib2[m].tolist())); st0 = next(iter(nx)); seq = [st0]
        while True:
            u = nx.get(seq[-1])
            if u is None or u == st0 or len(seq) > len(nx): break
            seq.append(u)
        return float(area[k]), X[np.array(seq)]
    out = []
    pos = sorted([o for o in offs if o >= 0]); neg = sorted([o for o in offs if o < 0], reverse=True); h0 = hint.copy()
    for seq in (pos, neg):
        hint = h0.copy()
        for o in seq:
            r = una(o, hint)
            if r is None: out.append((o, np.inf, None)); continue
            out.append((o, r[0], r[1])); hint = r[1].mean(0)          # conta solo la posizione in pianta
    out.sort(key=lambda r: r[0]); return out


def minimo_interno(rows, margine=3):
    A = np.array([r[1] for r in rows]); o = np.array([r[0] for r in rows]); fin = np.isfinite(A)
    best = None
    for i in range(len(A)):
        if not fin[i]: continue
        w = np.abs(o - o[i]) <= margine; inner = (o[i] - o.min() >= margine) and (o.max() - o[i] >= margine)
        if inner and A[i] <= A[w & fin].min() and (best is None or A[i] < A[best]): best = i
    return best


def collo_auto(g, caso, d, rep):
    """S e' solo un indizio di zona. Area di sezione lungo d da -30 a +40 (allargato finche' il minimo non e' interno), poi
    live-wire in un corridoio di +-5 mm su anelli candidati ogni 2 mm attorno al minimo. Sceglie per concavita' con area
    <= 1.15 x minimo e >= 85 mm2 (magnete 8x3)."""
    S = np.asarray(caso['S'], float); p0 = S.mean(0); lo, hi = -30.0, 40.0
    for _ in range(4):
        rows = sezioni(g, p0, d, list(np.arange(lo, hi + 1e-6, 1.0)), p0)
        i = minimo_interno(rows)
        if i is not None: break
        A = np.array([r[1] for r in rows]); j = int(np.nanargmin(np.where(np.isfinite(A), A, np.nan)))
        if rows[j][0] - lo < 3: lo -= 15
        if hi - rows[j][0] < 3: hi += 15
    if i is None: raise SystemExit('senza_linea: nessun minimo interno dell\'area di sezione tra %g e %g mm' % (lo, hi))
    o_min, a_min = rows[i][0], rows[i][1]
    rep['sezioni'] = {'intervallo': [lo, hi], 'offset_min': o_min, 'area_min': round(a_min, 1),
                      'area_estremi': [round(rows[0][1], 1) if np.isfinite(rows[0][1]) else None, round(rows[-1][1], 1) if np.isfinite(rows[-1][1]) else None],
                      'curva': [[r[0], round(r[1], 1) if np.isfinite(r[1]) else None] for r in rows[::2]]}
    # rifinitura del minimo a 0.5 mm
    fine = sezioni(g, p0, d, list(np.arange(o_min - 1.5, o_min + 1.51, 0.5)), rows[i][2].mean(0) - d * o_min + d * 0)
    fine = [r for r in fine if np.isfinite(r[1])]
    if fine:
        k = min(fine, key=lambda r: r[1]); o_min, a_min = k[0], min(a_min, k[1])
    rep['sezioni'].update(offset_min=round(float(o_min), 2), area_min=round(float(a_min), 1))
    cand = []
    hint_c = rows[i][2].mean(0)
    for do in (-4, -2, 0, 2, 4):
        o = o_min + do; r = sezioni(g, p0, d, [o], hint_c + d * (o - (hint_c - p0) @ d))
        if r[0][2] is None: continue
        ring = r[0][2]
        try:
            lp = T.livewire(g['V'], g['tm'], g['cn'], ring, np.array([len(ring)]), CR=5.0, lift=d)
        except SystemExit:
            continue
        lp = semplifica_ciclo(g, lp)
        if lp is None: continue
        P = g['V'][lp]; va = 0.5 * np.cross(P - P.mean(0), np.roll(P, -1, 0) - P.mean(0)).sum(0)
        c = {'offset': round(float(o), 2), 'area_piano': round(r[0][1], 1), 'area_cucitura': round(float(np.linalg.norm(va)), 1),
             'concav': round(concav_media(g, lp), 3), 'lunghezza': round(lunghezza(g['V'], lp), 1), 'path': lp,
             'inclinazione_gradi': round(float(np.degrees(np.arccos(min(1, abs(nrm(va) @ d))))), 1)}
        c['ok'] = bool(c['area_cucitura'] <= 1.15 * a_min and c['area_cucitura'] >= AREA_MAGNETE)
        cand.append(c)
    if not cand: raise SystemExit('senza_linea: nessun anello candidato percorribile')
    cand.sort(key=lambda c: (not c['ok'], -c['concav']))
    rep['candidati'] = [{k: v for k, v in c.items() if k != 'path'} for c in cand]
    return cand[0]['path']


def semplifica_ciclo(g, lp):
    """toglie vertici ripetuti (cappi) e controlla che sia un ciclo di spigoli"""
    out = []; pos = {}
    for v in lp.tolist():
        if v in pos:
            k = pos[v]
            for u in out[k + 1:]: pos.pop(u, None)
            out = out[:k + 1]
        else: pos[v] = len(out); out.append(v)
    lp = np.array(out, np.int64)
    if len(lp) < 3 or (faccia_di(g, lp, np.roll(lp, -1)) < 0).all(): return None
    ok = (faccia_di(g, lp, np.roll(lp, -1)) >= 0) | (faccia_di(g, np.roll(lp, -1), lp) >= 0)
    return lp if ok.all() else None


def _livewire(g, S, L, CR, d):
    """T.livewire con cache (attuale_concav rifa' lo stesso calcolo con CR=4)"""
    key = ('lw', _hs(np.asarray(S, float)), _hs(np.asarray(L)), float(CR), np.asarray(d, float).tobytes()); C = g['_cache']
    if key not in C:
        try: C[key] = (T.livewire(g['V'], g['tm'], g['cn'], S, L, CR=CR, lift=d), None)
        except SystemExit as e: C[key] = (None, e)
    p, e = C[key]
    if e is not None: raise SystemExit(*e.args)
    return p


def livewire_robusto(g, S, L, d):
    """live-wire della skill; se salta tra ancore, riprova con corridoio piu' largo"""
    err = None
    for CR in (4.0, 6.0, 9.0, 14.0):
        try:
            lp = _livewire(g, S, L, CR, d)
            lp = semplifica_ciclo(g, lp)
            if lp is not None: return lp, CR
        except SystemExit as e:
            err = str(e)
    raise SystemExit('live-wire non riuscito neanche con corridoio 14 mm (%s): il disegno passa su pelle non collegata? '
                     'controllare la mesh con mesh-hygiene' % err)


def principale(g, loops, rif):
    """ciclo principale = quello piu' vicino alla cucitura di riferimento"""
    kr = cKDTree(g['V'][rif]); sc = [np.mean(kr.query(g['V'][lp])[0] < 1.5) * lunghezza(g['V'], lp) for lp in loops]
    i = int(np.argmax(sc)); return loops[i], [lp for k, lp in enumerate(loops) if k != i]


def descrivi_anelli(g, loops):
    return [{'spigoli': int(len(lp)), 'lunghezza_mm': round(lunghezza(g['V'], lp), 1), 'centro': np.round(g['V'][lp].mean(0), 1).tolist(),
             'concav': round(concav_media(g, lp), 3)} for lp in loops]


# ------------------------------------------------------------------ API principale
def lembi_previsti(g, side, d, loops, r=6.0, amin=0.5):
    """pelle entro r mm dalla cucitura che dopo il taglio avra' meno di SPESS mm di materiale sfilabile dietro (_viol_spess sul
    lato finale): dove resteranno bordi sottili che lo sfilo non permette di ispessire. Regioni > amin mm2 per l'anteprima.
    Ritorna (facce, [{area, lunghezza, centro, punti}])"""
    kd = cKDTree(campiona(g['V'], loops, 0.5)); zs = np.where(_entro(g, kd, r, r))[0]
    _, U, Vv = _viol_spess(g, side, d, SPESS, sub=zs); f = np.unique(np.r_[U, Vv]); f = f[np.isin(f, zs)]
    if len(f) == 0: return f.astype(np.int64), []
    c = g['cen'][f]; p = cKDTree(c).query_pairs(0.8, output_type='ndarray')
    n, lab = connected_components(coo_matrix((np.ones(len(p)), (p[:, 0], p[:, 1])), shape=(len(c), len(c))), directed=False)
    A = np.bincount(lab, weights=g['area'][f], minlength=n); out = []; keep = np.zeros(len(f), bool)
    for j in np.argsort(-A):
        if A[j] < amin: break
        q = c[lab == j]; q0 = q - q.mean(0); keep |= lab == j
        L = float(np.ptp(q0 @ np.linalg.svd(q0, full_matrices=False)[2][0])) if len(q) > 2 else 0.0
        out.append({'area': round(float(A[j]), 2), 'lunghezza': round(L, 1), 'centro': np.round(q.mean(0), 1).tolist(), 'punti': np.round(q[::max(1, len(q) // 30)], 2).tolist()})
    return f[keep].astype(np.int64), out


def liscia(g, side, loops, d, R=4.0, alpha=1.5, k_pref=150.0, k_mono=1e5):
    """lisciatura finale (Davide, Joseph Hollo 12/2026): la capacita' di prepara (0.03 nei solchi) fa rincorrere alla cucitura
    ogni piega del modello a dente di sega. Qui un min-cut in una fascia di R mm attorno ai cicli con un costo di lunghezza
    piu' alto (alpha): segue ancora i solchi veri ma toglie zig-zag e curve inutili. Tiene i vincoli di sfilo e di spessore."""
    V, fa, fe = g['V'], g['fa'], g['fe']; a = g['area']
    ks = cKDTree(campiona(V, loops, 0.5)); free = _entro(g, ks, R, R + 0.1); sub = np.where(free)[0]
    el = np.linalg.norm(V[fe[:, 0]] - V[fe[:, 1]], axis=1); cm = 0.5 * (g['cn'][fe[:, 0]] + g['cn'][fe[:, 1]])
    cap = np.maximum(1000 * el * (alpha + ((1 - cm) / 2) ** 2), 1.0)
    pu, pv, src = raggi(g, d, sub); qu, qv, qs = raggi_spess(g, d, sub, SPESS)
    PU = np.r_[fa[:, 0], fa[:, 1], pu, qu]; PV = np.r_[fa[:, 1], fa[:, 0], pv, qv]
    PC = np.r_[cap, cap, k_mono * np.maximum(a[src], 0.01), 0.2e5 * np.maximum(a[qs], 0.01)]
    us = np.where(side, k_pref * a, 0.0); ut = np.where(side, 0.0, k_pref * a)
    lab, _ = mincut(g, free, side & ~free, PU, PV, PC, us, ut)
    s2 = side.copy(); s2[free] = lab; s2, _ = pulisci(g, s2); return s2



def lati_da_semi(g, semi, semi_C=None):
    """etichetta iniziale da semi rigidi per faccia (+1 sopra, -1 sotto, 0 libera): min-cut con le capacita'
    dei solchi solo sulle facce libere. Se la saldatura ha cambiato le facce, i semi si riportano per centro faccia."""
    semi = np.asarray(semi)
    if len(semi) != g['nF']:
        semi = semi[cKDTree(np.asarray(semi_C, float)).query(g['cen'], workers=-1)[1]]
    hardU = semi > 0; free = semi == 0
    fa, cap = g['fa'], g['cap']; pu = np.r_[fa[:, 0], fa[:, 1]]; pv = np.r_[fa[:, 1], fa[:, 0]]; pc = np.r_[cap, cap]
    lab, fl = mincut(g, free, hardU, pu, pv, pc); side = hardU.copy(); side[free] = lab
    return side

def trova_cucitura(caso, out_dir=None):
    t0 = time.time(); rep = {'caso': caso.get('nome', '?')}
    V, F, rep['saldatura'] = salda(caso['V'], caso['F']); caso['Vs'] = V
    d = nrm(np.asarray(caso['d'], float)); g = prepara(V, F); caso['_cn'] = g['cn']; rep['t_prepara'] = round(time.time() - t0, 1)
    auto = int(np.asarray(caso.get('auto', 0))) == 1
    if 'semi' in caso:
        side0 = lati_da_semi(g, caso['semi'], caso.get('semi_C')); lp0 = cicli(g, side0)
        kS = cKDTree(np.asarray(caso['S'], float)); path0 = lp0[int(np.argmax([np.mean(kS.query(V[l])[0] < 1.0) * len(l) for l in lp0]))]
        rep['corridoio'] = 'semi'; rep['anelli_semi'] = descrivi_anelli(g, lp0)
    elif auto: path0 = collo_auto(g, caso, d, rep); rep['corridoio'] = 5.0
    else: path0, rep['corridoio'] = livewire_robusto(g, np.asarray(caso['S'], float), np.asarray(caso['L']).astype(int), d)
    rep['t_livewire'] = round(time.time() - t0, 1)
    side = orienta(g, side0 if 'semi' in caso else lati_da_cucitura(g, path0), d)
    side, rep['pulizia_1'] = pulisci(g, side)
    loops = cicli(g, side); main, extra = principale(g, loops, path0)
    v0 = _viol_g(g, side, d, 'cr')[0]; rep['sfil_dopo_mincut'] = round(v0, 2); rep['t_mincut'] = round(time.time() - t0, 1)
    if v0 > 0.05 and os.environ.get('CUCITURA_MONO', '1') != '0':
        side, rep['monotonia'] = monotono(g, side, [main] + extra, d)
        loops = cicli(g, side); main, extra = principale(g, loops, path0)
    vd = _viol_g(g, side, d, 'cr')[0]; rep['sfil_d_caso'] = round(vd, 3); d_usata = d; rep['t_monotonia'] = round(time.time() - t0, 1)
    main_ps = None
    if SPESS > 0 and os.environ.get('CUCITURA_SPESS', '1') != '0':
        # spessore (integrazione): pelle sopra con meno di SPESS mm di materiale che si possa sfilare dietro (lembi lungo pareti
        # quasi parallele a d): secondo min-cut con i vincoli di spessore, solo se non peggiora la sfilabilita'
        ks0 = cKDTree(campiona(V, [main] + extra, 0.5)); zs = np.where(_entro(g, ks0, 12, 12))[0]
        vs0 = _viol_spess(g, side, d, SPESS, sub=zs)[0]; rep['spessore_prima_mm2'] = round(vs0, 2)
        if vs0 > 0.5:
            rif = campiona(V, [path0], 0.25) if auto else _strokes(caso)
            s2, m2 = monotono(g, side, [main] + extra, d, spess=SPESS, k_spess=0.2e5, rif=rif, r_fed=float(os.environ.get('CUCITURA_RFED', '3.0')))
            vs1 = _viol_spess(g, s2, d, SPESS, sub=zs)[0]; v2 = _viol_g(g, s2, d, 'cr')[0]; rep['spessore_dopo_mm2'] = round(vs1, 2); rep['spessore_min_cut'] = m2
            if v2 <= max(vd, 0.05) + 1e-6 and vs1 < vs0:
                main_ps = main; side, vd = s2, v2; loops = cicli(g, side); main, extra = principale(g, loops, path0)
            else: rep['spessore_rifiutato'] = {'sfil': round(v2, 3), 'spessore': round(vs1, 2)}
        rep['t_spessore'] = round(time.time() - t0, 1)
    if vd > SOGLIA_SFIL and os.environ.get('CUCITURA_MONO', '1') != '0':
        cand = cerca_d(g, side, d, [main] + extra)
        rep['cono'] = [[round(c[0], 2), c[1], np.round(c[2], 4).tolist()] for c in cand[:3]]
        best = None
        for vv, gr, dv in cand[:2]:
            if gr == 0: continue
            s2, m2 = monotono(g, side, [main] + extra, dv); v2 = _viol_g(g, s2, dv, 'cr')[0]
            if best is None or v2 < best[0]: best = (v2, gr, dv, s2, m2)
        if best is not None:
            rep['d_proposta'] = np.round(best[2], 4).tolist(); rep['d_proposta_gradi'] = best[1]; rep['sfil_d_proposta'] = round(best[0], 3)
            if best[0] < vd:
                side, d_usata = best[3], best[2]; rep['monotonia_d_proposta'] = best[4]
                loops = cicli(g, side); main, extra = principale(g, loops, path0)
    la = float(os.environ.get('CUCITURA_LISCIA', '1.5'))
    if la > 0:
        # lisciatura: accettata solo se non peggiora sfilo e spessore e non aggiunge anelli
        ks0 = cKDTree(campiona(V, [main] + extra, 0.5)); zs = np.where(_entro(g, ks0, 12, 12))[0]
        L0 = lunghezza(V, main); vs_a = _viol_spess(g, side, d_usata, SPESS, sub=zs)[0]; va = _viol_g(g, side, d_usata, 'cr')[0]
        s2 = liscia(g, side, [main] + extra, d_usata, R=float(os.environ.get('CUCITURA_LISCIA_R', '4.0')), alpha=la)
        lo2 = cicli(g, s2); m2, e2 = principale(g, lo2, path0)
        vs_b = _viol_spess(g, s2, d_usata, SPESS, sub=zs)[0]; vb = _viol_g(g, s2, d_usata, 'cr')[0]
        ok = vb <= va + 0.05 and vs_b <= vs_a + 0.05 and len(e2) <= len(extra)
        rep['liscia'] = {'alpha': la, 'lunghezza_prima': round(L0, 1), 'lunghezza_dopo': round(lunghezza(V, m2), 1), 'spigoli_prima': int(len(main)),
                         'spigoli_dopo': int(len(m2)), 'sfil': [round(va, 3), round(vb, 3)], 'spessore': [round(vs_a, 2), round(vs_b, 2)], 'accettata': bool(ok)}
        if ok: side, main, extra = s2, m2, e2
    rep['d_usata'] = np.round(d_usata, 4).tolist(); rep['d_cambiata'] = bool(not np.allclose(d_usata, d))
    side = orienta(g, side, d_usata)
    rep['sfilabilita'] = round(_viol_g(g, side, d_usata, 'cr')[0], 3)
    rep['anelli_extra'] = descrivi_anelli(g, extra); rep['anelli_sotto_10'] = int(sum(len(e) < MIN_SPIGOLI for e in extra))
    rep['cucitura'] = descrivi_anelli(g, [main])[0]; rep['ripetuti'] = int(len(main) - len(np.unique(main)))
    rep['ritorni_pianta_mm'] = round(ritorni_pianta(V, main, d_usata), 1); rep['incroci_pianta'] = incroci_pianta(V, main, d_usata)
    rep['area_cucitura'] = round(area_ciclo(V, main), 1)
    if auto:
        am = rep['sezioni']['area_min']; rep['controllo_auto'] = {'ciclo_semplice': bool(rep['ripetuti'] == 0), 'nota_pianta': 'incroci in pianta = zig-zag sotto 0.5 mm su tratti quasi verticali',
            'concav_ok': bool(rep['cucitura']['concav'] >= 0.20), 'area_su_min': round(rep['area_cucitura'] / am, 3),
            'magnete_ok': bool(rep['area_cucitura'] >= AREA_MAGNETE), 'minimo_interno': True}
    rep['tempo_s'] = round(time.time() - t0, 1)
    if not auto: rep['fedelta'] = fedelta(caso, main, g['cn'])
    if main_ps is not None and not auto:
        # dove il passo di spessore ha spostato la cucitura oltre 4 mm dal disegno: tratti da approvare nell'anteprima
        S_ = _strokes(caso); kS = cKDTree(S_); P1 = campiona(V, [main], 0.25); d1 = kS.query(P1)[0]
        d0 = kS.query(campiona(V, [main_ps], 0.25))[0]; rep['fedelta_prima_spessore'] = fedelta(caso, main_ps, g['cn'])
        far = d1 > 4.0; tr = []
        if far.any():
            pr = cKDTree(P1[far]).query_pairs(2.0, output_type='ndarray'); n_, lab = connected_components(coo_matrix((np.ones(len(pr)), (pr[:, 0], pr[:, 1])), shape=(far.sum(), far.sum())), directed=False)
            for i in range(n_):
                q = P1[far][lab == i]; tr.append({'centro': np.round(q.mean(0), 1).tolist(), 'scarto_max': round(float(d1[far][lab == i].max()), 2), 'lunghezza_mm': round(0.25 * len(q), 1),
                                                  'punti': np.round(q[::4], 2).tolist()})
        rep['spostata_per_spessore'] = tr; rep['scarto_max_fuori_spostamenti'] = round(float(d1[~far].max()) if (~far).any() else 0.0, 2)
    lf, rep['lembi_previsti'] = lembi_previsti(g, side, d_usata, [main] + extra)
    for k in ('scene_low', 'cr'): g['_cache'].pop(k, None)       # memoria: le scene della pelle sotto non servono piu'
    cuc = {'path': main, 'extra': extra, 'side': side, 'd': d_usata, 'rep': rep, 'V': V, 'F': F, '_g': g, 'lembi_facce': lf, '_ctx': ctx(g)}
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        np.savez(os.path.join(out_dir, 'cucitura.npz'), path=main, extra=np.concatenate(extra) if extra else np.zeros(0, np.int64),
                 extra_len=np.array([len(e) for e in extra], np.int64), side=side, d=d_usata, punti=V[main], lembi_facce=lf, hash=str(caso.get('_hash', '')))
        json.dump(rep, open(os.path.join(out_dir, 'rep.json'), 'w'), indent=1, default=str)
    return cuc


def attuale_concav(caso, cuc):
    """solo la concavita' media della cucitura attuale della skill (live-wire sugli stessi tratti): per il cancello, ~1 s"""
    g = cuc['_g']; V = g['V']; d = nrm(np.asarray(caso['d'], float))
    try: p = _livewire(g, np.asarray(caso['S'], float), np.asarray(caso['L']).astype(int), 4.0, d)
    except SystemExit as e: return {'errore': str(e)}
    return {'concav_media': round(concav_media(g, p), 3)}


def attuale(caso, cuc):
    """stesse misure sulla cucitura attuale della skill (livewire + anelli_extra) sulla stessa mesh"""
    g = cuc['_g']; V, F = g['V'], g['F']; d = nrm(np.asarray(caso['d'], float)); r = {}
    try:
        if int(np.asarray(caso.get('auto', 0))) == 1: p = T.livewire(V, g['tm'], g['cn'], np.asarray(caso['S'], float), np.asarray(caso['L']).astype(int), lift=d)
        else: p = T.livewire(V, g['tm'], g['cn'], np.asarray(caso['S'], float), np.asarray(caso['L']).astype(int), lift=d)
        side, ex = T.anelli_extra(V, F, g['tm'], g['cn'], p); side = orienta(g, side, d)
    except SystemExit as e:
        return {'errore': str(e)}
    r['sfilabilita'] = round(sfilabilita(V, F, side, d), 3); r['anelli_extra_spigoli'] = [int(len(e)) for e in ex]
    r['anelli_sotto_10'] = int(sum(len(e) < MIN_SPIGOLI for e in ex)); r['concav_media'] = round(concav_media(g, p), 3)
    r['ritorni_pianta_mm'] = round(ritorni_pianta(V, p, d), 1); r['incroci_pianta'] = incroci_pianta(V, p, d); r.update(fedelta(caso, p, g['cn']))
    P = V[p]; va = 0.5 * np.cross(P - P.mean(0), np.roll(P, -1, 0) - P.mean(0)).sum(0); r['area_cucitura'] = round(float(np.linalg.norm(va)), 1)
    return r


# ------------------------------------------------------------------ anteprima (Blender, senza tagliare)
BL = r'''
import bpy, sys, numpy as np, math
from mathutils import Vector
a = sys.argv[sys.argv.index('--') + 1:]; z = np.load(a[0]); png = a[1]
bpy.ops.wm.read_factory_settings(use_empty=True); sc = bpy.context.scene
def mat(n, c):
    m = bpy.data.materials.new(n); m.diffuse_color = (*c, 1); return m
MU, ML, MR, MB = mat('sopra', (0.86, 0.62, 0.42)), mat('sotto', (0.48, 0.62, 0.82)), mat('cucitura', (0.95, 0.05, 0.05)), mat('lama', (1, 0.85, 0.1))
MG, MO, MM = mat('linea_utente', (0.1, 0.85, 0.2)), mat('spostato', (1.0, 0.55, 0.0)), mat('lembo', (0.9, 0.1, 0.9))
def mesh(V, F, mats, mi, loc, rz):
    me = bpy.data.meshes.new('m'); me.vertices.add(len(V)); me.vertices.foreach_set('co', V.astype(np.float32).ravel())
    me.loops.add(F.size); me.loops.foreach_set('vertex_index', F.astype(np.int32).ravel()); me.polygons.add(len(F))
    me.polygons.foreach_set('loop_start', np.arange(0, F.size, 3, dtype=np.int32)); me.update(calc_edges=True)
    for m in mats: me.materials.append(m)
    if mi is not None: me.polygons.foreach_set('material_index', mi.astype(np.int32))
    me.polygons.foreach_set('use_smooth', np.ones(len(F), bool)); me.set_sharp_from_angle(angle=math.radians(30))
    ob = bpy.data.objects.new('o', me); sc.collection.objects.link(ob); ob.location = loc; ob.rotation_euler = (0, 0, rz); return ob
def tubo(P, loc, rz, r, M=None, ciclo=True):
    if len(P) < 2: return
    cu = bpy.data.curves.new('c', 'CURVE'); cu.dimensions = '3D'; sp = cu.splines.new('POLY'); sp.points.add(len(P) - 1)
    sp.points.foreach_set('co', np.c_[P, np.ones(len(P))].astype(np.float32).ravel()); sp.use_cyclic_u = ciclo; cu.bevel_depth = r
    ob = bpy.data.objects.new('l', cu); sc.collection.objects.link(ob); cu.materials.append(M or MR); ob.location = loc; ob.rotation_euler = (0, 0, rz)
def tratti(key, lk, loc, rz, r, M):
    if key not in z.files: return
    for q in np.split(z[key], np.cumsum(z[lk])[:-1]): tubo(q, loc, rz, r, M, False)
V, F, mi, w, r = z['V'], z['F'], z['mi'], float(z['w']), float(z['r'])
lens = z['lens']; P = z['P']; parts = np.split(P, np.cumsum(lens)[:-1])
for k, (lx, rz) in enumerate(((-w / 2, 0.0), (w / 2, math.pi))):
    mesh(V, F, [MU, ML, MM], mi, (lx, 0, 0), rz)
    for q in parts: tubo(q, (lx, 0, 0), rz, r)
    tratti('US', 'UL', (lx, 0, 0), rz, 0.6 * r, MG); tratti('MS', 'ML_', (lx, 0, 0), rz, 1.8 * r, MO); tratti('RS', 'RL', (lx, 0, 0), rz, r, MR)
    if 'LV' in z.files: mesh(z['LV'], z['LF'], [MB], None, (lx, 0, 0), rz)
cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam')); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = 'ORTHO'; cam.data.ortho_scale = float(z['scala']); cam.data.clip_start = 0.5; cam.data.clip_end = 5000
el = math.radians(float(z['el'])); dv = Vector((0, -math.cos(el), math.sin(el))); cam.location = dv * 1500
cam.rotation_euler = (-dv).to_track_quat('-Z', 'Y').to_euler()
sc.render.engine = 'BLENDER_WORKBENCH'; sh = sc.display.shading; sh.light = 'STUDIO'; sh.color_type = 'MATERIAL'
sh.show_cavity = True; sh.cavity_type = 'BOTH'; sh.show_shadows = False
sc.render.resolution_x = 640; sc.render.resolution_y = 400; sc.render.filepath = png
sc.world = bpy.data.worlds.new('w'); sc.world.color = (.12, .12, .13)
bpy.ops.render.render(write_still=True)
'''


def _dentro(runs, half):
    """tratti aperti dei punti dentro il riquadro |p| <= half (coordinate gia' centrate)"""
    out = []
    for q in runs:
        k = (np.abs(q) <= half).all(1); i = 0
        while i < len(q):
            if not k[i]: i += 1; continue
            j = i
            while j < len(q) and k[j]: j += 1
            if j - i >= 2: out.append(q[i:j])
            i = j
    return out


def anteprima(caso, cuc, png, lama=None, el=22.0, centro=None, raggio=12.0):
    """due viste opposte (d -> +z, girata di 180 gradi attorno a d), lati in due colori, cucitura e anelli extra come tubo rosso,
    lama opzionale (V,F nel sistema del caso). Ritaglia la mesh attorno ai cicli. Nessun taglio."""
    png = os.path.abspath(png); V, F, side, d = cuc['V'], cuc['F'], cuc['side'], cuc['d']; R = rot_dz(d); loops = [cuc['path']] + list(cuc['extra'])
    Pall = V[np.concatenate(loops)] @ R.T; c0 = 0.5 * (Pall.min(0) + Pall.max(0)); ext = np.ptp(Pall, 0)
    half = 0.5 * ext + 0.35 * ext.max() + 8
    if centro is not None: c0 = np.asarray(centro, float) @ R.T; half = np.full(3, float(raggio))      # dettaglio attorno a un punto
    Vr = V @ R.T - c0; cen = Vr[F].mean(1)
    m = (np.abs(cen) <= half).all(1); Fk = F[m]; u, inv = np.unique(Fk, return_inverse=True); Vk = Vr[u]; Fk = inv.reshape(-1, 3)
    w = 2 * half[0] + 6; scala = max(2 * w, 2 * half[2] * 1.6 * 1.6) * 1.02
    P = np.vstack([Vr[np.r_[lp, lp[:1]]] for lp in loops]); lens = np.array([len(lp) + 1 for lp in loops])
    tmp = png[:-4] + '_scena.npz'; extra = {}
    tagliati = (lambda runs: _dentro(runs, half)) if centro is not None else (lambda runs: runs)
    if centro is not None:                                                                  # cucitura come tratti aperti nel riquadro
        rr = _dentro([Vr[np.r_[lp, lp[:1]]] for lp in loops], half); P = np.zeros((0, 3)); lens = np.array([0])
        if rr: extra.update(RS=np.vstack(rr), RL=np.array([len(q) for q in rr]))
    if lama is not None:
        LV = np.asarray(lama[0], float) @ R.T - c0; LF = np.asarray(lama[1], np.int64); lm = (np.abs(LV[LF].mean(1)) <= half).all(1)
        uu, ii = np.unique(LF[lm], return_inverse=True); extra = {'LV': LV[uu], 'LF': ii.reshape(-1, 3)}
    mi = np.where(side, 0, 1); lf = cuc.get('lembi_facce')
    if lf is not None and len(lf): mi[np.asarray(lf, np.int64)] = 2                       # lembi previsti (magenta)
    if 'S' in caso and int(np.asarray(caso.get('auto', 0))) != 1:                          # linea dell'utente (verde)
        Ls_ = np.asarray(caso['L']).astype(int); Su = np.asarray(caso['S'], float) @ R.T - c0
        us = tagliati(np.split(Su, np.cumsum(Ls_)[:-1]))
        if us: extra.update(US=np.vstack(us), UL=np.array([len(q) for q in us]))
    mv = tagliati([np.asarray(t['punti'], float) @ R.T - c0 for t in (cuc['rep'].get('spostata_per_spessore') or []) if len(t.get('punti', [])) > 1])
    if mv: extra.update(MS=np.vstack(mv), ML_=np.array([len(q) for q in mv]))       # tratti spostati (arancio)
    np.savez(tmp, V=Vk, F=Fk, mi=mi[m], P=P, lens=lens, w=w, r=0.005 * scala, scala=scala, el=el, **extra)
    bp = png[:-4] + '_bl.py'; open(bp, 'w').write(BL)
    r = subprocess.run([BLENDER, '-b', '--factory-startup', '--python', bp, '--', tmp, png], capture_output=True, text=True, encoding='utf-8', errors='replace')
    os.remove(tmp); os.remove(bp)
    if not os.path.exists(png): raise RuntimeError('anteprima fallita: ' + ' | '.join((r.stdout + r.stderr).strip().splitlines()[-4:]))
    return png


def main():
    a = sys.argv; inp, od = a[1], a[2]; os.makedirs(od, exist_ok=True)
    z = np.load(inp); caso = {k: z[k] for k in z.files}; caso['nome'] = os.path.splitext(os.path.basename(inp))[0]
    cuc = trova_cucitura(caso, od); rep = cuc['rep']
    rep['attuale'] = attuale(caso, cuc)
    if '--anteprima' in a:
        rep['anteprima'] = anteprima(caso, cuc, os.path.join(od, 'anteprima.png'))
    json.dump(rep, open(os.path.join(od, 'rep.json'), 'w'), indent=1, default=str)
    at = rep['attuale']; fe = rep.get('fedelta', {})
    print('%s | sfil %.2f (att %s) d_cambiata %s | concav %.3f (att %s) | scarto %s/%s (att %s/%s) | extra %s (att %s) | t %.1f s' % (
        caso['nome'], rep['sfilabilita'], at.get('sfilabilita'), rep['d_cambiata'], rep['cucitura']['concav'], at.get('concav_media'),
        fe.get('scarto_medio', '-'), fe.get('scarto_max', '-'), at.get('scarto_medio'), at.get('scarto_max'),
        [e['spigoli'] for e in rep['anelli_extra']], at.get('anelli_extra_spigoli'), rep['tempo_s']))


if __name__ == '__main__':
    main()
