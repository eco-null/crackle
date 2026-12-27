"""The inside of the fireplace: bricks laid one by one, blackened by years of fires and burnt clean again where the flames stand.

The walls are one strip, left cheek, back, right cheek, unrolled into one picture together with the floor, so that the soot lies where this
fire would have put it: pale scorched brick right behind the logs, black above it, the bricks' own colour only low down at the front. Every
course is a strip of mesh of its own, its corners set at the edges of its bricks, so that brick and joint are as crisp close by as they are far off."""
import math, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy, bmesh
from mathutils import Vector
from common import CACHE, pbr, reset
from relief import Sheet, matte, mix, noise, save, smooth

GEN = os.path.join(CACHE, 'gen', 'firebox')
CHEEK, WALL_H, FLOOR_D = .472, .906, .570                  # metres
PX = 1 / 1250.                                             # metres to a picture element
BRICK, COURSE, BED = .2285, .0755, .114                    # a brick with its joint: long, high; and deep, as it lies in the floor
JOINT, RAKED = .0085, .0065                                # the joints, and how far they are raked out


def layout(back):
    """Every brick as (u0, u1, v0, v1), course by course: the walls from below, then the floor from the front. v runs on from the floor to the walls."""
    out = []
    def course(walls, v0, v1, half):
        row = []
        for a, b, toward in walls:                          # toward: the end the full bricks start from
            n = b - a; first = BRICK * (.5 if half else 1.); cuts = [0.]; t = first
            while t < n - .055: cuts.append(t); t += BRICK
            cuts.append(n); cuts = [n - c for c in cuts[::-1]] if toward else cuts; row += [(a + p, a + q, v0, v1) for p, q in zip(cuts, cuts[1:])]
        return row
    W = 2 * CHEEK + back
    for k in range(round(FLOOR_D / BED)): out.append(course([(0, W, 0)], k * BED, (k + 1) * BED, k % 2))
    for k in range(round(WALL_H / COURSE)): out.append(course([(0, CHEEK, 1), (CHEEK, CHEEK + back, 0), (CHEEK + back, W, 0)], FLOOR_D + k * COURSE, FLOOR_D + (k + 1) * COURSE, k % 2))
    return out


def pictures(back, floor_at):
    """Colour, normals and roughness of the strip, its lower part the floor, and the heights at the corners of each course's mesh. back: how wide the
    back wall is; floor_at(u, v): where a spot of the floor lies, from the middle of the fire."""
    names = [os.path.join(GEN, f'bricks_{k}.png') for k in 'cnr']; keep = os.path.join(GEN, 'bricks.npz'); rows = layout(back); W = 2 * CHEEK + back
    if all(os.path.exists(n) for n in (*names, keep)): return names, rows, np.load(keep)
    S = Sheet(W, WALL_H + FLOOR_D, PX); u, v = S.u, S.v; wall = v > FLOOR_D; Z = v - FLOOR_D; P = np.stack([u, v, 0 * u], -1); n = lambda c, s, o=1, g=.5: noise(P, c, 1200 + s, o, g); rng = np.random.default_rng(5)
    d = np.full(u.shape, -.02, 'f4'); own = np.zeros((*u.shape, 7), 'f4'); bx = np.zeros_like(u); by = np.zeros_like(u); wx, wy = .0008 * n(.05, 1, 2), .0008 * n(.05, 2, 2)
    for row in rows:                                        # how far inside its brick each spot lies, and the brick's own numbers
        for u0, u1, v0, v1 in row:
            a = slice(int(v0 / PX), int(math.ceil(v1 / PX)) + 1), slice(max(0, int(u0 / PX)), int(math.ceil(u1 / PX)) + 1); o = rng.random(7); hx, hy = (u1 - u0 - JOINT) / 2, (v1 - v0 - JOINT) / 2; x, y = u[a] + wx[a] - (u0 + u1) / 2 - (o[5] - .5) * .002, v[a] + wy[a] - (v0 + v1) / 2 - (o[6] - .5) * .0015
            r = .0045; dx, dy = abs(x) - hx + r, abs(y) - hy + r; e = r - np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) - np.minimum(np.maximum(dx, dy), 0); inside = (u[a] >= u0) & (u[a] < u1) & (v[a] >= v0) & (v[a] < v1); d[a] = np.where(inside, e, d[a]); own[a] = np.where(inside[..., None], o, own[a]); bx[a] = np.where(inside, x, bx[a]); by[a] = np.where(inside, y, by[a])
    grain, fine, broad = n(.0045, 4, 3, .6), n(.0016, 6, 2), n(.13, 7, 4)
    # arrises knocked and burnt off, faces spalled by the heat, a crack through one in six
    chip = smooth(1.0, 2.1, n(.019, 3, 2)) * .0050 + smooth(.4, 1.8, n(.006, 8, 2)) * .0011; e = d - chip; body = smooth(-.0006, .0016, e); round_ = np.clip(.0042 - e, 0, .0042); H = -(.0042 - np.sqrt(np.maximum(.0042 ** 2 - round_ ** 2, 0))) * .8
    spall = smooth(.7, .95, n(.045, 9, 3) + 1.6 * (own[..., 3] - .62)) * smooth(.002, .012, d) * (own[..., 3] > .5); q = noise(np.stack([u * .8 + own[..., 4] * 7, v * 1.4, own[..., 4] * 9], -1), .075, 1212, 4); crack = np.exp(-(q / .020) ** 2) * (own[..., 4] > .80) * body
    H = H + .0030 * (own[..., 5] - .5) + bx * (own[..., 0] - .5) * .018 + by * (own[..., 1] - .5) * .035 - .0021 * spall - .0013 * crack + .00042 * n(.03, 5, 2) + .00026 * grain + .00012 * fine - .0008 * smooth(1.5, 2.2, n(.007, 10, 2)); joint = -RAKED + .0007 * n(.016, 14, 3) + .00030 * grain; H = np.where(wall, H, H * .55); joint = np.where(wall, joint, joint * .55); H = joint + (H - joint) * body
    c3 = lambda *c: np.array(c, 'f4'); buff, red, dark = c3(.330, .225, .140), c3(.255, .125, .073), c3(.150, .088, .062); t = own[..., 2]; C = mix(mix(buff, red, smooth(.25, .75, t)), dark, smooth(.80, .95, t)); C = C * (1 + .12 * broad + .10 * grain + .05 * fine + .10 * n(.028, 11, 3))[..., None]
    C = mix(C, C * c3(1.10, 1.06, 1.0) + .02, .8 * spall); C = C * (1 - .30 * smooth(1.5, 2.2, n(.007, 10, 2)))[..., None]; mortar = c3(.285, .245, .195) * (1 + .13 * grain + .08 * broad)[..., None]; C = mix(mortar, C, body); C = C * (1 - .6 * crack)[..., None]
    # soot: thickest over the flames and up the throat, gone where they lick the back; it sits deepest in the joints and comes off in flakes
    x = u - W / 2; far = np.maximum(abs(x) - back / 2, 0); rag = .055 * n((.10, .16, .1), 21, 5, .55) + .018 * n((.012, .05, .1), 22, 3); base = smooth(.10, .47, Z + rag + .10 * smooth(.05, .4, far) * smooth(.25, .5, Z)); top = smooth(.40, .66, Z + rag)
    clean = smooth(1.12, .35, np.hypot(x / .300, (Z - .150) / .205) + 1.9 * rag) * (far < .06); soot = np.maximum(base * .82, top); soot = np.maximum(soot, .30 + .14 * broad - .20 * smooth(.20, .05, Z)); soot = np.clip(soot * (1 - .86 * clean), 0, 1); low = np.clip((-H - .0005) / RAKED, 0, 1)
    flake = smooth(1.15, 1.75, n(.020, 23, 4) + .5 * n(.09, 24, 2) - 1.2 * smooth(.45, .75, Z)) * smooth(.12, .3, Z); soot = np.clip(soot * (1 - .50 * flake) + .22 * low * smooth(.05, .3, soot) * (1 - clean), 0, 1); soot = np.where(wall, soot, 0)
    scorched = c3(.345, .275, .205); C = mix(C, mix(scorched * (1 + .12 * grain)[..., None] * (.86 + .28 * own[..., 1:2]), c3(.33, .305, .27), 1 - body), .62 * clean * wall); velvet = np.clip(.0185 + .0030 * n((.045, .11, .1), 25, 4) + .0040 * smooth(.2, 1.8, n((.10, .22, .1), 26, 3)) + .0020 * grain - .006 * low, .006, .04); K = np.exp(-4.3 * soot ** 1.12); C = C * K[..., None] + c3(1.05, .97, .90) * (velvet * smooth(.1, .8, soot))[..., None]
    # ash: a breath of it low on the walls and in their joints; on the floor it lies round the embers, rubbed into the bricks
    from coals import bed
    fx, fy = floor_at(u, v); r = bed(fx, fy)[1]; dust = smooth(1.42, .94, r + .11 * n(.06, 31, 4) + .035 * n(.012, 32, 2)); worn = smooth(-.7, 1.2, n(.08, 33, 4) + .6 * low * 2 - .3); fl = np.clip(.10 + .40 * worn + .85 * dust + .5 * low * worn, 0, .95); lowash = smooth(.075, .0, Z + .5 * rag) * .55 + .35 * smooth(.22, .02, Z + rag) * low; ash = np.where(wall, lowash, fl)
    C = np.where(wall[..., None], C, C * mix(.74, .40, smooth(-.8, 1.1, n(.10, 34, 4)))[..., None]); pale = mix(c3(.30, .285, .262), c3(.47, .455, .43), smooth(-1.8, 1.8, n(.045, 35, 4) + .35 * fine)); C = mix(C, pale, ash * np.where(wall, .75, .92)); H = H + np.where(wall, 0, np.maximum(0, fl * .0012 - .0003 + low * .0022 * dust))
    crumbs = smooth(1.95, 2.25, n(.0055, 36, 2) + .9 * dust * (r > .9) - .2) * (~wall); C = mix(C, c3(.028, .025, .023), .9 * crumbs); H = H + .0007 * crumbs; seam = np.where(wall, smooth(.012, .0, Z), smooth(.012, .0, -Z)); C = C * (1 - .35 * seam)[..., None]
    R = np.clip(.88 + .06 * ash - .10 * smooth(.55, 1, soot) * smooth(-.3, 1.3, n(.03, 37, 3)) + .03 * fine, .5, 1); N = np.zeros((*u.shape, 3), 'f4'); out = {}
    for k, row in enumerate(rows):
        us, vs = lines(row); v0, v1 = row[0][2], row[0][3]; a = slice(int(round(v0 / PX)), int(round(v1 / PX))); hh, nn = S.corners(H, us, vs, .0006, a); N[a] = nn; out[f'h{k}'] = hh
    os.makedirs(GEN, exist_ok=True); save(names[0], C, True); save(names[1], N); save(names[2], R); np.savez_compressed(keep, **out); return names, rows, np.load(keep)


def lines(row):
    """Where the corners of a course's mesh lie: in the middle of the joints, at their foot, at the bricks' edges, and a few across their faces."""
    j = JOINT / 2; edge = np.array([j - .0012, j + .0018, j + .0062]); us = []
    for u0, u1, _, _ in row: n = max(1, round((u1 - u0 - .02) / .066)); us += [u0, *(u0 + edge), *np.linspace(u0 + .0107 + .012, u1 - .0107 - .012, n + 1), *(u1 - edge[::-1])]
    v0, v1 = row[0][2:]; m = [.5] if v1 - v0 < .1 else [.3, .7]; return np.array(us + [row[-1][1]]), np.array([v0, *(v0 + edge), *[v0 + (v1 - v0) * k for k in m], *(v1 - edge[::-1]), v1])


def build(FX, BREAST, HEARTH, OPEN_W, OPEN_H):
    y0, y1 = BREAST + .100, BREAST + .56; w0, w1 = OPEN_W / 2 + .012, OPEN_W / 2 - .13; z0 = HEARTH; back = 2 * w1; W = 2 * CHEEK + back; f0 = BREAST + .013; lean = lambda z: .10 * max(0., (z - .32) / (WALL_H - .32)) ** 1.25; floor = lambda u, v: (-w0 - .012 + (2 * w0 + .024) * u / W, f0 + v)
    names, rows, hh = pictures(back, lambda u, v: (floor(u, v)[0], floor(u, v)[1] - BREAST - .255)); m = pbr('firebox', color=names[0], normal=names[1], rough=names[2]); matte(m); T = WALL_H + FLOOR_D; bm = bmesh.new(); L = bm.loops.layers.uv.new('UVMap')
    A, B, C, D = Vector((FX - w0, y0, z0)), Vector((FX - w1, y1, z0)), Vector((FX + w1, y1, z0)), Vector((FX + w0, y0, z0)); up = Vector((0, 0, 1)); nl, nr = -up.cross(B - A).normalized(), -up.cross(D - C).normalized(); mid = lambda a, b: (a + b).normalized() / max(.3, (a + b).normalized().dot(a))
    def wall(u, z):
        # the back leans forward from the smoke shelf's height on, the cheeks run into it; at the corners both reliefs go the way between the two
        q = 1.
        if u < CHEEK - 1e-6: q = u / CHEEK; p = A.lerp(B, q); n = nl
        elif u > CHEEK + back + 1e-6: q = 1 - (u - CHEEK - back) / CHEEK; p = D.lerp(C, q); n = nr
        else: p = B.lerp(C, (u - CHEEK) / back); n = Vector((0, -1, 0)); n = mid(nl, n) if u < CHEEK + 1e-6 else mid(n, nr) if u > CHEEK + back - 1e-6 else n
        return p + up * z - Vector((0, lean(z) * q, 0)), n
    for k, row in enumerate(rows):
        us, vs = lines(row); h = hh[f'h{k}']; g = []
        for j, v in enumerate(vs):
            g.append([])
            for i, u in enumerate(us):
                if v < FLOOR_D - 1e-6 or row[0][3] < FLOOR_D + 1e-6: x, y = floor(u, v); p, n = Vector((FX + x, y, z0 - .0015)), up
                else: p, n = wall(u, v - FLOOR_D)
                g[-1].append(bm.verts.new(p + n * float(h[j, i])))
        for j in range(len(vs) - 1):
            for i in range(len(us) - 1):
                f = bm.faces.new([g[j][i], g[j][i + 1], g[j + 1][i + 1], g[j + 1][i]])
                for l, (a, b) in zip(f.loops, ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))): l[L].uv = (us[a] / W, vs[b] / T)
    # its front edge goes down behind the slab, so that the joint between them has a bottom
    foot = [(u, floor(u, 0)) for u in np.linspace(0, W, 12)]; e = [[bm.verts.new((FX + x, y - .0004 * d, z0 - .001 - .03 * d)) for u, (x, y) in foot] for d in (0, 1)]
    for i in range(11):
        f = bm.faces.new([e[1][i], e[1][i + 1], e[0][i + 1], e[0][i]])
        for l, (u, v) in zip(f.loops, ((foot[i][0], .002), (foot[i + 1][0], .002), (foot[i + 1][0], .012), (foot[i][0], .012))): l[L].uv = (u / W, v / T)
    # neighbouring courses do not share their corners: behind the hairlines between them stands a second skin, or the sky would sparkle through
    cu = (0, CHEEK, CHEEK + back, W); skin = [[bm.verts.new((lambda q: q[0] - q[1] * .012)(wall(u, WALL_H * j / 12))) for u in cu] for j in range(13)]
    for j in range(12):
        for i in range(3):
            f = bm.faces.new([skin[j][i], skin[j][i + 1], skin[j + 1][i + 1], skin[j + 1][i]])
            for l, (a, b) in zip(f.loops, ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))): l[L].uv = (cu[a] / W, (FLOOR_D + WALL_H * b / 12) / T)
    f = bm.faces.new([bm.verts.new((FX + floor(u, v)[0], floor(u, v)[1], z0 - .014)) for u, v in ((0, .004), (W, .004), (W, FLOOR_D), (0, FLOOR_D))])
    for l, e in zip(f.loops, ((0, .01), (1, .01), (1, FLOOR_D / T), (0, FLOOR_D / T))): l[L].uv = e
    # the dark above, which runs on through the walls, and the lintel's hidden face, both ways, so that no light leaks round
    top = z0 + WALL_H - .002; dark = ((.40, .955), (.40, .985), (.60, .985), (.60, .955)); by = BREAST + .108
    for q in ([(FX - w0 - .04, y0 - .02, top), (FX - w1 - .04, y1 - .06, top), (FX + w1 + .04, y1 - .06, top), (FX + w0 + .04, y0 - .02, top)], [(FX + w0 + .02, by, z0 + OPEN_H - .002), (FX - w0 - .02, by, z0 + OPEN_H - .002), (FX - w0 - .02, by, top + .01), (FX + w0 + .02, by, top + .01)], [(FX - w0 - .02, by - .002, z0 + OPEN_H - .002), (FX + w0 + .02, by - .002, z0 + OPEN_H - .002), (FX + w0 + .02, by - .002, top + .01), (FX - w0 - .02, by - .002, top + .01)]):
        f = bm.faces.new([bm.verts.new(p) for p in q])
        for l, e in zip(f.loops, dark): l[L].uv = e
    me = bpy.data.meshes.new('firebox'); bm.normal_update(); bm.to_mesh(me); bm.free(); o = bpy.data.objects.new('firebox', me); bpy.context.scene.collection.objects.link(o); me.materials.append(m)
    for p in me.polygons: p.use_smooth = True
    me.set_sharp_from_angle(angle=math.radians(48)); return o


if __name__ == '__main__':
    reset(); o = build(0, 0, 0, .95, .70); print(len(o.data.polygons) * 2, 'triangles')
