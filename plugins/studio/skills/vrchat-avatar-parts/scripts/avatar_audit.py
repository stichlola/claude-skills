"""blender -b --factory-startup AVATAR.blend --python avatar_audit.py -- [collection=NAME] [budget=70000] -> read-only check against the VRChat PC limits, exit 1 on PROBLEM
Counts triangles (modifiers applied), skinned/basic meshes, material slots, bones and estimated texture memory, gives the
rank of each, then lists what breaks an avatar: missing visemes, unapplied scale, more than 4 weights, vertices with no
weight, shape keys not at 0. Never saves. Unity's SDK has the last word on the rank (PhysBones are only set there)."""
import bpy, sys
from collections import Counter

# https://creators.vrchat.com/avatars/avatar-performance-ranking-system/ (read 2026-12-30): Excellent, Good, Medium, Poor
LIMITS = {'triangles': (32000, 70000, 70000, 70000), 'skinned meshes': (1, 2, 8, 16), 'basic meshes': (4, 8, 16, 24),
          'material slots': (4, 8, 16, 32), 'bones': (75, 150, 256, 400), 'texture MB (est.)': (40, 75, 110, 150)}
RANKS = ('Excellent', 'Good', 'Medium', 'Poor', 'Very Poor')
VISEMES = ['vrc.v_' + v for v in 'sil pp ff th dd kk ch ss nn rr aa e ih oh ou'.split()]
args = dict(a.split('=', 1) for a in (sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []) if '=' in a)
budget = int(args.get('budget', 70000))
if 'collection' in args:
    if args['collection'] not in bpy.data.collections:
        sys.exit('no collection %r; there are: %s' % (args['collection'], ', '.join(c.name for c in bpy.data.collections)))
    objs = list(bpy.data.collections[args['collection']].all_objects)
else:
    objs = [o for o in bpy.context.scene.objects if o.visible_get()]
meshes = [o for o in objs if o.type == 'MESH']
if not meshes:
    sys.exit('PROBLEM no mesh to check')
dg = bpy.context.evaluated_depsgraph_get()
num, problems, notes, images, keys = Counter(), [], [], set(), set()


def walk(tree, seen):
    for n in tree.nodes:
        if n.type == 'TEX_IMAGE' and n.image:
            images.add(n.image)
        elif n.type == 'GROUP' and n.node_tree and n.node_tree not in seen:
            seen.add(n.node_tree); walk(n.node_tree, seen)


print('%-32s %9s %5s %6s' % ('object', 'triangles', 'slots', 'keys'))
rows = []
for o in meshes:
    ev = o.evaluated_get(dg); m = ev.to_mesh(); m.calc_loop_triangles(); t = len(m.loop_triangles); ev.to_mesh_clear()
    arm = [x.object for x in o.modifiers if x.type == 'ARMATURE' and x.object]
    kb = o.data.shape_keys.key_blocks if o.data.shape_keys else []
    slots = max(1, len(o.material_slots))
    rows.append((t, o.name, slots, len(kb)))
    num['triangles'] += t; num['material slots'] += slots
    num['skinned meshes' if arm or kb else 'basic meshes'] += 1
    keys |= {k.name for k in kb}
    on = [k.name for k in kb[1:] if abs(k.value) > 1e-4]
    if on: problems.append('%s: shape keys not at 0: %s' % (o.name, ', '.join(on[:5])))
    if any(abs(s - 1) > 1e-3 for s in o.scale): problems.append('%s: scale not applied %s' % (o.name, tuple(round(s, 3) for s in o.scale)))
    for s in o.material_slots:
        if s.material and s.material.node_tree: walk(s.material.node_tree, {s.material.node_tree})
        elif not s.material: problems.append('%s: empty material slot' % o.name)
    if arm:
        deform = {g.index for g in o.vertex_groups if g.name in arm[0].data.bones}
        n = [sum(1 for g in v.groups if g.group in deform and g.weight > 1e-4) for v in o.data.vertices]
        if n.count(0): problems.append('%s: %d vertices follow no bone' % (o.name, n.count(0)))
        over = sum(1 for x in n if x > 4)
        if over: problems.append('%s: %d vertices with more than 4 bones' % (o.name, over))
for r in sorted(rows, reverse=True): print('%-32s %9d %5d %6d' % (r[1][:32], r[0], r[2], r[3]))
arms = {x.object for o in meshes for x in o.modifiers if x.type == 'ARMATURE' and x.object}
num['bones'] = sum(len(a.data.bones) for a in arms)
if len(arms) > 1: problems.append('%d armatures: the export needs one' % len(arms))
if not arms: notes.append('no armature yet: rig checks skipped')
# compressed BC7/DXT5 = 1 byte per pixel, +1/3 for mipmaps
num['texture MB (est.)'] = round(sum(i.size[0] * i.size[1] for i in images) * 4 / 3 / 2**20)
if arms:
    miss = [v for v in VISEMES if v not in keys]
    if miss: problems.append('%d of 15 visemes missing: %s' % (len(miss), ', '.join(miss)))
if num['triangles'] > budget: problems.append('%d triangles over the budget of %d' % (num['triangles'] - budget, budget))
print(); worst = 0
for k, lim in LIMITS.items():
    r = next((i for i, l in enumerate(lim) if num[k] <= l), 4); worst = max(worst, r)
    print('%-18s %8d   %s' % (k, num[k], RANKS[r]))
print('RANK (estimate, without PhysBones): %s' % RANKS[worst])
for n in notes: print('NOTE', n)
for p in problems: print('PROBLEM', p)
if not problems: print('all right')
sys.stdout.flush()
sys.exit(1 if problems else 0)
