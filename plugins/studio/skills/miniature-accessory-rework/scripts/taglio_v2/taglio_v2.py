"""Taglio v2: unico punto d'ingresso (regia). Ogni passo e' un modulo importato.
  python taglio_v2.py caso.npz out_dir                     anteprima: controllo dell'ingresso, cucitura, out/anteprima.png, numeri
  python taglio_v2.py caso.npz out_dir --taglia [--approvo] [--perni] [--gioco 0.06] [--sformo 3] [--anteprima-lama]
caso.npz: V, F (mm), S, L (tratti della linea dell'utente), d (sfilo, sopra = verso +d), auto (1 = senza linea: S e' un indizio).

Catena
 0. controlla_ingresso: isole, chiusura, gusci sovrapposti. Isole < 1 mm3 tolte e riportate a parte; isole grandi, gusci
    sovrapposti o mesh aperta: stop (codice 7) con la causa ("unire i gusci prima").
 1. cucitura_v2.trova_cucitura -> path, extra, side, d, rep           (sfilabile lungo d, segue i solchi)
 2. cucitura_v2.anteprima -> out/anteprima.png: rosso = cucitura, verde = linea dell'utente, arancio = tratti spostati dal
    disegno, magenta = lembi previsti (pelle che restera' sotto 0.9 mm). Senza --taglia lo script SI FERMA QUI.
    --taglia riusa out/cucitura.npz della stessa anteprima (stesso hash dell'ingresso), non la ricalcola; se l'anteprima ha
    voci "DA APPROVARE" serve anche --approvo (codice 6 altrimenti).
 3. campo_v2.campo -> phi. Cancello: viol_colonne = 0, altrimenti stop (codice 3).
 4. separa_v2.lama_da_campo -> separa -> pulisci (aghi < 0.01 mm e autointersezioni vicino al taglio sciolti).
 5. --perni: perni_v2.aggiungi, poi di nuovo separa_v2.pulisci.
 6. cancello finale a due livelli (misure del banco sui pezzi):
    BLOCCANTI: interferenza, sovrapposizione, igiene (non-manifold, degeneri, doppi, aghi < 0.005, autointersezioni nuove),
    isole, denti, volume perso, pareti sottili (regola unica sotto). Se uno fallisce i pezzi vanno in out/scartati/, codice 2.
    AVVISI: bozzi (oltre 2 mm dal bordo) e tempo. I pezzi sono consegnati con la riga AVVISI.
taglia(caso, out_dir) e' l'interfaccia del banco (bench.py): ritorna i pezzi anche se il cancello non passa (note['cancello'])."""
import numpy as np, os, sys, json, time, shutil, hashlib
H = os.path.dirname(os.path.abspath(__file__))
if H not in sys.path: sys.path.insert(0, H)
import cucitura_v2 as CU, campo_v2 as CA, separa_v2 as SE, perni_v2 as PE, misure as BE, cancello_v3 as CV   # noqa: E402
# cancello: cancello_v3 (stesse misure di misure.py, piu' veloce, in thread); CANCELLO=misure torna alle misure originali (confronto)
CANCELLO = os.environ.get('CANCELLO', 'v3')

# pareti sottili (< 0.8 mm entro 4 mm dal taglio, taglio + pelle nuova): una regola per tutti i casi.
#  densita' = area sottile / lunghezza della cucitura <= SOTT_DENS (mm2 per mm: una fascia media larga 0.12 mm lungo il bordo,
#  cioe' la punta del cuneo dove taglio e pelle si incontrano); ogni regione <= REG_AREA mm2 e <= REG_LUNG mm.
#  Valori = massimo misurato fuori dai tratti da approvare x 1.2 (rumore di griglia). Una regione piu' grande passa solo se sta
#  in un tratto "DA APPROVARE" (spostato o lembo previsto, entro APPROVA_R mm) e il taglio e' stato lanciato con --approvo.
SOTT_DENS, REG_AREA, REG_LUNG, APPROVA_R = 0.12, 5.0, 10.0, 4.0
INTERF_MAX, SFIL_MAX = 0.05, 0.5
BOZZI_MAX, BOZZI_P95 = 0.6, 0.20            # AVVISO, misurati oltre 2 mm dal bordo (soglia da decidere con l'utente)
TEMPO_AVVISO = 60.0                         # s, AVVISO (dipende dalla macchina)
SCARTO_MEDIO, SCARTO_MAX, CONCAV_TOLL = 1.2, float(os.environ.get("TAGLIO_SCARTO_MAX", 4.0)), 0.03
AUTO_CONCAV, AUTO_SEZ = 0.20, 1.15
PARETE_PERNI = 1.2
ISOLA_MAX = 1.0                             # mm3: isole dell'ingresso sotto questo volume si tolgono (riportate), sopra = stop


class Stop(RuntimeError):
    def __init__(self, msg, codice): super().__init__(msg); self.codice = codice


def _salva(out_dir, pezzi, sotto_dir=''):
    import trimesh
    od = os.path.join(out_dir, sotto_dir); os.makedirs(od, exist_ok=True)
    for k in ('sopra', 'sotto'):
        V, F = pezzi[k]; np.savez(os.path.join(od, k + '.npz'), V=V, F=F)
        trimesh.Trimesh(V, F, process=False).export(os.path.join(od, k + '.stl'))
    return od


def togli_frammenti(V, F, vmax=1e-3):
    """componenti (per indici) con volume < vmax mm3 accanto al pezzo principale: gusci a volume zero lasciati dalle booleane
    dei perni. Si tolgono interi (la topologia del resto non cambia) e si riportano."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    V = np.asarray(V, float); F = np.asarray(F, np.int64); nf = len(F)
    r = np.repeat(np.arange(nf), 3); A = coo_matrix((np.ones(3 * nf), (r, F.ravel())), shape=(nf, len(V)))
    n, lab = connected_components(A @ A.T, directed=False)
    if n == 1: return V, F, {'tolti': 0}
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]; vol = np.bincount(lab, weights=np.einsum('ij,ij->i', a, np.cross(b, c)) / 6.0, minlength=n)
    tieni = np.abs(vol) >= vmax; tieni[np.argmax(np.abs(vol))] = True
    Fk = F[tieni[lab]]; u, inv = np.unique(Fk, return_inverse=True)
    return V[u], inv.reshape(-1, 3), {'tolti': int((~tieni).sum()), 'volume_tolto_mm3': round(float(np.abs(vol[~tieni]).sum()), 5)}


def hash_caso(caso):
    h = hashlib.sha1()
    for k in ('V', 'F', 'S', 'L', 'd', 'auto'):
        if k in caso: h.update(k.encode()); h.update(np.ascontiguousarray(np.asarray(caso[k])).tobytes())
    return h.hexdigest()[:16]


def controlla_ingresso(caso):
    """prima della cucitura: isole (componenti dopo saldatura a 0.001 mm), chiusura, gusci sovrapposti.
    Isole < ISOLA_MAX mm3 tolte da caso['V'/'F'] e riportate (non sono lamelle del taglio). Stop 7 con la causa per: mesh aperta,
    gusci sovrapposti, isole staccate grandi. Cavita' interne (volume negativo, dentro il corpo) tenute."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    V = np.asarray(caso['V'], float); F = np.asarray(caso['F'], np.int64); nf = len(F); rep = {'facce': int(nf)}
    _, inv = np.unique(np.round(V / 0.001).astype(np.int64), axis=0, return_inverse=True); inv = inv.ravel(); nw = int(inv.max()) + 1
    Fw = inv[F]; r = np.repeat(np.arange(nf), 3)
    G = coo_matrix((np.ones(3 * nf), (r, nf + Fw.ravel())), shape=(nf + nw, nf + nw))
    n, lab = connected_components(G, directed=False); lab = lab[:nf]; _, lab = np.unique(lab, return_inverse=True); n = int(lab.max()) + 1
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]; vol = np.bincount(lab, weights=np.einsum('ij,ij->i', a, np.cross(b, c)) / 6.0, minlength=n)
    cen = np.stack([np.bincount(lab, weights=V[F].mean(1)[:, i], minlength=n) / np.bincount(lab, minlength=n) for i in range(3)], 1)
    rep['isole'] = n; main = int(np.argmax(np.abs(vol))); tieni = np.ones(n, bool)
    picc = [i for i in range(n) if i != main and abs(vol[i]) < ISOLA_MAX]
    if picc:
        tieni[picc] = False
        rep['isole_originale_tolte'] = {'n': len(picc), 'mm3': round(float(np.abs(vol[picc]).sum()), 3),
                                        'centri': [np.round(cen[i], 1).tolist() for i in sorted(picc, key=lambda i: -abs(vol[i]))[:5]]}
    grandi = [i for i in range(n) if tieni[i] and i != main]
    k = tieni[lab]; Fk = Fw[k]
    e = np.sort(np.concatenate([Fk[:, [0, 1]], Fk[:, [1, 2]], Fk[:, [2, 0]]]), axis=1); _, cnt = np.unique(e[:, 0] * nw + e[:, 1], return_counts=True)
    e0 = np.sort(np.concatenate([F[k][:, [0, 1]], F[k][:, [1, 2]], F[k][:, [2, 0]]]), axis=1); _, c0 = np.unique(e0[:, 0] * len(V) + e0[:, 1], return_counts=True)
    rep['non_manifold'] = int((cnt != 2).sum()); rep['non_manifold_per_indici'] = int((c0 != 2).sum())
    if rep['non_manifold'] and rep['non_manifold_per_indici']:
        raise Stop('ingresso: mesh aperta (%d spigoli non-manifold). Pulirla prima con mesh-hygiene (scripts/mesh_clean.py)' % rep['non_manifold'], 7)
    cav = []
    for i in grandi:
        if vol[i] < 0: cav.append(i); continue
        Mi = BE.Mf(V, F[lab == i]); Mm = BE.Mf(V, F[lab == main]); com = (Mi ^ Mm).volume()
        if com > 1e-3:
            raise Stop('ingresso: gusci sovrapposti, %.1f mm3 in comune attorno a %s (guscio di %.1f mm3). Unire i gusci prima '
                       '(unione booleana, poi mesh-hygiene) e rifare il caso' % (com, np.round(cen[i], 1).tolist(), vol[i]), 7)
        raise Stop('ingresso: isola staccata di %.1f mm3 attorno a %s: il taglio la lascerebbe come terzo pezzo. Unirla al corpo o '
                   'toglierla prima' % (vol[i], np.round(cen[i], 1).tolist()), 7)
    if cav: rep['cavita_interne'] = len(cav)
    if not k.all():
        u, ii = np.unique(F[k], return_inverse=True); caso['V'] = V[u]; caso['F'] = ii.reshape(-1, 3)
    rep['volume'] = round(float(vol[tieni].sum()), 1)
    return rep


def carica_cucitura(caso, out_dir):
    """--taglia: riusa out/cucitura.npz + cucitura_rep.json dell'anteprima, se l'hash dell'ingresso coincide"""
    p = os.path.join(out_dir, 'cucitura.npz'); pr = os.path.join(out_dir, 'cucitura_rep.json')
    if not (os.path.exists(p) and os.path.exists(pr)): raise Stop('manca l\'anteprima in %s: lanciare prima senza --taglia e controllarla' % out_dir, 8)
    z = np.load(p)
    if 'hash' not in z.files or str(z['hash']) != caso['_hash']:
        raise Stop('l\'anteprima in %s e\' di un altro ingresso (hash diverso): rifare l\'anteprima' % out_dir, 8)
    V, F, _ = CU.salda(caso['V'], caso['F']); el = z['extra_len']; ex = np.split(z['extra'], np.cumsum(el)[:-1]) if len(el) else []
    rep = json.load(open(pr)); rep['riusata'] = p
    return {'path': z['path'], 'extra': [np.asarray(e, np.int64) for e in ex], 'side': z['side'].astype(bool), 'd': z['d'], 'rep': rep, 'V': V, 'F': F,
            '_g': None, 'lembi_facce': z['lembi_facce'] if 'lembi_facce' in z.files else np.zeros(0, np.int64)}


LEMBO_APPROVA = (2.0, 6.0)      # lembo previsto da approvare se area >= 2 mm2 o lunghezza >= 6 mm


def da_approvare(rep):
    """voci DA APPROVARE dell'anteprima: (testo, punti) per i tratti spostati dal disegno e i lembi previsti grandi"""
    out = []
    for t in rep.get('spostata_per_spessore') or []:
        out.append(('cucitura spostata dal disegno (arancio) per avere >= %.1f mm di materiale: %.1f mm di tratto, fino a %.1f mm, attorno a %s'
                    % (CU.SPESS, t['lunghezza_mm'], t['scarto_max'], t['centro']), t.get('punti', [t['centro']])))
    for l in rep.get('lembi_previsti') or []:
        if l['area'] >= LEMBO_APPROVA[0] or l['lunghezza'] >= LEMBO_APPROVA[1]:
            out.append(('lembo previsto (magenta): %.1f mm2, lungo %.1f mm, attorno a %s: la pelle restera\' sotto %.1f mm (lo sfilo non permette di ispessirla)'
                        % (l['area'], l['lunghezza'], l['centro'], CU.SPESS), l['punti']))
    return out


def cucitura(caso, out_dir, anteprima=True, confronto=True):
    """passi 1-2: cucitura + anteprima + numeri (nessun taglio)"""
    cuc = CU.trova_cucitura(caso, out_dir); rep = cuc['rep']
    if confronto:
        t0 = time.time(); rep['attuale'] = CU.attuale(caso, cuc) if confronto == 'tutto' else CU.attuale_concav(caso, cuc)
        rep['t_attuale'] = round(time.time() - t0, 1)
    if anteprima:
        rep['anteprima'] = CU.anteprima(caso, cuc, os.path.join(out_dir, 'anteprima.png'))
        rep['anteprime_da_approvare'] = [CU.anteprima(caso, cuc, os.path.join(out_dir, 'anteprima_approva%d.png' % (i + 1)), centro=np.mean(np.asarray(pts, float), 0), raggio=12.0)
                                         for i, (_, pts) in enumerate(da_approvare(rep))]
    json.dump(rep, open(os.path.join(out_dir, 'cucitura_rep.json'), 'w'), indent=1, default=str)
    return cuc


def riga_cucitura(caso, cuc):
    r = cuc['rep']; at = r.get('attuale', {}); fe = r.get('fedelta', {}); ca = r.get('controllo_auto', {})
    s = '%s | sfilabilita %.2f mm2 | d %s%s | concav %.3f (attuale %s) | scarto medio/max %s/%s mm | anelli extra %s | ritorni pianta %.1f mm' % (
        caso.get('nome', '?'), r['sfilabilita'], r['d_usata'], ' (CAMBIATA)' if r['d_cambiata'] else '', r['cucitura']['concav'],
        at.get('concav_media', '-'), fe.get('scarto_medio', '-'), fe.get('scarto_max', '-'), [e['spigoli'] for e in r['anelli_extra']], r['ritorni_pianta_mm'])
    if ca: s += ' | auto: sezione/minimo %.3f, magnete %s' % (ca['area_su_min'], ca['magnete_ok'])
    for i, (t, _) in enumerate(da_approvare(r)): s += '\n  DA APPROVARE %d (anteprima_approva%d.png): %s' % (i + 1, i + 1, t)
    if 'd_proposta' in r: s += ' | d proposta %s (%s gradi, sfil %.2f)' % (r['d_proposta'], r['d_proposta_gradi'], r['sfil_d_proposta'])
    return s


def controlla_cucitura(caso, cuc):
    r = cuc['rep']; ko = []
    if r['sfilabilita'] > SFIL_MAX: ko.append('sfilabilita %.2f > %.1f mm2' % (r['sfilabilita'], SFIL_MAX))
    if r['ripetuti'] and int(np.asarray(caso.get('auto', 0))) == 1: ko.append('cucitura non semplice (%d vertici ripetuti)' % r['ripetuti'])
    if int(np.asarray(caso.get('auto', 0))) == 1:
        ca = r['controllo_auto']
        if r['cucitura']['concav'] < AUTO_CONCAV: ko.append('concavita %.3f < %.2f (auto)' % (r['cucitura']['concav'], AUTO_CONCAV))
        if ca['area_su_min'] > AUTO_SEZ: ko.append('sezione %.2f x minimo > %.2f' % (ca['area_su_min'], AUTO_SEZ))
    else:
        fe = r['fedelta']
        if fe['scarto_medio'] > SCARTO_MEDIO: ko.append('scarto medio %.2f > %.1f mm' % (fe['scarto_medio'], SCARTO_MEDIO))
        sp = r.get('spostata_per_spessore') or []
        if sp and r['fedelta_prima_spessore']['scarto_max'] <= SCARTO_MAX and r['scarto_max_fuori_spostamenti'] <= SCARTO_MAX:
            pass        # oltre 4 mm solo nei tratti spostati per lo spessore: elencati nell'anteprima, da approvare (non e' uno stop)
        elif fe['scarto_max'] > SCARTO_MAX: ko.append('scarto max %.2f > %.1f mm' % (fe['scarto_max'], SCARTO_MAX))
        ca_ = r.get('attuale', {}).get('concav_media')
        if ca_ is not None and r['cucitura']['concav'] < ca_ - CONCAV_TOLL: ko.append('concavita %.3f < attuale %.3f - %.2f' % (r['cucitura']['concav'], ca_, CONCAV_TOLL))
    return ko


def controlla(caso, pezzi, cuc, rep_sep, gioco, perni_rep=None, tempo=None, approvo=False, ctx=None):
    """cancello finale a due livelli: misure del banco (bench.igiene / interf / facce_taglio) sui pezzi cosi' come consegnati.
    bloccanti -> pezzi in scartati/; avvisi -> pezzi consegnati con la riga AVVISI.
    ctx: contesto dell'originale (ctx['so'] = scena gia' costruita, p.es. dalla cucitura); solo con cancello_v3"""
    from scipy.spatial import cKDTree
    n = caso.get('nome', '?'); oV, oF = np.asarray(caso['V'], float), np.asarray(caso['F'], np.int64); d = np.asarray(cuc['d'], float)
    m = {}; bl = []; av = []; v3 = CANCELLO != 'misure'; m['cancello_impl'] = 'cancello_v3' if v3 else 'misure'
    if v3:
        ctx = CV.contesto(None, oV, oF, {} if ctx is None else ctx); so = ctx['so']
        with CV.ThreadPoolExecutor(1) as ex_:              # Mf dell'originale in parallelo ai controlli (manifold rilascia il GIL)
            fmo = ex_.submit(CV.Mf, oV, oF); g, fc, ctx = CV.controlli_paralleli(pezzi, so, oV, oF, d, ctx=ctx); mo = fmo.result()
    else:
        so = BE.scena(oV, oF); mo = BE.Mf(oV, oF)
        g = {k: BE.igiene(*pezzi[k], rif=(so, oV, oF)) for k in ('sopra', 'sotto')}
    m['igiene'] = g
    for k in ('sopra', 'sotto'):
        for q in ('non_manifold', 'degeneri', 'doppi', 'facce_collassate', 'aghi_<0.005', 'autoint_nuove'):
            if g[k].get(q): bl.append('%s %s %d' % (k, q, g[k][q]))
        if g[k]['isole'] != 1: bl.append('%s isole %d' % (k, g[k]['isole']))
    A, B = BE.Mf(*pezzi['sopra']), BE.Mf(*pezzi['sotto']); m['stato'] = [str(A.status()), str(B.status())]
    if any(s != 'Error.NoError' for s in m['stato']): bl.append('manifold %s' % m['stato'])
    m['sovrapposizione'] = round((A ^ B).volume(), 3)
    if m['sovrapposizione'] > 0: bl.append('sovrapposizione %.3f mm3' % m['sovrapposizione'])
    it = BE.interf(A, B, d); m['interf_d'] = {str(k): round(v, 3) for k, v in it.items()}; m['interf_d_max'] = round(max(it.values()), 3)
    if m['interf_d_max'] > INTERF_MAX: bl.append('interferenza allo sfilo %.2f mm3 > %.2f' % (m['interf_d_max'], INTERF_MAX))
    if not v3: fc = {k: BE.facce_taglio(so, oV, *pezzi[k], d) for k in ('sopra', 'sotto')}
    zona = [p for _, pts in da_approvare(cuc['rep']) for p in pts]; kz = cKDTree(np.asarray(zona, float)) if zona else None
    m['lembi_approvati'] = []
    for k in ('sopra', 'sotto'):
        f = fc[k]; rg = f.pop('_regioni', []); f.pop('_cap_box', None)
        if f.get('sottile_mm2_per_mm', 0) > SOTT_DENS: bl.append('%s pareti < 0.8: %.3f mm2 per mm di cucitura > %.2f' % (k, f['sottile_mm2_per_mm'], SOTT_DENS))
        for r_ in rg:
            if r_['area'] <= REG_AREA and r_['lunghezza'] <= REG_LUNG: continue
            dentro = kz is not None and np.mean(kz.query(r_['punti'])[0] < APPROVA_R) >= 0.5
            voce = '%s lembo < 0.8: %.1f mm2, lungo %.1f mm, spessore mediano %.2f, attorno a %s' % (k, r_['area'], r_['lunghezza'], r_['spess_mediano'], r_['centro'])
            if dentro and approvo: m['lembi_approvati'].append(voce)
            elif dentro: bl.append(voce + ' (in un tratto da approvare: serve --approvo)')
            else: bl.append(voce + ' (fuori dai tratti da approvare, limite %.0f mm2 / %.0f mm)' % (REG_AREA, REG_LUNG))
        if f.get('denti_n', 0): bl.append('%s denti %d' % (k, f['denti_n']))
        if f.get('bozzi_max_oltre2mm', 0) > BOZZI_MAX or f.get('bozzi_p95_oltre2mm', 0) > BOZZI_P95:
            av.append('%s bozzi oltre 2 mm max %.2f / p95 %.2f (soglia %.1f / %.2f)' % (k, f.get('bozzi_max_oltre2mm', 0), f.get('bozzi_p95_oltre2mm', 0), BOZZI_MAX, BOZZI_P95))
    m['facce'] = fc
    at = 0.5 * (fc['sopra'].get('area_taglio', 0) + fc['sotto'].get('area_taglio', 0))
    vp = mo.volume() - A.volume() - B.volume(); m['volume_perso_mm3'] = round(vp, 2); m['volume_perso_%'] = round(100 * vp / mo.volume(), 3)
    atteso = at * gioco * 1.05; m['volume_perso_atteso_mm3'] = round(atteso, 2)
    if perni_rep is None and vp > atteso: bl.append('volume perso %.1f > atteso %.1f mm3' % (vp, atteso))
    if perni_rep is not None:
        pm = perni_rep.get('parete_min_mm')
        if pm is not None and pm < PARETE_PERNI: bl.append('parete perni %.2f < %.1f' % (pm, PARETE_PERNI))
    if tempo is not None:
        m['tempo_s'] = round(tempo, 1)
        if tempo > TEMPO_AVVISO: av.append('tempo %.0f s > %.0f (dipende dalla macchina)' % (tempo, TEMPO_AVVISO))
    try:   # bordo reale del taglio sulla pelle (pezzo sotto) contro la cucitura pianificata
        ps_ = (ctx or {}).get('prep', {}).get('sotto', {}) if v3 else {}
        if 'tm' in ps_ and 'capm' in ps_: tm, cap = ps_['tm'], ps_['capm']        # trimesh saldato e cap del pezzo sotto, gia' fatti dal cancello
        else:
            import trimesh
            tm = trimesh.Trimesh(*pezzi['sotto'], process=False); tm.merge_vertices(); cap = so.compute_distance(BE.T32(tm.triangles_center)).numpy() > 0.03
        fa = tm.face_adjacency; e = tm.face_adjacency_edges[cap[fa[:, 0]] != cap[fa[:, 1]]]; bp = 0.5 * (tm.vertices[e[:, 0]] + tm.vertices[e[:, 1]])
        Pc = CU.campiona(cuc['V'], [cuc['path']] + list(cuc['extra']), 0.25); db = cKDTree(Pc).query(bp)[0]
        m['bordo_reale_da_cucitura_mm'] = {'p95': round(float(np.percentile(db, 95)), 2), 'max': round(float(db.max()), 2)}
    except Exception as e_: m['bordo_reale_da_cucitura_mm'] = str(e_)
    m['ok'] = not bl; m['bloccanti'] = bl; m['avvisi'] = av; m['falliti'] = bl
    m['esito'] = 'NON PASSA' if bl else ('OK con avvisi' if av else 'OK')
    if m['lembi_approvati']: m['esito'] += ' (%d lembi approvati)' % len(m['lembi_approvati'])
    return m


def riga_finale(n, m):
    f, g = m['facce'], m['igiene']; s = lambda k: '%s/%s' % (g['sopra'].get(k, '-'), g['sotto'].get(k, '-')); fs = lambda k: '%s/%s' % (f['sopra'].get(k, '-'), f['sotto'].get(k, '-'))
    return ('%s | %s | interf %.2f | sottile %s mm2/mm | denti %s | bozzi >2mm max %s p95 %s | nm %s deg %s aghi %s autoint nuove %s doppi %s isole %s | vol perso %.2f mm3 (atteso %.2f) | %s s'
            % (n, m['esito'], m['interf_d_max'], fs('sottile_mm2_per_mm'), fs('denti_n'), fs('bozzi_max_oltre2mm'), fs('bozzi_p95_oltre2mm'),
               s('non_manifold'), s('degeneri'), s('aghi_<0.005'), s('autoint_nuove'), s('doppi'), s('isole'), m['volume_perso_mm3'], m['volume_perso_atteso_mm3'], m.get('tempo_s', '-')))


def esegui(caso, out_dir, taglio=True, perni=False, gioco=0.06, sformo=3.0, anteprima=True, anteprima_lama=False, confronto=True, campo_kw=None,
           riusa=False, approvo=False):
    os.makedirs(out_dir, exist_ok=True); t0 = time.time(); tempi = {}; note = {}
    caso = dict(caso); caso.setdefault('nome', 'caso'); caso['_hash'] = hash_caso(caso)
    note['ingresso'] = controlla_ingresso(caso)
    try:
        cuc = carica_cucitura(caso, out_dir) if riusa else cucitura(caso, out_dir, anteprima=anteprima, confronto=confronto)
    except SystemExit as e:
        raise Stop(str(e), 7)
    tempi['cucitura'] = round(time.time() - t0, 1)
    note['cucitura'] = cuc['rep']; note['riga_cucitura'] = riga_cucitura(caso, cuc); ko = controlla_cucitura(caso, cuc); note['cucitura_falliti'] = ko
    note['da_approvare'] = [t for t, _ in da_approvare(cuc['rep'])]
    if not taglio: return {'cuc': cuc, 'note': note}
    if ko: raise Stop('cucitura non accettabile: ' + '; '.join(ko), 4)
    if note['da_approvare'] and not approvo:
        raise Stop('anteprima con %d voci DA APPROVARE (vedi anteprima.png): rilanciare con --taglia --approvo dopo averle controllate' % len(note['da_approvare']), 6)
    V, F, d = cuc['V'], cuc['F'], np.asarray(cuc['d'], float)                       # mesh saldata della cucitura
    t1 = time.time(); kw = {'denti': 2, **(campo_kw or {})}            # denti=2: lembi sottili ribaltati (con la cucitura v2 + strato di spessore)
    C = CA.campo(V, F, cuc['side'], [cuc['path']] + list(cuc['extra']), d, sformo_gradi=sformo, out_dir=out_dir, **kw)
    tempi['campo'] = round(time.time() - t1, 1); note['campo'] = C['rep']
    if C['rep']['viol_colonne'] != 0: raise Stop('campo: viol_colonne = %d (deve essere 0)' % C['rep']['viol_colonne'], 3)
    t1 = time.time(); Pc = CU.campiona(V, [cuc['path']] + list(cuc['extra']), 0.25)
    lama = SE.lama_da_campo(C, V, F, vicino=Pc); note['lama'] = dict(SE.lama_da_campo.rep); tempi['lama'] = round(time.time() - t1, 1)
    np.savez(os.path.join(out_dir, 'lama.npz'), V=lama[0], F=lama[1])
    if anteprima_lama: note['anteprima_lama'] = CU.anteprima(caso, cuc, os.path.join(out_dir, 'anteprima_lama.png'), lama=lama)
    t1 = time.time(); S_ = SE.separa(V, F, lama, d, gioco=gioco); note['separa'] = S_['rep']; tempi['separa'] = round(time.time() - t1, 1)
    vp = S_['rep']['volume_perso']; area_lama = float(note['campo']['superficie']['area_mm2'])
    if vp > area_lama * gioco * 1.05 + 1.0:
        raise Stop('la booleana perde %.2f mm3, atteso <= %.2f + 1 (area lama x gioco x 1.05)' % (vp, area_lama * gioco * 1.05), 5)
    pezzi = {'sopra': S_['sopra'], 'sotto': S_['sotto']}; prep = None
    if perni:
        t1 = time.time(); P_ = PE.aggiungi(pezzi['sopra'], pezzi['sotto'], lama, d); prep = P_['rep']; note['perni'] = prep
        for k in ('sopra', 'sotto'):
            v, f, r = SE.pulisci(*P_[k], zona=SE.zona_lama(lama[0], 6.0)); v, f, r['frammenti'] = togli_frammenti(v, f); pezzi[k] = (v, f); note['pulisci_perni_' + k] = r
        tempi['perni'] = round(time.time() - t1, 1)
    tempi['totale_senza_controllo'] = round(time.time() - t0, 1)
    ctx = {}    # contesto unico dell'originale: la scena open3d della cucitura serve anche al cancello se la mesh e' la stessa
    cx = cuc.get('_ctx') or {}
    if 'scena' in cx and np.array_equal(np.asarray(caso['V'], float), cx['V']) and np.array_equal(np.asarray(caso['F'], np.int64), cx['F']):
        ctx['so'] = cx['scena']
    t1 = time.time(); m = controlla(caso, pezzi, cuc, S_['rep'], gioco, prep, tempo=time.time() - t0, approvo=approvo, ctx=ctx)
    m['scena_riusata'] = 'so' in ctx and ctx.get('so') is cx.get('scena')
    tempi['controllo'] = round(time.time() - t1, 1); note['cancello'] = m; note['tempi'] = tempi
    note['riga_finale'] = riga_finale(caso['nome'], m)
    dove = _salva(out_dir, pezzi, '' if m['ok'] else 'scartati'); note['pezzi_in'] = dove
    if m['ok'] and os.path.isdir(os.path.join(out_dir, 'scartati')): shutil.rmtree(os.path.join(out_dir, 'scartati'))
    json.dump(note, open(os.path.join(out_dir, 'taglio_rep.json'), 'w'), indent=1, default=str)
    return {'pezzi': pezzi, 'cuc': cuc, 'lama': lama, 'note': note}


# ------------------------------------------------------------------ banco
def taglia(caso, out_dir):
    """banco: anteprima e taglio nella stessa esecuzione; le voci DA APPROVARE si considerano approvate e il cancello le elenca"""
    kw = json.loads(os.environ.get('TAGLIO_KW', '{}'))
    r = esegui(caso, out_dir, taglio=True, perni=bool(kw.pop('perni', False)), anteprima=bool(kw.pop('anteprima', False)), approvo=True, **kw)
    cuc = r['cuc']; P = cuc['V'][cuc['path']]
    return {'sopra': r['pezzi']['sopra'], 'sotto': r['pezzi']['sotto'], 'cucitura': P, 'note': r['note'], 'd': cuc['d']}


def main():
    a = sys.argv
    if len(a) < 3: print(__doc__); sys.exit(1)
    arg = lambda k, dv: type(dv)(a[a.index(k) + 1]) if k in a else dv
    z = np.load(a[1]); caso = {k: z[k] for k in z.files}; caso['nome'] = os.path.splitext(os.path.basename(a[1]))[0]
    tg = '--taglia' in a
    try:
        r = esegui(caso, a[2], taglio=tg, perni='--perni' in a, gioco=arg('--gioco', 0.06), sformo=arg('--sformo', 3.0),
                   anteprima='--no-render' not in a, anteprima_lama='--anteprima-lama' in a, confronto='tutto', riusa=tg, approvo='--approvo' in a)
    except Stop as e:
        print('STOP:', e); sys.exit(e.codice)
    it = r['note']['ingresso'].get('isole_originale_tolte')
    if it: print('INGRESSO: tolte %d isole dell\'originale (%.3f mm3, non sono lamelle del taglio), la piu\' grande attorno a %s' % (it['n'], it['mm3'], it['centri'][0]))
    print(r['note']['riga_cucitura'])
    if r['note']['cucitura_falliti']: print('CUCITURA NON ACCETTABILE:', '; '.join(r['note']['cucitura_falliti']))
    if not tg:
        extra = ' --approvo (ci sono voci DA APPROVARE)' if r['note']['da_approvare'] else ''
        print('anteprima:', r['note']['cucitura'].get('anteprima', '-'))
        print('Controllare l\'anteprima, poi rilanciare con --taglia' + extra + '.'); sys.exit(0)
    m = r['note']['cancello']; print(r['note']['riga_finale'])
    for v in m['lembi_approvati']: print('APPROVATO:', v)
    if not m['ok']:
        print('NON PASSA:', '; '.join(m['bloccanti'])); print('pezzi in', r['note']['pezzi_in']); sys.exit(2)
    if m['avvisi']: print('AVVISI:', '; '.join(m['avvisi']))
    print('pezzi in', r['note']['pezzi_in'])


if __name__ == '__main__':
    main()
