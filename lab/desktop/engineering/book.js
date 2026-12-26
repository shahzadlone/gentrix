(() => {
  const gallery = document.querySelector('[data-gallery]');
  if (gallery) {
    const slides = [...gallery.querySelectorAll('figure')];
    const choices = [...gallery.querySelectorAll('[data-index]')];
    const caption = gallery.querySelector('output');
    const button = gallery.querySelector('[data-play]');
    const dial = gallery.querySelector('input');
    let timer, next;
    function stop() {
      clearTimeout(timer);
      button.textContent = 'Play park + return';
      timer = undefined;
    }
    function show(index) {
      for (const [i, slide] of slides.entries()) slide.hidden = index !== i;
      for (const b of choices) b.setAttribute('aria-pressed', Number(b.dataset.index) === index);
      caption.value = index < 21 ? (index === 0 ? 'Before park' : (index <= 10 ? `Park ${index} / 10` : `Recover ${index - 10} / 10`)) : 'Still frame';
      dial.value = Math.min(20,index);
      dial.setAttribute('aria-valuetext',caption.value);
    }
    function step() {
      show(next++);
      if (next <= 20) timer = setTimeout(step, 115);
      else stop();
    }
    for (const b of choices) b.onclick = () => { stop(); show(Number(b.dataset.index)); };
    dial.oninput = () => { stop(); show(Number(dial.value)); };
    button.onclick = () => {
      if (timer) return stop();
      button.textContent = 'Pause';
      next = +dial.value === 20 ? 0 : +dial.value;
      step();
    };
    gallery.querySelectorAll('figure button').forEach(b => b.addEventListener('click', stop));
    document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
    show(0);
  }
  for (const strip of document.querySelectorAll('[data-picker]')) {
    const buttons = [...strip.querySelectorAll('[data-page]')];
    for (const b of buttons) b.onclick = () => {
      for (const btn of buttons) {
        btn.setAttribute('aria-pressed',btn === b);
        document.getElementById(btn.dataset.page).hidden = btn !== b;
      }
    };
  }
})();
