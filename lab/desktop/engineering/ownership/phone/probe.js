// Shared by the live guest and the offline exercise. Never include typed data in a result.
function observeEditor(input, surface, cover, resume, update) {
  let generation = 0;
  const samples = [];
  const stats = {inputs: 0, compositions: 0, hides: 0, frames: samples};
  input.addEventListener('compositionstart', () => { stats.compositions++; });
  input.addEventListener('input', () => {
    const start = performance.now(), version = generation;
    stats.inputs++;
    requestAnimationFrame(() => requestAnimationFrame(() => {
      if (version !== generation || document.hidden) return;
      if (samples.length === 64) samples.shift();
      samples.push(Math.round(performance.now() - start));
      update(stats);
    }));
  });
  function hide() {
    if (!cover.hidden || !input.value || input.closest('[hidden]')) return;
    generation++;
    stats.hides++;
    input.blur();
    surface.hidden = true;
    cover.hidden = false;
    update(stats);
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden) hide(); });
  window.addEventListener('blur', hide);
  window.addEventListener('pagehide', hide);
  resume.addEventListener('click', () => {
    surface.hidden = false;
    cover.hidden = true;
    input.focus();
  });
  return {stats, hide, clear() {
    generation++;
    surface.hidden = false;
    cover.hidden = true;
    input.value = '';
    stats.inputs = stats.hides = stats.compositions = samples.length = 0;
    update(stats);
  }};
}
