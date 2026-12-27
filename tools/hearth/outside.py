"""What the windows look out on: a snowed-in fir wood at the end of dusk, rendered once with Cycles to a flat picture.

python outside.py OUT.png [width]   (the picture stands a few metres behind each window; the snow in the air is drawn live)
"""
import math, random, sys
import bpy, bmesh
import numpy as np
from mathutils import Vector, Matrix, noise
from common import *


def snow_ground(M):
    bm = bmesh.new(); n = 160; w = 90; uvl = bm.loops.layers.uv.new('UVMap'); V = []
    for i in range(n + 1):
        row = []
        for j in range(n + 1):
            x, y = (i / n - .5) * w, 2 + (j / n) ** 1.6 * 80; h = noise.fractal(Vector((x * .06, y * .06, 0)), 1, 2, 4) * .9 + noise.fractal(Vector((x * .35, y * .35, 3)), 1, 2, 3) * .10 + max(0, y - 18) * .085
            row.append(bm.verts.new((x, y, h - .4)))
        V.append(row)
    for i in range(n):
        for j in range(n): bm.faces.new((V[i][j], V[i + 1][j], V[i + 1][j + 1], V[i][j + 1]))
    me = bpy.data.meshes.new('ground'); bm.to_mesh(me); bm.free(); o = bpy.data.objects.new('ground', me); bpy.context.scene.collection.objects.link(o)
    me.materials.append(M); [setattr(p, 'use_smooth', True) for p in me.polygons]; return o


def snowy(m, amount=.75):
    """Lays snow on whatever faces up: only for this picture, so nodes are fine here."""
    nt = m.node_tree; b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'); g = nt.nodes.new('ShaderNodeNewGeometry'); s = nt.nodes.new('ShaderNodeSeparateXYZ'); nt.links.new(g.outputs['Normal'], s.inputs[0])
    n = nt.nodes.new('ShaderNodeTexNoise'); n.inputs['Scale'].default_value = 3.; ab = nt.nodes.new('ShaderNodeMath'); ab.operation = 'ABSOLUTE'; nt.links.new(s.outputs[2], ab.inputs[0])
    a = nt.nodes.new('ShaderNodeMath'); a.operation = 'MULTIPLY_ADD'; nt.links.new(n.outputs[0], a.inputs[0]); a.inputs[1].default_value = .8; nt.links.new(ab.outputs[0], a.inputs[2])
    r = nt.nodes.new('ShaderNodeMapRange'); nt.links.new(a.outputs[0], r.inputs[0]); r.inputs[1].default_value = 1.12 - amount * .5; r.inputs[2].default_value = 1.32 - amount * .5
    x = nt.nodes.new('ShaderNodeMix'); x.data_type = 'RGBA'; nt.links.new(r.outputs[0], x.inputs[0]); x.inputs[7].default_value = (.80, .84, .90, 1)
    old = b.inputs['Base Color'].links
    if old: nt.links.new(old[0].from_socket, x.inputs[6])
    else: x.inputs[6].default_value = b.inputs['Base Color'].default_value
    nt.links.new(x.outputs[2], b.inputs['Base Color'])


def build(seed=4):
    reset(); sc = bpy.context.scene; rnd = random.Random(seed)
    sn = bpy.data.materials.new('snow'); sn.use_nodes = True; b = sn.node_tree.nodes['Principled BSDF']; b.inputs['Base Color'].default_value = (.80, .84, .90, 1); b.inputs['Roughness'].default_value = .7
    snow_ground(sn); dg = bpy.context.evaluated_depsgraph_get(); ground = bpy.data.objects['ground']; bpy.context.view_layer.update()
    kinds = []
    for name in ('fir_tree_01', 'fir_sapling'):
        objs = ph_model(name, '1k')
        if name == 'fir_tree_01':                                                                   # seven million triangles for three trees: one will do
            objs.sort(key=lambda o: len(o.data.polygons)); [bpy.data.meshes.remove(o.data) for o in objs[1:]]; objs = objs[:1]
        for m in {m for o in objs for m in o.data.materials}: snowy(m)
        lo, hi = bounds(objs); print(name, [round(x, 2) for x in hi - lo], tris(objs), len(objs)); kinds.append((objs, hi - lo))
    def plant(kind, x, y, height):
        objs, d = kinds[kind]; o = objs[rnd.randrange(len(objs))]
        group = [o] if o else objs; lo, hi = bounds(group); s = height / (hi.z - lo.z); c = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
        hit, p, *_ = ground.ray_cast((x, y, 40), (0, 0, -1)); z = p.z if hit else 0
        Mx = Matrix.Translation((x, y, z - .05)) @ Matrix.Rotation(rnd.uniform(0, 6.3), 4, 'Z') @ Matrix.Scale(s, 4) @ Matrix.Translation(-c)
        for g in group: k = bpy.data.objects.new('t', g.data); k.matrix_world = Mx @ g.matrix_world; sc.collection.objects.link(k)
    for _ in range(95):
        y = 13 + rnd.random() ** .8 * 45; x = rnd.uniform(-1, 1) * (8 + y * .72)
        if abs(x + 2 - y * .06) < 2.2 and y < 34: continue                                         # a gap to look through
        plant(0, x, y, rnd.uniform(7, 14))
    for _ in range(26): y = rnd.uniform(7, 16); plant(1, rnd.uniform(-9, 9), y, rnd.uniform(.7, 2.2))
    for objs, _ in kinds:
        for o in objs: o.hide_render = True
    # the last light: a deep blue sky, paler where the sun went, mist between the trunks
    w = bpy.data.worlds.new('w'); sc.world = w; w.use_nodes = True; nt = w.node_tree; bg = nt.nodes['Background']
    t = nt.nodes.new('ShaderNodeTexCoord'); s = nt.nodes.new('ShaderNodeSeparateXYZ'); nt.links.new(t.outputs['Generated'], s.inputs[0]); r = nt.nodes.new('ShaderNodeValToRGB'); nt.links.new(s.outputs[2], r.inputs[0])
    e = r.color_ramp.elements; e[0].position = 0; e[0].color = (.36, .44, .62, 1); e[1].position = .62; e[1].color = (.055, .11, .27, 1); k = e.new(.16); k.color = (.22, .32, .54, 1); nt.links.new(r.outputs[0], bg.inputs[0]); bg.inputs[1].default_value = 1.
    sc.view_layers[0].use_pass_mist = True; w.mist_settings.start = 9; w.mist_settings.depth = 62; w.mist_settings.falloff = 'LINEAR'
    return sc


def develop(exr, out):
    """Mist, and the picture as the page wants it: sRGB, its brightness left to the page."""
    import OpenEXR
    from PIL import Image, ImageFilter
    with OpenEXR.File(exr) as f:
        ch = {}
        for p in f.parts: ch.update({f'{p.header.get("name", "")}|{k}': v.pixels for k, v in p.channels.items()})
    c = next(v for k, v in ch.items() if 'Combined' in k).astype(np.float32); m = next(v for k, v in ch.items() if 'Mist' in k).astype(np.float32); m = m[..., 0] if m.ndim == 3 else m
    # trees and snow without the sky behind them: along a twig both are in one pixel, and only the twig stands in the mist
    h, w = m.shape; al = np.clip(c[..., 3:4], 0, 1); solid = np.maximum(al, 1e-3); tree = c[..., :3] / solid; far = np.clip((m[..., None] - (1 - al)) / solid, 0, 1)
    up = (np.arange(h) + .5) / h; lift = np.tan(np.radians(4)) + (.5 - up) * 2 * np.tan(np.radians(37)) * h / w; z = np.clip(np.sin(np.arctan(lift)), 0, 1)
    sky = np.stack([np.interp(z, (0, .07, .2, .45), v) for v in ((.52, .40, .23, .115), (.50, .44, .33, .19), (.60, .60, .55, .39))], -1)[:, None, :].astype(np.float32); foot = np.array([.40, .42, .56], np.float32)
    a = far ** 1.15 * .80; c = (tree * 1.12 * (1 - a) + foot * a) * al + sky * (1 - al); s = np.clip(np.where(c <= .0031308, c * 12.92, 1.055 * np.clip(c, 0, 1) ** (1 / 2.4) - .055), 0, 1)
    s += (np.random.default_rng(1).random(s.shape) - .5) / 255; im = Image.fromarray((np.clip(s, 0, 1) * 255 + .5).astype(np.uint8)); im.save(out + '.webp', quality=86, method=6, use_sharp_yuv=True); im.save(out + '.png'); print('developed', im.size)


if __name__ == '__main__':
    out = sys.argv[1]; W = int(sys.argv[2]) if len(sys.argv) > 2 else 1536; sc = build()
    cam = bpy.data.objects.new('c', bpy.data.cameras.new('c')); sc.collection.objects.link(cam); sc.camera = cam; cam.location = (0, 0, 1.75); cam.rotation_euler = (math.radians(94), 0, 0); cam.data.angle = math.radians(74)
    sc.render.engine = 'CYCLES'; sc.cycles.samples = 64; sc.cycles.use_denoising = True; sc.render.threads_mode = 'FIXED'; sc.render.threads = 2; sc.cycles.transparent_max_bounces = 24; sc.render.film_transparent = True
    sc.render.resolution_x, sc.render.resolution_y = W, W * 5 // 8
    # colour and distance are joined here: mist is only a mix toward the sky's pale foot
    sc.view_settings.view_transform = 'Raw'; sc.render.image_settings.media_type = 'MULTI_LAYER_IMAGE'; sc.render.image_settings.file_format = 'OPEN_EXR_MULTILAYER'; sc.render.image_settings.color_depth = '16'
    sc.render.filepath = out + '.exr'; bpy.ops.render.render(write_still=True); print('rendered', flush=True)
    develop(out + '.exr', out)
