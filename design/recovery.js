'use strict';

// Page-local model of a keeper. A deadline belongs to the reviewed hold, not a render or an Undo toast.
function createRecovery({panes, workers, preferences, checkout, focus, mail, visit, dialog, landing, retire, redraw, tell, map, mark, flag, summary, icon, current}) {
  const holds = new Set(), bays = new Set();
  const shelf = $('tabShelf');
  const until = seconds => seconds === 'unlimited' ? Infinity : performance.now() + seconds * 1000;
  function clock(deadline) {
    if (deadline === Infinity) return 'Unlimited';
    const n = Math.max(0, Math.ceil((deadline - performance.now()) / 1000));
    const minutes = Math.floor(n/60);
    const prefix = minutes < 60 ? minutes : `${Math.floor(minutes/60)}:${String(minutes%60).padStart(2,'0')}`;
    return `${prefix}:${String(n%60).padStart(2,'0')}`;
  }
  const linked = p => focus.tab.panes.includes(p);
  const dirty = p => !!(p.line || p.draft);
  const risk = group => group.some(p => linked(p) || mail.pending(p));
  const issuesFor = group => [...new Set(group.map(p=>p.bay?.files || p.tab.checkout))].map(s=>checkout.inspect(s)).filter(Boolean).join(' · ');
  const signature = tab => JSON.stringify([issuesFor(tab.panes), ...tab.panes.map(p => [p.id,p.state,p.atShell,p.draft,p.line,p.notes?.length,p.evidence?.length])]);
  const label = tab => tab.shelved.blocked || clock(tab.shelved.deadline);
  function parkedCard(tab, global = false) {
    const id = tab.last.id, online = tab.space.host.online;
    const path = `${tab.space.host.name} / ${tab.space.name}`;
    const tools = [...new Set(tab.panes.map(p => p.kind + (p.bay ? ` · Bay ${esc(p.bay.name)}` : '')))].join(' + ');
    return `<div class="parkCard">
      <button data-recover="${id}" ${online ? '' : 'disabled'} title="Recover ${tab.name} · ${path}">${map(tab.last)}<span>
        ${global ? `<small>${path}</small>` : ''}<strong>${tab.name}</strong>
        ${global ? `<small>${tools}</small>` : ''}<small>${summary(tab)} · <b data-left="${id}">${label(tab)}</b></small></span>
        ${global ? `<em>${online ? 'Recover' : 'Offline'}</em>` : icon('bring')}</button>
      <button data-end="${id}" ${online ? '' : 'disabled'} aria-label="End ${tab.name} permanently" title="End now…">${icon('close')}</button></div>`;
  }
  function cards(parked) {
    shelf.innerHTML = '<button data-find-parked title="Search parked tabs on every machine">All parked ↗</button>' + parked.map(tab => parkedCard(tab)).join('');
  }
  let timer;
  function schedule() {
    clearTimeout(timer);
    let next = Infinity;
    for (const tab of holds) next = Math.min(next, tab.shelved.deadline);
    for (const bay of bays) next = Math.min(next, bay.stopAt ?? Infinity);
    if (next === Infinity) return;
    // Only visible clocks need second ticks. A blocked transaction waits for explicit review.
    const cadence = document.hidden || (shelf.hidden && $('bayState').hidden && !$('paneResults')?.checkVisibility()) ? 2147483647 : 1000;
    timer = setTimeout(tick, Math.min(cadence, Math.max(1, next - performance.now())));
  }
  function bayLabel(bay) {
    if (!bay.host.online) return 'Offline · occupancy unknown';
    if (bay.stopped) return 'Stopped · checkpoint verified · files retained';
    if (bay.stopAt != null) return bay.stopAt === Infinity ? 'Empty · keep running' : `Empty · checkpoint & stop in ${clock(bay.stopAt)}`;
    return 'Running · occupied';
  }
  function newBay(binding, name, mode, root) {
    const bay = {id:crypto.randomUUID(), checkout:binding, name, host:binding.host, stopped:true, mode, root,
      grace:preferences.bay_empty_seconds, history:[], receipts:[]};
    bay.original = checkout.project(binding,root);
    bay.files = mode === 'copy' ? checkout.copy(bay.original,bay) : bay.original;
    bay.base = checkout.note(bay.original);
    checkpoint(bay,'Beginning');
    bays.add(bay);
    return bay;
  }
  function checkpoint(bay,label) {
    bay.history.unshift({label, value:checkout.note(bay.files), seq:bay.history.length});
  }
  function environments(binding) {
    return [...bays].filter(bay => bay.checkout === binding);
  }
  function checkBays() {
    if (!bays.size) return;
    const live = new Set();
    for (const p of panes.values()) if (p.bay) live.add(p.bay);
    for (const bay of bays) {
      if (live.has(bay) && bay.stopped) {
        bay.grace = preferences.bay_empty_seconds;
        bay.stopped = false;
      }
      if (!bay.host.online || live.has(bay) || bay.stopped || bay.startedEmpty) bay.stopAt = null;
      else {
        bay.stopAt ??= until(bay.grace);
        if (performance.now() >= bay.stopAt) {
          checkpoint(bay,'Empty stop');
          bay.stopped = true;
          bay.stopAt = null;
        }
      }
    }
    const p = current(), el = $('bayState');
    const recent = p.tab.space.lastBay;
    const bay = p.bay || (recent && (p.tab.empty || recent.stopAt != null || recent.stopped) && recent);
    el.hidden = !bay;
    if (bay) el.textContent = `${p.bay ? 'Bay' : 'Recent Bay'} · ${bay.name} on ${bay.host.name} · ${bayLabel(bay)} · ${navigationSettings.duration(bay.grace)} empty grace`;
  }
  function tick() {
    const now = performance.now();
    let changed = false;
    for (const tab of holds) {
      const hold = tab.shelved;
      if (now >= hold.deadline) {
        const blocked = !tab.space.host.online || risk(tab.panes) || signature(tab) !== hold.signature;
        if (blocked) {
          hold.blocked = 'Review needed';
          hold.deadline = Infinity;
        } else {
          finish(tab);
          changed = true;
          continue;
        }
      }
      for (const text of document.querySelectorAll(`[data-left="${tab.last.id}"]`)) text.textContent = label(tab);
    }
    if (changed) {
      redraw();
      if ($('modal').open) $('findPane')?.dispatchEvent(new Event('input'));
    }
    checkBays();
    schedule();
  }
  document.addEventListener('visibilitychange',tick);
  function dispose(p) {
    p.ended = true;
    mail.retire(p);
    if (p.state) workers.splice(workers.indexOf(p),1);
    panes.delete(p.id);
    retire(p);
  }
  function finish(tab) {
    holds.delete(tab);
    const tabs = tab.space.tabs;
    tabs.splice(tabs.indexOf(tab),1);
    for (const p of tab.panes) dispose(p);
    if ($('resolve')?.dataset.ending === String(tab.last.id)) $('modal').close();
    tell(`${tab.name} ended · Files kept`);
  }
  function restore(p) {
    const tab = p.tab;
    if (!holds.has(tab)) return !p.ended;
    if (performance.now() >= tab.shelved.deadline) tick();
    if (p.ended) return false;
    holds.delete(tab);
    tab.shelved = null;
    $('tabNotice').hidden = true;
    schedule();
    return true;
  }
  function parkTime(value) {
    const unlimited = value === 'unlimited';
    return `<section class="parkTime" aria-label="Parking duration">
      <div class="parkHeading"><strong>Park for</strong><small>This time only</small></div>
      <div class="navSwitch" role="group" aria-label="Park for">
        <button data-hold="default" aria-pressed="true">${navigationSettings.duration(value)} · Default</button>
        ${unlimited ? '' : '<button data-hold="unlimited" aria-pressed="false">Unlimited</button>'}
        <button data-hold="custom" aria-pressed="false">Custom</button>
      </div>
      <div id="customHold" hidden>
        ${durationStepper('parkAmount', 'Parking duration', 30)}
        <div class="navSwitch" role="group" aria-label="Time unit">
          <button data-unit="1" aria-pressed="false">Sec</button>
          <button data-unit="60" aria-pressed="true">Min</button>
          <button data-unit="3600" aria-pressed="false">Hr</button>
        </div>
      </div>
      <small id="parkOutcome" role="status"></small>
    </section>`;
  }
  function bindParkTime(value) {
    const amount = $('parkAmount'), controls = amount.closest('.parkTime');
    let selection = 'default', unit = 60;
    function update() {
      const custom = selection === 'custom';
      $('customHold').hidden = !custom;
      amount.disabled = !custom;
      amount.max = Math.floor(2147483647 / unit);
      syncDurationStepper(amount);
      const seconds = custom ? amount.valueAsNumber * unit : selection === 'default' ? value : 'unlimited';
      const invalid = custom && !amount.validity.valid;
      $('resolve').disabled = invalid;
      $('parkOutcome').textContent = invalid ? `Enter a whole number from 1 to ${amount.max}.` :
        seconds === 'unlimited' ? 'No automatic end. Recover any time, or choose × in Parked to end it.' :
        `Recover within ${navigationSettings.duration(seconds)}. At expiry, sessions end and unsaved text is lost.`;
      return seconds;
    }
    controls.onclick = e => {
      const button = e.target.closest('button');
      if (!button) return;
      if (button.dataset.step) return stepDuration(button);
      for (const item of button.parentElement.children) item.setAttribute('aria-pressed', item === button);
      if (button.dataset.hold) selection = button.dataset.hold;
      else unit = Number(button.dataset.unit);
      update();
      if (button.dataset.hold === 'custom') amount.select();
    };
    amount.oninput = update;
    update();
    return update;
  }
  function review(tab, pane, ending = false) {
    const {space} = tab;
    if (!space.host.online) return dialog('Machine offline','<p>Reconnect to verify the session before closing this view.</p>','machines');
    const group = pane ? [pane] : tab.panes;
    const issues = issuesFor(group);
    const defaultTime = preferences.park_seconds;
    const parking = !pane && !ending;
    const hasBrowser = group.some(p => p.kind === 'Browser');
    const hasTerminal = group.some(p => p.state || p.kind === 'Shell');
    const blocked = group.some(linked) ? 'Remove linked panes from Focus first. This never stops their sessions.' : group.some(p=>mail.pending(p)) ? 'Resolve pending deliveries first. Recover the tab to review them.' : '';
    const consequence = pane ? 'This removes just this pane and ends its session now. It cannot be recovered. To keep all panes together, cancel and park the tab instead.' :
      ending ? 'End these sessions now. Their unsent text, local notes and layout cannot be recovered.' :
      `Parking hides this tab. Recover its layout in <strong>All tabs → Parked</strong>.${hasTerminal ? ' Like detaching in tmux, it leaves your shell and jobs running. Choose Unlimited for no deadline.' : ''}`;
    const proof = signature(tab);
    const affected = new Set(group.map(p=>p.bay).filter(Boolean));
    dialog(pane ? `Remove ${pane.name}?` : ending ? `End ${tab.name} permanently?` : 'Park this tab?', `<div class="reviewTab"><small>${space.host.name} / ${space.name} / ${tab.name}</small>
      ${group.map(p=>`<div>${mark(p)}<strong>${p.name}</strong><small>${p.bay ? `Bay · ${esc(p.bay.name)} · ` : ''}${p.web?'Local document':flag(p)||(p.kind==='Shell'?'Shell open':'Local browser')}${dirty(p)?' · Unsent draft':''}${p.notes?.length || p.evidence?.length?' · Local notes':''}${linked(p)?' · In Focus':''}</small></div>`).join('')}
      ${issues ? `<p class="tabWarn">${tab.checkout.name} · ${issues}</p>` : ''}<p>${blocked || consequence}</p>
      ${parking && !blocked ? parkTime(defaultTime) : ''}
      ${parking && hasBrowser ? '<small>Browser views reopen with this tab. They don’t run inside a shell or keep Bay awake. Save unfinished forms first.</small>' : ''}
      <small>Files and Git changes stay. Other tabs keep running.</small>
      ${[...affected].map(bay=>`<small>Bay · ${esc(bay.name)}: ${bay.grace==='unlimited'?'keep running when empty':`stop only after ${navigationSettings.duration(bay.grace)} empty`}.</small>`).join('')}
      <div class="resolution"><button data-close autofocus>Cancel</button>${blocked?'':`<button id="resolve" ${ending || pane?`data-ending="${tab.last.id}"`:''}>${pane?'Remove pane':ending?'End now':'Park tab'}</button>`}</div></div>`,'space-tabs');
    if (!$('resolve')) return;
    const readTime = parking && bindParkTime(defaultTime);
    $('resolve').onclick = () => {
      const seconds = parking && readTime();
      if ($('resolve').disabled) return;
      $('modal').close();
      if (!space.tabs.includes(tab) || signature(tab)!==proof || !space.host.online || risk(group)) return tell('State changed · review again');
      if (pane) {
        const i = tab.panes.indexOf(pane);
        tab.panes.splice(i,1);
        if (tab.last === pane) tab.last = tab.panes[Math.min(i,tab.panes.length-1)];
        dispose(pane);
        visit(tab.last,false);
        return;
      }
      if (ending) {
        finish(tab);
        redraw();
        return;
      }
      tab.shelved = {deadline:until(seconds), signature:proof};
      holds.add(tab);
      space.showShelf = true;
      if (space.last === tab) {
        const i = space.tabs.indexOf(tab);
        space.last = space.tabs.slice(0,i).findLast(t=>!t.shelved) || space.tabs.find(t=>!t.shelved) || landing(space);
      }
      if (current().tab === tab) visit(space.last.last,false);
      else redraw();
      tell(`${tab.name} · Parked`,()=>visit(tab.last,false),'Recover');
    };
  }
  document.addEventListener('click', e => {
    const button = e.target.closest('.parkCard button');
    if (!button) return;
    const p = panes.get(+(button.dataset.end || button.dataset.recover));
    if (!p?.tab.shelved) return;
    if (button.dataset.end) review(p.tab,null,true);
    else {
      $('modal').close();
      visit(p);
    }
  });
  return {cards, parkedCard, restore, newBay, environments, checkpoint, schedule, library:host=>[...bays].filter(bay=>bay.host===host),
    park:tab=>review(tab), closePane:p=>review(p.tab,p.tab.panes.length > 1 ? p : null), refresh() { checkBays(); schedule(); }};
}
