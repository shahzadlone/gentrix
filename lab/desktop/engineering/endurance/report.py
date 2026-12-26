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


def failures(data):
    for kind, (title, _, _) in RUNS.items():
        for name, series, lost in outcomes(data, kind):
            for e in lost:
                yield [
                    title,
                    ARMS[name],
                    clock(e["seconds"]),
                    len(series),
                    e.get("position") or "—",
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


def drift(data, kind, table):
    """Compare matched periods, not one startup frame with one final frame."""
    action = RUNS[kind][2]
    ticks = 10 if kind == "isolated" else 15
    rows = []
    for name, samples, lost in outcomes(data, kind):
        if lost:
            rows.append([ARMS[name], "Stopped", "—", "—", "—", "—"])
            continue
        early = samples[1 : ticks + 1]
        late = samples[-ticks:]

        def change(field):
            a = [s[field] for s in early]
            b = [s[field] for s in late]
            if not a or not b or None in a or None in b:
                return "—"
            first, last = median(a), median(b)
            return f"{first:.1f} → {last:.1f} ({last - first:+.1f})"

        rows.append(
            [
                ARMS[name],
                f"{len(early)} / {len(late)}",
                change(action),
                change("pss_mib"),
                change("fds"),
                max(s["processes"] for s in samples),
            ]
        )
    return table(
        ["Presenter", "Readings", "Action ms", "PSS MiB", "FDs", "Peak processes"],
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
LIVE_PATH=xvfb bash "$seat" "$B" "$R/prompt" --prompt "$K"
LIVE_PATH=xvfb bash "$seat" "$M" "$R/marker" --marker
python3 -B "$E/endurance/readiness.py" "$R/readiness" "$K"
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


def ordering(data, table):
    rows = []
    for kind in ("map", "paint"):
        run = data[kind]
        stops = [
            failure
            for arm in run["arms"].values()
            for failure in arm["failures"]
            if failure["error"] == "Terminal text changed while parked"
        ]
        first = sum(e["position"] == 1 for e in stops)
        rows.append(
            [
                RUNS[kind][0],
                f"{first} / {run['epochs']}",
                f"{len(stops) - first} / {run['visits'] - run['epochs']}",
            ]
        )
    return (
        "<h3>Who was first after the idle interval?</h3>"
        + "<p>Count only terminal-text mismatches, not key or image failures. Each epoch starts with the first remaining client. A failed client leaves the rotation, so a different toolkit can inherit that position. Denominators include every attempted visit, even a visit that stopped before reading the terminal.</p>"
        + table(["Shared run", "First visit", "Later visits"], rows)
        + "<p>All six text mismatches were on the first visit: six of 527 first visits and none of 5,842 later visits. In the after-paint run that position passed from egui to Iced, Slint, GPUI and Freya. Position was not randomized. The first visit after idle, scheduling, the keeper and the toolkit cannot be separated here. Do not rank those clients by time to failure.</p>"
    )


def readiness(data, table):
    checks = list(data.values())
    count = sum(s["iterations"] for s in checks)
    return (
        "<h3>Without a presenter</h3>"
        + f"<p>Run the original Bash command {count:,} times across 15 concurrent PTYs, 180 each. No FIFO, graphical client or synthetic delay. Take the first capture containing the numbered result, park and return, then repeat park and return after seeing the next prompt on that same command.</p>"
        + table(
            ["Check", "Observations"],
            [
                [title, sum(len(s[key]) for s in checks)]
                for key, title in [
                    ("early", "First capture lacked the complete next prompt"),
                    ("changed", "Screen changed across the first park"),
                    (
                        "changed_after_ready",
                        "Screen changed after waiting for the prompt",
                    ),
                    (
                        "other",
                        "Initial vs complete differed beyond a missing prompt or trailing empty lines",
                    ),
                ]
            ],
        )
        + "<p>The second comparison always comes later. This checks whether a result line alone is a reliable idle signal in this fixture, not a performance comparison. Do not look for a literal shell prompt in production. Monitor terminal output and writer ownership independently.</p>"
    )


def prompts(data, table, bullets):
    rows = []
    for k, records in data.items():
        by_time = {row["when"]: row for row in records}

        def exact(condition):
            return "Same" if by_time[condition]["unchanged"] else "Changed"

        rows.append(
            [
                ARMS[k],
                exact("visible"),
                exact("parked"),
                sum(r["at_prompt"] for r in records),
                sum(r["once"] for r in records),
                sum(r["draft"] for r in records),
            ]
        )
    return table(
        [
            "Presenter",
            "Prompt before park",
            "Prompt during park",
            "At prompt / 2",
            "One marker / 2",
            "Draft / 2",
        ],
        rows,
    ) + bullets(
        [
            "The after-paint trial recorded terminal text mismatches before it compared the restored pixels. The first was egui after 179 samples. The trial saw the command’s result, not necessarily the shell’s next prompt. It did not save the text differences, so the cause remains unknown.",
            "A separate experiment controls the ordering. A real shell emits one numbered result and blocks on a private FIFO. Release it either before the first capture or while parked, alternating order by host. The shell then renders a unique prompt. No sleeps decide when output is complete.",
            "Press F8 to park. Try an ordinary letter while parked, then return with F9. Check that the latest complete capture survives, exactly one result is present and the other shell’s unsent draft is identical. The controlled case uses the workspace adapter, not the original matrix binary.",
            "Require exact snapshots only for idle content. For running jobs keep the same writer generation rules, verify fresh output by sequence, and check unsent input separately. New output is allowed; unauthorized input, missing records and duplicate commands are not.",
        ]
    )


def markers(data, table, bullets):
    rows = []
    for key, records in data.items():

        def changed(field):
            return sum(bool(r[field]) for r in records)

        rows.append(
            [
                ARMS[key],
                changed("early"),
                changed("late"),
                changed("cover"),
                changed("markers"),
                changed("initial_to_final"),
                changed("settled"),
            ]
        )
    return table(
        [
            "Host",
            "Initial drift",
            "Return drift",
            "Cover",
            "Markers differ",
            "First vs final",
            "Settled differ",
        ],
        rows,
    ) + bullets(
        [
            "Both shared terminal runs stopped Tk on the third recovery: the pane did not return to the initial capture within three seconds. Was that capture a stable reference? Run eight more remaps on each original matrix presenter, alternating widths 448 and 672. Hold all ten lines fixed within each park and return.",
            "Read the same 390 × 390 pane interior at the header marker and again 100 ms later. Initial and return drift count pairs that changed in that interval. Cover counts parked images distinct from the settled active view. The last three columns compare before and after at the markers, from the first marker to the final read, and at both delayed reads. Counts are out of eight.",
            "This control uses the same matrix binaries and a separate private X server, without a PTY or key input. All 120 delayed returns matched their originals, even at the markers. This did not reproduce the long-run failure. Matching reads alone cannot prove either image was correct. Do not add a fixed delay to the shipping application.",
        ]
    )


def endurance(document, table, figure, bullets, caution):
    data = read("endurance")
    stops = list(failures(data))
    rows = []
    stats = []
    for kind, (title, hours, key) in RUNS.items():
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
        for i, (k, (name, *_)) in enumerate(RUNS.items())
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
            "<p><strong>15 of 16 independent workspaces completed nine hours.</strong> Each finisher kept an unsent command intact while a second shell reached counter 4,628. Electron missed a restore key at 08:21:02. Select it below to see where the measurements stop.</p>"
            + viewer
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
                [
                    "Run",
                    "Client",
                    "Elapsed",
                    "Prior samples",
                    "Position",
                    "Stage",
                    "Observation",
                ],
                stops,
            )
            + ordering(data, table)
            + bullets(
                [
                    "A failed assertion or timeout is a failed trial. It does not by itself establish an application crash, memory leak or toolkit defect. Closing a failed process can produce its own second event.",
                    "On the independent Electron seat the presenter did not report F9 within two seconds after 167 successful cycles. The controller did not retry the key. Shutdown then exceeded its independent eight-second limit. We have no observation of the draft after that point; neither loss nor a successful restore was established.",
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
                "series", [(v[0], comparison(data, k, table)) for k, v in RUNS.items()]
            )
            + bullets(
                [
                    "Milliseconds, nearest-rank p95. A partial client has only the samples before its failure. The first isolated tick starts attached and is excluded from Return. Dashes mean no usable reading, not zero.",
                    "PSS is proportional resident memory across readable presenter processes, in MiB. If any member could not be read the sample has no PSS. FD count covers the primary process only. The controller, terminal keeper and display server are separate. Growth is not proof of a leak.",
                    "Sampling uses monotonic elapsed time, not calendar time across system suspension. These are intermittent interactions rather than nine hours of constant rendering. Machines and seats shared host resources; timings are not independent.",
                ]
            ),
        ),
        "drift": (
            "Drift",
            "Compare the first and last half hour",
            "Does a spike persist? Each cell compares the two medians and gives the change in parentheses. Only full-length clients qualify here. Inspect failed runs under Failures.",
            tabs("drift-runs", [(v[0], drift(data, k, table)) for k, v in RUNS.items()])
            + bullets(
                [
                    "All 15 independent finishers ended with the same number of main-process file descriptors they started with. Their last-window median PSS was lower than the first. This host also ran other tests; these are observations, not a guarantee against leaks.",
                    "Exclude the startup sample. Compare ten scheduled ticks at three-minute intervals for parked workspaces, fifteen at two-minute intervals elsewhere. Each interval includes the tick at its end. Actual completion is slightly later than the scheduled time.",
                    "Action measures a whole cycle for a parked workspace, park and return on the two shared terminal runs, and Down on the original list. Compare changes within a row, not absolute latency across workloads.",
                    "Peak processes counts the largest observed presenter tree, including startup. A shared library can gain PSS when a neighboring client exits. An unreadable process in either window removes that memory comparison. Neither a rise nor a flat line proves what will happen in a daily session.",
                ]
            ),
        ),
        "press": (
            "One press",
            "Did one key turn into two?",
            "The long run checks the next expected command. A second experiment reads every response to a single press, before sending the next one.",
            rotations(data["rotation"], table, bullets),
        ),
        "markers": (
            "Paint order",
            "The header is visible. Is the pane ready?",
            "Test the content below the frame marker before relying on pixel equality across park and return.",
            markers(data["marker"], table, bullets),
        ),
        "prompt": (
            "Live output",
            "Did parking lose anything?",
            "A job can print while its tab is out of sight. Compare an exact snapshot against a known point in the shell’s output.",
            prompts(data["prompt"], table, bullets)
            + readiness(data["readiness"], table),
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
        "After nine hours",
        "What survives when a real draft is parked but another shell keeps working? Compare independent workspaces with three shared-display workloads, including the first failed interaction.",
        chapters,
        data,
        stats,
        figure(
            IMAGE + "park.webp",
            "The parked workspace · reference frame from the same scene, not a time-lapse.",
        ),
    )
