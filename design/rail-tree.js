'use strict';

function createRail({ hosts, workers, icon, mark, flag, waiting, source, hostOf, map, preview }) {
  const spaces = document.getElementById('spaces');
  const agents = document.getElementById('agents');
  const disclosures = new Map();
  let state, destination;

  function reveal(p) {
    hostOf(p).folded = false;
    for (let parent = p.parent; parent; parent = parent.parent) {
      let count = 0;
      for (const worker of workers) if (worker.parent === parent) count++;
      disclosures.set(parent.id, { count, expanded: true });
    }
    destination = p;
  }

  function machine(host, index) {
    const current = !state.focus && host === hostOf(state.active);
    const status = !host.online ? 'Offline' : host.local ? 'Local' : 'Remote';
    const rows = host.spaces.map(space => {
      const last = space.last.last;
      const open = space.tabs.filter(t => !t.shelved).length;
      const parked = space.tabs.length - open;
      const tabs = `${open} tab${open === 1 ? '' : 's'}${parked ? ` · ${parked} parked` : ''}`;
      return `<button data-open="${last.id}" aria-current="${current && space === state.active.tab.space}" ${host.online ? '' : 'disabled'}
        aria-label="${space.name} · ${space.branch} · ${tabs} · ${host.name}" title="${space.name} · ${space.branch} · ${tabs} · Last tab: ${last.tab.name}">
        ${last.tab.empty ? icon('folder') : map(last)}<strong>${space.name}</strong><small class="rail-branch">${space.branch}</small><span class="rail-tabs">${open}${parked ? ` +${parked}` : ''}</span></button>`;
    }).join('');
    return `<div class="rail-host${current ? ' rail-trail' : ''}">
      <button data-host="${index}" aria-expanded="${!host.folded}">${icon('arrow')}<strong>${host.name}</strong>
        <small class="rail-connection" data-online="${host.online}">${status}</small></button>
      <div class="rail-branches">${rows}</div></div>`;
  }

  function addButton(p, included) {
    const action = included ? 'Already in Focus' : hostOf(p).online ? 'Add to Focus' : 'Offline';
    const label = `${action} · ${p.kind} · ${p.name}`;
    const check = '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="m5 12 4 4L19 6"/></svg>';
    return `<button data-add="${p.id}" title="${label}" aria-label="${label}" aria-pressed="${included}" ${included || !hostOf(p).online ? 'disabled' : ''}>
      ${included ? check : icon('bring')}</button>`;
  }

  function roster(list, view, folds) {
    function row(p) {
      const { active, focus, mode } = view;
      const included = focus?.has(p);
      const host = hostOf(p);
      const status = flag(p);
      const parent = p.parent ? ` · Sub-agent of ${p.parent.kind} · ${p.parent.name}` : '';
      const editor = p.writer === 'focus' ? 'Focus' : included ? 'Home' : '';
      const label = `${p.kind} · ${p.name} · ${source(p)} · ${status}${parent}${editor ? ` · Edit in ${editor}` : ''}`;
      const access = editor ? `<span class="rail-editor">Edit: ${editor}</span>` : '';
      const badge = `<span class="rail-status" data-status="${status}">${status}</span>`;
      const name = `<strong>${p.name}</strong>`;
      const child = mode === 'inbox' && p.parent;
      const via = child ? `<span class="parent-tag">${icon('child')}Sub-agent</span>` : '';
      const detail = `<span class="rail-task"><span>${name}${access}</span>
            <span><small>${p.kind} · ${host.name}</small>${mode === 'inbox' ? via : badge}</span>
            ${child ? `<small class="parent-task">${p.parent.kind} · ${p.parent.name}</small>` : ''}</span>`;
      return `<div class="agent" data-agent="${p.id}">
        <button data-open="${p.id}" aria-keyshortcuts="Shift+F" aria-current="${!focus && active === p}" aria-label="${label}" ${focus && !included && host.online ? 'draggable="true"' : ''}>
          ${mark(p)}${detail}</button>${focus ? addButton(p, included) : ''}</div>`;
    }

    if (view.mode === 'inbox') return inbox(view.needsOnly ? list.filter(waiting) : list);
    const groups = Map.groupBy(list, p => p.parent && !p.parent.ended ? p.parent : null);
    const urgent = new Set();
    for (const p of list) if (waiting(p)) {
      for (let q=p; q && !urgent.has(q); q=q.parent) urgent.add(q);
    }
    function family(parent) {
      const children = groups.get(parent);
      if (!children) return view.needsOnly && !waiting(parent) ? '' : row(parent);
      const requests = children.filter(p=>urgent.has(p));
      const showParent = !view.needsOnly || waiting(parent);
      if (view.needsOnly && !requests.length) return showParent ? row(parent) : '';
      const head = showParent ? row(parent) : `<div class="rail-origin">${mark(parent)}<span>${parent.kind} · ${parent.name}</span></div>`;
      const count = children.length;
      const other = count - requests.length;
      const saved = folds?.get(parent.id);
      const expanded = saved?.count === count ? saved.expanded : count <= 4;
      // A disclosure can hide routine work, never a request for input.
      const summary = `<span>${count} worker${count === 1 ? '' : 's'}</span>${requests.length ? `<span class="rail-waiting">${requests.length} waiting</span>` : ''}`;
      const toggle = !other ? `<div class="rail-summary">${summary}</div>` :
        `<button data-family="${parent.id}" data-count="${count}" aria-expanded="${expanded}" class="rail-summary">
          ${icon('arrow')}${summary}<span class="rail-more">${expanded ? `Hide ${other}` : `Show ${other} more`}</span></button>`;
      const rest = !view.needsOnly && expanded ? children.filter(p => !urgent.has(p)).map(family).join('') : '';
      return `<div role="group" aria-label="${parent.kind} · ${parent.name}">${head}
        <div class="rail-branches">${view.needsOnly ? '' : toggle}${requests.map(family).join('')}${rest}</div></div>`;
    }

    function tree() {
      return (groups.get(null) ?? []).map(family).join('');
    }

    function inbox(items) {
      const groups = Map.groupBy(items, flag);
      const rank = status => status === 'Needs you' ? -1 : status === 'Offline' ? 1 : 0;
      return [...groups].sort(([a], [b]) => rank(a) - rank(b)).map(([status, group]) => {
        return `<div role="group" aria-label="${status}"><div class="rail-inbox" data-status="${status}">${status} <span>${group.length}</span></div>
          ${group.map(row).join('')}</div>`;
      }).join('');
    }

    return tree();
  }

  function renderAgents() {
    agents.dataset.mode = state.mode;
    const rows = roster(workers, state, disclosures);
    agents.innerHTML = rows || `<p class="rail-empty">${state.needsOnly ? 'No requests waiting.' : 'No agents.'}</p>`;
  }

  function render(next) {
    const reset = next.mode !== state?.mode || next.needsOnly !== state?.needsOnly;
    state = next;
    spaces.innerHTML = hosts.map(machine).join('');
    renderAgents();
    if (reset) agents.scrollTop = 0;
    if (destination) {
      spaces.querySelector('[aria-current=true]')?.scrollIntoView({ block: 'nearest' });
      agents.querySelector(`[data-agent="${destination.id}"]`)?.scrollIntoView({ block: 'nearest' });
      destination = null;
    }
  }

  spaces.addEventListener('click', event => {
    const button = event.target.closest('[data-host]');
    if (!button) return;
    const host = hosts[button.dataset.host];
    host.folded = !host.folded;
    button.setAttribute('aria-expanded', !host.folded);
    preview(null);
  });
  agents.addEventListener('click', event => {
    const button = event.target.closest('[data-family]');
    if (!button) return;
    const id = Number(button.dataset.family);
    disclosures.set(id, { count: Number(button.dataset.count), expanded: button.getAttribute('aria-expanded') !== 'true' });
    preview(null);
    renderAgents();
    agents.querySelector(`[data-family="${id}"]`).focus({ preventScroll: true });
  });
  return { render, reveal, sample: (list, mode) => roster(list, { mode, active: list[0] }) };
}
