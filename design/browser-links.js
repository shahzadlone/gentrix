'use strict';

// A workspace owns its browser tabs. Bundled pages inside one report navigation
// to that tab rather than creating a second workspace around every link.
const browserLinks = (() => {
  let launch;
  const embedded = window.name === 'gentrix-link' && window.parent !== window;
  const base = new URL('.', location.href);
  const local = url => url.startsWith(base.href);
  const pages = new Set();
  const menu = document.createElement('dialog');
  menu.id = 'linkMenu';
  menu.setAttribute('aria-label', 'Open link');
  menu.innerHTML = `<button autofocus>Open in browser tab <small>Default</small></button>
    <a data-external target="_blank" rel="noopener noreferrer">Open externally ↗</a>`;
  document.body.append(menu);
  const outside = menu.querySelector('a');
  menu.onclick = event => { if (event.target === menu || event.target === outside) menu.close(); };

  function suspend() {
    const dialogs = [...document.querySelectorAll('dialog[open]')].filter(d => d !== menu);
    const saved = dialogs.map(d => [d, d.querySelector('button:last-of-type'), d.scrollTop]);
    const focused = document.activeElement;
    for (const dialog of dialogs.reverse()) {
      if (dialog.id === 'review') dialog.dataset.suspended = 'true';
      dialog.close();
    }
    return () => {
      if (saved.some(([dialog, marker]) => marker && !dialog.contains(marker))) return;
      for (const [dialog,,scroll] of saved) {
        delete dialog.dataset.suspended;
        dialog.showModal();
        dialog.scrollTop = scroll;
      }
      if (focused?.isConnected) focused.focus({ preventScroll: true });
    };
  }
  function open(url, label) {
    if (embedded) {
      parent.postMessage({ type: 'gentrix-follow', url }, '*');
    } else if (launch) {
      launch(url, label, suspend());
    } else {
      location.assign(url);
    }
  }
  function create(url, label, back, close) {
    const root = document.createElement('div');
    root.className = 'webSurface';
    root.innerHTML = `<div class="linkBar pane-title">
      <button data-home title="Leave this tab open and return to work">← Return</button>
      <button data-prev aria-label="Previous page">‹</button><button data-next aria-label="Next page">›</button>
      <b></b><a data-external target="_blank" rel="noopener noreferrer">Open externally ↗</a>
      ${close ? '<button data-exit aria-label="Close browser tab">×</button>' : ''}</div>
      <iframe name="gentrix-link" title="Gentrix browser content" referrerpolicy="no-referrer" allow="microphone 'none'; camera 'none'"></iframe>`;
    const frame = root.querySelector('iframe');
    const prev = root.querySelector('[data-prev]'), next = root.querySelector('[data-next]');
    const entries = [url];
    let index = 0;
    function paint() {
      const url = entries[index];
      const target = new URL(url);
      const heading = root.querySelector('b');
      heading.textContent = local(url) ? target.pathname.split('/').pop() + target.search + target.hash : url;
      heading.title = url;
      root.querySelector('a').href = url;
      prev.disabled = !index;
      next.disabled = index === entries.length - 1;
    }
    function display() {
      const url = entries[index];
      if (local(url)) frame.removeAttribute('sandbox');
      else frame.setAttribute('sandbox', 'allow-scripts allow-forms');
      frame.src = url;
      paint();
    }
    function follow(url, navigate) {
      if (url === entries[index]) return;
      entries.splice(++index, Infinity, url);
      if (navigate) display(); else paint();
    }
    prev.onclick = () => { index--; display(); };
    next.onclick = () => { index++; display(); };
    root.querySelector('[data-home]').onclick = back;
    if (close) root.querySelector('[data-exit]').onclick = close;
    frame.title = label;
    const page = { root, frame, follow, back, url: () => entries[index], mount(node) { pages.add(page); node.append(root); }, dispose() { pages.delete(page); root.remove(); } };
    display();
    return page;
  }
  window.addEventListener('message', e => {
    const page = [...pages].find(p => p.frame.contentWindow && p.frame.contentWindow === e.source);
    if (!page || page.frame.hasAttribute('sandbox')) return;
    const data = e.data;
    if (data?.type === 'gentrix-return') return page.back();
    if (typeof data?.url !== 'string') return;
    if (data.type === 'gentrix-page' && local(data.url)) page.follow(data.url, false);
    if (data.type === 'gentrix-follow' && (local(data.url) || /^https?:\/\//.test(data.url))) page.follow(data.url, true);
  });
  if (embedded) {
    const report = () => parent.postMessage({ type: 'gentrix-page', url: location.href }, '*');
    window.addEventListener('load', report);
    window.addEventListener('hashchange', report);
    window.addEventListener('keydown', e => {
      if (e.key === 'Escape' && !e.defaultPrevented && !document.querySelector('dialog[open],:popover-open')) {
        parent.postMessage({ type: 'gentrix-return' }, '*');
      }
    });
  }
  function link(e) {
    const a = e.target.closest?.('a[href]:not([download])');
    return a && ['file:', 'https:', 'http:'].includes(a.protocol) ? a : null;
  }
  function choose(a, x, y) {
    outside.href = a.href;
    menu.querySelector('button').onclick = () => {
      menu.close();
      open(a.href, a.textContent.trim());
    };
    menu.showModal();
    menu.style.left = Math.max(4, Math.min(x, innerWidth - menu.offsetWidth - 4)) + 'px';
    menu.style.top = Math.max(4, Math.min(y, innerHeight - menu.offsetHeight - 4)) + 'px';
  }
  document.addEventListener('contextmenu', e => {
    const a = link(e);
    if (!a || menu.contains(a)) return;
    e.preventDefault();
    choose(a, e.clientX, e.clientY);
  }, true);
  window.addEventListener('keydown', e => {
    if (menu.open || document.getElementById('navFAQ')?.open) e.stopPropagation();
    if (e.key !== 'ContextMenu' && !(e.shiftKey && e.key === 'F10')) return;
    const a = link(e);
    if (!a || menu.open) return;
    e.preventDefault();
    const r = a.getBoundingClientRect();
    choose(a, r.left, r.bottom);
  }, true);
  document.addEventListener('click', e => {
    const a = link(e);
    if (!a || a.matches('[data-external],[data-help]') || a.getAttribute('href').startsWith('#') ||
        e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
    e.preventDefault();
    e.stopPropagation();
    open(a.href, a.textContent.trim());
  }, true);
  return { connect(handler) { launch = handler; }, create, open };
})();
