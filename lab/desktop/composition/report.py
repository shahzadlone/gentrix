"""Offline composition study: distinguish host, broker, renderer and display."""

import json
from base64 import b64encode
from pathlib import Path
from statistics import median

from matrix.report import NAMES
from next.report import details, section, tabs

from .live import report as live
from .pacing import report as pacing
from .ports import report as ports
from .shader import report as shader

HERE = Path(__file__).resolve().parent
ATTACHMENT = {
    "qt": "QOpenGLWidget · GL reference",
    "gtk": "GtkGLArea · GL",
    "imgui": "Draw-list callback · GL",
    "egui": "Glow paint callback · GL",
    "electron": "Sandboxed renderer · WebGL2",
    "slint": "FemtoVG after-render · GLES",
    "rune": "Layer effect · WGSL",
    "iced": "wgpu primitive · WGSL",
    "vizia": "Skia runtime effect · SkSL",
    "freya": "ShaderFill · SkSL",
    "gpui": "Linux image paint, not the Apple surface API",
    "floem": "Vger image atlas",
    "dioxus": "Vello CPU / softbuffer",
    "swing": "Java2D image",
    "tk": "Canvas image",
}


def stage():
    still = b64encode((HERE / "prism/qt-1.8.webp").read_bytes()).decode("ascii")
    return f"""<div class="prismStudy">
    <div class="prismScene"><canvas width="1120" height="448" aria-label="24 curved strands of light, from green to violet"></canvas>
    <img hidden alt="Recorded Qt shader output" data-second="data:image/webp;base64,{still}"><small data-source></small></div>
    <div class="prismControls"><button data-play class="primary">Play</button>
    <input aria-label="Shader phase in hundredths of a radian" type="range" min="0" value="0" max="3142"><output>0.00</output></div>
    <div class="prismControls"><button data-phase="0">Frame A</button><button data-phase="180">Frame B</button>
    <button data-color="0" aria-pressed="true">Jade</button><button data-color="150" aria-pressed="false">Rose</button><button data-color="250" aria-pressed="false">Amber</button></div></div>"""


def worst(pairs):
    return max(max(pair) for pair in pairs)


def prism(data, table, figure, bullets):
    p = data["prism"]
    rows = []
    for key, label in NAMES.items():
        errors = p["direct"].get(key)
        routes = [p[lane][key] for lane in ("gpu", "xvfb")]
        rows.append(
            [
                label,
                ATTACHMENT[key],
                " / ".join(f"{n:.4f}" for n in errors) if errors else "Shared only",
                *[f"{worst(r['opaque']):.3f}" for r in routes],
            ]
        )
    return (
        stage()
        + "<p>Scrub the same fragment program used by Electron. A and B jump to the two tested phases, 0 and 1.8. Jade is the reference; Rose and Amber are browser color filters. No WebGL2? Step between the two recorded Qt frames. Motion starts only on request and stops offscreen. This is a design study, not a new default.</p>"
        "<h3>Same image, two different questions</h3>"
        + bullets(
            [
                "Direct: can application code draw this effect in the toolkit’s own rendering path? Ten separate programs displayed it. Five used the shared image path only. This says nothing about the limits of a different backend or a custom fork.",
                "Split: can the release workspace display the captured Qt frames as two changing 560 × 448 panes? All 15 did so on Xvfb. The accelerated seat exposed a second-frame failure in Floem.",
                "The GL adapters share a C++ draw function. Slint required an ES rather than desktop GLSL preamble. Iced and Slint use optional GPU backends here, not the software configurations of their release desks. Freya ran the effect in software. A matching image is not proof of hardware acceleration.",
            ]
        )
        + table(["Host", "Drawing path", "Direct A / B", "Split GL", "Split SW"], rows)
        + "<p>Numbers are the largest of the three mean absolute RGB errors on a 0–255 scale, not the worst pixel. Direct compares full 1120 × 448 X root captures to Qt at each phase, with up to 5 s for startup. Split takes the worse of both sides and phases, ignoring 5 px at each edge, with 450 ms after the header. Acceptance threshold: below 1.5. No timing ranking from these development builds.</p>"
        + details("Inspect the exact GLSL fragment function", data["kernel"])
        + details("Inspect the WGSL equivalent", data["wgsl"])
    )


def explorer():
    def toggle(key, options):
        return (
            f'<div data-setting="{key}">'
            + "".join(
                f'<button value="{val}" aria-pressed="{str(i == 0).lower()}">{label}</button>'
                for i, (val, label) in enumerate(options)
            )
            + "</div>"
        )

    rows = "".join(
        f'<tr data-client="{key}"><td>{label}</td><td class="barcell"><div class="deadlines"></div></td><td class="ratio"></td><td class="late"></td><td class="absent"></td><td class="keys"></td></tr>'
        for key, label in NAMES.items()
    )
    return (
        '<div class="compare-hosts"><div class="studyModes">'
        + toggle("target", [("120", "120 Hz"), ("60", "60 Hz")])
        + toggle("typing", [("true", "Typing"), ("false", "No input")])
        + toggle("fixed", [("false", "Moving split"), ("true", "Fixed split")])
        + '</div><output aria-live="polite"></output><div class="table" tabindex="0" role="region" aria-label="Frame deadlines by desktop"><table><thead><tr><th>Host</th><th>Share</th><th>On time</th><th>Late</th><th>Unseen</th><th>Draft p95 · ms</th></tr></thead>'
        + f"<tbody>{rows}</tbody></table></div><small>Green: on time · amber: late · rose: unseen. Draft p95 shows the two passes separately. No input means no draft.</small></div>"
    )


def deadlines(data, bullets):
    summaries = []
    for key, label in [("pacing", "Moving"), ("fixed", "Fixed")]:
        study = data[key]
        for rate in pacing.RATES:
            entries = [
                (r["client"], t)
                for b in study["batches"]
                if b["target"] == rate
                for r in b["runs"]
                for t in r["trials"]
                if t["typing"]
            ]
            assert len(entries) == 2 * len(NAMES)
            total = len(entries) * rate * 2
            measured = [pacing.measure(rate, study["text"], t) for _, t in entries]
            ontime = total - sum(s["missed"] for s, _, _ in measured)
            prefixes = sum(s["exact_prefixes"] for s, _, _ in measured)
            draft = pacing.pair(v for _, d, _ in measured for v in d["draft"])
            summaries.append(
                f"{label} · {rate} Hz: {ontime:,}/{total:,} on time. Draft p50 / p95 {draft} ms across {prefixes} observed prefixes."
            )
    return (
        explorer()
        + bullets(summaries)
        + "<p>Change one setting at a time. In the moving run, Rune showed 473 of 480 typed IDs at 120 Hz, but only 24 before the next deadline. Without typing it missed just 24. Qt Widgets, Vizia and Dear ImGui each missed only one typed deadline at that rate. None of those measurements includes two live guest textures.</p>"
        "<p><strong>Try Iced, then Rune.</strong> At 120 Hz with typing, Iced missed all 480 moving deadlines and none with the divider fixed. Rune still missed 426 with the divider fixed, versus zero without typing. Investigate layout invalidation and input scheduling separately. Floem met all 480 fixed deadlines but failed the live image test.</p>"
        "<p>The second series leaves the divider at 448 px but still changes the terminal ID and draft. This controls for requested geometry, not background load. It ran later, separately from the parallel studies. Treat differences as leads, not isolated resize costs. All pass-level offsets and sampled transitions are in All data → pacing and fixed.</p>"
    )


def integrity(data, table, figure):
    p = data["prism"]

    def cell(row):
        delta = row["hidden_delta"]
        return "No witness" if delta is None else f"{delta:.2f}"

    return (
        "<p>The transport promises opaque RGBA. Break that promise with fully transparent red, then fully transparent blue. The other pane must visibly change phase before we compare the two left interiors. The egui, Freya and Electron paths showed large changes on both seats. A smaller change in Dear ImGui appeared only on the accelerated seat; this test cannot distinguish transient paint from blending there.</p>"
        + tabs(
            "coverage",
            [
                (
                    "Invalid input",
                    figure(
                        "composition/prism/electron-rgb.webp",
                        "Electron · zero alpha did not hide the supplied blue. This packet violates the transport contract.",
                    ),
                ),
                (
                    "Rejected",
                    figure(
                        "composition/prism/receipt.webp",
                        "Electron · opaque unavailable tile in place of the rejected frame. The sibling still paints.",
                    ),
                ),
            ],
        )
        + "<p>Then reject the entire suspect image before handoff, including a separate image with alpha 254 at its very last pixel. Show a neutral receipt instead of the last good frame. Finally let a valid frame through. The guard identified both invalid cases; displaying the replacement is a separate requirement.</p>"
        + table(
            ["Host", "RGB Δ GL", "RGB Δ SW", "Guard GL", "Guard SW"],
            [
                [
                    name,
                    *[cell(p[k][key]) for k in ("gpu", "xvfb")],
                    *[f"{worst(p[k][key]['guard']):.3f}" for k in ("gpu", "xvfb")],
                ]
                for key, name in NAMES.items()
            ],
        )
        + "<p>Δ compares a 400 × 320 crop. Guard reports the highest mean channel error across three pairs, including the unaffected sibling. No witness means the opposite pane did not match. This tests an invalid packet, not a toolkit defect. Opacity is necessary here, never sufficient: verify producer authority, generation, format, stride, bounds, damage coverage and completion before releasing pixels.</p>"
    )


def atlas(data, table):
    a = data["prism"]["atlas"]
    live_run = a["live"]
    return (
        "<p>On the accelerated seat, the first Floem pair matched exactly. The second blanked. In a separate instrumented build of floem-vger 0.3.1, a 560 × 448 allocation returned no rectangle in a 1120² atlas at just 40.97% reported usage.</p>"
        "<p>Two 560 px images would exactly fill a row without padding. With borders, only one fits. Two rows fit vertically, not three. A low occupied area therefore does not guarantee a suitable rectangle. The normal 70% clearance threshold did not fire. A missing rectangle can be cached without a drawable region.</p>"
        + table(
            ["Instrumented build", "Allocation misses", "Opaque error", "Guard error"],
            [
                [
                    label,
                    len(r["misses"]),
                    worst(r["outcome"]["opaque"]),
                    worst(r["outcome"]["guard"]),
                ]
                for label, r in [
                    ("Stock policy", a["stock"]),
                    ("Clear on reuse", a["reset"]),
                ]
            ],
        )
        + f"<p>Keeping the same probe but clearing the atlas on a subsequent frame with cached images restored the split. The diagnostic also completed the live workload: {len(live_run['key_ms'])} keys, {len(live_run['resize'])} resizes, {live_run['replayed']} stale frames rejected, renderer replacement and recovery. Median key time {median(live_run['key_ms']):.1f} ms in this debug build.</p>"
        "<p><strong>Do not flush every frame in production.</strong> Use reusable, independently fenced streaming textures. Bound outstanding generations and count allocation failures. If a replacement cannot be drawn, show an explicit unavailable state and keep its sibling working. This identifies an allocation failure in the paired probe, not the cause of every native Wayland or scale issue.</p>"
    )


def alternate(data, table):
    def grade(row, lane):
        return "Pass" if row[lane]["passed"] else f"{len(row[lane]['visible'])}/4"

    rows = []
    for key, r in data["prism"]["alternates"].items():
        original = data["ports"]["clients"][key]
        rows.append(
            [
                NAMES[key],
                "Auto scale" if key == "electron" else "Enable Wayland",
                *[
                    f"{grade(original, k)} → {grade(r, k)}"
                    for k in ("direct", "hidpi", "xwayland")
                ],
            ]
        )
    return (
        "<h3>Can a build change reverse a failure?</h3>"
        + table(["Host", "Change", "1× direct", "2× direct", "Xwayland"], rows)
        + "<p>Each variant got three fresh compositors, with single writes. The Rust controls used debug builds with an added backend feature. Electron kept its executable and dropped the application’s forced 1× scale. Vizia now painted structured text at 2× but not the expected guest pixels. Do not replace release results with these controls. Rebuild identical release profiles before comparing latency.</p>"
    )


def monitor(data, table):
    events = data["prism"]["resident"]
    rows = []
    for key, label in NAMES.items():
        series = [r for r in events if r["client"] == key and r["event"] == "sample"]
        first, last = series[0], series[-1]
        rows.append(
            [
                label,
                len(series),
                f"{first['pss_mib']} → {last['pss_mib']}",
                max(r["pss_mib"] for r in series),
                f"{first['fds']} → {last['fds']}",
                max(r["key_ms"] for r in series),
                sum(r["unreadable"] for r in series),
            ]
        )
    return (
        f"<p>{max(e['seconds'] for e in events) / 3600:.2f} hours of an eight-hour request, {len(events):,} events captured. Snapshot only. These are the separate long-lived presenters from the wider comparison, not the release desks running a live guest for hours.</p>"
        + table(
            ["Host", "Samples", "PSS MiB", "Peak", "FDs", "Max key ms", "Unreadable"],
            rows,
        )
        + "<p>One remap and key check per two-minute epoch. First → last is a pair of samples, not a leak diagnosis. PSS apportions shared memory; changes elsewhere on the same host can alter it. Unreadable process observations limit the totals. The JSON contains the completed epochs at publication, not a live feed.</p>"
    )


def composition(document, table, figure, bullets, caution):
    data = {
        name: json.loads((HERE / name / "results.json").read_text())
        for name in ("prism", "pacing", "live", "ports", "shader")
    }
    data["fixed"] = json.loads((HERE / "pacing/fixed.json").read_text())
    data["kernel"] = (HERE / "prism/light.glsl").read_text()
    data["wgsl"] = (HERE / "prism/light.wgsl").read_text()
    parts = []
    chapters = {}

    def add(key, label, title, lead, body):
        chapters[key] = label
        parts.append(section(len(parts) + 1, key, title, lead, body))

    add(
        "prism",
        "Prism",
        "One effect, ten drawing paths.",
        "Can Gentrix keep its visual identity without making the multiplexer depend on one toolkit?",
        prism(data, table, figure, bullets),
    )
    add(
        "explore",
        "Deadlines",
        "When did the key appear?",
        "Compare 240 two-second trials. Two runs per setting per host. A visible update can still arrive too late.",
        deadlines(data, bullets),
    )
    for key, label, title, lead, module in [
        (
            "shader",
            "GPU effects",
            "Park, reverse, restore.",
            "Pick a client to inspect its actual GPU readbacks. The input came from the client; the animation ran in a shared compositor.",
            shader,
        ),
        (
            "pacing",
            "Frame traces",
            "Look past the average.",
            "The moving-split series, one scheduled update at a time. No interpolation or estimated display rate.",
            pacing,
        ),
        (
            "live",
            "Live guests",
            "Two pages. One writer each.",
            "Watch the page clocks, not the header. Edit, resize, park, resume and replace just one renderer.",
            live,
        ),
    ]:
        add(key, label, title, lead, module.section(data[key], table, bullets, details))
    add(
        "coverage",
        "Pixel contract",
        "Transparent is not empty.",
        "A deliberate protocol violation across two display paths. Only synthetic colors cross the boundary.",
        integrity(data, table, figure),
    )
    add(
        "atlas",
        "Missing panes",
        "Free space, no room.",
        "A reproducible image-allocation failure and a deliberately expensive control.",
        atlas(data, table),
    )
    add(
        "ports",
        "Display routes",
        "Same binary, different screen.",
        "45 original runs, nine repeated-write controls and 15 variant runs. These are Linux routes, not three operating systems.",
        alternate(data, table) + ports.section(data["ports"], table, bullets, details),
    )
    add(
        "resident",
        "Long run",
        "Between interactions.",
        "A separate resident check asks what happens when a presenter stays open between short bursts of activity.",
        monitor(data, table),
    )
    add(
        "decision",
        "Decision",
        "Keep the runtime independent.",
        "Choose the next tests by failure mode. Do not choose a desktop by averaging unrelated wins.",
        bullets(
            [
                "Keep native structured text for frequent edits. Compare Vizia, egui and Slint with the Qt Widgets and Dear ImGui timing controls. Test scale transitions, IME and accessible editing in the same workspace before narrowing the field.",
                "Keep the motion clock separate from session ownership. Reuse a validated texture for decorative effects. Park by revoking writer authority first. A hidden or paint-suppressed document may still execute.",
                "Retain a static, structured fallback. Measure real panel presentation, battery impact, dirty-region transport and recovery on native Windows, macOS and Linux. No transfer of real Gents credentials or adoption of foreign windows is needed for this test.",
            ]
        )
        + caution(
            "One Linux machine. Shared hardware, parallel workloads and short samples limit causal claims. Follow-up builds and the fixed-split run were separate. No physical 120 Hz scanout was measured.",
            "The two live applications are controlled Electron pages, not third-party GUI adoption, full Gents sessions or a claim of native guest support by every host.",
        ),
    )
    return document(
        "Live composition",
        "Under glass.",
        "A fast shader can still sit over a late keystroke or a missing pane. Try the effect, compare the deadlines and inspect what survived a renderer crash.",
        parts,
        chapters,
        data,
        [
            ("15", "Desktop hosts"),
            ("4,320", "GPU queries"),
            ("960 × 2", "Scheduled keys"),
            ("69", "Linux display runs"),
        ],
        figure(
            "composition/prism/qt-0.0.webp",
            "Prism · captured from Qt Widgets at phase 0.00. Select to enlarge.",
        ),
        css=(HERE / "stage.css").read_text(),
        script="\n;"
        + (HERE / "prism/webgl.js").read_text()
        + "\n;"
        + (HERE / "stage.js").read_text(),
    )
