'use strict';

function reviewAttention({variant, workers, current, visit, mark, source, flag, waiting, expandTeam, render, sideOpen}) {
  const badges = variant === '1', alerts = variant === '2', queue = variant === '3';
  expandTeam();
  render();

  // The notice owns only delivery state. The original pane owns the question and its resolution.
  const events = [
    ...workers.filter(waiting).map(pane => ({pane, request:true})),
    ...workers.filter(p => flag(p) === 'Ready').slice(0, 2).map(pane => ({pane})),
    {glyph:'clock', title:'Parked tab expiring', origin:'Archive / Logs', detail:'Sample warning: the Logs tab has two minutes left. No tab in this workspace will expire from this example.'},
    {glyph:'link', title:'Machine reconnected', origin:'Studio / Remote link', detail:'Sample recovery: the link returned after a short outage. The original sessions stayed on Studio.'},
    {glyph:'cube', title:'Bay transfer verified', origin:'Aurora / Studio → Laptop', detail:'Sample receipt: the destination copy passed verification. No files were transferred.'},
  ];
  const handled = item => item.request && item.pane.state === 'Noted';
  const pending = item => item.request && !handled(item) && !item.pane.ended;
  const unread = item => !item.read && !item.timer;
  const title = item => item.pane?.name ?? item.title;
  const matches = item => !scope || (scope === 'requests' ? item.request : !item.request);
  let quiet = false, scope = '', selected, expiry;

  const bar = document.createElement('div');
  bar.id = 'ra-bar';
  bar.innerHTML = `<button id="ra-replay" title="Replay sample events">${icon('reset')}Replay burst</button>
    <button id="ra-quiet" aria-pressed="false" title="Mute alerts and badges, but keep activity">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14A9 9 0 0 1 10 3a9 9 0 1 0 10 11Z"/></svg>Quiet</button>
    ${badges ? `<button data-ra-scope="requests">Requests <b></b></button><button data-ra-scope="updates">Updates <b></b></button>` :
      `<button data-ra-scope="">${icon(queue ? 'inspect' : 'inbox')}${queue ? 'Queue' : 'Tray'} <b></b></button>`}`;
  $('status').after(bar);
  const toggles = bar.querySelectorAll('[data-ra-scope]');
  const panel = document.createElement('section');
  panel.id = 'ra-panel';
  panel.className = queue ? 'ra-queue' : 'ra-pop';
  panel.hidden = !queue;
  panel.setAttribute('aria-labelledby', 'ra-title');
  panel.innerHTML = `<div class="ra-head"><div><strong id="ra-title"></strong><small id="ra-summary"></small></div>
    <button id="ra-read">Read all</button><button id="ra-close" aria-label="Close activity">${icon('close')}</button></div>
    <div id="ra-list"></div>`;
  $('workArea').append(panel);
  const list = $('ra-list');
  const toast = document.createElement('div');
  if (alerts) {
    toast.id = 'ra-toast';
    toast.hidden = true;
    toast.innerHTML = `<button id="ra-preview">${icon('inbox')}<span role="status"></span></button>
      <button id="ra-dismiss" aria-label="Dismiss sample alert">${icon('close')}</button>`;
    $('workArea').append(toast);
    $('ra-preview').onclick = () => open('');
    $('ra-dismiss').onclick = () => { dismiss(); toggles[0].focus(); };
    toast.onpointerenter = toast.onfocusin = () => clearTimeout(expiry);
    toast.onpointerleave = toast.onfocusout = schedule;
  }
  function dismiss() {
    clearTimeout(expiry);
    toast.hidden = true;
  }
  function schedule() {
    clearTimeout(expiry);
    expiry = setTimeout(() => {
      if (!toast.matches(':hover, :focus-within')) dismiss();
    }, 6500);
  }
  function notify() {
    const fresh = events.filter(unread);
    if (!alerts || quiet || !panel.hidden || !fresh.length) return dismiss();
    const requests = fresh.filter(pending), updates = fresh.length - requests.length;
    const summary = [requests.length && `${requests.length} need${requests.length === 1 ? 's' : ''} you`, updates && `${updates} update${updates === 1 ? '' : 's'}`].filter(Boolean);
    const first = requests[0] || fresh[0];
    toast.querySelector('span').innerHTML = `<strong>${summary.join(' · ')}</strong><small>Sample · ${esc(title(first))}${fresh.length > 1 ? ` + ${fresh.length - 1} more` : ''}</small>`;
    toast.hidden = false;
    schedule();
  }

  function row(item) {
    const p = item.pane, id = events.indexOf(item), expanded = selected === item;
    const state = p?.ended ? 'Closed' : handled(item) ? 'Handled' : item.timer ? 'Snoozed' : unread(item) ? 'Unread' : 'Read';
    const origin = p ? `${!item.request && !p.ended ? flag(p) + ' · ' : ''}${p.kind} · ${source(p)}` : item.origin;
    const status = pending(item) ? 'Reply in the agent pane to handle this request.' : '';
    return `<div class="ra-row" data-ra-id="${id}" data-pending="${!!pending(item)}" data-unread="${!quiet && unread(item)}">
      <button id="ra-item-${id}" data-ra="inspect" aria-expanded="${expanded}">${p ? mark(p) : icon(item.glyph)}
        <span><strong>${esc(title(item))}</strong><small>${esc(origin)}</small></span><small>${state}</small>${icon(expanded ? 'down' : 'right')}</button>
      ${expanded ? `<div class="ra-detail"><p>${esc(p ? p.answer : item.detail)}</p>
        ${status ? `<small>${status}</small>` : ''}<div>
          ${p && !p.ended ? `<button id="ra-jump-${id}" data-ra="jump">${flag(p) === 'Offline' ? 'Machines' : 'Open agent'} ${icon('arrow')}</button>` : ''}
          ${!handled(item) && !p?.ended ? `<button id="ra-hold-${id}" data-ra="hold">${icon('clock')}${item.timer ? 'Restore' : 'Snooze 1 min'}</button>` : ''}
        </div></div>` : ''}</div>`;
  }
  function refresh() {
    const requests = events.filter(item => pending(item) && !item.timer).length;
    for (const toggle of toggles) {
      const key = toggle.dataset.raScope;
      const count = key === 'requests' ? requests : events.filter(item => unread(item) && (!key || !item.request)).length;
      toggle.setAttribute('aria-expanded', !panel.hidden && scope === key);
      toggle.setAttribute('aria-controls', panel.id);
      toggle.title = `${count} ${key === 'requests' ? 'pending' : 'unread'}`;
      const badge = toggle.querySelector('b');
      badge.textContent = count;
      badge.hidden = quiet || !count;
    }
    if (badges) for (const item of events) {
      if (!item.pane) continue;
      const agent = $('agents').querySelector(`[data-agent="${item.pane.id}"]`);
      if (!agent) continue;
      let dot = agent.querySelector('.ra-dot');
      if (quiet || !unread(item)) { dot?.remove(); continue; }
      if (dot) continue;
      dot = document.createElement('button');
      dot.className = 'ra-dot';
      dot.dataset.pending = !!pending(item);
      dot.title = `Inspect ${title(item)}`;
      dot.setAttribute('aria-label',dot.title);
      dot.onclick = () => open(item.request ? 'requests' : 'updates', item);
      agent.append(dot);
    }
    if (panel.hidden) return;
    const visible = events.filter(matches), count = visible.filter(unread).length;
    $('ra-title').textContent = queue ? 'Review queue' : alerts ? 'Alert tray' : scope === 'requests' ? 'Requests' : 'Updates';
    const done = visible.filter(handled).length;
    $('ra-summary').textContent = `Sample · ${count} unread${done ? ` · ${done} handled` : ''}`;
    $('ra-read').disabled = !count;
    const groups = new Map([['Needs you', []], ['Updates', []], ['Snoozed', []], ['Handled', []], ['Closed', []]]);
    for (const item of visible) {
      const key = item.pane?.ended ? 'Closed' : handled(item) ? 'Handled' : item.timer ? 'Snoozed' : pending(item) ? 'Needs you' : 'Updates';
      groups.get(key).push(item);
    }
    const active = document.hasFocus() && list.contains(document.activeElement) && document.activeElement.id;
    list.innerHTML = [...groups].map(([name, items]) => items.length ?
      `<div class="ra-group" data-waiting="${name === 'Needs you'}"><h3>${name} · ${items.length}</h3>${items.map(row).join('')}</div>` : '').join('');
    if (active) ($(active) || $('ra-close')).focus({preventScroll:true});
  }
  function reveal(item) {
    const button = $(`ra-item-${events.indexOf(item)}`);
    button.focus({preventScroll:true});
    button.parentElement.scrollIntoView({block:'nearest'});
  }
  function open(key, item) {
    dismiss();
    sideOpen(false);
    scope = key;
    selected = item;
    if (item) item.read = true;
    panel.hidden = false;
    refresh();
    if (item) reveal(item);
    else {
      list.scrollTop = 0;
      list.querySelector('button').focus({preventScroll:true});
    }
  }
  function close(returnFocus) {
    panel.hidden = true;
    refresh();
    if (returnFocus) bar.querySelector(`[data-ra-scope="${scope}"]`).focus();
  }
  function restore(item) {
    clearTimeout(item.timer);
    item.timer = null;
    item.read = false;
    refresh();
    notify();
  }
  list.onclick = e => {
    const button = e.target.closest('[data-ra]');
    if (!button) return;
    const item = events[button.closest('.ra-row').dataset.raId];
    if (button.dataset.ra === 'jump') {
      if (floating()) close(false);
      visit(item.pane);
      return;
    }
    if (button.dataset.ra === 'inspect') {
      selected = selected === item ? null : item;
      item.read = true;
    } else if (item.timer) {
      selected = null;
      restore(item);
      return reveal(item);
    } else {
      item.timer = setTimeout(() => restore(item), 60000);
    }
    refresh();
    reveal(item);
  };
  for (const toggle of toggles) toggle.onclick = () => {
    if (!panel.hidden && scope === toggle.dataset.raScope) close(false);
    else open(toggle.dataset.raScope);
  };
  $('ra-read').onclick = () => {
    for (const item of events) if (matches(item)) item.read = true;
    refresh();
    list.querySelector('button').focus({preventScroll:true});
  };
  $('ra-close').onclick = () => close(true);
  $('ra-quiet').onclick = () => {
    quiet = !quiet;
    $('ra-quiet').setAttribute('aria-pressed',quiet);
    $('ra-quiet').lastChild.textContent = quiet ? 'Quiet on' : 'Quiet';
    dismiss();
    refresh();
  };
  function replay() {
    if (alerts) panel.hidden = true;
    selected = null;
    for (const item of events) item.read = handled(item) || item.pane?.ended || !!item.timer;
    refresh();
    list.scrollTop = 0;
    notify();
  }
  $('ra-replay').onclick = replay;

  const floating = () => getComputedStyle(panel).position === 'absolute';
  for (const type of ['pointerdown','focusin']) document.addEventListener(type, e => {
    if (!panel.hidden && !panel.contains(e.target) && !bar.contains(e.target) && floating()) close(false);
  });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape' || e.isComposing || document.querySelector('dialog[open]')) return;
    if (!panel.hidden && (panel.contains(e.target) || floating())) close(panel.contains(e.target));
    if (alerts && !toast.hidden) {
      if (toast.contains(e.target)) toggles[0].focus();
      dismiss();
    }
  });
  // Workspace visits, replies, moves and retirements rebuild this rail.
  new MutationObserver(() => {
    const active = current();
    for (const item of events) if (item.pane) {
      if (item.pane === active || handled(item) || item.pane.ended) item.read = true;
      if (handled(item) || item.pane.ended) {
        clearTimeout(item.timer);
        item.timer = null;
      }
    }
    refresh();
  }).observe($('agents'), {childList:true});
  if (queue) new MutationObserver(() => {
    if (!$('checkout').hidden && !panel.hidden) close(false);
  }).observe($('checkout'), {attributes:true, attributeFilter:['hidden']});
  replay();
}
