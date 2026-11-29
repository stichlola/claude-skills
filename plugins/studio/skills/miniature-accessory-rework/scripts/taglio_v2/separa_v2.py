"""Separazione e pulizia v2: dalla lama ai due pezzi puliti, numeri a zero sulla mesh cosi' come consegnata.

API
  lama_da_campo(campo, V=None, F=None) -> (V, F)   superficie aperta phi=0, senza schegge (aggancio dei nodi)
  separa(V, F, lama, d, gioco=0.06, out_dir=None) -> {'sopra': (V,F), 'sotto': (V,F), 'rep'}
  pulisci(V, F, tol=0.002, zona=None, ctx=None) -> (V, F, rep)   collassi + flip locali, ripetuti fino a zero difetti;
                                                  con zona lavora solo sul ritaglio attorno alla lama (resto identico)
  (interfaccia del banco: taglio_v2.taglia)

Definizioni dei difetti = misure.igiene (copia di bench.igiene, skill mesh-hygiene): doppi = vertici nella stessa cella di 0.001 mm,
degeneri = area < 1e-8 o altezza (2A / lato max) < 0.001, non-manifold dopo saldatura a 0.001.
pulisci garantisce distanza minima fra vertici >= tol (0.002 > 0.001*sqrt(3)), quindi doppi = 0 per costruzione,
e altezza minima >= hmin (0.01: niente aghi, prima 0.0012) con topologia manifold preservata (condizione di link nei collassi).
Con zona= (punti -> bool) pulisci scioglie anche le autointersezioni nella zona (facce sovrapposte lasciate dalla booleana).
"""
import numpy as np, os, sys, time, json, math
import manifold3d as m3, trimesh
from scipy.spatial import cKDTree

H = os.path.dirname(os.path.abspath(__file__))
if H not in sys.path: sys.path.insert(0, H)
from base_tba import rot_dz                              # noqa: E402

LAMELLA = 0.35          # volume/area sotto cui un frammento e' una lamella (mm)


# ------------------------------------------------------------------ utilita'
def Mf(V, F):
    m = m3.Mesh64(vert_properties=np.ascontiguousarray(V, np.float64), tri_verts=np.ascontiguousarray(F, np.uint32))
    M = m3.Manifold(m)                    # gia' chiusa: merge non cambierebbe nulla (salda solo i vertici dei bordi aperti)
    if M.status() == m3.Error.NoError: return M
    m.merge(); return m3.Manifold(m)


def a_np(M):
    mm = M.to_mesh64(); return np.array(mm.vert_properties, float)[:, :3].copy(), np.array(mm.tri_verts, np.int64)


def volume(V, F):
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    return float(np.einsum('ij,ij->i', a, np.cross(b, c)).sum() / 6.0)


def metriche(V, F):
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    L = np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)], 1)
    ar = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    return L, ar, 2 * ar / np.maximum(L.max(1), 1e-15)


def igiene(V, F):
    from misure import igiene as ig
    return ig(V, F)


# ------------------------------------------------------------------ lama dal campo
def lama_da_campo(campo, V=None, F=None, snap=0.12, amin=5.0, vicino=None):
    """campo: dict phi (griglia), lo (origine), h (passo), valid (maschera), R (opzionale, mondo = v @ R).
    Aggancio dei nodi: dove |phi| e' piu' piccolo di snap * |grad phi| * h il nodo viene spinto a +-snap*|grad|*h,
    cosi' ogni vertice del marching cubes sta ad almeno ~snap*h dai nodi: niente aghi ne' triangoli cap sulla lama.
    Se V, F (solido, stesso sistema del mondo) sono dati controlla che il bordo della lama sia fuori dal solido."""
    from skimage.measure import marching_cubes
    phi = np.asarray(campo['phi'], np.float64).copy(); h = float(np.atleast_1d(campo['h'])[0]); lo = np.asarray(campo['lo'], float)
    valid = np.asarray(campo['valid'], bool) if campo.get('valid') is not None else np.ones(phi.shape, bool)
    g = np.linalg.norm(np.stack(np.gradient(phi, h)), axis=0)
    eps = np.maximum(snap * g * h, 1e-6)
    m = np.abs(phi) < eps
    phi[m] = np.where(phi[m] >= 0, eps[m], -eps[m])
    vv, ff, _, _ = marching_cubes(phi.astype(np.float32), 0.0, mask=valid)
    me = trimesh.Trimesh(lo + vv * h, ff, process=True)
    Rm = np.asarray(campo['R'], float) if campo.get('R') is not None else np.eye(3)
    parts = me.split(only_watertight=False); sc_ = None
    if vicino is not None and V is not None:
        # come campo_v2: pezzi vicini alla cucitura (< 1 mm) o aperti con il bordo dentro il solido (chiudono la lama);
        # gli altri (superfici phi=0 lontane, fuori dal solido) si scartano
        import open3d as o3d
        T_ = lambda x: o3d.core.Tensor(np.ascontiguousarray(x, np.float32))
        sc_ = o3d.t.geometry.RaycastingScene(); sc_.add_triangles(T_(V), o3d.core.Tensor(np.asarray(F, np.uint32))); kv = cKDTree(vicino); keep = []
        for p in parts:
            pv = np.asarray(p.vertices) @ Rm
            if p.area > amin and kv.query(pv)[0].min() < 1.0: keep.append(p); continue
            bv = np.unique(p.edges[trimesh.grouping.group_rows(p.edges_sorted, require_count=1)])
            if len(bv) and (sc_.compute_signed_distance(T_(pv[bv])).numpy() < -0.05).any(): keep.append(p)
        lama_da_campo.scarti = len(parts) - len(keep); parts = keep
    else: parts = [p for p in parts if p.area > amin]
    me = trimesh.util.concatenate(parts); me.merge_vertices()
    Vl, Fl = np.asarray(me.vertices, float), np.asarray(me.faces, np.int64)
    Vl = Vl @ Rm
    rep = {'lama_facce': len(Fl), 'lama_h_min': float(metriche(Vl, Fl)[2].min()), 'lama_lato_min': float(metriche(Vl, Fl)[0].min())}
    if V is not None:
        import open3d as o3d
        T = lambda x: o3d.core.Tensor(np.ascontiguousarray(x, np.float32))
        s = o3d.t.geometry.RaycastingScene(); s.add_triangles(T(V), o3d.core.Tensor(np.asarray(F, np.uint32)))
        tl = trimesh.Trimesh(Vl, Fl, process=False)
        bv = np.unique(tl.edges[trimesh.grouping.group_rows(tl.edges_sorted, require_count=1)])
        sd = s.compute_signed_distance(T(Vl[bv])).numpy() if len(bv) else np.zeros(0)
        rep['bordo_vertici'] = int(len(bv)); rep['bordo_dentro'] = int((sd < 0).sum()); rep['bordo_dist_min'] = float(sd.min()) if len(sd) else None
        rep['bordo_<0.3'] = int((sd < 0.3).sum())
    lama_da_campo.rep = rep
    return Vl, Fl


# ------------------------------------------------------------------ separazione
def ispessisci(Vl, Fl, gioco):
    me = trimesh.Trimesh(Vl, Fl, process=False)
    n = me.vertex_normals; Vt, Vb = Vl + n * gioco / 2, Vl - n * gioco / 2; nv = len(Vl)
    ed = np.sort(me.edges, axis=1); eu, cnt = np.unique(ed, axis=0, return_counts=True)
    key = lambda e: e[:, 0] * nv + e[:, 1]
    bk = set(key(eu[cnt == 1]).tolist()); E = me.edges
    bd = E[np.isin(key(np.sort(E, axis=1)), list(bk))]          # spigoli di bordo orientati come la faccia
    Fx = np.vstack([Fl, Fl[:, ::-1] + nv, np.c_[bd[:, 1], bd[:, 0], bd[:, 0] + nv], np.c_[bd[:, 1], bd[:, 0] + nv, bd[:, 1] + nv]])
    return Mf(np.vstack([Vt, Vb]), Fx), len(bd)


def separa(V, F, lama, d, gioco=0.06, out_dir=None, pulire=True, verifica=False):
    """lama (V, F) superficie aperta nello stesso sistema di V; d = sfilo (sopra = verso +d). Lama ispessita simmetrica
    di `gioco` (vertex normals), modello - lama, decompose. Ritorna i pezzi gia' puliti (pulisci) e il rapporto."""
    t0 = time.time(); d = np.asarray(d, float) / np.linalg.norm(d)
    Vl, Fl = lama; L, nb = ispessisci(np.asarray(Vl, float), np.asarray(Fl, np.int64), gioco)
    mo = Mf(V, F); rep = {'lama_stato': str(L.status()), 'lama_volume': round(L.volume(), 2), 'lama_bordo': nb}
    cut = mo - L; ps = sorted(cut.decompose(), key=lambda p: -p.volume())
    rep['t_booleana'] = round(time.time() - t0, 2)
    if len(ps) < 2: raise RuntimeError('la lama non separa il modello: %s' % rep)
    m2 = [a_np(p) for p in ps[:2]]
    o = sorted(range(2), key=lambda i: -(m2[i][0] @ d).mean())          # sopra = baricentro dei vertici piu' avanti lungo d
    up, dn = ps[o[0]], ps[o[1]]; mesh = {'sopra': m2[o[0]], 'sotto': m2[o[1]]}
    # frammenti: pezzi veri (volume/area >= 0.35 mm) al lato giusto della lama, lamelle scartate e riportate in mm3
    lam, veri = [], []; t1 = time.time()
    if len(ps) > 2:
        lt = {}                                   # kd-tree, normali e lato del pezzo sopra: solo se c'e' un frammento vero

        def lato(P):
            if not lt:
                lt['kd'] = cKDTree(Vl); lt['nl'] = trimesh.Trimesh(Vl, Fl, process=False).vertex_normals
            i = lt['kd'].query(P)[1]; return np.sign(np.einsum('ij,ij->i', P - Vl[i], lt['nl'][i]))
        su = None
        for p in ps[2:]:
            v, a = p.volume(), p.surface_area()
            if a <= 0 or v / a < LAMELLA: lam.append(v); continue
            veri.append(round(v, 2))
            if su is None: su = np.median(lato(m2[o[0]][0][::50]))
            if np.median(lato(a_np(p)[0])) == su: up = up + p; mesh['sopra'] = None
            else: dn = dn + p; mesh['sotto'] = None
    rep['t_frammenti'] = round(time.time() - t1, 2)
    rep['lamelle_n'] = len(lam); rep['lamelle_mm3'] = round(float(sum(lam)), 4); rep['frammenti_veri_mm3'] = veri
    rep['volume_originale'] = round(mo.volume(), 3); rep['vol_sopra'] = round(up.volume(), 3); rep['vol_sotto'] = round(dn.volume(), 3)
    rep['volume_perso'] = round(mo.volume() - up.volume() - dn.volume(), 3)
    out = {}; zl = zona_lama(Vl)
    for nme, p in (('sopra', up), ('sotto', dn)):
        v, f = mesh[nme] if mesh[nme] is not None else a_np(p)
        if pulire:
            v, f, r = pulisci(v, f, zona=zl, ctx={'chiusa': True}); rep['pulisci_' + nme] = r      # uscita di Manifold: chiusa
        out[nme] = (v, f)
    rep['tempo'] = round(time.time() - t0, 2); out['rep'] = rep
    if verifica:                                   # autocontrollo con le definizioni del banco (non conta nel tempo)
        from misure import igiene as ig
        A, B = Mf(*out['sopra']), Mf(*out['sotto']); vr = {}
        for nme, M_ in (('sopra', A), ('sotto', B)):
            g = ig(*out[nme]); vr[nme] = {k: g[k] for k in ('non_manifold', 'degeneri', 'doppi', 'facce_collassate', 'isole')}
            vr[nme]['stato'] = str(M_.status()); vr[nme]['dvol_pulizia'] = rep.get('pulisci_' + nme, {}).get('dvol_mm3')
        vr['sovrapposizione_mm3'] = round((A ^ B).volume(), 4)
        vr['ok'] = all(vr[k][q] == 0 for k in ('sopra', 'sotto') for q in ('non_manifold', 'degeneri', 'doppi', 'facce_collassate')) and \
            all(vr[k]['isole'] == 1 and vr[k]['stato'] == 'Error.NoError' and abs(vr[k]['dvol_pulizia'] or 0) <= 0.05 for k in ('sopra', 'sotto')) and \
            vr['sovrapposizione_mm3'] == 0
        rep['verifica'] = vr
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        for nme in ('sopra', 'sotto'): np.savez(os.path.join(out_dir, nme + '.npz'), V=out[nme][0], F=out[nme][1])
        json.dump(rep, open(os.path.join(out_dir, 'rep_separa.json'), 'w'), indent=1, default=str)
    return out



# ------------------------------------------------------------------ pulizia
# aritmetica scalare sui singoli triangoli (float Python): np.cross / np.linalg.norm su 3 componenti costano ~20 volte di piu'
_dist = math.dist
_sqrt = math.sqrt


def _crs(a, b, c):
    """(b - a) x (c - a)"""
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    return (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)


def _dot(n, m):
    return n[0] * m[0] + n[1] * m[1] + n[2] * m[2]


def _nrm(n):
    return _sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2])


def _hp(a, b, c):
    """altezza minima del triangolo (2A / lato max)"""
    return _nrm(_crs(a, b, c)) / max(_dist(a, b), _dist(b, c), _dist(a, c), 1e-15)


def _h(P):
    a, b, c = P.tolist() if hasattr(P, 'tolist') else P
    return _hp(a, b, c)


class _Mesh:
    """mesh triangolare con adiacenza vertice->facce pigra (CSR + set solo per i vertici toccati).
    fz (bool per vertice, opzionale): vertici congelati (frontiera di un ritaglio): mai spostati ne' collassati, e nessuna
    operazione che usi il loro intorno (nel ritaglio e' incompleto). tocchi: vertici spostati o con facce cambiate.
    attive (indici di faccia, crescenti): ritaglio con gli indici della mesh intera (vertici e facce); vive solo queste facce,
    l'adiacenza conosce solo loro. Gli insiemi di indici sono quelli della mesh intera: stesso ordine delle operazioni."""

    def __init__(self, V, F, fz=None, attive=None):
        self.V = np.array(V, float); F = np.asarray(F, np.int64); n = len(F)
        self.F = np.zeros((n + 1024, 3), np.int64); self.F[:n] = F; self.nf = n
        self.vivo = np.zeros(len(self.F), bool)
        if attive is None:
            self.vivo[:n] = True; Fr = F.ravel(); o = np.argsort(Fr, kind='stable'); self._fo = o // 3
        else:
            attive = np.asarray(attive, np.int64); self.vivo[attive] = True; Fr = F[attive].ravel()
            o = np.argsort(Fr, kind='stable'); self._fo = attive[o // 3]
        self._ptr = np.r_[0, np.cumsum(np.bincount(Fr, minlength=len(self.V)))]
        self._vf = {}; self.vmorto = np.zeros(len(self.V), bool); self.motivi = {}
        self.fz = fz if fz is not None and fz.any() else None; self.tocchi = set(); self.mossi = set(); self.V0 = None
        self.tree = None; self.pr0 = None; self.met0 = None

    def q(self, v):
        return self.V[v].tolist()

    def libero(self, *vs):
        fz = self.fz
        return fz is None or not any(fz[v] for v in vs)

    def vf(self, v):
        s = self._vf.get(v)
        if s is None:
            s = set(self._fo[self._ptr[v]:self._ptr[v + 1]].tolist()); self._vf[v] = s
        return s

    def nbr(self, v):
        out = set(); F = self.F
        for f in self.vf(v): out.update(F[f].tolist())
        out.discard(v); return out

    def normale(self, tri, P=None):
        if P is None:
            V = self.V; return _crs(V[tri[0]].tolist(), V[tri[1]].tolist(), V[tri[2]].tolist())
        return _crs(P[0], P[1], P[2])

    def hf(self, t):
        V = self.V; return _hp(V[t[0]].tolist(), V[t[1]].tolist(), V[t[2]].tolist())

    # collasso dello spigolo (a,b) nel punto medio, con condizione di link e senza ribaltare facce
    def collassa(self, a, b, hlib=0.0):
        if not self.libero(a, b): return False
        ef = self.vf(a) & self.vf(b)
        if len(ef) != 2: return False
        opp = set()
        for f in ef: opp.update(self.F[f].tolist())
        opp -= {a, b}
        if len(opp) != 2 or (self.nbr(a) & self.nbr(b)) != opp: return False
        o1, o2 = opp
        if o2 in self.nbr(o1):                              # tetraedro: (a,o1,o2) e (b,o1,o2) diventerebbero doppie
            fo = self.vf(o1) & self.vf(o2)
            if any(a in self.F[f] for f in fo) and any(b in self.F[f] for f in fo): return False
        intorno = (self.vf(a) | self.vf(b)) - ef
        pa, pb = self.q(a), self.q(b)
        loc = []
        for f in intorno:
            tri = self.F[f].tolist(); P = [self.q(x) for x in tri]
            n0 = _crs(P[0], P[1], P[2])
            if _nrm(n0) > 1e-12 and _hp(P[0], P[1], P[2]) >= hlib: loc.append((tri, P, n0))
        mid = [0.5 * (pa[0] + pb[0]), 0.5 * (pa[1] + pb[1]), 0.5 * (pa[2] + pb[2])]
        for p in (mid, pa, pb):                                                      # punto medio, poi gli estremi
            ok = True
            for tri, P, n0 in loc:
                Q = [p if x == a or x == b else P[i] for i, x in enumerate(tri)]
                if _dot(n0, _crs(Q[0], Q[1], Q[2])) <= 0: ok = False; break
            if ok: break
        if not ok: return False
        self.V[a] = p; self.mossi.add(a)
        for f in ef:
            for x in self.F[f]: self.vf(int(x)).discard(f)
            self.vivo[f] = False
        for f in list(self.vf(b)):
            tri = self.F[f]; tri[tri == b] = a; self.vf(a).add(f)
        self._vf[b] = set(); self.vmorto[b] = True; self.tocchi.add(a)
        return True

    # flip dello spigolo piu' lungo di un triangolo cap (il vertice opposto sta quasi sullo spigolo)
    def flip(self, f, hmin):
        tri = self.F[f].tolist(); P = [self.q(x) for x in tri]
        L = [_dist(P[(k + 1) % 3], P[k]) for k in range(3)]; k = L.index(max(L))
        a, b, c = tri[k], tri[(k + 1) % 3], tri[(k + 2) % 3]
        ef = self.vf(a) & self.vf(b)
        if len(ef) != 2: return False
        g = (ef - {f}).pop(); tg = self.F[g].tolist()
        d = [x for x in tg if x not in (a, b)][0]
        if not self.libero(a, b, c, d): return False
        i = tg.index(b)
        if tg[(i + 1) % 3] != a or d == c or d in self.nbr(c): return False
        pa, pb, pc, pd = self.q(a), self.q(b), self.q(c), self.q(d)
        ng = self.normale(tg)
        n1 = _crs(pa, pd, pc); n2 = _crs(pd, pb, pc)
        if _dot(n1, ng) <= 0 or _dot(n2, ng) <= 0: return False
        if min(_hp(pa, pd, pc), _hp(pd, pb, pc)) <= min(_hp(P[0], P[1], P[2]), self.hf(tg)): return False       # deve migliorare
        self.F[f] = (a, d, c); self.F[g] = (d, b, c)
        self.vf(a).discard(g); self.vf(b).discard(f); self.vf(c).add(g); self.vf(d).add(f)
        self.tocchi.update((a, b, c, d))
        return True

    def nv(self, v):
        n0 = n1 = n2 = 0.0
        for f in self.vf(v):
            n = self.normale(self.F[f]); n0 += n[0]; n1 += n[1]; n2 += n[2]
        s = max(_sqrt(n0 * n0 + n1 * n1 + n2 * n2), 1e-15)
        return [n0 / s, n1 / s, n2 / s]

    def allontana(self, a, b, tol, hmin=0.0012):
        """due vertici piu' vicini di tol (collegati o no): spostati di poco (lungo la loro congiungente, le normali o verso il
        centro del loro intorno) finche' distano >= tol, senza ribaltare facce ne' crearne di degeneri"""
        if not self.libero(a, b): return False
        pa0, pb0 = self.q(a), self.q(b); d0 = _dist(pa0, pb0)
        nbl = {a: list(self.nbr(a)), b: list(self.nbr(b))}

        def dirs(v, w):
            pv, pw = self.q(v), self.q(w); n = self.nv(v); c = self.V[nbl[v]].mean(0).tolist()
            return [[pv[0] - pw[0], pv[1] - pw[1], pv[2] - pw[2]], n, [-n[0], -n[1], -n[2]], [c[0] - pv[0], c[1] - pv[1], c[2] - pv[2]]]

        def un(u):
            s = max(_nrm(u), 1e-15); return [u[0] / s, u[1] / s, u[2] / s]
        fs = list(self.vf(a) | self.vf(b)); tris = [self.F[g].tolist() for g in fs]
        n0 = [self.normale(t) for t in tris]; h0 = [self.hf(t) for t in tris]
        da = [un(u) for u in dirs(a, b)]; db = [un(u) for u in dirs(b, a)]
        nba = {v: [self.q(x) for x in nbl[v] if x not in (a, b)] for v in (a, b)}
        for k in (1.0, 2.0, 3.0):
            dl = k * (0.55 * (1.05 * tol - d0) + 1e-5); cand = []
            for ua_ in da:
                pa = [pa0[0] + dl * ua_[0], pa0[1] + dl * ua_[1], pa0[2] + dl * ua_[2]]
                for ub_ in db:
                    pb = [pb0[0] + dl * ub_[0], pb0[1] + dl * ub_[1], pb0[2] + dl * ub_[2]]
                    dd = _dist(pa, pb)
                    if dd >= tol: cand.append((-dd, pa, pb))
            for _, pa, pb in sorted(cand, key=lambda x: x[0])[::-1]:            # prima lo spostamento che basta
                ok = True
                for i, t in enumerate(tris):
                    P = [pa if x == a else (pb if x == b else self.q(x)) for x in t]
                    h1 = _hp(P[0], P[1], P[2])
                    if _dot(n0[i], _crs(P[0], P[1], P[2])) <= 0 or (h1 < hmin and h1 < h0[i]): ok = False; break
                if ok:
                    for v, pv in ((a, pa), (b, pb)):
                        if any(_dist(x, pv) < tol for x in nba[v]): ok = False; break
                if ok:
                    self.V[a], self.V[b] = pa, pb; self.tocchi.update((a, b)); self.mossi.update((a, b)); return True
        return False

    # vertice di valenza 3 (punta di un minuscolo tetraedro): via le sue 3 facce, al loro posto il triangolo del link
    def togli_val3(self, v, vmax=0.01):
        fs = list(self.vf(v))
        if len(fs) != 3 or not self.libero(v) or len(self.nbr(v)) != 3: return False
        ed = {}
        for f in fs:
            t = self.F[f].tolist(); i = t.index(v); ed[t[(i + 1) % 3]] = t[(i + 2) % 3]
        x = next(iter(ed)); y = ed[x]; z = ed.get(y)
        if z is None or ed.get(z) != x: return False
        if not self.libero(x, y, z): return False
        if (self.vf(x) & self.vf(y) & self.vf(z)): return False                   # il triangolo esiste gia'
        nn = [0.0, 0.0, 0.0]
        for f in fs:
            n = self.normale(self.F[f]); nn[0] += n[0]; nn[1] += n[1]; nn[2] += n[2]
        px, py, pz, pv = self.q(x), self.q(y), self.q(z), self.q(v); n1 = _crs(px, py, pz)
        tet = abs(_dot([pv[0] - px[0], pv[1] - px[1], pv[2] - px[2]], n1)) / 6.0
        if _dot(nn, n1) <= 0 or tet > vmax or _hp(px, py, pz) < 0.0012: return False
        for f in fs[1:]:
            for q in self.F[f]: self.vf(int(q)).discard(f)
            self.vivo[f] = False
        f = fs[0]; self.vf(v).discard(f); self.F[f] = (x, y, z)
        for q in (x, y, z): self.vf(q).add(f)
        self._vf[v] = set(); self.vmorto[v] = True; self.tocchi.update((x, y, z))
        return True

    # cap irriducibile (aletta sottile, link non valido): uno dei suoi vertici si sposta di 0.0015-0.006 mm nella direzione
    # (via dallo spigolo opposto, normali delle facce vicine) che massimizza l'altezza minima delle facce attorno.
    # Le posizioni candidate di un vertice si provano tutte insieme (numpy); la scelta e' quella del ciclo in sequenza.
    def spingi(self, f, hmin, tol):
        tri = self.F[f].tolist(); best = None; V = self.V
        stp = np.array([0.0015, 0.003, 0.006])
        for v in tri:
            if not self.libero(v): continue
            fs = list(self.vf(v)); T = self.F[fs]                                   # (nf, 3)
            P0 = V[T]; n0 = np.cross(P0[:, 1] - P0[:, 0], P0[:, 2] - P0[:, 0])
            L0 = np.stack([np.linalg.norm(P0[:, 1] - P0[:, 0], axis=1), np.linalg.norm(P0[:, 2] - P0[:, 1], axis=1),
                           np.linalg.norm(P0[:, 0] - P0[:, 2], axis=1)], 1)
            hmin0 = float((np.linalg.norm(n0, axis=1) / np.maximum(L0.max(1), 1e-15)).min())
            o = [x for x in tri if x != v]; ab = V[o[1]] - V[o[0]]
            pr = V[o[0]] + np.dot(V[v] - V[o[0]], ab) / np.dot(ab, ab) * ab
            dirs = np.vstack([V[v] - pr] + [s_ * n for n in n0 for s_ in (1, -1)])
            nu = np.linalg.norm(dirs, axis=1); k_ = nu >= 1e-12; dirs, nu = dirs[k_], nu[k_]
            if not len(dirs): continue
            C = (V[v][None, None, :] + (stp[None, :, None] * dirs[:, None, :]) / nu[:, None, None]).reshape(-1, 3)   # direzione, poi passo
            sts = np.tile(stp, len(dirs))
            Pc = np.broadcast_to(P0, (len(C),) + P0.shape).copy(); Pc[:, T == v] = C[:, None, :]
            e1 = Pc[:, :, 1] - Pc[:, :, 0]; e2 = Pc[:, :, 2] - Pc[:, :, 0]; n1 = np.cross(e1, e2)
            ok = (np.einsum('ij,cij->ci', n0, n1) > 0).all(1)
            nb = list(self.nbr(v))
            ok &= np.linalg.norm(V[nb][None, :, :] - C[:, None, :], axis=2).min(1) >= tol
            Lc = np.stack([np.linalg.norm(e1, axis=2), np.linalg.norm(Pc[:, :, 2] - Pc[:, :, 1], axis=2), np.linalg.norm(e2, axis=2)], 2)
            hm = (np.linalg.norm(n1, axis=2) / np.maximum(Lc.max(2), 1e-15)).min(1)
            for i in np.nonzero(ok & (hm > hmin0))[0].tolist():
                key = (float(hm[i]), -float(sts[i]))
                if best is None or key > best[0]: best = (key, v, C[i].copy())
        if best is None or _h(V[tri]) >= hmin: return False
        self.V[best[1]] = best[2]; self.tocchi.add(best[1]); self.mossi.add(best[1])
        return True

    # ultima risorsa: rifa' una toppa a disco attorno al difetto (anello k = 1..4) con ear clipping di qualita'
    def rifai_toppa(self, f0, tol, hmin, vmax=0.005, kmax=4):
        reg = {f0}
        for k in range(kmax):
            vs = set()
            for f in reg: vs.update(self.F[f].tolist())
            reg = set()
            for v in vs: reg |= self.vf(v)
            r = self._toppa(reg, tol, hmin, vmax)
            if r: return True
        return False

    def _no(self, k):
        self.motivi[k] = self.motivi.get(k, 0) + 1; return False

    def _toppa(self, reg, tol, hmin, vmax):
        bd = {}
        cnt = {}
        for f in reg:
            t = self.F[f].tolist()
            for i in range(3):
                u, w = t[i], t[(i + 1) % 3]; cnt[(min(u, w), max(u, w))] = cnt.get((min(u, w), max(u, w)), 0) + 1; bd[(u, w)] = f
        lp = {u: w for (u, w) in bd if cnt[(min(u, w), max(u, w))] == 1}
        if not lp or len(lp) != len(set(lp.values())): return self._no(1)
        u0 = next(iter(lp)); loop = [u0]
        while True:
            w = lp[loop[-1]]
            if w == u0: break
            if w in loop or len(loop) > len(lp): return self._no(2)
            loop.append(w)
        if len(loop) != len(lp) or len(loop) < 3 or len(loop) > 60: return self._no(3)      # un solo anello: disco
        vs = set()
        for f in reg: vs.update(self.F[f].tolist())
        if len(vs) - len(cnt) + len(reg) != 1: return self._no(4)                           # Eulero del disco
        if not self.libero(*vs): return self._no(10)                                         # tocca la frontiera del ritaglio
        P = self.V[loop]; n = np.sum([self.normale(self.F[f]) for f in reg], axis=0); n /= max(np.linalg.norm(n), 1e-15)
        e1 = np.cross(n, [1, 0, 0] if abs(n[0]) < .9 else [0, 1, 0]); e1 /= np.linalg.norm(e1); e2 = np.cross(n, e1)
        Q = np.c_[(P - P.mean(0)) @ e1, (P - P.mean(0)) @ e2]
        if 0.5 * np.sum(Q[:, 0] * np.roll(Q[:, 1], -1) - np.roll(Q[:, 0], -1) * Q[:, 1]) <= 0: return self._no(5)   # deve essere antiorario
        Q = Q.tolist(); Pl = P.tolist()
        idx = list(range(len(loop))); tris = []
        cr = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
        while len(idx) > 3:
            best = None
            for j in range(len(idx)):
                i0, i1, i2 = idx[j - 1], idx[j], idx[(j + 1) % len(idx)]
                if cr(Q[i0], Q[i1], Q[i2]) <= 1e-14: continue
                if any(cr(Q[i0], Q[i1], Q[m]) >= 0 and cr(Q[i1], Q[i2], Q[m]) >= 0 and cr(Q[i2], Q[i0], Q[m]) >= 0 for m in idx if m not in (i0, i1, i2)): continue
                q = _hp(Pl[i0], Pl[i1], Pl[i2])
                if best is None or q > best[0]: best = (q, j)
            if best is None: return self._no(6)
            j = best[1]; tris.append((idx[j - 1], idx[j], idx[(j + 1) % len(idx)])); idx.pop(j)
        tris.append(tuple(idx))
        nuove = [tuple(loop[i] for i in t) for t in tris]
        Fn = np.array(nuove)
        Ln, _, hn = metriche(self.V, Fn)
        if hn.min() < hmin or Ln.min() < tol: return self._no(7)
        # le corde nuove non devono esistere fuori dalla toppa
        lset = set(loop); fuori = set()
        for v in lset: fuori |= self.vf(v)
        fuori -= reg
        esist = set()
        for f in fuori:
            t = self.F[f].tolist()
            for i in range(3): esist.add((min(t[i], t[(i + 1) % 3]), max(t[i], t[(i + 1) % 3])))
        lpe = {(min(a, b), max(a, b)) for a, b in lp.items()}
        for t in nuove:
            for i in range(3):
                e = (min(t[i], t[(i + 1) % 3]), max(t[i], t[(i + 1) % 3]))
                if e in esist and e not in lpe: return self._no(8)
        # volume fra vecchia e nuova toppa
        Fo = np.array([self.F[f] for f in reg]); dv = abs(volume(self.V, Fo) - volume(self.V, Fn))
        if dv > vmax: return self._no(9)
        reg = sorted(reg); interni = vs - lset
        for f in reg:
            for q in self.F[f]: self.vf(int(q)).discard(f)
            self.vivo[f] = False
        for i, t in enumerate(nuove):
            f = reg[i]; self.F[f] = t; self.vivo[f] = True
            for q in t: self.vf(q).add(f)
        for v in interni: self._vf[v] = set(); self.vmorto[v] = True
        self.tocchi.update(lset)
        return True

    def vive(self):
        return np.nonzero(self.vivo[:self.nf])[0]

    def compatta(self):
        F = self.F[:self.nf][self.vivo[:self.nf]]
        usati = np.zeros(len(self.V), bool); usati[F.ravel()] = True; idx = np.cumsum(usati) - 1
        return self.V[usati].copy(), idx[F]


def _passo0(V, F, rep):
    """0. doppi esatti solo sui bordi aperti (zuppa di triangoli); via facce collassate e doppie. Su una mesh chiusa due vertici
    coincidenti ma distinti sono un punto di contatto: saldarli creerebbe un non-manifold, li separa il passo 3."""
    nv = np.int64(len(V))
    es = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]); es.sort(axis=1)
    k = es[:, 0] * nv + es[:, 1]; k.sort()
    uni = np.ones(len(k), bool); uni[1:] = k[1:] != k[:-1]; uni[:-1] &= k[:-1] != k[1:]       # chiavi con una sola copia
    bk = k[uni]; pr = np.zeros((0, 2), np.int64)
    if len(bk):
        bv = np.unique(np.r_[bk // nv, bk % nv]); pr = bv[cKDTree(V[bv]).query_pairs(1e-6, output_type='ndarray')]
    if len(pr):
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        _, lab = connected_components(coo_matrix((np.ones(len(pr)), (pr[:, 0], pr[:, 1])), shape=(len(V), len(V))), directed=False)
        _, first = np.unique(lab, return_index=True); F = first[lab][F]
    rep['saldati_esatti'] = int(len(pr))
    ok = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2]); rep['facce_collassate_tolte'] = int((~ok).sum())
    if not ok.all(): F = F[ok]
    sk = np.sort(F, axis=1)
    if nv < 2 ** 20:
        key = (sk[:, 0] * nv + sk[:, 1]) * nv + sk[:, 2]; o = np.argsort(key); ks = key[o]
        dup = np.zeros(len(ks), bool); dup[1:] = ks[1:] == ks[:-1]; dup[:-1] |= ks[:-1] == ks[1:]
        doppie = np.zeros(len(F), bool); doppie[o] = dup
        rep['facce_doppie_tolte'] = int(len(np.unique(ks[dup]))) if dup.any() else 0
    else:
        _, inv, cnt = np.unique(sk, axis=0, return_inverse=True, return_counts=True); doppie = cnt[inv.ravel()] > 1
        rep['facce_doppie_tolte'] = int((cnt > 1).sum())
    if doppie.any(): F = F[~doppie]                 # coppie opposte = membrana: via entrambe
    return F


def _albero(M):
    """kd-tree delle posizioni attuali dei vertici usati di M (riusato nei giri: le query allargano il raggio dello spostamento)"""
    us = np.zeros(len(M.V), bool); us[M.F[M.vive()].ravel()] = True; us = np.nonzero(us)[0]
    M.tree = cKDTree(M.V[us]); M.tmap = us; M.V0 = M.V.copy(); M.mossi = set(); M.pr0 = None


def _giri(M, tol, hmin, giri, solo_fallback, st, seme=None):
    """passi 1-3 di pulisci su M, ripetuti fino a zero difetti: il primo giro guarda tutte le facce vive (o solo attorno ai
    vertici seme), poi solo attorno ai vertici toccati. Ritorna il numero di giri."""
    if M.tree is None: _albero(M)

    def anello(vs, k=2):
        out = set(int(v) for v in vs)
        for _ in range(k):
            nx = set()
            for v in out:
                if not M.vmorto[v]: nx |= M.nbr(v)
            out |= nx
        return out

    def coppie(tv):
        mm = list(M.mossi)                # spostamento massimo dalle posizioni dell'albero (solo i vertici mossi)
        sh = float(np.sqrt(((M.V[mm] - M.V0[mm]) ** 2).sum(1)).max()) if mm else 0.0
        pr = []; tm = M.tmap
        for v, lst in zip(tv.tolist(), M.tree.query_ball_point(M.V[tv], tol + max(0.02, sh))):
            pr += [(v, int(tm[j])) for j in lst if tm[j] != v and tm[j] >= 0]
        return pr

    toccati = None if seme is None else {v for v in seme if not M.vmorto[v]}; giro = 0
    for giro in range(giri):
        if toccati is None: ia = M.vive()
        else:
            fs = set()
            for v in toccati: fs |= M.vf(v)
            ia = np.array(sorted(f for f in fs if M.vivo[f]), np.int64)
        if len(ia) == 0: break
        Fv = M.F[ia]
        if toccati is None and M.met0 is not None: L, hg = M.met0; M.met0 = None        # metriche della scansione (stesse facce)
        else: L, ar, hg = metriche(M.V, Fv)
        cnt_ = {'fatti': 0, 'falliti': 0}; nuovi = set()

        def fatto(vs, k=2):
            cnt_['fatti'] += 1; nuovi.update(anello(vs, k))
        # 1. spigoli corti, dal piu' corto
        ks, js = np.nonzero(L < tol)
        if len(ks):
            ea, eb = Fv[ks, js], Fv[ks, (js + 1) % 3]; lo, hi = np.minimum(ea, eb).tolist(), np.maximum(ea, eb).tolist(); Le = L[ks, js]
            visti = set(); el = []
            for i in np.argsort(Le, kind='stable').tolist():
                e = (lo[i], hi[i])
                if e not in visti: visti.add(e); el.append(e)
            for a, b in el:
                if M.vmorto[a] or M.vmorto[b] or _dist(M.q(a), M.q(b)) >= tol: continue
                if M.collassa(a, b): st['collassi'] += 1; fatto([a])
                elif M.allontana(a, b, tol): st['allontanati'] = st.get('allontanati', 0) + 1; fatto([a, b])
                else: cnt_['falliti'] += 1
        # 2. triangoli cap
        for f in ia[hg < hmin][np.argsort(hg[hg < hmin])].tolist():
            if not M.vivo[f]: continue
            tri = M.F[f].tolist(); P = [M.q(x) for x in tri]
            if _hp(P[0], P[1], P[2]) >= hmin: continue
            Ls = [_dist(P[(k + 1) % 3], P[k]) for k in range(3)]; ordine = sorted(range(3), key=Ls.__getitem__)
            if min(Ls) < tol:                                   # ago: collasso del lato corto
                k = ordine[0]
                if M.collassa(tri[k], tri[(k + 1) % 3]): st['collassi'] += 1; fatto([tri[k]])
                elif M.allontana(tri[k], tri[(k + 1) % 3], tol): st['allontanati'] = st.get('allontanati', 0) + 1; fatto(tri)
                else: cnt_['falliti'] += 1
                continue
            if M.flip(f, hmin): st['flip'] += 1; fatto(tri); continue
            if any(len(M.vf(x)) == 3 and M.togli_val3(x) for x in tri):
                st['punte_val3_tolte'] = st.get('punte_val3_tolte', 0) + 1; fatto([x for x in tri if not M.vmorto[x]]); continue
            for k in ordine:
                if Ls[k] < solo_fallback and M.collassa(tri[k], tri[(k + 1) % 3]): st['collassi_fallback'] += 1; fatto([tri[k]]); break
            else:
                if M.spingi(f, hmin, tol): st['spinte'] = st.get('spinte', 0) + 1; fatto(tri); continue
                if M.rifai_toppa(f, tol, hmin): st['toppe'] = st.get('toppe', 0) + 1; fatto([x for x in tri if not M.vmorto[x]], 6); continue
                # punta di un'aletta a spessore quasi zero: collasso permesso anche se ribalta facce gia' degeneri
                for k in ordine:
                    if Ls[k] < solo_fallback and M.collassa(tri[k], tri[(k + 1) % 3], hlib=0.002):
                        st['collassi_alette'] = st.get('collassi_alette', 0) + 1; fatto([tri[k]]); break
                else:
                    cnt_['falliti'] += 1
        # 3. vertici vicini non collegati da uno spigolo
        if toccati is None:
            if M.pr0 is not None: pr = M.pr0; M.pr0 = None
            else: pr = M.tmap[M.tree.query_pairs(tol, output_type='ndarray')].tolist()
        else:
            tv = np.array([v for v in toccati if not M.vmorto[v]], np.int64)
            pr = coppie(tv) if len(tv) else []
        for a, b in pr:
            if a < 0 or b < 0 or M.vmorto[a] or M.vmorto[b] or _dist(M.q(a), M.q(b)) >= tol or b in M.nbr(a): continue
            st['vicini_non_collegati'] += 1
            if M.allontana(a, b, tol): st['allontanati'] = st.get('allontanati', 0) + 1; fatto([a, b])
            elif M.togli_val3(a) or M.togli_val3(b):
                st['punte_val3_tolte'] = st.get('punte_val3_tolte', 0) + 1; fatto([x for x in (a, b) if not M.vmorto[x]])
            else: cnt_['falliti'] += 1
        st['falliti'] = cnt_['falliti']
        if cnt_['fatti'] == 0: break
        toccati = {v for v in nuovi if not M.vmorto[v]}
    return giro + 1


def _st0():
    return {'collassi': 0, 'flip': 0, 'collassi_fallback': 0, 'falliti': 0, 'vicini_non_collegati': 0}


def _anelli(F, S, k, nv):
    """facce S (bool) allargate di k anelli (facce che condividono un vertice)"""
    for _ in range(k):
        vm = np.zeros(nv, bool); vm[F[S].ravel()] = True; S = vm[F].any(1)
    return S


def pulisci(V, F, tol=0.002, hmin=0.01, giri=80, solo_fallback=0.05, zona=None, ctx=None, anelli=3):
    """Pulizia locale di una mesh chiusa (o zuppa di triangoli), ripetuta fino a zero difetti:
    0. saldatura kd-tree a 1e-6 dei soli vertici di bordo aperto; via facce collassate e doppie;
    1. spigoli < tol: collasso (punto medio o estremi; condizione di link, niente tetraedri, niente ribaltamenti),
       altrimenti i due vertici si allontanano fino a tol;
    2. triangoli cap (altezza < hmin): flip dello spigolo lungo (= split nella proiezione + collasso), punta di valenza 3
       tolta, collasso del lato corto (< solo_fallback), spinta di un vertice di 0.0015-0.006 mm, toppa ri-triangolata,
       collasso permissivo sulle alette a spessore zero;
    3. vertici non collegati piu' vicini di tol (punti di contatto): allontanati lungo congiungente/normali.
    Dopo il primo giro lavora solo attorno ai vertici toccati. Ritorna (V, F, rep) con i numeri finali.
    Con zona (di solito zona_lama) lavora su un ritaglio: le facce della zona (e quelle il cui bbox la tocca) + `anelli` anelli,
    piu' i difetti trovati sul resto con un controllo vettoriale (+6 anelli); la frontiera del ritaglio e' congelata, il resto del
    pezzo resta identico (stessi vertici, stesse facce nello stesso ordine: rep['ritaglio']). Poi scioglie le autointersezioni
    nella zona. Se al controllo finale c'e' un difetto fuori dal ritaglio ricade sulla mesh intera (rep['ritaglio']['ricaduta']).
    ctx={'intera': True} forza la mesh intera; ctx={'chiusa': True} (uscita di Manifold) salta il passo 0 tranne le facce collassate.
    Col ritaglio _Mesh usa gli indici della mesh intera: stessa sequenza di operazioni (e stesso risultato) della pulizia intera
    finche' lo scioglimento non cambia l'ordine."""
    t0 = time.time(); V = np.asarray(V, float); F = np.asarray(F, np.int64); ctx = ctx or {}
    vp = volume(V, F); rep = {'facce_prima': int(len(F)), 'vol_prima': round(vp, 4)}
    nF0 = len(F)
    if ctx.get('chiusa'):                 # uscita di Manifold (2-varieta' chiusa): niente bordi aperti ne' facce doppie
        ok = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])
        rep.update(saldati_esatti=0, facce_collassate_tolte=int((~ok).sum()), facce_doppie_tolte=0)
        if not ok.all(): F = F[ok]
    else: F = _passo0(V, F, rep)
    rep['t_passo0'] = round(time.time() - t0, 2)
    if len(F) != nF0: vp = volume(V, F)
    rep['_vp'] = vp
    out = info = None
    if zona is not None and not ctx.get('intera'):
        S, auto, info = _ritaglio(V, F, zona, tol, hmin, anelli)
        out = _pulisci_su(V, F, S, auto, zona, tol, hmin, giri, solo_fallback, info)
        if out is None: info['ricaduta'] = info.pop('motivo')
    if out is None:
        auto = None if zona is None else zona(V[F].mean(1))           # come prima: facce col centro nella zona
        out = _pulisci_su(V, F, None, auto, zona, tol, hmin, giri, solo_fallback, None)
    V2, F2, r2 = out; dvs = r2.pop('_dvol', None); rep.update(r2)
    if info is not None: rep['ritaglio'] = {k: v for k, v in info.items() if not k.startswith('_')}
    vp = rep.pop('_vp', None)
    vd = volume(V2, F2) if dvs is None else vp + dvs                     # col ritaglio: volume prima + variazione del ritaglio
    rep['facce_dopo'] = int(len(F2)); rep['vol_dopo'] = round(vd, 4); rep['dvol_mm3'] = round(rep['vol_dopo'] - rep['vol_prima'], 4)
    rep['tempo'] = round(time.time() - t0, 2)
    return V2, F2, rep


def _ritaglio(V, F, zona, tol, hmin, anelli):
    """facce del ritaglio (bool), facce candidate alle autointersezioni (zona + bbox che la tocca), info con la scansione"""
    t = time.time(); nv = len(V)
    Lm, ar, hg = metriche(V, F); Lf = Lm.max(1)
    dif = (Lm.min(1) < tol) | (hg < hmin)
    us = np.zeros(nv, bool); us[F.ravel()] = True; ui = np.nonzero(us)[0]
    tree = cKDTree(V[ui])                                          # come _albero (stesso ordine delle coppie)
    pr = ui[tree.query_pairs(tol, output_type='ndarray')]
    vd = np.zeros(nv, bool); vd[pr.ravel()] = True; dif |= vd[F].any(1)
    if getattr(zona, 'kd', None) is not None:
        r = float(zona.r); m1 = float(min(Lf.max(), 0.5))
        dmin = _dist_lama(zona, V, r + m1)[F].min(1)
        zf = dmin < r; auto = dmin < r + Lf                                     # la faccia (o il suo bbox) puo' toccare la zona
        S = _anelli(F, auto, anelli, nv)
        lg = np.nonzero(S & (Lf > m1) & ~auto)[0]                               # facce lunghe del ritaglio: centro entro r + lato max
        if len(lg):
            dc = _dist_lama(zona, V[F[lg]].mean(1), r + Lf[lg])
            auto[lg[dc < r + Lf[lg]]] = True
    else:
        zf = zona(V)[F].any(1); auto = zona(V[F].mean(1)) | zf
        S = _anelli(F, auto, anelli, nv)
    fuori = dif & ~S
    if fuori.any(): S |= _anelli(F, fuori, 6, nv)
    info = {'facce_zona': int(zf.sum()), 'difetti_fuori_zona': int(fuori.sum()), 'facce_ritaglio': int(S.sum()), 'facce_totali': int(len(F)),
            '_Lm': Lm, '_hg': hg, '_tree': tree, '_ui': ui, '_pr': pr, 't_scan': round(time.time() - t, 2)}
    return S, auto, info


def _pulisci_su(V, F, S, auto, zona, tol, hmin, giri, solo_fallback, info):
    """pulizia (e scioglimento se zona) sulle facce S (None = tutte). Col ritaglio _Mesh lavora con gli indici della mesh intera
    (solo le facce S vive): la riscrittura rimette ogni faccia al suo posto. Ritorna (V2, F2, rep) o None se il ritaglio non basta
    (info['motivo'])."""
    nv = len(V); nF = len(F); rep = {}
    if S is None:
        M = _Mesh(V, F); Si = np.arange(nF); vin = None
    else:
        Si = np.nonzero(S)[0]
        vin = np.zeros(nv, bool); vin[F[Si].ravel()] = True
        vout = np.zeros(nv, bool); vout[F[~S].ravel()] = True
        M = _Mesh(V, F, fz=vin & vout, attive=Si)
        g = np.nonzero(vin)[0]                          # kd-tree e coppie della scansione (indici della mesh intera)
        M.tree = info['_tree']; M.tmap = info['_ui']; M.V0 = V
        M.met0 = (info['_Lm'][Si], info['_hg'][Si]); pr = info['_pr']
        M.pr0 = pr[vin[pr].all(1)].tolist(); M.pr0_tutte = list(M.pr0)
    tt = [time.time()]; st = _st0(); rep['giri'] = _giri(M, tol, hmin, giri, solo_fallback, st); rep.update(st); tt.append(time.time())
    if M.motivi: rep['toppa_motivi'] = dict(M.motivi)
    if zona is not None:
        rep['autoint'] = _sciogli_M(M, np.nonzero(auto)[0], tol, hmin)
    tt.append(time.time())
    if S is None:
        V2, F2 = M.compatta(); Ls, _, hs = metriche(V2, F2)
        rep['h_min'] = float(hs.min()); rep['lato_min'] = float(Ls.min()); rep['coppie_<tol'] = len(cKDTree(V2).query_pairs(tol))
        tt.append(time.time()); rep['t_giri_sciogli_riscrivi'] = [round(b - a, 2) for a, b in zip(tt[:-1], tt[1:])]
        return V2, F2, rep
    # riscrittura: ogni faccia rimasta torna al suo posto, le facce morte si tolgono, i vertici usati restano in ordine
    viv = M.vivo[Si]; Fa = M.F[Si[viv]]
    Fo = F.copy(); Fo[Si[viv]] = Fa
    keep = np.ones(nF, bool); keep[Si[~viv]] = False; Fo = Fo[keep]
    used = np.zeros(nv, bool); used[Fo.ravel()] = True; idx = np.cumsum(used) - 1
    V2, F2 = M.V[used], idx[Fo]
    Ls, _, hs = metriche(M.V, Fa)
    # controllo del ritaglio: il resto del pezzo e' identico, nessun difetto fuori, nessuna coppia < tol a cavallo della frontiera.
    # Coppie finali: quelle iniziali con i due vertici fermi e ancora vicini + quelle dei vertici mossi (albero della scansione,
    # distanza verificata sulle posizioni attuali; i vertici fuori dal ritaglio sono fermi)
    fo = ~S; Lo, ho = info['_Lm'][fo], info['_hg'][fo]
    vo = np.zeros(nv, bool); vo[F[fo].ravel()] = True; vsolo = vo & ~vin
    va = np.zeros(nv, bool); va[Fa.ravel()] = True
    mosso = np.zeros(nv, bool); mosso[g] = (M.V[g] != V[g]).any(1); mosso &= va
    coppie = set(); croce = 0
    for a, b in M.pr0_tutte:
        if va[a] and va[b] and not mosso[a] and not mosso[b] and _dist(M.q(a), M.q(b)) < tol: coppie.add((min(a, b), max(a, b)))
    mv = np.nonzero(mosso)[0]
    if len(mv):
        Pm = M.V[mv]
        for i, j in cKDTree(Pm).query_pairs(tol, output_type='ndarray').tolist():      # mosso - mosso (posizioni attuali)
            if _dist(Pm[i].tolist(), Pm[j].tolist()) < tol: coppie.add((min(mv[i], mv[j]), max(mv[i], mv[j])))
        ui = info['_ui']; lst = M.tree.query_ball_point(Pm, tol)       # mosso - fermo: i fermi sono al loro posto nell'albero
        n_ = np.array([len(x) for x in lst]); jj = np.fromiter((j for x in lst for j in x), np.int64, int(n_.sum()))
        aa = np.repeat(mv, n_); bb = ui[jj]
        k_ = (bb != aa) & (~vin[bb] | (va[bb] & ~mosso[bb]))
        k_ &= np.sqrt(((V[bb] - M.V[aa]) ** 2).sum(1)) < tol
        croce = int((k_ & ~vin[bb]).sum())
        for a, b in zip(aa[k_ & vin[bb]].tolist(), bb[k_ & vin[bb]].tolist()): coppie.add((min(a, b), max(a, b)))
    cp = len(coppie)
    fo_k = fo[keep]
    ff = np.array_equal(F2[fo_k], idx[F[fo]]); fv = np.array_equal(V2[idx[vsolo]], V[vsolo])
    ffz = M.fz is None or np.array_equal(M.V[M.fz], V[M.fz])
    dif_fuori = int(((Lo.min(1) < tol) | (ho < hmin)).sum()) if len(Lo) else 0
    info.update({'facce_fuori': int(fo.sum()), 'vertici_fuori': int(vsolo.sum()), 'vertici_frontiera': int(0 if M.fz is None else M.fz.sum()),
                 'fuori_identici': bool(ff and fv and ffz), 'coppie_frontiera': croce, 'difetti_fuori_dopo': dif_fuori})
    if not (ff and fv and ffz) or croce or dif_fuori:
        info['motivo'] = 'fuori_identici=%s coppie_frontiera=%d difetti_fuori=%d' % (ff and fv and ffz, croce, dif_fuori); return None
    rep['h_min'] = float(min(hs.min(), ho.min() if len(ho) else 1e9)); rep['lato_min'] = float(min(Ls.min(), Lo.min() if len(Lo) else 1e9))
    rep['coppie_<tol'] = cp + croce
    rep['_dvol'] = volume(M.V, Fa) - volume(V, F[Si])                  # variazione di volume del solo ritaglio
    tt.append(time.time()); rep['t_giri_sciogli_riscrivi'] = [round(b - a, 2) for a, b in zip(tt[:-1], tt[1:])]
    return V2, F2, rep


def _autoint_M(M, fa):
    """facce (indici di M, vive) che si intersecano fra loro (pymeshlab sulla sola sottomesh fa)"""
    import pymeshlab as ml
    fa = np.asarray(fa, np.int64); fa = fa[M.vivo[fa]]
    if len(fa) == 0: return fa
    u, inv = np.unique(M.F[fa], return_inverse=True)
    ms = ml.MeshSet(); ms.add_mesh(ml.Mesh(M.V[u], inv.reshape(-1, 3).astype(np.int32))); ms.compute_selection_by_self_intersections_per_face()
    return fa[ms.current_mesh().face_selection_array().astype(bool)]


def _vicine(M, inz, prev, cache):
    """facce della zona da riprovare: le intersecanti di prima, quelle toccate e quelle il cui bbox puo' toccarle.
    cache: lato max e centro delle facce della zona, aggiornati solo sulle facce toccate (tutte attorno a M.tocchi)"""
    C = set()
    for v in M.tocchi:
        if not M.vmorto[v]: C |= M.vf(v)
    C = np.array(sorted(f for f in C if M.vivo[f] and inz[f]), np.int64)
    prev = prev[M.vivo[prev]]
    if len(C) == 0: return prev
    base = np.nonzero(inz[:M.nf] & M.vivo[:M.nf])[0]
    if not cache:
        cache['LB'] = np.zeros(len(M.F)); cache['cen'] = np.zeros((len(M.F), 3))
        cache['LB'][base] = metriche(M.V, M.F[base])[0].max(1); cache['cen'][base] = M.V[M.F[base]].mean(1)
    else:
        cache['LB'][C] = metriche(M.V, M.F[C])[0].max(1); cache['cen'][C] = M.V[M.F[C]].mean(1)
    LB = cache['LB'][base]; cb = cache['cen'][base]; cC = cache['cen'][C]
    LC = float(cache['LB'][C].max()); ub = float(LB.max()) + LC + 1e-9
    d = np.full(len(base), np.inf); pre = ((cb > cC.min(0) - ub) & (cb < cC.max(0) + ub)).all(1)
    if pre.any(): d[pre] = cKDTree(cC).query(cb[pre], distance_upper_bound=ub, workers=-1)[0]
    return np.unique(np.r_[prev, C, base[d <= LB + LC]])


def _liscia_M(M, vs, anelli=1, passi=3, lam=0.5):
    """lisciatura laplaciana uniforme dei vertici vs e di `anelli` anelli attorno (come liscia_locale, sui vertici liberi)"""
    sel = set(int(v) for v in vs if not M.vmorto[v])
    for _ in range(anelli):
        nx = set()
        for v in sel: nx |= M.nbr(v)
        sel |= nx
    sel = sorted(v for v in sel if not M.vmorto[v] and M.libero(v))
    if not sel: return
    nb = [list(M.nbr(v)) for v in sel]
    for _ in range(passi):
        nuovo = [M.V[v] + lam * (M.V[n].mean(0) - M.V[v]) for v, n in zip(sel, nb)]
        M.V[sel] = np.array(nuovo)
    M.tocchi.update(sel); M.mossi.update(sel)


def _sciogli_M(M, cand, tol=0.002, hmin=0.01, giri=8):
    """autointersezioni fra le facce cand di M (zona): collasso del lato piu' corto possibile delle facce coinvolte (link, niente
    ribaltamenti) o lisciatura, poi pulizia attorno a cio' che e' cambiato. Dal secondo giro pymeshlab riceve solo le facce
    intersecanti, quelle toccate e quelle il cui bbox puo' toccarle."""
    rep = {'prima': 0, 'collassi': 0}; inz = np.zeros(len(M.F), bool); inz[cand] = True
    test = np.asarray(cand, np.int64); finito = False; g = 0; cache = {}
    for g in range(giri):
        m = _autoint_M(M, test)
        if g == 0: rep['prima'] = int(len(m))
        if len(m) == 0: finito = True; break
        M.tocchi = set(); fatti = 0
        for f in m.tolist():
            if not M.vivo[f]: continue
            tri = M.F[f].tolist(); P = [M.q(x) for x in tri]; Ls = [_dist(P[(k + 1) % 3], P[k]) for k in range(3)]
            for k in sorted(range(3), key=Ls.__getitem__):
                a, b = tri[k], tri[(k + 1) % 3]
                if not M.vmorto[a] and not M.vmorto[b] and M.collassa(a, b): fatti += 1; break
        rep['collassi'] += fatti
        if fatti == 0:                     # pieghe aggrovigliate (diedri ~180): lisciatura laplaciana dei loro vertici + 1 anello
            _liscia_M(M, np.unique(M.F[m[M.vivo[m]]])); rep['lisciature'] = rep.get('lisciature', 0) + 1
        _giri(M, tol, hmin, 80, 0.05, _st0(), seme=set(M.tocchi))
        test = _vicine(M, inz, m, cache)
    rep['dopo'] = 0 if finito else int(len(_autoint_M(M, test))); rep['giri'] = g + 1
    return rep


def autoint(V, F, zona=None):
    """facce che si intersecano (pymeshlab); con zona solo fra le facce nella zona (sottomesh, piu' veloce)"""
    import pymeshlab as ml
    V = np.asarray(V, float); F = np.asarray(F, np.int64); m = np.zeros(len(F), bool)
    idx = np.arange(len(F)) if zona is None else np.nonzero(zona(V[F].mean(1)))[0]
    if len(idx) == 0: return m
    u, inv = np.unique(F[idx], return_inverse=True)
    ms = ml.MeshSet(); ms.add_mesh(ml.Mesh(V[u], inv.reshape(-1, 3).astype(np.int32))); ms.compute_selection_by_self_intersections_per_face()
    m[idx] = ms.current_mesh().face_selection_array().astype(bool); return m


def sciogli(V, F, zona, tol=0.002, hmin=0.01, giri=8):
    """autointersezioni nella zona (di solito facce complanari sovrapposte nella pelle ri-triangolata dalla booleana): collasso del lato
    piu' corto possibile delle facce coinvolte (link, niente ribaltamenti), poi pulizia attorno. Ritorna (V, F, rep)"""
    V = np.asarray(V, float); F = np.asarray(F, np.int64); M = _Mesh(V, F)
    rep = _sciogli_M(M, np.nonzero(zona(V[F].mean(1)))[0], tol, hmin, giri)
    V2, F2 = M.compatta(); return V2, F2, rep


def liscia_locale(V, F, vs, anelli=1, passi=3, lam=0.5):
    """lisciatura laplaciana uniforme dei vertici vs e di `anelli` anelli attorno (scioglie le pieghe di pochi decimi di mm)"""
    from scipy.sparse import coo_matrix, diags
    V = np.array(V, float); F = np.asarray(F, np.int64); nv = len(V)
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    A = coo_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(nv, nv)).tocsr(); A.data[:] = 1
    W = diags(1.0 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
    sel = np.zeros(nv, bool); sel[vs] = True
    for _ in range(anelli): sel |= (A @ sel.astype(float)) > 0
    for _ in range(passi): V[sel] += lam * ((W @ V) - V)[sel]
    return V, F


def _dist_lama(zona, P, ub):
    """distanza dai vertici della lama, inf oltre ub (scalare o per punto); i punti fuori dal bbox della lama + ub si saltano"""
    P = np.asarray(P, float); ub = np.broadcast_to(np.asarray(ub, float), (len(P),)); d = np.full(len(P), np.inf)
    vic = ((P > zona.lo - ub[:, None]) & (P < zona.hi + ub[:, None])).all(1)
    if vic.any():
        d[vic] = zona.kd.query(P[vic], distance_upper_bound=float(ub[vic].max()), workers=-1)[0]
    d[d >= ub] = np.inf
    return d


def zona_lama(Vl, r=1.5):
    """zona entro r mm dai vertici della lama (dove la booleana ha cambiato la mesh); la funzione porta con se' kd, r e il bbox"""
    Vl = np.asarray(Vl, float); kd = cKDTree(Vl)
    z = lambda P: _dist_lama(z, P, r) < r
    z.kd = kd; z.r = r; z.lo = Vl.min(0); z.hi = Vl.max(0)
    return z
