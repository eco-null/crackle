// How bright the fireside room is taken, and how the film answers: for the room's last step (deck3d.js) and for what has to know it
// beforehand, the flames.

// exposure times white balance
export const EXPOSURE = 3.5;
export const SEEN = [EXPOSURE * .95, EXPOSURE, EXPOSURE * 1.17];

// The curve of the film: deep but open shadows, a straight middle, a long shoulder. Most of it runs by channel, as in a film's
// layers, so that a flame's core burns out to yellow; the rest by the strongest one, so that lit things keep their colour.
// unfilm: what must be there for the screen to show y; nearly, and without the last part, which is enough for a reflection. taken: exactly that, from the light in the room on
// (exposure, balance and colour strength, see SEEN and backdrop's look in deck3d.js), and what the screen can only show as white as bright as a lamp is.
export const CURVE = `
  vec3 layer(vec3 x) { return clamp(x * (2.35 * x + .06) / (x * (2.25 * x + .62) + .11), 0., 1.); }
  vec3 film(vec3 c) { float p = max(c.r, max(c.g, c.b)); return layer(c) * .7 + c / max(p, 1e-5) * layer(vec3(p)).r * .3; }
  vec3 unfilm(vec3 y) { y = clamp(y, 0., .985); vec3 a = 2.25 * y - 2.35, b = .62 * y - .06; return (-b - sqrt(max(b * b - .44 * a * y, 0.))) / (2. * a); }
  vec3 taken(vec3 y) {
    y = pow(mix(1.055 * pow(max(y, vec3(0.)), vec3(1. / 2.4)) - .055, y * 12.92, step(y, vec3(.0031308))), vec3(2.2));      // (the deck is written with the screen's own curve, the room with a plain 2.2: in the blacks they are a factor of three apart)
    vec3 c = unfilm(y); for (int i = 0; i < 3; i++) c *= pow((y + 1e-4) / (film(c) + 1e-4), vec3(.75));
    float l = dot(c, vec3(.2126, .7152, .0722)); c = max(l + (c - l) / .95, vec3(0.)) / vec3(${SEEN.map((x) => x.toFixed(4))}); return c * (1. + 3. * smoothstep(.93, 1., max(y.r, max(y.g, y.b))));
  }`;
