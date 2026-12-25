"""Replacement of a real workspace process while two PTYs stay open."""

from base64 import b64encode
from pathlib import Path
from statistics import median

from matrix.report import NAMES

SEATS = {"gpu": "GL Xwayland", "xvfb": "Xvfb"}
ARMS = ("loss", "park")


def metric(data, name):
    counts = [
        sum(data[s]["runs"][name][arm]["phase"] == "complete" for s in SEATS)
        for arm in ARMS
    ]
    total = sum(counts)
    return (
        f"{total}/4",
        f"Desktop loss {counts[0]}/2 · park + exit {counts[1]}/2",
        total < 4,
    )


def capture(stage, caption):
    encoded = b64encode(Path(__file__).with_name(stage + ".webp").read_bytes()).decode(
        "ascii"
    )
    return (
        f'<figure style="margin:0"><img loading="lazy" width="1120" height="580" '
        f'style="max-width:100%;height:auto" alt="{caption}" src="data:image/webp;base64,{encoded}">'
        f"<figcaption>{caption}</figcaption></figure>"
    )


def attempts(data):
    for seat in SEATS:
        for name in NAMES:
            for arm in ARMS:
                yield seat, name, arm, data[seat]["runs"][name][arm]


def span(values):
    return f"{min(values):,}–{max(values):,}"


REPLAY = """# Linux; matrix staging with owner and release/{egui,...,tk}, same runtime libraries.
# Add Python 3.11+, Pillow/WebP, python-xlib, psutil, Xvfb, Xwayland,
# headless GL Weston, xauth, xdpyinfo, glxinfo, D-Bus, mcookie, GNU seq.
# Export TRIAL_ELECTRON, HISTORY_LAVAPIPE and, for extracted Tk, TK_LIBRARY.
# Use a short private executable filesystem. Do not reuse displays :777 or :778.
s=lab/desktop/proof/sessions
r=$(mktemp -d)
unset SESSION_ROUNDING
bash "$s/run.sh" "$M" xvfb "$r/soft" egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk &
soft=$!
bash "$s/run.sh" "$M" gpu "$r/gl" tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui &
gl=$!
wait "$soft" || echo 'Inspect Xvfb failures'
wait "$gl" || echo 'Inspect GL failures'
SESSION_ROUNDING=1 bash "$s/run.sh" "$M" gpu "$r/rounding" imgui rune
python3 -B "$s/pressure.py" "$M/owner" "$r/flow"
python3 -B "$s/collect.py" "$r/gl" "$r/soft" "$r/flow" "$r/export" --diagnostics "$r/rounding"
# Optional --pilots GL_DIR XVFB_DIR takes historical attempts, not reruns.
# Check private.log and per-arm captures locally; publish only reviewed exports."""


def section(data, table, bullets, details):
    trials = list(attempts(data))
    done = [r for *_, r in trials if r["phase"] == "complete"]
    audited = [
        r for *_, r in trials if r.get("single_commit") and r["history"]["exact"]
    ]
    counts = [
        sum(r["phase"] == "complete" for _, _, kind, r in trials if kind == arm)
        for arm in ARMS
    ]
    resets = [r for *_, r in trials if r.get("reset") and r["jobs_gone"]]
    resources = [
        r[k]
        for *_, r in trials
        for k in ("original", "replacement", "owner", "fresh")
        if k in r
    ]
    rows = []
    for name, label in NAMES.items():
        cells = [label]
        for seat in SEATS:
            for arm in ARMS:
                r = data[seat]["runs"][name][arm]
                cell = f"{r['restore_ms']:.0f}" if "restore_ms" in r else "—"
                if r["phase"] != "complete":
                    cell += " · " + r["phase"]
                cells.append(cell)
        rows.append(cells)
    medians = []
    for seat, label in SEATS.items():
        for arm in ARMS:
            group = [
                r
                for s, _, kind, r in trials
                if s == seat and kind == arm and "restore_ms" in r
            ]
            medians.append(
                [
                    label,
                    arm,
                    len(group),
                    *[
                        f"{median(items):.1f}"
                        for items in (
                            [r["original"]["exit_ms"] for r in group],
                            [r["restore_ms"] for r in group],
                            [r["edit_ms"] for r in group if "edit_ms" in r],
                        )
                    ],
                ]
            )
    history = [r["history"] for r in audited]
    missed = [r["unseen_in_grids"] for r in audited]
    repeated = [r["repeated_in_grids"] for r in audited]
    overflow = []
    for mode, label in SEATS.items():
        for size in ("default", "expanded"):
            sample = data[mode][size]
            overflow.append(
                [
                    label,
                    size,
                    sample["first"],
                    sample["last"],
                    sample["gaps"],
                    sample["duplicates"],
                    "yes" if sample["contiguous"] else "no",
                ]
            )
    failures = []
    for seat, name, arm, r in trials:
        if r["phase"] == "complete":
            continue
        message = r.get("diagnostic", r["error"])
        if delta := r.get("prompt_delta"):
            message += f" · {delta['changed_channels']} changed channel values, peak {delta['max']}/255"
        failures.append([NAMES[name], SEATS[seat], arm, r["phase"], message])
    controls = []
    for trial in data["diagnostics"]:
        for name, arms in trial["runs"].items():
            controls.append(
                [
                    NAMES[name],
                    SEATS[trial["mode"]],
                    trial["rounding"],
                    arms["loss"]["phase"],
                    arms["park"]["phase"],
                ]
            )
    pressure = [
        [
            label,
            item["pipe_bytes"],
            " / ".join(str(count) for _, count in item["samples"]),
            item["written"],
            item["finished_ms"],
        ]
        for label, item in data["pressure"].items()
    ]
    return "".join(
        (
            "<h3>Kill the window process. Who keeps the work?</h3>",
            f"<p><strong>{len(done)}/{len(trials)} complete journeys</strong> · {counts[0]}/30 after SIGKILL, {counts[1]}/30 after F8 and a clean exit. The replacement recovered the pending line, edited it and committed exactly once in {len(audited)} cases. A later owner-reset check can fail even when the replacement worked.</p>",
            "<p>Each release presenter talks to a surviving Python controller. A Linux Rust owner holds two real 114×12 PTYs and libghostty-vt state. One foreground Python job waits for a canonical line; the other prints four numbered lines per 16 ms sleep plus a 1,536-line burst. No account, shell command submitted by the test user, model or remote service. The jobs and all files are disposable.</p>",
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,350px),1fr));gap:1em">',
            capture(
                "initial",
                "egui · Xvfb before SIGKILL. The echoed ridgex has not been accepted.",
            ),
            capture(
                "restored",
                "Different presenter, same pending line. Compare the numbers in the right pane.",
            ),
            "</div><h3>Time to see the replacement · ms</h3>",
            "<p>Cells show a measured return, not a score. A phase name marks a failed journey; a dash means no accepted return. One run per cell on parallel seats with reversed client order and alternating arm order. Do not rank close timings.</p>",
            table(
                ["Presenter", "GL · loss", "GL · park", "Xvfb · loss", "Xvfb · park"],
                rows,
            ),
            table(
                ["Seat", "Arm", "Returns", "Exit ms", "Return ms", "Edit ms"], medians
            ),
            bullets(
                [
                    "Use private XTEST events and validate the presenter's stdout key names. Forward letters to PTY 0. Observe each echo, then compare the pending prompt to the empty crop. Require no local commit. Either SIGKILL the desktop process alone or send F8, observe both crops change, close stdin and require exit 0. Wait for the original window to disappear.",
                    f"All {len(trials)} absences advanced by 1,584 numbered rows before relaunch ({span([r['absent_ms'] for *_, r in trials])} ms). Require different presenter PIDs, original shells and foreground groups, and a new owner snapshot bracketed by scroll replies. No keystroke replay. The controller continues draining output but only publishes samples to the presenter.",
                    "Medians above use observed returns, including a later failure. Exit covers kill or EOF to wait; return runs separately from starting the replacement through snapshot, header and two equal X-root observations at least 17 ms apart. Require byte-identical 330×85 prompt and changed 330×370 output crops. Repaint both numbered windows from indexed scrollback and match the respective crops, including rejection of the prior view. No scanout or latest-at-presentation guarantee.",
                    "Edit covers Backspace (DEL to PTY), w, a, y, echoed prefixes, repaint and a changed prompt; includes 20 ms key holds. Only then press Return. Require accepted text and the sole local journal record ridgeway. This covers already echoed input, not unacknowledged events, rich-text drafts or reconnecting after controller loss.",
                ]
            ),
            "<h3>A live grid is not a log</h3>",
            f"<p>Across {len(history)} audited streams, {span(missed)} IDs per stream never appeared in any live owner grid and {span(repeated)} appearances repeated an earlier ID. These are overlapping snapshots, not lost or double-executed writes. After the edit, pause the producer at its own counter, request every physical row in 12-row windows, remove only the tail-clamp overlap and compare the ordered sequence from 1. <strong>{sum(item['expected'] for item in history):,} numbered records · zero gaps or duplicates</strong> in that bounded history. Require the stream to advance again.</p>",
            "<p>Independent owner controls: feed 14,000 rows with the default and expanded history budgets. The first retained ID matters; never promise unlimited replay from a snapshot. The owner settings are not exact counts of retained lines.</p>",
            table(
                [
                    "Launch seat",
                    "Budget",
                    "First",
                    "Last",
                    "Missing",
                    "Repeated",
                    "Contiguous suffix",
                ],
                overflow,
            ),
            "<h3>Keep draining even without a viewer</h3>",
            "<p>Owner-only control: a foreground writer flushes 8,192 lines and records one byte per completed flush in a separate file. Sample that file four times about 100 ms apart. Start reading the owner pipe immediately or only after sample four. Marker time runs from just before sending the command until its final marker appears in a grid. The stalled counter shows why presenter independence still needs a live consumer.</p>",
            table(
                [
                    "Reader",
                    "Pipe bytes",
                    "Completed writes at samples",
                    "Final",
                    "Marker ms",
                ],
                pressure,
            ),
            "<h3>Kill the owner instead</h3>",
            f"<p>After the hard-loss edit, type a second unsubmitted line, snow, and SIGKILL the Rust process. In {len(resets)} observed resets the original jobs were gone and a new owner in a new directory started with an empty prompt and short history. In {sum(r['stale_after_owner'] for r in resets)} of those, both presenter crops were still identical to their pre-kill images 100 ms after cleanup, before explicitly publishing the new owner. Pixels alone are not proof of a live session. This is not durable recovery.</p>",
            f"<p>Across primary attempts, {sum(x['tracked'] for x in resources)} descendant observations at shutdown; {sum(x['forced'] for x in resources)} needed a forced kill after 1.5 s. The controller subreaps orphans. Owner descriptor counts were 7 before and after in {sum(r['owner_fds'] == [7, 7] for *_, r in trials)} paired samples. Point observations do not rule out short-lived children, disk remnants or leaks over time.</p>",
            "<h3>Failures stay in the primary counts</h3>",
            table(["Presenter", "Seat", "Arm", "Stop", "Observation"], failures),
            "<p>Both Dear ImGui timeouts had the right PTY state but failed exact prompt pixels. The table compares the initial and timeout captures. Rune had already committed the edit and logically reset; the fresh-owner pixel check timed out. Its empty reference was not saved, so the cause cannot be attributed to rounding. Separate GL controls allow at most one level per channel for cross-frame matches; repeats cannot establish the cause.</p>",
            table(["Diagnostic", "Seat", "Tolerance /255", "Loss", "Park"], controls),
            "<p>Earlier pilot, excluded from timing: 54 attempts compared all 12 rows and failed replay. Row 12 was an empty cursor row that subsequently filled, not a completed record. All 116 successful primary window comparisons observed that transition; require the 11 complete rows, with 10 displayed. Four Tk starts lacked the extracted tk.tcl path and two GL ImGui replacements missed pixels. Pilot outcomes remain separate in the evidence. The first pressure launch omitted the library search path and could not load libsimdutf.so.37; preserve that path for the owner.</p>",
            details("Replay desktop and owner loss", REPLAY),
        )
    )
