'use strict';

// A checkout is a local sample. A change holds two versions of one independent
// block; moving that block to the index never replaces the rest of the file.
function createCheckout({root, icon}) {
  const change = (side, before, after) => ({side, before, after});
  const file = (path, ...parts) => ({path, parts});
  function examples(space) {
    if (space.branch === '~') return [];
    if (space.project === 'Ridgeline') return [
      file('src/hero.css', '.trail-hero {', change('unstaged','  height: 420px;', '  min-height: 100svh;\n  align-items: end;'), '}'),
      file('src/trails.ts', 'export const trails = ["Skyline Trail", "Mist Trail", "Hidden Lake"];'),
      file('index.html', '<main class="trail-hero">Skyline Trail</main>'),
    ];
    if (space.name === 'Notes') return [
      file('navigation.md', `# Navigation

- A place for every workspace
- Jump directly to an agent
- Never duplicate a running job`),
      file('research/keyboard.md', `# Keyboard review

Escape returns to the opener.
Keep a visible focus ring.`),
      file('research/remote.md', `# Remote work

Show the host before the path.
Keep offline drafts on screen.`),
    ];
    if (space.name === 'DefraDB') return [
      file('index/rebuild.go', 'package index\n\nfunc batchSize(warm bool) int {',
        change('unstaged', '\treturn 64', '\tif warm {\n\t\treturn 512\n\t}\n\treturn 64'), '}'),
      file('bench/rebuild.toml', '[index]', change('staged', 'runs = 3', 'runs = 10'), 'rows = 50000'),
      file('bench/baseline.csv', 'pass,ms\ncold,118\nwarm,64'),
    ];
    if (space.name === 'Beacon') return [
      file('src/retention.ts', 'const day = 86_400_000;', change('staged', 'const limit = 30 * day;', 'export const limit = 30 * day;'),
        '\nexport function expires(age: number) {', change('unstaged', '  return age >= limit;', '  return age > limit;'), '}'),
      file('tests/retention.test.ts', change('untracked', null, `import { expires, limit }
  from '../src/retention';

test('keeps day 30', () => {
  expect(expires(limit)).toBe(false);
});`)),
      file('docs/exports.md', '# Exports\n\nKeep the last 30 days of exports.'),
    ];
    const ci = space.branch === 'ci/linux';
    const sidebar = file('src/sidebar.ts', 'type Space = {\n  name: string;',
      change('staged', '  host?: string;', '  host: string;\n  online: boolean;'),
      '};\n\nexport function label(s: Space) {',
      change('unstaged', '  return s.name;', '  const host = s.online\n    ? s.host : `${s.host} offline`;\n  return `${host} / ${s.name}`;'), '}');
    const files = [sidebar,
      file('src/shortcuts.ts', 'export const shortcuts = {',
        change('unstaged', `  files: 'Ctrl+1',
  changes: 'Ctrl+2',
  focus: 'Ctrl+3',
  search: 'Ctrl+4',
  next: 'Ctrl+5',
  back: 'Ctrl+6',`, `  files: 'Alt+1',
  changes: 'Alt+2',
  focus: 'Alt+3',
  search: 'Alt+4',
  next: 'Alt+5',
  back: 'Alt+6',`), '};'),
      file('src/ui/rail.css', `.rail {
  display: flex;
  flex-direction: column;
  width: clamp(282px, 22vw, 325px);
}

.rail :focus-visible {
  outline: 2px solid var(--accent);
}`),
      file('docs/navigation.md', '# Navigation\n', change('staged', 'Use the sidebar to switch.', 'Choose a space by machine.\nUse Focus to link agents.')),
      file('tests/sidebar.test.ts', change('untracked', null, `import { label } from '../src/sidebar';

test('identifies the host', () => {
  const s = { name: 'Gentrix',
    host: 'Studio', online: true };
  expect(label(s)).toBe('Studio / Gentrix');
});`)),
      file('keys.toml', '[navigation]', change('unstaged', 'files = "Ctrl+1"\nchanges = "Ctrl+2"', 'files = "Alt+1"\nchanges = "Alt+2"\nfocus = "Alt+3"\nsearch = "Alt+4"')),
      file('README.md', '# Gentrix\n\nOne home for spaces, agents and shells.\n\n## Design lab\n\nOpen a space to explore its tabs.'),
    ];
    if (ci) {
      for (const f of files) f.parts = f.parts.map(part => part.after ?? part);
      files.unshift({...file('tests/snapshots/sidebar.png', change('unstaged', '18,420 bytes', '17,680 bytes')), binary: true});
    }
    return files;
  }

  const groups = {staged: 'Staged', unstaged: 'Unstaged', untracked: 'Untracked'};
  const has = (f, side) => f.parts.some(part => part.side === side);
  const sides = f => Object.keys(groups).filter(side => has(f, side));
  const basename = path => path.split('/').at(-1);
  const folder = path => path.slice(0, Math.max(0, path.lastIndexOf('/')));
  const text = f => f.parts.map(part => part.after ?? part).join('\n');
  const lines = value => value === null ? [] : value.split('\n');
  function totals(f, side) {
    if (f.binary) return '<span class="co-counts">Binary</span>';
    let add = 0, remove = 0;
    for (const part of f.parts) if (part.side === side) {
      add += lines(part.after).length;
      remove += lines(part.before).length;
    }
    return `<span class="co-counts"><span>+${add}</span> <span>−${remove}</span></span>`;
  }

  const states = new Map();
  function initial(space) {
    const files = examples(space);
    const first = files[0];
    const expanded = new Set();
    if (first) for (let dir = folder(first.path); dir; dir = folder(dir)) expanded.add(dir);
    return {
      open: false, mode: 'files', files, expanded, kept: new Set(), selected: new Set(), draft: '',
      views: {
        files: {width: 392, path: first?.path, query: '', scroll: 0, positions: new Map()},
        changes: {width: 432, path: first?.path, side: first && sides(first)[0], query: '', scroll: 0, positions: new Map()},
      },
    };
  }

  root.setAttribute('aria-label', 'Files and Changes');
  root.innerHTML = `<div id="checkoutGrip" tabindex="0" role="separator" aria-orientation="vertical" aria-label="Resize Files and Changes" title="Drag or use arrow keys · Double-click to reset"></div>
    <div class="co-sheet">
      <div class="co-head">
        <div class="co-tabs" role="group" aria-label="Inspector view">
          <button data-inspect="files" aria-controls="checkoutBody">${icon('folder')}Files</button>
          <button data-inspect="changes" aria-controls="checkoutBody">Changes<span id="checkoutCount"></span></button>
        </div>
        <button class="help-dot" data-guide="checkout" aria-label="About Files and Changes">?</button>
        <button id="checkoutClose" aria-label="Close inspector" title="Close · Escape">${icon('close')}</button>
      </div>
      <div class="co-context"><span id="checkoutRoot"></span><small>Simulation</small></div>
      <div id="checkoutBody">
        <div id="checkoutBrowse">
          <label class="co-search"><svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg><input type="search" id="checkoutSearch" aria-controls="checkoutList" autocomplete="off" spellcheck="false"></label>
          <div id="checkoutList" role="group"></div>
          <div id="checkoutKept" role="group" aria-label="Kept files"></div>
          <div id="checkoutTools"></div>
          <div id="checkoutCode" tabindex="0" role="region"></div>
        </div>
        <div id="checkoutSummary" tabindex="-1" hidden></div>
        <div id="checkoutCompose">
          <input id="checkoutMessage" aria-label="Commit message" aria-describedby="checkoutStatus" placeholder="Commit message" autocomplete="off">
          <button id="checkoutReview"></button>
        </div>
        <div id="checkoutStatus" role="status"></div>
      </div>
    </div>`;
  const $ = selector => root.querySelector(selector);
  const grip = $('#checkoutGrip'), list = $('#checkoutList'), code = $('#checkoutCode');
  const search = $('#checkoutSearch'), tools = $('#checkoutTools'), kept = $('#checkoutKept');
  const browse = $('#checkoutBrowse'), summary = $('#checkoutSummary'), compose = $('#checkoutCompose');
  const message = $('#checkoutMessage'), review = $('#checkoutReview'), status = $('#checkoutStatus');
  const buttons = {files: document.getElementById('filesButton'), changes: document.getElementById('changesButton')};
  const workArea = root.parentElement;
  const desk = workArea.querySelector('#desk');
  const mobile = matchMedia('(max-width: 760px)');
  let space, state, view, online, drag, maxWidth;
  const currentFile = () => state.files.find(f => f.path === view.path);
  const isChanges = () => state.mode === 'changes';
  const positionKey = () => `${view.side || ''}:${view.path}`;
  const tab = () => $(`[data-inspect="${state.mode}"]`);
  const available = () => online && !(isChanges() && !space.project);
  const active = () => list.querySelector('[aria-current="true"]');
  const matches = (f, query) => f.path.toLowerCase().includes(query) || (!isChanges() && !f.binary && text(f).toLowerCase().includes(query));
  function remember() {
    if (root.hidden || browse.hidden) return;
    view.scroll = list.scrollTop;
    if (view.path) view.positions.set(positionKey(), [code.scrollTop, code.scrollLeft]);
  }
  function fit(width) {
    const area = workArea.clientWidth;
    const sheet = mobile.matches || area < 700;
    root.classList.toggle('co-overlay', sheet);
    grip.hidden = sheet;
    desk.inert = sheet && !root.hidden;
    if (root.hidden || sheet) return;
    maxWidth = Math.min(800, area - 320);
    const value = Math.round(Math.min(maxWidth, Math.max(340, width ?? view.width)));
    if (width !== undefined) view.width = value;
    root.style.setProperty('--co-width', `${value}px`);
    grip.setAttribute('aria-valuemin', 340);
    grip.setAttribute('aria-valuemax', maxWidth);
    grip.setAttribute('aria-valuenow', value);
    grip.setAttribute('aria-valuetext', `${value} pixels`);
  }
  new ResizeObserver(() => fit()).observe(workArea);
  mobile.addEventListener('change', () => fit());
  grip.onpointerdown = e => {
    if (e.button !== 0 || drag) return;
    grip.focus();
    drag = {id: e.pointerId, x: e.clientX, start: root.offsetWidth};
    grip.setPointerCapture(e.pointerId);
  };
  grip.onpointermove = e => {
    if (drag?.id === e.pointerId) fit(drag.start + drag.x - e.clientX);
  };
  grip.onlostpointercapture = () => { drag = null; };
  grip.ondblclick = () => fit(isChanges() ? 432 : 392);
  grip.onkeydown = e => {
    const width = root.offsetWidth;
    const next = {ArrowLeft: width + 24, ArrowRight: width - 24, Home: 340, End: maxWidth}[e.key];
    if (next === undefined) return;
    e.preventDefault();
    fit(next);
  };

  // Only fixture names, paths and counts enter markup. Search, drafts, labels
  // from the workspace and all source lines use values or text nodes.
  function tree(files, parent = '') {
    const children = new Map(), leaves = [];
    for (const f of files) {
      const rest = f.path.slice(parent.length);
      if (!rest.includes('/')) leaves.push(f);
      else {
        const name = rest.split('/')[0];
        if (!children.has(name)) children.set(name, []);
        children.get(name).push(f);
      }
    }
    let html = '';
    for (const [name, entries] of children) {
      const dir = parent + name;
      const open = view.query.trim() ? !view.folded.has(dir) : state.expanded.has(dir);
      html += `<button data-dir="${dir}" aria-expanded="${open}">${icon('arrow')}${icon('folder')}${name}<small>${entries.length}</small></button>`;
      if (open) html += `<div class="co-children" role="group" aria-label="${name}">${tree(entries, dir + '/')}</div>`;
    }
    for (const f of leaves) {
      const ext = f.path.split('.').at(-1);
      const changed = sides(f);
      const label = changed.includes('untracked') ? 'Untracked' : changed.map(side => groups[side]).join(' + ');
      html += `<button data-file="${f.path}" aria-current="${view.path === f.path}" title="${f.path}" aria-label="${f.path}${label ? ' · ' + label : ''}"><span class="co-ext">${ext}</span>${basename(f.path)}${changed.length ? `<small title="${label}">${changed.includes('untracked') ? 'U' : 'M'}</small>` : ''}</button>`;
    }
    return html;
  }
  function changeRows(files) {
    let html = '';
    for (const [side, label] of Object.entries(groups)) {
      const entries = files.filter(f => has(f, side));
      if (!entries.length && (view.query.trim() || side === 'untracked')) continue;
      html += `<div class="co-group">${label} · ${entries.length}${side === 'staged' && entries.length ? '<span>Select for review</span>' : ''}</div>`;
      for (const f of entries) {
        const staged = side === 'staged';
        const action = staged ? 'Unstage' : 'Stage';
        html += `<div class="co-change" data-side="${side}">
          ${staged ? `<input type="checkbox" data-select="${f.path}" aria-label="Include staged ${f.path}" ${state.selected.has(f.path) ? 'checked' : ''}>` : ''}
          <button data-change="${f.path}" aria-current="${view.path === f.path && view.side === side}" title="${label} · ${f.path}"><span>${f.path}</span>${totals(f, side)}</button>
          <button data-stage="${f.path}" aria-label="${action} ${f.path}">${action}</button>
        </div>`;
      }
    }
    return html;
  }
  function drawList() {
    const query = view.query.trim().toLowerCase();
    const files = state.files.filter(f => (!isChanges() || sides(f).length) && matches(f, query));
    list.innerHTML = files.length ? (isChanges() ? changeRows(files) : tree(files)) :
      `<div class="co-empty">${query ? 'No matches. <button data-clear-search>Clear search</button>' : isChanges() ? 'No changes in this sample.' : 'No files captured in this home folder.'}</div>`;
    list.scrollTop = view.scroll;
  }

  function drawCode(f) {
    const side = view.side;
    code.setAttribute('aria-label', `${side ? groups[side] + ' diff' : 'File preview'} · ${f.path}`);
    if (f.binary) {
      code.textContent = `PNG · Binary snapshot\n${side ? f.parts[0].before + ' → ' : ''}${f.parts[0].after ?? f.parts[0]}\nText preview unavailable.`;
      return;
    }
    const block = document.createElement('div');
    block.className = 'co-lines';
    let old = 0, next = 0;
    function rows(value, sign = ' ') {
      for (const source of lines(value)) {
        const row = document.createElement('div');
        row.className = sign === '+' ? 'co-add' : sign === '-' ? 'co-del' : '';
        const gutter = document.createElement('span');
        const left = sign === '+' ? '' : String(++old);
        const right = sign === '-' ? '' : String(++next);
        gutter.textContent = side ? `${left.padStart(2)} ${right.padStart(2)} ${sign}` : right.padStart(2);
        row.append(gutter, source);
        block.append(row);
      }
    }
    for (const part of f.parts) {
      if (typeof part === 'string') rows(part);
      else if (side === part.side) {
        rows(part.before, '-');
        rows(part.after, '+');
      } else rows(side === 'staged' ? part.before : part.after);
    }
    if (side) {
      const hunk = document.createElement('div');
      hunk.className = 'co-hunk';
      hunk.textContent = `@@ -${old ? 1 : 0},${old} +${next ? 1 : 0},${next} @@   ${side === 'staged' ? 'HEAD → Index' : side === 'untracked' ? 'New file' : 'Index → Worktree'}`;
      block.prepend(hunk);
    }
    code.replaceChildren(block);
    const [top, left] = view.positions.get(positionKey()) || [0, 0];
    code.scrollTop = top;
    code.scrollLeft = left;
  }
  function preview() {
    const f = currentFile();
    kept.hidden = isChanges() || !state.kept.size;
    if (!kept.hidden) kept.innerHTML = '<small>Kept</small>' + [...state.kept].map(path =>
      `<button data-kept="${path}" title="${path}" aria-current="${path === f.path}">${basename(path)}</button>`).join('');
    tools.hidden = code.hidden = !f;
    if (!f) return;
    let actions = '';
    if (isChanges()) actions = `<button data-reveal="files">Reveal in Files</button>`;
    else {
      if (sides(f).length) actions += '<button data-reveal="changes">Show changes</button>';
      const pinned = state.kept.has(f.path);
      actions += `<button id="checkoutKeep" aria-pressed="${pinned}">${pinned ? 'Unkeep' : 'Keep'}</button>`;
    }
    tools.innerHTML = `<span title="${f.path}">${view.side ? groups[view.side] + ' · ' : ''}${f.path}</span>${actions}`;
    drawCode(f);
  }
  function updateReview() {
    review.textContent = state.review ? 'Simulate commit' : `Review · ${state.selected.size}`;
    review.disabled = !state.selected.size || (state.review && !state.draft.trim());
    message.setAttribute('aria-required', !!state.review);
    if (state.review) status.textContent = state.draft.trim() ? 'Simulation only. No Git command or push.' : 'Enter a commit message to continue.';
  }
  function scope() {
    const included = [], untouched = [];
    for (const f of state.files) for (const side of sides(f)) {
      const row = `<div>${f.path} <small>${groups[side]}</small>${totals(f, side)}</div>`;
      if (side === 'staged' && state.selected.has(f.path)) included.push(row);
      else untouched.push(row);
    }
    return `<div class="co-group">Selected · ${included.length}</div>${included.join('')}
      <div class="co-group">Not included · ${untouched.length}</div>${untouched.join('') || '<small>No other changes</small>'}`;
  }
  function drawBody() {
    const canBrowse = available();
    const inspecting = isChanges() && (state.review || state.receipt);
    browse.hidden = !canBrowse || !!inspecting;
    summary.hidden = !browse.hidden;
    compose.hidden = !canBrowse || !isChanges() || !!state.receipt;
    status.textContent = '';
    if (!canBrowse) {
      summary.innerHTML = !online ? '<strong>Machine offline</strong><p>Reconnect in Machines to resume this sample. Your selections and draft stay here.</p>' :
        '<strong>Not a Git repository</strong><p>This folder has no index or branch to review.</p><button data-inspect="files">Browse files</button>';
      return;
    }
    if (!compose.hidden) {
      message.value = state.draft;
      updateReview();
    }
    if (inspecting) {
      summary.innerHTML = state.receipt ? `<strong>Simulated commit · ${state.receipt.count} selected</strong><p></p>${state.receipt.scope}<button data-back-changes>Back to changes</button>` :
        `<strong>Review selected changes</strong><p>Only checked index entries are included, even when filtered. Other staged and unstaged edits stay as they are.</p>${scope()}<button data-back-changes>Cancel review</button>`;
      if (state.receipt) {
        summary.querySelector('p').textContent = state.receipt.message;
        status.textContent = 'Sample updated only. Nothing committed or pushed to a repository.';
      }
      summary.scrollTop = 0;
      return;
    }
    list.setAttribute('aria-label', isChanges() ? 'Changed paths' : 'Files');
    search.placeholder = isChanges() ? 'Filter changed paths' : 'Search files or source text';
    search.setAttribute('aria-label', search.placeholder);
    search.value = view.query;
    drawList();
    preview();
  }
  function paint() {
    root.hidden = !state?.open;
    for (const [mode, button] of Object.entries(buttons)) {
      button.disabled = !space;
      button.setAttribute('aria-pressed', !root.hidden && state.mode === mode);
      $(`[data-inspect="${mode}"]`).setAttribute('aria-pressed', !root.hidden && state.mode === mode);
    }
    if (root.hidden) {
      desk.inert = false;
      return;
    }
    view = state.views[state.mode];
    fit();
    const context = $('#checkoutRoot');
    context.title = context.textContent = `${space.host.name} / ${space.project ? `${space.name} · ${space.branch}` : space.folder || space.branch}${space.draftBay ? ' · Draft · ' + space.draftBay.name : ''}`;
    const count = state.files.filter(f => sides(f).length).length;
    $('#checkoutCount').textContent = count && online ? count : '';
    drawBody();
  }
  function render(next) {
    if (space === next && online === next?.host.online) return;
    remember();
    space = next;
    online = space?.host.online;
    state = space && forSpace(space);
    if (state && !online) state.review = false;
    paint();
  }
  function show(mode) {
    if (!state) return;
    remember();
    state.open = true;
    state.mode = mode;
    paint();
    tab().focus({preventScroll: true});
  }
  function close() {
    remember();
    state.open = false;
    paint();
    buttons[state.mode].focus({preventScroll: true});
  }
  function toggle(mode) {
    if (state?.open && state.mode === mode) close();
    else show(mode);
  }
  function select(path, side) {
    remember();
    view.path = path;
    view.side = side;
    for (const row of list.querySelectorAll('[aria-current]')) {
      row.setAttribute('aria-current', (row.dataset.file || row.dataset.change) === path && row.parentElement.dataset.side === side);
    }
    preview();
  }
  function reveal(mode, path) {
    remember();
    const target = state.views[mode];
    target.query = '';
    target.path = path;
    if (mode === 'files') {
      for (let dir = folder(path); dir; dir = folder(dir)) state.expanded.add(dir);
    } else {
      const f = state.files.find(f => f.path === path);
      if (!has(f, target.side)) target.side = sides(f)[0];
      state.review = false;
      state.receipt = null;
    }
    state.mode = mode;
    paint();
    active().focus();
  }
  function move(path, side) {
    remember();
    const f = state.files.find(f => f.path === path);
    const staged = side === 'staged';
    const next = staged ? (f.parts.some(part => part.before === null) ? 'untracked' : 'unstaged') : 'staged';
    for (const part of f.parts) if (part.side === side) part.side = next;
    // Reviewing a path must never silently include a newly staged block.
    const wasSelected = state.selected.delete(path);
    view.path = path;
    view.side = next;
    drawBody();
    active().focus();
    status.textContent = wasSelected && !staged
      ? `Staged more edits to ${path}. Select it again to review the combined change.`
      : `${groups[next]} · ${path}.`;
  }
  function commitSample() {
    state.receipt = {scope: scope(), message: state.draft, count: state.selected.size};
    for (const f of state.files) if (state.selected.has(f.path)) {
      f.parts = f.parts.map(part => part.side === 'staged' ? part.after : part);
    }
    state.review = false;
    state.selected.clear();
    state.draft = '';
    const f = sides(currentFile()).length ? currentFile() : state.files.find(f => sides(f).length);
    view.path = f?.path;
    view.side = f && sides(f)[0];
    paint();
    summary.focus({preventScroll: true});
  }
  function cancelReview() {
    state.review = false;
    state.receipt = null;
    drawBody();
    (review.disabled ? message : review).focus();
  }
  function filter() {
    view.query = search.value;
    view.folded = new Set();
    view.scroll = 0;
    drawList();
    status.textContent = view.query.trim() && isChanges() ? 'Filtering does not change your review selection.' : '';
  }
  search.oninput = filter;
  message.oninput = () => { state.draft = message.value; updateReview(); };
  review.onclick = () => {
    if (state.review) return commitSample();
    remember();
    state.review = true;
    drawBody();
    message.focus();
  };
  list.onchange = e => {
    const path = e.target.dataset.select;
    if (e.target.checked) state.selected.add(path);
    else state.selected.delete(path);
    updateReview();
  };
  list.ondblclick = e => {
    const row = e.target.closest('[data-file]');
    if (!row) return;
    state.kept.add(row.dataset.file);
    preview();
  };
  root.addEventListener('click', e => {
    const button = e.target.closest('button');
    if (!button) return;
    const data = button.dataset;
    if (button.id === 'checkoutClose') close();
    else if (data.inspect) show(data.inspect);
    else if (data.dir) {
      const expanded = button.getAttribute('aria-expanded') === 'true';
      if (view.query.trim()) {
        if (expanded) view.folded.add(data.dir);
        else view.folded.delete(data.dir);
      } else if (expanded) state.expanded.delete(data.dir);
      else state.expanded.add(data.dir);
      view.scroll = list.scrollTop;
      drawList();
      $(`[data-dir="${data.dir}"]`).focus();
    } else if (data.file || data.change) select(data.file || data.change, button.parentElement.dataset.side);
    else if (data.kept) reveal('files', data.kept);
    else if (button.id === 'checkoutKeep') {
      remember();
      if (!state.kept.delete(view.path)) state.kept.add(view.path);
      preview();
      $('#checkoutKeep').focus();
    } else if (data.reveal) reveal(data.reveal, view.path);
    else if (data.stage) move(data.stage, button.parentElement.dataset.side);
    else if ('backChanges' in data) cancelReview();
    else if ('clearSearch' in data) { search.value = ''; filter(); search.focus(); }
  });
  root.addEventListener('keydown', e => {
    if (e.isComposing) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      if (drag) { fit(drag.start); grip.releasePointerCapture(drag.id); }
      else if (!summary.hidden && available()) cancelReview();
      else if (e.target === message) tab().focus();
      else if (!browse.hidden && view.query) { search.value = ''; filter(); tab().focus(); }
      else if (e.target === search) tab().focus();
      else close();
      return;
    }
    if (e.target === search && ['Enter', 'ArrowDown'].includes(e.key)) {
      e.preventDefault();
      const first = list.querySelector('[data-file], [data-change]');
      first?.focus();
      if (e.key === 'Enter') first?.click();
      return;
    }
    if (!e.target.matches('[data-dir], [data-file], [data-change]')) return;
    const rows = [...list.querySelectorAll('[data-dir], [data-file], [data-change]')];
    const index = rows.indexOf(e.target);
    const target = {ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: rows.length - 1}[e.key];
    if (target !== undefined) { e.preventDefault(); rows[target]?.focus(); }
    else if (!isChanges() && ['ArrowRight', 'ArrowLeft'].includes(e.key)) {
      e.preventDefault();
      const right = e.key === 'ArrowRight';
      if (e.target.dataset.dir && e.target.getAttribute('aria-expanded') !== String(right)) e.target.click();
      else if (right && e.target.dataset.dir) rows[index + 1]?.focus();
      else if (!right && e.target.parentElement !== list) e.target.parentElement.previousElementSibling.focus();
    }
  });
  function forSpace(s) {
    if (!states.has(s)) states.set(s, initial(s));
    return states.get(s);
  }
  function inspect(s) {
    const {files, draft} = forSpace(s);
    const dirty = files.filter(f => sides(f).length).length;
    return [dirty && `${dirty} uncommitted file${dirty === 1 ? '' : 's'}`, draft && 'Unsent commit message'].filter(Boolean).join(' · ');
  }
  function project(binding,root) {
    if (binding.branch !== '~') return binding;
    const folders = binding.host.folders ??= new Map();
    if (!folders.has(root)) folders.set(root,{name:root,host:binding.host,branch:'~',folder:root});
    return folders.get(root);
  }
  function copy(original,bay) {
    const draft = {name:original.name,host:original.host,project:original.project,branch:original.branch,folder:original.folder,draftBay:bay};
    const snapshot = forSpace(draft);
    snapshot.files = structuredClone(forSpace(original).files);
    return draft;
  }
  // The console rehearses exchange on one text file. Keep its Git index independent of file transfers.
  function note(target) {
    const row = forSpace(target).files.find(f=>f.path === 'review.txt');
    return row ? row.parts.at(-1).after ?? row.parts.at(-1) : null;
  }
  function writeNote(target,value) {
    const data = forSpace(target);
    let row = data.files.find(f=>f.path === 'review.txt');
    if (!row) {
      row = file('review.txt');
      data.files.push(row);
    }
    const staged = row.parts.find(part=>part.side === 'staged');
    const before = staged?.after ?? row.parts[0]?.before ?? (typeof row.parts[0] === 'string' ? row.parts[0] : null);
    row.parts = staged ? [staged] : [];
    if (value !== before) row.parts.push(change(before === null ? 'untracked' : 'unstaged',before,value));
    else if (!staged) row.parts.push(value);
    data.review = false;
    if (space === target) paint();
  }
  function sameFiles(a,b) {
    const left = forSpace(a), right = forSpace(b);
    return !left.draft && !right.draft && JSON.stringify(left.files) === JSON.stringify(right.files);
  }
  const paths = binding => forSpace(binding).files.map(f => f.path);
  return {render, toggle, show, reveal, inspect, paths, project, copy, note, writeNote, sameFiles, hasDraft: () => [...states.values()].some(s => s.draft)};
}
