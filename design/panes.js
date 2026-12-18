'use strict';

// Leaves are the tabs themselves. Moving a divider or zooming never creates a new shell.
const paneWorkspace = (() => {
  const mounted = new Set();
  const directions = ['left', 'right', 'up', 'down'];
  const horizontal = direction => direction === 'left' || direction === 'right';
  const before = direction => direction === 'left' || direction === 'up';
  const pair = (axis, a, b, weight = 50) => ({ axis, children: [a, b], weight });
  const primary = () => document.documentElement.dataset.leading === 'Shell';
  let renderedLeading;

  function plan(task = currentTask()) {
    if (task.tree) return task.tree;
    const { term, work, preview } = task.slots;
    if (layout === 'Focus') return task.active;
    const shell = primary();
    if (layout === 'Studio') {
      const stack = pair('rows', shell ? term : preview, shell ? preview : term, 56);
      return pair('columns', shell ? stack : work, shell ? work : stack, 52);
    }
    return pair(layout === 'Stack' ? 'rows' : 'columns', shell ? term : work, shell ? work : term, 52);
  }
  function leaves(node, result = []) {
    if (node.children) for (const child of node.children) leaves(child, result);
    else result.push(node);
    return result;
  }
  function replace(node, leaf, next) {
    if (node === leaf) return next;
    if (!node.children) return node;
    const [a,b] = node.children.map(child => replace(child, leaf, next));
    if (!a || !b) return a || b;
    node.children = [a,b];
    return node;
  }
  function place(task, tab) {
    if (!task.tree || leaves(task.tree).includes(tab)) return;
    const box = task.windows?.get(task.active);
    if (box) {
      task.windows.delete(task.active);
      task.windows.set(tab, box);
    }
    task.tree = replace(task.tree, task.active, tab);
  }
  function remove(task, tab) {
    if (!task.tree && (task !== currentTask() || layout === 'Focus')) return;
    const tree = plan(task);
    const order = leaves(tree);
    const index = order.indexOf(tab);
    if (index < 0) return;
    task.tree = replace(tree, tab, null);
    task.windows?.delete(tab);
    if (task.windows?.size === order.length - 1) task.windows.delete(task.windows.keys().next().value);
    if (task === currentTask()) layout = 'Custom';
    if (task.active === tab) taskTabs.select(task, order[index + 1] || order[index - 1]);
    if (!task.tree.children) {
      task.tree = null;
      task.zoomed = false;
      if (task === currentTask()) layout = 'Focus';
    }
  }
  function profile() {
    function describe(node) {
      if (!node.children) return node.kind.toLowerCase();
      return { axis: node.axis, weights: [node.weight, 100 - node.weight], panes: node.children.map(describe) };
    }
    const tree = plan();
    return tree.children ? { ...describe(tree), compact: 'tabs' } : null;
  }
  function resize(node, divider, percent) {
    const value = Math.round(Math.max(10, Math.min(90, percent)));
    if (value === node.weight) return;
    node.weight = value;
    divider.parentElement.style.setProperty('--share', value + 'fr');
    divider.parentElement.style.setProperty('--rest', (100 - value) + 'fr');
    divider.setAttribute('aria-valuenow', value);
    // The first edit promotes the exact preset currently on screen, including its physical order.
    if (!currentTask().tree) {
      currentTask().tree = $('tiles').firstElementChild.branch;
      layout = $('tiles').dataset.layout = 'Custom';
    }
  }
  function divider(node) {
    const across = node.axis === 'columns';
    const bar = document.createElement('div');
    bar.className = across ? 'drag-x' : 'drag-y';
    bar.tabIndex = 0;
    bar.setAttribute('role', 'separator');
    bar.setAttribute('aria-label', across ? 'Resize columns' : 'Resize rows');
    bar.setAttribute('aria-orientation', across ? 'vertical' : 'horizontal');
    bar.setAttribute('aria-valuemin', 10);
    bar.setAttribute('aria-valuemax', 90);
    bar.setAttribute('aria-valuenow', node.weight);
    bar.onpointerdown = e => {
      bar.setPointerCapture(e.pointerId);
      bar.classList.add('moving');
    };
    bar.onpointermove = e => {
      if (!bar.hasPointerCapture(e.pointerId)) return;
      const r = bar.parentElement.getBoundingClientRect();
      const fraction = across ? (e.clientX - r.left) / r.width : (e.clientY - r.top) / r.height;
      resize(node, bar, fraction * 100);
    };
    bar.onlostpointercapture = () => bar.classList.remove('moving');
    bar.ondblclick = () => resize(node, bar, 50);
    bar.onkeydown = e => {
      if (e.defaultPrevented) return;
      const keys = across ? ['ArrowLeft','ArrowRight'] : ['ArrowUp','ArrowDown'];
      if (!keys.includes(e.key)) return;
      e.preventDefault();
      resize(node, bar, node.weight + (e.key === keys[0] ? -3 : 3));
    };
    return bar;
  }
  function mark() {
    const task = currentTask();
    for (const tab of mounted) tab.panel.classList.toggle('chosen', task.active === tab);
  }
  function select(tab) {
    const task = currentTask();
    if (tab === task.active) return;
    taskTabs.select(task, tab);
    taskTabs.strip(task);
  }
  function focus(tab) {
    const field = tab.panel.querySelector('.shell-input, .draft-input');
    (field || tab.panel).focus({ preventScroll: true });
    tab.panel.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }
  function mount(tab, position) {
    const slot = tab.atShell ? 'term' : paneFor(tab.kind);
    if (!tab.panel) {
      const el = tab.panel = document.createElement('section');
      el.className = `pane ${slot}-pane`;
      el.tabIndex = -1;
      for (const type of ['pointerdown','focusin','click']) el.addEventListener(type, () => select(tab), true);
      mounted.add(tab);
      if (tab.web) tab.web.mount(el);
      else if (slot === 'term') renderTerm(tab);
      else if (slot === 'work') renderWork(tab);
      else browserLab.render(currentTask(), zoom(), tab);
    }
    tab.panel.setAttribute('aria-label', taskTabs.title(tab));
    const header = tab.panel.querySelector('.pane-title');
    header.dataset.position = String(position).padStart(2, '0');
    if (!tab.web) header.querySelector('.pane-zoom').outerHTML = zoom();
    return tab.panel;
  }
  function render() {
    const task = currentTask();
    const logical = plan(task);
    workTargets.sync(task, leaves(logical));
    const tree = compact.matches || task.zoomed ? task.active : logical;
    const visible = new Set(leaves(tree));
    for (const tab of mounted) {
      if (visible.has(tab)) continue;
      if (tab.kind === 'Preview') browserLab.detach(tab);
      delete tab.panel;
      mounted.delete(tab);
    }
    let count = 0;
    const windows = [];
    // Propagate a minimum bounding box, not the intrinsic height of a transcript.
    // Otherwise a deep split can push an adjacent pane offscreen or overlap it.
    function tile(el, width, height) {
      el.style.minWidth = width + 'px';
      el.style.minHeight = height + 'px';
      return { el, width, height };
    }
    function build(node) {
      if (!node.children) {
        const panel = mount(node, ++count);
        const rect = tree.children && task.windows?.get(node);
        if (!tree.children || rect) {
          panel.style.removeProperty('min-width');
          panel.style.removeProperty('min-height');
        }
        if (!tree.children) return { el: panel };
        if (!rect) {
          if (node.kind === 'Preview') return tile(panel, 295, 210);
          if (node.atShell || node.kind === 'Terminal') return tile(panel, 255, 156);
          return tile(panel, 285, 235);
        }
        const frame = paneWindows.frame(node, rect);
        for (const type of ['pointerdown','focusin','click']) frame.addEventListener(type, () => select(node), true);
        windows.push(frame);
        return null;
      }
      const a = build(node.children[0]), b = build(node.children[1]);
      if (!a || !b) return a || b;
      const wrap = document.createElement('div');
      wrap.branch = node;
      wrap.className = `split ${node.axis}`;
      wrap.style.setProperty('--share', node.weight + 'fr');
      wrap.style.setProperty('--rest', (100 - node.weight) + 'fr');
      wrap.append(a.el, divider(node), b.el);
      return node.axis === 'columns'
        ? tile(wrap, a.width + 9 + b.width, Math.max(a.height, b.height))
        : tile(wrap, Math.max(a.width, b.width), a.height + 9 + b.height);
    }
    $('tiles').dataset.layout = tree.children ? layout : 'Focus';
    $('tiles').replaceChildren(build(tree).el, ...windows);
    renderedLeading = primary();
    mark();
  }
  function refreshLeading() {
    if (mounted.size && !currentTask().tree && layout !== 'Focus' && renderedLeading !== primary()) render();
  }
  function miniature(tree, active, windows, preview) {
    const floating = [];
    function draw(node, weight) {
      if (!node.children) {
        const selected = node === (preview || active);
        const label = node === preview ? node.label : taskTabs.title(node);
        const content = `<div style="flex:${weight}" class="mini-leaf ${selected ? 'chosen' : ''}">${icon(node === preview ? node.symbol : taskTabs.symbol(node))}<span class="clip">${esc(label)}</span></div>`;
        if (!windows?.has(node)) return content;
        const rect = windows.get(node);
        const x = Math.min(55, rect.x / $('tiles').clientWidth * 100);
        const y = Math.min(35, rect.y / $('tiles').clientHeight * 100);
        floating.push(`<div class="mini-window" style="left:${x}%;top:${y}%">${content}</div>`);
        return '';
      }
      const a = draw(node.children[0], node.weight), b = draw(node.children[1], 100 - node.weight);
      return `<div style="flex:${weight}" class="mini-node ${node.axis}">${a}${b}</div>`;
    }
    return `<div class="mini-tree">${draw(tree,1)}${floating.join('')}</div>`;
  }
  function split(node, other, dir) {
    return pair(horizontal(dir) || dir === 'window' ? 'columns' : 'rows', ...(before(dir) ? [other,node] : [node,other]));
  }
  function transform(node, op) {
    if (!node.children) return node;
    const [a,b] = node.children.map(child => transform(child, op));
    if (op === 'equalize') return pair(node.axis, a, b);
    return node.axis === 'columns' ? pair('rows', a, b, node.weight) : pair('columns', b, a, 100 - node.weight);
  }
  function hiddenTabs() {
    const visible = leaves(plan());
    return currentTask().tabs.filter(tab => !visible.includes(tab));
  }
  let unstage;
  function stage(command) {
    const task = currentTask(), panel = task.active.panel;
    const dir = command.split('.')[1];
    if (compact.matches) {
      unstage = () => {};
      return panel;
    }
    // Reserve space without starting a tab or disturbing the task's tree on Cancel.
    const slot = document.createElement('div');
    slot.className = 'pending-slot';
    if (dir === 'window') {
      const rect = paneWindows.initial(task.windows?.size || 0);
      slot.classList.add('pane-window');
      for (const key of ['x','y','width','height']) slot.style.setProperty('--' + key, rect[key] + 'px');
      slot.style.zIndex = rect.order;
      $('tiles').append(slot);
      unstage = () => slot.remove();
    } else {
      const frame = document.createElement('div');
      frame.className = `split staging ${horizontal(dir) ? 'columns' : 'rows'}`;
      const seam = document.createElement('div');
      panel.before(frame);
      frame.append(...(before(dir) ? [slot,seam,panel] : [panel,seam,slot]));
      unstage = () => frame.replaceWith(panel);
    }
    return slot;
  }
  function menu() {
    const task = currentTask(), tab = task.active;
    const tree = plan(), visible = leaves(tree);
    const floating = task.windows?.has(tab);
    const canFloat = floating || visible.length - (task.windows?.size || 0) > 1;
    const tiles = [...directions,'window'].map((dir,i) => {
      const key = keyBindings.hint('split.' + dir);
      return button('pane:split.' + dir, `${icon(['Pair','Pair','Stack','Stack','screen'][i])}
        <strong>${['Left','Right','Above','Below','Window'][i]}</strong>
        <kbd title="${esc(key || 'Unassigned')}">${esc(key.replace(/Alt\+Shift\+/i,'Alt ⇧ ').replace(/Left|Right|Up|Down/g, s => ({Left:'←',Right:'→',Up:'↑',Down:'↓'})[s]) || 'Unbound')}</kbd>`, 'pane-option');
    }).join('');
    modal('Split & arrange', `<div id="arrangePanes">
      <div class="row arrange-intro"><span class="clip">Place beside <strong>${esc(taskTabs.title(tab))}</strong></span><a class="accent end" href="handbook.html#panes" target="_blank" rel="noopener">Walkthrough ↗</a></div>
      <div id="placementPreview" aria-hidden="true"></div>
      <div class="pane-directions">${tiles}</div>
      <small>${compact.matches ? 'Choose a position, then a tool. Widen the screen to see the full layout.' : 'Choose a position or press its shortcut. Pick a tool inside the new pane.'}</small>
      ${visible.length > 1 ? `<div class="row pane-commands">${button('pane:pane.zoom',task.zoomed ? 'Restore' : 'Zoom')}${canFloat ? button('pane:pane.float',floating ? 'Dock' : 'Float') : ''}${button('pane:pane.rotate','Rotate')}${button('pane:pane.equalize','Balance')}${button('pane:pane.close','Close pane')}</div>` : ''}
      ${inPresentation ? '' : `<div class="row arrange-links">${button('customize','Layout & display','accent')}${button('bindings','Edit shortcuts','accent')}</div>`}</div>`);
    function preview(action) {
      const [,verb,dir] = action.split(/[:.]/);
      const windows = new Map(task.windows);
      const other = { label: 'Choose tool', symbol: 'plus' };
      let view = tree;
      if (verb === 'split' || dir === 'close') {
        function insert(node) {
          if (node === tab) return verb === 'split' ? split(tab,other,dir) : null;
          if (!node.children) return node;
          const [a,b] = node.children.map(insert);
          return a && b ? pair(node.axis, a, b, node.weight) : a || b;
        }
        view = insert(tree);
        if (dir !== 'window') windows.delete(tab);
        else windows.set(other, { x: $('tiles').clientWidth * .43, y: $('tiles').clientHeight * .28 });
      } else if (dir === 'float') {
        if (floating) windows.delete(tab);
        else windows.set(tab, {x:36,y:24});
      } else if (dir === 'zoom') {
        if (!task.zoomed) { view = tab; windows.clear(); }
      } else view = transform(tree, dir);
      $('placementPreview').innerHTML = miniature(view, tab, windows, verb === 'split' ? other : null);
    }
    preview('pane:split.right');
    for (const item of $('arrangePanes').querySelectorAll('[data-act^="pane:"]')) {
      item.onmouseenter = item.onfocus = () => preview(item.dataset.act);
    }
    if (!inPresentation) syncDemoLink();
  }
  function nearby(tab, dir, order) {
    const across = horizontal(dir), sign = before(dir) ? -1 : 1;
    const here = tab.panel.getBoundingClientRect();
    const along = across ? 'x' : 'y', cross = across ? 'y' : 'x';
    const length = across ? 'width' : 'height', span = across ? 'height' : 'width';
    let best = Infinity, found;
    for (const other of order) {
      if (other === tab) continue;
      const r = other.panel.getBoundingClientRect();
      const distance = sign * (r[along] - here[along] + (r[length] - here[length]) / 2);
      if (distance <= 0 || r[cross] >= here[cross] + here[span] || here[cross] >= r[cross] + r[span]) continue;
      const score = distance + Math.abs(r[cross] - here[cross] + (r[span] - here[span]) / 2);
      if (score < best) { found = other; best = score; }
    }
    return found;
  }
  function action(command, source) {
    const task = currentTask(), tab = task.active;
    const [verb,dir] = command.split('.');
    const tree = plan();
    if (verb === 'split') {
      if (!source) return launcher.place(command);
      const other = typeof source === 'object' ? source :
        source.startsWith('agent:') ? taskTabs.create(task, 'Agent', source.slice(6)) :
        source === 'Work' ? taskTabs.first(task, 'Work') :
        task.tabs.find(item => item.id === Number(source)) || taskTabs.create(task, source);
      if (dir === 'window') paneWindows.open(task, other);
      else task.windows?.delete(tab);
      task.tree = replace(tree, tab, split(tab, other, dir));
      task.zoomed = false;
      layout = 'Custom';
      taskTabs.select(task, other);
    } else if (command === 'pane.close') {
      taskTabs.close(task, tab, false);
      return focus(task.active);
    } else if (!tree.children) return;
    else if (verb === 'resize') {
      if (compact.matches || task.zoomed) return;
      const parent = tab.panel.closest(horizontal(dir) ? '.columns' : '.rows');
      if (!parent) return;
      const node = parent.branch;
      resize(node, parent.children[1], node.weight + (before(dir) ? -5 : 5));
      return;
    } else if (command === 'pane.zoom') task.zoomed = !task.zoomed;
    else if (command === 'pane.equalize' || command === 'pane.rotate' || command === 'pane.float') {
      if (dir === 'float') {
        if (!task.windows?.delete(tab)) paneWindows.open(task, tab);
        task.zoomed = false;
      }
      task.tree = dir === 'float' ? tree : transform(tree, dir);
      layout = 'Custom';
    } else {
      const order = leaves(tree);
      const step = dir === 'previous' || before(dir) ? -1 : 1;
      const next = directions.includes(dir) && !compact.matches && !task.zoomed ? nearby(tab, dir, order) :
        order[(order.indexOf(tab) + step + order.length) % order.length];
      if (!next) return;
      select(next);
      if (next.panel) return focus(next);
    }
    renderBar();
    renderPanes();
    focus(task.active);
  }
  function tileReview(children) {
    const task = currentTask(), parent = task.active;
    function grid(tabs, axis) {
      if (tabs.length === 1) return tabs[0];
      const mid = Math.ceil(tabs.length / 2);
      const next = axis === 'columns' ? 'rows' : 'columns';
      return pair(axis, grid(tabs.slice(0,mid),next), grid(tabs.slice(mid),next));
    }
    let tree = plan();
    for (const tab of children) {
      task.windows?.delete(tab);
      tree = replace(tree, tab, null);
    }
    task.windows?.delete(parent);
    task.tree = replace(tree, parent, pair('columns',parent,grid(children,'columns'),36));
    setLayout('Custom');
    focus(parent);
  }
  function mixed() {
    const task = currentTask();
    const agent = task.tabs.find(t => t.kind === 'Agent' && t.agent === 'Gents') || taskTabs.create(task, 'Agent', 'Gents');
    const first = taskTabs.first(task, 'Preview');
    const second = task.tabs.find(t => t.kind === 'Preview' && t !== first) || taskTabs.create(task, 'Preview');
    second.startPage = '/hidden-lake';
    triptych(agent, first, second);
  }
  function triptych(agent, first, second) {
    const task = currentTask();
    task.windows = null;
    task.tree = pair('columns', agent, pair('rows', first, second), 44);
    taskTabs.select(task, agent);
    setLayout('Custom');
    focus(agent);
  }
  return { menu, render, mark, place, remove, refreshLeading, action, focus, profile, miniature, mixed, triptych,
    hiddenTabs, stage, tileReview, unstage: () => { unstage(); unstage = null; } };
})();

function paneAction(action) { paneWorkspace.action(action); }
