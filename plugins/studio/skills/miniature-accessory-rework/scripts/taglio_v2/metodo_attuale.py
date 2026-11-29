"""Adattatore del metodo attuale (taglio_bisettore_armonico.py della skill) all'interfaccia del banco.
Interfaccia di ogni modulo di taglio:  taglia(caso, out_dir) -> dict
  caso: {'nome', 'V' (n,3) mm, 'F', 'S' (k,3) punti dei tratti, 'L' lunghezze dei tratti, 'd' sfilo unitario (sopra = verso +d), 'auto'}
  ritorna {'sopra': (V,F), 'sotto': (V,F), 'cucitura': (m,3) o None, 'note': dict}   coordinate del mondo, mm
Il metodo vuole lift = +z: qui il modello viene ruotato (d -> +z) e i pezzi riportati indietro."""
import numpy as np, os, subprocess, sys, json
SKILL = 'C:/Users/david/Desktop/coding/claude-skills/plugins/studio/skills/miniature-accessory-rework/scripts/taglio_bisettore_armonico.py'


def rot_dz(d):
    d = np.asarray(d, float) / np.linalg.norm(d); z = np.array([0, 0, 1.]); v = np.cross(d, z); c = d @ z
    if np.linalg.norm(v) < 1e-9: return np.eye(3) if c > 0 else np.diag([1, -1, -1.])
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]]); return np.eye(3) + K + K @ K / (1 + c)


def taglia(caso, out_dir):
    os.makedirs(out_dir, exist_ok=True); R = rot_dz(caso['d'])
    inp = os.path.join(out_dir, 'in_ruotato.npz')
    np.savez(inp, V=caso['V'] @ R.T, F=caso['F'], S=caso['S'] @ R.T, L=caso['L'])
    extra = os.environ.get('METODO_ARGS', '').split()
    r = subprocess.run([sys.executable, SKILL, inp, out_dir, '--lift', '0', '0', '1'] + extra, capture_output=True, text=True, encoding='utf-8', errors='replace')
    log = (r.stdout + r.stderr).strip().splitlines(); open(os.path.join(out_dir, 'log.txt'), 'w').write('\n'.join(log))
    if r.returncode != 0 or not os.path.exists(os.path.join(out_dir, 'sopra.npz')):
        raise RuntimeError('metodo fallito: ' + ' | '.join(log[-3:]))
    out = {}
    for k in ('sopra', 'sotto'):
        z = np.load(os.path.join(out_dir, k + '.npz')); out[k] = (z['V'] @ R, z['F'])
    cp = os.path.join(out_dir, 'cucitura.npy'); out['cucitura'] = np.load(cp) @ R if os.path.exists(cp) else None
    out['note'] = json.load(open(os.path.join(out_dir, 'rep.json'))) if os.path.exists(os.path.join(out_dir, 'rep.json')) else {}
    os.remove(inp); return out
