"""Surfaces worked out point by point: noise and cracks in space, and pictures laid over meshes.

Pictures here are arrays [v, u] with v upward and linear colours; places are metres. Whatever is made of one stuff right through (stone,
charcoal, ash) is worked out at the place in space each picture element lies at, so that no seam shows where two pieces of the picture meet."""
import math, os
import numpy as np
from PIL import Image
from scipy import ndimage as ndi


def smooth(a, b, x): t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)
def srgb(x): x = np.clip(x, 0, 1); return np.where(x <= .0031308, x * 12.92, 1.055 * np.maximum(x, 1e-7) ** (1 / 2.4) - .055)
def linear(x): return np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)
def mix(a, b, t):
    """a to b by t; a and b may be single colours, t a picture."""
    a, b, t = np.asarray(a, 'f4'), np.asarray(b, 'f4'), np.asarray(t, 'f4')
    if t.ndim and (a.ndim > t.ndim or b.ndim > t.ndim or (a.ndim == 1 and a.size == 3) or (b.ndim == 1 and b.size == 3)): t = t[..., None]
    return a + (b - a) * t


_G = {}
def noise(P, cell, seed=0, octaves=1, gain=.5):
    """Gradient noise of about unit deviation at the points P (.., 3); cell: the size of its features in metres, or one for each axis."""
    P = np.asarray(P, 'f4'); out = np.zeros(P.shape[:-1], 'f4'); amp, tot = 1., 0.; cell = np.asarray(cell, 'f4')
    for o in range(octaves):
        if (seed, o) not in _G:
            r = np.random.default_rng(seed * 131 + o); g = r.standard_normal((512, 3)).astype('f4'); _G[seed, o] = r.permutation(512), g / np.linalg.norm(g, axis=1, keepdims=True), r.random(3).astype('f4') * 97
        per, g, off = _G[seed, o]; q = P / cell + off; i = np.floor(q).astype(np.int32); f = q - i; w = f * f * f * (f * (f * 6 - 15) + 10); n = np.zeros_like(out)
        for a in (0, 1):
            ha = per[(i[..., 0] + a) & 511]; wa = w[..., 0] if a else 1 - w[..., 0]
            for b in (0, 1):
                hb = per[(ha + i[..., 1] + b) & 511]; wb = wa * (w[..., 1] if b else 1 - w[..., 1])
                for c in (0, 1):
                    v = g[per[(hb + i[..., 2] + c) & 511]]; n += wb * (w[..., 2] if c else 1 - w[..., 2]) * (v[..., 0] * (f[..., 0] - a) + v[..., 1] * (f[..., 1] - b) + v[..., 2] * (f[..., 2] - c))
        out += amp * n; tot += amp * amp; amp *= gain; cell = cell / 2
    return out * (3.6 / math.sqrt(tot))


def cells(P, cell, seed=0, jitter=.85):
    """Broken into lumps: how far each point is from the nearest crack (metres, for a cell of one size), and its lump's own number 0..1."""
    P = np.asarray(P, 'f4'); cell = np.broadcast_to(np.asarray(cell, 'f4'), 3); r = np.random.default_rng(seed + 9000); per = r.permutation(512); T = ((r.random((512, 3)) - .5) * jitter + .5).astype('f4')
    q = P / cell; i = np.floor(q).astype(np.int32); shape = P.shape[:-1]; d1, d2 = np.full(shape, 1e9, 'f4'), np.full(shape, 1e9, 'f4'); who = np.zeros(shape, np.int32); v1 = np.zeros(P.shape, 'f4'); v2 = np.zeros(P.shape, 'f4')
    for a in (-1, 0, 1):
        for b in (-1, 0, 1):
            for c in (-1, 0, 1):
                k = per[(per[(per[(i[..., 0] + a) & 511] + i[..., 1] + b) & 511] + i[..., 2] + c) & 511]; v = (i + np.array([a, b, c], np.int32) + T[k] - q) * cell; d = (v * v).sum(-1); first = d < d1; second = ~first & (d < d2)
                d2 = np.where(first, d1, np.where(second, d, d2)); v2 = np.where(first[..., None], v1, np.where(second[..., None], v, v2)); d1 = np.where(first, d, d1); v1 = np.where(first[..., None], v, v1); who = np.where(first, k, who)
    e = v2 - v1; return np.abs(((v1 + v2) * .5 * e).sum(-1)) / (np.linalg.norm(e, axis=-1) + 1e-9), who / 512.


def slopes(H, px):
    """How steeply H (metres) rises along u and v."""
    gv, gu = np.gradient(H.astype('f4'), px); return gu, gv


def normal(gu, gv):
    """An OpenGL normal map from two slopes."""
    n = np.stack([-gu, -gv, np.ones_like(gu)], -1); n /= np.linalg.norm(n, axis=-1, keepdims=True); return n * .5 + .5


def picture(path, colour=True):
    im = Image.open(path)
    if im.mode in ('I;16', 'I'): im = Image.fromarray((np.asarray(im).astype('f4') / 257).astype('u1'))
    a = np.asarray(im.convert('RGB' if colour else 'L'), 'f4')[::-1] / 255; return linear(a).astype('f4') if colour else a


def sample(a, u, v):
    """Bilinear look-up in a tiling picture, u and v in tiles."""
    h, w = a.shape[:2]; y, x = (v % 1) * h - .5, (u % 1) * w - .5
    if a.ndim == 3: return np.stack([ndi.map_coordinates(a[..., k], [y, x], order=1, mode='grid-wrap') for k in range(a.shape[2])], -1)
    return ndi.map_coordinates(a, [y, x], order=1, mode='grid-wrap')


def save(path, a, colour=False):
    """Writes a picture, grey or RGB, 0..1 (linear if it is a colour)."""
    os.makedirs(os.path.dirname(path), exist_ok=True); a = srgb(a) if colour else a; tmp = f'{path}.{os.getpid()}.part'
    Image.fromarray((np.clip(a, 0, 1)[::-1] * 255 + .5).astype('u1')).save(tmp, 'PNG', compress_level=4); os.replace(tmp, path); return path


def matte(m, k=.2):
    """Soot, ash and char are full of holes: next to no gloss of their own."""
    m.node_tree.nodes['Principled BSDF'].inputs['Specular IOR Level'].default_value = k; return m


def bends(h, at, axis, sharp):
    """The slope a renderer sees at the two ends of each cell of a mesh of heights h with its lines `at`: two neighbours share the mean of
    their angles, unless they meet at more than `sharp` degrees."""
    h = np.moveaxis(h, axis, -1); t = np.arctan(np.diff(h, axis=-1) / np.diff(at)); m = (t[..., 1:] + t[..., :-1]) / 2; hard = abs(t[..., 1:] - t[..., :-1]) > math.radians(sharp); a, b = t.copy(), t.copy(); a[..., 1:] = np.where(hard, t[..., 1:], m); b[..., :-1] = np.where(hard, t[..., :-1], m)
    return np.moveaxis(np.tan(a), -1, axis), np.moveaxis(np.tan(b), -1, axis)


def rest(gu, gv, h, us, vs, u, v, sharp=48):
    """What of the slopes gu, gv a mesh with corners of height h at the lines us, vs does not show by itself. u, v: where the columns and rows of gu lie."""
    us, vs = np.asarray(us, float), np.asarray(vs, float); i, j = np.clip(np.searchsorted(us, u, 'right') - 1, 0, len(us) - 2), np.clip(np.searchsorted(vs, v, 'right') - 1, 0, len(vs) - 2); x, y = np.clip((u - us[i]) / (us[i + 1] - us[i]), 0, 1)[None], np.clip((v - vs[j]) / (vs[j + 1] - vs[j]), 0, 1)[:, None]
    J, I = np.meshgrid(j, i, indexing='ij'); a, b = bends(h, us, 1, sharp); c, d = bends(h, vs, 0, sharp)
    su = (a[J, I] * (1 - x) + b[J, I] * x) * (1 - y) + (a[J + 1, I] * (1 - x) + b[J + 1, I] * x) * y; sv = (c[J, I] * (1 - y) + d[J, I] * y) * (1 - x) + (c[J, I + 1] * (1 - y) + d[J, I + 1] * y) * x; return gu - su, gv - sv


class Sheet:
    """A piece of a surface laid flat: a picture of its own, w by h metres, with a mesh whose corners follow the picture's relief. The normal map
    keeps only what the corners do not say."""
    def __init__(s, w, h, px):
        s.w, s.h, s.px = w, h, px; s.nw, s.nh = max(2, round(w / px)), max(2, round(h / px)); s.u, s.v = np.meshgrid((np.arange(s.nw) + .5) * px, (np.arange(s.nh) + .5) * px)
        s.u, s.v = s.u.astype('f4'), s.v.astype('f4')
    def look(s, a, u, v):
        U, V = np.meshgrid(np.asarray(u, float) / s.px - .5, np.asarray(v, float) / s.px - .5)
        if a.ndim == 3: return np.stack([ndi.map_coordinates(a[..., k], [V, U], order=1, mode='nearest') for k in range(a.shape[2])], -1)
        return ndi.map_coordinates(a, [V, U], order=1, mode='nearest')
    def corners(s, H, us, vs, soft=.0012, rows=None):
        """Heights at the mesh's corners, and the normal map of the rest (of these rows of the picture)."""
        r = rows or slice(0, s.nh); p = slice(max(0, r.start - 8), min(s.nh, r.stop + 8)); h = s.look(ndi.gaussian_filter(H[p], soft / s.px, mode='nearest'), us, np.asarray(vs, float) - p.start * s.px); gu, gv = slopes(H[p], s.px); k = slice(r.start - p.start, r.stop - p.start)
        return h, normal(*rest(gu[k], gv[k], h, us, vs, s.u[0], s.v[r, 0]))


class Atlas:
    """Several sheets in one square picture: colour, normals, roughness and, if there is any, glow."""
    def __init__(s, size, fill=(.05, .045, .04)):
        s.n = size; s.C = np.empty((size, size, 3), 'f4'); s.C[:] = fill; s.N = np.empty((size, size, 3), 'f4'); s.N[:] = (.5, .5, 1); s.R = np.full((size, size), .9, 'f4'); s.G = np.zeros((size, size), 'f4')
    def put(s, x, y, pad=4, **k):
        """Lays pictures (C, N, R, G) down with their lower left corner at x, y, their edges drawn out by pad."""
        for name, a in k.items():
            a = np.pad(a, ((pad, pad), (pad, pad)) + ((0, 0),) * (a.ndim - 2), mode='edge'); T = getattr(s, name); y0, x0 = max(0, y - pad), max(0, x - pad); a = a[y0 - y + pad:, x0 - x + pad:]; h, w = T[y0:y0 + a.shape[0], x0:x0 + a.shape[1]].shape[:2]; T[y0:y0 + h, x0:x0 + w] = a[:h, :w]
    def write(s, stem, glow=False):
        P = [save(f'{stem}_c.png', s.C, True), save(f'{stem}_n.png', s.N), save(f'{stem}_r.png', s.R)]; return P + ([save(f'{stem}_g.png', s.G)] if glow else [])
