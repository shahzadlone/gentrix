"""A self-contained interaction and rendering workbook, including negative results."""

import json
from html import escape
from math import ceil
from pathlib import Path
from statistics import median

from matrix.report import NAMES, PATHS
from next.report import details, section, tabs

HERE = Path(__file__).resolve().parent
# Design judgments describe these controls, not limits of the libraries.
METHOD = {
    "rune": (
        "Retained Rust",
        "Live offset, native TextEdit, gradient edges and glow. Strong control over the terminal and over the surrounding chrome. Validate composition under device loss and high DPI.",
    ),
    "slint": (
        "Declarative Rust",
        "Bound geometry, layered glow and an eased animation on a real TextInput. Good fit for consistent, themeable controls. A bent guest surface still needs an integration boundary; review licensing for extensions.",
    ),
    "gpui": (
        "Custom Rust",
        "Shaped runs, highlights and explicit animation frames give fine control. We wrote range conversion, marked text, grapheme selection and click placement. Review semantics are additional engineering, not automatic.",
    ),
    "freya": (
        "Skia + Rust",
        "Animated geometry, gradients and shadows around a real Input. A version-specific accessibility wrapper connects the label. Test assistive selection announcements before standardizing on it.",
    ),
    "electron": (
        "DOM / CSS",
        "The quickest styling loop here: CSS shadows, transitions and a labeled browser input. The live motion desk also demonstrates custom Canvas work. Measure process memory and composition callback ordering separately.",
    ),
    "qt": (
        "Qt Widgets",
        "QPainter gradients, halo and QVariantAnimation beside QLineEdit. Mature editing reference; custom paint buys control but costs code. These are not Qt Quick shader measurements.",
    ),
    "gtk": (
        "GTK 4",
        "CSS surfaces and frame-clock updates around GtkEntry. Strong Linux control baseline. Inspect differences between field navigation and flat review; do not assume native parity on other systems.",
    ),
    "egui": (
        "Immediate Rust",
        "Custom shapes, glow, focus and time-based smoothstep around TextEdit. Direct paint control; the pinned build does not enable a platform AccessKit bridge. Check idle work and clipboard integration.",
    ),
    "iced": (
        "Rust widgets",
        "Animation<bool> with frame subscription, gradient card and layered thumb. Clear state ownership. The tested TextInput has a visible label; its association needs proof in the accessibility tree.",
    ),
    "vizia": (
        "CSS-like Rust",
        "Style transitions and box shadows on retained controls. Strong visual iteration. More samples without a display clock do not prove better motion. Audit clipboard and screen-reader integration.",
    ),
    "floem": (
        "Reactive Rust",
        "Inset transition and reactive state around the single-line TextInput. The optional TextEditor is a different path. Verify the first guest image before relying on a header update.",
    ),
    "dioxus": (
        "Blitz / Vello CPU",
        "HTML-style control and styling without Chromium. The field uses a light writing surface for a black caret. CSS vocabulary alone does not establish behavior equivalent to a browser.",
    ),
    "swing": (
        "Java2D",
        "Custom paint, stopping timer and JTextField. Effective control experiment. A working editor does not imply an Orca bridge in this environment.",
    ),
    "imgui": (
        "Immediate C++",
        "Draw-list effects and InputText on GLFW. Very direct custom drawing. Focused caret and key repeat keep the loop active; no extra accessibility tree or custom preedit renderer.",
    ),
    "tk": (
        "Tk Canvas",
        "Canvas primitives and scheduled updates with a real Entry. Ctrl+A is bound to SelectAll. Useful low-complexity control for checking which benefits really need GPU integration.",
    ),
}


def load(name):
    return json.loads((HERE / name).read_text())


def percentile(values, p=0.95):
    ordered = sorted(values)
    return ordered[ceil(len(ordered) * p) - 1]


def journey(profile):
    counts = []
    for direction in ("forward", "reverse"):
        path = profile[direction]
        a, b = path[0][1], path[-1][1]
        if (
            a is None
            or b is None
            or not (
                a < 150 and b > 690 if direction == "forward" else b < 150 and a > 690
            )
        ):
            return None
        counts.append(len({v for _, v in path if v and 150 <= v <= 690}))
    return counts


def check(v):
    return "yes" if v else "—"


def snap(profile):
    return journey(profile) == [0, 0] and profile["letter"] and profile["erased"]


def values(steps):
    return [
        word in " ".join(steps[k]["speech"])
        for k, word in [("line", "map"), ("edited_line", "mat"), ("final_line", "sun")]
    ]


def platform_table(ports, table):
    hosts = ports["clients"]
    assert set(hosts) == set(METHOD)
    linux = ports["linux"]
    return table(
        ["Matrix client", "Linux release", "Restaged", "Windows x64", "macOS arm64"],
        [
            [
                NAMES[n],
                check(linux["release"][n]["passed"]),
                check(linux["restaged"][n]["passed"])
                if n in linux["restaged"]
                else "not repeated",
                hosts[n]["windows"]["desk"],
                hosts[n]["macos"]["desk"],
            ]
            for n in METHOD
        ],
    )


def plot(control):
    """Show the discrete observed thumb positions, without interpolating gaps."""
    marks = []
    for profile, color in [("normal", "#53e897"), ("reduced", "#ffca80")]:
        for index, direction in enumerate(("forward", "reverse")):
            for ms, x in control[profile][direction]:
                if x is not None:
                    marks.append(
                        f'<circle cx="{12 + index * 307 + min(ms, 750)*.39:.1f}" '
                        f'cy="{112 - (x-100)*.126:.1f}" r="2.6" fill="{color}"/>'
                    )
    return (
        '<svg class="tracePlot" viewBox="0 0 624 155" role="img" aria-label="Position samples on the accelerated seat. Left: fill. Right: clear.">'
        '<path d="M12 30H305M12 112H305M319 30H612M319 112H612M312 19V123" stroke="#344e43"/>'
        '<g font-family="CommitMono,monospace" font-size="13" fill="#b3bfb9">'
        '<text x="12" y="19">Fill · 0–750 ms</text><text x="319" y="19">Clear · 0–750 ms</text>'
        '<text x="12" y="141" fill="#53e897">Motion</text><text x="83" y="141" fill="#ffca80">Snap</text>'
        '<text x="319" y="141">GL seat · position vs time</text></g>'
        + "".join(marks)
        + "</svg>"
    )


def effects(document, table, figure, bullets, caution):
    native = load("results.json")
    reader = load("reader/results.json")
    texture = load("texture/results.json")
    soak = load("sustained/results.json")
    ports = load("platforms/results.json")
    hosts = list(METHOD)
    tracks = native["controls"]
    frames = native["frames"]
    relay = {v["client"]: v for v in texture["clients"]}
    complete = [r for r in soak["runs"] if r["stage"] == "complete"]
    primary = [r for r in soak["runs"] if r["repeat"] <= 2]
    assert len(hosts) == 15 and set(hosts) == set(reader) == set(relay) == set(
        NAMES
    ) == {r["client"] for r in complete}
    assert len(primary) == 30 and len(complete) == 30
    evidence = {
        "native": native,
        "reader": reader,
        "texture": texture,
        "sustained": soak,
        "platforms": ports,
    }
    chapters = {}
    parts = []

    def add(key, name, title, lead, body):
        chapters[key] = name
        parts.append(section(len(parts) + 1, key, title, lead, body))

    def shot(file, caption):
        return figure("effects/shots/" + file + ".webp", caption)

    def compare(key, head, make):
        return tabs(
            key,
            [
                (title, table(head, [make(n, tracks[path][n]) for n in hosts]))
                for path, title in PATHS.items()
            ],
        )

    add(
        "studio",
        "Motion desk",
        "Where did the tab go?",
        "Start with Park tab. At quarter speed, choose Recover before the fold finishes. Then end a sample pane, tab or window. Only parking leads to the shelf.",
        (HERE / "stage.html").read_text()
        + '<div class="gallery">'
        + shot("trace-2", "Cursor · the shadow follows the live insertion point.")
        + shot("space-6", "Space · choose a first tool, not a mandatory launch.")
        + shot("pane-3", "Pane · the adjacent draft survives.")
        + shot("window-3", "Window · breakup has no recovery destination.")
        + "</div>"
        + bullets(
            [
                "One semantic action, many ways to display it. A real client must confirm running work, scope and drafts first. The motion study replays sample geometry, not a destructive command.",
                "Expressive uses a 520 ms fold, 460 ms return, 320–400 ms endings and a 245 ms caret echo. Try Subtle for a 95 ms fade or Still for immediate changes. System reduced motion takes precedence.",
                "Use presentation layers, not live reparenting at each step. Retarget by view identity. On denial, privacy change or lost device, drop the image and keep the textual outcome. Never infer session state from animation completion.",
            ]
        ),
    )
    atlas = []
    for name in hosts:
        kind, design = METHOD[name]
        atlas.append(
            (
                NAMES[name],
                f'<h3>{escape(kind)}</h3><p>{escape(design)}</p><div class="gallery">'
                + shot(
                    name + "-field",
                    "Native field after typing skyline · " + NAMES[name],
                )
                + shot(
                    name + "-preedit",
                    "After n, i with Pinyin requested · " + NAMES[name],
                )
                + "</div>"
                + plot(tracks["gpu"][name])
                + details(
                    "Inspect both motion traces and exact edits",
                    json.dumps(
                        {k: v[name] for k, v in tracks.items() if name in v},
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
            )
        )
    add(
        "atlas",
        "Design atlas",
        "Fifteen implementations, not fifteen skins.",
        "Switch toolkits to inspect real 840 × 420 windows. The second image extends below the window to catch the input-method popup. A missing character, list or thumbnail is evidence, not a retouched mockup.",
        tabs("native-look", atlas)
        + caution(
            "The editors use each library’s primitives. They are not the terminal emulator. The dramatic desk above is a shared Canvas study, not fifteen separately implemented mesh shaders.",
            "Art direction and ease of customization are judgments. Rust controls use development builds. Dioxus Native enables the clipboard and optimizes Vello CPU and its caller at level 2: unoptimized rendering backed up the edit stream. Workspace playback uses release clients.",
        ),
    )

    def motion(name, data):
        r = data["normal"]
        counts = journey(r)
        interrupt = r["interrupted"]
        return [
            NAMES[name],
            "/".join(map(str, counts)) if counts else "incomplete",
            check(interrupt["text"] == "x" and (interrupt["end"] or 0) > 690),
            check(snap(data["reduced"])),
            check(r["letter"] and r["erased"]),
        ]

    add(
        "native",
        "Native motion",
        "A cursor that never waits for the effect.",
        "A physical key sequence fills the editor, then Backspace empties it. Watch the 450 ms accent move out and back. A second process requests instant changes. A separate interruption ends on x.",
        compare(
            "physical",
            ["Control", "Out / back", "Reversed to x", "Snap", "r → empty"],
            motion,
        )
        + '<div class="gallery">'
        + shot(
            "iced-overdraw", "Iced · blur beyond a moving widget left visible damage."
        )
        + shot(
            "iced-field",
            "Iced · same control with the translucent halo bounded by the moving widget.",
        )
        + "</div>"
        + bullets(
            [
                "Out / back counts distinct observed interior x positions, not frames per second. Sample the rightmost saturated green in the rail every 6 ms plus readback and scheduling, for at least 740 ms. A missing endpoint is incomplete, not zero motion.",
                "Snap requires both endpoint changes, no sampled intermediate position and correct text. A short step can escape sampling. In the interruption trial type r, erase while moving and immediately type x. Check both the final edit and the right-hand marker.",
                "XWayland had accelerated GL on the test seat. Individual clients can still rasterize in software. Xvfb requests software paths; its clock, fonts and windowing differ. The extra shared-seat observations in the JSON are diagnostic, not the primary GPU comparison.",
            ]
        ),
    )

    def editing(name, data):
        r = data["normal"]
        return [
            NAMES[name],
            check(r["plain"]),
            check(r["selection"]),
            check(r["select_all"]),
            check(r["unicode"]),
            check(r["cancel"]),
            check(r["ime"]),
            check(r["routing"]),
        ]

    add(
        "input",
        "Editing & IME",
        "A candidate list is not a commit.",
        "XTEST sends real key events into a private desktop. We compare the control’s reported value, not just the screenshot. A dash records an unmet check on this path, not a permanent toolkit limitation.",
        compare(
            "input-cases",
            ["Editor", "ridge", "ridx", "All", "Paste", "Esc", "好", "好z"],
            editing,
        )
        + bullets(
            [
                "Select the last two letters of ridge, replace with x, select all and replace with m. Hold modifiers before and after the key. An earlier compressed sequence lost modifiers in some controls. A failed clear attempts End and Backspace before the next check.",
                "Paste from an independently read private clipboard: Ridge · é / 日本語 / מסלול / 𐐷. Compare exact code points, not just byte length or glyph resemblance. This does not verify cursor geometry or grapheme deletion.",
                "Fcitx 5.1.25 with local Pinyin: type ni, require a new list-sized window, no leaked text and disappearance on Escape. Then type hao, press Space, require 好 before leaving Pinyin and 好z after the next Latin key. Esc uses a geometry heuristic; inspect the captures. A late commit can pass the last column alone.",
                "The 15 controls are not terminal applications. Never send preedit, compose choices, shortcuts or a duplicate paste to the underlying PTY. Physical CJK keyboard testing, native Wayland text-input and candidate positioning across monitors remain open.",
            ]
        ),
    )
    rows = []
    logs = []
    for n in hosts:
        steps = reader[n]["steps"]
        review = values(steps)

        def spoken(key, current=steps):
            return " ".join(current[key]["speech"])

        rows.append(
            [
                NAMES[n],
                check(
                    any(
                        "message" in spoken(k).lower()
                        for k in ["open", "focus", "where", "final_where"]
                    )
                ),
                sum(review),
                check("selected" in spoken("select")),
                check("sun" in spoken("final_where")),
                check("sun" in steps["overwrite"]["edits"]),
            ]
        )
        logs.append(
            details(
                NAMES[n] + " · utterances, focus and edits",
                json.dumps(steps, ensure_ascii=False, indent=2),
            )
        )
    add(
        "reader",
        "Screen reader",
        "Key echo can sound like success.",
        "Orca 51.2 on isolated Xvfb. Inspect flat review after typing map, replacing p with t and overwriting with sun. Where Am I and field selection are independent checks.",
        table(
            ["Host", "Message", "Review / 3", "Selected", "Where: sun", "Edited: sun"],
            rows,
        )
        + "<p>Message means the label occurred at entry or location review. Selected requires a selection announcement. Edited checks the application’s committed value. The reader logs its own output strings to a private counter sink, not audio. No inference about whether speech finished, braille or end-user preference.</p>"
        + "".join(logs),
    )
    sums = {}
    for path, items in frames.items():
        sums[path] = sum(r[4] < 1.5 for seq in items.values() for r in seq)
    playback = []
    for path, label in [
        ("cold_gpu", "Image · GL"),
        ("warm_gpu", "Text first · GL"),
        ("moving_gpu", "Resize · GL"),
        ("cold_xvfb", "Image · Xvfb"),
        ("warm_xvfb", "Text first · Xvfb"),
        ("moving_xvfb", "Resize · Xvfb"),
    ]:
        rows = []
        for n in hosts:
            seq = frames[path][n]
            good = [r for r in seq if r[4] < 1.5]
            rows.append(
                [
                    NAMES[n],
                    f"{len(good)}/56",
                    round(median(r[2] for r in seq), 1),
                    round(percentile([r[2] for r in seq]), 1),
                    round(median(r[3] for r in good), 1) if good else "—",
                    max(r[4] for r in seq),
                ]
            )
        playback.append(
            (
                label,
                table(
                    [
                        "Host",
                        "Matched",
                        "Pulse p50",
                        "Pulse p95",
                        "Checked p50",
                        "Max error",
                    ],
                    rows,
                ),
            )
        )
    add(
        "replay",
        "Guest replay",
        "The header changed. Did both panes?",
        "Each release host receives the same eight scene types at seven positions, as two opaque 560 × 448 tiles. Contrast direct image mounting with a structured 624 / 496 split followed by the image pair. Times in milliseconds.",
        tabs("mounted", playback)
        + bullets(
            [
                f"First image: {sums['cold_gpu']}/840 matched on GL; {sums['cold_xvfb']}/840 on Xvfb. Structured first: {sums['warm_gpu']}/840 on GL; {sums['warm_xvfb']}/840 on Xvfb.",
                f"Alternating the split between 624 and 560 pixels: {sums['moving_gpu']}/840 GL and {sums['moving_xvfb']}/840 Xvfb. Floem missed all 56 direct GL samples, then all but the opening sample in each other GL sequence. Its Xvfb interiors matched. Changing the split did not repair the failure. Do not use a header pulse as a guest readiness signal.",
                "Capture the real interactive scene at 0, 16, 32, 48, 64, 80 and 100%. Resample to the workspace fixture. Time the alternating header pixel, then read back both interiors, excluding five border pixels. Require the worst mean channel error below 1.5/255 within one second. Small localized errors can escape this test.",
                "There is one in-flight frame. Checked time includes readback and comparison, not just drawing. A fast pulse with missing content is a failure. These measurements do not represent live shader throughput, synchronized presentation, refresh rate or latency to a person.",
            ]
        )
        + (
            shot(
                "mismatch",
                "Direct image mount · first failed guest pair. The status pulse was already visible.",
            )
            if (HERE / "shots/mismatch.webp").exists()
            else ""
        ),
    )

    def totals(hop):
        times = [v[1] for n in hosts for v in relay[n][hop]["ms"]]
        cycles = [v for n in hosts for v in relay[n][hop]["cycle_ms"]]
        return [
            "GPU texture" if hop == "gpu" else "CPU pixels",
            len(times),
            round(median(times), 2),
            round(percentile(times), 2),
            round(percentile(cycles), 2),
            f"{sum(relay[n][hop]['pixel_bytes'] for n in hosts):,}",
        ]

    add(
        "textures",
        "GPU transfer",
        "Keep a texture on the device.",
        "A separate Linux broker crops the application surface and passes a DMA-BUF and native fence to an EGL consumer. The control sends raw pixels. Both run under PTY pressure on the same Radeon RX 6800 XT.",
        table(
            ["Route", "Transfers", "p50 ms", "p95 ms", "Cycle p95", "Payload B"],
            [totals("gpu"), totals("cpu")],
        )
        + table(
            [
                "Client",
                "GPU p50",
                "CPU p50",
                "RGB checks",
                "Shelf error",
                "Post-exit ms",
            ],
            [
                [
                    NAMES[n],
                    round(r["gpu"]["median_ms"], 2),
                    round(r["cpu"]["median_ms"], 2),
                    r["checks"],
                    r["park_max_rgb_error"],
                    round(r["restore_after_exit_ms"], 2),
                ]
                for n in hosts
                for r in [relay[n]]
            ],
        )
        + bullets(
            [
                "Measure the capture request through consumer glFinish, not application paint. Cycle includes host repaint and the marker. Zero payload means no raw pixel bytes on the socket. There is still GPU work; it does not establish zero-copy scanout.",
                "240 RGB checks, 15 reduced snapshots and 30 stale-generation rejections. Recovery after producer exit is recovery of pixels, not a running process. A rejected epoch does not revoke a file descriptor already handed out.",
                "The producer side uses implicit X synchronization. The broker hop uses an explicit fence and one outstanding frame. Verify damage, revocation, multi-GPU fallback and protected content before any product use. Never give an untrusted guest access to a whole window.",
            ]
        ),
    )
    rows = []
    for n in hosts:
        runs = [r for r in complete if r["client"] == n]
        rows.append(
            [
                NAMES[n],
                sum(r["repeat"] <= 2 for r in runs),
                round(median(r["structured"]["resize"]["p50_ms"] for r in runs), 1),
                round(median(r["embedded"]["resize"]["p50_ms"] for r in runs), 1),
                max(r["embedded"]["resize"]["p95_ms"] for r in runs),
                sum(len(r.get("mismatches", [])) for r in runs),
                round(
                    median(
                        r["embedded"]["memory"][-1]["host"]["pss_mib"] for r in runs
                    ),
                    1,
                ),
            ]
        )
    add(
        "load",
        "Sustained work",
        "Seven failed runs stay in the record.",
        "Four Vim and four Codex sessions with unsent drafts, two streaming PTYs, two isolated Gents renderers and a temporary Pi Roam bridge fixture. At least seven seconds of structured work and 23 seconds embedded per completed pass.",
        table(
            [
                "Host",
                "Primary / 2",
                "Text ms",
                "Guest ms",
                "Worst p95",
                "Mismatch",
                "Host MiB",
            ],
            rows,
        )
        + bullets(
            [
                "23 of 30 primary passes finished. Guest pixel timeouts: Iced 1, Rune 2, Qt 2, Swing 2, ImGui 1 and 2, Tk 2. Seven numbered diagnostics ran through; six more pixel mismatches involved nonopaque guest content. Five were 64 × 448 strips, one a full pane. Do not attribute these solely to the host.",
                "Text and Guest are medians of completed resize medians, including diagnostics. Worst p95 is the larger completed embedded p95. Mismatch counts diagnostic errors only. Host is median last PSS, excluding guest tree, terminals, X server and driver. Surviving runs are not an unbiased ranking.",
                "Across completed workloads: 9,656 focus-checked keys, 22,566 visible pulses, 19.25 million drained PTY rows and 60 park / recover / renderer replacement sequences. An early forcefullyCrashRenderer attempt hung; the measured fault is SIGKILL of a specific page process. No live prompts were submitted.",
                "Use a frame generation, coverage and alpha contract. Retain the last authorized complete frame only when safe. On a gap mark the pane stale and request a new frame; never reconstruct an interactive target from a thumbnail. Short active stress is not an overnight qualification.",
            ]
        ),
    )
    add(
        "ports",
        "Native platforms",
        "A cross-build is not a desktop test.",
        "The native smoke path checks a structured workspace, images, a moved divider and structured restoration. It requires a disposable interactive session. Windows and macOS were not available as native desktops here.",
        platform_table(ports, table)
        + details(
            "Platform evidence · exact stages and blockers",
            json.dumps(ports, indent=2, ensure_ascii=False),
        ),
    )
    add(
        "direction",
        "Recommendation",
        "Keep session truth out of the animation.",
        "Use the Rust keeper for lifecycle and authorization, structured controls for working text and a bounded compositor for effects. No toolkit wins every requirement.",
        bullets(
            [
                "Slint and Rune combined exact multilingual paste and timely Pinyin commit on both seats with all three Orca review values and a selection announcement. Slint completed both primary stress passes; Rune missed one guest image check. This is a reason to test those two deeper, not to call a winner.",
                "For visual development, use Electron as the rapid design reference and GPUI as the custom-rendering reference. For a Rust control-first implementation, compare Slint and Rune against Qt Widgets. Freya is a serious challenger for custom Skia work. These are roles, not a final selection.",
                "For ordinary motion, prefer native geometry, opacity, shadow and easing. For folding or disintegration, transform a short-lived authorized surface. Do not screenshot every frame, feed animation into a PTY, remount a browser on every split or transfer a live session just to show it elsewhere.",
                "Gate the next decision on real guest keyboard and accessibility ownership, compositor failure during a transfer, GPU device changes, 60/120 Hz frame pacing under typing, and signed install, update and rollback on every supported OS. Keep the same tests and publish misses.",
            ]
        )
        + details(
            "Linux replay recipes · see desktop-trial.md for environment requirements",
            (HERE / "build.sh").read_text() + "\n" + (HERE / "run.sh").read_text(),
        ),
    )
    return document(
        "Motion & input",
        "The moving desk.",
        "Park a live layout, follow the cursor and try a permanent ending. Then compare what fifteen desktop hosts actually painted, committed and exposed to a screen reader.",
        parts,
        chapters,
        evidence,
        [
            ("15", "Native editors"),
            ("5,040", "Scene samples"),
            ("720", "Texture / CPU transfers"),
            ("23 / 30", "Primary stress passes"),
        ],
        shot(
            "park-3", "Design → Parked · scrub the fold in the interactive desk below."
        ),
        css=(HERE / "stage.css").read_text(),
        script="\n;" + (HERE / "stage.js").read_text(),
    )
