"""Interaction evidence for the release adapters and their shared guest runtime."""

import json
from pathlib import Path
from statistics import median

NAMES = {entry['id']: entry['name'] for entry in json.loads(
    (Path(__file__).resolve().parents[2] / 'wide/platforms.json').read_text())[:15]}
PATHS = {'gpu':'GL seat', 'xvfb':'Xvfb'}


def metric(data, name):
    rows = [data[path][name] for path in PATHS]
    n = sum(row['pointer'] is not None for row in rows)
    ms = median(t for row in rows for t in row['gents_ms'])
    cpu = any(row['tiny'] for row in rows)
    return (f'{ms:.0f} ms · {n}/2 clicks',
            'Gents composer, median of 12 edits across both seats including capture. '
            f'{n} native pointer reports opened the requested browser preview. '
            'Enter navigation measured separately.' +
            (' GL-seat Floem used the Tiny Skia control.' if cpu else ''), n != 2 or cpu)


def pair(data, name, key):
    values = []
    for path in PATHS:
        v = data[path][name][key]
        if isinstance(v, dict):
            v = list(v.values())
        values.append(f'{median(v) if isinstance(v, list) else v:.0f}')
    return ' / '.join(values)


REPLAY = '''# Linux x86-64; use the desktop matrix build environment and two unused seats.
# BUILD = release/ (or packed/), owner, chat/dist and sdk/bundle (or sdk).
# OUT = existing short, private, executable directory outside checkout and /tmp.
# Additional tools: Bun, bubblewrap/user namespaces, jq, curl. Only prepare
# downloads anything. Do not point HOME or DISPLAY at an interactive session.
g=lab/desktop/engineering/guests
bash "$g/prepare.sh" "$OUT/runtime"
# First run the stock Floem GL arm separately. Inspect and retain any failure.
LIVE_PATH=gpu bash "$g/run.sh" "$BUILD" "$OUT/runtime" "$OUT/default" floem
# Complete independent comparisons. GUEST_TINY changes only Floem’s renderer.
reverse=(floem tk imgui swing gtk qt electron rune vizia freya dioxus gpui slint iced egui)
forward=(floem egui iced slint gpui dioxus freya vizia rune electron qt gtk swing imgui tk)
LIVE_PATH=xvfb bash "$g/run.sh" "$BUILD" "$OUT/runtime" "$OUT/sw" "${reverse[@]}" & sw=$!
GUEST_TINY=1 LIVE_PATH=gpu bash "$g/run.sh" "$BUILD" "$OUT/runtime" "$OUT/gl" "${forward[@]}"
wait "$sw"
python3 -B "$g/collect.py" --gpu "$OUT/gl" --xvfb "$OUT/sw" --control "$OUT/default"
# For one adapter, append e.g. qt after a fresh output path; collect needs all 15.
# The caller can also drive guests/live.py on an isolated matrix seat:
# export GUEST_RUNTIME="$OUT/runtime"; the module docstring shows the pipe API.'''


def section(data, table, bullets, details):
    rows = [row for path in PATHS for row in data[path].values()]
    clicks = [r['pointer'] for r in rows if r['pointer']]
    absent = [name for name in NAMES if any(not data[path][name]['pointer'] for path in PATHS)]
    n = len(rows)
    samples = sum(len(r['changed_px']) for r in rows)
    versions = ', '.join(sorted({r['electron'] for r in rows}))
    def numbers(key):
        return [t for r in rows for t in r[key]]
    def pointer(r):
        p = r['pointer']
        return '—' if not p else f"{p['ms']:.0f}"
    def observation(key):
        return f'{median(numbers(key)):.0f}'
    timing = [[NAMES[k], *[pair(data,k,key) for key in ('gents_ms','route_ms','coop_ms','browser_ms','navigate_ms')],
               ' / '.join(pointer(data[p][k]) for p in PATHS)] for k in NAMES]
    recovery = [[NAMES[k], *[pair(data,k,key) for key in ('invalid_ms','valid_ms','list_ms','park_ms','recover_ms','crash_ms')]]
                for k in NAMES]
    gaps = ', '.join(NAMES[k] for k in absent) or 'None'
    control = data.get('default_floem_gl')
    note = ''
    if control and control['stage']!='pass':
        note = (f'<p><strong>Floem exception.</strong> The default GL release stopped during {control["stage"]}. '
                f'It produced {len(control["changed_px"])} changed guest images before the native display missed the four-second comparison deadline. '
                'The GL-seat entry below uses the same release with <code>FLOEM_FORCE_TINY_SKIA=1</code>. '
                'That is a software control, not a successful GPU renderer. The Xvfb entry used the default release.</p>')
    return ''.join([
        '<h3>Can a pane still take input after its renderer dies?</h3>',
        f'<p>{n} release-client runs. Each one edited upstream Gents chat components, navigated a real Pi Roam settings page, '
        'ran the Gents CLI in a PTY, handed off a review board and edited two same-origin browser profiles. '
        f'The common keyboard journey survived {sum(len(r["crash_ms"]) for r in rows)} forced renderer exits. '
        f'A separate native click opened the requested preview in {len(clicks)}/{n} runs.</p>',
        f'<p><strong>{observation("gents_ms")} ms</strong> median for a Gents character and '
        f'<strong>{observation("navigate_ms")} ms</strong> for an Enter-driven browser navigation. '
        f'Across {samples:,} visible changes the smallest measured difference was {min(numbers("changed_px"))} pixels. '
        'The runner checks those pixels separately: an unchanged old image can pass a whole-window average when the edit is one letter.</p>',
        note,
        '<h4>Input to verified pixels · milliseconds</h4>',
        '<p>Each cell is accelerated XWayland / software-requested Xvfb. Medians within that single run: '
        'six composer edits, two Pi route changes, four board edits, eight browser edits and four browser navigations. '
        'The last column is one additional pointer attempt per seat; a dash means no native coordinate report within one second.</p>',
        table(['Client','Gents','Pi sheet','Board','Browser','Open / return','Click'],timing),
        f'<p><strong>Missing pointer reports:</strong> {gaps}. The host never substitutes an expected coordinate. '
        'An Enter command targets the primary control explicitly and is not evidence of pointer or Tab support. '
        'These are the archived release files; the later hit-test study documents callback changes, so new builds may differ.</p>',
        '<h4>What actually crossed each boundary</h4>',
        bullets([
            'Gents GUI · The upstream transcript and controlled composer display synthetic local turns. XTest keys go through each native client, Chromium text insertion, the component callback and a versioned draft save. A fresh renderer recovers “rid” before the user finishes “ridge”. Sending is disabled. This is not the standalone desktop shell.',
            'Pi Roam 1.11.0 · The official testServer runs the chrome, control, things, sign-in and host-bridge plugins in an isolated loopback namespace. A disposable test identity opens Settings. Enter opens the personal settings sheet; Backspace sends a route command to close it. The driver checks the actual sheet, URL, bridge acknowledgement and CSS inset through a 560 → 496 → 560 px pane resize. No external login, agent session or inference.',
            'Cooperative GUI · Review a note, revoke its writer, type a denied letter, keep editing the adjacent Gents composer, and issue a new attachment. An old lease still fails. The SDK also rejects a direct save on the detached channel. The note survives a renderer loss and a park; the review flag lives in that partition, not the draft host.',
            'Browsers · Two Chromium partitions use the same loopback origin, paths, cookie name and localStorage key. Type “sea” and “sun”, follow ordinary links to both previews, crash one, destroy both views, reopen, return and edit to “seas” and “suns”. The DOM, cookie and storage must agree on each side. This tests temporary profile separation, not persistent accounts, password stores or arbitrary sites.',
        ]),
        '<h4>CLI and recovery · milliseconds, same seat order</h4>',
        table(['Client','Reject config','Validate','List refused','Park','Recover','Restart'], recovery),
        '<p>Each CLI value includes typing a command alias and Return through the native adapter. The released Gents binary first rejects the retired enable_bash field and then accepts a corrected, read-only manifest with validation_scope = offline_shape. '
        'The sessions list request exits 1 with “home is not initialized” in a fresh home. That is an observed limit, not a successful session import. Nothing provisions a Gents identity, applies configuration or joins these CLI reads to the GUI draft. The CLI and GUI use distinct upstream revisions.</p>',
        f'<p>Park destroys the two views and compares the empty screen with a pre-guest baseline. Recovery requires two new renderer PIDs, restored content and rejected old leases. '
        f'One median across each of two parks, two recoveries and three independent renderer restarts per run. Across both seats, recovery took {observation("recover_ms")} ms at the median. '
        'The broker, browser partitions and Pi test server stayed alive; this does not establish durability across broker or machine failure.</p>',
        details('Measurement boundaries and replay',
            f'Electron {versions}, Node 26.15.1. Preparation pins the Pi and Node package versions and verifies the CLI archive digest, not a complete transitive lock. Same isolated guest runtime for every toolkit, not native browser engines. '
            'One sidecar and Pi server per display, new partitions per client. The first show_ms includes the cold Pi plugin build, so it is not a comparison of frontend startup. '
            'The GL check identifies the seat, not each renderer. Trials overlap on a shared workstation. No throughput, tail latency or toolkit ranking follows from these small, serial input samples.\n\n'
            'The clock starts before the synthetic native event (20 ms hold). It includes host routing, guest acknowledgement, finite Pi transitions, offscreen paint, full-frame pipes, conversion, native paint and screen reads. '
            'A pilot received a post-animation-frame paint without a visible change. The sidecar rejects byte-identical paints without repeating the action. '
            'For both panes, ignore five edge pixels; require mean absolute RGB error <2/255 per channel, and <12 on the changing pane’s pixels where the expected luma difference exceeds 35. '
            f'Worst observed whole-interior error: {max(r["worst_mae"] for r in rows):.4f}. '
            f'{sum(r["wire_bytes"] for r in rows)/2**30:.2f} GiB sent over the native workspace pipe in {sum(r["frames"] for r in rows):,} draws (including blank frames), not network usage. '
            'This measures screen readback, not physical scanout. The hidden pages receive targeted input; this is not the native accessibility or IME path.\n\n'+REPLAY),
        details('Per-action timings and changed-pixel counts · no profiles or session data',
                'Array order follows the route above. show_ms: Gents + Pi, board + second composer, two browsers. '
                'park_ms and recover_ms: board pair, browser pair. Pointer error is the larger coordinate delta in pixels.\n'+json.dumps(data,indent=2)),
        '<p><a href="https://github.com/gents-ai/gents/tree/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-chat">Gents components</a> · '
        '<a href="https://github.com/gents-ai/gents/releases/tag/v1.0.0-rc8">Gents CLI rc8</a> · '
        '<a href="https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/host-bridge/test/test-pi.ts">Pi’s test setup</a> · '
        '<a href="https://www.npmjs.com/package/@earendil-works/pi-roam/v/1.11.0">Roam release</a></p>'
    ])
