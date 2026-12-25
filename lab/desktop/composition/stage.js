(() => {
  const root = document.querySelector(".prismStudy");
  const canvas = root.querySelector("canvas");
  const label = root.querySelector("[data-source]");
  const slider = root.querySelector("input");
  const play = root.querySelector("[data-play]");
  const still = root.querySelector("img");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const phase = () => Number(slider.value) / 100;
  const source = raw.kernel;
  let draw, pending, start;
  function paint() {
    if (draw) draw(phase());
    else
      still.src =
        phase() < 0.9
          ? document.querySelector(".hero img").src
          : still.dataset.second;
    root.querySelector("output").textContent = phase().toFixed(2);
  }
  function stop() {
    cancelAnimationFrame(pending);
    pending = null;
    play.textContent = "Play";
  }
  function tick(now) {
    const elapsed = (now - start) / 1900;
    slider.value = Math.round(100 * (elapsed % (Math.PI * 10)));
    paint();
    if (elapsed >= Math.PI * 10) stop();
    else pending = requestAnimationFrame(tick);
  }
  function setup() {
    stop();
    play.disabled = !draw || reduced.matches;
    label.textContent = !draw
      ? "Recorded Qt frames · WebGL2 unavailable"
      : reduced.matches
        ? "Still · system reduced motion"
        : "WebGL2 · local preview";
    slider.max = draw ? "3142" : "180";
    slider.step = draw ? "1" : "180";
    canvas.hidden = !draw;
    still.hidden = !!draw;
    paint();
  }
  function init() {
    try {
      draw = makePrism(canvas, source);
    } catch (error) {
      console.warn("Prism shader unavailable:", error);
      draw = null;
    }
    setup();
  }
  canvas.addEventListener("webglcontextlost", (e) => {
    e.preventDefault();
    draw = null;
    setup();
  });
  canvas.addEventListener("webglcontextrestored", init);
  slider.oninput = () => {
    stop();
    paint();
  };
  play.onclick = () => {
    if (pending) return stop();
    start = performance.now() - (phase() >= 31.41 ? 0 : phase() * 1900);
    play.textContent = "Pause";
    pending = requestAnimationFrame(tick);
  };
  for (const btn of root.querySelectorAll("[data-phase]"))
    btn.onclick = () => {
      stop();
      slider.value = btn.dataset.phase;
      paint();
    };
  for (const btn of root.querySelectorAll("[data-color]"))
    btn.onclick = () => {
      root.style.setProperty("--prism-hue", `${btn.dataset.color}deg`);
      for (const s of root.querySelectorAll("[data-color]"))
        s.setAttribute("aria-pressed", String(s === btn));
    };
  reduced.addEventListener("change", setup);
  window.addEventListener("beforeprint", stop);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
  });
  new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) stop();
  }).observe(root);
  init();

  const board = document.querySelector(".compare-hosts");
  const selected = { target: 120, typing: true, fixed: false };
  const total = board.querySelector("output");
  function compare() {
    const study = selected.fixed ? raw.fixed : raw.pacing;
    const batches = study.batches.filter((b) => b.target === selected.target);
    let sampled = 0,
      ontime = 0;
    const count = selected.target * 4;
    for (const row of board.querySelectorAll("[data-client]")) {
      const trials = batches.map((b) =>
        b.runs
          .find((r) => r.client === row.dataset.client)
          .trials.find((t) => t.typing === selected.typing),
      );
      const value = (selector, text) =>
        (row.querySelector(selector).textContent = text);
      if (trials.some((t) => !t)) {
        row.dataset.state = "incomplete";
        value(".ratio", "No pair");
        continue;
      }
      const sum = (k) => trials.reduce((n, t) => n + t.metrics[k], 0);
      const timely = count - sum("missed"),
        late = sum("late");
      ontime += timely;
      sampled += count;
      row.style.setProperty("--on", `${(100 * timely) / count}%`);
      row.style.setProperty("--seen", `${(100 * (timely + late)) / count}%`);
      value(".ratio", `${timely} / ${count}`);
      value(".late", late);
      value(".absent", sum("unseen"));
      value(
        ".keys",
        selected.typing
          ? trials
              .map((t) =>
                t.metrics.p50_p95_us.draft
                  ? (t.metrics.p50_p95_us.draft[1] / 1000).toFixed(1)
                  : "—",
              )
              .join(" / ")
          : "—",
      );
    }
    total.textContent = `${ontime.toLocaleString()} / ${sampled.toLocaleString()} seen within ${(1000 / selected.target).toFixed(2)} ms`;
  }
  board.querySelectorAll("[data-setting]").forEach((group) => {
    const options = group.querySelectorAll("button");
    for (const btn of options)
      btn.onclick = () => {
        selected[group.dataset.setting] = JSON.parse(btn.value);
        for (const item of options)
          item.setAttribute("aria-pressed", String(item === btn));
        compare();
      };
  });
  compare();
})();
