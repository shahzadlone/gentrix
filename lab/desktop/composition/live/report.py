"""Tables from decoded guest clocks, not native window header acknowledgements."""

import itertools
from base64 import b64encode
from math import ceil
from pathlib import Path
from statistics import median

from matrix.report import NAMES

HERE = Path(__file__).resolve().parent


def photo(filename, caption):
    image = b64encode((HERE / filename).read_bytes()).decode("ascii")
    return (
        '<figure style="min-width:0;margin:0"><img loading="lazy" width="1344" height="900" '
        f'style="max-width:100%;height:auto" alt="{caption}" src="data:image/webp;base64,{image}">'
        f"<figcaption>{caption}</figcaption></figure>"
    )


def p95(values):
    ordered = sorted(values)
    return ordered[ceil(0.95 * len(ordered)) - 1]


def span(values):
    values = list(values)
    lo, hi = min(values), max(values)
    return str(lo) if lo == hi else f"{lo}–{hi}"


def paints(rows, phase):
    return sum(sum(r[phase]["paints"]) for r in rows)


def movement(row):
    if row["stage"] != "pass":
        return [row["stage"] + ": " + row["failure"], "—", "—", "—"]
    trace = row["trace"]
    rates, ages = [], []
    for i in (1, 2):
        changes = sum(a[i] != b[i] for a, b in itertools.pairwise(trace))
        rates.append(f"{1000 * changes / trace[-1][0]:.1f}")
        ages.append(str(p95(frame[i + 2] for frame in trace[1:])))
    return [
        " / ".join(rates),
        " / ".join(ages),
        round(median(row["key_ms"])),
        round(median(event[1] for event in row["resize"])),
    ]


def section(data, table, bullets, details):
    gpu, cpu = [{r["client"]: r for r in data[path]} for path in ("gpu", "xvfb")]
    assert set(gpu) == set(cpu) == set(NAMES)
    gl, sw = [
        [r for r in route.values() if r["stage"] == "pass"] for route in (gpu, cpu)
    ]
    done = gl + sw
    motion, lifecycle = [], []
    for client in reversed(cpu):
        left, right = gpu[client], cpu[client]
        motion.append([NAMES[client], *movement(left), *movement(right)])
        lifecycle.append(
            [
                NAMES[client],
                *[
                    " / ".join(
                        str(round(row[field])) if row["stage"] == "pass" else "—"
                        for row in (left, right)
                    )
                    for field in (
                        "first_ms",
                        "park_ms",
                        "recover_ms",
                        "clear_ms",
                        "rebind_ms",
                        "sibling_advance",
                    )
                ],
            ]
        )
    checks = [v for r in done for pair in r["rgb_mae"].values() for v in pair]
    keys = [v for r in done for v in r["key_ms"]]
    advances = [r["stall"]["advance"] for r in done]
    return (
        f"<p><strong>{len(gl)}/15 accelerated-seat runs and {len(sw)}/15 software-seat runs completed.</strong> "
        "Each release client embedded two sandboxed Electron pages with synthetic signals. One drew a temperature trace at a target "
        "30 Hz, the other a wind trace at 12 Hz. Both had editable field notes. A native window could acknowledge "
        "an update while neither guest was visible.</p>"
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:1rem">'
        + photo(
            "live.webp",
            "egui · After left renderer replacement. The new clock starts over; both notes survive.",
        )
        + photo(
            "floem-timeout.webp",
            "Floem · Both guest regions blank, with the header and Vim still visible.",
        )
        + "</div><p><strong>Floem on Xwayland:</strong> the initial pair matched pixel-for-pixel. The first letter "
        "appeared; the second failed the three-second optical check. A separate diagnostic run reached the same "
        "failure and read zeroes from all four strips. The same binary passed on Xvfb. This isolates a path to "
        "investigate, not a proven cause in the toolkit or driver.</p>"
        "<h3>How fresh were the two panes?</h3>"
        "<p>Left / right within each rate or age cell. Rate counts distinct observed ticks per second during "
        "a 1.6 s stream. Age is p95 milliseconds from the page drawing its code to reading it on the private "
        "X root, including frames held while only the sibling changed. Key and split are median milliseconds "
        "from native key injection to both panes matching, eight events each. GL = Weston GL + Xwayland; "
        "SW = Xvfb + software rendering requested.</p>"
        + table(
            [
                "Client",
                "GL ticks/s",
                "GL age",
                "GL key",
                "GL split",
                "SW ticks/s",
                "SW age",
                "SW key",
                "SW split",
            ],
            motion,
        )
        + f"<p>Across {len(keys)} letters in completed runs, the median was {median(keys):.1f} ms and p95 was "
        f"{p95(keys):.1f} ms, including the 20 ms key hold. After a deliberate 250 ms pause in pulling frames, "
        f"the next visible pair advanced {span(v[0] for v in advances)} left and {span(v[1] for v in advances)} "
        f"right ticks. The oldest of these frames was {max(max(r['stall']['age']) for r in done)} ms old. "
        "The broker keeps the newest image per side, not a playback queue.</p>"
        "<h3>Hiding the pane did not stop the page</h3>"
        + bullets(
            [
                (
                    "F8 removed both images, detached the draft writers and blocked a real z keystroke. Both offscreen "
                    "documents still reported visible. With background throttling disabled and isPainting() false, "
                    f"their own animation counters advanced {span(sum(r['park']['count']) for r in done)} ticks combined "
                    f"in roughly 272 ms. We counted {paints(gl, 'park')} paint callbacks on GL versus "
                    f"{paints(sw, 'park')} on SW across completed runs."
                ),
                (
                    "Explicitly cancelling the pages’ animation requests and disabling the fields stopped both clocks "
                    f"for the next 250 ms. Even there, {paints(done, 'suspended')} paint callbacks arrived. Do not use "
                    "visibility or paint suppression as a write barrier. The controller rejected "
                    f"{sum(r['replayed'] for r in done)} deliberately delayed, same-size images from older generations "
                    "after resize, recovery or replacement."
                ),
                (
                    "F9 force-crashed only the left renderer. We required a cleared left strip, fresh right ticks and "
                    "a successful right edit while the left was missing. A new renderer restored the left checkpoint "
                    "through the matrix SurfaceHost; another letter finished trail / sky. Across "
                    f"{len(checks)} pane comparisons at open, resize, recovery and finish, worst RGB mean absolute "
                    f"error was {max(checks):g} on a 0–255 scale, excluding a five-pixel border."
                ),
            ]
        )
        + "<details><summary>Open, park, recover and replace · all clients</summary>"
        "<p>Cells now show GL / SW. Milliseconds to matching pane codes, except the final column. Open includes "
        "Electron launch with the native shell already visible. Park and resume include F8; clear starts after "
        "the host reports F9 and includes waiting for the sibling. Replace starts with a vacant slot. Right Δ "
        "counts elapsed sibling ticks during loss, not the number read back.</p>"
        + table(
            ["Client", "Open", "Park", "Resume", "Clear", "Replace", "Right Δ"],
            lifecycle,
        )
        + "</details><p><strong>Scope.</strong> A local instrumented app, not an arbitrary website, IME test or "
        "native webview. One outstanding CPU bitmap pair, X11 polling, two guest sizes changing inside one "
        "fixed-size shell. The rates are not monitor FPS, and these short shared-machine runs cannot rank "
        "toolkits or prove scanout latency.</p>"
        + details(
            "Protocol, controls and reproduction",
            'Linux, 1344 × 900 × 24. Unpacked release matrix; four disposable Vim / Codex workspaces. Electron 44.11.2, separate in-memory profiles and renderer processes, local files only.\nXwayland glamor on Weston headless GL: RX 6800 XT. Xvfb: GLX llvmpipe, lavapipe requested, two LLVM worker threads. These describe the seats, not every toolkit’s internal renderer.\nEach canvas draws two 96-bit strips: side, binding epoch, width, serial, complete base-27 note, low 24 bits of wall-clock ms and XOR. Check both in the paint event, controller and XGetImage. The root reads are sequential, not an atomic fence. Other durations use a monotonic clock. Ages include the optical check and use nearest-rank p95 over samples, not time weighting.\nXTest → focused native client → reported key → Electron keyDown/char/keyUp. Check trusted DOM keydown, input, keyup, focus, exact draft, document readiness and displayed code. Split sequence 624, 688, 624, 560, 496, 432, 496, 560 px; require both clocks to advance again at each width.\nA missing java executable prevented the first Swing launch on GL. The table uses the separate Temurin 21.0.13.1 run. The launch error and the extra Floem diagnostic are retained separately.\nUse the matrix runtime environment with java on PATH, TRIAL_ELECTRON and HISTORY_LAVAPIPE set; BUILD contains release/, owner and sdk/bundle. Install Xvfb, Weston GL/kiosk, Xwayland, xauth, xdpyinfo and glxinfo. OUT is a private existing directory; the subdirectories must be new.\ncd lab/desktop/composition/live\nbash run.sh "$BUILD" "$OUT/gl"\nLIVE_PATH=xvfb bash run.sh "$BUILD" "$OUT/sw" tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui\nbash run.sh "$BUILD" "$OUT/diagnostic" floem\nGENTRIX_LIVE_DISPLAY=755 bash run.sh "$BUILD" "$OUT/jre" swing\nFor fresh runs with Java already available, combine the standard runs and retain both extra runs:\njq -s \'.[0] as $g | $g + {gpu:$g.clients, xvfb:.[1].clients, supplemental:(.[2].clients + .[3].clients)} | del(.clients,.path)\' "$OUT"/{gl,sw,diagnostic,jre}/results.json > "$OUT/results.json"\nThe two illustrations are gl/live.webp and diagnostic/floem-timeout.webp (only on optical timeout). Keep logs and scratch profiles private.',
        )
    )
