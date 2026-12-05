"""Fin supports for resin dice (offline: numpy, trimesh, manifold3d, scipy).

Die stands on a vertex, lifted 5 mm over the raft. A hub (shaft + cone + 0.8 mm tip) holds the bottom vertex,
so the first layer of the die is never printed in the air. One vertical fin per edge from the bottom vertex plus
the overhanging edges below the equator; fins: thick body, neck under the die (break line), toothed comb that
enters the die a little. Preset "forte" (default) adds triangular ribs and a chamfered 1.5 mm raft.

usage: python fin_supports.py die.(npz|stl) out.stl [--png preview.png] [--corner 0.85] [--forza forte|normale]
"""
import argparse, sys
import numpy as np, trimesh, manifold3d as m3d
from scipy.spatial import ConvexHull

LIFT, OFFSET = 5.0, 0.4  # die 5 mm over the raft; fins 0.4 mm beside the edge
NECK_TOP, NECK_H, CONTACT_H = 0.9, 0.4, 0.35
PRESETS = {
    'normale': dict(BODY_T=0.7, NECK_T=0.25, UPPER_T=0.4, TIP_T=0.18, TOOTH_W=0.3, TOOTH_P=0.9, DIP=0.08,
                    VCLEAR=2.5, VCLEAR_BOT=2.5, RAFT=1.0, MARGIN=1.5,
                    HUB_D=2.0, HUB_TIP_D=0.6, DIP_V=0.10, RIBS=False),
    'forte': dict(BODY_T=1.0, NECK_T=0.40, UPPER_T=0.55, TIP_T=0.30, TOOTH_W=0.6, TOOTH_P=1.0, DIP=0.15,
                  VCLEAR=2.0, VCLEAR_BOT=1.2, RAFT=1.5, MARGIN=2.0,
                  HUB_D=3.0, HUB_TIP_D=0.8, DIP_V=0.15, RIBS=True),
}
RIB_T = 0.8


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


def ccw(poly):
    poly = np.asarray(poly, float)
    a = 0.5 * np.sum(poly[:, 0] * np.roll(poly[:, 1], -1) - np.roll(poly[:, 0], -1) * poly[:, 1])
    return (poly if a > 0 else poly[::-1]).tolist()


def ntooth(P, L):
    return max(1, int((L - P['TOOTH_W']) // P['TOOTH_P']) + 1)


def fin_local(P, s0, s1, L, z0, d0=0., d1=0., sf=None):
    """Fin solid in local frame: X along fin (0..L), Y thickness, Z height. s(u)=surface z on the fin centre line,
    d(u)=how much lower the surface is under the edge-side face of the upper slab (steep faces, d4): neck and upper
    slab follow s-d so they never touch the die. sf(u, y) = die surface z at a local point: the top of every tooth
    follows the face (tilted across the fin) and enters it by exactly DIP. Returns (solid, teeth)."""
    s = lambda u: s0 + (s1 - s0) * u / L
    sd = lambda u: s(u) - (d0 + (d1 - d0) * u / L)
    def slab(top, bot, t, ua=0., ub=L):
        poly = [(ua, bot(ua)), (ub, bot(ub)), (ub, top(ub)), (ua, top(ua))]
        cs = m3d.CrossSection([poly])
        return cs.extrude(t).rotate((90, 0, 0)).translate((0, t / 2, 0))
    nb = NECK_TOP + NECK_H
    parts = [slab(lambda u: sd(u) - nb + 0.05, lambda u: z0, P['BODY_T']),
             slab(lambda u: sd(u) - NECK_TOP, lambda u: sd(u) - nb, P['NECK_T']),
             slab(lambda u: sd(u) - CONTACT_H + 0.03, lambda u: sd(u) - NECK_TOP - 0.02, P['UPPER_T'])]
    n = ntooth(P, L)
    start = (L - (n - 1) * P['TOOTH_P'] - P['TOOTH_W']) / 2
    for k in range(n):
        ua = start + k * P['TOOTH_P']
        if sf is None:
            parts.append(slab(lambda u: s(u) + P['DIP'], lambda u: sd(u) - CONTACT_H, P['TIP_T'], ua, ua + P['TOOTH_W']))
            continue
        pts = [(u, y, z) for u in (ua, ua + P['TOOTH_W']) for y in (-P['TIP_T'] / 2, P['TIP_T'] / 2)
               for z in (sd(u) - CONTACT_H, sf(u, y) + P['DIP'])]
        parts.append(m3d.Manifold.hull_points(pts))
    return m3d.Manifold.batch_boolean(parts, m3d.OpType.Add), n


def rib_local(ug, y0, y1, zb, ztop):
    """Triangular rib across the fin at X=ug: base y0..y1 at zb, apex at (y=0, ztop); RIB_T thick along X."""
    cs = m3d.CrossSection([ccw([(y0, zb), (y1, zb), (0.0, ztop)])])
    ext = cs.extrude(RIB_T)  # (y, z, x)
    return ext.transform(np.array([[0, 0, 1, ug - RIB_T / 2], [1, 0, 0, 0], [0, 1, 0, 0.]]))


def holes(cs, amin=0.05):
    """Closed cells in a slice: inner contours (negative area) larger than amin mm2."""
    n = 0
    for p in cs.to_polygons():
        p = np.asarray(p)
        if len(p) > 2 and 0.5 * np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1]) < -amin: n += 1
    return n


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
    _, inv, cnt = np.unique(np.sort(G, axis=1), axis=0, return_inverse=True, return_counts=True)
    G = G[cnt[inv.ravel()] == 1]  # a collapse can fold two faces onto each other: drop such pairs (they cancel)
    tm = trimesh.Trimesh(NP, G, process=False)
    tm.remove_unreferenced_vertices()
    return tm if tm.is_watertight and tm.is_winding_consistent else raw


def heights(P, T):
    tri = P[T]; L = np.linalg.norm(tri - np.roll(tri, -1, 1), axis=2)  # L[:,k] = edge k -> k+1
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    return 2 * area / np.maximum(L.max(1), 1e-12), L


def flip_caps(tm, tol=1e-3, passes=5):
    """Flip the longest edge of 'cap' triangles (flat, third vertex on the long edge). Keep only if still closed,
    consistently wound and the volume moved < 0.01 mm3."""
    P = np.asarray(tm.vertices, float); T = np.asarray(tm.faces, np.int64).copy(); v0 = tm.volume
    for _ in range(passes):
        h, L = heights(P, T); bad = np.where(h < tol)[0]
        if not len(bad): break
        emap = {}
        for f, (a, b, c) in enumerate(T):
            emap[(a, b)] = f; emap[(b, c)] = f; emap[(c, a)] = f
        used = set(); nflip = 0
        for f in bad:
            if f in used: continue
            k = int(np.argmax(L[f])); a, b, c = T[f, k], T[f, (k + 1) % 3], T[f, (k + 2) % 3]
            g = emap.get((b, a))
            if g is None or g in used: continue
            d = [x for x in T[g] if x != a and x != b]
            if len(d) != 1: continue
            d = d[0]
            if (c, d) in emap or (d, c) in emap or c == d: continue
            ng = np.cross(P[a] - P[b], P[d] - P[b])  # normal of the neighbour (b, a, d)
            nt = [np.cross(P[y] - P[x], P[z] - P[x]) for x, y, z in ((c, a, d), (c, d, b))]
            ht, _ = heights(P, np.array([[c, a, d], [c, d, b]]))
            if ht.min() <= max(tol, h[f]) or min(n @ ng for n in nt) <= 0: continue  # flip must not make worse/folded faces
            T[f] = (c, a, d); T[g] = (c, d, b)
            for e in ((a, b), (b, c), (c, a)): emap.pop(e, None)
            for e in ((b, a), (a, d), (d, b)): emap.pop(e, None)
            emap[(c, a)] = f; emap[(a, d)] = f; emap[(d, c)] = f
            emap[(c, d)] = g; emap[(d, b)] = g; emap[(b, c)] = g
            used.update((f, g)); nflip += 1
        if not nflip: break
    new = trimesh.Trimesh(P, T, process=False)
    ok = new.is_watertight and new.is_winding_consistent and abs(new.volume - v0) < 0.01
    return new if ok else tm


def collapse_caps(tm, tol=1e-3, passes=15):
    """Remove 'cap' triangles (third vertex c lying on the long edge) by collapsing c into the nearer end of that edge,
    as mesh-hygiene does in Blender. Guarded: link condition, no folded or new flat faces; kept only if the mesh stays
    closed, consistently wound and the volume moves < 0.01 mm3."""
    P = np.asarray(tm.vertices, float).copy(); T = np.asarray(tm.faces, np.int64).copy(); v0 = tm.volume
    alive = np.ones(len(T), bool)
    for _ in range(passes):
        h, L = heights(P, T); bad = np.where(alive & (h < tol))[0]
        if not len(bad): break
        o = np.argsort(T.ravel(), kind='stable'); fv = o // 3; cnt = np.bincount(T.ravel(), minlength=len(P))
        st = np.r_[0, np.cumsum(cnt)]
        vf = lambda v: [f for f in fv[st[v]:st[v + 1]] if alive[f]]
        lock = np.zeros(len(P), bool); n = 0
        for f in bad:
            if not alive[f]: continue
            k = int(np.argmax(L[f])); a, b, c = T[f, k], T[f, (k + 1) % 3], T[f, (k + 2) % 3]
            x = a if np.linalg.norm(P[c] - P[a]) < np.linalg.norm(P[c] - P[b]) else b
            if lock[c] or lock[x]: continue
            Fc, Fx = vf(c), vf(x)
            Nc = set(T[Fc].ravel()) - {c}; Nx = set(T[Fx].ravel()) - {x}
            shared = [g for g in Fc if x in T[g]]
            if len(shared) != 2 or len(Nc & Nx) != 2: continue  # link condition
            ok = True; newT = {}
            for g in Fc:
                if g in shared: continue
                t = T[g].copy(); n0 = np.cross(P[t[1]] - P[t[0]], P[t[2]] - P[t[0]])
                t[t == c] = x; n1 = np.cross(P[t[1]] - P[t[0]], P[t[2]] - P[t[0]])
                hn, _ = heights(P, t[None])
                if n0 @ n1 <= 0 or hn[0] < tol: ok = False; break
                newT[g] = t
            if not ok: continue
            for g, t in newT.items(): T[g] = t
            alive[shared] = False
            lock[list(Nc | {c, x})] = True; n += 1
        if not n: break
    T = T[alive]
    new = trimesh.Trimesh(P, T, process=False); new.remove_unreferenced_vertices()
    ok = new.is_watertight and new.is_winding_consistent and abs(new.volume - v0) < 0.01
    return new if ok else tm


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('input'); ap.add_argument('output'); ap.add_argument('--png')
    ap.add_argument('--corner', type=float, default=0.93, help='corner radius threshold (d10/d%%: 0.85)')
    ap.add_argument('--forza', choices=list(PRESETS), default='forte', help='support preset (default forte)')
    a = ap.parse_args()
    P = PRESETS[a.forza]; RAFT, MARGIN = P['RAFT'], P['MARGIN']
    V, F = load(a.input)
    hin, _ = heights(V, F); deg_in = int((hin < 1e-3).sum())
    hull = ConvexHull(V); HP = V[hull.vertices]; c = HP.mean(0)
    C = corners(HP, c, a.corner)
    Rc = np.linalg.norm(C - c, axis=1).max()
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
    E = [e for e in E if ib in e or (C[e[0], 2] < zc - 0.08 * Rc and C[e[1], 2] < zc - 0.08 * Rc)]

    # hub under the bottom vertex of the real mesh
    iv = int(np.argmin(V[:, 2])); ax_xy = V[iv, :2]; zv = V[iv, 2]
    rs, rt = P['HUB_D'] / 2, P['HUB_TIP_D'] / 2
    z0 = RAFT - 0.1
    shaft = m3d.Manifold.cylinder(zv - 2.0 + 0.01 - z0, rs, rs, 48).translate((ax_xy[0], ax_xy[1], z0))
    cone = m3d.Manifold.cylinder(1.6, rs, rt, 48).translate((ax_xy[0], ax_xy[1], zv - 2.0))
    tip = m3d.Manifold.cylinder(0.45 + P['DIP_V'], rt, rt, 32).translate((ax_xy[0], ax_xy[1], zv - 0.45))
    hub_body = shaft + cone

    die = m3d.Manifold(m3d.Mesh(vert_properties=V.astype(np.float32), tri_verts=F.astype(np.uint32)))
    if die.status() != m3d.Error.NoError: sys.exit(f'die not manifold: {die.status()}')

    fins, foot, meas, teeth, sect, frames = [], [], None, 0, None, []
    for i, j in E:
        if j == ib: i, j = j, i  # radial fins run outward from the bottom vertex
        elif i != ib and np.cross(C[i] - C[ib], C[j] - C[ib])[2] < 0: i, j = j, i  # ring: CCW
        p, q = C[i], C[j]
        dh = (q - p)[:2]; Lh = np.linalg.norm(dh)
        if Lh < 1e-3: continue
        eu = np.r_[dh / Lh, 0]; en = np.cross(eu, [0, 0, 1.])
        radial = i == ib
        if radial:
            o = p + OFFSET * en  # same rotational side for every radial fin -> symmetric layout
        else:  # ring fin: the side whose surface is lower (the downward face)
            cand = []
            for sg in (1, -1):
                o = p + sg * OFFSET * en
                uu = np.linspace(0, Lh, 9); xy = o[:2] + uu[:, None] * eu[:2]
                cand.append((surf(xy).mean(), o))
            o = min(cand, key=lambda t: t[0])[1]
        f = Lh / np.linalg.norm(q - p)  # horizontal per 3D length
        u0 = (P['VCLEAR_BOT'] if radial else P['VCLEAR']) * f
        u1 = Lh - P['VCLEAR'] * f
        if u1 - u0 < P['TOOTH_W'] + 0.5: continue
        xy = o[:2] + np.array([u0, u1])[:, None] * eu[:2]
        s0, s1 = surf(xy)
        hw = P['UPPER_T'] / 2  # lowest surface under either face of the upper slab
        dd = np.maximum(0, np.r_[s0, s1] - np.minimum(surf(xy + hw * en[:2]), surf(xy - hw * en[:2])))
        L = u1 - u0
        org = o[:2] + u0 * eu[:2]
        sf = lambda u, y: float(surf((org + u * eu[:2] + y * en[:2])[None])[0])
        loc, n = fin_local(P, s0, s1, L, z0, *dd, sf=sf); teeth += n
        um = (L - (n - 1) * P['TOOTH_P']) / 2  # centre of the first tooth
        if meas is None:
            sm = s0 + (s1 - s0) * um / L; smd = sm - (dd[0] + (dd[1] - dd[0]) * um / L)
            cut = loc ^ m3d.Manifold.cube((0.05, 4, 40)).translate((um - 0.025, -2, 0))
            th = lambda z: (lambda b: b[3] - b[1])(cut.slice(z).bounds())
            meas = (th(smd - NECK_TOP - NECK_H / 2), th(sm - 0.1))
            ut = u0 + um + (n // 2) * P['TOOTH_P']  # a middle tooth, measured from the fin origin
            sect = (np.r_[o[:2] + ut * eu[:2], surf((o[:2] + ut * eu[:2])[None])[0]], eu)
        M = np.c_[eu, en, [0, 0, 1.], np.r_[o[:2] + u0 * eu[:2], 0]]
        fins.append(loc.transform(M[:3]))
        foot += [o[:2] + u0 * eu[:2], o[:2] + u1 * eu[:2]]
        frames.append((M, L, s0, s1, radial, np.sign((ax_xy - o[:2]) @ en[:2])))

    fins_u = m3d.Manifold.batch_boolean(fins + [hub_body, tip], m3d.OpType.Add)
    ribs, zs = [], RAFT + 2.0
    if P['RIBS']:
        # closed cells are tested at the rib base (widest), mid-way and at zs, on fins + hub + accepted ribs
        hz = [RAFT + 0.05, RAFT + 0.5, RAFT + 1.0, zs]
        acc = [fins_u.slice(z) for z in hz]
        def try_rib(rw):
            nonlocal acc
            if (rw ^ die).volume() > 0: return False
            new = [c + rw.slice(z) for c, z in zip(acc, hz)]
            if any(holes(c) for c in new): return False
            acc = new; return True
        for M, L, s0, s1, radial, side in frames:
            s = lambda u: s0 + (s1 - s0) * u / L
            spots = ([L - 1.0] + ([L / 2] if L >= 8 else [])) if radial else [L / 2]
            for ug in spots:
                ztop = s(ug) - (NECK_TOP + NECK_H) - 0.3
                w = float(np.clip(0.3 * (ztop - RAFT), 1.5, 4.0))
                if ztop - z0 < 1.0: continue
                # symmetric (radial) shrinking 3 times, then one-sided (outward first), else drop
                if radial: shapes = [(-w * k, w * k) for k in (1, .7, .49, .343)]
                else: shapes = []
                out_side = [(-1, 0) if side > 0 else (0, 1), (0, 1) if side > 0 else (-1, 0)]
                for sg in out_side:
                    shapes += [(sg[0] * w * k, sg[1] * w * k) for k in (1, .7, .49, .343)]
                    if not radial: break  # ring fins: outward only
                for y0, y1 in shapes:
                    rw = rib_local(ug, y0, y1, z0, ztop).transform(M[:3])
                    if try_rib(rw):
                        ribs.append(rw)
                        foot += [(M[:3, :3] @ np.r_[ug, yy, 0] + M[:3, 3])[:2] for yy in (y0, y1)]
                        break
    foot = np.array(foot + [ax_xy])
    fh = ConvexHull(foot); poly = foot[fh.vertices].tolist()
    base = m3d.CrossSection([poly])
    if a.forza == 'forte':  # 0.6 mm plate + 45 deg flared lip (spatula gets under it), total 1.5 mm
        raft = base.offset(MARGIN, m3d.JoinType.Round).extrude(0.6)
        lo = base.offset(2.0, m3d.JoinType.Round).extrude(0.01).translate((0, 0, 0.6))
        hi = base.offset(2.9, m3d.JoinType.Round).extrude(0.01).translate((0, 0, 1.49))
        raft = raft + m3d.Manifold.batch_hull([lo, hi])
    else:
        raft = base.offset(MARGIN, m3d.JoinType.Round).extrude(RAFT)
    sup = m3d.Manifold.batch_boolean([fins_u] + ribs + [raft], m3d.OpType.Add)
    out = die + sup
    mo = out.to_mesh(); tm = collapse_short(mo.vert_properties[:, :3].astype(float), mo.tri_verts.astype(np.int64))
    tm = flip_caps(collapse_caps(tm))
    tm.export(a.output)

    # ---- checks
    fin_all = m3d.Manifold.batch_boolean(fins, m3d.OpType.Add)
    X_f, X_t = fin_all ^ die, tip ^ die
    contact = X_f.volume() / P['DIP'] + X_t.volume() / P['DIP_V']
    first = (sup ^ die).bounding_box()[2] - zv
    first_fin = X_f.bounding_box()[2] - zv
    sup_vol = out.volume() - die.volume()
    touch = len((sup ^ die).decompose())
    rib_hit = sum((r ^ die).volume() for r in ribs) + (hub_body ^ die).volume()
    def air_islands(z_from, z_to, amin=0.0):
        n, prev = 0, out.slice(float(z_from - 0.05))
        for z in np.arange(z_from, z_to, 0.05):
            cur = out.slice(float(z))
            for comp in cur.decompose():
                if comp.area() > amin and (comp ^ prev).area() <= 0: n += 1
            prev = cur
        return n
    air = air_islands(zv + 0.025, zv + 2.5)
    num_isl = air_islands(zv + 2.525, V[:, 2].max(), 0.02)
    cells = max(holes(sup.slice(float(z))) for z in np.arange(RAFT + 0.05, zv, 0.25))  # every height up to the vertex
    rb = raft.bounding_box()
    ec = np.unique(np.sort(tm.edges, axis=1), axis=0, return_counts=True)[1]
    hgt, _ = heights(np.asarray(tm.vertices), np.asarray(tm.faces))
    bodies = len(trimesh.graph.connected_components(tm.face_adjacency, nodes=np.arange(len(tm.faces))))
    from scipy.spatial import cKDTree
    dup = len(cKDTree(np.asarray(tm.vertices)).query_pairs(1e-3))  # vertex pairs closer than 0.001 mm
    print(f'forza {a.forza} | fins {len(fins)} ribs {len(ribs)} | teeth {teeth} touching {touch} (>= teeth+1) '
          f'| contact_area {contact:.2f} mm2 | sup_vol {sup_vol:.1f} mm3 | first contact above vertex {first:.3f} (fins {first_fin:.3f}) mm '
          f'| tip touches {X_t.volume() > 0} | air-start islands near vertex {air} | number islands {num_isl} '
          f'| closed cells (max over heights) {cells} | sup bodies {len(sup.decompose())} | ribs/hub in die {rib_hit:.4f} mm3 '
          f'| raft bbox {rb[3]-rb[0]:.1f} x {rb[4]-rb[1]:.1f} mm')
    print(f'watertight {tm.is_watertight} | bodies {bodies} | non-manifold edges {(ec != 2).sum()} | dup verts {dup} '
          f'| degenerate(h<0.001) in {deg_in} -> out {(hgt < 1e-3).sum()} '
          f'| vol die {die.volume():.1f} / total {out.volume():.1f} mm3 '
          f'| neck {meas[0]:.3f} mm | contact {meas[1]:.3f} mm | tris {len(tm.faces)}')
    if a.png: preview(V, F, sup, E, C, sect, a.png, f'forza {a.forza} | contact_area {contact:.1f} mm2 | sup_vol {sup_vol:.0f} mm3 | fins {len(fins)} ribs {len(ribs)}')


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


def preview(V, F, sup, E, C, sect, path, title):
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    sm = sup.to_mesh(); SV, SF = sm.vert_properties[:, :3], sm.tri_verts; ST = SV[SF]
    DIE, FIN = (0.80, 0.82, 0.90), (0.95, 0.50, 0.15)
    fig = plt.figure(figsize=(15, 5.8)); fig.suptitle(title)
    # 1) side view, die opaque and shaded
    ax = fig.add_subplot(1, 3, 1, projection='3d')
    dT = cluster(V, F, 0.25)
    lo, hi = SV.min(0), np.maximum(V.max(0), SV.max(0)); m = (hi - lo).max() / 2; cc = (hi + lo) / 2
    ax.set_xlim(cc[0] - m, cc[0] + m); ax.set_ylim(cc[1] - m, cc[1] + m); ax.set_zlim(cc[2] - m, cc[2] + m)
    ax.add_collection3d(Poly3DCollection(np.r_[dT, ST], facecolors=np.r_[shade(dT, DIE), shade(ST, FIN)], edgecolor='none'))
    ax.view_init(8, 30); ax.set_title('side view'); ax.set_axis_off()
    # 2) from below: supports (hub, fins, ribs) vs edges and engraved numbers
    ax = fig.add_subplot(1, 3, 2)
    zc = C[:, 2].mean(); Ft = F[V[F].mean(1)[:, 2] < zc]
    T = V[Ft]; n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    down = n[:, 2] < 0; cen = T[down].mean(1)
    ax.scatter(cen[:, 0], cen[:, 1], s=0.05, c=-n[down, 2], cmap='Greys_r', vmin=0, vmax=1, rasterized=True)
    above = ST.mean(1); above = above[above[:, 2] > 1.6]  # hide the raft
    ax.scatter(above[:, 0], above[:, 1], s=0.3, c='#e8641b', rasterized=True)
    for i, j in E: ax.plot(*C[[i, j], :2].T, c='#1f5fbf', lw=0.6)
    ax.set_aspect('equal'); ax.set_title('from below: hub, fins, ribs (orange), edges (blue)'); ax.set_xticks([]); ax.set_yticks([])
    # 3) cross-section through a tooth: neck, comb and dip into the real surface
    ax = fig.add_subplot(1, 3, 3)
    mid, eu = sect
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
