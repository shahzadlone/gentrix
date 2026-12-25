"""What survives when a presenter and its input broker both disappear?"""

from base64 import b64encode
from pathlib import Path
from statistics import median

from matrix.report import NAMES

REPLAY = """# Linux; stage the matrix release as $M with owner, release/<name> and
# release/<name>.json. Use the same runtime PATH and LD_LIBRARY_PATH.
# Python 3.11+, Pillow/WebP, python-xlib, psutil, PyGObject/Atspi, dbus-python,
# Xvfb, xauth, mcookie, xdpyinfo, glxinfo, dbus-run-session, Mesa software ICD.
# Export TRIAL_ELECTRON, TK_LIBRARY and HISTORY_LAVAPIPE; use a short private
# executable filesystem. If Python libraries are in an extracted prefix:
# export PYTHONPATH=$prefix/lib/python3.14/site-packages
s=lab/desktop/resilience/interruption
r=$(mktemp -d)
paired() {
    batch=$1; shift
    bash "$s/run.sh" "$M" 785 "$r/$batch-before" "$@" & a=$!
    bash "$s/run.sh" "$M" 786 "$r/$batch-after" "$@" & b=$!
    wait "$a" || echo 'inspect before results and private.log'
    wait "$b" || echo 'inspect after results and private.log'
}
paired pilot slint
paired primary
paired diagnostic --controls
paired control --controls
paired replay --controls
python3 -B "$s/collect.py" "$M" "$r" "$r/export" \\
    --pilots "$r/pilot-before" "$r/pilot-after" \\
    --diagnostics "$r/diagnostic-before" "$r/diagnostic-after" "$r/replay-before" "$r/replay-after"
# Controls retain an incomplete-history observation; no retry or replacement
# of failed cells. Publish only reviewed results.json and the two WebP crops."""


def runs(data, group="primary"):
    return [row for seat in data[group] for row in seat["runs"]]


def finished(row):
    return bool(row.get("samples")) and row["samples"][-1][1] == row["burst"]


def metric(data, name):
    cells = [r for r in runs(data) if r["name"] == name]
    safe = sum(r["phase"] == "complete" for r in cells)
    pumped = sum(finished(r) for r in cells if r["flow"] == "pump")
    return (
        f"{safe}/4",
        f"Broker + window replaced · {pumped}/2 bursts finished with a reader",
        safe != 4 or pumped != 2,
    )


def span(values):
    low, high = min(values), max(values)
    return f"{low:,}" if low == high else f"{low:,}–{high:,}"


def picture(stage, caption):
    image = b64encode(Path(__file__).with_name(stage + ".webp").read_bytes()).decode(
        "ascii"
    )
    return (
        f'<figure style="margin:0"><img loading="lazy" width="1120" height="580" '
        f'style="max-width:100%;height:auto" alt="{caption}" src="data:image/webp;base64,{image}">'
        f"<figcaption>{caption}</figcaption></figure>"
    )


def section(data, table, bullets, details):
    rows = runs(data)
    complete = [r for r in rows if r["phase"] == "complete"]
    safe = [r for r in rows if r.get("safe")]
    cells = {(r["name"], r["cut"], r["flow"]): r for r in rows}
    matrix = []
    same = 0
    for name, label in NAMES.items():
        entries = [label]
        for cut in ("before", "after"):
            for flow in ("hold", "pump"):
                row = cells[name, cut, flow]
                if row["phase"] == "complete":
                    entries.append(
                        f"{row['samples'][-1][1]:,} / {row['restart_ms']:.0f}"
                    )
                else:
                    entries.append(row["phase"])
        for flow in ("hold", "pump"):
            a, b = (
                cells[name, cut, flow].get("returned") for cut in ("before", "after")
            )
            if (
                a
                and b
                and all(a[key] == b[key] for key in ("grid", "prompt", "stream"))
            ):
                same += 1
        matrix.append(entries)
    pressure = []
    for flow, label in (("hold", "Hold pipes"), ("pump", "Read + discard")):
        cohort = [r for r in rows if r["flow"] == flow and "reattach" in r]
        stalled = sum(
            not finished(r) and r["samples"][1][1] == r["samples"][3][1] for r in cohort
        )
        pressure.append(
            [
                label,
                " / ".join(
                    f"{median(r['samples'][i][1] for r in cohort):,.0f}"
                    for i in range(4)
                ),
                f"{sum(map(finished, cohort))}/{len(cohort)}",
                stalled,
                span([r["samples"][-1][2] for r in cohort]),
                span([r["reattach"]["discard_bytes"] for r in cohort]),
                f"{median(r['reattach']['ms'] for r in cohort):.2f}",
            ]
        )
    held = [r for r in rows if r["flow"] == "hold"]
    drained = [r for r in rows if r["flow"] == "pump"]
    histories = [r["resumed"]["history"] for r in rows if "resumed" in r]
    decisions = [r["receipt"]["verdict"] for r in safe]
    control_rows = []
    for r in runs(data, "control"):
        history = r["resumed"]["history"]
        control_rows.append(
            [
                r["cut"],
                {
                    "silence": "No reply",
                    "overflow": "Default history",
                    "expanded": "Expanded history",
                }[r["control"]],
                r["receipt"]["verdict"],
                " → ".join(r["commits"]) or "none",
                f"{history['first']:,}–{history['last']:,}",
                history["gaps"],
                history["duplicates"],
            ]
        )
    owner_rows = []
    for seat in data["control"]:
        evidence = seat["owner"]
        eof, late, queued = (evidence[key] for key in ("eof", "late", "outstanding"))
        owner_rows.append(
            [
                seat["display"],
                f"{eof['owner_exit']} / {eof['exit_ms']:.2f}",
                "yes" if eof["jobs_gone"] else "no",
                f"{len(late['rejected'])} / {len(late['commits'])}",
                "stale" if queued["stale_empty"] else "other",
                queued["old_replies"],
                "fresh" if queued["fresh_after_fence"] else "other",
            ]
        )
    repeat = runs(data, "diagnostics")
    pilots = runs(data, "pilots")
    repeated_losses = [
        r["resumed"]["history"]["gaps"]
        for r in repeat
        if r["control"] == "overflow" and "resumed" in r
    ]
    repetition = (
        f"The {len(repeated_losses)} extra default-history overflows lost {span(repeated_losses)} records per run. "
        if repeated_losses
        else ""
    )
    return "".join(
        (
            "<h3>Two processes died. Did Return go through?</h3>",
            f"<p><strong>{len(complete)}/{len(rows)} journeys recovered</strong> after killing both the release window and the broker that owned its input. Yet the gap mattered: only {sum(map(finished, held))}/{len(held)} writers finished their burst while the surviving supervisor merely held the pipes open, versus {sum(map(finished, drained))}/{len(drained)} when it read and discarded frames.</p>",
            f"<p>In <strong>{same}/30 opposite-outcome pairs</strong>, the restored input grid, prompt pixels and numbered output pixels had matching fingerprints. On one side the text was still editable. On the other the receiver had already committed it and deliberately redrawn the same line. A plausible screen is not a receipt.</p>",
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:1em">',
            picture(
                "returned",
                "Slint · after dispatch. The replacement still shows ridgea; its effect already happened.",
            ),
            picture(
                "decision",
                "Same run · the receiver confirmed ridgea. Only the distinct request ridgeb followed.",
            ),
            "</div>",
            "<h3>What died, what survived</h3>",
            bullets(
                [
                    "Each case starts a separate Rust owner with two 114×12 PTYs. One foreground program reads canonical lines and journals synthetic request IDs. The other emits numbered rows. A disposable Python broker alone translates presenter key replies into PTY writes and projects snapshots into desktop frames. These are experimental recovery policies around unmodified release packages, not built-in product guarantees.",
                    "Send ridgea and Return via private XTEST, check the key names and every letter echo, then sync an intent file. Before: stop the broker before forwarding Return. After: forward it, stop reading, and independently observe the receiver’s local effect and redraw. No delivery decision reaches the first broker. Stop the presenter too; kill both with SIGKILL in opposite orders across cuts. Require two signal exits and removal of the old window.",
                    f"The two kill calls together took {span([r['kill_pair_ms'] for r in rows])} ms. The supervisor owns spare stdin/stdout descriptors, not a live desktop controller. It checks the same two shells and two foreground jobs during the outage and again after restart. Both broker and presenter must have new process IDs. No saved grid or old process decision goes to the new broker.",
                    "The Xvfb seats ran concurrently at 1344×900, GLX reporting llvmpipe. :785 used before, :786 after and reverse client order. Hold/read order alternated. One observation per cell, with other studies active; seat, order, cache and load are not isolated. These times are not a toolkit ranking.",
                ]
            ),
            "<h3>Writes during the gap / restart ms</h3>",
            "<p>First number: flushed burst rows at sample four, out of 8,192. Second: time from spawning the replacement broker to a stable recovered view, including interpreter imports, pipe synchronization, waiting for the stream checkpoint and launching the presenter. It excludes the deliberate gap and receipt resolution. A phase instead of numbers marks an incomplete journey.</p>",
            table(
                [
                    "Release",
                    "Before · hold",
                    "Before · read",
                    "After · hold",
                    "After · read",
                ],
                matrix,
            ),
            "<h3>A live owner can still stall</h3>",
            f"<p>After the old window is gone, trigger a burst of 100-character lines. Count one byte in a side file after each flush. Sample at 100 ms intervals, ending at {span([r['samples'][-1][0] for r in rows])} ms. A stall here means unfinished with no progress between samples two and four. The reader discarded {span([r['drained_bytes'] for r in drained])} bytes per outage without interpreting frames.</p>",
            table(
                [
                    "Gap policy",
                    "Median flushed · 100 / 200 / 300 / 400 ms",
                    "Finished",
                    "Stalled",
                    "Queued bytes at end",
                    "Discarded at reconnect · bytes",
                    "Median sync ms",
                ],
                pressure,
            ),
            f"<p>The pipes reported {span([r['pipe_bytes'] for r in rows])} bytes of capacity. Queued bytes are point readings, not the precise blocking threshold. To force a broken handoff, request a snapshot and consume 19 bytes from the head of the stream, which may already have a backlog. In {sum(r['reattach']['fragment'] for r in rows)}/{len(rows)} replacements the first line was a fragment. Discard through a scroll reply, then request a new snapshot. Sync time measures this first barrier inside the broker, not process startup.</p>",
            f"<p>Audit at rest: 24 warm rows plus the burst, in indexed 12-row pages, trimming only the overlap at the clamped tail. <strong>{sum(h['exact'] for h in histories)}/{len(histories)} exact ordered streams</strong> covering {sum(h['expected'] for h in histories):,} numbered records. Require another 32 rows afterward. This checks retained terminal rows, not every byte or every intermediate frame. The screen checks compare 64-bit SHA-256 prefixes for the 330×85 prompt and 330×370 output crops after two equal root reads, plus the owner’s cursor, text and history fields. No scanout guarantee.</p>",
            "<h3>Resolve once, never replay blindly</h3>",
            f"<p>The new broker reads only the saved intent for recovery, not the test observer’s journal. It asks the live receiver to serialize a status-or-cancel decision with its effects. <strong>{decisions.count('applied')} applied, {decisions.count('cancelled')} cancelled</strong>. A cancellation fences that ID against late arrival. On cancellation, edit the existing final letter with Backspace and b. On confirmation, start a fresh line. Both paths require a new physical-path Return for ridgeb. In {len(safe)}/{len(rows)} journeys the receiver’s attempt and commit sequences exactly matched expectations, with no rejected duplicate hiding a replay.</p>",
            "<p>Slint controls below keep reading through the outage. Withhold the receipt for one second, consume one further XTEST Return while locked and check for no new attempt. Separately increase the burst to 14,000. Compare default retention with a fresh owner started with GENTRIX_LONG_HISTORY=1. The larger budget addresses this bounded loss; it is not a durable log.</p>",
            table(
                [
                    "Cut",
                    "Control",
                    "Decision",
                    "Effects in order",
                    "Retained IDs",
                    "Missing",
                    "Repeated",
                ],
                control_rows,
            ),
            "<h3>Where reconnect breaks</h3>",
            table(
                [
                    "Seat",
                    "EOF · exit / ms",
                    "Jobs gone",
                    "Late · rejected / applied",
                    "Shared barrier",
                    "Skipped replies",
                    "Reserved barrier",
                ],
                owner_rows,
            ),
            bullets(
                [
                    "Close the last writer to owner stdin with healthy jobs. EOF ends the Rust process and its PTYs. Without an independent descriptor holder, there is nothing to reconnect to. In a separate fresh session, cancel an unsent ID and deliver it once afterward. The participant rejects it without an effect.",
                    "The primary cuts leave no scroll request outstanding. Queue two old snapshot/reply pairs before one known submission in a separate owner, then switch readers after the local effect. Reusing the same scroll barrier accepts a stale empty prompt. Waiting for a reserved pane/offset pair not used by that traffic, then asking again, gets the new prompt. This is a bounded control: a general protocol needs unambiguous request and session IDs, not a magic offset.",
                    "The receiver cooperates and remains alive. Its single-ID fence is in memory; file writes are not a transaction with arbitrary external effects. A generic shell cannot answer this question. With no authoritative answer, report uncertainty and withhold replay. This does not test power loss, owner death recovery, security boundaries, rich drafts or unattended exactly-once delivery.",
                    f"Cleanup required {sum(r['cleanup']['forced'] for r in rows)} forced descendant kills after the grace period. The export also retains {len(pilots)} Slint pilot journeys and {len(repeat)} additional desktop controls, excluded from primary counts. {repetition}The first setup stopped before any desktop launch because Pillow was outside the isolated Python search path. The collector verifies staged release digests and records the owner fingerprint.",
                ]
            ),
            details("Replay paired interruptions and controls", REPLAY),
        )
    )
