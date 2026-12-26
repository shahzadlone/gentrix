"""Separate native actions, shared workspace behavior and renderer experiments."""

from collections import Counter
from statistics import median

from ..report import ARMS, cards, costs, page, panels, p95, read
from .access.report import chapter as access
from .pressure.report import chapter as pressure
from .roam.report import chapter as roam

IMAGES = "engineering/specialization/images/"
DIRECT = ("egui", "gpui", "qt", "quick")


def duration(values):
    return f"{median(values):.2f}"


def observations(row, mode, metric="timings", index=1):
    return [
        t[index]
        for run in row["regions"]
        for b in run
        if b["mode"] == mode
        for t in b[metric]
    ]


def releases(row):
    pointer = row["control"][:24]
    takeover = row["control"][24:]
    return (
        sum(c["ok"] for c in pointer),
        sum(c["result"] == "accepted" for c in takeover),
        sum(c["ok"] for c in takeover),
    )


def actions(rows, table, bullets):
    summary = []
    for key, label in ARMS.items():
        r = rows[key]
        failed = Counter(c["case"] for c in r["control"][:24] if not c["ok"])
        p, received, held = releases(r)
        changes = sum(
            c["result"] == "accepted"
            and c["before_up"] != c["was_parked"]
            and c["after_up"] != c["before_up"]
            for c in r["control"][24:]
        )
        summary.append(
            [
                label,
                f"{p}/24",
                ", ".join(f"{k} ×{n}" for k, n in failed.items()) or "—",
                f"{received}/2",
                f"{held}/{received}" if received else "Unavailable",
                changes if received else "—",
            ]
        )
    return (
        table(
            ["Control", "Pointer", "Mismatched cases", "AT accepted", "Held", "Undone"],
            summary,
        )
        + "<p><strong>Held:</strong> the requested state appeared while the mouse was down and survived release. Undone counts a visible reversal, not a missing action. A successful API reply is not enough. Unavailable means no matching action could be invoked in this build.</p>"
        + bullets(
            [
                "Twelve cases in both orders. Hold, key before or after, unbound key, marker change, moving cursor, and two orders of move plus key must act once on release. Drag out, drag in, secondary click and release over a different control must not activate. Match the title before and after mouse-up plus a separate cursor witness.",
                "Then press and hold Park or Recover, request that action through AT-SPI, read the screen, release and read again. Repeat from the resulting state. These are local Linux UI actions, not an actual job being stopped.",
                "These are control programs, not the workspace image presenters. egui uses AccessKit plus the application guard; GPUI uses the public hit-test gesture adapter. Slint, Vizia, Dioxus Native and Swing use the keyboard-study builds. Other rows use the reference controls. No hidden change to the original studies.",
            ]
        )
        + "<p><strong>Implementation rule:</strong> bind the press to a specific action and pane lifetime. If keyboard, assistive input or another view changes the action first, cancel that press. A stale release must never invoke the new action under the pointer.</p>"
    )


def tour(rows, table, figure):
    captures = [
        (
            "Source",
            "source",
            "Two real Bash PTYs. A scratch Git diff and build log; the Matrix rail continues to move.",
        ),
        (
            "Hover",
            "peek",
            "A live Gents fixture in a sliding preview. The next key extended the Bash draft, not the agent draft.",
        ),
        (
            "Inbox",
            "inbox",
            "Same agents, different ordering. Follow the Pi Roam row, then return through its parent in the nested view.",
        ),
        (
            "Guests",
            "review",
            "The Gents renderer was terminated. Its draft returned, a stale write was refused, and the Pi Roam peer kept its process and state.",
        ),
        (
            "Browsers",
            "profiles",
            "Two isolated Chromium profiles on the same loopback origin hold different drafts. The right renderer is the next one to crash.",
        ),
        (
            "Resize",
            "resize",
            "Follow the divider, cursor trail and two miniature layouts. The final left split is 655 of 1,070 pixels.",
        ),
        (
            "Snap",
            "snap",
            "A held header crosses to the other pane. Preview placement before releasing.",
        ),
        (
            "Swap",
            "moved",
            "The draft went with the shell, not its old screen coordinates.",
        ),
        (
            "Park 60%",
            "turn",
            "The keeper has already parked both PTYs. A real key while parked must not reach the shell.",
        ),
        (
            "Reverse",
            "undo",
            "Recover mid-animation. Resume from the current deformation rather than flashing the parked endpoint.",
        ),
        (
            "Return",
            "restored",
            "Check the same draft, log, pane order and split after recovery.",
        ),
        (
            "Lotus",
            "lotus-return",
            "The light palette uses the same cache boundary. Changing the theme invalidates both terminal surfaces.",
        ),
    ]
    timing = []
    motion = []
    for k, label in ARMS.items():
        r = rows[k]["journey"]

        def phase(name, index=3):
            return duration([f[index] for f in r["frames"] if f[0] == name])

        timing.append(
            [
                label,
                len(r["checks"]),
                len(r["equivalent"]),
                phase("full", 1),
                phase("cached", 1),
                phase("preview"),
                *[round(t) for t in r["crash_ms"]],
            ]
        )
        motion.append(
            [
                label,
                phase("resize"),
                phase("swap"),
                round(r["first_reverse_ms"]),
                round(r["return_ms"]),
                phase("reduced"),
                max(t[1] for t in r["checks"]),
            ]
        )
    return (
        panels(
            "walk",
            [
                (title, figure(IMAGES + image + ".webp", caption))
                for title, image, caption in captures
            ],
        )
        + "<p>GPUI window readbacks, not concept art. Select a frame to enlarge it. The presenter displays a shared scene; the test controller drives pointer samples and preview progression. The Gents surface uses the trial conversation and draft SDK, not live model inference. Pi Roam runs its settings view. Chromium runs out of process, not as native child widgets.</p>"
        + panels(
            "live-data",
            [
                (
                    "Rendering and guests",
                    table(
                        [
                            "Window · ms",
                            "Checks",
                            "Exact",
                            "Paint",
                            "Cached",
                            "Preview",
                            "Gents",
                            "Web",
                        ],
                        timing,
                    )
                    + "<p>Checks: whole-window readbacks with four independently checked regions. Exact: full RGB comparisons of cached versus fresh controller renders at the same animation tick. Paint and Cached: median controller raster only, six baseline frames followed by seven cached including installation. Preview: median preparation to marker for the slide and exit. Gents and Web: one renderer crash each to checked redraw, including lease rejection. No other renderer restart was allowed.</p>",
                ),
                (
                    "Movement and return",
                    table(
                        [
                            "Window · ms",
                            "Divider",
                            "Swap",
                            "First reverse",
                            "Restored",
                            "Reduced",
                            "Max error",
                        ],
                        motion,
                    )
                    + "<p>Divider and Swap are median sampled frame times, not drag-to-glass latency. First reverse and Restored start at F9; they include the test driver, keeper, serial comparisons and a second reference render at completion. Reduced combines two static frames and a single-step park and return. Max error is the worst mean absolute channel difference in any checked region, out of 255.</p>",
                ),
            ],
        )
        + "<h3>What changed without replacing the window?</h3><p>Install a two-entry cache keyed by PTY, contents, dimensions, active/closed state, read-only flag and palette. Retain clean terminal pixels, not the hover card, cursor trail, map or Matrix background. The same process continues through drag, park, return, browser recovery and palette changes. Remove the cache, type again and require the original unfinished line to become <code>zax</code> in the same shell, with no change in its sibling.</p>"
        + "<p>All 192 same-tick comparisons matched. The paired median reduction in controller paint time was 4.28 ms. This saved work before the framework saw any pixels. The first visible reverse took a median 86 ms in the instrumented run. That is too slow to declare the interaction finished: decouple the first response from serial diagnostics, but never show a session as writable before its owner agrees.</p>"
        + "<p>A first trial compared an old pre-resize terminal grid against a reflowed recovered grid. All 16 failed that check. The corrected driver follows the interactive loop: refresh both grids after resize and swap, verify the draft and build witness, then compare that committed grid after both recoveries. It does not clear the draft or omit the equality check. Cache timing is fixed-order and warm; see the paired transport experiment before attributing savings to a toolkit.</p>"
    )


def damage(rows, table, bullets):
    comparisons = []
    direct = []
    for name, label in ARMS.items():
        r = rows[name]
        full = observations(r, "full")
        relay = observations(r, "relay")
        comparisons.append(
            [
                label,
                duration(full),
                duration(relay),
                duration(observations(r, "full", "paired")),
                duration(observations(r, "relay", "paired")),
                duration(observations(r, "relay", index=0)),
                sum(b["bridge_ms"] for run in r["regions"] for b in run),
            ]
        )
    for name in DIRECT:
        r = rows[name]
        for mode, label in [("patched", "Full"), ("direct", "Strip")]:
            samples = observations(r, mode)
            blocks = [b for run in r["regions"] for b in run if b["mode"] == mode]
            direct.append(
                [
                    ARMS[name],
                    label,
                    duration(samples),
                    f"{p95(samples):.2f}",
                    duration(observations(r, mode, "paired")),
                    sum(b["cpu_ms"] for b in blocks),
                    *[
                        duration(
                            [
                                t[1]
                                for b in run
                                if b["mode"] == mode
                                for t in b["timings"]
                            ]
                        )
                        for run in r["regions"]
                    ],
                ]
            )
    return (
        "<h3>One changing line, two independent panes</h3>"
        + cards(
            [
                (
                    "Full image",
                    "4,838,400 B",
                    "1344 × 900 opaque RGBA, before framing.",
                    False,
                ),
                (
                    "Single update",
                    "62,465 B",
                    "488 × 32 plus one slot byte. About 98.7% less on this pipe.",
                    False,
                ),
                (
                    "Compatibility",
                    "16 windows",
                    "A Rust process expands ordered updates into the original full image.",
                    False,
                ),
                (
                    "Direct",
                    "4 builds",
                    "New application code against toolkit APIs. No framework source edits.",
                    False,
                ),
            ]
        )
        + panels(
            "damage-views",
            [
                (
                    "Direct comparison",
                    table(
                        [
                            "Reader · ms",
                            "Input",
                            "Median",
                            "p95",
                            "Two strips",
                            "CPU",
                            "Pass 1",
                            "Pass 2",
                        ],
                        direct,
                    )
                    + "<p>Each pair uses the <strong>same modified executable</strong>. Full sends a base image with a one-byte tag. Strip retains the base and updates only one slot. Median and nearest-rank p95 cover 96 serial samples per mode. Two strips is median time for a back-to-back pair until the second witness; both strips are checked. CPU is presenter CPU milliseconds summed across the serial blocks, not time to display. Last two columns split the medians by run.</p>",
                ),
                (
                    "All presenters",
                    table(
                        [
                            "Unmodified · ms",
                            "Full",
                            "Bridge",
                            "Full pair",
                            "Bridge pair",
                            "Bridge write",
                            "Extra CPU",
                        ],
                        comparisons,
                    )
                    + "<p>The bridge receives a strip and writes a complete frame to the unmodified client. The shorter upstream write is not the end of presentation. Extra CPU counts just the bridge during the 96 serial draws; it is not a net saving. Full and Bridge measure through readback. Compare each client with itself: this is not native damage support on every toolkit.</p>",
                ),
            ],
        )
        + "<p><strong>Read the tail as well as the median.</strong> Direct updates reduced median latency in all four readers. Qt Widgets led this fixed, opaque workload. egui had the lowest Rust median; GPUI had the lower Rust p95 and used fewer presenter CPU ticks. Both GPUI runs improved in the median, but the first by less than a tenth of a millisecond. Do not project a small strip onto a translucent, moving workspace. Reconstructing the full frame in the bridge improved median latency on only 7 of 16 presenters.</p>"
        + "<h3>How to replace a renderer without changing the session</h3>"
        + bullets(
            [
                "egui: keep the texture and call set_partial. Consume every pending patch, not only the last packet. This build enables AccessKit, but the texture does not expose terminal semantics.",
                "GPUI: retain the base and up to two small images. Remove replaced images from the cache. An absolute layer per fixed slot is enough for this test; it is not a proposal for one element per glyph.",
                "Qt Widgets: invalidate one rectangle, with QPainter drawing the clipped layers. Qt Quick: replace the dirty scene-graph texture and retain the others. These measure drawing only, not WebEngine.",
                "All paths: a new full image clears both overlays. Test with a different palette and layout. Geometry, zoom, device loss, missed sequence numbers or a changed session need a fresh base in a real client. Never drop an independent patch as if it were a complete frame.",
            ]
        )
        + "<p>Two Linux accelerated XWayland passes, opposite candidate order. Each path uses two blocks per pass in ABBA or BAAB order. Each block starts with a full Source capture, alternates 24 synthetic progress strips, repeats as 12 adjacent pairs and ends with a Lotus reset. Stop the clock at the in-band marker, then check both strips and whole-image channel means independently (≤1.5/255). Precomputed opaque pixels; no parsing, raster, interactive typing or network. Timers start before writing, poll after flush with a 250 µs sleep and include scheduling. These are not refresh rates or physical display times. The pilot used coarser polling and is excluded.</p>"
    )


def inventory(rows, table):
    lines = costs()
    records = []
    for name, label in ARMS.items():
        r = rows[name]["journey"]
        records.append(
            [
                label,
                lines[name],
                r["rest"]["pss_mib"],
                r["active"]["pss_mib"],
                r["cpu_ms"],
                round(r["elapsed_ms"]),
                r["hits"],
                r["misses"],
            ]
        )
    return (
        table(
            [
                "Presenter",
                "Lines",
                "Start MiB",
                "Later MiB",
                "CPU ms",
                "Wall ms",
                "Hits",
                "Misses",
            ],
            records,
        )
        + "<p>Nonblank presenter source including shared helpers where applicable. Qt variants share a source file. Excludes dependencies, controller, guest implementation and build system. Proportional memory after the first frame and before cache removal, not peak. Process-tree CPU and elapsed time between those points include waits for other work, capture and review. No keeper, test driver or separate guest provider in the presenter totals. Hits and misses are shared controller counts, not GPU cache counters.</p>"
        + "<p>Measure maintenance by the obligations that survive a port. Keep terminal state and input permission in Rust. Give every adapter a full redraw path, a bounded set of replaceable layers and a tested way to discard them. Keep accessible names, selection and focus outside the bitmap. Keep native windows, IME integration, text geometry and graphics resource lifetime in the platform layer. Source length is not a staffing estimate.</p>"
    )


def profiles(data, table):
    choices = []
    for name, label in ARMS.items():
        row = data["presenters"][name]
        journey = row["journey"]
        phone = data["roam"]["rows"][name]
        busy = data["pressure"]["runs"][name]["samples"]
        guarded = data["access"][name]["guarded"]
        pointer, accepted, held = releases(row)
        routes = [("Original", "full"), ("Bridge", "relay")]
        if name in DIRECT:
            routes.extend(
                [("Modified · full", "patched"), ("Modified · strip", "direct")]
            )
        choices.append(
            (
                label,
                cards(
                    [
                        (
                            "Native action",
                            f"{pointer}/24",
                            f"Assistive action held: {held} of {accepted} accepted; two attempted.",
                            pointer != 24 or held != 2,
                        ),
                        (
                            "Loaded terminal",
                            duration([t[3] for t in busy["scoped"]["key_ms"]]) + " ms",
                            "Median visible key with 32 hidden jobs on a software seat.",
                            False,
                        ),
                        (
                            "Phone → desktop",
                            f"{phone['append_to_desktop_ms']:.0f} ms",
                            "One remote edit. The old Return was "
                            + phone["return"]
                            + ".",
                            False,
                        ),
                        (
                            "Delayed draft",
                            guarded["decision"].capitalize(),
                            f"{len(journey['equivalent'])} exact cached scene comparisons in the separate live trial.",
                            not guarded["untouched"],
                        ),
                    ]
                )
                + table(
                    ["Drawing path", "Median ms", "p95 ms", "Pair ms"],
                    [
                        [
                            title,
                            duration(observations(row, mode)),
                            f"{p95(observations(row, mode)):.2f}",
                            duration(observations(row, mode, "paired")),
                        ]
                        for title, mode in routes
                    ],
                ),
            )
        )
    return (
        "<h3>Inspect one candidate</h3><p>Compare the drawing paths within a build. The other observations are separate experiments. A missing strip row means no direct adapter was built, not that the toolkit cannot support one.</p>"
        + panels("profile", choices)
    )


def specialization(document, table, figure, bullets):
    rows = read("specialization")
    data = {
        "presenters": rows,
        **{k: read("specialization/" + k) for k in ("access", "pressure", "roam")},
    }
    assert all(
        set(d) == set(ARMS)
        for d in (rows, data["access"], data["pressure"]["runs"], data["roam"]["rows"])
    )
    for r in rows.values():
        assert r["journey"]["phase"] == "complete" and len(r["control"]) == 26
    checks = sum(len(r["journey"]["checks"]) for r in rows.values())
    winners = ", ".join(ARMS[k] for k in DIRECT if releases(rows[k]) == (24, 2, 2))
    summary = (
        cards(
            [
                (
                    "Build first",
                    "Rust session owner",
                    "No window, guest or animation owns a shell. A phone reconnects to the owner, not to desktop pixels.",
                    False,
                ),
                (
                    "Compete on one surface",
                    "egui and GPUI",
                    "Keep the guarded egui baseline and the GPUI adapter. Require both to expose a real editable, readable terminal.",
                    False,
                ),
                (
                    "Specialize now",
                    "Changing rows",
                    "A small change should not move a full desktop. Keep the old full redraw as a correctness reference.",
                    False,
                ),
                (
                    "Do not ship yet",
                    "Input ownership",
                    "A later focus snapshot cannot authorize an earlier edit. Revoke on departure and require a fresh action.",
                    True,
                ),
            ]
        )
        + f"<p><strong>{winners}</strong> satisfied all 26 native action cases. That is not a result for the whole workspace. None of the image-only hosts demonstrated a direct Chinese commit in the matched control. An accessible button does not make a screenful of pixels an accessible terminal.</p>"
        + "<h3>Where the framework stops</h3>"
        + table(
            ["Question", "Tested where", "What counts"],
            [
                [
                    "Can I trust a click?",
                    "Native controls",
                    "Title and cursor after mixed input",
                ],
                [
                    "Can a pane change independently?",
                    "Shared workspace + real PTYs",
                    "Draft, sibling, geometry and pixels",
                ],
                [
                    "Does a small update help?",
                    "Original hosts + Rust bridge; four direct readers",
                    "Serial, back-to-back and reset readbacks",
                ],
                [
                    "Can a phone take over?",
                    "Delayed TCP and a second display",
                    "One writer, no automatic resend, unchanged dimensions",
                ],
                [
                    "Can I type and review text?",
                    "Host and GTK companion separately",
                    "Committed text, selected result and speech",
                ],
            ],
        )
        + "<p>These are independent programs and fixtures on one Linux machine, not a composite score or a new shipping build. Select a chapter for the conditions behind each result. All data includes the measured rows, not private logs or shell transcripts.</p>"
    )
    method = """<h3>Recommendation: keep a replaceable presentation layer</h3>
    <p>Start with an ordinary framework window. Build one Rust terminal surface with a visible-row cache, a semantic text range and revocable input. Put the same implementation inside guarded egui + AccessKit and GPUI with the public gesture adapter. Keep Qt as an independent comparison. Do not build two multiplexers or fork an entire GUI to fix a single action.</p>
    <p>Run an integrated release gate next: real IME composition and selection through resize, focus loss and recovery, a screen reader following new output, mixed pointer and keyboard input, and two live guest panes on the same build. Compare equal workloads on physical Linux, Windows and macOS at multiple scales and on weak graphics. Require iOS and Android sleep, reconnect and network switching before promising mobile quality. Favor GPUI if its retained layers keep the advantage under those constraints without private patches; keep the simpler adapter if they tie.</p>
    <h3>Read and reproduce</h3><p>The repository’s <code>research/desktop-trial.md</code> → Workspace specialization lists build roots, ordering and capture commands. See <code>lab/desktop/engineering/specialization</code> for all drivers, the Rust bridge and application patches. The load, input and phone chapters include replay instructions. Trials overlapped on isolated seats; the same accelerated seat was serialized. Floem uses its software path in the shared workspace. The region confirmation used the same GPU seat in two orders.</p>
    <p>Download All data. Under presenters each control contains the action sequence; journey.frames stores phase, preparation, send and cumulative marker time in ms. Checks hold a label and maximum region error. Events record input to handler return, not display. Regions are grouped by pass and block; timings, paired and reset use [write ms, cumulative visible ms, channel error]. Pressure, access and roam carry their own observations. No sum across unrelated studies is meaningful.</p>"""
    summary += profiles(data, table)
    chapters = {
        "decision": (
            "Decision",
            "Choose what to own",
            "A native multiplexer can keep its framework and still own the performance-critical parts.",
            summary,
        ),
        "workspace": (
            "Workspace",
            "Follow a draft through the workspace",
            "Start with a live shell. Peek at an agent without moving the keyboard. Recover a tab before it finishes parking.",
            tour(rows, table, figure),
        ),
        "layers": (
            "Rendering",
            "What if only one line changes?",
            "Compare the same picture over three delivery paths. A fast write is not proof of a fast redraw.",
            damage(rows, table, bullets),
        ),
        "controls": (
            "Gestures",
            "One press must not undo another action",
            "Activate Park through an accessibility API while the mouse is still down. Then release it.",
            actions(rows, table, bullets),
        ),
        "load": (
            "34 terminals",
            "Keep typing while other jobs print",
            "Do not make one keystroke wait for every hidden terminal.",
            pressure(table, figure, bullets),
        ),
        "input": (
            "Input and speech",
            "Leave, return, then receive an old edit",
            "The same pane can be active again without the original permission still being valid.",
            access(table, figure, bullets),
        ),
        "phone": (
            "Phone",
            "Return from another country",
            "Take control without resizing the home terminal. Lose a reply, then reconnect as a reader.",
            roam(table, figure, bullets),
        ),
        "cost": (
            "Ownership",
            "What each window costs",
            "Separate the presenter, the session owner and the guest processes before comparing memory.",
            inventory(rows, table),
        ),
        "next": (
            "Next proof",
            "The production decision stays open",
            "One integrated terminal, two Rust adapters, explicit acceptance criteria.",
            method,
        ),
    }
    return page(
        document,
        "Workspace specialization",
        "One moving line",
        "Keep the session steady while panes, devices and renderers change. Where does custom Rust code actually help?",
        chapters,
        data,
        [
            ("15 + 1", "Candidates + Qt Quick"),
            (str(checks), "Workspace checks"),
            ("34", "PTYs per load run"),
            ("260 ms", "Nominal added RTT"),
        ],
        figure(
            IMAGES + "peek.webp",
            "GPUI presenter · the Gents preview opens while Bash retains the keyboard.",
        ),
    )
