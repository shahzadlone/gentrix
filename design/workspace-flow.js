'use strict';

function workspaceFlow({ dialog, settings, create, visit, current, hosts, mark, map, addSpace, openTrail, openBook, deskTabs }) {
  const root = document.documentElement;
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const { storage, preferences } = deskTheme;
  function apply(fields = preferences()) {
    const [design,, movement, finish, density,, logo, effect, intensity, speed] = fields;
    const colors = deskTheme.apply(fields);
    root.dataset.motion = motion.matches ? 'Still' : movement || 'Expressive';
    root.dataset.design = design || 'Prism';
    root.dataset.finish = finish || 'Outline';
    root.dataset.density = density || 'Roomy';
    const brand = document.querySelector('#sidebar .brand').previousElementSibling;
    brand.hidden = logo === 'None';
    brand.src = ['Trace','Pixel','Relay','Prompt'].includes(logo) ? logo.toLowerCase() + '.svg' : 'marks/weave.svg';
    brand.style.setProperty('--logo', `url("${brand.getAttribute('src')}")`);
    root.style.setProperty('--scene-intensity', (Number(intensity) || 100)/100);
    ambience.show(Object.hasOwn(ambience.styles, effect) ? effect : 'Matrix', colors, root.dataset.motion, Number(speed) || 100);
  }
  motion.onchange = () => apply();
  deskTheme.watch(apply);

  function customize(section = 'Themes') {
    const fields = preferences();
    const options = section === 'Themes' ? Object.keys(palettes) : Object.keys(ambience.styles);
    dialog('Customize workspace', `<div id="flowSettings"><div class="navSwitch">
      ${['Themes','Background','Navigation'].map(name => `<button data-page="${name}" aria-pressed="${name === section}">${name}</button>`).join('')}</div>
      <p>${section === 'Themes' ? 'Change the palette without changing your background.' : 'Preview motion in the current palette. Reduced motion takes priority.'}</p>
      <div id="flowOptions">${options.map(key => {
        const tone = palettes[key];
        return `<button data-look="${key}">${tone ? `<span class="swatches">${['base','panel','accent','secondary'].map(k=>`<i style="background:${tone[k]}"></i>`).join('')}</span>${tone.label}` : key === 'Off' ? '<span class="swatches"></span>Off' : `<canvas data-scene="${key}" width="180" height="82"></canvas>${key}`}</button>`;
      }).join('')}</div><div class="advanced"><a href="studio.html#/appearance/Workspace">First pane &amp; layouts →</a><a href="bindings.html">Import shortcuts →</a><a href="studio.html#/appearance/Panels">Panels &amp; motion →</a><a href="studio.html#/appearance/Logos">Logos →</a></div></div>`, 'appearance');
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
  function allTabs(search = false, parked = false) {
    dialog(search ? 'Search workspace' : 'All tabs', `<div class="flowChooser">
      <div class="navSwitch" id="tabScope"><button data-scope="all">All tabs</button><button data-scope="parked">${icon('inbox')} Parked <b></b></button></div>
      <input id="findPane" type="search" autocomplete="off" placeholder="Find a machine, space, tab, Bay or agent…" aria-label="Search tabs" autofocus>
      <small id="parkHint" hidden>All machines · Recover the entire tab with its layout. × ends it after review.</small>
      <div id="paneResults"></div></div>`, 'space-tabs');
    const input = $('findPane'), scope = $('tabScope');
    function list() {
      const rows = [], terms = input.value.trim().toLowerCase().split(/\s+/);
      let count = 0;
      for (const host of hosts) for (const space of host.spaces) for (const tab of space.tabs) {
        if (tab.shelved) count++;
        else if (parked) continue;
        const path = `${host.name} / ${space.name} / ${tab.name}${tab.shelved ? ' · Parked' : ''}${tab.checkout !== space ? ' · Files: '+tab.checkout.name : ''}`;
        const hits = tab.panes.filter(p => {
          const text = `${path} ${p.name} ${p.kind} ${p.bay ? 'Bay '+p.bay.name : ''}`.toLowerCase();
          return terms.every(term=>text.includes(term));
        });
        if (!hits.length) continue;
        if (tab.shelved) rows.push(deskTabs.parkedCard(tab,true));
        else rows.push(`<div class="resultGroup"><small>${map(tab.last)}${path}</small>${hits.map(p => `<button data-jump="${p.id}" ${host.online ? '' : 'disabled'}>${mark(p)}${esc(p.name)}<small>${host.online ? p.kind + (p.bay ? ` · Bay ${esc(p.bay.name)}` : '') : 'Offline'}</small></button>`).join('')}</div>`);
      }
      scope.querySelector('b').textContent = count;
      for (const button of scope.children) button.setAttribute('aria-pressed', (button.dataset.scope === 'parked') === parked);
      $('parkHint').hidden = !parked;
      $('paneResults').innerHTML = rows.join('') || (parked && !count ? '<p>No parked tabs. Use the tray icon on a tab to keep its panes running out of view.</p>' : '<p>No matching tabs.</p>');
    }
    scope.onclick = e => {
      const button = e.target.closest('button');
      if (!button) return;
      parked = button.dataset.scope === 'parked';
      list();
      input.focus();
    };
    input.oninput = list;
    input.onkeydown = e => { if (e.key === 'Enter' && !e.isComposing) $('paneResults').querySelector('[data-jump]:enabled, [data-recover]:enabled')?.click(); };
    $('paneResults').onclick = e => {
      const btn = e.target.closest('[data-jump]');
      if (!btn) return;
      $('modal').close();
      visit(+btn.dataset.jump);
    };
    list();
    deskTabs.schedule();
  }
  $('tabShelf').onclick = e => {
    if (e.target.closest('[data-find-parked]')) allTabs(false,true);
  };

  function launch(side = 'tab', terminal = false, showBay = false) {
    const positions = {tab:'New tab',left:'Left',right:'Right',top:'Above',bottom:'Below'};
    const pane = current(), {space,checkout} = pane.tab;
    const profile = firstPane.saved().environment;
    // Undefined follows the profile; null explicitly selects Host. A Bay is bound to its checkout.
    const pinned = space.defaultRuntime;
    const initialBay = showBay || (pinned === undefined ? profile === 'Bay' : !!pinned);
    let useBay = initialBay, selected, policy = 'once';
    let creating = false, draft = '';
    function paint() {
      const binding = side === 'tab' ? space : checkout;
      const bays = terminal && useBay ? deskTabs.environments(binding) : [];
      if (bays.length && !bays.includes(selected)) {
        selected = [pinned, pane.bay, space.lastBay].find(bay => bays.includes(bay)) || bays[0];
      }
      const canPin = binding === space;
      const defaultLabel = pinned === undefined ? 'Profile · ' + profile : pinned ? 'Space · Bay · ' + esc(pinned.name) : 'Space · Host';
      const target = side === 'tab' ? 'New tab' : `${positions[side]} of ${esc(pane.name)}`;
      const disabled = !space.host.online;
      dialog(terminal ? 'Open in terminal' : 'Open a tool', `<div id="launchTools">
        <div class="navSwitch">${Object.entries(positions).map(([key,name]) => `<button data-side="${key}" aria-pressed="${side === key}" ${key !== 'tab' && (pane.web || pane.tab.empty) ? 'disabled' : ''}>${name}</button>`).join('')}</div>
        <p>${space.host.name} / ${space.name} · ${target}</p>
        ${terminal ? `<div class="runtimeRow"><button data-group="root">← All tools</button>
          <div class="navSwitch" role="group" aria-label="Run in"><button data-runtime="host" aria-pressed="${!useBay}">${icon('Terminal')}Host</button>
          <button data-runtime="bay" aria-pressed="${useBay}">${icon('cube')}Bay</button></div></div>
          ${useBay ? `<div class="baySelect"><small>${binding.name} · ${binding.branch}</small>
            <div>${bays.map((bay,i)=>`<button data-runtime-id="${i}" aria-pressed="${!creating && selected === bay}">${icon('cube')}${esc(bay.name)}<small>${bay.stopped ? 'Stopped' : bay.stopAt != null ? 'Empty' : 'Running'}</small></button>`).join('')}
            <button data-new-bay aria-pressed="${creating}">＋ New Bay</button></div>
            ${creating ? '<input id="bayName" maxlength="34" aria-label="New Bay name" placeholder="Name your Bay" autocomplete="off" autofocus>' : ''}
            <small id="runtimeHint">${creating ? 'Create a separate workspace' : selected.stopped ? 'Start this Bay from saved files' : 'Join this Bay with a separate session'}. Isolated from the host · No inherited credentials.</small></div>` :
            `<small class="hostHint">Run directly on ${space.host.name} · ${binding.name} / ${binding.branch}</small>`}
          ${canPin ? `<div class="runtimePolicy">
            <small>Default: ${defaultLabel}</small>
            <div class="navSwitch" role="group" aria-label="Apply environment choice">
              <button data-policy="once" aria-pressed="${policy === 'once'}">Just once</button>
              <button data-policy="space" aria-pressed="${policy === 'space'}">Set for space</button>
              ${pinned !== undefined ? `<button data-policy="profile" aria-pressed="${policy === 'profile'}">Follow profile</button>` : ''}
            </div>
            ${policy !== 'once' ? `<small>${policy === 'profile' ? 'Return to the ' + profile + ' profile default' : 'Remember this selection for future terminals here'} when you open a shell or agent.</small>` : ''}
          </div>` : '<small class="hostHint">This tab kept its original checkout. Choose the environment for this split only.</small>'}
          <div class="launchChoices">${['Shell', ...harnessMarks.keys()].map(kind => `<button data-kind="${kind}" ${disabled ? 'disabled' : ''}>${mark({kind,state:kind !== 'Shell'})}${kind === 'Shell' ? 'Plain shell' : kind}</button>`).join('')}</div>` :
          `<div class="launchChoices">
          <button data-group="terminal">${icon('Terminal')}<span>Terminal<small>Shell or agent · Host or Bay</small></span>${icon('right')}</button>
          <button data-kind="Browser" ${disabled ? 'disabled' : ''}>${icon('Preview')}Browser</button></div>
          <div class="advanced"><button id="openTrail">${icon('mountain')}Trail workspace</button><button id="openHandbook">${icon('map')}Handbook</button></div>`}
        <small>${disabled ? 'Machine offline · Reconnect before launching.' : 'Local study · no commands, sandboxes or models run.'}</small></div>`, 'launcher');
      const root = $('launchTools'), input = $('bayName');
      if (input) {
        input.value = draft;
        input.oninput = () => {
          draft = input.value;
          input.setCustomValidity(!draft.trim() ? 'Give the Bay a name.' : bays.some(b=>b.name.toLowerCase()===draft.trim().toLowerCase()) ? 'Choose the existing Bay above or use another name.' : '');
        };
        input.oninput();
        input.focus();
      }
      root.onclick = e => {
        const b = e.target.closest('button');
        if (!b) return;
        if (b.dataset.side) {
          side = b.dataset.side;
          if (space !== checkout) policy = 'once';
        } else if (b.dataset.policy) {
          policy = b.dataset.policy;
          if (policy === 'profile') {
            useBay = profile === 'Bay';
            creating = false;
            selected = null;
          }
        }
        else if (b.dataset.group) terminal = b.dataset.group === 'terminal';
        else if (b.dataset.runtime) {
          useBay = b.dataset.runtime === 'bay';
          if (policy === 'profile') policy = 'once';
        }
        else if ('newBay' in b.dataset) creating = true;
        else if ('runtimeId' in b.dataset) {
          selected = bays[b.dataset.runtimeId];
          creating = false;
        } else {
          if (input && !input.reportValidity()) return;
          $('modal').close();
          if (b.id === 'openTrail') return openTrail();
          if (b.id === 'openHandbook') return openBook();
          const runtime = terminal && useBay ? (creating ? deskTabs.newBay(binding,draft.trim()) : selected) : null;
          if (terminal && canPin) {
            if (policy === 'space') space.defaultRuntime = runtime;
            if (policy === 'profile') delete space.defaultRuntime;
          }
          return create(b.dataset.kind,side,{runtime});
        }
        paint();
      };
    }
    paint();
  }
  function newSpace(variant) {
    const activeHost = current()?.tab.space.host;
    let host = machineBook.next(activeHost);
    if (host && machineBook.blocked(host)) host = null;
    const { starter, environment } = firstPane.saved();
    const terminal = starter.kind !== 'Browser' && starter.key !== 'Changes';
    const compare = variant === 'choose' || variant === 'preview';
    let editable = variant !== 'preview', inBay = environment === 'Bay';
    const choices = hosts.map((machine,i) => {
      const reason = machineBook.blocked(machine);
      return `<button type="button" data-destination="${i}" ${reason ? 'disabled' : ''}>
        ${machineBook.icon(machine)}<strong>${machine.name}</strong><span class="machineCheck">${icon('check')}</span>
        <small>${reason || (machine.local ? 'Local' : 'Remote')} · ${machine.spaces.length} ${machine.spaces.length === 1 ? 'space' : 'spaces'}</small></button>`;
    });
    dialog('New space', `<form id="spaceForm">
      ${compare ? `<div class="navSwitch creationStudy" role="group" aria-label="Compare creation designs">
        <button type="button" data-creation="choose">A · Choose here</button>
        <button type="button" data-creation="preview">B · Preview only</button>
      </div>` : ''}
      <label for="spaceName">Space name</label>
      <input id="spaceName" maxlength="42" required autofocus autocomplete="off" placeholder="Release review" aria-describedby="spaceHint">
      <span id="destinationLabel">Machine</span>
      <div role="group" aria-labelledby="destinationLabel" id="spaceMachines">${choices.join('')}</div>
      <div class="arrivalHeading"><span>First pane</span><button type="button" id="startEmpty" aria-pressed="${variant === 'empty'}"><i></i>Start empty</button></div>
      <div class="spaceArrival"><span id="arrivalMark">${icon(starter.glyph)}</span><div><strong id="arrivalName">${starter.label}</strong><small id="spaceHint" role="status"></small></div>
        <span class="startTarget" id="arrivalTarget" hidden></span></div>
      ${terminal ? `<details id="startEnvironment" ${variant === 'choose' ? 'open' : ''}>
        <summary>Environment<span class="startTarget" id="launchTarget"></span></summary>
        <div class="startOptions">
          <div class="navSwitch" role="group" aria-label="First pane environment">
            <button type="button" data-first="Host">${icon('screen')}Host</button>
            <button type="button" data-first="Bay">${icon('cube')}Bay</button>
          </div>
          <label id="startBayField">New Bay name<input id="startBay" maxlength="34" autocomplete="off" value="Dev"></label>
          <small id="environmentHint"></small>
          <button type="button" id="rememberTarget" aria-pressed="false"><i></i>Use for future terminals in this space</button>
        </div>
      </details>` : ''}
      <div class="spaceActions"><small>Study only · No files copied</small><button type="button" data-close>Cancel</button><button id="createSpace" class="primary">${icon('plus')}Create space</button></div>
    </form>`, 'spaces');
    const input = $('spaceName'), submit = $('createSpace'), hint = $('spaceHint');
    const emptyButton = $('startEmpty'), details = $('startEnvironment');
    const empty = () => emptyButton.getAttribute('aria-pressed') === 'true';
    const bayName = () => $('startBay')?.value.trim() || '';
    if (variant === 'empty') input.value = 'Scratchpad';
    function showStarter() {
      $('arrivalName').textContent = empty() ? 'Empty space' : starter.label;
      $('arrivalMark').innerHTML = icon(empty() ? 'panel' : starter.glyph);
    }
    function preview() {
      const start = !empty() && terminal;
      const bay = start && (editable ? inBay : environment === 'Bay');
      for (const b of $('spaceForm').querySelectorAll('[data-creation]')) b.setAttribute('aria-pressed', (b.dataset.creation === 'choose') === editable);
      $('arrivalTarget').hidden = !start || editable;
      if (details) {
        details.hidden = !start || !editable;
        $('startBayField').hidden = !bay;
        $('startBay').disabled = !bay || !editable;
        $('arrivalTarget').innerHTML = bay ? icon('cube') + 'Bay · Dev' : icon('screen') + 'Host';
        $('launchTarget').innerHTML = bay ? icon('cube') + 'Bay · ' + esc(bayName() || 'Name required') : icon('screen') + 'Host';
        $('environmentHint').textContent = bay ? 'Start an isolated Bay for this space. No host credentials are copied.' : 'Run directly on the selected machine.';
        for (const b of details.querySelectorAll('[data-first]')) b.setAttribute('aria-pressed', (b.dataset.first === 'Bay') === inBay);
      }
      for (const b of $('spaceMachines').children) b.setAttribute('aria-pressed', hosts[b.dataset.destination] === host);
      const name = input.value.trim();
      const key = esc(name).toLowerCase();
      const duplicate = host?.spaces.some(s => s.name.toLowerCase() === key);
      const unavailable = !host || machineBook.blocked(host);
      const reason = unavailable ? hosts.some(m => !machineBook.blocked(m)) ? 'Choose an available machine.' : 'No eligible machines. Reconnect or enable Local environment in Machines.' :
        duplicate ? `That name is already in use on ${host.name}.` : bay && editable && !bayName() ? 'Enter a name for the new Bay.' : '';
      hint.textContent = reason || (empty() ? `${host.name} · No tab, shell or Bay starts` : `${host.name} / Home · No project`);
      hint.classList.toggle('unavailable', !!reason);
      submit.disabled = !!reason || !name;
      return !submit.disabled;
    }
    $('spaceMachines').onclick = e => {
      const choice = e.target.closest('[data-destination]');
      if (!choice) return;
      host = hosts[choice.dataset.destination];
      preview();
    };
    $('spaceForm').oninput = preview;
    $('spaceForm').onclick = e => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b === emptyButton || b.id === 'rememberTarget') {
        b.setAttribute('aria-pressed', b.getAttribute('aria-pressed') !== 'true');
        if (b === emptyButton) showStarter();
      } else if (b.dataset.creation) {
        editable = b.dataset.creation === 'choose';
        if (details) details.open = editable;
      } else if (b.dataset.first) inBay = b.dataset.first === 'Bay';
      else return;
      preview();
    };
    if (empty()) showStarter();
    preview();
    $('spaceForm').onsubmit = e => {
      e.preventDefault();
      if (!preview()) return;
      $('modal').close();
      machineBook.clearTarget();
      const bay = terminal && (editable ? inBay : environment === 'Bay');
      const remember = terminal && editable && $('rememberTarget').getAttribute('aria-pressed') === 'true';
      addSpace(input.value.trim(), host, empty() ? null : starter, bay ? (editable ? bayName() : 'Dev') : null, remember);
    };
  }
  $('newSpace').onclick = () => newSpace();
  $('newTool').onclick = () => launch();
  $('splitTool').onclick = () => launch('right');
  $('customize').onclick = () => customize();
  $('allTabs').onclick = () => allTabs();
  $('findSpace').onclick = () => allTabs(true);
  document.addEventListener('keydown', e => {
    if (e.defaultPrevented || e.isComposing || document.querySelector('dialog[open]')) return;
    const key = e.key.toLowerCase();
    if (key === 'f1') openBook();
    else if (e.ctrlKey && key === 'k') allTabs(true);
    else if (e.altKey && key === 'n') newSpace();
    else if (e.altKey && key === 'o') allTabs();
    else if (e.altKey && key === 't' && !$('tabTools').hidden) launch();
    else return;
    e.preventDefault();
  });
  return { customize, apply, allTabs, launch, newSpace };
}
