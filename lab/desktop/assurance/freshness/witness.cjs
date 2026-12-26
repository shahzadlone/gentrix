// The actual matrix guest owns loading, SDK attachment, saving and offscreen
// paint. Observe its local fixture, without changing input or waiting for us.
const { app } = require('electron');

function observe(epoch) {
  const bar = document.createElement('canvas');
  bar.width = 384;
  bar.height = 4;
  bar.style.cssText = 'position:fixed;bottom:8px;left:16px;pointer-events:none';
  bar.setAttribute('aria-hidden', 'true');
  document.body.append(bar);
  const ctx = bar.getContext('2d', { alpha: false });
  let previous;
  function update() {
    requestAnimationFrame(update);
    const field = document.querySelector('textarea');
    const selected = document.querySelector('nav [aria-pressed=true]');
    if (!field || !selected) return;
    const index = [...document.querySelectorAll('nav button')].indexOf(selected);
    const text = field.value;
    const tag = [epoch, index, innerWidth, innerHeight, text].join(':');
    if (tag === previous) return;
    previous = tag;
    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, bar.width, bar.height);
    // Fixed-size local ASCII fixtures only. Never add this strip to user content.
    if (!/^[a-z]{1,16}$/.test(text)) return;
    const bytes = [0xa5, epoch, index, innerWidth >> 8, innerWidth & 255,
      innerHeight >> 8, innerHeight & 255, text.length, ...new TextEncoder().encode(text)];
    ctx.fillStyle = '#fff';
    for (let i = 0; i < bytes.length; ++i) {
      for (let bit = 0; bit < 8; ++bit) {
        if (bytes[i] & (128 >> bit)) ctx.fillRect(16 * i + bit * 2, 0, 2, 4);
      }
    }
  }
  update();
}

const epoch = Number(process.env.FIXTURE_EPOCH);
app.on('web-contents-created', (_, page) => {
  if (page.isOffscreen()) {
    page.once('dom-ready', () => page.executeJavaScript(`(${observe})(${epoch})`));
  }
});
require('../../matrix/guests.cjs');
