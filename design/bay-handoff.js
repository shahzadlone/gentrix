'use strict';

// One isolated fixture for the lifetime of this page. Closing the sheet never
// rolls back a retirement, discards a draft or commits a pending confirmation.
window.openBayHandoff = (() => {
  const owner = '87b24c6ad2ec4ddf95b83ef018677a19';
  const files = [
    ['M', 'src/pulse.ts', 'Modified'], ['A', 'test/pulse.ts', 'Staged'],
    ['?', 'pulse.svg', 'Untracked'], ['M', 'NOTES.md', 'Modified'],
  ];
  const history = {
    OMP: ['53c9a8b2', 'Can we keep the chart steady between samples?', 'I pinned the scale to 80 ms and saved the last minute as pulse.svg.'],
    Pi: ['aa9061ed', 'What happens when a sample is missing?', 'The line breaks at the gap. I staged a regression test in test/pulse.ts.'],
  };
  const initial = () => ({
    phase: 'source', file: 2, adapter: 'OMP', saved: false,
    draft: 'Keep the 80 ms scale. Check the night run before merging.',
    archive: 'aurora-08.bay',
  });
  let sample = initial();
  let edited = false;
  window.addEventListener('beforeunload', e => {
    if (edited) { e.preventDefault(); e.returnValue = true; }
  });

  function chart() {
    const trace = 'M0 41 12 42 19 36 30 39 40 31 46 33 53 14 61 24 69 21 77 35 91 39 99 32 116 34 123 27 133 35 144 38 153 31 162 36 175 32 182 39 196 35 204 28 213 29 222 9 232 19 241 15 252 27 266 31 278 26 292 32 303 28 315 31';
    return `<div class="bay-plot"><span>Latency · p95</span><strong>41 ms</strong>
      <svg role="img" aria-label="Last minute of latency, ending at 41 milliseconds" viewBox="0 0 320 64" preserveAspectRatio="none">
        <defs><linearGradient id="bayFill" x2="0" y2="1"><stop stop-color="currentColor" stop-opacity=".4"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/></linearGradient>
        </defs>
        <path d="M0 16H320M0 32H320M0 48H320" opacity=".16" stroke-dasharray="2 4"/>
        <path d="${trace}V64H0Z" fill="url(#bayFill)" stroke="none"/><path d="${trace}"/>
        <circle cx="315" cy="31" r="3" fill="currentColor"/>
      </svg></div>`;
  }

  function preview(editing) {
    switch (sample.file) {
      case 0: return '<code>export function scale(ms) {<del>− return ms / peak;</del><ins>+ return ms / 80;</ins>}</code>';
      case 1: return '<code><ins>+ test("missing sample", () =&gt; {<br>+ &nbsp;expect(point(null)).toBeNull();<br>+ });</ins></code>';
      case 2: return chart();
      case 3: return editing ? `<textarea aria-label="NOTES.md draft" spellcheck="false">${esc(sample.draft)}</textarea>` : `<code>${esc(sample.draft)}</code>`;
    }
  }

  function workspace({ source, target, live, jobs, editing }) {
    const [id, prompt, answer] = history[sample.adapter];
    const runtime = target ? 'Lab · msb-f032' : source ? 'Studio · msb-a719' : 'Cold disk · read only';
    const [, name, kind] = files[sample.file];
    return `<div class="bay-desk">
      <div class="bay-bar">${icon('cube')}<strong>aurora</strong><code>${icon('branch')}feat/pulse</code><small>${runtime}</small></div>
      <div class="bay-files">
        <div class="bay-tree"><small>Changes · ${sample.saved ? '4' : '3 + draft'}</small>
          ${files.map(([flag, path], i) => `<button data-bay-file="${i}" aria-pressed="${i === sample.file}"><span>${i === 3 && !sample.saved ? '●' : flag}</span>${path}</button>`).join('')}
        </div>
        <div class="bay-file"><small>${icon('file')}${name}<span>${sample.file === 3 ? sample.saved ? 'Saved' : 'Unsaved' : kind}</span></small>${preview(editing)}</div>
      </div>
      <div class="bay-console"><div class="bay-line">${icon('Terminal')}<code>/work/aurora</code><small>${jobs ? '2 jobs running' : live ? 'New terminal · 0 jobs' : 'Terminal closed'}</small></div>
        ${jobs ? '<code><b>$</b> pnpm dev <span>localhost:4173</span><br><b>$</b> pnpm test --watch <span>18 passed</span></code>' : live ? '<code><b>$</b> git status -sb<br>## feat/pulse <span>4 changes</span></code>' : '<code>Preview server and test watcher stopped.<br>No process state on disk.</code>'}
      </div>
      <div class="bay-history"><div class="bay-line">
        ${Object.keys(history).map(adapter => `<button data-bay-history="${adapter}" aria-pressed="${sample.adapter === adapter}">${icon('harness:' + adapter)}${adapter}</button>`).join('')}
        <small>${sample.adapter === 'OMP' && live ? target ? 'Reopened' : 'Active' : 'History'} · ${id}</small>
      </div><div class="bay-turn"><b>You</b><span>${prompt}</span><b>${sample.adapter}</b><span>${answer}</span></div></div>
    </div>`;
  }

  const action = (key, label, style = '') => `<button data-bay-action="${key}" class="${style}">${label}</button>`;
  const item = (glyph, label, desc) => `<div class="bay-item">${icon(glyph)}<div><strong>${label}</strong><small>${desc}</small></div></div>`;
  const moveTo = `<code>aurora · g8 → Lab</code><code>${owner}</code>`;
  const manifest = `<details><summary>What’s in the archive?</summary>
    <small>4 GiB guest disk, private home, Git checkout and index, untracked files, transcripts and attachments. Includes the pinned image and profile, guest settings, entry command, CPU and memory sizes, and both native session IDs and working directories.</small>
    <small>Excludes RAM, processes, sockets, host environment, folder bindings, approvals and grants. Guest files can still contain secrets. Keep the key separate.</small></details>`;

  function panel(question, inbox) {
    const { phase, saved, archive } = sample;
    const sheet = (step, title, copy, body, buttons) => `<div class="bay-step">${step}</div><h3 tabindex="-1">${title}</h3><p>${copy}</p><div class="bay-list">${body}</div><div class="bay-actions">${buttons}</div>`;
    const next = (key, text) => action(key, text, 'bay-next');
    const cancel = action('cancel', 'Cancel');
    const yes = (key, text) => action(key, text, 'bay-confirm');
    if (question === 'reset') return sheet('Sample only', 'Reset this handoff?', 'Discard this run, including its draft, job state, archives and any retirement or import receipt.',
      item('undo', 'Back to Studio', 'This starts a new example. A real retired source cannot be reset or reopened.'), cancel + yes('confirm-reset', 'Reset sample'));
    if (question === 'stop') return sheet('Confirm stop', 'Stop aurora on Studio?', 'All work inside this sandbox will stop. Other spaces and the Studio host stay up.',
      item('Terminal', '2 jobs will end', 'pnpm dev and pnpm test --watch. The terminal, open sockets and RAM are lost.') +
      item('agent', 'OMP will close', 'Record the active conversation and cwd. Pi history stays on disk.') +
      item('Changes', '4 changes saved · 0 unsaved', 'Keep the index, working tree and untracked file. No commit or push.'), cancel + yes('confirm-stop', 'Stop on Studio'));
    if (question === 'retire') return sheet('Confirm ownership change', 'Retire Studio permanently?', 'Studio keeps the cold disk, but can never reopen aurora or send it to a different owner.',
      item('shield', 'One destination only', moveTo) + item('cube', 'No writer during transfer', 'Retire generation 7 before sealing the move. Only this Lab registry can accept generation 8.') +
      item('inbox', 'Backup verified', 'A backup restores only as a new independent ID. It cannot undo retirement.'), cancel + yes('confirm-retire', 'Retire Studio'));

    switch (phase) {
      case 'source': return sheet('01 / Prepare', 'Move the whole sandbox', 'Bring aurora to Lab with its files and native conversations. This is a cold move, not a live session transfer.',
        item('agent', 'OMP active · Pi history', 'Inspect either conversation or select a changed file on the workspace.') +
        item('Changes', saved ? '4 changes saved' : '3 changes · 1 unsaved draft', 'Changes stay private on the guest disk.') +
        item('Terminal', '2 jobs running', 'Stop the sandbox before backing it up. Restart jobs separately on Lab.'), next('review', 'Review move →'));
      case 'review': return sheet('02 / Preflight', 'Check Studio → Lab', 'One sandbox only. The active OMP session, terminal, preview server and test watcher will stop.',
        item('shield', 'Lab owner matched · ID free', `<code>${owner}</code>No registration, tombstone or receipt.`) +
        item('check', 'Compatible · 24 GiB free', 'Linux / KVM · x86_64 · image and profile present. Same private key delivered separately.') +
        item(saved ? 'check' : 'edit', saved ? '4 changes · no unsaved drafts' : 'Save NOTES.md before stopping', saved ? 'Guest files saved. Git changes stay uncommitted.' : 'The editor buffer is not on the guest disk.') + manifest,
        action('back', 'Back') + (saved ? next('stop', 'Review stop →') : next('save', 'Save draft')));
      case 'stopped': return sheet('03 / Backup', 'Studio is stopped', 'The disk is cold. Studio still owns generation 7. Nothing has moved yet.',
        item('Recorded', 'Conversations recorded', 'Native OMP and Pi history · /work/aurora') +
        item('shield', 'Create aurora-backup.bay', 'Export to private storage, then authenticate the full encrypted stream and check every object.') +
        item('layers', 'Independent recovery only', 'Restore a backup under a fresh ID, never as a second writer of aurora.') + manifest,
        next('backup', 'Back up & verify'));
      case 'backed': return sheet('04 / Ownership', 'Backup verified', 'aurora-backup.bay · 1.3 GiB · AES-256-GCM. Every object and the end of the stream checked. Not a boot test.',
        item('Recorded', 'Studio still owns aurora · g7', 'Stopped · disk retained · 4 saved changes') +
        item('server', 'Destination rechecked', moveTo) +
        item('shield', 'A move is irreversible', 'The move archive can only go to Lab. It cannot be restored as a fork.'), next('retire', 'Review retirement →'));
      case 'retired': return sheet('05 / Cold transfer', 'Studio retired', 'Generation 7 is fenced off. Neither machine can open aurora yet.',
        item('shield', 'Retirement recorded', 'Source disk retained. No rollback or retargeting.') +
        item('cube', 'Seal the move for Lab', moveTo) +
        item('inbox', archive, 'Publish encrypted bytes, copy to Lab and verify there before importing.'),
        action('interrupt', 'Interrupt output') + next('transfer', 'Transfer & verify'));
      case 'failed': return sheet('Recovery / Publication', 'No move archive found', 'Output was interrupted after retirement. No automatic retry. The verified backup is not a move.',
        item('Waiting', 'Studio remains retired', 'Keep the tombstone and cold disk. Do not start the source.') +
        item('server', 'Repeat the same move', moveTo) +
        item('file', 'New output · aurora-08-b.bay', 'The original output is absent. Use an unused name, then copy and verify on Lab.'), next('retry-move', 'Retry move to Lab'));
      case 'verified': return sheet('06 / Import', 'Verified on Lab', 'The entire move archive arrived intact. Studio is retired. No guest is running.',
        item('shield', archive, '1.3 GiB · authenticated end and SHA-256 object checks passed.') +
        item('Recorded', 'Owner and generation matched', moveTo) +
        item('Offline', 'Restore with networking off', 'Validate the pinned image and profile. Boot offline for native restore, then stop before registration.'),
        action('interrupt-import', 'Interrupt import') + next('restore', 'Restore offline'));
      case 'importing': return sheet('Recovery / Importing', 'Import interrupted', 'Lab reserved the disk but has not committed the project. Open is blocked. No automatic retry.',
        item('shield', 'Studio retired · keep both records', 'Keep the tombstone and private Lab receipt.') +
        item('file', archive, 'Use this exact verified archive again, not a fresh move or a backup.') +
        item('cube', 'Disk verified and stopped', 'Finish the pending Lab registration against its receipt. No new VM is needed.'), next('retry-import', 'Retry same import'));
      case 'restored': return sheet('07 / Ready', 'Restored · stopped', 'Lab owns aurora at generation 8. The offline restore boot finished and stopped. Open only when ready.',
        item('server', 'Lab · msb-f032 · network off', 'New private runtime. No host bindings, services, sockets or grants.') +
        item('Recorded', '4 changes · 2 native histories', 'feat/pulse · /work/aurora · OMP 53c9a8b2 selected. Pi aa9061ed retained.') +
        item('Terminal', 'No jobs resumed', 'Open a new OMP process on its recorded conversation. The old terminal is gone.'), next('open', 'Open on Lab →'));
      case 'open':
      case 'running': return sheet('08 / On Lab', 'Back in aurora', 'Same branch, files and conversation. New running instance on Lab. Studio stays retired.',
        item('Recorded', 'Lab · only writer · g8', 'msb-f032 · network off · 0 host grants') +
        item('agent', 'OMP reopened · 53c9a8b2', 'Native history, not process memory. Select Pi to inspect its separate history.') +
        item('Terminal', phase === 'open' ? 'Fresh terminal · 0 jobs' : '2 new jobs running', phase === 'open' ? 'Start the preview and test watcher manually inside the offline guest.' : 'Guest-only preview and test watcher. No process came from Studio.') +
        `<details><summary>${inbox} Transfer receipt</summary><small>Studio g7 retired · disk retained<br>${archive} · verified and imported<br>Lab g8 · ${owner}<br>Backup: aurora-backup.bay · fork only</small></details>`,
        phase === 'open' ? next('jobs', 'Start both jobs') : next('finish', 'Close handoff'));
    }
  }

  return function openBayHandoff({ dialog, icon: panelIcon, devices }) {
    dialog('Bay handoff · Sample sandbox', `<div id="bayHandoff">
      <div class="bay-route"></div><div class="bay-grid"><section id="bayWorkspace" aria-label="Sample workspace"></section>
      <section id="bayPanel" aria-label="Move review" aria-live="polite"></section></div>
      <div class="bay-foot"><small>Simulation only · No VM, model or host access.</small>${action('machines', 'Machines')}${action('reset', 'Reset sample…')}</div>
    </div>`);
    const root = $('bayHandoff');
    const desk = $('bayWorkspace');
    const review = $('bayPanel');
    const inbox = panelIcon('inbox');
    let question = '';
    function paint(focus) {
      const { phase } = sample;
      const source = phase === 'source' || phase === 'review';
      const jobs = phase === 'running' || source;
      const live = jobs || phase === 'open';
      const target = phase === 'restored' || (live && !source);
      desk.innerHTML = workspace({ source, target, live, jobs, editing: source && !question });
      if (focus && focus !== '#bayPanel h3') return desk.querySelector(focus).focus();
      const retired = !source && phase !== 'stopped' && phase !== 'backed';
      const interrupted = phase === 'failed' || phase === 'importing';
      const left = retired ? 'Retired · g7' : source ? 'Running · g7' : 'Stopped · g7';
      const right = target ? live ? 'Running · g8' : 'Stopped · g8' : phase === 'importing' ? 'Importing' : phase === 'verified' ? 'Verified' : 'Not registered';
      const bridge = interrupted ? 'Interrupted' : target ? 'Moved' : phase === 'verified' ? 'Verified' : retired ? 'No writer' : phase === 'backed' ? 'Backed up' : source ? 'Cold move' : 'Cold disk';
      const host = (name, status, writer) => `<div class="bay-host ${writer ? 'bay-owner' : ''}">${icon('server')}<div><strong>${name}</strong><small>${status}</small></div></div>`;
      root.dataset.phase = phase;
      root.querySelector('.bay-route').innerHTML = host('Studio', left, !retired) +
        `<div class="bay-bridge ${interrupted ? 'bay-fault' : ''}"><i></i><span>${icon(target ? 'Recorded' : interrupted ? 'Waiting' : 'cube')}${bridge}</span><i></i></div>` + host('Lab', right, target);
      review.innerHTML = panel(question, inbox);
      if (focus) root.querySelector(focus).focus();
    }
    desk.oninput = e => {
      sample.draft = e.target.value;
      edited = true;
      if (!sample.saved) return;
      sample.saved = false;
      desk.querySelector('.bay-tree small').textContent = 'Changes · 3 + draft';
      desk.querySelector('[data-bay-file="3"] span').textContent = '●';
      desk.querySelector('.bay-file small span').textContent = 'Unsaved';
      review.innerHTML = panel(question, inbox);
    };
    root.onclick = e => {
      const button = e.target.closest('button');
      if (!button) return;
      const { bayAction: key, bayFile, bayHistory } = button.dataset;
      if (bayFile !== undefined) {
        sample.file = Number(bayFile);
        return paint(`[data-bay-file="${bayFile}"]`);
      }
      if (bayHistory) {
        sample.adapter = bayHistory;
        return paint(`[data-bay-history="${bayHistory}"]`);
      }
      if (key === 'finish') return $('modal').close();
      if (key === 'machines') {
        $('modal').close();
        return devices();
      }
      question = '';
      switch (key) {
        case 'reset': case 'stop': case 'retire': question = key; break;
        case 'cancel': break;
        case 'confirm-reset': sample = initial(); edited = false; break;
        case 'back': sample.phase = 'source'; break;
        case 'review': sample.phase = 'review'; if (!sample.saved) sample.file = 3; break;
        case 'save': sample.saved = true; sample.file = 2; break;
        case 'confirm-stop': sample.phase = 'stopped'; break;
        case 'backup': sample.phase = 'backed'; break;
        case 'confirm-retire': sample.phase = 'retired'; break;
        case 'interrupt': sample.phase = 'failed'; break;
        case 'retry-move': sample.archive = 'aurora-08-b.bay'; sample.phase = 'verified'; break;
        case 'transfer': sample.phase = 'verified'; break;
        case 'interrupt-import': sample.phase = 'importing'; break;
        case 'retry-import': case 'restore': sample.phase = 'restored'; break;
        case 'open': sample.phase = 'open'; sample.adapter = 'OMP'; sample.file = 2; break;
        case 'jobs': sample.phase = 'running'; break;
      }
      paint('#bayPanel h3');
    };
    paint();
  };
})();
