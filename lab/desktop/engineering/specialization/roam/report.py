"""One live desktop per row; the same phone surrogate and transport in every row."""

import json
from pathlib import Path
from statistics import median

from ...report import ARMS, cards

HERE = Path(__file__).parent

REPLAY = '''# Linux matrix environment, workspace host build and release keeper as above.
# Requires user + network namespaces, iproute2 with netem, Xvfb and XTest.
# Leave both :755 and :845 free. B = workspace build, K = keeper executable.
umask 077
R=$(mktemp -d)
GENTRIX_LIVE_DISPLAY=755 LIVE_PATH=gpu bash lab/desktop/composition/live/run.sh \\
  "$B" "$R/roam" --roam "$K"
# Publish results.json and phone.webp only; all other output stays private.'''


def chapter(table, figure, bullets):
    data = json.loads((HERE / 'results.json').read_text())
    rows = data['rows']
    complete = [r for r in rows.values() if r['phase'] == 'complete' and 'failure' not in r]
    stale = sum(r.get('return') == 'stale' for r in rows.values())

    def typical(key):
        return f'{median(r[key] for r in complete):.0f} ms' if complete else '—'

    def duration(r, key):
        return f'{r[key]:.0f}' if key in r else '—'

    def record(name, label):
        r = rows[name]
        return (
            label,
            duration(r, 'append_to_desktop_ms'),
            duration(r, 'append_both_ms'),
            duration(r, 'submit_to_desktop_ms'),
            duration(r, 'unknown_ms'),
            duration(r, 'reconnect_ms'),
            f"{r['desktop_checks']} + {r['phone_checks']}",
            r.get('return', '—') if 'failure' not in r else 'halt: ' + r['phase'],
        )

    return (
        cards([
            ('Old Return refused', f'{stale} / {len(ARMS)}', 'A desktop key event took input while the phone’s Return was on the wire.', stale != len(ARMS)),
            ('Phone edit → desktop', typical('append_to_desktop_ms'), 'Median tap to matching prompt pixels. The line was not yet submitted.', False),
            ('Rejoin as reader', typical('reconnect_ms'), 'Median tap to fresh phone pixels, including a new TCP connection.', False),
            ('Full handoffs', f'{len(complete)} / {len(ARMS)}', 'Two intended writes in order, no replay and no change in the second shell.', len(complete) != len(ARMS)),
        ])
        + figure('engineering/specialization/roam/phone.webp',
                 'Four 390 × 520 X11 phone readbacks paired with the GPUI desktop. The second screen shows the added s. The third is cached; only the fourth includes the offline desktop work.')
        + '<h3>What happens to the line you were editing?</h3>'
        + bullets([
            'The desktop types printf. A phone reader sees that unfinished line, takes input without taking size, then appends M redirected to count. The whole line is now visible on both displays.',
            'The phone presses Return. Before it arrives, the desktop types s through the real presenter, changing the destination to counts. The keeper rejects the old writer. Neither file exists. Only an explicit desktop Return writes M.',
            'The phone takes control again and sends a second command. After the shell appends P, the bridge closes TCP without replying. The phone shows delivery unknown. While disconnected, the desktop runs echo home. A new reader sees both results on the same shell. The independent file must contain exactly MP.',
        ])
        + '<h3>Time to read back the result · milliseconds</h3>'
        + table(['Presenter', 'Phone → desk', 'Both visible', 'Local Return', 'Unknown', 'Rejoin', 'Desk + phone checks', 'Old Return'],
                [record(name, label) for name, label in ARMS.items()])
        + f'''<p>One journey per presenter under concurrent load. Linux netem added {data['delay_ms']} ± {data['jitter_ms']} ms per direction to TCP on private loopback. The host network was not changed. Each trial launched the reduced-motion workspace on accelerated XWayland, with the normal Floem software override, and a new Rust keeper with two Bash PTYs. The second seat ran a fixed-action phone surrogate on Xvfb, not a mobile OS. Both seats received XTest input.</p>
        <p>The phone sends button actions, not arbitrary commands. A test bridge maps them to fixed shell input and sends back screen text. The first two times start at the same phone tap. We verify the desktop first, then consume the phone reply and verify its pixels. Local Return ends at the desktop prompt (including a 25 ms key-driver pause), Unknown at the cached warning after EOF, Rejoin after a fresh connection and view.</p>
        <p>Six 499 × 146 desktop text regions must match the shared scene within four levels per channel; eight whole phone frames must match exactly. A reader cannot type, take control on the observer connection or resize, before handoff or on rejoin. A separate control connection takes the writer grant. Reader snapshots must retain the original shell, owner, size grant and 61 × 29 grid.</p>
        <p><strong>Implication:</strong> keep reads separate from control and size. Show the actual pending line on takeover, mark cached state and never retry terminal input on a lost reply. The two-byte file is a test witness, not a production receipt. A send that beats revocation can still run. One jittered route cannot rank frameworks or measure device wake, authentication, relays, cellular outages, touch or battery use.</p>
        <details><summary>Replay the private handoff</summary><pre><code>{REPLAY}</code></pre></details>'''
    )
