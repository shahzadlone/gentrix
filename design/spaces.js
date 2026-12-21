'use strict';

// Separate study: tabs here own splits. The earlier studio's tabs represent individual tools.
(() => {
  const icon = name => `<svg aria-hidden="true"><use href="#${name}"/></svg>`;
  const mobile = matchMedia('(max-width: 760px)');
  const panes = new Map();
  const hosts = [
    { name: 'Laptop', local: true, online: true, spaces: [
      { name: 'Gentrix', project: 'Gentrix', branch: 'feat/spaces', tabs: [
        { name: 'Design', items: [
          ['Gents', 'Sidebar navigation', 'Working', 'How do we keep remote work close without losing our place?', 'Keep one home for every pane. Show machines above the spaces they own and keep agents within reach below.', 'Use Projects → Gather for a quick review, or open Focus to work with several agents. Hold a pane header to rearrange it.'],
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
    tab.checkout = space;
    tab.panes = tab.items.map(item => makePane(tab,item,parent));
    tab.last = tab.panes[0];
  }
  function makePane(tab,[kind,name,state,prompt,answer,tip],parent) {
      const p = {id: ++serial, tab, kind, name, state, prompt, answer, tip, parent, writer: 'home', draft: '', notes: []};
      panes.set(p.id, p);
      if (p.state) workers.push(p);
      return p;
  }
  for (const host of hosts) for (const space of host.spaces) {
    space.host = host;
    for (const tab of space.tabs) prepare(space, tab);
    space.last = space.tabs[0];
  }
  const [gents, keyboard, linux] = workers;
  keyboard.parent = linux.parent = gents;
  const sidebarGroup = [gents, keyboard, linux];
  const sampleAgents = [...sidebarGroup, workers.find(p=>p.kind==='Claude Code')].map(p=>({...p}));
  sampleAgents[1].parent = sampleAgents[2].parent = sampleAgents[0];
  // Add the larger fixture once, keeping all references stable across comparison modes.
  function expandTeam() {
    if (workers.some(p => p.name === 'Touch targets')) return;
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
  const mark = p => p.kind === 'Review queue' ? icon('inbox') : p.kind === 'Bay console' ? icon('cube') : p.kind === 'Browser' ? icon('globe') : `<img alt="" class="tool" src="${p.state ? 'harnesses/' + harnessMarks.get(p.kind) : 'trace.svg'}">`;
  const flag = p => !hostOf(p).online ? 'Offline' : p.atShell ? 'At shell' : p.state;
  const waiting = p => flag(p) === 'Needs you';
  const previous = [];
  let active = gents, inFocus = false, needsOnly = false;
  const sideOpen = open => document.body.classList.toggle('show', open);
  const preferences = navigationSettings.read();
  let attention, guideSteps, palette;
  const engine = arrangeDesk($('layout'), {dialog, icon, previewSize() {
    if (inFocus) return;
    const boxes = engine.geometry(active.tab);
    for (const map of document.querySelectorAll('#spaces [aria-current=true] .map, #tabs [aria-current=true] .map')) {
      boxes.forEach(({x,y,w,h}, i) => {
        const style = map.children[i].style;
        style.left = x*100 + '%'; style.top = y*100 + '%';
        style.width = w*100 + '%'; style.height = h*100 + '%';
      });
    }
  }, changed() {
    updateNavigation();
    if (!inFocus) sidebar();
  }});
  const focus = createFocusSpace({hostOf, source, dialog, visit, openFocus, redraw: render, leave: exitFocus, mark});
  const rail = createRail({hosts, workers, icon, mark, flag, waiting, source, hostOf, map, preview});
  const indexes = createIndexes({hosts, workers, icon, mark, flag, source, hostOf, map, dialog, visit, gather});
  const mail = createPeerMail({workers,hostOf,source,mark,icon,visit,render,dialog});
  const checkout = createCheckout({root:$('checkout'), icon});
  const crew = createPromptCrew({dialog,newTab,visit,render,mark,flag,hostOf,workers,focus,gather});
  const bay = () => openBayHandoff({dialog,icon,devices});
  const deskTabs = createDeskTabs({hosts,panes,workers,preferences,visit,dialog,icon,map,mark,flag,focus,checkout,mail,bay,landing,current:() => active,crew,
    retire(p) {
      p.web?.dispose();
      if (p.kind === 'Browser') browserLab.close(p);
      for (const q of panes.values()) if (q.work === p) delete q.work;
      for (let i=previous.length-1;i>=0;i--) if (previous[i]===p) previous.splice(i,1);
      if (review.open) review.close();
    },
    redraw() {
      if (active.tab.empty) render();
      else { sidebar(); updateNavigation(); }
    }
  });
  $('filesButton').onclick = () => checkout.toggle('files');
  $('changesButton').onclick = () => checkout.toggle('changes');
  const browserLab = createBrowserLab({privateView:true,
    helpButton: () => '<button class="help-dot" data-guide="browsers" aria-label="Browser help">?</button>',
    refreshWork(task) {
      const thread = paneNode(task.work)?.querySelector('.thread');
      if (!thread) return;
      thread.querySelectorAll('.browserNote').forEach(note => note.remove());
      attachNotes(task.work, thread);
      thread.scrollTop = thread.scrollHeight;
    }
  });
  function attachNotes(p, thread) {
    for (const text of p.evidence || []) {
      const note = document.createElement('p');
      note.className = 'note browserNote';
      note.textContent = text;
      thread.append(note);
    }
  }
  function browserPane(p, node) {
    const space = p.tab.checkout;
    const work = p.work ||= p.tab.panes.find(q => q.state) || space.tabs.filter(t=>t.checkout === space).flatMap(t=>t.panes).find(q => q.state) || p;
    const task = {name:work.name, host:space.host.name, branch:space.branch, work, notes:work.evidence ||= []};
    node.classList.add('trailBrowser');
    p.panel = document.createElement('div');
    node.append(p.panel);
    browserLab.render(task,'',p);
    const bar = p.panel.querySelector('.bl-bar');
    bar.prepend(node.querySelector('.grip'));
    const remove = node.querySelector('[data-pane-close]');
    if (remove) bar.append(remove);
    node.firstChild.remove();
    node.addEventListener('click', e => {
      if (!e.target.closest('[data-act="view:Work"]')) return;
      if (work !== p && !work.ended) visit(work);
      else dialog('Browser notes', work.evidence.map(text => '<pre>'+esc(text)+'</pre>').join(''), 'browsers');
    });
    return node;
  }
  function shellPane(p, node) {
    node.classList.add('flowShell');
    const pre = document.createElement('pre');
    const log = p.atShell ? 'shellLog' : 'prompt';
    pre.textContent = p[log];
    node.append(pre);
    node.insertAdjacentHTML('beforeend', '<form><img class="tool" src="trace.svg" alt=""><input aria-label="Study command" placeholder="Type help for study commands" autocomplete="off" spellcheck="false"></form>');
    if (p.atShell) {
      const resume = document.createElement('button');
      resume.textContent = 'Resume ' + p.kind;
      resume.onclick = () => { p.atShell = false; render(p); };
      node.querySelector('header').append(resume);
    }
    const input = node.querySelector('input');
    input.value = p.line || '';
    input.oninput = () => { p.line = input.value; };
    node.querySelector('form').onsubmit = e => {
      e.preventDefault();
      const line = input.value.trim();
      if (!line) return;
      if (!p.bay && (line === 'bay -i' || line === 'bay --interactive')) {
        input.value = p.line = '';
        return openConsole();
      }
      const output = line === 'pwd' && p.bay ? p.bay.root : runLine(line, p.tab.checkout);
      p[log] = line === 'clear' ? '' : p[log] + '\n$ ' + line + '\n' + output + (line === 'help' && !p.bay ? ' · bay -i' : '') + '\n';
      pre.textContent = p[log];
      pre.scrollTop = pre.scrollHeight;
      input.value = p.line = '';
    };
    return node;
  }
  // An empty space has a navigation destination, not a running session.
  function landing(space) {
    if (!space.landing) {
      const tab = {space,checkout:space,empty:true,name:'No open tabs',panes:[]};
      tab.last = {id:++serial,tab,name:space.name};
      panes.set(tab.last.id,tab.last);
      space.landing = tab;
    }
    return space.landing;
  }
  function newTab(space, name, items) {
    let title = name;
    for (let n = 2; space.tabs.some(t => t.name === title); n++) title = name + ' ' + n;
    const tab = {name:title, items};
    prepare(space,tab);
    space.tabs.push(tab);
    return tab;
  }
  const openBook = () => browserLinks.open(new URL('handbook.html', location.href).href, 'Handbook');
  browserLinks.connect((url, label, resume) => {
    const origin = active, fromFocus = inFocus;
    const space = origin.tab.space;
    const target = new URL(url);
    const name = target.pathname.endsWith('handbook.html') ? 'Handbook' : 'Browser';
    const tab = newTab(space, name, [['Browser',name,'']]);
    const p = tab.last;
    function back() {
      if (panes.has(origin.id) && hostOf(origin).online) {
        visit(origin,false);
        if (fromFocus) openFocus();
        resume?.();
      } else visit(tab.space.last.last,false);
      resume = null;
    }
    p.web = browserLinks.create(url, label, back);
    p.web.mount($('desk'));
    visit(p);
  });
  let trail, trailAgent;
  function openTrail() {
    if (!trail) {
      const host = hosts[1];
      trail = {name:'Ridgeline', host, project:'Ridgeline',branch:'feat/trail-hero',path:'src/hero.css',before:'height: 420px;',after:'min-height: 100svh;\nalign-items: end;',tabs:[]};
      const tab = newTab(trail,'Trail page redesign',[
        ['Shell','Terminal','','$ pnpm dev  ·  server log\n\n  VITE  v7.2.4   ready in 214 ms\n  →  Local     localhost:5173/\n  →  Studio    forwarded\n  12:42:07 [vite] hmr update /src/hero.css\n\n$ pnpm typecheck\n✓ No errors · 38 files in 1.2s'],
        ['Gents','Trail page redesign','Working','Give the trail page a full-bleed hero.','I moved the title into the lower third and added a soft gradient. The landscape now fills the viewport without cropping the trail name.'],
        ['Browser','Browser','']]);
      trail.last = tab;
      const [shell, work, browser] = tab.panes;
      work.trail = true;
      trailAgent = work;
      engine.insert(tab,browser.id,shell.id,'bottom');
      newTab(trail,'Build',[['Shell','Build output','','$ pnpm build\n✓ 3 bundles ready'],['Shell','Layout tests','','$ pnpm test layouts\n✓ 42 checks passed']]);
      host.spaces.unshift(trail);
      tab.last = work;
    }
    visit(trail.last.last);
    if (document.activeElement.matches('textarea')) document.activeElement.blur();
  }
  function fixture(kind, binding) {
    if (kind === 'Browser') return ['Browser','Browser',''];
    if (kind === 'Shell') return ['Shell','Terminal','','$ pwd\n' + runLine('pwd', binding)];
    return [kind,kind+' session','Ready','What should we work on?', 'Try “Ask Index rebuild on Studio to check the cold run” or “Open a browser on the right”. Local study · no model calls.'];
  }
  function create(kind, side, {ratio, name, runtime = active.bay} = {}) {
    if (!hostOf(active).online) return devices();
    const bay = kind === 'Browser' ? null : runtime;
    const binding = bay?.checkout || (side === 'tab' ? active.tab.space : active.tab.checkout);
    const item = fixture(kind, binding);
    const tab = side === 'tab' ? newTab(active.tab.space, name || item[1], [item]) : active.tab;
    const p = side === 'tab' ? tab.last : makePane(tab,item);
    if (bay) {
      bay.startedEmpty = false;
      if (kind === 'Shell') p.prompt = '$ pwd\n' + bay.root;
      p.bay = bay;
      tab.checkout = binding;
      tab.space.lastBay = bay;
    }
    if (side !== 'tab') {
      tab.panes.push(p);
      engine.insert(tab,p.id,active.id,side,ratio);
    }
    visit(p);
  }
  function addSpace(name, host, {autoStart, starter, environment} = firstPane.saved()) {
    const space = {name:esc(name),host,branch:'~',tabs:[]};
    const needsReview = autoStart && starter.key !== 'Changes' && starter.kind !== 'Browser' && environment === 'Bay';
    if (!autoStart || starter.key === 'Changes' || needsReview) space.last = landing(space);
    else {
      const first = fixture(starter.kind,space);
      space.last = newTab(space,first[1],[first]);
    }
    host.spaces.push(space);
    visit(space.last.last);
    if (autoStart && starter.key === 'Changes') checkout.show('changes');
    if (needsReview) bayUI.enroll(space,{kind:starter.kind});
    return space;
  }
  function startDesk(space) {
    const parked = space.tabs.length;
    const disabled = space.host.online ? '' : 'disabled';
    return `<div class="startDesk">
      <h2>What would you like to open?</h2>
      <p>${space.host.online ? 'Start here or come back whenever you’re ready.' : 'This machine is offline. Reconnect to open a new tab.'}</p>
      ${parked ? `<button data-reopen>${icon('inbox')}Show parked tabs · ${parked}${icon('arrow')}</button>` : ''}
      <div class="startTiles">
        <button data-start="terminal" aria-haspopup="dialog" ${disabled}>${mark({kind:'Shell'})}<strong>Terminal</strong><small>Shell or agent harness</small></button>
        <button data-start="browser" ${disabled}>${icon('globe')}<strong>Browser</strong><small>Browse or preview</small></button>
        <button data-start="files" aria-controls="checkout">${icon('folder')}<strong>Files</strong><small>Explore a folder</small></button>
      </div>
      <details class="moreTools"><summary>More tools</summary><div>
        <button data-start="changes">${icon('branch')}Changes</button>
        <button data-start="projects">${icon('folder')}Projects</button>
        <button data-devices>${icon('tiles')}Machines</button>
        <button data-start="guides" ${disabled}>${icon('document')}Handbook</button>
      </div></details>
    </div>`;
  }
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
    for (const button of $('agentViews').children) button.setAttribute('aria-pressed', button.dataset.mode === preferences.agents);
    $('filter').textContent = `Needs you ${workers.filter(waiting).length}`;
    $('filter').setAttribute('aria-pressed', needsOnly);
    rail.render({active:current() || active, mode:preferences.agents, focus:inFocus ? new Set(focus.tab.panes) : null, needsOnly});
  }
  function updateNavigation() {
    const {space} = active.tab;
    const binding = (current() || active).tab.checkout;
    checkout.render((current() || active).bay?.files || binding);
    deskTabs.render(active,inFocus);
    $('tabTools').hidden = inFocus;
    $('splitTool').disabled = !!active.web || !!active.tab.empty;
    $('help').dataset.guide = inFocus ? 'focus' : 'space-tabs';
    const count = focus.tab.panes.length;
    $('focus').setAttribute('aria-pressed', inFocus);
    $('focus').querySelector('span').textContent = inFocus ? 'Exit Focus' : `Focus${count ? ' · ' + count : ''}`;
    $('path').innerHTML = inFocus ? `${icon('aim')}<strong>Focus</strong>` : `${space.host.name}${icon('arrow')}<strong>${space.name}</strong>${binding !== space ? `<small>Files · ${binding.name}</small>` : ''}`;
    $('return').hidden = inFocus || !previous.length;
    $('return').title = previous.length ? `Back to ${source(previous.at(-1))}` : '';
    indexes.render({active, tabs:preferences.tabs, focus:inFocus});
    if (inFocus) {
      $('tabs').innerHTML = `<div class="focusTools"><span>${count} linked · ${focus.tab.panes.filter(p => p.writer === 'focus').length} editing here</span><button data-pick-agent>+ Add agent</button>${count ? '<button data-clear-focus>Clear Focus</button>' : ''}</div>`;
    }
    const p = current();
    $('status').textContent = p?.tab.empty ? `${space.name} · No open tabs` : p ? `${source(p)} · ${position(p)} · ${p.name}` : 'Focus · No agents added';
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
    const remove = original ? `<button data-hide-original="${p.id}" aria-label="Hide original ${p.name}">${icon('close')}</button>` : `<button data-remove="${p.id}" aria-label="Remove ${p.name} from Focus">${icon('close')}</button>`;
    const badge = p.bay ? `<button class="bayTag" data-manage-bay="${p.id}" title="Bay console · ${p.bay.host.name} · ${bayUI.modes[p.bay.mode]}" ${original && online ? '' : 'disabled'}>${icon('cube')}${esc(p.bay.name)} · ${p.bay.mode === 'copy' ? 'Draft' : 'Live'}</button>` : '';
    node.innerHTML = `<header>${reviewing ? '' : grip}${mark(p)}<strong>${p.state ? p.kind : p.name}</strong>${badge}<small class="${waiting(p) ? 'ask' : ''}">${p.state ? flag(p) : 'Shell'}</small>${!reviewing && (!original || (linked && !canType && !p.hiddenOriginal && online)) ? remove : ''}</header>`;
    if (original && online && !linked && p.tab.panes.length > 1) node.querySelector('header').insertAdjacentHTML('beforeend',`<button data-pane-close="${p.id}" title="Remove only this pane…" aria-label="Remove pane · ${p.name}">${icon('close')}</button>`);
    if (!original) node.insertAdjacentHTML('beforeend', `<button class="origin" data-open="${p.id}">${source(p)} ↗</button>`);
    if (!online) {
      node.insertAdjacentHTML('beforeend', `<div class="offline"><h2>${hostOf(p).name} offline</h2><p>Editing suspended. ${p.draft ? 'Draft retained in the editing view.' : 'No live output.'}</p><button data-devices>Machines</button></div>`);
      return node;
    }
    if (p.hiddenOriginal && original) {
      node.insertAdjacentHTML('beforeend', `<div class="offline"><h2>Original hidden</h2><p>${p.name} · Editing in Focus. This slot will reopen when control returns.</p><button data-restore="${p.id}">Show original</button><button data-focus-pane="${p.id}">Open Focus</button></div>`);
      return node;
    }
    if (p.kind === 'Review queue') {
      node.querySelector('header small').textContent = 'All machines';
      attention.mount(node,p);
      return node;
    }
    if (p.kind === 'Bay console') {
      node.querySelector('header small').textContent = 'bay -i · Simulation';
      return library.mount(p,node);
    }
    if (p.kind === 'Browser') return browserPane(p,node);
    if (!p.state) return shellPane(p,node);
    if (p.atShell && !original) {
      node.insertAdjacentHTML('beforeend', `<div class="offline"><h2>Harness paused</h2><p>Messages are held until you resume the agent. This view cannot type into the shell.</p><button data-open="${p.id}">Open original</button></div>`);
      return node;
    }
    if (p.atShell) {
      node.querySelector('header strong').textContent = 'Shell';
      node.querySelector('header small').textContent = p.kind + ' paused';
      return shellPane(p,node);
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
    if (p.trail) {
      thread.classList.add('trailWork');
      thread.insertAdjacentHTML('beforeend', `<div class="trailPatch"><button type="button" data-trail-changes>src/hero.css <span>+2 −1  ›</span></button>
        <code>.trail-hero {</code><del>−   height: 420px;</del><ins>+   min-height: 100svh;</ins><ins>+   align-items: end;</ins><code>}</code></div>`);
      const changes = thread.querySelector('[data-trail-changes]');
      changes.disabled = reviewing;
      changes.onclick = () => checkout.show('changes');
    }
    if (canType && p.kind === 'Gents') thread.insertAdjacentHTML('beforeend','<div class="advanced"><button data-delegate title="Try an editable example in your prompt">Try a team review</button><a href="presentation.html">Present →</a></div>');
    attachNotes(p,thread);
    for (const text of p.notes) {
      const note = document.createElement('p');
      note.className = 'note';
      note.textContent = text;
      thread.append(note);
    }
    crew.mount(p,thread,canType);
    if (reviewing) {
      node.insertAdjacentHTML('beforeend', `<button class="jump" data-open="${p.id}">Go to original · ${position(p)} ↗</button>`);
    } else if (canType) {
      node.insertAdjacentHTML('beforeend', `<form><textarea rows="2" aria-label="Prompt for ${p.name}" placeholder="Ask ${p.kind}, name an agent or open a pane…" title="Enter to send · Shift+Enter for a new line · Local simulation"></textarea><button type="submit">Send</button></form>`);
      const input = node.querySelector('textarea');
      if (original && !linked) {
        const shell = document.createElement('button');
        shell.type = 'button';
        shell.textContent = 'Shell';
        shell.title = 'Pause this study harness · Ctrl+C with no selection';
        shell.onclick = () => deskTabs.pause(p, () => {
          p.atShell = true;
          p.shellLog ||= '$ ' + p.kind + '\n^C\nHarness paused · Resume to return to the same draft.\n';
          render(p);
          paneNode(p).querySelector('input').focus();
        });
        input.after(shell);
        input.onkeydown = e => {
          if (e.ctrlKey && e.key.toLowerCase() === 'c' && !e.isComposing && input.selectionStart === input.selectionEnd && !getSelection().toString()) {
            e.preventDefault();
            shell.click();
          }
        };
      }
      input.value = p.draft;
      input.addEventListener('keydown', e => {
        if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !e.repeat) {
          e.preventDefault();
          input.form.requestSubmit();
        }
      });
      input.oninput = () => { p.draft = input.value; mail.refresh(); };
      node.querySelector('form').onsubmit = e => {
        e.preventDefault();
        if (!p.draft.trim()) return input.focus();
        const text = p.draft.trim();
        if (workspaceRequest(p,text,{create,dialog,deskTabs,render,hostOf,inFocus}) || crew.submit(p,text) || mail.submit(p,text)) return;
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
    mail.mount(p,node,canType);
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
    for (const node of $('layout').querySelectorAll('article[data-pane]')) node.classList.toggle('chosen', +node.dataset.pane === current()?.id);
  }
  function aim(p) {
    const node = paneNode(p);
    if (!node) return;
    node.scrollIntoView({block:'nearest',inline:'nearest'});
    (node.querySelector('textarea') || node).focus({preventScroll:true});
  }
  function rememberView() {
    for (const node of $('layout').querySelectorAll('article[data-pane]')) {
      const p = panes.get(+node.dataset.pane);
      const body = node.querySelector('.thread,pre');
      if (!body || !p) continue;
      const input = node.querySelector('textarea');
      p[node.dataset.view] = {scroll:body.scrollTop,start:input?.selectionStart,end:input?.selectionEnd};
    }
  }
  function render(target) {
    rememberView();
    attention?.unmount();
    preview(null);
    if (target) select(target);
    sidebar();
    const key = inFocus ? focus.tab : active.tab;
    const view = inFocus ? 'focus' : 'home';
    const empty = !key.panes.length;
    document.body.classList.toggle('focusing', inFocus);
    $('emptyFocus').hidden = !empty;
    const web = !empty && key.last?.web;
    for (const surface of $('desk').querySelectorAll('.webSurface')) surface.hidden = surface !== web?.root;
    $('layout').hidden = empty || !!web;
    for (const node of $('layout').querySelectorAll('.trailBrowser')) browserLab.detach(panes.get(+node.dataset.pane));
    if (web) { updateNavigation(); return; }
    if (empty) {
      engine.render(key, []);
      if (inFocus) {
        $('emptyFocus').innerHTML = `<div>${icon('aim')}<h2>What needs your focus?</h2><p>Add agents from any machine. They start read-only. You decide when to take control.</p>${active.state && hostOf(active).online ? `<button data-add="${active.id}">Add ${active.name}</button>` : ''}<button data-pick-agent>Choose agents…</button></div>`;
      } else $('emptyFocus').innerHTML = startDesk(key.space);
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
    if (!p || p.ended) return;
    if (!hostOf(p).online) return devices();
    if (p.tab.shelved && !deskTabs.restore(p)) return;
    if (p.tab.empty && p.tab.space.last !== p.tab) p = p.tab.space.last.last;
    if (remember && active !== p && !active.tab.empty && !active.tab.shelved) previous.push(active);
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
    const selected = new Set(group.filter(p=>!p.ended));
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
  $('release').onclick = () => review.close();
  review.onclose = () => {
    if (current() && !$('modal').open) aim(current());
    if (!review.dataset.suspended) $('board').replaceChildren();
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
    const hint = document.activeElement.matches('input,textarea') ? 'Press Esc to leave the editor, then hold Shift and tap F' : !hostOf(p).online ? 'Offline · check machine' : p.writer === 'focus' ? 'Editing in Focus · original is read only' : inFocus && !focus.tab.panes.includes(p) ? 'Drag or use + to add a read-only view' : 'Click to open · Hover or Tab here, hold Shift and tap F for Focus';
    peek.innerHTML = `${map(p)}<div><strong>${p.name}</strong><small>${source(p)} · ${position(p)}</small>${p.parent ? `<small>Sub-agent of ${p.parent.kind} · ${p.parent.name}</small>` : ''}<small>${hint}</small></div>`;
    peek.style.top = Math.max(8, Math.min(row.getBoundingClientRect().top, innerHeight - peek.offsetHeight - 10)) + 'px';
  }
  function dialog(title, content, topic) {
    $('dialogHelp').dataset.guide = topic || '';
    $('heading').textContent = title;
    $('content').innerHTML = content;
    $('dialogHelp').hidden = true;
    $('modal').showModal();
    $('dialogHelp').hidden = !topic;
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
  function setViews(next) {
    Object.assign(preferences, next);
    attention?.configure();
    preview(null);
    sidebar();
    updateNavigation();
  }
  function showAgents(mode) {
    if ($('agents').hidden) document.querySelector('[aria-controls=agents]').click();
    document.body.classList.remove('collapsed');
    if (mobile.matches) sideOpen(true);
    setViews({agents:mode});
  }
  let auroraId = 0;
  function startAurora(mixed = false) {
    const host = hosts[1];
    if (!host.online) return devices();
    const suffix = ++auroraId > 1 ? ` ${auroraId}` : '';
    const space = {host,name:'Aurora · Bay'+suffix,project:'Aurora',branch:'feat/pulse',tabs:[]};
    host.spaces.unshift(space);
    const intro = mixed
      ? 'This shell and OMP share the Aurora Bay.\nThe browser is a local view, not a third guest session.\n\nChange the trail in the browser. Park Pulse using its tray icon,\nthen recover the tab to return to the same page.'
      : 'One terminal in this sample Bay.\nPark the tab to start recovery. Choose Terminal → Bay → Aurora to share it.\nTry 5-second timers in Customize navigation → Recovery → Try in a new sample Bay.';
    space.last = newTab(space,'Pulse',[['Shell','Pulse shell','','$ pwd\n/work/aurora\n\n'+intro]]);
    space.last.last.bay = space.lastBay = deskTabs.newBay(space,'Aurora'+suffix,'copy','/work/aurora');
    visit(space.last.last);
    if (mixed) {
      create('OMP','right',{runtime:space.lastBay});
      create('Browser','bottom');
      visit(space.last.panes[1],false);
    }
  }
  function settings(section) {
    customizeNavigation({dialog, icon, preferences, section, sample: mode => rail.sample(sampleAgents, mode), apply(next, message, sampleBay) {
      setViews(next);
      if (sampleBay) startAurora();
      if (message) $('status').textContent = message;
    }});
  }
  $('settings').onclick = () => settings('tabs');
  $('agentViews').onclick = e => {
    const button = e.target.closest('button');
    if (button) showAgents(button.dataset.mode);
  };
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
  document.addEventListener('keydown', e => {
    if (e.isComposing || e.repeat || e.ctrlKey || e.metaKey || e.altKey || !e.shiftKey || e.key.toLowerCase() !== 'f' || document.querySelector('dialog[open]')) return;
    if (e.target.closest('input,textarea,select,[contenteditable]')) return;
    const row = e.target.closest('#agents .agent') || $('agents').querySelector('.agent:hover');
    if (!row) return;
    e.preventDefault();
    const p = panes.get(+row.dataset.agent);
    if (hostOf(p).online) focus.add([p]); else devices();
  });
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
    const node = e.target.closest('article[data-pane]');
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
    const node = e.target.closest('article[data-pane]');
    if (!node || +node.dataset.pane === current()?.id) return;
    select(panes.get(+node.dataset.pane));
    highlight();
    sidebar();
    updateNavigation();
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !document.querySelector('dialog[open]')) {
      sideOpen(false);
      preview(null);
      if (e.target.matches('textarea,input')) e.target.blur();
    }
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
    if ('delegate' in data) crew.open(current());
    if (data.paneClose) deskTabs.closePane(panes.get(+data.paneClose));
    if (data.manageBay) openConsole(panes.get(+data.manageBay).bay);
    if (data.start === 'terminal') flow.launch('tab',true);
    if (data.start === 'browser') create('Browser','tab');
    if (data.start === 'files' || data.start === 'changes') checkout.show(data.start);
    if (data.start === 'projects') $('browseProjects').click();
    if (data.start === 'guides') openBook();
    if ('reopen' in data) {
      active.tab.space.showShelf = true;
      deskTabs.render(active,false);
      $('tabShelf').querySelector('button').focus();
    }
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
    if (data.hideOriginal) focus.hideOriginal(panes.get(+data.hideOriginal));
    if (data.restore) { const p = panes.get(+data.restore); p.hiddenOriginal = false; render(p); }
  });
  function openConsole(target) {
    const space = target?.checkout || active.tab.space;
    let tool = space.tabs.flatMap(tab=>tab.panes).find(p=>p.kind === 'Bay console');
    if (!tool) tool = newTab(space,'Bay console',[['Bay console','Bay console','']]).last;
    if (target) tool.library = {selected:target};
    visit(tool);
  }
  const bayUI = bayWorkspace({dialog,deskTabs,hosts,current,openConsole,create});
  const library = bayConsole({bayUI,deskTabs,panes,dialog,create,visit,checkout,bay,render});
  function openQueue() {
    const space = active.tab.space;
    if (!space.host.online) return devices();
    const existing = space.tabs.flatMap(tab=>tab.panes).find(p=>p.kind==='Review queue');
    const target = existing || newTab(space,'Review queue',[['Review queue','Review queue','']]).last;
    if (current() !== target || inFocus) visit(target);
  }
  const flow = workspaceFlow({dialog,settings,create,visit:id=>visit(panes.get(id)),current,hosts,mark,map,addSpace,openTrail,openBook,deskTabs,bayUI,openConsole,
    walkthrough:()=>guideSteps?.start()});
  let sampleSpace;
  function demo() {
    if ($('modal').open) $('modal').close();
    if (review.open) review.close();
    const [kind, choice] = location.hash.slice(1).split('/');
    if (kind === 'desk') visit(gents,false);
    if (kind === 'workspace') openTrail();
    if (kind === 'new-space') flow.newSpace();
    if (kind === 'start') {
      if (!sampleSpace) {
        const host = hosts[1];
        let name = 'Release review';
        for (let i = 2; host.spaces.some(s => s.name.toLowerCase() === name.toLowerCase()); i++) name = 'Release review ' + i;
        sampleSpace = addSpace(name,host,{autoStart:false});
      } else visit(sampleSpace.last.last);
      if (choice === 'terminal' || choice === 'bay') flow.launch('tab',true,choice === 'bay');
    }
    if (kind === 'crew') {
      openTrail();
      visit(trailAgent);
      crew.open(trailAgent);
    }
    if (kind === 'bay') bay();
    if (kind === 'bay-settings') bayUI.settings();
    if (kind === 'bay-new') bayUI.enroll(active.tab.space);
    if (kind === 'bay-console') {
      const space = active.tab.space;
      if (!deskTabs.library(space.host).length) {
        const root = bayUI.rootOf(space) || '/work/demo';
        const sample = deskTabs.newBay(space,'Sidebar experiment','copy',root);
        checkout.writeNote(sample.files,'Make the active space easier to spot.');
        const live = deskTabs.newBay(space,'Daily work','original',root);
        live.stopped = false;
        live.startedEmpty = true;
      }
      openConsole(deskTabs.library(space.host)[0]);
    }
    if (kind === 'terminal') flow.launch(choice === 'split' ? 'right' : 'tab',true,true);
    if (kind === 'parked') flow.allTabs(false,true);
    if (kind === 'shelf') {
      openTrail();
      active.tab.space.showShelf = true;
      deskTabs.park(active.tab);
    }
    if (kind === 'files' || kind === 'changes') checkout.show(kind);
    if (kind === 'messages') mail.demo();
    if (kind === 'projects') $('browseProjects').click();
    if (kind === 'settings') settings(['agents','alerts','recovery'].includes(choice) ? choice : 'tabs');
    if (kind === 'search' || kind === 'leader') palette?.open(kind === 'leader');
    if (kind === 'guided') guideSteps?.start();
    if (kind === 'welcome') guideSteps?.welcome();
    if (kind === 'queue' || kind === 'attention') {
      expandTeam();
      render();
      attention?.sample();
      if (kind === 'queue') openQueue();
    }
    if (kind === 'lifetime' || kind === 'bay-desk') startAurora(kind === 'bay-desk');
    if (kind === 'tabs') {
      if (Object.hasOwn(navigationSettings.choices.tabs, choice)) setViews({tabs:choice});
      else settings('tabs');
    }
    if (kind === 'agents') {
      expandTeam();
      showAgents(Object.hasOwn(navigationSettings.choices.agents, choice) ? choice : preferences.agents);
    }
    if (kind === 'gather') gather();
    if (kind === 'focus') focus.add([gents,linux,workers.find(p => p.kind === 'Claude Code')].filter(p=>p && !p.ended));
    if (kind === 'arrange') visit(linux);
    if (kind === 'machines') {
      devices();
      $('machineBook').querySelector('[data-view="map"]').click();
    }
  }
  const study = new URLSearchParams(location.search).get('review');
  const context = {hosts,workers,panes,current,visit,dialog,mark,source,flag,waiting,
    map,expandTeam,render,devices,settings,flow,checkout,openConsole,openQueue,preferences,
    openBook,create,deskTabs,home,sideOpen,newTab,previous};
  if (window !== parent && new URLSearchParams(location.search).has('tour')) {
    previewWalkthrough(context,linux);
  } else if (/^[ABC][123]$/.test(study)) {
    // Preserve the original alternatives only for the comparison walkthrough.
    render();
    ({A:reviewLaunch, B:reviewPalette, C:reviewAttention})[study[0]]({...context,variant:study[1]});
  } else {
    const fresh = !location.hash || ['#welcome','#guided'].includes(location.hash);
    guideSteps = reviewLaunch({...context,fresh});
    attention = reviewAttention(context);
    palette = reviewPalette({...context,walkthrough:guideSteps.start});
    if (!fresh) render();
    window.onhashchange = demo;
    if (location.hash) demo();
    else guideSteps.firstVisit();
  }
})();
