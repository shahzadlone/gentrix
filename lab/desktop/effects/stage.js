(() => {
  const studio = document.querySelector('[data-studio]');
  const el = (s) => studio.querySelector(s);
  const canvas = el('canvas'),
    ctx = canvas.getContext('2d', { alpha: false });
  const scrub = el('input'),
    dialog = el('.fxConfirm'),
    message = el('.fxMessage');
  const pref = matchMedia('(prefers-reduced-motion: reduce)');
  const W = 1120,
    H = 620,
    mint = '#53ed9e',
    dim = '#9db4aa',
    ink = '#f0f8f5',
    blue = '#9acdfc';
  const box = [232, 125, 851, 438],
    pane = [232, 125, 462, 438],
    win = [15, 15, 1090, 590];
  const home = [995, 87],
    target = { pane, tab: box, window: win };
  const weave = new Path2D(
    'M83 21L58.5 7Q51.5 3 44.5 7L27 17Q13 25 13 41V73L44.5 91L69 77Q83 69 83 53V37L55 53M27 81V53Q27 37 41 29L69 13M83 21L48 41Q41 45 41 53V73L62 61Q69 57 69 49V45',
  );
  const clamp = (t) => Math.max(0, Math.min(1, t));
  const ease = (x) => ((x = clamp(x)), x * x * (3 - 2 * x));
  const mix = (a, b, t) => a + (b - a) * t;
  function rect(c, x, y, w, h, r, color, edge) {
    c.beginPath();
    c.roundRect(x, y, w, h, r);
    c.fillStyle = color;
    c.fill();
    if (edge) {
      c.lineWidth = 1;
      c.strokeStyle = edge;
      c.stroke();
    }
  }
  function label(c, x, y, str, size = 16, color = ink, face = 'Inter', weight = 500) {
    c.fillStyle = color;
    c.font = `${weight} ${size}px ${face}, sans-serif`;
    c.fillText(str, x, y);
  }
  function mark(c, x, y, scale = 0.3) {
    c.save();
    c.translate(x, y);
    c.scale(scale, scale);
    c.strokeStyle = mint;
    c.lineWidth = 6;
    c.lineCap = 'round';
    c.lineJoin = 'round';
    c.stroke(weave);
    c.restore();
  }
  function bloom(c, x, y, r, color) {
    const g = c.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, color);
    g.addColorStop(1, color.slice(0, 7) + '00');
    c.fillStyle = g;
    c.fillRect(x - r, y - r, 2 * r, 2 * r);
  }
  function mini(c, x, y, active, solo = false) {
    rect(c, x, y, solo ? 21 : 10, 17, 2, active ? mint : dim);
    if (!solo) rect(c, x + 13, y, 8, 17, 2, '#19332a', active ? mint : dim);
  }
  let base, live, empty, zoom, fresh;
  function layer(paint) {
    const bitmap = document.createElement('canvas');
    bitmap.width = W;
    bitmap.height = H;
    paint(bitmap.getContext('2d'));
    return bitmap;
  }
  function frame(c, mode) {
    const isNew = mode === 'space',
      review = mode === 'review';
    c.drawImage(base, 0, 0);
    rect(c, ...win, 18, '#0a1311ee', '#355146');
    rect(c, 16, 16, 197, 588, [17, 0, 0, 17], '#0c1815');
    mark(c, 32, 33, 0.34);
    label(c, 74, 58, 'Gentrix', 26, ink, '"Funnel Display"');
    label(c, 37, 111, 'SPACES', 13, dim, 'CommitMono');
    label(c, 38, 150, '⌄  Laptop', 16);
    const spaces = isNew ? ['Ridgeline', 'Notes', 'Aurora'] : ['Ridgeline', 'Notes'];
    spaces.forEach((s, i) => {
      const y = 169 + i * 44,
        on = isNew ? i === 2 : i === 0;
      if (on) rect(c, 31, y, 167, 36, 8, '#153626', '#205537');
      mini(c, 47, y + 9, on, i !== 0 || review || mode === 'zoom');
      label(c, 82, y + 24, s, 16, on ? mint : ink);
    });
    label(c, 37, 347, 'AGENTS', 13, dim, 'CommitMono');
    label(c, 145, 347, '02', 13, mint, 'CommitMono');
    mark(c, 37, 374, 0.23);
    label(c, 69, 391, 'Trail redesign', 16);
    label(c, 69, 414, 'Gents · Laptop', 13, dim);
    label(c, 55, 450, '└', 17, dim);
    label(c, 80, 450, 'Linux checks', 15);
    label(c, 80, 473, 'OMP · Studio', 13, dim);
    label(c, 38, 569, '●   Machines', 15, mint);
    label(c, 238, 50, `Laptop   /   ${isNew ? 'Aurora' : 'Ridgeline'}`, 17);
    label(c, 921, 50, 'Files     Changes', 15, dim);
    rect(c, 232, 69, 131, 39, 9, '#152c22', '#28563f');
    mini(c, 245, 80, true, review || mode === 'zoom' || isNew);
    label(c, 280, 95, review ? 'Review' : isNew ? 'Start' : 'Design', 16, mint);
    if (!review && !isNew) {
      mini(c, 391, 80, false, true);
      label(c, 423, 95, 'Review', 16, dim);
    }
    label(c, review || isNew ? 392 : 527, 96, '+', 24, dim);
    label(
      c,
      235,
      589,
      isNew ? 'Aurora    /    Ready' : review ? 'Review    /    Working tree' : 'feat/skyline    /    Laptop',
      14,
      dim,
      'CommitMono',
    );
    if (isNew) {
      rect(c, ...box, 12, '#0c1713', '#243a32');
      bloom(c, 656, 275, 220, '#2cea8520');
      mark(c, 621, 193, 0.72);
      label(c, 587, 311, 'Aurora', 44, ink, '"Funnel Display"');
      label(c, 534, 349, 'Laptop   ·   Choose a first tool', 17, dim);
      ['Terminal', 'Browser', 'Files'].forEach((s, i) => {
        rect(c, 429 + i * 156, 388, 142, 49, 12, i ? '#16251f' : '#155437', '#336348');
        label(c, 461 + i * 156, 419, s, 17);
      });
      return;
    }
    if (review) {
      rect(c, ...box, 12, '#0e1916', '#244438');
      label(c, 275, 197, 'Changes', 33, ink, '"Funnel Display"');
      label(c, 276, 237, 'Review   /   feat/skyline', 16, dim, 'CommitMono');
      ['src/hero.css', 'src/trails.ts', 'tests/routes.ts'].forEach((s, i) => {
        rect(c, 275, 271 + i * 68, 757, 58, 9, '#14241e');
        label(c, 295, 306 + i * 68, s, 18);
        label(c, 914, 306 + i * 68, ['+24   −8', '+12   −2', '+18   −0'][i], 16, mint, 'CommitMono');
      });
      return;
    }
    const wide = mode === 'zoom';
    rect(c, 232, 125, wide ? 851 : 462, 438, 12, '#0b1311', '#33714f');
    rect(c, 233, 126, wide ? 849 : 460, 45, [11, 11, 0, 0], '#15261f');
    mark(c, 249, 136, 0.25);
    label(c, 287, 154, 'Terminal', 16);
    label(c, wide ? 982 : 593, 154, '●  zsh', 14, mint, 'CommitMono');
    const code = (y, s, color = ink) => label(c, 255, y, s, 16, color, 'CommitMono');
    code(212, '❯ pnpm dev');
    code(253, '  VITE   ready in 214 ms', mint);
    code(283, '  Local  localhost:5173', blue);
    code(328, '❯ pnpm test');
    code(366, '  ✓  38 tests passed', mint);
    code(394, '  0 failures  ·  1.2 s', dim);
    code(453, '❯ git diff src/hero.css');
    if (wide) return;
    rect(c, 706, 125, 377, 438, 12, '#101a17', '#2c4039');
    mark(c, 725, 136, 0.25);
    label(c, 765, 154, 'Gents', 16);
    label(c, 977, 154, '●  Ready', 14, mint);
    label(c, 728, 210, 'Trail redesign', 30, ink, '"Funnel Display"');
    label(c, 728, 247, 'Kept the ridge visible and moved', 17);
    label(c, 728, 272, 'the title into the lower third.', 17);
    rect(c, 726, 302, 337, 127, 10, '#08110e', '#2b3c35');
    label(c, 741, 332, 'src/hero.css', 15, dim, 'CommitMono');
    label(c, 741, 369, '−  height: 420px;', 16, '#f5aa91', 'CommitMono');
    label(c, 741, 402, '+  min-height: 100svh;', 16, mint, 'CommitMono');
    rect(c, 726, 476, 337, 65, 12, '#172721', '#2b4037');
    label(c, 744, 514, 'Check the mobile layout…', 15, dim);
  }
  function build() {
    base = layer((c) => {
      c.fillStyle = '#040a08';
      c.fillRect(0, 0, W, H);
      bloom(c, 855, 82, 480, '#0ca85c38');
      for (let i = 0; i < 800; i++)
        label(c, ((i * 31) % 73) * 16, ((i * 117) % 53) * 12, '01λ7'[i % 4], 12, '#4dfe9220', 'CommitMono');
    });
    live = layer((c) => frame(c, 'live'));
    empty = layer((c) => frame(c, 'review'));
    zoom = layer((c) => frame(c, 'zoom'));
    fresh = layer((c) => frame(c, 'space'));
    paint();
  }
  function shelf(count, heat) {
    if (heat) bloom(ctx, ...home, 95, '#39ff9855');
    rect(ctx, 912, 68, 172, 40, 11, count ? '#19432f' : '#13211c', heat ? mint : '#385445');
    ctx.strokeStyle = count ? mint : dim;
    ctx.lineWidth = 1.7;
    ctx.strokeRect(929, 82, 18, 13);
    ctx.strokeRect(927, 79, 22, 4);
    label(ctx, 960, 94, 'Parked', 16, count ? mint : ink);
    label(ctx, 1044, 94, String(count), 16, count ? mint : dim, 'CommitMono');
  }
  // Bend a cached sample tab into the shelf. Each strip has the same clock,
  // but its bottom edge follows the top by a fraction of the journey.
  function fold(t) {
    if (t <= 0) {
      ctx.drawImage(live, 0, 0);
      shelf(0);
      return;
    }
    ctx.drawImage(empty, 0, 0);
    if (t < 1) {
      const [x, y, w, h] = box;
      const edge = (u) => {
        const p = ease((t - 0.34 * u) / 0.66),
          k = (1 - p) * (1 - 0.4 * Math.sin(Math.PI * p));
        const mid = mix(x + w / 2, home[0], p) + 47 * Math.sin(p * Math.PI);
        return [mid - (w * k) / 2, mix(y + u * h, home[1], p), w * k];
      };
      let a = edge(0);
      const left = [],
        right = [];
      for (let i = 0; i < h; i += 2) {
        const b = edge((i + 2) / h);
        if (a[2] > 1 && b[1] > a[1]) {
          ctx.drawImage(live, x, y + i, w, 2, a[0], a[1], a[2], b[1] - a[1] + 0.75);
          left.push(a);
          right.push([a[0] + a[2], a[1]]);
        }
        a = b;
      }
      ctx.save();
      ctx.strokeStyle = mint;
      ctx.globalAlpha = Math.sin(Math.PI * t) * 0.85;
      ctx.lineWidth = 1.5;
      ctx.shadowColor = mint;
      ctx.shadowBlur = 13;
      for (const curve of [left, right]) {
        ctx.beginPath();
        for (const [u, v] of curve) ctx.lineTo(u, v);
        ctx.stroke();
      }
      ctx.restore();
    }
    shelf(t > 0.78 ? 1 : 0, Math.sin(Math.PI * t) > 0.3);
  }
  function dissolve(scope, t) {
    const [x, y, w, h] = target[scope];
    if (scope === 'pane') {
      ctx.drawImage(live, 0, 0);
      shelf(0);
      rect(ctx, ...pane, 12, '#0d1714', '#233830');
      label(ctx, 303, 329, 'Terminal ended', 27);
      label(ctx, 303, 366, 'Gents keeps its draft.', 17, dim);
      mini(ctx, 245, 80, true, true);
      mini(ctx, 47, 178, true, true);
    } else {
      ctx.drawImage(scope === 'window' ? base : empty, 0, 0);
      if (scope === 'tab') shelf(0);
      else label(ctx, 416, 328, 'Window closed', 38, ink, '"Funnel Display"');
    }
    if (t >= 1) return;
    for (let j = 0; j < h; j += 16)
      for (let i = 0; i < w; i += 16) {
        const seed = ((i * 173 + j * 697 + i * j * 7) % 991) / 991;
        const p = ease((t - 0.25 * seed - (0.28 * i) / w) / 0.47),
          dw = Math.min(16, w - i),
          dh = Math.min(16, h - j);
        if (p === 1) continue;
        ctx.globalAlpha = 1 - p;
        ctx.drawImage(
          live,
          x + i,
          y + j,
          dw,
          dh,
          x + i + (seed - 0.45) * 105 * p,
          y + j - (44 + 85 * seed) * p,
          dw * (1 - p),
          dh * (1 - p),
        );
        if (p > 0.08 && seed > 0.32) {
          ctx.fillStyle = '#ffb99e';
          ctx.fillRect(x + i + 5, y + j - p * 70, 2.4, 2.4);
        }
      }
    ctx.globalAlpha = 1;
  }
  const scenes = {
    park: ['Park Design → Parked', 'Design is parked. The terminal, draft and split stay together.'],
    recover: ['Parked → Design', 'Recovered Design. Same split, shell and draft.'],
    space: ['Open Aurora on Laptop', 'Aurora is empty. Nothing launched.'],
    focus: ['Zoom Terminal', 'Terminal fills the tab. The other pane is still running.'],
    trace: [
      'Terminal cursor · shadow follows input',
      'The real caret lands first. The shadow never receives input.',
    ],
    pane: ['Ending Terminal', 'Terminal ended. Gents keeps its draft.'],
    tab: ['Ending Design', 'Design ended permanently. Review remains.'],
    window: ['Closing this window', 'Window closed. No other windows were targeted.'],
  };
  const ms = {
    park: 520,
    recover: 460,
    pane: 320,
    tab: 360,
    window: 400,
    space: 330,
    focus: 260,
    trace: 1250,
  };
  let scene = 'park',
    phase = 0,
    running = false,
    last = 0,
    rate = 1,
    mode = 'full',
    onScreen = false,
    raf = 0,
    trail = true,
    pointerTrail = true,
    pending = null;
  let col = 23,
    line = 0,
    echoes = [],
    pointer = [];
  const policy = () => (pref.matches ? 'off' : mode);
  const active = () => onScreen && !document.hidden && !pending;
  function cursor(t, now) {
    const draw = (x, y, opacity) => {
      ctx.globalAlpha = opacity;
      ctx.fillStyle = mint;
      ctx.fillRect(x, y, 9, 19);
      ctx.globalAlpha = 1;
    };
    const cx = 255 + 9.6 * col,
      cy = 438 + line * 28;
    if (scene === 'trace') {
      const index = t < 0.2 ? 0 : t < 0.65 ? 1 : 2,
        points = [475, 278, 475];
      draw(points[index], 438, 1);
      if (index && trail && policy() === 'full') {
        const d = clamp(((t - (index === 1 ? 0.2 : 0.65)) * ms.trace) / 245);
        if (d < 1)
          for (let n = 1; n <= 7; n++)
            draw(
              mix(points[index - 1], points[index], ease(d + ((1 - d) * n) / 8)),
              438,
              (0.36 * (1 - d) * n) / 7,
            );
      }
    } else {
      for (const e of echoes) {
        const d = clamp((now - e.at) / 245);
        draw(mix(e.x, cx, ease(d)), mix(e.y, cy, ease(d)), 0.45 * (1 - d));
      }
      draw(cx, cy, 1);
    }
  }
  function paint(now = performance.now()) {
    const t = phase,
      simple = policy() !== 'full';
    if (simple && t > 0 && t < 1) {
      ctx.drawImage(live, 0, 0);
      shelf(0);
      if (scene === 'recover') {
        ctx.drawImage(empty, 0, 0);
        shelf(1);
      }
      ctx.globalAlpha = t;
      if (scene in target) {
        ctx.globalAlpha = 1;
        dissolve(scene, 1);
        ctx.globalAlpha = 1 - t;
        ctx.drawImage(live, 0, 0);
      } else {
        ctx.drawImage({ park: empty, recover: live, space: fresh, focus: zoom, trace: live }[scene], 0, 0);
        shelf(scene === 'park' ? 1 : 0);
      }
      ctx.globalAlpha = 1;
    } else if (scene === 'park' || scene === 'recover') fold(scene === 'park' ? t : 1 - t);
    else if (scene in target) dissolve(scene, t);
    else if (scene === 'space') {
      ctx.drawImage(live, 0, 0);
      const p = ease(t);
      ctx.globalAlpha = p;
      ctx.drawImage(fresh, 0, 36 * (1 - p));
      ctx.globalAlpha = 1;
      shelf(0);
      if (t && t < 1) bloom(ctx, 630, 243, 210, '#58ff9122');
    } else if (scene === 'focus') {
      ctx.drawImage(zoom, 0, 0);
      const p = ease(t);
      if (p < 1) {
        const shift = Math.round(389 * p);
        ctx.drawImage(live, 682, 125, 401 - shift, 438, 682 + shift, 125, 401 - shift, 438);
        mini(ctx, 245, 80, true);
      }
      shelf(0);
    } else {
      ctx.drawImage(live, 0, 0);
      shelf(0);
    }
    echoes = echoes.filter((e) => now - e.at < 245);
    pointer = pointer.filter((e) => now - e.at < 180);
    if (
      scene === 'trace' ||
      scene === 'focus' ||
      (!t && scene !== 'recover') ||
      (scene === 'recover' && t === 1)
    )
      cursor(t, now);
    for (const e of pointer) {
      const a = 1 - clamp((now - e.at) / 180);
      ctx.globalAlpha = 0.56 * a;
      bloom(ctx, e.x, e.y, 18 * a, mint + 'ad');
    }
    ctx.globalAlpha = 1;
    scrub.value = Math.round(phase * 100);
    el('output').textContent = scrub.value + '%';
  }
  function request() {
    if (!raf && active()) raf = requestAnimationFrame(tick);
  }
  function tick(time) {
    raf = 0;
    if (!active()) return;
    if (running) {
      const duration = policy() === 'quiet' ? 95 : ms[scene];
      phase = clamp(phase + ((last ? time - last : 0) * rate) / duration);
      last = time;
      if (phase === 1) {
        running = false;
        message.textContent = scenes[scene][1];
      }
    }
    paint(time);
    if (running || pointer.length || echoes.length) request();
  }
  function clearTrails() {
    pointer = [];
    echoes = [];
  }
  function play(which, start = 0) {
    scene = which;
    phase = policy() === 'off' ? 1 : start;
    last = 0;
    clearTrails();
    running = phase < 1;
    message.textContent = scenes[scene][running ? 0 : 1];
    paint();
    if (running) request();
  }
  function config() {
    clearTrails();
    const current = policy();
    studio.querySelectorAll('[data-policy]').forEach((b) => {
      b.disabled = pref.matches;
      b.setAttribute('aria-pressed', b.dataset.policy === current);
    });
    el('[data-action=trail]').disabled = current !== 'full';
    el('[data-action=trail]').setAttribute('aria-pressed', trail && current === 'full');
    el('[data-action=pointer]').disabled = current !== 'full';
    el('[data-action=pointer]').setAttribute('aria-pressed', pointerTrail && current === 'full');
    scrub.disabled = current === 'off';
    el('[data-action=slow]').disabled = scrub.disabled;
    if (current === 'off' && (running || phase > 0)) play(scene, 1);
    else paint();
    if (pref.matches) message.textContent = 'System reduced motion · Immediate results, no trails.';
  }
  function expand() {
    const enlarged = studio.classList.toggle('is-wide');
    const b = el('[data-action=expand]');
    b.textContent = enlarged ? 'Collapse' : 'Expand';
    b.setAttribute('aria-pressed', enlarged);
  }
  function ask(which) {
    pending = which;
    dialog.hidden = false;
    dialog.setAttribute('aria-modal', 'true');
    el('#fxQuestion').textContent = `End this ${which} permanently?`;
    el('#fxScope').textContent = {
      pane: 'Terminal · one live shell. The adjacent draft survives.',
      tab: 'Design · live shell and unsent draft. Use Park tab instead to keep both.',
      window:
        'Sample window · Design and Review, one shell and a draft. This ends the sample, not your browser.',
    }[which];
    el('[data-action=cancel]').focus();
  }
  function answer(confirm) {
    const which = pending;
    pending = null;
    dialog.hidden = true;
    last = 0;
    el(`[data-end=${which}]`).focus();
    if (confirm) play(which);
    else {
      message.textContent = 'Cancelled. No change to the desk.';
      request();
    }
  }
  studio.addEventListener('click', (event) => {
    const b = event.target.closest('button');
    if (!b) return;
    const d = b.dataset;
    if (pending) {
      if (d.action === 'cancel' || d.action === 'confirm') answer(d.action === 'confirm');
      return;
    }
    if (d.policy) {
      mode = d.policy;
      config();
    }
    if (d.end) ask(d.end);
    if (d.scene) {
      const back = (scene === 'park' && d.scene === 'recover') || (scene === 'recover' && d.scene === 'park');
      play(d.scene, back && phase > 0 ? 1 - phase : 0);
    }
    if (d.action === 'replay') play(scene);
    if (d.action === 'expand') expand();
    if (d.action === 'slow') {
      rate = rate === 1 ? 0.25 : 1;
      b.setAttribute('aria-pressed', rate < 1);
    }
    if (d.action === 'trail') {
      trail = !trail;
      config();
    }
    if (d.action === 'pointer') {
      pointerTrail = !pointerTrail;
      config();
    }
    if (d.action === 'reset') {
      scene = 'park';
      running = false;
      phase = 0;
      col = 23;
      line = 0;
      clearTrails();
      paint();
      message.textContent = 'Design · Park the tab or move the cursor over the desk.';
    }
  });
  scrub.addEventListener('input', () => {
    running = false;
    phase = Number(scrub.value) / 100;
    paint();
    message.textContent = scenes[scene][phase === 1 ? 1 : 0];
  });
  canvas.addEventListener('pointermove', (event) => {
    if (!pointerTrail || policy() !== 'full' || pending || event.pointerType === 'touch') return;
    const r = canvas.getBoundingClientRect();
    pointer.push({
      x: ((event.clientX - r.left) * W) / r.width,
      y: ((event.clientY - r.top) * H) / r.height,
      at: performance.now(),
    });
    if (pointer.length > 28) pointer.shift();
    request();
  });
  canvas.addEventListener('keydown', (event) => {
    const delta = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] }[event.key];
    if (!delta || pending) return;
    event.preventDefault();
    if (scene !== 'park' || phase || running) {
      running = false;
      scene = 'park';
      phase = 0;
      message.textContent = 'Design · Cursor practice. No command is sent.';
    }
    if (trail && policy() === 'full') {
      echoes.push({ x: 255 + col * 9.6, y: 438 + line * 28, at: performance.now() });
      if (echoes.length > 6) echoes.shift();
    }
    col = Math.max(2, Math.min(42, col + delta[0]));
    line = Math.max(-7, Math.min(2, line + delta[1]));
    paint();
    request();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      if (pending) answer(false);
      else if (studio.classList.contains('is-wide')) expand();
    }
    if (pending && event.key === 'Tab') {
      event.preventDefault();
      el(
        document.activeElement === el('[data-action=cancel]')
          ? '[data-action=confirm]'
          : '[data-action=cancel]',
      ).focus();
    }
  });
  function resume() {
    last = 0;
    if (active()) request();
    else clearTrails();
  }
  new IntersectionObserver(([e]) => {
    onScreen = e.isIntersecting;
    resume();
  }).observe(studio);
  document.addEventListener('visibilitychange', resume);
  pref.addEventListener('change', config);
  build();
  config();
  document.fonts.load('16px CommitMono');
  document.fonts.ready.then(build);
  if (!pref.matches) message.textContent = 'Design · Park the tab or move the cursor over the desk.';
})();
