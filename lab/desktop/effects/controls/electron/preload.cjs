const { ipcRenderer } = require('electron');

// Isolated world only: no page scripts, exposed functions or generic IPC bridge.
window.addEventListener('DOMContentLoaded', () => {
  const message = document.getElementById('message');
  const thumb = document.querySelector('.thumb');
  if (process.argv.includes('--gentrix-reduce')) thumb.classList.add('reduced');
  let committed = '';
  function report(event) {
    if (!event.isTrusted || event.isComposing || message.value === committed) return;
    committed = message.value;
    thumb.classList.toggle('filled', !!committed);
    ipcRenderer.send('edit', committed);
  }
  // Chromium can dispatch the last input while the IME is still composing.
  message.addEventListener('input', report);
  message.addEventListener('compositionend', report);
});
