'use strict';

(() => {
  const topics = {A:'First launch', B:'Command palette', C:'Attention'};
  const studies = {
    A1:['Quiet start', 'Start in a shell. A single row of shortcuts is the only invitation to set up.', 'Type git status, then try Split. Open Set up to preview tmux keys, or dismiss the row.'],
    A2:['Setup checklist', 'Keep an optional checklist beside your terminal. Explore in any order while you work.', 'Open Meet your agents, compare OMP and Codex, then bring your shortcuts.'],
    A3:['Guided walkthrough', 'Learn one action at a time, with the relevant control highlighted on the desk.', 'Split right, then choose Next. Skip to Bay or stop the tour and try reopening.'],
    B1:['Quick switcher', 'One compact list for actions and destinations. Less detail, more space for work.', 'Search linux, then press Enter. Use Search or Ctrl K inside the desk to try split.'],
    B2:['Search with preview', 'Inspect a destination before leaving your current pane. The preview takes more room.', 'Search linux. Use the arrow keys to compare matches, then press Enter to jump.'],
    B3:['Leader keys', 'Learn short key sequences as you go. Menus show the next keys without requiring memorization.', 'Press A, then L to visit Linux checks. Reopen with Ctrl K and press / to search instead.'],
    C1:['Quiet badges', 'Keep interruptions off the canvas. You decide when to inspect the indicators.', 'Find Linux checks from the alert indicator. Try snoozing it, then bring it back.'],
    C2:['Grouped alerts', 'Surface a burst once, with the details available after the alert fades.', 'Let the alert fade. Reopen the updates, enable quiet mode and replay the burst.'],
    C3:['Review queue', 'Keep decisions and informational updates beside the work. More context, less room for panes.', 'Inspect a request, then jump to its agent. Compare reading the alert with actually replying.'],
  };
  const ids = Object.keys(studies);
  const prefix = 'gentrix.design-review.1.';
  const data = {};
  let temporary = false, id, removed;
  deskTheme.watch(deskTheme.apply);
  const shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl';
  $('shortcut').textContent = shortcut+' + Enter';
  $('replay').innerHTML = icon('undo')+'Replay';
  $('prev').innerHTML = icon('left')+'Back';
  $('close').innerHTML = icon('close');
  $('chapters').innerHTML = Object.entries(topics).map(([code,title])=>`<a href="#${code}1"><b>${code}</b>${title}</a>`).join('');
  function load(key) {
    let saved;
    try { saved = JSON.parse(localStorage.getItem(prefix+key)); } catch { temporary = true; }
    data[key] = saved || { favorite:false, draft:'', comments:[] };
  }
  ids.forEach(load);
  function save() {
    try { localStorage.setItem(prefix+id,JSON.stringify(data[id])); }
    catch { temporary = true; }
    status();
  }
  function status() {
    $('saveState').textContent = temporary ? 'This page only' : data[id].draft ? 'Draft saved' : 'Saved locally';
    $('privacy').textContent = temporary ? 'Browser storage unavailable. Copy before leaving this page.' : 'Private to this browser. Nothing is sent.';
    $('post').disabled = !$('text').value.trim();
  }
  $('favorite').innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 2.8 5.7 6.3 1-4.55 4.4 1.1 6.3L12 17.45 6.35 20.4l1.1-6.3L2.9 9.7l6.3-1Z"/></svg>Favorite`;
  function indicators() {
    const total = ids.reduce((n,k)=>n+data[k].comments.length,0);
    $('count').textContent = total;
    $('recap').title = `${total} posted comments · review favorites and copy`;
    $('favorite').setAttribute('aria-pressed',data[id].favorite);
    $('variants').innerHTML = ids.filter(k=>k[0]===id[0]).map(k=>{
      const {comments,draft,favorite} = data[k];
      return `<a href="#${k}" aria-current="${k===id?'true':'false'}"><b>${k}</b>${studies[k][0]}<span>${favorite?'★ ':''}${comments.length || ''}${draft.trim()?' ·':''}</span>${k===id?icon('check'):''}</a>`;
    }).join('');
  }
  function list() {
    indicators();
    $('comments').innerHTML = data[id].comments.map((comment,index)=>`<article><p>${esc(comment)}</p><div><button data-edit="${index}">Edit</button><button data-remove="${index}">Remove</button></div></article>`).join('');
    $('undo').hidden = removed?.id!==id;
    if (removed?.id===id) $('comments').before($('undo'));
  }
  function replay() {
    const frame = document.createElement('iframe');
    frame.title = id+' · '+studies[id][0]+' · Interactive study';
    frame.src = 'spaces.html?review='+id;
    $('frame').replaceChildren(frame);
  }
  function expand(on) {
    document.body.classList.toggle('wide',on);
    const button = $('expand');
    button.innerHTML = on ? icon('shrink')+'Comments' : icon('expand');
    button.title = button.ariaLabel = on ? 'Show comments' : 'Expand workspace';
    button.setAttribute('aria-pressed',on);
  }
  function navigate() {
    const next = ids.includes(location.hash.slice(1)) ? location.hash.slice(1) : ids[0];
    if (id===next) return;
    id = next;
    expand(false);
    const index = ids.indexOf(id);
    for (const link of $('chapters').children) link.setAttribute('aria-current',link.hash[1]===id[0]);
    const [name,pitch,hint] = studies[id];
    document.title = `Gentrix · ${id} ${name}`;
    $('step').textContent = id;
    $('name').textContent = name;
    $('topic').textContent = topics[id[0]];
    $('pitch').textContent = pitch;
    $('try').innerHTML = icon('agent')+'<span>'+hint+'</span>';
    $('label').textContent = `Comment on ${id}`;
    $('text').value = data[id].draft;
    $('prev').disabled = !index;
    $('progress').textContent = `${index+1} / ${ids.length}`;
    const target = ids[index+1];
    $('next').innerHTML = (target ? 'Next · '+target : 'Finish')+icon('right');
    list(); status(); replay();
    $('panel').scrollTop = 0;
    window.scrollTo(0,0);
  }
  window.addEventListener('hashchange',navigate);
  window.addEventListener('storage',e=>{
    if (!e.key?.startsWith(prefix)) return;
    const key = e.key.slice(prefix.length);
    if (!ids.includes(key)) return;
    load(key);
    if (key===id) $('text').value = data[id].draft;
    list(); status();
    if ($('summary').open) recap();
  });
  $('prev').onclick = ()=>location.hash = ids[ids.indexOf(id)-1];
  $('next').onclick = ()=>{
    const target = ids[ids.indexOf(id)+1];
    if (target) location.hash = target;
    else recap();
  };
  $('expand').onclick = ()=>expand(!document.body.classList.contains('wide'));
  $('replay').onclick = replay;
  $('writeNote').onclick = ()=>{
    $('text').focus();
    $('composer').scrollIntoView({block:'center'});
  };
  $('favorite').onclick = ()=>{ data[id].favorite = !data[id].favorite; save(); indicators(); };
  $('text').oninput = ()=>{
    const draft = data[id].draft;
    data[id].draft = $('text').value;
    save();
    if (!!draft.trim()!==!!data[id].draft.trim()) indicators();
  };
  $('text').onkeydown = e=>{
    if (e.key==='Enter' && (e.metaKey || e.ctrlKey) && !e.isComposing) {
      e.preventDefault(); $('post').click();
    }
  };
  $('composer').onsubmit = e=>{
    e.preventDefault();
    const text = $('text').value.trim();
    if (!text) return;
    data[id].comments.unshift(text);
    data[id].draft = $('text').value = '';
    save(); list();
    $('comments').firstChild.scrollIntoView({block:'nearest'});
    $('saveState').textContent = temporary ? 'Posted · page only' : 'Posted locally';
  };
  $('comments').onclick = e=>{
    const button = e.target.closest('button');
    if (!button) return;
    const {edit,remove} = button.dataset;
    const notes = data[id].comments;
    if (remove!==undefined) {
      removed = {id,index:+remove,text:notes.splice(+remove,1)[0]};
    } else if (edit!==undefined) {
      const article = button.closest('article');
      article.innerHTML = `<textarea aria-label="Edit comment" rows="4"></textarea><div><button data-cancel>Cancel</button><button data-save="${edit}">Save edit</button></div>`;
      const box = article.querySelector('textarea');
      box.value = notes[edit];
      box.oninput = ()=>article.querySelector('[data-save]').disabled = !box.value.trim();
      box.focus();
      return;
    } else if (button.dataset.save!==undefined) {
      notes[button.dataset.save] = button.closest('article').querySelector('textarea').value.trim();
    }
    save(); list();
  };
  $('undo').querySelector('button').onclick = ()=>{
    data[id].comments.splice(removed.index,0,removed.text);
    removed = null; save(); list();
  };
  function recap() {
    const lines = [];
    const drafts = ids.filter(k=>data[k].draft.trim()).length;
    $('drafts').hidden = !drafts;
    $('drafts').querySelector('span').textContent = `Include ${drafts} unposted draft${drafts===1?'':'s'}`;
    $('jump').innerHTML = ids.map(k=>`<a href="#${k}" title="${studies[k][0]}" class="${data[k].favorite || data[k].comments.length || data[k].draft.trim()?'marked':''}">${k}</a>`).join('');
    for (const [code,topic] of Object.entries(topics)) {
      const group = [];
      for (const k of ids.filter(key=>key[0]===code)) {
        const {favorite,comments,draft} = data[k];
        const include = $('include').checked && draft.trim();
        if (!favorite && !comments.length && !include) continue;
        group.push(`${k} · ${studies[k][0]}${favorite?' [Favorite]':''}`);
        for (const text of [...comments].reverse()) group.push('- '+text.replaceAll('\n','\n  '));
        if (include) group.push('- Draft: '+draft.trim().replaceAll('\n','\n  '));
      }
      if (group.length) lines.push('',`${code}. ${topic}`,...group);
    }
    $('overview').textContent = `${$('count').textContent} posted · ${ids.filter(k=>data[k].favorite).length} favorites. Select an option to revisit it.`;
    $('output').value = lines.length ? ['Gentrix design review',...lines].join('\n') : '';
    $('output').placeholder = 'Post a comment, include drafts or mark a favorite to start your recap.';
    $('copy').disabled = !lines.length;
    $('receipt').textContent = 'Copy, then paste into the chat.';
    if (!$('summary').open) $('summary').showModal();
  }
  $('include').onchange = recap;
  $('jump').onclick = e=>{ if (e.target.closest('a')) $('summary').close(); };
  $('recap').onclick = recap;
  $('close').onclick = ()=>$('summary').close();
  $('copy').onclick = async()=>{
    try {
      await navigator.clipboard.writeText($('output').value);
      $('receipt').textContent = 'Copied. Paste the review into chat.';
    } catch {
      $('output').focus(); $('output').select();
      $('receipt').textContent = `Selected. Use ${shortcut} + C or your device’s Copy action.`;
    }
  };
  navigate();
})();
