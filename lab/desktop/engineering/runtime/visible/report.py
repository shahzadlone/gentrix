"""Return-to-visible evidence for the engineering report."""


def chapter(data, table, figure, bullets, fixed):
    groups = data["groups"]
    same, other = groups["same"], groups["other"]
    holds = [t["released_ms"] for g in (same, other) for t in g["trials"]]
    misses = sum(g["missed"] for g in groups.values())
    reads = [t["reads"] for g in groups.values() for t in g["trials"]]
    read_count = (
        str(reads[0]) if min(reads) == max(reads) else f"{min(reads)}–{max(reads)}"
    )
    width, height = data["crop"][2:]
    assert sum(g["n"] for g in groups.values()) == data["writes"]
    rows = []
    for key, name in [
        ("quiet", "Quiet split"),
        ("noise", "Printing split"),
        ("same", "Build saving"),
        ("other", "Notes saving"),
    ]:
        group = groups[key]
        before = (
            f"{group['before_release']}/{group['n']}"
            if key in ("same", "other")
            else "—"
        )
        rows.append(
            [
                name,
                group["n"],
                group["p50"],
                group["p95"] if group["n"] >= 20 else "—",
                group["max"],
                group["missed"],
                before,
            ]
        )
    results = table(
        [
            "Build terminal",
            "Returns",
            "p50 ms",
            "p95 ms",
            "Max ms",
            "Missed",
            "Before release",
        ],
        rows,
    )
    image = "".join(
        figure("engineering/runtime/campaign/" + stem + ".webp", caption)
        for stem, caption in data["shots"]
    )
    comparison = table(
        ["Same binary", "400 ms poll · p95", "One early read · p95", "Returns per arm"],
        [
            [name, fixed["groups"][key]["p95"], groups[key]["p95"], groups[key]["n"]]
            for name, key in [("Quiet", "quiet"), ("Printing", "noise")]
        ],
    )
    assert fixed["writes"] == data["writes"] and fixed["hold_ms"] == data["hold_ms"]
    base_misses = sum(g["missed"] for g in fixed["groups"].values())
    body = f"""
    <p>A fast socket reply does not mean the answer has appeared. We used the ordinary Qt window on a private Xvfb display, with the title observer and its forced repaint off. XTest typed an arithmetic command. The clock started just before sending Return and stopped when the root-window pixels matched the computed answer on the output row, not the editor or the command echo.</p>
    {comparison}
    <p><strong>What changed?</strong> The original reply often arrived before Bash produced the answer. The next scheduled refresh could be almost 400 ms away. The second arm coalesces one extra read 8 ms after a visible command succeeds. It never sends another key, accelerates no background timer and needs no guess at shell prompts. The control sets GENTRIX_FIXED_POLL, disabling just that read. Control misses: {base_misses}. The table below breaks down the early-read arm.</p>
    {results}
    <p>All {data["writes"]} commands produced the exact next two terminal lines in the original shell. Misses at the {data["deadline_ms"]:,} ms pixel deadline: {misses}. The noisy neighbor printed {data["blocks"]:,} bursts of 128 lines. Its terminal offset advanced between every pair of observations, by {data["neighbor_bytes"]:,} bytes from the first to the last.</p>
    {image}
    <h3>Hold the save, not the window</h3>
    <p>We reselected the active tab through a second client. A Linux file lease held the save at the staging-file open, before the catalog update. Only after the kernel signaled contention did we send Return. We released the lease {min(holds):.1f}–{max(holds):.1f} ms later and checked that the same file became the new signed witness. We alternated which space went first. Build displayed {same["before_release"]} of {same["n"]} answers before its own save resumed, versus {other["before_release"]} of {other["n"]} while Notes was blocked.</p>
    <p><strong>Decision.</strong> Keep the early read in the study. Use keeper output notifications for production: a slow command can still miss the extra read. The same queue handles saves and terminal commands. Move storage off the interactive path, but preserve the ordering barrier for input when a pending change can alter its destination. A faster window cannot unblock the same space’s stalled write.</p>
    <h3>What the clock includes</h3>
    <p>We calibrated 20 distinct output rows in Qt itself. A prompt containing the literal answer failed the match. X Damage notifications triggered {read_count} reads of a {width} × {height} pixel strip per trial; no state request chased the result during timing. After each trial we checked the exact terminal scroll, shell and epoch. Both split runs repeated the same five pauses before Return, one outstanding command at a time.</p>
    <p>These are observed upper bounds including event delivery and readback, not keyboard hardware, compositor or monitor timings. Percentiles use nearest rank among visible results; for six samples p95 is the maximum. This is an injected pause in a real layout save, not a disk benchmark or a model decision. It does not test a device-wide stall or typing ahead.</p>
    """
    return (
        "Visible echo",
        "When does the answer appear?",
        "An adjacent shell and a stalled save test different paths between Return and readable output.",
        body,
    )
