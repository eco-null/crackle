"""The bed of the fire: some hundreds of coals and charred lumps, settled by weight on a drift of ash and pressed down by the grate.

Every lump is a broken block of charcoal of its own. Once they lie still, what each spot of them looks like is worked out from where it is: how
hot the bed is there, how far it can see out (what looks into a gap between hot coals glows, what looks out at the room is cool and has a skin
of ash), how much light its glowing neighbours throw on it, where it has cracked. Origin: the middle of the firebox's floor, the room toward -Y."""
import math, os, subprocess, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scipy import ndimage as ndi
from scipy.spatial import ConvexHull, HalfspaceIntersection, cKDTree
import bpy
from mathutils import Quaternion, Vector
from mathutils.bvhtree import BVHTree
from common import CACHE, pbr, reset
from relief import Atlas, cells, matte, mix, noise, normal, slopes, smooth

GEN = os.path.join(CACHE, 'gen', 'coals')
A = 2048                                                     # the picture's size
FLOOR = .0045                                                # the lowest coals have sunk that far into the ash


def bed(x, y):
    """The drift of ash under the grate, from the middle of the fire: its height, and how far out a spot lies (1 = where it ends)."""
    x, y = np.asarray(x, float), np.asarray(y, float); ry = np.where(y > 0, .222, .232); a = np.arctan2(y / ry, x / .372); r = ((abs(x) / .372) ** 2.3 + (abs(y) / ry) ** 2.3) ** (1 / 2.3) / (1 + .050 * np.sin(3 * a + 1) + .040 * np.sin(5 * a + 4) + .028 * np.sin(9 * a) + .016 * np.sin(14 * a + 2))
    h = .021 * np.clip(1 - r, 0, 1) ** .72 * (1 + .16 * np.sin(17 * x + 1.) * np.cos(21 * y + 2) + .10 * np.sin(39 * x) * np.sin(35 * y + 1)); return h, r


def heat(x, y): return np.clip(1.16 - (np.abs(np.asarray(x) - .012) / .27) ** 2 - (np.abs(np.asarray(y) - .012) / np.where(np.asarray(y) > .012, .165, .150)) ** 2, -.4, 1.)          # it burns under the logs; what has run out in front is ash


# ---------- the lumps ----------
def lump(size, seed, cuts):
    """A broken block of charcoal as a convex body: corners, and the triangles of its hull. Its longest way is along x."""
    r = np.random.default_rng(seed); a = np.array([r.uniform(1., 1.5), r.uniform(.72, 1.05), r.uniform(.50, .88)]); a *= size / 2 / a[0] * r.uniform(.9, 1.); N = np.vstack([np.eye(3), -np.eye(3)]) + r.normal(0, .15, (6, 3)); N /= np.linalg.norm(N, axis=1, keepdims=True); D = np.r_[a, a] * r.uniform(.88, 1.05, 6)
    M = r.standard_normal((cuts, 3)); M /= np.linalg.norm(M, axis=1, keepdims=True); N = np.vstack([N, M]); D = np.r_[D, (abs(M) * a).sum(1) * r.uniform(.60, .86, cuts)]
    P = HalfspaceIntersection(np.c_[N, -D], np.zeros(3)).intersections; keep = []
    for p in P:
        if all(np.linalg.norm(p - q) > size * .02 for q in keep): keep.append(p)
    P = np.array(keep); return P - P.mean(0), ConvexHull(P).simplices


def worked(P, F, size, seed, fine):
    """Its edges broken and its faces no longer flat. Returns corners and triangles."""
    import bmesh
    r = np.random.default_rng(seed + 5); b = bmesh.new(); V = [b.verts.new(tuple(p)) for p in P]
    for f in F: b.faces.new([V[i] for i in f])
    bmesh.ops.recalc_face_normals(b, faces=b.faces[:]); bmesh.ops.dissolve_limit(b, angle_limit=.12, verts=b.verts[:], edges=b.edges[:])          # what lies in one plane is one face
    if fine: bmesh.ops.bevel(b, geom=b.edges[:], offset=size * .045, segments=1, affect='EDGES', profile=.5, clamp_overlap=True)
    b.normal_update()
    if fine > 1:
        big = [f for f in b.faces if f.calc_area() > (size * .24) ** 2]; k = bmesh.ops.poke(b, faces=big)
        for v in k['verts']: v.co += v.normal * size * r.normal(-.012, .022) + Vector(r.normal(0, size * .03, 3).tolist())
    for v in b.verts: v.co += Vector(r.normal(0, size * .012, 3).tolist())
    bmesh.ops.triangulate(b, faces=b.faces[:]); bmesh.ops.recalc_face_normals(b, faces=b.faces[:])
    if b.calc_volume(signed=True) < 0: bmesh.ops.reverse_faces(b, faces=b.faces[:])
    b.verts.index_update(); out = np.array([v.co[:] for v in b.verts]), np.array([[v.index for v in f.verts] for f in b.faces]); b.free(); return out


def pieces():
    """The lumps in the bed, the ones caught on the grate, and the crumbs: size, seed, cuts."""
    r = np.random.default_rng(77); big = [(s, 6) for s in r.uniform(.028, .048, 62)]; mid = [(s, 5) for s in r.uniform(.016, .028, 330)]; small = [(s, 3) for s in r.uniform(.009, .016, 250)]; bed_ = big + mid + small
    order = r.permutation(len(bed_)); on = [(s, 5) for s in r.uniform(.017, .034, 90)]; crumbs = [(s, 1) for s in .0035 + r.gamma(2., .0014, 430)]; return [(*bed_[i], 1000 + i) for i in order], [(*q, 2000 + i) for i, q in enumerate(on)], [(min(q[0], .010), q[1], 3000 + i) for i, q in enumerate(crumbs)]


def around():
    """The logs, their ends and the grate, which hold the coals: hulls and one mesh."""
    import hearthside as h
    logs = [(lg, p) for lg, p in zip(h.fire_shapes(), h.FIRE_POSE)] + list(h.fire_ends()); H = []
    for lg, p in logs: X = lg.at(np.arange(0, 720, 24), np.linspace(-lg.L / 2, lg.L / 2, 7))[0].reshape(-1, 3); H.append(X @ np.array(Quaternion(p[1]).to_matrix()).T + np.array(p[0]))
    return H


def solve(path):
    """Lets the coals fall on the drift, sets the grate down on them, then drops more between the bars and the logs. In a process of its own."""
    import hearthside as h
    reset(); first, second, _ = pieces(); rng = np.random.default_rng(3); sc = bpy.context.scene; frames = 300; col = h.rigid_world(frames, 14); hulls = around(); shape = {}
    g = np.linspace(-.75, .75, 151); X, Y = np.meshgrid(g, g); Z = bed(X, Y)[0] - FLOOR * smooth(1.05, .8, bed(X, Y)[1]); ground = h.mesh('ground', np.stack([X, Y, Z], -1).reshape(-1, 3), h.grid_faces(151, 151)); h.rigid(ground, col, 'PASSIVE', 'MESH', friction=.95)
    for n, lo, hi in (('back', (-1, .300, -.1), (1, .5, 1)), ('l', (-.8, -.4, -.1), (-.470, .4, 1)), ('r', (.470, -.4, -.1), (.8, .4, 1)), ('front', (-1, -.60, -.1), (1, -.262, 1))): h.rigid(h.slab_box(n, lo, hi), col, 'PASSIVE', friction=.6)
    for i, p in enumerate(hulls[6:]): h.rigid(h.hull(f'end{i}', p), col, 'PASSIVE')
    def body(name, s, cuts, seed, at, turn):
        P, _ = lump(s, seed, cuts); shape[name] = P; o = h.hull(name, P); o.rotation_mode = 'QUATERNION'; o.rotation_quaternion = turn; o.location = at; h.rigid(o, col, mass=max(.002, s ** 3 * 500), friction=.85, margin=.0004); o.rigid_body.linear_damping, o.rigid_body.angular_damping = .35, .55; return o
    turn = lambda: Quaternion(rng.standard_normal(4).tolist()).normalized()
    O, spots = [], []
    for i, (s, cuts, seed) in enumerate(first):
        z = .04
        while True:                                                     # a place in the air over the bed, free of the others
            x, y = rng.normal(.0, .140), rng.normal(-.020, .078)
            if abs(x) > .36 or not -.225 < y < .20: continue
            if all((x - a) ** 2 + (y - b) ** 2 + (z - c) ** 2 > ((s + t) * .60) ** 2 for a, b, c, t in spots): break
            z += .0025
        spots.append((x, y, z, s)); O.append(body(f'c{i}', s, cuts, seed, (x, y, z), turn()))
    grate = h.fire_grate(); h.rigid(grate, col, 'PASSIVE', 'MESH', margin=.0006); grate.rigid_body.kinematic = True; grate.location = (0, 0, 1.2); grate.keyframe_insert('location', frame=170); grate.location = (0, 0, .10); grate.keyframe_insert('location', frame=171); grate.location = (0, 0, 0); grate.keyframe_insert('location', frame=250)
    for f in range(1, frames + 1): sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get(); M = [o.evaluated_get(dg).matrix_world.copy() for o in O]; res = dict(at1=np.array([m.translation for m in M]), turn1=np.array([m.to_quaternion() for m in M])); print('bed settled', flush=True)
    # the second fall: everything so far stands still
    reset(); sc = bpy.context.scene; frames = 200; col = h.rigid_world(frames, 14); fix = [np.array(shape[f'c{i}']) @ np.array(m.to_quaternion().to_matrix()).T + np.array(m.translation) for i, m in enumerate(M)]
    ground = h.mesh('ground', np.stack([X, Y, Z], -1).reshape(-1, 3), h.grid_faces(151, 151)); h.rigid(ground, col, 'PASSIVE', 'MESH', friction=.95); grate = h.fire_grate(); gv = np.array([v.co[:] for v in grate.data.vertices]); h.rigid(grate, col, 'PASSIVE', 'MESH', margin=.0006, friction=.95)
    for i, p in enumerate(hulls): h.rigid(h.hull(f'log{i}', p), col, 'PASSIVE', friction=.95)
    for i, p in enumerate(fix):
        if p[:, 2].max() > .035: h.rigid(h.hull(f'f{i}', p), col, 'PASSIVE', friction=.9)
    dense = [lg.at(np.arange(0, 720, 8), np.linspace(-lg.L / 2, lg.L / 2, 110))[0].reshape(-1, 3) @ np.array(Quaternion(p[1]).to_matrix()).T + np.array(p[0]) for lg, p in zip(h.fire_shapes(), h.FIRE_POSE)]; near = cKDTree(np.vstack([*dense, gv, *fix])); boxes = [BVHTree.FromPolygons(q.tolist(), ConvexHull(q).simplices.tolist()) for q in hulls]
    def buried(p): return any(b.ray_cast(p, (0, .01, 1))[0] is not None and b.ray_cast(p, (0, -.01, -1))[0] is not None for b in boxes)
    O, spots = [], []
    for i, (s, cuts, seed) in enumerate(second):
        for _ in range(4000):
            x, y, z = rng.normal(0, .125), rng.uniform(-.165, .155), rng.uniform(.094, .150)
            if near.query((x, y, z))[0] > s * .56 and not buried((x, y, z)) and all((x - a) ** 2 + (y - b) ** 2 + (z - c) ** 2 > ((s + t) * .56) ** 2 for a, b, c, t in spots): spots.append((x, y, z, s)); O.append((i, body(f's{i}', s, cuts, seed, (x, y, z), turn()))); break
    print('second', len(O), flush=True)
    for f in range(1, frames + 1): sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get(); M = [o.evaluated_get(dg).matrix_world.copy() for _, o in O]; res.update(who2=np.array([i for i, _ in O]), at2=np.array([m.translation for m in M]), turn2=np.array([m.to_quaternion() for m in M])); os.makedirs(GEN, exist_ok=True); np.savez(path, **res)


def settled():
    p = os.path.join(GEN, 'settled.npz')
    if not os.path.exists(p):
        os.makedirs(GEN, exist_ok=True); r = subprocess.run([sys.executable, os.path.abspath(__file__), '--solve', p], capture_output=True, text=True, env={**os.environ, 'HEARTH_CACHE': CACHE})
        if not os.path.exists(p): raise RuntimeError(r.stdout[-2000:] + r.stderr[-3000:])
    return np.load(p)


# ---------- the picture ----------
def patches(L, F, px, pad=2):
    """Lays the faces of every lump out by the side of its own box they look to. L, F: corners in the lump's own frame, triangles, per lump.
    Returns the picture coordinates of each triangle's corners and how high the pile of patches grew."""
    out, rect = [], []
    for k, (V, T) in enumerate(zip(L, F)):
        if not len(T): continue
        n = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]); side = np.argmax(abs(n), 1) * 2 + (n[np.arange(len(T)), np.argmax(abs(n), 1)] < 0)
        for s in np.unique(side):
            t = np.where(side == s)[0]; a, b = [(1, 2), (2, 0), (0, 1)][s // 2]; q = V[T[t]][:, :, [a, b]] / px; q = q * ((-1, 1) if s % 2 else (1, 1)); lo = q.reshape(-1, 2).min(0); wh = np.ceil(q.reshape(-1, 2).max(0) - lo).astype(int) + 1
            if wh[1] > wh[0]: q = np.stack([q[..., 1], -q[..., 0]], -1); lo = q.reshape(-1, 2).min(0); wh = np.ceil(q.reshape(-1, 2).max(0) - lo).astype(int) + 1
            rect.append((k, t, q - lo, wh + 2 * pad))
    x = y = line = 0
    for k, t, q, (w, h) in sorted(rect, key=lambda r: (-r[3][1], r[0], int(r[1][0]))):
        if x + w > A: x = 0; y += line; line = 0
        line = max(line, h); out.append((k, t, q + (x + pad, y + pad))); x += w
    return out, y + line


def raster(uv, n):
    """Which triangle each picture element belongs to (-1: none), and where in it. uv in picture elements; the triangles grow a little so that none falls through."""
    who = np.full((n, n), -1, np.int32); W = np.zeros((n, n, 2), 'f4')
    for t, p in enumerate(uv):
        x0, y0 = np.maximum(np.floor(p.min(0) - 1), 0).astype(int); x1, y1 = np.minimum(np.ceil(p.max(0) + 1), n).astype(int); a, b, c = p; d = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        if abs(d) < 1e-6 or x1 <= x0 or y1 <= y0: continue
        X, Y = np.meshgrid(np.arange(x0, x1) + .5 - a[0], np.arange(y0, y1) + .5 - a[1]); u = (X * (c[1] - a[1]) - Y * (c[0] - a[0])) / d; v = (Y * (b[0] - a[0]) - X * (b[1] - a[1])) / d; e = .7 / math.sqrt(abs(d)); on = (u >= -e) & (v >= -e) & (u + v <= 1 + e); s = (slice(y0, y1), slice(x0, x1)); on &= (who[s] < 0) | ((u >= 0) & (v >= 0) & (u + v <= 1)); who[s] = np.where(on, t, who[s]); W[s] = np.where(on[..., None], np.stack([u, v], -1), W[s])
    return who, W


def scene():
    """All that lies in the bed, in place: for each lump its corners in its own frame and in the bed, triangles, size, kind."""
    S = settled(); one, two, crumbs = pieces(); L = []
    def put(s, cuts, seed, at, turn, fine): V, T = worked(*lump(s, seed, cuts), s, seed, fine); R = np.array(Quaternion(turn).to_matrix()); L.append(dict(o=V, V=V @ R.T + at, T=T, s=s, seed=seed))
    for (s, c, seed), at, q in zip(one, S['at1'], S['turn1']):
        if np.isfinite(at).all() and -.262 < at[1] < .29 and abs(at[0]) < .455 and -.01 < at[2] < .11: put(s, c, seed, at - (0, 0, min(.10 * s, .003)), q, 2 if s > .024 else 1 if s > .0145 else 0)
    for i, at, q in zip(S['who2'], S['at2'], S['turn2']):
        s, c, seed = two[i]
        if at[2] > .03 and at[2] < .2: put(s, c, seed, at, q, 2 if s > .024 else 1)
    return L, crumbs


def embers():
    """Coals, crumbs, flakes and the drift they lie on, one mesh with the material 'fire_embers' and its glow."""
    import hearthside as h
    names = [f'{GEN}/embers_{k}.png' for k in 'cnrg']; keep = f'{GEN}/embers.npz'
    if not all(map(os.path.exists, [keep, *names])): draw(names, keep)
    d = np.load(keep); m = pbr('fire_embers', color=names[0], normal=names[1], rough=names[2]); m.name = 'fire_embers'; h.glowing(matte(m), names[3], GLOW); o = h.mesh('fire_embers', d['V'], d['T'], d['U'], m, sharp=42); return o
GLOW = 40.                                                   # how strong the coals shine in the light that is baked, against a fire of 250 W


def draw(names, keep):
    import hearthside as h
    rng = np.random.default_rng(21); L, crumbs = scene(); logs = around(); from scipy.spatial import ConvexHull
    tree = lambda Q: BVHTree.FromPolygons(np.concatenate([q[0] for q in Q]).tolist(), np.concatenate([q[1] + n for q, n in zip(Q, np.r_[0, np.cumsum([len(q[0]) for q in Q])[:-1].astype(int)])]).tolist(), all_triangles=True)
    # the drift, banked up a little against what lies in it
    g = .0010; gx, gy = np.arange(-.45, .45, g), np.arange(-.30, .30, g); X, Y = np.meshgrid(gx, gy); base, r = bed(X, Y); P = np.stack([X, Y, 0 * X], -1); n = lambda c, s, o=1, q=.5: noise(P, c, 300 + s, o, q); foot = np.zeros(X.shape, 'f4')
    import cv2
    for l in L:
        v = l['V']; z = float(bed(*v[:, :2].mean(0))[0]); low = v[v[:, 2] < max(v[:, 2].min() + .35 * l['s'], z + .002)]
        if v[:, 2].min() < z + .004 and len(low) > 2: q = low[:, :2]; cv2.fillConvexPoly(foot, np.round((q[ConvexHull(q).vertices] - (gx[0], gy[0])) / g).astype(np.int32) if np.ptp(q, 0).min() > 1e-4 else np.zeros((3, 2), np.int32), 1.)
    bank = ndi.gaussian_filter(foot, .0065 / g); drift = base + (.0062 * smooth(.04, .55, bank) * (1 - .5 * foot) + .0016 * n(.045, 1, 3) + .00075 * n(.014, 2, 3) + .00035 * n(.0045, 3, 2)) * smooth(1.04, .80, r) - .0012 * smooth(.94, 1.06, r); drift = np.where(r > 1.02, -.004, drift); ash = lambda x, y: ndi.map_coordinates(drift, [(np.atleast_1d(y) - gy[0]) / g, (np.atleast_1d(x) - gx[0]) / g], order=1, mode='nearest')
    us, vs = np.arange(-.400, .4001, .0105), np.arange(-.2435, .2485, .0105); G = np.stack([*np.meshgrid(us, vs), np.zeros((len(vs), len(us)))], -1); G[..., 2] = ndi.map_coordinates(ndi.gaussian_filter(drift, 2.5), [(G[..., 1] - gy[0]) / g, (G[..., 0] - gx[0]) / g], order=1); rr = bed(G[..., 0], G[..., 1])[1]; q = np.arange(len(vs) * len(us)).reshape(len(vs), len(us)); q = np.stack([q[:-1, :-1], q[:-1, 1:], q[1:, 1:], q[1:, :-1]], -1).reshape(-1, 4); ok = rr.reshape(-1)[q].min(1) < 1.05; q = q[ok]; GT = np.concatenate([q[:, [0, 1, 2]], q[:, [0, 2, 3]]]); GV = G.reshape(-1, 3)
    # crumbs lie where they fell, most of them in front and round the rim; a few got further
    grate = h.fire_grate(); gm = grate.data; gm.calc_loop_triangles(); gv, gt = np.array([v.co[:] for v in gm.vertices]), np.array([t.vertices[:] for t in gm.loop_triangles]); bpy.data.objects.remove(grate); hulls = [(p, ConvexHull(p).simplices) for p in logs]
    top = tree([(GV, GT), *[(l['V'], l['T']) for l in L], *[(q[0], q[1]) for q in hulls[6:]]])
    for i, (s, c, seed) in enumerate(crumbs):
        a = rng.random() * 2 * math.pi; q = rng.uniform(.35, 1.0) if i % 3 else rng.uniform(.95, 1.22); x, y = .372 * q * math.cos(a), (.222 if math.sin(a) > 0 else .232) * q * math.sin(a)
        if y < -.239 or abs(x) > .46 - .3 * max(0, y): continue
        hit = top.ray_cast((x, y, .062), (0, 0, -1)); z = hit[0][2] if hit[0] is not None else -.0015; z = max(z, -.002); Q = Quaternion(rng.standard_normal(4).tolist()).normalized(); V, T = worked(*lump(s, seed, c), s, seed, 0); V = V * (1, 1, .8); L.append(dict(o=V, V=V @ np.array(Q.to_matrix()).T + (x, y, z + s * .24), T=T, s=s, seed=seed))
    for i, (x, y, s) in enumerate(((-.408, -.196, .023), (.398, -.150, .019), (-.330, -.236, .017), (.352, -.226, .026), (.250, -.238, .015), (-.445, -.090, .014))): Q = Quaternion((0, 0, 1), rng.random() * 6) @ Quaternion((1, 0, 0), rng.normal(0, .15)); V, T = worked(*lump(s, 4000 + i, 5), s, 4000 + i, 1); W = V @ np.array(Q.to_matrix()).T; W[:, 2] -= W[:, 2].min() + .0025; L.append(dict(o=V, V=W + (x, y, max(0, float(ash(x, y)[0]))), T=T, s=s, seed=4000 + i))
    # only what can be seen from the room is drawn, and nothing that lies under the ash
    eyes = np.stack([rng.uniform(-1.6, 1.9, 4000), rng.uniform(-3.4, -.50, 4000), rng.uniform(.05, 1.3, 4000)], 1); eyes[::3] = np.stack([rng.uniform(-.6, .6, 1334), rng.uniform(-1.3, -.42, 1334), rng.uniform(.04, .6, 1334)], 1); whole = tree([(GV, GT), *[(l['V'], l['T']) for l in L], *hulls, (gv, gt)])
    def seen(V, T):
        a, b, c = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]; m = np.cross(b - a, c - a); m /= np.linalg.norm(m, axis=1, keepdims=True) + 1e-12; ok = np.zeros(len(T), bool)
        for k in range(len(T)):                                 # looked at from a hundred places, each time at another spot of it
            w = rng.dirichlet((.8, .8, .8), 110); p = w[:, :1] * a[k] + w[:, 1:2] * b[k] + w[:, 2:] * c[k] + m[k] * .0003; d = eyes[rng.integers(0, 4000, 110)] - p; d /= np.linalg.norm(d, axis=1, keepdims=True); face = d @ m[k] > .02
            ok[k] = any(whole.ray_cast(p_, d_)[0] is None for p_, d_ in zip(p[face].tolist(), d[face].tolist()))
        near = np.zeros(len(V), bool); near[T[ok].reshape(-1)] = True; return ok | near[T].all(1)
    for l in L:
        T, V = l['T'], l['V']; t = V[T].reshape(-1, 3); under = (t[:, 2] < ash(t[:, 0], t[:, 1]) - .0012).reshape(-1, 3).all(1); l['T'] = T[~under]; l['T'] = l['T'][seen(V, l['T'])] if len(l['T']) else l['T']
    L = [l for l in L if len(l['T'])]; print(len(L), 'lumps', sum(len(l['T']) for l in L), '+', len(GT), 'triangles', flush=True)
    # flakes of white ash, curled
    top = tree([(GV, GT), *[(l['V'], l['T']) for l in L]]); FV, FT = [], []
    for i in range(210):
        x, y = rng.normal(0, .17), rng.normal(-.06, .095); hit = top.ray_cast((x, y, .062), (0, 0, -1))
        if hit[0] is None or hit[1][2] < .35 or not -.24 < y < .2: continue
        s = rng.uniform(.0022, .0052); m = hit[1]; t = m.cross(Vector(rng.standard_normal(3).tolist())).normalized(); b = m.cross(t); c = hit[0] + m * .0009; k = len(FV) * 5; e = rng.uniform(.15, .45) * s; FV.append([c + t * s * rng.uniform(.7, 1.1) + m * e, c + b * s * rng.uniform(.5, .9), c - t * s * rng.uniform(.7, 1.1) + m * e * rng.uniform(-.4, 1), c - b * s * rng.uniform(.5, .9), c + m * .0002]); FT += [(k + j, k + (j + 1) % 4, k + 4) for j in range(4)]
    FV = np.array([[q[:] for q in f] for f in FV]).reshape(-1, 3); FT = np.array(FT)
    # everything's place in the picture: the drift below, the lumps above it as fine as there is room for
    apx = .00088; aw, ah = round((us[-1] - us[0]) / apx), round((vs[-1] - vs[0]) / apx); y0 = ah + 14; lo, hi = .0004, .0016
    for _ in range(12):
        px = (lo + hi) / 2; ptc, high = patches([l['o'] for l in L], [l['T'] for l in L], px); lo, hi = (lo, px) if high < A - y0 - 4 else (px, hi)
    px = hi; ptc, high = patches([l['o'] for l in L], [l['T'] for l in L], px); print('a picture element is', round(px * 1000, 2), 'mm', flush=True)
    base_ = np.r_[0, np.cumsum([len(l['V']) for l in L])]; V = np.concatenate([l['V'] for l in L]); O = np.concatenate([l['o'] for l in L]); T, U, who = [], [], []
    for k, t, q in ptc: T.append(L[k]['T'][t] + base_[k]); U.append(q + (0, y0)); who += [k] * len(t)
    T, U, who = np.concatenate(T), np.concatenate(U).astype('f4'), np.array(who); size = np.array([l['s'] for l in L]); seed = np.array([l['seed'] for l in L]); tri, W = raster(U, A); on = tri >= 0
    idx = np.where(on); t = tri[idx]; w = W[idx]; bary = np.stack([1 - w.sum(1), w[:, 0], w[:, 1]], 1); at = lambda Q: (Q[T[t]] * bary[..., None]).sum(1)
    fn = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]); fn /= np.linalg.norm(fn, axis=1, keepdims=True) + 1e-12; Pw, Po, Nn, k = at(V).astype('f4'), at(O).astype('f4'), fn[t], who[t]
    # what each spot sees: every third one asks, the rest take it from their neighbours
    mean = np.array([l['V'].mean(0) for l in L]); core = np.clip(heat(mean[:, 0], mean[:, 1]) + np.random.default_rng(9).normal(-.02, .17, len(L)) + .25 * (mean[:, 2] > .075), -.3, 1.05); core = np.where(size < .0105, core - .25 * np.random.default_rng(10).random(len(L)), core)
    Q = [(GV, GT), (V, T), *hulls, (gv, gt)]; whole = tree(Q); first = np.r_[0, np.cumsum([len(q[1]) for q in Q])]; shine = np.zeros(first[-1]); shine[first[1]:first[2]] = np.clip(core[who], 0, 1) ** 1.6 * .55; mt = GV[GT].mean(1); shine[:first[1]] = .10 * np.clip(heat(mt[:, 0], mt[:, 1]), 0, 1) ** 2
    for i in range(len(hulls)): c = hulls[i][0][hulls[i][1]].mean(1); shine[first[2 + i]:first[3 + i]] = .30 * np.clip(heat(c[:, 0], c[:, 1]), 0, 1) * smooth(.15, .10, c[:, 2])
    ray = np.random.default_rng(12).standard_normal((4096, 3)); ray /= np.linalg.norm(ray, axis=1, keepdims=True); K = 18
    def look(P, N):
        """How far it sees out (0..1), how much glow comes in, how much of the sky over it is open."""
        out = np.zeros((len(P), 3), 'f4'); cast = whole.ray_cast; o = np.random.default_rng(13).integers(0, 4096 - K, len(P)); st = P + N * .0006
        for i in range(len(P)):
            d = N[i] * 1.02 + ray[o[i]:o[i] + K]; d /= np.linalg.norm(d, axis=1, keepdims=True); p = st[i].tolist(); a = b = 0.; c = 0
            for e in d.tolist():
                _, m, j, z = cast(p, e, .30)
                if m is None: a += 1
                else: a += min(1., z / .05) ** .8; b += shine[j] * (1 if m[0] * e[0] + m[1] * e[1] + m[2] * e[2] < 0 else .5)
            if N[i][2] > -.2: _, m, j, z = cast(p, (0., -.17, .985), .30); c = m is None
            out[i] = a / K, b / K, c
        return out
    third = (idx[0] % 3 == 1) & (idx[1] % 3 == 1); s3 = (A + 2) // 3; coarse = np.zeros((s3, s3, 3), 'f4'); have = np.zeros((s3, s3), bool); f = look(Pw[third], Nn[third]); ci = idx[0][third] // 3, idx[1][third] // 3; coarse[ci] = f; have[ci] = True; print('looked round from', third.sum(), 'spots', flush=True)
    ix = ndi.distance_transform_edt(~have, return_distances=False, return_indices=True); same = lambda a: a[tuple(ix)]; coarse = same(coarse); y, x = (idx[0] - 1) / 3, (idx[1] - 1) / 3; see, glow, sky = [ndi.map_coordinates(coarse[..., i], [y, x], order=1, mode='nearest') for i in range(3)]
    # ---- the lumps' stuff
    S = Po + (seed[k] * .137 % 7)[:, None]; nz = lambda c, s, o=1, q=.5: noise(S, c, 400 + s, o, q); r1 = np.random.default_rng(14).random((len(L), 5)); fresh = smooth(.75, .97, r1[k, 0]); z = np.clip(size[k] / .03, .35, 1.3)
    wob = np.stack([nz(.006, 1, 2), nz(.006, 2, 2), nz(.006, 3, 2)], -1) * .0007; d1, id1 = cells((S + wob) / z[:, None], (.0150, .0100, .0100), 5); d1 = d1 * z; d2, id2 = cells(S + wob, (.0052, .0040, .0040), 6)
    wide = (.00022 + .00042 * smooth(-1., 1.5, nz(.012, 4, 2))) * z; crack = 1 - smooth(wide * .5, wide * 1.8, d1); fine = (1 - smooth(.00008, .00042, d2)) * smooth(-.2, 1., nz(.010, 5, 2)); up = Nn[:, 2]; grit, soft = nz(.0011, 6, 2), nz(.006, 7, 3)
    h1 = core[k] + .13 * nz(.014, 8, 2); burn = smooth(-.05, .45, core[k] + .25 * (r1[k, 1] - .5)); edge = np.exp(-d1 / (.0016 * z)) * (1 - crack)
    skin = np.clip(smooth(.05, .75, see) * (.52 + .34 * soft + .30 * up + .30 * edge + .35 * (r1[k, 2] - .5)) + .22 * sky * smooth(-.2, .9, up), 0, 1) * mix(.40, 1., burn) * (1 - .75 * fresh); skin = np.clip(smooth(.10, .78, skin) * 1.05, 0, 1); skin = np.maximum(skin, .55 * sky * smooth(.35, .95, up) * smooth(-.6, .8, nz(.009, 9, 3))); skin = skin * (1 - .65 * crack) * (1 - .3 * fine)
    H = -.0011 * crack * z - .00030 * fine + .00055 * z * (id1 - .5) + .00016 * (id2 - .5) + .00025 * soft + .00006 * grit + .00022 * skin * (1 + .6 * nz(.0022, 10, 2)); c3 = lambda *c: np.array(c, 'f4')
    char = mix(c3(.0135, .0122, .0115), c3(.040, .037, .035), smooth(-.8, 1.6, nz(.008, 11, 2) + 1.2 * (id2 - .5))) * (1 + .16 * grit)[:, None]; pale = mix(c3(.36, .335, .305), c3(.66, .635, .60), np.clip(smooth(-1.1, 1.3, soft + .35 * grit + .5 * (r1[k, 3] - .5)) + .35 * edge, 0, 1)); pale = mix(pale, pale * c3(1.0, .88, .76), .6 * smooth(.3, 1.6, nz(.017, 12, 2)))
    C = mix(char, pale, skin * .94) * (1 - .55 * crack)[:, None]; gap = smooth(.0, .62, see); C = C * mix(.30, 1., gap)[:, None]
    # the glow: hot inside, dull where it looks out and has its skin, bright in cracks and wherever coal looks at coal; and what the neighbours throw on it
    hh = smooth(.12, 1.0, h1); inner = np.clip(1.10 - see * 1.35, 0, 1); own = hh * np.clip(1.15 * inner ** .85 + crack * (.42 + .38 * hh) + .30 * fine * hh + .50 * hh ** 2 * smooth(.2, 1.5, nz(.0075, 13, 2)) * (1 - skin), 0, 1); own = own * (1 - .80 * skin * (1 - .7 * inner)); g_ = np.clip(own + (.42 + .5 * skin) * glow * smooth(-.1, .35, core[k] + .3), 0, 1)
    R = np.clip(.62 + .33 * skin + .05 * grit * (1 - skin), .4, 1)
    # ---- the drift
    x, y = np.meshgrid(us[0] + (np.arange(aw) + .5) * apx, vs[0] + (np.arange(ah) + .5) * apx); r = bed(x, y)[1]; hz = ash(x, y); P = np.stack([x, y, 0 * x], -1).astype('f4'); m = lambda c, s, o=1, q=.5: noise(P, c, 500 + s, o, q); q = (slice(1, None, 3),) * 2; gu, gv_ = slopes(hz, apx); N = np.stack([-gu, -gv_, np.ones_like(gu)], -1); N /= np.linalg.norm(N, axis=-1, keepdims=True); p = np.stack([x, y, np.maximum(hz, ndi.map_coordinates(G[..., 2], [(y - vs[0]) / .0105, (x - us[0]) / .0105], order=1, mode='nearest'))], -1); sh = x[q].shape; f = look(p[q].reshape(-1, 3), N[q].reshape(-1, 3)).reshape(*sh, 3); f = ndi.gaussian_filter(f, (.7, .7, 0)); see, glow, sky = [ndi.zoom(f[..., i], (ah / sh[0], aw / sh[1]), order=1, mode='nearest', grid_mode=True)[:ah, :aw] for i in range(3)]
    ht = heat(x, y) + .16 * m(.03, 1, 3); grit, soft = m(.0014, 2, 2), m(.010, 3, 4); dark = smooth(.7, 2.0, m(.028, 4, 4) + .5 * m(.005, 5, 2)); crumb = smooth(1.75, 2.05, m(.0042, 6, 2) + .35 * m(.03, 7, 2)); flake = smooth(1.7, 1.95, m(.0052, 8, 2) + .3 * m(.04, 9, 2)) * (1 - crumb)
    Ca = mix(c3(.375, .352, .322), c3(.60, .578, .545), smooth(-1.3, 1.3, soft + .3 * grit)) * (1 + .05 * grit)[..., None]; Ca = mix(Ca, c3(.17, .155, .14), .62 * dark); Ca = mix(Ca, Ca * c3(1.02, .90, .78), .5 * smooth(.2, 1.6, m(.05, 10, 2))); Ca = mix(Ca, c3(.70, .68, .65), .7 * flake); Ca = mix(Ca, c3(.022, .020, .018), .93 * crumb); Ca = mix(Ca, Ca * c3(.62, .58, .54), smooth(.90, 1.02, r + .05 * m(.02, 11, 3)) * .5) * mix(.26, 1., smooth(.02, .75, see))[..., None]
    Ha = .00022 * soft + .00010 * grit + .0007 * crumb + .00030 * flake; Ga = np.clip((.85 * glow + .30 * smooth(.45, 1., ht) * smooth(.75, .15, see) + .12 * smooth(.6, 1.05, ht) * smooth(.2, 1.4, m(.008, 13, 2))) * (1 - .6 * crumb), 0, 1); lowG = ndi.map_coordinates(G[..., 2], [(y - vs[0]) / .0105, (x - us[0]) / .0105], order=1, mode='nearest'); full = slopes(np.where(r < 1.02, hz, lowG) + Ha, apx); part = slopes(ndi.gaussian_filter(lowG, 6), apx)
    a = Atlas(A, (.30, .285, .265)); a.put(4, 4, C=Ca, N=normal(np.clip(full[0] - part[0], -1.2, 1.2), np.clip(full[1] - part[1], -1.2, 1.2)), R=np.full(x.shape, .95, 'f4'), G=Ga)
    full = np.zeros((A, A, 6), 'f4'); full[idx] = np.c_[C, R, g_, H]; body = np.zeros((A, A), bool); body[idx] = True; ix = ndi.distance_transform_edt(~body, return_distances=False, return_indices=True); full = full[ix[0], ix[1]]; up_ = slice(y0, None); a.C[up_], a.R[up_], a.G[up_] = full[up_][..., :3], full[up_][..., 3], full[up_][..., 4]; gu, gv_ = slopes(full[..., 5], px); a.N[up_] = normal(np.clip(gu, -1.5, 1.5), np.clip(gv_, -1.5, 1.5))[up_]
    a.write(names[0][:-6], glow=True)
    # ---- one mesh
    VV = np.concatenate([GV, V, FV]); TT = np.concatenate([GT, T + len(GV), FT + len(GV) + len(V)]); ug = np.stack([(4 + (GV[:, 0] - us[0]) / apx), (4 + (GV[:, 1] - vs[0]) / apx)], -1) / A; fx = (4 + np.array([[.06, .02], [.07, .03], [.06, .04], [.05, .03], [.06, .03]]) / apx) / A; UU = np.concatenate([ug[GT].reshape(-1, 2), U.reshape(-1, 2) / A, (np.tile(fx, (len(FV) // 5, 1))[FT]).reshape(-1, 2)]); used = np.unique(TT); new = np.full(len(VV), -1); new[used] = np.arange(len(used)); np.savez_compressed(keep, V=VV[used].astype('f4'), T=new[TT], U=UU.astype('f4')); print(len(TT), 'triangles', flush=True)


if __name__ == '__main__':
    if '--solve' in sys.argv: solve(sys.argv[-1]); sys.exit()
    reset(); o = embers(); print(len(o.data.polygons), 'faces')
