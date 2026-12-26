"""Scale, input, identity and sharing in the desktop adapters."""

import json
from base64 import b64encode
from html import escape
from pathlib import Path

from matrix.report import NAMES
from next.report import details, section

from . import quiet
from .access import report as access
from .pressure import report as pressure
from .scale import report as scale
from .stream import report as stream
from .zoom import report as zoom

HERE = Path(__file__).resolve().parent
STUDIES = {
    "scale": ("Native scale", scale),
    "quiet": ("Without input", quiet),
    "access": ("Accessibility", access),
    "pressure": ("GPU readers", pressure),
    "zoom": ("Interrupt zoom", zoom),
    "stream": ("Title identity", stream),
}


def image(src, description, attrs=""):
    url = b64encode((HERE / src).read_bytes()).decode("ascii")
    return (
        f'<img {attrs} alt="{escape(description)}" src="data:image/webp;base64,{url}">'
    )


def pick(key, label, buttons):
    return (
        f'<div class="a-pick" role="group" aria-label="{label}" data-option="{key}">'
        + "".join(
            f'<button type="button" value="{k}">{escape(v)}</button>'
            for k, v in buttons.items()
        )
        + "</div>"
    )


def choose():
    return pick("client", "Desktop client", NAMES) + pick(
        "seat", "Display route", {"gpu": "GL · Xwayland", "xvfb": "Software · Xvfb"}
    )


def profiles(data):
    panels = []
    for key, title in NAMES.items():
        cards = []
        for link, (label, study) in STUDIES.items():
            val, note, warning = study.metric(data[link], key)
            cards.append(
                f'<a class="{"warn" if warning else "ok"}" href="#{link}"><b>{escape(label)}</b><strong>{escape(val)}</strong>{escape(note)}</a>'
            )
        panels.append(
            f'<div data-profile="{key}" hidden><h3>{title} · packaged client</h3><div class="a-grid">'
            + "".join(cards)
            + "</div></div>"
        )
    return (
        pick("client", "Desktop client", NAMES)
        + "".join(panels)
        + """<p>Select a card to see that test. The same choice follows you to the zoom player and title inspector. Green means a specific condition was met, not that an entire toolkit passed. Amber marks a missed condition, including a client that could not start without X11.</p>
    <p>Independent Linux experiments ran concurrently. They share the same 15 client names, not a common display protocol or a single performance workload. Release means the existing lab packages, not a shipped Gentrix build. Separate <a href="#variants">alternate builds</a> show which conclusions depended on the adapter.</p>"""
    )


def player():
    pics = "".join(
        image(f"zoom/{i}.webp", f"Terminal zoom · step {i}", "" if i == 1 else "hidden")
        for i in range(7)
    )
    return (
        '<div class="a-console">'
        + choose()
        + pick("arm", "Cancellation policy", zoom.POLICIES)
        + f'<div id="z-img">{pics}</div>'
        '<div id="z-frames" role="group" aria-label="Verified pictures"></div><div class="a-bar"><button id="z-play" type="button">Play slowly</button><output id="z-now"></output></div><div id="z-log" role="status"></div></div>'
        "<p>Choose a numbered picture to scrub. F8 arrives while picture 1 is visible. Amber marks later zoom frames verified after cancellation. Playback shows the source images in the measured order at a deliberately slower speed, not video or measured FPS. Motion preferences switch playback to single steps.</p>"
    )


def inspector():
    sheets = "".join(
        image(
            f"stream/{lane}-{name}.webp", "", f'id="sheet-{lane}-{name}" loading="lazy"'
        )
        for name in NAMES
        for lane in stream.LANES
    )
    pairs = "".join(
        f'<div class="name-proof"><b>{label}</b><div><img alt=""></div><output></output></div>'
        for label in ("Original title", "Short ID before the name")
    )
    return (
        '<div class="a-console">'
        + choose()
        + pick(
            "pair",
            "Label comparison",
            {"0": "Long title", "1": "East and west", "2": "Status symbols"},
        )
        + f'<div hidden>{sheets}</div><div class="name-pair">{pairs}</div></div>'
        "<p>Two different targets per stack. These are real crops, not browser font substitutions. Try egui with East and west, or compare Vizia and Qt on the long title. The difference count compares the two rows within each stack.</p>"
    )


def resident(data, table):
    samples = data["samples"]
    failed = {f["client"] for f in data["failed"]}
    rows = []
    for n, label in NAMES.items():
        group = [r for r in samples if r["client"] == n]
        rows.append(
            [
                label,
                len(group),
                f"{group[-1]['seconds'] / 3600:.2f}",
                f"{max(r['key_ms'] for r in group):.1f}",
                "Stopped" if n in failed else "Observed",
            ]
        )
    return (
        f"<p><strong>{len(samples):,} successful checks through {max(e['seconds'] for e in samples) / 3600:.2f} monitor hours.</strong> Fourteen presenters continued past the previous 2,270-check snapshot. Swing still has 128 successful samples before the unanswered Down. Do not combine the overlapping snapshots or treat the interrupted command as zero latency.</p>"
        + table(["List presenter", "Samples", "Last hour", "Max key ms", "State"], rows)
        + "<p>The two-minute remap, selection, Down and hide loop uses the wide presenters, not the full matrix releases. The last common epoch is frozen in the download. It is a partial run, not eight hours of continuous typing or evidence about machine sleep.</p>"
    )


def adaptation(document, table, figure, bullets, caution):
    data = {
        key: json.loads((HERE / key / "results.json").read_text())
        for key in STUDIES
        if key != "quiet"
    }
    for key in ("quiet", "alternatives", "optimized", "repeat", "resident"):
        data[key] = json.loads((HERE / f"{key}.json").read_text())
    data["names"] = NAMES
    parts = []
    chapters = {}

    def add(key, title, lead, body, short=None):
        chapters[key] = short or STUDIES[key][0]
        parts.append(section(len(parts) + 1, key, title, lead, body))

    add(
        "compare",
        "Follow one client.",
        "Compare native scaling, accessibility and shared surfaces. Then interrupt a gesture and inspect the actual labels.",
        profiles(data),
        "By client",
    )
    add(
        "scale",
        "Move to 125%.",
        "A screen can look right while the compositor is stretching a low-resolution frame. Check the source pixels and the result separately.",
        scale.section(data["scale"], table, bullets, details),
    )
    add(
        "quiet",
        "Leave the terminal alone.",
        "Changing displays should not require a keystroke. Test the existing pane before giving the client another reason to draw.",
        quiet.section(data["quiet"], table),
    )
    add(
        "variants",
        "What did the adapter decide?",
        "Change the backend, texture allocation or redraw trigger. Keep these results separate from the original packages.",
        quiet.variants(data, table, bullets),
        "Rebuilds",
    )
    add(
        "access",
        "Can a reader follow the switch?",
        "A fresh accessibility query is not a focus notification. Check both during editing, handoff and parking.",
        access.section(data["access"], table, bullets, details),
    )
    add(
        "pressure",
        "One viewer stops reading.",
        "Keep a live pane current while an independent preview holds the same GPU images.",
        pressure.section(data["pressure"], table, bullets, details),
    )
    add(
        "zoom",
        "Undo between two halves.",
        "The terminal is expanding over Gents. Interrupt the transfer between the left and right images and see what the user would still have to wait for.",
        zoom.section(data["zoom"], table, bullets, player()),
    )
    add(
        "stream",
        "Which Review is this?",
        "Two agents can have different names but identical pixels. Compare the actual title regions from each release.",
        stream.section(data["stream"], table, bullets, details, inspector()),
    )
    add(
        "resident",
        "Long-running presenters.",
        "A later checkpoint from the same eight-hour request, not a new test.",
        resident(data["resident"], table),
        "Endurance",
    )
    add(
        "decision",
        "What we can require now.",
        "There is a useful distinction between a missing platform feature and a missing redraw.",
        bullets(
            [
                "Make scale and framebuffer changes independent redraw triggers. Retain the most recent complete scene. A quiet window should become sharp without waking the shell or running a continuous animation timer.",
                "Give the active pane an accessible name, role and real focus transition. Keep one authoritative editor and retire references when an old view goes away. Confirm the behavior with an actual screen reader before shipping.",
                "A preview must not hold every image slot. Cap outstanding leases per reader, protect a path for the active pane, and show a stale indicator until a resumed reader catches up.",
                "Check capacity before transmitting animation work. Cancel queued images, not partially transmitted records or user edits. A working keyboard echo says nothing about the returned image.",
                "When labels collide, put the distinguishing machine or short handle before the clipped part. Keep it in accessible text too. Never choose an agent from rendered pixels alone.",
            ]
        )
        + caution(
            "No toolkit passed everything.",
            "Qt Widgets, GTK 4, Freya and Electron exposed all tested labels and passed both native scaling routes. None demonstrated a complete accessible focus handoff in the packaged adapter. Slint is worth testing with its Wayland feature enabled. These are not Windows or macOS rankings.",
        ),
        "Decisions",
    )
    add(
        "methods",
        "Repeat the comparisons.",
        "The JSON download contains the underlying observations. Keep raw traces, subprocess logs and temporary profiles private.",
        "<p>The native, accessibility and GPU sections have independent commands. The script below drives the remaining studies. From the Gentrix root use an unpacked matrix directory, the existing wide monitor JSONL and a new short scratch path on an executable filesystem. Set the same Cargo caches, VIZIA_SKIA, IMGUI_ROOT, TRIAL_ELECTRON, HISTORY_LAVAPIPE and TK_LIBRARY as the matrix build. Use Python with Pillow, Xlib, dbus and GI; C++20, GLFW, Java, Xvfb, Xwayland, Weston GL and the Sway tools listed above. Do not reuse your personal desktop.</p>"
        + details(
            'Replay from the repository root · bash lab/desktop/adaptation/replay.sh "$M" "$R" "$S"',
            (HERE / "replay.sh").read_text(),
        )
        + "<p>Zoom rows: picture index, bytes still to send, write ms, verified ms and maximum channel error. Held values are the two observations around F8. Title splits: label index, byte offset, prior picture retained and final pixel delta. For identity pairs the order is suffix, prefix, prefixed direction and prefixed color. Scale observations record both the negotiated preference in 120ths and the source density at the corresponding top-level commit.</p>",
        "Reproduce",
    )
    return document(
        "Adaptation",
        "Still the right pane?",
        "Move a quiet window between scales, stop a preview reader and compare two agents whose names look identical. Six studies across 15 Linux desktop clients.",
        parts,
        chapters,
        data,
        [
            ("15", "Packaged clients"),
            ("125–150%", "Fractional scales"),
            ("90", "Zoom interruptions"),
            ("180", "Split Unicode labels"),
        ],
        figure(
            "adaptation/zoom/3.webp",
            "Zooming Terminal · compare the pictures that arrive after Undo.",
        ),
        css=(HERE / "desk.css").read_text(),
        script="\n" + (HERE / "desk.js").read_text(),
    )
