// The fireside room itself: a real place of 7 by 6.6 metres, modelled at full size and lit once by path tracing (tools/hearth).
// What the page draws is that light, kept in lightmaps (large surfaces) and in the corners of the small things, on the
// scanned materials; what moves is laid on live: the fire, and with it every shadow it throws, for its light was traced from
// three places in the grate and those take turns; relief and gloss, which follow the eye; candles, snow, dust.
//
// Metres, y up, z toward the viewer, the floor at 0 and the turntable's spindle over x = z = 0. The deck's own world is in
// centimetres with the table top at 0: `root` stands between the two.

import * as THREE from 'three';
import { FullScreenQuad } from 'three/addons/postprocessing/Pass.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { Fire, Candles, EMBER } from './fire.js';
import { Air } from './air.js';

export const TABLE = .74;                                     // the console the deck stands on
const HERE = new URL('../../assets/hearth/', import.meta.url).href, VERSION = '0';      // written by tools/hearth/pack.py: a new room, a new address
const GRATE = new THREE.Vector3(-2.4, .36, -3.955);           // middle of the firebox floor
const PROBE = new THREE.Vector3(-1.7, 1.25, -1.1);            // where the room's reflections are taken
const LO = new THREE.Vector3(-5, 0, -4.2), HI = new THREE.Vector3(2, 2.9, 2.4);
const HOLD = { firebox: .10, stone: .175, 'fire-logs': .04, 'fire-embers': .035, 'wrought-iron': .2, iron: .012 };   // how much of the fire's own light the things in it show, see FRAG
const FLAME = .32;                                            // height of the fire's middle over the grate

// ---------- the material ----------
const VERT = `
  uniform vec3 uLo; uniform float uSpan, uUv; varying vec3 vP, vN; varying vec2 vUv;
  #ifdef SMALL
    attribute vec3 la, lb; varying vec3 vS, vF, vSway;
    vec3 light(vec4 b) { b /= 255.; return b.rgb * b.rgb * b.a * b.a * 16.; }
  #else
    attribute vec2 lm; varying vec2 vLm;
  #endif
  vec2 bytes(float v) { float h = floor(v / 256.); return vec2(v - h * 256., h); }
  void main() {
    vP = position * uSpan + uLo; vUv = uv * uUv;
    vec2 e = normal.xy * 2. - 1.; vN = vec3(e, 1. - abs(e.x) - abs(e.y)); if (vN.z < 0.) vN.xy = (1. - abs(vN.yx)) * vec2(vN.x >= 0. ? 1. : -1., vN.y >= 0. ? 1. : -1.);
    vN = normalize(vN);
    #ifdef SMALL
      vS = light(vec4(bytes(la.x), bytes(la.y))); vF = light(vec4(bytes(la.z), bytes(lb.x))); vec2 w = bytes(lb.y); vSway = vec3(w, bytes(lb.z).x) / 255.;
    #else
      vLm = lm;
    #endif
    gl_Position = projectionMatrix * modelViewMatrix * vec4(vP, 1.);
  }`;

const COMMON = `
  const vec3 LUM = vec3(.2126, .7152, .0722), GRATE = vec3(${GRATE.x}, ${(GRATE.y + FLAME).toFixed(3)}, ${GRATE.z}), ROOM0 = vec3(-5., 0., -4.2), ROOM1 = vec3(2., 2.9, 2.4), PROBE = vec3(${PROBE.toArray()});`;

const FRAG = `
  precision highp sampler3D; ${COMMON}
  uniform vec3 uEye, uColor, uSway, uEmit; uniform float uFire, uLamps, uHold, uRough, uMetal, uBump, uGlow, uCoat, uShine, uSpec, uTaking; uniform vec2 uBakes;
  uniform sampler2D map, relief, metalMap, emitMap, lightS, baseS, lightF, baseF, swayMap; uniform samplerCube shineS, shineF; uniform sampler3D fromS, fromF;
  varying vec3 vP, vN; varying vec2 vUv;
  #ifdef SMALL
    varying vec3 vS, vF, vSway;
  #else
    varying vec2 vLm;
  #endif
  #ifdef EMBER
    uniform sampler2D glowMap; uniform float uEmberTime;${EMBER}
  #endif

  // how a surface turned from g to n is lit, against g: from the light's direction in the air around it
  float turned(vec3 d, vec3 n, vec3 g) { return clamp((1.06 + dot(d, n)) / max(.35, 1.06 + dot(d, g)), .12, 2.6); }
  vec3 inside(vec3 r) {                                         // the reflections of a room, not of a sky: where the ray meets the walls
    vec3 t = (mix(ROOM0, ROOM1, step(0., r)) - vP) / (r + (1. - step(1e-4, abs(r))) * 1e-4); return vP + r * max(.05, min(t.x, min(t.y, t.z))) - PROBE;
  }
  float ggx(float a, float nh) { float a2 = a * a, d = nh * nh * (a2 - 1.) + 1.; return a2 / (3.14159265 * d * d); }
  float smithV(float a, float nl, float nv) { float a2 = a * a; return .5 / (nl * sqrt(a2 + (1. - a2) * nv * nv) + nv * sqrt(a2 + (1. - a2) * nl * nl) + 1e-5); }
  vec2 dfg(float r, float nv) { vec4 k = r * vec4(-1., -.0275, -.572, .022) + vec4(1., .0425, 1.04, -.04); float a = min(k.x * k.x, exp2(-9.28 * nv)) * k.x + k.y; return vec2(-1.04, 1.04) * a + k.zw; }

  void main() {
    vec4 base = vec4(uColor, 1.);
    #ifdef MAP
      base *= texture2D(map, vUv);
    #endif
    #ifdef CUTOUT
      // the edge of a leaf stays as wide at any distance
      base.a = clamp((base.a - .42) / max(fwidth(base.a), 1e-4) + .5, 0., 1.); if (base.a < .5) discard;
    #endif
    #ifdef SOOT
      // years of smoke: the opening's cheeks are black with it, and a smear of it climbs the stones over the lintel
      vec2 mouth = vec2(abs(vP.x - GRATE.x), vP.y); float rag = texture2D(map, vP.xy * vec2(.9, .45)).g * .5 - .1;
      float smoke = smoothstep(.56, .51, mouth.x) * smoothstep(.355, .375, mouth.y) * smoothstep(1.075, 1.05, mouth.y) * smoothstep(.05, .62, mouth.y + rag) * .97;
      smoke = max(smoke, smoothstep(.60, .10, mouth.x + rag) * smoothstep(1.03, 1.07, mouth.y) * smoothstep(1.62, 1.08, mouth.y + rag) * .62); base.rgb *= mix(vec3(1.), vec3(.10, .088, .080), smoke);
    #endif
    vec3 g = normalize(vN), n = g, V = normalize(uEye - vP); float rough = uRough, metal = uMetal;
    #ifdef TWO
      if (dot(g, V) < 0. && !gl_FrontFacing) { g = -g; n = g; }
    #endif
    #ifdef RELIEF
      vec3 rel = texture2D(relief, vUv).xyz; rough = rel.z; vec3 dx = dFdx(vP), dy = dFdy(vP); vec2 ux = dFdx(vUv), uy = dFdy(vUv); float det = ux.x * uy.y - uy.x * ux.y;
      if (abs(det) > 1e-14) {
        vec3 p = cross(dy, g), q = cross(g, dx); vec3 T = p * ux.x + q * uy.x, B = p * ux.y + q * uy.y; float k = inversesqrt(max(max(dot(T, T), dot(B, B)), 1e-20));
        vec2 s = (rel.xy * 2. - 1.) * uBump; float side = det < 0. ? -1. : 1.;
        n = normalize((T * s.x * k - B * s.y * k) * side * FLIPPED + g * sqrt(max(.05, 1. - dot(s, s))));
      }
    #endif
    #ifdef METALMAP
      metal = texture2D(metalMap, vUv).r;
    #endif
    // ---- light that was there
    #ifdef SMALL
      vec3 S = vS, F = vF, sway = vSway;
    #else
      vec3 rs = texture2D(lightS, vLm).rgb, rf = texture2D(lightF, vLm).rgb;
      vec3 S = texture2D(baseS, vLm).rgb * rs * rs * 4., F = texture2D(baseF, vLm).rgb * rf * rf * 4., sway = texture2D(swayMap, vLm).rgb;
    #endif
    float flick = dot(sway, uSway) / max(.2, dot(sway, vec3(1.))) * uFire;
    S *= uLamps; F *= flick / 3.; float full0 = dot(F, LUM);
    float hold = pow(1. + full0 / uHold + dot(S, LUM) * .7, -.72); F *= hold; S *= hold;                         // a hand's breadth from the flames it is a thousand times brighter than across the room: held back there, as an eye or a second exposure would
    vec3 at = (vP - ROOM0) / (ROOM1 - ROOM0); at.z = 1. - at.z; vec3 to = GRATE - vP; float dist = length(to);
    #ifdef RELIEF
      vec3 ds = (texture(fromS, at.xzy).rgb * 255. - 128.) * (3. / 127.), df = (texture(fromF, at.xzy).rgb * 255. - 128.) * (3. / 127.);
      df = mix(df, to / dist * 1.35, smoothstep(1.7, .55, dist) * smoothstep(-.12, .12, dot(g, to) / dist));                   // close by, the fire itself is where it comes from: every joint and stone stands out in its light
      S *= turned(ds, n, g); F *= turned(df, n, g);
    #endif
    vec3 albedo = base.rgb * (1. - metal), L = albedo * (S + F);
    // ---- gloss
    vec3 f0 = mix(vec3(.04), base.rgb, metal); float nv = clamp(dot(n, V), .02, 1.);
    #ifdef RELIEF
      vec3 nx = dFdx(n), ny = dFdy(n); float spread = min(.18, .25 * (dot(nx, nx) + dot(ny, ny)));                          // what the relief does between two pixels makes a surface duller, not glittering
    #else
      vec3 nx = dFdx(g), ny = dFdy(g); float spread = min(.18, .25 * (dot(nx, nx) + dot(ny, ny)));
    #endif
    float a = max(.045, rough * rough); a = sqrt(min(1., a * a + spread)); float r1 = sqrt(a);
    if (uTaking < .5) {
      vec3 R = reflect(-V, n); R = normalize(mix(R, n, a * a * .5)); vec2 e = dfg(r1, nv); float lod = r1 * 5.;
      vec3 way = inside(R), envS = textureLod(shineS, way, lod).rgb * uLamps, envF = textureLod(shineF, way, lod).rgb * uFire;
      // a spot that gets little light sees little of the room either
      float got = dot(S + F, LUM), all = dot(textureLod(shineS, n, 5.).rgb * uLamps + textureLod(shineF, n, 5.).rgb * uFire, LUM), open = clamp(pow(got / max(all, 1e-4), .7), .06, 1.);
      vec3 spec = (envS + envF) * (f0 * e.x + e.y) * open * uShine;
      // the fire as what it is, a soft upright light, seen as far as its glow reaches this spot
      vec3 near = to + clamp(dot(R, to) * R.y - to.y, -.2, .2) * vec3(0., 1., 0.), c = dot(near, R) * R - near; near += c * clamp(.13 / max(length(c), 1e-4), 0., 1.);
      vec3 l = normalize(near), h = normalize(l + V); float nl = max(0., dot(n, l)), a2 = clamp(a + .13 / (2. * dist), 0., 1.), gl = max(0., dot(g, normalize(to)));
      float full = uSpec * gl / (dist * dist), seen = smoothstep(.12, .75, full0 / max(full * flick, 1e-4));
      vec3 fr = f0 + (1. - f0) * pow(1. - max(0., dot(V, h)), 5.); float norm = a / a2; norm *= norm;
      vec3 beam = vec3(1., .43, .125) / dot(vec3(1., .43, .125), LUM) * uSpec * flick / (dist * dist);
      spec += beam * 3.14159265 * fr * ggx(a, max(0., dot(n, h))) * smithV(a, nl, nv) * nl * norm * seen * uShine;
      #ifdef COAT
        float cf = uCoat * (.04 + .96 * pow(1. - max(0., dot(g, V)), 5.)); vec3 cr = reflect(-V, g); L = L * (1. - cf) + textureLod(shineS, inside(cr), .7).rgb * uLamps * cf * open + textureLod(shineF, inside(cr), .7).rgb * uFire * cf * open;
      #endif
      L += spec * smoothstep(.36, .9, dist);                          // in the fire itself the room's reflections, taken from its middle, mean nothing
    } else L = (albedo + f0 * .6) * (uBakes.x * S + uBakes.y * F);                 // for its own reflections: matt, and only the light asked for
    #ifdef EMBER
      L += ember(vP - vec3(GRATE.x, ${GRATE.y.toFixed(3)}, GRATE.z), texture2D(glowMap, vUv).r, uEmberTime) * uGlow * uFire * (uTaking > .5 ? uBakes.y : 1.);
    #endif
    #ifdef SHINING
      L += texture2D(emitMap, vUv).rgb * uGlow;
    #endif
    gl_FragColor = vec4(min(L + uEmit, vec3(24.)), 1.);
  }`;

// ---------- small tools ----------
const quad = (frag, uniforms, defines = {}) => new FullScreenQuad(new THREE.ShaderMaterial({ uniforms, defines, fragmentShader: frag, depthTest: false, depthWrite: false, toneMapped: false,
  vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }' }));
const inflate = async (bytes) => new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer());

// The room's reflections, sharper to duller from one mip to the next (GGX, 48 directions each, read from a mip as coarse as they are far apart).
function gloss(renderer, source, size) {
  const out = new THREE.WebGLCubeRenderTarget(size, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter, depthBuffer: false });
  const pass = quad(`varying vec2 vUv; uniform samplerCube src; uniform float rough, face, size;
    float radical(uint b) { b = (b << 16u) | (b >> 16u); b = ((b & 0x55555555u) << 1u) | ((b & 0xAAAAAAAAu) >> 1u); b = ((b & 0x33333333u) << 2u) | ((b & 0xCCCCCCCCu) >> 2u); b = ((b & 0x0F0F0F0Fu) << 4u) | ((b & 0xF0F0F0F0u) >> 4u); b = ((b & 0x00FF00FFu) << 8u) | ((b & 0xFF00FF00u) >> 8u); return float(b) * 2.3283064365386963e-10; }
    void main() {
      vec2 p = vUv * 2. - 1.; vec3 n = face < .5 ? vec3(1., -p.y, -p.x) : face < 1.5 ? vec3(-1., -p.y, p.x) : face < 2.5 ? vec3(p.x, 1., p.y) : face < 3.5 ? vec3(p.x, -1., -p.y) : face < 4.5 ? vec3(p.x, -p.y, 1.) : vec3(-p.x, -p.y, -1.);
      n = normalize(n); if (rough < .01) { gl_FragColor = textureLod(src, n, 0.); return; }
      vec3 t = normalize(cross(abs(n.y) < .99 ? vec3(0., 1., 0.) : vec3(1., 0., 0.), n)), b = cross(n, t), sum = vec3(0.); float a = rough * rough, w = 0.;
      for (uint i = 0u; i < 48u; i++) {
        vec2 x = vec2((float(i) + .5) / 48., radical(i)); float ph = 6.2831853 * x.x, ct = sqrt((1. - x.y) / (1. + (a * a - 1.) * x.y)), st = sqrt(1. - ct * ct); vec3 h = t * cos(ph) * st + b * sin(ph) * st + n * ct, l = 2. * ct * h - n; float nl = dot(n, l);
        if (nl > 0.) { float d = (ct * ct) * (a * a - 1.) + 1., pdf = a * a / (3.14159265 * d * d) * .25, lod = .5 * log2(6. * size * size / (48. * pdf * 12.566)) + .7; sum += min(textureLod(src, l, max(0., lod)).rgb, vec3(30.)) * nl; w += nl; }
      }
      gl_FragColor = vec4(sum / max(w, 1e-4), 1.);
    }`, { src: { value: source.texture }, rough: { value: 0 }, face: { value: 0 }, size: { value: size } });
  const u = pass.material.uniforms, was = renderer.getRenderTarget(), levels = Math.log2(size) + 1;
  for (let mip = 0; mip < Math.min(levels, 7); mip++) {
    const s = size >> mip; if (mip === 1) out.texture.generateMipmaps = false;                                  // level 0 made room for the others
    out.viewport.set(0, 0, s, s); out.scissor.set(0, 0, s, s); u.rough.value = Math.min(1, mip / 5);
    for (let f = 0; f < 6; f++) { u.face.value = f; renderer.setRenderTarget(out, f, mip); pass.render(renderer); }
    if (mip === 0) { renderer.setRenderTarget(null); }
  }
  out.viewport.set(0, 0, size, size); renderer.setRenderTarget(was); pass.material.dispose(); pass.dispose(); return out;
}

export const LEVELS = {
  high: { size: 1, probe: 256, samples: 4, bloom: 6, lens: 40, scale: 1, aniso: 12 },
  balanced: { size: 1, cap: 1024, probe: 128, samples: 4, bloom: 5, lens: 26, scale: .85, aniso: 6 },
  low: { size: .5, probe: 128, samples: 2, bloom: 4, lens: 14, scale: .7, aniso: 2 },
};

// ---------- the room ----------
export class HearthRoom {
  // frugal: a phone, whose graphics share its memory: pictures at half their size
  constructor(renderer, { quality = 'high', calm = () => false, frugal = false } = {}) {
    this.renderer = renderer; this.quality = LEVELS[quality] ? quality : 'high'; this.q = { ...LEVELS[this.quality], ...frugal && { size: .5 } }; this.calm = calm;
    this.scene = new THREE.Scene(); this.root = new THREE.Group(); this.root.scale.setScalar(100); this.root.position.y = -TABLE * 100; this.scene.add(this.root);
    this.ready = false; this.level = .8; this.time = 0; this.all = [];
    const v = (x) => ({ value: x });
    this.u = { uLo: v(new THREE.Vector3()), uSpan: v(1), uEye: v(new THREE.Vector3()), uSway: v(new THREE.Vector3(1, 1, 1)), uFire: v(1), uLamps: v(1), uTaking: v(0), uBakes: v(new THREE.Vector2(1, 1)), uSpec: v(1.35), shineS: v(null), shineF: v(null), fromS: v(null), fromF: v(null) };
  }

  dispose() {
    this.gone = true;
    for (const x of this.all) x.dispose();
    this.fire?.dispose(); this.candles?.dispose(); this.air?.dispose(); this.post?.dispose();
  }
  own(x) { this.all.push(x); return x; }

  // onPart: how much of the way is done, 0..1
  async load(onPart) {
    let done = 0, total = 1; const step = () => onPart?.(Math.min(1, ++done / total));
    const get = async (name) => { const r = await fetch(`${HERE}${name}?v=${VERSION}`); if (!r.ok) throw new Error(`${name}: ${r.status}`); return r; };
    const raw = (await inflate(await (await get('room.bin')).arrayBuffer())).buffer, size = new DataView(raw).getUint32(4, true), head = this.head = JSON.parse(new TextDecoder().decode(new Uint8Array(raw, 8, size))), part = ([at, n]) => new Uint8Array(raw, 8 + size + at, n);
    await MeshoptDecoder.ready;
    const names = new Set(head.materials.flatMap((m) => [m.map, m.relief, m.metalMap, m.glowMap, m.emitMap]).filter(Boolean)), maps = {};
    for (const k of ['light-a', 'light-b', 'fire-a', 'fire-b', 'sway-a', 'sway-b', 'outside']) names.add(k);
    total = names.size + 2; step();
    const picture = async (name) => {
      const light = /^(light|fire|sway)-/.test(name), blob = await (await get(`${name}.webp`)).blob(), how = { premultiplyAlpha: 'none', colorSpaceConversion: 'none' }; let bm = await createImageBitmap(blob, how);
      const long = Math.max(bm.width, bm.height), k = light || long <= 256 ? 1 : this.q.size < 1 ? .5 : long > this.q.cap && !/^(fire|stone|floor)/.test(name) ? this.q.cap / long : 1;
      if (k < 1) { const less = await createImageBitmap(bm, { ...how, resizeWidth: Math.round(bm.width * k), resizeHeight: Math.round(bm.height * k), resizeQuality: 'high' }); bm.close(); bm = less; }
      const t = this.own(new THREE.Texture(bm)); t.flipY = false; t.premultiplyAlpha = false; t.needsUpdate = true;
      if (!light) { t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = Math.min(this.q.aniso, this.renderer.capabilities.getMaxAnisotropy()); if (!/-[nmg]$/.test(name)) t.colorSpace = THREE.SRGBColorSpace; } else { t.generateMipmaps = false; t.minFilter = THREE.LinearFilter; }
      maps[name] = t; step();
    };
    await Promise.all([...names].map(picture));
    if (this.gone) return;
    const base = {};
    for (const [name, m] of Object.entries(head.maps)) { const t = this.own(new THREE.DataTexture(new Uint16Array((await inflate(part(m.base))).buffer), m.w, m.h, THREE.RGBAFormat, THREE.HalfFloatType)); t.minFilter = t.magFilter = THREE.LinearFilter; t.needsUpdate = true; base[name] = t; }
    for (const [i, key] of [[0, 'fromS'], [1, 'fromF']]) { const [x, y, z] = head.grid, t = this.own(new THREE.Data3DTexture(await inflate(part(head.gridData[i])), x, y, z)); t.minFilter = t.magFilter = THREE.LinearFilter; t.unpackAlignment = 1; t.needsUpdate = true; this.u[key].value = t; }
    this.u.uLo.value.fromArray(head.lo); this.u.uSpan.value = head.span; this.maps = maps; this.baseMaps = base;
    this.fire = new Fire(this.renderer, { quality: this.quality });
    // the meshes, one to a material and atlas
    this.solid = new THREE.Group(); this.root.add(this.solid); this.dark = this.own(new THREE.DataTexture(new Uint8Array(4), 1, 1)); this.dark.needsUpdate = true;
    for (const m of head.meshes) {
      const verts = new Uint8Array(m.count * m.stride), idx = new Uint8Array(m.indices * 4); MeshoptDecoder.decodeVertexBuffer(verts, m.count, m.stride, part(m.v)); MeshoptDecoder.decodeIndexBuffer(idx, m.indices, 4, part(m.i));
      const g = this.own(new THREE.BufferGeometry()), ib = new THREE.InterleavedBuffer(new Uint16Array(verts.buffer), m.stride / 2), at = (n, o, norm) => new THREE.InterleavedBufferAttribute(ib, n, o, norm);
      g.setAttribute('position', at(3, 0, true)); g.setAttribute('normal', at(2, 4, true)); g.setAttribute('uv', at(2, 6, true));
      if (m.kind === 'V') { g.setAttribute('la', at(3, 8, false)); g.setAttribute('lb', at(3, 11, false)); } else g.setAttribute('lm', at(2, 8, true));
      const I = new Uint32Array(idx.buffer); g.setIndex(new THREE.BufferAttribute(m.count < 65536 ? new Uint16Array(I) : I, 1));
      g.boundingBox = new THREE.Box3(new THREE.Vector3(...m.box[0]), new THREE.Vector3(...m.box[1])); g.boundingSphere = g.boundingBox.getBoundingSphere(new THREE.Sphere());
      const mesh = new THREE.Mesh(g, this.material(head.materials[m.material], m.kind, m.uv)); mesh.name = head.materials[m.material].name; mesh.matrixAutoUpdate = false; this.solid.add(mesh);
    }
    this.fire.group.position.copy(GRATE); this.root.add(this.fire.group);
    this.candles = new Candles(head.candles.map(([x, y, z]) => new THREE.Vector3(x, z, -y)), { height: head.candles[0]?.[3] || .026 }); this.root.add(this.candles.group);
    this.air = new Air({ maps, quality: this.q, head }); this.root.add(this.air.group);
    this.post = new Post(this.renderer, this.q);
    this.reflect(); step(); this.ready = true;
  }

  material(m, kind, uv) {
    const T = this.maps, v = (x) => ({ value: x }), d = {}, small = kind === 'V', k = kind.toLowerCase();
    if (small) d.SMALL = ''; if (m.map) d.MAP = ''; if (m.relief) { d.RELIEF = ''; d.FLIPPED = '1.'; } if (m.metalMap) d.METALMAP = ''; if (m.alpha) d.CUTOUT = ''; if (m.two || m.alpha) d.TWO = ''; if (m.coat) d.COAT = ''; if (m.glowMap) d.EMBER = ''; if (m.name === 'stone') d.SOOT = '';
    const u = { ...this.u, uUv: v(uv), uColor: v(new THREE.Vector3(...(m.color || [1, 1, 1]))), uRough: v(m.rough ?? .6), uMetal: v(typeof m.metal === 'number' ? m.metal : 0), uBump: v(m.bump ?? 1), uCoat: v(m.coat || 0), uShine: v(m.shade || m.alpha ? .5 : 1), uHold: v(HOLD[m.name] || 1.2), uEmit: v(new THREE.Vector3(...(m.emit || [0, 0, 0])).multiplyScalar(m.emit_strength || 0)), map: v(T[m.map]), relief: v(T[m.relief]), metalMap: v(T[m.metalMap]) };
    if (m.emitMap) { d.SHINING = ''; Object.assign(u, { emitMap: v(T[m.emitMap]), uGlow: v(m.emit_strength || 1) }); }
    if (m.glowMap) Object.assign(u, { glowMap: v(T[m.glowMap]), uGlow: v(2.3), uEmberTime: this.fire.clock.uEmberTime });
    if (!small) Object.assign(u, { lightS: v(T[`light-${k}`]), baseS: v(this.baseMaps[`light-${k}`]), lightF: v(T[`fire-${k}`]), baseF: v(this.baseMaps[`fire-${k}`]), swayMap: v(T[`sway-${k}`]) });
    return this.own(new THREE.ShaderMaterial({ name: m.name, uniforms: u, defines: d, vertexShader: VERT, fragmentShader: FRAG, side: m.two || m.alpha ? THREE.DoubleSide : THREE.FrontSide, toneMapped: false }));
  }

  // What the room looks like from its middle, its lamps and its fire apart: every gloss in it is read from there.
  take(from, size, lamps, fire) {
    const r = this.renderer, rt = new THREE.WebGLCubeRenderTarget(size, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter }), cam = new THREE.CubeCamera(5, 2000, rt);
    cam.position.copy(from).multiplyScalar(100).y -= TABLE * 100; const s = this.root.scale.x, was = [this.u.uFire.value, this.u.uLamps.value]; this.root.scale.x = 100; this.root.updateMatrixWorld(true);
    this.u.uTaking.value = 1; this.u.uBakes.value.set(lamps, fire); this.u.uSway.value.set(1, 1, 1); this.u.uFire.value = this.u.uLamps.value = 1; this.air.taking(lamps, fire); this.fire.group.visible = fire > 0; this.candles.group.visible = lamps > 0;
    cam.update(r, this.scene); this.u.uTaking.value = 0; [this.u.uFire.value, this.u.uLamps.value] = was; this.air.taking(1, 1, false); this.fire.group.visible = this.candles.group.visible = true; this.root.scale.x = s; this.root.updateMatrixWorld(true); return rt;
  }
  reflect() {
    this.fire.warm(3); this.fire.update(1 / 60);
    for (const [key, a, b] of [['shineS', 1, 0], ['shineF', 0, 1]]) { const raw = this.take(PROBE, this.q.probe, a, b); this.u[key].value?.dispose?.(); const g = this.own(gloss(this.renderer, raw, this.q.probe)); this.u[key].value = g.texture; raw.dispose(); }
  }

  // The room as the turntable sees it, for its own reflections: all round, in the deck's directions, as a picture 1024 wide.
  around(side = 1) {
    const r = this.renderer, was = r.getRenderTarget(), out = new THREE.WebGLRenderTarget(1024, 512, { type: THREE.HalfFloatType, depthBuffer: false }), cube = this.take(new THREE.Vector3(0, TABLE + .30, 0), 256, 1, this.level);
    out.texture.mapping = THREE.EquirectangularReflectionMapping;
    const q = quad(`uniform samplerCube t; uniform float side; varying vec2 vUv; void main() { float a = (vUv.x - .5) * 6.2831853, b = (vUv.y - .5) * 3.1415927; vec3 d = vec3(cos(b) * cos(a) * side, sin(b), cos(b) * sin(a)); vec3 c = textureLod(t, d, .6).rgb;
      c *= vec3(.95, 1., 1.22); c = mix(vec3(dot(c, vec3(.2126, .7152, .0722))), c, .72); gl_FragColor = vec4(min(c * 2.3, vec3(24.)), 1.); }`, { t: { value: cube.texture }, side: { value: side } });
    r.setRenderTarget(out); q.render(r); r.setRenderTarget(was); q.material.dispose(); q.dispose(); cube.dispose(); return out;
  }

  // after a lost context: the pictures come back by themselves, what was drawn does not
  restore() { if (this.ready) { this.fire.reset(); this.reflect(); } }
  get flicker() { return this.fire?.light.level ?? 1; }
  hearth = [-240, 6, -395];                                                  // the middle of the fire, in the deck's centimetres
  overview = { at: [155, 88, 205], to: [-200, 11, -300], fov: 58 };          // the whole room, from its corner (the deck's centimetres)

  // side: -1 lays the room out mirrored, for a panel on the right
  set side(s) { this.root.scale.x = 100 * s; this.root.updateMatrixWorld(true); }
  get side() { return Math.sign(this.root.scale.x); }

  update(dt, camera) {
    const calm = this.calm(); this.time += dt;
    this.u.uEye.value.copy(camera.position); this.root.worldToLocal(this.u.uEye.value);
    this.fire.update(calm ? 0 : dt); this.candles.update(calm ? 0 : dt); this.air.update(calm ? 0 : dt, this.u.uEye.value, this);
    const L = this.fire.light; this.u.uFire.value = this.level * L.level; this.u.uSway.value.fromArray(L.weights).multiplyScalar(3);
  }

  setSize(w, h) { this.post?.setSize(w, h); }

  // The finished picture and its depth, for the deck to be drawn into. lens: { at: distance in focus (cm), blur: at infinity, over the picture's height }
  render(camera, lens) {
    const r = this.renderer, was = r.getRenderTarget(), tone = r.toneMapping, shadows = r.shadowMap.autoUpdate; r.shadowMap.autoUpdate = false; r.toneMapping = THREE.NoToneMapping;
    r.setRenderTarget(this.post.scene); r.setClearColor(0x000000, 1); r.clear(); r.render(this.scene, camera); this.post.run(camera, lens);
    r.toneMapping = tone; r.shadowMap.autoUpdate = shadows; r.setClearColor(0x000000, 0); r.setRenderTarget(was);
  }
}

// ---------- the way to the screen ----------
class Post {
  constructor(renderer, q) {
    this.renderer = renderer; this.q = q; const half = { type: THREE.HalfFloatType, depthBuffer: false };
    this.scene = new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, samples: q.samples }); this.scene.depthTexture = new THREE.DepthTexture(4, 4, THREE.UnsignedIntType);
    this.soft = new THREE.WebGLRenderTarget(4, 4, half); this.down = Array.from({ length: q.bloom }, () => new THREE.WebGLRenderTarget(4, 4, half)); this.up = this.down.slice(1).map(() => new THREE.WebGLRenderTarget(4, 4, half));
    const v = (x) => ({ value: x });
    // thirteen taps on the way down, a tent of nine on the way up (after Jimenez): no flicker from the small bright things in a fire
    this.shrink = quad(`uniform sampler2D t; uniform vec2 px; uniform float first; varying vec2 vUv; vec3 s(float x, float y) { vec3 c = textureLod(t, vUv + vec2(x, y) * px, 0.).rgb; return first > .5 ? min(c, vec3(40.)) : c; }
      vec3 q(vec3 a, vec3 b, vec3 c, vec3 d) { if (first < .5) return (a + b + c + d) * .25; vec4 w = 1. / (1. + vec4(dot(a, vec3(.3, .6, .1)), dot(b, vec3(.3, .6, .1)), dot(c, vec3(.3, .6, .1)), dot(d, vec3(.3, .6, .1)))); return (a * w.x + b * w.y + c * w.z + d * w.w) / dot(w, vec4(1.)); }
      void main() { vec3 a = s(-2., -2.), b = s(0., -2.), c = s(2., -2.), d = s(-2., 0.), e = s(0., 0.), f = s(2., 0.), g = s(-2., 2.), h = s(0., 2.), i = s(2., 2.);
        gl_FragColor = vec4(q(s(-1., -1.), s(1., -1.), s(-1., 1.), s(1., 1.)) * .5 + (q(a, b, d, e) + q(b, c, e, f) + q(d, e, g, h) + q(e, f, h, i)) * .125, 1.); }`, { t: v(null), px: v(new THREE.Vector2()), first: v(0) });
    this.grow = quad(`uniform sampler2D t, over; uniform vec2 px; uniform float mixIn; varying vec2 vUv; void main() { vec3 c = vec3(0.); for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) c += textureLod(t, vUv + vec2(x, y) * px, 0.).rgb * float((2 - abs(x)) * (2 - abs(y))); gl_FragColor = vec4(mix(textureLod(over, vUv, 0.).rgb, c / 16., mixIn), 1.); }`, { t: v(null), over: v(null), px: v(new THREE.Vector2()), mixIn: v(.62) });
    // The lens. Each spot spreads as far as it is out of focus; what is gathered is only what reaches here
    this.lens = quad(`uniform sampler2D t, tDepth; uniform vec2 px; uniform vec4 lens; varying vec2 vUv;
      float far(vec2 at) { float d = textureLod(tDepth, at, 0.).r; return lens.x * lens.y / (lens.y - d * (lens.y - lens.x)); }
      float blur(float z) { return min(max(0., abs(1. - lens.z / z) - .04) * lens.w, lens.w * .6); }
      void main() {
        float z = far(vUv), own = blur(z), reach = max(own, lens.w * .10), turn = 6.2831853 * fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715)))), w = 1.; vec3 c = min(textureLod(t, vUv, 0.).rgb, vec3(14.));
        for (int i = 1; i <= TAPS; i++) { float r = sqrt((float(i) - .5) / float(TAPS)) * reach, a = float(i) * 2.3999632 + turn; vec2 at = vUv + vec2(cos(a), sin(a)) * r * px; float zz = far(at), b = blur(zz); if (zz > z) b = min(b, own * 1.6); float k = smoothstep(r - 1.5, r + 1.5, b + .4);
          c += min(textureLod(t, at, 0.).rgb, vec3(14.)) * k; w += k; }
        gl_FragColor = vec4(c / w, own);
      }`, { t: v(null), tDepth: v(null), px: v(new THREE.Vector2()), lens: v(new THREE.Vector4()) }, { TAPS: q.lens });
  }
  setSize(w, h) {
    const s = this.q.scale; w = Math.max(8, Math.round(w * s)); h = Math.max(8, Math.round(h * s)); if (w === this.w && h === this.h) return; this.w = w; this.h = h;
    this.scene.setSize(w, h); this.soft.setSize(w, h); this.down.forEach((t, i) => t.setSize(Math.max(2, w >> (i + 1)), Math.max(2, h >> (i + 1)))); this.up.forEach((t, i) => t.setSize(this.down[i].width, this.down[i].height));
  }
  run(camera, lens) {
    const r = this.renderer, go = (q, target, set) => { const u = q.material.uniforms; for (const k in set) { if (u[k].value?.isVector2) u[k].value.set(...set[k]); else u[k].value = set[k]; } r.setRenderTarget(target); q.render(r); };
    let picture = this.scene;
    if (lens?.blur > .0004) { this.lens.material.uniforms.lens.value.set(camera.near, camera.far, lens.at, lens.blur * this.h); go(this.lens, this.soft, { t: this.scene.texture, tDepth: this.scene.depthTexture, px: [1 / this.w, 1 / this.h] }); picture = this.soft; }
    let from = picture; this.down.forEach((t, i) => { go(this.shrink, t, { t: from.texture, px: [1 / from.width, 1 / from.height], first: i ? 0 : 1 }); from = t; });
    for (let i = this.up.length - 1; i >= 0; i--) { go(this.grow, this.up[i], { t: from.texture, over: this.down[i].texture, px: [1 / from.width, 1 / from.height] }); from = this.up[i]; }
    this.picture = picture.texture; this.bloom = from.texture; this.depth = this.scene.depthTexture;
  }
  dispose() { for (const t of [this.scene, this.soft, ...this.down, ...this.up]) t.dispose(); for (const q of [this.shrink, this.grow, this.lens]) { q.material.dispose(); q.dispose(); } }
}
