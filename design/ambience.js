// The workspace and gallery prints share the same scenes and a single, low-rate clock.
const ambience = (() => {
  // Each factory prepares a canvas once and returns draw(elapsedSeconds).
  // Register a dash-free key here to add its preview, controls and bookmark support.
  const styles = {
    Matrix: { label: 'Falling code', create: matrix, glyphs: '0101ABCDEF23456789{}[]+*=/<>:;' },
    Aurora: { label: 'Ribbons of light', create: aurora, pixels: 140000 },
    Constellation: { label: 'Drifting stars', create: constellation },
    Ripples: { label: 'Expanding rings', create: ripples },
    Contours: { label: 'Rolling ridges', create: contours },
    Off: { label: 'Plain surfaces' },
  };

  const backdrop = document.createElement('canvas');
  backdrop.id = 'ambience';
  backdrop.hidden = true;
  backdrop.setAttribute('aria-hidden', 'true');
  document.body.prepend(backdrop);

  // Stable placement when changing palette, opening the picker or freezing motion.
  function seed() {
    let n = 42;
    return () => (n = (1664525 * n + 1013904223) >>> 0) / 4294967296;
  }
  function matrix(ctx, w, h, p, mini, { glyphs }) {
    const random = seed();
    const cell = mini ? 11 : 16;
    // Paint the type once; each moving trail is a single sprite, not a text layout per frame.
    const strips = document.createElement('canvas');
    strips.width = 16 * cell;
    strips.height = 16 * cell;
    const ink = strips.getContext('2d');
    ink.font = `${cell - 2}px monospace`;
    ink.textAlign = 'center';
    for (let x = cell / 2; x < strips.width; x += cell) {
      const length = 7 + Math.floor(random() * 10);
      for (let i = 0; i < length; i++) {
        ink.globalAlpha = (1 - i / length) ** 1.4;
        ink.fillStyle = i < 2 ? p.secondary : p.accent;
        ink.fillText(glyphs[Math.floor(random() * glyphs.length)], x, strips.height - i * cell - 2);
      }
    }
    const columns = [];
    for (let x = 0; x < w; x += mini ? 15 : 28) {
      const pitch = cell * (mini ? 17 : 20 + Math.floor(random() * 12));
      columns.push({ x: x + Math.floor(random() * 9), pitch, top: random() * pitch,
        strip: Math.floor(random() * 16) * cell, speed: (1 + random() * 1.6) * cell });
    }
    return (time) => {
      for (const column of columns) {
        const head = Math.floor((column.top + time * column.speed) % column.pitch);
        for (let y = head - strips.height; y < h; y += column.pitch) {
          ctx.drawImage(strips, column.strip, 0, cell, strips.height, column.x, y, cell, strips.height);
        }
      }
    };
  }
  function aurora(ctx, w, h, p) {
    // Smoothly upscale a small field of vertical light gradients.
    const bands = [p.accent, p.secondary, p.accent].map((color) => {
      const gradient = ctx.createLinearGradient(0, -h * .56, 0, h * .18);
      gradient.addColorStop(0, color + '00');
      gradient.addColorStop(.55, color + '44');
      gradient.addColorStop(.75, color + 'bb');
      gradient.addColorStop(1, color + '00');
      return gradient;
    });
    return (time) => {
      for (let i = 0; i < bands.length; i++) {
        ctx.fillStyle = bands[i];
        const phase = time * .18 + i * 2;
        for (let x = 0; x < w; x++) {
          const u = x / w;
          const y = .26 + i * .34 + .17 * Math.sin(u * 6 + phase) + .055 * Math.sin(u * 13 - phase);
          ctx.setTransform(1, 0, 0, 1, x, y * h);
          ctx.fillRect(0, -h * .56, 1, h * .74);
        }
      }
      ctx.resetTransform();
    };
  }
  function constellation(ctx, w, h, p, mini) {
    const random = seed();
    const gap = mini ? 32 : 110;
    const stride = Math.ceil(w / gap) + 1;
    const stars = [];
    for (let row = 0; row <= Math.ceil(h / gap); row++) {
      for (let col = 0; col < stride; col++) {
        stars.push({ left: (col + random() - .5) * gap, top: (row + random() - .5) * gap,
          phase: random() * 6.28, size: .8 + random() * (mini ? 1.2 : 1.8) });
      }
    }
    // Only join neighboring cells, so the cost grows linearly with the field.
    function join(a, b) {
      const d = ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) / (gap * gap);
      if (d > 1.8) return;
      ctx.globalAlpha = .7 - d * .34;
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();
    }
    return (time) => {
      // The gallery canvas can alternate between the selected and hovered palettes.
      ctx.strokeStyle = p.accent;
      ctx.fillStyle = p.secondary;
      for (let i = 0; i < stars.length; i++) {
        const s = stars[i];
        s.x = s.left + gap * .18 * Math.cos(s.phase + time * .23);
        s.y = s.top + gap * .18 * Math.sin(s.phase + time * .31);
        if (i % stride) join(s, stars[i - 1]);
        if (i >= stride) join(s, stars[i - stride]);
        if (i >= stride && i % stride) join(s, stars[i - stride - 1]);
        ctx.globalAlpha = .8 + .2 * Math.sin(s.phase + time);
        ctx.beginPath();
        ctx.arc(s.x, s.y, s.size, 0, Math.PI * 2);
        ctx.fill();
      }
    };
  }

  function ripples(ctx, w, h, p, mini) {
    const random = seed();
    const radius = mini ? 66 : 235;
    const drops = Array.from({ length: Math.ceil(w * h / (radius * radius)) }, (_, i) => ({
      x: random() * w, y: random() * h, phase: random(), rate: .05 + random() * .06,
      color: i % 2 ? p.secondary : p.accent,
    }));
    ctx.lineWidth = mini ? 1 : 1.5;
    return (time) => {
      for (const drop of drops) {
        ctx.strokeStyle = drop.color;
        for (let i = 0; i < 3; i++) {
          const t = (drop.phase + time * drop.rate + i / 3) % 1;
          ctx.globalAlpha = (1 - t) ** 2;
          ctx.beginPath();
          ctx.arc(drop.x, drop.y, t * radius, 0, 2 * Math.PI);
          ctx.stroke();
        }
      }
    };
  }
  function contours(ctx, w, h, p, mini) {
    const rows = Math.ceil(h / (mini ? 7 : 25));
    return (time) => {
      for (let i = 0; i <= rows; i++) {
        const y = i / rows;
        ctx.strokeStyle = i % 5 ? p.accent : p.secondary;
        ctx.globalAlpha = i % 5 ? .55 : 1;
        ctx.beginPath();
        for (let j = 0; j <= 64; j++) {
          const x = j / 64;
          const wave = .09 * Math.sin(7 * x + 4 * y + time * .3) + .04 * Math.cos(12 * x - 7 * y - time * .15);
          ctx.lineTo(x * w, (y + wave) * h);
        }
        ctx.stroke();
      }
    };
  }

  function scene(canvas, style, palette) {
    const { create, pixels = 2000000 } = styles[style];
    const mini = canvas !== backdrop;
    const scale = mini ? 1 : Math.min(1, Math.sqrt(pixels / (innerWidth * innerHeight)));
    const w = canvas.width = mini ? Number(canvas.dataset.width) || 192 : Math.ceil(innerWidth * scale);
    const h = canvas.height = mini ? 96 : Math.ceil(innerHeight * scale);
    const ctx = canvas.getContext('2d');
    const draw = create(ctx, w, h, palette, mini, styles[style]);
    return (time) => {
      ctx.clearRect(0, 0, w, h);
      draw(time);
    };
  }

  const modal = document.getElementById('modal');
  let style, palette, movement, field, gallery, sample, prints = [];
  let clock, last, time = 0, rate = 1;
  function frame() {
    clearTimeout(clock);
    if (document.hidden) return;
    const now = performance.now();
    if (last) time += (now - last) * rate;
    last = now;
    if (field) field(time);
    if (sample) sample(time);
    else for (const print of prints) print(time);
    if (field && movement !== 'Still') clock = setTimeout(frame, 70);
  }
  function restart() {
    last = 0;
    frame();
  }
  function resize() {
    if (style === 'Off') {
      backdrop.width = 0;
      field = null;
    } else field = scene(backdrop, style, palette);
    restart();
  }
  // A transient theme only changes the small print, never the backdrop or clock.
  function preview(colors) {
    const canvas = gallery?.querySelector('canvas');
    if (!canvas) return;
    sample = colors && scene(canvas, canvas.dataset.scene, colors);
    (sample || prints[0])(time);
  }
  function show(name, colors, motion, speed) {
    rate = (motion === 'Subtle' ? .00045 : .001) * speed / 100;
    const grid = modal.open ? modal.querySelector('.scene-gallery') : null;
    const changed = style !== name || palette !== colors;
    if (!changed && movement === motion && gallery === grid) return;
    if (grid !== gallery || colors !== palette) {
      gallery = grid;
      sample = null;
      prints = grid ? Array.from(grid.querySelectorAll('canvas'),
        (canvas) => scene(canvas, canvas.dataset.scene, colors)) : [];
    }
    style = name;
    palette = colors;
    movement = motion;
    backdrop.hidden = style === 'Off';
    if (backdrop.hidden) delete document.documentElement.dataset.ambience;
    else document.documentElement.dataset.ambience = style;
    if (changed) resize();
    else restart();
  }
  modal.addEventListener('close', () => {
    if (!modal.open || !gallery?.isConnected) {
      gallery = null;
      sample = null;
      prints = [];
    }
  });
  document.addEventListener('visibilitychange', restart);
  window.addEventListener('resize', () => { if (field) resize(); });
  return { styles, show, preview };
})();
