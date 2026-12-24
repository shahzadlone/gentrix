"""One portable lab book. No network requests or live terminal data."""

import json
from html import escape as h
from pathlib import Path
from statistics import median

from next.report import details, section, tabs

HERE = Path(__file__).resolve().parent
PATHS = {"gpu": "Accelerated XWayland", "xvfb": "Xvfb · software requested"}
NAMES = {
    "slint": "Slint",
    "freya": "Freya",
    "gpui": "GPUI",
    "iced": "Iced",
    "egui": "egui",
    "floem": "Floem",
    "vizia": "Vizia",
    "rune": "Rune",
    "dioxus": "Dioxus Native",
    "qt": "Qt Widgets",
    "gtk": "GTK 4",
    "electron": "Electron",
    "swing": "Swing",
    "imgui": "Dear ImGui",
    "tk": "Tk",
}
VIEWS = {
    "structured": (
        "Structured",
        "Two transcripts rendered by the candidate. Review has input; Vim stays below.",
    ),
    "embedded": (
        "Gents × 2",
        "Two upstream composers, separate drafts and profiles. The host displays their offscreen pixels.",
    ),
    "roam": (
        "Gents + Pi",
        "Pi’s diagnostic fixture after navigation and a new 36 px inset. This is not a signed-in Pi desktop.",
    ),
}
CSS = """
#gallery .toggle{flex-wrap:wrap;justify-content:flex-start;width:100%;box-sizing:border-box}
#gallery .toggle button{flex:1 1 auto;min-height:35px}
#gallery figure{margin:12px 0} #gallery .stamp{color:var(--soft);font-size:13px;margin:14px 0}
#gallery .stamp strong{color:var(--ink)} #gallery .mode{display:flex;gap:4px;flex-wrap:wrap;margin:16px 0 8px}
#gallery .mode button[aria-pressed=true]{color:#70efab;border-color:#32865a;background:#143325}
#gallery .mode button{flex:1 1 auto} .matrix-meta{color:var(--soft);font-size:14px;line-height:1.6}
@media print{#gallery [hidden]{display:none!important}}
"""
SCRIPT = """
const picks=all('#gallery .mode button');
for (const pick of picks) pick.addEventListener('click',()=>{
  for (const b of picks) b.setAttribute('aria-pressed', b===pick);
  for(const view of all('#gallery [data-pose]')) view.hidden=view.dataset.pose!==pick.dataset.view;
});
"""


def brief(values):
    return f"{median(values):.1f}"


def matrix(document, table, figure, bullets, caution):
    def load(name):
        return json.loads((HERE / name).read_text())

    data = load("results.json")
    ports = data["platforms"] = load("ports/results.json")
    sdk = data["sdk"] = load("sdk/results.json")
    data["names"] = NAMES
    runs = [r for mode in PATHS for r in data[mode].values()]
    assert len(runs) == 2 * len(NAMES)
    parts, chapters = [], {}

    def add(key, name, title, intro, body):
        chapters[key] = name
        parts.append(section(len(parts) + 1, key, title, intro, body))

    def by_display(prefix, columns, values):
        return tabs(
            prefix,
            [
                (
                    title,
                    table(
                        columns,
                        [[label, *values(data[mode][c])] for c, label in NAMES.items()],
                    ),
                )
                for mode, title in PATHS.items()
            ],
        )

    slower = sum(
        median(r["native_control"]["ms"]) < median(r["guest_drag"]["ms"]) for r in runs
    )
    payload = 1120 * 448 * 4
    both = [
        label
        for c, label in NAMES.items()
        if all(
            data[m][c]["access"][k]
            for m in PATHS
            for k in ("prompt", "terminal", "rail")
        )
    ]
    add(
        "answer",
        "Findings",
        "Keep the session. Change the view.",
        "All 15 clients kept four unsent Codex prompts, a live Vim edit and two private drafts through a pane failure on both Linux paths. The better default depends on what a view must do.",
        bullets(
            [
                f"Use structured text for everyday review. On the same eight divider moves it had a lower median acknowledgement time in {slower} of {len(runs)} runs. It gives the host a chance to expose useful text to assistive technology.",
                f"Load the upstream component when its behavior matters. The isolated two-composer process tree added a median {brief([r['renderers']['pss_mib'] for r in runs])} MiB of proportional memory, separate from the toolkit. Do not start a full browser per agent.",
                "Keep the Rust session owner independent. A replacement renderer can ask for an authorized draft; it must never guess a session by name, resume a model turn or borrow another view’s input.",
                "Keep the toolkit decision open. Slint and Freya deserve direct native text-entry work; Qt Widgets and GTK provide useful controls. Keep GPUI in the comparison, but require a working text projection, not just a visible tree.",
            ]
        )
        + caution(
            "These are purpose-built experiment clients, not the Gentrix product. No model request, real account, live Pi workspace, durable draft store or foreign window adoption.",
            "The two Linux runs shared the machine. This is a functional comparison and a measure of this transport, not a toolkit speed ranking or native Wayland, Windows or macOS certification.",
        ),
    )

    gallery = []
    for c, label in NAMES.items():
        r = data["gpu"][c]
        desc = f'<div class="stamp"><strong>{h(label)}</strong> · {h(ports["clients"][c]["stack"])} · {r["host"]["pss_mib"]} MiB host PSS</div>'
        for i, (pose, (_, note)) in enumerate(VIEWS.items()):
            desc += (
                f'<div data-pose="{pose}"{" hidden" if i else ""}>'
                + figure(f"matrix/{c}-{pose}.webp", f"{label} · {note}")
                + "</div>"
            )
        gallery.append((label, desc))
    picker = (
        '<div class="mode" role="group" aria-label="Pane content">'
        + "".join(
            f'<button aria-pressed="{str(i == 0).lower()}" data-view="{key}">{h(label)}</button>'
            for i, (key, (label, _)) in enumerate(VIEWS.items())
        )
        + "</div>"
    )
    add(
        "gallery",
        "Workspace gallery",
        "Change the host or change the panes.",
        "Choose a scene, then step through the toolkits. The scene stays selected. Enlarge any of the 45 unedited 1344 × 900 captures. The upper-right square is a timing marker, not product UI.",
        picker
        + tabs("host", gallery)
        + "<p>Only the first scene uses each toolkit’s own transcript layout. The other two intentionally share guest pixels. The Pi page prints bridge values; its narrow test controls belong to the upstream fixture.</p>",
    )

    add(
        "render",
        "Rendering",
        "What does a richer pane cost?",
        "Milliseconds, lower is faster. Host start ends at the first visible marker. Gents start adds a separate Electron controller and two isolated pages to the already running host. Each move column is the median of the same eight widths.",
        by_display(
            "timings",
            [
                "Host",
                "Start",
                "Gents start",
                "Text move",
                "Guest move",
                "Text key",
                "Guest key",
            ],
            lambda r: [
                r["first_ms"],
                r["guest_first_ms"],
                brief(r["native_control"]["ms"]),
                brief(r["guest_drag"]["ms"]),
                brief(r["native_keys"]),
                brief(r["guest_keys"]),
            ],
        )
        + f"<p>Two opaque RGBA panes alone require <b>{payload:,} bytes</b> per update. At 60 full updates per second that is {payload * 60 / 2**20:.1f} MiB/s for one copy, before headers, conversion or upload. That is an estimate, not achieved throughput. The first structured frame carried {runs[0]['native_bytes']:,} bytes including terminal and chrome.</p>"
        + caution(
            "The host marker may precede other pixels. Five-key medians include a 20 ms synthetic hold. Guest keys additionally cross IPC, wait for the edited draft, animation frames and a correctly sized offscreen paint. These are not physical input-to-photon figures.",
            "Native text is a projection, not a second implementation of every Gents feature. Full-frame copying is a common baseline, not a requirement. Compare damage rectangles, shared textures and native surfaces before budgeting production rendering.",
        ),
    )

    add(
        "pressure",
        "Terminal load",
        "Move the split while two shells flood.",
        "Four real Vim/Codex pairs stay open. Two independent producers write numbered lines in batches of 100 until the 96th resize. Both must drain. A separate PTY generated 100,000 lines; only twelve visible rows cross the history boundary per seek.",
        by_display(
            "pressure-lanes",
            [
                "Host",
                "96 moves · median ms",
                "Slowest ms",
                "Lines sent",
                "History rows",
                "24 seeks · median ms",
                "4 drafts",
            ],
            lambda r: [
                brief(r["native_drag"]["ms"]),
                max(r["native_drag"]["ms"]),
                f"{sum(r['native_drag']['drained']):,}",
                f"{r['history']:,}",
                brief(r["seek_ms"]),
                "Retained" if r["jobs_preserved"] else "Lost",
            ],
        )
        + "<p>Line totals measure exposure, not capacity: slower moves keep the producers running longer. Readers verify each producer’s final counter, not every intermediate paint. The Rust owner is shared across a batch, not restarted for each candidate. Terminal jobs receive different local text; none receives Enter. The shell and editor are real; the collaboration test is input isolation, not four generating models.</p>",
    )

    errors = [
        max(r[key + "_error"])
        for key in ("initial", "resize", "roam", "recovered", "rebind")
        for r in runs
    ]
    add(
        "recovery",
        "Faults & memory",
        "Lose a renderer, not a conversation.",
        "Process-tree PSS in MiB, excluding the Rust owners. First the toolkit alone; then its own cost while displaying images. Guest columns measure a separate process tree with two Gents pages, then the Pi fixture added while the second composer stays resident.",
        by_display(
            "costs",
            [
                "Host",
                "Text host",
                "Image host",
                "Gents × 2",
                "With Pi",
                "Pi ready ms",
                "Recover ms",
                "Rebind ms",
            ],
            lambda r: [
                r["host"]["pss_mib"],
                r["guest_host"]["pss_mib"],
                r["renderers"]["pss_mib"],
                r["three_pages"]["pss_mib"],
                r["roam_ms"],
                r["recover_ms"],
                r["rebind_ms"],
            ],
        )
        + bullets(
            [
                "Park hides both panes and invalidates their writer grants. A deliberately late write fails; a typed key changes no job. Recover reacquires input without restarting the two pages.",
                "Kill just the first guest renderer. Require a new process ID, the same sibling ID, both exact drafts and unchanged terminal output. Edit both again, return to structured mode, then type in the original Vim process.",
                f"Compare both interior rectangles with their source pixels at five checkpoints. Worst mean absolute RGB error: {max(errors):.3f} on a 0–255 scale; acceptance requires less than 2. This tests placement, not whether the source itself is correct.",
            ]
        )
        + caution(
            "Rebind is a renderer replacement, not a host restart. Drafts are scoped to the local actor and device in memory. Disk durability, OS reboot, secrets, AT-SPI interaction, GPU memory and cold installation remain separate tests."
        ),
    )

    def present(value):
        return "Found" if value else "—"

    add(
        "access",
        "Accessibility",
        "Pixels did not carry the words.",
        "A desktop-wide AT-SPI snapshot looked for the project name, an actual prompt fragment and Vim’s TRAILS token. A missing token is a failed discovery in this adapter, not proof the toolkit cannot expose it.",
        by_display(
            "reader",
            [
                "Host",
                "Nodes",
                "Rail",
                "Prompt",
                "Vim",
                "Focused",
                "Image prompt",
                "Unknown¹",
            ],
            lambda r: [
                r["access"]["nodes"],
                *[present(r["access"][k]) for k in ("rail", "prompt", "terminal")],
                r["access"]["focused"],
                present(r["guest_access"]["prompt"]),
                r["guest_access"]["unknown"],
            ],
        )
        + f"<p>All three text checks on both paths: <b>{h(', '.join(both))}</b>. ¹ Unreadable nodes in the guest snapshot. A page can be present without an accessible editor. A tree can also leak hidden text: the Qt control had to clear inactive labels, not just hide them.</p>"
        + "<p>Release gate: navigate from the rail to a named pane, select and read an exact range, compose using an IME, park and reopen without announcing another user’s draft. Repeat with Orca, VoiceOver and NVDA, including zoom, high contrast and non-Latin scripts.</p>",
    )

    pi = sdk["pi"]
    add(
        "contract",
        "Cooperative apps",
        "A draft grant is not a terminal grant.",
        "The trusted host chooses a binding and the capability. A Gents component can request its own projected data and private draft. The Pi bridge knows a route and viewport, not a shell or an agent credential.",
        tabs(
            "protocol",
            [
                ("Gents · draft", bullets(sdk["gents"]["checks"])),
                ("Pi Roam · route", bullets(pi["checks"])),
            ],
        )
        + f"<p>Independent replay: Bun {h(sdk['bun'])} and {h(pi['browser'])}. Pi revision {pi['revision'][:10]} · protocol v{pi['version']} · {pi['pageMessages']} page messages, {pi['hostMessages']} host messages and {pi['routeKeys']} route cases. The Firefox replay uses two origins in a loopback-only namespace. The full matrix uses the same fixture in a sandboxed Electron page.</p>"
        + "<p>Keep Terminal → Gents independent. Use “Open in Gents” for account setup or advanced management. For non-cooperating tools offer an external launch, not reparenting or synthesized input into a guessed window.</p>",
    )

    packages = data["packages"]

    def package(c):
        p = packages[c]
        client = ports["clients"][c]
        target = client["targets"]
        return [
            NAMES[c],
            f"{p['archive_bytes'] / 1024:,.1f}",
            len(p.get("direct_libraries", [])) or "—",
            target["linux"]["method"],
            *[target[m]["count"] for m in ("linux", "macos", "windows")],
        ]

    add(
        "platforms",
        "Platform evidence",
        "A resolved graph is not a release.",
        "Each Linux adapter was archived, extracted, hash-checked and run from that extraction. The archives exclude shared services, toolkit runtimes, fonts, drivers and interpreters. Only Linux ran. macOS arm64 and Windows x64 are dependency checks, not native builds.",
        table(
            ["Adapter", "Archive KiB", "ELF libs", "Evidence", "Linux", "Mac", "Win"],
            [package(c) for c in NAMES],
        )
        + "<p>Counts use the evidence method in that row. One published runtime archive does not mean one dependency. Direct ELF libraries exclude transitive and dynamically loaded code.</p>"
        + bullets(list(ports["methods"].values()))
        + "<h3>Distribution and license review</h3>"
        + table(
            ["Client", "Declared terms", "What to check"],
            [
                [
                    NAMES[c],
                    ports["clients"][c]["license"],
                    ports["clients"][c]["packaging"],
                ]
                for c in NAMES
            ],
        )
        + "<h3>Unmet native gates</h3>"
        + tabs(
            "platform",
            [
                ("macOS", bullets(ports["targets"]["macos"]["blockers"])),
                (
                    "Windows",
                    bullets(
                        ports["targets"]["windows"]["blockers"]
                        + [
                            b
                            for c in NAMES
                            for b in ports["clients"][c]["targets"]["windows"][
                                "blockers"
                            ]
                        ]
                    ),
                ),
            ],
        )
        + "<p>Also require real GPU fallback, native Wayland, signed install → upgrade → rollback, clean removal, retained session identity and no inherited write grant. Review upstream licenses and bundled assets separately; this is not legal clearance.</p>",
    )

    soak = data["resident"]
    snapshot = ""
    if soak:
        state = "Finished" if soak["events"].get("finish") else "Partial snapshot"
        snapshot = f"<h3>Separate resident monitor · {state}</h3><p>{soak['events']['sample']:,} samples across 15 earlier presenter processes at a requested {soak['interval']} s interval. Last event at {soak['seconds'] / 3600:.2f} of {soak['requested'] / 3600:.0f} requested hours; {soak['events'].get('failure', 0)} failure events. This monitor exercises remapping and keyboard input. It does not measure the integrated guest workload.</p>"
    add(
        "methods",
        "Replay",
        "What to repeat before deciding.",
        "Linux x86-64, unit scale, a dedicated GL Weston/XWayland display and a separate Xvfb display. The GPU path verifies the display renderer, not hardware acceleration in every widget. Release Rust builds use opt-level 2; C++ uses -O2. Java and Python use their installed runtimes.",
        snapshot
        + "<p>One completed journey per client per path, opposite orders, concurrent on one workstation. Marker polling, cache state, shared pages, JVM warmup and compositor cadence affect the measurements. Use the JSON export for every timing, package digest, upstream reference and platform probe.</p>"
        + details(
            "Replay from the Gentrix checkout · prerequisites in research/desktop-trial.md",
            (HERE / "build.sh").read_text() + "\n" + (HERE / "run.sh").read_text(),
        )
        + "<p>Before selecting a toolkit, repeat with real screen readers and input methods, a sustained GPU workload, a signed installer on each target and a rebooted owner. Compare equivalent host functionality, not only the lightest adapter archive.</p>",
    )
    return document(
        "Workspace matrix",
        "One desk.<br>Fifteen hosts.",
        "Two Gents panes, four terminal agents and a Pi Roam bridge. Change the renderer, move the split and crash a guest without losing the work.",
        parts,
        chapters,
        data,
        [
            ("15", "Desktop clients"),
            ("30", "Linux journeys"),
            ("45", "Workspace captures"),
            ("1", "Native OS tested"),
        ],
        figure(
            "matrix/slint-embedded.webp",
            "Slint · two upstream Gents composers above live Vim. Local fixtures; sending disabled.",
        ),
        css=CSS,
        script=SCRIPT,
    )
