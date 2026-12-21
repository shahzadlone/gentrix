'use strict';

function workspaceFlow({ dialog, settings, create, visit, current, hosts, mark, map, addSpace, openTrail, openBook, deskTabs, bayUI, openConsole, walkthrough }) {
  const root = document.documentElement;
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const { storage, preferences } = deskTheme;
  function apply(fields = preferences()) {
    const [,, movement, finish, density,,, effect, intensity, speed] = fields;
    const colors = deskTheme.apply(fields);
    root.dataset.motion = motion.matches ? 'Still' : movement || 'Expressive';
    root.dataset.finish = finish || 'Outline';
    root.dataset.density = density || 'Roomy';
    root.style.setProperty('--scene-intensity', (Number(intensity) || 100)/100);
    ambience.show(Object.hasOwn(ambience.styles, effect) ? effect : 'Matrix', colors, root.dataset.motion, Number(speed) || 100);
  }
  motion.onchange = () => apply();
  deskTheme.watch(apply);

  function customize(section = 'Themes') {
    const fields = preferences();
    const options = section === 'Themes' ? Object.keys(palettes) : Object.keys(ambience.styles);
    dialog('Customize workspace', `<div id="flowSettings">
      ${comparing ? '' : `<button id="startWalkthrough">${icon('map')}Guided setup ${icon('right')}</button>`}
      <div class="navSwitch">
      ${['Themes','Background','Navigation','Bay'].map(name => `<button data-page="${name}" aria-pressed="${name === section}">${name}</button>`).join('')}</div>
      <p>${section === 'Themes' ? 'Change the palette without changing your background.' : 'Preview motion in the current palette. Reduced motion takes priority.'}</p>
      <div id="flowOptions">${options.map(key => {
        const tone = palettes[key];
        return `<button data-look="${key}">${tone ? `<span class="swatches">${['base','panel','accent','secondary'].map(k=>`<i style="background:${tone[k]}"></i>`).join('')}</span>${tone.label}` : key === 'Off' ? '<span class="swatches"></span>Off' : `<canvas data-scene="${key}" width="180" height="82"></canvas>${key}`}</button>`;
      }).join('')}</div><div class="advanced"><a href="studio.html#/appearance/Workspace">Startup &amp; layouts →</a><a href="bindings.html">Import shortcuts →</a><a href="studio.html#/appearance/Panels">Panels &amp; motion →</a></div></div>`, 'appearance');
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
      if (btn.id === 'startWalkthrough') { $('modal').close(); return walkthrough(); }
      if (btn.dataset.page === 'Bay') return bayUI.settings(undefined,()=>customize(section));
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

  const usesBay = (space, profile) => space.defaultRuntime === undefined ? profile === 'Bay' : !!space.defaultRuntime;
  function split(side) {
    const pane = current();
    if (pane.bay || usesBay(pane.tab.space, firstPane.saved().environment)) return launch(side,true);
    create('Shell',side,{runtime:null});
  }
  function launch(side = 'tab', terminal = false, showBay = false) {
    const positions = {left:'Left',right:'Right',top:'Above',bottom:'Below'};
    const pane = current(), {space,checkout} = pane.tab;
    const newTab = side === 'tab';
    const layout = newTab ? '' : map(pane);
    function chooseSide() {
      dialog('Split pane', `<div id="launchTools">
        <p>${space.host.name} / ${space.name} / ${esc(pane.tab.name)}</p>
        <strong>Where should the new pane go?</strong>
        <div class="splitChoices" role="group" aria-label="Split ${esc(pane.name)}">
          ${Object.entries(positions).map(([key,label])=>`<button data-side="${key}">${layout}${label}</button>`).join('')}
        </div>
        <small class="splitLegend">New pane · Splitting ${esc(pane.name)} only</small>
      </div>`, 'launcher');
      $('launchTools').onclick = e => {
        const choice = e.target.closest('[data-side]');
        if (!choice) return;
        side = choice.dataset.side;
        paint();
      };
    }
    const profile = firstPane.saved().environment;
    // Undefined follows the profile; null explicitly selects Host. A Bay is bound to its checkout.
    const pinned = space.defaultRuntime;
    let useBay = showBay || usesBay(space,profile);
    let selected, policy, creating = false;
    const savedLabel = pinned === undefined ? profile : pinned ? `Bay · ${esc(pinned.name)}` : 'Host';
    function policyControls(matchesSpace) {
      if (policy === 'profile') return `<small>On launch, remove the space default and use ${profile === 'Bay' ? 'Bay without pinning a name' : 'Host'}.</small><button data-policy="undo">Undo</button>`;
      if (matchesSpace) return `<details>
        <summary>${icon('check')}Space default · ${savedLabel}</summary>
        <div><small>${profile === 'Bay' ? 'Your profile selects Bay, not a specific Bay.' : 'Your profile opens terminals directly on the host.'} Resetting affects future launches, not running sessions.</small>
        <button data-policy="profile">Use profile default · ${profile}</button></div>
      </details>`;
      if (pinned === undefined && useBay === (profile === 'Bay')) {
        return policy === 'space'
          ? `<small>Save ${useBay ? 'this Bay' : 'Host'} as the space default on launch</small><button data-policy="once">Undo</button>`
          : `<small>Profile default · ${profile}</small><button data-policy="space">Set for space</button>`;
      }
      return `<small>${pinned === undefined ? 'Profile' : 'Space'} default · ${savedLabel}</small>
        <div class="navSwitch" role="group" aria-label="Apply environment choice">
          <button data-policy="once" aria-pressed="${policy !== 'space'}">Just once</button>
          <button data-policy="space" aria-pressed="${policy === 'space'}">Set for space</button>
        </div>
        ${policy === 'space' ? '<small>Opening a shell or agent saves this choice for future tabs and splits.</small>' : ''}`;
    }
    function paint() {
      const binding = newTab ? space : checkout;
      const bays = terminal && useBay ? deskTabs.environments(binding) : [];
      const needsName = creating || !bays.length;
      if (bays.length && !bays.includes(selected)) {
        selected = [pinned, pane.bay, space.lastBay].find(bay => bays.includes(bay)) || bays[0];
      }
      const canPin = binding === space;
      const matchesSpace = useBay ? !needsName && selected === pinned : pinned === null;
      const placement = pane.tab.empty ? 'First tab' : newTab ? 'New tab' : 'Open in new pane';
      const disabled = !space.host.online;
      dialog(terminal ? `${placement} · Terminal` : placement, `<div id="launchTools">
        ${newTab ? `<p>${space.host.name} / ${space.name}</p>` :
          `<button class="splitDestination" data-side="${side}" title="Change split direction">${layout}
            <span>${positions[side]}${side==='left' || side==='right' ? ' of' : ''} ${esc(pane.name)}<small>${space.host.name} / ${space.name} / ${esc(pane.tab.name)}</small></span>
            Change ${icon('right')}</button>`}
        ${terminal ? `<div class="runtimeRow"><button data-group="root">← All tools</button>
          <div class="navSwitch" role="group" aria-label="Run in"><button data-runtime="host" aria-pressed="${!useBay}">${icon('Terminal')}Host</button>
          <button data-runtime="bay" aria-pressed="${useBay}">${icon('cube')}Bay</button></div></div>
          ${useBay ? `<div class="baySelect"><small>${binding.name} · ${binding.branch}</small>
            <div>${bays.map((bay,i)=>`<button data-runtime-id="${i}" aria-pressed="${!creating && selected === bay}">${icon('cube')}${esc(bay.name)}<small>${bay.stopped ? 'Stopped' : bay.stopAt != null ? 'Empty' : 'Running'}</small></button>`).join('')}
            ${bays.length ? `<button data-new-bay aria-pressed="${creating}">${icon('plus')}New Bay</button>` : '<strong>New Bay</strong>'}</div>
            <small id="runtimeHint">${needsName ? 'Choose a shell or agent, then review the folder and file mode.' : `${bayUI.modes[selected.mode]} · ${selected.stopped ? 'Start from saved files' : 'Separate session, shared files'}.`}</small>
            <button data-library>${icon('cube')}Bay console <code>bay -i</code>${icon('arrow')}</button></div>` :
            `<small class="hostHint">Run directly on ${space.host.name} · ${binding.name} / ${binding.branch}</small>`}
          ${canPin ? `<div class="runtimePolicy">${policyControls(matchesSpace)}</div>` :
            '<small class="hostHint">This tab kept its original checkout. Choose the environment for this split only.</small>'}
          <div class="launchChoices">${['Shell', ...harnessMarks.keys()].map(kind => `<button data-kind="${kind}" ${disabled ? 'disabled' : ''}>${mark({kind,state:kind !== 'Shell'})}${kind === 'Shell' ? 'Plain shell' : kind}</button>`).join('')}</div>` :
          `<div class="launchChoices">
          <button data-group="terminal">${icon('Terminal')}<span>Terminal<small>Shell or agent · Host or Bay</small></span>${icon('right')}</button>
          <button data-kind="Browser" ${disabled ? 'disabled' : ''}>${icon('Preview')}Browser</button></div>
          ${newTab ? `<div class="advanced"><button data-library>${icon('cube')}Bay console</button><button id="openTrail">${icon('mountain')}Trail workspace</button><button id="openHandbook">${icon('map')}Handbook</button></div>` : ''}`}
        <small>${disabled ? 'Machine offline · Reconnect before launching.' : 'Local study · no commands, sandboxes or models run.'}</small></div>`, 'launcher');
      const root = $('launchTools');
      root.onclick = e => {
        const b = e.target.closest('button');
        if (!b) return;
        if (b.dataset.side) return chooseSide();
        if (b.dataset.policy) {
          policy = b.dataset.policy;
          if (policy === 'profile' || policy === 'undo') {
            useBay = policy === 'profile' ? profile === 'Bay' : !!pinned;
            creating = false;
            selected = null;
            if (policy === 'undo') policy = undefined;
          }
        } else if (b.dataset.group) terminal = b.dataset.group === 'terminal';
        else if (b.dataset.runtime || 'newBay' in b.dataset || 'runtimeId' in b.dataset) {
          // Consent is specific to the selected environment, never the next one tried.
          if (b.dataset.runtime) {
            if (useBay === (b.dataset.runtime === 'bay')) return;
            useBay = b.dataset.runtime === 'bay';
          } else if ('newBay' in b.dataset) {
            if (creating) return;
            creating = true;
          } else {
            if (!creating && selected === bays[b.dataset.runtimeId]) return;
            selected = bays[b.dataset.runtimeId];
            creating = false;
          }
          policy = undefined;
        } else {
          $('modal').close();
          if ('library' in b.dataset) return openConsole(useBay && !needsName ? selected : null);
          if (b.id === 'openTrail') return openTrail();
          if (b.id === 'openHandbook') return openBook();
          const kind = b.dataset.kind;
          function launchTool(runtime) {
            if (terminal && canPin) {
              if (policy === 'space') space.defaultRuntime = runtime;
              if (policy === 'profile') delete space.defaultRuntime;
            }
            return create(kind,side,{runtime});
          }
          if (terminal && useBay && needsName) return bayUI.enroll(binding,{kind, name:bays.length ? '' : 'Dev', back:paint, launch:launchTool});
          return launchTool(terminal && useBay ? selected : null);
        }
        paint();
      };
    }
    if (side === 'split') chooseSide();
    else paint();
  }
  function newSpace() {
    const activeHost = current()?.tab.space.host;
    let host = machineBook.next(activeHost);
    if (host && machineBook.blocked(host)) host = null;
    const choices = hosts.map((machine,i) => {
      const reason = machineBook.blocked(machine);
      return `<button type="button" data-destination="${i}" ${reason ? 'disabled' : ''}>
        ${machineBook.icon(machine)}<strong>${machine.name}</strong><span class="machineCheck">${icon('check')}</span>
        <small>${reason || (machine.local ? 'Local' : 'Remote')} · ${machine.spaces.length} ${machine.spaces.length === 1 ? 'space' : 'spaces'}</small></button>`;
    });
    dialog('New space', `<form id="spaceForm">
      <label for="spaceName">Space name</label>
      <input id="spaceName" maxlength="42" required autofocus autocomplete="off" placeholder="Release review" aria-describedby="spaceHint">
      ${hosts.length > 1 ? `<span id="destinationLabel">Machine</span>
      <div role="group" aria-labelledby="destinationLabel" id="spaceMachines">${choices.join('')}</div>` : ''}
      <small id="spaceHint" role="status"></small>
      <div class="spaceActions"><small>Study only · No files copied</small><button type="button" data-close>Cancel</button><button id="createSpace" class="primary">${icon('plus')}Create space</button></div>
    </form>`, 'spaces');
    const input = $('spaceName'), submit = $('createSpace'), hint = $('spaceHint');
    const machines = $('spaceMachines');
    function preview() {
      for (const b of machines?.children || []) b.setAttribute('aria-pressed', hosts[b.dataset.destination] === host);
      const name = input.value.trim();
      const key = esc(name).toLowerCase();
      const duplicate = host?.spaces.some(s => s.name.toLowerCase() === key);
      const unavailable = !host || machineBook.blocked(host);
      const reason = unavailable ? hosts.some(m => !machineBook.blocked(m)) ? 'Choose an available machine.' : 'No eligible machines. Reconnect or enable Local environment in Machines.' :
        duplicate ? `That name is already in use on ${host.name}.` : '';
      hint.textContent = reason || (hosts.length === 1 ? host.name : '');
      hint.hidden = !hint.textContent;
      hint.classList.toggle('unavailable', !!reason);
      submit.disabled = !!reason || !name;
      return !submit.disabled;
    }
    if (machines) machines.onclick = e => {
      const choice = e.target.closest('[data-destination]');
      if (!choice) return;
      host = hosts[choice.dataset.destination];
      preview();
    };
    input.oninput = preview;
    preview();
    $('spaceForm').onsubmit = e => {
      e.preventDefault();
      if (!preview()) return;
      $('modal').close();
      machineBook.clearTarget();
      addSpace(input.value.trim(), host);
    };
  }
  $('newSpace').onclick = newSpace;
  $('newTool').onclick = () => launch();
  $('splitTool').onclick = () => launch('split');
  $('customize').onclick = () => customize();
  $('allTabs').onclick = () => allTabs();
  const comparing = new URLSearchParams(location.search).has('review');
  if (comparing) $('findSpace').onclick = () => allTabs(true);
  document.addEventListener('keydown', e => {
    if (e.defaultPrevented || e.isComposing || document.querySelector('dialog[open]')) return;
    const key = e.key.toLowerCase();
    if (key === 'f1') openBook();
    else if (comparing && e.ctrlKey && key === 'k') allTabs(true);
    else if (e.altKey && key === 'n') newSpace();
    else if (e.altKey && key === 'o') allTabs();
    else if (e.altKey && key === 't' && !$('tabTools').hidden) launch();
    else return;
    e.preventDefault();
  });
  return { customize, apply, allTabs, launch, split, newSpace };
}
