'use strict';

// Offline notation, not a natural-language interpreter or a provider catalog.
const delegation = (() => {
  const example = `Review this codebase for easy wins. Spin up a delegate for:
- GPT-6.1 Sol high in Codex
- Muse Wonder Full at xhigh
- Gemini 4 Argon in Antigravity
- Sonnet 5.5 in Claude`;
  const instruction = /\bdelegates?\s+(?:for|to)\s*:\s*$/im;
  function parse(prompt) {
    const lines = prompt.trim().split(/\r?\n/);
    const start = lines.findIndex(line => instruction.test(line));
    const header = lines.slice(0, start + 1).join('\n').replace(instruction, '').replace(/(?:spin up|start|launch|create) (?:a |one )?$/i, '').trim();
    const routes = [], tail = [];
    for (const raw of lines.slice(start + 1)) {
      const line = raw.trim();
      if (!line) continue;
      if (!/^(?:[-*•]|\d+[.)])\s+/.test(line)) { tail.push(line); continue; }
      const item = line.replace(/^(?:[-*•]|\d+[.)])\s+/, '').replace(/[.;]$/, '');
      const parts = item.split(/\s+in\s+/i);
      const label = parts[0].replace(/\s+(?:at\s+)?(xhigh|high|medium|low)$/i, '').trim();
      const effort = parts[0].slice(label.length).trim().replace(/^at\s+/i,'');
      const name = parts[1] || (/^Muse\b/i.test(label) ? 'Muse' : '');
      const agent = taskTabs.harnesses.find(a => a.toLowerCase() === (/^Claude$/i.test(name) ? 'claude code' : name.toLowerCase()));
      if (!agent || !label || parts.length > 2) throw Error(`Can't route “${item}”. Use “- Model in Harness”, e.g. “- Sonnet 5.5 in Claude”. No tabs opened.`);
      routes.push({ agent, label, effort });
    }
    const brief = [header, ...tail].join('\n').trim();
    if (!brief || !routes.length || routes.length > 8) throw Error('Give a shared task and one to eight bulleted models. No tabs opened.');
    return { brief, routes };
  }
  function prepare(tab) {
    const session = tab.kind === 'Work' ? currentTask() : tab;
    tab.reviewMode = true;
    if (!session.draft.trim()) session.draft = example;
    renderWork(tab);
    tab.panel.querySelector('.draft-input').focus();
  }
  function demo() {
    const task = currentTask();
    const parent = taskTabs.create(task, 'Agent', 'Codex');
    taskTabs.activate(parent);
    prepare(parent);
  }
  function send(tab, session) {
    const text = session.draft.trim();
    if (tab.assignment && !tab.assignment.report) {
      tab.assignment.report = text;
      session.draft = '';
      renderWork(tab);
      workTargets.refreshFamily(currentTask(), tab);
      return true;
    }
    if (tab.reviewMode === false) {
      delete tab.reviewMode;
      return false;
    }
    if (!tab.reviewMode && !instruction.test(text)) return false;
    let plan;
    try { plan = parse(text); }
    catch (error) {
      const field = tab.panel.querySelector('.draft-input');
      field.setCustomValidity(error.message);
      field.reportValidity();
      return true;
    }
    const task = currentTask();
    const assignments = plan.routes.map(route => {
      const child = workTargets.childOf(task, tab, route.agent, plan.brief, route);
      return child.assignment;
    });
    (tab.reviews ||= []).unshift({ brief: plan.brief, assignments });
    delete tab.reviewMode;
    session.draft = '';
    renderBar();
    renderWork(tab);
    tab.panel.querySelector('.review-set').focus({preventScroll:true});
    return true;
  }
  function route(item) {
    return `${esc(item.label)}${item.effort ? ' · ' + esc(item.effort) : ''}`;
  }
  function introduction(tab) {
    if (tab.assignment) {
      const { brief, report } = tab.assignment;
      return `<div class="review-intro"><small>Brief from T${tab.parentId} · local study</small><h2>${route(tab.assignment)}</h2><p class="draft">${esc(brief)}</p>${report ? `<p class="draft receipt">Report · ${esc(report)}</p>` : '<small>Write the finding yourself. No model is connected.</small>'}</div>`;
    }
    if (tab.reviewMode) return `<div class="review-intro"><small>Local walkthrough · no models connected</small><h2>One prompt, several reviewers</h2><p>Edit the shared task, then press Enter once. Each bullet opens an independent notebook. Inspect the brief, write a report or arrange them side by side.</p>
      <p>Use “Delegate for:” and one “- Model in Harness” per line. Labels are illustrative, not verified subscriptions.</p>${button('endReview','Back to notes','accent')}</div>`;
    return '';
  }
  function groups(tab) {
    return (tab.reviews || []).map(({brief,assignments}, index) => {
      const done = assignments.filter(a => a.report).length;
      const task = currentTask();
      const rows = assignments.map(item => {
        const child = task.tabs.find(t => t.id === item.id);
        const status = item.report ? 'Reported' : !child ? 'Closed · missing' : child.atShell ? 'At shell' : 'Awaiting report';
        return `<div class="review-entry"><button class="row" ${child ? `data-act="switchTab:${item.id}"` : 'disabled'}>${icon('harness:' + item.agent)}<span>${route(item)}<small>${esc(item.agent)} · T${item.id}</small></span><small class="end">${status}</small></button>${item.report ? `<p class="draft">${esc(item.report)}</p>` : ''}</div>`;
      }).join('');
      const canTile = assignments.some(a => task.tabs.some(t => t.id === a.id));
      return `<section class="review-set" tabindex="-1"><div class="row"><strong>${done} / ${assignments.length} reports</strong>${canTile ? button('tileReview:' + index,'Tile open tabs','end accent') : ''}</div><p class="draft">${esc(brief)}</p>${rows}<small>Local study · reports are written by you, not generated.</small></section>`;
    }).join('');
  }
  function tile(index) {
    const task = currentTask();
    const children = task.active.reviews[index].assignments.map(a => task.tabs.find(t => t.id === a.id)).filter(Boolean);
    if (children.length) paneWorkspace.tileReview(children);
  }
  return { demo, prepare, introduction, groups, send, tile };
})();
