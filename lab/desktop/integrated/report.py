"""Render the integrated workspace study, including the original observations."""

import json
from html import escape
from pathlib import Path
from statistics import median

from .collect import CLIENTS, STEPS, verify

HERE = Path(__file__).resolve().parent
NAMES = {"qt": "Qt Quick", "electron": "Electron", "rune": "Rune + CEF"}
CHAPTERS = {
    "tour-view": "Workspace tour",
    "continuity": "Recovery",
    "motion": "Drag & input",
    "resources": "Memory & motion",
    "access": "Accessibility",
    "next-build": "Decision",
}
DISPLAYS = {"gpu": "GPU · XWayland", "xvfb": "X11 · Xvfb"}
SCENES = [
    ("Edit", "Vim owns the first terminal. Both browser profiles start with empty notes."),
    ("Agent", "Inbox selects a real Codex CLI. “compare routes” stays in the composer, never submitted."),
    ("Resize", "Return to Nested. Two different browser drafts, one unsaved Vim edit and a 670 / 430 split."),
    ("Park", "Both pages disappear. The driver writes “parked” to Vim while the UI is hidden."),
    ("Recover", "Same documents, notes and split. The hidden edit appears in the first line of Vim."),
    (
        "Replace",
        "New desktop, same running Vim and Codex. Page storage returns, but the fields and split reset.",
    ),
]


def chapter(key, title, deck, body):
    count = list(CHAPTERS).index(key) + 1
    return f'<section id="{key}"><div class="count">0{count} &nbsp; / &nbsp; {CHAPTERS[key]}</div><h2>{title}</h2><p class="deck">{deck}</p>{body}</section>'


def scene_viewer(figure):
    def buttons():
        return "".join(f'<button data-client="{key}">{title}</button>' for key, title in NAMES.items())

    stages = "".join(
        f'<button data-phase="{escape(caption)}"><span>0{i}</span>{title}</button>'
        for i, (title, caption) in enumerate(SCENES, 1)
    )
    frames = []
    for name, title in NAMES.items():
        for i, step in enumerate(STEPS):
            shot = figure(f"integrated/results/{name}-{step}.webp", f"{title} · {SCENES[i][1]}")
            frames.append(f'<div data-shot="{name}-{i}"{" hidden" if frames else ""}>{shot}</div>')
    return f"""<div class="storyboard">
    <div class="line"><div class="choices" role="group" aria-label="Desktop client">{buttons()}</div><button id="tour" class="primary">Play tour</button></div>
    <div id="shots">{"".join(frames)}</div>
    <div class="choices stages" role="group" aria-label="Workspace step">{stages}</div>
    <div class="line"><span id="story" aria-live="polite"></span><div class="moves"><button id="prior">Back</button><button id="next">Next →</button></div></div></div>"""


def panels(key, build):
    picks, blocks = [], []
    for backend, name in DISPLAYS.items():
        selected = backend == "gpu"
        panel = f"{key}-{backend}"
        picks.append(
            f'<button aria-controls="{panel}" aria-pressed="{str(selected).lower()}" data-display="{backend}">{name}</button>'
        )
        blocks.append(f'<div id="{panel}"{"" if selected else " hidden"}>{build(backend)}</div>')
    return (
        f'<div class="line"><div class="toggle" role="group" aria-label="{CHAPTERS[key]} display">{"".join(picks)}</div><span class="caption">Three rounds per client</span></div>'
        + "".join(blocks)
    )


def trajectories(rows):
    tracks = {}
    for backend in DISPLAYS:
        tracks[backend] = []
        for row in rows:
            if row["backend"] != backend:
                continue
            record = row.copy()
            drag = record.pop("drag")
            record["sweeps"] = [dict(drag, start=550, targets=list(range(555, 671, 5)))]
            tracks[backend].append(record)
    return tracks


def prototypes(document, table, figure, bullets, caution, replay, commands):
    rows = json.loads((HERE / "results/results.json").read_text())
    verify(rows)
    assert all(r["profile_return"] == ["work", "review"] for r in rows)
    groups = {
        (display, name): [r for r in rows if r["backend"] == display and r["client"] == name]
        for display in DISPLAYS
        for name in CLIENTS
    }

    def summary(backend, columns, cells):
        return table(
            ["Client", *columns],
            [[NAMES[name], *cells(groups[backend, name])] for name in CLIENTS],
            numeric=True,
        )

    def starts(b):
        def values(group):
            times = [r["headers_ms"] for r in group]
            return [
                round(median(times)),
                f"{min(times):.0f}–{max(times):.0f}",
                median(r["recover_ms"] for r in group),
                round(median(r["reopen_ms"] for r in group)),
            ]

        return summary(b, ["Launch · ms", "Launch range", "Recover · ms", "Replace · ms"], values)

    def drag_table(b):
        def drag(group):
            samples = [w for r in group for _, w in r["drag"]["samples"]]
            return [
                " / ".join(str(r["drag"]["distinct"]) for r in group),
                f"{samples.count(None)} of {len(samples)}",
                median(r["drag"]["settle_ms"] for r in group),
            ]

        def typing(group):
            return [f"{median(v for r in group for v in r[k]):.2f}" for k in ("echo_ms", "pixels_ms")]

        return (
            summary(b, ["Positions · R1 / R2 / R3", "Unclear samples", "Settle · ms"], drag)
            + "<h3>Six keys in Vim</h3>"
            + summary(b, ["To parsed grid · ms", "To changed pixels · ms"], typing)
        )

    def memory(b):
        def footprint(group):
            return [
                *(
                    round(median(r[key]["pss_mib"] for r in group))
                    for key in ("live", "busy", "parked", "runtime")
                ),
                int(median(r["busy"]["processes"] for r in group)),
            ]

        def cpu(group):
            def series(key):
                return " / ".join(
                    f"{r[key]['cpu_pct']:.0f}" + ("*" if r[key]["processes_changed"] else "") for r in group
                )

            return [series("matrix"), series("off"), median(r["matrix"]["changed"] for r in group)]

        return (
            summary(b, ["Open", "After drag", "Parked", "Owner¹", "UI processes"], footprint)
            + "<h3>Matrix · CPU % of one core</h3>"
            + summary(b, ["On · R1 / R2 / R3", "Off · R1 / R2 / R3", "Changes / 24"], cpu)
        )

    def access(b):
        def found(group):
            tree = group[0]["accessibility"]
            return [
                tree["nodes"],
                f"{len(tree['fields'])} / 2",
                "Found" if tree["editor"] else "Not found",
                f"{sum(r['composed'] for r in groups['xvfb', group[0]['client']])} / 3",
            ]

        return summary(b, ["Nodes", "Draft labels", "Vim text", "é · Xvfb only"], found)

    parts = [
        chapter(
            "tour-view",
            "Hold the step. Switch the client.",
            "Choose a desktop above the image and a step below it. These are native window captures, not mockups. Select an image to enlarge it.",
            scene_viewer(figure)
            + """<p>Each run starts two interactive shells under a Rust owner. Vim edits a small route planner. A second shell runs Codex with a temporary home and local-only provider settings. No prompt is sent. Work and Review are real local pages on one origin with independent browser storage.</p>
        <p>We built the surrounding interface three times: Quick and WebEngine in Qt, sandboxed WebContentsViews in Electron, and native Rune with a separate CEF process streaming pixels. Only the two guest documents, PTY workload and driver are shared. The maps follow the split and active terminal. The sidebar’s two entries are independent sessions, not a claim of agent delegation.</p>""",
        ),
        chapter(
            "continuity",
            "A parked page is not a saved page.",
            "All 18 journeys recovered both live notes. After a clean desktop replacement, all 36 new pages found their own storage marker. None recovered the unsaved field.",
            table(
                ["State", "Recover parked tab", "Replace desktop"],
                [
                    ("Shell, Vim & Codex", "Same running processes", "Same running processes"),
                    ("Vim buffer & Codex draft", "Both retained", "Both retained"),
                    ("Page identity & inputs", "Same documents and drafts", "New documents, empty fields"),
                    ("Profile markers", "Isolated by role", "Same role on both pages"),
                    ("Split", "670 / 430 px", "550 / 550 px"),
                ],
            )
            + """<p><strong>Design consequence:</strong> keep the browser owner alive when continuity matters. Persist layout separately. Warn before discarding a live page; never promise to recover arbitrary forms from history, and do not silently record sensitive fields.</p><h3>How quickly could we see both pages?</h3>"""
            + panels("continuity", starts)
            + """<p class="caption">Medians in milliseconds. Launch and replacement start immediately before spawning the UI, with both PTYs already running, and end after its ready signal and both colored page headers. Recover measures a click to the restored header boundary. This is not system cold boot, full paint or time to interactive.</p>""",
        ),
        chapter(
            "motion",
            "Watch the divider, not just the stopwatch.",
            "Every client ended at the right width. Electron kept the cleanest boundary across both displays. Rune combined moves to wait for matching browser frames. Qt often showed an incomplete boundary in motion.",
            panels("motion", drag_table)
            + replay.replace("730 px", "670 px")
            + """<p>We pressed the actual divider and issued 24 pointer moves over about 400 ms. Positions count distinct visible 5 px steps before release. A sample is unclear if the guest colors or their join cannot be identified along one header line. A lost sample is not proof of an entirely blank pane. Settle is the median wait after release for the final visible join.</p>"""
            + figure(
                "integrated/qt-gap.webp",
                "Extra Qt Quick run · 10 black pixels between the page headers at pointer x = 805. Enlarge to inspect. Not included in the timing data.",
            )
            + """<p>For the separate diagnostic frame above, the Work page still reports 555 px and Review 545 px as their positions change. The exposed strip explains one failure mode, not necessarily every unclear sample. Test retaining the last complete pair during a resize before ruling out Qt.</p>
        <p class="caption">Input: 18 sequential XTEST keystrokes per client and display. Median to a changed Rust grid as decoded by the relay, and to the first changed terminal crop, respectively. The latter includes framebuffer reads, cursor changes and 5 ms polling. Not physical key-to-photon latency. We checked each resulting Vim prefix, then exited without saving and ran a real shell command.</p>""",
        ),
        chapter(
            "resources",
            "Parking preserves work, not memory.",
            "The parked windows stayed close to their pre-park footprint. Qt used the least client memory after the GPU drag; Electron used the least on Xvfb. Rune opened quickly but grew as the session progressed.",
            panels("resources", memory)
            + """<p>Memory is median proportional set size (MiB) over the client and visible descendants via Linux smaps, not summed RSS. Open is shortly after the header check. After drag and Parked are adjacent snapshots. Process count is after drag. ¹ The separate owner includes both shells, Vim, Codex and descendants at opening; do not add it twice. No driver, compositor, reparented service or separate VRAM budget is included.</p>
        <p>Matrix was sampled over two one-second windows, on then off. All clients changed the animated strip 12 times in 24 intervals when on, never when off. CPU is the change in user + system ticks of processes present at both ends. An asterisk marks changing membership. Rune went from 11 to 17 visible processes in the GPU runs. Startup work overlaps these short samples: do not read the spikes as savings from animation or as battery estimates.</p>""",
        ),
        chapter(
            "access",
            "Text you can see is not always text you can reach.",
            "Both Chromium integration paths in Qt and Electron exposed the browser field labels and Vim content in this probe. No application nodes were visible from the tested Rune bridge.",
            panels("access", access)
            + """<p>Round one on each display used a private AT-SPI registry and a focus listener. We inspected names and text, not just node counts. Renderer accessibility was explicitly requested in Qt and Electron. A tree does not prove announcement order, selection, caret tracking or usability with Orca.</p><p>On Xvfb only, a US international dead acute followed by e produced é in the Work field. That is progress for the Rune key bridge, not a language-input qualification. Full preedit, candidate placement and cancellation still need a real IME.</p>""",
        ),
        chapter(
            "next-build",
            "Use Electron as the working reference.",
            "Keep the multiplexer in Rust. Use Electron to establish the expected browser interaction, then decide whether a revised Qt resize path earns the native slot. Keep Rune in contention only with an accessible browser bridge.",
            bullets(
                [
                    "Electron · consistent drag samples and reachable browser fields. Investigate its slower GPU terminal repaint, Chromium updates and renderer isolation before adopting it.",
                    "Qt Quick · low GPU footprint and quick input. Retain complete frames during motion, retest with both pages editing, then check packaging, licensing and update cadence.",
                    "Rune + CEF · fast median opening and responsive GPU repaint. Expose page semantics and keyboard focus to assistive tools, investigate process growth, and recheck composition and presentation under load.",
                    "Shared runtime · distinguish the lifetime of a PTY, a browser document and a layout. Add durable layout recovery and a single-writer handoff test across independently connected clients.",
                ]
            )
            + caution(
                "One Linux workstation, three repetitions per display, fixed 1344 × 900 window and 100% scale. Rotating order, no cold-cache reset or controlled background load. Do not extrapolate small timing differences.",
                "No physical mixed-DPI move, native Wayland client, IME candidate window, screen-reader session, power loss, disconnect during edits, Windows or macOS result. This is an engineering prototype, not a shipping desktop.",
                "A foreground-group and shell identity check covers a controlled client replacement, not runtime loss. No inference, networking benchmark, styled-cell fidelity test, arbitrary web browsing or credential recovery was attempted.",
            )
            + """<details><summary>Environment, reproduction &amp; diagnostics</summary><p>Linux 7.3.8-1-cachyos · Ryzen 7 5800X · Radeon RX 6800 XT · Mesa 26.3.1 · Rust 1.100 · libghostty-vt 1.1.0 · Vim 9.2 · Codex CLI 0.174.0. Qt 6.12.1 / WebEngine 6.140.0, Electron 44.11.2, Rune b6c9b4d / CEF 156.0.35. Isolated D-Bus, per-journey homes. Hardware display: headless Weston GL + XWayland with accelerated GLX. Control: Xvfb with software rendering requested. Rune uses mailbox presentation, a bounded BGRA stream and no direct texture sharing.</p>
        <p>Electron logged a GLib context assertion on exit and vsync warnings. Qt WebEngine logged transient GPU context failures on software display. These were not treated as clean diagnostics even where exit codes, drafts and controls passed. An earlier Rune development run failed the sidebar motion check. All retained complete rounds passed it.</p>
        <p>Follow research/desktop-trial.md → Integrated workspace in Gentrix for the builds, isolated display and checks. Run the clients only in a disposable account. Use a fresh directory per invocation:</p>
        <pre>""" + escape(commands) + """</pre></details>
        <div class="evidence"><button class="ghost" data-download="motion">Every journey · JSON ↓</button></div>""",
        ),
    ]
    return document(
        "Workspace trials",
        "Three clients",
        "One Rust runtime. Two live browser panes. Real Vim and Codex sessions. We switched agents, dragged a split and replaced the desktop to see what came back.",
        parts,
        CHAPTERS,
        {"names": NAMES, "motion": trajectories(rows)},
        [
            ("18 runs", "Complete journeys"),
            ("108 keys", "Timed in Vim"),
            ("36 / 36", "Notes after parking"),
            ("0 / 36", "Notes after replacement"),
        ],
        figure(
            "integrated/results/electron-recovered.webp",
            "Electron · both notes after recovery. Select to enlarge.",
        ),
        css=(HERE / "viewer.css").read_text(),
        script=(HERE / "viewer.js").read_text(),
    )
