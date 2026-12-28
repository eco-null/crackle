// How to run it: flames.py compiles and runs this by itself (gcc -O3 -march=native -ffast-math -fopenmp -shared); see there.
//
// The gas of the log fire. Low Mach number, true density, metres and seconds. Cells 1..n with a ghost layer all round; u, v, w sit
// on a cell's left, front and lower face. x to the right, y into the chimney, z up.
//
// What travels with the gas: Z, how much of it came out of the wood (the flame sheet lies where that is just enough for the air), q, how many kelvin
// it has lost against burning without loss, and s, its soot. Everything else (temperature, density, thickness) follows from those.
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <omp.h>
#include <immintrin.h>
typedef float f; typedef long L;
#define EACH _Pragma("omp parallel for schedule(dynamic, 5)")
#define ALL _Pragma("omp parallel for schedule(static)")
#define SIMD _Pragma("omp simd")
#define A(n) (f *)aligned_alloc(64, ((n) * sizeof(f) / 64 + 1) * 64)
#define ROW(i0, i1) for (int k = 1; k <= nz; k++) for (int j = 1; j <= ny; j++) { L o = at(0, j, k); SIMD for (int i = i0; i <= i1; i++) { L c = o + i;
#define END } }

static int nx, ny, nz, sx, sy; static L N, SY, SZ; static f h;
static f *u, *v, *w, *Z, *q, *s, *T, *rho, *S, *P, *t0, *t1, *t2, *t3, *t4, *t5, *t6, *ax, *ay, *az, *phi, *bx, *by, *bz, *rhs;                // a?: how open a face is, b?: the same over the density
static f *wx, *wy, *wz; static unsigned char *busy;
static f ZST = .13f, TAD = 1980.f, TFUEL = 620.f, T0 = 300.f, G = 9.81f;
static f soot_form = 45.f, soot_burn = 420.f, soot_heat = 21000.f, K0 = 8.f, kgas = .35f, confine = 0.f, draught = .25f, visc = 1.f;
static inline L at(int i, int j, int k) { return i + (L)sx * (j + (L)sy * k); }
static inline f mn(f a, f b) { return a < b ? a : b; }
static inline f mx(f a, f b) { return a > b ? a : b; }
static inline f smooth(f a, f b, f x) { x = mn(1.f, mx(0.f, (x - a) / (b - a))); return x * x * (3.f - 2.f * x); }

// the temperature a mixture reaches when it burns and loses nothing: two straight lines with their corner rounded off; and how steep it is there
#define LINES f a = T0 + (TAD - T0) * z / ZST, b = TAD - (TAD - TFUEL) * (z - ZST) / (1.f - ZST), d = b - a, r = sqrtf(d * d + 8100.f)
static inline f burnt(f z) { LINES; return .5f * (a + b - r); }
static inline f slope(f z) { LINES; f da = (TAD - T0) / ZST, db = -(TAD - TFUEL) / (1.f - ZST); return .5f * (da + db - d * (db - da) / r); }
static inline f warm(L c) { return mn(2100.f, mx(290.f, burnt(Z[c]) - q[c])); }                   // what splits up again when it gets hotter than that is not followed
static inline f airy(f t) { t *= 1.f / 300.f; return 1.57e-5f * t * sqrtf(t) * (1.12f - .02f * t) * visc; }                      // how thick hot air is (kinematic), m2/s

void set(const char *n, f x) {
  struct { const char *n; f *p; } K[] = { { "zst", &ZST }, { "tad", &TAD }, { "tfuel", &TFUEL }, { "form", &soot_form }, { "burn", &soot_burn }, { "heat", &soot_heat }, { "k0", &K0 }, { "kgas", &kgas }, { "confine", &confine }, { "draught", &draught }, { "visc", &visc } };
  for (unsigned i = 0; i < sizeof K / sizeof *K; i++) if (!strcmp(n, K[i].n)) *K[i].p = x; }
f *field(const char *n) { switch (*n) { case 'u': return u; case 'v': return v; case 'w': return w; case 'Z': return Z; case 'q': return q; case 's': return s; case 'T': return T; case 'S': return S; case 'P': return P; case 'r': return rho; case 'p': return phi; } return 0; }

// ---------- pressure ----------
// Conjugate gradients, each step helped by one V-cycle over ever coarser grids: solids, open sides and the seven-fold jump of density are all just
// numbers on faces here.
#define LEVELS 5
static struct { int nx, ny, nz; L sx, sz, n; f *cx, *cy, *cz, *d, *x, *b, *r; } M[LEVELS]; static int levels; static f *pp, *pz, *pr, *pap;
#define MG(l) const int nx = M[l].nx, ny = M[l].ny, nz = M[l].nz; const L sy = M[l].sx, sz = M[l].sz; f *restrict cx = M[l].cx, *restrict cy = M[l].cy, *restrict cz = M[l].cz, *restrict d = M[l].d; (void)cx; (void)cy; (void)cz; (void)d;
#define MROW for (int k = 1; k <= nz; k++) for (int j = 1; j <= ny; j++) { L o = j * sy + k * sz; SIMD for (int i = 1; i <= nx; i++) { L c = o + i;
#define SUM(x) (cx[c] * x[c - 1] + cx[c + 1] * x[c + 1] + cy[c] * x[c - sy] + cy[c + sy] * x[c + sy] + cz[c] * x[c - sz] + cz[c + sz] * x[c + sz])
static void sweep(int l, int colour) { MG(l) f *x = M[l].x, *b = M[l].b;
  EACH for (int k = 1; k <= nz; k++) for (int j = 1; j <= ny; j++) { L o = j * sy + k * sz; int odd = (j + k + colour) & 1;
    _Pragma("GCC ivdep") for (int i = 1; i <= nx; i++) { L c = o + i; f y = (b[c] + SUM(x)) * d[c]; x[c] = ((i & 1) == odd) ? y : x[c]; } } }
static void coarsen(void) {
  for (int l = 0; l < levels; l++) { MG(l)
    EACH MROW f t = cx[c] + cx[c + 1] + cy[c] + cy[c + sy] + cz[c] + cz[c + sz]; d[c] = t > 1e-6f ? 1.f / t : 0.f; END
    if (l + 1 < levels) { const L SYc = M[l + 1].sx, SZc = M[l + 1].sz; f *X = M[l + 1].cx, *Y = M[l + 1].cy, *Zc = M[l + 1].cz; int Nx = M[l + 1].nx, Ny = M[l + 1].ny, Nz = M[l + 1].nz;
      EACH for (int k = 1; k <= Nz + 1; k++) for (int j = 1; j <= Ny + 1; j++) for (int i = 1; i <= Nx + 1; i++) { L C = i + j * SYc + k * SZc, c = (2 * i - 1) + (2 * j - 1) * sy + (2 * k - 1) * sz;
        if (j <= Ny && k <= Nz) X[C] = .5f * (cx[c] + cx[c + sy] + cx[c + sz] + cx[c + sy + sz]);
        if (i <= Nx && k <= Nz) Y[C] = .5f * (cy[c] + cy[c + 1] + cy[c + sz] + cy[c + 1 + sz]);
        if (i <= Nx && j <= Ny) Zc[C] = .5f * (cz[c] + cz[c + 1] + cz[c + sy] + cz[c + 1 + sy]); } } } }
static void cycle(int l) { MG(l) f *x = M[l].x, *b = M[l].b, *r = M[l].r; memset(x, 0, M[l].n * sizeof(f));
  if (l == levels - 1) { for (int n = 0; n < 12; n++) { sweep(l, 0); sweep(l, 1); } for (int n = 0; n < 12; n++) { sweep(l, 1); sweep(l, 0); } return; }
  sweep(l, 0); sweep(l, 1);
  EACH MROW r[c] = d[c] > 0.f ? b[c] + SUM(x) - x[c] / d[c] : 0.f; END
  const L SYc = M[l + 1].sx, SZc = M[l + 1].sz; f *B = M[l + 1].b, *X = M[l + 1].x; int Nx = M[l + 1].nx, Ny = M[l + 1].ny, Nz = M[l + 1].nz;
  EACH for (int k = 1; k <= Nz; k++) for (int j = 1; j <= Ny; j++) for (int i = 1; i <= Nx; i++) { L c = (2 * i - 1) + (2 * j - 1) * sy + (2 * k - 1) * sz; B[i + j * SYc + k * SZc] = r[c] + r[c + 1] + r[c + sy] + r[c + 1 + sy] + r[c + sz] + r[c + 1 + sz] + r[c + sy + sz] + r[c + 1 + sy + sz]; }
  cycle(l + 1);
  EACH for (int k = 1; k <= nz; k++) for (int j = 1; j <= ny; j++) { L o = j * sy + k * sz, O = ((j + 1) / 2) * SYc + ((k + 1) / 2) * SZc; for (int i = 1; i <= nx; i++) if (d[o + i] > 0.f) x[o + i] += X[O + (i + 1) / 2]; }
  sweep(l, 1); sweep(l, 0); }
static double dot(const f *a, const f *b) { double t = 0;
#pragma omp parallel for reduction(+ : t) schedule(static)
  for (int k = 1; k <= nz; k++) { double z = 0; for (int j = 1; j <= ny; j++) { L o = at(0, j, k); f y = 0; _Pragma("omp simd reduction(+ : y)") for (int i = 1; i <= nx; i++) y += a[o + i] * b[o + i]; z += y; } t += z; }
  return t; }
static int solve(f *x, const f *b, int most, f enough, f *left) { MG(0)
  EACH MROW pr[c] = d[c] > 0.f ? b[c] + SUM(x) - x[c] / d[c] : 0.f; END
  double all = dot(b, b) + 1e-20, rz = 0, e = dot(pr, pr); int n = 0;
  for (; n < most && e > enough * enough * all; n++) {
    memcpy(M[0].b, pr, N * sizeof(f)); cycle(0); f *z = M[0].x; double was = rz; rz = dot(pr, z); f beta = n ? (f)(rz / was) : 0.f;
    EACH MROW pp[c] = z[c] + beta * pp[c]; END
    EACH MROW pap[c] = d[c] > 0.f ? pp[c] / d[c] - SUM(pp) : 0.f; END
    f a = (f)(rz / dot(pp, pap));
    EACH MROW x[c] += a * pp[c]; pr[c] -= a * pap[c]; END
    e = dot(pr, pr); }
  *left = (f)sqrt(e / all); return n; }

// ---------- setting up ----------
// solid: distance to the nearest solid at the cells' corners (nx+1 by ny+1 by nz+1, x fastest), negative inside. front: how many cells of the front lie
// below the lintel, side: how many of the sides lie before the firebox's cheeks: only there, and at the top, is the box open
void init(int a, int b, int c, f cell, const f *solid, int front, int side) {
  nx = a; ny = b; nz = c; h = cell; sx = nx + 2; sy = ny + 2; SY = sx; SZ = (L)sx * sy; N = SZ * (nz + 2);
  f **all[] = { &u, &v, &w, &Z, &q, &s, &T, &rho, &S, &P, &t0, &t1, &t2, &t3, &t4, &ax, &ay, &az, &phi, &rhs, &pp, &pz, &pr, &pap, &t5, &t6, &wx, &wy, &wz }; for (unsigned i = 0; i < sizeof all / sizeof *all; i++) { *all[i] = A(N); memset(*all[i], 0, N * sizeof(f)); }
  L X = nx + 1, Y = (L)(nx + 1) * (ny + 1);
#define C(i, j, k) solid[(i) + (j) * X + (k) * Y]
#define OPEN(a, m) { f y = mn(1.f, mx(0.f, .5f + (m) / h * .9f)); a[o] = y < .06f ? 0.f : y; }
  for (int k = 0; k <= nz; k++) for (int j = 0; j <= ny; j++) for (int i = 0; i <= nx; i++) { L o = at(i + 1, j + 1, k + 1);
    if (j < ny && k < nz) OPEN(ax, .25f * (C(i, j, k) + C(i, j + 1, k) + C(i, j, k + 1) + C(i, j + 1, k + 1)))
    if (i < nx && k < nz) OPEN(ay, .25f * (C(i, j, k) + C(i + 1, j, k) + C(i, j, k + 1) + C(i + 1, j, k + 1)))
    if (i < nx && j < ny) OPEN(az, .25f * (C(i, j, k) + C(i + 1, j, k) + C(i, j + 1, k) + C(i + 1, j + 1, k)))
    if (i < nx && j < ny && k < nz) phi[o] = .125f * (C(i, j, k) + C(i + 1, j, k) + C(i, j + 1, k) + C(i + 1, j + 1, k) + C(i, j, k + 1) + C(i + 1, j, k + 1) + C(i, j + 1, k + 1) + C(i + 1, j + 1, k + 1)); }
  for (int j = 1; j <= ny; j++) for (int i = 1; i <= nx; i++) az[at(i, j, 1)] = 0.f;
  for (int k = 1; k <= nz; k++) for (int i = 1; i <= nx; i++) { ay[at(i, ny + 1, k)] = 0.f; if (k > front) ay[at(i, 1, k)] = 0.f; }
  for (int k = 1; k <= nz; k++) for (int j = 1; j <= ny; j++) if (j > side || k > front) ax[at(1, j, k)] = ax[at(nx + 1, j, k)] = 0.f;
  for (int l = 0, x = nx, y = ny, z = nz; l < LEVELS; l++) { M[l].nx = x; M[l].ny = y; M[l].nz = z; M[l].sx = x + 2; M[l].sz = (L)(x + 2) * (y + 2); M[l].n = M[l].sz * (z + 2); f **m[] = { &M[l].cx, &M[l].cy, &M[l].cz, &M[l].d, &M[l].x, &M[l].b, &M[l].r }; for (int i = 0; i < 7; i++) { *m[i] = A(M[l].n); memset(*m[i], 0, M[l].n * sizeof(f)); }
    levels = l + 1; if (x % 2 || y % 2 || z % 2 || x < 12) break; x /= 2; y /= 2; z /= 2; }
  busy = calloc(sy * (nz + 2), 1); bx = M[0].cx; by = M[0].cy; bz = M[0].cz;
  ALL for (L i = 0; i < N; i++) { T[i] = T0; rho[i] = 1.177f; } }

// ---------- moving ----------
#define CELL x = mn(nx + .999f, mx(0.f, x)); y = mn(ny + .999f, mx(0.f, y)); z = mn(nz + .999f, mx(0.f, z)); int i = (int)x, j = (int)y, k = (int)z, c = i + sx * (j + sy * k), Y = sx, W = sx * sy; x -= i; y -= j; z -= k; \
  f a0 = a[c], a1 = a[c + 1], a2 = a[c + Y], a3 = a[c + Y + 1], a4 = a[c + W], a5 = a[c + W + 1], a6 = a[c + W + Y], a7 = a[c + W + Y + 1];
static inline f look(const f *restrict a, f x, f y, f z) {                                  // x, y, z in cells, as an index
  CELL a0 += x * (a1 - a0); a2 += x * (a3 - a2); a4 += x * (a5 - a4); a6 += x * (a7 - a6); a0 += y * (a2 - a0); a4 += y * (a6 - a4); return a0 + z * (a4 - a0); }
static inline f within(const f *restrict a, f x, f y, f z, f t) {                           // t, but not beyond what lies round that place
  CELL return mn(mx(mx(mx(a0, a1), mx(a2, a3)), mx(mx(a4, a5), mx(a6, a7))), mx(mn(mn(mn(a0, a1), mn(a2, a3)), mn(mn(a4, a5), mn(a6, a7))), t)); }
// where the gas at (x, y, z) was dt ago (r = dt / h; negative: where it will be), by the midpoint
#define BACK(X, Y, W, x, y, z, r) f X, Y, W; { f a_ = x - .5f * (r) * look(u, x + .5f, y, z), b_ = y - .5f * (r) * look(v, x, y + .5f, z), c_ = z - .5f * (r) * look(w, x, y, z + .5f); f d_ = look(u, a_ + .5f, b_, c_), e_ = look(v, a_, b_ + .5f, c_), g_ = look(w, a_, b_, c_ + .5f); X = x - (r) * d_; Y = y - (r) * e_; W = z - (r) * g_; }
static void ghosts(f *a) {                                                                  // nothing comes in from outside; the back and the floor are walls
  EACH for (int k = 0; k <= nz + 1; k++) { for (int j = 0; j <= ny + 1; j++) a[at(0, j, k)] = a[at(nx + 1, j, k)] = 0.f; for (int i = 0; i <= nx + 1; i++) { a[at(i, 0, k)] = 0.f; a[at(i, ny + 1, k)] = a[at(i, ny, k)]; } }
  memcpy(a + at(0, 0, nz + 1), a + at(0, 0, nz), SZ * sizeof(f)); memcpy(a, a + at(0, 0, 1), SZ * sizeof(f)); }
static void rims(void) {                                                                   // the velocity's: the air outside stands still until it is drawn in
  EACH for (int k = 0; k <= nz + 1; k++) { for (int j = 0; j <= ny + 1; j++) { L a = at(0, j, k), b = at(nx + 1, j, k); u[a] = v[a] = w[a] = v[b] = w[b] = 0.f; }
    for (int i = 0; i <= nx + 1; i++) { L a = at(i, 0, k), b = at(i, ny + 1, k); u[a] = v[a] = w[a] = 0.f; u[b] = u[b - SY]; w[b] = w[b - SY]; } }
  for (L o = 0; o < SZ; o++) { L t = at(0, 0, nz + 1) + o; u[t] = u[t - SZ]; v[t] = v[t - SZ]; u[o] = v[o] = w[o] = 0.f; } }

// MacCormack: there and back again, and half of what went missing on the way is given back; never beyond what was there to start with. All of a[] sit in one
// place, dx, dy, dz cells from a cell's middle. Rows that hold nothing and have nothing near them (not busy) are left out, and where the room's air is far
// from any flame (calm) the way there has to do.
static void carry(int n, f **a, f **out, f **there, f r, f dx, f dy, f dz, const unsigned char *busy, const unsigned char *calm) {
  int more = dx != 0.f;
#define ROWS EACH for (int k = 1; k <= nz; k++) for (int j = 1; j <= ny; j++) { L o = at(0, j, k); if (busy && !busy[j + sy * k]) { for (int m = 0; m < n; m++) memset(out[m] + o, 0, sx * sizeof(f)); continue; }
#define ALONG _Pragma("omp simd") for (int i = 1; i <= nx + more; i++) { L c = o + i; (void)c;
  ROWS ALONG f x = i + dx, y = j + dy, z = k + dz; BACK(X, Y, W, x, y, z, r) wx[c] = X - dx; wy[c] = Y - dy; wz[c] = W - dz; }
    for (int m = 0; m < n; m++) { const f *restrict q = a[m]; f *restrict t = there[m]; ALONG t[c] = look(q, wx[c], wy[c], wz[c]); } } }
  for (int m = 0; m < n; m++) { f *q = a[m], *t = there[m]; EACH for (int k = 0; k <= nz + 1; k++) for (int j = 0; j <= ny + 1; j++) { L o = at(0, j, k); if (k < 1 || k > nz || j < 1 || j > ny || (busy && !busy[j + sy * k])) memcpy(t + o, q + o, sx * sizeof(f)); else { t[o] = q[o]; if (!more) t[o + nx + 1] = q[o + nx + 1]; } } }
  ROWS if (calm && calm[j + sy * k]) { for (int m = 0; m < n; m++) memcpy(out[m] + o + 1, there[m] + o + 1, (nx + more) * sizeof(f)); continue; }
    f X2[1024], Y2[1024], W2[1024]; ALONG f x = i + dx, y = j + dy, z = k + dz; BACK(X, Y, W, x, y, z, -r) X2[i] = X - dx; Y2[i] = Y - dy; W2[i] = W - dz; }
    for (int m = 0; m < n; m++) { const f *restrict q = a[m], *restrict t = there[m]; f *restrict e = out[m]; ALONG e[c] = within(q, wx[c], wy[c], wz[c], t[c] + .5f * (q[c] - look(t, X2[i], Y2[i], W2[i]))); } } } }

static void intosolid(f *a) {                                                              // the wood's skin shows the gas next to it, so that none is lost into the wood
  EACH ROW(1, nx) if (phi[c] < 0.f && phi[c] > -2.f * h) { f n = 0.f, t = 0.f;
#define NB(o) { f m = phi[c + (o)] > phi[c] ? 1.f : 0.f; n += m; t += m * a[c + (o)]; }
    NB(1) NB(-1) NB(SY) NB(-SY) NB(SZ) NB(-SZ) t3[c] = n > 0.f ? t / n : 0.f; } else t3[c] = phi[c] < 0.f ? 0.f : a[c]; END
  EACH ROW(1, nx) a[c] = t3[c]; END }
#define SWAP(a, b) { f *x_ = a; a = b; b = x_; }

// ---------- one step ----------
// where, much: cells that wood gas flows into and how fast (its share of the cell per second); hot, heatto: cells next to embers and their temperature.
// sway: a few slow waves of push on the room's air. Returns the solver's rounds; out: residual, fastest, light, heat radiated by soot (W)
static f fastest = 5.f;
int step(f dt, int nsrc, const int *where, const f *much, int nhot, const int *hot, const f *heatto, int nw, const f *sway, f *out) {
  f r = dt / h, D = dt / (h * h);
#pragma omp parallel
  _mm_setcsr(_mm_getcsr() | 0x8040);                                                      // numbers too small to matter would cost ten times the rest
  ghosts(Z); ghosts(q); ghosts(s); rims();
  static unsigned char *near = 0, *calm = 0; if (!near) { near = calloc(sy * (nz + 2), 1); calm = calloc(sy * (nz + 2), 1); } int m1 = 2 + (int)(fastest * r);
  EACH for (int k = 1; k <= nz; k++) for (int j = 1; j <= ny; j++) { L o = at(0, j, k); int y = 0; for (int i = 1; i <= nx; i++) y |= (Z[o + i] > 1e-5f) | (fabsf(q[o + i]) > .02f); near[j + sy * k] = y; }
  EACH for (int k = 1; k <= nz; k++) for (int j = 1; j <= ny; j++) { int y = k <= 4 + (int)(.2f / h); for (int b = k - m1; b <= k + 3 && !y; b++) for (int a = j - m1; a <= j + m1 && !y; a++) if (a > 0 && b > 0 && a <= ny && b <= nz) y = near[a + sy * b]; busy[j + sy * k] = y; calm[j + sy * k] = !y; }
  carry(3, (f *[]){ Z, q, s }, (f *[]){ t0, t1, t2 }, (f *[]){ t4, t5, t6 }, r, 0, 0, 0, busy, 0);
  SWAP(Z, t0) SWAP(q, t1) SWAP(s, t2) intosolid(Z); intosolid(q); intosolid(s); ghosts(Z); ghosts(q); ghosts(s);
  // heat and gas seep into each other, thirty times faster in the flame than in the room; what warms up swells
  ALL for (L c = 0; c < N; c++) { T[c] = warm(c); t4[c] = airy(T[c]) * (1.f / .71f) / T[c]; }
  EACH ROW(1, nx) f z = Z[c], y = q[c], t = T[c];
#define FL(o, g) (g * (t4[c] + t4[c + (o)]) * .5f)
    f a = FL(1, ax[c + 1]), b = FL(-1, ax[c]), d = FL(SY, ay[c + SY]), e = FL(-SY, ay[c]), g = FL(SZ, az[c + SZ]), m = FL(-SZ, az[c]);
    f dz = (a * (Z[c + 1] - z) + b * (Z[c - 1] - z) + d * (Z[c + SY] - z) + e * (Z[c - SY] - z) + g * (Z[c + SZ] - z) + m * (Z[c - SZ] - z)) * t * D;
    f dq = (a * (q[c + 1] - y) + b * (q[c - 1] - y) + d * (q[c + SY] - y) + e * (q[c - SY] - y) + g * (q[c + SZ] - y) + m * (q[c - SZ] - y)) * t * D;
    // soot: from rich gas that is hot enough, burnt off again in the sheet; what glows cools
    f so = s[c], it = 1.f / t, rich = smooth(1.05f * ZST, 1.9f * ZST, z) * (1.f - .8f * smooth(.45f, .9f, z)), form = soot_form * rich * mn(2.2f, expf(-soot_heat * (it - 1.f / 1700.f)));
    f burn = soot_burn * (1.f - smooth(.72f * ZST, 1.12f * ZST, z)) * mn(1.5f, expf(-15000.f * (it - 1.f / 1600.f))); so = (so + form * dt) / (1.f + (form + burn) * dt);
    f cool = 4.f * 5.67e-8f * (K0 * so + kgas * mn(1.f, z / ZST)) * mx(0.f, t * t * t * t - 8.1e9f) / 1410.f; cool = mn(cool * dt, .25f * (t - 290.f));
    s[c] = so; t0[c] = z + dz; t1[c] = y + dq + cool; S[c] = phi[c] > -.5f * h ? (slope(z) * dz - dq - cool) / (t * dt) : 0.f; END
  EACH ROW(1, nx) Z[c] = t0[c]; q[c] = t1[c]; END
  for (int i = 0; i < nhot; i++) { int c = hot[i]; f t = warm(c); if (t < heatto[i]) { f d = (heatto[i] - t) * (1.f - expf(-dt * 14.f)); q[c] -= d; S[c] += d / (t * dt); } }
  for (int i = 0; i < nsrc; i++) { int c = where[i]; f in = much[i] * dt * T[c] / TFUEL; in /= 1.f + in; Z[c] += (1.f - Z[c]) * in; q[c] *= 1.f - in; s[c] *= 1.f - in; S[c] += much[i]; }          // cool gas is heavier: the same volume counts for more
  ALL for (L c = 0; c < N; c++) { T[c] = warm(c); rho[c] = 1.177f * 300.f / T[c]; }

  carry(1, &u, &t0, &t4, r, -.5f, 0, 0, 0, calm); carry(1, &v, &t1, &t4, r, 0, -.5f, 0, 0, calm); carry(1, &w, &t2, &t4, r, 0, 0, -.5f, 0, calm);
  static f *tab = 0; if (!tab) tab = A(64L * (nx + ny + nz + 6)); f *tx = tab, *ty = tab + 64L * (nx + 2), *tz = ty + 64L * (ny + 2);          // the pushes, tabled along each axis
  for (int m = 0; m < nw; m++) { const f *y = sway + m * 9; for (int i = 0; i <= nx + 1; i++) tx[m * (nx + 2) + i] = cosf(y[3] * i * h + y[6]); for (int i = 0; i <= ny + 1; i++) ty[m * (ny + 2) + i] = cosf(y[4] * i * h + y[7]); for (int i = 0; i <= nz + 1; i++) tz[m * (nz + 2) + i] = cosf(y[5] * i * h + y[8]); }
#define DRAG(a, o1) (.5f * (airy(T[c]) + airy(T[c - (o1)])) * D * (a[c + 1] + a[c - 1] + a[c + SY] + a[c - SY] + a[c + SZ] + a[c - SZ] - 6.f * a[c]))
  EACH for (int k = 1; k <= nz; k++) for (int j = 1; j <= ny; j++) { L o = at(0, j, k);
    SIMD for (int i = 1; i <= nx; i++) { L c = o + i; t0[c] += DRAG(u, 1); t1[c] += DRAG(v, SY); t2[c] += DRAG(w, SZ) + dt * G * (2.f * 1.177f / (rho[c] + rho[c - SZ]) - 1.f); }
    for (int m = 0; m < nw; m++) { f y = ty[m * (ny + 2) + j] * tz[m * (nz + 2) + k] * dt, a = sway[m * 9] * y, b = sway[m * 9 + 1] * y, g = sway[m * 9 + 2] * y; const f *e = tx + m * (nx + 2); SIMD for (int i = 1; i <= nx; i++) { t0[o + i] += a * e[i]; t1[o + i] += b * e[i]; t2[o + i] += g * e[i]; } } }
  if (confine > 0.f) {                                                                    // the grid rubs the smallest eddies out; a little push round each gives that back
    EACH ROW(1, nx) f a = .25f * (w[c + SY] + w[c + SY + SZ] - w[c - SY] - w[c - SY + SZ] - v[c + SZ] - v[c + SZ + SY] + v[c - SZ] + v[c - SZ + SY]), b = .25f * (u[c + SZ] + u[c + SZ + 1] - u[c - SZ] - u[c - SZ + 1] - w[c + 1] - w[c + 1 + SZ] + w[c - 1] + w[c - 1 + SZ]), g = .25f * (v[c + 1] + v[c + 1 + SY] - v[c - 1] - v[c - 1 + SY] - u[c + SY] - u[c + SY + 1] + u[c - SY] + u[c - SY + 1]);
      t3[c] = sqrtf(a * a + b * b + g * g); pp[c] = a; pz[c] = b; pap[c] = g; END
    EACH for (int k = 2; k < nz; k++) for (int j = 2; j < ny; j++) { L o = at(0, j, k); SIMD for (int i = 2; i < nx; i++) { L c = o + i; f a = t3[c + 1] - t3[c - 1], b = t3[c + SY] - t3[c - SY], g = t3[c + SZ] - t3[c - SZ], l = confine * r * smooth(500.f, 900.f, T[c]) * smooth(h, 3.f * h, phi[c]) / (sqrtf(a * a + b * b + g * g) + 1e-3f);
      t0[c] += l * (b * pap[c] - g * pz[c]); t1[c] += l * (g * pp[c] - a * pap[c]); t2[c] += l * (a * pz[c] - b * pp[c]); } } }
#define DRAWN(x, in) ((x) / (1.f + mx(0.f, in) * r))
  for (int k = 1; k <= nz; k++) { for (int j = 1; j <= ny; j++) { L a = at(1, j, k), b = at(nx + 1, j, k); t0[a] = DRAWN(u[a], u[a]); t0[b] = DRAWN(u[b], -u[b]); } for (int i = 1; i <= nx; i++) { L a = at(i, 1, k); t1[a] = DRAWN(v[a], v[a]); t1[at(i, ny + 1, k)] = 0.f; } }
  for (int j = 1; j <= ny; j++) for (int i = 1; i <= nx; i++) { L a = at(i, j, nz + 1); t2[a] = DRAWN(w[a], -w[a]); }
  EACH ROW(1, nx + 1) t0[c] *= mn(1.f, ax[c] * 1.6f); END         // in a narrow gap the wood holds the gas back
  EACH ROW(1, nx) t1[c] *= mn(1.f, ay[c] * 1.6f); t2[c] *= mn(1.f, az[c] * 1.6f); END
  SWAP(u, t0) SWAP(v, t1) SWAP(w, t2)

  EACH for (int k = 1; k <= nz + 1; k++) for (int j = 1; j <= ny + 1; j++) { L o = at(0, j, k); SIMD for (int i = 1; i <= nx + 1; i++) { L c = o + i; bx[c] = ax[c] * 2.f / (rho[c] + rho[c - 1]); by[c] = ay[c] * 2.f / (rho[c] + rho[c - SY]); bz[c] = az[c] * 2.f / (rho[c] + rho[c - SZ]); } }
  coarsen(); f suck = -draught * dt / h, left;                                            // the chimney draws a little, on top of what the heat in here does by itself
  EACH ROW(1, nx) rhs[c] = ax[c] * u[c] - ax[c + 1] * u[c + 1] + ay[c] * v[c] - ay[c + SY] * v[c + SY] + az[c] * w[c] - az[c + SZ] * w[c + SZ] + h * S[c] * mn(1.f, mx(0.f, .5f + phi[c] / h)); END
  for (int j = 1; j <= ny; j++) for (int i = 1; i <= nx; i++) { L c = at(i, j, nz); rhs[c] += bz[c + SZ] * suck; }
  int n = solve(P, rhs, 9, 6e-3f, &left);
  EACH ROW(1, nx + 1) f a = i > nx ? 0.f : P[c], b = i < 2 ? 0.f : P[c - 1]; u[c] -= bx[c] / mx(ax[c], .06f) * (a - b); END
  EACH ROW(1, nx) f b = j < 2 ? 0.f : P[c - SY], a = k < 2 ? 0.f : P[c - SZ]; v[c] -= by[c] / mx(ay[c], .06f) * (P[c] - b); w[c] -= bz[c] / mx(az[c], .06f) * (P[c] - a); END
  for (int j = 1; j <= ny; j++) for (int i = 1; i <= nx; i++) { L c = at(i, j, nz + 1); w[c] -= bz[c] * (suck - P[c - SZ]); }
  f top = 0.f; double glow = 0, heat = 0;
#pragma omp parallel for reduction(max : top) reduction(+ : glow, heat) schedule(static)
  for (int k = 1; k <= nz; k++) { f a = 0.f, b = 0.f; for (int j = 1; j <= ny; j++) { L o = at(0, j, k); _Pragma("omp simd reduction(max : top) reduction(+ : a, b)") for (int i = 1; i <= nx; i++) { L c = o + i; f y = u[c] * u[c] + v[c] * v[c] + w[c] * w[c], t = T[c]; top = mx(top, y); a += s[c] * rho[c] * expf(-23980.f * (1.f / t - 1.f / 1700.f)); b += s[c] * rho[c] * t * t * t * t; } } glow += a; heat += b; }
  fastest = mn(8.f, sqrtf(top)); out[0] = left; out[1] = sqrtf(top); out[2] = (f)(glow * h * h * h); out[3] = (f)(heat * h * h * h * K0 * 4 * 5.67e-8 / 1.177); return n; }

// ---------- the camera ----------
// Light along parallel sight lines. The picture is the upright plane y = 0; its line through (X, Z) goes on to (X + gx y, Z + gz y), long metres per metre
// of y. The fire is cut into upright slabs, parallel to the logs and the grate, whose middles lie at cut[]; what glows between two of them is shared out.
// Within a slab the lines end at the wood. Wood that stands before a slab hides nothing here: the page has the real log there and sees to that itself.
// sub: how many moments, tick seconds from the first to the last: the gas is looked up where it came from, that is the blur of a shutter.
// pic: h * w * (slabs + 4): light per slab, then how fast what glows moves in the picture (right, up) times light, its temperature times light, and
// where the line first meets wood.
static f K_SEE = 1.f, *see = 0;
void view(const f *solid) { if (!see) see = A(N); for (L i = 0; i < N; i++) see[i] = 1.f; for (int k = 1; k <= nz; k++) for (int j = 1; j <= ny; j++) for (int i = 1; i <= nx; i++) see[at(i, j, k)] = solid[(i - 1) + (L)nx * ((j - 1) + (L)ny * (k - 1))]; }
void film(int w_, int h_, f x0, f z0, f px, f pz_, f gx, f gz, f from, f to, f stepl, f front, int slabs, const f *cut, int sub, f tick, f *pic) {
  int steps = (int)((to - from) / stepl); f half = nx * h * .5f, along = sqrtf(1.f + gx * gx + gz * gz); int ch = slabs + 4;
#pragma omp parallel for schedule(dynamic, 4)
  for (int b = 0; b < h_; b++) for (int a = 0; a < w_; a++) { f *o = pic + ((L)(h_ - 1 - b) * w_ + a) * ch, X = x0 + (a + .5f) * px, Zp = z0 + (b + .5f) * pz_, sum[8] = { 0 }, mu = 0, mv = 0, mt = 0, deep = to;
    for (int e = 0; e < sub; e++) { f late = sub > 1 ? (e / (f)(sub - 1) - .5f) * tick / h : 0.f, thick = 0.f, jit = ((a * 7 + b * 13 + e * 5) & 15) / 16.f; int dead = 0;
      for (int n = 0; n < steps; n++) { f d = from + (n + jit) * stepl, x = (X + gx * d + half) / h + .5f, y = (d - front) / h + .5f, z = (Zp + gz * d) / h + .5f;
        if (x < 1.f || x > nx || y < 1.f || y > ny || z < 1.f || z > nz) continue;
        f solid = look(see, x, y, z); if (solid < -.1f * h) { if (deep >= to) deep = d; for (int g = 0; g < slabs; g++) if (!g || d >= cut[g - 1]) dead |= 1 << g; if (dead == (1 << slabs) - 1) break; continue; }
        f vx = look(u, x + .5f, y, z), vy = look(v, x, y + .5f, z), vz = look(w, x, y, z + .5f); if (sub > 1) { x -= vx * late; y -= vy * late; z -= vz * late; }
        f soot = look(s, x, y, z); if (soot < 1e-3f) continue;
        f t = burnt(look(Z, x, y, z)) - look(q, x, y, z); if (t < 850.f) continue; t = mn(t, 2100.f);
        f k = K0 * soot * 300.f / t * smooth(-.1f * h, .6f * h, solid) * stepl * along, j = k * expf(-23980.f * (1.f / t - 1.f / 1700.f)) * expf(-K_SEE * thick), got = 0.f; thick += k;
        int g = 0; while (g < slabs - 1 && d > cut[g + 1]) g++; f m = g < slabs - 1 ? mn(1.f, mx(0.f, (d - cut[g]) / (cut[g + 1] - cut[g]))) : 0.f;
        if (!(dead >> g & 1)) { sum[g] += j * (1.f - m); got = j * (1.f - m); } if (g < slabs - 1 && !(dead >> (g + 1) & 1)) { sum[g + 1] += j * m; got += j * m; }
        mu += got * (vx - vy * gx); mv += got * (vz - vy * gz); mt += got * t; } }
    for (int g = 0; g < slabs; g++) o[g] = sum[g] / sub; o[slabs] = mu / sub; o[slabs + 1] = mv / sub; o[slabs + 2] = mt / sub; o[slabs + 3] = deep; } }
