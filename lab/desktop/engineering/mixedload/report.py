"""Offline interpretation of the private dual-sidecar and PTY fault rings."""

import json
from html import escape
from pathlib import Path
from statistics import median

NAMES = {'egui': 'egui', 'iced': 'iced', 'slint': 'Slint', 'gpui': 'GPUI',
         'dioxus': 'Dioxus', 'freya': 'Freya', 'floem': 'Floem', 'vizia': 'Vizia',
         'rune': 'Rune', 'qt': 'Qt Widgets', 'quick': 'Qt Quick', 'gtk': 'GTK',
         'swing': 'Swing', 'tk': 'Tk', 'imgui': 'Dear ImGui', 'electron': 'Electron'}

REPLAY = '''# Linux x86-64, from the repository root. Source the lab environment first.
# T/b: staged build with release/, chat/dist and sdk/bundle; K: keeper executable.
# T/guests/runtime: prepared Pi/Node tree from engineering/guests/prepare.sh.
# Keep PATH, LD_LIBRARY_PATH, PYTHONPATH, HISTORY_LAVAPIPE, TRIAL_ELECTRON,
# JAVA_HOME, TCL_LIBRARY and TK_LIBRARY from the workspace runs. Also requires
# bubblewrap, nested user namespaces, Xvfb, xauth, XTest, dbus-run-session,
# glxinfo, Python Xlib, Pillow, workspace fonts, rsvg-convert and libghostty-vt.
# R: short existing private directory outside the repository and /tmp.
set -eu
s=lab/desktop/engineering/mixedload
out=$(mktemp -d "$R/mix.XXXXXX")
bash "$s/run.sh" "$T/b" "$T/guests/runtime" "$K" "$out/f"
bash "$s/run.sh" "$T/b" "$T/guests/runtime" "$K" "$out/r" --bracket \\
    electron imgui tk swing gtk quick qt rune vizia floem freya dioxus gpui slint iced egui
python3 -B "$s/collect.py" "$out/f" "$out/r" "$out/results.json"
# Private Xvfb :843 only, one ring at a time. Keep seat logs and scratch private.
# For one handoff pair append e.g. qt egui to the first run; the collector
# expects complete rings. --pilot DIR optionally retains the old calibration.'''


BROKER_REPLAY = '''# Same environment as the mixed-load rings, separate private :843 run.
s=lab/desktop/engineering/mixedload
out=$(mktemp -d "$R/broker.XXXXXX")
bash "$s/run.sh" "$T/b" "$T/guests/runtime" "$K" "$out/all" --broker
bash "$s/run.sh" "$T/b" "$T/guests/runtime" "$K" "$out/stable" --broker --fenced \\
    electron imgui tk swing gtk quick qt rune vizia floem freya dioxus gpui slint iced egui
# Each output's broker.json contains only timings, counts and outcome labels.
# The two files are published as broker.json and settled.json respectively.
# For an individual stage append its name after --broker or --fenced.'''


def broker_section(table, bullets):
    arms = [json.loads(Path(__file__).with_name(filename).read_text())
            for filename in ('broker.json', 'settled.json')]
    rows = [r for arm in arms for r in arm['runs']]
    n = len(rows)
    failures = [r for arm in arms for r in arm['failures']]
    direct, fenced = [arm['runs'] for arm in arms]
    openings = [fence for r in fenced for fence in r['fences']]
    fields = ('saved_delta_px', 'empty_delta_px', 'revision_two_delta_px')

    def same(record):
        return not any(record[k] for k in fields)

    def both(name, key):
        pair = []
        for arm in (direct, fenced):
            hit = next((r for r in arm if r['client'] == name), None)
            if hit is None:
                pair.append('—')
            elif key == 'same':
                pair.append('yes' if same(hit) else 'no')
            else:
                pair.append(f'{hit[key]:,.0f}')
        return ' / '.join(pair)

    samples = [[title, *(both(name, key) for key in (
        'same', 'other_edit_ms', 'offline_rows', 'reopen_ms', 'gap_ms', 'writable_ms', 'second_gap_ms'))]
        for name, title in NAMES.items()]
    survivors = sum(not r['other_delta_px'] and not r['prompt_delta_px'] for r in rows)
    bad = ', '.join(f"{NAMES[r['client']]}: {r['phase']} ({r['error']})" for r in failures)
    return ''.join([
        '<h3>What survives losing the entire guest broker?</h3>',
        f'<p><strong>{n}/{n + len(failures)} runs across {len(NAMES)} stages completed two broker kills each.</strong> '
        f'All {2 * n} acknowledged local saves returned from disk. Both uncommitted changes disappeared on each first kill: '
        'the tail of the saved draft and the entire unsaved draft next to it. '
        'No replacement inherited an editing grant. The original stage, controller, browser and Rust keeper stayed up.</p>',
        f'<p>Incomplete attempts: {escape(bad)}.</p>' if bad else '',
        '<p><strong>Make the save boundary visible and keep writer permissions out of the checkpoint.</strong> '
        'An edit can be painted and acknowledged by the live broker without being recoverable. '
        'If the product promises recovery on every edit, it must durably save those edits before indicating success. '
        'This follow-up implements explicit save in a separate experimental Electron broker, not in stock Gents or the volatile broker above.</p>',
        '<h4>Data returned before the pixels necessarily matched</h4>',
        f'<p>All three composer crops matched the earlier display in <strong>{sum(map(same, direct))}/{len(direct)}</strong> runs taking the first supplied image, versus '
        f'<strong>{sum(map(same, fenced))}/{len(fenced)}</strong> in a separate reverse-order run requiring two consecutive identical offscreen paints of the opening pair. '
        f'The second rule picked different pixels from the first paint in {sum(f["changed"] for f in openings)}/{len(openings)} openings '
        f'and spent a median {median(f["ms"] for f in openings):.0f} ms checking them. '
        f'Median time from first kill to displayed drafts was {median(r["gap_ms"] for r in direct):.0f} ms with immediate admission and {median(r["gap_ms"] for r in fenced):.0f} ms with the two-paint rule. '
        'That difference includes scheduling and run order. The rule has no access to the saved image and never retries input. '
        'Use an explicit content-ready signal for moving panes; waiting for equal frames there could stall indefinitely.</p>',
        table(['Stage', 'Matched', 'Browser ms', 'Job rows', 'Start ms', 'Read ms', 'Edit ms', 'Second ms'], samples),
        '<p>First supplied image / two-paint rule. Matched requires the restored saved, empty and revised composer images all to match their respective earlier references. '
        'An image discrepancy is recorded even if the broker and page agree on every character. A dash denotes an incomplete attempt.</p>',
        bullets([
            'Two upstream Gents composers, separate sandboxed renderers, one broker. Native clicks grant editing per pane. Enter saves a draft locally, never sends it. The broker syncs a new file, renames it over the prior version and syncs the directory before acknowledging. Save a stage-specific character, then append x without saving and type y in a second unsaved pane. SIGKILL the broker’s process group, including its private PID namespace. Require process exit and pipe EOF. Read the data file independently with no broker alive: only fixture ID, revision and saved text; the sibling has no file.',
            f'Browser ms: while the entire broker is absent, type n through the same presenter into an independent browser partition. Median {median(r["other_edit_ms"] for r in rows):.0f} ms to verified pixels. Refresh both pages and verify unchanged Gold, Blue’s new draft, renderer identities, leases, storage and cookies. Job rows: the foreground PTY advanced by at least {min(r["offline_rows"] for r in rows):,} numbered rows while no checkpoint broker was running. Check the other shell’s mid-line draft and finish it at the old cursor after both faults.',
            f'Start ms: launch a fresh broker and read back the two new panes. Read ms: first kill to those pixels, including the independent file, browser and job checks. Median {median(r["gap_ms"] for r in rows):.0f} ms. Edit ms: same starting point through rejection of an old generation grant and blocked keyboard input, an explicit new left-pane grant, rejection of the old writer and a blocked right-pane key, then a successful fresh edit. Median {median(r["writable_ms"] for r in rows):.0f} ms. Grants are scoped by the trusted private controller, not a remote login or account policy.',
            f'Second ms: save revision two, kill the new broker, inspect the replacement file and reopen again without the browser edit between. Both panes must again start read-only. Across {sum(r["frames"] for r in rows):,} checked frames the worst display-to-scene channel error was {max(r["max_error"] for r in rows)}/255. The untouched browser and terminal prompt matched their earlier on-screen crops in {survivors}/{n} trials, using the same 32-level change threshold. The smallest pending-to-recovered composer difference was {min(min(r["lost_px"]) for r in rows)} pixels. A changed crop alone does not prove the right glyph was painted.',
            'Each arm is one trial per client, not a latency distribution or a randomized control. The fault is after a confirmed save, not during a write or after a lost reply. These are local process-death results with a live filesystem, not power-loss, disk-corruption or machine-reboot tests.',
        ]),
        '<details><summary>Repeat the whole-broker experiment</summary><pre><code>',
        escape(BROKER_REPLAY), '</code></pre></details>',
    ])


def section(table, bullets):
    data = json.loads(Path(__file__).with_name('results.json').read_text())
    rings = [data[k] for k in ('forward', 'reverse')]
    rows = [row for ring in rings for row in ring['runs']]
    failed = [row for ring in rings for row in ring['failures']]
    pilot = data.get('pilot', {})
    paired = rings[1]['runs']
    n = len(rows)

    def pair(key, direction, name):
        values = []
        for ring in rings:
            hit = next((r for r in ring['runs'] if r[direction] == name), None)
            values.append('—' if not hit else f'{hit[key]:,.0f}')
        return ' / '.join(values)

    def typical(key):
        return median(r[key] for r in rows)

    table_rows = []
    for name, title in NAMES.items():
        control = next((r for r in paired if r['from'] == name), None)
        baseline = '—' if not control else ' / '.join(f'{x:.0f}' for x in control['controls_ms'])
        table_rows.append([title, pair('renderer_ms', 'from', name),
                           pair('other_edit_ms', 'from', name), baseline,
                           pair('resume_ms', 'to', name), pair('profiles_ms', 'to', name)])
    diff = [r['other_edit_ms'] - median(r['controls_ms']) for r in paired]
    unchanged = sum(not any([r['pi_delta_px'], r['prompt_delta_px'], *r['profiles_delta_px']]) for r in rows)
    early = sum(r['edit_before_reply'] for r in rows)
    overlap = sum(r['edit_overlap_ms'] > 0 for r in rows)
    worst = max(rows, key=lambda r: r['resume_ms'])
    rates = [r['rows'] * 1000 / r['job_ms'] for r in rows]
    bad = ', '.join(f"{NAMES[r['from']]} → {NAMES[r['to']]}: {r['phase']} ({r['error']})" for r in failed)
    pilot_note = ''
    if pilot.get('failures'):
        pilot_note = ('<p><strong>Separate calibration, excluded:</strong> Qt Widgets → egui completed. '
                      'The opposite direction timed out before opening a presenter: the probe waited for row 64, '
                      'but a 29-row screen can advance by an entire 64-row burst between samples. '
                      'Both measured rings instead require at least 20 consecutive complete rows from one foreground process. '
                      'The original timeout is retained separately.</p>')
    return ''.join([
        '<h3>Can another app keep editing while a renderer restarts?</h3>',
        f'<p><strong>{n}/{n + len(failed)} handoffs completed.</strong> In {overlap}/{n} the unrelated browser edit overlapped the Gents renderer replacement request. '
        f'The browser change was already visible and checked before the replacement reply in <strong>{early}/{n}</strong>. '
        f'A later, unannounced presenter kill took a median <strong>{typical("resume_ms"):,.0f} ms</strong> to a checked shell frame in a different client. '
        f'The slowest observed handoff was {NAMES[worst["from"]]} → {NAMES[worst["to"]]} at {worst["resume_ms"]:,.0f} ms. '
        f'Of that, {worst["parked_ms"]:,.0f} ms elapsed before the replacement finished its two parked frames. '
        'Measure revocation and cold launch separately before blaming shell restoration for a long pause.</p>',
        f'<p>Incomplete attempts: {escape(bad)}.</p>' if bad else '',
        '<p><strong>Use separate guest dispatchers and keep the terminal owner outside the window.</strong> '
        'The browser could accept a real key without queuing behind a recovering renderer. '
        'A replacement window still needed the controller to park the shells and rotate the guest writer. '
        'Do not rely on window death to revoke access, and never replay unacknowledged input.</p>',
        '<h4>Milliseconds · outgoing and incoming roles</h4>',
        table(['Stage', 'Gents restart', 'Browser edit', 'Controls', 'Shell back', 'Profiles back'], table_rows),
        '<p>Forward / reverse rings in the listed order, wrapping at each end. The first two timing columns are measured <em>on</em> the named stage. '
        'Controls are the same browser key immediately before / after the reverse-ring fault, without another fault. '
        'The last two columns measure replacement <em>by</em> that stage from opposite neighbors. A dash denotes an incomplete run. '
        'These are individual observations under shared load, not stable rankings or tail estimates.</p>',
        bullets([
            f'Gents restart: median {typical("renderer_ms"):.0f} ms from the broker call through its replacement image. The existing guest driver revokes first, forces a real Chromium renderer crash, waits for the exit and opens a new renderer. Require a new PID and lease, the same draft and revision, and rejection of a stale key. The Pi renderer, route, lease and settings sheet survive. Return to Review, request both images afresh and close the sheet with Backspace. This is controlled renderer replacement, not an unexpected broker crash.',
            f'Browser edit: median {typical("other_edit_ms"):.0f} ms to inject n through the native stage, inspect the Gold profile, update both PTY strips and check the displayed pixels while Blue stays unchanged. In the reverse ring the median paired difference against the mean of the two flanking n edits was {median(diff):+.1f} ms; {sum(d > 0 for d in diff)}/{len(diff)} fault edits took longer. The intervals measure overlapping calls, not the exact instant of Chromium process death. The controls bracket time drift, not scheduler contention or a randomized experiment.',
            f'Shell back: SIGKILL the actual presenter and verify its window disappears. The surviving controller parks both terminals and rejects a direct Enter at the keeper. Revoke Gents, reject a write, reattach and reject the prior lease. Open another client, check the parked frame, type a blocked x, then press F9. The original foreground job advanced at least {min(r["parked_rows"] for r in rows):,} rows while parked. The timing includes these deliberate checks and process startup, not just window paint.',
            f'Profiles back: median {typical("profiles_ms"):,.0f} ms from the same kill, including a new middle-of-line insertion in the shell. Refresh both browser pages and verify both renderer identities, leases, drafts, cookies and localStorage. Navigate Blue to preview without changing Gold, then extend the Gents draft. Return to the terminal and submit exactly once. No file may exist before Enter; afterwards it must contain only lefthiend, proving the pre-kill h and post-kill i landed at the saved cursor.',
        ]),
        '<h4>What was under pressure</h4>',
        bullets([
            f'Two concurrent Electron sidecars: upstream Gents composer with fixture turns and Pi Roam 1.11.0 testServer, plus two same-origin loopback browser partitions. Both pairs stay resident when hidden. Two Rust keeper PTYs hold an unsubmitted Bash line and a foreground process emitting 64 numbered lines per burst with a 10 ms pause. It checks its foreground process group on every burst. Median observed progression {median(rates):,.0f} rows/s, with at least {min(r["renderer_rows"] for r in rows):,} rows between samples bracketing renderer replacement. This measures counter progression, not every row rendered or a no-loss transcript.',
            f'The stage adds two live PTY strips below the selected guest pair. After the frame witness, check every RGB channel across the full 1,066 × 745 pane region against the staged image. Worst error {max(r["max_error"] for r in rows)}/255 across {sum(r["frames"] for r in rows):,} frames (limit 4). All {sum(len(r["edit_px"]) for r in rows):,} guest actions changed at least {min(min(r["edit_px"]) for r in rows)} pixels. Independently compare actual before/after crops: {unchanged}/{n} had no changed pixels on the refreshed Pi sheet, restored prompt or either browser profile. Change threshold: grayscale magnitude of the RGB difference at least 32/255.',
            'Private software Xvfb, Floem Tiny Skia, synthetic XTest keyboard and mouse, isolated network namespaces and disposable homes. No external account, model or public browser request. The owner, controller, guest brokers and test server stayed alive. This does not prove persistence across their failure, automatic detection in a shipped launcher, native toolkit editing, physical display latency or GPU behavior. Each client is a real staged presenter for the same controller-rendered workspace.',
        ]),
        pilot_note,
        '<details><summary>Repeat the mixed-load rings</summary><pre><code>', escape(REPLAY),
        '</code></pre></details>',
        broker_section(table, bullets),
    ])
