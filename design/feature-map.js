'use strict';
const $ = (id) => document.getElementById(id);
const escapeText = (text) =>
  String(text).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
const names = {
  A: 'Enter and organize',
  B: 'Terminal and layout',
  C: 'Agents and attention',
  D: 'Code and delivery',
  E: 'Remote and devices',
  F: 'Control and extension',
  G: 'Reliability',
  K: 'Gentrix originals',
};
const sourceName = { rex: 'Rex', herdr: 'Herdr', t3: 'T3 Code', orca: 'Orca' };
const groups = Object.entries(plan.groups);
const decisions = Object.entries(plan.decisions);
const proofs = new Set(['B04', 'B05', 'B10', 'G01', 'K08']);
const plural = (n, noun) => `${n} ${noun}${n === 1 ? '' : 's'}`;
const byGroup = new Map(groups.map(([id]) => [id, []]));
const searchable = new Map();
for (const [id, d] of decisions) {
  for (const g of d.groups) byGroup.get(g).push(id);
  searchable.set(
    id,
    [id, d.name, d.surface, d.behavior, d.choice, sourceName[d.source], d.detail].join(' ').toLowerCase(),
  );
}
for (const [id, g] of groups)
  searchable.set(id, [id, g.name, g.scope, g.surface, g.flow].join(' ').toLowerCase());
for (const [n, label] of Object.entries(plan.stages)) $('stage').add(new Option(`${n} · ${label}`, n));
const choiceNames = {
  Include: 'Adopt',
  Adapt: 'Different interaction',
  Gate: 'Conditional',
  Avoid: 'Reject this behavior',
};
let active = '',
  matches = new Map();
const link = (id) =>
  `<a class="link" href="#${id}"><code>${id}</code> ${escapeText(plan.groups[id].name)}</a>`;
function record(id, target) {
  const d = plan.decisions[id];
  const other = d.groups.filter((g) => g !== active);
  const sources = d.refs.map((url, i) => {
    const href = escapeText(url).replaceAll('"', '&quot;');
    const host = new URL(url).hostname.replace(/^www\./, '');
    return `<a href="${href}" target="_blank" rel="noopener noreferrer">${i + 1} · ${escapeText(host)} ↗</a>`;
  });
  return `<section id="${id}" class="record"><div class="row"><a class="id" href="#${id}">${id}</a><h3><a href="#${id}">${escapeText(d.name)}</a></h3><span class="badge ${d.choice}">${d.choice} · ${choiceNames[d.choice]}</span></div>
    <strong class="trail">${escapeText(d.surface)}</strong><p>${escapeText(d.behavior)}</p>
    <details class="evidence" ${id === target ? 'open' : ''}><summary>${sourceName[d.source]} · behavior and limits</summary>
    <p>${escapeText(d.detail)}</p><div class="small">${sources.join(' · ')} · <a href="../research/${d.source}.md">Full dossier</a></div></details>
    ${other.length ? `<div class="small">Also ${other.map(link).join('')}</div>` : ''}</section>`;
}
function render(target = '') {
  const group = plan.groups[active];
  const count = matches.size;
  $('browse').innerHTML =
    `<span>${plural(count, 'group')} · ${active || 'No match'}</span><span>${$('body').classList.contains('browse') ? 'Close list' : 'Browse groups'} ▾</span>`;
  let previous = '';
  $('index').innerHTML = [...matches]
    .map(([id, rows]) => {
      const heading = previous === id[0] ? '' : `<h3>${names[id[0]]}</h3>`;
      previous = id[0];
      return (
        heading +
        `<a href="#${id}" class="choice ${active === id ? 'current' : ''}" aria-current="${active === id}"><code>${id}</code><span>${escapeText(plan.groups[id].name)}</span><span class="end">${rows.length || 'K'}</span></a>`
      );
    })
    .join('');
  $('summary').textContent =
    `${plural(count, 'group')} · ${plural(new Set([...matches.values()].flat()).size, 'source decision')}`;
  if (!group) {
    $('detail').innerHTML =
      '<div class="inner"><h2>No match</h2><p>Try a broader search or remove a filter.</p><button class="btn" data-reset>Reset filters</button></div>';
    return;
  }
  const ids = matches.get(active);
  const cases = group.cases
    .map((key) => {
      const [setup, oracle] = plan.cases[key];
      return `<div class="case"><strong><code>${key}</code> · ${escapeText(setup)}</strong><p>${escapeText(oracle)}</p></div>`;
    })
    .join('');
  const original = active.startsWith('K');
  $('detail').innerHTML =
    `<div class="inner"><div class="row eyebrow"><span class="id">${active}</span> / ${names[active[0]]} / ${group.tier}</div><h2>${escapeText(group.name)}</h2><p class="lead">${escapeText(group.flow)}</p>
    <dl class="kv"><dt>Entry point</dt><dd class="accent">${escapeText(group.surface)}</dd><dt>Target stage</dt><dd>${proofs.has(active) ? '0 · feasibility → ' : ''}${group.stage} · ${plan.stages[group.stage]} <span class="sub"> / proposed</span></dd><dt>Depends on</dt><dd>${group.requires.map(link).join('') || 'Runtime foundation'}</dd></dl>
    <details><summary>Full requirement</summary><p>${escapeText(group.scope)}</p></details><details ${original ? 'open' : ''}><summary>Acceptance · ${group.cases.join(' / ')}</summary>${cases}</details>
    ${original ? '<p class="legend">Original combination for Gentrix. No one-to-one source feature. See the product and architecture designs for the surrounding workflow.</p>' : `<h3 class="count-label">${ids.length} of ${byGroup.get(active).length} related decisions</h3><p class="legend">Include adopts a capability. Adapt changes the interaction. Gate requires support or consent. Avoid rejects a behavior, not the need behind it. Stage applies to the group; platform-specific details also require platform qualification.</p>${ids.map((id) => record(id, target)).join('')}`}
    <p class="small"><a href="studio.html#/help/${active}">Open FAQ &amp; interactive demo</a> · <a href="landing.md">Landing ledger</a> · <a href="../PLAN.md">Acceptance plan</a> · <a href="../FEATURES.md">Master list</a></p></div>`;
  $('detail').scrollTop = 0;
  if (target && ids.includes(target)) $(target).scrollIntoView({ block: 'start' });
}
function filter(prefer = '', target = '') {
  const words = $('q').value.trim().toLowerCase().split(/\s+/);
  const match = (id) => words.every((w) => searchable.get(id).includes(w));
  const stage = $('stage').value,
    source = $('source').value,
    choice = $('decision').value;
  matches = new Map();
  for (const [id, g] of groups) {
    if (stage === '0' ? !proofs.has(id) : stage && g.stage !== stage) continue;
    const whole = match(id);
    if (id.startsWith('K')) {
      if (whole && !choice && (!source || source === 'gentrix')) matches.set(id, []);
      continue;
    }
    const rows = byGroup.get(id).filter((k) => {
      const d = plan.decisions[k];
      return (!source || d.source === source) && (!choice || d.choice === choice) && (whole || match(k));
    });
    if (rows.length) matches.set(id, rows);
  }
  active = matches.has(prefer) ? prefer : matches.keys().next().value || '';
  render(target);
}
function clearFilters() {
  for (const field of ['q', 'stage', 'source', 'decision']) $(field).value = '';
}
function navigate(target) {
  const parents = plan.decisions[target]?.groups;
  let g = parents ? (parents.includes(active) ? active : parents[0]) : target;
  if (!plan.groups[g]) g = 'E08';
  $('body').classList.remove('browse');
  if (!matches.has(g) || (parents && !matches.get(g).includes(target))) {
    clearFilters();
    filter(g, target);
  } else {
    active = g;
    render(target);
  }
  $('index').querySelector('.current')?.scrollIntoView({ block: 'nearest' });
}
for (const key of ['q', 'stage', 'source', 'decision'])
  $(key).oninput = () => {
    history.replaceState(null, '', location.pathname);
    $('body').classList.remove('browse');
    filter(active);
    $('index').parentElement.scrollTop = 0;
  };
$('browse').onclick = () => {
  $('body').classList.toggle('browse');
  render();
};
document.addEventListener('click', (e) => {
  if (e.target.closest('[data-reset]')) {
    clearFilters();
    filter('E08');
    return;
  }
  const a = e.target.closest('a[href^="#"]');
  if (!a) return;
  e.preventDefault();
  if (location.hash !== a.hash) history.pushState(null, '', a.hash);
  navigate(a.hash.slice(1));
});
window.onpopstate = () => navigate(location.hash.slice(1));
$('export').onclick = () => {
  const rows = [
    [
      'Group',
      'Feature',
      'Stage',
      'Dependencies',
      'Scenarios',
      'Source ID',
      'Decision',
      'Entry point',
      'Proposed behavior',
      'Source',
      'Capability',
      'Source behavior and limits',
      'References',
    ],
  ];
  for (const [id, g] of groups) {
    const common = [id, g.name, g.stage, g.requires.join(' '), g.cases.join(' ')];
    rows.push([...common, '', g.tier, g.surface, g.flow, '', '', '', '']);
    for (const key of byGroup.get(id)) {
      const d = plan.decisions[key];
      rows.push([...common, key, d.choice, d.surface, d.behavior,
        sourceName[d.source], d.name, d.detail, d.refs.join(' ')]);
    }
  }
  const csv = rows
    .map((row) => row.map((value) => '"' + value.replaceAll('"', '""') + '"').join(','))
    .join('\r\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  a.download = 'gentrix-plan.csv';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
navigate(location.hash.slice(1));
