"""The library: bookcases, the record collection, the console under the turntable and the hi-fi.

Every function returns a list of mesh objects, transforms applied, front toward -Y. Pictures are drawn once, from fixed seeds, into
CACHE/gen/library. No title, author, artist, maker or number on any of them exists; the wood is scanned (Poly Haven, CC0).

  bookcase(width, height, ...) -> (objects, places)      console()   receiver()   speaker()
  record_sleeve(i, open)   record_crate()   mug()   open_book()   reading_stack(seed)   headphones()   matchbox()
"""
import json, math, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy, cv2
import numpy as np
from mathutils import Matrix, Vector
from PIL import Image, ImageDraw, ImageFont
from common import CACHE, box_uv, bounds, image, pbr, preview, reset, tex, tris

GEN = os.path.join(CACHE, 'gen', 'library')
A = np.asarray
unit = lambda v: v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)
lerp = lambda a, b, t: a + (b - a) * t
smooth = lambda a, b, x: (lambda t: t * t * (3 - 2 * t))(np.clip((x - a) / (b - a), 0, 1))
hexc = lambda s: A([int(s[i:i + 2], 16) for i in (0, 2, 4)], 'f4') / 255
lin = lambda c: tuple(float(x) for x in (hexc(c) if isinstance(c, str) else A(c)) ** 2.2)


# ---- pictures ----------------------------------------------------------------------------------------------------------------------

def _path(name): os.makedirs(GEN, exist_ok=True); return os.path.join(GEN, name)

def _save(name, a):
    p = _path(name); t = f'{p}.{os.getpid()}.png'
    Image.fromarray((np.clip(a, 0, 1) * 255 + .5).astype('u1')).save(t); os.replace(t, p)
    return p

def _once(names, make):
    """Paths of generated pictures; make() draws and saves them all if one is missing."""
    ps = [_path(n) for n in names]
    if not all(map(os.path.exists, ps)): make()
    return ps

def noise(h, w, cell, seed, octaves=4, gain=.5, long=1.):
    """Soft noise round 0 (about -1..1); cell: the size of its largest spots in pixels, `long` times that along x."""
    r = np.random.default_rng(seed); out = np.zeros((h, w), 'f4'); amp = 1.; tot = 0.
    for _ in range(octaves):
        cx, cy = max(cell * long, 1.), max(cell, 1.)
        gh, gw = int(h / cy) + 3, int(w / cx) + 3
        g = cv2.resize(r.random((gh, gw), 'f4'), (int(math.ceil(gw * cx)), int(math.ceil(gh * cy))), interpolation=cv2.INTER_CUBIC)
        oy, ox = int(cy / 2), int(cx / 2)
        out += amp * g[oy:oy + h, ox:ox + w]; tot += amp; amp *= gain; cell /= 2
        if cell * max(long, 1) < 1: break
    return (out / tot - .5) * 2

blur = lambda a, s, sx=None: cv2.GaussianBlur(a, (0, 0), sigmaX=max(sx if sx is not None else s, .01), sigmaY=max(s, .01), borderType=cv2.BORDER_REPLICATE)

def normals(height, px):
    """An OpenGL normal map of a height field in metres, px pixels to the metre."""
    gx = cv2.Sobel(height, cv2.CV_32F, 1, 0, ksize=3) / 8 * px; gy = cv2.Sobel(height, cv2.CV_32F, 0, 1, ksize=3) / 8 * px
    return unit(np.stack([-gx, gy, np.ones_like(gx)], -1)) * .5 + .5

FONTS = dict(serif='liberation/LiberationSerif-Regular.ttf', serifb='liberation/LiberationSerif-Bold.ttf', serifi='liberation/LiberationSerif-Italic.ttf',
             cal='crosextra/Caladea-Regular.ttf', calb='crosextra/Caladea-Bold.ttf', cali='crosextra/Caladea-Italic.ttf',
             free='freefont/FreeSerif.ttf', freeb='freefont/FreeSerifBold.ttf', freei='freefont/FreeSerifItalic.ttf',
             sans='liberation/LiberationSans-Regular.ttf', sansb='liberation/LiberationSans-Bold.ttf', carl='crosextra/Carlito-Regular.ttf',
             carlb='crosextra/Carlito-Bold.ttf',
             mono='jetbrains-mono/JetBrainsMono-Medium.ttf', deja='dejavu/DejaVuSerif.ttf',
             inter='../opentype/inter/Inter-Medium.otf', interb='../opentype/inter/Inter-Bold.otf', interx='../opentype/inter/InterDisplay-ExtraBold.otf',
             interl='../opentype/inter/InterDisplay-Light.otf')
_fonts = {}
def font(name, size):
    size = max(int(round(size)), 4)
    if (name, size) not in _fonts:
        try: _fonts[name, size] = ImageFont.truetype('/usr/share/fonts/truetype/' + FONTS[name], size)
        except OSError: _fonts[name, size] = ImageFont.load_default(size)
    return _fonts[name, size]

def spaced(d, xy, text, f, fill, track=0., anchor='mm'):
    """Text with letter spacing (track in pixels), centred on (or starting at, 'lm') xy."""
    if not track: return d.text(xy, text, font=f, fill=fill, anchor=anchor)
    ws = [f.getlength(c) + track for c in text]; x = xy[0] - ((sum(ws) - track) / 2 if anchor[0] == 'm' else 0)
    for c, w in zip(text, ws): d.text((x, xy[1]), c, font=f, fill=fill, anchor='l' + anchor[1]); x += w


# ---- wood --------------------------------------------------------------------------------------------------------------------------

def _tone(rgb, target, contrast=1.2, hues=.6):
    """Brings a scan (sRGB 0..1) to the average colour `target`; each point keeps its lightness and part of its own hue."""
    a = np.maximum(rgb, 1e-3) ** 2.2; r = a / a.mean((0, 1)); l = (r * A([.3, .59, .11], 'f4')).sum(-1, keepdims=True)
    return np.clip(A(target, 'f4') * np.maximum(lerp(l, r, hues), 1e-3) ** contrast, 0, 1) ** (1 / 2.2)

_read = lambda p: A(Image.open(p).convert('RGB'), 'f4') / 255
WALNUT = (.150, .068, .030)

def _cut(e, x0, x1):
    """A cut from the top edge of a picture to its bottom edge between columns x0 and x1 that follows the least of e: 1 to the right of it."""
    h, w = e.shape; e = e[:, x0:x1]; n = x1 - x0; idx = np.arange(n); cost = e[0] * 8; back = np.zeros((h, n), 'i4')
    for y in range(1, h):
        s = np.cumsum(e[y]); f, g = cost - s, cost + s                      # along the row, from the left and from the right
        mf = np.minimum.accumulate(f); jf = np.maximum.accumulate(np.where(f <= mf, idx, 0))
        mg = np.minimum.accumulate(g[::-1])[::-1]; jg = np.minimum.accumulate(np.where(g <= mg, idx, n - 1)[::-1])[::-1]
        a, b = mf + s, mg - s; cost = np.minimum(a, b) + e[y] * 8; back[y] = np.where(a <= b, jf, jg)
    x = int(np.argmin(cost)); m = np.zeros((h, w), 'f4'); m[:, x1:] = 1
    for y in range(h - 1, -1, -1): m[y, x0 + x:x1] = 1; x = int(back[y, x])
    return m

TOP = dict(ax=2080., ay=1900., half=2032, rows=1024, fold=.028)      # pixels per metre along and across, and how the leaf lies in the picture
def _top_maps():
    """The veneer of the console's top, 1.95 m long without a repeat: two leaves, joined where the turntable stands on them. Its left half
    lies in the upper half of the picture; the first row is the back."""
    n = 'walnut_veneer_02'; tile = 1.2; H, W = TOP['rows'], TOP['half'] * 2; X = lambda x: int((x + 1.12 + TOP['fold']) * TOP['ax'])
    maps = [cv2.resize(_read(tex(n, k)), (int(tile * TOP['ax']), int(tile * TOP['ay'])), interpolation=cv2.INTER_CUBIC) for k in ('diff', 'nor_gl', 'rough')]
    def leaf(row, col, fx, fy):
        out = []
        for k, m in enumerate(maps):
            m = m[:, ::-1] if fx else m; m = m[::-1] if fy else m
            if k == 1: m = m.copy(); m[..., 0] = 1 - m[..., 0] if fx else m[..., 0]; m[..., 1] = 1 - m[..., 1] if fy else m[..., 1]
            out.append(np.take(np.take(m, np.arange(row, row + H) % m.shape[0], 0), np.arange(col, col + W) % m.shape[1], 1))
        return out
    a, b = leaf(*LEAVES[0]), leaf(*LEAVES[1])
    e = np.abs(blur(a[0], 1, 5) - blur(b[0], 1, 5)).sum(-1) + 2 * np.abs(blur(a[0], 14, 60) - blur(b[0], 14, 60)).sum(-1) + .003
    y0, y1 = (int((.24 + TOP['fold'] + s * .165) * TOP['ay']) for s in (-1, 1)); e[y0:y1, X(-.2):X(.2)] *= .06
    m = _cut(e, X(-.36), X(.32)); near, far = blur(m, 1.5, 9)[..., None], blur(m, 25, 170)[..., None]
    low = [blur(k[0], 25, 170) for k in (a, b)]; col = lerp(a[0] - low[0], b[0] - low[1], near) + lerp(low[0], low[1], far)
    nor, rough = lerp(a[1], b[1], near), lerp(a[2], b[2], near)[..., 0]
    col = np.clip(col + 1.1 * (col - blur(col, 1.1, 1.4)), 0, 1)                                      # the scan is a little soft at this size
    col = _tone(col, WALNUT, 1.3, .55); rng = np.random.default_rng(8)
    pore = Image.new('L', (W, H)); d = ImageDraw.Draw(pore)
    for _ in range(26000):                                                                           # open pores, .1 by 2 to 6 mm
        x, y, l = rng.uniform(0, W), rng.uniform(0, H), rng.gamma(3, 2.6); d.line([(x, y), (x + l, y + rng.normal(0, .5))], fill=int(rng.uniform(30, 150)))
    p = blur(A(pore, 'f4') / 255, .45, .7) * np.clip(.55 + noise(H, W, 60, 4, 3, long=5), 0, 1); col *= 1 - .42 * p[..., None]
    col *= 1 + .06 * noise(H, W, 420, 3, 3, long=3)[..., None]                                       # leaves age unevenly
    r = .40 + (rough - rough.mean()) * .55 + .035 * noise(H, W, 260, 5, 4, long=2.5) + .16 * p         # oil, wiped on by hand
    marks = Image.new('L', (W, H)); d = ImageDraw.Draw(marks)
    for _ in range(70):                                                                             # hairline scratches from years of use
        x, y, t, l = rng.uniform(0, W), rng.uniform(0, H), rng.normal(0, .5), rng.uniform(20, 130)
        d.line([(x, y), (x + l * .5 * math.cos(t) + rng.normal(0, 2), y + l * .5 * math.sin(t)), (x + l * math.cos(t), y + l * math.sin(t))],
            fill=int(rng.uniform(40, 130)))
    m = A(marks, 'f4') / 255; r += m * .12; col *= 1 + m[..., None] * .10
    yy, xx = np.mgrid[0:H, 0:W].astype('f4'); q = np.hypot((xx - X(.52)) / TOP['ax'], (yy - 330) / TOP['ay'])          # where a cup once stood
    r += .07 * np.exp(-((q - .037) / .0016) ** 2) * np.clip(noise(H, W, 90, 11, 2) + .55, 0, 1)
    fold = lambda a: np.concatenate([a[:, :TOP['half']], a[:, TOP['half']:]], 0)
    pad = lambda a: np.pad(fold(a), [(0, 0), (0, 2048 - TOP['half'])] + [(0, 0)] * (a.ndim - 2), mode='edge')
    half = lambda a: cv2.resize(a, (1024, 1024), interpolation=cv2.INTER_AREA)
    _save('top_diff.png', pad(col)); _save('top_nor.png', pad(unit(nor * 2 - 1) * .5 + .5)); _save('top_rough.png', half(pad(r)))
LEAVES = ((1180, 60, False, False), (300, 200, True, False))       # row and column in the scan, turned over in x, in y

def _top():
    c, n, r = _once(['top_diff.png', 'top_nor.png', 'top_rough.png'], _top_maps)
    return pbr('library_top', color=c, normal=n, rough=r, bump=.7)

TILE = 1.45     # metres of veneer to one tile of the picture, the grain along u
def _tile_maps():
    d, r = (np.rot90(_read(tex('walnut_veneer', k))) for k in ('diff', 'rough'))
    _save('walnut_diff.png', _tone(d, WALNUT, 1.5, .5))
    r = r[..., 0]; r = .46 + (r - r.mean()) * .7 + .03 * noise(2048, 2048, 512, 2, 3)
    _save('walnut_rough.png', cv2.resize(r.copy(), (1024, 1024), interpolation=cv2.INTER_AREA))

def walnut(name='library_walnut', tint=(1, 1, 1)):
    c, r = _once(['walnut_diff.png', 'walnut_rough.png'], _tile_maps)
    return pbr(name, color=c, rough=r, tint=tint)


# ---- mesh --------------------------------------------------------------------------------------------------------------------------

def crease(pts, deg=40, closed=False):
    """Segments of an outline as (p0, p1, n0, n1, s0, s1): normals to the right of its direction, shared where it bends by less than deg."""
    p = A(pts, 'f8'); k = len(p) - (0 if closed else 1); q = np.roll(p, -1, 0)
    d = unit((q - p)[:k]); n = np.stack([d[:, 1], -d[:, 0]], 1); L = np.linalg.norm((q - p)[:k], axis=1); s = np.concatenate([[0], np.cumsum(L)])
    c = math.cos(math.radians(deg)); out = []
    for i in range(k):
        a, b = n[i], n[i]
        if (i or closed) and n[i] @ n[i - 1] > c: a = unit(n[i] + n[i - 1])
        j = (i + 1) % k
        if (i < k - 1 or closed) and n[i] @ n[j] > c: b = unit(n[i] + n[j])
        out.append((p[i], q[i], a, b, s[i], s[i + 1]))
    return out

def arc(cx, cy, r, a0, a1, n):
    return [(cx + r * math.cos(math.radians(lerp(a0, a1, i / n))), cy + r * math.sin(math.radians(lerp(a0, a1, i / n)))) for i in range(n + 1)]

class Geo:
    """Collects quads (corners, texture coordinates, normals, material) and makes one mesh of them. Winding follows the normals."""
    def __init__(self): self.q = []; self.M = np.eye(4); self.part = 0

    def add(self, P, UV, N, mat=0):
        P, UV, N = A(P, 'f8').reshape(-1, 4, 3), A(UV, 'f8').reshape(-1, 4, 2), A(N, 'f8').reshape(-1, 4, 3)
        P = P @ self.M[:3, :3].T + self.M[:3, 3]; N = unit(N @ np.linalg.inv(self.M[:3, :3]))
        g = np.cross(P[:, 2] - P[:, 0], P[:, 3] - P[:, 1]); f = (g * N.sum(1)).sum(1) < 0
        for a in (P, UV, N): a[f] = a[f][:, ::-1]
        self.q.append((P, UV, N, np.full(len(P), mat), np.full(len(P), self.part)))

    def new(self): self.part += 1; return self          # parts are not welded to each other

    def at(self, M=None): self.M = np.eye(4) if M is None else A(M, 'f8'); return self

    def grid(self, P, UV, N=None, mat=0, toward=None):
        P, UV = A(P, 'f8'), A(UV, 'f8')
        if N is None:
            N = unit(np.cross(np.gradient(P, axis=1), np.gradient(P, axis=0))); N = -N if toward is not None and (N @ A(toward, 'f8')).mean() < 0 else N
        k = lambda a: np.stack([a[:-1, :-1], a[:-1, 1:], a[1:, 1:], a[1:, :-1]], 2).reshape(-1, 4, a.shape[-1])
        self.add(k(P), k(UV), k(A(N)), mat)

    def lathe(self, outline, segs, uv, mat=0, deg=40, about='z', turn=(0, 360), skin=None):
        """Turns an outline of (radius, height), from its foot up the outside. uv(s, angle 0..1, r, z) -> (u, v); about: the axis, 'z' or '-y'."""
        t = np.radians(np.linspace(turn[0], turn[1], segs + 1)); c, s = np.cos(t), np.sin(t); L = np.linspace(0, 1, segs + 1)
        def put(r, z): return np.stack([r * c, r * s, np.full_like(c, z)], -1) if about == 'z' else np.stack([r * c, np.full_like(c, -z), r * s], -1)
        for p, q, n, m, s0, s1 in crease(outline, deg):
            if max(p[0], q[0]) < 1e-7: continue
            f = lambda pt, nn, ss: (put(pt[0], pt[1]), put(nn[0], nn[1]), np.stack([np.broadcast_to(x, c.shape) for x in uv(ss, L, pt[0], pt[1])], -1))
            a, b = f(p, n, s0), f(q, m, s1)
            self.grid(np.stack([a[0], b[0]]), np.stack([a[2], b[2]]), np.stack([a[1], b[1]]), mat)

    def extrude(self, outline, path, uv, mat=0, deg=40, closed=False, ends=None):
        """Draws an outline of (out, up) along a level path of (x, y) corners, mitred; out is to the right of the path. uv(s, run, i) -> (u, v)."""
        path = A(path, 'f8'); d = unit(np.diff(path, axis=0)); o = np.stack([d[:, 1], -d[:, 0]], 1)
        run = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))])
        m = [o[0]] + [(o[i - 1] + o[i]) / (1 + o[i - 1] @ o[i]) for i in range(1, len(o))] + [o[-1]]
        for i in range(len(o)):
            for p, q, n, k, s0, s1 in crease(outline, deg, closed):
                at = lambda j, pt: np.append(path[j] + m[j] * pt[0], pt[1])
                P = [at(i, p), at(i + 1, p), at(i + 1, q), at(i, q)]; nn = lambda v: np.append(o[i] * v[0], v[1])
                r = lambda j, pt: run[i] + (path[j] + m[j] * pt[0] - path[i]) @ d[i]
                self.add([P], [[uv(s0, r(i, p), i), uv(s0, r(i + 1, p), i), uv(s1, r(i + 1, q), i), uv(s1, r(i, q), i)]], [[nn(n), nn(n), nn(k), nn(k)]], mat)

    def box(self, lo, hi, uv, r=.0015, skip='', mat=0, round_=()):
        """A box with softened edges (one chamfer, shaded round). skip: faces nobody sees, of 'xXyYzZ' (small letters: the low side).
        uv(face axis, points) -> (u, v). round_: {axis pairs: radius} would be overkill; see extrude() for real roundings."""
        lo, hi = A(lo, 'f8'), A(hi, 'f8'); ext = hi - lo; r = min(r, *(ext / 2.02)); area = [ext[1] * ext[2], ext[0] * ext[2], ext[0] * ext[1]]
        faces = [(a, s) for a in range(3) for s in (0, 1) if 'xXyYzZ'[a * 2 + s] not in skip]
        def corner(sg, a):      # the corner toward signs sg, lying in the face with axis a
            return np.where(A(sg) > 0, hi, lo) - A(sg) * r * (np.arange(3) != a)
        for a, s in faces:
            b, c = [i for i in range(3) if i != a]; sg = np.zeros((4, 3)); sg[:, a] = 2 * s - 1; sg[:, b] = [-1, 1, 1, -1]; sg[:, c] = [-1, -1, 1, 1]
            P = A([corner(g, a) for g in sg]); n = np.zeros(3); n[a] = 2 * s - 1; self.add([P], [uv(a, P)], [[n] * 4], mat)
        for i, (a, s) in enumerate(faces):
            for b, t in faces[i + 1:]:
                if a == b: continue
                c = 3 - a - b; sg = np.zeros(3); sg[a], sg[b] = 2 * s - 1, 2 * t - 1; w = a if area[a] >= area[b] else b
                e = [sg + (np.arange(3) == c) * k for k in (-1, 1)]; na, nb = np.eye(3)[a] * sg[a], np.eye(3)[b] * sg[b]
                P = A([corner(e[0], a), corner(e[1], a), corner(e[1], b), corner(e[0], b)]); self.add([P], [uv(w, P)], [[na, na, nb, nb]], mat)
        for sx in (0, 1):
            for sy in (0, 1):
                for sz in (0, 1):
                    if any('xXyYzZ'[k * 2 + v] in skip for k, v in enumerate((sx, sy, sz))): continue
                    sg = A([sx, sy, sz]) * 2. - 1; P = A([corner(sg, k) for k in (0, 1, 2, 2)]); w = int(np.argmax(area))
                    self.add([P], [uv(w, P)], [[np.eye(3)[k] * sg[k] for k in (0, 1, 2, 2)]], mat)

    def board(self, lo, hi, grain, rng, r=.0015, skip='', mat=0, tile=TILE):
        """A box of wood: the grain along an axis ('x', 'y', 'z'), cut from its own place in the veneer."""
        g = 'xyz'.index(grain); ou, ov = rng.random(), rng.random(); c = (A(lo) + A(hi)) / 2
        def uv(a, P):
            P = P - c
            if a == g: b, d = [i for i in range(3) if i != g]; return np.stack([P[:, b] / tile * .3 + ou, P[:, d] / tile + ov], -1)
            o = 3 - a - g; return np.stack([P[:, g] / tile + ou, (P[:, o] + (hi[a] - lo[a]) * .5 * np.sign(o - a)) / tile + ov], -1)
        self.box(lo, hi, uv, r, skip, mat)

    def build(self, name, mats):
        P, UV, N, M, K = (np.concatenate([q[i] for q in self.q]) for i in range(5))
        key = np.concatenate([np.round(P * 2e4).astype('i8'), np.repeat(K[:, None, None], 4, 1).astype('i8')], -1).reshape(-1, 4)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True); inv = inv.reshape(-1, 4)
        # a quad with two corners in one place is a triangle
        keep = inv != np.roll(inv, -1, 1); ok = (keep.sum(1) >= 3) & (inv[:, 0] != inv[:, 2]) & (inv[:, 1] != inv[:, 3])
        V = P.reshape(-1, 3)[first]; UV, N, M, keep, inv = (a[ok] for a in (UV, N, M, keep, inv)); n = len(M); inv = inv[keep]
        size = keep.sum(1); start = np.concatenate([[0], np.cumsum(size)[:-1]])
        me = bpy.data.meshes.new(name)
        used, inv = np.unique(inv, return_inverse=True); V = V[used]; me.vertices.add(len(V)); me.vertices.foreach_set('co', V.astype('f4').ravel())
        me.loops.add(len(inv)); me.loops.foreach_set('vertex_index', inv.astype('i4'))
        me.polygons.add(n); me.polygons.foreach_set('loop_start', start.astype('i4')); me.polygons.foreach_set('material_index', M.astype('i4'))
        me.uv_layers.new(name='UVMap').data.foreach_set('uv', UV[keep].astype('f4').ravel())
        for m in mats: me.materials.append(m)
        me.update(calc_edges=True); me.polygons.foreach_set('use_smooth', np.ones(n, bool))
        me.normals_split_custom_set(N[keep].astype('f4')); me.update()
        if me.validate(verbose=bool(os.environ.get("LIBRARY_DEBUG"))): print('library:', name, 'had faulty faces')
        o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o)
        return o


# ---- books -------------------------------------------------------------------------------------------------------------------------

INK = dict(gilt='c9a55e', oldgilt='a98a52', black='1f1c1a', white='ece4d2', cream='dccda9', brown='4a2f1f', red='7a2a22', silver='b9b6ad')
CLOTHS = '5f2622 6f3128 2f4236 3e5140 28344b 384a63 76522f 8b673b ae8542 a37a35 d2c39e ddd0b0 7f8872 959b83 2c2927 383431 a05a3c 5d6873 4c3140 b3a68b 85472a 38585b 6e8390 6a6a44 9e7466 54483b 7b7466 443a4c'.split()
LEATHERS = '5a2a1c 6e3b22 7d4c2a 40241b 2e211c 58201c 2b3a30 27304a 8a5f38 4a3325'.split()

TITLES = '''The Lamplit Fen|Harrow and Thistle|A Grammar of Fog|The Tin Meridian|Vellum Coast|Notes on Slow Weather|The Marrowstone Letters|The Owl Ledger|Seven Barns|Ashlar and Rubble
The Hollow Ferry|Paper Herons|Saltmarsh Hours|On Mending Clocks|The Ninth Orchardist|Winter Arithmetic|Brasswort|Low Water at Orrin|A Kettle of Stars|The Quarry Letters
Thornfield Lane, Late|The Cooper's Atlas|Tallow and Ink|An Inland Sea-Book|The Bellmaker's Niece|Quiet Machinery|Oats, Peas, Rain|The Upper Meadow Papers|Birchlight|Plain Song for Rooks
The House at Vael Bridge|Wool Year|Candlemas Road|A Short Walk Under Ice|The Glass Allotment|Fernhollow|Loam and Lime|The Pilot of Hask|Eleven Lanterns|Sorrel Street
Dust on the Harmonium|The Marl Pit|Kestrel Weather|The Long Pantry|Moth Country|A Field Guide to Echoes|Tidewrack|Margins of Snow|The Clockwork Heath|Hemlock Row
The Beekeeper's Algebra|Northerly, Backing West|Of Hinges and Doors|Cinder Path|The Second Lighthouse|Stonecrop Weather|Under the Copper Beech|The Weaver's Tide|Pewter Morning|Rain on the Vestry
A Drawer of Maps|The Last Tram to Ollen|Yarrow Hythe|The Orrin Wall|Small Hours, Large Rooms|Peat Smoke|The Reluctant Surveyor|Bramble Court|Snowmelt Sonatas|A Lathe in Winter
Hours in a Cold Kitchen|Skerrin Paper Mill|Gorse and Granite|Letters to a Lock-Keeper|The Folded River|Alder and Ash|A Bench by the Weir|Linden Square|The Attic Barometer|The Fallow Year
The Violin Shed|Moor Gate|Three Winters in Tarn|The Kiln at Skerrin|Slate Roofs|Woodsmoke Essays|The Blue Enamel Jug|Evensong Junction|A History of Shelves|Half a League of Hedges
The Cartwright of Hask|Sparrowhythe|The Salt Stair|What the Bellows Said|Inkcap|Thaw at Ollen|The Museum of Rain|Old Copper Lane|The Wren Hypothesis|Cold Harbour Lights'''.replace('\n', '|').split('|')
ARTTITLES = 'Wood & Light|Northern Rooms|CLAY / KILN|Chairs, 1948-1971|The Printed Leaf|Stone Houses|LANDSCAPE / LINE|Hearths of the North|Early Radio|The Sea in Colour'.split('|')
AUTHORS = '''Orsel Vane|M. Tarrowby|Ilse Brandeck|T. H. Quillane|Edda Morrow-Lys|J. Fennimarsh|Ruth Oslaer|P. K. Dunnifer|Hanne Vestrel|Aldous Wray
C. Marchbeck|Nora Threlkin|Ivo Castellane|B. Hathersedge|Lena Quarne|S. Ormerby|Tobias Grell|A. V. Ruskett|Maud Pellering|Emil Straake
W. Loxborough|Ines Corvalle|D. R. Haxtable|Greta Solvang-Roe|F. Amblecote|Otto Lindqvarn|Vera Pascoyne|H. Brindlewood|Jonas Ekelbo|Clara Winthersby'''.replace('\n', '|').split('|')

def _catalogue():
    """The books on the shelves: what each is made of and how big it is (h, t thickness, d depth; metres)."""
    R = random.Random(11); T = TITLES[:]; R.shuffle(T); L = []; au = lambda: R.choice(AUTHORS)
    def put(kind, h, t, d, **k): L.append(dict(kind=kind, h=round(h, 4), t=round(t, 4), d=round(d, 4), id=len(L), seed=1000 + len(L), **k)); return L[-1]
    def series(kind, name, n, h, t, d, col, who=None, **k):
        for i in range(n):
            put(kind, h + R.uniform(-.0006, .0006), t * R.uniform(.82, 1.2), d, title=name, author=who or au(), no=i + 1, set=name, col=col[i % len(col)],
                **k)
    series('cloth', 'Collected Tales', 8, .196, .027, .132, ['8a7a5c'], 'Aldous Wray', ink='brown', look='set')
    series('leather', 'A Universal Repository', 7, .262, .046, .185, ['4b2a1d'], '', bands=5, look='set')
    series('paper', 'Wicket Library', 9, .181, .019, .110, ['a05a3c', '4f6470', '8c8450', '6d3b3a', '51634d', 'b08d4a', '54485a', '8a5a35', '46596b'],
        look='pocket')
    series('cloth', 'The Hedgerow Naturalist', 5, .222, .022, .150, ['4a5c49'], 'Nora Threlkin', ink='gilt', look='bands')
    for i in range(31):
        put('cloth', R.choice([.185, .192, .2, .205, .21, .22, .225, .235, .245, .255]) + R.uniform(-.003, .003), R.uniform(.016, .046), 0, title=T.pop(),
            author=au(), col=R.choice(CLOTHS), ink=R.choice(['gilt'] * 4 + ['oldgilt'] * 2 + ['black', 'white', 'brown']),
            look=R.choice(['plain', 'plain', 'rules', 'label', 'frame', 'block']))
    for i in range(13):
        put('leather', R.choice([.172, .19, .21, .225, .24, .265, .3]) + R.uniform(-.003, .003), R.uniform(.022, .058), 0, title=T.pop(), author=au(),
            col=R.choice(LEATHERS), bands=R.choice([4, 5, 5, 6]), look=R.choice(['label', 'label2', 'plain']))
    for i in range(24):
        put('jacket', R.choice([.198, .205, .21, .216, .222, .234, .24, .25]) + R.uniform(-.003, .003), R.uniform(.018, .044), 0, title=T.pop(), author=au(),
            col=R.choice(CLOTHS), col2=R.choice(CLOTHS), look=R.choice(['big', 'split', 'band', 'pale', 'frame', 'big', 'dark']))
    for i in range(20):
        put('paper', R.choice([.178, .181, .197, .198, .203, .21, .216]) + R.uniform(-.002, .002), R.uniform(.009, .034), 0, title=T.pop(), author=au(),
            col=R.choice(CLOTHS), col2=R.choice(CLOTHS), look=R.choice(['big', 'pale', 'frame', 'split', 'dark']))
    for i, t in enumerate(ARTTITLES[:8]):
        put('jacket' if i % 3 else 'cloth', R.uniform(.268, .322), R.uniform(.016, .036), 0, title=t, author=au(), col=R.choice(CLOTHS),
            col2=R.choice(CLOTHS), ink=R.choice(['white', 'black', 'gilt']), look='art')
    for b in L:
        if not b['d']: b['d'] = round(min(b['h'] * R.uniform(.64, .74), .25), 4)
    pick = lambda f, n: R.sample([b for b in L if f(b) and 'set' not in b], n)
    for b in pick(lambda b: b['kind'] == 'cloth' and .19 < b['h'] < .25 and b['t'] > .02, 6) + pick(lambda b: b['kind'] == 'leather' and b['h'] < .27,
        3) + pick(lambda b: b['kind'] == 'jacket' and b['look'] != 'art', 4) + pick(lambda b: b['kind'] == 'paper', 3) + pick(lambda b: b['look'] == 'art',
        2):
        b['cover'] = 720
    for b in pick(lambda b: b.get('cover') and b['kind'] != 'paper' and b['h'] < .25, 6): b['cover'] = 1150
    return L

class Sheet:
    """A surface being printed: rgb, height (m) and roughness, h x w metres at px pixels per metre; type is set at three times that size."""
    def __init__(self, w, h, px, seed):
        self.W, self.H, self.px = max(int(round(w * px)), 3), max(int(round(h * px)), 3), px; self.w, self.h = w, h; self.seed = seed
        self.rng = np.random.default_rng(seed)
        s = (self.H, self.W); self.rgb = np.zeros((*s, 3), 'f4'); self.z = np.zeros(s, 'f4'); self.r = np.full(s, .6, 'f4')
        y, x = np.mgrid[0:self.H, 0:self.W].astype('f4'); self.y, self.x = (y + .5) / px, (x + .5) / px      # metres from the top left
    def noise(self, mm, k=0, **kw): return noise(self.H, self.W, max(mm / 1000 * self.px, 1), self.seed * 31 + k, **kw)
    def draw(self, fn):
        """A mask drawn by fn(draw, s) in units of s pixels to the metre."""
        im = Image.new('L', (self.W * 3, self.H * 3)); fn(ImageDraw.Draw(im), self.px * 3)
        return A(im.resize((self.W, self.H), Image.LANCZOS), 'f4') / 255
    def type(self, text, f, size, at, turn=True, fit=None, track=0.):
        """A mask of a line of type: size (m, of the em), at (x, y) its middle; turn: read from top to bottom; fit: the longest it may be."""
        s = self.px * 3; F = font(f, size * s); L = F.getlength(text) + track * s * size * (len(text) - 1)
        if fit and L > fit * s: size *= fit * s / L; F = font(f, size * s)
        W, H = (self.H * 3, self.W * 3) if turn else (self.W * 3, self.H * 3); im = Image.new('L', (W, H)); d = ImageDraw.Draw(im)
        spaced(d, (at[1] * s, H - at[0] * s) if turn else (at[0] * s, at[1] * s), text, F, 255, track * s * size)
        if turn: im = im.transpose(Image.ROTATE_270)
        return A(im.resize((self.W, self.H), Image.LANCZOS), 'f4') / 255
    def ink(self, m, col, sink=0., rough=None, worn=.35, k=9):
        """Prints (or stamps, sink metres deep) a mask; worn: how much of it has rubbed off."""
        if worn: m = m * np.clip(1 - worn * (1 + 1.6 * self.noise(2.2, k)), 0, 1)
        self.rgb += (hexc(INK.get(col, col)) * (1 + .10 * self.noise(5, k + 1)[..., None]) - self.rgb) * m[..., None]; self.z -= sink * m
        if rough is not None: self.r += (rough - self.r) * m
    def band(self, y, t): return np.clip((t / 2 - np.abs(self.y - y)) * self.px + .5, 0, 1)

def _cloth(S, col, fade):
    c = hexc(col)
    warp, weft = (noise(S.H, S.W, 1, S.seed + k, 1, long=l) if l > 1 else noise(S.W, S.H, 1, S.seed + k, 1, long=7).T for k, l in ((1, 7), (2, 1)))
    t = .5 * (warp + weft) + .5 * S.noise(1.2, 3); S.rgb[:] = c * (1 + .13 * t[..., None] + .045 * S.noise(40, 4)[..., None]); S.z += t * .00012
    S.r[:] = .86 - .05 * t
    f = np.clip(fade * (.55 + .3 * S.noise(110, 5) + .35 * smooth(S.h, 0, S.y)), 0, .7)[..., None]
    g = S.rgb.mean(-1, keepdims=True); S.rgb = lerp(S.rgb, lerp(S.rgb, g, .45) * .75 + A([.27, .245, .195], 'f4'), f)

def _leather(S, col):
    c = hexc(col); g = np.abs(S.noise(1.6, 1, octaves=3)) ** .7; b = S.noise(26, 2)
    S.rgb[:] = c * (1.0 + .28 * (g - .4)[..., None] + .22 * b[..., None]); S.z += g * .00022; S.r[:] = .50 - .10 * g + .06 * b
    s = np.clip(S.noise(7, 3, octaves=5) - .42, 0, 1) * 1.7; S.rgb = lerp(S.rgb, S.rgb * 1.5 + .05, s[..., None]); S.r += .15 * s              # scuffs

def _paper(S, col, gloss=.5):
    S.rgb[:] = hexc(col) * (1 + .035 * S.noise(1.2, 1)[..., None] + .022 * S.noise(60, 2)[..., None]); S.r[:] = gloss + .08 * S.noise(14, 3)
    S.z += .00003 * S.noise(1.5, 4)

def _age(S, edge='b7a27e', amount=.7, joints=True, dirt=.22):
    """Head, tail and joints rub through to the board or paper beneath; dust and hands darken the rest."""
    n = .5 + S.noise(6, 6, octaves=5); y = np.minimum(S.y, S.h - S.y)
    m = np.clip(1.2 - y / (.0006 + .0042 * np.clip(n - .1, 0, 1.4) ** 2.2), 0, 1) * amount
    if joints:
        x = np.minimum(S.x, S.w - S.x)
        m = np.maximum(m, np.exp(-((x - .0042) / .0009) ** 2) * np.clip(.35 + .9 * noise(S.H, S.W, 34, S.seed + 77, 5, long=.4), 0, 1) * .34 * amount)
    S.rgb = lerp(S.rgb, hexc(edge) * (.9 + .2 * n[..., None]), np.clip(m, 0, 1)[..., None]); S.r = lerp(S.r, .85, m)
    d = 1 - dirt * np.clip(.35 + .5 * np.clip(S.noise(9, 7, octaves=5) - .25, 0, 1) * 2 + .3 * S.noise(50,
        8) + .7 * np.exp(-(S.h - S.y) / .02) + .4 * np.exp(-S.y / .006), 0, 1.4)
    S.rgb *= (d[..., None] * A([1, .985, .95], 'f4'))
    # the groove holds dust and shade
    if joints: x = np.minimum(S.x, S.w - S.x); S.rgb *= (1 - .45 * np.exp(-((x - .0022) / .0013) ** 2))[..., None]

def _device(d, s, x, y, r, kind):
    """A small ornament for a spine: a leaf, a rosette, a ring or a lozenge."""
    p = lambda a, k=1.: ((x + r * k * math.cos(a)) * s, (y + r * k * math.sin(a)) * s); f = 255
    if kind == 0: [d.polygon([p(a, .15), p(a + .35, .6), p(a, 1), p(a - .35, .6)], fill=f) for a in np.arange(8) * math.pi / 4]
    elif kind == 1:
        d.ellipse([(x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s], outline=f, width=max(int(r * s * .16), 1))
        d.ellipse([(x - r * .35) * s, (y - r * .35) * s, (x + r * .35) * s, (y + r * .35) * s], fill=f)
    elif kind == 2:
        d.polygon([p(math.pi / 2 * k, 1 if k % 2 else .6) for k in range(4)], outline=f, width=max(int(r * s * .16), 1))
        d.polygon([p(math.pi / 2 * k, .45 if k % 2 else .3) for k in range(4)], fill=f)
    else:
        for k in (-1, 1):
            d.polygon([(x * s, (y + r) * s), ((x + k * r * .75) * s, (y - r * .1) * s), ((x + k * .15 * r) * s, (y - r) * s), (x * s, (y - r * .1) * s)],
                fill=f)

def _wrap(text, n):
    ws = text.split(); L = ['']
    for w in ws:
        if L[-1] and len(L[-1]) + len(w) > n: L.append('')
        L[-1] = (L[-1] + ' ' + w).strip()
    return L

def _spine(b, px):
    """Draws one spine, grooves included."""
    t, h = b['t'], b['h']; w = _arc(b); S = Sheet(w, h, px, b['seed']); R = random.Random(b['seed']); k, look = b['kind'], b['look']; mid = w / 2
    body = w - .010
    em = min(max(body * .46, .0036), .013); ttl, who, col = b['title'], b['author'], b['col']; dv = R.randrange(4) if 'set' not in b else 1
    last = who.split()[-1].split('-')[0] if who else ''
    def stack(words, f, size, y, ink, **kw):         # lines of type across the spine
        for i, l in enumerate(words):
            S.ink(S.type(l, f, size, (mid, y + i * size * 1.12), False, body * .84, kw.get('track', 0)), ink, kw.get('sink', 0), kw.get('rough'),
                kw.get('worn', .3), k=20 + i)
    if k == 'cloth':
        _cloth(S, col, R.uniform(.05, .42)); ink = b['ink']; g = dict(sink=.00016, rough=.36 if 'gilt' in ink else .6, worn=R.uniform(.08, .36))
        f, fb = R.choice([('serif', 'serifb'), ('cal', 'calb'), ('free', 'freeb'), ('carl', 'carlb')])
        if look == 'set':
            for y in (.012, .014, h - .014, h - .012, .062, h - .05): S.ink(S.band(y, .0007), ink, **g)
            stack(['THE', 'COLLECTED', 'TALES'], fb, .0044, .024, ink, **g); stack(['ALDOUS', 'WRAY'], f, .0036, .048, ink, **g)
            stack([['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII'][b['no'] - 1]], fb, .007, h * .52, ink, **g)
            S.ink(S.draw(lambda d, s: _device(d, s, mid, h - .032, .0055, 3)), ink, **g)
        elif look == 'bands':
            S.ink(S.band(h * .2, h * .16), '26382b', worn=.12); [S.ink(S.band(y, .0009), ink, **g) for y in (h * .115, h * .285, h * .9, h * .905)]
            stack(['HEDGEROW', 'NATURALIST'], fb, .0046, h * .175, ink, **g); stack([str(b['no'])], fb, .008, h * .245, ink, **g)
            S.ink(S.draw(lambda d, s: _device(d, s, mid, h * .82, .006, 0)), ink, **g)
        elif look == 'art':
            S.ink(S.type(ttl, R.choice(['interb', 'sansb', 'calb']), min(body * .62, .017), (mid, h * .36), True, h * .55), ink, **g)
            S.ink(S.type(last, 'inter', min(body * .36, .008), (mid, h * .82), True, h * .2), ink, **g)
        else:
            if look == 'frame':
                S.ink(S.draw(lambda d, s: [d.rectangle([a * s, a * 1.5 * s, (w - a) * s, (h - a * 1.5) * s], outline=255, width=max(int(.0006 * s),
                    1)) for a in (.0065, .008)]), ink, **g)
            if look == 'rules':
                [S.ink(S.band(y, e), ink, **g) for y, e in ((.011, .0016), (.0135, .0005), (h - .0135, .0005), (h - .011, .0016), (h * .72, .0006))]
            if look == 'block':
                S.ink(S.band(h * .27, h * .3), R.choice(['2b2523', '5b211d', '24344a', '2e4034']), rough=.7, worn=.1)
                [S.ink(S.band(h * .27 + q * h * .143, .0006), ink, **g) for q in (-1, 1)]
            if look == 'label':
                y0, y1 = h * .12, h * (.56 if body < .024 else .34)
                S.ink(S.draw(lambda d, s: d.rectangle([.0065 * s, y0 * s, (w - .0065) * s, y1 * s], fill=255)),
                    R.choice(['ddcfa9', 'd2c294', '2a2321', '5d1f1b']), rough=.6, worn=.12, k=40)
                ink = 'brown' if S.rgb[int((y0 + .004) * px), S.W // 2].mean() > .5 else 'gilt'; g['sink'] = 0
                S.ink(S.draw(lambda d, s: d.rectangle([.0078 * s, (y0 + .0015) * s, (w - .0078) * s, (y1 - .0015) * s], outline=255, width=max(int(.0004 * s),
                    1))), ink, **g)
            W = _wrap(ttl.upper() if R.random() < .6 else ttl, max(8, len(max(ttl.split(), key=len))))
            e = min(em * .7, .0082, body * (1.35 if W[0].isupper() else 1.6) / max(map(len, W)))
            if e > .0056 and (look != 'label' or body >= .024):
                y = h * (.15 if look != 'block' else .19) + e
                stack(W, fb, e, y, ink, **g); stack([last], f, max(e * .8, .005), y + len(W) * e * 1.12 + .008, ink, **g)
                if R.random() < .6: S.ink(S.draw(lambda d, s: _device(d, s, mid, h * .86, min(body * .2, .006), dv)), ink, **g)
            else:
                S.ink(S.type(ttl.upper() if R.random() < .5 else ttl, fb, em, (mid, h * .34), True, h * (.40 if look == 'label' else .5), .06), ink, **g)
                S.ink(S.type(last if R.random() < .6 else who, f, em * .8, (mid, h * .78), True, h * .24, .04), ink, **g)
        _age(S, '9c8a6c', R.uniform(.45, .9))
    elif k == 'leather':
        _leather(S, col); n = b['bands']; ys = [h * (.115 + .765 * i / (n - 1)) if n > 1 else h / 2 for i in range(n)]
        ys = [h * .1 + (h * .8) * i / (n - 1) for i in range(n)]; g = dict(rough=.34, worn=R.uniform(.12, .42), sink=.0001)
        gold = R.choice(['gilt', 'oldgilt']) if look != 'set' else 'gilt'
        comp = [(a + b_) / 2 for a, b_ in zip(ys, ys[1:])]; ch = ys[1] - ys[0]
        rect = lambda y, q: S.draw(lambda d, s: d.rectangle([.004 * s, (y - q / 2) * s, (w - .004) * s, (y + q / 2) * s], fill=255))
        if look != 'plain':
            S.ink(rect(comp[0], ch - .006), R.choice(['6b1f1a', '1f1a18', '27382e']) if look != 'set' else '1d1917', rough=.42, worn=.1, k=50)
            if n > 4 and look != 'label':
                S.ink(rect(comp[2 if n > 5 else 1], ch - .006), R.choice(['27382e', '1f1a18', '4b1a18']) if look != 'set' else '5a1c17', rough=.42, worn=.1,
                    k=51)
        for y in ys:
            q = np.exp(-np.abs((S.y - y) / .0023) ** 3.); S.z += q * .0021
            S.rgb = lerp(S.rgb, S.rgb * 1.32 + .03, (q * np.clip(.5 + S.noise(5, 12), 0, 1))[..., None])
            S.rgb *= (1 - .35 * (np.exp(-((np.abs(S.y - y) - .0034) / .0011) ** 2)))[..., None]
            for q in (-.0046, .0046): S.ink(S.band(y + q, .0006), gold, **g)
        for y in (.006, .0075, h - .0075, h - .006): S.ink(S.band(y, .0006), gold, **g)
        W = _wrap(ttl.upper(), max(7, len(max(ttl.split(), key=len)))); e = min(.0082, body * 1.38 / max(map(len, W)), (ch - .006) / max(len(W), 1) / 1.1)
        stack(W, 'serifb', e, comp[0] - (len(W) - 1) * e * .56, gold, **g)
        if b.get('no'):
            stack([str(b['no'])], 'serifb', .010, comp[1], gold, **g)
            stack([['A-BEL', 'BEN-COR', 'COS-FEN', 'FER-HOL', 'HOM-MAR', 'MAS-ROT', 'ROU-ZYM'][b['no'] - 1]], 'serif', .0052, comp[1] + .012, gold, **g)
        elif look == 'label2': stack([last.upper()], 'serif', min(.0055, body * 1.35 / max(len(last), 1)), comp[2 if n > 5 else 1], gold, **g)
        for i, y in enumerate(comp[(2 if look in ('label2', 'set') else 1):]):
            if look != 'plain' or i % 2: S.ink(S.draw(lambda d, s: _device(d, s, mid, y, min(ch * .26, body * .24), dv)), gold, **g)
        _age(S, '9a6a42', R.uniform(.6, 1.)); S.rgb *= (1 - .30 * np.clip(S.noise(9, 14, long=.25) - .35, 0, 1))[..., None]
    else:
        pale = R.choice(['e0d6bf', 'd8cdb2', 'e6dfcf', 'd3c7a8', 'cfd0c2']); dark = '2b2826'; sans = R.random() < .55
        f, fb = R.choice([('sans', 'sansb'), ('inter', 'interb'), ('carl', 'carlb')] if sans else [('serif', 'serifb'), ('cal', 'calb'), ('serifi', 'serifb'),
            ('freei', 'freeb')])
        base = pale if look == 'pale' else dark if look == 'dark' else col; _paper(S, base, .46 if k == 'jacket' else .40)
        lum = lambda c: float(hexc(c) @ A([.3, .59, .11], 'f4')); on = lambda c: 'black' if lum(c) > .48 else 'white'
        ink = on(base); accent = col if look == 'pale' else (b.get('col2') if look == 'dark' else ink); wr = dict(worn=.10)
        up = ttl.upper() if R.random() < .55 else ttl
        if look == 'pocket':
            S.ink(S.band(h * .5, h * .50), 'ddd2b6', worn=.04)
            S.ink(S.type(['The Fell Road', 'Marsh Lights', 'A Tin Whistle', 'The Ostler\'s Boy', 'Green Glass', 'The Relief Signalman', 'Hob and Nettle',
                'Twelve Doors', 'Sea Coal'][b['no'] - 1], 'serifb', .0088, (mid, h * .46), True, h * .4), 'black', **wr)
            S.ink(S.type(who.upper(), 'carlb', .0055, (mid, h * .135), True, h * .2, .06), 'white', **wr)
            S.ink(S.draw(lambda d, s: _device(d, s, mid, h * .86, .0045, 1)), 'white', **wr)
            stack([str(140 + b['no'] * 7)], 'carl', .0046, h * .93, 'white', **wr)
        else:
            if look == 'split': S.ink(np.clip((S.y - h * (cut := R.uniform(.55, .74))) * px, 0, 1), b['col2'], worn=.03); a2 = on(b['col2'])
            if look == 'band': c0 = R.uniform(.2, .4); S.ink(S.band(h * c0, h * .26), pale, worn=.03)
            if look == 'frame':
                S.ink(S.draw(lambda d, s: d.rectangle([.007 * s, .008 * s, (w - .007) * s, (h - .008) * s], outline=255, width=max(int(.0009 * s), 1))), ink,
                    **wr)
            if look == 'art' or (look == 'big' and R.random() < .5): em = min(body * .66, .021)
            y = h * (c0 if look == 'band' else .33)
            S.ink(S.type(up, fb, em * (1.0 if look == 'big' else .92), (mid, y), True, h * (.25 if look == 'band' else .5), .02),
                'black' if look == 'band' else accent if look in ('pale', 'dark') and R.random() < .6 else ink, **wr)
            S.ink(S.type(who, f, em * .62, (mid, h * .76), True, h * .26, .02), a2 if look == 'split' else ink, **wr)
            if R.random() < .75:
                S.ink(S.draw(lambda d, s: _device(d, s, mid, h * .93, min(body * .17, .0045), dv)),
                    a2 if look == 'split' else ink if look != 'pale' else accent, **wr)
        if k == 'paper':                                                                         # read: the spine is cracked
            for i in range(R.randrange(1, 5)):
                x = mid + R.uniform(-.36, .36) * body
                q = np.exp(-((S.x - x - .0004 * S.noise(20, 60 + i)) / .00035) ** 2) * np.clip(.55 + S.noise(30, 70 + i), 0, 1)
                S.rgb = lerp(S.rgb, hexc('d9cfbb'), (.6 * q)[..., None]); S.z -= .0002 * q
        # sun
        f = np.clip(R.uniform(.05, .4) * (.7 + .3 * S.noise(110, 15)), 0, .5)[..., None]; g = S.rgb.mean(-1, keepdims=True)
        S.rgb = lerp(S.rgb, lerp(S.rgb, g, .35) * .78 + A([.20, .185, .135], 'f4'), f)
        _age(S, 'e3dac6', R.uniform(.35, .75) * (1. if k == 'jacket' else .8), joints=k == 'jacket', dirt=.16)
    return S

def _side(b, w, px, whole=False):
    """The cover: a strip of it beside the spine, or all of it."""
    S = Sheet(w, b['h'], px, b['seed'] + (500 if whole else 300)); R = random.Random(b['seed'] + 3); k, h, look = b['kind'], b['h'], b['look']; mid = w / 2
    if k == 'cloth': _cloth(S, b['col'], .06)
    elif k == 'leather':
        _leather(S, b['col'])
        if whole and R.random() < .6:                                                              # quarter leather: paper boards, leather corners
            P = Sheet(w, h, px, b['seed'] + 9); _paper(P, R.choice(['6b5a44', '4d5548', '6a4438', '57504a']), .7); m = P.noise(9, 1, octaves=5)
            P.rgb *= (1 + .5 * np.sin(m * 14))[..., None] * .5 + .5
            q = np.clip((S.x - w * .2) * px, 0, 1) * np.clip((w - S.x + np.minimum(S.y, h - S.y) - .034) * px, 0, 1); S.rgb = lerp(S.rgb, P.rgb, q[..., None])
            S.r = lerp(S.r, P.r, q); S.ink(np.exp(-((S.x - w * .2) * px / 1.) ** 2), 'oldgilt', worn=.5)
    else: _paper(S, 'ded3ba' if look == 'pale' else '2b2826' if look == 'dark' else 'ddd2b6' if look == 'pocket' else b['col'], .45)
    if whole:
        light = S.rgb.mean() > .48; f = R.choice(['serifb', 'calb', 'interb', 'freeb']); W = _wrap(b['title'], 11)
        if k == 'cloth' and R.random() < .7:
            S.ink(S.draw(lambda d, s: (d.rectangle([.012 * s, .012 * s, (w - .012) * s, (h - .012) * s], outline=255, width=max(int(.0006 * s), 1)),
                _device(d, s, mid, h * .42, .016, R.randrange(4)))), b.get('ink', 'gilt'), sink=.0002, rough=.4, worn=.35)
        elif k in ('jacket', 'paper'):
            if R.random() < .7:
                c = R.choice(['b0863f', '7a3a2a', '3c5560', 'd8c79c']); y = h * R.uniform(.55, .7); r = w * R.uniform(.2, .34)
                S.ink(S.draw(lambda d, s: d.ellipse([(mid - r) * s, (y - r) * s, (mid + r) * s, (y + r) * s], fill=255)), c, worn=.05)
            e = min(w * .125, w * 1.5 / max(map(len, W)));
            for i, l in enumerate(W): S.ink(S.type(l, f, e, (mid, h * .13 + i * e * 1.1), False, w * .86), 'black' if light else 'white', worn=.06, k=80 + i)
            S.ink(S.type(b['author'], 'carl', w * .06, (mid, h * .93), False, w * .8), 'black' if light else 'white', worn=.06)
    edge = dict(cloth='9c8a6c', leather='9a6a42').get(k, 'e3dac6'); n = .5 + S.noise(5, 6)
    e = np.minimum(np.minimum(S.y, h - S.y), (w - S.x) if whole else 1.)
    if whole: e = np.minimum(e, np.hypot(np.minimum(S.y, h - S.y), w - S.x) * .55)                    # corners are knocked most
    m = np.clip(1.2 - e / (.0008 + .0026 * np.clip(n, 0, 1.4)), 0, 1) * .7; S.rgb = lerp(S.rgb, hexc(edge) * (.9 + .2 * n[..., None]), m[..., None])
    S.r = lerp(S.r, .85, m); S.rgb *= (1 - .16 * np.clip(.3 + S.noise(40, 7), 0, 1))[..., None]
    return S

def _pages(i, px):
    """The edges of the leaves: 6 cm of them, 25 cm long. 0 white, 1 cream, 2 browned, 3 stained red."""
    S = Sheet(.06, .25, px, 60 + i); c = ['ddd2b8', 'cfbf9b', 'b59d74', '7a3b30'][i]
    n = noise(S.W, S.H, 1.6, 70 + i, 2, long=60).T; m = noise(S.W, S.H, 9, 80 + i, 3, long=30).T
    S.rgb[:] = hexc(c) * (1 + .20 * n + .10 * m)[..., None] * (1 + .06 * S.noise(30, 2))[..., None]; S.z += .00025 * n; S.r[:] = .9
    S.rgb *= (1 - .3 * np.clip(S.noise(14, 5) - .3, 0, 1))[..., None]
    return S

STRIP = .009
def _arc(b): return b['t'] * (1. if b['kind'] == 'paper' else 1.10) + (0 if b['kind'] == 'paper' else .009)      # the spine laid flat, with its grooves

_books = None
def books_atlas(px=None):
    """The picture all books share. Returns (catalogue, places in the picture): places[(kind, id)] = (x, y, w, h) in pixels; kind: spine, side, cover, page."""
    global _books
    if _books: return _books
    L = _catalogue(); N = 2048; pad = 3
    def pack(px):
        it = [(b['h'], _arc(b), 'spine', b['id'], px) for b in L] + [(b['h'], STRIP, 'side', b['id'], px) for b in L] + [(b['h'], b['d'], 'cover', b['id'],
            min(b['cover'], px)) for b in L if b.get('cover')] + [(.25, .06, 'page', i, min(1300, px)) for i in range(4)]
        it = sorted([(int(round(h * p)), max(int(round(w * p)), 3), k, i, p) for h, w, k, i, p in it], key=lambda q: (-q[0], q[2], q[3])); out = {}; rows = []
        for h, w, k, i, p in it:                    # the tallest first, in rows; into the first row that still has room
            for r in rows:
                if r[2] + w + 2 * pad <= N: break
            else:
                y = rows[-1][0] + rows[-1][1] if rows else 0
                if y + h + 2 * pad > N: return None
                r = [y, h + 2 * pad, 0]; rows.append(r)
            out[k, i] = (r[2] + pad, r[0] + pad, w, h, p); r[2] += w + 2 * pad
        return out
    lo, hi = 700, 3000
    while hi - lo > 4: m = (lo + hi) // 2; lo, hi = (m, hi) if pack(m) else (lo, m)
    at = pack(lo)
    def make():
        rgb = np.zeros((N, N, 3), 'f4') + .2; z = np.zeros((N, N), 'f4'); r = np.full((N, N), .7, 'f4')
        nor = np.zeros((N, N, 3), 'f4') + A([.5, .5, 1], 'f4')
        for (k, i), (x, y, w, h, p) in at.items():
            b = L[i] if k != 'page' else None
            S = _spine(b, p) if k == 'spine' else _side(b, STRIP, p) if k == 'side' else _side(b, b['d'], p, True) if k == 'cover' else _pages(i, p)
            f = lambda a: cv2.copyMakeBorder(cv2.resize(a, (w, h)) if a.shape[:2] != (h, w) else a, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
            s = np.s_[y - pad:y + h + pad, x - pad:x + w + pad]
            rgb[s] = f(S.rgb); r[s] = f(S.r); nor[s] = f(normals(S.z, p))
        _save('books_diff.png', rgb); _save('books_nor.png', nor); _save('books_rough.png', cv2.resize(r, (1024, 1024), interpolation=cv2.INTER_AREA))
    _once(['books_diff.png', 'books_nor.png', 'books_rough.png'], make)
    _books = L, {k: v[:4] for k, v in at.items()}, lo
    return _books

def books_material():
    books_atlas(); return pbr('library_books', color=_path('books_diff.png'), normal=_path('books_nor.png'), rough=_path('books_rough.png'))


# ---- records -----------------------------------------------------------------------------------------------------------------------

LP = .315                                          # a sleeve
ACTS = '''Slow Rooms|The Wexley Strings|Orla Fenwick Trio|Hollow Pines|Night Ferry Quartet|Maren Holt|Ensemble Ostervald|Tarn & Daughter|The Low Beams|Ivo Castellane|Greta Solvang|Paper Tigers of Ollen
Quiet Division|The Hask Pilots|Linnet Row|Amble & Quill|Seven Barns|The Velvet Ditch|Copper Kettle Band|Dorian Vale|Ruth Oslaer|The Marl Brothers|North Weir|Lantern Club|Eskil Brandt|The Attic Hours'''.replace('\n', '|').split('|')
ALBUMS = '''Low Sun|Grey Water Suites|Half Past Blue|Songs for the Long Valley|North Harbour|Upstairs, Sunday|Suites for Low Strings|Woodsmoke|Tidal Arithmetic|Late Trams|The Orchard Tapes|Plain Weather|Kitchen Radio
A Room Above the River|Snow on the Lines|Everything Leans|Birchlight|Two Lamps|The Long Way to Orrin|Soft Machinery of Rain|Copper Moon|Evenings, Vol. 2|Live at the Kiln|Harbour Lights Out|Third Floor, Rear|Lull'''.replace('\n', '|').split('|')
LPCOLS = 'e8e0cc e3d9c0 ddd0b2 efe8d8 d9cba8 e6e1d4 cfc3a4 1e1c1b 232120 2b2725 191a1e 2a2320 c9b994 7a2a24 9a3a28 a8552e c0833a b99444 4a5a3e 2f4538 2a3a55 3f5a78 6a87a0 54395a 7b4a5a 8d7a5c 5c4632 6e6a5e 9aa08c b0a48e 3a5c60 c46a3c'.split()

def _paint(im, n, long, seed, wide=(3, 9), along=0., spread=.25, vary=.05):
    """Repaints a picture in brush strokes: n of them, `long` pixels, along an angle."""
    rng = np.random.default_rng(seed); H, W = im.shape[:2]; out = Image.fromarray((np.clip(im, 0, 1) * 255).astype('u1')); d = ImageDraw.Draw(out)
    for i in range(n):
        x, y = rng.uniform(0, W - 1), rng.uniform(0, H - 1); a = along + rng.normal(0, spread); l = long * rng.uniform(.4, 1.3) * (1.6 - i / n)
        w = rng.uniform(*wide) * (1.7 - i / n)
        c = np.clip(im[int(y), int(x)] * (1 + rng.normal(0, vary)) + rng.normal(0, vary * .25, 3), 0, 1); dx, dy = l / 2 * math.cos(a), l / 2 * math.sin(a)
        d.line([(x - dx, y - dy), (x, y + rng.normal(0, 1.5)), (x + dx, y + dy)], fill=tuple(int(v * 255) for v in c), width=max(int(w), 1), joint='curve')
    a = A(out, 'f4') / 255; g = noise(H, W, 5, seed + 1, 2, long=5); return np.clip(a * (1 + .05 * g[..., None]), 0, 1)

def _covers():
    """Eight sleeves, 1024 pixels square: a dusk, a bill in type, a valley, half circles, contour lines, a window's light, a sea, a plain series cover."""
    N = 1024; Y, X = np.mgrid[0:N, 0:N].astype('f4') / N; out = []; H = hexc
    def ramp(stops, t): k = [s[0] for s in stops]; return np.stack([np.interp(t, k, [H(s[1])[c] for s in stops]) for c in range(3)], -1).astype('f4')
    def text(a, items):
        im = Image.fromarray((np.clip(a, 0, 1) * 255).astype('u1')); d = ImageDraw.Draw(im)
        for t, f, size, x, y, c, *k in items:
            spaced(d, (x * N, y * N), t, font(f, size * N), tuple(int(v * 255) for v in H(c)), (k[1] if len(k) > 1 else 0) * size * N, k[0] if k else 'lm')
        return A(im, 'f4') / 255
    disc = lambda x, y, r, s=1.2: np.clip((r - np.hypot(X - x, Y - y)) * N / s + .5, 0, 1)[..., None]
    a = ramp([(0, 'dd9350'), (.3, 'c26a48'), (.52, '8e3b46'), (.72, '5d3853'), (1, '274766')], np.clip(X * .55 + Y * .62 - .06, 0, 1))
    a = lerp(a, H('f2e7cd'), disc(.635, .385, .2))
    out.append(text(a, [('Evening', 'interb', .112, .08, .795, 'f3e8d2'), ('Slow Rooms', 'inter', .058, .083, .89, 'f3e8d2')]))
    a = np.zeros((N, N, 3), 'f4') + H('c4923e'); a[int(.66 * N):] = H('26221f')
    it = [(w, 'interx', .262, .045, y, '26221f') for w, y in (('NORTH', .17), ('HAR', .385))] + [('BOUR', 'interx', .262, .275, .555, '8d2f22')]
    out.append(text(a, it + [('Night Ferry Quartet', 'interb', .056, .05, .75, 'e9dcc0'), ('piano  bass  drums  vibraphone', 'inter', .032, .05, .815,
        'c4923e'), ('recorded in one night, at the old ice house', 'inter', .024, .05, .93, 'a99c84'), ('stereo', 'interb', .03, .95, .93, 'e9dcc0', 'rm')]))
    a = ramp([(0, '31445a'), (.3, '6d7480'), (.46, 'c79a78'), (.56, 'e0b98c'), (1, 'e0b98c')], Y); a = lerp(a, H('f1dfc0'), disc(.3, .27, .052, 3))
    hill = ['8f7f80', '6c6a70', '4b5557', '344542', '26332c', '1c241d']
    for i, c in enumerate(hill):
        line = .5 + i * .085 + .055 * noise(1, N, 420 / (1 + i * .45), 40 + i, 5)[0] * (1.5 - i * .15); m = np.clip((Y - line[None]) * N / 2, 0, 1)[..., None]
        f = np.exp(-np.clip(Y - line[None], 0, 1) / .05)[..., None]; a = lerp(a, H(c) * (1 + .15 * f) + .05 * (1 - f) * (1 - i / 6), m)
    a = _paint(a, 9000, 46, 3, (4, 12), .05, .3, .06); a = np.clip(a, 0, 1)
    out.append(text(a, [('Hollow Pines', 'cali', .092, .5, .085, 'f0e2c8', 'mm'), ('Songs for the Long Valley', 'cal', .040, .5, .945, 'd8c9a8', 'mm', .04)]))
    a = np.zeros((N, N, 3), 'f4') + H('e4d8bd'); cs = ['b5502c', 'd19a3e', '33565a', '2a2724', '8c3324', '7d8a68', 'd8b98a', '49405a']; q = .235
    rr = random.Random(5)
    for j in range(3):
        for i in range(4):
            x0, y0 = .03 + i * q, .03 + j * q; k = rr.randrange(4); m = ((X >= x0) & (X < x0 + q) & (Y >= y0) & (Y < y0 + q)).astype('f4')[..., None]
            c1, c2 = rr.sample(cs, 2); a = lerp(a, H(c1), m); cx, cy = [(x0, y0), (x0 + q, y0), (x0 + q, y0 + q), (x0, y0 + q)][k]
            a = lerp(a, H(c2), disc(cx, cy, q) * m); a = lerp(a, H('e4d8bd') if rr.random() < .6 else H(c1), disc(cx, cy, q * .5) * m)
    a *= (1 + .05 * noise(N, N, 3, 77, 2))[..., None]
    out.append(text(a, [('orla fenwick trio', 'interb', .066, .03, .80, '2a2724'), ('half past blue', 'interl', .066, .03, .875, '9a3f26'), ('mono / stereo',
        'inter', .024, .97, .955, '2a2724', 'rm')]))
    f = noise(N, N, 430, 21, 4, gain=.36); g = np.abs((f * 13) % 1 - .5); gr = np.hypot(*np.gradient(f * 13)) + 1e-4
    m = np.clip(1.4 - (.5 - g) / gr / 1.1, 0, 1); fade = np.clip(1.25 - np.hypot(X - .52, Y - .46) * 2.3, 0, 1)
    a = H('17171a') + (H('d9d0ba') - H('17171a')) * (m * fade)[..., None]
    out.append(text(a, [('TIDAL ARITHMETIC', 'interl', .038, .5, .915, 'd9d0ba', 'mm', .28), ('Quiet Division', 'inter', .024, .5, .957, '8f887a', 'mm',
        .1)]))
    a = H('6d5a47') * (.55 + .35 * (1 - X)[..., None] * (1 - .4 * Y)[..., None]); s = np.zeros((N, N), 'f4')
    for i in range(2):
        for j in range(3):
            u = X - .26 * Y
            s = np.maximum(s, smooth(0, .02, u - (.235 + i * .175)) * (1 - smooth(0, .02, u - (.39 + i * .175))) * smooth(0, .022,
                Y + .12 * X - (.225 + j * .165)) * (1 - smooth(0, .022, Y + .12 * X - (.37 + j * .165))))
    s *= .85 + .35 * noise(N, N, 160, 9, 4); a = a + s[..., None] * A([.62, .43, .22], 'f4'); m = smooth(.79, .795, Y)[..., None]; a = lerp(a, a * .42, m)
    ch = np.zeros((N, N), 'f4')
    im = Image.new('L', (N, N)); d = ImageDraw.Draw(im)
    [d.line(v, fill=255, width=w) for v, w in (([(700, 540), (712, 960)], 15), ([(850, 540), (842, 960)], 15), ([(690, 745), (860, 745)], 24),
        ([(700, 560), (850, 560)], 22), ([(698, 625), (852, 625)], 14), ([(735, 745), (728, 900)], 11), ([(822, 745), (826, 900)], 11))]
    a = lerp(a, H('1c1512'), (blur(A(im, 'f4') / 255, 1.6) * .96)[..., None]); a = a * (1 + .10 * noise(N, N, 2, 12, 2)[..., None])
    out.append(text(a, [('Maren Holt', 'freei', .082, .06, .10, 'e8d8ba'), ('Upstairs, Sunday', 'free', .042, .064, .17, 'cdb994')]))
    a = ramp([(0, 'b9b3a4'), (.25, 'c9b9a0'), (.41, 'd9b48c'), (.425, '6b7a7c'), (.6, '4a6168'), (1, '22363f')], Y)
    w = noise(N, N, 26, 31, 4, long=9) * np.clip((Y - .42) * 3, 0, 1); a = a + (w * .16)[..., None] * A([1, 1.02, 1.0], 'f4')
    gl = np.exp(-((X - .66) / .06) ** 2) * (Y > .425) * np.clip(noise(N, N, 9, 33, 2, long=12) + .1, 0, 1)
    a = a + gl[..., None] * A([.55, .40, .24], 'f4') * 1.3
    a = _paint(a, 8000, 60, 6, (3, 10), 0., .07, .045); im = Image.new('L', (N, N)); d = ImageDraw.Draw(im)
    d.polygon([(318, 432), (392, 432), (380, 448), (330, 448)], fill=255); d.line([(352, 432), (352, 350)], fill=255, width=4)
    d.polygon([(356, 352), (356, 424), (390, 424)], fill=190); a = lerp(a, H('2c2a2a'), (blur(A(im, 'f4') / 255, .8))[..., None])
    out.append(text(a, [('GREY WATER SUITES', 'calb', .058, .5, .10, '3a3632', 'mm', .12), ('The Wexley Strings', 'cali', .046, .5, .162, '3a3632', 'mm')]))
    a = np.zeros((N, N, 3), 'f4') + H('dccfae'); im = Image.new('L', (N * 2, N * 2)); d = ImageDraw.Draw(im)
    [d.rectangle([k * 2, k * 2, (N - k) * 2, (N - k) * 2], outline=255, width=w) for k, w in ((52, 7), (64, 2), (74, 2))]
    for sx in (0, 1):
        for sy in (0, 1): _device(d, 2 * N, .5 + (sx - .5) * .74, .5 + (sy - .5) * .74, .035, 0)
    _device(d, 2 * N, .5, .60, .075, 0); _device(d, 2 * N, .5, .60, .11, 1)
    a = lerp(a, H('5b2a20'), (A(im.resize((N, N), Image.LANCZOS), 'f4') / 255)[..., None]); a *= (1 + .035 * noise(N, N, 3, 88, 2, long=3))[..., None]
    out.append(text(a, [('SUITES', 'calb', .105, .5, .22, '3a241b', 'mm', .14), ('FOR LOW STRINGS', 'cal', .054, .5, .315, '3a241b', 'mm', .14),
        ('ENSEMBLE OSTERVALD', 'cal', .034, .5, .80, '5b2a20', 'mm', .14), ('No. 14', 'cali', .036, .5, .86, '3a241b', 'mm')]))
    return out

def _wear(a, seed, dark):
    """Years in a rack: the disc rubs a ring through the print, edges and corners go white, the paper yellows."""
    N = len(a); Y, X = np.mgrid[0:N, 0:N].astype('f4') / N; n = noise(N, N, 60, seed, 5); q = np.hypot(X - .5 - .004, Y - .5 + .003)
    ring = np.exp(-((q - .475) / .007) ** 2) * np.clip(.35 + n, 0, 1) * .34 + np.exp(-((q - .16) / .006) ** 2) * np.clip(n, 0, 1) * .12
    e = np.minimum(np.minimum(X, 1 - X), np.minimum(Y, 1 - Y)); c = np.hypot(np.minimum(X, 1 - X), np.minimum(Y, 1 - Y))
    m = np.clip(1.1 - e / (.0015 + .010 * np.clip(.5 + n, 0, 1.3) ** 2), 0, 1) * .75; m = np.maximum(m, np.clip(1 - c / (.02 + .02 * n), 0, 1) * .8)
    rub = np.clip(noise(N, N, 16, seed + 1, 5) - .5, 0, 1) * .8; a = lerp(a, hexc('d8cbb0'), np.clip(ring + m + rub * .5, 0, .9)[..., None])
    a = lerp(a, a * A([1.0, .965, .88], 'f4'), .8)
    return a * (1 - .10 * np.clip(.4 + noise(N, N, 180, seed + 2, 3), 0, 1))[..., None]

SPINES = 512
def records_atlas():
    """The picture all records share, 2048 square: eight covers of 512 in its upper half, 512 spines of 8 x 512 below. Paths of colour and roughness."""
    def make():
        im = np.zeros((2048, 2048, 3), 'f4'); r = np.full((2048, 2048), .62, 'f4')
        for i, a in enumerate(_covers()):
            im[i // 4 * 512:i // 4 * 512 + 512, i % 4 * 512:i % 4 * 512 + 512] = cv2.resize(_wear(a, 300 + i * 7, i in (4,)), (512, 512),
                interpolation=cv2.INTER_AREA)
        R = random.Random(4); s = 4
        for i in range(SPINES):
            c = hexc(R.choice(LPCOLS)); w = Image.new('RGB', (512 * s, 8 * s), tuple(int(v * 255) for v in c)); d = ImageDraw.Draw(w)
            on = '1f1c1a' if c @ A([.3, .59, .11], 'f4') > .42 else R.choice(['e6dcc6', 'e6dcc6', 'c9a55e', 'd8b070'])
            act, alb = R.choice(ACTS), R.choice(ALBUMS); no = f"{R.choice(['CRK', 'LS', 'OV', 'NF', 'HB', 'QD'])} {R.randrange(100, 9900)}"
            F = font(R.choice(['sansb', 'interb', 'carlb', 'serifb', 'inter']), (5.6 + R.random() * .9) * s); up = R.random() < .6
            f = lambda t: t.upper() if up else t; col = tuple(int(v * 255) for v in hexc(on)); y = 4 * s
            if R.random() < .15: d.rectangle([0, 0, R.uniform(20, 90) * s, 8 * s], fill=tuple(int(v * 255) for v in hexc(R.choice(LPCOLS))))
            k = R.random(); d.text((R.uniform(16, 34) * s, y), f(act), font=F, fill=col, anchor='lm')
            d.text((R.uniform(200, 262) * s, y), alb if k < .7 else f(alb), font=F, fill=col, anchor='lm')
            d.text((R.uniform(486, 500) * s, y), no, font=font('sans', 5 * s), fill=col, anchor='rm')
            a = A(w.resize((512, 8), Image.LANCZOS).transpose(Image.ROTATE_270), 'f4') / 255; n = noise(512, 8, 22, 900 + i, 5); e = np.zeros((512, 8), 'f4')
            e[:, [0, -1]] = .30 * np.clip(.45 + n[:, [0, -1]], 0, 1); y = np.arange(512)[:, None] / 512
            e = np.maximum(e, np.clip(1 - np.minimum(y, 1 - y) / (.004 + .02 * np.clip(.4 + n, 0, 1)), 0, 1) * .7)
            e = np.maximum(e, np.clip(n - .5, 0, 1) * .9)
            a = lerp(a, hexc('d2c5a8'), e[..., None]) * A([1, .97, .90], 'f4') * (1 - .12 * np.clip(.4 + n, 0, 1))[..., None]
            im[1024 + i // 256 * 512:1536 + i // 256 * 512, i % 256 * 8:i % 256 * 8 + 8] = a
        r += .10 * noise(2048, 2048, 60, 6, 4); _save('records_diff.png', im)
        _save('records_rough.png', cv2.resize(r, (512, 512), interpolation=cv2.INTER_AREA))
    return _once(['records_diff.png', 'records_rough.png'], make)

def records_material(): c, r = records_atlas(); return pbr('library_records', color=c, rough=r)

def _cover_uv(i, u, v): i %= 8; return ((i % 4 + lerp(.004, .996, u)) / 4, 1 - (i // 4 + lerp(.996, .004, v)) / 4)
def _lp_uv(i, u, v): i %= SPINES; return ((i % 256 * 8 + lerp(.6, 7.4, u)) / 2048, 1 - (1024 + i // 256 * 512 + lerp(511, 1, v)) / 2048)

def sleeves():
    """The eight covers as one picture (the upper half of the records' picture) and where each lies in it: [(u0, v0, u1, v1)]."""
    records_atlas(); return _path('records_diff.png'), [(*_cover_uv(i, 0, 0), *_cover_uv(i, 1, 1)) for i in range(8)]


# ---- books and records as things ---------------------------------------------------------------------------------------------------

def _cell(kind, i):
    x, y, w, h = books_atlas()[1][kind, i]
    return lambda a, b: ((x + .3 + a * (w - .6)) / 2048, 1 - (y + .3 + (1 - b) * (h - .6)) / 2048)

def _bulge(b): return 0. if b['kind'] == 'paper' else min(.0015 + .11 * b['t'], .0065) + .003     # how far the boards lie behind the spine's front

def _book(G, b, M=None, left=None, right=None, top=True, bottom=False, fore=False, segs=6, mat=0):
    """A book standing on z = 0: x 0..t, its spine at y = 0 toward -y, d deep. left / right: the covers, None where a neighbour hides them,
    'full', or (dy, hz): a neighbour stands before it, but only behind dy and below hz. top, bottom: the ends with their pages; fore: the fore edge."""
    if M is not None: G.at(M)
    G.new(); t, h, d = b['t'], b['h'], b['d']; soft = b['kind'] == 'paper'; yb = _bulge(b); sp, sd = _cell('spine', b['id']), _cell('side', b['id'])
    pg = _cell('page', [1, 0, 1, 2, 0, 1, 3, 2, 1, 1][b['seed'] % 10] if not soft else 1 + b['seed'] % 2)
    page = lambda x, y: pg(min(x / .06, 1), min(y / .25, 1))
    if soft: out, ys = [(0, .0016), (.0011, 0), (t - .0011, 0), (t, .0016)], .0016
    else:
        ys = yb + .0035
        q = [(.0004 + (t - .0008) * (.5 - .5 * math.cos(math.pi * (i / segs * .8 + .1)) / math.cos(math.pi * .1)), 0) for i in range(segs + 1)]
        q = [(x, (yb - .002) * (abs(x / t * 2 - 1) ** 2.2)) for x, _ in q]
        out = [(0, ys), (.0014, yb + .0012), *q, (t - .0014, yb + .0012), (t, ys)]
    cr = crease(out, 62); L = cr[-1][5]
    P, U, N = [], [], []
    for p, q, n, m, s0, s1 in cr:
        P.append([(*p, 0), (*q, 0), (*q, h), (*p, h)]); N.append([(*n, 0), (*m, 0), (*m, 0), (*n, 0)])
        U.append([sp(s0 / L, 0), sp(s1 / L, 0), sp(s1 / L, 1), sp(s0 / L, 1)])
    for x, show, nx in ((0, left, -1), (t, right, 1)):
        if show is None: continue
        cover = b.get('cover')
        if show == 'full' and cover:
            cv = _cell('cover', b['id']); f = (lambda y: 1 - y / d) if nx < 0 and b['kind'] in ('jacket', 'paper') else (lambda y: y / d)
            P.append([(x, ys, 0), (x, d, 0), (x, d, h), (x, ys, h)]); U.append([cv(f(ys), 0), cv(f(d), 0), cv(f(d), 1), cv(f(ys), 1)])
            N.append([(nx, 0, 0)] * 4); continue
        dy, hz = (min(ys + STRIP, d), 0) if show == 'full' else show; dy = min(dy, ys + STRIP, d); hz = min(max(hz, 0), h)
        if dy > ys + .0003:
            a = (dy - ys) / STRIP; P.append([(x, ys, 0), (x, dy, 0), (x, dy, h), (x, ys, h)]); U.append([sd(0, 0), sd(a, 0), sd(a, 1), sd(0, 1)])
            N.append([(nx, 0, 0)] * 4)
        else: dy = ys
        if h - hz > .002:
            a = min((h - hz) / STRIP, 1); P.append([(x, dy, hz), (x, d, hz), (x, d, h), (x, dy, h)]); e = min((d - dy) / h, 1)
            U.append([sd(1 - a, 0), sd(1 - a, e), sd(1, e), sd(1, 0)]); N.append([(nx, 0, 0)] * 4)
    G.add(P, U, N, mat)
    for on, z, nz in ((top, h, 1), (bottom, 0, -1)):
        if not on: continue
        P, U = [], []; v = .985 if nz > 0 else .015; w = .0007 if soft else .0027; zp = z if soft else z - nz * .0034; back = d - (0 if soft else .0032)
        o = A(out, 'f8'); k = len(o); n = np.zeros((k, 2)); n[:-1] += A([c[2] for c in cr]); n[1:] += A([c[3] for c in cr]); inn = o - unit(n) * w
        inn[0] = (w, max(o[0, 1], inn[1, 1])); inn[-1] = (t - w, max(o[-1, 1], inn[-2, 1]))
        ring = [(o[i], o[i + 1], inn[i + 1], inn[i]) for i in range(k - 1)] + [((0, d), o[0], inn[0], (w, d)), (o[-1], (t, d), (t - w, d), inn[-1])]
        for r in ring: P.append([(*p, z) for p in r]); U.append([sp(min(max(p[0] / t, .02), .98), v) for p in r])
        core = [i for i in range(k) if (soft or 2 <= i < k - 2)]; f = [(min(max(inn[i][0], w), t - w), inn[i][1]) for i in core]; f[0] = (w, f[0][1])
        f[-1] = (t - w, f[-1][1])
        for p, q in zip(f, f[1:]):
            P.append([(*p, zp), (*q, zp), (q[0], back, zp), (p[0], back, zp)]); U.append([page(*p), page(*q), page(q[0], back), page(p[0], back)])
        G.add(P, U, np.tile(A([0, 0, nz], 'f8'), (len(P), 4, 1)), mat)
        if not soft:
            for x, nx in ((w, 1), (t - w, -1)):
                G.add([[(x, yb, zp), (x, d, zp), (x, d, z), (x, yb, z)]], [[page(.001, .01), page(.001, .2), page(.002, .2), page(.002, .01)]],
                    [[(nx, 0, 0)] * 4], mat)
    if fore:
        w = .0007 if soft else .0027; y = d if soft else d - .0032; e = 0 if soft else .0034
        G.add([[(w, y, e), (t - w, y, e), (t - w, y, h - e), (w, y, h - e)]], [[page(w, 0), page(t - w, 0), page(t - w, h), page(w, h)]], [[(0, 1, 0)] * 4],
            mat)
        for x in (0, t - w):
            G.add([[(x, d, 0), (x + w, d, 0), (x + w, d, h), (x, d, h)]], [[sd(.7, 0), sd(.9, 0), sd(.9, 1), sd(.7, 1)]], [[(0, 1, 0)] * 4], mat)
        if not soft:
            for x, nx in ((w, 1), (t - w, -1)):
                G.add([[(x, y, 0), (x, d, 0), (x, d, h), (x, y, h)]], [[page(.001, 0), page(.002, 0), page(.002, h), page(.001, h)]], [[(nx, 0, 0)] * 4], mat)

T = lambda x=0, y=0, z=0: A(Matrix.Translation((x, y, z)))
def Rot(deg, axis): return A(Matrix.Rotation(math.radians(deg), 4, axis))
LYING = lambda b: T(b['h'] / 2, 0, 0) @ Rot(-90, 'Y')               # spine still to the front, front cover up, middle of the spine at x = 0

class _Stock:
    """Hands out books, every one once before any comes twice; a set stays together."""
    def __init__(self, seed):
        self.R = random.Random(seed * 77 + 5); L = books_atlas()[0]; self.sets = {}; self.one = []
        for b in L: self.sets.setdefault(b['set'], []).append(b) if 'set' in b else self.one.append(b)
        self.names = list(self.sets)[seed % 2::2] if seed % 3 else list(self.sets); half = random.Random(1).sample(self.one, len(self.one))
        self.pool = half[seed % 2::2]; self.next = half[1 - seed % 2::2]
    def one_of(self, ok, near=None):
        for go in range(2):
            c = [b for b in self.pool if ok(b)]
            if c: b = min(self.R.sample(c, min(len(c), 5)), key=lambda b: abs(b['h'] - near)) if near else self.R.choice(c); self.pool.remove(b); return b
            self.pool += self.next; self.next = [b for b in self.one if b not in self.pool]
        return None
    def group(self, clear, width):
        """Some books of like height for a shelf `clear` high; no wider than width."""
        R = self.R; ok = lambda b: b['h'] < clear - .012 and b['t'] < width
        for n in self.names:
            s = self.sets[n]
            if s[0]['h'] < clear - .012 and sum(b['t'] for b in s) * .7 < width and R.random() < .5:
                self.names.remove(n); k = len(s); out = []
                for b in s:
                    if sum(x['t'] + .001 for x in out) + b['t'] < width: out.append(b)
                if R.random() < .5 and len(out) > 4: out.insert(len(out) - 1, out.pop(1))          # put back in the wrong place
                return out
        f = self.one_of(ok)
        if not f: return []
        out = [f]; near = f['h']; k = R.randrange(3, 9)
        while len(out) < k:
            room = width - sum(b['t'] + .001 for b in out); b = self.one_of(lambda b: ok(b) and b['t'] < room and abs(b['h'] - near) < .034, near)
            if not b: break
            out.append(b)
        if R.random() < .4: out.sort(key=lambda b: -b['h'])
        return out

def _row(G, stock, books, x, y, z, tops, lean=0, segs=6, wall=(False, False), side=1, clear=0):
    """Stands books on a shelf from x on (rightward; side -1: leftward), spines about y; the last `lean` of them lean against the others.
    wall: whether something stands close at the row's (beginning, end). Returns where it ends."""
    R = stock.R; up = books[:len(books) - lean] if lean else books; setback = {}
    def yo(b):
        if 'set' in b: return setback.setdefault(b['set'], R.uniform(0, .004)) + R.uniform(-.0012, .0012)
        return R.choice([0, 0, 0, .002, .006, -.004]) + R.uniform(-.003, .003) + max(0, .19 - b['d']) * .10
    at = []
    for b in up: at.append((b, x if side > 0 else x - b['t'], yo(b))); x += side * (b['t'] + R.uniform(.0002, .0012))
    seq = at if side > 0 else at[::-1]
    for i, (b, bx, by) in enumerate(seq):
        def cover(j, first):
            if 0 <= j < len(seq): o, _, oy = seq[j]; return (oy + _bulge(o) + .005 - by, o['h'] - .004 if o['h'] < b['h'] else b['h'])
            return None if wall[(not first) if side > 0 else first] and not (lean and (first != (side > 0))) else 'full'
        _book(G, b, T(bx, y + by, z) @ Rot(R.uniform(-.5, .5), 'Z') @ Rot(R.uniform(-.25, .25), 'Y'), cover(i - 1, True), cover(i + 1, False), tops,
            segs=segs)
    if lean:
        prop = up[-1]['h'] if up else .3; a = R.uniform(8, 17)
        for k, b in enumerate(books[len(books) - lean:]):
            c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
            if k == 0: x += side * (b['h'] * s if b['h'] * c <= prop else prop * s / c)
            by = yo(b); M = T(x, y + by, z) @ Rot(-a, 'Y') if side > 0 else T(x, y + by, z) @ Rot(a, 'Y') @ T(-b['t'], 0, 0)
            _book(G, b, M, 'full', 'full', tops, segs=segs); x += side * (b['t'] / c + .0008); prop = b['h']; a += R.uniform(0, .6)
        x += side * .004
    if side > 0 and clear and len(at) > 6 and R.random() < .55:                    # one laid on top of the others
        i = R.randrange(1, len(at) - 4); run = [q for q in at[i:] if abs(q[0]['h'] - at[i][0]['h']) < .02]
        zt = max((q[0]['h'] for q in at[i:i + 9]), default=0); b = stock.one_of(lambda q: q.get('cover') and q['h'] < .23 and q['t'] < clear - zt - .02)
        if b and at[i][1] + b['h'] < at[-1][1]:
            zt = max(q[0]['h'] for q in at if q[1] < at[i][1] + b['h'] + .01 and q[1] + q[0]['t'] > at[i][1] - .01)
            _book(G, b, T(at[i][1] + b['h'] / 2, y + .006, z + zt + .0006) @ Rot(R.uniform(-4, 4), 'Z') @ LYING(b), 'full', 'full' if tops else None, True,
                True, segs=segs) if zt + b['t'] < clear - .006 else stock.pool.append(b)
        elif b: stock.pool.append(b)
    G.at(); return x

def _stack(G, stock, books, x, y, z, turn=4, segs=6, fore=False):
    """Lying books, the largest below, their spines to the front, about x. Returns the height they reach."""
    R = stock.R
    for b in sorted(books, key=lambda b: -b['h'] * b['d']):
        M = T(x + R.uniform(-.006, .006), y + R.uniform(-.002, .008), z) @ Rot(R.uniform(-turn, turn), 'Z') @ LYING(b)
        _book(G, b, M, 'full' if fore else None, 'full', True, True, fore, segs); z += b['t'] + .0004
    G.at(); return z

def _records(G, R, x, end, y, z, mat, tops=True, lean=0, pulled=2, deep=.12, room=LP):
    """Packs records on a shelf from x to `end`, spines to the front at y; the last `lean` lean against them, showing their covers. tops: draw the
    first `deep` metres of their upper edges; room: how deep the shelf is. Returns where they end."""
    G.at().new(); P, U, N = [], [], []; th = 0.; lim = end - (.10 if lean else 0) - .004 * lean; it = []
    while True:
        t = R.choices([R.uniform(.0026, .0036), R.uniform(.0044, .0062), R.uniform(.014, .024)], [90, 9, 1])[0]
        if x + t > lim: break
        th = np.clip(th + R.uniform(-1, 1) * .0028, -.022, .022); th = th if lim - x > .03 else th * .9
        it.append([x, t, y + R.gauss(0, .0011) + (R.uniform(-.004, .004) if R.random() < .12 else 0), th, LP + R.uniform(-.0012, .0008), R.randrange(SPINES),
            R.randrange(8), 0])
        x += t + R.uniform(.0001, .0005)
    for k in R.sample(range(4, max(len(it) - 4, 5)), min(pulled, max(len(it) - 9, 0))): it[k][2] -= R.uniform(.018, .05); it[k][7] = 1
    for k, (x0, t, yy, th, h, sp, cv, out) in enumerate(it):
        a, b = x0 + t * .03, x0 + t * .97; s = th * h; e = min(t / .0035, 1); q = lambda u, v: _lp_uv(sp, .5 + (u - .5) * e, v)
        P.append([(a, yy, z), (b, yy, z), (b + s, yy, z + h), (a + s, yy, z + h)]); U.append([q(0, 0), q(1, 0), q(1, 1), q(0, 1)])
        N.append([(-.6, -1, 0), (.6, -1, 0), (.6, -1, 0), (-.6, -1, 0)])
        if tops:
            P.append([(a + s, yy, z + h), (b + s, yy, z + h), (b + s, y + deep, z + h), (a + s, y + deep, z + h)])
            U.append([q(.2, .28), q(.8, .28), q(.8, .18), q(.2, .18)]); N.append([(-.4, 0, 1), (.4, 0, 1), (.4, 0, 1), (-.4, 0, 1)])
        for sd, j in ((-1, k - 1), (1, k + 1)):
            o = it[j][2] if 0 <= j < len(it) else yy + .03
            if o - yy > .0006:
                xx, w = (a, b)[sd > 0], min(o - yy + .002, .06)
                P.append([(xx, yy, z), (xx, yy + w, z), (xx + s, yy + w, z + h), (xx + s, yy, z + h)]); N.append([(sd, 0, 0)] * 4)
                U.append([_cover_uv(cv, 0, 0), _cover_uv(cv, w / LP, 0), _cover_uv(cv, w / LP, 1), _cover_uv(cv, 0, 1)] if out and sd > 0 else [q(.3, 0),
                    q(.6, 0), q(.6, 1), q(.3, 1)])
    if P: G.add(P, U, N, mat)
    if lean:
        a = R.uniform(7, 12); x += LP * math.sin(math.radians(a)) + .001
        for k in range(lean):
            t = R.uniform(.003, .0045); c = R.randrange(8); sp = R.randrange(SPINES); last = k == lean - 1; yy = y + R.uniform(-.006, .004)
            a += R.uniform(.2, 1.4)
            G.new().at(T(x, yy, z) @ Rot(-a, 'Y')); q = lambda u, v: _lp_uv(sp, u, v); w = min(LP, room) if last else .02; dp = min(LP, room)
            w0 = .02 if k else dp
            G.add([[(0, 0, 0), (t, 0, 0), (t, 0, LP), (0, 0, LP)], [(0, 0, LP), (t, 0, LP), (t, dp, LP), (0, dp, LP)], [(t, 0, 0), (t, w, 0), (t, w, LP),
                (t, 0, LP)], [(0, 0, 0), (0, w0, 0), (0, w0, LP), (0, 0, LP)]],
                  [[q(0, 0), q(1, 0), q(1, 1), q(0, 1)], [q(.2, .18), q(.8, .18), q(.8, .28), q(.2, .28)], [_cover_uv(c, 0, 0), _cover_uv(c, w / LP, 0),
                  _cover_uv(c, w / LP, 1), _cover_uv(c, 0, 1)], [q(.3, 0), q(.6, 0), q(.6, 1), q(.3, 1)]],
                  [[(-.6, -1, 0), (.6, -1, 0), (.6, -1, 0), (-.6, -1, 0)], [(0, 0, 1)] * 4, [(1, 0, 0)] * 4, [(-1, 0, 0)] * 4], mat)
            x += t / math.cos(math.radians(a)) + .0006
        x += .004
    G.at(); return x


# ---- bookcase ----------------------------------------------------------------------------------------------------------------------

def bookcase(width, height, depth=.30, bays=0, seed=0, fill='mixed', detail=None):
    """A built-in bookcase, back at y = 0, front at y = -depth, everything within `width` (the crown stands .045 further into the room).
    bays: 0 = as many as the width asks for; fill: 'mixed', or 'books' without records; detail: 2 near, 1 for a wall seen from afar.
    Returns (objects, places): places = [(x, y, z, free width, free height)], z the shelf's top, x and y the middle of the free spot."""
    bays = bays or max(1, round(width / .95)); detail = detail or (1 if width > 2 else 2); R = random.Random(seed * 101 + 7); G = Geo(); B = Geo()
    st = _Stock(seed); places = []
    wood, W2 = 0, width / 2 - .0436; yf = -depth; base, head = .115, .085; th = .024; side = .026; seg = 6 if detail > 1 else 4
    plate = lambda *a, **k: G.new().board(*a, **k)
    ytop = height - head; rail = .062; inner = (base + th, ytop - rail)
    # carcass: ends, back boards with V grooves, partitions, face frame
    for s in (-1, 1):
        x = s * W2; plate((min(x, x - s * side), yf + .019, 0), (max(x, x - s * side), 0, ytop), 'z', R, r=.001, skip='zZY' + ('X' if s < 0 else 'x') * 0)
    xs = [-W2 + side + (2 * W2 - 2 * side) * i / bays for i in range(bays + 1)]
    for x in xs[1:-1]: plate((x - .012, yf + .019, base), (x + .012, -.008, ytop), 'z', R, r=.001, skip='zZYy')
    n = max(3, round((2 * W2 - .05) / .092)); w = (2 * W2 - .05) / n; ou = R.random()
    for i in range(n):
        a = -W2 + .025 + i * w; v = R.random(); pr = crease([(a, 0), (a + .003, -.0035), (a + w - .003, -.0035), (a + w, 0)], 10)
        for p, q, m, k, s0, s1 in pr:
            G.add([[(p[0], p[1] - .006, base), (q[0], q[1] - .006, base), (q[0], q[1] - .006, ytop), (p[0], p[1] - .006, ytop)]],
                [[(z / TILE + ou, (s + .1) / TILE + v) for z, s in ((base, s0), (base, s1), (ytop, s1), (ytop, s0))]], [[(*m, 0), (*k, 0), (*k, 0), (*m, 0)]],
                wood)
    sw = .044
    for x in xs:
        a, b = (x - side, x - side + sw) if x == xs[0] else (x + side - sw, x + side) if x == xs[-1] else (x - .019, x + .019)
        plate((a, yf, base - .004), (b, yf + .0195, ytop), 'z', R, r=.0022, skip='zZY')
    for i in range(bays):
        a, b = xs[i] + (sw - side if i == 0 else .019), xs[i + 1] - (sw - side if i == bays - 1 else .019)
        plate((a, yf + .0006, ytop - rail), (b, yf + .0195, ytop), 'x', R, r=.0022, skip='xXZ')
    # base and crown, mitred round the ends
    def mould(pr, out=0.):
        v0 = R.random(); path = [(-W2 - out, 0), (-W2 - out, yf - out), (W2 + out, yf - out), (W2 + out, 0)]
        G.new().extrude(pr, path, lambda s, r, i: (r / TILE + .37 * i, s / TILE + v0), wood, 35)
    mould([(.012, 0), (.012, base - .024), (.0105, base - .021), (.0105, base - .017), *arc(.0045, base - .012, .006, -40, 60, 3), (.003, base - .003), (0,
        base - .001), (-.004, base)])
    z = ytop
    mould([(-.002, z - .012), (.004, z - .010), *arc(.004, z - .005, .005, -70, 80, 4), (.006, z + .002), (.006, z + .012),
        *[(.006 + .030 * (1 - math.cos(t)), z + .012 + .046 * math.sin(t)) for t in np.linspace(.12, 1.45, 6)], (.036, z + .060), *arc(.0375, z + .068, .006,
        -60, 60, 3), (.036, z + .076), (.036, height)])
    G.new().board((-W2 + .02, yf + .01, ytop - .012), (W2 - .02, -.006, ytop), 'x', R, skip='xXyYZ')                        # what closes it above
    # shelves
    free = inner[1] - inner[0]; lps = 0 if fill == 'books' else (1 if width < .9 else 2) if bays == 1 else 1
    for bay in range(bays):
        a, b = xs[bay], xs[bay + 1]; a, b = a + (0 if bay == 0 else .012), b - (0 if bay == bays - 1 else .012)
        m = lps if bays == 1 else [1, 2, 1, 0, 1, 2][(bay + seed) % 6] * (fill != 'books')
        rest = free - m * (.342 + th); k = max(1, round((rest + th) / (.292 + th))); sh = A([1.16, 1.03, .97, .93, 1.0, .92, .9][:k])
        sh = sh / sh.sum() * (rest - (k - 1) * th)
        if bays > 1: sh = np.roll(sh, bay)
        clear = [.342] * m + list(sh); z = inner[0]; plate((a, yf + .003, base), (b, -.006, base + th), 'x', R, r=.002, skip='xXYz', mat=wood)
        for i, c in enumerate(clear):
            _shelf(B, st, R, a, b, z, c, yf, m > i, detail, seg, places, i, len(clear))
            z += c
            if i < len(clear) - 1:
                v0, u0 = R.random(), R.random(); f = yf + .003; r = .0045       # a shelf: its front edge rounded over
                pr = [(-.006, z + th), *[(p, q) for p, q in arc(f + r, z + th - r, r, 90, 180, 3)], *arc(f + r, z + r, r, 180, 270, 3), (-.006, z)]
                for p, q, n0, n1, s0, s1 in crease(pr, 40):
                    G.add([[(a, *p), (b, *p), (b, *q), (a, *q)]], [[(a / TILE + u0, s0 / TILE + v0), (b / TILE + u0, s0 / TILE + v0), (b / TILE + u0,
                        s1 / TILE + v0), (a / TILE + u0, s1 / TILE + v0)]], [[(0, *n0), (0, *n0), (0, *n1), (0, *n1)]], wood)
                G.new(); z += th
    body = G.build('bookcase', [walnut('library_shelves', (.52, .465, .44))]); goods = B.build('bookcase.books', [books_material(), records_material()])
    return [body, goods], [tuple(float(round(v, 4)) for v in q) for q in places]

def _shelf(B, st, R, a, b, z, clear, yf, lp, detail, seg, places, i, count):
    """Fills one shelf between a and b."""
    front = yf + .027; tops = z + clear < 2.0; z += .0004; w = b - a
    def place(x0, x1, h=clear): places.append(((x0 + x1) / 2, yf / 2, z, x1 - x0, h))
    if lp:
        k = R.random(); lean = R.randrange(2, 5); end = b - .003 if k < .45 else a + w * R.uniform(.80, .93)
        x = _records(B, R, a + .002, end, front - .006, z, 1, tops, lean if k >= .45 else 0, R.randrange(1, 4), room=-yf - .034)
        if b - x > .10: place(x, b)
        return
    kind = R.choices(['full', 'gap', 'stack', 'two'], [3, 4, 4, 3])[0] if i < count - 1 else R.choice(['full', 'gap', 'stack'])
    if w < .5: kind = R.choice(['full', 'gap', 'stack'])
    def books(width):
        out = []
        while width > .02:
            g = st.group(clear, width)
            if not g: break
            out += g; width -= sum(x['t'] + .0009 for x in g)
        return out
    gap = R.uniform(.13, .22) if w < .8 else R.uniform(.16, .30); lb = lambda L: R.choice([1, 1, 2, 3]) if len(L) > 5 else 0
    if kind == 'full':
        L = books(w - .012); n = sum(x['t'] + .0009 for x in L)
        _row(B, st, L, a + .002, front, z, tops, 1 if w - n > .10 and len(L) > 4 else 0, seg, (True, w - n < .03), clear=clear)
    elif kind == 'gap':
        L = books(w - gap); l = lb(L); x = _row(B, st, L, a + .002, front, z, tops, l, seg, (True, False), clear=clear)
        if b - x > .09: place(x, b)
    elif kind == 'two':
        k = R.uniform(.35, .6); L = books((w - gap) * k); x0 = _row(B, st, L, a + .002, front, z, tops, lb(L), seg, (True, False))
        L = books((w - gap) * (1 - k) - .02); x1 = _row(B, st, L, b - .002, front, z, tops, lb(L) if R.random() < .6 else 0, seg, (True, False), side=-1)
        if x1 - x0 > .09: place(x0, x1)
    else:
        k = R.randrange(2, 6)
        S = [q for q in (st.one_of(lambda q: q.get('cover') and q['h'] < min(.30,
            w * .5) and q['d'] < .22) if j == 0 else st.one_of(lambda q: q['h'] < min(.30, w * .5) and q['d'] < .22) for j in range(k)) if q]
        S.sort(key=lambda q: -q['h'] * q['d']); t = 0; keep = []
        for q in S:
            if t + q['t'] < clear - .05: keep.append(q); t += q['t']
        top = next((q for q in keep[::-1] if q.get('cover')), None)
        if top: keep.remove(top); keep.append(top)
        L0 = max(q['h'] for q in keep) + .012; right = R.random() < .5; L = books(w - L0 - R.uniform(.02, .08))
        x = _row(B, st, L, a + .002 if right else b - .002, front, z, tops, 1 if R.random() < .4 and len(L) > 4 else 0, seg, (True, False),
            side=1 if right else -1)
        cx = max(b - L0 / 2 - .004, x + L0 / 2) if right else min(a + L0 / 2 + .004, x - L0 / 2); zt = z
        for q in keep:
            M = T(cx + R.uniform(-.004, .004), front + R.uniform(-.002, .012), zt) @ Rot(R.uniform(-3, 3), 'Z') @ LYING(q)
            _book(B, q, M, 'full' if zt > 1.1 else None, 'full', True, True, False, seg); zt += q['t'] + .0004
        B.at()
        if clear - (zt - z) > .07: places.append((cx, front + .08, zt, keep[-1]['h'] * .7, clear - (zt - z)))


# ---- the hi-fi's pictures ------------------------------------------------------------------------------------------------------------

FW, FH = .444, .132                                                   # the receiver's face
WINDOW = (.020, .0655, .342, .1215)                                     # its window: x0, z0, x1, z1 from the face's lower left corner
KNOBS = [(.100, .034, .0100, .013, 'speakers', 'sel4'), (.148, .034, .0120, .015, 'bass', 'tone'), (.190, .034, .0120, .015, 'mid', 'tone'), (.232, .034,
    .0120, .015, 'treble', 'tone'),
         (.334, .034, .0120, .015, 'source', 'sel5'), (.392, .034, .0185, .019, 'volume', 'vol'), (.392, .0925, .0235, .021, 'tuning', 'big')]
LEVERS = [(.264, .034, 'mono'), (.281, .034, 'loud'), (.298, .034, 'filter')]

def _face(S):
    """Brushed aluminium with engraved, ink-filled lettering."""
    st = noise(S.H, S.W, 1.2, 41, 3, long=160); S.rgb[:] = A([.80, .79, .765], 'f4') * (1 + .075 * st + .02 * S.noise(60, 1))[..., None]; S.z += st * .000006
    S.r[:] = .40 + .06 * st + .03 * S.noise(30, 3); b = '26241f'
    put = lambda t, f, e, x, z, **k: S.ink(S.type(t, f, e, (x, S.h - z), False, None, k.get('track', .02)), k.get('col', b), sink=.00006, rough=.6, worn=.04)
    put('crackle', 'interb', .0074, .042, .1262); put('solid state stereo receiver', 'inter', .0031, .300, .1262, track=.06)
    for x, z, r, d, name, kind in KNOBS:
        put(name, 'inter', .0036, x, .0145 if kind not in ('big', 'vol') else z - r - .0056 if kind == 'big' else .0075)
        n = dict(tone=11, vol=11, sel4=4, sel5=5, big=0)[kind]
        for i in range(n):
            a = math.radians(225 - 270 * i / (n - 1)) if kind in ('tone', 'vol') else math.radians(150 - 120 * i / (n - 1)); c, s = math.cos(a), math.sin(a)
            q = r + .0022; e = .0022 if (i % 5 == 0 or n < 9) else .0013
            S.ink(S.draw(lambda D, k: D.line([((x + c * q) * k, (S.h - z - s * q) * k), ((x + c * (q + e)) * k, (S.h - z - s * (q + e)) * k)], fill=255,
                width=max(int(.00035 * k), 1))), b, worn=0)
            if n < 9:
                put((['off', 'a', 'b', 'a+b'] if n == 4 else ['tape', 'phono', 'fm', 'am', 'aux'])[i], 'inter', .0026, x + c * (q + .0052),
                    z + s * (q + .0042))
    for x, z, name in LEVERS: put(name, 'inter', .0029, x, .0145); put('on', 'inter', .0023, x, z + .0135)
    put('power', 'inter', .0032, .027, .0145); put('phones', 'inter', .0032, .061, .0145)
    y0, y1 = S.h - WINDOW[3], S.h - WINDOW[1]; e = np.maximum(np.maximum(WINDOW[0] - S.x, S.x - WINDOW[2]), np.maximum(y0 - S.y, S.y - y1))
    S.rgb *= (1 - .5 * np.exp(-(e / .0007) ** 2))[..., None]
    S.rgb *= (1 - .10 * np.clip(S.noise(22, 9, octaves=5) - .1, 0, 1))[..., None]; S.r += .10 * np.clip(S.noise(16, 10) - .2, 0, 1)

def _spun(S, c, amp=.10):
    """The end of a turned part: brushed in circles, so the light on it stands in wedges."""
    x, y = S.x - S.w / 2, S.y - S.h / 2; r, a = np.hypot(x, y), np.arctan2(y, x); g = noise(1, 512, 1.5, 5, 2)[0]
    w = .5 * np.cos(2 * a - .9) + .3 * np.cos(4 * a + .6) + .15 * np.cos(9 * a)
    S.rgb[:] = hexc(c) * (1 + amp * w + .05 * g[np.clip(r * 8000, 0, 511).astype(int)])[..., None]
    S.r[:] = .26 + .05 * g[np.clip(r * 8000, 0, 511).astype(int)]; S.z += .000008 * g[np.clip(r * 8000, 0, 511).astype(int)]

def _plate(S, c, rough, streak=.05, long=90):
    st = noise(S.H, S.W, 1.3, S.seed, 3, long=long); S.rgb[:] = hexc(c) * (1 + streak * st + .04 * S.noise(8, 2))[..., None]
    S.r[:] = rough + .5 * streak * st + .05 * np.clip(S.noise(6, 3), 0, 1); S.z += st * .000004 * (streak > .02)

def _badge(S):
    _plate(S, 'c9c7c0', .28); S.ink(S.type('crackle', 'interb', .0088, (S.w / 2, S.h * .47), False, None, .02), '1c1b19', sink=.0002, rough=.6, worn=0)
    e = np.minimum(np.minimum(S.x, S.w - S.x), np.minimum(S.y, S.h - S.y)); S.rgb *= (1 - .55 * np.exp(-((e - .0013) / .00025) ** 2))[..., None]

METAL = dict(face=(FW, FH, 4500, _face), spun=(.05, .05, 5000, lambda S: _spun(S, 'd3d1cb')), silver=(.08, .05, 3000, lambda S: _plate(S, 'd2d0ca', .30)),
    chrome=(.03, .03, 3000, lambda S: _plate(S, 'd9d8d6', .10, .012)),
             brass=(.06, .06, 3000, lambda S: _plate(S, 'c79a55', .30, .06)), black=(.03, .03, 3000, lambda S: _plate(S, '2a2927', .42, .03)), badge=(.066,
             .017, 4500, _badge))

def _cone(S, R, cap, edge, col, capcol):
    """A driver seen from the front: frame, surround, pulp cone and dust cap, by radius (metres)."""
    x, y = S.x - S.w / 2, S.y - S.h / 2; r, a = np.hypot(x, y), np.arctan2(y, x)
    fib = noise(S.H, S.W, 3, S.seed, 3) + .8 * noise(S.W, S.H, 2.2, S.seed + 1, 2, long=5).T + .8 * noise(S.H, S.W, 2.2, S.seed + 2, 2, long=5)
    ray = noise(1, 720, 4, S.seed + 3, 3)[0][np.clip((a / math.pi * .5 + .5) * 719, 0, 719).astype(int)]
    # the frame, crackle-painted
    S.rgb[:] = hexc('24221f') * (1 + .10 * S.noise(1.2, 9))[..., None]; S.r[:] = .55; S.z += .00004 * S.noise(1.0, 8)
    m = np.clip((edge[1] - r) * S.px, 0, 1)[..., None]; S.rgb = lerp(S.rgb, hexc('2b2622') * (1 + .12 * noise(S.H, S.W, 2, S.seed + 5, 2))[..., None], m)
    S.r = lerp(S.r, .62, m[..., 0])
    m = np.clip((edge[0] - r) * S.px, 0, 1)[..., None]; q = (r - cap) / (edge[0] - cap)
    c = hexc(col) * (1 + .085 * fib + .05 * ray + .05 * S.noise(40, 4))[...,
        None] * (1 - .22 * np.exp(-((q - .02) / .05) ** 2) - .16 * np.exp(-((q - 1) / .05) ** 2))[..., None]
    S.rgb = lerp(S.rgb, c, m); S.r = lerp(S.r, .88, m[..., 0])
    S.z += (.00006 * fib + .00025 * np.cos(np.clip(q, 0, 1) * math.pi * 2 * 5) * (q > .12) * (q < .9)) * m[..., 0]
    m = np.clip((cap - r) * S.px, 0, 1)[..., None]; S.rgb = lerp(S.rgb, hexc(capcol) * (1 + .07 * fib + .05 * S.noise(20, 6))[..., None], m)
    S.rgb *= (1 - .55 * np.exp(-((r - cap) / .0009) ** 2))[..., None]
    # dust lies below
    S.rgb *= (1 - .12 * np.clip(S.noise(18, 7, octaves=5) - .1, 0, 1))[..., None]
    S.rgb = lerp(S.rgb, hexc('a99c86'), (.10 * np.clip((y / S.h) + .35 + .4 * S.noise(25, 12), 0, 1))[..., None])

def _dome(S):
    r = np.hypot(S.x - S.w / 2, S.y - S.h / 2); S.rgb[:] = hexc('2a2826') * (1 + .10 * S.noise(1, 2))[..., None]; S.r[:] = .5
    m = np.clip((.0135 - r) * S.px, 0, 1)[..., None]; S.rgb = lerp(S.rgb, hexc('3a342f') * (1 + .10 * S.noise(.8, 3))[..., None], m)
    S.r = lerp(S.r, .42, m[..., 0]); S.rgb *= (1 - .6 * np.exp(-((r - .0135) / .0006) ** 2))[..., None]

def _baffle(S):
    S.rgb[:] = hexc('2b2825') * (1 + .10 * S.noise(1.6, 1) + .06 * S.noise(60, 2))[..., None]; S.r[:] = .62; S.z += .00007 * S.noise(1.4, 3)
    for i, t in enumerate(('mid', 'high')):
        x, z = LEVEL[0] + i * LEVEL[2], LEVEL[1]
        for k in range(9):
            c, s = math.cos(math.radians(225 - 270 * k / 8)), math.sin(math.radians(225 - 270 * k / 8))
            S.ink(S.draw(lambda D, q: D.line([((x + c * .0128) * q, (S.h - z - s * .0128) * q), ((x + c * .0152) * q, (S.h - z - s * .0152) * q)], fill=255,
                width=max(int(.0005 * q), 1))), 'c9c2b2', worn=.1)
        S.ink(S.type(t, 'inter', .0052, (x, S.h - z + .0205), False), 'c9c2b2', worn=.1)

def _vent(S):
    """The receiver's lid: black enamel, rows of slots."""
    S.rgb[:] = hexc('2a2826') * (1 + .06 * S.noise(1.2, 1))[..., None]; S.r[:] = .48; S.z += .00004 * S.noise(1.2, 2); m = np.zeros((S.H, S.W), 'f4')
    for j in range(4):
        y0 = .075 + j * .048; u = np.abs((S.x - .03) / .0085 % 1 - .5) * .0085; n = (S.x > .03) & (S.x < S.w - .03) & (np.abs(S.y - y0) < .0185)
        m = np.maximum(m, np.clip((.0019 - u) * S.px + .5, 0, 1) * n)
    S.rgb = lerp(S.rgb, hexc('060606'), m[..., None]); S.z -= .001 * blur(m, .8)
    S.rgb = lerp(S.rgb, hexc('8d8069'), (.05 * np.clip(.6 + S.noise(30, 6), 0, 1))[..., None])

def _glaze(S):
    """Stoneware dipped twice: a tan body, a dark blue-grey glaze that breaks to rust where it runs thin, a bare foot."""
    y = S.y / S.h; n = S.noise(16, 1, octaves=5); d = S.noise(3, 2, octaves=4); run = .46 + .10 * noise(1, S.W, 90, 3, 4)[0][None] + .05 * n
    t = smooth(-.05, .10, y - run)
    a = lerp(hexc('46535a') * (1 + .22 * n + .12 * d)[..., None], hexc('b59a72') * (1 + .10 * n + .10 * d)[..., None], t[..., None])
    a = lerp(a, hexc('8a5a34') * (1 + .25 * d)[..., None], (np.exp(-((y - run - .03) / .035) ** 2) * .85)[..., None])
    a = lerp(a, hexc('7a4c2c'), (np.exp(-(y / .022) ** 2) * .8)[..., None]); f = smooth(.93, .945, y + .008 * n)[..., None]
    a = lerp(a, hexc('a98a66') * (1 + .12 * d)[..., None], f)
    sp = np.clip(noise(S.H, S.W, 4, 17, 2) - .52, 0, 1) * 5; S.rgb[:] = a * (1 - .45 * np.clip(sp, 0, 1))[..., None]
    S.r[:] = lerp(.20 + .10 * np.clip(n, 0, 1), .8, f[..., 0]) + .12 * t; S.z += .00022 * np.sin(S.y * 2 * math.pi / .0062 + .8 * n) + .00005 * d

def _coffee(S):
    r = np.hypot(S.x - S.w / 2, S.y - S.h / 2) / (S.w / 2)
    S.rgb[:] = lerp(hexc('24140c'), hexc('6b4426'), smooth(.86, 1., r + .02 * S.noise(4, 1))[..., None]); S.r[:] = .06

def _leaf(S, side):
    """A page of an open book, set in grey; `side` 0 left, 1 right (with a small wood-engraving at its head)."""
    S.rgb[:] = hexc('ded2b5') * (1 + .02 * S.noise(1.2, 1) + .03 * S.noise(50, 2))[..., None]; S.r[:] = .9; R = random.Random(20 + side); s = S.px * 3
    im = Image.new('L', (S.W * 3, S.H * 3)); d = ImageDraw.Draw(im); f = font('serif', .0040 * s)
    x0, x1 = (.017, S.w - .022) if side == 0 else (.022, S.w - .017); y = .026
    N, J, V, P = ('lamp rain wood smoke river window kettle stair letter road wall garden table bell field orchard lantern door winter harbour ladder kitchen ferry clock'.split(), 'slow quiet cold small old narrow grey long pale empty warm low'.split(),
                  'stood leaned waited turned settled lay burned opened darkened'.split(),
                  'by under behind beyond against beside over near'.split()); W = []; c = R.choice
    while len(W) < 900:
        q = c([f'the {c(J)} {c(N)} {c(V)} {c(P)} the {c(N)}', f'she {c(V)} {c(P)} the {c(J)} {c(N)}, and the {c(N)} {c(V)} with her',
            f'nobody had seen the {c(N)} since the {c(N)} {c(V)}', f'it was a {c(J)} evening, {c(J)} and {c(J)}',
            f'he had {c(["mended", "counted", "carried", "painted"])} the {c(N)} twice that {c(["week", "year", "autumn"])}'])
        W += (q[0].upper() + q[1:] + '.').split()
    words = iter(W)
    d.text((S.w / 2 * s, .014 * s), ('THE LONG PANTRY', 'WINTER ARITHMETIC')[side], font=font('serif', .0030 * s), fill=190, anchor='mm')
    if side:
        y = .085; d.rectangle([x0 * s, .024 * s, x1 * s, .076 * s], fill=110); hs = [.055, .062, .069]
        [d.polygon([(x0 * s, .076 * s)] + [(lerp(x0, x1, k / 20) * s, (h + .006 * math.sin(k * .5 + i * 2)) * s) for k in range(21)] + [(x1 * s, .076 * s)],
            fill=130 + 45 * i) for i, h in enumerate(hs)]
        d.ellipse([(x1 - .026) * s, .029 * s, (x1 - .012) * s, .043 * s], fill=20)
    held = None
    while y < S.h - .022:
        x = x0 + (.005 if R.random() < .16 else 0); end = x1 if R.random() < .9 else lerp(x0, x1, R.uniform(.3, .8)); L = []; w = 0
        while True:
            q = held or next(words); held = None; n = f.getlength(q) / s
            if x + w + n + .0009 * len(L) > end: held = q; break
            L.append((q, n)); w += n
        gap = (end - x - w) / max(len(L) - 1, 1) if end == x1 else .0012
        for q, n in L: d.text((x * s, y * s), q, font=f, fill=205, anchor='ls'); x += n + min(gap, .003)
        y += .0056
    d.text((S.w / 2 * s, (S.h - .012) * s), str(142 + side), font=font('serif', .0032 * s), fill=190, anchor='mm')
    S.ink(A(im.resize((S.W, S.H), Image.LANCZOS), 'f4') / 255, '35302a', worn=.08); g = (S.w - S.x) if side == 0 else S.x
    S.rgb *= (1 - .25 * np.exp(-g / .006))[..., None]; e = np.minimum(np.minimum(S.y, S.h - S.y), S.x if side == 0 else S.w - S.x)
    S.rgb *= (1 - .10 * np.exp(-e / .004))[..., None] * A([1, .99, .97], 'f4')

def _match(S):
    """A matchbox unrolled: the picture (left), a striking side (right)."""
    S.rgb[:] = hexc('a83a26'); _q = S.w * .72; S.r[:] = .6
    S.ink(S.draw(lambda d, s: (d.rectangle([.002 * s, .002 * s, (_q - .002) * s, (S.h - .002) * s], outline=255, width=int(.0006 * s)),
        d.ellipse([(_q * .5 - .010) * s, .006 * s, (_q * .5 + .010) * s, .026 * s], fill=255))), 'e6d3a4', worn=.1)
    S.ink(S.draw(lambda d, s: d.polygon([((_q * .5 + a) * s, b * s) for a, b in ((0, .008), (.0045, .016), (.003, .022), (-.003, .022), (-.0045, .016))],
        fill=255)), 'a83a26', worn=0)
    S.ink(S.type('EMBER', 'calb', .0072, (_q / 2, S.h - .0075), False, None, .1), 'e6d3a4', worn=.1); m = np.clip((S.x - _q) * S.px, 0, 1)
    S.rgb = lerp(S.rgb, (hexc('3a2a26') * (1 + .3 * S.noise(.8, 3))[..., None]), m[..., None]); S.r = lerp(S.r, .95, m); _wearbox(S)
def _wearbox(S):
    e = np.minimum(np.minimum(S.x, S.w - S.x), np.minimum(S.y, S.h - S.y)); m = np.clip(1 - e / (.0004 + .0012 * np.clip(.5 + S.noise(4, 5), 0, 1)), 0, 1)
    S.rgb = lerp(S.rgb, hexc('d8c8a6'), (m * .6)[..., None])

def _skin(S, c='2b2320'): _leather(S, c); S.z *= 1.6
def _card(S, c='c0aa82'):
    S.rgb[:] = hexc(c) * (1 + .05 * S.noise(1, 1) + .05 * S.noise(20, 2) + .05 * noise(S.H, S.W, 1.5, 9, 2, long=20))[..., None]; S.r[:] = .92
def _disc(S): S.rgb[:] = hexc('1b1a1a'); t = noise(1, S.H, 1.4, 3, 2)[0][:, None]; S.rgb *= (1 + .35 * t)[..., None]; S.z += .00003 * t; S.r[:] = .26
def _oak(S):
    d = _read(tex('oak_veneer_01', 'diff')); d = np.rot90(d); k = S.px / 1500
    q = cv2.resize(d[200:200 + int(S.H / k), 300:300 + int(S.W / k)].copy(), (S.W, S.H), interpolation=cv2.INTER_AREA)
    S.rgb[:] = _tone(q, (.30, .175, .082), 1.5, .5) * (1 - .14 * np.clip(S.noise(40, 4, octaves=6), 0, 1))[..., None]; S.r[:] = .68
    S.z += (S.rgb.mean(-1) - S.rgb.mean()) * .0006
def _ink(S): S.rgb[:] = hexc('1d1b1a') * (1 + .06 * S.noise(1.5, 1))[..., None]; S.r[:] = .55
LEVEL = (.208, .345, .048)                                              # the speaker's two level knobs on its baffle: x, z, apart

PARTS = dict(woofer=(.31, .31, 2100, lambda S: _cone(S, .155, .043, (.116, .1385), 'b3a78f', 'a99c84')), mid=(.135, .135, 2400,
    lambda S: _cone(S, .0675, .017, (.044, .0545), '8f8570', '3a352f')), tweeter=(.09, .09, 2400, _dome), baffle=(.322, .582, 1000, _baffle), vent=(.446, .30,
    1300, _vent),
             glaze=(.28, .098, 2300, _glaze), coffee=(.074, .074, 1500, _coffee), page0=(.135, .205, 2500, lambda S: _leaf(S, 0)), page1=(.135, .205, 2500,
             lambda S: _leaf(S, 1)), match=(.075, .036, 4500, _match), skin=(.10, .10, 2400, _skin), card=(.05, .315, 800, _card), disc=(.06, .08, 2400,
             _disc), oak=(.36, .30, 1900, _oak), ink=(.02, .02, 2000, _ink))

_atlases = {}
def _atlas(name, items, size):
    """Draws the named pieces into one picture of size (w, h); returns their places in pixels."""
    if name in _atlases: return _atlases[name]
    W, H = size; it = sorted([(int(round(v[1] * v[2])), int(round(v[0] * v[2])), k) for k, v in items.items()], key=lambda q: (-q[0], q[2])); rows = []
    at = {}; pad = 4; f = 1.
    while True:
        rows, at = [], {}
        for h, w, k in it:
            h, w = int(h * f), int(w * f)
            for r in rows:                                                       # into a row, or below something shorter in it
                if r[2] + w + 2 * pad <= W and h + 2 * pad <= r[1]: at[k] = (r[2] + pad, r[0] + pad, w, h); r[2] += w + 2 * pad; break
                hit = next((c for c in r[3] if c[2] >= w + 2 * pad and c[3] >= h + 2 * pad), None)
                if hit: at[k] = (hit[0] + pad, hit[1] + pad, w, h); hit[0] += w + 2 * pad; hit[2] -= w + 2 * pad; break
            else: y = rows[-1][0] + rows[-1][1] if rows else 0; r = [y, h + 2 * pad, w + 2 * pad, []]; rows.append(r); at[k] = (pad, y + pad, w, h)
            x, y, w_, h_ = at[k]
            if h_ + 2 * pad < r[1] and not any(c[0] <= x < c[0] + c[2] + w_ + 2 * pad and y >= c[1] for c in r[3]):
                r[3].append([x - pad, y + h_ + pad, w_ + 2 * pad, r[0] + r[1] - y - h_ - pad])
        if rows[-1][0] + rows[-1][1] <= H: break
        f *= .97
    def make():
        rgb = np.zeros((H, W, 3), 'f4') + .15; r = np.full((H, W), .5, 'f4'); nor = np.zeros((H, W, 3), 'f4') + A([.5, .5, 1], 'f4')
        for i, (k, (x, y, w, h)) in enumerate(sorted(at.items())):
            v = items[k]; S = Sheet(v[0], v[1], w / v[0], 700 + 13 * sum(map(ord, k))); v[3](S)
            q = lambda a: cv2.copyMakeBorder(cv2.resize(a, (w, h)) if a.shape[:2] != (h, w) else a, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
            s = np.s_[y - pad:y + h + pad, x - pad:x + w + pad]; rgb[s], r[s], nor[s] = q(S.rgb), q(S.r), q(normals(S.z, S.px))
        _save(f'{name}_diff.png', rgb); _save(f'{name}_nor.png', nor)
        _save(f'{name}_rough.png', cv2.resize(r, (W // 2, H // 2), interpolation=cv2.INTER_AREA))
    _once([f'{name}_{k}.png' for k in ('diff', 'nor', 'rough')], make); _atlases[name] = at, size, f; return _atlases[name]

def _on(name, items, size):
    def uv(k):
        (x, y, w, h), (W, H) = _atlas(name, items, size)[0][k], size
        return lambda a, b: ((x + .5 + np.clip(a, 0, 1) * (w - 1)) / W, 1 - (y + .5 + (1 - np.clip(b, 0, 1)) * (h - 1)) / H)
    return uv
metal_uv = _on('metal', METAL, (2048, 1024)); part_uv = _on('parts', PARTS, (2048, 1024))
def metal():
    _atlas('metal', METAL, (2048, 1024))
    return pbr('library_metal', color=_path('metal_diff.png'), normal=_path('metal_nor.png'), rough=_path('metal_rough.png'), metal=.82)
def parts():
    _atlas('parts', PARTS, (2048, 1024))
    return pbr('library_parts', color=_path('parts_diff.png'), normal=_path('parts_nor.png'), rough=_path('parts_rough.png'))

def _dial_map():
    """The receiver's window: two level meters and the tuning scale, lit from behind by small bulbs."""
    w, h = WINDOW[2] - WINDOW[0], WINDOW[3] - WINDOW[1]; S = Sheet(w, h, 1536 / w, 5); s = S.px * 3; S.rgb[:] = 0; amber = A([1., .62, .27], 'f4')
    pale = A([1., .86, .60], 'f4')
    def lay(fn, col, k=1.): S.rgb += (A(col, 'f4') - S.rgb) * (S.draw(fn) * k)[..., None]
    x0, x1, y0, y1 = .112, w - .006, .006, h - .006; m = np.clip((S.x - x0 + .004) * S.px, 0, 1) * np.clip((x1 + .002 - S.x) * S.px, 0, 1)
    lamps = sum(np.exp(-((S.x - lerp(x0, x1, q)) / .034) ** 2) for q in (.12, .5, .88))
    S.rgb += (m * (.030 + .075 * lamps * np.exp(-((S.y - h * .5) / .020) ** 2)))[..., None] * amber
    X = lambda q: lerp(x0 + .012, x1 - .010, q); T1, T2 = [], []
    def scale(d, k):
        for i in range(0, 101):
            x = X(i / 100); e = .0040 if i % 10 == 0 else .0028 if i % 5 == 0 else .0017
            d.line([(x * k, .0205 * k), (x * k, (.0205 - e) * k)], fill=255, width=max(int(.00032 * k), 1))
        for i in range(0, 61):
            x = X(i / 60); e = .0036 if i % 10 == 0 else .0016
            d.line([(x * k, .0345 * k), (x * k, (.0345 + e) * k)], fill=255, width=max(int(.00032 * k), 1))
        for i in range(11): d.text((X(i / 10) * k, .0125 * k), str(88 + 2 * i), font=font('inter', .0052 * k), fill=255, anchor='mm')
        for i, t in enumerate(('54', '60', '70', '80', '100', '130', '160')):
            d.text((X(i / 6) * k, .0430 * k), t, font=font('inter', .0048 * k), fill=255, anchor='mm')
        for y, t in ((.0125, 'fm'), (.0430, 'am')): d.text(((x0 + .0035) * k, y * k), t, font=font('interb', .0046 * k), fill=255, anchor='mm')
        d.line([(X(0) * k, .0275 * k), (X(1) * k, .0275 * k)], fill=150, width=max(int(.0003 * k), 1))
    g = S.draw(scale); S.rgb += (blur(g, 5) * .35)[..., None] * amber; S.rgb = np.maximum(S.rgb, g[..., None] * pale * (.62 + .30 * lamps[..., None]))
    xp = X(.385); S.rgb += (np.exp(-np.abs(S.x - xp) / .0022) * .30 * (S.y > .008) * (S.y < h - .008))[..., None] * A([1, .22, .06], 'f4')
    lay(lambda d, k: d.line([(xp * k, .0075 * k), (xp * k, (h - .0075) * k)], fill=255, width=int(.0009 * k)), (1., .30, .10))
    lay(lambda d, k: d.ellipse([(x1 - .0075) * k, .0255 * k, (x1 - .0035) * k, .0295 * k], fill=255), (1., .25, .10))
    q = np.hypot(S.x - x1 + .0055, S.y - .0275); S.rgb += (np.exp(-(q / .004) ** 2) * .35)[..., None] * A([1, .2, .05], 'f4')
    for i, lv in enumerate((-.30, -.12)):
        a, b = .005 + i * .053, .054 + i * .053; c = (a + b) / 2; t, u = .0065, h - .0065
        m = np.clip((S.x - a) * S.px, 0, 1) * np.clip((b - S.x) * S.px, 0, 1) * np.clip((S.y - t) * S.px, 0, 1) * np.clip((u - S.y) * S.px, 0, 1)
        gl = .50 + .55 * np.exp(-(((S.x - c) / .022) ** 2 + ((S.y - u + .002) / .024) ** 2)) - .22 * np.clip((t + .010 - S.y) / .010, 0, 1)
        f = (gl[..., None] * A([1., .70, .33], 'f4')) * (1 + .02 * S.noise(3, 50))[..., None]; S.rgb = lerp(S.rgb, np.clip(f, 0, 1), m[..., None])
        px, py = c, u + .004
        pt = lambda ang, r: (px + r * math.sin(ang), py - r * math.cos(ang)); ang = lambda v: -.62 + 1.24 * v
        def sc(d, k):
            d.line([tuple(z * k for z in pt(ang(j / 30), .0305)) for j in range(22)], fill=255, width=int(.0005 * k))
            for j, n in zip((0, .16, .30, .43, .55, .68), ('20', '10', '7', '5', '3', '0')):
                p, q = pt(ang(j), .0305), pt(ang(j), .0335); d.line([p[0] * k, p[1] * k, q[0] * k, q[1] * k], fill=255, width=int(.0004 * k))
                z = pt(ang(j), .0362); d.text((z[0] * k, z[1] * k), n, font=font('inter', .0033 * k), fill=255, anchor='mm')
            d.text((c * k, (py - .0205) * k), 'VU', font=font('interb', .0054 * k), fill=255, anchor='mm')
            d.text(((a + .0025) * k, (u - .0035) * k), ('left', 'right')[i], font=font('inter', .0028 * k), fill=190, anchor='lm')
        lay(sc, (.10, .07, .05))
        lay(lambda d, k: (d.line([tuple(z * k for z in pt(ang(j / 30), .0305)) for j in range(21, 31)], fill=255, width=int(.0011 * k)),
            [d.text((pt(ang(j), .0362)[0] * k, pt(ang(j), .0362)[1] * k), n, font=font('inter', .0033 * k), fill=255, anchor='mm') for j, n in ((.84, '2'),
            (.98, '3'))]), (.62, .09, .04))
        v = ang(.5 + lv)
        lay(lambda d, k: d.line([*(z * k for z in pt(v, .0075)), *(z * k for z in pt(v, .0335))], fill=255, width=max(int(.0004 * k), 1)), (.06, .04, .03))
        e = np.minimum(np.minimum(S.x - a, b - S.x), np.minimum(S.y - t, u - S.y)); S.rgb *= (1 - .75 * np.exp(-(e / .0012) ** 2) * m)[..., None]
    S.rgb *= (1 - .06 * np.clip(S.noise(20, 60, octaves=5), 0, 1))[..., None]; _save('dial.png', S.rgb)

def dial():
    """The lit window. pbr() knows one colour of light only; here the picture itself shines: mat['pbr']['emit'] is its path (an emissive map)."""
    p, = _once(['dial.png'], _dial_map); fresh = 'library_dial' not in bpy.data.materials
    m = pbr('library_dial', color=p, rough=.28, coat=1., emit=(1., 1., 1.), emit_strength=GLOW)
    if fresh:
        nt = m.node_tree; b = nt.nodes['Principled BSDF']; n = nt.nodes.new('ShaderNodeTexImage'); n.image = image(p, True)
        nt.links.new(n.outputs['Color'], b.inputs['Emission Color'])
        k = json.loads(m['pbr']); k['emit'] = p; m['pbr'] = json.dumps(k)
    return m
GLOW = .30                                     # the dial of the receiver: a small lamp behind glass, no more


# ---- console -----------------------------------------------------------------------------------------------------------------------

RECEIVER_AT = (-.1775, .150, .5424)            # where the receiver stands in the console's bay (its origin: the middle of the back's lower edge)

def _leg(G, x, y, z1, lean, brass, wood=0):
    """A turned, tapering leg that leans outward by `lean` (dx, dy at the foot), shod in brass."""
    v0 = (x * 3.1 + y * 7) % 1; S = A([[1, 0, -lean[0] / z1, x + lean[0]], [0, 1, -lean[1] / z1, y + lean[1]], [0, 0, 1, 0], [0, 0, 0, 1]], 'f8'); f = .052
    r = lambda z: .0100 + .0085 * (z / z1) ** .85
    G.new().at(S).lathe([(r(f) - .0006, f), *[(r(z), z) for z in np.linspace(f + .001, z1, 5)]], 20, lambda s, a, q, z: (z / TILE + v0,
        a * .10 / TILE * 2 + v0), wood)
    m = metal_uv('brass')
    G.new().lathe([(.0001, 0), (.0072, 0), (.0086, .0014), (r(.004) + .0004, .004), (r(f) + .0007, f - .002), (r(f) + .0002, f - .0004), (r(f) - .0008, f)],
        20, lambda s, a, q, z: m(a * .9 + .05, s / .06 * .9 + .03), brass)
    G.at()

def console(leads=True):
    """The sideboard under the turntable: x -1.12..0.78, y -.24...24, top at z = .74, origin on the floor under the turntable. Seen from all sides.
    leads: two cables leave its back and lie on the floor behind it."""
    G, L, Q = Geo(), Geo(), Geo(); R = random.Random(12); F = TOP['fold']; x0, x1, y0, y1 = -1.12, .78, -.24, .24; zt = .74
    split = TOP['half'] / TOP['ax'] - 1.12 - F
    def tuv(p, right):          # where a point of the unfolded leaf lies in its picture
        col = (p[0] + 1.12 + F) * TOP['ax'] - (TOP['half'] if right else 0); row = (y1 + F - p[1]) * TOP['ay'] + (TOP['rows'] if right else 0)
        return col / 2048, 1 - row / 2048
    rc, r1, r2 = .009, .0052, .0035; plan = []      # the outline: rounded corners, and a point on each long side where the picture is cut
    for cx, cy, a in ((x1 - rc, y0 + rc, -90), (x1 - rc, y1 - rc, 0), (x0 + rc, y1 - rc, 90), (x0 + rc, y0 + rc, 180)):
        plan += [((cx, cy), (math.cos(math.radians(a + 90 * k / 4)), math.sin(math.radians(a + 90 * k / 4)))) for k in range(5)]
        if cy > 0 and cx > 0: plan.append(((split, y1 - rc), (0, 1)))
    plan.append(((split, y0 + rc), (0, -1)))
    prof = [(r1 * (1 - math.sin(t)), zt - r1 * (1 - math.cos(t)), (math.sin(t), math.cos(t)), r1 * t) for t in np.linspace(0, math.pi / 2, 5)]
    s1 = prof[-1][3] + .025 - r1 - r2
    prof += [(r2 * (1 - math.cos(t)), zt - .025 + r2 - r2 * math.sin(t), (math.cos(t), -math.sin(t)), s1 + r2 * t) for t in np.linspace(0, math.pi / 2, 4)]
    core = lambda c: (min(max(c[0], x0 + .02), x1 - .02), min(max(c[1], y0 + .02), y1 - .02)); m = len(plan)
    for j in range(m):
        (c, n), (d, k) = plan[j], plan[(j + 1) % m]; right = (c[0] + d[0]) / 2 > split
        P = lambda c, n, q: (c[0] + n[0] * (rc - q[0]), c[1] + n[1] * (rc - q[0]), q[1])
        U = lambda c, n, q: tuv((c[0] + n[0] * (rc - r1 + q[3]), c[1] + n[1] * (rc - r1 + q[3])), right)
        N = lambda n, q: (n[0] * q[2][0], n[1] * q[2][0], q[2][1])
        for q, w in zip(prof, prof[1:]):
            Q.add([[P(c, n, q), P(d, k, q), P(d, k, w), P(c, n, w)]], [[U(c, n, q), U(d, k, q), U(d, k, w), U(c, n, w)]],
                [[N(n, q), N(k, q), N(k, w), N(n, w)]])
        a, b, i, h = P(c, n, prof[0])[:2], P(d, k, prof[0])[:2], core(c), core(d)
        Q.add([[(*p, zt) for p in (a, b, h, i)]], [[tuv(p, right) for p in (a, b, h, i)]], [[(0, 0, 1)] * 4])
    for a, b, right in ((x0 + .02, split, False), (split, x1 - .02, True)):
        c = [(a, y0 + .02), (b, y0 + .02), (b, y1 - .02), (a, y1 - .02)]; Q.add([[(*p, zt) for p in c]], [[tuv(p, right) for p in c]], [[(0, 0, 1)] * 4])
    # case
    X0, X1, Y0, Y1, Z0, Z1 = x0 + .012, x1 - .012, y0 + .014, y1 - .012, .162, .7155; w = .022; f = Y0; p1, p2 = -.489, .135; shelf = .5244
    bd = lambda *a, **k: G.new().board(*a, **k)
    bd((X0, f, Z0), (X0 + w, Y1, Z1), 'z', R, .0018, 'Z'); bd((X1 - w, f, Z0), (X1, Y1, Z1), 'z', R, .0018, 'Z')
    bd((X0 + w, f, Z0), (X1 - w, Y1, Z0 + w), 'x', R, .0018, 'xX'); u = R.random()
    G.new().add([[(x, y, zt - .025) for x, y in ((x0 + .0035, y0 + .0035), (x1 - .0035, y0 + .0035), (x1 - .0035, y1 - .0035), (x0 + .0035, y1 - .0035))]],
        [[(x / TILE + u, y / TILE) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]], [[(0, 0, -1)] * 4], 0)
    for x in (p1, p2): bd((x - .009, f + .004, Z0 + w), (x + .009, Y1 - .02, Z1), 'z', R, .0015, 'zZY')
    bd((p1 + .009, f + .006, shelf), (p2 - .009, Y1 - .02, shelf + .018), 'x', R, .0015, 'xXY')
    bd((p2 + .009, f + .006, shelf), (X1 - w, Y1 - .02, shelf + .018), 'x', R, .0015, 'xXY')
    bd((X0 + w, Y1 - .016, Z0 + w), (X1 - w, Y1 - .010, Z1), 'x', R, .0008, 'xXzZ')                             # the back, seen from both sides
    hole = part_uv('ink')
    for cx in (-.30, .10):                                                                                  # where the leads go out
        b = metal_uv('brass')
        G.new().at(T(cx, Y1 - .010, .60) @ Rot(180, 'Z')).lathe([(.0215, 0), (.0215, .0016), (.0205, .0024), (.0165, .0024), (.0155, .0014), (.0155, .0004)],
            24, lambda s, a, q, z: b(a, s / .06), 1, about='-y')
        G.lathe([(.0157, .0006), (0, .0006)], 24, lambda s, a, q, z: hole(.5 + 0 * a, .5 + 0 * a), 2, about='-y'); G.at()
    if leads:
        for cx, dx, w in ((-.30, -.34, .0031), (.10, .22, .0024)):
            t = np.linspace(0, 1, 9)
            P = [(cx, Y1 - .012, .598), (cx + .002, Y1 + .006, .5985), (cx + .004, Y1 + .016, .588), (cx + .005, Y1 + .019,
                .565)] + [(cx + .006 + .010 * math.sin(q * 5), Y1 + .019 + .006 * math.sin(q * 3), lerp(.53, .045, q)) for q in t]
            P += [(cx + .010 + dx * .02, Y1 + .024, .016), (cx + dx * .10, Y1 + .032, w + .0006)] + [(cx + dx * (.10 + .9 * q),
                Y1 + .034 + .05 * math.sin(q * 4.2) * q, w) for q in np.linspace(.12, 1, 8)]
            G.new(); _tube(G, P, [(w, w)] * len(P), lambda s, a: hole(.5 + 0 * a, .5 + 0 * a), 2, 7, side=(.3, 1, .1))
    # tambour: half-round laths that run in a groove, a solid lath with a scooped grip at the end
    a, b = X0 + w, p1 - .009; grip = .030; n = 40; pw = (b - a - grip) / n; yy = f + .013; z0_, z1_ = Z0 + w, Z1
    for i in range(n):
        u, v = R.random(), R.random(); c = a + (i + .5) * pw; ar = arc(0, 0, pw * .5 - .0004, 196, 344, 5)
        for p, q, m0, m1, s0, s1 in crease([(-pw / 2, .0042)] + [(px, py * .72 + .0010) for px, py in ar] + [(pw / 2, .0042)], 50):
            G.add([[(c + p[0], yy + p[1], z0_), (c + q[0], yy + q[1], z0_), (c + q[0], yy + q[1], z1_), (c + p[0], yy + p[1], z1_)]],
                [[(z / TILE + u, s / TILE + v) for z, s in ((z0_, s0), (z0_, s1), (z1_, s1), (z1_, s0))]], [[(*m0, 0), (*m1, 0), (*m1, 0), (*m0, 0)]], 0)
        G.new()
    u, v = R.random(), R.random(); c0 = b - grip
    for p, q, m0, m1, s0, s1 in crease([(c0 + .0004, yy + .004), (c0 + .0004, yy - .008), (c0 + .0016, yy - .0095), (c0 + .007, yy - .0095),
        *[(c0 + .0155 + .0085 * math.cos(t), yy - .0095 + .0062 * math.sin(t)) for t in np.linspace(math.pi, 0, 7)], (b - .002, yy - .0095), (b - .0008,
        yy - .008), (b - .0008, yy + .004)], 32):
        G.add([[(p[0], p[1], z0_), (q[0], q[1], z0_), (q[0], q[1], z1_), (p[0], p[1], z1_)]],
            [[(z / TILE + u, s / TILE + v) for z, s in ((z0_, s0), (z0_, s1), (z1_, s1), (z1_, s0))]], [[(*m0, 0), (*m1, 0), (*m1, 0), (*m0, 0)]], 0)
    # drawer
    bd((p2 + .0112, f + .0015, shelf + .0202), (X1 - w - .0022, f + .021, Z1 - .0022), 'x', R, .0016, 'Y'); b = metal_uv('brass'); sp = metal_uv('spun')
    for k in (-.15, .15):
        cx = (p2 + X1 - .013) / 2 + k
        G.new().at(T(cx, f + .0016, (shelf + .018 + Z1) / 2)).lathe([(.0068, 0), (.0068, .0010), (.0044, .0024), (.0040, .0070), (.0066, .0106), (.0104,
            .0128), (.0112, .0142), (.0108, .0154), (.0092, .0161), (.0001, .0164)], 24, lambda s, a, q, z: b(.05 + a * .9, .05 + s / .06 * .9), 1,
            about='-y')
    G.at()
    # what it stands on
    for y in (-.150, .150): bd((X0 + .10, y - .011, .124), (X1 - .10, y + .011, Z0 + .0005), 'x', R, .0016, 'Z')
    for x in (X0 + .15, X1 - .15): bd((x - .011, -.139, .124), (x + .011, .139, Z0 + .0005), 'y', R, .0016, 'yYZ')
    for sx, x in ((-1, X0 + .15), (1, X1 - .15)):
        for sy in (-1, 1): _leg(G, x, sy * .150, .1625, (sx * .020, sy * .024), 1)
    # records
    ry = f + .030; fl = Z0 + w + .0005
    _records(L, R, p1 + .0105, p2 - .0095, ry, fl, 0, True, 0, 3); _records(L, R, p2 + .0105, p2 + .53, ry, fl, 0, True, 6, 2)
    return [Q.build('console.top', [_top()]), G.build('console.case', [walnut(), metal(), parts()]), L.build('console.records', [records_material()])]


# ---- hi-fi -------------------------------------------------------------------------------------------------------------------------

def _round(cell, size):
    """Texture coordinates for a turned front: its picture laid flat on it, `size` metres of it."""
    return lambda s, a, q, z: cell(.5 + q * np.cos(a * 2 * math.pi) / size, .5 + q * np.sin(a * 2 * math.pi) / size)

def _index(G, M, r, d, turn, mat):
    b = metal_uv('black'); G.new().at(M @ Rot(turn, 'Y')); w = max(.0004, r * .035)
    G.add([[(-w, -d, r * .45), (w, -d, r * .45), (w, -d, r * .90), (-w, -d, r * .90)]], [[b(.4, .4), b(.6, .4), b(.6, .6), b(.4, .6)]], [[(0, -1, 0)] * 4],
        mat)
    G.at()

def _knob(G, x, y, z, r, d, mat, turn=0, ribs=32):
    """A turned knob on a front at y: a skirt, a knurled grip, a dished, spun end and an index line."""
    M = T(x, y, z); G.new().at(M); m = metal_uv('silver'); seg = 48 if r > .015 else 28; side = lambda s, a, q, z: m(a * .9 + .05, .05 + s / .05 * .9)
    G.lathe([(r * 1.08, 0), (r * 1.08, .0014), (r * 1.05, .0022), (r * .96, .0026)], seg, side, mat, about='-y')
    n = ribs * 2; t = np.linspace(0, 2 * math.pi, n + 1); q = r * (1 - .055 * (np.arange(n + 1) % 2)); h0, h1 = .0024, d - .0016
    P = np.stack([np.stack([k * q * np.cos(t), np.full(n + 1, -h), k * q * np.sin(t)], -1) for k, h in ((1, h0), (.985, h1))])
    P = np.stack([P[0, :-1], P[0, 1:], P[1, 1:], P[1, :-1]], 1)
    N = unit(np.cross(P[:, 1] - P[:, 0], P[:, 3] - P[:, 0])); N *= np.sign((N * P.mean(1) * A([1, 0, 1])).sum(1, keepdims=True))
    u = np.arange(n) / n * .9 + .05
    G.add(P, [[m(v, .1), m(v, .1), m(v, .5), m(v, .5)] for v in u], np.repeat(N[:, None], 4, 1), mat)
    G.lathe([(r * .985, h1), (r * .955, d - .0005), (r * .91, d), (r * .84, d), (r * .80, d - .0005), (r * .4, d - .0009), (.00001, d - .0010)], seg,
        _round(metal_uv('spun'), .050 * r / .024), mat, about='-y')
    _index(G, M, r, d + .0001, turn, mat)

def receiver():
    """A silver-faced receiver of the seventies, .48 x .15 x .36, on four feet; back at y = 0."""
    G = Geo(); R = random.Random(3); W, D = .24, .36; yf = -D + .028; z0 = .014; z1 = z0 + .001 + FH
    for s in (-1, 1): x = s * (W - .018); G.new().board((min(x, s * W), yf - .004, .010), (max(x, s * W), -.006, .150), 'y', R, .0022, '')
    X = lambda u: -FW / 2 + u; Z = lambda v: z0 + .001 + v; fu = metal_uv('face'); pt = lambda u, v, y=yf: (X(u), y, Z(v))
    uv = lambda u, v: fu(u / FW, v / FH); a, b, c, d = WINDOW
    us, vs = [0, a, c, FW], [0, b, d, FH]
    for i in range(3):
        for j in range(3):
            if (i, j) == (1, 1): continue
            q = [(us[i], vs[j]), (us[i + 1], vs[j]), (us[i + 1], vs[j + 1]), (us[i], vs[j + 1])]
            G.add([[pt(*p) for p in q]], [[uv(*p) for p in q]], [[(0, -1, 0)] * 4], 1)
    e, dp = .0016, .0030; o = [(a, b), (c, b), (c, d), (a, d)]; n = [(a + e, b + e), (c - e, b + e), (c - e, d - e), (a + e, d - e)]; ch = metal_uv('chrome')
    for i, nn in enumerate(((0, .8), (-.8, 0), (0, -.8), (.8, 0))):
        j = (i + 1) % 4
        G.new().add([[pt(*o[i]), pt(*o[j]), pt(*n[j], yf + dp), pt(*n[i], yf + dp)]], [[ch(.1, .1), ch(.9, .1), ch(.9, .2), ch(.1, .2)]],
            [[(nn[0], -.6, nn[1])] * 4], 1)
    G.new().add([[pt(*p, yf + dp) for p in n]], [[((p[0] - a) / (c - a), (p[1] - b) / (d - b)) for p in n]], [[(0, -1, 0)] * 4], 2)
    g = metal_uv('silver')
    G.new().add([[pt(0, FH), pt(FW, FH), pt(FW, FH, yf + .004), pt(0, FH, yf + .004)], [pt(0, 0), pt(FW, 0), pt(FW, 0, yf + .004), pt(0, 0, yf + .004)]],
        [[g(0, .1), g(1, .1), g(1, .15), g(0, .15)]] * 2, [[(0, 0, 1)] * 4, [(0, 0, -1)] * 4], 1)
    v = part_uv('vent'); k = part_uv('ink'); w = W - .018; y0 = yf + .004
    blk = lambda P, N: G.new().add([P], [[k(.1, .1), k(.9, .1), k(.9, .9), k(.1, .9)]], [[N] * 4], 3)
    G.new().add([[(-w, y0, z1), (w, y0, z1), (w, -.006, z1), (-w, -.006, z1)]], [[v(0, 0), v(1, 0), v(1, 1), v(0, 1)]], [[(0, 0, 1)] * 4], 3)
    blk([(-w, -.006, z0), (w, -.006, z0), (w, -.006, z1), (-w, -.006, z1)], (0, 1, 0))
    blk([(-w, y0, z0), (w, y0, z0), (w, -.006, z0), (-w, -.006, z0)], (0, 0, -1))
    for sx in (-1, 1):
        for y in (yf + .035, -.045):
            G.new().at(T(sx * .185, y, 0)).lathe([(.0125, .0), (.0135, .0015), (.0145, .0145)], 14, lambda s, a, q, z: k(a, .5), 3); G.at()
    for x, z, r, q, name, kind in KNOBS:
        _knob(G, X(x), yf, Z(z), r, q, 1, dict(tone=R.uniform(-25, 25), vol=-62, sel4=-20, sel5=-30, big=20)[kind], dict(big=60, vol=48).get(kind, 30))
    for i, (x, z, _) in enumerate(LEVERS):              # bat levers in their slots
        G.new().at(T(X(x), yf, Z(z))).lathe([(.0052, 0), (.0052, .0008), (.0040, .0018), (.0030, .0020)], 16, lambda s, a, q, z: g(a, s / .05), 1, about='-y')
        G.at(T(X(x), yf, Z(z)) @ Rot((24, -24, 24)[i], 'X')).lathe([(.0013, .0004), (.0015, .006), (.0021, .0125), (.0019, .0140), (.0010, .0148), (.00001,
            .0150)], 10, lambda s, a, q, z: g(a, s / .05), 1, about='-y')
        G.at()
    G.new().at(T(X(.061), yf, Z(.034))).lathe([(.0062, 0), (.0062, .0010), (.0055, .0016), (.0036, .0016), (.0034, .0008)], 18, lambda s, a, q, z: g(a,
        s / .05), 1, about='-y')
    G.lathe([(.0035, .0009), (.00001, .0009)], 18, lambda s, a, q, z: k(.5 + 0 * a, .5 + 0 * a), 3, about='-y'); G.at()
    G.new().box((X(.0205), yf - .0065, Z(.0285)), (X(.0335), yf, Z(.0395)), lambda a_, P: np.stack(g((P[:, 0] - X(.02)) / .08 + .1, (P[:,
        2] - Z(.028)) / .05 + .1), -1), .0011, 'Y', 1)
    return [G.build('receiver', [walnut(), metal(), dial(), parts()])]

def _holed(G, rect, holes, y, uv, mat):
    """A board in the plane y = const with round holes, facing -y: rect (x0, z0, x1, z1), holes [(x, z, r, its own rect)] that tile it."""
    for x, z, r, (x0, z0, x1, z1) in holes:
        t = sorted({*np.round(np.linspace(0, 2 * math.pi, 49)[:-1], 9), *[round(math.atan2(b - z, a - x) % (2 * math.pi), 9) for a in (x0, x1) for b in (z0,
            z1)]})
        t.append(t[0] + 2 * math.pi); I, O = [], []
        for a in t:
            c, s = math.cos(a), math.sin(a)
            k = min(((x1 - x) if c > 0 else (x0 - x)) / c if abs(c) > 1e-9 else 9, ((z1 - z) if s > 0 else (z0 - z)) / s if abs(s) > 1e-9 else 9)
            I.append((x + r * c, y, z + r * s)); O.append((x + k * c, y, z + k * s))
        for i in range(len(t) - 1): q = [I[i], O[i], O[i + 1], I[i + 1]]; G.add([q], [[uv(p[0], p[2]) for p in q]], [[(0, -1, 0)] * 4], mat)

def speaker(stand=True):
    """A three-way loudspeaker, .36 x .62 x .30, walnut round a black baffle, leaning back a little on a low walnut stand (.17 high)."""
    G = Geo(); R = random.Random(9); W, H, D = .18, .62, .30; t = .019; rec = .011; walls = lambda *a, **k: G.new().board(*a, **k)
    if stand: tilt = 5.5; base = T(0, -.018, .148) @ Rot(-tilt, 'X')
    else: base = np.eye(4)
    def at(M=None): G.at(base if M is None else base @ M)
    # case: outer skin, a mitred lip in front, the recess
    at(); u, v = R.random(), R.random(); r = .0022; o = [(-W, 0), (W, 0), (W, H), (-W, H)]; nn = [(0, -1), (1, 0), (0, 1), (-1, 0)]
    per = [0, 2 * W, 2 * W + H, 4 * W + H, 4 * W + 2 * H]
    # the veneer runs round the case as one leaf, the grain front to back... laid along each side
    for i in range(4):
        a, b = o[i], o[(i + 1) % 4]; n = nn[i]; d = unit(A(b, 'f8') - a); L = np.linalg.norm(A(b, 'f8') - a)
        f = lambda p, y, i=i: ((per[i] + p) / TILE + u, y / TILE + v)
        q = lambda p, y, out: (lambda c: (c[0], y, c[1]))(A(a) + d * p + A(n) * out); N = (n[0], 0, n[1]); F = (0, -1, 0); B = (0, 1, 0)
        G.add([[q(r, -D + r, 0), q(L - r, -D + r, 0), q(L - r, -r, 0), q(r, -r, 0)]], [[f(r, -D), f(L - r, -D), f(L - r, 0), f(r, 0)]], [[N] * 4], 0)
        # front arris
        G.add([[q(r, -D + r, 0), q(L - r, -D + r, 0), q(L - r, -D, -r), q(r, -D, -r)]], [[f(r, -D), f(L - r, -D), f(L - r, -D - r), f(r, -D - r)]],
            [[N, N, F, F]], 0)
        G.add([[q(r, -D, -r), q(L - r, -D, -r), q(L - t, -D, -t), q(t, -D, -t)]], [[f(r, -D - r), f(L - r, -D - r), f(L - t, -D - t), f(t, -D - t)]],
            [[F] * 4], 0)
        G.new().add([[q(t, -D, -t), q(L - t, -D, -t), q(L - t, -D + rec, -t), q(t, -D + rec, -t)]],
            [[f(t, -D - t), f(L - t, -D - t), f(L - t, -D - t - rec), f(t, -D - t - rec)]], [[(-n[0], 0, -n[1])] * 4], 0)
        G.new().add([[q(r, -r, 0), q(L - r, -r, 0), q(L - r, 0, -r), q(r, 0, -r)]], [[f(r, 0), f(L - r, 0), f(L - r, r), f(r, r)]], [[N, N, B, B]], 0)
        m = nn[(i + 1) % 4]; M_ = (m[0], 0, m[1])
        G.new().add([[q(L - r, -D + r, 0), q(L, -D + r, -r), q(L, -r, -r), q(L - r, -r, 0)]], [[f(L - r, -D), f(L, -D), f(L, 0), f(L - r, 0)]],
            [[N, M_, M_, N]], 0)
        c = q(L - r, -D + r, 0)
        G.add([[c, q(L, -D + r, -r), q(L - r, -D, -r), q(L - r, -D, -r)]], [[f(L - r, -D), f(L, -D), f(L - r, -D - r), f(L - r, -D - r)]], [[N, M_, F, F]], 0)
    G.new().add([[(-W + r, 0, r), (W - r, 0, r), (W - r, 0, H - r), (-W + r, 0, H - r)]],
        [[(z / TILE + u, x / TILE + v) for x, z in ((-W, 0), (W, 0), (W, H), (-W, H))]], [[(0, 1, 0)] * 4], 0)
    # baffle and drivers
    y = -D + rec; bu = part_uv('baffle'); B0, B1, C0, C1 = -W + t, W - t, t, H - t; uv = lambda x, z: bu((x - B0) / (B1 - B0), (z - C0) / (C1 - C0))
    wz, mz, tz = C0 + .1575, C0 + .400, C0 + .513; mx, tx = -.070, -.070; zs = [C0, C0 + .315, C0 + .4625, C1]; G.new()
    _holed(G, None, [(0, wz, .150, (B0, zs[0], B1, zs[1])), (mx, mz, .0655, (B0, zs[1], .020, zs[2])), (tx, tz, .040, (B0, zs[2], .020, zs[3]))], y, uv, 2)
    q = [(.020, zs[1]), (B1, zs[1]), (B1, zs[3]), (.020, zs[3])]; G.add([[(a, y, b) for a, b in q]], [[uv(*p) for p in q]], [[(0, -1, 0)] * 4], 2)
    ch, sv, k = metal_uv('chrome'), metal_uv('silver'), part_uv('ink')
    flat = lambda name, size: _round(part_uv(name), size)
    def ring(r0, r1, h, seg):
        G.new().lathe([(r1, .0002), (r1, h * .6), *[(r1 - h * .4 * (1 - math.cos(q)), h * .6 + h * .4 * math.sin(q)) for q in (.8, 1.57)], (r0 + .001, h),
            (r0, h * .8), (r0, -.002)], seg, lambda s, a, q, z: ch(a * .8 + .1, s / .03 * .8 + .1), 1, about='-y')
    roll = lambda r0, r1, h, n=5: [((r0 + r1) / 2 + (r1 - r0) / 2 * math.cos(q), h * math.sin(q)) for q in np.linspace(0, math.pi, n + 1)]
    cone = lambda r0, r1, dp, n=4: [(lerp(r0, r1, q), -.0008 - dp * (1 - (1 - q) ** 1.35) ** .92) for q in np.linspace(0, 1, n + 1)]
    cap = lambda r, h, up, n=4: [(r * math.cos(q), h + up * math.sin(q)) for q in np.linspace(0, math.pi / 2, n + 1)]
    at(T(0, y, wz))
    G.new().lathe([(.1525, .0002), (.1525, .0036), (.1515, .0046), (.1415, .0050), (.1395, .0042), (.1388, .0012)], 56, flat('woofer', .31), 2, about='-y')
    G.new().lathe(roll(.1165, .1388, .0075) + cone(.1162, .043, .050), 56, flat('woofer', .31), 2, 50, about='-y')
    G.new().lathe(cap(.0435, -.0506, .0170), 40, flat('woofer', .31), 2, 50, about='-y'); ring(.1525, .1572, .0034, 56)
    for i in range(8):
        q = math.radians(22.5 + 45 * i); at(T(.1466 * math.cos(q), y - .0048, wz + .1466 * math.sin(q)))
        G.new().lathe([(.0036, 0), (.0034, .0012), (.0020, .0020), (.00001, .0022)], 8, lambda s, a, q, z: sv(a, s / .05), 1, about='-y')
    at(T(mx, y, mz))
    G.new().lathe([(.0665, .0002), (.0665, .0024), (.0655, .0032), (.0560, .0034), (.0548, .0026), (.0545, .0008)], 40, flat('mid', .135), 2, about='-y')
    G.new().lathe(roll(.0442, .0545, .0040, 4) + cone(.0440, .0170, .0200, 3), 40, flat('mid', .135), 2, 50, about='-y')
    G.new().lathe(cap(.0174, -.0206, .0085, 3), 24, flat('mid', .135), 2, 50, about='-y'); ring(.0665, .0700, .0030, 40)
    at(T(tx, y, tz))
    G.new().lathe([(.0430, .0002), (.0430, .0022), (.0420, .0030), (.0300, .0030), (.0180, .0004), (.0142, -.0004)], 36, flat('tweeter', .09), 2, about='-y')
    G.new().lathe([(.0148, .0002), (.0140, .0012), *cap(.0132, .0008, .0100, 4)], 28, flat('tweeter', .09), 2, 50, about='-y'); ring(.0430, .0460, .0030, 36)
    for i in range(2): at(); _k = (B0 + LEVEL[0] + i * LEVEL[2], C0 + LEVEL[1]); M = base @ T(_k[0], y, _k[1]); _small_knob(G, M, .0098, .011, (-35, 20)[i])
    at(); bg = metal_uv('badge'); bx, bz = .0925, C0 + .545
    G.new().box((bx - .033, y - .0022, bz - .0085), (bx + .033, y, bz + .0085), lambda a,
        P: np.stack(bg((P[:, 0] - bx + .033) / .066, (P[:, 2] - bz + .0085) / .017), -1), .0007, 'Y', 1)
    # stand: two sledges and two rails
    G.at()
    if stand:
        for s in (-1, 1):
            x = s * .125; bd = lambda lo, hi, g, M=None, **kw: (G.new().at(M), G.board(lo, hi, g, R, .0025, **kw))
            bd((x - .012, -.285, 0), (x + .012, -.010, .030), 'y'); bd((x - .012, -.275, .029), (x + .012, -.243, .164), 'z', skip='zZ')
            bd((x - .012, -.052, .029), (x + .012, -.020, .150), 'z', skip='zZ'); bd((x - .012, -.292, -.0285), (x + .012, .004, -.0005), 'y', base)
        G.new().at(); G.board((-.1135, -.262, .090), (.1135, -.250, .120), 'x', R, .002, 'xX')
    G.at(); return [G.build('speaker', [walnut(), metal(), parts()])]

def _small_knob(G, M, r, d, turn):
    G.new().at(M).lathe([(r * 1.08, 0), (r * 1.08, .0012), (r, .0020), (r * .94, d - .0012), (r * .86, d), (r * .80, d - .0003), (.00001, d - .0006)], 28,
        _round(metal_uv('spun'), .024), 1, about='-y')
    _index(G, M, r, d + .0001, turn, 1)


# ---- sleeves, crate, things for table tops -------------------------------------------------------------------------------------------

def record_sleeve(i, open=False):
    """A record in its sleeve, standing upright, cover i (0..7) to the front; origin: the middle of its lower edge. open: the disc looks out on the right."""
    G = Geo(); R = random.Random(i + 40); n = 7; e = LP / 2; sp = R.randrange(SPINES); t = np.linspace(-1, 1, n); u, v = np.meshgrid(t, t)
    warp = .0012 * np.sin(u * 1.3 + i) * v
    b = (1 - u ** 2) * (1 - v ** 4) * .0026 + .0008                               # full of a record: bellied, flat at its edges
    c = _cover_uv(i, (u + 1) / 2, (v + 1) / 2); G.grid(np.stack([u * e, -b + warp, (v + 1) * e], -1), np.stack(c, -1), None, 0, (0, -1, 0))
    k = 7; q = lambda a, w: _cover_uv(k, a, w)                                    # the back: plain, in the colour of the series
    G.grid(np.stack([u * e, b + warp, (v + 1) * e], -1), np.stack(q(.30 + .10 * (u + 1), .70 - .02 * (v + 1)), -1), None, 0, (0, 1, 0))
    w = .0008; ys = lambda a, z: .0012 * math.sin(a * 1.3 + i) * z; lp = lambda a, z: _lp_uv(sp, a, z)
    for a, b_ in zip(t, t[1:]):
        for z, nz in ((LP, 1), (0, -1)):
            s = z / e - 1
            G.add([[(a * e, ys(a, s) - w, z), (b_ * e, ys(b_, s) - w, z), (b_ * e, ys(b_, s) + w, z), (a * e, ys(a, s) + w, z)]],
                [[lp(.2, .18), lp(.2, .24), lp(.8, .24), lp(.8, .18)]], [[(0, 0, nz)] * 4])
        for x, nx in ((-1, -1), (1, 1)):
            z0, z1 = (a + 1) * e, (b_ + 1) * e; k = (lambda z: z / LP) if x < 0 else (lambda z: .18 + .1 * z / LP)
            G.add([[(x * e, ys(x, a) - w, z0), (x * e, ys(x, a) + w, z0), (x * e, ys(x, b_) + w, z1), (x * e, ys(x, b_) - w, z1)]],
                [[lp(.1, k(z0)), lp(.9, k(z0)), lp(.9, k(z1)), lp(.1, k(z1))]], [[(nx, 0, 0)] * 4])
    if open:
        d, card, r = part_uv('disc'), part_uv('card'), .1508; cx = .034; a1 = math.acos((e - .0015 - cx) / r); y0 = .0012 * math.sin(1.3 + i) * 0
        T_ = np.linspace(-a1, a1, 15); G.new()
        duv = lambda x, z: d(.5 + .3 * math.atan2(z, x - cx), (math.hypot(x - cx, z) - .072) / .080)
        for a, b_ in zip(T_, T_[1:]):
            I = [(e - .0015, r * math.sin(k)) for k in (a, b_)]; O = [(cx + r * math.cos(k), r * math.sin(k)) for k in (a, b_)]
            for y, ny in ((-.0008, -1), (.0008, 1)):
                Q = [I[0], O[0], O[1], I[1]]; G.add([[(x, y, z + e) for x, z in Q]], [[duv(x, z) for x, z in Q]], [[(0, ny, 0)] * 4], 1)
            G.add([[(O[0][0], -.0008, O[0][1] + e), (O[1][0], -.0008, O[1][1] + e), (O[1][0], .0008, O[1][1] + e), (O[0][0], .0008, O[0][1] + e)]],
                [[d(.1, .98), d(.2, .98), d(.2, .99), d(.1, .99)]], [[(math.cos(a), -.4, math.sin(a)), (math.cos(b_), -.4, math.sin(b_)), (math.cos(b_), .4,
                math.sin(b_)), (math.cos(a), .4, math.sin(a))]], 1)
        G.new()                                                                 # the paper bag inside comes a little way along
        for y, ny in ((-.0011, -1), (.0011, 1)):
            G.add([[(e - .001, y, .006), (e + .011, y, .007), (e + .009, y, LP - .008), (e - .001, y, LP - .006)]],
                [[card(.2, 0), card(.6, 0), card(.6, 1), card(.2, 1)]], [[(0, ny, 0)] * 4], 1)
    return [G.build(f'sleeve.{i}', [records_material()] + ([parts()] if open else []))]

def record_crate():
    """A small slatted crate of records, .37 x .33 x .345 high over all, covers to the front, the last few tipped forward. Back at y = 0."""
    G = Geo(); R = random.Random(21); W, D, H = .182, .33, .232; o = part_uv('oak'); t = .010; pt = .020
    def slat(lo, hi, axis):
        k = R.random() * .6, R.random(); g = 'xyz'.index(axis); c = A(lo)
        def uv(a, P):
            P = P - c; b = [j for j in range(3) if j != g]; j = b[0] if a == b[1] else b[1] if a != g else b[1]
            return np.stack(o((P[:, g] / .36 * (1 if a != g else 0) + k[0] * (1 - (hi[g] - lo[g]) / .36 if a != g else 1) + (P[:,
                b[0]] * .5 if a == g else 0)), (P[:, j] / .30 + k[1] * .7) % .98), -1)
        G.new().box(lo, hi, uv, .0014, '', 1)
    for y in (-D, -t):
        [slat((-W + R.uniform(0, .0015), y, z + R.uniform(0, .002)), (W - R.uniform(0, .0015), y + t, z + .062), 'x') for z in (.012, .088, .166)]
    for x in (-W, W - t): [slat((x, -D + t + .0003, z + R.uniform(0, .002)), (x + t, -t - .0003, z + .062), 'y') for z in (.012, .088, .166)]
    for x in (-W + t + .0002, W - t - pt - .0002):
        for y in (-D + t + .0002, -t - pt - .0002): slat((x, y, 0), (x + pt, y + pt, H - .012), 'z')
    slat((-W + t + .001, -D + t + .001, .012), (W - t - .001, -t - .001, .020), 'x'); m = metal_uv('black')
    for y, ny in ((-D, -1), (0, 1)):                                              # nails
        for z in (.030, .056, .106, .132, .184, .210):
            for x in (-W + .019, W - .019):
                G.new().at(T(x + R.uniform(-.002, .002), y, z + R.uniform(-.002, .002)) @ Rot(0 if ny < 0 else 180, 'Z')).lathe([(.0021, .0001), (.0015,
                    .0005), (.00001, .0006)], 6, lambda s, a, q, z: m(.5 + 0 * a, .5 + 0 * a), 2, about='-y')
    G.at(); e = LP / 2; z0 = .0205
    def rec(y, deg, cover, full, near):            # a sleeve whose foot stands at y, leaning back by deg; full: its whole cover shows
        th = R.uniform(.0030, .0044); sp = R.randrange(SPINES); x = R.uniform(-.0006, .0006); lp = lambda a, z: _lp_uv(sp, a, z)
        G.new().at(T(x, y, z0) @ Rot(-deg, 'X')); h0 = 0 if full else LP - .05
        G.add([[(-e, 0, h0), (e, 0, h0), (e, 0, LP), (-e, 0, LP)], [(-e, 0, LP), (e, 0, LP), (e, th, LP), (-e, th, LP)], [(-e, 0, 0), (-e, th + .0006, 0),
            (-e, th + .0006, LP), (-e, 0, LP)], [(e, 0, 0), (e, th + .0006, 0), (e, th + .0006, LP), (e, 0, LP)]],
              [[_cover_uv(cover, 0, h0 / LP), _cover_uv(cover, 1, h0 / LP), _cover_uv(cover, 1, 1), _cover_uv(cover, 0, 1)], [lp(.2, .17), lp(.2, .29),
              lp(.8, .29), lp(.8, .17)], [lp(.1, 0), lp(.9, 0), lp(.9, 1), lp(.1, 1)], [lp(.3, .17), lp(.6, .17), lp(.6, .29), lp(.3, .29)]],
              [[(0, -1, 0)] * 4, [(0, -.3, 1), (0, -.3, 1), (0, .3, 1), (0, .3, 1)], [(-1, 0, 0)] * 4, [(1, 0, 0)] * 4], 0)
        h1 = 0 if near else LP - .05
        G.add([[(-e, th, h1), (e, th, h1), (e, th, LP), (-e, th, LP)]], [[lp(.4, .17), lp(.4, .29), lp(.6, .29), lp(.6, .17)]],
            [[(0, 1, 0)] * 4], 0)
        return th
    y, n, deg = -D + t + .020, 7, -11.; order = R.sample(range(8), 8)
    y0 = y + .052
    for k in range(n): y += rec(y0 + (y - (-D + t + .020)), deg, order[k % 8] if k else 0, k == 0, k == n - 1) + .0004; deg += R.uniform(.1, .7)
    y = y0 + (y + D - t - .020) + .012; deg = 1.5; k = 0
    while y < -t - .064: y += rec(y, deg, [2, 6, 3, 5, 1, 7, 4, 0][k % 8], k == 0, y > -t - .068) + .0004; deg += R.uniform(.05, .34); k += 1
    rec(y, deg, 0, False, True)
    G.at(); return [G.build('record_crate', [records_material(), parts(), metal()])]

def _tube(G, path, size, uv, mat, seg=10, side=(0, 1, 0), pad=0):
    """A bar bent along a path (points); size: (half height, half width) at each point; side: the direction its width lies in."""
    p = A(path, 'f8'); n = len(p); d = unit(np.gradient(p, axis=0)); b = np.tile(A(side, 'f8'), (n, 1)); a = unit(np.cross(b, d)); b = unit(np.cross(d, a))
    s = np.broadcast_to(A(size, 'f8'), (n, 2)); t = np.linspace(0, 2 * math.pi, seg + 1); c, q = np.cos(t), np.sin(t)
    P = p[:, None] + a[:, None] * (s[:, 0, None] * c)[..., None] + b[:, None] * (s[:, 1, None] * q)[..., None]
    N = unit(a[:, None] * (c / s[:, 0, None])[..., None] + b[:, None] * (q / s[:, 1, None])[..., None])
    L = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))])
    U = np.stack([np.stack(np.broadcast_arrays(*uv(L[i], np.linspace(0, 1, seg + 1))), -1) for i in range(n)])
    G.grid(P, U, N, mat)
    for i, k in ((0, -1), (-1, 1)):                                             # the ends
        for j in range(seg): G.add([[P[i, j], P[i, j + 1], p[i], p[i]]], [[U[i, j], U[i, j + 1], U[i, j], U[i, j]]], [[d[i] * k] * 4], mat)

def mug():
    """A stoneware mug of coffee, 9.4 cm high; origin at its foot, the handle to the right."""
    G = Geo(); g, k = part_uv('glaze'), part_uv('coffee'); h = .094; lv = .076; f = lambda s, a, r, z: g(a, z / h)
    out = [(.0001, .0022), (.0255, .0022), (.0270, .0002), (.0305, .0002), (.0322, .0016), (.0368, .0080), (.0396, .0160), (.0408, .0280), (.0410, .0480),
        (.0405, .0680), (.0402, .0860), (.0402, .0915), (.0396, .0934), (.0384, .0940)]
    G.lathe(out, 40, f, 0, 50)
    G.lathe([(.0384, .0940), (.0372, .0933), (.0366, .0915), (.0365, .0860), (.0366, lv - .002)], 40, lambda s, a, r, z: g(a, .74 + (z - lv) / h), 0, 50)
    G.new().lathe([(.0367, lv + .0007), (.0355, lv + .0001), (.0335, lv), (.00001, lv)], 40, _round(k, .0738), 0, 50)
    t = np.linspace(0, 1, 15); P = [(.0385 + .0335 * math.sin(math.pi * x) ** .72, 0, .0745 - .049 * x + .006 * math.sin(math.pi * x)) for x in t]
    w = (1 - np.sin(math.pi * t) ** .45); G.new()
    _tube(G, P, [(.0044 + .0042 * x, .0070 + .0046 * x) for x in w], lambda s, a: g(.10 + .16 * a, (.0745 - s * .5) / h), 0, 12)
    return [G.build('mug', [parts()])]

def open_book():
    """A book lying open, face up, .28 x .21; origin under its middle, its foot toward the reader at -y."""
    G = Geo(); L, H = .135, .205; b = next(q for q in books_atlas()[0] if q.get('cover') and q['kind'] == 'cloth' and q['h'] > .19)
    cv, pg = _cell('cover', b['id']), _cell('page', 1); n = 16; ys = np.linspace(-H / 2, H / 2, 4)
    for s, thick, name in ((-1, .0135, 'page0'), (1, .0095, 'page1')):
        m = part_uv(name); t = np.linspace(0, 1, n) ** 1.25
        z = .0042 + thick * (1 - np.exp(-t * 11)) + .0052 * np.exp(-((t - .20) / .13) ** 2) - .0022 * t ** 2; x = s * (L * t)
        wob = lambda y: 1 + .05 * math.sin(y * 21 + s) * t
        P = np.stack([np.stack([x, np.full(n, y), z * wob(y)], -1) for y in ys]); u = t if s > 0 else 1 - t
        G.new().grid(P, np.stack([np.stack(m(u, np.full(n, (y + H / 2) / H)), -1) for y in ys]), None, 0, (0, 0, 1))
        for y, ny in ((-H / 2, -1), (H / 2, 1)):
            zz = z * wob(y); q = lambda i, top: pg((zz[i] if top else 0) / .06 + .02, abs(x[i]) / .25)
            for i in range(n - 1):
                G.add([[(x[i], y, .0032), (x[i + 1], y, .0032), (x[i + 1], y, zz[i + 1]), (x[i], y, zz[i])]], [[q(i, 0), q(i + 1, 0), q(i + 1, 1), q(i, 1)]],
                    [[(0, ny, 0)] * 4], 1)
        for y0, y1 in zip(ys, ys[1:]):
            z0, z1 = z[-1] * wob(y0)[-1], z[-1] * wob(y1)[-1]
            G.add([[(s * L, y0, .0032), (s * L, y1, .0032), (s * L, y1, z1), (s * L, y0, z0)]],
                [[pg(.02, (y0 + H / 2) / .25), pg(.02, (y1 + H / 2) / .25), pg(z1 / .06, (y1 + H / 2) / .25), pg(z0 / .06, (y0 + H / 2) / .25)]],
                [[(s, 0, 0)] * 4], 1)
        w = L + .0035; a, c = sorted((s * .006, s * w))
        G.new().box((a, -H / 2 - .0035, .0002), (c, H / 2 + .0035, .0031), lambda ax, P: np.stack(cv(abs(P[:, 0]) / w * .9 + .05, (P[:,
            1] + H / 2) / H * .9 + .05), -1), .0008, 'z', 1)
    G.new().box((-.0062, -H / 2 - .0033, .0001), (.0062, H / 2 + .0033, .0022), lambda ax, P: np.stack(cv(P[:, 0] + .1, (P[:, 1] + H / 2) / H * .9 + .05),
        -1), .0005, 'z', 1)
    return [G.build('open_book', [parts(), books_material()])]

def reading_stack(seed=0):
    """Three or four books left lying on a table, spines to the front; origin under the middle of the stack."""
    G = Geo(); st = _Stock(seed * 2 + 41); R = st.R; ok = lambda b: b.get('cover', 0) > 1000
    B = [st.one_of(ok) for _ in range(2)] + [st.one_of(lambda b: b['kind'] != 'paper' and .19 < b['h'] < .26 and b['t'] < .036 and b.get('cover')) for _ in range(R.choice([1, 2]))]
    B = [b for b in B if b]; B.sort(key=lambda b: -b['h'] * b['d']); z = 0; d = B[0]['d'] / 2
    for i, b in enumerate(B):
        _book(G, b, T(R.uniform(-.010, .010), R.uniform(-.008, .008), z) @ Rot(R.uniform(-9, 9), 'Z') @ T(0, -b['d'] / 2, 0) @ LYING(b), None, 'full', True,
            True, True)
        z += b['t'] + .0004
    G.at(); return [G.build('reading_stack', [books_material()])]

def matchbox():
    """A box of matches, 5.4 cm, a little open, with two matches beside it; origin under its middle."""
    G = Geo(); m, c, i = part_uv('match'), part_uv('card'), part_uv('ink'); L, W, H = .027, .018, .0148
    G.box((-L, -W, 0), (L, W, H), lambda a, P: np.stack(m((P[:, 0] + L) / (2 * L) * .72, (P[:, 1] + W) / (2 * W)) if a == 2 else m(.735 + .25 * (P[:,
        0] + L) / (2 * L), P[:, 2] / H) if a == 1 else c(P[:, 1] * 10 + .5, P[:, 2] * 3 + .3), -1), .0004, 'z')
    G.new().box((L - .002, -W + .0008, .0008), (L + .0075, W - .0008, H - .0008), lambda a, P: np.stack(c(P[:, 1] * 12 + .5, P[:, 2] * 3 + .3), -1), .0003,
        'x')
    w = part_uv('oak')
    for x, y, a in ((.004, -.030, 14), (.012, -.034, -9)):
        G.new().at(T(x, y, .0011) @ Rot(a, 'Z'))
        G.box((-.021, -.0010, -.0010), (.021, .0010, .0010), lambda ax, P: np.stack(w(P[:, 0] * 2.6 + .3, P[:, 1] * 3 + .4), -1), .0002, 'z')
        G.new().at(G.M @ T(.0205, 0, .0002) @ Rot(90, 'Y')).lathe([(.00001, -.0024), (.0012, -.0018), (.0016, -.0002), (.0013, .0014), (.00001, .0020)], 8,
            lambda s, a_, q, z: m(.70 + 0 * a_, .02 + 0 * a_), 0, 50)
    G.at(); return [G.build('matchbox', [parts()])]

def headphones():
    """Closed headphones of the seventies laid down on a table, .20 x .25; origin under their middle, the band away from the reader."""
    G = Geo(); k, ink = part_uv('skin'), part_uv('ink'); cr, sv, sp = metal_uv('chrome'), metal_uv('silver'), metal_uv('spun'); half = .078; rc = .044
    lie = T(0, -.085, rc + .001) @ Rot(-100, 'X')
    skin = lambda s, a, r, z: k((a * 3) % 1, s / .10)
    for s in (-1, 1):
        M = lie @ T(s * half, 0, 0) @ Rot(90 * s, 'Y') @ Rot(7, 'X'); G.new().at(M)                                         # +z of the cup points outward
        G.lathe([(.020, -.0205), (.026, -.0245), (.033, -.0250), (.0405, -.0215), (.0435, -.0150), (.0415, -.0080), (.0385, -.0066)], 32, lambda q, a, r,
            z: k((a * 4) % 1, q / .06), 0, 60)
        G.lathe([(.0204, -.0200), (.0200, -.0165), (.00001, -.0165)][::-1], 24, lambda q, a, r, z: ink(.5 + 0 * a, .5 + 0 * a), 0)
        G.new().lathe([(.0385, -.0075), (.0405, -.0065), (.0410, .0020), (.0400, .0040)], 32, lambda q, a, r, z: cr(a * .9 + .05, q / .03), 1)
        G.new().lathe([(.0400, .0036), (.0385, .0075), (.0330, .0118), (.0240, .0136)], 32, skin, 0, 50)
        G.new().lathe([(.0240, .0134), (.0236, .0146), (.0215, .0150), (.00001, .0142)], 28, _round(sp, .050), 1, 50)
    G.at(lie); top = .150; th = np.linspace(-1.38, 1.38, 23)
    arcp = lambda r, dz=0: [(r * math.sin(a), 0, top - .078 + dz + (r + .006) * math.cos(a)) for a in th]
    G.new(); _tube(G, arcp(.0790), [(.0042 + .0024 * math.cos(a * .9) ** 2, .0165) for a in th], lambda s, a: k((s / .10) % 1, a), 0, 12)
    for s in (-1, 1):
        for y in (-.0085, .0085):
            G.new(); x1 = .0790 * math.sin(1.33); z1 = top - .078 + .085 * math.cos(1.33)
            _tube(G, [(s * x1, y, z1 + .012), (s * (x1 + .003), y * 1.2, z1 - .020), (s * (half + .010), y * 2.6, .036), (s * (half + .009), y * 4.5, .014),
                (s * (half + .006), y * 4.85, .001)], [(.0013, .0013)] * 5, lambda q, a: cr(a * .9 + .05, .5 + 0 * a), 1, 8)
    G.at(); a = np.linspace(0, 1, 46); q = a * 2 * math.pi * 1.75; r = .062 + .010 * np.sin(q * 1.7)
    P = np.stack([-.012 + r * np.cos(q + 2.6) * 1.15 - .02 * a, .035 + r * np.sin(q + 2.6) * .8, .0021 + .0042 * np.clip(np.sin(q * .57), 0, 1) ** 2], -1)
    P[0] = (-half - .004, -.085, .0040); P[1] = (-half - .002, -.055, .0024); G.new()
    _tube(G, P, [(.0019, .0019)] * 46, lambda s, a: ink(.5 + 0 * a, .5 + 0 * a), 0, 6, side=(0, 0, 1))
    return [G.build('headphones', [parts(), metal()])]


# ---- previews ------------------------------------------------------------------------------------------------------------------------

def _scene():
    """The console with the receiver and a stand-in for the turntable, a bookcase behind it, a speaker and the crate, by lamplight."""
    from common import ph_pbr
    def move(objs, x, y, z=0., yaw=0., tip=0.):
        for o in objs:
            o.data.transform(Matrix.Translation((x, y, z)) @ Matrix.Rotation(math.radians(yaw), 4, 'Z') @ Matrix.Rotation(math.radians(tip), 4, 'X'))
        return objs
    def lamp(at, look, watt, size, colour):
        l = bpy.data.lights.new('lamp', 'AREA'); l.energy, l.size, l.color = watt, size, colour; o = bpy.data.objects.new('lamp', l)
        bpy.context.scene.collection.objects.link(o)
        o.location = at; o.rotation_euler = (Vector(look) - Vector(at)).to_track_quat('-Z', 'Y').to_euler()
    w = bpy.data.worlds.new('dusk'); bpy.context.scene.world = w; b = w.node_tree.nodes['Background']; b.inputs[0].default_value = (.05, .045, .05, 1)
    b.inputs[1].default_value = .35
    G = Geo(); G.add([[(-4, 1.7, 0), (4, 1.7, 0), (4, 1.7, 2.9), (-4, 1.7, 2.9)]], [[(0, 0)] * 4], [[(0, -1, 0)] * 4])
    G.build('wall', [pbr('preview_wall', (.30, .24, .18), rough=.9)])
    G = Geo(); q = [(-4, -4, 0), (4, -4, 0), (4, 1.7, 0), (-4, 1.7, 0)]; G.add([q], [[(x / 1.6, y / 1.6) for x, y, _ in q]], [[(0, 0, 1)] * 4])
    G.build('floor', [ph_pbr('old_wooden_floor_02')])
    console(); move(receiver(), *RECEIVER_AT); move(bookcase(1.15, 2.35, seed=1)[0], -1.05, 1.7); move(bookcase(.75, 2.35, seed=2)[0], .55, 1.7)
    move(speaker(), 1.42, .9, 0, -14); move(record_crate(), 1.12, .15, 0, -20)
    G = Geo(); G.board((-.225, -.175, TOP_Z + .012), (.225, .175, TOP_Z + .10), 'x', random.Random(1), .003); k = part_uv('disc')
    G.new().at(T(0, 0, TOP_Z + .10)).lathe([(.150, 0), (.1508, .012), (.1500, .014), (.0001, .014)], 72, lambda s, a, r, z: k(a, r / .15), 1); G.at()
    G.build('stand-in', [walnut(), parts()])
    move(mug(), .36, -.12, TOP_Z, 200); move(reading_stack(1), -.86, .02, TOP_Z, -8); move(record_sleeve(0), .56, .16, TOP_Z, -6, -11)
    lamp((-.95, -1.5, 1.75), (0, 0, .7), 22, .25, (1, .62, .32)); lamp((1.7, -1.9, 2.2), (0, .6, .8), 34, .5, (1, .62, .32))
    lamp((-2.4, .9, .6), (0, .5, .5), 16, .7, (1, .42, .15))

TOP_Z = .74
VIEWS = dict(scene=((.62, -2.15, 1.38), (.02, .3, .72), 46, .9), top=((-.50, -.66, 1.13), (-.44, .02, .74), 42, .6), spines=((-1.0, .35, 1.30),
    (-1.02, 1.5, 1.12), 40, 1.1), receiver=((-.04, -.86, .82), (-.17, -.2, .615), 30, .9),
             speaker=((1.12, -.25, .72), (1.40, .7, .46), 40, 1.1), side=((1.5, -2.0, 1.6), (.1, .4, .7), 46, .9), over=((.1, -.9, 1.0), (-.25, .6, .74), 50,
             .8))
if __name__ == '__main__':          # python library.py [folder] [view ...]
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(GEN, 'previews'); os.makedirs(out, exist_ok=True); reset(); _scene()
    for v in sys.argv[2:] or VIEWS: a, b, f, e = VIEWS[v]; preview(os.path.join(out, f'{v}.jpg'), a, b, f, (960, 540), 48, e)
