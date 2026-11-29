"""Misure del cancello (copiate senza modifiche da bench.py): scena, Mf, igiene, interf, facce_taglio e dipendenze."""
import numpy as np, trimesh, manifold3d as m3, open3d as o3d
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
T32 = lambda x: o3d.core.Tensor(np.ascontiguousarray(x, np.float32))
SOGLIA = 0.8          # mm di materiale minimo dietro il taglio / pareti


def scena(V, F):
    s = o3d.t.geometry.RaycastingScene(); s.add_triangles(T32(V), o3d.core.Tensor(np.asarray(F, np.uint32))); return s


def Mf(V, F):
    m = m3.Mesh(vert_properties=np.asarray(V, np.float32), tri_verts=np.asarray(F, np.uint32)); m.merge(); return m3.Manifold(m)


def regioni(c, w, r=0.7, amin=0.05):
    """regioni connesse (punti entro r) con area > amin: (numero, area totale, area della piu' grande)"""
    if len(c) == 0: return 0, 0.0, 0.0
    p = cKDTree(c).query_pairs(r, output_type='ndarray')
    n, lab = connected_components(coo_matrix((np.ones(len(p)), (p[:, 0], p[:, 1])), shape=(len(c), len(c))), directed=False)
    a = np.bincount(lab, weights=w, minlength=n); a = a[a > amin]
    return int(len(a)), round(float(a.sum()), 2), round(float(a.max()) if len(a) else 0.0, 2)


def autoint(V, F, idx=None):
    """facce che si intersecano (pymeshlab), solo fra le facce idx se dato"""
    import pymeshlab as ml
    F = np.asarray(F, np.int64); m = np.zeros(len(F), bool); idx = np.arange(len(F)) if idx is None else np.asarray(idx)
    if len(idx) == 0: return m
    u, inv = np.unique(F[idx], return_inverse=True)
    ms = ml.MeshSet(); ms.add_mesh(ml.Mesh(np.asarray(V, float)[u], inv.reshape(-1, 3).astype(np.int32))); ms.compute_selection_by_self_intersections_per_face()
    m[idx] = ms.current_mesh().face_selection_array().astype(bool); return m


_AO = {}


def regioni_dettaglio(c, w, t, r=0.5, amin=0.05):
    """regioni sottili connesse (punti entro r): lista ordinata per area di {area, lunghezza (estensione massima), spess_mediano, centro, punti}"""
    if len(c) == 0: return []
    p = cKDTree(c).query_pairs(r, output_type='ndarray')
    n, lab = connected_components(coo_matrix((np.ones(len(p)), (p[:, 0], p[:, 1])), shape=(len(c), len(c))), directed=False)
    A = np.bincount(lab, weights=w, minlength=n); out = []
    for j in np.argsort(-A):
        if A[j] <= amin: break
        q = c[lab == j]; q0 = q - q.mean(0); L = float(np.ptp(q0 @ np.linalg.svd(q0, full_matrices=False)[2][0])) if len(q) > 2 else float(np.ptp(q0, 0).max())
        out.append({'area': round(float(A[j]), 2), 'lunghezza': round(L, 1), 'spess_mediano': round(float(np.median(t[lab == j])), 2),
                    'centro': np.round(q.mean(0), 1).tolist(), 'punti': q[::max(1, len(q) // 40)]})
    return out


def igiene(V, F, rif=None):
    """sulla mesh COSI' COME CONSEGNATA (nessuna pulizia): definizioni della skill mesh-hygiene.
    rif = (scena originale, oV, oF): aggiunge autointersezioni e aghi (altezza < 0.01) entro 1 mm dal taglio, confrontati con
    l'originale nella stessa zona (nuove = pezzo - originale)"""
    V = np.asarray(V, float); F = np.asarray(F, np.int64)
    _, inv = np.unique(np.round(V / 0.001).astype(np.int64), axis=0, return_inverse=True); inv = inv.ravel()
    doppi = int(len(V) - inv.max() - 1); Fm = inv[F]
    e = np.sort(np.concatenate([Fm[:, [0, 1]], Fm[:, [1, 2]], Fm[:, [2, 0]]]), axis=1)
    _, cnt = np.unique(e[:, 0] * (inv.max() + 1) + e[:, 1], return_counts=True)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]; ar = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    lmax = np.max([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)], axis=0)
    hgt = 2 * ar / np.maximum(lmax, 1e-12)
    tm = trimesh.Trimesh(V, F, process=False); tm.merge_vertices()
    ff = (Fm[:, 0] == Fm[:, 1]) | (Fm[:, 1] == Fm[:, 2]) | (Fm[:, 0] == Fm[:, 2])
    e0 = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1); _, c0 = np.unique(e0[:, 0] * len(V) + e0[:, 1], return_counts=True)
    r = {'facce': int(len(F)), 'non_manifold': int((cnt != 2).sum()), 'non_manifold_senza_saldare': int((c0 != 2).sum()), 'degeneri': int(((ar < 1e-8) | (hgt < 0.001)).sum()),
         'doppi': doppi, 'facce_collassate': int(ff.sum()), 'isole': int(tm.body_count), 'volume': round(float(tm.volume), 1),
         'aghi_<0.01': int((hgt < 0.01).sum()), 'aghi_<0.005': int((hgt < 0.005).sum())}
    if rif is not None:
        so, oV, oF = rif; c = V[F].mean(1); cap = so.compute_distance(T32(c)).numpy() > 0.03
        if cap.any():
            kc = cKDTree(c[cap]); vic = kc.query(c, distance_upper_bound=1.0)[0] < 1.0
            oc = np.asarray(oV, float)[np.asarray(oF, np.int64)].mean(1); ovic = np.nonzero(kc.query(oc, distance_upper_bound=1.0)[0] < 1.0)[0]
            key = id(oF)
            if key not in _AO: _AO[key] = autoint(oV, oF)          # originale intero una volta per caso
            n0 = int(_AO[key][ovic].sum()); n1 = int(autoint(V, F, np.nonzero(vic)[0]).sum())
            oa, ob, oc_ = np.asarray(oV)[oF[ovic, 0]], np.asarray(oV)[oF[ovic, 1]], np.asarray(oV)[oF[ovic, 2]]
            oh = np.linalg.norm(np.cross(ob - oa, oc_ - oa), axis=1) / np.maximum(np.max([np.linalg.norm(ob - oa, axis=1), np.linalg.norm(oc_ - ob, axis=1), np.linalg.norm(oa - oc_, axis=1)], 0), 1e-12)
            r.update({'autoint_taglio': n1, 'autoint_taglio_originale': n0, 'autoint_nuove': max(0, n1 - n0),
                      'aghi_taglio': int((hgt[vic] < 0.01).sum()), 'aghi_taglio_originale': int((oh < 0.01).sum())})
    return r


def interf(A, B, d, ts=(0.3, 1, 2, 4, 8, 15, 30)):
    return {t: (A.translate(list(np.asarray(d) * t)) ^ B).volume() for t in ts}


def cono(A, B, d, gradi=(5, 10, 15, 20), naz=8, ts=(0.5, 1, 2, 4, 8, 15)):
    """migliore direzione entro 20 gradi da d: minimizza l'interferenza massima (pezzi semplificati 0.02 mm)"""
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


def facce_taglio(so, oV, V, F, d):
    """facce di taglio (lontane > 0.03 dalla pelle originale), spessore dietro, pareti nuove sottili, denti sul bordo"""
    tm = trimesh.Trimesh(np.asarray(V, float), np.asarray(F, np.int64), process=False); tm.merge_vertices()
    c, n, ar = tm.triangles_center, tm.face_normals, tm.area_faces; sp = scena(tm.vertices, tm.faces)
    cap = so.compute_distance(T32(c)).numpy() > 0.03
    if cap.sum() == 0: return {'area_taglio': 0}
    sp_ray = lambda s, cc, nn: s.cast_rays(T32(np.c_[cc - nn * 1e-3, -nn]))['t_hit'].numpy()
    t = sp_ray(sp, c[cap], n[cap]); a = ar[cap]
    r = {'area_taglio': round(float(a.sum()), 1), 'taglio_spessore_min': round(float(t.min()), 2),
         'taglio_area_<0.8': round(float(a[t < SOGLIA].sum()), 2)}
    r['taglio_regioni_<0.8'] = regioni(c[cap][t < SOGLIA], a[t < SOGLIA])[0]
    # bordo del taglio = spigoli tra faccia di taglio e pelle
    fa = tm.face_adjacency; m = cap[fa[:, 0]] != cap[fa[:, 1]]; e = tm.face_adjacency_edges[m]
    if len(e) == 0: return r
    bp = np.concatenate([tm.vertices[e[:, 0]], tm.vertices[e[:, 1]], 0.5 * (tm.vertices[e[:, 0]] + tm.vertices[e[:, 1]])])
    L = np.linalg.norm(tm.vertices[e[:, 0]] - tm.vertices[e[:, 1]], axis=1)
    ang = 180 - np.degrees(tm.face_adjacency_angles[m]); cv = tm.face_adjacency_convex[m]; ang[~cv] = 360 - ang[~cv]
    r['cucitura_mm'] = round(float(L.sum()), 1); r['cuneo_<30_%'] = round(float(100 * L[ang < 30].sum() / L.sum()), 1)
    # denti/schegge: lembi sottili (< 0.8 mm dietro) NUOVI a 1-3 mm dal bordo del taglio (il primo mm e' la punta del cuneo,
    # misurata a parte da cuneo_<30_%)
    db = cKDTree(bp).query(c, distance_upper_bound=3.0)[0]; near = (db > 1.0) & (db < 3.0)
    tp = sp_ray(sp, c[near], n[near]); to = sp_ray(so, c[near], n[near]); capn = cap[near]
    thin = (tp < SOGLIA) & (capn | (to > tp + 0.3))
    k = regioni(c[near][thin], ar[near][thin], amin=0.1); r['denti_n'] = k[0]; r['denti_area'] = k[1]; r['dente_max_area'] = k[2]
    # bozzi: scarto dal piano locale (raggio 3 mm) dei centri delle facce di taglio
    cc = c[cap]; ac = a; rng = np.random.default_rng(0); smp = rng.choice(len(cc), min(4000, len(cc)), replace=False, p=ac / ac.sum())
    kd = cKDTree(cc); dev = []; dbz = []; dbb = cKDTree(bp)
    for i in smp:
        nb = cc[kd.query_ball_point(cc[i], 3.0)]
        if len(nb) < 12: continue
        m0 = nb.mean(0); nn = np.linalg.svd(nb - m0, full_matrices=False)[2][2]; dev.append(abs((cc[i] - m0) @ nn)); dbz.append(dbb.query(cc[i])[0])
    if dev: r['bozzi_p95_mm'] = round(float(np.percentile(dev, 95)), 3); r['bozzi_max_mm'] = round(float(np.max(dev)), 3)
    dev, dbz = np.asarray(dev), np.asarray(dbz); lon = dbz > 2.0          # informativo: oltre 2 mm dal bordo (la curva imposta dalla cucitura resta fuori)
    if lon.sum() > 20: r['bozzi_p95_oltre2mm'] = round(float(np.percentile(dev[lon], 95)), 3); r['bozzi_max_oltre2mm'] = round(float(dev[lon].max()), 3)
    # pareti sottili nuove sulla pelle entro 3 mm (come misure_taglio.py)
    nr3 = ~cap & (cKDTree(c[cap]).query(c, distance_upper_bound=3.0)[0] < 3.0)
    tp = sp_ray(sp, c[nr3], n[nr3]); to = sp_ray(so, c[nr3], n[nr3]); new = (tp < SOGLIA) & (to > tp + 0.3)
    r['pelle_sottile_nuova_area'] = round(float(ar[nr3][new].sum()), 2)
    # insieme sottile unico (taglio < 0.8 + pelle nuova < 0.8) entro 4 mm dal taglio: densita' per mm di cucitura e regioni
    n4 = cKDTree(c[cap]).query(c, distance_upper_bound=4.0)[0] < 4.0
    tp = sp_ray(sp, c[n4], n[n4]); to = sp_ray(so, c[n4], n[n4]); th = (tp < SOGLIA) & (cap[n4] | (to > tp + 0.3))
    r['sottile_area'] = round(float(ar[n4][th].sum()), 2); r['sottile_mm2_per_mm'] = round(r['sottile_area'] / max(r['cucitura_mm'], 1e-9), 3)
    rg = regioni_dettaglio(c[n4][th], ar[n4][th], tp[th]); r['_regioni'] = rg
    r['regione_max_area'] = rg[0]['area'] if rg else 0.0; r['regione_max_lung'] = max([g['lunghezza'] for g in rg], default=0.0)
    r['regioni_peggiori'] = [{k: g[k] for k in ('area', 'lunghezza', 'spess_mediano', 'centro')} for g in rg[:4]]
    r['_cap_box'] = [c[cap].min(0).tolist(), c[cap].max(0).tolist()]
    return r


