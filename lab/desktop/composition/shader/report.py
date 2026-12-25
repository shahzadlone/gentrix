"""Offscreen GPU measurements and actual, downsampled readbacks."""

from base64 import b64encode
from html import escape
from math import ceil
from pathlib import Path
from statistics import median

from matrix.report import NAMES
from next.report import tabs

HERE = Path(__file__).resolve().parent
PASSES = {"direct": "Blit", "pull": "Pull", "trace": "Trail", "break": "Break"}


def timing(ns):
    p95 = sorted(ns)[ceil(0.95 * len(ns)) - 1]
    return f"{median(ns) / 1000:.2f} / {p95 / 1000:.2f}"


def sheet(client):
    name = escape(NAMES[client])
    content = b64encode((HERE / f"{client}.webp").read_bytes()).decode("ascii")
    return (
        f'<figure><img loading="lazy" width="1160" height="588" style="max-width:100%;height:auto" '
        f'alt="{name}: source, pointer trail, suction, parked thumbnail, restore and disintegration" '
        f'src="data:image/webp;base64,{content}"><figcaption>{name} · read left to right, then down. '
        "Original → pointer trail → 50% pull. Parked → restored → 46% breakup.</figcaption></figure>"
    )


def section(data, table, bullets, details):
    rows = data["clients"]
    assert {r["client"] for r in rows} == set(NAMES)
    passed = [r for r in rows if r["status"] == "ok"]
    pooled = {key: [n for r in passed for n in r["ns"][key]] for key in PASSES}
    times = []
    for r in rows:
        name = NAMES[r["client"]]
        if r["status"] != "ok":
            times.append([name, r["status"], *["—"] * 6])
            continue
        times.append(
            [
                name,
                f"{r['reference_checks']} / {r['readbacks']}",
                f"{r['max_error']} / {r['dock_max_error']}",
                f"{median(r['imports_ms'][1:]):.2f}",
                *[timing(r["ns"][key]) for key in PASSES],
            ]
        )
    gallery = [(NAMES[r["client"]], sheet(r["client"])) for r in passed]
    return (
        f"<p><strong>{len(passed)} of {len(rows)} clients</strong> supplied real pane textures to the same native "
        "compositor. The client draws the transcript; a separate process draws the motion. This tests whether a "
        "common effect can survive a toolkit change, not whether each toolkit exposes programmable shaders.</p>"
        + tabs("readback", gallery)
        + "<h3>One import, many draws</h3>"
        + f"<p>Each cell from Blit onward is <strong>median / p95 in microseconds</strong> on the GPU. "
        f"Across {sum(map(len, pooled.values())):,} draws: "
        + ", ".join(f"{label} {timing(pooled[key])}" for key, label in PASSES.items())
        + f" µs. The single slowest draw took {max(map(max, pooled.values())) / 1000:.2f} µs. "
        "Import is a separate wall-clock median in <strong>milliseconds</strong>, excluding the first capture per "
        "client. It includes crop, transfer, wait, direct draw and completion. The two clocks are not additive.</p>"
        + table(
            [
                "Host",
                "References / reads",
                "RGB Δ / dock",
                "Import ms",
                *PASSES.values(),
            ],
            times,
        )
        + "<p>References are full-canvas comparisons within the readbacks, not a pass fraction. RGB Δ is the "
        "largest channel error for original, restored and cleared frames; dock is the separate bilinear thumbnail "
        "comparison. WebP compression and scaling happen only after validation.</p>"
        + "<h3>What changed, and what survived?</h3>"
        + bullets(
            [
                (
                    "Parking bends the pane column by column into a 70 × 56 destination. An edge glow fades at both ends. "
                    "Reversing from the dock matched the halfway frame exactly and restored the original RGB. The separate "
                    "reduced-motion route blits directly to either endpoint or clears; no custom intermediate draws."
                ),
                (
                    "Trail uses 12 scripted, queried X pointer positions, not a painted cursor. We checked its footprint "
                    "and light along the path. This tests the effect, not freehand input latency or terminal caret tracking."
                ),
                (
                    "Breakup spins 3,920 eight-pixel tiles into fading embers. Seed 7331 reproduced the same frame after "
                    f"other draws; switching to 1919 changed {min(r['seed_delta'] for r in passed):,}–"
                    f"{max(r['seed_delta'] for r in passed):,} pixels. The last frame was empty. No session was destroyed."
                ),
                (
                    "Ten split changes replaced a partly folded pane and resized the output. Broker and compositor descriptor "
                    "counts matched across the second loop. The consumer cleared on revocation, refused a late valid buffer, "
                    "accepted a newly edited generation, restored its snapshot after client exit, then cleared and rejected "
                    "late delivery again. This is cooperative rejection, not kernel revocation or GPU reset recovery."
                ),
            ]
        )
        + "<p><strong>Decision boundary.</strong> Reuse the imported snapshot during a transition when a frozen "
        "pane is acceptable. The numbers do not establish live update speed, scanout, multi-window frame pacing, "
        "or a desktop-wide capture entitlement. This is one Linux machine and one offscreen renderer. Small row "
        "differences are not toolkit rankings.</p>"
        + details(
            "GPU, protocol, sampling and reproduction",
            "\n".join(
                [
                    data["platform"],
                    data["gpu"]["broker"],
                    data["gpu"]["gl"],
                    data["pipeline"],
                    (
                        "Fixed 1344 × 900 host. Structured live pane at (224,60); no browser animation frames. "
                        "The X11 handoff uses implicit sync after a repeated presentation. The broker exports a cropped snapshot "
                        "with an explicit fence. No frame pixels travel over the socket for composition."
                    ),
                    data["measurement"],
                    (
                        f"GL_TIME_ELAPSED: {data['warmup']} warmups then {data['samples']} queued queries per pass in table order. "
                        "Includes canvas clear; excludes shader compilation, toolkit paint, capture, validation reads and display. "
                        "Nearest-rank p95. Reference images use XGetImage and Pillow bilinear sampling."
                    ),
                    (
                        "Linux: unpacked release matrix with its owner, runtime dependencies and TRIAL_ELECTRON; java on PATH. "
                        "Requires Pillow with WebP, Xlib, C++17, pkg-config, epoxy, libdrm, XCB Composite and DRI3, Mesa EGL "
                        "DMA-BUF export/import and native fences, GL 4.3, Weston headless GL/kiosk, Xwayland glamor, xauth, "
                        "xdpyinfo, glxinfo and dbus-run-session. Requires unused private :751 and a new output directory."
                    ),
                    "From the repository root in the matrix environment:",
                    'bash lab/desktop/composition/shader/run.sh "$MATRIX_BUILD" "$NEW_OUTPUT"',
                    (
                        "Optional trailing client IDs restrict the run. Outputs results.json and one WebP per successful client. "
                        "Keep the raw logs private."
                    ),
                    "Prior attempts (not pooled):",
                    *[p["stage"] + ": " + p["error"] for p in data.get("prior", [])],
                ]
            ),
        )
    )
