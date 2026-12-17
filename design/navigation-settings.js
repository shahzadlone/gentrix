'use strict';

function customizeNavigation({ dialog, icon, preferences, section, sample, apply }) {
  const { choices, defaults, read, save, resolve } = navigationSettings;
  const saved = read();
  const draft = { ...preferences };
  const $ = id => document.getElementById(id);
  const captions = {
    splits: 'Follow the active pane and split proportions as you resize.',
    gallery: 'Scan larger layouts, tool icons and pane counts together.',
    delegates: 'Follow a team. Gents has two workers. Fold the branch and Linux checks stays visible until answered.',
    inbox: 'Answer first. Linux checks and Retention policy move together. Only Linux checks has a Sub-agent badge in Needs you.',
  };
  const pair = '<span class="samplePair"><i></i><i></i></span>';
  const grid = '<span class="sampleGrid"><i></i><i></i><i></i></span>';
  const samples = {
    splits: `<span class="sampleStrip"><b>${pair}Design</b><span>${grid}Build</span></span><span class="sampleDesk">${pair}</span>`,
    gallery: `<span class="sampleStrip"><b>${pair}<span>Design<small><img class="tool" src="harnesses/gents.png" alt=""><img class="tool" src="trace.svg" alt="">2 panes</small></span></b><span>${grid}<span>Build<small><img class="tool" src="trace.svg" alt="">3 panes</small></span></span></span><span class="sampleDesk">${pair}</span>`,
  };
  dialog('Customize navigation', `<div id="navSetup">
    <div class="navSwitch" role="group" aria-label="Navigation settings">
      <button data-section="tabs">${icon('side')}Tabs</button><button data-section="agents">${icon('delegates')}Agents</button>
    </div>
    <div id="navCards"></div>
    <p id="navDetail"></p>
    <details id="navFile"><summary>Profile · gentrix.toml</summary>
      <p>Open a file to preview its navigation choices. Nothing else is imported. Download a new file or copy these keys into your existing [navigation] section.</p>
      <pre id="navCode"></pre>
      <div class="fileActions"><label>Open file<input id="navUpload" type="file" accept=".toml,text/plain"></label><a id="navDownload" download="gentrix.toml">Download gentrix.toml</a></div>
    </details>
    <small role="status" id="navMessage"></small>
    <div class="navActions"><button id="navReset">Use built-ins</button><button id="navTry">Try now</button><button id="navSave">Save defaults</button></div>
  </div>`, 'navigation-settings');
  const root = $('navSetup');
  function update() {
    for (const button of $('navCards').querySelectorAll('[data-choice]')) button.setAttribute('aria-pressed', button.dataset.choice === draft[section]);
    $('navCode').textContent = `schema = 1\n\n[navigation]\ntabs = "${draft.tabs}"\nagents = "${draft.agents}"`;
    $('navDownload').href = 'data:application/toml;charset=utf-8,' + encodeURIComponent($('navCode').textContent + '\n');
    $('navMessage').textContent = `Selection: ${choices.tabs[draft.tabs]} · ${choices.agents[draft.agents]}. Try now lasts until reload.`;
  }
  function show(key) {
    section = key;
    for (const tab of root.querySelectorAll('[data-section]')) tab.setAttribute('aria-pressed', tab.dataset.section === key);
    $('navCards').innerHTML = Object.entries(choices[key]).map(([id,label]) => `<div class="navCard">
      <div class="navSample${key === 'agents' ? ' sampleAgents' : ''}" inert>${samples[id] ?? sample(id)}</div>
      <button data-choice="${id}"><strong>${label}${id === saved[key] ? '<small>Default</small>' : ''}</strong><span>${captions[id]}</span></button></div>`).join('');
    $('navDetail').textContent = key === 'tabs' ? 'Both maps follow the active pane as you resize. Focus has its own layout.' : 'Same four agents, different order. Use the icons beside Agents to switch temporarily. Needs you filters either view.';
    update();
  }
  root.onclick = e => {
    const button = e.target.closest('button');
    if (!button) return;
    const { section: key, choice } = button.dataset;
    if (key) return show(key);
    if (choice) {
      draft[section] = choice;
      update();
    } else if (button.id === 'navReset') {
      Object.assign(draft, defaults);
      update();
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
      if (!doc.schema || !doc.navigation) throw Error('Include schema = 1 and [navigation] with tabs or agents.');
      Object.assign(draft, resolve(doc.navigation, draft));
      show(Object.keys(doc.navigation)[0]);
    } catch (error) {
      if (root.isConnected) $('navMessage').textContent = error.message;
    }
  };
  show(section);
}

// A single popover follows the active parent control, including inside a modal dialog.
(() => {
  const topics = {
    appearance: ['Customize workspace', 'Choose a palette or background independently. Navigation lets you preview and save your tab and agent views.'],
    checkout: ['Files & Changes', 'Browse the active checkout beside your work. The two buttons share one inspector. Switch between the tree and Git review without leaving the current tab.'],
    'peer-messages': ['Message another agent', 'Pick an existing session. Queue a note, or steer a supported turn. Sending a message does not give anyone keyboard access.'],
    browsers: ['Browser preview', 'Use the arrows to visit another trail, inspect a page element or attach a measurement to Work. This local study does not browse the public web.'],
    launcher: ['Open a tool', 'Choose a new tab or place a split beside the active pane. Terminal includes a plain shell and installed harness examples.'],
    spaces: ['Spaces & machines', 'Each miniature shows that space’s last tab and pane. Pick a space to resume it. Fold a machine without stopping work, or open Machines to inspect its route.'],
    'agent-views': ['Nested sub-agents & Inbox', 'The nested view groups workers by parent. Inbox groups by status. Hover a row or Tab to it, then hold Shift and tap F to add it to Focus. No mouse hold needed.'],
    'space-tabs': ['Tabs, Projects & Focus', '× parks the entire layout. Undo or open Parked to bring it back. Drag a tab to a space to preview a move. Drag a pane header to rearrange splits.'],
    'navigation-settings': ['Choose a starting view', 'Select a card to stage it. Try now changes only this session. Save defaults remembers both choices. Open Profile to review or download the same choices in gentrix.toml.'],
    projects: ['Find work or gather it', 'Search across machines, then pick a project or All projects. Gather compares the online agents in that result without moving them. Opening a pane goes straight to its original.'],
    gather: ['Temporary review', 'This view never accepts input for an agent. Presets replace the selection across projects. Choose toggles individuals. Release returns to your desk; Add to Focus keeps the selection.'],
    focus: ['One agent, one editor', 'New links are read-only. Edit here moves control only when safe. Exit keeps the set and its editors. Clear returns control and restores parked originals. Drafts stay with the editor.'],
    arrange: ['Arrange a pane', 'Pick a neighbor, then a side or Swap. Rotate turns the layout. Drag a divider or use its arrow keys. Double-click centers the split. Escape cancels a drag.'],
    machines: ['Machine routes', 'Map and List show the same machines. The local switch affects new work only. Connection changes here are examples, not real connections.'],
  };
  const answers = {
    appearance: ['Does a theme reset my background?', 'No. The same animation takes the new colors immediately. Your system’s reduced-motion setting takes precedence.', 'Choose a default', 'Open Navigation to try Mini maps or Detailed maps and switch between Nested sub-agents and Inbox. Save defaults to keep them on this device.'],
    checkout: ['Where is this file?', 'Files follows the current space. Expand a directory and select a file to preview it. Keep preserves the preview while you explore other files.', 'Review changes', 'Switch to Changes and inspect the staged and unstaged groups separately. Review what you intend to commit. These examples never change your disk.'],
    'peer-messages': ['Can two independent agents talk?', 'Choose another live session by task and machine. A message is not a new delegate, a shell command or permission to take over.', 'Follow delivery', 'Queue for later or explicitly steer a supported turn. A draft can hold delivery. Expand the attributed message at the recipient and reply to the original sender. This study uses local examples.'],
    browsers: ['How do I review a browser?', 'Open Browser controls to navigate the trail sample. Choose Inspect and select an element, or use Agent to try a bounded walkthrough.', 'Bring evidence back', 'Attach your finding to Work. A documentation link opens its own browser tab; Return leaves it open. Close removes only that tab.'],
    launcher: ['New tab or split?', 'A tab gives the tool its own layout. A split keeps the active pane visible beside it. Place first, then choose a tool.', 'Find it again', 'Use All tabs to jump to the exact running pane. Hold a pane header to rearrange it. This study never launches programs on your machine.'],
    'spaces': [
      'Where will I land?',
      'A space remembers its last tab. The filled rectangle marks the pane that will receive focus. Drag a divider to see the miniature change with the actual split.',
      'Try this',
      'Open Checks on Studio, select the smaller pane, then visit Laptop and come back. Folding Studio hides the rows, not the sessions.',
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
      'Closing a view keeps its drafts and sessions on the shelf. Restore from Parked, All tabs or the agent row. The study retains work until reload. Moving a tab on the same host changes its location, not its checkout. Use Focus across hosts; Machines → Bay handoff shows a separate cold transfer.',
    ],
    'navigation-settings': [
      'When does my choice take effect?',
      'Pick Tabs and Agents separately. The green outline marks your draft. Default identifies the saved choice. Use built-ins stages Mini maps and Nested sub-agents; close without saving to discard your changes.',
      'Try it before saving',
      'Try now lasts until reload. Save defaults stores both on this device. Profile → Open file previews the navigation keys only. Download gentrix.toml to carry the pair to a different machine.',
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
      'New Focus views are read-only. Edit here takes control only from a clean editor. A draft blocks handoff; finish or erase it at the current editor. Closing the original while Focus has control offers to park it.',
      'Exit or clear?',
      'Exit keeps the set and control. Clear returns control, restores parked originals and removes the links. Neither stops work. Hover the agent or Tab to its row, then hold Shift and tap F. Leave any text field first.',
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
