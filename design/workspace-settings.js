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
    sidebar: ['panel', 'Task sidebar'],
    labels: ['layers', 'Tab names'],
    status: ['branch', 'Status bar'],
  };
  const defaults = { layout: 'Focus', startup: choices[0].key, autoStart: false, environment: 'Host', sidebar: false, labels: true, status: true };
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
    const selected = config.autoStart ? firstPane.stored(startup()) : null;
    const option = ({key, glyph, label}) => `<button class="row" data-start="${key}" aria-pressed="${selected?.key === key}">${icon(glyph)}${esc(label)}</button>`;
    const description = !selected ? 'Choose a tool after creating the space.' : selected.key === 'Changes' ?
      'Open the Changes inspector without starting a tab.' : selected.key === 'Browser' ?
      'Open one browser tab.' : 'Open one tab with a single pane. Review any new Bay first.';
    return `<summary class="row"><span>New spaces</span><strong class="row end">${selected ? icon(selected.glyph) + esc(selected.label) : icon('layers') + 'Show launcher'}${icon('down')}</strong>
        <small>${description}</small></summary>
      <div class="start-grid">
        <button class="row start-empty" data-start="launcher" aria-pressed="${!selected}">${icon('layers')}Show launcher</button>
        <small>First tab</small>${choices.filter(c => c.key !== 'Changes' && !c.key.startsWith('agent:')).map(option).join('')}
        <small>Agent tab</small>${choices.filter(c => c.key.startsWith('agent:')).map(option).join('')}
        <small>Inspector only</small>${option(firstPane.stored('Changes'))}
      </div>`;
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
    const pins = agent => taskTabs.shortcuts.filter(([key]) => key.startsWith('harness:') === agent)
      .map(([key,label,glyph]) => `<button data-pin="${key}" class="row">${icon(glyph)}${label}</button>`).join('');
    return `<div id="workspaceSetup">
      <details id="startupChoices" name="workspaceGroup">${startContent()}</details>
      <div class="launch-environment">
        <div class="row"><strong>Terminal default</strong>
          <div class="row options end" role="group" aria-label="Terminal default">
            <button class="row" data-environment="Host">${icon('screen')}Host</button>
            <button class="row" data-environment="Bay">${icon('cube')}Bay</button>
          </div>
        </div>
        <small id="environmentNote"></small>
        <div class="workspace-links row">
          <a class="row" href="spaces.html#bay-settings" target="_blank" rel="noopener">New Bay defaults ${icon('arrow')}</a>
        </div>
      </div>
      <details id="deskLayout" name="workspaceGroup" ${inPresentation ? 'open' : ''}>
        <summary>Layout &amp; display<span id="layoutLabel" class="row end"></span></summary>
        <div class="desk-options">
          <div id="setupPreview" aria-label="Live Studio preview"></div>
          <div class="layout-cards" role="group" aria-label="Studio layout">${Object.keys(layouts).map(name => `<button data-layout-choice="${name}">${icon(name)}${name === 'Focus' ? 'Single' : name}</button>`).join('')}</div>
          <p id="layoutNote" role="status"></p>
          <div class="setup-options">${Object.entries(switches).map(([key,[glyph,label]]) => `<button class="row" data-workspace="${key}">${icon(glyph)}${label}<i></i></button>`).join('')}</div>
        </div>
      </details>
      <details id="pinChoices" name="workspaceGroup">
        <summary>Pinned tools<span id="pinCount" class="row end"></span></summary>
        <div class="desk-options"><small>Select tools to keep below the tab bar.</small>
          <div class="pin-options" role="group" aria-label="Tools">${pins(false)}</div>
          <small>Agents</small><div class="pin-options" role="group" aria-label="Agents">${pins(true)}</div>
        </div>
      </details>
      <div class="workspace-links row">${button('bindings',icon('tune') + 'Import shortcuts','row')}
        <a class="row" href="spaces.html#settings" target="_blank" rel="noopener">Tabs &amp; agents ${icon('arrow')}</a>
      </div>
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
      <div class="mini-head">${icon('panel')} Ridgeline <span class="clip">${icon(panels ? 'Terminal' : taskTabs.symbol(active))}${state.labels || panels ? label : ''}</span>${icon('plus')}</div>
      ${state.pins.length && !panels ? `<div class="mini-tools">${taskTabs.shortcuts.filter(([key]) => state.pins.includes(key)).map(([,name,glyph]) => `<span>${icon(glyph)} ${name}</span>`).join('')}</div>` : ''}
      <div class="mini-desk">${sidebar ? '<div class="mini-sidebar">Tasks<b>Trail page<small>Gents · studio</small></b><b>Routes<small>OMP · local</small></b><b>Map tiles<small>Shell · local</small></b></div>' : ''}
        ${layoutName === 'Custom' ? paneWorkspace.miniature(currentTask().tree, active, currentTask().windows) : `<div class="mini-panes">${layoutName !== 'Focus' || focus === 'work' ? pane('work',layoutName === 'Focus' ? taskTabs.symbol(active) : 'Work',layoutName === 'Focus' ? label : 'Work') : ''}${layoutName !== 'Focus' || focus === 'term' ? pane('shell','Terminal','Shell') : ''}${layoutName === 'Studio' || (layoutName === 'Focus' && focus === 'preview') ? pane('page','Preview','Browser') : ''}</div>`}
      </div>${state.status && !panels ? '<div class="mini-status">⑂ feat/trail-hero　 ·　 studio</div>' : ''}
    </div>`;
  }
  function preview(state) {
    const frame = $('setupPreview');
    if (!frame) return;
    const panels = !!$('effect');
    if (!panels) {
      $('layoutLabel').innerHTML = icon(layout === 'Custom' ? 'layers' : layout) + (layout === 'Focus' ? 'Single' : layout);
      const pinned = taskTabs.shortcuts.filter(([key]) => state.pins.includes(key));
      $('pinCount').innerHTML = pinned.slice(0, 3).map(([,label,glyph]) => `<span title="${esc(label)}">${icon(glyph)}</span>`).join('') + (pinned.length || 'None');
      $('environmentNote').textContent = state.environment === 'Bay' ? 'Preselect Bay for shells and agents. Review a new Bay before launch.' : 'Run shells and agents directly on the machine.';
      if (!$('deskLayout').open) return;
    }
    frame.innerHTML = miniature(state, panels);
    if (!panels) $('layoutNote').textContent = 'Studio only · ' + (layouts[state.layout] || 'Your custom splits. Revert restores them after trying a preset.') + (compact.matches ? ' Phones show one tab at a time.' : '');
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
  document.addEventListener('toggle', event => {
    if (event.target.id === 'deskLayout' && event.target.open) preview({ ...config, layout });
  }, true);
  document.addEventListener('click', (event) => {
    const control = event.target.closest('[data-workspace],[data-layout-choice],[data-pin],[data-start],[data-environment]');
    if (!control) return;
    if (control.dataset.environment) {
      installEnvironment(control.dataset.environment);
      return refresh();
    }
    if (control.dataset.start) {
      config.autoStart = control.dataset.start !== 'launcher';
      if (config.autoStart) config.startup = validateStartup(control.dataset.start);
      save();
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
