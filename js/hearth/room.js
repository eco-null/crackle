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
import { Post } from './lens.js';
import { CURVE } from './film.js';

export const TABLE = .74;                                     // the console the deck stands on
const HERE = new URL('../../assets/hearth/', import.meta.url).href, VERSION = '9534042a';      // written by tools/hearth/pack.py: a new room, a new address
const GRATE = new THREE.Vector3(-2.4, .36, -3.955);           // middle of the firebox floor
const PROBE = new THREE.Vector3(-1.7, 1.25, -1.1), DESK = new THREE.Vector3(-.1, .98, .02);            // where the reflections are taken: the room's, and the console's for what stands on it
const LO = new THREE.Vector3(-5, 0, -4.2), HI = new THREE.Vector3(2, 2.9, 2.4);
// how much of the fire's own light the things in and around it show (see FRAG): from where on it is held back, and how firmly
const HOLD = { firebox: [.002, .45], 'fire-embers': [.002, .45], 'fire-logs': [.003, .45], 'wrought-iron': [.5, .62], iron: [.10, .62], hearthstone: [.08, .5], slab: [.12, .5], beam: [2.5, .62] };
const FLAME = .32;                                            // height of the fire's middle over the grate

// ---------- the material ----------
export const VERT = `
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
  const vec3 LUM = vec3(.2126, .7152, .0722), GRATE = vec3(${GRATE.x}, ${(GRATE.y + FLAME).toFixed(3)}, ${GRATE.z}), ROOM0 = vec3(-5., 0., -4.2), ROOM1 = vec3(2., 2.9, 2.4), PROBE = vec3(${PROBE.toArray()}), DESK = vec3(${DESK.toArray()}), EMBERS = vec3(1., .43, .125) / dot(vec3(1., .43, .125), LUM);`;

export const FRAG = `
  precision highp sampler3D; ${COMMON}
  uniform vec3 uEye, uColor, uSway, uEmit; uniform float uFire, uLamps, uRough, uMetal, uBump, uGlow, uCoat, uShine, uSpec, uTaking, uCut; uniform vec2 uBakes, uHold;
  uniform sampler2D map, relief, metalMap, emitMap, lightS, baseS, lightF, baseF, swayMap; uniform samplerCube shine, shineDesk;
  #ifdef SMALL
    uniform sampler3D fromS, fromF;
  #else
    uniform sampler2D wayS, wayF;
  #endif
  varying vec3 vP, vN; varying vec2 vUv;
  #ifdef MIRROR
    uniform sampler2D mirror, uDeck; uniform vec4 uMirror; uniform mat3 uDeckTo; uniform float uDeckOn; ${CURVE}
    // The deck in the polish: its own picture from below, and how high over the wood the ray meets it (metres), for the higher the softer
    vec4 deck(vec3 r, float a) {
      vec2 half_ = vec2(.225, .175), way = normalize(r.xz + 1e-5), t = (half_ * -sign(way) - vP.xz) / (way + (1. - step(1e-4, abs(way))) * 1e-4), q = max(abs(vP.xz) - half_, 0.); float s = max(length(q), max(0., max(t.x, t.y)) * step(length(q), .6));
      float high = min(s * max(.05, r.y / max(.05, length(r.xz))), .3), soft = clamp(log2(1. + a * high * 520.), 0., 5.5); vec3 at = uDeckTo * vec3(gl_FragCoord.xy * uMirror.xy, 1.); vec2 uv = vec2(1. - at.x / at.z, at.y / at.z); vec4 c = vec4(0.);
      for (int i = 0; i < 6; i++) { float k = float(i) * 2.3999632, w = sqrt((float(i) + .5) / 6.) * exp2(soft) * .8; c += textureLod(uDeck, uv + vec2(cos(k), sin(k)) * w * uMirror.xy * 2., max(0., soft - 1.)); }
      c = c / 6. * uDeckOn; return vec4(taken(c.rgb / max(c.a, 1e-3)) * c.a, c.a);
    }
  #endif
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
  // the same on large surfaces, where every spot knows its own light: a, along the surface, squeezed into a / (1 + |a|), see pack.py
  float leant(vec3 a, vec3 n, vec3 g) { a = a * 2. - 1.; float k = length(a); a /= max(.06, 1. - k); float c = dot(n, g); return clamp(.5 + .5 * c + dot(a, n - g * c), .06, 2.8); }
  vec3 inside(vec3 r, vec3 at) {                                         // the reflections of a room, not of a sky: where the ray meets the walls
    vec3 t = (mix(ROOM0, ROOM1, step(0., r)) - vP) / (r + (1. - step(1e-4, abs(r))) * 1e-4); return vP + r * max(.05, min(t.x, min(t.y, t.z))) - at;
  }
  float ggx(float a, float nh) { float a2 = a * a, d = nh * nh * (a2 - 1.) + 1.; return a2 / (3.14159265 * d * d); }
  float smithV(float a, float nl, float nv) { float a2 = a * a; return .5 / (nl * sqrt(a2 + (1. - a2) * nv * nv) + nv * sqrt(a2 + (1. - a2) * nl * nl) + 1e-5); }
  vec2 dfg(float r, float nv) { vec4 k = r * vec4(-1., -.0275, -.572, .022) + vec4(1., .0425, 1.04, -.04); float a = min(k.x * k.x, exp2(-9.28 * nv)) * k.x + k.y; return vec2(-1.04, 1.04) * a + k.zw; }

  // what is seen in the room's gloss along r: the lamps' light in colour, the fire's as an amount, for it has one colour
  vec3 glossy(vec3 r, float lod) {
    vec4 c = textureLod(shine, inside(r, PROBE), lod); float desk = smoothstep(1.3, .75, length(vP.xz - DESK.xz)) * step(.7, vP.y); if (desk > 0.) c = mix(c, textureLod(shineDesk, inside(r, DESK), lod), desk);
    return c.rgb * uLamps + EMBERS * c.a * uFire;
  }

  #ifdef GLASS
    // The mirror on the wall: what one would see through its frame from as far behind the wall as one stands before it (see reflected()). It is an old one, a little uneven,
    // its silver tired toward the edge.
    uniform sampler2D uGlass; uniform mat4 uGlassTo;
    vec3 looking(vec3 dust) {
      vec4 p = uGlassTo * vec4(vP, 1.); vec2 q = p.xy / p.w * .5 + .5, e = min(q, 1. - q); q += vec2(sin(vP.y * 19. + sin(vP.z * 11.)), sin(vP.z * 23. + vP.y * 9.)) * .0011;
      float old = smoothstep(-.02, .07, min(e.x * .63, e.y) + .012 * sin(vP.y * 61. + 3. * sin(vP.z * 47.))); return texture2D(uGlass, q).rgb * uColor * mix(.55, 1., old) + dust * .014;
    }
  #endif

  void main() {
    if (vP.y < uCut) discard;
    vec4 base = vec4(uColor, 1.);
    #ifdef MAP
      base *= texture2D(map, vUv, FINER);
    #endif
    #ifdef DETAIL
      // Nearer than the picture is fine: what is smallest in it, five times smaller yet, lies over it, as grain has grain. Nothing of its larger shapes comes with it.
      vec2 du = dFdx(vUv), dv = dFdy(vUv), dq = vUv * DETAIL + vec2(.371, .137); float close = smoothstep(1.05, .3, max(length(du), length(dv)) * float(textureSize(map, 0).x));
      if (close > 0.) { vec3 d = textureGrad(map, dq, du * DETAIL, dv * DETAIL).rgb, m = textureLod(map, dq, 3.6).rgb; base.rgb *= mix(vec3(1.), clamp(d / max(m, vec3(.01)), .55, 1.6), .7 * close); }
    #endif
    #ifdef CUTOUT
      // the edge of a leaf stays as wide at any distance
      base.a = clamp((base.a - .42) / max(fwidth(base.a), 1e-4) + .5, 0., 1.); if (base.a < .5) discard;
    #endif
    #ifdef SOOT
      // years of smoke: a smear of it climbs the stones over the lintel
      vec2 mouth = vec2(abs(vP.x - GRATE.x), vP.y); float rag = texture2D(map, vP.xy * vec2(.9, .45)).g * .5 - .1;
      float smoke = smoothstep(.60, .10, mouth.x + rag) * smoothstep(1.03, 1.07, mouth.y) * smoothstep(1.62, 1.08, mouth.y + rag) * .62; base.rgb *= mix(vec3(1.), vec3(.10, .088, .080), smoke);
    #endif
    vec3 g = normalize(vN), n = g, V = normalize(uEye - vP); float rough = uRough, metal = uMetal;
    #ifdef TWO
      if (dot(g, V) < 0. && !gl_FrontFacing) { g = -g; n = g; }
    #endif
    #ifdef RELIEF
      vec3 rel = texture2D(relief, vUv, FINER).xyz;
      #ifdef DETAIL
        if (close > 0.) rel = clamp(rel + (textureGrad(relief, dq, du * DETAIL, dv * DETAIL).xyz - textureLod(relief, dq, 3.6).xyz) * vec3(.7, .7, .5) * close, 0., 1.);
      #endif
      rough = rel.z; vec3 dx = dFdx(vP), dy = dFdy(vP); vec2 ux = dFdx(vUv), uy = dFdy(vUv); float det = ux.x * uy.y - uy.x * ux.y;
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
    S *= uLamps; float rest = dot(F, LUM) / 3.; F *= flick / 3.; float full0 = dot(F, LUM);
    float hold = pow(1. + rest / uHold.x + dot(S, LUM) * .10, -uHold.y); F *= hold; S *= hold;                         // a hand's breadth from the flames it is a thousand times brighter than across the room: held back there, as an eye or a second exposure would (measured from the fire at rest: its flicker must not hold itself back)
    vec3 at = (vP - ROOM0) / (ROOM1 - ROOM0); at.z = 1. - at.z; vec3 to = GRATE - vP; float dist = length(to);
    #ifdef RELIEF
      #ifdef SMALL
        vec3 ds = (texture(fromS, at.xzy).rgb * 255. - 128.) * (3. / 127.), df = (texture(fromF, at.xzy).rgb * 255. - 128.) * (3. / 127.);
        df = mix(df, to / dist * 1.35, smoothstep(1.7, .55, dist) * smoothstep(-.12, .12, dot(g, to) / dist));                 // close by, the fire itself is where it comes from
        S *= turned(ds, n, g); F *= turned(df, n, g);
      #else
        S *= leant(texture2D(wayS, vLm).rgb, n, g); F *= leant(texture2D(wayF, vLm).rgb, n, g);
      #endif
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
      vec3 R = reflect(-V, n); R = normalize(mix(R, n, a * a * .5)); vec2 e = dfg(r1, nv); float lod = r1 * 5.; vec3 env = glossy(R, lod);
      // a spot that gets little light sees little of the room either
      float got = dot(S + F, LUM), all = dot(glossy(n, 5.), LUM), open = clamp(pow(got / max(all, 1e-4), .7), .06, 1.);
      #ifdef MIRROR
        // the polished top shows what stands on it and behind it, softer the higher that is over the wood
        vec2 px = gl_FragCoord.xy * uMirror.xy, bend = vec2(dot(n - g, vec3(uMirror.z, 0., uMirror.w)), dot(n - g, vec3(uMirror.w, 0., -uMirror.z))) * .10; float high = textureLod(mirror, px, 2.5).a, soft = clamp(log2(1. + a * high * 520.), 0., 6.); vec3 m = vec3(0.);
        for (int i = 0; i < 8; i++) { float t = float(i) * 2.3999632, q = sqrt((float(i) + .5) / 8.) * exp2(soft) * .8; m += textureLod(mirror, px + bend + vec2(cos(t), sin(t)) * q * uMirror.xy * 2., max(0., soft - 1.2)).rgb; }
        // the mirror holds only what stands within the picture: what the lamps beside and behind it add to a dull shine comes from the probe
        env = m / 8. + max(vec3(0.), env - glossy(R, .5) * .6) * open; open = 1.;
        vec4 hides = deck(R, a); env = env * (1. - hides.a) + hides.rgb;                                // and the deck, where it stands before all that
      #endif
      vec3 spec = env * (f0 * e.x + e.y) * open * uShine;
      // the fire as what it is, a soft upright light, seen as far as its glow reaches this spot
      vec3 near = to + clamp(dot(R, to) * R.y - to.y, -.2, .2) * vec3(0., 1., 0.), c = dot(near, R) * R - near; near += c * clamp(.13 / max(length(c), 1e-4), 0., 1.);
      vec3 l = normalize(near), h = normalize(l + V); float nl = max(0., dot(n, l)), a2 = clamp(a + .13 / (2. * dist), 0., 1.), gl = max(0., dot(g, normalize(to)));
      float full = uSpec * gl / (dist * dist), seen = smoothstep(.12, .75, full0 / max(full * flick, 1e-4)) * smoothstep(.02, .16, gl);            // what faces away from it, or lies in its shade, has no glint of it
      vec3 fr = f0 + (1. - f0) * pow(1. - max(0., dot(V, h)), 5.); float norm = a / a2; norm *= norm;
      vec3 beam = EMBERS * uSpec * flick / (dist * dist) * hold;
      #ifdef MIRROR
        beam *= .4;                                             // the flames themselves are in the mirror already
      #endif
      spec += beam * 3.14159265 * fr * ggx(a, max(0., dot(n, h))) * smithV(a, nl, nv) * nl * norm * seen * uShine;
      #ifdef COAT
        float cf = uCoat * (.04 + .96 * pow(1. - max(0., dot(g, V)), 5.)); vec3 cr = reflect(-V, g); L = L * (1. - cf) + glossy(cr, .7) * cf * open;
      #endif
      L += spec * smoothstep(.36, .9, dist);                          // in the fire itself the room's reflections, taken from its middle, mean nothing
    } else if (uTaking < 1.5) L = (albedo + f0 * .6) * (uBakes.x * S + uBakes.y * F);                 // for its own reflections: matt, and only the light asked for
    #ifdef GLASS
      if (uTaking < .5) L = looking(S + F);
    #endif
    #ifdef EMBER
      L += ember(vP - vec3(GRATE.x, ${GRATE.y.toFixed(3)}, GRATE.z), texture2D(glowMap, vUv).r, uEmberTime) * uGlow * uFire * (uTaking > .5 ? uBakes.y : 1.);
    #endif
    #ifdef SHINING
      L += texture2D(emitMap, vUv).rgb * uGlow;
    #endif
    gl_FragColor = vec4(min(L + uEmit, vec3(24.)), uTaking > 1.5 ? vP.y - ${TABLE} : 1. / gl_FragCoord.w);
  }`;

// ---------- small tools ----------
const quad = (frag, uniforms, defines = {}) => new FullScreenQuad(new THREE.ShaderMaterial({ uniforms, defines, fragmentShader: frag, depthTest: false, depthWrite: false, toneMapped: false,
  vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }' }));
const inflate = async (bytes) => new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer());

// The room's reflections, the lamps' light in rgb and the fire's in alpha, sharper to duller from one mip to the next (GGX, 48 directions each, read from a mip as coarse as they are far apart).
function gloss(renderer, source, fire, size) {
  const out = new THREE.WebGLCubeRenderTarget(size, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter, depthBuffer: false });
  const pass = quad(`varying vec2 vUv; uniform samplerCube src, src2; uniform float rough, face, size;
    vec4 both(vec3 d, float lod) { return vec4(textureLod(src, d, lod).rgb, dot(textureLod(src2, d, lod).rgb, vec3(.2126, .7152, .0722))); }
    float radical(uint b) { b = (b << 16u) | (b >> 16u); b = ((b & 0x55555555u) << 1u) | ((b & 0xAAAAAAAAu) >> 1u); b = ((b & 0x33333333u) << 2u) | ((b & 0xCCCCCCCCu) >> 2u); b = ((b & 0x0F0F0F0Fu) << 4u) | ((b & 0xF0F0F0F0u) >> 4u); b = ((b & 0x00FF00FFu) << 8u) | ((b & 0xFF00FF00u) >> 8u); return float(b) * 2.3283064365386963e-10; }
    void main() {
      vec2 p = vUv * 2. - 1.; vec3 n = face < .5 ? vec3(1., -p.y, -p.x) : face < 1.5 ? vec3(-1., -p.y, p.x) : face < 2.5 ? vec3(p.x, 1., p.y) : face < 3.5 ? vec3(p.x, -1., -p.y) : face < 4.5 ? vec3(p.x, -p.y, 1.) : vec3(-p.x, -p.y, -1.);
      n = normalize(n); if (rough < .01) { gl_FragColor = both(n, 0.); return; }
      vec3 t = normalize(cross(abs(n.y) < .99 ? vec3(0., 1., 0.) : vec3(1., 0., 0.), n)), b = cross(n, t); vec4 sum = vec4(0.); float a = rough * rough, w = 0.;
      for (uint i = 0u; i < 48u; i++) {
        vec2 x = vec2((float(i) + .5) / 48., radical(i)); float ph = 6.2831853 * x.x, ct = sqrt((1. - x.y) / (1. + (a * a - 1.) * x.y)), st = sqrt(1. - ct * ct); vec3 h = t * cos(ph) * st + b * sin(ph) * st + n * ct, l = 2. * ct * h - n; float nl = dot(n, l);
        if (nl > 0.) { float d = (ct * ct) * (a * a - 1.) + 1., pdf = a * a / (3.14159265 * d * d) * .25, lod = .5 * log2(6. * size * size / (48. * pdf * 12.566)) + .7; sum += min(both(l, max(0., lod)), vec4(30.)) * nl; w += nl; }
      }
      gl_FragColor = sum / max(w, 1e-4);
    }`, { src: { value: source.texture }, src2: { value: fire.texture }, rough: { value: 0 }, face: { value: 0 }, size: { value: size } });
  const u = pass.material.uniforms, was = renderer.getRenderTarget(), levels = Math.log2(size) + 1;
  for (let mip = 0; mip < Math.min(levels, 7); mip++) {
    const s = size >> mip; if (mip === 1) out.texture.generateMipmaps = false;                                  // level 0 made room for the others
    out.viewport.set(0, 0, s, s); out.scissor.set(0, 0, s, s); u.rough.value = Math.min(1, mip / 5);
    for (let f = 0; f < 6; f++) { u.face.value = f; renderer.setRenderTarget(out, f, mip); pass.render(renderer); }
    if (mip === 0) { renderer.setRenderTarget(null); }
  }
  out.viewport.set(0, 0, size, size); renderer.setRenderTarget(was); pass.material.dispose(); pass.dispose(); return out;
}

export const GRAINED = /^(floor|plaster|stone|beam|boards|trim|slab|hearthstone|library-(top|walnut|shelves)|firewood)$/;            // surfaces whose picture can lie over itself, smaller (see DETAIL)
const LEVELS = {
  high: { size: 1, msaa: 4, probe: 256, bloom: 6, lens: 44, ao: 3, steps: 6, mirror: .5, glass: 832, scale: 1, aniso: 12 },
  balanced: { size: 1, msaa: 4, cap: 1024, probe: 128, bloom: 5, lens: 30, ao: 2, steps: 5, mirror: .4, glass: 576, scale: 1, aniso: 8 },
  low: { size: .5, probe: 128, bloom: 4, lens: 16, ao: 1, steps: 5, mirror: 0, glass: 320, scale: .75, aniso: 2 },
};

// ---------- the room ----------
export class HearthRoom {
  // frugal: a phone, whose graphics share its memory: pictures at half their size
  constructor(renderer, { quality = 'high', calm = () => false, frugal = false } = {}) {
    this.renderer = renderer; this.quality = LEVELS[quality] ? quality : 'high'; this.q = { ...LEVELS[this.quality], ...frugal && { size: .5 } }; this.calm = calm;
    this.scene = new THREE.Scene(); this.root = new THREE.Group(); this.root.scale.setScalar(100); this.root.position.y = -TABLE * 100; this.scene.add(this.root);
    this.ready = false; this.level = 1; this.time = 0; this.all = []; this.stop = new AbortController();
    if (this.q.mirror) this.mirror = this.reflection(); this.mirrorAt = { value: new THREE.Vector4() }; this.deckSeen = { uDeck: { value: null }, uDeckTo: { value: new THREE.Matrix3() }, uDeckOn: { value: 0 } };
    const v = (x) => ({ value: x });
    this.u = { uLo: v(new THREE.Vector3()), uSpan: v(1), uEye: v(new THREE.Vector3()), uSway: v(new THREE.Vector3(1, 1, 1)), uFire: v(1), uLamps: v(1), uTaking: v(0), uBakes: v(new THREE.Vector2(1, 1)), uSpec: v(3.2), uCut: v(-9), shine: v(null), shineDesk: v(null), fromS: v(null), fromF: v(null) };
  }

  // nobody waits for it any more: what is still on its way need not come
  quit() { this.gone = true; this.stop.abort(); }
  dispose() {
    this.quit();
    for (const x of this.all) x.dispose();
    this.fire?.dispose(); this.candles?.dispose(); this.air?.dispose(); this.post?.dispose();
  }
  own(x) { this.all.push(x); return x; }

  // onPart: how much of the way is done, 0..1
  async load(onPart) {
    let done = 0, total = 1; const step = () => onPart?.(Math.min(1, ++done / total));
    // (two hundred files: one that stumbles on the way is asked for again before the room is given up)
    const get = async (name, again = 2) => {
      try { const r = await fetch(`${HERE}${name}?v=${VERSION}`, { signal: this.stop.signal }); if (!r.ok) throw new Error(`${name}: ${r.status}`); return r; }
      catch (e) { if (this.gone || !again) throw e; await new Promise((k) => setTimeout(k, 1500 / again)); return get(name, again - 1); }
    };
    // Straight to the graphics card, one by one as they come, and out of the page's own memory: together they are most of a gigabyte. After a lost context the room is fetched anew.
    const hand = (t) => { const bm = t.image; this.renderer.initTexture(t); bm.close(); };
    const raw = (await inflate(await (await get('room.bin')).arrayBuffer())).buffer, size = new DataView(raw).getUint32(4, true), head = this.head = JSON.parse(new TextDecoder().decode(new Uint8Array(raw, 8, size))), part = ([at, n]) => new Uint8Array(raw, 8 + size + at, n);
    await MeshoptDecoder.ready;
    const names = new Set(head.materials.flatMap((m) => [m.map, m.relief, m.metalMap, m.glowMap, m.emitMap]).filter(Boolean)), maps = {};
    for (const k of ['light', 'fire', 'sway', 'from', 'glare']) names.add(`${k}-a`).add(`${k}-b`);
    names.add('outside');
    total = names.size + 3; step();
    const picture = async (name) => {
      const light = /^(light|fire|sway|from|glare)-[ab]$/.test(name), blob = await (await get(`${name}.webp`)).blob(), how = { premultiplyAlpha: 'none', colorSpaceConversion: 'none' }; let bm = await createImageBitmap(blob, how);
      const long = Math.max(bm.width, bm.height), k = light || long <= 256 ? 1 : this.q.size < 1 ? .5 : long > this.q.cap && !/^(fire-|stone|floor|library-(top|books|records))/.test(name) ? this.q.cap / long : 1;
      if (k < 1) { const less = await createImageBitmap(bm, { ...how, resizeWidth: Math.round(bm.width * k), resizeHeight: Math.round(bm.height * k), resizeQuality: 'high' }); bm.close(); bm = less; }
      if (this.gone) { bm.close(); return; }
      const t = this.own(new THREE.Texture(bm)); t.flipY = false; t.premultiplyAlpha = false; t.needsUpdate = true; if (/-[mg]$/.test(name)) t.format = THREE.RedFormat;           // metal and glow: one number
      if (!light) { t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = Math.min(this.q.aniso, this.renderer.capabilities.getMaxAnisotropy()); if (!/-[nmg]$/.test(name)) t.colorSpace = THREE.SRGBColorSpace; } else { t.generateMipmaps = false; t.minFilter = THREE.LinearFilter; }
      hand(t); maps[name] = t; step();
    };
    // the fire's film, as it comes: its numbers are no colours
    const reel = async (name) => {
      let bm = await createImageBitmap(await (await get(`${name}.webp`)).blob(), { premultiplyAlpha: 'none', colorSpaceConversion: 'none', ...name === 'flame' && this.q.size < 1 && { resizeWidth: 2048, resizeQuality: 'high' } });
      const t = new THREE.Texture(bm); t.flipY = t.premultiplyAlpha = t.generateMipmaps = false; t.minFilter = t.magFilter = THREE.LinearFilter; t.needsUpdate = true; return t;
    };
    const burning = Promise.all([reel('flame'), reel('flame-way'), get('flame.json').then((r) => r.json())]).then(([map, way, data]) => (step(), { map, way, data }));
    await Promise.all([burning, ...[...names].map(picture)]);
    if (this.gone) return;
    const base = {};
    for (const [name, m] of Object.entries(head.maps)) { const t = this.own(new THREE.DataTexture(new Uint16Array((await inflate(part(m.base))).buffer), m.w, m.h, THREE.RGBAFormat, THREE.HalfFloatType)); t.minFilter = t.magFilter = THREE.LinearFilter; t.needsUpdate = true; base[name] = t; }
    for (const [i, key] of [[0, 'fromS'], [1, 'fromF']]) { const [x, y, z] = head.grid, t = this.own(new THREE.Data3DTexture(await inflate(part(head.gridData[i])), x, y, z)); t.minFilter = t.magFilter = THREE.LinearFilter; t.unpackAlignment = 1; t.needsUpdate = true; this.u[key].value = t; }
    this.u.uLo.value.fromArray(head.lo); this.u.uSpan.value = head.span; this.maps = maps; this.baseMaps = base;
    this.fire = new Fire(this.renderer, { quality: this.quality, film: await burning }); hand(this.fire.film.map); hand(this.fire.film.way);
    // the meshes, one to a material and atlas
    this.solid = new THREE.Group(); this.root.add(this.solid); this.dark = this.own(new THREE.DataTexture(new Uint8Array(4), 1, 1)); this.dark.needsUpdate = true;
    let since = performance.now(); const breathe = async () => { if (performance.now() - since > 12) { await new Promise((k) => setTimeout(k)); since = performance.now(); } };          // the record plays on meanwhile
    for (const m of head.meshes) {
      await breathe(); if (this.gone) return;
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
    await this.compile(); if (this.gone) return;
    this.reflect(); step(); this.ready = true;
  }

  // Forty programs at once would hold the page up for as long as they take: the driver gets them all, and the page goes on until they are done.
  // (They are made for a picture, not for the page: another colour space, another program.)
  async compile() {
    const r = this.renderer, was = r.getRenderTarget(), eye = new THREE.PerspectiveCamera(), passes = new THREE.Group(), sheet = new THREE.PlaneGeometry(2, 2); for (const q of this.post.passes) passes.add(new THREE.Mesh(sheet, q.material));
    r.setRenderTarget(this.post.solid); const done = [r.compileAsync(this.scene, eye), r.compileAsync(passes, eye)]; r.setRenderTarget(was); await Promise.all(done); sheet.dispose();
  }

  // Another tier while the room stands: its camera and its mirror change at once, the pictures stay as they came.
  setQuality(quality) {
    if (!LEVELS[quality] || quality === this.quality) return;
    const { size, cap, probe, aniso } = this.q, top = this.solid.children.find((m) => m.name === 'library-top')?.material; this.quality = quality; this.q = { ...LEVELS[quality], size, cap, probe, aniso };
    this.post.dispose(); this.post = new Post(this.renderer, this.q);
    if (!this.q.mirror === !this.mirror) return;
    if (this.mirror) { this.mirror.dispose(); this.mirror = null; delete top?.defines.MIRROR; } else { this.mirror = this.reflection(); if (top) { top.defines.MIRROR = ''; Object.assign(top.uniforms, this.polished()); } }
    if (top) top.needsUpdate = true;
  }
  polished() { return { mirror: { value: this.mirror.texture }, uMirror: this.mirrorAt, ...this.deckSeen }; }
  reflection() { return this.own(new THREE.WebGLRenderTarget(8, 8, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter })); }

  material(m, kind, uv) {
    const T = this.maps, v = (x) => ({ value: x }), d = { FINER: '-.6' }, small = kind === 'V', k = kind.toLowerCase();
    if (small) d.SMALL = ''; if (m.map) d.MAP = ''; if (m.relief) { d.RELIEF = ''; d.FLIPPED = '1.'; } if (m.metalMap) d.METALMAP = ''; if (m.alpha) d.CUTOUT = ''; if (m.two || m.alpha) d.TWO = ''; if (m.coat) d.COAT = ''; if (m.glowMap) d.EMBER = ''; if (m.name === 'stone') d.SOOT = ''; if (m.map && this.q.size >= 1 && GRAINED.test(m.name)) d.DETAIL = '5.3';
    const u = { ...this.u, uUv: v(uv), uColor: v(new THREE.Vector3(...(m.color || [1, 1, 1]))), uRough: v(m.rough ?? .6), uMetal: v(typeof m.metal === 'number' ? m.metal : 0), uBump: v(m.bump ?? 1), uCoat: v(m.coat || 0), uShine: v(m.shade || m.alpha ? .5 : 1), uHold: v(new THREE.Vector2(...HOLD[m.name] || [6, .62])), uEmit: v(new THREE.Vector3(...(m.emit || [0, 0, 0])).multiplyScalar(m.emit_strength || 0)), map: v(T[m.map]), relief: v(T[m.relief]), metalMap: v(T[m.metalMap]) };
    if (m.emitMap) { d.SHINING = ''; Object.assign(u, { emitMap: v(T[m.emitMap]), uGlow: v(m.emit_strength || 1) }); }
    if (m.glowMap) Object.assign(u, { glowMap: v(T[m.glowMap]), uGlow: v(2.3), uEmberTime: this.fire.clock.uEmberTime });
    if (!small) Object.assign(u, { lightS: v(T[`light-${k}`]), baseS: v(this.baseMaps[`light-${k}`]), lightF: v(T[`fire-${k}`]), baseF: v(this.baseMaps[`fire-${k}`]), swayMap: v(T[`sway-${k}`]), wayS: v(T[`from-${k}`]), wayF: v(T[`glare-${k}`]) });
    if (m.name === 'looking-glass') { d.GLASS = ''; this.glass ||= this.own(new THREE.WebGLRenderTarget(8, 8, { type: THREE.HalfFloatType, samples: 4, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter })); Object.assign(u, { uGlass: v(this.glass.texture), uGlassTo: v(new THREE.Matrix4()) }); }
    if (this.q.mirror && m.name === 'library-top') { d.MIRROR = ''; Object.assign(u, this.polished()); }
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
    for (const [key, at] of [['shine', PROBE], ['shineDesk', DESK]]) { const a = this.take(at, this.q.probe, 1, 0), b = this.take(at, this.q.probe, 0, 1), g = this.own(gloss(this.renderer, a, b, this.q.probe)); this.u[key].value?.dispose?.(); this.u[key].value = g.texture; a.dispose(); b.dispose(); }
  }

  // The room as the turntable sees it, for its own reflections: all round, in the deck's directions, as a picture 1024 wide.
  around(side = 1) {
    const r = this.renderer, was = r.getRenderTarget(), out = new THREE.WebGLRenderTarget(1024, 512, { type: THREE.HalfFloatType, depthBuffer: false }), cube = this.take(new THREE.Vector3(0, TABLE + .30, 0), 256, 1, this.level);
    out.texture.mapping = THREE.EquirectangularReflectionMapping;
    const q = quad(`uniform samplerCube t; uniform float side; varying vec2 vUv; void main() { float a = (vUv.x - .5) * 6.2831853, b = (vUv.y - .5) * 3.1415927; vec3 d = vec3(cos(b) * cos(a) * side, sin(b), cos(b) * sin(a)); vec3 c = textureLod(t, d, .6).rgb;
      c *= vec3(.95, 1., 1.22); c = mix(vec3(dot(c, vec3(.2126, .7152, .0722))), c, .72); gl_FragColor = vec4(min(c * 2.3, vec3(24.)), 1.); }`, { t: { value: cube.texture }, side: { value: side } });
    r.setRenderTarget(out); q.render(r); r.setRenderTarget(was); q.material.dispose(); q.dispose(); cube.dispose(); return out;
  }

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

  setSize(w, h) { this.post?.setSize(w, h); if (this.mirror) { const k = this.q.mirror; this.mirror.setSize(Math.max(8, Math.round(w * this.q.scale * k)), Math.max(8, Math.round(h * this.q.scale * k))); } }

  // What the console's polished top shows: the room upside down under it, from the same eye. Only what is over the wood, and matt.
  polish(camera) {
    const r = this.renderer, R = this.root, u = this.u, was = [R.position.y, R.scale.y], top = this.solid.children.find((m) => m.name === 'library-top'), q = this.mirrorAt.value, right = this.right ||= new THREE.Vector3();
    right.setFromMatrixColumn(camera.matrixWorld, 0); q.set(1 / (this.post.w || 1), 1 / (this.post.h || 1), right.x * this.side, right.z);
    R.position.y = -was[0]; R.scale.y = -was[1]; R.updateMatrixWorld(true); top.visible = false; u.uCut.value = TABLE + .0006; u.uTaking.value = 2; u.uBakes.value.set(1, 1);
    r.setRenderTarget(this.mirror); r.setClearColor(0x000000, 1); r.clear(); r.render(this.scene, camera);
    [R.position.y, R.scale.y] = was; R.updateMatrixWorld(true); top.visible = true; u.uCut.value = -9; u.uTaking.value = 0;
  }

  // What the mirror on the wall shows: the room from the eye's own image behind the wall, looked at through the glass as through a window, so that every pixel of the
  // picture lies on it. Drawn only while the mirror is in sight, and in Low just once: there the fire in it stands still.
  reflected(camera) {
    const mesh = this.silver ||= this.solid.children.find((m) => m.name === 'looking-glass'); if (!mesh) return;
    const M = this.root.matrixWorld, g = this.through ||= { cam: new THREE.PerspectiveCamera(), eye: new THREE.Vector3(), a: new THREE.Vector3(), b: new THREE.Vector3(), sphere: new THREE.Sphere(), sight: new THREE.Frustum(), P: new THREE.Matrix4(), x: new THREE.Vector3(), y: new THREE.Vector3(0, 1, 0), z: new THREE.Vector3(), was: new THREE.Vector3(), n: 0, still: '' };
    if (!g.sight.setFromProjectionMatrix(g.P.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse)).intersectsSphere(g.sphere.copy(mesh.geometry.boundingSphere).applyMatrix4(M))) { g.n = 0; return; }
    const { low } = LEVELS, still = `${this.side} ${this.q.glass}`; if (this.q.glass === low.glass ? g.still === still : g.n++ % (this.q.glass > 700 ? 1 : 2)) return;
    const box = mesh.geometry.boundingBox, r = this.renderer, u = this.u, cam = g.cam, e = g.eye.setFromMatrixPosition(camera.matrixWorld), a = g.a.copy(box.min).applyMatrix4(M), b = g.b.copy(box.max).applyMatrix4(M), way = -Math.sign(a.x), off = (e.x - a.x) * way; if (off < 1) return;
    g.still = still; const tall = this.q.glass, wide = Math.round(tall * Math.abs(b.z - a.z) / (b.y - a.y)); if (this.glass.height !== tall) this.glass.setSize(wide, tall);
    // behind the wall, looking into the room straight across it; its picture's edges are the glass's own
    g.z.set(-way, 0, 0); g.x.crossVectors(g.y, g.z); e.x = 2 * a.x - e.x; cam.matrixAutoUpdate = false; cam.matrix.makeBasis(g.x, g.y, g.z).setPosition(e); cam.updateMatrixWorld(true);
    const l = (a.z - e.z) * g.x.z, h = (b.z - e.z) * g.x.z, k = 1.006; cam.near = off * k; cam.far = 3000; cam.projectionMatrix.makePerspective(Math.min(l, h) * k, Math.max(l, h) * k, (b.y - e.y) * k, (a.y - e.y) * k, cam.near, cam.far); cam.projectionMatrixInverse.copy(cam.projectionMatrix).invert();
    g.was.copy(u.uEye.value); this.root.worldToLocal(u.uEye.value.copy(e)); this.air.u.uEye.value.copy(u.uEye.value); mesh.visible = false;
    r.setRenderTarget(this.glass); r.setClearColor(0x000000, 1); r.clear(); r.render(this.scene, cam);
    mesh.visible = true; u.uEye.value.copy(g.was); this.air.u.uEye.value.copy(g.was); mesh.material.uniforms.uGlassTo.value.multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse).multiply(M);
  }

  // The finished picture and its depth. lens: { at: distance in focus (cm), blur: at infinity, over the picture's height, slack }. guest: the deck, see Post.run; without one it is drawn over this afterwards.
  render(camera, lens, guest = null) {
    const r = this.renderer, was = r.getRenderTarget(), tone = r.toneMapping, shadows = r.shadowMap.autoUpdate; r.shadowMap.autoUpdate = false; r.toneMapping = THREE.NoToneMapping;
    if (this.mirror) this.polish(camera);
    this.reflected(camera);
    const float = [this.fire.group, this.candles.group, this.air.group], show = (solid) => { this.solid.visible = solid; for (const g of float) g.visible = !solid; r.render(this.scene, camera); };
    this.post.run(camera, lens, { solid: () => show(true), air: () => show(false), guest }); this.solid.visible = true; for (const g of float) g.visible = true;
    r.toneMapping = tone; r.shadowMap.autoUpdate = shadows; r.setClearColor(0x000000, 0); r.setRenderTarget(was);
  }
}
