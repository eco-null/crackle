"""The room itself: floor, plaster walls, timber ceiling, windows, door, and the stone chimney with its hearth and firebox."""
import math, random
import bpy, bmesh
import numpy as np
from mathutils import Vector, Matrix, noise
from common import *

X0, X1, Y0, Y1, H = -5.0, 2.0, -2.4, 4.2, 2.9          # the room
FX, BREAST, BW = -2.4, 3.70, 2.10                      # chimney: middle, front face, width
OPEN_W, OPEN_H, HEARTH = .95, .70, .36                 # the firebox's opening, and how high its floor lies
WIN = dict(x=(-.62, .82), z=(.62, 2.36))               # the window in the fireplace wall
WIN_W = dict(y=(.45, 2.55), z=(.80, 2.36))             # and the one in the left wall
DOOR = dict(y=(-1.75, -.85), h=2.08)                   # in the right wall
REVEAL = .30                                           # how deep the windows sit

# ---------- geometry ----------
def add(name, bm, mat=None, smooth=True, angle=40):
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o)
    if not me.uv_layers: me.uv_layers.new(name='UVMap')
    if mat: me.materials.append(mat)
    for p in me.polygons: p.use_smooth = smooth
    if smooth: me.set_sharp_from_angle(angle=math.radians(angle))
    return o


def apply(o):
    dg = bpy.context.evaluated_depsgraph_get(); me = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
    o.modifiers.clear(); old = o.data; o.data = me; bpy.data.meshes.remove(old)
    return o


def block(name, size, at, mat, bevel=.004, uv=1., turn=None, seg=2, rough=0., seed=0, offset=None, sub=0, skip=()):
    """A box with rounded edges, its middle at `at`. rough: hewn by hand, that deep (metres); skip: sides nobody sees (-x +x -y +y -z +z)."""
    bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts: v.co = Vector([v.co[i] * size[i] for i in range(3)])
    if bevel: bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel, segments=seg, affect='EDGES', profile=.6)
    if skip:
        bm.normal_update(); dirs = {'-x': (-1, 0, 0), '+x': (1, 0, 0), '-y': (0, -1, 0), '+y': (0, 1, 0), '-z': (0, 0, -1), '+z': (0, 0, 1)}
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if any(f.normal.dot(Vector(dirs[s])) > .9 for s in skip)], context='FACES')
    if sub or rough:
        long = max(range(3), key=lambda i: size[i]); step = sub or .06
        n = max(1, int(size[long] / step))
        for k in range(1, n):
            p = Vector((0, 0, 0)); p[long] = (k / n - .5) * size[long]; d = Vector((0, 0, 0)); d[long] = 1
            bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=p, plane_no=d)
        for a in range(3):
            if a == long or not rough: continue
            m = max(1, int(size[a] / .05))
            for k in range(1, m):
                p = Vector((0, 0, 0)); p[a] = (k / m - .5) * size[a]; d = Vector((0, 0, 0)); d[a] = 1
                bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=p, plane_no=d)
    if rough:
        bm.normal_update(); long = max(range(3), key=lambda i: size[i])
        for v in bm.verts:
            q = v.co.copy(); q[long] *= .35; q = q * 9 + Vector((seed * 7.1, 0, seed * 3.3))
            v.co += v.normal * rough * (noise.fractal(q, 1., 2., 3) - .25)
    o = add(name, bm, mat); o.data.transform(Matrix.Translation(Vector(at)))
    rnd = random.Random(seed * 77 + int(at[0] * 100) + int(at[1] * 10)); box_uv(o, uv, offset or (rnd.random(), rnd.random()), turn)
    return weighted(o)


def weighted(o):
    m = o.modifiers.new('wn', 'WEIGHTED_NORMAL'); m.keep_sharp = True; m.weight = 80
    return apply(o)


def sheet(name, origin, u, v, us, vs, holes, mat, uv=2., flip=False, cell=.45):
    """A flat wall as one connected grid with rectangular holes. origin + u*a + v*b; us, vs: its extent; holes: (u0, u1, v0, v1)."""
    def cuts(lo, hi, extra):
        c = sorted({lo, hi, *[e for e in extra if lo < e < hi]}); out = []
        for a, b in zip(c, c[1:]):
            n = max(1, round((b - a) / cell)); out += [a + (b - a) * i / n for i in range(n)]
        return out + [c[-1]]
    A = cuts(*us, [h[i] for h in holes for i in (0, 1)]); B = cuts(*vs, [h[i] for h in holes for i in (2, 3)])
    origin, u, v = Vector(origin), Vector(u), Vector(v)
    bm = bmesh.new(); V = [[bm.verts.new(origin + u * a + v * b) for b in B] for a in A]; uvl = bm.loops.layers.uv.new('UVMap')
    for i in range(len(A) - 1):
        for j in range(len(B) - 1):
            a, b = (A[i] + A[i + 1]) / 2, (B[j] + B[j + 1]) / 2
            if any(h[0] < a < h[1] and h[2] < b < h[3] for h in holes): continue
            q = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
            if flip: q.reverse()
            f = bm.faces.new([V[x][y] for x, y in q])
            for l, (x, y) in zip(f.loops, q): l[uvl].uv = (A[x] / uv, B[y] / uv)
    bmesh.ops.delete(bm, geom=[x for x in bm.verts if not x.link_faces], context='VERTS')
    return add(name, bm, mat, smooth=False)


class Relief:
    """A displacement picture read as heights at (u, v) in tiles. soft: rounds its forms off, in picture elements."""
    def __init__(self, name, soft=0):
        from PIL import Image
        d = np.asarray(Image.open(tex(name, 'disp', '1k')).convert('L'), dtype=np.float32) / 255
        if soft:
            from scipy.ndimage import gaussian_filter
            d = gaussian_filter(d, soft, mode='wrap')
        lo, hi = np.percentile(d, [2, 98]); self.d = np.clip((d - lo) / (hi - lo), 0, 1); self.n = d.shape[0]
    def __call__(self, u, v):
        n = self.n; x, y = (u % 1) * n, ((1 - v) % 1) * n; i, j = int(x), int(y); a, b = x - i, y - j
        g = lambda p, q: float(self.d[q % n, p % n])
        return (g(i, j) * (1 - a) + g(i + 1, j) * a) * (1 - b) + (g(i, j + 1) * (1 - a) + g(i + 1, j + 1) * a) * b


# ---------- materials ----------
def materials():
    M = {}
    M['plaster'] = ph_pbr('painted_plaster_wall', as_='plaster', tint=(.95, .83, .66), bump=.9)
    M['floor'] = ph_pbr('old_wooden_floor_02', as_='floor', tint=(1.05, .86, .72), bump=.8)
    M['stone'] = ph_pbr('rustic_stone_wall', as_='stone', tint=(1., .95, .9), bump=1.1)
    M['beam'] = ph_pbr('rough_wood', as_='beam', tint=(.66, .43, .27), bump=1.1)
    M['boards'] = ph_pbr('weathered_planks', as_='boards', tint=(1.15, .82, .58), bump=1.)
    M['trim'] = ph_pbr('walnut_veneer', as_='trim', res='1k', tint=(.40, .30, .23), bump=.5)
    M['iron'] = pbr('iron', color=(.022, .021, .02), rough=.48, metal=.7)
    M['glass'] = pbr('glass', color=(.9, .95, 1), rough=.02, transmission=1.)
    M['brass'] = pbr('brass', color=(.62, .43, .18), rough=.28, metal=1.)
    return M


# ---------- parts ----------
def floor(M):
    return [sheet('floor', (0, 0, 0), (1, 0, 0), (0, 1, 0), (X0, X1), (Y0, Y1), [(X0 + 1.7, X0 + 3.4, 3.72, Y1)], M['floor'], uv=2.1)]


def walls(M):
    x, z = WIN['x'], WIN['z']; p = M['plaster']; out = []
    north = sheet('wall_n', (0, Y1, 0), (1, 0, 0), (0, 0, 1), (X0, X1), (0, H), [(*x, *z), (FX - BW / 2 + .06, FX + BW / 2 - .06, 0, H)], p, uv=2.6)
    y, zw = WIN_W['y'], WIN_W['z']
    west = sheet('wall_w', (X0, 0, 0), (0, 1, 0), (0, 0, 1), (Y0, Y1), (0, H), [(*y, *zw)], p, uv=2.6)
    east = sheet('wall_e', (X1, 0, 0), (0, 1, 0), (0, 0, 1), (Y0, Y1), (0, H), [(*DOOR['y'], 0, DOOR['h'])], p, uv=2.6, flip=True)
    south = sheet('wall_s', (0, Y0, 0), (1, 0, 0), (0, 0, 1), (X0, X1), (0, H), [], p, uv=2.6, flip=True)
    out += [north, west, east, south]
    # the windows' plastered reveals
    r = REVEAL
    out.append(sheet('rev_n0', (x[0], Y1, 0), (0, 1, 0), (0, 0, 1), (0, r), z, [], p, uv=2.6))
    out.append(sheet('rev_n1', (x[1], Y1, 0), (0, 1, 0), (0, 0, 1), (0, r), z, [], p, uv=2.6, flip=True))
    out.append(sheet('rev_n2', (0, Y1, z[1]), (1, 0, 0), (0, 1, 0), x, (0, r), [], p, uv=2.6, flip=True))
    out.append(sheet('rev_w0', (X0, y[0], 0), (-1, 0, 0), (0, 0, 1), (0, r), zw, [], p, uv=2.6))
    out.append(sheet('rev_w1', (X0, y[1], 0), (-1, 0, 0), (0, 0, 1), (0, r), zw, [], p, uv=2.6, flip=True))
    out.append(sheet('rev_w2', (X0, 0, zw[1]), (0, 1, 0), (-1, 0, 0), y, (0, r), [], p, uv=2.6, flip=True))
    return [join(out, 'walls')]


def skirting(M):
    t = M['trim']; out = []; h, d = .13, .018
    def run(a, b, axis, at, inward):
        size = (b - a, d, h) if axis == 'x' else (d, b - a, h)
        c = ((a + b) / 2, at + inward * d / 2, h / 2) if axis == 'x' else (at + inward * d / 2, (a + b) / 2, h / 2)
        out.append(block('skirting', size, c, t, bevel=.005, uv=.9, skip=('-z', '+y' if axis == 'x' and inward < 0 else '-y' if axis == 'x' else '+x' if inward < 0 else '-x')))
    run(X0, FX - BW / 2, 'x', Y1, -1); run(FX + BW / 2, X1, 'x', Y1, -1); run(X0, X1, 'x', Y0, 1)
    run(Y0, Y1, 'y', X0, 1); run(Y0, DOOR['y'][0] - .09, 'y', X1, -1); run(DOOR['y'][1] + .09, Y1, 'y', X1, -1)
    return [join(out, 'skirting')]


def ceiling(M):
    out = [sheet('ceiling', (0, 0, H), (1, 0, 0), (0, 1, 0), (X0, X1), (Y0, Y1), [], M['boards'], uv=1.7, flip=True)]
    for p in out[0].data.uv_layers[0].data: p.uv = (p.uv[1], p.uv[0])                    # boards across the beams
    beams = []
    for i, x in enumerate((-4.45, -3.55 + .1, -2.4 + 0, -1.35, -.3, .75, 1.7)):
        if i in (1, 5): x += .0
        beams.append(block('beam', (.17, Y1 - Y0 + .1, .21), (x, (Y0 + Y1) / 2, H - .095), M['beam'], bevel=.012, uv=1.35, turn=None, rough=.012, seed=i, sub=.22, skip=('+z', '+y', '-y')))
    # the wall plates they rest on
    beams.append(block('plate', (X1 - X0, .09, .16), ((X0 + X1) / 2, Y0 + .045, H - .30), M['beam'], bevel=.01, uv=1.35, turn='yz', rough=.008, seed=11, sub=.25, skip=('-y', '-x', '+x')))
    for b in beams[:-1]:                                                                    # the grain runs along
        pass
    out.append(join(beams, 'beams'))
    return out


def chimney(M):
    """The breast as one skin of rubble, laid over left side, front and right side, pushed out by the stones' real relief, but softly: a sharp
    ledge would catch the fire's light as a splinter. The mouth has a surround of dressed stone (mason.py), an iron bar under its lintel, an oak mantel above."""
    import mason, hearthside
    R = Relief('rustic_stone_wall', 7); T = 1.75; DEEP = .027; out = []
    d = Y1 - BREAST; L = d + BW + d; x0, x1 = FX - BW / 2, FX + BW / 2; r = .035
    def base(s):
        # position and outward normal along the way round, corners rounded
        if s < d - r: return Vector((x0, Y1 - s, 0)), Vector((-1, 0, 0))
        if s < d + r:
            a = (s - d + r) / (2 * r) * math.pi / 2; n = Vector((-math.cos(a), -math.sin(a), 0)); return Vector((x0 + r, BREAST + r, 0)) + n * r, n
        if s < d + BW - r: return Vector((x0 + s - d, BREAST, 0)), Vector((0, -1, 0))
        if s < d + BW + r:
            a = (s - d - BW + r) / (2 * r) * math.pi / 2; n = Vector((math.sin(a), -math.cos(a), 0)); return Vector((x1 - r, BREAST + r, 0)) + n * r, n
        return Vector((x1, BREAST + s - d - BW, 0)), Vector((1, 0, 0))
    o0, o1 = d + BW / 2 - OPEN_W / 2 - .11, d + BW / 2 + OPEN_W / 2 + .11; top = HEARTH + OPEN_H + .11                    # the hole ends behind the surround
    def lines(a, b, step, keep):
        c = sorted({a, b, *[k for k in keep if a < k < b]}); g = []
        for p, q in zip(c, c[1:]):
            n = max(1, round((q - p) / step)); g += [p + (q - p) * i / n for i in range(n)]
        return g + [b]
    S = lines(0, L, .0135, [o0, o1]); Z = lines(0, H, .0135, [HEARTH, top])
    bm = bmesh.new(); uvl = bm.loops.layers.uv.new('UVMap'); V = {}
    def vert(i, j):
        if (i, j) not in V:
            s, z = S[i], Z[j]; p, n = base(s); h = R(s / T, z / T)
            edge = min(1, min(abs(s - 0), abs(s - L)) / .05)
            V[i, j] = bm.verts.new(p + n * (DEEP * (h - .30) * edge) + Vector((0, 0, z)))
        return V[i, j]
    for i in range(len(S) - 1):
        for j in range(len(Z) - 1):
            s, z = (S[i] + S[i + 1]) / 2, (Z[j] + Z[j + 1]) / 2
            if o0 < s < o1 and HEARTH < z < top: continue
            if z < HEARTH and d + .02 < s < d + BW - .02: continue                         # behind the hearth
            q = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
            f = bm.faces.new([vert(*k) for k in q])
            for l, (a, b) in zip(f.loops, q): l[uvl].uv = (S[a] / T, Z[b] / T)
    st = add('chimney', bm, M['stone'], angle=75)
    m = st.modifiers.new('d', 'DECIMATE'); m.ratio = .20; apply(st)
    for p in st.data.polygons: p.use_smooth = True
    out.append(st); out.append(mason.mouth(OPEN_W, OPEN_H, (FX, BREAST, HEARTH)))
    # a flat bar carries the lintel, bent to its camber, its ends let into the jambs; the smith's hammer shows on it
    w = OPEN_W + .07; bar = block('lintel', (w, .060, .0115), (FX, BREAST - mason.PROUD + .064, HEARTH + OPEN_H - .0060), hearthside.iron(), bevel=.0022, uv=.12, sub=.03, seg=2, skip=('-x', '+x'))
    for v in bar.data.vertices:
        x, y = (v.co.x - FX) / (OPEN_W / 2), v.co.y * 31; v.co.z += mason.CAMBER * max(0., 1 - x * x) + .0007 * noise.noise(Vector((x * 9, y * .3, 2))); v.co.y += .0013 * noise.noise(Vector((x * 7, 1, 5 + round(y / 1.8))))
    out.append(bar)
    mantel = block('mantel', (2.36, .30, .19), (FX, BREAST - .115, 1.40), M['beam'], bevel=.014, uv=1.5, turn='yz', rough=.016, seed=5, sub=.05, seg=3, skip=()); out.append(mantel)
    mantel.data.materials.append(hearthside.endgrain()); uv = mantel.data.uv_layers.active.data          # sawn off at both ends
    for p in mantel.data.polygons:
        if abs(p.normal.x) < .75: continue
        p.material_index = 1
        for i in p.loop_indices: v = mantel.data.vertices[mantel.data.loops[i].vertex_index].co; uv[i].uv = ((v.y - BREAST + .115) / .32 + .5, (v.z - 1.40) / .21 + .5)
    for k, dx in enumerate((-.78, .78)): out.append(corbel(M, FX + dx, 1.311, k))
    return out


def corbel(M, x, top, seed, w=.125, deep=.205, high=.205):
    """An oak bracket under the mantel: an upright nose, a hollow and a round swept back to the wall, its edges eased with a plane."""
    P = [(.012, 0), (-deep, 0), (-deep, -.054)]
    P += [(-deep + .012 + .062 * math.sin(a), -.060 - .058 * (1 - math.cos(a))) for a in [math.pi / 2 * i / 7 for i in range(8)]]                                   # the hollow
    c = P[-1]; P += [(c[0] + .012 + .098 * math.sin(a), c[1] - .004 - .071 * (1 - math.cos(a)) ** .9) for a in [math.pi / 2 * i / 8 for i in range(9)]]                # the round
    P += [(P[-1][0] + .004, -high + .004), (P[-1][0] + .012, -high), (.012, -high)]
    bm = bmesh.new(); A, B = [[bm.verts.new((x + s * w / 2, BREAST + y, top + z)) for y, z in P] for s in (-1, 1)]; n = len(P)
    for i in range(n - 1): bm.faces.new([A[i], A[i + 1], B[i + 1], B[i]])
    bm.faces.new(A[::-1]); bm.faces.new(B); bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    edges = [e for e in bm.edges if len(e.link_faces) == 2 and abs(e.calc_face_angle(0)) > 1.0 and (e.verts[0].co - e.verts[1].co).length > .001]
    bmesh.ops.bevel(bm, geom=edges, offset=.006, segments=2, affect='EDGES', profile=.6)
    for v in bm.verts: v.co += Vector((.0016 * noise.noise(v.co * 14), .0016 * noise.noise(v.co * 14 + Vector((9, 0, 0))), 0))
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
    o = add('corbel', bm, M['beam'], angle=35); uv = o.data.uv_layers[0]; me = o.data; rnd = random.Random(seed + 4).random()
    along = [0.]
    for a, b in zip(P, P[1:]): along.append(along[-1] + math.dist(a, b))
    def way(y, z):                                                                          # how far along the profile
        best = (9., 0.)
        for a, b, l in zip(P, P[1:], along): ux, uy = b[0] - a[0], b[1] - a[1]; n = math.hypot(ux, uy); t = min(1., max(0., ((y - a[0]) * ux + (z - a[1]) * uy) / n / n)); best = min(best, (math.hypot(y - a[0] - t * ux, z - a[1] - t * uy), l + t * n))
        return best[1]
    for p in me.polygons:                                                                   # sawn from a post: the grain follows the front down, and runs upright on the sides
        for li in p.loop_indices:
            c = me.vertices[me.loops[li].vertex_index].co; uv.data[li].uv = ((c.y / 1.4 + rnd, c.z / 1.4 + rnd * .7) if abs(p.normal.x) > .6 else (c.x / 1.4 + rnd + .31, -way(c.y - BREAST, c.z - top) / 1.4 + rnd * .3))
    return weighted(o)


def hearth(M):
    import mason
    out = []; w, front = 2.62, 3.12; x0, x1 = FX - w / 2, FX + w / 2; R = Relief('rustic_stone_wall', 5); T = 1.75; DEEP = .030
    # its stone foot, front and ends
    top = HEARTH - .055; d = BREAST - front; L = d + w + d; bm = bmesh.new(); uvl = bm.loops.layers.uv.new('UVMap')
    S = [L * i / 236 for i in range(237)]; Z = [top * j / 22 for j in range(23)]; r = .03
    def base(s):
        if s < d - r: return Vector((x0, BREAST - s, 0)), Vector((-1, 0, 0))
        if s < d + r: a = (s - d + r) / (2 * r) * math.pi / 2; n = Vector((-math.cos(a), -math.sin(a), 0)); return Vector((x0 + r, front + r, 0)) + n * r, n
        if s < d + w - r: return Vector((x0 + s - d, front, 0)), Vector((0, -1, 0))
        if s < d + w + r: a = (s - d - w + r) / (2 * r) * math.pi / 2; n = Vector((math.sin(a), -math.cos(a), 0)); return Vector((x1 - r, front + r, 0)) + n * r, n
        return Vector((x1, front + s - d - w, 0)), Vector((1, 0, 0))
    V = [[None] * len(Z) for _ in S]
    for i, s in enumerate(S):
        p, n = base(s)
        for j, z in enumerate(Z): V[i][j] = bm.verts.new(p + n * DEEP * (R(s / T + .37, z / T + .21) - .55) + Vector((0, 0, z)))
    for i in range(len(S) - 1):
        for j in range(len(Z) - 1):
            f = bm.faces.new([V[i][j], V[i + 1][j], V[i + 1][j + 1], V[i][j + 1]])
            for l, (a, b) in zip(f.loops, ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))): l[uvl].uv = (S[a] / T + .37, Z[b] / T + .21)
    foot = add('hearth_foot', bm, M['stone'], angle=75); m = foot.modifiers.new('d', 'DECIMATE'); m.ratio = .5; apply(foot); out.append(foot)
    out.append(mason.hearthslabs((FX, BREAST, HEARTH))); return out                          # and two great slabs on it


def firebox(M):
    """What the fire lights from inside: see firebox.py."""
    import firebox
    return [firebox.build(FX, BREAST, HEARTH, OPEN_W, OPEN_H)]


def window(M, width, height, cols, rows, mat=None):
    """An oak casement in its own plane: x along it from the middle, z up from the sill, room side at -y."""
    t = mat or M['trim']; out = []; f, d = .062, .06; w, h = width, height
    def bar(sx, sz, x, z, dy=.0, dep=d, bev=.006): out.append(block('win', (sx, dep, sz), (x, dy, z), t, bevel=bev, uv=.7, turn='y' if sz > sx else None, skip=('+y',)))
    bar(f, h, -w / 2 + f / 2, h / 2); bar(f, h, w / 2 - f / 2, h / 2); bar(w - 2 * f, f, 0, h - f / 2); bar(w - 2 * f, f, 0, f / 2)
    leaves = 2; lw = (w - 2 * f) / leaves; s = .048
    for k in range(leaves):
        cx = -w / 2 + f + lw * (k + .5)
        for sx in (-1, 1): bar(s, h - 2 * f, cx + sx * (lw / 2 - s / 2), h / 2, -.012, .045)
        for z in (f + s / 2, h - f - s / 2): bar(lw - 2 * s, s, cx, z, -.012, .045)
        iw, ih = lw - 2 * s, h - 2 * f - 2 * s
        for c in range(1, cols): bar(.02, ih, cx - iw / 2 + iw * c / cols, h / 2, -.008, .028, .004)
        for r in range(1, rows): bar(iw, .02, cx, f + s + ih * r / rows, -.008, .0275, .004)
    for sx in (-1, 1): out.append(block('latch', (.016, .02, .11), (sx * .026, -.045, h * .45), M['brass'], bevel=.004, uv=.3))
    out.append(block('handle', (.09, .014, .018), (.06, -.058, h * .45), M['brass'], bevel=.005, uv=.3))
    return out


def pane(width, height, M):
    bm = bmesh.new(); w, h = width / 2, height
    f = bm.faces.new([bm.verts.new(p) for p in ((-w, 0, 0), (w, 0, 0), (w, 0, h), (-w, 0, h))]); return add('pane', bm, M['glass'], smooth=False)


def windows(M):
    out = []; x, z = WIN['x'], WIN['z']; w, h = x[1] - x[0], z[1] - z[0]
    n = window(M, w, h, 2, 5); g = pane(w - .1, h - .1, M); g.data.transform(Matrix.Translation((0, 0, .05)))
    for o in [*n, g]: o.data.transform(Matrix.Translation((sum(x) / 2, Y1 + REVEAL - .03, z[0])))
    out += [join(n, 'window_n'), g]; g.name = 'pane_n'
    y, z = WIN_W['y'], WIN_W['z']; w, h = y[1] - y[0], z[1] - z[0]
    n = window(M, w, h, 3, 4); g = pane(w - .1, h - .1, M); g.data.transform(Matrix.Translation((0, 0, .05)))
    T = Matrix.Translation((X0 - REVEAL + .03, sum(y) / 2, z[0])) @ Matrix.Rotation(math.pi / 2, 4, 'Z')
    for o in [*n, g]: o.data.transform(T)
    out += [join(n, 'window_w'), g]; g.name = 'pane_w'
    # a deep oak sill in each, the one by the fire wide enough to sit on
    x, z = WIN['x'], WIN['z']
    out.append(block('sill_n', (x[1] - x[0] + .10, REVEAL + .07, .038), (sum(x) / 2, Y1 + REVEAL / 2 - .065, z[0] - .012), M['trim'], bevel=.008, uv=1., skip=('+y',)))
    out.append(block('sill_w', (REVEAL + .05, y[1] - y[0] + .10, .034), (X0 - REVEAL / 2 + .055, sum(y) / 2, WIN_W['z'][0] - .012), M['trim'], bevel=.008, uv=1., turn='z', skip=('-x',)))
    return out


def stops(M):
    """The wall is as thin as paper and the planks hang behind it: without these the evening shone in between the two, a bright line down the door's edge."""
    y0, y1 = DOOR['y']; h = DOOR['h']; t = M['trim']
    return [block('stop', (.076, .118, h + .12), (X1 + .043, y, (h + .12) / 2), t, bevel=0, uv=1.1, turn='x') for y in (y0 - .061, y1 + .061)] + [block('stop', (.076, y1 - y0 + .24, .118), (X1 + .043, (y0 + y1) / 2, h + .061), t, bevel=0, uv=1.1)]


def door(M):
    """A plank door with iron strap hinges, shut."""
    y0, y1 = DOOR['y']; h = DOOR['h']; t = M['trim']; out = []
    n = 6; w = (y1 - y0 - .012) / n
    for i in range(n): out.append(block('plank', (.045, w - .003, h - .012), (X1 + .035, y0 + .006 + w * (i + .5), h / 2 + .003), t, bevel=.006, uv=1.1, turn='x', skip=('+x', '-z'), offset=(i * .17, i * .31)))
    for z in (.28, h - .28):
        out.append(block('strap', (.007, y1 - y0 - .16, .038), (X1 + .010, (y0 + y1) / 2 - .06, z), M['iron'], bevel=.0025, uv=.3))
        for k in range(5): out.append(block('nail', (.007, .014, .014), (X1 + .005, y0 + .09 + k * .15, z), M['iron'], bevel=.003, uv=.3))
    a = .085
    for y in (y0 - a / 2, y1 + a / 2): out.append(block('jamb', (.035, a, h + a), (X1 - .012, y, (h + a) / 2), t, bevel=.006, uv=1.1, turn='x', skip=('+x', '-z')))
    out.append(block('head', (.035, y1 - y0, a), (X1 - .012, (y0 + y1) / 2, h + a / 2), t, bevel=.006, uv=1.1, skip=('+x',)))
    # a lever handle on its plate
    out.append(block('plate', (.006, .042, .20), (X1 + .010, y1 - .095, 1.0), M['iron'], bevel=.003, uv=.3))
    out.append(block('stem', (.045, .016, .016), (X1 - .012, y1 - .095, 1.03), M['iron'], bevel=.006, uv=.3))
    out.append(block('lever', (.014, .115, .018), (X1 - .034, y1 - .145, 1.03), M['iron'], bevel=.006, uv=.3))
    out.append(block('rebate', (.02, y1 - y0 + .24, h + .20), (X1 + .078, (y0 + y1) / 2, h / 2 + .02), t, bevel=0, uv=1.1, turn='x'))      # what the planks shut against: no evening comes in round them
    return [join(out + stops(M), 'door')]


def build():
    M = materials(); out = []
    for part in (floor, walls, skirting, ceiling, chimney, hearth, firebox, windows, door): out += part(M)
    return M, out


if __name__ == '__main__':
    import sys, time
    reset(); t = time.time(); M, objs = build(); print('built', time.time() - t)
    for o in objs: print(f'{o.name:14s} {tris([o]):7d}')
    def light(kind, at, energy, color, size=.3, **k):
        L = bpy.data.lights.new('l', kind); L.energy = energy; L.color = color
        if kind == 'AREA': L.size = size
        else: L.shadow_soft_size = size
        o = bpy.data.objects.new('l', L); o.location = at; bpy.context.scene.collection.objects.link(o); return o
    light('POINT', (FX, 3.93, .62), 60, (1, .42, .12), .12); light('POINT', (.62, .1, 1.35), 22, (1, .68, .40), .12); light('POINT', (-4.5, 0, 1.6), 30, (1, .68, .40), .12)
    w = bpy.data.worlds.new('w'); bpy.context.scene.world = w; w.use_nodes = True; w.node_tree.nodes['Background'].inputs[0].default_value = (.10, .19, .42, 1); w.node_tree.nodes['Background'].inputs[1].default_value = .6
    out = sys.argv[1]
    for name, at, look, fov in (('a', (.1, -.9, 1.0), (-1.2, 4, 1.05), 44), ('b', (1.5, -2.0, 1.6), (-2.3, 3.4, .95), 58), ('c', (-2.1, 2.0, .9), (-2.4, 3.7, .75), 50)):
        if len(sys.argv) > 2 and name not in sys.argv[2]: continue
        t = time.time(); preview(f'{out}_{name}.jpg', at, look, fov, spp=40, exposure=.6); print(name, time.time() - t)
