"""Keep stream traffic, retained writes, application reads and texture calls distinct."""

from base64 import b64encode
from pathlib import Path
from statistics import median

from matrix.report import NAMES

SEATS = ("gpu", "xvfb")
MODES = ("pair", "active", "damage")


def primary(data, seat, name):
    return {
        r["mode"]: r
        for r in data[seat]
        if r["client"] == name and r["route"] != "textures"
    }


def metric(data, name):
    runs = [primary(data, seat, name)["damage"] for seat in SEATS]
    n = sum(r["stage"] == "pass" for r in runs)
    route = "in process" if runs[0]["route"] == "direct" else "via local proxy"
    return f"{n}/2", f"Damage + recovery · {route}", n != 2


def photo(name, text):
    data = b64encode(Path(__file__).with_name(name + ".webp").read_bytes()).decode(
        "ascii"
    )
    return (
        '<figure style="min-width:0;margin:0"><img loading="lazy" width="1120" height="508" '
        f'style="max-width:100%;height:auto" alt="{text}" src="data:image/webp;base64,{data}">'
        f"<figcaption>{text}</figcaption></figure>"
    )


def sum_bytes(events, col):
    return sum(e[col] for e in events)


def saved(a, b):
    return f"{100 * (1 - b / a):.1f}%"


def section(data, table, bullets, details):
    length = len(data["pattern"])
    matched = []
    rows = []
    for name, title in NAMES.items():
        path = primary(data, "gpu", name)["pair"]["route"]
        row = [title, "In process" if path == "direct" else "Proxy"]
        for seat in SEATS:
            runs = primary(data, seat, name)
            if any(r["stage"] != "pass" for r in runs.values()):
                row.extend(
                    [
                        " / ".join(
                            "pass"
                            if runs[m]["stage"] == "pass"
                            else f"stop {len(runs[m]['events']) + 1}"
                            for m in MODES
                        ),
                        "—",
                    ]
                )
                continue
            matched.append(runs)
            for col in (9, 10):
                row.append(
                    " / ".join(
                        f"{median(e[col] for e in runs[m]['events'][1:length]) / 1000:.2f}"
                        for m in MODES
                    )
                )
        rows.append(row)
    costs = []
    for mode in MODES:
        (cost,) = {
            tuple(sum_bytes(runs[mode]["events"][:length], col) for col in (4, 5, 6))
            for runs in matched
        }
        costs.append(cost)
    pair, active, damage = costs
    gl = []
    for seat, title in zip(SEATS, ("GL", "SW")):
        for r in data[seat]:
            if r["route"] == "textures":
                calls = [c for e in r["gl"][:length] for c in e[1:]]
                gl.append(
                    [
                        title,
                        r["mode"],
                        f"{sum_bytes(calls, 0):,}",
                        sum_bytes(calls, 1),
                        r["stage"],
                    ]
                )
    faults = [r["damage"]["events"][length:] for r in matched]
    examples = faults[0]
    checks = [event for runs in matched for r in runs.values() for event in r["events"]]
    holds = [r["damage"]["hold"] for r in matched]
    proxy = data["control"]
    failed = [r for r in data["gpu"] if r["stage"] != "pass"]
    return (
        f"<p><strong>{saved(pair[0], damage[0])} fewer bytes crossed the final stream to the retained endpoint.</strong> "
        f"Skipping a quiet pane alone saved {saved(pair[0], active[0])}. Rectangles then removed {saved(active[0], damage[0])} of the remaining stream bytes. "
        "The workspace parser still consumed a full pair every time. To reduce texture traffic as well, the damage list has to survive that read.</p>"
        + table(
            ["18 updates", "Stream B", "Retained writes B", "Parser input B"],
            [
                [label, *(f"{n:,}" for n in cost)]
                for label, cost in zip(
                    ("Both full", "Active full", "Active damage"), costs
                )
            ],
        )
        + f"<p>Per matched trace, including the first pair. The previous comparison stopped saving bytes at the broker. Here a Unix stream carries the desk header and images into the packaged process for 13 clients, via a local helper for two. Each trace also returned {length * data['ack_B']:,} diagnostic bytes. "
        "Retained writes count RGBA copied from staging, not all memory traffic. In process there is another full copy into the reader. Qt Widgets and Electron instead receive the parser column over a second local pipe: <strong>no saving on that pipe</strong>.</p>"
        "<h3>Carry the damage all the way to a texture</h3>"
        + f"<p>Additional Dear ImGui control: {saved(pair[1], damage[1])} less pane data submitted to OpenGL, at the cost of more calls. The desktop still read both full images. On a new width allocate with the whole pane. On reuse skip the quiet texture, keep the full row stride, and issue one subimage per changed rectangle. Restore the unpack state afterwards.</p>"
        + table(["Seat", "Mode", "RGBA to GL · B", "Calls", "Journey"], gl)
        + "<p>Counted at the API boundary on the instrumented release only, including error checks, not PCIe bytes, GPU residency, driver copies or upload time. Neither success nor equivalent texture APIs are implied for the other clients. For queued rendering, carry the dirty list with the exact frame and merge skipped damage or request a key. This control has just one update in flight.</p>"
        "<h3>Did the image actually arrive?</h3>"
        + f"<p>{len(matched)}/{len(NAMES) * 2} seat journeys completed all three arms. Across {len(checks):,} two-pane checks in those journeys, peak RGB error was {max(max(e[7:9]) for e in checks)}/255. The in-flight pause added {len(holds)} more checks. "
        "Each row shows median milliseconds after startup: both full / active full / damage. ACK ends after local delivery and retained checksums, root at the matching screen read. GL = Weston + Xwayland; SW = Xvfb. Short shared-machine samples, not frame rates or a toolkit ranking.</p>"
        + table(["Client", "Endpoint", "GL ACK", "GL root", "SW ACK", "SW root"], rows)
        + f"<p>Floem on GL: {len(failed)} primary misses. All three streams matched on update 1, then the header changed but both panes went blank on update 2. Retained checksums matched; peak errors were {failed[0]['mismatch']['peak'][0]} and {failed[0]['mismatch']['peak'][1]}. Moving reconstruction out of process also missed in {sum(r['stage'] != 'pass' for r in proxy)}/{len(proxy)} GL controls. The software seat passed. This is not evidence that rectangles caused the blank panes.</p>"
        + photo(
            "floem-damage-direct-miss",
            "Floem · GL damage · correct header, missing charts on the first left-only update.",
        )
        + "<h3>Do not publish half a resize</h3>"
        + bullets(
            [
                "Stage the whole transaction. A complete left patch followed by half the right patch produced no retained writes and no application frame. Pause the next transaction partway through the right patch for 60 ms: require silence on the return stream and the previous pair on screen. Then finish it and check both new ticks.",
                "Skip L17 and deliver L18. Hold left at 16, let right advance to 13, reject the late base, repair left with a full key, then reject the stale patch. Each rejection is checked without republishing a frame.",
                "A truncated second key and a one-key resize both leave 560 / 560 intact. Require two complete keys for the epoch change to 624 / 496. Reject old geometry, then check both moving cursors again.",
            ]
        )
        + '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:1rem">'
        + photo(
            "short-resize",
            "Dear ImGui · interrupted resize held L18 / R13 at the old split.",
        )
        + photo("new-split", "Dear ImGui · complete new epoch, two keys at tick 1.")
        + "</div>"
        + f"<p>Fault traffic is extra: {sum_bytes(examples, 4):,} stream bytes for this script, outside the clean comparison. Rejected packets still consume link capacity.</p>"
        + table(
            [
                "Injection",
                "Disposition",
                "Visible L / R",
                "Stream B",
                "Writes B",
                "Parser B",
            ],
            [
                [e[0], e[3], f"{e[1]} / {e[2]}", *(f"{n:,}" for n in e[4:7])]
                for e in examples
            ],
        )
        + details(
            "Method, scope and reproduction",
            f"Scripted clocks: {data['pattern']} (B = both). Same synthetic opaque 448-pixel-high charts and rectangle encoder as boundaries/transport: full keys at ticks 1 and 9, otherwise the value block plus old and new cursor strips. No dirty search, live browser, compression, network or producer timing. Rotate mode order by client. Fresh process per arm. No separate structured warmup.\n\n"
            "The standard-input socket carries a 4-byte length, epoch, split, mask, header length, shell header and pane records. Short means a complete outer record ending halfway through a pane, not socket loss. The pause interrupts a real stream write. No crash, reconnect, indefinite stall, backlog or malicious packet certification. Only trusted lab input. Retained and staging buffers are each about 2 MB. The 40-byte return includes two CRC32s checked against independent full renders from the same drawing functions; these are diagnostics, not authentication. ACK on a direct read is just before the final return to the parser; on a proxy it is after the pipe write. Both include checksum work and the socket round trip. Root includes that wait. Sample marker and both interiors together via XGetImage; omit 5 px per edge, require peak channel error ≤3 and marker error ≤5 within a 1.5 s polling window after launch and delivery. Not continuous observation or physical scanout. Exclude first update from medians.\n\n"
            "No shared package edits. A process-local LD_PRELOAD reader supplies existing blocking read/readv consumers. It is a Linux experiment, not native support in those toolkits. Event-driven Qt and Electron use a standalone receiver to preserve readiness semantics. The extra ImGui arm also adapts its two ordered pane uploads and reports sizes and call counts independently over stdout. In an initial pilot the full-pair arm rejected a repeated quiet key; permit only identical key data alongside a newer peer key, never clear a blocked base. The staged Tk runtime needed TK_LIBRARY. Results are the corrected batch, plus separate Floem proxy controls.\n\n"
            "Use the extracted matrix release, runtime paths including TK_LIBRARY for a relocated Tk, TRIAL_ELECTRON, HISTORY_LAVAPIPE, DejaVu Sans Mono, Python with Pillow and Xlib, C++20, zlib and desktop OpenGL headers, X tools, D-Bus, Xvfb, Weston headless GL and Xwayland glamor. Keep :773 and :774 unused. GLX here reported Radeon RX 6800 XT and llvmpipe. From the repo root set RELEASE and fresh executable scratch S. Expected nonzero exits on failed comparisons; inspect logs before collecting.\n\n"
            "d=lab/desktop/proof/damage\n"
            'bash "$d/run.sh" "$RELEASE" "$S/gpu" imgui egui tk swing gtk iced slint gpui dioxus freya floem vizia rune electron qt &\n'
            "gl=$!\n"
            'DAMAGE_PATH=xvfb bash "$d/run.sh" "$RELEASE" "$S/xvfb" rune electron qt vizia floem freya dioxus gpui slint iced gtk swing tk egui imgui\n'
            'wait "$gl"\n'
            'DAMAGE_PROXY=1 bash "$d/run.sh" "$RELEASE" "$S/control" floem\n'
            'python3 -B "$d/collect.py" "$S/gpu" "$S/xvfb" "$S/control" "$S/public"\n'
            "Only public/ contains the selected evidence; do not publish the private run directories.",
        )
    )
