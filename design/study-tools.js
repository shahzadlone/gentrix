'use strict';

const harnessMarks = new Map([
  ['Gents', 'gents.png'], ['OMP', 'omp.svg'], ['Pi', 'pi.svg'], ['Claude Code', 'claudecode.svg'],
  ['Codex', 'codex.svg'], ['Gemini CLI', 'gemini.svg'], ['OpenCode', 'opencode.svg'],
  ['Muse', 'muse.svg'], ['Antigravity', 'antigravity.svg'], ['Cowork', 'claudecode.svg'], ['Grok', 'grok.svg'],
]);

// Portable names are the same as the picker. Only Studio uses legacy tab kinds internally.
const firstPane = (() => {
  const choices = [
    {key:'Plain shell', glyph:'Terminal', kind:'Shell', tool:'Terminal'},
    {key:'Work', glyph:'Work', kind:'Gents', tool:'Work'},
    {key:'Browser', glyph:'Preview', kind:'Browser', tool:'Preview'},
    {key:'Changes', glyph:'Changes', kind:'Shell', tool:'Changes'},
    ...Array.from(harnessMarks.keys(), name => ({key:'agent:'+name, glyph:'harness:'+name, kind:name, tool:'agent:'+name, label:name})),
  ];
  for (const choice of choices) choice.label ??= choice.key;
  const storageKey = 'gentrix.workspace.1';
  function stored(value) {
    if (value === 'Terminal') value = 'Plain shell';
    if (value === 'Preview') value = 'Browser';
    return choices.find(c => c.key === value) || choices[0];
  }
  function saved() {
    let config;
    try { config = JSON.parse(localStorage.getItem(storageKey)); }
    catch { /* Use the built-in choices without browser storage. */ }
    return { autoStart: config?.autoStart === true, starter: stored(config?.startup), environment: config?.environment === 'Bay' ? 'Bay' : 'Host' };
  }
  return {choices, storageKey, stored, saved};
})();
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
  if (!paths[name] && $(name)?.localName === 'symbol') return `<svg aria-hidden="true" class="glyph"><use href="#${name}"/></svg>`;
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

const button = (action, label, cls = 'btn') =>
  `<button class="${cls}" data-act="${action}">${label}</button>`;
const tool = (action, glyph, label) =>
  `<button class="icon" data-act="${action}" title="${label}" aria-label="${label}">${icon(glyph)}</button>`;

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

const terminalCommands = ['help', 'pwd', 'whoami', 'ls', 'git status', 'git diff', 'clear'];
function runLine(command, t) {
  switch (command) {
    case 'help':
      return 'Study commands: ' + terminalCommands.join(' · ');
    case 'pwd':
      if (t.branch === '~') return '/home/demo';
      return t.branch?.startsWith('~/') ? t.branch : '/work/' + (t.project || t.name).toLowerCase();
    case 'whoami':
      return 'demo';
    case 'ls':
      return t.path ? t.path.split('/')[0] : 'No directory listing captured.';
    case 'git status':
      if (t.branch?.startsWith('~')) return 'Not a Git repository.';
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
