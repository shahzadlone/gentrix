
{
  let display = 'gpu', round = 1, path = 0, clock, tracks;
  const time = $('#time'), play = $('#play');
  function draw(ms) {
    time.value = ms;
    $('#clock').textContent = `${ms} ms`;
    let released = 0;
    for (const {s, lane, guide, left, page} of tracks) {
      const i = s.issued.findLastIndex(t => t <= ms);
      guide.style.left = (s.targets[i] ?? s.start) / 11 + '%';
      const held = ms < s.duration_ms;
      if (!held) released++;
      const row = (!held && s.after.findLast(a => a[0] <= ms - s.duration_ms)) || s.samples.findLast(a => a[0] <= ms);
      const seam = row ? row[1] : s.start, width = row ? row[2] : s.start;
      lane.classList.toggle('missing', seam === null);
      if (seam !== null) left.style.width = seam / 11 + '%';
      page.hidden = width === null;
      if (!page.hidden) page.style.left = width / 11 + '%';
      lane.lastChild.textContent = `${seam ?? '—'} / ${width ?? '—'}`;
    }
    $('#stage').textContent = !released ? 'Dragging' : released === tracks.length ? 'Released' : 'Releasing';
  }
  function pause() {
    cancelAnimationFrame(clock);
    clock = null;
    play.textContent = 'Play · ⅛×';
  }
  function load() {
    pause();
    const active = raw.runs.filter(r => r.round === round && r.backend === display);
    $('#tracks').replaceChildren();
    tracks = Object.keys(raw.names).map(mode => {
      const s = active.find(r => r.mode === mode).sweeps[path];
      const lane = $('#track').content.firstElementChild.cloneNode(true);
      lane.firstChild.textContent = raw.names[mode];
      $('#tracks').append(lane);
      return {s, lane, guide:lane.querySelector('.guide'), left:lane.querySelector('.left'), page:lane.querySelector('.page-marker')};
    });
    time.max = Math.ceil(Math.max(...tracks.map(({s}) => s.duration_ms + s.after.at(-1)[0])));
    const {start,goal} = tracks[0].s;
    $('#run-label').textContent = `${start} → ${goal} px`;
    draw(202);
  }
  function choices(selector, change) {
    const buttons = all(`#player .${selector} button`);
    buttons.forEach((b,i) => {
      b.setAttribute('aria-pressed',i === 0);
      b.onclick = () => {
        buttons.forEach(btn => btn.setAttribute('aria-pressed',b === btn));
        change(i);
        load();
      };
    });
  }
  choices('rounds', i => round = i + 1);
  choices('gestures', i => path = i);
  const screens = all('#motion .toggle button');
  const playerViews = all('#player .view button');
  screens.forEach((button, i) => {
    button.addEventListener('click', () => {
      if (display !== button.dataset.display) playerViews[i].click();
    });
  });
  choices('view', i => {
    display = screens[i].dataset.display;
    if (screens[i].getAttribute('aria-pressed') !== 'true') screens[i].click();
  });
  time.oninput = () => {pause();draw(+time.value)};
  $('#drop').onclick = () => {pause();draw(Math.ceil(Math.max(...tracks.map(({s}) => s.duration_ms))))};
  play.onclick = () => {
    if (clock) return pause();
    const from = time.value === time.max ? 0 : +time.value;
    const start = performance.now();
    play.textContent = 'Pause';
    function tick(now) {
      const t = Math.min(+time.max, Math.max(from, Math.round(from + (now - start)/8)));
      draw(t);
      if (t === +time.max) pause(); else clock = requestAnimationFrame(tick);
    }
    clock = requestAnimationFrame(tick);
  };
  load();
}
