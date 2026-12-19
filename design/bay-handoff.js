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
  const scopes = {
    tab: { title: 'Pulse tab', tabs: 'Pulse + Checks', size: 384, delta: 64, bays: 1, reserve: 448, ram: 8 },
    space: { title: 'Aurora Space', tabs: 'Pulse + Checks + Captures', size: 896, delta: 160, bays: 2, reserve: 1024, ram: 16 },
  };
  const initial = () => ({
    phase: 'source', scope: 'tab', file: 2, adapter: 'OMP', saved: false,
    draft: 'Keep the 80 ms scale. Check the night run before merging.',
    attempt: 1, backups: [], task: null, sourceJobs: true, hidden: false, inspectSource: false,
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

  function workspace({ source, healthy, editing }) {
    const { phase, scope, hidden, inspectSource } = sample;
    const [id, prompt, answer] = history[sample.adapter];
    const target = healthy && !inspectSource;
    const live = source || (target && (phase === 'open' || phase === 'running'));
    const jobs = source ? sample.sourceJobs : target && phase === 'running';
    const runtime = target ? 'Lab · msb-f032' : source ? 'Studio · msb-a719' : 'Studio · read only';
    const [, name, kind] = files[sample.file];
    return `<div class="bay-desk">
      <div class="bay-bar">${icon('cube')}<strong>Aurora</strong><code>${icon('branch')}feat/pulse</code><small>${runtime}</small></div>
      <div class="bay-tabs">
        <span>${icon('link')}Pulse + Checks <small>384 GiB</small></span>
        <span class="${scope === 'tab' ? 'bay-excluded' : ''}">${icon('layers')}Captures <small>${scope === 'tab' ? 'stays on Studio' : '512 GiB'}</small></span>
      </div>
      <div class="bay-files">
        <div class="bay-tree" role="group" aria-label="Changed files"><small>Changes · ${sample.saved ? '4' : '3 + draft'}</small>
          ${files.map(([flag, path, status], i) => {
            const draft = i === 3 && !sample.saved;
            return `<button data-bay-file="${i}" aria-pressed="${i === sample.file}" aria-controls="bayPreview" aria-description="${draft ? 'Unsaved' : status}"><span aria-hidden="true" class="${draft ? 'bay-draft' : ''}">${draft ? '●' : flag}</span>${path}</button>`;
          }).join('')}
        </div>
        <div id="bayPreview" class="bay-file"><small>${icon('file')}${name}<span class="${sample.file === 3 && !sample.saved ? 'bay-draft' : ''}">${sample.file === 3 ? sample.saved ? 'Saved' : 'Unsaved' : kind}</span></small>${preview(editing)}</div>
      </div>
      <div class="bay-console"><div class="bay-line">${icon('Terminal')}<code>/work/aurora</code><small>${jobs ? '2 jobs running' : live ? 'New terminal · 0 jobs' : 'Terminal closed'}</small></div>
        ${jobs ? '<code><b>$</b> pnpm dev <span>localhost:4173</span><br><b>$</b> pnpm test --watch <span>18 passed</span></code>' : live ? '<code><b>$</b> git status -sb<br>## feat/pulse <span>4 changes</span></code>' : '<code>Preview server and test watcher stopped.<br>No process state on disk.</code>'}
      </div>
      <div class="bay-history"><div class="bay-line" role="group" aria-label="Conversation history">
        ${Object.keys(history).map(adapter => `<button data-bay-history="${adapter}" aria-pressed="${sample.adapter === adapter}">${icon('harness:' + adapter)}${adapter}</button>`).join('')}
        <small>${sample.adapter === 'OMP' && live ? target ? 'Reopened' : 'Active' : 'History'} · ${id}</small>
      </div><div class="bay-turn"><b>You</b><span>${prompt}</span><b>${sample.adapter}</b><span>${answer}</span></div></div>
      ${healthy ? `<div class="bay-source">${hidden ? action('show', 'Show old Studio listing') :
        `<small>Studio · ${scope === 'space' ? 'Aurora' : 'Pulse + Checks'} · read only</small>` +
        action('inspect', inspectSource ? 'View Lab' : 'View Studio') + (sample.layoutVerified ? action('hide', 'Hide source…') : '')}</div>` : ''}
    </div>`;
  }

  const action = (key, label, style = '') => `<button data-bay-action="${key}" class="${style}">${label}</button>`;
  const item = (glyph, label, desc) => `<div class="bay-item">${icon(glyph)}<div><strong>${label}</strong><small>${desc}</small></div></div>`;
  const next = (key, text) => action(key, text, 'bay-next');
  const confirm = (key, text) => action('cancel', 'Cancel') + action(key, text, 'bay-confirm');
  const manifest = `<details><summary>What moves? What stays private?</summary>
    <small>Workspace inventory · project, Git metadata and index, ignored and untracked files, deletions, private home, approved settings, retained history, pins, receipts and entry recipe. OMP 53c9a8b2 and Pi aa9061ed at /work/aurora.</small>
    <small>No RAM, processes, sockets, temporary files, host paths, keys, grants or credentials. Check guest files for secrets. Keep recovery keys separate. Reapprove peers and services on Lab.</small></details>`;
  const id = () => `AU-${sample.scope === 'space' ? 'S' : 'T'}${String(sample.attempt).padStart(2, '0')}`;
  const backup = () => `Vault / ${id()}-g7.bay`;
  const commitInfo = () => `<details><summary>Identity &amp; recovery receipts</summary>
    <small>${id()} · Studio g7 → Lab g8<br>Lab owner · ${owner}<br>Workspace · 51ef074d-68b7-41ee-9d8c-bb6b59cacb4f${sample.scope === 'space' ? '<br>Captures · a9c7fdf2-539d-49eb-9574-ed26b8419c79' : ''}</small>
    <small>${backup()} · verified · independent recovery under a fresh identity only. Keep the source fence, disk and receipts. Conflicting evidence blocks both writers.</small></details>`;

  // A pass is a deterministic sequence of 64 MiB inventory objects. The clock
  // advances the example, never a confirmation, registration or job launch.
  const objectMiB = 64;
  const units = 1024 / objectMiB;
  function startTask(kind) {
    const { size, delta } = scopes[sample.scope];
    const pass = (label, gib, rate, speed) => ({ label, total: gib * units, rate, speed, seconds: gib * 1024 / rate });
    const passes = kind === 'backup' ? [
      pass('Encrypting cold backup', size, 2048, 48),
      pass('Reading back from Vault', size, 4096, 48),
    ] : [
      pass('Sending missing objects', delta, 512, 24),
      pass('Checking full inventory', size, 4096, 48),
    ];
    sample.phase = kind;
    sample.task = { passes, index: 0, matched: 0, state: 'active', updated: performance.now() };
  }

  // The page owns one clock. Charge elapsed time across pass boundaries, even
  // when a background browser tab has had its timers throttled or suspended.
  let timer;
  function advance() {
    const { task, phase } = sample;
    const { index, state, passes } = task;
    const now = performance.now();
    if (now < task.updated) return; // Rechecking after a resume.
    task.state = 'active';
    while (task.index < passes.length) {
      const { total, speed, rate } = passes[task.index];
      const ms = 1000 * objectMiB / (speed * rate);
      const count = Math.min(total - task.matched, Math.floor((now - task.updated) / ms));
      task.matched += count;
      task.updated += count * ms;
      if (task.matched < total) break;
      task.index++;
      task.matched = 0;
    }
    if (task.index === passes.length) {
      sample.task = null;
      if (phase === 'backup') sample.backups.push(backup());
      sample.phase = phase === 'backup' ? 'backed' : 'verified';
    }
    if (index !== task.index || state !== task.state) {
      monitor();
      if ($('modal').open) $('bayHandoff')?.dispatchEvent(new Event('baystep'));
    }
    if (sample.task) updateMeter();
  }

  const decisions = {
    stopped: 'Studio locked · Start backup',
    backed: 'Backup ready · Review send',
    verified: 'Verified · Rehearse boot',
    'boot-failed': 'Boot blocked · Retry',
    ready: 'Review retirement',
    retired: 'Studio retired · Register Lab',
    importing: 'Import interrupted · Retry',
    restored: 'Registered · Start Lab',
    unhealthy: 'Start failed · Retry',
    healthy: 'Healthy · Open on Lab',
    open: 'Verify layout',
  };

  function monitor() {
    const { task, phase, scope, layoutFailed, layoutVerified } = sample;
    const moving = task?.state === 'active' || task?.state === 'checking';
    if (moving && !timer) {
      timer = setInterval(advance, 100);
      document.addEventListener('visibilitychange', advance);
    } else if (!moving && timer) {
      clearInterval(timer);
      timer = null;
      document.removeEventListener('visibilitychange', advance);
    }

    const dock = $('transferDock');
    if (phase === 'source' || phase === 'review' || layoutVerified) {
      dock.replaceChildren();
      return;
    }
    if (!dock.firstElementChild) {
      dock.innerHTML = `<button type="button" aria-haspopup="dialog" aria-controls="modal">
        <strong>${icon('cube')}${scopes[scope].title} → Lab</strong>
        <span class="bay-status" aria-live="polite"></span>
        <span class="bay-track" aria-hidden="true"><i></i></span>
        <span class="bay-count"></span>
        <span class="bay-details">Details${icon('arrow')}</span>
      </button>`;
    }
    const mode = task?.state || (layoutFailed || ['boot-failed', 'importing', 'unhealthy'].includes(phase) ? 'failed' : 'review');
    const label = phase === 'backup' ? (task.index ? 'Verifying Vault' : 'Backing up to Vault') :
      task ? (task.index ? 'Verifying Lab' : 'Sending to Lab') :
      layoutFailed ? 'Layout failed · Repair' : decisions[phase];
    const prefix = { paused: 'Paused', failed: 'Interrupted', checking: 'Rechecking' }[mode];
    dock.dataset.mode = mode;
    dock.querySelector('.bay-status').textContent = task && prefix ? `${prefix} · ${label}` : label;
    if (!task) {
      dock.querySelector('.bay-count').textContent = phase === 'stopped' ? '0%' : '100% verified';
      dock.querySelector('.bay-track i').style.transform = `scaleX(${phase === 'stopped' ? 0 : 1})`;
    }
  }

  function updateMeter() {
    const { passes, index, matched, state } = sample.task;
    const { total, rate } = passes[index];
    // Weight both passes by unaccelerated duration. Only the second pass
    // verifies the entire inventory, which can be much larger than the delta.
    const duration = passes[0].seconds + passes[1].seconds;
    const elapsed = (index ? passes[0].seconds : 0) + matched * objectMiB / rate;
    const fraction = elapsed / duration;
    const percent = Math.floor(fraction * 100);
    const verified = index ? ` · ${Math.floor(100 * matched / total)}% verified` : '';
    const dock = $('transferDock');
    dock.querySelector('.bay-track i').style.transform = `scaleX(${fraction})`;
    dock.querySelector('.bay-count').textContent = `${percent}%${verified}`;

    if (!$('modal').open || !$('bayPercent')) return;
    const seconds = Math.ceil(duration - elapsed);
    const meter = $('bayPanel').querySelector('.bay-meter');
    meter.setAttribute('aria-valuenow', percent);
    meter.firstElementChild.style.transform = `scaleX(${fraction})`;
    $('bayPercent').textContent = `${percent}%`;
    $('bayAmount').textContent = `${(matched / units).toFixed(1)} / ${total / units} GiB${verified}`;
    $('bayRate').textContent = state === 'active' ? `${rate} MiB/s` : '0 MiB/s';
    $('bayEta').textContent = state === 'active' ? `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')} left` : `${matched} objects matched`;
  }

  function sizes(plan) {
    const reused = plan.size - plan.delta;
    return `<div class="bay-sizes">
      <div><strong>${plan.size} GiB</strong><small>In scope</small></div>
      <div><strong>${reused} GiB</strong><small>Reuse on Lab</small></div>
      <div><strong>${plan.delta} GiB</strong><small>To send</small></div>
      <div class="bay-split" style="--reuse:${100 * reused / plan.size}%"></div>
    </div>`;
  }

  function progress() {
    const { task, phase } = sample;
    const { state, index, passes } = task;
    const { label, speed } = passes[index];
    const waiting = state === 'paused' || state === 'failed';
    const interrupted = state === 'failed';
    const checking = state === 'checking';
    const caption = interrupted ? 'Link interrupted' : checking ? 'Rechecking inventory' : waiting ? 'Paused' : label;
    const detail = interrupted ? `${label} · partial objects don’t count. Reconnect to check the signed inventory before resuming.` :
      checking ? 'Matching saved object digests against the sealed inventory, not a byte offset.' :
      `${waiting ? label : 'Overall progress'} · pass ${index + 1} of 2 · ${speed}× demo clock`;
    return `<div class="bay-progress" data-mode="${state}">
      <div class="bay-metric"><strong id="bayPercent"></strong><div><b>${caption}</b><small id="bayAmount"></small></div></div>
      <div class="bay-meter" role="progressbar" aria-label="${phase === 'backup' ? 'Backup and readback' : 'Transfer and verification'}" aria-valuemin="0" aria-valuemax="100"><i></i></div>
      <div class="bay-stats"><span id="bayRate"></span><span id="bayEta"></span></div>
      <small>${detail}</small>
      <div class="bay-controls" role="group" aria-label="Transfer controls">${waiting ? next('resume', interrupted ? 'Reconnect & resume' : 'Resume') :
        checking ? action('pause', 'Pause') : action('pause', 'Pause') + action('interrupt', 'Interrupt link')}</div>
    </div>${phase === 'transfer' ? sizes(scopes[sample.scope]) : ''}`;
  }

  function panel(question, inbox) {
    const { phase, saved, scope, sourceJobs } = sample;
    const plan = scopes[scope];
    const whole = scope === 'space';
    const group = whole ? 'both Bays' : 'the shared Bay';
    const sheet = (step, title, copy, body, buttons) => `<div class="bay-step">${step}</div><h3 tabindex="-1">${title}</h3><p>${copy}</p><div class="bay-list">${body}</div><div class="bay-actions">${buttons}</div>`;
    const stay = action('return', 'Stay on Studio…');
    const minimize = next('minimize', `${icon('panel')} Back to work`);
    const runs = sourceJobs ? 'OMP + 2 jobs' : 'OMP · no jobs';
    const dirty = saved ? '4 saved changes' : '3 changes + 1 draft';
    const change = item('branch', 'Protect Git and non-Git work', 'Back up local branches and unpushed work. Save separate copies of notes, ignored files and raw captures. A push alone won’t protect them.');
    const checks = item('shield', `Lab · ${plan.ram} GiB RAM · ${plan.reserve} GiB disk reserved`, '1.5 TiB free · x86_64 / KVM · helper, image, profile, tools and native adapters match. No new host service.');
    const policy = item('Offline', 'Draft → Draft · private microVM', 'Source LAN → Lab offline. No host mounts or grants. Changed hooks and startup files stay quarantined.');
    const boot = item('Recorded', 'Offline rehearsal passed', `Booted ${group} without grants or writer rights. Guest helper, storage, tools and session paths passed. Stopped again.`);
    const safety = item('shield', 'Backup verified', `${backup()} · cold checkpoint · ${plan.size} GiB. Recovery creates a new ID, not another writer.`);
    const active = item('agent', runs, sourceJobs ? 'OMP closes. pnpm dev and pnpm test --watch end. Terminals, sockets and memory cannot move.' : 'OMP and the terminal close. Native history stays on disk.');
    if (question === 'reset') return sheet('Simulation only', 'Reset this handoff?', `Discard this example, including ${dirty}, progress, receipts and any simulated backups.`,
      item('undo', 'Return to a fresh Studio sample', 'This cannot reset a real retired source or delete real data.'), confirm('confirm-reset', 'Reset sample'));
    if (question === 'stop') return sheet('Confirm stop', 'Stop work on Studio?', `${plan.tabs} · ${group}. The original stays visible and read only. Other work is untouched.`,
      active + item('Changes', '4 changes saved · no unsaved buffers', 'Keep staged, modified and untracked work. No automatic commit or push.') +
      item('shield', 'Lock, flush and check every writer', 'Drain leases and stop workers, then recheck the reviewed state. A racing writer blocks capture.'),
      confirm('confirm-stop', 'Stop on Studio'));
    if (question === 'return') return sheet('Before cutover', 'Keep working on Studio?', 'Cancel this attempt only after checking Studio still owns generation 7. Lab never had a writer.',
      item('undo', 'Reopen OMP on Studio', 'Start a fresh terminal. Jobs stay stopped. Keep any backup and leave Lab staging inactive. A new move needs a fresh review.'),
      confirm('confirm-return', 'Reopen Studio'));
    if (question === 'retire') return sheet('Irreversible · one writer', 'Retire Studio permanently?', `${plan.tabs} · ${group}. Accept Lab’s offline policy and fence the old generation first. No rollback or retargeting.`,
      item('shield', 'Studio g7 → Lab g8 only', 'Persist the ownership receipt. Studio stays visible and read only. Its disk is never automatically deleted.') +
      boot + safety + commitInfo(), confirm('confirm-retire', 'Retire Studio'));
    if (question === 'hide') return sheet('After healthy start', 'Hide the old listing?', `${plan.tabs} · remove only the read-only ${whole ? 'Space' : 'tabs'} from Studio’s list.`,
      item('Recorded', 'Lab is running and healthy', 'No data, backup or receipt is deleted. You can show the listing again, but never restart it.'),
      confirm('confirm-hide', 'Hide listing'));

    switch (phase) {
      case 'source': return sheet('01 / Scope', 'What should move?', 'Bring files and native conversations to Lab. Running processes need a fresh start.',
        `<div class="bay-scope" role="group" aria-label="Transfer scope">
          ${Object.entries(scopes).map(([key, value]) => `<button data-bay-scope="${key}" aria-pressed="${key === scope}">${icon(key === 'tab' ? 'panel' : 'layers')}${value.title}</button>`).join('')}
        </div>` +
        item('link', whole ? '3 tabs · 2 Bays · one cutover' : 'Checks must move with Pulse', whole ? 'Pulse and Checks share a disk. Captures adds a second Bay with 512 GiB of non-Git recordings.' : 'Both tabs write to one Bay. Include Checks or cancel. Captures stays on Studio.') +
        item('layers', 'Layout r12 · intended results', `Pulse: reopen OMP. Checks: new shell, retain Pi history.${whole?' Captures: verify storage and keep stopped.':''}`) +
        item('Changes', `${dirty} · ${runs}`, whole ? 'Captures is stopped. All three tabs must pass every check together.' : 'Inspect edits and histories before stopping either tab.') +
        sizes(plan) + (sample.backups.length ? `<details><summary>Earlier recovery copies · ${sample.backups.length}</summary><small>${sample.backups.join('<br>')}</small></details>` : ''),
        next('review', whole ? 'Review whole Space →' : 'Include Checks & review →'));
      case 'review': return sheet('02 / Preflight', 'Check Studio → Lab', `${plan.tabs} · owner matched · IDs free · ${plan.bays} ${whole ? 'Bays' : 'Bay'}. No destination started.`,
        item(saved ? 'check' : 'edit', saved ? '4 changes saved · still uncommitted' : 'Save NOTES.md first', saved ? 'Index and working tree stay separate.' : 'The unsaved editor buffer isn’t on disk.') +
        change + checks + `<details><summary>File mode · Draft stays Draft</summary><small>This example preserves the private copy without Apply. A Live move must verify the destination’s original folder and exclude other writers. Staging can be private. If the final mode must change, review a conversion separately or cancel.</small></details><details><summary>Permissions, identity &amp; capacity</summary>${policy}
          <small>Lab owner · ${owner}<br>No conflicting registration or receipt. Vault has 2 TiB free for the independent backup. No image download. Only matching objects in this protection domain are reusable.</small></details>` + manifest,
        action('back', 'Back') + (saved ? next('stop', 'Review stop →') : next('save', 'Save draft')));
      case 'stopped': return sheet('03 / Protect', 'Studio is locked', 'All writers stopped. Leases drained, writes flushed and history checked. Studio still owns generation 7.',
        item('Recorded', 'Protected checkpoint · required', 'Back up all retained history first. Only after readback, pin the migration point. No pruning to make space.') +
        item('inbox', `${plan.size} GiB · independent encrypted backup`, `${backup()} · separate key. Authenticate the complete stream and read back every object before moving.`) +
        item('agent', '2 native histories · 4 changes', 'No memory snapshot. OMP and Pi IDs recorded with their working directories.') + manifest, stay + next('backup', 'Back up & verify'));
      case 'backup': return sheet('03 / Protect', 'Securing a recovery copy', 'You can work in other tabs and Spaces while Vault runs. We’ll wait for your approval before sending to Lab.', progress(), stay + minimize);
      case 'backed': return sheet('04 / Stage', 'Checkpoint protected', 'Backup authenticated to the end. All object hashes match. This is not a boot test.',
        sizes(plan) + safety + item('layers', 'Encrypted delta · same private domain', 'Send only missing objects, then check the entire inventory on Lab, including reused content and deletions. No image download.') + commitInfo(),
        stay + next('transfer', `Send ${plan.delta} GiB →`));
      case 'transfer': return sheet('04 / Stage', 'Staging on Lab', 'Studio stays read only. Choose Back to work to keep sending in the background. Open the transfer bar to return for rehearsal.', progress(), stay + minimize);
      case 'verified': case 'boot-failed': return sheet('05 / Rehearse', phase === 'verified' ? 'Every object verified' : 'Offline boot blocked', phase === 'verified' ? `${plan.size} GiB checked on Lab. Rehearse a cold start before giving up Studio’s ownership.` : 'The guest helper missed its heartbeat. Lab stopped without a writer. Studio is still recoverable.',
        item('Recorded', 'Full inventory matched', 'Paths, types, permissions, links, digests, deletions and retained history checked against the sealed manifest.') +
        item('cube', 'Boot an isolated rehearsal', `Test ${group} with trusted probes only. No project startup code, network, active grants or live identity.`) + policy,
        stay + (phase === 'verified' ? action('fail-boot', 'Test fault') : '') + next('rehearse', phase === 'verified' ? 'Rehearse boot' : 'Retry rehearsal'));
      case 'ready': return sheet('06 / Cutover', 'Lab passed rehearsal', 'Ready for your decision. Studio still owns generation 7. Nothing has been retired.',
        boot + policy + item('shield', 'One destination · no undo', 'Rechecked owner, inventory and backup. Accept the reduced permissions before retiring Studio.') + commitInfo(),
        stay + next('retire', 'Review retirement →'));
      case 'retired': return sheet('07 / Register', 'Studio retired', 'Generation 7 is permanently fenced. Neither side can write yet. Complete the same operation on Lab.',
        item('Recorded', 'Signed readiness + ownership receipts', `${id()} · retained with both generation digests. Lab alone may accept g8.`) +
        item('shield', 'Register once · keep stopped', `Verify the audience and publish ${group} together. No source restart or second import.`) + commitInfo(),
        action('interrupt-import', 'Interrupt import') + next('restore', 'Register on Lab'));
      case 'importing': return sheet('Recovery / Registration', 'Import interrupted', 'Lab has a pending receipt. Both writers are blocked. Retry forward, never rewind.',
        item('shield', 'Studio remains retired', 'Keep the source disk and fence. Do not substitute a backup or create another VM.') +
        item('file', `Resume ${id()} on Lab`, 'Match the same inventory, owner, generation and receipt. Conflicting evidence stops both sides.') + commitInfo(),
        next('retry-import', 'Retry same import'));
      case 'restored': case 'unhealthy': return sheet('08 / Start', phase === 'restored' ? 'Registered · stopped' : 'Lab needs a restart', phase === 'restored' ? 'Lab owns generation 8. Start the destination and check health before switching the listing.' : 'The start probe timed out. Lab stopped. Studio stays visible but cannot reopen. Retry Lab g8 only.',
        item('server', 'Lab · network off · 0 grants', `Verify ${group} against the receipt. Require a running guest, helper heartbeat and writable private storage.`) +
        item('shield', 'Studio retained · read only', 'No automatic cleanup or job launch. Changed startup code stays quarantined.') + commitInfo(),
        (phase === 'restored' ? action('fail-start', 'Test failed start') : '') + next('start', phase === 'restored' ? 'Start & check health' : 'Retry Lab start'));
      case 'healthy': case 'open': case 'running': return sheet('09 / On Lab', phase === 'healthy' ? 'Started and healthy' : 'Back in Aurora', `${plan.tabs} · Lab g8 is the only writer. Studio’s old disk and the independent backup are retained.`,
        item('Recorded', 'Bay health verified', `Pulse: heartbeat, storage and session paths passed.${whole?' Captures: recoverable, deliberately stopped.':''} Offline · no inherited grants.`) +
        item('agent', phase === 'healthy' ? 'Ready to open OMP · 53c9a8b2' : 'OMP reopened · 53c9a8b2', 'Native history at /work/aurora. Pi aa9061ed remains available for inspection.') +
        item('Terminal', phase === 'running' ? '2 new jobs running' : 'No jobs resumed', phase === 'running' ? 'New preview server and test watcher · guest only.' : 'Start fresh processes inside the offline guest. Nothing came from Studio’s memory.') +
        (phase === 'healthy' ? '' : item('layers', sample.layoutVerified ? 'Gentrix · layout r12 restored' : sample.layoutFailed ? 'Layout did not open · Studio retained' : 'Checks · new shell verified', sample.layoutVerified ? `${plan.tabs} reachable. Branch and working directory match. You can now hide the old listing.` : 'Verify the original selection and every tab on Lab. Repair the view without replaying the launch.')) +
        `<details><summary>${inbox} Transfer receipt</summary><small>${plan.delta} GiB sent · ${plan.size - plan.delta} GiB reused · ${plan.size} GiB verified · Studio g7 retired · Lab g8 healthy</small></details>` + commitInfo(),
        phase === 'healthy' ? next('open', 'Open on Lab →') : !sample.layoutVerified ?
          (sample.layoutFailed ? '' : action('fail-layout','Test layout fault')) + next('layout',sample.layoutFailed?'Repair layout':'Verify layout') :
          phase === 'open' ? next('jobs', 'Start both jobs') : next('finish', 'Close handoff'));
    }
  }

  return function openBayHandoff(options) {
    const { dialog, icon: panelIcon, devices } = options;
    const modal = $('modal');
    const replacing = modal.open;
    $('transferDock').onclick = () => openBayHandoff(options);
    dialog('Bay handoff · Simulation', `<div id="bayHandoff">
      <div class="bay-route" role="status"></div><div class="bay-grid"><section id="bayWorkspace" aria-label="Sample workspace"></section>
      <section id="bayPanel" aria-label="Move review"></section></div>
      <div class="bay-foot"><small>Simulation · No host, VM or model access. Kept until reload.</small>${action('machines', 'Machines')}${action('reset', 'Reset sample…')}</div>
    </div>`);
    if (replacing) {
      modal.scrollTop = 0;
      modal.querySelector('[data-close]').focus();
    }
    const root = $('bayHandoff');
    const desk = $('bayWorkspace');
    const review = $('bayPanel');
    const inbox = panelIcon('inbox');
    let question = '';
    // An unanswered confirmation belongs only to this sheet. Finishing a
    // pass must not replace a question, another dialog, or the user's work.
    root.addEventListener('baystep', () => {
      if (question) return;
      const focused = document.activeElement;
      const inPanel = review.contains(focused);
      paint(null, true);
      if (inPanel) {
        const action = focused.dataset.bayAction;
        const control = action && review.querySelector(`[data-bay-action="${action}"]`);
        (control || review.querySelector('h3')).focus({ preventScroll: true });
      }
    });

    function paint(focus, advancing = false) {
      const { phase, task } = sample;
      const source = phase === 'source' || phase === 'review';
      const healthy = ['healthy', 'open', 'running'].includes(phase);
      const registered = healthy || phase === 'restored' || phase === 'unhealthy';
      const retired = registered || phase === 'retired' || phase === 'importing';
      if (!advancing) desk.innerHTML = workspace({ source, healthy, editing: source && !question });
      if (focus && focus !== '#bayPanel h3') return desk.querySelector(focus).focus();
      const failed = task?.state === 'failed' || ['boot-failed', 'importing', 'unhealthy'].includes(phase);
      const left = retired ? 'Fenced · g7' : source ? 'Running · g7' : 'Read only · g7';
      const right = healthy ? 'Healthy · g8' : registered ? 'Stopped · g8' : phase === 'importing' ? 'Pending' : retired || phase === 'ready' ? 'Rehearsed' : phase === 'verified' ? 'Verified' : phase === 'transfer' ? 'Staging' : 'Not registered';
      const bridge = failed ? 'Interrupted' : healthy ? (sample.layoutVerified ? 'Moved' : 'Verify views') : task ? ({ active: phase === 'backup' ? 'Backup' : 'Transfer', checking: 'Checking', paused: 'Paused' })[task.state] : source ? 'Cold move' : 'No writer';
      const host = (name, status, writer) => `<div class="bay-host ${writer ? 'bay-owner' : ''}">${icon('server')}<div><strong>${name}</strong><small>${status}</small></div></div>`;
      root.dataset.phase = phase;
      root.dataset.motion = task && !question ? task.state : '';
      root.querySelector('.bay-route').innerHTML = host('Studio', left, source) +
        `<div class="bay-bridge ${failed ? 'bay-fault' : task?.state === 'paused' ? 'bay-paused' : ''}"><i></i><span>${icon(healthy ? 'Recorded' : failed ? 'Waiting' : 'cube')}${bridge}</span><i></i></div>` + host('Lab', right, healthy);
      review.innerHTML = panel(question, inbox);
      if (task && !question && !advancing) updateMeter();
      if (focus) review.querySelector('h3').focus();
    }

    desk.oninput = e => {
      sample.draft = e.target.value;
      edited = true;
      if (!sample.saved) return;
      sample.saved = false;
      desk.querySelector('.bay-tree small').textContent = 'Changes · 3 + draft';
      const notes = desk.querySelector('[data-bay-file="3"]');
      notes.setAttribute('aria-description', 'Unsaved');
      notes.firstElementChild.className = 'bay-draft';
      notes.firstElementChild.textContent = '●';
      const status = desk.querySelector('.bay-file small span');
      status.className = 'bay-draft';
      status.textContent = 'Unsaved';
      review.innerHTML = panel(question, inbox);
    };
    root.onclick = e => {
      const button = e.target.closest('button');
      if (!button || button.getAttribute('aria-pressed') === 'true') return;
      const { bayAction: key, bayFile, bayHistory, bayScope } = button.dataset;
      if (bayFile !== undefined) {
        sample.file = Number(bayFile);
        return paint(`[data-bay-file="${bayFile}"]`);
      }
      if (bayHistory) {
        sample.adapter = bayHistory;
        return paint(`[data-bay-history="${bayHistory}"]`);
      }
      if (bayScope) {
        sample.scope = bayScope;
        paint();
        return review.querySelector(`[data-bay-scope="${bayScope}"]`).focus();
      }
      if (key === 'finish' || key === 'minimize') return modal.close();
      if (key === 'machines') {
        modal.close();
        return devices();
      }
      question = '';
      switch (key) {
        case 'reset': case 'stop': case 'retire': case 'return': case 'hide': question = key; break;
        case 'cancel': break;
        case 'pause': sample.task.state = 'paused'; break;
        case 'confirm-reset': sample = initial(); edited = false; break;
        case 'back': sample.phase = 'source'; break;
        case 'review': sample.phase = 'review'; if (!sample.saved) sample.file = 3; break;
        case 'save': sample.saved = true; sample.file = 2; break;
        case 'confirm-stop': sample.phase = 'stopped'; sample.sourceJobs = false; break;
        case 'confirm-return':
          sample.phase = 'source';
          sample.task = null;
          sample.attempt++;
          sample.adapter = 'OMP';
          break;
        case 'backup': case 'transfer': startTask(key); break;
        case 'interrupt': sample.task.state = 'failed'; break;
        case 'resume':
          sample.task.state = 'checking';
          sample.task.updated = performance.now() + 900;
          break;
        case 'fail-boot': sample.phase = 'boot-failed'; break;
        case 'rehearse': sample.phase = 'ready'; break;
        case 'confirm-retire': sample.phase = 'retired'; break;
        case 'interrupt-import': sample.phase = 'importing'; break;
        case 'retry-import': case 'restore': sample.phase = 'restored'; break;
        case 'fail-start': sample.phase = 'unhealthy'; break;
        case 'start': sample.phase = 'healthy'; break;
        case 'open': sample.phase = 'open'; sample.adapter = 'OMP'; sample.file = 2; sample.inspectSource = false; break;
        case 'fail-layout': sample.layoutFailed = true; break;
        case 'layout': sample.layoutVerified = true; sample.inspectSource = false; break;
        case 'jobs': sample.phase = 'running'; sample.inspectSource = false; break;
        case 'inspect': sample.inspectSource = !sample.inspectSource; break;
        case 'confirm-hide': sample.hidden = true; sample.inspectSource = false; break;
        case 'show': sample.hidden = false; break;
      }
      monitor();
      paint('#bayPanel h3');
    };
    paint();
  };
})();
