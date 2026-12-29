# CONTENITORE A VITE PER MINIATURE, in vase mode: corpo decorato + tappo con clip, sostegni, freccia e chiave di violino.
#   py contenitore_vite.py mini.stl [nome=X] [out=cartella] [motivo=prisma] [gioco=0.5] [testa=6] [senza-orca]
#   py contenitore_vite.py base=30 altezza=39 [...]          senza modello: solo diametro basetta e altezza totale della mini
# Non serve nessun .blend. Dipendenze: numpy scipy trimesh manifold3d; Blender (pulizia mesh) e OrcaSlicer (controllo dei percorsi).
# Tutte le misure provate a mano e il perche' stanno in ../SKILL.md. Un motivo nuovo = una funzione in motivi.py.
import sys, os, re, json, math, subprocess, tempfile, shutil
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True; QUI = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, QUI)
import numpy as np, trimesh, manifold3d as m3
import misura as mi, motivi
BLENDER = os.environ.get('BLENDER', r'C:\Program Files\Blender Foundation\Blender 5.1\blender.exe')
ORCA = os.environ.get('ORCA', r'C:\Program Files\OrcaSlicer\orca-slicer.exe')
PROFILO = os.environ.get('ORCA_PROFILO', os.path.join(os.environ.get('APPDATA', ''), r'OrcaSlicer\user\default\process\0.32mm vase veloce.json'))
# --- stampa: 5 strati di fondo (0.25 + 4 x 0.32), linea 0.7
LH = .32; LINE = .7; FLOOR = .25+4*LH
# --- clip "alta 2" e sostegni
PED, CLIP = 9*LH, 19*LH; SLOT, NECK = .8, .12; PL = FLOOR+CLIP
# --- filetto: 2 principi, corto (la gonna sotto la clip e' di 6.5 mm)
T_H, T_FLANK, T_CREST, T_ROOT, STARTS = 1.45, 40., .5, 1.1, 2
T_FL = T_H/math.tan(math.radians(T_FLANK)); T_P = 2*T_FL+T_CREST+T_ROOT; LEAD = STARTS*T_P; U_CREST = T_ROOT+T_FL+T_CREST/2; TOOTH = T_ROOT/2+T_FL
GONNA, BAND, ZB = 6.5, 8., 5.
# --- spazi
DITO = 12.5       # aria tra basetta e parete del tappo: ci entra un medio grosso (15.5 mm) senza schiacciarsi
LATO = 3.0        # aria minima tra il cerchio spazzato dalla mini (gira col tappo) e il corpo
PROVATE = (15., 25.) # raggi di basetta la cui clip e' stata provata e approvata
LARGO_DITO = 23.5 # varco libero tra le due clip davanti
ss = motivi.ss

def filetto(u): return np.interp(np.mod(u, T_P), [0, T_ROOT, T_ROOT+T_FL, T_ROOT+T_FL+T_CREST, T_P], [0, 0, T_H, T_H, 0])
def griglia_corpo(R0, H, motivo):
    zt = H-BAND; z = np.unique(np.r_[np.arange(0, zt, .25), np.arange(zt, H, .1), H].round(4)); n = 16*int(round(2*np.pi*R0/4.4)); th = np.arange(n)*2*np.pi/n
    R = motivi.applica(motivo, z, th, R0, ZB, zt)
    for k in np.nonzero(z >= zt)[0]:
        u = z[k]-th*LEAD/(2*np.pi); zc = z[k]-(np.mod(u, T_P)-U_CREST); R[k] = R0+ss(zc-(H-6.))*ss((H-.2)-zc)*filetto(u)
    return z, th, R
def griglia_tappo(R0, H, g):
    zl = np.unique(np.r_[np.arange(0, PL, .25), np.arange(PL, PL+GONNA, .1), PL+GONNA].round(4)); n = 16*int(round(2*np.pi*R0/4.4)); th = np.arange(n)*2*np.pi/n; Rp = R0+g+LINE+T_H; R = np.full((len(zl), n), Rp)
    for k in np.nonzero(zl >= PL)[0]:
        zc = H+PL-zl[k]; u = zc+th*LEAD/(2*np.pi); cen = zc-(np.mod(u-T_ROOT/2+T_P/2, T_P)-T_P/2); R[k] = Rp-ss(((H-cen)-.2-TOOTH)/.8)*(T_H-filetto(u))
    return zl, th, R
def solido(z, th, R):
    m, n = R.shape; V = np.zeros((m*n+2, 3), np.float32); V[:-2, 0] = (R*np.cos(th)).ravel(); V[:-2, 1] = (R*np.sin(th)).ravel(); V[:-2, 2] = np.repeat(z, n); V[-2, 2] = z[0]; V[-1, 2] = z[-1]
    i = np.arange(m-1)[:, None]*n; j = np.arange(n)[None]; k = (j+1) % n; a, b, c, d = (i+j).ravel(), (i+k).ravel(), (i+n+k).ravel(), (i+n+j).ravel(); o = np.arange(n); p = (o+1) % n; t = (m-1)*n
    F = np.concatenate([np.c_[a, b, c], np.c_[a, c, d], np.c_[np.full(n, m*n), p, o], np.c_[np.full(n, m*n+1), t+o, t+p]])
    M = m3.Manifold(m3.Mesh(V, F.astype(np.uint32))); assert M.status() == m3.Error.NoError, M.status(); return M
def disegno(nome, misura, asse, specchia=True):
    c = m3.CrossSection([np.array(p) for p in json.load(open(os.path.join(QUI, 'disegni', nome+'.json')))], m3.FillRule.NonZero); b = c.bounds(); s = misura/(b[2+asse]-b[asse])
    return c.translate((-(b[0]+b[2])/2, -(b[1]+b[3])/2)).scale((-s if specchia else s, s))

def clip(re_, n, arco, sh=0.):
    """angoli delle clip (davanti = +X libero per il dito) e i loro tagli; il profilo e' la clip alta 2, provata su basetta da 30.00"""
    rit = .002*(re_-15); prof = [(0, .385), (PED+.25+sh, .385), (PED+.88+sh, -.08), (PED+2.2+sh, -.08), (PED+2.95+sh, .435), (CLIP+sh, .585)]; prof = [(a, b+rit) for a, b in prof]
    a0 = max(180/n, arco/2+math.degrees(math.asin(min(.95, LARGO_DITO/2/(re_+3.))))); return prof, np.linspace(a0, 360-a0, n)
def tagli(re_, RL, prof, angoli, arco):
    C = prof[-1][0]; ro = re_+max(d for _, d in prof)+LINE+SLOT; B = 40
    c = m3.CrossSection([[(re_+LINE+d, FLOOR+z) for z, d in prof][::-1]+[(ro, FLOOR), (ro, FLOOR+C)]], m3.FillRule.NonZero).revolve(360, arco).rotate((0, 0, -arco/2))
    c += m3.Manifold.cube((RL+2-(ro-.3), NECK, C)).translate((ro-.3, -NECK/2, FLOOR)); L = [c.rotate((0, 0, float(a))) for a in angoli]
    tutte = m3.Manifold.batch_boolean(L, m3.OpType.Add); x1 = .533*re_                                   # sostegni: dalla parete dietro fin oltre il centro
    def sost(y, w): return m3.Manifold.cube((RL+2+x1, w, PED)).translate((-RL-2, y-w/2, FLOOR))
    for y in sorted(np.arange(.25*re_, .8*re_, .25), key=lambda v: abs(v-.533*re_)):                     # due tagli non devono MAI toccarsi
        if (tutte ^ sost(y, 3.)).is_empty() and (tutte ^ sost(-y, 3.)).is_empty(): break
    else: raise SystemExit('FERMO: non c\'e\' posto per i due sostegni tra le clip')
    return L+[sost(y, NECK), sost(-y, NECK)]
def freccia(re_, RL):
    a, b = re_-2.2, RL-LINE-1.75; m = a+5.4; f = m3.CrossSection([[(a, 0), (m, 9.), (m, 4.8), (b, 4.8), (b, -4.8), (m, -4.8), (m, -9.)]], m3.FillRule.NonZero)
    return m3.Manifold.extrude(f, .60).translate((0, 0, .91))                                            # ultimi 2 strati di fondo; la punta sta 2.2 mm sotto la basetta

def salva(M, fn, tol):
    q = M.simplify(tol).to_mesh(); trimesh.Trimesh(q.vert_properties[:, :3], q.tri_verts, process=False).export(fn)
def run(a, t=100, **k): return subprocess.run(a, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf8', errors='replace', timeout=t, **k)
def pulisci(fn):
    r = re.search(r'RILETTO tri (\d+) nm (\d+) deg (\d+)', run([BLENDER, '-b', '--factory-startup', '--python', os.path.join(QUI, 'pulisci.py'), '--', fn]).stdout); return tuple(map(int, r.groups())) if r else None
def profili(d):
    P = json.load(open(PROFILO, encoding='utf8')); q = (P.get('bottom_shell_layers'), P.get('layer_height'), P.get('line_width'), P.get('spiral_mode'))
    if q != ('5', '0.32', '0.7', '1'): raise SystemExit(f'FERMO: il profilo Orca e\' cambiato {q}: il tappo e\' disegnato per 5 strati di fondo, 0.32, linea 0.7, vaso')
    for x in ('inherits', 'print_settings_id'): P.pop(x, None)
    P.update({'type': 'process', 'name': 'p', 'from': 'system', 'initial_layer_print_height': '0.25', 'elefant_foot_compensation': '0.1', 'enable_support': '0', 'compatible_printers': ['m']})
    M = {'type': 'machine', 'name': 'm', 'from': 'system', 'printer_model': 'm', 'printer_variant': '0.4', 'nozzle_diameter': ['0.4'], 'printable_area': ['0x0', '350x0', '350x350', '0x350'], 'printable_height': '345', 'gcode_flavor': 'klipper', 'version': '2.4.0.0', 'use_relative_e_distances': '1', 'before_layer_change_gcode': 'G92 E0', 'machine_start_gcode': 'G28', 'machine_end_gcode': 'M84', 'retraction_length': ['0.4']}
    F = {'type': 'filament', 'name': 'f', 'from': 'system', 'filament_type': ['PLA'], 'filament_diameter': ['1.75'], 'filament_flow_ratio': ['0.945'], 'nozzle_temperature': ['225'], 'nozzle_temperature_initial_layer': ['225'], 'filament_max_volumetric_speed': ['35'], 'slow_down_layer_time': ['2.5'], 'version': '2.4.0.0', 'compatible_printers': ['m']}
    for n, j in (('m', M), ('p', P), ('f', F)): json.dump(j, open(os.path.join(d, n+'.json'), 'w', encoding='utf8'))
def affetta(fn, d):
    """percorsi veri: (strato, x0, y0, x1, y1), stacchi sopra il fondo (0 = vaso continuo), tempo"""
    o = os.path.join(d, 'g_'+os.path.basename(fn)[:-4]); os.makedirs(o); g = os.path.join(o, 'plate_1.gcode')
    run([ORCA, '--load-settings', 'm.json;p.json', '--load-filaments', 'f.json', '--arrange', '1', '--slice', '1', '--outputdir', o, fn], cwd=d)
    if not os.path.exists(g): return None
    x = y = 0; lay = -1; S = []; stop = []; T = '?'
    for l in open(g, encoding='utf8'):
        if l.startswith(';LAYER_CHANGE'): lay += 1
        elif l.startswith('; estimated printing time (normal'): T = l.split('=')[1].strip()
        elif re.match(r'G[0123] ', l):
            v = {a: float(b) for a, b in re.findall(r'([XYE])(-?\d*\.?\d+)', l)}; nx, ny = v.get('X', x), v.get('Y', y)
            if v.get('E', 0) > 0 and (nx, ny) != (x, y): S.append((lay, x, y, nx, ny))
            elif lay >= 5 and (('E' not in v and (nx, ny) != (x, y)) or v.get('E', 0) < 0): stop.append(lay)
            x, y = nx, ny
    S = np.array(S); q = S[S[:, 0] >= 5]; c = (q[:, 1:3].max(0)+q[:, 1:3].min(0))/2; S[:, 1:3] -= c; S[:, 3:5] -= c; u = S[:, 0].max()
    return dict(S=S, tempo=T, stacchi=sum(k < u for k in stop), strati=int(u)+1)
def misura_tappo(s, re_, angoli, arco):
    """sul percorso affettato: passaggio minimo tra le clip e aria davanti (parete liscia, cresta del filetto)"""
    S = s['S'][s['S'][:, 0] >= 5]; m = np.concatenate([S[:, 1:3]+(S[:, 3:5]-S[:, 1:3])*t for t in np.linspace(0, 1, 13)]); L = np.tile(S[:, 0], 13); r = np.hypot(*m.T)-LINE/2; a = np.degrees(np.arctan2(m[:, 1], m[:, 0]))
    vic = np.min([np.abs((a-x+180) % 360-180) for x in angoli], 0) < .37*arco; q = vic & (r > re_-1) & (r < re_+.9); d = [2*np.median(r[q & (L == i)]) for i in np.unique(L[q])]
    f = (np.abs(m[:, 1]) < 4) & (m[:, 0] > re_+4); z = .25+LH*L; b = f & (z < PL-1); t = f & (z > PL+1); return min(d), r[b].min()-re_, r[t].min()-re_

def main():
    A = sys.argv[1:]; o = dict(x.split('=', 1) for x in A if '=' in x); f = [x for x in A if '=' not in x and x != 'senza-orca']; g = float(o.get('gioco', .5)); testa = float(o.get('testa', 6)); mot = o.get('motivo', 'prisma')
    if mot not in motivi.MOTIVI: raise SystemExit(f'motivi disponibili: {", ".join(motivi.MOTIVI)}')
    av, ko, R = [], [], []; sh = 0.; v = None
    if f:
        try: mesh, p = mi.carica(f[0])
        except mi.NonAdatta as e: raise SystemExit(f'FERMO: {e}')
        re_ = p['re']; v = np.asarray(mesh.vertices); r = np.hypot(v[:, 0], v[:, 1]); hm = v[:, 2].max(); rm = float(r.max()); k = mi.clip(p); sh = k['sh']; av += [x for x in k['avvisi'] if 'mai provato' not in x]
        if hm < 6: raise SystemExit('FERMO: c\'e\' solo la basetta, manca il personaggio: usa il modello unito')
        if p['alta'] < 2.6: av.append(f'basetta bassa ({p["alta"]:.1f} mm): la clip alta la supera, provala')
    elif 'base' in o and 'altezza' in o: re_ = float(o['base'])/2; hm = float(o['altezza']); rm = re_; av.append('senza modello: nessun controllo su parti che sporgono dalla basetta')
    else: raise SystemExit('uso: contenitore_vite.py mini.stl | base=30 altezza=39')
    if min(abs(re_-x) for x in PROVATE) > .3: av.append(f'basetta {2*re_:.1f} mm: clip mai provata in stampa a questa misura, stampa prima il pezzo prova_clip')
    n = max(3, round(2*np.pi*re_/31.4)); arco = math.degrees(9.95/re_); prof, ang = clip(re_, n, arco, sh); global CLIP, PL
    if sh: CLIP += sh; PL += sh
    # misure: il corpo deve lasciare girare tutta la mini, il tappo deve lasciare entrare il dito
    R0 = math.ceil(10*max(re_+DITO-g-T_H+.05, rm+LATO+LINE+.1))/10; H = max(min(45., 3*re_), math.ceil(2*(hm+2*FLOOR+PED+testa-PL))/2); RL = R0+g+LINE+T_H
    nome = re.sub(r'[^\w-]+', '_', o.get('nome') or (os.path.splitext(os.path.basename(f[0]))[0] if f else f'base{2*re_:g}')); out = o.get('out') or os.path.join(os.path.expanduser('~'), 'Desktop', f'contenitore vite {nome}')
    if os.path.exists(out) and os.listdir(out): raise SystemExit(f'FERMO: la cartella "{out}" esiste gia\': scegli un altro nome= o out=')
    z, th, RB = griglia_corpo(R0, H, mot); pend = math.degrees(math.atan(np.abs(np.diff(RB, axis=0)/np.diff(z)[:, None])[z[1:] < H-BAND].max()))
    corpo = solido(z, th, RB)-m3.Manifold.extrude(disegno('fondo_top', 1.24*(R0-1), 0), .65)
    zl, tl, RT = griglia_tappo(R0, H, g); tappo = solido(zl, tl, RT); T = tagli(re_, RL, prof, ang, arco)
    for x in T: tappo -= x
    tappo -= freccia(re_, RL); tappo -= m3.Manifold.extrude(disegno('chiave_violino', 1.345*RL, 1).offset(.15, m3.JoinType.Round, 2, 32).simplify(.01), .65)
    R += [f'# Contenitore a vite {nome}', f'- Mini alta {hm:.1f} mm, basetta {2*re_:.2f} mm, cerchio spazzato girando {2*rm:.1f} mm', f'- Corpo: diametro {2*RB.max():.1f} x {H:g} mm, motivo {mot}, parete al massimo {pend:.0f} gradi; tappo {2*RL:.1f} x {PL+GONNA:.2f} mm, {n} clip']
    if pend > 40: ko.append(f'parete troppo inclinata: {pend:.0f} gradi (max 40)')
    # la mini gira col tappo: ogni punto descrive un cerchio e deve stare nel punto piu' stretto del corpo, chiusa e mentre esce
    if v is not None:
        Rin = RB.min(1)-LINE; lib = np.minimum.accumulate(Rin[::-1])[::-1]; zc = H+PL-(FLOOR+PED+v[:, 2]); q = zc < H; gira = float((np.interp(zc, z, lib)-r)[q].min()); sopra = float(zc.min()-FLOOR)
        R.append(f'- La mini gira libera: gioco minimo {gira:.1f} mm (anche mentre esce); testa-fondo {sopra:.1f} mm')
        if gira < LATO-.6: ko.append(f'girando il tappo la mini sbatte: gioco {gira:.1f} mm')
        if sopra < testa-.6: ko.append(f'poco spazio sopra la testa: {sopra:.1f} mm')
        a = np.degrees(np.arctan2(v[:, 1], v[:, 0])); sp = (r > re_+.5) & (v[:, 2] > 4); basso = (r > re_+.3) & (v[:, 2] < CLIP-PED+.5)
        if basso.any(): av.append('qualcosa sporge dalla basetta all\'altezza delle clip: gira la mini perche\' cada tra due clip, o rialza')
        if sp.any():
            cand = np.arange(0, 360, 5); lon = [float(np.abs((a[sp]-c+180) % 360-180).min()) for c in cand]; b = int(np.argmax(lon))     # direzione piu' lontana da cio' che sporge
            av.append(f'la mini sporge oltre la basetta (raggio {rm:.1f}): verso la freccia metti il lato libero, a {cand[b]} gradi da +X del modello' if lon[b] > 40 else 'la mini sporge su tutti i lati: il dito potrebbe urtarla, controlla a mano')
    with tempfile.TemporaryDirectory(prefix='cont_') as tmp:
        d = os.path.join(tmp, 'o'); os.makedirs(d); F = {'corpo': (corpo, .004), 'tappo': (tappo, .002)}
        if any('mai provata' in x or 'supera' in x or 'dritti' in x for x in av):
            M = m3.Manifold.cylinder(PL, RL, RL, 360)
            for x in T: M -= x
            F['prova_clip'] = (M, .002)
        for x, (M, tol) in list(F.items()): F[x] = os.path.join(d, f'{nome}_{x}.stl'); salva(M, F[x], tol)
        with ThreadPoolExecutor(3) as ex: ig = dict(zip(F, ex.map(pulisci, F.values())))
        sl = {}
        if 'senza-orca' not in A:
            profili(tmp)
            with ThreadPoolExecutor(3) as ex: sl = dict(zip(F, ex.map(lambda x: affetta(x, tmp), F.values())))
        else: av.append('percorsi di stampa NON controllati (senza-orca)')
        for x in F:
            i = ig[x]; t = f'- {x}: {i and i[0]} triangoli, non-manifold {i and i[1]}, degeneri {i and i[2]}'
            if not i or i[1] or i[2]: ko.append(f'{x}: mesh sporca {i}')
            if sl:
                s = sl[x]
                if not s: ko.append(f'{x}: Orca non affetta'); continue
                t += f"; {s['strati']} strati, {s['tempo']}, stacchi {s['stacchi']}"
                if s['stacchi']: ko.append(f"{x}: {s['stacchi']} stacchi, non e' un vaso continuo")
                if x == 'tappo':
                    pas, aria, cresta = misura_tappo(s, re_, ang, arco); vol = 2*(re_-.08+.002*(re_-15)); t += f'; passaggio clip {pas:.2f} (voluto {vol:.2f}); aria per il dito {aria:.1f} mm, al filetto {cresta:.1f}'
                    if abs(pas-vol) > .08: ko.append(f'passaggio clip {pas:.2f} invece di {vol:.2f}')
                    if cresta < 10.9: ko.append(f'poco spazio per il dito: {cresta:.1f} mm al filetto')
            R.append(t)
        R += ['- ATTENZIONE: '+x for x in av]+['- ERRORE: '+x for x in ko]+['- ESITO: '+('NON STAMPARE' if ko else 'OK'), '- Stampa: profilo "0.32mm vase veloce" (vaso, 5 strati di fondo, strato 0.32, linea 0.7), PLA']
        open(os.path.join(d, f'{nome}_rapporto.md'), 'w', encoding='utf8').write('\n'.join(R)+'\n'); os.makedirs(out, exist_ok=True)
        for x in os.listdir(d): shutil.copy(os.path.join(d, x), out)
    print('\n'.join(R)); print('CARTELLA', out); return 1 if ko else 0
if __name__ == '__main__': sys.exit(main())
