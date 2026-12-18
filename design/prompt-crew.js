'use strict';

// Both walkthroughs use the live editor. Never replace a draft or take control.
function studyComposer(p) {
  return $('layout').querySelector(`[data-pane="${p.id}"][data-view="${p.writer}"] form textarea`);
}

function prefillStudyPrompt(p, text) {
  if (p.writer === 'focus' && !studyComposer(p)) {
    $('layout').querySelector(`[data-focus-pane="${p.id}"]`)?.click();
  }
  const input = studyComposer(p);
  if (!input) return;
  if (!p.draft) {
    input.value = text;
    input.dispatchEvent(new Event('input', {bubbles:true}));
  }
  input.focus();
}

function createPromptCrew({newTab, visit, render, mark, flag, hostOf, workers, gather}) {
  const example = `Review the trail hero with four models. Spin up a delegate for each:
- GPT-6.1 Sol high in Codex
- Muse Wonder Full at xhigh
- Gemini 4 Argon in Antigravity
- Sonnet 5.5 in Claude`;
  const trail = new Map([
    ['Codex', ['Layout', 'Check the viewport height and CSS fallback.', 'Keep a 100vh fallback before 100svh for older browsers.']],
    ['Pi', ['Mobile', 'Try a narrow screen and a long trail name.', 'Let long trail names wrap above the route details.']],
    ['Claude Code', ['Accessibility', 'Check title contrast and keyboard focus.', 'Extend the gradient behind the title when it wraps.']],
    ['OMP', ['Regression', 'Choose the most useful regression test.', 'Should we add a landscape snapshot with the browser bar visible?']],
  ]);
  trail.set('Muse', trail.get('Pi'));
  trail.set('Antigravity', trail.get('OMP'));
  const runs = new WeakMap();
  const key = name => name.toLowerCase().replace(/[- ]/g, '');
  const aliases = new Map([...harnessMarks.keys()].map(kind => [key(kind), kind]));
  aliases.set('claude', 'Claude Code').set('gemini', 'Gemini CLI').set('ohmypi', 'OMP');
  const names = [...harnessMarks.keys(), 'Claude', 'Gemini', 'Oh My Pi', 'Open Code'].join('|').replaceAll(' ', '[ -]?');
  const name = new RegExp(`^@?(${names})\\b`, 'i');
  const roleLine = new RegExp(`^\\*{0,2}@?(${names})\\b\\**\\s*(?::|[-–—]|→|for\\b)\\**\\s*(.+)$`, 'i');
  const provider = new RegExp(`\\b(?:in|via|using|through|on|with)\\s+(?:the\\s+)?@?(${names})\\b`, 'i');

  // Read a contiguous list, not every harness mentioned anywhere in a task.
  function roster(text) {
    const kinds = new Set();
    for (let match; (match = text.match(name));) {
      kinds.add(aliases.get(key(match[1])));
      text = text.slice(match[0].length);
      const separator = text.match(/^\s*(?:[,/+&;]\s*(?:and\s+)?|(?:and|plus|as well as)\s+)\s*/i);
      if (!separator) break;
      text = text.slice(separator[0].length);
    }
    return kinds;
  }

  function parse(text) {
    const request = text.replace(/^(?:(?:can|could|would) you\s+|i(?: want| need|’d like|'d like) you to\s+)?(?:please\s+)?/i, '');
    if (/^(?:reply|send|steer|queue|message|ping|notify|contact|reach out to|check with|tell me|how|why|what|which|explain)\b/i.test(request) ||
        /\b(?:don't|don’t|do not|instead of|rather than|except|without using)\b/i.test(request)) return;
    const roles = new Map(), routes = [], shared = [];
    const modelList = /\b(?:models?|reasoning|effort)\b/i.test(request);
    for (const line of text.split('\n')) {
      const raw = line.trim();
      const item = raw.replace(/^(?:[-*•]|\d+[.)])\s+/, '');
      // An explicit provider wins over a model name that is also a harness:
      // “Gemini 4 Argon in Antigravity” belongs in Antigravity, not Gemini CLI.
      const assignment = item.match(roleLine);
      const via = !assignment && item !== raw && item.match(provider);
      const role = assignment || via || (item !== raw && item.match(name));
      if (!role) { shared.push(line); continue; }
      const kind = aliases.get(key(role[1]));
      const model = via || (!assignment && item.length > role[0].length &&
        (modelList || /\b(?:xhigh|effort|reasoning)\b/i.test(item)));
      // Preserve the requested spelling and effort, including an omitted effort.
      // A harness can own several independent model requests.
      if (model) {
        const label = via ? (item.slice(0, via.index).trimEnd() + item.slice(via.index + via[0].length)).trim() : item;
        routes.push({kind, model:label || item});
      } else {
        if (!roles.has(kind)) routes.push({kind});
        const instruction = role[2] || item.slice(role[0].length).trim();
        roles.set(kind, [roles.get(kind), instruction].filter(Boolean).join('\n'));
      }
    }
    const brief = shared.join('\n').trim();
    const ask = /^(?:ask|tell)\s+(?:(?:both|the following|all four|agents?)\s+)?/i.exec(request);
    const launch = /^(?:launch|start|spawn|delegate|spin up|dispatch|assign|run|use|have|get|let|bring in|fan out)\b/i.test(request);
    const task = /^(?:review|check|test|audit|debug|fix|investigate|inspect|analy[sz]e|build|implement|write|design|plan|refactor|try|give|do|split|compare|get|request)\b/i.test(request);
    const separate = /\b(?:independent(?:ly)?|separate(?:ly)?|in parallel|own tabs?|sub-?agents?|each (?:a |to )?review)\b/i.test(request);
    let kinds = roster(request.slice(ask?.[0].length || 0));
    if (ask && kinds.size < 2 && !/^(?:ask|tell) (?:a )?(?:new|fresh)\b/i.test(request)) return;
    if (!kinds.size && (task || launch || separate || ask)) {
      const start = /\b(?:with|using|via|from|by|across|in|to|for|ask|tell|have|get|let|use|launch|start|spawn|run|delegate|dispatch|spin up|assign|bring in|agents?|harnesses|tabs?)\b\s*[:—-]?\s*(?:(?:a|the|new|fresh|both|all|four|separate|independent)\s+)*/gi;
      for (const marker of brief.matchAll(start)) {
        kinds = roster(brief.slice(marker.index + marker[0].length));
        if (kinds.size) break;
      }
    }
    if (!launch && !task && !separate && !ask && !routes.length && !(kinds.size > 1 && /\b(?:review|check|test|audit|inspect|investigate)\b/i.test(request))) return;
    if (routes.length === 1 && !kinds.size && !task && !launch && !separate) return;
    for (const {kind} of routes) kinds.delete(kind);
    for (const kind of kinds) routes.push({kind});
    if (routes.length) return {brief, routes, roles};
  }

  function revealRun(p, id) {
    $('layout').querySelector(`[data-pane="${p.id}"] [data-crew-run="${id}"]`)?.scrollIntoView({block:'nearest'});
  }

  function submit(p, text) {
    const plan = parse(text);
    if (!plan) return false;
    if (!workers.includes(p) || !hostOf(p).online || p.atShell || $('review').open || !studyComposer(p)) return true;
    const {brief, routes, roles} = plan;
    const review = /\breviews?\b/i.test(brief);
    const demo = review && /\btrail\b/i.test(brief) && /\bhero\b/i.test(brief);
    let id;
    for (const {kind, model} of routes) {
      const [role, hint, sample] = (demo && (model || !roles.has(kind)) && trail.get(kind)) || [];
      const instruction = (!model && roles.get(kind)) || hint || '';
      const title = `${role || kind} ${review ? 'review' : 'task'}`;
      const tab = newTab(p.tab.space, kind, [[kind, title, sample?.endsWith('?') ? 'Needs you' : 'Ready',
        esc(brief || (model ? 'Model request' : instruction)), brief || model ? esc(instruction) : '']]);
      tab.checkout = p.tab.checkout;
      const child = tab.last;
      id ??= child.id;
      child.parent = p;
      child.bay = p.bay;
      child.crew = {run:id, parentId:p.id, instruction, sample, model};
    }
    if (!runs.has(p)) runs.set(p, []);
    runs.get(p).push({brief:routes.some(route => route.model) ? text : brief, id});
    p.draft = '';
    render(p);
    const family = $('agents').querySelector(`[data-family="${p.id}"]`);
    if (family?.getAttribute('aria-expanded') === 'false') family.click();
    $('agents').querySelector(`[data-agent="${p.id}"]`)?.scrollIntoView({block:'start'});
    revealRun(p, id);
    return true;
  }

  function mount(p, thread, canType) {
    const reviewing = thread.closest('article').dataset.view === 'review';
    if (p.crew) {
      thread.classList.add('crew-child');
      const parent = p.parent?.id === p.crew.parentId && workers.includes(p.parent) && p.parent;
      const result = document.createElement('div');
      result.className = 'crew-result';
      const hint = parent ? (canType ? `Notes here also appear in ${parent.kind}’s summary.` : `Shared with ${parent.kind}.`) : 'The original session is closed.';
      result.innerHTML = p.crew.sample ? `<small>Sample review · No model calls</small>${p.crew.sample}` : `<small>Local study · No model calls</small>${hint}`;
      const assignment = thread.querySelector('p');
      if (p.crew.model) {
        const label = document.createElement('div');
        label.className = 'crew-model';
        label.textContent = `Requested · ${p.crew.model}`;
        thread.before(label);
        const model = document.createElement('strong');
        model.textContent = `${p.crew.model} · ${p.kind}`;
        result.prepend(model);
      }
      assignment.after(result);
      if (parent && !reviewing) {
        const back = document.createElement('button');
        back.dataset.crewBack = parent.id;
        back.innerHTML = `${icon('undo')} Back to ${parent.kind}`;
        back.onclick = () => {
          if (!workers.includes(parent)) return;
          visit(parent);
          revealRun(parent, p.crew.run);
        };
        result.append(back);
      }
    }
    if (!runs.has(p)) return;
    const children = Map.groupBy(workers.filter(child => child.parent === p && child.crew), child => child.crew.run);
    for (const {brief, id} of runs.get(p)) {
      const group = children.get(id);
      if (!group) continue;
      const run = document.createElement('section');
      run.className = 'crew-run';
      run.dataset.crewRun = id;
      run.innerHTML = `<div class="crew-caption">${icon('branch')} ${group.length} ${group.length === 1 ? 'tab' : 'independent tabs'} · Simulation</div>
        <strong>${esc(brief || 'Individual assignments')}</strong>`;
      for (const child of group) {
        const row = document.createElement(reviewing ? 'div' : 'button');
        row.className = 'crew-row';
        const status = flag(child);
        const summary = child.notes.at(-1) || child.crew.sample || child.crew.instruction || 'Ready for a note';
        const model = child.crew.model;
        row.innerHTML = `${mark(child)}<strong>${child.kind}${model ? ` <span>· ${esc(model)}</span>` : ''}</strong><span data-status="${status}">${status}</span>
          <span class="crew-summary">${esc(summary)}</span>`;
        if (!reviewing) {
          row.dataset.crewVisit = child.kind;
          row.onclick = () => { if (workers.includes(child)) visit(child); };
        }
        run.append(row);
      }
      if (!reviewing) {
        const compare = document.createElement('button');
        compare.dataset.crewCompare = group.length;
        compare.innerHTML = `${icon('Studio')} ${group.length === 1 ? 'Gather' : `Compare ${group.length} in Gather`}`;
        compare.onclick = () => {
          const live = group.filter(child => workers.includes(child));
          if (live.length) gather(live);
        };
        run.firstChild.append(compare);
      }
      thread.append(run);
    }
  }

  return {open: p => prefillStudyPrompt(p, example), submit, mount, hasDraft: p => !!p.draft};
}
