"""Render only the local, sanitized semantic-input measurements."""
from html import escape
import json
from pathlib import Path

REPLAY = '''# Repository root, Linux x86_64. T = foundry staging root with b/release/<name>
# and input/deps/usr (Fcitx 5 incl. libime Chinese data, GTK 3/4 and Qt modules).
# K = Rust keeper executable. Keep the scoped engineering exports PATH, LD_LIBRARY_PATH,
# PYTHONPATH (Python Xlib), TCL_LIBRARY, TK_LIBRARY, HISTORY_LAVAPIPE, TRIAL_ELECTRON.
# Need Xvfb, xauth, mcookie, xdpyinfo, setxkbmap, GTK 3, GI, dbus, Pillow, workspace
# fonts, rsvg-convert, libghostty-vt, AT-SPI, bwrap, Orca, gdbus, dbus-run-session,
# Speech Dispatcher with generic, dummy and espeak-ng, curl, bsdtar, sha256sum.
set -eu
r=$(mktemp -d)
s=lab/desktop/engineering/semantic
mkdir "$r/deps"
p=jwm-2.4.6-2-x86_64.pkg.tar.zst
curl -fsSL "https://geo.mirror.pkgbuild.com/extra/os/x86_64/$p" -o "$r/jwm.pkg"
echo "0d38310210a5bd349fcaa5563200d3e50d319e4943d17eb55921224ed5b47d06  $r/jwm.pkg" | sha256sum -c -
bsdtar -xf "$r/jwm.pkg" -C "$r/deps"
export JWM="$r/deps/usr/bin/jwm" ACCESS_PREFIX="$T/input/deps/usr"
bash "$s/run.sh" "$T/b" "$K" "$r/a" 883 egui iced slint gpui dioxus freya floem vizia &
first=$!
bash "$s/run.sh" "$T/b" "$K" "$r/b" 884 rune qt quick gtk swing tk imgui electron
wait "$first"
# For the observed incomplete trials only; never replace a complete record.
runs=("$r/a" "$r/b")
if test -f "$r/a/records/gpui.failed"; then
  JWM_MATCH=normal bash "$s/run.sh" "$T/b" "$K" "$r/c" 883 gpui
  runs+=("$r/c")
fi
if test -f "$r/a/records/floem.failed"; then
  SEMANTIC_SLOW=1 bash "$s/run.sh" "$T/b" "$K" "$r/d" 883 floem
  runs+=("$r/d")
fi
if test -f "$r/b/records/tk.failed"; then
  SEMANTIC_ADMIT=1 bash "$s/run.sh" "$T/b" "$K" "$r/e" 884 tk
  runs+=("$r/e")
fi
if test -f "$r/d/records/floem.failed"; then
  JWM_ON_CLICK=1 bash "$s/run.sh" "$T/b" "$K" "$r/f" 883 floem
  runs+=("$r/f")
fi
if test -f "$r/f/records/floem.failed"; then
  JWM_ON_CLICK=stage bash "$s/run.sh" "$T/b" "$K" "$r/g" 883 floem
  runs+=("$r/g")
fi
# Independent line readout, ATK read command and Fcitx preview crossover.
export SEMANTIC_ARM=preview
(
  bash "$s/run.sh" "$T/b" "$K" "$r/h" 883 egui iced slint dioxus freya vizia
  JWM_MATCH=normal bash "$s/run.sh" "$T/b" "$K" "$r/j" 883 gpui
  JWM_ON_CLICK=stage bash "$s/run.sh" "$T/b" "$K" "$r/k" 883 floem
) &
first=$!
bash "$s/run.sh" "$T/b" "$K" "$r/i" 884 qt quick rune gtk swing imgui electron
SEMANTIC_ADMIT=1 bash "$s/run.sh" "$T/b" "$K" "$r/l" 884 tk
wait "$first"
# Additional internal range traces, excluded from the primary denominator.
bash "$s/run.sh" "$T/b" "$K" "$r/m" 883 vizia
bash "$s/run.sh" "$T/b" "$K" "$r/n" 884 electron
python3 -B "$s/collect.py" "$r/results.json" "${runs[@]}" --preview "$r"/{h,i,j,k,l} --traces "$r"/{m,n}
# Extra batches: use fresh output dirs on either free display, append all dirs to collect.
# Historical driver development failures, if retained, go after --pilots.
# Keep raw private diagnostics out of published reports.'''


def spoken(record):
    return record['orca'] and record['sink'] and not record['peer']


def edited(sample):
    return (sample['range'] and sample['replaced'] and spoken(sample['selection'])
            and spoken(sample['word']))


def composed(sample):
    return all(sample[key] for key in (
        'engine', 'held', 'cancel', 'no_popup', 'popup', 'still_pending', 'chosen', 'gone'
    ))


def output(sample):
    return all(sample[key] for key in ('quiet', 'first', 'output', 'locked', 'review_at', 'stable'))


def composition_path(samples):
    def classify(s):
        if s['chosen']:
            return 'commit'
        if s['raw']:
            return 'literal'
        if s['held'] and s['popup']:
            return 'popup only'
        return 'other'

    ends = [classify(s) for s in samples]
    return ends[0] if ends[0] == ends[1] else ' / '.join(ends)


def shift(samples):
    a, b = samples
    if len(a['popup']) == len(b['popup']) == 1:
        return b['popup'][0][0] - a['popup'][0][0]
    return None


def pair(samples, test):
    return ('neither', 'before', 'after', 'both')[sum(1 << i for i, sample in enumerate(samples) if test(sample))]


def preview_section(data, table, bullets):
    tested = {name: row for name, row in data['preview'].items() if row}
    n = len(tested)
    samples = list(tested.values())
    traces = [row['trace'] or data['trace_repeats'].get(name, {}).get('trace') for name, row in tested.items()]
    captured = [trace for trace in traces if trace]
    short = sum(
        trace['mixed_full'] and trace['queries'] == [0, 7, 8] and trace['runs'] == [[0, 7]] * 3
        and trace['shorter'] and trace['ascii_full'] and trace['view_full']
        for trace in captured
    )
    rows = []
    for control, label in (('ascii', 'Entry · cedarA42x'), ('mixed', 'Entry · cedar好42x'),
                           ('view', 'TextView · cedar好42x')):
        group = [r[control] for r in samples]
        rows.append([
            label,
            str(sum(s['whole'] and s['start']['full'] and s['end']['full'] for s in group)),
            str(sum(spoken(s['focus']) for s in group)),
            str(sum(s['truncated'] for s in group)),
            str(sum(s['requested'] and spoken(s['read']) for s in group)),
        ])
    both = sum(
        s['initial']['phonetic'] and s['changed_mode'] and s['pending'] and spoken(s['read_candidate'])
        and s['commit'] and s['alternative'] and spoken(s['read_other']) and s['cancel']
        for s in samples
    )
    stale = sum(s['reported_first'] and spoken(s['next_speech']) and s['second_han']
                and not s['next_match'] for s in samples)
    return (
        '<h3>Where did the last character go?</h3>'
        f'<p>In a fresh session on {n} hosts, swap panes, then compare two nine-character output lines from the same shell. '
        'Only A versus 好 differs. Present them in separate read-only GTK entries, then present the identical mixed-script output in a read-only GTK TextView. '
        'No trailing newline or reconstructed suffix. Counts below are per control, not additional hosts.</p>'
        + table(['Read-only control', 'AT text + both lines', 'Full on focus', 'Orca one short', 'Full on F7'], rows)
        + bullets([
            f"Each shell is staged with a fixed arithmetic command independent of the IME trial. Require a real host x and Return, exact command and both result rows, and an unchanged peer. Both terminals stayed unchanged through review in {sum(s['stable'] for s in samples)}/{n} sessions. AT checks GetText and LINE granularity at offsets 0 and 8. Full speech requires both Orca and dispatcher text.",
            f"In {short}/{len(captured)} retained Orca traces the mixed entry supplied [0,9) as a line. Attribute queries at 0, 7 and 8 all returned [0,7), excluding the final two positions. Orca’s range walk extended through offset 7 but not 8 and fetched [0,8) for speech. The ASCII entry and mixed TextView both used [0,9). This localizes the loss to attribute-based reading, not shell bytes or the synthesizer. Two missing internal traces were collected separately on Vizia and Electron; their repeat outcomes are not pooled.",
            "Use a read-only TextView for this mixed-script result. Provide a deliberate Read command too: F7 emits a GTK ATK announcement containing the focused control’s current contents. The companion never calls the dispatcher or supplies a reference answer. Focus and F7 were sampled separately; this is one short matched pair in fixed order, not a test of multiline or general Unicode coverage.",
        ])
        + '<h3>Fcitx’s commit preview is not the highlighted candidate</h3>'
        + f'<p>After the swap, the same entry first exposed the spelling hao. On the isolated Fcitx bus only, switch from Composing pinyin to Commit preview. '
        f'F7 announces only GTK’s live preedit, not the candidate window. In {both}/{n} sessions both speech checkpoints contained 好 before Space committed it and 你 before Escape cancelled it, with the previous committed text intact.</p>'
        + f'<p><strong>Do not present this as candidate review.</strong> On a fresh hao composition, press Down, F7, Space. '
        f'In {stale}/{n}, Orca and the dispatcher gave 好 but Space actually committed 浩. '
        'Treat preedit as provisional. Require a selection-aware IME interface and verification against committed text before claiming accessible candidate navigation. The F7 path is an experimental companion feature, not a built-in Orca shortcut.</p>'
    )


def section(table, bullets):
    evidence = json.loads(Path(__file__).with_name('results.json').read_text())
    hosts, failures = evidence['hosts'], evidence['failures']
    direct, assisted, rows = [], [], []
    moved = untouched = grabs = 0
    for host, record in hosts.items():
        if not record:
            rows.append([host] + ['incomplete'] * 9)
            continue
        bare, field = [[record[arm][phase] for phase in ('before', 'after')] for arm in ('direct', 'assisted')]
        direct.extend(bare)
        assisted.extend(field)
        delta = shift(field)
        moved += delta == field[1]['field_x'] - field[0]['field_x'] == 540
        untouched += record['direct']['swap'] and record['assisted']['swap']
        grabs += record['failed_key_grab']
        rows.append([
            host, pair(bare, lambda s: s['replacement']), composition_path(bare),
            pair(field, edited), pair(field, composed), str(delta) if delta is not None else '—',
            pair(field, lambda s: s['auto'] and s['first']), pair(field, output),
            pair(field, lambda s: s['lead_full']), pair(field, lambda s: spoken(s['selected_output'])),
        ])
    n = len(assisted)
    completed = n // 2
    failed = ', '.join(f"{f['host']} ({f['reason']}, batch {f['batch']}, exit {f['exit']})" for f in failures)
    return (
        '<h3>Does a spoken edit reach the right live shell?</h3>'
        f'<p>Completed {completed}/{len(hosts)} paired journeys, including three with altered window-manager conditions. '
        f'{sum(edited(s) for s in assisted)}/{n} companion edits had both old and replacement words in Orca and at Speech Dispatcher. '
        'The first Dioxus edit had the right AT range and replacement but neither speech match. '
        f'{sum(output(s) for s in assisted)}/{n} produced the expected shell result without changing the other terminal. '
        f'After selecting the result in a new read-only entry, {sum(spoken(s["selected_output"]) for s in assisted)}/{n} '
        'reached both speech checkpoints. This is evidence for an external GTK 3 text path, not built-in screen-reader support.</p>'
        + table(['Host', 'Bare edit', 'Bare IME', 'Spoken edit', 'Compose', 'Popup Δx', 'Auto + key',
                 'Result', 'First full', 'Selected full'], rows)
        + '<p>Each cell compares the same logical Shell on the left before a real drag and on the right after it. '
        'Bare IME: literal means the letters reached the shell verbatim; popup only means the draft held and a popup appeared without the chosen character reaching the shell. Popup Δx is in display pixels. '
        'Auto + key requires automatic window-manager focus return and the first host character in the correct terminal.</p>'
        + bullets([
            f"Bare stage: type mist, Ctrl+Shift+Left, then cedar (brook after the swap). Require just the replacement, not its presence somewhere in the line. In {sum(s['inserted'] for s in direct)}/{n}, the replacement appeared between mis and t instead. "
            f"Orca and the sink both gave the selection in {sum(spoken(s['selection']) for s in direct)}/{n}. "
            f"Fcitx reported Pinyin {sum(s['engine'] for s in direct)}/{n} times; the full line after choice was correct {sum(s['exact'] for s in direct)}/{n} times. Clear via Right and Backspace, never execute this line. Clean prompts: {sum(s['empty'] for s in direct)}/{n}; unchanged peer: {sum(s['peer'] for s in direct)}/{n}.",
            f"On the bare stage {sum(s['raw'] for s in direct)}/{n} delivered the phonetic letters. {sum(s['held'] and bool(s['popup']) for s in direct)}/{n} held the draft with a popup; {sum(s['chosen'] for s in direct)}/{n} inserted the chosen character even allowing a wrong prefix. A visible candidate window alone does not establish input support.",
            "Companion: fresh shells. Click the external entry; type echo mist and select mist with the same keys. Require AT-SPI range [5,9], exact replacement, and speech for mist and for the replacement on a second word selection. End collapses the selection. No simulated accessibility labels count as speech.",
            f"Compose: require active Pinyin, ma preedit with F6 blocked and Escape clearing it, no candidate window then a mapped popup, unchanged committed text with pending hao or ni, preedit and popup still present after Down/Up, then 1 for 好 or Space for 你 and the popup gone. {moved}/{completed} popup origins moved the same 540 px as the entry. "
            f"The chosen character reached both speech checkpoints during navigation in {sum(spoken(s['candidate_speech']) for s in assisted)}/{n}. The exact post-choice phrase occurred in Orca’s log in {sum(s['commit_mentioned'] for s in assisted)}/{n}. Popup geometry and a correct commit do not prove the candidate list was spoken.",
            "F6 freezes the entry. Require focus, exact field and AT text, no preedit, the active, live Shell, and unchanged captures. Send only the checked UTF-8 line via the epoch-pinned keeper. No Enter in that write. Close the companion. Check X focus including child proxies for up to one second, then use a recorded click if needed. No driver focus assignment. Append x or y through the host; require the exact line and untouched willow peer before pressing Return.",
            f"Result: require the complete capture including command, separate output row and fresh prompt. echo cedar好$((6*7))x must yield cedar好42x; echo brook你$((7*9))y must yield brook你63y. Also require the read-only entry, created from the output row, to expose that AT text and block z and F6, with both captures stable. "
            f"Both sessions preserved both captures through the swap for {untouched}/{completed} hosts. The second handback after reading was automatic {sum(s['return']['auto'] for s in assisted)}/{n} times.",
            f"First full: the next Orca utterance after the read-only field announcement was the entire result. In {sum(s['lead_partial'] for s in assisted)}/{n}, that utterance instead lacked the final host key. Selected full: Home then Shift+End; require the full result in one Orca utterance and in the private dispatcher’s text, with no peer token. Do not rely on focus speech alone.",
            f"With the entry closed, the shell output occurred in AT-SPI Text in {sum(s['host_at'] for s in assisted)}/{n} walks ({sum(s['missing'] for s in assisted)} inaccessible branches); keypad current/previous line yielded it in {sum(spoken(s['host_output']) for s in assisted)}/{n}. "
            f"Keypad Up also yielded the full result in {sum(spoken(s['review']) for s in assisted)}/{n} read-only controls; {grabs}/{completed} Orca logs reported at least one zero KP_Up grab ID, which can also happen with duplicate bindings. A silent keypad trial here cannot diagnose the toolkit. Word and range selections are separate positive controls.",
        ])
        + preview_section(evidence, table, bullets)
        + '<p><strong>Decision:</strong> keep composition, selection and output review on a real text surface. '
        'Gate handback on the owning window and pane, and verify the next key. Keep candidate narration and reliable keyboard review open as accessibility gates. '
        'This fixed-command experiment does not authorize forwarding arbitrary shell input or claim accessible scrollback.</p>'
        + '<p>One paired run per adapter, not a reliability rate. Reduced motion, software rendering requested, '
        'private 1344 × 900 Xvfb and JWM 2.4.6 click-to-focus, separate home and D-Bus per host, '
        'GTK 3.24.52, Fcitx 5.1.25, Orca 51.2, Speech Dispatcher 0.12.1. '
        'XTEST; pending sampled after 290 ms in the entry and 350 ms on the stage; speech windows drain before each key sequence and read 430 ms afterwards. '
        'Late speech can cross windows. Generic speech module text was captured with null audio, not evaluated for pronunciation. '
        'Popup evidence uses visible override-redirect window dimensions, not OCR. Not a Wayland, live desktop or user study.</p>'
        + (f'<p>Incomplete attempts kept separately: {escape(failed)}. Counts above use complete pairs only.</p>' if failed else '')
        + '<p>Conditions differ: for GPUI, a client without WM_CLASS, match normal windows rather than class to remove decorations. '
        'Tk opts out of window management on X11; the separate intervention unmaps the private stage, clears override-redirect and remaps it. '
        'Its handback is conditional, not a stock pass. Floem missed the peer marker both initially and with an extra 600 ms before typing and 75 ms between letters. '
        'Deferring focus until click for all windows restored bare input but lost entry focus. Deferring it only on the stage, not the companion, completed both phases. '
        'Chromium’s 1343 × 899 opening size was configured to 1344 × 900 before input. '
        f"The separate pilot failures ({len(evidence['pilot_failures'])}) were driver setup: three GTK child-proxy focus checks, a Chromium size check, a receipt parser and an AT-SPI argument type.</p>"
        + '<details><summary>Replay managed input and output trials</summary><pre>'
        + escape(REPLAY) + '</pre></details>'
    )
