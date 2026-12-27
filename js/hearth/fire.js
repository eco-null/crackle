// The living fire of the fireside room: flames, sparks, embers and candles. Metres, y up, the origin in the middle of
// the firebox floor, +z out into the room.
//
// Every tongue of flame is a small two-dimensional gas simulation of its own, and all of them share one set of textures
// side by side. What is simulated is what a log fire is: wood gas that leaves the log cold, rises because it burns, and
// glows only where it is still rich enough to carry soot. Two numbers travel with the gas, how much of it is fuel and how
// long ago it left the wood. The edge of a flame is a steep function of the first, so it stays sharp although the grid is
// coarse; blue root, white body and orange tip follow from the second.
//
// The result is filmed: light is gathered along the way the gas moved while a shutter was open and then clipped channel
// by channel like on a sensor. That is where the look of a flame comes from (the gas has one colour, a deep orange; the
// yellow and the white are red and green running full). Linear radiance out, 1 = a white wall in the room.
//
// A flame that has been through one camera must not go through a second: exposed again it turns to salmon and milk. So what the
// page does to the room's light on its way to the screen (SEEN) is taken back here beforehand.

import * as THREE from 'three';

// exposure times white balance, as in deck3d's backdrop
export const SEEN = [2.6 * .95, 2.6, 2.6 * 1.17];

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

// ---------- the fire's plan ----------
// One entry per tongue, the ones a smaller grid can do without last. x, y, z: where its card stands (the foot is a little
// below the gas); w: metres across, twice that high; at: its burners along the log as [offset, half width, strength];
// moods: how much it waxes and wanes as a whole; lean: how far the draught carries the top toward the chimney; belly: how far
// the card swings out to pass in front of a log.
const PLAN = [
  { x: -.085, y: .125, z: -.052, w: .38, at: [[-.085, .034, .92], [.000, .046, 1.06], [.088, .034, .90]], lean: .05, belly: 0, moods: .28 },
  { x: .110, y: .125, z: -.048, w: .38, at: [[-.080, .030, .84], [.004, .042, .96], [.084, .032, .86]], lean: .05, belly: 0, moods: .30 },
  { x: -.225, y: .120, z: -.040, w: .30, at: [[-.050, .018, .62], [.006, .026, .78], [.062, .022, .70]], lean: .05, belly: 0, moods: .42 },
  { x: .235, y: .110, z: .010, w: .30, at: [[-.060, .020, .64], [-.004, .024, .78], [.048, .016, .58]], lean: .04, belly: 0, moods: .42 },
  { x: -.020, y: .088, z: .158, w: .26, at: [[-.088, .0125, .47], [-.034, .0080, .33], [.081, .0105, .43]], lean: .05, belly: .036, moods: .85 },
  { x: .010, y: .135, z: .056, w: .30, at: [[-.074, .022, .66], [.000, .030, .82], [.070, .022, .64]], lean: .05, belly: 0, moods: .42 },
  { x: .020, y: .140, z: -.112, w: .44, at: [[-.120, .034, .80], [.004, .044, .90], [.118, .034, .78]], lean: .04, belly: 0, moods: .34 },
];
const BURNERS = 3;

// The logs those stand among (tools/hearth/hearthside.py, FIRE_POSE), each as a line and a thickness. A flame is a flat picture and
// would end on round wood in a ruled line; near the wood it thins out instead, as a real one does where it has only just caught.
const LOGS = [
  [-.298, .149, -.097, .211, .142, -.111, .057], [-.257, .233, .172, .046, .247, -.142, .058], [-.277, .150, .004, .131, .144, .012, .052],
  [-.231, .144, .093, .246, .144, .089, .070], [-.150, .337, -.016, .233, .174, .176, .040], [-.003, .327, -.020, .271, .109, -.015, .048],
];

// cells: across one tongue, twice that up; gas: how much finer the gas is than its motion; film: than that
const GRID = {
  high: { tongues: 7, cells: 64, gas: 3, film: 1, relax: 10, taps: 6 },
  balanced: { tongues: 6, cells: 48, gas: 3, film: 1, relax: 8, taps: 5 },
  low: { tongues: 5, cells: 36, gas: 2, film: 1.25, relax: 8, taps: 4 },
};
const STEP = 1 / 60;                                                 // the simulation's own clock; the film pass fills in the rest of a frame
const AGE = 1000;                                                    // seconds after which the shaders' clock starts over: every rate below is a multiple of 1 / AGE tiles a second, so nobody
                                                                     // notices, and after an evening of music the numbers are as fine as at the start
const PACE = .8;                                                     // an evening fire, not a furnace: the gas lives this much slower than the clock

// ---------- shaders ----------
const PASS_VERTEX = `
  precision highp float;
  in vec3 position; in vec2 uv; in vec4 tile;                        // tile: which one, metres across, its seed, its share of the row
  out vec2 vUv, vAt; flat out vec4 vTile;
  void main() { vUv = position.xy * .5 + .5; vAt = uv; vTile = tile; gl_Position = vec4( position.xy, 0., 1. ); }`;

// at(): a place in this tongue (0..1) as a place in the shared texture, kept half a cell inside so that no neighbour shows
const PASS_HEAD = `
  precision highp float; precision highp int; precision highp sampler2D;
  in vec2 vUv, vAt; flat in vec4 vTile;
  layout( location = 0 ) out vec4 outColor;
  uniform vec2 uCells;
  uniform float uDt, uTime;
  vec2 at( vec2 p ) { vec2 h = .5 / uCells; p = clamp( p, h, 1. - h ); return vec2( ( vTile.x + p.x ) * vTile.w, p.y ); }
  vec2 size() { return vec2( vTile.y, vTile.y * 2. ); }
  bool rim() { vec2 c = vAt * uCells; return c.x < 1. || c.y < 1. || c.x > uCells.x - 1. || c.y > uCells.y - 1.; }
`;

// gas: r = how much of it is wood gas, g = that times its age in seconds (so that both mix the way gas does)
const GAS = `
  const float LEAN = .22;                                            // as much fuel as the air can burn: the flame sheet sits here
  float heat( vec2 gas ) {
    float hot = gas.x < LEAN ? gas.x / LEAN : 1. - .42 * ( gas.x - LEAN ) / ( 1. - LEAN );
    return hot * exp( - 1.6 * gas.y / max( gas.x, .02 ) );
  }`;

const MOVE = `${PASS_HEAD}${GAS}
  uniform sampler2D uFlow, uGas, uNoise;
  uniform vec2 uWind;
  uniform float uLift, uStir;
  void main() {
    if ( rim() ) { vec2 in1 = clamp( vAt, 1.5 / uCells, 1. - 1.5 / uCells ); outColor = vec4( texture( uFlow, at( in1 ) ).xy, 0., 1. ); return; }
    vec2 v0 = texture( uFlow, vUv ).xy;
    vec2 v1 = texture( uFlow, at( vAt - .5 * uDt * v0 / size() ) ).xy;
    vec2 v = texture( uFlow, at( vAt - uDt * v1 / size() ) ).xy;
    vec2 gas = texture( uGas, vUv ).xy, here = vAt * size();
    float hot = heat( gas );
    v.y += uLift * hot * uDt;
    // the room's air is never still, and three dimensions of it fold what two would leave smooth
    vec2 n = texture( uNoise, ( here + vTile.zz * vec2( .37, .71 ) ) / .42 - vec2( 0., 1.31 * uTime ) ).xy
           + .6 * texture( uNoise, ( here + vTile.zz * 1.7 ) / .19 - vec2( 0., 5.79 * uTime ) ).yx - .8 * 1.004;
    v += n * uStir * uDt * ( .25 + hot ) * smoothstep( .0, .12, vAt.y );
    v.x += ( uWind.x * ( .3 + 1.4 * vAt.y ) - v.x ) * uDt * .9 * ( 1. - .7 * hot );
    v *= 1. - uDt * mix( 2.2, .25, clamp( hot * 2., 0., 1. ) );       // still air slows what is not burning
    v.y *= 1. - .5 * smoothstep( .9, 1., vAt.y );
    outColor = vec4( v, 0., 1. );
  }`;

// How much more leaves a cell than enters it, and the spin. Gas that rises faster and faster is stretched thin; in a plane
// all of that comes off its width, in the round only half does, the rest closes in from front and back. ROUND: a bit of both.
const MEASURE = `${PASS_HEAD}${GAS}
  uniform sampler2D uFlow, uGas;
  uniform float uSwell;
  const float ROUND = .40;
  void main() {
    if ( rim() ) { outColor = vec4( 0. ); return; }
    ivec2 c = ivec2( gl_FragCoord.xy );
    vec2 l = texelFetch( uFlow, c - ivec2( 1, 0 ), 0 ).xy, r = texelFetch( uFlow, c + ivec2( 1, 0 ), 0 ).xy;
    vec2 b = texelFetch( uFlow, c - ivec2( 0, 1 ), 0 ).xy, t = texelFetch( uFlow, c + ivec2( 0, 1 ), 0 ).xy;
    vec2 gas = texture( uGas, vUv ).xy;
    float hot = heat( gas ), cell = vTile.y / uCells.x, young = exp( - 9. * gas.y / max( gas.x, .02 ) );
    float swell = uSwell * young * smoothstep( 0., LEAN, gas.x ) * cell;             // burning gas takes more room
    float d = .5 * ( r.x - l.x + ( t.y - b.y ) * ( 1. - ROUND * min( 1., hot * 2. ) ) ) - swell;
    outColor = vec4( d, .5 * ( r.y - l.y - t.x + b.x ), 0., 1. );
  }`;

const RELAX = `${PASS_HEAD}
  uniform sampler2D uPress, uSpin;
  void main() {
    if ( rim() ) { outColor = vec4( 0. ); return; }                  // open on all sides, so the neighbours' rims read as open air too
    ivec2 c = ivec2( gl_FragCoord.xy );
    float p = texelFetch( uPress, c - ivec2( 1, 0 ), 0 ).x + texelFetch( uPress, c + ivec2( 1, 0 ), 0 ).x
            + texelFetch( uPress, c - ivec2( 0, 1 ), 0 ).x + texelFetch( uPress, c + ivec2( 0, 1 ), 0 ).x;
    outColor = vec4( .25 * ( p - texelFetch( uSpin, c, 0 ).x ), 0., 0., 1. );
  }`;

const SETTLE = `${PASS_HEAD}
  uniform sampler2D uFlow, uPress, uSpin;
  uniform float uCurl;
  void main() {
    ivec2 c = ivec2( gl_FragCoord.xy );
    vec2 v = texelFetch( uFlow, c, 0 ).xy;
    if ( rim() ) { outColor = vec4( v, 0., 1. ); return; }
    ivec2 x = ivec2( 1, 0 ), y = ivec2( 0, 1 );
    v -= .5 * vec2( texelFetch( uPress, c + x, 0 ).x - texelFetch( uPress, c - x, 0 ).x, texelFetch( uPress, c + y, 0 ).x - texelFetch( uPress, c - y, 0 ).x );
    // the grid rubs small eddies out; a little push round each of them gives that back
    vec2 g = vec2( abs( texelFetch( uSpin, c + x, 0 ).y ) - abs( texelFetch( uSpin, c - x, 0 ).y ), abs( texelFetch( uSpin, c + y, 0 ).y ) - abs( texelFetch( uSpin, c - y, 0 ).y ) );
    g /= length( g ) + 1e-4;
    v += uCurl * texelFetch( uSpin, c, 0 ).y * vec2( g.y, - g.x );
    outColor = vec4( clamp( v, -4., 4. ), 0., 1. );
  }`;

const BURN = `${PASS_HEAD}
  uniform sampler2D uFlow, uGas, uNoise;
  uniform vec4 uBurner[ COUNT ];
  uniform float uFeed, uThin, uTear;
  // Catmull-Rom in five reads: a plain one blurs a flame into a cloud within ten steps
  vec2 sharp( vec2 p ) {
    vec2 q = p * uCells - .5, i = floor( q ), f = q - i;
    vec2 w0 = f * ( -.5 + f * ( 1. - .5 * f ) ), w1 = 1. + f * f * ( -2.5 + 1.5 * f ), w2 = f * ( .5 + f * ( 2. - 1.5 * f ) ), w3 = f * f * ( -.5 + .5 * f );
    vec2 w = w1 + w2, m = ( i + .5 + w2 / w ) / uCells, a = ( i - .5 ) / uCells, b = ( i + 2.5 ) / uCells;
    vec2 mid = texture( uGas, at( m ) ).xy, l = texture( uGas, at( vec2( a.x, m.y ) ) ).xy, r = texture( uGas, at( vec2( b.x, m.y ) ) ).xy;
    vec2 d = texture( uGas, at( vec2( m.x, a.y ) ) ).xy, u = texture( uGas, at( vec2( m.x, b.y ) ) ).xy;
    vec2 s = mid * w.x * w.y + l * w0.x * w.y + r * w3.x * w.y + d * w.x * w0.y + u * w.x * w3.y;
    s /= w.x * w.y + ( w0.x + w3.x ) * w.y + ( w0.y + w3.y ) * w.x;
    return clamp( s, min( mid, min( min( l, r ), min( d, u ) ) ), max( mid, max( max( l, r ), max( d, u ) ) ) );
  }
  void main() {
    if ( rim() ) { outColor = vec4( 0. ); return; }
    vec2 v0 = texture( uFlow, vUv ).xy;
    vec2 v1 = texture( uFlow, at( vAt - .5 * uDt * v0 / size() ) ).xy;
    vec2 from = vAt - uDt * v1 / size(), here0 = vAt * size();
    if ( from.y * vTile.y * 2. > .06 && texture( uGas, at( from ) ).x < 1e-3 ) { outColor = vec4( 0. ); return; }         // most of a tile is plain air
    vec2 gas = sharp( from );
    gas.y += gas.x * uDt;
    // air folds in from in front and behind as well, in tatters that rise with the gas: they fork a flame and tear its tip off
    float air = texture( uNoise, vec2( here0.x / .115 + vTile.z, here0.y / .42 - 2.5 * uTime + vTile.z * 2. ) ).z + .6 * texture( uNoise, vec2( here0.x / .06 - vTile.z, here0.y / .26 - 5. * uTime ) ).w - .8;
    gas *= exp( - uThin * uDt * ( 1. + uTear * air * smoothstep( .10, .38, vAt.y ) ) * smoothstep( 0., .1, vAt.y ) );
    gas.x = max( 0., gas.x - .10 * uDt );
    vec2 here = vec2( vAt.x - .5, vAt.y ) * size();
    // Gas takes fuel for as long as its way led past a burner, summed over the way itself: asked only where it is when the clock
    // ticks, fast gas leaves the wood in beads.
    vec2 start = ( from - vec2( .5, 0. ) ) * size(), way = here - start;
    if ( start.y < .06 ) {
      int first = int( vTile.x + .5 ) * ${BURNERS};
      // the wood lets its gas go in patches that come and go, not in a line
      float patch0 = texture( uNoise, vec2( here.x / .11 + vTile.z, uTime * .43 + vTile.z * 3. ) ).z + texture( uNoise, vec2( here.x / .047 - vTile.z, uTime * 1.1 ) ).w - 1.;
      for ( int i = 0; i < ${BURNERS}; i ++ ) {
        vec4 b = uBurner[ first + i ];
        float x = ( start.x + way.x * clamp( ( b.y - start.y ) / max( way.y, 1e-4 ), 0., 1. ) - b.x ) / b.z;
        float t0 = tanh( clamp( ( start.y - b.y ) / .0095, -9., 9. ) ), t1 = tanh( clamp( ( here.y - b.y ) / .0095, -9., 9. ) );
        float stay = abs( way.y ) > 2e-4 ? .0095 * ( t1 - t0 ) / way.y : 1. - t0 * t0;                    // the share of the step it spent there
        float s = max( 0., b.w * ( 1. + 1.1 * patch0 ) - .12 ) * exp( - x * x ) * stay;
        gas = mix( vec2( 1., 0. ), gas, exp( - s * uFeed * uDt ) );
      }
    }
    outColor = vec4( max( gas, 0. ), 0., 1. );
  }`;

// Each channel of a sensor fills up on its own, red first: that is what turns the one deep orange of glowing soot into yellow
// and white. What is over is kept as brightness, for the bloom and the tone curve, but only from yellow on: a tone curve pales
// whatever is brighter than white, and an orange that has gone pale is no flame. The surplus is a little warmer than the picture,
// because it is what glare is made of.
const SENSOR = `
  uniform vec3 uSeen;
  vec3 sensor( vec3 c ) {
    float e = max( c.r, c.b ), e3 = e * e * e;
    c = ( 1. - exp( - c ) ) * ( 1. + 10. * e3 / ( e3 + 3400. ) * vec3( .6, .52, .44 ) );
    return max( mix( vec3( dot( c, vec3( .2126, .7152, .0722 ) ) ), c, 1.11 ), 0. ) / uSeen;          // the page takes a tenth of the colour out
  }`;

const FILM = `${PASS_HEAD}${GAS}${SENSOR}
  uniform sampler2D uFlow, uGas;
  uniform float uLate, uShutter, uGain;
  // light a sight line gathers in the soot: the rich gas inside the sheet, thicker toward the middle, hot while it is young
  vec3 glow( vec2 p ) {
    vec2 gas = texture( uGas, at( p ) ).xy;
    float age = gas.y / max( gas.x, .02 );
    float deep = max( 0., gas.x - LEAN ) / ( 1. - LEAN );
    float soot = smoothstep( .015, .085, age );
    float T = 2060. - 1300. * age - 280. * exp( - deep * 12. );
    float power = exp( 13.2 - 25500. / max( T, 900. ) );             // Wien, at the red end, 1 at 1930 K
    // the inside of a young flame is gas that has met no air yet: clear, so that one sees the sheet round it and what is behind
    float clear = smoothstep( .30, .95, deep ) * ( 1. - smoothstep( .08, .30, age ) );
    float body = ( 1. - exp( - 9. * deep ) ) * soot * ( 1. - .72 * clear );
    float t = clamp( ( T - 1500. ) / 700., 0., 1. );
    vec3 c = vec3( 1., .144 + .036 * t, .001 + .055 * t * t * t * t * t ) * body * power;
    // where the gas has only just caught there is no soot yet: a thin blue skin
    float skin = smoothstep( .5 * LEAN, LEAN, gas.x ) * ( 1. - smoothstep( LEAN, 2.2 * LEAN, gas.x ) ) * exp( - age * 40. ) * ( 1. - smoothstep( .06, .17, p.y ) );
    return c * uGain + vec3( .005, .017, .055 ) * skin;
  }
  void main() {
    vec2 v = texture( uFlow, vUv ).xy / size(), way = v * ( uLate + uShutter );
    if ( max( texture( uGas, vUv ).x, max( texture( uGas, at( vAt - way * .5 ) ).x, texture( uGas, at( vAt - way ) ).x ) ) < .4 * LEAN ) { outColor = vec4( 0. ); return; }
    vec3 sum = vec3( 0. );
    float off = fract( 52.9829189 * fract( dot( gl_FragCoord.xy, vec2( .06711056, .00583715 ) ) ) );      // every point samples other moments, or a thin lick shows as many thin licks
    for ( int i = 0; i < TAPS; i ++ ) sum += glow( vAt - v * ( uLate + uShutter * ( float( i ) + off ) / float( TAPS ) ) );
    vec2 edge = smoothstep( vec2( 0. ), vec2( .07, .02 ), vAt ) * smoothstep( vec2( 0. ), vec2( .07, .10 ), 1. - vAt );
    sum *= edge.x * edge.y / float( TAPS );
    outColor = vec4( sensor( sum ), .94 * ( 1. - exp( - sum.r ) ) );
  }`;

const CARD_VERTEX = `
  precision highp float;
  in vec3 position; in vec4 foot, bend;                              // foot: where it stands and metres across; bend: which one, lean, belly, its share of the row
  uniform mat4 modelMatrix, viewMatrix, projectionMatrix;
  uniform vec3 cameraPosition;
  out vec2 vUv; out vec3 vPlace;
  void main() {
    vec3 eye = ( inverse( modelMatrix ) * vec4( cameraPosition, 1. ) ).xyz;
    vec2 to = eye.xz - foot.xz; to /= max( length( to ), 1e-3 );
    float h = position.y, up = h * foot.w * 2.;
    vec3 p = foot.xyz + vec3( to.y, 0., - to.x ) * position.x * foot.w + vec3( 0., up, 0. );
    p.z += bend.z * sin( 3.14159 * clamp( up / ( foot.w * 1.5 ), 0., 1. ) ) - bend.y * h * h;
    p.xz -= to * ( position.x * position.x ) * foot.w * .35;         // a shallow bow, so that a card meets the wood in a curve
    vUv = vec2( ( bend.x + position.x + .5 ) * bend.w, h ); vPlace = p;
    gl_Position = projectionMatrix * viewMatrix * modelMatrix * vec4( p, 1. );
  }`;

const CARD_FRAGMENT = `
  precision highp float; precision highp sampler2D;
  in vec2 vUv; in vec3 vPlace;
  layout( location = 0 ) out vec4 outColor;
  uniform sampler2D uFilm; uniform vec2 uTexels; uniform vec4 uLogA[ LOGS ]; uniform vec3 uLogB[ LOGS ];
  void main() {
    // a cubic B-spline in four reads: up close a flame has no pixels
    vec2 q = vUv * uTexels - .5, i = floor( q ), f = q - i, f2 = f * f, f3 = f2 * f;
    vec2 w0 = ( 1. - f ) * ( 1. - f ) * ( 1. - f ) / 6., w1 = ( 4. - 6. * f2 + 3. * f3 ) / 6., w3 = f3 / 6., w2 = 1. - w0 - w1 - w3;
    vec2 g0 = w0 + w1, g1 = w2 + w3, a = ( i - .5 + w1 / g0 ) / uTexels, b = ( i + 1.5 + w3 / g1 ) / uTexels;
    outColor = ( texture( uFilm, a ) * g0.x + texture( uFilm, vec2( b.x, a.y ) ) * g1.x ) * g0.y
             + ( texture( uFilm, vec2( a.x, b.y ) ) * g0.x + texture( uFilm, b ) * g1.x ) * g1.y;
    if ( outColor.a < .001 ) return;
    float near = 1.;
    for ( int i = 0; i < LOGS; i ++ ) {
      vec3 to = vPlace - uLogA[ i ].xyz, way = uLogB[ i ];
      near = min( near, length( to - way * clamp( dot( to, way ) / dot( way, way ), 0., 1. ) ) - uLogA[ i ].w );
    }
    near = smoothstep( -.002, .022, near );
    outColor *= vec4( near, near * sqrt( near ), near * near * near, near );       // less soot is less light and a deeper orange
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
  in vec2 vAt; in float vHot, vShare; uniform vec3 uSeen; layout( location = 0 ) out vec4 outColor;
  void main() {
    float d = length( vec2( vAt.x, vAt.y * .35 ) );                  // close enough to a capsule for something this small
    float s = exp( - 3.2 * vAt.x * vAt.x ) * smoothstep( 1., .55, abs( vAt.x ) ) * smoothstep( 1.6, .4, d );
    outColor = vec4( vec3( 1., .16 + .30 * vHot, .02 + .12 * vHot * vHot ) * s * vHot * vHot * 16. * vShare / uSeen, 0. );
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
  in vec2 vAt; layout( location = 0 ) out vec4 outColor;
  uniform sampler2D uNoise; uniform float uTime, uLevel; uniform vec3 uSides, uSeen;
  void main() {
    float d = dot( vAt, vAt ), side = mix( uSides.y, vAt.x < 0. ? uSides.x : uSides.z, min( 1., abs( vAt.x ) * 1.6 ) ) * 3.;
    float wisp = texture( uNoise, vec2( vAt.x * .55, vAt.y * .30 - uTime * .16 ) ).z * texture( uNoise, vec2( vAt.x * .9 + .3, vAt.y * .42 - uTime * .23 ) ).w * 4.;
    float v = exp( - 4.2 * d ) * ( 1. - smoothstep( .6, 1., d ) ) * mix( .75 + .25 * wisp, wisp, smoothstep( -.1, .8, vAt.y ) * .8 );
    outColor = vec4( vec3( 1., .36, .075 ) * v * uLevel * mix( 1., side, .5 ) / uSeen, 0. );
  }`;

// Coals. The mask says where there is fire in them; how hot it is changes from place to place and slowly in time, as the
// draught finds another way through the bed. Brightness is far steeper than temperature, so a little air makes a coal flare.
// Stands on its own, for any fragment shader: p in metres from the middle of the firebox floor, time in seconds (it may start
// over every 1000). The noise repeats every 50 cells, and each drift is a multiple of .05 cells a second, so that nothing jumps then.
export const EMBER = `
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
    float T = 1235. + 290. * draught + 230. * coal + 120. * crawl + 170. * ( mask - .5 );
    float power = exp( 9.6 - 12600. / clamp( T, 850., 1650. ) ), t = clamp( ( T - 1000. ) / 600., 0., 1. );
    vec3 c = 1. - exp( - vec3( 1., .055 + .125 * t, .003 + .018 * t ) * power * mask );
    return c * ( 1. + 3. * power * mask / ( power * mask + 14. ) ) / vec3( ${SEEN.map((v) => v.toFixed(3)).join(', ')} );
  }`;

// A candle: a blue cup that hardly shows, a dark hollow round the wick, then the bright body with an edge that is soft on
// top and almost sharp at the shoulders. x and y in flame heights from the wick's tip.
const CANDLE_VERTEX = `
  precision highp float;
  in vec3 position; in vec4 wick;                                    // where, and its seed
  uniform mat4 modelMatrix, viewMatrix, projectionMatrix; uniform vec3 cameraPosition; uniform float uTime, uTall; uniform sampler2D uNoise;
  out vec2 vAt; out vec4 vLife;
  void main() {
    vec2 to = ( inverse( modelMatrix ) * vec4( cameraPosition, 1. ) ).xz - wick.xz; to /= max( length( to ), 1e-3 );
    // slow leaning, a quicker tremble that comes and goes, now and then a deeper bow when air passes
    vec4 a = textureLod( uNoise, vec2( uTime * .041 + wick.w, wick.w * 3.7 ), 0. ), b = textureLod( uNoise, vec2( uTime * .23 + wick.w * 2., wick.w * 1.3 ), 0. ), c = textureLod( uNoise, vec2( uTime * .013, wick.w * 5.1 ), 0. );
    float gust = smoothstep( .62, .80, c.z );
    vLife = vec4( ( a.z - .5 ) * .30 + ( b.w - .5 ) * ( .08 + .34 * gust ), 1. + ( a.w - .5 ) * .16 + ( b.z - .5 ) * ( .05 + .20 * gust ), 1. + ( b.w - .5 ) * ( .06 + .3 * gust ), wick.w );
    vAt = vec2( position.x * 5., position.y * 5. + .5 );
    gl_Position = projectionMatrix * viewMatrix * modelMatrix * vec4( wick.xyz + vec3( to.y * vAt.x, vAt.y, - to.x * vAt.x ) * uTall, 1. );
  }`;
const CANDLE_FRAGMENT = `
  precision highp float;${SENSOR}
  in vec2 vAt; in vec4 vLife; layout( location = 0 ) out vec4 outColor;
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
    c += vec3( .012, .042, .20 ) * cup / uSeen;
    vec2 h = vec2( vAt.x, vAt.y - .45 ); float d = dot( h, h );
    c += vec3( 1., .37, .075 ) * ( .10 * exp( - 5. * d ) + .030 * exp( - 1.3 * d ) ) * ( 1. - smoothstep( 3.2, 6., d ) ) * vLife.z / uSeen;
    outColor = vec4( c, 0. );
  }`;

// light on top of what is there
const glowing = (vertexShader, fragmentShader, uniforms) => new THREE.RawShaderMaterial({
  glslVersion: THREE.GLSL3, vertexShader, fragmentShader, uniforms, transparent: true, depthWrite: false, side: THREE.DoubleSide, toneMapped: false,
  blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendSrcAlpha: THREE.ZeroFactor, blendDstAlpha: THREE.OneFactor,
});
const QUAD = [-.5, -.5, 0, .5, -.5, 0, .5, .5, 0, -.5, .5, 0];

// ---------- the fire ----------
const SPARKS = 48;
export class Fire {
  constructor(renderer, { quality = 'high', plan = PLAN, logs = LOGS } = {}) {
    this.renderer = renderer; this.logs = logs;
    this.grid = typeof quality === 'object' ? { ...GRID.high, ...quality } : GRID[quality] || GRID.high;
    this.plan = plan.slice(0, this.grid.tongues);
    this.group = new THREE.Group();
    this.group.name = 'fire';
    this.light = { level: 1, weights: [1 / 3, 1 / 3, 1 / 3] };
    this.vigor = 1;                                                  // the bellows: .7 is a fire burning down, 1.2 one just fed
    this.time = 40; this.late = 0;
    this.burners = Array.from({ length: this.plan.length * BURNERS }, () => new THREE.Vector4(0, 0, .01, 0));
    this.clock = { uEmberTime: { value: this.time }, uEmberFrame: { value: new THREE.Matrix4() } };   // what the coals go by
    this.puff = new Float32Array(this.plan.length);
    this.share = new Float32Array(3);
    this.raw = 1; this.pop = 0; this.debt = 0; this.stale = true;
    this.chance = 1; this.nextSpark = 1.2; this.nextPop = 7;
    this.#buildPasses();
    this.#buildCards();
    this.#buildSparks();
    this.#buildHaze();
    // what this plan gives on average, so that the light wanders round 1
    let sum = 0;
    this.even = [0, 0, 0];
    for (let i = 0; i < 500; i++) { this.#burn(i * 1.37); sum += this.raw; for (let k = 0; k < 3; k++) this.even[k] += this.share[k]; }
    this.mean = sum / 500;
    for (let k = 0; k < 3; k++) this.even[k] = (this.even[k] / sum + .12) / 1.36;
    this.#burn(this.time); this.#shine(0);
  }

  #random() { return (lattice(this.chance++, 77) + 1) / 2; }

  #buildPasses() {
    const { cells, gas, film, taps } = this.grid, n = this.plan.length;
    const target = (size, format = THREE.RGFormat) => new THREE.WebGLRenderTarget(size.x * n, size.y, {
      type: THREE.HalfFloatType, format, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, depthBuffer: false, stencilBuffer: false, generateMipmaps: false });
    const flow = new THREE.Vector2(cells, cells * 2), fine = new THREE.Vector2(cells * gas, cells * gas * 2), shot = new THREE.Vector2(Math.round(cells * gas * film), Math.round(cells * gas * film * 2));
    this.flow = [target(flow), target(flow)];
    this.press = [target(flow, THREE.RedFormat), target(flow, THREE.RedFormat)];
    this.spin = target(flow);
    this.gas = [target(fine), target(fine)];
    this.film = target(shot, THREE.RGBAFormat);

    const quad = new THREE.BufferGeometry(), pos = [], uv = [], tile = [], index = [];
    this.plan.forEach((p, i) => {
      const a = -1 + 2 * i / n, b = -1 + 2 * (i + 1) / n;
      pos.push(a, -1, 0, b, -1, 0, b, 1, 0, a, 1, 0); uv.push(0, 0, 1, 0, 1, 1, 0, 1);
      for (let k = 0; k < 4; k++) tile.push(i, p.w, i * 1.618 + .3, 1 / n);
      index.push(i * 4, i * 4 + 1, i * 4 + 2, i * 4, i * 4 + 2, i * 4 + 3);
    });
    quad.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    quad.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
    quad.setAttribute('tile', new THREE.Float32BufferAttribute(tile, 4));
    quad.setIndex(index);

    this.seen = new THREE.Vector3(...SEEN);
    this.shared = { uSeen: { value: this.seen }, uDt: { value: STEP * PACE }, uTime: { value: 0 }, uNoise: { value: noise() }, uWind: { value: new THREE.Vector2() }, uBurner: { value: this.burners } };
    const pass = (fragmentShader, uCells, uniforms, defines = {}) => new THREE.RawShaderMaterial({
      glslVersion: THREE.GLSL3, vertexShader: PASS_VERTEX, fragmentShader, defines, depthTest: false, depthWrite: false, blending: THREE.NoBlending, toneMapped: false,
      uniforms: { ...this.shared, uCells: { value: uCells }, ...uniforms },
    });
    const map = () => ({ value: null });
    this.passes = {
      move: pass(MOVE, flow, { uFlow: map(), uGas: map(), uLift: { value: 9 }, uStir: { value: 9 } }),
      measure: pass(MEASURE, flow, { uFlow: map(), uGas: map(), uSwell: { value: 9 } }),
      relax: pass(RELAX, flow, { uPress: map(), uSpin: { value: this.spin.texture } }),
      settle: pass(SETTLE, flow, { uFlow: map(), uPress: map(), uSpin: { value: this.spin.texture }, uCurl: { value: .05 } }),
      burn: pass(BURN, fine, { uFlow: map(), uGas: map(), uFeed: { value: 42 }, uThin: { value: 4.6 }, uTear: { value: 2.5 } }, { COUNT: this.burners.length }),
      film: pass(FILM, shot, { uFlow: map(), uGas: map(), uLate: { value: 0 }, uShutter: { value: PACE / 200 }, uGain: { value: 25 } }, { TAPS: taps }),
    };
    this.quad = new THREE.Mesh(quad, this.passes.move);
    this.quad.frustumCulled = false;
    this.stage = new THREE.Scene(); this.stage.matrixAutoUpdate = false;
    this.stage.add(this.quad);
    this.eye = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    this.fresh = true;                                               // nothing has been drawn into the targets yet
  }

  #buildCards() {
    const n = this.plan.length, rows = 14, cols = 4, geo = new THREE.BufferGeometry(), pos = [], foot = [], bend = [], index = [];
    // from the back to the front, so that the nearer flame covers the farther one
    this.plan.map((p, i) => [p, i]).sort((a, b) => a[0].z - b[0].z).forEach(([p, i]) => {
      const first = pos.length / 3;
      for (let y = 0; y <= rows; y++) for (let x = 0; x <= cols; x++) {
        pos.push(x / cols - .5, y / rows, 0); foot.push(p.x, p.y, p.z, p.w); bend.push(i, p.lean, p.belly, 1 / n);
        if (x < cols && y < rows) { const k = first + y * (cols + 1) + x; index.push(k, k + 1, k + cols + 2, k, k + cols + 2, k + cols + 1); }
      }
    });
    geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    geo.setAttribute('foot', new THREE.Float32BufferAttribute(foot, 4));
    geo.setAttribute('bend', new THREE.Float32BufferAttribute(bend, 4));
    geo.setIndex(index);
    geo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, .38, 0), .55);
    this.cards = new THREE.Mesh(geo, glowing(CARD_VERTEX, CARD_FRAGMENT, { uFilm: { value: this.film.texture }, uTexels: { value: new THREE.Vector2(this.film.width, this.film.height) },
      uLogA: { value: this.logs.map(([x, y, z, , , , r]) => new THREE.Vector4(x, y, z, r)) }, uLogB: { value: this.logs.map(([x, y, z, u, v, w]) => new THREE.Vector3(u - x, v - y, w - z)) } }));
    this.cards.material.defines = { LOGS: this.logs.length };
    // One flame before another: two lights in one pixel fill a sensor to 1 - ( 1 - a )( 1 - b ), they do not add up. Added, two oranges turn pink.
    this.cards.material.blendDst = THREE.OneMinusSrcAlphaFactor;
    this.cards.renderOrder = 10;
    this.group.add(this.cards);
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
    this.sparks = new THREE.Mesh(geo, glowing(SPARK_VERTEX, SPARK_FRAGMENT, { uLines: { value: 800 }, uSeen: { value: this.seen } }));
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
    this.haze = new THREE.Mesh(geo, glowing(HAZE_VERTEX, HAZE_FRAGMENT, { uSeen: { value: this.seen }, uNoise: { value: noise() }, uTime: this.clock.uEmberTime, uLevel: { value: .05 }, uSides: { value: this.sides }, uPlace: { value: new THREE.Vector4(0, .35, -.10, .36) } }));
    this.haze.renderOrder = 9;
    this.group.add(this.haze);
  }

  #draw(material, target) {
    this.quad.material = material;
    this.renderer.setRenderTarget(target);
    this.renderer.render(this.stage, this.eye);
  }

  // How hard each burner blows at a moment, and with it how much light comes from where.
  #burn(t) {
    const B = this.burners, share = this.share;
    let raw = 0;
    share.fill(0);
    for (let i = 0, id = 0; i < this.plan.length; i++) {
      const p = this.plan[i], own = p.moods * (.62 * wander(t * .21, 100 + i) + .38 * wander(t * .55, 200 + i)), drift = p.w * .07 * wander(t * .17, 700 + i);
      for (let k = 0; k < BURNERS; k++, id++) {
        const at = p.at[k], v = Math.max(0, this.vigor * at[2] * (1.08 + 1.3 * own + (.36 + .8 * p.moods ** 3) * wander(t * .9, 300 + id) + .22 * wander(t * 3.1, 400 + id)) + this.puff[i]);
        B[id].set(at[0] + drift + .012 * wander(t * .5, 500 + id), .022, at[1] * (1 + .25 * wander(t * .8, 600 + id)), v);
        const light = Math.max(0, v - .1) * at[1], side = clamp((p.x + at[0]) / .2, -1, 1);
        raw += light; share[side < 0 ? 0 : 2] += light * Math.abs(side); share[1] += light * (1 - Math.abs(side));
      }
    }
    this.raw = raw;
  }

  // The gas needs a moment to climb and light up, so the light follows the burners a little late; on top of it the flutter
  // of the tips, which no burner knows of, and what a pop throws in.
  #shine(dt) {
    const L = this.light, w = L.weights, t = this.time, k = dt ? 1 - Math.exp(-dt / .11) : 1;
    this.slow = (this.slow || 1) + (this.raw / this.mean - (this.slow || 1)) * k;
    const flutter = (.075 * wander(t * 6.1, 21) + .045 * wander(t * 11.7, 22)) * (1 + .8 * wander(t * .4, 23));
    const off = (this.slow - 1) * .75 + flutter + this.pop;
    L.level = 1 + .25 * Math.tanh(off / .25);
    const all = this.raw * 1.36 + 1e-6, sides = this.share, floor = .12 * this.raw + 1e-6;                   // no third of a fire is ever dark
    for (let i = 0; i < 3; i++) w[i] += (Math.max(.08, 1.7 * (sides[i] + floor) / (all + 2e-6) - .7 * this.even[i]) - w[i]) * k;
    const sum = w[0] + w[1] + w[2];
    for (let i = 0; i < 3; i++) w[i] /= sum;
    this.pop *= Math.exp(-dt / .07);
    for (let i = 0; i < this.puff.length; i++) this.puff[i] *= Math.exp(-dt / .09);
  }

  #step(dt = STEP * PACE) {
    const { passes, flow, press, gas } = this;
    this.time += dt;
    this.shared.uDt.value = dt;
    this.shared.uTime.value = this.time % AGE;
    this.#burn(this.time);
    this.#shine(dt / PACE);
    this.shared.uWind.value.set(.16 * wander(this.time * .35, 1) + .08 * wander(this.time * 1.3, 2), 0);
    passes.move.uniforms.uFlow.value = flow[0].texture; passes.move.uniforms.uGas.value = gas[0].texture;
    this.#draw(passes.move, flow[1]);
    passes.measure.uniforms.uFlow.value = flow[1].texture; passes.measure.uniforms.uGas.value = gas[0].texture;
    this.#draw(passes.measure, this.spin);
    for (let i = 0; i < this.grid.relax; i++) {                      // it starts from the last step's pressure, which is nearly right
      passes.relax.uniforms.uPress.value = press[0].texture;
      this.#draw(passes.relax, press[1]);
      press.reverse();
    }
    passes.settle.uniforms.uFlow.value = flow[1].texture; passes.settle.uniforms.uPress.value = press[0].texture;
    this.#draw(passes.settle, flow[0]);
    passes.burn.uniforms.uFlow.value = flow[0].texture; passes.burn.uniforms.uGas.value = gas[0].texture;
    this.#draw(passes.burn, gas[1]);
    gas.reverse();
  }

  #run(steps, long = 0, first = 0) {
    const r = this.renderer, target = r.getRenderTarget(), face = r.getActiveCubeFace(), mip = r.getActiveMipmapLevel(), auto = r.autoClear, xr = r.xr.enabled;
    r.autoClear = false; r.xr.enabled = false;
    if (this.fresh) {
      this.fresh = false;
      for (const t of [...this.flow, ...this.press, ...this.gas, this.spin, this.film]) { r.setRenderTarget(t); r.clear(); }
    }
    for (let i = 0; i < first; i++) this.#step(long);
    for (let i = 0; i < steps; i++) this.#step();
    this.stale = false;
    const film = this.passes.film.uniforms;
    film.uFlow.value = this.flow[0].texture; film.uGas.value = this.gas[0].texture; film.uLate.value = this.late * PACE;
    this.#draw(this.passes.film, this.film);
    r.setRenderTarget(target, face, mip); r.autoClear = auto; r.xr.enabled = xr;
  }

  // One glowing splinter from the wood at x, z; force: how hard it was thrown.
  #spark(x, y, z, force) {
    const i = this.next, h = this.head.array, v = this.speed, a = this.#random() * 6.2832, out = .25 + this.#random() * .75;
    this.next = (i + 1) % SPARKS;
    h[i * 4] = x + (this.#random() - .5) * .03; h[i * 4 + 1] = y; h[i * 4 + 2] = z + (this.#random() - .5) * .03;
    v[i * 3] = Math.cos(a) * out * force * .55; v[i * 3 + 1] = (.5 + this.#random()) * force; v[i * 3 + 2] = Math.sin(a) * out * force * .35;
    this.life[i * 2] = this.life[i * 2 + 1] = .35 + this.#random() ** 2 * 1.5;
    this.tail.array[i * 4 + 3] = .0005 + this.#random() ** 3 * .0011;
    this.sparks.visible = true;
  }

  #fly(dt) {
    const h = this.head.array, b = this.tail.array, v = this.speed, life = this.life, t = this.time;
    let alive = false;
    for (let i = 0; i < SPARKS; i++) {
      const k = i * 4, j = i * 3;
      if (life[i * 2] <= 0) { h[k + 3] = 0; continue; }
      life[i * 2] -= dt;
      const x = h[k], y = h[k + 1], z = h[k + 2], in1 = Math.exp(-(x * x) / .06 - z * z / .03) * PACE, drag = 1 - Math.exp(-dt * 2.6);
      // carried by the hot gas inside, falling where there is none, and twisting: it is a flat flake, not a ball
      v[j] += (.5 * wander(t * 2.7, 900 + i) - .35 * x - v[j]) * drag + 3.2 * wander(t * 5.3, 960 + i) * dt;
      v[j + 1] += (1.55 * in1 - .25 - v[j + 1]) * drag;
      v[j + 2] += (.25 * wander(t * 2.9, 1020 + i) - .8 * (z + .05) - v[j + 2]) * drag + 1.6 * wander(t * 5.9, 1080 + i) * dt;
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
    const n = Math.floor(this.#random() * this.plan.length), p = this.plan[n], x = p.x + p.at[Math.floor(this.#random() * BURNERS)][0], y = p.y + .03 + this.#random() * .05;
    for (let i = 0; i < sparks; i++) this.#spark(x, y, p.z, force * (.5 + this.#random()));
    return n;
  }

  burst() {
    const n = this.#crackle(6 + Math.floor(this.#random() * 7), .9);
    this.pop = Math.min(.2, this.pop + .13); this.puff[n] = .35;     // the bubble of gas that burst the wood burns too
  }

  update(dt) {
    dt = clamp(dt, 0, .1);
    this.clock.uEmberTime.value = (this.clock.uEmberTime.value + dt) % AGE;
    this.late += dt;
    const steps = Math.min(3, Math.floor(this.late / STEP + 1e-6)), before = this.late;
    this.late = clamp(this.late - steps * STEP, 0, STEP);
    if (dt > 0) {
      if ((this.nextSpark -= dt) < 0) { this.#crackle(this.#random() < .3 ? 2 : 1, .55); this.nextSpark = .5 - Math.log(1 - this.#random() * .98) * 2.2; }
      if ((this.nextPop -= dt) < 0) { this.burst(); this.nextPop = 7 - Math.log(1 - this.#random() * .98) * 11; }
      if (this.sparks.visible) { this.#fly(dt); this.sparks.material.uniforms.uLines.value = this.renderer.getDrawingBufferSize(this.lines).y; }
    }
    if (this.debt) { const s = this.debt; this.debt = 0; this.warm(s); } else if (dt > 0 || this.stale || before >= STEP) this.#run(steps);
    this.clock.uEmberFrame.value.copy(this.group.matrixWorld).invert();
    this.haze.material.uniforms.uLevel.value = .05 * this.light.level;
    this.sides.fromArray(this.light.weights);
  }

  // Lets the fire burn a while before anyone looks: long steps, then a few short ones that put the detail back.
  warm(seconds = 2) {
    const long = STEP * PACE * 1.5, n = Math.ceil(seconds * PACE / long);
    this.#run(8, long, n);
  }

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

  // after a lost context: the textures come back empty, so it burns itself in again with the next frame
  reset() { this.fresh = this.stale = true; this.debt = 1.2; this.late = 0; }

  dispose() {
    for (const t of [...this.flow, ...this.press, ...this.gas, this.spin, this.film]) t.dispose();
    for (const m of Object.values(this.passes)) m.dispose();
    for (const o of [this.cards, this.sparks, this.haze]) { o.geometry.dispose(); o.material.dispose(); }
    this.quad.geometry.dispose();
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
    this.flames = new THREE.Mesh(geo, glowing(CANDLE_VERTEX, CANDLE_FRAGMENT, { uSeen: { value: new THREE.Vector3(...SEEN) }, uTime: { value: this.time }, uTall: { value: height }, uNoise: { value: noise() } }));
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
