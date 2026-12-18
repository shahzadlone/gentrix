// The design lab shares the workspace, not its task state. Only appearance goes in the URL.
const appearance = (() => {
  const root = document.documentElement;
  const byId = (id) => document.getElementById(id);
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const directions = {
    Prism: ['Iris', 'Floating panes, soft light and a conversational thread.'],
    Grid: ['Signal', 'Terminal first, tight rows and squared, numbered splits.'],
    Folio: ['Clay', 'A reading desk with serif headings, wide margins and fine rules.'],
  };
  const tabs = ['Workspace', 'Logos', 'Themes', 'Background', 'Panels'];
  const motions = ['Expressive', 'Subtle', 'Still'];
  const fields = ['design', 'theme', 'motion', 'finish', 'density', 'leading', 'mark'];
  const defaults = ['Prism', 'Source', 'Expressive', 'Outline', 'Roomy', 'Work', 'Weave'];
  const markFile = name => name === 'Weave' ? 'marks/weave.svg' : name.toLowerCase() + '.svg';
  const allowed = [Object.keys(directions), [...Object.keys(palettes), 'Custom'], motions, ['Outline', 'Glass', 'Flush'],
    ['Roomy', 'Compact'], ['Work', 'Shell'], ['Weave', 'None', 'Relay', 'Prompt', 'Trace', 'Pixel']];
  const storageKey = deskTheme.storage;
  const scenes = Object.keys(ambience.styles);
  const colorKeys = ['base', 'panel', 'accent', 'secondary'];
  const colorsOf = ({ base, panel, accent, secondary }) => ({ base, panel, accent, secondary });
  const palette = (name = tone) => name === 'Custom' ? custom : palettes[name];
  const label = (name) => name === 'Custom' ? name : palettes[name].label;
  let [direction, tone, movement, finish, density, leading, mark] = defaults;
  let previous, page = 'Themes', filter = 'All', saved = true;
  let scene, intensity, speed, custom;
  const state = () => [direction, tone, movement, finish, density, leading, mark];
  function profile() {
    return { design: direction, theme: tone, motion: movement, finish, density, leading, mark,
      background: scene, intensity, speed, custom: { ...custom } };
  }
  function fromProfile(raw = {}) {
    const table = (value) => value && typeof value === 'object' && !Array.isArray(value);
    if (!table(raw)) throw Error('Expected an [appearance] table.');
    const named = (key, values, fallback) => {
      if (raw[key] === undefined) return fallback;
      const value = typeof raw[key] === 'string' && raw[key].trim().toLowerCase();
      const name = values.find(option => option.toLowerCase() === value);
      if (!name) throw Error(`Unknown appearance.${key}. Choose ${values.join(', ')}.`);
      return name;
    };
    const next = {};
    fields.forEach((key, i) => { next[key] = named(key, allowed[i], defaults[i]); });
    next.background = named('background', scenes, named('effect', scenes, 'Matrix'));
    for (const key of ['intensity', 'speed']) {
      const value = raw[key] === undefined ? 100 : raw[key];
      if (!Number.isInteger(value) || value < 10 || value > 200) throw Error(`appearance.${key} must be an integer from 10 to 200.`);
      next[key] = value;
    }
    next.custom = colorsOf(palettes.Source);
    if (raw.custom !== undefined) {
      if (!table(raw.custom)) throw Error('Expected an [appearance.custom] table.');
      for (const [key, value] of Object.entries(raw.custom)) {
        if (!colorKeys.includes(key)) throw Error(`Unknown custom color. Use ${colorKeys.join(', ')}.`);
        if (typeof value !== 'string' || !/^#[\da-f]{6}$/i.test(value)) throw Error(`Use a six-digit hex color for appearance.custom.${key}, for example #06b250.`);
        next.custom[key] = value.toLowerCase();
      }
    }
    return next;
  }
  function install(snapshot) {
    ({ design: direction, theme: tone, motion: movement, finish, density, leading, mark, background: scene, intensity, speed } = snapshot);
    custom = colorsOf(snapshot.custom);
    apply();
  }
  function bookmark() {
    // Preserve the original eight fields. A custom swatch stays available even on a built-in theme.
    const parts = [...state(), scene];
    const hasCustom = tone === 'Custom' || colorKeys.some((key) => custom[key] !== palettes.Source[key]);
    if (intensity !== 100 || speed !== 100 || hasCustom) parts.push(intensity, speed);
    if (hasCustom) parts.push(colorKeys.map((key) => custom[key].slice(1)).join(''));
    return parts.join('-');
  }
  let replay;
  const motion = () => !reduced.matches && movement !== 'Still';
  const preset = (name) => `<button data-look="${name}" title="${directions[name][1]}">${name}</button>`;
  function swatch(name) {
    const p = palettes[name];
    return `<button class="row" data-paint="${name}" aria-label="${name}" aria-description="${p.note}"><i style="--a:${p.accent};--b:${p.secondary};--surface:${p.base}"></i></button>`;
  }
  byId('directions').innerHTML = Object.keys(directions).map(preset).join('');
  byId('paints').innerHTML = ['Source', 'Iris', 'Tide', 'Ember', 'Signal', 'Clay'].map(swatch).join('');

  function refreshScene() {
    root.style.setProperty('--scene-intensity', intensity / 100);
    ambience.show(scene, palette(), root.dataset.motion, speed);
    if (!byId('sceneIntensity')) return;
    byId('sceneIntensity').value = intensity;
    byId('sceneSpeed').value = speed;
    byId('intensityValue').value = intensity + '%';
    byId('speedValue').value = speed + '%';
    byId('sceneMotion').textContent = reduced.matches ? 'Reduced motion is on. Scenes stay still.' :
      movement === 'Still' ? 'Scenes stay still. Your speed is saved for when motion resumes.' :
      scene === 'Off' ? 'Choose a scene to see it move. Off keeps the workspace plain.' :
      'Motion applies across the workspace. Subtle slows the scene; Still freezes it.';
  }
  function refresh() {
    const p = palette();
    root.dataset.look = direction;
    deskTheme.setPalette(tone, p);
    root.dataset.finish = finish;
    root.dataset.density = density;
    root.dataset.leading = leading;
    root.dataset.mark = mark;
    const asset = mark === 'None' ? '' : markFile(mark);
    for (const img of document.querySelectorAll('#brandMark, .lab-label .mark, .show-rail .mark, .identity-sample .mark')) {
      const preview = mark === 'Weave' && img.closest('.identity-sample') && motion() && movement === 'Expressive';
      const src = preview ? 'marks/signal.svg' : asset;
      img.hidden = !src;
      if (!src) img.removeAttribute('src');
      else if (img.getAttribute('src') !== src) img.src = src;
    }
    const favicon = document.querySelector('link[rel="icon"]');
    const href = asset || 'data:,';
    if (favicon.getAttribute('href') !== href) favicon.href = href;
    root.dataset.motion = motion() ? movement : 'Still';
    byId('tone').textContent = label(tone);
    refreshScene();
    const selected = state();
    for (const button of document.querySelectorAll('button[data-look],[data-paint],[data-pick],[data-background]')) {
      const { look, paint, pick, background } = button.dataset;
      button.setAttribute('aria-pressed', look === direction || paint === tone || background === scene || selected.includes(pick));
    }
    workspaceSettings.refresh();
    if (!motion()) clearTimeout(replay);
    if (!byId('looks') || !byId('modal').open) return;
    byId('saveState').textContent = inPresentation ? 'Preview only' :
      saved && workspaceSettings.saved() ? 'Saved on this device' : 'Storage unavailable · this session only';
    const download = byId('markFile');
    if (download) {
      download.hidden = !asset;
      if (asset) download.href = asset;
      else download.removeAttribute('href');
    }
    if (byId('effect')) byId('effect').textContent = reduced.matches ? 'Reduced motion is on. Animations are off.' : {
      Expressive: 'Try cursor in Terminal. The caret moves immediately; its echo catches up in 245 ms.',
      Subtle: 'Panels fade in over 95 ms. No cursor trail.',
      Still: 'Instant transitions and no trail.',
    }[movement];
    if (!byId('colors')) return;
    const style = getComputedStyle(root);
    const ink = style.getPropertyValue('--ink').trim();
    const buttonInk = style.getPropertyValue('--on-accent').trim();
    for (const input of byId('colors').querySelectorAll('input')) {
      const value = p[input.dataset.color];
      if (input.value !== value) input.value = value;
      input.removeAttribute('aria-invalid');
    }
    showTone(byId('toneDemo'), previewButton?.dataset.paint || tone);
    byId('colorNote').textContent = tone === 'Custom' ? 'Custom · Your own four colors.' : `${p.label} · ${p.note}`;
    const low = tone === 'Custom' && (contrast(ink, p.base) < 4.5 || contrast(ink, p.panel) < 4.5 ||
      contrast(p.accent, p.panel) < 3 || contrast(p.secondary, p.panel) < 3);
    byId('colorTip').textContent = low ? 'Low contrast. Try lighter or darker colors.' :
      'Edit a swatch or hex value to replace Custom. Built-ins stay intact.';
    byId('ratios').textContent = `Heading / panel ${contrast(ink,p.panel).toFixed(1)}:1  ·  Button ${contrast(buttonInk,p.accent).toFixed(1)}:1`;
  }
  function apply() {
    if (inPresentation) return refresh();
    const code = bookmark();
    try {
      localStorage.setItem(storageKey, code);
      saved = true;
    } catch { saved = false; }
    syncDemoLink(code);
    refresh();
  }
  function load() {
    const code = location.hash.slice(1).split('/')[0];
    let stored = [];
    if (!inPresentation) {
      try { stored = (localStorage.getItem(storageKey) || '').split('-'); } catch { saved = false; }
    }
    const parts = code ? code.split('-') : stored;
    const next = allowed.map((list, i) => list.includes(parts[i]) ? parts[i] : defaults[i]);
    if (parts.length === 1 && allowed[0].includes(parts[0])) {
      next[1] = directions[next[0]][0];
      next[3] = next[0] === 'Prism' ? 'Glass' : 'Outline';
      next[5] = next[0] === 'Grid' ? 'Shell' : 'Work';
    }
    [direction, tone, movement, finish, density, leading, mark] = next;
    const offset = allowed.length;
    scene = [parts[offset], stored[offset]].find((name) => scenes.includes(name));
    // Migrate the active entry only when neither the bookmark nor preferences specify a scene.
    if (!scene && !inPresentation) {
      try {
        const legacy = JSON.parse(localStorage.getItem('gentrix.backgrounds.1'))?.[tone];
        if (scenes.includes(legacy)) scene = legacy;
      } catch { saved = false; }
    }
    scene ||= 'Matrix';
    const percentage = (value) => /^(?:[1-9]\d|1\d\d|200)$/.test(value) ? Number(value) : 100;
    intensity = percentage(parts[offset + 1] ?? stored[offset + 1]);
    speed = percentage(parts[offset + 2] ?? stored[offset + 2]);
    const hex = parts[offset + 3] ?? stored[offset + 3];
    custom = colorsOf(palettes.Source);
    if (/^[\da-f]{24}$/i.test(hex)) {
      colorKeys.forEach((key, i) => { custom[key] = '#' + hex.slice(i * 6, i * 6 + 6).toLowerCase(); });
    }
    refresh();
    const tab = location.hash.split('/appearance/')[1];
    if (tabs.includes(tab)) open(tab);
  }
  function pick(event) {
    const button = event.target.closest('button');
    if (!button) return;
    const { look, paint, pick, tab, scope, background } = button.dataset;
    if (tab || scope) {
      page = tab || page;
      filter = scope || filter;
      panel();
      byId('looks').querySelector(tab ? `[data-tab="${tab}"]` : `[data-scope="${scope}"]`).focus();
      return;
    }
    if (look) {
      direction = look;
      leading = look === 'Grid' ? 'Shell' : 'Work';
    } else if (paint) {
      dismissPreview();
      tone = paint;
    } else if (background) {
      scene = background;
    } else if (pick) {
      const next = state();
      next[Number(button.dataset.index)] = pick;
      [direction, tone, movement, finish, density, leading, mark] = next;
    } else if (button.id === 'revert') {
      [direction, tone, movement, finish, density, leading, mark] = previous.state;
      ({ scene, intensity, speed, custom } = previous);
      workspaceSettings.revert();
      apply();
      byId('modal').close();
      return;
    } else return;
    apply();
  }
  function choices(label, index, detail = '') {
    const study = (name) => name === 'None' ? '<span class="word-study" aria-hidden="true">Aa</span>' :
      `<img class="mark" alt="" src="${markFile(name)}">`;
    const controls = allowed[index].map((name) =>
      `<button data-pick="${name}" data-index="${index}">${index === 6 ? study(name) : ''}${name}</button>`).join('');
    return `<h3>${label}</h3><div class="row options" role="group" aria-label="${label}">${controls}</div>${detail ? `<p>${detail}</p>` : ''}`;
  }
  function print(name, wide = false) {
    return ambience.styles[name].create ?
      `<canvas data-scene="${name}"${wide ? ' data-width="384"' : ''} aria-hidden="true"></canvas>` : '';
  }
  function toneDemo(toolbar = false) {
    return `<div class="tone-demo${toolbar ? '' : ' scene-gallery'}" ${toolbar ? 'id="quickTone" hidden' : 'id="toneDemo"'}>
      ${toolbar ? '' : print(scene, true)}
      <div class="tone-info"><span role="status"><strong class="tone-name"></strong><small></small></span>
        <span class="tone-swatches" aria-hidden="true">${colorKeys.map(key => `<i style="background:var(--${key})"></i>`).join('')}</span>
      </div>
      <div class="tone-shell" aria-hidden="true">
        <div class="row">${icon('Terminal')} Terminal <span class="end">main</span></div>
        <code><b>$</b> git <em>status</em><i></i></code>
      </div>
    </div>`;
  }
  function showTone(demo, name) {
    const p = palette(name);
    // Keep even an unreadable custom combination legible without altering the swatches.
    const ink = luminance(p.panel) > .179 ? '#000' : '#fff';
    for (const key of colorKeys) demo.style.setProperty('--' + key, p[key]);
    demo.style.setProperty('--ink', ink);
    demo.style.setProperty('--prompt', contrast(p.accent, p.panel) >= 4.5 ? p.accent : ink);
    demo.style.setProperty('--command', contrast(p.secondary, p.panel) >= 4.5 ? p.secondary : ink);
    demo.querySelector('.tone-name').textContent = label(name);
    demo.querySelector('small').textContent = name === tone ? 'Applied' : 'Preview';
  }
  let previewButton;
  function preview(event) {
    if (event.pointerType === 'touch') return;
    const button = event.currentTarget;
    if (previewButton === button) return;
    const name = button.dataset.paint;
    const toolbar = byId('paints').contains(button);
    if (!toolbar && name === tone) return dismissPreview();
    previewButton = button;
    if (toolbar) {
      if (!byId('quickTone')) byId('paints').insertAdjacentHTML('beforeend', toneDemo(true));
      byId('quickTone').hidden = false;
      showTone(byId('quickTone'), name);
    } else {
      showTone(byId('toneDemo'), name);
      ambience.preview(palette(name));
    }
  }
  function dismissPreview(event) {
    if (!previewButton || (event && event.currentTarget !== previewButton)) return;
    previewButton = null;
    const quick = byId('quickTone');
    if (quick) quick.hidden = true;
    const demo = byId('toneDemo');
    if (demo && byId('modal').open) {
      showTone(demo, tone);
      ambience.preview();
    }
  }
  function bindPreviews(container) {
    for (const button of container.querySelectorAll('[data-paint]')) {
      button.onpointerenter = button.onfocus = preview;
      button.onpointerleave = button.onpointercancel = button.onblur = dismissPreview;
    }
  }
  bindPreviews(byId('paints'));
  window.addEventListener('blur', () => dismissPreview());
  byId('modal').addEventListener('close', () => dismissPreview());
  window.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || !previewButton) return;
    event.preventDefault();
    event.stopPropagation();
    dismissPreview();
  }, true);
  function themes() {
    const tiles = Object.entries(palettes)
      .filter(([,p]) => filter === 'All' || (filter === 'Vim' ? p.vim : filter === (p.light ? 'Light' : 'Dark')))
      .map(([name,p]) => `<button data-paint="${name}" class="paint-card" aria-description="${p.note}" style="--bg:${p.base};--fg:${p.panel};--a:${p.accent};--b:${p.secondary}">
        <span class="mini" aria-hidden="true"><i></i><i></i><i></i></span>
        <span class="row"><i></i>${p.label}<span class="end">${icon('check')}</span></span></button>`).join('');
    return `<div id="colors">${colorKeys.map((key) => `<span>
        <label>${key}<input type="color" data-color="${key}"></label>
        <input type="text" data-color="${key}" aria-label="${key} hex" aria-describedby="colorTip" spellcheck="false" autocomplete="off" maxlength="7">
      </span>`).join('')}</div>
      <p class="color-tip" id="colorTip" role="status"></p>
      <div class="row filter-bar" role="group" aria-label="Theme filters">${['All','Dark','Light','Vim'].map((s) => `<button data-scope="${s}" aria-pressed="${filter === s}">${s}</button>`).join('')}
        <button class="end" data-paint="Custom">Custom</button></div>
      <p class="color-tip">Hover or focus to preview. Select to apply.</p>
      <div class="paint-grid">${tiles}</div><div class="metrics"><p id="colorNote"></p>
      <small id="ratios"></small><details><summary>How contrast works</summary><p>We linearize the sRGB channels, then weight green, red and blue by their contribution to perceived brightness. The ratios above compare two specific solid pairs, not the whole UI. Aim for 4.5:1 for ordinary text and 3:1 for large text. Status also has an icon or a label. The website keeps its own colors.</p></details></div>`;
  }
  function backgroundGallery() {
    const cards = scenes.map((name) => `<button data-background="${name}">
      <span class="scene-print">${print(name)}</span>
      <span class="row"><strong>${name}</strong>${icon('check')}</span>
      <small>${ambience.styles[name].label}</small></button>`).join('');
    const slider = (name, id) => `<div>
      <div class="row"><label for="scene${name}">${name}</label><output class="end" id="${id}Value" for="scene${name}"></output></div>
      <input type="range" id="scene${name}" min="10" max="200" aria-describedby="sceneMotion"></div>`;
    return `<div class="scene-controls">${slider('Intensity', 'intensity')}${slider('Speed', 'speed')}</div>
      <div class="scene-grid scene-gallery" role="group" aria-label="Workspace background">${cards}</div>
      ${choices('Motion', 2)}<p id="sceneMotion"></p>`;
  }
  function editColor(event) {
    const input = event.target;
    const key = input.dataset.color;
    const match = /^#?([\da-f]{6})$/i.exec(input.value);
    if (!match) {
      input.setAttribute('aria-invalid', 'true');
      byId('colorTip').textContent = 'Enter six hex digits, for example #06b250. Incomplete values are not saved.';
      return;
    }
    const value = '#' + match[1].toLowerCase();
    if (palette()[key] !== value) {
      custom = colorsOf(palette());
      custom[key] = value;
      tone = 'Custom';
    } else if (input.type === 'text' && event.type === 'change') return;
    if (input.type === 'text' || event.type === 'change') apply();
    else refresh();
  }
  function tuneScene(event) {
    if (event.target.id === 'sceneIntensity') intensity = event.target.valueAsNumber;
    else speed = event.target.valueAsNumber;
    if (event.type === 'change') apply();
    else refreshScene();
  }
  function panel() {
    dismissPreview();
    const help = page === 'Themes' || page === 'Background' ? helpButton('B07') : page === 'Panels' ?
      helpButton('B03', ['A04', 'B02', 'B07']) : helpButton('B03');
    const content = page === 'Workspace' ? workspaceSettings.content() :
      page === 'Background' ? backgroundGallery() : page === 'Themes' ? themes() : page === 'Panels' ?
      `${choices('Surface', 3, 'Outline uses Source’s flat borders. Glass introduces soft light. Flush removes gaps between panes.')}
       ${choices('Task rows', 4, 'Compact keeps the status icon and time but hides the subtitle.')}
       ${choices('Split order', 5, 'Choose which pane leads in Studio, Pair and Stack. Set the first pane separately in Workspace.')}
       ${choices('Motion', 2)}<p id="effect"></p>` :
      `${choices('Workspace logo', 6, 'Weave is the Gentrix mark. Choose None for just the name.')}
       <div class="identity-sample"><img class="mark" hidden alt="">Gentrix</div>
       <a class="accent row" id="markFile" hidden download>Download selected SVG ${icon('arrow')}</a>
       <a class="accent row mark-studies" href="marks.html" target="_blank" rel="noopener">Weave motion kit · SVG, GIF & PNG ${icon('arrow')}</a>
       <h3>Choose a workspace design</h3>
       <div class="design-options">${allowed[0].map((name) =>
         `<button data-look="${name}"><span class="design-sketch" aria-hidden="true"><i></i><i></i><i></i></span>
          <span><strong>${name}</strong><small>${directions[name][1]}</small></span>${icon('check')}</button>`).join('')}</div>
       <p>Pick any combination. Themes changes colors; Panels changes spacing, surfaces and motion.</p>
       <h3>Typography</h3><div class="type-sample">Work, uninterrupted.</div><p>Funnel Display · Brand and titles</p>
       <strong>Review changes in studio</strong><p>Inter · Controls and labels</p><code>${promptSign} git diff --stat</code><p>CommitMono · Terminal and code</p>
       <a class="accent row" href="https://david-1.brand-kit-4zt.pages.dev/" target="_blank" rel="noopener noreferrer">Source brand kit ${icon('arrow')}</a>`;
    byId('looks').innerHTML = `<div class="row tabs"><div class="row options" role="group" aria-label="Customize section">${tabs.map((tab) => `<button data-tab="${tab}" aria-pressed="${tab === page}">${tab}</button>`).join('')}</div>${help}</div>
      ${['Workspace', 'Panels'].includes(page) ? '<div id="setupPreview" aria-label="Live desktop preview"></div>' : page === 'Themes' ? toneDemo() : ''}
      <div class="gallery-body">${content}</div>
      <div class="row gallery-foot"><small id="saveState"></small><a class="accent" target="_blank" rel="noopener" href="handbook.html#${page === 'Workspace' ? 'panes' : 'appearance'}">Guide ↗</a><button class="btn ghost" id="revert">Revert</button><button data-act="close" class="btn primary">Done</button></div>`;
    if (page === 'Background') {
      for (const input of [byId('sceneIntensity'), byId('sceneSpeed')]) input.oninput = input.onchange = tuneScene;
    }
    if (page === 'Themes') {
      bindPreviews(byId('looks'));
      byId('colors').oninput = byId('colors').onchange = editColor;
    }
    if (!inPresentation) syncDemoLink();
    refresh();
  }
  function open(tab = 'Themes') {
    previous = { state: state(), scene, intensity, speed, custom };
    workspaceSettings.begin();
    page = tab;
    filter = 'All';
    modal('Customize', '<div id="looks"></div>');
    byId('looks').onclick = pick;
    byId('looks').onkeydown = event => {
      const current = event.target;
      if (!current.matches('.options button, .filter-bar button') || event.altKey || event.ctrlKey || event.metaKey) return;
      const group = current.parentElement;
      let next;
      switch (event.key) {
        case 'ArrowLeft': next = current.previousElementSibling || group.lastElementChild; break;
        case 'ArrowRight': next = current.nextElementSibling || group.firstElementChild; break;
        case 'Home': next = group.firstElementChild; break;
        case 'End': next = group.lastElementChild; break;
        default: return;
      }
      event.preventDefault();
      next.focus();
    };
    panel();
    byId('looks').querySelector('[data-tab][aria-pressed=true]').focus({preventScroll:true});
  }
  function lab(visible = byId('lab').hidden) {
    byId('lab').hidden = !visible;
    byId('showLab').hidden = visible;
  }
  byId('lab').onclick = pick;
  byId('hideLab').onclick = byId('showLab').onclick = () => workspaceSettings.toggle('toolbar');
  byId('tune').onclick = () => open();
  byId('logos').onclick = () => open('Logos');
  reduced.addEventListener('change', refresh);
  window.addEventListener('hashchange', load);

  // Keep the native insertion point, IME and selection. Only animate a translucent echo.
  function bindCursor(input, echo) {
    const update = () => {
      const start = input.selectionStart;
      // ch is reliable only for single-cell glyphs in this monospace study.
      echo.hidden = input.selectionEnd !== start || /[^ -~]/.test(input.value);
      if (!echo.hidden) echo.style.setProperty('--offset', `calc(${start}ch - ${input.scrollLeft}px)`);
    };
    for (const event of ['selectionchange', 'scroll', 'focus', 'input']) input.addEventListener(event, update);
    for (const event of ['blur', 'keydown', 'pointerdown', 'input'])
      input.addEventListener(event, () => clearTimeout(replay));
    update();
  }
  function tryCursor(input) {
    clearTimeout(replay);
    input.focus();
    if (!input.value) {
      input.value = 'git status';
      input.dispatchEvent(new Event('input'));
    }
    if (!motion() || input.selectionStart !== input.selectionEnd) return;
    const original = input.selectionStart;
    const other = original ? 0 : input.value.length;
    const jump = (i) => input.setSelectionRange(i, i);
    replay = setTimeout(() => {
      jump(other);
      replay = setTimeout(() => jump(original), 550);
    }, 350);
  }
  return { motion, open, lab, bindCursor, tryCursor, profile, fromProfile, install, reset() { lab(false); load(); } };
})();
