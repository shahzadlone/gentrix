"""Keep upstream traffic, host input and observed workspace pixels separate."""

from base64 import b64encode
from pathlib import Path
from statistics import median

from matrix.report import NAMES

HERE = Path(__file__).resolve().parent
MODES = ("full", "damage")
SEATS = ("gpu", "xvfb")


def photo(name, caption):
    encoded = b64encode((HERE / name).read_bytes()).decode("ascii")
    return (
        '<figure style="min-width:0;margin:0"><img loading="lazy" width="1344" height="900" '
        f'style="max-width:100%;height:auto" alt="{caption}" src="data:image/webp;base64,{encoded}">'
        f"<figcaption>{caption}</figcaption></figure>"
    )


def upstream(events):
    return sum(p[3] for event in events for p in event["packets"])


def ms(events, *keys):
    return median(sum(e[key] for key in keys) for e in events) / 1000


def section(data, table, bullets, details):
    size = len(data["pattern"])
    lookup = {
        (seat, run["client"], run["mode"]): run for seat in SEATS for run in data[seat]
    }
    assert len(lookup) == 4 * len(NAMES)
    pairs = {
        seat: [
            name
            for name in NAMES
            if all(lookup[seat, name, mode]["stage"] == "pass" for mode in MODES)
        ]
        for seat in SEATS
    }
    clean = {mode: [] for mode in MODES}
    fault_runs = []
    rows = []
    for name, title in NAMES.items():
        row = [title]
        for seat in SEATS:
            both = [lookup[seat, name, mode] for mode in MODES]
            if name not in pairs[seat]:
                row.extend(
                    [
                        " / ".join(
                            f"stop {len(r['events'])}"
                            if r["stage"] != "pass"
                            else "pass"
                            for r in both
                        ),
                        "—",
                    ]
                )
                continue
            for run in both:
                clean[run["mode"]].append(run["events"][:size])
            fault_runs.append(both[1]["events"][size:])
            for keys in (("bridge_us",), ("bridge_us", "visible_us")):
                row.append(
                    " / ".join(f"{ms(r['events'][1:size], *keys):.2f}" for r in both)
                )
        rows.append(row)
    costs = []
    for mode in MODES:
        blocks = clean[mode]
        (wire,) = {upstream(block) for block in blocks}
        (host,) = {sum(e["host_B"] for e in block) for block in blocks}
        packets = [packet for e in blocks[0] for packet in e["packets"]]
        costs.append(
            (
                wire,
                host,
                len(packets) * data["command_B"],
                sum(p[4] == "key" for p in packets),
            )
        )
    savings = 100 * (1 - costs[1][0] / costs[0][0])
    pooled = [[event for group in clean[mode] for event in group[1:]] for mode in MODES]
    timings = [
        " / ".join(f"{ms(events, key):.2f}" for events in pooled)
        for key in ("bridge_us", "visible_us")
    ]
    complete = [
        e
        for blocks in (*clean.values(), fault_runs)
        for events in blocks
        for e in events
    ]
    peak = max(max(e["peak"]) for e in complete)
    repairs = [
        e for block in fault_runs for e in block if e["step"].startswith("repair")
    ]
    faults = []
    for sample in zip(*fault_runs, strict=True):
        first = sample[0]
        faults.append(
            [
                first["step"],
                ", ".join(
                    f"{'LR'[side]}{tick} {decision}"
                    for side, _, tick, _, decision in first["packets"]
                ),
                " / ".join(map(str, first["ticks"])),
                f"{upstream([first]):,}",
                f"{ms(sample, 'bridge_us', 'visible_us'):.2f}",
            ]
        )
    return (
        f"<p><strong>Sending changed rectangles cut image traffic by {savings:.1f}% on the first pipe and 0% on the second.</strong> "
        "The guest producer sent fewer pixels to the broker. Every unmodified desktop still took both complete images, including the quiet pane. "
        "Moving the retained buffers into the host would be a different experiment.</p>"
        + table(
            [
                "18 desk updates",
                "Full images",
                "Guest → broker B",
                "Requests B",
                "Broker → host B",
            ],
            [
                [label, keys, f"{wire:,}", commands, f"{host:,}"]
                for label, (wire, host, commands, keys) in zip(
                    ("Full", "Bounded damage"), costs
                )
            ],
        )
        + "<p>Per completed trace. Two synthetic instrument charts advanced on independent schedules: 15 left and 11 right images. "
        "Neither mode sends an unchanged chart upstream. A 560 × 448 opaque RGBA key costs 1,003,531 bytes including its header. "
        "A sparse update costs 74,827 bytes: the old and new cursor strips plus the value, tick and one-pixel comb. "
        "Each side sends a full image at tick 1 and on a theme change at tick 9. Counts include packet metadata and the host’s text header; "
        "the host column measures stdin, not GPU transfers, allocation or scanout.</p>"
        f"<h3>{len(pairs['gpu'])}/15 accelerated and {len(pairs['xvfb'])}/15 software-seat pairs completed</h3>"
        f"<p>Across {len(complete):,} dual-pane checks in completed pairs, the largest RGB channel difference was {peak}/255. "
        "Floem on Xwayland matched twice, then both panes went blank at left tick 3 / right tick 2 in both modes. "
        "The reconstructed buffers were exact and the desk header changed; neither image matched within 1.5 seconds. "
        "The same release cleared both traces on Xvfb. This does not identify the cause.</p>"
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:1rem">'
        + photo(
            "replace.webp",
            "egui · New left source 03 at tick 1. Right source 02 kept moving after the split changed.",
        )
        + photo(
            "floem-damage-mismatch.webp",
            "Floem · Accelerated seat, third update with damage. Both chart areas blank.",
        )
        + "</div><h3>Where the update time went</h3>"
        f"<p>Full / damage in milliseconds. Across matched runs the median bridge cost was <strong>{timings[0]}</strong> "
        f"and the separate host-to-root observation cost was <strong>{timings[1]}</strong>. "
        "Bridge includes the request, drawing, packing, pipe transfer and reconstruction. Sum adds the host write, "
        "header wait and first matching X root read. Neither interval charges the local reference rendering or final pixel comparison. "
        "Table cells are medians of 17 post-initial updates per run; each sum is formed before taking its median. "
        "GL = Weston GL + Xwayland; SW = Xvfb with software rendering requested.</p>"
        + table(["Client", "GL bridge", "GL sum", "SW bridge", "SW sum"], rows)
        + "<p>Short closed-loop samples on a shared machine. The bridge is common Python code, not a toolkit capability. "
        "A smaller first hop did not consistently shorten the observed update. These are not user latency or frame-rate rankings.</p>"
        "<h3>What happens when the rectangles are wrong?</h3>"
        + bullets(
            [
                "A duplicate cannot rewind a pane. Delivering L17 before L16 left L15 on screen. The broker required a key even when L16 arrived late. Right continued to R12. Dropping R13 similarly held R12 while left advanced.",
                f"Across {len(fault_runs)} completed damage traces, {len(repairs)} one-sided repairs restored the missing states. Median timed cost of a repair update: {ms(repairs, 'bridge_us', 'visible_us'):.2f} ms, excluding the wait to detect a gap. A missing final update without a successor would need a separate timeout.",
                "Resizing from 560 / 560 to 624 / 496 invalidated both bases. Replacing only the left source at the same size reset its clock, not the right one. An old-generation patch before rebinding and a late full image afterwards could not overwrite it. Both panes then accepted fresh patches.",
            ]
        )
        + "<details><summary>Every injected event · damage path</summary><p>Expected and observed ticks after publication. "
        "Bytes at the broker inlet include packets deliberately withheld or discarded after reading; releasing a held packet adds no traffic. "
        "Rejections also republish the last valid pair to test the desktop. Median sum across completed damage runs on both seats.</p>"
        + table(["Step", "Disposition", "L / R", "Received B", "Sum ms"], faults)
        + "</details>"
        + details(
            "Method, limits and reproduction",
            "One child process draws two deterministic charts on demand, not live browser pages. Different clocks are scripted, not concurrent producers. A fresh desk per mode; mode order alternates by matrix index. No PTY or remote service. Each source supplies known damage, not a scan of changed pixels. Both modes redraw the chart onto a cached background. The broker accepts a patch only for the bound pane, generation, geometry and base tick. Reordering and loss occur at the receiver, not on the OS pipe. Replacement is a logical source change, not a crash.\n"
            f"Schedule: {data['pattern']} (B = both). Trace bytes include the first image pair; times exclude it. Request is 7 bytes; reply header 11 bytes plus 8 per rectangle. Key = base 0. The broker compares all reconstructed RGBA bytes against fresh full renders from the same drawing code before publishing. After header acknowledgement it checks both panes together via XGetImage, omitting 5 px of border per side. Threshold: maximum absolute channel error ≤3. No compositor presentation timestamp, sustained queue pressure, arbitrary dirty-region discovery, compression or partial host texture upload.\n\n"
            "Linux; Python 3.14, Pillow 13, python-xlib and matrix runtime dependencies, DejaVu Sans Mono, Java, TRIAL_ELECTRON, Weston 15 headless GL, Xwayland glamor, Xvfb, xauth, xdpyinfo, glxinfo, DBus. GLX reported an RX 6800 XT and llvmpipe respectively. Set HISTORY_LAVAPIPE to a working lavapipe ICD JSON. Use an extracted release directory containing all 15 client directories (matrix/build.sh produces packed/). From the repository root, with :762 and :763 unused:\n"
            "s=lab/desktop/boundaries/transport\n"
            "t=$(mktemp -d)\n"
            'bash "$s/run.sh" "$RELEASE" "$t/gl"\n'
            'TRANSPORT_PATH=xvfb bash "$s/run.sh" "$RELEASE" "$t/sw"\n'
            'python3 "$s/collect.py" "$t/gl" "$t/sw" "$t/public"\n'
            "Only public/ contains the portable records and selected lossless captures. The other directories include private logs.",
        )
    )
