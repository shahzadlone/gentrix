'use strict';

// One ordered list per space. Parking changes visibility, never ownership.
function createDeskTabs({hosts, panes, visit, dialog, icon, map, mark, flag, focus, checkout, mail, bay, landing, current, crew}) {
  const strip = $('tabs'), shelf = $('tabShelf'), toggle = $('showShelf'), notice = $('tabNotice');
  const spaces = () => hosts.flatMap(host => host.spaces);
  const find = id => panes.get(+id).tab;
  const dirty = p => p.line || p.draft || crew.hasDraft(p) || mail.hasDraft(p);
  const count = (n, name) => `${n} ${name}${n === 1 ? '' : 's'}`;
  function summary(tab) {
    const pending = tab.panes.filter(p => flag(p) === 'Needs you').length;
    const working = tab.panes.filter(p => flag(p) === 'Working').length;
    return [tab.panes.some(dirty) && 'Draft', pending && `${pending} waiting`, working && `${working} working`, count(tab.panes.length,'pane')].filter(Boolean).join(' · ');
  }
  let expiry;
  function tell(message, undo) {
    clearTimeout(expiry);
    notice.hidden = false;
    notice.querySelector('span').textContent = message;
    notice.querySelector('button').onclick = () => { notice.hidden = true; undo(); };
    expiry = setTimeout(() => { notice.hidden = true; }, 9000);
  }
  function render(active, inFocus) {
    const space = active.tab.space;
    const parked = space.tabs.filter(t => t.shelved);
    toggle.hidden = inFocus || !parked.length;
    toggle.querySelector('b').textContent = parked.length;
    toggle.setAttribute('aria-expanded', !!space.showShelf);
    toggle.title = `Parked tabs · ${parked.length}`;
    shelf.hidden = toggle.hidden || !space.showShelf;
    $('placeTab').hidden = active.tab.empty;
    if (shelf.hidden) return;
    shelf.innerHTML = '<small>Parked</small>' + parked.map(tab => `<button data-open="${tab.last.id}" title="Restore ${tab.name}">${map(tab.last)}<span>${tab.name}<small>${summary(tab)}</small></span>${icon('bring')}</button>`).join('');
  }
  toggle.onclick = () => {
    const p = current(), space = p.tab.space;
    space.showShelf = !space.showShelf;
    render(p,false);
  };
  function confirm(title, tab, description, action, accept) {
    const issues = checkout.inspect(tab.checkout);
    dialog(title, `<div class="reviewTab"><small>${tab.space.host.name} / ${tab.space.name} / ${tab.name}</small>
      ${tab.panes.map(p => `<div>${mark(p)}<strong>${p.name}</strong><small>${p.web ? 'Handbook' : flag(p) || (p.kind === 'Shell' ? 'Shell open' : 'Preview')}${dirty(p) ? ' · Unsent draft' : ''}${p.writer === 'focus' ? ' · Editing in Focus' : ''}</small></div>`).join('')}
      ${issues ? `<p class="tabWarn">${tab.checkout.name} · ${issues}</p>` : ''}<p>${description}</p>
      <div class="resolution"><button data-close autofocus>Cancel</button><button id="resolve">${action}</button></div></div>`, 'space-tabs');
    $('resolve').onclick = () => { $('modal').close(); accept(); };
  }
  function park(tab, after) {
    const {space} = tab;
    function apply() {
      const i = space.tabs.indexOf(tab);
      tab.shelved = true;
      if (space.last === tab) space.last = space.tabs.slice(0,i).findLast(t => !t.shelved) || space.tabs.find(t => !t.shelved) || landing(space);
      if (after) after();
      else visit(space.last.last, false);
      tell(`${tab.name} parked · Nothing stopped`, () => visit(tab.last, false));
    }
    if (!space.host.online) return dialog('Machine offline','<p>Reconnect to verify the session before closing this view.</p>','machines');
    if (tab.panes.some(p => dirty(p) || p.state || p.kind === 'Shell') || checkout.inspect(tab.checkout)) {
      confirm('Park this tab?',tab,'Hide the layout, not the work. Sessions and drafts stay here until reload. Restore with Undo, Parked or All tabs.','Park tab',apply);
    } else apply();
  }
  function pause(p, action) {
    if (dirty(p) || p.state !== 'Ready' || checkout.inspect(p.tab.checkout)) {
      confirm(`Pause ${p.kind}?`,p.tab,'Only this harness returns to its shell. Its draft is retained. Other panes keep working.','Pause harness', action);
    } else action();
  }
  function destination(tab, target) {
    if (!target.host.online || !tab.space.host.online) return 'Offline · reconnect first';
    if (target.host !== tab.space.host) return 'Different machine · view options';
    return `Move layout · keep ${tab.checkout.name} / ${tab.checkout.branch}`;
  }
  function move(tab, target, slot) {
    const from = tab.space;
    if (!target.host.online || !from.host.online || target.host !== from.host) return;
    const index = from.tabs.indexOf(tab);
    from.tabs.splice(index,1);
    if (from.last === tab) from.last = from.tabs.find(t => !t.shelved) || landing(from);
    target.tabs.splice(slot ?? target.tabs.length,0,tab);
    tab.space = target;
    visit(tab.last,false);
    if (slot === undefined) tell(`${tab.name} moved to ${target.name} · Same checkout`, () => move(tab,from,index));
  }
  function review(tab, target) {
    const local = target.host === tab.space.host;
    const online = target.host.online && tab.space.host.online;
    const agents = tab.panes.filter(p => p.state);
    const caption = local ? 'Move this layout?' : 'Keep the session on its machine';
    dialog(caption, `<div class="reviewTab"><div class="moveRoute">${map(tab.last)}<span>${tab.name}<small>${tab.space.host.name} / ${tab.space.name} → ${target.host.name} / ${target.name}</small></span></div>
      <p>${summary(tab)} · ${tab.panes.map(p => p.kind).join(' + ')}</p>
      ${!online ? '<p>Reconnect both machines to review placement.</p>' : local ? `<p>Only the sidebar location changes. Keep the same processes, drafts and Files &amp; Changes in <strong>${tab.checkout.name} · ${tab.checkout.branch}</strong>. Nothing is copied or restarted.</p>${tab.space.tabs.filter(t => !t.shelved).length === 1 ? '<p>The source space stays open with no visible tabs.</p>' : ''}` : `<p>A terminal on ${tab.space.host.name} cannot become a process on ${target.host.name} by dragging it. No files have moved.</p>${agents.length ? '<button id="moveFocus">View agents in Focus instead →</button>' : ''}<button data-bay-tour>Explore a separate Bay handoff →</button>`}
      <div class="resolution"><button data-close autofocus>Cancel</button>${online && local ? '<button id="resolve">Move tab</button>' : ''}</div></div>`, 'space-tabs');
    if ($('resolve')) $('resolve').onclick = () => { $('modal').close(); move(tab,target); };
    if ($('moveFocus')) $('moveFocus').onclick = () => { $('modal').close(); focus.add(agents); };
  }
  function choose(tab) {
    const targets = spaces().filter(s => s !== tab.space);
    dialog('Move tab', `<div class="reviewTab"><p>${tab.name} · ${summary(tab)}</p>${targets.map((s,i) => `<button data-destination="${i}" ${!s.host.online ? 'disabled' : ''}>${map(s.last.last)}<span>${s.host.name} / ${s.name}<small>${destination(tab,s)}</small></span>${icon('arrow')}</button>`).join('')}</div>`,'space-tabs');
    $('content').querySelector('.reviewTab').onclick = e => {
      const item = e.target.closest('[data-destination]');
      if (item) review(tab, targets[item.dataset.destination]);
    };
  }
  $('placeTab').onclick = () => choose(current().tab);
  strip.oncontextmenu = e => {
    const button = e.target.closest('.space-tab');
    if (!button) return;
    e.preventDefault();
    choose(find(button.dataset.open));
  };
  strip.onclick = e => {
    const button = e.target.closest('[data-shelve]');
    if (button) park(find(button.dataset.shelve));
  };
  let moving, over;
  const hint = $('dropHint');
  function clear() {
    over?.classList.remove('receiving');
    hint.hidden = true;
    over = null;
  }
  strip.ondragstart = e => {
    const button = e.target.closest('.space-tab');
    if (!button) return e.preventDefault();
    moving = find(button.dataset.open);
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('application/x-gentrix-tab',String(moving.last.id));
  };
  strip.ondragend = () => { moving = null; clear(); };
  $('spaces').ondragleave = e => { if (!over?.contains(e.relatedTarget)) clear(); };
  $('spaces').ondragover = e => {
    const row = e.target.closest('[data-open]');
    if (!moving || !row || row.disabled) return clear();
    const target = find(row.dataset.open).space;
    if (target === moving.space) return clear();
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    if (row === over) return;
    clear();
    over = row;
    row.classList.add('receiving');
    const r = row.getBoundingClientRect();
    hint.innerHTML = `${map(moving.last)}<span>${moving.name} → ${target.name}<small>${destination(moving,target)}</small></span>`;
    hint.hidden = false;
    hint.style.top = Math.min(innerHeight-hint.offsetHeight-10,r.top)+'px';
    hint.style.left = Math.min(innerWidth-hint.offsetWidth-10,r.right+10)+'px';
  };
  $('spaces').ondrop = e => {
    if (!moving || !over || !over.contains(e.target)) return;
    e.preventDefault();
    const target = find(over.dataset.open).space, tab = moving;
    moving = null;
    clear();
    review(tab,target);
  };
  document.addEventListener('click', e => { if (e.target.closest('[data-bay-tour]')) bay(); });
  window.addEventListener('beforeunload', e => {
    if (mail.hasDraft() || checkout.hasDraft() || [...panes.values()].some(p => p.line || p.draft || crew.hasDraft(p) || p.notes?.length || p.evidence?.length || p.crew)) {
      e.preventDefault();
      e.returnValue = true;
    }
  });
  return {render,park,pause};
}
