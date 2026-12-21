const $ = (q) => document.querySelector(q);
const all = (q) => Array.from(document.querySelectorAll(q));
const raw = JSON.parse($('#evidence').textContent);
const links = all('nav a');
const sections = links.map((a) => $(a.hash));
function reading() {
  const doc = document.documentElement;
  const remaining = doc.scrollHeight - innerHeight;
  $('.progress').style.width = (100 * scrollY) / Math.max(remaining, 1) + '%';
  let current = Math.max(
    0,
    sections.findLastIndex((el) => el.getBoundingClientRect().top < 158),
  );
  if (scrollY >= remaining - 2) current = links.length - 1;
  if (links[current].hasAttribute('aria-current')) return;
  links.forEach((a) => a.removeAttribute('aria-current'));
  links[current].setAttribute('aria-current', 'location');
  if (matchMedia('(max-width:1000px)').matches) $('nav').scrollLeft = links[current].offsetLeft - 12;
}
window.addEventListener('scroll', reading, { passive: true });
reading();
$('.print').onclick = () => window.print();
for (const button of all('[data-download]')) {
  button.onclick = () => {
    const key = button.dataset.download,
      csv = key === 'baseline';
    const text = csv ? raw.baseline : JSON.stringify(key === 'all' ? raw : raw[key], null, 2);
    const file = new Blob([text], { type: csv ? 'text/csv' : 'application/json' });
    const link = document.createElement('a');
    link.download = 'gentrix-' + key + (csv ? '.csv' : '.json');
    link.href = URL.createObjectURL(file);
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  };
}
const modal = $('dialog');
for (const button of all('figure button')) {
  button.onclick = () => {
    const img = button.querySelector('img');
    $('dialog img').src = img.src;
    $('dialog img').alt = img.alt;
    $('#caption').textContent = img.alt;
    modal.showModal();
  };
}
modal.onclick = (e) => {
  if (e.target === modal || e.target.closest('button')) modal.close();
};
for (const group of all('.toggle')) {
  const buttons = [...group.querySelectorAll('button')];
  for (const btn of buttons)
    btn.onclick = () => {
      buttons.forEach((b) => {
        b.setAttribute('aria-pressed', b === btn);
        document.getElementById(b.getAttribute('aria-controls')).hidden = b !== btn;
      });
      if (group.closest('#motion')) replay(btn.dataset.display);
    };
}
let frame;
function replay(display) {
  cancelAnimationFrame(frame);
  const slider = $('#scrub');
  if (!slider) return;
  const play = $('#play');
  const order = Object.keys(raw.names);
  const tracks = raw.motion[display]
    .filter((run) => run.round === 1)
    .sort((a, b) => order.indexOf(a.client) - order.indexOf(b.client));
  const end = Math.ceil(Math.max(...tracks.map((run) => run.sweeps[0].duration_ms)));
  slider.max = end;
  const lanes = $('#lanes');
  lanes.replaceChildren();
  const rows = tracks.map((run) => {
    const lane = $('#lane').content.firstElementChild.cloneNode(true);
    lane.firstChild.textContent = raw.names[run.client];
    lanes.append(lane);
    return {
      sweep: run.sweeps[0],
      lane,
      left: lane.querySelector('.left'),
      guide: lane.querySelector('.guide'),
    };
  });
  function draw(t) {
    slider.value = t;
    $('#stamp').textContent = t + ' ms';
    for (const { sweep: s, lane, left, guide } of rows) {
      const index = s.issued.findLastIndex((value) => value <= t);
      const wanted = s.targets[index] ?? s.start;
      const sample = s.samples.findLast(([when]) => when <= t);
      const width = sample ? sample[1] : s.start;
      lane.classList.toggle('missing', width === null);
      if (width !== null) left.style.width = width / 11 + '%';
      guide.style.left = wanted / 11 + '%';
      lane.lastChild.textContent = width === null ? 'No seam' : width + ' px';
    }
  }
  function stop() {
    cancelAnimationFrame(frame);
    frame = null;
    play.textContent = 'Play · ⅛×';
  }
  stop();
  draw(Math.round(end / 2));
  slider.oninput = () => {
    stop();
    draw(+slider.value);
  };
  play.onclick = () => {
    if (frame) {
      stop();
      return;
    }
    const from = +slider.value >= end ? 0 : +slider.value;
    const start = performance.now();
    play.textContent = 'Pause';
    function step(now) {
      const t = Math.min(end, Math.max(from, Math.round(from + (now - start) / 8)));
      draw(t);
      if (t === end) stop();
      else frame = requestAnimationFrame(step);
    }
    frame = requestAnimationFrame(step);
  };
}
replay('gpu');
