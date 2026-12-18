'use strict';

function arrangeDesk(layout, { dialog, icon, changed, previewSize }) {
  // Only the split tree belongs to a tab. A pane can occupy different leaves in two desks.
  const desks = new WeakMap();
  const split = (axis, a, b, ratio = .5) => ({ axis, a, b, ratio });
  const motions = { left: 'Left', right: 'Right', top: 'Above', bottom: 'Below', swap: 'Swap' };
  const clamp = (n, min, max) => Math.max(min, Math.min(n, max));

  function initial(panes, start = 0, count = panes.length, columns = Math.ceil(Math.sqrt(count))) {
    if (!count) return null;
    if (count === 1) return { id: panes[start].id };
    if (columns === 1) {
      const rows = Math.floor(count / 2);
      return split('y', initial(panes, start, rows, 1), initial(panes, start + rows, count - rows, 1), rows / count);
    }
    const left = Math.floor(columns / 2), n = Math.floor(count * left / columns);
    return split('x', initial(panes, start, n, left), initial(panes, start + n, count - n, columns - left), left / columns);
  }

  // Returning null for a leaf collapses just its parent. Unrelated cuts keep their ratios.
  function replace(tree, visit) {
    if (!tree.axis) return visit(tree);
    const a = replace(tree.a, visit), b = replace(tree.b, visit);
    if (!a || !b) return a || b;
    return a === tree.a && b === tree.b ? tree : split(tree.axis, a, b, tree.ratio);
  }

  function move(tree, id, target, edge) {
    return replace(tree, leaf => {
      if (leaf.id === id) return edge === 'swap' ? { id: target } : null;
      if (leaf.id !== target) return leaf;
      const pane = { id };
      if (edge === 'swap') return pane;
      const axis = edge === 'left' || edge === 'right' ? 'x' : 'y';
      return edge === 'left' || edge === 'top' ? split(axis, pane, leaf) : split(axis, leaf, pane);
    });
  }

  function rotate(t) {
    if (!t.axis) return;
    if (t.axis === 'y') {
      [t.a, t.b] = [t.b, t.a];
      t.ratio = 1 - t.ratio;
      t.axis = 'x';
    } else t.axis = 'y';
    rotate(t.a);
    rotate(t.b);
  }

  function balance(t) {
    if (!t.axis) return;
    const span = t.axis === 'x' ? 'cols' : 'rows';
    t.ratio = t.a[span] / (t.a[span] + t.b[span]);
    balance(t.a);
    balance(t.b);
  }

  function rectangles(t, out = [], x = 0, y = 0, w = 1, h = 1) {
    if (!t) return out;
    if (!t.axis) out.push({ id: t.id, x, y, w, h });
    else if (t.axis === 'x') {
      rectangles(t.a, out, x, y, w * t.ratio, h);
      rectangles(t.b, out, x + w * t.ratio, y, w * (1 - t.ratio), h);
    } else {
      rectangles(t.a, out, x, y, w, h * t.ratio);
      rectangles(t.b, out, x, y + h * t.ratio, w, h * (1 - t.ratio));
    }
    return out;
  }

  function sync(key) {
    let desk = desks.get(key);
    const panes = key.panes;
    if (desk && desk.ids.size === panes.length && panes.every(p => desk.ids.has(p.id))) return desk;
    const ids = new Set(panes.map(p => p.id));
    if (!desk) {
      desk = { tree: initial(panes), ids, left: 0, top: 0, revision:0 };
      desks.set(key, desk);
      return desk;
    }
    if (desk.tree) desk.tree = replace(desk.tree, leaf => ids.has(leaf.id) ? leaf : null);
    if (!desk.tree) desk.tree = initial(panes);
    else for (const id of ids) {
      if (desk.ids.has(id)) continue;
      // Split the largest remaining tile; break ties toward the end of reading order.
      const tile = rectangles(desk.tree).reduce((a, b) => a.w * a.h > b.w * b.h ? a : b);
      desk.tree = move(desk.tree, id, tile.id, tile.w >= tile.h ? 'right' : 'bottom');
    }
    desk.ids = ids;
    return desk;
  }

  function insert(key, id, targetId, edge, ratio) {
    const desk = sync(key);
    if (targetId !== id && desk.ids.has(targetId)) desk.tree = move(desk.tree, id, targetId, edge);
    if (ratio != null) desk.tree.ratio = ratio;
  }

  // Restore the exact cut if siblings haven't changed. Never overwrite a newer arrangement.
  function separate(p) {
    const home = p.tab, desk = sync(home);
    const tree = desk.tree;
    const index = home.panes.indexOf(p);
    home.panes.splice(index,1);
    if (home.last === p) home.last = home.panes[Math.min(index, home.panes.length-1)];
    return {home, index, tree, remainder:sync(home).tree, revision:desk.revision};
  }
  function rejoin(p,{home,tree,remainder,revision,index}) {
    const desk = sync(home);
    const same = desk.tree === remainder && desk.revision === revision;
    home.panes.splice(index,0,p);
    if (same) {
      desk.tree = tree;
      desk.ids.add(p.id);
    } else sync(home);
  }

  const tiles = new Map(), bars = [];
  const gap = 12;
  let current, desk, stacked, barCount, gesture, suppressClick = false;
  const box = (el, x, y, w, h) => {
    el.style.left = x + 'px';
    el.style.top = y + 'px';
    el.style.width = w + 'px';
    el.style.height = h + 'px';
  };

  // Track minimum spans of entire subtrees, not just the two leaves by a divider.
  function measure(t) {
    if (!t.axis) {
      t.cols = t.rows = t.count = 1;
      return;
    }
    measure(t.a);
    measure(t.b);
    t.count = t.a.count + t.b.count;
    t.cols = t.axis === 'x' ? t.a.cols + t.b.cols : Math.max(t.a.cols, t.b.cols);
    t.rows = t.axis === 'y' ? t.a.rows + t.b.rows : Math.max(t.a.rows, t.b.rows);
  }

  function divider() {
    const bar = document.createElement('div');
    bar.className = 'splitter';
    bar.tabIndex = 0;
    bar.setAttribute('role', 'separator');
    bar.title = 'Drag or use arrow keys to resize · Double-click to center';
    layout.append(bar);
    bars.push(bar);
    return bar;
  }

  const percent = n => Math.round(n * 100);
  function position(t, x, y, w, h) {
    if (!t.axis) return box(tiles.get(t.id), x, y, w, h);
    const across = t.axis === 'x' && !stacked;
    const span = stacked ? 'count' : across ? 'cols' : 'rows';
    const unit = (across ? 228 : 270) + gap;
    t.extent = (across ? w : h) - gap;
    t.min = t.a[span] * unit - gap;
    t.max = t.extent - (t.b[span] * unit - gap);
    const size = t.size = clamp(Math.round(t.extent * t.ratio), t.min, t.max);
    const bar = bars[barCount++] || divider();
    bar.split = t;
    bar.setAttribute('aria-orientation', across ? 'vertical' : 'horizontal');
    bar.setAttribute('aria-label', `Resize ${across ? 'width' : 'height'} · Split ${barCount}`);
    bar.setAttribute('aria-valuemin', percent(t.min / t.extent));
    bar.setAttribute('aria-valuemax', percent(t.max / t.extent));
    bar.setAttribute('aria-valuenow', percent(size / t.extent));
    if (across) {
      box(bar, x + size, y, gap, h);
      position(t.a, x, y, size, h);
      position(t.b, x + size + gap, y, t.extent - size, h);
    } else {
      box(bar, x, y + size, w, gap);
      position(t.a, x, y, w, size);
      position(t.b, x, y + size + gap, w, t.extent - size);
    }
  }

  function paint() {
    barCount = 0;
    const root = desk?.tree;
    if (root) {
      stacked = layout.offsetWidth < 540;
      const rows = stacked ? root.count : root.rows;
      const width = stacked ? layout.clientWidth : Math.max(layout.clientWidth, root.cols * (262 + gap) - gap);
      const height = Math.max(layout.clientHeight, rows * ((stacked ? 365 : 300) + gap) - gap);
      position(root, 0, 0, width, height);
    }
    while (bars.length > barCount) bars.pop().remove();
  }

  new ResizeObserver(paint).observe(layout);

  function render(key, nodes) {
    cancel();
    if (desk) {
      desk.left = layout.scrollLeft;
      desk.top = layout.scrollTop;
    }
    const input = document.activeElement;
    const editing = key === current && layout.contains(input) && input.matches('textarea');
    const owner = editing && +input.closest('article').dataset.pane;
    current = key;
    desk = sync(key);
    tiles.clear();
    for (const node of nodes) {
      tiles.set(+node.dataset.pane, node);
      node.querySelector('.grip').setAttribute('aria-haspopup', 'dialog');
    }
    layout.replaceChildren(...nodes, ...bars);
    if (desk.tree) measure(desk.tree);
    paint();
    layout.scrollTo(desk.left, desk.top);
    if (editing) {
      const next = tiles.get(owner)?.querySelector('textarea');
      if (next) {
        next.focus({ preventScroll: true });
        if (input.value === next.value) next.setSelectionRange(input.selectionStart, input.selectionEnd, input.selectionDirection);
      }
    }
  }

  // Moving/resizing only changes rectangles. Never reparent a live terminal or editor.
  function commit(tree, id) {
    desk.tree = tree;
    measure(tree);
    paint();
    tiles.get(id).scrollIntoView({ block: 'nearest', inline: 'nearest' });
    changed();
  }

  function resize(t, size) {
    desk.revision++;
    size = clamp(Math.round(size), t.min, t.max);
    if (t.size === size) return;
    t.ratio = size / t.extent;
    paint();
    if (gesture) previewSize();
    else changed();
  }

  function menu(id) {
    const pane = current.panes.find(p => p.id === id);
    const others = current.panes.filter(p => p !== pane);
    if (!others.length) {
      dialog('Arrange pane', `<div id="arrange"><div class="arrange-alone">${icon('tiles')}Only pane in this tab</div>
        <p>With two or more panes, drag a header to split or swap, or use this menu to choose a position.</p></div>`, 'arrange');
      return;
    }
    const moves = Object.entries(motions).map(([action, label]) => `<button data-arrange="${action}"><span aria-hidden="true"></span>${label}</button>`).join('');
    dialog('Arrange pane', `<div id="arrange">
      <div class="arrange-source">${icon('move')}<strong></strong><small>Move relative to</small></div>
      <div class="arrange-targets" role="group" aria-label="Target pane"></div>
      <div class="arrange-moves">${moves}</div>
      <div class="arrange-tools">
        <button data-arrange="rotate" aria-label="Rotate layout clockwise"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M20 10a8 8 0 1 0-.6 5M20 4v6h-6"/></svg>Rotate 90°</button>
        <button data-arrange="balance">${icon('tiles')}Balance</button>
        <button data-arrange="resize" aria-expanded="false" aria-controls="arrangeSizes">${icon('side')}Resize</button>
      </div>
      <div id="arrangeSizes" hidden></div>
      <small>${stacked ? 'Columns stack on narrow screens. ' : ''}Drag a header to an edge to split, or to the center to swap. Drag a divider to resize.</small>
    </div>`, 'arrange');
    const menu = document.getElementById('arrange');
    menu.querySelector('strong').textContent = pane.name;
    const targets = menu.querySelector('.arrange-targets');
    let target = others[0].id;
    for (const p of others) {
      const button = document.createElement('button');
      button.dataset.target = p.id;
      button.textContent = button.title = p.name;
      const mark = tiles.get(p.id).querySelector('img.tool');
      if (mark) button.prepend(mark.cloneNode());
      targets.append(button);
    }
    function previews() {
      for (const button of targets.children) button.setAttribute('aria-pressed', +button.dataset.target === target);
      for (const button of menu.querySelectorAll('.arrange-moves button')) {
        const tree = move(desk.tree, id, target, button.dataset.arrange);
        button.firstElementChild.innerHTML = rectangles(tree).map(r => `<i class="${r.id === id ? 'moving' : r.id === target ? 'destination' : ''}" style="left:${100*r.x}%;top:${100*r.y}%;width:${100*r.w}%;height:${100*r.h}%"></i>`).join('');
      }
    }
    previews();
    const sizes = menu.querySelector('#arrangeSizes');
    function ranges() {
      // The innermost cut on each axis owns this tile's width or height.
      const seen = new Set();
      function visit(t) {
        if (!t.axis) return t.id === id;
        const first = visit(t.a);
        if (!first && !visit(t.b)) return false;
        const axis = stacked ? 'y' : t.axis;
        if (!seen.has(axis)) {
          seen.add(axis);
          const label = document.createElement('label');
          label.innerHTML = `${axis === 'x' ? 'Width' : 'Height'}<input type="range"><output></output>`;
          const input = label.querySelector('input'), output = label.querySelector('output');
          input.max = first ? t.max : t.extent - t.min;
          input.min = first ? t.min : t.extent - t.max;
          input.value = first ? t.size : t.extent - t.size;
          const update = () => { output.value = percent(input.valueAsNumber / t.extent) + '%'; };
          update();
          input.oninput = () => {
            resize(t, first ? input.valueAsNumber : t.extent - input.valueAsNumber);
            update();
            previews();
          };
          sizes.append(label);
        }
        return true;
      }
      visit(desk.tree);
    }
    menu.onclick = e => {
      const button = e.target.closest('button');
      if (!button) return;
      if (button.dataset.target) {
        target = +button.dataset.target;
        return previews();
      }
      const action = button.dataset.arrange;
      if (action === 'resize') {
        sizes.hidden = !sizes.hidden;
        button.setAttribute('aria-expanded', !sizes.hidden);
        if (!sizes.hidden) {
          sizes.replaceChildren();
          ranges();
          sizes.querySelector('input').focus();
        }
        return;
      }
      document.getElementById('modal').close();
      if (action === 'rotate') { desk.revision++; rotate(desk.tree); }
      else if (action === 'balance') { desk.revision++; balance(desk.tree); }
      else return commit(move(desk.tree, id, target, action), id);
      commit(desk.tree, id);
    };
  }

  const preview = document.createElement('div');
  preview.className = 'split-preview';
  preview.setAttribute('aria-hidden', 'true');

  function drag() {
    const g = gesture;
    const { x, y } = g;
    const r = layout.getBoundingClientRect();
    const tile = document.elementFromPoint(x, y)?.closest('article[data-pane]');
    const target = tile && +tile.dataset.pane;
    if (!tile || !layout.contains(tile) || target === g.id) {
      preview.remove();
      g.target = null;
    } else {
      const b = tile.getBoundingClientRect();
      const dx = (x - b.left) / b.width, dy = (y - b.top) / b.height;
      const horizontal = stacked ? 1 : Math.min(dx, 1 - dx), vertical = Math.min(dy, 1 - dy);
      const edge = Math.min(horizontal, vertical) > .30 ? 'swap'
        : horizontal < vertical ? (dx < .5 ? 'left' : 'right') : (dy < .5 ? 'top' : 'bottom');
      if (g.target !== target || g.edge !== edge) {
        g.target = target;
        g.edge = preview.dataset.drop = edge;
        preview.textContent = motions[edge];
        const w = b.width, h = b.height;
        box(preview, b.left - r.left + layout.scrollLeft + (edge === 'right' ? w / 2 : 0),
          b.top - r.top + layout.scrollTop + (edge === 'bottom' ? h / 2 : 0),
          edge === 'left' || edge === 'right' ? w / 2 : w, edge === 'top' || edge === 'bottom' ? h / 2 : h);
        layout.append(preview);
      }
    }
    // Reach off-screen drop targets without releasing a captured finger or mouse.
    if (x < r.left || x > r.right || y < r.top || y > r.bottom) return;
    const vx = x < r.left + 32 ? -10 : x > r.right - 32 ? 10 : 0;
    const vy = y < r.top + 32 ? -10 : y > r.bottom - 32 ? 10 : 0;
    if (!vx && !vy) return;
    const left = layout.scrollLeft, top = layout.scrollTop;
    layout.scrollBy(vx, vy);
    if (left !== layout.scrollLeft || top !== layout.scrollTop) g.frame = requestAnimationFrame(drag);
  }

  function hold() {
    const g = gesture;
    clearTimeout(g.timer);
    g.held = true;
    g.left = layout.scrollLeft;
    g.top = layout.scrollTop;
    layout.classList.add('arranging');
    tiles.get(g.id).classList.add('held');
  }

  function finish(apply) {
    const g = gesture;
    gesture = null;
    if (g.handle.hasPointerCapture(g.pointer)) g.handle.releasePointerCapture(g.pointer);
    if (g.split) {
      g.handle.classList.remove('resizing');
      if (g.ratio !== g.split.ratio) {
        if (apply) changed();
        else {
          g.split.ratio = g.ratio;
          paint();
          previewSize();
        }
      }
      return;
    }
    clearTimeout(g.timer);
    suppressClick = g.held || !apply;
    if (!g.held) return;
    cancelAnimationFrame(g.frame);
    layout.classList.remove('arranging');
    tiles.get(g.id).classList.remove('held');
    preview.remove();
    if (apply && g.target != null) commit(move(desk.tree, g.id, g.target, g.edge), g.id);
    else layout.scrollTo(g.left, g.top);
  }

  function cancel() { if (gesture) finish(false); }
  function headerFor(el) {
    const header = el.closest('article > header, .trailBrowser .bl-bar');
    const control = el.closest('button, a, input, textarea, [role="button"], [contenteditable]');
    return header && (!control || control.matches('.grip')) ? header : null;
  }
  layout.addEventListener('pointerdown', e => {
    if (gesture || !e.isPrimary || e.button !== 0) return;
    suppressClick = false;
    const handle = e.target.closest('.splitter') || headerFor(e.target);
    if (!handle) return;
    e.preventDefault();
    const split = handle.split;
    const active = document.activeElement;
    if (!layout.contains(active) || (split && !active.matches('textarea'))) {
      (split ? handle : handle.querySelector('.grip')).focus({ preventScroll: true });
    }
    handle.setPointerCapture(e.pointerId);
    const g = gesture = { pointer: e.pointerId, handle, x: e.clientX, y: e.clientY, split };
    if (split) {
      handle.classList.add('resizing');
      g.ratio = split.ratio;
      g.size = split.size;
    } else {
      g.id = +handle.closest('article').dataset.pane;
      if (tiles.size > 1) g.timer = setTimeout(hold, 240);
    }
  });
  layout.addEventListener('pointermove', e => {
    const g = gesture;
    if (!g || g.pointer !== e.pointerId) return;
    const dx = e.clientX - g.x, dy = e.clientY - g.y;
    if (g.split) return resize(g.split, g.size + (g.split.axis === 'x' && !stacked ? dx : dy));
    if (tiles.size < 2 || (!g.held && Math.hypot(dx, dy) < 5)) return;
    g.x = e.clientX;
    g.y = e.clientY;
    if (!g.held) hold();
    cancelAnimationFrame(g.frame);
    drag();
  });
  layout.addEventListener('pointerup', e => { if (gesture?.pointer === e.pointerId) finish(true); });
  for (const type of ['pointercancel', 'lostpointercapture']) {
    layout.addEventListener(type, e => { if (gesture?.pointer === e.pointerId) cancel(); });
  }
  layout.addEventListener('click', e => {
    const header = headerFor(e.target);
    if (!header) return;
    e.stopPropagation();
    if (!suppressClick || !e.detail) menu(+header.closest('article').dataset.pane);
    suppressClick = false;
  });
  layout.addEventListener('dblclick', e => {
    const t = e.target.split;
    if (t) resize(t, t.extent / 2);
  });
  layout.addEventListener('keydown', e => {
    if (gesture && e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      return cancel();
    }
    const t = e.target.split;
    if (!t || gesture) return;
    const across = t.axis === 'x' && !stacked;
    const step = t.extent * (e.shiftKey ? .01 : .05);
    let size;
    if (e.key === (across ? 'ArrowLeft' : 'ArrowUp')) size = t.size - step;
    else if (e.key === (across ? 'ArrowRight' : 'ArrowDown')) size = t.size + step;
    else if (e.key === 'Home') size = t.min;
    else if (e.key === 'End') size = t.max;
    else if (e.key === 'Enter') size = t.extent / 2;
    else return;
    e.preventDefault();
    resize(t, size);
  });

  return { render, geometry: key => rectangles(sync(key).tree), insert, separate, rejoin };
}
