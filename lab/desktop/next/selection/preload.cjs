// The document gets neither Node globals nor a callable IPC bridge.
const { ipcRenderer } = require('electron');

window.addEventListener('DOMContentLoaded', () => {
  const title = document.getElementById('title');
  const columns = document.getElementById('columns');
  const pin = document.getElementById('pin');
  const list = document.getElementById('rows');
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
    rows.forEach((row, i) => {
      row.textContent = cells[i + 4];
      row.setAttribute('aria-selected', String(i === selected));
    });
    list.setAttribute('aria-activedescendant', rows[selected].id);
  });
});
