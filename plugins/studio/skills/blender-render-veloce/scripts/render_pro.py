# Render "da catalogo" veloce in Cycles. Da importare (exec) in uno script Blender di background:
#   exec(open(r'.../render_pro.py', encoding='utf-8-sig').read()); setup_pro(bpy.context.scene, hdri='studio')
# Ricetta: GPU se c'e', campionamento adattivo con soglia, denoise OpenImageDenoise con passi albedo+normali,
# rimbalzi ridotti, caustiche spente, clamp sull'indiretta, HDRI studio incluso in Blender (niente download), AgX.
import bpy, os, glob

def gpu_on(sc):
    try:
        cp = bpy.context.preferences.addons['cycles'].preferences
        for t in ('OPTIX', 'CUDA', 'HIP', 'ONEAPI', 'METAL'):
            try:
                cp.compute_device_type = t; cp.get_devices()
                devs = [d for d in cp.devices if d.type == t]
                if devs:
                    for d in cp.devices: d.use = d.type == t
                    sc.cycles.device = 'GPU'; return t
            except TypeError: pass
    except Exception: pass
    sc.cycles.device = 'CPU'; return 'CPU'

def studio_hdri(nome):
    base = os.path.dirname(bpy.app.binary_path)
    f = glob.glob(os.path.join(base, '*', 'datafiles', 'studiolights', 'world', nome + '.exr'))
    return f[0] if f else None

def setup_pro(sc, hdri='studio', forza=0.8, ruota_z=0.0, campioni=256, soglia=0.02, risoluzione=(2000, 2000),
              trasparenza=False, vetro=False, fondo=None):
    """fondo=None: HDRI visibile in camera; fondo=(r,g,b): colore piatto in camera, HDRI solo per la luce."""
    try: sc.render.engine = 'CYCLES'
    except TypeError: pass
    dev = gpu_on(sc); c = sc.cycles
    c.samples = campioni; c.use_adaptive_sampling = True; c.adaptive_threshold = soglia; c.adaptive_min_samples = 0
    c.use_denoising = True
    for k, v in (('denoiser', 'OPENIMAGEDENOISE'), ('denoising_input_passes', 'RGB_ALBEDO_NORMAL'),
                 ('denoising_prefilter', 'ACCURATE'), ('denoising_quality', 'HIGH'), ('denoising_use_gpu', True)):
        try: setattr(c, k, v)
        except Exception: pass
    # rimbalzi: pochi per diffuso/lucido, di piu' solo se c'e' vetro/resina trasparente
    c.max_bounces = 12 if vetro else 6; c.diffuse_bounces = 2; c.glossy_bounces = 3
    c.transmission_bounces = 10 if vetro else 2; c.transparent_max_bounces = 8; c.volume_bounces = 0
    c.caustics_reflective = False; c.caustics_refractive = False; c.blur_glossy = 1.0
    c.sample_clamp_direct = 0.0; c.sample_clamp_indirect = 5.0
    c.use_light_tree = True
    sc.render.use_persistent_data = True                      # BVH e shader riusati fra un render e l'altro
    try: c.use_auto_tile = True; c.tile_size = 2048
    except Exception: pass
    sc.render.resolution_x, sc.render.resolution_y = risoluzione; sc.render.resolution_percentage = 100
    sc.render.film_transparent = trasparenza
    try: sc.view_settings.view_transform = 'AgX'; sc.view_settings.look = 'AgX - Medium High Contrast'
    except TypeError: pass
    # mondo: HDRI studio di Blender per luce e riflessi
    w = sc.world or bpy.data.worlds.new('mondo_pro'); sc.world = w; w.use_nodes = True; nt = w.node_tree; nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputWorld'); bg = nt.nodes.new('ShaderNodeBackground'); bg.inputs['Strength'].default_value = forza
    p = studio_hdri(hdri)
    if p:
        env = nt.nodes.new('ShaderNodeTexEnvironment'); env.image = bpy.data.images.load(p, check_existing=True)
        mp = nt.nodes.new('ShaderNodeMapping'); tc = nt.nodes.new('ShaderNodeTexCoord'); mp.inputs['Rotation'].default_value[2] = ruota_z
        nt.links.new(tc.outputs['Generated'], mp.inputs['Vector']); nt.links.new(mp.outputs['Vector'], env.inputs['Vector'])
        nt.links.new(env.outputs['Color'], bg.inputs['Color'])
    if fondo is not None:   # in camera colore piatto, la luce resta quella dell'HDRI
        lp = nt.nodes.new('ShaderNodeLightPath'); bg2 = nt.nodes.new('ShaderNodeBackground'); bg2.inputs['Color'].default_value = (*fondo, 1)
        mix = nt.nodes.new('ShaderNodeMixShader')
        nt.links.new(lp.outputs['Is Camera Ray'], mix.inputs['Fac']); nt.links.new(bg.outputs[0], mix.inputs[1]); nt.links.new(bg2.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs['Surface'])
    else:
        nt.links.new(bg.outputs[0], out.inputs['Surface'])
    print('RENDER_PRO', dev, 'hdri', bool(p), 'campioni', campioni, 'soglia', soglia)
    return dev

def resina(m, colore, trasmissione=0.6, rugosita=0.08, sss=0.0):
    """Resina semi-trasparente credibile: trasmissione parziale + coat lucido. Con vetro=True in setup_pro."""
    m.use_nodes = True; b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    for k, v in (('Base Color', (*colore, 1)), ('Roughness', rugosita), ('IOR', 1.54), ('Transmission Weight', trasmissione),
                 ('Subsurface Weight', sss), ('Coat Weight', 0.6), ('Coat Roughness', 0.03), ('Alpha', 1.0)):
        if k in b.inputs: b.inputs[k].default_value = v
    try: m.surface_render_method = 'DITHERED'
    except Exception: pass
