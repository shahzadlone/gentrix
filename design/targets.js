'use strict';

// Short references are for this study instance only. An address is never a grant.
const workTargets = (() => {
  let spaces = 0, panes = 0;
  function identify(task) {
    task.spaceId = 'S' + ++spaces;
    task.paneIds = new Map();
  }
  function address(task, tab) {
    const pane = task.paneIds.get(tab);
    return `${task.spaceId}/T${tab.id}${pane ? '/' + pane : ''}`;
  }
  function sync(task, visible) {
    const slots = task.paneIds;
    const incoming = visible.filter(tab => !slots.has(tab));
    const outgoing = [...slots.keys()].filter(tab => !visible.includes(tab));
    // Switching a tab in place retains the pane address, never the tab address.
    if (incoming.length === 1 && outgoing.length === 1 && task.tabs.includes(outgoing[0])) {
      slots.set(incoming[0], slots.get(outgoing[0]));
    }
    for (const tab of outgoing) slots.delete(tab);
    for (const tab of incoming) if (!slots.has(tab)) slots.set(tab, 'P' + ++panes);
    if (incoming.length || outgoing.length) {
      for (const [i, button] of [...$('tabStrip').children].entries()) {
        const tab = task.tabs[i];
        button.title = `${taskTabs.title(tab)} · ${address(task, tab)}`;
      }
    }
  }
  function inspect(id) {
    const { task, tab } = taskTabs.catalog().find(item => item.tab.id === Number(id));
    const ref = address(task, tab);
    const parent = task.tabs.find(item => item.id === tab.parentId);
    const links = task.tabs.filter(item => item.parentId === tab.id);
    modal('Target details', `<div class="target-details">
      <h3 class="row">${icon(taskTabs.symbol(tab))} ${esc(taskTabs.title(tab))}</h3>
      <p>${esc(task.project)} / ${esc(task.name)} · ${esc(task.host)}</p>
      <label>Space / tab${task.paneIds.has(tab) ? ' / pane' : ' · not tiled'}<input readonly id="targetId" value="${ref}"></label>
      <small>Paste this ID into All tabs. It identifies this study target until reload. It grants no access.</small>
      ${parent ? option('switchTab:' + parent.id, taskTabs.symbol(parent), 'Parent · ' + taskTabs.title(parent), address(task,parent)) : ''}
      ${links.map(child => option('switchTab:' + child.id, taskTabs.symbol(child), 'Child · ' + taskTabs.title(child), address(task,child))).join('')}
      <div class="row actions"><button class="btn primary" id="copyTarget">Copy ID</button>${button('switchTab:' + tab.id,'Show tab')}${button('tabs','All tabs','btn ghost')}</div></div>`);
    $('copyTarget').onclick = async e => {
      const control = e.currentTarget;
      $('targetId').select();
      try { await navigator.clipboard.writeText(ref); control.textContent = 'Copied'; }
      catch { control.textContent = 'Selected · copy manually'; }
    };
  }
  function links(tab) {
    const task = currentTask();
    const family = task.tabs.filter(t => t.id === tab.parentId || t.parentId === tab.id && !t.assignment);
    const relation = family.map(t => button('switchTab:' + t.id,
      `${icon(taskTabs.symbol(t))} ${t.id === tab.parentId ? 'Parent' : 'Child'} · ${esc(taskTabs.title(t))} · T${t.id}`, 'row')).join('');
    return `<div class="family row">${button('target:' + tab.id, icon('link') + ' T' + tab.id, 'row')}${relation}
      ${!inPresentation ? button('delegate',icon('plus') + 'Delegate','row') : ''}</div>${delegation.groups(tab)}`;
  }
  function refreshFamily(task, changed) {
    if (task !== currentTask()) return;
    for (const item of task.tabs) {
      if (item.parentId !== changed.id && changed.parentId !== item.id) continue;
      const row = item.panel?.querySelector('.family');
      if (row) {
        for (const group of row.parentElement.querySelectorAll('.review-set')) group.remove();
        row.outerHTML = links(item);
      }
    }
  }
  function childOf(task, parent, agent, instruction, route) {
    const child = taskTabs.create(task, 'Agent', agent);
    child.parentId = parent.id;
    if (route) child.assignment = { ...route, id: child.id, brief: instruction, report: '' };
    else child.notes.push(`From ${taskTabs.title(parent)} · T${parent.id}\n${instruction}`);
    return child;
  }
  function delegate() {
    const task = currentTask(), parent = task.active;
    const agents = taskTabs.harnesses.filter(agent => agent !== parent.agent);
    const choices = agents.map((agent,i) => `<label class="row"><input type="radio" name="agent" value="${agent}" ${i === 0 ? 'checked' : ''}>${icon('harness:' + agent)}${agent}</label>`).join('');
    modal('Delegate a task', `<form id="delegateForm"><p class="row">${icon(taskTabs.symbol(parent))} ${esc(taskTabs.title(parent))} · ${address(task,parent)}</p>
      ${!parent.assignment || parent.assignment.report ? '<button type="button" class="row review-trigger" data-act="reviewPrompt">' + icon('layers') + 'One prompt · multiple harnesses' + icon('right') + '</button>' : ''}
      <fieldset><legend>Child harness</legend><div class="agent-picks">${choices}</div></fieldset>
      <label class="field">Instructions<textarea name="note" required maxlength="2000" placeholder="Review the mobile layout and report clipping…"></textarea></label>
      <small>Study only. Only this message goes into the child notebook. No running process, account, files or tool permissions are inherited.</small>
      <div class="row actions"><button type="submit" value="right" class="btn primary">Open beside</button><button type="submit" value="tab" class="btn">New tab</button></div></form>`);
    const form = $('delegateForm');
    form.onsubmit = event => {
      event.preventDefault();
      const data = new FormData(form), note = data.get('note').trim();
      if (!note) return form.elements.note.focus();
      const child = childOf(task,parent,data.get('agent'),note);
      $('modal').close();
      if (event.submitter?.value === 'tab') taskTabs.activate(child);
      else paneWorkspace.action('split.right',child);
      refreshFamily(task, child);
    };
  }
  function board(tab) {
    tab.panel.innerHTML = `<header class="pane-title row">${icon('cube')}Design board<div class="end row">${tool('target:' + tab.id,'link','Inspect target')}${zoom()}</div></header>
      <div class="flow board"><small>App surface study · local sample</small>
      <div class="artboard" data-variant="${tab.alternate ? 'line' : 'fill'}"><span>RIDGELINE / 01</span><strong>Walk further.</strong><i>Explore trails ${icon('arrow')}</i></div>
      <div class="row actions">${button('variant', 'Switch style')}${button('shareBoard','Share selection…','btn primary')}</div>
      <p>Share only the selected design’s text and style. No outside app is connected.</p></div>`;
  }
  function share() {
    const task = currentTask(), source = task.active;
    const message = `${address(task, source)} · Design board\nWalk further. / Explore trails · ${source.alternate ? 'Outline' : 'Solid'} button`;
    const agents = task.tabs.filter(tab => tab.kind === 'Agent' && !tab.atShell);
    modal('Share one selection', `<div class="target-details"><p class="board-excerpt">${esc(message)}</p>
      <small>Send this exact note once to a study notebook. No ongoing access or control.</small>
      ${agents.map(tab => option('sendBoard:' + tab.id,taskTabs.symbol(tab),taskTabs.title(tab),address(task,tab))).join('') || '<p>Open a harness via Terminal first.</p>'}
      ${button('close','Cancel','btn ghost')}</div>`);
    // Recheck the exact object rather than resolving whichever pane has focus later.
    for (const button of $('dialogContent').querySelectorAll('[data-act^="sendBoard:"]')) {
      const receiver = agents.find(tab => tab.id === Number(button.dataset.act.split(':')[1]));
      button.onclick = e => {
        e.stopPropagation();
        receiver.notes.push(message);
        $('modal').close();
        taskTabs.activate(receiver);
        renderWork(receiver);
        const thread = receiver.panel.querySelector('.thread');
        thread.scrollTop = thread.scrollHeight;
      };
    }
  }
  function demo() {
    const task = currentTask();
    const parent = taskTabs.create(task, 'Agent', 'Gents');
    const child = childOf(task, parent, 'Codex', 'Review the design board’s button contrast. Ask before changing anything.');
    paneWorkspace.triptych(parent, child, taskTabs.create(task,'Board'));
  }
  return { identify, address, sync, inspect, links, refreshFamily, childOf, delegate, board, share, demo };
})();
