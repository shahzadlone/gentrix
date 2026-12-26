"""A toolkit decision is a conjunction of capabilities, not a synthetic total score."""

import base64
from html import escape
import json
from statistics import median

from next.report import details, section
from ..report import ARMS, ROOT, cards, p95, panels, read
from ..compaction import report as stores
from ..mixedload import report as guests
from ..returnpath import report as returns
from ..semantic import report as speech

HERE = ROOT / "controls"
MODES = {
    "start": "Source",
    "inbox": "Inbox",
    "wide": "Iris + resize",
    "park": "Park",
    "return": "Recover",
}
PROFILE = {
    "egui": "AccessKit",
    "gpui": "Focus patch",
    "slint": "Focus patch",
    "vizia": "Patched toolkit",
    "dioxus": "Patched toolkit",
    "swing": "ATK bridge",
}
TRAVERSAL = {
    "egui": "alt-traversal",
    "gpui": "keys-traversal",
    "slint": "keys-traversal",
    "dioxus": "dioxus-traversal",
    "vizia": "vizia-traversal",
}
INTERRUPT = {
    "egui": "alt-interrupt",
    "gpui": "keys-interrupt",
    "slint": "keys-interrupt",
    "dioxus": "dioxus-interrupt",
    "vizia": "vizia-interrupt",
}


def counts(run):
    return tuple(
        sum(
            s.get("visible_ms") is not None and s.get("reverse", False)
            for s in run[k]["steps"]
        )
        for k in ("keyboard", "action")
    )


def completed(run):
    return tuple(
        sum(bool(s.get("complete")) for s in run["interrupt"] if s["mode"] == k)
        for k in ("pointer", "assistive")
    )


def seen(runs, rate):
    return sum(len(b["seen"]) for r in runs for b in r["bursts"] if b["rate"] == rate)


def display(v):
    return "—" if v is None else f"{v:.2f}"


def pair(values):
    return " · ".join(str(v) for v in values)


def gates(data, name):
    prior = data["prior"][name]
    # Only a profile with an identical opt-in build in both measuring passes can replace a timing.
    runs = [
        data[k][name]
        for k in (
            ("alt-repaint", "alt-variants")
            if name == "egui"
            else ("forward", "reverse")
        )
    ]
    traversal = data[TRAVERSAL.get(name, "traversal")][name]
    intervention = data[INTERRUPT.get(name, "interrupt")][name]
    return {
        "fit": all(status == "pass" for status in prior["fit"].values()),
        "linux": bool(prior["wayland"]),
        "night": prior["endurance"]["event"] == "finish",
        "rich": prior["visible"] == 120,
        "controls": counts(traversal) == (2, 6) and completed(intervention) == (4, 4),
        "unpatched": name not in ("dioxus", "vizia"),
        "fast": seen(runs, 120) == 60,
        "rust": name
        in {
            "dioxus",
            "iced",
            "gpui",
            "slint",
            "vizia",
            "rune",
            "egui",
            "floem",
            "freya",
        },
    }


def decision(data, checks, table):
    filters = {
        "fit": "Windows + Mac fit",
        "linux": "Native Wayland scale",
        "night": "Nine-hour survival",
        "rich": "60/s workspace trace",
        "controls": "Keyboard + active controls",
        "unpatched": "No toolkit source edits",
        "fast": "120/s control trace",
        "rust": "Rust client only",
    }
    buttons = "".join(
        f'<label><input type="checkbox" value="{key}" {"checked" if key != "rust" else ""}>{label}</label>'
        for key, label in filters.items()
    )
    rows = []
    for n, label in ARMS.items():
        p = data["prior"][n]
        rows.append(
            [
                label,
                PROFILE.get(n, "Reference"),
                *p["fit"].values(),
                p["wayland"] or "—",
                p["endurance"]["event"],
                p["visible"],
                "yes" if checks[n]["controls"] else "no",
                "yes" if checks[n]["fast"] else "no",
            ]
        )
    return (
        cards(
            [
                (
                    "Rust desktop",
                    "egui + AccessKit",
                    "Lead the next full workspace build. Fast small updates, direct GPU work and accessible actions. Keep software rendering in the budget.",
                    False,
                ),
                (
                    "Independent control",
                    "Qt Widgets",
                    "Keep a second implementation for input and CPU comparisons. Different licensing and integration costs. This is not Qt Quick.",
                    False,
                ),
                (
                    "Rust without a GPU",
                    "Freya",
                    "Strong alternative at 60 offers/s. Its software path costs far less CPU here than emulated GL. It shows fewer distinct 120/s positions.",
                    False,
                ),
                (
                    "Local durability",
                    "SQLite WAL",
                    "Keep the Rust session owner separate. Use small mutable records and pack checkpoints. Compare DefraDB.rs where peer replication is needed.",
                    False,
                ),
            ]
        )
        + "<h3>Which requirements change the answer?</h3><p>Toggle a constraint to see the intersection. Start with both operating systems, Linux scale changes, long-lived sessions, usable controls and every observed update in two different workloads. The 120/s test is a deliberately demanding preference, not a shipping requirement. Remove it to see the 60/s alternatives.</p>"
        + f'<fieldset id="criteria"><legend>Require evidence for</legend><div class="checks">{buttons}</div><div class="switch"><button id="show-all">Show all 16</button><button id="shortlist">Reset criteria</button></div><output id="survivors" aria-live="polite"></output></fieldset>'
        + '<div id="comparison">'
        + table(
            [
                "Client",
                "Control build",
                "Win",
                "Mac",
                "Wayland",
                "9 h",
                "Scene /120",
                "Operate",
                "120/s",
            ],
            rows,
        )
        + "</div>"
        + "<p><strong>Evidence across builds, not one certified binary.</strong> Win and Mac are prior hosted 896 × 600 integrated fit tests. A non-pass names the failing step. Wayland requires six correct samples at three scales; “enabled” required a rebuild. Night is the separate isolated terminal run. Scene is a shared rich workspace at 60 offers/s with stale frames discarded. Operate requires two keyboard steps, six assistive steps and four each of pointer and assistive interruptions in the pointer-first run. The last column requires all 60 positions at 120 offers/s across two orders.</p>"
        + "<p>Timing uses reference builds except for egui, where the same AccessKit build also ran both orders. Custom focus wiring and toolkit forks are named explicitly; no claim that timings carry across those edits. Rust means the client implementation, not every dependency. No filter establishes physical presentation, native editing, shipping rights or user preference.</p>"
        + "<h3>Why these two?</h3><p>Both can keep a tiny animation current while controls remain usable. egui fits the Rust preference and leaves visual design in our hands. It needs deliberate focus semantics, text integration and a cheap fallback. Qt Widgets sets a demanding CPU and command-response target without relying on a GPU for the same scene. Keep Qt Quick as a distinct animation reference. Do not ship a second frontend just for failover.</p>"
        + "<p>Freya and GTK 4 survive the default screen without the 120/s condition. Slint is especially economical here but needed keyboard work and missed Windows fit. Iced drew every reference position yet had no discoverable Park action. Rune needs an event-wake fix. GPUI needs a reliable pointer path during redraw. Fast Tk results do not supply native Wayland or accessibility. A working custom patch is still code we would own.</p>"
    )


def explorer(data):
    def switch(key, items, initial, caption):
        return (
            f'<div class="switch" role="group" aria-label="{caption}">'
            + "".join(
                f'<button data-{key}="{value}" aria-pressed="{str(value == initial).lower()}">{escape(label)}</button>'
                for value, label in items.items()
            )
            + "</div>"
        )

    assets = "".join(
        f'<span hidden data-shot="{file}" data-src="data:image/webp;base64,{base64.b64encode((HERE / "images" / file).read_bytes()).decode()}"></span>'
        for file in sorted(
            {path for poses in data["images"].values() for path in poses.values()}
        )
    )
    return (
        '<div id="native-explorer">'
        + assets
        + switch("client", ARMS, "egui", "Client")
        + switch("step", MODES, "start", "Workspace state")
        + '<figure><button aria-label="Enlarge"><img alt="Native workspace"></button><figcaption aria-live="polite"></figcaption></figure>'
        + switch(
            "hz",
            {rate: f"{rate} offers/s" for rate in [30, 60, 120]},
            120,
            "Cursor update rate",
        )
        + '<div id="sample-frames" aria-hidden="true"></div><output id="sample-label" aria-live="polite"></output></div>'
        + "<p>Change client without losing the selected step. These are real, lossless captures from the forward reference run, not the optional builds. Enlarge to inspect the text. The strip shows the first burst at the selected rate from the same run, not a time scale or part of that screenshot. A dash means no separate observation. The driver did not feed a shared bitmap to any client.</p>"
        + "<p>Each application built its own sidebar, agent rows, two panes, controls and shelf. Typography and control implementations differ. The sample shell text and conversation are fixed, not processes. There is no browser or terminal emulator in this fixture. The separate guest and keeper experiments below use real processes. These fixtures do not change the product design or labels.</p>"
    )


def speed(data, table):
    latency = []
    costs = []
    soft = []
    state = []
    dwell = []
    windows = []
    for n, label in ARMS.items():
        a, b, s = (data[k][n] for k in ("forward", "reverse", "software"))
        cmds = a["keys"] + b["keys"]
        bursts = a["bursts"] + b["bursts"]
        under = [
            stamp - start
            for run in bursts
            for start, stamp in zip(run["keys"], run["observed"])
        ]
        latency.append(
            [
                label,
                display(median(cmds)),
                display(p95(cmds)),
                display(p95(under)),
                len(under),
                *[seen([a, b], r) for r in (30, 60, 120)],
            ]
        )
        costs.append(
            [
                label,
                round(a["first_ms"]),
                round(b["first_ms"]),
                a["resources"]["pss_mib"],
                a["idle"]["cpu_ms"],
                a["active"]["cpu_ms"],
                display(a["active"]["gpu_ms"]),
                round(a["active"]["duration_ms"]),
            ]
        )
        soft.append(
            [
                label,
                display(p95(s["keys"])),
                s["resources"]["pss_mib"],
                s["active"]["cpu_ms"],
                seen([s], 120),
            ]
        )
        state.append([label, *a["changes"].values(), a["key_scene_px"]])
        pulses = data["keys"][n]["pulses"]
        stats = []
        for hold in (0, 20):
            good = [t for h, t, _ in pulses if h == hold and t is not None]
            stats.extend([len(good), display(p95(good))])
        dwell.append([label, *stats])
        groups = []
        for cohorts in [("held", "heldReverse"), ("profile-crowd", "profile-opposite")]:
            events = [e for key in cohorts for e in data[key][n]["visits"]]
            groups.extend(
                [
                    sum(e[3] and e[4] is not None for e in events),
                    display(p95([e[1] for e in events])),
                    display(p95([e[4] for e in events if e[4] is not None])),
                ]
            )
        windows.append([label, *groups])
    return (
        panels(
            "instrument",
            [
                (
                    "Input + motion",
                    table(
                        [
                            "Client",
                            "Quiet p50",
                            "Quiet p95",
                            "Moving p95",
                            "Keys /24",
                            "30 /60",
                            "60 /60",
                            "120 /60",
                        ],
                        latency,
                    )
                    + "<p>Milliseconds from key injection to a visible color marker, nearest-rank p95. Quiet: 24 selection changes per order. Moving: two selections within each burst of 15 cursor steps, two bursts at each rate per order. The last columns count distinct observed cursor positions, not frames per second. Rune timed out resetting the playhead in the reverse run: only 45 opportunities per rate in its completed bursts. Incomplete work is not extrapolated.</p>",
                ),
                (
                    "Resources",
                    table(
                        [
                            "Client",
                            "Start →",
                            "Start ←",
                            "PSS MiB",
                            "Idle CPU",
                            "Active CPU",
                            "DRM gfx",
                            "Wall",
                        ],
                        costs,
                    )
                    + "<p>Milliseconds except proportional memory. Start is process creation to the first detected accent, not a cold boot. Other columns are the forward pass. CPU is process-tree time over 1.05 s idle or the six bursts. DRM graphics-engine deltas count matching client handles, not total device utilization. A dash means no matched counter. Host acceleration does not mean every toolkit rendered on the GPU.</p>",
                ),
                (
                    "Software",
                    table(
                        [
                            "Client",
                            "Quiet p95 ms",
                            "PSS MiB",
                            "Active CPU ms",
                            "120 /30",
                        ],
                        soft,
                    )
                    + "<p>One Xvfb pass with software GL and Vulkan requested. Compare CPU cost as well as response: emulating a GPU is very different from a raster renderer. Small samples on one machine; do not treat a few tenths of a millisecond as a ranking.</p>",
                ),
                (
                    "Layout",
                    table(
                        [
                            "Client",
                            "Inbox",
                            "Iris",
                            "Resize",
                            "Park",
                            "Return",
                            "Reset",
                            "Key",
                        ],
                        state,
                    )
                    + "<p>Changed pixels with any channel difference ≥24 in the relevant region. Return compares the pane body before and after parking. Reset also undoes the theme, split and Inbox; button focus and hover may differ. Key is the first selection change outside the timing strip. The drawings update different areas, so this is a functional witness, not equal pixel work.</p>",
                ),
                (
                    "Key duration",
                    table(
                        ["Client", "Instant /64", "p95 ms", "20 ms /64", "p95 ms"],
                        dwell,
                    )
                    + "<p>Four blocks of 32, alternating ABBA or BAAB. A zero hold sends press and release together; 20 ms is the target hold, not added to the measured start time. Rune missed one zero-hold deadline. Without another press the marker appeared 5.557 ms after pointer motion. The CPU-only Rune control had 128/128 responses. This suggests a wake issue, not proven loss of a keystroke. Never retry a destructive action on this signal.</p>",
                ),
                (
                    "Window switching",
                    table(
                        [
                            "Client",
                            "Base /32",
                            "Show p95",
                            "Key p95",
                            "Edited /32",
                            "Show p95",
                            "Key p95",
                        ],
                        windows,
                    )
                    + "<p>Sixteen overlapping windows on one accelerated seat. Set a unique cursor position for each, cover for 2.5 seconds, then rotate the first window each round. Require focus and the correct pixels before a selection key. Show is elapsed ms to both, Key starts then. The edited roster uses AccessKit egui, Slint and GPUI keyboard patches, and synchronized Swing. Each order gives every client eight instant and eight 20 ms selection holds.</p>"
                    + "<p>Earlier zero-hold setup stopped during Rune addressing after eight ready windows. The reverse order reached all windows but one Floem selection had no visible response within one second. The paired table uses a 20 ms hold only for address setup. Those clean runs do not erase the earlier failures. No invented address or automatic key replay.</p>",
                ),
            ],
        )
        + "<p>All probes use private X displays. Accelerated Xwayland under headless Weston and Xvfb do not measure monitor scan-out. The controller samples one small strip with a 0.7 ms sleep between reads, including server and scheduling costs. A skipped position could be input coalescing, rendering or observation. Two orders are a sensitivity check, not statistical independence. Some other experiments ran concurrently.</p>"
    )


def activation(d, table):
    rows = []
    traffic = []
    variants = []
    for n, label in ARMS.items():
        tree = d["actions"][n]["tree"]
        v = TRAVERSAL.get(n, "traversal")
        rows.append(
            [
                label,
                tree["nodes"],
                ", ".join(tree["actions"]) or "—",
                pair(counts(d["traversal"][n])),
                PROFILE.get(n, "—"),
                pair(counts(d[v][n])) if v != "traversal" else "—",
            ]
        )
        base = d["interrupt"][n]
        reverse = d["assist-first"][n]
        alt = INTERRUPT.get(n, "swing-interrupt" if n == "swing" else None)
        traffic.append(
            [
                label,
                pair(completed(base)),
                pair(completed(reverse)),
                pair(completed(d[alt][n])) if alt else "—",
                pair(completed(d["profile-assist"][n]))
                if n in d["profile-assist"]
                else "—",
            ]
        )
    for n, tag, left, right in [
        ("egui", "AccessKit", "alt-repaint", "alt-variants"),
        ("slint", "FemtoVG", "alt-repaint", "alt-variants"),
        ("iced", "wgpu", "alt-iced", "alt-iced-reverse"),
        ("swing", "Repaint sync", "swing-sync", "swing-reverse"),
    ]:
        for profile, x, y in [("Reference", "forward", "reverse"), (tag, left, right)]:
            a, b = d[x][n], d[y][n]
            variants.append(
                [
                    ARMS[n],
                    profile,
                    display(p95(a["keys"] + b["keys"])),
                    seen([a, b], 120),
                    a["resources"]["pss_mib"],
                    a["active"]["cpu_ms"],
                    display(a["active"]["gpu_ms"]),
                ]
            )
    return (
        "<h3>Find it. Activate it. Find the reverse action.</h3>"
        + table(
            ["Client", "Nodes", "Actions found", "Keys · AT", "Option", "Keys · AT"],
            rows,
        )
        + "<p>First, inspect a fresh reference tree for names and invokable controls without an extra Java bridge. Then launch a new process for each route. Keyboard: find a named focused target within eight Tabs, press Space, recover the same way (2). Assistive: invoke exactly one matching AT-SPI Action in three park/recover pairs (6). Each step must visibly change the pane and expose a unique reverse action. A missing AT target does not prove that blind keystrokes are impossible.</p>"
        + "<p>Traversal enables the Java ATK wrapper for Swing; its result is in the first pair. A separate 350 ms sample saw the parked image even after Recover was accepted. Waiting for the actual image, bounded at 1.5 seconds, passed. Qt accessibility was enabled and Electron requested the renderer accessibility tree. This is Linux AT-SPI, not VoiceOver or Windows UI Automation.</p>"
        + "<p>egui needed the AccessKit feature. GPUI and Slint needed explicit focus and keyboard behavior. In the Vizia experiment the patched build advertised Click and forwarded focus. In Dioxus Native the patch connected accessible names, actions and focus to the DOM. Those last two are research forks, not stock results. Node count is not a quality score.</p>"
        + "<h3>Park while the cursor is moving</h3>"
        + table(
            [
                "Client",
                "Pointer first",
                "AT first",
                "Option · P first",
                "Option · AT first",
            ],
            traffic,
        )
        + "<p>Each cell is <strong>pointer · assistive</strong>, out of four each, in either order. Begin with a wide split. Start an action at offer four of 15 at 60/s. Require both a visible pane change and the final cursor position, then recheck the body after 100 ms. End a sequence on disagreement, so zero may mean an unavailable or unreached action. The second run reverses both launch and input order. AT calls and pixel reads can delay offers. See the raw timestamps.</p>"
        + "<p>GPUI reached position 15 without a visible parked body on the overlapping click. Swing parked but reached only position 14. In the reverse run both completed the assistive sequence first. The focus and flush changes did not clear the pointer case. In production, keep gesture ownership stable across a rebuild and acknowledge layout and ordered input separately.</p>"
        + "<h3>Change one build decision</h3>"
        + table(
            [
                "Toolkit",
                "Profile",
                "Quiet p95 ms",
                "120 /60",
                "PSS MiB",
                "CPU ms",
                "DRM ms",
            ],
            variants,
        )
        + "<p>Two combined orders for response and positions; first listed pass for resources. A positive DRM delta appeared for the Slint and Iced alternatives but neither showed more distinct 120/s positions than its reference. Swing’s explicit Toolkit.sync after repaint removed most isolated waiting without a busy timer. Do not attribute a small difference in two egui runs to AccessKit itself.</p>"
    )


REPLAY = """# From the Gentrix repository, in the existing desktop lab environment.
# Rust/Cargo, C++20, JDK 21, Qt 6 Widgets + Quick, GTK 4, GLFW,
# Electron (TRIAL_ELECTRON), Dear ImGui (IMGUI_ROOT), Tk, Skia archives
# FREYA_SKIA / VIZIA_SKIA, Weston GL, Xwayland, Xvfb, xauth, glxinfo,
# Xlib, Pillow, D-Bus / AT-SPI, HISTORY_LAVAPIPE set to the software ICD.
# ATK_LIB: Arch Java ATK wrapper 0.44.0-2 lib directory, with libatk-wrapper.so
# and jvm/java-21-openjdk/lib/java-atk-wrapper.jar. Use a dedicated test user.
set -eu
r=$(mktemp -d); c=lab/desktop/engineering/controls
export NATIVE_CACHE=$r/cache CARGO_BUILD_JOBS=1
export CARGO_PROFILE_RELEASE_OPT_LEVEL=2 RUSTFLAGS='-C codegen-units=16'
bash "$c/build.sh" "$r/base"
# Leave :755 and :845 unused. Each run creates a fresh private home and bus.
# A client timeout is a negative result. Continue the independent cohorts.
bash "$c/run.sh" "$r/base" "$r/native" || echo 'Inspect incomplete cohorts'
bash "$c/followup.sh" "$r/base" "$r" "$ATK_LIB" || echo 'Inspect variant logs'
# In a disposable checkout only: refresh the fixture archive, then render.
python3 -B "$c/collect.py" "$r"
python3 -B lab/desktop/publish.py"""


def controls(document, table, figure, bullets):
    d = read("controls")
    checks = {name: gates(d, name) for name in ARMS}
    evidence = {"names": ARMS, "controls": d, "gates": checks}
    for folder in ("returnpath", "mixedload", "semantic", "compaction"):
        evidence[folder] = {
            file.stem: json.loads(file.read_text())
            for file in sorted((ROOT / folder).glob("*.json"))
        }
    chapters = {
        "decision": (
            "Decision",
            "Build the Rust client first",
            "Choose an engineering lead, not a permanent dependency. Test the recommendation by changing one requirement at a time.",
            decision(d, checks, table),
        ),
        "studio": (
            "Visual comparison",
            "Same task, sixteen implementations",
            "Inspect what each toolkit actually drew. The controls are independent, not sixteen frames pasted into different windows.",
            explorer(d),
        ),
        "speed": (
            "Motion and cost",
            "How soon did the change appear?",
            "Compare isolated typing, motion, software fallback and returning to one of sixteen open windows.",
            speed(d, table),
        ),
        "operate": (
            "Control access",
            "A label is not an action",
            "A tree can contain dozens of nodes without one usable Park button. A successful API call can leave the previous picture visible.",
            activation(d, table),
        ),
        "ownership": (
            "Input ownership",
            "A held key belongs to its first window",
            "Return to running shells, force stale handoffs, interrupt the presenter and keep real repeated letters.",
            returns.section(table, bullets),
        ),
        "speech": (
            "Speech and IME",
            "Read what will actually be sent",
            "Test composition, edits and spoken results. A candidate window appearing is not evidence of the intended commit.",
            speech.section(table, bullets),
        ),
        "guests": (
            "Guest survival",
            "Keep the session, replace the view",
            "A live shell, browser and composer must agree on what survived eviction and loss of their broker.",
            guests.section(table, bullets),
        ),
        "storage": (
            "Local and peer data",
            "Optimize the data shape first",
            "Compare indexed local recovery with portable reconstruction and peer exchanges. A replica is not a running terminal.",
            stores.section(table, bullets),
        ),
        "method": (
            "Replay",
            "The next integration gate",
            "Use the same application contract across independent views. Do not turn these measurements into a release sign-off.",
            bullets(
                [
                    "Rust keeper owns PTYs, ordered commands, generation checks and exact-once admission. A view gets a revocable lease, never a second implicit writer. On reconnect verify durable state, a fresh frame and input readiness.",
                    "Put libghostty-vt, the selected text control and real guest panes in the same build as egui + AccessKit. Keep Qt Widgets as the comparison. Retest native text editing, IME candidate navigation, graphics and assistive technology on each target OS.",
                    "Animate the last committed layout, not session ownership. Drop stale cursor work; never discard user text. Offer reduced motion. A parked tab is not a terminated job.",
                    "Physical mixed-density unplug and reconnect remain unmeasured. Re-run with two physical outputs and an active composition. Check the draft, pointer coordinates, focus, actual visibility and scale after returning. No virtual seat can close that gate.",
                    "This is a prototype choice, not license clearance. Review toolkit redistribution, fonts, linked dependencies and delivery obligations before release. Keep the fallback and feature flags explicit in the build manifest.",
                ]
            )
            + details("Replay the native controls and options", REPLAY)
            + "<p>All data · JSON contains the observed traces, option runs, prior gate extracts and companion study receipts. Timings are local observations, not claims about other devices. The original isolated terminal, Wayland, workspace and platform reports retain the full prior experiments. Do not publish private logs or real credentials.</p>",
        ),
    }
    parts = [
        section(i, key, title, lead, body)
        for i, (key, (_, title, lead, body)) in enumerate(chapters.items(), 1)
    ]
    return document(
        "Native controls",
        "Native controls",
        "Which desktop can respond to a key, redraw a workspace and give control back safely? Compare real toolkit controls, then trace the session beneath them.",
        parts,
        {k: v[0] for k, v in chapters.items()},
        evidence,
        [
            ("15 + 1", "Candidates · Qt Quick separate"),
            ("80", "Captured workspace states"),
            ("2,048", "Reference dwell probes"),
            ("512", "Resident shell returns"),
        ],
        figure(
            "engineering/controls/images/egui-wide.webp",
            "egui · Iris, agent Inbox and resized workspace. Select to enlarge.",
        ),
        css=(ROOT / "book.css").read_text() + (HERE / "compare.css").read_text(),
        script=(ROOT / "book.js").read_text() + (HERE / "compare.js").read_text(),
    )
