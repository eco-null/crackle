"""Sparks in baked light.

A path tracer finds small bright things, the inside of a lampshade, the wall right over a bulb, by luck: one ray in a thousand hits, and the spot it came
from gets a thousand times its share. Thrown away, the lamp goes dim. Left where it is, the wall is covered in blots. But what such light does is
known: it is soft, and nearly the same over a hand's breadth or two. So the part of a spot that is far over its surroundings is taken off it and shared out
among everything nearby that faces the same way."""
import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates

LUM = np.array([.2126, .7152, .0722], np.float32)
CELL = .05                                                                                   # of the grid it is shared out in, metres
WAYS = np.array([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)], np.float32)


def spread(at, nr, over, lit, reach=.14):
    """at, nr (n, 3): where the spots are and which way they face. over (n, 3): the light to share out. lit: how light each is without it; what lies in
    the shade gets less of this too. Returns each spot's share; the sum stays."""
    at = np.asarray(at, np.float32); lo = at.min(0) - CELL; size = np.ceil((at.max(0) - lo) / CELL).astype(int) + 2; p = (at - lo) / CELL; cell = np.ravel_multi_index(np.round(p).astype(int).T, size); n = int(np.prod(size))
    res = np.zeros((len(at), 3), np.float32); tot = np.zeros(len(at), np.float32); s = reach / CELL
    for d in WAYS:
        w = np.clip(np.asarray(nr, np.float32) @ d, 0, 1) ** 2; g = lambda x: gaussian_filter(np.bincount(cell, x, n).reshape(size).astype(np.float32), s, mode='constant', truncate=3)
        use = w > .02; look = lambda a: map_coordinates(a, p[use].T, order=1, mode='nearest')
        k = lit[use] * w[use] / (look(g(w * lit)) + 1e-9)
        for i in range(3): res[use, i] += k * look(g(over[:, i] * w)) * w[use]
        tot[use] += w[use] * w[use]
    # w is used twice, on the way in and on the way out: made good by the sum
    res /= tot[:, None] + 1e-6; a, b = over.sum(0), res.sum(0); return res * (a / (b + 1e-9))


def places(lm, co, nr, W, H):
    """For a lightmap W x H: the triangle under each texel (-1: none), where it is and which way it faces. lm: (t, 3, 2) in 0..1, rows from the bottom up, as Blender keeps them."""
    import cv2
    ids = np.full((H, W), -1, np.int32); uv = lm * (W, H); q = np.round((uv - .5) * 16).astype(np.int32)
    for i, t in enumerate(q): cv2.fillConvexPoly(ids, t, i, lineType=8, shift=4)
    ok = ids >= 0; i = ids[ok]; y, x = np.nonzero(ok); a, b, c = (uv[i, k] for k in range(3)); p = np.stack([x + .5, y + .5], 1); u, v, w = b - a, c - a, p - a
    det = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]; det = np.where(np.abs(det) < 1e-9, 1e-9, det); s = np.clip((w[:, 0] * v[:, 1] - w[:, 1] * v[:, 0]) / det, 0, 1)[:, None]; t = np.clip((u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0]) / det, 0, 1)[:, None]
    P = co.reshape(-1, 3, 3); N = nr.reshape(-1, 3, 3).mean(1); return ok, P[i, 0] * (1 - s - t) + P[i, 1] * s + P[i, 2] * t, N[i]


def settle(c, ok, at, nr, times=3., floor=2e-3):
    """c (H, W, 3): a lightmap as it was traced. What stands out of its surroundings is shared out; the surroundings are measured without it."""
    import cv2
    fill = lambda a: a if ok.all() else a[tuple(NEAREST(ok))]
    lum = c @ LUM; H, W = lum.shape; full = fill(lum).astype(np.float32); m5 = cv2.medianBlur(full, 5); half = cv2.resize(full, (W // 2, H // 2), interpolation=cv2.INTER_AREA)
    m10 = cv2.resize(cv2.medianBlur(half, 5), (W, H), interpolation=cv2.INTER_LINEAR); calm = np.minimum(full, 3 * np.maximum(m5, m10) + floor); share = cv2.GaussianBlur(ok.astype(np.float32), (0, 0), 4) + 1e-4
    near = cv2.GaussianBlur(calm * ok, (0, 0), 4) / share; top = times * np.maximum(near, np.minimum(m5, m10)) + floor; lit = (near + floor)[ok]
    k = np.minimum(1, top / (lum + 1e-9)); over = (c * (1 - k[..., None]))[ok]; c = c * k[..., None]; c[ok] += spread(at, nr, over, lit); return c, float((over @ LUM).sum() / ((c[ok] @ LUM).sum() + 1e-9))


def even(c, ok, at, nr, r=2, near=.03):
    """Blurs a map (H, W, n) over r texels each way, but only among spots that lie close together in the room and face the same way: a lath two texels wide keeps
    to itself, whatever lies beside it in the picture."""
    H, W = ok.shape; P = np.zeros((H, W, 3), np.float32); N = np.zeros((H, W, 3), np.float32); P[ok] = at; N[ok] = nr; N /= np.linalg.norm(N, axis=2, keepdims=True) + 1e-9; P[~ok] = 1e3
    out = np.zeros_like(c); tot = np.zeros((H, W), np.float32)
    for y in range(-r, r + 1):
        for x in range(-r, r + 1):
            k = np.exp(-(x * x + y * y) / (.5 * r * r + .5)); A = (slice(max(0, y), H + min(0, y)), slice(max(0, x), W + min(0, x))); B = (slice(max(0, -y), H + min(0, -y)), slice(max(0, -x), W + min(0, -x)))
            w = k * np.exp(-((P[A] - P[B]) ** 2).sum(2) / near ** 2) * np.clip((N[A] * N[B]).sum(2), 0, 1) ** 8; tot[A] += w; out[A] += c[B] * w[..., None]
    return np.where((tot > 1e-6)[..., None], out / (tot[..., None] + 1e-9), c)


def along(c, ok, at, nr, only, r=7, near=.03):
    """The same as even(), farther, for the spots in only: the side of a picture frame is three texels wide and two hundred long, and has no neighbours but those up and down it."""
    H, W = ok.shape; id_ = np.full((H, W), -1, np.int32); id_[ok] = np.arange(len(at)); y0, x0 = np.nonzero(only & ok); me = id_[y0, x0]; N = nr / (np.linalg.norm(nr, axis=1, keepdims=True) + 1e-9); v = c[ok]
    out = np.zeros((len(me), c.shape[2]), np.float32); tot = np.zeros(len(me), np.float32)
    for y in range(-r, r + 1):
        for x in range(-r, r + 1):
            i = id_[np.clip(y0 + y, 0, H - 1), np.clip(x0 + x, 0, W - 1)]; w = np.exp(-(x * x + y * y) / (.5 * r * r)) * (i >= 0) * np.exp(-((at[i] - at[me]) ** 2).sum(1) / near ** 2) * np.clip((N[i] * N[me]).sum(1), 0, 1) ** 12
            tot += w; out += v[i] * w[:, None]
    c = c.copy(); c[y0, x0] = out / (tot[:, None] + 1e-9); return c


def narrow(ok, w=5):
    """Where a chart is less than about 2 w texels wide: too little for a denoiser to go by."""
    from scipy.ndimage import distance_transform_edt, maximum_filter
    d = distance_transform_edt(np.pad(ok, 1))[1:-1, 1:-1]; return ok & (maximum_filter(d, 2 * w + 1) < w)


def NEAREST(ok):
    from scipy.ndimage import distance_transform_edt
    return distance_transform_edt(~ok, return_distances=False, return_indices=True)
