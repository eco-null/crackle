"""Path traces the room's light once and keeps it: irradiance over pi (radiosity per albedo), linear RGB, half floats.

python bake.py prep  ROOM.blend DIR          lays out the lightmaps, joins what shares one, writes DIR/bake.blend and DIR/geo_*.npz
python bake.py light DIR PASS SPP SCALE [T]  SCALE: 1 for the full lightmaps; PASS: S (lamps, candles, dusk) or F0 F1 F2 (the fire burning left, middle, right), T threads
python bake.py clean DIR [PASS ...]          removes the last noise and fills the gaps between the charts

Two atlases, A for the room and B for the furniture; V, the light on each vertex of the small things; G, a coarse grid of light
through the air of the room, six ways, from which the page learns where light comes from (for the relief of its materials).
"""
import json, math, os, sys, time
import bpy, bmesh
import numpy as np
from mathutils import Vector
from common import *
from shell import X0, X1, Y0, Y1, H

GRID = (22, 21, 9)                                        # x, y, z cells of the coarse grid
GAP = .012                                                # half a probe
LEAN = .75                                                # how far a surface leans, see lean()


def looks(out):
    """What each material is made of, for the packer: DIR/looks.json, and the pictures that came inside a model as files of their own."""
    def image(im):
        if im.packed_file:
            f = f'{out}/pictures/{bpy.path.clean_name(im.name)}-{len(im.packed_file.data)}.{im.file_format.lower()}'; os.makedirs(f'{out}/pictures', exist_ok=True)
            if not os.path.exists(f): open(f, 'wb').write(im.packed_file.data)
            return f
        return bpy.path.abspath(im.filepath)
    def back(sock):
        """The picture that feeds a socket, whatever lies between, and which channel of it."""
        ch = None
        while sock.is_linked:
            l = sock.links[0]; n = l.from_node
            if n.type == 'TEX_IMAGE': return image(n.image), ('A' if l.from_socket.name == 'Alpha' else ch)
            if n.type == 'SEPARATE_COLOR': ch = {'Red': 'R', 'Green': 'G', 'Blue': 'B'}[l.from_socket.name]
            nxt = [i for i in n.inputs if i.is_linked and i.type in ('RGBA', 'VALUE', 'VECTOR')]
            if not nxt: return None, None
            sock = nxt[0]
        return None, None
    L = {}
    for m in bpy.data.materials:
        if not m.use_nodes: continue
        b = next((n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if b is None: continue
        i = b.inputs; own = json.loads(m['pbr']) if 'pbr' in m else {}
        d = dict(color=back(i['Base Color'])[0] or list(i['Base Color'].default_value)[:3], alpha=list(back(i['Alpha'])) if back(i['Alpha'])[0] else None, tint=own.get('tint') if isinstance(own.get('color'), str) else None)
        for k, s in (('rough', 'Roughness'), ('metal', 'Metallic')):
            f, c = back(i[s]); by = next((l.from_node for l in i[s].links), None); d[k] = [f, c or 'R'] if f else i[s].default_value
            if by and by.type == 'MATH' and by.operation == 'MULTIPLY' and any(not q.is_linked and q.enabled and q.default_value < .01 for q in by.inputs[:2]): d[k] = 0.       # a glTF names one picture for both and takes the metal in it times nought: a painting is no metal
        nm = next((l.from_node for l in i['Normal'].links), None); d['normal'] = back(i['Normal'])[0]; d['bump'] = nm.inputs['Strength'].default_value if nm and nm.type == 'NORMAL_MAP' else 1
        d.update(transmission=i['Transmission Weight'].default_value, coat=i['Coat Weight'].default_value, sheen=i['Sheen Weight'].default_value, two=not m.use_backface_culling, emit=own['emit'] if isinstance(own.get('emit'), str) else [*i['Emission Color'].default_value][:3] if i['Emission Strength'].default_value and own.get('emit') else None, emit_strength=own.get('emit_strength', 0), glow=m.get('glow'))
        L[m.name] = d
    json.dump(L, open(f'{out}/looks.json', 'w'), indent=1); print('looks', len(L))


def grid_points():
    nx, ny, nz = GRID; f = lambda a, b, n: a + (b - a) * (np.arange(n) + .5) / n
    return np.stack(np.meshgrid(f(X0, X1, nx), f(Y0, Y1, ny), f(0, H, nz), indexing='ij'), -1).reshape(-1, 3)


def arrays(o):
    me = o.data; me.calc_loop_triangles(); n = len(me.vertices); m = len(me.loop_triangles)
    v = np.empty(n * 3, np.float32); me.vertices.foreach_get('co', v); t = np.empty(m * 3, np.int32); me.loop_triangles.foreach_get('vertices', t)
    l = np.empty(m * 3, np.int32); me.loop_triangles.foreach_get('loops', l); return v.reshape(-1, 3), t.reshape(-1, 3), l.reshape(-1, 3)


def triangulate(o):
    if o.data.shape_keys: o.shape_key_clear()
    bm = bmesh.new(); bm.from_mesh(o.data); bm.normal_update()
    bmesh.ops.dissolve_degenerate(bm, dist=1e-6, edges=bm.edges)
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3]); bm.to_mesh(o.data); bm.free()
    uv = o.data.uv_layers
    if not uv: uv.new(name='UVMap')
    while len(uv) > 1: uv.remove(uv[1])
    uv[0].name = 'UVMap'


def unseen(objs, solid):
    """Marks the faces nobody can see from anywhere a person's eyes could be: undersides, backs against a wall, what lies inside a chair.
    They still stop light, but get no place in a lightmap and are left out of the page's meshes."""
    from mathutils.bvhtree import BVHTree
    V, T, n = [], [], 0
    for o in solid: v, t, _ = arrays(o); V.append(v); T.append(t + n); n += len(v)
    tree = BVHTree.FromPolygons(np.concatenate(V).tolist(), np.concatenate(T).tolist(), all_triangles=True)
    rng = np.random.default_rng(5); eyes = np.stack([rng.uniform(X0 + .3, X1 - .2, 260), rng.uniform(Y0 + .2, Y1 - .5, 260), rng.uniform(.35, 2.35, 260)], 1); cast = tree.ray_cast; total = gone = 0
    for o in objs:
        v, t, _ = arrays(o); a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]; nr = np.cross(b - a, c - a); nr /= np.linalg.norm(nr, axis=1, keepdims=True) + 1e-12; hid = np.zeros(len(t), bool)
        for k in range(len(t)):
            m = nr[k]; seen = False
            for w in ((.34, .33, .33), (.8, .1, .1), (.1, .8, .1), (.1, .1, .8)):
                p = a[k] * w[0] + b[k] * w[1] + c[k] * w[2] + m * .0015; d = eyes - p; dist = np.linalg.norm(d, axis=1); f = (d @ m) / dist; go = np.nonzero(f > .05)[0]
                if len(go) == 0: break
                go = go[np.argsort(-f[go] + rng.random(len(go)) * .8)][:22]; q = Vector(p)
                for i in go:
                    if cast(q, Vector(d[i] / dist[i]), float(dist[i]))[0] is None: seen = True; break
                if seen: break
            if not seen:                                                                       # once more and slower: the first eyes may all stand behind one armchair
                for w in ((.34, .33, .33), (.6, .2, .2)):
                    p = a[k] * w[0] + b[k] * w[1] + c[k] * w[2] + m * .0025; d = eyes - p; dist = np.linalg.norm(d, axis=1); go = np.nonzero((d @ m) / dist > .03)[0][:130]; q = Vector(p)
                    for i in go:
                        if cast(q, Vector(d[i] / dist[i]), float(dist[i]))[0] is None: seen = True; break
                    if seen: break
            hid[k] = not seen
        # a neighbour of something visible stays: its edge can be seen
        vis = np.zeros(len(v), bool); vis[t[~hid].reshape(-1)] = True; hid &= ~vis[t].any(1); vis[t[~hid].reshape(-1)] = True; hid &= ~vis[t].any(1); x = o.data.attributes.new('hidden', 'INT', 'FACE'); x.data.foreach_set('value', hid.astype(np.int32)); total += len(hid); gone += hid.sum()
    print('unseen', gone, 'of', total, flush=True)


def unwrap(objs, size, fill=.70):
    """A second UV map, LM: every spot of every object has its own place in one square."""
    import xatlas
    at = xatlas.Atlas(); area = 0; loops = []
    for o in objs:
        v, t, l = arrays(o); h = np.empty(len(o.data.polygons), np.int32); o.data.attributes['hidden'].data.foreach_get('value', h); t, l = t[h == 0], l[h == 0]; d = float(o['dens']); e = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]); area += .5 * np.linalg.norm(e, axis=1).sum() * d * d
        if len(t) == 0: t, l = np.array([[0, 1, 2]]), np.array([[0, 1, 2]])
        at.add_mesh(v * d, t.astype(np.uint32)); loops.append(l)
    c = xatlas.ChartOptions(); c.max_iterations = 2; c.normal_deviation_weight = 2.; c.max_cost = 3.; p = xatlas.PackOptions(); p.padding = 3; p.bilinear = True; p.texels_per_unit = math.sqrt(size * size * fill / area); p.rotate_charts = True; p.bruteForce = False
    t0 = time.time(); at.generate(c, p); W, Hh = at.width, at.height; print('atlas', W, Hh, 'charts', at.chart_count, 'filled', round(at.utilization, 3), 'texel', round(1 / p.texels_per_unit * 1000, 1), 'mm', round(time.time() - t0, 1), 's', flush=True)
    for i, o in enumerate(objs):
        vm, idx, uvs = at.get_mesh(i); lm = o.data.uv_layers.new(name='LM'); a = np.zeros(len(o.data.loops) * 2, np.float32).reshape(-1, 2)
        a[loops[i].reshape(-1)] = uvs[idx.reshape(-1)]; lm.data.foreach_set('uv', a.reshape(-1))
    return W, Hh


def fine(o):
    """Small things keep their light in their corners: a loudspeaker's side with four of them knows nothing of the shade across it. Long edges are cut, where they can be seen."""
    longest = 9 if o.name.endswith('.shade') else .042 if o.name.startswith(('speaker', 'receiver', 'reading', 'open_book')) else .20 if o.name.startswith(('rack', 'curtain_rod', 'fire_tools', 'B07HSGP')) else .045 if 'picture_frame' in o.name else .10 if o.name.startswith(('B07', 'mantel', 'curtain', 'log_', 'console', 'record')) else .13; me = o.data; co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3) @ np.array(o.matrix_world.to_3x3()).T; e = np.empty(len(me.edges) * 2, np.int32); me.edges.foreach_get('vertices', e); e = e.reshape(-1, 2)
    if not len(e) or np.linalg.norm(co[e[:, 0]] - co[e[:, 1]], axis=1).max() < longest: return 0
    own = me.has_custom_normals; was = len(me.polygons)
    if own: n = np.empty(len(me.loops) * 3, np.float32); me.corner_normals.foreach_get('vector', n); me.attributes.new('was_normal', 'FLOAT_VECTOR', 'CORNER').data.foreach_set('vector', n)
    bm = bmesh.new(); bm.from_mesh(me); M = o.matrix_world.to_3x3(); hid = bm.faces.layers.int.get('hidden')
    for _ in range(6):
        long = [x for x in bm.edges if (M @ (x.verts[0].co - x.verts[1].co)).length > longest and (hid is None or any(not f[hid] for f in x.link_faces))]
        if not long: break
        bmesh.ops.subdivide_edges(bm, edges=long, cuts=1, use_grid_fill=True); bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3])
    bm.to_mesh(me); bm.free()
    if own:
        n = np.empty(len(me.loops) * 3, np.float32); me.attributes['was_normal'].data.foreach_get('vector', n); n = n.reshape(-1, 3); n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9); me.normals_split_custom_set(n.tolist()); me.attributes.remove(me.attributes['was_normal'])
    return len(me.polygons) - was


def prep(blend, out, size):
    bpy.ops.wm.open_mainfile(filepath=blend); os.makedirs(out, exist_ok=True); sc = bpy.context.scene; info = {}; import colours; colours.harmonize(out)
    for o in [o for o in bpy.data.objects if o.type == 'MESH' and o.get('bake') in ('map', 'vert')]: triangulate(o)
    ours = [o for o in bpy.data.objects if o.get('bake') in ('map', 'vert')]; leafy = lambda o: any(m and not m.use_backface_culling or m and 'leaves' in m.name for m in o.data.materials)
    unseen([o for o in ours if not leafy(o) and not o.name.startswith(('firebox', 'fire_'))], [o for o in ours if not leafy(o)])           # one may put one's head into the fireplace
    for o in ours:
        if 'hidden' not in o.data.attributes: o.data.attributes.new('hidden', 'INT', 'FACE')
    print('cut finer:', sum(fine(o) for o in ours if o.get('bake') == 'vert'), 'triangles more')
    for name in 'AB':
        objs = [o for o in bpy.data.objects if o.get('bake') == 'map' and o.get('atlas') == name]; info[name] = unwrap(objs, size); note = []
        for i, o in enumerate(objs): a = o.data.attributes.new('part', 'INT', 'FACE'); a.data.foreach_set('value', np.full(len(o.data.polygons), i, np.int32)); note.append(o.name)
        info[name + '_parts'] = note; join(objs, name)
    objs = [o for o in bpy.data.objects if o.get('bake') == 'vert']; note = []
    for i, o in enumerate(objs): a = o.data.attributes.new('part', 'INT', 'FACE'); a.data.foreach_set('value', np.full(len(o.data.polygons), i, np.int32)); note.append(o.name)
    info['V_parts'] = note; join(objs, 'V')
    # the probes: small cubes nothing else can see, one texel to a side
    P = grid_points(); n = len(P); W = 192; Hh = -(-n * 6 // W); s = GAP; q = []
    for a, sg in ((0, 1), (0, -1), (1, 1), (1, -1), (2, 1), (2, -1)):
        u, v = [(1, 2), (2, 0), (0, 1)][a]; c = np.zeros((4, 3)); c[:, a] = sg * s; k = [(-1, -1), (1, -1), (1, 1), (-1, 1)]; k = k if sg > 0 else k[::-1]
        for j, (x, y) in enumerate(k): c[j, u] = x * s; c[j, v] = y * s
        q.append(c)
    V = (P[:, None, None, :] + np.array(q)[None]).reshape(-1, 3); me = bpy.data.meshes.new('G'); me.from_pydata(V.tolist(), [], np.arange(len(V)).reshape(-1, 4).tolist()); uv = me.uv_layers.new(name='LM')
    i = np.arange(n * 6); x, y = i % W, i // W; uvs = np.stack([np.stack([(x + a) / W, (y + b) / Hh], -1) for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))], 1).reshape(-1); uv.data.foreach_set('uv', uvs.astype(np.float32))
    g = bpy.data.objects.new('G', me); sc.collection.objects.link(g); me.materials.append(pbr('probe', color=(.8, .8, .8))); info['G'] = (W, Hh); info['grid'] = GRID
    for k in ('visible_camera', 'visible_diffuse', 'visible_glossy', 'visible_transmission', 'visible_shadow', 'visible_volume_scatter'): setattr(g, k, False)
    geometry(out); looks(out)
    for o in bpy.data.objects:
        if o.get('bake') == 'none': o.hide_render = True                                       # panes let light through as if they were open
    import view
    info['shades'] = view.SHADES; info['lean'] = LEAN; info['lamps'] = json.loads(sc['lamps']); info['candles'] = json.loads(sc['candles']); info['steam'] = json.loads(sc.get('steam', '[]')); sc['info'] = json.dumps(info); json.dump(info, open(f'{out}/info.json', 'w')); bpy.ops.wm.save_as_mainfile(filepath=f'{out}/bake.blend')


def lean(axis):
    """Every surface shaded as if it leant toward one of the world's axes: how much brighter or darker it then is tells where its light comes from."""
    for m in bpy.data.materials:
        if not m.use_nodes: continue
        nt = m.node_tree
        for b in [n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED']:
            g = nt.nodes.new('ShaderNodeNewGeometry'); a = nt.nodes.new('ShaderNodeVectorMath'); a.inputs[1].default_value = [LEAN * (i == axis) for i in range(3)]; u = nt.nodes.new('ShaderNodeVectorMath'); u.operation = 'NORMALIZE'
            nt.links.new(g.outputs['Normal'], a.inputs[0]); nt.links.new(a.outputs[0], u.inputs[0]); nt.links.new(u.outputs[0], b.inputs['Normal'])


def light(out, which, spp, size, threads):
    """which: S (lamps, candles, dusk), F0 F1 F2 (the fire at the left, in the middle, at the right), SX SY SZ and FX FY FZ (the same light on leaning surfaces, half as fine), N (which way the surfaces face)."""
    import view
    bpy.ops.wm.open_mainfile(filepath=f'{out}/bake.blend'); sc = bpy.context.scene; info = json.loads(sc['info'])
    way = 'XYZ'.find(which[-1:]) if which != 'N' else -1
    if which[0] in 'SN':
        view.lights(fire=0); view.glow(view.SHADES)
        for m in bpy.data.materials:                                                           # coals shine with the fire, not with the lamps
            if m.get('glow'):
                for n in m.node_tree.nodes:
                    if n.type == 'BSDF_PRINCIPLED': n.inputs['Emission Strength'].default_value = 0
    else:
        view.lights(fire=1, lamps=0, sky=0, only=int(which[1]) if way < 0 else None)
        for m in bpy.data.materials:
            if m.use_nodes and not m.get('glow'):
                for n in m.node_tree.nodes:
                    if n.type == 'BSDF_PRINCIPLED': n.inputs['Emission Strength'].default_value = 0
    for m in bpy.data.materials:                                                               # smooth shading only: the page adds the relief itself
        if m.use_nodes:
            for n in m.node_tree.nodes:
                if n.type == 'BSDF_PRINCIPLED':
                    for l in list(n.inputs['Normal'].links): m.node_tree.links.remove(l)
    if way >= 0: lean(way)
    sc.render.engine = 'CYCLES'; c = sc.cycles; c.samples = spp; c.use_adaptive_sampling = False; c.device = 'CPU'; c.max_bounces = 7; c.diffuse_bounces = 6; c.glossy_bounces = 2; c.transparent_max_bounces = 12
    c.caustics_reflective = c.caustics_refractive = False; c.sample_clamp_indirect = 6; sc.render.threads_mode = 'FIXED'; sc.render.threads = threads; c.use_auto_tile = True; c.tile_size = 2048
    b = sc.render.bake; b.use_pass_direct = b.use_pass_indirect = True; b.use_pass_color = False; b.margin = 0; b.use_clear = True
    for name in os.environ.get('PARTS', 'AB' if way >= 0 or which == 'N' else 'ABGV'):                                                # PARTS=BGV takes up a pass that was cut short
        t = time.time(); o = bpy.data.objects[name]; o.hide_set(False); bpy.ops.object.select_all(action='DESELECT'); o.select_set(True); bpy.context.view_layer.objects.active = o
        if name == 'V':
            a = o.data.color_attributes.new(name='bake', type='FLOAT_COLOR', domain='CORNER'); o.data.color_attributes.active_color = a; b.target = 'VERTEX_COLORS'; c.samples = max(8, spp * 3)      # no denoiser helps here
            bpy.ops.object.bake(type='DIFFUSE'); v = np.empty(len(a.data) * 4, np.float32); a.data.foreach_get('color', v); np.save(f'{out}/{which}_V.npy', v.reshape(-1, 4)[:, :3].astype(np.float16))
        else:
            W, Hh = info[name]
            if name != 'G': W, Hh = (W // 2, Hh // 2) if way >= 0 or which == 'N' else (round(W * size), round(Hh * size))
            c.samples = 1 if which == 'N' else spp if name != 'G' else spp * 6
            im = bpy.data.images.new('bake', W, Hh, alpha=True, float_buffer=True); im.generated_color = (0, 0, 0, 0); o.data.uv_layers['LM'].active = True; b.target = 'IMAGE_TEXTURES'
            for m in o.data.materials:
                nt = m.node_tree; n = nt.nodes.get('BAKE') or nt.nodes.new('ShaderNodeTexImage'); n.name = 'BAKE'; n.image = im; nt.nodes.active = n
            if which == 'N': bpy.ops.object.bake(type='NORMAL', normal_space='OBJECT')
            else: bpy.ops.object.bake(type='DIFFUSE')
            v = np.empty(W * Hh * 4, np.float32); im.pixels.foreach_get(v); np.save(f'{out}/{which}_{name}.npy', v.reshape(Hh, W, 4).astype(np.float16))
        print(which, name, round(time.time() - t, 1), 's', flush=True)


def fill(a, ok):
    from scipy.ndimage import distance_transform_edt
    i = distance_transform_edt(~ok, return_distances=False, return_indices=True); return a[i[0], i[1]]


def coverage(out, name, W, Hh):
    """Which texels belong to a chart, from the lightmap's own triangles (a little inside their edge)."""
    import cv2
    m = np.zeros((Hh, W), np.uint8); uv = np.load(f'{out}/lm_{name}.npy'); p = np.round((uv * (W, Hh) - .5) * 16).astype(np.int32)
    for t in p: cv2.fillConvexPoly(m, t, 1, lineType=8, shift=4)
    return m > 0


def clean(out, passes=('S', 'F0', 'F1', 'F2', 'SX', 'SY', 'SZ', 'FX', 'FY', 'FZ')):
    """Sparks shared out (settle.py), then the grain taken off."""
    import pyoidn, settle, shell
    for name in os.environ.get('PARTS', 'AB'):
        g = np.load(f'{out}/geo_{name}.npz'); lm = np.load(f'{out}/lm_{name}.npy'); known = {}
        for w in passes:
            f = f'{out}/{w}_{name}.npy'
            if not os.path.exists(f): continue
            v = np.load(f).astype(np.float32); Hh, W = v.shape[:2]
            if (W, Hh) not in known: known[W, Hh] = settle.places(lm, g['co'], g['nr'], W, Hh)
            ok, at, nr = known[W, Hh]; side = np.abs(at[:, 0] - shell.FX); under = (at[:, 1] > shell.BREAST - .012) & (at[:, 1] < shell.BREAST + .11) & (np.abs(at[:, 2] - shell.HEARTH) < .03) & (side > .5) & (side < 1.36)
            if under.any(): v[tuple(i[under] for i in np.nonzero(ok))] = 0; ok = ok.copy(); ok[ok] = ~under; at, nr = at[~under], nr[~under]          # the hearth runs on under the chimney, and there the evening shines on it: what is seen of it has no part in that
            c, over = settle.settle(np.nan_to_num(v[..., :3]) * ok[..., None], ok, at, nr); thin = settle.narrow(ok); c[thin] = settle.even(c, ok, at, nr)[thin]; c = np.minimum(fill(c, ok), 60)
            c = pyoidn.denoise(np.ascontiguousarray(c), hdr=True, filter_type='RTLightmap'); c = settle.along(np.maximum(c, 0), ok, at, nr, settle.narrow(ok, 4)); np.save(f'{out}/{w}_{name}_clean.npy', fill(c, ok).astype(np.float16)); print('clean', w, name, W, Hh, 'sparks', round(over, 3), 'mean', round(float(v[ok][:, 1].mean()), 4), round(float(c[ok][:, 1].mean()), 4), flush=True)


def geometry(out):
    """The joined meshes as plain arrays, a row for every corner of every triangle."""
    for name in 'ABV':
        o = bpy.data.objects[name]; me = o.data; n = len(me.loops); g = lambda a, k, d=np.float32: (lambda v: (a[0].foreach_get(a[1], v), v.reshape(-1, k) if k > 1 else v)[1])(np.empty(n * k, d))
        vi = np.empty(n, np.int32); me.loops.foreach_get('vertex_index', vi); co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get('co', co)
        nr = np.empty(n * 3, np.float32); me.corner_normals.foreach_get('vector', nr); uv = np.empty(n * 2, np.float32); me.uv_layers['UVMap'].data.foreach_get('uv', uv)
        f = len(me.polygons); mi = np.empty(f, np.int32); me.polygons.foreach_get('material_index', mi); pt = np.empty(f, np.int32); me.attributes['part'].data.foreach_get('value', pt); assert n == f * 3, (name, n, f)
        hd = np.empty(f, np.int32); me.attributes['hidden'].data.foreach_get('value', hd)
        d = dict(hidden=hd > 0, co=co.reshape(-1, 3)[vi], nr=nr.reshape(-1, 3), uv=uv.reshape(-1, 2), vi=vi, mat=mi, part=pt, mats=np.array([m.name for m in me.materials]))
        if name != 'V': lm = np.empty(n * 2, np.float32); me.uv_layers['LM'].data.foreach_get('uv', lm); d['lm'] = lm.reshape(-1, 2); np.save(f'{out}/lm_{name}.npy', d['lm'].reshape(-1, 3, 2))
        elif 'glow' in me.attributes: gl = np.empty(len(me.vertices) * 4, np.float32); me.attributes['glow'].data.foreach_get('color', gl); d['glow'] = gl.reshape(-1, 4)[vi][:, :3]
        np.savez(f'{out}/geo_{name}.npz', **d); print('geometry', name, f, 'triangles', len(me.materials), 'materials')


if __name__ == '__main__':
    a = sys.argv
    if a[1] == 'prep': prep(a[2], a[3], int(a[4]) if len(a) > 4 else 3072)
    elif a[1] == 'light': light(a[2], a[3], int(a[4]), float(a[5]), int(a[6]) if len(a) > 6 else 4)
    elif a[1] == 'clean': clean(a[2], *([a[3:]] if a[3:] else []))
