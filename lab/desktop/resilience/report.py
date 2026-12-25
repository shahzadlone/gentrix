"""One standalone desktop report with measured interaction replay."""

import json
from html import escape
from pathlib import Path
from statistics import median

from matrix.report import NAMES
from next.report import details, section, tabs

from .budget import report as budget
from .hit import report as hit
from .ime import report as ime
from .interruption import report as interruption
from .peer import report as peer
from .surfaces import report as surfaces

HERE = Path(__file__).resolve().parent
TRACKS = {
    "hit": ("Pointer", hit),
    "ime": ("Composition", ime),
    "surfaces": ("GPU buffers", surfaces),
    "budget": ("Parked views", budget),
    "interruption": ("Recovery", interruption),
    "peer": ("Agent inbox", peer),
}
REMAP = """# W = presenter tree from lab/desktop/wide/replay.sh, not matrix/release.
# R = new private scratch directory. Do not interrupt a running monitor.
runner=lab/desktop/wide/run.sh
reverse=(tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui)
GENTRIX_LAB_DISPLAY=792 REMAP_PROBE=direct bash "$runner" "$W" "$R/direct" xvfb & a=$!
GENTRIX_LAB_DISPLAY=793 REMAP_PROBE=marker bash "$runner" "$W" "$R/marker" xvfb "${reverse[@]}"
wait "$a"
# To start a separate long run on an unused private display:
GENTRIX_LAB_DISPLAY=794 SOAK_SECONDS=28800 SOAK_INTERVAL=120 bash "$runner" "$W" "$R/resident" xvfb
# Record stdout alongside samples.jsonl. Failure detail is printed there.
# Set WIDE_SAMPLES=$R/resident/samples.jsonl in the pointer collection recipe."""


def compare(data):
    items = []
    for name, label in NAMES.items():
        cards = []
        for key, (title, report) in TRACKS.items():
            value, text, warn = report.metric(data[key], name)
            cards.append(
                f'<a href="#{key}" class="{"warn" if warn else ""}"><span>{title}</span><b>{escape(value)}</b><small>{escape(text)}</small></a>'
            )
        items.append(
            (
                label,
                f'<h3>{escape(label)}</h3><div class="profile">'
                + "".join(cards)
                + "</div>",
            )
        )
    return (
        tabs("profile", items)
        + """<p>Follow a card to its method and controls. The pointer card uses the updated adapters. The GPU and composition cards show the protected paths. Gold flags a follow-up, not a score. Check the shared failures even when every client passes the same control.</p>
    <p>Six independent tracks ran on one Linux workstation, often at the same time, with clients serialized within each isolated display. These are different experiments, not one fault storm. The accelerated path uses private Weston and Xwayland. Xvfb is a separate software path. Results include shared helpers, system fonts, IPC and host contention. Do not rank toolkits by these timings.</p>"""
    )


def endurance(record, table):
    samples = record["samples"]
    failed = {r["client"] for r in record["failures"]}
    rows = []
    for name, label in NAMES.items():
        group = [r for r in samples if r["client"] == name]
        a, b = group[0], group[-1]
        pss = [
            r["pss_mib"]
            for r in group
            if r.get("pss_mib") is not None and not r["unreadable"]
        ]
        arms = [record[k][name]["cycles"] for k in ("direct", "marker")]
        rows.append(
            [
                label,
                len(group),
                "Interrupted" if name in failed else "Sampled",
                f"{b['seconds'] / 3600:.2f}",
                f"{pss[0]} → {pss[-1]}" if pss else "—",
                f"{a['fds']} → {b['fds']}",
                *[f"{len(c)} / {median(s[1] for s in c):.1f}" for c in arms],
            ]
        )
    return (
        f"""<p><strong>{len(samples):,} successful checks, {len(failed)} interruption.</strong> At {max(r["seconds"] for r in samples) / 3600:.2f} hours of monitor time, 14 presenters were still being sampled. Each hides between two-minute remaps. These are the earlier bounded list presenters, not the two-composer packages above. This extends one run. Never sum checkpoints.</p>
    <p>Swing completed 128 samples. At 15,367.897 seconds the runner logged <code>Down · no command</code> after waiting three seconds. It removed that presenter on failure; this is not evidence that the JVM crashed. The other fourteen continued. The journal supplied the reason; the portable event stream stores only the assertion class.</p>"""
        + table(
            [
                "Presenter",
                "Checks",
                "8 h run",
                "Last h",
                "PSS MiB¹",
                "FDs",
                "Direct · n / ms",
                "Marker · n / ms",
            ],
            rows,
        )
        + """<p>¹ First and last readable process-tree PSS. FDs are for the primary process only. Shared memory attribution can shift when another client exits. Neither a growth trend nor a leak test.</p>
    <h3>Could a fresh visual acknowledgment prevent it?</h3>
    <p>Use two independent Xvfb seats in opposite orders. Hide, immediately remap, assign focus, request a new row, observe the mint selection pixel, press Down, then require the next highlight. The marker arm inserts a distinct twelfth-row paint before the requested row. Columns show completions and median milliseconds from remap through final highlight. A marker tests paint freshness, not keyboard dispatch readiness.</p>
    <p>Both arms completed all 528 cycles, including 192 each for Swing. The short trials did not reproduce the miss. They omit the long idle interval and use the current presenter driver. Keep the failure open. Log focus transitions and application receipt timestamps at the next long run; never silently resend the key.</p>"""
        + details("Run the two controls or a new eight-hour monitor", REMAP)
    )


def resilience(document, table, figure, bullets, caution):
    data = {
        key: json.loads((HERE / key / "results.json").read_text()) for key in TRACKS
    }
    data["monitor"] = json.loads((HERE / "monitor.json").read_text())
    parts = []
    chapters = {}

    def add(key, short, title, lead, body):
        chapters[key] = short
        parts.append(section(len(parts) + 1, key, title, lead, body))

    add(
        "compare",
        "By client",
        "Follow a desktop.",
        "Pick one of 15 clients. Each card opens the corresponding experiment.",
        compare(data),
    )
    add(
        "hit",
        "Pointer replay",
        "Which pane did you click?",
        "Try Immediate, then Confirmed. Keep the same pointer coordinate and watch which agent sits underneath it.",
        hit.section(data["hit"], table, bullets, details)
        + tabs(
            "calibration",
            [
                (
                    f"{w} px",
                    figure(
                        f"resilience/hit/qt-{w}.webp",
                        f"Qt calibration · {w} px split. Labels and divider are native output, not the reconstruction.",
                    ),
                )
                for w in (512, 608)
            ],
        ),
    )
    for key, title, lead in [
        (
            "ime",
            "Where did the candidates go?",
            "Move a split during Pinyin composition. Keep drafts separate and the candidate list near the caret.",
        ),
        (
            "surfaces",
            "Who still needs that frame?",
            "Hold a snapshot while another pane changes. Compare waiting for the reader with writing too early.",
        ),
        (
            "budget",
            "Is the first picture current?",
            "Time both the return and the next edit. Compare the cost of retaining live guest pages with retaining only their pixels.",
        ),
        (
            "interruption",
            "Did Return go through?",
            "Kill the input broker and the window around a submission. Recover without guessing from the terminal image.",
        ),
        (
            "peer",
            "Did the other agent get it?",
            "Lose the reply, change the grant and race four senders of the same request. Separate the inbox record from the image on screen.",
        ),
    ]:
        short, report = TRACKS[key]
        args = [data[key], table, bullets, details]
        if key == "peer":
            args.append(figure)
        add(key, short, title, lead, report.section(*args))
    add(
        "resident",
        "Endurance",
        "One missed key.",
        "An interrupted presenter, a continuing monitor and two shorter controls.",
        endurance(data["monitor"], table),
    )
    add(
        "decision",
        "Decisions",
        "What to build next.",
        "Put the guarantees in the Rust runtime. Let the desktop prove what it displayed and which input it received.",
        bullets(
            [
                "Before acting, verify the visible pane, target and layout revision. Require an explicit editable focus acknowledgment. Prefer a pending divider during composition over a popup left behind in another pane.",
                "Treat a parked picture as a preview until it is current. Budget live guest pages separately from images. Test forced allocation failure and a slow reader that exits without releasing its last frame.",
                "Keep terminal drainage outside the disposable broker. Preserve a bounded history with explicit gaps and reconcile supported submissions by ID. For an ordinary shell with no receipt, show unknown and leave the decision to the user.",
                "Keep sender identity, authorization, delivery and model execution separate. Next test a lost sender, a concurrent worktree switch and an interrupted transfer with both peers restarting.",
            ]
        )
        + caution(
            "No toolkit or database selected. No real agent inference, user documents, native Wayland, macOS or Windows qualification. The peer experiment is a local network simulation with real TLS, not a machine migration.",
            "The data download includes both pointer builds, negative controls and the partial resident trace. No executable bundles, private credentials or unredacted homes are needed to read this report.",
        ),
    )
    return document(
        "Resilience",
        "Who got it?",
        "Two panes, one click. The screen says Review. The latest layout says Ridgeline. Replay the press, then follow the draft, frame and receipt through failure.",
        parts,
        chapters,
        data,
        [
            ("15", "Desktop clients"),
            ("900", "Presses after repairs"),
            ("180", "Primary park cycles"),
            ("60", "Double process losses"),
        ],
        figure(
            "resilience/hit/qt-512.webp",
            "Qt · the old split. A press 560 px from the left edge lands in Review until the divider moves.",
        ),
        css=(HERE / "study.css").read_text(),
        script="\n" + (HERE / "inspect.js").read_text(),
    )
