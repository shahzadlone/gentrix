"""Standalone fragment for the composition report."""

from base64 import b64encode
from html import escape
from pathlib import Path

from matrix.report import NAMES as LABELS


def outcome(item):
    commits = item["weston"]["buffer_commits"]
    state = "pass" if item["passed"] else f"{len(item['visible'])}/4"
    return f"{state} · {commits}"


def buffer(item):
    observed = item["weston"].get("last_buffer")
    if not observed:
        return "—"
    kind, width, height = observed
    return f"{kind} {width}×{height}"


def picture(name, item):
    x, y, right, bottom = item["content_box"]
    image = Path(__file__).with_name(f"{name}-2x.webp")
    uri = b64encode(image.read_bytes()).decode("ascii")
    caption = f"{LABELS[name]} · {right - x}×{bottom - y} at ({x}, {y})"
    return (
        f'<figure style="flex:1 1 240px;margin:0"><img width="448" height="300" '
        f'style="max-width:100%;height:auto" alt="{caption}" src="data:image/webp;base64,{uri}">'
        f"<figcaption>{caption}</figcaption></figure>"
    )


def section(data, table, bullets, details):
    clients = data["clients"]
    lanes = ("direct", "hidpi", "xwayland")
    normal, dense, compat = (
        sum(row[key]["passed"] for row in clients.values()) for key in lanes
    )
    count = len(clients)
    rows = []
    for name, row in clients.items():
        diff = row["changed_pixels"]
        rows.append(
            [
                LABELS[name],
                *(outcome(row[lane]) for lane in lanes),
                buffer(row["hidpi"]),
                max(diff.values()) if diff else "—",
            ]
        )
    parts = [
        (
            f"<p><strong>{compat}/{count} through Xwayland, {normal}/{count} directly at 1×, "
            f"{dense}/{count} directly at 2×.</strong> The same extracted Linux desks ran against "
            f"{escape(data['weston'])} and {escape(data['xwayland'])}. Only a native protocol trace "
            "and correct compositor pixels count as a direct pass. No Windows or macOS execution is claimed.</p>"
        ),
        (
            "<p>Each route shows <strong>outcome · committed buffers</strong>. A fraction counts visible states "
            "before failure. The buffer column is the final observed 2× client attachment, not the size of a "
            "screenshot. Δ is the largest count of differing output pixels between direct 1× and Xwayland "
            "for matching states (of 1,209,600; any RGB channel differs by more than 8). It includes "
            "the compositor pointer and transient painting. A dash means no observation.</p>"
        ),
        table(
            ["Desk", "Direct 1×", "Direct 2×", "Xwayland 1×", "2× buffer", "Max Δ px"],
            rows,
        ),
        bullets(
            [
                "egui, iced and Slint reported that winit/wayland was not enabled. Swing raised HeadlessException and Tk required DISPLAY. None created a Wayland toplevel. This describes the tested builds, not every build of these toolkits.",
                "Vizia requested an xdg_toplevel but never acknowledged its configuration or committed a buffer. Its window backend reported “provided native window is not supported”. Counting socket connections as launches would miss this failure.",
                "Floem passed the structured view at both scales. Four seconds after sending pane images the pulse was still mint instead of blue and the pane backgrounds still matched the structured view. The trace does not identify which layer stalled.",
                "At 2×, Electron attached a full-size buffer but displayed a clipped fragment. ImGui committed only one half-resolution buffer and displayed a centered desk. Neither met the first-state checks. These examples separate buffer allocation from usable layout.",
            ]
        ),
        '<div style="display:flex;gap:1rem;flex-wrap:wrap">'
        + "".join(
            picture(name, row["hidpi"])
            for name, row in clients.items()
            if row["hidpi"].get("content_box")
        )
        + "</div>",
        (
            "<p>Last mismatching 2× frames, downsampled without cropping. Captions give the bounding box "
            "of nonblack pixels after normalization to 1344×900, including any pointer.</p>"
        ),
        "<h3>Does another paint opportunity help?</h3>",
        (
            "<p>For the three desks with mismatching frames, a separate run wrote <em>every</em> packet "
            f"twice, {data['second_write_ms']} ms apart, before checking the output. No application edits. "
            "ImGui then committed a full-size 2× buffer and completed all four states. Electron and Floem "
            "still failed at 2×. Floem and ImGui now also missed the resized state on Xwayland. "
            "The second write changes timing as well as work; one run cannot establish a cause or reliability.</p>"
        ),
        table(
            ["Double write", "Direct 1×", "Direct 2×", "Xwayland 1×", "2× buffer"],
            [
                [
                    LABELS[name],
                    *(outcome(row[key]) for key in lanes),
                    buffer(row["hidpi"]),
                ]
                for name, row in data["double"].items()
            ],
        ),
        "<h3>How the display route was proved</h3>",
        bullets(
            [
                "Each cell used a fresh private Weston headless GL compositor, kiosk shell and fake seat. Direct means no DISPLAY and no X server. The comparison exposed only an authenticated, rootful Xwayland display to the desk. It required a mapped, focused X window and X pixels before the final Weston capture. Its Wayland commits belong to Xwayland, not the toolkit.",
                "Server tracing linked xdg_surface → xdg_toplevel → configure acknowledgement → wl_surface buffer attachment and commit. Counts exclude cursor surfaces and capture requests. They are neither frame rates nor GPU acceleration scores. One fresh process per cell; no physical monitor, input latency, fractional scaling or mixed-output transitions measured.",
                "The existing matrix smoke packets alternate a color pulse through structured text, two RGBA panes, a moved split and restored text. Splits: 560 → 448 → 672 → 560. Require heading contrast or 15 pane samples including both sides of the seam, plus the pulse within 8 per channel, then clean EOF. Capture 1344×900 or 2688×1800, box-filter 2× to logical size. First state: 6 s; subsequent states: 4 s. These are synthetic desk frames, not live guest or PTY sessions.",
            ]
        ),
        "<h3>Native operating systems: not run</h3>",
        (
            f"<p>Local execution host: {escape(data['local']['system'])} {escape(data['local']['machine'])}. "
            "No authorized Windows or Mac desktop was supplied. No VM or compatibility launcher below was "
            "on PATH. No remote login, CI dispatch, OS image acquisition, signing or submission was attempted. "
            "Cross-linked files from earlier work are not runtime evidence.</p>"
        ),
        table(
            ["Local discovery", "Available on PATH"],
            [
                [name, "yes" if present else "no"]
                for name, present in data["local"]["tools"].items()
            ],
        ),
        bullets(
            [
                "Windows x64: use a disposable unlocked local console at 100% scaling. Use native Python and a Visual Studio developer prompt with Windows SDK, MSVC linker and fxc.exe for GPUI. Capture checks the foreground window’s process and client rectangle.",
                "Apple silicon: use a licensed local Mac with native arm64 Python, Xcode and Metal tools, an unlocked Aqua session, PyObjC Quartz and pre-authorized Screen Recording. Capture selects a window by owner PID. Verify GLFW’s actual OpenGL context and shader version, not just successful linking.",
                "The local operator script stages and probes one desk at a time, records stage versus display failure, and preserves successes if another build fails. It refuses CI, SSH, the wrong OS and missing opt-in. It does not install dependencies or synthesize input. Keep the desktop empty and focus the test window manually if needed, particularly Swing. Only share results.json, not local logs. The host guards were exercised on Linux; the native paths remain unvalidated.",
            ]
        ),
        details(
            "Reproduce · local displays only",
            """From lab/desktop/composition/ports. Use new private output directories.
Linux: unpacked matrix release (build.sh's packed directory), its runtime environment,
TRIAL_ELECTRON, JDK 21 on PATH, Python 3.11+ with matrix dependencies, Pillow + WebP,
Weston 15 headless GL/kiosk and weston-screenshooter, Xwayland, xdpyinfo, xauth,
mcookie and dbus-run-session. DISPLAY :835 must be unused (or set GENTRIX_PORTS_DISPLAY
in 835–839 or 756). Keep raw protocol and desktop logs private.
  bash run.sh EXTRACTED_RELEASE SINGLE
  bash run.sh EXTRACTED_RELEASE DOUBLE --double floem electron imgui
  python3 -B collect.py SINGLE DOUBLE EXPORT

Native machines only: provision an empty, offline, unlocked disposable desktop with
at least 1344×900 usable logical pixels. Use Python 3.11+, Pillow, native Gtk 4 GI
and Tk, desktop JDK 21, CMake, C++20, Qt 6 Widgets and GLFW (CMAKE_PREFIX_PATH),
IMGUI_ROOT at matrix revision, TRIAL_ELECTRON pointing at the native executable,
Rust and cached locked sources. Set FREYA_SKIA and VIZIA_SKIA to separate local
file: URIs for the matching target archives listed under effects/platforms.
On the intended native system, run these locally; OUT must be new and external:
  python -B native.py --inspect
  python -B native.py OUT --isolated-desktop --fonts regular.ttf bold.ttf mono.ttf
Optional: append --clients qt imgui to select a subset. Full default: all 15.
Nonzero exit means at least one cell did not pass or preflight refused the host.""",
        ),
    ]
    return "".join(parts)
