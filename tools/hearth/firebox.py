"""The inside of the fireplace: firebricks laid one by one, blackened by years of fires and burnt clean again where the flames stand.

The walls are one strip, left cheek, back, right cheek, unrolled into one picture together with the floor, so that the soot lies where this
fire would have put it: pale scorched brick right behind the logs, black above it, the bricks' own colour only low down at the front."""
import math, os, sys
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy, bmesh
from mathutils import Vector
from common import CACHE, pbr, preview, reset

GEN = os.path.join(CACHE, 'gen', 'firebox')
CHEEK, WALL_H, FLOOR_D = .472, .93, .60                    # metres
PX = 1220.                                                 # picture elements to the metre


def smooth(a, b, x): t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)


def noise(X, Y, cell, seed, octaves=4, gain=.5):
    """Smooth noise about -1..1 over positions in metres."""
    out = np.zeros_like(X); amp = 1.; total = 0.
    for o in range(octaves):
        rng = np.random.default_rng(seed * 97 + o); g = rng.uniform(-1, 1, (257, 257)).astype('f4'); x, y = X / cell + 31.7 * o, Y / cell + 11.3 * o; i, j = np.floor(x).astype(int), np.floor(y).astype(int); a, b = x - i, y - j; a, b = a * a * (3 - 2 * a), b * b * (3 - 2 * b)
        q = lambda p, r: g[(j + r) % 257, (i + p) % 257]
        out += amp * ((q(0, 0) * (1 - a) + q(1, 0) * a) * (1 - b) + (q(0, 1) * (1 - a) + q(1, 1) * a) * b); total += amp; amp *= gain; cell *= .5
    return out / total * 1.7


def bricks(X, Y, L, B, joint, seed, bond=.5):
    """Distance to the nearest joint (metres), and each brick's own numbers."""
    row = np.floor(Y / B).astype(int); off = np.where(row % 2 == 0, 0, bond * L) + .006 * np.sin(row * 7.3 + seed); col = np.floor((X + off) / L).astype(int)
    rng = np.random.default_rng(seed); T = rng.uniform(0, 1, (64, 64, 6)).astype('f4'); own = T[row % 64, col % 64]
    x, y = (X + off) - (col + .5) * L, Y - (row + .5) * B; x += (own[..., 0] - .5) * .003; y += (own[..., 1] - .5) * .003 + x * (own[..., 2] - .5) * .02
    r = .007; dx, dy = np.abs(x) - (L / 2 - joint / 2 - r), np.abs(y) - (B / 2 - joint / 2 - r)
    return r - (np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) + np.minimum(np.maximum(dx, dy), 0)), own, x, y


def pictures(back):
    """Colour, relief and roughness of the strip (its lower part the floor). back: how wide the back wall is."""
    names = [os.path.join(GEN, f'firebox_{k}.png') for k in ('diff', 'nor', 'rough')]; keep = os.path.join(GEN, 'height.npy')
    if all(os.path.exists(n) for n in (*names, keep)): return (*names, np.load(keep))
    os.makedirs(GEN, exist_ok=True); W = 2 * CHEEK + back; Ht = WALL_H + FLOOR_D; w, h = int(W * PX), int(Ht * PX)
    X, Y = np.meshgrid((np.arange(w) + .5) / PX, Ht - (np.arange(h) + .5) / PX); X, Y = X.astype('f4'), Y.astype('f4'); wall = Y > FLOOR_D; Z = Y - FLOOR_D
    wx, wy = .0022 * noise(X, Y, .035, 1), .0022 * noise(X, Y, .035, 2)
    d1, o1, x1, y1 = bricks(X + wx, Z + wy + .02, .228, .0755, .0065, 5); d2, o2, x2, y2 = bricks(X + wx, Y + wy, .228, .114, .005, 8, .37)
    d = np.where(wall, d1, d2); own = np.where(wall[..., None], o1, o2); bx = np.where(wall, x1, x2); by = np.where(wall, y1, y2)
    # corners knocked off, faces spalled by the heat, fine cracks
    chip = np.maximum(0, noise(X, Y, .030, 3, 3) - .42) * .030; d = d - chip; body = smooth(-.0004, .0030, d); grit, fine, broad = noise(X, Y, .006, 4, 3), noise(X, Y, .0022, 6, 2), noise(X, Y, .11, 7, 4)
    spall = smooth(.46, .56, noise(X + own[..., 3] * 3, Y, .055, 9, 4)) * (own[..., 3] > .55)
    crack = np.exp(-(np.abs(noise(X + own[..., 4] * 5, Y * 1.3, .085, 12, 3)) / .012) ** 2) * (own[..., 4] > .62) * body
    H = body * (.0052 + .0022 * (own[..., 5] - .5)) - spall * .0028 * body - crack * .0016 + .00055 * grit + .00022 * fine + (1 - body) * .0009 * noise(X, Y, .009, 14, 3) + by * (own[..., 1] - .5) * .03 * body
    lin = lambda *c: np.array(c, 'f4')
    buff, red, dark = lin(.225, .150, .098), lin(.170, .090, .058), lin(.095, .057, .042); t = own[..., 2:3]; c = np.where(t < .5, buff + (red - buff) * (t * 2), red + (dark - red) * (t * 2 - 1) * .8)
    c = c * (1 + .16 * broad[..., None] + .13 * grit[..., None] + .06 * fine[..., None]); c = c + (lin(.26, .18, .12) - c) * (spall * .55)[..., None]; mortar = lin(.130, .110, .092) * (1 + .2 * grit[..., None]); c = mortar + (c - mortar) * body[..., None]; c *= (1 - .6 * crack)[..., None]
    # soot: thickest over the flames and up the throat, gone where they lick the back
    u = X - W / 2; ragged = .10 * noise(X, Y, .16, 21, 5) + .035 * noise(X, Y * .5, .03, 22, 4); reach = np.abs(u) / (.30 + .62 * np.clip(Z, 0, 1))
    soot = smooth(.10, .36, Z + ragged - .18 * np.clip(reach - .75, 0, 2)); soot = np.maximum(soot, .60 * smooth(.02, .16, Z + ragged) * smooth(1.35, .5, reach)); soot = np.maximum(soot, smooth(.52, .74, Z + ragged * .7))
    clean = smooth(1., .45, np.hypot(u / .23, (Z - .155) / .150) + ragged * 1.8); soot = soot * (1 - .88 * clean) * (.80 + .20 * own[..., 0]); soot = np.maximum(soot, .34 + .16 * broad)
    scorched = lin(.235, .190, .150); c = c + (scorched * (1 + .15 * grit[..., None]) - c) * (clean * .55 * body)[..., None]
    c *= np.exp(-3.9 * np.clip(soot, 0, 1) ** 1.2)[..., None]; c += lin(.0085, .0075, .0068) * soot[..., None] * (1 + .5 * grit[..., None])
    # the floor: old ash rubbed into the bricks, darker toward the cheeks
    ash = np.where(wall, smooth(.09, .0, Z + .4 * ragged) * .5, smooth(-.9, .5, noise(X, Y, .09, 31, 4) + .35)); c = c + (lin(.150, .138, .126) * (1 + .22 * grit[..., None]) - c) * (ash * np.where(wall, .6, .72))[..., None]; H += np.where(wall, 0, ash * .0016)
    rough = np.clip(.90 - .10 * soot * (grit > .2) + .03 * fine, .5, 1)
    gy, gx = np.gradient(H, 1 / PX); n = np.stack([-gx, gy, np.ones_like(H)], -1); n /= np.linalg.norm(n, axis=-1, keepdims=True)
    s = lambda a: Image.fromarray((np.clip(a, 0, 1) * 255 + .5).astype('u1')); srgb = np.where(c <= .0031308, c * 12.92, 1.055 * np.clip(c, 1e-6, 1) ** (1 / 2.4) - .055)
    s(srgb).save(names[0]); s(n * .5 + .5).save(names[1]); s(rough).save(names[2]); np.save(keep, H[::4, ::4]); return (*names, H[::4, ::4])


def build(FX, BREAST, HEARTH, OPEN_W, OPEN_H):
    y0, y1 = BREAST + .11, BREAST + .56; w0, w1 = OPEN_W / 2 + .012, OPEN_W / 2 - .13; z0 = HEARTH; back = 2 * w1; W = 2 * CHEEK + back; Ht = WALL_H + FLOOR_D
    diff, nor, rough, hm = pictures(back); m = pbr('firebox', color=diff, normal=nor, rough=rough); hh, hw = hm.shape; at = lambda u, v: float(hm[min(hh - 1, max(0, int((1 - v / Ht) * hh))), min(hw - 1, max(0, int(u / W * hw)))])
    bm = bmesh.new(); L = bm.loops.layers.uv.new('UVMap')
    def sheet(P, us, vs, base):
        """P(u, v) -> (point, normal); us, vs in metres along the picture."""
        g = [[None] * len(vs) for _ in us]
        for i, u in enumerate(us):
            for j, v in enumerate(vs): p, n = P(u, v); g[i][j] = bm.verts.new(p + n * (at(u, v + base) - .004))
        for i in range(len(us) - 1):
            for j in range(len(vs) - 1):
                f = bm.faces.new([g[i][j], g[i + 1][j], g[i + 1][j + 1], g[i][j + 1]])
                for l, (a, b) in zip(f.loops, ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))): l[L].uv = (us[a] / W, (vs[b] + base) / Ht)
    step = .0078; lean = lambda z: .10 * max(0., (z - .32) / (WALL_H - .32)) ** 1.25
    A, B, C, D = Vector((FX - w0, y0, z0)), Vector((FX - w1, y1, z0)), Vector((FX + w1, y1, z0)), Vector((FX + w0, y0, z0)); up = Vector((0, 0, 1))
    def walls(u, v):
        # the back leans forward from the smoke shelf's height on, the cheeks run into it
        if u <= CHEEK: q = u / CHEEK; p = A.lerp(B, q); n = up.cross(B - A).normalized()
        elif u <= CHEEK + back: q = 1; p = B.lerp(C, (u - CHEEK) / back); n = Vector((0, -1, 0))
        else: q = 1 - (u - CHEEK - back) / CHEEK; p = D.lerp(C, q); n = up.cross(D - C).normalized()
        if n.dot(Vector((FX, y0 + .1, 0)) - Vector((p.x, p.y, 0))) < 0: n = -n
        return p + up * v - Vector((0, lean(v) * q, 0)), n
    us = [W * i / round(W / step) for i in range(round(W / step) + 1)]; vs = [WALL_H * i / round(WALL_H / step) for i in range(round(WALL_H / step) + 1)]
    sheet(walls, us, vs, FLOOR_D)
    n = 60; fl = lambda u, v: (Vector((FX - w0 - .1 + (2 * w0 + .2) * u / W, BREAST - .02 + (y1 + .02 - BREAST + .02) * v / FLOOR_D, z0 - .001)), up); sheet(fl, [W * i / 110 for i in range(111)], [FLOOR_D * i / n for i in range(n + 1)], 0)
    # the dark above, and the lintel's hidden face, so that no light leaks round
    dark = lambda i, j: ((.02 + .96 * i) , (.985 - .02 * j))
    for q in ([(FX - w0, y0, z0 + WALL_H), (FX - w1, y1 - .10, z0 + WALL_H), (FX + w1, y1 - .10, z0 + WALL_H), (FX + w0, y0, z0 + WALL_H)], [(FX + w0, y0, z0 + OPEN_H), (FX - w0, y0, z0 + OPEN_H), (FX - w0, y0, z0 + WALL_H), (FX + w0, y0, z0 + WALL_H)]):
        f = bm.faces.new([bm.verts.new(p) for p in q])
        for l, e in zip(f.loops, ((0, 0), (0, 1), (1, 1), (1, 0))): l[L].uv = dark(*e)
    me = bpy.data.meshes.new('firebox'); bm.to_mesh(me); bm.free(); o = bpy.data.objects.new('firebox', me); bpy.context.scene.collection.objects.link(o); me.materials.append(m)
    mod = o.modifiers.new('d', 'DECIMATE'); mod.ratio = .34; dg = bpy.context.evaluated_depsgraph_get(); new = bpy.data.meshes.new_from_object(o.evaluated_get(dg)); o.modifiers.clear(); o.data = new
    for p in new.polygons: p.use_smooth = True
    new.set_sharp_from_angle(angle=math.radians(50)); return o


if __name__ == '__main__':
    reset(); o = build(0, 0, 0, .95, .70); print(len(o.data.polygons), 'faces')
    import hearthside
    for q in hearthside.log_fire(): q.data.transform(__import__('mathutils').Matrix.Translation((0, .255, 0)))
    for x, z, e in ((-.15, .14, 34), (0, .25, 44), (.16, .16, 34)):
        l = bpy.data.lights.new('f', 'POINT'); l.energy = e * .5; l.color = (1., .43, .125); l.shadow_soft_size = .07; k = bpy.data.objects.new('f', l); k.location = (x, .27, z); bpy.context.scene.collection.objects.link(k)
    preview(sys.argv[1], (.12, -1.25, .52), (0, .3, .33), 42, size=(720, 480), spp=24, exposure=float(sys.argv[2]) if len(sys.argv) > 2 else -.6, threads=2)
