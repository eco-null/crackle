"""The mason's part of the fireplace: jambs and lintel of dressed sandstone round its mouth, and the two great slabs of its hearth.

Each stone is a skin laid flat, with its own place in one picture: what the chisel, the fire, the smoke and the brush did to it lies where it
happened. Origin: the middle of the opening on the hearth, in the plane of the rubble wall behind; the room toward -Y."""
import math, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scipy import ndimage as ndi
import bpy
from common import CACHE, pbr, tex
from relief import Atlas, Sheet, mix, noise, normal, picture, sample, slopes, smooth

GEN = os.path.join(CACHE, 'gen', 'mason')
PROUD, DEEP = .050, .165                                     # how far the surround stands before the rubble, and how far its stones reach back round the opening
LEFT, RIGHT = [(.262, .190), (.196, .158), (.228, .186)], [(.208, .162), (.272, .194), (.206, .160)]          # heights and widths of the jambs' stones from below, long and short in turn
JOINT, CHAMFER, BAND, SIDE = .005, .021, .024, .056
LINTEL = (1.335, .200)                                       # length and height
CAMBER = .015                                                # its underside rises that much to the middle
PX = .00071                                                  # metres to a picture element of the surround
SLAB_PX = .00087


def section(U, w, c):
    """Round a stone's visible sides: U < 0 the reveal, |U| < BAND the chamfer, then the front w wide, then its outer side. c: the chamfer's width.
    Gives how far outward from the opening's edge and how far back from the front a point lies, and which way is out."""
    def path(U, c):
        b = BAND; x = np.where(U > w, w, np.where(U > b, c + (U - b) / (w - b) * (w - c), np.where(U > -b, c * (U / b + 1) / 2, 0.)))
        y = np.where(U > w, U - w, np.where(U > b, 0., np.where(U > -b, c * (1 - U / b) / 2, c + (-U - b) / (DEEP - b) * (DEEP - c)))); return x, y
    e = .0032; k = np.array([-1.6, -.8, 0, .8, 1.6]) * e * .7; g = np.exp(-.5 * (k / (e * .7)) ** 2); g /= g.sum(); X = sum(a * path(U + d, c)[0] for a, d in zip(g, k)); Y = sum(a * path(U + d, c)[1] for a, d in zip(g, k))          # no edge is a knife's
    d = .0012; x1, y1 = [sum(a * path(U + d + q, c)[i] for a, q in zip(g, k)) for i in (0, 1)]; x0, y0 = [sum(a * path(U - d + q, c)[i] for a, q in zip(g, k)) for i in (0, 1)]
    tx, ty = x1 - x0, y1 - y0; n = np.hypot(tx, ty) + 1e-9; return X, Y, ty / n, -tx / n


def dressed(U, V, P, w, h, seed, slant, chips=(), fine=1.):
    """The relief of one stone in metres, and what the colour wants to know of it: U round its section, V along it, P where it lies."""
    n = lambda c, s, o=1, g=.5: noise(P, c, seed * 20 + s, o, g); inner = np.maximum(abs(U) - BAND * .9, 0); e = np.minimum(np.minimum(abs(U - w), inner + .003), np.minimum(V, h - V)); t = np.clip(np.minimum(V, h - V), 0, None)
    # the draft: a smooth margin worked along the edges; inside it the rows of the broad chisel
    face = np.where(U > 0, np.minimum(U - BAND, w - U), np.minimum(-U - BAND, DEEP + U + .02)); m = np.minimum(face, np.minimum(V, h - V)) + .0025 * n(.03, 1, 2); field = smooth(.013, .0175, m) * (U < w)
    a = slant + np.where(U > 0, 0, .5); c, s = np.cos(a), np.sin(a); across, along = U * c + V * s, -U * s + V * c; k = along / .046 + .16 * n(.06, 2); row = np.floor(k).astype(int); r = np.random.default_rng(seed).random((400, 2)); r = r[row % 400]
    q = (across + .0010 * n(.02, 3)) / (.0062 + .0012 * (r[..., 0] - .5)) + r[..., 1] * 7; q = q - np.floor(q); groove = smooth(0, .22, q) * smooth(1., .35, q); wear = np.clip(.72 + .42 * n(.045, 4, 3), .08, 1.35); stop = np.exp(-(((k - row) - .03) / .05) ** 2)
    tool = field * wear * (.62 * groove + .45 * stop * (.4 + .6 * groove)); H = -.00080 * tool * np.where(U > 0, 1., .75) + .0011 * n(.13, 5, 2) + .00042 * n(.028, 6, 2) * (1 - .4 * field) + .00055 * field * 0
    grain = n(.0021, 7, 2, .7); pit = smooth(1.55, 2.3, n(.0075, 8, 2)); H = H + .00014 * fine * grain - .0011 * pit
    # what a hundred and fifty years knocked off
    k1 = smooth(1.05, 1.75, n(.017, 9, 2)) * smooth(.0125, .0015, e); k2 = smooth(.35, 1.5, n(.0052, 10, 2)) * smooth(.0052, .0006, e); chip = .0042 * k1 * (1 + .22 * n(.0045, 11, 2)) + .0011 * k2
    for cu, cv, R, d in chips:
        r0 = np.sqrt((U - cu) ** 2 + (V - cv) ** 2 + (.0) ** 2) / R + .13 * n(.012, 12, 3); chip = np.maximum(chip, d * np.clip(1.04 - r0, 0, 1) ** .75 * (1 + .12 * n(.006, 13, 2)))
    fresh = smooth(.0006, .0030, chip); H = H - chip; rr = .0036; x = np.clip(rr - t, 0, rr); H = H - (rr - np.sqrt(np.maximum(rr * rr - x * x, 0))) * .9
    return H, dict(tool=tool, pit=pit, grain=grain, chip=fresh, edge=smooth(.006, .0005, e), field=field, n=n)


_S = {}
def sandstone(P, U, V, m, seed, along=0):
    """Colour of the bare stone, linear: a grey-buff sandstone, its beds showing faintly along V or U."""
    if not _S: _S['c'] = picture(tex('sandstone_cracks', 'diff', '1k')); g = _S['c'].mean(-1); _S['g'] = g / ndi.gaussian_filter(g, 24, mode='wrap'); lo = ndi.gaussian_filter(_S['c'], (3, 3, 0), mode='wrap'); _S['t'] = lo / lo.mean((0, 1)) / (lo.mean(-1, keepdims=True) / lo.mean())
    r = np.random.default_rng(seed + 50); o = r.random(2); n = m['n']; a, b = (U, V) if along else (V, U); g = sample(_S['g'], a / .62 + o[0], b / .62 + o[1]); t = sample(_S['t'], a / .9 + o[1], b / .9 + o[0])
    bed = noise(np.stack([a * .16, b, 0 * a], -1), .021, seed + 900, 3, .6) + .5 * n(.08, 14, 2); own = r.normal(0, 1, 3); C = np.array([.395, .322, .232], 'f4') * (1 + .055 * own[0]) * np.array([1 + .018 * own[1], 1, 1 - .035 * own[1]], 'f4')
    C = C * (1 + .070 * bed)[..., None]; C = mix(C, C * np.array([1.05, .86, .62], 'f4'), .55 * smooth(.6, 2.1, bed + .5 * n(.03, 15, 2))); C = C * (1 + .9 * (t - 1)); C = C * np.clip(g, .55, 1.4)[..., None] ** .55
    C = C * (1 + .085 * m['grain'] + .05 * n(.11, 16, 3))[..., None]; C = C * (1 - .26 * m['tool'] * smooth(-1, 1, n(.03, 17, 2)) - .5 * m['pit'])[..., None]                       # dust and years lie in the furrows
    hand = smooth(-.4, 1.6, n(.07, 18, 3)) * (1 - m['chip']); C = C * (1 - .16 * hand)[..., None]; C = mix(C, np.array([.50, .425, .32], 'f4') * (1 + .10 * m['grain'])[..., None], .55 * m['chip']); return C


def smoked(C, H, m, soot, heat, dust=0.):
    """Lays the fire's traces on: the iron in the stone burnt red, smoke, ash dust. soot 0..1."""
    C = mix(C, C * np.array([1.10, .80, .64], 'f4'), np.clip(heat, 0, 1)); low = np.clip(-(H - ndi.gaussian_filter(H, 6)) / .0006, -.6, 1.); s = np.clip(soot * (1 + .30 * low - .06 * m['grain']), 0, 1); s = np.maximum(s, 0)
    C = C * np.exp(-3.1 * s ** 1.15)[..., None] + np.array([.0105, .0092, .0082], 'f4') * (s * (1 + .3 * m['grain']))[..., None]; C = mix(C, np.array([.40, .375, .345], 'f4'), np.clip(dust, 0, .8)); return np.clip(C, .004, 1), np.clip(.86 - .05 * m['edge'] + .05 * m['chip'] + .06 * s, .5, 1)


def rows(h, step, drop=True):
    """Where the mesh's corners lie along a stone h long: close together at its edges. Without the two rows that go into the joints."""
    n = max(2, round((h - .024) / step)); return np.r_[.0002, .0010, .0024, .0050, np.linspace(.012, h - .012, n + 1), h - .0050, h - .0024, h - .0010, h - .0002]


def around(w, back=.0):
    return np.r_[np.linspace(-DEEP, -BAND - .007, 8), -BAND - .0022, -BAND + .0022, -.008, .008, BAND - .0022, BAND + .0022, np.linspace(BAND + .009, w - .010, 9), w - .0040, w - .0014, w + .0014, w + .0040, w + SIDE * .55, w + SIDE]


def surround(OPEN_W, OPEN_H):
    """V, F, UV of the seven stones and the mortar between them, all in one picture. The pictures are drawn once."""
    keep = os.path.join(GEN, 'hearthstone.npz'); names = [f'{GEN}/hearthstone_{k}.png' for k in 'cnr']
    if not all(map(os.path.exists, [keep, *names])):
        A = Atlas(2048, (.20, .165, .125)); VV, FF, UU = [], [], []; count = 0; F0 = -PROUD; half = OPEN_W / 2; top = OPEN_H - .004
        def lay(G, us, vs, x0, y0, sheet, flip=False, skip=lambda i, j: False):
            """A grid of corners G [row, column] with its place in the picture."""
            nonlocal count
            nv, nu = G.shape[:2]; VV.append(G.reshape(-1, 3)); u = (x0 + np.asarray(us) / sheet.px) / A.n; v = (y0 + np.asarray(vs) / sheet.px) / A.n
            for j in range(nv - 1):
                for i in range(nu - 1):
                    if skip(i, j): continue
                    q = [(j, i), (j, i + 1), (j + 1, i + 1), (j + 1, i)]; q = q[::-1] if flip else q; FF.append([count + a * nu + b for a, b in q]); UU.extend((u[b], v[a]) for a, b in q)
            count += nv * nu
        cur = [6, 6 + round((DEEP + LINTEL[1] + SIDE) / PX) + 10]; line = 0
        for side, stones in ((-1, LEFT), (1, RIGHT)):
            z = JOINT * .8
            for k, (h, w) in enumerate(stones):
                if k == len(stones) - 1: h = top - z
                seed = 11 + k + 5 * (side > 0); D = .050; S = Sheet(DEEP + w + SIDE, h + 2 * D, PX); U = (S.u - DEEP) if side > 0 else (w + SIDE - S.u); V = S.v - D
                stopz = (V + z); c = .004 + (CHAMFER - .004) * smooth(.050, .078, stopz) * smooth(top - .040, top - .066, stopz)
                x, y, nx, ny = section(U, w, c); P = np.stack([side * (half + x), F0 + y, z + V], -1).astype('f4'); Vc = np.clip(V, 0, h)
                chips = {12: [(w, h, .021, .0085), (BAND, .0, .017, .006)], 16: [(w, .0, .024, .009)], 17: [(BAND * .5, h * .62, .015, .0055)], 13: [(w, 0, .015, .006)], 18: [(w, h * .4, .013, .005)]}.get(seed, [])
                H, m = dressed(U, Vc, P, w, h, seed, (.95, 2.1, 1.05, 2.25, .85, 2.0)[(seed * 7) % 6], chips); C = sandstone(P, U, Vc, m, seed, along=1)
                # smoke creeps out from under the lintel; what the flames see turns red first, then black toward the back and the top
                n = m['n']; rag = .6 * n(.05, 20, 4) + .25 * n(.012, 21, 2); inn = y; zz = P[..., 2]; reveal = smooth(.004, .02, y - x)
                soot = reveal * np.clip(.34 * smooth(.02, .17, inn + .020 * rag) + .66 * smooth(.30, .69, zz + .06 * rag + .5 * (inn - .08)), 0, 1) + (1 - reveal) * .62 * smooth(.085, .0, x + .020 * rag + .5 * np.clip(top - zz, 0, 1) ** 1.3) * smooth(.36, .70, zz + .05 * rag)
                heat = reveal * smooth(-.01, .09, inn) * smooth(.60, .22, zz + .05 * rag) * .75 + .16 * smooth(.05, 0, x) * smooth(.5, .1, zz); dust = .42 * smooth(.045, .0, zz + .012 * rag) * smooth(-.6, 1, n(.02, 22, 3))
                C, R = smoked(C, H, m, soot, heat, dust); edge = smooth(-.0005, -.004, np.minimum(V, h - V)); C = C * (1 - .45 * edge)[..., None]
                us = around(w); us = us if side > 0 else (w + SIDE - us)[::-1]; us = us + (DEEP if side > 0 else 0); vs = rows(h, .0125) + D; hh, N = S.corners(H, us, vs); N = mix(N, (.5, .5, 1.), (np.minimum(V, h - V) < .0004) * 1.)
                Uv = us - DEEP if side > 0 else w + SIDE - us; x, y, nx, ny = section(np.broadcast_to(Uv, hh.shape), w, S.look(c, us, vs)); Z = z + np.broadcast_to((vs - D)[:, None], hh.shape); G = np.stack([side * (half + x + nx * hh), F0 + y + ny * hh, Z], -1)
                # into the joints: from its edges each stone goes straight back into the wall
                r0, r1 = G[:1].copy(), G[-1:].copy()
                for r, zz_ in ((r0, -.0), (r1, 0)): r[..., 0] -= side * nx[:1] * (D - .002); r[..., 1] -= ny[:1] * (D - .002)
                G = np.concatenate([r0, G, r1]); vs2 = np.r_[.001, vs, h + 2 * D - .001]
                # and behind the reveal into the thickness of the wall
                b = G[:, :1].copy() if side > 0 else G[:, -1:].copy(); b[..., 0] += side * .030; G = np.concatenate([b, G], 1) if side > 0 else np.concatenate([G, b], 1); us2 = np.r_[us[0] + .0005, us] if side > 0 else np.r_[us, us[-1] - .0005]
                if cur[0] + S.nw + 6 > A.n: cur = [6, cur[1] + line + 10]; line = 0
                A.put(cur[0], cur[1], C=C, N=N, R=R); lay(G, us2, vs2, cur[0], cur[1], S); cur[0] += S.nw + 10; line = max(line, S.nh); z += h + JOINT
        # the lintel: the same section, lying; its picture runs along it
        L, w = LINTEL; seed = 31; D = SIDE; S = Sheet(L + 2 * D, DEEP + w + SIDE, PX); X = S.u - D; U = S.v - DEEP; Xc = np.clip(X, 0, L); xx = Xc - L / 2; zb = top + JOINT * .8
        def place(U, xx, c):
            x, y, nz, ny = section(U, w, c); r = CAMBER * np.clip(1 - (xx / half) ** 2, 0, 1); return np.stack([xx, F0 + y, zb + x + r * (1 - x / w)], -1), nz, ny, x, y
        c = .004 + (CHAMFER * .9 - .004) * smooth(half - .030, half - .058, abs(xx)); P, nz, ny, x, y = place(U, xx, c); P = P.astype('f4')
        H, m = dressed(U, Xc, P, w, L, seed, 1.16, [(BAND * .7, L * .335, .020, .0065), (w, L * .81, .026, .008), (0, L * .90, .001, 0), (w, .0, .020, .008)]); C = sandstone(P, U, Xc, m, seed, along=1); n = m['n']
        crack = np.exp(-((xx - .118 - .055 * (x - .05) - .006 * n(.05, 24, 3)) / .00055) ** 2) * smooth(.135, .10, x + .01 * n(.02, 25)) * (U > -.05); H = H - .0012 * crack
        rag = .6 * n(.055, 20, 4) + .25 * n(.014, 21, 2); reveal = smooth(.004, .02, y - x); plume = smooth(.175, -.045, x + .038 * rag + .16 * (abs(xx + .02) / half) ** 2.2 + .012 * n(.025, 26, 3)); lick = np.exp(-((xx + .04 + .03 * n(.09, 27, 2)) / .26) ** 2)
        soot = np.where(U > w, .30, 0) + reveal * np.clip(.55 + .5 * smooth(0, .10, y + .02 * rag), 0, 1) * smooth(half + .02, half - .02, abs(xx)) + (1 - reveal) * (.90 * plume * (.52 + .48 * lick)); heat = .35 * smooth(.09, 0, x) * smooth(half, .3, abs(xx)) * (1 - reveal)
        C = C * (1 - .55 * crack)[..., None]; C, R = smoked(C, H, m, soot, heat, .20 * (U > w) * smooth(-.6, .8, n(.02, 28, 2))); vs = around(w) + DEEP; us = rows(L, .0150) + D; hh, N = S.corners(H, us, vs); N = mix(N, (.5, .5, 1.), (np.minimum(X, L - X) < .0004) * 1.)
        Xv, Uv = np.broadcast_to(us - D - L / 2, hh.shape), np.broadcast_to((vs - DEEP)[:, None], hh.shape); G, nz, ny, _, y = place(Uv, Xv, S.look(c, us, vs)); G[..., 1] += ny * hh; G[..., 2] += nz * hh
        a, b = G[:, :1].copy(), G[:, -1:].copy()
        for q in (a, b): q[..., 1] = np.where(vs[:, None] - DEEP > 0, .006, q[..., 1])
        G = np.concatenate([a, G, b], 1); us2 = np.r_[.001, us, L + 2 * D - .001]; G = np.concatenate([G[:1] + (0, 0, .03), G]); vs2 = np.r_[vs[0] + .0005, vs]
        A.put(6, 6, C=C, N=N, R=R); lay(G, us2, vs2, 6, 6, S)
        # mortar: a core a little behind the faces, which also keeps the light in
        S = Sheet(.26, .26, PX); P = np.stack([S.u, S.v, 0 * S.u], -1); n = lambda c, s, o=1, g=.5: noise(P, c, 700 + s, o, g); H = .0005 * n(.012, 1, 3) + .00030 * n(.0022, 2, 2, .8); C = np.array([.235, .195, .150], 'f4') * (1 + .14 * n(.0022, 2, 2, .8) + .12 * n(.05, 3, 3))[..., None]; x0, y0 = cur if cur[0] + S.nw + 6 < A.n else (6, cur[1] + line + 10)
        A.put(x0, y0, C=C, N=normal(*slopes(H, S.px)), R=np.full(S.u.shape, .95, 'f4')); j = CHAMFER + .001                    # (further back than the worn edge is deep, or its corner looks out of the stone)
        def box(x0_, x1_, y0_, y1_, z0_, z1_):
            for (o, a, b) in (((x0_, y0_, z0_), (x1_ - x0_, 0, 0), (0, 0, z1_ - z0_)), ((x1_, y0_, z0_), (0, y1_ - y0_, 0), (0, 0, z1_ - z0_)), ((x0_, y1_, z0_), (0, y0_ - y1_, 0), (0, 0, z1_ - z0_)), ((x0_, y1_, z0_), (x1_ - x0_, 0, 0), (0, y0_ - y1_, 0)), ((x0_, y0_, z1_), (x1_ - x0_, 0, 0), (0, y1_ - y0_, 0))):
                o, a, b = map(np.array, (o, a, b)); la, lb = np.linalg.norm(a), np.linalg.norm(b); na, nb = max(1, round(la / .10)), max(1, round(lb / .06)); s, t = np.linspace(0, 1, na + 1), np.linspace(0, 1, nb + 1); G = o + s[None, :, None] * a + t[:, None, None] * b; fold = lambda q: .004 + .25 * abs((q * 1.0 / .25 + 1) % 2 - 1)
                lay(G, [fold(q * la) for q in s], [fold(q * lb + .07) for q in t], x0, y0, S)
        for side, st in ((-1, LEFT), (1, RIGHT)): w = min(q[1] for q in st) - j; a, b = sorted((side * (half + j), side * (half + w))); box(a, b, F0 + j, DEEP + F0, -.004, top + JOINT)
        A.write(f'{GEN}/hearthstone'); np.savez_compressed(keep, V=np.concatenate(VV), F=np.array(FF), U=np.array(UU))
    d = np.load(keep); return d['V'], d['F'], d['U'], names


THICK, EDGE, SLABS = .062, .062, ((-1.345, .309), (.316, 1.345))         # the hearth's two slabs, from the middle of the fire
FRONT, BACK = -.625, .012


def fold(t, n=None):
    """Over a worn edge: t > 0 runs on along the top, t < 0 down the side (and, past THICK, back underneath). Gives how far in and how far down."""
    def path(t): d = -t; return np.where(d < 0, t, np.where(d < THICK, 0., d - THICK)), np.where(d < 0, 0., np.where(d < THICK, d, THICK))
    k = np.linspace(-1.8, 1.8, 9); g = np.exp(-.5 * k * k); g /= g.sum(); e = .0052; return [sum(a * path(t + q * e)[i] for a, q in zip(g, k)) for i in (0, 1)]


def slabs():
    """V, F, UV of the hearth's slabs: riven flagstone, worn where people sit and sweep, with ash, soot and a few burns before the fire."""
    keep = os.path.join(GEN, 'slab.npz'); names = [f'{GEN}/slab_{k}.png' for k in 'cnr']
    if not all(map(os.path.exists, [keep, *names])):
        A = Atlas(2048, (.12, .105, .09)); VV, FF, UU = [], [], []; count = 0; y0 = 6; under = .040; deep = BACK - FRONT; ph = picture(tex('rock_surface', 'diff', '1k')); g = ph.mean(-1); g = g / ndi.gaussian_filter(g, 40, mode='wrap'); lo = ndi.gaussian_filter(ph, (6, 6, 0), mode='wrap'); lo = lo / lo.mean((0, 1)); rng = np.random.default_rng(8)
        for k, (a, b) in enumerate(SLABS):
            L = b - a; S = Sheet(L + 2 * EDGE, THICK + under + deep, SLAB_PX); u, v = S.u - EDGE, S.v - THICK - under; e = np.minimum(u, L - u); ix, dx = fold(e); iy, dy = fold(v); xx = np.where(u < L / 2, a + ix, b - ix); yy = FRONT + iy; P = np.stack([a + u, FRONT + v, 0 * u + k * 3], -1); n = lambda c, s, o=1, g=.5: noise(P, c, 800 + 40 * k + s, o, g)
            topside = smooth(-.004, .010, np.minimum(e, v)); near = np.exp(-(np.clip(-yy, 0, 1) / .20) ** 2) * smooth(.80, .30, abs(xx)); sat = smooth(.35, 1.2, n(.30, 1, 2) + 1.1 * near)                  # where feet, wood and brooms go
            # it splits along its beds: shallow steps with ragged edges, a few beds deep
            q = 1.05 * n(.31, 2, 5, .44) + .14 * n(.02, 3, 3) * smooth(-.5, 1, n(.12, 4)); lay = np.floor(q); f = q - lay; soft = smooth(-1.1, .7, n(.10, 4, 3) + .9 * sat); wide = .05 + .55 * soft; edge = smooth(.0, 1., f / wide); step = lay + edge; rip = np.exp(-(f / .05) ** 2) * (1 - soft); H = .00120 * step + .00085 * n(.09, 5, 3) + .00034 * n(.022, 6, 3) * (1 - .4 * sat)
            grain = n(.0024, 7, 2, .7); pit = smooth(1.6, 2.4, n(.009, 8, 2)); H = H + .00013 * grain * (1 - .4 * sat) - .0009 * pit * (1 - .5 * sat); vein = np.exp(-(n(.21, 9, 4) / .012) ** 2) * smooth(.2, 1.2, n(.16, 10, 2)); H = H - .0007 * vein
            rough = 1 - topside; split = n((.045, .022, .045), 11, 4, .42); H = H * topside + rough * (.0017 * split * smooth(-.002, -.014, np.minimum(e, v)) + .00016 * grain); arris = np.maximum(smooth(.016, .002, abs(e)), smooth(.016, .002, abs(v))); k1 = smooth(.9, 1.7, n(.024, 12, 3)) * arris; k2 = smooth(.5, 1.6, n(.0065, 13, 2)) * arris; H = H - .0040 * k1 - .0010 * k2 - .0016 * smooth(.05, .0, np.minimum(e, v)) * topside
            H = np.minimum(H - np.quantile(H[topside > .9], .985), .0012)
            C = np.array([.262, .232, .190], 'f4') * (1 + .06 * (k - .5)) * np.ones((*u.shape, 1), 'f4'); r = np.random.default_rng(60 + k).random(64); t = r[lay.astype(int) % 64]; t = t * edge + r[(lay.astype(int) - 1) % 64] * (1 - edge); C = C * (1 + .34 * (t - .5))[..., None]; C = mix(C, C * np.array([1.12, .88, .64], 'f4'), .50 * smooth(.5, 2.0, n(.10, 14, 4) + .5 * rip)); C = mix(C, C * np.array([.82, .92, 1.02], 'f4'), .6 * smooth(.4, 1.8, n(.16, 15, 3)))
            C = C * (1 + .75 * (sample(lo, P[..., 0] / 1.1 + .3, P[..., 1] / 1.1 + .37 * k) - 1)); C = C * np.clip(sample(g, P[..., 0] / .8, P[..., 1] / .8 + .2 + .37 * k), .6, 1.5)[..., None] ** .8; C = C * (1 + .075 * grain - .30 * pit - .22 * rip * smooth(.0, .02, e) + .05 * n(.05, 16, 3) - .5 * vein)[..., None]; C = mix(C, np.array([.36, .325, .27], 'f4'), .5 * np.clip(k1 + .6 * k2, 0, 1))
            # before the fire: smoke at the very edge, then ash the broom left lying in the hollows, spilt flakes, the marks of sparks
            low = np.clip(.5 - (H - ndi.gaussian_filter(H, 9)) / .0007, 0, 1.4); ma = smooth(.86, .30, abs(xx) + .05 * n(.07, 17, 3)); d = -yy; rag = n(.055, 18, 4); soot = .74 * smooth(.115, -.01, d + .022 * rag) * smooth(.62, .46, abs(xx) + .02 * rag) + .30 * smooth(.33, .02, d + .05 * rag) * ma; C = C * np.exp(-1.9 * soot)[..., None]
            sweep = n((.012, .16, .1), 19, 3); film = np.clip(np.exp(-np.clip(d - .02, 0, 1) / .125) * ma * (.60 + .26 * n(.10, 20, 4) + .20 * sweep), 0, 1) * (.35 + .75 * low); flakes = smooth(1.75, 2.15, n(.0055, 21, 2) + .55 * np.exp(-np.clip(d, 0, 1) / .16) * ma + .25 * n(.05, 22, 2) - .25); ash = np.clip(.62 * film + .75 * flakes * np.exp(-np.clip(d, 0, 1) / .30) * ma, 0, .9) * topside
            C = mix(C, np.array([.435, .415, .388], 'f4') * (1 + .10 * grain)[..., None], ash); H = H + .00035 * flakes * np.exp(-np.clip(d, 0, 1) / .3) * ma * topside
            for _ in range(26):
                sx, sy, sr = rng.normal(0, .30), -rng.gamma(2.0, .085) - .02, rng.uniform(.0016, .0050) * (1.5 if rng.random() < .15 else 1); w = np.hypot(xx - sx, (yy - sy) * rng.uniform(.75, 1.2)) + .0011 * n(.004, 23, 2)
                if not a + .01 < sx < b - .01: continue
                C = C * (1 - .80 * smooth(sr, sr * .45, w))[..., None]; C = mix(C, C * np.array([.60, .44, .33], 'f4'), .75 * smooth(sr * 2.6, sr * .9, w)); H = H - .0004 * smooth(sr, sr * .4, w)
            grime = smooth(.012, .001, abs(e)) * (abs(xx - .3125) < .05) + smooth(.022, .0, deep - v); C = C * (1 - .50 * np.clip(grime, 0, 1))[..., None]; C = np.clip(C, .006, 1); R = np.clip(.80 - .20 * sat * topside + .14 * ash + .05 * pit - .03 * grain * .5, .45, 1)
            ends = np.r_[-EDGE, -.030, -.0105, -.0050, -.0010, .0030, .0095]; us = np.r_[ends, np.linspace(.028, L - .028, round(L / .030)), L - ends[::-1]] + EDGE; vs = np.r_[-THICK - under, -THICK - .006, -THICK, ends[1:], np.linspace(.028, deep - .006, 21), deep] + THICK + under; hh, N = S.corners(H, us, vs)
            E, Y = np.meshgrid(us - EDGE, vs - THICK - under); m = np.minimum(E, L - E); ix, dx = fold(m); iy, dy = fold(Y); G = np.stack([np.where(E < L / 2, a + ix, b - ix), FRONT + iy, -dx - dy], -1); t = .0006
            def slope(f, t0): p, q = f(t0 + t), f(t0 - t); return p[0] - q[0], p[1] - q[1]
            sx, zx = slope(fold, m); sy, zy = slope(fold, Y); nx, ny = -zx / t / 2, -zy / t / 2; n3 = np.stack([np.where(E < L / 2, -1, 1) * abs(nx), -abs(ny) * (Y > -THICK), np.where(Y < -THICK, -1, np.clip(1 - np.maximum(abs(nx), abs(ny)), 0, 1))], -1); n3 = n3 / np.linalg.norm(n3, axis=-1, keepdims=True); G = G + n3 * hh[..., None]
            nv, nu = hh.shape; U = (6 + us / S.px) / A.n; W = (y0 + vs / S.px) / A.n; VV.append(G.reshape(-1, 3)); il, ir = 4, nu - 5; jf = 3 + 3          # the lines that run just over each edge
            for j in range(nv - 1):
                for i in range(nu - 1):
                    if (i < il or i >= ir) and j < jf: continue
                    q = [(j, i), (j, i + 1), (j + 1, i + 1), (j + 1, i)]; FF.append([count + c * nu + d for c, d in q]); UU.extend((U[d], W[c]) for c, d in q)
            # the upright edges, where front and ends meet
            for c in range(1, il + 1):
                for x, o, turn in ((il, -1, 1), (ir, 1, -1)):
                    f = [(jf, x + o * c), (jf - c, x), (jf - c + 1, x)] + ([(jf, x + o * (c - 1))] if c > 1 else []); w = [(jf - c, x), (jf - c, x), (jf - c + 1, x), (jf - c + 1, x)][:len(f)]; FF.append([count + y * nu + z for y, z in f[::turn]] + [-1] * (4 - len(f))); UU.extend((U[z], W[y]) for y, z in w[::turn])
            count += nv * nu; A.put(6, y0, C=C, N=N, R=R); y0 += S.nh + 12
        # what fills the joint between them: old mortar with ash trodden into it
        x0, x1 = SLABS[0][1] - .005, SLABS[1][0] + .005; y = np.r_[FRONT + .010, FRONT + .0101, np.linspace(FRONT + .016, BACK, 21), BACK + .03]; z = np.r_[-THICK, -.013, -.0085 + .0015 * np.sin(y[2:-1] * 90), -.006]; VV.append(np.stack([np.tile([x0, x1], 24), np.repeat(y, 2), np.repeat(z, 2)], -1)); P = np.stack([*np.meshgrid(np.arange(1400) * .0005, np.arange(40) * .0005), np.zeros((40, 1400))], -1); C = mix((.12, .10, .08), (.34, .32, .295), smooth(-1.2, 1.4, noise(P, .03, 850, 3)) * np.linspace(.3, 1, 1400)[None]) * (1 + .12 * noise(P, .002, 851, 2))[..., None]
        A.put(6, y0, C=C.astype('f4'), N=normal(*slopes(.0006 * noise(P, .006, 852, 3), .0005)), R=np.full(C.shape[:2], .95, 'f4')); t = lambda i: (6 + 1390 * i / 23 + 4) / A.n
        for i in range(23): q = [2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2]; FF.append([count + x for x in q]); UU.extend([(t(i), (y0 + 4) / A.n), (t(i), (y0 + 36) / A.n), (t(i + 1), (y0 + 36) / A.n), (t(i + 1), (y0 + 4) / A.n)])
        count += 48                                                             # and bedding mortar under the rubble at their back, where one could else look through
        for xa, xb in ((-1.30, -.50), (.50, 1.30)):
            VV.append(np.array([(xa, BACK - .004, -.0035), (xb, BACK - .004, -.0035), (xb, BACK + .075, -.0035), (xa, BACK + .075, -.0035)])); FF.append([count, count + 1, count + 2, count + 3]); UU.extend([(t(0), (y0 + 4) / A.n), (t(23), (y0 + 4) / A.n), (t(23), (y0 + 36) / A.n), (t(0), (y0 + 36) / A.n)]); count += 4
        A.write(f'{GEN}/slab'); np.savez_compressed(keep, V=np.concatenate(VV), F=np.array(FF), U=np.array(UU))
    d = np.load(keep); return d['V'], d['F'], d['U'], names


def thing(name, V, F, U, mat, at, angle=48):
    me = bpy.data.meshes.new(name); me.from_pydata((V + np.array(at)).tolist(), [], [[i for i in f if i >= 0] for f in F.tolist()]); uv = me.uv_layers.new(name='UVMap'); uv.data.foreach_set('uv', np.asarray(U, 'f4').ravel()); me.materials.append(mat); me.polygons.foreach_set('use_smooth', [True] * len(F)); me.update()
    import bmesh
    b = bmesh.new(); b.from_mesh(me); bmesh.ops.dissolve_degenerate(b, dist=1e-6, edges=b.edges[:]); bmesh.ops.delete(b, geom=[f for f in b.faces if f.calc_area() < 1e-10], context='FACES'); b.to_mesh(me); b.free(); me.set_sharp_from_angle(angle=math.radians(angle)); o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o); return o


def mouth(OPEN_W, OPEN_H, at):
    V, F, U, (c, n, r) = surround(OPEN_W, OPEN_H); return thing('hearthstone', V, F, U, pbr('hearthstone', color=c, normal=n, rough=r), at)


def hearthslabs(at):
    V, F, U, (c, n, r) = slabs(); return thing('slab', V, F, U, pbr('slab', color=c, normal=n, rough=r), at)


if __name__ == '__main__':
    from common import reset, tris
    reset(); o = mouth(.95, .70, (0, 0, 0)); p = hearthslabs((0, 0, 0)); print(tris([o]), tris([p]), 'triangles')
