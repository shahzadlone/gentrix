const guides = Object.create(null);
const helpButton = (id, related = []) => `<button type="button" class="help-dot" data-help="${id}" data-related="${related.join(' ')}" aria-label="Help: ${plan.groups[id].name}">?</button>`;

const fieldGuide = (() => {
  const topics = { A: 'Getting started', B: 'Terminal & layout', C: 'Agents & attention', D: 'Code & browser', E: 'Remote & devices', F: 'Automation', G: 'Reliability', K: 'Gentrix workflows' };
  const targets = {
    nav:'B03', new:'A03', find:'A06', inbox:'C02', task:'C01', fold:'A04', group:'A04',
    layout:'B02', arrange:'B02', zoom:'B02', machines:'E01', machine:'E01', settings:'G04', looks:'B07',
    changes:'D08', file:'D04', inspect:'C01', activity:'C08', more:'A08', service:'E08', recovery:'K02',
    allow:'C09', deny:'C09', undo:'C09', context:'C06', insert:'C06', back:'K01', cursor:'B07', cmd:'B01',
    shellHelp:'B01', reset:'G02', help:'home', scene:'B02', newTab:'B02', tabs:'B02', customize:'B03',
  };
  const views = { Work:'C08', Terminal:'B01', Preview:'D06', Changes:'D08', Activity:'C01', Files:'D04', Services:'E08', Recovery:'K02' };
  const scenesByFeature = { B01:'shell', B02:'pair', D06:'browser', D07:'browser', D08:'changes', K06:'apply', K02:'recovery', G02:'recovery', C09:'work', C08:'work' };
  const labNotes = {
    B03: ['Make the workspace yours', 'Workspace → New spaces shows the launcher or opens a tool. A shell, agent or browser opens one tab with one pane. If a shell or agent needs a new Bay, review it first. Changes opens only the inspector. Terminal default also applies to later launches unless the space overrides it. Layout & display and Pinned tools customize Studio. Panels changes spacing, split order and motion. Revert restores your previous settings.'],
    B07: ['Try a theme or the cursor', 'Choose an effect under Customize → Background, then visit Themes to recolor it. Your effect stays selected as you compare colors. Under Panels, choose Expressive for a trailing cursor, Subtle for fades or Still for no animation. System reduced motion wins. Try cursor in Terminal never submits a command.'],
    B08: ['Bring your shortcuts', 'Choose Import shortcuts to ask your own agent for a scoped TOML draft, or import tmux, Rex, T3, Orca or Herdr directly. Review shortcuts, startup, new Bay defaults, navigation and appearance before applying. No imported commands run.'],
    A04: ['Find the right workspace', 'In Spaces + Agents use the two icons beside Agents to switch between Nested sub-agents and Inbox. The Sub-agent badge marks a child. Hover or focus its row to see the parent. Customize navigation → Tabs previews Mini maps and Detailed maps. Projects opens the explorer and Gather. The Studio sliders show an earlier grouping experiment.'],
    B02: ['Arrange this workspace', 'Use Split beside + to preview positions and see your shortcuts. Choose a position first, then a tool inside it. Terminal contains Plain shell and harnesses. Esc cancels. Drag a divider or double-click to balance. Window floats a tool; drag its bar or corner, then Dock. Phones use tabs.'],
    C10: ['Try a child session', 'In a harness, choose Delegate. Choose a child harness and describe the task. Open beside or in a new tab. Jump back using the parent link. The study transfers only your note, not files or account permissions.'],
    C14: ['Try one prompt', 'In a notebook, choose Delegate → One prompt · multiple harnesses. Press Enter once. Open any child, type a finding and press Enter to return it. Tile open tabs to compare. This offline study uses a bulleted list and your own reports; no model runs.'],
    A08: ['Address a specific target', 'Open All tabs and select the link icon. Copy the space/tab/pane ID, then paste it in All tabs to return. An ID alone never authorizes control. Study IDs are local to this page session.'],
    C04: ['Return to a shell', 'Open a harness from +. Ctrl+C with nothing selected interrupts the study harness and reveals its shell in the same pane. Resume returns to the notebook with your draft. Copying selected text does not interrupt it.'],
    D06: ['Remembered or fresh browser?', 'Choose + → Browser. Open Browser for navigation; try /mist#guide. In the original trail task, the first browser remembers the page, viewport and units locally. Extra tabs start fresh. Switch tabs without losing history; leaving this task or closing the tab discards temporary profiles. No personal browser is connected.'],
    C06: ['Working in this demo', 'The note editor is local to this task. Insert a branch, path or host with +. Enter saves a note, Shift+Enter adds a line. No provider receives your text. Reloading clears it.'],
    K11: ['Attach a measured element', 'In Browser → Inspect, choose Pick on page and select a target. Compare the 44 px target override, add feedback and choose Attach to Work. Undo removes that attachment only. Reload the sample to remove the visual override.'],
  };
  const ids = Object.keys(plan.groups);
  const index = new Map();
  const guide = document.getElementById('guide');
  const tip = document.getElementById('helpTip');
  let selected, query, category, visited, origin, timeout, section;
  const label = (id) => id === 'home' ? 'Guides & demos' : plan.groups[id].name;
  const href = (id) => '#' + location.hash.slice(1).split('/')[0] + '/help/' + id;
  const topic = (el) => {
    if (!el) return;
    const d = el.dataset;
    if (d.help) return d.help;
    const [action, argument] = (d.act || '').split(':');
    if (action === 'view' || action === 'inspectTab') return views[argument];
    if (['allow', 'deny', 'undo'].includes(action) && currentTask().project === 'Beacon') return 'K06';
    if (action === 'scene') return scenes.find(([key]) => key === argument)?.[4];
    if (d.pick) return ['','B07','B03','A04','B02'][d.index];
    if (el.id === 'scenes') return 'B02';
    if (el.id === 'revert') return 'B03';
    if (d.tab === 'Background' || d.tab === 'Themes') return 'B07';
    if (action === 'bindings' || el.closest('#kb')) return 'B08';
    if (action === 'target') return 'A08';
    if (action === 'reviewPrompt' || el.closest('.review-set,.review-compose,.review-intro')) return 'C14';
    if (action === 'delegate' || el.closest('#delegateForm')) return 'C10';
    if (d.group === 'terminal' || d.tool?.startsWith('agent:')) return 'C04';
    if (d.tool) return views[d.tool] || 'B02';
    if (el.closest('#workspaceSetup')) return 'B03';
    if (d.tab || el.closest('#views')) return 'B02';
    if (el.closest('.compose')) return 'C06';
    if (el.closest('[role=separator],#arrangePanes')) return 'B02';
    if (el.matches('.shell-input')) return 'B01';
    if (el.closest('#create')) return 'A03';
    if (el.closest('.tool-log')) return 'C08';
    if (d.bl === 'device' || d.bl === 'width') return 'D07';
    if (d.bl === 'attach' || d.bl === 'undo') return 'K11';
    if (d.bl === 'pages' || d.bl === 'visit') return 'E08';
    if (d.paint || el.closest('#looks')) return 'B07';
    if (el.closest('.preview-pane') && !targets[action]) return 'D06';
    return targets[action] || ({ title:'A03', project:'A02', filter:'A06' })[el.id];
  };
  function clearHint() {
    clearTimeout(timeout);
    if (tip.matches(':popover-open')) tip.hidePopover();
    origin = null;
  }
  function hint(event) {
    if (event.pointerType === 'touch' || guide.open) return;
    const el = event.target.closest('button[data-help]');
    if (!el && !tip.contains(event.target)) return;
    clearTimeout(timeout);
    if (!el || el === origin) return;
    clearHint();
    origin = el;
    const { help: id, related } = el.dataset;
    const owner = el.closest('dialog') || document.body;
    if (tip.parentNode !== owner) owner.append(tip);
    const message = id === 'home' ? 'Search the feature guide and try decisions without running a command.' : guides[id].tip;
    const link = (key, text) => `<a href="${href(key)}" data-help="${key}">${esc(text)} →</a>`;
    tip.innerHTML = `<a href="${href(id)}" data-help="${id}"><strong>${esc(label(id))}</strong>${esc(message)}<u>Open the FAQ →</u></a>` +
      (related ? related.split(' ').map((key) => link(key, label(key))).join('') : '');
    tip.showPopover({ source: el });
    const rect = el.getBoundingClientRect();
    const above = rect.bottom + tip.offsetHeight > innerHeight && rect.top > innerHeight - rect.bottom;
    tip.style.left = Math.max(6, Math.min(innerWidth - tip.offsetWidth - 6, rect.left - 18)) + 'px';
    tip.style.top = Math.max(0, above ? rect.top - tip.offsetHeight : rect.bottom) + 'px';
  }
  function leaveHint(event) {
    if (!origin || (!origin.contains(event.target) && !tip.contains(event.target))) return;
    if (origin.contains(event.relatedTarget) || tip.contains(event.relatedTarget)) return;
    // Leave time for a diagonal move from the small trigger to the card.
    clearTimeout(timeout);
    timeout = setTimeout(clearHint, 300);
  }
  function list() {
    const found = ids.filter((id) => (!category || id[0] === category) && index.get(id).includes(query));
    let prev;
    $('guideIndex').innerHTML = found.map((id) => {
      const heading = prev === id[0] ? '' : `<h3>${topics[id[0]]}</h3>`;
      prev = id[0];
      return `${heading}<button data-doc="${id}" aria-current="${selected === id}"><code>${id}</code>${esc(label(id))}</button>`;
    }).join('') || '<p>No matching guides. Try “cursor”, “browser” or an ID.</p>';
    $('guideCount').textContent = `${found.length} / ${ids.length}`;
  }
  function demo(branch, done = false) {
    const entry = guides[selected];
    const action = entry.actions[branch];
    const rows = entry.rows.map(([field, value]) => `<div><dt>${esc(field)}</dt><dd>${esc(value)}</dd></div>`).join('');
    const choice = action ? `<h3>${esc(action[1])}</h3><p>${esc(action[2])}</p>` : `<dl>${rows}</dl>`;
    let controls;
    if (done) controls = `<div class="result">${icon('check')}<span>${esc(action[4])}</span></div>`;
    else if (action) controls = `<button class="btn primary" data-next="${branch}">${esc(action[3])}</button>`;
    else controls = entry.actions.map(([text], i) => `<button class="btn ${i ? '' : 'primary'}" data-branch="${i}">${esc(text)}</button>`).join('');
    $('experiment').innerHTML = `<div class="row"><span class="eyebrow">Interactive study · ${done ? 3 : action ? 2 : 1} / 3</span>${action ? '<button class="end sub" data-restart>Start over</button>' : ''}</div>
      <h2>${esc(entry.demo)}</h2>${choice}<div class="demo-controls">${controls}</div>`;
    if (action) $('experiment').querySelector(done ? '[data-restart]' : '[data-next]').focus({preventScroll:true});
  }
  function article() {
    const id = selected;
    if (id === 'home') {
      $('article').innerHTML = `<div class="guide-hero"><div class="eyebrow">Gentrix · Field guide</div><h1>What are you<br><span>trying to do?</span></h1><p>Explore ${ids.length} proposed features. Try a choice, see the tradeoff and undo it. Nothing here runs on your machine.</p></div>
        <div class="starts">${['A01','B07','C09','D06','E08','K02'].map((key) => `<button data-doc="${key}">${icon(({A01:'Terminal',B07:'tune',C09:'shield',D06:'Preview',E08:'link',K02:'undo'})[key])}<strong>${esc(label(key))}</strong><small>${esc(guides[key].tip)}</small></button>`).join('')}</div>
        <p>Hover over a section’s <b>?</b> to preview its guide and follow a topic link, or click it to open the guide directly. For a specific control, focus it and press F1. Esc returns to your work.</p><p><a href="handbook.html">Visual handbook and walkthroughs →</a> · <a href="handbook.html" data-external target="_blank" rel="noopener">Open docs externally ↗</a></p><a href="feature-map.html" target="_blank" rel="noopener">Browse the full feature map ↗</a>`;
    } else {
      const g = plan.groups[id], entry = guides[id];
      const scene = scenesByFeature[id];
      const links = section.id === id ? section.links : [];
      const shortcuts = links.length ? `<div class="related">${links.map((key) => `<button data-doc="${key}">${esc(label(key))}</button>`).join('')}</div>` : '';
      const related = [...new Set([...g.requires, ...ids.filter((key) => plan.groups[key].requires.includes(id))])].filter((key) => !links.includes(key)).slice(0,6);
      const details = Object.entries(plan.decisions).filter(([,d]) => d.groups.includes(id));
      const note = labNotes[id];
      const chapter = ({B01:'agents',B02:'panes',B03:'appearance',B07:'appearance',B08:'shortcuts',B09:'tab-lifecycle',C04:'agents',C06:'agents',C10:'agents',C14:'crew-tour',C15:'peer-messages',D04:'files',D08:'changes',D09:'changes',D06:'browsers',D07:'browsers',K11:'browsers',A04:'spaces',A06:'navigation',A08:'navigation',E03:'bay-tour',E14:'machines',K13:'focus',K14:'gather'})[id];
      const docs = chapter ? 'handbook.html#' + chapter : 'feature-map.html#' + id;
      const workspace = ({A04:'settings',B02:'workspace',B09:'shelf',C14:'crew',C15:'messages',D04:'files',D08:'changes',D09:'changes',E03:'bay',E14:'machines',K13:'focus',K14:'projects'})[id];
      const local = note ? `<details open><summary>${note[0]}</summary><p>${note[1]}</p></details>` : '';
      const browser = id === 'D06' ? `<details open><summary>What can an agent do?</summary><p>Agent → choose Gents or OMP and one task. Allow once runs a local sequence of clicks on the visible trail site. Use Take back to interrupt or finish, then Review to check the steps. Use Temporary if changes should not affect your remembered page. The study does not connect to an agent, share sign-ins or visit arbitrary URLs.</p></details>
        <details><summary>How do I debug a page?</summary><p>Open Inspect → Pick on page. Select the title or a control to read its dimensions, font, color and viewport. Try 44px targets to compare tap areas. Attach to Work saves a dated measurement and your comments to the task, not the page or the agent.</p></details>` : '';
      $('article').innerHTML = `<div class="row breadcrumb"><span class="eyebrow">${id} · ${topics[id[0]]}</span><a class="end" href="${docs}" data-external target="_blank" rel="noopener noreferrer">Open docs externally ↗</a></div>
        <h1>${esc(entry.q)}</h1><div class="location">${esc(g.surface)} · Proposed workflow</div><p>${esc(entry.how)}</p>${shortcuts}${local}${browser}
        <p><a href="${docs}">${chapter ? `Visual walkthrough · ${chapter}` : `Documentation · ${id}`} →</a></p>
        ${id === 'C14' ? '<p><a href="delegates.html" target="_blank" rel="noopener">Open the four-reviewer prompt ↗</a></p>' : ''}
        ${workspace ? `<p><a href="spaces.html#${workspace}" target="_blank" rel="noopener">Try ${esc(label(id))} in the workspace ↗</a></p>` : ''}
        <section id="experiment" aria-live="polite"></section>
        ${scene ? `<button class="btn jump" data-live="${scene}">Open workspace example ${icon('arrow')}</button>` : ''}
        <details><summary>Behavior &amp; limits</summary><p>${esc(g.scope)}</p><p>${esc(g.flow)}</p></details>
        ${details.length ? `<details><summary>Specific options &amp; edge cases · ${details.length}</summary>${details.map(([key,d]) => `<section><b>${esc(d.name)}</b> <a target="_blank" rel="noopener" href="feature-map.html#${key}">${key} ↗</a><small>${esc(d.surface)}</small><p>${esc(d.behavior)}</p></section>`).join('')}</details>` : ''}
        <details><summary>How to check the outcome</summary>${g.cases.map((key) => `<p>${esc(plan.cases[key][0])}</p><p class="result">${esc(plan.cases[key][1])}</p>`).join('')}</details>
        <h3>Related</h3><div class="related">${related.map((key) => `<button data-doc="${key}">${esc(label(key))}</button>`).join('')}${chapter ? `<a href="feature-map.html#${id}">Design record →</a>` : ''}</div>`;
      demo();
    }
    $('article').scrollTop = 0;
  }
  function go(id, push = true) {
    if (push && selected && id !== selected) visited.push(selected);
    selected = id;
    history.replaceState(null, '', href(id));
    $('guideBack').disabled = !visited.length;
    guide.classList.remove('browsing');
    $('browseHelp').textContent = 'Browse';
    list();
    article();
    const active = guide.querySelector('[aria-current=true]');
    if (active) active.scrollIntoView({ block: 'nearest' });
    $('article').focus({preventScroll:true});
  }
  function open(id = 'home', related = '') {
    clearHint();
    section = { id, links: related ? related.split(' ') : [] };
    if (!guide.open) {
      selected = null;
      visited = [];
      category = query = '';
      guide.innerHTML = `<header class="row"><button id="guideBack" class="icon" aria-label="Previous guide">${icon('left')}</button>
        <button class="row" data-doc="home">${icon('map')} Guides &amp; demos</button><button id="browseHelp" class="end btn">Browse</button>
        <button id="exitGuide" class="end icon" aria-label="Close guide">${icon('close')}</button></header>
        <div class="guide-body"><aside><input type="search" id="guideQuery" aria-label="Search guides" placeholder="Search all features…">
        <div class="row"><select id="topic" aria-label="Category"><option value="">All categories</option>${Object.entries(topics).map(([key,name]) => `<option value="${key}">${name}</option>`).join('')}</select><small id="guideCount"></small></div><nav id="guideIndex"></nav></aside><article id="article" tabindex="-1"></article></div>`;
      $('guideQuery').oninput = (event) => { query = event.target.value.trim().toLowerCase(); list(); };
      $('guideQuery').onkeydown = (event) => { if (event.key === 'Enter') $('guideIndex').querySelector('button')?.click(); };
      $('topic').onchange = (event) => { category = event.target.value; list(); };
      $('browseHelp').onclick = () => {
        const browsing = guide.classList.toggle('browsing');
        $('browseHelp').textContent = browsing ? 'Article' : 'Browse';
        if (browsing) $('guideQuery').focus();
      };
      $('exitGuide').onclick = () => guide.close();
      $('guideBack').onclick = () => go(visited.pop(), false);
      guide.showModal();
    }
    go(id);
  }
  function start() {
    for (const id of ids) {
      const data = guides[id], group = plan.groups[id];
      index.set(id, [id,group.name,group.surface,group.scope,data.q,data.tip,data.how,...(labNotes[id] || [])].join(' ').toLowerCase());
    }
    for (const [key,d] of Object.entries(plan.decisions)) {
      for (const id of d.groups) index.set(id, index.get(id) + ` ${key} ${d.name} ${d.surface}`.toLowerCase());
    }
    index.set('D06', index.get('D06') + ' debug inspect agent control take back gents omp clean fresh temporary profile remembered preferences');
    index.set('B07', index.get('B07') + ' ' + Object.keys(palettes).join(' ').toLowerCase());
    guide.onclose = () => syncDemoLink();
    guide.onclick = (event) => {
      const button = event.target.closest('button');
      if (!button) return;
      const d = button.dataset;
      if (d.doc) go(d.doc);
      if (d.branch !== undefined) demo(+d.branch);
      if (d.next !== undefined) demo(+d.next, true);
      if ('restart' in d) demo();
      if (d.live) { guide.close(); act('scene:' + d.live); }
    };
    document.addEventListener('pointerover', hint);
    document.addEventListener('focusin', hint);
    document.addEventListener('pointerout', leaveHint);
    document.addEventListener('focusout', leaveHint);
    document.addEventListener('scroll', (event) => {
      if (event.target !== tip) clearHint();
    }, true);
    window.addEventListener('resize', clearHint);
    document.addEventListener('close', clearHint, true);
    document.addEventListener('click', (event) => {
      const target = event.target.closest('[data-help]') ?? (tip.contains(event.target) ? origin : null);
      if (target?.tagName === 'A' && (event.ctrlKey || event.metaKey || event.shiftKey)) return;
      const id = target?.dataset.help;
      if (tip.contains(target)) origin?.focus({ preventScroll: true });
      clearHint();
      if (!id) return;
      event.stopPropagation();
      event.preventDefault();
      open(id, target.dataset.related);
    }, true);
    document.addEventListener('keydown', (event) => {
      if ($('presentation').open) return;
      if (guide.open) {
        if (event.key === 'Escape') { event.preventDefault(); guide.close(); }
        if (event.key === 'F1') event.preventDefault();
        return;
      }
      const id = topic(document.activeElement);
      if (event.key === 'F1') { event.preventDefault(); open(id, document.activeElement.dataset.related); }
      if (event.key === 'Escape' && origin) {
        event.preventDefault();
        if (tip.contains(document.activeElement)) origin.focus({ preventScroll: true });
        clearHint();
      }
    }, true);
    const follow = () => {
      const id = location.hash.split('/help/')[1];
      if (id === 'home' || guides[id]) open(id);
      else if (guide.open) guide.close();
    };
    window.addEventListener('hashchange', follow);
    follow();
  }
  return { start, open };
})();
