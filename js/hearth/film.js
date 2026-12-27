// How bright the fireside room is taken, and how the film answers: for the room's last step (deck3d.js) and for what has to know it
// beforehand, the flames.

// exposure times white balance
export const EXPOSURE = 3.5;
export const SEEN = [EXPOSURE * .95, EXPOSURE, EXPOSURE * 1.17];

// The curve of the film: deep but open shadows, a straight middle, a long shoulder. Most of it runs by channel, as in a film's
// layers, so that a flame's core burns out to yellow; the rest by the strongest one, so that lit things keep their colour.
// unfilm: what must be there for the screen to show y.
export const CURVE = `
  vec3 layer(vec3 x) { return clamp(x * (2.35 * x + .06) / (x * (2.25 * x + .62) + .11), 0., 1.); }
  vec3 film(vec3 c) { float p = max(c.r, max(c.g, c.b)); return layer(c) * .7 + c / max(p, 1e-5) * layer(vec3(p)).r * .3; }
  vec3 unfilm(vec3 y) { y = clamp(y, 0., .985); vec3 a = 2.25 * y - 2.35, b = .62 * y - .06; return (-b - sqrt(max(b * b - .44 * a * y, 0.))) / (2. * a); }`;
