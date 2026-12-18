'use strict';

// Page-local model of a keeper. A deadline belongs to the reviewed hold, not a render or an Undo toast.
function createRecovery({panes, workers, preferences, engine, checkout, focus, mail, visit, dialog, landing, retire, redraw, tell, map, mark, flag, summary, icon, current}) {
  const holds = new Set(), bays = new Set();
  const shelf = $('tabShelf');
  const until = seconds => seconds === 'unlimited' ? Infinity : performance.now() + seconds * 1000;
  function clock(deadline) {
    if (deadline === Infinity) return 'Unlimited';
    const n = Math.max(0, Math.ceil((deadline - performance.now()) / 1000));
    return `${Math.floor(n/60)}:${String(n%60).padStart(2,'0')}`;
  }
  const linked = p => focus.tab.panes.includes(p);
  const dirty = p => !!(p.line || p.draft);
  const risk = group => group.some(p => linked(p) || mail.pending(p));
  const signature = tab => JSON.stringify([checkout.inspect(tab.checkout), ...tab.panes.map(p => [p.id,p.state,p.atShell,p.draft,p.line,p.notes?.length,p.evidence?.length])]);
  const label = tab => tab.shelved.blocked || (tab.shelved.detached ? 'Detached' : clock(tab.shelved.deadline));
  function cards(parked) {
    shelf.innerHTML = '<small>Parked</small>' + parked.map(tab => `<div class="parkCard">
      <button data-open="${tab.last.id}" title="Restore ${tab.name}">${map(tab.last)}<span>${tab.name}<small>${summary(tab)} · <b data-left="${tab.last.id}">${label(tab)}</b></small></span>${icon('bring')}</button>
      <button data-end="${tab.last.id}" aria-label="End ${tab.name} permanently" title="End now…">${icon('close')}</button></div>`).join('');
  }
  let timer;
  function schedule() {
    clearTimeout(timer);
    let next = Infinity;
    for (const tab of holds) next = Math.min(next, tab.shelved.deadline);
    for (const bay of bays) next = Math.min(next, bay.stopAt ?? Infinity);
    if (next === Infinity) return;
    // Only visible clocks need second ticks. A blocked transaction waits for explicit review.
    const cadence = document.hidden || (shelf.hidden && $('bayState').hidden) ? 2147483647 : 1000;
    timer = setTimeout(tick, Math.min(cadence, Math.max(1, next - performance.now())));
  }
  function bayLabel(bay) {
    if (!bay.host.online) return 'Offline · occupancy unknown';
    if (bay.stopped) return 'Stopped · checkpoint verified · files retained';
    if (bay.stopAt != null) return bay.stopAt === Infinity ? 'Empty · keep running' : `Empty · checkpoint & stop in ${clock(bay.stopAt)}`;
    return 'Running · occupied';
  }
  function checkBays() {
    for (const bay of bays) {
      let busy = false;
      for (const p of panes.values()) {
        if (p.tab.checkout === bay && (p.kind === 'Shell' || p.state)) { busy = true; break; }
      }
      if (busy && bay.stopped) {
        bay.grace = preferences.bay_empty_seconds;
        bay.stopped = false;
      }
      if (!bay.host.online || busy || bay.stopped) bay.stopAt = null;
      else {
        bay.stopAt ??= until(bay.grace);
        if (performance.now() >= bay.stopAt) {
          bay.stopped = true;
          bay.stopAt = null;
        }
      }
    }
    const bay = current().tab.checkout, el = $('bayState');
    el.hidden = !bays.has(bay);
    if (!el.hidden) el.textContent = `Bay study · ${bayLabel(bay)} · This run: ${navigationSettings.duration(bay.grace)} empty grace`;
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
      const text = shelf.querySelector(`[data-left="${tab.last.id}"]`);
      if (text) text.textContent = label(tab);
    }
    if (changed) redraw();
    checkBays();
    schedule();
  }
  document.addEventListener('visibilitychange',tick);
  function finish(tab) {
    holds.delete(tab);
    const tabs = tab.space.tabs;
    tabs.splice(tabs.indexOf(tab),1);
    for (const p of tab.panes) {
      p.ended = true;
      mail.retire(p);
      if (p.state) workers.splice(workers.indexOf(p),1);
      panes.delete(p.id);
      retire(p);
    }
    if ($('resolve')?.dataset.ending === String(tab.last.id)) $('modal').close();
    tell(`${tab.name} ended · Files kept`);
  }
  function restore(p) {
    const tab = p.tab;
    if (!holds.has(tab)) return !p.ended;
    if (performance.now() >= tab.shelved.deadline) tick();
    if (p.ended) return false;
    const {split} = tab.shelved;
    holds.delete(tab);
    tab.shelved = null;
    $('tabNotice').hidden = true;
    if (split && tab.space.tabs.includes(split.home) && !split.home.shelved) {
      tab.space.tabs.splice(tab.space.tabs.indexOf(tab),1);
      p.tab = split.home;
      engine.rejoin(p,split);
    }
    schedule();
    return true;
  }
  function review(tab, pane, after, ending = false) {
    const {space} = tab;
    if (!space.host.online) return dialog('Machine offline','<p>Reconnect to verify the session before closing this view.</p>','machines');
    const group = pane ? [pane] : tab.panes;
    const issues = checkout.inspect(tab.checkout);
    const seconds = preferences.close_seconds;
    const name = pane ? 'pane' : 'tab';
    const blocked = group.some(linked) ? 'Remove linked panes from Focus first. This never stops their sessions.' : group.some(p=>mail.pending(p)) ? 'Resolve pending deliveries first. Restore the session to review them.' : '';
    const consequence = ending ? 'End these sessions now. Their unsent text, local notes and layout cannot be recovered.' : seconds === 'unlimited' ? 'Keep sessions and drafts on the shelf until you explicitly end them.' : `Restore within ${navigationSettings.duration(seconds)}. After that these sessions end and unsent text, local notes and layout are discarded.`;
    const proof = signature(tab);
    dialog(ending ? `End ${tab.name} permanently?` : `Close this ${name}?`, `<div class="reviewTab"><small>${space.host.name} / ${space.name} / ${tab.name}</small>
      ${group.map(p=>`<div>${mark(p)}<strong>${p.name}</strong><small>${p.web?'Handbook':flag(p)||(p.kind==='Shell'?'Shell open':'Preview')}${dirty(p)?' · Unsent draft':''}${p.notes?.length || p.evidence?.length?' · Local notes':''}${linked(p)?' · In Focus':''}</small></div>`).join('')}
      ${issues ? `<p class="tabWarn">${tab.checkout.name} · ${issues}</p>` : ''}<p>${blocked || consequence}</p>
      <p>Checkout files and Git changes stay. Other tabs keep running.${bays.has(tab.checkout)?` Empty Bay: ${tab.checkout.grace==='unlimited'?'keep running':`checkpoint and stop after ${navigationSettings.duration(tab.checkout.grace)}`}.`:''}</p>
      <div class="resolution"><button data-close autofocus>Cancel</button>${!ending?'<button id="detachTab" title="Keep running without a deadline">Detach</button>':''}${blocked?'':`<button id="resolve" ${ending?`data-ending="${tab.last.id}"`:''}>${ending?'End now':'Park '+name}</button>`}</div></div>`,'space-tabs');
    function accept(detached) {
      $('modal').close();
      if (!space.tabs.includes(tab) || signature(tab)!==proof || !space.host.online || (!detached && risk(group))) return tell('State changed · review again');
      if (ending) {
        finish(tab);
        redraw();
        return;
      }
      let held = tab, split;
      const i = space.tabs.indexOf(tab);
      if (pane && tab.panes.length>1) {
        split = engine.separate(pane);
        held = {name:pane.name,checkout:tab.checkout,space,last:pane,panes:[pane]};
        pane.tab = held;
        space.tabs.splice(i+1,0,held);
      }
      held.shelved = {deadline:detached ? Infinity : until(seconds), detached, split, signature:signature(held)};
      holds.add(held);
      space.showShelf = true;
      if (space.last === held) space.last = space.tabs.slice(0,i).findLast(t=>!t.shelved) || space.tabs.find(t=>!t.shelved) || landing(space);
      if (after) after();
      else if (current().tab === held) visit(space.last.last,false);
      else if (split && current().tab === tab) visit(current(),false);
      else redraw();
      tell(`${held.name} · ${detached?'Detached':'Parked'}`,()=>visit(held.last,false));
    }
    if ($('detachTab')) $('detachTab').onclick = () => accept(true);
    if ($('resolve')) $('resolve').onclick = () => accept(false);
  }
  shelf.onclick = e => {
    const button = e.target.closest('[data-end]');
    if (button) review(panes.get(+button.dataset.end).tab,null,null,true);
  };
  return {cards, restore, track(bay) { bay.grace = preferences.bay_empty_seconds; bays.add(bay); },
    park:(tab,after)=>review(tab,null,after), closePane:p=>review(p.tab,p), refresh() { checkBays(); schedule(); }};
}
