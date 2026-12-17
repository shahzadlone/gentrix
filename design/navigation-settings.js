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
    inbox: 'Answer first. Linux checks and Retention policy move together. Only the delegate carries a Gents badge.',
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
      <div class="sample${key === 'agents' ? ' sampleAgents' : ''}" inert>${samples[id] ?? sample(id)}</div>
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
    spaces: ['Spaces & machines', 'Each miniature shows that space’s last tab and pane. Pick a space to resume it. Fold a machine without stopping work, or open Machines to inspect its route.'],
    'agent-views': ['Delegates & Inbox', 'The tree groups workers under their parent. Inbox groups by status; a branch badge names the parent. Needs you filters either view. Hover to locate, click to jump, Shift F to add to Focus.'],
    'space-tabs': ['Tabs, Projects & Focus', 'Each tab remembers its splits. Hold a header to move a pane or click its grip to arrange. Projects opens search and Gather. Focus switches to a separate desk. Change tab styles in Customize navigation.'],
    'navigation-settings': ['Choose a starting view', 'Select a card to stage it. Try now changes only this session. Save defaults remembers both choices. Open Profile to review or download the same choices in gentrix.toml.'],
    projects: ['Find work or gather it', 'Search across machines, then pick a project or All projects. Gather compares the online agents in that result without moving them. Opening a pane goes straight to its original.'],
    gather: ['Temporary review', 'This view never accepts input for an agent. Presets replace the selection across projects. Choose toggles individuals. Release returns to your desk; Add to Focus keeps the selection.'],
    focus: ['One agent, one editor', 'New links are read-only. Edit here moves control only when safe. Exit keeps the set and its editors. Clear returns control and restores parked originals. Drafts stay with the editor.'],
    arrange: ['Arrange a pane', 'Pick a neighbor, then a side or Swap. Rotate turns the layout. Drag a divider or use its arrow keys. Double-click centers the split. Escape cancels a drag.'],
    machines: ['Machine routes', 'Map and List show the same machines. The local switch affects new work only. Connection changes here are examples, not real connections.'],
  };
  const answers = {
    'spaces': [
      'Where will I land?',
      'A space remembers its last tab. The filled rectangle marks the pane that will receive focus. Drag a divider to see the miniature change with the actual split.',
      'Try this',
      'Open Checks on Studio, select the smaller pane, then visit Laptop and come back. Folding Studio hides the rows, not the sessions.',
    ],
    'agent-views': [
      'Who is waiting for me?',
      'Delegates keeps workers under their parent. Hiding routine work never hides a question. Inbox sorts those same sessions by status, with requests first.',
      'Follow the same agent',
      'Find Linux checks under Sidebar navigation. Switch to Inbox: the Gents branch badge identifies its parent. Retention policy is an independent agent. Hover or focus a row for its exact home; click to jump there.',
    ],
    'space-tabs': [
      'What does the filled cell mean?',
      'Split maps and Gallery both show the real layout and the last active pane. Gallery also shows tool icons and pane counts. Switch styles at Customize navigation → Tabs.',
      'Try a rearrangement',
      'Drag a divider, or hold a pane header and drop on an edge. Drop in the center to swap. Projects searches across spaces; Focus has a separate arrangement and never changes these maps.',
    ],
    'navigation-settings': [
      'When does my choice take effect?',
      'Pick Tabs and Agents separately. The green outline marks your draft. Default identifies the saved choice. Use built-ins stages Split maps and Delegates; close without saving to discard your changes.',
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
      'Exit keeps the set and control. Clear returns control, restores parked originals and removes the links. Neither stops work. Use Shift F on an agent to add it again.',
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
    const url = 'handbook.html#' + id;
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
