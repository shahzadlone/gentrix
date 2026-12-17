'use strict';

// One in-memory envelope shared by both ends, independent of notes and Focus views.
function createPeerMail({workers, hostOf, source, mark, icon, visit, render, dialog}) {
  const $ = id => document.getElementById(id);
  const messages = [];
  const drafts = new Map();
  const example = {};
  const address = p => `${source(p)} · #${p.id}`;
  const label = p => `${p.kind} · ${p.name}`;
  const preview = text => text.trim().split('\n', 1)[0];

  function hold(p) {
    if (!hostOf(p).online) return 'offline';
    if (p.atShell) return 'at shell';
    if (p.draft) return 'draft';
    if (p.state === 'Needs you') return 'needs you';
    return '';
  }

  function status(m) {
    if (m.steer) return 'Steer accepted';
    if (m.accepted) return 'Accepted into context';
    const reason = hold(m.to);
    return reason ? `Held · ${reason}` : 'Queued';
  }

  function update(card, m) {
    const badge = card.querySelector('.peer-status');
    const state = status(m);
    if (badge.textContent !== state) badge.textContent = state;
    card.classList.toggle('peer-held', !m.steer && !m.accepted && !!hold(m.to));
    const accept = card.querySelector('[data-peer-accept]');
    if (accept) accept.disabled = !!hold(m.to);
    const receipt = card.querySelector('.peer-read');
    const text = (m.read ? 'Read' : 'Unread') + (m.replied ? ' · Replied' : '');
    if (receipt.textContent !== text) receipt.textContent = text;
  }

  // Typing must never replace the textarea, move the caret or unfold a card.
  function refresh() {
    if (!messages.length) return;
    for (const card of $('layout').querySelectorAll('[data-peer-mail]')) {
      update(card, messages[card.dataset.peerMail - 1]);
    }
  }

  function locate(p, m) {
    return $('layout').querySelector(`[data-pane="${p.id}"] [data-peer-mail="${m.id}"] summary`);
  }

  function jump(p, m) {
    $('modal').close();
    visit(p);
    const summary = locate(p, m);
    if (summary) {
      summary.focus({preventScroll:true});
      summary.scrollIntoView({block:'nearest', inline:'nearest'});
    }
  }

  function visitLabel(p) {
    return hostOf(p).online ? `Open ${p.kind} ↗` : `Machines · ${hostOf(p).name} offline`;
  }

  function envelope(m, p, view, canType) {
    const incoming = p === m.to;
    const peer = incoming ? m.from : m.to;
    const card = document.createElement('details');
    card.className = 'peer-card';
    card.dataset.peerMail = m.id;
    card.dataset.peerSide = incoming ? 'in' : 'out';
    const side = incoming ? 'inOpen' : 'outOpen';
    card.open = !!m[side];
    card.ontoggle = () => { m[side] = card.open; };
    card.innerHTML = `<summary>
        <span class="peer-by">${mark(peer)}<strong></strong><time></time>${icon('arrow')}</span>
        <span class="peer-preview"></span>
        <span class="peer-facts"><span class="peer-status"></span><span class="peer-read"></span></span>
      </summary>
      <div class="peer-full">
        <div class="peer-meta"></div>
        <div class="peer-text" dir="auto"></div>
        <div class="peer-actions"><button data-peer-visit></button></div>
      </div>`;
    card.querySelector('strong').textContent = `${incoming ? 'From' : 'To'} ${peer.kind} · ${hostOf(peer).name}`;
    card.querySelector('time').textContent = m.time;
    card.querySelector('.peer-preview').textContent = preview(m.text);
    card.querySelector('.peer-meta').textContent = `${peer.name} · ${address(peer)}\n${m.kind} M${m.id}${m.reply ? ` to M${m.reply.id}` : ''} · ${m.steer ? 'Sample turn' : 'Queue'} · Simulation`;
    card.querySelector('.peer-text').textContent = m.text;
    const link = card.querySelector('[data-peer-visit]');
    link.textContent = visitLabel(peer);
    link.onclick = () => jump(peer, m);
    if (incoming && canType) {
      const actions = card.querySelector('.peer-actions');
      if (!m.read) {
        actions.insertAdjacentHTML('beforeend', '<button data-peer-read>Mark read</button>');
        actions.lastChild.onclick = e => {
          m.read = true;
          e.currentTarget.remove();
          refresh();
          card.querySelector('summary').focus({preventScroll:true});
        };
      }
      if (!m.steer && !m.accepted) {
        actions.insertAdjacentHTML('beforeend', '<button data-peer-accept title="Simulate adding this message to context">Accept into context</button>');
        actions.lastChild.onclick = e => {
          if (hold(p)) return;
          m.accepted = true;
          e.currentTarget.remove();
          refresh();
          card.querySelector('summary').focus({preventScroll:true});
        };
      }
      actions.insertAdjacentHTML('beforeend', `<button data-peer-reply aria-haspopup="dialog">${icon('back')}Reply</button>`);
      actions.lastChild.onclick = () => compose(p, view, m);
    }
    update(card, m);
    return card;
  }

  function mount(p, node, canType) {
    const thread = node.querySelector('.thread');
    const view = node.dataset.view;
    if (!thread || view === 'review') return;
    if (canType) {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.peerCompose = p.id;
      button.setAttribute('aria-haspopup', 'dialog');
      button.title = `Message another agent from ${p.name}`;
      button.innerHTML = `${icon('inbox')}Message`;
      button.onclick = () => compose(p, view);
      node.querySelector('header small').after(button);
    }
    for (const m of messages) {
      if (m.from === p || m.to === p) thread.append(envelope(m, p, view, canType));
    }
  }

  function showReceipt(m) {
    render();
    const own = locate(m.from, m);
    own.scrollIntoView({block:'nearest', inline:'nearest'});
    dialog('Message receipt', `<div id="peerReceipt" class="peer-panel">
      <div class="peer-person">${mark(m.to)}<div><strong></strong><small></small></div></div>
      <div class="peer-preview" dir="auto"></div>
      <div class="peer-result" role="status"></div>
      <small>Local simulation · No model call, terminal input or change of control.</small>
      <div class="peer-end"><button data-close>Done</button><button class="peer-primary" data-peer-visit></button></div>
    </div>`, 'peer-messages');
    const receipt = $('peerReceipt');
    receipt.querySelector('strong').textContent = `${m.from.kind} → ${label(m.to)}`;
    receipt.querySelector('.peer-person small').textContent = address(m.to);
    receipt.querySelector('.peer-preview').textContent = preview(m.text);
    receipt.querySelector('.peer-result').textContent = `M${m.id} · ${status(m)} · ${m.steer ? 'Sample turn, not queued' : 'Unread'}`;
    receipt.classList.toggle('peer-held', !!hold(m.to));
    const open = receipt.querySelector('[data-peer-visit]');
    open.textContent = visitLabel(m.to);
    open.onclick = () => jump(m.to, m);
    open.focus();
    $('modal').addEventListener('close', () => {
      if (own.isConnected && !$('modal').open) own.focus({preventScroll:true});
    }, {once:true});
  }

  function compose(from, view, reply = null, sample = null) {
    const key = reply || (sample ? example : from);
    const draft = drafts.get(key) || {
      to: reply ? reply.from : sample,
      text: sample ? 'Could you check whether the cold run includes the index rebuild?\nPlease reply here before we compare the two timings.' : '',
      kind: sample ? 'Question' : 'Note'
    };
    dialog(reply ? `Reply to M${reply.id}` : 'Message an agent', `<div id="peerCompose" class="peer-panel">
      <div class="peer-person">${mark(from)}<div><strong></strong><small></small></div><span>Simulation</span></div>
      <div class="peer-destination">
        <label for="peerTo">To</label><select id="peerTo"></select>
        <small id="peerRoute"></small>
      </div>
      ${reply ? '<div class="peer-preview" dir="auto"></div>' : ''}
      <div class="peer-body">
        <div><label for="peerText">${reply ? 'Your reply' : 'Message'}</label>
        ${reply ? '' : '<select id="peerKind" aria-label="Message type"><option>Note</option><option>Question</option><option>Report</option><option>Handoff</option></select>'}</div>
        <textarea id="peerText" rows="4" dir="auto" placeholder="Write to this agent…"></textarea>
      </div>
      <fieldset aria-describedby="peerReason"><legend>Delivery</legend>
        <label><input id="peerQueue" type="radio" name="peerMode" checked>Queue</label>
        <label><input id="peerSteer" type="radio" name="peerMode">Steer now</label>
      </fieldset>
      <div id="peerReason" role="status"></div>
      <div class="peer-end"><small>Only this text · Stays on this page</small><button id="peerSend" class="peer-primary"></button></div>
    </div>`, 'peer-messages');
    const panel = $('peerCompose');
    const picker = $('peerTo'), text = $('peerText'), send = $('peerSend'), steer = $('peerSteer');
    panel.querySelector('strong').textContent = `From ${label(from)}`;
    panel.querySelector('small').textContent = address(from);
    if (reply) {
      picker.disabled = true;
      panel.querySelector('.peer-preview').textContent = preview(reply.text);
    } else {
      picker.add(new Option('Choose an agent…', ''));
      $('peerKind').value = draft.kind;
      $('peerKind').onchange = e => { draft.kind = e.target.value; drafts.set(key, draft); };
    }
    for (const p of workers) {
      if (p === from || (reply && p !== reply.from)) continue;
      const state = hostOf(p).online ? p.state : 'Offline';
      picker.add(new Option(`${label(p)} · ${hostOf(p).name} · ${state}`, p.id));
    }
    picker.value = draft.to?.id ?? '';
    text.value = draft.text;

    function validate() {
      send.disabled = !draft.to || !draft.text.trim();
    }
    function explain() {
      const p = draft.to;
      const reason = p && hold(p);
      $('peerRoute').textContent = p ? address(p) : 'Select one existing session. No new agent will start.';
      steer.disabled = !p || !!reason || p.state !== 'Working';
      const hint = $('peerReason');
      hint.classList.toggle('peer-held', !!reason);
      if (!p) hint.textContent = 'Queue for review, or steer an active sample turn.';
      else if (reason === 'offline') hint.textContent = `Held · ${hostOf(p).name} offline. Reconnect in Machines to release the queue.`;
      else if (reason === 'at shell') hint.textContent = 'Held · harness paused. Resume the session to receive mail. Nothing will be typed into the shell.';
      else if (reason === 'draft') hint.textContent = 'Held · draft in progress. Record or clear the recipient’s note to release the queue.';
      else if (reason) hint.textContent = 'Held · needs you. A message cannot answer the open question.';
      else if (steer.disabled) hint.textContent = 'Queue only · No active sample turn to steer.';
      else if (steer.checked) hint.textContent = 'Add to the current sample turn now. No second copy in the queue.';
      else hint.textContent = 'Wait for review. The current sample turn stays unchanged.';
      send.textContent = steer.checked ? 'Send steer' : reply ? 'Send reply' : 'Send message';
      validate();
    }
    picker.onchange = () => {
      draft.to = workers.find(p => p.id === +picker.value);
      drafts.set(key, draft);
      $('peerQueue').checked = true;
      explain();
    };
    text.oninput = () => { draft.text = text.value; drafts.set(key, draft); validate(); };
    $('peerQueue').onchange = steer.onchange = explain;
    send.onclick = () => {
      const to = draft.to;
      if (from.writer !== view || !hostOf(from).online || !workers.includes(to) || (reply && to !== reply.from)) {
        $('peerReason').textContent = 'The route changed. Nothing sent. Reopen from the editing view.';
        return;
      }
      if (steer.checked && (hold(to) || to.state !== 'Working')) {
        explain();
        $('peerReason').textContent = 'Steering unavailable. Select Queue or close without sending.';
        return;
      }
      send.disabled = true;
      const m = {id:messages.length + 1, from, to, reply, text:draft.text, kind:reply ? 'Reply' : draft.kind,
        steer:steer.checked, time:new Date().toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})};
      messages.push(m);
      if (reply) reply.replied = true;
      drafts.delete(key);
      showReceipt(m);
    };
    explain();
    (draft.to ? text : picker).focus();
  }

  function demo() {
    const from = workers[0];
    $('modal').close();
    visit(from);
    if (!hostOf(from).online || from.atShell) return;
    // Follow an existing writer, never take its control for the walkthrough.
    if (from.writer === 'focus') $('layout').querySelector(`[data-focus-pane="${from.id}"]`).click();
    compose(from, from.writer, null, workers.find(p => p.kind === 'Pi' && !p.parent));
  }

  function hasDraft(p) {
    for (const [key, draft] of drafts) {
      if (draft.text && (!p || key === p || key.to === p || (key === example && p === workers[0]))) return true;
    }
    return false;
  }
  return {mount, refresh, demo, hasDraft};
}
