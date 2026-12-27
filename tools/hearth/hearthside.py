"""Everything of wood, iron and wool around the fire: the burning logs on their grate, the wood store, a basket, the companion set,
throws, cushions, curtains and a sheepskin.

Pictures are computed here with numpy (deterministic) into CACHE/gen/hearthside. Whatever has to fall, hang or settle (cloth, stacked wood)
is solved once by Blender in a process of its own (`python hearthside.py --solve name '{...}' out.npz`), kept beside the pictures,
and only read afterwards: the caller's scene is never simulated in. Delete that folder to make everything anew."""
import json, math, os, subprocess, sys
import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
import bpy
from mathutils import Vector, Matrix, Quaternion
from mathutils.bvhtree import BVHTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (CACHE, abo_model, bounds, join, pbr, ph_model, place, preview, reset, tex, tris)

GEN = os.path.join(CACHE, 'gen', 'hearthside')
TAU = 2 * math.pi


# ---------------------------------------------------------------- pictures: arrays are [v, u] with v upward, colours linear
def srgb(x): x = np.clip(x, 0, 1); return np.where(x <= .0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - .055)
def linear(x): return np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)
def smooth(a, b, x): t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)
def mix(a, b, t):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if np.ndim(t) == 2 and (a.ndim in (1, 3) or b.ndim in (1, 3)): t = t[..., None]
    return a + (b - a) * t


def save(name, a, colour=False):
    """Writes a picture (0..1, grey, RGB or RGBA; RGB linear if colour) and returns its path."""
    os.makedirs(GEN, exist_ok=True); p = os.path.join(GEN, name)
    if colour: a = np.concatenate([srgb(a[..., :3]), a[..., 3:]], -1)
    im = Image.fromarray((np.clip(a, 0, 1)[::-1] * 255 + .5).astype(np.uint8)); tmp = f'{p}.{os.getpid()}.part'
    im.save(tmp, 'PNG', compress_level=4); os.replace(tmp, p)
    return p


def made(names, fn):
    """Paths of pictures in GEN, calling fn() to make them if one is missing."""
    P = [os.path.join(GEN, n) for n in names]
    if not all(map(os.path.exists, P)): fn()
    return P


def picture(path, size=None, colour=True):
    im = Image.open(path)
    if colour: im = im.convert('RGB')
    elif im.mode != 'L': im = im.convert('L')
    if size: im = im.resize(size, Image.LANCZOS)
    a = np.asarray(im, np.float64)[::-1] / 255
    return linear(a) if colour else a


def noise(h, w, sy, sx, seed, octaves=1, gain=.5):
    """Smooth random relief of about unit deviation; features sy by sx pixels across. Tiles in both directions."""
    rng = np.random.default_rng(seed); out = np.zeros((h, w)); amp = 1.; tot = 0
    fy, fx = np.fft.fftfreq(h)[:, None], np.fft.rfftfreq(w)[None]
    for _ in range(octaves):
        if sy < .5 and sx < .5: break
        n = np.fft.irfft2(np.fft.rfft2(rng.standard_normal((h, w))) * np.exp(-2 * math.pi ** 2 * ((fy * sy / 2.5) ** 2 + (fx * sx / 2.5) ** 2)), (h, w))
        out += amp * n / (n.std() + 1e-9); tot += amp * amp; amp *= gain; sy /= 2; sx /= 2
    return out / math.sqrt(tot)


def normal_map(H, px, wrap=(True, True)):
    """OpenGL normal map of the relief H (metres) at px metres to a pixel (or (v, u) sizes)."""
    py, pxx = px if isinstance(px, tuple) else (px, px)
    dy = (np.roll(H, -1, 0) - np.roll(H, 1, 0)) / (2 * py); dx = (np.roll(H, -1, 1) - np.roll(H, 1, 1)) / (2 * pxx)
    if not wrap[0]: dy[0] = dy[1]; dy[-1] = dy[-2]
    if not wrap[1]: dx[:, 0] = dx[:, 1]; dx[:, -1] = dx[:, -2]
    n = np.stack([-dx, -dy, np.ones_like(H)], -1); n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return n * .5 + .5


def sample(a, y, x, wrap=True):
    """Bilinear look-up of a at pixel coordinates."""
    if a.ndim == 3: return np.stack([sample(a[..., i], y, x, wrap) for i in range(a.shape[2])], -1)
    return ndi.map_coordinates(a, [y, x], order=1, mode='grid-wrap' if wrap else 'nearest')


# ---------------------------------------------------------------- meshes
def mesh(name, V, F, UV=None, mat=None, sharp=None, smooth_=True, mats=None):
    """An object from vertices, faces (index lists, any size) and one UV per face corner. sharp: angle in degrees above which edges stay hard."""
    me = bpy.data.meshes.new(name)
    F = [tuple(int(i) for i in f) for f in F]
    me.from_pydata([tuple(map(float, v)) for v in V], [], F)
    if UV is not None:
        uv = me.uv_layers.new(name='UVMap'); uv.data.foreach_set('uv', np.asarray(UV, np.float32).ravel())
    me.polygons.foreach_set('use_smooth', [smooth_] * len(F))
    if mat is not None:
        for m in (mat if isinstance(mat, (list, tuple)) else [mat]): me.materials.append(m)
    if mats is not None: me.polygons.foreach_set('material_index', np.asarray(mats, np.int32))
    me.update()
    if sharp is not None: me.set_sharp_from_angle(angle=math.radians(sharp))
    o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o)
    return o


class Parts:
    """Collects pieces of one mesh: vertices, faces, UVs."""
    def __init__(s): s.V, s.F, s.U, s.M, s.n = [], [], [], [], 0
    def add(s, V, F, U, m=0):
        V = np.asarray(V, float).reshape(-1, 3)
        s.V.append(V); s.F += [tuple(int(i) + s.n for i in f) for f in F]; s.U.append(np.asarray(U, float).reshape(-1, 2)); s.M += [m] * len(F); s.n += len(V)
        return s
    def object(s, name, mat, sharp=None):
        return mesh(name, np.concatenate(s.V), s.F, np.concatenate(s.U), mat, sharp, mats=s.M if any(s.M) else None)


def grid_faces(nv, nu, wrap=False, base=0):
    """Quads of a grid of nv rows of nu points, row by row; wrap joins the last column to the first."""
    F = []; w = nu if wrap else nu - 1
    for j in range(nv - 1):
        for i in range(w):
            k = (i + 1) % nu; F.append((base + j * nu + i, base + j * nu + k, base + (j + 1) * nu + k, base + (j + 1) * nu + i))
    return F


def unit(v): v = np.asarray(v, float); return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-12)


def curve(pts, n):
    """n points evenly along a Catmull-Rom curve through pts."""
    P = np.asarray(pts, float); P = np.vstack([2 * P[0] - P[1], P, 2 * P[-1] - P[-2]]); out = []
    for i in range(1, len(P) - 2):
        t = np.linspace(0, 1, 24, endpoint=False)[:, None]; a, b, c, d = P[i - 1:i + 3]
        out.append(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 + (3 * b - a - 3 * c + d) * t ** 3))
    out = np.vstack(out + [P[-2][None]]); s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(out, axis=0), axis=1))]
    q = np.linspace(0, s[-1], n)
    return np.stack([np.interp(q, s, out[:, i]) for i in range(3)], -1)


SQUARE = np.array([(-.62, -1), (.62, -1), (1, -.62), (1, .62), (.62, 1), (-.62, 1), (-1, .62), (-1, -.62)])
def ring(k): a = np.arange(k) * TAU / k; return np.stack([np.cos(a), np.sin(a)], -1)


def sweep(path, sec, r, twist=0., rough=0., seed=0, tile=.12, up=(0, 0, 1), cap=True, uv0=None):
    """Draws the outline sec (counter-clockwise, unit size) along path. r: radius, one per point or (x, y) pairs; twist: turn in radians per point;
    rough: how uneven the smith left it (part of r). UVs in metres / tile. Returns V, F, UV. The ends are closed and rounded off."""
    P = np.asarray(path, float); n = len(P); k = len(sec); r = np.broadcast_to(np.asarray(r, float).reshape(-1, 1) if np.ndim(r) < 2 else r, (n, 2)) if np.ndim(r) else np.full((n, 2), r)
    tw = np.broadcast_to(twist, n); T = unit(np.gradient(P, axis=0)); rng = np.random.default_rng(seed)
    x = np.cross(up, T[0]); x = x if np.linalg.norm(x) > .05 else np.cross((1, 0, .01), T[0]); x = unit(x); X = []
    for t in T: x = unit(x - t * (x @ t)); X.append(x)
    X = np.array(X); Y = np.cross(T, X); s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    V = []
    for i in range(n):
        c, d = math.cos(tw[i]), math.sin(tw[i]); q = sec * r[i]; q = q @ np.array([(c, d), (-d, c)])
        q = q * (1 + rough * rng.standard_normal((k, 1)) * .5 + rough * rng.standard_normal() * .6)
        V.append(P[i] + q[:, :1] * X[i] + q[:, 1:] * Y[i])
    V = np.vstack(V); F = grid_faces(n, k, True); ed = np.linalg.norm(np.roll(sec, -1, 0) - sec, axis=1) * r.mean(); a = np.r_[0, np.cumsum(ed)]
    o = rng.random(2) if uv0 is None else uv0; U = []
    for j in range(n - 1):
        for i in range(k): U += [(a[i], s[j]), (a[i + 1], s[j]), (a[i + 1], s[j + 1]), (a[i], s[j + 1])]
    U = np.array(U) / tile + o
    if cap:
        V = np.vstack([V, P[0] - T[0] * r[0].mean() * .35, P[-1] + T[-1] * r[-1].mean() * .35]); m = n * k
        for i in range(k):
            F.append((i, m, (i + 1) % k)); F.append(((n - 1) * k + i, (n - 1) * k + (i + 1) % k, m + 1))
            p0, p1 = sec[i] * r.mean(), sec[(i + 1) % k] * r.mean()
            U = np.vstack([U, [p0 / tile + o, o, p1 / tile + o], [p0 / tile + o, p1 / tile + o, o]])
    return V, F, U


def lathe(prof, k=16, at=(0, 0, 0), axis=(0, 0, 1), tile=.12, seed=0, rough=0.):
    """Turned part: prof = [(radius, height), ...] from bottom to top, round axis."""
    prof = np.asarray(prof, float); n = len(prof); a = np.arange(k) * TAU / k; rng = np.random.default_rng(seed)
    q = Vector((0, 0, 1)).rotation_difference(Vector(axis)); M = np.array(q.to_matrix()); V = []; o = rng.random(2)
    for r, z in prof:
        rr = r * (1 + rough * rng.standard_normal(k)); V.append(np.stack([rr * np.cos(a), rr * np.sin(a), np.full(k, z)], -1))
    V = np.vstack(V); F = grid_faces(n, k, True); s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(prof, axis=0), axis=1))]; rm = max(prof[:, 0].mean(), 1e-4); U = []
    for j in range(n - 1):
        for i in range(k): U += [(i * TAU / k * rm, s[j]), ((i + 1) * TAU / k * rm, s[j]), ((i + 1) * TAU / k * rm, s[j + 1]), (i * TAU / k * rm, s[j + 1])]
    # closed ends collapse to a point: drop their empty triangles
    keepF, keepU = [], []; U = np.array(U).reshape(-1, 4, 2)
    for f, u, j in zip(F, U, np.repeat(np.arange(n - 1), k)):
        if prof[j, 0] < 1e-6: f = (j * k, f[2], f[3]); u = u[[0, 2, 3]]
        elif prof[j + 1, 0] < 1e-6: f = (f[0], f[1], (j + 1) * k); u = u[[0, 1, 2]]
        keepF.append(f); keepU.append(u)
    used = sorted({i for f in keepF for i in f}); re = {v: i for i, v in enumerate(used)}
    return V[used] @ M.T + np.asarray(at, float), [tuple(re[i] for i in f) for f in keepF], np.concatenate(keepU) / tile + o


def tube_dome(r, z0, z1, n=4):
    """Profile points of a ball cap between two heights."""
    return [(r * math.cos(t), z0 + (z1 - z0) * math.sin(t)) for t in np.linspace(0, math.pi / 2, n)]


# ---------------------------------------------------------------- iron and brass
def iron():
    """Blackened wrought iron: shallow hammer marks, mill scale, a trace of rust in the hollows. One tile is .12 m."""
    def draw():
        n = 1024; px = .12 / n; rng = np.random.default_rng(11); y, x = np.mgrid[0:n, 0:n] * 1.; H = np.zeros((n, n))
        for _ in range(420):                                              # each blow leaves a flat, slightly dished facet
            cy, cx, r = rng.random() * n, rng.random() * n, rng.uniform(38, 74); dy = (y - cy + n / 2) % n - n / 2; dx = (x - cx + n / 2) % n - n / 2
            d = np.sqrt(dy ** 2 * rng.uniform(.8, 1.3) + dx ** 2) / r; t = smooth(1.05, .8, d); a, b = rng.normal(0, .05, 2)
            H = H * (1 - t) + t * ((d ** 2 - 1) * .32 + (a * dy + b * dx) / r * 2.2 + rng.normal(0, .12))
        H = H * 3.2e-4; scale = noise(n, n, 26, 26, 12, 4); pit = np.clip(noise(n, n, 5, 5, 13, 2) - 1.2, 0, 2); fine = noise(n, n, 2.2, 2.2, 14)
        H2 = H + 1.6e-5 * smooth(-.2, .6, scale) - 5e-5 * pit + 5e-6 * fine
        hol = smooth(.2, -1.2, (H - ndi.gaussian_filter(H, 40, mode='wrap')) / 1.2e-4); rust = smooth(.5, 2.2, noise(n, n, 60, 60, 15, 4) + hol * 1.1)
        C = mix((.034, .031, .029), (.058, .052, .047), smooth(-1, 1.6, scale)); C = mix(C, (.085, .040, .020), rust * .5); C = C * (1 + .07 * fine[..., None])
        save('iron_c.png', C, True); save('iron_n.png', normal_map(H2, px))
        save('iron_r.png', np.clip(.50 + .09 * noise(n, n, 40, 40, 16, 3) - .07 * smooth(-1, 1.6, scale) + .22 * rust + .1 * pit, .3, .95))
    c, nn, r = made(['iron_c.png', 'iron_n.png', 'iron_r.png'], draw)
    return pbr('wrought_iron', color=c, normal=nn, rough=r, metal=.55)


def brass():
    """Aged, handled brass: brighter where hands polish it, brown in the hollows. One tile is .12 m."""
    def draw():
        n = 512; a = noise(n, n, 60, 60, 21, 4); s = noise(n, n, 1.5, 60, 22, 2); f = noise(n, n, 14, 14, 23, 3)
        C = mix((.36, .215, .075), (.60, .40, .155), smooth(-1.3, 1.2, a + .3 * f)); C = mix(C, (.13, .075, .035), smooth(1.1, 2.4, f - .3 * a) * .8)
        save('brass_c.png', C * (1 + .03 * s[..., None]), True); save('brass_r.png', np.clip(.27 + .06 * f - .05 * a + .02 * s + .3 * smooth(1.1, 2.4, f), .16, .7))
        save('brass_n.png', normal_map(3e-6 * s + 1.2e-5 * a, .12 / n))
    c, nn, r = made(['brass_c.png', 'brass_n.png', 'brass_r.png'], draw)
    return pbr('aged_brass', color=c, normal=nn, rough=r, metal=1.)


# ---------------------------------------------------------------- the shape of a piece of firewood
class Section:
    """Outline of a log as it comes off the block: a round, or a wedge of the trunk (half, quarter, sixth, slab). Counter-clockwise, metres, the
    origin at its middle. tag: 0 bark, 1 and up split faces; pith: middle of the year rings; R(angle): the trunk's own outline."""
    N = 720
    def __init__(s, kind, R, seed):
        rng = np.random.default_rng(seed); s.kind, s.r0 = kind, R
        amp = rng.normal(0, 1, 5) * np.array([.035, .022, .014, .008, .006]); ph = rng.random(5) * TAU
        s.R = lambda a: R * (1 + sum(m * np.cos((i + 2) * a + p) for i, (m, p) in enumerate(zip(amp, ph))))
        if kind == 'round':
            a = np.arange(2000) * TAU / 2000; P = np.stack([np.cos(a), np.sin(a)], -1) * s.R(a)[:, None]; t = np.zeros(2000, int); corners = []
        else:
            w = dict(half=180, quarter=rng.uniform(82, 102), sixth=rng.uniform(54, 68), slab=rng.uniform(62, 80))[kind] * math.pi / 180
            rin = R * (rng.uniform(.34, .46) if kind == 'slab' else rng.uniform(-.02, .06)); a = np.linspace(-w / 2, w / 2, 700); u = lambda x: np.array([math.cos(x), math.sin(x)])
            arc = np.stack([np.cos(a), np.sin(a)], -1) * s.R(a)[:, None]
            i0 = u(-w / 2) * rin if kind == 'slab' else u(0) * rin; i1 = u(w / 2) * rin if kind == 'slab' else i0
            def face(p, q, k):
                t = np.linspace(0, 1, 500, endpoint=False)[:, None]; d = q - p; n = np.array([d[1], -d[0]])       # a split runs a little hollow or proud
                return p + d * t + n * (rng.normal(0, .028) * np.sin(math.pi * t) + rng.normal(0, .016) * np.sin(TAU * t))
            f1, f2 = face(i0, arc[0], 1), face(arc[-1], i1, 2); L = [f1, arc, f2]; T = [np.full(500, 1), np.zeros(700, int), np.full(500, 2)]
            if kind == 'slab': L.append(face(i1, i0, 3)); T.append(np.full(500, 3))
            P, t = np.vstack(L), np.concatenate(T)
        Q = np.vstack([P, P[:1]]); d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]; q = np.arange(s.N) * d[-1] / s.N
        X = np.stack([np.interp(q, d, Q[:, i]) for i in (0, 1)], -1); s.tag = t[np.clip(np.searchsorted(d, q, 'right') - 1, 0, len(t) - 1)]; s.P = d[-1]
        X = ndi.gaussian_filter1d(X, .0022 / (s.P / s.N), axis=0, mode='wrap')                    # edges are never knife sharp
        s.corner = [i for i in range(s.N) if s.tag[i] != s.tag[i - 1]] if kind != 'round' else []
        if kind in ('quarter', 'sixth', 'half'): s.corner = sorted({*s.corner, 0})
        c = X.mean(0); s.pts = X - c; s.pith = -c; g = np.roll(s.pts, -1, 0) - np.roll(s.pts, 1, 0); s.nor = unit(np.stack([g[:, 1], -g[:, 0]], -1))

    def pick(s, n):
        """Indices of n points of the outline: every corner twice (its two shoulders), the rest spread evenly."""
        e = max(2, round(.0035 / (s.P / s.N))); fix = sorted({(c + d) % s.N for c in s.corner for d in (-e, e)})
        if not fix: return np.round(np.arange(n) * s.N / n).astype(int) % s.N
        gaps = [((fix[(i + 1) % len(fix)] - f) % s.N, f) for i, f in enumerate(fix)]; parts = [0] * len(gaps)
        for _ in range(n - len(fix)): i = max(range(len(gaps)), key=lambda i: gaps[i][0] / (parts[i] + 1)); parts[i] += 1
        out = [f for f in fix]
        for (g, f), k in zip(gaps, parts): out += [round(f + g * (j + 1) / (k + 1)) % s.N for j in range(k)]
        return np.array(sorted(set(out)))


class Log:
    """A log along x round its middle: a section, a length, and what makes no two alike (bend, twist, swelling). at(j, x) gives points and normals."""
    def __init__(s, kind, R, L, seed, bend=.012, twist=.10, taper=.06):
        rng = np.random.default_rng(seed + 1000); s.sec, s.L, s.seed = Section(kind, R, seed), L, seed
        s.b = rng.normal(0, bend, 2); s.tw = rng.normal(0, twist); s.tp = rng.normal(0, taper); s.k = rng.normal(0, .02, 4); s.ph = rng.random(4) * TAU
    def at(s, j, x, d=0.):
        """j: outline indices (rows), x: places along the log (columns), d: displacement outward. Returns (rows, columns, 3) points and normals."""
        t = np.asarray(x) / s.L; sc = 1 + s.tp * t + sum(k * np.cos(TAU * (i + 1) * t * .8 + p) for i, (k, p) in enumerate(zip(s.k, s.ph)))
        a = s.tw * t; ca, sa = np.cos(a), np.sin(a); p, n = s.sec.pts[j], s.sec.nor[j]; y, z = p[:, :1] * sc, p[:, 1:] * sc
        y = y + n[:, :1] * d; z = z + n[:, 1:] * d; by, bz = s.b[0] * (1 - 4 * t * t), s.b[1] * (1 - 4 * t * t)
        P = np.stack([np.broadcast_to(x, y.shape), y * ca - z * sa + by, y * sa + z * ca + bz], -1)
        N = np.stack([np.zeros_like(y), n[:, :1] * ca - n[:, 1:] * sa, n[:, :1] * sa + n[:, 1:] * ca], -1)
        return P, N


# ---------------------------------------------------------------- the fire
#            kind      R     length seed      lying: place of its middle and turn (quaternion), found by dropping them one by one on the grate
FIRE_LOGS = [('round', .050, .500, 3), ('quarter', .098, .470, 7), ('sixth', .095, .400, 12), ('quarter', .086, .430, 21), ('round', .031, .450, 34), ('slab', .082, .340, 45)]
FIRE_POSE = [((-0.044, 0.1083, 0.1408), (0.9188, -0.3944, -0.0004, 0.0156)),
             ((0.0082, -0.0874, 0.1345), (0.5706, -0.8212, -0.0026, 0.0021)),
             ((-0.0731, -0.008, 0.1504), (0.7785, 0.6276, 0.0002, -0.012)),
             ((-0.1147, -0.0073, 0.2393), (0.4044, 0.8263, 0.344, 0.1878)),
             ((0.0483, -0.072, 0.259), (0.8976, 0.3348, 0.1004, -0.2686)),
             ((0.1273, 0.0201, 0.209), (0.5036, -0.798, 0.1817, 0.2766))]
def fire_shapes(): return [Log(k, R, L, sd, bend=.010, twist=.12) for k, R, L, sd in FIRE_LOGS]
A = 2048; ROW, LINE, STRIP, CAP = 340, 332, 1504, 252          # the logs' picture: six rows, each a log's skin and its two ends


def alligator(U, S, P, seed, size=(.021, .0135), px=None):
    """The way charred wood cracks: long splits along the grain, short ones across, blocks between them. U, S: metres along and round (round repeats
    after P). Returns the distance to the nearest crack in metres, each block's random number and its own (-1..1) coordinates."""
    h, w = U.shape; rng = np.random.default_rng(seed); pv, pu = (px, px) if px else (P / h, abs(U[0, 1] - U[0, 0]))
    Sw = S + .0032 * noise(h, w, .014 / pv, .07 / pu, seed + 1, 2) + .0011 * noise(h, w, .004 / pv, .008 / pu, seed + 2, 2)
    Uw = U + .0030 * noise(h, w, .010 / pv, .022 / pu, seed + 3, 3)
    nr = max(5, round(P / size[1])); wd = rng.uniform(.55, 1.5, nr); b = np.r_[0, np.cumsum(wd)] / wd.sum() * P; q = np.mod(Sw, P); i = np.clip(np.searchsorted(b, q.ravel(), 'right').reshape(h, w) - 1, 0, nr - 1)
    ds = np.minimum(q - b[i], b[i + 1] - q); vs = (q - (b[i] + b[i + 1]) / 2) / ((b[i + 1] - b[i]) / 2)
    ln = rng.uniform(.6, 1.6, nr) * size[0]; off = rng.random(nr) * 50 + 10; m = 400; J = rng.uniform(-.36, .36, (nr, m)); sl = rng.normal(0, .28, (nr, m))
    c = Uw / ln[i] + off[i]; j = np.floor(c).astype(int); du = np.full((h, w), 9.); cell = j.copy(); lo = np.full((h, w), -9.)
    half = (b[i + 1] - b[i]) / 2
    for k in (-1, 0, 1, 2):                                             # cracks across: unevenly spaced, none of them square
        jj = (j + k) % m; e = (c - (j + k + J[i, jj])) * ln[i] + sl[i, jj] * vs * half; du = np.minimum(du, abs(e)); cell = np.where(e >= 0, j + k, cell)
    soft = 1.2 - .9 * smooth(-.4, 1.4, noise(h, w, .03 / pv, .05 / pu, seed + 4, 2)); du = du / np.clip(soft, .25, 1.2)
    d = -np.log(np.exp(-np.minimum(ds, .02) / .0011) + np.exp(-np.minimum(du, .02) / .0011)) * .0011
    return np.clip(d, 0, None), rng.random((nr, m))[i, cell % m], ds, du


def log_picture(lg, pose, others, seed, bark=0., raw=0.):
    """Relief, colour, roughness and glow of one burning log's skin; every point knows where it lies in the pile. bark: how much bark is left;
    raw: how far the ends are still wood."""
    sec = lg.sec; h, w = LINE, STRIP; P, L = sec.P, lg.L; pv, pu = P / h, L / w
    j = np.round((np.arange(h) + .5) * sec.N / h).astype(int) % sec.N; x = ((np.arange(w) + .5) / w - .5) * L; X, Nn = lg.at(j, x)
    R = np.array(Quaternion(pose[1]).to_matrix()); X = X @ R.T + np.array(pose[0]); Nn = Nn @ R.T; up, z = Nn[..., 2], X[..., 2]
    S, U = np.meshgrid((np.arange(h) + .5) * pv, x, indexing='ij'); nz = lambda a, b, k, o=1: noise(h, w, a / pv, b / pu, seed * 50 + k, o)
    t = cKDTree(others); gap = np.minimum(t.query(X[::3, ::3], workers=2)[0], .2); gap = ndi.zoom(gap, (h / gap.shape[0], w / gap.shape[1]), order=1)[:h, :w]
    end = np.minimum(U + L / 2, L / 2 - U)                                                        # metres to the nearer end
    hot = .95 * np.exp(-np.clip(z - .105, 0, 1) / .045) * smooth(-.30, .75, -up) + .85 * np.exp(-gap / .013) * smooth(-1., .5, -up + .45)
    hot = hot * smooth(.0, .09, end + .02 * nz(.05, .05, 1)) + .20 * nz(.035, .06, 2, 3) - .05
    burn = np.clip(smooth(.02, .14 * raw + .03, end + .03 * nz(.04, .05, 3, 3)) * (1 - .25 * smooth(.2, 1, up)) + .5 * smooth(.1, .5, hot), 0, 1) if raw else np.ones((h, w))
    wood = sec.tag[j][:, None] > 0
    # relief
    d, blk, ds, du = alligator(U, S, P, seed); wide = .0005 + .0011 * smooth(-1.2, 1.6, nz(.03, .05, 4, 2)) + .0008 * smooth(.2, .9, hot); crack = 1 - smooth(wide * .35, wide * 1.7, d)
    d2, blk2, _, _ = alligator(U, S, P, seed + 7, (.0085, .0058)); crack2 = (1 - smooth(.0002, .0009, d2)) * smooth(-.2, .8, nz(.02, .03, 5, 2))
    grain = nz(.0011, .020, 6, 2); lump = nz(.012, .012, 7, 3)
    char = .0026 * np.sqrt(np.clip(d / .0055, 0, 1)) + .0022 * (blk - .5) - .0032 * crack - .0008 * crack2 + .00016 * grain + .0003 * lump - .0028 * (blk > .95)
    fib = nz(.0016, .07, 8, 3); split = -.0016 * smooth(1.3, 2.2, nz(.004, .10, 9, 2)); woodH = .00055 * fib + split
    bk = picture(tex('pine_bark', 'diff', '2k')); bh = picture(tex('pine_bark', 'disp', '2k'), colour=False); rng = np.random.default_rng(seed)
    o = rng.random(2) * 2048; by, bx = S / .5 * 2048 + o[0], U / .5 * 2048 + o[1]; bkc, bkh = sample(bk, bx, by), sample(bh, bx, by); bkh = (bkh - bkh.mean()) / (bkh.std() + 1e-6)
    hasb = smooth(-.05, .05, bark - .5 + .42 * nz(.035, .06, 10, 4) - .45 * np.clip(hot, 0, 1)) * (~wood) if bark else np.zeros((h, w))
    barkH = .0032 + .0011 * bkh; big = .0026 * nz(.06, .11, 11, 2)
    H = mix(woodH, char, burn); H = mix(H, mix(barkH, .0024 + .0012 * bkh + .35 * char, burn), hasb) + big
    # colour
    sheen = smooth(.0015, .006, d) * smooth(-.5, 1.2, nz(.02, .03, 12, 2)); C = mix((.016, .0145, .0135), (.045, .042, .040), sheen) * (1 + .20 * grain[..., None]); C = C * (1 - .75 * crack)[..., None]
    wd = mix((.19, .112, .060), (.095, .052, .028), smooth(-1, 1.4, .8 * fib + .6 * nz(.02, .09, 13, 2))) * (1 - .55 * smooth(.6, 0, split / -.0016 + .999))[..., None]
    toast = smooth(.0, .75, burn); C = mix(wd * (1 - .8 * toast)[..., None], C, smooth(.45, .95, burn))
    bc = bkc / bkc.mean() * np.array([.075, .050, .036]) * (.55 + .45 * smooth(-1, 1, bkh))[..., None]; C = mix(C, mix(bc, (.020, .0175, .016), .25 + .65 * burn), hasb)
    # ash: dust on what looks up, whitest along the edges of the blocks where the char has burnt through
    edge = np.exp(-(np.clip(d - wide, 0, 1) / .0021)) * (1 - crack); fall = smooth(-.15, .95, up + .28 * nz(.03, .04, 14, 3))
    ash = np.clip(fall * (.42 + .95 * edge) * smooth(-.8, .9, nz(.022, .03, 15, 4)) * (.35 + .65 * burn) + .75 * edge * smooth(.25, .7, hot) * smooth(-.3, .8, nz(.012, .012, 16, 2)), 0, 1)
    ash *= .85 + .15 * nz(.0012, .0012, 17); ac = mix((.30, .285, .27), (.60, .585, .56), smooth(-1, 1, nz(.01, .015, 18, 3))); C = mix(C, ac, np.clip(ash, 0, .93)); H = H + .0005 * ash
    # glow
    seam = np.exp(-(d / (wide * 1.25 + .0004)) ** 2); hot = np.clip(hot, 0, 1.15); skin = smooth(.52, 1.05, hot) * np.clip(.48 + .26 * nz(.009, .009, 19, 3) + .20 * (blk - .5), 0, 1)
    G = np.clip(smooth(.10, .80, hot) * (.92 * seam + .30 * crack2) + skin * (1 - .55 * edge), 0, 1) * (1 - .55 * np.clip(ash, 0, 1) * (1 - seam))
    rough = np.clip(mix(.74 - .22 * sheen, .95, np.clip(ash * 1.3, 0, 1)) + .04 * grain, .35, 1)
    return dict(H=H, C=C, R=rough, G=G, hot=hot, pos=X)


def cap_picture(lg, pose, side, sgn, seed):
    """One charred cut end: year rings, checks from the pith, a glowing seam or two."""
    n = CAP; sec = lg.sec; E = abs(sec.pts).max() * 1.12; px = 2 * E / n; v, u = np.meshgrid((np.arange(n) + .5) * px - E, (np.arange(n) + .5) * px - E, indexing='ij'); a0 = seed * 77 + (sgn > 0)
    dy, dz = u - sec.pith[0], v - sec.pith[1]; a = np.arctan2(dz, dy); rr = np.hypot(dy, dz) + 1e-6; rho = rr / sec.R(a); nz = lambda s, k, o=1: noise(n, n, s / px, s / px, a0 * 50 + k, o)
    rho_ = rho + .012 * nz(.02, 1, 2); k = sec.r0 / .0034; f = (rho_ * k) % 1; rings = np.where(f < .8, f / .8, (1 - f) / .2)
    rng = np.random.default_rng(a0); cr = np.zeros((n, n)); dist = np.full((n, n), 1.)
    for i in range(rng.integers(7, 11)):                                # checks run outward from the pith and gape toward the bark or the heart
        t, w0, r0, r1 = rng.uniform(-math.pi, math.pi), rng.uniform(.0006, .0017), rng.uniform(0, .45), rng.uniform(.55, 1.05)
        q = np.angle(np.exp(1j * (a - t - .10 * nz(.03, 5 + i)))) * rr; dd = abs(q) + 9 * (abs(np.cos(a - t)) * 0 + (np.cos(a - t) < 0)); ww = w0 * smooth(r0 - .05, r0 + .2, rho) * smooth(r1 + .02, r1 - .25, rho)
        dist = np.minimum(dist, dd / (ww + 1e-5)); cr = np.maximum(cr, 1 - smooth(.5, 1.5, dd / (ww + 1e-5)))
    q, blk, _, _ = alligator(rr + .2, (a + math.pi) * sec.r0 * .62, TAU * sec.r0 * .62, a0 + 3, (.013, .0095), px); q = q * np.clip(rho / .62, .15, 1.3)          # blocks run to the heart
    c2 = (1 - smooth(.0002, .0010, q)) * smooth(-.9, .4, nz(.02, 20, 2)) * smooth(.12, .3, rho); cr = np.maximum(cr, .85 * c2)
    H = .00035 * rings + .0010 * (blk - .5) - .0028 * cr + .0005 * nz(.006, 21, 3); rim = smooth(.90, .97, rho)
    C = mix((.018, .0165, .0155), (.055, .049, .044), .45 * rings + .35 * smooth(-1, 1, nz(.012, 22, 3))) * (1 - .8 * cr)[..., None]
    ash = np.clip(smooth(.4, 2.6, nz(.02, 23, 4)) * .8 + .75 * np.exp(-q / .0013) * smooth(-.6, 1.2, nz(.03, 24, 2)) + .35 * smooth(.8, 1.0, rho) * smooth(-.5, 1, nz(.02, 27, 2)), 0, 1) * (1 - cr); C = mix(C, (.40, .385, .365), ash * .75)
    R = np.array(Quaternion(pose[1]).to_matrix()); up = R[2, 1] * u + R[2, 2] * v; hot = np.clip(smooth(.055, -.02, up + pose[0][2] - .105 + .010 * nz(.02, 25, 2)) * .9, 0, 1)
    G = np.clip(np.maximum(np.exp(-(dist / 1.2) ** 2), .8 * np.exp(-(q / .0009) ** 2) * smooth(-.6, .5, nz(.02, 20, 2))) * smooth(.15, .8, hot) + smooth(.75, 1, hot) * (.22 + .2 * nz(.006, 26, 2)), 0, 1) * (1 - .5 * ash)
    return dict(H=H, C=C, R=np.clip(.7 + .25 * ash, 0, 1), G=G * .85, E=E, px=px)


HOT = [(0., (0, 0, 0)), (.18, (.07, .0050, .0003)), (.45, (.52, .066, .004)), (.75, (1., .235, .020)), (1., (1.35, .56, .085))]    # mask -> colour of the glow (linear)
def glowing(mat, path, strength):
    """Hangs a glow mask on a material: mat['glow'] is its path for the runtime, which animates it; here it only lights the previews (mask through HOT)."""
    mat['glow'] = path; nt = mat.node_tree; b = nt.nodes['Principled BSDF']; n = nt.nodes.new('ShaderNodeTexImage'); n.image = bpy.data.images.load(path, check_existing=True); n.image.colorspace_settings.name = 'Non-Color'
    r = nt.nodes.new('ShaderNodeValToRGB'); e = r.color_ramp.elements
    while len(e) < len(HOT): e.new(.5)
    for el, (p, c) in zip(sorted(e, key=lambda q: q.position), HOT): el.position = p; el.color = (*c, 1)
    for el, (p, c) in zip(e, HOT): el.position = p; el.color = (*c, 1)
    nt.links.new(n.outputs['Color'], r.inputs[0]); nt.links.new(r.outputs[0], b.inputs['Emission Color']); b.inputs['Emission Strength'].default_value = strength
    return mat


LOOK = [dict(bark=.62, raw=.55), dict(bark=0, raw=0), dict(), dict(bark=.45, raw=.8), dict(bark=.75, raw=.35), dict(raw=.7)]
def fire_pictures():
    names = ['fire_logs_c.png', 'fire_logs_n.png', 'fire_logs_r.png', 'fire_logs_g.png', 'fire_logs_h.npz']
    def draw():
        C, N, R, G = np.full((A, A, 3), .02), np.full((A, A, 3), (.5, .5, 1.)), np.full((A, A), .8), np.zeros((A, A)); keep = {}; LG = fire_shapes(); cloud = []
        for lg, p in zip(LG, FIRE_POSE):
            X, _ = lg.at(np.arange(0, 720, 8), np.linspace(-lg.L / 2, lg.L / 2, 120)); cloud.append(X.reshape(-1, 3) @ np.array(Quaternion(p[1]).to_matrix()).T + np.array(p[0]))
        for i, (lg, p, k) in enumerate(zip(LG, FIRE_POSE, LOOK)):
            s = log_picture(lg, p, np.vstack([c for q, c in enumerate(cloud) if q != i]), 100 + i, k.get('bark', 0), k.get('raw', 0)); y0 = i * ROW + 4; pv, pu = lg.sec.P / LINE, lg.L / STRIP
            low = ndi.gaussian_filter(s['H'], (.0040 / pv, .0055 / pu), mode=('wrap', 'nearest')); keep[f'h{i}'] = low.astype(np.float32)
            rows = np.arange(-4, LINE + 4) % LINE; sl = slice(y0 - 4, y0 + LINE + 4)
            for T, v in ((C, s['C']), (N, normal_map(s['H'] - low, (pv, pu), (True, False))), (R, s['R']), (G, s['G'])):
                T[sl, 4:4 + STRIP] = v[rows]; T[sl, :4] = v[rows][:, :1]; T[sl, 4 + STRIP:8 + STRIP] = v[rows][:, -1:]
            for c in (0, 1):
                s = cap_picture(lg, p, s, c * 2 - 1, 100 + i); x0 = 1524 + c * (CAP + 8); yy = slice(y0 + 30, y0 + 30 + CAP); xx = slice(x0, x0 + CAP)
                C[yy, xx], N[yy, xx], R[yy, xx], G[yy, xx] = s['C'], normal_map(s['H'], s['px'], (False, False)), s['R'], s['G']
        save(names[0], C, True); save(names[1], N); save(names[2], R); save(names[3], G); np.savez_compressed(os.path.join(GEN, names[4]), **keep)
    return made(names, draw)


def burning_logs():
    """The six logs as one mesh with the material 'fire_logs'."""
    c, n, r, g, hz = fire_pictures(); Hs = np.load(hz); B = Parts(); ns, nx = 30, 33
    for i, (lg, p) in enumerate(zip(fire_shapes(), FIRE_POSE)):
        rng = np.random.default_rng(900 + i); sec = lg.sec; j = sec.pick(ns); m = len(j); L = lg.L; low = Hs[f'h{i}']; e = .006
        x = np.r_[-L / 2 + .0015, np.linspace(-L / 2 + e, L / 2 - e, nx), L / 2 - .0015]; X = np.array(lg.at(j, x)[0]); Nn = lg.at(j, x)[1]
        q = ndi.map_coordinates(low, np.meshgrid(j / sec.N * LINE - .5, (x / L + .5) * STRIP - .5, indexing='ij'), order=1, mode='grid-wrap'); X = X + Nn * q[..., None]
        rag = ndi.gaussian_filter1d(rng.normal(0, .0045, (m, 2)), 1.2, axis=0, mode='wrap')                                    # burnt ends are never flat
        for a, (k, sg) in enumerate(((0, -1), (-1, 1))):
            mid = X[:, k].mean(0); X[:, k] = mid + (X[:, k] - mid) * .955; X[:, k, 0] += rag[:, a]; X[:, k + (1 if a == 0 else -1), 0] += rag[:, a]
        V = X.transpose(1, 0, 2).reshape(-1, 3); nn = len(x); F = grid_faces(nn, m, True); jj = np.r_[j, j[0] + sec.N] / sec.N; U = []
        # the corners' order in grid_faces: (row, i), (row, i+1), (row+1, i+1), (row+1, i); here a row is a place along the log
        fx = lambda a: (4 + (x[a] / L + .5) * STRIP) / A; fy = lambda b: (i * ROW + 4 + jj[b] * LINE) / A
        for a in range(nn - 1):
            for b in range(m): U += [(fx(a), fy(b)), (fx(a), fy(b + 1)), (fx(a + 1), fy(b + 1)), (fx(a + 1), fy(b))]
        E = abs(sec.pts).max() * 1.12; F, U = list(F), list(map(tuple, U)); base = len(V); Vc = []
        for a, (row, sg) in enumerate(((0, -1), (nn - 1, 1))):
            ringp = V[row * m:row * m + m]; mid = ringp.mean(0); o1 = base + len(Vc); inner = mid + (ringp - mid) * .55; inner[:, 0] += sg * (.0015 + rng.normal(0, .0018, m)); Vc += [*inner, mid + np.array([sg * rng.uniform(-.002, .002), 0, 0])]
            x0, y0 = 1524 + a * (CAP + 8), i * ROW + 34; uv = lambda q: ((x0 + (q[1] / E + 1) / 2 * CAP) / A, (y0 + (q[2] / E + 1) / 2 * CAP) / A)
            for b in range(m):
                b2 = (b + 1) % m; f = (row * m + b, row * m + b2, o1 + b2, o1 + b); t = (o1 + b, o1 + b2, o1 + m); pf = [V[f[0]], V[f[1]], inner[b2], inner[b]]; pt = [inner[b], inner[b2], mid]
                if sg < 0: f, t, pf, pt = f[::-1], t[::-1], pf[::-1], pt[::-1]
                F += [f, t]; U += [uv(q) for q in pf] + [uv(q) for q in pt]
        V = np.vstack([V, Vc]) @ np.array(Quaternion(p[1]).to_matrix()).T + np.array(p[0]); B.add(V, F, U)
    m = pbr('fire_logs', color=c, normal=n, rough=r); m.name = 'fire_logs'; glowing(m, g, 3.2)
    return B.object('fire_logs', m, sharp=62)


def fire_grate():
    """Six forged bars on two rails with splayed feet: .60 wide, .34 deep, the bars' tops .09 above the floor."""
    B = Parts(); z = .083
    for i in range(6):
        x = -.26 + i * .104; rng = np.random.default_rng(60 + i); lean, dx = rng.normal(0, .006), rng.normal(0, .004); top = .183 + rng.normal(0, .005)
        P = curve([(x + dx, .176, .142 + rng.normal(0, .004)), (x + dx * .5, .172, .108), (x, .155, z + .003), (x, .06, z), (x, -.06, z), (x, -.150, z + .002), (x + lean * .4, -.170, .104), (x + lean, -.176, .145), (x + lean * 1.4, -.186, top - .008), (x + lean * 1.5, -.200, top)], 25)
        s = np.linspace(0, 1, 25); r = np.stack([.0072 + .0035 * smooth(.88, 1, s) - .0014 * smooth(.08, 0, s), .0072 - .0036 * smooth(.86, 1, s) - .001 * smooth(.08, 0, s)], -1)
        B.add(*sweep(P, SQUARE, r, rough=.07, seed=70 + i))
    for k, y in enumerate((-.112, .118)):                                                            # rails run down into the feet
        P = curve([(-.318, y * 1.12, .006), (-.306, y * 1.08, .030), (-.292, y, .062), (-.262, y, .0705), (0, y, .0705), (.262, y, .0705), (.292, y, .062), (.306, y * 1.08, .030), (.318, y * 1.12, .006)], 27)
        s = np.linspace(0, 1, 27); f = np.maximum(smooth(.035, 0, s), smooth(.965, 1, s)); B.add(*sweep(P, SQUARE, np.stack([.0075 + .004 * f, .0075 - .002 * f], -1), rough=.06, seed=80 + k))
    return B.object('fire_grate', iron(), sharp=50)


BED = 1024                                                       # the embers' picture: left the ash bed seen from above, right sixteen kinds of coal
def bed_height(x, y):
    """The heap of ash and embers under the grate."""
    a = np.arctan2(y / .205, x / .345); r = np.hypot(x / .345, y / .205) / (1 + .07 * np.sin(3 * a + 1) + .05 * np.sin(5 * a + 4) + .04 * np.sin(8 * a))
    h = .052 * np.clip(1 - r ** 2.2, 0, 1) ** .9 * (1 + .16 * np.sin(17 * x + 1.) * np.cos(23 * y + 2) + .10 * np.sin(41 * x) * np.sin(37 * y + 1))
    return np.where(r < 1, h, 0), r


def ember_pictures():
    names = ['embers_c.png', 'embers_n.png', 'embers_r.png', 'embers_g.png', 'embers_h.npz']
    def draw():
        n = BED; px = .80 / n; y, x = np.meshgrid((np.arange(n) + .5) * px - .40, (np.arange(n) + .5) * px - .40, indexing='ij'); base, r = bed_height(x, y); rng = np.random.default_rng(5)
        nz = lambda s, k, o=1: noise(n, n, s / px, s / px, 500 + k, o); heat = np.clip(1.15 - 1.25 * r + .22 * nz(.06, 1, 3), 0, 1.1)
        ash = mix((.26, .25, .235), (.60, .585, .56), smooth(-1.4, 1.2, nz(.05, 2, 4))); C = mix(ash, (.045, .040, .037), smooth(.6, 1.9, nz(.03, 3, 4)) * .75); C = C * (1 + .10 * nz(.0016, 4, 2))[..., None]
        H = .0022 * nz(.02, 5, 4) + .0004 * nz(.002, 6); G = np.clip(smooth(.55, 1.05, heat) * smooth(-.2, 1.4, nz(.022, 7, 3)) * .8, 0, 1); R = np.full((n, n), .96)
        for _ in range(1500):                                      # coals half sunk in the ash, big in the middle, crumbs outside
            t, q = rng.random() * TAU, rng.random() ** .6 * 1.12; cx, cy = .345 * q * math.cos(t), .205 * q * math.sin(t); s = min(.019, .0035 + rng.gamma(1.6, .0032) * (1.25 - .6 * q)); m = int(s * 1.6 / px) + 2
            i, j = int((cy + .40) / px), int((cx + .40) / px); a = slice(max(i - m, 0), i + m), slice(max(j - m, 0), j + m); dx, dy = x[a] - cx, y[a] - cy; k = rng.integers(3, 6); ph = rng.random(k) * TAU
            f = np.max([(dx * math.cos(b) + dy * math.sin(b)) / (s * u) for b, u in zip(np.arange(k) * TAU / k + ph * .35, rng.uniform(.7, 1.15, k))], 0); on = smooth(1.02, .90, f); top = np.sqrt(np.clip(1 - f, 0, 1)) * s * .55 + s * .10
            hot = np.clip(heat[a].mean() + rng.normal(-.08, .30), 0, 1); H[a] = mix(H[a], np.maximum(H[a], H[a].mean() + top), on); fl = rng.uniform(.25, .95)
            cc = mix((.019, .0175, .0165), (.42, .405, .385), np.clip(fl * smooth(-.9, 1.1, nz_c[a]) * smooth(.0, .32, 1 - f) * (.55 + .45 * smooth(.1, .8, q)) + .05, 0, 1)); C[a] = mix(C[a], cc, on); R[a] = mix(R[a], np.full_like(f, .72 + .2 * fl), on)
            e = np.exp(-np.clip(1 - f, 0, 1) / .16); g = np.clip(hot * 1.35 - .30, 0, 1) * (.30 + .7 * e + .25 * nz_g[a]); G[a] = np.clip(mix(G[a] * (1 - .25 * on), g, on), 0, 1)
        dust = smooth(-.2, 1.5, nz(.045, 9, 4)) * (1 - .8 * smooth(.15, .5, G)); C = mix(C, mix((.30, .29, .275), (.62, .605, .58), smooth(-1, 1, nz(.004, 10, 3))), .62 * dust)          # powder over everything
        under = np.clip(ndi.gaussian_filter(H, 4) - H, 0, .003) / .003; C = C * (1 - .55 * under)[..., None]; soot = smooth(1.06, .74, r + .05 * nz(.03, 8, 3)); C = mix((.022, .020, .019), C, .12 + .88 * soot)
        CC, NN, RR, GG = np.full((n, 2 * n, 3), .03), np.full((n, 2 * n, 3), (.5, .5, 1.)), np.full((n, 2 * n), .9), np.zeros((n, 2 * n))
        low = ndi.gaussian_filter(H, .0085 / px); CC[:, :n], NN[:, :n], RR[:, :n], GG[:, :n] = C, normal_map(H - low, px, (False, False)), R, G * smooth(1.0, .75, r)
        t = 256; q = .045 / t                                        # sixteen coals, hottest first (row by row from below)
        for k in range(16):
            hot = 1.05 - k / 15 * 1.05; z = lambda s, i, o=1: noise(t, t, s / q, s / q, 700 + 20 * k + i, o); v, u = np.meshgrid(np.arange(t) * q, np.arange(t) * q, indexing='ij')
            d, b, _, _ = alligator(u, v, t * q, 800 + k, (.012, .009)); w = .0003 + .0004 * smooth(-1, 1, z(.01, 1)); cr = 1 - smooth(w * .4, w * 1.8, d); fl = np.clip(smooth(-.3, 1.2, z(.009, 2, 4) + .5 * (hot > .3) - .35 * (hot > .75)) * .9 + .1 * z(.001, 3), 0, 1) * (1 - .6 * cr)
            c = mix(mix((.016, .0145, .0135), (.045, .041, .038), smooth(.0006, .004, d)), (.44, .425, .40), fl * .85); h = .0009 * np.sqrt(np.clip(d / .003, 0, 1)) - .0011 * cr + .0004 * z(.004, 4, 3) + .0003 * fl
            g = np.clip(hot, 0, 1) ** 1.3 * np.clip(.95 * np.exp(-(d / (w * 2.2 + .0004)) ** 2) + smooth(.35, 1, hot) * (.62 + .22 * z(.007, 5, 3)), 0, 1) * (1 - .55 * fl)
            sl = slice(k // 4 * t, k // 4 * t + t), slice(n + k % 4 * t, n + k % 4 * t + t); CC[sl], NN[sl], RR[sl], GG[sl] = c, normal_map(h, q), np.clip(.72 + .25 * fl, 0, 1), g
        save(names[0], CC, True); save(names[1], NN); save(names[2], RR); save(names[3], GG); np.savez_compressed(os.path.join(GEN, names[4]), h=low.astype(np.float32))
    nz_c = noise(BED, BED, 8, 8, 531, 3); nz_g = noise(BED, BED, 9, 9, 532, 2)
    return made(names, draw)


def coal(size, k, seed):
    """A broken piece of charcoal: a cube with k cuts to an edge, knocked about. Returns V, F, UV within one tile (0..1)."""
    rng = np.random.default_rng(seed); g = np.linspace(-1, 1, k + 1); idx, V, F, U = {}, [], [], []
    def vert(p):
        key = tuple(np.round(p, 4))
        if key not in idx: idx[key] = len(V); V.append(p)
        return idx[key]
    for ax in range(3):
        for sg in (-1, 1):
            o = rng.random(2) * .55; a, b = [(1, 2), (2, 0), (0, 1)][ax]
            for i in range(k):
                for j in range(k):
                    c = []
                    for di, dj in ((0, 0), (1, 0), (1, 1), (0, 1)):
                        p = np.zeros(3); p[ax] = sg; p[a] = g[i + di]; p[b] = g[j + dj]; c.append((vert(p), (o[0] + (i + di) / k * .45, o[1] + (j + dj) / k * .45)))
                    if sg < 0: c = c[::-1]
                    F.append([q[0] for q in c]); U += [q[1] for q in c]
    V = np.array(V); V = V * (1 - .16 * (np.abs(V) ** 4).sum(1, keepdims=True) / 3); V = V / np.linalg.norm(V, axis=1, keepdims=True) ** .38
    d = unit(rng.standard_normal((5, 3))); cut = rng.uniform(.62, .95, 5)
    for n, c in zip(d, cut): V = V - n * np.clip(V @ n - c, 0, None)[:, None]                         # broken faces
    V = V + rng.normal(0, .045, V.shape); V = V * np.array([1.25, .95, .75]) * rng.uniform(.8, 1.15, 3) * size / 2; q = Quaternion(unit(rng.standard_normal(4)))
    return V @ np.array(q.to_matrix()).T, F, np.array(U)


def embers():
    """Glowing coals and ash: the heap on the hearth, pieces lying on it and on the bars between the logs. Material 'fire_embers'."""
    c, n, r, g, hz = ember_pictures(); low = np.load(hz)['h']; B = Parts(); m = pbr('fire_embers', color=c, normal=n, rough=r); m.name = 'fire_embers'; glowing(m, g, 3.2)
    nr, na = 11, 44; V, F, U = [(0, 0, 0)], [], []
    for i in range(1, nr + 1):
        for j in range(na): a = j * TAU / na; q = i / nr * 1.06; V.append((.345 * q * math.cos(a) * (1 + .07 * math.sin(3 * a + 1)), .205 * q * math.sin(a) * (1 + .05 * math.sin(5 * a + 4)), 0))
    V = np.array(V, float); V[:, 2] = bed_height(V[:, 0], V[:, 1])[0]; e = np.linalg.norm(V[:, :2] / (.345, .205), axis=1)
    V[:, 2] += sample(low, (V[:, 1] + .40) / .80 * BED - .5, (V[:, 0] + .40) / .80 * BED - .5, False) * smooth(1.0, .8, e); V[:, 2] = np.clip(V[:, 2], 0, 1) + .0012 * smooth(1.06, .98, e)
    for j in range(na):
        k = (j + 1) % na; F.append((0, 1 + j, 1 + k)); F += [(1 + i * na + j, 1 + (i + 1) * na + j, 1 + (i + 1) * na + k, 1 + i * na + k) for i in range(nr - 1)]
    for f in F: U += [((V[i, 0] + .40) / .80 / 2, (V[i, 1] + .40) / .80) for i in f]
    B.add(V, F, U); rng = np.random.default_rng(77); bars = [-.26 + i * .104 for i in range(6)]
    logs = [(np.array(Quaternion(p[1]).to_matrix()), np.array(p[0]), lg) for lg, p in zip(fire_shapes(), FIRE_POSE)]
    cloud = cKDTree(np.vstack([lg.at(np.arange(0, 720, 10), np.linspace(-lg.L / 2, lg.L / 2, 90))[0].reshape(-1, 3) @ R.T + t for R, t, lg in logs]))
    def put(size, k, x, y, z, hot, s):
        V, F, U = coal(size, k, s); t = int(np.clip(round((1 - hot) * 15 + rng.normal(0, 1.2)), 0, 15)); u = (U * .96 + .02 + (t % 4, t // 4)) / 4; B.add(V + (x, y, z), F, np.stack([.5 + u[:, 0] / 2, u[:, 1]], -1))
    n1 = 0
    while n1 < 74:                                                    # on the heap
        a, q = rng.random() * TAU, rng.random() ** .55 * 1.05; x, y = .335 * q * math.cos(a), .20 * q * math.sin(a); s = rng.uniform(.016, .042) * (1.1 - .35 * q); z = float(bed_height(np.array(x), np.array(y))[0])
        put(s, 3 if s > .032 else 2, x, y, z + s * .24, 1.05 - .95 * q + rng.normal(0, .12), 1000 + n1); n1 += 1
    n2 = tries = 0
    while n2 < 34 and tries < 4000:                                   # caught on the bars, between and under the logs
        tries += 1; b = bars[rng.integers(6)]; x, y, s = b + rng.normal(0, .012), rng.uniform(-.135, .14), rng.uniform(.020, .038); z = .090 + s * .34
        if not s * .22 < cloud.query((x, y, z))[0] < s * .9 + .02: continue
        put(s, 3 if s > .030 else 2, x, y, z, .95 - 2.2 * max(0, abs(x) - .16) + rng.normal(0, .1), 2000 + n2); n2 += 1
    for i in range(26):                                               # crumbs that rolled off
        a, q = rng.random() * TAU, rng.uniform(.95, 1.28); put(rng.uniform(.007, .016), 1, .335 * q * math.cos(a), .195 * q * math.sin(a), .004, .12 if rng.random() < .85 else .8, 3000 + i)
    return B.object('fire_embers', m, sharp=45)


def log_fire():
    """The fire without its flames. Origin: middle of the firebox floor, the room toward -Y. Returns [grate, logs, embers]."""
    return [fire_grate(), burning_logs(), embers()]
