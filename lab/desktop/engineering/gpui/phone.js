;(() => {
  const el = selector => document.querySelector('.travel ' + selector);
  const steps = [
    ['Live · viewing from phone', 'Lose signal', 'Pick up where you left off', 'The notification opens the exact conversation. The home computer keeps its layout and keyboard. Edit the local draft if you like.'],
    ['Offline · last seen 12s ago', 'Reconnect', 'Keep writing, not sending', 'This is a cached view. The phone can edit the draft but cannot grant itself control, approve, paste or submit. The home computer keeps working.'],
    ['Live · conversation changed', 'Review draft', 'Read what changed first', 'While the phone was away, the desktop ran the checks. The draft is still private. Reconnecting did not send it.'],
    ['Review · not sent', 'Simulate send', 'Confirm the target', 'This draft may no longer make sense. Revise it or go back. Simulate losing the reply after sending to the same Home → Ridgeline → Gents session.'],
    ['Delivery unknown · do not resend', 'Check history', 'A lost receipt is not a failed send', 'A raw terminal cannot promise a receipt. For a structured agent request, ask the original owner for the operation’s result. No automatic retry.'],
    ['Recorded once · home confirmed', 'Walk again', 'Resume without duplication', 'This walkthrough assumes a matching structured receipt. If none exists, leave delivery unknown. The terminal experiment below used a separate file to count effects, not an agent service.']
  ];
  let current = 0;
  function show(i) {
    current = i;
    const [status, action, title, text] = steps[i];
    el('.signal').textContent = status;
    el('.signal').classList.toggle('caution', i === 1 || i === 4);
    el('.travel-note h3').textContent = `${i+1} / ${steps.length} · ${title}`;
    el('.travel-note p').textContent = text;
    el('.history').hidden = i >= 2;
    el('.new-reply').hidden = i < 2;
    el('[data-prev]').disabled = i === 0 || i >= 4;
    el('[data-next]').textContent = action;
    const draft = el('textarea');
    draft.readOnly = i >= 4;
    el('label').textContent = i >= 4 ? 'Submitted text · simulation' : 'Private draft · this demo only';
    el('[data-next]').disabled = i === 3 && !draft.value.trim();
  }
  function move(i) {
    show(i);
    el('.handset').scrollIntoView({block: 'nearest'});
  }
  el('[data-next]').onclick = () => move((current + 1) % steps.length);
  el('[data-prev]').onclick = () => move(current - 1);
  el('textarea').oninput = () => { if (current === 3) show(current); };
  show(0);
  for (const row of raw.roaming) {
    const button = document.createElement('button');
    button.textContent = `${row.one_way_ms * 2} ms`;
    el('.switch').appendChild(button);
    button.onclick = () => {
      for (const b of el('.switch').children) b.setAttribute('aria-pressed', b === button);
      const echoes = [...row.echo_ms].sort((a,b) => a-b);
      el('.reading').textContent = `${Math.round((echoes[2]+echoes[3])/2)} ms median key echo · ${Math.round(row.reconnect_ms)} ms to reconnect and read.`;
    };
  }
  el('.switch').children[2].click();
})();
