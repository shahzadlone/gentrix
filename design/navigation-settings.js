'use strict';

function customizeNavigation({ dialog, icon, preferences, section, apply }) {
  const { choices, defaults, read, save, resolve } = navigationSettings;
  const saved = read();
  const draft = { ...preferences };
  const $ = id => document.getElementById(id);
  const captions = {
    splits: 'Follow the active pane and split proportions as you resize.',
    compact: 'Fit more titles. Hover or focus one to see its panes.',
    gallery: 'Scan larger layouts, tool icons and pane counts together.',
    delegates: 'Group workers under a parent. Questions stay visible when folded.',
    inbox: 'See requests first. A branch badge names each sub-agent’s parent.',
  };
  const agent = (name, text, via = '') => `<span><img class="tool" src="harnesses/${name}" alt="">${text}${via}</span>`;
  const pair = '<span class="samplePair"><i></i><i></i></span>';
  const grid = '<span class="sampleGrid"><i></i><i></i><i></i></span>';
  const samples = {
    splits: `<span class="sampleStrip"><b>${pair}Design</b><span>${grid}Build</span></span><span class="sampleDesk">${pair}</span>`,
    compact: `<span class="sampleStrip"><b>Design</b><span>Review</span><span>Build</span></span><span class="sampleTip">${grid}Build · 3 panes</span>`,
    gallery: `<span class="sampleStrip"><b>${grid}<span>Build<small><img class="tool" src="trace.svg" alt=""> 3 panes</small></span></b></span>`,
    delegates: `${agent('gents.png','Gents · Navigation')}<span class="sampleBranch">${agent('codex.svg','Linux checks','<em>Needs you</em>')}${agent('pi.svg','Touch targets')}</span>`,
    inbox: `<em>Needs you · 2</em>${agent('codex.svg','Linux checks',`<span class="parent-tag">${icon('child')}Gents</span>`)}${agent('claudecode.svg','Retention policy')}`,
  };
  dialog('Customize navigation', `<div id="navSetup">
    <div class="navSwitch" role="group" aria-label="Navigation settings">
      <button data-section="tabs">${icon('side')}Tabs</button><button data-section="agents">${icon('delegates')}Agents</button>
    </div>
    <div id="navCards"></div>
    <p id="navDetail"></p>
    <details id="navFile"><summary>Profile · keel.toml</summary>
      <p>Open a file to preview its navigation choices. Nothing else is imported. Download a new file or copy these keys into your existing [navigation] section.</p>
      <pre id="navCode"></pre>
      <div class="fileActions"><label>Open file<input id="navUpload" type="file" accept=".toml,text/plain"></label><a id="navDownload" download="keel.toml">Download keel.toml</a></div>
    </details>
    <small role="status" id="navMessage"></small>
    <div class="navActions"><button id="navReset">Use built-ins</button><button id="navTry">Try now</button><button id="navSave">Save defaults</button></div>
  </div>`, 'navigation-settings');
  const root = $('navSetup');
  function update() {
    for (const button of $('navCards').children) button.setAttribute('aria-pressed', button.dataset.choice === draft[section]);
    $('navCode').textContent = `schema = 1\n\n[navigation]\ntabs = "${draft.tabs}"\nagents = "${draft.agents}"`;
    $('navDownload').href = 'data:application/toml;charset=utf-8,' + encodeURIComponent($('navCode').textContent + '\n');
    $('navMessage').textContent = `Selection: ${choices.tabs[draft.tabs]} · ${choices.agents[draft.agents]}. Try now lasts until reload.`;
  }
  function show(key) {
    section = key;
    for (const tab of root.querySelectorAll('[data-section]')) tab.setAttribute('aria-pressed', tab.dataset.section === key);
    $('navCards').innerHTML = Object.entries(choices[key]).map(([id,label]) => `<button data-choice="${id}">
      <span class="sample" aria-hidden="true">${samples[id]}</span>
      <strong>${label}${id === saved[key] ? '<small>Default</small>' : ''}</strong><span>${captions[id]}</span></button>`).join('');
    $('navDetail').textContent = key === 'tabs' ? 'Space maps always follow the last tab, even with Compact tabs. Focus has its own layout.' : 'Use the two icons beside Agents to switch without changing your default. Needs you filters either view.';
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
      apply(draft, stored ? 'Navigation defaults saved on this device.' : persist ? 'Storage unavailable · session only. Download keel.toml to keep these choices.' : 'Trying navigation until reload · defaults unchanged.');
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
    'navigation-settings': ['Choose a starting view', 'Select a card to stage it. Try now changes only this session. Save defaults remembers both choices. Open Profile to review or download the same choices in keel.toml.'],
    projects: ['Find work or gather it', 'Search across machines, then pick a project or All projects. Gather compares the online agents in that result without moving them. Opening a pane goes straight to its original.'],
    gather: ['Temporary review', 'This view never accepts input for an agent. Presets replace the selection across projects. Choose toggles individuals. Release returns to your desk; Add to Focus keeps the selection.'],
    focus: ['One agent, one editor', 'New links are read-only. Edit here moves control only when safe. Exit keeps the set and its editors. Clear returns control and restores parked originals. Drafts stay with the editor.'],
    arrange: ['Arrange a pane', 'Pick a neighbor, then a side or Swap. Rotate turns the layout. Drag a divider or use its arrow keys. Double-click centers the split. Escape cancels a drag.'],
    machines: ['Machine routes', 'Map and List show the same machines. The local switch affects new work only. Connection changes here are examples, not real connections.'],
  };
  const card = document.getElementById('navHint');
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
    card.innerHTML = `<strong>${title}</strong><p>${text}</p><a href="handbook.html#${id}" target="_blank" rel="noopener">Read the walkthrough ↗</a>`;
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
    if (e.target.closest('[data-guide]')) enter(e);
    else if (!card.contains(e.target)) hide();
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
  window.addEventListener('resize', hide);
})();
