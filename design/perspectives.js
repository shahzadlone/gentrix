'use strict';

// A perspective changes the index into the workspace, never the workspace itself.
const perspectives = (() => {
  const views = {
    projects: ['Projects', 'layers', 'Browse tasks under the project they belong to.'],
    sessions: ['Sessions', 'Terminal', 'Find a workspace by machine and branch. Return to its last tab.'],
    tasks: ['Tasks', 'Review', 'See what’s waiting, running or ready for review across projects.'],
    agents: ['Agents', 'agent', 'Open a harness thread or jump directly to one of its delegates.'],
    custom: ['Custom', 'tune', 'Put requests first, then organize the rest your way.'],
  };
  const bases = { projects: 'Project', sessions: 'Session', tasks: 'Status', hosts: 'Machine' };
  const key = 'gentrix.navigation.1';
  const initial = { view: 'custom', base: 'projects', priority: true, details: true };
  const requested = new URLSearchParams(location.search).get('navigation');
  const demo = requested !== null;
  let saved = { ...initial };
  let state, stored = false;
  try {
    const value = JSON.parse(localStorage.getItem(key));
    if (Object.hasOwn(views, value?.view) && Object.hasOwn(bases, value.base) &&
        typeof value.priority === 'boolean' && typeof value.details === 'boolean') {
      saved = value;
      stored = true;
    }
  } catch { /* The preview remains available without browser storage. */ }

  function reset() {
    state = { ...saved };
    if (Object.hasOwn(views, requested)) state.view = requested;
    if (!demo) return;
    $('compareNav').hidden = false;
    $('compareNav').innerHTML = `<div class="row mode-strip" role="group" aria-label="Compare navigation">${Object.entries(views).map(([key, [name, glyph]], i) =>
      `<button class="row" data-mode="${key}"><span>${'ABCDE'[i]}</span>${icon(glyph)}${name}</button>`).join('')}</div>
      <div class="row mode-commands"><a class="accent" href="spaces.html" target="_blank" rel="noopener">Spaces ↗</a><button class="row" id="tuneNav">${icon('tune')}Tune E</button><button class="btn primary" id="saveNav"></button></div>
      <div class="mode-caption" role="status"></div>`;
    $('compareNav').onclick = event => {
      const el = event.target.closest('button');
      if (!el) return;
      if (el.id === 'saveNav') return save();
      if (el.id === 'tuneNav') return menu(true);
      switchTo(el.dataset.mode);
    };
    updateBar();
  }
  function reveal() {
    if (drawer.matches) $('app').classList.add('open');
    else $('app').classList.remove('collapsed');
  }
  function sample() {
    if (!demo) return;
    openScene('work');
    const t = currentTask();
    workTargets.childOf(t, t.active, 'Codex', 'Check the hero at phone width.');
    workTargets.childOf(t, t.active, 'Pi', 'Review the title contrast against bright skies.');
    renderBar();
    reveal();
  }
  function updateBar() {
    if (!demo) return;
    for (const btn of $('compareNav').querySelectorAll('[data-mode]')) {
      btn.setAttribute('aria-pressed', btn.dataset.mode === state.view);
    }
    const selected = stored && saved.view === state.view && (state.view !== 'custom' ||
      (state.base === saved.base && state.priority === saved.priority && state.details === saved.details));
    $('saveNav').textContent = selected ? 'Saved default' : 'Make default';
    $('saveNav').disabled = selected;
    const summary = state.view === 'custom' ? `${state.priority ? 'Needs you first · ' : ''}By ${bases[state.base].toLowerCase()} · ${state.details ? 'Detailed' : 'Compact'}` : views[state.view][2];
    $('compareNav').querySelector('.mode-caption').textContent = `${summary}  ·  ${stored ? 'Saved' : 'Suggested'}: ${views[saved.view][0]}`;
  }
  function switchTo(view) {
    state.view = view;
    folded.clear();
    if (demo) {
      const url = new URL(location.href);
      url.searchParams.set('navigation', view);
      history.replaceState(null, '', url);
      updateBar();
    }
    reveal();
    renderTree();
    $('tree').scrollTop = 0;
  }
  function save() {
    try { localStorage.setItem(key, JSON.stringify(state)); }
    catch {
      const message = 'Storage unavailable · preview only';
      if (demo) $('compareNav').querySelector('.mode-caption').textContent = message;
      else $('notice').textContent = message;
      return;
    }
    saved = { ...state };
    stored = true;
    updateBar();
    $('notice').textContent = `${views[state.view][0]} saved for this browser`;
  }
  function menu(customOnly = false) {
    const choices = Object.entries(views).map(([id, [name, glyph, desc]]) =>
      `<button class="choice" data-mode="${id}" aria-pressed="${state.view === id}">${icon(glyph)}<span>${name}<small>${desc}</small></span><span class="end">${icon(state.view === id ? 'check' : 'right')}</span></button>`).join('');
    modal(customOnly ? 'Tune E · Custom' : 'Sidebar view', `<div id="navOptions">
      ${customOnly ? '' : choices}
      <form id="mixNav" ${!customOnly && state.view !== 'custom' ? 'hidden' : ''}>
        <h3>Group tasks by</h3><div class="base-grid">${Object.entries(bases).map(([id, name]) =>
          `<label><input type="radio" name="base" value="${id}" ${state.base === id ? 'checked' : ''}><span>${icon(views[id]?.[1] || 'server')} ${name}</span></label>`).join('')}</div>
        <label><input type="checkbox" name="priority" ${state.priority ? 'checked' : ''}> Move pending requests to Needs you</label>
        <label><input type="checkbox" name="details" ${state.details ? 'checked' : ''}> Show details below names</label>
        <div class="row actions"><button type="reset" class="btn ghost">Suggested</button><button class="btn primary end">Preview E</button></div>
      </form>
      ${customOnly ? '' : '<div class="row nav-links"><a href="studio.html?navigation" target="_blank" rel="noopener">Compare A–E ↗</a><button class="btn end" id="defaultView">Save current view</button></div>'}
    </div>`);
    const form = $('mixNav');
    $('navOptions').onclick = event => {
      const mode = event.target.closest('[data-mode]')?.dataset.mode;
      if (mode === 'custom') { form.hidden = false; form.scrollIntoView({ block: 'nearest' }); }
      else if (mode) { $('modal').close(); switchTo(mode); }
      if (event.target.id === 'defaultView') { $('modal').close(); save(); }
    };
    form.onreset = event => {
      event.preventDefault();
      for (const key of ['priority','details']) form.elements[key].checked = initial[key];
      form.elements.base.value = initial.base;
    };
    form.onsubmit = event => {
      event.preventDefault();
      state.base = form.elements.base.value;
      state.priority = form.elements.priority.checked;
      state.details = form.elements.details.checked;
      $('modal').close();
      switchTo('custom');
    };
  }

  function tree() {
    const custom = state.view === 'custom';
    const base = custom ? state.base : state.view;
    const buckets = new Map();
    function row(group, glyph, action, active, symbol, label, detail, tag = '') {
      if (!buckets.has(group)) buckets.set(group, { glyph, rows: [] });
      buckets.get(group).rows.push(`<button data-act="${action}" class="task" aria-current="${active}" title="${esc(label)} · ${esc(detail)}">
        <span class="${paths[symbol] ? symbol : ''}">${icon(symbol)}</span><span class="clip">${esc(label)}</span><time>${esc(tag)}</time><small class="clip">${esc(detail)}</small></button>`);
    }
    const priority = custom && state.priority;
    if (priority) for (const task of inbox()) {
      row('Needs you', 'Waiting', 'inboxTask:' + tasks.indexOf(task), task === currentTask(), 'Waiting', task.name, `${task.project} · ${task.host}`, task.age);
    }
    const indexes = tasks.map((_, i) => i);
    if (base === 'tasks') {
      const order = ['Waiting', 'Review', 'Running', 'Offline', 'Recorded'];
      indexes.sort((a,b) => order.indexOf(status(tasks[a])) - order.indexOf(status(tasks[b])));
    }
    for (const i of indexes) {
      const task = tasks[i], active = i === current;
      const { host, name, project, branch, agent, age } = task;
      const statusKey = status(task);
      const description = statusKey === 'Waiting' ? 'Needs you' : statusKey;
      if (priority && statusKey === 'Waiting') continue;
      if (base === 'agents') {
        const work = task.tabs?.find(tab => tab.kind === 'Work');
        if (agent !== 'Shell') row(name, 'layers', 'inboxTask:' + i, active && task.active === work,
          'harness:' + agent, agent, `${project} · ${host}`, work?.atShell ? 'At shell' : description);
        for (const tab of task.tabs || []) if (tab.kind === 'Agent') {
          const parent = task.tabs.find(t => t.id === tab.parentId);
          const sub = parent ? `From ${parent.agent} · ${host}` : `${project} · ${host}`;
          row(name, 'layers', 'switchTab:' + tab.id, active && task.active === tab, 'harness:' + tab.agent,
            taskTabs.title(tab), sub, tab.atShell ? 'At shell' : `T${tab.id}`);
        }
      } else if (base === 'sessions') {
        const tab = task.active;
        row(host, 'server', 'task:' + i, active, tab ? taskTabs.symbol(tab) : agent === 'Shell' ? 'Terminal' : 'harness:' + agent,
          branch, `${project} · ${name}`, statusKey === 'Offline' ? 'Offline' : tab ? `${task.tabs.length} tab${task.tabs.length === 1 ? '' : 's'}` : age);
      } else if (base === 'tasks') {
        row(description, statusKey, 'task:' + i, active, agent === 'Shell' ? 'Terminal' : 'harness:' + agent,
          name, `${project} · ${host}`, age);
      } else {
        const byHost = base === 'hosts';
        row(byHost ? host : project, byHost ? 'server' : 'layers', 'task:' + i, active, statusKey, name,
          `${byHost ? project : agent} · ${description}${byHost ? '' : ' · ' + host}`, age);
      }
    }
    $('groupLabel').textContent = views[state.view][0];
    const el = $('tree');
    el.dataset.view = state.view;
    el.classList.toggle('brief', custom && !state.details);
    el.groups = [...buckets.keys()];
    el.innerHTML = el.groups.map((group, i) => {
      const { glyph, rows } = buckets.get(group);
      const closed = folded.has(group);
      return `<div class="group"><button class="row group-title" data-act="fold:${i}" aria-expanded="${!closed}"><span class="project-icon ${glyph === 'Waiting' ? 'amber' : 'accent'}">${icon(glyph)}</span><span class="clip">${esc(group)}</span><span class="end">${rows.length} ${icon(closed ? 'right' : 'down')}</span></button>${closed ? '' : rows.join('')}</div>`;
    }).join('');
  }
  return { reset, sample, tree, menu, demo, label: () => views[state.view][0] };
})();
