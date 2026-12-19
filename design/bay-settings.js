'use strict';

// Only the design study supplies fixture observations. Configuration belongs to the target, not the viewer.
function bayWorkspace({dialog, deskTabs, hosts, current, openConsole, create}) {
  const modes = {original:'Live Mode — Original Workspace', copy:'Draft Mode — Copy Workspace'};
  const machineModes = new Map([[hosts[0],'none'], [hosts[1],'copy'], [hosts[2],'original']]);
  const labels = {none:'Not set', original:'Live', copy:'Draft', unsupported:'Older Bay', unknown:'Unreadable'};
  const rootOf = space => space.branch === '~' ? null : runLine('pwd',space).replace(/^~/,'/home/demo');
  function resolve(preference, machine) {
    if (machine === 'unknown') return {mode:null, why:'Cannot verify Bay settings. Repair access before creating a Bay.'};
    if (preference !== 'inherit') return {mode:preference, why:'Gentrix override · gentrix.toml'};
    if (machine === 'unsupported') return {mode:'original', why:'Gentrix fallback · this version has no global file mode'};
    return machine === 'none' ? {mode:'original', why:'Gentrix fallback · no Bay preference'} : {mode:machine, why:'Bay preference on this machine'};
  }
  const switcher = (label, key, choices, choice) => `<div class="navSwitch" role="group" aria-label="${label}">${Object.entries(choices).map(([id,name]) => `<button data-${key}="${id}" aria-pressed="${choice === id}">${name}</button>`).join('')}</div>`;
  function diagram(mode) {
    if (!mode) return '';
    const copy = mode === 'copy';
    return `<div class="bayDiagram ${copy ? 'copyMode' : ''}" aria-hidden="true"><span>${icon('cube')}Bay</span><i></i><span>${icon('file')}${copy ? 'Private copy' : 'Original files'}</span>${copy ? `<b>Apply →</b><span>${icon('folder')}Original</span>` : ''}</div>`;
  }
  function modeCard(mode, active) {
    const copy = mode === 'copy';
    return `<button data-file-mode="${mode}" aria-pressed="${mode === active}">${diagram(mode)}<strong>${modes[mode]}</strong><small>${copy ? 'Edit a persistent copy. Review changes before Apply.' : 'Edits and deletions change the original folder immediately.'}</small></button>`;
  }
  function advice(mode, context) {
    const experiment = context === 'experiment';
    const suggested = experiment ? 'copy' : 'original';
    return `<div class="bayAdvice">${icon('agent')}<span>${experiment ? 'Independent experiment? A Draft keeps competing edits apart.' : 'Using your host editor? Live shares its files immediately.'}</span>${mode === suggested ? '' : `<button data-suggest="${suggested}">Use ${labels[suggested]}</button>`}</div>`;
  }
  function settings(host = current()?.tab.space.host || hosts[0], back) {
    const draft = bayPreferences.read();
    let machine = machineModes.get(host), context = 'experiment';
    function paint() {
      const result = resolve(draft.mode, machine);
      dialog('Bay defaults', `<div class="baySetup" id="baySetup">
        <div class="bayRow"><strong>New Bays only</strong>${switcher('New Bay preference','pref',{inherit:'Follow Bay',original:'Live',copy:'Draft'},draft.mode)}</div>
        <small>Override the suggested file mode in Gentrix, not Bay’s permissions or existing workspaces.</small>
        <div class="bayBlock"><div class="bayRow"><strong>${host.name} · sample Bay setting</strong>${switcher('Sample machine setting','machine-mode',labels,machine)}</div>
        <div class="bayResult" role="status">${diagram(result.mode)}<strong>${modes[result.mode] || 'Review unavailable'}</strong><small>${result.why}</small></div>
        ${result.mode ? `<p>${result.mode === 'original' ? 'Edit the approved folder directly. Deletions are immediate.' : 'One persistent working copy per Bay, not per tab. Allow extra disk for copies, history and temporary files.'}</p>` : ''}</div>
        <div class="bayRow"><strong>Explain alternatives</strong>${switcher('Context suggestions','tips',{on:'On',off:'Off'},draft.suggestions?'on':'off')}</div>
        ${draft.suggestions && result.mode ? `<div class="bayRow"><small>Try a context · never switches automatically</small>${switcher('Demo context','scenario',{editor:'Shared editor',experiment:'Experiment'},context)}</div>${advice(result.mode,context)}` : ''}
        <details><summary>${icon('file')}gentrix.toml</summary><pre>[bay]\nmode = "${draft.mode}"\nsuggestions = ${draft.suggestions}</pre><small>Mode sets the initial selection, not a grant. A choice in New Bay wins for that workspace only.</small></details>
        <div class="bayFoot"><a href="handbook.html#bay-settings">Mode guide ${icon('arrow')}</a><button id="bayCancel">Cancel</button><button class="primary" id="baySave">Save defaults</button></div>
        <small>Machine choices simulate Bay on ${host.name} until reload. Saving never writes to Bay.</small></div>`, 'bay-settings');
      $('baySetup').onclick = e => {
        const b = e.target.closest('button');
        if (!b) return;
        const d = b.dataset;
        if (d.pref || d.suggest) draft.mode = d.pref || d.suggest;
        else if (d.tips) draft.suggestions = d.tips === 'on';
        else if (d.machineMode) machine = d.machineMode;
        else if (d.scenario) context = d.scenario;
        else if (b.id === 'bayCancel' || b.id === 'baySave') {
          if (b.id === 'baySave') {
            const stored = bayPreferences.save(draft);
            machineModes.set(host,machine);
            $('status').textContent = stored ? 'Bay defaults saved · machine example lasts until reload' : 'Storage unavailable · page only';
          }
          $('modal').close();
          return back?.();
        } else return;
        paint();
        $('baySetup').querySelector(d.machineMode ? '[data-machine-mode][aria-pressed=true]' : d.tips ? '[data-tips][aria-pressed=true]' : d.scenario ? '[data-scenario][aria-pressed=true]' : '[data-pref][aria-pressed=true]')?.focus();
      };
    }
    paint();
  }
  function storage(mode, copies) {
    return mode === 'copy' ? `<div class="bayCost"><strong>Extra disk required · sample estimate</strong><div class="bayMeter" aria-hidden="true"><i></i><i></i></div><small>8 GiB copy + 2 GiB staging · 10 GiB peak before history. ${copies} existing Draft${copies === 1 ? '' : 's'} here. Each new Draft adds separate state; extra tabs in one Bay do not.</small><small>Review ignored files, .env and Git metadata before copying. A copy isn’t a backup.</small></div>` : '<small>Live still needs space for the verified Beginning checkpoint and later history. Stop external writers before capture.</small>';
  }
  function enroll(space, {name = 'Dev', kind = 'Shell', back, launch, stopped = false} = {}) {
    const host = space.host;
    let preferred = bayPreferences.read();
    let result = resolve(preferred.mode,machineModes.get(host));
    const existing = deskTabs.environments(space);
    const folder = rootOf(space);
    let mode = result.mode, destination = folder, explicit = false, lowSpace = false;
    const context = existing.length || kind !== 'Shell' ? 'experiment' : 'editor';
    const taken = () => deskTabs.library(host).some(b => b.name.toLowerCase() === name.trim().toLowerCase());
    function paint() {
      const occupied = deskTabs.library(host).some(b=>b.mode === 'original' && b.root === destination);
      const error = !host.online ? 'Reconnect to verify Bay policy.' : !mode ? result.why : !destination ? 'Choose a project folder. Your home directory is never enrolled automatically.' : mode === 'original' && occupied ? 'This folder already has a Live Bay. Join it or choose Draft to work separately.' : '';
      dialog('New Bay', `<div id="bayEnroll" class="baySetup"><div class="bayRow"><span>${host.name} / ${space.name} · ${kind === 'Shell' ? 'Plain shell' : esc(kind)}</span><button data-defaults>${icon('tune')}Defaults</button></div>
        <label>Bay name<input id="bayName" maxlength="34" autocomplete="off" placeholder="Name your Bay" value="${esc(name)}"></label>
        ${folder ? `<div class="bayRow">${icon('folder')}<code>${esc(folder)}</code></div>` : `<div class="bayRow"><strong>Sample project folder</strong>${switcher('Sample project folder','root',{project:'/work/project',demo:'/work/demo'},destination?.slice(6))}</div>`}
        <div class="bayPair">${Object.keys(modes).map(key => modeCard(key,mode)).join('')}</div>
        <small class="bayWhy">${mode ? `${explicit ? 'This Bay: '+labels[mode]+' · Default: ' : ''}${labels[result.mode]} · ${result.why}` : ''}</small>
        ${mode && preferred.suggestions && !explicit ? advice(mode,context) : ''}
        ${mode ? storage(mode,deskTabs.library(host).filter(b=>b.mode==='copy' && b.root===destination).length) : ''}
        ${mode === 'copy' ? `<div class="bayRow"><small>Sample free space · before history</small>${switcher('Sample free space','capacity',{normal:'64 GiB',low:'6 GiB'},lowSpace?'low':'normal')}</div>` : ''}
        <details><summary>${icon('shield')}Process sandbox · Network off</summary><small>Study policy · no inherited logins. Verify Beginning before the first write. This mode choice changes where edits land, not the sandbox boundary.</small></details>
        <div id="bayIssue" role="status"></div><div class="bayFoot"><small>Simulation · no disk access</small><button id="bayBack">${back ? 'Back' : 'Cancel'}</button><button class="primary" id="bayConfirm">${stopped ? 'Create stopped' : 'Create & open'}</button></div></div>`, 'bay-settings');
      const input = $('bayName'), submit = $('bayConfirm');
      function validate() {
        name = input.value;
        const reason = error || (mode==='copy' && lowSpace ? 'Not enough space for this Draft. Free space or choose another folder. No mode change.' : !name.trim() ? 'Enter a Bay name.' : taken() ? 'That name is in use on this machine.' : '');
        $('bayIssue').textContent = reason;
        submit.disabled = !!reason;
        return !reason;
      }
      input.oninput = validate;
      validate();
      $('bayEnroll').onclick = e => {
        const b = e.target.closest('button');
        if (!b) return;
        const d = b.dataset;
        if ('defaults' in d) return settings(host,()=>{
          preferred = bayPreferences.read();
          result = resolve(preferred.mode,machineModes.get(host));
          if (!explicit || !result.mode) mode = result.mode;
          if (!mode) explicit = false;
          paint();
          $('modal').scrollTop = 0;
        });
        if (d.root) destination = '/work/' + d.root;
        else if (d.capacity) lowSpace = d.capacity === 'low';
        else if (d.fileMode || d.suggest) {
          if (!result.mode) return;
          mode = d.fileMode || d.suggest;
          explicit = true;
        } else if (b.id === 'bayBack') {
          $('modal').close();
          return back?.();
        } else if (b === submit && validate()) {
          const bay = deskTabs.newBay(space,name.trim(),mode,destination);
          $('modal').close();
          if (stopped) return openConsole(bay);
          return launch ? launch(bay) : create(kind,'tab',{runtime:bay});
        } else return;
        paint();
        $('bayEnroll').querySelector(d.root ? '[data-root][aria-pressed=true]' : d.capacity ? '[data-capacity][aria-pressed=true]' : '[data-file-mode][aria-pressed=true]')?.focus();
      };
    }
    paint();
    $('modal').scrollTop = 0;
  }
  return {enroll,settings,modes,diagram,storage,rootOf};
}
