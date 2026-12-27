'use strict';
const main = document.querySelector('main');
const strip = document.querySelector('#strip');
const buttons = [...document.querySelectorAll('nav button')];
const screenText = document.querySelector('pre');
const action = document.querySelector('#action');
const statusLine = document.querySelector('output');
const panes = Array.from(document.querySelectorAll('input'), input => ({
  input, state: 'local', screen: screenText.textContent, composing: null, busy: false,
}));
let active = 0;

function fit() {
  const v = window.visualViewport;
  main.style.height = `${v.height}px`;
  main.style.top = `${v.offsetTop}px`;
  main.toggleAttribute('data-short', v.height <= 340);
}
window.visualViewport.addEventListener('resize', fit);
window.visualViewport.addEventListener('scroll', fit);
fit();

const actions = {
  local:   ['Read', 'Private draft · not connected', 'read'],
  reader:  ['Take control', 'Reading · the desktop keeps its grid', 'take'],
  writer:  ['Send', 'Phone has control · send one line', 'send'],
  stale:   ['Take again', 'Desktop took control · nothing sent', 'take'],
  unknown: ['Read latest', 'Delivery unknown · do not resend', 'read'],
  joined:  ['Read only', 'Reconnected · check the record above', null],
};

function update() {
  const p = panes[active];
  const [label, note, op] = actions[p.state];
  const text = p.input.value;
  const bad = op === 'send' && (!text.trim() || /\p{C}/u.test(text) || new TextEncoder().encode(text).length > 96);
  action.disabled = !op || p.busy || p.composing !== null || bad;
  action.textContent = p.busy ? 'Waiting…' : label;
  statusLine.dataset.state = p.state;
  statusLine.textContent = p.composing !== null ? 'Composing · changing pane discards preedit'
    : bad ? 'Enter printable text · up to 96 UTF-8 bytes' : note;
  p.input.readOnly = p.busy || ['unknown', 'joined'].includes(p.state);
  if (screenText.textContent !== p.screen) screenText.textContent = p.screen;
}

function change(index) {
  if (index === active) return;
  const {input, composing} = panes[active];
  // Blur can *commit* the preedit synchronously. Capture the rollback point
  // before detaching, and never give a late IME commit a new focused target.
  input.blur();
  if (composing !== null) {
    input.value = composing;
    panes[active].composing = null;
  }
  input.hidden = true;
  buttons[active].setAttribute('aria-pressed', 'false');
  active = index;
  buttons[active].setAttribute('aria-pressed', 'true');
  panes[active].input.hidden = false;
  update();
}

panes.forEach((p, index) => {
  const {input} = p;
  input.addEventListener('compositionstart', () => { p.composing = input.value; update(); });
  input.addEventListener('compositionend', () => { p.composing = null; update(); });
  input.addEventListener('input', update);
  // Experimental arm: a browser may suppress the compatibility click after
  // a fling. Only a fresh primary touch on the *new* editor can focus it.
  if (location.hash === '#tap') {
    let touch;
    input.addEventListener('pointerdown', e => {
      if (e.isPrimary && e.pointerType === 'touch' && index === active && !input.readOnly)
        touch = {id: e.pointerId, x: e.clientX, y: e.clientY};
    });
    input.addEventListener('pointercancel', () => { touch = null; });
    input.addEventListener('pointerup', e => {
      const start = touch;
      touch = null;
      if (start?.id !== e.pointerId || index !== active || input.readOnly ||
          Math.hypot(e.clientX - start.x, e.clientY - start.y) > 8 ||
          document.elementFromPoint(e.clientX, e.clientY) !== input) return;
      input.focus({preventScroll: true});
    });
  }
  buttons[index].onpointerdown = e => e.preventDefault();
  buttons[index].onclick = () => change(index);
});

let drag;
const hint = strip.textContent;
strip.onpointerdown = e => {
  if (!e.isPrimary) return;
  e.preventDefault();
  strip.setPointerCapture(e.pointerId);
  drag = {id: e.pointerId, x: e.clientX};
};
function target(x) {
  const dx = x - drag.x;
  return dx < -64 ? 1 : dx > 64 ? 0 : active;
}
strip.onpointermove = e => {
  if (drag?.id !== e.pointerId) return;
  const next = target(e.clientX);
  strip.toggleAttribute('data-preview', next !== active);
  strip.textContent = next === active ? hint : `Release for ${buttons[next].textContent}`;
};
function finish(e) {
  if (drag?.id !== e.pointerId) return;
  if (e.type === 'pointerup') change(target(e.clientX));
  drag = null;
  strip.removeAttribute('data-preview');
  strip.textContent = hint;
}
strip.onpointerup = strip.onpointercancel = strip.onlostpointercapture = finish;

action.onclick = async () => {
  const p = panes[active];
  const op = actions[p.state][2];
  const msg = {pane: active, op};
  if (op === 'send') Object.assign(msg, {grant: p.grant, text: p.input.value});
  p.busy = true;
  update();
  const start = performance.now();
  try {
    const response = await fetch('/action', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(msg),
    });
    if (!response.ok) throw Error('No result');
    Object.assign(p, await response.json());
  } catch {
    if (op === 'send') p.state = 'unknown';
  } finally {
    p.busy = false;
    p.input.dataset.ms = (performance.now() - start).toFixed(1);
    update();
  }
};
update();
