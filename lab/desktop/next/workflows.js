// The slider indexes recorded events. No interpolated samples or live commands.
for (const panel of all('.trace-card')) {
  const mode = panel.dataset.trace;
  const range = panel.querySelector('input');
  const [prev, next] = panel.querySelectorAll('button');
  const choice = panel.querySelector('select');
  const states = panel.querySelectorAll('dd');
  const bar = panel.querySelector('.trace-bar');
  const format = value => value.toLocaleString('en-US');
  function show(index) {
    let count, text, values, ratio;
    const client = choice.value;
    if (mode === 'inspect') {
      const data = raw.inspect.gpu.find(run => run.client === client).trace;
      count = data.length;
      const event = data[index];
      text = `${event.pane} · ${event.action} → ${event.status}`;
      values = [event.current || 'Unavailable', event.pin || 'Nothing pinned', `${event.messages} delivered · ${event.ms} ms`];
      ratio = (index + 1) / count;
    } else if (mode === 'mixed') {
      const drag = raw.mixed.find(run => run.client === client && run.round === 1 && run.backend === 'gpu').load.drag;
      count = drag.issued.length;
      const t = drag.issued[index];
      const targets = drag.samples.filter(([ms]) => ms >= t && ms < (drag.issued[index + 1] ?? Infinity));
      const [time, seen] = targets.at(-1) || [];
      text = `Move ${index + 1} · ${t} ms after press`;
      values = [`${555 + index * 5} px`, seen == null ? 'No clean seam' : `${seen} px`, time == null ? 'No sample' : `${time} ms`];
      ratio = seen == null ? null : seen / 1100;
    } else {
      const data = raw.remote.gpu.clients[client].transfer;
      const blocks = data.blocks;
      count = blocks.length;
      const event = blocks[index];
      const kept = event.offset + (event.status === 'verified' ? event.bytes : 0);
      text = `Block at byte ${format(event.offset)} · ${event.status}`;
      values = [`${format(event.bytes)} B`, `${format(kept)} B`, ['interrupted', 'corrupt'].includes(event.status) ? 'Discard, keep offset' : index === count - 1 ? 'Digest matched · published' : 'Retain, continue'];
      ratio = kept / data.published_bytes;
    }
    range.max = count - 1;
    range.value = index;
    range.setAttribute('aria-valuetext', `${index + 1} of ${count}. ${text}`);
    prev.disabled = index === 0;
    next.disabled = index === count - 1;
    panel.querySelector('output').textContent = text;
    states.forEach((el, i) => { el.textContent = values[i] });
    bar.style.setProperty('--amount', `${100 * (ratio ?? 0)}%`);
    bar.classList.toggle('absent', ratio === null);
  }
  range.oninput = choice.onchange = () => show(+range.value);
  prev.onclick = () => show(+range.value - 1);
  next.onclick = () => show(+range.value + 1);
  show(+range.value);
}
