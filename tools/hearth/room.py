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
from shell import X0, X1, Y0, Y1, H, FX, BREAST, HEARTH, OPEN_W, OPEN_H, WIN, WIN_W, block, add, apply

OUT = []
MANTEL = 1.495                                            # top of the mantel beam
LAMPS = []                                                # (bulb, power in watts, shade object or None)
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
    try: return call(m)
    except AttributeError as e: print('without', module, e); return None


def split_shade(o, z0, bulb, watts, tone=(1., .60, .30), glow=1.):
    """Cuts the lampshade off a scanned lamp and lets it glow from the bulb inside: per vertex, stored in the attribute 'glow' (radiosity over albedo)."""
    bm = bmesh.new(); bm.from_mesh(o.data); up = [f for f in bm.faces if f.calc_center_median().z > z0]
    me = o.data.copy(); s = bpy.data.objects.new(o.name + '.shade', me); bpy.context.scene.collection.objects.link(s)
    b2 = bm.copy(); bmesh.ops.delete(bm, geom=up, context='FACES'); bm.to_mesh(o.data); bm.free()
    b2.faces.ensure_lookup_table(); bmesh.ops.delete(b2, geom=[f for f in b2.faces if f.calc_center_median().z <= z0], context='FACES')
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
    rug = abo('B0735VV7XT', (-2.62, 1.80, .001), 0, 1.02, 9000, bake='map', dens=1.1)
    sofa = abo('B0714QGC72', (-4.36, 1.50, 0), 90, 1., 30000, bake='map', dens=1.15)
    chair = abo('B071W5V75T', (-1.00, 2.36, 0), -50, 1., 15000, bake='map', dens=1.15)
    CT = (-2.66, 1.62); table = abo('B07HSG8DPR', (*CT, 0), 24, .92, 1336, bake='map', dens=1.2)
    side = ph('side_table_tall_01', (-.22, 3.02, 0), 10, .80, None, bake='map', dens=1.2)

    # ---- on the coffee table ----
    tz = drop(CT, table); on = lambda dx, dy: (CT[0] + dx, CT[1] + dy, tz)
    ph('tea_set_01', on(-.18, .20), 200, 1., 2600, only=['teapot_01', 'teapot_01_lid'], tag='teapot')
    for dx, dy, a, c in ((.14, .26, 40, '01'), (-.28, -.24, 160, '02')):
        x, y, _ = on(dx, dy); ph('tea_set_01', (x, y, tz), a, 1., 900, only=[f'saucer_circular_0{3 if c == "01" else 4}'], tag='saucer'); ph('tea_set_01', (x, y, tz + .011), a, 1., 1500, only=[f'cup_small_{c}'], tag='cup')
    ph('brass_candleholders', on(.30, .02), 0, .62, 1500, only=['candleholder_01'], tag='candle'); CANDLES.append((CT[0] + .30, CT[1] + .02, 0, .024))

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
    ph('mantel_clock_01', (FX + .30, my - .01, MANTEL), 0, .80, 4000)
    ph('brass_vase_03', (FX + .86, my, MANTEL), 0, .62, 2500)
    # ---- the corner left of the fire ----
    ph('vintage_grandfather_clock_01', (-4.60, 3.93, 0), 0, 1., 9000, bake='map', dens=1.1)
    pot = abo('B07QC6X16K', (-4.50, 3.10, 0), 15, 1.12, 3000); pz = bounds(pot)[1].z - .05; dirt = ph_pbr('brown_mud_leaves_01', res='1k', as_='soil', tint=(.35, .28, .22)); soil((-4.50, 3.10, pz), .150, dirt)
    tree = ph('pachira_aquatica_01', (-4.50, 3.12, pz - .02), 40, .92, None, only=['bark_d', 'leaves_d'])
    # ---- by the window ----
    ph('potted_plant_02', (.52, Y1 + .12, WIN['z'][0] + .008), 30, .62, None)
    ph('potted_plant_04', (.22, Y1 + .13, WIN['z'][0] + .008), 0, .72, None)
    # ---- the right wall ----
    ph('GothicCommode_01', (X1 - .29, 1.60, 0), -90, 1., None, bake='map', dens=1.1); cz = 1.21
    ph('hanging_picture_frame_02', (X1 - .02, 1.60, 1.80), -90, 1.15, 2500, ground=False, bake='map', dens=1.4)
    ph('wine_bottles_01', (X1 - .20, 1.70, cz), 0, 1., 1600, only=['burgundy']); ph('wine_bottles_01', (X1 - .28, 1.62, cz), 0, 1., 1600, only=['champagne'])
    ph('brass_goblets', (X1 - .40, 1.52, cz), 0, .55, 900, only=['goblet_01']); ph('brass_goblets', (X1 - .34, 1.44, cz), 50, .55, 900, only=['goblet_02'])
    ph('marble_bust_01', (X1 - .27, 2.0, cz), -70, .80, 6000)
    # ---- whatever the others built ----
    optional('hearthside', lambda m: hearthside(m, sofa, chair)); optional('library', lambda m: library(m))


def hearthside(m, sofa, chair): pass
def library(m): pass


def candle_heights():
    """The candles whose height was left open burn on top of what stands there."""
    small = [o for o in OUT if o.name.startswith(('wooden_candlestick', 'candle'))]
    for i, (x, y, z, h) in enumerate(CANDLES):
        if not z: CANDLES[i] = (x, y, drop((x, y), small) + .004, h)


def build():
    reset(); t = time.time(); M, objs = shell.build(); dens = dict(chimney=1.5, hearth_foot=1.3, slab=1.6, mantel=1.6, corbel=1.4, firebox=1.8, ceiling=.55, beams=.75, floor=1.15, lintel=1.)
    for o in objs:
        base = o.name.split('.')[0]; glass = base.startswith('pane')
        keep([o], bake='none' if glass else 'map', dens=dens.get(base, .85), atlas='A', name=o.name)
    furnish(M); candle_heights(); P = deck_proxy(); print('built', round(time.time() - t, 1), 's')
    sc = bpy.context.scene; import json
    sc['lamps'] = json.dumps(LAMPS); sc['candles'] = json.dumps(CANDLES)
    return M, OUT, P


if __name__ == '__main__':
    M, objs, P = build(); total = 0
    for o in sorted(objs, key=lambda o: -tris([o])):
        n = tris([o]); total += n
        if n > 1500: lo, hi = bounds([o]); print(f'{o.name[:38]:38s} {n:7d} {o["bake"]:5s} x {lo.x:.2f}..{hi.x:.2f} y {lo.y:.2f}..{hi.y:.2f} z {lo.z:.2f}..{hi.z:.2f}')
    print('total', total); bpy.ops.wm.save_as_mainfile(filepath=sys.argv[1], compress=False)
