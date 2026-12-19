'use strict';

function reviewPalette({variant, hosts, workers, current, visit, mark, source, flag, waiting, map, devices, settings, flow, checkout, openConsole, openBook, create, sideOpen, deskTabs}) {
  const preview = variant === '2', leader = variant === '3';
  const groups = [
    ['A', 'Agents', 'agent'], ['P', 'Panes', 'Pair'], ['T', 'Tabs', 'layers'], ['F', 'Files', 'file'],
    ['M', 'Machines', 'server'], ['B', 'Bay', 'cube'], ['G', 'Spaces', 'Studio'], ['?', 'Settings & help', 'gear'],
  ].map(([key, name, glyph]) => ({key, name, art:icon(glyph)}));
  const recent = [];
  const panel = document.createElement('dialog');
  panel.id = 'reviewPalette';
  panel.dataset.variant = variant;
  panel.setAttribute('aria-label', leader ? 'Leader keys' : preview ? 'Search with preview' : 'Quick switcher');
  panel.innerHTML = `
    <div class="rp-bar">
      <button id="rpBack" aria-label="Back" hidden>${icon('left')}</button>
      <label>${icon('search')}<input id="rpQuery" role="combobox" aria-controls="rpList" aria-expanded="true" aria-autocomplete="list" aria-label="Search workspace" autocomplete="off" spellcheck="false" placeholder="Search workspace or run a command…" ${leader ? '' : 'autofocus'}></label>
      <button id="rpClose" aria-label="Close palette">Esc</button>
    </div>
    ${preview ? `<div id="rpScopes" role="group" aria-label="Filter results"><button data-rp="">All</button>${groups.map(g => `<button data-rp="${g.key}">${esc(g.name)}</button>`).join('')}</div>` : ''}
    <div class="rp-body">
      <div class="rp-results"><div id="rpCaption"></div><div id="rpList" role="listbox" aria-label="Results" ${leader ? 'tabindex="0" autofocus' : ''}></div></div>
      ${preview ? '<div id="rpPreview"><div id="rpDetail"></div><button id="rpGo" class="primary"></button></div>' : ''}
    </div>
    <div class="rp-foot"><span><kbd>↑</kbd><kbd>↓</kbd> Navigate</span><span id="rpHint"></span><span><kbd>Enter</kbd> <span id="rpVerb"></span></span></div>`;
  document.body.append(panel);
  const input = $('rpQuery'), list = $('rpList'), back = $('rpBack'), scopes = $('rpScopes');
  let entries, rows, selected, group, keys;

  // The checkout study exposes its Files search, not a filesystem. Index its sample paths only.
  const samplePaths = {
    Gentrix: ['src/sidebar.ts','src/shortcuts.ts','src/ui/rail.css','docs/navigation.md','tests/sidebar.test.ts','keys.toml','README.md'],
    Notes: ['navigation.md','research/keyboard.md','research/remote.md'],
    DefraDB: ['index/rebuild.go','bench/rebuild.toml','bench/baseline.csv'],
    Beacon: ['src/retention.ts','tests/retention.test.ts','docs/exports.md'],
    Ridgeline: ['src/hero.css','src/trails.ts','index.html'],
  };
  function openFile(p, path) {
    if (current() !== p) visit(p);
    checkout.show('files');
    const query = $('checkoutSearch');
    query.value = path;
    query.dispatchEvent(new Event('input'));
    const button = $('checkoutList').querySelector(`[data-file="${path}"]`);
    button.click();
    button.focus();
  }
  function catalog() {
    const result = [], active = current(), here = active ? source(active) : 'Focus';
    function add(key, name, art, context, run, details = {}) {
      const category = groups.find(g => g.key === key);
      const title = name.toLowerCase();
      const text = `${title} ${category.name} ${context} ${details.state || ''} ${details.tags || ''}`.toLowerCase();
      const id = details.id || `${key}:${name}:${context}`;
      result.push({category, name, title, art, context, run, text, id, verb:'Open', ...details});
    }
    function paneEntry(p) {
      add(p.state ? 'A' : 'P', p.name, mark(p), source(p), () => visit(p), {
        id:p.id, pane:p, state:flag(p) || p.kind, tags:`${p.kind} ${p.bay?.name || ''} ${p.tab.shelved ? 'parked' : ''}`,
        description:p.notes.at(-1) || p.answer || p.prompt, verb:'Go to pane', priority:waiting(p) ? 1 : 10,
      });
    }
    for (const p of workers) paneEntry(p);
    if (!$('tabTools').hidden && !$('splitTool').disabled) {
      for (const [side, name, key, glyph] of [['right','right','R','Pair'],['bottom','below','D','Stack']]) {
        add('P', `Split ${name}`, icon(glyph), 'New terminal', () => create('Shell',side), {
          key, priority:side === 'right' ? 2 : 12, tags:'command shell split down horizontal vertical', verb:'Split pane',
          description:`Open a terminal ${side === 'right' ? 'to the right of' : 'below'} ${active.name}. The existing pane stays open.`, location:here,
        });
      }
    }
    if (!$('tabTools').hidden) add('T','New tab',icon('plus'),here,() => flow.launch(), {tags:'command terminal browser shell agent', shortcut:'Alt T', description:'Choose a shell, agent or browser for this space.'});
    add('T','All tabs',icon('tiles'),'All machines',() => flow.allTabs(), {shortcut:'Alt O', tags:'parked layouts', description:'Browse open tabs and recover parked layouts across machines.'});
    add('G','New space',icon('plus'),'Choose a machine',flow.newSpace, {shortcut:'Alt N', description:'Choose a home and a first pane for a new space.'});
    if (active) {
      add('F','Files',icon('folder'),here,() => checkout.show('files'), {key:'F', description:'Browse the current checkout or search inside files.'});
      add('F','Git changes',icon('branch'),here,() => checkout.show('changes'), {key:'G', tags:'diff stage commit', description:'Inspect changes and review staged files in this checkout.', priority:7});
    }
    add('M','Machines',icon('server'),'Connections',devices, {key:'M', priority:6, description:'Inspect routes, connection status and spaces on each machine.'});
    add('B','Bay console',icon('cube'),'Manage Bays',() => openConsole(), {key:'C', priority:5, tags:'bay -i environments', description:'Browse live and draft environments on this machine.', location:here});
    add('?','Settings',icon('gear'),'Navigation',() => settings('tabs'), {key:'S', priority:8, tags:'preferences customize tabs recovery agents', description:'Choose tab layouts, agent views and recovery behavior.'});
    add('?','Appearance',icon('tune'),'Workspace',() => flow.customize(), {key:'A', tags:'settings theme background', description:'Adjust the workspace theme and background.'});
    add('?','Help',icon('document'),'Handbook',openBook, {key:'H', shortcut:'F1', tags:'guides documentation shortcuts', description:'Read the Gentrix handbook in a workspace tab.'});

    const bindings = new Map();
    function indexFiles(p) {
      const binding = p.bay?.files || p.tab.checkout;
      if (!p.tab.shelved && p.tab.space.host.online && !bindings.has(binding)) bindings.set(binding,p);
    }
    if (active) indexFiles(active);
    hosts.forEach((host, index) => {
      add('M',host.name,icon(host.local ? 'screen' : 'server'),host.local ? 'Local' : 'SSH',() => {
        devices();
        $('machineResults').querySelector(`[data-machine="${index}"]`).click();
      }, {state:host.online ? 'Online' : 'Offline', verb:'Inspect machine', description:host.spaces.map(s => `${s.name} · ${s.branch}`).join('\n')});
      for (const bay of deskTabs.library(host)) add('B',bay.name,icon('cube'),host.name,() => openConsole(bay), {state:bay.mode === 'copy' ? 'Draft' : 'Live', description:bay.root});
      for (const space of host.spaces) {
        add('G',space.name,icon('Studio'),host.name,() => visit(space.last.last), {state:space.branch, description:space.tabs.map(t => t.name).join(' · ') || 'No open tabs'});
        for (const tab of space.tabs) {
          add('T',tab.name,icon('layers'),`${host.name} / ${space.name}`,() => visit(tab.last), {
            pane:tab.last, state:tab.shelved ? 'Parked' : `${tab.panes.length} ${tab.panes.length === 1 ? 'pane' : 'panes'}`,
            description:tab.panes.map(p => p.name).join(' · '), priority:tab === active?.tab ? 3 : 15,
          });
          for (const p of tab.panes) {
            if (!p.state) paneEntry(p);
            indexFiles(p);
          }
        }
      }
    });
    for (const [binding,p] of bindings) {
      const context = `${binding.host.name} / ${binding.draftBay?.name || binding.name}`;
      function file(path, priority) {
        add('F',path.split('/').at(-1),icon('file'),context,() => openFile(p,path), {
          id:`${context}:${path}`, tags:path, location:binding.branch, description:path, verb:'Open file', priority,
        });
      }
      if (binding.branch !== '~') {
        for (const path of samplePaths[binding.project || binding.name] || []) file(path,p === active && path === 'src/sidebar.ts' ? 4 : 20);
        if (binding.branch === 'ci/linux') file('tests/snapshots/sidebar.png');
      }
      if (p.bay && checkout.note(binding) !== null) file('review.txt');
    }
    if (!leader) return result;
    for (const category of groups) {
      category.items = result.filter(item => item.category === category);
      const taken = new Set(category.items.map(item => item.key));
      for (const item of category.items) {
        if (item.key) continue;
        item.key = [...item.name.toUpperCase() + '1234567890ABCDEFGHIJKLMNOPQRSTUVWXYZ'].find(k => /[A-Z0-9]/.test(k) && !taken.has(k));
        taken.add(item.key);
      }
    }
    return result;
  }

  function matches() {
    if (keys) return group ? group.items : groups;
    const terms = input.value.trim().toLowerCase().split(/\s+/).filter(t => t && t !== 'on');
    const results = [];
    for (const item of entries) {
      if (group && item.category !== group) continue;
      if (!terms.every(term => item.text.includes(term))) continue;
      const rank = terms.length ? terms.reduce((score, t) => score + (item.title === t ? 0 : item.title.startsWith(t) ? 1 : item.title.includes(t) ? 2 : 3), 0) : 0;
      const recency = recent.indexOf(item.id);
      item.score = rank * 100 + (recency >= 0 ? recency - recent.length : item.priority ?? 30);
      results.push(item);
    }
    return results.sort((a,b) => a.score - b.score);
  }
  function option(item, i) {
    const meta = item.items ? `${item.items.length}` : item.state || item.shortcut || item.category.name;
    return `<div role="option" id="rpOption${i}" aria-selected="false" data-rp-index="${i}">
      ${keys && item.key ? `<kbd>${esc(item.key)}</kbd>` : ''}${item.art}
      <span class="rp-copy"><strong>${esc(item.name)}</strong>${item.context ? `<small>${esc(item.context)}</small>` : ''}</span>
      <span class="rp-meta${item.state === 'Needs you' ? ' rp-ask' : ''}">${esc(meta)}</span>${item.items ? icon('right') : ''}
    </div>`;
  }
  function detail(item) {
    $('rpPreview').hidden = !item;
    if (!item) return;
    const p = item.pane;
    $('rpDetail').innerHTML = `<div class="rp-kind">${item.art}${esc(p?.state && item.category.key === 'A' ? p.kind : item.category.name)}<span class="${item.state === 'Needs you' ? 'rp-ask' : ''}">${esc(item.state || item.shortcut || '')}</span></div>
      <h2>${esc(item.name)}</h2><small>${esc(item.context)}</small>
      ${p?.state && item.category.key === 'A' ? `<strong>${esc(p.prompt)}</strong>` : ''}
      <p>${esc(item.description || item.location || item.context)}</p>
      ${p ? `<div class="rp-location">${map(p)}<div>${esc(p.tab.name)}<small>${esc(p.tab.checkout.branch)}</small></div></div>` : item.location ? `<div class="rp-location">${icon('pin')}${esc(item.location)}</div>` : ''}`;
    $('rpDetail').scrollTop = 0;
    $('rpGo').innerHTML = `${item.verb}${icon('arrow')}`;
  }
  function select(index, scroll = true) {
    if (selected !== undefined) list.children[selected].setAttribute('aria-selected','false');
    const owner = keys ? list : input;
    selected = rows.length ? (index + rows.length) % rows.length : undefined;
    if (rows.length) {
      const node = list.children[selected];
      node.setAttribute('aria-selected','true');
      owner.setAttribute('aria-activedescendant',node.id);
      if (scroll) node.scrollIntoView({block:'nearest'});
    } else owner.removeAttribute('aria-activedescendant');
    if (preview) detail(rows[selected]);
    $('rpVerb').textContent = rows[selected]?.verb || (keys ? 'Choose' : 'Open');
  }
  function paint() {
    panel.classList.toggle('rp-keys',keys);
    panel.classList.toggle('rp-root',keys && !group);
    back.hidden = !group && (!leader || keys);
    input.placeholder = keys ? 'Press / or click to search' : 'Search workspace or run a command…';
    input.setAttribute('aria-expanded',!keys);
    if (preview) for (const button of scopes.children) button.setAttribute('aria-pressed',button.dataset.rp === (group?.key || ''));
    rows = matches();
    $('rpCaption').innerHTML = keys ? (group ? `<kbd>${esc(group.key)}</kbd> ${esc(group.name)}` : 'Choose a group') :
      input.value || group ? `${rows.length} ${rows.length === 1 ? 'match' : 'matches'}` : recent.length ? 'Recent & suggested' : 'Suggested';
    $('rpHint').innerHTML = keys ? '<kbd>/</kbd> Search' : '<kbd>Esc</kbd> ' + (leader || group ? 'Back' : 'Close');
    list.innerHTML = rows.length ? rows.map(option).join('') : '<div class="rp-empty" role="status">No matches. Try a name, file or command.</div>';
    list.scrollTop = 0;
    selected = undefined;
    (keys ? input : list).removeAttribute('aria-activedescendant');
    select(0,false);
  }
  function show(next, chords, query = '') {
    group = next;
    keys = chords;
    input.value = query;
    paint();
    (keys ? list : input).focus({preventScroll:true});
  }
  function run(item) {
    if (!item) return;
    if (item.items) return show(item,true);
    panel.close();
    const old = recent.indexOf(item.id);
    if (old >= 0) recent.splice(old,1);
    recent.unshift(item.id);
    if (recent.length > 3) recent.pop();
    item.run();
    // A remembered Files sheet can cover the destination in a small workspace.
    if (item.category.key !== 'F' && $('checkout').classList.contains('co-overlay') && !$('checkout').hidden && !document.querySelector('dialog[open]')) {
      $('checkoutClose').click();
    }
  }
  function escape() {
    if (group || (leader && !keys)) show(null,leader);
    else panel.close();
  }
  function open() {
    sideOpen(false);
    entries = catalog();
    show(null,leader);
    panel.showModal();
  }
  back.onclick = escape;
  $('rpClose').onclick = () => panel.close();
  panel.onclick = e => { if (e.target === panel) panel.close(); };
  panel.oncancel = e => { e.preventDefault(); escape(); };
  input.onfocus = () => { if (keys) show(null,false); };
  input.oninput = paint;
  if (preview) {
    $('rpGo').onclick = () => run(rows[selected]);
    scopes.onclick = e => {
      const button = e.target.closest('button');
      if (button) show(groups.find(g => g.key === button.dataset.rp),false,input.value);
    };
  }
  list.onmousedown = e => e.preventDefault();
  list.onclick = e => {
    const option = e.target.closest('[role=option]');
    if (!option) return;
    const index = +option.dataset.rpIndex;
    if (preview && e.pointerType === 'touch' && index !== selected) select(index,false);
    else run(rows[index]);
  };
  list.onpointermove = e => {
    if (e.pointerType !== 'mouse') return;
    const option = e.target.closest('[role=option]');
    if (option && +option.dataset.rpIndex !== selected) select(+option.dataset.rpIndex,false);
  };
  panel.onkeydown = e => {
    if (e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === 'Escape') { e.preventDefault(); escape(); return; }
    if (e.target !== list && e.target !== input) return;
    const step = keys && !group ? 2 : 1;
    const delta = {ArrowUp:-step, ArrowDown:step, ArrowLeft:-1, ArrowRight:1}[e.key];
    if (delta && (keys || !['ArrowLeft','ArrowRight'].includes(e.key))) {
      e.preventDefault();
      if (rows.length) select(selected + delta);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (!e.repeat) run(rows[selected]);
    } else if (keys && e.key === 'Backspace') {
      e.preventDefault();
      if (!e.repeat) escape();
    } else if (keys && e.key.length === 1) {
      e.preventDefault();
      if (e.repeat) return;
      const item = rows.find(row => row.key === e.key.toUpperCase());
      if (item) run(item);
      else show(null,false,e.key === '/' ? '' : e.key);
    }
  };
  $('findSpace').onclick = open;
  $('findSpace').setAttribute('aria-keyshortcuts','Control+K Meta+K');
  // Handle only the explicit launcher before the workspace's document shortcut. Chords stay inside the dialog.
  window.addEventListener('keydown', e => {
    if (e.defaultPrevented || e.isComposing || e.altKey || e.shiftKey || !(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 'k') return;
    if (document.querySelector('dialog[open]:not(#reviewPalette)')) return;
    e.preventDefault();
    if (e.repeat) return;
    if (panel.open) panel.close();
    else open();
  },true);
  open();
}
