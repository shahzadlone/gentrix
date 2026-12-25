"""An acquire fence orders writes. It does not reserve a snapshot."""

from base64 import b64encode
from html import escape
from pathlib import Path
from statistics import median

from matrix.report import NAMES


def checks(run):
    return [c for e in run["epochs"] for c in e["checks"]]


def pair(data, name):
    return [
        next(r for r in data[k] if r["client"] == name) for k in ("leased", "overwrite")
    ]


def expected(c, unsafe):
    if c[0] == "lag":
        return (c[3] > 0 and c[5] == 0) if unsafe else (c[3] == 0 and c[5] > 0)
    return c[3] <= int(c[0].startswith("park"))


def metric(data, name):
    safe, control = pair(data, name)
    held = sum(c[0] == "lag" and expected(c, False) for c in checks(safe))
    warning = any(
        r["stage"] != "complete"
        or len(checks(r)) != 38
        or not all(expected(c, unsafe) for c in checks(r))
        or any(len({f[1] for f in e["frames"]}) != 8 for e in r["epochs"])
        for unsafe, r in enumerate((safe, control))
    )
    return f"{held}/4", "Leases intact after three skipped updates", warning


def image(key, caption):
    raw = Path(__file__).with_name(key + ".webp").read_bytes()
    return (
        '<figure style="margin:0;min-width:0"><img loading="lazy" width="704" height="464" '
        f'style="max-width:100%;height:auto" alt="{caption}" '
        f'src="data:image/webp;base64,{b64encode(raw).decode()}"/>'
        f"<figcaption>{caption}</figcaption></figure>"
    )


def times(frames):
    return " / ".join(
        f"{median(f[7] for f in frames if f[3] == 'f' and bool(f[5]) == new):,.0f}"
        for new in (True, False)
    )


def section(data, table, bullets, details):
    stats = []
    results = []
    for title, key in (
        ("Hold until release", "leased"),
        ("Overwrite oldest", "overwrite"),
    ):
        epochs = [e for r in data[key] for e in r["epochs"]]
        frames = [f for e in epochs for f in e["frames"]]
        sent = [f for f in frames if f[3] != "skip"]
        stats.append(
            [
                title,
                len(frames),
                len(frames) - len(sent),
                sum(f[3] == "w" for f in sent),
                len(sent),
                sum(f[5] for f in sent),
                sum(not f[5] for f in sent),
            ]
        )
        results.append([c for r in data[key] for c in checks(r)])
    safe, control = results
    held = [c for c in safe if c[0] == "lag"]
    corrupt = [c for c in control if c[0] == "lag" and expected(c, True)]
    all_checks = safe + control
    regular = [c for c in all_checks if c[0] != "lag" and not c[0].startswith("park")]
    parked = [c for c in all_checks if c[0].startswith("park")]
    epochs = [
        e for key in ("leased", "overwrite") for r in data[key] for e in r["epochs"]
    ]
    replay = [a for e in epochs for a in e["receipts"] if a[0] in ("l", "o")]
    matches = 0
    rows = []
    for name, title in NAMES.items():
        protected, unsafe = pair(data, name)
        samples = [f for e in protected["epochs"] for f in e["frames"]]
        matches += sum(
            x[1] == y[1]
            for x, y in zip(samples, (f for e in unsafe["epochs"] for f in e["frames"]))
        )
        bad = [c for c in checks(unsafe) if c[0] == "lag" and expected(c, True)]
        rows.append(
            [
                title,
                metric(data, name)[0],
                f"{len(bad)}/4",
                f"{median(c[4] for c in bad):,.0f}",
                f"{median(e['lag_us'] for e in protected['epochs']) / 1000:.1f}",
                times(samples),
            ]
        )
    gpu = data["gpu"]
    return (
        "<p><strong>Wait for the reader before reusing a shared texture.</strong> "
        f"With two slots and both busy, skipping three updates kept frame 1 intact in {sum(expected(c, False) for c in held)}/{len(held)} trials. "
        f"Rewriting the oldest slot instead turned frame 1 into frame 5 in {len(corrupt)}/{len(held)} controls. "
        "Both paths used a fresh acquire fence on every write. A completed write is not a promise that those pixels will stay put.</p>"
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));gap:12px">'
        + image(
            "leased",
            "Qt Widgets · Still sample 01 after lag. Look at the title and draft.",
        )
        + image(
            "overwrite", "Same requested lease · Now sample 05. No release was sent."
        )
        + "</div><h3>Where does the copy happen?</h3>"
        + table(
            [
                "Policy",
                "Offered",
                "Skipped",
                "Early writes",
                "Crops / fences",
                "Plane FDs",
                "Fence only",
            ],
            stats,
        )
        + f"<p>The hosts rasterized structured text, not uploaded screenshots. Each accepted write names the live XComposite pixmap, imports its DRI3 planes and blits a 448 px high crop into a broker-owned texture. That is one GPU copy per write. The compositor makes a second blit per draw into its own 704 × 464 canvas. It imports each slot just once per width. This saved {stats[0][-1]} repeated plane transfers on the protected path, <strong>not</strong> the crop or composition work.</p>"
        + f"<p>Broker → compositor: zero image payload bytes on the Unix socket; {gpu['packet_B']} B per write header and {gpu['receipt_B']} B per admission receipt, plus SCM_RIGHTS, kernel overhead and separate controls. AB24 slots used one plane, implicit modifier (not proof of linear layout). Validation itself copied pixels back: {sum(row[1] for row in stats)} independent X root crops and {len(all_checks):,} GL readbacks of {704 * 464 * 4:,} B each. No claim of end-to-end zero copy, driver traffic, scanout or toolkit-native texture sharing.</p>"
        + "<h3>Park while the producer keeps painting</h3>"
        + bullets(
            [
                "At each split (560 → 432 → 688 → 560 px), admit 1 and 2. Show 1 at quarter size; withhold both releases through 3–5. The protected broker drops those offers before capture. The control writes slot 0 again, ordered by fresh fences, deliberately breaking its lease without racing an active GPU read. Draw leases 1 and 2 at full size, checking against their original root images and separately against 5 for lease 1.",
                "Admission just queues an EGL wait/import. Only a glFinish release matching epoch, slot and frame permits reuse. Release both, show 6, park 7, release 6 and publish 8 in its slot. Resume 7 and show 8. Drain both remaining leases before resize. After the last host exits, replay 8 again, then clear. This is cooperative retention, not invalidation of an exported handle.",
                f"Rejected {len(replay)} replayed release receipts: {sum(a[0] == 'o' for a in replay)} from an earlier width generation with the same slot and serial, the rest for a previous serial in the same generation. Open descriptors sampled after admitting 2 at each split: {', '.join(f'{a} broker / {b} compositor' for a, b in sorted({tuple(e['fds']) for e in epochs}))}. These are snapshots, not a leak proof.",
            ]
        )
        + f"<p>{len(regular)} other full-size and clear checks peaked at {max(c[3] for c in regular)}/255 RGB error; {len(parked)} bilinear park checks at {max(c[3] for c in parked)}/255. Comparisons include the entire black margin and any vacated area. On a wrong lease, a median {median(c[4] for c in corrupt):,.0f} pixels changed. The two seats had {matches}/{stats[0][1]} matching root-image hash prefixes for the same client and sample.</p>"
        + table(
            [
                "Release",
                "Held 1",
                "1 became 5",
                "Wrong px",
                "Hold ms",
                "New / reuse µs",
            ],
            rows,
        )
        + "<p>Counts across four widths. Wrong pixels: median for overwritten leases. Protected seat medians: elapsed from offering 1 through observing 5 including host and verification work; then broker start through admission for a new slot / reused slot. The latter excludes host drawing, consumer presentation and validation. New slots always come first. This is controlled lag, not throughput, asynchronous queue depth or a toolkit ranking.</p>"
        + f"<p>{escape(gpu['broker'])} · {escape(gpu['gl'])}. Two private Weston GL / Xwayland seats in parallel, reverse client order on the control seat. X capture still depends on implicit sync after two identical content presentations. Explicit native fences cover only the separate broker → compositor hop. The window stays 1344 × 900. No tests of mixed adapters, compositor crashes or uncooperative peers.</p>"
        + details(
            "Replay the two seats",
            """# From lab/desktop/resilience/surfaces, using the unpacked matrix environment.
# Set TRIAL_ELECTRON and TK_LIBRARY as for the matrix. Need the matrix Python
# dependencies (Pillow, python-xlib, gi), Java, Weston GL + kiosk, Xwayland,
# xauth, glxinfo, D-Bus, C++17, pkg-config, epoxy, libdrm, XCB Composite/DRI3.
# Private displays :751 and :752 must both be free. OUT must not exist.
bash run.sh \"$MATRIX_BUILD\" \"$OUT\"
# OUT/results.json contains both traces. Images: OUT/{leased,overwrite}/lag.webp
# For a smaller run append client names, e.g. qt floem imgui.""",
        )
    )
