"""Offline workbooks for the Rust keeper and its replaceable desktop clients."""

from html import escape as h
import json
from math import ceil
from pathlib import Path
from statistics import median

from matrix.report import NAMES
from next.report import details, section, tabs
from .guests import report as apps

ROOT = Path(__file__).resolve().parent
ARMS = {**NAMES, "quick": "Qt Quick"}
ROUTES = {"gpu": "Accelerated XWayland", "xvfb": "Xvfb · software request"}
IMAGE = "engineering/workspace/images/"


def read(key):
    return json.loads((ROOT / key / "results.json").read_text())


def page(document, title, label, intro, chapters, data, stats, hero):
    parts = [
        section(i, key, title, lead, body)
        for i, (key, (_, title, lead, body)) in enumerate(chapters.items(), 1)
    ]
    return document(
        title,
        label,
        intro,
        parts,
        {k: v[0] for k, v in chapters.items()},
        data,
        stats,
        hero,
        css=(ROOT / "book.css").read_text(),
        script=(ROOT / "book.js").read_text(),
    )


def panels(key, entries):
    buttons = []
    panes = []
    for i, (label, body) in enumerate(entries):
        name = f"{key}-{i}"
        buttons.append(
            f'<button data-page="{name}" aria-controls="{name}" aria-pressed="{str(i == 0).lower()}">{h(label)}</button>'
        )
        panes.append(f'<div id="{name}"{" hidden" if i else ""}>{body}</div>')
    return (
        '<div class="switch" data-picker>'
        + "".join(buttons)
        + "</div>"
        + "".join(panes)
    )


def cards(entries):
    return (
        '<div class="readout">'
        + "".join(
            f'<div class="{"attention" if warning else ""}"><small>{h(title)}</small><b>{h(value)}</b><p>{h(text)}</p></div>'
            for title, value, text, warning in entries
        )
        + "</div>"
    )


def p95(values):
    return sorted(values)[ceil(len(values) * 0.95) - 1]


def gallery(figure, image=IMAGE, presenter="Qt Quick"):
    frames = [
        (
            "Before",
            "swap",
            "The build is on the left. The shell on the right keeps its input when the entire tab parks.",
        )
    ]
    for action, pretty in (("park", "Park"), ("recover", "Recover")):
        for i in range(1, 11):
            caption = (
                "The dock takes the leading edge first. The PTYs remain with their owner."
                if action == "park"
                else "The saved split and active side return. The draft z is still at the shell prompt."
            )
            frames.append(
                (
                    pretty if i == 10 else None,
                    action if i == 10 else action + "-" + str(i),
                    caption,
                )
            )
    frames.extend(
        [
            (
                "Inbox",
                "inbox",
                "Group the same roster by attention. Sub-agent badges preserve the branch in a flat list. Names and states are lab fixtures.",
            ),
            (
                "Resize",
                "resize",
                "Drag the seam. The miniature maps in the tab and sidebar change from an even split to 655 of 1,070 pixels.",
            ),
            (
                "Swap",
                "snap",
                "Hold a pane header and cross the boundary. The highlighted drop side previews the swap; only release commits it.",
            ),
            (
                "Iris",
                "iris-theme",
                "The tint changes without resetting the divider, input, tab geometry or Matrix background.",
            ),
            (
                "Lotus",
                "lotus-theme",
                "Switch to a light palette without losing the selected terminal or roster.",
            ),
            (
                "Focus",
                "focus",
                "Inspect both views without borrowing input. Selecting a tile returns to its original shell.",
            ),
            (
                "Gather",
                "gather",
                "Compare the same views in a temporary arrangement. No task is copied or reparented.",
            ),
            (
                "Files",
                "files",
                "Open a real file in the scratch project. This viewer reads a bounded prefix of a local file, not a remote tree.",
            ),
            (
                "Changes",
                "changes",
                "Read a real unstaged Git diff against the disposable index. Nothing is staged from this view.",
            ),
            (
                "Machines",
                "map",
                "Open the transfer rehearsal. These are locations on one Linux host, not a Bay migration.",
            ),
            (
                "Copy",
                "copy",
                "Copy 64 MiB to a temporary file. Progress is bytes written, not a verification receipt.",
            ),
            (
                "Verified",
                "verified",
                "Read back and compare SHA-256 before renaming the copy. Retain the source.",
            ),
            (
                "Gents",
                "draft",
                "Edit the upstream composer. The fixture stays offline and cannot submit a model request.",
            ),
            (
                "Pi Roam",
                "roam",
                "Switch the active pane. Return opens personal settings through the Roam bridge.",
            ),
            (
                "Browsers",
                "profiles",
                "Enter b and c at the same local origin. The two browser partitions keep their drafts separate.",
            ),
        ]
    )
    choices = "".join(
        f'<button data-index="{i}">{h(name)}</button>'
        for i, (name, _, _) in enumerate(frames)
        if name
    )
    slides = "".join(
        figure(image + path + ".webp", text).replace(
            "<figure>", "<figure hidden>" if i else "<figure>"
        )
        for i, (_, path, text) in enumerate(frames)
    )
    return (
        '<div data-gallery><div class="switch">'
        + choices
        + "</div>"
        + slides
        + f"""<div class="reel"><button data-play>Play park + return</button><input type="range" min="0" max="20" value="0" aria-label="Scrub park and return"><output>Before park</output></div></div><p class="caption">Actual {h(presenter)} readbacks, not browser reconstructions. Click a frame to enlarge. Playback is deliberately slow, not a speed measurement. The pre-park still precedes the typing test.</p>"""
    )


def costs():
    folder = ROOT / "hosts"
    result = {}
    for name in ARMS:
        if name in ("qt", "quick"):
            files = ["qt.cpp"]
        elif name in ("tk", "gtk"):
            files = [name + ".py", "events.py"]
        elif name == "swing":
            files = ["Stage.java"]
        elif name == "imgui":
            files = ["imgui.cpp"]
        elif name == "electron":
            files = ["electron/" + s for s in ("main.cjs", "preload.cjs", "index.html")]
        else:
            files = [name + ".rs", "pipe.rs"]
        result[name] = sum(
            bool(line.strip())
            for f in files
            for line in (folder / f).read_text().splitlines()
        )
    return result


def measured(rows, table):
    found = []
    for name, label in ARMS.items():
        s = rows[name]["stage"]
        r = rows[name]["attach"]
        frames = [
            f
            for f in s["frames"]
            if f[0]
            in (
                "matrix",
                "resize",
                "swap",
                "park",
                "recover",
                "Focus",
                "Gather",
                "Iris",
                "Lotus",
                "Source",
            )
        ]
        raw = [f[3] for f in frames]
        found.append(
            [
                label,
                " / ".join(f"{x:.0f}" for x in r["open_ms"]),
                f"{median(raw):.1f} / {p95(raw):.1f}",
                f"{median([a[1] for a in frames]):.1f}",
                f"{median([a[2] for a in frames]):.1f}",
                f"{s['echo_ms']:.0f}",
                s["active"]["pss_mib"],
                s["cpu_s"],
                s["gfx_ms"] if s["gfx_ms"] is not None else "—",
            ]
        )
    return table(
        [
            "Client",
            "First / rejoin",
            "Frame p50 / p95",
            "Scene",
            "Send",
            "Echo",
            "PSS",
            "CPU s",
            "GFX ms",
        ],
        found,
        True,
    )


def trials(t, rate, policy):
    return [r for r in t["pace"]["trials"] if r["mode"] == policy and r["rate"] == rate]


def pressure(rows, rate, table):
    result = []
    for client, label in ARMS.items():
        pair = [label]
        for policy in ("fifo", "latest"):
            runs = trials(rows[client], rate, policy)
            visible = [t - i * 1000 / rate for r in runs for i, t in r["visible"]]
            pair += [
                str(sum(len(r["submitted"]) for r in runs)) + " / " + str(len(visible)),
                f"{p95(visible):.1f}",
                f"{max(r['visible'][-1][1] - 59000 / rate for r in runs):.1f}",
                f"{max(n for r in runs for n in r['keys']):.1f}",
            ]
        result.append(pair)
    return table(
        [
            "Client",
            "FIFO sent / seen",
            "Age p95",
            "Tail",
            "Key max",
            "Latest sent / seen",
            "Age p95",
            "Tail",
            "Key max",
        ],
        result,
        True,
    )


def summary_card(row, name, loc):
    early = row["stage"]
    proof = row["attach"]
    ex = row["history"]
    items = [
        (
            "Leave and recover",
            f"{proof['return_ms']:.0f} ms",
            "Blocked x followed by F9 to the verified outstanding draft, including forced test key spacing. Both shell states checked.",
            False,
        ),
        (
            "Integration",
            f"{loc} lines",
            "Nonblank adapter source including shared input helpers, not framework internals or the common controller. Qt counts both branches.",
            False,
        ),
        (
            "Content",
            f"{len(early['checks'])} checks",
            f"Largest regional mean error {max(x[1] for x in early['checks']):.4f} / 255. Both restored catalogs and {len(ex['cuts'])} history frames verified.",
            False,
        ),
    ]
    for r in (60, 120):
        for mode in ("fifo", "latest"):
            sample = trials(row, r, mode)
            seen = sum(len(a["visible"]) for a in sample)
            sent = sum(len(a["submitted"]) for a in sample)
            delay = p95([t - i * 1000 / r for a in sample for i, t in a["visible"]])
            items.append(
                (
                    f"{r} Hz · {mode.upper()}",
                    f"{seen} / 120 seen",
                    f"{sent} sent. Age p95: {delay:.1f} ms. Six key receipts required; this replay does not send terminal bytes.",
                    delay > 2000 / r,
                )
            )
    return cards(items)


REPLAY = """# Linux x86-64. From Gentrix root. Keep the scratch directory outside the checkout.
# Use the matrix build environment (see research/desktop-trial.md). Set IMGUI_ROOT,
# TRIAL_ELECTRON, FREYA_SKIA, VIZIA_SKIA, HISTORY_LAVAPIPE and GHOSTTY_PREFIX.
# Also: Python 3.11+, Pillow with WOFF2, Xlib, rsvg-convert, Fontconfig and Noto CJK;
# Mesa, Weston GL, Xwayland, Xvfb, XTest, pkg-config, Qt6 Quick + Widgets,
# JDK, PyGObject, GTK 4, Tk, libghostty-vt development files, Rust, JavaScript runtimes.
set -eu; umask 077
D=lab/desktop; E=$D/engineering; R=$(mktemp -d); B=$R/b
export CARGO_TARGET_DIR=$R/target
cargo build --locked --release --manifest-path lab/keeper/Cargo.toml
K=$R/target/release/gentrix-keeper-lab
bash "$E/hosts/build.sh" "$B"
# MATRIX is the prepared matrix root with the Gents components and surface SDK.
ln -s "$MATRIX/chat" "$B/chat"; ln -s "$MATRIX/sdk" "$B/sdk"
export GUEST_RUNTIME=$R/guests
bash "$E/guests/prepare.sh" "$GUEST_RUNTIME"
bash "$E/terminals/run.sh" --views > "$R/terminal-views.json"
for tag in A B; do
    if [ "$tag" = A ]; then export LIVE_PATH=gpu; set --
    else export LIVE_PATH=xvfb; set -- quick tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui; fi
    seat=$D/composition/live/run.sh
    bash "$seat" "$B" "$R/open$tag" --accept "$K" "$@"
    bash "$seat" "$B" "$R/relay$tag" --relay "$K"
    bash "$seat" "$B" "$R/full$tag" --stage "$K" "$@" --guests
    bash "$seat" "$B" "$R/history$tag" --exchange "$R/terminal-views.json" "$@"
    bash "$seat" "$B" "$R/frequency$tag" --pace "$R/fullA/pictures" "$@"
done
python3 -B "$E/workspace/collect.py" "$R" "$R/selected"
# Only curated synthetic screen captures and numerical results may leave this private directory."""


def workspace(document, table, figure, bullets, caution):
    data = read("workspace")
    data["source_lines"] = costs()
    data["guests"] = read("guests")
    data["pilots"] = json.loads((ROOT / "workspace/pilots.json").read_text())

    def route(make):
        return tabs(
            make.__name__, [(label, make(data[key])) for key, label in ROUTES.items()]
        )

    def scenes(rows):
        return measured(rows, table)

    def clients(rows):
        return panels(
            "client-" + ("gpu" if rows is data["gpu"] else "soft"),
            [
                (label, summary_card(rows[k], k, data["source_lines"][k]))
                for k, label in ARMS.items()
            ],
        )

    pace = tabs(
        "pace",
        [
            (f"{title} · {rate} Hz", pressure(data[key], rate, table))
            for key, title in ROUTES.items()
            for rate in (60, 120)
        ],
    )
    totals = [r["stage"] for key in ROUTES for r in data[key].values()]
    worst = max(e for row in totals for _, e in row["checks"])
    chapters = {
        "tour": (
            "Workspace",
            "Follow one real tab",
            "Change the sidebar, reshape the split, put the terminal away, then return to the exact same shell. Nothing in this reader starts a process.",
            gallery(figure)
            + bullets(
                [
                    "Each backend presented a live 1,344 × 900 scene. The same Python/Pillow controller draws Weave, Matrix, maps, trails and overlays. The adapters own window creation, input and presentation. This measures one shared rendering architecture, not 15 independently designed widget trees.",
                    "Two real Bash PTYs, a libghostty-vt grid and SQLite layout state; the build log is generated input. A scratch Git index supplies Changes. Files shows 18 top-level regular files at most and reads at most 12,000 bytes per preview. The review roster and local project are fixtures, not an agent run.",
                    "The copy uses two local directories, a 64 MiB synthetic source, fsync and SHA-256 readback. The UI returns to other work without waiting. No network, cross-host resume, live process migration or durability of a directory entry after power loss is implied.",
                ]
            ),
        ),
        "compare": (
            "Compare",
            "Same scene, different costs",
            "Select a display and a client. The extra Qt Quick run uses a scene graph; the Qt Widgets run uses a widget painter. They are never pooled as one toolkit score.",
            route(clients)
            + caution(
                "A yellow age exceeds two offered frame intervals. A late frame is not necessarily a missed display refresh. The count is a sampling lower bound.",
                "Floem’s normal accelerated route timed out before its first verified frame. The full journey uses its explicit Tiny Skia renderer. Neither the X11 server nor a GPU counter proves the client used a particular drawing API.",
            ),
        ),
        "time": (
            "Response",
            "Where the time went",
            "The serialized journey includes fresh pixels, input and a live terminal. The fixed-rate replay below takes scene construction out of the loop.",
            route(scenes)
            + bullets(
                [
                    "Milliseconds except where marked. First / rejoin: launch the standalone controller, locate and focus its window, wait for nonblank content; repeat after abruptly killing that controller. One launch pair per display. No cache flush.",
                    "Frame: request to compositor witness for the transition set only, including application rendering. Scene and Send are separate medians, not additive. Send includes RGBA conversion and blocking pipe writes. Echo: eleven native events for echo ridge and Return, shell readback and presentation, not one key.",
                    "PSS: presenter tree in MiB at the end of the pre-guest journey. CPU seconds and DRM graphics-engine milliseconds cover that journey, including waits, not external compositor, sidecar, controller or keeper. Only counters visible for the same client at both endpoints count; a dash is unknown, never zero.",
                    f"Each run checks 63 frames in four regions after observing a separately colored witness. The worst regional mean per-channel difference was {worst:.5f}/255. A matching bitmap can still contain a bad glyph or a control without a semantic name.",
                ]
            ),
        ),
        "pace": (
            "Motion",
            "Should an old frame wait?",
            "Replay three ten-step parks and three ten-step returns per burst. Compare sending every frame to skipping superseded visual work before writing to a busy pipe.",
            pace
            + bullets(
                [
                    "Two opposite orders per policy, 60 images per burst. FIFO and Latest both target absolute deadlines. Latest may skip stale deadlines, not cancel an in-flight image. Each image is 4.61 MiB of uncompressed RGBA, prepared ahead of time. No claim of zero-copy.",
                    "Sent / seen totals are out of 120. Age p95 measures first observed marker minus intended time. Tail is the worse final delay. Key max covers six physical-key injections to adapter receipt in milliseconds. These receipts are not PTY writes. Every burst requires a final content check and all three key receipts.",
                    "Read the display roughly every millisecond. Some presentations are too short to observe. These are virtual outputs, not a physical 120 Hz test. The runs share a machine, overlap other workloads and include the cost of readback. Inspect the raw submitted and visible timestamps before attributing a difference to a toolkit.",
                    "Coalesce only disposable visual revisions. Never coalesce terminal bytes, clicks, focus transfers, approvals or saved state. Commit to the new frame before acknowledging a change of input destination.",
                ]
            ),
        ),
        "apps": (
            "Application panes",
            "The host owns placement, not the app",
            "A separate series uses the original 15 release adapters. It exercises application state, controller permissions, browser profiles and fresh renderer processes, not the look of the shared scene.",
            apps.section(data["guests"], table, bullets, details),
        ),
        "repeat": (
            "Reproduce",
            "What to rebuild",
            "The successful run and its negative controls answer different questions. Archive the old adapter result rather than overwriting it with the repair.",
            bullets(
                [
                    "A Dioxus read needed an explicit redraw. Rune needed Space captured before the text field consumed it. A direct Electron key path overtook an earlier pointer message; sending both through the renderer fixed the immediate-switch check. The original failure and the repair belong to this integration, not to every program using these libraries.",
                    "Before batching, Slint on the GL seat and Dear ImGui on Xvfb timed out during rapid switching. Those runs did not establish which event was delayed. The controller now drains each complete batch in order and paints the resulting state once. A new event can interrupt animation. Both clients passed on both seats in the next run.",
                    "Run the same names in reverse order on the software seat. This protocol checks every arm, not just survivors. The successful deployment is a Linux engineering client, not a production desktop choice.",
                ]
            )
            + details("Build and replay the four measurements per seat", REPLAY),
        ),
    }
    return page(
        document,
        "Living workspace",
        "One tab, fifteen hosts",
        "What happens between a click and a changed screen? Compare a real shell, two guest applications and a parked draft on every desktop candidate.",
        chapters,
        data,
        [
            ("15 + 1", "Clients + Qt Quick control"),
            (str(len(totals)), "Full journeys"),
            (f"{sum(len(r['frames']) for r in totals):,}", "Serialized frames"),
            ("256", "Timed motion bursts"),
        ],
        figure(
            IMAGE + "source.webp",
            "Source · Matrix · the same live workspace on each display path",
        ),
    )
