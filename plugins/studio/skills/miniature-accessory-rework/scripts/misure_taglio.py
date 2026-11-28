"""Misure di pulizia del taglio:  python misure.py originale.npz pezzo1.npz [pezzo2.npz ...]
Per ogni pezzo: facce di taglio (lontane > 0.03 dalla pelle originale), spessore dietro il taglio (raggio lungo -n),
pareti sottili NUOVE sulla pelle entro 3 mm dal taglio, angolo del cuneo lungo la cucitura, igiene della mesh."""
import numpy as np, trimesh, open3d as o3d, sys, json
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
T32 = lambda x: o3d.core.Tensor(np.ascontiguousarray(x, np.float32))
def scena(V, F):
    s = o3d.t.geometry.RaycastingScene(); s.add_triangles(T32(V), o3d.core.Tensor(np.asarray(F, np.uint32))); return s
def spess(s, c, n):
    return s.cast_rays(T32(np.c_[c - n * 1e-3, -n]))['t_hit'].numpy()
def regioni(c, r=0.7):
    if len(c) == 0: return 0
    p = cKDTree(c).query_pairs(r, output_type='ndarray'); return connected_components(coo_matrix((np.ones(len(p)), (p[:, 0], p[:, 1])), shape=(len(c), len(c))), directed=False)[0]
z = np.load(sys.argv[1]); so = scena(z['V'], z['F']); out = {}
for f in sys.argv[2:]:
    q = np.load(f); tm = trimesh.Trimesh(q['V'].astype(float), q['F'], process=False); tm.merge_vertices()
    c, n, ar = tm.triangles_center, tm.face_normals, tm.area_faces; sp = scena(tm.vertices, tm.faces)
    cap = so.compute_distance(T32(c)).numpy() > 0.03
    r = {'facce': len(tm.faces), 'chiusa': bool(tm.is_watertight), 'isole': int(tm.body_count), 'degeneri': int((ar < 1e-8).sum()),
         'area_taglio': round(float(ar[cap].sum()), 1)}
    t = spess(sp, c[cap], n[cap]); a = ar[cap]
    r['taglio_spessore_min'] = round(float(t.min()), 2); r['taglio_area_<0.8'] = round(float(a[t < 0.8].sum()), 1); r['taglio_area_<0.4'] = round(float(a[t < 0.4].sum()), 1)
    r['taglio_regioni_<0.8'] = int(regioni(c[cap][t < 0.8]))
    near = ~cap & (cKDTree(c[cap]).query(c, distance_upper_bound=3.0)[0] < 3.0)
    tp = spess(sp, c[near], n[near]); to = spess(so, c[near], n[near]); new = (tp < 0.8) & (to > tp + 0.3)
    r['pelle_sottile_nuova_area'] = round(float(ar[near][new].sum()), 1); r['pelle_sottile_nuova_regioni'] = int(regioni(c[near][new]))
    fa = tm.face_adjacency; m = cap[fa[:, 0]] != cap[fa[:, 1]]; e = tm.face_adjacency_edges[m]; L = np.linalg.norm(tm.vertices[e[:, 0]] - tm.vertices[e[:, 1]], axis=1)
    ang = 180 - np.degrees(tm.face_adjacency_angles[m]); ang[~tm.face_adjacency_convex[m]] = 360 - ang[~tm.face_adjacency_convex[m]]
    r['cucitura_mm'] = round(float(L.sum()), 1); r['cuneo_<30_%'] = round(float(100 * L[ang < 30].sum() / L.sum()), 1); r['cuneo_<45_%'] = round(float(100 * L[ang < 45].sum() / L.sum()), 1)
    r['cuneo_mediano'] = round(float(np.median(np.repeat(ang, np.maximum(1, (L * 20).astype(int))))), 0)
    out[f] = r; print(f, json.dumps(r), flush=True)
