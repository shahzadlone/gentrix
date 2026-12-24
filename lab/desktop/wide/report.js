// Filters and imports never load remote content. Measurements are embedded or user-selected.
const choices = all('[data-candidate]');
function choose(id) {
  const owner = raw.platforms.find(p => p.id === id);
  if (!owner) return;
  for (const button of choices) button.setAttribute('aria-pressed', String(button.dataset.candidate === id));
  for (const view of all('[data-card]')) view.hidden = view.dataset.card !== id;
}
for (const button of choices) button.onclick = () => choose(button.dataset.candidate);
const candidates = raw.platforms.filter(p => raw.gpu[p.id]);
const resident = $('#resident-body');
function showSamples(records, source) {
  const rows = records.filter(r => r.event === 'sample' || !r.event);
  const failures = records.filter(r => r.event === 'failure');
  const complete = records.some(r => r.event === 'finish');
  if (!rows.length || rows.some(r => !candidates.some(p=>p.id===r.client) ||
      ![r.key_ms,r.seconds,r.cpu_seconds,r.epoch,r.fds].every(Number.isFinite) ||
      !(r.pss_mib === null || Number.isFinite(r.pss_mib)))) throw new Error('Invalid resident observations');
  const frag = document.createDocumentFragment();
  let span = 0;
  for (const app of candidates) {
    const series = rows.filter(r=>r.client === app.id);
    const first = series.at(0), last = series.at(-1);
    const tr = document.createElement('tr');
    const failed = failures.find(f=>f.client === app.id);
    const field = value => {const td = document.createElement('td');td.textContent=value;tr.append(td)};
    field(app.name);field(failed ? `${series.length} · failed` : series.length);
    if (first) {
      const time = last.seconds-first.seconds;
      span = Math.max(time,span);
      field(`${first.pss_mib ?? '—'} → ${last.pss_mib ?? '—'}`);
      field(`${first.fds} → ${last.fds}`);
      field(time>0 ? ((last.cpu_seconds-first.cpu_seconds)*100/time).toFixed(2) : '—');
      field(Math.max(...series.map(r=>r.key_ms)).toFixed(1));
    } else {for(let i=0;i<4;i++)field('—')}
    frag.append(tr);
  }
  resident.replaceChildren(frag);
  $('#soak-state').textContent=`${source} · ${rows.length} samples · longest span ${(span/60).toFixed(1)} min · ${complete?'ended':'partial'} · ${failures.length} recorded errors`;
}
function original(){showSamples(raw.resident,'Published sample');$('#log-file').value=''}
$('#restore-log').onclick=original;
$('#log-file').onchange=async e=>{
  const file=e.target.files[0];if(!file)return;
  try {
    if (file.size>8*1024*1024) throw new Error('File is too large');
    const lines=(await file.text()).trim().split(/\r?\n/).map(s=>JSON.parse(s));
    if(lines[0].event !== 'start')throw new Error('Missing run header');
    showSamples(lines,'Local run');
  } catch {$('#soak-state').textContent='Could not load. Choose a complete samples.jsonl file under 8 MiB. The table has not changed.'}
};
original();
