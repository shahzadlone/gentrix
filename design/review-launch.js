'use strict';

function reviewLaunch({variant,hosts,workers,panes,home,newTab,visit,previous,flow,devices,dialog,current,create,render}) {
  // A clean first session, not the populated review team. The two SSH examples
  // are known addresses, not connected machines or credentials.
  for (const host of hosts) {
    host.spaces.length = 0;
    host.online = !!host.local;
  }
  home.tabs.length = workers.length = previous.length = 0;
  panes.clear();
  hosts[0].spaces.push(home);
  const first = newTab(home,'Terminal', [['Shell','Plain shell','','$ pwd\n'+runLine('pwd',home)+'\n']]);
  home.last = first;
  visit(first.last,false);
  const dock = document.createElement('section');
  dock.id = 'firstRun';
  dock.setAttribute('aria-label','Getting started');
  const work = $('workArea');
  const firstInput = () => document.querySelector('.chosen input,.chosen textarea');
  const steps = [
    ['Pair','Split your terminal','Start a second shell beside this one. Each keeps its own input.', 'Split right','splitTool'],
    ['agent','Meet your agents','Try an installed harness without creating a new login.', 'See agents','newTool'],
    ['layers','Bring your shortcuts','Preview your tmux prefix. Keep or skip each suggested mapping.', 'Review keys','customize'],
    ['cube','Try isolation','Start on Host by default. Open a separate terminal in Bay when you want isolation.', 'Explore Bay','newTool'],
    ['server','Reach another machine','Check a saved SSH address before opening a Space on it.', 'View machines','machines'],
  ];
  let open = true, step = 0, prefix = false, armed = false;
  const tried = new Set();
  const control = (id,text,cls='') => `<button class="${cls}" data-intro="${id}">${text}</button>`;
  const dismiss = '<button data-intro="dismiss" title="Hide tips" aria-label="Hide tips">'+icon('close')+'</button>';
  const setup = control('setup',icon('tune')+'Set up');
  const compact = variant === '1', checklist = variant === '2';
  const foot = document.querySelector('main > footer');
  foot.querySelector('a').remove();
  foot.insertAdjacentHTML('beforeend',control('return',icon('undo')+'Try reopening')+control('setup',icon('layers')+'First steps'));
  function paint() {
    document.querySelector('.introTarget')?.classList.remove('introTarget');
    dock.hidden = !open;
    if (!open) return;
    const [glyph,title,body,action,target] = steps[step];
    if (compact) {
      dock.innerHTML = `<strong>${icon('agent')}Quick start</strong>${control(0,icon('Pair')+'Split')}${control(1,icon('agent')+'Agents')}${setup}${dismiss}`;
    } else if (checklist) {
      dock.innerHTML = `<div class="introLine"><small>Optional setup</small>${dismiss}</div><h2>Make it yours</h2>
        <div class="introMeter">${steps.map((_,i)=>`<i class="${tried.has(i)?'done':''}"></i>`).join('')}</div><small>${tried.size} of ${steps.length} explored · any order</small>
        <div class="introTasks">${steps.map(([symbol,label],i)=>control(i,icon(symbol)+label+icon(tried.has(i)?'check':'right'))).join('')}</div>
        ${control('dismiss','Continue with shell','introSkip')}`;
    } else {
      $(target)?.classList.add('introTarget');
      dock.innerHTML = `<div class="introLine">${icon(glyph)}<small>Walkthrough · ${step+1} / ${steps.length}</small>${dismiss}</div><h2>${title}</h2><p>${body}</p>
        <div class="introLine">${control(step,action,'primary')}${step ? control('back',icon('left')+'Back') : ''}${control('next',step+1===steps.length?'Finish':'Next'+icon('right'))}</div>`;
    }
  }
  dock.className = compact ? 'introStrip' : checklist ? 'introList' : 'introCoach';
  if (checklist) {
    const small = matchMedia('(max-width:950px)');
    const position = () => small.matches ? work.after(dock) : work.append(dock);
    small.onchange = position;
    position();
  } else if (compact) work.before(dock);
  else work.after(dock);
  const close = () => $('modal').close();
  function setupMenu() {
    dialog('First steps',`<div class="introTasks"><small>Choose what to explore. Nothing is required.</small>${steps.map(([glyph,label],i)=>control(i,icon(glyph)+label+icon(tried.has(i)?'check':'right'))).join('')}</div>`);
  }
  function agents() {
    dialog('Agents on Laptop',`<div class="introTasks"><small>Sample detection · host tools only. No login or model call.</small>
      ${control('OMP',icon('harness:OMP')+'OMP <small>Signed in · Open tab</small>'+icon('right'))}
      ${control('Gents',icon('harness:Gents')+'Gents <small>Local profile · Open tab</small>'+icon('right'))}
      ${control('account',icon('harness:Codex')+'Codex <small>Sign-in required</small>'+icon('right'))}
      ${control('picker',icon('plus')+'All terminal tools'+icon('right'))}</div>`);
  }
  function shortcuts() {
    dialog('Preview tmux shortcuts',`<div class="introTasks"><small>Example .tmux.conf · applies to this demo only</small>
      <div class="introKey"><kbd>Ctrl B</kbd><kbd>%</kbd> Split right</div>
      <div class="introKey"><kbd>Ctrl B</kbd><kbd>c</kbd> New shell tab</div>
      <p>Hold Ctrl and press B. Release both, then press the second key. Escape cancels.</p>
      ${control('prefix',prefix?'Remove example keys':'Try these keys','primary')}
      <a href="bindings.html">Explore full shortcut import ${icon('right')}</a></div>`);
  }
  function run(i) {
    tried.add(i);
    paint();
    if (i===0) {
      if (!$('splitTool').disabled && !$('tabTools').hidden) create('Shell','right',{runtime:null});
      else flow.launch('tab',true);
    }
    if (i===1) agents();
    if (i===2) shortcuts();
    if (i===3) flow.launch('tab',true,true);
    if (i===4) devices();
  }
  document.addEventListener('click',e=>{
    const key = e.target.closest('[data-intro]')?.dataset.intro;
    if (!key) return;
    if ($('modal').open) close();
    if (/^\d$/.test(key)) return run(Number(key));
    if (key==='setup') {
      if (compact && open) return setupMenu();
      open = true;
    }
    if (key==='dismiss') open = false;
    if (key==='back') step--;
    if (key==='next' && ++step===steps.length) { open = false; step = 0; }
    if (key==='picker') return flow.launch('tab',true);
    if (key==='account') return dialog('Connect Codex',`<div class="introTasks"><p>Continue with the native Codex sign-in on Laptop. Gentrix checks the result without copying your subscription into a Bay or another machine.</p><small>Walkthrough only · no credentials requested</small>${control('Codex','Simulate sign-in & open tab','primary')}${control(1,'Back to agents')}</div>`);
    if (harnessMarks.has(key)) return create(key,'tab',{runtime:null});
    if (key==='prefix') {
      prefix = !prefix;
      $('status').textContent = prefix?'Try Ctrl B, then c or % · sample shortcuts':'Example shortcuts removed';
    }
    if (key==='return') {
      const target = current();
      const active = target?.tab.space;
      const count = active?.tabs.filter(t=>!t.shelved).length || 0;
      return dialog('Welcome back',`<div class="introTasks"><small>Reopen simulation · no new processes</small>
        <p>${active ? `${active.host.name} / ${active.name} · ${count} open tab${count===1?'':'s'}.` : 'Focus desk.'} Your layout and any unsent draft are still here. Hiding first steps doesn’t remove your setup.</p>
        ${control('resume',icon('undo')+'Return to my desk','primary')}${control('again','Show first steps again')}</div>`);
    }
    if (key==='resume' || key==='again') {
      open = key==='again';
      if (open) step = 0;
      render();
      $('status').textContent = 'Same desk · nothing restarted';
    }
    paint();
    if (!open || key==='prefix') firstInput()?.focus();
  });
  document.addEventListener('keydown',e=>{
    if (!prefix || e.isComposing || document.querySelector('dialog[open]')) return;
    if (!armed && e.ctrlKey && e.key.toLowerCase()==='b') {
      e.preventDefault();
      armed = true;
      $('status').textContent = 'Ctrl B · % Split right · c New shell tab · Esc Cancel';
    } else if (armed && !['Control','Shift'].includes(e.key)) {
      armed = false;
      $('status').textContent = 'Example shortcuts · Ctrl B';
      if (!['%','c','Escape'].includes(e.key)) return;
      e.preventDefault();
      if (e.key==='%') run(0);
      if (e.key==='c') create('Shell','tab',{runtime:null});
    }
  },true);
  paint();
  firstInput()?.focus();
}
