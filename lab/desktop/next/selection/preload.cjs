// The document gets neither Node globals nor a callable IPC bridge.
const { ipcRenderer } = require('electron');

window.addEventListener('DOMContentLoaded', () => {
  const title = document.getElementById('title');
  const columns = document.getElementById('columns');
  const pin = document.getElementById('pin');
  const list = document.getElementById('rows');
  const footer = document.querySelector('footer');
  const help = footer.textContent;
  const canvas = document.querySelector('canvas');
  const rows = Array.from({ length: 12 }, (_, i) => {
    const row = document.createElement('div');
    row.id = `row-${i}`;
    row.setAttribute('role', 'option');
    list.append(row);
    return row;
  });
  list.focus();
  ipcRenderer.on('viewport', (_, line) => {
    const cells = line.split('\t');
    const selected = Number(cells[0]);
    title.textContent = cells[1];
    columns.textContent = cells[2];
    pin.textContent = cells[3];
    footer.textContent = cells[16] || help;
    canvas.hidden = cells[17]?.length !== 320 * 400 * 8;
    if (!canvas.hidden) {
      const bytes = Uint8Array.fromHex(cells[17]);
      const image = new ImageData(new Uint8ClampedArray(bytes.buffer), 320, 400);
      canvas.getContext('2d').putImageData(image, 0, 0);
    }
    rows.forEach((row, i) => {
      row.textContent = cells[i + 4];
      row.setAttribute('aria-selected', String(i === selected));
    });
    list.setAttribute('aria-activedescendant', rows[selected].id);
  });
});
