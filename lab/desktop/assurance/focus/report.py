"""Do not infer shortcut delivery from the paint or from the X focus request."""

from statistics import median

from matrix.report import NAMES
from next.report import tabs


def right_effect(e):
    source, case, _, _, _, _, positions = e
    want = [1, 6]
    if case == "steady":
        want[source] += 1
    return positions == want


def metric(data, name):
    pair = data["pair"][name]
    ok = sum(right_effect(e) for e in pair["events"] if e[2] == "receipt")
    lost = sum(
        e[0] in ("early", "paint") and e[4] != "down"
        for e in data["prior"][name]["events"]
    )
    return (
        f"{ok}/8",
        f"Paired effects · {lost} unforced diversions before guard",
        ok != 8 or lost != 0,
    )


def section(data, table, bullets, figure):
    arms = []
    for k, label in [("prior", "Request only"), ("guarded", "Verify")]:
        for case, title in [
            ("early", "Before paint"),
            ("paint", "After highlight"),
            ("divert", "Move focus before check"),
            ("after", "Move focus after check"),
            ("stall", "Stop receiver"),
        ]:
            group = [e for n in NAMES for e in data[k][n]["events"] if e[0] == case]
            arms.append(
                [
                    label,
                    title,
                    len(group),
                    sum(not e[1] for e in group),
                    *[
                        sum(e[4] == v for e in group)
                        for v in ("sink", "withheld", "down")
                    ],
                    sum(e[6] for e in group),
                ]
            )
    pairs = [e for n in NAMES for e in data["pair"][n]["events"]]
    rows = []
    for case, title in [
        ("steady", "Stable owner"),
        ("divert", "Other window"),
        ("return", "Leave and return"),
        ("renew", "Writer replaced"),
    ]:
        group = [e for e in pairs if e[1] == case]
        rows.append(
            [
                title,
                sum(e[0] != e[3] for e in group),
                *[
                    sum(not right_effect(e) for e in group if e[2] == policy)
                    for policy in ("preflight", "receipt")
                ],
            ]
        )
    clients = []
    for n, label in NAMES.items():
        swing = [e for e in data["prior"][n]["events"] if e[0] in ("early", "paint")]
        pair = data["pair"][n]
        clients.append(
            [
                label,
                len(swing),
                sum(not e[1] for e in swing),
                sum(e[4] == "sink" for e in swing),
                len(pair["events"]),
                f"{median(e[5] for e in pair['events']):.2f}",
                metric(data, n)[0],
            ]
        )
    return (
        "<h3>First, catch the missing key</h3><p>On the original endurance run, the Swing presenter did not acknowledge Down after 128 good cycles. That older runner requested focus and waited for a selection pixel, not the toolkit’s focus proxy. Put an observable neutral window on the same private X server and trace where the key goes.</p>"
        + table(
            [
                "Policy",
                "Condition",
                "n",
                "Not focused yet¹",
                "Sink",
                "Withheld",
                "App",
                "Applied",
            ],
            arms,
        )
        + "<p>¹ Immediately after requesting focus, before waiting for the proxy. Sink counts are actual Down events at the neutral window. The guarded path waits for ownership, checks it again before sending and discards replies after a writer change. This is not an OS-wide keyboard grab.</p>"
        + bullets(
            [
                "Swing sent two early presses and one post-highlight press to the neutral window without a forced diversion. The ownership wait eliminated all three in the matched arm. A separate early press reached Swing even though the prior observation still showed the other owner. This demonstrates a race compatible with the original timeout, not its proven cause.",
                "Switching focus before the final check withheld all 45 intended presses. Switching immediately afterward still delivered 45/45 to the other window. Holding the presenter process for 80 ms and replacing the writer before reading its response resulted in 45 stale replies applied without a guard and none with it.",
                "Both arms use real list presenters, not the release workspace binaries. Run on two Xvfb seats in opposite order. Ten ordinary remaps per case per client, 80 on Swing. The three injected conditions use three repeats each. Keep the same process and finish on a distinct Up receipt.",
                "In the earlier setup, moving input after unmapping tripped the neutral-owner assertion on Tk. Moving it before hiding and recording the actual owner completed all 15. Keep these setup failures separate from missing commands. The data download retains the initial request, verified, pilot and Tk records.",
            ]
        )
        + "<h3>Then replace the sink with another real client</h3><p>Run two instances of each presenter side by side. After checking ownership, switch focus, switch away and back, or replace the logical writer in place. Record which process actually acknowledged Down. Compare applying that reply directly with requiring both the originating window and its unchanged writer generation.</p>"
        + tabs(
            "shortcut-view",
            [
                (title, figure("assurance/focus/" + key + ".webp", caption))
                for title, key, caption in [
                    (
                        "Preflight only",
                        "preflight",
                        "Qt · Down was meant for Ridge. The wrong selection advanced on Review after a last-instant focus switch.",
                    ),
                    (
                        "Check at receipt",
                        "receipt",
                        "Qt · Review still received Down. Its reply could not advance either selection. No automatic resend.",
                    ),
                ]
            ],
        )
        + table(
            [
                "After preflight",
                "Other process /60",
                "Preflight wrong /30",
                "Receipt wrong /30",
            ],
            rows,
        )
        + "<p><strong>Receipt validation prevented all 90 invalid movements while retaining all 30 valid ones.</strong> Both policies test both directions. Check the new highlights in both windows and Up on each. The effect is a selection in the shared controller. This cannot undo a shortcut that an external application executed internally, nor make typing private after delivery.</p>"
        + table(
            [
                "Presenter",
                "Ordinary n",
                "Proxy late",
                "Sink",
                "Paired n",
                "Receipt ms¹",
                "Bound",
            ],
            clients,
        )
        + "<p>¹ Median synthetic Down to native stdout acknowledgment across 16 paired events. The setup changes focus intentionally and measures a local pipe, not physical keyboard latency. The continuation below is a different, much slower run.</p>"
    )
