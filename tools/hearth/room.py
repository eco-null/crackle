"""The furnished room: puts the shell, the furniture and the small things together, and says how each is to be lit and exported.

Every object carries
  o['bake']  'map' (its light goes into a lightmap), 'vert' (into its vertices: plants and small dense things) or 'none'
  o['dens']  how fine its lightmap is, against 1 for a wall
  o['atlas'] 'A' the room itself, 'B' what stands in it
python room.py OUT.blend   builds and saves it (once; view.py looks at it, bake.py lights it, export.py packs it)
"""
import importlib, math, random, sys, time
import bpy, bmesh
import numpy as np
from mathutils import Vector, Matrix
from common import *
import shell
from shell import X0, X1, Y0, Y1, H, FX, BREAST, HEARTH, OPEN_W, OPEN_H, WIN, WIN_W, DOOR, block, add, apply

OUT = []
SILL_W = -4.920                                           # how far the west sill reaches into the room
MANTEL = 1.495                                            # top of the mantel beam
LAMPS = []                                                # (bulb, power in watts, shade object or None)
STEAM = []                                                # where something hot steams
CANDLES = []                                              # tips of the wicks: (x, y, z, height of the flame)


def keep(objs, bake='vert', dens=1., atlas='B', name=None):
    objs = list(objs) if isinstance(objs, (list, tuple)) else [objs]
    for i, o in enumerate(objs):
        o['bake'], o['dens'], o['atlas'] = bake, dens, atlas
        if name: o.name = name if len(objs) == 1 else f'{name}.{i}'
        OUT.append(o)
    return objs


def thin(objs, faces, angle=50):
    """Fewer triangles for a scan; its normal map keeps what goes."""
    n = tris(objs)
    for o in objs:
        me = o.data
        if n > faces:
            if me.has_custom_normals:
                with bpy.context.temp_override(object=o, active_object=o, selected_editable_objects=[o]): bpy.ops.mesh.customdata_custom_splitnormals_clear()
            # sewn together first: a scan's seams would open otherwise
            bm = bmesh.new(); bm.from_mesh(me); bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5); bm.to_mesh(me); bm.free()
            m = o.modifiers.new('thin', 'DECIMATE'); m.ratio = faces / n; m.use_collapse_triangulate = True; apply(o); me = o.data
            for p in me.polygons: p.use_smooth = True
            me.set_sharp_from_angle(angle=math.radians(angle))
    return objs


def abo(code, at, yaw=0, scale=1., faces=20000, **kw):
    o = thin(abo_model(code), faces); place(o, at, yaw, scale); return keep(o, **{'name': code, **kw})


def ph(name, at, yaw=0, scale=1., faces=None, only=None, res='1k', ground=True, tag=None, **kw):
    objs = ph_model(name, res); took = [o for o in objs if not only or any(o.name.split('.')[1].endswith(k) for k in only)]
    for o in objs:
        if o not in took: bpy.data.objects.remove(o)
    if faces: thin(took, faces)
    place(took, at, yaw, scale, ground); return keep(took, **{'name': tag or name, **kw})


def turn(objs, axis, deg, about):
    M = Matrix.Translation(Vector(about)) @ Matrix.Rotation(math.radians(deg), 4, axis) @ Matrix.Translation(-Vector(about))
    for o in objs: o.data.transform(M)
    return objs


def drop(at, over, up=3.):
    """Height of whatever lies under (x, y) among `over`."""
    best = -9
    for o in over:
        inv = o.matrix_world.inverted(); hit, p, *_ = o.ray_cast(inv @ Vector((at[0], at[1], up)), Vector((0, 0, -1)))
        if hit: best = max(best, (o.matrix_world @ p).z)
    return best


def optional(module, call):
    """Runs call(module) if that part of the room exists already."""
    try: m = importlib.import_module(module)
    except ImportError as e: print('without', module, e); return None
    return call(m)


def split_shade(o, z0, bulb, watts, tone=(1., .60, .30), glow=1.):
    """Cuts the lampshade off a scanned lamp and lets it glow from the bulb inside: per vertex, stored in the attribute 'glow' (radiosity over albedo)."""
    bm = bmesh.new(); bm.from_mesh(o.data); out = lambda v: math.hypot(v.co.x - bulb[0], v.co.y - bulb[1]) > .09
    hem = min((v.co.z for f in bm.faces if f.calc_center_median().z > z0 for v in f.verts if out(v)), default=z0)              # every face down to its hem, or the edge is a saw
    of_shade = lambda f: f.calc_center_median().z > z0 or all(out(v) and v.co.z > hem - .001 for v in f.verts); up = [f for f in bm.faces if of_shade(f)]
    me = o.data.copy(); s = bpy.data.objects.new(o.name + '.shade', me); bpy.context.scene.collection.objects.link(s)
    b2 = bm.copy(); bmesh.ops.delete(bm, geom=up, context='FACES'); bm.to_mesh(o.data); bm.free()
    b2.faces.ensure_lookup_table(); bmesh.ops.delete(b2, geom=[f for f in b2.faces if not of_shade(f)], context='FACES')
    bmesh.ops.subdivide_edges(b2, edges=[e for e in b2.edges if e.calc_length() > .05], cuts=3, use_grid_fill=True); b2.to_mesh(me); b2.free()
    B = Vector(bulb); a = me.attributes.new('glow', 'FLOAT_COLOR', 'POINT')
    c = [v.co for v in me.vertices]; mid = Vector((B.x, B.y, 0))
    for i, p in enumerate(c):
        d = p - B; flat = Vector((d.x, d.y, 0)).length; r = d.length + .01
        g = (flat / r) * (.13 / r) ** 1.6 + .10
        a.data[i].color = tuple(glow * g * t for t in tone) + (1,)
    LAMPS.append((tuple(bulb), watts, s.name)); s['shade'] = 1
    keep([s], bake='vert'); return s


def table_lamp(code, at, yaw, scale, cut, bulb, watts):
    """A table lamp with its shade alight. cut, bulb: where the shade begins and where the bulb hangs, as parts of its height."""
    o = abo(code, at, yaw, scale, 8000); lo, hi = bounds(o); h = hi.z - lo.z
    return split_shade(o[0], lo.z + h * cut, ((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z + h * bulb), watts)


def soil(at, r, M):
    bm = bmesh.new(); bmesh.ops.create_circle(bm, cap_ends=True, cap_tris=True, segments=28, radius=r); uv = bm.loops.layers.uv.new('UVMap')
    for f in bm.faces:
        for l in f.loops: l[uv].uv = (l.vert.co.x * 3, l.vert.co.y * 3)
    o = add('soil', bm, M); o.data.transform(Matrix.Translation(Vector(at))); return keep([o])


def deck_proxy():
    """Stands in for the turntable, which the page draws itself: only its shadow and the light it throws back are baked."""
    dark = pbr('proxy', color=(.10, .07, .05), rough=.5); P = []
    P.append(block('proxy', (.45, .35, .056), (0, 0, TABLE_Z + .014 + .028), dark, bevel=.006))
    bm = bmesh.new(); bmesh.ops.create_cone(bm, cap_ends=True, segments=48, radius1=.152, radius2=.152, depth=.02, matrix=Matrix.Translation((-.055, 0, TABLE_Z + .084))); P.append(add('proxy', bm, pbr('proxy_v', color=(.02, .02, .02), rough=.3)))
    for x in (-.18, .18):
        for y in (-.135, .135): P.append(block('proxy', (.045, .045, .016), (x, y, TABLE_Z + .008), dark, bevel=.003))
    for o in P: o['bake'] = 'proxy'; o['dens'] = 0; o['atlas'] = '-'
    return P


def furnish(M):
    rnd = random.Random(3)
    # ---- the seating round the fire ----
    rug = abo('B0735VV7XT', (-2.62, 1.80, .001), 0, 1.02, 9000, bake='map', dens=1.2)
    sofa = abo('B0714QGC72', (-4.36, 1.50, 0), 90, 1., 30000, bake='map', dens=1.15)
    chair = abo('B071W5V75T', (-1.00, 2.36, 0), -50, 1., 15000, bake='map', dens=1.15)
    CT = (-2.66, 1.62); table = abo('B07HSG8DPR', (*CT, 0), 24, .92, 1336, bake='map', dens=1.7)
    side = ph('side_table_tall_01', (-.22, 3.02, 0), 10, .80, None, bake='map', dens=1.9)

    # ---- on the coffee table ----
    tz = drop(CT, table); on = lambda dx, dy: (CT[0] + dx, CT[1] + dy, tz)
    ph('tea_set_01', on(-.18, .20), 200, 1., 2600, only=['teapot_01', 'teapot_01_lid'], tag='teapot')
    for dx, dy, a, c in ((.14, .26, 40, '01'), (-.28, -.24, 160, '02')):
        x, y, _ = on(dx, dy); ph('tea_set_01', (x, y, tz), a, 1., 900, only=[f'saucer_circular_0{3 if c == "01" else 4}'], tag='saucer'); ph('tea_set_01', (x, y, tz + .011), a, 1., 1500, only=[f'cup_small_{c}'], tag='cup')
    without(ph('brass_candleholders', on(.30, .02), 0, .62, 1500, only=['candleholder_01'], tag='candle'), 'flame'); STEAM.append((CT[0] + .14, CT[1] + .26, tz + .06)); CANDLES.append((CT[0] + .30, CT[1] + .02, 0, .024))

    # ---- lamps: on the console, behind the sofa, by the window, on the commode ----
    table_lamp('B075X2FZSM', (.655, .13, TABLE_Z), 20, .92, .50, .71, 20.)
    fl = abo('B07DT153M1', (-4.62, -.15, 0), 200, 1., 9000); lo, hi = bounds(fl); top = [v.co for v in fl[0].data.vertices if v.co.z > lo.z + 1.42]; cx, cy = [(min(c[i] for c in top) + max(c[i] for c in top)) / 2 for i in (0, 1)]
    split_shade(fl[0], lo.z + 1.405, (cx, cy, lo.z + 1.52), 32.)
    table_lamp('B075X1T4ZS', (-.22, 3.02, drop((-.22, 3.02), side)), 0, .94, .52, .74, 15.)
    table_lamp('B07DBCN4C2', (X1 - .27, 1.22, 1.21), 0, .86, .56, .76, 18.)

    # ---- the mantel ----
    my = BREAST - .135
    ph('fancy_picture_frame_01', (FX + .02, BREAST - .055, MANTEL + .22), 0, 1.02, 2400, bake='map', dens=1.6)
    ph('wooden_candlestick', (FX - .92, my, MANTEL), 0, .92, 1800); CANDLES.append((FX - .92, my, 0, .026))
    ph('wooden_candlestick', (FX - .78, my + .035, MANTEL), 70, .70, 1800); CANDLES.append((FX - .78, my + .035, 0, .026))
    without(ph('mantel_clock_01', (FX + .30, my - .01, MANTEL), 0, .80, 4000), 'glass')
    ph('brass_vase_03', (FX + .86, my, MANTEL), 0, .62, 2500)
    # ---- the corner left of the fire ----
    without(ph('vintage_grandfather_clock_01', (-4.60, 3.93, 0), 0, 1., 9000, bake='map', dens=1.1), 'glass')
    pot = abo('B07QC6X16K', (-4.50, 3.10, 0), 15, 1.12, 3000); pz = bounds(pot)[1].z - .05; dirt = ph_pbr('brown_mud_leaves_01', res='1k', as_='soil', tint=(.35, .28, .22)); soil((-4.50, 3.10, pz), .150, dirt)
    tree = ph('pachira_aquatica_01', (-4.50, 3.12, pz - .02), 40, .92, None, only=['bark_d', 'leaves_d'])
    # ---- by the window ----
    ph('potted_plant_02', (.52, Y1 + .12, WIN['z'][0] + .008), 30, .62, None)
    ph('potted_plant_04', (.22, Y1 + .13, WIN['z'][0] + .008), 0, .72, None)
    # ---- the right wall ----
    ph('GothicCommode_01', (X1 - .29, 1.60, 0), -90, 1., None, bake='map', dens=1.1); cz = 1.21
    without(ph('hanging_picture_frame_02', (X1 - .02, 1.60, 1.80), -90, 1.15, 2500, ground=False, bake='map', dens=1.4), 'glass')
    ph('wine_bottles_01', (X1 - .20, 1.70, cz), 0, 1., 1600, only=['burgundy']); ph('wine_bottles_01', (X1 - .28, 1.62, cz), 0, 1., 1600, only=['champagne'])
    ph('brass_goblets', (X1 - .40, 1.52, cz), 0, .55, 900, only=['goblet_01']); ph('brass_goblets', (X1 - .34, 1.44, cz), 50, .55, 900, only=['goblet_02'])
    ph('marble_bust_01', (X1 - .27, 2.0, cz), -70, .80, 6000)
    # ---- whatever the others built ----
    optional('hearthside', lambda m: hearthside(m, sofa, chair, M)); optional('library', lambda m: library(m, M)); walls(); comforts(M)


def put(objs, at, yaw=0, lean=0, **kw):
    """Like place(), but round the parts' own origin: those built here know where they stand."""
    M = Matrix.Translation(Vector(at)) @ Matrix.Rotation(math.radians(yaw), 4, 'Z') @ Matrix.Rotation(math.radians(lean), 4, 'X')
    for o in objs: o.data.transform(M @ o.matrix_world); o.matrix_world = Matrix.Identity(4)
    return keep(objs, **kw)


def fine(objs, size):
    """Corners close enough together to carry the light, for what is lit in its corners."""
    for o in objs:
        bm = bmesh.new(); bm.from_mesh(o.data)
        for _ in range(4):
            long = [e for e in bm.edges if e.calc_length() > size]
            if not long: break
            bmesh.ops.subdivide_edges(bm, edges=long, cuts=1, use_grid_fill=False); bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
        bm.to_mesh(o.data); bm.free()
    return objs


def pillar_candle(metal, at, r=.031, h=.074):
    """A thick beeswax candle, burnt down a little, in a shallow brass dish. Its wax lets the flame through: most under the rim, less with each centimetre down."""
    rnd = np.random.default_rng(5); N = 56; th = np.arange(N) / N * 2 * np.pi
    def turned(name, prof, mat, wobble=0.):
        bm = bmesh.new(); rows = []
        for i, (q, z) in enumerate(prof):
            if q < 1e-5: rows.append([bm.verts.new((0, 0, z))] * N); continue
            w = wobble * (np.sin(th * 2 + 1.1) * .5 + np.sin(th * 3 + 4.) * .35 + np.sin(th * 5 + 2.) * .2); rows.append([bm.verts.new((q * math.cos(t), q * math.sin(t), z + (w[j] if z > h * .8 else 0))) for j, t in enumerate(th)])
        for a, b in zip(rows, rows[1:]):
            for j in range(N):
                f = []; [f.append(x) for x in (a[j], a[(j + 1) % N], b[(j + 1) % N], b[j]) if x not in f]
                if len(f) > 2: bm.faces.new(f)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces); return add(name, bm, mat, angle=40)
    dish = turned('candle_dish', [(0, .0004), (.044, .0004), (.052, .0030), (.0575, .0078), (.0590, .0092), (.0602, .0090), (.0605, .0080), (.0598, .0072), (.0535, .0052), (.046, .0030), (.034, .0026), (0, .0026)][::-1], metal); box_uv(dish, .3)
    z0 = .0028; e = .0035; side = [(r - .001, z0), (r, z0 + .001)] + [(r - .0002 * math.sin(k), z0 + .001 + (h - e - .001) * k / 11) for k in range(1, 12)]
    rim = [(r - e + e * math.cos(a), z0 + h - e + e * math.sin(a)) for a in (.45, .9, 1.3, 1.8, 2.4)]; pool = [(r * q, z0 + h - .0045 - .0045 * (1 - q * q)) for q in (.78, .66, .5, .34, .18, .07)] + [(0, z0 + h - .0090)]
    wax = turned('candle_wax', (side + rim + pool)[::-1], pbr('beeswax', color=(.72, .56, .34), rough=.38), wobble=.0011); wax.data.transform(Matrix.Identity(4)); box_uv(wax, .3)
    for v in wax.data.vertices:                                                                      # two runs of wax, long cold
        a = math.atan2(v.co.y, v.co.x); q = math.hypot(v.co.x, v.co.y)
        if q > r * .97:
            for at_, w, low, d in ((-1.35, .16, .030, .0024), (-.75, .12, .048, .0018), (2.4, .15, .022, .0022)): g = math.exp(-((a - at_) / w) ** 2) * d * min(1, max(0, (v.co.z - low) / .006)); v.co.x *= 1 + g / q; v.co.y *= 1 + g / q
    top = z0 + h; ga = wax.data.attributes.new('glow', 'FLOAT_COLOR', 'POINT')
    for i, v in enumerate(wax.data.vertices):
        q = math.hypot(v.co.x, v.co.y); g = .62 * math.exp(-max(0, top - v.co.z) / .017) + .035 if q > r * .8 else .95; ga.data[i].color = (g, g * .56, g * .23, 1)
    wax['shade'] = 1; wick = turned('candle_wick', [(0, top - .010), (.0009, top - .010), (.0008, top + .001), (.0005, top + .0035), (0, top + .0038)][::-1], pbr('wick', color=(.03, .022, .018), rough=.9)); box_uv(wick, .3)
    put([dish, wax, wick], at); CANDLES.append((at[0], at[1], at[2] + top + .002, .027))


def without(objs, *words):
    """Takes off the faces whose material is called so: painted flames, and glass that would only cost a pass."""
    for o in objs:
        bad = {i for i, m in enumerate(o.data.materials) if m and any(w in m.name for w in words)}
        if not bad: continue
        bm = bmesh.new(); bm.from_mesh(o.data); bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index in bad], context='FACES'); bm.to_mesh(o.data); bm.free()
    for o in [o for o in objs if not o.data.polygons]:
        objs.remove(o)
        if o in OUT: OUT.remove(o)
        bpy.data.objects.remove(o)
    return objs


def picture_light(M, metal, x, z):
    """A brass picture light over the painting: a tube open at the bottom, on two arms from the wall."""
    bm = bmesh.new(); uv = bm.loops.layers.uv.new('UVMap'); n, r, L = 14, .021, .17; y = BREAST - .175; tilt = .35
    for rr, sign in ((r, 1), (r - .0022, -1)):
        ring = [[bm.verts.new((x + e * L, y + rr * math.sin(a + tilt), z + rr * math.cos(a + tilt))) for a in [math.radians(-118 + 236 * i / n) for i in range(n + 1)]] for e in (-1, -.5, 0, .5, 1)]
        for a, b in zip(ring, ring[1:]):
            for i in range(n): bm.faces.new([a[i], b[i], b[i + 1], a[i + 1]][::sign])
        for q, d in ((ring[0], -1), (ring[-1], 1)): bm.faces.new((q if sign * d > 0 else q[::-1]))
    o = [add('picture_light', bm, metal, angle=35)]; box_uv(o[0], .3)
    for e in (-.07, .07): o.append(block('picture_light', (.008, .15, .008), (x + e, BREAST - .10, z + r + .004), metal, bevel=.0025, uv=.3))
    o.append(block('picture_light', (.20, .014, .045), (x, BREAST - .022, z + r + .004), metal, bevel=.004, uv=.3))
    for q in o[1:]: q.data.transform(Matrix.Translation(Vector((0, 0, 0))))
    keep([join(o, 'picture_light')])
    for e in (-.105, 0, .105): LAMPS.append(((x + e, y + .001, z - .002), 3.2, 'picture_light', .009))


def hearthside(m, sofa, chair, M):
    put(m.log_fire(), (FX, 3.955, HEARTH), name=None)
    # logs piled in an iron rack between the clock and the chimney
    X = -4.03; put(m.log_stack(), (X, 4.0, .055)); iron = M['iron']; rack = []
    for x in (-.300, .300):
        for y in (3.84, 4.13): rack.append(block('rack', (.016, .016, 1.06), (X + x, y, .53), iron, bevel=.0025, uv=.3))
        for z in (.045, .60, 1.05): rack.append(block('rack', (.012, .29, .012), (X + x, 3.985, z), iron, bevel=.002, uv=.3))
    for y in (3.84, 4.13): rack.append(block('rack', (.60, .016, .016), (X, y, .045), iron, bevel=.0025, uv=.3))
    keep([join(rack, 'rack')])
    put(m.log_basket(), (-3.36, 3.39, HEARTH + .004), 8); tools = put(m.fire_tools(), (-1.50, 3.46, HEARTH + .003), 18)
    for o in tools:                                                                         # the shovel is a bare sheet
        for i, q in enumerate(o.data.materials):
            if q.name.startswith('wrought_iron'): q = o.data.materials[i] = q.copy(); q.use_backface_culling = False
    top = bounds([o for o in OUT if o.name.startswith('fancy_picture')])[1].z; picture_light(M, m.brass(), FX + .02, top + .05)
    soft(m)


def nestle(o, onto, at, yaw, lean, sink=.014):
    """A cushion where its own weight takes it. at: where its lower edge is wanted, before it is pushed back. The edge lies along the whole seat, not on a corner; it slides
    back until it leans on something, turns until it leans there with both sides; and what would then reach into seat or back is pressed flat against it."""
    from mathutils.bvhtree import BVHTree
    dg = bpy.context.evaluated_depsgraph_get(); T, F = [], []
    for q in onto:
        q.data.calc_loop_triangles(); n = len(T); T += [q.matrix_world @ v.co for v in q.data.vertices]; F += [tuple(n + i for i in t.vertices) for t in q.data.loop_triangles]
    tree = BVHTree.FromPolygons(T, F); P = np.array([v.co for v in o.data.vertices]); wide = np.ptp(P[:, 0])
    # the filling sinks: the lower edge, which bows upward between its corners, comes down straight
    g = np.linspace(P[:, 0].min(), P[:, 0].max(), 25); low = P[P[:, 2] < .30 * wide]; b = np.array([low[abs(low[:, 0] - x) < wide / 22][:, 2].min() for x in g]); b = np.convolve(np.pad(b, 2, 'edge'), [.1, .2, .4, .2, .1], 'valid')
    h = np.clip(P[:, 2] / (.45 * wide), 0, 1); P[:, 2] -= np.interp(P[:, 0], g, b) * (1 - h * h * (3 - 2 * h))
    under = P[:, 2] < .10 * wide; side = np.sign(P[:, 0]) * (abs(P[:, 0]) > .12 * wide); up = Vector((0, 0, 1)); ray = lambda p, d, far: tree.ray_cast(Vector(p), d, far)[3]
    def pose(turn, t):
        M = Matrix.Rotation(math.radians(yaw + turn), 3, 'Z') @ Matrix.Rotation(math.radians(lean), 3, 'X'); return P @ np.array(M).T + t
    def rest(turn):
        """Down onto the seat and back against what is there, a few times over; how much farther its left side would still go than its right."""
        t = np.array([*at, .6]); back = Vector((-math.sin(math.radians(yaw)), math.cos(math.radians(yaw)), 0))
        for _ in range(6):
            Q = pose(turn, t); d = np.array([.3 - (ray(q + (0, 0, .3), -up, 1.) or np.nan) for q in Q[under]]); d = d[np.isfinite(d)]; t[2] += np.percentile(d, 92) - sink            # (d: how deep a spot of the edge is in the seat)
            Q = pose(turn, t); up_ = np.nonzero(P[:, 2] > .22 * wide)[0]; w = {i: ray(Q[i] - np.array(back) * .30, back, .9) for i in up_}; gap = {i: x - .30 for i, x in w.items() if x is not None}; t += np.array(back) * (min(gap.values()) + .010)
        l, r = [min((x for i, x in gap.items() if side[i] == k), default=.3) for k in (-1, 1)]; return t, l - r
    a, z = -16., 16.
    for _ in range(7):
        turn = (a + z) / 2; t, e = rest(turn); a, z = (a, turn) if e > 0 else (turn, z)                                    # whichever side has farther to go is turned that way
    # the seat is not level everywhere: where the edge would still stand clear of it, it hangs down to it
    Q = pose(turn, t); q = np.nonzero(under)[0]; over = np.array([(ray(Q[i] + (0, 0, .12), -up, .3) or .12) - .12 for i in q]); c = np.array([max(0., over[abs(P[q, 0] - x) < wide / 22].min()) for x in g]); c = np.convolve(np.pad(np.minimum(c, .06), 2, 'edge'), [.1, .2, .4, .2, .1], 'valid')
    h = np.clip(P[:, 2] / (.45 * wide), 0, 1); Q[:, 2] -= (np.interp(P[:, 0], g, c) + .004 * (c.max() > .002)) * (1 - h * h * (3 - 2 * h))
    back = Vector((-math.sin(math.radians(yaw)), math.cos(math.radians(yaw)), 0)); B = np.array(back); down = into = 0; E = np.array([e.vertices[:] for e in o.data.edges]); many = np.bincount(E.ravel(), minlength=len(Q))[:, None]
    def press():
        """What reaches into the seat goes up, what reaches into the back comes forward."""
        D = np.zeros_like(Q)
        for i, q in enumerate(Q):
            if P[i, 2] < .3 * wide:
                p, nr, _, d = tree.ray_cast(Vector(q + (0, 0, .12)), -up, .1215)
                if p and nr.z > .5: D[i, 2] = .1215 - d; continue
            p, nr, _, d = tree.ray_cast(Vector(q - B * .16), back, .1615)
            if p and nr.dot(back) < -.35: D[i] -= B * (.1615 - d)
        return D
    D = press(); down, into = int((D[:, 2] > 0).sum()), int((np.abs(D[:, :2]).max(1) > 0).sum())
    for _ in range(3): S = np.zeros_like(D); np.add.at(S, E[:, 0], D[E[:, 1]]); np.add.at(S, E[:, 1], D[E[:, 0]]); D = np.where(np.abs(D) > np.abs(S / many), D, .5 * D + .5 * S / many)          # the cover is one piece: what lies beside gives way with it
    Q += D; Q += press()
    print(f'{o.name}: turned {turn:.1f}, at {t.round(3)}, hung down {c.max() * 100:.1f} cm, sides {e * 100:.1f} cm apart, pressed flat: {down} by the seat, {into} by the back of {len(Q)}')
    o.data.vertices.foreach_set('co', Q.astype('f4').ravel()); o.data.update(); o.matrix_world = Matrix.Identity(4); return keep([o])


def over_sill(o, edge, z0, z1, y0, y1, gap=.007):
    """A curtain hangs over the end of a sill, not through it: what would lie behind the sill's edge comes out before it, and the cloth above and below follows."""
    P = np.array([v.co for v in o.data.vertices]); s = lambda t: np.clip(t, 0, 1) ** 2 * (3 - 2 * np.clip(t, 0, 1)); z = P[:, 2]
    w = np.where(z > z1, 1 - s((z - z1 - .03) / .95), np.where(z < z0, 1 - s((z0 - .03 - z) / .60), 1.)) * s((P[:, 1] - y0) / .07 + 1) * s((y1 - P[:, 1]) / .07 + 1); d = np.maximum(0, edge + gap - P[:, 0])
    P[:, 0] += w * (d + .25 * np.minimum(d.max() if len(d) else 0, .05)); o.data.vertices.foreach_set('co', P.astype('f4').ravel()); o.data.update(); print(f'{o.name}: {int((d * w > .001).sum())} of {len(P)} corners brought before the sill, {100 * (d * w).max():.1f} cm at most')


def soft(m):
    """Wool, linen and velvet, as far as they are made."""
    SOFA, CHAIR, turned = (-4.36, 1.50, 0), (-1.00, 2.36, 0), dict(sofa=90, chair=-50)
    has = lambda f: hasattr(m, f) or print('no', f, 'yet')
    for f, at, a in (('throw_on_sofa', SOFA, turned['sofa']), ('throw_on_chair', CHAIR, turned['chair'])):
        if has(f):
            for o in put(getattr(m, f)(), at, a): 'fringe' in o.name or o.data.flip_normals()                     # its right side out: the page draws no backs
    if has('cushions'):
        velvet, knit, linen, leather = m.cushions(); seat = [o for o in OUT if o.name.startswith('B0714QGC72')]; back = -4.36
        for c, y, yaw, lean in ((velvet, .97, 84, -24), (linen, 1.31, 98, -27), (knit, 2.02, 98, -23)): nestle(c, seat, (back, y), yaw, lean); seat = seat + ([c] if c is velvet else [])
        a = math.radians(turned['chair']); nestle(leather, [o for o in OUT if o.name.startswith('B071W5V75T')], (CHAIR[0] + .02 * math.cos(a), CHAIR[1] + .02 * math.sin(a)), turned['chair'] + 4, -18)
    if has('curtain') and has('curtain_rod'):
        y0, y1 = WIN_W['y']; z = 2.52; x = X0 + .088; put(m.curtain_rod(2.78), (x, (y0 + y1) / 2, z), 90)
        for k, y in enumerate((y0 - .13, y1 + .13)): over_sill(put(m.curtain(height=z - m.RING, seed=k + 1), (x, y, .003), 90)[0], SILL_W, .765, .815, y0 - .05, y1 + .05)
    if has('sheepskin'): put(m.sheepskin(), (-1.78, 2.70, .010), 24)


def library(m, M):
    # ---- under and round the turntable ----
    c = m.console(); put(c, (0, 0, 0), bake='map', dens=1.25)
    for o in c:
        if 'top' in o.name: o['dens'] = 3.4                                     # right before the eye, and full of small shadows
        if 'records' in o.name: o['bake'] = 'vert'
    put(m.receiver(), m.RECEIVER_AT); put(m.headphones(), (-.62, .02, TABLE_Z), 22); ph('potted_plant_04', (-.96, .06, TABLE_Z), 40, .82, None)     # nothing tall between the eye and the fire
    put(m.mug(), (-.328, -.130, TABLE_Z), -150); STEAM.append((-.328, -.130, TABLE_Z + .085)); pillar_candle(importlib.import_module('hearthside').brass(), (-.362, .160, TABLE_Z))      # the lamp's light ends at the turntable: a flame of its own for the other side
    put(m.reading_stack(1), (.415, -.045, TABLE_Z), -7); put(m.matchbox(), (-.300, .040, TABLE_Z), 24)
    put(fine(m.speaker(), .14), (-1.43, .06, 0), 9); put(fine(m.speaker(), .14), (1.10, .06, 0), -9)
    put(m.record_crate(), (1.53, .22, 0), -16); put(m.record_sleeve(4), (1.45, -.235, .002), -13, -15)
    # ---- books: both sides of the window, and the whole wall behind ----
    P = []
    for w, x, y, yaw, seed in ((.62, -.995, Y1, 0, 2), (1.0, 1.47, Y1, 0, 5), (3.2, -1.70, Y0, 180, 9)):
        objs, places = m.bookcase(w, 2.5, seed=seed); a = math.radians(yaw)
        for o in objs: put([o], (x, y, 0), yaw, **(dict(bake='vert') if 'books' in o.name else dict(bake='map', dens=.8)))
        P += [(x + q[0] * math.cos(a), y + q[1] * math.cos(a), q[2], q[3], q[4], yaw) for q in places]
    shelves(P)
    abo('B07HSGP5PS', (-3.62, Y0 + .30, 0), 180, 1., 4000)
    # ---- a book and a pair of glasses left on the table, books by the chair ----
    CT = [o for o in OUT if o.name.startswith('B07HSG8DPR')]; at = (-2.60, 1.40); z = drop(at, CT); put(m.open_book(), (*at, z), 158)
    ph('round_spectacles', (at[0] - .02, at[1] - .015, z + .017), 200, .92, 3600)
    put(m.reading_stack(2), (-.42, 2.20, .002), 38)


def shelves(P):
    """What stands between the books. Each spot gets what fits it, no two alike beside each other."""
    kinds = [('abo', 'B07B8NZQ68', .16, .23, 1., 2200), ('ph', 'horse_statue_01', .16, .22, .95, 5000), ('abo', 'B07B8PXTSY', .11, .26, .9, 1800), ('ph', 'Camera_01', .21, .10, .82, 5200), ('ph', 'ceramic_vase_02', .22, .31, .78, 3000),
             ('ph', 'potted_plant_04', .16, .20, .75, None), ('ph', 'brass_vase_03', .12, .30, .62, 2200), ('ph', 'brass_goblets', .10, .16, .62, 900), ('ph', 'antique_ceramic_vase_01', .26, .45, .55, 3000)]
    last = {}; n = 0
    for x, y, z, w, h, yaw in P:
        for k in range(len(kinds)):
            kind, name, kw, kh, s, faces = kinds[(n + k) % len(kinds)]
            if kw * s > w - .01 or kh * s > h - .015 or any(abs(x - q[0]) + abs(z - q[1]) < 1.0 for q in last.get(name, [])): continue
            a = yaw + random.Random(n).uniform(-22, 22)
            if kind == 'abo': abo(name, (x, y, z), a, s, faces)
            else: ph(name, (x, y, z), a, s, faces, **(dict(only=['goblet_01']) if name == 'brass_goblets' else dict(only=['Camera_01']) if name == 'Camera_01' else {}))
            last.setdefault(name, []).append((x, z)); n += k + 1; break


def walls():
    """Pictures and plants where the room would look bare."""
    without(ph('hanging_picture_frame_03', (1.0, Y0 + .02, 1.62), 180, 1.25, 3000, ground=False, only=['frame_03'], bake='map', dens=1.3), 'glass')
    abo('B073P1CJTZ', (X0 + .012, -.95, 1.62), 90, 1.35, 456, bake='map', dens=1.4)
    # a lantern on the hearth, its candle lit
    lan = without(ph('wooden_lantern_01', (-1.24, 3.34, HEARTH + .003), 24, .62, 5000), 'glass'); lo, hi = bounds(lan); x, y = (lo.x + hi.x) / 2, (lo.y + hi.y) / 2; CANDLES.append((x, y, drop((x, y), lan, lo.z + .175) + .003, .022))
    # dry branches in a tall vase by the commode
    v = ph('antique_ceramic_vase_01', (1.62, 2.62, 0), 0, 1., 5000); top = bounds(v)[1].z; br = ph('dry_branches_medium_01', (0, 0, 0), 0, .95, None, only=['_a', '_c'], ground=False)
    for o, foot, tip, lean in zip(br, ((-.364, -.561), (.429, .353)), ((-.306, .544), (.426, -.306)), ((-.16, -.10, 1), (.12, .16, 1))):          # they lie on the ground: up into the vase
        P = [v.co for v in o.data.vertices]; z = lambda q: sum(p.z for p in P if (p.xy - Vector(q)).length < .06) / max(1, sum((p.xy - Vector(q)).length < .06 for p in P)); a, b = Vector((*foot, z(foot))), Vector((*tip, z(tip)))
        o.data.transform(Matrix.Translation(Vector((1.62, 2.62, top - .24))) @ (b - a).rotation_difference(Vector(lean)).to_matrix().to_4x4() @ Matrix.Translation(-a))


def fitting(M, at, face, kind='switch'):
    """A light switch or a socket on a wall, as old as the room's wiring: an ivory plate that has yellowed, a rocker or a round well with two pins. face: the way it looks, degrees."""
    ivory = pbr('switch_ivory', color=(.60, .52, .38), rough=.36); dark = pbr('switch_dark', color=(.030, .024, .018), rough=.5)
    Q = [block('fitting', (.084, .009, .084), (0, .0045, 0), ivory, bevel=.0035, uv=.3, seg=3)]
    if kind == 'switch':
        k = block('fitting', (.030, .008, .052), (0, .011, 0), ivory, bevel=.0025, uv=.3); k.data.transform(Matrix.Translation(Vector((0, .0015, 0))) @ Matrix.Rotation(.10, 4, 'X')); Q += [block('fitting', (.034, .0012, .056), (0, .0092, 0), dark, bevel=.0004, uv=.3), k]
    else:
        def round_(r0, r1, y0, y1, m, n=28):
            bm = bmesh.new(); rows = [[bm.verts.new((r * math.cos(i / n * 6.28318), y, r * math.sin(i / n * 6.28318))) for i in range(n)] for r, y in ((r0, y0), (r1, y1))]
            for i in range(n): bm.faces.new((rows[0][i], rows[0][(i + 1) % n], rows[1][(i + 1) % n], rows[1][i])[::-1])
            if r1 < .012 or m is dark: bm.faces.new(rows[1][::-1])
            bmesh.ops.recalc_face_normals(bm, faces=bm.faces); o = add('fitting', bm, m, angle=40); box_uv(o, .3); return o
        Q += [round_(.0245, .0225, .0092, .0098, ivory), round_(.0222, .0218, .0099, .0094, dark)] + [block('fitting', (.0045, .003, .0045), (x, .0102, 0), M['iron'], bevel=.001, uv=.3) for x in (-.0095, .0095)]
    for q in (-.031, .031):
        if kind == 'switch': Q.append(block('fitting', (.0055, .0018, .0055), (0, .0096, q), M['iron'], bevel=.0008, uv=.3))
    put([join(Q, 'fitting')], at, face - 90)


def silver(o):
    """A mirror's glass gets a stuff of its own: the page draws in it what stands before it (HearthRoom.reflected)."""
    me = o.data; me.materials.append(pbr('looking_glass', color=(.80, .82, .79), rough=.03, metal=1.)); R = o.matrix_world.to_3x3(); C = [(p, o.matrix_world @ p.center) for p in me.polygons if (R @ p.normal).normalized().x < -.999]; at = {}
    for p, c in C: at[round(c.x, 3)] = at.get(round(c.x, 3), 0) + p.area
    x = max(at, key=at.get)
    for p, c in C:
        if abs(c.x - x) < .0015: p.material_index = len(me.materials) - 1


def comforts(M):
    """What people who live here have hung up, put down and never put away: a corner with a stool and a game of chess, things on the mantel and the sill, a ukulele on its nail, switches where a hand looks for them."""
    # ---- the corner by the ladder ----
    ph('Ottoman_01', (-4.22, -1.34, 0), 98, .86, 4240)
    side = ph('side_table_tall_01', (-4.52, -.72, 0), 32, .74, None); z = drop((-4.52, -.72), side)
    B = ph('chess_set', (-4.52, -.72, z), 24, .62, 15000, tag='chess')
    ph('wicker_basket_02', (-3.86, -1.86, 0), 20, 1.32, 7000)
    ph('potted_plant_01', (-4.58, -1.98, 0), 60, .98, 46000, only=['stem', 'pebbles', 'pot', 'leaves'])
    without(ph('fancy_picture_frame_02', (X0 + .040, -1.70, 1.66), 90, .62, 7000, ground=False), 'glass')
    # ---- the right wall and the one behind ----
    silver(ph('ornate_mirror_01', (X1 - .020, .10, 1.62), -90, 1.12, 7000, ground=False)[0])
    ph('Ukulele_01', (.38, Y0 + .040, 1.46), 180, 1.12, 8912, ground=False); put([block('peg', (.012, .05, .012), (0, 0, 0), M['iron'], bevel=.003, uv=.3)], (.38, Y0 + .025, 1.46 + .245))
    # ---- the mantel and the sill ----
    my = BREAST - .135
    without(ph('standing_picture_frame_01', (FX + .57, my + .02, MANTEL), -98, .92, None), 'glass'); ph('ceramic_vase_01', (FX - .52, my + .01, MANTEL), 0, .60, 5000)
    lamp = without(ph('Lantern_01', (.00, Y1 + .125, WIN['z'][0] + .008), 24, .98, 7000), 'glass')
    for m in {m for o in lamp for m in o.data.materials}:
        for n in m.node_tree.nodes:
            if n.type == 'BSDF_PRINCIPLED': n.inputs['Transmission Weight'].default_value = 0                             # brass, whatever its file says
    # ---- wiring ----
    for at, face, kind in (((X1, DOOR['y'][1] + .23, 1.10), 180, 'switch'), ((X1, .62, .30), 180, 'socket'), ((X0, -.255, .27), 0, 'socket'), ((.86, Y0, .30), 90, 'socket')): fitting(M, at, face, kind)
    # the floor lamp's flex, from the middle of its coil up to the plug
    from hearthside import Parts, sweep, curve, ring, lathe
    P = Parts(); x, y, z = X0, -.255, .27; flex = pbr('flex', color=(.035, .026, .019), rough=.72)
    P.add(*sweep(curve([(x + .050, y, z), (x + .066, y + .001, z - .004), (x + .078, y + .004, z - .030), (x + .074, y + .012, z - .10), (x + .060, y + .022, z - .18), (x + .064, y + .036, .040), (x + .082, y + .050, .012), (x + .104, y + .047, .0075), (x + .118, y + .030, .0095)], 60), ring(8), .0031, tile=.05))
    P.add(*lathe([(0, .0105), (.0165, .0105), (.0172, .0125), (.0172, .026), (.0150, .032), (.0085, .044), (.0052, .054), (0, .055)], 24, at=(x, y, z), axis=(1, 0, 0), tile=.05)); put([P.object('flex', flex, 45)], (0, 0, 0))


def candle_heights():
    """The candles whose height was left open burn on top of what stands there."""
    small = [o for o in OUT if o.name.startswith(('wooden_candlestick', 'candle'))]
    for i, (x, y, z, h) in enumerate(CANDLES):
        if not z: CANDLES[i] = (x, y, drop((x, y), small) + .004, h)


def build():
    reset(); t = time.time(); M, objs = shell.build(); dens = dict(chimney=1.7, hearth_foot=1.5, slab=2.2, mantel=2., corbel=1.8, firebox=1.8, ceiling=.42, beams=.7, floor=1.15, lintel=1.6, sill_n=1.6, sill_w=1.3, hearthstone=2.6)
    for o in objs:
        base = o.name.split('.')[0]; glass = base.startswith('pane')
        keep([o], bake='none' if glass else 'map', dens=dens.get(base, .85), atlas='A', name=o.name)
    furnish(M); candle_heights(); P = deck_proxy(); print('built', round(time.time() - t, 1), 's')
    sc = bpy.context.scene; import json
    sc['lamps'] = json.dumps(LAMPS); sc['candles'] = json.dumps(CANDLES); sc['steam'] = json.dumps(STEAM)
    return M, OUT, P


if __name__ == '__main__':
    M, objs, P = build(); total = 0
    for o in sorted(objs, key=lambda o: -tris([o])):
        n = tris([o]); total += n
        if n > 1500: lo, hi = bounds([o]); print(f'{o.name[:38]:38s} {n:7d} {o["bake"]:5s} x {lo.x:.2f}..{hi.x:.2f} y {lo.y:.2f}..{hi.y:.2f} z {lo.z:.2f}..{hi.z:.2f}')
    print('total', total); bpy.ops.wm.save_as_mainfile(filepath=sys.argv[1], compress=False)
