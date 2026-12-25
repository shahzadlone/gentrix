(() => {
  const board = document.querySelector("#split-lab");
  const find = (selector) => board.querySelector(selector);
  const selected = (key) =>
    find(`[data-${key}][aria-pressed=true]`).dataset[key];
  let step = 1;
  function draw() {
    const client = selected("desk"),
      seat = selected("seat"),
      arm = selected("arm");
    const rows = raw.hit[seat][client].samples.filter((row) => row[0] === arm);
    const [, from, to, x, y, pre, post, echo, delay, read] = rows[step];
    const plane = find(".plane");
    const exact = echo && echo[0] === x && echo[1] === y;
    const known = pre !== null && pre === post;
    const side = (w) => (x - 224 < w ? "Ridgeline" : "Review");
    const disagreement = known && side(pre) !== side(to);
    plane.style.setProperty("--current", ((pre ?? from) / 1120) * 100 + "%");
    plane.style.setProperty("--issued", (to / 1120) * 100 + "%");
    plane.style.setProperty("--tap", ((x - 224) / 1120) * 100 + "%");
    plane.style.setProperty("--height", ((y - 60) / 448) * 100 + "%");
    plane.classList.toggle("unknown", !known);
    board.classList.toggle("risk", disagreement || !known || !exact);
    find(".stamp").textContent = `${step + 1} / 6   ·   ${from} → ${to} px`;
    const title = !exact
      ? "No exact echo"
      : !known
        ? "The boundary is uncertain"
        : disagreement
          ? `Visible: ${side(pre)} · Requested: ${side(to)}`
          : `Both point to ${side(pre)}`;
    const note = !exact
      ? "Do not guess the click target."
      : !known
        ? "The two reads did not confirm one split. Withhold the action."
        : disagreement
          ? "Using the newest layout would switch the target."
          : pre === to
            ? "The requested position was already visible."
            : "The split was still moving, but this point stayed outside its path.";
    find("[role=status] h3").textContent = title;
    find("[role=status] p").textContent =
      `${note} Press at ${delay.toFixed(2)} ms · second read at ${read.toFixed(2)} ms.`;
    plane.setAttribute(
      "aria-label",
      `Split ${pre ?? "unclear"} before, ${post ?? "unclear"} after. Requested ${to}. Press at ${x - 224} relative to the left pane.`,
    );
  }
  board.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.hasAttribute("aria-pressed")) {
      for (const other of button.parentElement.children)
        other.setAttribute("aria-pressed", String(button === other));
    } else step = (step + (button.matches(".next") ? 1 : 5)) % 6;
    draw();
  });
  draw();
})();
