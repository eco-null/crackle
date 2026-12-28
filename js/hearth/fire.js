// The living fire of the fireside room: flames, sparks, embers and candles. Metres, y up, the origin in the middle of
// the firebox floor, +z out into the room.
//
// The flames are a film. A fire of this size on these very logs was worked out beforehand as what it is (tools/hearth/flames.py): gas that seeps
// out of the wood, burns where it meets the air, rises because it is hot, carries glowing soot on its rich side and burns it off at its edge. That
// was filmed from where this page looks at it, in three upright slabs one behind the other, which stand here at their places between the logs, so
// that the flames have depth and the wood in front of them covers them.
//
// One picture holds all frames. Its lightness is how much light a sight line gathered; its colour says how that is shared among the slabs. A second,
// small picture says how the glowing gas moves in each frame: between two frames everything is carried along its own way, so that a flame climbs
// evenly at any refresh rate. The film never comes round the same way: at places where the fire stands much as it did at another moment, it may go
// over to that one.
//
// Then it is exposed. The gas has one colour, a deep orange, and every channel of a sensor fills up on its own: the yellow and the white are red and
// green running full. Everything that glows here says what the screen is to show, and unseen() takes back beforehand what the page does to the
// room's light on its way there. Without that a flame would be filmed twice, and come out as salmon and milk.

import * as THREE from 'three';
import { CURVE, SEEN } from './film.js';
export { SEEN };

// From what the screen should show (linear, 1 = full) to light in the room: the one step that knows about the page's film, its exposure and the
// twentieth of the colour it takes out.
export const UNSEEN = `${CURVE}
  vec3 unseen( vec3 display ) { vec3 c = unfilm( display ); return max( mix( vec3( dot( c, vec3( .2126, .7152, .0722 ) ) ), c, 1. / .95 ), 0. ) / vec3( ${SEEN.map((v) => v.toFixed(3)).join(', ')} ); }`;

// ---------- chance ----------
// Smooth wandering between -1 and 1 that never repeats: a sine, or a few of them, is heard as a sine.
const lattice = (n, seed) => {
  let h = Math.imul(n | 0, 0x27d4eb2d) ^ Math.imul(seed | 0, 0x165667b1);
  h = Math.imul(h ^ (h >>> 15), 0x85ebca6b); h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
  return ((h ^ (h >>> 16)) >>> 0) / 2147483648 - 1;
};
const wander = (t, seed) => {
  const n = Math.floor(t), f = t - n, a = lattice(n, seed);
  return a + (lattice(n + 1, seed) - a) * f * f * f * (f * (f * 6 - 15) + 10);
};
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const smooth = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };

// A tile of noise for everything here: rg = the swirl of a smooth field (its curl: it stirs without pumping), b and a =
// two smooth fields. Eight bits do.
let noiseMap = null;
function noise() {
  if (noiseMap) return noiseMap;
  const N = 128, field = (seed, octaves, base) => {
    const out = new Float32Array(N * N);
    for (let o = 0, amp = 1, cells = base; o < octaves; o++, amp *= .5, cells *= 2) {
      for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
        const u = x / N * cells, v = y / N * cells, i = Math.floor(u), j = Math.floor(v), f = u - i, g = v - j;
        const at = (a, b) => {                                       // gradient noise: value noise shows its grid
          const w = lattice(((i + a) % cells) + ((j + b) % cells) * 131, seed + o * 17) * Math.PI;
          return Math.cos(w) * (f - a) + Math.sin(w) * (g - b);
        };
        const s = f * f * f * (f * (f * 6 - 15) + 10), t = g * g * g * (g * (g * 6 - 15) + 10);
        const top = at(0, 1) + (at(1, 1) - at(0, 1)) * s, low = at(0, 0) + (at(1, 0) - at(0, 0)) * s;
        out[y * N + x] += amp * (low + (top - low) * t);
      }
    }
    return out;
  };
  const stir = field(3, 1, 5), one = field(7, 3, 6), two = field(11, 4, 8), data = new Uint8Array(N * N * 4);
  const byte = (v) => clamp(Math.round(127.5 + 127.5 * v), 0, 255);
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
    const i = y * N + x, at = (a, b) => stir[((y + b + N) % N) * N + (x + a + N) % N];
    data[i * 4] = byte((at(0, 1) - at(0, -1)) * 9);
    data[i * 4 + 1] = byte((at(-1, 0) - at(1, 0)) * 9);
    data[i * 4 + 2] = byte(one[i] * 1.25);
    data[i * 4 + 3] = byte(two[i] * 1.25);
  }
  noiseMap = new THREE.DataTexture(data, N, N, THREE.RGBAFormat, THREE.UnsignedByteType);
  noiseMap.wrapS = noiseMap.wrapT = THREE.RepeatWrapping;
  noiseMap.minFilter = THREE.LinearMipmapLinearFilter;
  noiseMap.magFilter = THREE.LinearFilter;
  noiseMap.generateMipmaps = true;
  noiseMap.needsUpdate = true;
  return noiseMap;
}

// ---------- shaders ----------
const FAR = 'vec4 far() { float w = min( max( outColor.r, max( outColor.g, outColor.b ) ), 1. ) + .3 * outColor.a; return vec4( w / gl_FragCoord.w, w, 0., 0. ); }';
const AGE = 1000;                                                    // seconds after which the shaders' clock starts over: every rate below is a multiple of 1 / AGE tiles a second, so nobody
                                                                     // notices, and after an evening of music the numbers are as fine as at the start

// Each channel of a sensor fills up on its own, red first: that is what turns the one deep orange of glowing soot into yellow and white. What is over
// is kept as brightness, for the bloom. It is a little warmer than the picture, because it is what glare is made of.
// glowing: the colour of so much of it. Thin veils and tips are a deep orange, the body goes to yellow, and only the densest root is almost white:
// as with any film the last channel wakes up late and then quickly.
const SENSOR = `${UNSEEN}
  vec3 full( vec3 c ) { return 1. - exp( - c ); }
  vec3 sensor( vec3 c ) { float e = max( c.r, c.b ), e3 = e * e * e; return unseen( full( c ) ) * ( 1. + 3. * e3 / ( e3 + 6000. ) * vec3( 1., .82, .62 ) ); }
  vec3 glowing( float e ) { e /= 1. + e / 45.; float g = e * ( .14 + .06 * e / ( e + 6. ) ); return vec3( e, g, .055 * pow( g, 2.2 ) ); }`;

// One slab of the film. It stands upright and parallel to the logs, where its light is; for the depth test alone it is moved toward the eye, to the
// slab's front, because what lies within the slab has already cut the sight lines when it was filmed.
const CARD_VERTEX = `
  precision highp float;
  in vec3 position; in vec4 slab; in vec3 pick;                      // slab: how far back its middle and its front are, and which way; pick: which of the three it is
  uniform mat4 modelMatrix, viewMatrix, projectionMatrix;
  uniform vec3 cameraPosition; uniform vec4 uFrame; uniform vec2 uSlant; uniform float uTall;
  out vec2 vAt; out vec3 vPick; out vec2 vPlace;
  void main() {
    vec2 at = mix( uFrame.xy, uFrame.zw, position.xy );
    vec3 p = vec3( at.x + uSlant.x * slab.x, .10 + ( at.y + uSlant.y * slab.x - .10 ) * uTall, - slab.x ), eye = ( inverse( modelMatrix ) * vec4( cameraPosition, 1. ) ).xyz;
    vAt = vec2( position.x, 1. - position.y ); vPick = pick; vPlace = at;
    p += ( eye - p ) * clamp( ( slab.x - slab.y ) / max( eye.z - p.z, .05 ), 0., .9 );
    gl_Position = projectionMatrix * viewMatrix * modelMatrix * vec4( p, 1. );
  }`;

const CARD_FRAGMENT = `
  precision highp float; precision highp sampler2D;${SENSOR}
  in vec2 vAt; in vec3 vPick; in vec2 vPlace;
  layout( location = 0 ) out vec4 outColor; layout( location = 1 ) out vec4 outFar; ${FAR}
  uniform sampler2D uFilm, uWay;
  uniform vec4 uOne, uTwo, uTime;                                    // the frames before and after now, in the film and where it is going over to; time: how far between them, how far over, and a number that is another one for every crossing
  uniform vec4 uCells;                                               // a frame's share of the picture, and the picture in texels
  uniform vec4 uCode;                                                // how brightness is written down: the most there is, the power; how far the motion picture reaches, in frames; how much lighter than its foot the most is
  uniform mat3 uPick;                                                // from the colour to the roots of the three shares
  uniform vec4 uRise;                                                // how high the crossing has come: at its start, and how that grows (metres); how soft its edge is
  uniform float uGain, uHide, uBlue, uFoot;
  const vec3 LUMA = vec3( .299, .587, .114 );
  vec2 inside( vec2 cell, vec2 p ) { return cell + clamp( p, .008, .992 ) * uCells.xy; }
  vec2 way( vec2 cell, vec2 p, float back ) { return ( texture( uWay, ( inside( cell, p ) + vec2( 0., back ) ) * vec2( 1., .5 ) ).rg - ${(128 / 255).toFixed(6)} ) * uCode.z; }
  // a cubic B-spline in four reads: up close a flame has no pixels (the film was sharpened by as much as this softens)
  vec3 cubic( vec2 uv ) {
    vec2 q = uv * uCells.zw - .5, i = floor( q ), f = q - i, f2 = f * f, f3 = f2 * f;
    vec2 w0 = ( 1. - f ) * ( 1. - f ) * ( 1. - f ) / 6., w1 = ( 4. - 6. * f2 + 3. * f3 ) / 6., w3 = f3 / 6., w2 = 1. - w0 - w1 - w3;
    vec2 g0 = w0 + w1, g1 = w2 + w3, a = ( i - .5 + w1 / g0 ) / uCells.zw, b = ( i + 1.5 + w3 / g1 ) / uCells.zw;
    return ( texture( uFilm, a ).rgb * g0.x + texture( uFilm, vec2( b.x, a.y ) ).rgb * g1.x ) * g0.y + ( texture( uFilm, vec2( a.x, b.y ) ).rgb * g0.x + texture( uFilm, b ).rgb * g1.x ) * g1.y;
  }
  float light( vec2 cell, vec2 p ) {
    vec3 c = cubic( inside( cell, p ) ); float y = dot( c, LUMA ), e = ( y - uFoot ) / uCode.w; if ( e < .02 ) return 0.;
    vec3 share = max( uPick * ( c - y ) + .3333, 0. ); share *= share;
    return pow( e, uCode.y ) * uCode.x * dot( vPick, share ) / ( share.x + share.y + share.z + 1e-5 );
  }
  // between two frames: the one before carried on, the one after carried back, each along its own motion
  float between( vec4 cells, float t, vec2 p ) {
    float s = 1. - t; vec2 a = way( cells.xy, p, 0. ), b = way( cells.zw, p, 1. ); a = way( cells.xy, p - a * t, 0. ); b = way( cells.zw, p - b * s, 1. );
    return mix( light( cells.xy, p - a * t ), light( cells.zw, p - b * s ), t );
  }
  void main() {
    // another moment takes over from below, as fast as the gas climbs: what comes grows out of the wood, what was there rises out of the picture
    // (in tongues, not level: the edge is uneven, each time in another way)
    float t = uTime.z, uneven = .16 * t * ( 1. - t ) * ( sin( vPlace.x * 27. + uTime.w ) + sin( vPlace.x * 61. - uTime.w * 1.7 ) + sin( vPlace.x * 11. + uTime.w * 2.3 ) );
    float over = t > 0. ? smoothstep( 0., 1., ( uRise.x + t * ( uRise.y + t * uRise.z ) + uneven - vPlace.y ) / uRise.w ) : 0., e = 0.;
    if ( over < 1. ) e = between( uOne, uTime.x, vAt ) * ( 1. - over );
    if ( over > 0. ) e += between( uTwo, uTime.y, vAt ) * over;
    e *= uGain; if ( e < .002 ) discard;
    vec3 c = glowing( e );
    c += vec3( .06, .30, 1. ) * uBlue * e / ( 1. + 9. * e * e ) * smoothstep( .26, .12, vPlace.y );                 // where the gas has only begun to burn there is no soot yet: a breath of blue
    outColor = vec4( sensor( c ), uHide * ( 1. - exp( - .22 * e ) ) ); outFar = far();
  }`;

// A spark is a line as long as its way during one exposure, never thinner than a pixel: what it lacks in width it loses in light.
const SPARK_VERTEX = `
  precision highp float;
  in vec3 position; in vec4 head, tail;                              // head: where it is and how bright; tail: where it was and how thick
  uniform mat4 modelViewMatrix, projectionMatrix; uniform float uLines;
  out vec2 vAt; out float vHot, vShare;
  void main() {
    vec4 a = modelViewMatrix * vec4( head.xyz, 1. ), b = modelViewMatrix * vec4( tail.xyz, 1. );
    float pixel = 2. * - a.z / ( projectionMatrix[ 1 ][ 1 ] * uLines ), thick = tail.w * length( modelViewMatrix[ 1 ].xyz ), wide = max( thick, 1.3 * pixel );
    vec2 way = a.xy - b.xy; float len = length( way ); way = len > 1e-5 ? way / len : vec2( 0., 1. );
    vec4 p = mix( b, a, position.y );
    p.xy += way * ( position.y - .5 ) * 2. * wide + vec2( way.y, - way.x ) * position.x * wide;
    vAt = vec2( position.x, ( position.y - .5 ) * ( len + 2. * wide ) / wide ); vHot = head.w;
    vShare = min( 1., thick / wide ) * min( 1., 2.5 * wide / ( len + wide ) );
    gl_Position = head.w > 0. ? projectionMatrix * p : vec4( 0., 0., 2., 1. );
  }`;
const SPARK_FRAGMENT = `
  precision highp float;
  in vec2 vAt; in float vHot, vShare; layout( location = 0 ) out vec4 outColor; layout( location = 1 ) out vec4 outFar; ${FAR}${SENSOR}
  void main() {
    float d = length( vec2( vAt.x, vAt.y * .35 ) );                  // close enough to a capsule for something this small
    float s = exp( - 3.2 * vAt.x * vAt.x ) * smoothstep( 1., .55, abs( vAt.x ) ) * smoothstep( 1.6, .4, d );
    outColor = vec4( sensor( vec3( 1., .14 + .20 * vHot, .01 + .09 * vHot * vHot ) * s * vHot * vHot * 16. ) * vShare, 0. ); outFar = far();
  }`;

// The haze over a fire: smoke too thin to be seen, lit from below.
const HAZE_VERTEX = `
  precision highp float;
  in vec3 position; uniform mat4 modelMatrix, viewMatrix, projectionMatrix; uniform vec3 cameraPosition; uniform vec4 uPlace; out vec2 vAt;
  void main() {
    vec2 to = ( inverse( modelMatrix ) * vec4( cameraPosition, 1. ) ).xz - uPlace.xz; to /= max( length( to ), 1e-3 );
    vAt = position.xy * 2.;
    gl_Position = projectionMatrix * viewMatrix * modelMatrix * vec4( uPlace.xyz + vec3( to.y * vAt.x, vAt.y, - to.x * vAt.x ) * uPlace.w, 1. );
  }`;
const HAZE_FRAGMENT = `
  precision highp float; precision highp sampler2D;
  in vec2 vAt; layout( location = 0 ) out vec4 outColor; layout( location = 1 ) out vec4 outFar; ${FAR}
  uniform sampler2D uNoise; uniform float uTime, uLevel; uniform vec3 uSides;${UNSEEN}
  void main() {
    float d = dot( vAt, vAt ), side = mix( uSides.y, vAt.x < 0. ? uSides.x : uSides.z, min( 1., abs( vAt.x ) * 1.6 ) ) * 3.;
    float wisp = texture( uNoise, vec2( vAt.x * .55, vAt.y * .30 - uTime * .16 ) ).z * texture( uNoise, vec2( vAt.x * .9 + .3, vAt.y * .42 - uTime * .23 ) ).w * 4.;
    float v = exp( - 4.2 * d ) * ( 1. - smoothstep( .6, 1., d ) ) * mix( .75 + .25 * wisp, wisp, smoothstep( -.1, .8, vAt.y ) * .8 );
    outColor = vec4( unseen( vec3( 1., .36, .075 ) * v * uLevel * mix( 1., side, .5 ) ), 0. ); outFar = far();
  }`;

// Coals. The mask says where there is fire in them; how hot it is changes from place to place and slowly in time, as the
// draught finds another way through the bed. Brightness is far steeper than temperature, so a little air makes a coal flare.
// Stands on its own, for any fragment shader: p in metres from the middle of the firebox floor, time in seconds (it may start
// over every 1000). The noise repeats every 50 cells, and each drift is a multiple of .05 cells a second, so that nothing jumps then.
export const EMBER = `${UNSEEN}
  float emberHash( vec3 i ) { i = fract( mod( i, 50. ) * vec3( .1031, .1030, .0973 ) ); i += dot( i, i.yxz + 33.33 ); return fract( ( i.x + i.y ) * i.z ); }
  float emberNoise( vec3 p ) {
    vec3 i = floor( p ), f = p - i; f = f * f * ( 3. - 2. * f ); vec2 o = vec2( 0., 1. );
    return mix( mix( mix( emberHash( i ), emberHash( i + o.yxx ), f.x ), mix( emberHash( i + o.xyx ), emberHash( i + o.yyx ), f.x ), f.y ),
                mix( mix( emberHash( i + o.xxy ), emberHash( i + o.yxy ), f.x ), mix( emberHash( i + o.xyy ), emberHash( i + o.yyy ), f.x ), f.y ), f.z ) - .5;
  }
  vec3 ember( vec3 p, float mask, float time ) {
    if ( mask < .004 ) return vec3( 0. );
    float draught = emberNoise( p * 9. + time * vec3( .10, - .15, .05 ) ), coal = emberNoise( p * 43. + time * vec3( - .20, .15, .25 ) );
    float crawl = emberNoise( p * 150. + time * vec3( .55, .35, - .45 ) ) + .6 * emberNoise( p * 310. - time * vec3( .60, .85, .40 ) );
    float T = 1330. + 290. * draught + 230. * coal + 120. * crawl + 170. * ( mask - .5 );
    float power = exp( 9.6 - 12600. / clamp( T, 850., 1650. ) ), t = clamp( ( T - 1000. ) / 600., 0., 1. );
    vec3 c = 1. - exp( - vec3( 1., .080 + .190 * t, .002 + .010 * t ) * power * mask );
    return unseen( c * ( 1. + 3. * power * mask / ( power * mask + 14. ) ) );
  }`;

// A candle: a blue cup that hardly shows, a dark hollow round the wick, then the bright body with an edge that is soft on
// top and almost sharp at the shoulders. x and y in flame heights from the wick's tip.
const CANDLE_VERTEX = `
  precision highp float;
  in vec3 position; in vec4 wick;                                    // where, and its seed
  uniform mat4 modelMatrix, viewMatrix, projectionMatrix; uniform vec3 cameraPosition; uniform float uTime, uTall; uniform vec2 uPart; uniform sampler2D uNoise;            // uPart: only those from here to there, in cm from the eye
  out vec2 vAt; out vec4 vLife;
  void main() {
    vec2 to = ( inverse( modelMatrix ) * vec4( cameraPosition, 1. ) ).xz - wick.xz; to /= max( length( to ), 1e-3 );
    // slow leaning, a quicker tremble that comes and goes, now and then a deeper bow when air passes
    vec4 a = textureLod( uNoise, vec2( uTime * .041 + wick.w, wick.w * 3.7 ), 0. ), b = textureLod( uNoise, vec2( uTime * .23 + wick.w * 2., wick.w * 1.3 ), 0. ), c = textureLod( uNoise, vec2( uTime * .013, wick.w * 5.1 ), 0. );
    float gust = smoothstep( .62, .80, c.z );
    vLife = vec4( ( a.z - .5 ) * .30 + ( b.w - .5 ) * ( .08 + .34 * gust ), 1. + ( a.w - .5 ) * .16 + ( b.z - .5 ) * ( .05 + .20 * gust ), 1. + ( b.w - .5 ) * ( .06 + .3 * gust ), wick.w );
    vAt = vec2( position.x * 5., position.y * 5. + .5 );
    gl_Position = projectionMatrix * viewMatrix * modelMatrix * vec4( wick.xyz + vec3( to.y * vAt.x, vAt.y, - to.x * vAt.x ) * uTall, 1. );
    float far = - ( viewMatrix * modelMatrix * vec4( wick.xyz, 1. ) ).z; if ( far < uPart.x || far >= uPart.y ) gl_Position = vec4( 2., 2., 2., 1. );
  }`;
const CANDLE_FRAGMENT = `
  precision highp float;${SENSOR}
  in vec2 vAt; in vec4 vLife; layout( location = 0 ) out vec4 outColor; layout( location = 1 ) out vec4 outFar; ${FAR}
  void main() {
    float y = ( vAt.y + .16 ) / ( 1.16 * vLife.y ), up = clamp( y, 0., 1. );
    float x = vAt.x - vLife.x * up * up;
    float r = .30 * sqrt( up ) * pow( 1. - up, .74 ) + .035 * ( 1. - up );                              // half as wide as it is at its widest near a third of the height
    float in1 = 1. - x * x / ( r * r + 1e-5 ), inside = step( 0., y ) * step( y, 1. ) * smoothstep( 0., mix( .45, .95, up ), in1 );
    float deep = sqrt( max( in1, 0. ) );
    float body = smoothstep( .20, .46, y - .10 * ( x * x ) / ( r * r + 1e-4 ) ) * ( 1. - .55 * smoothstep( .72, 1., y ) );
    float hollow = 1. - .55 * exp( - ( x * x / .006 + ( y - .30 ) * ( y - .30 ) / .018 ) );
    float E = 21. * body * deep * hollow * inside * vLife.z + .35 * inside * smoothstep( .10, .3, y );
    vec3 c = sensor( E * vec3( 1., .20, .030 + .0008 * E ) );
    float cup = inside * ( 1. - smoothstep( .12, .33, y ) ) * ( .35 + .65 * smoothstep( .75, .1, in1 ) );
    c += unseen( vec3( .012, .042, .20 ) * cup );
    vec2 h = vec2( vAt.x, vAt.y - .45 ); float d = dot( h, h );
    c += unseen( vec3( 1., .37, .075 ) * ( .10 * exp( - 5. * d ) + .030 * exp( - 1.3 * d ) ) * ( 1. - smoothstep( 3.2, 6., d ) ) * vLife.z );
    outColor = vec4( c, 0. ); outFar = far();
  }`;

// Light on top of what is there. Alpha: how much of it that hides. Beside its colour each says how far away it is (outFar: the distance times how much light, and how much), for the lens (see air in lens.js).
const glowing = (vertexShader, fragmentShader, uniforms) => new THREE.RawShaderMaterial({
  glslVersion: THREE.GLSL3, vertexShader, fragmentShader, uniforms, transparent: true, depthWrite: false, side: THREE.DoubleSide, toneMapped: false,
  blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneMinusSrcAlphaFactor,
});
const QUAD = [-.5, -.5, 0, .5, -.5, 0, .5, .5, 0, -.5, .5, 0];

// ---------- the fire ----------
const SPARKS = 48;
export class Fire {
  // film: { map: the frames, way: how they move, data: what flame.json says }, textures as they come (no flip, no conversion), or nothing: then there are only embers
  constructor(renderer, { quality = 'high', film = null } = {}) {
    this.renderer = renderer; this.film = film; this.quality = quality;
    this.group = new THREE.Group();
    this.group.name = 'fire';
    this.light = { level: 1, weights: [1 / 3, 1 / 3, 1 / 3] };
    this.vigor = 1;                                                  // the bellows: .7 is a fire burning down, 1.2 one just fed
    this.time = 40;
    this.clock = { uEmberTime: { value: this.time }, uEmberFrame: { value: new THREE.Matrix4() } };   // what the coals go by
    this.vents = film?.data.vents || [[0, .2, 0]];                   // where the wood lets go of its gas, and of its sparks
    this.pop = 0; this.chance = 1; this.nextSpark = 1.2; this.nextPop = 7;
    if (film) this.#buildCards();
    this.#buildSparks();
    this.#buildHaze();
    if (film) { this.at = 8; this.shown = new Float32Array((film.data.frames >> 3) + 1).fill(-99); this.#plan(); this.#show(); this.#shine(); }
  }

  #random() { return (lattice(this.chance++, 77) + 1) / 2; }

  #buildCards() {
    const { map, way, data: d } = this.film, geo = new THREE.BufferGeometry(), v = (value) => ({ value });
    geo.setIndex([0, 1, 2, 0, 2, 3]);
    geo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, .38, 0), .7);
    this.see = { uFilm: v(map), uWay: v(way), uOne: v(new THREE.Vector4()), uTwo: v(new THREE.Vector4()), uTime: v(new THREE.Vector4()), uFrame: v(new THREE.Vector4(...d.frame)), uSlant: v(new THREE.Vector2(...d.slant)), uTall: v(1), uGain: v(1), uFoot: v(d.foot), uHide: v(.9), uBlue: v(.05), uRise: v(new THREE.Vector4(...d.rise)),
      uCells: v(new THREE.Vector4(1 / d.cols, 1 / d.rows, map.image.width, map.image.height)), uCode: v(new THREE.Vector4(d.peak, d.power, d.reach, d.full)), uPick: v(new THREE.Matrix3().set(...d.pick.flat())) };
    // Light adds to light. Only where the soot is so dense that the picture runs full does it also hide some of what is behind it: a wall seen through
    // two oranges would turn them pink.
    this.cards = []; const order = d.slabs.map((s, i) => i).sort((a, b) => d.slabs[b][0] - d.slabs[a][0]);
    order.forEach((i, n) => {
      const g = geo.clone(), four = (a) => new THREE.Float32BufferAttribute([...a, ...a, ...a, ...a], a.length); g.boundingSphere = geo.boundingSphere;
      const [l, b, r, t] = d.box[i]; g.setAttribute('position', new THREE.Float32BufferAttribute([l, b, 0, r, b, 0, r, t, 0, l, t, 0], 3));             // no more of the frame than ever glows
      g.setAttribute('slab', four([...d.slabs[i], 0, 0])); g.setAttribute('pick', four([0, 1, 2].map((k) => +(k === i))));
      const m = glowing(CARD_VERTEX, CARD_FRAGMENT, this.see); m.blendDst = THREE.OneMinusSrcAlphaFactor;
      const card = new THREE.Mesh(g, m); card.renderOrder = 10 + n * .1; this.cards.push(card); this.group.add(card);
    });
    geo.dispose();
  }

  #buildSparks() {
    const geo = new THREE.InstancedBufferGeometry(), buffer = () => new THREE.InstancedBufferAttribute(new Float32Array(SPARKS * 4), 4).setUsage(THREE.DynamicDrawUsage);
    geo.setAttribute('position', new THREE.Float32BufferAttribute([-1, 0, 0, 1, 0, 0, 1, 1, 0, -1, 1, 0], 3));
    geo.setAttribute('head', this.head = buffer()); geo.setAttribute('tail', this.tail = buffer());
    geo.setIndex([0, 1, 2, 0, 2, 3]);
    geo.instanceCount = SPARKS;
    geo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, .4, 0), .6);
    this.speed = new Float32Array(SPARKS * 3);
    this.life = new Float32Array(SPARKS * 2);                        // seconds left, and at birth
    this.sparks = new THREE.Mesh(geo, glowing(SPARK_VERTEX, SPARK_FRAGMENT, { uLines: { value: 800 } }));
    this.sparks.renderOrder = 11; this.sparks.visible = false;
    this.lines = new THREE.Vector2();
    this.next = 0;
    this.group.add(this.sparks);
  }

  #buildHaze() {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(QUAD, 3)); geo.setIndex([0, 1, 2, 0, 2, 3]);
    geo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, .36, 0), .5);
    this.sides = new THREE.Vector3(1 / 3, 1 / 3, 1 / 3);
    this.haze = new THREE.Mesh(geo, glowing(HAZE_VERTEX, HAZE_FRAGMENT, { uNoise: { value: noise() }, uTime: this.clock.uEmberTime, uLevel: { value: .035 }, uSides: { value: this.sides }, uPlace: { value: new THREE.Vector4(0, .35, -.10, .36) } }));
    this.haze.renderOrder = 9;
    this.group.add(this.haze);
  }

  // Where the film goes next: on for a while, then over to another moment that looks like the one it has reached. What was on lately waits, all of it
  // that would be seen again in the second and a half after the crossing.
  #plan() {
    const { jumps, ends } = this.film.data, end = ends.find((e) => e > this.at), least = this.at + 20 + 50 * this.#random(); let best = -1, most = -1;
    for (let i = 0; i < jumps.length; i++) {
      const [from, to, good] = jumps[i]; if (from <= this.at + 1 || from > end) continue;
      let last = -99; for (let b = to + 4 >> 3; b <= to + 44 >> 3 && b < this.shown.length; b++) last = Math.max(last, this.shown[b]);
      const score = (from < least ? .001 : 1) * good * (.004 + Math.min(1, (this.time - last) / 14) ** 3) * (.3 + this.#random());
      if (score > most) { most = score; best = i; }
    }
    this.jump = jumps[best] || [Math.max(this.at, end - this.film.data.fade - 2), 0];                 // every take has a few places to leave it shortly before its end, so this is never needed
  }

  #run(dt) {
    const d = this.film.data; this.at += dt * d.fps * d.pace * (1 + .05 * wander(this.time * .23, 5));
    this.shown[this.at >> 3] = this.time; const [from, to] = this.jump; this.over = clamp((this.at - from) / d.fade, 0, 1); this.then = Math.min(to + this.at - from, d.frames - 2);
    if (this.over >= 1) { this.at = this.then; this.over = 0; this.#plan(); }
  }

  #show() {
    const { data: d } = this.film, u = this.see, cell = (n) => [(n % d.cols) / d.cols, Math.floor(n / d.cols) / d.rows], a = Math.floor(this.at), over = this.over || 0;
    u.uOne.value.set(...cell(a), ...cell(a + 1)); u.uTime.value.set(this.at - a, 0, over, this.jump[0] + this.jump[1]);
    if (over) { const b = Math.floor(this.then); u.uTwo.value.set(...cell(b), ...cell(b + 1)); u.uTime.value.y = this.then - b; }
    u.uGain.value = d.gain * (.4 + .6 * this.vigor) * (1 + .6 * this.pop); u.uTall.value = .35 + .65 * Math.sqrt(this.vigor);
  }

  // The light in the room comes from the same frames, so the shadows dance with these very flames.
  #shine() {
    const { light } = this.film.data, L = this.light, s = this.see.uTime.value, read = (at) => { const n = Math.floor(at), t = at - n, a = light[n], b = light[n + 1]; return a.map((v, i) => v + (b[i] - v) * t); };
    let now = read(this.at); if (s.z > 0) { const then = read(this.then), over = smooth(.05, .65, s.z); now = now.map((v, i) => v + (then[i] - v) * over); }          // most of the light comes from low down, where the crossing begins
    L.level = now[0] * (.55 + .45 * this.vigor) + this.pop; for (let i = 0; i < 3; i++) L.weights[i] = now[i + 1];
  }

  // One glowing splinter from the wood at x, z; force: how hard it was thrown.
  #spark(x, y, z, force) {
    const i = this.next, h = this.head.array, v = this.speed, a = this.#random() * 6.2832, out = .25 + this.#random() * .75;
    this.next = (i + 1) % SPARKS;
    h[i * 4] = x + (this.#random() - .5) * .03; h[i * 4 + 1] = y; h[i * 4 + 2] = z + (this.#random() - .5) * .03;
    v[i * 3] = Math.cos(a) * out * force * .75; v[i * 3 + 1] = (.5 + this.#random()) * force; v[i * 3 + 2] = Math.sin(a) * out * force * .45;
    this.life[i * 2] = this.life[i * 2 + 1] = .35 + this.#random() ** 2 * 1.5;
    this.tail.array[i * 4 + 3] = .0006 + this.#random() ** 3 * .0014;
    this.sparks.visible = true;
  }

  // The draught of the fire at a place, as it was on average while the film was made.
  #air(x, y, z) {
    const a = this.film?.data.air; if (!a) return [0, y < .7 ? 1.6 * Math.exp(-(x * x) / .06 - z * z / .03) : 0, 0];
    const [nx, ny, nz] = a.n, b = a.box, p = clamp((x - b[0]) / (b[3] - b[0]) * nx - .5, 0, nx - 1.001), q = clamp((y - b[1]) / (b[4] - b[1]) * ny - .5, 0, ny - 1.001), r = clamp((z - b[2]) / (b[5] - b[2]) * nz - .5, 0, nz - 1.001);
    const i = Math.floor(p), j = Math.floor(q), k = Math.floor(r), out = [0, 0, 0];
    for (let c = 0; c < 8; c++) { const e = c & 1, f = c >> 1 & 1, g = c >> 2, w = (e ? p - i : 1 - p + i) * (f ? q - j : 1 - q + j) * (g ? r - k : 1 - r + k), o = ((i + e) + nx * ((k + g) + nz * (j + f))) * 3; for (let m = 0; m < 3; m++) out[m] += w * a.v[o + m]; }
    return out;
  }

  #fly(dt) {
    const h = this.head.array, b = this.tail.array, v = this.speed, life = this.life, t = this.time;
    let alive = false;
    for (let i = 0; i < SPARKS; i++) {
      const k = i * 4, j = i * 3;
      if (life[i * 2] <= 0) { h[k + 3] = 0; continue; }
      life[i * 2] -= dt;
      const x = h[k], y = h[k + 1], z = h[k + 2], [ax, ay, az] = this.#air(x, y, z), drag = 1 - Math.exp(-dt * 5);
      // carried by the hot gas inside, which is faster than the air there on average, falling where there is none, and twisting: it is a flat flake, not a ball
      v[j] += (1.4 * ax + (.12 + .22 * ay) * wander(t * 2.7, 900 + i) - v[j]) * drag + 3.6 * wander(t * 5.3, 960 + i) * dt;
      v[j + 1] += (1.8 * ay * (1 + .4 * wander(t * 3.1, 990 + i)) - .4 - v[j + 1]) * drag;
      v[j + 2] += (1.4 * az + (.08 + .12 * ay) * wander(t * 2.9, 1020 + i) - v[j + 2]) * drag + 1.8 * wander(t * 5.9, 1080 + i) * dt;
      h[k] = x + v[j] * dt; h[k + 1] = y + v[j + 1] * dt; h[k + 2] = z + v[j + 2] * dt;
      const shut = 1 / 75;
      b[k] = h[k] - v[j] * shut; b[k + 1] = h[k + 1] - v[j + 1] * shut; b[k + 2] = h[k + 2] - v[j + 2] * shut;
      const left = Math.max(0, life[i * 2] / life[i * 2 + 1]), flicker = 1 + .35 * wander(t * 17, 1200 + i);
      h[k + 3] = (.18 + .82 * left ** .8) * Math.min(1, left * 6) * flicker * (1 - smooth(.62, .78, h[k + 1]));
      if (Math.abs(h[k]) > .45 || h[k + 2] > .22 || h[k + 2] < -.25 || h[k + 1] < .01) life[i * 2] = 0;
      alive = alive || life[i * 2] > 0;
    }
    this.sparks.visible = alive;
    this.head.needsUpdate = this.tail.needsUpdate = true;
  }

  #crackle(sparks, force) {
    const [x, y, z] = this.vents[Math.floor(this.#random() * this.vents.length)];
    for (let i = 0; i < sparks; i++) this.#spark(x, y, z, force * (.25 + 1.5 * this.#random() ** 1.5));
  }

  burst() {
    this.#crackle(6 + Math.floor(this.#random() * 7), 1.25);
    this.pop = Math.min(.12, this.pop + .08);                        // the bubble of gas that burst the wood burns too
  }

  update(dt) {
    dt = clamp(dt, 0, .1);
    this.clock.uEmberTime.value = (this.clock.uEmberTime.value + dt) % AGE;
    if (dt > 0) {
      this.time += dt; this.pop *= Math.exp(-dt / .07);
      if (this.film) this.#run(dt);
      if ((this.nextSpark -= dt) < 0) { this.#crackle(this.#random() < .3 ? 2 : 1, .55); this.nextSpark = .5 - Math.log(1 - this.#random() * .98) * 2.2; }
      if ((this.nextPop -= dt) < 0) { this.burst(); this.nextPop = 7 - Math.log(1 - this.#random() * .98) * 11; }
      if (this.sparks.visible) { this.#fly(dt); this.sparks.material.uniforms.uLines.value = this.renderer.getDrawingBufferSize(this.lines).y; }
    }
    if (this.film) { this.#show(); this.#shine(); }
    this.clock.uEmberFrame.value.copy(this.group.matrixWorld).invert();
    this.haze.material.uniforms.uLevel.value = .035 * this.light.level;
    this.sides.fromArray(this.light.weights);
  }

  // Lets the fire burn a while before anyone looks. A film burns from its first frame; this only moves it on.
  warm(seconds = 2) { for (let t = 0; this.film && t < seconds; t += .05) { this.time += .05; this.#run(.05); } }

  // Coals and glowing cracks. { map, glowMap, lightMap, lightMapIntensity, base: how light the cold coal is, glow: how strong the
  // fire in it } makes a material; { material, glowMap, glow } adds the glow to one that exists. The mask is read from its red
  // channel over the first UV map; the pattern of the heat is laid out in the fire's own metres. material.ember holds
  // the uniforms.
  emberMaterial({ material = null, map = null, glowMap = null, lightMap = null, lightMapIntensity = 1, base = 1, glow = 1, side = THREE.FrontSide } = {}) {
    const m = material || new THREE.MeshBasicMaterial({ map, lightMap, lightMapIntensity, side, color: new THREE.Color(base, base, base) });
    const uniforms = { uEmberMap: { value: glowMap }, uEmber: { value: glow }, ...this.clock };
    const before = m.onBeforeCompile, key = m.customProgramCacheKey();
    m.ember = uniforms;
    m.onBeforeCompile = (shader, renderer) => {
      before.call(m, shader, renderer);
      Object.assign(shader.uniforms, uniforms);
      shader.vertexShader = shader.vertexShader.replace('void main() {', 'uniform mat4 uEmberFrame; varying vec3 vEmber; varying vec2 vEmberUv;\nvoid main() {')
        .replace('#include <project_vertex>', '#include <project_vertex>\n\t{ vec4 at = vec4( transformed, 1. );\n#ifdef USE_INSTANCING\n\tat = instanceMatrix * at;\n#endif\n\tvEmber = ( uEmberFrame * modelMatrix * at ).xyz; vEmberUv = uv; }');
      shader.fragmentShader = shader.fragmentShader.replace('void main() {', `uniform sampler2D uEmberMap; uniform float uEmberTime, uEmber; varying vec3 vEmber; varying vec2 vEmberUv;${EMBER}\nvoid main() {`)
        .replace('#include <opaque_fragment>', 'outgoingLight += uEmber * ember( vEmber, texture2D( uEmberMap, vEmberUv ).r, uEmberTime );\n\t#include <opaque_fragment>');
    };
    m.customProgramCacheKey = () => `ember ${key}`;
    return m;
  }

  // after a lost context: the pictures come back by themselves
  reset() {}

  dispose() {
    for (const o of [...(this.cards || []), this.sparks, this.haze]) { o.geometry.dispose(); o.material.dispose(); }
    this.film?.map.dispose(); this.film?.way.dispose();
    noiseMap?.dispose();
    this.group.removeFromParent();
  }
}

// ---------- candles ----------
// positions: the tips of the wicks, height: of the flames, both in metres (or in whatever unit the group they are put in has).
export class Candles {
  constructor(positions, { height = .028 } = {}) {
    const n = positions.length, geo = new THREE.InstancedBufferGeometry(), wick = new Float32Array(n * 4), box = new THREE.Box3();
    positions.forEach((p, i) => { wick.set([p.x, p.y, p.z, (i * .618034 + .17) % 1], i * 4); box.expandByPoint(p); });
    geo.setAttribute('position', new THREE.Float32BufferAttribute(QUAD, 3));
    geo.setAttribute('wick', new THREE.InstancedBufferAttribute(wick, 4));
    geo.setIndex([0, 1, 2, 0, 2, 3]);
    geo.instanceCount = n;
    geo.boundingSphere = box.getBoundingSphere(new THREE.Sphere()); geo.boundingSphere.radius += height * 4;
    this.time = 11; this.light = 1;
    this.group = new THREE.Group(); this.group.name = 'candles';
    this.flames = new THREE.Mesh(geo, glowing(CANDLE_VERTEX, CANDLE_FRAGMENT, { uTime: { value: this.time }, uTall: { value: height }, uPart: this.part = { value: new THREE.Vector2(0, 1e6) }, uNoise: { value: noise() } }));
    this.flames.renderOrder = 12;
    this.group.add(this.flames);
  }

  update(dt) {
    this.time += clamp(dt, 0, .1);
    this.flames.material.uniforms.uTime.value = this.time % AGE;
    this.light = 1 + .035 * wander(this.time * .5, 31) + .025 * wander(this.time * 2.3, 32) + .015 * wander(this.time * 7, 33);
  }

  dispose() { this.flames.geometry.dispose(); this.flames.material.dispose(); this.group.removeFromParent(); }
}
