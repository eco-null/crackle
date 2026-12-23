// The Spotify session, against a stand-in for its servers: what keeps a screen signed in and quiet for days.
import test from 'node:test';
import assert from 'node:assert/strict';

const mem = new Map();
globalThis.localStorage = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v), removeItem: (k) => mem.delete(k) };
globalThis.location = { origin: 'http://127.0.0.1:5173', pathname: '/', href: 'http://127.0.0.1:5173/' };
globalThis.document = { hidden: false };
const { SpotifySource, parseSpotify } = await import('../js/sources/spotify.js');

const HOUR = 3600 * 1000;
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const reply = (status, body) => ({ status, ok: status < 300, headers: { get: () => null }, json: async () => body, text: async () => JSON.stringify(body) });

function signedIn(t, expires = Date.now() + HOUR) {
  mem.clear();
  mem.set('vinyl.spotify.token', JSON.stringify({ access: 'old', refresh: 'r1', expires, scope: 'streaming' }));
  const states = [], s = new SpotifySource({ onState: (x) => states.push(x), onStatus() {} });
  s.startSdk = async () => {};
  t.after(() => s.stop());
  return { s, states };
}
// like Spotify's token server: every refresh token works once
function server({ offline = false, api = () => reply(200, {}) } = {}) {
  let good = 'r1';
  const log = { renewals: 0, calls: 0 };
  globalThis.fetch = async (url, o = {}) => {
    log.calls++;
    await wait(2);
    if (offline) throw new TypeError('Failed to fetch');
    if (!url.includes('/api/token')) return api(url, o);
    if (o.body.get('refresh_token') !== good) return reply(400, { error: 'invalid_grant' });
    good = `r${++log.renewals + 1}`;
    return reply(200, { access_token: `a${log.renewals}`, refresh_token: good, expires_in: 3600 });
  };
  return log;
}
const sdkState = (paused, position) => ({
  paused, position, duration: 200000,
  track_window: { current_track: { id: '1', uri: 'spotify:track:1', name: 'n', artists: [{ name: 'a' }], album: {} }, next_tracks: [{ uri: 'x', name: 'z', artists: [{ name: 'q' }] }] },
});

test('requests at the same moment renew an expired token once', async (t) => {
  const { s } = signedIn(t, 0), log = server();
  await Promise.all([s.api('/me'), s.api('/x'), s.token()]);
  assert.equal(log.renewals, 1);
  assert.ok(s.connected);
});
test('a connection that is down does not sign out', async (t) => {
  const { s } = signedIn(t, 0); server({ offline: true });
  await assert.rejects(s.token(), /cannot be reached/);
  assert.ok(s.connected);
});
test('a refused refresh token does', async (t) => {
  const { s } = signedIn(t, 0); server();
  mem.set('vinyl.spotify.token', JSON.stringify({ access: 'x', refresh: 'spent', expires: 0 }));
  await assert.rejects(s.token());
  assert.ok(!s.connected);
});
test('a token that ends early is renewed and the request repeated', async (t) => {
  const { s } = signedIn(t);
  server({ api: (u, o) => (o.headers.Authorization === 'Bearer old' ? reply(401, {}) : reply(200, { fine: true })) });
  assert.deepEqual(await s.api('/me'), { fine: true });
  assert.ok(s.connected);
});
test('stop() retires a poll that is still on its way', async (t) => {
  const { s, states } = signedIn(t);
  const log = server({ api: () => reply(200, { item: { id: '1', uri: 'u', name: 'n', duration_ms: 9e5 }, is_playing: true, progress_ms: 1, device: {} }) });
  s.start(); s.stop();
  const calls = log.calls;
  await wait(60);
  assert.equal(states.length, 0);
  assert.ok(log.calls <= calls + 2);
});
test('another source pauses the player on this page, and the radio stays off', async (t) => {
  const { s } = signedIn(t); server();
  let paused = 0, radio = 0;
  s.player = { pause: async () => { paused++; } };
  s.radioPicks = async () => { radio++; return ['u']; };
  s.on = true;
  s.fromSdk(sdkState(false, 199000)); s.stop(); s.fromSdk(sdkState(true, 199200));
  await wait(10);
  assert.deepEqual([paused, radio], [1, 0]);
});
test('the radio does not replace a song picked while it was looking', async (t) => {
  const { s } = signedIn(t); server();
  let started = 0;
  s.on = true;
  s.radioPicks = async () => { await wait(10); return ['u']; };
  s.withDevice = async () => { started++; };
  s.watchEnd({ uri: 'a' }, true, 199000, 200000); s.watchEnd({ uri: 'a' }, false, 200000, 200000);
  s.watchEnd({ uri: 'b' }, true, 100, 200000);
  await wait(25);
  assert.equal(started, 0);
});
test('links and URIs', () => {
  const id = '4uLU6hMCjMI75M1A2tKUQC';
  assert.equal(parseSpotify(`https://open.spotify.com/intl-tr/track/${id}?si=x`).uri, `spotify:track:${id}`);
  assert.equal(parseSpotify(`spotify:album:${id}`).type, 'album');
  assert.equal(parseSpotify('https://example.com/track/x'), null);
});
