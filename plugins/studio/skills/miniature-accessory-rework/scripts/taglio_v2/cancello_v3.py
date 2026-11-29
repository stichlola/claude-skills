"""Cancello veloce: stesse misure (stesse chiavi, stessi numeri) di misure.py, calcolate solo dove servono.
- igiene: parti globali vettoriali (senza trimesh), autointersezioni dell'originale solo sulle facce vicine al taglio
  (ovic + facce il cui bbox puo' toccarle: il conteggio sulle ovic resta esatto)
- facce_taglio: un lancio di raggi per scena sull'unione delle maschere, un cKDTree per c[cap], bozzi a blocchi con eigh
- controlli_paralleli: igiene + facce_taglio di sopra e sotto in thread, autoint dell'originale una sola volta
- ctx (dict): riusa scena, Mf, centri e autoint dell'originale fra chiamate dello stesso caso
interf/cono/scena/Mf come in misure.py (booleane manifold = misura di verita')."""
import numpy as np, trimesh, manifold3d as m3, open3d as o3d, threading
from concurrent.futures import ThreadPoolExecutor
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
T32 = lambda x: o3d.core.Tensor(np.ascontiguousarray(x, np.float32))
SOGLIA = 0.8


def scena(V, F):
    s = o3d.t.geometry.RaycastingScene(); s.add_triangles(T32(V), o3d.core.Tensor(np.asarray(F, np.uint32))); return s


def Mf(V, F):
    m = m3.Mesh(vert_properties=np.asarray(V, np.float32), tri_verts=np.asarray(F, np.uint32)); m.merge(); return m3.Manifold(m)


def interf(A, B, d, ts=(0.3, 1, 2, 4, 8, 15, 30)):
    return {t: (A.translate(list(np.asarray(d) * t)) ^ B).volume() for t in ts}


def cono(A, B, d, gradi=(5, 10, 15, 20), naz=8, ts=(0.5, 1, 2, 4, 8, 15)):
    As, Bs = A.simplify(0.02), B.simplify(0.02); d = np.asarray(d) / np.linalg.norm(d)
    e1 = np.cross(d, [1, 0, 0] if abs(d[0]) < .9 else [0, 1, 0]); e1 /= np.linalg.norm(e1); e2 = np.cross(d, e1)
    best = (max(interf(As, Bs, d, ts).values()), 0.0, d)
    for g in gradi:
        for k in range(naz):
            ph = 2 * np.pi * k / naz; v = np.cos(np.radians(g)) * d + np.sin(np.radians(g)) * (np.cos(ph) * e1 + np.sin(ph) * e2)
            m = max(interf(As, Bs, v, ts).values())
            if m < best[0] - 1e-3: best = (m, g, v)
        if best[0] < 0.01: break
    return best


# ---------------------------------------------------------------- utilita'
def _cc_lab(n, p):
    return connected_components(coo_matrix((np.ones(len(p)), (p[:, 0], p[:, 1])), shape=(n, n)), directed=False)


def regioni(c, w, r=0.7, amin=0.05):
    if len(c) == 0: return 0, 0.0, 0.0
    n, lab = _cc_lab(len(c), cKDTree(c).query_pairs(r, output_type='ndarray'))
    a = np.bincount(lab, weights=w, minlength=n); a = a[a > amin]
    return int(len(a)), round(float(a.sum()), 2), round(float(a.max()) if len(a) else 0.0, 2)


def regioni_dettaglio(c, w, t, r=0.5, amin=0.05):
    if len(c) == 0: return []
    n, lab = _cc_lab(len(c), cKDTree(c).query_pairs(r, output_type='ndarray'))
    A = np.bincount(lab, weights=w, minlength=n); out = []
    for j in np.argsort(-A):
        if A[j] <= amin: break
        q = c[lab == j]; q0 = q - q.mean(0); L = float(np.ptp(q0 @ np.linalg.svd(q0, full_matrices=False)[2][0])) if len(q) > 2 else float(np.ptp(q0, 0).max())
        out.append({'area': round(float(A[j]), 2), 'lunghezza': round(L, 1), 'spess_mediano': round(float(np.median(t[lab == j])), 2),
                    'centro': np.round(q.mean(0), 1).tolist(), 'punti': q[::max(1, len(q) // 40)]})
    return out


def _vicini(kd, pts, r, lo, hi):
    """distanza dal cKDTree entro r (inf oltre), interrogando solo i punti nel bbox [lo-r, hi+r]"""
    out = np.full(len(pts), np.inf); m = np.all((pts >= lo - r) & (pts <= hi + r), axis=1)
    if m.any(): out[m] = kd.query(pts[m], distance_upper_bound=r, workers=-1)[0]
    return out


def _uniq_rows(S):
    """gruppi di righe intere uguali: (gruppo per riga, numero gruppi, primo indice di ogni gruppo), gruppi in ordine di prima comparsa"""
    o = np.lexsort(S.T[::-1]); Ss = S[o]
    new = np.r_[True, np.any(Ss[1:] != Ss[:-1], axis=1)]; gs = np.cumsum(new) - 1; ng = int(gs[-1]) + 1 if len(gs) else 0
    first = o[new]                                     # lexsort stabile: il primo di ogni gruppo e' l'indice minore
    perm = np.argsort(first, kind='stable'); rank = np.empty(ng, np.int64); rank[perm] = np.arange(ng)
    g = np.empty(len(S), np.int64); g[o] = rank[gs]
    return g, ng, first[perm]


def _key001(V):
    """etichetta di cella 0.001 (come np.unique(np.round(V / 0.001), axis=0)): solo i conteggi contano"""
    Q = np.round(V / 0.001).astype(np.int64); Q -= Q.min(0); s = Q.max(0) + 1
    if float(s[0]) * float(s[1]) * float(s[2]) < 9e18:
        _, inv = np.unique(Q[:, 0] * (s[1] * s[2]) + Q[:, 1] * s[2] + Q[:, 2], return_inverse=True); return inv.ravel()
    _, inv = np.unique(Q, axis=0, return_inverse=True); return inv.ravel()


def _ecount(Fm, nv):
    e = np.concatenate([Fm[:, [0, 1]], Fm[:, [1, 2]], Fm[:, [2, 0]]]); e.sort(axis=1)
    k = np.sort(e[:, 0] * nv + e[:, 1]); b = np.r_[True, k[1:] != k[:-1]]
    return np.diff(np.r_[np.nonzero(b)[0], len(k)])


def _merge8(V, F):
    """come trimesh merge_vertices (round(V*1e8), solo vertici usati, ordine di prima comparsa): (Vm, Fm)"""
    ref = np.zeros(len(V), bool); ref[F] = True; ri = np.nonzero(ref)[0]
    g, ng, first = _uniq_rows((V[ri] * (10 ** 8)).round().astype(np.int64))
    inv = np.zeros(len(V), np.int64); inv[ri] = g
    return V[ri[first]], inv[F]


def autoint(V, F, idx=None):
    """facce che si intersecano (pymeshlab), solo fra le facce idx se dato (identica a misure.autoint)"""
    import pymeshlab as ml
    F = np.asarray(F, np.int64); m = np.zeros(len(F), bool); idx = np.arange(len(F)) if idx is None else np.asarray(idx)
    if len(idx) == 0: return m
    u, inv = np.unique(F[idx], return_inverse=True)
    ms = ml.MeshSet(); ms.add_mesh(ml.Mesh(np.asarray(V, float)[u], inv.reshape(-1, 3).astype(np.int32))); ms.compute_selection_by_self_intersections_per_face()
    m[idx] = ms.current_mesh().face_selection_array().astype(bool); return m


# ---------------------------------------------------------------- contesto dell'originale
def contesto(so=None, oV=None, oF=None, ctx=None):
    ctx = {} if ctx is None else ctx
    if 'lock' not in ctx: ctx['lock'] = threading.Lock()
    if oV is not None and 'oV' not in ctx:
        oV = np.asarray(oV, float); oF = np.asarray(oF, np.int64); T = oV[oF]
        ctx.update(oV=oV, oF=oF, oc=T.mean(1), olo=T.min(1), ohi=T.max(1))
        ctx['oh'] = 0.5 * np.linalg.norm(ctx['ohi'] - ctx['olo'], axis=1); ctx['ohmax'] = float(ctx['oh'].max()) if len(oF) else 0.0
        ctx['ao'] = np.zeros(len(oF), bool); ctx['ao_ok'] = np.zeros(len(oF), bool)
    if so is not None and 'so' not in ctx: ctx['so'] = so
    if 'so' not in ctx and oV is not None: ctx['so'] = scena(oV, oF)
    return ctx


def _ovic_estesa(ctx, ovic):
    """ovic + facce dell'originale il cui bbox interseca quello di una faccia ovic (superinsieme: il conteggio sulle ovic resta esatto).
    facce normali: centro entro h_i + h_soglia (cKDTree); facce grandi (h > h_soglia, poche): prova bbox-bbox esatta a blocchi"""
    oc, lo, hi, oh = ctx['oc'], ctx['olo'], ctx['ohi'], ctx['oh']
    if len(ovic) == 0: return ovic
    if 'hs' not in ctx: ctx['hs'] = float(np.percentile(oh, 99.9)); ctx['grandi'] = np.nonzero(oh > ctx['hs'])[0]
    r = float(oh[ovic].max()) + ctx['hs'] + 1e-9
    cand = [ovic, np.nonzero(_vicini(cKDTree(oc[ovic]), oc, r, oc[ovic].min(0), oc[ovic].max(0)) < r)[0]]
    G = ctx['grandi']; Lo, Hi = lo[ovic], hi[ovic]
    G = G[np.all((lo[G] <= Hi.max(0)) & (hi[G] >= Lo.min(0)), axis=1)]
    for s in range(0, len(G), 64):
        g = G[s:s + 64]
        tocca = np.all((lo[g][:, None] <= Hi[None]) & (Lo[None] <= hi[g][:, None]), axis=2).any(1); cand.append(g[tocca])
    return np.unique(np.concatenate(cand))


def autoint_originale(ctx, ovic):
    """maschera delle autointersezioni dell'originale, esatta sulle facce ovic (calcolata una volta, poi riusata)"""
    with ctx['lock']:
        manca = ovic[~ctx['ao_ok'][ovic]]
        if len(manca):
            S = _ovic_estesa(ctx, manca)
            m = autoint(ctx['oV'], ctx['oF'], S); ctx['ao'][manca] = m[manca]; ctx['ao_ok'][manca] = True
        return ctx['ao']


# ---------------------------------------------------------------- preparazione di un pezzo (condivisa da igiene e facce_taglio)
def prepara(V, F, so, ctx=None):
    """geometria e maschere del pezzo: centri non saldati (igiene), mesh saldata come trimesh (facce_taglio), cap, cKDTree di c[cap]"""
    V = np.asarray(V, float); F = np.asarray(F, np.int64); P = {'V': V, 'F': F}
    c = V[F].mean(1); P['c'] = c
    Vm, Fm = _merge8(V, F); P['Vm'], P['Fm'] = Vm, Fm
    cm = Vm[Fm].mean(1); P['uguali'] = bool(np.array_equal(cm, c)); P['cm'] = cm
    P['cap'] = so.compute_distance(T32(c)).numpy() > 0.03
    P['capm'] = P['cap'] if P['uguali'] else so.compute_distance(T32(cm)).numpy() > 0.03
    return P


def _kdcap(P, w):
    """cKDTree dei centri di taglio: w = '' (non saldati, igiene) o 'm' (saldati, facce_taglio); uno solo se coincidono"""
    if P['uguali']: w = ''
    k = 'kd' + w
    if k not in P:
        cc = (P['c'] if w == '' else P['cm'])[P['cap' if w == '' else 'capm']]
        P[k] = (cKDTree(cc), cc.min(0), cc.max(0)) if len(cc) else None
    return P[k]


# ---------------------------------------------------------------- igiene
def _igiene_globale(V, F):
    inv = _key001(V); nu = int(inv.max()) + 1; doppi = int(len(V) - nu); Fm = inv[F]
    cnt = _ecount(Fm, nu); c0 = _ecount(F, len(V))
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]; ar = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    lmax = np.max([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)], axis=0)
    hgt = 2 * ar / np.maximum(lmax, 1e-12)
    ff = (Fm[:, 0] == Fm[:, 1]) | (Fm[:, 1] == Fm[:, 2]) | (Fm[:, 0] == Fm[:, 2])
    return {'facce': int(len(F)), 'non_manifold': int((cnt != 2).sum()), 'non_manifold_senza_saldare': int((c0 != 2).sum()),
            'degeneri': int(((ar < 1e-8) | (hgt < 0.001)).sum()), 'doppi': doppi, 'facce_collassate': int(ff.sum())}, hgt


def _isole_volume(Vm, Fm):
    """come trimesh (dopo merge_vertices): body_count = componenti del grafo dei vertici, volume = massa"""
    n = len(Vm); e = np.r_[Fm[:, [0, 1]], Fm[:, [1, 2]]]
    nc = connected_components(coo_matrix((np.ones(len(e), np.int8), (e[:, 0], e[:, 1])), shape=(n, n)), directed=False)[0]
    a, b, c = Vm[Fm[:, 0]], Vm[Fm[:, 1]], Vm[Fm[:, 2]]; vol = float(np.einsum('ij,ij->', a, np.cross(b, c))) / 6.0
    return int(nc), round(float(vol), 1)


def igiene(V, F, rif=None, ctx=None, prep=None, _ao=None):
    """come misure.igiene. rif = (scena originale, oV, oF). ctx: contesto dell'originale riusabile. prep: da prepara()"""
    V = np.asarray(V, float); F = np.asarray(F, np.int64)
    r, hgt = _igiene_globale(V, F)
    if prep is None: prep = {'V': V, 'F': F}
    if 'Vm' not in prep: prep['Vm'], prep['Fm'] = _merge8(V, F)
    nis, vol = _isole_volume(prep['Vm'], prep['Fm'])
    r.update({'isole': nis, 'volume': vol, 'aghi_<0.01': int((hgt < 0.01).sum()), 'aghi_<0.005': int((hgt < 0.005).sum())})
    r = {k: r[k] for k in ('facce', 'non_manifold', 'non_manifold_senza_saldare', 'degeneri', 'doppi', 'facce_collassate', 'isole', 'volume', 'aghi_<0.01', 'aghi_<0.005')}
    if rif is not None:
        so, oV, oF = rif; ctx = contesto(so, oV, oF, ctx)
        if 'cap' not in prep: prep.update(prepara(V, F, so, ctx))
        cap = prep['cap']
        if cap.any():
            vic, ovic = vicinanze(prep, ctx)
            ao = autoint_originale(ctx, ovic) if _ao is None else _ao()
            n0 = int(ao[ovic].sum()); n1 = int(autoint(V, F, vic).sum())
            r.update(_aghi_rif(r, n0, n1, hgt, vic, ctx, ovic))
    return r


def vicinanze(prep, ctx):
    """vic (facce del pezzo entro 1 mm dal taglio) e ovic (facce dell'originale entro 1 mm dal taglio)"""
    if 'vic' not in prep:
        kd, lo, hi = _kdcap(prep, '')
        prep['vic'] = np.nonzero(_vicini(kd, prep['c'], 1.0, lo, hi) < 1.0)[0]
        prep['ovic'] = np.nonzero(_vicini(kd, ctx['oc'], 1.0, lo, hi) < 1.0)[0]
    return prep['vic'], prep['ovic']


def _aghi_rif(r, n0, n1, hgt, vic, ctx, ovic):
    oV, oF = ctx['oV'], ctx['oF']
    oa, ob, oc_ = oV[oF[ovic, 0]], oV[oF[ovic, 1]], oV[oF[ovic, 2]]
    oh = np.linalg.norm(np.cross(ob - oa, oc_ - oa), axis=1) / np.maximum(np.max([np.linalg.norm(ob - oa, axis=1), np.linalg.norm(oc_ - ob, axis=1), np.linalg.norm(oa - oc_, axis=1)], 0), 1e-12)
    return {'autoint_taglio': n1, 'autoint_taglio_originale': n0, 'autoint_nuove': max(0, n1 - n0),
            'aghi_taglio': int((hgt[vic] < 0.01).sum()), 'aghi_taglio_originale': int((oh < 0.01).sum())}


# ---------------------------------------------------------------- facce di taglio
def _bozzi(cc, ac, kd, dbb, blocco=500):
    rng = np.random.default_rng(0); smp = rng.choice(len(cc), min(4000, len(cc)), replace=False, p=ac / ac.sum())
    dev, ok = [], []
    for s in range(0, len(smp), blocco):
        b = smp[s:s + blocco]; sm = cKDTree(cc[b]).sparse_distance_matrix(kd, 3.0, output_type='ndarray')
        o = np.argsort(sm['i'], kind='stable'); I, J = sm['i'][o], sm['j'][o]
        L = np.bincount(I, minlength=len(b)); v = L >= 12
        if not v.any(): continue
        keep = v[I]; I, J = I[keep], J[keep]; bv = b[v]; Lv = L[v]
        X = cc[J] - np.repeat(cc[bv], Lv, axis=0); st = np.r_[0, np.cumsum(Lv)[:-1]]
        mo = np.add.reduceat(X, st, axis=0) / Lv[:, None]
        Xc = X - np.repeat(mo, Lv, axis=0)
        C = np.add.reduceat(Xc[:, :, None] * Xc[:, None, :], st, axis=0)
        nn = np.linalg.eigh(C)[1][:, :, 0]
        dev.append(np.abs(np.einsum('ij,ij->i', mo, nn))); ok.append(bv)
    if not dev: return np.zeros(0), np.zeros(0)
    ok = np.concatenate(ok); return np.concatenate(dev), dbb.query(cc[ok], workers=-1)[0]


def facce_taglio(so, oV, V, F, d, ctx=None, prep=None, tm=None):
    """come misure.facce_taglio; prep da prepara() e tm (trimesh saldato) riusabili"""
    if prep is None: prep = {}
    if 'capm' not in prep: prep.update(prepara(V, F, so, ctx))
    if tm is None: tm = prep.get('tm')
    if tm is None: tm = trimesh.Trimesh(prep['Vm'], prep['Fm'], process=False)
    prep['tm'] = tm
    c, n, ar = tm.triangles_center, tm.face_normals, tm.area_faces
    sp = prep.get('sp')
    if sp is None: sp = prep['sp'] = scena(tm.vertices, tm.faces)
    cap = prep['capm']
    if cap.sum() == 0: return {'area_taglio': 0}
    fa = tm.face_adjacency; m = cap[fa[:, 0]] != cap[fa[:, 1]]; e = tm.face_adjacency_edges[m]
    kd, lo, hi = _kdcap(prep, 'm'); dcap = _vicini(kd, c, 4.0, lo, hi)
    nr3 = ~cap & (dcap < 3.0); n4 = dcap < 4.0
    if len(e):
        bp = np.concatenate([tm.vertices[e[:, 0]], tm.vertices[e[:, 1]], 0.5 * (tm.vertices[e[:, 0]] + tm.vertices[e[:, 1]])])
        dbb = cKDTree(bp); db = _vicini(dbb, c, 3.0, bp.min(0), bp.max(0)); near = (db > 1.0) & (db < 3.0)
    else: near = np.zeros(len(c), bool)
    # un lancio per scena sull'unione delle maschere
    Usp = cap | n4 | nr3 | near; Uso = n4 | nr3 | near if len(e) else np.zeros(len(c), bool)
    ray = lambda s, M: s.cast_rays(T32(np.c_[c[M] - n[M] * 1e-3, -n[M]]))['t_hit'].numpy()
    TP = np.full(len(c), np.nan, np.float32); TO = np.full(len(c), np.nan, np.float32)
    if Usp.any(): TP[Usp] = ray(sp, Usp)
    if Uso.any(): TO[Uso] = ray(so, Uso)
    t = TP[cap]; a = ar[cap]
    r = {'area_taglio': round(float(a.sum()), 1), 'taglio_spessore_min': round(float(t.min()), 2),
         'taglio_area_<0.8': round(float(a[t < SOGLIA].sum()), 2)}
    r['taglio_regioni_<0.8'] = regioni(c[cap][t < SOGLIA], a[t < SOGLIA])[0]
    if len(e) == 0: return r
    L = np.linalg.norm(tm.vertices[e[:, 0]] - tm.vertices[e[:, 1]], axis=1)
    ang = 180 - np.degrees(tm.face_adjacency_angles[m]); cv = tm.face_adjacency_convex[m]; ang[~cv] = 360 - ang[~cv]
    r['cucitura_mm'] = round(float(L.sum()), 1); r['cuneo_<30_%'] = round(float(100 * L[ang < 30].sum() / L.sum()), 1)
    tp, to = TP[near], TO[near]; capn = cap[near]
    thin = (tp < SOGLIA) & (capn | (to > tp + 0.3))
    k = regioni(c[near][thin], ar[near][thin], amin=0.1); r['denti_n'] = k[0]; r['denti_area'] = k[1]; r['dente_max_area'] = k[2]
    dev, dbz = _bozzi(c[cap], a, kd, dbb)
    if len(dev): r['bozzi_p95_mm'] = round(float(np.percentile(dev, 95)), 3); r['bozzi_max_mm'] = round(float(np.max(dev)), 3)
    lon = dbz > 2.0
    if lon.sum() > 20: r['bozzi_p95_oltre2mm'] = round(float(np.percentile(dev[lon], 95)), 3); r['bozzi_max_oltre2mm'] = round(float(dev[lon].max()), 3)
    tp, to = TP[nr3], TO[nr3]; new = (tp < SOGLIA) & (to > tp + 0.3)
    r['pelle_sottile_nuova_area'] = round(float(ar[nr3][new].sum()), 2)
    tp, to = TP[n4], TO[n4]; th = (tp < SOGLIA) & (cap[n4] | (to > tp + 0.3))
    r['sottile_area'] = round(float(ar[n4][th].sum()), 2); r['sottile_mm2_per_mm'] = round(r['sottile_area'] / max(r['cucitura_mm'], 1e-9), 3)
    rg = regioni_dettaglio(c[n4][th], ar[n4][th], tp[th]); r['_regioni'] = rg
    r['regione_max_area'] = rg[0]['area'] if rg else 0.0; r['regione_max_lung'] = max([g['lunghezza'] for g in rg], default=0.0)
    r['regioni_peggiori'] = [{k: g[k] for k in ('area', 'lunghezza', 'spess_mediano', 'centro')} for g in rg[:4]]
    r['_cap_box'] = [c[cap].min(0).tolist(), c[cap].max(0).tolist()]
    return r


# ---------------------------------------------------------------- tutto insieme, in parallelo
def controlli_paralleli(pezzi, so, oV, oF, d, ctx=None, workers=4):
    """igiene (con rif) e facce_taglio di 'sopra' e 'sotto' in thread; autoint dell'originale una sola volta (unione delle ovic).
    ritorna ({'sopra': igiene, 'sotto': igiene}, {'sopra': facce, 'sotto': facce}, ctx); ctx['prep'][k] ha tm, capm, sp del pezzo"""
    ctx = contesto(so, oV, oF, ctx); so = ctx['so']; K = list(pezzi)
    with ThreadPoolExecutor(workers) as ex:
        P = dict(zip(K, ex.map(lambda k: prepara(*pezzi[k], so, ctx), K))); ctx['prep'] = P   # tm, cap, sp riusabili dopo
        for k in K:
            if P[k]['cap'].any(): vicinanze(P[k], ctx)
        ov = [P[k]['ovic'] for k in K if 'ovic' in P[k]]
        fao = ex.submit(autoint_originale, ctx, np.unique(np.concatenate(ov))) if ov else None
        fg = {k: ex.submit(igiene, *pezzi[k], (so, ctx['oV'], ctx['oF']), ctx, P[k], (fao.result if fao else None)) for k in K}
        ff = {k: ex.submit(facce_taglio, so, oV, *pezzi[k], d, ctx, P[k]) for k in K}
        return {k: fg[k].result() for k in K}, {k: ff[k].result() for k in K}, ctx
