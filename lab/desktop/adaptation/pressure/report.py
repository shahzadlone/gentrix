"""The price of a second reader in a two-slot GPU pool."""

from base64 import b64encode
from collections import Counter
from html import escape
from pathlib import Path

from matrix.report import NAMES

ARMS = ("drain", "greedy", "capped")
WINDOW = range(4, 11)


def fresh(checks):
    return sum(
        c["label"] == f"fast {c['latest']}"
        and c["latest"] in WINDOW
        and not c["latest_pixels"]
        for c in checks
    )


def sound(arm, row):
    counts = Counter(e["result"] for e in row["events"])
    stalled, greedy = arm != "drain", arm == "greedy"
    checks = row["checks"]
    return (
        row["stage"] == "complete"
        and len({e["reference"] for e in row["events"] if "reference" in e}) == 11
        and counts["stopped"] == counts["continued"] == int(stalled)
        and counts["full"] == (6 if greedy else 0)
        and counts["fast"] == (7 if arm == "capped" else 0)
        and counts["rejected"] == (3 if stalled else 1)
        and counts["drawn"]
        == counts["released"]
        == counts["shared"] * 2 + counts["fast"]
        and len(checks) == counts["drawn"] + counts["full"]
        and all(
            not c["pixels"] and bool(c["latest_pixels"]) == (c["sample"] != c["latest"])
            for c in checks
        )
        and fresh(checks) == (1 if greedy else len(WINDOW))
        and row["events"][-1]["held"] == [0, 0]
    )


def metric(data, name):
    runs = data["runs"][name]
    return (
        f"{fresh(runs['capped']['checks'])}/{len(WINDOW)}",
        f"Current fast views with one lease per stalled reader; {fresh(runs['greedy']['checks'])}/{len(WINDOW)} without the cap",
        not all(sound(arm, runs[arm]) for arm in ARMS),
    )


def image(name, caption):
    raw = Path(__file__).with_name(name + ".webp").read_bytes()
    return (
        '<figure style="margin:0;min-width:0"><img loading="lazy" width="704" height="464" '
        f'style="max-width:100%;height:auto" alt="{escape(caption)}" '
        f'src="data:image/webp;base64,{b64encode(raw).decode()}"/>'
        f"<figcaption>{escape(caption)}</figcaption></figure>"
    )


def audit_note(data):
    repeats = data.get("audit", [])
    if not repeats:
        return ""
    compared = [r for r in repeats if r["vs_first"]]
    deltas = [
        d for r in compared for changes in r["vs_first"].values() for d in changes
    ]
    return (
        "<h3>Why compare to that run’s own pixels?</h3>"
        "<p>Iced alone had different root hashes for the same survey across policies in the matrix. "
        f"We repeated Iced on {len(repeats)} fresh seats, first moving the draining control to the front, then starting with each policy in turn. "
        f"The first pass differed on 01–03, regardless of which policy went first. In the {len(compared)} runs that also compared root images directly, "
        f"all {len(deltas)} changes were one pixel at (475, 42) on the padded reference, with a peak channel difference of {max(d['peak'] for d in deltas)}/255. "
        f"The GPU path matched its own expected image on {sum(r['exact'] for r in repeats)}/{sum(r['checks'] for r in repeats)} further checks. "
        "The variation was already present on the host side. These observations don’t identify its cause. Repeats are separate from the matrix counts.</p>"
    )


def section(data, table, bullets, details):
    runs = data["runs"]
    events = [
        e for group in runs.values() for row in group.values() for e in row["events"]
    ]
    checks = [
        c for group in runs.values() for row in group.values() for c in row["checks"]
    ]
    counts = Counter(e["result"] for e in events)
    offers = [e for e in events if e["result"] in ("shared", "fast")]
    totals = Counter()
    rows = []
    for name, title in NAMES.items():
        group = runs[name]
        current = {arm: fresh(group[arm]["checks"]) for arm in ARMS}
        totals.update(current)
        gaps = [
            next(
                (
                    c["latest_pixels"]
                    for c in group[arm]["checks"]
                    if c["label"] == label
                ),
                None,
            )
            for arm, label in (("greedy", "fast 10"), ("capped", "thawed 3"))
        ]
        rows.append(
            [
                title,
                *(f"{current[arm]}/{len(WINDOW)}" for arm in ARMS),
                *(f"{n:,}" if n is not None else "—" for n in gaps),
                "exact" if all(sound(arm, group[arm]) for arm in ARMS) else "check",
            ]
        )
    possible = len(runs) * len(WINDOW)
    resumed = [c for c in checks if c["label"].endswith("catchup")]
    held = [c for c in checks if c["label"] in ("thawed 3", "queued 4")]
    gpu = data["gpu"]
    return (
        "<p><strong>Charge a queued frame to its reader before it’s opened.</strong> "
        f"With two GPU slots and one stopped reader, the other reader stayed current on {totals['capped']}/{possible} offers when its peer could hold only one slot. "
        f"Let that peer claim both and the fast reader stayed current on just {totals['greedy']}/{possible}. "
        f"With both readers draining normally, the same check scored {totals['drain']}/{possible}. No extra capture storage was needed to keep the fast path live.</p>"
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:12px">'
        + image(
            "greedy-fast-10",
            "Qt Widgets · Two credits. At 10 the fast view is still showing 04.",
        )
        + image("capped-fast-10", "One credit · The fast view has reached 10.")
        + image(
            "capped-thawed-3",
            "Same capped run · The resumed reader can still draw its original 03.",
        )
        + "</div><h3>Where the second slot went</h3>"
        + bullets(
            [
                "The broker sent both readers the same GPU crop and acquire fence. After each fast draw and release, the other reader still owned the slot. On survey 03 we replayed the fast reader’s genuine release: even the right slot and serial must not clear its peer’s ownership bit.",
                "In both fault runs we stopped the second process with SIGSTOP after it imported 03, and confirmed the stop with waitpid. The host then painted 04–10. The greedy broker sent 04 to both sockets without waiting for the stopped reader. That single unread message reserved the last free slot. Even after the fast reader released 04, offers 05–10 had nowhere to go.",
                "The capped broker skipped the stopped reader on 04–10, reusing the other slot after each fast release. It did not overwrite 03 or allocate another crop. This trades delivery of every intermediate frame to the slow reader for a current fast view.",
                "Resume with SIGCONT, confirm continuation and collect any pending import receipt. Draw 03 from the old lease, release it, then capture 10 again without repainting. Replay the old release against that reused slot. Release 10 in the opposite order and replay the secondary release while the fast reader still owns it. In the greedy run draw the queued 04 late on a diagnostic canvas to test retention, not freshness. Finally send 11 to both and drain.",
            ]
        )
        + f"<p>{counts['full']} offers refused before capture, {counts['fast']} sent to the fast reader alone. "
        f"After resume, {sum(not c['pixels'] for c in held)}/{len(held)} old leases still drew their original images and {sum(not c['latest_pixels'] for c in resumed)}/{len(resumed)} retry draws matched 10. "
        f"Across all policies: {counts['rejected']} rejected duplicate or stale releases and {counts['released']} accepted releases.</p>"
        + table(
            [
                "Release",
                "Draining",
                "Two credits",
                "One credit",
                "04 vs 10 · px",
                "03 vs 10 · px",
                "Trace",
            ],
            rows,
        )
        + "<p>The first three columns count fast canvases matching the <em>latest host image</em> on 04–10. The next two count mismatched pixels at 10: the greedy fast view and the capped reader’s old lease respectively. A larger count is not a worse toolkit. An exact trace includes the intentional starvation, stale images, release checks and final drain.</p>"
        + audit_note(data)
        + "<h3>What was shared</h3>"
        + f"<p>{escape(gpu['renderer'])} · {escape(gpu['gl'])}. One private Weston GL / Xwayland seat. Each packaged host rasterized structured text twice per change. Three fresh brokers per host, rotating the starting policy across hosts. Each broker authenticated two separately executed local readers on private Unix sockets via SCM_CREDENTIALS. XComposite and DRI3 supplied the window; the broker blitted one 560 × 448 crop per admission. The two-slot RGBA8 budget is {2 * 560 * 448 * 4:,} bytes of nominal image payload, excluding source imports, padding, output textures, canvases and driver memory. This was local admission pressure, not a GPU allocation failure.</p>"
        + f"<p>Of {len(offers)} admitted captures, {counts['shared']} went to both readers. {sum(not e['planes'] for e in offers)} reused imports with only a native acquire fence. Each reader returned a composed DMA-BUF and fence to its own broker canvas and released after glFinish. "
        f"We compared {len(checks)} complete 704 × 464 RGB readbacks to independent X root crops on black, including the surround. Peak channel error against the intended image: {max(c['peak'] for c in checks)}/255. The digest prefixes are diagnostics, not the comparison.</p>"
        + "<p>This tests a shared capture policy, not native toolkit export or zero copy. Only the crop pool is shared; the two canvases remain independent. The harness knew when it had stopped the child and deferred that acknowledgement. It does not detect spontaneous hangs, saturate a socket, measure display latency or guarantee progress if the fast reader also stalls. Treat missed previews as stale and refresh from the latest state on return.</p>"
        + details(
            "Replay the two-reader trial and reference audit",
            """# From lab/desktop/adaptation/pressure in the unpacked matrix environment.
# Linux/glibc, C++17, pkg-config, epoxy, libdrm, XCB Composite/DRI3,
# Weston GL + kiosk, Xwayland, xauth, xdpyinfo, glxinfo, dbus-run-session,
# matrix Python dependencies, Java, TRIAL_ELECTRON and TK_LIBRARY.
# Set WESTON_MODULE_MAP for a staged Weston. Keep :830 free.
# OUT is a private scratch directory; named subdirectories must be new.
bash run.sh "$MATRIX_BUILD" "$OUT/matrix"
# Optional shorter trial: append client names after the output directory.
for tag in first second; do
  bash run.sh "$MATRIX_BUILD" "$OUT/$tag" iced
done
for arm in drain greedy capped; do
  bash run.sh "$MATRIX_BUILD" "$OUT/$arm" iced --audit-first "$arm"
done
python3 -B probe.py --collect "$OUT/results.json" "$OUT"/{matrix,first,second,drain,greedy,capped}
# Selected evidence: results.json and matrix/{greedy-fast-10,capped-fast-10,capped-thawed-3}.webp
# Keep diagnostics and other scratch files private.""",
        )
    )
