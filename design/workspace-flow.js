'use strict';

function workspaceFlow({ dialog, settings, create, visit, current, hosts, mark, map, addTask, openTrail, openBook }) {
  const root = document.documentElement;
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const storage = 'gentrix.appearance.1';
  function preferences() {
    try { return localStorage.getItem(storage)?.split('-') || []; }
    catch { return []; }
  }
  function apply(fields = preferences()) {
    const [design, tone, movement, finish, density,, logo, effect, intensity, speed, custom] = fields;
    const colors = tone === 'Custom' && /^[a-f\d]{24}$/i.test(custom) ?
      Object.fromEntries(['base','panel','accent','secondary'].map((key, i) => [key,'#' + custom.slice(i*6,i*6+6)])) : palettes[tone] || palettes.Source;
    const light = luminance(colors.panel) > .5;
    root.dataset.shade = light ? 'light' : 'dark';
    root.dataset.design = design || 'Prism';
    root.dataset.finish = finish || 'Outline';
    root.dataset.density = density || 'Roomy';
    const brand = document.querySelector('#sidebar .brand').previousElementSibling;
    brand.hidden = logo === 'None';
    brand.src = ['Trace','Pixel','Relay','Prompt'].includes(logo) ? logo.toLowerCase() + '.svg' : 'marks/weave.svg';
    for (const key of ['base','panel','secondary']) root.style.setProperty('--'+key, colors[key]);
    const accent = contrast(colors.accent, colors.panel) >= 4.5 ? colors.accent : colors.secondary;
    root.style.setProperty('--accent', accent);
    root.style.setProperty('--scene-intensity', (Number(intensity) || 100)/100);
    ambience.show(Object.hasOwn(ambience.styles, effect) ? effect : 'Matrix', colors, motion.matches ? 'Still' : movement || 'Expressive', Number(speed) || 100);
  }
  motion.onchange = () => apply();
  window.addEventListener('storage', e => { if (e.key === storage) apply(); });
  apply();

  function customize(section = 'Themes') {
    const fields = preferences();
    const options = section === 'Themes' ? Object.keys(palettes) : Object.keys(ambience.styles);
    dialog('Customize workspace', `<div id="flowSettings"><div class="navSwitch">
      ${['Themes','Background','Navigation'].map(name => `<button data-page="${name}" aria-pressed="${name === section}">${name}</button>`).join('')}</div>
      <p>${section === 'Themes' ? 'Change the palette without changing your background.' : 'Preview motion in the current palette. Reduced motion takes priority.'}</p>
      <div id="flowOptions">${options.map(key => {
        const tone = palettes[key];
        return `<button data-look="${key}">${tone ? `<span class="swatches">${['base','panel','accent','secondary'].map(k=>`<i style="background:${tone[k]}"></i>`).join('')}</span>${tone.label}` : key === 'Off' ? '<span class="swatches"></span>Off' : `<canvas data-scene="${key}" width="180" height="82"></canvas>${key}`}</button>`;
      }).join('')}</div><div class="advanced"><a href="studio.html#/appearance/Workspace">Opening tool &amp; layouts →</a><a href="bindings.html">Import shortcuts →</a><a href="studio.html#/appearance/Panels">Panels &amp; motion →</a><a href="studio.html#/appearance/Logos">Logos →</a></div></div>`, 'appearance');
    const at = section === 'Themes' ? 1 : 7;
    const buttons = $('flowOptions');
    if (at === 7) buttons.classList.add('scene-gallery');
    if (at === 1) {
      const hint = $('flowSettings').querySelector('p');
      const explain = e => {
        const tone = palettes[e.target.closest('[data-look]')?.dataset.look];
        if (tone) hint.textContent = tone.label + ' · ' + tone.note;
      };
      buttons.onpointerover = buttons.onfocusin = explain;
    }
    function paint() {
      const chosen = fields[at] || (at === 1 ? 'Source' : 'Matrix');
      for (const option of buttons.children) option.setAttribute('aria-pressed', option.dataset.look === chosen);
      apply(fields);
    }
    paint();
    $('flowSettings').onclick = e => {
      const btn = e.target.closest('button');
      if (!btn) return;
      if (btn.dataset.page) return btn.dataset.page === 'Navigation' ? settings('tabs') : customize(btn.dataset.page);
      fields[at] = btn.dataset.look;
      const defaults = ['Prism','Source','Expressive','Outline','Roomy','Work','Weave','Matrix'];
      defaults.forEach((value,i) => fields[i] ||= value);
      try { localStorage.setItem(storage, fields.join('-')); }
      catch { $('flowSettings').querySelector('p').textContent = 'Storage unavailable · preview only'; }
      paint();
    };
  }
  function allTabs(search = false) {
    dialog(search ? 'Search workspace' : 'All tabs', `<div class="flowChooser"><input id="findPane" type="search" autocomplete="off" placeholder="Find a space, tab, tool or agent…" aria-label="Find a pane" autofocus><div id="paneResults"></div></div>`, 'space-tabs');
    const input = $('findPane');
    function list() {
      const rows = [];
      for (const host of hosts) for (const space of host.spaces) for (const tab of space.tabs) {
        const path = `${host.name} / ${space.name} / ${tab.name}${tab.shelved ? ' · Parked' : ''}${tab.checkout !== space ? ' · Files: '+tab.checkout.name : ''}`;
        const hits = tab.panes.filter(p => `${path} ${p.name} ${p.kind}`.toLowerCase().includes(input.value.trim().toLowerCase()));
        if (!hits.length) continue;
        rows.push(`<div class="resultGroup"><small>${map(tab.last)}${esc(path)}</small>${hits.map(p => `<button data-jump="${p.id}" ${host.online ? '' : 'disabled'}>${mark(p)}${esc(p.name)}<small>${host.online ? p.kind : 'Offline'}</small></button>`).join('')}</div>`);
      }
      $('paneResults').innerHTML = rows.join('') || '<p>No matching panes.</p>';
    }
    input.oninput = list;
    input.onkeydown = e => { if (e.key === 'Enter' && !e.isComposing) $('paneResults').querySelector('button:enabled')?.click(); };
    $('paneResults').onclick = e => {
      const btn = e.target.closest('[data-jump]');
      if (!btn) return;
      $('modal').close();
      visit(+btn.dataset.jump);
    };
    list();
  }
  function launch(side = 'tab', group = false) {
    const positions = {tab:'New tab',left:'Left',right:'Right',top:'Above',bottom:'Below'};
    const pane = current();
    dialog(group ? 'Open in terminal' : 'Open a tool', `<div id="launchTools">
      <div class="navSwitch">${Object.entries(positions).map(([key,name]) => `<button data-side="${key}" aria-pressed="${side === key}" ${key !== 'tab' && (pane.web || pane.tab.empty) ? 'disabled' : ''}>${name}</button>`).join('')}</div>
      <p>${esc(pane.tab.space.name)} · ${side === 'tab' ? 'Independent layout' : positions[side] + ' of ' + esc(pane.name)}</p>
      ${group ? `<button data-group="root">← All tools</button><div class="launchChoices">${['Shell', ...harnessMarks.keys()].map(kind => `<button data-kind="${kind}">${mark({kind,state:kind !== 'Shell'})}${kind === 'Shell' ? 'Plain shell' : kind}</button>`).join('')}</div>` : `<div class="launchChoices">
      <button data-group="terminal">${icon('Terminal')}Terminal ${icon('right')}</button><button data-kind="Browser">${icon('Preview')}Browser</button></div>
      <div class="advanced"><button id="openTrail">${icon('mountain')}Trail workspace</button><button id="openHandbook">${icon('map')}Handbook</button></div>`}
      <small>Local study · no commands or models run.</small></div>`, 'launcher');
    $('launchTools').onclick = e => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.dataset.side) return launch(b.dataset.side, group);
      if (b.dataset.group) return launch(side, b.dataset.group === 'terminal');
      $('modal').close();
      if (b.id === 'openTrail') return openTrail();
      if (b.id === 'openHandbook') return openBook();
      create(b.dataset.kind, side);
    };
  }
  $('newTask').onclick = () => {
    dialog('New task', `<form id="flowTask"><label>Task name<input required maxlength="42" placeholder="Review the release" autofocus></label><button>Open task</button></form><p>A new local space with the configured opening tool. No command runs.</p>`, 'spaces');
    $('flowTask').onsubmit = e => {
      e.preventDefault();
      const name = $('flowTask').querySelector('input').value.trim();
      if (!name) return;
      $('modal').close();
      addTask(name);
    };
  };
  $('newTool').onclick = () => launch();
  $('splitTool').onclick = () => launch('right');
  $('customize').onclick = () => customize();
  $('allTabs').onclick = () => allTabs();
  $('findTask').onclick = () => allTabs(true);
  document.addEventListener('keydown', e => {
    if (e.defaultPrevented || e.isComposing || document.querySelector('dialog[open]')) return;
    const key = e.key.toLowerCase();
    if (key === 'f1') openBook();
    else if (e.ctrlKey && key === 'k') allTabs(true);
    else if (e.altKey && key === 'o') allTabs();
    else if (e.altKey && key === 't' && !$('tabTools').hidden) launch();
    else return;
    e.preventDefault();
  });
  return { customize, apply };
}
