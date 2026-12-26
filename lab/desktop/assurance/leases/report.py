"""Lifetime of a snapshot when its reader never returns the lease."""

from base64 import b64encode
from collections import Counter
from html import escape
from pathlib import Path

from matrix.report import NAMES

HOLD = (
    "refusal",
    "full 5",
    "full 6",
    "full 7",
    "late",
    "death",
    "restart refusal",
    "before commit",
)


def exact(check, sample):
    return (
        check.get("sample") == sample
        and check["pixels"] == 0
        and check.get("other_pixels", 1) > 0
    )


def summary(row, late=False):
    checks = {c["label"]: c for c in row["checks"]}
    held = sum(
        exact(checks.get(label, {}), 4 if late and i >= 4 else 1)
        for i, label in enumerate(HOLD)
    )
    events = row["events"]
    counts = Counter(e["result"] for e in events)
    recovered = exact(checks.get("recovered", {}), 8)
    edited = exact(checks.get("input", {}), 9) and row.get("key") == "v"
    ok = (
        row["stage"] == "complete"
        and len({e["reference"] for e in events if "reference" in e}) == 9
        and exact(checks.get("initial", {}), 1)
        and held == len(HOLD)
        and recovered
        and edited
        and counts["refused"] == 2
        and counts["full"] == counts["rejected"] == 3
        and counts["lost"] == counts["reaped"] == counts["authenticated"] == 1
        and counts["stale"] == int(not late)
        and events[-1]["held"] == [0, 0]
    )
    return held, recovered, edited, ok


def metric(data, name):
    held, _, _, ok = summary(data["strict"][name])
    control = summary(data["late"][name], True)
    return (
        f"{held}/{len(HOLD)}",
        "Unchanged GL canvas through pressure and reader death",
        not (ok and control[-1]),
    )


def image(name, caption):
    raw = Path(__file__).with_name(name + ".webp").read_bytes()
    return (
        '<figure style="margin:0;min-width:0"><img loading="lazy" width="704" height="464" '
        f'style="max-width:100%;height:auto" alt="{escape(caption)}" '
        f'src="data:image/webp;base64,{b64encode(raw).decode()}"/>'
        f"<figcaption>{escape(caption)}</figcaption></figure>"
    )


def section(data, table, bullets, details):
    rows = []
    protected = list(data["strict"].values())
    both = protected + list(data["late"].values())
    checks = [c for r in both for c in r["checks"]]
    events = [e for r in both for e in r["events"]]
    counts = Counter(e["result"] for e in events)
    held = changed = recovered = typed = 0
    for name, title in NAMES.items():
        strict, late = data["strict"][name], data["late"][name]
        n, fresh, key, ok = summary(strict)
        held += n
        recovered += fresh
        typed += key
        control = {c["label"]: c for c in late["checks"]}.get("death", {})
        changed += exact(control, 4)
        edit = {c["label"]: c for c in strict["checks"]}.get("input", {})
        rows.append(
            [
                title,
                f"{n}/{len(HOLD)}",
                sum(e["result"] == "rejected" for e in strict["events"]),
                f"{control['other_pixels']:,}" if exact(control, 4) else "check",
                "exact" if fresh else "miss",
                edit["other_pixels"] if key else "miss",
                "pass" if ok and summary(late, True)[-1] else "check",
            ]
        )
    gpu = data["gpu"]
    admissions = [e for e in events if e["result"] == "admitted"]
    return (
        "<p><strong>Keep the last committed image outside the reader’s pool.</strong> "
        f"The broker’s canvas stayed on survey 01 at {held}/{len(protected) * len(HOLD)} checkpoints, even after a forced allocation refusal, a full pool and a dead reader. "
        f"A control that accepted a late but correctly leased image showed survey 04 after the kill in {changed}/{len(protected)} runs. "
        "Neither image was current: by then the host had already painted 07. A stable fallback needs a stale indicator, not a claim that the view is live.</p>"
        '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,290px),1fr));gap:12px">'
        + image(
            "held", "Qt Widgets · Strict after SIGKILL: survey 01, still committed."
        )
        + image("late", "Late control · Same checkpoint, now survey 04.")
        + image(
            "input", "Strict · Survey 08 after restart. The returned v is beside Notes."
        )
        + "</div><h3>One lost release, one live lease</h3>"
        + bullets(
            [
                "Commit 01 and release it. Reuse that slot for 02. Replay the old receipt, then deliberately discard the reader’s genuine release of 02 before it reaches the pool. Even though the reader has finished, the broker must still count that slot as held.",
                "Limit the broker to one allocated crop. Offer 03 with an empty slot but no allocation credit. Restore credit for 04; the reader imports and keeps it. With both slots accounted for, refuse 05–07 before capture. Draw 04 late. Only the control lets that authenticated but superseded result replace 01.",
                "Have the reader blit 04 again and flush without releasing. Send SIGKILL to that child, require socket EOF and a matching waitpid signal, delete both broker texture names and advance the epoch. Never write into the old exports again. This retires logical ownership; it does not prove when the driver freed storage or that GPU work was still pending at the kill.",
                "Authenticate a new process, set the crop quota to zero, offer 08, then restore credit and retry 08 without repainting. Replay the original release with the same slot and serial but wrong epoch. Check that the canvas changes only on commit. Release 08; send XTest v to the focused host and use its reply in the draft. Replay one more stale serial before committing the edit.",
            ]
        )
        + f"<p>Across both seats: {counts['lost']} lost releases, {counts['refused']} local allocation refusals, {counts['full']} full-pool skips, {counts['rejected']} rejected replays, {counts['reaped']} readers killed and reaped, {sum(e.get('retired', 0) for e in events)} crop textures retired at death. The strict arm restored 08 exactly for {recovered}/{len(protected)} packages and showed the subsequent key for {typed}/{len(protected)}.</p>"
        + table(
            [
                "Release",
                "Held 01",
                "Replays rejected",
                "Late Δ px",
                "08",
                "Key Δ px",
                "Pair",
            ],
            rows,
        )
        + "<p>Strict arm except late Δ (control versus 01 at death) and pair (all checks on both seats). Held counts the eight checks from the first refusal through replacement admission. Key Δ counts pixels changed from 08 when the only model change is the returned character. The driver owns that model, not a toolkit text editor. Input goes to the surviving host, not through the offscreen reader.</p>"
        + "<h3>What crossed the process boundary?</h3>"
        + f"<p>{escape(gpu['renderer'])} · {escape(gpu['gl'])}. Two private Weston GL / Xwayland seats in parallel, reversed client order on the control seat. Each real release rasterized structured text twice per change. The shared lab broker used XComposite and DRI3 to import the window, then blitted a 560 × 448 pane into one of two RGBA8 textures. Their nominal payload is {2 * 560 * 448 * 4:,} bytes together, not a VRAM measurement. The quota covers these crops only, not source imports, output canvases, padding or driver queues. Refusal is a deterministic local policy before allocation, not a driver OOM or system memory stress.</p>"
        + f"<p>The reader is a separately executed process on a fresh private Unix socket. Linux {escape(gpu['reader_auth'])} on its greeting must match the spawned PID and local UID/GID. Each composition must match the request’s epoch, slot and serial on that channel. Strict additionally checks the sample against the latest offer. This authenticates a local peer, not its honesty or every pixel. No handle revocation, cryptographic image signature or protection against a cooperating peer forwarding its descriptors.</p>"
        + f"<p>Each of {len(admissions)} admissions sent an EGL native acquire fence; {sum(not e['planes'] for e in admissions)} reused an import with just the fence. The reader blitted into a separate output texture and returned its DMA-BUF and fence for composition. The broker waited and copied accepted results into its own persistent canvas. A fence orders access; only an exact release after glFinish permits slot reuse. X capture itself relies on implicit synchronization. This tests shared infrastructure, not native toolkit texture export or zero copy.</p>"
        + f"<p>{len(checks)} broker glReadPixels checks against independent X root crops including the black surround, peak RGB error {max(c['peak'] for c in checks)}/255 against each arm’s expected image. Hash prefixes in the trace are diagnostic; comparisons use all pixels. The control intentionally permits the stale commit. One scripted failure sequence per seat and client, synchronized commands, one GPU. This does not measure scanout, arbitrary crash timing, hangs, recovery latency or long-run resource use.</p>"
        + details(
            "Replay reader death and the late control",
            """# From lab/desktop/assurance/leases with the unpacked matrix environment.
# Need Linux/glibc, C++17, pkg-config, epoxy, libdrm, XCB Composite/DRI3,
# Weston GL + kiosk, Xwayland, xauth, xdpyinfo, glxinfo, dbus-run-session,
# matrix Python dependencies, Java, TRIAL_ELECTRON and TK_LIBRARY.
# For staged Weston modules set WESTON_MODULE_MAP as for the matrix.
# Private :801 and :802 must be free. OUT must not exist.
bash run.sh "$MATRIX_BUILD" "$OUT"
# Append selected names (e.g. qt swing) for a shorter run.
# Evidence: OUT/results.json, OUT/{strict,late}/{death,input}.webp
# Other files, including diagnostics, stay private.""",
        )
    )
