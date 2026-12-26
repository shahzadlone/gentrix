(() => {
  const deck = document.querySelector("#undo");
  const get = (s) => deck.querySelector(s);
  const current = (k) => get(`[data-${k}][aria-pressed=true]`).dataset[k];
  const film = [...deck.querySelectorAll(".film img")];
  const rail = get("#frames");
  const play = get(".play");
  const limited = matchMedia("(prefers-reduced-motion: reduce)");
  let timer, trace, pivot, pos;
  function stop() {
    clearTimeout(timer);
    timer = undefined;
    play.textContent = limited.matches ? "Next frame" : "Play slowly";
  }
  function show(i) {
    pos = i;
    const [picture, , ms] = trace[pos];
    film.forEach((frame, j) => (frame.hidden = j !== picture));
    [...rail.children].forEach((button, j) =>
      button.setAttribute("aria-pressed", String(j === pos)),
    );
    const tag =
      pos === 0
        ? "Start"
        : pos === pivot
          ? "F8 received"
          : pos < pivot
            ? "Parking"
            : picture > 3
              ? "Still parking"
              : picture === 0
                ? "Restored"
                : "Returning";
    get("#point").textContent =
      `${tag} · ${ms.toFixed(1)} ms for frame ${picture}`;
  }
  function pick() {
    stop();
    const row = raw.motion[current("seat")][current("client")];
    const trial = row.trials[current("policy")];
    const done = trial?.ready;
    const before = trial?.before ?? row.trials[row.order[0]].before;
    pivot = done ? before.length : Infinity;
    trace = [row.first, ...before, ...(trial?.after ?? [])];
    rail.replaceChildren(
      ...trace.map(([n], i) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = n;
        b.setAttribute(
          "aria-label",
          `Step ${i + 1} of ${trace.length}: picture ${n}`,
        );
        if (i === pivot) b.className = "pivot";
        if (i > pivot && n > 3) b.className = "overrun";
        b.onclick = () => {
          stop();
          show(i);
        };
        return b;
      }),
    );
    get("#verdict").textContent = done
      ? `${trial.elapsed.toFixed(2)} ms from F8 receipt to verified return · ${trial.after.length} frames · ${(trial.after.reduce((sum, f) => sum + f[4], 0) / 1048576).toFixed(2)} MiB`
      : "Stopped before F8. Only the two verified images are shown. Try Xvfb to inspect a completed run.";
    show(done ? pivot : trace.length - 1);
  }
  for (const b of deck.querySelectorAll(".pick button"))
    b.onclick = () => {
      for (const other of b.parentElement.children)
        other.setAttribute("aria-pressed", String(other === b));
      pick();
    };
  function next() {
    show(pos + 1);
    if (pos === trace.length - 1) {
      stop();
      return;
    }
    timer = setTimeout(
      next,
      pos === pivot
        ? 760
        : Math.max(160, Math.min(650, trace[pos + 1][2] * 10)),
    );
  }
  play.onclick = () => {
    if (limited.matches) {
      show((pos + 1) % trace.length);
      return;
    }
    if (timer) {
      stop();
      return;
    }
    show(0);
    play.textContent = "Pause";
    timer = setTimeout(next, 300);
  };
  limited.addEventListener("change", stop);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
  });
  pick();
})();
