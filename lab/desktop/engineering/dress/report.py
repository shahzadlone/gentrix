"""Offline workspace comparison with the capture, transport and platform evidence separated."""

from html import escape
from pathlib import Path
from statistics import median
from ..report import cards, page, panels, p95, read
from .phone import report as phone
from .scale import report as scale
from .shipping import report as shipping

HERE = Path(__file__).resolve().parent
NAMES = {"qt": "Qt Widgets", "egui": "egui + AccessKit", "gpui": "GPUI"}
ROUTES = {"gpu": "Accelerated seat", "software": "Software seat"}
IMAGES = "engineering/dress/images/"


def tour(figure):
    shots = []
    variants = {
        "qt": "Qt scales a captured widget subtree. It is legible enough to expose private content.",
        "egui": "egui keeps the guest textures but represents terminal lines as bars. The guests can still reveal content.",
        "gpui": "GPUI shows a four-pane outline. No text or guest snapshot is needed during the flight.",
    }
    for key, title in NAMES.items():
        for name, label in [
            (
                "workspace",
                "A real Bash draft beside the build shell. Browser and Gents are separate, live guest images. The mint dots are the cursor trail.",
            ),
            (
                "left",
                "Hold the Shell header. The left half and the two cells in the tab preview change together.",
            ),
            (
                "right",
                "Cross the center band. A right-hand drop preview replaces the left one. This tests targeting, not a committed rearrangement.",
            ),
            *((f"park-{i}", variants[key]) for i in range(1, 10)),
            (
                "park-10",
                "The tab is out of view. Guest renderers have been released. Each shell still produces output.",
            ),
            (
                "return",
                "The same draft returns above two recreated guests. Look for continued-42 in both shells, trail in the browser and review in Gents.",
            ),
        ]:
            body = figure(f"{IMAGES}{key}-{name}.webp", f"{title} · {label}")
            shots.append(body.replace("<figure>", "<figure hidden>") if shots else body)
    clients = "".join(f"<button data-client>{name}</button>" for name in NAMES.values())
    jumps = "".join(
        f'<button data-scene="{index}">{name}</button>'
        for index, name in [
            (0, "Workspace"),
            (1, "Left"),
            (2, "Right"),
            (8, "In flight"),
            (12, "Parked"),
            (13, "Recovered"),
        ]
    )
    return f"""<div data-room><div class="switch">{clients}<button data-together aria-pressed="false">Side by side</button></div><div class="shots">{"".join(shots)}</div>
    <div class="switch">{jumps}</div><div class="reel"><button data-run>Play the sequence</button><input type="range" min="0" max="13" value="0" aria-label="Workspace capture"><output>Workspace</output></div></div>
    <p class="caption">Switch windows without losing your place, or play all three together. Enlarge any frame. These are lossless window captures from the first accelerated run, slowed down for comparison. The last jump shows the recovered result, not an invented reverse film. The green instrument squares identify paints.</p>"""


def timings(data, table, route):
    output = []
    costs = []
    for key, name in NAMES.items():
        runs = [entry["rows"][key] for entry in data[route]]

        def middle(field):
            return median(r[field] for r in runs)

        def pair(values):
            return f"{median(values):.2f} / {p95(values):.2f}"

        motion = []
        cpu = []
        for mode in ("ambient", "drag", "park"):
            periods = [r["samples"][mode] for r in runs]
            motion.append(pair([t for p in periods for t in p["ms"]]))
            cpu.append(median(p["cpu_ms"] for p in periods))
        output.append([name, *motion, f"{middle('return_ms'):.0f}"])
        costs.append(
            [
                name,
                *cpu,
                f"{median(r['memory']['pss_mib'] for r in runs):.1f}",
                f"{middle('pty_ms'):.1f}",
                pair([x for r in runs for x in r["guest_ms"]]),
            ]
        )
    return (
        "<h3>Controller to window pixels · median / p95, ms</h3>"
        + table(
            ["Client", "Rain + trail", "Dock preview", "Park cycle", "Recovery¹"],
            output,
        )
        + "<h3>What the client spent</h3>"
        + table(
            [
                "Client",
                "Rain CPU",
                "Dock CPU",
                "Park CPU",
                "PSS MiB",
                "PTY²",
                "Guest key³",
            ],
            costs,
        )
        + f'<p class="caption">{escape(data[route][0]["renderer"])}</p>'
    )


def native(data, table):
    rows, controls = [], []
    for r in sorted(data["hosted"], key=lambda r: (r["system"], r["client"])):
        os_name = {
            "macos-15-intel": "Mac 15 · Intel",
            "macos-15": "Mac 15 · Arm",
            "windows-2025": "Windows 2025",
        }[r["seat"]]
        result = "Matched" if r["phase"] == "pass" else f"Stopped: {r['phase']}"
        if r["phase"] == "no runner":
            result = "No runner"
        access = r.get("access", {})
        if r.get("font") == "Menlo":
            os_name += " · Menlo"
        cohort = rows if r.get("witness") == "disjoint" else controls
        cohort.append(
            [
                os_name,
                NAMES[r["client"]],
                result,
                r.get("scrolled", "—"),
                r.get("restored", "—"),
                r.get("peer", "—"),
                access.get("fields", "—"),
                r.get("overlap_mae", "—"),
            ]
        )
    links = " · ".join(
        f'<a href="https://github.com/shahzadlone/gentrix/actions/runs/{run}">{run}</a>'
        for run in dict.fromkeys(r["run"] for r in data["hosted"])
    )
    columns = [
        "VM",
        "Client",
        "Window",
        "History Δ",
        "Return Δ",
        "Peer Δ",
        "Edit roles",
        "Overlap error",
    ]
    return (
        "<h3>Disjoint frame markers</h3>"
        + table(columns, rows)
        + (
            "<details><summary>Earlier runs · loading, runner capacity and frame detection</summary>"
            + table(columns, controls)
            + "<p>The original GPUI trials on both Mac architectures reported zero changed transcript pixels. The old marker advanced by only eight red levels while sampling allowed up to thirteen levels of error. An earlier frame could satisfy the next check. The revised detector keeps the same text, crop and error thresholds, but separates all markers by at least 48 levels. No runner means the provider cancelled the request before assigning a machine, not a failed test.</p></details>"
            if controls
            else ""
        )
        + """<p>The native selectable clients, not Linux screenshots of their chrome. Fit each window to 896 × 600; keep the first transcript and editor, part of the second and the top of the guest. A Rust viewport projects 20 lines to the tail, pages back and returns. Capture a new color token each time. Compare the transcript crop: more than 100 changed pixels going back, fewer than 20 returning and fewer than 20 changed on the peer. Then replace a 560 × 448 raster three times (A → B → A), checking the visible top 180 rows and the unchanged terminal. A hosted pass covers that crop and clean exit, not a working browser, PTY, IME or Source shell on that OS.</p>
        <h3>Mac: distinguish a cancelled seat from a missing transcript</h3>
        <p>The original Arm Qt and egui windows changed 4,881 and 5,105 transcript pixels respectively, then restored the exact crop. The stricter full-matrix Arm reruns did not acquire runners. Their earlier positives are useful, but not strict requalifications. GPUI’s Intel window did receive the distinct markers, yet its text crop never changed and the accessibility observer saw no editor roles. Overlapping markers cannot fully explain this result. This blocks this adapter, not every GPUI app on macOS.</p>
        <p><strong>Font control.</strong> A separate job acquired both Intel and Apple Silicon runners. We requested Menlo in place of Noto Sans Mono CJK SC in the GPUI transcript only. Neither Mac had a single pixel at luminance ≥96 in any of the three transcript captures. Both reported zero accessible edit roles. Changing the requested font did not bring the transcript back. Next compare GPUI’s shaped glyph bounds with an on-screen reference and inspect the native backing surface. Do not relax the pixel threshold to turn a blank editor into a pass.</p>
        <h3>Readback is not the same as visibility</h3>
        <p>Windows used PrintWindow and independently sampled the overlapping visible area. The last overlap error is the maximum per-channel mean absolute difference. Qt and the repaired egui control agreed; GPUI’s redraw passed but its visible overlap differed. Do not certify the GPUI desktop from that offscreen read. macOS used a window capture. UI Automation and AX counted edit roles, not speech or typing; a transcript can itself count as an edit field.</p>
        <p><strong>Windows egui needed a packaging control.</strong> The first launch never reached a witnessed frame. A diagnostic run exited 0xC0000139 (missing entry point). Refreshing the package database and preferring Mesa’s UCRT library directory for the child process passed. Those changes were paired: no single library was isolated. This is software OpenGL, not a Windows GPU result. The fallback font lookup also reported a warning; a page change is not proof of CJK glyph coverage.</p>
        <p>Qt 6.8.3 release on the VMs; Rust client debug builds without debug symbols. No relative speed or size claims across those profiles. Source and public checks: """
        + links
        + ".</p>"
    )


def dress(document, table, figure, bullets):
    data = read("dress")
    for area in ("phone", "scale", "shipping"):
        data[area] = read("dress/" + area)
    runs = [r for route in ROUTES for s in data[route] for r in s["rows"].values()]
    observed = sum(len(m["ms"]) for r in runs for m in r["samples"].values())
    physical = data["hardware"]
    decision = (
        cards(
            [
                (
                    "Next desktop build",
                    "Qt Widgets",
                    "Lowest observed tail for all three motion paths on both Linux seats. Native text and small UI updates strengthen the case.",
                    False,
                ),
                (
                    "All-Rust alternative",
                    "egui + AccessKit",
                    "Smallest first download. Less client CPU for some accelerated effects. Budget for software fallback and backend packaging.",
                    False,
                ),
                (
                    "Interaction reference",
                    "GPUI",
                    "Keep its privacy-safe flight and the Rust interaction model. Resolve composition ownership and Windows presentation before promotion.",
                    True,
                ),
            ]
        )
        + """<p><strong>Build one Rust multiplexer, not three apps.</strong> Keep the PTY, parser, authority and session lifetime outside the window. Start with ordinary desktop controls. Replace the terminal plane where cell fidelity needs it. Keep the browser optional at runtime. This recommendation is for the next engineering build, not a production toolkit lock.</p>
    <p>For a user working from a phone, the largest risk here is not a slow animation. It is entering text into a session they cannot see. Require a current surface, a visible destination, a current writer and a fresh input gesture together. See <a href="#scale">monitor withdrawal</a> and <a href="#phone">the missed tap</a>.</p>"""
    )
    visuals = (
        tour(figure)
        + """<h3>What is actually interactive?</h3><p>Qt paints native widgets and a cached subtree, egui builds an immediate-mode interface, GPUI uses retained fields and scene elements. The sidebar, names, Files and Changes are visual fixtures. Two native terminal controls, guest input, drag, Escape and F8 receive real events. The tab map follows a two-column preview in this fixed 2 × 2 layout. The test stops at the drop event, without committing a layout change. Rain is confined to the rail; the pointer effect follows supplied coordinates, not a full pointer-history filter.</p>"""
    )
    checks = []
    for key, name in NAMES.items():
        group = [s["rows"][key] for route in ROUTES for s in data[route]]
        checks.append(
            [
                name,
                sum(r["copy"] and all(r["unicode"]) for r in group),
                min(r["rain_px"] for r in group),
                min(r["trail_px"] for r in group),
                min(r["map_delta"] for r in group),
                max(r["peer_delta"] for r in group),
            ]
        )
    visuals += (
        table(["Client", "Copies / 6", "Rain Δ", "Trail Δ", "Map Δ", "Peer Δ"], checks)
        + """<p>Minimum changed pixels across runs, except maximum for the untouched peer. Luminance threshold 3 for subtle rain, 20 for other regions. Counts detect a change, not beauty. The entire rail had to stay fixed in reduced motion, and F8 had to jump directly to each endpoint. Pressing Escape while dragging exposed a second drop on Qt mouse-up; the handle now cancels before the release. No post-cancel drop was accepted.</p>"""
    )
    speed = (
        panels(
            "seat",
            [(label, timings(data, table, route)) for route, label in ROUTES.items()],
        )
        + """<p>Three rotated launches per client per seat. Per mode, pool 120 observations (40 per launch). Alternate dock sides, and run two complete park/recover cycles. Send a new state only after finding its witness. This measures controller pipe → Rust motion state → client paint → X readback, not displayed FPS, scanout, or queued throughput. The different flight designs do not paint the same amount of content.</p>
    <p>CPU is the median client process time in ms per 40 updates, summed across threads, with 10 ms accounting granularity. PSS is the median after the sequence. Both exclude the keeper, provider, driver harness and compositor. Qt may rasterize on CPU even on the accelerated seat. The GPU and software cohorts ran on the same machine; small differences are not rankings.</p>"""
        + bullets(
            [
                "¹ Recovery is the median in ms from requesting return through recreated guest processes, restored drafts, both visible images and both refreshed transcripts. Includes the stepped animation and driver waits. It is not the lifetime of a parked tab.",
                "² PTY is median ms after the native submit event until the shell reply is parsed and its new viewport marker is visible. This includes fixture polling. Three samples per cell.",
                "³ Guest key is median / p95 ms over 33 keys per cell. Includes the XTest helper’s deliberate 25 ms interval, event routing, a page edit, transfer and a full image comparison. Not human typing latency.",
                "A pilot lost an accelerated egui update: the previous witness persisted for three seconds. Successive tokens now differ by at least 12 levels with ±3 tolerance. The older token still stalled during a grab. The measured egui client also schedules 8 ms repaint requests for 50 ms after activity. The 400 ms post-activity CPU samples in JSON include that tail. Zero ticks is not zero energy.",
            ]
        )
    )
    boundary = (
        """<h3>The control protocol</h3><p>Rust owns two Bash PTYs and libghostty-vt. A separate Rust viewport sends ten rows of text, not escape sequences. Each toolkit owns selection, input and clipboard interaction. A second Rust controller holds the park target, reversible progress and magnetic dead band. The same byte protocol reaches the C++ and Rust clients. Python drives the experiment; this is neither an in-process Rust/Qt ABI nor an end-user daemon.</p>"""
        + bullets(
            [
                "Enter a real alternate screen, restore it, overwrite a progress line, resize from 64 to 40 columns and back. Copy a wide character, café and a decomposed accent from the native transcript into a separate GTK reader. Submit only the expected fixture command. Leave draft unsent.",
                "Two live 560 × 448 Electron guest rasters: a local browser fixture and the Gents session component with model submission disabled. Hit each field via native coordinates. Type trail and review. Compare all RGB channels within four levels. Reject a revoked key. This uses CPU-visible image transfers, not foreign-window parenting or zero-copy composition.",
                "Grab the left header. Retain the chosen side within 24 px either side of center. Reverse a park at 40% before committing, then park both real PTYs and release the guests. Verify background output while parked and reject keyboard input. Recreate both renderers, deny stale leases and old writers, and compare the recovered drafts. A real product must revoke input before starting even the reversible preview.",
            ]
        )
        + """<h3>What plain text throws away</h3><p>A separate control uses the same desktop builds but temporarily replaces the lower-left image slot with a cell renderer. Read a real, post-resize PTY journal into a new 56 × 20 libghostty-vt grid. Compare 8 KiB chunks with byte-at-a-time parsing. Take actual grid colors, bold and underline attributes and graphemes into Pango/Cairo; paint backgrounds before wide characters. Check the purple alternate screen, restored diff colors, progress bar and unchanged peer. No second terminal parser was written.</p>"""
    )
    boundary += panels(
        "color",
        [
            (
                name,
                figure(
                    IMAGES + key + "-restored.webp",
                    name
                    + " · actual 560 × 448 restored color plane, cropped from the accelerated window.",
                ),
            )
            for key, name in NAMES.items()
        ],
    )
    boundary += table(
        ["Window", "GPU alt / return", "Software alt / return"],
        [
            [
                name,
                *[
                    " / ".join(
                        str(data["colors"][route][key][step]["worst"])
                        for step in ("alternate", "restored")
                    )
                    for route in ("color-gpu", "color-software")
                ],
            ]
            for key, name in NAMES.items()
        ],
    )
    boundary += """<p>Maximum RGB error versus the CPU reference. Zero means exact pixel transport, not validation of every glyph or VT feature. The color path deliberately lacks native selection and accessibility. Next combine one canonical cell/cluster model with a visual renderer and a semantic text adapter. Do not ship two independent parsers or convert a terminal into an inaccessible picture.</p>"""
    hz = median(r["hz"] for r in physical["intervals"])
    equipment = (
        f"""<h3>What was actually connected</h3><p>One RX 6800 XT. The active 1920 × 1080 HDMI output measured <strong>{hz:.2f} Hz</strong> from eight intervals of read-only DRM sequence timestamps. No desktop pixels were read or modes changed. The private XWayland output separately reported <strong>{data["gpu"][0]["mode"]["hz"]} Hz</strong> despite a 144 Hz request. The hardware check does not show a Gentrix frame on that monitor. {physical["system_batteries"]} system batteries; the HID peripheral was excluded.</p>"""
        + table(
            [
                "Missing physical evidence",
                "Replay before release",
                "What blocks promotion",
            ],
            [
                [
                    "120/144 Hz + mixed density",
                    "Run a real split and drag an IME candidate across monitors, then unplug the occupied output. Use presentation feedback and camera ground truth.",
                    "Hidden edits, wrong pointer units, stale frames or no safe visible recovery.",
                ],
                [
                    "Intel or AMD integrated graphics",
                    "Repeat on battery and mains, driver reset, low memory and GPU disabled. Record frame distributions and input while browsing.",
                    "A blank surface, unavailable fallback or input starvation. Software rendering is not an iGPU.",
                ],
                [
                    "Battery",
                    "Fix panel brightness, thermal state, network and workload. Rotate three runs each: idle, typing, animated, reduced motion, guests parked. Subtract matched idle; record Wh and thermal drift.",
                    "No energy ranking without discharge measurements. Shared GPU watts and CPU time are not laptop battery life.",
                ],
                [
                    "iOS and Android keyboards",
                    "Use actual predictive IMEs, quick swipe then tap, dictation, landscape, app switch, screen lock and carrier changes to a distant machine.",
                    "Wrong destination, lost draft, hidden actions, duplicate send or takeover without consent.",
                ],
            ],
        )
        + """<h3>Decision before production</h3><p>Keep the smallest proven boundary. If it is only a guest, driver package or IME adapter that fails, replace that part first. Qualify relinking, toolkit plugins, notices, signed packages, installer rollback and OS text services separately. No physical-device pass or comprehensive license clearance is implied.</p><p><a href="https://github.com/shahzadlone/gentrix/blob/main/research/desktop-trial.md#workspace-rehearsal">Reproduction commands</a> · <a href="https://github.com/shahzadlone/gentrix/tree/main/lab/desktop/engineering/dress">Source and receipts</a>. The top bar exports all readings, including unsuccessful trials. All figures and comparison controls work offline.</p>"""
    )
    sections = {
        "decision": (
            "Direction",
            "A native shell over a Rust owner",
            "The most consequential failure was a window that still took input after it disappeared.",
            decision,
        ),
        "studio": (
            "Compare windows",
            "One workspace, three renderers",
            "Choose In flight, then switch clients. Compare the amount of information each one carries into Parked.",
            visuals,
        ),
        "timing": (
            "Motion cost",
            "How long until the window changes?",
            "Separate readback time, CPU work and recovery. The answer changes when graphics acceleration disappears.",
            speed,
        ),
        "boundary": (
            "Rust and VT",
            "Keep the job; replace the view",
            "A live session, a native transcript and a full-color cell plane answer different questions.",
            boundary,
        ),
        "shipping": (
            "Install and update",
            "Replace the window during a job",
            "Installation cost, system dependencies and rollback are separate measurements.",
            shipping.chapter(table, bullets),
        ),
        "platforms": (
            "Windows and Mac",
            "Test the actual native controls",
            "Hosted desktops ran the selectable surface, not just the terminal projection.",
            native(data, table),
        ),
        "scale": (
            "Mixed DPI",
            "Focus without visibility",
            "Two virtual outputs, changing scales and refresh settings, and an unplugged destination.",
            scale.chapter(table, bullets),
        ),
        "phone": (
            "Phone input",
            "One draft, one intended destination",
            "A live owner behind delayed TCP and a mobile browser under composition pressure.",
            phone.chapter(table, bullets),
        ),
        "limits": (
            "Physical gates",
            "What still needs real devices",
            "A compositor mode, a physical clock and a presented frame are three different observations.",
            equipment,
        ),
    }

    def with_player(*args, **kwargs):
        kwargs["script"] += "\n" + (HERE / "player.js").read_text()
        kwargs["css"] += """
            [data-room] figure{margin:18px 0 8px;min-width:0}
            [data-room] img{width:100%;aspect-ratio:1344/900}
            [data-room] .reel{margin:14px 0}
            [data-room] .together{display:grid;gap:12px;grid-template-columns:repeat(3,minmax(0,1fr))}
            [data-room] .together figcaption{font-size:12px}
            @media(max-width:850px){[data-room] .together{grid-template-columns:1fr;gap:0}}
            article details{min-width:0}article pre{overflow:auto;max-width:100%}
            """
        return document(*args, **kwargs)

    return page(
        with_player,
        "Workspace rehearsal",
        "Workspace rehearsal",
        "Compare a live four-pane Gentrix workspace in Qt Widgets, egui and GPUI. Follow a job across an update, a missing monitor and a phone handoff.",
        sections,
        data,
        [
            (str(len(runs)), "Linux journeys"),
            (f"{observed:,}", "Motion checks"),
            ("9", "Installed launches"),
            ("3", "Mobile IME cases"),
        ],
        figure(
            IMAGES + "qt-right.webp",
            "Qt Widgets · Source theme, right-hand preview and a live tab map.",
        ),
    )
