// How the fireside room gets from light to picture: the shade in its corners, the lens, the smoothing over time, the glow
// round bright things, and the curve of the film. The deck is a guest: it is drawn by itself, as the page draws it in every room, and
// takes its place here among the things of the room, so that one lens sees both, the wood darkens under it and candle steam drifts before it.
// (On the lightest tier it is laid over the finished room instead.)
//
//   solid   what stands still, once per frame, shifted by a part of a pixel each time. Its alpha tells the film how much brighter a spot is than a frame ago, because the fire is (see gather)
//   ao      how open each spot is (GTAO), half as fine
//   lit     both together, and the guest
//   seen    through the lens: each spot spread as far as it is out of focus
//   film    the frames before it, moved to where they would be seen from now, and this one added
//   air     what glows and floats: flames, candles, sparks, snow, steam. It is another in every frame, so it goes through the lens by itself and never through the film: averaged with what it was, a flame would drag a trail
//   whole   the film with the air over it
//
// The shifted frames are gathered as they will look, not as raw light: a lamp's edge before a dark wall is then as smooth as any.

import * as THREE from 'three';
import { FullScreenQuad } from 'three/addons/postprocessing/Pass.js';
import { CURVE } from './film.js';

const quad = (frag, uniforms, defines = {}, glslVersion = null) => new FullScreenQuad(new THREE.ShaderMaterial({ uniforms, defines, glslVersion, fragmentShader: frag, depthTest: false, depthWrite: false, toneMapped: false,
  vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }' }));
const v = (x) => ({ value: x }), V2 = () => v(new THREE.Vector2()), V4 = () => v(new THREE.Vector4());
const halton = (i, b) => { let f = 1, r = 0; while (i > 0) { f /= b; r += f * (i % b); i = Math.floor(i / b); } return r; };

const SPACE = `uniform sampler2D tDepth; uniform vec2 range; uniform vec4 proj;
  float deep(float d) { return range.x * range.y / (range.y - d * (range.y - range.x)); }
  vec3 place(vec2 uv, float z) { return vec3((uv * 2. - 1. + proj.zw) * proj.xy * z, -z); }
  vec3 there(vec2 uv) { return place(uv, deep(textureLod(tDepth, uv, 0.).r)); }`;
const NOISE = 'float grain(vec2 p, float t) { p += 5.588238 * mod(t, 64.); return fract(52.9829189 * fract(dot(p, vec2(.06711056, .00583715)))); }';

export class Post {
  // q.msaa: samples of an edge, q.lens: of the lens, q.ao: slices of the occlusion, q.steps: its steps to each side
  constructor(renderer, q) {
    this.renderer = renderer; this.q = q; this.count = 0; this.fresh = true;
    const half = { type: THREE.HalfFloatType, depthBuffer: false }, rt = (o = half) => new THREE.WebGLRenderTarget(4, 4, o);
    this.solid = rt({ type: THREE.HalfFloatType, samples: q.msaa || 0 }); this.solid.depthTexture = new THREE.DepthTexture(4, 4, THREE.UnsignedIntType);
    this.lit = rt({ type: THREE.HalfFloatType }); this.lit.depthTexture = this.solid.depthTexture;           // one depth for both: what glows is hidden by what stands before it
    this.ao = [rt(), rt()].map((t) => { t.texture.format = THREE.RGFormat; t.texture.minFilter = t.texture.magFilter = THREE.NearestFilter; return t; });
    const two = (o = half) => rt({ ...o, count: 2 });
    this.air = two({ type: THREE.HalfFloatType }); this.air.depthTexture = this.solid.depthTexture;           // [1]: how far away it is, times how much of it there is, and how much
    this.close = two({ type: THREE.HalfFloatType }); this.close.depthTexture = this.solid.depthTexture;       // the same for what floats close by, and for clear things that stand there
    this.moves = [rt(), rt()]; for (const t of this.moves) t.texture.minFilter = t.texture.magFilter = THREE.NearestFilter; this.stir = [0, 0];                      // where the guest's parts were a frame ago; and in the frame before
    this.thin = rt(); this.reach = [rt(), rt()]; this.soft = two(); [this.airThin, this.closeThin] = [0, 1].map(() => two({ ...half, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter })); this.airSoft = rt(); this.closeSoft = rt(); this.whole = rt();
    this.thin.texture.minFilter = this.thin.texture.magFilter = THREE.NearestFilter;
    this.open = rt({ ...half, format: THREE.RedFormat }); this.seen = rt(); this.film = [rt(), rt()];
    this.down = Array.from({ length: q.bloom }, () => rt()); this.up = this.down.slice(1).map(() => rt());
    this.was = new THREE.Matrix4(); this.now = new THREE.Matrix4(); this.shift = new THREE.Vector2();
    const space = { tDepth: v(this.solid.depthTexture), range: V2(), proj: V4() }; this.space = space;

    // The guest's place: first its depth, for the shade under it, then what it looks like. It comes as it should show on the screen, so the film is taken off
    // it here and laid on again at the end. depthFunc: what stands before it in the room hides it.
    this.place = quad('uniform sampler2D guest; varying vec2 vUv; void main() { float d = textureLod(guest, vUv, 0.).r; if (d > .99999) discard; gl_FragDepth = d; gl_FragColor = vec4(0.); }', { guest: v(null) });
    Object.assign(this.place.material, { depthTest: true, depthWrite: true, colorWrite: false });
    this.settle = quad(`${CURVE} uniform sampler2D guest, tGuest, tShade; uniform mat3 shadeTo; uniform vec2 px; varying vec2 vUv;
      void main() {
        vec4 c = textureLod(tGuest, vUv, 0.); if (c.a < .004) discard;
        float d = textureLod(guest, vUv, 0.).r; for (int i = 0; i < 4; i++) d = min(d, textureLod(guest, vUv + (vec2(i & 1, i >> 1) * 2. - 1.) * px, 0.).r); gl_FragDepth = d;            // along its outline the nearer of two is the guest
        vec3 rgb = clamp(c.rgb / c.a, 0., 1.), at = shadeTo * vec3(vUv, 1.); float ao = mix(textureLod(tShade, at.xy / at.z, 0.).r, 1., smoothstep(.8, 1., max(rgb.r, max(rgb.g, rgb.b))));
        rgb *= max(vec3(ao), ((ao * (2.0404 * rgb - .3324) + (.6417 - 4.7951 * rgb)) * ao + (2.7552 * rgb + .6903)) * ao);
        gl_FragColor = vec4(taken(rgb), c.a);
      }`, { guest: v(null), tGuest: v(null), tShade: v(null), shadeTo: v(new THREE.Matrix3()), px: V2() });
    Object.assign(this.settle.material, { depthTest: true, blending: THREE.CustomBlending, blendSrc: THREE.SrcAlphaFactor, blendDst: THREE.OneMinusSrcAlphaFactor, blendSrcAlpha: THREE.ConstantAlphaFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor });

    // What is clear on the guest, a hood of acrylic: it hides nothing, so that it has no place in the depth, and goes where the steam goes. at: how far away it is
    this.veil = quad(`${CURVE} layout(location = 0) out vec4 oC; layout(location = 1) out vec4 oZ; uniform sampler2D t; uniform float at; in vec2 vUv; void main() { vec4 c = textureLod(t, vUv, 0.); if (c.a < .004) discard; oC = vec4(taken(clamp(c.rgb / c.a, 0., 1.)) * c.a, c.a); oZ = vec4(at * c.a, c.a, 0., 0.); }`, { t: v(null), at: v(1) }, {}, THREE.GLSL3);
    Object.assign(this.veil.material, { transparent: true, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor });

    // How far away the middle of the picture is, or any other spot: twenty-five sight lines close together, in centimetres / 4096 over three bytes.
    this.gauges = new THREE.WebGLRenderTarget(5, 5, { depthBuffer: false, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter });
    this.probe = quad(`${SPACE} uniform vec2 spot, wide; varying vec2 vUv; void main() { float z = min(deep(textureLod(tDepth, clamp(spot + (vUv - .5) * wide, .002, .998), 0.).r) / 4096., .999); vec3 e = fract(z * vec3(1., 255., 65025.)); e -= e.yzz * vec3(1. / 255., 1. / 255., 0.); gl_FragColor = vec4(e, 1.); }`, { ...space, spot: V2(), wide: V2() });

    // How much of the air above a spot is free (ground-truth ambient occlusion, after Jimenez and Intel's XeGTAO). The lightmaps know
    // the shade of a table and of a shelf; this knows the last centimetres, where a cup meets the wood.
    this.occlude = quad(`${SPACE}${NOISE} uniform vec2 px; uniform float reach, turn; varying vec2 vUv;
      void main() {
        float raw = textureLod(tDepth, vUv, 0.).r; if (raw > .99999) { gl_FragColor = vec4(1., 1e4, 0., 1.); return; }
        float z = deep(raw); vec3 P = place(vUv, z), V = normalize(-P);
        vec3 r = there(vUv + vec2(px.x, 0.)) - P, l = P - there(vUv - vec2(px.x, 0.)), u = there(vUv + vec2(0., px.y)) - P, d = P - there(vUv - vec2(0., px.y));
        vec3 N = normalize(cross(abs(r.z) < abs(l.z) ? r : l, abs(u.z) < abs(d.z) ? u : d)); P += N * z * .0008;
        float a = grain(gl_FragCoord.xy, turn), b = grain(gl_FragCoord.yx + 17.3, turn), wide = min(reach / (z * proj.y * 2.), .30), open = 0.;           // over the picture's height
        for (int s = 0; s < SLICES; s++) {
          float phi = 3.14159265 * (float(s) + a) / float(SLICES); vec2 w = vec2(cos(phi), sin(phi)); vec3 D = vec3(w, 0.), O = D - V * dot(D, V), axis = normalize(cross(D, V)), M = N - axis * dot(N, axis);
          float len = length(M), cosn = clamp(dot(M, V) / max(len, 1e-4), -1., 1.), n = sign(dot(O, M)) * acos(cosn); vec2 h = vec2(cos(n + 1.5707963), cos(n - 1.5707963));
          for (int k = 0; k < STEPS; k++) {
            float t = (float(k) + b) / float(STEPS); t = t * t * wide + px.y * 1.3; vec2 off = w * t * vec2(px.x / px.y, 1.);
            for (int side = 0; side < 2; side++) {
              vec3 q = there(side == 0 ? vUv + off : vUv - off) - P; float far = length(q), c = dot(q / max(far, 1e-4), V), fall = clamp(1.6 - 1.6 * far / reach, 0., 1.);
              float low = side == 0 ? cos(n + 1.5707963) : cos(n - 1.5707963); c = mix(low, c, fall); if (side == 0) h.x = max(h.x, c); else h.y = max(h.y, c);
            }
          }
          float h0 = -acos(clamp(h.y, -1., 1.)), h1 = acos(clamp(h.x, -1., 1.)), sn = sin(n);
          open += len * (cosn + 2. * h0 * sn - cos(2. * h0 - n) + cosn + 2. * h1 * sn - cos(2. * h1 - n)) * .25;
        }
        gl_FragColor = vec4(clamp(open / float(SLICES), 0., 1.), z, 0., 1.);
      }`, { ...space, px: V2(), reach: v(34), turn: v(0) }, { SLICES: q.ao, STEPS: q.steps });
    this.even = quad(`uniform sampler2D t; uniform vec2 px; varying vec2 vUv; void main() { vec2 c = textureLod(t, vUv, 0.).rg; float s = 0., w = 0.;
      for (int y = -2; y <= 2; y++) for (int x = -2; x <= 2; x++) { vec2 q = textureLod(t, vUv + vec2(x, y) * px, 0.).rg; float k = exp(-float(x * x + y * y) * .22) * exp(-abs(q.g - c.g) / (c.g * .012 + .15)); s += q.r * k; w += k; }
      gl_FragColor = vec4(s / w, c.g, 0., 1.); }`, { t: v(null), px: V2() });

    // as fine as the picture again: each spot takes the shade of the four beside it that lie as deep
    this.fit = quad(`${SPACE} uniform sampler2D ao; uniform vec2 size; varying vec2 vUv;
      void main() {
        float z = deep(textureLod(tDepth, vUv, 0.).r); vec2 at = vUv * size - .5, f = fract(at); ivec2 i = ivec2(floor(at)), top = ivec2(size) - 1; float s = 0., w = 0.;
        for (int k = 0; k < 4; k++) { ivec2 o = ivec2(k & 1, k >> 1); vec2 q = texelFetch(ao, clamp(i + o, ivec2(0), top), 0).rg; float e = (o.x == 1 ? f.x : 1. - f.x) * (o.y == 1 ? f.y : 1. - f.y) + .02; e *= 1. / (.02 + abs(q.g - z) / z); s += q.r * e; w += e; }
        gl_FragColor = vec4(s / w, 0., 0., 1.);
      }`, { ...space, ao: v(this.ao[1].texture), size: V2() });
    // The shade is laid on the light, browner than grey because the corner's own walls throw it to and fro; what is bright already is lit straight and hardly minds.
    this.lay = quad(`uniform sampler2D t, open; uniform float strength; varying vec2 vUv;
      void main() {
        vec4 c = textureLod(t, vUv, 0.); float a = pow(textureLod(open, vUv, 0.).r, strength), l = dot(c.rgb, vec3(.2126, .7152, .0722)); a = mix(a, 1., smoothstep(.35, 1.6, l) * .85);
        vec3 k = clamp(c.rgb / max(max(c.r, max(c.g, c.b)), 1e-4), 0., 1.) * .45; k = max(vec3(a), ((a * (2.0404 * k - .3324) + (.6417 - 4.7951 * k)) * a + (2.7552 * k + .6903)) * a);
        gl_FragColor = vec4(c.rgb * k, c.a);
      }`, { t: v(this.solid.texture), open: v(this.open.texture), strength: v(1.25) });

    // thirteen taps on the way down, a tent of nine on the way up (after Jimenez): no flicker from the small bright things in a fire
    this.shrink = quad(`uniform sampler2D t; uniform vec2 px; uniform float first; varying vec2 vUv; vec3 s(float x, float y) { vec3 c = textureLod(t, vUv + vec2(x, y) * px, 0.).rgb; return first > .5 ? min(c, vec3(40.)) : c; }
      vec3 q(vec3 a, vec3 b, vec3 c, vec3 d) { if (first < .5) return (a + b + c + d) * .25; vec4 w = 1. / (1. + vec4(dot(a, vec3(.3, .6, .1)), dot(b, vec3(.3, .6, .1)), dot(c, vec3(.3, .6, .1)), dot(d, vec3(.3, .6, .1)))); return (a * w.x + b * w.y + c * w.z + d * w.w) / dot(w, vec4(1.)); }
      void main() { vec3 a = s(-2., -2.), b = s(0., -2.), c = s(2., -2.), d = s(-2., 0.), e = s(0., 0.), f = s(2., 0.), g = s(-2., 2.), h = s(0., 2.), i = s(2., 2.);
        gl_FragColor = vec4(q(s(-1., -1.), s(1., -1.), s(-1., 1.), s(1., 1.)) * .5 + (q(a, b, d, e) + q(b, c, e, f) + q(d, e, g, h) + q(e, f, h, i)) * .125, 1.); }`, { t: v(null), px: V2(), first: v(0) });
    this.grow = quad(`uniform sampler2D t, over; uniform vec2 px; uniform float mixIn; varying vec2 vUv; void main() { vec3 c = vec3(0.); for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) c += textureLod(t, vUv + vec2(x, y) * px, 0.).rgb * float((2 - abs(x)) * (2 - abs(y))); gl_FragColor = vec4(mix(textureLod(over, vUv, 0.).rgb, c / 16., mixIn), 1.); }`, { t: v(null), over: v(null), px: V2(), mixIn: v(.62) });

    // The lens. A spot out of focus becomes a disc, as wide as a thin lens would make it, its light spread evenly over it. Two layers, each half as fine as the picture, for what is
    // soft needs no more: what lies behind the sharp thing never bleeds onto it, and what stands close before it veils it, with an edge that dissolves. The samples turn from frame to
    // frame and are gathered with the frames.
    const LENS = `uniform vec3 lens; uniform float top;                    // in focus at (cm), blur of the farthest things (px), how much out of it still passes for sharp; and the most there is
      float blur(float z) { return min(max(0., abs(1. - lens.x / z) - lens.z) * lens.y, top); }`, optics = { lens: v(new THREE.Vector3()), top: v(64) }; this.optics = optics;
    // Four pixels to one, of one depth: the nearest of the four here, the farthest beside it, as on a chessboard whose squares change colour from frame to frame, so that along an edge both sides are kept.
    this.halve = quad(`${SPACE} uniform sampler2D t; uniform float turn; void main() { ivec2 p = ivec2(gl_FragCoord.xy) * 2, top = textureSize(t, 0) - 1; vec4 z; vec3 c[4];
      for (int i = 0; i < 4; i++) { ivec2 q = min(p + ivec2(i & 1, i >> 1), top); z[i] = deep(texelFetch(tDepth, q, 0).r); c[i] = min(texelFetch(t, q, 0).rgb, vec3(40.)); }
      float near = min(min(z.x, z.y), min(z.z, z.w)), far = max(max(z.x, z.y), max(z.z, z.w)), at = ((int(gl_FragCoord.x) + int(gl_FragCoord.y) + int(turn)) & 1) == 0 ? near : far; vec4 s = vec4(0.);
      for (int i = 0; i < 4; i++) { float k = (exp(-abs(z[i] - at) / at * 40.) + 1e-4) / (1. + dot(c[i], vec3(.3, .6, .1))); s += vec4(c[i], 1.) * k; }
      // along the edge of something nearer a pixel holds some of its light too, and spread out, a candle's would show as a pale smudge beside it: what is behind is taken from one pixel farther out
      if (at == far && near < far * .93) for (int i = 0; i < 4; i++) { ivec2 q = clamp(p + ivec2(i & 1, i >> 1) * 3 - 1, ivec2(0), top); float d = deep(texelFetch(tDepth, q, 0).r); if (abs(d - at) < at * .05) { vec3 e = min(texelFetch(t, q, 0).rgb, vec3(40.)); s += vec4(e, 1.) * 12. / (1. + dot(e, vec3(.3, .6, .1))); } }
      gl_FragColor = vec4(s.rgb / s.a, at); }`, { ...space, t: v(this.lit.texture), turn: v(0) });
    // how far the soft things close to the eye reach, for each eighth of the picture's pixels
    this.near = quad(`${LENS} uniform sampler2D t; void main() { ivec2 p = ivec2(gl_FragCoord.xy) * 4, end = textureSize(t, 0) - 1; float m = 0.; for (int i = 0; i < 16; i++) { float z = texelFetch(t, min(p + ivec2(i & 3, i >> 2), end), 0).a; if (z < lens.x) m = max(m, blur(z)); } gl_FragColor = vec4(m, 0., 0., 1.); }`, { ...optics, t: v(this.thin.texture) });
    this.spread = quad(`uniform sampler2D t; uniform ivec2 way; void main() { ivec2 p = ivec2(gl_FragCoord.xy), end = textureSize(t, 0) - 1; float m = 0.; for (int i = -8; i <= 8; i++) { float q = texelFetch(t, clamp(p + way * i, ivec2(0), end), 0).r; if (q + 11. > float(abs(i)) * 8.) m = max(m, q); } gl_FragColor = vec4(m, 0., 0., 1.); }`, { t: v(null), way: v(new THREE.Vector2()) });
    // Before a spot lies what is much softer than it and closer to the eye (front): that is spread by itself and laid over the rest. The rest is each spot spread as far as it is soft
    // itself; and where the spot is of what lies in front, what might be behind it, guessed from the nearest that is seen there.
    this.lens = quad(`${LENS}${NOISE} layout(location = 0) out vec4 oFar; layout(location = 1) out vec4 oNear; uniform sampler2D t, reach; uniform vec2 px; uniform float turn; in vec2 vUv; float close;
      float front(float z, float b) { return z < lens.x && close > .5 ? smoothstep(.15, .45, b / close) * smoothstep(.5, 2., b) : 0.; }
      void main() {
        vec4 me = textureLod(t, vUv, 0.); close = textureLod(reach, vUv, 0.).r; float z = me.a, own = blur(z), rot = 6.2831853 * grain(gl_FragCoord.xy, turn), mine = front(z, own); oFar = vec4(me.rgb, 1.); oNear = vec4(0.);
        if (own > .45) {
          float all1 = 1. / (own * own + .7); vec4 c = vec4(me.rgb, 1.) * all1 * (1.00001 - mine);
          for (int i = 1; i <= TAPS; i++) {
            float r = sqrt((float(i) - .5) / float(TAPS)) * own, a = float(i) * 2.3999632 + rot; vec4 s = textureLod(t, vUv + vec2(cos(a), sin(a)) * r * px, 0.); float b = blur(s.a), rest = 1.00001 - front(s.a, b), k;
            if (s.a > z * 1.05) { b = min(b, own * 1.25); k = mix(smoothstep(r - .9, r + .9, b) / (b * b + .7), exp(-10. * r / own) * all1, mine) * rest; } else k = smoothstep(r - .9, r + .9, b) / (b * b + .7) * min(rest, 1.00001 - mine);
            c += vec4(s.rgb, 1.) * k;
          }
          oFar = vec4(c.rgb / c.a, 1.);
        }
        if (close > .5) {
          vec4 c = vec4(me.rgb, 1.) * mine * .7 / max(own * own, 1.);
          for (int i = 1; i <= TAPS; i++) { float u = (float(i) - .5) / float(TAPS), r = pow(u, .7) * close, a = float(i) * 2.3999632 + rot; vec4 s = textureLod(t, vUv + vec2(cos(a), sin(a)) * r * px, 0.); float b = blur(s.a); c += vec4(s.rgb, 1.) * smoothstep(r - 1.5, r + 1.5, b) * front(s.a, b) / max(b * b, 1.) * 1.4 * close * close * pow(u, .4) / float(TAPS); }
          float over = min(1., c.a * 1.12); oNear = vec4(c.rgb / max(c.a, 1e-5) * over, over);
        }
      }`, { ...optics, t: v(this.thin.texture), reach: v(this.reach[0].texture), px: V2(), turn: v(0) }, { TAPS: q.lens }, THREE.GLSL3);
    this.focus = quad(`${SPACE}${LENS} uniform sampler2D t, thin, far, near, reach; uniform vec2 px, size; varying vec2 vUv;
      void main() {
        vec4 c = textureLod(t, vUv, 0.); float z = deep(textureLod(tDepth, vUv, 0.).r), own = blur(z), soft = smoothstep(.45, 1.5, own);
        if (soft > 0.) {                                                     // the four beside it that lie as deep as this spot
          vec2 at = vUv * size - .5, f = fract(at); ivec2 i = ivec2(floor(at)), top = ivec2(size) - 1; vec4 s = vec4(0.); float w = 1e-6;
          for (int k = 0; k < 4; k++) { ivec2 o = ivec2(k & 1, k >> 1), q = clamp(i + o, ivec2(0), top); float e = (o.x == 1 ? f.x : 1. - f.x) * (o.y == 1 ? f.y : 1. - f.y) + .02; e *= 1. / (.01 + abs(texelFetch(thin, q, 0).a - z) / z); s += texelFetch(far, q, 0) * e; w += e; }
          s /= w; c.rgb = mix(c.rgb, s.rgb, soft * s.a);
        }
        // (a glint is a spot or two that few of the lens's samples hit: its disc comes out speckled, and the specks dance. The softer it is, the wider they are shared out)
        vec4 n = vec4(0.); float close = textureLod(reach, vUv, 0.).r; if (close > .5) { float wide = max(1.7, close * .2); for (int k = 0; k < 12; k++) { float r = sqrt((float(k) + .5) / 12.) * wide, a = float(k) * 2.3999632; n += textureLod(near, vUv + vec2(cos(a), sin(a)) * r * px, 0.); } n /= 12.; } c.rgb = c.rgb * (1. - n.a) + n.rgb;
        gl_FragColor = c;
      }`, { ...space, ...optics, t: v(this.lit.texture), thin: v(this.thin.texture), far: v(this.soft.textures[0]), near: v(this.soft.textures[1]), reach: v(this.reach[1].texture), px: V2(), size: V2() });
    // The air through the same lens, each thing by its own distance: only what is out of focus comes here, and it has no edges to speak of, so that few samples from a coarser picture are smooth without a film.
    this.airHalve = quad(`${LENS} layout(location = 0) out vec4 oC; layout(location = 1) out vec4 oZ; uniform sampler2D t, tz; void main() { ivec2 p = ivec2(gl_FragCoord.xy) * 2, end = textureSize(t, 0) - 1; oC = vec4(0.); oZ = vec4(0.);
      for (int i = 0; i < 4; i++) { ivec2 q = min(p + ivec2(i & 1, i >> 1), end); vec4 c = texelFetch(t, q, 0), z = texelFetch(tz, q, 0); if (z.y < 1e-5) continue; float s = smoothstep(.6, 2., blur(z.x / z.y)) * .25; oC += min(c, vec4(40.)) * s; oZ += vec4(z.xy, 0., 0.) * s; } }`, { ...optics, t: v(this.air.textures[0]), tz: v(this.air.textures[1]) }, {}, THREE.GLSL3);
    this.airLens = quad(`${LENS} uniform sampler2D t, tz, thin, near; uniform vec2 px; varying vec2 vUv;
      void main() {
        vec2 a = textureLod(tz, vUv, 5.).xy; if (a.y < 1e-6) { gl_FragColor = vec4(0.); return; } vec2 here = textureLod(tz, vUv, 3.).xy; if (here.y > 1e-5) a = here;
        float reach = max(1.5, blur(a.x / a.y) * 1.2), at = textureLod(thin, vUv, 0.).a, own = blur(at) * 1.25, lod = max(0., log2(reach / sqrt(float(TAPS)) * .75)); vec4 c = vec4(0.);
        for (int i = 0; i < TAPS; i++) { float r = sqrt((float(i) + .5) / float(TAPS)) * reach, w = float(i) * 2.3999632; vec2 uv = vUv + vec2(cos(w), sin(w)) * r * px; vec4 s = textureLod(t, uv, lod); vec2 z = textureLod(tz, uv, lod).xy; if (z.y < 1e-6) continue; float q = z.x / z.y, b = max(blur(q), .7), e = (q > at * 1.01 ? min(b, own) : b) * 1.1; c += s * (1. - smoothstep(.35, 1., r / e)) / (b * b); }          // (a softer disc than the room's: hard ones, laid over one another, would make balls of the flames)
        // a flame is an orange thing; only where it is dense does it run full and look yellow. Spread thin it is orange again
        c *= reach * reach / float(TAPS) / .577; c.g = mix(c.g, min(c.g, c.r * (.34 + .55 * c.r / (c.r + .8))), smoothstep(1.5, 3., c.r / (c.b + 1e-4)));
        gl_FragColor = c * (1. - textureLod(near, vUv, 0.).a * step(lens.x, a.x / a.y));          // what is soft and closer still veils it
      }`, { ...optics, t: v(this.airThin.textures[0]), tz: v(this.airThin.textures[1]), thin: v(this.thin.texture), near: v(this.soft.textures[1]), px: V2() }, { TAPS: Math.max(22, Math.round(q.lens * .8)) });
    // The air over the film, first what is far, then what is close: steam before the fire is as soft as it is itself, and does not take turns with the flames behind it
    this.over = quad(`${LENS} uniform sampler2D t, air, airZ, soft, close, closeZ, closeSoft, near; uniform vec2 px; uniform float open, any; varying vec2 vUv;
      vec3 lay(vec3 under, sampler2D air, sampler2D airZ, sampler2D soft) {
        vec4 a = vec4(0.); vec2 z = vec2(0.);
        for (int k = 0; k < 4; k++) { vec2 q = vUv + (vec2(k & 1, k >> 1) - .5) * px; a += textureLod(air, q, 0.); z += textureLod(airZ, q, 0.).xy; } a = mix(textureLod(air, vUv, 0.), a * .25, .67); z += textureLod(airZ, vUv, 0.).xy;            // (where a log cuts a flame off, the cut is a pixel wide)
        if (z.y > 1e-5 && open > .5) a *= (1. - smoothstep(.6, 2., blur(z.x / z.y))) * (1. - textureLod(near, vUv, 0.).a * step(lens.x * .98, z.x / z.y)); vec3 o = under * (1. - min(a.a, 1.)) + a.rgb;
        if (open > .5) { vec4 s = vec4(0.); for (int k = 0; k < 4; k++) s += textureLod(soft, vUv + (vec2(k & 1, k >> 1) * 2. - 1.) * px, 0.) * .25; o = o * (1. - min(s.a, 1.)) + s.rgb; }
        return o;
      }
      void main() { vec3 o = lay(textureLod(t, vUv, 0.).rgb, air, airZ, soft); if (any > .5) o = lay(o, close, closeZ, closeSoft); gl_FragColor = vec4(o, 1.); }`,
      { ...optics, t: v(null), air: v(this.air.textures[0]), airZ: v(this.air.textures[1]), soft: v(this.airSoft.texture), close: v(this.close.textures[0]), closeZ: v(this.close.textures[1]), closeSoft: v(this.closeSoft.texture), near: v(this.soft.textures[1]), px: V2(), open: v(0), any: v(0) });

    // This frame and those before it. back: from where a spot is seen now to where it was seen then
    this.change = v(new THREE.Vector2(1, 1)); this.gather = quad(`${SPACE} uniform sampler2D now, then; uniform mat4 back; uniform vec2 px, shift; uniform sampler2D moves, left; uniform float fresh, most, spin, turned, wide; uniform vec4 disc; uniform vec3 axis; uniform vec2 change, stir; varying vec2 vUv;
      float top(vec3 c) { return max(c.r, max(c.g, c.b)); }
      vec3 less(vec3 c) { c = min(c, vec3(60.)); return c / (.35 + top(c)); } vec3 more(vec3 c) { return c * .35 / max(1. - top(c), 2e-3); }
      vec3 yc(vec3 c) { return vec3(dot(c, vec3(.25, .5, .25)), dot(c, vec3(.5, 0., -.5)), dot(c, vec3(-.25, .5, -.25))); } vec3 rgb(vec3 y) { float t = y.x - y.z; return vec3(t + y.y, y.x + y.z, t - y.y); }
      vec4 old(vec2 uv) {                                       // Catmull-Rom in five: read between the pixels a hundred times and still sharp
        vec2 size = 1. / px, at = uv * size, c = floor(at - .5) + .5, f = at - c, w0 = f * (-.5 + f * (1. - .5 * f)), w1 = 1. + f * f * (-2.5 + 1.5 * f), w2 = f * (.5 + f * (2. - 1.5 * f)), w3 = f * f * (-.5 + .5 * f), w = w1 + w2, a = (c - 1.) * px, b = (c + w2 / w) * px, d = (c + 2.) * px;
        vec4 s = textureLod(then, vec2(b.x, a.y), 0.) * w.x * w0.y + textureLod(then, vec2(a.x, b.y), 0.) * w0.x * w.y + textureLod(then, b, 0.) * w.x * w.y + textureLod(then, vec2(d.x, b.y), 0.) * w3.x * w.y + textureLod(then, vec2(b.x, d.y), 0.) * w.x * w3.y;
        float k = w.x * w0.y + w0.x * w.y + w.x * w.y + w3.x * w.y + w.x * w3.y; s /= k; return vec4(max(s.rgb, vec3(0.)), textureLod(then, uv, 0.).a);
      }
      void main() {
        vec3 sum = vec3(0.), m1 = vec3(0.), m2 = vec3(0.); float w = 0., d = 1.; vec2 at = vec2(0.);
        for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
          vec2 o = vec2(x, y); vec4 t = textureLod(now, vUv + o * px, 0.); vec3 c = yc(less(t.rgb)); m1 += c; m2 += c * c; vec2 r = o + shift / px; float k = exp(-NEAR * dot(r, r)); sum += c * k; w += k;            // (a picture of four samples to the pixel is soft by one already)
          float q = textureLod(tDepth, vUv + o * px, 0.).r; if (q < d) { d = q; at = o * px; }
        }
        sum /= w; m1 /= 9.; vec3 dev = sqrt(max(m2 / 9. - m1 * m1, vec3(0.)));
        vec2 here = vUv + at + shift; vec4 p = back * vec4(here * 2. - 1., d * 2. - 1., 1.); vec2 was = vUv + (p.xy / p.w * .5 + .5 - here);
        // Things on the deck go their own way: the arm swings, the record's label turns. Each is looked for where it was itself, or it would drag what it looked like behind it. gone: something moves here, or did a frame ago, or right beside
        float gone = 0., steady = 1.; vec3 e = place(vUv, deep(d)) - disc.xyz; float up = dot(e, axis), r = length(e - axis * up);
        if (stir.x > 0.) { vec3 m = textureLod(moves, vUv + at, 0.).xyz; if (m.z > .5) was = vUv + m.xy; }
        if (stir.x + stir.y > 0.) { for (int k = 0; k < 9; k++) { vec2 q = vUv + (k < 8 ? vec2(cos(float(k) * .7854), sin(float(k) * .7854)) * wide * px : vec2(0.)); gone = max(gone, max(textureLod(moves, q, 0.).z * stir.x, textureLod(left, q, 0.).z * stir.y)); } steady = 1. - stir.x * step(length(e), 34.); }        // (its shade and its reflection go with it)
        if (disc.w > 0. && up > -.4 && up < .25 && r < disc.w) {
          // the record: its print runs round, and only that; its edges, its shine and the rim under it stay where they are however fast it turns
          steady *= 1. - spin * step(r, disc.w - .6);
          if (r < 4.9 && turned != 0.) { vec3 k = e * cos(turned) + cross(axis, e) * sin(turned) + axis * up * (1. - cos(turned)) + disc.xyz; float z = -k.z; vec2 q = (k.xy / (z * proj.xy) - proj.zw + 1.) * .5 + shift; p = back * vec4(q * 2. - 1., (range.y - range.x * range.y / z) / (range.y - range.x) * 2. - 1., 1.); was = p.xy / p.w * .5 + .5 - shift; }
        }
        vec2 way = (was - vUv) / px;
        float n = 0.; vec3 c = sum;
        // The fire is brighter now than it was, or darker, and what it lights with it: each spot by its own share. What was gathered is brought to today's light first, or the room would follow the fire half a second late.
        float told = textureLod(now, vUv, 0.).a, brighter = told < change.x || told > change.y ? 1. : told, restless = smoothstep(1.5, 5., told);        // (five and more: a mirror with a fire in it, or coals)
        if (fresh < .5 && all(greaterThan(was, vec2(0.))) && all(lessThan(was, vec2(1.)))) {
          vec4 o = old(was); vec3 h = yc(less(o.rgb * brighter)), e = dev * 1.2 + .002, q = (h - m1) / e; float out_ = max(abs(q.x), max(abs(q.y), abs(q.z))), still = (1. - smoothstep(.02, .35, length(way))) * (1. - restless) * steady * (1. - gone);
          // What was here and is not among what is here now is gone; but when nothing moves, a rod as thin as a pixel comes and goes only by the way it is drawn. So it is let go within a few frames, not at once.
          if (out_ > 1.) h = mix(h, m1 + (h - m1) / out_, 1. - .82 * still);
          n = min(o.a, mix(most, 9., smoothstep(.2, 2., length(way)))); n *= 1. - .75 * smoothstep(1.5, 5., out_) * (1. - .9 * still);
          n = mix(n, min(n, 4.), max(restless, gone));
          c = mix(h, sum, 1. / (n + 1.));
        }
        gl_FragColor = vec4(more(rgb(c)), n + 1.);
      }`, { ...space, now: v(this.seen.texture), then: v(null), moves: v(null), left: v(null), stir: V2(), wide: v(1.5), turned: v(0), spin: v(0), disc: V4(), axis: v(new THREE.Vector3()), back: v(new THREE.Matrix4()), px: V2(), shift: v(this.shift), change: this.change, fresh: v(1), most: v(28) }, { NEAR: q.msaa ? '5.' : '2.2' });
  }

  setSize(w, h) {
    const s = this.q.scale; w = Math.max(8, Math.round(w * s)); h = Math.max(8, Math.round(h * s)); if (w === this.w && h === this.h) return; this.w = w; this.h = h; this.fresh = true;
    for (const t of [this.solid, this.open, this.lit, this.seen, this.air, this.close, this.whole, ...this.moves, ...this.film]) t.setSize(w, h);
    const a = Math.ceil(w / 2), b = Math.ceil(h / 2); for (const t of [this.thin, this.soft, this.airThin, this.airSoft, this.closeThin, this.closeSoft, ...this.ao]) t.setSize(a, b); this.reach.forEach((t) => t.setSize(Math.ceil(a / 4), Math.ceil(b / 4)));
    this.down.forEach((t, i) => t.setSize(Math.max(2, w >> (i + 1)), Math.max(2, h >> (i + 1)))); this.up.forEach((t, i) => t.setSize(this.down[i].width, this.down[i].height));
  }

  go(q, target, set) { const u = q.material.uniforms; for (const k in set) { if (Array.isArray(set[k])) u[k].value.set(...set[k]); else u[k].value = set[k]; } this.renderer.setRenderTarget(target); q.render(this.renderer); }

  // Before anything of a frame is drawn: the camera looks past the last one's aim by less than a pixel, never twice the same way in a row. The guest is drawn through it
  // too; run() straightens it again.
  aim(camera) {
    const P = camera.projectionMatrix.elements, { w, h } = this, i = this.count = this.count % 64 + 1, x = (halton(i, 2) - .5) / w, y = (halton(i, 3) - .5) / h;
    this.now.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse); this.shift.set(x, y); P[8] += 2 * x; P[9] += 2 * y; this.aimed = true;
  }

  // solid(), still(), air(), close(): draw what stands, what lies over it and stands as well (the panes), what moves, and what moves close by, into whatever is set. lens: { at: distance in focus, blur: of the farthest things, over the picture's height, slack: see the lens }
  // guest: { color, depth, shade, shadeTo, spin, disc, axis }: the deck's picture as it should show, premultiplied, its depth through the same camera and the shade in its own corners; how fast its record turns, and where; brighter: than a frame ago;
  // turned: how far since then; movers(): what else has moved on it, as a scene of its own, or nothing (see Movers in deck3d.js); clear(): the picture of what is clear, and how far away; soft: how far out of focus it is, over the picture's height
  run(camera, lens, { solid, still, air, close, guest }) {
    if (!this.aimed) this.aim(camera);
    const r = this.renderer, { w, h } = this, P = camera.projectionMatrix.elements, auto = r.autoClear, i = this.count, { x, y } = this.shift; this.aimed = false;
    this.space.range.value.set(camera.near, camera.far); this.space.proj.value.set(1 / P[0], 1 / P[5], P[8], P[9]);
    r.autoClear = false; r.setRenderTarget(this.solid); r.setClearColor(0x000000, 1); r.clear(); solid();
    if (guest) this.go(this.place, this.lit, { guest: guest.depth });                 // (the two share their depth; the colours of solid would not outlast a second pass)
    const a = this.ao[0], px = [1 / a.width, 1 / a.height];
    this.go(this.occlude, a, { px, turn: i }); this.go(this.even, this.ao[1], { t: a.texture, px }); this.go(this.fit, this.open, { size: [a.width, a.height] }); this.go(this.lay, this.lit, {});
    if (guest) this.settle.material.blendAlpha = guest.brighter || 1;
    if (guest) this.go(this.settle, this.lit, { guest: guest.depth, tGuest: guest.color, tShade: guest.shade, shadeTo: guest.shadeTo, px: [1 / w, 1 / h] });
    r.setRenderTarget(this.lit); still(); r.setClearColor(0x000000, 0);
    this.moves.reverse(); this.stir[1] = this.stir[0]; const movers = guest?.movers?.(this); this.stir[0] = movers ? movers.stir : 0; if (movers) { r.setRenderTarget(this.moves[0]); r.clearColor(); r.render(movers.scene, camera); }
    P[8] -= 2 * x; P[9] -= 2 * y; camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
    r.setRenderTarget(this.air); r.clearColor(); air(); const clear = guest?.clear?.(this), any = close || clear;
    if (any) { r.setRenderTarget(this.close); r.clearColor(); if (close) close(); if (clear) this.go(this.veil, this.close, { t: clear.texture, at: clear.at }); }
    const open = lens?.blur > .0003, one = [1 / w, 1 / h]; let picture = this.lit;
    if (open) {
      this.optics.lens.value.set(lens.at, lens.blur * h * .5, lens.slack || 0); this.optics.top.value = Math.min(64, .055 * h);
      this.go(this.halve, this.thin, { turn: i }); this.go(this.near, this.reach[1], {}); this.go(this.spread, this.reach[0], { t: this.reach[1].texture, way: [1, 0] }); this.go(this.spread, this.reach[1], { t: this.reach[0].texture, way: [0, 1] });
      this.go(this.lens, this.soft, { reach: this.reach[1].texture, px: one, turn: i }); this.go(this.focus, this.seen, { px: one, size: [this.thin.width, this.thin.height] }); picture = this.seen;
      for (const [from, thin, soft] of [[this.air, this.airThin, this.airSoft], [this.close, this.closeThin, this.closeSoft]].slice(0, any ? 2 : 1)) { this.go(this.airHalve, thin, { t: from.textures[0], tz: from.textures[1] }); this.go(this.airLens, soft, { t: thin.textures[0], tz: thin.textures[1], px: one }); }
    }
    this.film.reverse(); const back = this.gather.material.uniforms.back.value.copy(this.now).invert().premultiply(this.was);
    this.go(this.gather, this.film[0], { now: picture.texture, then: this.film[1].texture, back, px: [1 / w, 1 / h], fresh: this.fresh ? 1 : 0, moves: this.moves[0].texture, left: this.moves[1].texture, stir: this.stir, wide: 1.5 + (guest?.soft || 0) * h * .5, turned: guest?.turned || 0, spin: guest?.spin || 0, disc: guest?.disc || [0, 0, 0, 0], axis: guest?.axis || [0, 1, 0] }); this.was.copy(this.now); this.fresh = false;
    this.go(this.over, this.whole, { t: this.film[0].texture, px: one, open: open ? 1 : 0, any: any ? 1 : 0 });
    let from = this.whole; this.down.forEach((t, k) => { this.go(this.shrink, t, { t: from.texture, px: [1 / from.width, 1 / from.height], first: k ? 0 : 1 }); from = t; });
    for (let k = this.up.length - 1; k >= 0; k--) { this.go(this.grow, this.up[k], { t: from.texture, over: this.down[k].texture, px: [1 / from.width, 1 / from.height] }); from = this.up[k]; }
    this.picture = this.whole.texture; this.bloom = from.texture; this.depth = this.solid.depthTexture; r.autoClear = auto;
  }

  // How far it is to what lies at x, y (0..1 across the picture): asked for now, known a few frames later without holding the page up. The nearest thing that takes up a good part of the
  // spot counts, as a camera's own focus has it.
  gauge(x, y, size = .07) {
    if (this.gauging || this.fresh) return; this.gauging = true;                // (nothing to measure before the first frame at this size; and to ask would give the depth its place in memory at the size it had before)
    const b = this.bytes ||= new Uint8Array(100), t = this.gauges; this.go(this.probe, t, { spot: [x, y], wide: [size * this.h / this.w, size] });
    this.renderer.readRenderTargetPixelsAsync(t, 0, 0, 5, 5, b).then(() => { const z = []; for (let i = 0; i < 100; i += 4) z.push((b[i] / 255 + b[i + 1] / 65025 + b[i + 2] / 16581375) * 4096); z.sort((p, q) => p - q); this.away = z[7]; }).catch(() => {}).finally(() => { this.gauging = false; });
  }

  dispose() {
    this.gauges.dispose();
    for (const t of [this.solid, this.open, this.lit, this.air, this.close, this.closeThin, this.closeSoft, ...this.moves, ...this.ao, this.thin, ...this.reach, this.soft, this.airThin, this.airSoft, this.seen, ...this.film, this.whole, ...this.down, ...this.up]) t.dispose();
    for (const q of this.passes) { q.material.dispose(); q.dispose(); }
  }
  get passes() { return [this.place, this.settle, this.veil, this.probe, this.occlude, this.even, this.fit, this.lay, this.halve, this.near, this.spread, this.lens, this.focus, this.airHalve, this.airLens, this.over, this.shrink, this.grow, this.gather]; }
}
