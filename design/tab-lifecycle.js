'use strict';

(() => {
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  function scene() {
    ambience.show('Matrix', {accent:'#06b250', secondary:'#39e265'}, motion.matches ? 'Still' : 'Expressive', 70);
  }
  scene();
  motion.onchange = scene;
  const policies = {
    undo: ['Close Preview with ×, then Undo. Or find it later in All tabs.', 'Close removes a tab from the strip, not its session. Undo returns it to its old position. Dismiss the receipt and All tabs still lists it under Closed views. Nothing expires in this study.'],
    shelf: ['Park Preview with ↓. Pick it up from the shelf below the strip.', 'Choose what stays in sight. A parked tab is still addressable. Its miniature and draft marker remain visible on a second row until you bring it back.'],
    working: ['Open Tests from Recent. The oldest eligible tab steps aside.', 'Three unpinned tabs fit here. Older tabs move to Recent, never to trash. Pinned tabs do not count. A draft, an unanswered question or a detached window prevents automatic parking. If everything is protected, allow overflow.'],
  };
  const tools = {Preview:'Browser', Build:'Shell', Review:'Codex', Tests:'OMP', Notes:'Gents'};
  const states = new Map();
  let state, mode, serial = 0;
  const modal = $('modal');
  const label = tab => esc(tab.name);
  const agent = t => !['Shell','Browser'].includes(t.kind);
  const sign = t => icon(agent(t) ? 'harness:' + t.kind : t.kind === 'Browser' ? 'Preview' : 'Terminal');
  const map = t => `<i class="mini ${t.kind === 'Browser' ? 'pair' : ''}" aria-hidden="true"><i></i>${t.kind === 'Browser' ? '<i></i>' : ''}</i>`;
  const here = () => state.homes[state.home];
  const active = () => here().tabs.find(t => t.id === here().active);
  const find = id => state.homes.flatMap(h => h.tabs).find(t => t.id === Number(id));
  const bucket = () => ({undo:'Closed views', shelf:'Parked', working:'Recent'})[mode];
  const action = () => mode === 'undo' ? 'Close view' : 'Park';
  const detail = t => [t.kind, t.pop ? 'In window' : t.hidden ? bucket() : t.pin ? 'Pinned' : 'Open', t.draft && 'Draft', t.waiting && 'Needs you'].filter(Boolean).join(' · ');
  const make = (name, kind, stamp) => ({id:++serial, name, kind, stamp, draft:'', waiting:kind === 'Codex'});
  function initial() {
    const tabs = ['Build','Review','Preview','Tests'].map((name,i) => make(name,tools[name],i+1));
    tabs[3].hidden = true;
    tabs[3].stamp = 0;
    const notes = make('Notes','Gents',1);
    return {home:0, tick:3, homes:[{name:'Ridgeline',tabs,active:tabs[2].id},{name:'Research',tabs:[notes],active:notes.id}]};
  }
  function say(text, undo) {
    $('notice').textContent = text;
    if (!undo) return;
    const btn = document.createElement('button');
    btn.textContent = 'Undo';
    btn.onclick = undo;
    $('notice').append(btn);
  }
  function limit() {
    if (mode !== 'working') return;
    const open = here().tabs.filter(t => !t.hidden && !t.pin);
    const eligible = open.filter(t => t !== active() && !t.draft && !t.waiting && !t.pop).sort((a,b) => a.stamp - b.stamp);
    const extra = open.length - 3;
    if (extra <= 0) return;
    const parked = eligible.slice(0, extra);
    for (const t of parked) t.hidden = true;
    if (parked.length < extra) say('Extra tabs kept open · the others are protected.');
    else say(`${parked.map(t=>t.name).join(', ')} moved to Recent. Nothing stopped.`);
  }
  function fallback(home) {
    const next = home.tabs.filter(t => !t.hidden).sort((a,b) => b.stamp-a.stamp)[0];
    home.active = next?.id;
  }
  function open(tab) {
    state.home = state.homes.findIndex(h => h.tabs.includes(tab));
    here().active = tab.id;
    tab.hidden = false;
    tab.stamp = ++state.tick;
    say(`${tab.name} · ${detail(tab)}`);
    limit();
    render();
  }
  function park(t) {
    if (t.pin || t.pop) return;
    t.hidden = true;
    if (active() === t) fallback(here());
    render();
    say(`${t.name} · ${mode === 'undo' ? 'view closed' : 'parked'}. ${t.draft ? 'Draft kept.' : 'Session kept.'}`, () => open(t));
  }
  function pin(t) {
    t.pin = !t.pin;
    open(t);
  }
  function shift(t, offset) {
    const list = here().tabs;
    const group = list.filter(x=>!x.hidden && !!x.pin === !!t.pin);
    const next = group[group.indexOf(t)+offset];
    if (!next) return;
    const a = list.indexOf(t), b = list.indexOf(next);
    [list[a],list[b]] = [next,t];
    render();
    say(`${t.name} moved ${offset < 0 ? 'left' : 'right'}.`);
  }
  function move(t) {
    const src = here(), dst = state.homes[1-state.home];
    const position = src.tabs.indexOf(t);
    src.tabs.splice(position,1);
    fallback(src);
    dst.tabs.push(t);
    open(t);
    say(`${t.name} moved to Studio / ${dst.name}. Same session.`, () => {
      dst.tabs.splice(dst.tabs.indexOf(t),1);
      fallback(dst);
      src.tabs.splice(position,0,t);
      open(t);
    });
  }
  function dialog(title, html, choose) {
    $('title').textContent = title;
    $('body').innerHTML = html;
    $('body').onclick = e => {
      const b = e.target.closest('button[data-pick]');
      if (!b) return;
      modal.close();
      choose(b.dataset.pick);
    };
    modal.showModal();
  }
  const choice = (value,text,disabled=false) => `<button data-pick="${value}" ${disabled?'disabled':''}>${text}</button>`;
  function manage(t) {
    const group = here().tabs.filter(x=>!x.hidden && !!x.pin === !!t.pin);
    dialog(t.name, `<small>Studio / ${here().name} · session ${t.id}</small><div class="choices">
      ${choice('pin', t.pin?'Unpin':'Pin to front')}${choice('rename','Rename…')}
      ${choice('left','← Move left',group[0]===t)}${choice('right','Move right →',group.at(-1)===t)}
      ${choice('move','Move to '+state.homes[1-state.home].name,!!t.pop)}${choice('window',t.pop?'Bring back':'Open in new window ↗')}
      ${choice('park', t.pin?'Unpin to '+action().toLowerCase():action(),t.pin||!!t.pop)}${choice('stop','End session…',!!t.pop)}</div>
      <p>Moving keeps this layout on Studio. Another machine would need a new run. Bring a window back before moving or ending it.</p>`, key => {
        if (key === 'pin') pin(t);
        if (key === 'left' || key === 'right') shift(t,key==='left'?-1:1);
        if (key === 'move') move(t);
        if (key === 'park') park(t);
        if (key === 'window') t.pop ? dock(t) : openWindow(t);
        if (key === 'rename') {
          dialog('Rename tab',`<form><input aria-label="Tab name" autofocus maxlength="36" required value="${label(t)}"><button>Save name</button></form>`,null);
          const form = $('body').querySelector('form');
          form.onsubmit = e => {
            e.preventDefault();
            const value = form.querySelector('input').value.trim();
            if (!value) return;
            t.name = value;
            modal.close();
            render();
            say(`Renamed to ${value} · session ${t.id}`);
          };
        }
        if (key === 'stop') dialog('End this session?',`<p>Remove ${label(t)} and its panes from this example. ${t.draft?'Its draft will be lost. ':''}This cannot be undone. To keep it, use ${action()} instead.</p><div class="choices">${choice('cancel','Cancel')}${choice('end','End session')}</div>`,answer=>{
          if (answer !== 'end') return;
          here().tabs.splice(here().tabs.indexOf(t),1);
          fallback(here());
          render();
          say(`${t.name} ended. There is no live session to restore.`);
        });
      });
  }
  function library() {
    const group = hidden => here().tabs.filter(t=>!!t.hidden===hidden).sort((a,b)=>b.stamp-a.stamp).map(t=>choice(t.id,`${map(t)}${label(t)}<small>${detail(t)}</small>`)).join('') || '<p>None</p>';
    dialog('All tabs · '+here().name,`<h3>${bucket()}</h3>${group(true)}<h3>Open</h3>${group(false)}`,id=>open(find(id)));
  }
  function add() {
    dialog('New tab', `<div class="choices">${Object.values(tools).map(kind=>choice(kind,sign({kind})+kind)).join('')}</div><p>A local sample on Studio. No model or process starts.</p>`,kind=>{
      const tab = make(kind,kind,0);
      here().tabs.push(tab);
      open(tab);
    });
  }
  function surface(t) {
    const node = document.createElement('div');
    node.className = 'surface';
    const shell = `<section><header>${icon('Terminal')}Terminal <small>zsh · Studio</small></header><pre>$ pnpm dev\n\n  VITE   ready in 214 ms\n  →  localhost:5173\n\n$ pnpm test\n  ✓ 42 checks passed</pre></section>`;
    if (t.kind === 'Browser') {
      node.innerHTML = `${shell}<section class="land"><canvas></canvas><small>RIDGELINE / 01</small><h1>Skyline Trail</h1><span>Mount Rainier · 5.5 mi</span></section>`;
      paintRidge(node.querySelector('canvas'),0);
    } else if (t.kind === 'Shell') node.innerHTML = shell;
    else {
      node.innerHTML = `<section class="agent"><header>${sign(t)}${t.kind}<small>Studio · ${t.waiting?'Needs you':'Working'}</small></header><div><small>RIDGELINE / REVIEW</small><h1>${t.waiting?'Keep the new snapshot?':'Review the trail page'}</h1><p>${t.waiting?'The new title fits at 360 px. The screenshot changed by 8 px.':'Compare the page layout, labels and keyboard controls.'}</p></div></section>`;
    }
    const form = document.createElement('form');
    form.innerHTML = '<input aria-label="Local draft" placeholder="Leave a draft, switch tabs, then come back…" autocomplete="off"><button>Record</button>';
    const input = form.querySelector('input');
    input.oninput = () => {
      const wasDirty = !!t.draft;
      t.draft = input.value;
      if (!!t.draft !== wasDirty) navigation();
    };
    form.onsubmit = e => {
      e.preventDefault();
      if (!t.draft.trim()) return;
      const note = document.createElement('p');
      note.className = 'note';
      note.textContent = t.draft;
      form.before(note);
      input.value = t.draft = '';
      t.waiting = false;
      if (agent(t)) node.querySelector('header small').textContent = 'Studio · Noted';
      navigation();
    };
    node.firstElementChild.append(form);
    return node;
  }
  function dock(t) {
    const pop = t.pop;
    if (!pop) return;
    t.pop = null;
    document.adoptNode(t.node);
    if (!pop.closed) pop.close();
    render();
    say(`${t.name} is back in ${state.homes.find(h=>h.tabs.includes(t)).name}.`);
  }
  function openWindow(t) {
    const pop = window.open('','_blank','popup,width=900,height=620');
    if (!pop) return say('Window blocked. Allow pop-ups to open a new window. This tab stayed here.');
    t.pop = pop;
    const doc = pop.document;
    doc.title = 'Gentrix · '+t.name;
    for (const style of document.querySelectorAll('link[rel=stylesheet]')) doc.head.append(style.cloneNode());
    doc.body.className = 'floating';
    const button = doc.createElement('button');
    button.textContent = '↙ Bring back to '+here().name;
    button.onclick = () => dock(t);
    doc.body.append(button,t.node);
    pop.addEventListener('pagehide', () => { if (t.pop === pop) dock(t); },{once:true});
    render();
    say('One window holds this layout. Close it or choose Bring back to dock.');
  }
  function navigation() {
    const h = here();
    $('homes').innerHTML = state.homes.map((x,i)=>`<button data-home="${i}" aria-pressed="${x===h}">${x.name}<small>${x.tabs.filter(t=>!t.hidden).length}</small></button>`).join('');
    $('roster').innerHTML = state.homes.flatMap(x=>x.tabs.filter(agent).map(t=>`<button data-open="${t.id}">${sign(t)}<span>${label(t)}<small>${x.name} · ${detail(t)}</small></span></button>`)).join('');
    const openTabs = h.tabs.filter(t=>!t.hidden).sort((a,b)=>Number(!!b.pin)-Number(!!a.pin));
    const hidden = h.tabs.filter(t=>t.hidden);
    $('strip').innerHTML = openTabs.map(t=>`<div class="tab" aria-current="${t===active()}"><button data-open="${t.id}" title="${label(t)} · ${detail(t)}">${t.pin ? icon('pin') : map(t)}<span>${label(t)}</span>${t.draft?'<b>•</b>':''}</button>${!t.pin && !t.pop ? `<button data-park="${t.id}" aria-label="${action()} ${label(t)}" title="${action()}">${mode==='undo'?'×':'↓'}</button>`:''}</div>`).join('');
    $('library').textContent = mode==='working' ? `Recent · ${hidden.length}` : `All tabs · ${h.tabs.length}`;
    revealTab();
    $('shelf').hidden = mode!=='shelf';
    $('shelf').innerHTML = mode==='shelf' ? '<small>Parked</small>'+ (hidden.map(t=>`<button data-open="${t.id}">${map(t)}${label(t)}${t.draft?' · Draft':''}</button>`).join('') || '<small>Use ↓ to park a layout</small>') : '';
  }
  function revealTab() {
    const strip = $('strip');
    const tab = strip.querySelector('[aria-current=true]');
    if (!tab) return;
    const bounds = strip.getBoundingClientRect(), current = tab.getBoundingClientRect();
    if (current.right > bounds.right) strip.scrollLeft += Math.ceil(current.right - bounds.right);
    else if (current.left < bounds.left) strip.scrollLeft -= Math.ceil(bounds.left - current.left);
  }
  new ResizeObserver(revealTab).observe($('strip'));
  document.fonts.ready.then(revealTab);
  function render() {
    navigation();
    const t = active();
    const desk = $('desk');
    const bar = $('toolbar');
    bar.hidden = !t;
    if (!t) {
      const kept = here().tabs.length;
      desk.innerHTML = `<div class="empty"><h2>No open tabs here</h2><p>${kept ? `${bucket()} · ${kept} available. ` : ''}No new shell started.</p>${kept ? '<button data-library>All tabs</button>' : ''}<button data-add>＋ New tab</button></div>`;
      return;
    }
    bar.innerHTML = `<span>Studio / ${here().name} / <strong>${label(t)}</strong></span><button data-pin aria-pressed="${!!t.pin}">${icon('pin')}${t.pin?'Unpin':'Pin'}</button><button data-menu>Tab actions ···</button>`;
    if (t.pop) desk.innerHTML = '<div class="empty"><h2>Open in another window</h2><button data-dock>Bring back</button></div>';
    else desk.replaceChildren(t.node ||= surface(t));
  }
  function switchMode() {
    if (modal.open) modal.close();
    if (state) for (const h of state.homes) for (const t of h.tabs) if (t.pop) dock(t);
    const key = location.hash.slice(1);
    mode = Object.hasOwn(policies,key) ? key : 'undo';
    if (!states.has(mode)) states.set(mode,initial());
    state = states.get(mode);
    for (const a of $('modes').children) a.setAttribute('aria-current', a.hash === '#'+mode);
    $('tip').textContent = policies[mode][0];
    $('help').title = policies[mode][1];
    render();
    say('Try a draft before switching. Tab actions can move this tab or open it in a new window.');
  }
  $('add').onclick = add;
  $('library').onclick = library;
  $('dismiss').onclick = () => modal.close();
  $('help').onclick = () => dialog('How this works',`<p>${policies[mode][1]}</p><p>Pin protects a tab from casual removal. Right-click a tab or choose Tab actions to rename, reorder, move or open it in a new window. End session is separate and irreversible in this example.</p><a href="handbook.html#tab-lifecycle">Compare the rules →</a>`);
  $('reset').onclick = () => dialog('Reset this option?', '<p>Discard this example’s drafts and close its separate windows. Your other two comparisons are untouched.</p>'+choice('reset','Reset this option'),()=>{states.delete(mode);switchMode();});
  $('strip').oncontextmenu = e => {
    const tab = e.target.closest('.tab');
    if (!tab) return;
    e.preventDefault();
    const t = find(tab.querySelector('[data-open]').dataset.open);
    open(t);
    manage(t);
  };
  document.querySelector('main').onclick = e => {
    const b = e.target.closest('button');
    if (!b) return;
    const d = b.dataset;
    if (d.open) open(find(d.open));
    if (d.park) park(find(d.park));
    if (d.home) { state.home = Number(d.home); render(); say(here().name + ' · Studio'); }
    if ('menu' in d) manage(active());
    if ('pin' in d) pin(active());
    if ('dock' in d) dock(active());
    if ('library' in d) library();
    if ('add' in d) add();
  };
  window.addEventListener('hashchange', switchMode);
  window.addEventListener('pagehide', () => {for (const h of state.homes) for (const t of h.tabs) if (t.pop) t.pop.close();});
  switchMode();
})();
