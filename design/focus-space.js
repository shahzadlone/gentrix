'use strict';

// Only a local interaction model. Production control belongs to the host, not a view.
function createFocusSpace({hostOf, source, dialog, visit, openFocus, redraw, leave, mark}) {
  const tab = { panes: [], last: null };
  function add(group) {
    for (const p of group) {
      if (!tab.panes.includes(p)) tab.panes.push(p);
    }
    tab.last = group[0] || tab.last;
    openFocus();
  }
  function goToWriter(p) {
    if (p.writer === 'home') visit(p);
    else {
      tab.last = p;
      openFocus();
    }
  }
  function choose(title, message, action, confirm) {
    dialog(title, `<p>${message}</p><div class="resolution"><button data-close>Cancel</button><button id="resolve">${action}</button></div>`);
    document.getElementById('resolve').onclick = () => {
      document.getElementById('modal').close();
      confirm();
    };
  }
  // Validate the whole set before clearing any tile. Drafts at home stay there on unlink.
  function blocked(group) {
    const p = group.find(p => !hostOf(p).online || p.draft.length);
    if (!p) return false;
    if (!hostOf(p).online) {
      dialog('Waiting for the host', `<p>${hostOf(p).name} is offline. We can’t confirm who can type in ${p.name}. No controls changed. Reconnect in Machines before trying again.</p>`);
    } else {
      const where = p.writer === 'focus' ? 'Focus' : source(p);
      choose('Finish the draft first', `<strong>${p.kind} · ${p.name}</strong> has an unsaved draft in ${where}. Record it as a local note or clear the text there. Nothing has moved.`, 'Go to draft', () => goToWriter(p));
    }
    return true;
  }
  function transfer(p, destination) {
    if (p.writer === destination || blocked([p])) return;
    p.writer = destination;
    p.hiddenOriginal = false;
    redraw(p);
  }
  function hideOriginal(p) {
    choose('Keep the original location?', `You’re editing ${p.name} in Focus. You can hide this original behind a return card. It will reopen here when control comes back. This won’t stop the agent or discard the Focus draft.`, 'Hide original', () => {
      p.hiddenOriginal = true;
      redraw(p);
    });
  }
  function remove(group) {
    const writers = group.filter(p => p.writer === 'focus');
    if (blocked(writers)) return;
    for (const p of writers) {
      p.writer = 'home';
      p.hiddenOriginal = false;
    }
    tab.panes = tab.panes.filter(p => !group.includes(p));
    if (!tab.panes.includes(tab.last)) tab.last = tab.panes[0];
    if (tab.panes.length) redraw(tab.last);
    else leave();
  }
  function clear() {
    const writers = tab.panes.filter(p => p.writer === 'focus');
    if (blocked(writers)) return;
    choose('Clear Focus?', `Remove ${tab.panes.length} linked view${tab.panes.length === 1 ? '' : 's'}. ${writers.length ? `Return editing to the original for ${writers.map(p => p.name).join(', ')}.` : 'All originals already own editing.'} No session will stop.`, 'Clear Focus', () => remove(tab.panes));
  }
  function picker(workers) {
    dialog('Add agents to Focus', `<p>Each new view starts read-only. Existing editors stay where they are.</p><div class="focusPicker">${workers.map(p => {
      const present = tab.panes.includes(p);
      const offline = !hostOf(p).online;
      return `<button data-add="${p.id}" ${present || offline ? 'disabled' : ''}>${mark(p)}<span>${p.name}<small>${source(p)}</small></span><small>${present ? 'In Focus' : offline ? 'Offline' : 'Add'}</small></button>`;
    }).join('')}</div>`, 'focus');
  }
  return { tab, add, transfer, hideOriginal, remove, clear, picker };
}
