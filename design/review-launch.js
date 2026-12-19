'use strict';

function reviewLaunch({variant,fresh,hosts,workers,panes,home,newTab,visit,previous,flow,devices,dialog,current,create,render}) {
  const integrated = variant === undefined;
  if (!integrated) {
    // Only the three comparisons use the empty team and two saved SSH examples.
    for (const host of hosts) {
      host.spaces.length = 0;
      host.online = !!host.local;
    }
    home.tabs.length = workers.length = previous.length = 0;
    panes.clear();
    hosts[0].spaces.push(home);
  }
  let shell;
  function terminal(remember = true) {
    if (!home.host.online) return devices();
    if (!shell || shell.ended || shell.tab.shelved || shell.tab.space !== home || shell.line) {
      shell = newTab(home,'Terminal', [['Shell','Plain shell','','$ pwd\n'+runLine('pwd',home)+'\n']]).last;
    }
    if (current() !== shell) visit(shell,remember);
  }
  if (fresh || !integrated) terminal(false);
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
  let open = !integrated, step = 0, prefix = false, armed = false;
  const tried = new Set();
  const control = (id,text,cls='') => `<button class="${cls}" data-intro="${id}">${text}</button>`;
  const dismiss = '<button data-intro="dismiss" title="Hide tips" aria-label="Hide tips">'+icon('close')+'</button>';
  const setup = control('setup',icon('tune')+'Set up');
  const compact = integrated || variant === '1', checklist = variant === '2';
  const tourButton = integrated ? control('tour',icon('map')+'Guided setup') : '';
  if (!integrated) {
    const foot = document.querySelector('main > footer');
    foot.querySelector('a').remove();
    foot.insertAdjacentHTML('beforeend',control('return',icon('undo')+'Try reopening')+control('setup',icon('layers')+'First steps'));
  }
  function paint() {
    document.querySelector('.introTarget')?.classList.remove('introTarget');
    dock.hidden = !open;
    if (!open) return;
    const [glyph,title,body,action,target] = steps[step];
    if (compact) {
      dock.innerHTML = `<strong>${icon('agent')}Quick start</strong>${control(0,icon('Pair')+'Split')}${control(1,icon('agent')+'Agents')}${setup}${tourButton}${dismiss}`;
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
  if (integrated) {
    dock.hidden = true;
  } else if (checklist) {
    const small = matchMedia('(max-width:950px)');
    const position = () => small.matches ? work.after(dock) : work.append(dock);
    small.onchange = position;
    position();
  } else if (compact) work.before(dock);
  else work.after(dock);
  const close = () => $('modal').close();
  function setupMenu() {
    dialog('First steps',`<div class="introTasks"><small>Choose what to explore. Nothing is required.</small>${tourButton}${steps.map(([glyph,label],i)=>control(i,icon(glyph)+label+icon(tried.has(i)?'check':'right'))).join('')}</div>`);
  }
  function agents() {
    if (integrated && current()?.tab.space.host !== home.host) return flow.launch('tab',true);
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
      if ($('tabTools').hidden) return;
      if ($('splitTool').disabled) flow.launch('tab',true);
      else flow.split('right');
    }
    if (i===1) agents();
    if (i===2) shortcuts();
    if (i===3) flow.launch('tab',true,true);
    if (i===4) devices();
  }
  const tour = integrated && workspaceGuide({
    dialog, current, panes, terminal, getShell:()=>shell, setupMenu,
    quick(show) {
      open = show;
      if (open) work.before(dock);
      paint();
    }
  });
  document.addEventListener('click',e=>{
    const key = e.target.closest('[data-intro]')?.dataset.intro;
    if (!key) return;
    if ($('modal').open) close();
    if (/^\d$/.test(key)) return run(Number(key));
    if (key==='tour') return tour.start();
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
    if (!prefix || e.isComposing || $('tabTools').hidden || document.querySelector('dialog[open]')) return;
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
  if (integrated) return tour;
  paint();
  firstInput()?.focus();
}

function workspaceGuide({dialog,current,panes,terminal,getShell,setupMenu,quick}) {
  const lessons = [
    ['Terminal','Check your branch','Branch checked'],
    ['Pair','Work side by side','Split explored'],
    ['Changes','Inspect a change','Changes explored'],
    ['agent','Jump to an agent','Agent found'],
    ['search','Find your way back','Terminal found'],
  ];
  const count = lessons.length;
  const store = studyPreferences('gentrix.guide.1',{seen:false,step:0,earned:[]},(key,value)=>{
    if (key==='seen' && typeof value==='boolean') return;
    if (key==='step' && Number.isInteger(value) && value>=0 && value<=count) return;
    if (key==='earned' && Array.isArray(value) && value.every(i=>Number.isInteger(i) && i>=0 && i<count)) return;
    throw Error('Invalid guided setup progress');
  });
  const saved = store.read();
  const earned = new Set(saved.earned);
  const mobile = matchMedia('(max-width:760px)');
  const guide = document.createElement('section');
  guide.id = 'walkthrough';
  guide.setAttribute('aria-label','Guided setup');
  const hint = document.createElement('div');
  hint.id = 'walkHint';
  hint.setAttribute('role','status');
  const observer = new MutationObserver(point);
  let step = saved.step, listeners, target, original, otherShell, searchAction;
  const button = (action,label,cls='') => `<button class="${cls}" data-walk="${action}">${label}</button>`;
  const input = () => document.querySelector('#layout .chosen.flowShell input');
  const focusDesk = () => (input() || document.querySelector('#layout .chosen') || $('customize')).focus();

  function firstVisit() {
    if (!store.read().seen) welcome();
    else input()?.focus();
  }
  function welcome() {
    store.save({seen:true});
    const resume = step<count && (step || earned.size);
    dialog('Welcome to Gentrix',`<div id="walkWelcome">
      <p>How would you like to start?</p>
      ${button('quiet',icon('Terminal')+'<span><strong>Quiet start</strong><small>Go straight to a local shell with a few shortcuts you can hide.</small></span>'+icon('right'))}
      ${button('start',icon('map')+`<span><strong>Guided setup</strong><small>${resume ? `Resume at step ${step+1} of ${count}: ${lessons[step][1]}.` : 'Try a split, visit an agent and find your way back in five hands-on steps.'}</small></span>`+icon('right'))}
      <small>Offline practice · No commands or models run. Open Guided setup anytime from Customize or Search.</small>
    </div>`);
    const choices = $('walkWelcome');
    choices.onclick = e => {
      const choice = e.target.closest('button');
      if (!choice) return;
      $('modal').close();
      if (choice.dataset.walk==='start') return start();
      stop();
      quick(true);
      terminal();
      input()?.focus();
    };
    choices.querySelector('button').focus();
  }

  function clearTarget() {
    if (!target) return;
    target.classList.remove('walkTarget');
    if (original===null) target.removeAttribute('aria-describedby');
    else target.setAttribute('aria-describedby',original);
    target = null;
  }
  function stop() {
    listeners?.abort();
    listeners = null;
    observer.disconnect();
    clearTarget();
    hint.remove();
    guide.remove();
  }
  function start() {
    stop();
    quick(false);
    if (step===count) { step = 0; earned.clear(); }
    if (step<2 || !getShell() && step!==3) terminal();
    $('workArea').after(guide);
    listeners = new AbortController();
    const {signal} = listeners;
    const palette = $('reviewPalette');
    // Follow the actual launcher, sidebar and pane DOM as the workspace replaces them.
    for (const node of [$('layout'),$('agents'),$('content')]) observer.observe(node,{childList:true,attributes:true,attributeFilter:['hidden']});
    for (const node of [palette,$('modal')]) observer.observe(node,{attributes:true,attributeFilter:['open']});
    observer.observe(document.body,{attributes:true,attributeFilter:['class']});
    observer.observe($('checkout'),{attributes:true,attributeFilter:['class','hidden']});
    mobile.addEventListener('change',point,{signal});
    $('layout').addEventListener('submit',e=>{
      if (e.target!==target?.form) return;
      const command = target.value.trim();
      if (step===0 && command==='git status' || step===1 && otherShell && command==='pwd') advance();
    },{capture:true,signal});
    document.addEventListener('click',acted,{signal});
    palette.addEventListener('keydown',e=>{
      searchAction = e.key==='Enter' && !e.isComposing;
    },{capture:true,signal});
    palette.addEventListener('click',e=>{
      searchAction = !!e.target.closest('[role=option],#rpGo');
    },{capture:true,signal});
    palette.addEventListener('close',()=>{
      if (step===4 && searchAction && $('rpQuery').value.trim() && getShell() && current()?.tab===getShell().tab) advance();
      searchAction = false;
    },{signal});
    show(step);
  }
  function acted(e) {
    const b = e.target.closest('button');
    if (!b || guide.contains(b)) return;
    if (step===1 && b.dataset.kind==='Shell' && current()?.tab.panes.length>1 && current().tab===getShell()?.tab) advance();
    else if (step===3 && e.composedPath().includes($('agents')) && current()?.id===Number(b.dataset.open)) advance();
  }

  function advance() {
    earned.add(step);
    show(step+1,lessons[step][2]);
  }
  function show(next,reward='') {
    clearTarget();
    hint.remove();
    step = next;
    // A replay should teach both panes without accumulating another split each time.
    const shell = getShell();
    otherShell = step===1 && shell?.tab.panes.find(p=>p!==shell && p.kind==='Shell' && !p.line);
    searchAction = false;
    store.save({seen:true,step,earned:[...earned]});
    const finished = step===count;
    guide.className = 'walkPlay';
    guide.innerHTML = `<div class="walkRoute">
      <small>${finished ? 'Guided setup' : `Guided setup · ${step+1} / ${count}`}</small>
      <nav aria-label="Choose a lesson">${lessons.map(([glyph,title],i)=>`<button data-walk="${i}" aria-label="${i+1}. ${title}${earned.has(i)?' · Completed':''}" title="${title}" ${i===step?'aria-current="step"':''} class="${earned.has(i)?'earned':''}">${icon(earned.has(i)?'check':glyph)}</button>`).join('')}</nav>
    </div>
    <div class="walkCopy" role="status">
      ${reward?`<small>${icon('check')}${reward}</small>`:''}
      <h2>${finished?'Walkthrough finished':lessons[step][1]}</h2>
      <div id="walkTask">${finished ? `${earned.size} of ${count} completed. ${earned.size<count?'Pick a missed step to try it. ':''}Replay anytime from Customize.`:''}</div>
    </div>
    <div class="walkActions">
      ${finished ? button('done','Done','primary')+button('setup','More setup')+button('replay','Replay') :
        button('point','Focus target','primary')+(step?button('back','Back'):'')+button('skip',earned.has(step)?'Next':'Skip')+button('pause','Pause')}
    </div>`;
    if (finished) {
      observer.disconnect();
      listeners.abort();
      guide.querySelector('[data-walk=done]').focus();
    } else {
      point();
      (target || guide.querySelector('[data-walk=point]')).focus();
    }
  }

  function point() {
    if (!listeners || step===count) return;
    const shell = getShell();
    const action = guide.querySelector('[data-walk=point]');
    let next, text, surface, label = 'Focus target';
    const picker = $('modal').open && $('launchTools');
    const palette = $('reviewPalette');
    if (step===1 && picker) {
      surface = picker;
      if (picker.querySelector('[data-side=tab][aria-pressed=true]')) {
        next = picker.querySelector('[data-side=right]');
        text = 'Choose Right to split this tab instead of opening another.';
      } else if (picker.querySelector('[data-group=terminal]')) {
        next = picker.querySelector('[data-group=terminal]');
        text = 'Choose Terminal. It can run either a shell or an agent.';
      } else if (picker.querySelector('[data-runtime=host][aria-pressed=false]')) {
        next = picker.querySelector('[data-runtime=host]');
        text = 'Choose Host to use this machine without creating a Bay.';
      } else {
        next = picker.querySelector('[data-kind=Shell]');
        text = 'Choose Plain shell. Both panes will keep their own input.';
      }
    } else if (step!==3 && (!shell || shell.ended || shell.tab.shelved || !shell.tab.space.host.online || step<2 && current()?.tab!==shell.tab || step===2 && $('changesButton').disabled)) {
      label = 'Open terminal';
      text = 'Return to a local terminal for this step. Your other tabs stay open.';
    } else if (step<2 && $('checkout').matches('.co-overlay:not([hidden])')) {
      next = $('checkoutClose');
      text = 'Close this panel to reach the command line.';
    } else if (step===0) {
      next = $('layout').querySelector(`[data-pane="${shell.id}"] input`);
      text = 'Type <code>git status</code> at the prompt and press <kbd>Enter</kbd> to see the current branch.';
    } else if (step===1) {
      next = otherShell && $('layout').querySelector(`[data-pane="${otherShell.id}"] input`);
      if (next) text = 'Already split! Run <code>pwd</code> in the highlighted shell to check its folder. The first pane keeps its own history.';
      else {
        next = $('splitTool');
        text = 'Choose <b>Split pane</b> beside the tabs, then Terminal → Plain shell. Your first shell stays open.';
      }
    } else if (step===2) {
      const reviewing = $('changesButton').getAttribute('aria-pressed')==='true';
      if (target===$('checkoutClose') && $('checkout').hidden) return advance();
      next = reviewing ? $('checkoutClose') : $('changesButton');
      text = reviewing ? 'Review the diff, then close Changes with the highlighted ×. Nothing needs staging.' :
        'Choose <b>Changes</b> to inspect a diff without leaving your terminal.';
    } else if (step===4 && palette.open) {
      surface = palette;
      next = $('rpQuery');
      text = `Search for “${esc(shell.tab.name)}”. Open that tab on Laptop with Enter or a click.`;
    } else {
      const search = step===4;
      if (!$('sidebar').getClientRects().length) {
        next = document.querySelector('.expand');
        text = `Open the sidebar to reach ${search?'Search. You can also use Ctrl or ⌘ + K.':'Agents.'}`;
      } else {
        if (mobile.matches) surface = $('sidebar');
        if (search) {
          next = $('findSpace');
          text = `Open <b>Search</b> (Ctrl or ⌘ + K). Find “${esc(shell.tab.name)}” and jump back to your tab.`;
        } else if ($('agents').hidden) {
          next = document.querySelector('[aria-controls=agents]');
          text = 'Expand Agents to see the team.';
        } else {
          for (const b of $('agents').querySelectorAll('[data-open]')) {
            if (panes.get(+b.dataset.open).tab.space.host.online) { next = b; break; }
          }
          if (next) text = 'Open any online agent under <b>Agents</b> to see its original pane. No need to send a message.';
          else if ($('filter').getAttribute('aria-pressed')==='true') {
            next = $('filter');
            text = 'Turn off Needs you to see the rest of the team.';
          } else {
            next = $('newTool');
            text = 'No agents online. Open a new tab → Terminal and choose an agent, or skip this step.';
          }
        }
      }
    }
    const task = $('walkTask');
    if (task.innerHTML!==text) task.innerHTML = text;
    if (action.textContent!==label) action.textContent = label;
    if (surface) {
      if (hint.innerHTML!==text) hint.innerHTML = text;
      if (hint.parentNode!==surface) {
        if (surface===$('sidebar')) $('railTools').after(hint);
        else surface.prepend(hint);
      }
    } else hint.remove();
    if (next===target) return;
    clearTarget();
    if (!next) return;
    target = next;
    original = target.getAttribute('aria-describedby');
    target.setAttribute('aria-describedby',`${original?original+' ':''}${surface?hint.id:task.id}`);
    target.classList.add('walkTarget');
    target.scrollIntoView({block:'nearest',inline:'nearest'});
    if (surface && surface!==palette || step===2 && target===$('checkoutClose')) target.focus({preventScroll:true});
  }

  guide.onclick = e => {
    const key = e.target.closest('button')?.dataset.walk;
    if (!key) return;
    if (key==='point') {
      if (!target) { terminal(); point(); }
      target?.focus();
    } else if (key==='pause') {
      stop();
      guide.className = 'walkPaused';
      guide.innerHTML = `<small>Guided setup paused · ${step+1} / ${count}</small>${button('resume','Resume')}${button('replay','Restart')}${button('hide','Hide')}`;
      $('workArea').after(guide);
      guide.querySelector('button').focus();
    } else if (key==='resume') start();
    else if (key==='replay') {
      earned.clear();
      step = 0;
      start();
    } else if (key==='done' || key==='hide' || key==='setup') {
      stop();
      if (key==='setup') setupMenu();
      else focusDesk();
    } else if (key==='back') show(step-1);
    else if (key==='skip') show(step+1);
    else if (step===count) { step = +key; start(); }
    else show(+key);
  };
  return {welcome,start,firstVisit};
}
