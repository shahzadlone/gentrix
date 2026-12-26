"""Shared Linux PTY runtime: measured once, not one score per desktop."""

import json


REPLAY = r'''# From the checkout, Linux x86-64 with /proc, pidfds, signalfd, Bash, cc,
# pkg-config, Rust/Cargo, Python 3, Vim, less, tmux, and an executable local TMPDIR.
# Use libghostty-vt headers and shared library under one prefix. With a system install
# leave GHOSTTY_PREFIX unset. For a private prefix, also provide its runtime libraries.
# The pinned Arch packages are in lab/desktop/engineering/terminals/arch.lock.
set -eu
umask 077
work=$(mktemp -d "${TMPDIR:-/tmp}/runtime.XXXXXXXX")
export TMPDIR="$work" CARGO_TARGET_DIR="$work/target" PYTHONDONTWRITEBYTECODE=1
export GHOSTTY_PREFIX="${GHOSTTY_PREFIX:-/usr}"
export PKG_CONFIG_PATH="$GHOSTTY_PREFIX/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
pkg-config --modversion libghostty-vt
cargo build --locked --release --jobs 2 --manifest-path lab/keeper/Cargo.toml
k="$CARGO_TARGET_DIR/release/gentrix-keeper-lab"
"$k" --help
python3 lab/desktop/engineering/runtime/run.py "$k" "$work/results.json"
# Expected stderr in the two owner-kill cases: stream lost / status unknown.
# The script writes results only after all assertions, including child witnesses.
# Compare $work/results.json with lab/desktop/engineering/runtime/results.json.
# Keep this shell open to use the same binary in the walkthrough.'''

CLI = r'''# Continue after the build above. No profile, history file or inherited user environment.
d=$(mktemp -d "$work/session.XXXXXXXX")
project=$(mktemp -d "$work/project.XXXXXXXX")
g() { "$k" -d "$d" "$@"; }
ready=$(g start 2 "$project")        # ready EPOCH COUNT; returns after launch
id=$(printf '%s\n' "$ready" | cut -d' ' -f2)
g name 0 editor "$id"
g name 1 build "$id"
g list "$id"
g resize build 80 24 "$id"
printf 'pwd; stty size; echo $((23*13))\r' | g send build "$id"
# written N = bytes accepted by the kernel. It does NOT mean command completed.
g capture build "$id"                # read again for the result (299); do not resend
g attach editor "$id"                # type normally; Ctrl-] detaches; Ctrl-C interrupts a job
g observe editor "$id"               # no write or size grant; Ctrl-] returns
g park editor "$id"                  # the shell and any background output keep going
g peek editor "$id"
g restore editor "$id"               # unpark + attach; Ctrl-] to return
# For scripts: g resume editor "$id" unparks without attaching.
# If the admission node has died: g recover "$id"; g list "$id".
# Never send an uncertain command again just because an acknowledgement was lost.
g stop "$id"                         # ends this owner's live sessions, not just this view'''

SUPERVISE = r'''Run these as separate supervised processes in the same dedicated 0700 directory:
  gentrix-keeper-lab -d DIR keeper 30 PROJECT    # prints ready EPOCH 30
  gentrix-keeper-lab -d DIR node EPOCH           # replaceable; prints ready EPOCH 30
Instead, for the combined-process comparison:
  gentrix-keeper-lab -d DIR single 30 PROJECT    # no replaceable admission node

After a client or admission failure:
  list EPOCH                verify the original incarnation and pane states
  recover EPOCH             only when a live keeper lacks its node
  capture PANE EPOCH        read a new snapshot; inspect external work too
  attach PANE EPOCH         explicitly take control; restore instead if parked
  terminate PANE EPOCH      force-kill that session, retain its final screen
  stop EPOCH                end the whole owner, including remaining live sessions

Persistent local integration (ASCII command lines, LF terminated):
  view or control socket → join-v1 PANE EPOCH → screen …
  get → a current screen; watch → current screen plus subsequent revisions
  screen EPOCH REV OFFSET WRITER_GEN SIZE_GEN SHELL STATUS DRAINED FG COLS ROWS X Y ALT HISTORY REPLY_BYTES OVERFLOW EVICTED HEX_UTF8
  control only: writer GEN or size GEN → granted NEW_GEN
  key WRITER_GEN SEQ HEX_BYTES → written N | partial N | busy | stale | out-of-order
  resize SIZE_GEN COLS ROWS → resized; tail BYTE_OFFSET → tail|gap START END HEX_BYTES
Use independent watch and command connections. Sequence numbers start at 1 on each new writer.
Partial writes consume a sequence. Stop on a lost response; do not infer non-delivery.
A snapshot contains one LF per visible row; empty trailing cells are omitted. X and Y are zero-based.
The tail is raw application data, not safe to print unfiltered on a terminal.'''


def metric(data, name):
    count = data['keeper']['fanout']['panes']
    return (f'Shared · {count} shells',
            'One common Linux runtime measurement, not a per-toolkit score. '
            'Admission replacement preserved the foreground job. Losing the PTY owner did not.', False)


def section(data, table, bullets, details):
    keeper, single = data['keeper'], data['single']
    checks = data['launch']
    control = keeper['controls']
    cluster = control['combining_marks']
    keyboard = keeper['keyboard']
    live = keeper['lifecycle']
    grant = live['permissions']
    output = live['output']
    jobs = keeper['workloads']
    rows, pressure, closes = [], [], []
    for label, result in [('Keeper + node', keeper), ('Single owner', single)]:
        run = result['fanout']
        speed = run['transport']
        service = run['idle_services']
        shells = run['idle_shells']
        rows.append([label, run['panes'], f"{run['launch_ms']:.1f}",
                     f"{speed['p50']:.1f} / {speed['p95']:.1f}", f"{speed['p100']:.1f}",
                     f"{service['pss_kib']/1024:.2f} / {shells['pss_kib']/1024:.2f}",
                     service['fds'], f"{run['stop_ms']:.1f}"])
        slow = result['lifecycle']['writer_pressure']
        flood = result['lifecycle']['output']
        pressure.append([label, slow['response'], f"{slow['accepted_bytes']:,} / {slow['read_by_child']:,}",
                         f"{flood['bytes']:,}", flood['evictions'], f"{flood['retained']:,}",
                         f"{flood['responses']} · {flood['reply']}", flood['status']])
        stop = result['termination']
        orphan = result['orphan']
        closes.append([label, stop['targeted_exits'], stop['unrelated_exits'], stop['stop_exits'],
                       f"{stop['shutdown_ms']:.1f}", f"{orphan['status']} · reaped" if orphan['leader_reaped'] else 'not reaped'])
    return ''.join([
        '<p><strong>Keep the PTY, parser and terminal replies together, outside the desktop.</strong> '
        'The Rust binary now opens real interactive Bash sessions in a chosen project. '
        'It can launch detached, enumerate and rename panes, hand off typing and dimensions separately, '
        'park them, and reconnect from a different process. Both architectures survived losing a client. '
        'Only the split version lets us replace admission without losing the process holding the terminal.</p>',
        details('Run the Linux build and repeat the experiments', REPLAY),
        details('Try two named shells in a disposable project', CLI),
        '<h3>What survives a failure?</h3>',
        table(['Action', 'Keeper + replaceable node', 'Single owner'], [
            ['Kill the typing client before Enter',
             f"Same draft and cursor · {control['draft_offset_delta']} extra PTY bytes",
             f"Same draft and cursor · {single['controls']['draft_offset_delta']} extra PTY bytes"],
            ['Park; close all clients; let a job print',
             f"Captured {control['parked_result']} while parked", f"Captured {single['controls']['parked_result']} while parked"],
            ['Kill only admission', f"Same foreground job. Recover → list {control['node_to_list_ms']:.1f} ms once",
             'No separate process to replace'],
            ['Kill the PTY owner', f"{keeper['loss']['witness']} witnessed · status {keeper['loss']['owner_loss']}",
             f"{single['loss']['witness']} witnessed · status {single['loss']['owner_loss']}"],
            ['Reuse the directory with a new owner', keeper['loss']['old_epoch'], single['loss']['old_epoch']],
        ]),
        '<p>Admission passes accepted connections to the keeper. Its death revokes write and size grants; '
        'already admitted readers keep working. A fresh node must match the same owner identifier. '
        'Neither design resurrects a lost PTY: the test child recorded a hangup, but that does not tell us '
        'whether every external effect committed. Show <strong>status unknown</strong>, inspect the project, '
        'then deliberately start a new session. Never replay uncertain input.</p>',
        '<h3>Independent clients, not a recorded transcript</h3>',
        bullets([
            f"A script died after typing a redirect but before Enter. No file appeared across park and reconnect. "
            f"Explicitly submitting once produced exactly “{control['ledger']}”. The interactive client also retained the text and cursor after a mid-line edit.",
            f"The controlling TTY followed a size signal to {keyboard['winsize']}; stty confirmed it. A separate resize set "
            f"{keyboard['resize_without_stealing_input']} without taking typing. Ctrl-C interrupted a foreground sleep (status 130). "
            f"TTY settings returned and the client left the alternate screen on {', '.join(keyboard['termios_restored'])}. Enter plus detach in one read still wrote the receipt.",
            f"The view socket refused {control['observer_denials'] + grant['observer_denials']} mutation attempts. "
            f"The control socket denied {grant['stale_denials']} stale grants or operations, and a repeated input sequence returned {grant['duplicate']}. "
            f"The detached launcher rejected a second owner, preserved a colliding regular file and refused {checks['stale_epoch_denials']} old-epoch operations, including stop.",
            f"Vim remained on the alternate screen with unsaved text, then saved {jobs['vim']} after reconnect. "
            f"less reached {jobs['less']}, Python returned {jobs['python']}, and a nested tmux wrote “{jobs['tmux']}” outside its terminal. "
            'The split run also replaced the node mid-edit.',
        ]),
        '<h3>Thirty independent shells per architecture</h3>',
        table(['Runtime', 'Shells', 'Ready ms', 'Send → rows ms p50 / p95', 'Max ms', 'PSS MiB services / shells',
               'Service FDs', 'Stop ms'], rows),
        f"<p>{keeper['fanout']['workers']} concurrent drivers resized panes to 80×24, then each spawned a fresh send client and "
        'read captures until its shell computed a unique arithmetic result. Each row uses 30 samples, one per pane; '
        'nearest-rank percentiles include subprocess launches and polling, not display latency. Ready ends at the service handshake, '
        'not the shell prompt. PSS is a single /proc snapshot after initial prompts; service memory excludes Bash. '
        'The sequential runs on one shared Linux machine are not a speed ranking or measurements of individual GUI frameworks.</p>',
        '<h3>Backpressure and terminal correctness</h3>',
        table(['Runtime', 'Paused reader', 'Input bytes accepted / read', 'PTY bytes', 'Slow viewers dropped',
               'Raw tail B', 'Cursor replies', 'Final status'], pressure),
        f"<p>A program paused midway through a cursor-position request. In the split run the node died before the final byte. "
        f"The program still read exactly one answer, then emitted a burst. The keeper drained it without a replacement node, "
        f"retaining {output['history_rows']:,} history rows. A late raw-tail read reported a gap instead of inventing the missing prefix. "
        'When input stalled, the program later counted exactly the accepted bytes; reconnect did not send them again.</p>',
        f"<p><strong>A captured screen is not a byte archive.</strong> A double-width character did not introduce a false space. "
        f"For an extreme single cluster the PTY tail contained {cluster['raw']} combining marks; the directly queried libghostty-vt grid kept "
        f"{cluster['direct_grid']}, and capture returned {cluster['capture']}. This isolates the loss to the grid rather than the client transport. "
        'The CLI paints plain text and cursor position, not colors, graphics or a complete terminal renderer.</p>',
        '<h3>Termination is distinct from detaching</h3>',
        table(['Runtime', 'Targeted exits', 'Other pane exits', 'Then stop exits', 'Stop ms incl. grace', 'Exit before drain'], closes),
        '<p>Two sessions each had a shell, foreground process and background process in separate groups. Both jobs ignored HUP. '
        'Linux pidfds verified which processes actually exited. Force-ending one session preserved its final screen and left the other running. '
        'Whole-owner stop requests HUP, allows 250 ms, then kills surviving members. These are session-membership snapshots, '
        'not cgroup containment: a daemon that starts a different session is outside that guarantee.</p>',
        '<p>A leader can exit before a descendant releases the slave. One trial delivered late output after exit 31; another '
        'forced that descendant closed while preserving 31. The owner keeps the leader waitable until drain to prevent session-ID reuse, '
        'then reaps it. The opposite ordering reported a drained terminal with status pending before exit 32. '
        'Neither EOF nor child exit alone proves both are complete.</p>',
        '<h3>Operating envelope</h3>',
        bullets([
            'Local Linux only. One dedicated 0700 directory, owner-only sockets and same-UID peer checks. This separates local accounts, not mutually untrusted programs under one UID. These shells are not a sandbox.',
            'One to 100 preallocated panes per owner, 128 concurrent client streams, 10–240 columns by 2–80 rows. Closing a shell retains its final screen; this build does not recycle slots or persist sessions across reboot.',
            'Per pane: 10,000-row history setting, 64 KiB raw journal and 16 KiB terminal-reply queue with an overflow flag. Slow readers can lose their connection. Rejoin for a fresh snapshot, not an assumed lossless stream.',
            'Shell startup uses a private HOME, no profiles, a fixed tool path and no saved Bash history. SIGKILL cannot restore a killed client’s outer TTY settings. Use stty sane if that terminal was left raw.',
        ]),
        details('Supervised launch, recovery and wire contract', SUPERVISE),
        details('Recorded versions', '\n'.join(f'{key}: {value}' for key, value in data['build'].items())),
        details('Sanitized observations and raw timing samples', json.dumps(data, indent=2, ensure_ascii=False)),
    ])
