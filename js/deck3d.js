// 3D turntable rendered with three.js. Real-world scale in centimetres: 45×35 cm plinth,
// 12" record (30.5 cm) with a 10 cm label, 23 cm tonearm. Physically based materials,
// a soft studio environment for reflections, one warm key light with soft shadows.
//
// The record surface is generated data, not a photo: a tangential anisotropy map makes the
// grooves throw the two radial highlight wedges a real record shows under a lamp, and roughness
// and normal maps carry track gaps, lead-in, run-out and the rolled edge.

import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { RGBELoader } from 'three/addons/loaders/RGBELoader.js';
import { GTAOPass } from 'three/addons/postprocessing/GTAOPass.js';
import { FullScreenQuad } from 'three/addons/postprocessing/Pass.js';
import { mergeGeometries, toCreasedNormals } from 'three/addons/utils/BufferGeometryUtils.js';

// CC0 assets from Poly Haven, loaded from its CDN (CORS enabled). The deck renders with the
// built-in reflection room and photo textures until they arrive.
const PH = 'https://dl.polyhaven.org/file/ph-assets';
const HDRI = `${PH}/HDRIs/hdr/1k/brown_photostudio_02_1k.hdr`;
const pbrUrls = (id, res = '2k') => ({
  map: `${PH}/Textures/jpg/${res}/${id}/${id}_diff_${res}.jpg`,
  normal: `${PH}/Textures/jpg/${res}/${id}/${id}_nor_gl_${res}.jpg`,
  rough: `${PH}/Textures/jpg/${res}/${id}/${id}_rough_${res}.jpg`,
});
import { asset, METALS, TABLES } from './materials.js';
import { CURVE, EXPOSURE } from './hearth/film.js';

const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');

// ---------- quality ----------
// Specular antialiasing for normal- and bump-mapped surfaces (Tokuyoshi & Kaplanyan): where the normal
// turns faster than a pixel can show (record grooves, brushed and knurled metal, wood grain seen
// small), that variation becomes roughness instead of sparkle and crawling highlights.
THREE.ShaderChunk.normal_fragment_maps += `
#if defined( STANDARD ) && ( defined( USE_NORMALMAP ) || defined( USE_BUMPMAP ) )
{
  vec3 dndu = dFdx( normal ), dndv = dFdy( normal );
  float k2 = min( .5 * ( dot( dndu, dndu ) + dot( dndv, dndv ) ), .18 );
  roughnessFactor = sqrt( clamp( roughnessFactor * roughnessFactor + k2, 0., 1. ) );
}
#endif
`;

// three works out a lamp's full reflection for every point, also where its cone does not reach or a shadow lies, and
// multiplies it by nothing: about a millisecond of every frame on a small GPU.
THREE.ShaderChunk.lights_fragment_begin = THREE.ShaderChunk.lights_fragment_begin
  .replaceAll('RE_Direct( directLight,', 'if ( directLight.color.r + directLight.color.g + directLight.color.b > 1e-4 ) RE_Direct( directLight,');

// Seen edge on, a clear coat hides what lies under it, but three then counts a polished one's full mirror image there and
// adds the weaker one of its real roughness: light goes missing, and every rounded edge gets a dark, dotted outline.
THREE.ShaderLib.physical.fragmentShader = THREE.ShaderLib.physical.fragmentShader
  .replace('saturate( dot( geometryClearcoatNormal, geometryViewDir ) )', 'max( .26, dot( geometryClearcoatNormal, geometryViewDir ) )');

// The tone curve takes off a haze of 4 %, what a bright studio lays over every surface. In a dim room there is no such haze to
// take, and what goes missing is the picture: walnut lost its blue and green and turned black-red, black metal became a hole,
// beside a photo that kept both. So less than half of it goes, enough for depth in the blacks.
THREE.ShaderChunk.tonemapping_pars_fragment = THREE.ShaderChunk.tonemapping_pars_fragment
  .replace('float offset = x < 0.08 ? x - 6.25 * x * x : 0.04;', 'float offset = .45 * ( x < 0.08 ? x - 6.25 * x * x : 0.04 );');

// ---------- shadows ----------
// A window or a bulb has a size, so a shadow starts sharp where a thing stands and opens up with the distance it falls;
// one width for all of it looks cut out with scissors. Each lamp's depth map becomes a map of the average depth and its
// spread, with a mip chain, and the light left at a point is read off it in two steps: how far above lies what is in the
// way (over all the lamp could be seen past), then the share of the lamp that shows, over the width that distance gives
// (variance soft shadow mapping, after Yang et al.). No grain, and the maps are only drawn again when something moves.
// P: where the map's depth begins (cm), how deep it is, how fast the shadow opens (negative: parallel light), its size in pixels.
// How wide the lights are: the main one a window or a shaded lamp across the room, the sun a little softer than it is, the
// stylus lamp its lens (cm). SUN_R: how much of the table the sun's patch covers.
const KEY_SIZE = .3, SUN_SIZE = .017, LAMP_SIZE = .45, SUN_R = 78;
const SOFT = { uKeySoft: { value: new THREE.Vector4() }, uSpotSoft: { value: [new THREE.Vector4(), new THREE.Vector4()] } };
const SOFT_GLSL = `
  uniform vec4 uKeySoft, uSpotSoft[ 2 ];
  float softShadow( sampler2D map, vec4 c, vec4 P, float strength ) {
    vec2 uv = c.xy / c.w;
    vec2 rim = min( uv, 1. - uv );
    if ( min( rim.x, rim.y ) < 3. / P.w ) return 1.;                    // past the map, and on its last rows, where the empty depth beyond blurs in as a hairline
    bool parallel = P.z < 0.;
    float t = parallel ? c.z * P.y : c.w - P.x, unit = P.y * .5;
    vec2 opens = parallel ? vec2( - P.z, 0. ) : vec2( P.z / ( c.w * c.w ), 1. / c.w );             // with the distance to what is in the way, and faster close to a lamp
    #ifdef PLAIN_SHADOWS                    // the light tier: one width, four reads
      float wide = max( 1.5 / P.w, opens.x * 2.2 ), lod = max( 0., log2( wide * P.w ) - .4 );
      vec2 sum = .25 * ( textureLod( map, uv + vec2( wide, 0. ) * .5, lod ).rg + textureLod( map, uv - vec2( wide, 0. ) * .5, lod ).rg + textureLod( map, uv + vec2( 0., wide ) * .5, lod ).rg + textureLod( map, uv - vec2( 0., wide ) * .5, lod ).rg );
    #else
    float gap = min( 13., t * .75 ), reach = clamp( opens.x * gap * ( 1. + opens.y * gap ), 2. / P.w, .09 ), lod = max( 0., log2( reach * P.w ) - .6 );
    // one wide look first: most of the deck is lit and done with it, and on a small GPU every further read of the full screen counts
    vec2 m = textureLod( map, uv, lod + 1. ).rg;
    float above = ( m.x + 1. ) * unit, under = max( 0., t - .1 - above ), v0 = max( ( m.y - m.x * m.x ) * unit * unit, 1e-3 ), hit = 1. - v0 / ( v0 + under * under );
    if ( hit < .004 ) return 1.;
    gap = max( .05, t - ( above - ( 1. - hit ) * t ) / hit );
    float wide = clamp( opens.x * gap * ( 1. + opens.y * gap ), 1.2 / P.w, reach );
    lod = max( 0., log2( wide * P.w ) - 1. );
    vec2 sum = vec2( 0. );
    for ( int i = 0; i < 8; i ++ ) {
      float a = float( i ) * 2.3999632, r = sqrt( ( float( i ) + .5 ) / 8. ) * wide * .82;
      sum += textureLod( map, uv + vec2( cos( a ), sin( a ) ) * r, lod ).rg;
    }
    sum /= 8.;
    #endif
    float d = t - .06 - ( sum.x + 1. ) * unit, v = max( ( sum.y - sum.x * sum.x ) * unit * unit, 4e-4 );
    float lit = d <= 0. ? 1. : clamp( ( v / ( v + d * d ) - .06 ) / .94, 0., 1. );
    return mix( 1., lit, strength );
  }`;
THREE.ShaderChunk.shadowmap_pars_fragment = THREE.ShaderChunk.shadowmap_pars_fragment.replace('float texture2DCompare(', `${SOFT_GLSL}\n\tfloat texture2DCompare(`);
THREE.ShaderChunk.lights_fragment_begin = THREE.ShaderChunk.lights_fragment_begin
  .replace(/getShadow\( spotShadowMap.*?vSpotLightCoord\[ i \] \)/, 'softShadow( spotShadowMap[ i ], vSpotLightCoord[ i ], uSpotSoft[ i ], spotLightShadow.shadowIntensity )')
  .replace(/getShadow\( directionalShadowMap.*?vDirectionalShadowCoord\[ i \] \)/, 'KEY_SHADOW( softShadow( directionalShadowMap[ i ], vDirectionalShadowCoord[ i ], uKeySoft, directionalLightShadow.shadowIntensity ) )');

// A lamp in the room stands a metre or two away, a window further: the side of the deck and of the table toward it is the brighter one.
// The main light keeps its even rays for its shadow map and falls off with the square of the distance all the same. uKeyFrom: where it
// stands, and how far from the deck.
THREE.ShaderChunk.lights_fragment_begin = THREE.ShaderChunk.lights_fragment_begin
  .replace('getDirectionalLightInfo( directionalLight, directLight );', `getDirectionalLightInfo( directionalLight, directLight );
		#ifdef STANDARD
			{ vec3 off = uKeyFrom.xyz - ( uFromView * vec4( geometryPosition, 1. ) ).xyz; directLight.color *= uKeyFrom.w * uKeyFrom.w / dot( off, off ); }
		#endif`);
// no shadow is looked up where a lamp does not reach or a face looks away from it
THREE.ShaderChunk.lights_fragment_begin = THREE.ShaderChunk.lights_fragment_begin
  .replaceAll('( directLight.visible && receiveShadow )', '( directLight.visible && receiveShadow && directLight.color.g > 1e-3 && dot( geometryNormal, directLight.direction ) > 0. )');

class SoftShadows {
  constructor(renderer) {
    const maps = renderer.shadowMap, draw = maps.render, fine = renderer.extensions.has('OES_texture_float_linear') && renderer.extensions.has('EXT_color_buffer_float');
    this.type = fine ? THREE.FloatType : THREE.HalfFloatType;
    maps.type = THREE.BasicShadowMap;                       // plain depth; what follows is ours
    this.pass = quad({ t: { value: null }, uNear: { value: 0 }, uFar: { value: 1 }, uParallel: { value: 0 } }, `#include <packing>
      uniform sampler2D t; uniform float uNear, uFar, uParallel;
      void main() {
        ivec2 at = ivec2(gl_FragCoord.xy) * 2, last = textureSize(t, 0) - 1; vec2 sum = vec2(0.); float w = 0.;
        for (int y = -1; y <= 2; y++) for (int x = -1; x <= 2; x++) {
          float d = unpackRGBAToDepth(texelFetch(t, clamp(at + ivec2(x, y), ivec2(0), last), 0));
          if (uParallel < .5) d = (uNear * uFar / (uFar - d * (uFar - uNear)) - uNear) / (uFar - uNear);       // evenly in centimetres
          d = d * 2. - 1.;
          float k = (x == 0 || x == 1 ? 1. : .5) * (y == 0 || y == 1 ? 1. : .5);
          sum += vec2(d, d * d) * k; w += k;
        }
        gl_FragColor = vec4(sum / w, 0., 1.);
      }`);
    this.pass.material.blending = THREE.NoBlending;
    maps.render = (lights, scene, camera) => {
      if (!maps.autoUpdate && !maps.needsUpdate) return;
      const due = lights.filter(({ shadow: s }) => s.autoUpdate || s.needsUpdate);
      for (const { shadow: s } of due) { if (!s.map) { s.userData?.raw?.dispose(); s.userData = {}; } else s.map = s.userData.raw; }
      draw.call(maps, lights, scene, camera);
      for (const l of due) this.average(renderer, l);
    };
  }
  average(renderer, light) {
    const s = light.shadow, u = s.userData ||= {}, size = s.mapSize.x >> 1, { near, far } = s.camera, U = this.pass.material.uniforms;
    u.raw = s.map;
    if (u.soft?.width !== size) {
      u.soft?.dispose();
      u.soft = new THREE.WebGLRenderTarget(size, size, { type: this.type, format: THREE.RGFormat, depthBuffer: false, generateMipmaps: true, magFilter: THREE.LinearFilter, minFilter: THREE.LinearMipmapLinearFilter });
    }
    U.t.value = u.raw.texture; U.uNear.value = near; U.uFar.value = far; U.uParallel.value = light.isDirectionalLight ? 1 : 0;
    const was = renderer.getRenderTarget();
    renderer.setRenderTarget(u.soft); this.pass.render(renderer); renderer.setRenderTarget(was);
    s.map = u.soft;
  }
  // `size`: how wide the lamp is, as the tangent of the angle it fills (parallel light) or in centimetres
  static measure(light, size, P) {
    const c = light.shadow.camera, px = light.shadow.mapSize.x >> 1;
    P.set(c.near, c.far - c.near, light.isDirectionalLight ? -size / (c.right - c.left) : size / (2 * Math.tan(c.fov * Math.PI / 360)), px);
  }
}

// Quality tiers. dpr: highest pixel ratio drawn; over: the lowest, finer than a plain screen shows, so that long near-level edges
// and thin parts come out smooth; msaa: samples of the scene buffer (edge filters like SMAA
// cost as much, even on a small integrated GPU, and break thin parts into dashes); dof: depth of field up close; ao: ambient occlusion on
// screen, for the small parts (what stands on the deck shades it on every tier, see SkyShade); full: clearcoat, anisotropy and sheen;
// shadow map sizes; fps: frame-rate ceiling while moving; pbr: resolution of the scanned wood.
export const TIERS = {
  high: { dpr: 2, over: 1.5, msaa: 4, dof: true, ao: true, full: true, key: 2048, lamp: 1024, sun: 1024, fps: 60, pbr: '2k' },
  balanced: { dpr: 1.5, msaa: 4, ao: true, full: true, key: 1024, lamp: 512, sun: 1024, fps: 60, pbr: '2k' },
  low: { dpr: 1.25, msaa: 2, ao: false, full: false, key: 1024, lamp: 512, sun: 512, fps: 30, pbr: '1k' },
};
const TIER_ORDER = ['high', 'balanced', 'low'];
// render scales the frame-rate governor steps through, on top of the tier's pixel ratio
const SCALES = [1, .85, .72, .6];

// A first guess from what the browser says about the device; the governor corrects it from there.
export function detectTier(gl) {
  const ua = navigator.userAgent;
  const ext = gl.getExtension('WEBGL_debug_renderer_info');
  const gpu = String(ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER)).toLowerCase();
  const tv = /smart-?tv|tizen|web0s|webos|netcast|bravia|hbbtv|vidaa|android tv|googletv|crkey|\baft[a-z]{1,3}\b|roku|philipstv/i.test(ua);
  const mobile = /android|iphone|ipad|mobile/i.test(ua) || matchMedia('(pointer: coarse)').matches;
  const mem = navigator.deviceMemory || 8, cores = navigator.hardwareConcurrency || 8;
  if (tv || mem <= 2 || cores <= 2 || /swiftshader|llvmpipe|software|basic render/.test(gpu)) return 'low';
  if (mobile || mem <= 4 || cores <= 4 || /intel|mali|adreno|powervr|videocore|radeon(\(tm\))? (graphics|vega|r\d\b|\d{3}m\b)/.test(gpu)) return 'balanced';
  return 'high';
}

// GPU time per frame from EXT_disjoint_timer_query_webgl2 where the browser offers it. Results arrive a
// few frames late; ms stays null without the extension.
class GpuTimer {
  constructor(gl) {
    this.gl = gl;
    this.ext = gl.getExtension('EXT_disjoint_timer_query_webgl2');
    this.pending = []; this.q = null; this.ms = null;
  }
  begin() {
    if (!this.ext || this.q) return;
    this.q = this.gl.createQuery();
    this.gl.beginQuery(this.ext.TIME_ELAPSED_EXT, this.q);
  }
  end() {
    if (!this.q) return;
    const gl = this.gl;
    gl.endQuery(this.ext.TIME_ELAPSED_EXT);
    this.pending.push(this.q); this.q = null;
    while (this.pending.length && gl.getQueryParameter(this.pending[0], gl.QUERY_RESULT_AVAILABLE)) {
      const q = this.pending.shift();
      const ns = gl.getQueryParameter(q, gl.QUERY_RESULT);
      gl.deleteQuery(q);
      if (gl.getParameter(this.ext.GPU_DISJOINT_EXT)) continue;
      this.ms = this.ms == null ? ns / 1e6 : this.ms * .8 + ns / 1e6 * .2;
    }
    while (this.pending.length > 8) gl.deleteQuery(this.pending.shift());
  }
}

// adds light to the colour and leaves the canvas's alpha as it is (the page shows through around the deck)
const ADD_LIGHT = { blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendSrcAlpha: THREE.ZeroFactor, blendDstAlpha: THREE.OneFactor };
const halton = (i, b) => { let f = 1, r = 0; while (i > 0) { f /= b; r += f * (i % b); i = Math.floor(i / b); } return r; };
const QUAD_VS = 'varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }';

const quad = (uniforms, fragmentShader, vertexShader = QUAD_VS) => new FullScreenQuad(new THREE.ShaderMaterial({ uniforms, vertexShader, fragmentShader, depthTest: false, depthWrite: false }));

// Lays a picture over what a target holds, `part` of it: 1 replaces it. Repeated, one fades into the other in place, from wherever it is.
const over = quad({ t: { value: null } }, 'uniform sampler2D t; varying vec2 vUv; void main() { gl_FragColor = texture2D(t, vUv); }');
Object.assign(over.material, { blending: THREE.CustomBlending, blendSrc: THREE.ConstantAlphaFactor, blendDst: THREE.OneMinusConstantAlphaFactor });
function layOver(renderer, picture, target, part) {
  const was = renderer.getRenderTarget(), auto = renderer.autoClear;
  over.material.uniforms.t.value = picture; over.material.blendAlpha = part;
  renderer.setRenderTarget(target); renderer.autoClear = part >= 1; over.render(renderer);
  renderer.autoClear = auto; renderer.setRenderTarget(was);
}

// What a surface reflects of the room, prefiltered (three's cube-in-a-texture). Exchanged for another it would change every shine on the
// deck within one frame, while the photo behind it fades and the lamps ease over. So the materials keep one picture for good, and a new one
// comes up in it: a mix of two such pictures is just what a mix of the two rooms would look like.
class Reflected {
  constructor() { this.rt = null; this.t = this.T = 1; this.next = null; }
  get texture() { return this.rt.texture; }
  // done: called when the picture is no longer needed
  show(renderer, picture, T, done) {
    const { width, height } = picture.image;
    this.done?.();
    if (!this.rt) {
      this.rt = new THREE.WebGLRenderTarget(width, height, { type: THREE.HalfFloatType, depthBuffer: false });
      this.rt.texture.mapping = THREE.CubeUVReflectionMapping; T = 0;
    }
    Object.assign(this, { next: picture, done, t: 0, T });
    if (!T) this.step(renderer, 1);
  }
  // returns how much of the way it went, 0 when it stands
  step(renderer, dt) {
    if (!this.next) return 0;
    const from = (1 - this.t) ** 3;
    this.t = this.T ? Math.min(1, this.t + dt / this.T) : 1;
    const left = (1 - this.t) ** 3;
    layOver(renderer, this.next, this.rt, 1 - left / from);
    if (this.t >= 1) { this.next = null; this.done?.(); this.done = null; }
    return from - left;
  }
}
const ROOM_FADE = 1.4, LOOK_FADE = .5;                     // seconds: with the photo behind the deck (see .room-layer), and after a change of its own

// The scene's last step, to sRGB. Its materials tone-map themselves (see finished()), so the
// multisampled edges average finished colours instead of raw light: a bright highlight beside black does
// not win every sample and leave a jagged edge. Where the deck ends, colour and coverage are taken apart
// first, or the silhouette would carry a light fringe over the page. The ambient occlusion is laid on here
// too, instead of in two full-screen passes of its own. A dither of half a level hides the bands in dark
// lacquer.
// Up close it also has a lens: what lies well before or behind the stylus goes softly out of focus, as in
// any close-up photograph. Samples in a spiral, each counted only as far as its own blur reaches, and one from
// behind never over something sharper in front (after Gustafsson).
const OutputShader = {
  uniforms: { tDiffuse: { value: null }, tAO: { value: null }, tDepth: { value: null }, aoTo: { value: new THREE.Matrix3() }, lens: { value: new THREE.Vector4() }, texel: { value: new THREE.Vector2(1, 1) } },
  // vThen: where this point was when the occlusion and its depth were taken, see Taken
  vertexShader: 'uniform mat3 aoTo; varying vec2 vUv; varying vec3 vThen; void main() { vUv = uv; vThen = aoTo * vec3(uv, 1.); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }',
  fragmentShader: `uniform sampler2D tDiffuse, tAO, tDepth; varying vec2 vUv;
    uniform vec4 lens;            // near, far, distance in focus (cm), blur in pixels at twice that distance or at infinity
    uniform vec2 texel; varying vec3 vThen; vec2 then;
    float depthAt(vec2 at) { return lens.x * lens.y / (lens.y - textureLod(tDepth, at, 0.).r * (lens.y - lens.x)); }
    float blurAt(float z) { return min(max(0., abs(1. - lens.z / z) - .035) * lens.w, lens.w * .34); }
    vec4 focused() {
      vec4 c = texture2D(tDiffuse, vUv);
      if (lens.w <= 0.) return c;
      // the depth is half as fine as the picture: along an edge the nearer of two belongs to it
      vec2 e = texel * 1.4;
      float z = min(min(depthAt(then + e), depthAt(then - e)), min(depthAt(then + vec2(e.x, -e.y)), depthAt(then + vec2(-e.x, e.y))));
      float own = blurAt(z), total = 1., reach = own;
      // spend the samples where there is blur to draw: as far as this point or one nearby is out of focus
      for (int i = 0; i < 6; i++) { float a = float(i) * 1.0471976; reach = max(reach, blurAt(depthAt(then + vec2(cos(a), sin(a)) * texel * lens.w * .2))); }
      if (reach < .7) return c;
      reach = min(reach + .5, lens.w * .34);
      float turn = 6.2831853 * fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715))));   // no two pixels alike, or thin lines split into copies
      for (int i = 1; i <= 36; i++) {
        float r = sqrt(float(i) / 36.) * reach, a = float(i) * 2.3999632 + turn;
        vec2 off = vec2(cos(a), sin(a)) * r * texel;
        float zs = depthAt(then + off), b = blurAt(zs);
        if (zs > z) b = min(b, own * 2.);
        c += mix(c / total, textureLod(tDiffuse, vUv + off, 0.), smoothstep(r - .6, r + .6, b));
        total += 1.;
      }
      return c / total;
    }
    void main() {
      then = vThen.xy / vThen.z;
      vec4 c = focused();
      vec3 rgb = clamp(c.rgb / max(c.a, 1e-4), 0., 1.);
      // light bounces about in a corner and takes on the colour of its walls, so a corner in oak is brown, not grey
      // (after Jimenez); what shines by itself, or mirrors a lamp, is not darkened
      float ao = mix(texture2D(tAO, then).r, 1., smoothstep(.8, 1., max(rgb.r, max(rgb.g, rgb.b))));
      rgb *= max(vec3(ao), ((ao * (2.0404 * rgb - .3324) + (.6417 - 4.7951 * rgb)) * ao + (2.7552 * rgb + .6903)) * ao);
      rgb = mix(rgb * 12.92, 1.055 * pow(rgb, vec3(1. / 2.4)) - .055, step(.0031308, rgb));
      rgb += (fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715)))) - .5) / 255.;
      gl_FragColor = vec4(rgb * c.a, c.a);
    }`,
};

// Contrast-adaptive sharpening (after AMD's CAS): gives back the crispness a frame drawn below the
// screen's resolution loses in the upscale, lighter where an edge is already strong so it never rings.
// It stays off the deck's silhouette, where the page shows through.
const SharpenShader = {
  uniforms: { tDiffuse: { value: null }, texel: { value: new THREE.Vector2(1, 1) }, amount: { value: 0 } },
  vertexShader: QUAD_VS,
  fragmentShader: `uniform sampler2D tDiffuse; uniform vec2 texel; uniform float amount; varying vec2 vUv;
    void main() {
      vec4 c = texture2D(tDiffuse, vUv);
      vec4 b = texture2D(tDiffuse, vUv - vec2(0., texel.y)), h = texture2D(tDiffuse, vUv + vec2(0., texel.y));
      vec4 d = texture2D(tDiffuse, vUv - vec2(texel.x, 0.)), f = texture2D(tDiffuse, vUv + vec2(texel.x, 0.));
      vec3 mn = min(c.rgb, min(min(b.rgb, h.rgb), min(d.rgb, f.rgb)));
      vec3 mx = max(c.rgb, max(max(b.rgb, h.rgb), max(d.rgb, f.rgb)));
      vec3 amp = sqrt(clamp(min(mn, 1. - mx) / max(mx, vec3(1e-4)), 0., 1.));
      float solid = step(.999, min(c.a, min(min(b.a, h.a), min(d.a, f.a))));
      vec3 w = -amp * mix(.08, .2, amount) * solid;
      gl_FragColor = vec4(clamp((c.rgb + (b.rgb + d.rgb + f.rgb + h.rgb) * w) / (1. + 4. * w), 0., 1.), c.a);
    }`,
};

// Still-frame supersampling: while nothing moves, every frame is drawn with a sub-pixel camera offset
// and averaged into the frames before it. Edges, grooves and the ambient occlusion settle to the look
// of many samples per pixel; after `max` frames it keeps a running average, so the slow camera drift
// stays smooth without ghosting.
class Accumulator {
  constructor() {
    const opts = { type: THREE.HalfFloatType, depthBuffer: false };
    this.rt = [new THREE.WebGLRenderTarget(1, 1, opts), new THREE.WebGLRenderTarget(1, 1, opts)];
    this.n = 0; this.max = 16;
    this.blend = quad({ tNew: { value: null }, tAcc: { value: null }, w: { value: 1 } },
      'uniform sampler2D tNew, tAcc; uniform float w; varying vec2 vUv; void main() { gl_FragColor = mix(texture2D(tAcc, vUv), texture2D(tNew, vUv), w); }');
  }
  reset() { this.n = 0; }
  setSize(w, h) { for (const r of this.rt) r.setSize(w, h); this.n = 0; }
  add(renderer, picture) {
    this.n = Math.min(this.max, this.n + 1);
    const u = this.blend.material.uniforms;
    u.tNew.value = picture; u.tAcc.value = this.rt[0].texture; u.w.value = 1 / this.n;
    renderer.setRenderTarget(this.rt[1]); this.blend.render(renderer);
    this.rt.reverse();
    return this.rt[0].texture;
  }
}

// three tone-maps a material only when it draws to the screen or to a headset's buffer. A target marked as the latter gets
// finished colours too, which is what lets multisampling smooth bright edges, and needs no more than eight bits
// a channel to hold them: half the memory traffic of a floating-point buffer, which on a small GPU is a third of the frame.
const CLEAR = 4;                                       // the layer of what one sees through
const finished = (rt) => { rt.isXRRenderTarget = true; rt.texture.colorSpace = THREE.LinearSRGBColorSpace; return rt; };
// Eight bits show bands in dark lacquer unless the rounding is spread: half a level of noise, measured where the
// buffer's sRGB steps are.
THREE.ShaderChunk.tonemapping_fragment += `
#if defined( TONE_MAPPING ) && defined( STANDARD )
  gl_FragColor.rgb = clamp( gl_FragColor.rgb, 0., 1. );
  gl_FragColor.rgb += ( fract( 52.9829189 * fract( dot( gl_FragCoord.xy, vec2( .06711056, .00583715 ) ) ) ) - .5 ) / 255. * ( .07 + 2.2 * pow( gl_FragColor.rgb, vec3( .55 ) ) );
#endif
`;

// The reflections and the occlusion are pictures of the whole deck, too dear for every frame, so each is kept until it no longer
// fits. Meanwhile the camera glides on: a picture left where it was on screen stands still there and then jumps. So it is laid
// where it belongs now. A point of the screen is followed to a plane of the deck (y), and from there to where the camera saw that
// point when the picture was taken. What lies in the plane is then exactly right, and what stands above it slides by a small part of
// the camera's move. off() says by how many pixels, with the parts that have moved since, and that alone decides when it is taken again.
// shows: points of what it shows, as the eye sees them (in a mirror: below its plane).
const SCREEN = new THREE.Matrix4().set(.5, 0, 0, .5, 0, .5, 0, .5, 0, 0, 1, 0, 0, 0, 0, 1);      // from three's -1..1 to 0..1 across the picture
class Taken {
  static now = new THREE.Matrix3(); static a = new THREE.Vector3(); static b = new THREE.Vector3();
  constructor(y, shows) {
    this.y = y; this.shows = shows.map((p) => new THREE.Vector3(...p));
    this.to = new THREE.Matrix3(); this.plane = new THREE.Matrix3(); this.eye = new THREE.Matrix4(); this.state = null;
  }
  // where a camera puts the points (x, z) of the plane
  through(eye, m) {
    const e = eye.elements, y = this.y;
    return m.set(e[0], e[8], y * e[4] + e[12], e[1], e[9], y * e[5] + e[13], e[3], e[11], y * e[7] + e[15]);
  }
  take(eye, state) { this.eye.copy(eye); this.through(eye, this.plane); this.state = state; }
  forget() { this.state = null; }
  lay(eye) { this.to.copy(this.plane).multiply(this.through(eye, Taken.now).invert()); }
  // (after lay) eye: the camera's matrix onto the screen, 0..1; w, h: the picture on screen, in pixels
  off(eye, { px, moved, lit }, w, h) {
    const was = this.state, a = Taken.a, b = Taken.b;
    if (!was) return Infinity;
    let far = Math.abs(Math.log(px / was.px)) * 10;                                      // drawn for another size
    for (let i = 0; i < moved.length; i++) far = Math.max(far, Math.abs(moved[i] - was.moved[i]) * px);
    for (let i = 0; i < lit.length; i++) far = Math.max(far, Math.abs(lit[i] - was.lit[i]) * 6);
    const slid = (from, to) => { from.z = 1; from.applyMatrix3(this.to); return Math.hypot((from.x / from.z - to.x) * w, (from.y / from.z - to.y) * h); };
    for (const p of this.shows) {
      a.copy(p).applyMatrix4(eye);
      if (Math.abs(a.x - .5) < .55 && Math.abs(a.y - .5) < .55) far = Math.max(far, slid(a, b.copy(p).applyMatrix4(this.eye)));
    }
    // past its edge there is nothing to lay but its last row: of little weight, a dozen pixels of it do not show
    for (let i = 0; i < 4; i++) {
      a.set(i & 1, i >> 1, 1).applyMatrix3(this.to); a.x /= a.z; a.y /= a.z;
      far = Math.max(far, .03 * Math.max(-a.x * w, (a.x - 1) * w, -a.y * h, (a.y - 1) * h));
    }
    return far;
  }
}

// What a polished surface shows of the things standing on it: the scene from the camera's mirror image below the plane
// y, at half size, with a mip chain to blur it by the surface's roughness. A point of the plane then finds its
// reflection at its own place on screen, left and right swapped. Objects take part by layer.
// deep: how far below the surface its image is laid between two pictures. A thing that stands h high is seen h below, and moves as if it
// were there: laid on the surface itself, it would lag behind the camera and catch up with every new picture.
class Mirror extends Taken {
  constructor(y, layer, deep, shows) {
    super(y - deep, shows.map(([x, up, z]) => [x, y - up, z]));
    this.top = y;
    this.cam = new THREE.PerspectiveCamera();
    this.cam.layers.set(layer);
    this.rt = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter });
    finished(this.rt);
    this.u = { uMirror: { value: this.rt.texture }, uMirrorPx: { value: new THREE.Vector2(1, 1) }, uMirrorTo: { value: this.to }, uMirrorOn: { value: 0 } };
  }
  setSize(w, h) { this.rt.setSize(Math.max(1, w >> 1), Math.max(1, h >> 1)); this.u.uMirrorPx.value.set(1 / w, 1 / h); this.forget(); }
  render(renderer, scene, camera, target) {
    const flip = (v) => v.setY(2 * this.top - v.y), c = this.cam, shadows = renderer.shadowMap, { autoUpdate } = shadows;
    flip(c.position.copy(camera.position));
    c.up.set(0, 1, 0).applyQuaternion(camera.quaternion); c.up.y *= -1;
    c.lookAt(flip(target.clone()));
    c.updateMatrixWorld();
    c.projectionMatrix.copy(camera.projectionMatrix); c.projectionMatrix.elements[8] *= -1;   // the framing's sideways shift
    c.projectionMatrixInverse.copy(c.projectionMatrix).invert();
    SKY.uFromView.value.copy(c.matrixWorld);
    const was = renderer.getRenderTarget();
    shadows.autoUpdate = false;                       // the maps belong to the real camera and all its layers
    renderer.setRenderTarget(this.rt); renderer.render(scene, c); renderer.setRenderTarget(was);
    shadows.autoUpdate = autoUpdate;
  }
}
const MIRROR_GLSL = `
  uniform sampler2D uMirror; uniform vec2 uMirrorPx; uniform mat3 uMirrorTo; uniform float uMirrorOn;        // uMirrorOn: how bright, next to when it was taken
  vec2 mirrorAt() { vec3 at = uMirrorTo * vec3(gl_FragCoord.xy * uMirrorPx, 1.); return vec2(1. - at.x / at.z, at.y / at.z); }
  vec4 mirrored(vec2 at, vec2 px, float blur) { vec4 c = textureLod(uMirror, at + px * vec2(-uMirrorPx.x, uMirrorPx.y), blur); return uMirrorOn > 0. ? vec4(c.rgb * uMirrorOn, c.a) : vec4(0.); }        // px: so many pixels beside it`;

// ---------- geometry constants (cm) ----------
const PL = { w: 45, d: 35, h: 5.6, y0: 1.4 };            // plinth
const EDGE = .55;                                         // how far its edges are rounded
const TOP = PL.y0 + PL.h;                                 // plinth top surface
const C = { x: -5, z: 0 };                                // spindle
const PLATTER = { r: 15.6, h: 1.9, y: TOP + .3 };
const MAT_Y = PLATTER.y + PLATTER.h;                      // top of platter
const MAT_T = .3;
const REC = { r: 15.24, t: .19, label: 5, hole: .36 };
const WARP = .0014;                                       // rad: a fifth of a millimetre at the edge
const LENS = .032;                                         // how open the lens is up close: blur at infinity over the picture's height
const AWAY_FOV = 30;                                      // the lens when stepping back into the room, degrees
const BACK = .5;                                          // and how far out, in a room one can walk back in: the lens' figure at the far end
const ROOM_ZOOM = 3;                                      // how far the room view zooms in
const RIM_BUMP = -1.2;                                    // depth of the strobe dots
const REC_Y = MAT_Y + MAT_T;                              // underside of record
const REC_TOP = REC_Y + REC.t;
const PIV = { x: 13.6, z: -11.2 };
const ARM_Y = REC_TOP + 1.6;                              // tube height
const ARM_L = 23;                                         // pivot → stylus
const R_LEADIN = 14.75, R_RUNOUT = 6.4;

// arm sweep angle a (deg): 0 = at rest pointing to the front, grows toward the spindle
const stylusAt = (a) => {
  const r = a * Math.PI / 180;
  return { x: PIV.x - ARM_L * Math.sin(r), z: PIV.z + ARM_L * Math.cos(r) };
};
const radiusAt = (a) => { const s = stylusAt(a); return Math.hypot(s.x - C.x, s.z - C.z); };
function angleForRadius(r) {
  let lo = 0, hi = 120;
  for (let i = 0; i < 60; i++) { const m = (lo + hi) / 2; if (radiusAt(m) > r) lo = m; else hi = m; }
  return (lo + hi) / 2;
}
const A_LEADIN = angleForRadius(R_LEADIN);
const A_RUNOUT = angleForRadius(R_RUNOUT);
const REST = 0;

const approach = (cur, target, rate, dt) => cur + (target - cur) * (1 - Math.exp(-rate * dt));
const smooth = (t) => t * t * (3 - 2 * t);
const KNOB_MIN = 2.36, KNOB_MAX = -2.36;                    // knob angle at volume 0 and 1 (rad)
const SELECTOR = { 33: .7, 45: 0, 78: -.7 };                // rotary speed selector detents (rad)

// Control layouts: where the hardware sits around the platter and arm, which never move. The plinth
// top runs x −22.5…22.5 (left to right) and z −17.5…17.5 (back to front); the platter covers x < 10.6
// and the arm owns the back right, so controls live in the corners and the right-hand column.
// Points are [x, z]; labels are printed on the body.
export const LAYOUTS = {
  // speed buttons along the front, volume and pitch down the right
  classic: {
    name: 'Classic', note: 'front row',
    start: { x: -18.6, z: 14.9 },
    speeds: { at: [[14.9, 15.6], [17.7, 15.6], [20.5, 15.6]], led: [0, -1.4], label: [17.7, 13.55] },
    knob: { x: 19.9, z: 10.4, s: 1, led: [17.15, 10.4], label: [19.9, 12.75] },
    fader: { x: 19.9, z: 1.6, label: [19.9, -4.35] },
    lamp: { x: -19.6, z: 9.6 },
  },
  // the right hand plays: speeds stacked over a long pitch fader; a big volume dial behind the platter
  studio: {
    name: 'Studio', note: 'right hand',
    start: { x: -18.6, z: 14.9 },
    speeds: { at: [[20.3, 9.4], [20.3, 12.0], [20.3, 14.6]], led: [-1.95, 0], label: [20.3, 7.5] },
    knob: { x: -18.2, z: -13.3, s: 1.2, led: [-14.7, -14.6], label: [-18.2, -16.2] },
    fader: { x: 19.9, z: -.6, label: [19.9, -6.55] },
    lamp: { x: -19.6, z: 9.6 },
  },
  // three controls and almost no print: a round start button, a rotary speed selector, a large dial
  minimal: {
    name: 'Minimal', note: 'three controls',
    round: { x: -18.9, z: 14.5, led: [-16.7, 15.75] },
    selector: { x: 19.7, z: 13.7 },
    knob: { x: 19.7, z: 5.4, s: 1.3 },
    lamp: { x: -19.6, z: 9.3 },
  },
};

// ---------- shade ----------
// Lamps have shadow maps; light that comes from everywhere (the room, the softbox, the glow from behind) has none, and
// without one everything on the deck looks cut out and pasted on. This works out, for each point of the deck's top and of
// the record, how much of the sky it sees past the parts that stand on it or hang over it: a map of the
// deck from above with the height each part starts and ends at, and rays through it from every point.
// Unlike occlusion worked out on screen it does not depend on the view, has no grain, knows that the arm
// floats and a post does not, and costs the picture one texture read. Drawn again only when a part moves.
// r: seen from the deck's top, g: from the record.
// One lamp leads and the rest only fill: how bright the softbox is in reflections, and how much light from around
// lands on matte surfaces. More of either and shadows wash out, silver turns to white paint.
const FILL_BOX = .5, FILL = .72;
const SKY = { uSky: { value: null }, uFromView: { value: new THREE.Matrix4() }, uArm: { value: new THREE.Vector3(0, 1, 0) },
  uStand: { value: 0 }, uTableSky: { value: new THREE.Color(0) }, uTableSun: { value: new THREE.Color(0) },
  uTopSky: { value: new THREE.Color(0) }, uTopSun: { value: new THREE.Color(0) }, uTableShade: { value: null }, uLaid: { value: 1 }, uVinyl: { value: new THREE.Color(0) }, uLabel: { value: new THREE.Color(0) }, uSunAt: { value: new THREE.Matrix4() }, uRoom: { value: new THREE.Color(1, 1, 1) }, uKeyFrom: { value: new THREE.Vector4(0, 300, 0, 300) } };
class SkyShade {
  constructor() {
    const px = 6, near = { type: THREE.HalfFloatType, magFilter: THREE.NearestFilter, minFilter: THREE.NearestFilter };
    this.heights = new THREE.WebGLRenderTarget(PL.w * 10, PL.d * 10, near);
    this.raw = new THREE.WebGLRenderTarget(PL.w * px, PL.d * px, { depthBuffer: false, magFilter: THREE.NearestFilter, minFilter: THREE.NearestFilter });
    this.rt = new THREE.WebGLRenderTarget(PL.w * px, PL.d * px, { depthBuffer: false });
    SKY.uSky.value = this.rt.texture;
    this.cam = new THREE.OrthographicCamera(-PL.w / 2, PL.w / 2, PL.d / 2, -PL.d / 2, 1, 60);
    this.cam.position.y = 50; this.cam.up.set(0, 0, -1); this.cam.lookAt(0, 0, 0); this.cam.updateMatrixWorld();
    this.cam.layers.set(1);                      // what stands on the deck, as for its mirror
    // the highest and the lowest point over each spot, by keeping the larger of y and of -y
    this.slabs = new THREE.ShaderMaterial({
      vertexShader: 'varying float vY; void main() { vec4 w = modelMatrix * vec4(position, 1.); vY = w.y; gl_Position = projectionMatrix * viewMatrix * w; }',
      fragmentShader: `varying float vY; void main() {
        float deck = vY - ${TOP.toFixed(2)}, rec = vY - ${REC_TOP.toFixed(2)};
        gl_FragColor = vec4(deck, -deck, rec > .12 ? vec2(rec, -rec) : vec2(-99.));
      }`,
      side: THREE.DoubleSide, depthTest: false, depthWrite: false,
      blending: THREE.CustomBlending, blendEquation: THREE.MaxEquation, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor,
    });
    this.rays = quad({ t: { value: this.heights.texture } }, `uniform sampler2D t; varying vec2 vUv;
      const vec2 SIZE = vec2(${PL.w}., ${PL.d}.);
      // the 16 pixels of a block share one even spiral of 192 rays between them; the blur below then sees them all
      float mine() { vec2 p = mod(floor(gl_FragCoord.xy), 4.); return p.x + 4. * p.y; }
      float seen(float from, bool rec) {
        float open = 0., me = mine(), start = fract(me * .4375); vec2 at = (vUv - .5) * SIZE;
        for (int i = 0; i < 12; i++) {
          float k = float(i) * 16. + me, u = (k + .5) / 192., a = 6.2831853 * fract(k * .618034);
          float run = sqrt(u / (1. - u)) + .02, far = min(8., run * 7.2), free = 1.;        // cm sideways for each cm up: as many rays as light arrives
          for (int j = 0; j < 11; j++) {
            float s = (float(j) + start) / 11.; s *= s * far;
            vec4 o = texture2D(t, (at + vec2(cos(a), sin(a)) * s) / SIZE + .5);
            vec2 slab = rec ? o.ba : o.rg;
            float h = from + s / run;
            if (h < slab.x && h > -slab.y) { free = 0.; break; }
          }
          open += free;
        }
        return open / 12.;
      }
      void main() {
        vec4 o = texture2D(t, vUv);
        // a low plate lying on the deck is itself the ground there; a part that stands on it hides its spot
        bool stands = -o.y < .1 && o.x > .7, on = distance(vUv * SIZE - SIZE * .5, vec2(${C.x}., 0.)) < ${REC.r.toFixed(2)} + .4;
        bool touches = -o.a < .5 && o.b > .12;
        gl_FragColor = vec4(stands ? 0. : seen((-o.y < .1 ? max(o.x, 0.) : 0.) + .02, false), on && !touches ? seen(.02, true) : 1., stands ? 0. : 1., on && touches ? 0. : 1.);
      }`);
    // averages the block, leaving out hidden spots, so the shade runs right up to a part's foot
    this.blur = quad({ t: { value: this.raw.texture } }, `uniform sampler2D t; varying vec2 vUv;
      void main() {
        vec2 px = 1. / vec2(textureSize(t, 0)), sum = vec2(0.), w = vec2(1e-4);
        for (int y = -2; y <= 2; y++) for (int x = -2; x <= 2; x++) {
          vec4 s = texture2D(t, vUv + vec2(x, y) * px);
          vec2 k = s.ba * (abs(x) == 2 ? .5 : 1.) * (abs(y) == 2 ? .5 : 1.);
          sum += s.rg * k; w += k;
        }
        gl_FragColor = vec4(mix(vec2(.3), sum / w, step(.01, w)), 0., 1.);
      }`);
  }
  render(renderer, scene) {
    const was = renderer.getRenderTarget(), shadows = renderer.shadowMap, { autoUpdate } = shadows;
    const clear = renderer.getClearColor(new THREE.Color()), alpha = renderer.getClearAlpha();
    shadows.autoUpdate = false; scene.overrideMaterial = this.slabs;
    renderer.setRenderTarget(this.heights); renderer.setClearColor(new THREE.Color(99, 99, 99), -99);      // three multiplies the two: far below everything
    renderer.render(scene, this.cam);
    renderer.setClearColor(clear, alpha);
    scene.overrideMaterial = null; shadows.autoUpdate = autoUpdate;
    renderer.setRenderTarget(this.raw); this.rays.render(renderer);
    renderer.setRenderTarget(this.rt); this.blur.render(renderer);
    renderer.setRenderTarget(was);
  }
}

// The table's own light: how much of what the room sends reaches each point of it past the deck. A formula for a wall gives the same
// grey rim in every room; what sets a thing on a table is that its shade lies where its own room is dark. So this asks the room: rays from
// every point of the table, as many toward each part of the sky as light arrives from there, each looked up in the picture of the
// room and stopped by the plinth, its base, its feet, the platter or the arm's bearing. With a window behind the deck the shade falls
// toward the camera, under a skylight it gathers round the foot, beside a lamp it lies on the far side, in that light's colour.
// The main light gets rays of its own, spread over its real width: a window wall's shadow is a wide, soft one, a lamp's a clear one.
// rgb: the share of the light from around that is left, a: of the main light. Worked out when the room changes, a slice a frame, then faded over; the
// picture reads it once a pixel.
const TABLE = { w: 118, d: 108, px: 3 };                    // cm of table it covers round the deck, and how finely
class TableShade {
  constructor() {
    const half = { type: THREE.HalfFloatType, depthBuffer: false, generateMipmaps: false }, W = TABLE.w * TABLE.px, D = TABLE.d * TABLE.px;
    this.small = new THREE.WebGLRenderTarget(128, 64, { ...half, wrapS: THREE.RepeatWrapping });
    this.open = new THREE.WebGLRenderTarget(1, 1, half);
    [this.sum, this.next, this.rt] = [0, 1, 2].map(() => new THREE.WebGLRenderTarget(W, D, half));
    SKY.uTableShade.value = this.rt.texture;
    this.left = 0; this.fade = 0; this.empty = true; this.bright = .5;
    // the room's picture as coarse as the rays are apart: a lamp then never falls between two of them
    this.shrink = quad({ t: { value: null } }, `uniform sampler2D t; varying vec2 vUv;
      void main() { vec3 c = vec3(0.); for (int y = 0; y < 4; y++) for (int x = 0; x < 4; x++) c += texture2D(t, vUv + (vec2(x, y) - 1.5) / 4. / vec2(128., 64.)).rgb; gl_FragColor = vec4(c / 16., 1.); }`);
    this.rays = quad({ t: { value: this.small.texture }, open: { value: null }, uFrom: { value: 0 }, uTo: { value: 0 }, uOpen: { value: 0 }, uSide: { value: new THREE.Color(0) }, uKeyAt: { value: new THREE.Vector4(0, 1, 0, .3) } }, `
      uniform sampler2D t, open; uniform float uFrom, uTo, uOpen; uniform vec3 uSide; uniform vec4 uKeyAt; varying vec2 vUv;
      // a ray that climbs from the table runs through a slab of heights h.x to h.y between two points of the plan: does that stretch meet a box, a disc?
      bool box(vec2 p, vec2 d, vec2 h, vec2 size) {
        vec2 inv = 1. / (abs(d) + 1e-5) * vec2(d.x < 0. ? -1. : 1., d.y < 0. ? -1. : 1.), a = (-size - p) * inv, b = (size - p) * inv, lo = min(a, b), hi = max(a, b);
        return max(max(lo.x, lo.y), h.x) < min(min(hi.x, hi.y), h.y);
      }
      bool disc(vec2 p, vec2 d, vec2 h, float r) {
        float k = clamp(-dot(p, d) / max(dot(d, d), 1e-6), h.x, h.y); p += d * k; return dot(p, p) < r * r;
      }
      // what a ray from \`at\` runs into: 0 nothing, 1 the deck, 2 its outer side
      float meets(vec2 at, vec2 d) {
        vec2 foot = abs(at) - vec2(18.5, 13.), df = d * vec2(at.x < 0. ? -1. : 1., at.y < 0. ? -1. : 1.);
        if (box(at, d, vec2(.75, 1.5), vec2(${PL.w / 2 - .8}, ${PL.d / 2 - .8})) || disc(foot, df, vec2(0., .95), 2.25)) return 1.;
        if (box(at, d, vec2(${PL.y0.toFixed(2)}, ${TOP.toFixed(2)}), vec2(${PL.w / 2 - .1}, ${PL.d / 2 - .1}))) return abs(at.x) > ${PL.w / 2} || abs(at.y) > ${PL.d / 2} ? 2. : 1.;
        return disc(at - vec2(${C.x}., 0.), d, vec2(${TOP.toFixed(2)}, ${REC_TOP.toFixed(2)}), ${PLATTER.r}) || disc(at - vec2(${PIV.x}, ${PIV.z}), d, vec2(${TOP.toFixed(2)}, ${(ARM_Y + 1).toFixed(2)}), 1.7) ? 1. : 0.;
      }
      void main() {
        vec2 at = (vUv - .5) * vec2(${TABLE.w}., ${TABLE.d}.); float lit = 0.; vec3 across = normalize(cross(uKeyAt.xyz, vec3(.3, .1, 1.))), over = cross(across, uKeyAt.xyz), sum = vec3(0.), side = uOpen > .5 ? vec3(0.) : uSide * .8 * texture2D(open, vec2(.5)).rgb;
        for (float i = uFrom; i < uTo; i++) {
          float u = (i + .5) / 1024., r = sqrt(u), a = i * 2.39996323, up = sqrt(1. - u);
          vec3 dir = vec3(cos(a) * r, up, sin(a) * r), light = texture2D(t, vec2(atan(dir.z, dir.x) / 6.2831853 + .5, asin(up) / 3.1415927 + .5)).rgb;
          if (uOpen < .5) { float hit = meets(at, dir.xz / up); light = hit < .5 ? light : hit > 1.5 ? side : vec3(0.); }          // the lit side of a pale body sends some back
          sum += light;
          // as many for the main light, over the disc it fills
          vec3 lamp = uKeyAt.xyz + (across * cos(a) + over * sin(a)) * r * uKeyAt.w;
          if (lamp.y > .02) lit += (1. - min(1., meets(at, lamp.xz / lamp.y))) * lamp.y;
        }
        gl_FragColor = vec4(sum, lit / uKeyAt.y) / 1024.;
      }`);
    Object.assign(this.rays.material, { blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor });
    this.share = quad({ t: { value: this.sum.texture }, open: { value: this.open.texture } }, `uniform sampler2D t, open; varying vec2 vUv;
      void main() { vec3 all = texture2D(open, vec2(.5)).rgb; vec4 c = texture2D(t, vUv); vec3 left = c.rgb / max(all, 1e-4); gl_FragColor = vec4(mix(vec3(dot(left, vec3(.2126, .7152, .0722))), left, .35), min(1., c.a)); }`);          // the eye takes most of a shadow's tint away
  }
  // sky: the room as the deck reflects it; side: the body's colour; key: where the main light stands, wide: its size, as a tangent
  start(sky, side, key, wide) { this.sky = sky; this.side = side.clone(); this.key = new THREE.Vector4(...key.clone().normalize().toArray(), wide); this.left = SLICES; this.fade = 0; }
  // Returns whether the table's light has changed. The first room is worked out at once, before it is seen.
  step(renderer) {
    if (!this.left && !this.fade) return false;
    const was = renderer.getRenderTarget(), auto = renderer.autoClear, U = this.rays.material.uniforms, one = 1024 / SLICES;
    const draw = (q, to, clear = true) => { renderer.setRenderTarget(to); renderer.autoClear = clear; q.render(renderer); };
    if (this.left === SLICES) {
      this.shrink.material.uniforms.t.value = this.sky; draw(this.shrink, this.small);
      U.open.value = null; U.uOpen.value = 1; U.uFrom.value = 0; U.uTo.value = 1024; draw(this.rays, this.open); U.uOpen.value = 0; U.open.value = this.open.texture;
      U.uSide.value.copy(this.side); U.uKeyAt.value.copy(this.key);
    }
    for (let n = this.empty ? SLICES : 1; n && this.left; n--) {
      const i = SLICES - this.left--;
      U.uFrom.value = i * one; U.uTo.value = (i + 1) * one; draw(this.rays, this.sum, i === 0);
      if (!this.left) { draw(this.share, this.next); this.fade = this.empty ? 1 : FADES; }
    }
    if (this.left === SLICES - 1 || (this.empty && !this.left)) {                          // how bright the open table is, once the GPU says so
      const px = new Uint16Array(4);
      renderer.readRenderTargetPixelsAsync(this.open, 0, 0, 1, 1, px).then(() => { this.bright = [.2126, .7152, .0722].reduce((sum, k, i) => sum + k * THREE.DataUtils.fromHalfFloat(px[i]), 0) || .5; }).catch(() => { /* the last room's stays */ });
    }
    let changed = false;
    if (this.fade) { layOver(renderer, this.next.texture, this.rt, 1 / this.fade--); this.empty = false; changed = true; }
    renderer.autoClear = auto; renderer.setRenderTarget(was);
    return changed;
  }
}
const SLICES = 16, FADES = 40;
// Every lit material of the deck reads it, and only for the light from around: lamps keep their own shadows. The
// sides of a part near its foot see as little as the ground there. Below the top, the table takes the lower half of the view.
THREE.MeshStandardMaterial.prototype.onBeforeCompile = (sh) => { Object.assign(sh.uniforms, SKY, SOFT); };
THREE.ShaderChunk.aomap_pars_fragment += `
#ifdef STANDARD
  uniform sampler2D uSky; uniform mat4 uFromView; uniform vec3 uArm;                // uArm: which way the tonearm points, z: how steeply it is raised
  uniform float uStand; uniform vec3 uTableSky, uTableSun, uTopSky, uTopSun, uVinyl, uLabel, uRoom; uniform mat4 uSunAt; uniform vec4 uKeyFrom;      // what lies below a part, see below()
  #ifdef THE_TABLE
    #define KEY_SHADOW( lit ) min( lit, tableGets( ( uFromView * vec4( - vViewPosition, 1. ) ).xz ).a )
  #else
    #define KEY_SHADOW( lit ) lit
  #endif
  // what a point of the table gets of the light around it past the deck, see TableShade; past the map's edge all of it
  uniform sampler2D uTableShade;
  vec4 tableGets(vec2 at) {
    vec2 uv = at / vec2(${TABLE.w}., ${TABLE.d}.) + .5, in01 = smoothstep(vec2(0.), vec2(.12), min(uv, 1. - uv));
    return mix(vec4(1.), texture2D(uTableShade, uv), in01.x * in01.y);
  }
  vec3 tableSeen(vec2 at) { return tableGets(at).rgb; }
  // Where the deck stands, whatever lights the room: the last centimetres before its foot darken into the gap under it, on the lit side
  // too. Without that line a deck lit from the front hovers over its table.
  float footing(vec2 at) {
    vec2 q = abs(at) - vec2(${PL.w / 2 - .4}, ${PL.d / 2 - .4}); float s = length(max(q, 0.)) + min(max(q.x, q.y), 0.);
    return s > 0. ? 1. - .52 * exp(-s / 1.3) - .14 * exp(-s / 5.) : mix(.34, .03, smoothstep(0., 1.4, -s));
  }
  #ifdef AMONG_ARM
  // (compiled only into the materials of the parts that stand there: see buildArm)
  // The arm's bearing is a stack of parts on top of each other, more than a map from above can tell. Their shapes are
  // simple enough to ask directly how far it is to the nearest one: that gives the shade in every gap between
  // them, and what of the room a metal part still mirrors past its neighbours. q: cm from the pivot's foot on the deck.
  float rod(vec3 p, float r, float h) { vec2 d = abs(vec2(length(p.xz), p.y)) - vec2(r, h); return min(max(d.x, d.y), 0.) + length(max(d, 0.)); }
  float armParts(vec3 q) {
    vec3 l = vec3(dot(q.xz, uArm.xy), q.y - ${(ARM_Y - TOP).toFixed(2)}, dot(q.xz, vec2(-uArm.y, uArm.x)));
    l.y -= l.x * uArm.z;                                                    // raised, its weight dips: left level, the shape would swallow it and turn it black
    float d = min(rod(q - vec3(0., .2, 0.), 3.66, .22), rod(q - vec3(0., .92, 0.), 2.24, .46));                 // plate, collar
    d = min(d, min(rod(q - vec3(0., 1.6, 0.), 1.6, .22), rod(q - vec3(0., 2.6, 0.), .82, .95)));                 // scale, pillar
    d = min(d, min(rod(q - vec3(-2.75, 1.05, -1.6), .62, .62), rod(q - vec3(2.9, 1.2, 1.2), .27, .84)));         // anti-skate, cue post
    d = min(d, min(rod(l, 1.5, .82), rod(vec3(l.x, l.z, l.y + .2), .38, 1.88)));                                // bearing housing and its sides
    return min(d, min(rod(vec3(l.y, l.x + 5.4, l.z), 1.38, 1.4), rod(vec3(l.y, l.x - 3., l.z), .3, 7.5)));     // counterweight, shaft and tube
  }
  vec3 fromPivot(vec3 at) { return at - vec3(${PIV.x.toFixed(2)}, ${TOP.toFixed(2)}, ${PIV.z.toFixed(2)}); }
  bool amongArm(vec3 at) {
    vec3 q = fromPivot(at);
    return q.y > .42 && dot(q.xz, q.xz) < 72. && distance(at.xz, vec2(${C.x}., 0.)) > ${(REC.r + .5).toFixed(2)};
  }
  float armShade(vec3 q, vec3 n) {
    float shut = 0., far = .09, w = .34;
    for (int i = 0; i < 5; i++) { shut += w * max(0., 1. - min(armParts(q + n * far), q.y + n.y * far) / far); far *= 2.2; w *= .82; }
    return clamp(1. - 1.05 * shut, .06, 1.);
  }
  float armMirror(vec3 q, vec3 r, float rough) {
    float open = 1., t = .1;
    for (int i = 0; i < 9; i++) { float d = armParts(q + r * t); open = min(open, .5 + .5 * d / (t * (.05 + rough))); t += clamp(d, .1, .9); }
    return smoothstep(0., 1., open);
  }
  #endif
  #ifdef UNDER_RECORD
  // (compiled only into the mat, the platter's top and the record's edge)
  // The slot between the platter's rim and the record on its mat, a few millimetres high: seen from low down it opens and closes as the
  // pressing turns, and what lies in it gets next to no light, lamps included. uLaid: whether the record lies there.
  uniform float uLaid;
  float slot(vec3 at) {
    float h = at.y - ${MAT_Y.toFixed(2)}, r = distance(at.xz, vec2(${C.x}., 0.));
    float gets = r > 15.2 && h > .1 ? mix(.16, .8, smoothstep(0., ${(REC.t * .9).toFixed(3)}, h - ${MAT_T}))          // the record's edge
      : h > ${MAT_T - .03} ? .02 : h > .03 ? .1 : mix(.1, .9, smoothstep(0., .46, r - 15.15));                         // the mat under it, the mat's side, the platter's top
    return mix(1., gets, uLaid * step(r, 15.75) * smoothstep(-.12, -.03, h) * (1. - smoothstep(${(MAT_T + REC.t).toFixed(2)}, ${(MAT_T + REC.t + .06).toFixed(2)}, h)));
  }
  #endif
  float skySeen(vec3 facing) {
    vec3 at = (uFromView * vec4(-vViewPosition, 1.)).xyz, n = mat3(uFromView) * facing;
    vec2 sky = texture2D(uSky, vec2(at.x + n.x * .3, -at.z - n.z * .3) / vec2(${PL.w}., ${PL.d}.) + .5).rg;
    float seen;
    #ifdef AMONG_ARM
      if (amongArm(at)) seen = armShade(fromPivot(at), n); else
    #endif
    if (at.y > ${(REC_TOP - .3).toFixed(2)}) seen = mix(sky.g, 1., smoothstep(.1, 1.1, at.y - ${REC_TOP.toFixed(2)}));
    else if (at.y > ${(TOP - .5).toFixed(2)}) seen = mix(sky.r, 1., smoothstep(.7, 2.2, at.y - ${TOP.toFixed(2)}));
    else seen = mix(mix(.34, .66, uStand), 1., smoothstep(0., ${(TOP - .5).toFixed(2)}, at.y)) * mix(.08, 1., smoothstep(-.95, -.2, n.y))          // and the underside looks at nothing else
      * mix(.32, 1., smoothstep(1.15, 1.75, at.y));                                                                  // the base and the feet stand back under the plinth
    return seen;
  }
#endif
`;
THREE.ShaderChunk.aomap_fragment += `
#ifdef STANDARD
  #ifdef THE_TABLE
    vec3 fromSky = tableSeen((uFromView * vec4(-vViewPosition, 1.)).xz); float skyOpen = dot(fromSky, vec3(.2126, .7152, .0722));
  #else
    float skyOpen = skySeen(nonPerturbedNormal); vec3 fromSky = vec3(skyOpen);
  #endif
  reflectedLight.indirectDiffuse *= fromSky * ${FILL} * uRoom;
  #ifdef THE_TABLE
    { float foot = footing((uFromView * vec4(-vViewPosition, 1.)).xz); reflectedLight.indirectDiffuse *= foot; reflectedLight.directDiffuse *= foot; reflectedLight.directSpecular *= foot; skyOpen *= foot; }
  #endif
  float mirrorOpen = mix(1., skyOpen, .4 + .6 * material.roughness);
  #ifdef UNDER_RECORD
    float inSlot = slot((uFromView * vec4(-vViewPosition, 1.)).xyz);
    skyOpen *= inSlot; mirrorOpen *= inSlot;
    reflectedLight.indirectDiffuse *= inSlot; reflectedLight.directDiffuse *= inSlot; reflectedLight.directSpecular *= inSlot;
    #ifdef USE_SHEEN
      sheenSpecularDirect *= inSlot;                       // felt glows along its edge
    #endif
  #endif
  #ifdef AMONG_ARM
    vec3 at = (uFromView * vec4(-vViewPosition, 1.)).xyz, n = mat3(uFromView) * nonPerturbedNormal;
    if (amongArm(at)) mirrorOpen = mix(.12, 1., armMirror(fromPivot(at) + n * .04, reflect(mat3(uFromView) * -normalize(vViewPosition), n), material.roughness)) * mix(1., skyOpen, .55);
  #endif
  reflectedLight.indirectSpecular *= mirrorOpen;
  #if defined( USE_CLEARCOAT )
    clearcoatSpecularIndirect *= min(mirrorOpen, mix(1., skyOpen, .4));
  #endif
  #if defined( USE_SHEEN )
    sheenSpecularIndirect *= skyOpen;
  #endif
#endif
`;

// Lacquer shows what it stands on, metal shows little else, and a sunlit table throws its light back up the deck's sides. The
// picture of the room knows nothing of the things right beside a part, so where a reflection runs downward it is followed here to the
// first flat thing it meets: the record, the deck's top round the platter, or the table. Each is as bright as it is at
// that very spot, sun patches, leaf shadows and the shadows of the deck included. Compiled only into the metals and what
// stands below the top (MEETS_DECK, set in buildDeck): in every material it would cost a third more start-up time.
THREE.ShaderChunk.shadowmap_pars_fragment += `
#ifdef MEETS_DECK
  vec3 litSpot( vec3 at, float wide, vec3 sky, vec3 sun ) {             // wide: over how many centimetres
    #if NUM_SPOT_LIGHT_MAPS > 0
      vec4 c = uSunAt * vec4( at, 1. ); vec2 uv = c.xy / c.w;
      if ( all( lessThan( abs( uv - .5 ), vec2( .5 ) ) ) ) {
        vec4 P = uSpotSoft[ 0 ]; float part = wide / ${2 * SUN_R}., unit = P.y * .5;
        vec2 m = textureLod( spotShadowMap[ 0 ], uv, log2( max( 1., part * P.w ) ) ).rg;
        float d = c.w - P.x - .3 - ( m.x + 1. ) * unit, v = max( ( m.y - m.x * m.x ) * unit * unit, .01 );
        sky += sun * textureLod( spotLightMap[ 0 ], uv, log2( max( 1., part * 1024. ) ) ).r * ( d <= 0. ? 1. : v / ( v + d * d ) );
      }
    #endif
    return sky;
  }
  vec3 tableLight( vec2 at, float wide ) { return litSpot( vec3( at.x, 0., at.y ), wide, uTableSky * tableSeen( at ), uTableSun ); }
  // rgb: what the ray from \`here\` along \`r\` meets below it, a: whether it meets anything. The light is looked up once, for the
  // nearest of the three: as three lookups this takes some drivers half a minute to compile
  vec4 below( vec3 here, vec3 r, float rough ) {
    float dip = max( 1e-3, - r.y ), soft = .06 + rough * 1.3, run = here.y / dip, wide = .3 + run * soft;
    vec3 at = vec3( here.xz + r.xz * run, 0. ), sun = uTableSun, sky = uTableSky * tableSeen( at.xy );
    float met = uStand * ( 1. - smoothstep( 80., 190., run ) ), h = here.y - ${TOP.toFixed(2)};
    if ( h > .02 ) {
      float run2 = h / dip, wide2 = .1 + run2 * soft; vec2 p = here.xz + r.xz * run2, q = abs( p ) - vec2( ${PL.w / 2 - .3}, ${PL.d / 2 - .3} );
      float on = 1. - smoothstep( - wide2, wide2, max( q.x, q.y ) ), clear = smoothstep( - wide2, wide2, distance( p, vec2( ${C.x}., 0. ) ) - ${(PLATTER.r + .52).toFixed(2)} );
      sky = mix( sky, uTopSky * max( .05, clear * textureLod( uSky, vec2( p.x, - p.y ) / vec2( ${PL.w}., ${PL.d}. ) + .5, 0. ).r ), on );
      sun = mix( sun, uTopSun * clear, on ); met = mix( met, 1., on );
      if ( on > .5 ) { at = vec3( p, ${TOP.toFixed(2)} ); wide = wide2; }
    }
    h = here.y - ${REC_TOP.toFixed(2)};
    if ( h > .02 ) {
      float run3 = h / dip, wide3 = .1 + run3 * soft, ring = distance( here.xz + r.xz * run3, vec2( ${C.x}., 0. ) ), on = 1. - smoothstep( ${REC.r} - wide3, ${REC.r} + wide3, ring );
      sky = mix( sky, mix( uLabel, uVinyl, smoothstep( ${REC.label}. - wide3, ${REC.label}. + wide3, ring ) ), on );
      sun *= 1. - on; met = mix( met, 1., on );
    }
    return vec4( litSpot( at.xzy, wide, sky, sun ), met * smoothstep( .004, .05 + rough * .3, - r.y ) );
  }
#endif
`;
THREE.ShaderChunk.lights_fragment_maps += `
#if defined( MEETS_DECK ) && defined( USE_ENVMAP )
  {
    vec3 here = ( uFromView * vec4( - vViewPosition, 1. ) ).xyz;
    bool side = here.y < ${(TOP - .02).toFixed(2)};
    if ( metalnessFactor > .5 || ( side && uStand > 0. ) ) {
      vec3 n = mat3( uFromView ) * geometryNormal; float rough = material.roughness;
      #ifdef USE_CLEARCOAT
        n = mat3( uFromView ) * geometryClearcoatNormal; rough = material.clearcoatRoughness;
      #endif
      vec3 r = reflect( - ( mat3( uFromView ) * geometryViewDir ), n );
      vec4 met = below( here, normalize( mix( r, n, rough * rough ) ), rough );
      if ( metalnessFactor > .5 ) met.rgb = mix( vec3( dot( met.rgb, vec3( .2126, .7152, .0722 ) ) ), met.rgb, .5 );      // like the room's tint: halved, or a silver post on walnut turns to copper
      radiance = mix( radiance, met.rgb, met.a );
      #ifdef USE_CLEARCOAT
        clearcoatRadiance = mix( clearcoatRadiance, met.rgb, met.a );
      #endif
      if ( side ) {
        float low = ( .5 - .5 * n.y ) * uStand;
        iblIrradiance = iblIrradiance * ( 1. - .8 * low ) + 3.3 * low * tableLight( here.xz + n.xz * ( here.y * 1.7 + 2.5 ), 5. + here.y * 3. );
      }
    }
  }
#endif
`;

// ---------- generated textures ----------
function dataTex(w, h, data, { srgb = false, repeat = false } = {}) {
  const t = new THREE.DataTexture(data, w, h, THREE.RGBAFormat);
  t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
  t.wrapS = t.wrapT = repeat ? THREE.RepeatWrapping : THREE.ClampToEdgeWrapping;
  t.magFilter = THREE.LinearFilter;
  t.minFilter = THREE.LinearMipmapLinearFilter;
  t.generateMipmaps = true;
  t.needsUpdate = true;
  return t;
}

function noise1d(seed) {
  const n = 512, v = new Float32Array(n);
  let s = seed;
  for (let i = 0; i < n; i++) { s = (s * 16807) % 2147483647; v[i] = s / 2147483647; }
  return (x) => {
    const i = Math.floor(x), f = x - i, a = v[((i % n) + n) % n], b = v[(((i + 1) % n) + n) % n];
    return a + (b - a) * smooth(f);
  };
}

// The record's surface as data. What changes only with the radius (track gaps, the rolled edge, how rough the
// vinyl is and how strongly its grooves stretch a highlight) is one row of numbers looked up by radius, so
// it stays sharp at any zoom and costs next to nothing. r: roughness, g: strength of the grooves,
// b: slope of the surface, a: slope squared (once averaged into a pixel, their difference is roughness).
function recordProfile() {
  const N = 4096, half = THREE.DataUtils.toHalfFloat;
  const h = new Float32Array(N), rough = new Float32Array(N), an = new Float32Array(N), data = new Uint16Array(N * 4);
  const n1 = noise1d(7), n2 = noise1d(19), n3 = noise1d(43);
  const gaps = [13.45, 12.1, 10.85, 9.4, 8.2, 7.2];
  for (let i = 0; i < N; i++) {
    const r = (i / (N - 1)) * REC.r;
    let height = 0, ro, a;
    if (r < REC.label + .25) { ro = .45; a = 0; }                            // under the label
    else if (r < R_RUNOUT - .1) { ro = .15; a = .12; height = -.0006; }        // run-out, smooth
    else if (r < R_LEADIN) {
      const gap = gaps.reduce((m, g) => Math.min(m, Math.abs(r - g)), 9);
      const inGap = smooth(Math.max(0, Math.min(1, (gap - .05) / .06)));
      // passages of a side are louder or quieter, and a loud groove is wider and rougher to the light
      ro = .17 + inGap * (.13 + .09 * (n1(r * 5) - .5) + .07 * (n2(r * 29) - .5) + .08 * (n3(r * 110) - .5));
      a = .12 + .88 * inGap;
      height = -.0012 * inGap + .00025 * (n2(r * 23) - .5);
    } else if (r < REC.r - .32) { ro = .18; a = .3; }                          // lead-in land
    else {                                                                       // rolled edge bead
      const t = (r - (REC.r - .32)) / .32;
      height = .006 * Math.sin(t * Math.PI) - .01 * t * t; ro = .24; a = .1;
    }
    h[i] = height; rough[i] = ro; an[i] = a;
  }
  for (let i = 0; i < N; i++) {
    const slope = (h[Math.min(N - 1, i + 1)] - h[Math.max(0, i - 1)]) / (2 * REC.r / (N - 1)) * 4;
    data[i * 4] = half(rough[i]); data[i * 4 + 1] = half(an[i]); data[i * 4 + 2] = half(slope); data[i * 4 + 3] = half(slope * slope);
  }
  const t = new THREE.DataTexture(data, N, 1, THREE.RGBAFormat, THREE.HalfFloatType);
  t.magFilter = THREE.LinearFilter; t.minFilter = THREE.LinearMipmapLinearFilter; t.generateMipmaps = true; t.needsUpdate = true;
  return t;
}

// What changes around the turn as well, which is what makes the vinyl itself be seen turning. r: how loud the
// groove is just there (short arcs, a different one every turn, under longer phrases), g: a little dust.
// Plain arrays, so the same function runs in a worker (see inWorker).
function recordDetail(size) {
  const d = new Uint8Array(size * size * 2), c = size / 2, k = REC.r / c, tab = new Float32Array(256), mix = new Uint8Array(256);
  let s = 31;
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < 256; i++) { tab[i] = rnd(); mix[i] = i; }
  for (let i = 255; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)), m = mix[i]; mix[i] = mix[j]; mix[j] = m; }
  // value noise whose first axis closes on itself after m cells: one full turn
  const noise = (a, b, m) => {
    const ia = Math.floor(a), ib = Math.floor(b), fa = smooth(a - ia), fb = smooth(b - ib), i0 = ia % m, i1 = (ia + 1) % m;
    const t = (x, y) => tab[mix[(mix[x & 255] + y) & 255]];         // shuffled twice: a plain product repeats in stripes
    const p = t(i0, ib), q = t(i0, ib + 1);
    return (p + (t(i1, ib) - p) * fa) * (1 - fb) + (q + (t(i1, ib + 1) - q) * fa) * fb;
  };
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const dx = x + .5 - c, dy = y + .5 - c, r = Math.hypot(dx, dy) * k, o = (y * size + x) * 2;
      if (r > REC.r || r < REC.label) { d[o] = 128; continue; }
      const t = Math.atan2(dy, dx) / (2 * Math.PI) + .5;
      const beat = .55 * noise(t * 13, r * 60, 13) + .45 * noise(t * 41, r * 34 + 9, 41);
      const phrase = noise(t * 5, r * 4.2, 5);
      d[o] = 255 * Math.max(0, Math.min(1, .5 + (beat - .5) * .75 + (phrase - .5) * .55));
    }
  }
  const px = size / 2048;
  const speck = (x, y, w, v) => {
    const R = Math.ceil(w + 1);
    for (let j = -R; j <= R; j++) for (let i = -R; i <= R; i++) {
      const X = Math.round(x) + i, Y = Math.round(y) + j;
      if (X < 0 || Y < 0 || X >= size || Y >= size) continue;
      const o = (Y * size + X) * 2 + 1;
      d[o] = Math.max(d[o], 255 * v * Math.max(0, Math.min(1, w + .5 - Math.hypot(X - x, Y - y))));
    }
  };
  for (let i = 0; i < 240; i++) {
    const a = rnd() * Math.PI * 2, r = c * Math.sqrt(.12 + .87 * rnd());
    speck(c + Math.cos(a) * r, c + Math.sin(a) * r, (.4 + rnd() * rnd() * 1.1) * px, .2 + rnd() * .5);
  }
  for (let i = 0; i < 5; i++) {                       // a few fibres
    let a = rnd() * Math.PI * 2, r = c * (.4 + .55 * rnd()), x = c + Math.cos(a) * r, y = c + Math.sin(a) * r, b = rnd() * Math.PI * 2;
    const bend = (rnd() - .5) * .12;
    for (let j = 0; j < 26 + rnd() * 40; j++) { x += Math.cos(b) * px; y += Math.sin(b) * px; b += bend; speck(x, y, .4 * px, .28); }
  }
  return { size, d };
}

// Patterns worked out point by point take a quarter of a second on a fast desktop and seconds on a TV: they are computed
// in a worker from the same function, while the record shows plain vinyl until they arrive. `fn` may use only REC and smooth.
function inWorker(fn, arg) {
  const src = `const smooth = ${smooth};
const REC = ${JSON.stringify(REC)};
${fn}
onmessage = (e) => { const r = ${fn.name}(e.data); postMessage(r, [r.d.buffer]); };`;
  return new Promise((resolve) => {
    try {
      const url = URL.createObjectURL(new Blob([src], { type: 'text/javascript' }));
      const w = new Worker(url);
      const done = (d) => { resolve(d); w.terminate(); URL.revokeObjectURL(url); };
      w.onmessage = (e) => done(e.data);
      w.onerror = () => done(fn(arg));
      w.postMessage(arg);
    } catch { resolve(fn(arg)); }
  });
}

// Marbled vinyl: two colours of hot biscuit under the press flow outward and fold into each other, so the veins run from the
// label to the rim, wander, and never cross like brush strokes do.
function marbleMap({ size, colors }) {
  const d = new Uint8Array(size * size * 4), c = size / 2, tab = new Float32Array(256), mix = new Uint8Array(256);
  let s = 41;
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < 256; i++) { tab[i] = rnd(); mix[i] = i; }
  for (let i = 255; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)), m = mix[i]; mix[i] = mix[j]; mix[j] = m; }
  const noise = (a, b, m) => {
    const ia = Math.floor(a), ib = Math.floor(b), fa = smooth(a - ia), fb = smooth(b - ib), i0 = ((ia % m) + m) % m, i1 = (i0 + 1) % m;
    const t = (x, y) => tab[mix[(mix[x & 255] + y) & 255]], p = t(i0, ib), q = t(i0, ib + 1);
    return (p + (t(i1, ib) - p) * fa) * (1 - fb) + (q + (t(i1, ib + 1) - q) * fa) * fb;
  };
  const layers = [[6, 2.2, 1], [13, 5, .55], [29, 11, .3], [61, 24, .16]];
  const flow = (t, r, o) => { let v = 0, w = 0; for (const [m, q, k] of layers) { v += k * noise(t * m + o, r * q + o * 3, m); w += k; } return v / w; };
  const rgb = colors.map((h) => [1, 3, 5].map((k) => parseInt(h.slice(k, k + 2), 16)));
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const dx = x + .5 - c, dy = y + .5 - c, r = Math.hypot(dx, dy) / c, o = (y * size + x) * 4;
    d[o + 3] = 255;
    if (r > 1.01) continue;
    let t = Math.atan2(dy, dx) / 6.2831853 + .5;
    const fold = flow(t, r, 5) - .5, push = flow(t, r, 9) - .5;
    t += fold * .2 + r * .05;
    const n = flow(t, r * .8 + push * .5, 0), fine = flow(t, r * 1.7 + push, 17);
    const body = smooth(Math.max(0, Math.min(1, (n - .36) * 3.6))), vein = Math.max(0, 1 - Math.abs(n - .52) * 26) ** 1.5 + .6 * Math.max(0, 1 - Math.abs(fine - .5) * 40) * body;
    const v = Math.min(1, vein) * .92, shade = .9 + .2 * fine;
    for (let k = 0; k < 3; k++) d[o + k] = Math.min(255, (rgb[0][k] + (rgb[1][k] - rgb[0][k]) * body) * (1 - v) * shade + rgb[2][k] * v);
  }
  return { size, d };
}

// Circular brushing for machined round tops (knob, platter chamfer). three stretches a highlight along the
// direction given here; brushed or cut lines stretch it across themselves, so it points outward.
function circularAniso(size) {
  const d = new Uint8Array(size * size * 4), c = size / 2;
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const dx = x + .5 - c, dy = y + .5 - c, r = Math.hypot(dx, dy) || 1, o = (y * size + x) * 4;
    d[o] = (dx / r * .5 + .5) * 255; d[o + 1] = (dy / r * .5 + .5) * 255; d[o + 2] = 255; d[o + 3] = 255;
  }
  return dataTex(size, size, d);
}

// Diamond knurling, one tile per diamond: rows of small pyramids. The valleys between them see little light, which is
// what makes knurling read as cut metal and not as a printed pattern.
const KNURL_CM = .2;
function knurlMaps() {
  const S = 64, nrm = new Uint8Array(S * S * 4), tone = new Uint8Array(S * S * 4);
  const saw = (t) => Math.abs(t - Math.floor(t) - .5) * 2, high = (x, y) => Math.min(1, 1.25 * Math.min(saw((x + y) / S), saw((x - y) / S)));
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const o = (y * S + x) * 4, h = high(x, y);
    const nx = (high(x - 1, y) - high(x + 1, y)) * 9, ny = (high(x, y - 1) - high(x, y + 1)) * 9, l = Math.hypot(nx, ny, 1);
    nrm[o] = (nx / l * .5 + .5) * 255; nrm[o + 1] = (ny / l * .5 + .5) * 255; nrm[o + 2] = (1 / l * .5 + .5) * 255; nrm[o + 3] = 255;
    tone[o] = tone[o + 1] = tone[o + 2] = 255 * (.52 + .48 * smooth(Math.min(1, h * 1.6))); tone[o + 3] = 255;
  }
  const maps = { normal: dataTex(S, S, nrm, { repeat: true }), tone: dataTex(S, S, tone, { srgb: true, repeat: true }) };
  for (const t of [maps.normal, maps.tone]) { t.repeat.setScalar(1 / KNURL_CM); t.anisotropy = 8; }
  return maps;
}

// Powder coat: the fine orange-peel of baked black paint. One tile is a centimetre.
function powderNormal() {
  const S = 128, d = new Uint8Array(S * S * 4), h = new Float32Array(S * S);
  let s = 5;
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
  for (let k = 0; k < 900; k++) {                    // overlapping soft grains, wrapping round the tile
    const x = rnd() * S, y = rnd() * S, r = 2.5 + rnd() * 3.5, v = .4 + rnd() * .6, R = Math.ceil(r);
    for (let j = -R; j <= R; j++) for (let i = -R; i <= R; i++) {
      const q = 1 - (i * i + j * j) / (r * r);
      if (q > 0) { const o = ((Math.floor(y + j) + S) % S) * S + (Math.floor(x + i) + S) % S; h[o] = Math.max(h[o], v * q); }
    }
  }
  const at = (x, y) => h[((y + S) % S) * S + (x + S) % S];
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const o = (y * S + x) * 4, nx = (at(x - 1, y) - at(x + 1, y)) * .7, ny = (at(x, y - 1) - at(x, y + 1)) * .7, l = Math.hypot(nx, ny, 1);
    d[o] = (nx / l * .5 + .5) * 255; d[o + 1] = (ny / l * .5 + .5) * 255; d[o + 2] = (1 / l * .5 + .5) * 255; d[o + 3] = 255;
  }
  return dataTex(S, S, d, { repeat: true });
}

// A part as it comes off the lathe: its outline as [radius, height, rounding] from the foot outward, up and in to the
// axis, turned around y. No real edge is sharp: the rounding is what catches a line of light. Laid out in centimetres,
// around and along the outline, so brushing and knurling have one scale on every part and run the way the tool did.
function turned(line) {
  const widest = Math.max(...line.map((p) => p[0])), around = Math.round(12 + 44 * Math.sqrt(widest));        // as round as its size can show
  const dir = (a, b) => { const r = b[0] - a[0], y = b[1] - a[1], l = Math.hypot(r, y) || 1; return [r / l, y / l, l]; };
  const pts = [], put = (r, y, n) => pts.push([Math.max(0, r), y, n]);
  let cut = 0;
  for (let i = 0; i < line.length - 1; i++) {
    const a = line[i], b = line[i + 1], [r, y, len] = dir(a, b), n = [y, -r], next = line[i + 2], f = next ? b[2] || 0 : 0;
    const end = f ? Math.min(f, len * .49, dir(b, next)[2] * .49) : 0;
    put(a[0] + r * cut, a[1] + y * cut, n); put(b[0] - r * end, b[1] - y * end, n);
    cut = end;
    if (!end) continue;
    const [r2, y2] = dir(b, next), m = [y2, -r2];
    for (let k = 1; k < 4; k++) {
      const t = k / 4, u = 1 - t, p = u * u, q = 2 * u * t, w = t * t, nn = [n[0] * u + m[0] * t, n[1] * u + m[1] * t], l = Math.hypot(...nn) || 1;
      put((b[0] - r * end) * p + b[0] * q + (b[0] + r2 * end) * w, (b[1] - y * end) * p + b[1] * q + (b[1] + y2 * end) * w, [nn[0] / l, nn[1] / l]);
    }
  }
  const cm = BRUSH_CM * Math.max(1, Math.round(2 * Math.PI * widest / BRUSH_CM));     // whole tiles: no seam
  const pos = [], nor = [], tan = [], uv = [], idx = [], W = around + 1;
  let v = 0;
  pts.forEach(([r, y, n], j) => {
    if (j) v += Math.hypot(r - pts[j - 1][0], y - pts[j - 1][1]);
    for (let i = 0; i <= around; i++) {
      const a = i / around * 2 * Math.PI, c = Math.cos(a), s = Math.sin(a), o = j * W + i;
      pos.push(r * c, y, r * s); nor.push(n[0] * c, n[1], n[0] * s); tan.push(-s, 0, c, -1); uv.push(i / around * cm, v);
      if (j && i < around) idx.push(o - W, o, o - W + 1, o - W + 1, o, o + 1);
    }
  });
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
  g.setAttribute('tangent', new THREE.Float32BufferAttribute(tan, 4));             // the way the tool ran: worked out per triangle, a highlight falls into wedges
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); g.setIndex(idx);
  return g;
}

// Strobe dots around the platter rim (color map: light metal with darker raised dots, two rows).
function strobeMap() {
  const cv = document.createElement('canvas'); cv.width = 4096; cv.height = 64;
  const g = cv.getContext('2d');
  g.fillStyle = '#ffffff'; g.fillRect(0, 0, 4096, 64);
  g.fillStyle = 'rgba(0,0,0,.08)'; g.fillRect(0, 30, 4096, 2);
  for (const [rowY, count] of [[16, 183], [46, 180]]) {
    for (let i = 0; i < count; i++) {
      const x = (i + .5) * 4096 / count;
      const grad = g.createRadialGradient(x - 2, rowY - 2, 1, x, rowY, 7);
      grad.addColorStop(0, '#5a5a5a'); grad.addColorStop(.7, '#2a2a2a'); grad.addColorStop(1, 'rgba(40,40,40,0)');
      g.fillStyle = grad; g.beginPath(); g.arc(x, rowY, 7, 0, Math.PI * 2); g.fill();
    }
  }
  const t = new THREE.CanvasTexture(cv); t.colorSpace = THREE.SRGBColorSpace; t.wrapS = THREE.RepeatWrapping;
  return t;
}

// Soft contact shadow under the plinth.
// A blurred footprint of the plinth on the floor. The canvas keeps a margin of three blur radii on
// every side so the blur reaches zero before the edge; a cut-off blur ends in a hard grey line.
const SHADOW_CM_PER_PX = 45 / 372;                       // the 372 px rectangle is the 45 cm plinth
function contactShadow(blur = 26, grow = 0) {
  const pad = grow + blur * 3, w = 372 + pad * 2, h = 268 + pad * 2;
  const cv = document.createElement('canvas'); cv.width = Math.ceil(w); cv.height = Math.ceil(h);
  const g = cv.getContext('2d');
  g.filter = `blur(${blur}px)`; g.fillStyle = 'rgba(0,0,0,.9)';
  g.beginPath(); g.roundRect(pad - grow, pad - grow, 372 + grow * 2, 268 + grow * 2, 30 + grow); g.fill();
  const t = new THREE.CanvasTexture(cv); t.colorSpace = THREE.SRGBColorSpace;
  t.userData.size = [cv.width * SHADOW_CM_PER_PX, cv.height * SHADOW_CM_PER_PX];
  return t;
}

// ---------- room-matched lighting ----------
const BOX = { at: new THREE.Vector3(-18, 95, 22), w: 70, h: 46 };           // the overhead softbox, cm
const LINEAR = Float32Array.from({ length: 256 }, (_, i) => { const v = i / 255; return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; });
const srgbToLinear = (v) => LINEAR[v];
const chroma = (c) => { const m = Math.max(c[0], c[1], c[2], 1e-4); return new THREE.Color(c[0] / m, c[1] / m, c[2] / m); };

// Reads a room photo the way a lighting designer would: the room's overall tint and brightness, and
// the colour, side and height of its strongest light (window, lamp, fire): the brightest 4 % of pixels.
function analyseRoom({ image, flipY }) {
  const W = 64, H = 36, cv = document.createElement('canvas'); cv.width = W; cv.height = H;
  const g = cv.getContext('2d', { willReadFrequently: true });
  if (!flipY) { g.translate(0, H); g.scale(1, -1); }                          // decoded upside down for the GPU
  g.drawImage(image, 0, 0, W, H);
  const d = g.getImageData(0, 0, W, H).data, px = [], sum = [0, 0, 0];
  for (let i = 0; i < d.length; i += 4) {
    const c = [srgbToLinear(d[i]), srgbToLinear(d[i + 1]), srgbToLinear(d[i + 2])];
    const l = .2126 * c[0] + .7152 * c[1] + .0722 * c[2];
    px.push({ c, l, x: (i / 4) % W / (W - 1), y: Math.floor(i / 4 / W) / (H - 1) });
    sum[0] += c[0]; sum[1] += c[1]; sum[2] += c[2];
  }
  px.sort((a, b) => b.l - a.l);
  const top = px.slice(0, Math.round(px.length * .04)), bc = [0, 0, 0];
  let bx = 0, by = 0, bl = 0;
  for (const p of top) { bc[0] += p.c[0] * p.l; bc[1] += p.c[1] * p.l; bc[2] += p.c[2] * p.l; bx += p.x * p.l; by += p.y * p.l; bl += p.l; }
  const n = px.length, mean = [sum[0] / n, sum[1] / n, sum[2] / n];
  const brightness = .2126 * mean[0] + .7152 * mean[1] + .0722 * mean[2];
  // from what brightness on a thing in the photo shines by itself: in a white room most of the wall is as bright as a lamp in a dark one
  const shines = Math.max(.45, px[Math.round(n * .07)].l);
  return { ambient: chroma(mean), light: chroma(bc), side: bx / bl, height: by / bl, brightness, peak: bl / top.length, shines, room: new THREE.Vector3(...mean).lerp(new THREE.Vector3(1, 1, 1).multiplyScalar(brightness), .72) };
}

// The picture the deck reflects, drawn by the GPU. A room's photo is the wall behind the deck: it fills the
// hemisphere away from the viewer (its mirror image the other half), its edge rows stretch into ceiling and
// floor, and an inverse tone curve gives windows, lamps and fire back their real intensity. The studio's is a panorama and
// only turned. `fill` adds the overhead softbox and the light from behind, neither of which casts a shadow, for the
// tiers that do without them as lights. Every one has the same size: three builds that size into every shader, and another would compile the whole deck again.
function skyPicture(renderer, pmrem, { map, turn = null, fill = null, flip = false, shines = .45, room = new THREE.Vector3() }) {
  const W = 1024, target = new THREE.WebGLRenderTarget(W, W / 2, { type: THREE.HalfFloatType, depthBuffer: false });
  target.texture.mapping = THREE.EquirectangularReflectionMapping;
  const pass = new FullScreenQuad(new THREE.ShaderMaterial({
    uniforms: { map: { value: map }, shines: { value: shines }, room: { value: room }, turn: { value: (turn || 0) / (2 * Math.PI) }, boxAt: { value: BOX.at },
      box: { value: fill?.box || new THREE.Vector3() }, back: { value: fill?.back || new THREE.Vector3() }, backAt: { value: fill?.backAt || BOX.at } },
    defines: turn == null ? { PHOTO: 1, FLIP: flip ? 1 : 0 } : {},
    vertexShader: QUAD_VS,
    fragmentShader: `uniform sampler2D map; uniform float turn, shines; uniform vec3 room, box, boxAt, back, backAt; varying vec2 vUv;
      void main() {
        #ifdef PHOTO
          float y = 1. - vUv.y, u = FLIP == 1 ? abs(1. - 2. * vUv.x) : 1. - abs(1. - 2. * vUv.x);
          vec3 c = texture2D(map, vec2(u, 1. - clamp((y - .18) / .6, .01, .99)), 1.6).rgb;     // a little soft
          // walls stay as photographed (a little under, so black vinyl stays black); only the light
          // sources are expanded, up to 8x, which is what makes chrome and lacquer read as lit by them
          float l = dot(c, vec3(.2126, .7152, .0722)), e = smoothstep(shines, shines + .5, l);
          // the photos are graded warm; mirrored in full, that tint turns silver into brass. The eye (and a
          // camera's white balance) takes a good part of it away
          c = mix(vec3(l), c, .5);
          // ceiling and floor are darker than the lit wall: fade the stretched rows away from the photo
          float fade = y < .18 ? .22 + .5 * y / .18 : y > .78 ? .3 + .4 * (1. - (y - .78) / .22) : 1.;
          c *= .7 * fade * (1. + 7. * e);
          // the photo shows one side of the room. Mirrored, it would put a second window or fire behind the camera: there is only
          // the rest of the room, its walls a quiet, paler mix of all the light in the picture
          float front = smoothstep(-.15, .7, sin(6.2831853 * (vUv.x - .5)) * cos(3.1415927 * (vUv.y - .5)));
          c = mix(c, room * (.55 + .75 * vUv.y), .78 * front);
        #else
          // the plain room is a sweep of cream paper: from the horizon down the deck mirrors that, not the studio's dark floor
          float behind = smoothstep(.1, -.5, sin(6.2831853 * (vUv.x - .5)));
          vec3 c = mix(vec3(.5, .465, .41) * (1. + .5 * behind), min(texture2D(map, vec2(vUv.x + turn, vUv.y)).rgb, vec3(3.)), smoothstep(.42 + .16 * behind, .53 + .26 * behind, vUv.y));
        #endif
        float phi = (vUv.x - .5) * 6.2831853, th = (vUv.y - .5) * 3.1415927;
        vec3 dir = vec3(cos(th) * cos(phi), sin(th), cos(th) * sin(phi)), n = normalize(boxAt);
        vec3 right = normalize(cross(vec3(0., 1., 0.), n)), hit = dir * length(boxAt) / max(dot(dir, n), 1e-3) - boxAt;
        vec2 off = abs(vec2(dot(hit, right), dot(hit, cross(n, right)))) - vec2(${BOX.w / 2}., ${BOX.h / 2}.);
        vec2 in01 = 1. + off / vec2(${BOX.w / 2}., ${BOX.h / 2}.);
        c += box * step(0., dot(dir, n)) * (1. - smoothstep(-3., 3., off.x)) * (1. - smoothstep(-3., 3., off.y)) * (1.3 - .7 * smoothstep(0., 1.2, length(in01)));   // brightest in the middle
        c += back * smoothstep(.72, 1., dot(dir, normalize(backAt)));
        gl_FragColor = vec4(c, 1.);
      }`,
    depthTest: false, depthWrite: false,
  }));
  const was = renderer.getRenderTarget();
  renderer.setRenderTarget(target); pass.render(renderer); renderer.setRenderTarget(was);
  pass.material.dispose(); pass.dispose();
  return { target: pmrem.fromEquirectangular(target.texture), sky: target.texture, drop: () => target.dispose() };
}

// the studio rig the deck was lit with before rooms had a say; also the plain backdrop's
const STUDIO_RIG = {
  key: new THREE.Color('#fff1df'), keyI: 2.3, keyPos: new THREE.Vector3(-48, 62, 30), keyNear: new THREE.Vector3(-48, 62, 30),
  rim: new THREE.Color('#dfe8ff'), rimI: .55, rimPos: new THREE.Vector3(40, 45, -50),
  box: new THREE.Color('#fff4e6'), boxI: 4.2, env: .9, flicker: 0, wide: KEY_SIZE, near: 300, tint: new THREE.Color(1, 1, 1),
  sun: new THREE.Color('#ffd9a8'), sunI: 0, sunPos: new THREE.Vector3(-80, 60, 10),
};
const up = (p) => p.y / p.length();
// light falling on an upward surface without the sun, as three's lights would lay it there (softbox: 70 x 46 cm at 1 m)
function lightOnTop(r) {
  const lit = r.tint.clone().multiplyScalar(r.env * .16 * FILL), light = (c, k) => { lit.r += c.r * k / Math.PI; lit.g += c.g * k / Math.PI; lit.b += c.b * k / Math.PI; };
  light(r.key, r.keyI * up(r.keyPos)); light(r.rim, r.rimI * up(r.rimPos) * FILL * FILL_BOX); light(r.box, r.boxI * .3 * FILL * FILL_BOX);
  return lit;
}
// A place in the photo's own terms (x right, y up, z toward the camera, cm from the deck) in the deck's: the camera stands a little to
// one side of it, and on the other with everything mirrored.
function inView([x, y, z], side, far) {
  const a = side * 16 * Math.PI / 180, c = Math.cos(a), d = Math.sin(a);
  return new THREE.Vector3(x * side * c + z * d, y, z * c - x * side * d).setLength(far);
}
const cloneRig = (r) => ({ ...r, key: r.key.clone(), keyPos: r.keyPos.clone(), keyNear: r.keyNear.clone(), rim: r.rim.clone(), rimPos: r.rimPos.clone(), box: r.box.clone(), sun: r.sun.clone(), sunPos: r.sunPos.clone(), tint: r.tint.clone() });

// Cookies for a room's window light: what the sun passes through before it lands on the deck, drawn in centimetres as it falls there.
// White lets light through, black blocks it. The further off a thing hangs, the softer its shadow: twigs are drawn in
// three layers, near ones crisp, the ones behind them wide and pale.
function goboTexture(kind) {
  const S = 1024, W = 2 * SUN_R, k = S / W, cv = document.createElement('canvas'); cv.width = cv.height = S;
  let g = cv.getContext('2d'); const soft = (cm) => { g.filter = `blur(${(cm * k).toFixed(1)}px)`; };
  g.fillStyle = '#000'; g.fillRect(0, 0, S, S);
  g.scale(k, k); g.translate(SUN_R, SUN_R);
  g.fillStyle = '#fff';
  let seed = 11;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647, off = (v) => (rnd() - .5) * 2 * v;
  if (kind === 'blinds') {                 // wooden blinds: even slats, a hair of the cord ladder
    // the cookie is seen from the light, which stands to the deck's side: columns here land on the
    // deck as bands running left to right, like the ones the blinds throw on the wall in the photo
    soft(.6);
    for (let x = -SUN_R + 1; x < SUN_R; x += 10.6) g.fillRect(x, -SUN_R, 6.5, W);
    g.fillStyle = '#000'; soft(.25);
    for (const y of [-25, 27]) g.fillRect(-SUN_R, y, W, .7);
  } else if (kind === 'panes') {           // a deep window: panes and a thick mullion
    soft(1.1);
    for (const x of [-114, -57, 2.7, 59]) for (const y of [-114, -57, 2.7, 59]) g.fillRect(x, y, 54, 54);
  } else {                                 // sun through a tree outside: olive twigs, or the broad leaves of a climber
    const olive = kind === 'olive', page = g;
    g.fillRect(-SUN_R, -SUN_R, W, W);
    const leaf = (x, y, a, len, wide) => {
      g.save(); g.translate(x, y); g.rotate(a); g.scale(1, .55 + .45 * rnd());                 // seen more or less edge on
      g.beginPath(); g.moveTo(0, 0);
      if (olive) { g.quadraticCurveTo(len * .42, -wide, len, 0); g.quadraticCurveTo(len * .42, wide, 0, 0); }
      else { g.bezierCurveTo(-len * .12, -wide * 1.15, len * .5, -wide * 1.2, len, 0); g.bezierCurveTo(len * .5, wide * 1.2, -len * .12, wide * 1.15, 0, 0); }
      g.fill(); g.restore();
    };
    const twig = (x, y, a, long, depth = 0) => {
      const step = olive ? 2.1 : 5.4, bend = off(.02);
      for (let at = 0, side = 1; at < long; at += step, side = -side) {
        const nx = x + Math.cos(a) * step, ny = y + Math.sin(a) * step, tip = 1 - .45 * at / long;
        g.lineWidth = (olive ? .42 : .5) * tip; g.beginPath(); g.moveTo(x, y); g.lineTo(nx, ny); g.stroke();
        x = nx; y = ny; a += bend + off(.09);
        for (const d of olive ? [side, -side] : [side]) if (rnd() < .88) leaf(x, y, a + d * (.55 + rnd() * .6), (olive ? 4.2 + rnd() * 3 : 7 + rnd() * 5) * tip, (olive ? .75 : 3.6) * tip * (.8 + rnd() * .4));
        if (!depth && rnd() < (olive ? .2 : .1)) twig(x, y, a + side * (.5 + rnd() * .4), long * .45, 1);
      }
    };
    // [blur, how dark, twigs as x, y, direction, length]: from two sides, the middle left open for the sun
    const far = [[-74, -40, .5, 60], [70, -66, 2.5, 60], [-60, 62, -.7, 54], [66, 40, -2.7, 58], [-10, -78, 1.2, 40]];
    const mid = [[-80, 6, .16, 62], [-52, -76, 1.0, 58], [78, 8, 3.0, 50], [30, 80, -1.9, 46], [76, -30, 2.75, 60]];
    const near = [[-78, -18, .34, 74], [-20, -80, 1.35, 52], [80, -8, 2.9, 44], [-70, 46, -.32, 50], [52, 76, -2.1, 44]];
    for (const [blur, dark, twigs] of [[1.5, .42, far], [.75, .66, mid], [.34, .84, near]]) {
      // a layer is drawn sharp and blurred once as a whole: leaf by leaf it takes twenty seconds
      const sheet = document.createElement('canvas'); sheet.width = sheet.height = S;
      g = sheet.getContext('2d'); g.setTransform(page.getTransform()); g.lineCap = 'round';
      for (const [x, y, a, long] of twigs) twig(x, y, a, long);
      page.save(); page.setTransform(1, 0, 0, 1, 0, 0); page.filter = `blur(${((olive ? blur : blur * 1.5) * k).toFixed(1)}px)`; page.globalAlpha = dark;
      page.drawImage(sheet, 0, 0); page.restore();
    }
  }
  const t = new THREE.CanvasTexture(cv);
  t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4;
  return t;
}

// The studio in a few strokes, for the first moments and for when the photograph does not arrive: dim warm walls, a tall
// window where the key light stands and a low lamp across from it. Metal needs that contrast to read as metal.
function drawnStudio() {
  const W = 128, H = 64, half = THREE.DataUtils.toHalfFloat, data = new Uint16Array(W * H * 4);
  const spot = (x, y, at, up, w, h) => { const dx = ((x - at + 1.5) % 1) - .5; return Math.exp(-((dx / w) ** 2) - ((y - up) / h) ** 2); };
  for (let i = 0; i < W * H; i++) {
    const x = (i % W + .5) / W, y = (Math.floor(i / W) + .5) / H;
    const wall = .1 + .22 * y, window = 7 * spot(x, y, .736, .72, .05, .11), lamp = 2.2 * spot(x, y, .2, .6, .035, .06);
    [wall * 1.08 + window + lamp, wall + window * .97 + lamp * .8, wall * .88 + window * .9 + lamp * .52, 1].forEach((v, k) => { data[i * 4 + k] = half(v); });
  }
  const t = new THREE.DataTexture(data, W, H, THREE.RGBAFormat, THREE.HalfFloatType);
  t.wrapS = THREE.RepeatWrapping; t.magFilter = t.minFilter = THREE.LinearFilter; t.needsUpdate = true;
  return t;
}

// Linear brushing for flat machined parts: strokes of limited length along u, close in roughness to their
// neighbours. One tile is BRUSH_CM of metal.
const BRUSH_CM = 6;
function brushedMaps() {
  const W = 512, H = 1024, v = new Float32Array(W * H), rgh = new Uint8Array(W * H * 4), nrm = new Uint8Array(W * H * 4);
  let s = 9;
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
  for (let y = 0; y < H; y++) {
    const x0 = Math.floor(rnd() * W), first = rnd();
    let x = 0, a = first;
    while (x < W) {
      const len = 60 + Math.floor(rnd() * 320), b = x + len >= W ? first : rnd();     // the row closes on itself
      for (let i = 0; i < len && x < W; i++, x++) v[y * W + (x + x0) % W] = a + (b - a) * smooth(Math.max(0, (i - len + 40) / 40));
      a = b;
    }
  }
  const at = (x, y) => v[((y + H) % H) * W + x];
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const o = (y * W + x) * 4, m = .5 * at(x, y) + .25 * at(x, y - 1) + .25 * at(x, y + 1);
    rgh[o] = rgh[o + 1] = rgh[o + 2] = 255 * (.7 + (m - .5) * .34); rgh[o + 3] = 255;
    const ny = (at(x, y - 1) - at(x, y + 1)) * .16, l = Math.hypot(ny, 1);
    nrm[o] = 128; nrm[o + 1] = (ny / l * .5 + .5) * 255; nrm[o + 2] = (1 / l * .5 + .5) * 255; nrm[o + 3] = 255;
  }
  const maps = { rough: dataTex(W, H, rgh, { repeat: true }), normal: dataTex(W, H, nrm, { repeat: true }) };
  for (const t of [maps.rough, maps.normal]) t.repeat.setScalar(1 / BRUSH_CM);
  return maps;
}

// The dead wax between the last song and the label: the run-out groove winding in to its closed loop, and
// the matrix number scratched in by hand when the lacquer was cut.
const RUNOUT_R = R_RUNOUT + .05;
function runoutTexture() {
  const S = 1024, cv = document.createElement('canvas'); cv.width = cv.height = S;
  const g = cv.getContext('2d'), k = S / 2 / RUNOUT_R;                       // px per cm
  g.fillStyle = '#000'; g.fillRect(0, 0, S, S);
  g.translate(S / 2, S / 2);
  g.strokeStyle = '#fff'; g.lineWidth = 1.5;
  const lock = REC.label + .42, turns = 2.4;
  g.beginPath();
  for (let i = 0; i <= 600; i++) {
    const t = i / 600, a = t * turns * Math.PI * 2, r = (R_RUNOUT - (R_RUNOUT - lock) * t) * k;
    g.lineTo(Math.cos(a) * r, Math.sin(a) * r);
  }
  g.stroke();
  g.beginPath(); g.arc(0, 0, lock * k, 0, Math.PI * 2); g.stroke();
  g.font = '500 23px "Segoe Print", "Bradley Hand", "Comic Sans MS", cursive'; g.fillStyle = 'rgba(255,255,255,.85)';
  g.textAlign = 'center'; g.textBaseline = 'middle';
  let s = 77;
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647 - .5;
  const R = (REC.label + .9) * k;
  for (const [text, at] of [['CRK-33-001-A1', -.5], ['\u25B3', 1.9]]) {
    [...text].forEach((ch, i) => {
      g.save(); g.rotate(at + i * 16 / R); g.translate(0, -R + rnd() * 3); g.rotate(rnd() * .16); g.fillText(ch, 0, 0); g.restore();
    });
  }
  const t = new THREE.CanvasTexture(cv); t.anisotropy = 8;
  return t;
}

// a soft round falloff: the light an indicator lamp spills on the panel around it
function glowTexture() {
  const S = 64, cv = document.createElement('canvas'); cv.width = cv.height = S;
  const g = cv.getContext('2d'), gr = g.createRadialGradient(S / 2, S / 2, 0, S / 2, S / 2, S / 2);
  for (let i = 0; i <= 8; i++) { const t = i / 8, v = Math.round(255 * ((1 - t) ** 2.6)); gr.addColorStop(t, `rgb(${v},${v},${v})`); }
  g.fillStyle = gr; g.fillRect(0, 0, S, S);
  return new THREE.CanvasTexture(cv);
}

// honed stone or poured concrete from near: clouds, fine speckle and a few open pits
function stoneGrain() {
  const S = 512, d = new Uint8Array(S * S * 4), tab = new Float32Array(4096);
  let s = 17;
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < 4096; i++) tab[i] = rnd();
  const noise = (x, y, m) => { const i = Math.floor(x), j = Math.floor(y), a = smooth(x - i), b = smooth(y - j), t = (u, v) => tab[((u % m) * 57 + (v % m) * 131 + m * 7) & 4095]; return (t(i, j) * (1 - a) + t(i + 1, j) * a) * (1 - b) + (t(i, j + 1) * (1 - a) + t(i + 1, j + 1) * a) * b; };
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    let v = 0, w = 0;
    for (const [m, k] of [[9, 1], [23, .8], [61, .7], [170, .9]]) { v += k * noise(x / S * m, y / S * m, m); w += k; }
    const pit = noise(x / S * 90, y / S * 90, 90) > .93 ? .35 : 0, g = 255 * Math.max(0, .5 + (v / w - .5) * 1.1 - pit);
    d.set([g, g, g, 255], (y * S + x) * 4);
  }
  return dataTex(S, S, d, { repeat: true });
}

// an indicator's light behind its dome, from the top down to the rim
function domeGlow() {
  const d = new Uint8Array(32 * 4);
  for (let i = 0; i < 32; i++) { const t = i / 31, v = 255 * (.12 + .88 * smooth(Math.max(0, Math.min(1, (t - .08) / .8)))); d.set([v, v, v, 255], i * 4); }
  return dataTex(1, 32, d, { srgb: true });
}

// The plinth's veneer in centimetres, cut the way a cabinet maker does: the top's grain runs on over the front edge, and from
// the front the same leaf goes on round the corners, so the grain of a side lies level too. Folded down from the top
// it stood upright there, and the end of the plinth looked like a row of little boards.
function veneerUV(geo, w, h, d, r) {
  const p = geo.attributes.position, uv = geo.attributes.uv, face = p.count / 6;
  const e = r * (1 - Math.SQRT1_2), X = w / 2 - e, Y = h / 2 - e, Z = d / 2 - e;   // where two faces meet on the rounding
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), y = p.getY(i), z = p.getZ(i), side = Math.floor(i / face), down = Y - y;
    if (side === 0) uv.setXY(i, X + Z - z, -Z - down);
    else if (side === 1) uv.setXY(i, -X - Z + z, -Z - down);
    else if (side === 4) uv.setXY(i, x, -Z - down);
    else if (side === 5) uv.setXY(i, x, Z + down);
    else uv.setXY(i, x, -z);
  }
  return geo;
}
// a disc cut from a sheet: the sheet's pattern runs over its top, and round its edge at the same scale
function discUV(geo, cm = 30) {
  const p = geo.attributes.position, n = geo.attributes.normal, uv = geo.attributes.uv;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), z = p.getZ(i);
    if (Math.abs(n.getY(i)) > .5) uv.setXY(i, x / cm + .5, -z / cm + .5); else uv.setXY(i, uv.getX(i) * Math.round(2 * Math.PI * Math.hypot(x, z) / cm), p.getY(i) / cm);
  }
  return geo;
}
// a small box in centimetres too, so brushing has the same grain on every part
function boxUV(geo, w, h, d) {
  const uv = geo.attributes.uv, face = uv.count / 6;
  for (let i = 0; i < uv.count; i++) {
    const side = Math.floor(i / face), [a, b] = side < 2 ? [d, h] : side < 4 ? [w, d] : [w, h];
    uv.setXY(i, uv.getX(i) * a, uv.getY(i) * b);
  }
  return geo;
}

// No machined face is dead flat: it is crowned a degree or two by its polishing, and that is what makes a highlight
// roll across it instead of filling it with one tone. Bends the normals of the faces looking along `up`
// ('y' or 'z'), in proportion to the distance from the middle, so the shape itself stays as it is.
function crown(geo, up, bend) {
  const p = geo.attributes.position, n = geo.attributes.normal, axes = ['x', 'y', 'z'], U = axes.indexOf(up);
  geo.computeBoundingBox();
  const b = geo.boundingBox, mid = b.min.clone().lerp(b.max, .5), half = b.max.clone().sub(mid);
  for (let i = 0; i < p.count; i++) {
    if (Math.abs(n.getComponent(i, U)) < .95) continue;
    for (const [axis, k] of Object.entries(bend)) { const A = axes.indexOf(axis); n.setComponent(i, A, n.getComponent(i, A) + k * (p.getComponent(i, A) - mid.getComponent(A)) / half.getComponent(A)); }
  }
  return geo;
}

// Parts that never move apart and share a material become one mesh. A turntable is some 150 parts, and
// each would be a draw call in the picture, in the occlusion and in every shadow map. Anything marked
// `live` (with all it carries) moves on its own and is left alone. Parts far apart stay separate: the stylus
// lamp's shadow is redrawn every frame and looks at the front half only.
function fuse(root) {
  root.updateWorldMatrix(true, true);
  const far = (m) => { const e = m.matrixWorld.elements; return e[14] < -6 ? 'back' : e[13] < TOP - 1 ? 'under' : ''; };
  const inv = root.matrixWorld.clone().invert(), sets = new Map();
  (function walk(o) {
    for (const c of o.children) {
      if (c.userData.live) continue;
      if (c.isMesh) {
        const key = [c.material.uuid, c.castShadow, c.receiveShadow, c.renderOrder, c.userData.act || '', far(c), Object.keys(c.geometry.attributes).sort()].join();
        sets.has(key) ? sets.get(key).push(c) : sets.set(key, [c]);
      }
      walk(c);
    }
  })(root);
  for (const list of sets.values()) {
    if (list.length < 2) continue;
    const geos = list.map((m) => {
      const g = m.geometry.clone().applyMatrix4(inv.clone().multiply(m.matrixWorld));
      if (!g.index) g.setIndex(new THREE.BufferAttribute(Uint32Array.from({ length: g.attributes.position.count }, (_, i) => i), 1));
      return g;
    });
    const one = new THREE.Mesh(mergeGeometries(geos), list[0].material);
    const { castShadow, receiveShadow, renderOrder } = list[0];
    Object.assign(one, { castShadow, receiveShadow, renderOrder });
    if (list[0].userData.act) one.userData.act = list[0].userData.act;
    for (const g of geos) g.dispose();
    for (const m of list) {
      for (const c of [...m.children]) root.attach(c);
      m.removeFromParent(); m.geometry.dispose();
    }
    root.add(one);
  }
}

// No sprayed lacquer is a perfect mirror: it lies in shallow waves a few millimetres long, which is what makes a
// reflection in it look wet and not computed. Tiles.
function lacquerWaves() {
  const S = 256, d = new Uint8Array(S * S * 4), waves = [];
  let s = 13;
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < 26; i++) { const a = rnd() * 6.283, f = 5 + rnd() * 13; waves.push([Math.round(Math.cos(a) * f), Math.round(Math.sin(a) * f), rnd() * 6.283]); }
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    let nx = 0, ny = 0;
    for (const [fx, fy, p] of waves) { const c = Math.cos(6.283185 * (fx * x + fy * y) / S + p) / 26; nx += c * fx; ny += c * fy; }
    d.set([(nx * .1 + .5) * 255, (ny * .1 + .5) * 255, 255, 255], (y * S + x) * 4);
  }
  const t = dataTex(S, S, d, { repeat: true }); t.repeat.setScalar(1 / 9);
  return t;
}

// Fine swirl marks and hairline scratches in a clear coat (values multiply clearcoatRoughness).
function scratchMap() {
  const S = 1024, cv = document.createElement('canvas'); cv.width = cv.height = S;
  const g = cv.getContext('2d');
  g.fillStyle = 'rgb(150,150,150)'; g.fillRect(0, 0, S, S);
  let s = 21;
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
  g.lineCap = 'round';
  for (let i = 0; i < 520; i++) {
    const x = rnd() * S, y = rnd() * S, r = 40 + rnd() * 260, a = rnd() * Math.PI * 2, len = .1 + rnd() * .5;
    g.strokeStyle = `rgba(255,255,255,${.12 + rnd() * .3})`; g.lineWidth = .6 + rnd() * .9;
    g.beginPath(); g.arc(x, y, r, a, a + len); g.stroke();
  }
  for (let i = 0; i < 70; i++) {
    const x = rnd() * S, y = rnd() * S, a = rnd() * Math.PI, l = 20 + rnd() * 120;
    g.strokeStyle = `rgba(255,255,255,${.25 + rnd() * .35})`; g.lineWidth = .7;
    g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.cos(a) * l, y + Math.sin(a) * l); g.stroke();
  }
  const t = new THREE.CanvasTexture(cv); t.wrapS = t.wrapT = THREE.RepeatWrapping;
  return t;
}

// Printing on the deck may start before the web fonts have arrived: everything is drawn at once with what is
// there, and again with the real letters.
const webFonts = Promise.all(['600 56px "Inter"', '600 30px "JetBrains Mono"'].map((f) => document.fonts?.load(f))).catch(() => { /* the fallbacks stay */ });
function printed(w, h, draw) {
  const cv = document.createElement('canvas'); cv.width = w; cv.height = h;
  const g = cv.getContext('2d'), t = new THREE.CanvasTexture(cv);
  draw(g);
  webFonts.then(() => { g.setTransform(1, 0, 0, 1, 0, 0); draw(g); t.needsUpdate = true; });
  return t;
}

// Silkscreen / engraving text: a mask, white where there is ink; the colour is the material's.
function textTexture(text, { px = 64, weight = 600, spacing = .18, w = 512, h = 128 } = {}) {
  const t = printed(w, h, (g) => {
    g.fillStyle = '#000'; g.fillRect(0, 0, w, h);
    g.fillStyle = '#fff'; g.textAlign = 'center'; g.textBaseline = 'middle';
    g.font = `${weight} ${px}px "Inter", "Segoe UI", sans-serif`;
    if ('letterSpacing' in g) g.letterSpacing = `${spacing * px}px`;
    g.fillText(text, (w + spacing * px) / 2, h / 2 + 2);
  });
  t.anisotropy = 8;
  return t;
}

// Counterweight scale: ticks every 0.25 g with longer marks and numbers each gram.
function scaleRingTexture() {
  const t = printed(2048, 96, (g) => {
    g.fillStyle = '#141414'; g.fillRect(0, 0, 2048, 96);
    g.fillStyle = '#e9e4da'; g.textAlign = 'center'; g.font = '600 26px "Inter", sans-serif';
    for (let i = 0; i < 80; i++) {
      const x = (i + .5) * 2048 / 80, big = i % 4 === 0;
      g.fillRect(x - 1.5, 0, 3, big ? 34 : 18);
      if (big) g.fillText(String((i / 4) % 10), x, 70);
    }
  });
  t.colorSpace = THREE.SRGBColorSpace; t.wrapS = THREE.RepeatWrapping; t.anisotropy = 8;
  return t;
}

const easeInOutCubic = (t) => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
const easeOutCubic = (t) => 1 - Math.pow(1 - t, 3);
const quintic = (t) => t * t * t * (t * (6 * t - 15) + 10);           // minimum-jerk profile
const travelTime = (d) => Math.max(.7, Math.min(3.2, .5 + Math.abs(d) / 16));
const easeOutBack = (t, k = 1.4) => 1 + (k + 1) * Math.pow(t - 1, 3) + k * Math.pow(t - 1, 2);

// ---------- label printing ----------
// Uncoated label paper: warm off-white with fine fibre noise.
let paperImg = null;
function paper() {
  if (paperImg) return paperImg;
  const S = 1024, cv = document.createElement('canvas'); cv.width = cv.height = S;
  const g = cv.getContext('2d');
  g.fillStyle = '#ece5d6'; g.fillRect(0, 0, S, S);
  const img = g.getImageData(0, 0, S, S), d = img.data;
  let s = 5;
  for (let i = 0; i < d.length; i += 4) {
    s = (s * 16807) % 2147483647;
    const n = (s / 2147483647 - .5) * 10;
    d[i] += n; d[i + 1] += n; d[i + 2] += n * .9;
  }
  g.putImageData(img, 0, 0);
  g.globalAlpha = .05; g.strokeStyle = '#7a6a55';
  for (let i = 0; i < 900; i++) {
    s = (s * 16807) % 2147483647; const x = (s / 2147483647) * S;
    s = (s * 16807) % 2147483647; const y = (s / 2147483647) * S;
    s = (s * 16807) % 2147483647; const a = (s / 2147483647) * Math.PI;
    g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.cos(a) * 9, y + Math.sin(a) * 9); g.stroke();
  }
  g.globalAlpha = 1;
  return (paperImg = cv);
}
// Keeps the last few of something and lets go of the oldest: a page on a TV runs for days, through
// hundreds of covers and every room and body.
class Recent extends Map {
  constructor(max, drop) { super(); this.max = max; this.drop = drop; }
  get(k) { const v = super.get(k); if (v !== undefined) { this.delete(k); super.set(k, v); } return v; }
  set(k, v) {
    super.set(k, v);
    while (this.size > this.max) { const [old, was] = this.entries().next().value; this.delete(old); this.drop?.(was); }
    return this;
  }
}
const imageCache = new Recent(12);
function loadImage(url) {
  if (!url) return Promise.resolve(null);
  if (!imageCache.has(url)) {
    imageCache.set(url, new Promise((resolve) => {
      const img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = () => resolve(img.naturalWidth > 120 ? img : null);
      img.onerror = () => resolve(null);
      img.src = url;
    }));
  }
  return imageCache.get(url);
}

function drawCover(g, img, x, y, s) {
  const iw = img.naturalWidth, ih = img.naturalHeight, side = Math.min(iw, ih);
  g.drawImage(img, (iw - side) / 2, (ih - side) / 2, side, side, x, y, s, s);
}

function arcText(g, text, r, centerAngle, size, weight, color, inward) {
  g.save();
  g.font = `${weight} ${size}px "JetBrains Mono", "Cascadia Mono", monospace`;
  g.fillStyle = color; g.textAlign = 'center'; g.textBaseline = 'middle';
  const chars = [...text]; const spacing = size * .72;
  const total = (chars.length - 1) * spacing / r;
  chars.forEach((ch, i) => {
    const a = inward ? centerAngle + total / 2 - i * spacing / r : centerAngle - total / 2 + i * spacing / r;
    g.save(); g.rotate(a); g.translate(0, inward ? r : -r); g.rotate(inward ? Math.PI : 0);
    g.fillText(ch, 0, 0); g.restore();
  });
  g.restore();
}

// Returns { texture, color, img }; color is the cover's average color (album pressing, room light).
async function printLabel({ art, artFallback, title, artist, rpm }) {
  const S = 1024, cv = document.createElement('canvas'); cv.width = cv.height = S;
  const g = cv.getContext('2d');
  const img = (await loadImage(art)) || (await loadImage(artFallback));
  g.save(); g.beginPath(); g.arc(S / 2, S / 2, S / 2, 0, Math.PI * 2); g.clip();
  g.drawImage(paper(), 0, 0, S, S);
  let color = null;
  if (img) {
    g.filter = 'saturate(.92) contrast(.96)';
    drawCover(g, img, 0, 0, S);
    g.filter = 'none';
    g.globalCompositeOperation = 'multiply'; g.globalAlpha = .5;            // ink soaked into paper
    g.drawImage(paper(), 0, 0, S, S);
    g.globalCompositeOperation = 'source-over'; g.globalAlpha = 1;
    const s = document.createElement('canvas'); s.width = s.height = 8;
    const sg = s.getContext('2d'); drawCover(sg, img, 0, 0, 8);
    const px = sg.getImageData(0, 0, 8, 8).data; let r = 0, gg = 0, b = 0;
    for (let i = 0; i < px.length; i += 4) { r += px[i]; gg += px[i + 1]; b += px[i + 2]; }
    color = `rgb(${Math.round(r / 64)}, ${Math.round(gg / 64)}, ${Math.round(b / 64)})`;
  } else {
    g.translate(S / 2, S / 2);
    arcText(g, (title || 'side a').toLowerCase().slice(0, 30), 330, 0, 36, 600, 'rgba(36,30,24,.86)', false);
    arcText(g, (artist || '').toLowerCase().slice(0, 34), 350, Math.PI, 26, 500, 'rgba(36,30,24,.55)', true);
    g.font = '600 30px "JetBrains Mono", monospace'; g.fillStyle = 'rgba(30,26,22,.7)'; g.textAlign = 'center';
    g.fillText(rpm === 45 ? '45 rpm' : rpm === 78 ? '78 rpm' : '33⅓ rpm', 0, 200);
    g.setTransform(1, 0, 0, 1, 0, 0);
  }
  // stamper ring, pressing edge and spindle hole
  g.lineWidth = 3; g.strokeStyle = 'rgba(0,0,0,.13)'; g.beginPath(); g.arc(S / 2, S / 2, S * .36, 0, Math.PI * 2); g.stroke();
  g.lineWidth = 2; g.strokeStyle = 'rgba(255,255,255,.18)'; g.beginPath(); g.arc(S / 2, S / 2, S * .363, 0, Math.PI * 2); g.stroke();
  const edge = g.createRadialGradient(S / 2, S / 2, S * .42, S / 2, S / 2, S / 2);
  edge.addColorStop(0, 'rgba(0,0,0,0)'); edge.addColorStop(1, 'rgba(0,0,0,.32)');
  g.fillStyle = edge; g.fillRect(0, 0, S, S);
  g.restore();
  const t = new THREE.CanvasTexture(cv);
  t.colorSpace = THREE.SRGBColorSpace;
  return { texture: t, color, img };
}

// Uncoated paper pressed into the vinyl: its tooth and a few fibres, the ring the stamper leaves, an edge that dips.
function labelRelief() {
  const S = 768, h = new Float32Array(S * S), d = new Uint8Array(S * S * 4), c = S / 2;
  let s = 9;
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < S * S; i++) h[i] = rnd() * .5;
  for (let k = 0; k < 2600; k++) {
    let x = rnd() * S, y = rnd() * S, a = rnd() * 6.283; const n = 6 + rnd() * 16, v = rnd() * .9;
    for (let i = 0; i < n; i++) { const o = (Math.floor(y + S) % S) * S + Math.floor(x + S) % S; h[o] += v; x += Math.cos(a); y += Math.sin(a); a += (rnd() - .5) * .5; }
  }
  const at = (x, y) => { x = Math.max(0, Math.min(S - 1, x)); y = Math.max(0, Math.min(S - 1, y)); const r = Math.hypot(x - c, y - c) / c; return h[y * S + x] - 5 * Math.exp(-(((r - .72) / .008) ** 2)) - 14 * smooth(Math.max(0, Math.min(1, (r - .95) / .05))); };
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const nx = (at(x - 1, y) - at(x + 1, y)) * .16, ny = (at(x, y - 1) - at(x, y + 1)) * .16, l = Math.hypot(nx, ny, 1);
    d.set([(nx / l * .5 + .5) * 255, (ny / l * .5 + .5) * 255, (1 / l * .5 + .5) * 255, 255], (y * S + x) * 4);
  }
  const t = dataTex(S, S, d); t.anisotropy = 8;
  return t;
}

// ---------- record color maps for patterned pressings ----------
// `ready` is called when a pattern that is worked out elsewhere has arrived.
function pressingMap(v, img, ready) {
  if (v.kind === 'marble') {
    const t = dataTex(1, 1, new Uint8Array([...[1, 3, 5].map((k) => parseInt(v.colors[1].slice(k, k + 2), 16)), 255]), { srgb: true });
    inWorker(marbleMap, { size: 1280, colors: v.colors }).then(({ size, d }) => { t.dispose(); t.image = { data: d, width: size, height: size }; t.anisotropy = 8; t.needsUpdate = true; ready(); });
    return t;
  }
  const S = v.kind === 'splatter' ? 2048 : 1024, cv = document.createElement('canvas'); cv.width = cv.height = S;
  const g = cv.getContext('2d');
  if (v.kind === 'picture' && img) {
    drawCover(g, img, 0, 0, S);
  } else if (v.kind === 'splatter') {
    // Chips of coloured vinyl thrown on the biscuit: the press squeezes them outward, so each is drawn out from the middle, ragged, the more
    // so the further out it lies, with a few crumbs shed beyond it
    g.fillStyle = v.color; g.fillRect(0, 0, S, S);
    let s = 11;
    const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
    const chip = (len, wide) => {
      const n = 18, pts = [];
      for (let i = 0; i < n; i++) { const a = i / n * 6.2831853, k = .74 + rnd() * .42; pts.push([Math.cos(a) * len * k * (Math.cos(a) > 0 ? 1.25 : 1), Math.sin(a) * wide * k]); }
      const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      g.beginPath(); g.moveTo(...mid(pts[n - 1], pts[0]));
      for (let i = 0; i < n; i++) g.quadraticCurveTo(...pts[i], ...mid(pts[i], pts[(i + 1) % n]));
      g.fill();
    };
    for (let i = 0; i < 330; i++) {
      const a = rnd() * 6.2831853, R = Math.sqrt(.1 + .9 * rnd()) * S / 2, r = rnd() ** 3.2 * 44 + 2.5, out = R / (S / 2), len = r * (1 + out * (.8 + rnd() * 2.2));
      g.fillStyle = v.colors[i % v.colors.length]; g.globalAlpha = .9 + rnd() * .1;
      g.save(); g.translate(S / 2, S / 2); g.rotate(a); g.translate(R, 0); g.rotate((rnd() - .5) * .5);
      chip(len, r * (.55 + rnd() * .4));
      if (r > 9) for (let k = 0; k < 2 + rnd() * 5; k++) { g.save(); g.translate(len * (1.25 + rnd() * 1.6), (rnd() - .5) * r * 2.2); const q = 1.2 + rnd() * r * .14; chip(q * 2, q); g.restore(); }
      g.restore();
    }
    g.globalAlpha = 1;
  } else {
    return null;
  }
  const t = new THREE.CanvasTexture(cv);
  t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  return t;
}

// ---------- the deck ----------
// What has moved since the last frame, each thing with where it was: drawn as how far every spot of it has come on the screen. A live room smooths its
// edges over many frames and would smear a swinging arm across all the places it has been, did it not know this.
class Movers {
  constructor() { this.scene = new THREE.Scene(); this.scene.matrixWorldAutoUpdate = false; this.known = new WeakMap(); this.tick = 0; this.a = new THREE.Vector3(); this.b = new THREE.Vector3(); }

  // root: what to look through, skip: the parts of it that need not be looked at, post: the room's camera then and now (Post in lens.js). Returns what is to be drawn, and how much it moves: 0 not to be seen, 1 by half a pixel or more
  look(root, skip, post, camera) {
    const tick = ++this.tick, P = camera.projectionMatrix.elements, V = camera.matrixWorldInverse, { a, b } = this; let most = 0;
    for (const p of [...this.scene.children]) { p.visible = false; if (tick - p.userData.tick > 600) this.scene.remove(p); }
    const go = (o) => {
      if (!o.visible || skip.includes(o)) return;
      if (o.isMesh && !o.material.transparent && o.layers.mask & 1) {
        let k = this.known.get(o); if (!k) this.known.set(o, k = { was: new THREE.Matrix4(), now: new THREE.Matrix4(), tick: 0, proxy: null });
        const M = o.matrixWorld, m = M.elements, w = k.was.copy(k.tick === tick - 1 ? k.now : M).elements; k.now.copy(M); k.tick = tick;
        let same = true; for (let i = 0; i < 16; i++) if (m[i] !== w[i]) { same = false; break; }
        if (!same) {
          const g = o.geometry; if (!g.boundingSphere) g.computeBoundingSphere(); const s = g.boundingSphere; let turn = 0; for (let i = 0; i < 12; i += 4) turn = Math.max(turn, Math.hypot(m[i] - w[i], m[i + 1] - w[i + 1], m[i + 2] - w[i + 2]));
          const far = a.copy(s.center).applyMatrix4(M).distanceTo(b.copy(s.center).applyMatrix4(k.was)) + turn * s.radius, px = far * P[5] * post.h * .5 / Math.max(10, -a.applyMatrix4(V).z);
          if (px > .02) {
            if (!k.proxy || k.proxy.geometry !== g) { k.proxy = new THREE.Mesh(g, this.material(post)); k.proxy.frustumCulled = false; k.proxy.matrixAutoUpdate = false; }
            const p = k.proxy, u = p.material.uniforms; if (p.parent !== this.scene) this.scene.add(p);
            p.visible = true; p.userData.tick = tick; p.matrixWorld.copy(M); u.to.value.multiplyMatrices(post.now, M); u.from.value.multiplyMatrices(post.was, k.was); most = Math.max(most, px);
          }
        }
      }
      for (const c of o.children) go(c);
    };
    go(root); return most > .02 ? { scene: this.scene, stir: smooth(Math.max(0, Math.min(1, (most - .05) / .45))) } : null;
  }

  material(post) {
    return new THREE.ShaderMaterial({
      uniforms: { ...post.space, to: { value: new THREE.Matrix4() }, from: { value: new THREE.Matrix4() } }, depthTest: false, depthWrite: false, toneMapped: false,
      vertexShader: 'uniform mat4 to, from; varying vec4 a, b; void main() { a = to * vec4(position, 1.); b = from * vec4(position, 1.); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }',
      fragmentShader: `uniform sampler2D tDepth; uniform vec2 range; varying vec4 a, b;
        void main() { float d = texelFetch(tDepth, ivec2(gl_FragCoord.xy), 0).r; if (1. / gl_FragCoord.w > range.x * range.y / (range.y - d * (range.y - range.x)) * 1.002 + .06) discard; gl_FragColor = vec4((b.xy / b.w - a.xy / a.w) * .5, 1., 1.); }`,
    });
  }
}

export class Turntable {
  constructor(canvas, { onStartStop, onSpeed, onSeek, onReady } = {}) {
    this.canvas = canvas;
    this.onStartStop = onStartStop;
    this.onSpeed = onSpeed;
    this.onSeek = onSeek;
    this.onReady = onReady;               // the first picture is on its way to the screen
    // inputs set by the app
    this.wantSpin = false;
    this.loaded = false;
    this.progress = 0;
    this.rpm = 33.333;
    this.speedSetting = '33';
    this.pitch = 0;
    this.lamp = true;
    this.volume = .8;                     // 0..1, shown by the knob; the app owns the real level
    this.zoom = this.zoomTarget = 1;      // focus-mode wheel zoom
    this.showcase = this.showcaseTarget = 0; // three-quarter turn while the look sheets are open
    // simulated state
    this.platterAngle = 0;
    this.platterVel = 0;
    this.armAngle = REST;
    this.lift = 0;
    this.pausedFor = 0;
    this.travelling = false;
    this.lidOpen = 1;                // 1 = lid away, 0 = closed over the deck
    this.lidClosed = false;
    this.recordLift = 0;             // record swap animation 0..1
    this.swapping = false;
    this.dragArm = null;
    this.pointer = { x: 0, y: 0, tx: 0, ty: 0 };
    this.region = null; this.regionTarget = null;
    this.drift = { x: 0, y: 0 }; this.sway = { x: 0, y: 0 };
    this.roomZoom = this.roomZoomTarget = 1;                     // the room view's own zoom
    this.awayVel = this.awayAcc = 0; this.tableIn = 1; this.uploads = [];
    this.view = { k: 0, z: 1, x: 0, y: 0 };  // where the room's photo goes with the camera, see placeCamera
    this.live = null; this.liveIn = 0; this.gaze = { yaw: 0, pitch: 0, y1: 0, p1: 0 };      // a room that is more than a photo, see openLive
    this.away = 0; this.side = 1;          // side: 1 with the panel on the left, -1 on the right; the deck turns toward it

    // no multisampling on the page's own buffer: antialiasing happens on the way there (MSAA on the
    // scene buffer, or still-frame accumulation); a multisampled canvas only costs bandwidth
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: true, powerPreference: 'high-performance' });
    this.renderer.toneMapping = THREE.NeutralToneMapping;
    this.renderer.toneMappingExposure = 1.02;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.autoUpdate = true;     // gated per light in loop(): each map is redrawn only when needed
    new SoftShadows(this.renderer);
    this.maxAniso = this.renderer.capabilities.getMaxAnisotropy();
    // asking the driver for a shader's error log waits for that shader: only with ?debug
    this.renderer.debug.checkShaderErrors = new URLSearchParams(location.search).has('debug');
    this.renderer.info.autoReset = false;          // counted per frame in render(), across all passes
    this.tierAuto = this.tierDetected = detectTier(this.renderer.getContext());
    this.quality = 'auto';
    this.T = TIERS[this.tierAuto];
    this.scaleIx = 0;
    this.gpuTimer = new GpuTimer(this.renderer.getContext());
    this.stats = { fps: 0, gpu: null, cpu: 0, calls: 0, tris: 0, ao: 0, shadows: 0, skipped: 0, drawn: 0, fx: 0 };

    this.scene = new THREE.Scene();
    this.fxScene = new THREE.Scene();               // the lamp's beam and dust: drawn over the finished frame
    this.scene.environmentIntensity = 1;
    this.jobs = [];                                // work for the graphics driver, done between frames (see loop)
    this.roomEnvs = new Recent(3, ({ target, drop }) => { target.dispose(); drop(); });
    this.buildEnvironments();
    new RGBELoader().load(HDRI, (hdr) => {
      hdr.wrapS = THREE.RepeatWrapping;
      this.studioSky = hdr;
      this.jobs.push(() => { this.buildStudio(); if (!this.roomEnv) this.useEnvironment(this.studio); });
    });

    this.camera = new THREE.PerspectiveCamera(24, 1, 30, 900);
    // The picture's way to the screen (see render()): the scene, multisampled; output, which lays on the ambient
    // occlusion and encodes to sRGB; then still-frame accumulation and sharpening, each only when it has something to do.
    this.sceneRT = finished(new THREE.WebGLRenderTarget(1, 1, { samples: this.T.msaa }));
    this.sceneRT.texture.internalFormat = 'SRGB8_ALPHA8';
    this.clearRT = finished(new THREE.WebGLRenderTarget(1, 1, { samples: this.T.msaa })); this.clearRT.texture.internalFormat = 'SRGB8_ALPHA8'; this.camera.layers.enable(CLEAR);
    this.postRT = new THREE.WebGLRenderTarget(1, 1, { depthBuffer: false });
    this.ao = new GTAOPass(this.scene, this.camera, 1, 1);
    // (thickness: how far in front a thing may be and still shade a point. Beyond it, an arm floating over the record would draw a halo round its outline)
    this.ao.updateGtaoMaterial({ radius: 2.4, distanceExponent: 1.6, thickness: 2.6, distanceFallOff: .45, scale: 1.3, samples: 16 });
    this.ao.updatePdMaterial({ lumaPhi: 10, depthPhi: 2, normalPhi: 3, radius: 6, rings: 2, samples: 16 });
    // ambient occlusion is a soft, low-frequency term: its normal pass, sampling and denoise run at half
    // resolution and are upsampled in the blend. A quarter of the pixels, the same look.
    const aoSize = this.ao.setSize.bind(this.ao);
    this.ao.setSize = (w, h) => { aoSize(Math.max(1, Math.round(w / 2)), Math.max(1, Math.round(h / 2))); this.aoShot.forget(); };
    const hide = this.ao.overrideVisibility.bind(this.ao);
    // see-through helpers (shadow quads, the lamp beam) must not enter the AO depth/normal pass, or it
    // treats them as solid surfaces and greys out their whole rectangle
    this.ao.overrideVisibility = () => { hide(); for (const o of [...this.noAO, ...this.halos]) o.visible = false; };
    // The occlusion, and with it the depth the lens needs, is laid on the record: halfway between the deck's top and the arm.
    this.aoShot = new Taken(REC_TOP, [[-19, TOP, 13], [19, TOP, 13], [PIV.x, ARM_Y + 1, PIV.z], [-19.6, TOP + 6.5, 9.6], [2, REC_TOP + 1.2, 9], [-PL.w / 2, 0, PL.d / 2], [PL.w / 2, 0, PL.d / 2]]);
    this.ao.output = GTAOPass.OUTPUT.Off;
    this.output = quad(OutputShader.uniforms, OutputShader.fragmentShader, OutputShader.vertexShader);
    this.accum = new Accumulator();
    this.sharpen = quad(SharpenShader.uniforms, SharpenShader.fragmentShader);
    this.copy = quad({ tDiffuse: { value: null } }, 'uniform sampler2D tDiffuse; varying vec2 vUv; void main() { gl_FragColor = texture2D(tDiffuse, vUv); }');
    this.textures = new Recent(8, (t) => t.dispose());
    // one-pixel stand-ins: a material that always has its maps keeps one shader through every body, mat and
    // pressing, instead of stopping to compile another when a picture arrives or goes
    const flat = (r, g, b) => dataTex(1, 1, new Uint8Array([r, g, b, 255]));
    this.WHITE = flat(255, 255, 255); this.FLAT = flat(128, 128, 255);

    // the plinth's mirror and the record's, and what each shows, how high above it: the lamp's head, the arm's bearing, its rest, the dial's foot; the lamp, the tube, the headshell, the spindle's foot
    this.mirrors = [new Mirror(TOP, 1, 1.6, [[-19.6, 6.5, 9.6], [PIV.x, 5.5, PIV.z], [13, 3, 9], [19.8, 0, 10]]), new Mirror(REC_TOP, 2, 1.2, [[-19.6, 4, 9.6], [8, 1.8, -2], [2, 1.2, 9], [C.x, 0, 0]])];
    this.shade = new SkyShade(); this.tableShade = new TableShade();
    this.buildBackdrop();
    this.buildLights();
    const t0 = performance.now();
    this.buildDeck();
    this.stats.build = Math.round(performance.now() - t0);
    this.bindPointer();
    this.applyQuality();
    new ResizeObserver(() => this.resize()).observe(canvas);
    // the first seconds (shader compiles, texture uploads) and the return to a hidden tab say nothing
    // about how fast the device draws
    this.settle(5000);
    document.addEventListener('visibilitychange', () => this.settle(2500));
    webFonts.then(() => this.touch());
    // a graphics driver can restart or take the context away (a TV waking up, a laptop changing GPU)
    canvas.addEventListener('webglcontextlost', () => { this.lost = true; if (this.live) { this.live.dispose(); this.live = null; this.liveIn = 0; } });
    canvas.addEventListener('webglcontextrestored', () => this.restore());

    this.last = performance.now();
    this.born = this.last;
    this.setRecord({});
    this.loop = this.loop.bind(this);
    requestAnimationFrame(this.loop);
  }

  // Something that shows has changed: redraw the shadows and the occlusion, and start the still picture over.
  touch() { this.shadowEpoch = (this.shadowEpoch || 0) + 1; }

  // A picture as a texture, decoded off the main thread; `cm` is how much of the deck one tile covers for
  // surfaces laid out in centimetres (see veneerUV). `t.loaded` resolves to whether it arrived.
  picture(url, { srgb = true, cm = 0, wrap = THREE.RepeatWrapping } = {}) {
    const key = `${url}|${srgb}|${cm}`, had = this.textures.get(key);
    if (had) return had;
    const t = new THREE.Texture();
    t.colorSpace = srgb ? THREE.SRGBColorSpace : THREE.NoColorSpace;
    t.anisotropy = this.maxAniso;
    t.wrapS = t.wrapT = wrap;
    if (cm) { t.repeat.setScalar(1 / cm); t.offset.setScalar(.5); }
    const show = (image, flipY) => { t.image = image; t.flipY = flipY; t.needsUpdate = true; this.touch(); return true; };
    t.loaded = fetch(url, { mode: 'cors' }).then((r) => (r.ok ? r.blob() : Promise.reject(new Error(r.status))))
      .then((b) => createImageBitmap(b, { imageOrientation: 'flipY', premultiplyAlpha: 'none', colorSpaceConversion: 'none' }))
      .then((bmp) => show(bmp, false))
      .catch(() => new Promise((res) => {              // an older browser without these options
        const img = new Image(); img.crossOrigin = 'anonymous';
        img.onload = () => res(show(img, true)); img.onerror = () => { this.textures.delete(key); res(false); };
        img.src = url;
      }));
    this.textures.set(key, t);
    t.userData.key = key;
    return t;
  }
  // a surface's average colour, once its picture is there
  static tone(color, image) {
    if (!image) return color.clone();
    const cv = document.createElement('canvas'); cv.width = cv.height = 8;
    const g = cv.getContext('2d'); g.drawImage(image, 0, 0, 8, 8);
    const d = g.getImageData(0, 0, 8, 8).data, c = [0, 0, 0];
    for (let i = 0; i < d.length; i++) if (i % 4 < 3) c[i % 4] += srgbToLinear(d[i]) / 64;
    return new THREE.Color(...c).multiply(color);
  }
  // What to multiply a picture with so that on average it has the colour `tone`: scans come as dark or as red as their photographer left them.
  static tint(tone, image) {
    const want = new THREE.Color(tone), has = Turntable.tone(new THREE.Color(1, 1, 1), image);
    return want.setRGB(want.r / Math.max(has.r, .004), want.g / Math.max(has.g, .004), want.b / Math.max(has.b, .004));
  }
  forget(t) { this.textures.delete(t.userData.key); t.dispose(); }

  // Scanned wood set (colour, normal, roughness); swapped in once all three maps are decoded.
  loadPbr(b, id) {
    const urls = pbrUrls(b.pbr, this.T?.pbr), cm = PL.w / (b.repeat || .5);
    const set = [this.picture(urls.map, { cm }), this.picture(urls.normal, { srgb: false, cm }), this.picture(urls.rough, { srgb: false, cm })];
    if (b.turn) for (const t of set) { t.rotation = Math.PI / 2; t.offset.set(...b.turn); }          // its grain runs up the picture: laid along the deck
    Promise.all(set.map((t) => t.loaded)).then(([map, normal, rough]) => {
      if (this.materialId !== id || !map) return;
      const mat = this.bodyMat;
      mat.map = set[0]; mat.normalMap = normal ? set[1] : this.FLAT; mat.roughnessMap = rough ? set[2] : this.WHITE;
      mat.normalScale.setScalar(b.normal ?? 1);
      mat.roughness = b.roughness ?? 1;
      mat.color.copy(Turntable.tint(b.tone, set[0].image));
      this.pbrReady = id;
      this.touch(); this.probeSoon();
    });
  }

  buildLights() {
    const key = new THREE.DirectionalLight('#fff1df', 1.9);
    key.position.set(-48, 62, 30);
    key.target.position.set(0, 0, 0);
    key.castShadow = true;
    key.shadow.mapSize.set(2048, 2048);
    Object.assign(key.shadow.camera, { left: -44, right: 44, top: 44, bottom: -44 });
    key.shadow.normalBias = .03;
    this.scene.add(key, key.target);
    this.key = key;
    // the stylus lamp: a small warm spot on a pop-up post, aimed at the needle
    this.lampLight = new THREE.SpotLight('#ffd2a1', 0, 36, .3, 1, .7);
    this.scene.add(this.lampLight, this.lampLight.target);
    // a room's window light: a hard spot through a cookie (blinds, panes, leaves); off in most rooms
    const sun = new THREE.SpotLight('#ffd9a8', 0, 0, .5, .2, 0);
    sun.castShadow = true;
    sun.shadow.mapSize.set(1024, 1024);
    sun.shadow.normalBias = .03;
    sun.map = this.WHITE;
    this.scene.add(sun, sun.target);
    this.sun = sun;
    this.gobos = {};
    this.rig = cloneRig(STUDIO_RIG);
    this.rigTarget = cloneRig(STUDIO_RIG);
  }

  // The studio's reflections: a drawn one at once, the photographed one when it has arrived. Built again
  // after a lost graphics context, which takes everything that was rendered with it.
  buildEnvironments() {
    this.pmrem = new THREE.PMREMGenerator(this.renderer);
    this.around = new Reflected(); this.probes = null;
    this.buildStudio();
    this.useEnvironment(this.studio);
  }
  buildStudio() {
    this.studio?.target.dispose(); this.studio?.drop();
    this.studio = skyPicture(this.renderer, this.pmrem, { map: this.studioSky ||= drawnStudio(), turn: -1.1, fill: this.fillPicture(STUDIO_RIG) });   // brightest window upper left, like the key
  }
  // The two fill lights, a large softbox overhead and a cooler light from behind, as brightness in the picture the deck
  // reflects, which the rig's `env` dims when it lights the deck. As lights of their own they would cast no shadow and
  // flatten everything; as part of the surroundings they are held back wherever the sky is (see SkyShade). The back
  // light is a wide soft glow (0.88 sr): a small source would stand as a patch in the clear coat.
  fillPicture(rig) {
    const as = (c, k) => new THREE.Vector3(c.r, c.g, c.b).multiplyScalar(FILL_BOX * k / rig.env);
    return { box: as(rig.box, rig.boxI), back: as(rig.rim, rig.rimI / .88), backAt: rig.rimPos.clone() };
  }

  useEnvironment({ target, sky }) {
    this.around.show(this.renderer, target.texture, this.fadeTime(ROOM_FADE));
    this.scene.environment = this.around.texture;
    this.sky = sky; this.tableDirty = true;
    this.probeSoon(0);
  }

  // nothing fades before the first picture is seen, or for who asked for less motion
  fadeTime(s) { return this.ready && !reduceMotion.matches ? s : 0; }
  fadeReflections(dt) {
    let part = 0;
    for (const p of [this.around, ...(this.probes || [])]) part = Math.max(part, p.step(this.renderer, dt));
    this.fading = part > 0;
    this.shone = (this.shone || 0) + part;
  }

  // every reflection again, after a lost context
  relight() {
    this.roomEnv = null;
    if (this.room) this.setRoom(this.room);
  }

  // What the hardware mirrors. With only a picture of the room around it, chrome reads as tinted plastic: in a
  // real room its lower half shows the deck it stands on. A small stand-in scene puts the lit plinth, the
  // platter, the record and its label under the room, seen from over the record (for the arm), from over
  // the body (for the controls and the platter's rim) and from the arm's bearing, and become those parts' reflections.
  probeSoon(ms = 120) { this.probeAt = Math.min(this.probeAt ?? Infinity, performance.now() + ms); }

  renderProbes() {
    this.probeAt = null;
    if (!this.sky || !this.look) return;
    const r = this.rigTarget;
    const lit = lightOnTop(r); lit.add(r.sun.clone().multiplyScalar(r.sunI * .4 / Math.PI));
    const scene = new THREE.Scene(), all = [];
    const put = (geo, opts, tint, y, x = 0, z = 0) => {
      const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial(opts));
      m.material.color.multiply(tint);
      m.position.set(x, y, z); scene.add(m); all.push(m);
      return m;
    };
    const flatDisc = (rad) => new THREE.CircleGeometry(rad, 64).rotateX(-Math.PI / 2);
    const dome = put(new THREE.SphereGeometry(500, 48, 24), { map: this.sky, side: THREE.BackSide, depthWrite: false }, new THREE.Color().setScalar(r.env), 0);
    dome.scale.z = -1; dome.renderOrder = -1;
    const top = new THREE.PlaneGeometry(PL.w, PL.d).rotateX(-Math.PI / 2), uv = top.attributes.uv, p = top.attributes.position;
    for (let i = 0; i < uv.count; i++) uv.setXY(i, p.getX(i), -p.getZ(i));
    const b = this.bodyMat, metal = this.rimTopMat.color;
    put(top, { map: b.map?.image ? b.map : null, color: b.color }, lit.clone().multiplyScalar(.55), TOP);   // held back: a post full of wood reads as wood
    put(flatDisc(PLATTER.r + .5), { color: '#0c0c0d' }, lit, TOP + .26, C.x, C.z);
    put(new THREE.CylinderGeometry(PLATTER.r, PLATTER.r, PLATTER.h, 64, 1, true), { color: metal }, lit.clone().multiplyScalar(.6), PLATTER.y + PLATTER.h / 2, C.x, C.z);
    put(flatDisc(REC.r), { map: this.recMat.map?.image ? this.recMat.map : null, color: this.recMat.color }, lit.clone().addScalar(.02), REC_TOP, C.x, C.z);
    put(flatDisc(REC.label), { map: this.labelMat.map, color: '#ffffff' }, lit, REC_TOP + .05, C.x, C.z);
    const first = !this.probes, room = this.around;
    if (first) this.probes = [0, 1, 2].map(() => new Reflected());
    [[2, REC_TOP + 1.9, 1.5], [17.4, TOP + 1.6, 7], [PIV.x, TOP + 3.4, PIV.z + 1.5]].forEach(([x, y, z], i) => {
      scene.position.set(-x, -y, -z); dome.position.set(x, y, z);
      const made = this.pmrem.fromScene(scene, 0, .1, 1000);
      this.probes[i].show(this.renderer, made.texture, this.fadeTime(Math.max(LOOK_FADE, room.next ? room.T * (1 - room.t) : 0)), () => made.dispose());        // together with the room's own
    });
    for (const m of all) { m.geometry.dispose(); m.material.dispose(); }
    const { arm, base } = this.metalSets;
    for (const m of this.metalMats) m.envMap = this.probes[arm.includes(m) ? 0 : base.includes(m) ? 2 : 1].texture;
    if (first) this.fresh = true;
    this.touch();
  }

  // ---------- a room one can stand in ----------
  // Most rooms are photos behind the page's canvas. One is a place (js/hearth): it is drawn with the deck's own camera, finished on its
  // own (its lens and its light are wider than the deck's), and laid under the deck here with its depth, so that a lamp can stand before the
  // plinth and the plinth before the fire. Its photo stands in until it has arrived, and for whoever it does not reach.
  buildBackdrop() {
    const u = this.backU = { tRoom: { value: null }, tBloom: { value: null }, tDepth: { value: null }, tDeck: { value: null }, uShow: { value: 0 }, uVeil: { value: new THREE.Vector3() }, uSide: { value: 1 }, uExposure: { value: EXPOSURE }, uTint: { value: new THREE.Vector4() } };
    // deck: how much of a spot is the deck, which lies before the veil and does not fade with the room
    const look = `uniform sampler2D tRoom, tBloom; uniform float uShow, uSide, uExposure; uniform vec3 uVeil; uniform vec4 uTint; varying vec2 vUv; ${CURVE}
        vec4 look(float deck) {
          vec2 px = 1. / vec2(textureSize(tRoom, 0)); vec3 here = texture2D(tRoom, vUv).rgb, by = texture2D(tRoom, vUv + vec2(px.x, 0.)).rgb + texture2D(tRoom, vUv - vec2(px.x, 0.)).rgb + texture2D(tRoom, vUv + vec2(0., px.y)).rgb + texture2D(tRoom, vUv - vec2(0., px.y)).rgb;
          here = here * clamp(1. + mix(.32, .6, deck) * (1. - by * .25 / max(here, vec3(1e-4))), .7, 1.35);               // what the smoothing took from the grain of the wood
          vec3 c = mix(here, texture2D(tBloom, vUv).rgb, mix(.055, .014, deck)) * uExposure;               // (black lacquer and dark wood keep their depth: the deck is what one looks at)
          // balanced for a room lit by lamps and fire, as a camera is: not all the way, it is still evening
          c *= vec3(.95, 1., 1.17); c = mix(vec3(dot(c, vec3(.2126, .7152, .0722))), c, .95);
          vec2 q = vUv - .5; c *= 1. - .25 * (1. - deck) * clamp((dot(q, q) * 2. - .2) / .8, 0., 1.);
          c = film(max(c, vec3(0.)));
          // the veil the words lie on up close, which for a photo lies behind the canvas (see .room-veil)
          float x = uSide > 0. ? vUv.x : 1. - vUv.x, v = x < .36 ? mix(.72, .40, x / .36) : x < .7 ? mix(.40, .08, (x - .36) / .34) : mix(.08, 0., (x - .7) / .3);
          v = max(v * uVeil.x, clamp(1. - vUv.y / .6, 0., 1.) * uVeil.y);
          vec3 s = pow(c, vec3(1. / 2.2));
          // the cover's glow, soft light as on the photos (see bakeRoom)
          float near = uTint.w * smoothstep(1., 0., length((vec2(x, vUv.y) - vec2(.66, .52)) / vec2(.336, .42)));
          vec3 lit = mix(2. * s * uTint.rgb + s * s * (1. - 2. * uTint.rgb), 2. * s * (1. - uTint.rgb) + sqrt(s) * (2. * uTint.rgb - 1.), step(.5, uTint.rgb));
          return vec4(mix(s, mix(mix(s, lit, near), vec3(.078, .063, .047), v), 1. - deck), 1.) * max(uShow, deck);
        }`;
    this.backdrop = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
      uniforms: u, depthFunc: THREE.AlwaysDepth, blending: THREE.NoBlending,
      vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }',
      fragmentShader: `uniform sampler2D tDepth; ${look} void main() { vec4 c = look(0.); gl_FragColor = vec4(pow(c.rgb / max(uShow, 1e-4), vec3(2.2)) * uShow, c.a); gl_FragDepth = texture2D(tDepth, vUv).r; }`,
    }));
    // the last step where the deck is in the picture already (see render)
    this.finish = quad(u, `uniform sampler2D tDeck; ${look} void main() { gl_FragColor = look(texture2D(tDeck, vUv).a); gl_FragColor.rgb += (fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715)))) - .5) / 255. * gl_FragColor.a; }`);
    this.backdrop.frustumCulled = false; this.backdrop.renderOrder = -100; this.backdrop.visible = false; this.scene.add(this.backdrop);
    // the console's top, for the occlusion and the lens, which know only what the deck's own scene holds
    this.stand = new THREE.Mesh(new THREE.PlaneGeometry(190, 50).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: false }));
    this.stand.position.x = -17; this.stand.visible = false; this.scene.add(this.stand);
    (this.noAO ||= []).push(this.backdrop);
  }

  // id: the room to open (ROOMS: live), or null to leave
  openLive(id) {
    if ((this.liveId || null) === (id || null)) return;
    this.liveId = id || null;
    if (this.liveComing) { this.liveComing.quit(); this.liveComing = null; this.onLive?.(false); }          // left before it had arrived
    if (!id) return;                                               // faded out and let go in stepLive
    if (this.live) {
      if (this.live.id === id) { this.liveLit = false; return; }          // back before it had gone
      this.live.dispose(); this.live = null; this.liveIn = 0;
    }
    if (navigator.connection?.saveData) return;                    // some megabytes: whoever saves data keeps the photo
    import('./hearth/room.js').then(({ HearthRoom }) => {
      if (this.liveId !== id || this.live || this.liveComing) return;
      const room = this.liveComing = new HearthRoom(this.renderer, { quality: this.tier, calm: () => reduceMotion.matches, frugal: matchMedia('(pointer: coarse)').matches || navigator.deviceMemory <= 4 }), awaited = () => this.liveComing === room;
      return room.load((part) => { if (awaited()) this.onLive?.(part); }).then(() => {
        if (!awaited()) { room.dispose(); return; }
        this.live = room; room.id = id; room.setQuality(this.tier); this.finer(); this.focus = 0; this.liveComing = null; this.liveLit = false; this.onLive?.(1); this.touch();
      }, (e) => { room.dispose(); if (awaited()) { this.liveComing = null; throw e; } });
    }).catch((e) => { console.warn('the room stays a photo:', e); if (this.liveId === id) this.onLive?.(null); });
  }

  stepLive(dt, calm) {
    const L = this.live, to = L && this.liveId ? 1 : 0;
    this.liveIn = calm ? to : Math.max(0, Math.min(1, this.liveIn + (to ? dt / 1.4 : -dt / 1.1)));
    if (L && !this.liveId && !this.liveIn) { L.dispose(); this.live = null; this.finer(); }
    const k = (a, b) => approach(a, b, 7, dt), o = this.gaze, roam = L && this.liveIn && this.awayOn;
    if (!roam) { o.y1 = o.p1 = 0; if (Math.abs(o.yaw) > Math.PI) o.yaw -= Math.sign(o.yaw) * 2 * Math.PI; }          // back the short way round
    o.yaw = calm ? o.y1 : k(o.yaw, o.y1); o.pitch = calm ? o.p1 : k(o.pitch, o.p1);
    this.backdrop.visible = this.stand.visible = this.liveIn > 0 && !!L;
    if (!this.backdrop.visible) return;
    this.backU.uShow.value = smooth(this.liveIn);
    this.live.side = this.side; this.backU.uSide.value = this.side; this.stand.position.x = -17 * this.side;
    const V = this.backU.uVeil.value, words = this.words || { side: 0, foot: 0 };
    const T = this.backU.uTint.value; if (words.tint) { const c = this.tintC ||= new THREE.Color(); c.set(words.tint).convertLinearToSRGB(); T.x = c.r; T.y = c.g; T.z = c.b; } T.w = k(T.w, words.tint ? .55 * words.near : 0);
    V.x = calm ? words.side : k(V.x, words.side); V.y = calm ? words.foot : k(V.y, words.foot);
    // its light on the deck, once: from where the deck stands
    if (!this.liveLit && this.liveId) { this.liveLit = this.side; this.jobs.push(() => this.lightFromLive()); }
    else if (this.liveLit && this.liveLit !== this.side) this.liveLit = false;
  }

  lightFromLive() {
    const L = this.live; if (!L || !this.liveId) return;
    const target = L.around(this.side), key = `${this.roomId}:live`;
    const env = { target: this.pmrem.fromEquirectangular(target.texture), sky: target.texture, drop: () => target.dispose() };
    this.roomEnvs.set(key, env); this.roomEnv = env.target.texture; this.useEnvironment(env); this.touch();
  }

  // The driver gave the graphics context back, empty. three uploads pictures and shaders again by itself; what
  // had been rendered (reflections, occlusion, the still picture) has to be drawn again.
  restore() {
    new SoftShadows(this.renderer);                // three made its shadow maps anew, and draws them its own way again
    this.roomEnvs.clear();
    this.studio = null;
    this.gpuTimer = new GpuTimer(this.renderer.getContext());
    this.buildEnvironments();
    this.relight();
    for (const p of [this.aoShot, ...this.mirrors, this.tableMirror]) p.forget();
    this.accum.reset(); this.picture0 = null;
    if (this.liveId) { const id = this.liveId; this.openLive(null); this.openLive(id); }          // the room comes anew, its photo before it
    this.tableShade.empty = true;
    this.touch();
    this.born = performance.now();
    this.fresh = true; this.ready = false; this.lost = false;
  }

  // ---------- quality ----------
  // quality: 'auto' (the detected tier, with resolution governed by the frame rate) or a tier name
  setQuality(q) {
    this.quality = TIERS[q] ? q : 'auto';
    this.scaleIx = 0;
    this.applyQuality();
  }

  applyQuality() {
    const name = this.quality === 'auto' ? this.tierAuto : this.quality, T = TIERS[name];
    this.tier = name; this.T = T; this.live?.setQuality(name);
    for (const t of [this.sceneRT, this.clearRT]) if (t.samples !== T.msaa) { t.samples = T.msaa; t.dispose(); }
    this.ao.enabled = T.ao;
    for (const p of [this.aoShot, ...this.mirrors, this.tableMirror]) p.forget();
    for (const [light, size] of [[this.key, T.key], [this.lampLight, T.lamp], [this.sun, T.sun]]) {
      if (light.shadow.mapSize.x === size) continue;
      light.shadow.mapSize.set(size, size);
      light.shadow.map?.dispose(); light.shadow.map = null;
    }
    this.touch();
    this.applyTierMaterials();
    this.fresh = true;
    this.resizePixels();
    this.settle(2000);
    this.onTier?.(name);
  }

  // a live room comes or goes: as fine as it needs
  finer() { if ((this.T.over || 0) > 1.2 && (window.devicePixelRatio || 1) < this.T.over) this.resizePixels(); }

  // pixel ratio from the tier and the governor's scale; sharpening follows how far below the screen it is
  resizePixels() {
    const dpr = window.devicePixelRatio || 1;
    // (a live room's frames are gathered, each a little beside the last: that smooths an edge better than more pixels do)
    const pr = Math.max(.6, Math.min(Math.max(dpr, this.live ? Math.min(1.2, this.T.over || 0) : this.T.over || 0), this.T.dpr) * SCALES[this.scaleIx]);
    this.renderer.setPixelRatio(pr);
    this.sharpenAmount = Math.min(1, Math.max(0, 1 - pr / dpr) * 1.8);
    this.resize();
    this.onScale?.();
  }

  // The light tier drops clearcoat, anisotropy and sheen from the surfaces that fill the screen: each is another lobe
  // in every pixel's lighting. Dials, buttons and the arm are few pixels, and flat paint without them; the
  // record keeps its anisotropy, its two highlight wedges are what make it a record.
  applyTierMaterials() {
    const full = this.T.full;
    this.scene.traverse(({ material: m }) => {
      if (!m?.defines || !('STANDARD' in m.defines) || full !== ('PLAIN_SHADOWS' in m.defines)) return;
      if (full) delete m.defines.PLAIN_SHADOWS; else m.defines.PLAIN_SHADOWS = '';
      m.needsUpdate = true;
    });
    for (const m of [this.bodyMat, this.matMat, this.labelMat]) {
      const u = m.userData;
      if (!full && !u.full && (m.clearcoat || m.anisotropy || m.sheen)) {
        u.full = { clearcoat: m.clearcoat, anisotropy: m.anisotropy, sheen: m.sheen, specularIntensity: m.specularIntensity, roughness: m.roughness };
        if (m.anisotropy) m.roughness = Math.max(m.roughness, .62);          // brushed metal spreads light across its lines: evenly, where that is left out
        m.clearcoat = 0; m.anisotropy = 0; m.sheen = 0; m.specularIntensity = 1;
      } else if (full && u.full) { Object.assign(m, u.full); delete u.full; }
    }
  }

  // Shaders compile in the driver's own threads where the browser offers it, and the first use of one that is not
  // finished stops the page until it is: seconds, for a whole deck. So they are asked for up front, for the
  // buffer they will draw into (three makes another set for every kind of target), and the deck waits to
  // be drawn until they are done (see loop). The window light stays in the scene in every room, dark where there is no sun: another
  // number of lights would be another set of them all, and asking for that later froze the picture for half a second.
  compile() {
    const r = this.renderer, was = r.getRenderTarget();
    r.setRenderTarget(this.sceneRT);
    try {
      r.compile(this.scene, this.camera);
      // and the two long ones of the occlusion
      const ao = this.ao;
      if (this.T.ao) for (const [mat, target] of [[ao.gtaoMaterial, ao.gtaoRenderTarget], [ao.pdMaterial, ao.pdRenderTarget]]) {
        r.setRenderTarget(target); r.compile(new THREE.Mesh(this.quadGeo ||= new THREE.PlaneGeometry(2, 2), mat), this.camera);
      }
    } catch { /* a missing program compiles on first use */ }
    r.setRenderTarget(was);
    this.compiledFrom = performance.now();
  }
  programsReady() { return this.renderer.info.programs.every((p) => p.isReady()); }
  compiled() {
    if (this.compiledFrom && (this.programsReady() || performance.now() - this.compiledFrom > 20000)) this.compiledFrom = 0;
    return !this.compiledFrom;
  }
  gobo(kind) { return this.gobos[kind] || (this.gobos[kind] = goboTexture(kind)); }

  settle(ms) { this.settleUntil = Math.max(this.settleUntil || 0, performance.now() + ms); }

  // Frame-rate governor (auto quality only). A frame is late when it arrives well after its slot on the
  // display's cadence, or when the GPU timer says it took most of that slot. Steady lateness lowers the
  // render scale; a long stretch with room to spare raises it again. A raise that fails right away is
  // not retried for a while, so it never oscillates; at the lowest scale it drops a tier.
  govern(gapMs, slotMs) {
    if (this.quality !== 'auto' || performance.now() < (this.settleUntil || 0)) return;
    const g = this.gov || (this.gov = { late: 0, roomy: 0, lockUntil: 0, lockMs: 15000, raisedAt: -1e9 });
    const gpu = this.gpuTimer.ms, now = performance.now();
    // Frames also come late when the browser hands out fewer of them (a power saver, a covered window). If the
    // deck's own work fills only a small part of the wait, a coarser picture would not bring them back: the
    // screen's pace has changed, so that is measured again instead.
    const slow = gapMs > slotMs * 1.45, ours = gpu == null || Math.max(gpu, this.stats.cpu) > gapMs * .3;
    const late = (slow && ours) || (gpu != null && gpu > slotMs * .9);
    g.paced = (g.paced || 0) * .94 + (slow && !ours ? .06 : 0);
    if (g.paced > .6) { g.paced = 0; this.refreshHz = 0; this.rf = []; this.rq = []; }
    g.late = g.late * .94 + (late ? .06 : 0);
    const spare = gpu != null ? gpu < slotMs * .45 : !late;
    g.roomy = spare ? g.roomy + gapMs : 0;
    if (g.late > .4) {
      g.late = 0; g.roomy = 0;
      if (now - g.raisedAt < 6000) { g.lockMs = Math.min(300000, g.lockMs * 2); g.lockUntil = now + g.lockMs; }
      if (this.scaleIx < SCALES.length - 1) { this.scaleIx++; this.resizePixels(); }
      else if (TIER_ORDER.indexOf(this.tierAuto) < TIER_ORDER.length - 1) {
        this.tierAuto = TIER_ORDER[TIER_ORDER.indexOf(this.tierAuto) + 1];
        this.scaleIx = 1;
        this.applyQuality();
      }
      this.settle(1500);
    } else if (this.scaleIx > 0 && now > g.lockUntil && g.roomy > (gpu != null ? 6000 : 15000)) {
      g.roomy = 0; g.raisedAt = now;
      this.scaleIx--; this.resizePixels();
      this.settle(1500);
    } else if (this.scaleIx === 0 && gpu != null && gpu < slotMs * .3 && this.tierAuto !== this.tierDetected && now > g.lockUntil && g.roomy > 20000) {
      // a tier dropped for a passing slowdown comes back, but only with the GPU timer's word for it
      g.roomy = 0; g.raisedAt = now;
      this.tierAuto = TIER_ORDER[TIER_ORDER.indexOf(this.tierAuto) - 1];
      this.scaleIx = 2;
      this.applyQuality();
    }
  }

  // how many drawn pixels a centimetre of the deck takes
  pxPerCm() {
    const cam = this.camera, dist = cam.position.distanceTo(this.camTarget || cam.position);
    return this.renderer.domElement.height / (2 * Math.max(1, dist) * Math.tan(cam.fov * Math.PI / 360));
  }

  // How far the picture moved since `from`, in drawn pixels: the camera's position and aim, and the
  // framing. The deck's region on the page (the idle layout, an open panel) shifts the picture through
  // the view offset alone, with the camera standing still, so that counts as much as a camera move.
  viewShift(from) {
    if (!from) return Infinity;
    const cam = this.camera, e = cam.matrixWorld.elements, v = this.viewFrame, pr = this.renderer.getPixelRatio();
    const dist = cam.position.distanceTo(this.camTarget || cam.position);
    const dp = Math.hypot(e[12] - from[0], e[13] - from[1], e[14] - from[2]);
    const dd = Math.hypot(e[8] - from[3], e[9] - from[4], e[10] - from[5]) * dist;
    const frame = (Math.hypot(v[0] - from[6], v[1] - from[7]) + Math.abs(v[2] - from[8]) + Math.abs(v[3] - from[9])) * pr;
    return (dp + dd) * this.pxPerCm() + frame + Math.abs(Math.log(cam.fov / from[10])) * v[3] * .5 * pr;
  }
  viewSig() { const e = this.camera.matrixWorld.elements, v = this.viewFrame; return [e[12], e[13], e[14], e[8], e[9], e[10], v[0], v[1], v[2], v[3], this.camera.fov]; }

  // Lays the reflections and the occlusion where the camera (eye: its matrix onto the screen) sees them now, and returns those that no longer
  // fit, the worst first, each with what it is to be remembered by (see Taken). The turning platter does not count, it is round, nor does a
  // step that shows only as a part of a pixel. Each is a good part of a frame and several at once make a late one, so they are taken one
  // at a time; together only when things move so fast that waiting would show.
  // moved: where each part stands, in centimetres at its far end; lit: what lights the picture, in shares.
  outdated(eye) {
    const { width: w, height: h } = this.sceneRT, fine = this.T.dof, L = this.rig, at = this.key.position, rec = this.recordGroup.position, aim = this.lampAim || rec;
    const yaw = this.armYaw.rotation.y, pitch = this.armPitch.rotation.z, all = [rec.y, this.lampUp * 5.3, aim.x * .1, aim.z * .1, (this.shadowed || 0) * 1e3];          // touch(): as if something had moved ten metres, once its shadows are drawn, which the mirrors show
    const stands = [...all, yaw * 7, pitch * 7, this.lift * .4, this.lidOpen, this.knob.rotation.y * 1.2, this.fader?.position.z ?? 0, (this.selector?.rotation.y ?? 0) * 1.4, this.pressing ? this.pressing.cap.position.y - this.pressing.cap.userData.rest : 0];
    const hangs = [...all, yaw * ARM_L, pitch * ARM_L];
    const lit = [L.keyI / 3, L.boxI / 5, L.sunI / 3, L.env, L.key.r, L.key.g, L.key.b, at.x / 60, at.y / 60, at.z / 60, this.lampLevel || 0, this.strobeLevel || 0, this.strobeU.uSmear.value, this.ledsNow || 0, this.shone || 0];
    const [body, record] = this.mirrors, px = this.pxPerCm(), glow = this.glow || 1, due = [];
    const look = (p, slack, moved, lit) => {
      const now = { px, moved, lit, glow };
      p.lay(eye);
      const off = p.off(eye, now, w, h) / slack;
      if (!(off <= 1)) due.push({ p, now, off });
    };
    look(this.aoShot, fine ? .6 : 1, [...stands, ...hangs, this.lidOpen * 20], []);
    if (this.stats.drawn > 1) {
      look(body, fine ? .2 : .25, stands, lit); look(record, fine ? .3 : .4, hangs, lit);          // the grooves blur theirs
      if (this.away > 0 || (this.live && this.liveIn) || (this.ground.visible && this.prime)) look(this.tableMirror, fine ? .6 : 1, stands, lit);        // never a sharp one
    }
    due.sort((a, b) => b.off - a.off);
    const full = this.key.shadow.needsUpdate || this.shadeDirty;                                                              // something else is drawn in this frame already
    return due.filter(({ off }, i) => off === Infinity || (off > 2 ? fine || !this.awayAnim || i < 3 : !i && !full));
  }

  // Light the deck like the room behind it. room: { id, img (url or null), light }. The photo is read
  // for the room's own light; `light` tunes what a picture cannot say: a fire's flicker (flicker), the
  // colour of a lamp or tube (key, rim), how strong they and the soft fill are (keyI, rimI, boxI:
  // multipliers), how deep the main shadow is (shade), and a hard
  // window light through blinds, panes or leaves (gobo, sun colour, sunI, sunAt [x, y, z]).
  setRoom(room) {
    this.room = room; this.roomId = room.id + (room.flip ? ':flip' : '');
    this.side = room.flip ? -1 : 1;
    this.openLive(room.live);
    this.settle(1500);
    this.touch();
    const L = room.light || {}, flicker = L.flicker || 0;
    this.key.shadow.intensity = L.shade ?? .88;      // a room's walls send some of the light back into the shadows
    const sunlight = () => {
      const t = this.rigTarget;
      t.sunI = L.gobo ? (L.sunI ?? 2.6) : 0;
      if (!L.gobo) return;
      t.sun.set(L.sun || '#ffd9a8');
      t.sunPos.copy(inView(L.sunAt || [-80, 60, 0], this.side, 340));      // far enough for its rays to run almost parallel
      this.sun.map = this.gobo(L.gobo);
    };
    sunlight();                            // known at once; the rest waits for the photo
    const tune = () => {
      const t = this.rigTarget;
      if (L.key) t.key.set(L.key);
      if (L.rim) t.rim.set(L.rim);
      if (L.keyI) t.keyI *= L.keyI;
      if (L.fill) t.env *= L.fill;
      if (L.sky) { const c = new THREE.Color(L.sky); t.tint.multiply(c.multiplyScalar(1 / (.2126 * c.r + .7152 * c.g + .0722 * c.b))); }
      if (L.keyAt) t.keyPos.copy(inView(L.keyAt, this.side, 95));
      // Seen from above, a window behind the deck would mirror straight into the camera and turn black vinyl silver: up close
      // its light comes from overhead, and goes back to the window as the deck steps into the room
      t.keyNear = L.keyAt?.[2] < -10 ? inView([L.keyAt[0], L.keyAt[1], 16], this.side, 95) : t.keyPos.clone();
      t.wide = L.wide ?? KEY_SIZE; t.near = L.near ?? (t.wide < .25 ? 130 : 300);
      if (L.rimI) t.rimI *= L.rimI;
      if (L.rimAt) t.rimPos.copy(inView(L.rimAt, this.side, 95));
      if (L.boxI) t.boxI *= L.boxI;
      sunlight();
    };
    if (!room.img) {
      this.roomEnv = null; this.daylight = .9;
      Object.assign(this.rigTarget, cloneRig(STUDIO_RIG), { flicker });
      tune();
      this.useEnvironment(this.studio);
      return;
    }
    const light = (a) => {
      this.daylight = smooth(Math.max(0, Math.min(1, (a.brightness - .12) / .26)));
      const white = new THREE.Color(1, 1, 1), B = Math.sqrt(a.brightness);
      Object.assign(this.rigTarget, {
        key: white.clone().lerp(a.light, .5),
        keyI: Math.max(1.6, Math.min(3, 1.3 + 2.9 * B)),
        keyPos: new THREE.Vector3(-58 + 116 * a.side, 52 + 18 * (1 - a.height), 26),
        rim: white.clone().lerp(a.light, .6),
        rimI: Math.max(.35, Math.min(1.3, .25 + a.peak * .9)),
        rimPos: new THREE.Vector3(-45 + 90 * a.side, 42, -55),
        box: white.clone().lerp(a.ambient, .38),
        boxI: Math.max(1.6, Math.min(5.2, 1.4 + 9 * a.brightness)),
        env: Math.max(.6, Math.min(.95, .5 + .7 * B)),
        flicker,
        // reflections carry half of the room's colour, or silver turns to brass; matte surfaces take on more of it
        tint: white.clone().lerp(a.ambient.clone().multiplyScalar(1 / (.2126 * a.ambient.r + .7152 * a.ambient.g + .0722 * a.ambient.b)), .14),
        sun: this.rigTarget.sun, sunPos: this.rigTarget.sunPos,
        keyNear: this.rigTarget.keyNear,
      });
      tune();
    };
    const use = (env) => { this.roomEnv = env.target.texture; this.useEnvironment(env); };
    const cached = this.roomEnvs.get(this.roomId), id = this.roomId;
    if (cached) { light(cached.a); use(cached); return; }
    const photo = this.picture(room.img);
    photo.loaded.then((ok) => {
      const make = () => {
        if (!ok || this.roomId !== id) return;                             // another room was picked meanwhile
        const a = analyseRoom(photo);
        if (room.flip) a.side = 1 - a.side;
        light(a);
        const env = { ...skyPicture(this.renderer, this.pmrem, { map: photo, flip: room.flip, shines: a.shines, room: a.room, fill: this.fillPicture(this.rigTarget) }), a };
        this.roomEnvs.set(id, env);
        this.forget(photo);
        use(env);
      };
      // its small shaders would queue behind the deck's and hold the page until those are done (see loop)
      this.jobs.push(make);
    });
  }

  // ease the light rig toward the room's; the key light also casts the deck's shadows
  stepRig(dt, calm) {
    const r = this.rig, t = this.rigTarget, k = calm ? 1 : 1 - Math.exp(-2.6 * dt);
    let moved = 0;
    for (const c of ['key', 'rim', 'box', 'sun', 'tint']) r[c].lerp(t[c], k);
    for (const v of ['keyPos', 'keyNear', 'rimPos', 'sunPos']) { moved += r[v].distanceTo(t[v]); r[v].lerp(t[v], k); }
    for (const n of ['keyI', 'rimI', 'boxI', 'env', 'flicker', 'sunI', 'wide', 'near']) r[n] += (t[n] - r[n]) * k;
    // a light on its way needs its own shadows drawn again; the parts, and the shade they give each other, stand where they stood
    if (moved > .05 || (this.awayAnim && r.keyNear.distanceTo(r.keyPos) > 1)) this.lightMoved = true;
    this.lively = moved > .01 || r.flicker > .01 || r.key.manhattanDistanceTo?.(t.key) > .003
      || Math.abs(t.keyI - r.keyI) + Math.abs(t.boxI - r.boxI) + Math.abs(t.sunI - r.sunI) + Math.abs(t.env - r.env) > .004;
    // fire never burns steady: three slow, incommensurate waves, a few percent deep
    const ts = performance.now() / 1000;
    // Beside a real one the deck brightens and dims with its flames, each light as far as it is theirs. Measured in the room where the deck stands: of what comes from the hearth's side
    // three quarters are the fire's, from above two fifths, from the lamp's side a tenth.
    const real = this.live && this.liveIn, beat = r.flicker * (real ? this.live.level * this.live.flicker - 1 : .05 * Math.sin(ts * 7.3) + .035 * Math.sin(ts * 12.9 + 1.7) + .03 * Math.sin(ts * 2.3 + .4));
    const fl = 1 + beat * (real ? .1 : 1), sky = 1 + beat * (real ? .6 : .5);
    this.glow = real ? sky : fl; const all = 1 + beat * .4; this.brighter = real ? Math.max(.5, Math.min(2, all / (this.allWas || all))) : 1; this.allWas = all;           // (how much brighter than a frame ago: see gather in lens.js)
    this.key.color.copy(r.key); this.key.intensity = r.keyI * fl; this.key.position.lerpVectors(r.keyNear, r.keyPos, this.away || 0);
    const at = this.key.position; this.floorShadow.position.x = -4.4 * at.x / at.y; this.floorShadow.position.z = -2.6 * at.z / at.y;   // away from the light
    this.sun.color.copy(r.sun); this.sun.intensity = r.sunI; this.sun.position.copy(r.sunPos);
    // each shadow map just deep enough for the deck and the table round it, and as wide a lamp as its room would have
    for (const [light, deep] of [[this.key, 66], [this.sun, 84]]) {
      const d = light.position.length(), c = light.shadow.camera;
      if (light === this.sun) light.angle = Math.atan(SUN_R / d);
      if (Math.abs(c.near - d + deep) > .01) { c.near = d - deep; c.far = d + deep; c.updateProjectionMatrix(); }
    }
    // how bright the things under a part are, for its reflections (see below())
    const away = this.away || 0, tone = this.tableTone, K = Object.fromEntries(Object.entries(SKY).map(([k, u]) => [k, u.value]));
    const lit = lightOnTop(r), sun = r.sun.clone().multiplyScalar(r.sunI * up(r.sunPos) / Math.PI), body = this.bodyTone ||= new THREE.Color(.3, .3, .3);
    K.uRoom.copy(r.tint); K.uKeyFrom.set(...at.clone().setLength(r.near).toArray(), r.near);
    K.uTopSky.copy(lit).multiply(body); K.uTopSun.copy(sun).multiply(body);
    K.uVinyl.copy(lit).multiplyScalar(.12).add(lit.clone().multiply(this.recMat.color)); K.uLabel.copy(lit).add(sun).multiply(this.labelTone ||= new THREE.Color(.45, .4, .34));
    SKY.uStand.value = tone ? away : 0;
    if (tone && away) {
      if (this.board.visible) { K.uTableSky.copy(lit).multiply(tone); K.uTableSun.copy(sun).multiply(tone); }
      else { K.uTableSky.copy(tone).lerp(new THREE.Color().setScalar(.2126 * tone.r + .7152 * tone.g + .0722 * tone.b), .3); K.uTableSun.setScalar(0); }          // the photo's table is lit already; its tint held back like the room's
    }
    this.tableU.uSkyLit.value.copy(r.tint).multiplyScalar(r.env * FILL * this.tableShade.bright);
    this.tableU.uSunny.value = Math.min(1, r.sunI);                                   // the sun stands in every room's scene, and shines in some
    this.tableU.uKeyLit.value.copy(this.key.color).multiplyScalar(r.keyI * up(at) / Math.PI);
    K.uSunAt.copy(this.sun.shadow.matrix);
    const [first, second] = SOFT.uSpotSoft.value;
    SoftShadows.measure(this.key, r.wide, SOFT.uKeySoft.value);
    SoftShadows.measure(this.sun, SUN_SIZE * this.sun.position.length(), first); SoftShadows.measure(this.lampLight, LAMP_SIZE, second);        // three puts the one with a cookie first
    this.scene.environmentIntensity = r.env * sky;
  }

  buildDeck() {
    const deck = new THREE.Group();
    this.scene.add(deck);
    this.deck = deck;
    this.halos = [];
    this.silkMats = []; this.engraveMats = [];
    const metal = this.metalMat = new THREE.MeshPhysicalMaterial({ metalness: 1, roughness: .22, color: '#e9e9ec' });
    this.metalMats = [metal];
    const chrome = new THREE.MeshPhysicalMaterial({ metalness: 1, roughness: .07, color: '#f2f2f4' });
    chrome.userData.rough = .07;
    this.metalMats.push(chrome);
    const darkSatin = new THREE.MeshPhysicalMaterial({ color: '#1c1c1e', roughness: .55, metalness: .2, clearcoat: .3, clearcoatRoughness: .4 });
    const rubber = new THREE.MeshPhysicalMaterial({ color: '#1d1d1e', roughness: .86 });
    // the hardware's surfaces: brushed and knurled metal, black powder coat, the white of an index line
    const br = brushedMaps(), kn = knurlMaps();
    const brushed = this.brushedMat = new THREE.MeshPhysicalMaterial({ metalness: 1, roughness: 1, roughnessMap: br.rough, normalMap: br.normal, normalScale: new THREE.Vector2(.3, .3), anisotropy: .62, anisotropyRotation: Math.PI / 2 });
    brushed.userData.brushed = true;
    const knurled = this.knurledMat = new THREE.MeshPhysicalMaterial({ metalness: 1, roughness: .44, map: kn.tone, normalMap: kn.normal, normalScale: new THREE.Vector2(.75, .75) });
    knurled.userData.rough = .44;
    this.metalMats.push(brushed, knurled);
    const powder = this.powderMat = new THREE.MeshPhysicalMaterial({ color: '#252528', roughness: .56, normalMap: powderNormal(), normalScale: new THREE.Vector2(.5, .5) });
    this.indexMat = new THREE.MeshPhysicalMaterial({ color: '#f1ede4', roughness: .5 });
    this.holeMat = new THREE.MeshBasicMaterial({ color: '#020202' });      // looking into a slot
    const add = (mesh, parent = deck) => { mesh.castShadow = true; mesh.receiveShadow = true; parent.add(mesh); return mesh; };

    // the deck sits over a photograph, not a modelled floor: a hard cast shadow on an invisible plane
    // reads as a dark polygon there. Instead a soft penumbra, pushed away from the key light, plus a
    // tight contact shadow. Both fade out in every direction and cost two textured quads.
    this.noAO = this.noAO || [];
    const castMap = contactShadow(44, 16), contactMap = contactShadow();
    const cast = new THREE.Mesh(new THREE.PlaneGeometry(...castMap.userData.size), new THREE.MeshBasicMaterial({ map: castMap, transparent: true, opacity: .42, depthWrite: false }));
    cast.rotation.x = -Math.PI / 2; cast.position.y = .01; this.scene.add(cast);
    const contact = new THREE.Mesh(new THREE.PlaneGeometry(...contactMap.userData.size), new THREE.MeshBasicMaterial({ map: contactMap, transparent: true, opacity: .68, depthWrite: false }));
    contact.rotation.x = -Math.PI / 2; contact.position.y = .02; this.scene.add(contact);
    this.noAO.push(cast, contact);
    this.floorShadow = cast; this.soft = [[cast, .42], [contact, .68]];
    // The table itself, for the shadow maps alone: these blur depth, and beside the deck's edge an endless drop would blur in
    // and wipe the shadows out in a ragged line.
    const table = new THREE.Mesh(new THREE.PlaneGeometry(130, 130).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: false }));
    table.castShadow = true; table.renderOrder = 9; this.scene.add(table); this.noAO.push(table);

    // plinth on a recessed dark base, with isolation feet
    // (brushing runs left to right and stretches highlights across itself)
    this.bodyMat = new THREE.MeshPhysicalMaterial({ color: '#ffffff', anisotropyRotation: Math.PI / 2, clearcoatNormalMap: lacquerWaves(), clearcoatNormalScale: new THREE.Vector2(.0022, .0022) });
    this.woodU = { uPore: { value: br.rough }, uWood: { value: 0 }, uTone: { value: new THREE.Color(1, 1, 1) }, uHues: { value: 1 } };
    this.bodyMat.onBeforeCompile = (sh) => {
      Object.assign(sh.uniforms, SKY, SOFT, this.woodU, this.mirrors[0].u);
      sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec2 vCm;').replace('#include <uv_vertex>', '#include <uv_vertex>\nvCm = uv;');
      sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>${MIRROR_GLSL}
          varying vec2 vCm; uniform sampler2D uPore; uniform float uWood, uHues; uniform vec3 uTone;`)
        // A scan brought to another average colour channel by channel has its small differences in hue blown up with it: olive and
        // orange streaks no tree has. Each point keeps how light it is and only a part (uHues) of its own hue.
        .replace('#include <map_fragment>', `#include <map_fragment>
          if (uHues < 1.) {
            vec3 own = diffuseColor.rgb / uTone;
            diffuseColor.rgb = uTone * mix(vec3(dot(own, vec3(.3, .59, .11))), own, uHues);
          }`)
        // open pores along the grain, finer than a scan of the whole board can hold: seen from near, gone from afar
        .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>
          float pore = uWood * smoothstep(.65, .55, texture2D(uPore, vCm * vec2(.13, .075)).g) * smoothstep(.75, .35, texture2D(uPore, vCm.yx * vec2(.031, .009)).g + .1);
          diffuseColor.rgb *= 1. - .42 * pore;
          roughnessFactor = min(1., roughnessFactor + .2 * pore);`)
        .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
          float upward = dot(nonPerturbedNormal, normalize((viewMatrix * vec4(0., 1., 0., 0.)).xyz)), level = smoothstep(.97, .998, upward);
          // The end of the plinth is seen almost edge on, and there even oil on wood would mirror the whole bright room: a pale grey board beside a
          // brown front. A sanded, sprayed side is never that true, so there it keeps a soft sheen and its own colour; lacquer and stone keep more of the mirror.
          float held = 1. - (.62 + .16 * uWood) * (1. - metalnessFactor) * (1. - smoothstep(.1, .6, abs(upward))) * (1. - smoothstep(.22, .7, dot(geometryNormal, geometryViewDir)));
          radiance *= held;
          #ifdef USE_CLEARCOAT
            clearcoatRadiance *= held;
          #endif
          // bare metal in a white room is brighter than the picture can show, and burnt out it is white paint: its brightest light is bent down
          #ifndef USE_ANISOTROPY
            radiance *= 1. + .4 * metalnessFactor;                                              // the light tier: its lines do not reach as far for light
          #endif
          radiance = mix(radiance, radiance / (1. + .45 * max(radiance.r, max(radiance.g, radiance.b))), metalnessFactor);
          vec4 onTop; vec2 seenAt = mirrorAt();
          #ifdef USE_CLEARCOAT                                                                   // the light tier goes without
            onTop = mirrored(seenAt, (geometryClearcoatNormal - nonPerturbedNormal).xy * 420., .6 + 9. * material.clearcoatRoughness) * level;
            clearcoatRadiance = clearcoatRadiance * (1. - onTop.a) + onTop.rgb;
          #endif
          onTop = mirrored(seenAt, vec2(0.), 4.) * level * metalnessFactor * .7;                 // brushed metal: a broad, soft one
          radiance = radiance * (1. - onTop.a) + onTop.rgb;`);
    };
    this.plinth = add(new THREE.Mesh(veneerUV(new RoundedBoxGeometry(PL.w, PL.h, PL.d, 5, EDGE), PL.w, PL.h, PL.d, EDGE), this.bodyMat));
    this.plinth.position.y = PL.y0 + PL.h / 2;
    const base = add(new THREE.Mesh(new RoundedBoxGeometry(PL.w - 1.6, .9, PL.d - 1.6, 3, .3), darkSatin));
    base.position.y = PL.y0 - .2;
    for (const [x, z] of [[-18.5, 13], [18.5, 13], [-18.5, -13], [18.5, -13]]) {
      const foot = add(new THREE.Mesh(new THREE.CylinderGeometry(2.1, 2.3, .95, 64), rubber));
      foot.position.set(x, .48, z);
      const ring = add(new THREE.Mesh(new THREE.CylinderGeometry(2.15, 2.15, .18, 64), metal));
      ring.position.set(x, .98, z);
    }

    // platter: machined rim with strobe dots, chamfered top under the mat
    const pGroup = new THREE.Group();
    pGroup.position.set(C.x, PLATTER.y, C.z);
    pGroup.userData.live = true;
    deck.add(pGroup);
    this.platterGroup = pGroup;
    const strobe = strobeMap();
    this.rimMat = new THREE.MeshPhysicalMaterial({ metalness: 1, roughness: .26, color: '#e9e9ec', map: strobe, bumpMap: strobe, bumpScale: RIM_BUMP });
    this.rimTopMat = new THREE.MeshPhysicalMaterial({ metalness: 1, roughness: .18, color: '#e9e9ec', anisotropy: .8, anisotropyMap: circularAniso(512) });
    this.metalMats.push(this.rimMat, this.rimTopMat);
    const rim = add(new THREE.Mesh(new THREE.CylinderGeometry(PLATTER.r, PLATTER.r - .25, PLATTER.h - .1, 256, 1, true), this.rimMat), pGroup);
    rim.position.y = PLATTER.h / 2 - .05;
    add(new THREE.Mesh(turned([[PLATTER.r, PLATTER.h - .1], [PLATTER.r - .02, PLATTER.h, .07], [PLATTER.r - .3, PLATTER.h]]), metal), pGroup);
    const ptop = add(new THREE.Mesh(new THREE.RingGeometry(3, PLATTER.r - .28, 256, 1), this.rimTopMat), pGroup);
    ptop.rotation.x = -Math.PI / 2; ptop.position.y = PLATTER.h;
    const well = add(new THREE.Mesh(turned([[PLATTER.r + .52, -.02], [PLATTER.r + .52, .26, .07], [PLATTER.r - 3, .26]]), powder));
    well.position.set(C.x, TOP, C.z);

    // mat
    this.matMat = new THREE.MeshPhysicalMaterial({ color: '#141414', map: this.WHITE, roughness: .95, sheen: .01 });
    const mat = add(new THREE.Mesh(discUV(new THREE.CylinderGeometry(15.15, 15.15, MAT_T, 192)), this.matMat), pGroup);
    mat.position.y = PLATTER.h + MAT_T / 2;
    mat.userData.live = true;
    this.matMesh = mat;

    // record: vinyl whose grooves run around it, so it is their profile, not the surface, that catches the light
    // (see recordProfile). The direction of the grooves follows from where on the disc a pixel is.
    this.recU = { uProfile: { value: recordProfile() }, uDetail: { value: dataTex(1, 1, new Uint8Array([128, 0, 0, 255])) } };
    inWorker(recordDetail, this.T.pbr === '1k' ? 1024 : 2048).then(({ size, d }) => {
      const t = new THREE.DataTexture(d, size, size, THREE.RGFormat);
      t.magFilter = THREE.LinearFilter; t.minFilter = THREE.LinearMipmapLinearFilter; t.generateMipmaps = true;
      t.anisotropy = this.maxAniso; t.needsUpdate = true;
      this.recU.uDetail.value.dispose(); this.recU.uDetail.value = t;
      this.touch();
    });
    this.recMat = new THREE.MeshPhysicalMaterial({
      color: '#0b0b0c', map: this.WHITE, roughness: 1, anisotropy: .9, clearcoat: .2, clearcoatRoughness: .12, specularIntensity: .9,
    });
    this.recMat.onBeforeCompile = (sh) => {
      Object.assign(sh.uniforms, SKY, SOFT, this.recU, this.mirrors[1].u);
      sh.fragmentShader = sh.fragmentShader
        .replace('#include <common>', `#include <common>
uniform sampler2D uProfile, uDetail;${MIRROR_GLSL}`)
        .replace('#include <roughnessmap_fragment>', `
          vec2 discAt = vUv - .5;
          float discR = length(discAt);
          vec2 outward = discAt / max(discR, 1e-4);
          // (softer where the rings are seen flat, before and behind the spindle: where a song ends the shine jumps within less than a pixel, and the
          // ring would break into dashes. At the sides they stay crisp)
          float flatly = smoothstep(.5, .12, dot(normalize(vNormal), normalize(vViewPosition))) * smoothstep(.3, .85, fwidth(discR) / max(1e-6, length(fwidth(vUv))));
          vec4 groove = texture2D(uProfile, vec2(discR * 2., .5), .6 + 2.1 * flatly);
          // seen flat, the step at the end of a song is thinner than a pixel and half of it faces away from the eye: it would break into white dashes
          groove.b *= 1. - smoothstep(.012, .045, fwidth(discR) * ${(2 * REC.r).toFixed(1)});
          vec2 detail = texture2D(uDetail, vUv).rg;
          float music = smoothstep(.5, .95, groove.g), dust = detail.g;
          float roughnessFactor = roughness * (groove.r + (detail.r - .5) * .17 * music);
          groove.g *= 1. - (1. - detail.r) * .16 * music;
          diffuseColor.rgb *= 1. - music * (.1 + .16 * detail.r);          // light lost between the groove's walls: shows on pale vinyl
          diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.3, .28, .25), dust * .55);
          roughnessFactor = mix(roughnessFactor, .95, dust * .8);
          groove.g *= 1. - dust * .8;`)
        .replace('#include <normal_fragment_maps>', `
          // near enough to see them, the grooves stand out one by one: each cut a little differently, wandering with the music
          float turnAt = discR * ${(2 * REC.r * 26).toFixed(1)} + (detail.r - .5) * .7, step1 = fwidth(turnAt);
          float ridge = sin(6.2831853 * turnAt) * (.35 + .65 * fract(sin(floor(turnAt) * 12.9898) * 43758.547));
          float shown = music * (1. - smoothstep(.22, .5, step1)) * (1. - dust);
          normal = normalize(tbn * vec3(-outward * (groove.b + ridge * .2 * shown), 1.));
          diffuseColor.rgb *= 1. - .3 * shown * max(0., -ridge);
          roughnessFactor = sqrt(clamp(roughnessFactor * roughnessFactor + 2.5 * max(0., groove.a - groove.b * groove.b), 0., 1.));`)
        // the arm and the stylus over the vinyl: the grooves smear their image outward, the smooth wax between hardly
        .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
          vec2 across = vec2(dFdx(discR), dFdy(discR));
          if (uMirrorOn > 0.) {
          across *= (.012 * groove.g + .001) / max(dot(across, across), 1e-9);
          vec4 above = vec4(0.); vec2 seenAt = mirrorAt();
          float gap = max(1.2, log2(max(1., length(across) / 2.)) + .4);                    // each sample as wide as the step to the next
          for (int i = -2; i <= 2; i++) above += mirrored(seenAt, across * float(i) / 2., gap) * (3. - abs(float(i))) / 9.;
          radiance = radiance * (1. - above.a) + above.rgb;
          #ifdef USE_CLEARCOAT
            clearcoatRadiance = clearcoatRadiance * (1. - above.a) + above.rgb;
          #endif
          }
          // seen this flat, one wall of a groove hides much of the next: only the smooth wax between two songs mirrors in full
          // And what the rings smear over the whole disc is the average of a dim room and its one bright window: taken in full it lies on black
          // vinyl as a grey veil and turns oxblood to milk. The lamps' own wedges, which make it a record, keep all of theirs.
          float walls = .66 - music * mix(.08, .25, pow(1. - saturate(dot(geometryNormal, geometryViewDir)), 3.));
          radiance *= walls;
          #ifdef USE_CLEARCOAT
            clearcoatRadiance *= walls;
          #endif`)
        // three stretches a highlight along this direction: across the grooves, the two wedges of a real record
        .replace('#include <lights_physical_fragment>', THREE.ShaderChunk.lights_physical_fragment
          .replace('vec2 anisotropyV = anisotropyVector;', 'vec2 anisotropyV = outward * groove.g * anisotropyVector.x;'));
    };
    this.recEdgeMat = new THREE.MeshPhysicalMaterial({ color: '#0b0b0c', roughness: .5 });
    const rGroup = new THREE.Group();
    rGroup.position.set(C.x, REC_Y, C.z);
    rGroup.userData.live = true;
    deck.add(rGroup);
    this.recordGroup = rGroup;
    // no pressing is quite flat or has its hole quite in the middle: the disc sits in its group a fifth of a
    // millimetre tilted and a little off centre, so its highlights breathe once a turn
    const disc = new THREE.Group();
    disc.rotation.x = WARP; disc.position.x = .02;
    rGroup.add(disc);
    // the playing surface stops at the label edge, so label and vinyl never share a plane (no z-fighting)
    const rTop = add(new THREE.Mesh(new THREE.RingGeometry(REC.label - .02, REC.r, 384, 1), this.recMat), disc);
    rTop.rotation.x = -Math.PI / 2; rTop.position.y = REC.t;
    const rSide = add(new THREE.Mesh(new THREE.CylinderGeometry(REC.r, REC.r, REC.t, 384, 1, true), this.recEdgeMat), disc);
    rSide.position.y = REC.t / 2;
    this.labelMat = new THREE.MeshPhysicalMaterial({ color: '#ffffff', map: this.WHITE, normalMap: labelRelief(), normalScale: new THREE.Vector2(.55, .55), roughness: .78, sheen: .25, sheenRoughness: .8, sheenColor: '#ffffff' });
    const label = add(new THREE.Mesh(new THREE.CircleGeometry(REC.label, 192), this.labelMat), disc);
    label.rotation.x = -Math.PI / 2; label.position.y = REC.t - .01;
    this.runoutMat = new THREE.MeshStandardMaterial({ alphaMap: runoutTexture(), color: '#b9b4ab', roughness: .32, transparent: true, opacity: .34, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2 });
    const runout = new THREE.Mesh(new THREE.RingGeometry(REC.label, RUNOUT_R, 128, 1), this.runoutMat);
    runout.rotation.x = -Math.PI / 2; runout.position.y = REC.t + .004; runout.renderOrder = 2;
    disc.add(runout);

    // spindle
    const r0 = REC.hole - .05, spindle = add(new THREE.Mesh(turned([[r0, -.15], [r0, 1.3, .12], [r0 * .6, 1.6, .14], [0, 1.66]]), chrome));
    spindle.position.set(C.x, REC_Y, C.z);
    this.spindle = new THREE.Group(); this.spindle.userData.live = true;
    this.spindle.add(spindle); deck.add(this.spindle);

    this.buildArm(add, chrome, darkSatin);
    this.buildControls(add, darkSatin);
    this.buildLid();
    this.buildTable();
    for (const part of [pGroup, this.armPitch, this.cueGroup, deck]) fuse(part);
    for (const m of [...this.metalMats, this.bodyMat, darkSatin, rubber]) m.defines.MEETS_DECK = '';
    for (const m of [this.rimTopMat, metal, this.matMat, this.recEdgeMat]) m.defines.UNDER_RECORD = '';
    this.findPickables();
    this.drawOrder();
  }

  // From the front to the back, so that what is covered is never shaded: under the record lie its mat, the
  // platter, its well and the plinth, five surfaces of the dearest pixels on screen. three would go by material.
  drawOrder() {
    const at = (o, n) => o?.traverse((m) => { if (m.isMesh && !m.material.transparent) m.renderOrder = n; });
    at(this.deck, -2); at(this.controls, -5); at(this.platterGroup, -3);
    at(this.recordGroup, -4); at(this.armYaw, -6);
    this.matMesh.renderOrder = -3.5;
    this.plinth.renderOrder = -1;
    // who shows in which mirror: on the plinth all that stands on it, on the record what hangs over it
    const box = new THREE.Box3();
    this.deck.updateMatrixWorld(true);
    this.scene.traverse((o) => { if (o.isLight) o.layers.enableAll(); });
    this.deck.traverse((o) => { if (o.isMesh && o !== this.plinth && !o.material.transparent && box.setFromObject(o).max.y > TOP + .05) o.layers.enable(1); });
    for (const o of [this.armYaw, this.lampPost, this.spindle]) o?.traverse((m) => m.layers.enable(2));
    this.deck.traverse((o) => { if (o.isMesh && !o.material.transparent) o.layers.enable(3); });      // and all of it in the table
    this.scene.traverse((o) => { if (o.isMesh) o.material.shadowSide = THREE.FrontSide; });         // the side toward the lamp: how high a thing stands sets how soft its shadow falls
  }

  findPickables() {
    this.pickables = [];
    this.deck.traverse((o) => { if (o.userData.act) this.pickables.push(o); });
  }

  buildArm(add, chrome, darkSatin) {
    // The headshell and tube hang over the black record, the bearing stands on the body behind it, the controls in front:
    // each mirrors something else (see renderProbes)
    const sets = this.metalSets = { arm: [], base: [] };
    const among = (m) => { m.defines.AMONG_ARM = ''; return m; };                          // shaded by the parts around it, see skySeen
    const own = (m, set) => { const c = m.clone(); this.metalMats.push(c); sets[set].push(c); return set === 'base' ? among(c) : c; };
    const knurled = this.knurledMat, brushed = this.brushedMat, powder = among(this.powderMat.clone()), Y = new THREE.Vector3(0, 1, 0);
    const rubber = among(new THREE.MeshPhysicalMaterial({ color: '#2a2a2b', roughness: .55, normalMap: powder.normalMap, normalScale: new THREE.Vector2(.25, .25) }));
    const satin = own(this.metalMat, 'base'), polished = own(chrome, 'base'), cut = own(brushed, 'base'), grip = own(knurled, 'base');
    const print = among(new THREE.MeshPhysicalMaterial({ map: scaleRingTexture(), roughness: .45, clearcoat: .6, clearcoatRoughness: .2 }));

    // ---- fixed base, from the deck up, heights from its top: powder-coated plate with a polished inlay and three screws, height
    // collar with a knurled grip and a printed scale, sleeve with its lock knob, polished shaft
    const base = (geo, mat, x = 0, y = 0, z = 0) => { const m = add(new THREE.Mesh(geo, mat)); m.position.set(PIV.x + x, TOP + y, PIV.z + z); return m; };
    base(turned([[3.74, 0], [3.74, .12, .05], [3.6, .44, .12], [2, .46]]), powder);
    base(new THREE.TorusGeometry(3.12, .032, 8, 160).rotateX(Math.PI / 2), polished, 0, .455);
    const socket = (x, y, z, r, parent) => {                                              // a socket-head screw, its hexagon dark
      const g = new THREE.Group(); g.position.set(x, y, z); parent.add(g);
      add(new THREE.Mesh(turned([[r, -.06], [r, .07, .03], [r * .66, .09, .015], [r * .62, .02]]), polished), g);
      add(new THREE.Mesh(new THREE.CircleGeometry(r * .66, 6).rotateX(-Math.PI / 2), darkSatin), g).position.y = .022;
      return g;
    };
    for (const a of [.6, 2.75, 4.75]) socket(PIV.x + 2.72 * Math.cos(a), TOP + .46, PIV.z + 2.72 * Math.sin(a), .17, this.deck);
    base(turned([[2.36, .44], [2.36, .56, .035], [2.28, .61, .03], [2.2, .61]]), cut);
    base(turned([[2.3, .6], [2.3, 1.12]]), grip);
    base(turned([[2.2, 1.11], [2.36, 1.13, .03], [2.36, 1.24, .04], [2.16, 1.42, .06], [1.6, 1.44]]), cut);
    base(new THREE.CylinderGeometry(1.66, 1.66, .4, 128, 1, true), print, 0, 1.62);
    base(turned([[1.66, 1.81], [1.62, 1.86, .03], [1.14, 1.87, .02], [1.14, 2.52, .08], [.8, 2.55]]), powder);
    base(turned([[.86, 2.5], [.86, 3.5]]), polished);
    const lock = new THREE.Group(); lock.position.set(PIV.x - .42, TOP + 2.2, PIV.z + 1.02); lock.rotation.set(Math.PI / 2, 0, .39); this.deck.add(lock);
    add(new THREE.Mesh(turned([[.13, 0], [.13, .3]]), polished), lock);
    add(new THREE.Mesh(turned([[.1, .28], [.3, .29, .03], [.3, .62]]), grip), lock);
    add(new THREE.Mesh(turned([[.3, .62], [.3, .66, .03], [.2, .7, .03], [0, .71]]), cut), lock);
    // anti-skate dial on its pedestal
    const sx = -2.75, sz = -1.6;
    base(turned([[.62, .4], [.6, .52, .05], [.46, .56, .04], [.46, 1.06]]), powder, sx, 0, sz);
    base(turned([[.4, 1.02], [.7, 1.04, .04], [.7, 1.1]]), cut, sx, 0, sz);
    base(turned([[.68, 1.09], [.68, 1.6]]), grip, sx, 0, sz);
    base(turned([[.64, 1.59], [.7, 1.61, .03], [.7, 1.68, .04], [.56, 1.74, .03], [.52, 1.69, .02], [0, 1.71]]), cut, sx, 0, sz);
    base(new THREE.BoxGeometry(.05, .02, .26), this.indexMat, sx, 1.71, sz - .34);
    // cue lever: a post that stays put, the lever turning on its hub
    base(turned([[.5, .42], [.5, .56, .05], [.34, .62, .04], [.3, 1.72, .05], [.2, 1.76]]), satin, 2.9, 0, 1.2);
    const cueGroup = this.cueGroup = new THREE.Group();
    cueGroup.position.set(PIV.x + 2.9, TOP + 1.94, PIV.z + 1.2);
    cueGroup.userData.live = true;
    this.deck.add(cueGroup);
    add(new THREE.Mesh(turned([[0, -.27], [.27, -.26, .05], [.27, .26, .05], [0, .27]]).rotateX(Math.PI / 2), polished), cueGroup);
    add(new THREE.Mesh(new THREE.CylinderGeometry(.085, .125, 2, 32).rotateZ(-Math.PI / 2), polished), cueGroup).position.set(1.15, .03, 0);
    add(new THREE.Mesh(turned([[.1, 0], [.17, .06, .05], [.2, .62, .16], [0, .72]]).rotateZ(-Math.PI / 2), rubber), cueGroup).position.set(1.95, .03, 0);
    // cue platform: an arc round the pivot under the tube, rubber on metal, that rises to lift the arm wherever it is
    const cueA = 26 * Math.PI / 180, cueR = this.cueR = 4.4;
    const cp = { x: -cueR * Math.sin(cueA), z: cueR * Math.cos(cueA) };
    base(turned([[.56, 0], [.56, .12, .05], [.34, .2, .06], [.26, .3, .04], [.26, ARM_Y - TOP - .95]]), satin, cp.x, 0, cp.z);
    const cueBar = this.cueBar = new THREE.Group();
    cueBar.position.set(PIV.x + cp.x, ARM_Y - .82, PIV.z + cp.z); cueBar.rotation.y = -cueA; cueBar.userData.live = true;
    this.deck.add(cueBar);
    for (const [wide, thick, y, mat] of [[.2, .1, -.02, satin], [.16, .06, .08, rubber]]) {
      const s = new THREE.Shape(), half = .42;
      s.absarc(0, -cueR, cueR + wide, Math.PI / 2 + half, Math.PI / 2 - half, true); s.absarc(0, -cueR, cueR - wide, Math.PI / 2 - half, Math.PI / 2 + half, false);
      add(new THREE.Mesh(new THREE.ExtrudeGeometry(s, { depth: thick, bevelEnabled: true, bevelThickness: .03, bevelSize: .03, bevelSegments: 2, curveSegments: 40 }).rotateX(Math.PI / 2), mat), cueBar).position.y = y;
    }

    // ---- moving arm: yaw around the pillar, pitch for the lift; local +x runs from pivot to stylus
    const yaw = new THREE.Group();
    yaw.position.set(PIV.x, ARM_Y, PIV.z);
    yaw.userData.live = true;
    this.deck.add(yaw);
    chrome = among(own(chrome, 'arm'));
    const armBrushed = own(brushed, 'arm'), armKnurled = own(knurled, 'arm');
    const pitch = new THREE.Group();
    yaw.add(pitch);
    this.armYaw = yaw; this.armPitch = pitch;
    const arm = (m, parent = pitch) => add(m, parent);

    // bearing housing: turned body, a dark parting line, polished shoulder, cap with its screw; a bearing on each side
    arm(new THREE.Mesh(turned([[0, -.88], [1.42, -.88, .06], [1.56, -.74, .07], [1.56, .3, .04], [1.5, .34, .02]]), cut));
    arm(new THREE.Mesh(turned([[1.5, .33], [1.5, .4]]), darkSatin));
    arm(new THREE.Mesh(turned([[1.5, .39], [1.56, .42, .03], [1.56, .54, .05], [1.24, .84, .07], [.8, .87, .03], [.76, .81, .02], [.4, .81]]), satin));
    arm(new THREE.Mesh(turned([[.5, .78], [.5, .93, .05], [.4, .96, .03], [0, .965]]), powder));
    socket(0, .97, 0, .15, pitch);
    for (const side of [1, -1]) {
      const g = new THREE.Group(); g.position.z = side * 1.5; g.rotation.x = side * Math.PI / 2; g.position.y = -.2; pitch.add(g);
      arm(new THREE.Mesh(turned([[.6, 0], [.6, .13, .04], [.44, .17, .03], [.44, .44, .05], [.3, .48, .02], [.28, .4]]), polished), g);
      arm(new THREE.Mesh(new THREE.CircleGeometry(.29, 40).rotateX(-Math.PI / 2), darkSatin), g).position.y = .41;
    }
    // sockets for tube and counterweight shaft; the shaft; the weight: dished face, printed scale, groove, knurled grip, stepped end
    const along = (geo, mat, x, side = -1) => { const m = arm(new THREE.Mesh(geo.rotateZ(-side * Math.PI / 2), mat)); m.position.x = x; return m; };
    along(turned([[.7, 0], [.7, .22, .07], [.45, .36, .05], [.42, .42]]), satin, 1.48, 1);
    along(turned([[.64, 0], [.64, .16, .05], [.4, .28, .04], [.36, .32]]), satin, -1.5);
    along(turned([[.34, 0], [.34, 5.4]]), polished, -1.2);
    along(turned([[.36, .14], [1.02, .14, .03], [1.08, 0, .03], [1.4, 0, .05], [1.46, .07, .03], [1.46, .09]]), cut, -3.95);
    const scale = arm(new THREE.Mesh(new THREE.CylinderGeometry(1.465, 1.465, .5, 128, 1, true), print));
    scale.rotation.z = Math.PI / 2; scale.position.x = -4.28;
    along(turned([[1.46, .57], [1.46, .62, .02], [1.38, .63], [1.38, .7], [1.44, .71, .02]]), cut, -3.95);
    along(turned([[1.45, .71], [1.45, 2.46]]), grip, -3.95);
    along(turned([[1.42, 2.45], [1.46, 2.47, .02], [1.46, 2.6, .05], [1.34, 2.78, .06], [1.02, 2.82, .03], [.98, 2.74, .02], [.52, 2.74, .02], [.48, 2.86, .04], [0, 2.88]]), cut, -3.95);

    // headshell: placed so the stylus tip is exactly ARM_L ahead of the pivot, offset angle 22°
    const OFF = 22 * Math.PI / 180;
    const head = new THREE.Group();
    head.position.set(ARM_L, REC_TOP - ARM_Y, 0);
    head.rotation.y = OFF;
    pitch.add(head);
    // shell plate: tapered outline with two mounting slots, bevelled, brushed
    const shape = new THREE.Shape();
    shape.moveTo(.2, -.72); shape.quadraticCurveTo(.46, 0, .2, .72);
    shape.lineTo(-3.05, .62); shape.bezierCurveTo(-3.7, .6, -3.55, .27, -4, .27);          // drawn in to the neck
    shape.lineTo(-4, -.27); shape.bezierCurveTo(-3.55, -.27, -3.7, -.6, -3.05, -.62); shape.lineTo(.2, -.72);
    for (const y of [-.46, .46]) {
      const slot = new THREE.Path();
      slot.moveTo(-1.15, y - .1); slot.lineTo(-2.65, y - .1);
      slot.absarc(-2.65, y, .1, -Math.PI / 2, Math.PI / 2, true);
      slot.lineTo(-1.15, y + .1);
      slot.absarc(-1.15, y, .1, Math.PI / 2, -Math.PI / 2, true);
      shape.holes.push(slot);
    }
    const shellGeo = new THREE.ExtrudeGeometry(shape, { depth: .24, bevelEnabled: true, bevelThickness: .045, bevelSize: .045, bevelSegments: 3, curveSegments: 32 });
    const shell = arm(new THREE.Mesh(crown(shellGeo, 'z', { x: .05, y: .2 }), armBrushed), head);
    arm(new THREE.Mesh(new THREE.PlaneGeometry(1.9, 1.16).rotateX(-Math.PI / 2), this.holeMat), head).position.set(-1.9, 1.33, 0);
    shell.rotation.x = -Math.PI / 2; shell.position.y = 1.1;
    this.decal('crackle', 1.1, .275, { px: 74, weight: 600, spacing: .02 }, head, [-3.02, 1.392, 0], false).rotation.z = Math.PI / 2;
    // finger lift
    const liftCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(-1.5, 1.3, .62), new THREE.Vector3(-.9, 1.42, 1.25), new THREE.Vector3(-.2, 1.85, 1.8), new THREE.Vector3(.35, 2.35, 1.95),
    ]);
    arm(new THREE.Mesh(new THREE.TubeGeometry(liftCurve, 48, .085, 16, false), armBrushed), head);
    arm(new THREE.Mesh(new THREE.SphereGeometry(.12, 24, 12), armBrushed), head).position.set(.35, 2.35, 1.95);
    // cartridge: glossy black body, gold mounting face, stylus holder, cantilever and diamond
    const cartMat = new THREE.MeshPhysicalMaterial({ color: '#0b0b0c', roughness: .32, clearcoat: .9, clearcoatRoughness: .08 });
    const side = new THREE.Shape([[-2.46, .34], [-2.36, .24], [-.78, .24], [-.56, .42], [-.56, 1], [-2.46, 1]].map(([x, y]) => new THREE.Vector2(x, y)));
    const cart = new THREE.ExtrudeGeometry(side, { depth: 1.16, bevelEnabled: true, bevelThickness: .07, bevelSize: .06, bevelSegments: 4 }).translate(0, 0, -.58);
    arm(new THREE.Mesh(toCreasedNormals(cart, .5), cartMat), head);
    const accent = new THREE.MeshPhysicalMaterial({ color: '#c9a45c', metalness: 1, roughness: .25 });
    this.cartAccent = accent;
    arm(new THREE.Mesh(new RoundedBoxGeometry(.06, .56, 1.08, 2, .02), accent), head).position.set(-.48, .62, 0);
    arm(new THREE.Mesh(new RoundedBoxGeometry(.5, .32, .62, 3, .08), new THREE.MeshPhysicalMaterial({ color: '#3a3a3e', roughness: .5 })), head).position.set(-.3, .3, 0);
    const from = new THREE.Vector3(-.36, .2, 0), tip = new THREE.Vector3(0, .02, 0);
    const cant = arm(new THREE.Mesh(new THREE.CylinderGeometry(.018, .03, from.distanceTo(tip), 12), chrome), head);
    cant.position.copy(from).add(tip).multiplyScalar(.5);
    cant.quaternion.setFromUnitVectors(Y, tip.clone().sub(from).normalize());
    const diamond = arm(new THREE.Mesh(new THREE.ConeGeometry(.03, .07, 8), new THREE.MeshPhysicalMaterial({ color: '#ffffff', roughness: 0, metalness: .2, clearcoat: 1 })), head);
    diamond.position.set(0, .035, 0); diamond.rotation.z = Math.PI;
    // mounting screws in the slots
    for (const z of [-.46, .46]) {
      const screw = arm(new THREE.Mesh(turned([[.18, 0], [.18, .07, .03], [0, .1]]), chrome), head);
      screw.position.set(-1.95, 1.385, -z);
      const cut = arm(new THREE.Mesh(new THREE.BoxGeometry(.26, .03, .04), darkSatin), head);
      cut.position.set(-1.95, 1.485, -z); cut.rotation.y = .6;
    }
    const gold = new THREE.MeshPhysicalMaterial({ color: '#d4b26a', metalness: 1, roughness: .3 });
    // tonearm leads: four coloured wires from the cartridge pins to the headshell connector
    ['#c62828', '#2e7d32', '#1f4fa0', '#e8e6e0'].forEach((c, i) => {
      const zp = (i % 2 ? .22 : -.22), yp = i < 2 ? .78 : .48;
      const curve = new THREE.CatmullRomCurve3([
        new THREE.Vector3(-2.56, yp, zp), new THREE.Vector3(-2.95, yp - .08, zp * 1.25),
        new THREE.Vector3(-3.5, .92, zp * .8), new THREE.Vector3(-3.95, 1.05, zp * .6),
      ]);
      arm(new THREE.Mesh(new THREE.TubeGeometry(curve, 24, .04, 8, false), new THREE.MeshPhysicalMaterial({ color: c, roughness: .35, clearcoat: .5 })), head);
      const pin = arm(new THREE.Mesh(new THREE.CylinderGeometry(.05, .05, .14, 12), gold), head);
      pin.rotation.z = Math.PI / 2; pin.position.set(-2.55, yp, zp);
    });
    // the bayonet: the shell's round neck with its flange, a rubber washer, and the arm's knurled nut that draws them together. Each
    // ends where the next begins
    along(turned([[.2, 0], [.37, .03, .06], [.37, .44, .04], [.44, .47, .03], [.44, .56, .03], [.3, .57]]), armBrushed, -3.84).position.y = 1.22;
    along(turned([[.3, 0], [.455, .005, .02], [.455, .08, .02], [.3, .085]]), rubber, -4.41).position.y = 1.22;
    for (const m of pitch.children.slice(-2)) head.add(m);
    const back = new THREE.Vector3(-4.955, 1.22, 0).applyAxisAngle(Y, OFF).add(head.position);
    const collar2 = arm(new THREE.Mesh(turned([[.4, -.46], [.47, -.45, .03], [.48, -.4], [.48, .4], [.47, .45, .03], [.4, .46]]), armKnurled));
    collar2.position.copy(back); collar2.rotation.set(0, OFF, Math.PI / 2);
    const tubeEnd = back.clone().add(new THREE.Vector3(-.45, 0, 0).applyAxisAngle(Y, OFF));
    const ringA = arm(new THREE.Mesh(new THREE.TorusGeometry(.48, .05, 8, 48), chrome));
    ringA.position.copy(tubeEnd); ringA.rotation.set(0, OFF + Math.PI / 2, 0);
    const path = new THREE.CatmullRomCurve3([
      new THREE.Vector3(1.4, 0, 0), new THREE.Vector3(7, 0, 0), new THREE.Vector3(12, 0, -.15),
      new THREE.Vector3(15.5, 0, .7), new THREE.Vector3(tubeEnd.x - 1.4, tubeEnd.y * .7, tubeEnd.z - .3), tubeEnd,
    ], false, 'catmullrom', .5);
    arm(new THREE.Mesh(new THREE.TubeGeometry(path, 150, .38, 26, false), chrome));

    // ---- arm rest: post, rubber cradle and spring clip, placed where the S-tube really passes when
    // parked (the tube is curved, so that is not on the straight pivot-to-stylus line)
    let tp = path.getPoint(0);
    for (let k = 0; k <= 400; k++) { const q = path.getPoint(k / 400); if (Math.abs(q.x - 14.6) < Math.abs(tp.x - 14.6)) tp = q; }
    const parkPitch = .6 * Math.PI / 180;                          // pitch off the record (see step)
    const tubeY = ARM_Y + tp.x * Math.sin(parkPitch) + tp.y * Math.cos(parkPitch);
    const restAt = { x: PIV.x - tp.z, z: PIV.z + tp.x };            // local → world at REST (yaw −90°)
    // a rubber saddle with a round notch the tube drops into; the arm lifts ~0.9 cm on the cue before it
    // swings, which clears the saddle's cheeks (they rise 0.5 cm above the tube's underside)
    const cradle = tubeY - .93, h0 = cradle - TOP;                 // the bevelled notch bottom meets the tube
    add(new THREE.Mesh(turned([[.72, 0], [.72, .14, .05], [.46, .22, .06], [.36, .4, .08], [.34, h0 - .16, .04], [.52, h0 - .06, .04], [.52, h0 + .04, .03], [0, h0 + .05]]), this.metalMat)).position.set(restAt.x, TOP, restAt.z);
    const saddleShape = new THREE.Shape();
    saddleShape.moveTo(-.72, 0); saddleShape.lineTo(.72, 0); saddleShape.lineTo(.72, .88); saddleShape.lineTo(.45, .88);
    saddleShape.absarc(0, .9, .45, -.04, -Math.PI + .04, true);
    saddleShape.lineTo(-.72, .88); saddleShape.lineTo(-.72, 0);
    const saddleGeo = new THREE.ExtrudeGeometry(saddleShape, { depth: .62, bevelEnabled: true, bevelThickness: .1, bevelSize: .09, bevelOffset: -.03, bevelSegments: 5, curveSegments: 32 });
    saddleGeo.translate(0, 0, -.31);
    const saddle = add(new THREE.Mesh(toCreasedNormals(saddleGeo, 1), rubber));
    saddle.position.set(restAt.x, cradle + .04, restAt.z);

    // pickable proxy for dragging the arm
    const grab = new THREE.Mesh(new THREE.BoxGeometry(ARM_L + 2, 3, 3), new THREE.MeshBasicMaterial({ visible: false }));
    grab.position.set(ARM_L / 2, 0, 0); grab.userData.act = 'arm'; grab.userData.live = true;
    pitch.add(grab);
  }

  // printed label lying on a surface; colour comes from the material so it can follow the finish
  decal(text, w, h, opts, parent, pos, silk) {
    const mat = new THREE.MeshStandardMaterial({ alphaMap: textTexture(text, opts), transparent: true, roughness: .55, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2 });
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat);
    m.rotation.x = -Math.PI / 2; m.position.set(...pos); m.renderOrder = 2;
    parent.add(m);
    (silk ? this.silkMats : this.engraveMats).push(mat);
    return m;
  }

  ledDome(x, z, y = TOP, parent = this.deck) {
    const bezel = new THREE.Mesh(new THREE.CylinderGeometry(.27, .3, .08, 32), this.darkSatin);
    bezel.position.set(x, y + .04, z); bezel.receiveShadow = true; parent.add(bezel);
    const mat = new THREE.MeshPhysicalMaterial({ color: '#2a140c', roughness: .12, clearcoat: 1, clearcoatRoughness: .05, emissive: '#000000', emissiveMap: this.domeTex ||= domeGlow() });
    const dome = new THREE.Mesh(new THREE.SphereGeometry(.2, 32, 16, 0, Math.PI * 2, 0, Math.PI / 2), mat);
    dome.scale.y = .6; dome.position.set(x, y + .08, z); parent.add(dome);
    // what it spills on the panel around it
    const glow = new THREE.MeshBasicMaterial({ map: this.glowTex ||= glowTexture(), color: '#000000', transparent: true, depthWrite: false, ...ADD_LIGHT });
    const halo = new THREE.Mesh(new THREE.PlaneGeometry(1.9, 1.9).rotateX(-Math.PI / 2), glow);
    halo.position.set(x, y + .1, z); halo.renderOrder = 3; halo.visible = false; parent.add(halo);
    this.halos.push(halo);
    return { mat, halo };
  }

  buildControls(add, darkSatin) {
    this.darkSatin = darkSatin;
    this.buildLampOptics();
    this.setLayout('classic');
  }

  // Swaps the control hardware for another layout. The platter, arm and lamp optics stay; the
  // buttons, knobs, fader and lamp post are rebuilt where the layout puts them.
  setLayout(id) {
    const key = LAYOUTS[id] ? id : 'classic';
    if (this.layoutId === key) return;
    this.layoutId = key;
    if (this.controls) {
      const own = this.ctlMats;
      this.deck.remove(this.controls);
      this.controls.traverse((o) => o.geometry?.dispose());
      for (const m of own) { if (m.alphaMap !== this.WHITE) m.alphaMap?.dispose(); m.dispose(); }
      this.silkMats = this.silkMats.filter((m) => !own.has(m));
      this.engraveMats = this.engraveMats.filter((m) => !own.has(m));
    }
    this.buildLayout(LAYOUTS[key]);
    this.controls.userData.live = true;
    for (const part of [this.knob, this.selector, this.lampHead, this.controls]) if (part) fuse(part);
    this.findPickables();
    if (this.plinth) this.drawOrder();
    if (this.look) this.tintHardware(this.look);
    if (this.tier) this.applyTierMaterials();
    if (this.probes) for (const m of this.metalMats) if (!m.envMap) m.envMap = this.probes[1].texture;
    this.fresh = true;
    this.touch();
  }

  buildLayout(L) {
    const G = this.controls = new THREE.Group();
    this.deck.add(G);
    const own = this.ctlMats = new Set();
    const add = (mesh, parent = G) => { mesh.castShadow = true; mesh.receiveShadow = true; parent.add(mesh); return mesh; };
    const darkSatin = this.darkSatin, brushed = this.brushedMat;
    const decal = (text, w, h, opts, parent, pos, silk) => { const m = this.decal(text, w, h, opts, parent, pos, silk); own.add(m.material); return m; };
    const silk = (text, w, x, z) => decal(text, w, w / 4, { px: 66, weight: 700, spacing: .26 }, G, [x, TOP + .005, z], true);
    const led = (x, z) => { const l = this.ledDome(x, z, TOP, G); own.add(l.mat); own.add(l.halo.material); return l; };
    this.halos = [];
    // printed marks on the body share one ink
    const ink = new THREE.MeshStandardMaterial({ alphaMap: this.WHITE, color: '#ffffff', roughness: .6, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2 });
    own.add(ink); this.silkMats.push(ink);
    const mark = (w, h, x, z, rot = 0) => {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), ink);
      m.rotation.set(-Math.PI / 2, 0, rot); m.position.set(x, TOP + .006, z); G.add(m);
    };
    this.leds = {};
    this.startBtn = this.speed33 = this.speed45 = this.speed78 = this.fader = this.selector = null;

    // a press button: the cap is what moves, its rest height kept for the spring-back
    const press = (g, cap, act, meshes) => {
      cap.userData.rest = cap.position.y; cap.userData.live = true;
      for (const m of meshes) m.userData.act = act;
      g.userData.cap = cap;
      return g;
    };
    const button = (w, d, x, z, act, label) => {
      const g = new THREE.Group();
      g.position.set(x, TOP, z); G.add(g);
      add(new THREE.Mesh(boxUV(new RoundedBoxGeometry(w + .45, .24, d + .45, 4, .1), w + .45, .24, d + .45), this.powderMat), g).position.y = .05;
      const cap = add(new THREE.Mesh(crown(boxUV(new RoundedBoxGeometry(w, .5, d, 5, .15), w, .5, d), 'y', { x: .1, z: .13 }), brushed), g);
      cap.position.y = .4;
      const long = label.length > 3, lw = long ? w * .9 : w * .78;
      decal(label, lw, long ? lw / 4 : lw / 2, { px: long ? 54 : 132, weight: 700, spacing: long ? .2 : .06, h: long ? 128 : 256 }, cap, [0, .252, 0], false);
      return press(g, cap, act, [cap]);
    };
    // round push button: polished skirt, circular-brushed face, engraved word
    const roundButton = (r, x, z, act, label) => {
      const g = new THREE.Group();
      g.position.set(x, TOP, z); G.add(g);
      add(new THREE.Mesh(turned([[r + .36, 0], [r + .36, .1, .05], [r + .1, .16, .04], [r - .2, .16]]), this.powderMat), g);
      const cap = new THREE.Group(); g.add(cap);
      const face = add(new THREE.Mesh(turned([[r, .1], [r, .62, .06], [r - .1, .67, .04], [0, .68]]), brushed), cap);
      decal(label, r * 1.7, r * .425, { px: 64, weight: 700, spacing: .2 }, cap, [0, .69, 0], false);
      return press(g, cap, act, [face]);
    };
    // knurled dial with a brushed top and a white index line
    const dial = (x, z, r, h, act, scale = 1) => {
      const g = new THREE.Group();
      g.position.set(x, TOP, z); g.scale.setScalar(scale); G.add(g);
      const H = h + .1;
      add(new THREE.Mesh(turned([[r + .27, 0], [r + .27, .09, .04], [r + .1, .15, .04], [r - .2, .15]]), this.powderMat), g);
      const side = add(new THREE.Mesh(turned([[r, .15], [r, H - .16]]), this.knurledMat), g);
      const top = add(new THREE.Mesh(turned([[r - .06, H - .17], [r + .02, H - .15, .02], [r + .02, H - .05, .06], [r - .12, H + .03, .03], [r - .17, H - .015, .02], [0, H + .01]]), brushed), g);
      const index = add(new THREE.Mesh(new THREE.BoxGeometry(.09, .02, r * .46), this.indexMat), g);
      index.position.set(0, H + .004, -r * .55);
      for (const m of [side, top]) m.userData.act = act;
      g.userData.live = true;
      return g;
    };

    // start / stop
    if (L.start) this.startBtn = button(5.2, 2.6, L.start.x, L.start.z, 'start', 'START · STOP');
    if (L.round) {
      this.startBtn = roundButton(1.25, L.round.x, L.round.z, 'start', 'START');
      this.leds.power = led(...L.round.led);
    }

    // speed: three buttons with a lamp each, or one rotary selector with printed detents
    if (L.speeds) {
      const S = L.speeds;
      [this.speed33, this.speed45, this.speed78] = ['33', '45', '78'].map((k, i) => button(2.3, 1.3, S.at[i][0], S.at[i][1], k, k));
      for (const [k, g] of [['33', this.speed33], ['45', this.speed45], ['78', this.speed78]]) this.leds[k] = led(g.position.x + S.led[0], g.position.z + S.led[1]);
      silk('SPEED', 3.2, ...S.label);
    }
    if (L.selector) {
      const s = L.selector;
      this.selector = dial(s.x, s.z, 1.05, .8, 'speed');
      for (const [k, th] of Object.entries(SELECTOR)) {
        mark(.07, .3, s.x - 1.5 * Math.sin(th), s.z - 1.5 * Math.cos(th), th);
        decal(k, .82, .41, { px: 120, weight: 600, spacing: .08, h: 256 }, G, [s.x - 2.05 * Math.sin(th), TOP + .005, s.z - 2.05 * Math.cos(th)], true);
      }
    }

    // volume: its sweep runs from 7 to 5 o'clock, the printed scale ends in a longer tick
    const k = L.knob;
    this.knob = dial(k.x, k.z, 1.35, 1.1, 'volume', k.s);
    if (k.label) {
      const r = 1.88 * k.s;
      for (let i = 0; i <= 10; i++) {
        const th = KNOB_MIN - i / 10 * (KNOB_MIN - KNOB_MAX);
        mark(.07, i === 10 ? .42 : .26, k.x - r * Math.sin(th), k.z - r * Math.cos(th), th);
      }
      silk('VOLUME', 2.8, ...k.label);
    }
    if (k.led) this.leds.power = led(...k.led);

    // pitch fader: slot, printed scale, brushed cap with a centre line, zero lamp
    if (L.fader) {
      const f = L.fader;
      this.faderZ = f.z;
      add(new THREE.Mesh(boxUV(new RoundedBoxGeometry(.78, .24, 10.1, 4, .1), .78, .24, 10.1), this.powderMat)).position.set(f.x, TOP + .02, f.z);
      add(new THREE.Mesh(new THREE.BoxGeometry(.2, .01, 9.4), this.holeMat)).position.set(f.x, TOP + .142, f.z);
      for (let i = -4; i <= 4; i++) mark(i === 0 ? .9 : .5, .07, f.x - 1.15 - (i === 0 ? .2 : 0), f.z + i * 1.1);
      silk('PITCH', 2.6, ...f.label);
      const fader = add(new THREE.Mesh(crown(boxUV(new RoundedBoxGeometry(1.9, .9, 1.25, 4, .2), 1.9, .9, 1.25), 'y', { x: .1, z: .2 }), brushed));
      fader.position.set(f.x, TOP + .55, f.z);
      const groove = new THREE.Mesh(new THREE.BoxGeometry(1.7, .02, .07), darkSatin);
      groove.position.y = .455; fader.add(groove);
      fader.userData.act = 'pitch'; fader.userData.live = true;
      this.fader = fader;
      this.leds.zero = led(f.x + 1.35, f.z);
    } else this.pitch = 0;

    // stylus lamp: a pop-up post with a small hooded head
    const LAMP = L.lamp;
    const collar = add(new THREE.Mesh(turned([[.64, .1], [.64, .42]]), this.knurledMat));
    collar.position.set(LAMP.x, TOP, LAMP.z);
    const lips = add(new THREE.Mesh(turned([[.78, 0], [.78, .08, .03], [.62, .12, .03], [.62, .41], [.67, .43, .02], [.67, .5, .03], [.42, .53, .03], [.37, .46]]), this.metalMat));
    lips.position.copy(collar.position);
    const post = new THREE.Group();
    post.position.set(LAMP.x, TOP, LAMP.z);
    post.userData.live = true;
    G.add(post);
    this.lampPost = post;
    add(new THREE.Mesh(turned([[.33, 0], [.33, .7, .03], [.28, .76, .03], [.28, 6]]), this.metalMat), post);
    add(new THREE.Mesh(turned([[.28, 5.7], [.36, 5.74, .03], [.36, 6.02, .03], [.24, 6.12, .04], [.24, 6.3]]), this.metalMat), post);
    const head = new THREE.Group();
    head.position.y = 6.5;
    post.add(head);
    this.lampHead = head;
    add(new THREE.Mesh(new THREE.SphereGeometry(.36, 40, 24), this.metalMat), head);            // the ball it turns on
    // the hood in one piece, with cooling grooves round its back and a lip round the lens
    const shell = add(new THREE.Mesh(turned([[0, -1.14], [.38, -1.08, .16], [.5, -.8, .1], [.5, -.62], [.45, -.6], [.45, -.52], [.5, -.5], [.5, -.42], [.45, -.4], [.45, -.32], [.5, -.3],
      [.5, .1, .1], [.58, .5, .12], [.6, 1.14, .02], [.65, 1.17, .02], [.65, 1.33, .04], [.57, 1.35, .02], [.545, 1.27]]).rotateX(Math.PI / 2), this.metalMat), head);
    const bulbMat = new THREE.MeshPhysicalMaterial({ color: '#2a2420', roughness: .08, clearcoat: 1, emissive: '#ffd2a1', emissiveIntensity: 0 });
    own.add(bulbMat);
    const lens = new THREE.Mesh(new THREE.CircleGeometry(.54, 48), bulbMat);
    lens.position.z = 1.28;
    head.add(lens);
    this.bulbMat = bulbMat;
    this.lampLens = lens;
    for (const m of [collar, shell, lens]) m.userData.act = 'lamp';
    lens.userData.live = true;                       // its place is read every frame
    // the lamp sits at the light's origin: its own parts must not shadow the beam
    post.traverse((o) => { o.castShadow = false; });
  }

  // the lamp's light, its visible beam and the dust in it; built once, they follow the lamp head
  buildLampOptics() {
    this.lampLight.castShadow = true;
    this.lampLight.shadow.mapSize.set(1024, 1024);
    Object.assign(this.lampLight.shadow.camera, { near: .5, far: 70 });
    // the lamp grazes the record, whose warp takes the angle lower still at some point of every turn: with less than
    // a millimetre of allowance the vinyl shades itself there, in stripes
    this.lampLight.shadow.normalBias = .12;

    // the beam itself, faintly visible in the air: an open cone with view-dependent density
    const coneGeo = new THREE.ConeGeometry(1, 1, 64, 1, true).translate(0, -.5, 0).rotateX(-Math.PI / 2);
    this.beamMat = new THREE.ShaderMaterial({
      uniforms: { uColor: { value: new THREE.Color('#ffcf98') }, uStrength: { value: 0 } },
      vertexShader: `varying float vT; varying vec3 vN; varying vec3 vV;
        void main() { vT = position.z; vec4 mv = modelViewMatrix * vec4(position, 1.); vN = normalize(normalMatrix * normal); vV = normalize(-mv.xyz); gl_Position = projectionMatrix * mv; }`,
      fragmentShader: `uniform vec3 uColor; uniform float uStrength; varying float vT; varying vec3 vN; varying vec3 vV;
        void main() {
          float facing = abs(dot(normalize(vN), normalize(vV)));
          float a = uStrength * facing * facing * facing * facing *      // thins out toward its edge with no line there
            smoothstep(0., .18, vT) * (1. - smoothstep(.62, 1., vT)) * (1.15 - .6 * vT);
          // drawn after tone mapping, into the sRGB frame: the light is encoded the way the frame is
          gl_FragColor = vec4(pow(uColor * a * a, vec3(1. / 2.2)), 1.);
        }`,
      transparent: true, depthTest: false, depthWrite: false, side: THREE.DoubleSide, ...ADD_LIGHT,
    });
    this.beam = new THREE.Mesh(coneGeo, this.beamMat);
    this.beam.renderOrder = 5;
    this.beam.visible = false;
    this.fxScene.add(this.beam);
    // dust drifting through the light: only drawn inside the cone, so it costs nothing elsewhere
    const N = 70, pos = new Float32Array(N * 3), seed = new Float32Array(N * 4);
    for (let k = 0; k < N; k++) seed.set([Math.random() * Math.PI * 2, Math.sqrt(Math.random()) * .85, .15 + Math.random() * .8, Math.random()], k * 4);
    const dustGeo = new THREE.BufferGeometry();
    dustGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    dustGeo.setAttribute('seed', new THREE.BufferAttribute(seed, 4));
    this.dustMat = new THREE.ShaderMaterial({
      uniforms: { uStrength: { value: 0 }, uPx: { value: 1 }, uTime: { value: 0 } },
      vertexShader: `attribute vec4 seed; uniform float uPx; uniform float uTime; varying float vA;
        void main() {
          vec4 mv = modelViewMatrix * vec4(position, 1.);
          float edge = 1. - seed.y / .85;
          vA = (.35 + .65 * edge) * smoothstep(.12, .3, position.z) * (1. - smoothstep(.75, .98, position.z)) * (.6 + .4 * sin(uTime * (.6 + seed.w) + seed.w * 40.));
          gl_PointSize = uPx * (1.4 + seed.w * 1.6);
          gl_Position = projectionMatrix * mv;
        }`,
      fragmentShader: `uniform float uStrength; varying float vA;
        void main() { float d = length(gl_PointCoord - .5); float a = uStrength * vA * smoothstep(.5, .1, d); gl_FragColor = vec4(pow(vec3(1., .86, .68) * a * a, vec3(1. / 2.2)), 1.); }`,
      transparent: true, depthTest: false, depthWrite: false, ...ADD_LIGHT,
    });
    this.dust = new THREE.Points(dustGeo, this.dustMat);
    this.dust.frustumCulled = false;
    this.beam.add(this.dust);
    // Strobe lamp: an orange light by the front left that flashes 180 times a turn at the exact speed, so in
    // it the lower row of dots stands still, and creeps one way or the other as the pitch leaves zero. That is what the dots are
    // for. Everywhere else they run past too fast to see and blur into the rim. It is drawn in the rim's own shader, anchored
    // in the world, instead of a point light that every pixel of the deck would have to evaluate.
    this.strobeU = { uStrobe: { value: 0 }, uTurn: { value: 0 }, uSmear: { value: 0 }, uDrift: { value: new THREE.Vector2() }, uSharp: { value: new THREE.Vector2() } };
    const at = new THREE.Vector3(C.x - 9.6, PLATTER.y + .9, C.z + 12.6);
    this.rimMat.onBeforeCompile = (sh) => {
      Object.assign(sh.uniforms, SKY, SOFT, this.strobeU, { uStrobeAt: { value: at } });
      sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vStrobeW;')
        .replace('#include <begin_vertex>', '#include <begin_vertex>\nvStrobeW = (modelMatrix * vec4(transformed, 1.)).xyz;');
      sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>
          uniform float uStrobe, uTurn, uSmear; uniform vec2 uDrift, uSharp; uniform vec3 uStrobeAt; varying vec3 vStrobeW;
          // a row of dots seen in a blur: a darker band, as dark at each height as the dots are wide there
          vec3 blurred(float v) {
            float y = v * 64., d = min(abs(y - 18.), abs(y - 48.));
            return vec3(1. - .8 * 2. * sqrt(max(0., 38. - d * d)) / 22.5);
          }`)
        .replace('#include <map_fragment>', `
          vec4 dots = texture2D(map, vMapUv);
          diffuseColor.rgb *= mix(dots.rgb, blurred(vMapUv.y), uSmear);
          // the marks of the lathe: fine rings, each a little brighter or duller than the next
          float ring = vMapUv.y * 58., near = 1. - smoothstep(.3, .8, fwidth(ring)), a = fract(sin(floor(ring) * 78.233) * 43758.547), b = fract(sin((floor(ring) + 1.) * 78.233) * 43758.547);
          diffuseColor.rgb *= 1. + (mix(a, b, smoothstep(.2, .8, fract(ring))) - .5) * .16 * near;`)
        // and they draw every reflection out upward and downward: the rim shows the light and dark of the room along its round, not a clear image
        .replace('#include <lights_fragment_maps>', `#include <lights_fragment_maps>
          vec3 tall = vec3(0.), upward = (viewMatrix * vec4(0., 1., 0., 0.)).xyz;
          for (int i = 0; i < 3; i++) tall += getIBLRadiance(geometryViewDir, normalize(geometryNormal + upward * (.14 + .17 * float(i))), .34);
          radiance = mix(radiance, tall / 3., .46);`)
        .replace('#include <emissivemap_fragment>', `
          float strobeD = max(0., 1. - distance(vStrobeW, uStrobeAt) / 5.);
          float upper = step(.5, vMapUv.y);
          vec2 held = vec2(vMapUv.x + uTurn + mix(uDrift.x, uDrift.y, upper), vMapUv.y);
          vec3 seen = mix(blurred(vMapUv.y), textureGrad(map, held, dFdx(vMapUv), dFdy(vMapUv)).rgb, mix(uSharp.x, uSharp.y, upper));
          totalEmissiveRadiance += vec3(1., .42, .16) * uStrobe * diffuse * seen * seen * seen * strobeD * strobeD;`);
    };
  }

  // Dust cover: one rounded acrylic hood (5 mm wall), hinged at the back. Smoked acrylic reflects
  // the studio and gets denser toward grazing angles, so its edges and corners catch the light.
  buildLid() {
    const W = PL.w + .6, D = PL.d + .5, H = 9.5, t = .5;
    const open = (geo) => {               // drop the bottom faces: an open hood, not a closed box
      const pos = geo.attributes.position, nrm = geo.attributes.normal, idx = [];
      for (let i = 0; i < pos.count; i += 3) {
        if (nrm.getY(i) < -.95 && nrm.getY(i + 1) < -.95 && nrm.getY(i + 2) < -.95) continue;
        idx.push(i, i + 1, i + 2);
      }
      geo.setIndex(idx);
      return geo;
    };
    const acrylic = (side, opacity) => new THREE.MeshPhysicalMaterial({
      color: '#1d1c1b', roughness: .02, metalness: 0, transparent: true, opacity, side, depthWrite: false,
      clearcoat: 1, clearcoatRoughness: .01, specularIntensity: 1, ior: 1.49, envMapIntensity: 1.3,
    });
    const outerMat = acrylic(THREE.FrontSide, .2), innerMat = acrylic(THREE.BackSide, .14);
    // In a live room the hood is drawn by itself (see clear()), and has to know what stands before it
    this.behind = { tBehind: { value: null }, uBehind: { value: new THREE.Vector3() }, uGlass: { value: 0 } };
    for (const m of [outerMat, innerMat]) m.onBeforeCompile = (sh) => {
      Object.assign(sh.uniforms, SKY, SOFT, this.behind);
      sh.fragmentShader = sh.fragmentShader.replace('void main() {', `uniform sampler2D tBehind; uniform vec3 uBehind; uniform float uGlass;
        float seen() { if (uBehind.z < .5) return 1.; float d = texelFetch(tBehind, ivec2(gl_FragCoord.xy), 0).r; return smoothstep(-.35, -.05, uBehind.x * uBehind.y / (uBehind.y - d * (uBehind.y - uBehind.x)) - 1. / gl_FragCoord.w); }
        void main() {`)
        // In a live room there is a fire and a window to be mirrored, and what a pane mirrors is as bright as it is however clear the pane: it is laid over what lies behind,
        // not thinned out with the smoke in the acrylic. And one looks through more of that smoke the flatter one looks through the wall, which draws its corners
        .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
        if (uGlass > 0.) { float round = min(.4, geometryRoughness * 2.5); material.roughness += round; material.clearcoatRoughness += round; }      // no wider than a pixel, the glint along a corner would break into dots`)
        .replace('#include <opaque_fragment>', `
        if (uGlass > 0.) {
          float smoke = 1. - pow(1. - min(diffuseColor.a, .95), 1. / max(abs(dot(normal, geometryViewDir)), .14));
          vec3 whole = max(outgoingLight - totalDiffuse, 0.) * min(1., diffuseColor.a / uSmoke) + totalDiffuse * smoke;
          float a = clamp(max(smoke, max(whole.r, max(whole.g, whole.b))), .001, 1.);
          outgoingLight = mix(outgoingLight, whole / a, uGlass); diffuseColor.a = mix(diffuseColor.a, a, uGlass);
        }
        #include <opaque_fragment>`)
        .replace('#include <dithering_fragment>', '#include <dithering_fragment>\n gl_FragColor.a *= seen();').replace(/uSmoke/g, m === outerMat ? '.2' : '.14');
    };
    const lid = new THREE.Group();
    lid.position.set(0, TOP + .02, -PL.d / 2 - .15);
    this.deck.add(lid);
    const o = new THREE.Mesh(open(new RoundedBoxGeometry(W, H, D, 6, 1.1)), outerMat);
    o.position.set(0, H / 2, D / 2); o.renderOrder = 6;
    const inner = new THREE.Mesh(open(new RoundedBoxGeometry(W - 2 * t, H - t, D - 2 * t, 6, .7)), innerMat);
    inner.position.set(0, (H - t) / 2, D / 2); inner.renderOrder = 5;
    lid.add(inner, o); for (const m of [inner, o]) m.layers.set(CLEAR);
    // hinges: low brackets on the back edge with a steel pin, and their leaves on the hood's back wall
    for (const x of [-14, 14]) {
      const bracket = new THREE.Mesh(new RoundedBoxGeometry(3, .42, 1.15, 3, .12), this.darkSatin);
      bracket.position.set(x, TOP + .16, -PL.d / 2 + .72); this.deck.add(bracket);
      const pin = new THREE.Mesh(new THREE.CylinderGeometry(.16, .16, 3.3, 24).rotateZ(Math.PI / 2), this.metalMat);
      pin.position.set(x, TOP + .38, -PL.d / 2 + .3); this.deck.add(pin);
      for (const m of [bracket, pin]) { m.castShadow = true; m.receiveShadow = true; }
      const leaf = new THREE.Mesh(new RoundedBoxGeometry(2.4, 1.2, .2, 3, .09), this.darkSatin);
      leaf.position.set(x, .8, .02); lid.add(leaf);
      this.lidLeaves = (this.lidLeaves || []).concat(leaf);
    }
    lid.userData.live = true;
    this.lid = lid;
    this.lidMats = [outerMat, innerMat];
    this.lidVel = 0;
  }

  // What the deck stands on when you step back into the room: a table of our own, or the photo's, on which we lay only what the
  // deck adds to it: its shadows, its image in the polish, and the grain that brings the blurred top into focus around it.
  // Both lie level under the camera, whichever way the deck is turned on them.
  buildTable() {
    const g = this.ground = new THREE.Group(); g.visible = false; this.scene.add(g);
    const mirror = this.tableMirror = new Mirror(0, 3, 3, [[-PL.w / 2, TOP, PL.d / 2], [PL.w / 2, TOP, PL.d / 2], [PL.w / 2, TOP, -PL.d / 2], [C.x - PLATTER.r, REC_TOP, 0]]);
    this.tableU = { uGloss: { value: 0 }, uShown: { value: 0 }, uReach: { value: 0 }, uWash: { value: 0 }, uTint: { value: new THREE.Color('#ffffff') }, uGrain: { value: this.WHITE }, uGrainBy: { value: 0 }, uSunny: { value: 0 }, uKeyLit: { value: new THREE.Color(0) }, uSkyLit: { value: new THREE.Color(1, 1, 1) }, uSheen: { value: .7 }, uBoards: { value: 0 }, uShaded: { value: 1 } };
    const shared = `#include <common>${MIRROR_GLSL}
      uniform sampler2D uGrain; uniform float uGloss, uShown, uReach, uWash, uGrainBy, uSheen, uSunny, uShaded; uniform vec3 uTint, uKeyLit, uSkyLit;
      // on the way into the room the table comes out of the dark under the deck and spreads: a whole one fading in would lie as a
      // see-through plank over the furniture behind it
      float spread(vec2 at) { return 1. - smoothstep(uReach * .3, uReach, length(at)); }
      // the deck's image in the top, more blurred the further it falls from the deck's foot
      vec4 inPolish(vec2 at, float facing) {
        vec2 q = abs(at) - vec2(${PL.w / 2}, ${PL.d / 2}); float s = max(0., max(q.x, q.y));
        float lod = (1. - uGloss) * 4.6 + s * .16 * (1.3 - uGloss);
        return mirrored(mirrorAt(), vec2(0.), lod) * uGloss * (.1 + .9 * pow(1. - facing, 2.6)) * (1. - smoothstep(14., 42., s));
      }`;
    const top = this.tableMat = new THREE.MeshPhysicalMaterial({ map: this.WHITE, normalMap: this.FLAT, normalScale: new THREE.Vector2(.4, .4), roughnessMap: this.WHITE, clearcoat: this.T.full ? .1 : 0, transparent: true });     // coated from the start: one shader for every table
    top.defines.THE_TABLE = '';
    top.onBeforeCompile = (sh) => {
      Object.assign(sh.uniforms, SKY, SOFT, this.tableU, mirror.u);
      sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec2 vCm;').replace('#include <uv_vertex>', '#include <uv_vertex>\nvCm = uv;');
      sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `${shared}\nvarying vec2 vCm; uniform float uBoards;`)
        // a solid top: staves of uneven width glued along their whole length, each cut from another part of the tree and a shade apart. No
        // joint across and no groove between them: those are what turns a table into a floor
        .replace('#include <map_fragment>', `
          vec2 cut = vec2(0.), spot = (uFromView * vec4(-vViewPosition, 1.)).xz; vec3 shade = vec3(1.); float blurred = 1. + .022 * max(0., length(spot) - 34.);          // sharpest round the deck
          vec2 du = dFdx(vMapUv) * blurred, dv = dFdy(vMapUv) * blurred;
          if (uBoards > 0.) {
            float y = vCm.y / uBoards, run = y + .15 * sin(y * 2.3), n = floor(run), px = fwidth(run);
            float h = fract(sin(n * 12.9898) * 43758.547), h2 = fract(h * 57.31), seam = min(fract(run), 1. - fract(run));
            cut = vec2(h * 3.7, h2 * 5.3);
            shade = mix(vec3(1.05, 1.035, 1.01), vec3(.93, .925, .93), h2) * (1. - .22 * (1. - smoothstep(0., max(.012, px), seam)) * min(1., .02 / px));
          }
          vec4 wood = textureGrad(map, vMapUv + cut, du, dv);
          if (uBoards > 0.) {
            // the figure of the tree, broader than the grain: long bands that run with it
            const vec3 w = vec3(.3, .55, .15);
            float mean = dot(textureLod(map, vMapUv, 9.).rgb, w), band = dot(textureGrad(map, (vMapUv + cut) * vec2(.11, .23), du * .2, dv * .2).rgb, w) / mean, grain = dot(wood.rgb, w) / mean;
            wood.rgb *= pow(band, .7) * pow(grain, .35 * (1. - uWash));
          }
          diffuseColor *= wood;
          diffuseColor.rgb = mix(diffuseColor.rgb, dot(diffuseColor.rgb, vec3(.3, .55, .15)) * vec3(1.14, 1.03, .9), uWash) * shade;              // limed: the yellow bleached out, the grain still showing`)
        // seen this flat, a top mirrors the wall behind it more than the lights above that the picture of the room holds
        .replace('#include <aomap_fragment>', `#include <aomap_fragment>
          reflectedLight.indirectSpecular *= uSheen;
          #ifdef USE_CLEARCOAT
            clearcoatSpecularIndirect *= uSheen;
          #endif`)
        .replace('#include <opaque_fragment>', `
          vec2 lies = (uFromView * vec4(-vViewPosition, 1.)).xz;
          vec4 seen = inPolish(lies, max(0., dot(normalize(vViewPosition), normal)));
          outgoingLight = outgoingLight * (1. - seen.a) + seen.rgb;
          float edge = 200. - vCm.y; diffuseColor.a = uShown * spread(lies) * smoothstep(0., fwidth(vCm.y) * 9., edge);          // out of focus, like the wall behind it
          #include <opaque_fragment>`);
    };
    const board = new THREE.Mesh(boxUV(new RoundedBoxGeometry(340, 3.6, 200, 3, .5), 340, 3.6, 200).translate(0, -1.8, 100), top);
    board.receiveShadow = true; board.castShadow = true;
    const lay = this.layMat = new THREE.MeshStandardMaterial({ roughness: 1, transparent: true, depthWrite: false, toneMapped: false,
      blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor });
    lay.onBeforeCompile = (sh) => {
      Object.assign(sh.uniforms, SKY, SOFT, this.tableU, mirror.u);
      sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec2 vCm;').replace('#include <uv_vertex>', '#include <uv_vertex>\nvCm = uv;');
      sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `${shared}\nvarying vec2 vCm;`).replace('#include <opaque_fragment>', `
          vec2 at = (uFromView * vec4(-vViewPosition, 1.)).xz;
          float lit = 1.;
          #if NUM_DIR_LIGHT_SHADOWS > 0
            lit = softShadow(directionalShadowMap[0], vDirectionalShadowCoord[0], uKeySoft, directionalLightShadows[0].shadowIntensity);
          #endif
          float sunlit = 1.;
          #if NUM_SPOT_LIGHT_MAPS > 0
            if (uSunny > 0.) sunlit = 1. - .42 * uSunny * (1. - softShadow(spotShadowMap[0], vSpotLightCoord[0], uSpotSoft[0], 1.));
          #endif
          // what is left of the light the open table gets there, laid over the page's picture, so in its terms. That can only be darkened evenly;
          // the little colour a shadow keeps is laid on in the table's own
          vec4 gets = tableGets(at);
          vec3 left = pow((uSkyLit * gets.rgb + uKeyLit * min(lit, gets.a)) / max(uSkyLit + uKeyLit, vec3(1e-4)) * sunlit * footing(at), vec3(1. / 2.2));
          left = mix(vec3(1.), mix(vec3(dot(left, vec3(.2126, .7152, .0722))), left, .2), uShaded);          // (a room with a light of its own has the deck's shade in it)
          float shut = 1. - min(left.r, min(left.g, left.b));
          // grain against its surroundings, close round the deck: the photo has the broad figure, only what is finer went with the blur
          vec3 w = vec3(.3, .55, .15);
          float g = dot(texture2D(uGrain, vCm / 46.).rgb, w) / max(.02, dot(textureLod(uGrain, vCm / 46., 4.5).rgb, w));
          float by = uGrainBy * (1. - smoothstep(26., 78., length(at - vec2(0., 8.)))) * smoothstep(90., 500., uReach);          // in focus only once the photo is
          float up = clamp((g - 1.) * by, 0., .5), down = clamp((1. - g) * by, 0., .6);
          vec4 c = vec4(uTint * 1.7 * up, up);
          c = vec4(c.rgb * (1. - down), c.a + down - c.a * down);
          c = vec4(c.rgb * (1. - shut) + uTint * (left - 1. + shut), c.a + shut - c.a * shut);
          vec4 seen = inPolish(at, max(0., dot(normalize(vViewPosition), normal)));
          c = vec4(c.rgb * (1. - seen.a) + seen.rgb, c.a + seen.a - c.a * seen.a);
          gl_FragColor = c * uShown * spread(at) * smoothstep(0., 24., min(130. - abs(vCm.x), 75. - abs(vCm.y)));       // no edge where it ends`);
    };
    const film = new THREE.Mesh(boxUV(new THREE.PlaneGeometry(260, 150), 260, 150, 0).rotateX(-Math.PI / 2), lay);
    { const uv = film.geometry.attributes.uv, p = film.geometry.attributes.position; for (let i = 0; i < uv.count; i++) uv.setXY(i, p.getX(i), -p.getZ(i)); }
    film.position.y = .01; film.receiveShadow = true;
    g.add(board, film); this.board = board; this.film = film;
    this.noAO.push(film);
  }

  // Where the deck stands in the room, in pixels of the page: { x, y } the middle of its foot, `width` its width, `horizon` the
  // eye level and `edge` the table's far edge; yaw and the table's kind as in ROOMS. `tint`: the photo's colour there.
  // `photo`: where the photo lies there and `near` where it lies behind the near view, as { x, y, w, h }. glide: from another room's seat,
  // instead of a jump.
  setSeat(seat, glide = false) {
    const had = this.seat && this.seatNow();
    this.seat = seat;
    this.seatAnim = seat && had && glide && this.away > .01 ? { from: had, t: 0 } : null;
    if (!seat) return;
    // another table is not swapped under the deck in plain sight: the old one draws back first, see step()
    if (this.tableKind && this.kindOf(seat) !== this.tableKind && glide && this.away > .15) this.tableNext = seat;
    else { this.tableNext = null; this.dressTable(seat); }
    this.touch();
  }
  kindOf(seat) { return TABLES[seat.table] ? seat.table : `photo:${seat.grain || ''}`; }
  seatNow() {
    const s = this.seat, a = this.seatAnim;
    if (!a) return s;
    const k = easeInOutCubic(Math.min(1, a.t / 1.1)), now = { ...s };
    for (const n of ['x', 'y', 'horizon', 'width', 'yaw', 'edge']) if (s[n] != null && a.from[n] != null) now[n] = a.from[n] + (s[n] - a.from[n]) * k;
    return now;
  }

  dressTable(seat) {
    this.prime = true;
    const U = this.tableU, t = TABLES[seat.table];
    U.uShaded.value = seat.shaded ? 0 : 1; U.uGloss.value = seat.gloss || 0; U.uWash.value = t?.wash || 0; U.uBoards.value = t?.boards || 0;
    this.board.visible = !!t; this.film.visible = !t;
    const kind = this.kindOf(seat);
    if (seat.tint) U.uTint.value.setRGB(...seat.tint, THREE.SRGBColorSpace);
    this.tableTone = t ? new THREE.Color(...t.tone) : seat.tint ? U.uTint.value : null;
    if (this.tableKind !== kind) {
      this.tableKind = kind;
      const m = this.tableMat, wrap = THREE.MirroredRepeatWrapping;
      if (t) {
        m.map = t.tex ? this.picture(asset(t.tex), { cm: t.boards ? 62 : 120, wrap }) : this.WHITE; m.normalMap = this.FLAT; m.roughnessMap = this.WHITE;
        m.color.set(t.tint || t.color || '#ffffff'); m.roughness = t.roughness; m.clearcoat = this.T.full ? t.clearcoat : 0; m.clearcoatRoughness = t.clearcoatRoughness;
        U.uSheen.value = t.env ?? .7;
        m.map.loaded?.then((ok) => { if (ok) this.uploads.push(m.map); });
        if (t.pbr) {
          const u = pbrUrls(t.pbr, this.T.pbr), cm = t.cm || 80, set = [this.picture(u.map, { cm }), this.picture(u.normal, { srgb: false, cm }), this.picture(u.rough, { srgb: false, cm })];
          Promise.all(set.map((x) => x.loaded)).then(([ok, n, r]) => {
            if (!ok || this.tableKind !== kind) return;
            this.uploads.push(...set.filter((x) => x.image));
            m.map = set[0]; m.normalMap = n ? set[1] : this.FLAT; m.roughnessMap = r ? set[2] : this.WHITE; m.color.copy(Turntable.tint(new THREE.Color(...t.tone), set[0].image));
            this.touch();
          });
        }
      } else {
        U.uGrainBy.value = 0;
        if (seat.grain) {                                          // (stone is far smoother than its picture)
          const stone = seat.grain === 'stone', tex = stone ? (this.stone ||= stoneGrain()) : this.picture(asset(seat.grain), { wrap });
          (tex.loaded || Promise.resolve(true)).then((ok) => { if (ok && this.tableKind === kind) { this.uploads.push(tex); U.uGrain.value = tex; U.uGrainBy.value = stone ? .14 : .3; this.touch(); } });
        }
      }
    }
    this.touch();
  }

  // Step back from the deck until it stands in its room, or up to it again.
  // One number does it all: `away` runs from 0 to 1 and the camera, the photo, its focus, the table and the light follow it. It runs on
  // a minimum-jerk curve from wherever it is and however fast it moves (see step), so turning round midway is as smooth as the way itself.
  setAway(on, instant = false) {
    if (on === !!this.awayOn && !instant) return;
    this.awayOn = on;
    const to = on ? 1 : 0, p = this.away, T = 1.7 * (.6 + .4 * Math.abs(to - p)), v = this.awayVel * T, a = this.awayAcc * T * T / 2, d = to - p;
    this.awayAnim = instant ? null : { t: 0, T, c: [p, v, a, 10 * d - 6 * v - 3 * a, -15 * d + 8 * v + 3 * a, 6 * d - 3 * v - a] };
    if (instant) { this.away = to; this.awayVel = this.awayAcc = 0; this.view = { k: to, z: 1, x: 0, y: 0 }; this.touch(); }
    this.setRoomZoom(1);
  }

  // ---------- inputs from the app ----------
  setSpeed(rpm) {
    this.rpm = rpm === 45 ? 45 : rpm === 78 ? 78 : 33.333;
    this.speedSetting = rpm === 45 ? '45' : rpm === 78 ? '78' : '33';
  }

  get needleDown() { return this.lift < .06 && this.platterVel > 20 && radiusAt(this.armAngle) < REC.r; }

  setLid(closed) { this.lidClosed = closed; this.touch(); }

  setRegion(rect, instant = false) {
    if (this.region && !this.regionAnim && ['x', 'y', 'w', 'h'].every((k) => Math.abs(this.region[k] - rect[k]) < .5)) return;
    if (!this.region || instant) { this.region = { ...rect }; this.regionAnim = null; return; }
    this.regionAnim = { from: { ...this.region }, to: { ...rect }, t: 0 };
  }

  applyMaterial(m, vinyl) {
    this.materialId = m.id;
    const b = m.body, mat = this.bodyMat;
    delete mat.userData.full; delete this.matMat.userData.full;
    const photo = (name, opts) => this.picture(asset(name), opts), cm = PL.w, wrap = THREE.MirroredRepeatWrapping;
    mat.map = b.tex ? photo(b.tex, { cm, wrap }) : this.WHITE;
    // scans bring their own relief; the photo textures lend theirs from the picture (its own shader)
    const bump = b.bump && !b.pbr;
    mat.bumpMap = bump ? photo(b.tex, { srgb: false, cm, wrap }) : null;
    mat.bumpScale = b.bump || 0;
    mat.normalMap = bump ? null : this.FLAT; mat.roughnessMap = this.WHITE;
    if (b.pbr) this.loadPbr(b, m.id);
    mat.color.set(b.tex ? '#ffffff' : b.color);
    this.woodU.uWood.value = b.tex && !b.brushed && b.tex !== 'marble' ? 1 : 0;
    this.woodU.uTone.value.set(b.tone || '#ffffff'); this.woodU.uHues.value = b.tone ? b.hues ?? .4 : 1;
    mat.roughness = b.roughness ?? .5;
    mat.metalness = b.metalness || 0;
    mat.clearcoat = b.clearcoat || .001;
    mat.clearcoatRoughness = b.clearcoatRoughness ?? .2;
    // Under a coat there is no second mirror: lacquer and what it soaks into bend light alike. three counts both, and the double
    // shine lay over dark wood and black stone like a grey veil.
    mat.specularIntensity = 1 - .8 * (b.clearcoat || 0);
    mat.anisotropy = b.brushed ? .7 : 0;
    // clear-coated bodies carry fine swirl marks, visible only in the highlights
    mat.clearcoatRoughnessMap = this.scratches || (this.scratches = scratchMap());
    mat.needsUpdate = true;
    this.look = m;
    this.tintHardware(m);
    this.matMat.map = m.mat === 'rubber' ? this.WHITE : photo(m.mat);
    this.matMat.color.set(m.mat === 'rubber' ? '#121212' : m.mat === 'cork' ? '#cfc4b4' : '#5a5a5c');
    this.matMat.roughness = m.mat === 'rubber' ? .88 : 1;
    this.matMat.sheen = m.mat === 'felt' ? 1 : .01;
    this.matMat.sheenRoughness = .9; this.matMat.sheenColor.set('#8a8a8a');
    this.matMat.needsUpdate = true;
    this.led = new THREE.Color(m.led);
    this.applyVinyl(vinyl);
    this.applyTierMaterials();
    this.bodyTone = new THREE.Color(b.tone || b.color); this.tableDirty = true;
    for (const t of [mat.map, this.matMat.map]) t.loaded?.then((ok) => { if (ok && t === mat.map) mat.color.copy(Turntable.tint(b.tone, t.image)); this.touch(); this.probeSoon(); });
    this.fresh = true;
  }

  // metal finish of the hardware, and an ink for the engraving and silkscreen that reads on it
  tintHardware(m) {
    const b = m.body;
    const metal = METALS[m.metal] || METALS.silver;
    for (const mm of this.metalMats) {
      mm.color.set(metal.color).multiplyScalar(mm.userData.brushed ? metal.brushed ?? .56 : 1);      // brushing swallows part of the light
      mm.metalness = metal.metalness ?? 1;
      mm.roughness = mm.userData.brushed ? .5 : mm.userData.rough ?? metal.roughness;
    }
    // engraved labels on the hardware and silkscreen on the body pick an ink that reads on them
    const darkMetal = m.metal === 'black' || m.metal === 'gunmetal';
    for (const em of this.engraveMats) { em.color.set(darkMetal ? '#e9e5dd' : '#14110f'); em.opacity = .92; }
    for (const sm of this.silkMats) { sm.color.set(b.light ? '#0c0a09' : '#ece7dd'); sm.opacity = b.light ? 1 : .85; }
    this.cartAccent.color.set(m.metal === 'brass' ? '#d6b06a' : '#c9a45c');
  }

  applyVinyl(v) {
    this.touch();
    this.vinyl = v;
    const m = this.recMat;
    if (m.map !== this.WHITE) m.map.dispose();
    const map = pressingMap(v, this.labelImg, () => this.touch());
    m.map = map || this.WHITE;
    if (v.kind === 'album') m.color.set(this.albumColor || '#8a5a3a');
    else if (v.kind === 'picture') m.color.set(map ? '#ffffff' : '#0b0b0c');
    else if (map) m.color.set('#ffffff');
    else m.color.set(v.color);
    // black vinyl returns little of the stylus lamp, a cream or marbled pressing far more than the eye would like
    this.lampGain = map || v.kind === 'picture' ? .13 : 1.75 / (1 + 22 * (m.color.r * .5 + m.color.g * .9 + m.color.b * .2));
    const translucent = v.kind === 'translucent' || v.kind === 'album';
    m.transparent = translucent;
    this.matMesh.receiveShadow = !translucent;      // lit through the vinyl; its shadow so close below it would only show as grain
    m.opacity = translucent ? v.opacity : 1;
    m.anisotropy = v.kind === 'picture' ? .25 : .9;
    m.clearcoat = v.kind === 'picture' ? .8 : .2;
    m.needsUpdate = true;
    this.recEdgeMat.color.copy(m.color);
    this.recEdgeMat.transparent = translucent; this.recEdgeMat.opacity = m.opacity;
    this.recEdgeMat.needsUpdate = true;
    this.fresh = true;
    this.probeSoon();
  }

  // New album: arm parks, the record lifts off, the new one (label printed with the cover) drops on.
  setRecord({ key = '', title = '', artist = '', art = '', artFallback = '' }) {
    this.touch();
    if (this.recordKey !== undefined && key === this.recordKey) return;
    this.recordKey = key;
    const token = (this.recordToken = (this.recordToken || 0) + 1);
    const first = this.labelSet === undefined;
    this.labelSet = true;
    const rpm = this.speedSetting === '45' ? 45 : this.speedSetting === '78' ? 78 : 33;
    printLabel({ art, artFallback, title, artist, rpm }).then(async (lbl) => {
      if (token !== this.recordToken) return;
      const apply = () => {
        if (this.labelMat.map !== this.WHITE) this.labelMat.map.dispose();
        lbl.texture.anisotropy = this.maxAniso;
        this.labelMat.map = lbl.texture;
        this.labelMat.needsUpdate = true;
        this.labelImg = lbl.img; this.albumColor = lbl.color; this.labelTone = lbl.color ? new THREE.Color(lbl.color) : null;
        if (this.vinyl) this.applyVinyl(this.vinyl);
        this.onLabel?.(lbl.color);
      };
      if (first || reduceMotion.matches) { apply(); return; }
      this.swapping = true;
      await new Promise((res) => { const chk = () => (this.armAngle < REST + 1 && this.lift < .5) ? res() : setTimeout(chk, 60); chk(); });
      if (token !== this.recordToken) return;
      // songs skipped quickly: a record still on its way up takes the newer label, one coming down turns back
      const was = this.recordSwap;
      if (was && !was.applied) was.apply = apply;
      else this.recordSwap = { t: 0, applied: false, apply, from: was ? this.swapHeight : 0 };
    });
  }

  // ---------- pointer: buttons, arm drag, pitch drag, parallax ----------
  bindPointer() {
    const ray = new THREE.Raycaster();
    const ndc = new THREE.Vector2();
    const aim = (e) => {
      const r = this.canvas.getBoundingClientRect();
      ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(ndc, this.camera);
    };
    const pick = (e) => { aim(e); const hit = ray.intersectObjects(this.pickables, false)[0]; return hit ? hit.object : null; };
    const armPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -ARM_Y);
    const armAngleAt = (e) => {
      aim(e);
      const p = new THREE.Vector3();
      if (!ray.ray.intersectPlane(armPlane, p)) return null;
      const ang = Math.atan2(-(p.x - PIV.x), p.z - PIV.z) * 180 / Math.PI;   // same convention as stylusAt
      return Math.max(REST, Math.min(A_RUNOUT + 3, ang));
    };
    this.canvas.addEventListener('pointermove', (e) => {
      const r = this.canvas.getBoundingClientRect();
      if (e.pointerType === 'mouse') { this.pointer.tx = (e.clientX - r.left) / r.width - .5; this.pointer.ty = (e.clientY - r.top) / r.height - .5; }
      if (this.dragArm) { const a = armAngleAt(e); if (a != null) this.dragArm.angle = a; return; }
      if (this.dragVol) {
        const d = this.dragVol, v = Math.max(0, Math.min(1, d.start + ((d.y - e.clientY) + (e.clientX - d.x)) / 170));
        if (v !== this.volume) { this.volume = v; this.onVolume?.(v); }
        return;
      }
      if (this.dragPitch) {
        const v = this.dragPitch.start + (e.clientY - this.dragPitch.y) / 14;
        this.pitch = Math.abs(v) < .4 ? 0 : Math.max(-8, Math.min(8, v));
        return;
      }
      if (this.dragLook) {
        const d = this.dragLook, f = this.camera.fov * Math.PI / 180 / (this.size?.h || 900);
        d.far += Math.hypot(e.clientX - d.x, e.clientY - d.y); if (d.far > 5) this.tapAt = null; this.gaze.y1 += (e.clientX - d.x) * f; this.gaze.p1 = Math.max(-1.1, Math.min(.95, this.gaze.p1 + (e.clientY - d.y) * f)); d.x = e.clientX; d.y = e.clientY;
        return;
      }
      this.canvas.style.cursor = pick(e) ? 'pointer' : this.roams() ? 'grab' : '';
    });
    this.canvas.addEventListener('pointerdown', (e) => {
      const obj = pick(e);
      if (!obj && this.roams() && e.isPrimary !== false) { this.canvas.setPointerCapture(e.pointerId); this.dragLook = { x: e.clientX, y: e.clientY, far: 0 }; this.canvas.style.cursor = 'grabbing'; }
      if (!obj) return;
      const act = obj.userData.act;
      if (act === 'arm') {
        this.canvas.setPointerCapture(e.pointerId);
        this.dragArm = { angle: this.armAngle };
        this.canvas.style.cursor = 'grabbing';
      } else if (act === 'pitch') {
        this.canvas.setPointerCapture(e.pointerId);
        this.dragPitch = { y: e.clientY, start: this.pitch };
      } else if (act === 'volume') {
        this.canvas.setPointerCapture(e.pointerId);
        this.dragVol = { x: e.clientX, y: e.clientY, start: this.volume };
      } else {
        this.pressAnim(act);
        if (act === 'start') this.onStartStop?.();
        else if (act === 'lamp') this.lamp = !this.lamp;
        else {
          // the rotary selector steps to the next detent; a speed button names its own
          const rpm = act === 'speed' ? { 33: 45, 45: 78, 78: 33 }[this.speedSetting] : +act;
          this.setSpeed(rpm); this.onSpeed?.(rpm);
        }
      }
    });
    // the wheel over the knob turns it (and does not reach the focus-mode zoom)
    this.canvas.addEventListener('wheel', (e) => {
      if (pick(e)?.userData.act !== 'volume') return;
      e.preventDefault(); e.stopImmediatePropagation();
      const v = Math.max(0, Math.min(1, this.volume - Math.sign(e.deltaY) * .04));
      if (v !== this.volume) { this.volume = v; this.onVolume?.(v); }
    }, { passive: false });
    const end = () => {
      this.dragPitch = null;
      this.dragVol = null;
      // a tap that was no drag: have that in focus
      if (this.dragLook) { const d = this.dragLook, b = this.canvas.getBoundingClientRect(); if (d.far <= 5) this.tapAt = { x: (d.x - b.left) / b.width, y: 1 - (d.y - b.top) / b.height }; this.dragLook = null; this.canvas.style.cursor = ''; }
      if (!this.dragArm) return;
      const a = this.dragArm.angle;
      this.dragArm = null;
      this.canvas.style.cursor = '';
      if (a > A_LEADIN - 1.5 && this.loaded) {
        const r = radiusAt(Math.min(a, A_RUNOUT));
        const p = Math.max(0, Math.min(1, (R_LEADIN - r) / (R_LEADIN - R_RUNOUT)));
        this.progress = p;
        this.onSeek?.(p);
      }
    };
    this.canvas.addEventListener('pointerup', end);
    this.canvas.addEventListener('pointercancel', end);
    this.canvas.addEventListener('pointerleave', () => { this.pointer.tx = 0; this.pointer.ty = 0; });
  }

  // stepped back into a room that is there: a drag looks round
  roams() { return !!(this.live && this.liveIn > .5 && this.awayOn); }
  looking() { return Math.hypot(this.gaze.y1, this.gaze.p1) > .02; }
  lookAhead() { this.tapAt = null; this.gaze.y1 = this.gaze.p1 = 0; const o = this.gaze; if (Math.abs(o.yaw) > Math.PI) o.yaw %= 2 * Math.PI; }

  pressAnim(act) {
    const g = { start: this.startBtn, 33: this.speed33, 45: this.speed45, 78: this.speed78 }[act];
    if (g) this.pressing = { cap: g.userData.cap, t: 0 };
  }

  // ---------- layout and camera ----------
  resize() {
    const w = this.canvas.clientWidth, h = this.canvas.clientHeight;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    const pr = this.renderer.getPixelRatio();
    this.size = { w, h };
    const pw = Math.round(w * pr), ph = Math.round(h * pr);
    for (const t of [this.sceneRT, this.clearRT, this.postRT, this.accum, this.ao]) t.setSize(pw, ph);
    for (const q of [this.sharpen, this.output]) q.material.uniforms.texel.value.set(1 / pw, 1 / ph);
    for (const m of [...this.mirrors, this.tableMirror]) m.setSize(pw, ph);
  }

  setRoomZoom(z) { this.tapAt = null; this.roomZoomTarget = Math.max(this.live && this.liveIn ? BACK : 1, Math.min(ROOM_ZOOM, z)); }
  setZoom(z) { this.zoomTarget = Math.max(.85, Math.min(3.2, z)); }
  setShowcase(on) { this.showcaseTarget = on ? 1 : 0; }

  placeCamera() {
    const { w: W, h: H } = this.size || { w: 1, h: 1 };
    const reg = this.region || { x: 0, y: 0, w: W, h: H };
    const fov = this.camera.fov * Math.PI / 180;
    // framing radius of the deck in cm; narrow or portrait regions need room for the deck's width
    const R = 22.5 * Math.max(1, Math.min(1.55, 1.35 / Math.max(.1, reg.w / reg.h)));
    const dist = R * H / (Math.max(1, Math.min(reg.w, reg.h)) * Math.tan(fov / 2)) * (1 + .16 * (1 - easeOutCubic(this.intro ?? 1))) / this.zoom;
    // the camera sits slightly right of the deck, so the deck turns toward the panel on the left
    // opening shot: a slow dolly in from a little higher and wider
    const e = easeOutCubic(this.intro ?? 1), introK = 1 - e;
    // zooming in drifts the aim from the deck's centre to the record and needle, and lowers the eye
    const zk = smooth(Math.max(0, Math.min(1, (this.zoom - 1) / 1.6))), sc = this.showcase;
    const el = (52 + introK * 7 + this.pointer.y * -3 + this.drift.y - zk * 9 - sc * 5) * Math.PI / 180;
    const az = (this.side * (11 + introK * 7 + sc * 13) + this.pointer.x * 5 + this.drift.x) * Math.PI / 180;
    const st = stylusAt(this.armAngle);
    const target = (this.camTarget || (this.camTarget = new THREE.Vector3())).set(
      zk * ((C.x + st.x) / 2), 6 + zk * (REC_TOP - 6), 1.5 + zk * ((C.z + st.z) / 2 - 1.5));
    this.camera.position.set(
      target.x + dist * Math.sin(az) * Math.cos(el),
      target.y + dist * Math.sin(el),
      target.z + dist * Math.cos(az) * Math.cos(el),
    );
    // where the deck sits on the page, by the point the camera looks at
    let cx = reg.x + reg.w / 2, cy = reg.y + reg.h / 2, near = Math.max(6, dist * .3);   // tight near plane keeps the label free of z-fighting
    this.camera.fov = 24;
    const k = this.away || 0, seat = this.seat && this.seatNow(), view = this.view = { k, z: 1, x: 0, y: 0 };
    if (k > 0 && seat) {
      // The room's own camera: level, as an interior is photographed, at the height and distance that put the deck's foot, its width and the
      // horizon where the photo has them. On the way there everything moves at once, the deck's size evenly by eye.
      const mix = (a, b) => a + (b - a) * k, lens = (deg) => H / 2 / Math.tan(deg * Math.PI / 360), fov1 = seat.fov || AWAY_FOV, f1 = lens(fov1);
      const d1 = PL.w * f1 / seat.width, h1 = (seat.y - seat.horizon) * d1 / f1, p = this.camera.position, r0 = p.length();
      this.camera.fov = mix(24, fov1);
      const f = lens(this.camera.fov), r = f * Math.exp(mix(Math.log(r0 / lens(24)), Math.log(Math.hypot(d1, h1) / f1)));
      const up = mix(Math.asin(p.y / r0), Math.atan2(h1, d1)), round = mix(Math.atan2(p.x, p.z), seat.yaw * Math.PI / 180);
      p.set(r * Math.sin(round) * Math.cos(up), r * Math.sin(up), r * Math.cos(round) * Math.cos(up));
      target.multiplyScalar(1 - k); target.y += h1 * k;
      cx = mix(cx, seat.x); cy = mix(cy, seat.horizon);
      // Zooming in is the lens alone, from where the camera stands: photo and deck then grow about one point of the page and agree at every
      // step. That point is the record by the needle; it moves to the middle of the free space as it grows, as far as the photo still fills the window.
      const z = view.z = Math.pow(Math.max(1, this.roomZoom), k), ahead = new THREE.Vector3().subVectors(target, p).normalize(), right = new THREE.Vector3().crossVectors(ahead, this.camera.up).normalize();
      const eye = new THREE.Vector3((C.x + st.x) / 2, REC_TOP, (C.z + st.z) / 2).sub(p), deep = eye.dot(ahead), aim = smooth(Math.min(1, (z - 1) / (ROOM_ZOOM - 1)));
      const place = (n, at, middle, size, room) => {
        const { near: a, photo: b } = seat, from = b ? mix(a[n], b[n]) : 0, long = b ? mix(a[size], b[size]) : room;
        return Math.max(room - (from + long - at) * z, Math.min((at - from) * z, at + (middle - at) * aim)) - at * z + this.sway[n] * k;
      };
      view.x = place('x', cx + f * eye.dot(right) / deep, reg.x + reg.w / 2, 'w', W);
      view.y = place('y', cy - f * eye.dot(right.cross(ahead)) / deep, H * .56, 'h', H);
      cx = view.x + cx * z; cy = view.y + cy * z;
      this.camera.fov = Math.atan(Math.tan(this.camera.fov * Math.PI / 360) / z) * 360 / Math.PI;
      near = Math.min(near, r * .2);
      this.ground.rotation.y = round;
      // the far edge of our own table
      if (seat.edge) this.board.position.z = -Math.max(24, h1 * f1 / Math.max(4, seat.edge - seat.horizon) - d1);
      if (this.live && this.liveIn) {
        // In a room that is there one can turn round, and step back to see all of it. Both start from the picture above
        const o = this.gaze, back = smooth(Math.max(0, Math.min(1, (1 - this.roomZoom) / (1 - BACK)))) * k, S = this.live.overview, to = new THREE.Vector3().subVectors(target, p), far = to.length();
        to.normalize();
        const lean = this.followPointer === false || reduceMotion.matches ? 0 : k; p.addScaledVector(right, (this.pointer.x * 7 + this.sway.x * .25) * lean); p.y += (-this.pointer.y * 3 + this.sway.y * .2) * lean;
        // a tall screen would show the deck and no fire: wide enough for both, from the deck's far edge to the hearth
        const tall = smooth(Math.max(0, Math.min(1, (1 - W / H) / .4))) * k, F = this.live.hearth;
        if (tall) {
          const from = Math.atan2(F[0] * this.side - p.x, F[2] - p.z), a = from - Math.sign(F[0] * this.side) * .13, b = Math.atan2(27 * this.side - p.x, -p.z), turn = (x) => Math.atan2(Math.sin(x), Math.cos(x)), span = turn(b - a), way = a + span / 2, up = Math.asin(to.y) * .35;
          to.lerp(new THREE.Vector3(Math.sin(way) * Math.cos(up), Math.sin(up), Math.cos(way) * Math.cos(up)), tall).normalize();
          this.camera.fov += (2 * Math.atan(Math.tan(Math.min(.5, Math.abs(span) / 2 + .02)) / (W / H)) * 180 / Math.PI - this.camera.fov) * tall; cx += (W / 2 - cx) * tall; cy += (H * .5 - cy) * tall;
        }
        if (back) {
          const wide = 2 * Math.atan(Math.tan(S.fov * Math.PI / 360) * Math.max(1, Math.min(1.5, 1.45 / (W / H)))) * 180 / Math.PI;
          p.lerp(new THREE.Vector3(S.at[0] * this.side, S.at[1], S.at[2]), back); to.lerp(new THREE.Vector3((S.to[0] - S.at[0]) * this.side, S.to[1] - S.at[1], S.to[2] - S.at[2]).normalize(), back).normalize();
          this.camera.fov += (wide - this.camera.fov) * back; cx += (W / 2 - cx) * back; cy += (H / 2 - cy) * back;
        }
        const turn = o.yaw * k, tilt = Math.max(-1.1, Math.min(.95, o.pitch * k)), free = smooth(Math.min(1, Math.hypot(turn, tilt) / .8));
        this.looking = Math.max(free, back); cx += (W / 2 - cx) * free; cy += (H / 2 - cy) * free;
        const lift = Math.max(-1.35, Math.min(1.35, Math.asin(to.y) + tilt)), way = Math.atan2(to.x, to.z) + turn;
        target.set(Math.sin(way) * Math.cos(lift), Math.sin(lift), Math.cos(way) * Math.cos(lift)).multiplyScalar(far).add(p); near = Math.min(near, 14);
      }
    }
    this.camera.far = this.live && this.liveIn ? 2600 : 900;
    this.camera.lookAt(target);
    this.camera.aspect = W / H;
    this.camera.near = near;
    this.camera.setViewOffset(W, H, W / 2 - cx, H / 2 - cy, W, H);
    this.viewFrame = [this.camera.view.offsetX, this.camera.view.offsetY, W, H];   // before any sub-pixel jitter
    this.camera.updateProjectionMatrix();
  }

  loop(now) {
    requestAnimationFrame(this.loop);
    if (this.lost) return;
    if (this.fresh) {
      // the look has changed: ask for its shaders now and wait below, instead of stopping the page at first use
      this.fresh = false;
      this.compile();
    }
    if (!this.compiled()) return;
    for (const job of this.jobs.splice(0)) job();
    if (this.ready && this.uploads.length) this.renderer.initTexture(this.uploads.shift());          // a table's pictures, before it is seen: one a frame
    // the first picture waits a moment for the room's light instead of changing under the viewer's eyes
    if (!this.ready && this.room?.img && !this.roomEnv && now - this.born < 5000) return;
    if (!this.ready) { this.ready = true; this.last = now; this.settle(5000); this.onReady?.(); }
    const dt = Math.min(.1, (now - this.last) / 1000);
    this.last = now;
    // The display's refresh rate, read from callbacks that follow one where nothing was drawn: those
    // intervals are the screen's own, not the time a heavy frame took.
    if (!this.drewLast && dt > .004) {
      const r = this.rf || (this.rf = []);
      r.push(dt); if (r.length > 31) r.shift();
      if (r.length >= 9) this.refreshHz = Math.round(1 / [...r].sort((a, b) => a - b)[r.length >> 1]);
    } else if (dt > .002) {
      // while every refresh is drawn (music was on from the start, or the pace was lower until now) the
      // quicker frames tell, unless the device is too slow to show it (no screen runs below 48 Hz)
      const r = this.rq || (this.rq = []);
      if (r.push(dt) >= 40) {
        const hz = Math.round(1 / r.sort((a, b) => a - b)[10]);
        if (hz >= 48 && hz > (this.refreshHz || 0) * 1.2) this.refreshHz = hz;
        r.length = 0;
      }
    }
    this.drewLast = false;
    this.held = (this.held || 0) + dt;
    // Frame pacing: draw on every n-th refresh so frames arrive evenly on 50, 60, 120 or 144 Hz screens.
    // Moving: up to the tier's ceiling (60, or 30 on the light tier); still: half of that, unless a fire burns in the room, which moves all the time.
    const hz = this.refreshHz || 60;
    const want = this.busy || this.burning ? this.T.fps : Math.min(30, this.T.fps / 2);
    const every = Math.max(1, Math.round(hz / want - .1));
    this.tick = (this.tick || 0) + 1;
    if (this.tick < every) return;
    this.tick = 0;
    const step = Math.min(.1, this.held);
    this.held = 0;
    this.step(step);
    if (this.probeAt && now >= this.probeAt) this.renderProbes();
    this.fadeReflections(step);
    const programs = this.renderer.info.programs?.length || 0;
    if (programs !== this.programs) { this.programs = programs; this.settle(1500); }   // a shader just compiled
    // Still, fully accumulated and the drift has not moved the view half a pixel: the frame on screen is
    // already the best one, so nothing is drawn until something changes.
    if (this.canRest()) {
      this.stats.skipped++;
      // the deck rests; the dust in a lit beam keeps drifting, so only its pass runs again
      if (this.beam.visible && !reduceMotion.matches && this.picture0) { this.present(); this.stats.fx++; }
      return;
    }
    this.updateShadows();
    const t0 = performance.now();
    this.gpuTimer.begin();
    this.render();
    this.gpuTimer.end();
    this.drewLast = true;
    const s = this.stats, slot = every * 1000 / hz, gap = this.lastDraw ? now - this.lastDraw : slot;
    s.cpu = s.cpu * .9 + (performance.now() - t0) * .1;
    s.gpu = this.gpuTimer.ms;
    s.drawn++;
    s.fps = s.fps * .9 + (1000 / Math.max(1, gap)) * .1;
    s.calls = this.renderer.info.render.calls; s.tris = this.renderer.info.render.triangles;
    // only back-to-back frames say anything about speed; a rest in between is not a late frame
    if (this.lastDrawSteady && !document.hidden) this.govern(gap, slot);
    this.lastDraw = now;
    this.lastDrawSteady = true;
  }

  canRest() {
    this.placeCamera(); this.camera.updateMatrixWorld();
    const rest = !this.busy && !this.lively && this.accum.n >= this.accum.max
      && this.shadowEpoch === this.accumEpoch && this.viewShift(this.restView) < .4;
    if (!rest) return false;
    this.lastDrawSteady = false;
    return true;
  }

  // Shadows are redrawn per light, only for casters that moved: the arm, lid, record (during a change),
  // lamp post, knob, fader, selector and buttons. The platter and record spin about their own axis, so
  // their shadows never change while playing. Real moves redraw the big key and window maps every frame;
  // slow ones (the arm tracking a groove) a few times a second. The stylus lamp sits low and close, so
  // its long shadow magnifies the arm's tracking and once-per-turn sway: its map follows those closely.
  updateShadows() {
    const key = this.key.shadow, lamp = this.lampLight.shadow, sun = this.sun.shadow;
    key.autoUpdate = lamp.autoUpdate = sun.autoUpdate = false;
    if (this.lightMoved) { this.lightMoved = false; key.needsUpdate = true; sun.needsUpdate ||= this.rig.sunI > .001; }
    const cap = this.pressing ? this.pressing.cap.position.y : 0;
    const now = [this.armAngle, this.lift * 40, this.lidOpen * 60, this.recordGroup.position.y * 4, this.lampUp * 40, this.knob.rotation.y * 20, (this.fader?.position.z ?? 0) * 4, (this.selector?.rotation.y ?? 0) * 20, cap * 10, (this.lampAim?.x || 0) * 4, (this.lampAim?.z || 0) * 4, this.shadowEpoch || 0];
    const last = this.shadowSig;
    const d = last ? Math.max(...now.map((v, i) => Math.abs(v - last[i]))) : Infinity;
    if (d >= .05) {                                // half a pixel at the arm's far end
      const t = performance.now();
      if (d > .5 || t - (this.keyShadowAt || 0) > (this.T.fps < 60 ? 250 : 125)) {
        key.needsUpdate = lamp.needsUpdate = true; sun.needsUpdate = this.rig.sunI > .001 || this.rigTarget.sunI > 0;
        this.keyShadowAt = t; this.shadowSig = now; this.stats.shadows++;
      }
    }
    // The light from around is so soft that its shade can wait for a millimetre of movement: every few seconds in
    // a song. On a small GPU it takes a real slice of a frame, so there a moving part gets it every other one.
    const was = this.shadeSig, far = was ? Math.max(...now.map((v, i) => Math.abs(v - was[i]))) : Infinity;
    if (far > .3 && (this.T.dof || !was || (this.shadeSkip = !this.shadeSkip))) { this.shadeDirty = true; this.shadeSig = now; }
    // the once-a-turn sway moves the stylus a fraction of a pixel per frame: a new map once its shadow has moved by a third of one
    const arm = [this.armYaw.rotation.y * 23, this.armPitch.rotation.z * 23, this.lampLight.target.position.x, this.lampLight.target.position.z, this.lampLight.position.y];
    if (this.lampLevel <= .003 || (this.armSig && !arm.some((v, i) => Math.abs(v - this.armSig[i]) > .004))) return;
    lamp.needsUpdate = true; this.armSig = arm;
  }

  render() {
    this.placeCamera();
    this.onView?.(this.view);                       // the photo moves in the same frame as the deck
    const T = this.T, acc = this.accum;
    // Still frames accumulate: each one is drawn with a sub-pixel offset from a Halton sequence and
    // averaged in. Anything moving, a light still easing, or a new look starts it over.
    const still = !this.busy && !this.lively;
    if (!still || this.shadowEpoch !== this.accumEpoch) acc.reset();
    this.accumEpoch = this.shadowEpoch;
    if (still) {
      this.jitterI = (this.jitterI || 0) % 16 + 1;
      const pr = this.renderer.getPixelRatio(), v = this.camera.view;
      this.viewBase = { x: v.offsetX, y: v.offsetY }; this.jittered = true;
      v.offsetX += (halton(this.jitterI, 2) - .5) / pr;
      v.offsetY += (halton(this.jitterI, 3) - .5) / pr;
      this.camera.updateProjectionMatrix();
    }
    this.camera.updateMatrixWorld();
    this.restView = this.viewSig();
    const r = this.renderer, cam = this.camera, out = this.output.material.uniforms, sharp = this.sharpenAmount > .02;
    r.info.reset();
    if (this.shadeDirty) { this.shadeDirty = false; this.shade.render(r, this.scene); }
    if (this.tableDirty && this.sky) { this.tableDirty = false; this.tableShade.start(this.sky, this.bodyTone, this.rigTarget.keyPos, this.rigTarget.wide); }
    if (this.tableShade.step(r)) this.accum.reset();
    const eye = (this.eye ||= new THREE.Matrix4()).multiplyMatrices(SCREEN, cam.projectionMatrix).multiply(cam.matrixWorldInverse);
    const due = T.ao ? this.outdated(eye) : [], ao = due.find(({ p }) => p === this.aoShot);
    for (const { p, now } of due) {
      if (p !== this.aoShot) p.render(r, this.scene, cam, this.camTarget);
      p.take(eye, now); p.lay(eye);
    }
    for (const m of [...this.mirrors, this.tableMirror]) m.u.uMirrorOn.value = T.ao && m.state ? (this.glow || 1) / m.state.glow : 0;        // a fire's flicker needs no new picture
    SKY.uFromView.value.copy(cam.matrixWorld);
    const L = this.live && this.liveIn ? this.live : null, joined = L && T.ao, target = sharp || still ? this.postRT : null;            // joined: the deck takes its place in the room's own picture. On the light tier it is laid over it
    if (!!this.sceneRT.depthTexture !== !!joined) { this.sceneRT.dispose(); this.sceneRT.depthTexture = joined ? new THREE.DepthTexture(this.sceneRT.width, this.sceneRT.height, THREE.UnsignedIntType) : null; }
    this.backdrop.visible = this.stand.visible = !!L && !joined;
    if (L) {
      L.setSize(this.sceneRT.width, this.sceneRT.height); L.update(this.liveLate || 0, cam);
      const lens = this.focusing(L, joined, this.liveLate || 0), u = this.backU; this.liveLate = 0;
      if (joined) {
        const t = this.tableMirror, seen = L.deckSeen, ground = this.ground.visible; seen.uDeck.value = t.rt.texture; seen.uDeckTo.value.copy(t.to); seen.uDeckOn.value = t.state ? 1 : 0;
        L.post.aim(cam); this.ground.visible = false;
        cam.layers.disable(CLEAR); r.setRenderTarget(this.sceneRT); r.render(this.scene, cam); cam.layers.enable(CLEAR); this.shadowed = this.shadowEpoch;
        if (ao) { this.stand.visible = true; this.ao.render(r); this.stand.visible = false; this.stats.ao++; }
        this.ground.visible = ground;
        const M = cam.matrixWorldInverse, c = this.discAt ||= new THREE.Vector3(), up = this.discUp ||= new THREE.Vector3(); c.set(C.x, REC_TOP, C.z).applyMatrix4(M); up.set(0, 1, 0).transformDirection(M);
        L.render(cam, lens, { color: this.sceneRT.texture, depth: this.sceneRT.depthTexture, shade: this.ao.pdRenderTarget.texture, shadeTo: this.aoShot.to, brighter: this.brighter, turned: this.turned(), movers: (post) => this.movers(post), clear: (post) => this.clear(post), soft: this.haze, spin: Math.min(1, this.platterVel / 60), disc: [c.x, c.y, c.z, 15], axis: [up.x, up.y, up.z] });
        u.tRoom.value = L.post.picture; u.tBloom.value = L.post.bloom; u.tDeck.value = this.sceneRT.texture;
        this.sharpen.material.uniforms.amount.value = this.sharpenAmount;
        r.setRenderTarget(target); this.finish.render(r);
        this.picture0 = still ? acc.add(r, this.postRT.texture) : sharp ? this.postRT.texture : null;
        if (this.picture0) this.present(); else this.airlight();
        return;
      }
      L.render(cam, lens); u.tRoom.value = L.post.picture; u.tBloom.value = L.post.bloom; u.tDepth.value = L.post.depth;
    }
    r.setRenderTarget(this.sceneRT); r.render(this.scene, cam);
    if (this.ground.visible) this.prime = false;
    this.shadowed = this.shadowEpoch;
    if (ao) { this.ao.render(r); this.stats.ao++; }
    out.tDiffuse.value = this.sceneRT.texture;
    out.tAO.value = T.ao ? this.ao.pdRenderTarget.texture : this.WHITE; out.aoTo.value.copy(this.aoShot.to);
    // the lens opens as the camera moves in, focused on the stylus
    const tip = this.tip || (this.tip = new THREE.Vector3()), st = stylusAt(this.armAngle), h = r.domElement.height;
    const open = T.dof && T.ao ? Math.max(smooth(Math.max(0, Math.min(1, (this.zoom - 1.25) / 1.5))), .5 * smooth(Math.max(0, Math.min(1, (this.view.z - 1.5) / 1.5)))) : 0;
    tip.set(st.x, REC_TOP, st.z).applyMatrix4(cam.matrixWorldInverse);
    out.lens.value.set(cam.near, cam.far, -tip.z, open * h * LENS);
    out.tDepth.value = open ? this.ao.normalRenderTarget.depthTexture : null;
    this.sharpen.material.uniforms.amount.value = this.sharpenAmount;
    // straight onto the screen when nothing follows
    r.setRenderTarget(target); this.output.render(r);
    this.picture0 = still ? acc.add(r, this.postRT.texture) : sharp ? this.postRT.texture : null;
    if (this.picture0) this.present(); else this.airlight();
  }

  // What moved on the deck since the last frame, for the film of a live room. The platter and the record are round and turn where they stand: only their print moves, and
  // that the film works out by itself (turned), unless the record is being changed or the platter turns so slowly that its dots can be told apart.
  movers(post) {
    const skip = []; if (!this.recordSwap) skip.push(this.recordGroup); if (!(this.platterVel > .5 && this.platterVel < 90)) skip.push(this.platterGroup);
    return (this.motion ||= new Movers()).look(this.deck, skip, post, this.camera);
  }
  turned() { const a = this.recordGroup.rotation.y, d = this.turnedWas === undefined || this.recordSwap ? 0 : this.turnedWas - a; this.turnedWas = a; return Math.atan2(Math.sin(d), Math.cos(d)); }
  // The hood by itself, or nothing when it is open or gone.
  clear(post) {
    if (!this.lid.visible) return null;
    const r = this.renderer, cam = this.camera, mask = cam.layers.mask, tone = r.toneMapping, B = this.behind; r.toneMapping = THREE.NeutralToneMapping; cam.layers.set(CLEAR);
    B.tBehind.value = post.solid.depthTexture; B.uBehind.value.set(cam.near, cam.far, 1); r.setRenderTarget(this.clearRT); r.clear(); r.render(this.scene, cam);
    B.tBehind.value = null; B.uBehind.value.z = 0; cam.layers.mask = mask; r.toneMapping = tone;
    return { texture: this.clearRT.texture, at: -(this.lidAt ||= new THREE.Vector3()).set(0, 4, PL.d / 2).applyMatrix4(this.lid.matrixWorld).applyMatrix4(cam.matrixWorldInverse).z };
  }

  // The room's camera has a real lens: an opening of so many centimetres, and everything else follows from where it is focused and how long it is. It is focused on the deck
  // as long as the picture is the one composed round it; whoever turns away, comes closer, steps back or taps on something has that in focus, pulled there as a hand
  // would pull it. Up close the opening is wider, and the whole deck passes for sharp until one goes nearer still.
  focusing(L, joined, dt) {
    const cam = this.camera, P = L.post, near = 1 - smooth(Math.max(0, Math.min(1, (this.away - .15) / .75))), st = stylusAt(this.armAngle), tip = (this.tip ||= new THREE.Vector3()).set(st.x, REC_TOP, st.z).applyMatrix4(cam.matrixWorldInverse);
    const nose = smooth(Math.max(0, Math.min(1, (this.zoom - 1.15) / 1.4))) * near, deck = -(this.stood ||= new THREE.Vector3()).set(-4, 5, 3).applyMatrix4(cam.matrixWorldInverse).z, home = deck + (-tip.z - deck) * nose;
    const about = this.away > .9 && (this.looking > .02 || (joined && Math.abs(this.roomZoom - 1) > .04)), tap = this.away > .9 && this.tapAt;
    if (about || tap) { const at = tap ? tap : null; P.gauge(at ? at.x : .5, at ? at.y : .5, at ? .03 : .08); }
    const seen = P.away > 800 ? L.pane(cam, tap || null) : P.away, to = (about || tap) && seen ? seen : home;           // (a window in the middle of the picture: its frame, not the wood behind the house)
    if (this.focus && this.homeWas) this.focus *= home / this.homeWas; this.homeWas = home;                    // the eye itself on its way: what is sharp stays sharp
    if (!this.focus || reduceMotion.matches) { if (this.focus && Math.abs(Math.log(to / this.focus)) > .01) this.touch(); this.focus = to; this.pull = 0; }
    else {
      // a spring just short of overshooting, in stops rather than centimetres: near things need a longer turn of the ring
      const x = Math.log(this.focus / to), w = 7.5; for (let left = Math.min(dt, .1); left > 1e-5;) { const s = Math.min(left, .012), v = this.pull || 0, y = Math.log(this.focus / to); this.pull = v + (-w * w * y - 1.9 * w * v) * s; this.focus *= Math.exp(this.pull * s); left -= s; }
      if (Math.abs(x) < 1e-4) this.pull = 0;
    }
    // How far out of focus the farthest things are, over the picture's height (the Blur slider sets it, down to a lens that shows everything sharp): a fast lens. A real one of one opening would show it at the deck and hardly ever across the room; whoever
    // films a room like this one takes a longer lens for what is farther off, and the wall behind the chair is soft again. The deck itself passes for sharp as a whole.
    const soft = ((this.softness ?? .02) / .02) ** .8, on = Math.exp(-((Math.log(this.focus / home) / .3) ** 2)), far = .050 * soft * (cam.zoom || 1) ** .25, blur = far + (Math.max(.028, LENS * nose) * soft - far) * near * on;
    const slack = .032 + .16 * (1 - nose) * on; this.haze = Math.max(0, Math.abs(1 - this.focus / home) - slack) * blur;                  // how soft the deck is now
    return { at: this.focus, blur, slack };
  }

  // The finished picture onto the screen, sharpened where it was drawn coarser than that, and the lamp's beam over it. A
  // resting deck needs no more than this while the dust drifts.
  present() {
    const r = this.renderer, q = this.sharpenAmount > .02 ? this.sharpen : this.copy;
    q.material.uniforms.tDiffuse.value = this.picture0;
    r.setRenderTarget(null); q.render(r);
    this.airlight();
  }

  // The stylus lamp's beam and the dust in it are drawn last, over the finished frame. They are soft light in the air with
  // nothing to smooth, and the dust moves: still-frame accumulation smears the specks into trails, sharpening rings them.
  airlight() {
    if (!this.beam.visible) return;
    const cam = this.camera, r = this.renderer, auto = r.autoClear;
    // from the steady camera, without the sub-pixel jitter of accumulation
    if (this.jittered) { cam.view.offsetX = this.viewBase.x; cam.view.offsetY = this.viewBase.y; cam.updateProjectionMatrix(); this.jittered = false; }
    r.autoClear = false;
    r.render(this.fxScene, cam);
    r.autoClear = auto;
  }

  // ---------- simulation ----------
  step(dt) {
    const calm = reduceMotion.matches;
    this.intro = calm ? 1 : Math.min(1, (this.intro || 0) + dt / 2.4);

    // platter: torque-limited start and an electronic brake, both without a jerk at either end
    const spinning = this.wantSpin && this.loaded && !this.swapping;
    const targetVel = spinning ? this.rpm * 6 * (1 + this.pitch / 100) : 0;
    const err = targetVel - this.platterVel;
    const wantAcc = Math.max(-170, Math.min(380, err * 7));
    this.platterAcc = approach(this.platterAcc || 0, wantAcc, 14, dt);
    this.platterVel += this.platterAcc * dt;
    if ((err > 0 && this.platterVel > targetVel) || (err < 0 && this.platterVel < targetVel)) { this.platterVel = targetVel; this.platterAcc = 0; }
    this.platterAngle = (this.platterAngle + this.platterVel * dt) % 360;
    const rot = -this.platterAngle * Math.PI / 180;                    // clockwise seen from above
    this.platterGroup.rotation.y = rot;
    this.recordGroup.rotation.y = rot;

    // tonearm. Small continuous changes are groove tracking with the stylus down. Anything larger
    // is a move: cue up, travel on a minimum-jerk curve, settle, then a slow hydraulic descent.
    this.pausedFor = spinning ? 0 : this.pausedFor + dt;
    let target = REST, wantDown = false;
    if (spinning && this.platterVel > targetVel * .8) {
      const p = Number.isFinite(this.progress) ? Math.max(0, Math.min(1, this.progress)) : 0;
      target = angleForRadius(R_LEADIN - (R_LEADIN - R_RUNOUT) * p);
      wantDown = true;
    } else if (this.loaded && !spinning && !this.swapping && this.pausedFor < 45 && this.armAngle > REST + 5) {
      target = this.armAngle;
    }
    if (this.swapping) { target = REST; wantDown = false; }
    if (this.dragArm) {
      this.armMove = null;
      this.lift = approach(this.lift, 1, 10, dt);
      this.armAngle = approach(this.armAngle, this.dragArm.angle, 12, dt);
    } else {
      let mv = this.armMove;
      // the song goes on while the arm is on its way, fast across the record for a short one: the move ends where the
      // groove is by then. Only a new destination starts it over; on every small step a preview's needle never landed
      if (mv) {
        if (mv.phase === 'travel' && Math.abs(mv.to - target) > 3) mv = this.armMove = { phase: 'travel', from: this.armAngle, to: target, t: 0, T: travelTime(target - this.armAngle) };
        else mv.to = target;
      }
      // Only a real jump (a seek, a new song, parking) is a cue-lift move. Streaming sources report the
      // position every few seconds with small corrections; those are absorbed in the groove, stylus down.
      const gap = Math.abs(target - this.armAngle), down = this.lift < .05;
      if (!mv && gap > (wantDown ? 1.2 : .15)) mv = this.armMove = { phase: 'lift', to: target };
      if (mv) {
        if (mv.phase === 'lift') {
          this.lift = approach(this.lift, 1, 9, dt);
          if (this.lift > .985) Object.assign(mv, { phase: 'travel', from: this.armAngle, t: 0, T: travelTime(mv.to - this.armAngle) });
        } else if (mv.phase === 'travel') {
          mv.t += dt;
          const k = Math.min(1, mv.t / mv.T);
          this.armAngle = mv.from + (mv.to - mv.from) * quintic(k);
          if (k >= 1) Object.assign(mv, { phase: 'settle', t: 0 });
        } else {
          mv.t += dt;
          this.armAngle = approach(this.armAngle, mv.to, 8, dt);
          if (mv.t > .25) this.armMove = null;
        }
      } else {
        this.armAngle = approach(this.armAngle, target, down && wantDown && gap > .02 ? 1.6 : 8, dt);
        const up = wantDown ? 0 : (this.armAngle > REST + 5 ? 1 : 0);
        this.lift = up > this.lift ? approach(this.lift, up, 9, dt) : approach(this.lift, up, 2.4, dt);
      }
    }
    // a pressed record is never perfectly flat or centred: the arm sways gently once per turn
    const onRecord = radiusAt(this.armAngle) < REC.r + .4;
    const sway = onRecord && this.platterVel > 1 && !calm ? (1 - this.lift) * Math.min(1, this.platterVel / 150) : 0;
    const th = this.platterAngle * Math.PI / 180;
    this.armYaw.rotation.y = -(90 + this.armAngle + sway * .06 * Math.sin(th)) * Math.PI / 180;
    // and the stylus rides its half millimetre of warp up and down
    const st = stylusAt(this.armAngle), rise = onRecord ? -((st.x - C.x) * Math.sin(rot) + (st.z - C.z) * Math.cos(rot)) * WARP * (1 - this.lift) : 0;
    this.armPitch.rotation.z = (this.lift * 3.4 + (onRecord ? 0 : .6) + sway * .035 * Math.sin(2 * th + 1)) * Math.PI / 180 + rise / ARM_L;
    SKY.uArm.value.set(Math.cos(this.armYaw.rotation.y), -Math.sin(this.armYaw.rotation.y), Math.tan(this.armPitch.rotation.z));
    this.cueGroup.rotation.z = this.lift * .5;
    this.cueBar.position.y = ARM_Y - .82 + this.lift * (.31 + this.cueR * Math.sin(3.4 * Math.PI / 180));

    // record change: lift and slide off, swap, set down with a soft landing
    let L = 0, bounce = 0;
    if (this.recordSwap) {
      const s = this.recordSwap, up = .85, down = 1.15;
      s.t += dt;
      if (s.t < up) L = s.from + (1 - s.from) * easeInOutCubic(s.t / up);
      else {
        if (!s.applied) { s.apply(); s.applied = true; }
        const k = Math.min(1, (s.t - up) / down);
        L = 1 - easeOutCubic(k);
        const land = s.t - up - down;
        if (land > 0) bounce = .05 * Math.exp(-14 * land) * Math.sin(32 * land);
      }
      if (s.t > up + down + .35) { this.recordSwap = null; this.swapping = false; }
    }
    this.swapHeight = L; SKY.uLaid.value = 1 - smooth(Math.min(1, L * 12));
    this.recordGroup.position.set(C.x + L * 3.5, REC_Y + L * 8.5 + bounce, C.z - L * 5);
    this.recordGroup.rotation.x = L * .1;
    this.recordGroup.rotation.z = -L * .04;

    // buttons: quick press, springy release
    if (this.pressing) {
      const p = this.pressing, cap = p.cap;
      p.t += dt;
      const down = .08, upT = .26;
      if (p.t < down) cap.position.y = cap.userData.rest - .2 * easeOutCubic(p.t / down);
      else cap.position.y = cap.userData.rest - .2 * (1 - easeOutBack(Math.min(1, (p.t - down) / upT)));
      if (p.t >= down + upT) { cap.position.y = cap.userData.rest; this.pressing = null; }
    }

    // lights and indicators fade like filament and phosphor, not like switches
    const running = this.platterVel > 1;
    const led = this.led || new THREE.Color('#ffcf9a');
    // critically damped springs for the lamp post, knob, fader and lid
    const spring = (key, x, target, k) => {
      const v = this[key] || 0, a = (target - x) * k - 2 * Math.sqrt(k) * v;
      this[key] = v + a * dt;
      return x + this[key] * dt;
    };
    this.stepLive(dt, calm);
    this.stepRig(dt, calm);
    this.burning = !!this.live && this.liveIn > 0 && !calm;
    if (this.live && this.liveIn && (!calm || this.liveIn < 1)) { this.lively = true; this.liveLate = (this.liveLate || 0) + dt; }
    // stylus lamp: pops up on a spring, swings to the needle, then the filament warms up
    this.lampUp = Math.max(0, Math.min(1.08, spring('lampVel', this.lampUp ?? 1, this.lamp ? 1 : 0, 70)));
    // retracted, the head rests just above its collar (collar top .5 + shell radius .6), level
    this.lampPost.position.y = TOP - (1 - this.lampUp) * 5.3;
    const lampOn = this.lamp && this.lampUp > .9;          // a stylus lamp is a switch, not tied to playback
    this.lampLevel = approach(this.lampLevel || 0, lampOn ? 1 : 0, lampOn ? 2.2 : 5, dt);
    const s = stylusAt(Math.max(this.armAngle, A_LEADIN));   // parked, it lights the record's edge
    const aim = this.lampAim || (this.lampAim = new THREE.Vector3(s.x, REC_TOP, s.z));
    aim.x = approach(aim.x, s.x - .6, 4, dt); aim.z = approach(aim.z, s.z + .4, 4, dt); aim.y = REC_TOP;
    const look = this.lampLook || (this.lampLook = new THREE.Vector3());
    const headY = this.lampPost.position.y + 6.5, up = Math.max(0, Math.min(1, this.lampUp));
    look.set(aim.x, headY + (REC_TOP - headY) * up * up, aim.z);
    this.lampHead.lookAt(look);
    const lens = this.lampLens.getWorldPosition(this.lampPos || (this.lampPos = new THREE.Vector3()));
    this.lampLight.position.copy(lens);
    this.lampLight.target.position.copy(aim);
    const warm = this.lampLevel * this.lampLevel * (3 - 2 * this.lampLevel);   // filament: slow start
    const day = this.daylight || 0;                          // a small lamp is lost in a sunny room
    this.lampLight.intensity = warm * (1 - .62 * day) * (this.lampGain || 1) * 275;
    this.bulbMat.emissiveIntensity = warm * 4.5;
    const show = warm > .003;
    this.beam.visible = show;
    if (show) {
      const L = lens.distanceTo(aim) * 1.04, rad = L * Math.tan(this.lampLight.angle * .85);
      this.beam.position.copy(lens);
      this.beam.scale.set(rad, rad, L);
      this.beam.lookAt(aim);
      const clear = this.live && this.liveIn ? 1 - .9 * smooth(Math.max(0, Math.min(1, (this.haze || 0) / .012))) : 1;          // drawn over the picture, not through its lens: with the deck out of focus nobody would see a speck
      this.beamMat.uniforms.uStrength.value = warm * .115 * (1 - .8 * day) * (.4 + .6 * clear);
      this.dustMat.uniforms.uStrength.value = warm * .9 * (1 - .6 * day) * clear;
      // specks belong to the deck, not the screen: finer on a phone's small one, a little larger up close or on a 4K screen
      const cam = this.camera, k = this.renderer.domElement.height / (48 * cam.position.distanceTo(this.camTarget || aim) * Math.tan(cam.fov * Math.PI / 360));
      this.dustMat.uniforms.uPx.value = k < 1 ? Math.max(.6, k) : Math.sqrt(k);
      this.dustMat.uniforms.uTime.value = (this.dustMat.uniforms.uTime.value + dt) % 3600;   // a float loses its fine steps after days
      const seed = this.dust.geometry.attributes.seed.array, p = this.dust.geometry.attributes.position.array;
      for (let k = 0; k < p.length / 3; k++) {
        if (!calm) {
          seed[k * 4] += dt * (.05 + seed[k * 4 + 3] * .08);
          seed[k * 4 + 2] += dt * (.004 + seed[k * 4 + 3] * .006);
          if (seed[k * 4 + 2] > .96) seed[k * 4 + 2] = .14;
        }
        const a = seed[k * 4], f = seed[k * 4 + 1], t = seed[k * 4 + 2], w = Math.sin(a * 3 + seed[k * 4 + 3] * 9) * .08;
        p[k * 3] = Math.cos(a) * (f + w) * t; p[k * 3 + 1] = Math.sin(a) * (f - w) * t; p[k * 3 + 2] = t;
      }
      this.dust.geometry.attributes.position.needsUpdate = true;
    }
    this.strobeLevel = approach(this.strobeLevel || 0, running ? 1 : 0, 4, dt);
    this.strobeU.uStrobe.value = this.strobeLevel * 2.1 * (1 - .72 * day);
    // the strobe's flashes follow the chosen speed; how far a row of dots moves between two of them, past
    // the last full dot, is what the eye sees of its movement
    const flash = this.rpm / 60 * 180, turn = this.platterVel / 360, U = this.strobeU;
    U.uTurn.value = rot / (2 * Math.PI);
    U.uSmear.value = smooth(Math.min(1, this.platterVel / 90));
    this.rimMat.bumpScale = RIM_BUMP * (1 - U.uSmear.value);
    [180, 183].forEach((dots, i) => {
      const f = dots * turn / flash, creep = (f - Math.round(f)) * flash;                // dots per second
      const v = i ? 'y' : 'x';
      U.uDrift.value[v] = (U.uDrift.value[v] + creep / dots * dt) % 1;
      U.uSharp.value[v] = 1 - smooth(Math.max(0, Math.min(1, (Math.abs(creep) - 9) / 14)));
    });
    this.ledLevel = this.ledLevel || {};
    const setLed = (k, on, color = led) => {
      if (!this.leds[k]) return;
      this.ledLevel[k] = approach(this.ledLevel[k] || 0, on ? 1 : 0, 10, dt);
      const { mat, halo } = this.leds[k], on1 = this.ledLevel[k];
      mat.emissive.copy(color); mat.emissiveIntensity = on1 * 3;
      halo.visible = on1 > .01; halo.material.color.copy(color).multiplyScalar(on1 * .2);
    };
    for (const k of ['33', '45', '78']) setLed(k, this.loaded && this.speedSetting === k);
    setLed('power', this.loaded);
    setLed('zero', this.loaded && this.pitch === 0, this.zeroColor || (this.zeroColor = new THREE.Color('#5be08f')));

    // knob, fader and lid move on critically damped springs
    this.knob.rotation.y = spring('knobVel', this.knob.rotation.y, KNOB_MIN + this.volume * (KNOB_MAX - KNOB_MIN), 90);
    if (this.fader) this.fader.position.z = spring('faderVel', this.fader.position.z, this.faderZ + this.pitch / 8 * 4.4, 220);
    if (this.selector) this.selector.rotation.y = spring('selVel', this.selector.rotation.y, SELECTOR[this.speedSetting], 160);
    this.lidOpen = Math.max(0, Math.min(1, spring('lidVel', this.lidOpen, this.lidClosed ? 0 : 1, 9)));
    this.lid.rotation.x = -this.lidOpen * 1.45;
    const fade = 1 - smooth(Math.max(0, (this.lidOpen - .55) / .45));
    this.lidMats[0].opacity = .2 * fade; this.lidMats[1].opacity = .14 * fade;
    for (const leaf of this.lidLeaves) leaf.visible = fade > .02;
    this.lid.visible = fade > .002; this.behind.uGlass.value = this.live ? smooth(this.liveIn) : 0;

    // camera motion: pointer parallax and a very slow drift (also keeps OLED pixels moving)
    const still = calm || this.followPointer === false || this.dragArm;
    this.pointer.x = approach(this.pointer.x, still ? 0 : this.pointer.tx, 2.5, dt);
    this.pointer.y = approach(this.pointer.y, still ? 0 : this.pointer.ty, 2.5, dt);
    const tSec = performance.now() / 1000;
    this.drift.x = calm ? 0 : Math.sin(tSec / 47) * .8;
    this.drift.y = calm ? 0 : Math.sin(tSec / 61) * .5;
    this.zoom1 = approach(this.zoom1 ?? 1, this.zoomTarget, 9, dt);
    this.zoom = calm ? this.zoomTarget : approach(this.zoom, this.zoom1, 9, dt);
    this.show1 = approach(this.show1 || 0, this.showcaseTarget, 3.2, dt);
    this.showcase = calm ? this.showcaseTarget : approach(this.showcase, this.show1, 3.2, dt);
    this.roomZoom1 = approach(this.roomZoom1 ?? 1, this.roomZoomTarget, 9, dt);
    this.roomZoom = calm ? this.roomZoomTarget : approach(this.roomZoom, this.roomZoom1, 9, dt);
    if (this.awayAnim) {
      const a = this.awayAnim, [c0, c1, c2, c3, c4, c5] = a.c;
      a.t += dt;
      const s = calm ? 1 : Math.min(1, a.t / a.T);
      this.away = Math.max(0, Math.min(1, c0 + s * (c1 + s * (c2 + s * (c3 + s * (c4 + s * c5))))));
      this.awayVel = (c1 + s * (2 * c2 + s * (3 * c3 + s * (4 * c4 + s * 5 * c5)))) / a.T;
      this.awayAcc = (2 * c2 + s * (6 * c3 + s * (12 * c4 + s * 20 * c5))) / (a.T * a.T);
      if (s >= 1) { this.away = this.awayOn ? 1 : 0; this.awayVel = this.awayAcc = 0; this.awayAnim = null; }
    }
    if (this.seatAnim && (this.seatAnim.t += calm ? 9 : dt) >= 1.1) this.seatAnim = null;
    // from one room's table to another's: back under the deck, changed there, and out again
    if (this.tableNext) { this.tableIn -= calm ? 1 : dt / .35; if (this.tableIn <= 0) { this.tableIn = 0; this.dressTable(this.tableNext); this.tableNext = null; this.touch(); } }
    else if (this.tableIn < 1) this.tableIn = calm ? 1 : Math.min(1, this.tableIn + dt / 1.1);
    // In the room the deck and the photo must not slide on each other: instead of the camera, the whole picture drifts, a pixel at a time
    // (see placeCamera), so an OLED panel still rests.
    // (The live room is drawn afresh each time and gathers its frames: there it glides, for a jump by a pixel would show.)
    const whole = this.live && this.liveIn >= 1 ? (v) => v : Math.round, sx = calm ? 0 : whole(Math.sin(tSec / 53) * 7), sy = calm ? 0 : whole(Math.sin(tSec / 71) * 4);
    if (sx !== this.sway.x || sy !== this.sway.y) this.sway = { x: sx, y: sy };
    // (drawn once unseen when its pictures are there: a driver finishes a shader only at its first use, a tenth of a second on a small GPU)
    const first = this.prime && this.ready && !this.uploads.length && !this.away && this.stats.drawn > 20;
    this.ground.visible = (this.away > .12 || !!first) && !!this.seat;
    // the table spreads out from under the deck, its far edge only when the camera is all but level; the soft shadow of the near view hands over
    const out = Math.min(this.away, .2 + .8 * smooth(this.tableIn)), grown = Math.max(0, Math.min(1, (out - .2) / .76));
    this.tableU.uShown.value = smooth(Math.max(0, Math.min(1, (out - .18) / .2)));
    this.tableU.uReach.value = out >= 1 ? 1e5 : 30 * Math.exp(5 * grown ** 4);
    const over = smooth(Math.max(0, Math.min(1, (out - .3) / .48)));
    const own = this.seat?.shaded ? this.liveIn : 0;
    for (const [q, o] of this.soft) { q.material.opacity = o * (1 - over) * (1 - own); q.visible = over < 1 && own < 1; }
    if (this.regionAnim) {
      const a = this.regionAnim;
      a.t += dt;
      const k = calm ? 1 : easeInOutCubic(Math.min(1, a.t / .9));
      for (const key of ['x', 'y', 'w', 'h']) this.region[key] = a.from[key] + (a.to[key] - a.from[key]) * k;
      if (k >= 1) this.regionAnim = null;
    }

    // full frame rate while anything moves faster than the camera drift; see loop()
    this.ledsNow = Object.values(this.ledLevel).reduce((x, y, i) => x + y * (i + 1), 0);          // one going out as another comes on is a change too
    const moving = [this.armAngle, this.lift, this.lidOpen, this.knob.rotation.y, this.fader?.position.z ?? 0, this.selector?.rotation.y ?? 0, this.lampUp, this.lampLevel, this.strobeLevel, this.ledsNow, this.zoom, this.roomZoom, this.tableIn, this.showcase, this.pointer.x, this.pointer.y, this.gaze.yaw, this.gaze.pitch];
    const prev = this.movingPrev;
    this.movingPrev = moving;
    this.busy = this.platterVel > .3 || !!this.recordSwap || !!this.regionAnim || !!this.awayAnim || !!this.seatAnim || !!this.tableNext || this.fading || !!this.pressing || !!this.dragArm || !!this.dragPitch || !!this.dragVol
      || this.intro < 1 || !prev || moving.some((v, i) => Math.abs(v - prev[i]) > 1e-4);
  }
}
