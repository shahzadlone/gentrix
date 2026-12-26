(() => {
  const bundle = document.querySelector("#compare");
  const captions = ["Long title", "East and west", "Status symbols"];
  const groups = document.querySelectorAll(".a-pick");
  const pictures = [...document.querySelectorAll("#z-img img")];
  const rail = document.querySelector("#z-frames");
  const play = document.querySelector("#z-play");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  const opts = { client: "qt", seat: "gpu", pair: "0", arm: "trim" };
  let position, timer, path;
  function stop() {
    clearTimeout(timer);
    timer = undefined;
    play.textContent = reduce.matches ? "Next picture" : "Play slowly";
  }
  function frameAt(i) {
    position = i;
    const [image, , , delay] = path[i];
    pictures.forEach((im, j) => (im.hidden = j !== image));
    Array.from(rail.children).forEach((b, j) =>
      b.setAttribute("aria-pressed", String(i === j)),
    );
    const note =
      i === 0
        ? "Start"
        : i === 1
          ? "F8 received"
          : image === 0
            ? "Split restored"
            : "Late zoom frame";
    $("#z-now").textContent =
      `${note} · step ${image} · ${delay.toFixed(1)} ms`;
  }
  function next() {
    frameAt(position + 1);
    if (position === path.length - 1) {
      stop();
      return;
    }
    timer = setTimeout(next, position === 1 ? 850 : 300);
  }
  play.onclick = () => {
    if (reduce.matches) {
      frameAt((position + 1) % path.length);
      return;
    }
    if (timer) {
      stop();
      return;
    }
    frameAt(0);
    play.textContent = "Pause";
    timer = setTimeout(next, 300);
  };
  reduce.addEventListener("change", stop);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
  });
  function trace() {
    stop();
    const t = raw.zoom[opts.seat][opts.client].arms[opts.arm];
    path = t.steps;
    rail.replaceChildren(
      ...path.map(([image], i) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = i === 1 ? "F8" : image;
        b.setAttribute(
          "aria-label",
          `Picture ${image} · ${i + 1} of ${path.length}`,
        );
        if (i > 1 && image !== 0) b.className = "late";
        b.onclick = () => {
          stop();
          frameAt(i);
        };
        return b;
      }),
    );
    $("#z-log").textContent =
      t.phase === "complete"
        ? `${t.echo} ms for the key · ${t.return} ms after releasing the writer · ${t.total} ms total`
        : `Key received in ${t.echo} ms. No verified ${t.phase} after F8. Only confirmed pictures are shown.`;
    frameAt(1);
  }
  function labels() {
    const { seat, client, pair } = opts;
    const n = Number(pair),
      row = raw.stream[seat][client];
    const targets = [
      [7, 9],
      [3, 11],
      [5, 13],
    ][n];
    const counts = [
      n === 0 ? row.identity[0] : row.differences[1 + n],
      row.identity[n + 1],
    ];
    for (const [i, box] of [
      ...document.querySelectorAll(".name-proof"),
    ].entries()) {
      const img = box.querySelector("img");
      img.src = $(`#sheet-${seat}-${client}`).src;
      img.style.transform = `translateY(-${(targets[i] * 100) / 15}%)`;
      img.alt = `${raw.names[client]} · ${captions[n]} ${i ? "with a leading identifier" : "without a leading identifier"}`;
      const status = box.querySelector("output");
      status.classList.toggle("warn", !counts[i]);
      status.textContent = counts[i]
        ? `${counts[i]} different pixels`
        : "Identical title crops";
    }
  }
  function update(key) {
    for (const g of groups)
      for (const b of g.children)
        b.setAttribute(
          "aria-pressed",
          String(b.value === opts[g.dataset.option]),
        );
    if (!key || key === "client") {
      for (const view of bundle.querySelectorAll("[data-profile]"))
        view.hidden = view.dataset.profile !== opts.client;
    }
    if (key !== "pair") trace();
    if (key !== "arm") labels();
  }
  for (const group of groups)
    for (const b of group.children)
      b.onclick = () => {
        const k = group.dataset.option;
        if (opts[k] !== b.value) {
          opts[k] = b.value;
          update(k);
        }
      };
  update();
})();
