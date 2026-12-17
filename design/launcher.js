'use strict';

// Selection is deliberately separate from placement. No tab or session exists until commit.
const launcher = (() => {
  let pending;
  function stop() {
    if (!pending) return;
    const { observer, position } = pending;
    pending = null;
    observer.disconnect();
    $('tiles').removeEventListener('scroll', position);
    $('modal').classList.remove('in-pane');
    $('modal').removeAttribute('style');
    paneWorkspace.unstage();
  }
  document.getElementById('modal').addEventListener('close', () => {
    if (!$('modal').open) stop();
  });

  function choose(value, command) {
    const menu = $('modal');
    stop();
    menu.close();
    if (value === 'custom') return taskTabs.custom(name => choose('agent:' + name, command));
    if (value === 'present') return act('present');
    if (command) return paneWorkspace.action(command, value);
    if (value.startsWith('agent:')) return taskTabs.add('Agent', value.slice(6));
    taskTabs.add(value);
  }

  function show(host, command) {
    const task = currentTask();
    const split = !!command;
    const existing = split ? paneWorkspace.hiddenTabs() : [];
    const root = [
      ['terminal', 'Terminal', 'Terminal', 'Plain shell or agent harness'],
      ['Preview', 'Preview', 'Browser', 'Independent page and history'],
      ['Changes', 'Changes', 'Diff', 'Compare working changes'],
    ];
    if (!split || !task.tabs.some(item => item.kind === 'Work')) root.push(['Work','Work','Work','Original thread and requests']);
    root.push(['tools','layers','Task tools','Files, apps and activity']);
    if (existing.length) root.push(['existing','undo','Existing tab','Move an open tab here']);
    const groups = {
      terminal: [['Terminal','Terminal','Plain shell','No agent'], ...taskTabs.harnesses.map(name => ['agent:' + name,'harness:' + name,name,'']), ['custom','plus','Custom harness…','']],
      tools: ['Files','Services','Activity','Recovery','Board'].map(kind => {
        const [name, glyph, description] = taskTabs.kinds[kind];
        return [kind, glyph, name, description];
      }),
      existing: existing.map(tab => [String(tab.id),taskTabs.symbol(tab),taskTabs.title(tab),`T${tab.id}`]),
    };
    if (!split && !inPresentation) groups.tools.push(['present','screen','Present','Guided design review']);
    host.innerHTML = `<div class="tool-path row" hidden></div>
      <label class="row tab-query">${icon('search')}<input type="search" id="tabQuery" autocomplete="off" placeholder="Find a tool or harness…" aria-label="Find a tool or harness"></label>
      <div id="tabResults" class="launch-grid"></div>`;
    const path = host.querySelector('.tool-path'), input = $('tabQuery'), grid = $('tabResults');
    let group = '';
    function cards() {
      const query = input.value.trim().toLowerCase();
      const matches = item => item.slice(2).join(' ').toLowerCase().includes(query);
      const list = group ? groups[group].filter(matches) : query ? [
        ...root.filter(item => groups[item[0]] ? item[2].toLowerCase().includes(query) : matches(item)),
        ...Object.values(groups).flat().filter(matches),
      ] : root;
      grid.dataset.group = group;
      grid.innerHTML = list.map(([value,glyph,label,note]) => `<button class="launch-card row" ${groups[value] ? `data-group="${value}"` : `data-tool="${esc(value)}"`}>
        <span class="launch-glyph">${icon(glyph)}</span><span class="launch-caption">${esc(label)}${note ? `<small>${esc(note)}</small>` : ''}</span>${groups[value] ? icon('right') : ''}</button>`).join('') || '<p>No matching tools.</p>';
      grid.scrollTop = 0;
    }
    function navigate(to) {
      group = to;
      path.hidden = !group;
      path.innerHTML = group ? `<button class="row" type="button">${icon('left')} All tools</button><span>${root.find(item => item[0] === group)[2]}</span>` : '';
      input.value = '';
      input.placeholder = group === 'terminal' ? 'Find a shell or harness…' : 'Find a tool or harness…';
      cards();
      if (!compact.matches) input.focus({preventScroll:true});
    }
    grid.onclick = e => {
      const button = e.target.closest('button');
      if (button?.dataset.group) navigate(button.dataset.group);
      else if (button) choose(button.dataset.tool, command);
    };
    path.onclick = () => navigate('');
    input.oninput = cards;
    host.onkeydown = e => {
      if (e.isComposing) return;
      if (e.key === 'Escape' && (input.value || group)) {
        e.preventDefault();
        navigate(input.value ? group : '');
      } else if (e.key === 'Enter' && e.target === input) {
        e.preventDefault();
        grid.querySelector('button')?.click();
      } else if (['ArrowDown','ArrowUp'].includes(e.key)) {
        e.preventDefault();
        const next = e.key === 'ArrowDown' ? e.target === input ? grid.firstElementChild : e.target.nextElementSibling : e.target.previousElementSibling;
        (next || input).focus();
      }
    };
    navigate('');
  }
  function place(command) {
    const title = { left:'Left', right:'Right', up:'Above', down:'Below', window:'Window' }[command.split('.')[1]];
    const anchor = paneWorkspace.stage(command);
    modal('Open here', `<div id="panePicker"><div class="picker-context row">${icon(command === 'split.window' ? 'screen' : 'Pair')}${title} · ${esc(currentTask().name)}</div><div class="tool-chooser"></div></div>`);
    const dialog = $('modal');
    dialog.classList.add('in-pane');
    const position = () => {
      const rect = anchor.getBoundingClientRect();
      const width = Math.min(innerWidth - 12, Math.max(270, rect.width - 8));
      const height = Math.min(innerHeight - 12, Math.max(210, rect.height - 8));
      const left = Math.max(6, Math.min(innerWidth - width - 6, rect.left + (rect.width - width) / 2));
      const top = Math.max(6, Math.min(innerHeight - height - 6, rect.top + (rect.height - height) / 2));
      Object.assign(dialog.style, { left: left + 'px', top: top + 'px', width: width + 'px', height: height + 'px' });
    };
    const observer = new ResizeObserver(position);
    observer.observe(anchor);
    $('tiles').addEventListener('scroll', position);
    pending = { observer, position };
    anchor.scrollIntoView({ block:'nearest', inline:'nearest' });
    position();
    show(dialog.querySelector('.tool-chooser'), command);
  }
  return { show, place, stop };
})();
