// This cooperative fixture knows its own one-field note. Never read other sites.
const token = localStorage.getItem('profile') || crypto.randomUUID();
localStorage.setItem('profile', token);
const bar = document.querySelector('header');
bar.querySelector('code').remove();
let revision = 8;
function action(title, offset, run) {
  const button = document.createElement('button');
  button.style.cssText = `position:absolute;top:13px;left:${offset}px;width:110px;padding:6px;`;
  button.textContent = title;
  button.onclick = run;
  bar.appendChild(button);
}
const messages = {
  kept: 'Saved a private copy', interrupted: 'Copy interrupted · previous version kept',
  target: 'Request a new approval', identity: 'Different note · not restored',
  stale: 'Revision changed · not restored', busy: 'Edited here · not overwritten',
  restored: 'Saved copy restored · still unsaved', missing: 'No saved copy',
};
async function journal(action) {
  const input = $('draft');
  const request = { action, role, id, token, revision, field: input.id };
  if (action === 'keep') request.draft = input.value;
  else request.empty = !input.value;
  const response = await fetch('/draft', { method: 'POST', body: JSON.stringify(request) });
  const result = await response.json();
  let status = result.status;
  if (status === 'restored') {
    if (revision !== request.revision) status = 'stale';
    else if (input.value) status = 'busy';
    else input.value = result.draft;
  }
  $('status').textContent = messages[status];
  report(status);
}
action('Keep copy', 170, () => journal('keep'));
action('Restore', 290, () => journal('restore'));
action('Revision 8', 410, event => {
  revision = revision === 8 ? 9 : 8;
  event.target.textContent = `Revision ${revision}`;
  report(`revision-${revision}`);
});
// A bounded burst on the clicked renderer main thread distinguishes the two
// guests from each other and from any spare or shell renderer in the same tree.
document.querySelector('figure').onclick = () => {
  const end = performance.now() + 400;
  while (performance.now() < end) {}
  report('pulse');
};
