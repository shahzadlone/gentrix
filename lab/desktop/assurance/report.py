"""Standalone report: can an interrupted interaction still affect the right owner?"""

import json
from html import escape
from pathlib import Path

from matrix.report import NAMES
from next.report import details, section, tabs

from .focus import report as focus
from .freshness import report as freshness
from .gesture import report as gesture
from .history import report as history
from .leases import report as leases
from .motion import report as motion
from .outbox import report as outbox

HERE = Path(__file__).resolve().parent
STUDIES = {
    "motion": ("Undo", motion),
    "gesture": ("Grip", gesture),
    "focus": ("Two windows", focus),
    "freshness": ("Fresh preview", freshness),
    "leases": ("GPU recovery", leases),
    "history": ("Terminal", history),
    "outbox": ("Two restarts", outbox),
}


def profiles(data):
    items = []
    for n, label in NAMES.items():
        cards = []
        for key, (title, study) in STUDIES.items():
            value, detail, warn = study.metric(data[key], n)
            cards.append(
                f'<a class="{"flag" if warn else "ok"}" href="#{key}"><strong>{title}</strong><b>{escape(value)}</b>{escape(detail)}</a>'
            )
        items.append(
            (
                label,
                f'<h3>{escape(label)}</h3><div class="reading">'
                + "".join(cards)
                + "</div>",
            )
        )
    return (
        tabs("desktop", items)
        + """<p>Green describes a completed check, not a general pass. Gold links to a specific interruption or follow-up. Cards describe the shared prototype policies as well as the native clients. Look at the negative controls before comparing implementations.</p>
    <p>All 15 candidates participated in each study. Independent labs ran concurrently. Within each private display jobs ran sequentially. These are separate Linux studies with shared CPU and GPU time, not a simultaneous fault storm or a head-to-head speed ranking. The wide presenter and the dual-pane desktop are different builds.</p>"""
    )


def endurance(data, table):
    samples = data["samples"]
    failures = {r["client"] for r in data["failed"]}
    rows = []
    for n, label in NAMES.items():
        group = [r for r in samples if r["client"] == n]
        mem = [
            r["pss_mib"]
            for r in group
            if r["pss_mib"] is not None and not r["unreadable"]
        ]
        rows.append(
            [
                label,
                len(group),
                f"{group[-1]['seconds'] / 3600:.2f}",
                f"{mem[0]} → {mem[-1]}" if mem else "—",
                f"{max(r['key_ms'] for r in group):.1f}",
                "Interrupted" if n in failures else "Sampled",
            ]
        )
    return (
        f"""<p><strong>{len(samples):,} completed samples</strong> in the same eight-hour request. Fourteen presenters reached {max(s["seconds"] for s in samples) / 3600:.2f} hours of monitor time. The earlier snapshot had 2,018 samples. These records overlap. No additional failure appeared by this cutoff.</p>"""
        + table(
            ["Presenter", "Checks", "Last hour", "PSS MiB", "Max key ms", "Status"],
            rows,
        )
        + """<p>Map, change selection, press Down, verify the next highlight, hide. Repeat every two minutes. Times are monotonic, not wall-clock hours. Maximum key latency excludes the unanswered Swing event. First and last readable process-tree PSS cannot establish a leak. The run did not include real model work or live GUI guests.</p>"""
    )


def assurance(document, table, figure, bullets, caution):
    data = {k: json.loads((HERE / k / "results.json").read_text()) for k in STUDIES}
    data["resident"] = json.loads((HERE / "resident.json").read_text())
    parts = []
    chapters = {}

    def add(key, title, lead, body, short=None):
        chapters[key] = short or STUDIES[key][0]
        parts.append(section(len(parts) + 1, key, title, lead, body))

    add(
        "compare",
        "Pick a client.",
        "Seven ways to change your mind, lose a window or recover one. Choose any result to see what the test actually did.",
        profiles(data),
        "By client",
    )
    add(
        "motion",
        "Undo before it lands.",
        "A tab is halfway to Parked when F8 arrives. Compare finishing the old motion, reversing from the last verified picture and cutting straight back.",
        motion.section(data["motion"], table, bullets),
    )
    add(
        "gesture",
        "Press in Review. Release in Ridgeline.",
        "The previous study compared coordinates. This time a local notebook records what actually changed.",
        gesture.section(data["gesture"], table, bullets, figure),
    )
    add(
        "focus",
        "Which window got Down?",
        "A visible selection and a focus request can both be real while the keystroke lands somewhere else.",
        focus.section(data["focus"], table, bullets, figure),
    )
    for k, title, lead in [
        (
            "freshness",
            "Show the right draft first.",
            "Restore two Gents guest views after edits, resizing and eviction. Compare a visible first frame with a verified first frame.",
        ),
        (
            "leases",
            "The reader disappeared.",
            "Keep the last good frame when no slot is free, an allocation is refused or the consumer dies with a buffer in hand.",
        ),
        (
            "history",
            "Make missing lines visible.",
            "Recover output after the viewer and its journal writer disappear. Compare a complete log to one with a retention limit.",
        ),
        (
            "outbox",
            "Two restarts. One destination.",
            "Lose the reply, stop the sender too and change the active worktree. The pending review must still belong to its original recipient.",
        ),
    ]:
        add(k, title, lead, STUDIES[k][1].section(data[k], table, bullets, details))
    add(
        "resident",
        "The interrupted monitor.",
        "This is a partial continuation, not a new run or an overnight pass.",
        endurance(data["resident"], table),
        "Endurance",
    )
    add(
        "decision",
        "What Gentrix should do.",
        "Treat changing your mind as a normal interaction, not an exceptional failure.",
        bullets(
            [
                "Undo from the last frame the user saw. Drop obsolete animation work. Skip travel when motion is disabled. Never make restoring input depend on finishing an unwanted animation.",
                "Keep pane grips separate from text selection. Latch the intended action at press and invalidate it when the target or writer changes. Do not cancel a legitimate press just because a neighbor resized.",
                "Validate commands again where they change state. A last-instant focus change can defeat the preflight check. Do not replay keys or claim this can contain a third-party app’s private shortcut behavior.",
                "Treat a cached picture as a noninteractive preview. Verify identity, generation and current content together. Preserve the last trustworthy frame independently of a reader’s buffers.",
                "Keep the journal budget explicit and show the exact unavailable range. A missing reply is not permission to resend. Keep the original destination and allow an honest unknown state.",
            ]
        )
        + caution(
            "These experiments do not choose a GUI toolkit or database. They did not qualify native Wayland, Windows or macOS, real remote agents, provider execution, or machine migration.",
            "Next compare the actual adapters under native window management, fractional scaling and accessibility. Repeat with longer idle intervals and focus receipts. Test dynamic image budgets across several GPUs and real disk limits independently of desktop timing.",
        ),
        "Decisions",
    )
    add(
        "methods",
        "Reproduce the studies.",
        "The data download includes failed runs, sampled delays and diagnostic builds separately.",
        """<p>From the Gentrix repository root, use the matrix releases, wide presenter build, isolated display dependencies and staged environment from the desktop trial guide. The first three studies share one script. The remaining four have their own command panels.</p><p>Use Python with Pillow, Xlib, dbus and GI; an Xvfb software ICD and headless Weston GL with Xwayland; the Electron and Tk runtimes; JDK, C++ with GLFW, Dear ImGui and the offline Cargo cache. Set TRIAL_ELECTRON, TK_LIBRARY, HISTORY_LAVAPIPE, IMGUI_ROOT, PATH, LD_LIBRARY_PATH and PYTHONPATH. Only use private displays and disposable homes.</p>"""
        + details(
            "Gesture, focus and motion · full replay", (HERE / "replay.sh").read_text()
        )
        + """<p>Gesture arrays: case, policy, press and release panes, generation, observed note, verification ms, note filenames. A = Ridgeline, B = Review. Focus arrays: condition, owner immediately after request, owner before dispatch, setup ms, response, response ms, applied, neutral owner after unmap. Pair arrays: source, case, policy, receiver, lease generation, receipt ms and selected rows. Motion steps: picture, header ms, verified ms, maximum mean channel difference and wire bytes.</p><p>Earlier gesture pilots and focus setup attempts in the archive are not rerun by the normal launcher. They predate the pre-hide focus transfer and last-instant diversion case. The old focus records omit the final owner flag. Concurrent load, frame ordering, selector timing and error observations can differ on replay. Keep raw scratch local; only export reviewed measurements and fixture images.</p>""",
        "Reproduce",
    )
    return document(
        "Interruptions",
        "Undo in flight.",
        "What should a workspace do when you change your mind halfway through a gesture? Follow the visible frame, the input owner and the lasting effect across 15 desktops.",
        parts,
        chapters,
        data,
        [
            ("15", "Desktop clients"),
            ("600", "Title gestures"),
            ("240", "Paired shortcuts"),
            ("75", "Dual-peer failures"),
        ],
        figure(
            "assurance/motion/park-3.webp",
            "Step 3 · the parking animation when undo arrives. Replay the three paths below.",
        ),
        css=(HERE / "study.css").read_text(),
        script="\n" + (HERE / "timeline.js").read_text(),
    )
