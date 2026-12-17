'use strict';

const harnessMarks = new Map([
  ['Gents', 'gents.png'], ['OMP', 'omp.svg'], ['Pi', 'pi.svg'], ['Claude Code', 'claudecode.svg'],
  ['Codex', 'codex.svg'], ['Gemini CLI', 'gemini.svg'], ['OpenCode', 'opencode.svg'],
  ['Muse', 'muse.svg'], ['Antigravity', 'antigravity.svg'], ['Cowork', 'claudecode.svg'], ['Grok', 'grok.svg'],
]);

// Presets remember the last tab for each role. A manual split can hold several of the same role.
const taskTabs = (() => {
  const kinds = {
    Terminal: ['Terminal', 'Terminal', 'Independent command history'],
    Changes: ['Diff', 'Changes', 'Unified or side by side'],
    Preview: ['Browser', 'Preview', 'Local interactive page'],
    Work: ['Work', 'Work', 'Original thread and requests'],
    Files: ['Files', 'file', 'Working selection'],
    Services: ['Services', 'link', 'Ports and routes'],
    Activity: ['Activity', 'layers', 'Task timeline'],
    Recovery: ['Recovery', 'undo', 'What survived?'],
    Agent: ['Agent', 'agent', 'Local prompt notebook'],
    Board: ['Design board', 'cube', 'App surface study'],
  };
  const harnesses = [...harnessMarks.keys()];
  let serial = 0;
  const symbol = (tab) => tab.atShell || tab.kind === 'Work' && tab.agent === 'Shell' ? 'Terminal' :
    tab.agent ? 'harness:' + tab.agent : kinds[tab.kind][1];
  const title = (tab) => (tab.atShell ? 'Shell · ' : '') + (tab.title || tab.name);
  function create(t, kind, agent) {
    const primary = !t.tabs.some((item) => item.kind === kind && item.primary);
    const name = agent || kinds[kind][0];
    const names = new Set(t.tabs.map(title));
    let label = name;
    for (let n = 2; names.has(label); n++) label = `${name} ${n}`;
    const tab = { id: ++serial, kind, primary, name: label, agent };
    if (kind === 'Work') tab.agent = t.agent;
    if (kind === 'Terminal' || tab.agent) tab.lines = [];
    if (kind === 'Agent' || kind === 'Changes') Object.assign(tab, { draft: '', notes: [] });
    t.tabs.push(tab);
    return tab;
  }
  const first = (t, kind) => t.tabs.find((tab) => tab.kind === kind) || create(t, kind);
  function select(t, tab) {
    paneWorkspace.place(t, tab);
    paneWindows.raise(t, tab);
    t.active = tab;
    t.slots[paneFor(tab.kind)] = tab;
  }
  function prepare(t) {
    if (!t.tabs) {
      t.tabs = [];
      t.slots = {};
      workTargets.identify(t);
      const start = current === 0 || t.newSpace ? workspaceSettings.startup() : 'Work';
      select(t, start.startsWith('agent:') ? create(t, 'Agent', start.slice(6)) : first(t, start));
      if (start === 'Preview' && ['Stack','Pair'].includes(layout)) layout = 'Studio';
    }
    if (!t.tree && layout !== 'Focus') {
      t.slots.work ||= first(t, 'Work');
      t.slots.term ||= first(t, 'Terminal');
      if (layout === 'Studio') t.slots.preview ||= first(t, 'Preview');
      if (layout !== 'Studio' && t.active.kind === 'Preview') select(t, t.slots.work);
    }
  }
  function strip(t) {
    const strip = $('tabStrip');
    strip.innerHTML = t.tabs.map((tab) => {
      const label = esc(title(tab));
      return `<button class="row strip-tab" data-act="switchTab:${tab.id}" aria-pressed="${tab === t.active}" aria-label="${label}" title="${label} · ${workTargets.address(t, tab)}">${icon(symbol(tab))}<span class="clip">${label}</span></button>`;
    }).join('');
    $('tabCount').textContent = tasks.reduce((total, task) => total + (task.tabs?.length || 0), 0);
    strip.querySelector('[aria-pressed=true]').scrollIntoView({ block: 'nearest', inline: 'nearest' });
    paneWorkspace.mark();
    renderTree();
  }
  function activate(tab, task = currentTask()) {
    const switching = task !== currentTask();
    const slot = paneFor(tab.kind);
    select(task, tab);
    if (switching) chooseTask(tasks.indexOf(task));
    else {
      inspector = '';
      if (slot === 'preview' && ['Pair','Stack'].includes(layout)) layout = 'Studio';
      renderBar();
      renderInspector();
      if (!tab.panel) renderPanes();
    }
    paneWorkspace.focus(tab);
  }
  function show(kind) { activate(first(currentTask(), kind)); }
  function add(kind, agent) {
    if (kind === 'Work') return show(kind);
    const t = currentTask();
    activate(create(t, kind, agent));
  }
  function catalog() {
    return tasks.flatMap((task) => (task.tabs || []).map((tab) => ({ task, tab })));
  }
  function close(task, tab, reopenMenu = true) {
    const index = task.tabs.indexOf(tab);
    if (task.tabs.length === 1) return;
    if (tab.kind === 'Preview') browserLab.close(tab);
    task.tabs.splice(index, 1);
    task.closed = { tab, index };
    paneWorkspace.remove(task, tab);
    const slot = paneFor(tab.kind);
    if (task.slots[slot] === tab) {
      const next = task.tabs.find((item) => paneFor(item.kind) === slot);
      task.slots[slot] = next;
      if (tab === task.active) select(task, next || task.tabs[Math.max(0, index - 1)]);
    }
    if (task === currentTask()) render();
    else strip(currentTask());
    workTargets.refreshFamily(task, tab);
    if (reopenMenu) menu(true);
  }
  function manage(action, id) {
    if (action === 'reopenTab') {
      const task = tasks[id];
      const { tab, index } = task.closed;
      if (tab.kind === 'Preview' && task.tabs.some((item) => item.kind === 'Preview' && item.primary)) tab.primary = false;
      task.tabs.splice(index, 0, tab);
      delete task.closed;
      activate(tab, task);
      return workTargets.refreshFamily(task, tab);
    }
    const { task, tab } = catalog().find((entry) => entry.tab.id === Number(id));
    if (action === 'switchTab') return activate(tab, task);
    if (action === 'closeTab') return close(task, tab);
    modal('Rename tab', `<form id="renameTab"><label class="field">Tab name<input maxlength="50" value="${esc(title(tab))}" placeholder="${esc(tab.name)}"></label><div class="row actions"><button type="submit" class="btn primary">Save name</button>${button('tabs', 'Cancel', 'btn ghost')}</div></form>`);
    const input = $('renameTab').querySelector('input');
    input.select();
    $('renameTab').onsubmit = (e) => {
      e.preventDefault();
      tab.title = input.value.trim();
      workTargets.refreshFamily(task, tab);
      strip(currentTask());
      if (tab.panel) {
        tab.panel.setAttribute('aria-label', title(tab));
        if (tab.kind === 'Terminal' || tab.atShell) renderTerm(tab);
        if (task.windows?.has(tab)) renderPanes();
      }
      menu(true);
    };
  }
  function menu(all = false) {
    const t = currentTask();
    modal('Tabs', `<div id="tabMenu">
      <div class="row picker-switch">${button('newTab','New tab',all ? '' : 'selected')}${button('tabs','All tabs',all ? 'selected' : '')}<span class="end clip">${esc(t.name)}</span>${helpButton('B02',['C04','B01','D06','D08'])}</div>
      ${all ? `<label class="row tab-query">${icon('search')}<input type="search" id="tabQuery" placeholder="Find a tab, project or ID…" aria-label="Search all tabs"></label>
        <div id="tabResults"></div><small class="tab-foot">Space / tab / pane · A hidden tab has no pane. IDs last for this study session.</small>` :
        `<div class="tool-chooser"></div>${inPresentation ? '' : `<div class="row tab-foot launch-links">${button('split',icon('Pair') + 'Split or open a window','row accent')}<a href="handbook.html#navigation" target="_blank" rel="noopener">Guide ↗</a></div>`}`}</div>`);
    syncDemoLink();
    if (!all) return launcher.show($('tabMenu').querySelector('.tool-chooser'));
    const query = $('tabQuery');
    function results() {
      const q = query.value.trim().toLowerCase();
      const matches = (text) => text.toLowerCase().includes(q);
      let content = '';
      for (const task of tasks) {
        if (!task.tabs) continue;
        const rows = task.tabs.filter(tab => {
          const ids = workTargets.address(task, tab).toLowerCase();
          if (/^[stp]\d+(?:\/[tp]\d+)*$/.test(q)) return ids === q || ids.split('/').includes(q);
          return matches(`${title(tab)} ${tab.name} ${tab.kind} ${task.name} ${task.project} ${task.host} ${ids}`);
        });
        if (rows.length) content += `<h3>${esc(task.project)} <span> / ${esc(task.name)}</span></h3>` + rows.map(tab =>
          `<div class="row open-tab">${button('switchTab:' + tab.id, `${icon(symbol(tab))}<span class="clip">${esc(title(tab))}</span><small class="end">${workTargets.address(task,tab)}</small>`, 'row tab-link')}
          ${tool('target:' + tab.id,'link','Copy or inspect target')}${tool('renameTab:' + tab.id,'edit','Rename ' + esc(title(tab)))}${task.tabs.length > 1 ? tool('closeTab:' + tab.id,'close','Close ' + esc(title(tab))) : ''}</div>`).join('');
        if (task.closed && !q) content += button('reopenTab:' + tasks.indexOf(task), `${icon('undo')} Reopen ${esc(title(task.closed.tab))}`, 'row restore-tab');
      }
      $('tabResults').innerHTML = content || '<p>No matching tabs.</p>';
    }
    query.oninput = results;
    query.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === 'ArrowDown') {
        e.preventDefault();
        const first = $('tabResults').querySelector('button');
        if (e.key === 'Enter') first?.click(); else first?.focus();
      }
    };
    results();
    if (!compact.matches) query.focus();
  }
  const shortcuts = [
    ...Object.entries(kinds).filter(([key]) => key !== 'Agent')
      .map(([key, [label, glyph]]) => ['addTab:' + key, label, glyph]),
    ...harnesses.map((agent) => ['harness:' + agent, agent, 'harness:' + agent]),
  ];
  function showcase() {
    const task = currentTask();
    first(task, 'Work');
    for (const name of harnesses) {
      if (!task.tabs.some((tab) => tab.kind === 'Agent' && tab.agent === name)) create(task, 'Agent', name);
    }
    select(task, first(task, 'Terminal'));
    setLayout('Focus');
  }
  function custom(open = name => add('Agent', name)) {
    modal('Custom harness', `<form id="customHarness"><label class="field">Harness name<input required maxlength="42" placeholder="My local agent"></label>
      <p>Open a prompt notebook for this task. The name is a label, not a shell command.</p><button class="btn primary">Open harness</button></form>`);
    const input = $('customHarness').querySelector('input');
    input.focus();
    $('customHarness').onsubmit = (event) => {
      event.preventDefault();
      const name = input.value.trim();
      if (!name) return;
      $('modal').close();
      open(name);
    };
  }
  return { prepare, strip, show, menu, add, manage, custom, select, first, title, symbol, shortcuts, showcase, create, close, harnesses, kinds, catalog, activate };
})();
