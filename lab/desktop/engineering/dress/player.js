(() => {
  const root = document.querySelector('[data-room]');
  const slides = [...root.querySelectorAll('figure')];
  const clients = [...root.querySelectorAll('[data-client], [data-together]')];
  const shots = root.querySelector('.shots');
  const scenes = [...root.querySelectorAll('[data-scene]')];
  const slider = root.querySelector('input');
  const play = root.querySelector('[data-run]');
  const caption = root.querySelector('output');
  const stop = () => {
    clearTimeout(timer);
    timer = undefined;
    play.textContent = 'Play the sequence';
  };
  let client = 0, scene = 0, timer;
  function show() {
    clients.forEach((b, i) => b.setAttribute('aria-pressed', i === client));
    scenes.forEach(b => b.setAttribute('aria-pressed', +b.dataset.scene === scene));
    const together = clients[client].hasAttribute('data-together');
    shots.classList.toggle('together', together);
    slides.forEach((f, i) => f.hidden = together ? i % 14 !== scene : i !== client * 14 + scene);
    slider.value = scene;
    const label = ['Workspace', 'Dock left', 'Dock right'][scene] ??
      (scene === 13 ? 'Recovered' : `Park ${(scene - 2) * 10}%`);
    slider.setAttribute('aria-valuetext', label);
    caption.value = label;
  }
  function step() {
    show();
    if (scene === 13) return stop();
    timer = setTimeout(() => { scene++; step(); }, scene < 3 || scene === 12 ? 850 : 150);
  }
  clients.forEach((button, i) => button.onclick = () => { stop(); client = i; show(); });
  scenes.forEach(button => button.onclick = () => { stop(); scene = +button.dataset.scene; show(); });
  slider.oninput = () => { stop(); scene = +slider.value; show(); };
  play.onclick = () => {
    if (timer) return stop();
    if (scene === 13) scene = 0;
    play.textContent = 'Pause';
    step();
  };
  root.addEventListener('click', e => { if (e.target.closest('figure')) stop(); });
  document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
  show();
})();
