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
    y, x = np.broadcast_arrays(np.asarray(y, float), np.asarray(x, float)); return ndi.map_coordinates(a, [y.ravel(), x.ravel()], order=1, mode='grid-wrap' if wrap else 'nearest').reshape(y.shape)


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
SHARP = np.array([(-.86, -1), (.86, -1), (1, -.86), (1, .86), (.86, 1), (-.86, 1), (-1, .86), (-1, -.86)])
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
    def __init__(s, kind, R, seed, trunk=None):
        rng = np.random.default_rng(seed); s.kind, s.r0 = kind, R; tr, phi, fl = trunk or (seed, 0., 1); q = np.random.default_rng(tr)          # trunk: whose outline it is, and how far round
        amp = q.normal(0, 1, 5) * np.array([.035, .022, .014, .008, .006]); ph = q.random(5) * TAU
        if trunk is None: rng = q
        s.R = lambda a: R * (1 + sum(m * np.cos((i + 2) * (fl * a + phi) + p) for i, (m, p) in enumerate(zip(amp, ph))))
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
FIRE_END = (Log('round', .029, .15, 58, bend=.004), ((.148, -.216, .0335), (.957, .19, .03, .215)))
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
    ash = np.clip(fall * (.50 + 1.15 * edge) * smooth(-.8, .9, nz(.022, .03, 15, 4)) * (.35 + .65 * burn) + .75 * edge * smooth(.25, .7, hot) * smooth(-.3, .8, nz(.012, .012, 16, 2)), 0, 1)
    ash *= .85 + .15 * nz(.0012, .0012, 17); ac = mix((.33, .315, .30), (.68, .665, .64), smooth(-1, 1, nz(.01, .015, 18, 3))); C = mix(C, ac, np.clip(ash, 0, .93)); H = H + .0005 * ash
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
    """The six logs and a half-burnt end that rolled out in front, as one mesh with the material 'fire_logs'."""
    c, n, r, g, hz = fire_pictures(); Hs = np.load(hz); B = Parts(); ns, nx = 30, 33
    for i, (lg, p) in enumerate([*zip(fire_shapes(), FIRE_POSE), FIRE_END]):
        stub = i == 6; i = 4 if stub else i; nx = 13 if stub else 33          # the end wears the first part of the thin round's skin
        rng = np.random.default_rng(900 + i + 50 * stub); sec = lg.sec; j = sec.pick(ns); m = len(j); L = lg.L; low = Hs[f'h{i}']; e = .006
        x = np.r_[-L / 2 + .0015, np.linspace(-L / 2 + e, L / 2 - e, nx), L / 2 - .0015]; X = np.array(lg.at(j, x)[0]); Nn = lg.at(j, x)[1]; tx = (x / L + .5) * (L / .45 * .92 if stub else 1.) + (.03 if stub else 0.)
        q = ndi.map_coordinates(low, np.meshgrid(j / sec.N * LINE - .5, tx * STRIP - .5, indexing='ij'), order=1, mode='grid-wrap'); X = X + Nn * q[..., None]
        if stub: ax = X.mean(0, keepdims=True); X[..., 1:] = (ax + (X - ax) * (1 - .62 * smooth(-.01, L / 2, x))[None, :, None] * (1 + .10 * rng.standard_normal((m, 1, 1)) * smooth(0, L / 2, x)[None, :, None]))[..., 1:]          # eaten to a point
        rag = ndi.gaussian_filter1d(rng.normal(0, .0045, (m, 2)), 1.2, axis=0, mode='wrap')                                    # burnt ends are never flat
        for a, (k, sg) in enumerate(((0, -1), (-1, 1))):
            mid = X[:, k].mean(0); X[:, k] = mid + (X[:, k] - mid) * .955; X[:, k, 0] += rag[:, a]; X[:, k + (1 if a == 0 else -1), 0] += rag[:, a]
        V = X.transpose(1, 0, 2).reshape(-1, 3); nn = len(x); F = grid_faces(nn, m, True); jj = np.r_[j, j[0] + sec.N] / sec.N; U = []
        # the corners' order in grid_faces: (row, i), (row, i+1), (row+1, i+1), (row+1, i); here a row is a place along the log
        fx = lambda a: (4 + tx[a] * STRIP) / A; fy = lambda b: (i * ROW + 4 + jj[b] * LINE) / A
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
    """The heap of ash and embers under the grate; it has run out toward the room. Returns height and how far out a point lies (1 = the edge)."""
    ry = np.where(np.asarray(y) > 0, .212, .247); a = np.arctan2(y / ry, x / .385); r = np.hypot(x / .385, y / ry) / (1 + .060 * np.sin(3 * a + 1) + .045 * np.sin(5 * a + 4) + .035 * np.sin(8 * a) + .02 * np.sin(13 * a + 2))
    h = .060 * np.clip(1 - r ** 1.9, 0, 1) ** 1.05 * (1 + .15 * np.sin(17 * x + 1.) * np.cos(23 * y + 2) + .10 * np.sin(41 * x) * np.sin(37 * y + 1))
    return np.where(r < 1, h, 0), r


def ember_pictures():
    names = ['embers_c.png', 'embers_n.png', 'embers_r.png', 'embers_g.png', 'embers_h.npz']
    def draw():
        n = BED; px = .80 / n; y, x = np.meshgrid((np.arange(n) + .5) * px - .40, (np.arange(n) + .5) * px - .40, indexing='ij'); base, r = bed_height(x, y); rng = np.random.default_rng(5)
        nz = lambda s, k, o=1: noise(n, n, s / px, s / px, 500 + k, o); heat = np.clip(1.15 - 1.25 * np.hypot(x / .33, (y - .025) / np.where(y > .025, .16, .15)) ** 1.15 + .24 * nz(.06, 1, 3), 0, 1.1)          # it burns under the logs; what has run out in front is ash
        ash = mix((.38, .368, .35), (.70, .688, .665), smooth(-1.4, 1.2, nz(.05, 2, 4))); C = mix(ash, (.075, .068, .063), smooth(.9, 2.3, nz(.03, 3, 4)) * .7); C = C * (1 + .10 * nz(.0016, 4, 2))[..., None]
        H = .0030 * nz(.022, 5, 4) + .0006 * nz(.003, 6, 2); G = np.clip(smooth(.55, 1.05, heat) * smooth(-.2, 1.4, nz(.022, 7, 3)) * .8, 0, 1); R = np.full((n, n), .96)
        for _ in range(1100):                                      # coals half sunk in the ash, big in the middle, crumbs outside
            t, q = rng.random() * TAU, rng.random() ** .6 * 1.12; cx, cy = .375 * q * math.cos(t), .226 * q * math.sin(t) - .012; s = min(.019, .0035 + rng.gamma(1.6, .0032) * (1.25 - .6 * q)); m = int(s * 1.6 / px) + 2
            i, j = int((cy + .40) / px), int((cx + .40) / px)
            if not (m < i < n - m and m < j < n - m): continue
            a = slice(max(i - m, 0), i + m), slice(max(j - m, 0), j + m); dx, dy = x[a] - cx, y[a] - cy; k = rng.integers(3, 6); ph = rng.random(k) * TAU
            f = np.sum([np.clip((dx * math.cos(b) + dy * math.sin(b)) / (s * u), 0, 3) ** 4 for b, u in zip(np.arange(k) * TAU / k + ph * .35, rng.uniform(.7, 1.15, k))], 0) ** .25 * (1 + .07 * nz_g[a]); on = smooth(1.04, .84, f); top = np.sqrt(np.clip(1 - f, 0, 1)) * s * .55 + s * .10
            hot = np.clip(heat[a].mean() + rng.normal(-.08, .30), 0, 1); H[a] = mix(H[a], np.maximum(H[a], H[a].mean() + top), on); fl = rng.uniform(.25, .95)
            cc = mix((.019, .0175, .0165), (.42, .405, .385), np.clip(fl * smooth(-.9, 1.1, nz_c[a]) * smooth(.0, .32, 1 - f) * (.55 + .45 * smooth(.1, .8, q)) + .05, 0, 1)); C[a] = mix(C[a], cc, on); R[a] = mix(R[a], np.full_like(f, .72 + .2 * fl), on)
            e = np.exp(-np.clip(1 - f, 0, 1) / .16); g = np.clip(hot * 1.35 - .30, 0, 1) * np.clip(.16 + .85 * e + .30 * nz_g[a], 0, 1); G[a] = np.clip(mix(G[a] * (1 - .25 * on), g, on), 0, 1)
        dust = smooth(-1.0, 1.0, nz(.045, 9, 4) + .8 * smooth(.45, .9, r)) * (1 - .8 * smooth(.15, .5, G)); C = mix(C, mix((.44, .428, .41), (.76, .748, .725), smooth(-1, 1, nz(.004, 10, 3))), .86 * dust)          # powder over everything
        under = np.clip(ndi.gaussian_filter(H, 4) - H, 0, .003) / .003; C = C * (1 - .55 * under)[..., None]; soot = smooth(1.02, .74, r + .09 * nz(.035, 8, 4) + .03 * nz(.004, 11, 2)); C = mix((.022, .020, .018), C, .06 + .94 * soot)
        CC, NN, RR, GG = np.full((n, 2 * n, 3), .03), np.full((n, 2 * n, 3), (.5, .5, 1.)), np.full((n, 2 * n), .9), np.zeros((n, 2 * n))
        low = ndi.gaussian_filter(H, .0085 / px); CC[:, :n], NN[:, :n], RR[:, :n], GG[:, :n] = C, normal_map(H - low, px, (False, False)), R, G * smooth(1.0, .75, r)
        t = 256; q = .045 / t                                        # sixteen coals, hottest first (row by row from below)
        for k in range(16):
            hot = 1.05 - k / 15 * 1.05; z = lambda s, i, o=1: noise(t, t, s / q, s / q, 700 + 20 * k + i, o); v, u = np.meshgrid(np.arange(t) * q, np.arange(t) * q, indexing='ij')
            d, b, _, _ = alligator(u, v, t * q, 800 + k, (.012, .009)); w = .0003 + .0004 * smooth(-1, 1, z(.01, 1)); cr = 1 - smooth(w * .4, w * 1.8, d); fl = np.clip(smooth(-.3, 1.2, z(.009, 2, 4) + .5 * (hot > .3) - .35 * (hot > .75)) * .9 + .1 * z(.001, 3), 0, 1) * (1 - .6 * cr)
            c = mix(mix((.016, .0145, .0135), (.045, .041, .038), smooth(.0006, .004, d)), (.44, .425, .40), fl * .85); h = .0009 * np.sqrt(np.clip(d / .003, 0, 1)) - .0011 * cr + .0004 * z(.004, 4, 3) + .0003 * fl
            g = np.clip(hot, 0, 1) ** 1.3 * np.clip(.95 * np.exp(-(d / (w * 2.2 + .0004)) ** 2) + smooth(.35, 1, hot) * (.44 + .22 * z(.007, 5, 3)), 0, 1) * (1 - .55 * fl)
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
    nr, na = 14, 54; V, F, U = [(0, 0, 0)], [], []
    for i in range(1, nr + 1):
        for j in range(na):
            a = j * TAU / na; q = i / nr * 1.03; x, y = .385 * q * math.cos(a), (.212 if math.sin(a) > 0 else .247) * q * math.sin(a); f = q / max(float(bed_height(np.array(x), np.array(y))[1]), 1e-6); V.append((np.clip(x * f, -.398, .398), np.clip(y * f, -.29, .24), 0))
    V = np.array(V, float); V[:, 2] = bed_height(V[:, 0], V[:, 1])[0]; e = bed_height(V[:, 0], V[:, 1])[1]
    V[:, 2] += sample(low, (V[:, 1] + .40) / .80 * BED - .5, (V[:, 0] + .40) / .80 * BED - .5, False) * smooth(1.0, .8, e); V[:, 2] = np.clip(V[:, 2], 0, 1) + .0014 * smooth(1.03, .97, e)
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
        a, q = rng.random() * TAU, rng.random() ** .55 * 1.05; x, y = .365 * q * math.cos(a), .218 * q * math.sin(a) - .012; s = rng.uniform(.016, .042) * (1.1 - .35 * q); z = float(bed_height(np.array(x), np.array(y))[0])
        put(s, 3 if s > .036 else 2, x, y, z + s * .24, 1.05 - .95 * q + rng.normal(0, .12), 1000 + n1); n1 += 1
    n2 = tries = 0
    while n2 < 34 and tries < 4000:                                   # caught on the bars, between and under the logs
        tries += 1; b = bars[rng.integers(1, 5)]; x, y, s = b + rng.normal(0, .012), rng.uniform(-.135, .14), rng.uniform(.020, .038); z = .090 + s * .34
        if not s * .22 < cloud.query((x, y, z))[0] < s * .9 + .02: continue
        put(s, 3 if s > .034 else 2, x, y, z, .92 - 3.5 * max(0, abs(x) - .11) + rng.normal(0, .1), 2000 + n2); n2 += 1
    for i in range(24):                                               # crumbs that rolled off
        a, q = rng.random() * TAU, rng.uniform(.92, 1.10); put(rng.uniform(.007, .017), 1, .385 * q * math.cos(a), .235 * q * math.sin(a) - .010, .004, .12 if rng.random() < .85 else .8, 3000 + i)
    for i, (x, y, s, h) in enumerate(((-.115, -.232, .036, .45), (-.075, -.250, .024, .30), (.045, -.243, .030, .62), (.255, -.236, .027, .15), (-.262, -.222, .032, .10), (.300, -.205, .022, .55), (-.180, -.252, .018, .75))): put(s, 3, x, y, float(bed_height(np.array(x), np.array(y))[0]) + s * .28, h, 4000 + i)          # fallen out in front
    return B.object('fire_embers', m, sharp=45)


def log_fire():
    """The fire without its flames. Origin: middle of the firebox floor, the room toward -Y. Returns [grate, logs, embers]."""
    return [fire_grate(), burning_logs(), embers()]


# ---------------------------------------------------------------- firewood
#          the cut ends in the picture 'firewood': species and trunk size; the first four rows of a log's look
TRUNKS = [('oak', .105), ('oak', .120), ('oak', .050), ('birch', .100), ('birch', .048), ('ash', .110), ('oak', .095), ('birch', .052)]
SPAN_U, SPAN_V = .60, .30                                       # metres of skin in one of the four strips below them


def end_picture(k):
    """A sawn end, seasoned: year rings round the pith, rays, drying checks, saw marks, the bark round it. Radius 1.06 of the trunk to the edge."""
    kind, r0 = TRUNKS[k]; n = 512; E = r0 * 1.10; px = 2 * E / n; v, u = np.meshgrid((np.arange(n) + .5) * px - E, (np.arange(n) + .5) * px - E, indexing='ij'); nz = lambda s, i, o=1: noise(n, n, s / px, s / px, 9000 + 50 * k + i, o)
    rng = np.random.default_rng(9000 + k); a = np.arctan2(v, u); rr = np.hypot(u, v) + 1e-6; w = Section('round', r0, 7000 + k).R; rho = rr / w(a)
    q = rho + .010 * nz(.03, 1, 2) + .0035 * nz(.006, 2); c = np.cumsum(np.clip(rng.normal(1, .38, 200), .35, 2.2)); c = c / np.interp(r0 / (.0031 if kind == 'oak' else .0036), np.arange(200), c); i = np.clip(np.searchsorted(c, q.ravel(), 'right').reshape(n, n), 1, 199)
    f = np.clip((q - c[i - 1]) / (c[i] - c[i - 1]), 0, 1); tone = rng.normal(0, 1, 200)[i]; late = smooth(.35, .95, f) * (1 - smooth(.95, 1, f)); early = (1 - smooth(.0, .28, f)) * (1 if kind != 'birch' else .4)
    P = dict(oak=((.42, .285, .165), (.60, .445, .275), (.235, .135, .068)), birch=((.60, .445, .275), (.68, .54, .36), (.40, .255, .14)), ash=((.52, .39, .245), (.66, .52, .345), (.34, .22, .12)))[kind]
    heart = smooth(.74, .62, rho + .03 * nz(.05, 3, 2)); C = mix(P[1], P[0], heart); C = mix(C, P[2], .50 * late * (.75 + .2 * tone)); C = C * (1 - .16 * early * (.6 + .4 * nz(.0012, 4)))[..., None]
    pol = noise(720, 256, 2.4, 60, 9000 + k); ray = sample(pol, (a / TAU) * 720, q * 255); C = C * (1 + (.09 if kind == 'oak' else .04) * smooth(.3, 1.6, ray) - .03 * smooth(-.3, -1.6, ray))[..., None]
    cr = np.zeros((n, n)); m = rng.integers(3, 6) if r0 > .06 else (1, 3, 2)[k // 3]
    for j in range(m + 13):                                       # a few wide checks, many as thin as hair
        big = j < m; t = rng.uniform(-math.pi, math.pi); w0 = rng.uniform(.0009, .0021) * (r0 / .1) ** .5 if big else rng.uniform(.00022, .0005); r1 = rng.uniform(.55, 1.02) if big else rng.uniform(.3, .95); r2 = 0. if big else rng.uniform(.05, .7)
        g = np.angle(np.exp(1j * (a - t - .05 * nz(.03, 10 + j) - .015 * nz(.006, 30 + j)))) * rr; ww = w0 * (smooth(r2 - .02, r2 + .15, rho) if not big else 1.) * smooth(r1, r1 - .55, rho) ** .7 + 1e-6
        cr = np.maximum(cr, np.where(np.cos(a - t) > 0, 1 - smooth(.55, 1.5, abs(g) / ww), 0) * smooth(0, .4, ww / (px * .45)))
    t = rng.uniform(0, math.pi); saw = nz(.0014, 40) * 0 + noise(n, n, 1.6, 160, 9000 + 50 * k + 41, 2); saw = ndi.rotate(np.tile(saw, (2, 2)), math.degrees(t), reshape=False, order=1)[n // 2:n // 2 + n, n // 2:n // 2 + n]
    fuzz = nz(.0009, 42); dirt = smooth(.1, 2., nz(.04, 43, 4)); C = C * (1 + .035 * saw + .05 * fuzz)[..., None]; C = mix(C, C * np.array([.62, .60, .60]) + .012, .75 * dirt)
    C = C * (1 - .28 * smooth(.012 * .1 / r0, 0, rho))[..., None]; H = -.00022 * late * 0 + .00016 * early * -1 + .00010 * saw + .00006 * fuzz - .0022 * cr
    grey = smooth(-.6, 1.6, nz(.06, 46, 3) + .5 * rng.normal()); C = mix(C, C.mean(-1, keepdims=True) * np.array([.80, .70, .58]), .75 * grey) * (.86 + .10 * rng.normal(0, .8)); C = mix(C, (.030, .020, .013), cr * .93)          # seasoned: grey where rain and sun got at it
    b0 = dict(oak=.915, birch=.955, ash=.935)[kind] + .012 * nz(.02, 44, 3); bk = smooth(b0 - .006, b0 + .006, rho); inner = smooth(b0 + .035, b0 + .012, rho); rag = nz(.004, 45, 3)
    Cb = mix((.075, .050, .034), (.185, .105, .058), inner) * (1 + .25 * rag)[..., None]
    if kind == 'birch': Cb = mix(mix((.20, .105, .055), (.33, .19, .10), inner) * (1 + .2 * rag)[..., None], (.52, .485, .425), smooth(.985, .996, rho))
    C = mix(C, Cb, bk); C = C * (1 - .55 * np.exp(-((rho - b0) / .006) ** 2))[..., None]; H = H + bk * (.0005 * rag - .0003)
    return C, normal_map(H, px, (False, False)), np.clip(.80 + .08 * bk + .05 * fuzz * .3, 0, 1), H


def skin_picture(k):
    """What runs along a log: 0 oak bark, 1 birch bark, 2 oak split open, 3 birch split open. u along the grain."""
    w, h = 1024, 512; pu, pv = SPAN_U / w, SPAN_V / h; nz = lambda sv, su, i, o=1: noise(h, w, sv / pv, su / pu, 9500 + 40 * k + i, o); rng = np.random.default_rng(9500 + k)
    if k == 0:
        L = picture(tex('bark_brown_02', 'diff', '2k')); D = picture(tex('bark_brown_02', 'disp', '2k'), colour=False); L, D = [np.swapaxes(a, 0, 1) for a in (L, D)]          # its trunk stands: lay it down
        sl = slice(60, 60 + 760), slice(820, 820 + 1180); L, D = L[sl], D[sl]; z = (h / L.shape[0], w / L.shape[1]); D = ndi.zoom(D, z, order=1, mode='nearest', grid_mode=True)[:h, :w]; L = np.stack([ndi.zoom(L[..., i], z, order=1, mode='nearest', grid_mode=True)[:h, :w] for i in range(3)], -1)
        g = L.mean(-1); g = g / ndi.gaussian_filter(g, 60); g = (g - g.mean()) / g.std(); D = D - ndi.gaussian_filter(D, 70); D = D / D.std()
        C = mix((.030, .021, .015), (.225, .170, .125), smooth(-1.7, 2.3, .8 * g + .5 * D)); C = mix(C, C * L / (L.mean(-1, keepdims=True) + 1e-4), .25); C = C * (1 + .12 * nz(.05, .08, 1, 3))[..., None]
        return C, .0016 * D + .0004 * g, np.full((h, w), .90)
    if k == 1:
        base = mix((.44, .405, .35), (.63, .60, .54), smooth(-1.2, 1.2, nz(.05, .03, 1, 4))); tan = smooth(1.0, 2.2, nz(.09, .035, 2, 4)); C = mix(base, (.44, .29, .18), .7 * tan)
        fine = nz(.03, .0011, 3, 2); C = C * (1 + .045 * fine)[..., None]; le = smooth(1.35, 1.75, nz(.013, .0016, 4) + .25 * nz(.06, .05, 5, 2)); le2 = smooth(1.7, 2., nz(.005, .0011, 6)); sc = smooth(1.45, 1.9, nz(.030, .016, 7, 4) + .3 * nz(.004, .003, 8, 2))
        C = mix(C, (.085, .062, .048), np.clip(.85 * le + .6 * le2, 0, 1)); C = mix(C, (.030, .025, .022), .93 * sc); peel = smooth(1.62, 1.68, nz(.05, .02, 9, 3)); C = mix(C, (.40, .26, .165), .7 * peel * (1 - sc))
        rim = np.clip(ndi.gaussian_filter(peel, 3) * (1 - peel) * 2.2, 0, 1); C = C * (1 - .45 * rim)[..., None]
        return C, .0010 * nz(.05, .05, 10, 3) - .0004 * le + .0009 * sc * (1 + .5 * nz(.003, .003, 11, 2)) - .0004 * peel + .00006 * fine, np.clip(.66 + .2 * sc + .12 * peel, 0, 1)
    v = np.swapaxes(picture(tex('oak_veneer_01', 'diff', '2k')), 0, 1)[200:200 + h * 2, 300:300 + w][::2]; g = v.mean(-1); g = (g - g.mean()) / g.std()
    rope = nz(.0052, .22, 1, 2); fib = nz(.0013, .09, 2, 2); hair = nz(.0007, .02, 3); step = nz(.011, .5, 4); tear = smooth(1.75, 2.5, nz(.0022, .055, 5, 2)); H = .00085 * rope + .00030 * fib + .00006 * hair + .0009 * np.round(step * 1.5) / 1.5 - .0016 * tear
    lo, hi = ((.36, .215, .110), (.62, .440, .260)) if k == 2 else ((.50, .335, .190), (.74, .575, .385))
    C = mix(lo, hi, smooth(-2., 2., .6 * g + .5 * fib + .5 * nz(.02, .3, 6, 3))); C = C * (1 + .06 * hair - .10 * smooth(.2, -1.6, rope))[..., None]; C = mix(C, (.16, .092, .048), .72 * tear)
    if k == 2: C = mix(C, C * np.array([.72, .66, .60]), smooth(.0, 1.4, nz(.05, .4, 7, 2)))
    else: C = mix(C, C * np.array([.80, .66, .52]), .8 * smooth(.7, 1.6, nz(.025, .3, 7, 2)))
    return C, H, np.clip(.80 + .05 * fib, 0, 1)


def firewood_pictures():
    names = ['firewood_c.png', 'firewood_n.png', 'firewood_r.png', 'firewood_h.npz']
    def draw():
        C, N, R = np.zeros((A, A, 3)), np.zeros((A, A, 3)), np.zeros((A, A)); keep = {}
        for k in range(8): sl = slice(1024 + k // 4 * 512, 1536 + k // 4 * 512), slice(k % 4 * 512, k % 4 * 512 + 512); C[sl], N[sl], R[sl], _ = end_picture(k)
        for k in range(4):
            c, h, r = skin_picture(k); low = ndi.gaussian_filter(h, 11, mode='wrap'); keep[f'h{k}'] = low.astype(np.float32); sl = slice(k // 2 * 512, k // 2 * 512 + 512), slice(k % 2 * 1024, k % 2 * 1024 + 1024)
            C[sl], N[sl], R[sl] = c, normal_map(h - low, (SPAN_V / 512, SPAN_U / 1024), (True, True)), r
        save(names[0], C, True); save(names[1], N); save(names[2], R); np.savez_compressed(os.path.join(GEN, names[3]), **keep)
    return made(names, draw)


def firewood():
    c, n, r, _ = firewood_pictures(); return pbr('firewood', color=c, normal=n, rough=r)


def cordwood(rng, trunk=None, kind=None, L=.33):
    """Picks a piece of split firewood. Returns its Log; .trunk says which cut end it shows, .phi how that is turned."""
    k = int(rng.integers(8)) if trunk is None else trunk; r0 = TRUNKS[k][1] * rng.uniform(.84, 1.12)
    if kind is None: kind = 'round' if r0 < .06 else rng.choice(['quarter', 'sixth', 'slab', 'half', 'quarter'])
    lg = Log('round', r0, L, int(rng.integers(1 << 30)), bend=.004, twist=.05, taper=.02); lg.trunk, lg.phi, lg.flip = k, float(rng.random() * TAU), int(rng.choice([-1, 1])); lg.sec = Section(kind, r0, int(rng.integers(1 << 30)), (7000 + k, lg.phi, lg.flip)); return lg


def cordwood_mesh(lg, rng, ns=26, xs=None, ends=(True, True), rough=1.):
    """V, F, UV of a piece of firewood along x with the material 'firewood'."""
    Hs = np.load(firewood_pictures()[3]); sec = lg.sec; j = sec.pick(ns); m = len(j); L = lg.L; birch = TRUNKS[lg.trunk][0] == 'birch'; e = .0028
    x = np.r_[-L / 2, -L / 2 + e, np.linspace(-L / 2, L / 2, 7)[1:-1], L / 2 - e, L / 2] if xs is None else np.asarray(xs, float); u0 = rng.uniform(.01, SPAN_U - L - .01)
    seg = [(j[b], (j[(b + 1) % m] - j[b]) % sec.N) for b in range(m)]; tag = [sec.tag[(a + d // 2) % sec.N] for a, d in seg]; start = next((b for b in range(m) if tag[b] != tag[b - 1]), 0); v = {}; run = 0; off = {t: rng.random() * SPAN_V for t in set(tag)}
    for t in set(tag): v[t] = 0.
    vs = [None] * m; al = sec.P / sec.N; tot = {t: sum(d for (a, d), q in zip(seg, tag) if q == t) * al for t in set(tag)}
    for b in range(m): b = (start + b) % m; t = tag[b]; k = min(1, SPAN_V * .97 / tot[t]); vs[b] = (v[t] * k, (v[t] + seg[b][1] * al) * k); v[t] += seg[b][1] * al
    def strip(t): return (1 if birch else 0) if t == 0 else (3 if birch else 2)
    # relief on the vertices, from the same picture
    X, Nn = [np.array(q) for q in lg.at(j, x)]; big = noise(64, 64, 20, 26, int(rng.integers(1 << 30)), 2); d = np.zeros(X.shape[:2])
    for b in range(m): t = tag[b]; d[b] = sample(Hs[f'h{strip(t)}'], np.full(len(x), (off[t] + vs[b][0]) / SPAN_V * 512), (u0 + x + L / 2) / SPAN_U * 1024)
    wood = np.array(tag)[:, None] > 0; row, clm = (np.arange(m) * 64 // m)[:, None], ((x / L + .5) * 40).astype(int); riv = noise(64, 64, 9, 60, int(rng.integers(1 << 30)), 2)
    d = d * np.where(wood, 1.7, 1) + np.where(wood, .0036, .0016) * big[row, clm] + np.where(wood, .0026, 0) * riv[row, clm]; X = X + Nn * (d * rough)[..., None]          # riven faces are never flat
    for a in ([0] if ends[0] else []) + ([len(x) - 1] if ends[1] else []): mid = X[:, a].mean(0); X[:, a] = mid + (X[:, a] - mid) * (1 - .0026 / sec.r0)
    V = X.transpose(1, 0, 2).reshape(-1, 3); F = grid_faces(len(x), m, True); U = []
    for a in range(len(x) - 1):
        for b in range(m):
            t = tag[b]; k = strip(t); o = np.floor((off[t] + vs[b][0]) / SPAN_V); v0, v1 = [(off[t] + q) / SPAN_V - o for q in vs[b]]
            if v1 > 1: v0, v1 = v0 - (v1 - .999), .999
            q = lambda i, vv: ((k % 2 + (u0 + x[i] + L / 2) / SPAN_U) / 2, (k // 2 + np.clip(vv, .002, .998)) / 4); U += [q(a, v0), q(a, v1), q(a + 1, v1), q(a + 1, v0)]
    k = lg.trunk; E = sec.r0 * 1.10; c, s = math.cos(lg.phi), math.sin(lg.phi); Vc = []
    for a, sg in ((0, -1), (len(x) - 1, 1)):
        if not ends[0 if sg < 0 else 1]: continue
        ringp = V[a * m:a * m + m]; pith = lg.at(np.array([0]), x[a:a + 1])[0][0, 0] * 0; base = len(V) + len(Vc); mid = ringp.mean(0); Vc.append(mid)
        t = x[a] / L; ta = lg.tw * t; b0 = np.array([lg.b[0] * (1 - 4 * t * t), lg.b[1] * (1 - 4 * t * t)])
        def uv(q):
            y, z = q[1] - b0[0], q[2] - b0[1]; y, z = y * math.cos(ta) + z * math.sin(ta), -y * math.sin(ta) + z * math.cos(ta); y, z = y - sec.pith[0], (z - sec.pith[1]) * lg.flip; y, z = y * c - z * s, y * s + z * c
            return ((k % 4 + .5 + y / E / 2) / 4, .5 + (k // 4 + .5 + z / E / 2) / 4)
        for b in range(m):
            b2 = (b + 1) % m; f = (a * m + b, a * m + b2, base); f = f if sg > 0 else f[::-1]; F.append(f); U += [uv(V[i]) if i < len(V) else uv(mid) for i in f]
    return np.vstack([V, *Vc]) if Vc else V, F, np.array(U)


def split_log(seed=0, trunk=None, kind=None, length=.33):
    """One piece of split firewood along X, lying on z = 0."""
    rng = np.random.default_rng(seed); lg = cordwood(rng, trunk, kind, length); V, F, U = cordwood_mesh(lg, rng, 28); V[:, 2] -= V[:, 2].min()
    return [mesh('split_log', V, F, U, firewood(), sharp=38)]


# ---------------------------------------------------------------- things that fall, hang and settle: solved once, in a process of their own
SOLVE = {}
def solved(name, **kw):
    """The result of SOLVE[name](**kw) as arrays, from the cache or worked out now."""
    key = name + ''.join(f'_{k}{v}' for k, v in sorted(kw.items())); p = os.path.join(GEN, f'{key}.npz'.replace(' ', ''))
    if not os.path.exists(p):
        os.makedirs(GEN, exist_ok=True); r = subprocess.run([sys.executable, os.path.abspath(__file__), '--solve', name, json.dumps(kw), p], capture_output=True, text=True, env={**os.environ, 'HEARTH_CACHE': CACHE})
        if not os.path.exists(p): raise RuntimeError(f'{key}: {r.stdout[-2000:]}{r.stderr[-3000:]}')
    return np.load(p)


def stack_logs(width, height, depth, seed):
    """The pieces of a wood stack, big ones and rounds mixed, in the order they were laid."""
    rng = np.random.default_rng(seed); out, area = [], 0
    while area < width * height * 1.02:
        lg = cordwood(rng, L=depth - .015 - rng.random() * .02); p = lg.sec.pts; area += abs(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - p[:, 1] * np.roll(p[:, 0], -1))) / 2; out.append(lg)
    return out


def rigid(o, col, kind='ACTIVE', shape='CONVEX_HULL', mass=1., friction=.7, margin=.0008):
    col.objects.link(o); b = o.rigid_body; b.type = kind; b.collision_shape = shape; b.friction = friction; b.restitution = 0; b.use_margin = True; b.collision_margin = margin; b.mass = mass; b.linear_damping, b.angular_damping = .15, .3


def rigid_world(frames, steps=20):
    sc = bpy.context.scene; bpy.ops.rigidbody.world_add(); w = sc.rigidbody_world; w.substeps_per_frame = steps; w.solver_iterations = 40; w.collection = bpy.data.collections.new('rigid'); w.point_cache.frame_end = sc.frame_end = frames
    return w.collection


def hull(name, V):
    import bmesh
    b = bmesh.new(); [b.verts.new(tuple(map(float, v))) for v in V]; bmesh.ops.convex_hull(b, input=b.verts); me = bpy.data.meshes.new(name); b.to_mesh(me); b.free(); o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o); return o


def slab_box(name, lo, hi):
    V = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    return mesh(name, V, [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])


def solve_stack(width, height, depth, seed):
    """Lays the pieces into the niche from above and lets them settle."""
    reset(); LG = stack_logs(width, height, depth, seed); rng = np.random.default_rng(seed + 5); frames = 520; col = rigid_world(frames); w, d = width / 2 - .007, depth / 2; top = height * 12
    for n, lo, hi in (('floor', (-1, -1, -.2), (1, 1, 0)), ('l', (-w - .2, -1, 0), (-w, 1, top)), ('r', (w, -1, 0), (w + .2, 1, top)), ('f', (-1, -d - .206, 0), (1, -d - .006, top)), ('b', (-1, d + .006, 0), (1, d + .206, top))): rigid(slab_box(n, lo, hi), col, 'PASSIVE', friction=.2)
    O = []; z = .13; row = 0.
    for k, lg in enumerate(LG):
        X, _ = lg.at(np.arange(0, 720, 24), np.array([-lg.L / 2, 0, lg.L / 2])); o = hull(f'l{k}', X.reshape(-1, 3)); r = np.linalg.norm(lg.sec.pts, axis=1).max() * 1.08
        if row + 2 * r > width - .02: row = 0.; z += .27
        o.rotation_mode = 'QUATERNION'; o.rotation_quaternion = Quaternion((0, 0, 1), -math.pi / 2) @ Quaternion((1, 0, 0), rng.random() * TAU); o.location = (-w + .01 + row + r, 0, z); row += 2 * r + .004; rigid(o, col, mass=lg.sec.r0 * 20); O.append(o)
    sc = bpy.context.scene
    for f in range(1, frames + 1): sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get(); M = [o.evaluated_get(dg).matrix_world for o in O]
    return dict(at=np.array([m.translation for m in M]), turn=np.array([m.to_quaternion() for m in M]))
SOLVE['stack'] = solve_stack


def log_stack(width=.55, height=.95, depth=.35, seed=1):
    """Split firewood filling a niche, its cut ends toward -Y. Origin: middle of the niche's floor. Only what the front shows is modelled."""
    S = solved('stack', width=width, height=height, depth=depth, seed=seed); B = Parts(); rng = np.random.default_rng(seed + 9); n = 0
    for lg, t, q in zip(stack_logs(width, height, depth, seed), S['at'], S['turn']):
        R = np.array(Quaternion(q).to_matrix()); X, _ = lg.at(np.arange(0, 720, 10), np.array([-lg.L / 2, lg.L / 2])); top = (X.reshape(-1, 3) @ R.T + t)[:, 2].max(); crng = np.random.default_rng(seed * 1000 + n); n += 1
        if top > height - .004: continue
        L = lg.L; s = rng.normal(0, .007); V, F, U = cordwood_mesh(lg, crng, 34, [L / 2 - .26, L / 2 - .13, L / 2 - .06, L / 2 - .024, L / 2 - .0028, L / 2], (False, True), .85); V = V @ R.T + t; V[:, 1] += s + .006
        B.add(V, F, U)
    return [B.object('log_stack', firewood(), sharp=38)]


# ---------------------------------------------------------------- the companion set
def bristles():
    def draw():
        w, h = 512, 256; rng = np.random.default_rng(31); tone, al = np.zeros((h, w)), np.zeros((h, w)); x = np.arange(w); y = np.arange(h)[:, None] / h      # v = 0 at the tips
        for k in range(900):
            c, lean, e, r, t = rng.random() * w, rng.normal(0, 9), rng.random() ** 2.2 * .34, rng.uniform(.9, 1.7), rng.uniform(.35, 1.) * (.35 + .65 * k / 900)
            d = abs((x - c - lean * (1 - y) ** 2 + w / 2) % w - w / 2); m = np.clip(r - d + .5, 0, 1) * (y > e); tone = tone * (1 - m) + m * t * (1 - .5 * (d / r) ** 2); al = np.maximum(al, m)
        C = mix((.012, .009, .007), (.085, .058, .036), tone); save('bristle_c.png', np.concatenate([C, np.clip(al * 1.4, 0, 1)[..., None]], -1), True); save('bristle_n.png', normal_map(6e-4 * ndi.gaussian_filter(tone, (2, .6)), .0004, (False, True)))
    c, n = made(['bristle_c.png', 'bristle_n.png'], draw); return pbr('bristles', color=c, normal=n, rough=.62, alpha=True, two_sided=True)


def moved(V, M): return np.asarray(V) @ np.array(M.to_3x3()).T + np.array(M.translation)


def fire_tools():
    """Wrought-iron companion set: poker, shovel, brush and tongs hung by their collars in the forks of a stand. .70 high, origin under the column."""
    I, Br, Bs = Parts(), Parts(), Parts(); up = (0, 1, 0)
    I.add(*lathe([(0, .010), (.050, .010), (.092, .0085), (.101, .0095), (.1045, .013), (.1035, .0175), (.098, .0205), (.080, .0225), (.050, .0265), (.028, .032), (.0175, .040), (.0145, .050), (.0165, .056), (.0145, .062), (.0085, .066)], 28, rough=.004, seed=1))
    for i in range(4): a = math.pi / 4 + i * math.pi / 2; I.add(*lathe([(0, 0), (.008, .0005), (.0115, .004), (.0115, .009), (.007, .013)], 10, (.082 * math.cos(a), .082 * math.sin(a), 0), seed=2 + i))
    z = np.r_[.060, .10, .15, .195, np.linspace(.21, .455, 24), .47, .52, .60, .640]; tw = np.cumsum(np.r_[0, np.where((z[1:] > .20) & (z[1:] < .46), .50, 0)]); I.add(*sweep(np.stack([0 * z, 0 * z, z], -1), SHARP, .0064, tw, .03, 8, up=up, cap=False))
    for zc in (.185, .475): I.add(*lathe([(.0060, zc - .010), (.0105, zc - .007), (.0125, zc), (.0105, zc + .007), (.0060, zc + .010)], 14, seed=int(zc * 100)))
    I.add(*lathe([(.006, .548), (.016, .552), (.0195, .560), (.0195, .570), (.016, .578), (.006, .582)], 18, seed=12, rough=.01))
    Br.add(*lathe([(.0060, .634), (.0115, .637), (.0125, .641), (.0085, .646), (.0075, .651), (.0120, .656), (.0185, .664), (.0215, .674), (.0205, .684), (.0155, .6925), (.0075, .6975), (.0040, .7005), (0, .702)], 20, seed=13))
    R0 = .082; tools = []
    for i, a in enumerate((math.radians(222), math.radians(318), math.radians(42), math.radians(138))):
        M = Matrix.Rotation(a, 4, 'Z'); rng = np.random.default_rng(40 + i)
        for sg in (-1, 1): I.add(*(lambda V, F, U: (moved(V, M), F, U))(*sweep(curve([(.012, sg * .001, .565), (.045, sg * .002, .566), (.062, sg * .0065, .566), (.073, sg * .0100, .565), (R0 + .002, sg * .0100, .565), (R0 + .012, sg * .0092, .567), (R0 + .018, sg * .0105, .574)], 12), ring(6), np.linspace(.0036, .0027, 12), rough=.05, seed=50 + 2 * i + sg)))
        tools.append(Matrix.Translation(M @ Vector((R0, 0, .5695))) @ Matrix.Rotation(rng.normal(0, .022), 4, 'X') @ Matrix.Rotation(rng.normal(0, .016), 4, 'Y') @ Matrix.Rotation(rng.uniform(-.3, .3), 4, 'Z'))
    for i, M in enumerate(tools):                                     # each hangs from its own origin: the underside of the collar
        put = lambda T, r: T.add(moved(r[0], M), r[1], r[2])
        put(Br, lathe([(.0050, 0), (.0112, .001), (.0125, .004), (.0105, .008), (.0058, .010)], 14, seed=60 + i)); g = np.linspace(.009, .092, 14); put(I, sweep(np.stack([0 * g, 0 * g, g], -1), SHARP, .0050 + .0014 * np.sin(np.linspace(0, math.pi, 14)), np.arange(14) * .46, .03, 70 + i, up=up, cap=False))
        put(Br, lathe([(.0050, .090), (.0100, .092), (.0108, .095), (.0068, .099), (.0095, .104), (.0135, .111), (.0148, .119), (.0130, .127), (.0080, .1325), (0, .1345)], 16, seed=80 + i))
        end = (-.500, -.335, -.375, -.150)[i]; s = np.linspace(.002, end, 11); r = np.full(11, .0046)
        if i == 0: r = .0046 * np.r_[np.ones(8), .9, .6, .22]
        put(I, sweep(np.stack([0 * s, 0 * s, s], -1), ring(8), r, 0, .02, 90 + i, up=up))
        if i == 0:                                                    # poker: a hook forged out of its side
            put(I, sweep(curve([(0, 0, end + .062), (.012, 0, end + .048), (.026, 0, end + .046), (.033, 0, end + .058), (.031, 0, end + .072)], 12), ring(8), np.linspace(.0046, .0014, 12), 0, .03, 95, up=up))
        if i == 1:                                                    # shovel: a pan beaten up at the back and the sides
            nu, nv = 13, 12; u, v = np.meshgrid(np.linspace(-1, 1, nu), np.linspace(0, 1, nv)); wd = .040 + .0145 * smooth(0, .35, v) + .003 * v; x = u * wd; zc = end - .004 - v * .150 + .006 * (abs(u) ** 3) * v
            y = -.030 * abs(u) ** 5 * (1 - .55 * v) - .026 * smooth(.16, 0, v) + .010 * v; y += .0007 * np.random.default_rng(3).standard_normal(y.shape); X = np.stack([x, y, zc], -1); n = np.stack([np.zeros_like(x), np.ones_like(x), 0 * x], -1)
            for q, fl in ((0, False), (.0022, True)):
                F = grid_faces(nv, nu); F = [f if not fl else f[::-1] for f in F]; P = (X + n * q).reshape(-1, 3); put(I, (P, F, [(P[k, 0] / .12, P[k, 2] / .12) for f in F for k in f]))
            e = [*range(nu), *[k * nu + nu - 1 for k in range(1, nv)], *[(nv - 1) * nu + k for k in range(nu - 2, -1, -1)], *[k * nu for k in range(nv - 2, 0, -1)]]; P0 = X.reshape(-1, 3)[e]; P1 = P0 + (0, .0022, 0); m = len(e)
            put(I, (np.vstack([P0, P1]), [(k, k + m, (k + 1) % m + m, (k + 1) % m) for k in range(m)], [(q[0] / .12, q[2] / .12 + o) for k in range(m) for q, o in ((P0[k], 0), (P1[k], .02), (P1[(k + 1) % m], .02), (P0[(k + 1) % m], 0))]))
            put(I, sweep(curve([(0, .003, end + .030), (0, .004, end + .010), (0, -.010, end - .004), (0, -.004, end - .035), (0, .002, end - .055)], 10), ring(8) * (1.5, .55), np.linspace(.0048, .0035, 10), 0, .03, 96, up=up))
        if i == 2:                                                    # brush
            put(I, lathe([(.0045, end + .014), (.0105, end + .010), (.0195, end), (.0225, end - .008), (.0230, end - .020), (.0215, end - .024), (0, end - .024)][::-1], 18, seed=97))
            for k, (r0, r1, n, L) in enumerate(((.017, .022, 9, .082), (.0205, .031, 12, .090), (.0215, .036, 12, .084))):
                V, F, U = [], [], []
                for c in range(n):
                    a, w = c * TAU / n + k * .3, TAU / n * .78; b = len(V); o = rng.random()
                    for t in (0, .45, 1.): rr = r0 + (r1 - r0) * t ** 1.6; V += [(rr * math.cos(a + sg * w) * (1 if sg else 1.03), rr * math.sin(a + sg * w) * (1 if sg else 1.03), end - .018 - L * t) for sg in (-1, 0, 1)]
                    for t in range(2):
                        for q in range(2): f = (b + t * 3 + q, b + t * 3 + 3 + q, b + t * 3 + 4 + q, b + t * 3 + 1 + q); F.append(f); U += [(o + q * .11, 1 - t * .5), (o + q * .11, .5 - t * .5), (o + q * .11 + .11, .5 - t * .5), (o + q * .11 + .11, 1 - t * .5)]
                put(Bs, (V, F, U))
            put(Bs, lathe([(0, end - .083), (.024, end - .080), (.0190, end - .040), (.0150, end - .020)], 12, seed=98, tile=.09))
        if i == 3:                                                    # tongs: two springy legs from one rivet
            for sg in (-1, 1):
                P = curve([(sg * .0040, 0, end + .012), (sg * .0052, 0, end - .006), (sg * .016, 0, end - .060), (sg * .0245, 0, end - .150), (sg * .0230, 0, end - .240), (sg * .0135, 0, end - .305), (sg * .0050, 0, end - .335), (sg * .0062, 0, end - .350)], 20); t = np.linspace(0, 1, 20)
                put(I, sweep(P, SQUARE, np.stack([.0034 - .0012 * smooth(.9, 1, t), .0040 + .0050 * smooth(.88, .97, t)], -1), 0, .03, 99 + sg, up=up))
            put(Br, lathe([(0, -.0095), (.0052, -.0085), (.0060, -.006), (.0060, .006), (.0052, .0085), (0, .0095)], 12, (0, 0, end + .001), (0, 1, 0), seed=102))
    return [I.object('fire_tools', iron(), 48), Br.object('fire_tools_brass', brass(), 50), Bs.object('fire_tools_bristle', bristles())]


# ---------------------------------------------------------------- the log basket
STAKES, ROWS, WALL = 56, 33, .30                                # uprights round the basket, rods one above the other, height of the wall along its slope
def willow():
    """Woven willow, 8 uprights wide and the whole wall high (v 0 to .875); above that plain rod for rim, foot and handles, .22 m of it."""
    def draw():
        w, h, hr = 1024, 1792, 256; pu, pv = .222 / w, WALL / h; rng = np.random.default_rng(61); y, x = np.mgrid[0:h, 0:w] * 1.; s = (x + .5) / w * 8; m = y * pv; pitch = WALL / ROWS
        st = s + .05 * noise(h, w, 500, 300, 62, 2); ds = (st - np.floor(st) - .5) * .0278; up = np.floor(st).astype(int) % 8; sr = rng.uniform(.0040, .0050, 8)[up]; grainv = noise(h, w, 160, 2.5, 63, 2)
        H = np.where(abs(ds) < sr, np.sqrt(np.clip(sr ** 2 - ds ** 2, 0, 1)) - .001, -.007); tone = rng.uniform(.25, .7, 8)[up] + .10 * grainv; T = tone.copy(); along = noise(h, w, 2.2, 150, 64, 3); fr = np.zeros((h, w)) + .4
        for r in range(-1, ROWS + 1):                                # each rod passes before one upright and behind the next
            q = rng.random(4) * TAU; c = (r + .5) * pitch + .0011 * np.sin(TAU * s[0] / 8 + q[0]) + .0007 * np.sin(TAU * s[0] / 4 + q[1]) + .0005 * np.sin(TAU * s[0] / 2 * 1 + q[2]); rad = pitch * .5 * rng.uniform(1.0, 1.16) * (1 + .05 * np.sin(TAU * s[0] / 8 + q[3]))
            wave = np.cos(math.pi * (st[0] - .5 + r)); out = .0052 * np.sign(wave) * abs(wave) ** .75; dt = m - c[None]; on = abs(dt) < rad; hh = np.where(on, np.sqrt(np.clip(rad ** 2 - dt ** 2, 0, 1)) * .95 + out - .002, -1); top = hh > H
            t0 = rng.uniform(.05, .85) if rng.random() < .85 else rng.uniform(.8, 1.); H = np.where(top, hh, H); T = np.where(top, t0 + .16 * along, T)
        cav = np.clip((ndi.gaussian_filter(H, (18, 16), mode=('nearest', 'wrap')) - H) / .0045, 0, 1); C = mix((.060, .034, .018), (.330, .205, .105), np.clip(T, 0, 1)); C = C * (1 - .80 * cav ** .8)[..., None]; C = mix(C, C * np.array([.7, .62, .56]), smooth(.3, 1.8, noise(h, w, 260, 260, 65, 4))); C[H < -.0055] = (.006, .004, .003)
        v = np.arange(hr)[:, None] / hr; al = noise(hr, w, 5, 200, 66, 3); kn = smooth(1.9, 2.6, noise(hr, w, 30, 26, 67)); Cr = mix((.075, .043, .022), (.300, .185, .095), np.clip(.5 + .28 * al, 0, 1)) * (1 - .5 * kn)[..., None]; Cr = np.broadcast_to(Cr, (hr, w, 3)); Hr = .00012 * al - .0004 * kn
        low = 0; N = np.concatenate([normal_map(ndi.gaussian_filter(H - low, 1.1, mode=('nearest', 'wrap')) * .8 + .00010 * along, (pv, pu), (False, True)), normal_map(Hr, .0003, (False, True))])
        save('willow_c.png', np.concatenate([C, Cr]), True); save('willow_n.png', N); save('willow_r.png', np.clip(np.concatenate([.52 + .35 * cav + .05 * along, .55 + .04 * al]), .3, 1))
    c, n, r = made(['willow_c.png', 'willow_n.png', 'willow_r.png'], draw); return pbr('willow', color=c, normal=n, rough=r)


def oval(a, k): return np.stack([np.sign(np.cos(a)) * abs(np.cos(a)) ** .86, np.sign(np.sin(a)) * abs(np.sin(a)) ** .86], -1) * k         # fuller than an ellipse
def basket_wall(t):
    """Half axes and height of the wall at t (0 foot, 1 rim)."""
    b = .022 * math.sin(math.pi * min(t, 1) ** .9); return (.232 + .048 * t + b, .160 + .048 * t + b), .012 + .285 * t


def basket_logs(seed):
    rng = np.random.default_rng(seed); L = [cordwood(rng, k, kd, rng.uniform(.34, .39)) for k, kd in ((0, 'quarter'), (3, 'quarter'), (2, 'round'), (6, 'sixth'), (4, 'round'), (5, 'sixth'), (3, 'slab'), (7, 'round'))]
    for i in range(13): lg = cordwood(rng, int(rng.choice([0, 1, 3, 5])), 'sixth', rng.uniform(.24, .34)); sd = int(rng.integers(1 << 30)); ph = lg.phi; lg.sec = Section(('sixth', 'quarter', 'slab')[i % 3], rng.uniform(.018, .027), sd, (7000 + lg.trunk, ph, lg.flip)); lg.b *= .3; L.append(lg)
    return L


def solve_basket(seed):
    """Fills the basket: logs lengthways, kindling thrown on top."""
    reset(); rng = np.random.default_rng(seed + 3); frames = 420; col = rigid_world(frames); rigid(slab_box('floor', (-1, -1, -.2), (1, 1, .105)), col, 'PASSIVE'); n = 20
    for i in range(n):                                              # the wall, a ring of slabs, and above it a funnel that keeps them from rolling off
        a0, a1 = [(i + d) * TAU / n for d in (-.06, 1.06)]; V = []
        for t, g in ((0, 1), (1, 1), (0, 1.35), (1, 1.35)):
            (a, b), z = basket_wall(t); V += [(*(oval(np.array([q]), 1)[0] * (a - .012, b - .012) * g), z) for q in (a0, a1)]
        rigid(hull('w', V), col, 'PASSIVE')
    O = []
    for k, lg in enumerate(basket_logs(seed)):
        X, _ = lg.at(np.arange(0, 720, 24), np.array([-lg.L / 2, 0, lg.L / 2])); o = hull(f'l{k}', X.reshape(-1, 3)); o.rotation_mode = 'QUATERNION'; kd = k > 7
        o.rotation_quaternion = Quaternion((0, 0, 1), rng.normal(0, .10 if not kd else .22)) @ Quaternion((0, 1, 0), rng.normal(0, .05)) @ Quaternion((1, 0, 0), rng.random() * TAU); o.location = (rng.normal(0, .02), (-.075, .075, .0)[k % 3] * (1 if not kd else .8), .20 + .13 * (k // 2 if not kd else 4 + (k - 8) * .45)); rigid(o, col, mass=.2 if kd else 1.5, friction=.9); O.append(o)
    sc = bpy.context.scene
    for f in range(1, frames + 1): sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get(); M = [o.evaluated_get(dg).matrix_world for o in O]; return dict(at=np.array([m.translation for m in M]), turn=np.array([m.to_quaternion() for m in M]))
SOLVE['basket'] = solve_basket


def log_basket(seed=1):
    """A willow basket (.58 x .43, its rim .30 high) with split logs and kindling, long side along X, standing on z = 0."""
    B, W = Parts(), Parts(); na = 84; a = np.arange(na + 1) * TAU / na
    def shell(ts, inset, flip):
        V, U = [], []
        for t in ts:
            (p, q), z = basket_wall(t); V.append(np.column_stack([oval(a, 1) * (p - inset, q - inset), np.full(na + 1, z)])); U.append(np.column_stack([a / TAU * STAKES / 8, np.full(na + 1, .004 + .866 * t)]))
        V, U = np.vstack(V), np.vstack(U); F = grid_faces(len(ts), na + 1); F = [f[::-1] for f in F] if flip else F; B.add(V, F, U[[i for f in F for i in f]])
    shell(np.linspace(0, 1, 9), 0, False); shell(np.linspace(.35, 1, 5), .011, True); (p, q), z = basket_wall(.35); e = oval(a[:-1], 1) * (p - .011, q - .011)
    B.add(np.vstack([np.column_stack([e, np.full(na, z)]), [(0, 0, z)]]), [(i, (i + 1) % na, na) for i in range(na)], [(.3, .01)] * 3 * na)            # darkness between the logs
    def rod(P, r, seed, k=6, closed=False):
        V, F, U = sweep(P, ring(k), r, 0, .04, seed, tile=1., cap=not closed); U = U - U.min(0); L = max(U[:, 0].max(), 1e-6); B.add(V, F, np.column_stack([U[:, 1] / .22 + .37 * seed, .885 + .105 * U[:, 0] / L]))
    rng = np.random.default_rng(6); n = 108; t = np.linspace(0, TAU, n + 1)
    for tw, z0, r, rr, cnt in ((22, 1.012, .0062, .0072, 3), (30, 0.0, .0050, .0050, 2)):       # plaited rim, twisted foot
        (p, q), z = basket_wall(z0)
        for k in range(cnt): b = tw * t + k * TAU / cnt; o = oval(t, 1); P = np.column_stack([o[:, 0] * (p - .005 + rr * np.cos(b)), o[:, 1] * (q - .005 + rr * np.cos(b)), z + (.004 if z0 else -.004) + rr * np.sin(b)]); rod(P, r, 10 + k + int(z0 * 5), 5 if z0 else 4, True)
    for sg in (-1, 1):                                              # bow handles at the ends, two rods wound round each other
        for k in range(2):
            s = np.linspace(0, 1, 22); b = 16 * s + k * math.pi; (p, q), z = basket_wall(.93); y = -.075 * np.cos(math.pi * s); h = .082 * np.sin(math.pi * s) ** .62
            x = sg * (p - .010 + .016 * np.sin(math.pi * s) - .012 * (y / .075) ** 2); P = np.column_stack([x + .0046 * np.cos(b), y, z - .035 + h + .0046 * np.sin(b)]); rod(P, .0050, 30 + k + sg, 5)
    S = solved('basket', seed=seed)
    for i, (lg, at, q) in enumerate(zip(basket_logs(seed), S['at'], S['turn'])):
        if at[2] < .02 or np.hypot(*at[:2]) > .3: continue
        V, F, U = cordwood_mesh(lg, np.random.default_rng(seed * 100 + i), 28 if i < 8 else 9, None if i < 8 else [-lg.L / 2, -lg.L / 6, lg.L / 6, lg.L / 2], (True, True), 1. if i < 8 else .28); V = V @ np.array(Quaternion(q).to_matrix()).T + at; (p, q_), z = basket_wall(1.)
        if i > 7 and ((abs(V[:, 0] / p) ** 2.33 + abs(V[:, 1] / q_) ** 2.33 > 1) & (V[:, 2] < z + .022)).any(): continue          # a stick that came to rest beside the rim, where only the funnel of the simulation held it
        W.add(V, F, U)
    return [B.object('log_basket', willow(), 60), W.object('basket_logs', firewood(), 38)]


# ---------------------------------------------------------------- woven wool
def weave(name, warp, weft, pitch, band=0, seed=0, rel=.9, px=None, fuzz=1.):
    """A 2/2 twill drawn yarn by yarn. warp, weft: linear colour of each yarn (tile = as many yarns; a multiple of 4); band: after how many warps the
    twill turns back (herringbone), 0 never; pitch: metres from yarn to yarn. Returns [colour, normal, rough] pictures; one tile is len(warp) * pitch wide."""
    names = [f'{name}_{k}.png' for k in 'cnr']
    def draw():
        nw, nf = len(warp), len(weft); n = px or 1024; m = n * nf // nw; X = nw * pitch; q = X / n; y, x = np.mgrid[0:m, 0:n] + .5; rng = np.random.default_rng(seed); nz = lambda sv, su, k, o=1: noise(m, n, sv, su, seed * 40 + k, o); P = n / nw
        gx = x / P + .13 * nz(90, 30, 1, 2) + .05 * nz(14, 14, 2); gy = y / P + .13 * nz(30, 90, 3, 2) + .05 * nz(14, 14, 4); i, j = np.floor(gx).astype(int), np.floor(gy).astype(int); dx, dy = gx - i - .5, gy - j - .5
        def up(i, j):                                                # is warp i above weft j ?
            i, j = i % nw, j % nf; s = i if not band else np.where((i // band) % 2 == 0, i % band, band - 1 - i % band); return np.where((s + j) % 4 < 2, 1., -1.)
        e = lambda a, b, t: a + (b - a) * smooth(.15, .85, t)
        h1 = np.where(dy > 0, e(up(i, j), up(i, j + 1), dy), e(up(i, j - 1), up(i, j), dy + 1)); h2 = -np.where(dx > 0, e(up(i, j), up(i + 1, j), dx), e(up(i - 1, j), up(i, j), dx + 1)); R = .56
        body = lambda d: np.sqrt(np.clip(1 - (d / R) ** 2, .02, 1)); ply = lambda along, d, k: np.sin(TAU * (along * 1.05 + d * 1.25) + k)
        kw, kf = rng.random(nw) * TAU, rng.random(nf) * TAU; tw, tf = ply(gy, dx, kw[i % nw]), ply(gx, dy, kf[j % nf]); A1, A2 = .5 * body(dx) + .34 * h1 + .06 * tw, .5 * body(dy) + .34 * h2 + .06 * tf
        top = smooth(-.05, .05, A1 - A2); Hh = np.maximum(A1, A2); hair = mix(nz(7, .9, 5), nz(.9, 7, 6), 1 - top); wc, fc = np.asarray(warp, float), np.asarray(weft, float); C = mix(fc[j % nf], wc[i % nw], top); tone = mix(rng.normal(0, .07, nf)[j % nf], rng.normal(0, .07, nw)[i % nw], top)
        t = mix(tf, tw, top); C = C * (1 + tone + .10 * t + .13 * hair + .05 * nz(60, 60, 7, 3))[..., None]; cav = np.clip((ndi.gaussian_filter(Hh, P * .55, mode='wrap') - Hh) * 1.5, 0, 1); C = C * (1 - .62 * cav)[..., None]
        fz = np.zeros((m, n)); L = 26                                   # loose fibres lying over the yarns
        for _ in range(int(2600 * fuzz * (n / 1024) ** 2)):
            a, b, w = rng.random() * n, rng.random() * m, rng.random() * TAU; k = rng.normal(0, .05); s = np.arange(int(rng.uniform(.5, 1.6) * L)); ang = w + k * s + .0025 * rng.normal() * s ** 2; u, v = (a + np.cumsum(np.cos(ang))) % n, (b + np.cumsum(np.sin(ang))) % m; np.maximum.at(fz, (v.astype(int), u.astype(int)), rng.uniform(.3, 1))
        fz = np.clip(ndi.gaussian_filter(fz, .7, mode='wrap') * 1.6, 0, 1); C = mix(C, ndi.gaussian_filter(C, (9, 9, 0), mode='wrap') * 1.35 + .015, .42 * fz)
        Z = (Hh * pitch * .52 * rel + .00005 * hair + .00012 * fz); save(names[0], C, True); save(names[1], normal_map(ndi.gaussian_filter(Z, .8, mode='wrap'), q)); save(names[2], np.clip(.90 - .05 * nz(30, 30, 8, 2) * .5, .8, 1))
    return made(names, draw)


OATS, TAUPE = (.56, .465, .345), (.135, .108, .085)
def wool_herringbone():
    """Oatmeal and dark taupe herringbone; a tile is .2048 m."""
    c, n, r = weave('herringbone', [OATS] * 64, [TAUPE] * 64, .0032, 16, 1); return pbr('wool_herringbone', color=c, normal=n, rough=r, sheen=.2)
def wool_tartan():
    """Rust and forest check with a cream line; a tile is one sett, .2176 m."""
    ru, fo, ch, cr = (.245, .058, .020), (.026, .052, .030), (.030, .022, .018), (.52, .42, .29); half = [ru] * 13 + [ch] * 2 + [fo] * 7 + [cr] * 1 + [fo] * 7 + [ch] * 2; s = half + half[::-1]
    c, n, r = weave('tartan', s, s, .0034, 0, 2); return pbr('wool_tartan', color=c, normal=n, rough=r, sheen=.2)


def wool_cord():
    """Twisted fringe: v along the cord, one turn round is u 0..1; .06 m to a tile."""
    def draw():
        w, h = 128, 512; y, x = np.mgrid[0:h, 0:w] + .5; u, v = x / w, y / h; k = (3 * u + 7 * v) % 1; d = abs(k - .5) * 2; H = np.sqrt(np.clip(1 - d ** 2, .01, 1)); f = (3 * u + 7 * v - 22 * u + 0 * v); hair = noise(h, w, 9, 2.2, 71, 2) + .7 * np.sin(TAU * (9 * u - 30 * v)); C = mix((.20, .15, .10), (.60, .50, .375), H ** .8) * (1 + .09 * hair)[..., None]
        save('cord_c.png', C, True); save('cord_n.png', normal_map(.0011 * H + .00007 * hair, (.06 / h, .026 / w)))
    c, n = made(['cord_c.png', 'cord_n.png'], draw); return pbr('wool_cord', color=c, normal=n, rough=.92, sheen=.3)


# ---------------------------------------------------------------- draping
def body_mesh(code, keep, voxel=.011, faces=0):
    """A plain copy of a piece of furniture for things to fall on, cut down to where keep(points) holds: rebuilt from voxels, or (faces) thinned out where that loses parts."""
    import bmesh
    o = join(place(abo_model(code)), 'body'); me = o.data; P = np.empty(len(me.vertices) * 3); me.vertices.foreach_get('co', P); k = keep(P.reshape(-1, 3)); b = bmesh.new(); b.from_mesh(me); b.verts.ensure_lookup_table()
    bmesh.ops.delete(b, geom=[v for v, q in zip(b.verts, k) if not q], context='VERTS'); b.to_mesh(me); b.free()
    if faces: m = o.modifiers.new('w', 'WELD'); m.merge_threshold = .0006; m = o.modifiers.new('r', 'DECIMATE'); m.ratio = min(1, faces / tris([o]))
    else: m = o.modifiers.new('r', 'REMESH'); m.mode = 'VOXEL'; m.voxel_size = voxel
    dg = bpy.context.evaluated_depsgraph_get(); new = bpy.data.meshes.new_from_object(o.evaluated_get(dg)); o.modifiers.clear(); o.data = new; return o


def fall(V, F, bodies, frames, mass=.35, bend=1.5, stiff=22, gap=.005, quality=8, friction=30, selfgap=.007, pins=None, pressure=0, damp=1., shrink=0., tail=0):
    """Lets a cloth fall on bodies and returns where its points come to rest."""
    sc = bpy.context.scene
    for b in bodies:
        m = b.modifiers.new('c', 'COLLISION'); b.collision.thickness_outer = gap; b.collision.thickness_inner = .15; b.collision.cloth_friction = friction; b.collision.damping = .5; b.collision.use_culling = False
    o = mesh('cloth', V, F); m = o.modifiers.new('cloth', 'CLOTH'); s, c = m.settings, m.collision_settings; s.quality = quality; s.mass = mass; s.air_damping = damp; s.tension_stiffness = s.compression_stiffness = stiff; s.shear_stiffness = stiff * .35; s.bending_model = 'ANGULAR'; s.bending_stiffness = bend; s.tension_damping = s.compression_damping = 8; s.shear_damping = 6; s.bending_damping = .8; s.shrink_min = shrink
    if pressure: s.use_pressure = True; s.uniform_pressure_force = pressure
    if pins is not None: g = o.vertex_groups.new(name='pin'); [g.add([int(i)], float(w), 'REPLACE') for i, w in pins]; s.vertex_group_mass = 'pin'
    c.distance_min = gap; c.collision_quality = 4; c.use_self_collision = selfgap > 0; c.self_distance_min = max(selfgap, .001); c.self_friction = 8; m.point_cache.frame_end = sc.frame_end = frames
    for f in range(1, frames + 1): sc.frame_set(f)
    e = o.evaluated_get(bpy.context.evaluated_depsgraph_get()); P = np.empty(len(o.data.vertices) * 3); e.data.vertices.foreach_get('co', P); return P.reshape(-1, 3)


def dangle(roots, dirs, length, n, bvh, r=.0045, steps=150, seed=0):
    """Fringe: cords of n points hanging from roots, lying on what they meet (a BVH)."""
    rng = np.random.default_rng(seed); k = len(roots); L = length * rng.uniform(.88, 1.1, k); seg = L / (n - 1); d0 = unit(dirs + rng.normal(0, .12, dirs.shape)); P = roots[:, None] + d0[:, None] * (np.arange(n)[None, :, None] * seg[:, None, None]); O = P.copy()
    for it in range(steps):
        v = (P - O) * .93; O = P.copy(); P = P + v; P[:, :, 2] -= .00042; P[:, 1] += (roots + d0 * seg[:, None] - P[:, 1]) * .25
        for _ in range(4):
            P[:, 0] = roots
            for i in range(1, n): e = P[:, i] - P[:, i - 1]; l = np.linalg.norm(e, axis=1, keepdims=True) + 1e-9; c = e / l * (l - seg[:, None]); P[:, i] -= c * (1 if i == 1 else .5); P[:, i - 1] += c * (0 if i == 1 else .5)
        for a in range(k):
            for i in range(1, n):
                h = bvh.find_nearest(P[a, i], .03)
                if h[0] is not None:
                    q, nn = np.array(h[0]), np.array(h[1]); s = (P[a, i] - q) @ nn
                    if s < r: P[a, i] += nn * (r - s); O[a, i] = O[a, i] * .4 + P[a, i] * .6
    P[:, 0] = roots; return P


def pleated(W, X, folds, seed, soft=.35):
    """Lays a strip W wide into about `folds` soft folds so that it covers only X. Returns m -> (across, up) for points m (0..W) of the strip."""
    rng = np.random.default_rng(seed); s = np.linspace(0, 1, 4000); amp = 1 + soft * np.interp(s, np.linspace(0, 1, folds + 1), rng.normal(0, 1, folds + 1)); ph = np.cumsum(1 + .45 * np.interp(s, np.linspace(0, 1, folds + 2), rng.normal(0, 1, folds + 2))); ph = ph / ph[-1] * folds * TAU + rng.random() * TAU
    lo, hi = 0., 1.55
    for _ in range(40):
        a = (lo + hi) / 2; t = a * amp * np.sin(ph); x = np.cumsum(np.cos(t)); lo, hi = (a, hi) if x[-1] / 4000 * W > X else (lo, a)
    t = a * amp * np.sin(ph); x, y = np.cumsum(np.cos(t)) / 4000 * W, np.cumsum(np.sin(t)) / 4000 * W; y = y - np.linspace(y[0], y[-1], 4000); return lambda m: (np.interp(m / W, s, x) - x[-1] / 2, np.interp(m / W, s, y))


def throw(at, yaw, L, W, X, folds, seed, code, keep, frames=105, shift=0., tilt=0., faces=0, **kw):
    """A throw L long and W wide, loosely gathered to X, dropped from `at` onto a piece of furniture; its length runs along x turned by yaw."""
    reset(); body = body_mesh(code, keep, faces=faces); fl = mesh('floor', [(-3, -3, 0), (3, -3, 0), (3, 3, 0), (-3, 3, 0)], [(0, 1, 2, 3)]); step = .0185; nl, nw = round(L / step), round(W / step); a, b = np.meshgrid(np.linspace(-L / 2, L / 2, nl + 1), np.linspace(0, W, nw + 1), indexing='ij'); f = pleated(W, X, folds, seed); y, z = f(b); z = z - z.min(); fan = 1 + .10 * a / L; y = y * fan          # its lowest fold starts at the height given
    V = np.stack([a + shift, y + .03 * np.sin(2.2 * a + seed), z], -1).reshape(-1, 3); M = Matrix.Translation(at) @ Matrix.Rotation(math.radians(yaw), 4, 'Z') @ Matrix.Rotation(math.radians(tilt), 4, 'Y'); V = moved(V, M); P = fall(V, grid_faces(nl + 1, nw + 1), [body, fl], frames, **kw).reshape(nl + 1, nw + 1, 3)
    dg = bpy.context.evaluated_depsgraph_get(); bm = body.data; T = [tuple(p.vertices) for p in bm.polygons]; Q = [tuple(v.co) for v in bm.vertices]; n0 = len(Q); Q += [tuple(q) for q in P.reshape(-1, 3)]
    bvh = BVHTree.FromPolygons([Vector(q) for q in Q], T); cnt = round(W / .021); g = (np.arange(cnt) + .5) / cnt * nw; ends = []
    for r0, r1, sd in ((0, 2, 1), (nl, nl - 2, 2)): root = np.stack([np.interp(g, np.arange(nw + 1), P[r0, :, c]) for c in range(3)], -1); inn = np.stack([np.interp(g, np.arange(nw + 1), P[r1, :, c]) for c in range(3)], -1); ends.append(dangle(root, unit(root - inn), .095, 6, bvh, seed=seed + sd))
    near = np.array([bvh.find_nearest(q, .2)[3] or .2 for q in P.reshape(-1, 3)]).reshape(P.shape[:2]); return dict(P=P, fringe=np.stack(ends), near=near)


SOFA, CHAIR = 'B0714QGC72', 'B071W5V75T'
def solve_throw_sofa(seed=1): return throw((1.00, -.13, .785), 5, 1.62, 1.02, .60, 5, seed, SOFA, lambda P: (P[:, 0] > -.1) & (P[:, 2] > .12), shift=-.15, faces=26000)
def solve_throw_chair(seed=2): return throw((.17, .20, .945), -68, 1.50, .98, .52, 4, seed, CHAIR, lambda P: P[:, 2] > .1, shift=.06)
SOLVE['throw_sofa'], SOLVE['throw_chair'] = solve_throw_sofa, solve_throw_chair


def on_floor(c, z=.0055):
    """A tassel longer than the way down lies on the floor from there on."""
    if c[:, 2].min() >= z: return c
    c = c.copy(); h = c[-1, :2] - c[0, :2]; d = h / (np.linalg.norm(h) + 1e-9) if np.linalg.norm(h) > .004 else np.array([.94, -.34]); step = np.linalg.norm(np.diff(c, axis=0), axis=1)
    for i in range(1, len(c)):
        if c[i, 2] < z or c[i - 1, 2] <= z: q = max(c[i - 1, 2] - z, 0.); c[i, :2] = c[i - 1, :2] + d * math.sqrt(max(step[i - 1] ** 2 - q * q, 0)); c[i, 2] = z
    return c
def throw_mesh(name, S, L, W, mat, tile, nl, nw, thick=.0075, seg=5, sides=5):
    """The settled cloth as a thing with thickness and fringe; the underside only where it can be seen."""
    P0, near = S['P'], S['near']; z = (nl / (P0.shape[0] - 1), nw / (P0.shape[1] - 1)); gi, gj = np.linspace(0, P0.shape[0] - 1, nl + 1), np.linspace(0, P0.shape[1] - 1, nw + 1); G = np.meshgrid(gi, gj, indexing='ij'); sm = ndi.gaussian_filter(P0, (.7, .7, 0), mode='nearest'); sm = P0 + (sm - P0) * .8
    P = np.stack([ndi.map_coordinates(sm[..., c], G, order=3, mode='nearest') for c in range(3)], -1); dl, dw = np.gradient(P, axis=0), np.gradient(P, axis=1); n = unit(np.cross(dl, dw)); nr = ndi.map_coordinates(near, G, order=1, mode='nearest')
    V = np.concatenate([(P + n * thick * .5).reshape(-1, 3), (P - n * thick * .5).reshape(-1, 3)]); m = (nl + 1) * (nw + 1); u, v = np.meshgrid(np.linspace(0, L, nl + 1) / tile, np.linspace(0, W, nw + 1) / tile, indexing='ij'); uv = np.stack([v, u], -1).reshape(-1, 2); F = grid_faces(nl + 1, nw + 1)
    top = BVHTree.FromPolygons([Vector(q) for q in V[:m]], F); C = P[:-1, :-1] + (P[1:, 1:] - P[:-1, :-1]) / 2; back = []
    for f in F:
        c = P.reshape(-1, 3)[list(f)].mean(0); nn = n.reshape(-1, 3)[f[0]]; h = top.ray_cast(Vector(c - nn * thick * .8), Vector(-nn), .05)[0]
        if nr.reshape(-1)[f[0]] > .030 and h is None: back.append(tuple(i + m for i in f[::-1]))
    rim = [i for i in range(nw + 1)], [nl * (nw + 1) + i for i in range(nw + 1)][::-1], [i * (nw + 1) for i in range(nl + 1)][::-1], [i * (nw + 1) + nw for i in range(nl + 1)]; E = []
    for r in rim: E += [(r[k + 1], r[k], r[k] + m, r[k + 1] + m) for k in range(len(r) - 1)]
    F = F + back + E; uv2 = np.vstack([uv, uv + .013]); used = sorted({i for f in F for i in f}); re = {q: i for i, q in enumerate(used)}; B = Parts(); B.add(V[used], [tuple(re[i] for i in f) for f in F], uv2[[i for f in F for i in f]]); K = Parts(); rng = np.random.default_rng(3)
    for e in S['fringe']:
        for c in e: c = on_floor(curve(c, seg + 1)); s = np.linspace(0, 1, seg + 1); K.add(*(lambda V, F, U: (V, F, np.column_stack([U[:, 0] / TAU / .0044 * 1.0, U[:, 1] / .06])))(*sweep(c, ring(sides), .0044 * (1 - .15 * s + .18 * (s > .95)) * rng.uniform(.85, 1.15), rough=.05, seed=int(rng.integers(1 << 30)), tile=1.)))
    return [B.object(name, mat), K.object(name + '_fringe', wool_cord())]


def throw_on_sofa():
    """Herringbone throw over the right arm (+X, seen from the front) of the Chesterfield abo_model(SOFA), placed at the origin, which faces -Y."""
    return throw_mesh('throw_sofa', solved('throw_sofa', seed=1), 1.62, 1.02, wool_herringbone(), .2048, 68, 45)
def throw_on_chair():
    """Tartan throw over the back and one arm of the wing chair abo_model(CHAIR), placed at the origin, which faces -Y."""
    return throw_mesh('throw_chair', solved('throw_chair', seed=2), 1.50, .98, wool_tartan(), .2176, 62, 42)


# ---------------------------------------------------------------- cushions
def recoloured(src, name, colour, res='2k', gain=1., kind='diff'):
    """A textile of Poly Haven in another colour: only its lightness is kept (gain: how strongly it varies)."""
    def draw(): g = picture(tex(src, kind, res)) @ np.array([.3, .5, .2]); save(name, np.asarray(colour) * ((g / g.mean()) ** gain)[..., None], True)
    return made([name], draw)[0]


def cable_knit(name, colour, seed=0):
    """Hand-knitted wool, 1024 px = .24 m: cables of two strands between ribs of purl. Drawn leg by leg, each a plump strand of yarn."""
    names = [f'{name}_{k}.png' for k in 'cnr']
    def draw():
        n = 1024; S = .24 / n; Z, T, D = np.full((n, n), -20.), np.zeros((n, n)), np.zeros((n, n)); rng = np.random.default_rng(seed); rows = 32; ry = n / rows
        def leg(x0, y0, x1, y1, r, z0, z1, t):
            L = math.hypot(x1 - x0, y1 - y0); ux, uy = (x1 - x0) / L, (y1 - y0) / L; m = int(L / 2 + r + 3); cx, cy = (x0 + x1) / 2, (y0 + y1) / 2; I, J = np.arange(int(cy) - m, int(cy) + m + 1), np.arange(int(cx) - m, int(cx) + m + 1); X, Y = np.meshgrid(J + .5 - x0, I + .5 - y0); a = X * ux + Y * uy; b = -X * uy + Y * ux
            q = np.clip(a / L, 0, 1); d = np.hypot(np.where((a < 0) | (a > L), a - q * L, 0) * .9, b) / (r * (.72 + .42 * np.sin(math.pi * np.clip(q, .04, .96)))); h = np.sqrt(np.clip(1 - d * d, 0, 1)) * r + z0 + (z1 - z0) * q; tw = np.sin(TAU * (a / (r * 1.05) + b / (r * 1.5)))
            k = np.ix_(I % n, J % n); w = (d < 1) & (h + .05 * r * tw > Z[k]); Z[k] = np.where(w, h + .05 * r * tw, Z[k]); T[k] = np.where(w, t, T[k]); D[k] = np.where(w, tw, D[k])
        def stitch(x, y, w, z, sl):                                 # one knitted V, leaning with its strand
            t = rng.normal(0, .06); j = rng.normal(0, .5, 4)
            for s in (-1, 1): leg(x + s * w * .50 + j[0], y + ry * .62 + j[1], x + s * w * .06 - sl * ry + j[2], y - ry * .52 + j[3], w * .33, z + 1.5, z - 2.5, t)
        P = n / 4; place_ = lambda q, h: (1 - 2 * ((math.floor(q / 8) + h) % 2)) * math.cos(math.pi * float(smooth(1.5, 6.5, q % 8)))                    # where a strand is, -1..1
        for c in range(4):                                           # four repeats of cable and rib across
            x0 = c * P
            for r in range(rows):
                y = (r + .5) * ry
                for i in range(3): x = x0 + P * (.025 + .058 * i) + rng.normal(0, .6); leg(x - 6.5, y, x + 6.5, y + rng.normal(0, .6), 6.4, -4, -4, rng.normal(0, .05)); leg(x - 6.5, y + ry / 2, x + 6.5, y + ry / 2, 5.4, -7, -7, rng.normal(0, .05))      # purl between
                for f in (.235, .955): stitch(x0 + P * f, y, P * .072, 1, 0)
                for h in range(2):                                   # the two strands change places every eight rows
                    q = r + .5; sl = place_(q + .5, h) - place_(q - .5, h); sl = sl if abs(sl) < 1 else 0; over = math.sin(math.pi * float(smooth(1.5, 6.5, q % 8))) * (1 if (math.floor(q / 8) + h) % 2 == 0 else -1)
                    for i in (-1, 0, 1): stitch(x0 + P * (.60 + .125 * place_(q, h)) + i * P * .076, y, P * .078, 7 + 9 * over - 2.2 * abs(i), sl * P * .125 / ry)
        Z = np.maximum(Z, -13); cav = np.clip((ndi.gaussian_filter(Z, 9, mode='wrap') - Z) / 9, 0, 1); deep = smooth(2, -12, ndi.gaussian_filter(Z, 3, mode='wrap')); hair = noise(n, n, 1.1, 5, seed + 2, 2) * .6 + noise(n, n, 5, 1.1, seed + 3, 2) * .6
        C = np.asarray(colour) * ((1 + T + .10 * D + .12 * hair + .06 * noise(n, n, 200, 200, seed + 4, 2)) * (1 - .72 * cav) * (1 - .45 * deep))[..., None]; fz = np.zeros((n, n))
        for _ in range(3600):
            a, b, w = rng.random() * n, rng.random() * n, rng.random() * TAU; s = np.arange(int(rng.uniform(12, 38))); g = w + rng.normal(0, .06) * s; np.maximum.at(fz, (((b + np.cumsum(np.sin(g))) % n).astype(int), ((a + np.cumsum(np.cos(g))) % n).astype(int)), rng.uniform(.3, 1))
        fz = np.clip(ndi.gaussian_filter(fz, .7, mode='wrap') * 1.5, 0, 1); C = mix(C, np.asarray(colour) * 1.5 + .012, .35 * fz)
        save(names[0], C, True); save(names[1], normal_map(ndi.gaussian_filter(Z, 1.0, mode='wrap') * S * .85 + .00005 * hair + .0001 * fz, S)); save(names[2], np.clip(.92 - .03 * hair, .8, 1))
    return made(names, draw)


def solve_cushion(size, fill, seed, chop=0.):
    """Two squares sewn together and filled. fill: pressure of the filling."""
    reset(); n = 46; a = np.linspace(-size / 2, size / 2, n + 1); rng = np.random.default_rng(seed); X, Z = np.meshgrid(a, a); r = lambda q: np.clip(1 - (2 * abs(q) / size) ** 2, 0, 1); h = .035 * np.sqrt(r(X) * r(Z)) + .0012 * noise(n + 1, n + 1, 9, 9, seed) * r(X) * r(Z)
    f = np.stack([X, -h, Z], -1).reshape(-1, 3); idx = np.arange((n + 1) ** 2).reshape(n + 1, n + 1); inner = idx[1:-1, 1:-1].ravel(); b = f.copy(); b[:, 1] *= -1; back = idx.copy(); back[1:-1, 1:-1] = len(f) + np.arange(len(inner)).reshape(n - 1, n - 1); V = np.vstack([f, b[inner]]); F = grid_faces(n + 1, n + 1)
    q = back.ravel(); F2 = [tuple(int(q[i]) for i in t)[::-1] for t in F]; V[:, 2] += size / 2 + .012; B = []; sc = bpy.context.scene; frames = 90
    if chop:                                                        # the edge of a hand comes down on the top seam and stays there
        Vh, Fh, _ = sweep([(.01, y, size + .185 + .1 * y) for y in np.linspace(-.35, .35, 8)], ring(14), .045); k = mesh('hand', Vh, Fh); B.append(k); k.keyframe_insert('location', frame=35); k.location.z = -.16 - chop; k.keyframe_insert('location', frame=65)
    for ob in B: ob.modifiers.new('c', 'COLLISION'); ob.collision.thickness_outer = .004; ob.collision.thickness_inner = .1; ob.collision.cloth_friction = 12
    c = mesh('cloth', V, F + F2); m = c.modifiers.new('cloth', 'CLOTH'); s = m.settings; s.quality = 8; s.mass = .10; s.air_damping = 2; s.tension_stiffness = s.compression_stiffness = 40; s.shear_stiffness = 12; s.bending_stiffness = .35; s.tension_damping = s.compression_damping = 10; s.bending_damping = .5
    s.use_pressure = True; s.uniform_pressure_force = fill; s.effector_weights.gravity = 0; m.collision_settings.distance_min = .004; m.collision_settings.use_self_collision = False; m.point_cache.frame_end = sc.frame_end = frames
    for t in range(1, frames + 1): sc.frame_set(t)
    e = c.evaluated_get(bpy.context.evaluated_depsgraph_get()); P = np.empty(len(V) * 3); e.data.vertices.foreach_get('co', P); P = P.reshape(-1, 3); h = (P[:, 2] - P[:, 2].min()) / np.ptp(P[:, 2]); x = P[:, 0] / size
    P[:, 1] *= np.where(P[:, 1] > 0, .72, 1.) * (1.16 - .34 * h) * (1 + .10 * np.sin(5 * x + seed)); P[:, 2] -= .020 * size * np.sin(math.pi * h) * (1 - 2 * x * x); P[:, 0] *= 1 + .022 * np.sin(math.pi * np.clip(h * 1.3, 0, 1)); P[:, 0] += .012 * h * math.sin(seed * 2.1)          # the filling sinks, the back lies flat against the sofa
    return dict(front=P[idx], back=P[back])
SOLVE['cushion'] = solve_cushion


def cushion(name, mat, tile, size, fill, seed, chop=0., piping=0., n=29):
    """A filled cover standing on its lower edge, its face toward -Y. piping: radius of a cord in the seam."""
    S = solved('cushion', size=size, fill=fill, seed=seed, chop=chop); N = S['front'].shape[0] - 1; g = np.linspace(-1, 1, n + 1); g = (np.sign(g) * (1 - (1 - abs(g)) ** 1.12) + 1) / 2 * N; G = np.meshgrid(g, g, indexing='ij'); B = Parts(); P = [np.stack([ndi.map_coordinates(S[k][..., c], G, order=3, mode='nearest') for c in range(3)], -1) for k in ('front', 'back')]
    m = n + 1; idx = np.arange(m * m).reshape(m, m); back = idx.copy(); back[1:-1, 1:-1] = m * m + np.arange((m - 2) ** 2).reshape(m - 2, m - 2); V = np.vstack([P[0].reshape(-1, 3), P[1][1:-1, 1:-1].reshape(-1, 3)]); F = grid_faces(m, m); uv = np.stack([G[1], G[0]], -1).reshape(-1, 2) / N * size / tile + np.random.default_rng(seed).random(2)
    U = [uv[i] for f in F for i in f] + [uv[i] * (-1, 1) + .37 for f in F for i in f[::-1]]; q = back.ravel(); F2 = [tuple(int(q[i]) for i in f)[::-1] for f in F]; off = np.array([V[:, 0].mean(), (V[:, 1].min() + V[:, 1].max()) / 2, V[:, 2].min()]); B.add(V - off, F + F2, U)
    if piping:
        e = np.concatenate([idx[0, :-1], idx[:-1, -1], idx[-1, :0:-1], idx[:0:-1, 0]]); C = V[e] - off; C = curve(np.vstack([C, C[:1]]), 105); C = C + unit((C - C.mean(0)) * (1, 0, 1)) * piping * .55; C = ndi.gaussian_filter1d(C[:-1], 1., axis=0, mode='wrap'); B.add(*sweep(np.vstack([C, C[:1]]), ring(5), piping, 0, .03, seed, tile=tile, cap=False, up=(0, 1, 0)))
    o = B.object(name, mat); lo = min(v.co.z for v in o.data.vertices); o.data.transform(Matrix.Translation((0, 0, -lo))); return o


RUST, FOREST, CREAM, DARK = (.180, .043, .014), (.030, .062, .034), (.56, .48, .365), (.050, .026, .016)
def cushions():
    """Four cushions, each standing on its lower edge round its own origin, face toward -Y: rust velvet with piping, forest green cable knit,
    cream linen, dark brown leather with piping."""
    vel = pbr('cushion_velvet', color=recoloured('velour_velvet', 'velvet_rust.png', RUST, gain=1.3), normal=tex('velour_velvet', 'nor_gl'), rough=.70, sheen=.35)
    c, n, r = cable_knit('knit_forest', FOREST, 5); knit = pbr('cushion_knit', color=c, normal=n, rough=r, sheen=.3)
    lin = pbr('cushion_linen', color=recoloured('rough_linen', 'linen_cream.png', CREAM, gain=1.8), normal=tex('rough_linen', 'nor_gl'), rough=.88, sheen=.15, bump=1.2)
    lea = pbr('cushion_leather', color=recoloured('brown_leather', 'leather_dark.png', DARK, gain=1.1, kind='albedo'), normal=tex('brown_leather', 'nor_gl'), rough=tex('brown_leather', 'rough'))
    return [cushion('cushion_velvet', vel, .30, .53, 2.4, 1, .022, .0042), cushion('cushion_knit', knit, .24, .50, 2.3, 2), cushion('cushion_linen', lin, .30, .54, 2.0, 3), cushion('cushion_leather', lea, .50, .50, 2.4, 4, 0., .0040)]


# ---------------------------------------------------------------- curtains
def curtain_shape(width, height, open, seed, nu, nz):
    """A pleated length of linen: every level is the same strip folded to its own width, regular at the heading, wandering, parting and joining on the way
    down, and breaking on the floor. Returns points [level from the top][across] and each level's height."""
    W = width * 1.72; X = width * (1 - open); folds = max(4, round(W / .185)); rng = np.random.default_rng(seed); m = 6 * nu + 1; q = np.linspace(0, 1, m); from_ = lambda k, f: np.interp(q, np.linspace(0, 1, 40), ndi.gaussian_filter1d(rng.normal(0, 1, 80), 20 / k, mode='wrap')[20:60] * f * math.sqrt(20 / k) * 1.9)
    ph = np.cumsum(1 + from_(folds, .10)); ph = ph / ph[-1] * folds * TAU; am, d1, d2, d3, a1, a2, a3 = 1 + from_(folds, .08), from_(folds / 2, .9), from_(folds / 2.5, .9), from_(folds, .35), from_(folds, .26), from_(folds / 2, .24), from_(folds, .20); V = []; lv = 1 - (1 - np.linspace(0, 1, nz + 1)) ** 1.30; hem = from_(folds * 1.4, .004); out = np.clip(1 + from_(folds, .55), .2, 2)
    for z in lv:
        k = float(smooth(.0, 1., z)); w = math.sin(math.pi * z); p = np.sin(ph + d1 * k + d2 * k ** 2 + d3 * w * .5) * np.clip(am + a1 * k + a2 * k ** 2 + a3 * w * .5, .30, 1.8); goal = X * (1 + .09 * k - .03 * w); lo, hi = 0., 2.0
        for _ in range(26): a = (lo + hi) / 2; lo, hi = (a, hi) if np.cos(a * p).mean() * W > goal else (lo, a)
        x, y = np.cumsum(np.cos(a * p)) * W / m, np.cumsum(np.sin(a * p)) * W / m; y = y - ndi.gaussian_filter1d(y, m / folds * .8, mode='nearest'); h = height * (1 - z); f = np.clip(1 - h / .13, 0, 1) ** 2; y = y * (1 + .25 * f) - .022 * f * out; ho = h * (1 - .15 * f) + f * (.004 + abs(hem)); x = x - (x[0] + x[-1]) / 2; x0 = x if z == 0 else x0; x = x - .88 * ndi.gaussian_filter1d(x - x0 * (goal / X), m / folds * 1.6, mode='nearest') + .008 * k * math.sin(2.2 * z + seed)          # folds hang, they do not travel
        V.append(np.stack([x, y, np.maximum(ho, .003)], -1)[::6])
    V = np.array(V); V[..., 1] += .003 * noise(nz + 1, nu + 1, 7, 16, seed + 3) * lv[:, None]; return V, lv
RING = .046                                                      # from the curtain's top edge up to the middle of the rod
FLAX = (.33, .255, .175)


def curtain(width=1.25, height=2.44, open=.55, seed=1, color=FLAX):
    """One side of a pair of linen curtains. width: what it covers when drawn, open: the part of that it is pushed aside; its folds run along X round the
    origin, the room is toward -Y, its top edge at `height`, rings above it for a rod whose middle is at height + RING. It breaks on z = 0."""
    W = width * 1.72; cols = nu = int(np.clip(round(W / .0165), 70, 122)); P, z = curtain_shape(width, height, open, seed, cols, 25); P0 = P
    B = Parts(); F = [f[::-1] for f in grid_faces(len(z), cols + 1)]; G = np.meshgrid(z, np.linspace(0, 1, cols + 1), indexing='ij'); uv = np.stack([G[1] * W, -G[0] * height], -1).reshape(-1, 2) / .32; B.add(P.reshape(-1, 3), F, uv[[i for f in F for i in f]]); tag = '_'.join(f'{c:.3f}' for c in color); lin = pbr('curtain_linen' + ('' if color == FLAX else '_' + tag), color=recoloured('rough_linen', f'linen_{tag}.png', color, gain=2.1), normal=tex('rough_linen', 'nor_gl'), rough=.9, sheen=.15, bump=1.3, two_sided=True)
    top = P0[0]; d = top[:, 1]; crest = [1] + [i for i in range(5, nu - 5) if d[i] == d[i - 4:i + 5].max()] + [nu - 1]; R = Parts(); rng = np.random.default_rng(seed); yc = float(d.mean()); t = np.linspace(0, TAU, 14); r = .0235
    for c in crest:                                                  # iron rings, each with its clip
        x, y = top[c, 0], top[c, 1]; ln = rng.normal(0, .10); R.add(*sweep(np.column_stack([x + r * np.sin(ln) * np.cos(t), yc + r * np.cos(t), height + RING - .0085 + r * np.sin(t)]), ring(5), .0024, seed=int(c), cap=False, up=(1, 0, 0)))
        R.add(*sweep([(x, yc + (y - yc) * .15, height + RING - .0325), (x, y, height + .006), (x, y, height - .016)], ring(5), np.array([.0022, .0024, .0030]), seed=int(c) + 500, up=(1, 0, 0)))
    return [B.object('curtain', lin), R.object('curtain_rings', iron(), 50)]


def curtain_rod(length=2.4):
    """Blackened iron rod along X round its own axis, with forged finials, on brackets that reach .085 back to a wall at +Y. length: between the finials."""
    B = Parts(); h = length / 2; B.add(*sweep(np.stack([np.linspace(-h, h, 13), np.zeros(13), np.zeros(13)], -1), ring(12), .0115, 0, .012, 1))
    for sg in (-1, 1): B.add(*lathe([(.0115, -.004), (.0165, 0), (.0175, .006), (.0120, .012), (.0095, .020), (.0130, .026), (.0225, .036), (.0275, .048), (.0265, .062), (.0190, .076), (.0100, .086), (.0065, .092), (.0072, .097), (.0040, .102), (0, .1035)], 18, (sg * h, 0, 0), (sg, 0, 0), seed=3 + sg, rough=.012))
    for i, x in enumerate((-h + .06, h - .06) if length < 2.7 else (-h + .06, 0, h - .06)):
        B.add(*sweep(curve([(x, .085, -.034), (x, .060, -.036), (x, .030, -.034), (x, .006, -.0215), (x, -.012, -.0135), (x, -.0165, -.002), (x, -.0165, .006)], 16), SQUARE, np.stack([np.full(16, .0068), np.linspace(.0050, .0030, 16)], -1), 0, .04, 20 + i, up=(1, 0, 0))); B.add(*lathe([(0, 0), (.0215, .0005), (.0225, .003), (.0200, .0055), (.0100, .0075), (0, .0078)], 16, (x, .085, -.034), (0, -1, 0), seed=30 + i))
    return [B.object('curtain_rod', iron(), 50)]


# ---------------------------------------------------------------- the sheepskin
SKIN = np.array([(0, .50), (.35, .47), (.70, .37), (.95, .30), (1.12, .335), (1.30, .375), (1.55, .315), (1.85, .29), (2.12, .325), (2.36, .43), (2.62, .47), (2.90, .435), (math.pi, .425)])          # outline: neck, forelegs, waist, hind legs, tail
_rng = np.random.default_rng(1); _wob = [(k, *_rng.normal(0, .010, 2)) for k in (5, 8, 11, 17)]
def skin_rim(a): return np.interp(abs((a + math.pi) % TAU - math.pi), SKIN[:, 0], ndi.gaussian_filter1d(SKIN[:, 1], .5, mode='nearest')) + sum(p * np.cos(k * a) + q * np.sin(k * a) for k, p, q in _wob)


def fleece():
    """The whole fleece from above (1.28 x .96 m), painted curl by curl: some 2600 locks of crimped wool, each lying over the next. Alpha outside the locks."""
    names = ['fleece_c.png', 'fleece_n.png', 'fleece_h.npz']
    def draw():
        import cv2
        k = 2; w, h = 2048, 1536; px = 1.28 / w; W, H = w * k, h * k; rng = np.random.default_rng(91); sh, al, hi = np.full((H, W), 34, np.uint8), np.zeros((H, W), np.uint8), np.zeros((H, W), np.uint8); sw1, sw2 = noise(96, 128, 26, 26, 93, 2), noise(96, 128, 9, 9, 94); L = []
        while len(L) < 2900:
            x, y = rng.uniform(-.56, .56), rng.uniform(-.44, .44); q = math.hypot(x, y) / float(skin_rim(math.atan2(y, x)))
            if q < .985: L.append((q + rng.normal(0, .10), x, y, q))
        L.sort(reverse=True); t = np.linspace(0, 1, 26)              # from the rim inward: the locks lie outward, each over the one before it
        for n, (_, x, y, q) in enumerate(L):
            i, j = int((y + .48) * 100) % 96, int((x + .64) * 100) % 128; g = np.array([-.5 + 1.2 * x * q * q, 2.2 * y]); g = g / (np.linalg.norm(g) + .15) * (1 - q ** 4) + np.array([x, y]) / (math.hypot(x, y) + .05) * q ** 4 * 1.2; an = math.atan2(g[1], g[0]) + .8 * sw1[i, j] + .45 * sw2[i, j] + rng.normal(0, .30); ln, wd = rng.uniform(.045, .078), rng.uniform(.010, .018)
            d, s = np.array([math.cos(an), math.sin(an)]), np.array([-math.sin(an), math.cos(an)]); curl = rng.normal(0, .55); fr, am, ph = rng.uniform(2.6, 4.4), rng.uniform(.0022, .0042), rng.random() * TAU; tone = rng.normal(0, 13); hook = rng.choice([-1, 1]) * rng.uniform(.2, 1.)
            for m in range(34):
                r = rng.normal(0, .42); e = rng.uniform(.78, 1.05); u = t * e; a = curl * u + hook * 1.9 * np.clip(u - .62, 0, 1) ** 1.3 * 2; st = ln / 25 * e; cx, cy = np.cumsum(np.cos(a)) * st, np.cumsum(np.sin(a)) * st; off = wd * r * (1 - .62 * u ** 2) * (.55 + .9 * np.sin(math.pi * np.clip(u * .8 + .18, 0, 1))) + am * np.sin(TAU * fr * u + ph + .5 * r) * (.4 + .8 * u)
                P = np.array([x, y]) + cx[:, None] * d + cy[:, None] * s + off[:, None] * s; Q = np.round(np.stack([(P[:, 0] / px + w / 2) * k, H - (P[:, 1] / px + h / 2) * k], -1) * 16).astype(np.int32).reshape(-1, 1, 2); v = 92 + 118 * (m / 34) - 34 * abs(r) + tone + rng.normal(0, 13)
                if m < 5: cv2.polylines(sh, [Q], False, 26, 5 * k, cv2.LINE_AA, 4)          # the dark each lock throws on its neighbours
                for a0, a1, f in ((0, 10, .62), (9, 18, .86), (17, 26, 1.)): cv2.polylines(sh, [Q[a0:a1]], False, int(np.clip(v * f, 12, 255)), k, cv2.LINE_AA, 4); cv2.polylines(hi, [Q[a0:a1]], False, int(np.clip(70 + 120 * f + 60 * (1 - abs(r)) - 40, 0, 255)), 2 * k, cv2.LINE_AA, 4)
                cv2.polylines(al, [Q], False, 255, k, cv2.LINE_AA, 4)
        S, Al, Hi = [cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA).astype(float)[::-1] / 255 for a in (sh, al, hi)]; big = noise(h, w, 260, 260, 95, 3); C = mix((.095, .062, .034), (.70, .625, .505), np.clip(S * 1.16, 0, 1)); C = C * mix((1., 1., 1.), (.88, .80, .66), smooth(-.4, 1.8, big)); yy, xx = np.meshgrid((np.arange(h) + .5) * px - .48, (np.arange(w) + .5) * px - .64, indexing='ij'); q = np.hypot(xx, yy) / skin_rim(np.arctan2(yy, xx)); Al = np.maximum(np.clip(Al * 1.3, 0, 1), smooth(.97, .955, q)); idx = ndi.distance_transform_edt(Al < .03, return_distances=False, return_indices=True); C = C[idx[0], idx[1]]
        Z = ndi.gaussian_filter(Hi, 1.0) * .0042 + ndi.gaussian_filter(S, .8) * .0016; low = ndi.gaussian_filter(Hi, 9) * .013; save(names[0], np.concatenate([C, Al[..., None]], -1), True); save(names[1], normal_map(Z, px, (False, False))); np.savez_compressed(os.path.join(GEN, names[2]), h=low[::4, ::4].astype(np.float32))
    c, n, hz = made(names, draw); return pbr('fleece', color=c, normal=n, rough=.93, sheen=.4, alpha=True, two_sided=True), np.load(hz)['h']


def sheepskin(seed=1):
    """A natural sheepskin lying flat, neck toward +X, about 1.08 x .80, on z = 0: raised curls, their tips cut out by alpha, a second loose layer round the rim."""
    mat, low = fleece(); B = Parts(); rng = np.random.default_rng(seed); na, nr = 128, 34; lump = noise(128, 128, 13, 13, 92, 3); uvo = lambda P: np.column_stack([P[:, 0] / 1.28 + .5, P[:, 1] / .96 + .5]); R = lambda a: skin_rim(a)
    def z_(x, y, q): return .026 * np.clip(1 - np.clip(q, 0, 1.06) ** 6, 0, 1) + (.0050 * sample(lump, (y + .6) * 100, (x + .7) * 100) + 1.15 * (sample(low, (y / .96 + .5) * low.shape[0], (x / 1.28 + .5) * low.shape[1], False) - .005)) * smooth(1.05, .92, q)
    V = [(0, 0, float(z_(np.array(0.), np.array(0.), np.array(0.))) + .004)]
    for i in range(1, nr + 1):
        q = (i / nr) ** .92 * 1.115; a = (np.arange(na) + .5 * (i % 2)) * TAU / na; x, y = q * R(a) * np.cos(a), q * R(a) * np.sin(a); z = np.maximum(z_(x, y, np.full(na, q)), 0) + .0035 * smooth(1.115, .98, q) + .0012; V += list(zip(x, y, z))
    V = np.array(V); F = [(0, 1 + j, 1 + (j + 1) % na) for j in range(na)]
    for i in range(nr - 1):
        a, b = 1 + i * na, 1 + (i + 1) * na
        for j in range(na): k = (j + 1) % na; F += [(a + j, b + j, b + k), (a + j, b + k, a + k)] if (i + 1) % 2 else [(a + j, b + j, a + k), (a + k, b + j, b + k)]
    U = uvo(V); B.add(V, F, U[[i for f in F for i in f]])
    for n in range(360):                                             # loose tufts: patches of the same fleece lifted off the surface, so that light and eye find depth
        rimw = n < 230; a = (n + rng.random()) * TAU / 230 if rimw else rng.random() * TAU; q = rng.uniform(.93, 1.0) if rimw else rng.uniform(.15, .9); c = np.array([q * R(a) * math.cos(a), q * R(a) * math.sin(a)]); src = c if rimw else c * rng.uniform(.9, 1.0); s = rng.uniform(.026, .040); d = np.array([math.cos(a), math.sin(a)]); e = np.array([-d[1], d[0]]); P, T = [], []
        for i, u in enumerate((-1, 0, 1.)):
            for v in (-1, 0, 1): off = d * u * s * 1.2 + e * v * s; m = c + off; qq = np.hypot(*m) / R(math.atan2(m[1], m[0])); base = max(float(z_(np.array(m[0]), np.array(m[1]), np.array(qq))), 0) if qq < 1.05 else 0; P.append((*m, base + (.0025 if u < 0 else .009 if u == 0 else .0055 if qq < 1.02 else .003) - .003 * abs(v))); T.append(src * (1.0 if not rimw else .985) + off * .96)
        P = np.array(P); P[:, 2] = np.maximum(P[:, 2], .0015); T = np.column_stack([np.array(T), np.zeros(9)]); f = grid_faces(3, 3); f = [x[::-1] for x in f] if np.cross(P[1] - P[0], P[3] - P[0])[2] < 0 else f; B.add(P, f, uvo(T)[[i for x in f for i in x]])
    return [B.object('sheepskin', mat)]


if __name__ == '__main__' and '--solve' in sys.argv:
    name, kw, out = sys.argv[2:5]; r = SOLVE[name](**json.loads(kw)); np.savez_compressed(out + '.part.npz', **r); os.replace(out + '.part.npz', out); sys.exit()


# ---------------------------------------------------------------- previews: python hearthside.py [name ...] [out=folder]
def _studio(key=45, ground=(.10, .055, .03), size=3.):
    reset(); w = bpy.data.worlds.new('w'); bpy.context.scene.world = w; w.use_nodes = True; b = w.node_tree.nodes['Background']; b.inputs[0].default_value = (.30, .34, .45, 1); b.inputs[1].default_value = .25
    g = mesh('ground', [(-size, -size, 0), (size, -size, 0), (size, size, 0), (-size, size, 0)], [(0, 1, 2, 3)], None, pbr('ground', color=ground, rough=.5))
    for at, e, r, c in (((-1.4, -1.8, 1.7), key, .6, (1, .74, .48)), ((1.9, -.7, 1.0), key * .35, .5, (1, .56, .25))): _lamp(at, (0, 0, .3), e, r, c)
def _lamp(at, look, e, r, c):
    l = bpy.data.lights.new('l', 'AREA'); l.energy, l.size, l.color = e, r, c; o = bpy.data.objects.new('l', l); o.location = at; o.rotation_euler = (Vector(look) - Vector(at)).to_track_quat('-Z', 'Y').to_euler(); bpy.context.scene.collection.objects.link(o)
def _move(objs, at, yaw=0, lean=0):
    M = Matrix.Translation(at) @ Matrix.Rotation(math.radians(yaw), 4, 'Z') @ Matrix.Rotation(math.radians(-lean), 4, 'X')
    for o in objs: o.data.transform(M)
    return objs


def _fireside():
    """All of it together, to judge size and colour side by side."""
    _studio(14, size=4.); box = pbr('box', color=(.10, .085, .07), rough=.85, two_sided=True); x0, x1, z0, z1, y0, y1 = -.475, .475, .36, 1.06, 1.8, 2.32
    for P in ([(-3, y0, 0), (3, y0, 0), (3, y0, z0), (-3, y0, z0)], [(-3, y0, z1), (3, y0, z1), (3, y0, 2.6), (-3, y0, 2.6)], [(-3, y0, z0), (x0, y0, z0), (x0, y0, z1), (-3, y0, z1)], [(x1, y0, z0), (3, y0, z0), (3, y0, z1), (x1, y0, z1)], [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)], [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)], [(x1, y1, z0), (x1, y0, z0), (x1, y0, z1), (x1, y1, z1)], [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], [(-1.0, 1.25, z0 - .02), (1.0, 1.25, z0 - .02), (1.0, y0, z0 - .02), (-1.0, y0, z0 - .02)], [(-1.0, 1.25, 0), (1.0, 1.25, 0), (1.0, 1.25, z0 - .02), (-1.0, 1.25, z0 - .02)]): mesh('box', P, [(0, 1, 2, 3)], None, box)
    _move(log_fire(), (0, 2.06, .36)); _lamp((0, 2.0, .80), (0, 0, .3), 30, .35, (1, .45, .13)); _move(fire_tools(), (.80, 1.52, .34), 20); _move(log_basket(), (-1.35, 1.40, 0), 15); _move(sheepskin(), (.15, .55, 0), 25)
    _move([*place(abo_model(SOFA)), *throw_on_sofa()], (-1.75, .15, 0), 90); _move([*place(abo_model(CHAIR)), *throw_on_chair()], (1.45, .60, 0), -50)
    for o, y in zip(cushions(), (-.62, -.12, .34, .66)): _move([o], (-1.93, y, .475), 90 + (y * 14), 16)
    _move(curtain(1.25, 2.44), (2.3, 1.70, 0)); _move(curtain_rod(1.4), (2.3, 1.70, 2.44 + RING))


VIEWS = dict(fire=lambda: (_studio(6), log_fire(), _lamp((0, -.02, .50), (0, 0, 0), 5, .2, (1, .5, .16)), ((.12, -1.2, .45), (0, -.03, .16), 27)), stack=lambda: (_studio(), log_stack(), ((.25, -1.6, .75), (0, 0, .48), 38)), basket=lambda: (_studio(), log_basket(), ((.35, -1.35, .8), (0, 0, .2), 30)),
    tools=lambda: (_studio(), fire_tools(), ((.25, -1.5, .75), (0, 0, .36), 32)), sofa=lambda: (_studio(), place(abo_model(SOFA)), throw_on_sofa(), ((1.75, -2.0, 1.35), (.85, -.1, .42), 34)), chair=lambda: (_studio(), place(abo_model(CHAIR)), throw_on_chair(), ((1.2, -1.7, 1.25), (0, 0, .48), 34)),
    cushions=lambda: (_studio(), [_move([o], (-.84 + .56 * i, 0, 0)) for i, o in enumerate(cushions())], ((.3, -2.2, .95), (0, 0, .22), 30)), curtain=lambda: (_studio(70), curtain(), _move(curtain_rod(2.3), (.75, 0, 2.44 + RING)), ((.7, -2.9, 1.35), (.15, 0, 1.28), 54)), skin=lambda: (_studio(), sheepskin(), ((.35, -1.7, 1.), (0, 0, 0), 34)), all=lambda: (_fireside(), ((.45, -2.5, 1.45), (-.05, 1.0, .50), 50)))
if __name__ == '__main__' and '--solve' not in sys.argv:
    out = next((a[4:] for a in sys.argv if a.startswith('out=')), os.path.join(GEN, 'previews')); os.makedirs(out, exist_ok=True)
    for n in [a for a in sys.argv[1:] if a in VIEWS] or VIEWS: at, look, fov = VIEWS[n]()[-1]; c = bpy.context.scene.cycles; c.max_bounces = 4; c.adaptive_threshold = .03; preview(os.path.join(out, n + '.jpg'), at, look, fov, (960, 540), 48, threads=2)
