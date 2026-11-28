"""Prepara i 4 casi del banco di prova in casi/<nome>.npz  (V,F mm, S,L tratti, d sfilo, auto=1 se la linea e' proposta).
  python prep_casi.py            (sorgenti in sola lettura, copie solo qui)"""
import numpy as np, trimesh, manifold3d as m3, json, os, time, open3d as o3d
from scipy.optimize import minimize
from scipy.spatial import cKDTree
H = os.path.dirname(os.path.abspath(__file__)); C = os.path.join(H, 'casi'); os.makedirs(C, exist_ok=True)
SP = os.path.dirname(H)
KP = 'C:/Users/david/Documents/my music minis/adi silverman/karna_pezzi_v3/'
T32 = lambda x: o3d.core.Tensor(np.ascontiguousarray(x, np.float32))
nrm = lambda a: a / np.linalg.norm(a)


def Mf(V, F):
    m = m3.Mesh(vert_properties=np.asarray(V, np.float32), tri_verts=np.asarray(F, np.uint32)); m.merge(); return m3.Manifold(m)


def save(nome, **k):
    np.savez(os.path.join(C, nome + '.npz'), **k); print(nome, {a: np.shape(b) for a, b in k.items()}, flush=True)


def concav(V, F):
    from importlib.machinery import SourceFileLoader
    tm = trimesh.Trimesh(V, F, process=False); E = tm.edges_unique; vn = tm.vertex_normals
    deg = np.bincount(E.ravel(), minlength=len(V)); acc = np.zeros_like(V)
    np.add.at(acc, E[:, 0], V[E[:, 1]]); np.add.at(acc, E[:, 1], V[E[:, 0]])
    cav = np.einsum('ij,ij->i', acc / np.maximum(deg, 1)[:, None] - V, vn) / np.median(tm.edges_unique_length)
    for _ in range(2):
        a = np.zeros(len(V)); np.add.at(a, E[:, 0], cav[E[:, 1]]); np.add.at(a, E[:, 1], cav[E[:, 0]]); cav = .5 * cav + .5 * a / np.maximum(deg, 1)
    return np.clip(cav / np.percentile(np.abs(cav), 90), -1, 1)


def proponi_collo(V, F, d, p0, hint, lo=-14.0, hi=22.0, step=0.5):
    """sezioni perpendicolari a d attorno a p0: anello che contiene hint, area minima; poi entro +-3 mm sceglie il piano
    con il solco piu' marcato (concavita' media lungo l'anello). Ritorna i punti dell'anello (S) e info."""
    tm = trimesh.Trimesh(V, F, process=False); cn = concav(V, F); kv = cKDTree(V); rows = []
    h0 = hint.copy(); offs = list(np.arange(0, hi + 1e-6, step)) + list(np.arange(-step, lo - 1e-6, -step))
    for o in offs:
        if o == -step: hint = h0.copy()          # segue il baricentro dell'anello, in su e poi in giu' da 0
        org = p0 + d * o; sec = tm.section(plane_normal=d, plane_origin=org)
        if sec is None: continue
        e1 = nrm(np.cross(d, [1, 0, 0] if abs(d[0]) < .9 else [0, 1, 0])); e2 = np.cross(d, e1)
        h2 = np.array([(hint - org) @ e1, (hint - org) @ e2]); best = None
        for P3 in sec.discrete:
            if len(P3) < 8 or np.linalg.norm(P3[0] - P3[-1]) > 1e-3: continue
            q = np.c_[(P3 - org) @ e1, (P3 - org) @ e2]; x, y = q[:, 0] - h2[0], q[:, 1] - h2[1]
            wind = np.sum(np.unwrap(np.arctan2(y, x))[[-1]] - np.arctan2(y[0], x[0]))
            if abs(wind) > np.pi:
                ar = 0.5 * abs(np.dot(q[:-1, 0], q[1:, 1]) - np.dot(q[1:, 0], q[:-1, 1]))
                if best is None or ar < best[0]: best = (ar, P3)
        if best is None: continue
        P3 = best[1]
        best_area = best[0]
        hint = P3.mean(0)
        rows.append((o, best_area, float(cn[kv.query(P3)[1]].mean()), P3))
    rows.sort(key=lambda r: r[0]); A = np.array([r[1] for r in rows]); i0 = int(np.argmin(A))
    cand = [k for k, r in enumerate(rows) if abs(r[0] - rows[i0][0]) <= 3.0]
    k = max(cand, key=lambda k: rows[k][2] - 2.0 * (rows[k][1] / A[i0] - 1))
    o, a, c, P = rows[k]
    return P[:-1], {'offset': round(float(o), 2), 'area': round(float(a), 1), 'area_min': round(float(A[i0]), 1), 'offset_min': round(float(rows[i0][0]), 2), 'concav': round(c, 3)}


t0 = time.time()
# 1 kala_base
z = np.load(os.path.join(SP, 'kbase/in.npz')); save('kala_base', V=z['V'], F=z['F'], S=z['S'], L=z['L'], d=np.array([0, 0, 1.]), auto=0)
# 2 kala_collo: sfilo lungo l'asse del collo = normale del piano medio dei tratti, verso la testa
z = np.load(os.path.join(SP, 'kcollo/in.npz')); S = z['S']; c = S.mean(0); n = np.linalg.svd(S - c)[2][2]
V = z['V']; up = (V[(V - c) @ n > 0] - c).shape[0] < (V[(V - c) @ n < 0] - c).shape[0]   # la testa e' il lato piccolo
n = n if up else -n
save('kala_collo', V=V, F=z['F'], S=S, L=z['L'], d=n, auto=0)
# 3 karna_base: unione manifold
cache = os.path.join(C, '_karna_unione.npz')
if not os.path.exists(cache):
    ps = [trimesh.load(KP + 'Karna_%s.stl' % k) for k in ('Base', 'Drago', 'Testa')]
    Ms = [Mf(p.vertices, p.faces) for p in ps]; vs = [m.volume() for m in Ms]
    U0 = Ms[0] + Ms[1] + Ms[2]; cs = sorted(U0.decompose(), key=lambda p: -p.volume()); U = cs[0]   # via i vuoti chiusi (fori dei perni)
    mm = U.to_mesh(); UV = np.array(mm.vert_properties)[:, :3].astype(float); UF = np.array(mm.tri_verts).astype(np.int64)
    rep = {'pezzi_mm3': [round(v, 1) for v in vs], 'somma': round(sum(vs), 1), 'unione': round(U0.volume(), 1), 'guscio_esterno': round(U.volume(), 1), 'vuoti_tolti': len(cs) - 1, 'genus': U.genus()}
    print('unione', rep, flush=True)
    if abs(U0.volume() - sum(vs)) > 0.01 * sum(vs): raise SystemExit('STOP: unione perde/aggiunge volume in modo inatteso')
    np.savez(cache, V=UV, F=UF, rep=json.dumps(rep))
u = np.load(cache); UV, UF = u['V'], u['F']
# unione sporca (doppi/degeneri dalla booleana): pulita con mesh-hygiene/mesh_clean.py in Blender -> casi/_pul/Karna.stl
#   blender -b --python npz2blend.py -- casi/_karna_unione.npz casi/_pul/u.blend Karna ; blender -b casi/_pul/u.blend --python mesh_clean.py -- casi/_pul Karna
pul = os.path.join(C, '_pul', 'Karna.stl')
if os.path.exists(pul):
    t = trimesh.load(pul); UV, UF = np.asarray(t.vertices, float), np.asarray(t.faces, np.int64); print('unione pulita', len(UF), 'facce, volume', round(t.volume, 1), flush=True); print('unione', str(u['rep']), len(UF), 'facce', flush=True)
sb = np.load(KP + 'karna_base_cucitura.npz'); sf = np.load(KP + 'karna_base_superficie.npz')
sx, sy, z0 = float(sf['sx']), float(sf['sy']), float(sf['z0']); dB = np.asarray(sf['d'], float)
PH, zs, rs = np.radians(sb['PH']), sb['zs'], sb['rs'].astype(float)
sc = o3d.t.geometry.RaycastingScene(); sc.add_triangles(T32(UV), o3d.core.Tensor(UF.astype(np.uint32)))
def seam(cxy):
    ax = cxy[0] + sx * (zs - z0); ay = cxy[1] + sy * (zs - z0)
    return np.c_[ax + rs * np.cos(PH), ay + rs * np.sin(PH), zs]
cost = lambda cxy: float(np.median(sc.compute_distance(T32(seam(cxy))).numpy()))
g = UV[np.abs(UV[:, 2] - z0) < 3][:, :2].mean(0); best = min((minimize(cost, g + s, method='Nelder-Mead', options={'xatol': 1e-3, 'fatol': 1e-5}) for s in ([0, 0], [5, 5], [-5, 5], [5, -5], [-5, -5])), key=lambda r: r.fun)
S3 = seam(best.x); dd = sc.compute_distance(T32(S3)).numpy()
print('karna cucitura: centro asse', best.x.round(3), 'dist pelle mediana %.3f max %.2f' % (np.median(dd), dd.max()), flush=True)
# la cucitura viene da uno svolgimento radiale: dove la pelle e' nascosta (zampe, coda) salta fino a 22 mm.
# i salti > 2 mm vengono riempiti con il cammino piu' corto sugli spigoli della mesh (come un tratto disegnato sulla pelle)
def riempi(V, F, S, gap=2.0):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    tm = trimesh.Trimesh(V, F, process=False); E = tm.edges_unique; el = tm.edges_unique_length; kv = cKDTree(V); out = []; nf = 0
    for i in range(len(S)):
        p, q = S[i], S[(i + 1) % len(S)]; out.append(p)
        if np.linalg.norm(q - p) <= gap: continue
        m = 0.5 * (p + q); rr = 0.5 * np.linalg.norm(q - p) + 10; sel = np.zeros(len(V), bool); sel[kv.query_ball_point(m, rr)] = True
        ok = sel[E[:, 0]] & sel[E[:, 1]]; G = coo_matrix((el[ok], (E[ok, 0], E[ok, 1])), shape=(len(V), len(V))).tocsr()
        a, b = kv.query(p)[1], kv.query(q)[1]; _, pr = dijkstra(G, directed=False, indices=a, return_predecessors=True)
        seq = [b]
        while seq[-1] != a and pr[seq[-1]] >= 0: seq.append(pr[seq[-1]])
        if seq[-1] != a: raise SystemExit('STOP: salto della cucitura non collegabile sulla pelle (%d)' % i)
        out += list(V[seq[::-1][1:-1]]); nf += 1
    return np.array(out), nf
S3, nf = riempi(UV, UF, S3); g = np.linalg.norm(np.diff(np.vstack([S3, S3[:1]]), axis=0), axis=1)
print('karna cucitura: %d salti riempiti, passo max %.2f, lunghezza %.1f' % (nf, g.max(), g.sum()), flush=True)
save('karna_base', V=UV, F=UF, S=S3, L=np.array([len(S3)]), d=nrm(dB), auto=0)
# 4 senza_linea: collo di Karna, proposta automatica
j = json.load(open(KP + 'karna_tagli_v3.json')); dn = nrm(np.array(j['collo']['normale'], float))
P4, inf = proponi_collo(UV, UF, dn, np.array(j['collo']['punto'], float), np.array([1.2, -21.9, 110.7]))
print('proposta collo', inf, flush=True)
save('senza_linea', V=UV, F=UF, S=P4, L=np.array([len(P4)]), d=dn, auto=1, proposta=json.dumps(inf))
print('tempo %.1f' % (time.time() - t0))
