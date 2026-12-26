"""Offline return-path evidence. All timing values come from the saved trials."""

from html import escape
import json
from pathlib import Path
from statistics import median

LABELS = {'egui': 'egui', 'iced': 'Iced', 'slint': 'Slint', 'gpui': 'GPUI',
          'dioxus': 'Dioxus Native', 'freya': 'Freya', 'floem': 'Floem', 'vizia': 'Vizia',
          'rune': 'Rune', 'qt': 'Qt Widgets', 'quick': 'Qt Quick', 'gtk': 'GTK',
          'swing': 'Swing', 'tk': 'Tk', 'imgui': 'Dear ImGui', 'electron': 'Electron'}

REPLAY = '''# From the repository root, in the staged Linux environment. T/b and U
# contain release/ (workspace and matrix respectively); K is the keeper binary.
# Requires the staged X11/Python packages, Electron, Java, fonts and lavapipe.
set -eu
E=lab/desktop/engineering/returnpath
A=$(mktemp -d /tmp/gentrix-return.XXXXXXXX)
bash "$E/run.sh" normal "$T/b" "$A/normal" "$K"
bash "$E/run.sh" fault "$T/b" "$A/fault" "$K"
bash "$E/run.sh" tk "$U" "$A/tk" "$K"
bash "$E/run.sh" handoff "$T/b" "$A/handoff" "$K" & transfer=$!
env -u DISPLAY -u WAYLAND_DISPLAY -u XAUTHORITY python3 -B "$E/idle.py" "$A/idle" "$K"
wait "$transfer"
bash "$E/run.sh" renderer "$T/b" "$A/renderer" "$K"
bash "$E/run.sh" boundary "$T/b" "$A/boundary" "$K"
bash "$E/run.sh" gate "$T/b" "$A/gate" "$K"
python3 -B "$E/collect.py" "$A" "$A/results.json"'''


def subset(rows, **criteria):
    return [r for r in rows if all(r.get(k) == value for k, value in criteria.items())]


def middle(rows, key):
    numbers = [r[key] for r in rows if key in r]
    return f'{median(numbers):.1f}' if numbers else '—'


def complete(rows):
    return [r for r in rows if r.get('step') == 'finished' and 'error' not in r]


def rotations(data, table, bullets):
    visits = data['normal']
    good = complete(visits)
    rows = []
    for name in data['clients']:
        trials = subset(visits, host=name)
        direct = subset(trials, fenced=False)
        fenced = subset(trials, fenced=True)
        rows.append([LABELS[name], str(len(complete(direct))), str(len(complete(fenced))),
                     middle(fenced, 'fence_ms'), str(len(complete(subset(trials, slot=1)))),
                     str(len(complete(trials)))])
    failed = [f"{LABELS[r['host']]} · slot {r['slot']} · {r['step']} · "
              f"{r['hold_ms']} ms hold · {r.get('responses', 0)} replies · "
              + ('fenced' if r['fenced'] else 'immediate') for r in visits if 'error' in r]
    first = subset(visits, slot=1)
    later = [r for r in visits if r['slot'] > 1]
    return (
        '<h3>Can the first key after return be trusted?</h3>'
        '<p><strong>Count receipts, not just successful redraws.</strong> A private Xvfb seat hosted all 16 resident workspace presenters. A balanced 16-row order rotated each host through every slot; the second block reversed the focus policy within each host–slot pair. The first visit followed one second of global quiet. These are short remaps, not a repeat of the nine-hour test.</p>'
        + table(['Presenter', 'Immediate / 16', 'Fenced / 16', 'Fence p50 ms', 'First / 2', 'Draft + job / 32'], rows)
        + bullets([
            f"{len(good)} of {len(visits)} visits passed: {len(complete(first))}/{len(first)} first and {len(complete(later))}/{len(later)} later. Individual windows stayed hidden for a median {median(r['hidden_ms'] for r in visits) / 1000:.1f} s. The first input was F8 from active or F9 from pre-parked; release was immediate or after 20 ms.",
            'Map, verify a full workspace frame, then select and check the input window. Fenced visits verified one additional frame after focus. This cost a median ' + middle(visits, 'fence_ms') + ' ms including controller rendering, transfer and pixel checks. It is not a hardware latency or a suggested delay.',
            'One physical-style XTEST press per command; watch the raw pipe for 50 ms after the first F-key reply. Reject a duplicate before forwarding anything and end that visit, without retrying. Failed visits: ' + ('; '.join(failed) if failed else 'none') + '.',
            f"Each success required the same unsubmitted Bash draft, a real appended letter and Backspace, and a second shell's numbered FIFO-driven job. That job changed while parked in {len(subset(good, changed=True))} returns and stayed unchanged in {len(subset(good, changed=False))}; both were intentional. Each then had to advance again, with an exact sequence in its append log. {len(subset(good, blocked=True))} F8-first visits also tested an ordinary key while parked. Matching a stale screenshot would not pass.",
            'The extra frame and its elapsed time are coupled. A small difference in these paired observations is not a failure-rate estimate or proof that a redraw fixes input.'
        ]))


def ownership(data, table, bullets):
    base = data['handoff']
    crossed = data['boundary']
    rows = []
    for name in data['clients']:
        held = subset(base, host=name, mode='held')
        free = subset(base, host=name, mode='released')
        tests = subset(crossed, host=name)
        rows.append([LABELS[name], str(len(subset(held, unexpected=True))),
                     str(len(subset(free, unexpected=True))),
                     str(len(subset(tests, mode='cross', unexpected=True))),
                     str(len(subset(tests, mode='clean', unexpected=True))),
                     str(len(subset(tests, restored=True)))])
    controls = []
    for mode, title in [('immediate', 'immediate'), ('delay', '70 ms delay'), ('frame', 'verified frame')]:
        trials = subset(base, mode=mode)
        controls.append(f'{title} {len(subset(trials, unexpected=False))}/{len(trials)}')
    return (
        '<h3>Who owned the press?</h3>'
        '<p>A different X window received the original key-down, verified on its event queue. Either transfer focus with the key still held or release it first. The new presenter should report <strong>nothing</strong> in both cases. The first four columns count unexpected input; lower is better. Only the last column counts successes.</p>'
        + table(['Presenter', 'Held / 4', 'Released / 4', 'Held through frame / 4', 'Released then frame / 4', 'Real aa edits / 8'], rows)
        + bullets([
            'First control: two F8 and two letter-a handoffs per host, with 20 ms holds. For presses started on the selected host instead, exactly one receipt was observed: ' + ', '.join(controls) + '. This separate run used one presenter at a time and a 100 ms observation window; do not pool it with the resident rotation.',
            'Second control: check X key state, hold a across a verified post-focus picture, or release it before granting focus and painting. Quarantine every transfer receipt. Then send two fresh a presses, require exactly two replies, forward those actual replies, read draftaa from the keeper and erase both. No timing-based deduplication.',
            'Dioxus Native and Vizia reported keys that began in the other window, even when a new picture was verified. This isolates a focus-boundary hazard, not the internal cause of every historical duplicate. These were adapter receipts; the experiment did not leak them into a PTY.',
            'Bind key-down to the current window and writer generation. Treat focus-state reconstruction as state, not typing. Reject inherited held keys until release without dropping genuine repeated letters. Qualify shortcuts, text and composition separately on each target OS.'
        ]))


def enforced(data, table, bullets):
    trials = data['gate']
    rows = []
    def count(records, key):
        return sum(r['counts'].get(key, 0) for r in records)
    for name in data['clients']:
        records = subset(trials, host=name)
        rows.append([LABELS[name], str(sum(r['edits'] for r in records)),
                     str(count(records, 'held')), str(count(records, 'unwitnessed')),
                     str(count(records, 'old window') + count(records, 'old writer')),
                     str(count(records, 'pregrant')), str(count(records, 'lost focus')),
                     str(count(records, 'replayed'))])
    pilots = []
    for key, title in [('gate_pilot', 'Direct XI2 selection on toolkit windows'),
                       ('gate_initial', 'Initial source-receipt check')]:
        if key in data:
            records = data[key]['samples']
            pilots.append(f'{title}: {len(complete(records))}/{len(records)} complete')
    note = ('<p>Separate development arms, not pooled: ' + '; '.join(pilots) +
            '. Selecting events on the client window interfered with delivery. The next arm stopped on source-boundary assertions, before the two affected transfers. The final controller rejects queued and uncorroborated messages individually and still requires every legitimate edit. All records are retained.</p>') if pilots else ''
    return (
        '<h3>Enforce ownership in the controller</h3>'
        + f"<p><strong>{len(complete(trials))}/{len(trials)} guarded handoffs completed.</strong> Actually move focus between two different presenters with a or F8 still down. Do not wait to move focus. The controller withholds the right to write until the server shows a clean release, then requires a fresh key-down and forwards the actual native reply, never the expected string.</p>"
        + '<p>The first numeric column counts exact double edits and restoration of both drafts. All other columns count rejected messages. A zero in Held means no such reply was caught while blocked, not that the gate was skipped.</p>'
        + table(['Receiver', 'aa / 6', 'Held', 'No press', 'Old grant / 8', 'Queued', 'Lost focus / 2', 'Replay / 12'], rows)
        + bullets([
            f"All {len(trials)} trials exercised a press already down at transfer. The gate deferred {count(trials, 'deferred')} grants and reopened {count(trials, 'released')} after release. It rejected {count(trials, 'held')} held-key receipts and {count(trials, 'unwitnessed')} receipts without matching key-downs. Neither could type into the new pane or activate Park.",
            f"Stamp each inbound message with keeper epoch, window identity, focus generation, pane, writer generation and a serial. Withhold real messages across switches and switch away and back to the same pane or window. The gate rejected {count(trials, 'old window')} old-window and {count(trials, 'old writer')} old-writer messages, plus {count(trials, 'lost focus')} after an unexpected focus loss. Drain unclaimed prior-generation bytes before rebinding: {count(trials, 'pregrant')} lines, including a deliberately unread native q per trial.",
            f"After transfer, pane change and focus recovery, send two consecutive a presses and two Backspaces. Require draftaa in exactly the intended shell and exact restoration of both shells. {count(trials, 'accepted')} genuine actions admitted; {count(trials, 'replayed')} repeat submissions of an already accepted packet rejected by serial, not by a timer. The 50 ms held-input observation is not the admission rule.",
            'Scope: four unmodified keys on an isolated XTEST seat. XI2 press witnesses on this private server stand in for a local event-origin API. Do not install a global keyboard listener in the product. The legacy pipe has no source serial; a sufficiently late, identical old reply arriving after a new press is not distinguishable in general. Stamp events at origin in production, bind them to keeper-authorized writers and qualify IME, modifiers and native repeat separately.'
        ]) + note)


def idle_control(data, table):
    traces = data['idle']
    rows = []
    for first in (True, False):
        arm = [r for r in traces if (r['slot'] == 1) == first]
        paired = {}
        for r in arm:
            key = (r['host'], r['slot'], r['epoch'] // 32)
            paired.setdefault(key, {})[r['idle']] = r['result_ms']
        differences = [cell[True] - cell[False] for cell in paired.values()]
        rows.append(['First' if first else 'Later', str(len(paired)),
                     middle(subset(arm, idle=True), 'result_ms'),
                     middle(subset(arm, idle=False), 'result_ms'),
                     f'{median(differences):+.2f}', str(sum(d > 0 for d in differences)),
                     str(len(subset(arm, changed=True))), str(len(subset(arm, ready_changed=True)))])
    return (
        '<h3>Idle affects timing. Does it change the transcript?</h3>'
        '<p>Remove the GUI. Rotate 16 Bash PTYs on one keeper, twice matching each position after a one-second idle against the same position with no added pause. Reverse the condition order in the second crossover. Time from sending the original counter command to seeing its result, including keeper process launches. Differences below are paired medians, not differences of medians.</p>'
        + table(['Slot', 'Pairs', 'Idle p50 ms', 'Busy p50 ms', 'Paired Δ ms', 'Idle slower', 'Changed at result', 'Changed at prompt'], rows)
        + f"<p>{len(subset(traces, early=True))} of {len(traces):,} first result captures lacked the next complete prompt. Compare across park and resume immediately, then again on the same command after seeing that prompt. A first-slot timing effect does not establish why the earlier overnight runs saw text changes. This control is shorter, uses a different load and cannot rule out races. Compare stable drafts exactly; validate running output by sequence and ownership instead.</p>")


def recovery(data, table, bullets):
    faults = data['fault']
    rows = []
    for name in data['clients']:
        cells = [LABELS[name]]
        for fault in ('kill', 'timeout'):
            result = complete(subset(faults, host=name, fault=fault))
            cells.extend([middle(result, 'visible_ms'), middle(result, 'ready_ms')])
        rows.append(cells)
    killed = complete(subset(faults, fault='kill'))
    stopped = complete(subset(faults, fault='timeout'))
    rows.append(['Median across hosts', middle(killed, 'visible_ms'), middle(killed, 'ready_ms'),
                 middle(stopped, 'visible_ms'), middle(stopped, 'ready_ms')])
    crash = data['renderer'][0]
    electron = ('The renderer-only trial did not complete.' if not complete([crash]) else
                f"Electron’s render-process-gone reported {crash['reported']}. The browser parent remained alive but no F9 arrived in {crash['wait_ms']:.0f} ms. Closing the scene pipe yielded exit {crash['exit']}; a fresh unmodified client showed the recovered panes after {crash['visible_ms']:.1f} ms and completed the live edit and job check after {crash['ready_ms']:.1f} ms.")
    return (
        '<h3>Injected failures only · recover without replay</h3>'
        + f'<p><strong>{len(killed)}/16 active losses and {len(stopped)}/16 frozen restores recovered.</strong> One fresh two-PTY session per fault per host. Times in ms start <em>after</em> the old process and window are gone. Visible includes reconstructing the session and, if parked, a new Recover-tab click. Ready also includes a real edit, deletion, next job result and verified frame. Single observations, not platform rankings.</p>'
        + table(['Presenter', 'Kill → visible', 'Kill → ready', 'Freeze → visible', 'Freeze → ready'], rows)
        + bullets([
            'Active loss: submit once with Enter, observe the file append and a new unfinished Readline draft in the keeper, then SIGKILL the disposable presenter group before publishing that result to the old window. This is not a keeper crash or power loss.',
            'Timeout: park and confirm both writers revoked, stop the presenter group, issue F9 once, allow 2 s for a response and 200 ms for shutdown, then terminate without thawing the queued key. These deadlines are excluded from the table. Reopen parked, block a letter, then require a separate user action. Never resend F9 or Enter.',
            'Close the old session object. Advance the second job with no client alive. Reopen from SQLite against the same keeper epoch; require its new result and a subsequent increment, exact draft preservation, one append and no accidental draft submission. The harness supervised replacement; these clients do not thereby acquire automatic self-repair.',
            electron,
            'A separate process-list injector could not identify an Electron renderer and sent no renderer-only signal. That failed setup remains separate. The successful targeted trial wrapped only the victim to call Electron’s forcefullyCrashRenderer API on its displayed webContents. It does not diagnose the historical eight-hour miss.',
            'Keep PTY ownership outside the presenter. Monitor input receipts and renderer health independently of parent liveness. After a lost receipt, discard the old input channel, reconcile keeper state, and require a fresh decision for ambiguous actions. This is a recovery policy, not proof of exactly-once delivery under arbitrary failures.'
        ]))


def tk_control(data, table):
    trials = data['tk']
    rows = []
    for name, mode, title in [('tk', 'alternating', 'Tk · alternating / remap'),
                              ('tk', 'fixed', 'Tk · fixed / remap'),
                              ('tk', 'mapped', 'Tk · alternating / mapped'),
                              ('qt', 'alternating', 'Qt Widgets · alternating / remap')]:
        group = subset(trials, host=name, mode=mode)
        good = complete(group)
        rows.append([title, str(len(subset(good, focus='map'))), str(len(subset(good, focus='paint'))),
                     str(sum(bool(r['at_marker']) for r in good)),
                     str(sum(bool(r['steady']) for r in good)), str(len(group) - len(good))])
    return (
        '<h3>Isolate the old Tk image failure</h3>'
        '<p>Use the original matrix releases, not the workspace bitmap path. Grow the real Bash transcript in a 68 × 16 PTY. Alternate split widths 448 and 672 against parked width 560, or fix it at 560; also keep the window mapped to remove remap churn. Feed identical fields before and after park even if a prompt arrives later. Compare the same 390 × 390 RGB interior at the header marker and again after settling. Keep changed-pixel counts and bounding boxes on mismatch.</p>'
        + table(['Layout', 'Focus at map / 16', 'After paint / 16', 'Marker differs', 'Settled differs', 'Aborted'], rows)
        + '<p>No recurrence in completed checks. The fixed-width Tk arm lost focus before its first F8 in the map-first condition; no injection was made and the arm stopped. Those missing visits are not pixel passes. One presenter and one keeper at a time remove shared-window interference, not just elapsed time. Do not clear the earlier third-return failures, or attribute them to this newer Tk adapter.</p>')


def section(table, bullets):
    data = json.loads(Path(__file__).with_name('results.json').read_text())
    rejected = data.get('rejected', {}).get('samples', [])
    note = (f'<p>Excluded from all rates: {len(rejected)} records from an invalid repeat-input harness that compared against a literal backslash-n. The complete corrected arm was run separately. Failure indices and the rejected run are preserved in the saved data.</p>' if rejected else '')
    return (rotations(data, table, bullets) + ownership(data, table, bullets)
            + enforced(data, table, bullets)
            + idle_control(data, table) + recovery(data, table, bullets) + tk_control(data, table)
            + '<details><summary>Reproduce these return trials</summary>'
            + '<p>Use an unused private :842 only. The launcher requires a fresh directory, creates its own Xauthority and profile, and uses software rendering. Keep raw folders private. Other experiments ran concurrently; replay preserves conditions, not machine load. Failures are separate from injected faults.</p>'
            + note + '<pre><code>' + escape(REPLAY) + '</code></pre></details>')
