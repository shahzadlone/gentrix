document.addEventListener('DOMContentLoaded', () => {
  const data = raw;
  const viewer = document.querySelector('#explore');
  const clients = viewer.querySelector('#clients');
  const graphs = viewer.querySelector('#graphs');
  const dial = viewer.querySelector('input');
  const readout = viewer.querySelector('output');
  const status = viewer.querySelector('#outcome');
  const tests = [...viewer.querySelectorAll('[data-test]')];
  const time = s => [s / 3600, (s / 60) % 60, s % 60].map(n => String(Math.floor(n)).padStart(2, '0')).join(':');
  let mode = tests[0].dataset.test, name = 'slint';
  function choose() {
    tests.forEach(b => b.setAttribute('aria-pressed', b.dataset.test === mode));
    const isolated = mode === 'isolated';
    const rows = isolated ? data[mode] : data[mode].arms;
    if (!(name in rows)) name = 'qt';
    for (const b of clients.children) {
      b.hidden = !(b.dataset.client in rows);
      b.setAttribute('aria-pressed', b.dataset.client === name);
    }
    const row = rows[name], seq = row.samples;
    const stop = isolated ? (row.end.event === 'failure' ? row.end : null) : row.failures[0];
    const limit = 3600 * ({original: 8, paint: 8.5, map: 9, isolated: 9})[mode];
    const x = sample => 640 * Math.min(sample.seconds / limit, 1);
    status.textContent = `${data.labels[name]} · ${seq.length} samples · ` + (stop ?
      `Stopped at ${time(stop.seconds)} during ${stop.phase}: ${stop.error || stop.reason}` :
      `Finished ${time(isolated ? row.end.seconds : data[mode].seconds)}`);
    status.style.color = stop ? 'var(--gold)' : 'var(--mint)';
    graphs.replaceChildren();
    dial.hidden = !seq.length;
    if (!seq.length) {
      readout.textContent = 'Stopped before the first complete sample.';
      dial.oninput = null;
      return;
    }
    dial.max = seq.length - 1;
    dial.value = dial.max;
    const action = isolated ? 'cycle_ms' : mode === 'original' ? 'key_ms' : 'park_return_ms';
    const fields = [[action, 'Action', 'ms'], ['pss_mib', 'Memory', 'MiB'], ['fds', 'Descriptors', '']];
    if (isolated) fields.push(['job', 'Job counter', '']);
    const cursors = [];
    for (const [key, label, unit] of fields) {
      const values = seq.map(s => s[key]).filter(v => v != null);
      const card = document.createElement('div');
      card.style.cssText = 'margin:14px 0;font:13px var(--mono);color:var(--soft)';
      graphs.append(card);
      if (!values.length) { card.textContent = label + ' · unavailable'; continue; }
      const peak = Math.max(...values);
      card.textContent = `${label} · peak ${peak} ${unit}`;
      let drawing = false, path = '';
      for (const point of seq) {
        if (point[key] == null) { drawing = false; continue; }
        path += `${drawing ? 'L' : 'M'}${x(point).toFixed(2)},${(64 - 59 * point[key] / (peak || 1)).toFixed(2)}`;
        drawing = true;
      }
      card.insertAdjacentHTML('beforeend', `<svg width="100%" height="68" viewBox="0 0 640 68" preserveAspectRatio="none" aria-hidden="true">
        <path stroke="var(--rule)" d="M0 64H640M160 0V64M320 0V64M480 0V64"/>
        <path stroke="var(--mint)" stroke-width="1.75" fill="none" vector-effect="non-scaling-stroke" d="${path}"/>
        ${stop ? `<path stroke="var(--gold)" stroke-width="3" d="M${x(stop)} 0V64"/>` : ''}
        <path stroke="currentColor" d="M0 0V64"/></svg>`);
      cursors.push(card.lastElementChild.lastElementChild);
    }
    dial.oninput = () => {
      const sample = seq[+dial.value];
      cursors.forEach(cursor => cursor.setAttribute('transform', `translate(${x(sample)},0)`));
      const reading = fields.map(([k, label, unit]) => `${label} ${sample[k] == null ? 'unavailable' : sample[k] + ' ' + unit}`);
      readout.textContent = [time(sample.seconds), ...reading].join(' · ');
      dial.setAttribute('aria-valuetext', readout.textContent);
    };
    dial.oninput();
  }
  for (const [id, label] of Object.entries(data.labels)) {
    const b = document.createElement('button');
    b.dataset.client = id;
    b.textContent = label;
    b.onclick = () => { name = id; choose(); };
    clients.append(b);
  }
  tests.forEach(b => b.onclick = () => { mode = b.dataset.test; choose(); });
  choose();
});
