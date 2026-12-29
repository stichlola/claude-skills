# Taglio di un guscio cavo (maschera, elmo) su piani piatti: flangia interna, spigoli smussati, incastri a pioli. ESEMPIO: 3 corna di una maschera, adattare BIG/TOP/SYM al pezzo.
# Non tocca il file di lavoro: scrive maschera_tagliata.blend e gli STL in corna_tagliate.
#   blender -b --python taglia_corna3.py -- <mask_src.blend> <traccia.json> <head_w.npy> <out_dir>
import bpy, bmesh, os, sys, json, math, numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
SRC, TRACE, HEAD, OUT = sys.argv[sys.argv.index('--')+1:][:4]
os.makedirs(OUT, exist_ok=True)
NA = 720                    # campioni attorno all'anello
K = 0.05                    # meta' taglio: fra i due pezzi restano 0.1 mm
CO, CI = 1.0, 0.8           # smusso esterno e sul bordo interno della flangia
GAP, GAPZ = 0.2, 0.4        # gioco del piolo: sul raggio e in fondo
SYM = 300.0                 # piano di simmetria della maschera
BIG = dict(T=3.5, W=10.0, PR=2.5, PL=4.5, ang=(10, 75, 150, 215, 300))   # corna laterali: pioli D5 x 4.5
TOP = dict(T=6.0, W=5.0, PR=2.0, PL=5.0, ang=(20, 140, 260))             # corno in alto: pioli D4 x 5
TH = np.linspace(0, 2*math.pi, NA, endpoint=False)

with bpy.data.libraries.load(SRC) as (a, b): b.objects = a.objects
o = b.objects[0]; bpy.context.scene.collection.objects.link(o); o.name = 'Corpo'
o.data = o.data.copy()
o.data.transform(o.matrix_basis); o.matrix_basis.identity(); bpy.context.view_layer.update()
me = o.data
V = np.zeros(len(me.vertices)*3); me.vertices.foreach_get('co', V); V = V.reshape(-1, 3)
me.calc_loop_triangles(); L = np.zeros(len(me.loop_triangles)*3, int); me.loop_triangles.foreach_get('vertices', L); F = L.reshape(-1, 3)
print('maschera', len(V), 'vertici', len(F), 'triangoli', flush=True)
bvh = BVHTree.FromPolygons(V.tolist(), F.tolist(), all_triangles=True); print('BVH pronto', flush=True)
del L

def smooth(a, s):
    t = np.arange(-int(4*s), int(4*s)+1); g = np.exp(-t*t/(2*s*s)); g /= g.sum()
    return np.real(np.fft.ifft(np.fft.fft(a)*np.fft.fft(g, len(a))*np.exp(2j*math.pi*np.fft.fftfreq(len(a))*(len(t)//2))))
def maxf(a, w): return np.max([np.roll(a, i) for i in range(-w, w+1)], axis=0)
def hits(q, d, lim=170.0):
    # raggio dal vuoto interno: prima parete, poi fine del materiale (salta i solchi sotto 2 mm)
    h = bvh.ray_cast(q, d, lim)
    if h[0] is None: return None
    ri = h[3]; ro = None; s = ri
    for _ in range(8):
        h2 = bvh.ray_cast(Vector(q)+d*(s+1e-3), d, 45.0)
        if h2[0] is None: break
        out = s+1e-3+h2[3]; ro = out
        h3 = bvh.ray_cast(Vector(q)+d*(out+1e-3), d, 2.0)
        if h3[0] is None: break
        s = out+1e-3+h3[3]
    return ri, (ro if ro is not None else ri+3.0)
def polar(C, n, e1, e2, d):
    q = Vector(C+n*d); ri = np.full(NA, np.nan); ro = np.full(NA, np.nan)
    for i, t in enumerate(TH):
        h = hits(q, Vector(e1*math.cos(t)+e2*math.sin(t)))
        if h: ri[i], ro[i] = h
    return ri, ro
def fill(a):
    bad = np.isnan(a)
    if bad.any(): a = a.copy(); a[bad] = np.nanmax(a)
    return a
def centre(C, n, e1, e2):
    for _ in range(4):
        ri, _ = polar(C, n, e1, e2, 0.0); ri = fill(ri)
        x = ri*np.cos(TH); y = ri*np.sin(TH); cr = x*np.roll(y, -1)-np.roll(x, -1)*y; A = cr.sum()/2
        C = C+e1*(((x+np.roll(x, -1))*cr).sum()/(6*A))+e2*(((y+np.roll(y, -1))*cr).sum()/(6*A))
    return C
def fit(P):
    C = P.mean(0); _, _, Vt = np.linalg.svd(P-C); return C, Vt[2], Vt[0]
def frame(n, e1):
    e1 = e1-n*(e1@n); e1 /= np.linalg.norm(e1); return e1, np.cross(n, e1)

TR = json.load(open(TRACE))     # anelli della base delle corna dopo la scultura dell'utente, uno per lato (non speculari)
Cl, nl, e1l = fit(np.array(TR['sx'])); nl = -nl if nl[0] > 0 else nl
Cr, nr, e1r = fit(np.array(TR['dx'])); nr = -nr if nr[0] < 0 else nr
# corno in alto: nessun tracciato. Asse dai centri delle sezioni orizzontali, piano appena sopra l'incavo dietro al corno
zs = (48.0, 55.0, 62.0, 70.0); cs = []; c = np.array([SYM, -91.2, 48.0]); z_ = np.array([0, 0, 1.0]); ex, ey = frame(z_, np.array([1.0, 0, 0]))   # quote della versione x1.2
for z in zs:
    c = c.copy(); c[2] = z; c = centre(c, z_, ex, ey); cs.append(c)
cs = np.array(cs); ax = cs.mean(0); _, _, Vt = np.linalg.svd(cs-ax); nt = Vt[0]; nt = -nt if nt[2] < 0 else nt
print('centri corno alto', cs.round(1).tolist(), 'asse', nt.round(3), flush=True)
Ct = cs[0]
PLANES = [('sx', Cl, nl, e1l, BIG), ('dx', Cr, nr, e1r, BIG), ('alto', Ct, nt, np.array([1.0, 0, 0]), TOP)]

def loft(name, prof):
    # prof: matrice (NA, punti, 2) di (raggio, quota) gia' nel sistema del piano; si chiude in entrambe le direzioni
    bm = bmesh.new(); C, n, e1, e2, R, Z = prof; np_ = R.shape[1]; vs = []
    for i, t in enumerate(TH):
        rad = e1*math.cos(t)+e2*math.sin(t)
        vs.append([bm.verts.new(C+rad*R[i, j]+n*Z[i, j]) for j in range(np_)])
    for i in range(NA):
        a_, b_ = vs[i], vs[(i+1) % NA]
        for j in range(np_): bm.faces.new((a_[j], a_[(j+1) % np_], b_[(j+1) % np_], b_[j]))
    return obj_from(name, bm)
def lathe(bm, p, n, e1, e2, prof, N=32):
    rs = []
    for r, d in prof: rs.append([bm.verts.new(p+n*d+(e1*math.cos(2*math.pi*i/N)+e2*math.sin(2*math.pi*i/N))*r) for i in range(N)])
    for a_, b_ in zip(rs, rs[1:]):
        for i in range(N): bm.faces.new((a_[i], a_[(i+1) % N], b_[(i+1) % N], b_[i]))
    bm.faces.new(rs[0][::-1]); bm.faces.new(rs[-1])
def obj_from(name, bm):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    vol = bm.calc_volume(signed=True)
    if vol < 0: bmesh.ops.reverse_faces(bm, faces=bm.faces)
    m = bpy.data.meshes.new(name); bm.to_mesh(m); nm = sum(1 for e in bm.edges if not e.is_manifold); bm.free()
    c = bpy.data.objects.new(name, m); bpy.context.scene.collection.objects.link(c)
    print(' ', name, 'volume', round(abs(vol)), 'non-manifold', nm, flush=True)
    if nm: raise RuntimeError('cutter non chiuso: '+name)
    return c
def boolean(tgt, cut, op):
    n0 = len(tgt.data.polygons); v0 = len(tgt.data.vertices); md = tgt.modifiers.new('b', 'BOOLEAN'); md.operation = op; md.object = cut; md.solver = 'MANIFOLD'
    bpy.context.view_layer.objects.active = tgt
    with bpy.context.temp_override(object=tgt, active_object=tgt, selected_objects=[tgt]): bpy.ops.object.modifier_apply(modifier=md.name)
    print(op, cut.name, n0, '->', len(tgt.data.polygons), flush=True)
    if len(tgt.data.polygons) == n0 and len(tgt.data.vertices) == v0: raise RuntimeError('booleana senza effetto: '+cut.name)
    bpy.data.objects.remove(cut)
def join(name, objs):
    bm = bmesh.new()
    for c in objs: bm.from_mesh(c.data); bpy.data.objects.remove(c)
    m = bpy.data.meshes.new(name); bm.to_mesh(m); bm.free(); c = bpy.data.objects.new(name, m); bpy.context.scene.collection.objects.link(c); return c

H = np.load(HEAD); headbvh = BVHTree.FromPolygons(H.tolist(), np.load(HEAD.replace('head_w', 'head_f')).tolist(), all_triangles=True); flanges = []; cuts = []; sockets = []; pegs = []; info = []
for name, C, n, e1, Q in PLANES:
    e1, e2 = frame(n, e1); C = centre(C, n, e1, e2); print('PIANO', name, 'centro', C.round(1), 'normale', n.round(3), flush=True)
    T, W = Q['T'], Q['W']; D = T+W; ds = np.linspace(D, -D, int(2*D/2)+1)
    ri0, ro0 = polar(C, n, e1, e2, 0.0); miss = int(np.isnan(ri0).sum()); ri0 = fill(ri0); ro0 = fill(ro0)
    Rs = smooth(ri0, 3); RO = smooth(ro0, 3); wall = ro0-ri0
    print('  raggio interno', round(ri0.min(), 1), round(ri0.max(), 1), 'esterno', round(ro0.min(), 1), round(ro0.max(), 1), 'parete', round(wall.min(), 1), round(np.median(wall), 1), round(wall.max(), 1), 'raggi a vuoto', miss, flush=True)
    if wall.min() < 1.0: print('  ATTENZIONE parete sottile', flush=True)
    Rc = smooth(ri0, 20); ROm = RO.copy(); rows = []                     # bordo interno della flangia pulito, non segue le increspature della parete
    # dove passa la testa (orecchio) la flangia si ritira: resta un labbro di 2 mm attaccato alla parete
    need = Rc-W
    for d in np.arange(-D, D+0.1, 1.5):
        for i, t in enumerate(TH):
            rad = e1*math.cos(t)+e2*math.sin(t); hh = headbvh.ray_cast(Vector(C+n*d+rad*(Rc[i]+1.0)), Vector(-rad), Rc[i]+1.0)
            if hh[0] is not None: need[i] = max(need[i], Rc[i]+1.0-hh[3]+1.5-max(0.0, abs(d)-T))
    Rf = np.minimum(smooth(maxf(np.minimum(need, Rc-2.0), 4), 6), Rc-2.0); free = Rf <= Rc-W+0.3
    print('  flangia ritirata su', round(100*(1-free.mean())), '% del giro', flush=True)
    placed = []; hw = int((Q['PR']+1.5)/Rc.mean()*NA/(2*math.pi))+1; sep = int(25/360*NA)
    for d in ds:
        ri, ro = polar(C, n, e1, e2, float(d)); ri = fill(ri); ro = fill(ro)
        if abs(d) <= 2.5: ROm = np.maximum(ROm, ro)
        ri = np.minimum(ri, Rs+10.0)                        # dove il corno si apre nel cappuccio la flangia non insegue la parete
        e = np.clip(0.5*(ro-ri), 0.3, 1.5); rows.append(np.maximum(smooth(ri+e, 1.5), Rf+1.0))
    R = np.column_stack([Rf, Rf]+rows); Z = np.column_stack([np.full(NA, -T), np.full(NA, T)]+[np.full(NA, d) for d in ds])
    flanges.append(loft('flangia_'+name, (C, n, e1, e2, R, Z)))
    Rm = maxf(ROm, 4)+3.0; zo = K+CO+(Rm-RO+CO)
    R = np.column_stack([Rf+CI, RO-CO, Rm, Rm, RO-CO, Rf+CI, Rf-1.0, Rf-1.0])
    Z = np.column_stack([np.full(NA, K), np.full(NA, K), zo, -zo, np.full(NA, -K), np.full(NA, -K), np.full(NA, -(K+CI+1.0)), np.full(NA, K+CI+1.0)])
    cuts.append(loft('taglio_'+name, (C, n, e1, e2, R, Z)))
    for a_ in Q['ang']:
        i0 = int(a_/360*NA)%NA                                                    # il piolo va dove la flangia e' intera, lontano dagli altri
        i = next((j % NA for k in range(0, NA//2) for j in (i0+k, i0-k) if free[np.arange(j-hw, j+hw+1) % NA].all() and all(min((j-q) % NA, (q-j) % NA) >= sep for q in placed)), None)
        if i is None: print('  piolo', a_, 'senza posto', flush=True); continue
        placed.append(i); print('  piolo', a_, 'gradi ->', round(float(i)/NA*360), flush=True); r = Rc[i]-W/2; rad = e1*math.cos(TH[i])+e2*math.sin(TH[i]); p = C+rad*r
        bm = bmesh.new(); s = Q['PR']+GAP; lathe(bm, p, n, e1, e2, [(s+0.5, 0.0), (s, 0.5), (s, Q['PL']+GAPZ)]); sockets.append(obj_from(f'sede_{name}_{a_}', bm))
        bm = bmesh.new(); s = Q['PR']; lathe(bm, p, n, e1, e2, [(s, -3.0), (s, Q['PL']-0.6), (s-0.6, Q['PL'])]); pegs.append(obj_from(f'piolo_{name}_{a_}', bm))
    dd = (H-C)@n; xh = (H-C)@e1; yh = (H-C)@e2; rad_ = np.hypot(xh, yh); ih = (np.round(np.arctan2(yh, xh)%(2*math.pi)/(2*math.pi)*NA).astype(int))%NA
    pen = rad_-(Rf[ih]+np.maximum(0, np.abs(dd)-T)); mf = (np.abs(dd) < D)&(pen > 0)&(rad_ < Rs[ih])
    print('  Head dentro la flangia', int(mf.sum()), 'quanto dentro', round(float(pen[mf].max()), 1) if mf.any() else 0, 'quota sul piano', (round(float(dd[mf].min()), 1), round(float(dd[mf].max()), 1)) if mf.any() else None, flush=True)
    info.append((name, C, n, e1, e2, float(RO.max())))

sc = bpy.context.scene; sc.render.engine = 'BLENDER_WORKBENCH'; sc.render.resolution_x = 700; sc.render.resolution_y = 700
sc.display.shading.light = 'STUDIO'; sc.display.shading.show_cavity = True; sc.render.image_settings.file_format = 'JPEG'
cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam')); sc.collection.objects.link(cam); sc.camera = cam; cam.data.type = 'ORTHO'; cam.data.clip_end = 4000
for f_ in flanges+cuts+sockets+pegs: f_.hide_render = True
name, C, n, e1, e2, rm = info[0]; d_ = Vector(n).normalized(); cam.location = Vector(C)+d_*1200; cam.rotation_euler = (-d_).to_track_quat('-Z', 'Y').to_euler(); cam.data.ortho_scale = rm*2.6; cam.data.clip_start = 1200.2
sc.render.filepath = os.path.join(OUT, 'anteprima_sx_prima.jpg'); bpy.ops.render.render(write_still=True); cam.data.clip_start = 0.1
boolean(o, join('flange', flanges), 'UNION')
boolean(o, join('sedi', sockets), 'DIFFERENCE')
boolean(o, join('tagli', cuts), 'DIFFERENCE')
bpy.ops.object.select_all(action='DESELECT'); o.select_set(True); bpy.context.view_layer.objects.active = o
bpy.ops.object.mode_set(mode='EDIT'); bpy.ops.mesh.select_all(action='SELECT'); bpy.ops.mesh.separate(type='LOOSE'); bpy.ops.object.mode_set(mode='OBJECT')
parts = [p for p in bpy.context.selected_objects if p.type == 'MESH']
print('pezzi', sorted(len(p.data.vertices) for p in parts)[-8:], len(parts), flush=True)
arr = {}
for p in parts:
    a_ = np.zeros(len(p.data.vertices)*3); p.data.vertices.foreach_get('co', a_); arr[p] = a_.reshape(-1, 3)
named = {}
for name, C, n, e1, e2, rm in info:
    best = None; bc = 0
    for p, a_ in arr.items():
        d = (a_-C)@n; r_ = np.linalg.norm(a_-C-np.outer(d, n), axis=1); c_ = int(((d > 0) & (d < 3) & (r_ < rm+1)).sum())
        if c_ > bc: best, bc = p, c_
    named[name] = best; best.name = 'Corno_'+name; print('corno', name, 'vertici', len(best.data.vertices), 'dimensioni', [round(x) for x in best.dimensions], flush=True)
rest = [p for p in parts if p not in named.values()]
rest.sort(key=lambda p: len(p.data.vertices), reverse=True); body = rest[0]; body.name = 'Corpo'; print('corpo', len(body.data.vertices), [round(x) for x in body.dimensions], 'altri pezzi', [len(p.data.vertices) for p in rest[1:]], flush=True)
boolean(body, join('pioli', pegs), 'UNION')
for p in [body]+list(named.values()):
    bm = bmesh.new(); bm.from_mesh(p.data); nm = sum(1 for e in bm.edges if not e.is_manifold); v = bm.calc_volume(signed=True); bm.free(); print('FINALE', p.name, 'non-manifold', nm, 'volume', round(v), 'misure', [round(x, 1) for x in p.dimensions], flush=True)
    bpy.ops.object.select_all(action='DESELECT'); p.select_set(True); bpy.context.view_layer.objects.active = p
    bpy.ops.wm.stl_export(filepath=os.path.join(OUT, p.name+'.stl'), export_selected_objects=True, global_scale=1.0)
for p in rest[1:]:
    c_ = arr[p].mean(0); print('pezzo piccolo tolto', len(p.data.vertices), [round(x, 1) for x in p.dimensions], 'dal piano piu vicino', round(min(abs(float((c_-C)@n)) for _, C, n, *_ in info), 1), 'mm', 'scarto dal centro', [round(float(np.linalg.norm(c_-C))) for _, C, *_ in info], flush=True)
    parts.remove(p); bpy.data.objects.remove(p)
# prova di montaggio: a pezzi in posizione, corpo e corna non devono toccarsi da nessuna parte
for name, h_ in named.items():
    t_ = h_.copy(); t_.data = h_.data.copy(); bpy.context.scene.collection.objects.link(t_); md = t_.modifiers.new('b', 'BOOLEAN'); md.operation = 'INTERSECT'; md.object = body; md.solver = 'MANIFOLD'
    bpy.context.view_layer.objects.active = t_
    with bpy.context.temp_override(object=t_, active_object=t_, selected_objects=[t_]): bpy.ops.object.modifier_apply(modifier=md.name)
    print('MONTAGGIO', name, 'facce in comune col corpo', len(t_.data.polygons), flush=True); bpy.data.objects.remove(t_)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'maschera_tagliata.blend'))
print('SALVATO', flush=True)

# anteprime: le facce di taglio dei due lati, e l'esploso
def shot(fn, c, d, w, show):
    for p in parts: p.hide_render = p not in show
    d = Vector(d).normalized(); cam.location = Vector(c)+d*1200; cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler(); cam.data.ortho_scale = w
    sc.render.filepath = os.path.join(OUT, fn); bpy.ops.render.render(write_still=True)
for name, C, n, e1, e2, rm in info:
    shot(f'anteprima_{name}_corpo.jpg', C, n, rm*2.6, [body]); shot(f'anteprima_{name}_corno.jpg', C, -n, rm*2.6, [named[name]])
for name, C, n, *_ in info:
    named[name].location = Vector(n*70);
bpy.context.view_layer.update()
shot('anteprima_esploso.jpg', (300, 0, 0), (0.25, -1, 0.3), 620, [body]+list(named.values()))
print('FINE', flush=True)
