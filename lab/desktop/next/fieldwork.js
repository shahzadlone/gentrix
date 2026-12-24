
{
  const path = raw.handoff;
  const names = { electron: 'Electron', gpui: 'GPUI', gtk: 'GTK 4', qt: 'Qt Quick', rune: 'Rune' };
  const stops = ['Start', '125%', 'Return', '200%', 'Unplug B', 'Restore B', 'Finish'];
  const panels = all('.panels > div');
  const ratios = s => s.sample.work?.dpr ? `${s.sample.work.dpr}×` : 'No viewport';
  function showStop(i) {
    const stage = path.common.trials[0].stages[i];
    all('.stops button').forEach((b, k) => b.setAttribute('aria-pressed', k === i));
    panels[0].classList.toggle('active', stage.output === 'A');
    panels[1].classList.toggle('active', stage.output === 'B');
    panels[1].classList.toggle('unplugged', i === 4);
    panels[1].firstElementChild.textContent = i === 4 ? 'B · offline' : `B · ${i < 3 ? 125 : i === 3 ? 200 : 150}%`;
    $('.journey output').textContent = `Stop ${i + 1} of 7 · ` + (i === 4 ? 'B disabled. The window returned to A with focus.' : i === 5 ? 'B enabled. The window stayed on A until moved to B.' : `Window on ${stage.output} at ${stage.scale * 100}%.`);
    const rows = path.common.trials.map(t => {
      const row = document.createElement('tr');
      const s = t.stages[i];
      const other = [...path.xft.trials, ...path.switched.trials].find(c => c.client === t.client);
      const checks = [s.work, s.review].filter(r => r?.same_document && r.profile_marker && r.draft_ok).length;
      for (const text of [names[t.client], ratios(s), other ? ratios(other.stages[i]) : '—', `${checks}/2`]) {
        const cell = document.createElement('td');
        cell.textContent = text;
        row.append(cell);
      }
      return row;
    });
    $('.journey tbody').replaceChildren(...rows);
  }
  stops.forEach((name, index) => {
    const b = document.createElement('button');
    b.textContent = name;
    b.onclick = () => showStop(index);
    $('.stops').append(b);
  });
  showStop(3);
}
