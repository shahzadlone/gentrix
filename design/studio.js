'use strict';
const $ = (id) => document.getElementById(id);
const esc = (value) =>
  String(value).replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const paths = {
  panel: 'M3 5a1 1 0 0 1 1-1h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1zM9 4v16',
  inspect: 'M3 5a1 1 0 0 1 1-1h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1zM15 4v16',
  Studio: 'M3 4h18v16H3zM12 4v16m0-8h9',
  Pair: 'M3 4h18v16H3zM12 4v16',
  Stack: 'M3 4h18v16H3zM3 12h18',
  Focus: 'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5',
  expand: 'M3 9V3h6m6 0h6v6m0 6v6h-6M9 21H3v-6',
  shrink: 'M9 3v6H3m18 0h-6V3m0 18v-6h6M3 15h6v6',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0zm-2 5 6 6',
  plus: 'M12 4v16M4 12h16',
  edit: 'M4 15 16 3l5 5L9 20l-6 1zm9-9 5 5',
  close: 'm5 5 14 14M5 19 19 5',
  inbox: 'M3 14 6 4h12l3 10v6H3zM3 14h5l2 3h4l2-3h5',
  map: 'm2 5 7-2 6 3 7-2v15l-7 2-6-3-7 2zM9 3v15m6-12v15',
  server: 'M3 3h18v7H3zM3 14h18v7H3zM7 6.5h.1M7 17.5h.1',
  gear: 'm10 2-.8 2.6-2 .9-2.6-.7-2 3.5 1.9 2v3.1l-1.9 2.3 2 3.5 2.6-.7 2 .9L10 22h4l.8-2.6 2-.9 2.6.7 2-3.5-1.9-2.3v-3.1l1.9-2-2-3.5-2.6.7-2-.9L14 2zM15.5 12a3.5 3.5 0 1 0-7 0 3.5 3.5 0 1 0 7 0',
  tune: 'M3 7h5m4 0h9M3 17h10m4 0h4M8 5h4v4H8zm5 10h4v4h-4z',
  left: 'm15 5-7 7 7 7',
  right: 'm9 5 7 7-7 7',
  down: 'm5 9 7 7 7-7',
  arrow: 'M5 19 19 5M5 5h14v14',
  up: 'M12 20V4m-7 7 7-7 7 7',
  more: 'M4 12h.4m7.4 0h.4m7.4 0h.4',
  undo: 'M3 4v6h6M3 10a9 9 0 1 1 2 8',
  mountain: 'm2 19 8-15 5 9 3-5 5 11H2zm5-9 3 3 2-4',
  layers: 'm2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  cube: 'm3 7 9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10',
  check: 'M4 12l5 5L20 6',
  Waiting: 'M21 12a9 9 0 1 0-18 0 9 9 0 1 0 18 0m-9-5v6m0 3h.1',
  Running: 'M20 12a8 8 0 1 1-8-8m5 1 1 1m2 2 .2.5',
  Review: 'm12 3 9 9-9 9-9-9zM8 12l3 3 5-6',
  Offline: 'M4 4l16 16M8 8a6 6 0 0 0-2 4 4 4 0 0 0 0 8h10M12 6a6 6 0 0 1 6 6 4 4 0 0 1 3 5',
  Recorded: 'M21 12a9 9 0 1 0-18 0 9 9 0 1 0 18 0m-13 0 3 3 5-6',
  Preview: 'M21 12a9 9 0 1 0-18 0 9 9 0 1 0 18 0M3 12h18M12 3c-5 4-5 14 0 18 5-4 5-14 0-18',
  Changes: 'M5 2h10l4 4v16H5zM8 10h8m-4-4v8m-4 4h8',
  agent: 'm12 2 2.3 7.7L22 12l-7.7 2.3L12 22l-2.3-7.7L2 12l7.7-2.3zM18 2v5m-2.5-2.5h5',
  file: 'M5 2h9l5 5v15H5zM14 2v6h5',
  branch: 'M6 3v12m3 3a3 3 0 1 1-6 0 3 3 0 0 1 6 0zm12-12a3 3 0 1 1-6 0 3 3 0 0 1 6 0zm-3 3c0 7-9 3-9 9',
  phone: 'M6 2h12v20H6zm5 17h2',
  screen: 'M2 4h20v13H2zm10 13v4m-5 0h10',
  link: 'M9 15l6-6m-7 2-3 3a4 4 0 0 0 5 6l4-4m2-3 3-3a4 4 0 0 0-5-6l-4 4',
  shield: 'M12 2 4 5v6q0 7 8 11 8-4 8-11V5zM9 12l2 2 5-5',
  pin: 'M19 10c0 5-7 12-7 12S5 15 5 10a7 7 0 1 1 14 0m-5 0a2 2 0 1 1-4 0 2 2 0 0 1 4 0',
};
function icon(name) {
  if (name === 'Terminal') return '<img class="glyph identity trace" src="trace.svg" alt="">';
  if (name === 'Work') name = 'harness:Gents';
  if (name.startsWith('harness:')) {
    const agent = name.slice(8);
    const file = harnessMarks.get(agent);
    if (file) return `<img class="glyph identity harness" src="harnesses/${file}" alt="">`;
    const initial = String.fromCodePoint(agent.codePointAt(0)).toUpperCase();
    return `<span class="glyph identity monogram" aria-hidden="true">${esc(initial)}</span>`;
  }
  return `<svg aria-hidden="true" class="glyph" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${name === 'more' ? 3.5 : 1.7}" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
}
const promptSign = `<span class="prompt">${icon('Terminal')}</span>`;
for (const el of document.querySelectorAll('[data-icon]')) {
  el.innerHTML = icon(el.dataset.icon);
  if (el.ariaLabel) el.title = el.ariaLabel;
}
const button = (action, label, cls = 'btn') =>
  `<button class="${cls}" data-act="${action}">${label}</button>`;
const tool = (action, glyph, label) =>
  `<button class="icon" data-act="${action}" title="${label}" aria-label="${label}">${icon(glyph)}</button>`;
const option = (action, glyph, label, desc = '', selected = false) =>
  button(
    action,
    `${icon(glyph)}<span>${esc(label)}<small>${esc(desc)}</small></span><span class="end">${icon(selected ? 'check' : 'right')}</span>`,
    `choice${selected ? ' current' : ''}`,
  );
const fixtures = [
  {
    name: 'Trail page redesign',
    project: 'Ridgeline',
    host: 'studio',
    branch: 'feat/trail-hero',
    mode: 'Git worktree',
    state: 'Waiting',
    age: '2m',
    agent: 'Gents',
    intent:
      'Give the trail page a full-bleed hero. Keep the peaks visible and make the title easy to read on mobile.',
    answer:
      'I moved the title into the lower third and added a soft gradient behind it. The landscape now fills the viewport without cropping the trail name.',
    steps: ['Read  TrailHero.tsx', 'Edit  hero.css', 'Run   pnpm typecheck'],
    request: 'Run visual regression tests?',
    command: 'pnpm test:visual --project=mobile',
    scope: 'One run on studio in the Ridgeline worktree.',
    path: 'src/hero.css',
    before: '  height: 420px;',
    after: '  min-height: 100svh;\n  align-items: end;',
    context: '.trail-hero {',
    port: 5173,
  },
  {
    name: 'Route filters',
    project: 'Ridgeline',
    host: 'studio',
    branch: 'fix/filter-state',
    mode: 'Git worktree',
    state: 'Running',
    age: '8m',
    agent: 'OMP',
    intent: 'Keep difficulty filters when switching trails.',
    answer:
      'The router was replacing the entire query. I am checking the new URL against the saved filter set.',
    steps: ['Read  src/routes.ts', 'Edit  src/routes.ts'],
    path: 'src/routes.ts',
    before: 'open(trail.id)',
    after: 'open(trail.id, filters)',
    log: '$ pnpm test filters\n PASS  keep elevation range\n PASS  keep difficulty\n RUN   browser back and forward',
  },
  {
    name: 'Map tiles',
    project: 'Ridgeline',
    host: 'local',
    branch: 'main',
    mode: 'Host shell',
    state: 'Review',
    age: '19m',
    agent: 'Shell',
    intent: 'Check the tile generation result.',
    answer: 'The process exited with status 0. Inspect the output before publishing any assets.',
    steps: ['Generate  128 tiles', 'Verify    manifest'],
    log: '$ tiles build\n  Source   ridgeline\n  Written  128 tiles\n  Missing  0\n  Exit     0',
  },
  {
    name: 'Export retention',
    project: 'Beacon',
    host: 'lab',
    branch: 'feat/retention',
    mode: 'Bay · Process Draft',
    state: 'Waiting',
    age: '12m',
    agent: 'Gents',
    intent: 'Prepare the retention patch in a private copy.',
    answer:
      'The new default is in the Draft. The original is unchanged. Review the outgoing selection before transferring it.',
    steps: ['Read  policy.toml', 'Edit  policy.toml', 'Compare Draft → original'],
    request: 'Review the Apply plan?',
    command: 'policy.toml · Draft → original',
    scope: 'Review only. This does not change the original.',
    path: 'policy.toml',
    before: 'keep = 7',
    after: 'keep = 14',
    log: '$ git diff --stat\n policy.toml | 2 +-\n 1 file changed, 1 insertion(+), 1 deletion(-)',
  },
  {
    name: 'Nightly export',
    project: 'Beacon',
    host: 'lab-2',
    branch: 'main',
    mode: 'Host shell',
    state: 'Offline',
    age: '47m',
    agent: 'Shell',
    intent: 'Check the overnight export.',
    answer:
      'Last observation 47 minutes ago. No current process or exit evidence. Do not launch a second export.',
    steps: [],
    log: '$ beacon export\n  03:14  processing batch 14\n  03:15  processing batch 15\n\n[Connection lost · cached view only]',
  },
  {
    name: 'Index rebuild',
    project: 'DefraDB',
    host: 'local',
    branch: 'perf/index',
    mode: 'Host shell',
    state: 'Running',
    age: '24m',
    agent: 'Shell',
    intent: 'Rebuild the local index.',
    answer: 'The shell is the source of truth. This process has no linked agent conversation.',
    steps: [],
    log: '$ index rebuild\n  Scanned 4,287 / 7,630\n  Skipped 0\n  Errors  0',
  },
];
const trails = [
  [
    'Skyline Trail',
    'Mount Rainier',
    '5.5 mi',
    '1,700 ft',
    'A loop from Paradise through alpine meadows, with a view of the Nisqually Glacier.',
  ],
  [
    'Mist Trail',
    'Yosemite',
    '5.4 mi',
    '2,000 ft',
    'Follow the Merced River past Vernal Fall to the top of Nevada Fall.',
  ],
  [
    'Hidden Lake',
    'Glacier',
    '2.7 mi',
    '540 ft',
    'Walk the boardwalk from Logan Pass across open meadows to the overlook.',
  ],
];
const compact = matchMedia('(max-width:740px)'),
  drawer = matchMedia('(max-width:900px)');
let tasks,
  current,
  layout,
  grouping,
  historyStack,
  folded,
  inspector,
  rootLayout,
  commands;
const currentTask = () => tasks[current];
const status = (t) => (t.decision ? 'Recorded' : t.state);
const inbox = () =>
  tasks.filter((t) => status(t) === 'Waiting').sort((a, b) => parseInt(b.age) - parseInt(a.age));
const paneFor = (v) => ({ Terminal: 'term', Preview: 'preview' })[v] || 'work';
function reset() {
  tasks = fixtures.map((t) => ({ ...t, notes: [], draft: '' }));
  current = 0;
  layout = rootLayout = workspaceSettings.layout();
  grouping = 'Project';
  folded = new Set();
  historyStack = [];
  inspector = '';
  $('app').className = '';
  taskTabs.prepare(currentTask());
  appearance.reset();
  workspaceSettings.reset();
  render();
}
function renderTree() {
  $('total').textContent = inbox().length || '';
  const machines = new Map(tasks.map((t) => [t.host, t.state !== 'Offline']));
  $('hosts').innerHTML = [...machines]
    .map(
      ([name, online]) =>
        `<i class="dot ${online ? 'green' : 'sub'}" title="${name} · ${online ? 'connected' : 'offline'}"></i>`,
    )
    .join('');
  $('groupLabel').textContent = grouping === 'Status' ? 'By status' : grouping + 's';
  const key = (t) => (grouping === 'Status' ? status(t) : t[grouping.toLowerCase()]);
  const groups = [...new Set(tasks.map(key))];
  $('tree').innerHTML = groups
    .map((g, i) => {
      const closed = folded.has(g),
        glyph = grouping === 'Host' ? 'server' : ['mountain', 'layers', 'cube'][i % 3];
      const heading = `<span class="project-icon ${['accent', 'blue', 'green'][i % 3]}">${icon(glyph)}</span><span class="clip">${esc(g)}</span><span class="end">${icon(closed ? 'right' : 'down')}</span>`;
      const rows = tasks
        .map((t, j) =>
          key(t) !== g
            ? ''
            : `<button data-act="task:${j}" class="task" aria-current="${current === j}" title="${esc(t.name)} · ${status(t)}"><span class="${status(t)}">${icon(status(t))}</span><span class="clip">${esc(t.name)}</span><time>${t.age}</time><small class="clip">${t.agent} · ${status(t) === 'Waiting' ? 'Needs you' : status(t)}${grouping === 'Host' ? '' : ' · ' + t.host}</small></button>`,
        )
        .join('');
      return `<div class="group"><button class="row group-title" data-act="fold:${i}" aria-expanded="${!closed}">${heading}</button>${closed ? '' : rows}</div>`;
    })
    .join('');
  $('tree').groups = groups;
}
function renderBar() {
  const t = currentTask();
  $('back').disabled = historyStack.length === 0;
  $('crumb').innerHTML =
    `<span class="via sub">${esc(t.project)}</span>${icon('right')}<strong class="clip">${esc(t.name)}</strong>`;
  $('machine').innerHTML =
    `<span class="dot ${t.state === 'Offline' ? 'sub' : 'green'}"></span><span class="via">${t.host}</span>${icon(t.host === 'local' ? 'screen' : 'server')}`;
  $('machine').title = t.host + ' · ' + t.mode;
  $('branch').innerHTML =
    icon('branch') +
    `<span class="clip">${t.branch}</span>` +
    (t.path ? `<span class="green">+${t.after.split('\n').length}</span><span class="red">−1</span>` : '');
  $('boundary').textContent = t.mode + ' · ' + t.host;
  taskTabs.strip(t);
}
function zoom() {
  if (layout === 'Focus' || compact.matches) return '<span class="pane-zoom" hidden></span>';
  const expanded = currentTask().zoomed;
  return tool(
    'zoom',
    expanded ? 'shrink' : 'expand',
    expanded ? 'Restore layout' : 'Expand pane',
  ).replace('class="icon"', 'class="icon pane-zoom"');
}
function patch(t) {
  if (!t.path) return '<p>No patch was captured. That does not establish a clean checkout.</p>';
  const lines = t.after.split('\n');
  const line = (n, kind, content) =>
    `<span class="${kind}"><i>${n}</i>${kind === 'plus' ? '+' : kind === 'minus' ? '−' : ' '} ${esc(content)}</span>`;
  return `<div class="patch">${button('file', `<span class="blue">${icon('file')}</span><span class="clip">${t.path}</span><span class="end green">+${lines.length}</span><span class="red">−1</span>${icon('right')}`, 'row patch-title')}<pre>${t.context ? line(11, '', t.context) : ''}${line(12, 'minus', t.before)}${lines.map((s, i) => line(12 + i, 'plus', s)).join('')}${t.context ? line(12 + lines.length, '', '}') : ''}</pre></div>`;
}
function request(t) {
  if (t.decision)
    return `<div class="receipt"><strong>${t.decision}</strong><br><small>Study decision only. Nothing ran or changed on ${t.host}.</small><br>${button('undo', 'Undo choice')}</div>`;
  if (!t.request) return '';
  return `<div class="request"><h3 class="row"><span class="amber">${icon('shield')}</span>${t.request}</h3><code>${esc(t.command)}</code><small>${t.scope}</small><div class="row actions">${button('allow', t.project === 'Beacon' ? 'Review plan' : 'Allow once', 'btn primary')}${button('deny', 'Decline')}${button('changes', 'See diff', 'btn ghost')}</div></div>`;
}
function workHelp(t, tab) {
  if (tab.reviewMode || tab.assignment || tab.reviews) return helpButton('C14', ['C10','C09']);
  if (tab.kind === 'Agent') return helpButton('C04', ['C06','C14']);
  const related = ['C06'];
  if (t.request) related.push(t.project === 'Beacon' ? 'K06' : 'C09');
  return helpButton(tab.kind === 'Changes' ? 'D08' : 'C08', related);
}
function renderWork(tab) {
  if (tab.atShell) return;
  if (tab.kind === 'Board') return workTargets.board(tab);
  const t = currentTask(), pane = tab.panel;
  const diff = tab.kind === 'Changes', notebook = tab.kind === 'Agent';
  const infoId = { Activity: 'C01', Files: 'D04', Services: 'E08', Recovery: 'K02' }[tab.kind];
  if (infoId) {
    pane.innerHTML = `<header class="pane-title row">${icon(taskTabs.symbol(tab))}${esc(tab.kind)}<div class="end row">${helpButton(infoId)}${zoom()}</div></header><div class="thread flow">${infoBody(tab.kind, taskInfo(t))}</div>`;
    return;
  }
  const session = tab.kind === 'Work' ? t : tab;
  const heading = notebook ? tab.agent : diff ? 'Review changes' : t.agent + ' · Work';
  const toggle = diff && t.path ? button('diffMode', tab.split ? 'Unified' : 'Side by side', 'btn ghost') : '';
  const user = `<div class="who row"><span class="avatar center">JD</span>You <small>${t.age} ago</small></div>`;
  const agent = `<div class="who row"><span class="avatar agent center">${icon(t.agent === 'Shell' ? 'Terminal' : 'harness:' + t.agent)}</span>${t.agent}<small>${t.host}</small></div>`;
  const steps = t.steps.length
    ? `<details class="tool-log"><summary class="row"><span class="green">${icon('check')}</span>${t.steps.length} steps · ${t.path ? '1 file changed' : 'output captured'}${icon('right')}</summary><pre>${t.steps.map(esc).join('\n')}</pre></details>`
    : '';
  const inline = t.path
    ? `<div class="inline-change">${patch(t)}</div>
    <div class="patch compact-change">${button('changes', `${icon('file')}<span class="clip">${t.path}</span><span class="end green">+${t.after.split('\n').length}</span><span class="red">−1</span>${icon('right')}`, 'row patch-title')}</div>`
    : '';
  const harness = (notebook || tab.agent && tab.agent !== 'Shell') && t.state !== 'Offline';
  const summary = notebook
    ? `<div class="notebook"><span class="eyebrow">${esc(t.project)} · ${esc(t.host)}</span><h2 class="display-title">${esc(tab.agent)}<br><span>Prompt notebook</span></h2><p>Draft instructions for <strong>${esc(t.name)}</strong> on <code>${esc(t.branch)}</code>. Use + to attach context. Notes stay in this tab; no harness is connected.</p>
        <a class="shell-steps row" href="handbook.html#agents" target="_blank" rel="noopener">${icon(taskTabs.symbol(tab))} ${esc(tab.agent)} <kbd>Ctrl C</kbd> ${icon('right')} ${icon('Terminal')} Shell</a></div>`
    : diff
      ? `<h2>${t.project === 'Beacon' && t.path ? 'Apply preview' : 'Working changes'}</h2><small>${t.host} · ${t.branch} · ${t.mode}</small>${tab.split && t.path ? `<div class="split-diff"><div><strong>Before</strong><pre class="minus">${esc(t.before)}</pre></div><div><strong>After</strong><pre class="plus">${esc(t.after)}</pre></div></div>` : patch(t)}<p class="small">${t.project === 'Beacon' ? 'Draft → original. Recheck both copies before applying.' : 'Study hunk only. Open the file for scope and location.'}</p>`
      : `${user}<p>${esc(t.intent)}</p>${agent}<p>${esc(t.answer)}</p>${steps}${inline}`;
  const notes = session.notes.map(noteMarkup).join('');
  const returning = tab.assignment && !tab.assignment.report;
  const action = returning ? 'Return report' : tab.reviewMode ? 'Open delegate tabs' : 'Save note';
  const intro = delegation.introduction(tab);
  pane.innerHTML =
    `<header class="pane-title row">${icon(taskTabs.symbol(tab))}<span class="clip">${esc(heading)}</span><div class="end row">${toggle}${button('present', 'Present', 'accent')}${workHelp(t, tab)}${tool('activity', 'layers', 'Activity')}${zoom()}</div></header>
     <div class="flow thread">${harness ? workTargets.links(tab) : ''}${intro || (notebook && tab.reviews ? '' : summary)}${notebook ? '' : request(t)}${t.state === 'Offline' ? button('recovery', 'What survived?') : ''}${notes}</div>
     <form class="compose${tab.reviewMode ? ' review-compose' : ''}"><textarea class="draft-input" aria-label="Task note" placeholder="${returning ? 'Report a finding to the parent…' : notebook ? 'Draft a prompt…' : diff ? 'Add a review note…' : 'Add a note to this task…'}">${esc(session.draft)}</textarea><div class="row">${tool('context', 'plus', 'Insert context').replace('<button', '<button type="button"')}<span class="clip">${returning || tab.reviewMode ? action : esc(heading) + ' · local notes'}</span>${harness ? '<button class="row agent-stop" type="button" data-act="interrupt" title="Return to shell · Ctrl C">Shell <kbd>Ctrl C</kbd></button>' : ''}<button type="submit" class="btn primary end" aria-label="${action}">${icon('up')}</button></div></form>`;
  const draft = pane.querySelector('.draft-input');
  draft.oninput = () => {
    draft.setCustomValidity('');
    session.draft = draft.value;
  };
  draft.onkeydown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      draft.form.requestSubmit();
    }
  };
  draft.form.onsubmit = (e) => {
    e.preventDefault();
    if (!session.draft.trim()) return;
    if (harness && !inPresentation && delegation.send(tab, session)) return;
    session.notes.push(session.draft.trim());
    session.draft = '';
    renderWork(tab);
    const thread = pane.querySelector('.thread');
    thread.scrollTop = thread.scrollHeight;
    pane.querySelector('.draft-input').focus();
  };
}
function noteMarkup(text) {
  return `<div class="who row"><span class="avatar center">JD</span>Local note</div><p class="draft">${esc(text)}</p>`;
}
function switchHarness(atShell) {
  const tab = currentTask().active;
  tab.atShell = atShell;
  if (atShell) tab.lines.push([tab.agent, '^C · Returned to the study shell. Prompt draft retained.']);
  tab.panel.classList.toggle('work-pane', !atShell);
  tab.panel.classList.toggle('term-pane', atShell);
  if (atShell) renderTerm(tab);
  else renderWork(tab);
  workTargets.refreshFamily(currentTask(), tab);
  renderBar();
  renderPanes();
  paneWorkspace.focus(tab);
}
function interruptHarness(event) {
  if (event.key !== 'c' || !event.ctrlKey || event.metaKey || event.altKey || event.shiftKey ||
      event.repeat || event.isComposing || !event.target.closest('.work-pane') ||
      !currentTask().active.panel.querySelector('[data-act=interrupt]')) return false;
  const target = event.target;
  if (target.selectionStart !== target.selectionEnd || !window.getSelection().isCollapsed) return false;
  switchHarness(true);
  return true;
}
const terminalCommands = ['help', 'pwd', 'whoami', 'ls', 'git status', 'git diff', 'clear'];
function runLine(command, t) {
  switch (command) {
    case 'help':
      return 'Study commands: ' + terminalCommands.join(' · ');
    case 'pwd':
      return '/work/' + t.project.toLowerCase();
    case 'whoami':
      return 'demo';
    case 'ls':
      return t.path ? t.path.split('/')[0] : 'No directory listing captured.';
    case 'git status':
      return (
        `On branch ${t.branch}\n` + (t.path ? 'modified: ' + t.path : 'No captured working tree status.')
      );
    case 'git diff':
      return t.path
        ? `--- ${t.path}\n- ${t.before}\n+ ${t.after.replaceAll('\n', '\n+ ')}`
        : 'No patch captured.';
    default:
      return 'Not executed. Type help for the local study commands.';
  }
}
function renderTerm(shell) {
  const t = currentTask(),
    offline = t.state === 'Offline';
  const initial = (shell.atShell || !shell.primary) && !offline ? `<span class="sub">Study shell · ${esc(t.project)} · ${esc(t.host)}</span>` : t.port
    ? `${promptSign} <span class="cmd">pnpm dev</span> <span class="sub"> · server log</span><div class="gap"></div><span class="green">  VITE v7.2.4</span>  <span class="sub">ready in</span> <strong>214 ms</strong>\n  <span class="green">➜</span>  Local:   ${button('service', 'http://localhost:5173/', '')}\n  <span class="green">➜</span>  Remote:  <span class="dir">studio</span> <span class="sub">· forwarded</span>\n<span class="sub">12:42:07</span> <span class="accent">[vite]</span> hmr update /src/hero.css<div class="gap"></div>${promptSign} <span class="cmd">pnpm typecheck</span>\n<span class="green">✓</span> No errors <span class="sub">· 38 files in 1.2s</span>`
    : esc(t.log).replace(/^\$ /, promptSign + ' ');
  const buffer = shell.lines
    .map(([input, output]) => `${promptSign} ${esc(input)}\n${esc(output)}`)
    .join('\n');
  shell.panel.innerHTML =
    `<header class="pane-title row"><span class="row">${icon('Terminal')}<span class="clip">${esc(taskTabs.title(shell))}</span></span><span class="divider"></span><span class="row sub"><span class="dot ${offline ? 'sub' : 'green'}"></span>${offline ? 'Cached' : 'zsh'} · ${t.host}</span><div class="end row">${shell.atShell ? button('resumeHarness', 'Resume', 'accent') : offline ? '' : button('cursor', 'Try cursor', 'try-cursor')}${helpButton(offline ? 'E12' : 'B01')}${tool('shellHelp', 'more', 'Terminal actions')}${zoom()}</div></header>
     <div class="terminal">${shell.cleared ? '' : initial + '<div class="gap"></div>'}${buffer}${offline ? '' : `<form class="shell-line">${promptSign}<span class="entry"><input class="shell-input" aria-label="Study command" autocomplete="off" spellcheck="false" placeholder="Type help for study commands"><i class="echo" aria-hidden="true"></i></span></form>`}</div>`;
  if (offline) return;
  const input = shell.panel.querySelector('.shell-input');
  input.value = shell.commandDraft || '';
  appearance.bindCursor(input, shell.panel.querySelector('.echo'));
  input.oninput = e => shell.commandDraft = e.target.value;
  input.form.onsubmit = (e) => {
    e.preventDefault();
    const cmd = input.value.trim();
    if (!cmd) return;
    shell.commandDraft = '';
    if (cmd === 'clear') {
      shell.cleared = true;
      shell.lines.length = 0;
    } else shell.lines.push([cmd, runLine(cmd, t)]);
    renderTerm(shell);
    shell.panel.querySelector('.shell-input').focus();
  };
  const output = shell.panel.querySelector('.terminal');
  output.scrollTop = output.scrollHeight;
}
function taskInfo(t) {
  return {
    Activity: [
      ['Current state', status(t) + ' · ' + t.agent],
      ...t.steps.map((s) => [s, 'Captured in this study']),
      ['Local notes', t.notes.length + ' saved in this tab'],
    ],
    Files: [
      [
        t.path || 'No file captured',
        t.path ? 'One selected change · ' + t.branch : 'Do not infer a clean working tree.',
      ],
      ['Workspace', t.mode + ' on ' + t.host],
    ],
    Services: t.port
      ? [
          [
            `127.0.0.1:5174 → ${t.host}:5173`,
            'Local port 5173 is occupied. The existing listener stays untouched.',
          ],
          ['Browser route', 'Keep path, query and fragment. Release the route with its last viewer.'],
          ['Study only', 'No tunnel or network connection is open.'],
        ]
      : [['No preview service', 'No listener was captured for this task.']],
    Recovery: [
      ['After a machine reboot', 'Recover the layout and saved history, not the old process. Check the host, then resume a supported agent session or start a fresh shell. Never replay commands automatically.'],
      [
        'Process · ' + t.host,
        t.state === 'Offline'
          ? 'Unknown. Last seen 47 minutes ago. Do not start a second export.'
          : 'Host owns the process. Closing a view only detaches.',
      ],
      [
        'Files · ' + t.mode,
        t.mode.startsWith('Bay')
          ? 'Private copy. No Apply receipt.'
          : 'A branch is not a backup. No restore drill recorded.',
      ],
      [
        'Conversation',
        t.agent === 'Shell'
          ? 'No native session. A fresh shell does not repeat commands.'
          : 'Check the live process before resuming the exact session.',
      ],
    ],
  };
}
function infoBody(name, info) {
  return `<h2>${name === 'Recovery' ? 'What survived?' : name}</h2><ul class="hints">${info[name].map(([label, desc]) => `<li><strong>${esc(label)}</strong><small>${esc(desc)}</small></li>`).join('')}</ul>${name === 'Files' && currentTask().path ? button('changes', 'Review change') : ''}${name === 'Recovery' ? button('view:Terminal', 'Inspect output') : ''}`;
}
function renderInspector() {
  $('inspector').hidden = !inspector;
  if (!inspector) return;
  const info = taskInfo(currentTask());
  $('inspector').innerHTML =
    `<header class="pane-title row">Inspector<span class="end">${tool('dismiss', 'close', 'Close inspector')}</span></header><nav class="inspect-nav">${Object.keys(
      info,
    )
      .map((k) => button('inspectTab:' + k, k, k === inspector ? 'active' : ''))
      .join(
        '',
      )}</nav><div class="flow">${infoBody(inspector, info)}</div>`;
}
function renderPanes() {
  paneWorkspace.render();
}
function render() {
  taskTabs.prepare(currentTask());
  renderTree();
  renderBar();
  renderPanes();
  renderInspector();
}
// Keep the visible demo in copied links and reloads, including after returning from its FAQ.
function syncDemoLink(code = location.hash.slice(1).split('/')[0]) {
  if ($('guide').open) return;
  const dialog = $('modal');
  const gallery = dialog.open && dialog.querySelector('#looks [data-tab][aria-pressed=true]');
  const picker = dialog.open && dialog.querySelector('#tabMenu .picker-switch .selected');
  const arrange = dialog.open && dialog.querySelector('#arrangePanes');
  const bindings = dialog.open && dialog.querySelector('#kb');
  const route = gallery ? `/appearance/${gallery.dataset.tab}` :
    picker ? `/tabs/${picker.dataset.act === 'tabs' ? 'all' : 'new'}` :
    arrange ? '/splits' : bindings ? '/bindings' : '';
  const hash = code || route ? '#' + code + route : '';
  if (location.hash !== hash) history.replaceState(null, '', hash || location.pathname + location.search);
  document.title = 'Gentrix · ' + (gallery?.textContent || picker?.textContent || (arrange || bindings ? $('modalTitle').textContent : 'Design lab'));
}
$('modal').addEventListener('close', () => syncDemoLink());
function modal(title, body) {
  launcher.stop();
  $('modalTitle').textContent = title;
  $('dialogContent').innerHTML = body;
  $('modal').showModal();
}
function find() {
  commands = [
    ...tasks.map((t, i) => [`task:${i}`, status(t), t.name, `${t.project} · ${t.host} · ${t.branch}`]),
    ['inbox', 'inbox', 'Inbox', 'Oldest request first'],
    ...['Work', 'Terminal', 'Changes', 'Preview'].map((v) => ['view:' + v, v, v, 'Current task']),
    ['newTab', 'plus', 'New tab', 'Terminal, diff, browser, agent or tool'],
    ['tabs', 'layers', 'All tabs', 'Search, rename, close or reopen'],
    ['present', 'screen', 'Guided design review', 'Present and discuss options'],
    ['customize', 'tune', 'Customize workspace', 'Panes, navigation and backgrounds'],
    ['split', 'Pair', 'Split & arrange panes', 'Choose a position, then open a tool'],
    ['target:' + currentTask().active.id, 'link', 'Copy target ID', 'Space, tab and pane reference'],
    ['bindings', 'tune', 'Import keyboard shortcuts', 'tmux, Rex, T3, Orca, Herdr or a profile'],
    ['recovery', 'undo', 'What survived?', 'Recovery'],
    ['service', 'link', 'Services', 'Ports and routes'],
    ['settings', 'gear', 'Settings', 'Appearance and profile'],
    ['help', 'map', 'Study guide', 'Keyboard and boundaries'],
  ];
  modal(
    'Find or run',
    '<label class="row command-search"><img class="identity" src="prompt.svg" alt=""><input type="search" id="filter" aria-label="Search tasks and actions" placeholder="Task, branch, host or action…"></label><div id="results"></div>',
  );
  function results() {
    const q = $('filter').value.trim().toLowerCase();
    $('results').innerHTML =
      commands
        .filter((r) => r.slice(2).join(' ').toLowerCase().includes(q))
        .map((r) => option(...r))
        .join('') || '<p>No match. Search a different task or action.</p>';
  }
  results();
  $('filter').focus();
  $('filter').oninput = results;
  $('filter').onkeydown = (e) => {
    if (e.key === 'Enter') $('results').querySelector('button')?.click();
  };
}
function chooseTask(i) {
  if (current !== i) {
    historyStack.push({ current, inspector });
    browserLab.leaveTask(currentTask());
  }
  current = i;
  inspector = '';
  layout = currentTask().tree ? 'Custom' : rootLayout;
  if (currentTask().active?.kind === 'Preview' && ['Pair','Stack'].includes(layout)) layout = 'Studio';
  folded.clear();
  render();
}
function setLayout(next, zoomed = false) {
  if (next !== 'Custom') {
    currentTask().tree = null;
    currentTask().windows = null;
  }
  currentTask().zoomed = zoomed;
  layout = next;
  taskTabs.prepare(currentTask());
  renderBar();
  renderPanes();
}
function act(action) {
  const [a, v] = action.split(':');
  launcher.stop();
  $('modal').close();
  $('notice').textContent = '';
  if (a === 'nav') {
    if (drawer.matches) $('app').classList.toggle('open');
    else workspaceSettings.toggle('sidebar');
    return;
  }
  $('app').classList.remove('open');
  switch (a) {
    case 'reset':
      return reset();
    case 'back': {
      const prev = historyStack.pop();
      if (prev) {
        browserLab.leaveTask(currentTask());
        ({ current, inspector } = prev);
        layout = currentTask().tree ? 'Custom' : rootLayout;
        render();
      }
      return;
    }
    case 'find':
      return find();
    case 'new': {
      modal(
        'New study task',
        '<form id="create"><label class="field">Task name<input id="title" required maxlength="70" placeholder="Name your work"></label><label class="field">Project<select id="project">' +
          [...new Set(tasks.map((t) => t.project))].map((p) => `<option>${p}</option>`).join('') +
          '</select></label><p class="footnote">Creates a local study workspace. No program starts.</p><div class="row actions"><button class="btn primary" type="submit">Create task</button></div></form>',
      );
      $('title').focus();
      $('create').onsubmit = (e) => {
        e.preventDefault();
        const name = $('title').value.trim();
        if (!name) return;
        tasks.push({
          name,
          newSpace: true,
          project: $('project').value,
          host: 'local',
          branch: 'main',
          mode: 'Local study',
          state: 'Review',
          age: '0m',
          agent: 'Shell',
          intent: name,
          answer: 'Add notes or try the sample terminal. This task only exists in this browser tab.',
          steps: [],
          log: 'Study shell · no commands executed',
          draft: '',
          notes: [],
        });
        $('modal').close();
        chooseTask(tasks.length - 1);
      };
      return;
    }
    case 'task':
      return chooseTask(Number(v));
    case 'inboxTask':
      chooseTask(Number(v));
      return taskTabs.show('Work');
    case 'fold': {
      const g = $('tree').groups[v];
      if (folded.has(g)) folded.delete(g);
      else folded.add(g);
      return renderTree();
    }
    case 'group':
      return modal(
        'Group tasks',
        ['Project', 'Host', 'Status']
          .map((g, i) => option('groupBy:' + g, ['layers', 'server', 'inbox'][i], g, '', g === grouping))
          .join(''),
      );
    case 'groupBy':
      grouping = v;
      folded.clear();
      return renderTree();
    case 'inbox':
      return modal(
        'Inbox · oldest first',
        inbox()
          .map((t) =>
            option('inboxTask:' + tasks.indexOf(t), 'Waiting', t.name, `${t.request} · ${t.host} · ${t.age}`),
          )
          .join('') || '<p>No pending study requests.</p>',
      );
    case 'machines':
      return modal(
        'Machines',
        [...new Set(tasks.map((t) => t.host))]
          .map((host) => {
            const list = tasks.filter((t) => t.host === host);
            return option(
              'machine:' + host,
              'server',
              host,
              (list[0].state === 'Offline' ? 'Last seen 47m ago' : 'Connected in study') +
                ' · ' +
                list.length +
                ' tasks',
            );
          })
          .join(''),
      );
    case 'machine':
      return modal(
        v,
        tasks.map((t, i) => (t.host === v ? option('task:' + i, status(t), t.name, t.mode) : '')).join(''),
      );
    case 'newTab': return taskTabs.menu();
    case 'tabs': return taskTabs.menu(true);
    case 'switchTab': case 'renameTab': case 'closeTab': case 'reopenTab':
      return taskTabs.manage(a, v);
    case 'addTab': return taskTabs.add(v);
    case 'harness': return taskTabs.add('Agent', v);
    case 'target': return workTargets.inspect(v);
    case 'delegate': return workTargets.delegate();
    case 'reviewPrompt': return delegation.prepare(currentTask().active);
    case 'endReview':
      currentTask().active.reviewMode = false;
      return renderWork(currentTask().active);
    case 'tileReview': return delegation.tile(v);
    case 'variant': {
      const board = currentTask().active;
      board.alternate = !board.alternate;
      return workTargets.board(board);
    }
    case 'shareBoard': return workTargets.share();
    case 'changes': return taskTabs.show('Changes');
    case 'view': return taskTabs.show(v);
    case 'diffMode': {
      const tab = currentTask().active;
      tab.split = !tab.split;
      return renderWork(tab);
    }
    case 'layout': case 'customize': return appearance.open('Workspace');
    case 'split': return paneWorkspace.menu();
    case 'interrupt': return switchHarness(true);
    case 'resumeHarness': return switchHarness(false);
    case 'dock': return paneAction('pane.float');
    case 'pane': return paneAction(v);
    case 'zoom': return paneAction('pane.zoom');
    case 'bindings':
      keyBindings.open();
      return syncDemoLink();
    case 'present':
      return presentation?.start();
    case 'more':
      return modal(
        'Task menu',
        option('newTab', 'plus', 'New tab', 'Alt T') +
          option('tabs', 'layers', 'All tabs', 'Alt O') +
          option('target:' + currentTask().active.id, 'link', 'Target details', workTargets.address(currentTask(), currentTask().active)) +
          option('present', 'screen', 'Guided design review', 'Present, discuss and take notes') +
          option('examples', 'Studio', 'Example workspaces', 'Try a complete setup') +
          option('guides', 'map', 'Guides & demos', 'F1') +
          option('inspect', 'inspect', 'Task inspector') +
          option('recovery', 'undo', 'Recovery', 'Process, files and conversation') +
          option('file', 'file', 'Files', 'Working selection') +
          option('service', 'link', 'Services', 'Ports and routes') +
          option('split', 'Pair', 'Split & arrange panes') +
          option('bindings', 'tune', 'Import keyboard shortcuts') +
          option('help', 'map', 'About this study'),
      );
    case 'inspect':
      inspector = inspector ? '' : 'Activity';
      return renderInspector();
    case 'activity':
    case 'service':
    case 'recovery':
    case 'file':
    case 'inspectTab':
      inspector = v || { activity: 'Activity', service: 'Services', recovery: 'Recovery', file: 'Files' }[a];
      return renderInspector();
    case 'dismiss':
      inspector = '';
      return renderInspector();
    case 'allow':
    case 'deny':
    case 'undo': {
      const t = currentTask();
      if (a === 'undo') delete t.decision;
      else if (a === 'deny') t.decision = 'Declined';
      else if (t.project === 'Beacon') {
        t.decision = 'Opened for review';
        taskTabs.show('Changes');
      } else t.decision = 'Allowed once';
      renderTree();
      renderBar();
      for (const tab of t.tabs) if (tab.panel && ['Work','Changes'].includes(tab.kind)) renderWork(tab);
      renderInspector();
      t.active.panel.querySelector('.receipt,.request')?.scrollIntoView({ block: 'nearest' });
      return;
    }
    case 'context':
      return modal(
        'Insert a reference',
        option('insert:branch', 'branch', currentTask().branch, 'Current branch') +
          (currentTask().path ? option('insert:path', 'file', currentTask().path, 'Captured change') : '') +
          option('insert:host', 'server', currentTask().host, 'Execution host'),
      );
    case 'insert': {
      const t = currentTask(),
        draft = t.active.panel.querySelector('.draft-input');
      draft.setRangeText('`' + t[v] + '` ', draft.selectionStart, draft.selectionEnd, 'end');
      draft.dispatchEvent(new Event('input'));
      draft.focus();
      return;
    }
    case 'cursor':
      return appearance.tryCursor(currentTask().active.panel.querySelector('.shell-input'));
    case 'shellHelp':
      return modal(
        'Terminal · study mode',
        '<p>This is a local command study, not a live PTY. No operating-system commands execute.</p>' +
          (currentTask().state === 'Offline'
            ? option('recovery', 'undo', 'Check recovery')
            : terminalCommands.map((c, i) => option('cmd:' + i, 'Terminal', c)).join('')),
      );
    case 'cmd': {
      const pane = currentTask().active.panel;
      let input = pane.querySelector('.shell-input');
      const draft = input.value;
      input.value = terminalCommands[v];
      input.form.requestSubmit();
      input = pane.querySelector('.shell-input');
      input.value = draft;
      input.dispatchEvent(new Event('input'));
      return;
    }
    case 'examples':
      return $('scenes').click();
    case 'scene':
      return openScene(v);
    case 'settings':
      return modal(
        'Settings',
        option('looks', 'tune', 'Appearance', 'Design, palette and motion') +
          '<p>Workspace</p>' +
          option('guides', 'map', 'Guides & demos', 'Find a feature or try a workflow') +
          option('group', 'tune', 'Group by ' + grouping.toLowerCase()) +
          option('split', 'Pair', 'Arrange panes', layout) +
          option('bindings', 'tune', 'Keyboard shortcuts', 'Import and export a profile') +
          '<a class="choice" href="../examples/keel.toml" download>' +
          icon('file') +
          'Download proposed dotfile example</a><p>Appearance and your Ridgeline browser preferences are saved locally when storage is available. The original Keel profile is an example, not an export.</p>',
      );
    case 'guides':
      return fieldGuide.open();
    case 'looks':
      return appearance.open();
    case 'help':
      return modal(
        'Gentrix · design study',
        '<p>Fictional tasks, local notes and illustrative command output. Nothing is sent or executed. Reload or reset to clear the study.</p><p><kbd>Ctrl K</kbd> Search &nbsp; <kbd>Alt N</kbd> New task &nbsp; <kbd>Esc</kbd> Dismiss</p><p>Expand a pane or drag the seams. Open Inbox to review a request, then use Back to return. Select the forwarded URL to inspect a port conflict.</p><a class="choice" href="feature-map.html">' +
          icon('map') +
          'Explore the full feature plan</a>' +
          option('reset', 'undo', 'Reset study'),
      );
  }
}
$('app').addEventListener('click', (e) => {
  const el = e.target.closest('[data-act]');
  if (el) act(el.dataset.act);
});
$('modal').addEventListener('click', (e) => {
  const el = e.target.closest('[data-act]');
  if (el) act(el.dataset.act);
});
document.addEventListener('keydown', (e) => {
  if (!$('modal').open && !$('guide').open && !$('presentation').open && !e.defaultPrevented &&
      (interruptHarness(e) || keyBindings.handle(e))) {
    e.preventDefault();
    e.stopPropagation();
    return;
  }
  if ($('presentation').open || $('guide').open || e.defaultPrevented) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    act('find');
  }
  if (e.altKey && ['t','o'].includes(e.key.toLowerCase()) && !$('modal').open) {
    e.preventDefault();
    act(e.key.toLowerCase() === 't' ? 'newTab' : 'tabs');
  }
  if (e.altKey && e.key.toLowerCase() === 'n') {
    e.preventDefault();
    act('new');
  }
  if (e.key === 'Escape' && !$('modal').open) {
    $('app').classList.remove('open');
    if (inspector) act('dismiss');
    else if (currentTask().zoomed) paneAction('pane.zoom');
  }
}, true);
const scenes = [
  ['work', 'Work', 'Agent workspace', 'Conversation, action request and browser', 'C04'],
  ['changes', 'Changes', 'Review a change', 'Read the hunk alongside the running site', 'D08'],
  ['shell', 'Terminal', 'Terminal only', 'Try the cursor, type help or inspect a route', 'B01'],
  ['browser', 'Preview', 'Browser', 'Try a clean session or let an agent inspect a page', 'D06'],
  ['pair', 'Pair', 'Code alongside chat', 'View the prompt and the thread side by side', 'B02'],
  ['apply', 'shield', 'Bay draft', 'See what would change before applying', 'K06'],
  ['recovery', 'undo', 'Lost connection', 'Compare processes, files and saved history', 'K02'],
];
function openScene(key) {
  chooseTask(key === 'recovery' ? 4 : key === 'apply' ? 3 : 0);
  const next = { browser: 'Preview', shell: 'Terminal', changes: 'Changes', apply: 'Changes' }[key] || 'Work';
  const t = currentTask();
  taskTabs.select(t, taskTabs.first(t, next));
  rootLayout = key === 'pair' ? 'Pair' : ['browser','shell'].includes(key) ? 'Focus' : 'Studio';
  setLayout(rootLayout);
  if (key === 'recovery') act('recovery');
  if (key === 'shell') paneWorkspace.focus(t.active);
}
$('scenes').onclick = () =>
  modal('Explore a view', scenes.map(([key, glyph, name, desc]) =>
    option('scene:' + key, glyph, name, desc)).join('') +
    '<p>These are study tasks. For all feature walkthroughs, open <button class="accent" data-help="home">Guides &amp; demos</button>.</p>');
drawer.onchange = () => $('app').classList.remove('open');
compact.onchange = () => {
  if ($('modal').classList.contains('in-pane')) act('close');
  renderPanes();
};
$('tabStrip').onkeydown = (event) => {
  if (event.defaultPrevented) return;
  const tabs = currentTask().tabs;
  const index = tabs.indexOf(currentTask().active);
  const next = { ArrowLeft: (index + tabs.length - 1) % tabs.length, ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1 }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  act('switchTab:' + tabs[next].id);
  $('tabStrip').querySelector('[aria-pressed=true]').focus();
};
reset();
fieldGuide.start();
function followTabLink() {
  if (location.hash.endsWith('/sessions')) return taskTabs.showcase();
  if (location.hash.endsWith('/mixed')) return paneWorkspace.mixed();
  if (location.hash.endsWith('/targets')) return workTargets.demo();
  if (location.hash.endsWith('/delegates')) return delegation.demo();
  if (location.hash.endsWith('/splits')) return paneWorkspace.menu();
  if (location.hash.endsWith('/bindings')) return act('bindings');
  const route = location.hash.split('/tabs/')[1];
  if (!['new', 'all'].includes(route)) return;
  taskTabs.menu(route === 'all');
}
window.addEventListener('hashchange', followTabLink);
document.addEventListener('DOMContentLoaded', followTabLink);
