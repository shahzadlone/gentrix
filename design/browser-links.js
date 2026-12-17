'use strict';

// Native dialogs keep the underlying chooser (and its draft) alive and inert.
(() => {
  function overlay(id, label, body) {
    const dialog = document.createElement('dialog');
    dialog.id = id;
    dialog.setAttribute('aria-label', label);
    dialog.innerHTML = body;
    document.body.append(dialog);
    dialog.addEventListener('click', e => {
      if (e.target === dialog) dialog.close();
    });
    return dialog;
  }

  const pane = overlay('linkPane', 'Gentrix browser', `<div class="linkBar">
    <span>Browser</span><b></b><a data-external target="_blank" rel="noopener noreferrer">Open externally ↗</a>
    <button autofocus aria-label="Close browser pane">×</button></div>
    <iframe name="gentrix-link" title="Gentrix browser content" referrerpolicy="no-referrer" allow="microphone 'none'; camera 'none'"></iframe>`);
  const frame = pane.querySelector('iframe');
  const external = pane.querySelector('a');
  const menu = overlay('linkMenu', 'Open link', `<button autofocus>Open in browser pane <small>Default</small></button>
    <a data-external target="_blank" rel="noopener noreferrer">Open externally ↗</a>`);
  const outside = menu.querySelector('a');
  pane.querySelector('button').onclick = () => pane.close();
  pane.onclose = () => frame.removeAttribute('src');
  function address(url, title) {
    external.href = url;
    const label = pane.querySelector('b');
    label.textContent = title;
    label.title = url;
  }
  function open(url, title) {
    if (embedded) {
      location.assign(url);
      return;
    }
    address(url, title);
    const destination = new URL(url);
    if (destination.protocol === 'file:' || destination.origin === location.origin) frame.removeAttribute('sandbox');
    else frame.setAttribute('sandbox', 'allow-scripts allow-forms');
    frame.src = url;
    pane.showModal();
  }
  // Keep the external action pointed at the current bundled chapter, even on file://.
  window.addEventListener('message', e => {
    if (!pane.open || e.source !== frame.contentWindow || frame.hasAttribute('sandbox')) return;
    const data = e.data;
    if (data?.type === 'gentrix-close') pane.close();
    if (data?.type === 'gentrix-page' && typeof data.url === 'string' && data.url.startsWith(new URL('.', location.href).href)) {
      address(data.url, data.title);
    }
  });
  const embedded = window.name === 'gentrix-link' && window.parent !== window;
  if (embedded) {
    const report = () => parent.postMessage({ type: 'gentrix-page', url: location.href, title: document.title }, '*');
    window.addEventListener('load', report);
    window.addEventListener('hashchange', report);
    window.addEventListener('keydown', e => {
      if (e.key === 'Escape' && !e.defaultPrevented && !document.querySelector('dialog[open],:popover-open')) {
        parent.postMessage({ type: 'gentrix-close' }, '*');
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
  outside.onclick = () => menu.close();
  document.addEventListener('contextmenu', e => {
    const a = link(e);
    if (!a || menu.contains(a)) return;
    e.preventDefault();
    choose(a, e.clientX, e.clientY);
  }, true);
  window.addEventListener('keydown', e => {
    if (menu.open || pane.open || document.getElementById('navFAQ')?.open) e.stopPropagation();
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
})();
