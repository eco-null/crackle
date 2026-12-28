"""Turns the baked room into what the page loads: python pack.py DIR ASSETS [scale]

ASSETS/room.bin      deflated: a JSON head and the meshes (quantized, meshopt), the coarse light grid and the lightmaps' base
ASSETS/*.webp        the materials' pictures, and the lightmaps' detail

A lightmap has to hold a fire and the far end of a dark ceiling. Its light is the product of a small half-float picture and a full-size
8-bit one that says how much each spot differs from it: sqrt(light / base / 4). Smooth walls then lie flat in the 8 bits and show no steps.
"""
import hashlib, json, os, re, sys, zlib
import numpy as np
from PIL import Image
import meshoptimizer as mo
import settle

SRC, OUT = sys.argv[1], sys.argv[2]; SCALE = float(sys.argv[3]) if len(sys.argv) > 3 else 1.
info = json.load(open(f'{SRC}/info.json')); looks = json.load(open(f'{SRC}/looks.json')); os.makedirs(OUT, exist_ok=True)
for f in os.listdir(OUT):
    if f.endswith(('.webp', '.bin')) and f not in ('outside.webp', 'flame.webp', 'flame-way.webp'): os.remove(f'{OUT}/{f}')      # (the wood outside comes from outside.py, the flames from flames.py)
same = {}
def one(x):
    """A picture that came in twice, with a model used twice, is one."""
    if isinstance(x, list): return [one(y) for y in x]
    return same.setdefault(hashlib.md5(open(x, 'rb').read()).digest(), x) if isinstance(x, str) and os.path.isfile(x) else x
looks = {k: {a: one(b) for a, b in m.items()} for k, m in looks.items()}
head = dict(meshes=[], materials=[], maps={}, grid=info['grid']); blob = []; pos = 0


def put(b):
    global pos
    pad = -len(b) % 4; blob.append(b + b'\0' * pad); at = pos; pos += len(b) + pad; return [at, len(b)]


# ---------- pictures ----------
SIZE = {'floor': 2048, 'stone': 2048, 'plaster': 2048, 'beam': 1024, 'beam_end': 1024, 'boards': 1024, 'trim': 1024, 'slab': 2048, 'hearthstone': 2048, 'firebox': 2048, 'fire_logs': 2048, 'fire_embers': 2048, 'fire_grate': 1024, 'iron': 512, 'brass': 512, 'B0714QGC72': 2048, 'B071W5V75T': 1024, 'B0735VV7XT': 2048, 'B07HSG8DPR': 1024,
        'library_top': 2048, 'library_books': 2048, 'library_records': 2048, 'library_walnut': 2048, 'library_parts': 2048, 'library_shelves': 1024, 'library_metal': 1024, 'library_dial': 1024,          # near the seat, and full of print
        # small things that stand near or are looked at closely
        **{k: 1024 for k in ('AJNGLEHDEBCAAAAAFMBAAAAAAAAAIMDIEPPB', 'AGBBEIKPBOBAAAAAFMBAAAAAAAAAADPLIDGI', 'B07HSGP5PS', 'B07B8NZQ68', 'B07B8PXTSY', 'B07DT153M1', 'B075X1T4ZS', 'antique_ceramic_vase_01', 'potted_plant_04', 'potted_plant_02_pot', 'Ottoman_01', 'ornate_mirror_01', 'Ukulele_01', 'wicker_basket_02', 'chess_set_board', 'potted_plant_01_leaves', 'potted_plant_01_pot', 'fancy_picture_frame_02_canvas', 'hanging_picture_frame_02', 'hanging_picture_frame_03', 'fancy_picture_frame_01', 'wrought_iron', 'tea_set_01', 'dry_branches_medium_01', 'fleece', 'brass_goblets_01', 'marble_bust_01', 'pachira_aquatica_01_leaves', 'mantel_clock_01', 'wooden_lantern_01', 'camera_01', 'Camera_01_body', 'round_spectacles', 'wool_tartan', 'willow')}}
FINE = {'B0735VV7XT': 1024, 'floor': 2048}                                                                    # relief smaller than the colour
srgb = lambda x: np.where(x <= .0031308, x * 12.92, 1.055 * np.clip(x, 0, 1) ** (1 / 2.4) - .055)
linear = lambda x: np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)
made = {}

def load(p, size, mode='RGB'):
    im = Image.open(p)
    if im.mode in ('I;16', 'I'): im = Image.fromarray((np.asarray(im).astype(np.float32) / 257).astype(np.uint8))
    im = im.convert(mode); w, h = im.size; k = size / max(w, h)
    return im if k >= 1 else im.resize((max(4, round(w * k)), max(4, round(h * k))), Image.LANCZOS)

kept = {}
def save(name, im, q):
    """Writes a picture, unless the same one is there already under another name."""
    h = hashlib.md5(im.tobytes() + str((im.size, im.mode, q)).encode()).digest()
    if h in kept: return kept[h]
    kept[h] = name; im.save(f'{OUT}/{name}.webp', quality=q, method=6, exact=True, use_sharp_yuv=True) if im.mode == 'RGB' else im.save(f'{OUT}/{name}.webp', quality=q, method=6, exact=True, alpha_quality=80); return name

RICH = ('fire', 'wrought', 'library', 'wool', 'fleece', 'willow', 'cushion', 'curtain', 'mud', 'bark', 'candle')             # small things whose relief is seen up close
def picture(m, base, size, size_of='', small=False):
    """The material's pictures: colour (its tint in it), and relief x, relief y, roughness in one."""
    key = json.dumps([m['color'], m['tint'], m['alpha'], m['normal'], m['rough'], m['metal'], size])
    if key in made: return made[key]
    r = {}
    if isinstance(m['color'], str):
        im = load(m['color'], size, 'RGBA' if m['alpha'] and m['alpha'][0] == m['color'] else 'RGB')
        if m['alpha'] and im.mode == 'RGB': im.putalpha(load(m['alpha'][0], size).getchannel(m['alpha'][1] if m['alpha'][1] in ('R', 'G', 'B') else 'R').resize(im.size, Image.LANCZOS))
        if m['tint']:
            a = np.asarray(im).astype(np.float32) / 255; a[..., :3] = srgb(linear(a[..., :3]) * np.array(m['tint'], np.float32)); im = Image.fromarray((np.clip(a, 0, 1) * 255 + .5).astype(np.uint8), im.mode)
        r['map'] = save(base, im, 84)
    if m['normal'] or isinstance(m['rough'], list):
        ref = load(m['normal'] or m['rough'][0], min(size, FINE.get(size_of, size), max(256, size // 2) if small and not base.startswith(RICH) else 4096)); n = np.asarray(ref).astype(np.float32) / 255
        if not m['normal']: n = np.stack([np.full(n.shape[:2], .5)] * 2 + [n[..., 0]], -1)
        if isinstance(m['rough'], list): g = load(m['rough'][0], size).resize(ref.size, Image.LANCZOS); rough = np.asarray(g)[..., 'RGB'.index(m['rough'][1])].astype(np.float32) / 255
        else: rough = np.full(n.shape[:2], m['rough'])
        if n[..., :2].std((0, 1)).max() < .006 and rough.std() < .012: r['rough'] = round(float(rough.mean()), 3)           # flat: a figure says as much
        else: r['relief'] = save(base + '-n', Image.fromarray((np.clip(np.stack([n[..., 0], n[..., 1], rough], -1), 0, 1) * 255 + .5).astype(np.uint8)), 80 if ref.width > 1024 else 85)
    if isinstance(m['metal'], list):
        g = np.asarray(load(m['metal'][0], 512))[..., 'RGB'.index(m['metal'][1])]
        if g.std() < 3: r['metal'] = round(float(g.mean()) / 255, 3)
        else: r['metalMap'] = save(base + '-m', Image.fromarray(g).convert('RGB'), 70)
    made[key] = r; return r


names = {}
def material(name, small, parts):
    """Index of a material in the head; copies made by importing a model twice are one."""
    m = looks[name]; base = re.sub(r'(\.\d{3})+$', '', name); size = SIZE.get(base) or next((v for k, v in SIZE.items() if k in ' '.join(parts)), None) or (512 if small else 1024)
    clean = re.sub(r'[^a-z0-9]+', '-', (base if small and len(parts) != 1 or 'light' in base else parts[0].split('.')[0] if len(parts) == 1 and not base.islower() else base).lower()).strip('-')
    shade = any('.shade' in p for p in parts); key = json.dumps([m, shade])
    if key in names: return names[key]
    if any(x['name'] == clean for x in head['materials']): clean += f'-{len(head["materials"])}'
    d = dict(name=clean, **picture(m, clean, size, next((k for k in FINE if k in clean or k.lower() in clean), ''), small))
    if 'map' not in d: d['color'] = [round(x, 4) for x in m['color']]
    if 'relief' not in d and 'rough' not in d: d['rough'] = round(m['rough'], 3) if not isinstance(m['rough'], list) else .6
    if 'metal' not in d and not isinstance(m['metal'], list) and m['metal']: d['metal'] = round(m['metal'], 3)
    for k in ('alpha', 'two', 'coat', 'sheen', 'transmission', 'emit', 'emit_strength'):
        if m.get(k): d[k] = m[k]
    if isinstance(m.get('emit'), str): d['emitMap'] = save(clean + '-e', load(m['emit'], size), 84); del d['emit']
    if m.get('glow'): d['glowMap'] = save(clean + '-g', load(m['glow'], 2048, 'L').convert('RGB'), 82)
    if m['bump'] != 1: d['bump'] = round(m['bump'], 2)
    if shade: d['shade'] = 1
    head['materials'].append(d); names[key] = len(head['materials']) - 1; return names[key]


# ---------- meshes ----------
def octa(n):
    n = n / (np.abs(n).sum(1, keepdims=True) + 1e-9); f = n[:, 2] < 0; a = n[:, :2].copy(); a[f] = (1 - np.abs(n[f][:, [1, 0]])) * np.where(n[f][:, :2] >= 0, 1, -1); return np.round((a * .5 + .5) * 65535).astype(np.uint16)

def rgbm(c):
    """Light in four bytes: square roots, and a shared scale up to 16."""
    c = np.maximum(c, 0); c = c * np.minimum(1, 16 / np.maximum(c.max(1, keepdims=True), 1e-6)); m = np.ceil(np.sqrt(np.clip(c.max(1), 1e-5, 16) / 16) * 255) / 255; return np.concatenate([np.round(np.sqrt(np.clip(c / (m[:, None] ** 2 * 16), 0, 1)) * 255), m[:, None] * 255], 1).astype(np.uint8)

LO = np.array([-5.5, -.2, -4.8]); SPAN = 8.2                                                                # of the page's metres: x, up, toward the viewer
def mesh(name, g, light=None):
    co = np.stack([g['co'][:, 0], g['co'][:, 2], -g['co'][:, 1]], 1); nr = np.stack([g['nr'][:, 0], g['nr'][:, 2], -g['nr'][:, 1]], 1)
    e = np.cross(co[1::3] - co[0::3], co[2::3] - co[0::3]); good = np.linalg.norm(e, axis=1) > 1e-10
    if 'hidden' in g: good &= ~g['hidden']
    mats = g['mats']; remap = np.array([-1] * len(mats))
    part = info[name + '_parts']
    for i, m in enumerate(mats):
        f = (g['mat'] == i) & good
        if f.any(): remap[i] = material(str(m), name == 'V', [part[k] for k in np.unique(g['part'][f])])
    which = remap[g['mat']]
    for k in sorted(set(which[good].tolist())):
        c = np.repeat((which == k) & good, 3); P = np.round((co[c] - LO) / SPAN * 65535)
        if P.min() < 0 or P.max() > 65535: print('OUTSIDE the room:', head['materials'][k]['name'], P.min(0), P.max(0)); P = np.clip(P, 0, 65535)
        uv = g['uv'][c].astype(np.float64); uv[:, 1] = 1 - uv[:, 1]; shift = np.floor(uv.min(0)); uv -= shift; span = max(1e-6, uv.max()); q = np.round(uv / span * 65535).astype(np.uint16)
        cols = [P.astype(np.uint16), np.zeros((len(P), 1), np.uint16), octa(nr[c]), q]
        if light is None: cols.append(np.round(np.clip(np.stack([g['lm'][c][:, 0], 1 - g['lm'][c][:, 1]], 1), 0, 1) * 65535).astype(np.uint16))
        else: cols += [np.ascontiguousarray(x[c]).view(np.uint16) for x in light]
        v = np.ascontiguousarray(np.concatenate(cols, 1)); u, inv = np.unique(v, axis=0, return_inverse=True); idx = inv.reshape(-1).astype(np.uint32)
        idx = mo.optimize_vertex_cache(idx, len(idx), len(u)) if False else idx
        tri = np.zeros_like(idx); mo.optimize_vertex_cache(tri, idx, len(idx), len(u)); out = np.zeros_like(u); n = mo.optimize_vertex_fetch(out, tri, u, len(tri), len(u), u.shape[1] * 2); out = np.ascontiguousarray(out[:n])
        d = dict(kind=name, material=k, count=int(n), stride=u.shape[1] * 2, indices=len(tri), uv=round(float(span), 5), v=put(mo.encode_vertex_buffer(out, n, u.shape[1] * 2)), i=put(mo.encode_index_buffer(tri, len(tri), n)))
        p = out[:, :3] / 65535 * SPAN + LO; d['box'] = [np.round(p.min(0), 3).tolist(), np.round(p.max(0), 3).tolist()]; head['meshes'].append(d)
    print(name, 'triangles', int(good.sum()), 'of', len(good))


# ---------- light ----------
def shrink(a, w, h):
    from cv2 import resize, INTER_AREA
    return resize(a.astype(np.float32), (w, h), interpolation=INTER_AREA)

def grow(a, w, h):
    from cv2 import resize, INTER_LINEAR
    return resize(a, (w, h), interpolation=INTER_LINEAR)

def lightmap(name, a, small=8):
    """a: rows from the bottom up, as Blender keeps them; the page's pictures start at the top. Returns the light as the page will find it."""
    from cv2 import dilate
    a = a[::-1].astype(np.float32); Hh, W = a.shape[:2]; w, h = W // small, Hh // small; base = shrink(a, w, h); peak = shrink(dilate(a, np.ones((small, small))), w, h)
    base = np.maximum(np.maximum(base, dilate(peak, np.ones((3, 3))) / 3.6), 1e-4)
    for _ in range(4): base = np.maximum(base, dilate(base, np.ones((3, 3))) / 7)          # never down a cliff from one cell to the next: halfway between a texel of the one and of the other the product would shine, a bright line on a dark wall
    r = np.sqrt(np.clip(a / grow(base, W, Hh) / 4, 0, 1)); Image.fromarray((r * 255 + .5).astype(np.uint8)).save(f'{OUT}/{name}.webp', quality=90, method=6, use_sharp_yuv=True)
    half = np.ascontiguousarray(np.concatenate([base, np.ones((h, w, 1), np.float32)], 2).astype(np.float16)); head['maps'][name] = dict(w=w, h=h, base=put(zlib.compress(half.tobytes(), 9)))
    return (4 * grow(base, W, Hh) * (np.asarray(Image.open(f'{OUT}/{name}.webp').convert('RGB')).astype(np.float32) / 255) ** 2)[::-1]

def maps():
    for k in 'AB':
        F = [f'{SRC}/F{i}_{k}_clean.npy' for i in range(3)]
        lamps = np.load(f'{SRC}/S_{k}_clean.npy').astype(np.float32) if os.path.exists(f'{SRC}/S_{k}_clean.npy') else None
        if all(map(os.path.exists, F)):
            f = [np.load(x).astype(np.float32) for x in F]; got = lightmap(f'fire-{k.lower()}', sum(f))
            # Where a dark wall lies beside a hearthstone in the picture, a thousand times brighter, the packing leaves a ripple along the border: bright lines on the wall. What the fire's picture
            # holds too much or too little there the lamps' picture gives back.
            if lamps is not None: lamps = np.clip(lamps - (got - sum(f)) / 3, lamps * .3, lamps * 3)
            lum = np.stack([x @ np.array([.2126, .7152, .0722], np.float32) for x in f], -1)[::-1]; Hh, W = lum.shape[:2]; lum = shrink(lum, W // 4, Hh // 4) + 1e-5; v = lum / lum.sum(2, keepdims=True)
            Image.fromarray((np.clip(v, 0, 1) * 255 + .5).astype(np.uint8)).save(f'{OUT}/sway-{k.lower()}.webp', quality=88, method=6, use_sharp_yuv=True)
        if lamps is not None: lightmap(f'light-{k.lower()}', lamps)

def ways():
    """Which way each spot's light comes from, for the relief to be lit by: fitted to how much brighter the leaning surfaces were (bake.py, lean).
    What is kept is the part along the surface, a / (1 + |a|) in the page's axes; light(n) / light(g) is then .5 + .5 n.g + a.n, see FRAG."""
    lum = np.array([.2126, .7152, .0722], np.float32); L = info.get('lean', .75)
    for k in 'AB':
        if not os.path.exists(f'{SRC}/N_{k}.npy'): continue
        N = np.load(f'{SRC}/N_{k}.npy').astype(np.float32)[..., :3] * 2 - 1; ok = np.linalg.norm(N, axis=2) > .5; from_ = settle.NEAREST(ok); N = N[from_[0], from_[1]]; N /= np.linalg.norm(N, axis=2, keepdims=True); Hh, W = N.shape[:2]; g = np.load(f'{SRC}/geo_{k}.npz'); spots = settle.places(np.load(f'{SRC}/lm_{k}.npy'), g['co'], g['nr'], W, Hh)
        for w, name in (('S', 'from'), ('F', 'glare')):
            f = [f'{SRC}/{w}{x}_{k}_clean.npy' for x in 'XYZ']
            if not all(map(os.path.exists, f)): continue
            E0 = sum(np.load(f'{SRC}/{x}_{k}_clean.npy').astype(np.float32) for x in (['S'] if w == 'S' else ['F0', 'F1', 'F2'])) @ lum / (1 if w == 'S' else 3); E0 = shrink(E0, W, Hh); soft = np.quantile(E0, .3) * .02 + 1e-5; A = np.zeros((Hh, W, 3, 3), np.float32); b = np.zeros((Hh, W, 3), np.float32)
            for i, p in enumerate(f):
                n = N.copy(); n[..., i] += L; n /= np.linalg.norm(n, axis=2, keepdims=True); ng = (n * N).sum(2); t = n - N * ng[..., None]; r = (np.load(p).astype(np.float32) @ lum + soft) / (E0 + soft) - .5 - .5 * ng; A += t[..., :, None] * t[..., None, :]; b += t * r[..., None]
            a = np.linalg.solve(A + np.eye(3, dtype=np.float32) * .02, b[..., None])[..., 0]; a = settle.even(a, *spots); a = a[tuple(settle.NEAREST(spots[0]))]; a = np.stack([a[..., 0], a[..., 2], -a[..., 1]], -1); a /= 1 + np.linalg.norm(a, axis=2, keepdims=True)
            Image.fromarray((np.clip(a[::-1] * .5 + .5, 0, 1) * 255 + .5).astype(np.uint8)).save(f'{OUT}/{name}-{k.lower()}.webp', quality=90, method=6, use_sharp_yuv=True)

def corner_light(g):
    """The light on each corner of the small things, evened out over the corners that share a point and a normal."""
    key = np.concatenate([g['vi'][:, None].astype(np.int64), np.round(g['nr'] * 20).astype(np.int64)], 1); _, inv = np.unique(key, axis=0, return_inverse=True); inv = inv.reshape(-1); n = np.bincount(inv)
    # what grain is left goes into the neighbours: the nearest corners of the same thing that face the same way
    from scipy.spatial import cKDTree
    first = np.zeros(len(n), np.int64); first[inv] = np.arange(len(inv)); part = np.repeat(g['part'], 3)[first]; at, nr = g['co'][first].astype(np.float64), g['nr'][first].astype(np.float64)
    d, near = cKDTree(np.concatenate([at, part[:, None] * 100.], 1)).query(np.concatenate([at, part[:, None] * 100.], 1), 10, distance_upper_bound=.05, workers=3); none = near == len(at); near[none] = 0
    w = np.exp(-(d / (d[:, 1:6].clip(0, .05).mean(1, keepdims=True) * 1.3 + 1e-6)) ** 2) * np.clip((nr[near] * nr[:, None]).sum(-1), 0, 1) ** 4; w[none] = 0; w[:, 0] = np.maximum(w[:, 0], 1e-3)
    share = w / w.sum(1, keepdims=True)
    alone = (~none).sum(1) < 5          # corners far apart, as on a painting: there is nobody to call one of them a spark
    def calm(a):
        # a spark among dark neighbours is shared out among all that lies near and faces the same way (settle.py)
        a = np.array(a, np.float64); lum = a @ np.array([.2126, .7152, .0722]); top = np.sort(np.where(none, 0, lum[near]), 1)[:, -4] * 2.5 + 1e-3; k = np.where(alone, 1, np.minimum(1, top / (lum + 1e-9))); over = a * (1 - k)[:, None]; a = a * k[:, None]
        lit = (a @ np.array([.2126, .7152, .0722]))[near]; a += settle.spread(at, nr, over, ((lit * share).sum(1) + 2e-3).astype(np.float32))
        return np.stack([(a[:, i][near] * share).sum(1) for i in range(3)], 1)
    # wool: its corners lie buried in one another and are dark by chance; it takes what the fleece round about gets, less toward its roots
    wool = np.isin(part, [i for i, q in enumerate(info['V_parts']) if q.startswith('sheepskin')]); W = None
    if wool.any(): W = cKDTree(at[wool]).query(at[wool], 120, workers=3)[1]; deep = at[wool][:, 2]; deep = .5 + .5 * np.clip((deep - deep.min()) / (np.quantile(deep, .9) - deep.min()), 0, 1)
    def calm_all(a):
        a = calm(a)
        if W is not None: v = a[wool]; n8 = v[W]; l = n8.sum(-1); o = np.argsort(l, 1)[:, 72:114]; a[wool] = np.take_along_axis(n8, o[..., None], 1).mean(1) * deep[:, None]
        return a
    even = lambda a: calm_all(np.stack([np.bincount(inv, a[:, i]) / n for i in range(3)], 1))[inv]
    sane = lambda a: a * np.minimum(1, 60 / np.maximum(a.max(1, keepdims=True), 1e-6))
    # a painting's corners lie under its frame, where no light comes; they take that of the nearest one in the open, or the dark would reach halfway to its middle
    raw = {}
    def load_(w):
        if w not in raw: raw[w] = np.nan_to_num(np.load(f'{SRC}/{w}_V.npy').astype(np.float64)[:, :3]) if os.path.exists(f'{SRC}/{w}_V.npy') else np.zeros_like(g['co'], np.float64)
        return raw[w]
    flat = np.repeat(np.array([bool(re.search('artwork|canvas', str(m))) for m in g['mats']])[g['mat']], 3); dark = flat & (sum(load_(w).sum(1) for w in ('S', 'F0', 'F1', 'F2')) < 1e-5); lit = np.nonzero(flat & ~dark)[0]
    if dark.any() and len(lit): spot = lambda i: np.concatenate([g['co'][i], np.repeat(g['part'], 3)[i, None] * 100.], 1); of = np.arange(len(flat)); of[dark] = lit[cKDTree(spot(lit)).query(spot(np.nonzero(dark)[0]))[1]]; print('corners under a frame', dark.sum())
    else: of = slice(None)
    get = lambda w: even(sane(load_(w)[of]))
    S = get('S'); F = [get(f'F{i}') for i in range(3)]
    if 'glow' in g: S = S + g['glow'] * info.get('shades', 1.8)
    return bytes_of(S, F)

def bytes_of(S, F):
    """The light on corners as the page reads it: S the lamps', F the fire's from its three places."""
    f = sum(F); own = f @ np.array([.2126, .7152, .0722]); k = (own / (own + .5))[:, None]; fire = np.array([1., .43, .125]); f = f * (1 - k) + own[:, None] * fire / (fire @ np.array([.2126, .7152, .0722])) * k          # close to the fire its light has its colour
    lum = np.stack([x @ np.array([.2126, .7152, .0722]) for x in F], 1) + 1e-5; v = np.round(lum / lum.sum(1, keepdims=True) * 255); return [rgbm(S), rgbm(f), np.concatenate([v, np.zeros((len(v), 1))], 1).astype(np.uint8)]

def grid():
    """Where the light comes from, all over the room: for each cell the first-order part of its light over the even part, for lamps and fire."""
    from scipy.ndimage import distance_transform_edt, gaussian_filter
    nx, ny, nz = info['grid']; res = []
    for w in ('S', 'F'):
        f = [f'{SRC}/S_G.npy'] if w == 'S' else [f'{SRC}/F{i}_G.npy' for i in range(3)]
        if not all(map(os.path.exists, f)): res.append(np.full((nz, ny, nx, 4), 128, np.uint8)); continue
        a = sum(np.load(x).astype(np.float32)[..., :3] for x in f) @ np.array([.2126, .7152, .0722], np.float32); e = a.reshape(-1)[:nx * ny * nz * 6].reshape(nx, ny, nz, 6)          # +x -x +y -y +z -z
        ok = (e > 1e-5).sum(-1) >= 4; ix = distance_transform_edt(~ok, return_distances=False, return_indices=True); e = e[tuple(ix)]; mean = e.mean(-1) + 1e-6
        d = np.stack([(e[..., 0] - e[..., 1]) / 2, (e[..., 4] - e[..., 5]) / 2, -(e[..., 2] - e[..., 3]) / 2], -1) / mean[..., None]                                                    # the page's axes
        d = np.stack([gaussian_filter(d[..., i], .6) for i in range(3)], -1); q = np.round(np.clip(d / 3, -1, 1) * 127 + 128).astype(np.uint8); res.append(np.concatenate([q, np.full((*q.shape[:3], 1), 255, np.uint8)], -1).transpose(2, 1, 0, 3))
    head['gridData'] = [put(zlib.compress(np.ascontiguousarray(x).tobytes(), 9)) for x in res]


SLENDER = ('hanging_picture_frame_02', 'hanging_picture_frame_03', 'fancy_picture_frame_01', 'iron', 'brass', 'library_metal', 'wrought_iron')

def slender(g, light, of=SLENDER, limit=.05, reach=.02):
    """Laths and rods three texels wide lie across the lightmap's grain and come out mottled. They go to the small things: cut into short pieces, each corner with the light of the
    texels round about that face its way."""
    from scipy.spatial import cKDTree
    for k in 'AB':
        h = dict(np.load(f'{SRC}/geo_{k}.npz')); take = ~h['hidden'] & np.isin(h['mats'][h['mat']], of)
        if not take.any(): continue
        c = np.repeat(take, 3); v = np.concatenate([h['co'][c], h['nr'][c], h['uv'][c]], 1).astype(np.float64).reshape(-1, 3, 8); mat, part = h['mat'][take], h['part'][take]
        while True:          # the longest side in two, until none is too long: both neighbours of a side cut it alike
            e = np.linalg.norm(v[:, [1, 2, 0], :3] - v[:, :, :3], axis=2); i = e.argmax(1); long = np.nonzero(e.max(1) > limit)[0]
            if not len(long): break
            i = i[long]; a, b, o = (v[long, (i + q) % 3] for q in range(3)); m = (a + b) / 2; v[long] = np.stack([a, m, o], 1); v = np.concatenate([v, np.stack([m, b, o], 1)]); mat = np.concatenate([mat, mat[long]]); part = np.concatenate([part, part[long]])
        v = v.reshape(-1, 8); v[:, 3:6] /= np.linalg.norm(v[:, 3:6], axis=1, keepdims=True) + 1e-9
        lit = [np.load(f'{SRC}/{w}_{k}_clean.npy').astype(np.float32) for w in ('S', 'F0', 'F1', 'F2')]; got = []
        for a in lit:          # each picture has a size of its own
            if not got or a.shape != got[0]: ok, at, nr = settle.places(np.load(f'{SRC}/lm_{k}.npy'), h['co'], h['nr'], a.shape[1], a.shape[0]); d, near = cKDTree(at).query(v[:, :3], 48, distance_upper_bound=reach * 2.5, workers=3); none = near == len(at); near[none] = 0; w = np.exp(-(d / reach) ** 2) * np.clip((nr[near] * v[:, None, 3:6]).sum(-1), 0, 1) ** 6; w[none] = 0; w[:, 0] += 1e-6; w /= w.sum(1, keepdims=True); got[:] = [a.shape]
            got.append((a[ok][near] * w[..., None]).sum(1).astype(np.float64))
        n = len(mat); at = len(info['V_parts']); names = info[k + '_parts']; info['V_parts'] += names; print('slender', k, int(take.sum()), 'triangles, now', n)
        g = dict(co=np.concatenate([g['co'], v[:, :3].astype(np.float32)]), nr=np.concatenate([g['nr'], v[:, 3:6].astype(np.float32)]), uv=np.concatenate([g['uv'], v[:, 6:].astype(np.float32)]), hidden=np.concatenate([g['hidden'], np.zeros(n, bool)]),
                 mat=np.concatenate([g['mat'], mat + len(g['mats'])]), part=np.concatenate([g['part'], (part + at).astype(g['part'].dtype)]), mats=np.concatenate([g['mats'], h['mats']]))
        light = [np.concatenate([a, b]) for a, b in zip(light, bytes_of(got[1], got[2:]))]
    return g, light

def joints(g, light, of=('hearthstone', 'slab', 'stone')):
    """The sides of the stones that lie in the joints between them. Nobody's eye was found that sees them (bake.py, unseen), but through a joint two millimetres wide the
    evening outside would shine: they go to the small things, with no light on them."""
    for k in 'AB':
        h = np.load(f'{SRC}/geo_{k}.npz'); take = h['hidden'] & np.isin(h['mats'][h['mat']], of)
        if not take.any(): continue
        c = np.repeat(take, 3); n = int(c.sum()); at = len(info['V_parts']); info['V_parts'].append('joints')
        g = dict(co=np.concatenate([g['co'], h['co'][c]]), nr=np.concatenate([g['nr'], h['nr'][c]]), uv=np.concatenate([g['uv'], h['uv'][c]]), hidden=np.concatenate([g['hidden'], np.zeros(n // 3, bool)]),
                 mat=np.concatenate([g['mat'], h['mat'][take] + len(g['mats'])]), part=np.concatenate([g['part'], np.full(n // 3, at, g['part'].dtype)]), mats=np.concatenate([g['mats'], h['mats']]))
        dark = [rgbm(np.zeros((n, 3))), rgbm(np.zeros((n, 3))), np.tile(np.uint8([85, 85, 85, 0]), (n, 1))]; light = [np.concatenate([a, b]) for a, b in zip(light, dark)]
    return g, light

if __name__ == '__main__':
    for k in 'AB': g = dict(np.load(f'{SRC}/geo_{k}.npz')); g['hidden'] = g['hidden'] | np.isin(g['mats'][g['mat']], SLENDER); mesh(k, g)
    g = dict(np.load(f'{SRC}/geo_V.npz')); mesh('V', *slender(*joints(g, corner_light(g)))); maps(); ways(); grid(); head.update(lo=LO.tolist(), span=SPAN)
    for k in ('lamps', 'candles', 'steam'): head[k] = info.get(k, [])
    j = json.dumps(head, separators=(',', ':')).encode(); j += b' ' * (-len(j) % 4)
    open(f'{OUT}/room.bin', 'wb').write(zlib.compress(np.uint32([0x48545248, len(j)]).tobytes() + j + b''.join(blob), 9)); tot = sum(os.path.getsize(f'{OUT}/{f}') for f in os.listdir(OUT))
    print('materials', len(head['materials']), 'draws', len(head['meshes']), 'room.bin', round(os.path.getsize(f'{OUT}/room.bin') / 1e6, 2), 'MB, all', round(tot / 1e6, 2), 'MB')
    for f in sorted(os.listdir(OUT), key=lambda f: -os.path.getsize(f'{OUT}/{f}'))[:14]: print('  ', f, round(os.path.getsize(f'{OUT}/{f}') / 1e3), 'kB')
    js = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'js', 'hearth', 'room.js')
    if os.path.realpath(OUT) == os.path.realpath(os.path.join(os.path.dirname(js), '..', '..', 'assets', 'hearth')):
        import hashlib
        h = hashlib.sha256()
        for f in sorted(os.listdir(OUT)): h.update(open(f'{OUT}/{f}', 'rb').read())
        s = open(js).read(); s = re.sub(r"VERSION = '[^']*'", f"VERSION = '{h.hexdigest()[:8]}'", s, count=1); open(js, 'w').write(s); print('version', h.hexdigest()[:8])
