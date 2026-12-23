import test from 'node:test';
import assert from 'node:assert/strict';
import { parseYouTube, splitTitle } from '../js/sources/youtube.js';
import { parseLrc } from '../js/lyrics.js';

test('YouTube links', () => {
  const v = 'jfKfPfyJRdk';
  for (const s of [v, `https://www.youtube.com/watch?v=${v}`, `https://youtu.be/${v}?t=3`, `youtube.com/live/${v}`, `https://music.youtube.com/watch?v=${v}`]) assert.equal(parseYouTube(s)?.video, v, s);
  assert.equal(parseYouTube('https://www.youtube.com/playlist?list=PL1234567890ab').list, 'PL1234567890ab');
  for (const s of ['', 'a song title', 'https://example.com/watch?v=jfKfPfyJRdk', 'https://notyoutube.com/watch?v=jfKfPfyJRdk']) assert.equal(parseYouTube(s), null, s);
});
test('artist and title from a video title', () => {
  assert.deepEqual(splitTitle('Slow Rooms - Evening (Official Video) [4K]'), { artist: 'Slow Rooms', title: 'Evening' });
  assert.deepEqual(splitTitle('Evening (2015 - Remaster)', 'Slow Rooms - Topic'), { artist: 'Slow Rooms', title: 'Evening (2015 - Remaster)' });
});
test('timed lyrics, also lines with several times', () => {
  assert.deepEqual(parseLrc('[00:12.50]one\n[ar:x]\n[00:01.00][01:00.00]two'), [{ t: 1000, text: 'two' }, { t: 12500, text: 'one' }, { t: 60000, text: 'two' }]);
});
