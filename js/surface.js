// The record's own sound under the music: the needle touching down, a little rumble and hiss, and crackle. Off
// unless it is switched on in the Turntable panel. Everything is computed here, nothing is recorded: one long loop of
// random specks, and one exactly a turn long, because a scratch comes round again with every turn.

const NOMINAL = 200;                       // degrees per second at 33 1/3 rpm: a turn takes 1.8 s

// a click as a stylus hears it: a sharp edge that rings out within a millisecond or two
function click(d, at, rate, level, dull) {
  const n = Math.floor(rate * (.0006 + dull * .0022)), f = 2 * Math.PI * (1400 + 3800 * (1 - dull)) / rate;
  for (let i = 0; i < n * 5 && at + i < d.length; i++) d[at + i] += level * Math.exp(-i / n) * Math.cos(i * f);
}

function loop(ctx, seconds, fill) {
  const b = ctx.createBuffer(2, Math.round(ctx.sampleRate * seconds), ctx.sampleRate);
  for (let c = 0; c < 2; c++) fill(b.getChannelData(c), ctx.sampleRate, c);
  return b;
}

export class SurfaceNoise {
  constructor() { this.enabled = false; this.level = 1; this.down = false; }

  // Browsers hold sound back until a click or a key: called from both, and does nothing while switched off.
  unlock() {
    if (!this.enabled) return;
    if (!this.ctx) this.build();
    if (this.ctx?.state === 'suspended') this.ctx.resume().catch(() => {});
  }

  build() {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    const ctx = this.ctx = new Ctx();
    this.out = ctx.createGain(); this.out.gain.value = 0; this.out.connect(ctx.destination);
    // ground noise: hiss with a little rumble below it, and specks of dust, now and then a louder one
    const specks = [];
    for (let t = .05; t < 11; t += -Math.log(1 - Math.random()) * .11) specks.push([t, Math.random() ** 5, Math.random()]);
    const ground = loop(ctx, 11.3, (d, rate) => {
      let low = 0, rumble = 0;
      for (let i = 0; i < d.length; i++) {
        const w = Math.random() * 2 - 1;
        low += (w - low) * .3; rumble += (w - rumble) * .004;
        d[i] = low * .012 + rumble * .22;
      }
      for (const [t, v, dull] of specks) click(d, Math.floor(t * rate), rate, (.03 + v * .5) * (.8 + Math.random() * .4), dull);
    });
    const marks = Array.from({ length: 5 }, () => [Math.random() * 1.75, .05 + Math.random() * .12, Math.random()]);
    const turn = loop(ctx, 1.8, (d, rate) => { for (const [t, v, dull] of marks) click(d, Math.floor(t * rate), rate, v, dull); });
    this.loops = [ground, turn].map((buffer) => {
      const s = ctx.createBufferSource(); s.buffer = buffer; s.loop = true; s.connect(this.out); s.start();
      return s;
    });
    // the stylus landing in the groove: a soft thump through the arm, with a crackle on top
    this.drop = loop(ctx, .5, (d, rate) => {
      for (let i = 0; i < d.length; i++) { const t = i / rate; d[i] = .5 * Math.exp(-t * 26) * Math.sin(2 * Math.PI * (74 - 50 * t) * t); }
      for (let k = 0; k < 7; k++) click(d, Math.floor((.004 + Math.random() * .16) * rate), rate, .22 * Math.random(), Math.random());
    });
  }

  setEnabled(on) { this.enabled = on; if (on) this.unlock(); else this.update({ down: false }); }

  // down: the stylus is in the groove and the record turns; speed: the platter's, in degrees per second
  update({ down, speed = NOMINAL, volume = this.level }) {
    this.level = volume;
    down = down && this.enabled;
    if (!this.ctx) { this.down = down; return; }
    const now = this.ctx.currentTime;
    if (down && !this.down) {
      const s = this.ctx.createBufferSource(), g = this.ctx.createGain();
      g.gain.value = .35 * volume; s.buffer = this.drop; s.connect(g); g.connect(this.ctx.destination); s.start();
    }
    this.down = down;
    this.out.gain.setTargetAtTime(down ? .3 * volume : 0, now, down ? .06 : .03);
    for (const s of this.loops) s.playbackRate.setTargetAtTime(Math.max(.05, speed / NOMINAL), now, .05);
  }
}
