'use strict';

function createPromptCrew({dialog, newTab, visit, render, mark, flag, hostOf, workers, focus, gather}) {
  const team = [
    ['Codex', 'Layout', 'Check the viewport height and CSS fallback.', 'Keep a 100vh fallback before 100svh for older browsers.'],
    ['Pi', 'Mobile', 'Try a narrow screen and a long trail name.', 'Let long trail names wrap above the route details.'],
    ['Claude Code', 'Accessibility', 'Check title contrast and keyboard focus.', 'Extend the gradient behind the title when it wraps.'],
    ['OMP', 'Regression', 'Choose the most useful regression test.', 'Should we add a landscape snapshot with the browser bar visible?'],
  ];
  const trailPrompt = 'Review the full-bleed trail hero before we ship. Flag one risk and suggest a fix.';
  const drafts = new WeakMap();
  const runs = new WeakMap();
  const pane = p => $('layout').querySelector(`[data-pane="${p.id}"]`);

  function editable(p) {
    return p.kind === 'Gents' && hostOf(p).online && !p.atShell && !$('review').open &&
      pane(p)?.dataset.view === p.writer && (p.writer !== 'focus' || focus.tab.panes.includes(p));
  }

  function revealRun(p, id) {
    pane(p).querySelector(`[data-crew-run="${id}"]`)?.scrollIntoView({block:'nearest'});
  }

  function open(p) {
    if (!editable(p)) return;
    const draft = drafts.get(p) || {
      prompt: p.draft.trim() ? p.draft : p.trail ? trailPrompt : 'Review this change before we ship. Flag one risk and suggest a fix.',
      single: false, kind: 'Codex', instruction: '',
      members: team.map(([, , instruction]) => ({selected: true, instruction})),
    };
    drafts.set(p, draft);
    dialog('Delegate a review', `<div id="promptCrew">
      <div class="crew-source">${mark(p)}Gents ${icon('right')} <span>${hostOf(p).name} / ${p.tab.space.name}</span></div>
      <label for="crewPrompt">Shared prompt</label>
      <textarea id="crewPrompt" rows="3" autofocus></textarea>
      <div class="crew-modes" role="group" aria-label="Reviewers">
        <button data-crew-team>Review team</button><button data-crew-single>Single agent</button>
      </div>
      <div class="crew-members">${team.map(([kind, role], i) => `<div class="crew-member">
        <label><input type="checkbox" data-crew-member="${kind}">${mark({kind, state:true})}<strong>${kind}</strong></label>
        <input type="text" data-crew-instruction="${kind}" aria-label="${kind} instructions" placeholder="${role} instructions (optional)" value="${esc(draft.members[i].instruction)}">
      </div>`).join('')}</div>
      <div class="crew-solo" hidden>
        <div role="group" aria-label="Agent harness">${[...harnessMarks.keys()].filter(kind => kind !== 'Gents').map(kind => `<button data-solo="${kind}">${mark({kind,state:true})}${kind}</button>`).join('')}</div>
        <input type="text" aria-label="Single agent instructions" placeholder="Additional instructions (optional)" value="${esc(draft.instruction)}">
      </div>
      <div class="crew-end"><small>Local simulation · No model calls</small><button data-close>Cancel</button><button data-crew-launch></button></div>
    </div>`, 'agent-views');
    const root = $('promptCrew');
    const prompt = $('crewPrompt');
    const group = root.querySelector('.crew-members');
    const solo = root.querySelector('.crew-solo');
    const teamButton = root.querySelector('[data-crew-team]');
    const singleButton = root.querySelector('[data-crew-single]');
    const launch = root.querySelector('[data-crew-launch]');
    function update() {
      group.hidden = draft.single;
      solo.hidden = !draft.single;
      teamButton.setAttribute('aria-pressed', !draft.single);
      singleButton.setAttribute('aria-pressed', draft.single);
      const count = draft.single ? 1 : draft.members.filter(m => m.selected).length;
      launch.disabled = !count || !draft.prompt.trim();
      launch.textContent = count ? `Launch ${count} tab${count === 1 ? '' : 's'} →` : 'Select agents';
    }
    prompt.value = draft.prompt;
    prompt.oninput = () => { draft.prompt = prompt.value; update(); };
    teamButton.onclick = () => { draft.single = false; update(); };
    singleButton.onclick = () => { draft.single = true; update(); };
    draft.members.forEach((member, i) => {
      const [check, input] = group.children[i].querySelectorAll('input');
      check.checked = member.selected;
      input.disabled = !member.selected;
      check.onchange = () => {
        member.selected = check.checked;
        input.disabled = !member.selected;
        update();
      };
      input.oninput = () => { member.instruction = input.value; };
    });
    const choices = solo.querySelector('[role=group]');
    function choose(kind) {
      draft.kind = kind;
      for (const button of choices.children) button.setAttribute('aria-pressed',button.dataset.solo === kind);
    }
    choose(draft.kind);
    choices.onclick = e => {
      const button = e.target.closest('[data-solo]');
      if (button) choose(button.dataset.solo);
    };
    root.oninput = () => { draft.edited = true; };
    solo.querySelector('input').oninput = e => { draft.instruction = e.target.value; };
    update();
    launch.onclick = () => {
      if (!editable(p) || !$('modal').open) return;
      const brief = draft.prompt.trim();
      function launchChild(kind, role, instruction, sample) {
        const state = sample?.endsWith('?') ? 'Needs you' : 'Ready';
        const tab = newTab(p.tab.space, kind, [[kind, role + ' review', state, esc(brief), esc(instruction)]]);
        tab.checkout = p.tab.checkout;
        const child = tab.last;
        child.parent = p;
        child.crew = {instruction, sample};
        return child;
      }
      const children = [];
      if (draft.single) children.push(launchChild(draft.kind, 'Solo', draft.instruction.trim()));
      else team.forEach(([kind, role, original, sample], i) => {
        const member = draft.members[i];
        if (!member.selected) return;
        const instruction = member.instruction.trim();
        const example = p.trail && brief === trailPrompt && instruction === original;
        children.push(launchChild(kind, role, instruction, example ? sample : null));
      });
      for (const child of children) child.crew.run = children[0].id;
      if (!runs.has(p)) runs.set(p, []);
      runs.get(p).push({brief, children});
      drafts.delete(p);
      $('modal').close();
      if (children.length === 1) return visit(children[0]);
      render(p);
      const family = $('agents').querySelector(`[data-family="${p.id}"]`);
      if (family?.getAttribute('aria-expanded') === 'false') family.click();
      $('agents').querySelector(`[data-agent="${p.id}"]`)?.scrollIntoView({block:'start'});
      revealRun(p, children[0].id);
    };
  }

  function mount(p, thread, canType) {
    const reviewing = thread.closest('article').dataset.view === 'review';
    if (p.crew) {
      thread.classList.add('crew-child');
      const sample = p.crew.sample;
      const result = document.createElement('div');
      result.className = 'crew-result';
      result.innerHTML = sample ? `<small>Sample review</small>${sample}` :
        `<small>Local simulation · No model calls</small>${canType ? 'Record a note to share it with Gents.' : 'Notes appear in the Gents summary.'}`;
      thread.querySelector('p').after(result);
      if (!reviewing) {
        const back = document.createElement('button');
        back.dataset.crewBack = p.parent.id;
        back.innerHTML = `${icon('undo')} Back to Gents`;
        back.onclick = () => {
          visit(p.parent);
          revealRun(p.parent, p.crew.run);
        };
        result.append(back);
      }
    }
    if (!runs.has(p)) return;
    for (const {brief, children} of runs.get(p)) {
      const group = children.filter(child => workers.includes(child));
      if (!group.length) continue;
      const run = document.createElement('section');
      run.className = 'crew-run';
      run.dataset.crewRun = children[0].id;
      run.innerHTML = `<div class="crew-caption">${icon('branch')} Review · ${group.length} ${group.length === 1 ? 'tab' : 'tabs'} · Simulation</div>
        <strong>${esc(brief)}</strong>`;
      for (const child of group) {
        const row = document.createElement(reviewing ? 'div' : 'button');
        row.className = 'crew-row';
        const status = flag(child);
        const summary = child.notes.at(-1) || child.crew.sample || child.crew.instruction || 'Ready for a note';
        row.innerHTML = `${mark(child)}<strong>${child.kind}</strong><span data-status="${status}">${status}</span>
          <span class="crew-summary">${esc(summary)}</span>`;
        if (!reviewing) {
          row.dataset.crewVisit = child.kind;
          row.onclick = () => visit(child);
        }
        run.append(row);
      }
      if (!reviewing) {
        const compare = document.createElement('button');
        compare.dataset.crewCompare = group.length;
        compare.innerHTML = `${icon('Studio')} ${group.length === 1 ? 'Gather review' : `Compare ${group.length} in Gather`}`;
        compare.onclick = () => gather(group);
        run.firstChild.append(compare);
      }
      thread.append(run);
    }
  }

  return {open, mount, hasDraft: p => drafts.get(p)?.edited};
}
