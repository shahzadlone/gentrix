(() => {
  const board = document.querySelector("#handoff-lab");
  const el = (q) => board.querySelector(q);
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const events = Object.values(raw.focus.checked).flatMap((batch) =>
    Object.values(batch),
  );
  const labels = {
    x: "Switch to Review",
    y: "Review, then Ridge",
    z: "Park, then recover",
  };
  const explanation = {
    "wrong pane":
      "The broker forwarded the old key to Review. The new target never asked for it.",
    "old writer":
      "The pane name matched, but this is a new turn at the keyboard. The old edit slipped through.",
    refused:
      "The late key did not reach either composer. A real product must keep an unresolved edit visible to its author.",
    applied:
      "Ridge acknowledged the edit before navigation. Nothing was replayed into the new view.",
  };
  let timer;
  function show(animate) {
    clearTimeout(timer);
    const key = el("[data-scenario][aria-pressed=true]").dataset.scenario;
    const policy = el("[data-policy][aria-pressed=true]").dataset.policy;
    const values = events
      .map((r) => r.keys?.find(([p, k]) => key === k && p === policy))
      .filter(Boolean);
    const result = values[0][2];
    const agree = values.filter((r) => r[2] === result).length;
    const switched = key === "x";
    const token = el(".packet");
    const left = el(".ridge"),
      right = el(".review");
    token.getAnimations().forEach((a) => a.cancel());
    token.textContent = key;
    board.dataset.result = result;
    el(".sequence").textContent =
      (policy === "drain" ? "Save → " : "Hold → ") +
      labels[key] +
      (policy === "drain" ? "" : " → Deliver");
    el(".finding").textContent = explanation[result];
    el(".agree").textContent = `${agree} / ${events.length} runs · ${result}`;
    left.classList.toggle("current", !switched);
    right.classList.toggle("current", switched);
    left.querySelector("small").textContent = switched
      ? "Origin"
      : "Current · new writer";
    right.querySelector("small").textContent = switched
      ? "Current"
      : "Other pane";
    for (const target of [left, right])
      target.querySelector("b").textContent = "";
    const finish = () => {
      if (result !== "refused")
        (result === "wrong pane" ? right : left).querySelector(
          "b",
        ).textContent = key;
    };
    if (!animate || reduced.matches) return finish();
    const delta =
      (right.getBoundingClientRect().left - left.getBoundingClientRect().left) /
      2;
    const destination =
      result === "refused" ? 0 : result === "wrong pane" ? delta : -delta;
    token.animate(
      [
        { transform: `translateX(${-delta}px)` },
        { transform: "translateX(0)", offset: 0.38 },
        { transform: "translateX(0)", offset: 0.63 },
        { transform: `translateX(${destination}px)` },
      ],
      { duration: 950, easing: "ease-in-out" },
    );
    timer = setTimeout(finish, 950);
  }
  board.addEventListener("click", (e) => {
    const button = e.target.closest("button");
    if (!button) return;
    if (button.hasAttribute("aria-pressed"))
      for (const b of button.parentElement.querySelectorAll("button"))
        b.setAttribute("aria-pressed", String(b === button));
    show(true);
  });
  show(false);
})();
