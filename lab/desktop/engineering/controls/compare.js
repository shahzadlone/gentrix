
(() => {
  const lab = raw.controls, scene = $('#native-explorer');
  const selected = key => scene.querySelector(`[data-${key}][aria-pressed=true]`);
  function refresh() {
    const client = selected('client').dataset.client, step = selected('step').dataset.step;
    const file = lab.images[client][step], img = scene.querySelector('figure img');
    const title = selected('client').textContent + ' · ' + selected('step').textContent;
    img.src = $(`[data-shot="${file}"]`).dataset.src;
    img.alt = title;
    img.parentNode.setAttribute('aria-label', 'Enlarge: ' + title);
    const row = lab.forward[client];
    scene.querySelector('figcaption').textContent = title + ' — ' + ({
      start: 'Source theme, nested agents, equal panes. The two bright marks below are measurement targets.',
      inbox: `The Inbox groups requests instead of nesting them. ${row.changes.inbox.toLocaleString()} sidebar pixels changed.`,
      wide: 'Iris theme. Terminal grows from half to roughly two thirds. Look for the split icon above it.',
      park: 'The tab leaves the workspace. The shelf identifies both panes and offers Recover.',
      return: `After recovery, ${row.changes.return} pane pixels differ at the contrast threshold from the wide view. The two images can look identical.`
    })[step];
    const rate = Number(selected('hz').dataset.hz), trace = row.bursts.find(b => b.rate === rate);
    const ticks = $('#sample-frames');
    ticks.replaceChildren();
    for (let n=1;n<=15;n++) {
      const sample = trace.seen.find(([i])=>i===n);
      const tick = document.createElement('span');
      tick.textContent = sample ? n : '–';
      tick.classList.toggle('skipped', !sample);
      tick.title = 'Offer '+n+' at '+trace.sent[n-1]+' ms · '+(sample ? 'seen at '+sample[1]+' ms' : 'not seen separately');
      ticks.append(tick);
    }
    $('#sample-label').textContent = `${raw.names[client]} · ${trace.seen.length}/15 positions seen · last at ${trace.seen.at(-1)[1].toFixed(1)} ms`;
  }
  for (const btn of scene.querySelectorAll('.switch button')) btn.onclick=()=>{
    for(const b of btn.parentElement.children) b.setAttribute('aria-pressed', b===btn);
    refresh();
  };
  refresh();
  const filters = all('#criteria input');
  function filter() {
    const required = filters.filter(b => b.checked).map(b=>b.value);
    const result = Object.keys(raw.gates).filter(n => required.every(g=>raw.gates[n][g]));
    $('#survivors').textContent = result.length ? `${result.length} match · `+result.map(n=>raw.names[n]).join(' · ') : 'No profile meets every selected condition.';
    for (const row of all('#comparison tbody tr')) row.hidden = !result.some(n=>raw.names[n]===row.cells[0].textContent);
  }
  filters.forEach(b=>b.onchange=filter);
  $('#show-all').onclick=()=>{filters.forEach(b=>b.checked=false);filter();};
  $('#shortlist').onclick=()=>{filters.forEach(b=>b.checked=b.defaultChecked);filter();};
  filter();
})();
