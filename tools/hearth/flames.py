"""How to run it: python flames.py wood room.blend DIR, then burn, shoot, measure and pack, as below (needs numpy, scipy, opencv, pillow, bpy, gcc and ffmpeg).

The flames of the log fire, worked out as gas and filmed; the page (js/hearth/fire.js) plays that film.

    wood    ROOM.blend DIR               the logs, the grate and the embers out of the room's model
    burn    DIR NAME CELL SECONDS [..]   the fire itself, with flames.c: DIR/NAME/v0000.npy and so on, 60 volumes a second. Goes on where it was stopped
    shoot   DIR NAME CELL [COUNT]        the camera: DIR/NAME-film.npz
    measure DIR NAME CELL                how fast it rises, how high it stands, how often it puffs
    pack    DIR NAME:FROM:N,.. OUT GAIN [QUALITY]   the cut: flame.webp, flame-way.webp and flame.json

The film on the page is two evenings of the same fire, five millimetres to a cell (some ten seconds a volume to burn and seven to shoot; both evenings
side by side, a thread each, take an hour and three quarters):

    burn  DIR f0 .005 4.6 sub=7 take=0        burn  DIR f1 .005 4.6 sub=7 take=1
    shoot DIR f0 .005 255                     shoot DIR f1 .005 255
    pack  DIR f0:0:128,f1:0:128 OUT 3100 92

Metres and seconds, real size and real gravity. Origin: middle of the firebox floor, x to the right, y into the chimney, z up (the page's z is -y)."""
import ctypes, json, math, os, subprocess, sys, time, warnings
import numpy as np
from scipy import ndimage as ndi

HERE = os.path.dirname(os.path.abspath(__file__))
FIREBOX = (-2.4, 3.955, .36)                                   # where that origin lies in the room (shell.py, room.py)
Y0, SIZE = -.26, (.80, .56, .92)                               # the box of air that is simulated: its front edge, and how wide, deep and high it is
MOUTH, LINTEL, BACK = -.145, .70, .305                         # the firebox: where its cheeks begin, how high its opening is, where its back wall stands

YAW, PITCH = 30., 5.5                                          # where it is filmed from: so far to the right of straight ahead and so far above, in degrees
CUT = (-.13, .0, .13)                                          # the three slabs of the film: the depths of their middles


def smooth(a, b, x): t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)


# ---------------------------------------------------------------- what stands in the way
def wood(blend, out):
    import bpy
    bpy.ops.wm.open_mainfile(filepath=blend); dg = bpy.context.evaluated_depsgraph_get(); keep = {}
    for name in ('fire_logs', 'fire_grate', 'fire_embers'):
        o = bpy.data.objects[name]; me = o.evaluated_get(dg).to_mesh(); me.calc_loop_triangles()
        V = np.array([tuple(o.matrix_world @ v.co) for v in me.vertices]) - FIREBOX; F = np.array([t.vertices[:] for t in me.loop_triangles])
        # corners that lie on one another belong together; then the pieces fall apart
        from scipy.sparse import coo_matrix; from scipy.sparse.csgraph import connected_components
        _, same = np.unique(np.round(V, 5), axis=0, return_inverse=True); same = same.ravel(); n = same.max() + 1; f = same[F]
        _, lab = connected_components(coo_matrix((np.ones(len(f) * 2), (np.r_[f[:, 0], f[:, 1]], np.r_[f[:, 1], f[:, 2]])), (n, n)), directed=False)
        keep[name + '_v'], keep[name + '_f'], keep[name + '_p'] = V.astype('f4'), F.astype('i4'), lab[f[:, 0]].astype('i4'); print(name, len(V), 'corners', lab.max() + 1, 'pieces')
    np.savez(os.path.join(out, 'wood.npz'), **keep)


def tree(V, F):
    from mathutils.bvhtree import BVHTree
    return BVHTree.FromPolygons([tuple(map(float, v)) for v in V], [tuple(map(int, f)) for f in F])


def inside(t, axes, idx, shape):
    """Which corners lie in a closed piece: crossings counted along x, y and z, two of three decide."""
    import bpy, mathutils; votes = np.zeros(shape, 'i1')
    for a in range(3):
        b, c = [q for q in range(3) if q != a]; way = mathutils.Vector([float(q == a) for q in range(3)])
        for ib in idx[b]:
            for ic in idx[c]:
                p = [0, 0, 0]; p[a] = float(axes[a][idx[a][0]]) - .01; p[b], p[c] = float(axes[b][ib]) + 1.3e-5, float(axes[c][ic]) + 1.7e-5; hits = []; o = mathutils.Vector(p)
                while len(hits) < 40:
                    e = t.ray_cast(o, way)
                    if e[0] is None: break
                    hits.append(e[0][a]); o = e[0] + way * 2e-5
                if len(hits) < 2: continue
                on = np.searchsorted(hits, axes[a][idx[a]]) % 2; at = [None] * 3; at[a], at[b], at[c] = idx[a], ib, ic; votes[at[2], at[1], at[0]] += on.astype('i1')
    return votes >= 2


def grid(h): return tuple(8 * round(s / h / 8 + .2) for s in SIZE)                 # eights, for the pressure's coarser grids


def solids(out, h):
    """Distance to each log, to the coals and to the walls, at the cells' corners."""
    path = os.path.join(out, f'solids-{h * 1e4:.0f}.npz')
    if os.path.exists(path): return dict(np.load(path))
    import bpy, mathutils; g = np.load(os.path.join(out, 'wood.npz')); nx, ny, nz = grid(h); x, y, z = (np.arange(nx + 1) - nx / 2) * h, Y0 + np.arange(ny + 1) * h, np.arange(nz + 1) * h; K = {}
    V, F, P = g['fire_logs_v'], g['fire_logs_f'], g['fire_logs_p']; logs = []
    for p in range(P.max() + 1):
        t = tree(V, F[P == p]); lo, hi = V[F[P == p]].reshape(-1, 3).min(0) - .05, V[F[P == p]].reshape(-1, 3).max(0) + .05; d = np.full((nz + 1, ny + 1, nx + 1), .05, 'f4')
        a, b, c = [np.nonzero((q >= l) & (q <= m))[0] for q, l, m in zip((x, y, z), lo, hi)]
        for k in c:
            for j in b:
                for i in a:
                    q = mathutils.Vector((x[i], y[j], z[k])); e = t.find_nearest(q, .05)
                    if e[0] is not None: d[k, j, i] = e[3]
        d = np.where(inside(t, (x, y, z), (a, b, c), d.shape), -d, d); logs.append(d); print('log', p, (d < 0).mean() * nx * ny * nz * h ** 3 * 1e3, 'litres', flush=True)
    V, F, P = g['fire_embers_v'], g['fire_embers_f'], g['fire_embers_p']; n = np.bincount(P); heap = n.argmax(); Zc, Yc, Xc = np.meshgrid(z, y, x, indexing='ij'); t = tree(V, F[P == heap]); bed = np.zeros((ny + 1, nx + 1), 'f4')
    for j in range(ny + 1):
        for i in range(nx + 1):
            e = t.ray_cast(mathutils.Vector((x[i], y[j], .3)), mathutils.Vector((0, 0, -1))); bed[j, i] = max(0, e[0].z) if e[0] is not None else 0
    coals = (Zc - bed[None]) * .85; seats = []
    for p in np.nonzero(n)[0]:
        if p == heap: continue
        v = V[np.unique(F[P == p])]; c = (v.min(0) + v.max(0)) / 2; r = float(np.mean(v.max(0) - v.min(0)) * .46); coals = np.minimum(coals, np.sqrt((Xc - c[0]) ** 2 + (Yc - c[1]) ** 2 + (Zc - c[2]) ** 2) - r); seats.append((*c, r))
    lean = .10 * np.maximum(0, (Zc - .32) / .61) ** 1.25; back = BACK - lean - Yc; half = .487 - (.487 - .345) * np.clip((Yc - MOUTH) / (BACK - MOUTH), 0, 1); cheek = np.where(Yc > MOUTH, (half - abs(Xc)) * .95, 1.)
    walls = np.minimum(np.minimum(back, cheek), np.where(Zc > LINTEL - .05, np.maximum(Yc - MOUTH, LINTEL - Zc), 1.))
    K = dict(logs=np.array(logs), coals=coals.astype('f4'), walls=walls.astype('f4'), seats=np.array(seats, 'f4')); np.savez_compressed(path, **K); return K


# ---------------------------------------------------------------- the gas
class Gas:
    """flames.c, one fire at a time."""
    def __init__(self, out, h, threads=2):
        src, lib = os.path.join(HERE, 'flames.c'), os.path.join(out, 'flames.so')
        if not os.path.exists(lib) or os.path.getmtime(lib) < os.path.getmtime(src): subprocess.run(['gcc', '-O3', '-march=native', '-mprefer-vector-width=512', '-ffast-math', '-fopenmp', '-shared', '-fPIC', '-o', lib, src, '-lm'], check=True)
        os.environ.setdefault('OMP_NUM_THREADS', str(threads)); self.c = c = ctypes.CDLL(lib); F, I = ctypes.c_float, ctypes.c_int; self.h, self.n = h, grid(h); nx, ny, nz = self.n; K = solids(out, h); self.K = K
        c.field.restype = ctypes.POINTER(F); c.set.argtypes = [ctypes.c_char_p, F]; c.init.argtypes = [I, I, I, F, ctypes.c_void_p, I, I]; P = ctypes.c_void_p
        c.step.argtypes = [F, I, P, P, I, P, P, I, P, P]; c.film.argtypes = [I, I] + [F] * 10 + [I, P, I, F, P]
        solid = np.ascontiguousarray(np.minimum(np.minimum(K['logs'].min(0), K['coals']), K['walls']), 'f4'); c.init(nx, ny, nz, h, solid.ctypes.data, round(LINTEL / h), round((MOUTH - Y0) / h))
        mid = lambda a: (a[1:, 1:, 1:] + a[:-1, 1:, 1:] + a[1:, :-1, 1:] + a[1:, 1:, :-1] + a[:-1, :-1, 1:] + a[:-1, 1:, :-1] + a[1:, :-1, :-1] + a[:-1, :-1, :-1]) / 8; c.view.argtypes = [P]; s = np.ascontiguousarray(mid(np.minimum(K['logs'].min(0), K['coals'])), 'f4'); c.view(s.ctypes.data)

    def set(self, **k): [self.c.set(a.encode(), b) for a, b in k.items()]
    def field(self, name):                                     # a view of the living numbers, ghosts and all, [z, y, x]
        nx, ny, nz = self.n; return np.ctypeslib.as_array(self.c.field(name.encode()), (nz + 2, ny + 2, nx + 2))
    def step(self, dt, src, much, hot, heat, sway):
        o = np.zeros(4, 'f4'); n = self.c.step(dt, len(src), src.ctypes.data, much.ctypes.data, len(hot), hot.ctypes.data, heat.ctypes.data, len(sway), sway.ctypes.data, o.ctypes.data); return n, o
    def film(self, w, h, x0, z0, px, pz, cut=CUT, yaw=YAW, pitch=PITCH, fine=.5, sub=1, tick=0.):
        a, p = math.radians(yaw), math.radians(pitch); cut = np.array(cut, 'f4'); pic = np.zeros((h, w, len(cut) + 4), 'f4')
        self.c.film(w, h, x0, z0, px, pz, -math.tan(a), -math.tan(p) / math.cos(a), Y0, .30, self.h * fine, Y0, len(cut), cut.ctypes.data, sub, tick, pic.ctypes.data); return pic


class Wood:
    """Where gas comes out of the logs, how much and when. It leaves them where they are hot: on the side of the embers and where two logs face each
    other, through patches and cracks that wax and wane on their own."""
    def __init__(self, g, watts=26000., seed=4, take=0):
        h = g.h; nx, ny, nz = g.n; mid = lambda a: (a[..., 1:, 1:, 1:] + a[..., :-1, 1:, 1:] + a[..., 1:, :-1, 1:] + a[..., 1:, 1:, :-1] + a[..., :-1, :-1, 1:] + a[..., :-1, 1:, :-1] + a[..., 1:, :-1, :-1] + a[..., :-1, :-1, :-1]) / 8
        logs = mid(g.K['logs']); fallen = [m for m in range(len(logs)) if not (logs[m, round(.08 / h):] < 0).any()]          # ends that fell off and lie on the hearth: burnt out
        order = np.sort(logs, 0); near, next_ = order[0], order[1]; own = logs.argmin(0); coals, walls = mid(g.K['coals']), mid(g.K['walls']); k, j, i = np.nonzero((near > 0) & (near < h) & (coals > 0) & (walls > 0)); rng = self.rng = np.random.default_rng(seed)
        self.at = ((i + 1) + (nx + 2) * ((j + 1) + (ny + 2) * (k + 1))).astype('i4'); p = self.p = np.stack([(i + .5 - nx / 2) * h, Y0 + (j + .5) * h, (k + .5) * h], -1).astype('f4'); self.own = own = own[k, j, i]
        n = np.stack(np.gradient(near)[::-1], -1)[k, j, i]; n /= np.linalg.norm(n, axis=-1, keepdims=True) + 1e-6; self.n = n; x, y, z = p.T
        bed = np.exp(-(x / .25) ** 2 - ((y - .01) / .17) ** 2); under = np.clip(-n[:, 2], 0, 1); face = np.exp(-next_[k, j, i] / .030); side = 1 - abs(n[:, 2])
        base = (.16 + 1.0 * under * bed + 1.2 * face * (.4 + .6 * bed) + .22 * side * bed) * smooth(.31, .20, abs(x + .01)); base[np.isin(own, fallen)] = 0; base *= (1 - .75 * smooth(.30, .36, z)) * (.62 + .75 * smooth(.02, .15, abs(x + .02)) + .8 * smooth(.04, .17, x)); self.base = base
        # the vents: places where the wood lets go of more than elsewhere
        V = 74; c = p[rng.choice(len(p), V, p=base ** 1.3 / (base ** 1.3).sum())]; r = rng.uniform(.010, .034, V); a = rng.lognormal(0, .55, V)
        front = np.nonzero((y < -.115) & (z > .085) & (z < .20) & (n[:, 1] < -.2) & (abs(x) < .23) & ~np.isin(own, fallen))[0]; low = rng.choice(front, 7) if len(front) else []; c = np.concatenate([c, p[low]]); r = np.r_[r, rng.uniform(.009, .017, len(low))]; a = np.r_[a, rng.uniform(1.3, 2.6, len(low))]; self.low = np.arange(V, V + len(low))
        d = ((p[:, None] - c[None]) ** 2).sum(-1); self.W = (np.exp(-d / r ** 2) * base[:, None] / (.35 + base[:, None])).astype('f4') * 1.6; self.a0 = a; self.c = c; self.tau = rng.uniform(.8, 2.8, len(a)); self.ou = rng.standard_normal(len(a)); self.all = rng.standard_normal(3)
        # how much: watts of burning, in kilos and litres of gas a second
        self.flow = watts / 15.5e6 / (1.177 * 300 / 620.); typ = (self.W * a).sum(1) + .10 * base; self.unit = self.flow / typ.sum() / h ** 3
        near = coals; k, j, i = np.nonzero((coals > 0) & (coals < h) & (logs.min(0) > 0) & (walls > 0)); X = (i + .5 - nx / 2) * h; Y = Y0 + (j + .5) * h; self.hot = ((i + 1) + (nx + 2) * ((j + 1) + (ny + 2) * (k + 1))).astype('i4')
        self.heat = (300 + 700 * np.exp(-(np.hypot(X / .26, (Y - .02) / .15)) ** 2.4)).astype('f4')
        W = self.waves = np.zeros((10, 9), 'f4'); self.amp = rng.normal(0, 1, (10, 3)) * .9; q = rng.standard_normal((10, 3)); q /= np.linalg.norm(q, axis=1, keepdims=True); W[:, 3:6] = q * 2 * np.pi / rng.uniform(.16, .7, (10, 1)); W[:, 6:9] = rng.uniform(0, 6.3, (10, 3)); self.wou = rng.standard_normal((10, 3)); self.turn = rng.normal(0, 5., (10, 3))
        rng = self.rng = np.random.default_rng(100 + take); self.ou = rng.standard_normal(len(a)); self.all = rng.standard_normal(3); W[:, 6:9] = rng.uniform(0, 6.3, (10, 3))          # the same wood, another evening
        self.c, self.r = c, r

    def __call__(self, dt):
        rng = self.rng; k = np.exp(-dt / self.tau); self.ou = self.ou * k + np.sqrt(1 - k * k) * rng.standard_normal(len(k)); ka = np.exp(-dt / np.array([.9, 2.5, .35])); self.all = self.all * ka + np.sqrt(1 - ka ** 2) * rng.standard_normal(3)
        a = self.a0 * np.exp(.62 * self.ou - .19) * smooth(-1.6, -.7, self.ou); much = (self.W @ a.astype('f4') + .10 * self.base) * self.unit * np.exp(.08 * self.all @ np.array([1, 1, .5]) - .01)
        kw = np.exp(-dt / .35); self.wou = self.wou * kw + np.sqrt(1 - kw * kw) * rng.standard_normal(self.wou.shape); self.waves[:, 6:9] += self.turn * dt; self.waves[:, 0:3] = self.amp * self.wou
        return much.astype('f4')


# ---------------------------------------------------------------- the burning
FPS = 60                                                       # volumes per second: the film shows every second one, the ones between tell how to get from one to the next
def burn(out, name, h, seconds, first=1.8, watts=26000., sub=None, threads=1, take=0, **how):
    """Lets it burn: `first` seconds unseen, then 60 volumes a second, each cut out where there is anything hot. Goes on where it stopped."""
    os.environ['OMP_NUM_THREADS'] = str(threads); os.environ['OMP_WAIT_POLICY'] = 'passive'; g = Gas(out, h, threads); g.set(**how); w = Wood(g, watts, take=take); sub = sub or math.ceil(5.2 / FPS / h / 2.35); dt = 1 / FPS / sub
    to = os.path.join(out, name); os.makedirs(to, exist_ok=True); keep = os.path.join(to, 'state.npz'); n0 = 0; F = 'uvwZqsP'
    if os.path.exists(keep):
        z = np.load(keep, allow_pickle=True); n0 = int(z['n'])
        for f in F: g.field(f)[:] = z[f]
        w.ou, w.all, w.wou, w.waves = z['ou'], z['all_'], z['wou'], z['waves']; w.rng = np.random.default_rng(1000 + n0 + take)
    log = open(os.path.join(to, 'log.txt'), 'a'); print('cells', g.n, 'steps a frame', sub, 'from', n0, file=log, flush=True); t0 = time.time(); a0 = -round(first * FPS)
    for n in range(n0 + a0, round(seconds * FPS)):
        for _ in range(sub): m = w(dt); k, o = g.step(dt, w.at, m, w.hot, w.heat, w.waves)
        if n >= 0:
            T = g.field('T'); hot = (T > 800) & (g.field('s') > 5e-4); box = []
            for ax in range(3):
                q = np.nonzero(hot.any(tuple(b for b in range(3) if b != ax)))[0]; box += [max(0, q[0] - 6), min(hot.shape[ax], q[-1] + 7)]
            c = tuple(slice(box[2 * i], box[2 * i + 1]) for i in range(3)); np.save(os.path.join(to, f'v{n:04d}.npy'), np.stack([g.field(f)[c] for f in 'uvwZqs']).astype('f2')); np.save(os.path.join(to, f'b{n:04d}.npy'), np.array(box))
        print(n, k, f'{o[0]:.1e} fastest {o[1]:.2f} light {o[2] * 1e6:.0f} soot radiates {o[3]:.0f} W gas {m.sum() * h ** 3 * 1e3:.2f} l/s  {(time.time() - t0) / (n - (n0 + a0) + 1):.1f} s', file=log, flush=True)
        if n % 20 == 19: np.savez(keep + '.tmp.npz', n=n + 1 - a0, ou=w.ou, all_=w.all, wou=w.wou, waves=w.waves, **{f: g.field(f) for f in F}); os.replace(keep + '.tmp.npz', keep)


class Shots:
    """The volumes again, one at a time, for the camera."""
    def __init__(self, out, name, h, threads=2):
        os.environ['OMP_NUM_THREADS'] = str(threads); os.environ['OMP_WAIT_POLICY'] = 'passive'; self.g = Gas(out, h, threads); self.to = os.path.join(out, name); self.n = len([f for f in os.listdir(self.to) if f[0] == 'v']); self.g.field('q')[:] = 0
        # nothing burns against the cold bricks: what is left standing there is a pocket the draught cannot reach
        q = solids(out, h)['walls']; q = sum(q[a:a + q.shape[0] - 1, b:b + q.shape[1] - 1, c:c + q.shape[2] - 1] for a in (0, 1) for b in (0, 1) for c in (0, 1)) / 8; self.off = np.pad(smooth(.002, .016, q), 1).astype('f4')
    def glow(self):
        """The cells with soot in them, how hot they are and how much they glow."""
        Z, q, s = [self.g.field(k) for k in 'Zqs']; on = np.nonzero(s > 1e-3); z = Z[on]; a, b = 300 + 1680 * z / .13, 1980 - 1360 * (z - .13) / .87; t = np.clip(.5 * (a + b - np.sqrt((b - a) ** 2 + 8100)) - q[on], 300, 2100)
        return on, t, s[on] * 300 / t * np.exp(-23980 * (1 / t - 1 / 1700))
    def __call__(self, n):
        v = np.load(os.path.join(self.to, f'v{n:04d}.npy')); b = np.load(os.path.join(self.to, f'b{n:04d}.npy')); c = tuple(slice(b[2 * i], b[2 * i + 1]) for i in range(3))
        for i, f in enumerate('uvwZqs'): a = self.g.field(f); a[:] = 0; a[c] = v[i]
        self.g.field('s')[:] *= self.off
        return self.g


# ---------------------------------------------------------------- the camera
FRAME = (-.365, .035, .42, .803); CELL = (256, 256)            # what is filmed: left, bottom, right, top on the upright plane through the fire's middle, and in how many points
def shoot(out, name, h, count=9999, threads=1, shutter=.0045):
    """Every volume through the camera: light in three slabs, and the light it gives to the room."""
    S = Shots(out, name, h, threads); N = min(S.n, count); W, H = CELL; x0, z0, x1, z1 = FRAME; L = np.zeros((N, H, W, 3), 'f2'); room = np.zeros((N, 3)); air = np.zeros((3, 12, 6, 10)); t0 = time.time()
    nx, ny, nz = S.g.n; x = (np.arange(nx + 2) - .5 - nx / 2) * h; side = np.clip(x / .2, -1, 1); share = np.stack([np.maximum(-side, 0), 1 - abs(side), np.maximum(side, 0)])
    for n in range(N):
        g = S(n); L[n] = g.film(W, H, x0, z0, (x1 - x0) / W, (z1 - z0) / H, fine=.37, sub=6, tick=shutter)[..., :3]
        on, _, j = S.glow(); room[n] = share[:, on[2]] @ j
        for c, f in enumerate('uvw'): A = g.field(f)[1:1 + nz // 12 * 12, 1:-1, 1:-1]; k1, j1, i1 = [np.linspace(0, d, m_ + 1).astype(int) for d, m_ in zip(A.shape, (12, 6, 10))]; air[c] += np.add.reduceat(np.add.reduceat(np.add.reduceat(A, k1[:-1], 0), j1[:-1], 1), i1[:-1], 2) / (np.diff(k1)[:, None, None] * np.diff(j1)[None, :, None] * np.diff(i1)[None, None]) / N
        if n % 10 == 0: print(n, 'of', N, f'{(time.time() - t0) / (n + 1):.1f} s', 'peak', float(L[n].max()), flush=True)
    w = Wood(S.g); k = np.argsort(-w.a0 * w.r ** 2)[:16]; vents = w.c[k][:, [0, 2, 1]] * [1, 1, -1]; np.savez(os.path.join(out, name + '-film.npz'), vents=vents, L=L, room=room, air=air)


def measure(out, name, h, every=2):
    """What can be held against real fires: a flame of this size rises with some two metres a second at half a metre, and puffs about 1.5 / sqrt(its width) times a second."""
    warnings.filterwarnings("ignore", "Mean of empty slice"); S = Shots(out, name, h, 1); nz = S.g.n[2]; z = (np.arange(nz + 2) - .5) * h; J, rise, quick = [], [], []
    for n in range(0, S.n, every):
        g = S(n); on, t, j = S.glow(); J.append(np.bincount(on[0], j, nz + 2)); hot = t > 900; k, w = on[0][hot], g.field('w')[on][hot]; there = np.bincount(k, minlength=nz + 2); rise.append(np.where(there < 20, np.nan, np.bincount(k, w, nz + 2) / np.maximum(there, 1)))
        quick.append([np.percentile(w[abs(k - a / h) < 3], 95) if (abs(k - a / h) < 3).sum() > 30 else np.nan for a in (.35, .45, .55, .65)])
    J, rise, quick = np.array(J), np.nanmean(rise, 0), np.nanmean(quick, 0)
    for a, b in zip((.35, .45, .55, .65), quick): print(f'{a} m up, hot gas rises with {np.nanmean(rise[int(a / h) - 2:int(a / h) + 3]):.1f} m/s, the fastest twentieth with {b:.1f}')
    high = np.array([np.interp((.5, .9, .99), np.cumsum(q) / q.sum(), z) for q in J]); print('below', high.mean(0).round(2), 'm lie 50, 90 and 99 % of the light; at the wildest moment below', high.max(0).round(2))
    for what, x in (('light', J.sum(1)), ('height', high[:, 2])):
        t = np.arange(len(x)); x = x / x.mean() - 1; x = x - np.polyval(np.polyfit(t, x, 3), t); P = abs(np.fft.rfft(x * np.hanning(len(x)), 4096)) ** 2; f = np.fft.rfftfreq(4096, every / FPS); on = (f > 1.2) & (f < 8); print(what, f'goes up and down by {x.std():.2f} of itself, most of all {f[on][P[on].argmax()]:.1f} times a second, between 1.2 and 8 on average {(f * P)[on].sum() / P[on].sum():.1f} times')


# ---------------------------------------------------------------- the cut
PEAK, POWER = 40., 2.8                                         # brightness as it is written down: light = PEAK * value ^ POWER
FOOT, FULL, HUE = .065, .75, .12 * np.array([(0., 1.), (.866, -.5), (-.866, -.5)])           # where lightness starts (colour needs some to stand on) and how much is added at most; the colour (Cb, Cr) of each slab, as far from each other as can be


def write(L, gain):
    """Light in three slabs (h, w, 3) to a picture: lightness = all of it, colour = its shares. The colour does not get darker with the flame and runs on a little
    beyond its edge, for the picture is packed with half as many points of colour, and at an edge the wrong share would draw the outline of one flame into another slab."""
    E = L.astype('f4') * gain; e = E.sum(-1); h, w = e.shape; Y, X = np.mgrid[0:h, 0:w]; rim = smooth(0, 1, np.clip(np.minimum.reduce([X, w - 1 - X, Y, h - 1 - Y]) - 2, 0, 6) / 6.) * smooth(0, 26, Y)
    # sharpened by what the page's cubic reading softens, but no further than its neighbours go
    v = np.clip(e / PEAK, 0, 1) ** (1 / POWER) * rim; f = ndi.spline_filter(v, 3, mode='nearest'); v = np.clip(v + .8 * (f - v), ndi.minimum_filter(v, 3), ndi.maximum_filter(v, 3)); v[v < .004] = 0
    half = lambda q: q.reshape(h // 2, 2, w // 2, 2, *q.shape[2:]).mean((1, 3)); far = lambda q, r: np.stack([ndi.gaussian_filter(q[..., k], r) for k in range(3)], -1)
    B = half(np.minimum(E, 8 * PEAK)); B = B + 1e-2 * far(B, .8) + 1e-5 * far(B, 2.5) + 1e-9; r = np.sqrt(B); r /= r.sum(-1)[..., None]           # as roots: what is a trace of one slab in another then stays one
    near = smooth(.02, .10, ndi.gaussian_filter(ndi.maximum_filter(half(v), 5), 1.)); return v * FULL + FOOT * ndi.zoom(near, 2, order=1, mode='nearest'), (r @ HUE) * near[..., None]


def webp(path, Y, C, quality):
    """Lightness and colour as they are, without the way through red, green and blue."""
    import subprocess; h, w = Y.shape; raw = np.concatenate([(16 + 219 * Y + .5).astype('u1').ravel()] + [np.clip(128 + 224 * C[..., k] + .5, 0, 255).astype('u1').ravel() for k in (0, 1)]).tobytes()
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-s', f'{w}x{h}', '-i', '-', '-frames:v', '1', '-c:v', 'libwebp', '-quality', str(quality), '-compression_level', '6', path], input=raw, check=True)


def swing(x):
    """As much as the flames give, one for one; only the wildest moments are held in, never less than two fifths of the mean or more than eight."""
    l = 1 + .6 * np.tanh((x - 1) / .6); return l / l.mean()


def level(room):
    """What the room gets of it: how much, and from where. Eased, for a room is lit by the whole fire and by its embers too."""
    a = ndi.gaussian_filter1d(room, .7, axis=0, mode='nearest'); all_ = a.sum(1) / a.sum(1).mean(); l = swing(all_)
    w = (a / a.sum(1, keepdims=True)); w = (w / w.mean(0)) ** .8; w = .12 + .88 * w / w.mean(0); return np.concatenate([l[:, None], w / w.sum(1, keepdims=True)], 1)


SLOW = 4                                                       # the motion picture is so much coarser
def motion(L, gain):
    """How the picture of the flames moves from one frame of the film to the next and to the one before, in points. That is not how fast the gas is: a flame
    stands on its log while the gas runs through it. It is read off the volume between two frames, so that halfway there the page shows what was really there."""
    import cv2; d = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); d.setFinestScale(1); d.setPatchSize(12); d.setPatchStride(4); d.setVariationalRefinementAlpha(12); d.setVariationalRefinementIterations(8)
    see = lambda l: (np.clip(l.astype('f4').sum(-1) * gain / PEAK, 0, 1) ** (1 / POWER) * 255).astype('u1'); P = [see(l) for l in L]; h, w = P[0].shape; out = np.zeros((2, (len(L) + 1) // 2, h // SLOW, w // SLOW, 2), 'f4')
    for n in range(0, len(L), 2):
        for k, m in enumerate((n + 1, n - 1)):
            if not 0 <= m < len(L): continue
            f = d.calc(P[n], P[m], None) * 2; b = np.maximum(P[n], cv2.remap(P[m], *np.moveaxis(np.stack(np.meshgrid(np.arange(w), np.arange(h)), -1).astype('f4') + f / 2, -1, 0), cv2.INTER_LINEAR)).astype('f4') + 1.; f = np.stack([ndi.gaussian_filter(f[..., c] * b, 1.5) / ndi.gaussian_filter(b, 1.5) for c in (0, 1)], -1)
            out[k, n // 2] = f.reshape(h // SLOW, SLOW, w // SLOW, SLOW, 2).mean((1, 3))
    return out


FADE, RISE, SOFT = 14, (.03, .475, .475), .18                    # a crossing: how many frames it takes, how high it has come (at its start, and growing with time and time squared) and how soft its edge is, in metres
def jumps(L, gain, ends, want=110):
    """Places where the film may go over to another moment. That one takes over from below, at the speed of the rising gas, so what counts is how much alike
    the two fires are at each height when the crossing passes there. ends: where each take ends."""
    N, fade = len(L), FADE; f = np.array([np.stack([ndi.gaussian_filter(np.clip(l[..., k].astype('f4') * gain / PEAK, 0, 1) ** (1 / POWER), 3)[::8, ::8] for k in range(3)], -1) for l in L]); usual = np.mean((f - f.mean(0)) ** 2)
    C = np.full((N, N), 9.); i, j = np.mgrid[0:N, 0:N]; end = np.array([min(e for e in ends if e > n) for n in range(N)]); far = np.array(ends).min() // 3; C[:N - fade, :N - fade] = 0; z = FRAME[3] - (np.arange(f.shape[1]) * 8 + .5) / L.shape[1] * (FRAME[3] - FRAME[1]); all_ = 0
    for q in range(fade + 1):
        t = q / fade; m = smooth(0, 1, (RISE[0] + t * (RISE[1] + t * RISE[2]) - z) / SOFT); w = 4 * m * (1 - m); g = (f * np.sqrt(w)[:, None, None]).reshape(N, -1); D = ((g ** 2).sum(1)[:, None] + (g ** 2).sum(1)[None] - 2 * g @ g.T).clip(0); all_ += w.sum() * f.shape[2] * 3 * usual
        C[:N - fade, :N - fade] += D[q:N - fade + q, q:N - fade + q]
    C[:N - fade, :N - fade] /= all_
    # not to what was on within the last two seconds and a half, not beyond the end of a take, and never to where a take is all but over
    bad = (abs(i - j) < min(75, 2 * far)) | (i + fade + 2 > end[i]) | (j + fade + min(40, far) > end[j]); C[bad] = 9; best = []
    # measured by what is usual from there and to there: a wild moment has no near twin, and still must be left and come to
    ok = np.where(bad, np.nan, C); from_, to_ = [np.nanmedian(np.where(np.isfinite(ok).any(ax, keepdims=True), ok, 9.), ax, keepdims=True) for ax in (1, 0)]; R = np.where(bad, 9., C / np.sqrt(np.nan_to_num(from_, nan=9.) * np.nan_to_num(to_, nan=9.)))
    tables = [(np.where((end[i] == e) & (i > e - fade - 2 - min(30, far)), R, 9.), 5) for e in ends] + [(np.where(C > 2., 9., R), want)]; out_, in_ = np.zeros(N, int), np.zeros(N, int); used = np.zeros((N, N), bool)          # first some near the end of every take, so that the film never runs out; then no pair that has nothing at all in common
    for n, (t, count) in enumerate(tables):
        t = np.where(used, 9., t)
        for k in range(count):
            a, b = np.unravel_index(t.argmin(), t.shape)
            if t[a, b] > 8 or (t[a, b] > 1.1 and k > 1): break
            best.append((int(a), int(b), float(C[a, b]))); near = (abs(i - a) < 6) & (abs(j - b) < 10); t[near] = 9; used |= near
            # every stretch gets its share of ways out and ways in
            out_[max(0, a - 8):a + 9] += 1; in_[max(0, b - 8):b + 9] += 1; stop = (out_[i] >= 8) | (in_[j] >= 8); t[stop] = 9; used |= stop
    typ = np.median([c for *_, c in best]); return [(a, b, round(float(np.exp(-c / typ)), 3)) for a, b, c in sorted(best)], C


def pack(out, takes, to, gain, quality=90, pace=1.):
    """takes: (name, first frame, how many) of each, frames of the film."""
    from PIL import Image
    L, V, room, ends, air = [], [], [], [], 0
    for name, a, n in takes:
        z = np.load(os.path.join(out, name + '-film.npz')); l = z['L'][2 * a:2 * (a + n) - 1]; n = (len(l) + 1) // 2; V.append(motion(l, gain)); L.append(l[::2]); room.append(ndi.convolve1d(z['room'][2 * a:2 * (a + n) - 1], [.25, .5, .25], axis=0, mode='nearest')[::2]); ends.append((ends[-1] if ends else 0) + n); air = air + z['air'] / len(takes); vents = z['vents']
    L, V, room = np.concatenate(L), np.concatenate(V, 1), np.concatenate(room)
    N, H, W, _ = L.shape; cols = 4096 // W; rows = math.ceil(N / cols); os.makedirs(to, exist_ok=True)
    # the motion picture: above, the way to the next frame, below, the way to the one before
    A, K = np.zeros((rows * H, cols * W), 'f4'), np.zeros((rows * H // 2, cols * W // 2, 2), 'f4'); h, w = V.shape[2:4]; B = np.full((2 * rows * h, cols * w, 3), 128, 'u1'); v = V / [W, H]; reach = float(np.ceil(np.percentile(abs(v), 99.95) * 1.05 * 200) / 100)
    for n in range(N):
        r, c = divmod(n, cols); A[r * H:(r + 1) * H, c * W:(c + 1) * W], K[r * H // 2:(r + 1) * H // 2, c * W // 2:(c + 1) * W // 2] = write(L[n], gain)
        for k in (0, 1): B[(r + k * rows) * h:(r + 1 + k * rows) * h, c * w:(c + 1) * w, :2] = np.clip(128 + v[k, n] / reach * 255 + .5, 0, 255).astype('u1')
    webp(os.path.join(to, 'flame.webp'), A, K, quality); Image.fromarray(B).save(os.path.join(to, 'flame-way.webp'), quality=94, method=6)
    J, C = jumps(L, gain, ends); a, p = math.radians(YAW), math.radians(PITCH)
    # where in its frame each slab ever glows, and a little round it: the page draws no more than that
    top = L.max(0) * gain > .01; edge = lambda q, n: [max(0, int(np.nonzero(q)[0][0]) - 6) / n, min(n, int(np.nonzero(q)[0][-1]) + 7) / n]; box = []
    for k in range(3): (l, r), (t, b) = edge(top[..., k].any(0), W), edge(top[..., k].any(1), H); box.append([l, 1 - b, r, 1 - t])
    data = dict(fps=FPS / 2, pace=pace, frames=N, cols=cols, rows=rows, fade=FADE, rise=[*RISE, SOFT], ends=ends, frame=FRAME, slant=[-math.tan(a), -math.tan(p) / math.cos(a)], slabs=[[CUT[0], -.162], [CUT[1], CUT[0]], [CUT[2], CUT[1]]], box=box, pick=(np.stack([HUE[:, 1] / 1.402, HUE[:, 1] * 0, HUE[:, 0] / 1.772], -1) / 1.5 / .12 ** 2).tolist(), peak=PEAK, full=FULL, foot=FOOT, power=POWER, gain=1, vents=np.round(vents, 3).tolist(), reach=reach,
        jumps=J, light=np.round(level(room), 3).tolist(), air=dict(n=[10, 12, 6], box=[-SIZE[0] / 2, 0, -Y0 - SIZE[1], SIZE[0] / 2, SIZE[2], -Y0], v=np.round(np.stack([air[0], air[2], -air[1]], -1)[:, ::-1].reshape(-1), 2).tolist()))
    r5 = lambda o: round(o, 5) if isinstance(o, float) else [r5(q) for q in o] if isinstance(o, (list, tuple)) else {k: r5(q) for k, q in o.items()} if isinstance(o, dict) else o
    json.dump(r5(data), open(os.path.join(to, 'flame.json'), 'w'), separators=(',', ':')); print({f: os.path.getsize(os.path.join(to, f)) for f in os.listdir(to)}, 'reach', reach, 'jumps', len(J), 'atlas', A.shape); shine(to); return A, B, C


def shine(to, slow=.70, quick=1.9):
    """The light the room gets, frame by frame, read from the very picture that is shown (as the page reads it): how much of it all the flames give, and how much of that comes from the left,
    the middle and the right. A flame's light trembles less than its shape, and a camera's curve takes half of that away again: what changes within a third of a second counts more than what
    comes and goes slowly."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None; f = os.path.join(to, 'flame.json'); d = json.load(open(f)); a = np.asarray(Image.open(os.path.join(to, 'flame.webp')).convert('RGB')).astype('f4') / 255; H, W = a.shape[0] // d['rows'], a.shape[1] // d['cols']; E = []
    for n in range(d['frames']):
        r, c = divmod(n, d['cols']); y = a[r * H:(r + 1) * H, c * W:(c + 1) * W] @ np.array([.299, .587, .114], 'f4'); e = np.clip((y - d['foot']) / d['full'], 0, None); e = np.where(e < .02, 0, e) ** d['power'] * d['peak']; x = np.linspace(d['frame'][0], d['frame'][2], W) / .16; b = e.sum(0)
        E.append([b @ np.clip(-x, 0, 1), b @ np.clip(1 - abs(x), 0, 1), b @ np.clip(x, 0, 1)])
    E = np.array(E); start = [0, *d['ends'][:-1]]; soft = lambda q, s: np.concatenate([ndi.gaussian_filter1d(q[i:j], s, axis=0, mode='nearest') for i, j in zip(start, d['ends'])])
    x = E.sum(1) / E.sum(1).mean(); low = soft(x, d['fps'] * .3); L = np.clip(1 + slow * (low - 1) + quick * (x - low), .35, 2.2); L /= L.mean(); y = np.clip(soft(E / E.mean(0), .8), .1, 3) ** .6; y /= y.sum(1, keepdims=True)
    d['light'] = np.round(np.concatenate([L[:, None], y], 1), 3).tolist(); json.dump(d, open(f, 'w'), separators=(',', ':')); print('light', np.percentile(L, [0, 10, 50, 90, 100]).round(2), 'from one frame to the next', abs(np.diff(L)).mean().round(3), 'shares', y.min(0).round(2), y.max(0).round(2)); return L


if __name__ == '__main__':
    what, a = sys.argv[1], sys.argv[2:]
    if what == 'shine': shine(a[0])
    if what == 'wood': wood(*a)
    if what == 'burn': burn(a[0], a[1], float(a[2]), float(a[3]), **{k: (int if k in ('sub', 'threads', 'take') else float)(v) for k, v in (q.split('=') for q in a[4:])})
    if what == 'shoot': shoot(a[0], a[1], float(a[2]), *map(int, a[3:]))
    if what == 'measure': measure(a[0], a[1], float(a[2]))
    if what == 'pack': pack(a[0], [(n, int(f), int(k)) for n, f, k in (q.split(':') for q in a[1].split(','))], a[2], float(a[3]), *map(int, a[4:]))
