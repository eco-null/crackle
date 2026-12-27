"""Lights the saved room for Cycles and looks at it: python view.py ROOM.blend OUTPREFIX [names] [spp] [width]"""
import json, math, sys, time
import bpy
from mathutils import Vector
from common import *
from shell import FX, HEARTH, X0, Y1

VIEWS = dict(away=((.12, -.98, 1.02), (-1.35, 4., .98), 46), wide=((1.55, -2.05, 1.62), (-2.0, 3.0, .85), 60), fire=((-1.9, 1.2, 1.15), (-2.5, 3.7, .95), 56), sofa=((-1.2, .2, 1.45), (-4.6, 2.2, .7), 58),
             right=((-3.2, .4, 1.5), (1.4, 2.6, 1.0), 62), back=((-2.4, 2.8, 1.5), (-.6, -2.4, .9), 66), deck=((.05, -.62, 1.36), (-.05, .1, .78), 50))
FLAMES = [(-.16, .02), (0, .05), (.16, .01)]              # left, middle, right: where the fire burns, from the middle of the firebox
FIRE = (1., .43, .125); LAMP = (1., .64, .345); SKY = (.13, .235, .42)


def light(name, kind, at, energy, color, size):
    L = bpy.data.lights.new(name, kind); L.energy = energy; L.color = color; L.shadow_soft_size = size
    o = bpy.data.objects.new(name, L); o.location = at; bpy.context.scene.collection.objects.link(o); return o


# How the room is lit, balanced on the finished picture: the fire carries it, the lamps make islands, the dusk only cools the shadows.
BLAZE = 600.                                              # watts of the fire
BULBS, WICKS, SHADES, DUSK = 2.4, 1.45, 1.45, 1.1         # bulbs against what the lamps say of themselves; watts of a candle; the lampshades' own glow; the sky


def lights(fire=1., lamps=1., sky=1., only=None):
    """The fire's three flames, the bulbs, the candles, and the dusk outside. only: one flame."""
    sc = bpy.context.scene; made = []
    for i, (x, y) in enumerate(FLAMES):
        if only is not None and i != only: continue
        for z, e, s in ((.12, .38, .09), (.26, .36, .08), (.42, .20, .07), (.58, .06, .05)):
            made.append(light(f'fire{i}', 'POINT', (FX + x, 3.955 + y, HEARTH + z), BLAZE * fire * e / (3 if only is None else 1), FIRE, s))
    for at, w, _, *r in json.loads(sc['lamps']): made.append(light('bulb', 'POINT', at, w * lamps * BULBS, LAMP, r[0] if r else .032))
    for x, y, z, h in json.loads(sc['candles']): made.append(light('candle', 'POINT', (x, y, z + h * .6), WICKS * lamps, (1., .52, .20), .008))
    w = bpy.data.worlds.get('dusk') or bpy.data.worlds.new('dusk'); sc.world = w; w.use_nodes = True; nt = w.node_tree; nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputWorld'); bg = nt.nodes.new('ShaderNodeBackground'); nt.links.new(bg.outputs[0], out.inputs[0]); bg.inputs[0].default_value = (*SKY, 1); bg.inputs[1].default_value = DUSK * sky
    return made


def glow(on=1.):
    """Lampshades shine by themselves: albedo times the attribute 'glow'."""
    for o in bpy.data.objects:
        if o.type != 'MESH' or not o.get('shade'): continue
        m = o.data.materials[0].copy(); o.data.materials[0] = m; nt = m.node_tree; b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        a = nt.nodes.new('ShaderNodeAttribute'); a.attribute_name = 'glow'; x = nt.nodes.new('ShaderNodeMix'); x.data_type = 'RGBA'; x.blend_type = 'MULTIPLY'; x.inputs[0].default_value = 1
        s = b.inputs['Base Color']; x.inputs[6].default_value = s.default_value
        if s.is_linked: nt.links.new(s.links[0].from_socket, x.inputs[6])
        nt.links.new(a.outputs['Color'], x.inputs[7]); nt.links.new(x.outputs[2], b.inputs['Emission Color']); b.inputs['Emission Strength'].default_value = on


if __name__ == '__main__':
    bpy.ops.wm.open_mainfile(filepath=sys.argv[1]); lights(); glow(SHADES)
    names = sys.argv[3].split(',') if len(sys.argv) > 3 else list(VIEWS); spp = int(sys.argv[4]) if len(sys.argv) > 4 else 40; W = int(sys.argv[5]) if len(sys.argv) > 5 else 960
    for n in names:
        t = time.time(); at, look, fov = VIEWS[n]; preview(f'{sys.argv[2]}_{n}.jpg', at, look, fov, size=(W, W * 9 // 16), spp=spp, exposure=.9, threads=2); print(n, round(time.time() - t, 1), 's', flush=True)
