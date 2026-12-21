
// Switch the client without changing the step, or walk one client end to end.
const choices = all('[data-client]');
const phases = all('[data-phase]');
let host = 'qt', phase = 0, advance;
function selectScene(name, step) {
  host = name;
  phase = step;
  for (const button of choices) button.setAttribute('aria-pressed',button.dataset.client === host);
  for (const [i, button] of phases.entries()) button.setAttribute('aria-pressed', i === phase);
  for (const shot of all('[data-shot]')) shot.hidden = shot.dataset.shot !== `${host}-${phase}`;
  $('#story').textContent = `${phase + 1} / ${phases.length}   ·   ${raw.names[host]}   ·   ${phases[phase].dataset.phase}`;
  $('#prior').disabled = !phase;
  $('#next').disabled = phase === phases.length-1;
}
function pauseTour() {
  clearInterval(advance);
  advance = null;
  $('#tour').textContent = 'Play tour';
}
for (const button of choices) button.onclick = () => {pauseTour(); selectScene(button.dataset.client, phase);};
phases.forEach((button, i) => { button.onclick = () => {pauseTour(); selectScene(host, i);}; });
$('#prior').onclick = () => {pauseTour(); selectScene(host, phase-1);};
$('#next').onclick = () => {pauseTour(); selectScene(host, phase+1);};
$('#tour').onclick = () => {
  if (advance) return pauseTour();
  if (phase === phases.length-1) selectScene(host, 0);
  $('#tour').textContent = 'Pause tour';
  advance = setInterval(() => {
    selectScene(host, phase+1);
    if (phase === phases.length-1) pauseTour();
  }, 4000);
};
$('#shots').addEventListener('click', pauseTour);
document.addEventListener('visibilitychange', () => {if (document.hidden) pauseTour();});
selectScene(host, phase);
