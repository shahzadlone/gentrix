"""Evidence from private native Wayland sessions; no GUI dependencies to publish."""

from html import escape
import json
from pathlib import Path


NAMES = {'qt': 'Qt Widgets', 'egui': 'egui + AccessKit¹', 'gpui': 'GPUI'}


def fraction(values):
    checks = list(values)
    return f'{sum(checks)}/{len(checks)}'


def density(state, frame):
    # One xdg_toplevel, even while the two halves are on different outputs.
    scale = max(state['outputs'][name]['percent'] for name in state['panes']) / 100
    if frame['surface'] is None:
        return False
    surface = state['surfaces'][frame['surface']]
    return (frame['announced_120'] == 120 * scale and surface['density'] == [scale, scale]
            and surface['destination'] == [1344, 900])


REPLAY = '''# From the repository root. S is the earlier selectable surface build tree
# (qt/desk, gpui/desk, egui/{desk,Cargo.toml,Cargo.lock,src}).
# R is private scratch, C the native cache (optional, copied not rebuilt).
L=lab/desktop/engineering/dress/scale
M=$(mktemp -d "$R/scale.XXXXXXXX")
bash "$L/build.sh" "$S" "$M/egui" "$C"
# WL is the extracted Sway/wlroots/grim usr prefix, or /usr.
export PATH="$WL/bin:$PATH" LD_LIBRARY_PATH="$WL/lib:${LD_LIBRARY_PATH:-}"
export WLR_XML="$WL/share/wlr-protocols/unstable/wlr-virtual-pointer-unstable-v1.xml"
export KEYBOARD_XML=$(echo "$CARGO_HOME"/registry/src/*/wayland-protocols-misc-0.3.12/protocols/virtual-keyboard-unstable-v1.xml)
bash "$L/run.sh" "$S" "$M/egui/desk" "$M/set" egui-base gpui egui qt
bash "$L/run.sh" "$S" "$M/egui/desk" "$M/switch" --switch qt egui gpui
jq -cs '{focus:.[0],switch:.[1]}' "$M/set/results.json" "$M/switch/results.json" > "$M/results.json"'''


def chapter(table, bullets):
    data = json.loads(Path(__file__).with_name('results.json').read_text())
    focus = data['focus']['clients']
    switch = data['switch']['clients']
    recovery, visible, rates = [], [], []
    for name, label in NAMES.items():
        def steps(arm, step):
            return [s for row in arm[name].values() for s in row['states'] if s['step'] == step]

        lost = steps(focus, 'withdraw') + steps(switch, 'withdraw')
        blind = steps(focus, 'recover')
        revealed = steps(switch, 'recover')
        recovery.append([
            label,
            fraction(s['focused'] and not s['visible'] for s in lost),
            fraction(s['visible'] for s in blind),
            fraction(s['held'] for s in blind),
            fraction(i['error'] == [0, 0] for s in blind for i in s['inputs']),
            fraction(s['visible'] and all(f['matched'] for f in s['frames']) for s in revealed),
        ])
        runs = switch[name].values()
        states = [s for row in runs for s in row['states'] if s['step'] != 'withdraw']
        inputs = [i for s in states for i in s['inputs']]
        visible.append([
            label,
            fraction(f['matched'] for s in states for f in s['frames']),
            fraction(density(s, f) for s in states for f in s['frames']),
            fraction(i['error'] == [0, 0] for i in inputs),
            fraction(i['key'] for i in inputs),
            fraction(i['draft'] for i in inputs),
            fraction(s['held'] for s in states if 'held' in s),
            fraction(row['exit'] == 0 for row in runs),
        ])
        for route, row in switch[name].items():
            points = {s['step']: s for s in row['states']}
            series = [points[k] for k in ('start', 'land', 'rate')]
            land = series[1]
            ruler = land['frames'][1]['panes'][0]
            seam = points['seam']['frames'][1]['panes']
            rates.append([
                label, 'Up' if route == 'up' else 'Down',
                ' → '.join(str(s['outputs'][s['panes'][0]]['hz']) for s in series),
                ' → '.join(str(s['frames'][-1]['commits'] - s['frames'][-2]['commits']) for s in series),
                ' · '.join(f"{p['midtones']}/{p['samples']}" for p in seam),
                f"{ruler['midtones']}/{ruler['samples']}",
            ])
    return (
        '<h3>The window was focused. The screen was empty.</h3>'
        '<p>Disabling the occupied virtual monitor moved the window back to x = 0, '
        'but Sway kept its workspace hidden. All twelve direct runs with a working renderer '
        'missed both the silent and the changed image there. Focusing the process did not '
        'reveal it. Qt and GPUI even reported an edit to the invisible draft. '
        'Switching to workspace 1 and back to 2 in fresh runs restored both output and input. '
        '<strong>Do not authorize a terminal writer from focus alone.</strong></p>'
        + table(['Client', 'Focused but hidden', 'Focus reveals', 'Blind edit', 'Blind hits', 'Switch reveals'], recovery)
        + '<p>Blind edit = the first key extended the entire previous right draft while invisible; '
        'a miss means no matching edit within the read window, not that the key was discarded. '
        'Blind hits = exact positions returned by the two guest panels. After those misses the '
        'focus-only sequence was out of sync. It remains in the data, not scored as independent '
        'draft losses. Only synthetic drafts were used. No terminal command was submitted.</p>'
        '<h3>Two real halves of the same window</h3>'
        '<p>Each row below covers two fresh routes with the explicit workspace switch. '
        'Count all planned checkpoints except withdrawal, scored above. A two-output check '
        'requires both halves. Density compares the latest committed viewport and buffer '
        'with the higher scale under the window and the compositor’s fractional preference. '
        'A single surface cannot have two buffer densities.</p>'
        + table(['Client', 'Pixels', 'Density', 'Exact hit', 'Guest key', 'Draft', 'Before click', 'EOF'], visible)
        + '<p>¹ The original egui build exited 1 twice: Glutin reported “provided native window is not supported” '
        'after an xdg configure but before any buffer commit. The measured variant adds '
        '<code>eframe/wayland</code> with the same lock, AccessKit, clipboard and Glow. '
        'Qt Widgets and GPUI use the original selectable clients. This is not a test of the '
        'animated shell, a browser engine or assistive technology.</p>'
        '<h3>Different clocks, different guest sampling</h3>'
        + table(['Client', 'Route', 'Virtual Hz', 'Buffer commits', 'Seam midtones · L/R', 'Landed · L'], rates)
        + bullets([
            'Up: start at 100% / 60 Hz, add 150% / 120 Hz on the right, straddle it exactly halfway, then land there. Change only refresh to 75 Hz, then only scale to 200%. Disable that output, recover and re-enable it on the left at x = −1,344, 125% / 144 Hz. Move there and back. Down: 200% / 144 → 125% / 75 → 125% / 120 → 100% / 120; reconnect left at 150% / 60. The logical window stays 1,344 × 900. Check current mode, refresh in millihertz, scale, origin and window bounds via Sway IPC.',
            'At start, landing and refresh-only change, offer 48 distinct left transcript updates at 240/s. Count top-level commits with a buffer from the preceding capture through the final readback after a 200 ms drain. This includes unrelated repaints, so even 49 is possible. The last token must appear. GPUI and egui submitted more buffers at the higher virtual rate on the same geometry. This is not displayed FPS, a scan-out measurement or a CPU comparison.',
            'The guest ruler alternates black and white every source pixel. Count green levels 17–238 in the middle 400 logical pixels, at native capture resolution. Qt and egui retained endpoints after landing; GPUI blended the stripe samples. Even the lower-scale half can be filtered at the seam. Neither endpoints nor midtones alone establish fidelity: nearest sampling can alias. Size guest rasters for actual device pixels and map input in logical units.',
        ])
        + '<details><summary>Method, limits and replay</summary>'
        + bullets([
            'Private Sway 1.12 / wlroots 0.20.2, GLES2 render node, no X server, separate temporary HOME, runtime sockets and session bus. One live floating client per route, moved with compositor commands, not a mouse drag. Reuse the scale compositor and protocol parser, display IPC driver and qualification seat. Grim captures each participating output without a cursor at its own scale, sequentially rather than atomically.',
            'Allow 450 ms after a move, sample without writing, send a distinct revision to both transcripts, then sample after 250 ms. Require each marker and four guest corners within four RGB levels plus ≥300 bright pixels per transcript. This detects stale markers and missing content, not correct glyph shaping or every intermediate frame. Server traces exclude capture buffers and correlate xdg commits at readback return; Qt used shared memory, egui and GPUI DMA-BUF.',
            'Send US virtual key d to the prior right draft before clicking. Hit (554,38) and (6,397) in adjacent 560 × 448 guest rasters, send x, then click the corresponding editor and append a or b. Compare each complete draft string and guest side with the expected sequence. Each reply has a 400 ms read window. Do not conflate the first withdrawal observation (no input) with the subsequent intervention.',
            'Retest on two physical monitors with different refresh rates, a real window drag, IME composition and a cable pull. Check lost capture, draft ownership and first visible focus before resuming writes. Test other compositors, Windows and macOS. These virtual modes do not establish panel timing, VRR, cable behavior or a universal recovery sequence.',
            'Use the desktop lab environment, offline Cargo dependencies, Qt Wayland, Wayland scanner and client headers, xkbcommon, Python with Pillow, dbus-run-session, Sway, swaymsg, grim 1.5 and jq. Keep the private run directories local. Only the numeric and categorized JSON is needed to publish.',
        ])
        + '<pre><code>' + escape(REPLAY) + '</code></pre></details>'
    )
