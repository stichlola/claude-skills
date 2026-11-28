"""Taglio che segue la cucitura con facce pulite: "bisettore armonico".
  python taglio_bisettore_armonico.py in.npz out_dir [--arretra 0.9] [--lift 0 0 1] [--hf 0.3] [--aniso 1.0] [--kerf 0.06] [--back 4] [--no-sformo]
in.npz: V (n,3) mm, F (m,3), S/L = tratti Annotate (oppure path = ciclo di vertici). Mesh manifold chiusa.

1. live-wire orientato sugli spigoli (cucitura nei solchi), min-cut sul grafo duale per gli anelli extra (coda, ali che toccano)
   -> ogni faccia della pelle ha un lato (+1 sopra / -1 sotto)
2. dentro il solido risolve Laplace(phi)=0 con phi=+1/-1 sulla pelle dei due lati (griglia 1 mm ovunque + griglia fine in un
   tubo attorno alla cucitura). La superficie phi=0 passa per la cucitura, entra nel solido lungo la BISETTRICE (mai radente
   alle pareti: sulla pelle phi vale +-1) e non esce mai dal solido -> niente denti, niente lamelle.
3. phi=0 (marching cubes) ispessita a lama di `kerf` mm; modello - lama -> due pezzi che combaciano con gioco = kerf.
--aniso < 1 indebolisce l'accoppiamento lungo lift: superficie piu' piatta (piu' facile da sfilare), entrata meno perpendicolare.
"""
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


def main():
    a = sys.argv; inp, out = a[1], a[2]; os.makedirs(out, exist_ok=True)
    opt = lambda k, dv: float(a[a.index(k) + 1]) if k in a else dv
    d = nrm(np.array([float(x) for x in a[a.index('--lift') + 1:a.index('--lift') + 4]])) if '--lift' in a else np.array([0, 0, 1.])
    sformo = '--no-sformo' not in a
    arretra = opt('--arretra', 0.9)
    hf, aniso, kerf, back, hc, Rn, wS = opt('--hf', 0.3), opt('--aniso', 1.0), opt('--kerf', 0.06), opt('--back', 4.0), 1.0, 4.0, 0.6
    t0 = time.time(); z = np.load(inp); V, F = z['V'].astype(float), z['F'].astype(np.int64)
    tm = trimesh.Trimesh(V, F, process=False); assert tm.is_watertight
    sc = o3d.t.geometry.RaycastingScene(); T32 = lambda x: o3d.core.Tensor(np.ascontiguousarray(x, np.float32))
    sc.add_triangles(T32(V), o3d.core.Tensor(F.astype(np.uint32)))
    cn = concavita(V, tm); path = z['path'].astype(np.int64) if 'path' in z else livewire(V, tm, cn, z['S'], z['L'], lift=d, back=back)
    side, extra = anelli_extra(V, F, tm, cn, path); loops = [path] + extra
    # il lato + e' quello piu' avanti lungo lift
    if (tm.triangles_center[side] @ d).mean() < (tm.triangles_center[~side] @ d).mean(): side = ~side
    S = []
    for lp in loops:
        P = V[np.r_[lp, lp[:1]]]
        for p, q in zip(P[:-1], P[1:]): S.append(p + (q - p) * np.linspace(0, 1, max(2, int(np.linalg.norm(q - p) / 0.15) + 1))[:-1, None])
    S = np.vstack(S); ks = cKDTree(S)
    print('cucitura %d vertici %.1f mm, anelli extra %s, %.1fs' % (len(path), np.linalg.norm(V[path] - V[np.roll(path, -1)], axis=1).sum(), [len(e) for e in extra], time.time() - t0), flush=True)
    occf = lambda P: sc.compute_occupancy(T32(P)).numpy() > 0.5

    def ghost(P):                                   # valore sulla pelle piu' vicina: segno del lato, sfumato a 0 sulla cucitura
        r = sc.compute_closest_points(T32(P)); sg = np.where(side[r['primitive_ids'].numpy()], 1.0, -1.0)
        return sg * np.minimum(1, ks.query(r['points'].numpy())[0] / wS)
    # pesi: assi della griglia = x,y,z; aniso lungo la componente dominante di lift
    wts = np.ones(3); wts[np.argmax(np.abs(d))] = aniso

    def griglia(lo, hi, h):
        ax = [np.arange(lo[i], hi[i] + h, h) for i in range(3)]; G = np.stack(np.meshgrid(*ax, indexing='ij'), -1)
        return ax, G.reshape(-1, 3), G.shape[:3]
    # vincolo di sformo (lift = +z): in ogni colonna, sotto la pelle "-" il materiale e' "-", sopra la pelle "+" e' "+"
    assert abs(d[2]) > 0.999, 'ruota il modello: lift deve essere +z'
    tc = np.concatenate([tm.triangles_center, V[F[:, 0]], V[F[:, 1]], V[F[:, 2]], 0.5 * (V[F[:, 0]] + V[F[:, 1]]), 0.5 * (V[F[:, 1]] + V[F[:, 2]]), 0.5 * (V[F[:, 2]] + V[F[:, 0]])])
    ts = np.tile(side, 7)

    def colonne(ax, P, sh, oc_, h, er):
        """maschere dei voxel interni da fissare a -1 e a +1"""
        zt = np.full(sh[:2], -1e9); zb = np.full(sh[:2], 1e9); ij = np.round((tc[:, :2] - [ax[0][0], ax[1][0]]) / h).astype(int)
        ok = (ij >= 0).all(1) & (ij[:, 0] < sh[0]) & (ij[:, 1] < sh[1])
        m = ok & ~ts; np.maximum.at(zt, (ij[m, 0], ij[m, 1]), tc[m, 2]); m = ok & ts; np.minimum.at(zb, (ij[m, 0], ij[m, 1]), tc[m, 2])
        e = 2 * er + 3                                               # chiude i buchi del campionamento, poi arretra di `er` voxel dal bordo
        zt = ndimage.minimum_filter(ndimage.maximum_filter(zt, 3), e); zb = ndimage.maximum_filter(ndimage.minimum_filter(zb, 3), e); Z = ax[2][None, None, :]
        neg = oc_ & (Z < zt[:, :, None] - 2 * h); pos = oc_ & (Z > zb[:, :, None] + 2 * h); both = neg & pos
        return neg & ~both, pos & ~both
    # --- griglia grossa su tutto il modello
    axc, Pc, shc = griglia(V.min(0) - 2 * hc, V.max(0) + 2 * hc, hc)
    occ = occf(Pc).reshape(shc); shell = ndimage.binary_dilation(occ) & ~occ
    phi = np.zeros(shc); phi[shell] = ghost(Pc[shell.ravel()])
    if sformo:
        ng, ps_ = colonne(axc, Pc, shc, occ, hc, 1); phi[ng] = -1; phi[ps_] = 1; phi, info = laplace(occ & ~ng & ~ps_, phi, wts)
    else: phi, info = laplace(occ, phi, wts)
    known = occ | shell
    ii = ndimage.distance_transform_edt(~known, return_distances=False, return_indices=True); phic = phi[tuple(ii)]
    print('griglia 1 mm: %d incognite, cg info %d, %.1fs' % (occ.sum(), info, time.time() - t0), flush=True)
    # --- scatola fine: cucitura +- Rn e tutta la superficie phi=0 della griglia grossa
    zc = occ & (ndimage.maximum_filter(np.where(known, phi, -9), 3) > 0) & (ndimage.minimum_filter(np.where(known, phi, 9), 3) < 0)
    Pz = Pc[zc.ravel()]; lo = np.minimum(S.min(0) - Rn - 1, Pz.min(0) - 2); hi = np.maximum(S.max(0) + Rn + 1, Pz.max(0) + 2)
    axf, Pf, shf = griglia(lo, hi, hf); nf = len(Pf)
    cidx = ((Pf - np.array([axc[0][0], axc[1][0], axc[2][0]])) / hc).T
    pc_f = ndimage.map_coordinates(phic, cidx, order=1, mode='nearest').reshape(shf)
    # serve solo vicino allo zero o alla cucitura
    sm = np.ones(shf, bool); si = np.clip(np.round((S - lo) / hf).astype(int), 0, np.array(shf) - 1); sm[si[:, 0], si[:, 1], si[:, 2]] = False
    dSg = ndimage.distance_transform_edt(sm) * hf                    # distanza dalla cucitura sulla griglia
    work = np.ones(shf, bool); near = work.ravel()
    oc = np.zeros(nf, bool); oc[near] = occf(Pf[near]); oc = oc.reshape(shf)
    tube = oc & (dSg <= Rn)
    edt_in = ndimage.distance_transform_edt(oc) * hf                  # distanza dalla pelle (dentro), approssimata sulla griglia
    val = pc_f.copy()
    skin_in = oc & ~tube & (edt_in < 1.5)                            # interno vicino alla pelle ma lontano dalla cucitura: lato della pelle
    shell = ndimage.binary_dilation(oc, iterations=3) & ~oc & work
    for m in (skin_in, shell): val[m] = ghost(Pf[m.ravel()])
    nfix = 0
    if sformo:
        ng, ps_ = colonne(axf, Pf, shf, oc, hf, int(round(arretra / hf))); ng &= tube; ps_ &= tube; val[ng] = -1; val[ps_] = 1; tube &= ~ng & ~ps_; nfix = int((ng | ps_).sum())
    val, info = laplace(tube, val, wts)
    print('griglia %.2f mm: scatola %s, tubo %d incognite, cg info %d, %.1fs' % (hf, shf, tube.sum(), info, time.time() - t0), flush=True)
    # lontano dalla cucitura liscia il campo (toglie gradini e bozzi dove griglia grossa e fine si incontrano)
    wsm = np.clip((dSg - 1.5) / 2.0, 0, 1) * (edt_in > 2 * hf); val = val * (1 - wsm) + ndimage.gaussian_filter(val, 1.5) * wsm
    valid = oc | shell
    vv, ff, _, _ = marching_cubes(val.astype(np.float32), 0.0, mask=valid)
    vv = lo + vv * hf; me = trimesh.Trimesh(vv, ff, process=True)
    # tiene solo i pezzi di superficie che toccano una cucitura (scarta bolle spurie)
    parts = me.split(only_watertight=False); keep = [p for p in parts if p.area > 5 and ks.query(p.vertices)[0].min() < 1.0]
    print('phi=0: %d componenti, tenute %d (aree %s)' % (len(parts), len(keep), [round(p.area) for p in keep]), flush=True)
    me = trimesh.util.concatenate(keep); me.merge_vertices()
    np.savez(os.path.join(out, 'lama.npz'), V=me.vertices, F=me.faces)
    bv_ = np.unique(me.edges[trimesh.grouping.group_rows(me.edges_sorted, require_count=1)]); sb_ = sc.compute_signed_distance(T32(me.vertices[bv_])).numpy()
    print('bordo lama: %d vertici, di cui dentro il solido %d (devono essere 0, altrimenti la lama non separa)' % (len(bv_), (sb_ < -0.05).sum()), flush=True)
    # --- lama: superficie aperta ispessita di kerf
    n = me.vertex_normals; Vt, Vb = me.vertices + n * kerf / 2, me.vertices - n * kerf / 2; nv = len(Vt)
    ed = np.sort(me.edges, axis=1); eu, cnt = np.unique(ed, axis=0, return_counts=True); bset = set(map(tuple, eu[cnt == 1]))
    bd = np.array([e for e in me.edges if (min(e), max(e)) in bset])                # spigoli di bordo orientati come la faccia
    Fl = np.vstack([me.faces, me.faces[:, ::-1] + nv, np.c_[bd[:, 1], bd[:, 0], bd[:, 0] + nv], np.c_[bd[:, 1], bd[:, 0] + nv, bd[:, 1] + nv]])
    lama = Mf(np.vstack([Vt, Vb]), Fl); mo = Mf(V, F)
    print('lama: stato %s, volume %.2f mm3, bordo %d spigoli, %.1fs' % (lama.status(), lama.volume(), len(bd), time.time() - t0), flush=True)
    res = {'lama': str(lama.status())}
    cut = mo - lama; ps = sorted(cut.decompose(), key=lambda p: -p.volume())
    res['pezzi'] = [round(p.volume(), 2) for p in ps[:6]]; res['n_pezzi'] = len(ps); res['schegge_mm3'] = round(sum(p.volume() for p in ps[2:]), 3)
    if len(ps) < 2: print(json.dumps(res)); raise SystemExit('la lama non separa il modello')
    cen = lambda p: (np.array(p.to_mesh().vert_properties)[:, :3] @ d).mean()
    up, dn = sorted(ps[:2], key=lambda p: -cen(p))
    res['vol'] = [round(up.volume(), 1), round(dn.volume(), 1), round(mo.volume(), 1)]; res['vol_perso'] = round(mo.volume() - up.volume() - dn.volume(), 2)
    res['interf'] = {str(t): round((up.translate(list(d * t)) ^ dn).volume(), 2) for t in [0.3, 1, 2, 4, 8, 15, 30, 60]}
    res['igiene'] = {}
    for nme, p in (('sopra', up), ('sotto', dn)):
        v0 = p.volume(); p = sorted(p.simplify(0.002).decompose(), key=lambda q: -q.volume())[0]     # toglie triangoli degeneri e schegge
        mm = p.to_mesh(); v = np.array(mm.vert_properties)[:, :3]; f = np.array(mm.tri_verts); tq = trimesh.Trimesh(v, f, process=False)
        hgt = 2 * tq.area_faces / np.maximum(tq.edges_unique_length[tq.faces_unique_edges].max(1), 1e-12)
        res['igiene'][nme] = {'facce': len(f), 'chiusa': bool(tq.is_watertight), 'degeneri': int((tq.area_faces < 1e-8).sum()), 'piatte_<0.001': int((hgt < 0.001).sum()),
                              'vol_prima_dopo': [round(v0, 2), round(p.volume(), 2)]}
        np.savez(os.path.join(out, nme + '.npz'), V=v, F=f); trimesh.Trimesh(v, f, process=False).export(os.path.join(out, nme + '.stl'))
    np.save(os.path.join(out, 'cucitura.npy'), V[path])
    res['tempo'] = round(time.time() - t0, 1); print(json.dumps(res)); json.dump(res, open(os.path.join(out, 'rep.json'), 'w'))


if __name__ == '__main__':
    main()
