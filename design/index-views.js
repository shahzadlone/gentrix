'use strict';

function createIndexes({ hosts, workers, icon, mark, flag, source, hostOf, map, dialog, visit, gather }) {
  const tabsNav = document.getElementById('tabs');
  const projectsNav = document.querySelector('#projects nav');
  const modal = document.getElementById('modal');
  const count = (n, noun) => `${n} ${noun}${n === 1 ? '' : 's'}`;
  const waiting = p => flag(p) === 'Needs you';
  const online = p => hostOf(p).online;
  const project = space => space.project || 'No project';
  const folder = '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M3 7V5q0-1 1-1h6l3 3h7q1 0 1 1v10q0 2-2 2H5q-2 0-2-2zM3 10h18"/></svg>';
  let active;

  function moveFocus(e, buttons) {
    const i = buttons.indexOf(e.target);
    if (i < 0 || e.altKey || e.ctrlKey || e.metaKey) return;
    const keys = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: buttons.length - 1 };
    if (e.currentTarget !== tabsNav) {
      keys.ArrowUp = i - 1;
      keys.ArrowDown = i + 1;
    }
    const next = keys[e.key];
    if (next === undefined) return;
    e.preventDefault();
    buttons[(next + buttons.length) % buttons.length].focus();
  }

  function hidePreview() {
    tabsNav.querySelector('#tabPreview')?.remove();
  }

  function showPreview(button, tab) {
    hidePreview();
    const box = button.getBoundingClientRect();
    const tip = document.createElement('div');
    tip.id = 'tabPreview';
    tip.setAttribute('aria-hidden', 'true');
    tip.innerHTML = `${map(tab.last)}<div><strong>${tab.name}</strong>${tab.panes.map(p =>
      `<small class="${p === tab.last ? 'tab-home' : ''}">${mark(p)}${p.name}${waiting(p) ? '<span>Needs you</span>' : ''}</small>`
    ).join('')}</div>`;
    tabsNav.append(tip);
    tip.style.left = `${Math.max(8, Math.min(box.left, innerWidth - tip.offsetWidth - 8))}px`;
    tip.style.top = `${Math.max(8, Math.min(box.bottom + 6, innerHeight - tip.offsetHeight - 8))}px`;
  }

  function renderTabs(style) {
    const tabs = active.tab.space.tabs;
    tabsNav.innerHTML = tabs.map(tab => {
      const pending = tab.panes.filter(waiting).length;
      const size = count(tab.panes.length, 'pane');
      const preview = style === 'compact' ? '' : map(tab.last);
      const caption = style === 'gallery' ? `<small>${tab.panes.map(mark).join('')}${size}</small>` : '';
      const names = tab.panes.map(p => p === tab.last ? `Resume ${p.name}` : p.name).join(' · ');
      return `<button class="space-tab" data-style="${style}" data-open="${tab.last.id}" aria-current="${tab === active.tab}"
          aria-label="${tab.name} · ${size} · ${names}${pending ? ` · Needs you ${pending}` : ''}">
        ${preview}<span><strong>${tab.name}</strong>${caption}</span>${pending ? `<b class="index-pending">${pending}</b>` : ''}
      </button>`;
    }).join('');
    const buttons = [...tabsNav.children];
    buttons[tabs.indexOf(active.tab)].scrollIntoView({ block: 'nearest', inline: 'nearest' });
    if (style !== 'compact') return;
    buttons.forEach((button, i) => {
      button.onpointermove = e => {
        if (e.pointerType !== 'touch' && !tabsNav.querySelector('#tabPreview')) showPreview(button, tabs[i]);
      };
      button.onpointerleave = button.onblur = hidePreview;
      button.onfocus = () => { if (button.matches(':focus-visible')) showPreview(button, tabs[i]); };
    });
  }
  tabsNav.addEventListener('keydown', e => {
    if (!e.target.matches('.space-tab')) return;
    if (e.key === 'Escape') hidePreview();
    else moveFocus(e, [...tabsNav.querySelectorAll('.space-tab')]);
  });

  // Group originals only. A pane visible in Focus or Gather still has one home.
  function groups() {
    const spaces = hosts.flatMap(host => host.spaces);
    const byProject = Map.groupBy(spaces, project);
    const agents = Map.groupBy(workers, p => project(p.tab.space));
    return [...byProject].map(([name, homes]) => ({ name, homes, agents: agents.get(name) || [] }))
      .sort((a, b) => Number(a.name === 'No project') - Number(b.name === 'No project'));
  }

  function groupLabel({ name, homes, agents }) {
    const pending = agents.filter(waiting).length;
    const machines = new Set(homes.map(space => space.host)).size;
    return `<span><strong>${name}</strong><small>${count(machines, 'machine')} · ${count(agents.length, 'agent')}</small></span>
      ${pending ? `<b class="index-pending" aria-label="Needs you ${pending}">${pending}</b>` : ''}`;
  }

  function gatherButton(agents) {
    return agents.length ? `<button data-index-gather title="Gather online agents in a read-only view">${icon('tiles')}Gather ${count(agents.length, 'agent')}</button>` : '';
  }

  const expanded = new Set();
  function renderProjects(both) {
    const list = groups();
    projectsNav.innerHTML = (both ? `<button data-index-browse>${folder}Browse projects${icon('arrow')}</button>` : '') + list.map((group, i) => {
      const open = expanded.has(group.name);
      return `<button data-index-group="${i}" aria-expanded="${open}" aria-controls="projectHomes${i}">
          ${icon('arrow')}${groupLabel(group)}</button>
        <div id="projectHomes${i}" class="index-homes" ${open ? '' : 'hidden'}>
          ${group.homes.map(space => `<button data-open="${space.last.last.id}" aria-current="${space === active.tab.space}" ${space.host.online ? '' : 'disabled'}>
            <span>${space.host.name} / ${space.name}<small>${space.branch}${space.host.online ? '' : ' · Offline'}</small></span>${icon('arrow')}</button>`).join('')}
          ${gatherButton(group.agents.filter(online))}
        </div>`;
    }).join('');
    projectsNav.onclick = e => {
      const button = e.target.closest('button');
      if (!button) return;
      if (button.hasAttribute('data-index-browse')) return openProjects();
      if (button.hasAttribute('data-index-group')) {
        const { name } = list[button.dataset.indexGroup];
        const open = !expanded.has(name);
        if (open) expanded.add(name); else expanded.delete(name);
        button.setAttribute('aria-expanded', open);
        button.nextElementSibling.hidden = !open;
      }
      if (button.hasAttribute('data-index-gather')) {
        const toggle = button.parentElement.previousElementSibling;
        gather(list[toggle.dataset.indexGroup].agents.filter(online));
      }
    };
  }

  function paneRow(p) {
    const state = flag(p);
    return `<button data-open="${p.id}" aria-current="${p === active}" ${online(p) ? '' : 'disabled'}
        aria-label="${p.name} · ${p.kind} · ${source(p)} · ${p.tab.space.branch}${state ? ` · ${state}` : ''}">
      ${mark(p)}<span>${p.name}<small>${p.kind}</small></span><small class="index-state" data-status="${state}">${state}</small>${icon('arrow')}
    </button>`;
  }

  function checkout(space, rows) {
    const host = space.host;
    return `<section class="index-checkout">
      <div class="index-route"><strong>${host.name}</strong>${icon('arrow')}${space.name}
        <code>${space.branch}</code><small>${!host.online ? 'Offline' : host.local ? 'Local' : 'Remote'}</small></div>
      ${[...Map.groupBy(rows, p => p.tab)].map(([tab, panes]) => `<div class="index-tab">
        <div>${map(tab.last)}${tab.name}</div><div>${panes.map(paneRow).join('')}</div>
      </div>`).join('')}
    </section>`;
  }

  function openProjects() {
    hidePreview();
    const list = groups();
    let selected = project(active.tab.space);
    let needsOnly = false;
    dialog('Projects', `<div id="projectExplorer">
      <div class="index-tools">
        <label><svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg>
          <input id="projectSearch" type="search" aria-label="Search projects, machines, checkouts and panes" placeholder="Project, machine, checkout or pane…" autocomplete="off" autofocus>
        </label>
        <button id="projectNeeds" aria-pressed="false">Needs you ${workers.filter(waiting).length}</button>
      </div>
      <div id="projectSummary" role="status"></div>
      <div id="projectResults"><nav id="projectList" aria-label="Matching projects"></nav>
        <div id="projectDetail"></div></div>
    </div>`);
    const root = document.getElementById('projectExplorer');
    const search = document.getElementById('projectSearch');
    const filter = document.getElementById('projectNeeds');
    const nav = document.getElementById('projectList');
    const detail = document.getElementById('projectDetail');
    const summary = document.getElementById('projectSummary');

    function show(group) {
      selected = group.name;
      for (const button of nav.children) button.setAttribute('aria-pressed', button.dataset.indexProject === selected);
      const live = group.agents.filter(online);
      const statuses = Map.groupBy(group.agents, flag);
      detail.innerHTML = `<div class="index-title"><h3>${selected}</h3>${gatherButton(live)}</div>
        <div class="index-totals">${count(group.rows.length, 'pane')}
          ${[...statuses].map(([state, items]) => `<span data-status="${state}">${state} ${items.length}</span>`).join('')}
        </div>
        ${[...Map.groupBy(group.rows, p => p.tab.space)].map(([space, rows]) => checkout(space, rows)).join('')}`;
      detail.scrollTop = 0;
      detail.onclick = e => {
        const button = e.target.closest('button[data-open], button[data-index-gather]');
        if (!button) return;
        e.stopPropagation();
        modal.close();
        if (button.hasAttribute('data-index-gather')) gather(live);
        else visit(group.rows.find(p => p.id === Number(button.dataset.open)));
      };
    }

    function paint() {
      const query = search.value.toLowerCase().trim();
      const terms = query.split(/\s+/);
      const results = [];
      let total = 0;
      for (const group of list) {
        const rows = [];
        for (const space of group.homes) for (const tab of space.tabs) for (const p of tab.panes) {
          if (needsOnly && !waiting(p)) continue;
          if (query) {
            const text = `${group.name} ${source(p)} ${space.branch} ${p.kind} ${p.name} ${flag(p)}`.toLowerCase();
            if (!terms.every(term => text.includes(term))) continue;
          }
          rows.push(p);
        }
        if (!rows.length) continue;
        total += rows.length;
        results.push({ name: group.name, rows, agents: rows.filter(p => p.state), homes: [...new Set(rows.map(p => p.tab.space))] });
      }
      filter.setAttribute('aria-pressed', needsOnly);
      summary.textContent = `${count(results.length, 'group')} · ${count(total, 'pane')}${query || needsOnly ? ' matching' : ''}`;
      nav.hidden = !results.length;
      nav.innerHTML = results.map(group => `<button data-index-project="${group.name}" aria-controls="projectDetail">${folder}${groupLabel(group)}</button>`).join('');
      if (!results.length) {
        detail.innerHTML = '<div class="index-empty">No matching panes.<button>Clear filters</button></div>';
        detail.onclick = null;
        detail.querySelector('button').onclick = () => {
          search.value = '';
          needsOnly = false;
          paint();
          search.focus();
        };
        return;
      }
      nav.onclick = e => {
        const button = e.target.closest('button');
        if (button) show(results.find(group => group.name === button.dataset.indexProject));
      };
      show(results.find(group => group.name === selected) || results[0]);
      nav.querySelector('[aria-pressed=true]').scrollIntoView({ block: 'nearest', inline: 'nearest' });
    }
    search.oninput = paint;
    search.onkeydown = e => {
      if (e.key === 'Escape' && search.value) {
        e.preventDefault();
        search.value = '';
        paint();
      } else if (e.key === 'ArrowDown' || e.key === 'Enter') {
        e.preventDefault();
        detail.querySelector('[data-open]:enabled, .index-empty button')?.focus();
      }
    };
    filter.onclick = () => { needsOnly = !needsOnly; paint(); };
    nav.onkeydown = e => moveFocus(e, [...nav.children]);
    root.onkeydown = e => {
      if (e.key === '/' && e.target !== search) {
        e.preventDefault();
        search.focus();
      }
    };
    paint();
  }

  document.getElementById('browseProjects').onclick = openProjects;
  return {
    openProjects,
    render(state) {
      active = state.active;
      if (!state.focus) renderTabs(state.tabs);
      if (state.projects === 'sidebar' || state.projects === 'both') renderProjects(state.projects === 'both');
    },
  };
}
