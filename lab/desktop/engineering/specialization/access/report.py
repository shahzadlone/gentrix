"""Report native host results separately from shared input and review paths."""
from html import escape
import json
from pathlib import Path

from ...report import ARMS, cards, panels

REPLAY = '''# Repository root. T = engineering staging root; K = release keeper executable.
# Use the semantic trial environment: PATH/LD_LIBRARY_PATH for the staged hosts,
# PYTHONPATH (Xlib), TCL_LIBRARY, TK_LIBRARY, HISTORY_LAVAPIPE and TRIAL_ELECTRON.
# Linux: Xvfb, xauth, mcookie, xdpyinfo, setxkbmap, GTK 3 + GI, D-Bus, Python
# dbus/Pillow, workspace fonts, rsvg-convert, libghostty-vt, AT-SPI, Orca,
# bwrap, Speech Dispatcher (generic/dummy/espeak-ng), Fcitx 5 + libime
# Chinese dictionary, GTK 3/4 and Qt input modules in input/deps/usr.
set -eu
r=$(mktemp -d)
a=lab/desktop/engineering/specialization/access
p=jwm-2.4.6-2-x86_64.pkg.tar.zst
mkdir "$r/deps"
curl -fsSL "https://geo.mirror.pkgbuild.com/extra/os/x86_64/$p" -o "$r/jwm.pkg"
echo "0d38310210a5bd349fcaa5563200d3e50d319e4943d17eb55921224ed5b47d06  $r/jwm.pkg" | sha256sum -c -
bsdtar -xf "$r/jwm.pkg" -C "$r/deps"
export JWM="$r/deps/usr/bin/jwm" ACCESS_PREFIX="$T/input/deps/usr"
bash "$a/run.sh" "$T/b" "$K" "$r/c" 883 egui iced slint gpui dioxus freya floem vizia &
pid=$!
bash "$a/run.sh" "$T/b" "$K" "$r/d" 884 rune qt quick gtk swing tk imgui electron
wait "$pid"
ACCESS_STAY=1 bash "$a/run.sh" "$T/b" "$K" "$r/e" 883 egui iced slint gpui dioxus freya floem vizia &
pid=$!
ACCESS_STAY=1 bash "$a/run.sh" "$T/b" "$K" "$r/f" 884 rune qt quick gtk swing tk imgui electron
wait "$pid"
python3 -B "$a/collect.py" "$r/results.json" "$r/c" "$r/d" --stay "$r/e" "$r/f"'''


def yes(item, key):
    return ('yes' if item[key] else 'no') if key in item else '—'


def all_of(item, *keys):
    return all(item.get(k) for k in keys)


def valid(row):
    return (row.get('away') == 'pane' and row.get('asleep') == 'parked'
            and all_of(row, 'same_shells', 'quiet', 'restored'))


def spoken(read):
    return all_of(read, 'orca', 'sink') and not read['peer']


def choice(row, stay=False):
    if 'digit' not in row:
        return '—'
    if row['target_ni']:
        return '你 → peer'
    if row['source_ni']:
        return '你 → source'
    if row['digit']:
        return '1 → source' if stay else '1 → peer'
    return 'no change' if row['unchanged'] else 'other'


def composition(row):
    if 'held' not in row:
        return '—'
    if row['raw']:
        return 'literal ni'
    if row['held']:
        return 'held + popup' if row['popup'] else 'held'
    return 'other'


def chapter(table, figure, bullets):
    rows = json.loads(Path(__file__).with_name('results.json').read_text())
    n = len(rows)
    native, paired, shared, failures = [], [], [], []
    for name, arms in rows.items():
        host = ARMS[name]
        d, s, g = (arms.get(k, {}) for k in ('direct', 'snapshot', 'guarded'))
        i, f = g.get('ime', {}), g.get('fresh', {})
        if 'exit' in arms:
            failures.append(f"{host} · driver exit {arms['exit']}")
        if 'stay_exit' in arms:
            failures.append(f"{host} · control exit {arms['stay_exit']}")
        control = arms.get('stay', {})
        for key, row in [('stage', d), ('snapshot', s), ('guarded', g), ('stay', control)]:
            if row.get('phase') != 'done':
                failures.append(f"{host} · {key} · {row.get('phase', 'not reached')} · {row.get('failure', 'interrupted')}")
        native.append([host, yes(d, 'pinyin'), composition(d), yes(d, 'popup_after'),
                       choice(d), choice(control, True), yes(d, 'first'), yes(d, 'at'), yes(f, 'host_at')])
        paired.append([host, f'{int(valid(s)) + int(valid(g))} / 2', s.get('decision', '—'),
                       yes(s, 'stale'), g.get('decision', '—'), yes(g, 'untouched'),
                       f.get('decision', '—'), yes(f, 'first')])
        shared.append([host, yes(i, 'literal'), yes(i, 'readable'), yes(i, 'retired'),
                       yes(f, 'selection'), yes(f, 'commit'), yes(f, 'result'), yes(f, 'range'),
                       ('yes' if spoken(f['speech']) else 'no') if 'speech' in f else '—'])

    direct = [r.get('direct', {}) for r in rows.values()]
    snapshots = [r.get('snapshot', {}) for r in rows.values()]
    guarded = [r.get('guarded', {}) for r in rows.values()]
    interrupted = [g.get('ime', {}) for g in guarded]
    fresh = [g.get('fresh', {}) for g in guarded]
    late = sum(valid(s) and s['decision'] == 'written' and s.get('duplicate') == 'closed'
               and s.get('stale', False) for s in snapshots if 'decision' in s)
    rejected = sum(valid(g) and g.get('decision') == g.get('duplicate') == 'revoked'
                   and g.get('untouched', False) for g in guarded)
    handed = sum(f.get('decision') == 'written' and all_of(f, 'selection', 'replace', 'pinyin',
                 'pending', 'commit', 'first', 'result', 'at', 'locked', 'stable') for f in fresh)
    both = sum(all_of(f, 'at', 'range') and spoken(f.get('speech', {})) for f in fresh)
    stay = [r.get('stay', {}) for r in rows.values()]
    complete = sum(rec.get('phase') == 'done' for rec in direct + snapshots + guarded + stay)
    matched = sum(d.get('phase') == c.get('phase') == 'done' and
                  all(d[k] == c[k] for k in ('pinyin', 'held', 'raw', 'popup', 'digit', 'unchanged', 'first'))
                  for d, c in zip(direct, stay))
    incompletes = ('<p><strong>Incomplete:</strong> ' + escape('; '.join(failures)) + '.</p>') if failures else ''
    return (
        '<h3>Can a frozen draft regain permission by accident?</h3>'
        '<p>Press F6 to stage a draft, then leave its pane before the message arrives. Visit the other shell, park both, wake them and return to the very same editor. Should the earlier request still type? We tested a policy that says <strong>no</strong>, even when every current focus check passes.</p>'
        + cards([
            ('Snapshot only', f'{late}/{n}', 'Delayed cedar appeared once in the shell after returning.', True),
            ('Watch focus loss', f'{rejected}/{n}', 'Same delay; both delivery attempts rejected. Neither prompt changed.', rejected != n),
            ('Fresh request', f'{handed}/{n}', 'Assistive edit, IME, host key, shell result and locked review.', handed != n),
            ('Selected result', f'{both}/{n}', 'Full range, Orca and dispatcher matched in the companion.', both != n),
        ])
        + f'<p>{complete}/{4*n} workspace runs completed. Each candidate ran four fresh two-shell sessions with the Rust keeper. The host handled real clicks, keys and window handoffs. The delayed message and focus guard live in the shared test driver, not the toolkit or keeper.</p>'
        + incompletes
        + panels('access-switch', [
            ('Queued input', table(['Host', 'Valid trips', 'Snapshot', 'Stale text', 'Guard', 'No write', 'Fresh F6', 'First x'], paired)
             + bullets([
                 'Type cedar in a GTK entry, freeze with F6 and hold the actual response. Click the peer, try that packet, type z, park via F8, try it again, type q while parked and resume via F9. Return to the source pane and use JWM task activation to uncover the same field.',
                 'Valid trip: ordinary checks refused the wrong pane and parked state, the shell IDs survived, only the peer gained z, and X focus and AT text returned. Now deliver the held request twice. Snapshot means the existing editor checks current focus, pane, owner, occupancy, stage status and exact text. Stale text requires exactly one cedar on the source and no peer change. Never execute this line.',
                 'The second run also listens on a separate X connection. A FocusOut from the field window, except a move into its child, permanently revokes this field. No write means both captures still match after delivery. A new editor gets a new lifetime, not a reset of the old one.',
             ])),
            ('Host without editor', table(['Host', 'Pinyin', 'Before switch', 'Popup after', '1 · switch', '1 · stay', 'Next z', 'Peer AT', 'Output AT'], native)
             + '<p>Type oak on the left, request Pinyin, type ni and switch to the willow peer <strong>inside the same native window</strong>. Press 1 there, disable the IME and press z. “Held” means neither captured line changed before the switch; it does not prove preedit. “No change” is relative to the pre-switch capture. Popup means a mapped override-redirect window of candidate-like size, not a recognized candidate.</p>'
             + f'<p><strong>Control:</strong> click the source instead, otherwise using the same keys. Fcitx status, raw versus held text, initial popup, literal digit versus no change and z routing agreed on {matched}/{n}. The control inserted 你 at the source on {sum(bool(c.get("source_ni")) for c in stay)}/{n}. A missing commit in both arms cannot be blamed on switching alone.</p>'
             + f'<p>Fcitx reported Pinyin on {sum(bool(d.get("pinyin")) for d in direct)}/{n} switched runs. The peer gained 你 on {sum(bool(d.get("target_ni")) for d in direct)}/{n}. The next z reached only the peer on {sum(bool(d.get("first")) for d in direct)}/{n}. Peer AT searches AT-SPI Text for the peer draft. Output AT searches for the fresh shell result later, with the companion closed. These scans had {sum(r.get("missing", 0) for r in direct + fresh)} inaccessible branches. Keypad Up yielded the peer draft in both speech logs on {sum(all_of(d.get("read", {}), "orca", "sink") for d in direct)}/{n}; a silent shortcut alone does not diagnose a toolkit.</p>'),
            ('Interrupted IME and review', table(['Host', 'Blur → ni', 'Readable', 'Retired', 'AT edit', 'Commit', 'Shell', 'Range', 'Spoken'], shared)
             + f'<p>In the guarded session, type birch in a new GTK entry and start ni. F6 was blocked with pending text and a popup on {sum(all_of(i, "engine", "held", "blocked") for i in interrupted)}/{n}. Click the other shell without choosing a candidate. On {sum(all_of(i, "literal", "lost_focus") and not i["pending"] for i in interrupted)}/{n}, the entry now held literal <code>birchni</code>, not 你. Check the unfocused entry via AT-SPI, type y through the host and reactivate the field. The draft survived and only the peer gained y on {sum(all_of(i, "routing", "retained", "quiet") for i in interrupted)}/{n}. Retired means the original AT-SPI address became unavailable after the field closed. Blur is not erasure.</p>'
             + f'<p>Fresh request: AT-SPI selects mist in <code>echo mist</code>; keyboard replaces it with pine. Commit hao with Space, require <code>echo pine好</code> from GTK and AT-SPI, then F6. Only the host adds x and Return after exact prompt and sibling checks. Focus returned automatically after staging on {sum(bool(f.get("auto")) for f in fresh)}/{n}; otherwise allow a click after one second. Require a distinct output row and prompt. Select the captured result <code>pine好x</code> with Home, Shift+End in a read-only entry. Spoken requires the complete result in one Orca utterance and the private Speech Dispatcher text sink, with no peer token. No audio quality inference.</p>'),
        ])
        + '<p><strong>Architecture:</strong> give each draft a revocable input lifetime. Change it on pane switches as well as native focus loss; a switch inside one window may emit no window-focus event. Serialize validation with delivery. This observer is not atomic with a keeper write, does not cover compositor or network races, and cannot decide whether a user intended an IME blur to commit. Keep unfinished text local and require explicit review before sending.</p>'
        + '<p>One ordered pass per host on two simultaneous authenticated Xvfb seats, 1344 × 900, software requested, reduced motion, US layout, Fcitx 5, GTK 3 companion, JWM and isolated speech services. GPUI uses normal-window matching, Floem waits for click focus on the stage and Tk is admitted to the WM. These are instrumented workspace adapters, not toolkit text widgets. A successful companion result cannot establish built-in terminal accessibility, candidate narration, accessible scrollback, or behavior on Wayland, macOS or Windows. Two preliminary egui and GPUI trials placed the interruption before the guarded race; the reported pass puts it afterward so both races start alike.</p>'
        + '<details><summary>Reproduce the input and ownership trials</summary><pre><code>' + escape(REPLAY) + '</code></pre></details>'
    )
