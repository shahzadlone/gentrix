'use strict';

// Separate study: tabs here own splits. The earlier studio's tabs represent individual tools.
(() => {
  const $ = id => document.getElementById(id);
  const icon = name => `<svg aria-hidden="true"><use href="#${name}"/></svg>`;
  const mobile = matchMedia('(max-width: 760px)');
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const colors = { accent: '#06b250', secondary: '#39e265' };
  function scene() { ambience.show('Matrix', colors, motion.matches ? 'Still' : 'Expressive', 65); }
  scene();
  motion.onchange = scene;

  const agents = { Gents: 'gents.png', Codex: 'codex.svg', Pi: 'pi.svg', 'Claude Code': 'claudecode.svg', OMP: 'omp.svg' };
  const panes = new Map();
  const hosts = [
    { name: 'Laptop', local: true, online: true, spaces: [
      { name: 'Gentrix', project: 'Gentrix', branch: 'feat/spaces', tabs: [
        { name: 'Design', items: [
          ['Gents', 'Sidebar navigation', 'Working', 'How do we keep remote work close without losing our place?', 'Keep one home for every pane. Show machines above the spaces they own and keep agents within reach below.', 'Try Gather for a quick review, or open Focus to work with several agents. Hold a pane header to rearrange it.'],
          ['Shell', 'Local preview', '', '$ pnpm dev\n\n  Gentrix · design lab\n  Local   http://localhost:8080\n\n  Ready in 214 ms\n  Watching design/'],
        ] },
        { name: 'Review', items: [
          ['Codex', 'Keyboard review', 'Ready', 'Review keyboard navigation.', 'The first tab should be reachable without crossing every machine. Returning from an agent should restore the original draft.'],
          ['Shell', 'Key bindings', '', '$ git diff --stat\n\n  keys.toml       |  6 ++++--\n  shortcuts.ts    | 12 ++++++------\n\n  2 files changed'],
        ] },
      ] },
      { name: 'Notes', branch: '~/notes', tabs: [{ name: 'Scratch', items: [
        ['Shell', 'Research notes', '', '$ cat navigation.md\n\n- A place for every workspace\n- Jump directly to an agent\n- Never duplicate a running job'],
      ] }] },
    ] },
    { name: 'Studio', online: true, spaces: [
      { name: 'Gentrix', project: 'Gentrix', branch: 'ci/linux', tabs: [
        { name: 'Build', items: [['Shell', 'Release build', '', '$ cargo build --release\n\n  Compiling gentrix\n  Finished release profile']] },
        { name: 'Checks', items: [
          ['Shell', 'Test runner', '', '$ cargo test --workspace\n\n  terminal     38 passed\n  workspace    24 passed\n  remote       16 passed\n\n  78 passed · 0 failed\n\n$ git status --short\n  M tests/snapshots/sidebar.png'],
          ['Shell', 'Snapshot diff', '', '$ git diff --stat\n  sidebar.png   | Bin 18420 → 17680 bytes\n  1 file changed'],
          ['Codex', 'Linux checks', 'Needs you', 'Compare the sidebar snapshots on Linux.', 'The sidebar is 8 px narrower. The terminal gained one column. Keep the new snapshot or investigate the spacing?'],
        ] },
      ] },
      { name: 'DefraDB', project: 'DefraDB', branch: 'perf/index', tabs: [{ name: 'Benchmark', items: [
        ['Pi', 'Index rebuild', 'Working', 'Compare the new index with the existing baseline.', 'The warm run is complete. The cold run is still collecting samples.'],
        ['Shell', 'Metrics', '', '$ tail bench.log\n\n  warm   118 ms\n  cold   sampling…'],
      ] }] },
    ] },
    { name: 'Lab', online: true, spaces: [
      { name: 'Beacon', project: 'Beacon', branch: 'feat/retention', tabs: [{ name: 'API', items: [
        ['Claude Code', 'Retention policy', 'Needs you', 'Check the draft retention policy.', 'The existing export job uses 30 days. Should the new rule affect historical exports too?'],
        ['OMP', 'API coverage', 'Ready', 'Find missing tests for the new policy.', 'The boundary on day 30 is covered. Add a case for a missing timestamp.'],
      ] }] },
    ] },
  ];
  const home = hosts[0].spaces[0], studio = hosts[1].spaces[0];
  home.tabs.push({name: 'Build', items: [
    ['Shell', 'Build status', '', '$ pnpm build\n\n  3 bundles ready\n  Watching local changes'],
    ['Shell', 'Layout tests', '', '$ pnpm test layouts\n\n  42 checks passed'],
    ['Shell', 'Preview server', '', '$ pnpm preview\n\n  localhost:4173'],
  ]});
  let serial = 0;
  const workers = [];
  function prepare(space, tab, parent) {
    tab.space = space;
    tab.panes = tab.items.map(([kind, name, state, prompt, answer, tip]) => {
      const p = {id: ++serial, tab, kind, name, state, prompt, answer, tip, parent, writer: 'home', draft: '', notes: []};
      panes.set(p.id, p);
      if (p.state) workers.push(p);
      return p;
    });
    tab.last = tab.panes[0];
  }
  for (const host of hosts) for (const space of host.spaces) {
    space.host = host;
    for (const tab of space.tabs) prepare(space, tab);
    space.last = space.tabs[0];
  }
  const [gents, keyboard, linux] = workers;
  keyboard.parent = linux.parent = gents;
  const sidebarGroup = [gents, keyboard, linux];
  // Add the larger fixture once, keeping all references stable across comparison modes.
  function expandTeam() {
    if (workers.length > 6) return;
    const checks = [
      ['Pi', 'Touch targets', 'Needs you', 'May the sidebar use 44 px rows on touch screens?'],
      ['OMP', 'Offline recovery', 'Working', 'Reattaching to the test host after a simulated disconnect.'],
      ['Claude Code', 'Contrast', 'Ready', 'Every status uses a text label as well as a color.'],
      ['Codex', 'Keyboard order', 'Working', 'Checking the reading order after rearranging the tiles.'],
      ['Pi', 'Screen readers', 'Ready', 'Status changes are announced once, without repeating child counts.'],
      ['Claude Code', 'Small windows', 'Needs you', 'Should the compact layout switch to a drawer at 760 px?'],
      ['OMP', 'Startup time', 'Ready', 'No remote connection is needed for the first local shell.'],
      ['Pi', 'Port forwarding', 'Working', 'Checking an occupied local port against the alternate route.'],
      ['Codex', 'Font scaling', 'Working', 'Testing larger type with the smallest supported tile.'],
      ['Claude Code', 'Session history', 'Ready', 'Closed sessions remain searchable without restarting them.'],
    ];
    for (let i = 0; i < checks.length; i += 2) {
      const tab = {name: ['Input', 'Appearance', 'Access', 'Runtime', 'Continuity'][i/2], items: checks.slice(i,i+2).map(([kind,name,state,answer]) => [kind,name,state,`Review ${name.toLowerCase()} for the sidebar.`,answer])};
      studio.tabs.push(tab);
      prepare(studio, tab, gents);
    }
  }
  const hostOf = p => p.tab.space.host;
  const source = p => `${hostOf(p).name} / ${p.tab.space.name} / ${p.tab.name}`;
  const mark = p => `<img alt="" class="tool" src="${p.state ? 'harnesses/' + agents[p.kind] : 'trace.svg'}">`;
  const flag = p => hostOf(p).online ? p.state : 'Offline';
  const waiting = p => flag(p) === 'Needs you';
  const previous = [];
  let active = gents, inFocus = false, needsOnly = false;
  const sideOpen = open => document.body.classList.toggle('show', open);
  const preferences = {tabs: 'splits', projects: 'off', agents: 'tree'};
  const engine = arrangeDesk($('layout'), {dialog, icon, changed() {
    updateNavigation();
    if (!inFocus) sidebar();
  }});
  const focus = createFocusSpace({hostOf, source, dialog, visit, openFocus, redraw: render, leave: exitFocus, mark});
  const rail = createRail({hosts, workers, icon, mark, flag, waiting, source, hostOf, map, preview});
  const indexes = createIndexes({hosts, workers, icon, mark, flag, source, hostOf, map, dialog, visit, gather});
  const current = () => inFocus ? focus.tab.last : active;
  function position(p) {
    const box = engine.geometry(p.tab).find(rect => rect.id === p.id);
    if (!box) return p.name;
    const horizontal = box.w > .99 ? '' : box.x + box.w/2 < .5 ? 'left' : 'right';
    const vertical = box.h > .99 ? '' : box.y + box.h/2 < .5 ? 'top' : 'bottom';
    const label = `${vertical} ${horizontal}`.trim();
    return label ? label[0].toUpperCase() + label.slice(1) : 'Only pane';
  }
  function map(p) {
    return `<span class="map" aria-hidden="true">${engine.geometry(p.tab).map(({id,x,y,w,h}) => `<i class="${id === p.id ? 'target' : ''}" style="left:${100*x}%;top:${100*y}%;width:${100*w}%;height:${100*h}%"></i>`).join('')}</span>`;
  }
  function sidebar() {
    $('filter').textContent = `Needs you ${workers.filter(waiting).length}`;
    $('filter').setAttribute('aria-pressed', needsOnly);
    rail.render({active:current() || active, mode:preferences.agents, focus:inFocus ? new Set(focus.tab.panes) : null, needsOnly});
  }
  function updateNavigation() {
    const {space} = active.tab;
    const {projects, tabs} = preferences;
    const count = focus.tab.panes.length;
    $('projects').hidden = projects !== 'sidebar' && projects !== 'both';
    $('addProjects').hidden = !$('projects').hidden;
    $('browseProjects').hidden = projects !== 'full' && projects !== 'both';
    $('focus').setAttribute('aria-pressed', inFocus);
    $('focus').querySelector('span').textContent = inFocus ? 'Exit Focus' : `Focus${count ? ' · ' + count : ''}`;
    $('path').innerHTML = inFocus ? `${icon('aim')}<strong>Focus</strong>` : `${space.host.name}${icon('arrow')}<strong>${space.name}</strong>`;
    $('return').hidden = inFocus || !previous.length;
    $('return').title = previous.length ? `Back to ${source(previous.at(-1))}` : '';
    indexes.render({active, tabs, projects, focus:inFocus});
    if (inFocus) {
      $('tabs').innerHTML = `<div class="focusTools"><span>${count} linked · ${focus.tab.panes.filter(p => p.writer === 'focus').length} editing here</span><button data-pick-agent>+ Add agent</button>${count ? '<button data-clear-focus>Clear Focus</button>' : ''}</div>`;
    }
    const p = current();
    $('status').textContent = p ? `${source(p)} · ${position(p)} · ${p.name}` : 'Focus · No agents added';
  }
  function surface(p, view) {
    const reviewing = view === 'review', original = view === 'home';
    const linked = focus.tab.panes.includes(p);
    const canType = !reviewing && p.writer === view;
    const online = hostOf(p).online;
    const node = document.createElement('article');
    node.dataset.pane = p.id;
    node.dataset.view = view;
    node.setAttribute('aria-label', `${p.name} · ${source(p)}`);
    node.tabIndex = -1;
    const grip = `<button class="grip" aria-label="Arrange ${p.name}" title="Click to arrange · Hold to drag">${icon('move')}</button>`;
    const remove = original ? `<button data-park="${p.id}" aria-label="Close original ${p.name}">${icon('close')}</button>` : `<button data-remove="${p.id}" aria-label="Remove ${p.name} from Focus">${icon('close')}</button>`;
    node.innerHTML = `<header>${reviewing ? '' : grip}${mark(p)}<strong>${p.state ? p.kind : p.name}</strong><small class="${waiting(p) ? 'ask' : ''}">${p.state ? flag(p) : 'Shell'}</small>${!reviewing && (!original || (linked && !canType && !p.parked && online)) ? remove : ''}</header>`;
    if (!original) node.insertAdjacentHTML('beforeend', `<button class="origin" data-open="${p.id}">${source(p)} ↗</button>`);
    if (!online) {
      node.insertAdjacentHTML('beforeend', `<div class="offline"><h2>${hostOf(p).name} offline</h2><p>Editing suspended. ${p.draft ? 'Draft retained in the editing view.' : 'No live output.'}</p><button data-devices>Machines</button></div>`);
      return node;
    }
    if (p.parked && original) {
      node.insertAdjacentHTML('beforeend', `<div class="offline"><h2>Original parked</h2><p>${p.name} · Editing in Focus. This slot will reopen when control returns.</p><button data-restore="${p.id}">Show original</button><button data-focus-pane="${p.id}">Open Focus</button></div>`);
      return node;
    }
    if (!p.state) {
      const pre = document.createElement('pre');
      pre.textContent = p.prompt;
      node.append(pre);
      return node;
    }
    if (linked && !reviewing) {
      const owner = original ? 'Focus' : 'Original';
      const action = !canType ? `<button data-take="${p.id}">Edit here</button>`
        : original ? `<button data-focus-pane="${p.id}">View in Focus</button>`
        : `<button data-release-input="${p.id}">Return control</button>`;
      node.insertAdjacentHTML('beforeend', `<div class="authority ${canType ? 'writer' : 'reader'}"><span>${icon(canType ? 'pen' : 'eye')}${canType ? 'Editing here' : `Read only · Editor: ${owner}`}</span>${action}</div>`);
    }
    node.insertAdjacentHTML('beforeend', `<div class="thread"><small>${p.name}</small><h2>${p.prompt}</h2><p>${p.answer}</p>${original && p.tip ? `<p class="tip">${p.tip}</p>` : ''}</div>`);
    const thread = node.querySelector('.thread');
    for (const text of p.notes) {
      const note = document.createElement('p');
      note.className = 'note';
      note.textContent = text;
      thread.append(note);
    }
    if (reviewing) {
      node.insertAdjacentHTML('beforeend', `<button class="jump" data-open="${p.id}">Go to original · ${position(p)} ↗</button>`);
    } else if (canType) {
      node.insertAdjacentHTML('beforeend', `<form><textarea rows="2" aria-label="Local note for ${p.name}" placeholder="Write a local note…"></textarea><button>Record</button></form>`);
      const input = node.querySelector('textarea');
      input.value = p.draft;
      input.oninput = () => { p.draft = input.value; };
      node.querySelector('form').onsubmit = e => {
        e.preventDefault();
        if (!p.draft.trim()) return input.focus();
        p.notes.push(p.draft.trim());
        p.draft = '';
        if (waiting(p)) p.state = 'Noted';
        render(p);
        const history = paneNode(p).querySelector('.thread');
        history.scrollTop = history.scrollHeight;
      };
    } else if (original) {
      node.insertAdjacentHTML('beforeend', `<button class="jump" data-focus-pane="${p.id}">Go to Focus editor ↗</button>`);
    }
    return node;
  }
  const paneNode = p => $('layout').querySelector(`article[data-pane="${p.id}"]`);
  function select(p) {
    if (inFocus) focus.tab.last = p;
    else {
      active = p;
      p.tab.last = p;
      p.tab.space.last = p.tab;
    }
  }
  function highlight() {
    for (const node of $('layout').querySelectorAll('article')) node.classList.toggle('chosen', +node.dataset.pane === current()?.id);
  }
  function aim(p) {
    const node = paneNode(p);
    if (!node) return;
    node.scrollIntoView({block:'nearest',inline:'nearest'});
    (node.querySelector('textarea') || node).focus({preventScroll:true});
  }
  function rememberView() {
    for (const node of $('layout').querySelectorAll('article')) {
      const p = panes.get(+node.dataset.pane);
      const body = node.querySelector('.thread,pre');
      if (!body) continue;
      const input = node.querySelector('textarea');
      p[node.dataset.view] = {scroll:body.scrollTop,start:input?.selectionStart,end:input?.selectionEnd};
    }
  }
  function render(target) {
    rememberView();
    preview(null);
    if (target) select(target);
    sidebar();
    const key = inFocus ? focus.tab : active.tab;
    const view = inFocus ? 'focus' : 'home';
    const empty = !key.panes.length;
    document.body.classList.toggle('focusing', inFocus);
    $('emptyFocus').hidden = !empty;
    $('layout').hidden = empty;
    if (empty) {
      engine.render(key, []);
      $('emptyFocus').innerHTML = `<div>${icon('aim')}<h2>What needs your focus?</h2><p>Add agents from any machine. They start read-only. You decide when to take control.</p>${active.state && hostOf(active).online ? `<button data-add="${active.id}">Add ${active.name}</button>` : ''}<button data-pick-agent>Choose agents…</button></div>`;
    } else {
      engine.render(key,key.panes.map(p => surface(p,view)));
      for (const p of key.panes) {
        const memo = p[view];
        if (!memo) continue;
        const node = paneNode(p), body = node.querySelector('.thread,pre');
        if (body) body.scrollTop = memo.scroll;
        if (memo.start != null) node.querySelector('textarea')?.setSelectionRange(memo.start,memo.end);
      }
      highlight();
    }
    updateNavigation();
    if (target) aim(target);
  }
  function visit(p, remember = true) {
    if (!hostOf(p).online) return devices();
    if (remember && active !== p) previous.push(active);
    sideOpen(false);
    inFocus = false;
    rail.reveal(p);
    render(p);
    $('spaces').querySelector('[aria-current=true]')?.scrollIntoView({block:'nearest'});
  }
  function openFocus() {
    sideOpen(false);
    inFocus = true;
    render(focus.tab.last);
  }
  function exitFocus() {
    inFocus = false;
    render(active);
  }

  // Gather never reparents a pane. The underlying desk keeps its DOM, scroll and selection.
  const review = $('review');
  function gather(group = sidebarGroup) {
    const selected = new Set(group);
    const board = $('board');
    const presets = { review: p => sidebarGroup.includes(p), waiting, all: () => true };
    function paint() {
      const list = [...selected];
      $('keep').disabled = !list.length;
      const count = new Set(list.map(hostOf)).size;
      $('summary').textContent = `${list.length} view${list.length === 1 ? '' : 's'} · ${count} machine${count === 1 ? '' : 's'} · read only`;
      for (const button of $('sets').querySelectorAll('[data-set]')) {
        button.setAttribute('aria-pressed', workers.every(p => selected.has(p) === presets[button.dataset.set](p)));
      }
      for (const button of $('picks').children) button.setAttribute('aria-pressed', selected.has(panes.get(+button.dataset.pick)));
      board.replaceChildren(...list.map(p => surface(p, 'review')));
      board.style.setProperty('--cols', list.length === 4 ? 2 : Math.max(1, Math.min(3, list.length)));
      board.style.setProperty('--rows', list.length > 3 ? 2 : 1);
      if (!list.length) board.textContent = 'No agents selected. Choose a set or pick individual agents.';
      for (const thread of board.querySelectorAll('.thread:has(.note)')) thread.scrollTop = thread.scrollHeight;
    }
    preview(null);
    sideOpen(false);
    $('picks').innerHTML = workers.map(p => `<button data-pick="${p.id}">${mark(p)}${p.name} · ${hostOf(p).name}</button>`).join('');
    $('picks').hidden = true;
    $('choose').setAttribute('aria-expanded', false);
    $('choose').onclick = () => {
      $('picks').hidden = !$('picks').hidden;
      $('choose').setAttribute('aria-expanded', !$('picks').hidden);
    };
    $('sets').onclick = e => {
      const set = e.target.dataset.set;
      if (!set) return;
      selected.clear();
      for (const p of workers.filter(presets[set])) selected.add(p);
      paint();
    };
    $('picks').onclick = e => {
      const button = e.target.closest('[data-pick]');
      if (!button) return;
      const p = panes.get(+button.dataset.pick);
      if (!selected.delete(p)) selected.add(p);
      paint();
    };
    $('keep').onclick = () => {
      review.close();
      focus.add([...selected]);
    };
    $('resume').textContent = `Release or Esc → ${inFocus ? "Focus" : source(active)}`;
    review.showModal();
    paint();
  }
  $('gather').onclick = () => gather(needsOnly ? workers.filter(waiting) : undefined);
  $('release').onclick = () => review.close();
  review.onclose = () => {
    if (current() && !$('modal').open) aim(current());
    $('board').replaceChildren();
  };

  const divider = $('divider');
  function resize(percent) {
    const value = Math.max(20, Math.min(80, Math.round(percent)));
    $('sections').style.setProperty('--ratio', value + '%');
    divider.setAttribute('aria-valuenow', value);
  }
  divider.onpointerdown = e => divider.setPointerCapture(e.pointerId);
  divider.onpointermove = e => {
    if (!divider.hasPointerCapture(e.pointerId)) return;
    const rect = $('sections').getBoundingClientRect();
    resize(100 * (e.clientY - rect.top) / rect.height);
  };
  divider.ondblclick = () => resize(50);
  divider.onkeydown = e => {
    const step = { ArrowUp: -5, ArrowDown: 5 }[e.key];
    if (!step) return;
    e.preventDefault();
    resize(Number(divider.getAttribute('aria-valuenow')) + step);
  };
  for (const button of $('sections').querySelectorAll('[aria-controls]')) button.onclick = () => {
    const list = $(button.getAttribute('aria-controls'));
    list.hidden = !list.hidden;
    button.setAttribute('aria-expanded', !list.hidden);
    divider.hidden = $('agents').hidden || $('spaces').hidden;
    preview(null);
  };

  function preview(row) {
    const peek = $('peek');
    peek.hidden = !row || mobile.matches || !!dragged;
    if (peek.hidden) return;
    const p = panes.get(+row.dataset.agent);
    const hint = !hostOf(p).online ? 'Offline · check machine' : p.writer === 'focus' ? 'Editing in Focus · original is read only' : inFocus && !focus.tab.panes.includes(p) ? 'Drag or use + to add a read-only view' : 'Open original · Shift F to add to Focus';
    peek.innerHTML = `${map(p)}<div><strong>${p.name}</strong><small>${source(p)} · ${position(p)}</small><small>${hint}</small></div>`;
    peek.style.top = Math.max(8, Math.min(row.getBoundingClientRect().top, innerHeight - peek.offsetHeight - 10)) + 'px';
  }
  function dialog(title, content) {
    $('heading').textContent = title;
    $('content').innerHTML = content;
    $('modal').showModal();
  }
  function devices() {
    machineBook.open(hosts, dialog, i => {
      const host = hosts[i];
      host.online = !host.online;
      $('modal').close();
      render();
      $('status').textContent = `${host.name} ${host.online ? 'reconnected · same study session' : 'offline · editing paused'}`;
    });
  }
  $('machines').onclick = devices;
  $('help').onclick = () => dialog('Try the workspace', `<ol>
    <li>Hover or focus an agent name to locate its original. Click to jump. Back returns to your draft.</li>
    <li>Click a pane’s arrow grip to arrange it, or hold its header and drag onto another pane. Drag a seam to resize.</li>
    <li><strong>Gather</strong> is a quick read-only review. Release returns to the desk. Add to Focus keeps the selected views for longer.</li>
    <li><strong>Focus</strong> is optional. Add an agent with the hover button there, or press Shift F on an agent name anywhere. No processes move.</li>
    <li><strong>Edit here</strong> moves typing to that view. A draft blocks handoff. Record or clear it first. Exit Focus retains the set; Clear Focus releases it.</li>
    <li>Use <strong>Compare views</strong> for three tab, project and agent designs. <a href="navigation.html">Earlier A–E comparison ↗</a></li></ol>
    <p>Offline study. Hosts and agents are examples. Notes and views reset on reload.</p>`);
  const options = {
    tabs: [
      ['splits','Split maps','Each tab owns a layout. Its miniature follows moves, resizes and the active pane.'],
      ['compact','Compact','More titles fit. Hover or focus a tab to preview its panes before switching.'],
      ['gallery','Gallery','Show the open layouts at a glance. Choose one by its contents.'],
    ],
    projects: [
      ['sidebar','Sidebar','Expand a project below Agents to jump to a checkout across machines.'],
      ['full','Explorer','Keep the rail quiet. Open Projects in the top bar to search and compare checkouts.'],
      ['both','Both','Keep project shortcuts in the rail and open the explorer for detail.'],
    ],
    agents: [
      ['tree','Delegates','Gents has 12 children. Pending questions stay visible when you fold the group.'],
      ['inbox','Inbox','Group the same agents by what needs you, regardless of who launched them.'],
      ['flat','List','See each agent separately. A direct jump still opens its original split.'],
    ],
  };
  let category;
  function compare(kind, choice) {
    category = kind;
    sideOpen(false);
    if (inFocus) exitFocus();
    if (kind === 'agents') {
      expandTeam();
      needsOnly = false;
    }
    if (kind === 'tabs' && active.tab.space !== home) visit(home.last.last);
    const list = options[kind];
    const value = choice || (preferences[kind] === 'off' ? list[0][0] : preferences[kind]);
    preferences[kind] = value;
    $('variants').hidden = false;
    $('compare').setAttribute('aria-expanded',true);
    for (const button of $('variants').querySelectorAll('[data-compare]')) button.setAttribute('aria-pressed',button.dataset.compare === kind);
    $('choices').innerHTML = list.map(([id,label],i) => `<button data-choice="${id}" aria-pressed="${value === id}"><span>${'ABC'[i]}</span>${label}</button>`).join('');
    $('explanation').textContent = list.find(row => row[0] === value)[2];
    sidebar();
    updateNavigation();
    if (kind === 'projects' && value === 'full') indexes.openProjects();
    else if (kind !== 'tabs') {
      const id = kind === 'agents' ? 'agents' : 'spaces';
      if ($(id).hidden) $(id).closest('section').querySelector('[aria-controls]').click();
      if (kind === 'agents') $('agents').scrollTop = 0;
      document.body.classList.remove('collapsed');
      if (mobile.matches) sideOpen(true);
    }
  }
  function done() {
    category = null;
    $('variants').hidden = true;
    $('compare').setAttribute('aria-expanded',false);
  }
  $('compare').onclick = () => category ? done() : compare('tabs');
  $('done').onclick = done;
  $('variants').onclick = e => {
    const button = e.target.closest('button');
    if (button?.dataset.compare) compare(button.dataset.compare);
    if (button?.dataset.choice) compare(category,button.dataset.choice);
  };
  $('addProjects').onclick = () => {
    preferences.projects = preferences.projects === 'full' ? 'both' : 'sidebar';
    if (category === 'projects') compare(category,preferences.projects);
    else updateNavigation();
  };
  $('removeProjects').onclick = () => { preferences.projects = preferences.projects === 'both' ? 'full' : 'off'; if (category === 'projects') done(); updateNavigation(); };
  $('focus').onclick = () => inFocus ? exitFocus() : openFocus();
  $('filter').onclick = () => { needsOnly = !needsOnly; sidebar(); };
  $('return').onclick = () => {
    const p = previous.at(-1);
    if (hostOf(p).online) previous.pop();
    visit(p, false);
  };
  document.querySelector('.collapse').onclick = () => mobile.matches ? sideOpen(false) : document.body.classList.add('collapsed');
  document.querySelector('.expand').onclick = () => mobile.matches ? sideOpen(true) : document.body.classList.remove('collapsed');
  $('veil').onclick = () => sideOpen(false);
  mobile.onchange = () => { sideOpen(false); preview(null); };
  let hovered, dragged;
  $('agents').onpointermove = e => {
    const row = e.target.closest('.agent');
    if (row !== hovered) preview(row);
    hovered = row;
  };
  $('agents').onpointerleave = () => { hovered = null; preview(null); };
  $('agents').addEventListener('focusin', e => preview(e.target.closest('.agent')));
  $('agents').addEventListener('focusout', () => preview(null));
  $('agents').onkeydown = e => {
    const row = e.target.closest('.agent');
    if (!row || !e.shiftKey || e.key.toLowerCase() !== 'f') return;
    e.preventDefault();
    const p = panes.get(+row.dataset.agent);
    if (hostOf(p).online) focus.add([p]); else devices();
  };
  const desk = $('desk'), guide = $('guide');
  $('agents').ondragstart = e => {
    const row = e.target.closest('.agent');
    if (!row || !inFocus) return e.preventDefault();
    const p = panes.get(+row.dataset.agent);
    if (!hostOf(p).online || focus.tab.panes.includes(p)) return e.preventDefault();
    dragged = p;
    e.dataTransfer.effectAllowed = 'link';
    e.dataTransfer.setData('application/x-gentrix-study',String(p.id));
    preview(null);
  };
  function endDrag() { dragged = null; guide.hidden = true; }
  $('agents').ondragend = endDrag;
  desk.ondragleave = e => { if (!desk.contains(e.relatedTarget)) guide.hidden = true; };
  function dropZone(e) {
    const node = e.target.closest('article');
    if (!node && focus.tab.panes.length) return null;
    const r = (node || desk).getBoundingClientRect();
    const x = (e.clientX-r.left)/r.width, y = (e.clientY-r.top)/r.height;
    const d = [x,1-x,y,1-y], min = Math.min(...d);
    if (node && min > .33) return null;
    return {r, id:node && +node.dataset.pane, edge:['left','right','top','bottom'][d.indexOf(min)]};
  }
  desk.ondragover = e => {
    if (!dragged) return;
    e.preventDefault();
    const zone = dropZone(e);
    e.dataTransfer.dropEffect = zone ? 'link' : 'none';
    guide.hidden = !zone;
    if (!zone) return;
    const {r, id, edge} = zone;
    const vertical = edge === 'top' || edge === 'bottom';
    const width = r.width / (!id || vertical ? 1 : 2), height = r.height / (!id || !vertical ? 1 : 2);
    Object.assign(guide.style,{left:`${edge === 'right' ? r.right-width : r.left}px`,top:`${edge === 'bottom' ? r.bottom-height : r.top}px`,width:`${width}px`,height:`${height}px`});
    guide.textContent = `${dragged.kind} · read only`;
  };
  desk.ondrop = e => {
    if (!dragged) return;
    e.preventDefault();
    const zone = dropZone(e), p = dragged;
    endDrag();
    if (!zone) return;
    if (zone.id) {
      focus.tab.panes.push(p);
      engine.insert(focus.tab,p.id,zone.id,zone.edge);
    }
    focus.add([p]);
  };
  for (const type of ['pointerdown','focusin']) $('layout').addEventListener(type, e => {
    const node = e.target.closest('article');
    if (!node || +node.dataset.pane === current()?.id) return;
    select(panes.get(+node.dataset.pane));
    highlight();
    sidebar();
    updateNavigation();
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !$('modal').open && !review.open) { sideOpen(false); preview(null); }
  });
  document.addEventListener('click', e => {
    const btn = e.target.closest('button');
    if (!btn) return;
    preview(null);
    const data = btn.dataset;
    if ('close' in data) $('modal').close();
    if ('devices' in data) devices();
    if ('pickAgent' in data) focus.picker(workers);
    if ('clearFocus' in data) focus.clear();
    if (data.open) {
      if (review.open) review.close();
      visit(panes.get(+data.open));
    }
    if (data.add) {
      $('modal').close();
      focus.add([panes.get(+data.add)]);
    }
    if (data.focusPane) { focus.tab.last = panes.get(+data.focusPane); openFocus(); }
    if (data.take) focus.transfer(panes.get(+data.take),inFocus ? 'focus' : 'home');
    if (data.releaseInput) focus.transfer(panes.get(+data.releaseInput),'home');
    if (data.remove) focus.remove([panes.get(+data.remove)]);
    if (data.park) focus.park(panes.get(+data.park));
    if (data.restore) { const p = panes.get(+data.restore); p.parked = false; render(p); }
  });
  function demo() {
    if ($('modal').open) $('modal').close();
    if (review.open) review.close();
    done();
    const [kind, choice] = location.hash.slice(1).split('/');
    if (Object.hasOwn(options,kind)) compare(kind, options[kind].find(row => row[0] === choice)?.[0]);
    if (kind === 'gather') gather();
    if (kind === 'focus') focus.add([gents,linux,workers.find(p => p.kind === 'Claude Code')]);
    if (kind === 'arrange') visit(studio.tabs[1].last);
    if (kind === 'machines') {
      devices();
      $('machineBook').querySelector('[data-view="map"]').click();
    }
  }
  render();
  window.onhashchange = demo;
  demo();
})();
