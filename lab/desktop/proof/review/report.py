"""A visible preview, an in-flight request and a review inbox are different evidence."""

from base64 import b64encode
from html import escape
from pathlib import Path
from statistics import median

from matrix.report import NAMES

HERE = Path(__file__).resolve().parent
SEATS = {"gpu": "GL", "xvfb": "Xvfb"}
REPLAY = """# Matrix runtime plus Git, Python, Pillow (WebP), DejaVu Sans + Mono,
# python-xlib, unshare -Ucn, XTEST, xauth, GL Weston / Xwayland and Xvfb.
# Set TK_LIBRARY if Tk is staged outside the system Tcl/Tk directories.
# M/release contains the 15 extracted clients. Use a new short private R.
d=lab/desktop/proof/review
apps=(egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk)
reverse=(tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui)
bash "$d/run.sh" "$M/release" "$R/soft" "${reverse[@]}" & soft=$!
REVIEW_PATH=gpu bash "$d/run.sh" "$M/release" "$R/gl" "${apps[@]}"
wait "$soft"
mkdir "$R/export"
python3 -B "$d/collect.py" "$R/gl" "$R/soft" "$R/export"
# Keep raw logs, scratch checkouts and mailboxes private. The recorded export
# also includes --pilot GPU_DIRECTORY XVFB_DIRECTORY from the earlier parser."""


def matched(frame):
    return max(frame["peak"]) <= 3


def score(row):
    return sum(matched(frame) for frame in row["frames"].values())


def metric(data, name):
    pairs = [data[seat][name] for seat in SEATS]
    passed = sum(score(row) for row in pairs)
    return (
        f"{passed}/28",
        "Review frames · both panes across two seats",
        passed != 28 or any(row["stage"] != "complete" for row in pairs),
    )


def pictures(data, steps):
    parts = []
    for seat, name, step, file in data["shots"]:
        if step not in steps:
            continue
        label = f"{NAMES[name]} · {SEATS[seat]} · {steps[step]}"
        if not matched(data[seat][name]["frames"][step]):
            label += " · pixel mismatch"
        encoded = b64encode((HERE / file).read_bytes()).decode("ascii")
        parts.append(
            f'<figure style="margin:1em 0"><img loading="lazy" width="1120" height="448" '
            f'style="width:100%;height:auto" alt="{escape(label)}" src="data:image/webp;base64,{encoded}">'
            f"<figcaption>{escape(label)}. Private display readback; arrival order left, guarded right.</figcaption></figure>"
        )
    return "".join(parts)


def section(data, table, bullets, details):
    rows = [data[seat][name] for name in NAMES for seat in SEATS]
    complete = [row for row in rows if row["stage"] == "complete"]
    failures = []
    summary = []
    for name, label in NAMES.items():
        cells = [label]
        for seat, path in SEATS.items():
            row = data[seat][name]
            issues = [
                step for step, frame in row["frames"].items() if not matched(frame)
            ]
            if row["stage"] != "complete":
                issues.append(row["stage"] + ": " + row["error"])
            if issues:
                failures.append(f"{label} · {path}: " + ", ".join(issues))
            visible = row["frames"].get("tail")
            cells.extend(
                [
                    f"{row['tail_ms']:.0f}" if visible and matched(visible) else "miss",
                    f"{score(row)}/14",
                    "2 in · 3 refused" if row["stage"] == "complete" else row["stage"],
                ]
            )
        summary.append(cells)
    valid = sum(score(row) == 14 for row in complete)
    n = len(complete)
    sent = sum(row["offers"][-1]["counts"]["guarded-Robin"] for row in complete)
    refused = sum(
        offer["decision"] != "delivered" for row in complete for offer in row["offers"]
    )
    control = sum(
        sum(v for k, v in row["offers"][-1]["counts"].items() if k.startswith("naive-"))
        for row in complete
    )
    burst = [row["burst_ms"] for row in complete]
    tail = [row["requests"][2] for row in complete]
    body = [
        (
            f"<p><strong>{valid}/{len(rows)} journeys matched both panes at every stop. {n}/{len(rows)} passed the inbox checks.</strong> "
            "The distinction matters: the driver could still send a selection when its preview was not visible. An inbox receipt alone cannot establish what the reviewer saw.</p>"
        ),
        "<h3>Which page wins?</h3>",
        (
            "<p>Each release workspace received XTEST keys on a private Linux display. F, M, E requested the first, middle and last ten rows without waiting for a reply. "
            "A separate process served a 64,000,000-byte synthetic survey through pipes. Every operation incurs 40 ms each way; the two older page replies wait behind explicit gates. "
            "The last page arrived first. Then row 500,001 and finally row 1 displaced it in the left pane. The right pane compared request IDs and stayed at row 999,991.</p>"
        ),
        pictures(data, {"late first": "oldest reply arrives last"}),
        bullets(
            [
                f"Each page used one 640-byte pread, not a whole-file transfer. The largest last-page response was {max(t['down'] for t in tail)} bytes of JSON including framing. Control notifications, rendering and the local desk pipe are separate. No link-rate cap.",
                f"Median first key to third request: {median(burst):.1f} ms. Median last-page request to reply: {median(t['ms'] for t in tail):.1f} ms. The table times the entire burst through the matching tail pixels, including three 20 ms key holds. A miss is not a latency.",
                "Next M: kill the provider after it confirms the read, before it releases the page. Demand EOF and a killed process. The left pane keeps its stale page; the right clears. Start a new provider and request the tail again.",
            ]
        ),
        "<h3>What reached the recipient?</h3>",
        (
            f"<p>The unguarded route wrote all {control} proposals. The guarded route delivered {sent} exact selections to Robin and refused {refused} others. "
            "Each Enter exercised both policies. After every attempt, compare every record in separate local inbox files, including the destination, range, revisions, padding and line endings. No chat service or model invocation.</p>"
        ),
        table(
            ["Action", "Unconditional delivery", "Revalidate before writing"],
            [
                [
                    "Select lines 999,993–999,995",
                    "Robin · 192 bytes",
                    "Robin · same three lines",
                ],
                [
                    "Select hunk 2 for Robin, then switch to Jules",
                    "Jules gets the hunk",
                    "Recipient changed",
                ],
                [
                    "Back to Robin; inject 9 L instead of 4 L",
                    "Altered bytes arrive",
                    "Content changed",
                ],
                [
                    "Replace 4 L / south with 6 L / ridge in flight",
                    "Old hunk arrives",
                    "Revision changed · clear preview",
                ],
                [
                    "Reopen Changes and reselect",
                    "Updated hunk arrives",
                    "Robin · updated hunk only",
                ],
            ],
        ),
        pictures(
            data,
            {
                "wrong recipient": "recipient changed after selection",
                "stale": "worktree changed while queued",
                "delivered": "fresh selection",
            },
        ),
        (
            "<p>Changes used a real Git index in each disposable checkout, not a commit. Two two-line replacements were compared with <code>git diff -U0</code>. Down and S chose only the second hunk, lines 9–10, with deletions and additions. "
            "The provider rebuilt the range at delivery using the place, path, index blob, SHA-256 of the working text and exact line content. The concurrent edit was the same byte length, after queuing and before revalidation. Files used an immutable page digest, not a whole-file revision.</p>"
        ),
        details(
            "Delivered hunk · exact text", complete[0]["offers"][-1]["message"]["text"]
        ),
        "<h3>Review evidence by client</h3>",
        table(
            [
                "Desk",
                "GL tail ms",
                "GL frames",
                "GL guarded",
                "Xvfb tail ms",
                "Xvfb frames",
                "Xvfb guarded",
            ],
            summary,
        ),
        "<p>After the header changed, compare both interiors in one root capture with the supplied images. Exclude five edge pixels per pane; allow at most 3/255 in any RGB channel for a match within 650 ms. Continue synthetic input after a miss to diagnose delivery independently.</p>",
        bullets(failures) if failures else "",
    ]
    if "pilot" in data:
        body.append(
            "<p><strong>Earlier harness failures, not counted above.</strong> In 28 pilot runs the byte oracle caught a parser consuming the newline immediately before the second hunk. Split at the header without swallowing the newline. Two Tk launches failed before review because the staged Tcl scripts were not located; set TK_LIBRARY. The pilot records remain separate.</p>"
        )
    body.extend(
        [
            "<p>One paired run per client per seat, in parallel and opposite orders, on private :775 GL Xwayland and :776 Xvfb. The Python controller projects both policies as pane images; the packaged clients handle real input and presentation, not native file trees or Git widgets. No actual remote network, account, authorization test, arbitrary paths, conflict parsing, transactional write guarantee or physical scanout measurement. Do not use these samples as a toolkit ranking.</p>",
            details("Reproduce the review experiment", REPLAY),
        ]
    )
    return "".join(body)
