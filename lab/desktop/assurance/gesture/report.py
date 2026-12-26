"""Measure local notebook effects, not just press coordinate accuracy."""

from matrix.report import NAMES
from next.report import tabs

CASES = {
    "steady": "Same target",
    "neighbor": "Harmless reflow",
    "cross": "Divider crosses press",
    "swap": "Panes swap",
    "return": "Swap and return",
    "park": "Park and recover",
    "escape": "Cancel key",
    "other": "Focus leaves and returns",
    "restore": "New writer, identical pixels",
    "outside": "Pointer leaves target",
}


def events(data, name, kind="bound"):
    return [
        s
        for seat in ("gripg", "gripx")
        for s in data[seat][name]["samples"]
        if s[1] == kind
    ]


def correct(s):
    expected = {"steady": ["B-0"], "neighbor": ["A-0"]}.get(s[0], [])
    return s[7] == expected and s[5] == (expected[0][0] if expected else None)


def metric(data, name):
    ok = sum(map(correct, events(data, name)))
    first = sum(len(data[k][name]["samples"]) for k in ("gesture", "gesturex"))
    return (
        f"{ok}/20",
        f"Bound title actions · initial content trials {first}/40 completed",
        ok != 20 or first != 40,
    )


def section(data, table, bullets, figure):
    bound = [s for name in NAMES for s in events(data, name)]
    latest = [s for name in NAMES for s in events(data, name, "latest")]
    rows = []
    for key, label in CASES.items():
        b = [s for s in bound if s[0] == key]
        l = [s for s in latest if s[0] == key]
        rows.append(
            [
                label,
                "Save" if key in ("steady", "neighbor") else "Cancel",
                sum(not correct(s) for s in l),
                sum(not correct(s) for s in b),
                sum(bool(s[7]) for s in b),
            ]
        )
    return (
        "<p>Start on Review at x = 560 relative to the workspace. Hold the mouse while Ridgeline grows from 512 to 608 px. Release without moving. Where should a local review note go?</p>"
        + tabs(
            "gesture-stage",
            [
                (label, figure("assurance/gesture/" + image + ".webp", caption))
                for label, image, caption in [
                    (
                        "Press",
                        "down",
                        "Qt · both notes are empty. The press is 48 px inside Review.",
                    ),
                    (
                        "Use newest",
                        "latest",
                        "The release now lands in Ridgeline. Its draft row shows the misplaced note.",
                    ),
                    (
                        "Bind to press",
                        "bound",
                        "The pane underneath changed. Cancel rather than acting on either pane. Both rows still say Not saved.",
                    ),
                ]
            ],
        )
        + f"<p><strong>{sum(map(correct, bound))}/{len(bound)} correct outcomes</strong> with the bound policy, including {sum(bool(s[7]) for s in bound)} legitimate saves. Using the newest target alone produced {sum(not correct(s) for s in latest)} unwanted saves. Of these, {sum(s[2] != s[5] for s in latest)} crossed into another pane. The others ignored cancellation or a changed interaction lifetime.</p>"
        + table(
            [
                "Held gesture",
                "Intent",
                "Latest · wrong",
                "Bound · wrong",
                "Bound · saves",
            ],
            rows,
        )
        + bullets(
            [
                "Each row compares 30 pairs: 15 applications on accelerated Xwayland and software Xvfb. The same two policies run in alternating order. The notebook is a local fixture, not an actual agent draft. The rows above show outcomes, not estimated human error rates.",
                "Require both the host’s exact native mouse-down echo and the server button mask. Change the view while held. Query the X pointer on release, write a note file for the chosen pane and generation, then verify the notebook and the visible title and draft against ten screen references. This is not a native mouse-up callback or physical scanout.",
                "Bind identity at press. Invalidate it on departure, writer replacement, loss of focus or cancellation. A sibling can still reflow while the pressed pane stays put. The fixture uses its supported V key for cancel. The visually identical replacement changes a controller lease, not an agent process.",
            ]
        )
        + "<h3>Why use a dedicated grip?</h3>"
        + figure(
            "assurance/gesture/electron-mismatch.webp",
            "Electron · moving through selectable content highlighted text across both panes. This is real text selection, not a corrupt frame.",
        )
        + "<p>The first attempt used the transcript as the drag surface. It finished 578 of 600 gestures. Electron failed the exact pixel check on the last movement on both seats. Even moving to a selectable title failed the repeated-click control. The follow-up limited non-selectability to the Electron title in a private build, moved the hit region to the header for all hosts and added 32 ms between gestures. All 600 finished. This is a combined treatment, not a timing prescription.</p>"
        + "<p>Rune GL stopped after two actions when a third press never arrived. An immediate repeat stopped after three. Later, all three extra sessions at each spacing on both displays completed. That leaves the intermittent press loss open. Do not compensate by sleeping or replaying a destructive click.</p>"
        + table(
            ["Host", "Body GL /20", "Body Xvfb /20", "Grip GL /20", "Grip Xvfb /20"],
            [
                [
                    label,
                    *[
                        len(data[k][n]["samples"])
                        for k in ("gesture", "gesturex", "gripg", "gripx")
                    ],
                ]
                for n, label in NAMES.items()
            ],
        )
    )
