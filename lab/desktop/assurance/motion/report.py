"""Visualize the same seven source images submitted to both display paths."""

from base64 import b64encode
from pathlib import Path
from statistics import median

from matrix.report import NAMES

POLICIES = {"finish": "Finish first", "reverse": "Reverse now", "cut": "Snap back"}
SEATS = {"motion": "GL · Xwayland", "motionx": "Xvfb"}


def metric(data, name):
    runs = [data[s][name] for s in SEATS]
    ok = sum(r["phase"] == "complete" for r in runs)
    if ok != 2:
        return f"{ok}/2", "Interrupted image delivery · see GL control", True
    return (
        f"{median(r['trials']['reverse']['elapsed'] for r in runs):.0f} ms",
        "Reverse · midpoint of two measured returns",
        False,
    )


def player():
    images = "".join(
        f'<img alt="Parking step {i} of 6" {"hidden" if i != 3 else ""} src="data:image/webp;base64,{b64encode(Path(__file__).with_name(f"park-{i}.webp").read_bytes()).decode()}">'
        for i in range(7)
    )

    def choices(field, labels, selected):
        return (
            '<div class="pick '
            + field
            + '" role="group" aria-label="'
            + field
            + '">'
            + "".join(
                f'<button data-{field}="{key}" aria-pressed="{str(selected == key).lower()}">{title}</button>'
                for key, title in labels.items()
            )
            + "</div>"
        )

    return (
        '<div id="undo">'
        + choices("client", NAMES, "qt")
        + choices("seat", SEATS, "motion")
        + choices("policy", POLICIES, "reverse")
        + f'<div class="film">{images}</div><div id="frames" aria-label="Measured steps" role="group"></div>'
        '<div class="line"><button class="play">Play slowly</button><output id="point"></output></div><p id="verdict" role="status"></p></div>'
    )


def section(data, table, bullets):
    matched = [
        data[s][n] for s in SEATS for n in NAMES if data[s][n]["phase"] == "complete"
    ]
    summary = []
    for key, label in POLICIES.items():
        trials = [r["trials"][key] for r in matched]
        summary.append(
            [
                label,
                len(trials),
                len(trials[0]["after"]),
                f"{median(sum(f[4] for f in t['after']) for t in trials) / 1048576:.2f}",
                f"{median(t['elapsed'] for t in trials):.2f}",
                f"{max(t['elapsed'] for t in trials):.2f}",
            ]
        )
    rows = []
    for n, label in NAMES.items():
        cells = []
        for seat in SEATS:
            r = data[seat][n]
            cells.append(
                " / ".join(f"{r['trials'][k]['elapsed']:.1f}" for k in POLICIES)
                if r["phase"] == "complete"
                else "Stopped before undo"
            )
        rows.append([label, *cells])
    return (
        player()
        + "<p>Click any step to inspect the source picture. Playback is deliberately slowed, not footage. Each reported delay is from this client’s trace. The last visible picture before F8 is step 3. A step higher than 3 after that means continued travel toward Parked after undo.</p>"
        + table(
            [
                "Policy",
                "Matched paths",
                "Frames after F8",
                "Pipe MiB",
                "Median ms",
                "Max ms",
            ],
            summary,
        )
        + bullets(
            [
                "Queue six captured parking steps. Send three, confirm the actual F8 echo, then either finish parking and retrace, discard pending frames and reverse from here, or go straight back. The last policy measures a cut after cancellation, not reduced motion from the start. Verify a separate V command at the end.",
                "Replay identical 1120 × 448 opaque frames across two 560 px panes. Poll the native surface and compare each RGB channel mean absolute error in both interiors, ignoring 5 px at the edges. Require less than 0.6. The nearest two reference images differ by 1.780 on this same maximum-of-means measure. An alternating header alone is insufficient.",
                "Each measurement starts after F8 acknowledgment. It includes writing the frames, waiting for each header and reading back both interiors. No animation clock, physical scanout, rendering of native vector effects or real session termination. This deliberately serialized path measures wasted work, not maximum FPS. The overlapping Linux jobs are not a clean speed ranking.",
            ]
        )
        + table(
            [
                "Release · ms",
                "GL · finish / reverse / cut",
                "Xvfb · finish / reverse / cut",
            ],
            rows,
        )
        + f"<h3>The missing GL trace</h3><p>Floem on GL verified only the initial image and step 1. Step 2 failed before the undo input. The matched diagnostic renderer also stopped there and logged {data['control']['floem']['misses']} image allocation misses. Reusing two image slots in a separate build completed all three policies. Keep that out of the paired medians. The release completed on Xvfb.</p>"
    )
