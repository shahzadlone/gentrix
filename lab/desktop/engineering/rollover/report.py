"""Offline chapter: exercise the packaged desktop while the keeper stays up."""

import json
from pathlib import Path

PORTS = json.loads((Path(__file__).resolve().parents[2] / 'matrix/ports/results.json').read_text())['clients']
NAMES = {key: port['name'] for key, port in PORTS.items()} | {'quick': 'Qt Quick (separate)'}

REPLAY = '''# Linux x86-64. Start at the checkout root with the engineering lab environment.
# BUILD contains release/ from engineering/hosts/build.sh, including qt AND quick.
# KEEPER is the release gentrix-keeper-lab with libghostty-vt on its runtime path.
# OUT must be a NEW private path on executable storage, outside the checkout.
# Set TRIAL_ELECTRON to the runtime executable and HISTORY_LAVAPIPE to its software
# Vulkan ICD JSON. Set PATH, LD_LIBRARY_PATH, PYTHONPATH and, if needed, TCL_LIBRARY
# and TK_LIBRARY for the staged desktop runtimes (including java, Tk and GTK).
# Also needs Python 3.11+, Pillow with variable WOFF2 fonts, Xlib, GI/AT-SPI, dbus,
# rsvg-convert, fontconfig, OpenSSL 3+, Xvfb, xdpyinfo, xauth, mcookie and glxinfo.
# Reserve :871. No existing display, user profile or system installation is used.
bash lab/desktop/engineering/rollover/run.sh "$BUILD" "$KEEPER" "$OUT"
# Optional subset: append space-separated IDs, e.g. qt quick, using a fresh OUT.
# Inspect $OUT/results.json. Retain private.log and xvfb.log privately, not in the report.
# Expect 16 complete rows; compare states and identities, not identical timings or record counts.'''


def metric(data, name):
    row = data['clients'][name]
    if row['phase'] != 'complete':
        return 'Incomplete', 'Stopped at ' + row['phase'], True
    return ('4 installed launches',
            f"Signed upgrade and rollback; {row['verified_records']} compressed records verified. "
            'One owner, two live shells, one draft edited across desktop replacements.', False)


def section(data, table, bullets, details):
    clients = data['clients']
    rows, evidence = [], []
    completed = 0
    gaps = 0
    for name, row in clients.items():
        title = NAMES[name]
        evidence.append(details(title + ' · installed hashes, windows and live checks', json.dumps(row, indent=2)))
        if row['phase'] != 'complete':
            rows.append([title, row['phase'], '—', '—', '—', '—', '—'])
            continue
        completed += 1
        steps = row['publications']
        windows = row['windows']
        immediate = windows[2]
        detached = [p for p in row['checkpoints'] if p['detached_growth'] is not None]
        gaps += sum(p['detached_growth'] > 0 for p in detached)
        rows.append([
            title, f"{steps[1]['ms']} / {steps[2]['ms']}",
            ' / '.join(str(round(w['launch_ms'])) for w in windows),
            f"{immediate['paint_to_leave_ms']} / {immediate['leave_ms']}",
            row['changed_pixels'], ' / '.join(str(p['records']) for p in detached),
            row['verified_records'],
        ])
    return ''.join([
        '<h3>Can I replace the desktop in the middle of a command?</h3>',
        f'<p><strong>{completed} of {len(clients)} completed.</strong> The test put a running archive job on the left '
        'and an unsubmitted command on the right. It switched releases twice while the old client was still in use, '
        'then closed the restored desktop as soon as its contents appeared. '
        f'Across completed runs the job advanced in {gaps} of {3 * completed} intervals with no desktop open. '
        'The final client edited the same line, submitted it once and sealed the archive. '
        'Qt Widgets and Qt Quick are distinct runs.</p>',
        table(['Client', 'Install B / A (ms)', 'Open A / B / A / A (ms)', 'Immediate Leave: delay / exit (ms)',
               'Footer Δ px', 'Records after each close', 'Verified records'], rows),
        '<p>One sequence per row on a private 1344 × 900 Xvfb display with software graphics, reduced motion and '
        'the launcher’s Tiny Skia setting for Floem. Install times include the local installer process, signature check, '
        'copy and sync, not signing, download or the independent hash audit. Open runs from launching Python to '
        'observing focus, the expected footer and, on reconnect, the pending line. Delay is from that observation '
        'to issuing Leave on the third opening; exit runs from the press until process exit and window removal. '
        'Counts are cumulative: a slower handoff lets the job do more work. Neither counts nor single timings rank clients.</p>',
        '<h4>What had to survive</h4>',
        bullets([
            'A → B. Sign two local packages with a temporary Ed25519 key. Each includes the actual adapter, launcher, session controller, support modules, scene assets and fonts. Only the footer in the packaged scene source differs: Cedar 1.0 versus Tidepool 1.1. Delete the signing key before the first install. The delivery installer checks the signature, target and SHA-256 inventory. Rehash the entire installed tree after every attempt.',
            'While A is open, publish B. Its competing launch must fail on the session lock. Keep typing in A after publication, then use Leave desktop and wait for both exit 0 and the old window to disappear. Start B against that same session without passing a project. Repeat with B still open when publishing the original A payload under a new signed sequence 3. Once B closes, replaying signed sequence 2 must fail without changing the active files.',
            'On the first restored A, press Leave immediately after checking the pixels. Reopen A again. Every launch uses its own installed generation, not a checkout launcher. The old window must still show the old label after publication. Each reference strip allows at most three levels of error per RGB channel. Footer Δ counts pixels with luminance difference above three in the 232 × 22 crop; both restored crops must exactly equal the first.',
            'Input enters through the focused client via XTEST. One click selects the right pane. Move left inside the draft, then insert letters on both sides of each release change without refocusing the pane. Require the suffix to stay in place, the 260 × 20 prompt crop and keeper text to agree, and the submitted output to appear once. A fresh prompt or replay of text with the cursor at the end would fail.',
            'At checkpoints, compare the pinned keeper epoch, live shell IDs, open Linux process handles, controlling terminals, foreground process groups, saved active pane and input generations. The left input generation must not advance once the worker starts. At each of the first three closes, take two job readings after window removal and require growth before opening another client.',
            'The foreground worker writes and flushes successive gzip members, paced at 25 ms. The final right-hand command asks it to finish. Decompress the complete file and compare every numbered record in order, including end of stream. Both shells must outlive the final Leave; explicitly confirm End sessions and observe both process handles signal exit.',
        ]),
        '<h4>Release boundary</h4>',
        '<p>This tests replacement of a desktop, not an upgrade of its keeper, PTY engine, runtime libraries or data schema. '
        'Python and its packages, Java, Electron, GTK, Qt, Tcl/Tk, system fonts, rendering tools, the keeper and its '
        'dependencies remain external as applicable. The adapter itself is unchanged. No guest applications, OS package '
        'manager, network feed, store signing or machine update was involved. One trusted writer pins each launch to '
        'an installed directory. The installer removes older inactive generations on its next invocation; we always '
        'waited for the prior reader to leave first. This does not qualify arbitrary overlapping installs or a production '
        'retention policy.</p>',
        details('Replay · isolated installed-desktop sequence', REPLAY),
        '<details><summary>Per-client evidence</summary><p>SHA-256 fields fingerprint sorted JSON maps of relative '
        'file names to file hashes. Input generation deltas are keeper grant changes, not keystroke counts. '
        'No PIDs, epochs, terminal text or screenshots are published.</p>' + ''.join(evidence) + '</details>',
    ])
