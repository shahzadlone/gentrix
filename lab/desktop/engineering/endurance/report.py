"""Independent timelines, with no imputed readings after a failed interaction."""

from pathlib import Path
from statistics import median
from ..report import ARMS, IMAGE, page, details, read, tabs, p95

RUNS = {
    "isolated": ("Parked workspaces", 9, "cycle_ms"),
    "paint": ("After paint", 8.5, "park_return_ms"),
    "map": ("At map", 9, "park_return_ms"),
    "original": ("Original list", 8, "key_ms"),
}


def outcomes(data, kind):
    if kind == "isolated":
        for name, arm in data[kind].items():
            end = arm["end"]
            yield name, arm["samples"], [end] if end["event"] == "failure" else []
    else:
        for name, row in data[kind]["arms"].items():
            yield name, row["samples"], row["failures"]


def clock(sec):
    minutes, seconds = divmod(int(sec), 60)
    return f"{minutes // 60}:{minutes % 60:02}:{seconds:02}"


def failures(data, runs):
    for kind, (title, _, _) in runs.items():
        for name, series, lost in outcomes(data, kind):
            for e in lost:
                yield [
                    title,
                    ARMS[name],
                    clock(e["seconds"]),
                    len(series),
                    e["phase"],
                    e.get("error", e.get("reason")),
                ]


def comparison(data, kind, table):
    rows = []
    key = RUNS[kind][2]
    for name, series, lost in outcomes(data, kind):
        values = [e[key] for e in series]
        timing = (
            "—"
            if not series
            else f"{median(values):.1f} / {p95(values):.1f} / {max(values):.1f}"
        )

        def span(field):
            if not series or any(e[field] is None for e in series):
                return "—"
            return f"{series[0][field]} → {series[-1][field]}"

        start = "remap_ms" if kind == "original" else "restore_ms"
        resumed = series[1:] if kind == "isolated" else series
        rows.append(
            [
                ARMS[name],
                lost[0]["phase"] if lost else "Finished",
                len(series),
                f"{p95([e[start] for e in resumed]):.1f}" if resumed else "—",
                timing,
                span("pss_mib"),
                span("fds"),
            ]
        )
    return table(
        [
            "Presenter",
            "Stop",
            "Samples",
            "Return p95",
            "Action · p50 / p95 / max",
            "PSS MiB",
            "FDs",
        ],
        rows,
        True,
    )


REPLAY = """# Linux on private X servers. Prepare dependencies per the workspace workbook.
# W: wide build; M: earlier matrix release; B: workspace presenters, plus quick.
# K: release keeper. R: fresh private directory outside the checkout.
# Requires the staged X11, GTK, Rust, Vulkan, Electron, fonts and Java environment.
# Do not point any of these trials at a desktop session or reuse a display.
D=lab/desktop; E=$D/engineering; seat=$D/composition/live/run.sh
SOAK_SECONDS=28800 SOAK_INTERVAL=120 bash "$D/wide/run.sh" "$W" "$R/original" xvfb
# A failed arm can produce a nonzero exit even after recording the final epoch.
# Preserve the failure, including the exact event and elapsed seconds.
LIVE_PATH=xvfb GENTRIX_LIVE_DISPLAY=843 bash "$seat" "$M" "$R/map" --resident "$K" --seconds 32400 --interval 120
LIVE_PATH=xvfb GENTRIX_LIVE_DISPLAY=845 bash "$seat" "$M" "$R/paint" --resident "$K" --after-paint --seconds 30600 --interval 120
# Private :850–865; four seconds between starts. Keep the host awake.
bash "$E/workspace/marathon.sh" "$B" "$K" "$R/isolated" 32400 180
# Separate short controls on :842. Do not run another :842 client at the same time.
for order in fenced immediate; do
    for mode in workspace original; do
        root=$B; if [ "$mode" = original ];then root=$M;fi
        LIVE_PATH=xvfb bash "$seat" "$root" "$R/received-$mode-$order" --rotation "$K" "$mode" "$order"
    done
done
python3 -B "$E/endurance/collect.py" "$R/original" "$R/map" "$R/paint" "$R/isolated" "$R" "$R/results.json"
# All trials are finite. The collector rejects missing endings, gaps or partial survivor sets.
# Keep the raw logs, HOME directories and binary staging area private."""


def rotations(data, table, bullets):
    def summarize(trials):
        if trials[-1]["step"] != "finished":
            last = trials[-1]
            events = last.get(last["step"].lower(), [])
            return f"{len(trials) - 1}/6 · {last['step']}: " + (
                ", ".join(events) or last["error"]
            )
        bad = sum(
            not (v["same_at_marker"] and v["same_as_reference"] and v["covered"])
            or v["return_changed_late"]
            for v in trials
        )
        return f"{6 - bad}/6" + (" · pixels" if bad else "")

    def compare(result):
        rows = []
        for key, series in result["immediate"].items():
            other = result["fenced"][key]
            delays = [r["fence_ms"] for r in other if "fence_ms" in r]
            rows.append(
                [
                    ARMS[key],
                    summarize(series),
                    summarize(other),
                    f"{median(delays):.1f}" if delays else "—",
                ]
            )
        return table(["Host", "Immediate", "Repaint after focus", "Extra p50 ms"], rows)

    return tabs(
        "rotations",
        [
            ("Matrix release", compare(data["original"])),
            ("Workspace", compare(data["workspace"])),
        ],
    ) + bullets(
        [
            "In the paired trials a single F8 generated two replies on Dioxus Native in both generations and Vizia in the matrix release. A separate pilot also saw this on the Vizia workspace build. With one verified post-focus frame, all 90 matrix rounds and 96 workspace rounds met both the input and content checks. That is evidence for an ordering requirement, not a guarantee or a recommendation to redraw an entire window per key.",
            "A follow-up, not extra samples in the long runs. All clients on a single Xvfb share one display. Show a live, unsubmitted draft, hide, remap, paint, explicitly focus. Issue F8 once, require exactly one receipt, park both terminals. Repeat with F9 to recover. Alternate a 20 ms hold and a press released immediately. Check the input pipe for another 50 ms after the first receipt. A repeated f8 in this table means one injected press produced two replies.",
            "The second condition verifies one extra picture after selecting the input window before issuing the first key. It does not sleep to suppress duplicates. The extra cost is the median time for that step. Conditions ran separately, fenced first. A success does not establish which toolkit or window-system event caused a different run to fail.",
            "Require six rounds with exactly one reply per key, unchanged underlying text, a covered region while parked and the same 350 × 299 interior on return, both at the frame marker and after 100 ms. Failures in transport stop that client. Retain pixel mismatches independently. This short fixed-layout check is not the alternating split workload.",
            "Prefer an explicit input-ready acknowledgment tied to the current window and writer generation. Never discard two identical typed letters on a timer. A visible frame and an operating-system focus query alone cannot prove single delivery.",
        ]
    )


def endurance(document, table, figure, bullets, caution):
    data = read("endurance")
    runs = {key: spec for key, spec in RUNS.items() if key in data}
    baseline = set(runs) == {"original"}
    assert baseline or runs == RUNS
    stops = list(failures(data, runs))
    rows = []
    stats = []
    for kind, (title, hours, key) in runs.items():
        arms = list(outcomes(data, kind))
        passed = sum(not failed for _, _, failed in arms)
        stats.append((f"{passed} / {len(arms)}", title + " · finished"))
        rows.append(
            [
                title,
                f"{hours} h",
                len(arms),
                passed,
                sum(len(seq) for _, seq, _ in arms),
                key,
            ]
        )
    controls = "".join(
        f'<button data-test="{k}" aria-pressed="{str(i == 0).lower()}">{name}</button>'
        for i, (k, (name, *_)) in enumerate(runs.items())
    )
    viewer = f"""<div id="explore" style="border:1px solid var(--rule);border-radius:18px;background:var(--card);padding:16px;margin:26px 0">
    <div class="switch" aria-label="Workload">{controls}</div>
    <div class="switch" id="clients" aria-label="Client"></div>
    <p id="outcome"></p><div id="graphs"></div>
    <input type="range" style="width:100%;accent-color:var(--mint)" aria-label="Sample index" min="0" step="1">
    <output aria-live="polite" style="display:block;color:var(--mint);font-family:var(--mono);margin-top:12px"></output></div>
    <script>{Path(__file__).with_name("trace.js").read_text()}</script>"""
    chapters = {
        "timelines": (
            "Explore",
            "Follow a single process",
            "Choose a workload and a client. Drag through the measured samples or use the arrow keys. Each plot starts at zero and has its own vertical scale. Its width covers the whole requested interval, including time after failure.",
            viewer
            + table(
                ["Run", "Target", "Started", "Finished", "Readings", "Action metric"],
                rows,
            ),
        ),
        "stops": (
            "Failures",
            "Keep the missed interactions",
            "The first failed interaction retires that client for the rest of that run. No replacement client contributes readings to its curve.",
            table(
                ["Run", "Client", "Elapsed", "Prior samples", "Stage", "Observation"],
                stops,
            )
            + bullets(
                [
                    "A failed assertion or timeout is a failed trial. It does not by itself establish an application crash, memory leak or toolkit defect. Closing a failed process can produce its own second event.",
                    "An isolated workspace is not a retest of shared window focus. Changing the controller, display ownership and workload at the same time cannot attribute a difference to one fix.",
                    "Treat mapping, paint, keyboard focus and permission to write as different events. A foreground job may keep making progress while input is parked. Never resend a keystroke just because the first window was slow to return.",
                ]
            ),
        ),
        "numbers": (
            "Compare",
            "What got slower?",
            "Within each workload, compare the ordinary interaction with its worst observed tail. The original action is a single list selection, not a full workspace cycle.",
            tabs(
                "series", [(v[0], comparison(data, k, table)) for k, v in runs.items()]
            )
            + bullets(
                [
                    "Milliseconds, nearest-rank p95. A partial client has only the samples before its failure. The first isolated tick starts attached and is excluded from Return. Dashes mean no usable reading, not zero.",
                    "PSS is proportional resident memory across readable presenter processes, in MiB. If any member could not be read the sample has no PSS. FD count covers the primary process only. The controller, terminal keeper and display server are separate. Growth is not proof of a leak.",
                    "Sampling uses monotonic elapsed time, not calendar time across system suspension. These are intermittent interactions rather than nine hours of constant rendering. Machines and seats shared host resources; timings are not independent.",
                ]
            ),
        ),
        "press": (
            "One press",
            "Did one key turn into two?",
            "The long run checks the next expected command. A second experiment reads every response to a single press, before sending the next one.",
            rotations(data["rotation"], table, bullets),
        ),
        "method": (
            "Reproduce",
            "Four different stressors",
            "The same fifteen candidates entered each workload. Qt Widgets retained its own data; the separate Qt Quick adapter joined the integrated workspace trial.",
            bullets(
                [
                    "Original list · one resident window per toolkit. Every two minutes unhide, focus and paint a new selection. Press Down and verify the new highlight. Hide again. No PTY. Return measures remapping and the first highlight; action includes Down and the second highlight.",
                    "At map · one shared private display. Bring a matrix client back and focus as soon as it maps. Increment a live shell counter, alternate split width, verify fresh output. Press F8 to park and F9 to return. Require unchanged terminal capture and the exact pane interior. Return measures mapping through the first paint; action includes both keys and both subsequent paints.",
                    "After paint · same matrix journey on a second private display, but set focus after the new picture is visible. The Boolean in the raw data refers to the instant just before explicit focus. Neither shared run sends input to a user desktop.",
                    "Parked workspaces · an independent Xvfb and two Rust-owned shells per client. Every three minutes recover an unfinished command, insert and erase a letter, inspect a job emitting a counter every seven seconds, change the theme and agent view, then park. Reject a letter sent while parked. Verify the original draft on final return. The cycle includes recovery. There is no repeated remapping between these samples.",
                    "Each trial used the builds available at launch. The resident workspace predates the later interactive batching, pointer-order and density corrections. It drives the common scene controller directly, not an installer or a cross-platform release. No timings from different builds are pooled.",
                ]
            )
            + details("Replay on dedicated Linux seats", REPLAY),
        ),
    }
    data["labels"] = ARMS
    return page(
        document,
        "Workspace endurance",
        "Eight-hour baseline" if baseline else "After nine hours",
        "Inspect the completed list run and the short shared-display controls. Three longer PTY runs are still in progress; their protocols, not interim results, are included below."
        if baseline
        else "What survives when a real draft is parked but another shell keeps working? Compare dedicated workspaces with three earlier shared-display workloads, including the first failed interaction.",
        chapters,
        data,
        stats,
        figure(
            IMAGE + "park.webp",
            "The parked workspace · reference frame from the same scene, not a time-lapse.",
        ),
    )
