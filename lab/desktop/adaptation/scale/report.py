"""Separate output geometry, top-level pixel density and correct desk content."""

from base64 import b64encode
from html import escape
from pathlib import Path

from matrix.report import NAMES

REPLAY = """# From the repository root; M contains release/<client>.
# Linux, matrix release runtimes, Python 3.11+ with Pillow/WebP, Java,
# fc-match + DejaVu, dbus-run-session, Sway 1.12 (wlroots 0.20.2), swaymsg,
# GLES2 render node and grim 1.5.0 with ext-image-copy-capture support.
# Export TRIAL_ELECTRON and TK_LIBRARY. Preserve staged PATH, LD_LIBRARY_PATH
# and PYTHONPATH if the required packages aren't installed system-wide.
s=lab/desktop/adaptation/scale
r=$(mktemp -d)
bash "$s/run.sh" "$M/release" "$r/scale"
# Or append specific names after a fresh output path, e.g. floem imgui qt.
# Recompute summaries without running the clients:
python3 -B "$s/collect.py" "$r/scale"
# Review only results.json and the four .webp files for publication.
# Keep traces, full captures and application diagnostics private."""


def hits(state):
    wanted = [state["percent"] / 100] * 2
    return sum(
        f["matched"] and state["surfaces"][f["surface"]]["density"] == wanted
        for f in state["frames"]
    )


def passed(row, scales, phases):
    return (
        row["exit"] == 0
        and row["toplevel"]
        and row["acks"] > 0
        and [s["percent"] for s in row["states"]] == scales
        and all(
            hits(s) == len(s["frames"]) == phases
            and s["surfaces"][-1]["preferred_120"] == s["percent"] * 1.2
            for s in row["states"]
        )
    )


def metric(data, name):
    routes = data["clients"][name]
    if not routes["cold"]["commits"]:
        return "No frame", routes["cold"]["diagnostic"], True
    count = sum(hits(s) for row in routes.values() for s in row["states"])
    ok = all(
        passed(routes[key], scales, 5 if key == "cold" else 4)
        for key, scales in data["routes"].items()
    )
    return (
        f"{count}/37",
        "Wayland pixels at requested density · live, cold and fixed",
        not ok,
    )


def pair(name, captions):
    width, height = (672, 450) if name == "floem" else (600, 280)
    images = []
    for label, caption in zip(("cold", "live"), captions):
        src = Path(__file__).with_name(f"{name}-{label}.webp")
        uri = b64encode(src.read_bytes()).decode("ascii")
        text = escape(caption)
        images.append(
            f'<figure style="flex:1 1 300px;margin:0;min-width:0"><img loading="lazy" width="{width}" height="{height}" '
            f'style="max-width:100%;height:auto" alt="{text}" src="data:image/webp;base64,{uri}">'
            f"<figcaption>{text}</figcaption></figure>"
        )
    return (
        '<div style="display:flex;flex-wrap:wrap;gap:1rem">'
        + "".join(images)
        + "</div>"
    )


def section(data, table, bullets, details):
    clients = data["clients"]
    complete = sum(not metric(data, name)[2] for name in clients)
    native = sum(bool(c["cold"]["commits"]) for c in clients.values())
    live_pass = sum(
        passed(c["live"], data["routes"]["live"], 4) for c in clients.values()
    )
    rows = []
    for name, title in NAMES.items():
        trial = clients[name]
        live, cold, hold = (trial[key] for key in ("live", "cold", "hold"))
        if not cold["commits"]:
            rows.append(
                [title, "—", "—", "—", f"exit {cold['exit']} · {cold['diagnostic']}"]
            )
            continue
        surfaces = [s["surfaces"][-1] for s in live["states"][1:3]]
        spans = " / ".join(
            f"{int(s['source_px'][0])}×{int(s['source_px'][1])}" for s in surfaces
        )
        rows.append(
            [
                title,
                f"{hits(cold['states'][0])}/5",
                " → ".join(str(hits(s)) for s in live["states"]),
                f"{sum(hits(s) for s in hold['states'])}/16",
                spans + " · " + surfaces[-1]["transport"],
            ]
        )
    return (
        f"<p><strong>{native}/{len(clients)} released desks drew directly on a 125% Wayland output. "
        f"{live_pass} passed the live scale changes; {complete} passed every check.</strong> "
        "A correct screenshot can hide a low-resolution buffer. A correctly sized buffer can still contain empty panes. We tested both properties, with no X server.</p>"
        + table(
            [
                "Release",
                "Start 125%",
                "100 → 125 → 150 → 100%",
                "Fixed 100%",
                "Live source pixels · 125 / 150% or launch error",
            ],
            rows,
        )
        + "<p>Each number counts checkpoints with the expected content <em>and</em> client pixels per logical unit in both axes. Four per live step. The cold start adds a fifth check by holding the initial text without another packet. Fixed repeats all 16 live packets at 100% with the same pauses but no output command. A dash means no presentation, not an untested launch. Source is the last sampled top-level source rectangle per fractional step, not the allocation or display size.</p>"
        + "<h3>Dear ImGui · a correct layout at the wrong density</h3>"
        + pair(
            "imgui",
            [
                "Cold 125% · still a 1344×900 source after the pause.",
                "Live 125% · 1680×1125 source. Same physical crop.",
            ],
        )
        + "<p>On a fresh 125% output the first attachment was 1×. Sway sent a 150/120 preference, but no second buffer was committed by the extra capture more than 400 ms later. Both captures passed the logical text and pulse checks. The next packet brought a 1.25× buffer; the remaining checks passed. These 600×280 crops are from the physical output before logical normalization. This is a first-paint risk, not evidence that all Dear ImGui presentations stay at 1×.</p>"
        + "<h3>Floem · the same loss without a scale change</h3>"
        + pair(
            "floem",
            [
                "Cold 125% · resized split, both pane images present.",
                "Live 125% · same packet, pulse visible but both fills missing.",
            ],
        )
        + "<p>The second group lost its resized images. In groups three and four both image packets lost their fills, even after returning to 100%. In all five misses the pulse changed and the physical frame contained zero pixels exactly matching either fill. The fixed 100% run missed the same five checks. Text returned, and all three processes exited cleanly. Repeated updates alone reproduced the symptom; this does not isolate its cause. The full outputs above are reduced to 672×450.</p>"
        + "<h3>What constitutes a scale change?</h3>"
        + bullets(
            [
                f"{escape(data['sway'])}, headless wlroots with GLES2 requested. Fresh private compositor and home per process, no DISPLAY, Xwayland disabled. Electron used Ozone Wayland. Sway IPC verified 1344×900 logical throughout: 1344×900, 1680×1125 and 2016×1350 physical. Live changes adjusted mode and scale together on one output with a 250 ms pause. Not a monitor crossing, physical scanout or input test.",
                "Compositor traces link the xdg_toplevel, configure acknowledgements, fractional preference, viewport and attached shm or DMA-BUF on commit. Require a matching preference by each step’s end and a clean EOF. Compare the latest committed buffer at capture return, not just a scale notification. Exclude grim’s capture buffers. This is not a presentation timestamp or proof of how the app rasterized its text.",
                "Density uses source pixels divided by surface destination, accounting for buffer scale and viewport cropping. Electron’s 150% source is 2046×1380 over 1364×920 including margins, not a 2048×1536 desk. A large allocation alone says nothing about how many pixels the client used.",
                "One write per state: structured headings, two solid RGBA panes, a moved split and restored text. Capture with grim at output scale, box-filter to logical size, require alternating pulse color and either heading contrast on both sides or 15 pane probes including the seam (±8/channel). Poll for up to 4 s on launch and about 0.95 s for updates. These are synthetic fixtures, not live guest applications or a font-quality score.",
                "Slint, Iced and egui diagnosed a missing winit Wayland feature. Vizia requested a top-level but never acknowledged configuration or committed a buffer; it reported an unsupported native window. Swing reported a headless environment; Tk required DISPLAY. These are outcomes for the packaged builds on all three launches, not toolkit-wide limits. One run per route and release here; no reliability estimate.",
            ]
        )
        + details("Replay the private scale transitions", REPLAY)
    )
