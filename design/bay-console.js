'use strict';

// A machine-local view of the same sample Bays used by launch, parking and recovery.
function bayConsole({bayUI,deskTabs,panes,dialog,create,visit,checkout,bay,render}) {
  const tabs = ['Overview','Sessions','Changes','History','More'];
  const short = b => b.id.slice(0,8);
  const state = b => b.stopped ? 'Stopped' : 'Running';
  const value = v => v === null ? '<small>Not present</small>' : `<code>${esc(v)}</code>`;
  const sessions = b => [...panes.values()].filter(p=>p.bay === b);
  const action = (key,title,glyph,primary=false) => `<button data-op="${key}" class="${primary?'primary':''}">${glyph ? icon(glyph) : ''}${title}</button>`;
  const buttons = (...items) => `<div class="bayActions">${items.join('')}</div>`;
  function mount(p,node) {
    const {space} = p.tab, host = space.host;
    const view = p.library ??= {};
    view.section ??= 'Overview';
    view.filter ??= 'All';
    view.query ??= '';
    const body = document.createElement('div');
    body.className = 'bayLibrary';
    node.append(body);
    body.innerHTML = `<div class="bayToolbar"><label>${icon('search')}<input type="search" aria-label="Find a Bay" placeholder="Find a Bay…" value="${esc(view.query)}"><kbd>/</kbd></label>${action('new','New Bay','plus',true)}${action('settings','Defaults','tune')}<button class="help-dot" data-guide="bay-console" aria-label="About the Bay console">?</button></div>
      <div class="bayGrid"><div class="bayList"><div class="bayRow"><strong>${host.name}</strong>${action('filter','All')}</div><div class="bayRows"></div></div><div class="bayDetail"></div></div>
      <div class="bayBar"><span role="status"></span>${action('actions','Actions · :')}${action('keys','Keys')}<a href="handbook.html#bay-console">Command guide ${icon('arrow')}</a></div>`;
    const find = body.querySelector('input'), list = body.querySelector('.bayRows'), detail = body.querySelector('.bayDetail');
    const status = body.querySelector('[role=status]');
    let visible, selected;
    function paint(message) {
      const all = deskTabs.library(host);
      const query = view.query.trim().toLowerCase();
      visible = all.filter(b=>[state(b),b.mode === 'copy'?'Draft':'Live','All'].includes(view.filter) && `${b.name} ${b.id} ${b.root} ${b.checkout.name}`.toLowerCase().includes(query));
      selected = visible.includes(view.selected) ? view.selected : visible[0];
      status.textContent = message || `Simulation · ${visible.length} of ${all.length} Bays · no commands run`;
      body.querySelector('[data-op=filter]').innerHTML = view.filter + icon('down');
      list.innerHTML = visible.map((b,i)=>`<button data-bay-row="${i}" aria-pressed="${selected===b}">${icon('cube')}<span>${esc(b.name)}<small>${b.mode === 'copy'?'Draft':'Live'} · ${state(b)}</small></span></button>`).join('');
      if (!selected) {
        detail.innerHTML = all.length ? '<h2>No matches</h2>'+action('clear','Clear filters','reset') : '<h2>No Bays on this machine</h2><p>Create a stopped Bay here, or use Terminal → Bay to start a shell or agent.</p>';
        return;
      }
      const b = selected, open = sessions(b), copy = b.mode === 'copy';
      const latest = b.history[0];
      const source = checkout.note(b.original), draft = checkout.note(b.files);
      const note = copy ? 'Private copy · original unchanged until Apply' : 'Edits and deletions affect the original immediately';
      const row = (title,content) => `<div class="bayFact"><small>${title}</small><span>${content}</span></div>`;
      let panel;
      if (view.section === 'Overview') {
        panel = `<div class="bayBlock">${bayUI.diagram(b.mode)}<strong>${bayUI.modes[b.mode]}</strong><small>${note}</small></div>
          ${row(copy?'Original folder':'Writable folder',esc(b.root))}${row('Protection','Process sandbox · Network off')}${row('Last checkpoint',esc(latest.label)+' · #'+latest.seq)}${row('Sessions',open.length+' open · '+open.filter(q=>q.tab.shelved).length+' parked')}
          ${buttons(open.length ? action('Sessions','Find session','eye',true) : action('open','Open shell','Terminal',true),action('plan','Preview open','inspect'),action(b.stopped?'start':'stop',b.stopped?'Start only':'Review stop','clock'))}`;
      } else if (view.section === 'Sessions') {
        panel = `<p>${note}. Each terminal has its own input.</p>${open.map(q=>`<button class="baySession" data-session="${q.id}">${icon('Terminal')}<span>${esc(q.kind)} · #${q.id}<small>${q.tab.space.name} / ${q.tab.name}</small></span>${q.tab.shelved?'Recover':'Go to pane'}${icon('arrow')}</button>`).join('') || '<small>No attached or parked terminals.</small>'}${buttons(action('open','Separate shell','plus'),action('join','Joining a busy terminal','eye'))}`;
      } else if (view.section === 'Changes') {
        panel = `<strong>review.txt · practice file</strong><p>${note}. Compare saved file contents, not Git history.</p>
          ${row('Original',value(source))}${copy ? row('Draft',value(draft))+row('Last agreement',value(b.base)) : ''}
          ${buttons(action('edit',copy?'Edit Draft':'Edit original','edit'),copy?action('host','Edit original','edit'):'')}
          ${copy ? `${!b.stopped ? '<small>Stop the Bay before exchanging files.</small>' : ''}${buttons(action('apply','Apply → original','right'),action('absorb','Absorb → Draft','left'))}` : '<small>No Apply or Absorb in Live Mode.</small>'}`;
      } else if (view.section === 'History') {
        panel = `<p>Practice on review.txt. A workspace checkpoint is not a full backup or running process.</p>${buttons(action('save','Save checkpoint','plus'))}${b.history.map((point,i)=>`<div class="bayFact"><span>#${point.seq} · ${esc(point.label)}${point.seq===0?' · Protected':''}${point.pinned?' · Pinned':''}<small>${point.value===null?'No file':esc(point.value)}</small></span><div>${action('pin:'+i,point.pinned?'Unpin':'Pin')}${action('restore:'+i,'Review')}</div></div>`).join('')}`;
      } else {
        panel = `${row('Identity',esc(b.id))}${row('Empty grace',navigationSettings.duration(b.grace))}${row('Mode',bayUI.modes[b.mode])}
          ${buttons(action('rename','Rename','edit'),action('switch','Change file mode','layers'),action('move','Rehearse Aurora move','cube'))}
          <strong>Activity</strong>${b.receipts.map(text=>`<small>${esc(text)}</small>`).join('') || '<small>No changes in this study yet.</small>'}
          <a href="handbook.html#bay-console">All commands, barriers, transfers & recovery ${icon('arrow')}</a>`;
      }
      detail.innerHTML = `<div class="bayTitle"><div><small>${b.checkout.name} / ${short(b)}</small><h2>${esc(b.name)}</h2></div><span>${state(b)}</span></div>
        <div class="baySections">${tabs.map(t=>`<button data-op="${t}" aria-pressed="${view.section===t}">${t}</button>`).join('')}</div><div class="bayPanel">${panel}</div>`;
    }
    function review(title,html,accept,run) {
      const b = selected;
      dialog(title,`<div class="baySetup" id="bayReview">${b?`<small>${host.name} / ${esc(b.name)} · ${short(b)} · ${bayUI.modes[b.mode]}</small>`:''}${html}<div class="bayFoot"><small>Sample only</small><button data-close autofocus>${accept?'Cancel':'Back'}</button>${accept?`<button class="primary" id="bayAccept">${accept}</button>`:''}</div></div>`,'bay-console');
      if (accept) $('bayAccept').onclick = () => {
        if (!host.online || !node.isConnected || !deskTabs.library(host).includes(b)) {
          $('modal').close();
          return;
        }
        const input = $('bayReview').querySelector('input');
        if (input && !input.reportValidity()) return;
        const message = run(input?.value.trim());
        if (message === false) return;
        $('modal').close();
        if (message) b.receipts.unshift(message);
        paint(message);
      };
    }
    const field = (label,text='') => `<label>${label}<input required maxlength="80" pattern=".*\\S.*" autocomplete="off" value="${esc(text)}"></label>`;
    function operate(op) {
      const b = selected;
      if (op === 'settings') return bayUI.settings(host);
      if (op === 'new') return bayUI.enroll(space,{stopped:true,name:'',back:()=>node.focus()});
      if (op === 'keys') return review('Bay console shortcuts','<p>/ Find · ↑ ↓ Select · f Filter · Esc Clear · [ ] Sections · Enter Sessions or open review</p><p>n New Bay · p Preview · s Start · S Stop review · c Checkpoint · h History · a Apply · b Absorb · R Refresh · : Actions · q Leave</p><a href="handbook.html#bay-console">Native commands and version differences →</a>');
      if (op === 'leave') {
        if (!$('return').hidden) $('return').click();
        else deskTabs.closePane(p);
        return;
      }
      if (op === 'actions') {
        const ops = {new:'Create stopped',settings:'Bay defaults'};
        if (b) Object.assign(ops, {
          plan:'Preview next open', open:'Open separate shell', Sessions:'Find a session',
          save:'Save checkpoint', History:'Restore or pin', Changes:'Compare files',
          apply:'Apply', absorb:'Absorb', rename:'Rename', switch:'Change file mode',
          move:'Rehearse Aurora transfer', [b.stopped?'start':'stop']:b.stopped?'Start only':'Review stop',
        });
        review('Bay actions','<input type="search" aria-label="Search Bay actions" placeholder="Find an action…">'+buttons(...Object.entries(ops).map(([key,name])=>action(key,name))));
        const box = $('bayReview'), search = box.querySelector('input');
        search.focus();
        search.oninput = ()=>{ for (const option of box.querySelectorAll('[data-op]')) option.hidden = !option.textContent.toLowerCase().includes(search.value.trim().toLowerCase()); };
        box.onclick = e=>{
          const option=e.target.closest('[data-op]');
          if (!option) return;
          $('modal').close();
          operate(option.dataset.op);
        };
        return;
      }
      if (op === 'clear') { find.value = view.query = ''; view.filter = 'All'; return paint(); }
      if (op === 'filter') {
        const choices = ['All','Running','Stopped','Draft','Live'];
        view.filter = choices[(choices.indexOf(view.filter)+1)%choices.length];
        return paint();
      }
      if (op === 'refresh') return paint('Refreshed sample inventory · no Git fetch');
      if (!b) return;
      if (tabs.includes(op)) { view.section = op; return paint(); }
      const open = sessions(b), copy = b.mode === 'copy';
      const stoppable = !open.length;
      const note = checkout.note(b.files), original = checkout.note(b.original);
      const root = esc(b.root);
      const blocked = reason => review('Review required',`<p>${reason}</p>`);
      if (op === 'move') return bay();
      if (op === 'plan' || op === 'open') {
        const details = `${bayUI.diagram(b.mode)}<p>${copy?'Share the persistent copy of':'Edit original files immediately in'} <code>${root}</code>.</p><small>Process sandbox · Network off · ${open.length} existing terminals. A separate shell shares files, not keyboard input. No agent is started.</small>`;
        if (op === 'plan') return review('Preview next open',details);
        return review('Open a separate shell?',details,b.stopped?'Start & open':'Open shell',()=>create('Shell','tab',{runtime:b}));
      }
      if (op === 'join') return review('Joining a busy terminal','<p><strong>Watch</strong> follows output without typing or resizing. <strong>Request control</strong> waits for the controller’s approval. Timeout leaves them in control.</p><p><strong>Separate shell</strong> shares files without taking the keyboard. This single-user study only offers local navigation and separate shells.</p>');
      if (op === 'start' && !b.stopped) return paint('Already running · no second start');
      if (op === 'stop' && b.stopped) return paint('Already stopped · no additional checkpoint');
      if (op === 'start' && b.stopped) return review('Start without opening?',`<p>Prepare ${root} without opening a terminal or running an agent. The empty grace starts only after work has run.</p>`,'Start only',()=>{ b.startedEmpty=true; b.stopped=false; return 'Started without an entry'; });
      if (op === 'stop' && !b.stopped) {
        if (!stoppable) return blocked(`${open.length} active or parked terminals share this Bay. Review them under Sessions and end each explicitly first. Parking does not end work.`);
        return review('Checkpoint & stop?',`<p>No open terminals. Save a recovery point and stop the runtime. Files remain on disk. Nothing is applied or pushed.</p>`,'Checkpoint & stop',()=>{ deskTabs.checkpoint(b,'Before stop'); b.startedEmpty=false; b.stopped=true; b.stopAt=null; return 'Checkpoint saved · stopped'; });
      }
      if (op === 'rename') return review('Rename Bay',field('Display name',b.name)+'<small>Folders, sessions and the Bay ID stay the same.</small>','Rename',name=>{
        if (deskTabs.library(host).some(other=>other!==b && other.name.toLowerCase()===name.toLowerCase())) {
          const input = $('bayReview').querySelector('input');
          input.setCustomValidity('Choose a unique name.'); input.reportValidity(); input.oninput = ()=>input.setCustomValidity(''); return false;
        }
        b.name=name; render(); return 'Renamed to '+name;
      });
      if (op === 'switch') {
        const target = copy?'original':'copy';
        if (!b.stopped) return blocked('Stop the Bay first. A file mode change is a migration, not a live toggle.');
        if (copy && deskTabs.library(host).some(other=>other.mode==='original' && other.root===b.root)) return blocked('A Live Bay already owns this original. Keep the Draft or use another destination.');
        if (!checkout.sameFiles(b.files,b.original)) return blocked('Files, index state or an unsent commit message need review. Reconcile the Draft and original before converting. No files were overwritten.');
        return review('Change file mode?',`<strong>${bayUI.modes[target]}</strong>${bayUI.diagram(target)}<p>${copy?'Future edits and deletions immediately change':'Take a separate copy of'} ${root}. The Bay stays stopped.</p>${bayUI.storage(target,deskTabs.environments(b.checkout).filter(x=>x.mode==='copy').length)}<small>Rehearsal: verify backup → exclude writers → verify destination → switch once. No real backup is created.</small>`,'Rehearse conversion',()=>{
          deskTabs.checkpoint(b,'Before conversion');
          b.files = copy ? b.original : checkout.copy(b.original,b);
          b.mode = target; b.base = original;
          return 'Converted · '+bayUI.modes[target];
        });
      }
      if (op === 'save') return review('Save checkpoint',field('Checkpoint label','Manual')+'<small>Capture the sample file without changing the original or starting a stopped Bay.</small>','Save checkpoint',label=>{ deskTabs.checkpoint(b,label); return 'Saved · '+label; });
      if (op.startsWith('pin:') || op.startsWith('restore:')) {
        const point = b.history[Number(op.split(':')[1])];
        if (op.startsWith('pin:')) { point.pinned = !point.pinned; return paint(point.pinned?'Pinned':'Unpinned · protection unchanged'); }
        const canRestore = b.stopped && note !== point.value && point.value !== null;
        return review('Checkpoint #'+point.seq,`<small>Current review.txt</small>${value(note)}<small>Saved review.txt</small>${value(point.value)}<p>${copy?'Restore changes the Draft only. A prior Apply stays in effect.':'Restore overwrites the original file in '+root+'.'}</p>${canRestore?'':'<small>Restore needs a stopped Bay and a different saved file. This practice view never deletes a file.</small>'}`,canRestore?'Restore file':null,()=>{ deskTabs.checkpoint(b,'Before restore'); checkout.writeNote(b.files,point.value); return 'Restored review.txt · #'+point.seq; });
      }
      if (op === 'edit' || op === 'host') {
        const target = op==='host'?b.original:b.files;
        return review(target===b.original?'Edit original sample':'Edit Draft sample',field('review.txt',checkout.note(target)??'')+'<small>Only the practice file changes. Try editing both sides before Apply.</small>','Save sample',text=>{ checkout.writeNote(target,text); return 'Edited review.txt · '+(target===b.original?'Original':'Draft'); });
      }
      if (op === 'apply' || op === 'absorb') {
        if (!copy || !b.stopped) return blocked('Exchange requires a stopped Draft. Live changes the original directly.');
        const apply = op==='apply', incoming = apply?note:original, destination = apply?original:note;
        if (incoming === destination) return blocked('The practice file already matches. Nothing to transfer.');
        if (incoming === null) return blocked('This direction would delete the file. This practice view does not perform deletions.');
        const conflict = destination !== b.base;
        const compare = `<small>review.txt · ${root}</small><small>Last agreement</small>${value(b.base)}<small>Replace</small>${value(destination)}<small>With</small>${value(incoming)}`;
        const title = apply?'Apply to original':'Absorb into Draft';
        review(title,compare+(conflict ? '<p class="bayAlert">Destination changed. Merge the two versions before continuing. Both remain untouched until confirmation.</p>'+field('Merged text',destination) : '<small>Only this file. No staging, commit, push or automatic reverse sync.</small>'),conflict?'Use reviewed merge':title,merged=>{
          const result = conflict ? merged : incoming;
          checkout.writeNote(apply?b.original:b.files,result);
          if (result === incoming) b.base=result;
          return `${title} · review.txt`;
        });
      }
    }
    body.onclick = e=>{
      const button = e.target.closest('button');
      if (!button) return;
      const d = button.dataset;
      if (d.op) {
        operate(d.op);
        if (!button.isConnected && node.isConnected && !$('modal').open) node.focus({preventScroll:true});
      }
      if (d.session) visit(panes.get(+d.session));
      if (d.bayRow) { view.selected=visible[+d.bayRow]; view.section='Overview'; paint(); node.focus({preventScroll:true}); }
    };
    find.oninput = ()=>{ view.query=find.value; paint(); };
    node.onkeydown = e=>{
      if (e.isComposing || e.altKey || e.ctrlKey || e.metaKey || e.repeat) return;
      if (e.target === find && !['Enter','Escape'].includes(e.key)) return;
      if (e.target.closest('button,a') && e.key==='Enter') return;
      const keys = {n:'new',p:'plan',s:'start',S:'stop',c:'save',h:'History',a:'apply',b:'absorb',R:'refresh',f:'filter','?':'keys',':':'actions',q:'leave',Escape:'clear'};
      if (e.key === '/') find.focus();
      else if (e.key === 'Enter' && e.target === find) node.focus();
      else if (e.key === 'Enter' && selected) operate(sessions(selected).length?'Sessions':'open');
      else if (['ArrowDown','ArrowUp','j','k','Home','End'].includes(e.key) && visible.length) {
        const i = e.key==='Home'?0:e.key==='End'?visible.length-1:visible.indexOf(selected)+(['j','ArrowDown'].includes(e.key)?1:-1);
        view.selected=visible[Math.max(0,Math.min(i,visible.length-1))]; paint();
        list.querySelector('[aria-pressed=true]').scrollIntoView({block:'nearest'});
      } else if (e.key === '[' || e.key === ']') operate(tabs[(tabs.indexOf(view.section)+(e.key===']'?1:-1)+tabs.length)%tabs.length]);
      else if (Object.hasOwn(keys,e.key)) operate(keys[e.key]);
      else return;
      e.preventDefault();
    };
    paint();
    return node;
  }
  return {mount};
}
