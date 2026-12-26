"""Content receipt is different from the shortcut echo."""

from statistics import median

from matrix.report import NAMES

LANES = ("gpu", "xvfb")
POLICIES = {
    "drain": "Finish queue",
    "trim": "Drop unsent",
    "defer": "Wait for capacity",
}


def passed(row):
    return row["phase"] == "complete" and "error" not in row and row["echo"] is not None


def metric(data, name):
    runs = [data[k][name] for k in LANES]
    count = sum(passed(r) for j in runs for r in j["arms"].values())
    if count != 6:
        return f"{count}/6", "Verified returns · GL image delivery interrupted", True
    lo, hi = [j["arms"]["trim"]["return"] for j in runs]
    return (
        f"{lo:.0f} / {hi:.0f} ms",
        "Drop unsent · GL / Xvfb verified return after release",
        False,
    )


def section(data, table, bullets, player):
    all_rows = [data[l][n] for l in LANES for n in NAMES]
    matched = [
        j["arms"] for j in all_rows if all(passed(v) for v in j["arms"].values())
    ]
    held = sum(
        e < j["threshold"]
        for j in all_rows
        for a in j["arms"].values()
        for e in a["held"]
    )
    heard = sum(a["echo"] is not None for j in all_rows for a in j["arms"].values())
    totals = []
    for k, label in POLICIES.items():
        g = [m[k] for m in matched]
        totals.append(
            [
                label,
                len(g),
                len(g[0]["steps"]) - 2,
                f"{sum(s[1] for s in g[0]['steps'][2:]) / 1048576:.2f}",
                *[
                    f"{median(x[t] for x in g):.2f}"
                    for t in ("echo", "return", "total")
                ],
            ]
        )
    rows = []
    for n, label in NAMES.items():
        cells = []
        for lane in LANES:
            group = data[lane][n]["arms"]
            cells.append(
                " / ".join(
                    f"{group[k]['return']:.1f}" if passed(group[k]) else "—"
                    for k in POLICIES
                )
            )
        rows.append([label, *cells])
    return (
        player
        + f"<p><strong>{heard}/90 native F8 replies arrived during the hold.</strong> Across all three policies, {held}/180 before-and-after observations still showed the last complete picture. A responsive shortcut did not guarantee a successful redraw.</p>"
        + table(
            [
                "Policy",
                "Pairs",
                "Frames left",
                "MiB left",
                "Echo ms",
                "Resume ms",
                "Total ms",
            ],
            totals,
        )
        + "<p>Each row covers the same 29 client/display combinations. Medians are computed independently. Echo includes the 20 ms synthetic key hold. Resume starts when the writer may send again. Total starts just before F8, includes another screen check, and ends at the verified return. Neither includes the preceding 80 ms wait. The last score is not the sum of the other medians.</p>"
        + bullets(
            [
                "Finish queue: deliver a frame header and the left half of step 2. Withhold the right half, then press F8. Complete 2, insist on 3 through 6, then cut back to 0. This is the deliberately wasteful control.",
                "Drop unsent: use the same partial write and F8. Finish the packet already in flight, discard steps 3–6, then return to 0. No wire format change. The extra step is still visible by construction.",
                "Wait for capacity: stop before submitting step 2, wait the same interval and receive F8. Submit only the return picture. This models a credit check before writing, not a negotiated graphics protocol. The controlled hold is in the producer, not evidence of an OS pipe filling.",
                "All three start a fresh process with text, then pictures 0 and 1. Reuse seven Terminal zoom frames from the motion studio with the cursor trail. Resize to 1120 × 448, split at 560 and verify both interiors without using the pulse as completion. A final V must return after the pictures.",
            ]
        )
        + table(
            [
                "Client · resume ms",
                "GL · finish / drop / wait",
                "Xvfb · finish / drop / wait",
            ],
            rows,
        )
        + f"<p>Exclude 5 px borders. Require the largest channel mean absolute error across either side below {all_rows[0]['threshold']:.3f}; the closest two references differ by {all_rows[0]['minimum']:.3f}. Transfers include serialization of existing pixels to the pipe and readback, not native vector animation or physical display latency. One trial per arm and seat, rotated policy order with reversed Xvfb order.</p>"
        + f'<h3>Floem heard the command but did not redraw</h3><p>GL stopped on picture 2 for finish and drop, and on the return picture for wait. Those were all the third image submissions. The instrumented stock renderer reproduced all three and logged {data["control"]["misses"]} failed image allocations. The two-slot diagnostic logged {data["slots"]["misses"]} and completed {sum(passed(x) for x in data["slots"]["arms"].values())}/3. Compare the <a href="#variants">same change under native Wayland</a>. No diagnostic credit goes to the release.</p>'
    )
