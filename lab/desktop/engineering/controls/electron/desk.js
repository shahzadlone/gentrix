const byId = id => document.getElementById(id);
const modes = document.body.classList;
const agents = byId("agents");
const codex = agents.querySelector(".codex");
const omp = agents.querySelector(".omp");
codex.classList.add("active");

byId("inbox").onclick = event => {
  const attention = agents.classList.toggle("attention");
  event.currentTarget.setAttribute("aria-pressed", attention);
  codex.firstChild.data = attention ? "Codex needs you" : "Codex";
  omp.firstChild.data = attention ? "OMP ready" : "OMP";
};
byId("theme").onclick = event => {
  event.currentTarget.textContent = modes.toggle("iris") ? "Iris" : "Source";
};
byId("resize").onclick = () => {
  byId("ratio").textContent = modes.toggle("wide") ? "68:32" : "50:50";
};
byId("park").onclick = event => {
  event.currentTarget.textContent = modes.toggle("parked") ? "Recover" : "Park tab";
};
let index = 0;
window.addEventListener("keydown", event => {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  if (event.key === "k") {
    index = (index + 1) % 16;
    byId("playhead").style.transform = `translateX(${14 * index}px)`;
  }
  if (event.key !== "j") return;
  const next = modes.toggle("next");
  codex.classList.toggle("active", !next);
  omp.classList.toggle("active", next);
});
