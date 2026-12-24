// Run the shell UI in the isolated world. Neither the page nor the guests
// receive an IPC object, callable bridge or Node globals.
const { ipcRenderer } = require('electron');
const byId = id => document.getElementById(id);
const action = (name, value) => ipcRenderer.send('action', name, value);

function matrix() {
  const button = byId('matrix');
  const canvas = document.querySelector('canvas');
  const ctx = canvas.getContext('2d');
  ctx.font = '12px "DejaVu Sans Mono", monospace';
  const code = '0123456789ABCDEF{}<>+=*/:;';
  const drops = Array.from({ length: 16 }, () => Math.random() * canvas.height);
  function tick() {
    ctx.fillStyle = '#0e151232';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    for (let i = 0; i < drops.length; ++i) {
      const y = drops[i];
      ctx.fillStyle = i % 3 ? '#41e58c6b' : '#76f4ae96';
      ctx.fillText(code[Math.floor(Math.random() * code.length)], 3 + i * 13, y);
      drops[i] = y > canvas.height ? -Math.random() * 150 : y + 14;
    }
  }
  let timer = setInterval(tick, 1000 / 12);
  button.onclick = () => {
    if (timer) {
      clearInterval(timer);
      timer = null;
    } else timer = setInterval(tick, 1000 / 12);
    canvas.hidden = !timer;
    button.setAttribute('aria-checked', String(Boolean(timer)));
    action('matrix', Number(Boolean(timer)));
  };
}

function navigation() {
  const nested = byId('nested'), inbox = byId('inbox');
  function showInbox(enabled) {
    nested.setAttribute('aria-pressed', String(!enabled));
    inbox.setAttribute('aria-pressed', String(enabled));
    byId('sessions').classList.toggle('inbox', enabled);
    byId('group').textContent = enabled ? 'Editor input' : 'Gentrix';
    byId('second-group').hidden = !enabled;
    action('inbox', Number(enabled));
  }
  nested.onclick = () => showInbox(false);
  inbox.onclick = () => showInbox(true);

  const split = byId('split');
  ipcRenderer.on('split', (_, left) => {
    document.body.style.setProperty('--split', `${left / 11}%`);
    split.setAttribute('aria-valuenow', left);
  });
  split.onkeydown = event => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    action('split', Number(split.getAttribute('aria-valuenow')) + (event.key === 'ArrowLeft' ? -10 : 10));
  };
}

function terminal() {
  const work = byId('work'), park = byId('park');
  const isolated = process.argv.includes('--trial-ime=1');
  const listeners = isolated || process.argv.includes('--trial-ime=listeners');
  let input = byId('cursor');
  const fields = [input];
  if (isolated) {
    const agent = input.cloneNode(false);
    agent.removeAttribute('autofocus');
    agent.removeAttribute('id');
    agent.hidden = true;
    input.after(agent);
    fields.push(agent);
  }
  const grid = byId('grid'), buttons = document.querySelectorAll('[data-terminal]');
  const frames = [];
  let selected = 0;
  function paint() {
    const frame = frames[selected];
    grid.textContent = frame?.text ?? '';
    input.style.setProperty('--col', frame?.col ?? 0);
    input.style.setProperty('--row', frame?.row ?? 0);
  }
  ipcRenderer.on('grid', (_, index, col, row, text) => {
    frames[index] = { col, row, text };
    if (!work.hidden && index === selected) paint();
  });
  for (const button of buttons) {
    button.onclick = () => {
      const target = Number(button.dataset.terminal);
      if (isolated && target !== selected) {
        input.blur();
        input.hidden = true;
        input.removeAttribute('id');
        input = fields[target];
        input.id = 'cursor';
        input.hidden = false;
      }
      selected = target;
      document.body.dataset.session = selected;
      const name = selected ? 'Codex' : 'Shell';
      byId('contents').textContent = `2 browsers · ${name}`;
      input.setAttribute('aria-label', `${name} input`);
      for (const tab of buttons) tab.setAttribute('aria-pressed', String(Number(tab.dataset.terminal) === selected));
      paint();
      action('terminal', selected);
      input.focus();
    };
  }
  park.onclick = byId('recover').onclick = () => {
    const parked = !work.hidden;
    work.hidden = parked;
    byId('parked').hidden = !parked;
    for (const button of buttons) button.disabled = parked;
    park.classList.toggle('recover', parked);
    park.querySelector('span').textContent = parked ? 'Recover' : 'Park';
    action('park', Number(parked));
    if (!parked) {
      paint();
      input.focus();
    }
  };

  byId('screen').onclick = () => input.focus();
  const controls = {
    Enter: '\r', Escape: '\x1b', Tab: '\t', Backspace: '\x7f', Delete: '\x1b[3~',
    ArrowUp: '\x1b[A', ArrowDown: '\x1b[B', ArrowRight: '\x1b[C', ArrowLeft: '\x1b[D',
    Home: '\x1b[H', End: '\x1b[F', PageUp: '\x1b[5~', PageDown: '\x1b[6~',
  };
  function keydown(event) {
    if (event.isComposing) return;
    let sequence = controls[event.key];
    if (event.ctrlKey && !event.altKey && /^[a-z]$/i.test(event.key)) {
      sequence = String.fromCharCode(event.key.toUpperCase().charCodeAt(0) - 64);
    }
    if (sequence) {
      event.preventDefault();
      action('key', sequence);
    }
  }
  // Keep the control path reproducible. In the treatment a late native
  // edit belongs only to the original field, never to the current PTY.
  for (const field of fields) {
    function commit() {
      if (field !== input || work.hidden) return;
      if (field.value) action('key', field.value);
      field.value = '';
    }
    field.onfocus = () => { byId('focus').textContent = 'Keyboard focus'; };
    field.onblur = () => {
      byId('focus').textContent = 'Click to focus';
      if (isolated && !field.classList.contains('composing')) commit();
    };
    field.onkeydown = keydown;
    const start = () => field.classList.add('composing');
    const end = () => {
      field.classList.remove('composing');
      commit();
    };
    if (listeners) {
      field.addEventListener('compositionstart', start);
      field.addEventListener('compositionend', end);
    } else {
      // Historical control: Chromium treats these as ordinary properties.
      field.oncompositionstart = start;
      field.oncompositionend = end;
    }
    field.oninput = event => { if (!event.isComposing) commit(); };
  }
}

window.addEventListener('DOMContentLoaded', () => {
  matrix();
  navigation();
  terminal();
});
