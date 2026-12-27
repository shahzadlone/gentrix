"""A direct comparison of text controls backed by the same Rust session owner."""

from statistics import median

from ..report import cards, page, panels, p95, read

NAMES = {"qt": "Qt Widgets", "egui": "egui + AccessKit", "gpui": "GPUI"}
IMAGES = "engineering/surface/images/"


def fraction(values):
    items = list(values)
    return f"{sum(items)}/{len(items)}"


def joined(values):
    return " · ".join(dict.fromkeys(values))


def timing(values, calc=median):
    return f"{calc(list(values)):.2f}"


def surface(document, table, figure, bullets):
    data = read("surface")
    gpu = data["gpu"]
    routes = {"gpu": "Accelerated seat", "software": "Software seat"}

    def samples(name, route=None):
        return [
            run["rows"][name]
            for key in ([route] if route else routes)
            for run in data[key]
        ]

    def shot(name, caption):
        return figure(IMAGES + name + ".webp", caption)

    def counted(name, predicate):
        return fraction(predicate(r) for r in samples(name))

    def trace(name):
        return [run[name] for run in data["speech"]]

    def native(row):
        return row["submit"] and row["pty_result"] and row["draft"]

    def summary(route):
        stats = []
        for name, title in NAMES.items():
            rows = samples(name, route)
            bursts = [b for row in rows for b in row["bursts"]]

            def coverage(rate):
                return sum(len(b["seen"]) for b in bursts if b["rate"] == rate)

            stats.append(
                [
                    title,
                    *map(coverage, (60, 120, 240)),
                    timing([v for b in bursts for v in b["keys"]], p95),
                    round(median(sum(b["cpu_ms"] for b in r["bursts"]) for r in rows)),
                    f"{median(r['end']['pss_mib'] for r in rows):.1f}",
                ]
            )
        return table(
            ["Client", "60/s", "120/s", "240/s", "Edit p95 ms", "CPU ms", "PSS MiB"],
            stats,
        )

    def motion(route):
        rows = []
        for name, title in NAMES.items():
            for rate in (60, 120, 240):
                blocks = [
                    b
                    for row in samples(name, route)
                    for b in row["bursts"]
                    if b["rate"] == rate
                ]
                lag = [t - b["sent"][index] for b in blocks for index, t in b["seen"]]
                rows.append(
                    [
                        title,
                        rate,
                        " / ".join(
                            str(sum(len(b["seen"]) for b in blocks if b["side"] == s))
                            for s in (0, 1)
                        ),
                        timing(lag),
                        timing(lag, p95),
                        timing([b["seen"][-1][1] - b["sent"][-1] for b in blocks], max),
                        fraction(b["peer"] == 0 and b["typed"] for b in blocks),
                    ]
                )
        return summary(route) + table(
            [
                "Client",
                "Offered/s",
                "Left / right",
                "Median ms",
                "p95 ms",
                "Last · max ms",
                "Peer intact",
            ],
            rows,
        )

    intro = cards(
        [
            (
                "Advance first",
                "Qt Widgets",
                "Best evidence for a usable text surface on both Linux paths. Keep the C++ window replaceable.",
                False,
            ),
            (
                "Rust alternative",
                "egui + AccessKit",
                "Strong accelerated updates. Resolve transcript range selection and software cost before accepting it.",
                False,
            ),
            (
                "Input blocker",
                "GPUI",
                "A candidate chosen after switching panes reached the new pane. Ordinary typing alone missed this.",
                True,
            ),
        ]
    )
    intro += "<h3>One shell, three presentations</h3>" + panels(
        "desktop",
        [
            (
                title,
                shot(
                    n + "-workspace",
                    title
                    + " · two real terminal transcripts above isolated browser and Gents surfaces. The shell draft is local.",
                ),
            )
            for n, title in NAMES.items()
        ],
    )
    intro += "<p>Choosing Rust for the keeper never required choosing Rust for the window. All three use the same Rust projection, two real PTYs, native selectable output, local composers and guest bridge. No toolkit owns the jobs. These are experiment windows, not proposed branding or a complete VT terminal.</p>"
    intro += table(
        [
            "Native check",
            "Drag + copy",
            "All Unicode",
            "Page round trip",
            "Find twice",
            "Draft + shell",
            "Peer unchanged",
        ],
        [
            [
                title,
                counted(n, lambda r: r["pointer_copy"]),
                counted(
                    n,
                    lambda r: all(
                        r[k] for k in ("all_copy", "wide", "combining", "precomposed")
                    ),
                ),
                counted(n, lambda r: r["Page_Up"] and r["Page_Down"]),
                counted(
                    n, lambda r: r.get("find") == ["Match · line 22", "Match · line 21"]
                ),
                counted(n, native),
                counted(n, lambda r: r["peer_px"] == 0),
            ]
            for n, title in NAMES.items()
        ],
    )
    intro += "<p>Drag on Trail 16, copy into an independent GTK reader, then select the ten visible lines. Compare 界, café and the decomposed e + ◌́ without normalization. Page up and back, find “ridge” twice, press Escape and inspect the original draft. Replace it with a known command and require its result from Bash. Clipboard correctness does not prove grapheme widths, reflow or bidirectional shaping.</p>"

    access = table(
        [
            "Client",
            "Editor + output",
            "EditableText",
            "Range now",
            "At 300 ms",
            "Orca + sink",
            "IME → shell → AT",
        ],
        [
            [
                title,
                *[
                    fraction(check(r) for r in trace(n))
                    for check in (
                        lambda r: (
                            r["input_text"] and r["editor_focused"] and r["output_text"]
                        ),
                        lambda r: r["editor_editable"],
                        lambda r: any(v["verified"] for v in r["ranges"]),
                        lambda r: r["transcript_range"],
                        lambda r: r["orca"] and r["dispatch"],
                        lambda r: all(
                            r[k]
                            for k in (
                                "engine",
                                "popup",
                                "commit",
                                "send",
                                "result",
                                "result_at",
                            )
                        ),
                    )
                ],
            ]
            for n, title in NAMES.items()
        ],
    )
    access += "<p>On a dedicated private X display Fcitx5 composes 好 while the other terminal updates. The GTK clipboard reader, submission event, Bash result and new accessibility text must agree. Orca separately reviews “willow”; both its log and Speech Dispatcher’s recording sink must contain the word. No companion editor is involved. This is not a listening test or whole-workspace screen reader certification.</p>"
    access += "<p>Ask AT-SPI to select “cedar” in the transcript. Read the range and text immediately, then check the offsets again at 300 ms. An affirmative method return is not evidence of a selected range. EditableText reports an interface, not the ability to type ordinary keys.</p>"
    access += "<h3>Where does 你 land?</h3><p>Start with “oak” in Shell and “peer” in Build. Type n i, wait for the candidate window, then choose 1. Type z in English to identify the final destination. Inspect both fields, not just the focused one. Distinct observed strings are shown.</p>"
    access += panels(
        "ownership",
        [
            (
                label,
                table(
                    ["Client", "Shell", "Build", "Candidate shown", "Expected pair"],
                    [
                        [
                            title,
                            joined(r[key]["source"] for r in trace(n)),
                            joined(r[key]["peer"] for r in trace(n)),
                            fraction(r[key]["popup"] for r in trace(n)),
                            fraction(
                                (r[key]["source"], r[key]["peer"]) == pair
                                for r in trace(n)
                            ),
                        ]
                        for n, title in NAMES.items()
                    ],
                )
                + f"<p>{explain}</p>",
            )
            for key, label, pair, explain in (
                (
                    "switch",
                    "Change pane",
                    ("oak", "peer1z"),
                    "Target policy: unconfirmed composition must never become another pane’s input. Qt retained raw letters in the original field. GPUI delivered the Han character to Build. egui discarded the uncommitted letters. These are different outcomes, not a universal platform policy.",
                ),
                (
                    "stay",
                    "Stay in Shell",
                    ("oak你z", "peer"),
                    "No focus change. This is the positive control for the candidate sequence; an inactive input method is not a successful block.",
                ),
                (
                    "cancel",
                    "Escape, then switch",
                    ("oak", "peer1z"),
                    "Explicit cancellation is a diagnostic, not a requirement for users to press Escape. End composition at the old target, fence delayed events and announce any preserved draft. Never submit a blur commit automatically.",
                ),
            )
        ],
    )

    bursts = [b for n in NAMES for r in samples(n) for b in r["bursts"]]
    updates = panels("route", [(title, motion(key)) for key, title in routes.items()])
    updates += f"""<p>Each rate has 288 prepared updates per client per seat: 48 positions × two sides × three orders. Observed distinct marker values, not frames displayed. The active bar and ten text rows change together. Type “oak” in the other editor during every burst. All {len(bursts)} bursts must reach their final marker; {sum(len(b["keys"]) for b in bursts)} edit events were timed. Peer intact requires no material transcript change and an exact copied draft.</p>
    <p>Edit p95 runs from XTest injection to the matching editor event received by the controller. Marker samples time the write through X readback, only for observed states. A coalescing client can look fast by skipping intermediate positions. Last measures the final write to its observed marker. CPU is median host process time across six bursts per run, including idle waits; PSS is median proportional host RAM after motion. Neither includes the separate guest, keeper, projector, compositor or graphics memory.</p>
    <p>Accelerated seat: {gpu[0]["renderer"]}. Requested 144 Hz; XRandR reported <strong>{gpu[0]["mode"]["hz"]} Hz</strong>. Software seat: {data["software"][0]["renderer"]} with two raster threads and software Vulkan requested. Qt Widgets can use CPU raster on either seat. No claims about scanout, integrated GPUs or battery.</p>"""
    updates += shot(
        "gpui-motion",
        "GPUI · one readback after alternating bursts. The counters are synthetic stress rows; the shell and guest processes remain live.",
    )

    guests = shot(
        "qt-profiles",
        "Qt Widgets · the personal page is previewing its note. The second profile is still editing a different note on the same origin.",
    )
    guests += table(
        [
            "Client",
            "Web key ms",
            "Gents key ms",
            "Crash ms",
            "Recover ms",
            "Extra settles",
            "Draft + pixels",
        ],
        [
            [
                title,
                timing(t for s in samples(n) for t in s["web_ms"]),
                timing(t for s in samples(n) for t in s["agent_ms"]),
                timing(s["crash_ms"] for s in samples(n)),
                timing(s["recovery_ms"] for s in samples(n)),
                sum(s["unsettled"] for s in samples(n)),
                counted(
                    n,
                    lambda r: r["draft_during_crash"] and r["guest_changes"] == [0, 0],
                ),
            ]
            for n, title in NAMES.items()
        ],
    )
    guests += f"""<p>Electron {samples("qt")[0]["electron"]} renders the real loopback pages and the Gents session component with a local transcript and sending disabled. Click coordinates travel through the candidate. Lowercase keys are routed to the focused guest; the page fields already hold DOM focus. Check independent a/b drafts, navigate preview and back, swap the second profile for Gents and enter “review”. This is cooperative image composition, not foreign-window embedding, guest accessibility, a model call or a general browser input stack.</p>
    <p>Force a Gents renderer crash; require another PID, unchanged browser state and stale-writer denial. Revoke, reject, grant, park both guests, reject again, recover with fresh processes, new leases and the original drafts. Inspect the untouched shell draft and both guest regions after motion. This parks the guests, not a whole production tab.</p>
    <p>Medians include orchestration and readback, including 25 ms key pacing for each guest key. Crash includes covering the old image. Recovery starts after parking. For static replacements require matching populated paints at the same size, then compare every RGB channel within four levels. Extra settles count additional capture rounds, never repeated input. An early accelerated egui run retained the prior profile during a swap. The final path covers it before replacement and publishes the new egui title with the image. Animated guests need a generation-specific ready signal, not two identical frames.</p>"""

    remote = table(
        ["Desktop", "Read ms", "Take + edit ms", "Rejoin ms", "Private draft"],
        [
            [
                title,
                *[
                    timing(r["mobile"][key] for r in samples(n, "gpu"))
                    for key in ("read_ms", "edit_ms", "rejoin_ms")
                ],
                fraction(r["mobile"]["draft"] for r in samples(n, "gpu")),
            ]
            for n, title in NAMES.items()
        ],
    )
    remote += "<p>Three handoffs per window on the accelerated seat. A separate 390 × 520 display uses TCP with 130 ± 20 ms delay in each direction. Open read-only, deny reader writes, grant input, type into the real shell and drop the reply to Return. Reconnect as reader. Require exactly one result, unchanged PTY identity and dimensions, no second-pane change and no desktop draft in the shared transcript. Medians include UI actions and protocol work, not just network delay. A fresh snapshot resolves this example, not arbitrary exactly-once execution.</p>"
    remote += shot(
        "egui-phone",
        "Second private display after the reply was lost. The local desktop draft is not a command sent to the phone.",
    )
    remote += (
        "<h3>Beyond Linux</h3><p>"
        + " · ".join(
            f'<a href="{j["html_url"]}">{j["name"]}: {j["conclusion"]}</a>'
            for j in data["hosted"]
        )
        + "</p><p>The same Rust viewport ran locally and on hosted macOS PTY and Windows ConPTY. The program checks terminal identity and size before and after resizing, then exercises both viewports, search wrap, a miss, Unicode fixtures, history anchoring and eviction. These jobs do not build the three GUI adapters. No physical mobile, mixed-DPI, weak iGPU or high-refresh hardware was available.</p>"
    )

    decision = bullets(
        [
            "Qt Widgets first for the integrated desktop. Use a thin C++ adapter and keep terminal semantics in Rust. Native controls supplied selection, input methods and assistive ranges. Require an explicit blur policy for retained preedit and prove packaging before committing.",
            "egui + AccessKit is the Rust-native alternative. Enable system clipboard explicitly, keep the existing pointer guard, and fix transcript range selection before relying on it. Measure software CPU with real animated layouts.",
            "GPUI remains viable for custom rendering. Its handwritten field needs a target-bound IME reset, accessible editing and final-frame pacing tests. A previous pointer-release fix does not solve text ownership.",
            "Keep one session protocol. Specialize only measured trouble spots. Test editor-grade selection through reflow, alternate screens, mixed scale, low-power GPUs and real mobile IMEs before choosing a product shell.",
        ]
    )
    decision += """<h3>What Qt costs</h3><p>Qt Widgets is not Qt Quick or WebEngine. This trial uses Qt 6.12.1 Widgets, eframe 0.38.1 with Glow, clipboard and AccessKit, and GPUI 0.3.0. The prototype uses pipes, not a production Rust/C++ ABI. A Qt release needs a versioned boundary, event-loop ownership, cancellation, runtime plugins, updates and signed installers. Desktop Qt need not dictate the phone toolkit.</p>
    <p><a href="https://doc.qt.io/qt-6/qtwidgets-index.html#licenses">Qt Widgets terms</a> include LGPLv3, GPLv2 and commercial routes. For an LGPL evaluation, inventory modules and plugins, prefer replaceable dynamic libraries, provide notices, licenses and corresponding library source or a valid offer, and verify replacement and installation rights on each channel. Check <a href="https://www.qt.io/development/open-source-lgpl-obligations">Qt’s guidance</a>, third-party terms and store restrictions. This is a distribution gate, not a measured price or legal approval.</p>
    <h3>What was controlled</h3><p>Three rotated client orders on each of two graphics seats plus three separate speech orders, running in parallel on one Linux host. Each client occupied every position once per seat. Shared machine load, short bursts, process memory sharing and sampling cadence can affect tails. No joint run with the screen reader and browser active. This page embeds the receipts and actual captures, not a live remote connection.</p>
    <p><a href="https://github.com/shahzadlone/gentrix/blob/main/research/desktop-trial.md#native-terminal-surface">Reproduction instructions</a> · <a href="https://github.com/shahzadlone/gentrix/tree/main/lab/desktop/engineering/surface">Drivers and source</a></p>"""
    chapters = {
        "surface": (
            "Terminal",
            "The same job in three windows",
            "Compare the actual controls before comparing their timing.",
            intro,
        ),
        "input": (
            "Input",
            "Switch panes halfway through a word",
            "A working input method can still type into the wrong pane.",
            access,
        ),
        "motion": (
            "Motion",
            "How much output reached the window?",
            "Count intermediate states alongside latency. A marker is not a monitor refresh.",
            updates,
        ),
        "guests": (
            "Guests",
            "Two browsers, then Gents",
            "Test the page, the process and the untouched neighbor.",
            guests,
        ),
        "remote": (
            "Remote",
            "The reply never came back",
            "Keep the local draft private and inspect the shell before sending anything again.",
            remote,
        ),
        "decision": (
            "Decision",
            "Lead with Qt, keep the runtime independent",
            "The immediate choice is what to build next, not what to ship forever.",
            decision,
        ),
    }
    return page(
        document,
        "One terminal, three windows",
        "Terminal surfaces",
        "Qt Widgets, egui and GPUI use the same Rust session owner. Follow an unfinished word, a crashed guest and a lost mobile reply.",
        chapters,
        data,
        [
            ("3", "Native clients"),
            ("18", "Workspace runs"),
            (f"{48 * len(bursts):,}", "Updates offered"),
            ("9", "Speech runs"),
        ],
        shot(
            "qt-workspace",
            "Qt Widgets · a local shell, a second PTY, one browser profile and the restored Gents session.",
        ),
    )
