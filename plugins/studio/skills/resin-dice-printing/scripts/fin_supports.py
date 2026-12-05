"""Fin supports for resin dice (offline: numpy, trimesh, manifold3d, scipy).

Die stands on a vertex, lifted 5 mm over a 1 mm raft. One vertical fin per edge from the
bottom vertex plus the overhanging edges below the equator. Fin profile: body 0.7 mm,
neck 0.25 mm ~0.9 mm under the die, comb contact 0.18 mm (teeth 0.3 every 0.9) entering 0.08 mm.

usage: python fin_supports.py die.(npz|stl) out.stl [--png preview.png]
"""
import argparse, sys
import numpy as np, trimesh, manifold3d as m3d
from scipy.spatial import ConvexHull

LIFT, RAFT, MARGIN = 5.0, 1.0, 1.5
OFFSET, VCLEAR = 0.4, 2.5  # fins stop 2.5 mm short of every vertex: no L-joins, open cells
BODY_T, NECK_T, UPPER_T, TIP_T = 0.7, 0.25, 0.4, 0.18
NECK_TOP, NECK_H, CONTACT_H, DIP = 0.9, 0.4, 0.35, 0.08
TOOTH_W, TOOTH_P = 0.3, 0.9


def load(p):
    if p.lower().endswith('.npz'):
        d = np.load(p); return d['V'].astype(np.float64), d['F'].astype(np.int64)
    m = trimesh.load(p, force='mesh'); return np.asarray(m.vertices, float), np.asarray(m.faces)


def rot_to(a, b):
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v, c = np.cross(a, b), a @ b
    if np.linalg.norm(v) < 1e-9:
        return np.eye(3) if c > 0 else np.diag([1, -1, -1.])
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def corners(P, c, thr=0.93):
    r = np.linalg.norm(P - c, axis=1); R = r.max(); out = []
    for i in np.argsort(-r):
        if r[i] < thr * R: break
        if all(np.linalg.norm(P[i] - P[j]) > 0.4 * R for j in out): out.append(i)
    return P[out]


def fin_local(s0, s1, L, z0):
    """Fin solid in local frame: X along fin (0..L), Y thickness, Z height. s(u)=surface z."""
    s = lambda u: s0 + (s1 - s0) * u / L
    def slab(top_off, bot_off, t, ua=0., ub=L, bottom=None):
        b0 = bottom if bottom is not None else s(ua) - bot_off
        b1 = bottom if bottom is not None else s(ub) - bot_off
        poly = [(ua, b0), (ub, b1), (ub, s(ub) - top_off), (ua, s(ua) - top_off)]
        cs = m3d.CrossSection([poly])
        return cs.extrude(t).rotate((90, 0, 0)).translate((0, t / 2, 0))
    nb = NECK_TOP + NECK_H
    parts = [slab(nb - 0.05, 0, BODY_T, bottom=z0),
             slab(NECK_TOP, nb, NECK_T),
             slab(CONTACT_H - 0.03, NECK_TOP + 0.02, UPPER_T)]
    n = max(1, int((L - TOOTH_W) // TOOTH_P) + 1)
    start = (L - (n - 1) * TOOTH_P - TOOTH_W) / 2
    for k in range(n):
        ua = start + k * TOOTH_P
        parts.append(slab(-DIP, CONTACT_H, TIP_T, ua, ua + TOOTH_W))
    return m3d.Manifold.batch_boolean(parts, m3d.OpType.Add)


def collapse_short(P, T, tol=1e-3):
    """Collapse edges shorter than tol (needle slivers, mostly from the union); keep result only if still closed."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    e = np.r_[T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]
    e = e[np.linalg.norm(P[e[:, 0]] - P[e[:, 1]], axis=1) < tol]
    raw = trimesh.Trimesh(P, T, process=False)
    if not len(e): return raw
    _, lab = connected_components(coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(len(P),) * 2), directed=False)
    NP = np.zeros((lab.max() + 1, 3)); np.add.at(NP, lab, P); NP /= np.bincount(lab)[:, None]
    G = lab[T]; G = G[(G[:, 0] != G[:, 1]) & (G[:, 1] != G[:, 2]) & (G[:, 0] != G[:, 2])]
    tm = trimesh.Trimesh(NP, G, process=False)
    tm.remove_unreferenced_vertices()
    return tm if tm.is_watertight and tm.is_winding_consistent else raw


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('input'); ap.add_argument('output'); ap.add_argument('--png')
    ap.add_argument('--corner', type=float, default=0.93, help='corner radius threshold (d10/d%%: 0.85)')
    a = ap.parse_args()
    V, F = load(a.input)
    hull = ConvexHull(V); HP = V[hull.vertices]; c = HP.mean(0)
    C = corners(HP, c, a.corner)
    bot = C[np.argmin(C[:, 2])]
    Rm = rot_to(bot - c, np.array([0, 0, -1.]))
    V = (V - c) @ Rm.T; C = (C - c) @ Rm.T; HP = (HP - c) @ Rm.T
    dz = RAFT + LIFT - V[:, 2].min(); V[:, 2] += dz; C[:, 2] += dz; HP[:, 2] += dz
    h2 = ConvexHull(HP); eq = h2.equations  # n.x + d <= 0 inside
    low = eq[eq[:, 2] < -1e-6]
    def surf(xy):  # lower hull surface z at xy
        return np.max(-(low[:, None, 0] * xy[:, 0] + low[:, None, 1] * xy[:, 1] + low[:, None, 3]) / low[:, None, 2], axis=0)
    D = np.linalg.norm(C[:, None] - C[None], axis=2); np.fill_diagonal(D, np.inf)
    E = [(i, j) for i in range(len(C)) for j in range(i + 1, len(C)) if D[i, j] < 1.15 * D.min()]
    if a.corner < 0.93:  # non-uniform edges (d10 kites): real edges = hull edges between non-coplanar facets
        ch = ConvexHull(C); adj = {}
        for k, sx in enumerate(ch.simplices):
            for e in ((sx[0], sx[1]), (sx[1], sx[2]), (sx[0], sx[2])):
                adj.setdefault(tuple(sorted(e)), []).append(ch.equations[k, :3])
        E = [e for e, nn in adj.items() if len(nn) == 2 and nn[0] @ nn[1] < np.cos(np.radians(5))]
    ib = int(np.argmin(C[:, 2])); zc = C[:, 2].mean()
    E = [e for e in E if ib in e or (C[e[0], 2] < zc - 0.1 and C[e[1], 2] < zc - 0.1)]
    fins, foot, meas = [], [], None
    for i, j in E:
        if j == ib: i, j = j, i  # radial fins run outward from the bottom vertex
        elif i != ib and np.cross(C[i] - C[ib], C[j] - C[ib])[2] < 0: i, j = j, i  # ring: CCW
        p, q = C[i], C[j]
        dh = (q - p)[:2]; Lh = np.linalg.norm(dh)
        if Lh < 1e-3: continue
        eu = np.r_[dh / Lh, 0]; en = np.cross(eu, [0, 0, 1.])
        if i == ib:
            o = p + OFFSET * en  # same rotational side for every radial fin -> symmetric layout
        else:  # ring fin: the side whose surface is lower (the downward face)
            cand = []
            for sg in (1, -1):
                o = p + sg * OFFSET * en
                uu = np.linspace(0, Lh, 9); xy = o[:2] + uu[:, None] * eu[:2]
                cand.append((surf(xy).mean(), o))
            o = min(cand, key=lambda t: t[0])[1]
        f = Lh / np.linalg.norm(q - p)  # horizontal per 3D length
        u0, u1 = VCLEAR * f, Lh - VCLEAR * f
        xy = o[:2] + np.array([u0, u1])[:, None] * eu[:2]
        s0, s1 = surf(xy)
        loc = fin_local(s0, s1, u1 - u0, RAFT - 0.1)
        if meas is None:
            L = u1 - u0; n = max(1, int((L - TOOTH_W) // TOOTH_P) + 1)
            um = (L - (n - 1) * TOOTH_P) / 2; sm = s0 + (s1 - s0) * um / L
            cut = loc ^ m3d.Manifold.cube((0.05, 4, 40)).translate((um - 0.025, -2, 0))
            th = lambda z: (lambda b: b[3] - b[1])(cut.slice(z).bounds())
            meas = (th(sm - NECK_TOP - NECK_H / 2), th(sm - 0.1))
        M = np.c_[eu, en, [0, 0, 1.], np.r_[o[:2] + u0 * eu[:2], 0]]
        fins.append(loc.transform(M[:3]))
        foot += [o[:2] + u0 * eu[:2], o[:2] + u1 * eu[:2]]
    foot = np.array(foot)
    fh = ConvexHull(foot); poly = foot[fh.vertices]
    raft = m3d.CrossSection([poly.tolist()]).offset(MARGIN, m3d.JoinType.Round).extrude(RAFT)
    sup = m3d.Manifold.batch_boolean(fins + [raft], m3d.OpType.Add)
    die = m3d.Manifold(m3d.Mesh(vert_properties=V.astype(np.float32), tri_verts=F.astype(np.uint32)))
    if die.status() != m3d.Error.NoError: sys.exit(f'die not manifold: {die.status()}')
    out = die + sup
    mo = out.to_mesh(); tm = collapse_short(mo.vert_properties[:, :3].astype(float), mo.tri_verts.astype(np.int64))
    tm.export(a.output)
    # contact check on the real (engraved) surface: one overlap island per tooth expected
    teeth = sum(max(1, int((np.linalg.norm((C[j] - C[i])[:2]) * (1 - 2 * VCLEAR / np.linalg.norm(C[j] - C[i]))
                             - TOOTH_W) // TOOTH_P) + 1) for i, j in E)
    touch = len((sup ^ die).decompose())
    # hygiene
    ec = np.unique(np.sort(tm.edges, axis=1), axis=0, return_counts=True)[1]
    tri = tm.triangles; el = np.linalg.norm(tri - np.roll(tri, 1, 1), axis=2).max(1)
    hgt = 2 * tm.area_faces / np.maximum(el, 1e-12)
    bodies = len(trimesh.graph.connected_components(tm.face_adjacency, nodes=np.arange(len(tm.faces))))
    isl = len(sup.slice(RAFT + LIFT - 0.5).decompose())
    print(f'fins {len(fins)} | islands at mid-height {isl} | teeth {teeth} touching {touch} | watertight {tm.is_watertight} '
          f'| bodies {bodies} | non-manifold edges {(ec != 2).sum()} | degenerate(h<0.001) {(hgt < 1e-3).sum()} '
          f'| vol die {die.volume():.1f} / total {out.volume():.1f} mm3 '
          f'| neck {meas[0]:.3f} mm | contact {meas[1]:.3f} mm | tris {len(tm.faces)}')
    if a.png: preview(V, F, sup, E, C, a.png)


def cluster(V, F, cell):
    """Preview-only decimation by vertex clustering (the printed die is never touched)."""
    k = np.floor(V / cell).astype(np.int64)
    _, inv = np.unique(k, axis=0, return_inverse=True); inv = inv.ravel()
    NV = np.zeros((inv.max() + 1, 3)); np.add.at(NV, inv, V); NV /= np.bincount(inv)[:, None]
    G = inv[F]; G = G[(G[:, 0] != G[:, 1]) & (G[:, 1] != G[:, 2]) & (G[:, 0] != G[:, 2])]
    return NV[G]


def shade(T, base):
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    lam = 0.35 + 0.65 * np.clip(n @ (np.array([0.4, -0.5, 0.75]) / 1.07), 0, 1)
    return np.clip(np.array(base)[None] * lam[:, None], 0, 1)


def preview(V, F, sup, E, C, path):
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    sm = sup.to_mesh(); SV, SF = sm.vert_properties[:, :3], sm.tri_verts; ST = SV[SF]
    DIE, FIN = (0.80, 0.82, 0.90), (0.95, 0.50, 0.15)
    fig = plt.figure(figsize=(15, 5.5))
    # 1) side view, die opaque and shaded
    ax = fig.add_subplot(1, 3, 1, projection='3d')
    dT = cluster(V, F, 0.25)
    lo, hi = SV.min(0), np.maximum(V.max(0), SV.max(0)); m = (hi - lo).max() / 2; cc = (hi + lo) / 2
    ax.set_xlim(cc[0] - m, cc[0] + m); ax.set_ylim(cc[1] - m, cc[1] + m); ax.set_zlim(cc[2] - m, cc[2] + m)
    ax.add_collection3d(Poly3DCollection(np.r_[dT, ST], facecolors=np.r_[shade(dT, DIE), shade(ST, FIN)], edgecolor='none'))
    ax.view_init(8, 30); ax.set_title('side view'); ax.set_axis_off()
    # 2) from below: where fins touch vs edges and engraved numbers (full-res faces near the contacts)
    ax = fig.add_subplot(1, 3, 2)
    zc = C[:, 2].mean(); Ft = F[V[F].mean(1)[:, 2] < zc]
    T = V[Ft]; n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    down = n[:, 2] < 0; cen = T[down].mean(1)
    ax.scatter(cen[:, 0], cen[:, 1], s=0.05, c=-n[down, 2], cmap='Greys_r', vmin=0, vmax=1, rasterized=True)
    top = ST.mean(1)
    ax.scatter(top[:, 0], top[:, 1], s=0.3, c='#e8641b', rasterized=True)
    for i, j in E: ax.plot(*C[[i, j], :2].T, c='#1f5fbf', lw=0.6)
    ax.set_aspect('equal'); ax.set_title('from below: fins (orange), die edges (blue)'); ax.set_xticks([]); ax.set_yticks([])
    # 3) cross-section through a tooth: neck, comb and dip into the real surface
    ax = fig.add_subplot(1, 3, 3)
    i, j = E[0]; p, q = C[i], C[j]
    Lh = np.linalg.norm((q - p)[:2]); eu = np.r_[(q - p)[:2] / Lh, 0]
    u0 = VCLEAR * Lh / np.linalg.norm(q - p); L = Lh - 2 * u0; nt = max(1, int((L - TOOTH_W) // TOOTH_P) + 1)
    ut = u0 + (L - (nt - 1) * TOOTH_P - TOOTH_W) / 2 + (nt // 2) * TOOTH_P + TOOTH_W / 2  # centre of a middle tooth
    mid = p + ut / Lh * (q - p)
    near = np.all(np.abs(V[F].mean(1) - mid) < 3, axis=1)
    from matplotlib.collections import LineCollection
    en = np.cross([0, 0, 1.], eu)
    for T, col in ((V[F[near]], '#2b4fa8'), (ST, '#e8641b')):
        d = (T - mid) @ eu; T, d = T[(d.min(1) < 0) & (d.max(1) > 0)], d[(d.min(1) < 0) & (d.max(1) > 0)]
        segs = []
        for t, dd in zip(T, d):
            pts = [t[k] + (t[(k + 1) % 3] - t[k]) * dd[k] / (dd[k] - dd[(k + 1) % 3])
                   for k in range(3) if (dd[k] < 0) != (dd[(k + 1) % 3] < 0)]
            if len(pts) == 2: segs.append([((x - mid) @ en, x[2]) for x in pts])
        ax.add_collection(LineCollection(segs, colors=col, linewidths=0.9))
    ax.set_xlim(-2.5, 2.5); ax.set_ylim(mid[2] - 3.5, mid[2] + 1.0); ax.set_aspect('equal'); ax.grid(lw=0.3)
    ax.set_title('section through a tooth (die blue, fin orange, mm)')
    plt.tight_layout(); plt.savefig(path, dpi=110)


if __name__ == '__main__':
    main()
