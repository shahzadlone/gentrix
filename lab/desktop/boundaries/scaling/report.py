"""Offline report body for the live output-change trial."""

from base64 import b64encode
from html import escape
from pathlib import Path

from matrix.report import NAMES

STEPS = ("start", "dense", "fractional", "return")


def visual(row):
    return (
        row.get("exit") == 0
        and row.get("structured") == row.get("restored") == "fit"
        and all(
            (cell := row["steps"].get(key))
            and cell["same_container"]
            and cell["focus"]
            and cell["paint"] == "fit"
            and cell.get("retained", "fit") == "fit"
            for key in STEPS
        )
    )


def passed(row):
    return visual(row) and all(step["pointer"]["hit"] for step in row["steps"].values())


def state(row, label):
    step = row["steps"].get(label)
    if not step or "pointer" not in step:
        return "—"
    text = step["paint"]
    if step.get("retained", text) != text:
        text = f"{step['retained']} → {text}"
    if step["pointer"]["hit"]:
        return text + " · hit"
    if step.get("pixel_pointer", {}).get("hit"):
        return text + " · inset hit"
    return text + (" · off" if step["pointer"]["coordinates"] else " · silent")


def buffers(row):
    values = []
    for key in ("dense", "fractional"):
        buffer = row["steps"].get(key, {}).get("buffer")
        if buffer:
            values.append(f"{buffer[1]}×{buffer[2]}")
    return " / ".join(values) or "—"


def body(row):
    if "changed_body_pixels" in row:
        return f"{row['changed_body_pixels']:,}"
    return "—"


def picture(route, step, caption, desk="qt"):
    image = Path(__file__).with_name(f"{desk}-{route}-{step}.webp")
    uri = b64encode(image.read_bytes()).decode("ascii")
    return (
        '<figure style="flex:1 1 240px;margin:0">'
        f'<img width="448" height="300" style="width:100%;height:auto" alt="{caption}" '
        f'src="data:image/webp;base64,{uri}"><figcaption>{caption}</figcaption></figure>'
    )


def section(data, table, bullets, details):
    clients = data["clients"]
    n = len(clients)
    routes = {
        "direct": "Native Wayland",
        "compat": "Xwayland · fixed root",
        "hidpi": "Xwayland · -hidpi",
    }
    rows = []
    for route, label in routes.items():
        runs = [entries[route] for entries in clients.values()]
        rows.append(
            [
                label,
                sum(bool(r["steps"]) for r in runs),
                sum(map(visual, runs)),
                sum(map(passed, runs)),
                sum(r.get("changed_body_pixels") == 0 for r in runs),
            ]
        )
    native = ", ".join(
        NAMES[name] for name, entry in clients.items() if passed(entry["direct"])
    )
    parts = [
        (
            f"<p><strong>{rows[0][3]}/{n} desks kept both the picture and pointer coordinates correct on native Wayland:</strong> {escape(native)}. "
            "A running window moved from a 1× output to a second at 2×. That output changed to 1.5× in place; the same window then moved back. No client restart or fresh scale-specific launch within a route.</p>"
        ),
        table(
            [
                f"Route · {n} trials each",
                "Began",
                "All visual checks",
                "Visual + pointer",
                "Unchanged body on return",
            ],
            rows,
        ),
        "<p>All visual checks require a focused, unchanged Sway container, initial and restored structured text, both retained and newly painted panes at every transition, and clean EOF. Pointer adds three ordered logical coordinate replies at each of four stops. The final column compares only the first and last structured body; a good return can hide a broken middle.</p>",
        "<h3>Native Wayland · same application window</h3>",
        "<p>Each cell shows the image before a new packet → after it, collapsed when equal, then the pointer result. Start has only the new image. <strong>Fit</strong> matches at output scale; <strong>1:1</strong> matches only at original pixel size in the upper left. Miss means neither. Off means some coordinates arrived but did not match the triplet; silent means none. A dash is unobserved.</p>",
        table(
            ["Desk", "1×", "2×", "1.5×", "Back 1×", "Buffers · 2× / 1.5×", "Body Δ px"],
            [
                [
                    NAMES[name],
                    *(state(entry["direct"], key) for key in STEPS),
                    buffers(entry["direct"]),
                    body(entry["direct"]),
                ]
                for name, entry in clients.items()
            ],
        ),
        "<p>Buffers are the most recent traced toplevel attachment committed by the time of the repaint check, not screenshot sizes. Body Δ counts pixels below the changing 60 px header differing by more than 8 in any RGB channel, out of 1,128,960. It is independent of the fit test.</p>",
        bullets(
            [
                "Dioxus Native painted both scales correctly but replied in scaled coordinates. At 2×, the compositor sent (884, 128) and the desk reported (1768, 256). At 1.5×, (660, 128) became (990, 192). The original coordinate system returned at 1×.",
                "Floem kept the previous panes at 1.5×. After the new packet the status pulse changed correctly, but both image areas went dark. The next image at 1× also missed; restoring structured text recovered the original body. A similar miss on the fixed X root means density alone cannot explain it.",
                "Rune and Dear ImGui passed native image checks but returned no click coordinates even before moving. Their Wayland traces show all 12 button presses. Electron passed this live transition, distinct from starting a new client directly at 2×.",
                "egui, Iced and Slint reported the missing winit/wayland feature. Swing reported HeadlessException, and Tk required DISPLAY. Vizia requested a toplevel but committed no buffer and reported an unsupported native window. These are results for the extracted builds, not limits of the toolkits.",
            ]
        ),
        '<div style="max-width:448px">'
        + picture(
            "direct",
            "fractional",
            "Floem · 1.5× after repaint: pulse present, image panes empty",
            "floem",
        )
        + "</div>",
        "<h3>Two Xwayland policies · same X client</h3>",
        "<p>Only the rootful X server moved as a Wayland client. With default scaling, XRandR reported a constant 1344×900 root. The compositor can enlarge that image without adding detail. With <code>-hidpi</code>, XRandR instead reported 1344×900 → 2688×1800 → 2016×1350 → 1344×900. No window manager inside X resized the desk on its behalf.</p>",
        table(
            [
                "Desk",
                "Fixed root · 2×",
                "Fixed · 1.5×",
                "Fixed · back",
                "-hidpi · 2×",
                "-hidpi · 1.5×",
                "-hidpi · back",
            ],
            [
                [
                    NAMES[name],
                    *(
                        state(entry[route], key)
                        for route in ("compat", "hidpi")
                        for key in STEPS[1:]
                    ),
                ]
                for name, entry in clients.items()
            ],
        ),
        "<p>Only for a 1:1 image, a second triplet aimed at the smaller visible pane positions by dividing the targets by output scale. <strong>Inset hit</strong> means this worked after full-layout targeting failed. It does not count toward the full-layout pass.</p>",
        bullets(
            [
                "Rune alone filled the output through the entire -hidpi sequence. The other 14 desks all painted at original pixel size at 2×, occupying a quarter of the output. Eleven of those 14 returned correct coordinates when targeted inside that smaller layout.",
                "Swing’s initial structured and first image checks missed on both X paths, before the move. Its later image checks and final structured view matched at full or original pixel size. Iced, Rune, Swing and Dear ImGui were silent for click coordinates even at the initial 1× stop on X.",
                "With -hidpi, Dear ImGui’s three no-write samples were entirely black. The following explicit packets showed both panes. This is a sampled gap, not a measurement of how long it lasted.",
            ]
        ),
        '<div style="display:flex;gap:1rem;flex-wrap:wrap">'
        + "".join(
            picture(*item)
            for item in (
                ("direct", "dense", "Qt · native 2×"),
                ("hidpi", "dense", "Qt · X -hidpi 2×"),
                ("hidpi", "fractional", "Qt · X -hidpi 1.5×"),
                ("hidpi", "return", "Qt · X -hidpi back at 1×"),
            )
        )
        + "</div>",
        "<p>Qt Widgets, uncropped compositor frames after each packet, reduced to the same logical size. Pink and blue are the matrix smoke test’s two synthetic image panes.</p>",
        "<h3>What changed and what was measured</h3>",
        bullets(
            [
                f"{data['sway']}, {data['xwayland']}. One fresh private headless GLES2 compositor per route and desk, two adjacent 1344×900 logical outputs. Sway IPC moves the container by ID and changes output B’s mode and scale together. Query geometry and scale after each change. The X comparison uses an authenticated, rootful Xwayland; Wayland trace evidence there belongs to Xwayland, not the toolkit.",
                "Write structured text, then splits 448 → 672 → 448 → 672 and finally restore structured text. Sample the previous state without a write after 260 ms at each transition. After the new packet wait 120 ms, then allow 550 ms of capture polling. Read the selected output with grim without the cursor. Require a color pulse plus both heading contrast checks or 15 pane samples including both sides of the divider, within 8 per channel. Normalize using a box filter; separately test unscaled physical pixels at the top left.",
                "A persistent virtual Wayland pointer presses at (divider − 12, 128), (divider + 12, 316), (1312, 480). Compare the desk’s click lines in order with ±2 px tolerance, allowing 160 ms after the last release. This tests host coordinate reporting, not that a guest acted. A silent 1× baseline is not a scaling regression.",
                "One sequence per build and route on shared hardware. No reliability, latency, physical sharpness, monitor hotplug, real draft persistence or general window-manager claim. Changing mode with scale deliberately holds logical size constant; a smaller logical workspace is not tested.",
                f"Local host: {' '.join(data['host'])}. No native Windows or macOS desktop was available. PATH checks found no xcrun, powershell.exe, Wine, QEMU system emulator, VBoxManage or vmrun. No VM, remote desktop or user display was accessed.",
            ]
        ),
        details(
            "Reproduce · dedicated Linux displays only",
            """From lab/desktop/boundaries/scaling, with the matrix release extracted and its GUI runtime environment loaded, JDK 21 and the native TRIAL_ELECTRON executable. Python 3.11+, Pillow with WebP, GTK 4 GI, Tk, Qt Wayland and XCB, Fontconfig. Install Sway 1.12 / wlroots 0.20, grim 1.5, Xwayland 24.1.15, xrandr 1.5.4, xdpyinfo, mcookie, xauth, dbus-run-session, C compiler, Wayland client development files + wayland-scanner, wlr-protocols and Linux input headers. A writable private runtime and a GLES2-capable render node are required. Leave :766 unused.

  bash run.sh EXTRACTED_RELEASE NEW_PRIVATE_RUN
  python3 -B collect.py NEW_PRIVATE_RUN NEW_EXPORT

Set WLR_RENDER_DRM_DEVICE if the render node is not /dev/dri/renderD128. For unpacked dependencies, prepend their bin and lib directories to PATH and LD_LIBRARY_PATH and point WLR_PROTOCOLS_DIR at share/wlr-protocols. Keep the run directory private. Export contains only synthetic captures and numeric results with diagnostic categories. Raw coordinates, XRandR sizes, trace counts, preferred scale events in 120ths, buffer sizes and per-step checks are in results.json.""",
        ),
    ]
    return "".join(parts)
