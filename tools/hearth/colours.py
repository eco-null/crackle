"""One room, one palette. The scans come from many cameras and shops: a mahogany here is almost black and as red as paint, a floor there has no
blue in it at all, and warm light, which has little blue itself, turns such things into one flat orange. Here each is brought to what the real
thing gives back (measured woods lie between .05 and .25 and are far less colourful than one thinks) and to its neighbours: honey and tobacco
browns, warm whites, one deep green, one rust, a little petrol blue. Applied before the light is traced, so that its bounce has the same colour."""
import json, os, re
import numpy as np

# material: (how much light it gives back on average, how much of its colour stays)
TUNE = {
    'ceramic_vase_01': (.34, 1.1),
    'floor': (.082, .70), 'GothicCommode_01': (.062, .53), 'side_table_tall_01': (.060, .52), 'AJNGLEHDEBCAAAAAFMBAAAAAAAAAIMDIEPPB': (.138, .60), 'B07DT153M1_TRB_MDL_MR': (.290, .60), 'vintage_grandfather_clock_01': (.074, .80), 'trim': (.062, .80), 'beam': (.070, .84), 'boards': (.074, .84),
    'firebox': (.088, 1.), 'library_top': (.092, .86), 'library_walnut': (.088, .84), 'library_shelves': (.056, .80), 'library_books': (.120, .84), 'library_records': (.19, .85), 'stone': (.150, .74), 'slab': (.125, .80), 'plaster': (.36, .84),
    'B0714QGC72_TRB_MDL_MR': (.125, .84), 'B07HSG8DPR_TRB_MDL_MR': (.105, .85), 'wool_tartan': (.072, .70), 'cushion_velvet': (.075, .84), 'curtain_linen': (.27, .85), 'B071W5V75T_TRB_MDL_MR': (.40, .86),
    'fancy_picture_frame_01': (.135, .85), 'potted_plant_02_pot': (.17, .80), 'pachira_aquatica_01_leaves': (.090, .78), 'potted_plant_02_leaves': (.115, .82), 'wooden_lantern_01': (.10, .85), 'firewood': (.24, .85),
}
LUM = np.array([.2126, .7152, .0722], 'f4')


def harmonize(out):
    import bpy
    os.makedirs(f'{out}/tuned', exist_ok=True); done = {}
    for m in bpy.data.materials:
        base = re.sub(r'(\.\d{3})+$', '', m.name).strip('"')
        if base not in TUNE or not m.use_nodes: continue
        b = next((n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None); s = b.inputs['Base Color']
        while s and s.is_linked and s.links[0].from_node.type != 'TEX_IMAGE': n = s.links[0].from_node; s = next((i for i in n.inputs if i.is_linked and i.type == 'RGBA'), None)
        if not s or not s.is_linked: print('no picture for', m.name); continue
        node = s.links[0].from_node; own = json.loads(m['pbr']) if 'pbr' in m else {}; T = np.array(own.get('tint') or (1, 1, 1), 'f4') if isinstance(own.get('color'), str) else np.ones(3, 'f4'); key = (base, node.image.name, tuple(T.tolist()))
        if key not in done:
            im = node.image; w, h = im.size; a = np.empty(w * h * 4, 'f4'); im.pixels.foreach_get(a); a = a.reshape(-1, 4); c = a[:, :3]
            if im.is_float is False and im.colorspace_settings.name == 'sRGB': c = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
            c = c * T; k, sat = TUNE[base]; l = (c @ LUM)[:, None]; c = np.maximum(l + (c - l) * sat, 0); seen = a[:, 3:] ; mean = float((c @ LUM * seen[:, 0]).sum() / max(seen.sum(), 1e-6)); c *= k / max(mean, 1e-5)
            c = np.clip(np.where(c > .8, .8 + .15 * np.tanh((c - .8) / .15), c) / T, 0, 1); c = np.where(c <= .0031308, c * 12.92, 1.055 * np.maximum(c, 1e-9) ** (1 / 2.4) - .055)
            p = f'{out}/tuned/{re.sub("[^A-Za-z0-9]+", "_", base)}_{len(done)}.png'; new = bpy.data.images.new(os.path.basename(p), w, h, alpha=True); new.pixels.foreach_set(np.concatenate([c, seen], 1).astype('f4').ravel()); new.filepath_raw = p; new.file_format = 'PNG'; new.save(); bpy.data.images.remove(new)
            done[key] = bpy.data.images.load(p); print('tuned', base, round(mean, 3), '->', k, flush=True)
        node.image = done[key]
