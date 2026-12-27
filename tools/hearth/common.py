"""Shared helpers for building the fireside room in Blender (bpy, headless).

World: metres, Z up. The turntable stands at x = 0, y = 0 on a table TABLE_Z high; its front faces -y (toward the viewer) and the
fireplace wall is at +y. In the page (three.js, centimetres, y up) that is x = 100 X, y = 100 (Z - TABLE_Z), z = -100 Y.

Sources, fetched once into CACHE and never committed:
  Poly Haven textures and models (CC0), through the CC0 mirror at github.com/zuujis-cc0
  Amazon Berkeley Objects (CC BY 4.0, Amazon.com), from its public bucket
"""
import json, math, os, urllib.request
import bpy
from mathutils import Vector, Matrix

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.environ.get('HEARTH_CACHE', os.path.join(HERE, '.cache'))
TABLE_Z = .74
MIRROR = 'https://raw.githubusercontent.com/zuujis-cc0'
ABO = 'https://amazon-berkeley-objects.s3.amazonaws.com/3dmodels/original'


def fetch(url, path):
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f'{path}.{os.getpid()}.part'
        urllib.request.urlretrieve(url, tmp)
        os.replace(tmp, path)
    return path


_plan = None
def _repo(name):
    global _plan
    if _plan is None:
        _plan = json.load(open(fetch(f'{MIRROR}/cc0-mirror/HEAD/plan/polyhaven.json', f'{CACHE}/ph/plan.json')))['assets']
    return _plan[name]['repo']


def tex(name, kind, res='2k'):
    """A Poly Haven texture map: kind is diff, nor_gl, rough, disp, ao or arm. Some sets name their maps differently: see MANIFEST.tsv."""
    if kind == 'diff' and f'{name}_{kind}' in _odd: kind = _odd[f'{name}_{kind}']
    f = f'{name}_{kind}_{res}.jpg'
    return fetch(f'{MIRROR}/{_repo(name)}/HEAD/{name}/{res}/{f}', f'{CACHE}/ph/tex/{f}')
_odd = {}


def manifest(name):
    """Paths of every file of a Poly Haven asset in its mirror."""
    repo = _repo(name)
    rows = open(fetch(f'{MIRROR}/{repo}/HEAD/MANIFEST.tsv', f'{CACHE}/ph/manifest/{repo}.tsv')).read().split('\n')[1:]
    return repo, [r.split('\t')[0] for r in rows if r.startswith(name + '/')]


def ph_model(name, res='1k'):
    """Imports a Poly Haven glTF model; returns its mesh objects (transforms applied, unparented)."""
    repo, files = manifest(name)
    root = f'{CACHE}/ph/models/{name}/{res}'
    gltf = None
    for f in files:
        if f'/{res}/' not in f: continue
        p = fetch(f'{MIRROR}/{repo}/HEAD/{f}', f'{root}/{f.split(f"/{res}/", 1)[1]}')
        if p.endswith('.gltf'): gltf = p
    return _import(gltf, name)


def abo_model(code):
    """Imports an Amazon Berkeley Objects model (CC BY 4.0) by its id."""
    return _import(fetch(f'{ABO}/{code[-1]}/{code}.glb', f'{CACHE}/abo/{code}.glb'), code)


def _import(path, name):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in new if o.type == 'MESH']
    bpy.context.view_layer.update()
    for o in meshes:
        m = o.matrix_world.copy()
        if o.data.users > 1: o.data = o.data.copy()
        o.parent = None; o.data.transform(m); o.matrix_world = Matrix.Identity(4)
        if m.determinant() < 0: o.data.flip_normals()
        o.name = f'{name}.{o.name}'
    for o in new:
        if o.type != 'MESH': bpy.data.objects.remove(o)
    return meshes


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.unit_settings.system = 'METRIC'


def bounds(objs):
    bpy.context.view_layer.update()
    P = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    return Vector(map(min, zip(*P))), Vector(map(max, zip(*P)))


def join(objs, name):
    """Joins meshes into one object (materials kept)."""
    objs = list(objs)
    with bpy.context.temp_override(active_object=objs[0], selected_editable_objects=objs, selected_objects=objs, object=objs[0]):
        bpy.ops.object.join()
    objs[0].name = name
    return objs[0]


def place(objs, at=(0, 0, 0), yaw=0, scale=1, ground=True):
    """Centres objs over their footprint, stands them on z = 0 and moves them to `at`, turned by yaw degrees. Baked into the mesh."""
    objs = objs if isinstance(objs, (list, tuple)) else [objs]
    lo, hi = bounds(objs)
    c = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z if ground else (lo.z + hi.z) / 2))
    M = Matrix.Translation(Vector(at)) @ Matrix.Rotation(math.radians(yaw), 4, 'Z') @ Matrix.Scale(scale, 4) @ Matrix.Translation(-c)
    for o in objs:
        o.data.transform(M @ o.matrix_world); o.matrix_world = Matrix.Identity(4)
    return objs


def image(path, srgb=True):
    im = bpy.data.images.load(path, check_existing=True)
    im.colorspace_settings.name = 'sRGB' if srgb else 'Non-Color'
    return im


def pbr(name, color=(.8, .8, .8), normal=None, rough=.5, metal=0., tint=None, bump=1., alpha=False, emit=None, emit_strength=0.,
        sheen=0., coat=0., transmission=0., two_sided=False):
    """The only kind of material the exporter knows. color / rough: a path to a picture or a value; colours are linear RGB, tint multiplies
    the picture; normal: an OpenGL normal map, bump its strength; alpha: the colour picture's alpha is a cut-out. Everything is kept in
    mat['pbr'] for the exporter, and wired up for Cycles. Textures use the mesh's first UV map."""
    if name in bpy.data.materials: return bpy.data.materials[name]
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; b = nt.nodes.get('Principled BSDF')
    if b is None:
        nt.nodes.clear(); b = nt.nodes.new('ShaderNodeBsdfPrincipled'); out = nt.nodes.new('ShaderNodeOutputMaterial'); nt.links.new(b.outputs[0], out.inputs[0])
    def pic(p, srgb):
        n = nt.nodes.new('ShaderNodeTexImage'); n.image = image(p, srgb); return n
    if isinstance(color, str):
        n = pic(color, True); src = n.outputs['Color']
        if tint:
            x = nt.nodes.new('ShaderNodeMix'); x.data_type = 'RGBA'; x.blend_type = 'MULTIPLY'; x.inputs[0].default_value = 1
            nt.links.new(src, x.inputs[6]); x.inputs[7].default_value = (*tint, 1); src = x.outputs[2]
        nt.links.new(src, b.inputs['Base Color'])
        if alpha: nt.links.new(n.outputs['Alpha'], b.inputs['Alpha'])
    else:
        c = [a * t for a, t in zip(color, tint or (1, 1, 1))]; b.inputs['Base Color'].default_value = (*c, 1)
    if isinstance(rough, str): nt.links.new(pic(rough, False).outputs['Color'], b.inputs['Roughness'])
    else: b.inputs['Roughness'].default_value = rough
    if normal:
        n = nt.nodes.new('ShaderNodeNormalMap'); n.inputs['Strength'].default_value = bump
        nt.links.new(pic(normal, False).outputs['Color'], n.inputs['Color']); nt.links.new(n.outputs[0], b.inputs['Normal'])
    b.inputs['Metallic'].default_value = metal
    if sheen: b.inputs['Sheen Weight'].default_value = sheen
    if coat: b.inputs['Coat Weight'].default_value = coat; b.inputs['Coat Roughness'].default_value = .12
    if transmission: b.inputs['Transmission Weight'].default_value = transmission
    if emit: b.inputs['Emission Color'].default_value = (*emit, 1); b.inputs['Emission Strength'].default_value = emit_strength
    m.use_backface_culling = not two_sided
    m['pbr'] = json.dumps(dict(color=color, normal=normal, rough=rough, metal=metal, tint=tint, bump=bump, alpha=alpha, emit=emit, emit_strength=emit_strength,
                               sheen=sheen, coat=coat, transmission=transmission, two_sided=two_sided))
    return m


def ph_pbr(name, res='2k', **kw):
    """pbr() from a Poly Haven texture set."""
    kw.setdefault('color', tex(name, 'diff', res)); kw.setdefault('normal', tex(name, 'nor_gl', res)); kw.setdefault('rough', tex(name, 'rough', res))
    return pbr(kw.pop('as_', name), **kw)


def box_uv(o, size=1., offset=(0, 0), turn=None):
    """Lays the first UV map out by the face's main direction: `size` metres of the surface to one tile. turn: axes whose faces are turned by 90°."""
    me = o.data; uv = me.uv_layers[0] if me.uv_layers else me.uv_layers.new(name='UVMap')
    for p in me.polygons:
        n = p.normal; a = max(range(3), key=lambda i: abs(n[i]))
        for li in p.loop_indices:
            c = me.vertices[me.loops[li].vertex_index].co
            u, v = ((c.y, c.z), (c.x, c.z), (c.x, c.y))[a]
            if turn and 'xyz'[a] in turn: u, v = v, u
            uv.data[li].uv = (u / size + offset[0], v / size + offset[1])
    return o


def tris(objs):
    n = 0
    for o in objs: o.data.calc_loop_triangles(); n += len(o.data.loop_triangles)
    return n


def preview(path, at, look, fov=40, size=(960, 540), spp=48, exposure=0., threads=2):
    """A quick denoised Cycles picture from `at` toward `look`."""
    sc = bpy.context.scene
    cam = bpy.data.objects.get('PreviewCam') or bpy.data.objects.new('PreviewCam', bpy.data.cameras.new('PreviewCam'))
    if cam.name not in sc.collection.objects: sc.collection.objects.link(cam)
    cam.location = at; cam.rotation_euler = (Vector(look) - Vector(at)).to_track_quat('-Z', 'Y').to_euler()
    cam.data.sensor_fit = 'VERTICAL'; cam.data.angle = math.radians(fov); cam.data.clip_start = .02
    sc.camera = cam; sc.render.engine = 'CYCLES'; sc.cycles.device = 'CPU'; sc.cycles.samples = spp
    sc.cycles.use_denoising = True; sc.cycles.denoiser = 'OPENIMAGEDENOISE'
    sc.render.threads_mode = 'FIXED'; sc.render.threads = threads
    sc.render.resolution_x, sc.render.resolution_y = size; sc.render.resolution_percentage = 100
    sc.view_settings.view_transform = 'AgX'; sc.view_settings.exposure = exposure
    sc.render.image_settings.file_format = 'JPEG' if path.endswith('jpg') else 'PNG'; sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    return path
