const { ipcRenderer } = require('electron');

// The page gets no Node objects or callable IPC surface. Frame strings are text,
// never markup, selectors, image sources, or navigation targets.
function setText(node, value) {
  if (node.textContent !== value) node.textContent = value;
}

function pane(id) {
  const container = document.getElementById(id);
  const text = container.querySelector('.text');
  const title = text.querySelector('h2');
  const rows = Array.from({ length: 10 }, () => text.appendChild(document.createElement('p')));
  const canvas = container.querySelector('canvas');
  return (fields, start, width, buffer, offset) => {
    container.style.width = `${width}px`;
    text.hidden = !!buffer;
    canvas.hidden = !buffer;
    if (!buffer) {
      setText(title, fields[start]);
      rows.forEach((row, i) => setText(row, fields[start + 1 + i]));
      return;
    }
    canvas.setAttribute('aria-label', fields[start]);
    if (canvas.width !== width) canvas.width = width;
    const rgba = new Uint8ClampedArray(buffer, offset, width * 448 * 4);
    const context = canvas.getContext('2d', { alpha: false });
    context.putImageData(new ImageData(rgba, width, 448), 0, 0);
  };
}

window.addEventListener('DOMContentLoaded', () => {
  const agents = document.querySelectorAll('#agents li');
  const title = document.getElementById('title');
  const status = document.getElementById('status');
  const pulse = document.getElementById('pulse');
  const left = pane('left');
  const right = pane('right');
  const terminal = document.getElementById('terminal');
  const output = document.querySelector('pre');
  window.addEventListener('mousedown', event => {
    if (event.isTrusted) ipcRenderer.send('press', event.clientX, event.clientY);
  });
  ipcRenderer.on('frame', (_, fields, pixels) => {
    agents.forEach((agent, i) => setText(agent, fields[4 + i]));
    setText(title, fields[2]);
    setText(status, fields[3]);
    const split = Number(fields[1]);
    const flags = Number(fields[45]);
    left(fields, 8, split, flags & 1 ? pixels : null, 0);
    right(fields, 19, 1120 - split, flags & 2 ? pixels : null, flags & 1 ? split * 448 * 4 : 0);
    setText(terminal, fields[30]);
    setText(output, fields.slice(31, 45).join('\n'));
    pulse.classList.toggle('active', fields[0] === '1');
    pulse.hidden = false;
  });
});
