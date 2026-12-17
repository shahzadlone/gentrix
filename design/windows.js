'use strict';

// A floating window still owns its leaf. Docking reveals that spot in the tree again.
const paneWindows = (() => {
  let order = 0;
  function initial(count) {
    const offset = 24 * (count % 6);
    const { clientWidth, clientHeight } = $('tiles');
    return {
      x: 36 + offset, y: 24 + offset,
      width: Math.max(380, Math.round(clientWidth * .52)),
      height: Math.max(285, Math.round(clientHeight * .66)),
      order: ++order,
    };
  }
  function open(task, tab) {
    const windows = task.windows ||= new Map();
    windows.set(tab, initial(windows.size));
  }
  function raise(task, tab) {
    const rect = task.windows?.get(tab);
    if (rect && rect.order !== order) rect.order = ++order;
    if (rect && tab.panel?.parentElement?.classList.contains('pane-window')) tab.panel.parentElement.style.zIndex = rect.order;
  }
  function frame(tab, rect) {
    const frame = document.createElement('section');
    frame.className = 'pane-window';
    frame.setAttribute('aria-label', taskTabs.title(tab) + ' window');
    frame.innerHTML = `<div class="window-bar row"><button class="window-grip row" title="Drag or use arrow keys to move · Shift + arrows to resize">${icon('screen')}<span class="clip">${esc(taskTabs.title(tab))}</span></button><button class="row" data-act="dock">${icon('Pair')} Dock</button></div>
      <button class="window-corner" aria-label="Resize window with arrow keys or drag" title="Resize window"></button>`;
    frame.insertBefore(tab.panel, frame.lastElementChild);
    frame.style.zIndex = rect.order;
    function paint() {
      for (const key of ['x','y','width','height']) frame.style.setProperty('--' + key, rect[key] + 'px');
    }
    paint();
    const grip = frame.querySelector('.window-grip'), corner = frame.lastElementChild;
    function move(resize, left, top, width, height, dx, dy) {
      const maxWidth = $('tiles').clientWidth, maxHeight = $('tiles').clientHeight;
      if (resize) {
        rect.width = Math.min(maxWidth - left, Math.max(320, width + dx));
        rect.height = Math.min(maxHeight - top, Math.max(225, height + dy));
      } else {
        rect.x = Math.max(0, Math.min(maxWidth - width, left + dx));
        rect.y = Math.max(0, Math.min(maxHeight - height, top + dy));
      }
      paint();
    }
    for (const handle of [grip, corner]) {
      handle.onpointerdown = e => {
        handle.setPointerCapture(e.pointerId);
        const { offsetLeft: x, offsetTop: y, offsetWidth: w, offsetHeight: h } = frame;
        handle.onpointermove = p => move(handle === corner, x, y, w, h, p.clientX - e.clientX, p.clientY - e.clientY);
      };
      handle.onlostpointercapture = () => handle.onpointermove = null;
      handle.onkeydown = e => {
        const dir = { ArrowLeft: [-12,0], ArrowRight: [12,0], ArrowUp: [0,-12], ArrowDown: [0,12] }[e.key];
        if (!dir || e.defaultPrevented) return;
        e.preventDefault();
        move(handle === corner || e.shiftKey, frame.offsetLeft, frame.offsetTop, frame.offsetWidth, frame.offsetHeight, ...dir);
      };
    }
    return frame;
  }
  return { initial, open, raise, frame };
})();
