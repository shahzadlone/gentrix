'use strict';

const deskTheme = (() => {
  const storage = 'gentrix.appearance.1';
  function preferences() {
    try { return localStorage.getItem(storage)?.split('-') || []; }
    catch { return []; }
  }
  // Keep the palette hue. Move only low-contrast UI colors towards the readable pole.
  function readable(hex, against, pole, minimum) {
    if (contrast(hex, against) >= minimum) return hex;
    const channels = hex.slice(1).match(/../g).map(c => parseInt(c, 16));
    const end = pole === '#ffffff' ? 255 : 0;
    for (let step = 1; step <= 20; step++) {
      const candidate = '#' + channels.map(c => Math.round(c + (end - c) * step / 20).toString(16).padStart(2, '0')).join('');
      if (contrast(candidate, against) >= minimum) return candidate;
    }
    return pole;
  }
  function apply(fields) {
    const tone = fields[1], custom = fields[10];
    const colors = tone === 'Custom' && /^[a-f\d]{24}$/i.test(custom) ?
      Object.fromEntries(['base','panel','accent','secondary'].map((key, i) => [key,'#' + custom.slice(i*6,i*6+6)])) : palettes[tone] || palettes.Source;
    setPalette(tone || 'Source', colors);
    return colors;
  }
  function setPalette(tone, colors) {
    const root = document.documentElement;
    const light = luminance(colors.panel) > .179;
    const ink = light ? '#000000' : '#ffffff';
    const surface = light ? '#ffffff' : '#000000';
    // A single text color must remain legible on both layers, even for a custom black-on-white pair.
    const base = tone === 'Custom' ? readable(colors.base, ink, surface, 12) : colors.base;
    const panel = tone === 'Custom' ? readable(colors.panel, ink, surface, 12) : colors.panel;
    const against = contrast(ink, panel) < contrast(ink, base) ? panel : base;
    const accent = readable(colors.accent, against, ink, 6);
    const secondary = readable(colors.secondary, against, ink, 5.5);
    root.dataset.shade = light ? 'light' : 'dark';
    root.dataset.palette = tone;
    const tokens = {base, panel, accent, secondary, 'on-accent': luminance(accent) > .179 ? '#000000' : '#ffffff'};
    for (const [name, value] of Object.entries(tokens)) root.style.setProperty('--' + name, value);
  }
  function watch(render) {
    render(preferences());
    window.addEventListener('storage', e => { if (!e.key || e.key === storage) render(preferences()); });
  }
  return {storage, preferences, apply, watch, setPalette};
})();
