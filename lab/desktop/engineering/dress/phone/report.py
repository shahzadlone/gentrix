"""Shared phone path, independent of the native desktop presenters."""

from html import escape
import json
from pathlib import Path
from statistics import median


def chapter(table, bullets):
    data = json.loads(Path(__file__).with_name('results.json').read_text())
    runs = data['runs']
    n = len(runs)
    sizes = ', '.join(f'{w} × {h}' for w, h in data['sizes'])
    minimum = min(r['target_min'] for r in runs)
    cols, rows = runs[0]['grid']
    ended = sum(len(r['trusted_ends']) for r in runs)
    trusted = sum(sum(r['trusted_ends']) for r in runs)
    taps = []
    for arm, title in [('default', 'Browser default'), ('direct', 'Explicit focus on tap')]:
        events = [trial for row in runs for trial in row['tap'][arm]]
        taps.append([title, len(events), *(sum(t in trial['events'] for trial in events)
                     for t in ('pointerdown', 'pointerup', 'click')), sum(t['focus'] for t in events)])
    rolled = sum(value == r['preedit'] for r in runs for value in r['blur_end'])
    version = escape(data['playwright'])
    timings = ('reader', 'writer', 'stale', 'retake', 'unknown', 'joined')
    numbers = [[escape(r['committed']), *(f"{r['ms'][key]:.1f}" for key in timings)] for r in runs]
    numbers.append(['Median', *(f"{median(r['ms'][key] for r in runs):.1f}" for key in timings)])
    replay = f'''# Linux, repository root; set GHOSTTY_PREFIX to the installed libghostty-vt prefix.
P=lab/desktop/engineering/dress/phone
W=$(mktemp -d)
cargo build --locked --release --manifest-path lab/keeper/Cargo.toml --target-dir "$W/target"
K="$W/target/release/gentrix-keeper-lab"
python3 -m venv "$W/venv"
PY="$W/venv/bin/python"
export PLAYWRIGHT_BROWSERS_PATH="$W/browser"
"$PY" -m pip install playwright=={version}
"$PY" -m playwright install chromium --only-shell
env -u DISPLAY -u WAYLAND_DISPLAY -u DBUS_SESSION_BUS_ADDRESS HOME="$W" \\
  "$PY" -B "$P/probe.py" "$K" "$W/results.json"

# Optional physical Android replay, one authorized USB device; stop with Ctrl+C.
adb reverse tcp:8765 tcp:8765
python3 -B "$P/bridge.py" "$K" 8765
adb reverse --remove tcp:8765'''
    return (
        '<h3>Can a phone take over without sending a half-written line?</h3>'
        '<p><strong>Compose locally. Take control explicitly. Reconnect as a reader.</strong> '
        'One phone UI speaks to the Rust owner, not to Qt, egui or GPUI. This tests a shared architectural choice, '
        'not a mobile win for any desktop toolkit. No physical phone or model service was involved.</p>'
        + table(
            ['Preedit → commit', 'Touch downs', 'IME updates', 'Quick tap focused?', 'Shell / Build lines'],
            [[escape(r['preedit'] + ' → ' + r['committed']), str(r['touch_down']), str(r['updates']),
              str(sum(t['focus'] for t in r['tap']['default'])) + '/3', ' / '.join(map(str, r['pty_lines']))] for r in runs],
        )
        + bullets([
            f"Blink {escape(data['chromium'])}, headless, mobile emulation at 2×. Each row used a fresh pair of live PTYs. Playwright injected touch and Chromium’s IME commands supplied preedit, replacement, empty cancellation and commit, not scripted DOM events or keyboard predictions. Pointer downs, composition starts and updates were trusted; {trusted}/{ended} composition ends were flagged trusted. We checked editor contents and the bytes received, not just events.",
            f"Reverse the swipe after the preview or cancel the pointer: the original field kept focus and preedit in all {n} runs. Complete a swipe or tap the other pane: blur reported the unfinished string in {rolled}/{2*n} endings. The client restored the original draft, including the decomposed accent in Café, and did not focus the next editor. A late insertion before refocus went nowhere. The second pane kept its separate Korean draft. No draft request preceded Send.",
            f"A pilot exposed a missed tap after a rapid swipe. With a 150 ms hold before release, {n}/{n} focused in the full journeys. Counts above except quick focus exclude the separate fast trials. Test fast transitions on hardware; do not add a production delay on this evidence.",
            f"During preedit rotate and shrink the usable area: {sizes} CSS pixels. Both pane buttons, the swipe strip, editor and action remained inside the viewport and passed center hit tests; minimum side {minimum} px. At 202 px high the transcript and header give way to input. This models lost space, not an OS keyboard, candidate bar, cutout or physical rotation.",
        ])
        + '<h3>Lose the reply after the write</h3>'
        + table(['ms', 'Read', 'Take', 'Stale send', 'Retake', 'Lost reply', 'Rejoin'], numbers)
        + f"<p>Browser fetch to parsed reply or failure. Each action opens fresh TCP through private Linux netem, {data['delay']} ± {data['jitter']} ms each way. Includes connection setup and proxy work, not just RTT or paint. The browser’s HTTP adapter listens only on loopback. This is not a carrier trace or sustained-link benchmark.</p>"
        + f"<p>The desktop took control after the first send left. Rust refused {sum(r['stale'] for r in runs)}/{n} stale writes; no line arrived. Take again, send once, switch panes. The proxy saw the exact UTF-8 line recorded by a disposable collector, then closed without replying. The phone showed delivery unknown and offered a fresh read, not another send. Each run made six requests. The observer denied {sum(r['denied'] for r in runs)} write or resize attempts; session identity, {cols} × {rows} grid and peer output stayed intact. One recorded effect here is not an exactly-once guarantee for arbitrary commands.</p>"
        + '<h3>One tap after a rapid swipe</h3><p>On fresh pages, release immediately after preview and tap Build once. Alternate the default with <code>#tap</code>: focus only on a primary touch released within eight CSS pixels on that same active editor. Record trusted events and insert a character. It must stay out of Shell, and reach Build only if focused. No retries or automatic focus on pane change. These trials have no network actions.</p>'
        + table(['Arm', 'Trials', 'Down', 'Up', 'Click', 'Focus + text'], taps)
        + '<p>Both arms received the touch pair but no compatibility click. The explicit tap let the new editor receive text without assigning it the unfinished word. This measures browser focus, not whether a real software keyboard would appear. Test accidental drags, predictive suggestions and accessibility activation before adopting it.</p>'
        + '<details><summary>Replay in private Chromium or on an Android keyboard</summary>'
        + '<p>Requires Linux user/network namespaces, ip, tc with netem, Python 3 and Chromium sandbox support. The automated run writes only aggregate fixture results. The manual bridge needs no Playwright. Use synthetic printable text only, up to 96 UTF-8 bytes.</p>'
        + '<pre><code>' + escape(replay) + '</code></pre>'
        + '<p>While the bridge runs, open http://127.0.0.1:8765 on the connected phone. Read, take control, begin composition, rotate and reverse a swipe. Switch while composing, compare both drafts, finish the intended line, send, retake, send and read latest. Check one record. Restart the bridge for another trial. Physical keyboard behavior, autocorrect, latency, iOS and commits arriving after explicit refocus remain unqualified.</p></details>'
    )
