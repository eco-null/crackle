// How the fireside room gets from light to picture: the shade in its corners, the lens, the smoothing over time, the glow
// round bright things, and the curve of the film. The deck is a guest: it is drawn by itself, as the page draws it in every room, and
// takes its place here among the things of the room, so that one lens sees both, the wood darkens under it and candle steam drifts before it.
// (On the lightest tier it is laid over the finished room instead.)
//
//   solid   what stands still, once per frame, shifted by a part of a pixel each time; its distance in alpha. The guest gives only its depth
//   ao      how open each spot is (GTAO), half as fine
//   lit     both together, and over them what glows and floats: flames, candles, sparks, snow, dust; alpha: 1 stays, 0 is there for this one frame (a spark)
//   seen    through the lens: each spot spread as far as it is out of focus
//   film    the frames before it, moved to where they would be seen from now, and this one added
//
// The shifted frames are gathered as they will look, not as raw light: a lamp's edge before a dark wall is then as smooth as any.

import * as THREE from 'three';
import { FullScreenQuad } from 'three/addons/postprocessing/Pass.js';
import { CURVE } from './film.js';

const quad = (frag, uniforms, defines = {}) => new FullScreenQuad(new THREE.ShaderMaterial({ uniforms, defines, fragmentShader: frag, depthTest: false, depthWrite: false, toneMapped: false,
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
    this.small = rt(); this.seen = rt(); this.film = [rt(), rt()];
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
    Object.assign(this.settle.material, { depthTest: true, blending: THREE.CustomBlending, blendSrc: THREE.SrcAlphaFactor, blendDst: THREE.OneMinusSrcAlphaFactor, blendSrcAlpha: THREE.ZeroFactor, blendDstAlpha: THREE.OneFactor });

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

    // The shade is laid on the light, browner than grey because the corner's own walls throw it to and fro; what is bright already is lit straight and hardly minds.
    this.lay = quad(`uniform sampler2D t, ao; uniform vec2 size; uniform float strength; varying vec2 vUv;
      void main() {
        vec4 c = textureLod(t, vUv, 0.); float z = c.a; vec2 at = vUv * size - .5, f = fract(at); ivec2 i = ivec2(floor(at)), top = ivec2(size) - 1; float s = 0., w = 0.;
        for (int k = 0; k < 4; k++) { ivec2 o = ivec2(k & 1, k >> 1); vec2 q = texelFetch(ao, clamp(i + o, ivec2(0), top), 0).rg; float e = (o.x == 1 ? f.x : 1. - f.x) * (o.y == 1 ? f.y : 1. - f.y) + .02; e *= 1. / (.02 + abs(q.g - z) / z); s += q.r * e; w += e; }
        float a = pow(s / w, strength), l = dot(c.rgb, vec3(.2126, .7152, .0722)); a = mix(a, 1., smoothstep(.35, 1.6, l) * .85);
        vec3 k = clamp(c.rgb / max(max(c.r, max(c.g, c.b)), 1e-4), 0., 1.) * .45; k = max(vec3(a), ((a * (2.0404 * k - .3324) + (.6417 - 4.7951 * k)) * a + (2.7552 * k + .6903)) * a);
        gl_FragColor = vec4(c.rgb * k, 1.);
      }`, { t: v(this.solid.texture), ao: v(this.ao[1].texture), size: V2(), strength: v(1.25) });

    // thirteen taps on the way down, a tent of nine on the way up (after Jimenez): no flicker from the small bright things in a fire
    this.shrink = quad(`uniform sampler2D t; uniform vec2 px; uniform float first; varying vec2 vUv; vec3 s(float x, float y) { vec3 c = textureLod(t, vUv + vec2(x, y) * px, 0.).rgb; return first > .5 ? min(c, vec3(40.)) : c; }
      vec3 q(vec3 a, vec3 b, vec3 c, vec3 d) { if (first < .5) return (a + b + c + d) * .25; vec4 w = 1. / (1. + vec4(dot(a, vec3(.3, .6, .1)), dot(b, vec3(.3, .6, .1)), dot(c, vec3(.3, .6, .1)), dot(d, vec3(.3, .6, .1)))); return (a * w.x + b * w.y + c * w.z + d * w.w) / dot(w, vec4(1.)); }
      void main() { vec3 a = s(-2., -2.), b = s(0., -2.), c = s(2., -2.), d = s(-2., 0.), e = s(0., 0.), f = s(2., 0.), g = s(-2., 2.), h = s(0., 2.), i = s(2., 2.);
        gl_FragColor = vec4(q(s(-1., -1.), s(1., -1.), s(-1., 1.), s(1., 1.)) * .5 + (q(a, b, d, e) + q(b, c, e, f) + q(d, e, g, h) + q(e, f, h, i)) * .125, 1.); }`, { t: v(null), px: V2(), first: v(0) });
    this.grow = quad(`uniform sampler2D t, over; uniform vec2 px; uniform float mixIn; varying vec2 vUv; void main() { vec3 c = vec3(0.); for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) c += textureLod(t, vUv + vec2(x, y) * px, 0.).rgb * float((2 - abs(x)) * (2 - abs(y))); gl_FragColor = vec4(mix(textureLod(over, vUv, 0.).rgb, c / 16., mixIn), 1.); }`, { t: v(null), over: v(null), px: V2(), mixIn: v(.62) });

    // The lens. A spot out of focus becomes a disc, as wide as a thin lens would make it, its light spread evenly over it: so what lies behind the
    // sharp thing never bleeds onto it, what stands close before it does veil it, and a small bright light opens into a round one. The samples turn
    // from frame to frame and are gathered with the frames.
    this.lens = quad(`${SPACE}${NOISE} uniform sampler2D t, small; uniform vec2 px; uniform vec3 lens; uniform float turn; varying vec2 vUv;           // in focus at (cm), blur of the farthest things (px), and how much out of it still passes for sharp
      float blur(float z) { return min(max(0., abs(1. - lens.x / z) - lens.z) * lens.y, TOP); }
      void main() {
        float z = deep(textureLod(tDepth, vUv, 0.).r), own = blur(z), reach = own;
        // something nearer and softer beside this spot spreads over it
        for (int i = 0; i < 8; i++) { float a = float(i) * .7853982 + .39, d = i % 2 == 0 ? .45 : .95; float q = deep(textureLod(tDepth, vUv + vec2(cos(a), sin(a)) * d * lens.y * .55 * px, 0.).r); if (q < z) reach = max(reach, blur(q)); }
        vec4 c = textureLod(t, vUv, 0.); float stays = c.a; c.a = 1.; if (reach < .6) { gl_FragColor = vec4(c.rgb, stays); return; }
        c *= 1. / (own * own + .7); float rot = 6.2831853 * grain(gl_FragCoord.xy, turn), step = reach / sqrt(float(TAPS)), soft = smoothstep(1.4, 3.2, step);
        for (int i = 1; i <= TAPS; i++) {
          float r = sqrt((float(i) - .5) / float(TAPS)) * reach, a = float(i) * 2.3999632 + rot; vec2 at = vUv + vec2(cos(a), sin(a)) * r * px; float q = deep(textureLod(tDepth, at, 0.).r), b = blur(q); if (q > z) b = min(b, own * 1.25);
          float k = smoothstep(r - .9, r + .9, b) / (b * b + .7); vec4 t0 = textureLod(t, at, 0.); vec3 s = mix(t0.rgb, textureLod(small, at, 0.).rgb, soft); c += vec4(min(s, vec3(30.)), 1.) * k; if (k > .001) stays = min(stays, t0.a);
        }
        gl_FragColor = vec4(c.rgb / c.a, stays);
      }`, { ...space, t: v(this.lit.texture), small: v(this.small.texture), px: V2(), lens: v(new THREE.Vector3()), turn: v(0) }, { TAPS: q.lens, TOP: '64.' });

    // This frame and those before it. back: from where a spot is seen now to where it was seen then
    this.gather = quad(`${SPACE} uniform sampler2D now, then; uniform mat4 back; uniform vec2 px, shift; uniform float fresh, most, spin; uniform vec4 disc; uniform vec3 axis; varying vec2 vUv;
      float top(vec3 c) { return max(c.r, max(c.g, c.b)); }
      vec3 less(vec3 c) { c = min(c, vec3(60.)); return c / (.35 + top(c)); } vec3 more(vec3 c) { return c * .35 / max(1. - top(c), 2e-3); }
      vec3 yc(vec3 c) { return vec3(dot(c, vec3(.25, .5, .25)), dot(c, vec3(.5, 0., -.5)), dot(c, vec3(-.25, .5, -.25))); } vec3 rgb(vec3 y) { float t = y.x - y.z; return vec3(t + y.y, y.x + y.z, t - y.y); }
      vec4 old(vec2 uv) {                                       // Catmull-Rom in five: read between the pixels a hundred times and still sharp
        vec2 size = 1. / px, at = uv * size, c = floor(at - .5) + .5, f = at - c, w0 = f * (-.5 + f * (1. - .5 * f)), w1 = 1. + f * f * (-2.5 + 1.5 * f), w2 = f * (.5 + f * (2. - 1.5 * f)), w3 = f * f * (-.5 + .5 * f), w = w1 + w2, a = (c - 1.) * px, b = (c + w2 / w) * px, d = (c + 2.) * px;
        vec4 s = textureLod(then, vec2(b.x, a.y), 0.) * w.x * w0.y + textureLod(then, vec2(a.x, b.y), 0.) * w0.x * w.y + textureLod(then, b, 0.) * w.x * w.y + textureLod(then, vec2(d.x, b.y), 0.) * w3.x * w.y + textureLod(then, vec2(b.x, d.y), 0.) * w.x * w3.y;
        float k = w.x * w0.y + w0.x * w.y + w.x * w.y + w3.x * w.y + w.x * w3.y; s /= k; return vec4(max(s.rgb, vec3(0.)), textureLod(then, uv, 0.).a);
      }
      void main() {
        vec3 sum = vec3(0.), m1 = vec3(0.), m2 = vec3(0.); float w = 0., d = 1., stays = 1.; vec2 at = vec2(0.);
        for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
          vec2 o = vec2(x, y); vec4 t = textureLod(now, vUv + o * px, 0.); vec3 c = yc(less(t.rgb)); stays = min(stays, t.a); m1 += c; m2 += c * c; vec2 r = o + shift / px; float k = exp(-NEAR * dot(r, r)); sum += c * k; w += k;            // (a picture of four samples to the pixel is soft by one already)
          float q = textureLod(tDepth, vUv + o * px, 0.).r; if (q < d) { d = q; at = o * px; }
        }
        sum /= w; m1 /= 9.; vec3 dev = sqrt(max(m2 / 9. - m1 * m1, vec3(0.)));
        vec2 here = vUv + at + shift; vec4 p = back * vec4(here * 2. - 1., d * 2. - 1., 1.); vec2 was = vUv + (p.xy / p.w * .5 + .5 - here), way = (was - vUv) / px;
        float n = 0.; vec3 c = sum;
        if (fresh < .5 && all(greaterThan(was, vec2(0.))) && all(lessThan(was, vec2(1.)))) {
          vec4 o = old(was); vec3 h = yc(less(o.rgb)), e = dev * 1.2 + .002, q = (h - m1) / e; float out_ = max(abs(q.x), max(abs(q.y), abs(q.z))), still = 1. - smoothstep(.02, .35, length(way));
          // the record: its print runs round, and only that; its edges, its shine and the rim under it stay where they are however fast it turns
          float label = 0.; if (spin > 0.) { vec3 e = place(vUv, deep(d)) - disc.xyz; float up = dot(e, axis), r = length(e - axis * up); if (up > -.4 && up < .25 && r < disc.w) { still *= 1. - spin * step(r, disc.w - .6); label = spin * step(r, 4.7); } }
          // What was here and is not among what is here now is gone; but when nothing moves, a rod as thin as a pixel comes and goes only by the way it is drawn. So it is let go within a few frames, not at once.
          if (out_ > 1.) h = mix(h, m1 + (h - m1) / out_, 1. - .82 * still);
          n = min(o.a, mix(most, 9., smoothstep(.2, 2., length(way)))); n *= 1. - .75 * smoothstep(1.5, 5., out_) * (1. - .9 * still);
          n *= 1. - .6 * label;
          n *= max(stays, 0.);          // a spark is somewhere else in the next frame: averaged with what was here before, nothing would be left of it
          c = mix(h, sum, 1. / (n + 1.));
        }
        gl_FragColor = vec4(more(rgb(c)), n + 1.);
      }`, { ...space, now: v(this.seen.texture), then: v(null), spin: v(0), disc: V4(), axis: v(new THREE.Vector3()), back: v(new THREE.Matrix4()), px: V2(), shift: v(this.shift), fresh: v(1), most: v(28) }, { NEAR: q.msaa ? '5.' : '2.2' });
  }

  setSize(w, h) {
    const s = this.q.scale; w = Math.max(8, Math.round(w * s)); h = Math.max(8, Math.round(h * s)); if (w === this.w && h === this.h) return; this.w = w; this.h = h; this.fresh = true;
    for (const t of [this.solid, this.lit, this.seen, ...this.film]) t.setSize(w, h);
    const a = Math.ceil(w / 2), b = Math.ceil(h / 2); this.small.setSize(a, b); this.ao.forEach((t) => t.setSize(a, b));
    this.down.forEach((t, i) => t.setSize(Math.max(2, w >> (i + 1)), Math.max(2, h >> (i + 1)))); this.up.forEach((t, i) => t.setSize(this.down[i].width, this.down[i].height));
  }

  go(q, target, set) { const u = q.material.uniforms; for (const k in set) { if (Array.isArray(set[k])) u[k].value.set(...set[k]); else u[k].value = set[k]; } this.renderer.setRenderTarget(target); q.render(this.renderer); }

  // Before anything of a frame is drawn: the camera looks past the last one's aim by less than a pixel, never twice the same way in a row. The guest is drawn through it
  // too; run() straightens it again.
  aim(camera) {
    const P = camera.projectionMatrix.elements, { w, h } = this, i = this.count = this.count % 64 + 1, x = (halton(i, 2) - .5) / w, y = (halton(i, 3) - .5) / h;
    this.now.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse); this.shift.set(x, y); P[8] += 2 * x; P[9] += 2 * y; this.aimed = true;
  }

  // solid(), air(): draw the one and the other into whatever is set. lens: { at: distance in focus, blur: of the farthest things, over the picture's height, slack: see the lens }
  // guest: { color, depth, shade, shadeTo, spin, disc, axis }: the deck's picture as it should show, premultiplied, its depth through the same camera and the shade in its own corners; how fast its record turns, and where
  run(camera, lens, { solid, air, guest }) {
    if (!this.aimed) this.aim(camera);
    const r = this.renderer, { w, h } = this, P = camera.projectionMatrix.elements, auto = r.autoClear, i = this.count, { x, y } = this.shift; this.aimed = false;
    this.space.range.value.set(camera.near, camera.far); this.space.proj.value.set(1 / P[0], 1 / P[5], P[8], P[9]);
    r.autoClear = false; r.setRenderTarget(this.solid); r.setClearColor(0x000000, 1); r.clear(); solid();
    if (guest) this.go(this.place, this.lit, { guest: guest.depth });                 // (the two share their depth; the colours of solid would not outlast a second pass)
    const a = this.ao[0], px = [1 / a.width, 1 / a.height];
    this.go(this.occlude, a, { px, turn: i }); this.go(this.even, this.ao[1], { t: a.texture, px }); this.go(this.lay, this.lit, { size: [a.width, a.height] });
    if (guest) this.go(this.settle, this.lit, { guest: guest.depth, tGuest: guest.color, tShade: guest.shade, shadeTo: guest.shadeTo, px: [1 / w, 1 / h] });
    r.setRenderTarget(this.lit); air(); P[8] -= 2 * x; P[9] -= 2 * y;
    let picture = this.lit;
    if (lens?.blur > .0003) { this.go(this.shrink, this.small, { t: this.lit.texture, px: [1 / w, 1 / h], first: 1 }); this.go(this.lens, this.seen, { px: [1 / w, 1 / h], lens: [lens.at, lens.blur * h * .5, lens.slack || 0], turn: i }); picture = this.seen; }
    this.film.reverse(); const back = this.gather.material.uniforms.back.value.copy(this.now).invert().premultiply(this.was);
    this.go(this.gather, this.film[0], { now: picture.texture, then: this.film[1].texture, back, px: [1 / w, 1 / h], fresh: this.fresh ? 1 : 0, spin: guest?.spin || 0, disc: guest?.disc || [0, 0, 0, 0], axis: guest?.axis || [0, 1, 0] }); this.was.copy(this.now); this.fresh = false;
    let from = this.film[0]; this.down.forEach((t, k) => { this.go(this.shrink, t, { t: from.texture, px: [1 / from.width, 1 / from.height], first: k ? 0 : 1 }); from = t; });
    for (let k = this.up.length - 1; k >= 0; k--) { this.go(this.grow, this.up[k], { t: from.texture, over: this.down[k].texture, px: [1 / from.width, 1 / from.height] }); from = this.up[k]; }
    this.picture = this.film[0].texture; this.bloom = from.texture; this.depth = this.solid.depthTexture; r.autoClear = auto;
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
    for (const t of [this.solid, this.lit, ...this.ao, this.small, this.seen, ...this.film, ...this.down, ...this.up]) t.dispose();
    for (const q of this.passes) { q.material.dispose(); q.dispose(); }
  }
  get passes() { return [this.place, this.settle, this.probe, this.occlude, this.even, this.lay, this.shrink, this.grow, this.lens, this.gather]; }
}
