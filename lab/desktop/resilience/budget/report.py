"""Offline chapter: split working sets by lifetime and locate stale returns."""

from base64 import b64encode
from pathlib import Path
from statistics import median

from matrix.report import NAMES

ARMS = {
    "keep": "Keep both",
    "redraw": "Pages only",
    "snapshot": "Snapshot only",
    "evict": "Drop both",
}
CYCLES = (1, 2, 3)


def peak(samples):
    return max(s[2][0] for s in samples.values())


def mib(values):
    return f"{median(values) / 1024:.1f}"


def metric(data, name):
    runs = [data[k][name] for k in ARMS]
    residual = (
        median(r["samples"]["rest"][2][0] - r["samples"]["empty"][2][0] for r in runs)
        / 1024
    )
    failures = sum(max(f["peak"]) > 3 for r in runs for f in r["frames"].values())
    differences = sum(
        data["witness"]["snapshot"][name]["frames"][f"{i}.resize3"]["crc32"]
        != data["witness"]["snapshot"][name]["frames"][f"{i}.resize3.b"]["crc32"]
        for i in CYCLES
    )
    return (
        f"{mib([peak(r['samples']) for r in runs])} MiB",
        f"Desktop median sampled high PSS · rest {residual:+.1f} MiB vs empty · {differences}/3 changed on unchanged redraw",
        bool(failures or differences),
    )


def image(stem, caption):
    encoded = b64encode(Path(__file__).with_name(stem + ".webp").read_bytes()).decode(
        "ascii"
    )
    return f'<figure style="margin:0"><img loading="lazy" width="1120" height="448" style="width:100%;height:auto" src="data:image/webp;base64,{encoded}" alt="{caption}"><figcaption>{caption}</figcaption></figure>'


REPLAY = """# Linux, matrix release tree, sdk/bundle, chat/dist, Xvfb, xauth, mcookie,
# xdpyinfo, D-Bus, fc-match, Pillow/WebP, python-xlib, psutil, dbus-python,
# PyGObject and matrix runtimes. Export TRIAL_ELECTRON, HISTORY_LAVAPIPE,
# TK_LIBRARY as needed; set PATH, LD_LIBRARY_PATH and PYTHONPATH for extracted packages.
# Use free :783 and :784 and a short private executable filesystem.
s=lab/desktop/resilience/budget
r=$(mktemp -d)
unset BUDGET_WITNESS
pair() {
    bash "$s/run.sh" "$M" "$1" "$r/$3" "${@:5}" & a=$!
    bash "$s/run.sh" "$M" "$2" "$r/$4" "${@:5}" & b=$!
    wait "$a" && wait "$b"
}
pair keep evict keep evict
pair snapshot redraw snapshot redraw
pair keep evict w2 e2 egui
BUDGET_WITNESS=1 pair snapshot redraw pixel fresh
python3 -B "$s/collect.py" "$r/keep" "$r/evict" "$r/results.json" "$r/snapshot" "$r/redraw" \\
  --controls "$r/w2" "$r/e2" --witness "$r/pixel" "$r/fresh" --captures "$r/crops"
# --pilots KEEP_DIR EVICT_DIR optionally archives the earlier pre-CRC pilot files.
# Keep home contents and logs private. Use order.json and per-client result.json for audit."""


def section(data, table, bullets, details):
    runs = [r for arm in ARMS for r in data[arm].values()]
    frames = [f for r in runs for f in r["frames"].values()]
    samples = [s for r in runs for s in r["samples"].values()]
    exits = [e for r in runs for e in r["desktop_exit"] + r["guest_exits"]]

    def timing(pairs, stage):
        return f"{median(r['frames'][f'{i}.{stage}']['ms'] for r, i in pairs):.1f}"

    policies = []
    for arm, label in ARMS.items():
        pairs = [(r, i) for r in data[arm].values() for i in CYCLES]
        settled = [r["samples"][f"{i}.settled"] for r, i in pairs]

        changes = [
            r["samples"][f"{i}.hidden"][3][1] - r["samples"][f"{i}.cache"][3][1]
            for r, i in pairs
        ]
        policies.append(
            [
                label,
                settled[0][1],
                mib(changes),
                *[mib([s[j][0] for s in settled]) for j in (2, 3, 4, 5)],
                timing(pairs, "resume"),
                timing(pairs, "edit"),
            ]
        )
    desktops = []
    timing_rows = []
    for name, label in NAMES.items():
        points = [data[k][name]["samples"] for k in ARMS]
        desktops.append(
            [
                label,
                *[
                    mib([s[key][2][0] for s in points])
                    for key in ("empty", "1.resize3", "3.resize3")
                ],
                mib([peak(s) for s in points]),
                mib([s["rest"][2][0] for s in points]),
                mib([peak(s) - s["rest"][2][0] for s in points]),
                mib([s["rest"][2][0] - s["empty"][2][0] for s in points]),
                mib([s["rest"][2][1] - s["empty"][2][1] for s in points]),
            ]
        )
        cells = []
        for k in ARMS:
            f = data[k][name]["frames"]
            cells.append(
                " / ".join(
                    f"{median(f[f'{i}.{step}']['ms'] for i in CYCLES):.0f}"
                    for step in ("resume", "edit")
                )
            )
        timing_rows.append([label, *cells])
    matches = []
    for arm, label in ARMS.items():
        pairs = [
            (r["frames"], data["witness"]["redraw"][name]["frames"], i)
            for name, r in data[arm].items()
            for i in CYCLES
        ]
        matches.append(
            [
                label,
                len(pairs),
                *[
                    sum(
                        f[f"{i}.{step}"]["crc32"] == ref[f"{i}.{target}.b"]["crc32"]
                        for f, ref, i in pairs
                    )
                    for step, target in (
                        ("resize3", "resize3"),
                        ("resume", "resize3"),
                        ("edit", "edit"),
                    )
                ],
            ]
        )
    witness = []
    controls = [r for k in data["witness"].values() for r in k.values()]
    for arm, group in data["witness"].items():
        for step in ("resize3", "edit"):
            draws = [
                tuple(r["frames"][f"{i}.{step}{suffix}"] for suffix in ("", ".a", ".b"))
                for r in group.values()
                for i in CYCLES
            ]
            witness.append(
                [
                    ARMS[arm],
                    step,
                    len(draws),
                    sum(a["crc32"] != b["crc32"] for a, b, _ in draws),
                    sum(b["crc32"] != c["crc32"] for _, b, c in draws),
                    sum(min(a["rgb_span"]) == 0 for a, _, _ in draws),
                    sum(min(c["rgb_span"]) == 0 for _, _, c in draws),
                ]
            )
    return "".join(
        (
            "<h3>Parking a pair of drafts: what stays resident?</h3>",
            f"<p>Four policies × 15 release desktops × three parks. <strong>{sum(len(r['checkpoints']) for r in runs)} logical returns</strong> followed by an acknowledged edit to both drafts. A cached frame can appear quickly and still be wrong. The two offscreen pages cost far more than the pixels copied into the controller.</p>",
            "<p>Each row summarizes 45 parks by separate medians. MiB of proportional resident memory (PSS) 120 ms after the park action and any renderer shutdown; cache return is the drop in controller private MiB immediately on unmapping, before page shutdown. Return and next edit are separate clocks in ms to see the supplied pixels, <strong>not</strong> to prove they are current.</p>",
            table(
                [
                    "Policy",
                    "Pairs kept",
                    "Cache returned",
                    "Desktop",
                    "Controller",
                    "Guest tree",
                    "Xvfb",
                    "Return ms",
                    "Edit ms",
                ],
                policies,
            ),
            bullets(
                [
                    "Keep both: detach the two SDK writers, leave the guest tree alive, retain a four-slot ring and replay its latest pair on reattach. Pages only: unmap all slots but keep both pages; reattach and request fresh paints.",
                    "Snapshot only: retain the latest pair, stop the entire guest tree and replay before relaunch. The first edit pays for reopening. Drop both: no pixels and no guest process while parked; reconstruct on return. Every arm keeps draft strings in the Python controller. Even a fast snapshot is not an interactive session.",
                    "Each pair is 1120 × 448 × 4 bytes across two panes. Fill and overwrite anonymous private mappings using actual guest frames only, up to 7.66 MiB per controller. No system pressure, kernel cache changes or injected ballast. The cache is part of controller memory, not an additional charge.",
                ]
            ),
            "<h3>Desktop alone · MiB</h3><p>Per-column medians across the four fresh processes per presenter. Empty = parked before opening pages. R1/R3 = last equal split before the first/third park. High = maximum observed PSS per run, including rest. Rest = 450 ms after final cache and page release, desktop still alive. Returned = high minus rest; Δ = rest minus empty, also shown for private clean + dirty pages (USS). Differences are paired before taking medians.</p>",
            table(
                [
                    "Desktop",
                    "Empty",
                    "R1",
                    "R3",
                    "High",
                    "Rest",
                    "Returned",
                    "Δ PSS",
                    "Δ USS",
                ],
                desktops,
            ),
            f"<p>{len(samples):,} point samples from /proc smaps_rollup. {sum(v[5] for s in samples for v in s[2:])} denied reads; maximum sampled proportional swap per group {max(v[3] for s in samples for v in s[2:])} KiB. {len(exits)} normal process exits; {sum(e[1] for e in exits)} previously observed descendants still running after the grace check. Zero guest charge after exit means no live tracked guest tree, not proof that every byte was reclaimed. Xvfb is shared over successive clients, not part of the desktop.</p>",
            "<p>Resident snapshots approximate a changing footprint, not unique pages touched or a continuous high-water mark. Shared libraries can move PSS and USS when another process exits. Scans are sequential and skip vanished processes. Disk cache, untracked or detached helpers and device allocations are not accounted for. No slope or leak verdict from three cycles.</p>",
            "<h3>First pixels / following edit · ms</h3><p>Medians of three separate observations per cell. Includes guest work or cache retrieval, pipe transfer, header and X-root comparison. Excludes cache insertion, memory probes, diagnostic screenshots and time parked. The controller requests changes directly; these are not keyboard or scanout latencies.</p>",
            table(["Desktop", *ARMS.values()], timing_rows),
            "<h3>Pixel transfer can pass while a draft is missing</h3>",
            f"<p>{sum(max(f['peak']) <= 3 for f in frames):,}/{len(frames):,} primary paired checks within three RGB levels per channel; {sum(f['reads'] > 1 for f in frames)} required another read after the header. Compare the X-root interior of each pane, excluding five border pixels, to the supplied guest RGBA or initial parked reference. Allow 900 ms for mismatches. This catches presenter errors, not stale content already in the supplied image.</p>",
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:1em">',
            image(
                "before",
                "egui · drop-both repeat, before parking. Both drafts show abc, not the acknowledged abcd. The earlier split is still visible.",
            ),
            image(
                "rebuilt",
                "Same cycle after reconstruction from controller drafts. Both now show abcd and the panes fit.",
            ),
            image(
                "edit",
                "egui · snapshot-only primary, first subsequent edit. Expected abcdz. Left still shows abcd; right has no visible draft.",
            ),
            "</div>",
            f"<p>Separate unchanged-content controls: {len(controls)} new journeys. Ask for two more offscreen paints A and B after the final resize and again after the edit; no extra input or layout changes. Compare whole-pair RGBA CRCs. The snapshot now retains B. Flat means at least one pane had no channel variation inside its border. Changes indicate unstable pixels, not necessarily missing text; equal checksums are not a semantic test.</p>",
            table(
                [
                    "Control",
                    "Stage",
                    "Trials",
                    "First ≠ A",
                    "A ≠ B",
                    "Flat first",
                    "Flat B",
                ],
                witness,
            ),
            "<h3>Which first images matched the settled pair?</h3><p>Both control policies agreed at B in all 45 matched cycles for each stage. Use the pages-only B pair as a cross-run reference at the same client, cycle and draft. Counts below require both full RGBA checksums to match. Compare the first return to the settled pre-park draft and the next edit to its own settled draft. These comparisons are stricter than the presenter check; mismatches alone do not prove text loss.</p>",
            table(
                ["Primary", "Trials", "Pre-park match", "Return match", "Edit match"],
                matches,
            ),
            "<p>Pages only is the one policy whose first returns and following edits all matched these references. It retains the expensive hidden pages. Snapshots moved the cold start to the next edit and replayed the earlier unstable image. The quick returns in the timing table therefore do not buy the same visible result.</p>",
            "<p>The shared guest capture path waits for the requested size and DOM state but the initial image can still trail them. Do not treat this as a toolkit ranking. Recheck the guest generation and content before caching; show a snapshot as a preview until a live update is verified.</p>",
            bullets(
                [
                    "Private Xvfb seats, software requested, 1344 × 900. Keep and drop ran concurrently in opposite desktop orders, then snapshot and pages-only the same way. Dedicated home and controller per attempt. Shared host load, profile warming and policy order confound small differences.",
                    "Use the matrix offscreen Electron guests with bundled SDK and local chat fixtures. Change left width 432 → 688 → 496 → 560, right takes the remainder. Insert successive a–l in both drafts across the resize cycles and z after each return. Check saved draft values, renderer identity continuity or replacement, and post-edit replies. No PTY, network or durable state claim.",
                    "Both initial seat launches lacked Pillow and stopped before a client ran. Include the extracted Python prefix. Separate egui and Tk pilots preceded CRC recording; egui keep/drop repeats supplied diagnostic images. Pilots, repeats and unchanged-content controls are excluded from the primary memory and timing tables.",
                ]
            ),
            details("Replay the four budgets and unchanged-content controls", REPLAY),
        )
    )
