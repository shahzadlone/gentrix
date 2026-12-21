'use strict';

function durationStepper(id, label, value, timer = '') {
  return `<span class="durationStepper">
    <button type="button" data-step="down" aria-label="Decrease: ${label}" aria-controls="${id}">−</button>
    <input id="${id}" type="number" inputmode="numeric" placeholder="Unlimited" required min="1" step="1" aria-label="${label}"
      ${timer ? `data-timer="${timer}" max="2147483647"` : ''} ${value === 'unlimited' ? 'disabled' : `value="${value}"`}>
    ${timer ? `<label for="${id}">sec</label>` : ''}
    <button type="button" data-step="up" aria-label="Increase: ${label}" aria-controls="${id}">+</button>
  </span>`;
}

function syncDurationStepper(input) {
  const value = input.valueAsNumber;
  input.parentElement.querySelector('[data-step="down"]').disabled = input.disabled || !input.value || value <= Number(input.min);
  input.parentElement.querySelector('[data-step="up"]').disabled = input.disabled || value >= Number(input.max);
}

function stepDuration(button) {
  const input = document.getElementById(button.getAttribute('aria-controls'));
  if (button.dataset.step === 'down') input.stepDown();
  else input.stepUp();
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

function customizeNavigation({ dialog, icon, preferences, section, sample, apply }) {
  const { choices, timers, duration, defaults, read, save, resolve } = navigationSettings;
  const saved = read();
  const draft = { ...preferences };
  const $ = id => document.getElementById(id);
  const captions = {
    mini_maps: 'Follow the active pane and split proportions as you resize.',
    detailed_maps: 'Scan larger layouts, tool icons and pane counts together.',
    nested_sub_agents: 'Follow a team. Gents has two workers. Fold the branch and Linux checks stays visible until answered.',
    inbox: 'Answer first. Linux checks and Retention policy move together. Only Linux checks has a Sub-agent badge in Needs you.',
    badges: 'See counts beside your work. Open Requests or Updates when you’re ready. No pop-ups.',
    grouped: 'Keep the badges and show one brief summary for a burst. Hover or focus to hold it open.',
  };
  const pair = '<span class="samplePair"><i></i><i></i></span>';
  const grid = '<span class="sampleGrid"><i></i><i></i><i></i></span>';
  const samples = {
    badges: `<span class="sampleAlert">${icon('inbox')}Linux checks <small>Needs you</small></span>
      <span class="sampleNotices">Requests <b>2</b> Updates <b>3</b></span>`,
    grouped: `<span class="sampleAlert burst">${icon('inbox')}<span>2 need you · 3 updates<small>Linux checks + 4 more</small></span>${icon('close')}</span>
      <span class="sampleNotices">Requests <b>2</b> Updates <b>3</b></span>`,
    mini_maps: `<span class="sampleStrip"><b>${pair}Design</b><span>${grid}Build</span></span><span class="sampleDesk">${pair}</span>`,
    detailed_maps: `<span class="sampleStrip"><b>${pair}<span>Design<small><img class="tool" src="harnesses/gents.png" alt=""><img class="tool" src="trace.svg" alt="">2 panes</small></span></b><span>${grid}<span>Build<small><img class="tool" src="trace.svg" alt="">3 panes</small></span></span></span><span class="sampleDesk">${pair}</span>`,
  };
  dialog('Customize navigation', `<div id="navSetup">
    <div class="navSwitch" role="group" aria-label="Navigation settings">
      <button data-section="tabs">${icon('side')}Tabs</button><button data-section="agents">${icon('nested_sub_agents')}Agents</button>
      <button data-section="alerts">${icon('inbox')}Alerts</button>
      <button data-section="recovery">${icon('clock')}Recovery</button>
    </div>
    <div id="navCards"></div>
    <p id="navDetail"></p>
    <details id="navFile"><summary>${icon('document')}<strong>Profile</strong><code>gentrix.toml</code><span>Import or download</span></summary>
      <p>Open a file to preview its navigation choices. Nothing else is imported. Download a new file or copy these keys into your existing [navigation] section.</p>
      <pre id="navCode"></pre>
      <div class="fileActions"><label>${icon('folder')}Open file<input id="navUpload" type="file" accept=".toml,text/plain"></label><a id="navDownload" download="gentrix.toml">${icon('download')}Download gentrix.toml</a></div>
    </details>
    <small role="status" id="navMessage"></small>
    <div class="navActions"><button id="navReset" title="Stage the built-in settings without saving">${icon('reset')}Use built-ins</button><button id="navTry" title="Apply until reload">${icon('eye')}Try now</button><button id="navSave" class="primary">${icon('save')}Save defaults</button></div>
  </div>`, 'navigation-settings');
  const root = $('navSetup');
  function update() {
    for (const button of $('navCards').querySelectorAll('[data-choice]')) button.setAttribute('aria-pressed', button.dataset.choice === draft[section]);
    $('navCode').textContent = 'schema = 1\n\n[navigation]\n' + Object.keys(defaults).map(k => `${k} = ${JSON.stringify(draft[k])}`).join('\n');
    $('navDownload').href = 'data:application/toml;charset=utf-8,' + encodeURIComponent($('navCode').textContent + '\n');
    const changed = Object.keys(defaults).filter(k => draft[k] !== saved[k]).length;
    $('navMessage').textContent = changed ? `${changed} unsaved change${changed === 1 ? '' : 's'} · Try now lasts until reload.` : 'Try now lasts until reload. Save defaults applies on this device.';
    for (const btn of root.querySelectorAll('[data-seconds]')) btn.setAttribute('aria-pressed', String(draft[btn.dataset.field]) === btn.dataset.seconds);
    for (const input of root.querySelectorAll('[data-timer]')) syncDurationStepper(input);
    const timeline = $('lifeLine');
    if (timeline) {
      const park = draft.park_seconds, bay = draft.bay_empty_seconds;
      const end = park === 'unlimited' ? 'Recover any time or end manually' : 'Sessions end after ' + duration(park);
      const stop = bay === 'unlimited' ? 'Empty Bay stays running' : 'Checkpoint & stop after ' + duration(bay) + ' empty';
      timeline.innerHTML = `<span>${icon('inbox')}Park tab</span>${icon('arrow')}<span>${end}</span>${icon('arrow')}<span>${icon('cube')}${stop}</span>`;
    }
    $('navTry').disabled = $('navSave').disabled = !!root.querySelector('input:invalid');
  }
  function show(key) {
    section = key;
    for (const tab of root.querySelectorAll('[data-section]')) tab.setAttribute('aria-pressed', tab.dataset.section === key);
    if (key === 'recovery') {
      $('navCards').innerHTML = `<div id="recoverySettings">${Object.entries(timers).map(([field, label], i) =>
        `<section><strong>${icon(i ? 'cube' : 'clock')}${label}</strong><p>${i ? 'Starts after the last job exits. A parked tab still counts. Explicit Bay policy wins.' : 'Park a tab to keep its panes running out of view. Recover it in All tabs → Parked before time runs out.'}</p>
        <div>${[600,3600,'unlimited'].map(n=>`<button data-field="${field}" data-seconds="${n}">${duration(n)}</button>`).join('')}</div>
        ${durationStepper(`timer-${i}`, `${label} in seconds`, draft[field], field)}</section>`).join('')}
        <output id="lifeLine"></output><button id="tryAurora">${icon('aim')}Try in a new sample Bay${icon('arrow')}</button></div>`;
      $('navDetail').textContent = 'Applies to newly parked tabs and new Bay runs. Unlimited means no automatic end. For a quick rehearsal enter 5 seconds in each field.';
      update();
      return;
    }
    $('navCards').innerHTML = Object.entries(choices[key]).map(([id,label]) => `<div class="navCard">
      <div class="navSample${key === 'agents' ? ' sampleAgents' : ''}" inert>${samples[id] ?? sample(id)}</div>
      <button data-choice="${id}"><strong>${label}${id === saved[key] ? '<small>Default</small>' : ''}</strong><span>${captions[id]}</span></button></div>`).join('');
    $('navDetail').textContent = {
      tabs:'Both maps follow the active pane as you resize. Focus has its own layout.',
      agents:'Same four agents, different order. Use the icons beside Agents to switch temporarily. Needs you filters either view.',
      alerts:'Either way, Review queue opens a tab in this space. Reading a request never answers it. Try now previews grouped alerts with sample activity.',
    }[key];
    update();
  }
  root.oninput = e => {
    const el = e.target;
    if (!el.dataset.timer) return;
    if (el.validity.valid) draft[el.dataset.timer] = el.valueAsNumber;
    update();
    if (!el.validity.valid) $('navMessage').textContent = 'Enter a positive whole number of seconds.';
  };
  root.onclick = e => {
    const button = e.target.closest('button');
    if (!button) return;
    if (button.dataset.step) return stepDuration(button);
    const { section: key, choice } = button.dataset;
    if (key) {
      const invalid = root.querySelector('input:invalid');
      if (invalid) return invalid.reportValidity();
      return show(key);
    }
    if (button.dataset.seconds) {
      const {field, seconds} = button.dataset;
      draft[field] = seconds === 'unlimited' ? seconds : Number(seconds);
      const el = root.querySelector(`[data-timer="${field}"]`);
      el.disabled = seconds === 'unlimited';
      el.value = el.disabled ? '' : seconds;
      return update();
    }
    if (choice) {
      draft[section] = choice;
      update();
    } else if (button.id === 'navReset') {
      Object.assign(draft, defaults);
      show(section);
      $('navMessage').textContent = 'Built-ins selected · Save defaults to keep these choices.';
    } else if (button.id === 'tryAurora') {
      const invalid = root.querySelector('input:invalid');
      if (invalid) return invalid.reportValidity();
      $('modal').close();
      apply(draft, '', true);
    } else if (button.id === 'navTry' || button.id === 'navSave') {
      const persist = button.id === 'navSave';
      const stored = persist && save(draft);
      $('modal').close();
      apply(draft, stored ? 'Navigation defaults saved on this device.' : persist ? 'Storage unavailable · session only. Download gentrix.toml to keep these choices.' : 'Trying navigation until reload · defaults unchanged.');
    }
  };
  $('navUpload').onchange = async e => {
    const file = e.target.files[0];
    if (!file) return;
    e.target.value = '';
    try {
      if (file.size > studyProfile.maxBytes) throw Error('Open a profile up to 256 KiB.');
      const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
      if (!root.isConnected || !$('modal').open) return;
      const doc = studyProfile.parse(text);
      if (!doc.schema || !doc.navigation) throw Error('Include schema = 1 and [navigation] with tabs, agents, alerts, park_seconds or bay_empty_seconds.');
      Object.assign(draft, resolve(doc.navigation, draft));
      show(Object.keys(doc.navigation).some(k => Object.hasOwn(timers,k)) ? 'recovery' : Object.keys(doc.navigation)[0]);
    } catch (error) {
      if (root.isConnected) $('navMessage').textContent = error.message;
    }
  };
  show(section);
}

// A single popover follows the active parent control, including inside a modal dialog.
(() => {
  const topics = {
    'bay-settings': ['New Bay preferences', 'Follow the target machine’s Bay setting or override the initial choice. Existing Bays never change mode here.'],
    'bay-console': ['Bay console · bay -i', 'Find a Bay, inspect its files, resume a session or review a checkpoint. Closing the console leaves your work alone.'],
    appearance: ['Customize workspace', 'Choose a palette or background independently. Navigation lets you preview and save your tab and agent views.'],
    checkout: ['Files & Changes', 'Browse the active checkout beside your work. The two buttons share one inspector. Switch between the tree and Git review without leaving the current tab.'],
    'peer-messages': ['Ask from the prompt', 'Name an existing task to reach its agent, or request separate reviews from named harnesses. Ambiguous matches need your choice. No keyboard access is shared.'],
    browsers: ['Browser preview', 'Use the arrows to visit another trail, inspect a page element or attach a measurement to Work. This local study does not browse the public web.'],
    launcher: ['New tab or Split?', 'New tab opens a tool in a separate layout. Split previews four ways to divide the active pane. Choose the highlighted position, then Browser or Terminal. Change lets you revise the position before opening.'],
    spaces: ['Spaces & machines', 'New space (Alt+N) needs a name and machine. Choose what to open inside the space. Each miniature shows the last tab and active pane.'],
    'agent-views': ['Nested sub-agents & Inbox', 'The nested view groups workers by parent. Inbox groups by status. Hover a row or Tab to it, then hold Shift and tap F to add it to Focus. No mouse hold needed.'],
    'space-tabs': ['Tabs, Projects & Focus', 'Use the tray to park a tab. Accept your default time, pick Unlimited or set a one-time duration. Recover in All tabs → Parked. × there asks to end it early.'],
    'navigation-settings': ['Choose a starting view', 'Select a card to stage it. Try now changes only this session. Save defaults remembers your views, alerts and recovery timers. Open Profile to review or download the same settings in gentrix.toml.'],
    attention: ['Review queue', 'Inspect requests and updates across machines. The queue is a tab in this space, not a second session. Open an agent to reply, then use Back to return.'],
    projects: ['Find work or gather it', 'Search across machines, then pick a project or All projects. Gather compares the online agents in that result without moving them. Opening a pane goes straight to its original.'],
    gather: ['Temporary review', 'This view never accepts input for an agent. Presets replace the selection across projects. Choose toggles individuals. Release returns to your desk; Add to Focus keeps the selection.'],
    focus: ['One agent, one editor', 'New links are read-only. Edit here moves control only when safe. Exit keeps the set and its editors. Clear returns control and restores hidden originals. Drafts stay with the editor.'],
    arrange: ['Arrange a pane', 'Pick a neighbor, then a side or Swap. Rotate turns the layout. Drag a divider or use its arrow keys. Double-click centers the split. Escape cancels a drag.'],
    machines: ['Machine routes', 'Map and List show the same machines. The local switch affects new work only. Connection changes here are examples, not real connections.'],
  };
  const answers = {
    'bay-settings': ['Which setting wins?', 'For a new Bay: your explicit choice, then a Gentrix override, then the target machine’s Bay preference. Live is preselected only when no preference exists. Unreadable settings need repair.', 'What changes?', 'Live edits the original immediately. Draft adds a persistent copy and history. Suggestions never switch modes for you. Save defaults changes Gentrix only; the machine example lasts until reload.'],
    'bay-console': ['Is this a second registry?', 'No. This study uses sample Bays. In production, the selected machine’s Bay installation owns its inventory, policy and sessions.', 'What can I try?', 'Select a Bay, then use Sessions, Changes, History or More. Use / to find a Bay and ? for shortcuts. Operations here affect page examples only.'],
    appearance: ['Does a theme reset my background?', 'No. The same animation takes the new colors immediately. Your system’s reduced-motion setting takes precedence.', 'Choose a default', 'Open Navigation to try Mini maps or Detailed maps and switch between Nested sub-agents and Inbox. Save defaults to keep them on this device.'],
    checkout: ['Where is this file?', 'Files follows the current space. Expand a directory and select a file to preview it. Keep preserves the preview while you explore other files.', 'Review changes', 'Switch to Changes and inspect the staged and unstaged groups separately. Review what you intend to commit. These examples never change your disk.'],
    'peer-messages': ['Can two independent agents talk?', 'Try “Ask Index rebuild on Studio to check the cold run” from Gents. Use an existing task name, not a new delegate. Ambiguous names need clarification.', 'Follow delivery', 'A draft can hold delivery. Follow the receipt to the recipient and reply in the same composer. To start new reviewers, ask “Review the trail hero with Codex, Pi, Claude Code and OMP.” These are local examples.'],
    browsers: ['How do I review a browser?', 'Open Browser controls to navigate the trail sample. Choose Inspect and select an element, or use Agent to try a bounded walkthrough.', 'Bring evidence back', 'Attach your finding to Work. A documentation link opens its own browser tab; Return leaves it open. Use the tab tray to park it.'],
    launcher: ['Where will the terminal run?', 'Host runs directly on this machine. Bay starts or joins an isolated workspace for this checkout. Set for space saves the target when you launch. A check marks the space default on later tabs and splits. Choose another target for Just once. Expand Space default → Use profile default to remove the override on launch. A Bay profile does not pin a particular Bay. Existing panes never move.', 'Shell or harness?', 'Choose Plain shell, OMP or another harness from the same list. A Bay badge stays on the pane, including after Ctrl+C. Joining shares files, not a shell. Nothing runs on your machine in this study.'],
    'spaces': [
      'Where will I land?',
      'A space remembers its last tab. The filled rectangle shows the active pane. A folder with zero open tabs is still a space. By default, creating a space starts nothing. Choose Terminal, Browser, Files or More tools there. To skip the launcher, choose a tool under Workspace → New spaces.',
      'Where will a new space open?',
      'Choose New space or Alt+N. Check the machine before creating. Machines → Next space can preselect it once. Remote spaces start in that machine’s home folder, without copying the current checkout. A task describes work inside a space, not the space itself.',
    ],
    'agent-views': [
      'Who is waiting for me?',
      'The nested view keeps workers under their parent. Hiding routine work never hides a question. Inbox sorts those same sessions by status, with requests first.',
      'Follow the same agent',
      'Find Linux checks under Sidebar navigation. Switch to Inbox: the Sub-agent badge marks a child. Hover or focus it to see Gents and its task. Retention policy is an independent agent. Hover or focus a row for its exact home; click to jump there.',
    ],
    'space-tabs': [
      'What does the filled cell mean?',
      'Mini maps and Detailed maps both show the real layout and the last active pane. Detailed maps also show tool icons and pane counts. Switch styles at Customize navigation → Tabs.',
      'What stays running?',
      'Only tabs park. Unlimited is like detaching from a terminal session: work continues without a parking deadline. Timed parking adds automatic termination. Your choice applies once; change the default under Customize navigation → Recovery. Recover via All tabs → Parked. × there asks to end the tab. × inside a split removes just that pane. Browser views alone do not keep a Bay running.',
    ],
    attention: [
      'Does reading resolve a request?',
      'No. Read all clears unread indicators for the visible results. Requests counts outstanding decisions, including ones you’ve read. Snooze hides a count for one minute, not the original question.',
      'How do I control interruptions?',
      'Choose Customize navigation → Alerts. Quiet badges never show pop-ups. Grouped alerts show one brief summary. Dismiss the summary without dismissing the work.',
    ],
    'navigation-settings': [
      'When does my choice take effect?',
      'Pick Tabs, Agents and Alerts separately. The accent outline marks your draft. Default identifies the saved choice. Use built-ins stages Mini maps, Nested sub-agents, Quiet badges and both 10-minute timers; close without saving to discard your changes.',
      'Try it before saving',
      'Try now lasts until reload. Save defaults stores navigation and recovery on this device. Open a profile to review those keys only. Existing deadlines do not change. Download gentrix.toml to carry the settings to a different machine.',
    ],
    'projects': [
      'How do I compare work without moving it?',
      'Search for ci/linux to find the matching checkout, then filter to Needs you. Selecting a pane jumps to its home. Gather instead opens the online agents from those results side by side.',
      'Return to all work',
      'Clear the search and choose All projects. Unassigned work stays visible as No project. Escape clears a query before it closes Projects.',
    ],
    'gather': [
      'Does Gather move sessions?',
      'No. Gather is a temporary read-only comparison. Choose adds or removes individual agents. A preset replaces the selection. Go to original opens the actual pane.',
      'Finish the review',
      'Release or Escape returns to the desk with your draft intact. Add to Focus keeps the selection as links, not duplicate runs.',
    ],
    'focus': [
      'Who has the keyboard?',
      'New Focus views are read-only. Edit here takes control only from a clean editor. A draft blocks handoff; finish or erase it at the current editor. Hide original leaves a return card without starting a timer.',
      'Exit or clear?',
      'Exit keeps the set and control. Clear returns control, restores hidden originals and removes the links. Neither stops work. Hover the agent or Tab to its row, then hold Shift and tap F. Leave any text field first.',
    ],
    'arrange': [
      'Move a pane or swap two?',
      'Select a neighbor and a side to nest the pane there. Swap trades positions. Rotate turns the layout. Or hold the header and drag to an edge or center.',
      'Adjust the proportions',
      'Drag a seam or focus it and use the arrow keys. Double-click centers it. Escape rolls back a drag. Moving a view never grants control of the session.',
    ],
    'machines': [
      'What changes when a route changes?',
      'List and Map show the same hosts. Search by checkout or machine to inspect how you reach it. The local switch excludes this computer from new work without stopping existing sessions.',
      'Try an outage',
      'Disable local launches and disconnect both remote hosts. No eligible target remains. Restore a route before choosing a destination. This is a connectivity simulation.',
    ],
  };
  const card = document.getElementById('navHint');
  const faq = document.getElementById('navFAQ');
  function explain(button) {
    const id = button.dataset.guide;
    const [question, answer, heading, example] = answers[id];
    const url = 'handbook.html#' + ({checkout: 'files', launcher: 'panes'}[id] || id);
    button.focus({ preventScroll: true });
    hide();
    faq.innerHTML = `<div class="faqBar">FAQ · ${topics[id][0]}<button autofocus aria-label="Close FAQ">×</button></div>
      <div class="faqBody"><h2 id="faqTitle">${question}</h2><p>${answer}</p><h3>${heading}</h3><p>${example}</p></div>
      <div class="faqLinks"><a href="${url}">Read documentation →</a><a href="${url}" data-external target="_blank" rel="noopener noreferrer">Open externally ↗</a></div>`;
    faq.querySelector('button').onclick = () => faq.close();
    faq.showModal();
  }
  let anchor, timer;
  function hide() {
    clearTimeout(timer);
    if (card.matches(':popover-open')) card.hidePopover();
    anchor?.setAttribute('aria-expanded', 'false');
    anchor = null;
  }
  function show(button) {
    clearTimeout(timer);
    if (button === anchor) return;
    hide();
    anchor = button;
    const id = button.dataset.guide;
    const [title, text] = topics[id];
    button.setAttribute('aria-expanded', 'true');
    button.after(card);
    card.innerHTML = `<button type="button"><strong>${title}</strong><span>${text}</span><b>Open FAQ →</b></button>`;
    card.showPopover({ source: button });
    const rect = button.getBoundingClientRect();
    const above = rect.bottom + card.offsetHeight > innerHeight && rect.top > innerHeight - rect.bottom;
    card.style.left = Math.max(6, Math.min(innerWidth - card.offsetWidth - 6, rect.left - 24)) + 'px';
    card.style.top = Math.max(0, above ? rect.top - card.offsetHeight : rect.bottom) + 'px';
  }
  function enter(e) {
    const button = e.target.closest('[data-guide]');
    if (button) show(button);
    else if (card.contains(e.target)) clearTimeout(timer);
  }
  function leave(e) {
    if (!anchor || !(anchor.contains(e.target) || card.contains(e.target))) return;
    if (anchor.contains(e.relatedTarget) || card.contains(e.relatedTarget)) return;
    clearTimeout(timer);
    timer = setTimeout(hide, 350);
  }
  document.addEventListener('pointerover', e => { if (e.pointerType !== 'touch') enter(e); });
  document.addEventListener('focusin', e => { if (e.target.matches(':focus-visible')) enter(e); });
  document.addEventListener('click', e => {
    const button = card.contains(e.target) ? anchor : e.target.closest('[data-guide]');
    if (button) explain(button);
    else hide();
  });
  document.addEventListener('pointerout', leave);
  document.addEventListener('focusout', leave);
  document.addEventListener('keydown', e => {
    if (!anchor || e.key !== 'Escape') return;
    e.preventDefault();
    e.stopPropagation();
    if (card.contains(document.activeElement)) anchor.focus({ preventScroll: true });
    hide();
  }, true);
  document.addEventListener('close', hide, true);
  document.addEventListener('scroll', e => { if (e.target !== card) hide(); }, true);
  window.addEventListener('resize', hide);
})();
