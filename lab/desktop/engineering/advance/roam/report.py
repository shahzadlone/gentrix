"""Loopback transport study for the shared-selection reader."""

from html import escape
import json
from pathlib import Path
from statistics import median

from ...report import cards, panels


REPLAY = '''# From the repository root, as an unprivileged Linux user. Use a short,
# executable local filesystem with O_TMPFILE and linkat support.
set -euo pipefail
umask 077
W=$(mktemp -d /tmp/roam.XXXXXXXX)
export PYTHONDONTWRITEBYTECODE=1
export GHOSTTY_PREFIX=${GHOSTTY_PREFIX:-/usr}  # libghostty-vt 1.0.2 prefix
export DEFRA_KIT="$W/kit"
bash lab/storage/fetch.sh "$DEFRA_KIT"
bash lab/workbench/build.sh "$W/bin"
uv venv --python /usr/bin/python3.14 "$W/phone"
P="$W/phone/bin/python"
uv pip install --python "$P" playwright==1.66.1 greenlet==3.5.6
export PLAYWRIGHT_BROWSERS_PATH="$W/browser"
"$P" -m playwright install chromium --only-shell
export LD_LIBRARY_PATH="$DEFRA_KIT:$GHOSTTY_PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PATH="$GHOSTTY_PREFIX/bin:$PATH"
mkdir "$W/private"
"$P" -B lab/desktop/engineering/advance/roam/trial.py "$W/bin" "$W/private" "$W/results"
printf 'JSON and four synthetic PNGs: %s/results\\n' "$W"'''


def chapter(table, figure, bullets):
    data = json.loads(Path(__file__).with_name('results.json').read_text())
    events = data['events']
    stale, lost, delivered = [e for e in events if e['op'] == 'read']
    ok = [e['client_ms'] for e in events if e['outcome'] == 'ok']
    inspected = [e['inspect_ms'] for e in events if 'inspect_ms' in e]
    body = (
        '<p>When a reply disappears, the phone cannot tell whether its permission was spent. '
        '<strong>Refresh checks the selection. It does not repeat the read.</strong> '
        'We moved the existing reader from an offline binding to HTTP over real loopback TCP. '
        'The client and host ran in separate processes on one Linux machine, not two physical '
        'hosts or a native phone.</p>'
        + cards([
            ('Explicit read taps', '3', 'One stale, one reply lost, one row delivered.', False),
            ('Automatic repeats', '0', f'Browser and host agreed on all {len(events)} POSTs. '
             f'Observed {data["quiet_ms"]:,} ms idle after the cut.', False),
            ('Lost reply', f'{lost["discarded"]} B', 'Rust returned the row. The gateway sent no HTTP response. Permission was spent.', True),
        ])
    )

    def shot(name, text):
        return figure('engineering/advance/roam/' + name + '.png', text)

    body += panels('roam-reader', [
        ('1 · Interrupt', '<div class="gallery">'
         + shot('expired', 'Row 2 was approved. While its tap was in flight, the host selected and shared row 3. Rust refused the old revision without consuming the new approval.')
         + shot('lost', f'After Refresh, the reader asked for row 3. The gateway received {lost["trail"]} and closed TCP before sending headers. The browser saw an interruption, not the row.')
         + '</div>'),
        ('2 · Rejoin', '<div class="gallery">'
         + shot('rejoined', 'Manual Refresh opened new connections for list and selected. Same row 3, same revision, but no read available.')
         + shot('approved', f'The host selected and approved row 4. Only after another Refresh and Read row did {delivered["trail"]} appear.')
         + '</div>'),
    ])

    steps = [
        ('Open · no approval', 2), ('Check row 2', 2), ('Old tap · refused', 1),
        ('Check row 3', 2), ('Read · reply lost', 1), ('Rejoin · no approval', 2),
        ('Check row 4', 2), ('Read · delivered', 1), ('Refresh · stalled', 1),
        ('Refresh · recovered', 2),
    ]
    rows = []
    offset = 0
    for label, count in steps:
        group = events[offset:offset + count]
        offset += count
        rows.append((label, ' → '.join(e['op'] for e in group),
                     sum(e['sent'] for e in group), sum(e['received'] for e in group),
                     f"{sum(e['client_ms'] for e in group):.1f}"))
    body += (
        '<h3>What crossed the connection?</h3>'
        + table(['Action', 'Requests', 'Sent · B', 'Received · B', 'Fetch · ms'], rows)
        + f'<p>For the {len(ok)} successful requests, median browser time was {median(ok):.1f} ms '
          f'with {data["delay_per_leg_ms"]} ms added each way. A refresh takes two serial calls. '
          f'The largest request and response bodies were {max(e["sent"] for e in events)} and '
          f'{max(e["received"] for e in events)} bytes. The initial HTML was {data["html_bytes"]:,} bytes, separate from the table.</p>'
        + '<h3>Keep the failure visible</h3>'
        + bullets([
            'Pin the revision, pane and selection at offer time. An old tap must not silently follow a new selection. The gateway never chooses the next row.',
            'Treat a lost read as uncertain, not failed. Ask for status, then require fresh consent and a fresh tap. This is one-use permission, not guaranteed delivery.',
            f'A separate stalled list hit the {data["deadline_ms"]} ms browser deadline. Refresh cleared the prior snapshot and the next manual check succeeded. A deadline does not undo work already performed.',
        ])
        + '<details><summary>Method, limits and exact Linux replay</summary>'
        + '<p>The harness creates a new user and network namespace, brings up only loopback, drops temporary capabilities and uses a clean environment. A disposable keeper, DefraDB catalog and Rust workbench serve a synthetic five-row CSV. Only the local fixture driver can change the selection. A spawned gateway binds 127.0.0.1 on an ephemeral port and talks exclusively to the Rust <code>inspect</code> Unix socket. A private control pipe schedules faults, never row data for the page.</p>'
        + '<p>Sandboxed Chromium used a 390 × 760 touch viewport. The gateway serves <code>lab/workbench/reader.html</code> with an in-memory same-origin CSP allowance and fetch implementation of <code>inspectPane</code>. No Playwright binding or intercepted network requests. The original reader handles taps, stale status and row rendering. HTTP/1.0 closes each connection; rejoin here means explicit metadata requests from the still-open page, not restoring a device session.</p>'
        + f'<p>Only list, selected and read are admitted. The gateway checks Host, Origin and argument names, caps JSON requests at {data["request_cap"]:,} B and Rust JSON replies at {data["response_cap"]:,} B, and disables caching. Bytes are JSON payloads, not HTTP headers, TCP framing or the Rust newline. For the lost read, only the request is counted. The stalled list never reached Rust.</p>'
        + f'<p>Each fetch used the browser performance clock through JSON decoding or rejection. The table sums calls within an action, excluding tap dispatch, drawing and time between calls. Gateway monotonic time from Unix socket setup through the Rust reply ranged from {min(inspected):.2f} to {max(inspected):.2f} ms. Delay came from gateway sleeps, not network shaping. A barrier held the first read before forwarding until the host changed approval. Rust reported “{escape(stale["outcome"])}”. The second read was cut after Rust replied. The stalled list held TCP open until browser cancellation.</p>'
        + '<p>One short scripted trace, not a latency guarantee. No TLS, remote identity, per-device grants, WAN, mobility, background suspend or hostile-client testing. Loopback isolation and origin checks are not remote authentication. A previously seen snapshot cannot be recalled. Do not publish this listener.</p>'
        + f'<p>Linux x86-64 {escape(data["linux"])}, unprivileged user/network namespaces, mounted /proc, util-linux 2.42.4, iproute2 7.3.0, Bash 5.3, GCC 16.2, Rust/Cargo 1.100 with repository lockfiles, pkg-config, Qt Widgets and Network 6.12.1 for the standard build, libghostty-vt 1.0.2 headers and library, checksum-pinned DefraDB.rs lean 0.20.0. Install curl, tar, unzip, uv 0.13.13, CPython {escape(data["python"])}, Chromium runtime libraries and fonts. Playwright {escape(data["playwright"])} selected Chromium {escape(data["chromium"])}. Only dependency setup needs network access.</p>'
        + '<pre><code>' + escape(REPLAY) + '</code></pre></details>'
    )
    return body
