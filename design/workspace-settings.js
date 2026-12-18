'use strict';

// The temporary presentation browser runs a private copy of the study, never the viewer's preferences.
const inPresentation = window !== window.parent && new URLSearchParams(location.search).has('present');
const workspaceSettings = (() => {
  const {storageKey, choices} = firstPane;
  const layouts = {
    Focus: 'One active tab fills the window.',
    Pair: 'Keep work beside a terminal.',
    Stack: 'Put work and the terminal in wide rows.',
    Studio: 'See work, browser and terminal together.',
  };
  const switches = {
    sidebar: ['panel', 'Task sidebar', 'Keep projects in sight on desktop. On phones, use the drawer.'],
    labels: ['layers', 'Tab names', 'Show names beside icons instead of icons only.'],
    status: ['branch', 'Status bar', 'Show the branch, workspace and machine below your panes.'],
    toolbar: ['tune', 'Design toolbar', 'Keep palettes, logos and example views one click away.'],
  };
  const defaults = { layout: 'Focus', startup: choices[0].key, autoStart: false, environment: 'Host', sidebar: false, labels: true, status: true, toolbar: false };
  let config = { ...defaults, pins: [] }, previous, saved = true;
  try {
    const stored = inPresentation ? null : JSON.parse(localStorage.getItem(storageKey));
    if (Object.hasOwn(layouts, stored?.layout)) config.layout = stored.layout;
    config.startup = firstPane.stored(stored?.startup).key;
    if (stored?.environment === 'Bay') config.environment = 'Bay';
    config.autoStart = stored?.autoStart === true;
    if (Array.isArray(stored?.pins)) config.pins = stored.pins;
    for (const key of Object.keys(switches)) if (typeof stored?.[key] === 'boolean') config[key] = stored[key];
  } catch { saved = false; }

  function validateStartup(value) {
    const found = choices.find(c => c.key.toLowerCase() === String(value).toLowerCase());
    if (!found) throw Error('Unknown workspace.startup. Choose Plain shell, Browser, Work, Changes or agent: followed by a harness name.');
    return found.key;
  }
  function startup() {
    return config.startup;
  }
  function installStartup(value) {
    config.startup = validateStartup(value);
    save();
  }
  function validateEnvironment(value) {
    if (value !== 'Host' && value !== 'Bay') throw Error('Use "Host" or "Bay" for workspace.environment.');
    return value;
  }
  function installEnvironment(value) {
    config.environment = validateEnvironment(value);
    save();
  }
  function startContent() {
    const selected = choices.find(c => c.key === startup());
    return `<summary class="row">First pane <span class="row end">${icon(selected.glyph)} ${esc(selected.label)} ${icon('down')}</span></summary>
      <p>For the next Studio launch and for new spaces with auto-start on. Existing tabs stay open.</p>
      <div class="start-grid">${choices.map(({key,glyph,label},i) => `${i === 4 ? '<small>Terminal · harnesses</small>' : ''}<button class="row" data-start="${key}" aria-pressed="${config.startup === key}">${icon(glyph)}${esc(label)}</button>`).join('')}</div>`;
  }
  function quickTools() {
    const pinned = taskTabs.shortcuts.filter(([key]) => config.pins.includes(key));
    $('quickTools').hidden = !pinned.length;
    $('quickTools').innerHTML = pinned.map(([key,label,glyph]) => button(key, `${icon(glyph)}${label}`, 'row')).join('');
  }
  function reset() {
    $('app').classList.toggle('collapsed', !config.sidebar);
    $('app').classList.toggle('icon-tabs', !config.labels);
    document.querySelector('main footer').hidden = !config.status;
    appearance.lab(config.toolbar);
    quickTools();
  }
  function save() {
    if (inPresentation) return;
    try { localStorage.setItem(storageKey, JSON.stringify(config)); saved = true; }
    catch { saved = false; }
  }
  function toggle(key) {
    config[key] = !config[key];
    reset();
    save();
    refresh();
  }
  function begin() {
    const t = currentTask();
    previous = { config: { ...config }, rootLayout, layout, slots: { ...t.slots }, active: t.active, length: t.tabs.length,
      tree: t.tree, windows: t.windows, zoomed: t.zoomed, paneIds: t.paneIds };
    t.paneIds = new Map(t.paneIds);
  }
  // The appearance sheet is modal: only previewing splits can append tabs while it is open.
  function previewLayout(next, restoring = false) {
    const t = currentTask();
    t.tabs.length = previous.length;
    t.slots = { ...previous.slots };
    t.active = previous.active;
    t.tree = restoring ? previous.tree : null;
    t.windows = restoring ? previous.windows : null;
    if (restoring) t.paneIds = previous.paneIds;
    setLayout(next, restoring && previous.zoomed);
  }
  function revert() {
    config = previous.config;
    rootLayout = previous.rootLayout;
    reset();
    previewLayout(previous.layout, true);
    save();
  }
  function content() {
    return `<div id="workspaceSetup">
      <div class="row manual-tools">${button('split', icon('Pair') + 'Split current pane', 'btn row')}${button('bindings', icon('tune') + 'Import shortcuts', 'btn row')}</div>
      <a class="btn row" href="spaces.html#settings" target="_blank" rel="noopener">${icon('layers')} Navigation · preview tabs and agents ↗</a>
      <div class="setup-options"><button class="row" data-workspace="autoStart">${icon('panel')}<span>Auto-start first pane<small>Off: new spaces wait at the launcher. On: open your first pane immediately.</small></span><i></i></button></div>
      <details id="startupChoices">${startContent()}</details>
      <div class="launch-environment"><strong>Terminal environment</strong>
        <div class="start-grid" role="group" aria-label="Default terminal environment">
          <button class="row" data-environment="Host">${icon('screen')}Host</button>
          <button class="row" data-environment="Bay">${icon('cube')}Bay</button>
        </div>
        <small>For new shells and agents in Spaces. Browsers stay separate. Existing panes keep running where they are.</small>
      </div>
      <h3>Optional starting layouts</h3>
      <div class="layout-cards" role="group" aria-label="Starting layout">${Object.keys(layouts).map((name) => `<button data-layout-choice="${name}">${icon(name)}${name}</button>`).join('')}</div>
      <p id="layoutNote" role="status"></p>
      <div class="setup-options">${Object.entries(switches).map(([key,[glyph,label,note]]) => `<button class="row" data-workspace="${key}">${icon(glyph)}<span>${label}<small>${note}</small></span><i></i></button>`).join('')}</div>
      <h3>Pin shortcuts</h3><p>Add one-click launchers below your tabs. Choose again to remove.</p>
      <div class="pin-options" role="group" aria-label="Pin shortcuts">${taskTabs.shortcuts.map(([key,label,glyph]) => `<button data-pin="${key}" class="row">${icon(glyph)}${label}</button>`).join('')}</div>
      <p>Use + for more tools. All tabs searches across tasks. Nothing starts on your machine.</p>
      <button class="btn row" data-act="newTab">${icon('plus')} Open tab launcher</button>
    </div>`;
  }
  function miniature(state, panels) {
    const layoutName = panels ? 'Studio' : state.layout;
    const sidebar = panels || state.sidebar;
    const pane = (type, glyph, label) => `<div class="mini-${type}"><span>${icon(glyph)}${state.labels || panels ? label : ''}</span>${type === 'shell' ? `<code>${promptSign} git status<i></i></code>` : '<b></b><b></b>'}</div>`;
    const active = currentTask().active;
    const focus = paneFor(active.kind);
    const label = panels ? 'Terminal' : esc(taskTabs.title(active));
    return `<div class="setup-demo" data-mini-layout="${layoutName}" aria-hidden="true">
      ${state.toolbar && !panels ? '<div class="mini-tools">Prism　 Grid　 Folio <span>● ● ●</span></div>' : ''}
      <div class="mini-head">${icon('panel')} Ridgeline <span class="clip">${icon(panels ? 'Terminal' : taskTabs.symbol(active))}${state.labels || panels ? label : ''}</span>${icon('plus')}</div>
      ${state.pins.length && !panels ? `<div class="mini-tools">${taskTabs.shortcuts.filter(([key]) => state.pins.includes(key)).map(([,name,glyph]) => `<span>${icon(glyph)} ${name}</span>`).join('')}</div>` : ''}
      <div class="mini-desk">${sidebar ? '<div class="mini-sidebar">Tasks<b>Trail page<small>Gents · studio</small></b><b>Routes<small>OMP · local</small></b><b>Map tiles<small>Shell · local</small></b></div>' : ''}
        ${layoutName === 'Custom' ? paneWorkspace.miniature(currentTask().tree, active, currentTask().windows) : `<div class="mini-panes">${layoutName !== 'Focus' || focus === 'work' ? pane('work','Work','Work') : ''}${layoutName !== 'Focus' || focus === 'term' ? pane('shell','Terminal','Shell') : ''}${layoutName === 'Studio' || (layoutName === 'Focus' && focus === 'preview') ? pane('page','Preview','Browser') : ''}</div>`}
      </div>${state.status && !panels ? '<div class="mini-status">⑂ feat/trail-hero　 ·　 studio</div>' : ''}
    </div>`;
  }
  function preview(state) {
    const frame = $('setupPreview');
    if (!frame) return;
    const panels = !!$('effect');
    frame.innerHTML = miniature(state, panels);
    if (!panels) $('layoutNote').textContent = (layouts[state.layout] || 'Your custom splits. Revert restores them after trying a preset.') + (compact.matches ? ' Phones show one tab at a time.' : '');
  }
  function refresh() {
    paneWorkspace.refreshLeading();
    if (!$('modal').open || (!$('workspaceSetup') && !$('effect'))) return;
    const state = { ...config, layout };
    for (const el of document.querySelectorAll('#workspaceSetup button')) {
      if (el.dataset.environment) el.setAttribute('aria-pressed', state.environment === el.dataset.environment);
      if (el.dataset.pin) el.setAttribute('aria-pressed', state.pins.includes(el.dataset.pin));
      if (el.dataset.workspace) el.setAttribute('aria-pressed', state[el.dataset.workspace]);
      if (el.dataset.layoutChoice) el.setAttribute('aria-pressed', state.layout === el.dataset.layoutChoice);
    }
    preview(state);
  }
  document.addEventListener('click', (event) => {
    const control = event.target.closest('[data-workspace],[data-layout-choice],[data-pin],[data-start],[data-environment]');
    if (!control) return;
    if (control.dataset.environment) {
      installEnvironment(control.dataset.environment);
      return refresh();
    }
    if (control.dataset.start) {
      installStartup(control.dataset.start);
      const choices = $('startupChoices');
      choices.innerHTML = startContent();
      choices.open = false;
      choices.querySelector('summary').focus();
      return refresh();
    }
    if (control.dataset.workspace) return toggle(control.dataset.workspace);
    const pin = control.dataset.pin;
    if (pin) {
      config.pins = config.pins.includes(pin) ? config.pins.filter((key) => key !== pin) : [...config.pins, pin];
      quickTools();
    } else {
      config.layout = rootLayout = control.dataset.layoutChoice;
      previewLayout(rootLayout);
    }
    save();
    refresh();
  });
  function installAutoStart(value) {
    config.autoStart = value;
    save();
    return saved;
  }
  return { content, refresh, begin, revert, reset, toggle, startup, validateStartup, installStartup,
    autoStart: () => config.autoStart, installAutoStart,
    environment: () => config.environment, validateEnvironment, installEnvironment, layout: () => config.layout, saved: () => saved };
})();
