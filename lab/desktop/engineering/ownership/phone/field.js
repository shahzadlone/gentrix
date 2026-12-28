(() => {
  const get = id => document.getElementById(id);
  const draft = get('sample');
  const checks = [
    'On-screen keyboard leaves the caret visible',
    'External keyboard returns to the same selection',
    'Composed or dictated words appear only once',
    'Switching apps hides the draft until I reopen it',
    'Lock and unlock preserve the unsent draft',
    'Rotation or zoom keeps controls reachable',
    'VoiceOver or TalkBack reads labels and skips hidden text',
    'Low power mode still allows editing and returning',
  ];
  const choices = checks.map((title, i) => {
    const row = document.createElement('fieldset');
    const label = document.createElement('legend');
    label.textContent = title;
    row.append(label);
    const entries = ['Untested', 'Passed', 'Issue'].map((name, n) => {
      const item = document.createElement('label');
      const option = document.createElement('input');
      option.type = 'radio'; option.name = 'check-' + i; option.value = name; option.checked = n === 0;
      option.onchange = invalidate;
      item.append(option, name);
      row.append(item);
      return option;
    });
    get('field-checks').append(row);
    return entries;
  });
  function invalidate() {
    get('share-field').hidden = true;
    get('report-state').textContent = '';
  }
  function display(data) {
    const frames = [...data.frames].sort((a,b) => a-b);
    const middle = Math.floor(frames.length/2);
    const median = frames.length % 2 ? frames[middle] : (frames[middle-1] + frames[middle])/2;
    get('frames').textContent = frames.length ? median + ' ms' : '—';
    get('preedit').textContent = data.compositions;
    get('hides').textContent = data.hides;
    invalidate();
  }
  const probe = observeEditor(draft, get('edit-area'), get('covered'), get('unveil'), display);
  draft.addEventListener('input', () => {get('shield').disabled = !draft.value; invalidate()});
  get('shield').onclick = () => { probe.hide(); get('unveil').focus(); };
  get('reset').onclick = () => {
    choices.forEach(group => group[0].checked = true);
    get('shield').disabled = true;
    get('observations').value = '';
    probe.clear();
    get('report-state').textContent = 'Test cleared.';
  };
  const summary = get('observations');
  get('summary-button').onclick = () => {
    const s = probe.stats;
    summary.value = ['Gentrix · offline device observations',
      `Median to second frame: ${get('frames').textContent} (${s.frames.length} samples)`,
      `Input events: ${s.inputs} · Compositions: ${s.compositions} · Hides: ${s.hides}`,
      ...choices.map((group, i) => `${group.find(item => item.checked).value}: ${checks[i]}`)].join('\n');
    get('share-field').hidden = false;
    get('report-state').textContent = 'Review before copying.';
    summary.focus();
  };
  get('copy-field').onclick = async () => {
    try {
      await navigator.clipboard.writeText(summary.value);
      get('report-state').textContent = 'Copied without your draft.';
    } catch {
      summary.focus(); summary.select();
      get('report-state').textContent = 'Use your device’s Copy action.';
    }
  };
})();
