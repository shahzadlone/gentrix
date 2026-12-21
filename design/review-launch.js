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
  if (fresh || !integrated) {
    const shell = newTab(home,'Terminal', [['Shell','Plain shell','','$ pwd\n'+runLine('pwd',home)+'\n']]).last;
    visit(shell,false);
  }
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
    dialog, firstInput,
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

// Render real workspace controls in an isolated sample. Back, pause and replay never
// rearrange the user's panes, mark requests read or touch the live search history.
function previewWalkthrough(context, agent) {
  const {home,newTab,visit,checkout} = context;
  const tab = newTab(home,'Terminal',[
    ['Shell','Plain shell','',`$ pwd\n${runLine('pwd',home)}\n\n$ git branch --show-current\n${home.branch}`],
    ['Shell','Terminal','','$ pnpm dev\n\n  Ready in 214 ms\n  Watching design/'],
  ]);
  const [shell,second] = tab.panes;
  reviewAttention(context);
  const palette = reviewPalette(context);
  // Modal dialogs escape inherited inertness. Neither the shell nor search
  // should take focus from Next or raise an on-screen keyboard.
  document.body.inert = true;
  $('reviewPalette').inert = true;
  function show(step) {
    if ($('reviewPalette').open) $('reviewPalette').close();
    document.querySelectorAll('.walkTarget').forEach(node=>node.classList.remove('walkTarget'));
    if (!step && tab.panes.length===2) tab.panes.pop();
    if (step && tab.panes.length===1) tab.panes.push(second);
    visit(step===3 || step===4 ? agent : step ? second : shell,false);
    if (step===2) checkout.show('changes');
    else if (!$('checkout').hidden) checkout.toggle('changes');
    if (step===4) palette.open(false,tab);
    const targets = [
      '#layout .chosen header',
      '#splitTool, #tabs [aria-current=true] .map',
      '#changesButton, #checkout [data-inspect=changes]',
      `#agents [data-open="${agent.id}"], #layout .chosen header`,
      '#rpList [data-tour-tab]',
      '#tabs [aria-current=true]',
    ];
    document.querySelectorAll(targets[step]).forEach(node=>node.classList.add('walkTarget'));
  }
  window.addEventListener('message',e=>{
    if (e.source===parent && Number.isInteger(e.data?.lesson) && e.data.lesson>=0 && e.data.lesson<=5) show(e.data.lesson);
  });
}

function workspaceGuide({dialog,firstInput,quick}) {
  const lessons = [
    ['Terminal','Your first terminal','The shell opens on Laptop. The path and Git branch show where you’re working.'],
    ['Pair','Two panes, one tab','New tab starts a separate layout. Split keeps both panes in this tab. The filled side of its map shows which pane is active.'],
    ['Changes','Review a change','Changes shows the Git diff for the selected file. Your terminals stay open while you review.'],
    ['agent','Follow an agent','Linux checks needs a decision. Its Agents row leads straight to the original Codex pane on Studio.'],
    ['search','Find your way back','Search finds tabs, shells and commands. The highlighted Terminal result marked “Your tab” brings back both panes.'],
  ];
  const store = studyPreferences('gentrix.guide.1',{seen:false,step:0},(key,value)=>{
    if (key==='seen' && typeof value==='boolean') return;
    if (key==='step' && Number.isInteger(value) && value>=0 && value<=lessons.length) return;
    throw Error('Invalid guided setup progress');
  });
  let step = store.read().step;
  const guide = document.createElement('section');
  guide.id = 'walkthrough';
  guide.setAttribute('aria-label','Guided setup');
  const stage = document.createElement('dialog');
  stage.id = 'walkStage';
  stage.setAttribute('aria-label','Guided setup · sample workspace');
  const frame = document.createElement('iframe');
  frame.title = 'Workspace demonstration';
  frame.inert = true;
  frame.src = 'spaces.html?tour';
  let ready = false;
  const preview = () => frame.contentWindow.postMessage({lesson:step},'*');
  frame.onload = () => {
    ready = true;
    preview();
  };
  const button = (action,label,cls='') => `<button class="${cls}" data-walk="${action}">${label}</button>`;

  function firstVisit() {
    if (!store.read().seen) welcome();
    else firstInput()?.focus();
  }
  function welcome() {
    store.save({seen:true});
    const resume = step>0 && step<lessons.length;
    dialog('Welcome to Gentrix',`<div id="walkWelcome">
      <p>How would you like to start?</p>
      ${button('quiet',icon('Terminal')+'<span><strong>Quiet start</strong><small>Go straight to a local shell with a few shortcuts you can hide.</small></span>'+icon('right'))}
      ${button('start',icon('map')+`<span><strong>Guided setup</strong><small>${resume ? `Resume at step ${step+1} of ${lessons.length}: ${lessons[step][1]}.` : 'See a split, a Git diff and an agent in five steps. Just choose Next. No typing.'}</small></span>`+icon('right'))}
      <small>Offline demo · No commands or models run. Reopen Guided setup from Customize or Search.</small>
    </div>`);
    const choices = $('walkWelcome');
    choices.onclick = e => {
      const choice = e.target.closest('button');
      if (!choice) return;
      $('modal').close();
      if (choice.dataset.walk==='start') return start();
      guide.remove();
      quick(true);
      firstInput()?.focus();
    };
    choices.querySelector('button').focus();
  }

  function show(next) {
    step = next;
    const finished = step===lessons.length;
    const [,title,description] = lessons[step] || ['','Back at your terminal','Both panes are still here. Done closes this sample and returns to your workspace.'];
    store.save({seen:true,step});
    guide.className = 'walkPlay';
    guide.innerHTML = `<div class="walkRoute">
      <small>${finished ? 'Tour complete' : `Guided setup · ${step+1} / ${lessons.length}`}</small>
      <nav aria-label="Choose a preview">${lessons.map(([glyph,name],i)=>`<button data-walk="${i}" aria-label="${i+1}. ${name}" title="${name}" ${i===step?'aria-current="step"':''} class="${i<step?'earned':''}">${icon(i<step?'check':glyph)}</button>`).join('')}</nav>
    </div>
    <div class="walkCopy" role="status"><h2>${title}</h2><div id="walkTask">${description}</div></div>
    <div class="walkActions">
      ${finished ? button('done','Done','primary')+button('replay','Replay') :
        button('next','Next '+icon('right'),'primary')+(step?button('back','Back'):'')+button('pause','Pause')}
    </div>`;
    if (ready) preview();
    guide.querySelector('.primary').focus({preventScroll:true});
  }
  function start() {
    quick(false);
    if (!stage.open) {
      stage.append(frame,guide);
      document.body.append(stage);
      stage.showModal();
    }
    show(step===lessons.length ? 0 : step);
  }
  function leave() {
    ready = false;
    stage.close();
    stage.remove();
    guide.remove();
  }
  function pause() {
    leave();
    guide.className = 'walkPaused';
    guide.innerHTML = `<small>Guided setup paused · ${step+1} / ${lessons.length}</small>${button('resume','Resume')}${button('replay','Restart')}${button('hide','Hide')}`;
    $('workArea').after(guide);
    guide.querySelector('button').focus();
  }
  stage.oncancel = e => {
    e.preventDefault();
    if (step===lessons.length) leave();
    else pause();
  };
  guide.onclick = e => {
    const key = e.target.closest('button')?.dataset.walk;
    if (!key) return;
    if (key==='pause') pause();
    else if (key==='resume') start();
    else if (key==='replay') { step = 0; start(); }
    else if (key==='done') leave();
    else if (key==='hide') guide.remove();
    else if (key==='next') show(step+1);
    else if (key==='back') show(step-1);
    else show(+key);
  };
  return {welcome,start,firstVisit};
}
