'use strict';

// Both sides see the same local receipt. There is no second editor or network send.
function createPeerMail({workers, hostOf, source, mark, icon, visit, render}) {
  const messages = new Map();
  let serial = 0;
  const address = p => `${source(p)} · #${p.id}`;
  const words = s => s.toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
  const generic = /^(?:a|an|the|my|our|agent|session|task|pane|tab|worker|harness|machine|space|project|workspace)$/;

  // A short name can be a prefix or one typo away. Never fuzz a machine or ID.
  function near(word, token) {
    if (Math.min(word.length, token.length) < 4) return false;
    if (token.startsWith(word) || word.startsWith(token)) return true;
    if (Math.abs(word.length - token.length) > 1) return false;
    let i = 0;
    while (word[i] === token[i]) i++;
    if (word.length > token.length) return word.slice(i + 1) === token.slice(i);
    if (token.length > word.length) return word.slice(i) === token.slice(i + 1);
    return word.slice(i + 1) === token.slice(i + 1) ||
      (word[i] === token[i+1] && word[i+1] === token[i] && word.slice(i + 2) === token.slice(i + 2));
  }

  function resolve(from, target) {
    const numbered = target.match(/^(?:session\s*)?#(\d+)$/i);
    if (numbered) return workers.filter(p => p !== from && p.id === +numbered[1]);
    const [task, ...places] = target.replace(/^(?:(?:the|my|our|agent|session|one|who is|that's|who's)\s+)*(?:working on|handling|in charge of)\s+/i, '')
      .split(/\s+(?:over on|on|in|at|from)\s+/i);
    const terms = words(task).filter(word => !generic.test(word));
    const qualifiers = places.map(place => words(place).filter(word => !generic.test(word)).join(' '));
    if ((!terms.length && !qualifiers.length) || qualifiers.includes('')) return [];
    const phrase = terms.join(' ');
    const exact = [], partial = [], approximate = [];
    for (const p of workers) {
      const locations = [hostOf(p).name, p.tab.space.name, p.tab.name].map(s => words(s).join(' '));
      if (!qualifiers.every(place => locations.includes(place))) continue;
      const names = [p.name, p.kind, p.tab.name].map(s => words(s).join(' '));
      if (p.kind === 'Claude Code') names.push('claude');
      if (p.kind === 'Gemini CLI') names.push('gemini');
      if (names.includes(phrase)) { exact.push(p); continue; }
      const tokens = names.join(' ').split(' ');
      const remaining = terms.filter(word => !tokens.includes(word) && !locations.includes(word));
      if (!remaining.length) partial.push(p);
      else if (remaining.length === 1 && tokens.some(token => near(remaining[0], token))) approximate.push(p);
    }
    // Include the sender in ranking: a request for this very session must not
    // fall through to a different session with a less precise name.
    return (exact.length ? exact : partial.length ? partial : approximate).filter(p => p !== from);
  }

  function parse(text) {
    const request = text.replace(/^(?:(?:can|could|would) you\s+|i(?: want| need|’d like|'d like) you to\s+)?(?:please\s+)?/i, '');
    const reply = request.match(/^reply(?: to)?\s+M(\d+)\b[\s:—,-]*(.*)$/is);
    if (reply) return {reply:+reply[1], body:reply[2].trim()};
    const command = request.match(/^(ask|tell|message|ping|notify|contact|reach out to|check with|reply to|send|queue|steer)\s+(.+)$/is);
    if (!command) return;
    const verb = command[1].toLowerCase();
    let rest = command[2].trim();
    if (/^(?:me|us|yourself|what|when|where|how|why|if|whether|about|for|to)\b/i.test(rest) && !['send','queue'].includes(verb)) return;
    if (verb === 'send' || verb === 'queue') {
      const addressed = rest.match(/^(?:(?:a |the )?(?:message|note|question|report|handoff) )?(?:to|for)\s+(.+)$/is);
      if (addressed) rest = addressed[1];
      else {
        const trailing = rest.match(/^["“](.+)["”]\s+(?:to|for)\s+([^:,.!?\n]+)[.!?]?$/is);
        if (trailing) return {verb, target:trailing[2].trim(), body:trailing[1].trim()};
        if (verb === 'send' && !rest.includes(':')) return;
      }
    }
    const split = rest.match(/^(.+?)(?:\s*[,;:—–\n]\s*|\s+(?:to|that|saying|-)\s+|\s+(?=(?:if|whether|about|for|can|could|would|will|please|what|how|why|when|where|is|are|has|have|we|i|it|you)\b))(.+)$/is);
    if (!split) return {verb, target:rest, body:''};
    return {verb, target:split[1].trim(), body:split[2].trim()};
  }

  function hold(p) {
    if (!hostOf(p).online) return 'offline';
    if (p.atShell) return 'at shell';
    if (p.draft) return 'draft';
    if (p.state === 'Needs you') return 'needs you';
    return '';
  }

  // Delivery is one-way. A later draft or disconnect cannot undo it. A normal
  // message never interrupts a working turn, even when a hold just cleared.
  function status(m) {
    if (m.delivery) return m.delivery;
    const reason = hold(m.to);
    if (reason) return `Held · ${reason}`;
    return m.delivery = m.steer ? 'Steer accepted' : m.to.state === 'Working' ? 'Delivered · Next turn' : 'Delivered';
  }

  function update(card, m) {
    const state = status(m);
    const badge = card.querySelector('.peer-status');
    if (badge.textContent !== state) badge.textContent = state;
    card.classList.toggle('peer-held', !m.delivery || !!m.cancelled);
    const receipt = card.querySelector('.peer-read');
    const text = (m.read ? 'Read' : 'Unread') + (m.replied ? ' · Replied' : '');
    if (receipt.textContent !== text) receipt.textContent = text;
    const reply = card.querySelector('[data-peer-reply]');
    if (reply) {
      reply.disabled = !!m.to.draft || !workers.includes(m.from);
      reply.title = m.to.draft ? 'Finish your draft before replying' : 'Reply in this composer';
    }
  }

  function refresh() {
    if (!messages.size) return;
    for (const card of $('layout').querySelectorAll('[data-peer-mail]')) {
      const m = messages.get(+card.dataset.peerMail);
      if (m) update(card, m);
    }
  }

  function locate(p, m) {
    return $('layout').querySelector(`[data-pane="${p.id}"] [data-peer-mail="${m.id}"]`);
  }

  function envelope(m, p, canType) {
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
        <span class="peer-facts"><span class="peer-status" role="status"></span><span class="peer-read"></span></span>
      </summary>
      <div class="peer-full">
        <div class="peer-meta"></div>
        <div class="peer-text" dir="auto"></div>
        <div class="peer-actions"></div>
      </div>`;
    card.querySelector('strong').textContent = `${incoming ? 'From' : 'To'} ${peer.name} · ${peer.machine || hostOf(peer).name}`;
    card.querySelector('time').textContent = m.time;
    card.querySelector('.peer-preview').textContent = m.text.split('\n', 1)[0];
    card.querySelector('.peer-meta').textContent = `${peer.kind} · ${peer.route || address(peer)}\nM${m.id}${m.reply ? ` · Reply to M${m.reply}` : ''} · ${m.steer ? 'Steer' : 'Queue'} · Local simulation`;
    card.querySelector('.peer-text').textContent = m.text;
    const actions = card.querySelector('.peer-actions');
    if (peer.route) {
      actions.textContent = 'Session closed';
    } else {
      const link = document.createElement('button');
      link.dataset.peerVisit = peer.id;
      link.textContent = hostOf(peer).online ? `Open ${peer.kind} ↗` : `Machines · ${hostOf(peer).name} offline`;
      link.onclick = () => {
        if (!workers.includes(peer)) return;
        m[incoming ? 'outOpen' : 'inOpen'] = true;
        visit(peer);
        const summary = locate(peer, m)?.querySelector('summary');
        summary?.focus({preventScroll:true});
        summary?.scrollIntoView({block:'nearest', inline:'nearest'});
      };
      actions.append(link);
    }
    if (incoming && canType) {
      if (!m.read) {
        actions.insertAdjacentHTML('beforeend', '<button data-peer-read>Mark read</button>');
        actions.lastChild.onclick = e => {
          m.read = true;
          e.currentTarget.remove();
          refresh();
          card.querySelector('summary').focus({preventScroll:true});
        };
      }
      if (!peer.route) {
        actions.insertAdjacentHTML('beforeend', `<button data-peer-reply>${icon('back')}Reply</button>`);
        actions.lastChild.onclick = () => {
          if (!p.draft && workers.includes(peer) && studyComposer(p)) prefillStudyPrompt(p, `Reply to M${m.id}: `);
        };
      }
    }
    update(card, m);
    return card;
  }

  function mount(p, node, canType) {
    const thread = node.querySelector('.thread');
    if (!thread || node.dataset.view === 'review') return;
    for (const m of messages.values()) {
      if (m.from === p || m.to === p) thread.append(envelope(m, p, canType));
    }
  }

  // Only unresolved routes need a choice. Editing the original prompt cancels it.
  function explain(from, text, reason, matches = []) {
    const input = studyComposer(from);
    const thread = input.closest('article').querySelector('.thread');
    thread.querySelector('.peer-choice')?.remove();
    const choice = document.createElement('div');
    choice.className = 'peer-choice';
    choice.innerHTML = '<strong role="status"></strong>';
    choice.firstChild.textContent = reason;
    for (const peer of matches) {
      const button = document.createElement('button');
      button.dataset.peerChoose = peer.id;
      button.innerHTML = `${mark(peer)}<span><strong></strong><small></small></span>${icon('right')}`;
      button.querySelector('strong').textContent = `${peer.name} · ${peer.kind}`;
      button.querySelector('small').textContent = `${address(peer)} · ${hold(peer) || peer.state}`;
      button.onclick = () => {
        if (from.draft.trim() === text) submit(from, text, peer);
      };
      choice.append(button);
    }
    thread.append(choice);
    choice.scrollIntoView({block:'nearest'});
    choice.querySelector('button')?.focus({preventScroll:true});
    return true;
  }

  function submit(from, text, selected) {
    const route = parse(text);
    if (!route) return false;
    if (!workers.includes(from) || !hostOf(from).online || from.atShell || $('review').open || !studyComposer(from)) return true;
    if (!route.body) return explain(from, text, 'Nothing sent. Add the message after a colon or “to”.');
    const reply = messages.get(route.reply);
    let to;
    if (route.reply !== undefined) {
      if (reply?.to !== from || !workers.includes(reply.from)) return explain(from, text, 'That reply address is no longer available. Nothing sent.');
      to = reply.from;
    } else {
      const matches = resolve(from, route.target);
      if (!matches.length) return explain(from, text, 'No matching agent. Check the task name or machine. Nothing sent.');
      if (selected && !matches.includes(selected)) return explain(from, text, 'The route changed. Nothing sent.');
      if (!selected && matches.length > 1) return explain(from, text, 'Which session should receive this?', matches);
      to = selected || matches[0];
    }
    const steer = route.verb === 'steer';
    if (steer && (hold(to) || to.state !== 'Working')) {
      return explain(from, text, `Can’t steer ${to.name} · ${hold(to) || 'no active turn'}. Nothing sent. Use “Ask” to queue instead.`);
    }
    const m = {id:++serial, from, to, reply:route.reply, text:route.body, steer, outOpen:true,
      time:new Date().toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})};
    messages.set(m.id, m);
    if (reply) reply.read = reply.replied = true;
    from.draft = '';
    render(from);
    locate(from, m)?.scrollIntoView({block:'nearest', inline:'nearest'});
    return true;
  }

  function demo() {
    const from = workers.find(p => !p.parent && p.kind === 'Gents') || workers[0];
    if (!from) return;
    $('modal').close();
    visit(from);
    if (hostOf(from).online && !from.atShell) prefillStudyPrompt(from, 'Ask Index rebuild on Studio to check the cold run');
  }

  function pending(p) {
    for (const m of messages.values()) {
      if (m.to.route || (m.to !== p && m.from !== p)) continue;
      if (!m.delivery) status(m);
      if (!m.delivery || !m.read || (m.from === p && m.to.draft && parse(m.to.draft)?.reply === m.id)) return true;
    }
    return false;
  }

  function retire(p) {
    const closed = {id:p.id, kind:p.kind, name:p.name, state:p.state, machine:hostOf(p).name, route:address(p)};
    for (const m of messages.values()) {
      if (m.from !== p && m.to !== p) continue;
      const peer = m.from === p ? m.to : m.from;
      if (!m.delivery) {
        m.cancelled = true;
        m.delivery = 'Not delivered · Session closed';
      }
      if (m.from === p) m.from = closed;
      else m.to = closed;
      if (peer.route) messages.delete(m.id);
      else locate(peer, m)?.replaceWith(envelope(m, peer, !!studyComposer(peer)));
    }
    for (const button of $('layout').querySelectorAll(`[data-peer-choose="${p.id}"]`)) button.closest('.peer-choice').remove();
  }

  $('layout').addEventListener('input', e => {
    if (e.target.matches('textarea')) e.target.closest('article')?.querySelector('.peer-choice')?.remove();
  });
  return {submit, mount, refresh, demo, pending, retire, hasDraft: p => p ? !!p.draft : workers.some(w => w.draft)};
}
