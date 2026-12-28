// What hangs in the air of the fireside room and lies beyond its windows: the wood at dusk, the snow falling before it, what
// the panes mirror of the room, dust in the lamplight, steam over the tea. Metres, as in room.js.

import * as THREE from 'three';

const v = (x) => ({ value: x });
const QUAD = 'varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }';
const OUT = 'layout(location = 0) out vec4 outColor; layout(location = 1) out vec4 outFar; ';          // its light, and how far away it is (see lens.js)
const light = { transparent: true, depthWrite: false, toneMapped: false, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor };
// middle of the glass, its width and height, and which way it looks out
const WINDOWS = [{ at: [.1, 1.49, -4.47], w: 1.44, h: 1.74, turn: 0 }, { at: [-5.27, 1.58, -1.5], w: 2.1, h: 1.56, turn: Math.PI / 2 }];
const rnd = (() => { let s = 7; return () => (s = Math.imul(s ^ (s >>> 15), 0x2c1b3c6d) + 0x9e3779b9 | 0, ((s ^ (s >>> 13)) >>> 0) / 4294967296); })();

export class Air {
  constructor({ maps, quality, head }) {
    this.group = new THREE.Group(); this.back = new THREE.Group(); this.glass = new THREE.Group(); this.floats = new THREE.Group(); this.group.add(this.back, this.glass, this.floats);           // what stands beyond the windows, the panes, and what moves: three passes (see lens.js)
    this.u = { uTime: v(0), uDusk: v(1), uFire: v(1), uLamps: v(1), uEye: v(new THREE.Vector3()), uLines: v(900), shine: v(null) }; this.own = [];
    const keep = (x) => { this.own.push(x); return x; };
    // the wood outside, a picture on a wall eight metres off
    const far = keep(new THREE.ShaderMaterial({ uniforms: { map: v(maps.outside), uDusk: this.u.uDusk }, vertexShader: QUAD, fragmentShader: 'uniform sampler2D map; uniform float uDusk; varying vec2 vUv; void main() { vec3 c = texture2D(map, vec2(vUv.x, 1. - vUv.y)).rgb; gl_FragColor = vec4(c * uDusk, 1.); }', toneMapped: false, side: THREE.DoubleSide }));
    const wall = keep(new THREE.PlaneGeometry(13.5, 8.44));
    this.far = WINDOWS.map((w, i) => { const m = new THREE.Mesh(wall, far), d = 7.6; m.rotation.y = w.turn; m.position.set(...w.at).add(new THREE.Vector3(-Math.sin(w.turn), 0, -Math.cos(w.turn)).multiplyScalar(d)); m.position.y = 2.15; if (i) m.scale.x = -1; this.back.add(m); return m; });
    // the snow: every flake has its own size, pace and sway, and comes round again
    const n = quality.size < 1 ? 260 : 620, box = [3.6, 4.6, 5.2], seed = new Float32Array(n * 4), pos = new Float32Array(n * 3); for (let i = 0; i < n * 4; i++) seed[i] = rnd(); for (let i = 0; i < n * 3; i++) pos[i] = rnd();
    const flakes = keep(new THREE.BufferGeometry()); flakes.setAttribute('position', new THREE.BufferAttribute(pos, 3)); flakes.setAttribute('seed', new THREE.BufferAttribute(seed, 4)); flakes.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 9);
    const snow = keep(new THREE.ShaderMaterial({ uniforms: { uTime: this.u.uTime, uLines: this.u.uLines }, ...light, vertexShader: `attribute vec4 seed; uniform float uTime, uLines; varying float vA, vNear;
      void main() { vec3 box = vec3(${box.map((b) => b.toFixed(2))}); float t = uTime; vec3 p = position * box; p.y -= t * (.42 + .4 * seed.x); p.x += t * .11 + .16 * sin(t * (.5 + seed.y) + seed.z * 6.28); p.z += .14 * cos(t * (.4 + seed.z) + seed.w * 6.28);
        p = mod(p, box); vec3 e = min(p, box - p); vA = smoothstep(0., .3, e.x) * smoothstep(0., .3, e.y); p -= vec3(box.x * .5, box.y * .45, box.z + .12); vNear = exp(p.z * .9);
        vec4 m = modelViewMatrix * vec4(p, 1.); gl_Position = projectionMatrix * m; float px = (.006 + .009 * seed.w * seed.w) * 100. * projectionMatrix[1][1] * uLines / -m.z; gl_PointSize = max(1.6, px); vA *= min(1., px / 1.6) * .85; }`,
      glslVersion: THREE.GLSL3, fragmentShader: OUT + 'varying float vA, vNear; void main() { float d = length(gl_PointCoord - .5) * 2., a = smoothstep(1., .25, d) * vA; outColor = vec4((vec3(.17, .25, .42) + vec3(.40, .22, .09) * vNear) * a, a); outFar = vec4(a / gl_FragCoord.w, a, 0., 0.); }' }));
    this.snow = WINDOWS.map((w) => { const p = new THREE.Points(flakes, snow); p.position.set(...w.at); p.rotation.y = w.turn; p.renderOrder = 1; this.floats.add(p); return p; });
    // the glass
    this.panes = WINDOWS.map((w) => {
      const g = keep(new THREE.PlaneGeometry(w.w - .1, w.h - .1)); g.rotateY(w.turn); g.translate(...w.at);
      const m = new THREE.Mesh(g, this.pane ||= keep(new THREE.ShaderMaterial({ uniforms: this.u, ...light, side: THREE.DoubleSide, vertexShader: 'varying vec3 vP, vN; void main() { vP = position; vN = normal; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }',
        fragmentShader: `varying vec3 vP, vN; uniform vec3 uEye; uniform samplerCube shine; uniform float uFire, uLamps;
          void main() { vec3 V = normalize(uEye - vP), n = normalize(vN); float c = max(0., dot(n, V)); if (c <= 0.) discard; vec3 r = reflect(-V, n);
            // old glass is never quite flat
            r = normalize(r + vec3(sin(vP.y * 7. + vP.x * 3.), sin(vP.x * 5. + vP.y * 2. + vP.z * 5.), 0.) * .006);
            vec3 t = (mix(vec3(-5., 0., -4.2), vec3(2., 2.9, 2.4), step(0., r)) - vP) / (r + 1e-5), way = vP + r * max(.05, min(t.x, min(t.y, t.z))) - vec3(-1.7, 1.25, -1.1); float f = .04 + .96 * pow(1. - c, 5.); f = 2. * f / (1. + f); vec4 g = textureLod(shine, way, .5);
            gl_FragColor = vec4((g.rgb * uLamps + vec3(1., .43, .125) * 1.89 * g.a * uFire) * f, f); }` }))); m.renderOrder = 3; this.glass.add(m); return m;
    });
    // steam over a cup: a thin sheet that always faces the eye, torn by rising noise
    this.steam = (head.steam || []).map(([x, y, z], i) => {
      const m = new THREE.Mesh(this.sheet ||= keep(new THREE.PlaneGeometry(.13, .24).translate(0, .12, 0)), keep(new THREE.ShaderMaterial({ uniforms: { uTime: this.u.uTime, uAt: v(i * 7.3) }, ...light, glslVersion: THREE.GLSL3, vertexShader: QUAD, fragmentShader: `${OUT}varying vec2 vUv; uniform float uTime, uAt;
        float h(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.547); } float n(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f); return mix(mix(h(i), h(i + vec2(1., 0.)), f.x), mix(h(i + vec2(0., 1.)), h(i + 1.), f.x), f.y); }
        float f(vec2 p) { return n(p) * .55 + n(p * 2.1 + 3.7) * .29 + n(p * 4.3 + 9.1) * .16; }
        void main() {
          // thin threads that rise, waver and part, not a cloud: where a slow field crosses its middle
          float t = uTime * .5 + uAt; vec2 p = vUv; float s = p.y; p.x += (f(vec2(s * 1.7 - t * .7, uAt)) - .5) * (.12 + .62 * s) + (n(vec2(s * 5. - t * 1.9, uAt + 4.)) - .5) * .10 * s;
          float w = mix(.13, .36, s), body = smoothstep(w, 0., abs(p.x - .5)); vec2 q = vec2(p.x * 3.4, s * 1.5 - t * .8); q += (vec2(f(q * 1.3 + 7.), f(q * 1.3 + 31.)) - .5) * .9;
          float thread = pow(1. - min(1., abs(f(q) - .5) * 5.), 3.), veil = f(q * 1.8 + 13.); float a = body * (thread * .055 + smoothstep(.42, .8, veil) * .035) * smoothstep(0., .10, s) * pow(1. - s, 1.3);
          outColor = vec4(vec3(.50, .40, .30) * a, a * .6); outFar = vec4(a / gl_FragCoord.w, a, 0., 0.); }` })));
      m.position.set(x, z, -y); m.renderOrder = 8; this.floats.add(m); return m;
    });
    // what the fire looks like to the probe: the mouth of the hearth, glowing
    this.mouth = new THREE.Mesh(keep(new THREE.PlaneGeometry(.62, .42)), keep(new THREE.MeshBasicMaterial({ color: new THREE.Color(9, 3.6, .9), toneMapped: false, side: THREE.DoubleSide }))); this.mouth.position.set(-2.4, .62, -3.93); this.mouth.visible = false; this.group.add(this.mouth);
  }

  // while the room's reflections are taken: only what shines by itself
  taking(lamps, fire, on = true) { this.u.uDusk.value = lamps * this.dusk; this.mouth.visible = on && fire > 0; for (const o of [...this.snow, ...this.panes, ...this.steam]) o.visible = !on; }
  dusk = .5;

  update(dt, eye, room) {
    this.u.uTime.value += dt; this.u.uEye.value.copy(eye); this.u.uFire.value = room.u.uFire.value; this.u.uLamps.value = room.u.uLamps.value; this.u.shine.value = room.u.shine.value; this.u.uLines.value = room.post.h || 900;
    for (const s of this.steam) s.rotation.y = Math.atan2(eye.x - s.position.x, eye.z - s.position.z);
  }
  dispose() { for (const x of this.own) x.dispose(); this.group.removeFromParent(); }
}
