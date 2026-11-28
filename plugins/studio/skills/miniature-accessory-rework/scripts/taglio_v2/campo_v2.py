"""Campo phi v2 per il taglio a bisettore armonico (compito B_campo).
  campo(V, F, side, loops, d, hf=0.3, sformo_gradi=3.0, spess_min=0.8, out_dir=None) -> dict
  viol_colonne(phi, occ) -> colonne con un voxel occupato phi>0 sotto un voxel occupato phi<0 (deve essere 0)
  taglia(caso, out_dir) -> interfaccia del banco (bench.py)
Differenze dallo script della skill (taglio_bisettore_armonico.py, da cui riusa concavita/livewire/anelli_extra/laplace):
- direzione di sfilo d qualsiasi: il campo lavora nel sistema ruotato (d -> +z);
- niente blocchi fissati a +-1 ne' arretramento: proiezione dura di monotonia lungo d su ogni colonna dei voxel validi
  (aria ignorata ma attraversata), allargata a cono per lo sformo; alternata con Laplace (zone attive -> Dirichlet);
- denti: apertura morfologica di ciascun lato vicino al taglio, i lembi sottili passano all'altro lato cambiando phi;
- bozzi: il campo (non la mesh) e' lisciato lontano dalla cucitura e riproiettato."""
import numpy as np, trimesh, time, os, json, importlib.util
import open3d as o3d
from scipy import ndimage
from scipy.spatial import cKDTree
from skimage.measure import marching_cubes

SKILL = 'C:/Users/david/Desktop/coding/claude-skills/plugins/studio/skills/miniature-accessory-rework/scripts/taglio_bisettore_armonico.py'
_sp = importlib.util.spec_from_file_location('taglio_bisettore_armonico', SKILL)
TBA = importlib.util.module_from_spec(_sp); _sp.loader.exec_module(TBA)
concavita, livewire, anelli_extra, laplace, Mf = TBA.concavita, TBA.livewire, TBA.anelli_extra, TBA.laplace, TBA.Mf
T32 = lambda x: o3d.core.Tensor(np.ascontiguousarray(x, np.float32))
WS = 0.6          # sfumato del valore di pelle verso la cucitura (mm)
RN = 4.0          # raggio del tubo fine attorno alla cucitura (mm)
HC = 1.0          # griglia grossa (mm)


def rot_dz(d):
    d = np.asarray(d, float) / np.linalg.norm(d); z = np.array([0, 0, 1.]); v = np.cross(d, z); c = d @ z
    if np.linalg.norm(v) < 1e-9: return np.eye(3) if c > 0 else np.diag([1, -1, -1.])
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]]); return np.eye(3) + K + K @ K / (1 + c)


def _assi(lo, hi, h):
    return [np.arange(lo[i], hi[i] + h, h) for i in range(3)]


def _punti(ax, m):
    i, j, k = np.nonzero(m); return np.c_[ax[0][i], ax[1][j], ax[2][k]]


# ------------------------------------------------------------------ monotonia lungo z (= d) con cono di sformo
def cono_acc(A, k, massimo, carry=None, su=True, perm=None):
    """massimo (o minimo) cumulato lungo z: dal basso (su=True) o dall'alto. Ogni k strati (passaggio z-1 <-> z con
    z % k == 0, uguale nei due versi) il valore portato si allarga di un voxel in pianta (filtro 3x3): cono di sformo.
    perm (bool 3D o None): l'allargamento verso/da (x, y, z) e' permesso solo dove perm e' vero (stessi archi nei due versi)."""
    op = np.maximum if massimo else np.minimum; flt = ndimage.maximum_filter if massimo else ndimage.minimum_filter
    nz = A.shape[2]; out = np.empty_like(A); st = list(range(0, nz, k)); c = carry; X = np.float32(-np.inf if massimo else np.inf)
    for i, s in enumerate(st if su else st[::-1]):
        e = min(s + k, nz); b = A[:, :, s:e]
        acc = op.accumulate(b, axis=2) if su else op.accumulate(b[:, :, ::-1], axis=2)[:, :, ::-1]
        if c is not None:
            if i > 0:
                if perm is None: c = flt(c, size=3, mode='nearest')
                elif su: c = np.where(perm[:, :, s], flt(c, size=3, mode='nearest'), c)
                else: c = op(c, flt(np.where(perm[:, :, e], c, X), size=3, mode='nearest'))
            acc = op(acc, c[:, :, None])
        out[:, :, s:e] = acc; c = acc[:, :, -1] if su else acc[:, :, 0]
    return out


def proietta(phi, valid, hard, k, cu=None, cd=None, perm=None):
    """proiezione dura di monotonia (phi non decrescente lungo z e nel cono) sui voxel validi; l'aria (non valida) e'
    attraversata (-inf nel massimo, +inf nel minimo). I voxel `hard` (pelle) restano fissi; quelli in conflitto con
    la monotonia (pelle a zig-zag) diventano liberi e sono restituiti in `conf`. phi = 0.5*(max dal basso + min dall'alto)."""
    f = phi.astype(np.float32); NI, PI = np.float32(-np.inf), np.float32(np.inf)
    h = hard & valid; conf = np.zeros(phi.shape, bool)
    for _ in range(4):
        Lh = cono_acc(np.where(h, f, NI), k, True, cu, True, perm); Uh = cono_acc(np.where(h, f, PI), k, False, cd, False, perm)
        bad = h & ((Lh > f + 1e-5) | (Uh < f - 1e-5))
        if not bad.any(): break
        h &= ~bad; conf |= bad
    s = valid & ~h; fs = f.copy(); fs[s] = np.clip(f[s], Lh[s], Uh[s]); del Lh, Uh
    M = cono_acc(np.where(valid, fs, NI), k, True, cu, True, perm); B = cono_acc(np.where(valid, fs, PI), k, False, cd, False, perm)
    out = phi.copy(); out[valid] = 0.5 * (M[valid] + B[valid]); out[h] = phi[h]
    return out, conf


def rietichetta(val, hard):
    """etichette della pelle monotone per colonna: in ogni colonna sceglie l'altezza di passaggio -/+ che costa meno
    (somma dei |valori| da cambiare: vicino alla cucitura i valori sfumati costano poco) e cambia segno al resto.
    Ritorna la maschera dei voxel cambiati (pelle a zig-zag lungo d)."""
    h = np.where(hard, val, 0).astype(np.float32); P = np.maximum(h, 0); N = np.maximum(-h, 0)
    A = np.cumsum(P, axis=2) - P; B = np.cumsum(N[:, :, ::-1], axis=2)[:, :, ::-1]
    cost = np.concatenate([A + B, P.sum(2, keepdims=True)], axis=2); del A, B, P, N
    s = np.argmin(cost, axis=2); del cost
    sotto = np.arange(val.shape[2])[None, None, :] < s[:, :, None]
    fl = hard & ((sotto & (val > 0)) | (~sotto & (val < 0))); val[fl] = -val[fl]
    return fl


def cono_senza_conflitti(phi, valid, hard, k, cu, cd, perm, giri=4):
    """toglie il cono di sformo (resta solo la colonna, sformo 0) attorno ai voxel di pelle che lo contraddicono,
    invece di liberare la pelle: la pelle resta +-1 e lo sformo cede solo dove la geometria non lo permette"""
    f = phi.astype(np.float32); h = hard & valid; NI, PI = np.float32(-np.inf), np.float32(np.inf)
    perm = np.ones(phi.shape, bool) if perm is None else perm.copy(); tolti = 0
    for _ in range(giri):
        Lh = cono_acc(np.where(h, f, NI), k, True, cu, True, perm); Uh = cono_acc(np.where(h, f, PI), k, False, cd, False, perm)
        bad = h & ((Lh > f + 1e-5) | (Uh < f - 1e-5)); del Lh, Uh
        if not bad.any(): break
        z = ndimage.maximum_filter(bad, size=(7, 7, min(2 * k + 1, 2 * phi.shape[2] + 1))) & perm; tolti += int(z.sum()); perm &= ~z
    return perm, tolti


def viol_colonne(phi, occ):
    pos = occ & (phi > 0); neg = occ & (phi < 0)
    sotto = np.zeros_like(pos); sotto[:, :, 1:] = np.logical_or.accumulate(pos, axis=2)[:, :, :-1]
    return int((neg & sotto).any(axis=2).sum())


def _interp_sep(C, axc, axf, assi=(0, 1, 2)):
    """trilineare separabile della griglia grossa C (assi axc) sui nodi della griglia fine (assi axf), stessi assi"""
    out = C
    for a in assi:
        x = np.clip((axf[a] - axc[a][0]) / (axc[a][1] - axc[a][0]), 0, len(axc[a]) - 1.000001)
        i0 = np.floor(x).astype(int); w = (x - i0).astype(np.float32)
        sh = [1, 1, 1]; sh[a] = -1; w = w.reshape(sh)
        out = np.take(out, i0, axis=a) * (1 - w) + np.take(out, i0 + 1, axis=a) * w
    return out


def _media_vicini(val, have, target):
    """per ogni voxel target: media dei 6 vicini che hanno un valore (estensione a strati del campo nell'aria)"""
    vv = np.where(have, val, 0).astype(np.float32); hh = have.astype(np.float32); num = np.zeros_like(vv); den = np.zeros_like(vv)
    for a in range(3):
        n = vv.shape[a]; A = [slice(None)] * 3; B = [slice(None)] * 3
        A[a] = slice(1, n); B[a] = slice(0, n - 1); A, B = tuple(A), tuple(B)
        num[A] += vv[B]; den[A] += hh[B]; num[B] += vv[A]; den[B] += hh[A]
    m = target & (den > 0); val[m] = num[m] / den[m]; return m


def _sfera(rv):
    r = int(np.ceil(rv)); g = np.mgrid[-r:r + 1, -r:r + 1, -r:r + 1]; return (g ** 2).sum(0) <= rv * rv + 1e-6


# ------------------------------------------------------------------ campo
def campo(V, F, side, loops, d, hf=0.3, sformo_gradi=3.0, spess_min=0.8, out_dir=None, n_alt=2, sig_bozzi=0.8, cono_lontano=1.5, denti=0, bozzi_da=1.5, bozzi_rampa=2.0, liscia=1.0, banda=1.0, spessore=0.9, spess_da=1.0):
    t0 = time.time(); tempi = {}; rep = {}
    tick = lambda k: tempi.__setitem__(k, round(time.time() - t0, 1))
    R = rot_dz(d); Vr = np.asarray(V, float) @ R.T; F = np.asarray(F, np.int64)
    kcone = max(1, int(round(1 / np.tan(np.radians(sformo_gradi))))) if sformo_gradi > 0 else 10 ** 6
    sc = o3d.t.geometry.RaycastingScene(); sc.add_triangles(T32(Vr), o3d.core.Tensor(F.astype(np.uint32)))
    S = []
    for lp in loops:
        P = Vr[np.r_[lp, lp[:1]]]
        for p, q in zip(P[:-1], P[1:]): S.append(p + (q - p) * np.linspace(0, 1, max(2, int(np.linalg.norm(q - p) / 0.15) + 1))[:-1, None])
    S = np.vstack(S)
    occf = lambda P: sc.compute_occupancy(T32(P)).numpy() > 0.5
    fnr = trimesh.Trimesh(Vr, F, process=False).face_normals
    if liscia > 0:
        # cucitura liscia (integrazione): la cucitura sugli spigoli della mesh fa zig-zag alla scala dei triangoli e la faccia di
        # taglio la copia vicino al bordo (bozzi). Curva lisciata (gauss lungo l'ascissa, sigma `liscia` mm), riportata sulla pelle;
        # entro `banda` mm il valore di pelle e' la distanza con segno dalla curva (sul piano tangente), fuori restano le etichette.
        from scipy.ndimage import gaussian_filter1d
        SL, TL, OL = [], [], []
        for lp in loops:
            Q = Vr[np.r_[lp, lp[:1]]]; sa = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]; t = np.arange(0, sa[-1], 0.1)
            C = np.stack([np.interp(t, sa, Q[:, i]) for i in range(3)], 1)
            if len(C) > 8 * liscia / 0.1: C = gaussian_filter1d(C, liscia / 0.1, axis=0, mode='wrap')
            r = sc.compute_closest_points(T32(C)); C = r['points'].numpy().astype(float); nC = fnr[r['primitive_ids'].numpy()]
            Tg = np.roll(C, -1, 0) - np.roll(C, 1, 0); Tg /= np.maximum(np.linalg.norm(Tg, axis=1, keepdims=True), 1e-9)
            b = np.cross(nC, Tg); b /= np.maximum(np.linalg.norm(b, axis=1, keepdims=True), 1e-9)
            pr = sc.compute_closest_points(T32(np.vstack([C + 0.4 * b, C - 0.4 * b])))['primitive_ids'].numpy(); k = len(C)
            vote = (side[pr[:k]].astype(int) - side[pr[k:]].astype(int)).sum()
            SL.append(C); TL.append(Tg); OL.append(np.full(len(C), 1.0 if vote >= 0 else -1.0))
        SL, TL, OL = np.vstack(SL), np.vstack(TL), np.concatenate(OL); rep['cucitura_liscia'] = {'sigma_mm': liscia, 'banda_mm': banda, 'punti': int(len(SL))}
        S = SL
    ks = cKDTree(S)

    def ghost(P, dist=False):
        r = sc.compute_closest_points(T32(P)); pid = r['primitive_ids'].numpy(); q = r['points'].numpy().astype(float)
        sg = np.where(side[pid], 1.0, -1.0); dq, iq = ks.query(q); v = sg * np.minimum(1, dq / WS)
        if liscia > 0:
            m = dq < banda
            if m.any():
                sd = OL[iq[m]] * np.einsum('ij,ij->i', q[m] - S[iq[m]], np.cross(fnr[pid[m]], TL[iq[m]]))
                ok = ~((np.sign(sd) != sg[m]) & (np.abs(sd) > 0.5 * banda))          # contraddice le etichette lontano dalla curva: etichette
                vm = v[m]; vm[ok] = np.clip(sd[ok] / WS, -1, 1); v[m] = vm
        return (v, dq) if dist else v
    wts = np.ones(3)
    # ---------------- griglia grossa su tutto il modello: Laplace <-> proiezione
    axc = _assi(Vr.min(0) - 2 * HC, Vr.max(0) + 2 * HC, HC); shc = tuple(len(a) for a in axc)
    G = np.stack(np.meshgrid(*axc, indexing='ij'), -1).reshape(-1, 3)
    occ = occf(G).reshape(shc); del G
    shell = ndimage.binary_dilation(occ) & ~occ; validc = occ | shell
    phic = np.zeros(shc); phic[shell] = ghost(_punti(axc, shell)); fl = rietichetta(phic, shell)
    rep['grossa_pelle_rietichettata'] = int(fl.sum())
    phic, info = laplace(occ, phic, wts); act = np.zeros(shc, bool); tick('grossa_laplace')
    for _ in range(n_alt - 1):
        pp, cfc = proietta(phic, validc, shell, kcone); act |= occ & (np.abs(pp - phic) > 1e-4); phic = pp
        phic, info = laplace(occ & ~act, phic, wts)
    phic, cfc = proietta(phic, validc, shell, kcone)
    rep['grossa'] = {'incognite': int(occ.sum()), 'attivi': int(act.sum()), 'conflitti_pelle': int(cfc.sum()), 'viol_colonne': viol_colonne(phic, occ)}
    ii = ndimage.distance_transform_edt(~validc, return_distances=False, return_indices=True); phx = phic[tuple(ii)].astype(np.float32); del ii
    Mc = cono_acc(np.where(validc, phx, -np.inf).astype(np.float32), kcone, True, None, True)
    Bc = cono_acc(np.where(validc, phx, np.inf).astype(np.float32), kcone, False, None, False)
    tick('grossa')
    # ---------------- scatola fine: cucitura +- RN e tutta la superficie phi=0 della griglia grossa
    zc = occ & (ndimage.maximum_filter(np.where(validc, phic, -9), 3) > 0) & (ndimage.minimum_filter(np.where(validc, phic, 9), 3) < 0)
    Pz = _punti(axc, zc); lo = np.minimum(S.min(0) - RN - 1, Pz.min(0) - 3); hi = np.maximum(S.max(0) + RN + 1, Pz.max(0) + 3)
    axf = _assi(lo, hi, hf); shf = tuple(len(a) for a in axf); lo = np.array([a[0] for a in axf])
    # occupazione fine: dove la griglia grossa e' lontana dalla pelle (> 0.95 mm) eredita, altrove chiede a open3d
    ix = [np.clip(np.round((axf[a] - axc[a][0]) / HC).astype(int), 0, shc[a] - 1) for a in range(3)]
    sub = [np.arange(ix[a].min(), ix[a].max() + 1) for a in range(3)]
    Gs = np.stack(np.meshgrid(*[axc[a][sub[a]] for a in range(3)], indexing='ij'), -1).reshape(-1, 3)
    Ds = sc.compute_distance(T32(Gs)).numpy().reshape([len(s) for s in sub]); del Gs
    loc = np.ix_(*[ix[a] - sub[a][0] for a in range(3)])
    unc = Ds[loc] <= 0.95; oc = occ[np.ix_(*ix)].copy(); oc[unc] = occf(_punti(axf, unc)); rep['occ_query'] = int(unc.sum()); del unc
    tick('occ_fine')
    sm = np.ones(shf, bool); si = np.clip(np.round((S - lo) / hf).astype(int), 0, np.array(shf) - 1); sm[si[:, 0], si[:, 1], si[:, 2]] = False
    dSg = (ndimage.distance_transform_edt(sm) * hf).astype(np.float32); del sm
    prof2 = ndimage.binary_erosion(oc, iterations=2, border_value=1)                       # > ~2 voxel dalla pelle
    prof5 = ndimage.binary_erosion(prof2, iterations=max(1, int(round(1.5 / hf)) - 2), border_value=1)   # > ~1.5 mm
    tube = oc & (dSg <= RN)
    sh1 = ndimage.binary_dilation(oc) & ~oc; shall = ndimage.binary_dilation(oc, iterations=3) & ~oc
    bnd = np.ones(shf, bool); bnd[1:-1, 1:-1, 1:-1] = False                 # faccia della scatola: valori della griglia grossa, fissi
    tube &= ~bnd; validp = (oc | sh1) & ~bnd
    val = _interp_sep(np.where(validc, phic, phx).astype(np.float32), axc, axf).astype(np.float32)
    skin_in = oc & ~tube & ~prof5
    vb = val[bnd].copy()
    tick('fine_maschere'); m = sh1 | skin_in; val[m] = ghost(_punti(axf, m)); tick('fine_ghost')
    fl = rietichetta(val, (sh1 | skin_in) & ~bnd); del skin_in
    if fl.any():
        lab, n = ndimage.label(fl, np.ones((3, 3, 3), bool)); idx = np.arange(1, n + 1); nv = ndimage.sum_labels(fl, lab, idx)
        cen = np.array(ndimage.center_of_mass(fl, lab, idx)).reshape(-1, 3); ds = ndimage.minimum(dSg, lab, idx); o = np.argsort(-nv)[:6]
        rep['pelle_zigzag'] = {'voxel': int(fl.sum()), 'gruppi': int(n), 'entro_1mm_cucitura': int(fl[dSg <= 1].sum()), 'oltre_3mm': int(fl[dSg > 3].sum()),
                               'maggiori': [{'voxel': int(nv[i]), 'centro_mondo': np.round((lo + cen[i] * hf) @ R, 1).tolist(), 'dist_cucitura_mm': round(float(ds[i]), 2)} for i in o]}
    else: rep['pelle_zigzag'] = {'voxel': 0}
    # spessore minimo vicino alla cucitura (integrazione): nel tubo lo strato sotto la pelle profondo `spessore` mm, lontano piu' di
    # `spess_da` mm dalla cucitura, prende il segno della pelle piu' vicina ed e' fisso come la pelle. La faccia di taglio non puo'
    # correre a meno di `spessore` mm sotto la pelle (niente lembi, denti e cunei sottili); vicino alla cucitura resta libera.
    spes = np.zeros(shf, bool)
    if spessore > 0:
        dep = ndimage.distance_transform_edt(oc) * hf
        cand = oc & tube & (dep <= spessore + 0.5 * hf) & ~bnd; del dep
        gv, gq = ghost(_punti(axf, cand), dist=True); ok = gq >= spess_da
        spes[cand] = ok; val[spes] = gv[ok]; rep['strato_spessore_voxel'] = int(spes.sum())
    hard_f = sh1 | spes; tick('fine_spessore')
    # riporti della griglia grossa fuori dalla scatola: materiale "+" sotto la scatola, "-" sopra
    kb = int(np.floor((lo[2] - axc[2][0]) / HC)) - 1; kt = int(np.ceil((axf[2][-1] - axc[2][0]) / HC)) + 1
    cu = cd = None
    if kb >= 0:
        c2 = Mc[:, :, kb][np.ix_(ix[0], ix[1])]
        cu = np.where(c2 > 0, c2, -np.inf).astype(np.float32)
    if kt < shc[2]:
        c2 = Bc[:, :, kt][np.ix_(ix[0], ix[1])]
        cd = np.where(c2 < 0, c2, np.inf).astype(np.float32)
    del Mc, Bc
    tick('fine_prep')
    perm = dSg > cono_lontano if cono_lontano > 0 else None          # vicino alla cucitura solo colonne (niente cono)
    if sformo_gradi > 0: perm, rep['cono_tolto_voxel'] = cono_senza_conflitti(val, validp, hard_f, kcone, cu, cd, perm)
    P_ = lambda v: proietta(v, validp, hard_f, kcone, cu, cd, perm)
    act = np.zeros(shf, bool); conf = np.zeros(shf, bool)
    dbg = {} if os.environ.get('CAMPO_DEBUG') else None
    for it in range(n_alt):
        val, info = laplace(tube & ~act & ~spes, val, wts)
        if dbg is not None and it == 0: dbg['lap0'] = val.astype(np.float32)
        pp, cf = P_(val); conf |= cf; act |= oc & (np.abs(pp - val) > 1e-4); val = pp
    rep['fine'] = {'scatola': list(shf), 'tubo': int(tube.sum()), 'attivi': int(act.sum()), 'cg_info': int(info)}
    tick('fine_alternanza')
    # ---------------- bozzi: liscia il campo lontano dalla cucitura, poi riproietta
    if sig_bozzi > 0:
        w = (np.clip((dSg - bozzi_da) / bozzi_rampa, 0, 1) * prof2).astype(np.float32)
        g = ndimage.gaussian_filter(val.astype(np.float32), sig_bozzi / hf, truncate=3.0)
        val = val * (1 - w) + g * w; del g, w
        val, cf = P_(val); conf |= cf
    tick('bozzi')
    # ---------------- denti: lembi sottili di un lato attaccati al taglio passano all'altro lato
    rv = max(spess_min / 2 / hf, 1.42); ball = _sfera(rv); spesso = ndimage.binary_opening(oc, ball, border_value=1)
    riass = 0; st26 = np.ones((3, 3, 3), bool)
    for rd in range(denti):
        pos, neg = oc & (val > 0), oc & (val < 0)
        z0 = (pos & ndimage.binary_dilation(neg)) | (neg & ndimage.binary_dilation(pos))
        near = ndimage.binary_dilation(z0, iterations=int(round(3.0 / hf)))
        nflip = 0
        for lato, altro, sg in ((pos, neg, 1.0), (neg, pos, -1.0)):
            T = lato & ~ndimage.binary_opening(lato, ball, border_value=1) & spesso & near
            if not T.any(): continue
            lab, n = ndimage.label(T, st26); tocca = np.unique(lab[ndimage.binary_dilation(altro) & T])
            T = np.isin(lab, tocca[tocca > 0])
            # solo dove il cambio non rompe la colonna: un '+' che diventa '-' non deve avere '+' sotto, e viceversa
            resto = lato & ~T; blocco = np.zeros_like(T)
            if sg > 0: blocco[:, :, 1:] = np.logical_or.accumulate(resto, axis=2)[:, :, :-1]
            else: blocco[:, :, :-1] = np.logical_or.accumulate(resto[:, :, ::-1], axis=2)[:, :, ::-1][:, :, 1:]
            T &= ~blocco
            if not T.any(): continue
            val[T] = -sg * np.maximum(np.abs(val[T]), 0.05)
            # pelle accanto al lembo: cambia segno se i suoi vicini nel solido sono quasi tutti nel lembo
            fs = sh1 & ndimage.binary_dilation(T) & ~ndimage.binary_dilation(lato & ~T) & (np.sign(val) == sg); val[fs] = -val[fs]
            nflip += int(T.sum())
        riass += nflip
        if nflip == 0: break
        val, cf = P_(val); conf |= cf
    rep['denti_voxel_riassegnati'] = riass
    tick('denti')
    val, cf = P_(val); conf |= cf
    rep['viol_colonne'] = viol_colonne(val, oc)
    # pelle a zig-zag: dove la monotonia non si poteva rispettare
    if conf.any():
        lab, n = ndimage.label(conf, st26); idx = np.arange(1, n + 1)
        nv = ndimage.sum_labels(conf, lab, idx); cen = np.array(ndimage.center_of_mass(conf, lab, idx)).reshape(-1, 3)
        ds = ndimage.minimum(dSg, lab, idx); o = np.argsort(-nv)[:6]
        rep['conflitti_pelle'] = {'voxel': int(conf.sum()), 'gruppi': int(n), 'entro_1mm_cucitura_voxel': int(conf[dSg <= 1.0].sum()),
                                  'oltre_3mm_voxel': int(conf[dSg > 3.0].sum()),
                                  'maggiori': [{'voxel': int(nv[i]), 'centro_mondo': np.round((lo + cen[i] * hf) @ R, 1).tolist(), 'dist_cucitura_mm': round(float(ds[i]), 2)} for i in o]}
    else: rep['conflitti_pelle'] = {'voxel': 0}
    # estende il campo ai due strati esterni del guscio (serve solo perche' la lama esca dal solido)
    have = validp.copy()
    for _ in range(2):
        m = _media_vicini(val, have, shall & ~have); have |= m
    val[bnd] = vb; valid = oc | shall
    z0b = bnd & oc & ((ndimage.maximum_filter(np.where(oc, val, -9), 3) > 0) & (ndimage.minimum_filter(np.where(oc, val, 9), 3) < 0))
    rep['zero_sul_bordo_scatola_voxel'] = int(z0b.sum())
    tick('finale')
    vv, ff, _, _ = marching_cubes(val.astype(np.float32), 0.0, mask=valid)
    vv = lo + vv * hf; me = trimesh.Trimesh(vv, ff, process=True)
    parts = me.split(only_watertight=False); keep = []
    for p in parts:
        if p.area > 5 and ks.query(p.vertices)[0].min() < 1.0: keep.append(p); continue
        bv = np.unique(p.edges[trimesh.grouping.group_rows(p.edges_sorted, require_count=1)])   # pezzi aperti con il bordo dentro il solido:
        if len(bv) and (sc.compute_signed_distance(T32(p.vertices[bv])).numpy() < -0.05).any(): keep.append(p)   # chiudono la lama
    me = trimesh.util.concatenate(keep); me.merge_vertices()
    rep['superficie'] = {'componenti': len(parts), 'tenute': len(keep), 'area_mm2': round(float(me.area), 1)}
    tick('mc'); rep['tempi'] = tempi
    if out_dir: json.dump(rep, open(os.path.join(out_dir, 'campo_rep.json'), 'w'), indent=1)
    if dbg is not None: dbg.update(oc=oc, conf=conf, dSg=dSg, sh1=sh1)
    return {'phi': val.astype(np.float32), 'lo': lo, 'h': hf, 'valid': valid, 'R': R, 'rep': rep, 'lama_ruotata': (me.vertices, me.faces), 'scena': sc, 'dbg': dbg}


# ------------------------------------------------------------------ banco
def taglia(caso, out_dir, kerf=0.06, **kw):
    os.makedirs(out_dir, exist_ok=True); t0 = time.time(); kw = {**json.loads(os.environ.get('CAMPO_KW', '{}')), **kw}
    V, F = caso['V'].astype(float), caso['F'].astype(np.int64); d = np.asarray(caso['d'], float); d /= np.linalg.norm(d)
    tm = trimesh.Trimesh(V, F, process=False); assert tm.is_watertight
    cn = concavita(V, tm); path = livewire(V, tm, cn, caso['S'], caso['L'], lift=d, back=4.0)
    side, extra = anelli_extra(V, F, tm, cn, path); loops = [path] + extra
    if (tm.triangles_center[side] @ d).mean() < (tm.triangles_center[~side] @ d).mean(): side = ~side
    t_cuc = time.time() - t0
    C = campo(V, F, side, loops, d, out_dir=out_dir, **kw); rep = C['rep']; rep['tempi']['cucitura'] = round(t_cuc, 1)
    R = C['R']; lv, lf = C['lama_ruotata']; sc = C['scena']
    me = trimesh.Trimesh(lv @ R, lf, process=False)            # lama nel mondo
    np.savez(os.path.join(out_dir, 'lama.npz'), V=me.vertices, F=me.faces)
    # --- da qui come lo script attuale: bordo della lama, lama ispessita di kerf, booleana, pezzi
    bv = np.unique(me.edges[trimesh.grouping.group_rows(me.edges_sorted, require_count=1)])
    sb = sc.compute_signed_distance(T32(lv[bv])).numpy(); rep['bordo_lama_dentro'] = int((sb < -0.05).sum())
    n = me.vertex_normals; Vt, Vb = me.vertices + n * kerf / 2, me.vertices - n * kerf / 2; nv = len(Vt)
    ed = np.sort(me.edges, axis=1); eu, cnt = np.unique(ed, axis=0, return_counts=True); bset = set(map(tuple, eu[cnt == 1]))
    bd = np.array([e for e in me.edges if (min(e), max(e)) in bset])
    Fl = np.vstack([me.faces, me.faces[:, ::-1] + nv, np.c_[bd[:, 1], bd[:, 0], bd[:, 0] + nv], np.c_[bd[:, 1], bd[:, 0] + nv, bd[:, 1] + nv]])
    lama = Mf(np.vstack([Vt, Vb]), Fl); mo = Mf(V, F)
    res = {'lama': str(lama.status())}
    cut = mo - lama; ps = sorted(cut.decompose(), key=lambda p: -p.volume())
    res['pezzi'] = [round(p.volume(), 2) for p in ps[:6]]; res['n_pezzi'] = len(ps); res['schegge_mm3'] = round(sum(p.volume() for p in ps[2:]), 3)
    if len(ps) < 2: raise RuntimeError('la lama non separa il modello ' + json.dumps(res))
    cen = lambda p: (np.array(p.to_mesh().vert_properties)[:, :3] @ d).mean()
    up, dn = sorted(ps[:2], key=lambda p: -cen(p))
    res['vol'] = [round(up.volume(), 1), round(dn.volume(), 1), round(mo.volume(), 1)]; res['vol_perso'] = round(mo.volume() - up.volume() - dn.volume(), 2)
    out = {}
    for nme, p in (('sopra', up), ('sotto', dn)):
        p = sorted(p.simplify(0.002).decompose(), key=lambda q: -q.volume())[0]
        mm = p.to_mesh(); out[nme] = (np.array(mm.vert_properties)[:, :3].astype(float), np.array(mm.tri_verts).astype(np.int64))
        np.savez(os.path.join(out_dir, nme + '.npz'), V=out[nme][0], F=out[nme][1])
    rep['taglio'] = res; rep['tempi']['totale'] = round(time.time() - t0, 1)
    try:
        import psutil; rep['picco_memoria_gb'] = round(psutil.Process().memory_info().peak_wset / 1e9, 2)
    except Exception: pass
    np.save(os.path.join(out_dir, 'cucitura.npy'), V[path])
    json.dump(rep, open(os.path.join(out_dir, 'rep.json'), 'w'), indent=1, default=str)
    return {'sopra': out['sopra'], 'sotto': out['sotto'], 'cucitura': V[path], 'note': rep}
