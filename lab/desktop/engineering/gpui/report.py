"""Keep native control, full-scene, and terminal transport evidence separate."""

import json
from pathlib import Path
from statistics import median

from ..controls.report import completed, counts, seen
from ..report import cards, gallery, page, panels, p95, read

HERE = Path(__file__).parent
IMG = "engineering/gpui/images/"
LABELS = {
    "stock": "GPUI 0.3.0",
    "upstream": "GPUI pre · registry",
    "vendor": "GPUI pre · Herdr tree",
    "adapter": "GPUI · app gesture",
    "localpatch": "GPUI · toolkit edit",
    "cadence": "App gesture + timer",
    "egui": "egui + AccessKit",
    "guard": "egui + input guard",
    "qt": "Qt Widgets",
}


def phone(table, rows):
    return (
        (HERE / "phone.html").read_text()
        + "<h3>The cost of waiting for home</h3>"
        + table(
            [
                "Added RTT",
                "Median echo",
                "Six serial keys",
                "New TCP connection + view",
                "Effects after lost reply",
            ],
            [
                (
                    f"{2 * r['one_way_ms']} ms",
                    f"{median(r['echo_ms']):.1f} ms",
                    f"{sum(r['echo_ms']):.0f} ms",
                    f"{r['reconnect_ms']:.0f} ms",
                    r["side_effects"],
                )
                for r in rows
            ],
        )
        + """<p>One Linux machine, four isolated delay profiles, one fresh Rust keeper and PTY per profile. A phone surrogate sent the six bytes of <code>printf</code> one at a time over TCP, waiting each time for matching shell output. This deliberately serial test prices waiting, not normal pipelined typing. Echo ends at received text, not glass. The local editor above is a design study, not a measured phone client.</p>
    <p>Return crossed a change of control. The keeper rejected the old writer, the unfinished line remained and the desktop cleared it explicitly. In a separate send we cut the response after the shell appended one byte. A fresh reader found the same shell and 132 × 40 grid; the independent file still held one byte. No retry. The new connection includes TCP setup and a fresh view, not pairing, encryption, device wake or a relay.</p>
    <p><strong>Decision:</strong> local editing for chat, reviews and explicit line composition; raw terminal input stays ordered and unpredicted. Never paint a speculative password, replay a tap or auto-send after wake. Open the exact pane as a reader, separate Take control from Fit terminal, and let the desktop keep its dimensions. A phone can remain useful even if the desktop app is closed, provided the host and keeper are reachable.</p>
    <p><strong>Still open:</strong> real iOS and Android, native keyboard and assistive tools, background eviction, Wi-Fi to cellular, loss and jitter, device revocation, locked or sleeping home computer, energy and data use. Fixed delay is not a measurement of anyone’s route.</p>"""
    )


def input_trials(table, data):
    rows = []
    for k, label in LABELS.items():
        d = data[k]
        rows.append(
            (
                label,
                f"{sum(r['ok'] for r in d['order'])} / 26",
                " + ".join(map(str, completed(d["pointer"]))),
                " + ".join(map(str, completed(d["assist"]))),
                " + ".join(map(str, counts(d["keyboard"]))),
            )
        )
    return (
        table(
            [
                "Implementation",
                "Release orders",
                "Pointer first · P + A",
                "AT first · P + A",
                "Keys + AT",
            ],
            rows,
        )
        + """<p>First column of results: twelve cases, forward and backward, plus two assistive takeovers. Next two: completed pointer (P) and AT-SPI (A) actions during cursor motion, up to 4 + 4 each. A failed sequence stops; zero can mean not reached. Last: two keyboard and six assistive actions with a visible result and reverse path on a separate seat. Not a screen-reader usability certification.</p>"""
        + panels(
            "press",
            [
                (
                    "Missed Park",
                    """<h3>Press → key → release</h3><p>Keep the mouse still. Even an unbound key between down and up made all three untreated GPUI builds miss Park. The other misses were a selection key, a cursor key and a key after pointer motion. Move two pixels <em>after</em> the key and activation returns. Input modality hides hover; using that same hover test at release throws away the pending click.</p><p>We changed the Gentrix control, not GPUI: arm the named action on down, check its current hitbox at physical release, cancel on drag, focus loss or competing activation, and retain the semantic click path. A one-line toolkit change ignoring keyboard modality at release also passed. Prefer the narrower fix: no global change to every control, no fork.</p>""",
                ),
                (
                    "Double action",
                    """<h3>Park fired, then Recover fired</h3><p>With the button held, AT-SPI invoked Park. Both egui trials showed the parked state before mouse-up and the live state after it. In the corrected build the semantic activation supersedes that press until release. Focus and the accessible identity stay intact. This is an application policy, not a finding about all egui apps.</p><p>Keep an action identity, target incarnation and owner generation through completion. Revalidate them when the command commits. The small fixture tests one mouse and a renamed control, not multi-touch, menu occlusion or pane replacement.</p>""",
                ),
                (
                    "Negative controls",
                    """<h3>Not every release should count</h3><p>Test plain hold, keys before and after, three kinds of intervening key, and both orders of key and small motion. Drag out, drag in, use the secondary button or release on a different control: no toggle. Sample the cursor as well as the label, before and after release. The separate moving test injects 15 cursor steps at 60/s.</p><p>The initial whole-window comparison falsely classified selection repaints. We discarded that pilot and calibrated on the invariant title strip against both live and parked references. Ambiguous samples abort. The evidence contains the corrected runs, not an inference from a successful dispatch.</p>""",
                ),
            ],
        )
    )


def performance(table, data):
    rows = []
    for k, label in LABELS.items():
        d = data[k]
        runs = [d["forward"], d["reverse"]]
        rows.append(
            (
                label,
                f"{p95(runs[0]['keys'] + runs[1]['keys']):.2f}",
                " / ".join(str(seen(runs, r)) for r in (30, 60, 120)),
                " / ".join(str(round(r["active"]["cpu_ms"])) for r in runs),
                round(d["software"]["active"]["cpu_ms"]),
                round(median(r["resources"]["pss_mib"] for r in runs), 1),
            )
        )
    return (
        table(
            [
                "Native fixture",
                "p95 ms",
                "30 / 60 / 120",
                "CPU ms · F / R",
                "Xvfb CPU ms",
                "PSS MiB",
            ],
            rows,
        )
        + """<p>Two orders on accelerated XWayland. Nearest-rank p95 from 48 isolated key-to-marker observations. Distinct positions sampled per offered rate, out of 60 across both orders. Process CPU over the burst sequence in each order, then a separate software-requested run. Median of the two accelerated proportional memory samples. These are small samples; differences of tenths of a millisecond do not rank frameworks.</p>
    <h3>Did we accidentally benchmark a 60 Hz clock?</h3><p>We asked Weston for 60 and 144 Hz. XRandR reported <strong>59.984 Hz both times</strong>. Each of the four GPUI variants tested there showed 16 of 30 positions at 120 offers/s on both seats. egui and Qt showed 30. GPUI's X11 refresh loop uses the reported mode. This comparison did not test a real high-refresh panel.</p>
    <p>A disposable Linux backend capped the app-gesture build’s interval at 4.167 ms. Visible positions rose from 32 to 35 of 60, but p95 worsened from 14.77 to 71.76 ms and software CPU rose from 690 to 2,450 ms. <strong>Reject the forced timer.</strong> Measure presentation feedback on real variable-rate displays before changing scheduling. The intervention is not a production setting or proof of a single bottleneck.</p>
    <p>egui's test configuration allows unsynchronized drawing. Fast readback can trade power or presentation quality for throughput. Qt used the least process CPU here. Neither the screenshot poller nor the rest of the desktop is included in client CPU.</p>"""
    )


def live(table, data):
    rows = []
    motion = []
    for k, label in LABELS.items():
        d = data[k]
        if "stage" in d:
            s = d["stage"]
            states = d["wayland"]["states"]
            frames = [r["frames"][0] for r in states]
            rows.append(
                (
                    label,
                    len(s["checks"]),
                    max(x[1] for x in s["checks"]),
                    s["echo_ms"],
                    d["live"]["return_ms"],
                    sum(f["matched"] for f in frames),
                    sum(f["pointer"] == [810, 246] for f in frames[1:]),
                )
            )
        if "pace" in d:
            runs = d["pace"]["trials"]
            motion.append(
                (
                    label,
                    *(
                        sum(
                            len(t["visible"])
                            for t in runs
                            if (t["rate"], t["mode"]) == (rate, mode)
                        )
                        for rate in (60, 120)
                        for mode in ("fifo", "latest")
                    ),
                    sum(len(t["keys"]) for t in runs),
                )
            )
    return (
        table(
            [
                "Shared presenter",
                "Readbacks",
                "Worst error",
                "Echo ms",
                "Return ms",
                "Scale checks",
                "Pointer",
            ],
            rows,
        )
        + """<p>Five builds presented a shared scene. Each completed a two-shell return after presenter loss, a full session with guests and 63 image comparisons. Echo and return are separate single observations, not percentiles. Direct Wayland: six image checks and five logical clicks across 100% → 150% → 100%, including idle and changed views. That does not qualify native text, multi-monitor IME or touchscreen behavior.</p>
    <h3>Full-size animation, not just a cursor</h3>"""
        + table(
            [
                "1344 × 900",
                "60 FIFO",
                "60 latest",
                "120 FIFO",
                "120 latest",
                "Key receipts",
            ],
            motion,
        )
        + """<p>Distinct observed frame IDs out of 120 per cell: two runs of 60 frames, each repeating ten park and ten return frames three times. FIFO keeps submissions ordered; latest can skip stale work. All 24 key receipts are required independently. Shared precomposed images isolate presentation; a native scene graph, terminal shaping and browser layout are not timed here.</p>
    <p>Qt showed all 120 in both 120/s modes. The AccessKit presenter showed 83 and 80, despite perfect native cursor coverage. Herdr’s tree showed 62 in both and lost ten observations in one 60/s latest run. New scheduling and rendering experiments need to improve <em>the complete scene</em> without increasing wrong-target input, power or key delay.</p>"""
    )


def gpui(document, table, figure, bullets):
    d = read("gpui")
    d["roaming"] = json.loads((HERE / "roaming.json").read_text())

    def with_phone(*args, **kwargs):
        kwargs["css"] += (HERE / "phone.css").read_text()
        kwargs["script"] += (HERE / "phone.js").read_text()
        return document(*args, **kwargs)

    choice = cards(
        [
            (
                "Rust prototype",
                "egui + AccessKit",
                "Add the input guard. Good response and complete cursor samples. Software cost and rich-scene pacing remain risks.",
                False,
            ),
            (
                "Retain as alternative",
                "GPUI without a fork",
                "A public hitbox check fixed the tested click. Reconsider for terminal shaping or composition if it wins a measured workload.",
                False,
            ),
            (
                "Performance reference",
                "Qt Widgets",
                "The strongest combined result for these controls and full frames. Use it as a real fallback, not evidence for Qt Quick or WebEngine.",
                False,
            ),
            (
                "Independent requirement",
                "Phone to home",
                "Keep the computer authoritative. Make reading and drafting local. A fast desktop never removes a network round trip.",
                True,
            ),
        ]
    )
    choice += '<p><a href="#phone">Try the phone handoff</a> · <a href="#workspace">Scrub the desktop session</a> · <a href="#gesture">Inspect the lost click</a></p>'
    tour = (
        gallery(figure, IMG, "GPUI pre · Herdr tree")
        + """<p>These are readbacks of Gentrix presenting an application-composed scene, not screenshots of Herdr. Real shell processes, scratch Git changes and browser partitions; offline Gents composer and Pi Roam fixtures. No paid request, remote Bay migration or general foreign-window embedding. The agent roster is illustrative.</p><h3>Now compare the independently built controls</h3>"""
        + panels(
            "native",
            [
                (
                    n,
                    figure(
                        IMG + k + ".webp",
                        n
                        + " · Iris after a split. These controls are built in the toolkit, not extracted from the shared scene.",
                    ),
                )
                for k, n in [
                    ("gpui", "GPUI · app gesture"),
                    ("egui", "egui + AccessKit"),
                    ("qt", "Qt Widgets"),
                ]
            ],
        )
    )
    method = """<p><strong>What we built:</strong> Gentrix controls and presenters, not the Herdr or Zed applications. GPUI 0.3.0 with the existing app keyboard changes; registry gpui-pre 0.3.14; the same control source against <a href="https://github.com/herdrdev/herdr-app/tree/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor">Herdr 4e6c8b3</a> with production capture enabled. The pre builds differ in eight resolved source locations and feature selection. They are not a one-patch causal isolation. The app gesture, one-line edit and experimental timer start from 0.3.0, not the pre branch.</p>
    <p><strong>Why not inherit the tree?</strong> Of 312 downstream files, 248 were unchanged. Across six GPUI and two XIM packages, 50 source files accounted for +4,995 / −816 lines including tests. The ledger’s 49 entries are not 49 required fixes. Keep reproducers for dead keys, IME preedit and commit, fixed-cell placement, fallback glyphs and stale frame capture. Do not import private blur APIs or a vendor-wide renderer for a release-ownership issue.</p>
    <p><strong>Architecture:</strong> the Rust keeper owns the running shell. Use an existing framework with Gentrix-specific gestures and visuals. Keep browser and GUI panes optional peers. Adapt native input and accessibility per system. None of the Linux results licenses a cross-platform adoption decision.</p>"""
    method += bullets(
        [
            "Before selecting: put keyboard, pointer, assistive activation, a real editable terminal, browser focus and recovery in one binary. Include mouse capture loss, IME cancellation, wrong-generation keys, narration and reduced motion.",
            "Measure on physical Linux, macOS and Windows displays, including mixed DPI, refresh transitions, software fallback, idle drain and battery. Compare Qt if the integrated Rust candidate fails.",
            "Test the same running workspace on two physical phones and a distant machine. Capture redacted timing and sequence metadata, not user text.",
        ]
    )
    method += """<p>Use the evidence download for measurements, control build and lock digests, resolved source differences, failed cases and the separate network timings. No private profiles, commands from a user session or full build directories are needed to read the report.</p><p><a href="https://github.com/shahzadlone/gentrix/blob/main/research/desktop-trial.md#gpui-revisited">Reproduce</a> · <a href="https://github.com/shahzadlone/gentrix/blob/main/research/gpui-patches.md">Patch inventory and licenses</a> · <a href="https://github.com/shahzadlone/gentrix/blob/main/research/gpui-patterns.md">Zed and Herdr source paths</a></p>"""
    chapters = {
        "decision": (
            "Decision",
            "A fix without a fork",
            "We can keep GPUI in contention without taking on another product’s rendering stack. No production framework is selected.",
            choice,
        ),
        "phone": (
            "Phone to home",
            "Your computer is a country away",
            "Try losing signal mid-draft. Then see what happens when a message reaches home but its reply never reaches the phone.",
            phone(table, d["roaming"]),
        ),
        "workspace": (
            "Workspace",
            "Follow one live workspace",
            "Park the tab, recover it, inspect a change and move into the guest panes. The capture path and the native widget test answer different questions.",
            tour,
        ),
        "gesture": (
            "Input",
            "When Park changes under your finger",
            "An accepted accessibility request and a mouse release are not two independent votes to toggle the same button.",
            input_trials(table, d),
        ),
        "clock": (
            "Performance",
            "The cost of chasing refresh",
            "The key marker is a small local change. Do not extrapolate it to a browser, a network or a full desktop.",
            performance(table, d),
        ),
        "scene": (
            "Complete frames",
            "Can it keep up with the entire view?",
            "Hold the source frames fixed. Change only the presenter and delivery policy.",
            live(table, d),
        ),
        "method": (
            "Evidence",
            "What would change the recommendation?",
            "Require a reproducible user-visible failure before carrying a private toolkit patch.",
            method,
        ),
    }
    return page(
        with_phone,
        "GPUI revisited",
        "GPUI revisited",
        "A missed click, a competing input and a phone far from home. Three ways to lose control of a session, and what actually helped.",
        chapters,
        d,
        [
            ("9", "Control builds"),
            ("234", "Release sequences"),
            ("5", "Live presenters"),
            ("4", "Network profiles"),
        ],
        figure(
            IMG + "source.webp",
            "Two real shells in the GPUI pre presenter built with Herdr’s dependencies.",
        ),
    )
