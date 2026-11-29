"""Funzioni locali (copiate senza modifiche da taglio_bisettore_armonico.py della skill): concavita, livewire, anelli_extra,
Mf, laplace; piu rot_dz (da metodo_attuale.py). Nessun percorso esterno."""
import numpy as np, trimesh, time, sys, os, json
import open3d as o3d, manifold3d as m3
from scipy import ndimage
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix, csr_matrix, diags
from scipy.sparse.linalg import cg
from scipy.ndimage import gaussian_filter1d
from scipy.sparse.csgraph import dijkstra, maximum_flow, breadth_first_order, connected_components
from skimage.measure import marching_cubes


def nrm(a):
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-12)


def concavita(V, tm):
    E = tm.edges_unique; vn = tm.vertex_normals
    deg = np.bincount(E.ravel(), minlength=len(V))
    acc = np.zeros_like(V); np.add.at(acc, E[:, 0], V[E[:, 1]]); np.add.at(acc, E[:, 1], V[E[:, 0]])
    cav = np.einsum('ij,ij->i', acc / np.maximum(deg, 1)[:, None] - V, vn)
    el = np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1); cav /= np.median(el)
    for _ in range(2):
        a = np.zeros(len(V)); np.add.at(a, E[:, 0], cav[E[:, 1]]); np.add.at(a, E[:, 1], cav[E[:, 0]])
        cav = 0.5 * cav + 0.5 * a / np.maximum(deg, 1)
    return np.clip(cav / np.percentile(np.abs(cav), 90), -1, 1)      # +1 solco, -1 cresta


def livewire(V, tm, cn, S, L, CR=4.0, lift=(0, 0, 1), back=4.0):
    lift = nrm(np.asarray(lift, float))
    st = np.split(S, np.cumsum(L)[:-1]); loop = [st[0]]; rest = list(range(1, len(st)))
    while rest:
        e = loop[-1][-1]
        best = min(rest, key=lambda i: min(np.linalg.norm(st[i][0] - e), np.linalg.norm(st[i][-1] - e)))
        s = st[best]; s = s if np.linalg.norm(s[0] - e) <= np.linalg.norm(s[-1] - e) else s[::-1]
        loop.append(s); rest.remove(best)
    A = np.concatenate(loop)
    Q = np.vstack([A, A[:1]]); d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]
    s = np.arange(0, d[-1], 0.5); A = np.stack([np.interp(s, d, Q[:, i]) for i in range(3)], 1)
    E = tm.edges_unique; el = tm.edges_unique_length
    dA, _ = cKDTree(A).query(V, distance_upper_bound=CR + 1); inn = dA <= CR
    ec = inn[E[:, 0]] & inn[E[:, 1]]; Ec = E[ec]
    cm = 0.5 * (cn[Ec[:, 0]] + cn[Ec[:, 1]]); dm = 0.5 * (dA[Ec[:, 0]] + dA[Ec[:, 1]])
    w = el[ec] * (0.08 + ((1 - cm) / 2) ** 2 + 0.25 * (dm / CR) ** 2)
    # grafo orientato: penalizza gli spigoli che in pianta (perpendicolare a lift) tornano indietro rispetto al disegno,
    # cosi' la cucitura non crea sottosquadri da sola
    ta = gaussian_filter1d(np.roll(A, -1, 0) - np.roll(A, 1, 0), 6, axis=0, mode='wrap'); ta -= np.outer(ta @ lift, lift)
    ta /= np.maximum(np.linalg.norm(ta, axis=1, keepdims=True), 0.3)          # sotto 0.3 mm/passo (tratto verticale) pesa meno
    ev = V[Ec[:, 1]] - V[Ec[:, 0]]; ev -= np.outer(ev @ lift, lift); _, ia = cKDTree(A).query(0.5 * (V[Ec[:, 0]] + V[Ec[:, 1]]))
    cs = (ev * ta[ia]).sum(1) / el[ec]
    G = (coo_matrix((w * (1 + back * np.maximum(0, -cs)), (Ec[:, 0], Ec[:, 1])), shape=(len(V), len(V))) +
         coo_matrix((w * (1 + back * np.maximum(0, cs)), (Ec[:, 1], Ec[:, 0])), shape=(len(V), len(V)))).tocsr()
    idxV = np.where(inn)[0]; kv = cKDTree(V[idxV]); anc = []
    for p in A[::20]:
        ii = idxV[kv.query_ball_point(p, 2.0)]
        if len(ii) == 0: ii = idxV[[kv.query(p)[1]]]
        anc.append(ii[np.argmax(cn[ii] - 0.3 * np.linalg.norm(V[ii] - p, axis=1) / 2)])
    path = []
    for i in range(len(anc)):
        s, t = anc[i], anc[(i + 1) % len(anc)]
        if s == t: continue
        _, pred = dijkstra(G, directed=True, indices=s, return_predecessors=True, limit=200)
        seq = [t]
        while seq[-1] != s and pred[seq[-1]] >= 0: seq.append(pred[seq[-1]])
        if seq[-1] != s: raise SystemExit('live-wire: salto tra ancore %d' % i)
        path += seq[::-1][:-1]
    out = []; pos = {}
    for v in path:                      # toglie i cappi
        if v in pos:
            k = pos[v]
            for u in out[k + 1:]: pos.pop(u, None)
            out = out[:k + 1]
        else:
            pos[v] = len(out); out.append(v)
    return np.array(out, dtype=np.int64)     # int64: path*len(V) va in overflow con int32


def anelli_extra(V, F, tm, cn, path):
    """min-cut tra i due lati della cucitura: lato per faccia + anelli (cicli di vertici) dei contatti extra"""
    nF = len(F); nV = len(V); fa = tm.face_adjacency; fe = np.sort(tm.face_adjacency_edges, axis=1)
    se = np.c_[path, np.roll(path, -1)]; key = lambda e: e[:, 0].astype(np.int64) * nV + e[:, 1]
    isseam = np.isin(key(fe), key(np.sort(se, axis=1)))
    assert isseam.sum() == len(path), "la cucitura non e' un ciclo di spigoli della mesh"
    de = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]); df = np.tile(np.arange(nF), 3)
    kk = key(de); o = np.argsort(kk); kk = kk[o]; df = df[o]
    Lf = df[np.searchsorted(kk, key(se))]; Rf = df[np.searchsorted(kk, key(se[:, ::-1]))]
    el = np.linalg.norm(V[fe[:, 0]] - V[fe[:, 1]], axis=1); cm = 0.5 * (cn[fe[:, 0]] + cn[fe[:, 1]])
    cap = np.maximum((1000 * el * (0.03 + ((1 - cm) / 2) ** 2)).astype(np.int32), 1); ok = ~isseam
    S, T = nF, nF + 1; BIG = 10 ** 8
    r = np.r_[fa[ok, 0], fa[ok, 1], np.full(len(Lf), S), Rf]; c = np.r_[fa[ok, 1], fa[ok, 0], Lf, np.full(len(Rf), T)]
    w = np.r_[cap[ok], cap[ok], np.full(len(Lf), BIG), np.full(len(Rf), BIG)].astype(np.int32)
    G = csr_matrix(coo_matrix((w, (r, c)), shape=(nF + 2, nF + 2)))
    res = maximum_flow(G, S, T)
    if res.flow_value >= BIG: raise SystemExit('cucitura con facce su entrambi i lati')
    R = G - res.flow; R.data = np.maximum(R.data, 0); R.eliminate_zeros()
    side = np.zeros(nF + 2, bool); side[breadth_first_order(R, S, return_predecessors=False)] = True; side = side[:nF]
    ce = fe[ok & (side[fa[:, 0]] != side[fa[:, 1]])]; loops = []
    if len(ce):
        g = coo_matrix((np.ones(len(ce)), (ce[:, 0], ce[:, 1])), shape=(nV, nV))
        _, lab = connected_components(g, directed=False)
        for i in np.unique(lab[ce[:, 0]]):
            e = ce[lab[ce[:, 0]] == i]; adj = {}
            for a, b in e: adj.setdefault(a, []).append(b); adj.setdefault(b, []).append(a)
            if any(len(v) != 2 for v in adj.values()):
                raise SystemExit('anello extra non semplice (%d spigoli)' % len(e))
            cyc = [e[0, 0], e[0, 1]]
            while True:
                n = [x for x in adj[cyc[-1]] if x != cyc[-2]][0]
                if n == cyc[0]: break
                cyc.append(n)
            loops.append(np.array(cyc, dtype=np.int64))
    return side, loops


def Mf(V, F):
    return m3.Manifold(m3.Mesh(vert_properties=np.asarray(V, np.float32), tri_verts=np.asarray(F, np.uint32)))


def laplace(unk, val, wts):
    """unk: bool (incognite); val: valori di Dirichlet sui vicini non incogniti (e stima iniziale). Ritorna val aggiornato."""
    n = int(unk.sum()); idx = np.full(unk.shape, -1, np.int64); idx[unk] = np.arange(n)
    pi = np.pad(idx, 1, constant_values=-1); pv = np.pad(val, 1, mode='edge'); sl = [slice(1, -1)] * 3
    rows, cols, dat = [], [], []; diag = np.zeros(n); b = np.zeros(n); me = idx[unk]
    for ax in range(3):
        for sh in (0, 2):
            s2 = list(sl); s2[ax] = slice(sh, pi.shape[ax] - 2 + sh)
            j = pi[tuple(s2)][unk]; v = pv[tuple(s2)][unk]; w = wts[ax]; diag += w; inn = j >= 0
            rows.append(me[inn]); cols.append(j[inn]); dat.append(np.full(inn.sum(), -w)); b[me[~inn]] += w * v[~inn]
    A = (coo_matrix((np.concatenate(dat), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)) + diags(diag)).tocsr()
    x, info = cg(A, b, x0=val[unk].astype(float), M=diags(1 / diag), rtol=1e-6, maxiter=4000)
    out = val.copy(); out[unk] = x; return out, info



def rot_dz(d):
    d = np.asarray(d, float) / np.linalg.norm(d); z = np.array([0, 0, 1.]); v = np.cross(d, z); c = d @ z
    if np.linalg.norm(v) < 1e-9: return np.eye(3) if c > 0 else np.diag([1, -1, -1.])
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]]); return np.eye(3) + K + K @ K / (1 + c)

