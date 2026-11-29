"""Campo phi v2 per il taglio a bisettore armonico (compito B_campo).
  campo(V, F, side, loops, d, hf=0.3, sformo_gradi=3.0, spess_min=0.8, out_dir=None) -> dict
  viol_colonne(phi, occ) -> colonne con un voxel occupato phi>0 sotto un voxel occupato phi<0 (deve essere 0)
  (interfaccia del banco: taglio_v2.taglia)
Differenze dallo script della skill (taglio_bisettore_armonico.py, da cui riusa concavita/livewire/anelli_extra/laplace):
- direzione di sfilo d qualsiasi: il campo lavora nel sistema ruotato (d -> +z);
- niente blocchi fissati a +-1 ne' arretramento: proiezione dura di monotonia lungo d su ogni colonna dei voxel validi
  (aria ignorata ma attraversata), allargata a cono per lo sformo; alternata con Laplace (zone attive -> Dirichlet);
- denti: apertura morfologica di ciascun lato vicino al taglio, i lembi sottili passano all'altro lato cambiando phi;
- bozzi: il campo (non la mesh) e' lisciato lontano dalla cucitura e riproiettato."""
import numpy as np, trimesh, time, os, json
import open3d as o3d
from scipy import ndimage
from scipy.spatial import cKDTree
from skimage.measure import marching_cubes

import base_tba as TBA                                                 # copie locali delle funzioni della skill
concavita, livewire, anelli_extra, Mf = TBA.concavita, TBA.livewire, TBA.anelli_extra, TBA.Mf
from concurrent.futures import ThreadPoolExecutor
from scipy.sparse import coo_matrix, diags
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


def _zt(a):
    return np.ascontiguousarray(np.moveaxis(a, 2, 0))


def _tz(a):
    return np.ascontiguousarray(np.moveaxis(a, 0, 2))


def cono_z(A, k, massimo, carry=None, su=True, perm=None, out=None):
    """come cono_acc, ma su array (z, x, y) contigui e strato per strato (stesso risultato bit per bit, piu' veloce).
    out: buffer di uscita (diverso da A)"""
    op = np.maximum if massimo else np.minimum; flt = ndimage.maximum_filter if massimo else ndimage.minimum_filter
    nz = A.shape[0]; out = np.empty_like(A) if out is None else out; X = np.float32(-np.inf if massimo else np.inf); c = carry
    for z in (range(nz) if su else range(nz - 1, -1, -1)):
        if c is None: out[z] = A[z]
        else:
            if su:
                if z % k == 0 and z > 0: c = flt(c, size=3, mode='nearest') if perm is None else np.where(perm[z], flt(c, size=3, mode='nearest'), c)
            elif (z + 1) % k == 0 and z + 1 < nz:
                c = flt(c, size=3, mode='nearest') if perm is None else op(c, flt(np.where(perm[z + 1], c, X), size=3, mode='nearest'))
            op(A[z], c, out=out[z])
        c = out[z]
    return out


def _coni_pelle(f, hi, fh, k, cu, cd, perm, buf, L, U):
    """coni dal basso (L) e dall'alto (U) dei soli voxel di pelle hi (indici piatti, valori fh)"""
    buf.fill(-np.inf); buf.ravel()[hi] = fh; cono_z(buf, k, True, cu, True, perm, out=L)
    buf.fill(np.inf); buf.ravel()[hi] = fh; cono_z(buf, k, False, cd, False, perm, out=U)
    return (L.ravel()[hi] > fh + 1e-5) | (U.ravel()[hi] < fh - 1e-5)


def proietta_z(phi, valid, hard, k, cu=None, cd=None, perm=None):
    """proietta su array (z, x, y): stesse operazioni elemento per elemento, coni strato per strato; la pelle (pochi voxel)
    e i suoi conflitti per indici, buffer riusati"""
    f = phi if phi.dtype == np.float32 else phi.astype(np.float32); NI, PI = np.float32(-np.inf), np.float32(np.inf)
    hi = np.flatnonzero(hard & valid); fh = f.ravel()[hi]; conf = np.zeros(phi.shape, bool)
    buf = np.empty(phi.shape, np.float32); L = np.empty_like(buf); U = np.empty_like(buf)
    for _ in range(4):
        bad = _coni_pelle(f, hi, fh, k, cu, cd, perm, buf, L, U)
        if not bad.any(): break
        conf.ravel()[hi[bad]] = True; hi = hi[~bad]; fh = fh[~bad]
    h = np.zeros(phi.shape, bool); h.ravel()[hi] = True; s = valid & ~h
    np.clip(f, L, U, out=buf); np.copyto(buf, f, where=~s)                     # buf = fs
    nv = ~valid
    np.copyto(L, buf); np.copyto(L, NI, where=nv); cono_z(L, k, True, cu, True, perm, out=U)          # U = M
    np.copyto(L, buf); np.copyto(L, PI, where=nv); cono_z(L, k, False, cd, False, perm, out=buf)      # buf = B
    with np.errstate(invalid='ignore'):
        U += buf; U *= np.float32(0.5)
    s &= valid
    return np.where(s, U, phi), conf


def cono_senza_conflitti_z(phi, valid, hard, k, cu, cd, perm, giri=4):
    """cono_senza_conflitti su array (z, x, y); filtro dei conflitti sulla loro scatola in pianta piu' margine"""
    f = phi if phi.dtype == np.float32 else phi.astype(np.float32); hi = np.flatnonzero(hard & valid); fh = f.ravel()[hi]
    perm = np.ones(phi.shape, bool) if perm is None else perm.copy(); tolti = 0
    buf = np.empty(phi.shape, np.float32); L = np.empty_like(buf); U = np.empty_like(buf)
    sz = (min(2 * k + 1, 2 * phi.shape[0] + 1), 7, 7)
    for _ in range(giri):
        bad = _coni_pelle(f, hi, fh, k, cu, cd, perm, buf, L, U)
        if not bad.any(): break
        B = np.zeros(phi.shape, bool); B.ravel()[hi[bad]] = True
        bx = list(_scatola(B)); bx[0] = slice(None)
        for a in (1, 2): bx[a] = slice(max(0, bx[a].start - sz[a] // 2 - 1), min(phi.shape[a], bx[a].stop + sz[a] // 2 + 1))
        bx = tuple(bx); z = np.zeros(phi.shape, bool); z[bx] = ndimage.maximum_filter(B[bx], size=sz); z &= perm
        tolti += int(z.sum()); perm &= ~z
    return perm, tolti


def _dist_cucitura(sm, hf, rb, q=3):
    """come (distance_transform_edt(sm) * hf).astype(float32), esatto entro rb voxel dai voxel falsi di sm (la cucitura),
    inf piu' lontano. Calcolato con un kd-tree solo sui voxel candidati (reticolo di passo q voxel). Ritorna anche la funzione
    per la distanza esatta di voxel qualsiasi (indici piatti)."""
    sh = sm.shape; seeds = np.argwhere(~sm).astype(float); kt = cKDTree(seeds)
    na = [np.arange(0, n + q, q) for n in sh]
    Ln = np.stack(np.meshgrid(*na, indexing='ij'), -1).reshape(-1, 3).astype(float)
    dl = kt.query(Ln, distance_upper_bound=rb + 0.87 * q + 1, workers=-1)[0].reshape([len(a) for a in na])
    ci = [np.round(np.arange(n) / q).astype(int) for n in sh]
    cand = (dl <= rb + 0.87 * q + 0.5)[np.ix_(*ci)]
    out = np.full(sh, np.inf, np.float32); ii = np.nonzero(cand)
    out[ii] = (kt.query(np.stack(ii, 1).astype(float), workers=-1)[0] * hf).astype(np.float32)
    es = lambda fl: (kt.query(np.stack(np.unravel_index(fl, sh), 1).astype(float), workers=-1)[0] * hf).astype(np.float32)
    return out, es


def _scatola(m):
    """slice della scatola dei voxel veri di m"""
    out = []
    for a in range(3):
        nz = np.flatnonzero(m.any(axis=tuple(j for j in range(3) if j != a))); out.append(slice(int(nz[0]), int(nz[-1]) + 1))
    return tuple(out)


def _vic6(fl, sh):
    """6 vicini di voxel (indici piatti): lista di (indici piatti, dentro la griglia)"""
    c = np.unravel_index(fl, sh); st = [sh[1] * sh[2], sh[2], 1]; out = []
    for a in range(3):
        for s_ in (-1, 1):
            ok = (c[a] + s_ >= 0) & (c[a] + s_ < sh[a]); out.append((np.where(ok, fl + s_ * st[a], 0), ok))
    return out


_NT = max(1, min(8, (os.cpu_count() or 2)))
_EX = [None]


def _pool():
    if _EX[0] is None: _EX[0] = ThreadPoolExecutor(_NT)
    return _EX[0]


def _cg_esatto(A, b, x0, minv, rtol=1e-6, maxiter=4000):
    """= scipy.sparse.linalg.cg(A, b, x0, M=diags(minv), rtol, maxiter) operazione per operazione (stessi arrotondamenti):
    prodotto matrice-vettore e aggiornamenti elemento per elemento divisi a blocchi di righe su piu' thread; prodotti scalari
    e norme interi (np.dot / np.linalg.norm come in scipy)"""
    n = len(b); bn = np.linalg.norm(b)
    if bn == 0: return b.copy(), 0
    atol = rtol * bn; nb = _NT if n > 200000 else 1
    cuts = np.linspace(0, n, nb + 1).astype(int); R = [slice(cuts[i], cuts[i + 1]) for i in range(nb)]
    Ab = [A[s] for s in R] if nb > 1 else [A]; ex = _pool()
    run = (lambda f: list(ex.map(f, range(nb)))) if nb > 1 else (lambda f: f(0))
    x = np.array(x0, float, copy=True)
    if x.any(): r = b - A @ x
    else: r = b.copy()
    z = np.empty(n); p = np.empty(n); q = np.empty(n); t = np.empty(n); st = {}
    for it in range(maxiter):
        if np.linalg.norm(r) < atol: return x, 0
        if it == 0: np.multiply(minv, r, out=z)
        rho = np.dot(r, z)
        if it > 0:
            be = rho / st['rho']
            def f2(i):
                s = R[i]; p[s] *= be; p[s] += z[s]
            run(f2)
        else: p[:] = z
        def f3(i):
            s = R[i]; q[s] = Ab[i] @ p
        run(f3); al = rho / np.dot(p, q)
        def f4(i):
            s = R[i]; np.multiply(al, p[s], out=t[s]); x[s] += t[s]; np.multiply(al, q[s], out=t[s]); r[s] -= t[s]; np.multiply(minv[s], r[s], out=z[s])
        run(f4); st['rho'] = rho
    return x, maxiter


def laplace(unk, val, wts):
    """= base_tba.laplace (stesso sistema, stesso cg), assemblato sulla scatola delle incognite + 1 e cg a thread"""
    if not unk.any():
        return val.copy(), 0
    bx = []
    for a in range(3):
        nz = np.flatnonzero(unk.any(axis=tuple(j for j in range(3) if j != a)))
        bx.append(slice(max(0, int(nz[0]) - 1), min(unk.shape[a], int(nz[-1]) + 2)))
    bx = tuple(bx); u = unk[bx]; v = val[bx]
    n = int(u.sum()); idx = np.full(u.shape, -1, np.int64); idx[u] = np.arange(n)
    pi = np.pad(idx, 1, constant_values=-1); pv = np.pad(v, 1, mode='edge'); sl = [slice(1, -1)] * 3
    rows, cols, dat = [], [], []; diag = np.zeros(n); b = np.zeros(n); me = idx[u]
    for ax in range(3):
        for sh in (0, 2):
            s2 = list(sl); s2[ax] = slice(sh, pi.shape[ax] - 2 + sh)
            j = pi[tuple(s2)][u]; vv = pv[tuple(s2)][u]; w = wts[ax]; diag += w; inn = j >= 0
            rows.append(me[inn]); cols.append(j[inn]); dat.append(np.full(inn.sum(), -w)); b[me[~inn]] += w * vv[~inn]
    A = (coo_matrix((np.concatenate(dat), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)) + diags(diag)).tocsr()
    M = diags(1 / diag); minv = M.diagonal()
    x, info = _cg_esatto(A, b, v[u].astype(float), minv)
    out = val.copy(); ob = out[bx]; ob[u] = x; return out, info


def laplace_amg(unk, val, wts, x0=None):
    """come base_tba.laplace (stesso sistema, stessa tolleranza rtol 1e-6 del cg), precondizionato con aggregazione
    algebrica di pyamg (senza lisciatura di P: preparazione ~0.2 s). x0: stima iniziale (default val[unk]).
    Senza pyamg ricade su base_tba.laplace."""
    try: import pyamg
    except ImportError: return laplace(unk, val, wts)
    from scipy.sparse import coo_matrix, diags
    from scipy.sparse.linalg import cg
    n = int(unk.sum()); idx = np.full(unk.shape, -1, np.int64); idx[unk] = np.arange(n)
    pi = np.pad(idx, 1, constant_values=-1); pv = np.pad(val, 1, mode='edge'); sl = [slice(1, -1)] * 3
    rows, cols, dat = [], [], []; diag = np.zeros(n); b = np.zeros(n); me = idx[unk]
    for ax in range(3):
        for sh in (0, 2):
            s2 = list(sl); s2[ax] = slice(sh, pi.shape[ax] - 2 + sh)
            j = pi[tuple(s2)][unk]; v = pv[tuple(s2)][unk]; w = wts[ax]; diag += w; inn = j >= 0
            rows.append(me[inn]); cols.append(j[inn]); dat.append(np.full(inn.sum(), -w)); b[me[~inn]] += w * v[~inn]
    A = (coo_matrix((np.concatenate(dat), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)) + diags(diag)).tocsr()
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        ml = pyamg.smoothed_aggregation_solver(A, symmetry='symmetric', max_coarse=500, smooth=None, improve_candidates=None)
        x, info = cg(A, b, x0=(val[unk] if x0 is None else x0[unk]).astype(float), M=ml.aspreconditioner(cycle='V'), rtol=1e-6, maxiter=4000)
    out = val.copy(); out[unk] = x; return out, info


def _gruppi(mask, lab, n, dSg, dS_vero=None):
    """come sum_labels / center_of_mass / minimum di ndimage, ma solo sui voxel del gruppo (stesse somme, stesso ordine)"""
    nz = np.flatnonzero(lab); L = lab.ravel()[nz]; w1 = np.ones(len(nz))
    nv = np.bincount(L, w1, minlength=n + 1)[1:]
    co = np.unravel_index(nz, lab.shape)
    cen = np.stack([np.bincount(L, co[a].astype(float), minlength=n + 1)[1:] / nv for a in range(3)], 1)
    o = np.argsort(L, kind='stable'); st = np.r_[0, np.cumsum(np.bincount(L, minlength=n + 1)[1:])[:-1]]
    ds = np.minimum.reduceat(dSg.ravel()[nz[o]], st)
    lon = np.flatnonzero(~np.isfinite(ds))                       # gruppi tutti lontani dalla cucitura: distanza esatta
    if len(lon) and dS_vero is not None:
        Lo = L[o]
        for g in lon: ds[g] = dS_vero(nz[o][Lo == g + 1]).min()
    return nv, cen, ds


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


def _esteso(phic, validc, axc, axf, m0=8):
    """= np.where(validc, phic, phic[indici EDT di ~validc]).astype(float32) sulle celle grosse che _interp_sep legge per axf
    (le altre restano phic): EDT su quella scatola + margine m, con m >= distanza massima trovata (nessuna cella valida fuori
    dalla scatola puo' essere piu' vicina); se non basta il margine raddoppia, fino alla griglia intera"""
    C = phic.astype(np.float32); sh = phic.shape; nb = []
    for a in range(3):
        x = np.clip((axf[a] - axc[a][0]) / (axc[a][1] - axc[a][0]), 0, len(axc[a]) - 1.000001); i0 = np.floor(x).astype(int)
        nb.append((int(i0.min()), int(i0.max()) + 2))
    m = m0
    while True:
        cb = [(max(0, lo_ - m), min(sh[a], hi_ + m)) for a, (lo_, hi_) in enumerate(nb)]
        tutta = all(c0 == 0 and c1 == sh[a] for a, (c0, c1) in enumerate(cb))
        cr = tuple(slice(c0, c1) for c0, c1 in cb); inn = tuple(slice(lo_ - c0, hi_ - c0) for (lo_, hi_), (c0, c1) in zip(nb, cb))
        d, ii = ndimage.distance_transform_edt(~validc[cr], return_distances=True, return_indices=True)
        if tutta or d[inn].max() <= m: break
        m *= 2
    P = phic[cr][tuple(ii)].astype(np.float32); ob = tuple(slice(lo_, hi_) for lo_, hi_ in nb)
    C[ob] = np.where(validc[ob], C[ob], P[inn]); return C


def _media_vicini(val, have, target):
    """per ogni voxel target: media dei 6 vicini che hanno un valore (estensione a strati del campo nell'aria)"""
    # solo sui voxel target, stesse somme nello stesso ordine (asse 0: -1, +1; asse 1; asse 2) in float32
    ti = np.flatnonzero(target); sh = val.shape; vf = val.ravel(); hf = have.ravel(); z32 = np.float32(0)
    num = np.zeros(len(ti), np.float32); den = np.zeros(len(ti), np.float32)
    for q_, ok in _vic6(ti, sh):
        hv = ok & hf[q_]; vv = np.where(hv, vf[q_], z32).astype(np.float32)
        np.add(num, vv, out=num, where=ok); np.add(den, hv.astype(np.float32), out=den, where=ok)
    g = den > 0; m = np.zeros(sh, bool); m.ravel()[ti[g]] = True; vf[ti[g]] = num[g] / den[g]; return m


def _vicino_vuoto(oc, m, r):
    """voxel di m (dentro oc) con un voxel fuori da oc entro distanza r (voxel) nella griglia: uguale a
    m & (distance_transform_edt(oc) <= r), calcolato solo sui voxel di m"""
    R = int(np.floor(r)); g = np.mgrid[-R:R + 1, -R:R + 1, -R:R + 1].reshape(3, -1).T
    d2 = (g ** 2).sum(1); g = g[(d2 > 0) & (np.sqrt(d2) <= r)]
    ocp = np.pad(oc, R, constant_values=True)                    # fuori dalla griglia: non e' vuoto (come l'EDT)
    st = np.array(ocp.strides) // ocp.itemsize; fl = ocp.ravel()
    ii = np.nonzero(m); base = (np.stack(ii, 1) + R) @ st; hit = np.zeros(len(base), bool)
    for off in g @ st: hit |= ~fl[base + off]
    out = np.zeros(oc.shape, bool); out[ii[0][hit], ii[1][hit], ii[2][hit]] = True
    return out & oc


def _sfera(rv):
    r = int(np.ceil(rv)); g = np.mgrid[-r:r + 1, -r:r + 1, -r:r + 1]; return (g ** 2).sum(0) <= rv * rv + 1e-6


# ------------------------------------------------------------------ morfologia booleana per traslazioni (= ndimage, piu' veloce)
def _s(a, s, e):
    return tuple(slice(s, e) if i == a else slice(None) for i in range(3))


def _linea(X, a, er, bv):
    """erosione (er) o dilatazione con il segmento di 3 voxel lungo l'asse a; bv = valore fuori griglia"""
    n = X.shape[a]; op = np.logical_and if er else np.logical_or; o = X.copy()
    if n > 1:
        op(o[_s(a, 1, n)], X[_s(a, 0, n - 1)], out=o[_s(a, 1, n)]); op(o[_s(a, 0, n - 1)], X[_s(a, 1, n)], out=o[_s(a, 0, n - 1)])
    if er and not bv: o[_s(a, 0, 1)] = False; o[_s(a, n - 1, n)] = False
    if not er and bv: o[_s(a, 0, 1)] = True; o[_s(a, n - 1, n)] = True
    return o


def croce(X, er, bv=False, iterazioni=1):
    """= ndimage.binary_erosion (er) / binary_dilation con la croce 6-connessa, border_value bv, iterations"""
    op = np.logical_and if er else np.logical_or; Y = X
    for _ in range(iterazioni):
        o = Y.copy()
        for a in range(3):
            n = Y.shape[a]
            if n > 1:
                op(o[_s(a, 1, n)], Y[_s(a, 0, n - 1)], out=o[_s(a, 1, n)]); op(o[_s(a, 0, n - 1)], Y[_s(a, 1, n)], out=o[_s(a, 0, n - 1)])
            if er and not bv: o[_s(a, 0, 1)] = False; o[_s(a, n - 1, n)] = False
            if not er and bv: o[_s(a, 0, 1)] = True; o[_s(a, n - 1, n)] = True
        Y = o
    return Y


def _s19(X, er, bv):
    """erosione/dilatazione con _sfera(1.42) (19 voxel: 3x3x3 senza gli 8 vertici = unione delle tre lastre 3x3)"""
    Lx, Ly = _linea(X, 0, er, bv), _linea(X, 1, er, bv)
    A = _linea(Lx, 1, er, bv); B = _linea(Lx, 2, er, bv); del Lx; C = _linea(Ly, 2, er, bv); del Ly
    op = np.logical_and if er else np.logical_or; op(A, B, out=A); op(A, C, out=A); return A


def apertura19(X):
    """= ndimage.binary_opening(X, _sfera(1.42), border_value=1)"""
    return _s19(_s19(X, True, True), False, True)


def vicino27(X):
    """= ndimage.maximum_filter(where(X, 1, -9), 3) > 0: qualche voxel di X nel 3x3x3 (fuori griglia ignorato)"""
    return _linea(_linea(_linea(X, 0, False, False), 1, False, False), 2, False, False)


# ------------------------------------------------------------------ campo
def campo(V, F, side, loops, d, hf=0.3, sformo_gradi=3.0, spess_min=0.8, out_dir=None, n_alt=2, sig_bozzi=0.8, cono_lontano=1.5, denti=0, bozzi_da=1.5, bozzi_rampa=2.0, liscia=1.0, banda=1.0, spessore=0.9, spess_da=1.0, lap='cg', fascia=None):
    t0 = time.time(); tempi = {}; rep = {}
    LAP = laplace_amg if lap == 'amg' else laplace          # 'amg' (livello 2): pyamg + stima iniziale dalla pelle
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

    DUB = 1.01 * max(WS, banda if liscia > 0 else 0) + 1e-6          # oltre: v = +-1, fuori banda (risultato identico)

    def ghost(P, dist=False):
        r = sc.compute_closest_points(T32(P)); pid = r['primitive_ids'].numpy(); q = r['points'].numpy().astype(float)
        sg = np.where(side[pid], 1.0, -1.0); dq, iq = ks.query(q, distance_upper_bound=DUB + (spess_da if dist else 0), workers=-1)
        v = sg * np.minimum(1, dq / WS)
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
    shell = croce(occ, False) & ~occ; validc = occ | shell
    phic = np.zeros(shc); phic[shell] = ghost(_punti(axc, shell)); fl = rietichetta(phic, shell)
    rep['grossa_pelle_rietichettata'] = int(fl.sum())
    if lap == 'amg':                                   # stima iniziale: valore della pelle piu' vicina
        ii = ndimage.distance_transform_edt(occ, return_distances=False, return_indices=True)
        phic, info = LAP(occ, phic, wts, x0=phic[tuple(ii)]); del ii
    else: phic, info = laplace(occ, phic, wts)
    act = np.zeros(shc, bool); tick('grossa_laplace')
    vcT, shT = _zt(validc), _zt(shell)

    def PZc(v):                                        # = proietta(v, validc, shell, kcone), su array (z, x, y)
        o, c = proietta_z(_zt(v), vcT, shT, kcone); return _tz(o), _tz(c)
    for _ in range(n_alt - 1):
        pp, cfc = PZc(phic); act |= occ & (np.abs(pp - phic) > 1e-4); phic = pp
        phic, info = LAP(occ & ~act, phic, wts)
    phic, cfc = PZc(phic)
    rep['grossa'] = {'incognite': int(occ.sum()), 'attivi': int(act.sum()), 'conflitti_pelle': int(cfc.sum()), 'viol_colonne': viol_colonne(phic, occ)}
    Mc = cono_acc(np.where(validc, phic, -np.inf).astype(np.float32), kcone, True, None, True)      # (= phx sui validi)
    Bc = cono_acc(np.where(validc, phic, np.inf).astype(np.float32), kcone, False, None, False)
    tick('grossa')
    # ---------------- scatola fine: cucitura +- RN e tutta la superficie phi=0 della griglia grossa
    zc = occ & vicino27(validc & (phic > 0)) & vicino27(validc & (phic < 0))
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
    dSg, dS_es = _dist_cucitura(sm, hf, max(RN, bozzi_da + bozzi_rampa, cono_lontano, 3.0) / hf + 1); del sm
    prof2 = croce(oc, True, True, 2)                       # > ~2 voxel dalla pelle
    prof5 = croce(prof2, True, True, max(1, int(round(1.5 / hf)) - 2))   # > ~1.5 mm
    tube = oc & (dSg <= RN)
    sh1 = croce(oc, False) & ~oc; shall = croce(oc, False, False, 3) & ~oc
    bnd = np.ones(shf, bool); bnd[1:-1, 1:-1, 1:-1] = False                 # faccia della scatola: valori della griglia grossa, fissi
    tube &= ~bnd; validp = (oc | sh1) & ~bnd
    val = _interp_sep(_esteso(phic, validc, axc, axf), axc, axf).astype(np.float32)
    tube_l = tube
    if fascia is not None:                     # livello 2: Laplace fine solo entro +-fascia mm dalla phi=0 grossa, fuori resta l'interpolata
        zf = oc & vicino27(oc & (val > 0)) & vicino27(oc & (val < 0))
        tube_l = tube & croce(zf, False, False, max(1, int(round(fascia / hf)))); rep['fascia'] = {'mm': fascia, 'incognite': int(tube_l.sum())}; del zf
    skin_in = oc & ~tube & ~prof5
    vb = val[bnd].copy()
    tick('fine_maschere'); m = sh1 | skin_in; val[m] = ghost(_punti(axf, m)); tick('fine_ghost')
    fl = rietichetta(val, (sh1 | skin_in) & ~bnd); del skin_in
    if fl.any():
        lab, n = ndimage.label(fl, np.ones((3, 3, 3), bool)); nv, cen, ds = _gruppi(fl, lab, n, dSg, dS_es); o = np.argsort(-nv)[:6]
        rep['pelle_zigzag'] = {'voxel': int(fl.sum()), 'gruppi': int(n), 'entro_1mm_cucitura': int(fl[dSg <= 1].sum()), 'oltre_3mm': int(fl[dSg > 3].sum()),
                               'maggiori': [{'voxel': int(nv[i]), 'centro_mondo': np.round((lo + cen[i] * hf) @ R, 1).tolist(), 'dist_cucitura_mm': round(float(ds[i]), 2)} for i in o]}
    else: rep['pelle_zigzag'] = {'voxel': 0}
    # spessore minimo vicino alla cucitura (integrazione): nel tubo lo strato sotto la pelle profondo `spessore` mm, lontano piu' di
    # `spess_da` mm dalla cucitura, prende il segno della pelle piu' vicina ed e' fisso come la pelle. La faccia di taglio non puo'
    # correre a meno di `spessore` mm sotto la pelle (niente lembi, denti e cunei sottili); vicino alla cucitura resta libera.
    spes = np.zeros(shf, bool)
    if spessore > 0:
        cand = _vicino_vuoto(oc, tube & ~bnd, (spessore + 0.5 * hf) / hf)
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
    vpT, hfT = _zt(validp), _zt(hard_f); permT = None if perm is None else _zt(perm)
    if sformo_gradi > 0: permT, rep['cono_tolto_voxel'] = cono_senza_conflitti_z(_zt(val), vpT, hfT, kcone, cu, cd, permT)
    del perm

    def P_(v):
        o, c = proietta_z(_zt(v), vpT, hfT, kcone, cu, cd, permT); return _tz(o), _tz(c)
    act = np.zeros(shf, bool); conf = np.zeros(shf, bool)
    dbg = {} if os.environ.get('CAMPO_DEBUG') else None
    for it in range(n_alt):
        val, info = LAP(tube_l & ~act & ~spes, val, wts)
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
    rv = max(spess_min / 2 / hf, 1.42); ball = _sfera(rv); spesso = apertura19(oc) if ball.sum() == 19 else ndimage.binary_opening(oc, ball, border_value=1)
    riass = 0; st26 = np.ones((3, 3, 3), bool)
    for rd in range(denti):
        pos, neg = oc & (val > 0), oc & (val < 0)
        z0 = (pos & croce(neg, False)) | (neg & croce(pos, False))
        near = ndimage.distance_transform_cdt(~z0, metric='taxicab') <= int(round(3.0 / hf))   # = binary_dilation(z0, iterations=..)
        nflip = 0
        for lato, altro, sg in ((pos, neg, 1.0), (neg, pos, -1.0)):
            T = lato & ~(apertura19(lato) if ball.sum() == 19 else ndimage.binary_opening(lato, ball, border_value=1)) & spesso & near
            if not T.any(): continue
            # (= label(T); componenti di T che toccano 'altro' con la croce 6-connessa), calcolato sulla scatola di T
            bx = _scatola(T)
            lab, n = ndimage.label(T[bx], st26); lab_ = np.zeros(T.shape, lab.dtype); lab_[bx] = lab; lab = lab_; del lab_
            tf = np.flatnonzero(T); tc = np.zeros(len(tf), bool); af = altro.ravel()
            for q_, ok in _vic6(tf, T.shape): tc |= ok & af[q_]
            keep = np.zeros(n + 1, bool); keep[lab.ravel()[tf[tc]]] = True; keep[0] = False
            T = np.zeros(T.shape, bool); T.ravel()[tf[keep[lab.ravel()[tf]]]] = True; del lab
            # solo dove il cambio non rompe la colonna: un '+' che diventa '-' non deve avere '+' sotto, e viceversa
            resto = lato & ~T; blocco = np.zeros_like(T)
            if sg > 0: blocco[:, :, 1:] = np.logical_or.accumulate(resto, axis=2)[:, :, :-1]
            else: blocco[:, :, :-1] = np.logical_or.accumulate(resto[:, :, ::-1], axis=2)[:, :, ::-1][:, :, 1:]
            T &= ~blocco
            if not T.any(): continue
            val[T] = -sg * np.maximum(np.abs(val[T]), 0.05)
            # pelle accanto al lembo: cambia segno se i suoi vicini nel solido sono quasi tutti nel lembo
            # (= sh1 & dilation(T) & ~dilation(lato & ~T) & segno sg), solo sui vicini di T
            tf = np.flatnonzero(T); sh_ = T.shape; cf_ = np.unique(np.concatenate([q_[ok] for q_, ok in _vic6(tf, sh_)] + [tf]))
            vf = val.ravel(); cf_ = cf_[sh1.ravel()[cf_] & (np.sign(vf[cf_]) == sg)]
            lf, Tf = lato.ravel(), T.ravel(); bad_ = np.zeros(len(cf_), bool)
            for q_, ok in _vic6(cf_, sh_): bad_ |= ok & lf[q_] & ~Tf[q_]
            cf_ = cf_[~bad_]; vf[cf_] = -vf[cf_]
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
        lab, n = ndimage.label(conf, st26); nv, cen, ds = _gruppi(conf, lab, n, dSg, dS_es); o = np.argsort(-nv)[:6]
        rep['conflitti_pelle'] = {'voxel': int(conf.sum()), 'gruppi': int(n), 'entro_1mm_cucitura_voxel': int(conf[dSg <= 1.0].sum()),
                                  'oltre_3mm_voxel': int(conf[dSg > 3.0].sum()),
                                  'maggiori': [{'voxel': int(nv[i]), 'centro_mondo': np.round((lo + cen[i] * hf) @ R, 1).tolist(), 'dist_cucitura_mm': round(float(ds[i]), 2)} for i in o]}
    else: rep['conflitti_pelle'] = {'voxel': 0}
    # estende il campo ai due strati esterni del guscio (serve solo perche' la lama esca dal solido)
    have = validp.copy()
    for _ in range(2):
        m = _media_vicini(val, have, shall & ~have); have |= m
    val[bnd] = vb; valid = oc | shall
    z0b = bnd & oc & vicino27(oc & (val > 0)) & vicino27(oc & (val < 0))
    rep['zero_sul_bordo_scatola_voxel'] = int(z0b.sum())
    tick('finale')
    vv, ff, _, _ = marching_cubes(val.astype(np.float32), 0.0, mask=valid)
    vv = lo + vv * hf; me = trimesh.Trimesh(vv, ff, process=True)
    parts = me.split(only_watertight=False); keep = []
    for p in parts:
        if p.area > 5 and (ks.query(p.vertices, distance_upper_bound=1.0, workers=-1)[0] < 1.0).any(): keep.append(p); continue
        bv = np.unique(p.edges[trimesh.grouping.group_rows(p.edges_sorted, require_count=1)])   # pezzi aperti con il bordo dentro il solido:
        if len(bv) and (sc.compute_signed_distance(T32(p.vertices[bv])).numpy() < -0.05).any(): keep.append(p)   # chiudono la lama
    me = trimesh.util.concatenate(keep); me.merge_vertices()
    rep['superficie'] = {'componenti': len(parts), 'tenute': len(keep), 'area_mm2': round(float(me.area), 1)}
    tick('mc'); rep['tempi'] = tempi
    if out_dir: json.dump(rep, open(os.path.join(out_dir, 'campo_rep.json'), 'w'), indent=1)
    if dbg is not None: dbg.update(oc=oc, conf=conf, dSg=dSg, sh1=sh1)
    return {'phi': val.astype(np.float32), 'lo': lo, 'h': hf, 'valid': valid, 'R': R, 'rep': rep, 'lama_ruotata': (me.vertices, me.faces), 'scena': sc, 'dbg': dbg}


