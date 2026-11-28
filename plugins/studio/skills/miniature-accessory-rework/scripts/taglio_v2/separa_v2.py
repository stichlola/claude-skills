"""Separazione e pulizia v2: dalla lama ai due pezzi puliti, numeri a zero sulla mesh cosi' come consegnata.

API
  lama_da_campo(campo, V=None, F=None) -> (V, F)   superficie aperta phi=0, senza schegge (aggancio dei nodi)
  separa(V, F, lama, d, gioco=0.06, out_dir=None) -> {'sopra': (V,F), 'sotto': (V,F), 'rep'}
  pulisci(V, F, tol=0.002) -> (V, F, rep)          collassi + flip locali, ripetuti fino a zero difetti
  taglia(caso, out_dir)                             banco: lama della baseline + separa + pulisci (mondo)

Definizioni dei difetti = bench.igiene (skill mesh-hygiene): doppi = vertici nella stessa cella di 0.001 mm,
degeneri = area < 1e-8 o altezza (2A / lato max) < 0.001, non-manifold dopo saldatura a 0.001.
pulisci garantisce distanza minima fra vertici >= tol (0.002 > 0.001*sqrt(3)), quindi doppi = 0 per costruzione,
e altezza minima >= hmin (0.01: niente aghi, prima 0.0012) con topologia manifold preservata (condizione di link nei collassi).
Con zona= (punti -> bool) pulisci scioglie anche le autointersezioni nella zona (facce sovrapposte lasciate dalla booleana).
"""
import numpy as np, os, sys, time, json
import manifold3d as m3, trimesh
from scipy.spatial import cKDTree

H = os.path.dirname(os.path.abspath(__file__))
if H not in sys.path: sys.path.insert(0, H)
from metodo_attuale import rot_dz                      # noqa: E402

LAMELLA = 0.35          # volume/area sotto cui un frammento e' una lamella (mm)


# ------------------------------------------------------------------ utilita'
def Mf(V, F):
    m = m3.Mesh64(vert_properties=np.ascontiguousarray(V, np.float64), tri_verts=np.ascontiguousarray(F, np.uint32)); m.merge()
    return m3.Manifold(m)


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
    from bench import igiene as ig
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
    lam, veri = [], []
    if len(ps) > 2:
        kd = cKDTree(Vl); nl = trimesh.Trimesh(Vl, Fl, process=False).vertex_normals
        def lato(P):
            i = kd.query(P)[1]; return np.sign(np.einsum('ij,ij->i', P - Vl[i], nl[i]))
        su = np.median(lato(mesh['sopra'][0][::50]))
        for p in ps[2:]:
            v, a = p.volume(), p.surface_area()
            if a <= 0 or v / a < LAMELLA: lam.append(v); continue
            veri.append(round(v, 2))
            if np.median(lato(a_np(p)[0])) == su: up = up + p; mesh['sopra'] = None
            else: dn = dn + p; mesh['sotto'] = None
    rep['lamelle_n'] = len(lam); rep['lamelle_mm3'] = round(float(sum(lam)), 4); rep['frammenti_veri_mm3'] = veri
    rep['volume_originale'] = round(mo.volume(), 3); rep['vol_sopra'] = round(up.volume(), 3); rep['vol_sotto'] = round(dn.volume(), 3)
    rep['volume_perso'] = round(mo.volume() - up.volume() - dn.volume(), 3)
    out = {}
    for nme, p in (('sopra', up), ('sotto', dn)):
        v, f = mesh[nme] if mesh[nme] is not None else a_np(p)
        if pulire:
            v, f, r = pulisci(v, f, zona=zona_lama(Vl)); rep['pulisci_' + nme] = r
        out[nme] = (v, f)
    rep['tempo'] = round(time.time() - t0, 2); out['rep'] = rep
    if verifica:                                   # autocontrollo con le definizioni del banco (non conta nel tempo)
        from bench import igiene as ig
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
class _Mesh:
    """mesh triangolare con adiacenza vertice->facce pigra (CSR + set solo per i vertici toccati)"""

    def __init__(self, V, F):
        self.V = np.array(V, float); n = len(F)
        self.F = np.zeros((n + 1024, 3), np.int64); self.F[:n] = F; self.nf = n
        self.vivo = np.zeros(len(self.F), bool); self.vivo[:n] = True
        o = np.argsort(F.ravel(), kind='stable'); self._fo = o // 3
        self._ptr = np.r_[0, np.cumsum(np.bincount(F.ravel(), minlength=len(V)))]
        self._vf = {}; self.vmorto = np.zeros(len(V), bool); self.motivi = {}

    def vf(self, v):
        s = self._vf.get(v)
        if s is None:
            s = set(self._fo[self._ptr[v]:self._ptr[v + 1]].tolist()); self._vf[v] = s
        return s

    def nbr(self, v):
        out = set()
        for f in self.vf(v): out.update(self.F[f].tolist())
        out.discard(v); return out

    def normale(self, tri, P=None):
        a, b, c = (self.V[tri[0]], self.V[tri[1]], self.V[tri[2]]) if P is None else P
        return np.cross(b - a, c - a)

    # collasso dello spigolo (a,b) nel punto medio, con condizione di link e senza ribaltare facce
    def collassa(self, a, b, hlib=0.0):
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
        for p in (0.5 * (self.V[a] + self.V[b]), self.V[a].copy(), self.V[b].copy()):     # punto medio, poi gli estremi
            ok = True
            for f in intorno:
                tri = self.F[f]; P = [p if x in (a, b) else self.V[x] for x in tri]
                n0 = self.normale(tri); n1 = self.normale(tri, P)
                if np.dot(n0, n1) <= 0 and np.linalg.norm(n0) > 1e-12 and _h(self.V[tri.tolist()]) >= hlib: ok = False; break
            if ok: break
        if not ok: return False
        self.V[a] = p
        for f in ef:
            for x in self.F[f]: self.vf(int(x)).discard(f)
            self.vivo[f] = False
        for f in list(self.vf(b)):
            tri = self.F[f]; tri[tri == b] = a; self.vf(a).add(f)
        self._vf[b] = set(); self.vmorto[b] = True
        return True

    # flip dello spigolo piu' lungo di un triangolo cap (il vertice opposto sta quasi sullo spigolo)
    def flip(self, f, hmin):
        tri = self.F[f].tolist(); P = self.V[tri]
        L = [np.linalg.norm(P[(k + 1) % 3] - P[k]) for k in range(3)]; k = int(np.argmax(L))
        a, b, c = tri[k], tri[(k + 1) % 3], tri[(k + 2) % 3]
        ef = self.vf(a) & self.vf(b)
        if len(ef) != 2: return False
        g = (ef - {f}).pop(); tg = self.F[g].tolist()
        d = [x for x in tg if x not in (a, b)][0]
        i = tg.index(b)
        if tg[(i + 1) % 3] != a or d == c or d in self.nbr(c): return False
        ng = self.normale(tg)
        n1 = self.normale((a, d, c)); n2 = self.normale((d, b, c))
        if np.dot(n1, ng) <= 0 or np.dot(n2, ng) <= 0: return False
        hh = lambda t: _h(self.V[list(t)])
        if min(hh((a, d, c)), hh((d, b, c))) <= min(hh(tri), hh(tg)): return False       # deve migliorare
        self.F[f] = (a, d, c); self.F[g] = (d, b, c)
        self.vf(a).discard(g); self.vf(b).discard(f); self.vf(c).add(g); self.vf(d).add(f)
        return True

    def nv(self, v):
        n = np.zeros(3)
        for f in self.vf(v): n += self.normale(self.F[f])
        return n / max(np.linalg.norm(n), 1e-15)

    # due vertici vicini non collegati (punto di contatto fra due fogli): spostati lungo le normali, verso dentro o verso
    # fuori, quello che li allontana di piu', senza ribaltare facce
    def allontana(self, a, b, tol, hmin=0.0012):
        """due vertici piu' vicini di tol (collegati o no): spostati di poco (lungo la loro congiungente, le normali o verso il
        centro del loro intorno) finche' distano >= tol, senza ribaltare facce ne' crearne di degeneri"""
        d0 = np.linalg.norm(self.V[a] - self.V[b])
        dirs = lambda v, w: [self.V[v] - self.V[w], self.nv(v), -self.nv(v), self.V[list(self.nbr(v))].mean(0) - self.V[v]]
        old = {a: self.V[a].copy(), b: self.V[b].copy()}; fs = list(self.vf(a) | self.vf(b))
        n0 = [self.normale(self.F[g]) for g in fs]; h0 = [_h(self.V[self.F[g].tolist()]) for g in fs]
        for k in (1.0, 2.0, 3.0):
            dl = k * (0.55 * (1.05 * tol - d0) + 1e-5); cand = []
            for ua in dirs(a, b):
                for ub in dirs(b, a):
                    ua_, ub_ = ua / max(np.linalg.norm(ua), 1e-15), ub / max(np.linalg.norm(ub), 1e-15)
                    pa, pb = old[a] + dl * ua_, old[b] + dl * ub_
                    if np.linalg.norm(pa - pb) >= tol: cand.append((-np.linalg.norm(pa - pb), pa, pb))
            for _, pa, pb in sorted(cand, key=lambda x: x[0])[::-1]:            # prima lo spostamento che basta
                self.V[a], self.V[b] = pa, pb; ok = True
                for i, g in enumerate(fs):
                    t = self.F[g].tolist(); h1 = _h(self.V[t])
                    if np.dot(n0[i], self.normale(t)) <= 0 or (h1 < hmin and h1 < h0[i]): ok = False; break
                if ok:
                    for v in (a, b):
                        nb = [x for x in self.nbr(v) if x not in (a, b)]
                        if nb and np.linalg.norm(self.V[nb] - self.V[v], axis=1).min() < tol: ok = False
                if ok: return True
                self.V[a], self.V[b] = old[a], old[b]
        return False

    # vertice di valenza 3 (punta di un minuscolo tetraedro): via le sue 3 facce, al loro posto il triangolo del link
    def togli_val3(self, v, vmax=0.01):
        fs = list(self.vf(v))
        if len(fs) != 3 or len(self.nbr(v)) != 3: return False
        ed = {}
        for f in fs:
            t = self.F[f].tolist(); i = t.index(v); ed[t[(i + 1) % 3]] = t[(i + 2) % 3]
        x = next(iter(ed)); y = ed[x]; z = ed.get(y)
        if z is None or ed.get(z) != x: return False
        if (self.vf(x) & self.vf(y) & self.vf(z)): return False                   # il triangolo esiste gia'
        nn = sum(self.normale(self.F[f]) for f in fs); n1 = self.normale((x, y, z))
        tet = abs(np.dot(self.V[v] - self.V[x], n1)) / 6.0
        if np.dot(nn, n1) <= 0 or tet > vmax or _h(self.V[[x, y, z]]) < 0.0012: return False
        for f in fs[1:]:
            for q in self.F[f]: self.vf(int(q)).discard(f)
            self.vivo[f] = False
        f = fs[0]; self.vf(v).discard(f); self.F[f] = (x, y, z)
        for q in (x, y, z): self.vf(q).add(f)
        self._vf[v] = set(); self.vmorto[v] = True
        return True

    # cap irriducibile (aletta sottile, link non valido): uno dei suoi vertici si sposta di 0.0015-0.006 mm nella direzione
    # (via dallo spigolo opposto, normali delle facce vicine) che massimizza l'altezza minima delle facce attorno
    def spingi(self, f, hmin, tol):
        tri = self.F[f].tolist(); best = None
        for v in tri:
            fs = list(self.vf(v)); n0 = [self.normale(self.F[g]) for g in fs]
            hmin0 = min(_h(self.V[self.F[g].tolist()]) for g in fs)
            o = [x for x in tri if x != v]; ab = self.V[o[1]] - self.V[o[0]]
            pr = self.V[o[0]] + np.dot(self.V[v] - self.V[o[0]], ab) / np.dot(ab, ab) * ab
            dirs = [self.V[v] - pr] + [s_ * n for n in n0 for s_ in (1, -1)]
            old = self.V[v].copy(); nb = list(self.nbr(v))
            for u in dirs:
                nu = np.linalg.norm(u)
                if nu < 1e-12: continue
                for st_ in (0.0015, 0.003, 0.006):
                    self.V[v] = old + st_ * u / nu
                    ok = all(np.dot(n0[i], self.normale(self.F[g])) > 0 for i, g in enumerate(fs))
                    if ok and min(np.linalg.norm(self.V[nb] - self.V[v], axis=1)) >= tol:
                        hm = min(_h(self.V[self.F[g].tolist()]) for g in fs)
                        if hm > hmin0 and (best is None or (hm, -st_) > best[0]): best = ((hm, -st_), v, self.V[v].copy())
                    self.V[v] = old
        if best is None or _h(self.V[tri]) >= hmin: return False
        self.V[best[1]] = best[2]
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
        P = self.V[loop]; n = sum(self.normale(self.F[f]) for f in reg); n /= max(np.linalg.norm(n), 1e-15)
        e1 = np.cross(n, [1, 0, 0] if abs(n[0]) < .9 else [0, 1, 0]); e1 /= np.linalg.norm(e1); e2 = np.cross(n, e1)
        Q = np.c_[(P - P.mean(0)) @ e1, (P - P.mean(0)) @ e2]
        if 0.5 * np.sum(Q[:, 0] * np.roll(Q[:, 1], -1) - np.roll(Q[:, 0], -1) * Q[:, 1]) <= 0: return self._no(5)   # deve essere antiorario
        idx = list(range(len(loop))); tris = []
        cr = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
        while len(idx) > 3:
            best = None
            for j in range(len(idx)):
                i0, i1, i2 = idx[j - 1], idx[j], idx[(j + 1) % len(idx)]
                if cr(Q[i0], Q[i1], Q[i2]) <= 1e-14: continue
                if any(cr(Q[i0], Q[i1], Q[m]) >= 0 and cr(Q[i1], Q[i2], Q[m]) >= 0 and cr(Q[i2], Q[i0], Q[m]) >= 0 for m in idx if m not in (i0, i1, i2)): continue
                q = _h(self.V[[loop[i0], loop[i1], loop[i2]]])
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
        for t in nuove:
            for i in range(3):
                e = (min(t[i], t[(i + 1) % 3]), max(t[i], t[(i + 1) % 3]))
                if e in esist and e not in {(min(a, b), max(a, b)) for a, b in lp.items()}: return self._no(8)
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
        return True

    def compatta(self):
        F = self.F[:self.nf][self.vivo[:self.nf]]
        usati = np.unique(F); idx = -np.ones(len(self.V), np.int64); idx[usati] = np.arange(len(usati))
        return self.V[usati].copy(), idx[F]


def _h(P):
    a, b, c = P; ar = 0.5 * np.linalg.norm(np.cross(b - a, c - a))
    return 2 * ar / max(np.linalg.norm(b - a), np.linalg.norm(c - b), np.linalg.norm(a - c), 1e-15)


def pulisci(V, F, tol=0.002, hmin=0.01, giri=80, solo_fallback=0.05, zona=None):
    """Pulizia locale di una mesh chiusa (o zuppa di triangoli), ripetuta fino a zero difetti:
    0. saldatura kd-tree a 1e-6 dei soli vertici di bordo aperto; via facce collassate e doppie;
    1. spigoli < tol: collasso (punto medio o estremi; condizione di link, niente tetraedri, niente ribaltamenti),
       altrimenti i due vertici si allontanano fino a tol;
    2. triangoli cap (altezza < hmin): flip dello spigolo lungo (= split nella proiezione + collasso), punta di valenza 3
       tolta, collasso del lato corto (< solo_fallback), spinta di un vertice di 0.0015-0.006 mm, toppa ri-triangolata,
       collasso permissivo sulle alette a spessore zero;
    3. vertici non collegati piu' vicini di tol (punti di contatto): allontanati lungo congiungente/normali.
    Dopo il primo giro lavora solo attorno ai vertici toccati. Ritorna (V, F, rep) con i numeri finali."""
    t0 = time.time(); V = np.asarray(V, float); F = np.asarray(F, np.int64)
    rep = {'facce_prima': int(len(F)), 'vol_prima': round(volume(V, F), 4)}
    nv = np.int64(len(V))
    # 0. doppi esatti solo sui bordi aperti (zuppa di triangoli). Su una mesh chiusa due vertici coincidenti ma distinti
    #    sono un punto di contatto: saldarli creerebbe un non-manifold, li separa il passo 3.
    es = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    eu, ec = np.unique(es[:, 0] * nv + es[:, 1], return_counts=True)
    bv = np.unique(np.r_[eu[ec == 1] // nv, eu[ec == 1] % nv]); pr = np.zeros((0, 2), np.int64)
    if len(bv): pr = bv[cKDTree(V[bv]).query_pairs(1e-6, output_type='ndarray')]
    if len(pr):
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        _, lab = connected_components(coo_matrix((np.ones(len(pr)), (pr[:, 0], pr[:, 1])), shape=(len(V), len(V))), directed=False)
        _, first = np.unique(lab, return_index=True); F = first[lab][F]
    rep['saldati_esatti'] = int(len(pr))
    ok = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2]); rep['facce_collassate_tolte'] = int((~ok).sum()); F = F[ok]
    sk = np.sort(F, axis=1)
    if nv < 2 ** 20: _, inv, cnt = np.unique((sk[:, 0] * nv + sk[:, 1]) * nv + sk[:, 2], return_inverse=True, return_counts=True)
    else: _, inv, cnt = np.unique(sk, axis=0, return_inverse=True, return_counts=True)
    if (cnt > 1).any(): F = F[cnt[inv.ravel()] == 1]                 # coppie opposte = membrana: via entrambe
    rep['facce_doppie_tolte'] = int((cnt > 1).sum())
    M = _Mesh(V, F); st = {'collassi': 0, 'flip': 0, 'collassi_fallback': 0, 'falliti': 0, 'vicini_non_collegati': 0}
    usati = np.unique(F); tree0 = cKDTree(V[usati])

    def anello(vs, k=2):
        out = set(int(v) for v in vs)
        for _ in range(k):
            nx = set()
            for v in out:
                if not M.vmorto[v]: nx |= M.nbr(v)
            out |= nx
        return out

    toccati = None
    for giro in range(giri):
        if toccati is None: ia = np.nonzero(M.vivo[:M.nf])[0]
        else:
            fs = set()
            for v in toccati: fs |= M.vf(v)
            ia = np.array(sorted(f for f in fs if M.vivo[f]), np.int64)
        if len(ia) == 0: break
        Fv = M.F[ia]; L, ar, hg = metriche(M.V, Fv)
        cnt_ = {'fatti': 0, 'falliti': 0}; nuovi = set()

        def fatto(vs, k=2):
            cnt_['fatti'] += 1; nuovi.update(anello(vs, k))
        # 1. spigoli corti, dal piu' corto
        ks, js = np.nonzero(L < tol)
        if len(ks):
            e = np.sort(np.c_[Fv[ks, js], Fv[ks, (js + 1) % 3]], axis=1); e, iu = np.unique(e, axis=0, return_index=True)
            for a, b in e[np.argsort(L[ks, js][iu])].tolist():
                if M.vmorto[a] or M.vmorto[b] or np.linalg.norm(M.V[a] - M.V[b]) >= tol: continue
                if M.collassa(a, b): st['collassi'] += 1; fatto([a])
                elif M.allontana(a, b, tol): st['allontanati'] = st.get('allontanati', 0) + 1; fatto([a, b])
                else: cnt_['falliti'] += 1
        # 2. triangoli cap
        for f in ia[hg < hmin][np.argsort(hg[hg < hmin])].tolist():
            if not M.vivo[f]: continue
            tri = M.F[f].tolist(); P = M.V[tri]
            if _h(P) >= hmin: continue
            Ls = [np.linalg.norm(P[(k + 1) % 3] - P[k]) for k in range(3)]
            if min(Ls) < tol:                                   # ago: collasso del lato corto
                k = int(np.argmin(Ls))
                if M.collassa(tri[k], tri[(k + 1) % 3]): st['collassi'] += 1; fatto([tri[k]])
                elif M.allontana(tri[k], tri[(k + 1) % 3], tol): st['allontanati'] = st.get('allontanati', 0) + 1; fatto(tri)
                else: cnt_['falliti'] += 1
                continue
            if M.flip(f, hmin): st['flip'] += 1; fatto(tri); continue
            if any(len(M.vf(x)) == 3 and M.togli_val3(x) for x in tri):
                st['punte_val3_tolte'] = st.get('punte_val3_tolte', 0) + 1; fatto([x for x in tri if not M.vmorto[x]]); continue
            for k in np.argsort(Ls).tolist():
                if Ls[k] < solo_fallback and M.collassa(tri[k], tri[(k + 1) % 3]): st['collassi_fallback'] += 1; fatto([tri[k]]); break
            else:
                if M.spingi(f, hmin, tol): st['spinte'] = st.get('spinte', 0) + 1; fatto(tri); continue
                if M.rifai_toppa(f, tol, hmin): st['toppe'] = st.get('toppe', 0) + 1; fatto([x for x in tri if not M.vmorto[x]], 6); continue
                # punta di un'aletta a spessore quasi zero: collasso permesso anche se ribalta facce gia' degeneri
                for k in np.argsort(Ls).tolist():
                    if Ls[k] < solo_fallback and M.collassa(tri[k], tri[(k + 1) % 3], hlib=0.002):
                        st['collassi_alette'] = st.get('collassi_alette', 0) + 1; fatto([tri[k]]); break
                else:
                    cnt_['falliti'] += 1
        # 3. vertici vicini non collegati da uno spigolo
        if toccati is None: pr = usati[tree0.query_pairs(tol, output_type='ndarray')].tolist()
        else:
            tv = np.array([v for v in toccati if not M.vmorto[v]], np.int64); pr = []
            if len(tv):
                for v, lst in zip(tv.tolist(), tree0.query_ball_point(M.V[tv], tol + 0.02)):
                    pr += [(v, int(usati[j])) for j in lst if usati[j] != v]
        for a, b in pr:
            if M.vmorto[a] or M.vmorto[b] or np.linalg.norm(M.V[a] - M.V[b]) >= tol or b in M.nbr(a): continue
            st['vicini_non_collegati'] += 1
            if M.allontana(a, b, tol): st['allontanati'] = st.get('allontanati', 0) + 1; fatto([a, b])
            elif M.togli_val3(a) or M.togli_val3(b):
                st['punte_val3_tolte'] = st.get('punte_val3_tolte', 0) + 1; fatto([x for x in (a, b) if not M.vmorto[x]])
            else: cnt_['falliti'] += 1
        st['falliti'] = cnt_['falliti']
        if cnt_['fatti'] == 0: break
        toccati = {v for v in nuovi if not M.vmorto[v]}
    rep.update(st); rep['giri'] = giro + 1
    if M.motivi: rep['toppa_motivi'] = M.motivi
    V2, F2 = M.compatta()
    rep['facce_dopo'] = int(len(F2)); rep['vol_dopo'] = round(volume(V2, F2), 4); rep['dvol_mm3'] = round(rep['vol_dopo'] - rep['vol_prima'], 4)
    L, ar, hg = metriche(V2, F2)
    rep['h_min'] = float(hg.min()); rep['lato_min'] = float(L.min()); rep['coppie_<tol'] = int(len(cKDTree(V2).query_pairs(tol)))
    if zona is not None:
        V2, F2, rep['autoint'] = sciogli(V2, F2, zona, tol=tol, hmin=hmin)
        L, ar, hg = metriche(V2, F2); rep['h_min'] = float(hg.min()); rep['facce_dopo'] = int(len(F2))
        rep['vol_dopo'] = round(volume(V2, F2), 4); rep['dvol_mm3'] = round(rep['vol_dopo'] - rep['vol_prima'], 4)
    rep['tempo'] = round(time.time() - t0, 2)
    return V2, F2, rep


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
    piu' corto possibile delle facce coinvolte (link, niente ribaltamenti), poi pulisci senza zona. Ritorna (V, F, rep)"""
    rep = {'prima': 0, 'collassi': 0}
    for g in range(giri):
        m = autoint(V, F, zona)
        if g == 0: rep['prima'] = int(m.sum())
        if not m.any(): break
        M = _Mesh(V, F); fatti = 0
        for f in np.nonzero(m)[0].tolist():
            if not M.vivo[f]: continue
            tri = M.F[f].tolist(); P = M.V[tri]; Ls = [np.linalg.norm(P[(k + 1) % 3] - P[k]) for k in range(3)]
            for k in np.argsort(Ls).tolist():
                a, b = tri[k], tri[(k + 1) % 3]
                if not M.vmorto[a] and not M.vmorto[b] and M.collassa(a, b): fatti += 1; break
        rep['collassi'] += fatti
        if fatti == 0:                     # pieghe aggrovigliate (diedri ~180): lisciatura laplaciana dei loro vertici + 1 anello
            V, F = liscia_locale(V, F, np.unique(F[m])); rep['lisciature'] = rep.get('lisciature', 0) + 1
        else: V, F = M.compatta()
        V, F, _ = pulisci(V, F, tol=tol, hmin=hmin)
    rep['dopo'] = int(autoint(V, F, zona).sum()); rep['giri'] = g + 1
    return V, F, rep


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


def zona_lama(Vl, r=1.5):
    """zona entro r mm dai vertici della lama (dove la booleana ha cambiato la mesh)"""
    kd = cKDTree(np.asarray(Vl, float)); return lambda P: kd.query(P, distance_upper_bound=r)[0] < r


# ------------------------------------------------------------------ banco
def taglia(caso, out_dir):
    R = rot_dz(caso['d']); z = np.load(os.path.join(H, 'baseline', caso['nome'], 'lama.npz'))
    lama = (z['V'] @ R, z['F'])                        # lama della baseline (sistema ruotato) -> mondo
    out = separa(caso['V'].astype(float), caso['F'].astype(np.int64), lama, caso['d'], out_dir=out_dir)
    cp = os.path.join(H, 'baseline', caso['nome'], 'cucitura.npy')
    return {'sopra': out['sopra'], 'sotto': out['sotto'], 'cucitura': np.load(cp) @ R if os.path.exists(cp) else None, 'note': out['rep']}
