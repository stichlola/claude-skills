"""Banco di prova per la divisione dei pezzi.
  python bench.py [--metodo modulo.py] [--out cartella] [--casi kala_base,kala_collo,karna_base,senza_linea] [--no-render] [--perni]
Il modulo deve avere taglia(caso, out_dir) (vedi metodo_attuale.py). Casi in casi/*.npz (prep_casi.py).
Per ogni caso misura: interferenza allo sfilo (lungo d e migliore direzione entro 20 gradi), area di taglio con < 0.8 mm
di materiale dietro, denti/schegge vicino al bordo del taglio, non-manifold, degeneri, doppi, isole, volume, tempo.
Scrive <out>/rapporto.json, <out>/<caso>/facce.png (le due facce di taglio) e stampa la tabella."""
import numpy as np, trimesh, manifold3d as m3, open3d as o3d, json, os, sys, time, subprocess, importlib.util, traceback
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
H = os.path.dirname(os.path.abspath(__file__))
BLENDER = 'C:/Program Files/Blender Foundation/Blender 5.1/blender.exe'
RENDER = 'C:/Users/david/Desktop/coding/claude-skills/plugins/studio/skills/miniature-accessory-rework/scripts/render_pezzo_workbench.py'
T32 = lambda x: o3d.core.Tensor(np.ascontiguousarray(x, np.float32))
CASI = ['kala_base', 'kala_collo', 'karna_base', 'senza_linea']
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


def ritaglia(V, F, box, m=3.0):
    """facce con il centro nel riquadro del taglio (allargato del 15% + m mm)"""
    V = np.asarray(V, float); F = np.asarray(F, np.int64); lo, hi = np.asarray(box[0]), np.asarray(box[1]); e = 0.15 * (hi - lo) + m
    k = ((V[F].mean(1) >= lo - e) & (V[F].mean(1) <= hi + e)).all(1); u, inv = np.unique(F[k], return_inverse=True)
    return V[u], inv.reshape(-1, 3)


def render(V1, F1, V2, F2, d, png, tmpd, box=None):
    """le due facce affiancate viste dall'alto (d -> +z): sotto com'e', sopra capovolto; box = riquadro del taglio (mondo)"""
    sys.path.insert(0, H); from metodo_attuale import rot_dz
    if box is not None: (V1, F1), (V2, F2) = ritaglia(V1, F1, box), ritaglia(V2, F2, box)
    R = rot_dz(d); A = np.asarray(V2, float) @ R.T; B = (np.asarray(V1, float) @ R.T) * [1, -1, -1]
    ca = A.mean(0); A -= ca; B -= B.mean(0); w = 0.5 * (np.ptp(A[:, 0]) + np.ptp(B[:, 0])) + 8
    zt = np.percentile(A[:, 2], 99.5); A[:, 2] -= zt; B[:, 2] -= np.percentile(B[:, 2], 99.5); B[:, 0] += w
    pa, pb = os.path.join(tmpd, '_r_sotto.npz'), os.path.join(tmpd, '_r_sopra.npz')
    np.savez(pa, V=A, F=F2); np.savez(pb, V=B, F=F1)
    r = subprocess.run([BLENDER, '-b', '--python', RENDER, '--', png, pa + ':0.62,0.66,0.72', pb + ':0.78,0.70,0.58', '--view', '-90', '78', '--res', '640'],
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    for p in (pa, pb): os.remove(p)
    return os.path.exists(png)


_CN = {}


def fedelta_cucitura(caso, P):
    """scarto della cucitura consegnata dal disegno S (cucitura_v2.fedelta; '-' nei casi senza linea) e concavita' media
    (concavita della skill sulla mesh originale, vertice piu' vicino, pesata con la lunghezza): un metodo che ignora la linea non passa"""
    sys.path.insert(0, H); import cucitura_v2 as CU
    P = np.asarray(P, float); r = {}
    if int(np.asarray(caso.get('auto', 0))) != 1:
        f = CU.fedelta(caso, P); r.update(scarto_medio=f['scarto_medio'], scarto_p95=f['scarto_p95'], scarto_max=f['scarto_max'])
    n = caso.get('nome', '?')
    if n not in _CN:
        V = np.asarray(caso['V'], float); _CN[n] = (CU.T.concavita(V, trimesh.Trimesh(V, np.asarray(caso['F'], np.int64), process=False)), cKDTree(V))
    cn, kd = _CN[n]; c = cn[kd.query(P)[1]]; w = np.linalg.norm(P - np.roll(P, -1, 0), axis=1)
    r['concav_media'] = round(float((w * 0.5 * (c + np.roll(c, -1))).sum() / max(w.sum(), 1e-9)), 3)
    return r


def misura(caso, out, rd, fare_render=True):
    oV, oF, d = caso['V'].astype(float), caso['F'].astype(np.int64), caso['d'] / np.linalg.norm(caso['d'])
    so = scena(oV, oF); mo = Mf(oV, oF); r = {'volume_originale': round(mo.volume(), 1)}
    (V1, F1), (V2, F2) = out['sopra'], out['sotto']
    r['igiene'] = {'sopra': igiene(V1, F1, (so, oV, oF)), 'sotto': igiene(V2, F2, (so, oV, oF))}
    A, B = Mf(V1, F1), Mf(V2, F2)
    r['manifold_ok'] = [str(A.status()), str(B.status())]
    vp = mo.volume() - A.volume() - B.volume(); r['volume_perso_mm3'] = round(vp, 2); r['volume_perso_%'] = round(100 * vp / mo.volume(), 3)
    r['sovrapposizione_pezzi_mm3'] = round((A ^ B).volume(), 3)
    it = interf(A, B, d); r['interf_d'] = {str(k): round(v, 2) for k, v in it.items()}; r['interf_d_max'] = round(max(it.values()), 2)
    bm, bg, bv = cono(A, B, d); r['interf_cono20_max'] = round(bm, 2); r['cono20_gradi'] = bg; r['cono20_dir'] = np.round(bv, 4).tolist()
    r['facce'] = {'sopra': facce_taglio(so, oV, V1, F1, d), 'sotto': facce_taglio(so, oV, V2, F2, d)}
    if out.get('cucitura') is not None: r['cucitura'] = fedelta_cucitura(caso, out['cucitura'])
    bx = [f.pop('_cap_box', None) for f in r['facce'].values()]; [f.pop('_regioni', None) for f in r['facce'].values()]
    box = [np.min([b[0] for b in bx if b], 0), np.max([b[1] for b in bx if b], 0)] if any(bx) else None
    if fare_render: r['render'] = os.path.join(rd, 'facce.png') if render(V1, F1, V2, F2, d, os.path.join(rd, 'facce.png'), rd, box) else None
    return r


def riga(n, r):
    if 'errore' in r: return '| %s | ERRORE: %s |' % (n, r['errore'][:90])
    g, f = r['igiene'], r['facce']; s = lambda k: '%s/%s' % (g['sopra'].get(k, '-'), g['sotto'].get(k, '-')); fs = lambda k: '%s/%s' % (f['sopra'].get(k, '-'), f['sotto'].get(k, '-'))
    cu = r.get('cucitura', {}); ca = r.get('note_metodo', {}).get('cancello', {})
    es = ca.get('esito', '-') + (' [%s]' % '; '.join(ca.get('bloccanti', []))[:90] if ca.get('bloccanti') else '')
    rm = lambda k: '%s/%s' % (f[k].get('regione_max_area', '-'), f[k].get('regione_max_lung', '-'))
    return '| %s | %s | %.2f | %.2f | %s | %s | %s | %s ; %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s/%s | %s | %.3f%% | %.0f |' % (
        n, es, r['interf_d_max'], r['interf_cono20_max'], fs('taglio_area_<0.8'), fs('pelle_sottile_nuova_area'), fs('sottile_mm2_per_mm'), rm('sopra'), rm('sotto'),
        fs('denti_n'), fs('bozzi_max_oltre2mm'), fs('bozzi_p95_oltre2mm'),
        s('non_manifold'), s('degeneri'), s('aghi_<0.005'), s('autoint_nuove'), s('doppi'), s('isole'), cu.get('scarto_medio', '-'), cu.get('scarto_max', '-'), cu.get('concav_media', '-'),
        r['volume_perso_%'], r['tempo_s'])


TESTA = ('| caso | esito cancello | interf d mm3 | cono20 mm3 | taglio <0.8 mm2 s/s | pelle nuova <0.8 mm2 s/s | sottile mm2/mm s/s | regione max area/lung s ; s | denti | bozzi max >2mm | bozzi p95 >2mm | non-manif | degeneri | aghi <0.005 | autoint nuove | doppi | isole | scarto cucitura medio/max mm | concav | vol perso | tempo s |\n|' + '---|' * 21)


def main():
    a = sys.argv; arg = lambda k, dv: a[a.index(k) + 1] if k in a else dv
    mp = arg('--metodo', os.path.join(H, 'metodo_attuale.py')); od = os.path.abspath(arg('--out', os.path.join(H, 'baseline')))
    casi = arg('--casi', ','.join(CASI)).split(','); os.makedirs(od, exist_ok=True)
    if '--perni' in a:                                             # perni/magneti su tutti i casi (TAGLIO_KW del metodo)
        kw = json.loads(os.environ.get('TAGLIO_KW', '{}')); kw['perni'] = True; os.environ['TAGLIO_KW'] = json.dumps(kw)
    spec = importlib.util.spec_from_file_location('metodo', mp); M = importlib.util.module_from_spec(spec); spec.loader.exec_module(M)
    rp = os.path.join(od, 'rapporto.json'); rep = json.load(open(rp)) if os.path.exists(rp) else {}
    rep['_metodo'] = mp
    for n in casi:
        z = np.load(os.path.join(H, 'casi', n + '.npz')); caso = {k: z[k] for k in z.files}; caso['nome'] = n
        rd = os.path.join(od, n); os.makedirs(rd, exist_ok=True); t0 = time.time(); print('==', n, flush=True)
        try:
            out = M.taglia(caso, rd); tt = time.time() - t0
            r = misura(caso, out, rd, '--no-render' not in a); r['tempo_s'] = round(tt, 1); r['note_metodo'] = out.get('note', {})
        except Exception as e:
            r = {'errore': '%s: %s' % (type(e).__name__, e), 'traccia': traceback.format_exc()[-1500:]}
        rep[n] = r; json.dump(rep, open(rp, 'w'), indent=1, default=str); print(riga(n, r), flush=True)
    tab = TESTA + '\n' + '\n'.join(riga(n, rep[n]) for n in CASI if n in rep)
    open(os.path.join(od, 'tabella.md'), 'w').write(tab + '\n'); print(tab)


if __name__ == '__main__':
    main()
