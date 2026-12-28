(() => {
  const editor = document.getElementById('text');
  const tools = document.createElement('div');
  const footer = document.querySelector('footer');
  const compose = document.getElementById('compose');
  const nav = document.querySelector('nav');
  tools.append(...compose.childNodes);
  const veil = document.createElement('section');
  veil.hidden = true;
  veil.innerHTML = '<strong>Draft hidden</strong><p>Review it here before reconnecting.</p><button>Show draft</button>';
  const measures = document.createElement('small');
  measures.style.display = 'block';
  measures.style.marginTop = '12px';
  compose.append(tools, veil);
  footer.before(measures);
  let start, ack, reviewAt, reviewTime, targetAt, targetTime;
  function display(stats) {
    measures.textContent = 'Frames: ' + stats.frames.join(', ') + ' ms' +
      (ack != null ? ' · Reply: ' + ack + ' ms' : '');
  }
  window.addEventListener('blur', pause);
  const local = observeEditor(editor, tools, veil, veil.querySelector('button'), display);
  // A pending reference belongs to this device. Keep the lookup reachable
  // even if a sibling tab submitted while this editor's draft was covered.
  const visibility = new MutationObserver(() => {
    if (!compose.hidden && document.hidden) local.hide();
    nav.hidden = !compose.hidden && !veil.hidden;
  });
  for (const node of [compose, veil]) {
    visibility.observe(node, {attributes: true, attributeFilter: ['hidden']});
  }
  // Measure before the target's click handler can change Review into Send.
  const action = document.getElementById('main');
  nav.addEventListener('click', event => {
    if (event.target !== action) return;
    if (action.textContent === 'Review note') {
      reviewAt = performance.now();
      targetAt = null;
      ack = null;
    } else if (action.textContent === 'Send note') {
      start = performance.now();
      reviewTime = start - reviewAt;
    }
  }, true);
  // Compare target-phase ordering with the ancestor clock on the old WebView.
  action.addEventListener('click', () => {
    if (action.textContent === 'Send note') targetAt = performance.now();
  }, true);
  const headline = document.getElementById('headline');
  new MutationObserver(() => {
    if (start != null && headline.textContent === 'Saved on Home') {
      const end = performance.now();
      ack = Math.round(end - start);
      targetTime = Math.round(end - targetAt);
      start = null;
      display(local.stats);
      if (targetAt != null) {
        measures.textContent += ' · Review: ' + Math.round(reviewTime) + ' ms · Target: ' + targetTime + ' ms';
      }
    } else if (headline.textContent !== 'Sending once') {
      start = null;
    }
  }).observe(headline, {childList: true});
})();
