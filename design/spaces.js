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
          ['Gents', 'Sidebar navigation', 'Working', 'How do we keep remote work close without losing our place?', 'Keep one home for every pane. Show machines above the spaces they own and keep agents within reach below.', 'Try Gather to compare the sidebar reviews, or drag Codex · Linux checks to an edge. The original stays on Studio.'],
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
  let serial = 0;
  for (const host of hosts) for (const space of host.spaces) {
    space.host = host;
    for (const tab of space.tabs) {
      tab.space = space;
      tab.links = new Map();
      tab.panes = tab.items.map(([kind, name, state, prompt, answer, tip], index) => {
        const pane = { id: ++serial, tab, kind, name, state, prompt, answer, tip, index, draft: '', notes: [] };
        panes.set(pane.id, pane);
        return pane;
      });
      tab.last = tab.panes[0];
    }
    space.last = space.tabs[0];
  }
  const workers = [...panes.values()].filter(p => p.state);
  const hostOf = p => p.tab.space.host;
  const source = p => `${hostOf(p).name} / ${p.tab.space.name} / ${p.tab.name}`;
  const position = p => [['Only pane'], ['Left', 'Right'], ['Left', 'Top right', 'Bottom right']][p.tab.panes.length - 1][p.index];
  const mark = p => `<img alt="" class="tool" src="${p.state ? 'harnesses/' + agents[p.kind] : 'trace.svg'}">`;
  const flag = p => hostOf(p).online ? p.state : 'Offline';
  const waiting = p => flag(p) === 'Needs you';
  const previous = [];
  let active = panes.get(1), needsOnly = false;
  const sideOpen = open => document.body.classList.toggle('show', open);
  function map(p) {
    return `<span class="map grid-${p.tab.panes.length}" aria-hidden="true">${p.tab.panes.map(t => `<i class="${t === p ? 'target' : ''}"></i>`).join('')}</span>`;
  }
  const projects = Object.groupBy(workers.filter(p => p.tab.space.project), p => p.tab.space.project);
  $('projects').querySelector('nav').innerHTML = Object.entries(projects).map(([name, group]) => {
    const count = new Set(group.map(hostOf)).size;
    return `<button data-project="${name}">${name}<small>${group.length} agent${group.length === 1 ? '' : 's'} · ${count} host${count === 1 ? '' : 's'}</small></button>`;
  }).join('');
  function sidebar() {
    $('spaces').innerHTML = hosts.map((host, i) => `<div class="machine">
      <button data-host="${i}" aria-expanded="${!host.folded}">${icon('arrow')}${host.name}<small>${!host.online ? 'Offline' : host.local ? 'Local' : 'Remote'}</small></button>
      ${host.folded ? '' : host.spaces.map(space => `<button data-open="${space.last.last.id}" ${host.online ? '' : 'disabled'} aria-current="${space === active.tab.space}">
        <span class="initial">${space.name[0]}</span><span>${space.name}<small>${space.branch}</small></span><small>${space.tabs.length}</small></button>`).join('')}</div>`).join('');
    $('filter').textContent = `Needs you ${workers.filter(waiting).length}`;
    $('filter').setAttribute('aria-pressed', needsOnly);
    const visible = workers.filter(p => !needsOnly || waiting(p)).sort((a,b) => Number(waiting(b)) - Number(waiting(a)));
    $('agents').innerHTML = visible.map(p => {
      const linked = active.tab.links.has(p);
      return `<div class="agent" data-agent="${p.id}">
        <button data-open="${p.id}" draggable="${p.tab !== active.tab && hostOf(p).online}" aria-current="${p === active}" aria-label="${p.kind} · ${p.name} · ${source(p)} · ${flag(p)}">
          ${mark(p)}<span>${p.kind}<small>${p.name} · ${hostOf(p).name}</small></span><b class="${waiting(p) ? 'ask' : ''}">${flag(p)}</b>
        </button>${p.tab === active.tab ? '' : `<button data-link="${p.id}" aria-pressed="${linked}" aria-label="${linked ? 'Unlink' : 'Show beside'} ${p.kind} · ${p.name}" ${!linked && !hostOf(p).online ? 'disabled' : ''}>${icon(linked ? 'close' : 'bring')}</button>`}
      </div>`;
    }).join('') || '<p>No requests waiting.</p>';
  }
  function tabs() {
    const { tab } = active, { space } = tab;
    $('path').innerHTML = `${space.host.name}${icon('arrow')}<strong>${space.name}</strong>`;
    $('tabs').innerHTML = space.tabs.map(item => `<button data-open="${item.last.id}" aria-current="${item === tab}">${map(item.last)}${item.name}</button>`).join('');
    $('return').hidden = !previous.length;
    $('return').title = previous.length ? `Back to ${source(previous.at(-1))} · ${previous.at(-1).name}` : '';
    $('status').textContent = `${source(active)} · ${position(active)} · ${active.name}`;
  }
  function surface(p, link = false, gathered = false) {
    const node = document.createElement('article');
    node.dataset.pane = p.id;
    node.setAttribute('aria-label', `${p.name} · ${source(p)}`);
    node.tabIndex = -1;
    node.innerHTML = `<header>${mark(p)}<strong>${p.kind === 'Shell' ? p.name : p.kind}</strong>
      <small>${link ? 'Read only' : p.name === p.kind || !p.state ? position(p) : flag(p)}</small>
      ${gathered ? `<b class="${waiting(p) ? 'ask' : ''}">${flag(p)}</b>` : link ? `<button aria-label="Position ${p.name}" data-position="${p.id}">${icon('move')}</button><button aria-label="Remove link to ${p.name}" data-link="${p.id}">${icon('close')}</button>` : ''}</header>`;
    if (link) node.insertAdjacentHTML('beforeend', `<button class="origin" data-open="${p.id}">${source(p)} ↗</button>`);
    if (!hostOf(p).online) {
      node.insertAdjacentHTML('beforeend', `<p class="offline">${hostOf(p).name} offline · no live output</p>`);
      return node;
    }
    if (!p.state) {
      const pre = document.createElement('pre');
      pre.textContent = p.prompt;
      node.append(pre);
      return node;
    }
    node.insertAdjacentHTML('beforeend', `<div class="thread"><small>${p.name}</small><h2>${p.prompt}</h2><p>${p.answer}</p>${!link && p.tip ? `<p class="tip">${p.tip}</p>` : ''}</div>`);
    const thread = node.querySelector('.thread');
    for (const text of p.notes) {
      const note = document.createElement('p');
      note.className = 'note';
      note.textContent = text;
      thread.append(note);
    }
    if (link) {
      node.insertAdjacentHTML('beforeend', `<button class="jump" data-open="${p.id}">Go to original · ${position(p)} ↗</button>`);
    } else {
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
        render(true);
      };
    }
    return node;
  }
  function select(p) {
    active = p;
    p.tab.last = p;
    p.tab.space.last = p.tab;
    p.tab.space.host.folded = false;
    for (const node of $('layout').children) node.classList.toggle('chosen', Number(node.dataset.pane) === p.id);
    sidebar();
    tabs();
  }
  const edges = ['left', 'right', 'top', 'bottom'];
  function showLinks(last) {
    const links = active.tab.links;
    $('beside').hidden = !links.size;
    $('beside').replaceChildren();
    const lanes = new Map();
    for (const [p, edge] of links) {
      if (!lanes.has(edge)) {
        const lane = document.createElement('div');
        lane.dataset.edge = edge;
        lanes.set(edge, lane);
        $('beside').append(lane);
      }
      lanes.get(edge).append(surface(p, true));
    }
    for (const thread of $('beside').querySelectorAll('.thread:has(.note)')) thread.scrollTop = thread.scrollHeight;
    if (last) $('beside').querySelector(`[data-pane="${last.id}"]`).scrollIntoView({ block: 'nearest' });
  }
  function render(focus) {
    $('layout').className = 'grid-' + active.tab.panes.length;
    $('layout').replaceChildren(...active.tab.panes.map(p => surface(p)));
    select(active);
    showLinks();
    for (const thread of $('layout').querySelectorAll('.thread:has(.note)')) thread.scrollTop = thread.scrollHeight;
    if (focus) {
      const pane = $('layout').querySelector('.chosen');
      pane.scrollIntoView({ block: 'nearest' });
      (pane.querySelector('textarea') || pane).focus({ preventScroll: true });
      $('spaces').querySelector('[aria-current=true]').scrollIntoView({ block: 'nearest' });
    }
  }
  function visit(p, remember = true) {
    if (!hostOf(p).online) {
      $('status').textContent = `${source(p)} offline · stayed in ${active.name}`;
      return devices();
    }
    if (remember && active !== p) previous.push(active);
    sideOpen(false);
    active = p;
    render(true);
  }
  function link(p, edge) {
    const links = active.tab.links;
    if (edge && (active.tab === p.tab || !hostOf(p).online)) return;
    if (edge) links.set(p, edge); else links.delete(p);
    sideOpen(false);
    sidebar();
    showLinks(edge && p);
    $('status').textContent = edge ? `${p.kind} · ${source(p)} · ${edge} · read only` : `View removed · ${p.kind} stays in ${source(p)}`;
  }

  // Gather never reparents a pane. The underlying desk keeps its DOM, scroll and selection.
  const review = $('review');
  function gather(group = projects.Gentrix) {
    const selected = new Set(group);
    const board = $('board');
    const presets = { review: p => p.tab.space.project === 'Gentrix', waiting, all: () => true };
    function paint() {
      const list = [...selected];
      const count = new Set(list.map(hostOf)).size;
      $('summary').textContent = `${list.length} view${list.length === 1 ? '' : 's'} · ${count} machine${count === 1 ? '' : 's'} · read only`;
      for (const button of $('sets').querySelectorAll('[data-set]')) {
        button.setAttribute('aria-pressed', workers.every(p => selected.has(p) === presets[button.dataset.set](p)));
      }
      for (const button of $('picks').children) button.setAttribute('aria-pressed', selected.has(panes.get(+button.dataset.pick)));
      board.replaceChildren(...list.map(p => surface(p, true, true)));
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
    $('resume').textContent = `Release or Esc → ${source(active)} · ${active.name}`;
    review.showModal();
    paint();
  }
  $('gather').onclick = () => gather(needsOnly ? workers.filter(waiting) : undefined);
  $('release').onclick = () => review.close();
  review.onclose = () => {
    const pane = $('layout').querySelector('.chosen');
    (pane.querySelector('textarea') || pane).focus({ preventScroll: true });
    $('board').replaceChildren();
  };
  function preview(row) {
    const peek = $('peek');
    peek.hidden = !row || mobile.matches;
    if (peek.hidden) return;
    const p = panes.get(Number(row.dataset.agent));
    peek.innerHTML = `${map(p)}<div><strong>${p.name}</strong><small>${source(p)} · ${position(p)}</small><small>${!hostOf(p).online ? 'Offline · check machine' : 'Name → jump' + (p.tab === active.tab ? '' : ' · drag to an edge' + (active.tab.links.has(p) ? ' · × unlinks' : ' · split → right'))}</small></div>`;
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
      render(false);
      $('status').textContent = `${host.name} ${host.online ? 'reconnected' : 'offline'} · focus unchanged`;
    });
  }
  $('machines').onclick = devices;
  $('help').onclick = () => dialog('Try the workspace', `<p>One home for each pane. The Agents list points there, even when its machine is folded.</p>
    <ol><li>Write a draft in Gents. Find <strong>Codex · Linux checks</strong> under Agents.</li>
    <li>Hover or focus its name to see the exact split. Select it to jump. <strong>Back</strong> returns to your draft.</li>
    <li><strong>Gather</strong> opens a temporary review. Compare all agents, only waiting requests or your own selection. <strong>Release</strong> restores your draft.</li>
    <li><strong>Magnetic panes:</strong> drag an agent to the glowing edge of the desk. Or use ${icon('bring')} to link on the right, then ${icon('move')} to reposition. On a phone, edges stack in reading order.</li>
    <li>Drag the divider between Spaces and Agents or use the arrow keys. Click either heading to fold it. Add <strong>Projects</strong> to gather by project.</li>
    <li>Go to the original, record a note, then go Back. Remove the link with ×. Try disconnecting Studio under Machines.</li></ol>
    <p>This is a local interaction study. Machines and outputs are examples. Notes stay in memory until reload.</p>`);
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
  $('removeProjects').onclick = $('addProjects').onclick = () => {
    $('projects').hidden = !$('projects').hidden;
    $('addProjects').hidden = !$('projects').hidden;
  };

  function positionLink(p) {
    dialog('Magnetic panes', `<p>Bring <strong>${p.kind} · ${p.name}</strong> here from ${source(p)}. Pick an edge or drag the agent there. The original stays put.</p>
      <div id="edges">${edges.map(edge => `<button data-place="${edge}" aria-pressed="${active.tab.links.get(p) === edge}"><span class="diagram ${edge}"></span>${edge}</button>`).join('')}</div>
      <p>Read only · one link per agent in this tab. Narrow screens stack these views.</p>`);
    for (const button of $('edges').children) button.onclick = () => {
      $('modal').close();
      link(p, button.dataset.place);
    };
  }
  const desk = $('desk'), guide = $('guide');
  let dragged;
  $('agents').ondragstart = e => {
    const button = e.target.closest('button[draggable=true]');
    if (!button) return e.preventDefault();
    dragged = panes.get(+button.dataset.open);
    e.dataTransfer.effectAllowed = 'link';
    e.dataTransfer.setData('text/plain', dragged.name);
    preview(null);
  };
  function endDrag() {
    dragged = null;
    guide.hidden = true;
  }
  $('agents').ondragend = endDrag;
  desk.ondragleave = e => { if (!desk.contains(e.relatedTarget)) guide.hidden = true; };
  function nearestEdge(e) {
    const r = desk.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
    const distances = [x, 1-x, y, 1-y];
    const min = Math.min(...distances);
    return min <= .32 ? edges[distances.indexOf(min)] : '';
  }
  desk.ondragover = e => {
    if (!dragged) return;
    e.preventDefault();
    const edge = nearestEdge(e);
    e.dataTransfer.dropEffect = edge ? 'link' : 'none';
    if (!guide.hidden && guide.className === edge) return;
    guide.hidden = false;
    guide.className = edge;
    guide.textContent = edge ? `${dragged.kind} · ${edge} · read only` : 'Move to an edge to link · Esc cancels';
  };
  desk.ondrop = e => {
    if (!dragged) return;
    e.preventDefault();
    const edge = nearestEdge(e), p = dragged;
    endDrag();
    if (edge) link(p, edge);
  };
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
  // Don't reopen the locator under a stationary pointer when a jump redraws the list.
  let hovered;
  $('agents').onpointermove = e => {
    const row = e.target.closest('.agent');
    if (row !== hovered) preview(row);
    hovered = row;
  };
  $('agents').onpointerleave = () => { hovered = null; preview(null); };
  $('agents').addEventListener('focusin', e => preview(e.target.closest('.agent')));
  $('agents').addEventListener('focusout', () => preview(null));
  for (const type of ['pointerdown','focusin']) $('layout').addEventListener(type, e => {
    const node = e.target.closest('article');
    if (node && Number(node.dataset.pane) !== active.id) select(panes.get(Number(node.dataset.pane)));
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !$('modal').open) { sideOpen(false); preview(null); }
  });
  document.addEventListener('click', e => {
    const btn = e.target.closest('button');
    if (!btn) return;
    preview(null);
    const data = btn.dataset;
    if ('close' in data) $('modal').close();
    if (data.project) gather(projects[data.project]);
    if (data.open) {
      if (review.open) review.close();
      visit(panes.get(Number(data.open)));
    }
    if (data.position) positionLink(panes.get(+data.position));
    if (data.link) {
      const p = panes.get(+data.link);
      link(p, active.tab.links.has(p) ? null : 'right');
    }
    if (data.host) {
      const host = hosts[data.host];
      host.folded = !host.folded;
      sidebar();
      $('spaces').querySelector(`[data-host="${data.host}"]`).focus();
    }
  });
  render(false);
  function demo() {
    if ($('modal').open) $('modal').close();
    if (review.open) review.close();
    if (location.hash === '#gather') gather();
    if (location.hash === '#magnetic') positionLink(workers.find(p => p.name === 'Linux checks'));
    if (location.hash === '#machines') {
      devices();
      $('machineBook').querySelector('[data-view="map"]').click();
    }
  }
  window.onhashchange = demo;
  demo();
})();
