"""External AT-SPI, Orca, Pinyin and native Wayland presentation receipts."""

from html import escape
from statistics import median

from ...report import read


REPLAY = '''# From the repository root, with the trial's DefraDB kit and Ghostty usr prefix.
# Use a short executable scratch path; keep Weston and its modules together.
set -euo pipefail
umask 077
s=$(mktemp -d "${TMPDIR:-/tmp}/gx.XXXXXX")
i=lab/desktop/engineering/frontier/interaction
export DEFRA_KIT GHOSTTY_PREFIX
export PATH="$GHOSTTY_PREFIX/bin:$PATH"
export LD_LIBRARY_PATH="$DEFRA_KIT:$GHOSTTY_PREFIX/lib"
# Optional preparation only: fetch and verify nine public Arch packages locally.
# For offline replay reuse that extracted usr directory as ACCESS_PREFIX.
bash "$i/stage.sh" "$s/im"
export ACCESS_PREFIX="$s/im/usr"
GENTRIX_WEB=1 bash lab/workbench/build.sh "$s/build"
bash "$i/run.sh" "$s/build" "$s" "$s/first"
bash "$i/run.sh" "$s/build" "$s" "$s/second"
PYTHONPATH="$GHOSTTY_PREFIX/lib/python3.14/site-packages" python3 -B "$i/collect.py" "$s/first" "$s/second" "$s/receipt"
cat "$s/receipt/results.json"
printf 'Screens: %s/receipt/images\\n' "$s"'''


def speech(sample):
    return ' · '.join(filter(None, sample['dispatched'])) or 'No recorded phrase'


def graphics(table, g, replay):
    rows = []
    for gpu in (True, False):
        runs = [run for run in g['runs'] + replay['runs'] if bool(run['device']) == gpu]
        samples = [n for run in runs for window in run['post_us'] for n in window]
        counts = [run['gfx_ns'] for run in runs]
        frames = [frame for run in runs for frame in run['captures']]
        rows.append([
            runs[0]['renderer'].split(' (')[0],
            f"{sum(f['changed'] == 0 for f in frames)} / {len(frames)}",
            f'{len(samples)}', f'{median(samples):,.1f} µs',
            f'{min(samples):,.1f} – {max(samples):,.1f} µs',
            f'{sum(map(sum, counts)) / 1e6:.3f} ms' if gpu else 'No gfx counter',
        ])
    return table(['Weston GL', 'Exact crops', 'Repaints', 'Median to post', 'Observed range', 'DRM gfx time'], rows)


def chapter(table, figure, bullets):
    r = read('frontier/interaction')
    a, g = r['access'], r['graphics']
    b = r['repeat']['access']
    draft, output, index = a['draft'], a['output'], a['index']
    park, handoff, ime = a['park'], a['handoff'], a['candidate']
    shots = 'engineering/frontier/interaction/images/'
    switches = []
    for case, label in [('stay', 'Stay'), ('transfer', 'Move'), ('cancel', 'Escape, then move'), ('preview', 'Move · commit preview')]:
        v = a['switches'][case]
        switches.append([label, v['draft'], v['focused'], v['final_draft'], v['final_filter']])
    x, y, w, h = ime['rect'][0]
    reads = draft['reads'] + b['draft']['reads']
    draft_heard = sum('cedar' in speech(sample) for sample in reads)
    output_heard = sum('oak好' in speech(seat['output']['clicked_review']) for seat in (a, b))
    return (
        '<p><strong>Moving focus can change an unfinished command.</strong> The same two Pinyin keys left Latin letters or a Chinese character in the original field, depending on the engine setting. Neither went to Bash. Keep the command draft local and make a focus change visibly different from accepting a candidate.</p>'
        + figure(shots + 'pinyin.webp', 'The real command draft during composition. The candidate strip is a separate Fcitx window. The shell is still read only.')
        + '<h3>What reached the next field?</h3>'
        + f'<p>With a fresh Fcitx profile, type <code>oak</code>, start Pinyin and type <code>ni</code>. The draft still reads <code>oak</code> over AT-SPI. Stay, or use Ctrl+J then Ctrl+F to enter the newest pane’s filter. Press 1, turn Pinyin off and append z. The filter initially contains <code>peer</code>; Ctrl+F selects it. Only the last trial changes the engine from {escape(a["modes"][0])} to {escape(a["modes"][1])}.</p>'
        + table(['Before pressing 1', 'Draft at that point', 'Focus', 'Final draft', 'Final filter'], switches)
        + figure(shots + 'transfer.webp', 'Default focus transfer: the filter gets 1z; the unsent command ends in ni. The terminal above the draft shows the two earlier output checks.')
        + bullets([
            f"Layout changes: the same physical key produced y then z under US and German layouts. AltGr+E added €. The US international dead key left “{a['layout']['dead']}” unchanged until E produced “{a['layout']['accent']}”.",
            f"Cancellation and commit: ma opened candidates; Escape removed them and left “{a['cancel']['text']}”. With hao, the {w} × {h} strip opened at ({x}, {y}). Space yielded “{a['commit']['text']}” and {a['commit']['events'].get('text', 0)} draft text event. Only after taking control and pressing Enter did the keeper report a separate oak好 line.",
            f"Parking with ni pending in preview mode left “{park['draft']}” readable at the old draft address. The new AT-SPI tree contained {len(park['exposed'])} matching node and {len(park['visible'])} showing matches. Recovery returned “{park['after']}”, restored the result and left the writer {park['writer']}. Parking is not redaction.",
            f"Between windows: while the first held control and had hao pending after echo fir, X focus moved to a second Gentrix process on the same session. The first draft read “{handoff['source']}”, the second got “{handoff['destination']}”. Control was {handoff['writer']} after the move and {handoff['returned_writer']} on return. The shell text stayed unchanged.",
        ])
        + '<h3>What a screen reader actually received</h3>'
        + f'<p>A separate client traversed {a["nodes"]} AT-SPI objects with {a["missing"]} missing reads after Down. Both a list item and a table cell reported Maple Pass selected and focused. In fact {len(a["focus_roles"])} nodes reported focus. A focus flag alone does not identify the keyboard target. The right column below is text recorded by Speech Dispatcher downstream of Orca, not a transcript inferred from pixels.</p>'
        + table(['Action', 'External evidence', 'Dispatched text'], [
            ['Down in routes.csv', 'Row 2 in the live provider', speech(a['row_read'])],
            ['Read draft · keypad Up', f"{draft['events'].get('text', 0)} text events for cedar", ' / '.join(map(speech, draft['reads']))],
            ['Home, Shift+End', f"Editable {draft['role']}, range {draft['selection']}", speech(draft['select'])],
            ['Pinyin · Down, Up', f"{len(ime['at'])} AT names or texts containing 好", speech(ime['down']) + ' / ' + speech(ime['up'])],
            ['Read after AT selection', 'Keyboard still in draft', speech(output['review'])],
            ['Click 好, then keypad Up', 'Shell screen has focus', speech(output['clicked_review'])],
        ])
        + f'<p>Down changed {ime["down_pixels"]:,} pixels in the candidate strip; Up left {ime["up_pixels"]:,} pixels different from the original. Neither produced a recorded phrase on either seat. <strong>Focus was more consistent than speech.</strong> The table and images show the first seat. The second also read the whole row, missed the first draft review and did read oak好 after the click. Across both runs the recorder received cedar on {draft_heard} of {len(reads)} line reviews and oak好 on {output_heard} of 2 clicked reviews. These are 520 ms observation windows, not reliability estimates.</p>'
        + figure(shots + 'output.webp', 'An external Text.AddSelection request highlights the returned line, not the echo command. The green focus outline remains on the command draft.')
        + f'<p>The grid appears as a read-only <strong>{escape(output["role"])}</strong> with a text interface. Selecting “{escape(output["line"])}” round-tripped through GetSelection and GetText, changed {output["selected_pixels"]} pixels on its line and emitted a range event. 好 occupied {output["rect"][2]} × {output["rect"][3]} pixels; a hit inside returned the same offset, {output["hit"]}. Selection is not focus. Provide a keyboard route to review output and check that candidates are announced, not just painted.</p>'
        + f'<p><strong>Offsets still disagree.</strong> A separate writer printed <code>{escape(index["line"])}</code> via Bash escapes. GetText returned {index["length"]} Unicode scalar values for the screen but CharacterCount reported {index["count"]}. Asking for three positions at scalar offset {index["scalar"]} gave <code>{escape(index["scalar_read"])}</code>; at UTF-16 offset {index["units"]} it gave <code>{escape(index["units_read"])}</code>. Translate positions at the accessibility boundary. A correct whole-line read does not prove range interoperability.</p>'
        + '<h3>Did a GPU compose the actual window?</h3>'
        + f'<p>Yes, on a separate native Wayland run. {escape(g["weston"])} reported <code>{escape(g["runs"][0]["device"])}</code>. We alternated grid and table on the same live CSV selection in four new headless kiosk sessions: hardware, software, software, hardware. We kept the GL compositor and changed Mesa’s software request. Every 502 × 249 RGB crop matched its first hardware reference for that view; switching views changed {g["changed"]:,} pixels.</p>'
        + '<p>We repeated the sequence with a fresh workspace. The table pools the two sequences; both used the same render node. No screen capture request falls inside a measured repaint interval.</p>'
        + graphics(table, g, r['repeat']['graphics'])
        + figure(shots + 'hardware-grid.webp', 'Weston framebuffer, Radeon run. Maple Pass remains selected in the grid. The comparison covers the data area, not the revision counter or the pointer.')
        + '<details><summary>Software control · framebuffer and timing method</summary>'
        + figure(shots + 'software-grid.webp', 'Weston framebuffer, llvmpipe run. The later workspace revision is outside the comparison area.')
        + '<p>Qt used the Wayland platform plugin, not XWayland. A separate workspace connection requested eight view changes per run. After each change we allowed 380 ms for the window’s 150 ms polls, then used weston-screenshooter on the private debug socket. RGB comparison is exact in [823,1325) × [175,424) on a 1360 × 880 output. The receipt includes crop hashes. The first two changes per run warm the views and count only for pixels.</p>'
        + '<p>To post means the elapsed time between Weston timeline events core_repaint_begin and core_repaint_posted inside those windows, before screenshot requests. DRM gfx time is the summed change in the compositor’s drm-engine-gfx counters across the same windows, deduplicated by client ID. It is not elapsed latency. Four llvmpipe threads were requested. These small samples exercise presentation, not sustained throughput, end-to-end input latency, GPU rendering inside Qt, a physical scanout or battery cost.</p></details>'
        + '<details><summary>Replay · isolated seats, dependencies and remaining gaps</summary>'
        + '<p>Use the native workbench prerequisites and matching locked build with the verified DefraDB.rs 0.20.0 kit, Ghostty VT 1.0.2, Qt 6.12.1 including xcb and Wayland, and Qt WebEngine Widgets (the test does not open a page). Host: x86-64 Linux, Mesa 26.3.1, Weston 15.0.1 with GL, headless backend, kiosk shell and screenshooter, Wayland 1.26, a readable render node with DRM fdinfo, Noto Sans Mono and CJK. The staged prefix can also supply Weston and its modules.</p>'
        + '<p>Input: Xvfb 21.1.26, xauth, mcookie, xdpyinfo, setxkbmap, XTEST, dbus-run-session, gdbus, AT-SPI 2.62.2, Orca 51.2, Speech Dispatcher 0.12.1 with sd_generic, Bubblewrap with unprivileged user namespaces, en_US.UTF-8 and system Python 3.14 with dbus-python 1.5.1, PyGObject 3.58.1, Pillow 13.0 and python-xlib 0.33. The extraction script uses curl, sha256sum and bsdtar. Fcitx 5.1.25, Qt plugin 5.1.17, Chinese addons 5.1.16 and libime 1.1.18 run with a new profile and no cloud candidates.</p>'
        + '<pre><code>' + escape(REPLAY) + '</code></pre>'
        + '<p>New homes and workspaces, synthetic CSV, isolated session bus without desktop activation, authenticated Xvfb with TCP disabled, and a private accessibility bus. Only that X server receives injected keys and clicks. Orca uses a null audio device and a text recorder; each speech sample covers 520 ms after input. Silence in a window is not proof that speech is impossible. No audio quality, Braille, user study, alternative engine or language coverage is implied. The X test explicitly directs top-level focus without a window manager. The Weston test has no human seat. Repeat input and reader work together on a full Wayland desktop with compositor-mediated focus and input methods before claiming parity.</p></details>'
    )
